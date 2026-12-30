"""单 Agent 的四层记忆（spec [2026-10-23] §73）：工作记忆、会话摘要、情景记忆、用户画像。

- 用户画像：长期的情况（目标、水平、伤病、器械、时间、饮食、喜好、回答风格），每行写更新日期和来源，推测的带"？"；
- 情景记忆：发生过的事（近期事件、给过的建议、待跟进），只追加；每轮只带还在影响训练的；
- 该问的：过了结束日没听他说结束的近况、刚推测还没确认的、到期的待跟进（他要的、管家记的），最多 3 条；
  代码每天生成的"该问的"（反复疼、练得远少于计划、很久没确认）去掉了（§182）：以前生成的不再带；
- 很久没确认的记忆：器械、可练时间、训练水平 90 天、伤病 60 天没更新的，带上次确认的日期列给管家（事实，最多 3 条），
  问不问由管家定；
- 查记忆工具：按关键词、天数查全部记忆，含已结束、被取代的；关键词没对上的，同一处身体、同一类事、
  说法相近的也算（§159）。不做向量检索（§73 非目标）。

每轮带整份画像（§73 需求 10），太多时按 §205 的上限截。画像、情景还是存在 ironm_memory 里（同一张表、同一套核对），这里只管怎么分层、怎么拼给 Agent。
不调用模型。
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from ironm_agent import durations
from ironm_agent.memory_extract import _ENDED, norm, query_words
from ironm_agent.memory_recheck import doubt_line, doubt_of
from ironm_agent.memory_store import CATEGORIES, Item, absolute, happened
from ironm_agent.memory_view import (
    ADVICE_KEEP,
    EVENT_DAYS,
    GUESS_KEEP,
    fading,
    guessed,
    in_effect,
    trim,
)

PROFILE: tuple[str, ...] = (
    "goal",
    "level",
    "injury",
    "special",
    "equipment",
    "schedule",
    "diet",
    "preference",
    "style",
)
INJURY_ASK = 2  # 伤病、特殊情况说了几天以上没更新，用到时先问一句现在怎么样（§451）
GUESS_ASK = 7  # 估出来的结束日过了几天内在"该问的"里问一句（§448；情景记忆里带 GUESS_KEEP 天）
DUE_KEEP = 7  # 到期的待跟进过期几天后不再带
ASK_MAX = 3  # 每轮最多带几条该问的
NEAR_MAX = 5  # 说法相近的一次最多补几条
COVER_MIN = 0.5  # 查询词的两字片段有一半出现在记忆里，算说法相近（§159，不加依赖）
# 查旧记忆时同一类的说法（§159）：查"出差"也找"去上海开会"，查"睡眠"也找"熬夜"
_RECALL_KINDS = tuple(re.compile(p) for p in (
    r"出差|酒店|外地|回老家|开会|培训|外出", r"旅游|旅行|度假",
    r"感冒|发烧|咳嗽|生病|病了|拉肚子|嗓子|不舒服|难受",
    r"加班|很忙|太忙|没空|没时间", r"失眠|没睡好|睡不好|熬夜|睡眠|睡觉", r"经期|月经|生理期|大姨妈",
    r"器械|哑铃|壶铃|弹力带|杠铃|单杠|健身房",
))  # fmt: skip
RELATED_MAX = 8  # 同一处身体、同一类事最多补几条（复核 11-04：别把关键词命中的挤出去）
AUTO = "auto:"  # 以前代码每天生成的该问的（evidence 带这个前缀）：§182 起不再生成、也不再带
PENDING_DAYS = 3  # 推测的几天内带着问一句，过了还没确认就不再带（§154）
STALE_DAYS: dict[str, int] = {"equipment": 90, "schedule": 90, "level": 90, "injury": 60}  # 多久没更新算很久没确认
STALE_MAX = 3  # 很久没确认的最多列几条（最久的在前）


def _day(x: Item) -> date:
    return x.created.astimezone().date()


def _sick_band(x: Item, today: date, band: str) -> str:
    """生病受伤的近况多半结束了也不悄悄丢，先问（§451 药和伤病拿不准就问；§462 跟画像里的伤病一致）；
    过了这类事最长的估计（先验只剩 2%）才不带。"""
    kind = durations.kind_of(x)
    if band == "over" and kind in durations.HIGH:
        days = (today - durations.began(x)).days
        return "unsure" if days <= durations.horizon(kind, str(x.data.get("span") or "none")) else "over"
    return band


def _asked_how(x: Item, today: date) -> str:
    """这几天问过、他还没说（§464）：不再问；按代价算多半已经好了的从轻一点开始，别的按还没好答。"""
    kind = durations.kind_of(x)
    if kind in durations.PRIORS and durations.band(kind, durations.still(x, today)) == "over":
        return "问过他、还没听他说好了，多半已经好了：不再问，从轻一点开始，不舒服就停"
    return "问过他、还没听他说好了：不再问，按还没好的稳妥做法答"


def _injury_note(x: Item, today: date) -> str:
    """伤病、特殊情况什么时候先问：会好转的伤病多半还没好不问，拿不准或多半已好就问（§462）；
    别的照 §451，说了 2 天以上没更新就问。"""
    ask = "他这句问的跟它无关（问吃的、问知识、练别处）就只答、不提它；用到时（今天练不练、能不能做）先问一句现在怎么样"
    if durations.asked_lately(x, today):
        return "，" + _asked_how(x, today)
    if (kind := durations.kind_of(x)) in durations.PRIORS:
        return "" if durations.band(kind, durations.still(x, today)) == "still" else f"，没听他说好了，拿不准好没好：{ask}"
    quiet = (today - x.updated.astimezone().date()).days
    return f"，{quiet}天没听他说了：{ask}" if quiet >= INJURY_ASK else ""


def _md(d: date) -> str:
    return f"{d.month}月{d.day}日"


def _event_on(items: Sequence[Item], advice: Item, today: date) -> bool:
    """属于估的近况的建议跟着那件近况（§459）：多半结束就不带；拿不准时只有生病受伤的照带。"""
    ev_id, ev_key = advice.data.get("event"), advice.data.get("event_key")
    ev = next((x for x in items if x.category == "event" and x.status != "superseded"
               and (x.id == ev_id or (ev_key and x.key == ev_key))), None)  # fmt: skip
    if ev is None or (kind := ev.data.get("kind")) not in durations.PRIORS or ev.status != "active":
        return True  # 没写属于哪件、或期限是他说的：照 §109
    band = _sick_band(ev, today, durations.band(str(kind), durations.still(ev, today)))
    return band == "still" or (band == "unsure" and kind in durations.HIGH)


def _basis_note(items: Sequence[Item], advice: Item) -> str:
    """建议依据的那条后来改了（§453）：提醒作答时核对；没改、没记依据的不写。"""
    by_id, newer = {x.id: x for x in items}, {x.supersedes: x for x in items if x.supersedes}
    first = cur = by_id.get(str(advice.data.get("because") or ""))
    while cur is not None and cur.id in newer and newer[cur.id] is not first:
        cur = newer[cur.id]
    if first is None or cur is None or cur is first:
        return ""
    if cur.status == "resolved":
        return f"；当时依据的「{said(first)}」后来说不成立了：这条建议不再适用"
    return f"；当时依据的「{said(first)}」后来改成了「{said(cur)}」：先看还适不适用"


def said(x: Item) -> str:
    """交给模型的内容：存的"今天、昨天"按说的那天换成日期（§103，旧记忆不用改数据）。"""
    return absolute(x.content, _day(x))


def _starts(x: Item) -> date | None:
    """以后才开始的事哪天开始（§451）；没记就是 None。"""
    try:
        return date.fromisoformat(str(x.data.get("starts") or "")[:10])
    except ValueError:
        return None


def since_text(x: Item) -> str:
    """补说的以前的事是哪天发生、开始的（§286），写在括号里给模型看；没记就是空的。"""
    d = happened(x)
    return f"{_md(d)}起，" if d is not None else ""


def event_end(x: Item) -> date:
    """近况到哪天为止：写了就照写，没写按说的那天起 7 天。"""
    return x.until or _day(x) + timedelta(days=EVENT_DAYS)  # 和 memory_view.expired 一致


@dataclass
class Layers:
    """这一轮交给 Agent 的记忆：编号（更新、标为已解决时用）和拼好的文字。"""

    handles: dict[str, Item] = field(default_factory=dict)
    profile: list[str] = field(default_factory=list)
    episodes: list[str] = field(default_factory=list)
    asks: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)  # 很久没确认的记忆和上次确认的日期（事实，§182）
    doubts: list[str] = field(default_factory=list)  # 他后来的话跟它对不上、可能过时的（§487）
    more: int = 0  # 画像太多、这一轮没列出的条数（§205）

    def text(self, today: date, summaries: Sequence[str] = ()) -> str:
        """日期在档案里已经写了，这里不再重复（§96）。"""
        parts = [
            "用户画像（长期的情况；编号｜类别：内容（更新日期，来源）；带？的是推测，不当事实用，合适时问一句确认）：\n"
            + ("\n".join(self.profile) or "（还没有）")
            + (f"\n（还有 {self.more} 条较早的没列出，用到时用 recall_memory 查）" if self.more else ""),
            "情景记忆（最近发生、还在影响训练的事和给过的建议；更早的用 recall_memory 查）：\n"
            + ("\n".join(self.episodes) or "（没有）"),
        ]
        if self.doubts:
            parts.append(
                "可能过时的旧记忆（系统核对过，他后来说的跟它对不上：不当事实用，照每条最后写的做；"
                "他说还是这样就 confirm、好了就 resolve、变了就 update）：\n" + "\n".join(self.doubts)
            )
        if self.asks:
            parts.append(
                "该问的、到期的跟进（一次最多提一件；他在问急事、说身体不适时不提。到期的跟进是答应过他的事（他要的提醒、你说过要问的），"
                "其余时候都要提，打招呼时也用一句话带上（\"上周说好问问你，膝盖还疼吗\"）；"
                "这一轮回答要用到其中说的推测的、很久没确认的那条（比如按那份器械排训练），就照它答完在最后加一句问还是不是这样；"
                "提了或他答了，用编号标为已解决）：\n" + "\n".join(self.asks)
            )
        if self.stale:
            parts.append(
                "很久没确认的记忆（括号里是上次确认的日期。这一轮回答要按其中某条来——按那份器械排训练、按那个时间排、"
                "按那个水平定重量——就照它答完在最后顺带问一句现在还是不是这样，一次只问一件；用不到、他在问急事或说身体不适时不问。"
                "他说还是这样就 confirm、变了就 update、好了就 resolve；§319）：\n" + "\n".join(self.stale)
            )
        if summaries:
            parts.append(
                "最近几次聊天（新的在前，第一个就是上次；只用来接上话，不当成这次的问题，里面没回的问话不追着问）：\n" + "\n".join(summaries)
            )
        return "\n\n".join(parts)


def _before_healed(x: Item, items: Sequence[Item]) -> str:
    """伤好了，原来是怎么回事（§540）：好之前最后那句和最早说的日期。记错了的不带。"""
    if x.status != "resolved" or x.data.get("corrected") is True:
        return ""
    by_id = {i.id: i for i in items}
    older: list[Item] = []
    cur = by_id.get(x.supersedes or "")
    while cur is not None and cur not in older:
        older.append(cur)
        cur = by_id.get(cur.supersedes or "")
    old = next((i for i in older if not _ENDED.search(i.content)), None)  # 说过两遍"好了"的，往前找
    return f"；原来是 {_md(_day(older[-1]))}起说的：{said(old)}" if old is not None else ""


def layers(items: Sequence[Item], today: date) -> Layers:
    from ironm_agent.gear import FORM

    """把这个人的记忆分成画像、情景、该问的。被取代的不带；推测的只在画像里带"？"。"""
    out = Layers()
    n = 0
    guesses: list[str] = []

    def handle(x: Item) -> str:
        nonlocal n
        n += 1
        h = f"m{n}"
        out.handles[h] = x
        return h

    from ironm_agent.latest import shadowed

    gone = shadowed(items)  # 同一件事以最近的为准（§113）
    live = [x for x in items if x.status != "superseded" and x.id not in gone]
    # 还算数的（淡出、过期的不算）只在 memory_view.in_effect 里定义（§207）；近况另按结束日分成"还在"和"该问一句"
    counts = {x.id for x in in_effect(items, datetime(today.year, today.month, today.day, 12).astimezone())}
    cats = set(PROFILE)
    chosen: list[Item] = []
    for x in sorted((x for x in live if x.category in cats),
                    key=lambda x: (PROFILE.index(x.category), x.updated)):  # fmt: skip
        fixed = x.status == "resolved" and x.data.get("corrected") is True  # 他更正过的：一直带着，免得再问（§454）
        if x.status == "resolved" and x.category != "injury" and not fixed:
            continue  # 旧伤好了还带着（写明已好），别的已解决的长期情况不带
        if x.status == "pending" and (today - _day(x)).days > PENDING_DAYS:
            continue  # 推测的过了几天没确认：不再当事实带（§154），查记忆还查得到
        if x.id not in counts and not fixed:
            continue  # 喜好这类四个月没再提（§157）、训练记录得出的偏好没再被支持（§17）：不带，查记忆还查得到
        chosen.append(x)
    kept = trim(chosen)  # 太多时照 §17 的上限：每类留最近的若干条，伤病、特殊情况排最前（§205）
    out.more = len(chosen) - len(kept)
    for x in kept:
        if (doubt := doubt_of(x)) is not None:
            out.doubts.append(f"{handle(x)}｜{doubt_line(x, doubt, today)}")
            continue
        mark = "？" if x.status == "pending" else ""
        state = "（更正过）" if x.status == "resolved" and x.data.get("corrected") is True else "（已好）" if x.status == "resolved" else ""
        src = ("推测的" if x.status == "pending" else "从记录看出来的" if x.origin == "data"
               else FORM if x.evidence == FORM else "你说的")  # 建档、档案表单填的（§244 需求 5）  # fmt: skip
        h = handle(x)
        stale = (
            "，很久没确认"
            if _unconfirmed(x, today)  # 只写事实（§182），列在"很久没确认的记忆"里
            else "，两个月前说的：用到时可以顺带问一句还是不是这样"
            if fading(x, today)
            else ""
        )  # §157
        start = _starts(x)
        if start is not None and start > today:  # 以后才开始的事（§451）
            stale += f"，打算{_md(start)}开始，还没开始：现在按平时答"
        elif x.category in ("injury", "special") and x.status == "active" and x.data.get("recovers") is not False:
            stale += _injury_note(x, today)  # §451：药、伤病拿不准就问；会好转的伤病按持续时间（§462）
        out.profile.append(f"{h}｜{CATEGORIES[x.category]}{state}：{said(x)}{mark}"
                           f"（{since_text(x)}{_md(x.updated.astimezone().date())}，{src}{stale}）{_before_healed(x, items)}")  # fmt: skip
        if x.status == "pending":
            guesses.append(f"{h}｜推测他「{said(x)}」，还没确认：合适时问一句对不对（对就 confirm {h}，不对就 resolve {h}）")

    for x in sorted((x for x in live if x.category == "event" and x.status == "active"), key=_day):
        end = event_end(x)
        guess = guessed(x)  # 期限是估的（§447）
        start = _starts(x)
        if start is not None and start > today:  # 以后才开始的事（§451）
            out.episodes.append(f"{handle(x)}｜{said(x)}（{_md(_day(x))}说的，打算{_md(start)}开始，还没开始：现在按平时答）")
        elif (kind := x.data.get("kind")) in durations.PRIORS:  # 估的期限按可能性和代价选怎么答（§457）
            p = durations.still(x, today)
            b = _sick_band(x, today, durations.band(str(kind), p))
            head = f"{said(x)}（{since_text(x)}{_md(_day(x))}说的"
            if b == "still":
                out.episodes.append(f"{handle(x)}｜{head}）")  # 跟没到期的一样写：写"多半"作答会两头说（12-21 模拟）
            elif b == "unsure":
                h = handle(x)
                lately = durations.asked_lately(x, today)
                how = (_asked_how(x, today) if lately and kind in durations.HIGH else
                       "他这句问的跟它无关（问吃的、问知识、练别处）就只答、不提它；有关（今天练不练、能不能做）才先问一句现在怎么样，没问清楚前按还没好的稳妥做法答" if kind in durations.HIGH
                       else "按平时的情况答，补一句如果还没结束怎么办")  # fmt: skip
                out.episodes.append(f"{h}｜{head}，没听他说结束，拿不准还在不在：{how}）")
                if not lately and durations.unsure_since(x, today) <= GUESS_ASK:  # 只在刚进入拿不准的几天问
                    out.asks.append(f"{h}｜「{said(x)}」没听他说结束：可以问一句现在怎么样了")
            # over：多半已经结束，不带，按平时答
        elif end >= today:
            until = f"，{'估计' if guess else ''}到{_md(end)}" if x.until else ""
            out.episodes.append(f"{handle(x)}｜{said(x)}（{since_text(x)}{_md(_day(x))}说的{until}）")
        elif guess and (today - end).days <= GUESS_KEEP:  # 估的日子过了：不悄悄丢掉，原来的习惯照常在画像里（§448）
            h = handle(x)
            out.episodes.append(
                f"{h}｜{said(x)}（{since_text(x)}{_md(_day(x))}说的，估计到{_md(end)}，过了没听他说结束：不确定还在不在。"
                "按平时的情况答，补一句如果还没结束怎么办）"
            )
            if (today - end).days <= GUESS_ASK:  # 只在刚过的几天问，不天天追问
                out.asks.append(f"{h}｜「{said(x)}」估计到{_md(end)}，没听他说结束：可以问一句结束了没有")
        # 说的期限过了：不再带、不再问，按平时答（§451，用户 12-18）；整理记忆时 30 天内照样看得到（§448）
    advice = [x for x in live if x.category == "advice" and x.status == "active"
              and x.id in counts and _event_on(items, x, today)]  # 过期的建议不再带（§109）  # fmt: skip
    for x in sorted(advice, key=_day)[-ADVICE_KEEP:]:
        out.episodes.append(f"{handle(x)}｜给过的建议：{said(x)}（{_md(_day(x))}{_basis_note(items, x)}）")

    due = [x for x in live if x.category == "followup" and x.status == "active" and x.until
           and x.until <= today and (today - x.until).days <= DUE_KEEP]  # fmt: skip
    for x in sorted(due, key=lambda x: x.until or today):
        if x.evidence.startswith(AUTO):  # 以前代码每天生成的（§182 去掉了）：不再带，数据不删
            continue
        out.asks.append(f"{handle(x)}｜{said(x)}（{_md(x.until or today)}到期）")
    out.asks += guesses  # 到期的跟进（他要的提醒）排在推测的前面（复核 11-03）
    out.asks = out.asks[:ASK_MAX]
    shown = {x.id: h for h, x in out.handles.items()}
    for x in unconfirmed(live, today):
        h = shown.get(x.id) or handle(x)
        out.stale.append(f"{h}｜{CATEGORIES[x.category]}：{said(x)}（{_md(x.updated.astimezone().date())}）")
    return out


def _unconfirmed(x: Item, today: date) -> bool:
    """很久没确认：器械、可练时间、训练水平 90 天、伤病 60 天没更新（更新日期就是上次确认的日子，§154）；
    训练记录推出来的、系统写的不算。"""
    return (
        x.status == "active"
        and x.category in STALE_DAYS
        and x.origin not in ("data", "system")
        and doubt_of(x) is None  # 已经列在"可能过时的"里（§487）
        and (today - x.updated.astimezone().date()).days >= STALE_DAYS[x.category]
    )


def unconfirmed(items: Sequence[Item], today: date, limit: int = STALE_MAX) -> list[Item]:
    """很久没确认的记忆（事实，§182）：被取代的、同一件事有更新说法的不算；最久的在前，最多 limit 条。"""
    from ironm_agent.latest import shadowed

    gone = shadowed(items)
    old = [x for x in items if x.status != "superseded" and x.id not in gone and _unconfirmed(x, today)]
    return sorted(old, key=lambda x: x.updated)[:limit]


def unconfirmed_lines(items: Sequence[Item], today: date, limit: int = STALE_MAX) -> list[str]:
    """给管家复盘看的一行一条："器械：家里有一对哑铃（上次确认 6月1日，95 天前）"。"""
    out = []
    for x in unconfirmed(items, today, limit):
        day = x.updated.astimezone().date()
        out.append(f"{CATEGORIES[x.category]}：{said(x)}（上次确认 {_md(day)}，{(today - day).days} 天前）")
    return out


# ---- 查记忆工具 ------------------------------------------------------------------------------


def search(
    items: Sequence[Item],
    query: str,
    days: int,
    today: date,
    limit: int = 20,
) -> str:
    """按关键词（空就是全部）、最近几天查记忆，含已结束、被取代的，新的在前；
    关键词没对上的，同一处身体、同一类事、说法相近的补在后面（§159）。"""
    words = query_words(query)
    start = today - timedelta(days=max(1, min(days, 365)))
    hits = [x for x in items if _day(x) >= start and (not words or any(w in norm(x.content) or w in norm(CATEGORIES[x.category])
                                                                     for w in words))]  # fmt: skip
    hits.sort(key=lambda x: x.created, reverse=True)  # 关键词命中的排前面，补的跟在后面（复核 11-04）
    if words:  # 关键词没对上的：同一处身体、同一类事、说法相近的也算（§159）
        hits += _related(query, [x for x in items if _day(x) >= start and x not in hits])
    if not hits:
        return "没有查到。"
    state = {
        "active": "",
        "pending": "（推测，未确认）",
        "resolved": "（已结束）",
        "superseded": "（已被更新）",
    }
    return "\n".join(f"{_md(_day(x))}｜{CATEGORIES[x.category]}：{said(x)}{until(x)}{state.get(x.status, '')}"
                     + (f"（{since_text(x).rstrip('，')}）" if happened(x) else "")
                     for x in hits[:limit])  # fmt: skip


def _related(query: str, pool: Sequence[Item]) -> list[Item]:
    from ironm_agent.facts import parts_in

    codes = set(parts_in(query))
    kinds = [k for k in _RECALL_KINDS if k.search(query)]
    near = sorted((x for x in pool
                   if (codes and codes & {*(x.data.get("parts") or []), *parts_in(x.content)})
                   or any(k.search(x.content) for k in kinds)), key=lambda x: x.created, reverse=True)[:RELATED_MAX]  # fmt: skip
    grams = _grams(query)
    rest = [x for x in pool if x not in near]
    fuzzy = sorted(((len(grams & _grams(x.content)) / len(grams), x) for x in rest if grams),
                   key=lambda t: -t[0])  # fmt: skip
    return near + [x for score, x in fuzzy if score >= COVER_MIN][:NEAR_MAX]


def _grams(text: str) -> set[str]:
    t = norm(text)
    return {t[i : i + 2] for i in range(len(t) - 1)} if len(t) > 1 else set(t)


def until(x: Item) -> str:
    return f"（到{_md(x.until)}）" if x.until and x.category in ("event", "followup") else ""


RECALL = "recall_memory"
RECALL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": RECALL,
        "description": "查这个人以前的记忆（含已结束、已被更新的）：以前的伤病、生病、出差、给过的建议、答应过的事。"
        "问到「上次」「以前」「为什么那时候」时用。",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {"type": "string", "description": "关键词，如 膝盖、出差；空字符串查全部"},
                "days": {"type": "integer", "description": "查最近多少天，默认 90"},
            },
            "required": ["query"],
        },
    },
}


def recall_tool(
    items: Sequence[Item],
    today: date,
    load: Callable[[], Awaitable[Sequence[Item]]] | None = None,
) -> Any:
    """load：查的时候才去库里取全部（含归档了的历史，§157）；取不到就用这一轮已经取的。"""

    async def run(box: Any, args: Mapping[str, Any]) -> str:
        try:
            days = int(args.get("days") or 90)
        except (TypeError, ValueError):
            days = 90
        pool = items
        if load is not None:
            try:
                pool = await load()
            except Exception:  # 库读不到：用这一轮已经取的
                pool = items
        return search(pool, str(args.get("query") or ""), days, today)

    return run
