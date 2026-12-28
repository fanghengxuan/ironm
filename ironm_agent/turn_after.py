"""答完之后做的（spec §483 第 3 步，从 plugin.py 搬来）：存推荐和回访、记状态、整理记忆、写摘要、读身体情况、更新习惯。

多数在后台跑，失败只记日志、不影响回答；先后由 plugin.py 排。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import (
    Mapping,
    Sequence,
)
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from ironm_agent.casefile import Snapshot
from ironm_agent.illness import summary_line as illness_line
from ironm_agent.llm import LLM
from ironm_agent.memory import (
    USER,
    user_lines,
    whole,
)
from ironm_agent.memory_extract import (
    Extraction,
    changes_of,
    extract,
    held_line,
    validate,
)
from ironm_agent.memory_prefs import refresh as refresh_prefs
from ironm_agent.memory_recheck import ENDED, SAID, candidates, healed, recheck
from ironm_agent.memory_store import Item, MemoryStore, StaleMemory
from ironm_agent.memory_view import for_extract
from ironm_agent.metrics import GOALS
from ironm_agent.options import brief, resolve
from ironm_agent.session_summary import (
    Summary,
    promises,
    summarize,
)
from ironm_agent.session_summary import due as summary_due
from ironm_agent.turn_notes import (
    SHORT_MIN,
    shorten,
)

if TYPE_CHECKING:
    from ironm_agent.plugin import IronMAgent

_log = logging.getLogger("ironm_agent.run")
_SUPPLEMENT = re.compile(r"肌酸|蛋白粉|乳清|补剂|生物素|维生素|鱼油|保健品|药")


def _about(snapshot: Snapshot) -> str:
    """读身体情况时带的基本情况：年龄、性别、目标。"""
    p = snapshot.profile
    age = p.age(snapshot.today) if hasattr(p, "age") else None
    sex = {"male": "男", "female": "女"}.get(str(getattr(p, "sex", "") or ""), "")
    goal = GOALS.get(p.goal, "") if getattr(p, "goal", None) else ""
    return "；".join(x for x in (f"{age} 岁" if age else "", sex, f"目标：{goal}" if goal else "") if x)


async def _offer(agent: IronMAgent, user_id: str, session_id: str, run: dict[str, Any], text: str, answer: str) -> list[dict[str, Any]]:
    """回答里给的几种吃法、替换动作存成带编号的推荐（§259），当场存好，编号给页面出按钮（§261）。存不了不影响回答。"""
    raw_options = (run.get("_offered") or ((), ()))[0]
    if not raw_options:
        return []
    try:
        got = resolve(list(raw_options), f"{text}\n{answer}", datetime.now().astimezone(), session_id)
        stored = await agent._options_store().add(user_id, got) if got else []
    except Exception as e:
        _log.warning("options failed: error_type=%s", type(e).__name__)
        return []
    run["options"] = len(stored)
    return [brief(o) for o in stored]


async def _keep_options(agent: IronMAgent, user_id: str, session_id: str, run: dict[str, Any], text: str, answer: str) -> None:
    """回答里答应要跟进的事记成待跟进（§259）。存不了不影响回答。"""
    raw_follow = (run.get("_offered") or ((), ()))[1]
    try:
        if raw_follow and not await agent._memory_store().paused(user_id):
            items = await agent._memory_store().items(user_id)
            if follow := promises(list(raw_follow), [answer], date.today(), items):
                await agent._memory_store().apply(user_id, follow)
    except Exception as e:
        _log.warning("options failed: error_type=%s", type(e).__name__)


async def _keep_notes(agent: IronMAgent, user_id: str, session_id: str, turn: str, notes: str) -> None:
    """这一轮查到和做了的存原文；太长的另写一份要点，放不下原文时用（§260）。都在回答后的后台做。"""
    try:
        short = ""
        if len(notes) > SHORT_MIN:
            llm = await agent._quiet_llm(user_id)
            short = await shorten(llm, notes) if llm is not None else ""  # 写不出就不存，不拿开头冒充要点（§267）
        await agent._notes_store().put(user_id, session_id, turn, notes, short)
    except Exception as e:  # 留不下不影响已经发出的回答
        _log.warning("turn notes failed: error_type=%s", type(e).__name__)


async def _summarize(agent: IronMAgent, user_id: str, session_id: str, turns: int) -> None:
    """会话摘要（§73 需求 4、6）：3 句以上写第一次，之后每多 4 句更新；答应的事记成待跟进。日志只记条数。"""
    start = time.perf_counter()
    try:
        store = agent._summary_store()
        before = await store.get(user_id, session_id)
        if not summary_due(before, turns):
            return
        memory = agent._memory_store()
        if await memory.paused(user_id):
            return
        lines = await (agent._transcript or whole)(session_id)
        if not lines:
            return
        items = await memory.items(user_id)
        if (llm := await agent._quiet_llm(user_id)) is None:  # 用他自己的模型，没填不写摘要（§167）
            return
        text, follow = await summarize(llm, lines, date.today(), items, before)
        if not text:
            return
        await store.put(user_id, Summary(session_id, text, turns, datetime.now().astimezone()))
        if follow:
            await memory.apply(user_id, follow)
    except Exception as e:  # 写不了不影响已经发出的回答
        _log.warning("session summary failed: error_type=%s", type(e).__name__)
        return
    _log.info("ironm summary %s", json.dumps({"turns": turns, "followups": len(follow),
                                               "ms": int((time.perf_counter() - start) * 1000)}))  # fmt: skip


def _memory_context(agent: IronMAgent, history: list[str]) -> list[str]:
    """后台提取记忆时给的前文：他前面说的话；§166 起作答时不当场记，再带上管家上一句的结尾
    （"还是这样吗""好些了吗"在那里），他回"还是""好了"才知道是在确认哪一条。"""
    lines = user_lines(history)
    coach = next((x for x in reversed(history) if not x.startswith(USER)), "")
    if agent._record_after and coach:
        lines = [*lines, f"（管家上一句的结尾，只用来看懂他这句在回答什么）…{coach[-200:]}"]
    return lines


async def _settle_state(agent: IronMAgent, user_id: str, text: str, run: dict[str, Any], context: Sequence[str] = ()) -> None:
    """作答后写他这句说了自己什么（§114）：管家作答了才写，失败或走了别的路就不写，不按关键词兜底（§163）。
    §166 起作答时不给 record_state：回答发出后在后台由管家读这句话（带上前两句）再记，省作答时的一轮往返。"""
    if run.get("state_by") != "model":
        return
    if not agent._record_after:
        await _apply_said(agent, user_id, run.get("_said_state") or {}, run)
        return
    from types import SimpleNamespace

    from ironm_agent import body_state

    stores = SimpleNamespace(illness=agent._illness_store(), day=agent._day_store(), pain=agent._pain_store(),
                             memory=agent._memory_store())  # fmt: skip
    ill = illness_line(run.get("_ill") or [], date.today(), within=14)
    lines = [*([f"前面：他最近{ill}"] if ill else []), *context]  # 正在生病：他说"好多了"才对得上
    if (llm := await agent._quiet_llm(user_id)) is None:  # 用他自己的模型，没填不读（§167）
        return
    got = await body_state.read_text(user_id, text, date.today(), "在对话里", stores, llm, context=lines)
    if got is not None and (got.day or got.pain or got.illness):
        await agent._coach(user_id, "说了今天的状态", True)  # 首页今天的版本跟着变


async def _apply_said(agent: IronMAgent, user_id: str, told: Mapping[str, Any], run: dict[str, Any]) -> None:
    """管家交的他这句说了自己什么：写生病记录、今日状态、说疼记录（§163：只按交的写，字段不对的跳过）。"""
    from ironm_agent import body_state

    got = await body_state.apply(user_id, told, illness=agent._illness_store(), days=agent._day_store(),
                                 pain=agent._pain_store(), memory=agent._memory_store(),
                                 at=run.get("_at") or datetime.now(UTC))  # fmt: skip
    if got.illness:
        run["illness"] = f"said:{got.illness}"
    if got.day:
        run["day_noted"] = got.day
    if got.pain:
        run["pain_parts"] = len(got.pain)
    if got.day or got.pain or got.illness:
        await agent._coach(user_id, "说了今天的状态", True)  # 首页今天的版本跟着变


async def _remember(
    agent: IronMAgent,
    user_id: str,
    text: str,
    answer: str,
    context: list[str],
    held: Sequence[str] = (),
    state: Sequence[str] | None = None,
    run: dict[str, Any] | None = None,
) -> None:
    """回答发出后提取这一轮的记忆；暂停记忆时不提取。日志只记条数和耗时，不记内容。
    模型不可用、给的不是规定格式时，这句话留着，下一次整理时一起交给模型（§204）。
    state 给了（空列表也算）：同一次调用里把他说的今天的状态也读出来，照 §163 写（§207）。"""
    start = time.perf_counter()
    store = agent._memory_store()
    waiting: list[Any] = []
    out: Any = None
    unsaid: list[str] = []
    try:
        async with agent._locks.setdefault(user_id, asyncio.Lock()):
            if await store.paused(user_id):
                return
            today = date.today()
            # 只给还在用的（§205）：归档的不取，同一件事更早的、早就结束的近况、过期的建议不给
            before = await store.items(user_id, recent=today)
            items = for_extract(before, today)
            if (llm := await agent._quiet_llm(user_id)) is None:  # 用他自己的模型，没填不提取（§167）
                return
            mine = held_line(text, today)
            await store.hold(user_id, mine)  # 先留再整理（§207）：中途断了、重启了，下次照样补记
            kept = await store.held(user_id)
            waiting = [h for h in kept if h.text != mine]  # 前面没记下、留着的话
            out = await extract(llm, items, text, answer, context,
                                [*held, *(h.text for h in waiting)], state)  # fmt: skip
            if not out.failed:  # 失败的话这句已经留着了（§204）
                try:
                    # 等模型的几秒里他自己改过要动的那条：这一轮不写，下次按他改的整理（§512）
                    if {c.id for c in out.changes if c.kind == "status"} & await _touched(store, user_id, before, today):
                        raise StaleMemory
                    await store.apply(user_id, out.changes)  # 生病记录不再从记忆里补记（§163）
                except StaleMemory:  # 要改的那条刚被别处改掉：这一轮不写，话留着下次按最新的整理
                    raise
                except Exception:  # 模型整理过一遍了：写不进去也不再反复补，免得一条坏的卡住后面每一轮
                    await store.release(user_id, [h.id for h in kept])
                    raise
                # §315：近况、待跟进证据对不上时，这一轮这句话留到下一轮再看一次；之前留着的照常放掉（只补一次）。
                # 这一轮本来就在重看之前留着的话时不再留新的：分不清对不上的是哪一句，免得一句接一句往下拖
                keep = out.retry and not waiting
                await store.release(user_id, [h.id for h in kept if not (keep and h.text == mine)])
    except Exception as e:  # 提取失败不影响已经发出的回答
        _log.warning("memory extraction failed: error_type=%s", type(e).__name__)
        return
    finally:
        if out is not None and out.state:  # 同一次调用读出来的今天的状态：记忆写没写成都照写（§207）
            from ironm_agent.body_state import keep_said

            told, unsaid = keep_said(out.state, text)  # 数和哪一侧只认他这句说了的（§412）
            try:
                await _apply_said(agent, user_id, told, run if run is not None else {})
            except Exception as e:
                _log.warning("state write failed: error_type=%s", type(e).__name__)
    stats = {
        "inserted": sum(1 for c in out.changes if c.kind == "insert"),
        "superseded": sum(1 for c in out.changes if c.kind == "status"),
        "rejected": len(out.rejected),
        "failed": bool(out.failed),
        "held": len(waiting),  # 这一轮一起交给模型的、之前留着的话
        "doubted": out.doubted,  # 证据对不上、改记成待确认的（§315）
        "retry": out.retry,  # 这句话留到下一轮再看一次（§315）
        "state": len(out.state),  # 一起读出来的状态有几项（§207）
        "state_unsaid": len(unsaid),  # 他没说、没写的几项（§412）
        "ms": int((time.perf_counter() - start) * 1000),
    }
    _log.info("ironm memory %s", json.dumps(stats))
    await _recheck_old(agent, user_id, llm, text, out)


async def _touched(store: MemoryStore, user_id: str, before: Sequence[Item], recent: date | None = None) -> set[str]:
    """before 里现在已经变了的（他改过、删了、被取代了）。shortcut: 查完到写入还有几毫秒空隙，真撞上过再换成带版本的写入。"""
    now = {x.id: x for x in await store.items(user_id, recent=recent)}
    return {x.id for x in before if now.get(x.id) != x}


async def _recheck_old(agent: IronMAgent, user_id: str, llm: LLM, text: str, out: Extraction) -> None:
    """核对以前记的还成不成立（§487）。不看这一轮有没有记下新的："孩子住校了""膝盖没感觉"常常不会记成新记忆。
    没有长期情况在记着就不调模型；出错不影响记忆。"""
    if out.failed:  # 模型刚用不了：不再多等一次
        return
    try:
        store = agent._memory_store()
        items = await store.items(user_id)
        found = await recheck(llm, candidates(items), text)
        touched = await _touched(store, user_id, items) if found else set()
        for x, data in found:
            if x.id in touched:  # 等模型时他自己改过、删了：以他的为准（§512）
                continue
            if data["doubt"]["as"] == SAID and x.category == "injury":  # 他直说好了：记成已好，不再追问（§506）
                await store.apply(user_id, healed(x, items))
                continue
            if data["doubt"]["as"] == SAID:  # 别的长期情况：照"已经不是这样"处理，原来那条不丢
                data["doubt"]["as"] = ENDED
            await store.set_fields(user_id, x.id, x.category, data, x.key)
    except Exception as e:
        _log.warning("memory recheck failed: error_type=%s", type(e).__name__)


async def _after_answer(agent: IronMAgent, user_id: str, text: str, run: dict[str, Any], said: Mapping[str, Any]) -> None:
    """回答后既要记今天的状态、又要整理记忆（§114、§166）：合成一次模型调用（§207）。
    他暂停了记忆就只读状态（记忆不整理、不留话）。"""
    history = list(said.get("history") or [])
    if await agent._paused(user_id):
        await _settle_state(agent, user_id, text, run, history)
        return
    ill = illness_line(run.get("_ill") or [], date.today(), within=14)
    await _remember(agent, user_id, text, str(said["answer"]), _memory_context(agent, history),
                         state=[f"他最近{ill}"] if ill else [], run=run)  # fmt: skip


async def _remember_now(
    agent: IronMAgent,
    user_id: str,
    text: str,
    answer: str,
    ops: list[dict[str, Any]],
    known: Mapping[str, Any],
    run: dict[str, Any],
    today: date,
) -> bool:
    """单 Agent 在回答里写的记忆：按提取的规则核对后当场写入（spec [2026-10-23] §68）。
    返回是否给出过记忆（写了就不再后台提取）；运行记录只记条数，不记内容。"""
    checked, rejected = validate({"ops": ops}, known, text, answer, today=today)
    run["memory_now"] = len(checked)
    if rejected:
        run["memory_now_rejected"] = len(rejected)
    if not checked:
        return False
    store = agent._memory_store()
    try:
        async with agent._locks.setdefault(user_id, asyncio.Lock()):
            if await store.paused(user_id):
                return True
            changes = changes_of(checked)
            await store.apply(user_id, changes)
        # 生病记录由管家的 said 写（§114），这里不再按记下的内容另开一次；后台兜底提取那条路照旧
    except Exception as e:  # 记不下来不影响回答，后台提取兜底
        _log.warning("memory write failed: error_type=%s", type(e).__name__)
        return False
    return True


async def _read_body(agent: IronMAgent, user_id: str, snapshot: Snapshot) -> None:
    """身体情况（§265 需求 5）：化验、体检报告、用药变了才在后台读一遍，结论写进档案；出错不影响回答。"""
    from ironm_agent.body_reading import (
        BodyReading,
        default_body,
        fingerprint,
        read,
        recent_reports,
    )

    if user_id in agent._body_busy:
        return
    agent._body_busy.add(user_id)
    start = time.perf_counter()
    try:
        store = agent._body or default_body()
        r = snapshot.readings
        reports = await (agent._reports or recent_reports)(user_id, snapshot.today)
        fp = fingerprint(r.labs, reports, r.meds)
        old = await store.get(user_id)
        if fp == (old.fingerprint if old is not None else ""):
            return
        if not fp:  # 化验、报告、用药都删了
            await store.put(user_id, BodyReading("", fingerprint=""))
            return
        if (llm := await agent._quiet_llm(user_id)) is None:  # 用他自己的模型，没填不读（§167）
            return
        got = await read(llm, labs=r.labs, reports=reports, meds=r.meds, about=_about(snapshot),
                         context=await _body_context(agent, user_id, r.labs), search=agent._medical_source(),
                         today=snapshot.today)  # fmt: skip
        if got is None:
            return
        reading, gaps = got
        await store.put(user_id, reading)
        await agent._keep_gaps(user_id, gaps)
        _log.info("body read: items=%d states=%d codes=%d refs=%d ms=%d", reading.text.count("\n- ") + bool(reading.text),
                  len(reading.states), len(reading.codes), len(reading.refs), int((time.perf_counter() - start) * 1000))  # fmt: skip
    except Exception as e:
        _log.warning("body read failed: error_type=%s", type(e).__name__)
    finally:
        agent._body_busy.discard(user_id)


async def _body_context(agent: IronMAgent, user_id: str, labs: Sequence[Any]) -> str:
    """判断抽血条件用：每次抽血前 3 天内练了什么，记忆里说过的补剂。"""
    days = sorted({x.day for x in labs if getattr(x, "day", None)})
    lines: list[str] = []
    if days:
        try:
            logs = [x.log for x in await agent._training_store().workouts(user_id, days[0] - timedelta(days=3))]
        except Exception as e:
            _log.warning("body context workouts unavailable: error_type=%s", type(e).__name__)
            logs = []
        for d in days[-3:]:
            near = [x for x in logs if x.done and 0 <= (d - x.day).days <= 3]
            if near:
                what = "；".join(f"{x.day.isoformat()} {'、'.join(i.exercise for i in x.items[:4]) or x.session}" for x in near)
                lines.append(f"{d.isoformat()} 抽血前 3 天内练了：{what}")
    try:
        items = await agent._memory_store().items(user_id)
        took = [x.content for x in items if x.status == "active" and _SUPPLEMENT.search(x.content)]
        if took:
            lines.append("记忆里说过的补剂和药：" + "；".join(took[:6]))
    except Exception as e:
        _log.warning("body context memory unavailable: error_type=%s", type(e).__name__)
    return "\n".join(lines)


async def _refresh_prefs(agent: IronMAgent, user_id: str, kcal: float | None = None) -> None:
    """训练记录、饮食记录得出的习惯（§17、§261），每天一次，在后台。"""
    from ironm_agent.memory_diet_prefs import refresh as refresh_diet

    try:
        await refresh_prefs(user_id, agent._memory_store(), agent._training_store())
        await refresh_diet(user_id, agent._memory_store(), agent._meals_store(), kcal)
    except Exception as e:  # 出错不影响已经发出的回答
        _log.warning("prefs refresh failed: error_type=%s", type(e).__name__)
