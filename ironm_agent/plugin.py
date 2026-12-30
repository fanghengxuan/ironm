"""iron-m 的 Agent：通过 mirobody 的 Agent 插件接口替换它自带的 Agent。

一轮回答：安全前置（规则）→ 读档案、状态和本会话上下文 → 单 Agent 作答（规程用到再装、工具按需调用）
→ 规则核对；回答发出后在后台写记忆、要点、身体情况（不拖慢回答，失败也不影响回答）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid
from collections import Counter
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Coroutine,
    Mapping,
    Sequence,
)
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from datetime import date
from functools import partial
from typing import Any

from ironm_agent import jobs
from ironm_agent.actions import (
    Desk,
)
from ironm_agent.agent import respond
from ironm_agent.attachments import Attachments
from ironm_agent.attachments import read as read_attachments
from ironm_agent.casefile import Snapshot
from ironm_agent.checks import plain
from ironm_agent.clarify import (
    HEAD,
    confirm_ask,
    missing_intake,
)
from ironm_agent.compose import Composed, revise, solo
from ironm_agent.constraints import Violation, annotate
from ironm_agent.constraints import check as check_constraints
from ironm_agent.day_state import DayStore, default_day
from ironm_agent.error_at import where
from ironm_agent.experts import Consultation
from ironm_agent.goal import GoalStore, default_goal
from ironm_agent.harness import TraceStore, new_turn, react
from ironm_agent.healthdata import Lab
from ironm_agent.illness import (
    IllnessStore,
    default_illness,
    mentions,
)
from ironm_agent.illness import active as active_illness
from ironm_agent.illness import (
    recent as recent_illness,
)
from ironm_agent.judge import judge
from ironm_agent.kb import KnowledgeBase, default_kb
from ironm_agent.llm import ModelsConfig, ModelUnavailable, TurnLLM, load_models
from ironm_agent.memory import (
    USER,
    Turn,
    recent,
    split_thread,
    turns_from_lines,
)
from ironm_agent.memory_prefs import due as prefs_due
from ironm_agent.memory_store import Item, MemoryStore, default_store
from ironm_agent.memory_view import Recall
from ironm_agent.options import OptionStore, ask_options, choices, default_options, says_today
from ironm_agent.personal import Personal, personal_basics
from ironm_agent.render import (
    SOURCES_FULL,
    SOURCES_ID,
    SOURCES_NAME,
    TURN_ID,
    answer_text,
    consultation_summary,
    finished,
    notice,
    sections_text,
    sources_brief,
    sources_text,
    split_research,
    started,
    text_block,
)
from ironm_agent.roles import COACH_NAME, Role
from ironm_agent.router import concerns_of
from ironm_agent.safety.emergency import assess
from ironm_agent.safety.refusals import default_refusals
from ironm_agent.safety.replies import (
    four_section,
    refusal_sections,
)
from ironm_agent.session_summary import (
    SummaryStore,
    default_summaries,
    promise_drops,
)
from ironm_agent.skills import situational
from ironm_agent.spoken import (
    HELP,
    REFUSAL_NEEDS,
    URGENT,
    say,
    urgent_needs,
)
from ironm_agent.training import (
    DRAFT_HOURS,
    Draft,
    Plan,
    TrainingStore,
    WorkoutLog,
    default_training,
    schedule_line,
)
from ironm_agent.triggers import PainStore, default_pain
from ironm_agent.turn_actions import CARD_TOOLS
from ironm_agent.turn_after import (
    _after_answer,
    _keep_notes,
    _keep_options,
    _memory_context,
    _offer,
    _read_body,
    _refresh_prefs,
    _remember,
    _remember_now,
    _settle_state,
    _summarize,
)
from ironm_agent.turn_checks import (
    CONFIRM_NOTE,
    UNREAD_FIXED,
    Fixed,
    _replies,
    add_help,
    blocked_plan,
    closing,
    drop_doses,
    must_say,
    opening,
    unread_plan,
)
from ironm_agent.turn_context import (
    OneTurn,
    _conversation,
    _read_day,
    _read_training,
    _read_turns,
    brief,
    equip,
    open_turn,
    seat,
)
from ironm_agent.turn_notes import (
    NotesStore,
    default_notes,
    notes_text,
)

_log = logging.getLogger("ironm_agent.run")
# 他这句在问数字、问有没有研究：研究数据留在正文（§495）。按词判断：判错只是多留一个数，
# 不值得为它在作答说明里再加一格
_ASKS_NUMBER = re.compile(r"多大|多少|多高|几成|误差|比例|概率|数据|研究")
MODEL_JUDGED_REFUSALS = frozenset({"diagnosis"})  # 这几类由作答的模型按常驻规矩判断，不按词表拦（§295）
QUEUE_WAIT_S = 90  # 同一个人的上一句没答完，下一句最多等多少秒（§506）
SAVE_GAP_S = 0.3  # 上一句答完到存进对话记录的间隔
SYNC_WAIT_S = 8  # 作答前最多等上一轮的档案与记忆更新多少秒（spec [2026-10-23] §51）

FAILED = "IronM 这次没能回答，请稍后再试。"
# 每个人用自己的模型（§167）：没填时普通问题这样回；急症、红旗照样按规则给固定的安全回答
NO_MODEL_CHAT = "先在「我 → 模型和 API」填你自己的模型，IronM 才能回答。记训练、看计划不用填也能用。"
SETTINGS_DOWN = "读不到你的模型设置，请稍后再试。"



def _in_order(first: Coroutine[Any, Any, None] | None, then: Coroutine[Any, Any, None]) -> Coroutine[Any, Any, None]:
    """后台两件事按顺序做（§323：先存回答里答应的回访，再整理记忆）；没有前一件就是后一件本身。"""
    if first is None:
        return then

    async def both() -> None:
        await first
        await then

    return both()


class _NoModel:
    """没有可用的模型（§167）：调用一律失败，安全前置退回固定回答；其余这一轮不作答。"""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def chat(self, *_: Any, **__: Any) -> Any:
        raise ModelUnavailable("no_model")


# 词表里算急症、但常被知识问法撞上的（"低血糖为什么会头晕"）：也交给作答的模型判断（§335 需求 1）
SOFT_EMERGENCY = frozenset({"EM-HYPOGLYCEMIA"})
NO_TEXT = "没有收到文字问题。"
NO_ANSWER = "抱歉，这次没答上来，过一会儿再问我一次吧。"
CARD_ONLY = "这次的说明没来得及写完，改动在下面的卡片里，看一下再确认；有想问的再问我。"  # §371
# 不做关爱圈（项目负责人决定）：提问人和数据的主人不是同一个人时，不读写对方的数据和记忆
HELP_ASK = "IronM 只回答你自己的问题，暂不支持替别人提问或查看别人的数据。"


def question_of(messages: list[dict[str, Any]]) -> str:
    """取出本轮的文字：内容是字符串就直接用；是多段内容就拼接其中的文字段。"""
    if not messages:
        return ""
    content = messages[-1].get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            p.get("text", "") for p in content if isinstance(p, Mapping) and p.get("type") == "text"
        ]
        return "".join(str(p) for p in parts).strip()
    return ""


RETHINK = ("说了今天的状态",)  # 这些事之后管家重看今天（§163 需求 3）


async def default_coach_eval(user_id: str, reason: str, force: bool) -> None:
    """管家重新评估当前方案，用线上的存储（测试里换掉）。"""
    from ironm_agent.coach_state import evaluate
    from ironm_agent.web_more import coach_deps

    deps = coach_deps()
    await evaluate(user_id, deps, reason=reason, force=force)
    wake_review(user_id, deps, reason, force)


def wake_review(user_id: str, deps: Any, reason: str, force: bool) -> None:
    """评估之后要不要叫醒管家复盘：每天第一次提问跑当天的（§85）；他说了身体的事重看今天，不按规则改（§163）。"""
    from ironm_agent import review

    if not force:
        review.daily_later(user_id, deps)
    elif reason in RETHINK:
        review.rerun_later(user_id, deps, reason)


# 本会话里这些回答给全文、不压成要点（列给他确认的条件、给出过的预览，spec [2026-10-23] §68）
KEEP_WHOLE = (HEAD, *CONFIRM_NOTE.values())
@dataclass(frozen=True)
class Reply:
    """这一轮发给他的。"""

    blocks: list[dict[str, Any]]
    cards: bool = False  # 里面可能有卡片：发出去后再出什么事也不作废
    newest: bool = False  # 同一类以前没确认的卡片作废


def _risk_text(t: OneTurn, desk: Desk) -> str:
    return "\n\n".join(x for x in (t.fixed_risk, desk.done_note()) if x)


def _unread_text(t: OneTurn, desk: Desk) -> str:
    return "\n\n".join(x for x in (t.refusal_fixed, UNREAD_FIXED, desk.done_note()) if x)


async def _steps_until(
    task: asyncio.Task[Any], steps: asyncio.Queue[tuple[str, str, str, bool | None]]
) -> AsyncIterator[dict[str, Any]]:
    """作答进行时，把每一步的开始和结束发给页面（§165）；作答完了把剩下的发完。"""
    while True:
        getting = asyncio.ensure_future(steps.get())
        try:
            done, _ = await asyncio.wait({task, getting}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if not getting.done():
                getting.cancel()
        if getting not in done:
            break
        yield _step_block(getting.result())
    while not steps.empty():
        yield _step_block(steps.get_nowait())


def _event(key: str, **args: Any) -> dict[str, Any]:
    """给页面出按钮、列表用的一条，不进正文。"""
    return {"type": "tool_call", "id": key, "name": "", "args": args}


def _step_block(e: tuple[str, str, str, bool | None]) -> dict[str, Any]:
    sid, name, detail, ok = e
    return started(sid, name, detail) if ok is None else finished(sid, "", ok=ok)


@dataclass
class Live:
    """同一个人的几句话之间要共用的（§506）。shortcut: 只管一个服务进程；开多进程时换成数据库里的锁。"""

    locks: dict[str, asyncio.Lock] = field(default_factory=dict)
    turns: dict[str, asyncio.Lock] = field(default_factory=dict)
    pending: dict[str, set[asyncio.Task[None]]] = field(default_factory=dict)


_LIVE = Live()


class IronMAgent:
    """mirobody 的 Agent 槽位：同一个进程只有这一个 Agent。"""

    def __init__(
        self,
        *,
        health: Any | None = None,
        kb: KnowledgeBase | None = None,
        models: ModelsConfig | None = None,
        environ: Mapping[str, str] | None = None,
        snapshot: Callable[[str], Awaitable[Snapshot]] | None = None,
        files: Mapping[str, Any] | None = None,
        memory: MemoryStore | None = None,
        training: TrainingStore | None = None,
        history: Callable[[str, str], Awaitable[list[str]]] | None = None,
        earlier: Callable[[str], Awaitable[str]] | None = None,
        sources: Callable[[str, str], Awaitable[str | None]] | None = None,
        remember: bool = True,
        observe: Callable[[dict[str, Any]], None] | None = None,
        pain: PainStore | None = None,
        illness: IllnessStore | None = None,
        day: DayStore | None = None,
        medications: Any | None = None,
        medical: Any | None = None,
        traces: TraceStore | None = None,
        goals: GoalStore | None = None,
        summaries: SummaryStore | None = None,
        **kwargs: Any,
    ) -> None:
        self._summaries = (
            summaries  # 会话摘要（spec [2026-10-23] §73，默认用数据库里 iron-m 自己的表）
        )
        self._traces = (
            traces  # 运行框架的轨迹（spec [2026-10-23] §31，默认用数据库里 iron-m 自己的表）
        )
        # mirobody 的用药记录与医学知识（spec [2026-10-23] §25）；测试时换成假的，注入了 health 却没给的不用
        self._meds = medications
        self._medical = medical
        self._pain = pain  # 说疼的部位和日期（触发型调整用，默认用数据库里 iron-m 自己的表）
        self._illness = illness  # 生病记录（spec [2026-10-23] §46，默认用数据库里 iron-m 自己的表）
        self._coach_store: Any = None  # 管家的方案（§84 读"不用这样调"；None 用线上的，测试里换掉）
        self._readings: Any = (
            None  # 自己记的读数、饮食记录、热量调整（§122 对话里记；None 用线上的）
        )
        self._meals: Any = None
        self._water: Any = None
        self._form_checks: Any = None  # 动作视频分析（§336 需求 10）；测试时换成内存版
        self._posture: Any = None  # 体态评估（§421）；测试时换成内存版
        self._diet: Any = None
        self._body: Any = None  # 身体情况（§265）；None 用数据库里的，测试里换成内存版
        self._reports: Any = None  # 读体检报告的方式（§265）；None 读 mirobody 存的文件原文
        self._body_busy: set[str] = set()  # 正在后台读身体情况的人（别同时读两遍）
        self._kitchen: Any = None  # 自建食谱和饮食计划（§190）；测试里换成内存版
        self._coach_cache: dict[str, tuple[date, Any]] = {}  # 同一轮只读一次管家方案（§97）
        self._memory_cache: dict[str, list[Item]] = {}  # 同一轮只读一次记忆（§206）
        self._memory_down: set[str] = set()  # 这一轮没读到记忆的人（§512）
        self._web_search: Any = None  # 联网搜索（§91）；None 时按环境变量里的密钥配，测试里换成假的
        self._web_log: Any = None  # 联网查询的待审清单；None 用数据库里的
        self._goals = goals  # 目标体重和日期（排新计划前追问时带上，spec [2026-10-23] §55）
        self._day = day  # 今日状态（spec [2026-10-23] §54，默认用数据库里 iron-m 自己的表）
        self._snapshot = snapshot  # 这个人的档案、健康数据与指标（默认与数据页同一份计算）
        self._files: dict[str, Any] = dict(files or {})  # 读附件的方式（测试时换成假的）
        self._memory = memory  # 长期记忆（默认用数据库里 iron-m 自己的表）
        self._training = training  # 训练计划、训练记录与预览（默认用数据库里 iron-m 自己的表）
        # 以下几项给考题用：本会话前几轮、上一条回答的来源（默认读 mirobody 的对话记录）、
        # 回答后是否提取记忆、每轮结束时拿到运行记录
        self._history = history
        self._transcript: Callable[[str], Awaitable[list[str]]] | None = (
            None  # 测试时换掉读整个会话
        )
        self._earlier = earlier
        # 本会话一问一答的原文（§254）；None 时读 mirobody 的对话记录，注入了 history 的考题按那几行排
        self._turns: Callable[[str, str], Awaitable[list[Turn]]] | None = None
        self._notes: NotesStore | None = None  # 每轮查到和做了的（§254）；None 用数据库里 iron-m 自己的表
        self._labs: Callable[[str], Awaitable[list[Lab]]] | None = None  # 化验最近一次（§255）；None 读 mirobody
        self._options: OptionStore | None = None  # 推荐过的选项（§259）；None 用数据库里 iron-m 自己的表
        self._sources = sources
        self._remember_on = remember
        # 今天的状态、记忆在回答发出后由管家在后台读了再记（§166）；False 时照 §122、§145 作答时当场调工具
        self._record_after = True
        self._observe = observe
        # 底座每问一句新建一个 agent：要跨两句话记住的放在 _LIVE 里整个服务共用（§506）；考题、测试换了存储的各用各的
        live = _LIVE if memory is None else Live()
        self._locks = live.locks  # 同一个人的记忆提取一次只跑一个
        self._turns_now = live.turns  # 同一个人连着发两句，按顺序答（§506）
        self._tasks: set[asyncio.Task[None]] = set()  # 后台提取记忆的任务
        jobs.AGENTS.add(self)  # 关停时等它们做完（§485）
        # 每个人还没写完的档案与记忆更新：下一轮作答前先等它们做完（spec [2026-10-23] §51）
        self._pending = live.pending
        self._sync_wait = SYNC_WAIT_S
        self._health = health
        self._kb = kb or default_kb()
        # 显式给了模型配置（评测、回放的本机直跑）就用它；网页和 App 的问答用每个人自己填的（§167）
        self._fixed = models is not None
        self._models = models or load_models()
        self._environ = environ if environ is not None else os.environ

    @classmethod
    def load_llm_clients(cls, models: dict[str, Any]) -> dict[str, Any]:
        """告诉 mirobody 网页可以选哪些模型。

        mirobody 的网页先取 /api/models 的第一项作为默认模型，列表为空就无法提问。作答用每个人自己填的
        模型（§167），网页上选哪项不影响回答，所以全部报上去，由 mirobody 按 key 填没填筛（§361）。
        """
        return dict.fromkeys(models, "iron-m")

    async def _own_llm(self, user_id: str) -> TurnLLM | None:
        """这个人自己填的模型（§167，没有默认模型）；没填返回 None，读不到设置时抛出。"""
        if self._fixed:
            return TurnLLM(self._models, self._environ)
        from ironm_agent import user_models

        got = await user_models.own_config(user_id)
        return None if got is None else TurnLLM(*got)

    async def _quiet_llm(self, user_id: str) -> TurnLLM | None:
        """后台的事（摘要、记忆、读身体情况）用：没填或读不到设置都返回 None，这一步就不做（§167）。"""
        try:
            return await self._own_llm(user_id)
        except Exception as e:
            _log.warning("user model unavailable: error_type=%s", type(e).__name__)
            return None

    async def _read_snapshot(self, user_id: str) -> Snapshot:
        """这一轮读一次这个人的数据（共享档案用）；读不到时当作没有数据，不影响作答。"""
        source = self._snapshot
        if source is None:
            from ironm_agent.web import snapshot_for

            source = snapshot_for
        try:
            return await source(user_id)
        except Exception as e:
            _log.warning("snapshot unavailable: error_type=%s", type(e).__name__)
            return Snapshot(failed=True)

    def _pain_store(self) -> PainStore:
        if self._pain is None:
            self._pain = default_pain()
        return self._pain

    async def _coach(self, user_id: str, reason: str, force: bool) -> None:
        """管家重新评估当前方案（spec [2026-10-23] §23）；出错不影响已经发出的回答。"""
        try:
            await default_coach_eval(user_id, reason, force)
        except Exception as e:
            _log.warning("coach evaluate failed: error_type=%s", type(e).__name__)

    async def _paused(self, user_id: str) -> bool:
        """他暂停了记忆没有；读不到当作没暂停（写入时还会再看一次）。"""
        try:
            return bool(await self._memory_store().paused(user_id))
        except Exception as e:
            _log.info("memory pause unknown: error_type=%s", type(e).__name__)
            return False

    async def _pending_cards(self, user_id: str) -> dict[str, Any]:
        """五种卡片里还没确认的（§316，照 24 小时有效期）；读不到的那种当没有。"""
        store = self._training_store()
        kinds = list(CARD_TOOLS)
        got = await asyncio.gather(*(store.pending_plan(user_id, DRAFT_HOURS * 60, kind=k) for k in kinds),  # type: ignore[arg-type]
                                   return_exceptions=True)  # fmt: skip
        return {k: d for k, d in zip(kinds, got, strict=True) if d is not None and not isinstance(d, BaseException)}

    async def _gear_said(self, user_id: str, items: Sequence[Item]) -> list[Draft]:
        """说过、卡片没点的器材（§506）：档案里器材更新以后出的，过了 24 小时有效期的也算；最近 3 张，先说的在前。"""
        saved = max((x.updated for x in items if x.category == "equipment"), default=None)
        try:
            rows = await self._training_store().pending(user_id, "gear")
        except Exception as e:
            _log.warning("gear cards unavailable: error_type=%s", type(e).__name__)
            return []
        return [d for d in rows if saved is None or d.created > saved][-3:]

    def _training_store(self) -> TrainingStore:
        if self._training is None:
            self._training = default_training()
        return self._training

    def _memory_store(self) -> MemoryStore:
        if self._memory is None:
            self._memory = default_store()
        return self._memory

    def _summary_store(self) -> SummaryStore:
        if self._summaries is None:
            self._summaries = default_summaries()
        return self._summaries

    async def _memory_items(self, user_id: str) -> list[Item]:
        """这个人的记忆（含被取代、已结束的，归档了的不取，§157）；读不到时当作没有。
        一轮只读一次（§206）：档案、工具和四层记忆用同一份，每轮开始时清掉。"""
        cached = self._memory_cache.get(user_id)
        if cached is not None:
            return list(cached)
        try:
            rows = await self._memory_store().items(user_id, current_only=False, recent=date.today())
        except Exception as e:
            _log.warning("memory unavailable: error_type=%s", type(e).__name__)
            rows = []
            self._memory_down.add(user_id)  # 不能当成他没有伤病（§512）
        self._memory_cache[user_id] = rows
        return list(rows)

    def _options_store(self) -> OptionStore:
        if self._options is None:
            self._options = default_options()
        return self._options

    def _notes_store(self) -> NotesStore:
        if self._notes is None:
            self._notes = default_notes()
        return self._notes

    def _illness_store(self) -> IllnessStore:
        if self._illness is None:
            self._illness = default_illness()
        return self._illness

    def _goal_store(self) -> GoalStore:
        if self._goals is None:
            self._goals = default_goal()
        return self._goals

    def _day_store(self) -> DayStore:
        if self._day is None:
            self._day = default_day()
        return self._day

    def _readings_store(self) -> Any:
        """自己记的读数（体重、腰围……）写进健康记录（§26）；测试里换成内存版。"""
        if self._readings is None:
            from ironm_agent.readings import default_readings

            self._readings = default_readings()
        return self._readings

    def _posture_store(self) -> Any:
        if self._posture is None:
            from ironm_agent.posture import default_posture

            self._posture = default_posture()
        return self._posture

    def _form_store(self) -> Any:
        if self._form_checks is None:
            from ironm_agent.form_checks import default_form_checks

            self._form_checks = default_form_checks()
        return self._form_checks

    def _water_store(self) -> Any:
        if self._water is None:
            from ironm_agent.water import default_water

            self._water = default_water()
        return self._water

    def _meals_store(self) -> Any:
        if self._meals is None:
            from ironm_agent.meals import default_meals

            self._meals = default_meals()
        return self._meals

    def _diet_store(self) -> Any:
        if self._diet is None:
            from ironm_agent.diet_adjust import default_diet

            self._diet = default_diet()
        return self._diet

    def _kitchen_store(self) -> Any:
        if self._kitchen is None:
            from ironm_agent.recipes import default_diet_store

            self._kitchen = default_diet_store()
        return self._kitchen

    async def _diet_plan_facts(self, user_id: str) -> tuple[dict[str, Any], str, dict[str, Any]] | None:
        """现在的饮食计划（§190）：工作日、周末一天合计（和饮食页同一份算法），最近从方案库套用的方案名，
        和工作日、周末每顿吃什么（§257）；读不到时 None。"""
        from ironm_agent.web_diet import plan_days
        from ironm_agent.web_diet_library import applied_name

        try:
            kitchen = self._kitchen_store()
            sets, totals = await plan_days(kitchen, self._meals_store(), user_id)
            name = await applied_name(user_id, kitchen)
        except Exception as e:
            _log.warning("diet plan unavailable: error_type=%s", type(e).__name__)
            return None
        return totals, name, sets

    async def _recall(self, user_id: str) -> Recall:
        """作答前读这个人的有效记忆；读不到时当作没有记忆，不影响作答。
        和四层记忆用同一次读出来的（§206），所以归档了的也不在里面（§157）。"""
        rows = await self._memory_items(user_id)
        return Recall.of([x for x in rows if x.status != "superseded"])

    async def _keep_gaps(self, user_id: str, gaps: Any) -> None:
        """没覆盖到的记下来（§265 需求 8）。"""
        from ironm_agent.body_gaps import default_gaps

        try:
            await (getattr(self, "_gaps", None) or default_gaps()).add(user_id, gaps)
        except Exception as e:
            _log.warning("body gaps not kept: error_type=%s", type(e).__name__)

    def _later(self, user_id: str, work: Coroutine[Any, Any, None], *, wait: bool = True) -> None:
        """在后台更新这个人的档案或记忆；下一轮作答前会先等它做完。wait=False：慢、又不影响下一句的，不等。"""
        task = asyncio.create_task(work)
        pending = self._pending.setdefault(user_id, set())
        for group in (self._tasks, pending) if wait else (self._tasks,):
            group.add(task)
            task.add_done_callback(group.discard)

    async def _sync(self, user_id: str, run: dict[str, Any]) -> None:
        """等这个人上一轮还没写完的更新，最多等 _sync_wait 秒；没等完照常作答（spec [2026-10-23] §51）。"""
        pending = [t for t in self._pending.get(user_id, ()) if not t.done()]
        if not pending:
            return
        start = time.perf_counter()
        _, left = await asyncio.wait(pending, timeout=self._sync_wait)
        run["sync_ms"] = int((time.perf_counter() - start) * 1000)
        if left:
            run["sync_timeout"] = len(left)

    async def settle(self) -> None:
        """等后台的记忆提取做完（测试与停机时用）。"""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def _meds_source(self) -> Any | None:
        if self._meds is None and self._health is None:  # 线上：用 mirobody 的用药记录工具
            from mirobody.agent.tools.medications_service import MedicationsService

            self._meds = MedicationsService()
        return self._meds

    def _medical_source(self) -> Any | None:
        """部署配置了医学知识（离线索引或联网）时才有。"""
        if self._medical is not None:
            return self._medical
        try:
            from mirobody.agent.knowledge import tools as medical

            from ironm_agent.medical_terms import in_english

            return in_english(medical.search) if medical.scopes() else None  # 只认英文：查之前把中文换成英文（§265）
        except Exception as e:
            _log.warning("medical knowledge unavailable: error_type=%s", type(e).__name__)
            return None

    def _health_source(self) -> Any:
        if self._health is None:
            from mirobody.agent.tools.health_indicators_service import HealthIndicatorsService

            self._health = HealthIndicatorsService()
        return self._health

    async def generate_response(
        self,
        user_id: str,
        messages: list[dict[str, Any]],
        language: str = "",
        session_id: str = "",
        file_list: list[dict[str, Any]] | None = None,
        provider: str = "",
        prompt_name: str = "",
        **kwargs: Any,
    ) -> AsyncGenerator[dict[str, Any]]:
        """同一个人的上一句还没答完就排队（§506）：等它答完、存好再答这一句；等太久就不等了。"""
        lock = self._turns_now.setdefault(user_id, asyncio.Lock())
        waited, mine = lock.locked(), False
        if not (waited and assess(question_of(messages)).level != "none"):  # 急症、红旗不等上一句（§512）
            try:
                await asyncio.wait_for(lock.acquire(), QUEUE_WAIT_S)
                mine = True
            except TimeoutError:
                _log.warning("turn queue: waited %ss, going ahead", QUEUE_WAIT_S)
        try:
            if waited and mine:
                await asyncio.sleep(SAVE_GAP_S)  # 上一句的回答在流结束后才存库，等它落下
            async with aclosing(self._respond(user_id, messages, session_id, file_list)) as blocks:
                async for block in blocks:
                    yield block
        finally:
            if mine:
                lock.release()

    async def _respond(
        self, user_id: str, messages: list[dict[str, Any]], session_id: str, file_list: list[dict[str, Any]] | None
    ) -> AsyncGenerator[dict[str, Any]]:
        run: dict[str, Any] = {"turn": uuid.uuid4().hex[:12], "path": "error", "agent": "single"}
        start = time.perf_counter()
        run["_t0"] = start
        llm: Any = _NoModel()
        problem = ""  # 没有可用的模型时这一轮怎么说（§167）
        try:
            own = await self._own_llm(user_id)
            if own is None:
                problem = NO_MODEL_CHAT
            else:
                llm = own
        except Exception as e:  # 读不到他的模型设置：如实说，不当成没填，也不换成别的模型
            _log.warning("user model unavailable: error_type=%s", type(e).__name__)
            problem = SETTINGS_DOWN
        said: dict[str, Any] = {}  # 这一轮的回答（交给后台提取记忆，不进日志）
        # 这一轮的编号：页面上点"有用 / 没用"时带回来，评价记到这一轮的轨迹上（spec [2026-10-23] §31）
        yield {"type": "tool_call", "id": TURN_ID, "name": "", "args": {"turn": run["turn"]}}
        yield {"type": "tool_result", "tool_call_id": TURN_ID, "content": "", "status": "ok"}
        try:
            text = question_of(messages)
            if not text:
                run["path"] = "no_text"
                yield notice(NO_TEXT)
                return
            if problem and assess(text).level == "none":  # 急症、红旗照样走下去，给规则里的固定安全回答
                run["path"] = "no_model"
                yield text_block(problem)
                return
            async for block in self._turn(user_id, session_id, text, llm, run, said, file_list):
                yield block
            run["state_by"] = "model" if run.get("_judged_state") else "keyword"
            # 回答后记状态、整理记忆（§114、§166）：不先用关键词判断（§68）；两样都要时只调一次模型（§207）
            extracting = "answer" in said and self._remember_on and not said.get("remembered")
            history = said.get("history") or []
            # 回答里答应的回访先存好，整理记忆时才看得到、不再另记一条（§323）
            if "answer" in said and run.get("_offered") and (drops := promise_drops(list(run["_offered"][1]), [str(said["answer"])],
                                                                                 date.today())):  # fmt: skip
                run["followup_dropped"] = dict(Counter(drops))  # 扔掉的回访：只记原因类别和条数（§412）
            promised = (_keep_options(self, user_id, session_id, run, text, str(said["answer"]))
                        if "answer" in said and run.get("_offered") and any(run["_offered"]) else None)  # fmt: skip
            if extracting and self._record_after and run["state_by"] == "model":
                self._later(user_id, _in_order(promised, _after_answer(self, user_id, text, run, said)))
            else:  # 只要一样：照旧各调各的
                self._later(user_id, _settle_state(self, user_id, text, run, history))
                if extracting:
                    self._later(user_id, _in_order(promised, _remember(self, user_id, text, said["answer"],
                                                                            _memory_context(self, history))))  # fmt: skip
                elif promised is not None:
                    self._later(user_id, promised)
            if "answer" in said and run.get("turn") and (kept := notes_text(run.get("_said") or [])):
                self._later(user_id, _keep_notes(self, user_id, session_id, run["turn"], kept), wait=False)
            if "answer" in said and self._remember_on:
                if said.get("remembered"):  # 单 Agent 这一轮已经当场记了（§68）
                    run["memory_extract"] = "agent"
                # 每天第一次提问时管家评估一次（今天评估过就不再算）
                self._later(user_id, self._coach(user_id, "每天第一次提问", False), wait=False)
                # 会话摘要（§73）：到了该写的时候才调模型
                turns = sum(1 for x in said["history"] if x.startswith(USER)) + 1
                self._later(user_id, _summarize(self, user_id, session_id, turns), wait=False)
                if prefs_due(user_id):  # 每天第一次回答之后，后台更新训练记录得出的偏好
                    self._later(user_id, _refresh_prefs(self, user_id, run.get("_kcal_target")), wait=False)
                if (snap_now := run.pop("_body_snap", None)) is not None:  # 化验、报告、用药变了才读（§265），不让下一轮等它
                    task = asyncio.create_task(_read_body(self, user_id, snap_now))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
        except Exception as e:  # 不把异常原文给用户
            _log.error("turn failed: error_type=%s", type(e).__name__)
            run["error_type"], run["error_at"] = type(e).__name__, where(e)
            done = run["_desk"].done_note() if run.get("_desk") is not None else ""
            if (red := run.get("_red")) is not None:  # 出错也不能丢掉安全回答
                yield text_block(sections_text(four_section(_replies(), red)))
            else:
                yield {"type": "error", "message": "\n\n".join(x for x in (FAILED, done) if x)}
        finally:
            self._memory_cache.pop(user_id, None)  # 这一轮读的记忆用完就放掉（§206）
            # 这一轮存下、卡片却没发出去的预览（出错、断开、被取消）作废（§120）；放进后台，取消时也能跑完
            if (desk := run.pop("_desk", None)) is not None and desk.drafts:
                self._later(user_id, self._drop_drafts(user_id, desk.drafts))
            run["ms"] = int((time.perf_counter() - start) * 1000)
            run["model_calls"] = len(llm.calls)
            run["model_failures"] = sum(1 for c in llm.calls if not c.ok)
            # 作答用的哪个模型：核对汇总按模型分（§333 需求 2），只是模型名
            run["model"] = next((c.model for c in llm.calls if c.stage == "expert"), "")
            # 每次调用模型各用了多少毫秒、输入多少、命中缓存多少（§165）
            run["calls_ms"] = [f"{c.stage}:{c.ms}" for c in llm.calls]
            run["prompt_tokens"] = sum(c.prompt for c in llm.calls)
            run["cache_hit"] = sum(c.cached for c in llm.calls)
            run["budget_hit"] = len(llm.calls) >= self._models.turn_budget
            # 耗时放在前面：mirobody 会截断过长的日志行；各环节明细（_ 开头）只进轨迹，不进日志
            first = (
                "turn",
                "path",
                "action",
                "actions",  # 动作工具：只有工具名和结果类别（§120），放前面免得被截断
                "agent",
                "ms",
                "memory",
                "memory_ms",
                "model_calls",
                "model_failures",
            )
            ordered = {k: run[k] for k in first if k in run} | run
            line = {k: v for k, v in ordered.items() if not k.startswith("_")}
            _log.info("ironm turn %s", json.dumps(line, ensure_ascii=False))
            if self._observe is not None:
                self._observe(dict(ordered))
            if run["path"] != "no_text":
                task = asyncio.create_task(self._save_trace(user_id, session_id, dict(ordered)))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

    def _trace_store(self) -> TraceStore:
        if self._traces is None:
            from ironm_agent.harness import default_traces

            self._traces = default_traces()
        return self._traces

    async def _save_trace(self, user_id: str, session_id: str, run: dict[str, Any]) -> None:
        """后台存这一轮的轨迹（spec [2026-10-23] §31）；失败只记日志，不影响回答。"""
        try:
            turn = new_turn(user_id, session_id, run)
            await self._trace_store().add(turn)
        except Exception as e:
            _log.warning("trace save failed: error_type=%s", type(e).__name__)

    async def _react(self, user_id: str, session_id: str, text: str, history: list[str]) -> None:
        """这句话是对上一轮的反应（说不对、换个说法再问）时，记到上一轮的轨迹上。"""
        previous = next((x[len(USER) :] for x in reversed(history) if x.startswith(USER)), None)
        try:
            await react(self._trace_store(), user_id, session_id, text, previous)
        except Exception as e:
            _log.warning("trace react failed: error_type=%s", type(e).__name__)

    async def _turn(
        self,
        user_id: str,
        session_id: str,
        text: str,
        llm: TurnLLM,
        run: dict[str, Any],
        said: dict[str, Any],
        file_list: list[dict[str, Any]] | None = None,
    ) -> AsyncGenerator[dict[str, Any]]:
        # 1. 安全前置：判定只用规则。急症与红旗交给模型说，代码查必须说到的几点（停下、120 或就医、
        #    不给训练安排），没说到或模型失败时退回四段式固定回答（spec [2026-10-23] §86）；不读数据、不调工具
        self._coach_cache.pop(user_id, None)  # 管家方案每轮重新读一次（§97）
        self._memory_cache.pop(user_id, None)  # 记忆也是（§206）
        self._memory_down.discard(user_id)
        assessment = assess(text)
        # 诊断由作答的模型按常驻规矩判断，不按词表拦（§295："也没什么病"被"什么病"拦下）
        refused_kinds = [k for k in default_refusals().detect(text).kinds if k not in MODEL_JUDGED_REFUSALS]
        replies = _replies()
        run["safety"] = assessment.level
        run["refusals"] = refused_kinds
        asker, _ = split_thread(session_id)
        # 轻生念头的说法常用来形容练得累（"累得想死"）：先由模型判断，明确说不是才交给作答的模型（§515）；
        # 固定路径的话同时在写，真的不多等
        idea = assessment.level == "red_flag" and "mental_health" in assessment.categories and not (asker and asker != user_id)
        doubt = asyncio.create_task(self._not_meant(llm, session_id, text)) if idea else None
        if "mental_health" not in assessment.categories and not (asker and asker != user_id) and (  # 轻生自伤、替别人问照旧走固定路径
            assessment.level == "red_flag"
            or (assessment.level == "emergency" and all(r in SOFT_EMERGENCY or r.startswith("RF-") for r in assessment.rule_ids))
        ):
            # 红旗（单个说法，如"头晕""胸闷"）：知识问法、说别人的常被误判成急症（§335 需求 1），
            # 交给作答的模型结合上文判断；它判断是急症时代码照旧查必须说到的几点，没说到换固定的话
            run["_red"] = assessment
            assessment = assessment.model_copy(update={"level": "none"})
        if assessment.level != "none":
            run["path"] = "safety"
            sections = four_section(replies, assessment) + refusal_sections(replies, refused_kinds)
            saying = asyncio.create_task(say(
                llm, URGENT, "\n".join(f"{x.title}：{x.text}" for x in sections), text,
                urgent_needs(assessment.level, assessment.categories)
                + tuple(n for k in refused_kinds for n in REFUSAL_NEEDS[k]),  # 急症里要代叫的：没说不能代叫换固定的话（§402）
            ))  # fmt: skip
            if doubt is None or not await doubt:
                spoken = await saying
                run["safety_by"] = "model" if spoken else "fixed"
                yield text_block(spoken or sections_text(sections))
                return
            saying.cancel()
            del run["path"]
            run["_red"] = assessment  # 作答的模型再判断一次，两次都说不是才算（§515）
        # 拒答：交给模型说（没提医生时再补固定的一句，§86）
        prefix = "".join(replies.refusals[k] for k in refused_kinds)
        run["_refused"] = prefix

        if asker and asker != user_id:  # 关爱圈里替别人问：只说明不支持（不读对方数据，§86）
            run["path"] = "help_ask"
            spoken = await say(llm, HELP, "", text)
            run["help_by"] = "model" if spoken else "fixed"
            yield text_block(spoken or HELP_ASK)
            return

        # 2. 读本会话前几轮与这个人的记忆（全部有效记忆，不靠检索）；同时开始读他的数据（档案、健康数据、
        #    指标）
        if run.get("_red") is None:  # 红旗不等（§512）
            await self._sync(user_id, run)  # 先等上一轮的档案和记忆写完再读（spec [2026-10-23] §51）
        read = time.perf_counter()
        history, recall, ill, day, turns = await asyncio.gather(
            (self._history or partial(recent, keep=KEEP_WHOLE))(
                session_id, text
            ),  # 确认条件、卡片说明完整保留（§68）
            self._recall(user_id),
            # 生病记录、今日状态作答前只读（§114）：他这句说了什么由管家判断，作答后再写；管家失败才按关键词
            recent_illness(self._illness_store(), user_id, date.today()),
            _read_day(self, user_id, run),
            _read_turns(self, session_id, text),
        )
        if not turns and self._history is not None and self._turns is None:  # 考题注入的是几行
            turns = turns_from_lines(history)
        run["_turns"] = turns
        # 交给作答模型的本会话上下文（§254）：和下面读数据同时准备
        run["_conv"] = asyncio.create_task(_conversation(self, user_id, session_id, turns, run))
        run["_day"] = day
        if not active_illness(ill, date.today()):
            # 没有正在进行的生病：跟生病有关的近期事件和建议不再交给作答的模型（spec [2026-10-23] §46）
            recall = recall.without(
                lambda x: x.category in ("event", "advice") and mentions(x.content)
            )
        run["_ill"] = ill
        run["memory"] = len(recall.items)
        if user_id in self._memory_down:
            run["memory_failed"] = True
        if recall.dropped:
            run["memory_dropped"] = (
                recall.dropped
            )  # 记忆超过上限、按优先级没读的条数（spec [2026-10-23] §17）
        run["memory_ms"] = int((time.perf_counter() - read) * 1000)
        said["history"] = history
        reacting = asyncio.create_task(self._react(user_id, session_id, text, history))
        self._tasks.add(reacting)
        reacting.add_done_callback(self._tasks.discard)
        snap = asyncio.create_task(self._read_snapshot(user_id))
        train = asyncio.create_task(_read_training(self, user_id, date.today()))
        basics = asyncio.create_task(personal_basics(self._health_source(), user_id, session_id))
        files = await read_attachments(user_id, file_list, **self._files)
        if file_list:
            run["attachments"] = {"images": len(files.images), "reports": len(files.reports),
                                  "skipped": len(files.skipped)}  # fmt: skip
        try:
            async for block in self._single_turn(
                user_id,
                session_id,
                text,
                history,
                recall,
                llm,
                run,
                said,
                prefix,
                snap,
                train,
                basics,
                files,
            ):
                yield block
        finally:
            for task in (snap, train, basics):
                task.cancel()

    async def _single_turn(
        self,
        user_id: str,
        session_id: str,
        text: str,
        history: list[str],
        recall: Recall,
        llm: TurnLLM,
        run: dict[str, Any],
        said: dict[str, Any],
        prefix: str,
        snap: asyncio.Task[Snapshot],
        train: asyncio.Task[tuple[Plan | None, list[WorkoutLog], date | None]],
        basics: asyncio.Task[Personal],
        files: Attachments,
    ) -> AsyncGenerator[dict[str, Any]]:
        """单 Agent 一轮（spec [2026-10-23] §67）：不路由、不整合；Skill 跨领域按需装、工具按需调；
        改计划、排新计划、记训练由它在回答里给出，系统执行。数据风险、拒答由规则判定，话由它说，
        代码查必须说到的几点，没说到才退回固定回答（§86）。"""
        t = await open_turn(self, user_id, session_id, text, history, recall, run, said, files, snap, train)
        if t.snapshot.failed:
            yield notice("这次没读到你的健康数据，下面的回答没有用到它。")
        if t.unread:
            yield notice("这次没读到你以前说过的伤病、忌口，下面的回答没有用到它。")
        loaded = situational(await brief(self, t, prefix, snap, train))
        run["skills"] = {Role.GENERAL.value: [x.id for x in loaded]}  # 作答中自己装的也记进来（toolbox.loaded）
        await equip(self, t, basics)
        using = "、".join(x.name for x in loaded)
        yield started(
            "agent",
            COACH_NAME,
            "理解问题、查资料和数据、作答" + (f"（规程：{using}）" if using else ""),
        )
        desk = seat(self, t, loaded)
        steps: asyncio.Queue[tuple[str, str, str, bool | None]] = asyncio.Queue()
        t.toolbox.progress = lambda *e: steps.put_nowait(e)  # 每开始、做完一步告诉页面（§165）
        answering = asyncio.create_task(respond(
            t.text, t.history, concerns_of(t.text), t.toolbox, llm, t.personal, t.recall, case=t.case, skills=loaded,
            note=t.note,
            has_plan=t.plan is not None, confirmed=t.confirmed, just_asked=t.confirmed_now,
            today=t.snapshot.today, training=t.on_training, record_after=self._record_after,
            images=[x.part() for x in t.files.images], known=t.known, memory_block=t.memory_block,
            conversation=await t.run["_conv"] if "_conv" in t.run else None,
        ))  # fmt: skip
        try:
            async for block in _steps_until(answering, steps):
                yield block
        finally:
            if not answering.done():  # 他断开了：这一轮不再往下答
                answering.cancel()
        c = answering.result()
        t.run["_offered"] = (c.opinion.options or (), c.opinion.follow_up)  # §259：回答后存成推荐、待跟进
        t.run["data_asked"] = bool(_ASKS_NUMBER.search(t.text))
        if c.opinion.check:  # §270：健康判断的核对只进轨迹（_ 开头不进日志），日志只记有没有
            t.run["_check"], t.run["checked"] = c.opinion.check, True
        yield finished("agent", consultation_summary(c), ok=c.status != "failed")
        await self._note_answer(t, desk, c)
        if c.evidence.health_failed:
            yield notice("这次没读到你的健康数据，下面的回答没有用到它。")
        if c.opinion.speak:
            await desk.finish()  # 检查没过、它没再交的计划照出预览
        t.run["actions"] = desk.trace  # 只有工具名和结果类别（§120）
        await self._drop_drafts(t.user_id, desk.stale, "replaced")  # 同一轮被后一张换掉的计划预览
        reply = await self._reply(t, desk, c, llm)
        for block in reply.blocks:
            yield block
        if reply.cards:
            run.pop("_desk", None)  # 卡片发出去了：后面再出什么事也不作废它们
        if reply.newest:
            await self._drop_drafts(user_id, desk.replaced, "replaced")  # 新的那张给他看了：上一轮那张作废
            await self._drop_older(user_id, desk)

    async def _note_answer(self, t: OneTurn, desk: Desk, c: Consultation) -> None:
        """模型答完：记下它做了什么；这一轮要记住的当场写入。"""
        t.run["_judged_state"] = c.status != "failed"  # 作答了：没调 record_state 就是没说（§122）
        t.run["_said_state"] = dict(desk.said)
        if desk.memory and self._remember_on:  # 这一轮调 remember 交的：核对后当场写入（§68、§145）
            t.said["remembered"] = await _remember_now(
                self, t.user_id, t.text, c.opinion.answer, desk.memory, t.known, t.run, t.snapshot.today
            )
        loaded_more = [x.get("tool") for x in c.evidence.calls if x.get("tool") == "load_skill"]
        t.run["_experts"] = [{"role": Role.GENERAL.value, "status": c.status, **c.trace,
                            "calls": c.evidence.calls}]  # fmt: skip
        t.run["statuses"] = [c.status]
        t.run["queries"] = c.evidence.queries
        t.run["pro_tools"] = c.evidence.pro_queries
        t.run["tools"] = [str(x.get("tool")) for x in c.evidence.calls]
        if loaded_more:
            t.run["skills_loaded"] = len(loaded_more)

    async def _reply(self, t: OneTurn, desk: Desk, c: Consultation, llm: TurnLLM) -> Reply:
        """这一轮发什么：没答出来 → 要先确认条件 → 核对、检查过的回答。"""
        if not c.opinion.speak:
            return self._unanswered(t, desk, c)
        return await self._ask_first(t, desk, c) or await self._checked(t, desk, c, llm)

    async def _not_meant(self, llm: TurnLLM, session_id: str, text: str) -> bool:
        """说到不想活，但明确不是真的：只有模型明说不是才算，拿不准、没答、出错都不算（§515）。"""
        history: list[str] = []
        try:
            history = await (self._history or partial(recent, keep=KEEP_WHOLE))(session_id, text)
        except Exception as e:  # 读不到前几句，光看这句不够稳
            _log.warning("judge history failed: error_type=%s", type(e).__name__)
            return False
        return (await judge(llm, text, history)).urgent == "否"

    def _instead(self, t: OneTurn, fixed: Fixed) -> Reply:
        """整条换成固定的话：不拿去整理记忆；cards=False，这一轮的预览由 generate_response 收尾时作废。"""
        t.run["path"] = fixed.path
        t.said["answer"] = ""
        return Reply([text_block(fixed.text)])

    def _unanswered(self, t: OneTurn, desk: Desk, c: Consultation) -> Reply:
        """模型没答出来。"""
        if (red := t.run.get("_red")) is not None:  # 红旗交给了模型、模型没答出来：照旧给固定的安全回答
            t.run["safety_by"] = "fixed"
            return self._instead(t, Fixed("safety", sections_text(four_section(_replies(), red))))
        if not t.must_block and desk.kinds and c.trace.get("timeout"):
            # 预览卡片已经出了、回答没在时限里写完：卡片照发，不作废（§371，12-09 P03 卡片出了却只看到"没答上来"）
            t.run["path"], t.run["cards_kept"] = "no_answer", len(desk.kinds)
            t.said["answer"] = ""
            note = "\n\n".join(x for x in (t.refusal_fixed, CARD_ONLY, desk.done_note(), *(CONFIRM_NOTE[k] for k in desk.kinds)) if x)
            return Reply([text_block(note), *desk.cards], cards=True, newest=True)
        if t.must_block:
            t.run["risk_by"] = "fixed"
            return self._instead(t, Fixed("risk", _risk_text(t, desk)))
        return self._instead(t, Fixed(
            "no_answer", "\n\n".join(x for x in (t.refusal_fixed, NO_ANSWER, desk.done_note()) if x)))  # fmt: skip

    async def _ask_first(self, t: OneTurn, desk: Desk, c: Consultation) -> Reply | None:
        """不直接发它的回答的两种：数据风险拦下训练安排、排新计划要先确认条件；都不是返回 None。"""
        own = plain(c.opinion.answer).strip()
        asks_terms = HEAD in own.split("\n\n")[0]  # 它决定先列条件请他确认（§55、§86）
        action = ("edit" if desk.plan is not None and t.plan is not None else "plan" if desk.plan is not None
                  else "log" if desk.logs else "new_plan" if desk.ask_new_plan or asks_terms else "none")  # fmt: skip
        lacking = missing_intake(t.recall, plan_line=schedule_line(t.plan) if t.plan is not None else "")  # 建档缺的（§353）
        if action == "plan" and "screening" in lacking:
            # 安全问题没答不出新计划（§353 需求 3）：它交了也作废，改成再列一次清单、给补全档案的按钮
            action, own = "new_plan", "排之前先把安全问题答了：点下面「补全档案」，两屏点选就行，答完马上排。"
            t.run["intake_guard"] = True
        t.run["action"] = action
        if t.must_block and (action == "new_plan" or desk.tried_plan):
            # 数据风险拦下训练安排（§5）：改计划、新计划这一轮本来就不给；它想改、要列条件排新计划，
            # 都不用它的原文（原文可能说"已经改好了"）
            t.run.update(action_dropped="risk", risk_by="fixed")
            return self._instead(t, Fixed("risk", _risk_text(t, desk)))
        if t.unread and (action == "new_plan" or desk.tried_plan):  # 不知道他有没有伤：不排、不改（§512）
            t.run["action_dropped"] = "memory"
            return self._instead(t, Fixed("memory", _unread_text(t, desk)))
        if action == "new_plan":
            # 要新计划、本会话还没确认条件：条件清单一律由系统列，接在它那一两句后面（§297：它抄清单会漏项）；
            # 清单以"排新计划前先确认一下"开头，下一轮靠它认出问过了。不出预览。
            # 改目标的卡片照出（§151：他说了新目标，同一轮又要先确认排计划的条件，两件事都要给他）
            keep = [x for x in (desk.goal, desk.diet) if x is not None]  # 换饮食方案的卡片同样照出（§190）
            await self._drop_drafts(t.user_id, [d for d in desk.drafts if d not in {x.draft for x in keep}])
            ask = "\n\n".join(x for x in (own, confirm_ask(t.terms, lacking)) if x)
            t.run.update(path="clarify", missing=["confirm"], clarify_by="system", intake=lacking)
            t.said["answer"] = ask
            notes = [CONFIRM_NOTE[x.kind] for x in keep]
            blocks = [text_block("\n\n".join(x for x in (t.refusal_fixed, ask, *notes) if x))]
            if lacking:  # 补全档案的按钮（§353）：网页打开建档里缺的那几屏，不调模型
                blocks.append({"type": "tool_call", "id": "intake", "name": "", "args": {"missing": lacking}})
            else:  # 条件都齐：两个现成的答案给按钮（§516）
                blocks.append(_event("choices", choices=["按这个排", "你定"]))
            return Reply([*blocks, *(b for x in keep for b in x.cards)], cards=True)
        return None

    async def _checked(self, t: OneTurn, desk: Desk, c: Consultation, llm: TurnLLM) -> Reply:
        """核对、改写、答后检查，拼上卡片（先后见 turn_checks.py 开头）。"""
        t.run["task"] = "plan" if desk.plan is not None else "log" if desk.logs else None
        t.run["_tail"] = ""  # 风险提醒、生病追问已经作为要求交给它（§86），不再拼在末尾

        def rules(answer: str) -> list[Violation]:
            return check_constraints(answer, t.ctx)

        def mark(answer: str) -> str:
            return annotate(answer, t.ctx)

        asked = (asyncio.create_task(ask_options(llm, c.opinion.answer))  # 选项没交也补问，和下面的判断一起问（§516）
                 if c.opinion.options is None and c.opinion.answer and not c.trace.get("record_only") else None)
        lack = [k for k in ("urgent_kind", "health") if getattr(c.opinion, k) is None]
        if lack and not c.trace.get("record_only"):
            v = await judge(llm, t.text, t.history)  # 没交判断的补问一次（§515）
            t.run["judge_asked"], t.run["_unsure"] = lack, (v.unsure or v.urgent == "轻生") and c.opinion.urgent_kind is None
            c = replace(c, opinion=c.opinion.model_copy(update={
                "urgent_kind": c.opinion.urgent_kind or v.urgent,
                "health": v.health if c.opinion.health is None else c.opinion.health}))
            if c.opinion.urgent_kind is None and t.run.get("_red") is not None:  # 有急症的说法、还是没人判断：按最稳妥的
                return self._unanswered(t, desk, c)
        # 只是记一下（§284）：回答就是系统写的那几句，没有模型写的正文要核对
        record_only = bool(c.trace.get("record_only"))
        composed = solo(c) if record_only else await revise(c, t.text, llm, constraints=rules, memory=t.recall, annotate=mark,
                                                               said=(await t.run["_conv"]).said if "_conv" in t.run else "")
        t.run.update(constraints=list(composed.violations), constraint_fixed=composed.fixed)
        t.run["_compose"] = {"checks": list(composed.checks)}
        composed, fixed = must_say(t.text, t.run, c, composed, must_block=t.must_block, risk_text=_risk_text(t, desk))
        if fixed is None and t.unread and not t.must_block and not desk.logs and unread_plan(t.text, composed.text):
            fixed = Fixed("memory", _unread_text(t, desk))
        if fixed is not None:
            return self._instead(t, fixed)
        composed = blocked_plan(t.run, c, composed, desk)
        composed = await add_help(self, t.user_id, t.text, t.run, c, composed, t.snapshot.today)
        composed = drop_doses(t.run, composed, t.kinds)
        prefix = opening(t.run, composed, t.kinds, t.files, None if t.alarm_said else t.alarm)
        danger = c.opinion.urgent_kind in ("身体", "轻生")
        cards = [] if danger else desk.cards  # 动作工具出的预览（§120）：计划在前，训练记录在后；急症时一张也不给（§516）
        if danger and desk.cards:
            t.run["cards_held"] = len(desk.kinds)
        composed, prefix = closing(t.run, composed, prefix, desk, t.files, t.case.readiness.facts, show=not danger)
        blocks = self._answer(composed, prefix, t.run, t.said)
        calm, card = not danger and not t.must_block, {"plan", "temp"} & set(desk.kinds)
        raw, follow = t.run.get("_offered") or ((), ())
        if asked is not None:
            raw = await asked
            t.run["options_asked"] = len(raw)
        named = composed.text + "".join(str(x.get("exercise") or "") for x in raw)  # 今天的动作有时只写进了 options
        planned = {x.exercise for s in t.plan.sessions for x in s.items} if t.plan is not None else set()
        # 急症不给；已经出了预览的在预览里改；计划里本来就有、又不是换掉别的，不是推荐（§516）
        raw = tuple(x for x in raw if calm and not (x.get("exercise") and (card or (x["exercise"] in planned and not x.get("instead_of"))))
                    and not (x.get("foods") and "diet" in desk.kinds))
        t.run["_offered"] = (raw, follow)
        offered = await _offer(self, t.user_id, t.session_id, t.run, t.text, composed.text)
        said, here = choices(raw), says_today(named, t.run.get("_today") or {}) if calm else []
        here = [k for k in here if not (card if k == "train" else "diet" in desk.kinds)]
        if calm and t.run.get("today_edits") and "train" not in here:  # 这一轮改了今天的训练：列出改完的今天
            here = ["train", *here]
        t.run.update({k: len(v) for k, v in (("choices", said), ("today_shown", here)) if v})
        # 推荐下面的"记这顿""换这个"（§261）、现成答案、今天的动作和四顿（§516）：跟在回答后面发给页面
        blocks[1:1] = [_event(k, **{k: v}) for k, v in (("options", offered), ("choices", said), ("today", here)) if v]
        tail = 2 if blocks[-1].get("tool_call_id") == SOURCES_ID else 0
        return Reply([*blocks[: len(blocks) - tail], *cards, *blocks[len(blocks) - tail :]], cards=not danger, newest=not danger)

    async def _drop_older(self, user_id: str, desk: Desk) -> None:
        """同一类只留最新一张待确认（§333 需求 5）：这一轮出了计划、改目标、换饮食、调热量的卡片，
        同一类以前还没确认的作废（以前隔了 30 分钟、或排新计划时旧卡不作废，两张都能点）。
        训练记录、临时调整可以同时有几张（不同的日子），不动。"""
        mine = set(desk.drafts)
        for kind in ("plan", "goal", "diet", "kcal", "gear"):
            if kind not in desk.kinds:
                continue
            try:
                olds = await self._training_store().pending(user_id, kind)
            except Exception as e:
                _log.warning("older drafts lookup failed: error_type=%s", type(e).__name__)
                continue
            # 只作废比这一轮的卡更早出的（另一个对话里后出的不动）；过期的不算"被换掉"（审查 12-02）
            cut = min((d.created for d in olds if d.id in mine), default=None)
            await self._drop_drafts(user_id, [d.id for d in olds if d.id not in mine and not d.expired()
                                              and cut is not None and d.created < cut], "replaced")  # fmt: skip

    async def _drop_drafts(self, user_id: str, ids: Sequence[str], reason: str = "unsent") -> None:
        """这一轮没给他看到的预览作废（unsent）；被新卡换掉的（replaced）。原因记下来算确认率（§333 需求 1）。"""
        for x in ids:
            try:
                await self._training_store().cancel(user_id, x, reason=reason)
            except Exception as e:
                _log.warning("draft cancel failed: error_type=%s", type(e).__name__)

    def _answer(
        self, composed: Composed, prefix: str, run: dict[str, Any], said: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """回答正文与可展开的“依据与来源”。"""
        run.update(path="answer", rewrites=composed.rewrites, kb=[e.id for e in composed.entries])
        blocks = []
        # 研究里的百分比挪进依据与来源（§417）；他问的就是数字时不挪（§495）
        kept, moved = (composed.text, ()) if run.get("data_asked") else split_research(composed.text, composed.entries)
        if moved:
            from dataclasses import replace as _replace

            composed = _replace(composed, text=kept)
            run["research_moved"] = len(moved)
        said["answer"] = answer_text(composed)
        blocks.append(
            text_block(answer_text(composed, prefix=prefix, suffix=run.get("_tail") or ""))
        )
        sources = sources_text(composed, moved)
        if sources:  # 出处不写进正文，放进可展开的“依据与来源”
            head = started(SOURCES_ID, SOURCES_NAME, "这条回答用到的资料、计算和你的数据")
            head["args"][SOURCES_FULL] = sources  # 完整的存着，追问时用；给他看的只有几条（§504）
            blocks += [head, finished(SOURCES_ID, sources_brief(composed, moved))]
        return blocks
