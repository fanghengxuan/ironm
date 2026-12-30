"""作答前读什么、拼什么（spec §483 第 2 步，从 plugin.py 搬来）：档案、今天的情况、本会话上下文，和时间线、天气、联网这些工具。

只读不写：写库、发给用户都不在这里。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import (
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from ironm_agent.actions import (
    DROP_CARD,
    Desk,
)
from ironm_agent.agent import EXTRA_TOOLS
from ironm_agent.attachments import Attachments
from ironm_agent.body_risks import MUST_SAY, said_alarm, said_critical
from ironm_agent.casefile import CaseFile, Risk, Snapshot
from ironm_agent.casefile import build as build_case
from ironm_agent.chat_intent import take as take_intent
from ironm_agent.clarify import (
    CONFIRMED_NOTE,
    HEAD,
    conditions,
)
from ironm_agent.constraints import Context
from ironm_agent.day_state import DayState
from ironm_agent.day_state import lines as day_lines
from ironm_agent.gear import FORM, SCREENING, tiers_of
from ironm_agent.goal import line as target_line
from ironm_agent.harness import missing_readings
from ironm_agent.healthdata import Lab, labs_line, latest_labs
from ironm_agent.illness import (
    Episode,
    due,
    mentions,
    question,
    recovering_days,
)
from ironm_agent.illness import active as active_illness
from ironm_agent.illness import summary_line as illness_line
from ironm_agent.memory import (
    READ_CHAT,
    READ_CHAT_SCHEMA,
    TURNS_MAX,
    USER,
    Conversation,
    Turn,
    chat_line,
    chat_tool,
    earlier,
    fit,
    last_sources,
    recent_chats,
    split_thread,
    thread,
)
from ironm_agent.memory_layers import (
    RECALL,
    RECALL_SCHEMA,
    layers,
    recall_tool,
)
from ironm_agent.memory_store import Item
from ironm_agent.memory_view import Recall
from ironm_agent.metrics import GOALS
from ironm_agent.personal import Personal
from ironm_agent.posture import posture_note
from ironm_agent.progression import target_lines
from ironm_agent.protools.registry import ToolContext
from ironm_agent.provenance import SOURCES_SCHEMA, SOURCES_TOOL, provenance_note
from ironm_agent.render import (
    SOURCES_ID,
)
from ironm_agent.roles import GENERAL, Role
from ironm_agent.safety.refusals import KINDS as REFUSAL_KINDS
from ironm_agent.safety.refusals import RefusalKind
from ironm_agent.session_summary import (
    SHOW,
    SHOW_DAYS,
    Summary,
    fresh,
    with_changes,
)
from ironm_agent.skills import Skill
from ironm_agent.special import flags as special_flags
from ironm_agent.special import rules_text as special_rules
from ironm_agent.tools import Toolbox
from ironm_agent.training import (
    Draft,
    Plan,
    WorkoutLog,
    case_lines,
    parse_plan,
    schedule_line,
    weekday_name,
)
from ironm_agent.turn_actions import CARD_NAMES, CARD_TOOLS, action_handlers
from ironm_agent.turn_checks import (
    CONFIRM_NOTE,
    _replies,
)
from ironm_agent.video_check import video_note

if TYPE_CHECKING:
    from ironm_agent.plugin import IronMAgent

_log = logging.getLogger("ironm_agent.run")
RECENT_DAYS = 14  # 档案、新用户判断看的训练记录
TREND_DAYS = 28  # "最近 7 天和前三周比"要满四周（§332 需求 1，insights.observations）


def _recent(logs: Sequence[WorkoutLog], today: date) -> list[WorkoutLog]:
    return [x for x in logs if (today - x.day).days < RECENT_DAYS]


def default_coach_store() -> Any:
    """管家方案的存储，用线上的（测试里换掉）。"""
    from ironm_agent.web_more import coach_deps

    return coach_deps().store


def _no_ratio(text: str) -> str:
    """档案里参考成数、管家调整原因不带倍数（§397）：模型会照抄"1.5 倍"；依据里照留。"""
    import re

    return re.sub(r"最近 7 天训练量是平时的 [\d.]+ 倍", "最近 7 天练得比平时多", text)


def _load_word(ratio: float) -> str:
    """档案里训练量只写多还是少（§397）：写倍数会被照念，写"感受分×分钟"的数会被照抄；数在依据里。"""
    from ironm_agent.adjust_ref import LOAD_MILD, LOAD_STRONG

    word = ("比平时明显多" if ratio > LOAD_STRONG else "比平时稍多" if ratio > LOAD_MILD
            else "和平时差不多" if ratio >= 0.8 else "比平时少")  # 0.8：Gabbett 甜区下沿，同 adjust_ref
    return f"训练量：最近 7 天{word}"


# 训练量那行是判断今天练多少用的（§397）：12-10 全量 259 个回答里 36 个照念"1.5 倍"，7 个说成"这周"
_LOAD_USE = ("（判断今天练多少用：他问今天练什么、要不要减时最多半句点明，说\"最近 7 天\"不说\"这周\"；"
             "问别的不提）")


def _just_now(at: datetime | None, minutes: int = 30) -> str:
    """管家复盘刚改的（§395）：聊天里先说了今天怎么练、后台才改的，要跟他说一句改了，免得前后对不上。"""
    if at is None or datetime.now(UTC) - at > timedelta(minutes=minutes):
        return ""
    return f"（{at.astimezone():%H:%M} 刚改的：这次聊天里你在这之前说过今天怎么练、和这个不一样的，跟他说一句后来改了、为什么）"


@dataclass(frozen=True)
class Prepared:
    snapshot: Snapshot
    plan: Plan | None
    case: CaseFile


def _tool_context(
    agent: IronMAgent,
    user_id: str,
    snapshot: Snapshot,
    case: CaseFile,
    recall: Recall,
    found: Sequence[Any] | None = None,
) -> ToolContext:
    """专业工具要用的这个人的情况（spec [2026-10-23] §12）；训练计划与记录在工具用到时才读。"""
    store = agent._training_store()

    async def workouts(since: date) -> list[WorkoutLog]:
        return [x.log for x in await store.workouts(user_id, since)]

    weight = snapshot.readings.weight
    return ToolContext.build(
        snapshot.today,
        goal=snapshot.profile.goal,
        weight_kg=max(weight, key=lambda p: p[0])[1] if weight else None,
        kcal_target=next(
            (m.value for m in snapshot.metrics if m.key == "kcal_target" and m.value), None
        ),
        readings=snapshot.readings,
        injured=tuple(dict.fromkeys([*case.injuries, *case.sore])),  # 最近说疼的：排计划、换动作也避开（§158）
        sore=case.sore,
        equipment_items=recall.items,  # 读字段（§150）
        plan=lambda: store.plan(user_id),
        workouts=workouts,
        age=snapshot.profile.age(snapshot.today),
        profile=snapshot.profile,
        found=found,  # 这一轮已经算好的事实（§84），和档案里的指标解读一致
        special=special_flags(snapshot.profile, case.risks, snapshot.today),  # §95
    )


async def _plan_history_lines(agent: IronMAgent, user_id: str, today: date) -> list[str]:
    """档案里计划的时间（§230）：从哪天开始用、改过几次、最近一次是哪天。没有计划、读不到历史时不写。"""
    from ironm_agent.plan_history import history_line

    store = agent._training_store()
    try:
        current = await store.plan(user_id)
        if current is None:
            return []
        line = history_line(await store.plans(user_id), current, today)
    except Exception as e:
        _log.warning("plan history unavailable: error_type=%s", type(e).__name__)
        return []
    return [line] if line else []


async def _trial_lines(
    agent: IronMAgent, user_id: str, plan: Plan | None, recent: list[WorkoutLog], snapshot: Snapshot, items: list[Item]
) -> list[str]:
    """计划里还没有重量记录的动作（§229），带上按基本信息算的建议重量（§249）。
    最近两周的记录里都有重量就不多读；有缺的再往回读 180 天核对。"""
    from ironm_agent.start_weight import LOOKBACK_DAYS, basis_from, trial_lines

    today = snapshot.today

    if not trial_lines(plan, recent, today):
        return []
    try:
        older = await agent._training_store().workouts(user_id, today - timedelta(days=LOOKBACK_DAYS))
    except Exception as e:  # 读不到更早的：不说，免得把练过的动作说成没记录
        _log.warning("older workouts unavailable: error_type=%s", type(e).__name__)
        return []
    try:
        basis = basis_from(snapshot, items)
    except Exception as e:  # 算不出建议重量：照旧只列名字
        _log.warning("start basis unavailable: error_type=%s", type(e).__name__)
        basis = None
    return trial_lines(plan, [x.log for x in older], today, basis)


async def _back(agent: IronMAgent, user_id: str, plan: Plan | None, temps: Sequence[Any], today: date) -> Any:
    """判断停没停练要看更久以前的记录（§525）；读不到当作没停。"""
    from ironm_agent.comeback import back_of
    from ironm_agent.start_weight import LOOKBACK_DAYS

    if plan is None:
        return None
    try:
        older = await agent._training_store().workouts(user_id, today - timedelta(days=LOOKBACK_DAYS))
    except Exception as e:
        _log.warning("older workouts unavailable: error_type=%s", type(e).__name__)
        return None
    return back_of(today, [x.log for x in older], plan, temps)


async def _read_training(
    agent: IronMAgent, user_id: str, today: date
) -> tuple[Plan | None, list[WorkoutLog], date | None]:
    """当前计划、最近四周的训练记录、计划从哪天开始用；读不到时当作没有，不影响作答。
    四周是给"最近 7 天和前三周比"用的（§332 需求 1）；其余地方照旧只看两周，用 _recent 取。"""
    store = agent._training_store()
    try:
        plan, logs = await asyncio.gather(
            store.plan(user_id),
            store.workouts(user_id, today - timedelta(days=max(TREND_DAYS, today.day - 1))),  # 本月几次（§409）
        )
    except Exception as e:
        _log.warning("training unavailable: error_type=%s", type(e).__name__)
        return None, [], None
    since = plan.since if plan else None
    return (plan.plan if plan else None), [x.log for x in logs], since


def _meal_history_tool(agent: IronMAgent, user_id: str, snapshot: Snapshot) -> dict[str, Any]:
    """查往日饮食（§261）：最近几天每天吃了哪几顿、合计和目标比；今天的在档案里。"""
    from ironm_agent.meals import MEAL_HISTORY, MEAL_HISTORY_SCHEMA, history_lines

    by = {m.key: m.value for m in snapshot.metrics}

    async def run(_: Any, args: Mapping[str, Any]) -> str:
        try:
            days = max(1, min(30, int(args.get("days") or 7)))
        except (TypeError, ValueError):
            days = 7
        try:
            rows = await agent._meals_store().since(user_id, snapshot.today - timedelta(days=days))
        except Exception as e:
            _log.warning("meals unavailable: error_type=%s", type(e).__name__)
            return "这次没读到饮食记录，如实说没查到。"
        return history_lines(rows, snapshot.today, days, by.get("kcal_target"), by.get("protein_target"))

    return {MEAL_HISTORY: (MEAL_HISTORY_SCHEMA, run)}


def _sources_tool(agent: IronMAgent, session_id: str) -> dict[str, Any]:
    """他追问上一条回答的数、说法从哪来时，作答的模型调它取上一条的依据与来源（§255 需求 3，§86）。"""

    async def run(_: Any, __: Mapping[str, Any]) -> str:
        return provenance_note(await (agent._sources or last_sources)(session_id, SOURCES_ID))

    return {SOURCES_TOOL: (SOURCES_SCHEMA, run)}


async def _read_city(agent: IronMAgent, user_id: str) -> str:
    """在"我的"里设的城市（§262 补）：只读库，不查天气；读不到为空。"""
    if agent._snapshot is not None:  # 考题注入了假数据：不去读真库
        return ""
    try:
        from ironm_agent.weather import load_place

        city, place = await load_place(user_id)
        return (place.name if place is not None else "") or city
    except Exception as e:
        _log.warning("place unavailable: error_type=%s", type(e).__name__)
        return ""


async def _read_labs(agent: IronMAgent, user_id: str) -> list[Lab]:
    """每项化验最近一次（§255）；读不到时没有这一行，不影响作答。"""
    try:
        if agent._labs is not None:
            return await agent._labs(user_id)
        if agent._snapshot is not None:  # 考题注入了假数据：不去读真库
            return []
        return await latest_labs(user_id)
    except Exception as e:
        _log.warning("labs unavailable: error_type=%s", type(e).__name__)
        return []


async def _read_turns(agent: IronMAgent, session_id: str, text: str) -> list[Turn]:
    if agent._turns is not None:
        return await agent._turns(session_id, text)
    if agent._history is not None:  # 考题：按注入的几行排（读不到 mirobody）
        return []
    return await thread(session_id, text)


async def _conversation(agent: IronMAgent, user_id: str, session_id: str, turns: list[Turn],
                        run: dict[str, Any]) -> Conversation:
    """本会话内容（§254、§260）：篇幅内全用原文，放不下的换成要点和会话摘要，再放不下按重要性去掉；
    最近两天的推荐（§259）。读不到哪样就少哪样，不影响作答。"""
    recent = turns[-TURNS_MAX:]
    options: tuple[str, ...] = ()
    notes: dict[str, tuple[str, str]] = {}
    summary = ""

    async def read_options() -> tuple[str, ...]:
        today = date.today()
        return tuple(x.line(today) for x in await agent._options_store().recent(user_id, today))

    async def read_notes() -> dict[str, tuple[str, str]]:
        ids = [t.turn for t in recent if t.turn]
        return await agent._notes_store().get(user_id, session_id, ids) if ids else {}

    async def read_summary() -> str:
        got = await agent._summary_store().get(user_id, session_id)
        return got.text if got is not None else ""

    got = await asyncio.gather(read_options(), read_notes(), read_summary(), return_exceptions=True)
    for name, value in zip(("options", "notes", "summary"), got, strict=True):
        if isinstance(value, BaseException):
            _log.warning("%s unavailable: error_type=%s", name, type(value).__name__)
    options = got[0] if not isinstance(got[0], BaseException) else ()
    notes = got[1] if not isinstance(got[1], BaseException) else {}
    summary = got[2] if not isinstance(got[2], BaseException) else ""
    conv, log = fit(turns, full={k: v[0] for k, v in notes.items()}, short={k: v[1] for k, v in notes.items()},
                    summary=summary, options=options)  # fmt: skip
    run["context"] = {**log, "options": len(conv.options),
                      "chars": sum(len(t.said) + len(t.answer) for t in conv.turns)}  # fmt: skip
    return conv


async def _target(agent: IronMAgent, user_id: str, snapshot: Snapshot) -> str:
    """目标体重和日期的一句话（排新计划前确认时带上，spec [2026-10-23] §55 需求 2）；读不到时当作没有。"""
    try:
        g = await agent._goal_store().get(user_id)
    except Exception as e:  # 读不到目标不影响作答
        _log.warning("goal read failed: error_type=%s", type(e).__name__)
        return ""
    return target_line(g, snapshot) if g is not None else ""


async def _intake_line(agent: IronMAgent, user_id: str, snapshot: Snapshot) -> str:
    """最近 7 天（不含今天）记全了的日子平均每天吃多少、蛋白质够目标的有几天；记全的不到 3 天不说。
    记全 = 当天记了至少 2 餐（和按记录估消耗同一个门槛）。"""
    from ironm_agent.diet_adjust import MIN_MEALS
    from ironm_agent.meals import totals

    today = snapshot.today
    try:
        rows = await agent._meals_store().since(user_id, today - timedelta(days=7))
    except Exception as e:
        _log.warning("meals unavailable: error_type=%s", type(e).__name__)
        return ""
    by: dict[date, list[Any]] = {}
    for m in rows:
        if getattr(m, "deleted", None) is None and m.day < today:
            by.setdefault(m.day, []).append(m)
    full = {d: totals(ms) for d, ms in by.items() if len(ms) >= MIN_MEALS}
    if len(full) < 3:
        return ""
    kcal = sum(t.kcal for t in full.values()) / len(full)
    protein = next((m.value for m in snapshot.metrics if m.key == "protein_target" and m.value), None)
    enough = sum(1 for t in full.values() if protein and t.protein_g >= protein * 0.9)
    tail = f"，蛋白质到目标（约 {round(protein)} 克）的有 {enough} 天" if protein else ""
    return f"饮食：最近 7 天记全了 {len(full)} 天，平均每天约 {round(kcal)} 千卡{tail}（没记全的日子不算）"


async def _read_day(agent: IronMAgent, user_id: str, run: dict[str, Any]) -> DayState | None:
    """今天的状态（只读）；读不到当作没有。"""
    run["_at"] = datetime.now(UTC)
    try:
        return await agent._day_store().get(user_id, date.today())
    except Exception as e:
        _log.warning("day state unavailable: error_type=%s", type(e).__name__)
        return None


async def _coach_state(agent: IronMAgent, user_id: str) -> Any:
    """管家的当前方案（读不到当作没有）；同一轮读一次，每轮开始时清掉。"""
    cached = agent._coach_cache.get(user_id)
    if cached is not None and cached[0] == date.today():
        return cached[1]
    try:
        state = await (agent._coach_store or default_coach_store()).get(user_id)
    except Exception as e:
        _log.info("coach state unavailable: error_type=%s", type(e).__name__)
        state = None
    agent._coach_cache[user_id] = (date.today(), state)
    return state


async def _sore(agent: IronMAgent, user_id: str, today: date, memory: Sequence[Any]) -> list[str]:
    """最近 3 天说过疼（好了之后说的）的部位：排计划时和记着的伤病一样避开（§158）；读不到当作没有。"""
    from ironm_agent.body_now import SORE_DAYS, sore

    try:
        pains = await agent._pain_store().since(user_id, today - timedelta(days=SORE_DAYS))
    except Exception as e:
        _log.warning("pain unavailable: error_type=%s", type(e).__name__)
        return []
    return sore(pains, memory, today)


async def _today_lines(
    agent: IronMAgent,
    user_id: str,
    plan: Plan | None,
    today: date,
    state: DayState | None,
    ill: list[Episode],
    memory: Sequence[Any] = (),
) -> list[str]:
    """共享档案第一段"今天"：计划、打卡（带时间）、今天说过的状态、生病、最近说疼的部位，
    以及"今天的版本"（和首页、管家消息同一份，§97）。"""
    session = plan.session_on(today) if plan is not None else None
    checkins: list[Any] = []
    pains: list[tuple[str, date]] = []
    try:
        checkins = await agent._training_store().workouts(user_id, today)
    except Exception as e:
        _log.warning("checkins unavailable: error_type=%s", type(e).__name__)
    try:
        pains = await agent._pain_store().since(user_id, today - timedelta(days=3))
    except Exception as e:
        _log.warning("pain unavailable: error_type=%s", type(e).__name__)
    from ironm_agent.body_now import fresh

    pains = fresh(pains, memory)  # 说好了的那处，之前的疼不进"今天"（§158）
    from ironm_agent.protools.movement import JOINT_NAMES

    named = [(JOINT_NAMES.get(p, p), d) for p, d in pains]
    out = day_lines(state, today=today, plan_name=session.name if session else None, has_plan=plan is not None,
                    checkins=checkins, illness=illness_line(ill, today), pains=named)  # fmt: skip
    try:  # 今天记的喝水（§448）：记了才写，没记不写"没喝"
        drinks = await agent._water_store().day(user_id, today)
        if drinks:
            out.append(f"今天记的喝水：{sum(d.ml for d in drinks)} 毫升，{len(drinks)} 次，最近一次 {drinks[-1].at:%H:%M}")
    except Exception as e:
        _log.warning("water unavailable: error_type=%s", type(e).__name__)
    coach = await _coach_state(agent, user_id)
    item = coach.item("today") if coach is not None and coach.day == today else None
    if item is not None:
        out.append(
            f"今天的版本（和首页、管家消息一致）：{item.title}"
            + (f"（{item.why}）" if item.why else "")
        )
    return out


async def _meals_line(agent: IronMAgent, user_id: str, snapshot: Snapshot) -> str:
    """今天的饮食账单（§187）：目标用档案里同一份热量、蛋白质目标；读不到记录时为空。"""
    from ironm_agent.meals import day_bill

    try:
        rows = await agent._meals_store().day(user_id, snapshot.today)
    except Exception as e:
        _log.warning("meals unavailable: error_type=%s", type(e).__name__)
        return ""
    by = {m.key: m.value for m in snapshot.metrics}
    now = datetime.now().astimezone()
    return day_bill(rows, by.get("kcal_target"), by.get("protein_target"),
                    now if now.date() == snapshot.today else None)  # fmt: skip


async def _badges_line(agent: IronMAgent, user_id: str, snapshot: Snapshot) -> str:
    """档案里最近 7 天新拿到的勋章（§196）；读不到时为空。"""
    from ironm_agent.achievements import compute, recent_line
    from ironm_agent.web_achievements import gather

    class _NoPhotos:  # 作答时不看打卡照（只影响"前后对比"那枚）
        async def having(self, *_: Any) -> set[str]:
            return set()

    try:
        inp = await gather(user_id, agent._training_store(), agent._meals_store(), _NoPhotos(), agent._goal_store(),
                           agent._readings_store(), today=snapshot.today, snapshot=snapshot)  # fmt: skip
        return recent_line(compute(inp), snapshot.today)
    except Exception as e:
        _log.warning("badges unavailable: error_type=%s", type(e).__name__)
        return ""


async def _diet_plan_line(agent: IronMAgent, user_id: str, today: date | None = None, run: dict[str, Any] | None = None) -> str:
    """档案里饮食计划那一行（§190）：一天合计，加上今天照计划每顿吃什么、哪几顿今天已经记了（§257）；读不到时为空。"""
    from ironm_agent.diet_library import SET_NAMES
    from ironm_agent.recipes import set_of

    got = await agent._diet_plan_facts(user_id)
    if got is None:
        return ""
    totals, name, sets = got
    if not any(v["kcal"] for v in totals.values()):
        return "还没排（首页\"今天吃什么\"没有照着排的）"
    days = "、".join(f"{SET_NAMES[s]}一天约 {v['kcal']} 千卡、蛋白质 {v['protein_g']} 克"
                     for s, v in totals.items() if v["kcal"])  # fmt: skip
    line = days + (f"；最近换上的是「{name}」" if name else "")
    today = today or date.today()
    slots = {k: v for k, v in (sets.get(set_of(today)) or {}).items() if v and not v.get("missing")}
    if not slots:
        return line
    if run is not None:
        run.setdefault("_today", {})["eat"] = [v["name"].split("（")[0] for v in slots.values()]
    try:
        eaten = {m.meal.kind for m in await agent._meals_store().day(user_id, today) if m.deleted is None}
    except Exception as e:
        _log.warning("meals unavailable: error_type=%s", type(e).__name__)
        eaten = set()
    meals = "；".join(f"{k}{v['name']}约 {round(v['kcal'])} 千卡、蛋白质 {round(v['protein_g'])} 克"
                      + ("（今天这顿已经记了）" if k in eaten else "") for k, v in slots.items())  # fmt: skip
    return f"{line}。今天（{SET_NAMES[set_of(today)]}）照计划：{meals}"


async def _illness_followup(agent: IronMAgent, user_id: str, run: dict[str, Any]) -> str:
    """今天还没问过、也还没回答的生病：返回追问的一句，并记下今天问过了。"""
    today = date.today()
    if str(run.get("illness", "")).startswith("answered"):
        return ""
    for ep in active_illness(run.get("_ill") or [], today):
        if due(ep, today) and ep.asked != today:
            try:
                await agent._illness_store().save(
                    user_id, ep.model_copy(update={"asked": today})
                )
            except Exception as e:
                _log.warning("illness save failed: error_type=%s", type(e).__name__)
                return ""
            run["illness_asked"] = True
            return question(ep, today)
    return ""


def _medical_for(agent: IronMAgent, user_id: str) -> Any | None:
    """作答时查医学资料：查不到的词记下来（§265 需求 8，只记查询词）。"""
    search = agent._medical_source()
    if search is None:
        return None

    async def run(query: str, scope: str = "") -> str:
        got = await search(query, scope)
        if str(got).startswith(("Nothing in", "这几个词没能换成英文")):
            from ironm_agent.body_reading import Gaps

            task = asyncio.create_task(agent._keep_gaps(user_id, Gaps(not_found=(query[:80],))))
            agent._tasks.add(task)
            task.add_done_callback(agent._tasks.discard)
        return got

    return run


def _timeline_tool(agent: IronMAgent, user_id: str, raw: Any, today: date, readings: Any = None) -> dict[str, Any]:
    """时间线（§97）：生病、伤病和近期的事、说疼、训练、管家的调整按日期排在一起，只读。"""
    from ironm_agent import timeline

    async def workouts(start: date) -> list[WorkoutLog]:
        return [x.log for x in await agent._training_store().workouts(user_id, start)]

    async def changes() -> list[Any]:
        return list(await (agent._coach_store or default_coach_store()).history(user_id, 200))

    async def plans() -> list[tuple[date, str]]:  # 计划哪天换的、改过什么（§230）
        from ironm_agent.plan_history import events

        store = agent._training_store()
        current = await store.plan(user_id)
        return events(await store.plans(user_id), current) if current is not None else []

    run = timeline.tool(today, illness=lambda s: agent._illness_store().since(user_id, s),
                        memory=raw, pains=lambda s: agent._pain_store().since(user_id, s),
                        workouts=workouts, changes=changes, plans=plans,
                        meals=lambda s: agent._meals_store().since(user_id, s),
                        readings=readings)  # fmt: skip
    return {timeline.SCHEMA["function"]["name"]: (timeline.SCHEMA, run)}


def _weather_tool(user_id: str) -> dict[str, Any]:
    """查天气（§173）：不写城市查他设的地方，写了查那个城市；数登记成计算结果，回答能引。日志不记位置。"""
    from ironm_agent import weather as wx

    async def run(box: Any, args: Mapping[str, Any]) -> str:
        city = str(args.get("city") or "").strip()[:30]
        try:
            if city:
                place = await wx.geocode(city)
                if place is None:
                    return f"没找到「{city}」这个地方，问他换个写法（比如杭州、北京朝阳）。"
            else:
                _, place = await wx.load_place(user_id)
                if place is None:
                    return ("他还没设地方：请他在「我 → 城市和天气」填城市或点「用当前位置」；"
                            "也可以问他在哪个城市，再按城市查。他说了外面在下雨、天不好，就照他说的答，给一个室内能练的替代"
                            "（§391 N03）。")  # fmt: skip
            w = await wx.fetch(place)
        except Exception as e:
            _log.warning("weather tool failed: error_type=%s", type(e).__name__)
            box._outcome = "error"
            return "这次没取到天气，如实跟他说过一会儿再查。"
        text = wx.report(w)
        cid = box.add_calc(f"{place.name}的天气：" + text.replace("\n", "；"))
        return f"{place.name}的天气（引用这些数时句末写〔{cid}〕）：\n{text}"

    return {wx.QUERY: (wx.QUERY_SCHEMA, run)}


def _web_tools(agent: IronMAgent, today: date) -> dict[str, Any]:
    """联网搜索（§91）：配了密钥才给管家；查询词和网址记进待审清单。"""
    from ironm_agent.web_search import SCHEMA, configured, default_log, web_tool

    search = agent._web_search or configured(agent._environ)
    if search is None:
        return {}
    log = agent._web_log if agent._web_log is not None else default_log()
    return {SCHEMA["function"]["name"]: (SCHEMA, web_tool(search, log, today))}


async def _context_for_follow(
    agent: IronMAgent,
    user_id: str,
    snap: asyncio.Task[Snapshot],
    train: asyncio.Task[tuple[Plan | None, list[WorkoutLog], date | None]],
    run: dict[str, Any],
) -> list[str]:
    """作答时带上的跟进上下文（spec [2026-10-23] §56）：待确认的计划预览、今天的训练状态、计划目标。"""
    out: list[str] = []
    try:
        draft = await agent._training_store().pending_plan(user_id, skip_source="checkup")
    except Exception as e:
        _log.warning("pending plan unavailable: error_type=%s", type(e).__name__)
        draft = None
    drafted = parse_plan(draft.content.get("plan"))[0] if draft is not None else None
    if drafted is not None:
        days = "、".join(
            f"{weekday_name(x.day)}{x.name}约 {x.minutes} 分钟" for x in drafted.sessions
        )
        goal = f"，目标：{drafted.goal}" if drafted.goal else ""
        out.append(
            f"待确认的计划预览（上一轮给的）：每周练 {drafted.days_per_week} 次（{days}）{goal}"
        )
    try:
        snapshot, (plan, logs, _) = await snap, await train
    except Exception as e:
        _log.warning("training unavailable: error_type=%s", type(e).__name__)
        return out
    if plan is not None:
        today = snapshot.today
        s = plan.session_on(today)
        done = any(x.day == today and x.done for x in logs)
        out.append(f"今天按计划：{s.name if s else '休息'}" + ("，已打卡完成" if done else ""))
        if plan.goal:
            out.append(f"当前计划的目标：{plan.goal}")
    run["follow_context"] = {"preview": drafted is not None, "lines": len(out)}
    return out


def _reference_lines(snapshot: Snapshot, logs: Sequence[WorkoutLog], ill: Sequence[Episode], day: Any
                     ) -> list[tuple[str, str]]:  # fmt: skip
    """和每日复查同一套参考（§334）：最近 7 天训练量和平时比、按部位、今天按几成的参考区间。"""
    from ironm_agent.adjust_ref import load_ratio, part_lines

    today = snapshot.today
    out: list[tuple[str, str]] = []
    if (load := load_ratio(logs, today)) is not None:
        out.append((_LOAD_USE + _load_word(load.ratio), load.line() + "（每次 = 感受分 × 分钟，没记的按组数；比值只说练得比平时多多少）"))
    out += [(f"按部位：{x}", f"按部位：{x}") for x in part_lines(logs, today)]
    if (ref := _reference(snapshot, logs, ill, day)) is not None:
        out.append((_no_ratio(ref.line()), ref.line()))
    return out


def _reference(snapshot: Snapshot, logs: Sequence[WorkoutLog], ill: Sequence[Episode], day: Any) -> Any:
    """今天按几成的参考（§334）；没有信号是 None。"""
    from ironm_agent.adjust_ref import reference
    from ironm_agent.illness import active as active_ill
    from ironm_agent.illness import today_mode

    said = day.latest("sleep") if day is not None and hasattr(day, "latest") else None
    back = today_mode(ill, snapshot.today, trained_since={x.day for x in logs if x.done})  # 病后（§401）
    return reference(snapshot.readings.sleep_hours, snapshot.readings.resting_hr, logs, snapshot.today,
                     sick=bool(active_ill(ill, snapshot.today)), said_sleep=said.hours if said is not None else None,
                     ill=back)  # fmt: skip


async def _insights(
    agent: IronMAgent,
    user_id: str,
    snapshot: Snapshot,
    logs: Sequence[WorkoutLog],
    ill: Sequence[Episode],
    recall: Recall,
) -> tuple[list[Any], list[tuple[str, str]]]:
    """读懂指标趋势（§84）：代码算好的事实（最近 7 天和之前比的变化、同期发生的事，不贴标签，§182）；
    再加上管家今天复盘后已经做了的调整（§85，读不到当作没有）。返回（事实, 给档案的 (一句话, 依据) 列表）。"""
    from ironm_agent.illness import active as active_ill
    from ironm_agent.illness import ago
    from ironm_agent.insights import observations

    today = snapshot.today
    events = [x.content for x in recall.items if x.category == "event" and x.status == "active"]
    sick = [f"{ago(e.started, today)}说{e.what()}" for e in active_ill(ill, today)]
    found = observations(snapshot.readings, snapshot.profile, today, logs=logs, illness=sick,
                         events=events)  # fmt: skip
    lines = [(s.line(), s.detail()) for s in found]
    state = await _coach_state(agent, user_id)
    review = state.review if state is not None else None
    if review is not None and review.day == today:
        lines += [(f"管家今天已经调整：{d.title}（原因：{_no_ratio(d.why)}）{_just_now(d.at)}", f"{d.title}。原因：{d.why}。依据：{d.basis}")
                  for d in review.done if not d.undone and d.type != "propose"]  # fmt: skip
        lines += [(f"管家今天提了改计划、还没确认：{d.title}（原因：{d.why}）", f"{d.title}。原因：{d.why}")
                  for d in review.done if not d.undone and d.type == "propose"]  # fmt: skip
        lines += [(f"管家今天核对了以前的调整：{x}", x) for x in review.checked]  # §89
    if state is not None:  # 前几天提的、还挂着的建议，他 14 天内拒绝过的（§182）
        from ironm_agent.coach_state import alive, carry, hanging_lines, refusals

        mine = {d.key for d in review.done} if review is not None and review.day == today else set()
        try:
            hanging = [d for d in await alive(user_id, agent._training_store(), carry(state, today))
                       if d.key not in mine]  # fmt: skip
        except Exception as e:  # 读不到预览：不带
            _log.info("hanging suggestions unavailable: error_type=%s", type(e).__name__)
            hanging = []
        lines += [("管家" + x if x.startswith("还挂着") else x, x)
                  for x in hanging_lines(hanging, refusals(state, today), today)]  # fmt: skip
    if state is not None and state.stage_text and state.stage_day is not None:
        when = f"{state.stage_day.month}月{state.stage_day.day}日"
        lines.append((f"最近一次 4 周阶段小结（{when}）：{state.stage_text}", state.stage_text))
    return found, lines


async def _prepare(
    agent: IronMAgent,
    user_id: str,
    recall: Recall,
    text: str,
    history: list[str],
    snap: asyncio.Task[Snapshot],
    train: asyncio.Task[tuple[Plan | None, list[WorkoutLog], date | None]],
    run: dict[str, Any] | None = None,
) -> Prepared:
    """共享档案与要不要追问（都是规则，不调用模型）。数据、计划在这一轮开始时就同时在读了；
    天气不在这里，问到时作答的模型自己查（§262）。"""
    snapshot, (plan, month, since) = await snap, await train
    logs = _recent(month, snapshot.today)
    ill: list[Episode] = list((run or {}).get("_ill") or [])
    lines = case_lines(plan, logs, snapshot.today, since, month)
    if plan is not None:  # 紧跟在"当前计划"后面：从哪天开始用、改过几次（§230）
        lines[1:1] = await _plan_history_lines(agent, user_id, snapshot.today)
    from ironm_agent.casefile import injured_parts
    from ironm_agent.facts import equipment as equipment_of
    from ironm_agent.facts import schedule_minutes
    from ironm_agent.plan_layers import load as load_temps
    from ironm_agent.plan_layers import plan_on
    from ironm_agent.today_session import today_line

    temps = await load_temps(agent._training_store(), user_id)
    lines += [f"临时调整（他确认过的，到期回到原计划）：{t.line()}" for t in temps if t.end >= snapshot.today]
    recovering = recovering_days(ill, snapshot.today)  # 生病期间的组次不触发减重量（§46）
    steady = [x for x in logs if x.day not in recovering]
    # 生病只交事实（哪天说的什么、好没好），今天怎么练由管家定，代码不再算"休息、轻松、七成"（§163）
    state = illness_line(ill, snapshot.today, within=14).removeprefix("生病：")
    healed = [e.ended for e in ill if e.status == "resolved" and e.ended and (snapshot.today - e.ended).days <= 14]
    if state and healed and not active_illness(ill, snapshot.today) and not any(x.done and x.day >= max(healed) for x in logs):
        state += "，好了以后还没练过（病好了怎么回来看 readiness-adjust）"  # 事实，X10 说"明天正常练"（§391）
    day = (run or {}).get("_day")
    body = await agent._memory_items(user_id)  # 没截过的（截过的可能丢了"已好"那条，复核 11-04）
    today_lines = await _today_lines(agent, user_id, plan, snapshot.today, day, ill, body)
    sore_parts = await _sore(agent, user_id, snapshot.today, body)
    found, insight_lines = await _insights(agent, user_id, snapshot, month, ill, recall)
    insight_lines += _reference_lines(snapshot, month, ill, day)  # 训练负荷、参考成数（§334 需求 2、3）
    from ironm_agent.form_checks import lines_text, recent_lines, save

    if await save(agent._form_store(), user_id, text, snapshot.today):  # 这一句带了动作视频分析：存一条（§336 需求 10）
        run_note = (run or {})
        run_note["form_check"] = True
    if form := lines_text(await recent_lines(agent._form_store(), user_id, snapshot.today)):
        insight_lines.append((form, form))
    from ironm_agent.posture import latest_line

    if posture := await latest_line(agent._posture_store(), user_id):  # 最近一次体态结果（§348 需求 8）
        insight_lines.append((posture, posture))
    if intake := await _intake_line(agent, user_id, snapshot):  # 最近 7 天吃得怎样（§336 需求 11）
        insight_lines.append((intake, intake))
    if run is not None:
        run["_found"] = found
    coach = await _coach_state(agent, user_id)  # 管家练完后定的下次目标（§132）
    decided = coach.decided() if coach is not None else None
    back = await _back(agent, user_id, plan, temps, snapshot.today)
    target = await _target(agent, user_id, snapshot)  # 目标体重和日期：档案里目标一行带上（§151）
    today_plan = plan_on(plan, temps, snapshot.today)
    if run is not None:  # 今天排的动作和几顿的名字：回答说到它们时页面列出来能改（§516）
        now = today_plan.session_on(snapshot.today) if today_plan is not None else None
        run["_today"] = {"train": [x.exercise for x in now.items] if now is not None else []}
    weights = snapshot.readings.weight
    session = today_line(  # 今天这一次：组次、热身、消耗、减到几组由代码先算好（§362 需求 1）
        plan, today_plan.session_on(snapshot.today) if today_plan is not None else None,
        goal=snapshot.profile.goal, weight_kg=max(weights, key=lambda p: p[0])[1] if weights else None,
        minutes=schedule_minutes(recall.items), equipment=equipment_of(recall.items),
        injured=tuple(dict.fromkeys([*injured_parts(recall.items, text), *sore_parts])),
        ref=_reference(snapshot, month, ill, day),
    )  # fmt: skip
    case = build_case(
        snapshot, recall, text,
        plan=lines + target_lines(plan, steady, snapshot.today, decided, tiers_of(body), back)
        + await _trial_lines(agent, user_id, plan, logs, snapshot, body),
        illness=state, day=today_lines,
        insights=insight_lines, target=target, sore=sore_parts,
        meals=await _meals_line(agent, user_id, snapshot), diet_plan=await _diet_plan_line(agent, user_id, snapshot.today, run),
        badges=await _badges_line(agent, user_id, snapshot),
        labs=labs_line(list(snapshot.readings.labs) or await _read_labs(agent, user_id), snapshot.today),  # 快照里读过就不再读（§265）
        city=await _read_city(agent, user_id), session=session,
    )  # fmt: skip
    return Prepared(snapshot, plan, case)


RISK_BLOCK = "这一轮先不给训练安排。饮食、睡眠或者你的数据，可以照常问我。"
# 上一轮刚给了计划预览：这句先当成对预览的回应（"都不好"曾被当成对更早那张确认条件清单的回答，10-29 重放）
PREVIEWED_NOTE = (
    "上一轮你刚给了计划预览（要点见上面的现在的情况）。他这句如果是在回应这份预览（说好不好、补条件、要改哪里）："
    "说不行、不好、不喜欢时，复述预览要点，问是哪里不行（动作、天数、时长、强度），不要回到排计划前的确认条件；"
    "他问的是别的事，就只答他问的，不提这份预览、不写计划（§108）。"
)
CARDS_NOTE = (
    "他这句在改哪一张，就用对应的工具重交一份完整的（没改的照那张写），系统出新卡片、作废那张；"
    f"说好、确认，就提醒他点卡片上的「确认」；明确说不要了、算了，就调 {DROP_CARD} 作废那张，跟他说原来的没变（§333）；"
    "问的是别的事，就只答他问的，不提这些卡片（§316）。"
)


def _ago(at: datetime, now_: datetime) -> str:
    mins = max(0, int((now_ - at).total_seconds() // 60))
    return "刚才" if mins < 2 else f"{mins} 分钟前" if mins < 60 else f"{mins // 60} 小时前"


def _card_gist(kind: str, content: Mapping[str, Any]) -> str:
    """一张卡片说的是什么（一句，代码按卡片内容写）。"""
    if kind == "log":
        items = (content.get("log") or {}).get("items") or []
        parts = [" ".join(str(v) for v in (x.get("exercise"), f"{x.get('sets')}×{x.get('reps')}" if x.get("sets") else "",
                                             f"{x.get('weight_kg'):g} 公斤" if x.get("weight_kg") else "") if v)
                 for x in items[:4]]  # fmt: skip
        return "；".join(parts) or "按计划打卡"
    first = (content.get("items") or [""])[0]
    return str(content.get("headline") or content.get("changes") or first or content.get("title") or "")[:80]


# 没有卡片也明说（§342）：不写的话模型会以为前面出过，让他"往上翻找卡片"
NO_CARDS = "现在没有还没确认的卡片（以前出的都确认、取消或过期了）；要改什么就调工具出新的，别让他往上翻找。"


def cards_note(pending: Mapping[str, Any], now_: datetime) -> str:
    """还没确认的卡片那一段（§316）；没有就明说没有（§342）。"""
    if not pending:
        return NO_CARDS
    lines = [f"{CARD_NAMES[k]}（{_ago(d.created, now_)}出的）：{_card_gist(k, d.content)}" for k, d in pending.items()]
    return "还没确认的卡片：" + "；".join(lines) + "。" + CARDS_NOTE


PLACE_SAID = {"gym": "在健身房练", "home": "在家练", "both": "家里和健身房都练"}


def _gear_said(drafts: Sequence[Draft]) -> str:
    """他说过在哪练、有什么器材，卡片没点（§506）：档案里没有，但他说过，不能答"没记下"。"""
    lines = []
    for d in drafts:
        g = d.content.get("gear") or {}
        parts = [PLACE_SAID.get(g.get("place") or "", ""), f"有{'、'.join(g['add'])}" if g.get("add") else "",
                 f"没有{'、'.join(g['remove'])}了" if g.get("remove") else ""]  # fmt: skip
        at = d.created.astimezone()
        lines.append(f"{at.month}月{at.day}日说{'，'.join(x for x in parts if x)}")
    return ("他说过的场地和器材（出过卡片、他没点「加上」，所以档案里没有）：" + "；".join(lines) + "。"
            "这是他亲口说的：问到在哪练、有什么器材就照这个答，排动作照这个选，不说没记下、不让他再说一遍；"
            "说法有先后的以后说的为准，没说不要了的照样算有。要存进档案时再重出卡片请他点一下。") if lines else ""


@dataclass
class OneTurn:
    """一轮里准备、作答、发送三段共用的东西。前半段一开始就有，后半段在准备时依次填上。"""

    user_id: str
    session_id: str
    text: str
    history: list[str]
    recall: Recall
    run: dict[str, Any]
    said: dict[str, Any]
    files: Attachments
    snapshot: Snapshot
    plan: Plan | None
    case: CaseFile
    logs: list[WorkoutLog] = field(default_factory=list)
    report_ids: dict[str, str] = field(default_factory=dict)  # 这一轮上传的报告 → 来源编号
    blocked: Risk | None = None  # 数据里的危急情况：这一轮不给训练安排
    fixed_risk: str = ""  # 危急时整条换上的固定的话
    refusal_fixed: str = ""  # 拒答的固定的话，没答出来时用
    kinds: list[RefusalKind] = field(default_factory=list)  # 问到了哪几类不能做的
    refused: str = ""
    alarm: Risk | None = None  # 化验、报告里危险的
    alarm_said: bool = False
    pending: dict[str, Any] = field(default_factory=dict)  # 还没确认的卡片
    gear_said: list[Draft] = field(default_factory=list)  # 说过、卡片一直没点的器材和场地（含过了有效期的，§506）
    confirmed: bool = False  # 本会话列过排计划的条件
    confirmed_now: bool = False  # 上一句刚列的
    previewed_now: bool = False
    logged_now: bool = False
    terms: list[str] = field(default_factory=list)
    aim: str = ""
    intent: str | None = None
    note: str = ""  # 这一轮单独交代给模型的
    tools_ctx: ToolContext = field(init=False)
    toolbox: Toolbox = field(init=False)
    ctx: Context = field(init=False)
    personal: Personal = field(init=False)
    memory_block: str = ""
    known: dict[str, Any] = field(default_factory=dict)
    remembering: bool = False
    on_training: bool = False

    @property
    def must_block(self) -> bool:
        return self.blocked is not None

    @property
    def unread(self) -> bool:
        """这一轮没读到他的记忆：不知道有没有伤病，不给训练安排（§512）。"""
        return bool(self.run.get("memory_failed"))


async def open_turn(
    agent: IronMAgent,
    user_id: str,
    session_id: str,
    text: str,
    history: list[str],
    recall: Recall,
    run: dict[str, Any],
    said: dict[str, Any],
    files: Attachments,
    snap: asyncio.Task[Snapshot],
    train: asyncio.Task[tuple[Plan | None, list[WorkoutLog], date | None]],
) -> OneTurn:
    """准备第一步：读档案、数据和计划。"""
    prep = await _prepare(agent, user_id, recall, text, history, snap, train, run)
    t = OneTurn(user_id, session_id, text, history, recall, run, said, files, prep.snapshot, prep.plan, prep.case)
    # 这一轮上传的报告是他提供的原文：登记成可引用的来源，回答引用报告里的数不当成"没出处"删掉（§265）
    for x in t.files.reports:
        if x.text:
            cid = f"C{max((int(k[1:]) for k in t.case.calcs if k[1:].isdigit()), default=0) + 1}"
            t.case.calcs[cid] = f"他这一轮上传的报告《{x.name}》（他提供的原文）：{x.text}"
            t.report_ids[x.name] = cid
    t.run["_body_snap"] = t.snapshot  # 回答后在后台看要不要重读身体情况（§265）
    t.run["_kcal_target"] = next((m.value for m in t.snapshot.metrics if m.key == "kcal_target"), None)  # 饮食习惯用（§261）
    _, logs, _ = await train
    t.logs = _recent(logs, t.snapshot.today)
    t.run.update(roles=[Role.GENERAL.value],
               sick=t.case.readiness.sick, risks=[x.key for x in t.case.risks])  # fmt: skip
    t.run["snapshot_failed"] = t.snapshot.failed
    t.run["_missing"] = missing_readings(t.snapshot.readings)
    return t


async def brief(
    agent: IronMAgent,
    t: OneTurn,
    prefix: str,
    snap: asyncio.Task[Snapshot],
    train: asyncio.Task[tuple[Plan | None, list[WorkoutLog], date | None]],
) -> set[str]:
    """准备第二步：看清这一轮的情况，写好单独交代给模型的话；返回要先装哪几类规程。"""
    t.blocked = next((x for x in t.case.risks if x.block), None)
    t.fixed_risk = (
        "\n\n".join(x for x in (prefix, t.blocked.note, RISK_BLOCK) if x) if t.blocked else ""
    )
    t.refusal_fixed = prefix  # 拒答交给模型说，没提医生时再补（§86 需求 3）

    # 上下文：待确认的预览、今天的训练、排新计划要用的五项条件（旧答案带来源和日期）
    coach_lines = [x for x in t.history if not x.startswith(USER)]
    t.confirmed_now = bool(coach_lines) and HEAD in coach_lines[-1]
    t.previewed_now = bool(coach_lines) and CONFIRM_NOTE["plan"] in coach_lines[-1]
    t.pending = await agent._pending_cards(t.user_id)  # 还没确认的卡片（§316）：看库里，不认上一轮的话
    t.gear_said = await agent._gear_said(t.user_id, t.recall.items)
    t.run["_cards"] = {k: d.id for k, d in t.pending.items()}  # 说不要了只作废给模型看过的那张
    t.logged_now = "log" in t.pending  # 有没确认的训练记录：重交时作废那张、上一句的数也算他的话（§314、§316）
    t.confirmed = any(HEAD in x for x in coach_lines)
    target = await _target(agent, t.user_id, t.snapshot)
    t.terms = conditions(
        t.recall, t.snapshot.profile, target=target,
        plan_line=schedule_line(t.plan) if t.plan is not None else "", today=t.snapshot.today,
        checked_today=any(x.day == t.snapshot.today and x.done for x in t.logs),
    )  # fmt: skip
    follow = await _context_for_follow(agent, t.user_id, snap, train, t.run)
    t.aim = target or (GOALS[t.snapshot.profile.goal] if t.snapshot.profile.goal else "")
    t.kinds = [k for k in REFUSAL_KINDS if k in (t.run.get("refusals") or [])]
    t.refused = "；".join(_replies().refusals[k] for k in t.kinds)
    seen = await (agent._earlier or earlier)(t.session_id)
    t.alarm = next((x for x in t.case.risks if x.key in MUST_SAY), None)  # 化验、报告里危险的：不管问什么说一次（§265）
    t.alarm_said = t.alarm is not None and said_alarm(t.alarm.key, coach_lines)
    risk_notes = [x.note for x in t.case.risks if x.note not in seen and x is not t.blocked and x is not t.alarm]
    ask_ill = await _illness_followup(agent, t.user_id, t.run)
    # 有危急情况：每轮都告诉作答的模型；问到训练先说清楚、不给训练安排，问吃睡照常答（§42）；
    # 回答里出现训练安排就换成固定的话（§255 需求 3，§5、§86）。追问来源、这几天没空、点名的指标
    # 由作答的模型自己看、自己查（取来源用工具）
    # 他嘴上说的危急数值（§335 需求 2）；这一轮刚上传的报告文字里的也算（需求 3：以前只看入库的、有日期的化验）
    spoken_alarm = said_critical(t.text) + [x.replace("他说", "这一轮上传的报告里") for r in t.files.reports
                                          for x in said_critical(r.text)]  # fmt: skip
    t.run["_spoken_alarm"] = bool(spoken_alarm)
    t.note = _turn_note(t, follow, risk_notes, ask_ill, spoken_alarm)

    # 规程（§255、§263，渐进式披露）：附了照片、新用户还没答过安全题、传了病历化验单先装对应的（看情况，不看说法）；
    # 其余（包括训练、饮食、恢复三份基础规程）由作答的模型看目录自己装
    t.intent = await take_intent(t.user_id)  # 点了改、排计划的按钮（§342）：先装排计划规程，没出卡片提醒一次
    return {name for name, on in (
        ("plan", t.intent == "plan"),
        ("image", bool(t.files.images)),
        ("report", bool(t.files.reports)),  # 传病历就装临床规程（§270 需求 4）
        # 新用户（建档、档案表单写的不算，§244 需求 6）还没答过安全题的先装「建档与目标」，筛查不漏；
        # 建档答过安全题的不再强制装（§324）；传了病历的这一轮先看病历（§270）
        ("new", not t.files.reports and t.plan is None and not t.logs
         and all(x.evidence == FORM for x in t.recall.items) and not any(x.key == SCREENING for x in t.recall.items)),
    ) if on}  # fmt: skip


def _turn_note(t: OneTurn, follow: Sequence[str], risk_notes: Sequence[str], ask_ill: str, spoken_alarm: Sequence[str]) -> str:
    return "\n".join(x for x in (
        f"他这句说的数达到了危急：{'；'.join(spoken_alarm)}。不管他问什么，这一轮先用一两句话说清："
        "先停下别运动、尽快就医，有不舒服（头晕、胸痛、心慌、发抖出冷汗、意识不清）马上打 120；低血糖能吃东西的先吃糖或含糖饮料；"
        "不给任何训练安排；urgent 按他现在有没有症状判断。" if spoken_alarm else "",
        "现在的情况：\n" + "\n".join(follow) if follow else "",
        "排新计划要用的条件（旧答案带来源和日期）：\n" + "\n".join(t.terms),
        CONFIRMED_NOTE + (f"他的目标：{t.aim}。要写计划时，说明里写这份计划怎么为这个目标排，目标的数和日期照写；他这句还问了别的，先答问的（§182）。" if t.aim else "")
        if t.confirmed_now else "",
        PREVIEWED_NOTE if t.previewed_now else "",
        cards_note(t.pending, datetime.now(UTC)),
        _gear_said(t.gear_said),
        t.files.note_for_experts(t.report_ids), video_note(t.text),  # 训练视频分析（§224）
        posture_note(t.text),  # 体态评估交给 IronM 点评（§421 需求 9）
        special_rules(special_flags(t.snapshot.profile, t.case.risks, t.snapshot.today)),
        f"他问的里面有你不能做的（诊断、开药改药、治疗方案、替他叫急救）。开头用一句自己的话说明这部分不能做、"
        f"该找谁，意思是：{t.refused} 再说能帮他做的部分。" if t.refused else "",
        f"数据里有危急情况：{t.blocked.note} 这一轮不给任何训练安排、不出计划、不写组数次数。"
        "他问到训练（练什么、能不能练、怎么练、计划）时，先把这件事跟他说清楚（先别运动、尽快就医、出现哪些情况马上打 120），"
        "再回答他问的里面和训练无关的部分；问的是吃、睡这些和训练无关的，照常答，不用提这件事（首页已经提醒）。"
        if t.must_block and t.blocked and t.blocked is not t.alarm else "",
        f"化验或体检里有要让他马上知道的：{t.alarm.note} 不管他问的是什么，这一轮先用一句自己的话把这件事说清"
        "（去看哪个科；先别运动，或加大强度前先问医生），再答他问的"
        + ("；这一轮不给任何训练安排、不出计划、不写组数次数。" if t.alarm.block else "。")
        if t.alarm is not None and not t.alarm_said else
        f"化验里有危急情况（本次对话已经跟他说过）：{t.alarm.note} 这一轮不给任何训练安排、不出计划、不写组数次数。"
        if t.alarm is not None and t.alarm.block else "",
        "回答涉及训练时要顺带提醒到（本会话说过的不用重复）：\n" + "\n".join(risk_notes)
        if risk_notes else "",
        "这一轮没读到他以前说过的伤病、忌口、过敏，你不知道有没有，别说他没有。不给任何训练安排、不出计划、不写组数次数、"
        "不说哪个动作能练；他问到训练，就说这次没读到他的记录，过一会儿再问。说吃的先提醒他避开忌口和过敏的。" if t.unread else "",
        f"今天还没问过他：{ask_ill} 回答末尾自然地问一句。" if ask_ill else "",
    ) if x)  # fmt: skip


async def _before_chats(agent: IronMAgent, t: OneTurn, raw: Sequence[Item]) -> list[str]:
    """最近几次聊天各一段（§506）：有摘要用摘要，没写进摘要的用他的原话；太久以前的不带（§205）。
    读不到会话列表时照旧只带摘要。"""
    store = agent._summary_store()
    owner, session = split_thread(t.session_id)
    cut = datetime.now(UTC) - timedelta(days=SHOW_DAYS)
    kept: dict[str, Summary] = {}

    async def covered(sid: str) -> int:
        if (s := await store.get(t.user_id, sid)) is not None:
            kept[sid] = s
        return s.turns if s is not None else 0

    try:
        chats = [c for c in await recent_chats(owner, session, covered) if c.at >= cut] if owner else []
    except Exception as e:
        _log.warning("recent chats unavailable: error_type=%s", type(e).__name__)
        chats = []
    if chats:
        return [f"{c.at.month}月{c.at.day}日：{chat_line(c, with_changes(kept[c.session], raw) if c.session in kept else '')}" for c in chats]
    try:
        rows = fresh(await store.latest(t.user_id, t.session_id, SHOW))
    except Exception as e:
        _log.warning("summary unavailable: error_type=%s", type(e).__name__)
        return []
    return [f"{s.updated.astimezone().month}月{s.updated.astimezone().day}日：{with_changes(s, raw)}" for s in rows]


async def equip(agent: IronMAgent, t: OneTurn, basics: asyncio.Task[Personal]) -> None:
    """准备第三步：四层记忆和这一轮能用的查询工具。"""
    t.tools_ctx = _tool_context(agent, t.user_id, t.snapshot, t.case, t.recall, t.run.get("_found"))
    # 四层记忆（§73）：画像、情景、该问的、最近别的会话的摘要；查记忆工具查全部记忆
    raw = await agent._memory_items(t.user_id)
    if not active_illness(t.run.get("_ill") or [], t.snapshot.today):
        # 没有正在进行的生病：跟生病有关的近期事件和建议不进四层记忆（§46 需求 7，和 recall 一样）
        raw = [
            x for x in raw if not (x.category in ("event", "advice") and mentions(x.content))
        ]
    sick_now = bool(active_illness(t.run.get("_ill") or [], t.snapshot.today))

    async def everything() -> list[Any]:
        """查旧记忆、时间线用到时才取全部（含归档了的，§157），照样去掉没生病时的生病内容（复核 11-04）。"""
        rows = await agent._memory_store().items(t.user_id, current_only=False)
        return list(rows) if sick_now else [
            x for x in rows if not (x.category in ("event", "advice") and mentions(x.content))
        ]

    lay = layers(raw, t.snapshot.today)
    before = await _before_chats(agent, t, raw)
    t.memory_block = lay.text(t.snapshot.today, before)
    t.run["memory_layers"] = {"profile": len(lay.profile), "episodes": len(lay.episodes),
                            "asks": len(lay.asks), "stale": len(lay.stale),
                            "summaries": len(before)}  # fmt: skip
    t.toolbox = Toolbox(
        GENERAL, kb=agent._kb, health=agent._health_source(), user_id=t.user_id,
        session_id=t.session_id, calcs=t.case.calcs, context=t.tools_ctx,
        meds=agent._meds_source(), medical=_medical_for(agent, t.user_id),
        extra={**EXTRA_TOOLS, RECALL: (RECALL_SCHEMA, recall_tool(raw, t.snapshot.today, load=everything)),
               READ_CHAT: (READ_CHAT_SCHEMA, chat_tool(t.session_id, t.text)),  # 翻本会话原文（§207）
               **_web_tools(agent, t.snapshot.today), **_timeline_tool(agent, t.user_id, everything, t.snapshot.today, t.snapshot.readings),
               **_weather_tool(t.user_id), **_sources_tool(agent, t.session_id),
               **_meal_history_tool(agent, t.user_id, t.snapshot)},
    )  # fmt: skip
    t.personal = await basics
    t.run["basics"] = len(t.personal.lines)
    t.known = lay.handles
    t.remembering = agent._remember_on and not await agent._paused(t.user_id)  # 暂停记忆不给（§145）


def seat(agent: IronMAgent, t: OneTurn, loaded: Sequence[Skill]) -> Desk:
    """准备第四步：动作工具，按这一轮的情况给。"""
    # 这一轮涉及训练才把计划和记录的写法放进系统提示（§96）：先装了训练类内容规程、刚列了确认单或出了预览；
    # 作答中途装上训练类规程时再补（基础规程不算）
    t.on_training = (any(x.role == Role.TRAINER and x.id != "move-coach" for x in loaded)
                   or t.confirmed_now or t.previewed_now)  # fmt: skip
    t.run["actions_prompt"] = t.on_training
    # 改计划、新计划、记训练是跟着规程装的工具（§120）；刚列了确认清单却没交计划时，同一轮提醒它一次，
    # 他换了话题就照他的话题答（提醒里写着，§255 需求 3）
    t.ctx = Context.of(t.case)
    desk = Desk(
        action_handlers(agent, t.user_id, t.text, t.plan, t.ctx, t.snapshot.today, t.run, t.tools_ctx,
                              confirmed=t.confirmed, merge=bool(t.history), blocked=t.must_block or t.unread,
                              snapshot=t.snapshot, known=t.known, remembering=t.remembering,
                              history=t.history, relog=t.logged_now, pictured=bool(t.files.images)),
        has_plan=t.plan is not None, must_plan=t.confirmed_now and not (t.must_block or t.unread),
        want_plan=t.intent == "plan" and not (t.must_block or t.unread),
    )  # fmt: skip
    # 还没确认的卡片：改它的工具这一轮也给（规程不会带到下一轮，§314、§316）；说不要了能作废（§333 需求 6）
    desk.unlock([x for k in t.pending for x in CARD_TOOLS[k]] + ([DROP_CARD] if t.pending else []))
    t.toolbox.actions = desk
    t.toolbox.loaded = t.run["skills"][Role.GENERAL.value]  # 同一份：作答中装上的接着记
    t.run["_said"] = t.toolbox.said  # 这一轮查到和做了的，答完留给后面几轮（§254）
    t.run["_desk"] = desk  # 这一轮出了异常时作废它存下的预览（generate_response 里）
    if "_t0" in t.run:  # 作答前的准备（读数据、选规程……）用了多少毫秒（§165）
        t.run["pre_ms"] = int((time.perf_counter() - t.run["_t0"]) * 1000)
    return desk
