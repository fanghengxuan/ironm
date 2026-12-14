"""作答循环：先查依据，再回答（单 Agent，§87 起不再有多个专业角色）。

查到资料或用户数据的地方标出处，
查不到的凭专业经验回答并标〔经验〕（经验句不带数，§359）。每句按 checks 逐句核对，不合格让模型改一次；
还不合格就 repair（对不上的数所在的那一小段删掉、判断留下），不会因为查不到或核对不过而不说话。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from pydantic import ValidationError

from ironm_agent.actions import ALWAYS, Desk
from ironm_agent.answer_format import assemble, is_slots
from ironm_agent.checks import (
    EXPERIENCE,
    Library,
    after_cut,
    autocite,
    bracket_refs,
    check_text,
    cited_ids,
    loose_kinds,
    loose_sources,
    merge_echoes,
    repair,
    sentences,
)
from ironm_agent.common import ContractModel
from ironm_agent.harness import problem_kinds
from ironm_agent.kb import Entry
from ironm_agent.llm import LLM, ModelUnavailable, parse_json
from ironm_agent.roles import Role, RoleSpec
from ironm_agent.spoken import TRAINING
from ironm_agent.tools import (
    EXERCISES,
    HEALTH,
    KNOWLEDGE,
    MEDICAL,
    MEDS,
    METRICS,
    Evidence,
    Toolbox,
)

_log = logging.getLogger("ironm_agent.experts")

MAX_QUERIES = 3  # 每个 Agent 每轮最多查询几次
MAX_ROUNDS = 5  # 每个 Agent 每轮最多和模型往返几次（含查询）
SOFT_S = 20.0  # 作答过了这么多秒不再给查询工具，用已经查到的作答（§165）；交计划、记录的动作工具照给
# 占查询次数的查询（专业工具、装规程不占）；同时跑会撞编号的（联网、医学资料：等写完才定编号）照旧一个个跑
COUNTED = frozenset({HEALTH, KNOWLEDGE, METRICS, EXERCISES, MEDS, MEDICAL, "search_web"})
ONE_BY_ONE = frozenset({"search_web", MEDICAL})
LATE = "时间不多了，不再查：用已经查到的直接作答（JSON）；要交的计划、记录照常用动作工具交。"
_FIELDS = ("answer",)  # 管家直接写给用户的回答（单 Agent，§68 起只有这一项）


class Opinion(ContractModel):
    role: Role
    speak: bool
    reason: str = ""  # 不发言的原因
    answer: str = ""  # 直接给用户的回答
    # 改计划、新计划、记训练不再写在这里，由管家调用动作工具交给系统（§120）
    basis: tuple[str, ...] = ()  # 意见里引用到的编号：K 开头为依据库条目，r 开头为健康数据行
    general: bool = False  # 没有资料依据，只给不带具体数字的一般建议
    # 给了几种可以挑的吃法、替换动作（§259，系统存成带编号的推荐）；答应要跟进的事（当场记成待跟进）
    options: tuple[dict[str, Any], ...] = ()
    follow_up: tuple[dict[str, Any], ...] = ()
    check: str = ""  # 健康判断作答前的逐条核对（§270）：他看不到，只进运行记录
    urgent: bool = False  # 作答的模型判断他本人现在要马上处理（§335 需求 1）：代码再查必须说到的几点

    def body(self) -> str:
        return self.answer


@dataclass(frozen=True)
class Consultation:
    opinion: Opinion
    evidence: Evidence
    status: str  # spoke / silent / failed
    # 运行框架用的明细（spec [2026-10-23] §31）：往返轮数、核对问题类别、是否改写、是否被规则修正、
    # 是否用完查询次数、是否收走工具后才作答、〔经验〕占比、耗时；不含内容
    trace: dict[str, Any] = field(default_factory=dict)


def _user_message(
    text: str,
    history: Sequence[str],
    concerns: Sequence[str],
    personal: str = "",
    memory: str = "",
    *,
    case: str = "",
    note: str = "",
    prefetched: str = "",
    conversation: str = "",
) -> str:
    parts = [f"用户的问题：{text}"]
    for extra in (case, personal, memory, note):
        if extra:
            parts.append(extra)
    if prefetched:
        parts.append("系统按问题先查好的资料（可以直接引用编号，不够再查）：\n" + prefetched)
    if conversation:  # 最近几轮原文、各轮查到和做了的、更早的摘要（§254）
        parts.append(conversation)
    elif history:
        parts.append(
            "这次对话前面的几轮（只用来理解这次问题里的指代，不要在回答里重提和这次问题无关的旧话题）：\n"
            + "\n".join(history)
        )
    if concerns:
        names = {"discomfort": "身体不适", "special": "特殊人群"}
        parts.append("注意：这句话涉及" + "、".join(names.get(c, c) for c in concerns))
    if case or conversation:  # 档案、状态每轮都带（§255）：最后再看一遍他这句，只答问的（11-23 "你好"被答成报计划）
        parts.append(f"——\n他这一句：「{text}」。只答这一句问的；打招呼、道谢、闲聊只回一两句自然的话，"
                     "不提计划、训练、饮食和数据，有到期的跟进（答应过要问他的事）就带一句问（§323）。"
                     "他埋怨你、说你不懂时，不辩解、不摆他的数据，认一句，问他哪里没答好（§396）。"
                     "今天怎么练、吃多少，前几轮已经跟他说过的照说过的说；要改先说一句改了、为什么（§401 X06）。"
                     "上面的档案、情况和前几轮是给你判断用的，他没问到的不讲。")
    return "\n\n".join(parts)


def problems_of(opinion: Opinion, evidence: Evidence, text: str, card: str = "") -> list[str]:
    """意见不合格的地方：逐句核对出处与数字（与整合后的回答同一套规则）；card 是这一轮饮食卡片的内容，回答里的菜要在里面（§394）。"""
    if not opinion.speak:
        return []
    if not opinion.body().strip():
        return ["意见是空的"]
    from ironm_agent.checks import mislabeled

    wrong = [f"数字和指标对不上：{why}；照数据行写对指标，或删掉这个数" for _, why in
             mislabeled(opinion.body(), evidence.support, evidence.rows)]  # §336 需求 1  # fmt: skip
    if card:
        from ironm_agent.diet_compose import off_card

        wrong += [f"「{n}」不在给他的饮食卡片里（前面查到、没过检查的）：这顿换成卡片里同一顿的菜，热量、蛋白质也照卡片，"
                  f"或删掉这句。卡片里是：{card}" for n in off_card(opinion.body(), card)]
    return wrong + check_text(
        opinion.body(),
        support=evidence.support,
        entries=evidence.entries,
        question=text,
        calcs=evidence.calcs,
    )


def _diet_card(desk: Any) -> str:
    """这一轮出的饮食卡片内容（没有为空）：核对回答里的菜用（§394）。"""
    diet = getattr(desk, "diet", None)
    if diet is None or not diet.ok:
        return ""
    items: list[Any] = []
    for c in diet.cards:
        with contextlib.suppress(TypeError, ValueError):
            items += json.loads(c.get("content") or "{}").get("items") or []
    return "；".join(map(str, items))


def _resolve_marks(opinion: Opinion | None, evidence: Evidence, text: str,
                   trace: dict[str, Any]) -> tuple[Opinion | None, list[str], list[float]]:  # fmt: skip
    """数字自带算式（§293）：〔算〕〔估〕验算、换成平常的标记；对不上的给出退回时说明哪个数不对（不进运行记录）。
    还返回算式验不过的数（§333 需求 11）：以前只去掉标记、数照发，后面常被自动标成经验放过。"""
    if opinion is None or not opinion.speak:
        return opinion, [], []
    from ironm_agent.marks import resolve

    notes: list[str] = []
    failed: list[float] = []
    update: dict[str, Any] = {}
    for f in _FIELDS:
        value = getattr(opinion, f)
        if not isinstance(value, str):
            continue
        got = resolve(value, calcs=evidence.calcs, entries=evidence.entries, support=evidence.support, question=text)
        if got.answer == value and not got.notes:
            continue
        evidence.calcs.update(got.calcs)
        notes += got.notes
        failed += got.failed
        update[f] = got.answer
        marks = trace.setdefault("marks", {})
        for k, n in got.counts.items():  # 只记类别和个数
            marks[k] = marks.get(k, 0) + n
    if not update:
        return opinion, notes, failed
    body = "\n".join(update.get(f, getattr(opinion, f)) for f in _FIELDS if isinstance(getattr(opinion, f), str))
    return opinion.model_copy(update={**update, "basis": tuple(cited_ids(body))}), notes, failed


_SENT_WITH_END = re.compile(r"[^。！？；;\n]+[。！？；;]?")


def _drop_numbers(opinion: Opinion, failed: Sequence[float]) -> Opinion:
    """退回后算式仍验不过的数：删掉它所在的那一小段，同一句里的判断留下；删不出就删这一句（§333 需求 11）。
    <statement> 整块处理，不拆坏标记；删完一个字都不剩时保留原文（审查 12-02：以前一句话的回答会被删成"没答上来"）。"""
    from mirobody.kernel.citations import parse

    from ironm_agent.checks import _STATEMENT, ANY_REF, trim
    from ironm_agent.numbers import cn_digits, written_numbers

    def has(part: str) -> bool:
        got = written_numbers(cn_digits(ANY_REF.sub("", part)))
        return any(abs(v - x) < 1e-9 for v in got for x in failed)

    def fix(m: re.Match[str]) -> str:
        sentence = m.group(0)
        if not has(sentence):
            return sentence
        return trim(sentence, lambda part: not has(part), label=True) or ""

    def block(m: re.Match[str]) -> str:
        seg = next((x for x in parse(m.group(0)) if x.statement), None)
        if seg is None or not has(seg.text):
            return m.group(0)
        left = trim(seg.text, lambda part: not has(part))
        cite = "".join(f"[{c}]" for c in seg.cites)
        return f"<statement>{left}<cite>{cite}</cite></statement>" if left else ""

    def clean(text: str) -> str:
        kept: list[str] = []

        def hold(m: re.Match[str]) -> str:
            kept.append(block(m))
            return chr(0xE000 + len(kept) - 1)  # 占位用私用区字符：不带数字、不是句末

        out = _SENT_WITH_END.sub(fix, _STATEMENT.sub(hold, text))
        out = re.sub("[\ue000-\uefff]", lambda m: kept[ord(m.group()) - 0xE000], out)
        return out if re.search(r"[一-鿿]", ANY_REF.sub("", out)) else text

    update = {f: clean(getattr(opinion, f)) for f in _FIELDS if isinstance(getattr(opinion, f), str)}
    return opinion.model_copy(update=update)


def _cited(opinion: Opinion, evidence: Evidence, text: str, trace: dict[str, Any],
           library: Library | None = None) -> Opinion:  # fmt: skip
    """能对上的出处由代码补上（§165），省一次退回模型；这一轮没查到的到整个依据库里找（library，§359）。"""
    if not opinion.speak or not opinion.answer:
        return opinion
    from ironm_agent.kcal_fix import fix_kcal

    # 热量对不上、说到了菜单库里的餐品：代码按菜单算合计，登记成出处（§291 需求 3），不退回模型
    answer, added, fixed = fix_kcal(opinion.answer, calcs=evidence.calcs, entries=evidence.entries, question=text)
    if fixed:
        evidence.calcs.update(added)
        trace["kcal_fixed"] = trace.get("kcal_fixed", 0) + fixed
    before = answer.count(EXPERIENCE)
    from_kb: dict[str, Entry] = {}
    answer = autocite(answer, support=evidence.support, entries=evidence.entries,
                      question=text, calcs=evidence.calcs, library=library, added=from_kb)  # fmt: skip
    if from_kb:  # 从依据库里补上的资料：和查到的一样进出处、进"依据与来源"（§359，运行记录只记个数）
        evidence.entries.update(from_kb)
        trace["kb_cited"] = trace.get("kb_cited", 0) + len(from_kb)
    if answer == opinion.answer:
        return opinion
    trace["autocited"] = trace.get("autocited", 0) + 1
    if (auto := answer.count(EXPERIENCE) - before) > 0:  # 代码自动标成经验的句数（§333 需求 2）
        trace["auto_exp"] = trace.get("auto_exp", 0) + auto
    return opinion.model_copy(update={"answer": answer, "basis": tuple(cited_ids(answer))})


def _numbers_in(opinion: Opinion) -> int:
    from ironm_agent.checks import ANY_REF
    from ironm_agent.numbers import written_numbers

    return sum(len(written_numbers(ANY_REF.sub("", str(getattr(opinion, f) or "")))) for f in _FIELDS)


def _repair_counts(before: Opinion, after: Opinion, trace: dict[str, Any]) -> None:
    """硬改改了多少（§333 需求 2，只记个数）：删掉了几个数、几句改标成经验。"""
    lost = _numbers_in(before) - _numbers_in(after)
    relabeled = sum(str(getattr(after, f) or "").count(EXPERIENCE) - str(getattr(before, f) or "").count(EXPERIENCE)
                    for f in _FIELDS)  # fmt: skip
    trace["repair_dropped"] = trace.get("repair_dropped", 0) + max(0, lost)  # 累加：前面删验不过的数也算（审查 12-02）
    trace["repair_relabeled"] = trace.get("repair_relabeled", 0) + max(0, relabeled)
    if TRAINING.search(before.body()) and not TRAINING.search(after.body()):  # 删掉的是组数次数：安全核对要知道（§359）
        trace["dropped_training"] = True


def _repaired(opinion: Opinion, evidence: Evidence, text: str) -> Opinion:
    """repair 回答：对不上的数所在的那一小段删掉、判断留下，对不上的个人数据句删掉（§273、§359）。"""
    fields = {
        f: repair(
            getattr(opinion, f),
            support=evidence.support,
            entries=evidence.entries,
            question=text,
            calcs=evidence.calcs,
        )
        for f in _FIELDS
    }
    body = "\n".join(fields.values())
    if not body.strip():
        return opinion.model_copy(update={"speak": False, "reason": "没能给出意见"})
    return opinion.model_copy(update={**fields, "basis": tuple(cited_ids(body))})


def _salvage(content: str, fields: Sequence[str]) -> dict[str, Any] | None:
    """JSON 坏了时，尽量把文字字段取出来。"""
    out: dict[str, Any] = {}
    for k in fields:
        m = re.search(rf'"{k}"\s*:\s*"((?:[^"\\]|\\.)*)"', content)
        if m:
            try:
                out[k] = json.loads(f'"{m.group(1)}"')
            except json.JSONDecodeError:
                continue
    if "answer" not in out:  # 输出被截断、answer 没写完（§268）：取到最后一个整句，别因为格式回"没答上来"
        m = re.search(r'"answer"\s*:\s*"((?:[^"\\]|\\.)*)$', content)
        whole = re.match(r"(?s)(.*[。！？!?])", m.group(1)) if m else None
        if whole and len(whole.group(1)) >= 6:
            with contextlib.suppress(json.JSONDecodeError):
                out["answer"] = json.loads(f'"{whole.group(1)}"')
    return out or None


def _prose(content: str) -> dict[str, Any] | None:
    """没按 JSON 写、但写的就是一段回答（§165）：照正文用，不退回整段重写。像 JSON 的残片不算。"""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    if len(text) < 6 or "{" in text[:40] or '"answer"' in text or _NOT_ANSWER.match(text):
        return None
    cjk = sum("\u4e00" <= ch <= "\u9fff" for ch in text)
    if cjk < 4 or cjk < len(text.replace(" ", "")) * 0.4 or text.rstrip().endswith(("：", ":")):
        return None  # 英文报错、代码、只说了"接下来要做什么"的半句：不算回答
    return {"answer": text}


_NOT_ANSWER = re.compile(r"(?:我先|让我|我来|先查|查一下|稍等|正在|好的，我(?:先|来)|error|Error|ERROR|Traceback)")


def _parse(role: Role, content: str, question: str = "") -> Opinion | None:
    fields = _FIELDS
    raw = parse_json(content) or _salvage(content, fields) or _prose(content)
    if raw is None:
        return None
    if is_slots(raw):  # 按分段写的：由代码拼成正文、按问题类型限长（§38）
        raw = {**raw, "answer": assemble(raw, question)}
    data: dict[str, Any] = {k: raw.get(k) for k in ("general", *fields) if k in raw}
    for k in ("options", "follow_up"):  # §259：结构化的推荐、待跟进，不进正文
        if isinstance(raw.get(k), list):
            data[k] = tuple(x for x in raw[k] if isinstance(x, dict))
    if data.get("follow_up"):  # §412：回访那句在模型原来写的回答里找得到就记下，回答后面被删改了也认
        from ironm_agent.memory_extract import norm

        wrote = norm("".join(str(v) for k, v in raw.items() if k not in ("options", "follow_up", "check")))
        data["follow_up"] = tuple({**{k: v for k, v in x.items() if k != "_seen"},
                                   "_seen": len(norm(str(x.get("quote") or ""))) >= 2 and norm(str(x.get("quote") or "")) in wrote}
                                  for x in data["follow_up"])  # fmt: skip
    if raw.get("urgent") is True:  # §335 需求 1
        data["urgent"] = True
    if raw.get("check"):  # §270：核对不进正文
        c = raw["check"]
        data["check"] = "\n".join(map(str, c)) if isinstance(c, list) else str(c)
    data["speak"] = True  # 被请到就要回答，模型说"不发言"也不算
    for k in fields:
        if k in data and not isinstance(data[k], str):
            data[k] = "" if data[k] is None else str(data[k])
        if isinstance(data.get(k), str):
            data[k] = bracket_refs(data[k])  # 圆括号写的出处编号（§375）
    body = "\n".join(str(data.get(k) or "") for k in fields)
    data["basis"] = tuple(cited_ids(body))
    try:
        return Opinion.model_validate({"role": role, **data}, strict=False)
    except ValidationError:
        return None


_PATCH_ASK = (
    "（系统核对，不是用户说的；用户看不到你上一版和这条。直接改正，回答里不提格式、不道歉）"
    "下面这些句子要改。只把要改的句子改好交回来，不用重写整段，"
    '只输出 JSON：{"fixes": [{"old": "照抄回答里要改的那一整句", "new": "改好的整句"}]}。'
    "改法照核对说的：数字照资料、计算或数据写，句末补上出处；说不准的删掉（new 写空字符串）。要改的："
)


PATCH_S = 15.0  # 改句最多等几秒（§293；§359 需求 11 从 4 秒改成 8 秒，需求 21 改成 15 秒：不限时改句要 3–16 秒，超时就由代码删数）
PATCH_SOURCES = 6000  # 改句时带的出处最多多少字
_PATCH_SYSTEM = (
    "你是健身管家 IronM。下面是你刚才给用户的回答，系统核对时有几句的数字对不上出处。只改被指出的那几句，按要求的 JSON 交回。\n"
    "出处写法：用到资料句末写〔K编号〕，用到档案或计算结果写〔C编号〕，不带数的判断和做法凭经验说的写〔经验〕（经验句不能带数）；自己加减乘除算出来的数，数后面写〔算：391+289〕"
    "（式子里只写下面出处里有的数）；估计的数写〔估：按什么估〕；他本人的数据、连锁店菜单里的餐品热量不能估。查不到的数就不写。"
)


PATCH_SPARE = 2.0  # 改句等到离作答总时限还剩几秒为止：留给代码修句和收尾（§359 需求 21）


def patch_wait(deadline: float | None, now: float) -> float:
    """这次改句最多等几秒：PATCH_S，且不超过离作答总时限还剩的（减去收尾的）；不够 1 秒就不等（§359 需求 21）。"""
    left = PATCH_S if deadline is None else min(PATCH_S, deadline - now - PATCH_SPARE)
    return left if left >= 1.0 else 0.0


async def _ask_patch(llm: LLM, messages: list[dict[str, Any]], wait: float = PATCH_S) -> Any:
    """退回改句（§293）：超过 wait 秒不等（撞上作答总时限整轮就没了，宁可由代码修句）。"""
    if wait <= 0:
        raise TimeoutError
    return await asyncio.wait_for(llm.chat("expert", messages, json_mode=True), wait)


def _patch_messages(question: str, answer: str, ask: str, evidence: Evidence) -> list[dict[str, Any]]:
    """改句只发要用的（§293 需求 4）：他的问题、这条回答、这一轮能用的出处、要改的地方，不重发整段对话。"""
    lines: list[str] = []
    left = PATCH_SOURCES
    for key, text in [*evidence.calcs.items(), *((k, e.as_evidence()) for k, e in evidence.entries.items())]:
        line = f"〔{key}〕{text[:300]}"
        if left - len(line) < 0:
            break
        lines.append(line)
        left -= len(line)
    # 退回的要求放最前面（开头写明是系统核对，§156），后面是他的问题、这条回答和能用的出处
    user = f"{ask}\n\n他的问题：{question}\n\n你刚才的回答：\n{answer}\n\n这一轮能用的出处：\n" + "\n".join(lines)
    return [{"role": "system", "content": _PATCH_SYSTEM}, {"role": "user", "content": user}]


_MARKS = re.compile(r"〔[^〔〕]{1,12}〕|</?statement>|<cite>.*?</cite>|\s")

_LOOKUP_ASK = (
    "（系统核对，不是用户说的；用户看不到你上一版和这条。直接改正，回答里不提格式、不道歉）"
    "下面这些数找不到出处，照现在这样结论会被删掉：要用这些数，先用工具查到再写（工具列表里没有能查的，先用 load_skill "
    "装对应的规程再查）；查不到就不写这个数，只说判断。改好后按原来的 JSON 格式交完整的回答。找不到出处的："
)


_KCAL_TOOLS = ("chain_menu", "nutrition_calc")  # 热量查得到的地方：连锁店菜单、食物库（§273）


def _lookup_ask(toolbox: Toolbox, problems: Sequence[str]) -> str:
    """退回去查的那句话（§273）。缺出处的是热量时，把查菜单、算营养的工具直接开给它并点名：
    只叫它自己去装规程，它常常不装（11-25 真实模型：麦当劳追问退回后仍只查了依据库）。"""
    extra = ""
    if any("热量" in p for p in problems):
        toolbox.open_pro(_KCAL_TOOLS)
        have = [n for n in _KCAL_TOOLS if any(x.get("function", {}).get("name") == n for x in toolbox.schemas())]
        if have:
            extra = f"热量用 {'、'.join(have)} 查（连锁店的餐品用 chain_menu，把几样写进 pick 由它算合计；家常菜用 nutrition_calc）。"
    return _LOOKUP_ASK.replace("找不到出处的：", extra + "找不到出处的：") + json.dumps(list(problems), ensure_ascii=False)


def conclusion_lost(before: Opinion, after: Opinion) -> bool:
    """代码硬改会让结论丢掉吗（§273）：回答删光了，或者原来第一句的开头不在改后的回答里。"""
    if not after.speak or not after.answer.strip():
        return True
    first = next((x for x in sentences(re.sub(r"<statement>|</statement>|<cite>.*?</cite>", "", before.answer)) if x.strip()), "")
    head = _bare(first)[:8]
    return bool(head) and head not in _bare(after.answer)


def _bare(text: str) -> str:
    return _MARKS.sub("", text).rstrip("…。；！？.")


def _locate(answer: str, old: str) -> str | None:
    """改句里的原句在回答里是哪一句：先找一字不差的；再去掉出处标记、空白比（复核 11-05：
    核对只给了句子开头 30 个字，模型可能照着抄、或抄时漏了出处标记），开头对得上 8 个字以上才算。"""
    if old and old in answer:
        return old
    key = _bare(old)
    if len(key) < 8:
        return None
    hits = [x for x in sentences(answer) if _bare(x) == key or _bare(x).startswith(key)]
    return hits[0].rstrip("\n") if len(hits) == 1 else None


def _patched(
    role: Role, opinion: Opinion, content: str, question: str, trace: dict[str, Any] | None = None
) -> Opinion | None:
    """核对退回后交回的改句（§156）：逐句替换进原回答；交回的是整段回答时照整段用；什么都没用上时返回 None。
    trace["patch"] 记下结果：读不出、整段、套上了、一句都没对上（以后查硬改的原因用）。"""
    trace = trace if trace is not None else {}
    raw = parse_json(content)
    if raw is None:
        trace["patch"] = "unreadable"
        return None
    if "fixes" not in raw:  # 又整段写了：照整段处理（和整段重写时一样，先合并写了两遍的）
        trace["patch"] = "whole"
        whole = _parse(role, content, question)
        return (
            whole.model_copy(update={f: merge_echoes(getattr(whole, f)) for f in _FIELDS})
            if whole
            else None
        )
    answer = opinion.answer
    fixes = [x for x in raw.get("fixes") or [] if isinstance(x, dict)]
    for fix in fixes:
        old, new = str(fix.get("old") or ""), bracket_refs(str(fix.get("new") or ""))
        if (found := _locate(answer, old)) is not None:
            if not new.strip():  # 要删的只给了半句：整句删掉，免得前后拼成半截句（§408 B15）；整行的连换行一起去
                found = next((x.rstrip("\n") for x in sentences(answer) if found in x), found)
                found = m.group(0) if (m := re.search(rf"(?m)^{re.escape(found)}\n?", answer)) else found
            answer = answer.replace(found, new, 1)
    answer = after_cut(opinion.answer, answer)  # 删过的条目重新编号、收拾残句（§383）
    if answer == opinion.answer:
        trace["patch"] = "no_match" if fixes else "empty"
        return None
    trace["patch"] = "applied"
    return opinion.model_copy(update={"answer": answer, "basis": tuple(cited_ids(answer))})


_BETWEEN = r"(?:〔[^〔〕]*〕|<cite>[^<]*</cite>|</?statement>)*"  # 中间夹着的出处标记（§379）
_ORPHAN = re.compile(rf"([。！？；;])({_BETWEEN})[，,、；;]+|[，,、]+({_BETWEEN})([。！？])|，，+|。。+")


def tidy(text: str) -> str:
    """删掉核对不过的句子、分句后留下的断句（"急诊。，按 R10b""；，"）收拾干净（§268）；中间夹着出处标记的也算，标记留着（§379）。"""
    def fix(m: re.Match[str]) -> str:
        if m.group(1):
            return m.group(1) + m.group(2)
        if m.group(4):
            return m.group(3) + m.group(4)
        return m.group(0)[0]

    out = _ORPHAN.sub(fix, _FIELD_TALK.sub("", _LABEL.sub("", text).replace("**", "")))
    return re.sub(r"(?m)^[，,、；;]+", "", out)


# 回答里漏出的格式字段说明（12-10 Q09 末尾"ask 留空"）：整段删掉（§402）
_FIELD = r"(?<![A-Za-z])(?:answer|reason|steps|alert|next|ask|check)(?![A-Za-z])\s*(?:字段)?\s*(?:留空|为空|不写|空着)"
# 没按 JSON 写、行首带段名的（"steps:""ask:"），网页也不认加粗星号（§408 V11a）
_LABEL = re.compile(r"(?m)^[ \t]*(?:answer|reason|steps|alert|next|ask|check|options)[ \t]*[:：][ \t]*")
_FIELD_TALK = re.compile(rf"[（(]{_FIELD}[）)]|{_FIELD}[，。；]?")


def _settled(opinion: Opinion, desk: Desk | None, trace: dict[str, Any]) -> Opinion:
    """收拾删句留下的断句（§268）。说没说做了不再按文字删：做没做只看工具结果（§296）。"""
    if opinion.speak and (card := _diet_card(desk)):  # 卡片外的菜换成卡片里的（§394）
        from ironm_agent.diet_compose import on_card

        fixed, n = on_card(opinion.answer, card)
        if n:
            trace["off_card"] = n
            opinion = opinion.model_copy(update={"answer": fixed})
    if opinion.speak and any(tidy(getattr(opinion, f)) != getattr(opinion, f) for f in _FIELDS):
        opinion = opinion.model_copy(update={f: tidy(getattr(opinion, f)) for f in _FIELDS})
    return opinion


def experience_share(text: str) -> float:
    """标〔经验〕的句子占比（运行框架用：过半说明知识库缺这块）。"""
    all_ = sentences(text)
    return round(sum(EXPERIENCE in x for x in all_) / len(all_), 2) if all_ else 0.0


async def _run_calls(calls: Sequence[Any], toolbox: Toolbox, trace: dict[str, Any]) -> list[str]:
    """执行一次回复里的全部工具调用（§165）：查询同时跑，交计划、记录这类动作按先后跑；结果按调用的顺序交回。
    查询次数不够全部同时跑时照原来一个个跑（用完了的那几个告诉它查询次数已用完）。"""
    out: list[str | None] = [None] * len(calls)
    lookups = [i for i, c in enumerate(calls) if not toolbox.is_action(c.name)]
    if trace.get("late"):
        for i in lookups:
            out[i] = LATE
        lookups = []
    looks = [i for i in lookups if calls[i].name not in ONE_BY_ONE]
    counted = sum(1 for i in looks if calls[i].name in COUNTED)  # 占查询次数的
    if len(looks) > 1 and toolbox.evidence.queries + counted <= MAX_QUERIES:
        trace["parallel"] = trace.get("parallel", 0) + len(looks)
        for i, got in zip(looks, await asyncio.gather(*(toolbox.run(calls[i]) for i in looks)), strict=True):
            out[i] = got
    for i, call in enumerate(calls):
        if out[i] is not None:
            continue
        if not toolbox.is_action(call.name) and toolbox.evidence.queries >= MAX_QUERIES:
            trace["exhausted"] = True
            out[i] = "查询次数已用完。请根据已有依据作答，直接输出 JSON。"
        else:
            out[i] = await toolbox.run(call)
    return [x or "" for x in out]


async def _loop(
    spec: RoleSpec,
    messages: list[dict[str, Any]],
    toolbox: Toolbox,
    llm: LLM,
    text: str,
    today: date | None = None,
    trace: dict[str, Any] | None = None,
    *,
    question: str = "",
    deadline: float | None = None,
) -> Opinion:
    """deadline：作答总时限到点的 time.perf_counter()，改句不等过它（§359 需求 21）。"""
    trace = trace if trace is not None else {}
    fixes = 0
    rounds = 0
    desk = toolbox.actions
    offered = bool(toolbox.schemas())  # 有工具才提供；装了规程会多出动作工具，所以每轮重新取
    only_actions = False  # 往返到上限后：不再查，只留动作工具，查好的计划、记录还能交上来
    began = time.perf_counter()
    while True:
        rounds += 1
        trace["rounds"] = rounds
        if not trace.get("late") and offered and time.perf_counter() - began > SOFT_S:
            trace["late"] = True  # 慢了：只留动作工具（没有就不给工具），逼它作答（§165）
            only_actions = desk is not None and bool(desk.schemas())
            offered = only_actions
        offer = desk.schemas() if only_actions and desk is not None else toolbox.schemas()
        tools = (offer or None) if offered else None
        reply = await llm.chat("expert", messages, tools=tools, json_mode=tools is None)
        # 装了动作类规程的那一轮多给两次往返：交了被退回还能改了再交（§120）
        limit = MAX_ROUNDS + 2 if desk is not None and desk.unlocked - set(ALWAYS) else MAX_ROUNDS
        if reply.tool_calls:
            if rounds > limit + 3:  # 已经不给工具了还要查：放弃，不无限循环
                return Opinion(role=spec.role, speak=False, reason="一直在查询，没能给出意见")
            if rounds > limit:
                trace["forced"] = True
                messages.append(reply.as_message())
                # 排计划要查好几样：到上限时查好的还没交（真实模型回放 11-03），再给两轮只交不查
                grace = desk is not None and rounds <= limit + 2 and bool(desk.schemas())
                for call in reply.tool_calls:
                    if grace and toolbox.is_action(call.name):
                        result = await toolbox.run(call)
                    else:
                        result = ("不要再查了：要交的计划、记录现在用动作工具交，然后按 JSON 回答。" if grace
                                  else "不要再查了，直接按 JSON 回答。")  # fmt: skip
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
                only_actions = grace and rounds < limit + 2 and not (desk is not None and desk.repeated)  # §317
                offered = only_actions  # 只留动作工具；再往后不提供工具，逼它作答
                continue
            messages.append(reply.as_message())
            since = len(desk.trace) if desk is not None else 0
            for call, result in zip(reply.tool_calls, await _run_calls(reply.tool_calls, toolbox, trace), strict=True):
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
            # 他只是要记一下、都记成了：系统写的那句就是回答，不再调模型（§284）
            if desk is not None and desk.only_recorded([(c.name, c.arguments or {}) for c in reply.tool_calls], since):
                trace["record_only"] = True
                return Opinion(role=spec.role, speak=True, answer="")
            if desk is not None and desk.repeated:  # 原样重交了已出的预览：下一次不给工具，直接写回答（§317）
                trace["repeat"] = True
                offered = only_actions = False
            continue
        opinion = _parse(spec.role, reply.content, question)
        mark_notes: list[str] = []
        calc_failed: list[float] = []
        if opinion is not None:  # 同一件事写了两遍（普通句子 + 带编号的标记）：先合并再核对
            opinion = opinion.model_copy(
                update={f: merge_echoes(getattr(opinion, f)) for f in _FIELDS}
            )
            opinion, mark_notes, calc_failed = _resolve_marks(opinion, toolbox.evidence, text, trace)
            assert opinion is not None
            opinion = _cited(opinion, toolbox.evidence, text, trace, toolbox.sources_for)
        if opinion is not None and desk is not None and rounds < limit:  # 提醒后还要留一轮能调工具
            # 刚确认了条件却没交计划、说了改却没改：提醒一次，让它调用工具或改口（§120）
            nudge = desk.followup(opinion.body())
            if nudge is not None:
                trace["nudged"] = True
                offered = bool(toolbox.schemas())
                messages.append({"role": "assistant", "content": reply.content})
                messages.append({"role": "user", "content": nudge})
                continue
        if opinion is not None and "nums" not in trace:  # 第一次核对时回答里有几个数：打回率、硬改率的分母（§333 需求 2）
            trace["nums"] = _numbers_in(opinion)
        if opinion is None:  # 记下格式失败的样子（§268：查偶发"没答上来"），不记内容
            trace["format_fail"] = {"len": len(reply.content), "json": reply.content.lstrip().startswith(("{", "```")),
                                    "answer_key": '"answer"' in reply.content}  # fmt: skip
        problems = (
            ["输出不是规定格式的 JSON"]
            if opinion is None
            else problems_of(opinion, toolbox.evidence, text, _diet_card(desk))
        )
        if problems and mark_notes:  # 算式、估计对不上的：说清哪个数、哪一步（§293）
            problems = [*mark_notes, *problems]
        elif opinion is not None and calc_failed and not problems:  # 算式验不过：单这一条也退回（§333 需求 11）
            problems = list(mark_notes)
        if not problems and opinion is not None:
            return _settled(opinion, desk, trace)
        if fixes == 0:
            trace["checks"] = problem_kinds(problems)  # 只留类别，问题原文里可能有回答片段
            if opinion is not None:  # 对不上的数各属于哪一类（§256，只记个数）
                ev = toolbox.evidence
                trace["loose_src"] = loose_sources(opinion.answer, entries=ev.entries, calcs=ev.calcs, support=ev.support,
                                                   question=text, found=[r for *_, r in toolbox.said])  # fmt: skip
                trace["loose"] = loose_kinds(opinion.answer, entries=ev.entries, calcs=ev.calcs, support=ev.support,
                                             question=text, found=[r for *_, r in toolbox.said])  # fmt: skip
            trace["fixed"] = True
        if fixes >= 1:
            if opinion is None:
                return Opinion(role=spec.role, speak=False, reason="没能给出规定格式的意见")
            repaired = _repaired(opinion, toolbox.evidence, text)
            if not trace.get("lookup") and conclusion_lost(opinion, repaired):  # §273：先回去查一次
                trace["lookup"] = True
                messages.append({"role": "assistant", "content": reply.content})
                messages.append({"role": "user", "content": _lookup_ask(toolbox, problems)})
                offered = bool(toolbox.schemas()) and not trace.get("late")
                only_actions = False
                continue
            trace["repaired"] = True
            _repair_counts(opinion, repaired, trace)
            _log.info(
                "expert opinion repaired: role=%s problems=%d", spec.role.value, len(problems)
            )
            return _settled(repaired, desk, trace)
        fixes += 1
        messages.append({"role": "assistant", "content": reply.content})
        # 回答读得出来：只让它把被指出的那几句改好交回来，不整段重写（§156）
        if opinion is not None:
            ask = _PATCH_ASK + json.dumps(problems, ensure_ascii=False)
            messages.append({"role": "user", "content": ask})
            sid = toolbox.step("核对出处和数字")
            began = time.perf_counter()
            try:  # 只发要改的和能用的出处、限时（§293 需求 4）：超时由代码修
                patch = await _ask_patch(llm, _patch_messages(question or text, opinion.answer, ask, toolbox.evidence),
                                         patch_wait(deadline, time.perf_counter()))  # fmt: skip
            except (ModelUnavailable, TimeoutError):  # 改句没要到：照原来改不好时的做法由代码修正
                patch = None
                trace["patch_timeout"] = True
            finally:
                toolbox.step_done(sid, ok=True)
                trace["patch_ms"] = int((time.perf_counter() - began) * 1000)  # 改句用了多久（§362 需求 6，只记毫秒）
            rounds += 1
            trace["rounds"] = rounds
            if patch is None:
                trace["patch"] = "no_reply"
            fixed = _patched(spec.role, opinion, patch.content, question, trace) if patch else None
            trace["patched"] = fixed is not None and fixed is not opinion
            opinion, more, still_failed = _resolve_marks(fixed or opinion, toolbox.evidence, text, trace)
            assert opinion is not None
            from ironm_agent.checks import mislabeled

            still_failed += [v for v, _ in mislabeled(opinion.body(), toolbox.evidence.support, toolbox.evidence.rows)]
            if still_failed:  # 退回后算式还验不过、指标还说错：删这个数、留判断（§333 需求 11、§336 需求 1）
                dropped = _drop_numbers(opinion, still_failed)
                _repair_counts(opinion, dropped, trace)
                opinion = dropped
                trace["calc_dropped"] = len(still_failed)
                more = []
            opinion = _cited(opinion, toolbox.evidence, text, trace, toolbox.sources_for)
            still = problems_of(opinion, toolbox.evidence, text, _diet_card(desk))
            if still and more:
                still = [*more, *still]
            if not still:
                return _settled(opinion, desk, trace)
            trace["still"] = problem_kinds(still)  # 改完还剩哪类问题（只留类别）
            repaired = _repaired(opinion, toolbox.evidence, text)
            if conclusion_lost(opinion, repaired):  # §273：结论要丢、回答要删光：先带工具回去查一次
                trace["lookup"] = True
                messages.append({"role": "assistant", "content": patch.content if patch else reply.content})
                messages.append({"role": "user", "content": _lookup_ask(toolbox, still)})
                offered = bool(toolbox.schemas()) and not trace.get("late")
                only_actions = False
                continue
            trace["repaired"] = True
            _repair_counts(opinion, repaired, trace)
            _log.info(
                "expert opinion repaired: role=%s problems=%d", spec.role.value, len(problems)
            )
            return _settled(repaired, desk, trace)
        messages.append(
            {
                "role": "user",
                "content": "（系统核对，不是用户说的；用户看不到你上一版和这条。直接改正，回答里不提格式、不道歉）"
                "这些地方要改，改正后只输出 JSON：" + json.dumps(problems, ensure_ascii=False),
            }
        )
