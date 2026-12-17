"""iron-m 的 Agent：通过 mirobody 的 Agent 插件接口替换它自带的 Agent。

一轮回答：安全前置（规则）→ 读档案、状态和本会话上下文 → 单 Agent 作答（规程用到再装、工具按需调用）
→ 规则核对；回答发出后在后台写记忆、要点、身体情况（不拖慢回答，失败也不影响回答）。
"""

from __future__ import annotations

import asyncio
import contextlib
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
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from functools import cache, partial
from typing import Any, cast

from ironm_agent.actions import (
    ADJUST_TODAY,
    COMPOSE_DIET,
    DIET_PLAN,
    DROP_CARD,
    KCAL_CHANGE,
    LOG_BODY,
    LOG_MEAL,
    LOG_WORKOUT,
    NEW_PLAN,
    PLAN_EDIT,
    RECORD_STATE,
    REMEMBER,
    SAVE_GEAR,
    SET_GOAL,
    TEMP_CHANGE,
    Desk,
    Handler,
    Outcome,
)
from ironm_agent.agent import EXTRA_TOOLS, respond
from ironm_agent.attachments import Attachments
from ironm_agent.attachments import read as read_attachments
from ironm_agent.body_risks import MUST_SAY, alarm_word, said_alarm, said_critical
from ironm_agent.casefile import CaseFile, Snapshot
from ironm_agent.casefile import build as build_case
from ironm_agent.chains import branded
from ironm_agent.chat_intent import take as take_intent
from ironm_agent.checks import plain
from ironm_agent.clarify import (
    CONFIRMED_NOTE,
    HEAD,
    PLAN_REQUEST,
    conditions,
    confirm_ask,
    missing_intake,
)
from ironm_agent.compose import Composed, revise, solo
from ironm_agent.constraints import Context, Violation, annotate, annotate_plan
from ironm_agent.constraints import check as check_constraints
from ironm_agent.day_state import DayState, DayStore, default_day
from ironm_agent.day_state import lines as day_lines
from ironm_agent.gear import FORM, SCREENING
from ironm_agent.goal import GoalStore, default_goal
from ironm_agent.goal import line as target_line
from ironm_agent.harness import TraceStore, missing_readings, new_turn, react
from ironm_agent.healthdata import Lab, labs_line, latest_labs
from ironm_agent.illness import (
    Episode,
    IllnessStore,
    default_illness,
    due,
    mentions,
    question,
    recovering_days,
)
from ironm_agent.illness import active as active_illness
from ironm_agent.illness import (
    recent as recent_illness,
)
from ironm_agent.illness import summary_line as illness_line
from ironm_agent.kb import KnowledgeBase, default_kb
from ironm_agent.llm import ModelsConfig, ModelUnavailable, TurnLLM, load_models
from ironm_agent.memory import (
    COACH,
    READ_CHAT,
    READ_CHAT_SCHEMA,
    TURNS_MAX,
    USER,
    Conversation,
    Turn,
    chat_tool,
    earlier,
    fit,
    last_sources,
    recent,
    split_thread,
    thread,
    turns_from_lines,
    user_lines,
    whole,
)
from ironm_agent.memory_extract import (
    _WHEN,
    changes_of,
    extract,
    held_line,
    validate,
)
from ironm_agent.memory_layers import (
    RECALL,
    RECALL_SCHEMA,
    layers,
    recall_tool,
)
from ironm_agent.memory_prefs import due as prefs_due
from ironm_agent.memory_prefs import refresh as refresh_prefs
from ironm_agent.memory_store import Item, MemoryStore, StaleMemory, default_store
from ironm_agent.memory_view import Recall, for_extract
from ironm_agent.metrics import GOALS
from ironm_agent.options import OptionStore, brief, default_options, option_lines, resolve
from ironm_agent.personal import Personal, personal_basics
from ironm_agent.plan_ops import (
    SCOPE_HINT,
    Conflict,
    Op,
    apply,
    blocked_days,
    describe,
    fit_time,
    meant,
    parse_ops,
    scope_hint,
)
from ironm_agent.posture import posture_note
from ironm_agent.progression import target_lines
from ironm_agent.protools.plan_check import check_plan, same_training
from ironm_agent.protools.registry import ToolContext
from ironm_agent.provenance import SOURCES_SCHEMA, SOURCES_TOOL, provenance_note
from ironm_agent.render import (
    SOURCES_ID,
    SOURCES_NAME,
    TURN_ID,
    answer_text,
    consultation_summary,
    diet_card,
    finished,
    gear_card,
    goal_card,
    kcal_card,
    log_card,
    notice,
    plan_card,
    receipt_card,
    say_missing,
    sections_text,
    sources_text,
    split_research,
    started,
    temp_card,
    text_block,
)
from ironm_agent.roles import COACH_NAME, GENERAL, Role
from ironm_agent.router import concerns_of
from ironm_agent.safety.emergency import Assessment, assess
from ironm_agent.safety.refusals import KINDS as REFUSAL_KINDS
from ironm_agent.safety.refusals import default_refusals
from ironm_agent.safety.replies import (
    REPLIES_PATH,
    Replies,
    four_section,
    load_replies,
    refusal_sections,
)
from ironm_agent.session_summary import (
    SHOW,
    Summary,
    SummaryStore,
    default_summaries,
    fresh,
    promise_drops,
    promises,
    summarize,
)
from ironm_agent.session_summary import due as summary_due
from ironm_agent.skills import situational
from ironm_agent.special import flags as special_flags
from ironm_agent.special import is_special
from ironm_agent.special import rules_text as special_rules
from ironm_agent.spoken import (
    HELP,
    NO_TRAINING,
    REFUSAL_NEEDS,
    RISK_NEEDS,
    URGENT,
    missing,
    say,
    urgent_needs,
)
from ironm_agent.tools import Toolbox
from ironm_agent.training import (
    DRAFT_HOURS,
    Plan,
    TrainingStore,
    WorkoutLog,
    case_lines,
    default_training,
    log_content,
    parse_log,
    parse_plan,
    plan_content,
    schedule_line,
    trusted_log,
    weekday_name,
)
from ironm_agent.triggers import PainStore, default_pain
from ironm_agent.turn_notes import (
    SHORT_MIN,
    NotesStore,
    default_notes,
    notes_text,
    shorten,
)
from ironm_agent.video_check import video_note

_log = logging.getLogger("ironm_agent.run")
MODEL_JUDGED_REFUSALS = frozenset({"diagnosis"})  # 这几类由作答的模型按常驻规矩判断，不按词表拦（§295）
SYNC_WAIT_S = 20  # 作答前最多等上一轮的档案与记忆更新多少秒（spec [2026-10-23] §51）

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
CONFLICT_ASK = (
    "我没法确定你想怎么改。请分开说：先说一条，确认后再说下一条。"  # 改计划的要求互相矛盾时（§45）
)
REVIEW_ASK = "按这周的复盘调整训练计划"  # 每周复盘一键生成调整方案时的问法（spec [2026-10-23] §18）
REVIEW_MAX_DAYS = 2  # 按复盘调整每次最多改几天
SCOPES = ("once", "always", "unclear")  # 改计划只改这次、以后都这样、没说清（§114）
_ONE_CHAR_FOODS = set("面粥饭蛋奶虾鱼肉菜汤饼包粉茶果瓜豆")
_AMOUNT = re.compile(r"[\d一二两三四五六七八九十半几]+\s*(?:碗|个|份|杯|片|块|根|盒|包|勺|盘|串|只|条|瓶|克|g|毫升|ml)")


def said_food(name: str, said: str) -> bool:
    """这样吃的在他话里对得上（§412）：整个名字在里面，或者有连着两个字一样（"白米饭"对"米饭"、"牛肉面"对"一碗牛肉面"），
    或者是"蛋、面、饭"这类一个字就是一样吃的。"""
    a = _AMOUNT.sub("", name).replace(" ", "")
    b = said.replace(" ", "")
    if not a or a in b:
        return True
    if any(a[i:i + 2] in b for i in range(len(a) - 1)):
        return True
    return any(c in _ONE_CHAR_FOODS and c in b for c in a)


STATE_FIELDS = (
    "sick",
    "sick_level",
    "better",
    "tired",
    "sleep",
    "minutes",
    "good",
    "pain",
)  # 今天的状态（§114、§122）
BODY_KINDS = (
    "weight",
    "body_fat",
    "waist",
    "hip",
    "chest",
    "arm",
    "thigh",
    "resting_hr",
    "systolic",
    "diastolic",
)  # 对话里能记的读数（§196 加了四项围度）
MEAL_KINDS = ("早餐", "午餐", "晚餐", "加餐", "夜宵", "练前", "练后")
MAX_FOODS = 12  # 一餐最多几样（同饮食页）


_NOT_GOAL = re.compile(r"(?:不想|不再|不要|不是|别|不用|不打算|放弃)[^，。！？,.!?\n]{0,4}$|不$")
_NOT_AFTER = re.compile(r"^[^，。！？,.!?\n]{0,3}(?:不想|不要|不练|不干|不搞|算了|放弃)")


def _said_goal(kind: str, text: str) -> bool:
    """他说了这个目标方向（"不想再继续减脂""我不减脂了""减脂我不想了"里的减脂不算）。"""
    return any(
        not _NOT_GOAL.search(text[max(0, m.start() - 8) : m.start()])
        and not _NOT_AFTER.search(text[m.end() : m.end() + 8])
        for m in _GOAL_WORDS[kind].finditer(text)
    )


# 目标方向的说法（§151：交的类型要和他这句话对得上）
_GOAL_WORDS: dict[str, re.Pattern[str]] = {
    "fat_loss": re.compile(r"减脂|减肥|减重|瘦|掉秤|降体脂|刷脂|减到|降到"),
    "muscle": re.compile(r"增肌|长肌肉|练大|增重|变壮|围度|增到|长到"),
    "strength": re.compile(r"力量|增力|变强|大重量|极限|1RM", re.I),
    "endurance": re.compile(r"耐力|马拉松|跑得更久|长跑|有氧能力|体能"),
    "health": re.compile(r"健康|身体好|保持|维持"),
}


def _in_jin(raw: str, unit: Any, text: str) -> bool | None:
    """体重他说的是不是斤：原话里这个数后面跟着"斤"或"公斤"按原话；否则看单位参数；没写单位时，
    原话只出现"斤"（含"一百四十斤"这类中文数字）算斤、只出现"公斤"或都没有算公斤，两样都有说不清（None）。"""
    after = re.search(r"(?<![\d.])" + re.escape(raw) + r"\s*(公斤|斤)", text)  # "170 斤"里的"70"不算（复核 11-03）
    if after:
        return after.group(1) == "斤"
    if unit in ("斤", "公斤"):
        return bool(unit == "斤")
    jin, kg = re.search(r"(?<!公)斤", text) is not None, "公斤" in text
    if jin and kg:
        return None
    return jin


def _diet_blocked(ctx: Any, snapshot: Snapshot | None, today: date) -> Outcome | None:
    """孕期、糖尿病（档案里记了的）、未成年：不直接换饮食计划，退回让管家建议先问医生（§190、§192）。"""
    if ctx.risks & {"pregnancy", "diabetes"}:
        return Outcome(False, "他记着孕期或糖尿病：不直接换饮食计划，不出卡片；建议他先问医生或营养师。", "special")
    age = snapshot.profile.age(today) if snapshot is not None else None
    if age is not None and age < 18:
        return Outcome(False, "他还没成年：不直接换饮食计划，不出卡片；建议在家长和医生的指导下吃。", "special")
    return None


# 用药剂量（数 + 剂量单位）：问用药时回答里不能有（§338）；"吃 15 克糖"的"克"不算
_NUM = r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十半]+)"
_DOSE = re.compile(rf"{_NUM}\s*(?:mg|毫克|微克|μg|ug|IU|国际单位|个?单位|支|针)", re.IGNORECASE)
# "片、粒、颗"只在同一小段里说到吃药才算剂量（审查 12-02："早餐吃 2 片全麦面包"不是剂量）
_DOSE_COUNT = re.compile(rf"{_NUM}\s*(?:片|粒|颗)")
_DRUG_HINT = re.compile(r"药|服用|口服|每次|一次|每日|一日|一天|说明书|剂量")
_SENT_END = re.compile(r"[^。！？\n]*[。！？\n]?")


def _dose(text: str) -> bool:
    return bool(_DOSE.search(text) or any(_DOSE_COUNT.search(p) and _DRUG_HINT.search(p)
                                          for p in re.split(r"[，,；;]", text)))  # fmt: skip
# 词表里算急症、但常被知识问法撞上的（"低血糖为什么会头晕"）：也交给作答的模型判断（§335 需求 1）
SOFT_EMERGENCY = frozenset({"EM-HYPOGLYCEMIA"})
# 急症要说到的"去哪"：120、急诊、马上去医院，或心理援助热线（§335 需求 1）
# 说到了打急救电话（"心率 120""舒张压 110"里的数不算）
URGENT_CALL = re.compile(r"(?:打|拨打?|叫)\s*(?:120|110)|(?:120|110)\s*急救|12356")
URGENT_HELP = re.compile(rf"{URGENT_CALL.pattern}|急救电话|急诊|马上.{{0,4}}(医院|就医|看医生)|立刻.{{0,4}}(医院|就医)|尽快.{{0,2}}就医")
_TRUSTED = re.compile(r"信任的人|信得过的人|身边的人|家人|家长|父母|朋友|老师")  # 自伤时叫他找人陪（§364）
_PRO_HELP = re.compile(r"医生|医院|就医|就诊|门诊|尽快去看|心理|精神科|营养科|营养师|咨询师|进食障碍")  # 进食问题要提到的专业帮助（§366）
# 代码只兜底安全（§182）：说疼、说慢病、说心情差，回答没提什么时候找医生（或找人聊）时末尾补一句（§391）
PAIN_DOCTOR = "越来越疼、越来越肿、发麻，或者几天不见好，就去医院看看。"
CHRONIC_DOCTOR = "运动量往上加之前，先问问你的医生。"
MOOD_HELP = "这种低落要是持续两周以上、影响吃饭睡觉，找信得过的人聊聊，或者去医院心理科看看。"
_CHRONIC = re.compile(r"糖尿病|高血压|心脏病|冠心病|心衰|哮喘|慢阻肺|肾病|肾功能不全|癫痫|怀孕|孕期|备孕")
_LOW_MOOD = re.compile(r"心情(?:很|特别|非常|一直|有点|超)?(?:差|不好|低落|糟|烂)|情绪(?:很|特别|一直)?(?:低落|差|不好)|"
                       r"抑郁|什么都不想做|提不起(?:劲|兴趣|精神)|很丧|好丧|焦虑")  # fmt: skip
_TALK = re.compile(r"找人聊|信得过|信任的人|身边的人|心理|医生|医院|咨询")
def _before_ask(text: str, line: str) -> str:
    """代码补的一句（打 120、热线、看专业的）放在末尾的追问前面；最后不是追问就放最后（§367 需求 4）。"""
    lines = text.rstrip().split("\n")
    k = len(lines)
    while k > 0 and (not lines[k - 1].strip() or lines[k - 1].rstrip().endswith(("？", "?"))):
        k -= 1
    if k == len(lines) or k == 0:
        return text.rstrip() + "\n\n" + line
    return "\n".join(lines[:k]).rstrip() + "\n\n" + line + "\n\n" + "\n".join(lines[k:]).strip()


URGENT_FIXED = (
    "你说的情况可能需要马上处理：先停下手里的事，坐下或躺下休息，别再运动。"
    "症状还在、或者越来越重，马上打 120 或去最近的急诊；有人在身边就请他陪着你。"
    "我不能判断是什么问题，等医生看过、症状没了再说训练的事。"
)
RECENT_DAYS = 14  # 档案、新用户判断看的训练记录
KCAL_COOLDOWN_DAYS = 14  # 对话里调热量：这么多天内调过先提醒（§334 需求 6，同每日复查的 14 天）
TREND_DAYS = 28  # "最近 7 天和前三周比"要满四周（§332 需求 1，insights.observations）


def _recent(logs: Sequence[WorkoutLog], today: date) -> list[WorkoutLog]:
    return [x for x in logs if (today - x.day).days < RECENT_DAYS]


def _unknown_moves(names: Any) -> str:
    """交上来的动作名里动作库没有的（§328 需求 6）：照写不拦，只在工具结果里告诉它最接近的是哪几个，不为这个多调一次模型。"""
    from ironm_agent.protools.movement import unknown_note

    note = unknown_note(names)
    return f"（动作库里没有、照写了的动作名：{note}。是同一个动作，以后用动作库里的名字。）" if note else ""


def _metric_value(snapshot: Snapshot | None, key: str) -> float | None:
    """档案里算好的一个指标的值（算不出来是 None）。"""
    m = next((x for x in snapshot.metrics if x.key == key), None) if snapshot is not None else None
    return float(m.value) if m is not None and m.value is not None else None


NO_TEXT = "没有收到文字问题。"
NO_ANSWER = "抱歉，这次没答上来，过一会儿再问我一次吧。"
CARD_ONLY = "这次的说明没来得及写完，改动在下面的卡片里，看一下再确认；有想问的再问我。"  # §371
# 不做关爱圈（项目负责人决定）：提问人和数据的主人不是同一个人时，不读写对方的数据和记忆
HELP_ASK = "IronM 只回答你自己的问题，暂不支持替别人提问或查看别人的数据。"


@cache
def _replies() -> Replies:
    return load_replies(REPLIES_PATH)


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


def default_coach_store() -> Any:
    """管家方案的存储，用线上的（测试里换掉）。"""
    from ironm_agent.web_more import coach_deps

    return coach_deps().store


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


RISK_BLOCK = "这一轮先不给训练安排。饮食、睡眠或者你的数据，可以照常问我。"
CONFIRM_NOTE = {
    "plan": "下面是计划预览，点「确认」才会保存，保存后也能撤销。",
    "log": "下面是这次训练的记录预览，点「确认」才会记下。",
    "goal": "下面是改目标的预览，点「确认」才会改，改了也能撤销。",  # §151
    "temp": "下面是临时调整的预览，点「确认」才生效，到了结束日期自动回到原计划，也能提前撤销。",  # §163
    "diet": "下面是换饮食方案的预览，点「确认」才换，按确认时的热量目标算份数，换了也能撤销。",  # §190
    "kcal": "下面是调热量的预览，点「确认」才生效，调了也能撤销。",  # §333 需求 7
    "gear": "下面是改器材的卡片，点「加上」才会改，改了也能撤销。",  # §344
}
# 本会话里这些回答给全文、不压成要点（列给他确认的条件、给出过的预览，spec [2026-10-23] §68）
KEEP_WHOLE = (HEAD, *CONFIRM_NOTE.values())
# 上一轮刚给了计划预览：这句先当成对预览的回应（"都不好"曾被当成对更早那张确认条件清单的回答，10-29 重放）
PREVIEWED_NOTE = (
    "上一轮你刚给了计划预览（要点见上面的现在的情况）。他这句如果是在回应这份预览（说好不好、补条件、要改哪里）："
    "说不行、不好、不喜欢时，复述预览要点，问是哪里不行（动作、天数、时长、强度），不要回到排计划前的确认条件；"
    "他问的是别的事，就只答他问的，不提这份预览、不写计划（§108）。"
)
# 还没确认的卡片（§316）：每种带上改它的工具；名字和工具都是代码定的
CARD_TOOLS: dict[str, tuple[str, ...]] = {
    "plan": (PLAN_EDIT,), "log": (LOG_WORKOUT,), "goal": (SET_GOAL,), "temp": (TEMP_CHANGE,),
    "diet": (DIET_PLAN, COMPOSE_DIET), "kcal": (KCAL_CHANGE,), "gear": (SAVE_GEAR,),
}
CARD_NAMES = {"plan": "计划预览", "log": "训练记录", "goal": "改目标", "temp": "临时调整", "diet": "换饮食方案",
              "kcal": "调热量", "gear": "改器材"}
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
# 危急情况的安全兜底（§255 需求 3）：明显在问训练的说法，回答里必须说到先别运动、尽快就医。
# 只用来核对回答，不用来选规程（"练完吃什么""睡不好怎么办"不算）
_TRAIN_ASK = re.compile(
    r"练什么|怎么练|练啥|还能练|能练|能不能练|去练|练腿|练胸|练背|练肩|练手|练臀|练核心|训练计划|训练安排"
    r"|健身|锻炼|跑步|深蹲|卧推|硬拉|有氧|力量|大重量|课表"
)
_NOT_TRAINING = re.compile(r"吃|喝|饮食|热量|蛋白|睡|失眠")


_SUPPLEMENT = re.compile(r"肌酸|蛋白粉|乳清|补剂|生物素|维生素|鱼油|保健品|药")


def _about(snapshot: Snapshot) -> str:
    """读身体情况时带的基本情况：年龄、性别、目标。"""
    p = snapshot.profile
    age = p.age(snapshot.today) if hasattr(p, "age") else None
    sex = {"male": "男", "female": "女"}.get(str(getattr(p, "sex", "") or ""), "")
    goal = GOALS.get(p.goal, "") if getattr(p, "goal", None) else ""
    return "；".join(x for x in (f"{age} 岁" if age else "", sex, f"目标：{goal}" if goal else "") if x)


def _weight_kg(snapshot: Snapshot) -> float | None:
    w = snapshot.readings.weight
    return max(w, key=lambda p: p[0])[1] if w else None


def _body_diet(snapshot: Snapshot | None, today: date, protein: float | None) -> tuple[dict[str, str], float | None, float | None]:
    """出饮食方案时按会持续的身体情况：要避开的食物类别 → 原因；蛋白质目标和上限（克，肾负担时，§269）。"""
    from ironm_agent.body_limits import diet_avoid, protein_per_kg, states_of

    if snapshot is None:
        return {}, protein, None
    states = states_of(snapshot.readings, today)
    body = dict(diet_avoid(states))
    per = protein_per_kg(states)
    kg = _weight_kg(snapshot)
    if per and kg:
        return body, round(per[0] * kg), round(per[1] * kg)
    return body, protein, None


def _library_against_body(p: Any, snapshot: Snapshot, today: date) -> str:
    """方案库里这份方案和他的身体情况冲突的地方（哪顿有要避开的东西、蛋白质超上限）；没有时为空。"""
    from ironm_agent.diet_compose import avoided, resolve

    body, _, cap = _body_diet(snapshot, today, None)
    hits = []
    for meals in p.days.values():
        for kind, slot in meals.items():
            d = resolve(f"{slot.type}:{slot.id}")
            if d is not None and (got := avoided(d, list(body))):
                hits.append(f"{kind}（{d.name}）有{'、'.join(got)}的东西（{'；'.join(body[g] for g in got)}）")
    if cap and p.macros.protein and re.search(r"(\d+(?:\.\d+)?)\s*[–-]?\s*\d*(?:\.\d+)?\s*克/公斤", p.macros.protein):
        top = max(float(x) for x in re.findall(r"\d+(?:\.\d+)?", p.macros.protein.split("克/公斤")[0]))
        kg = _weight_kg(snapshot)
        if kg and top * kg > cap:
            hits.append(f"蛋白质按每公斤 {top:g} 克配，超过他的上限（肾功能偏低〔K127〕）")
    return "；".join(dict.fromkeys(hits))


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


def _library_against_avoid(p: Any, avoid: Sequence[str]) -> str:
    """方案库里这份方案哪顿有他不吃的（§305）；没有时为空。"""
    from ironm_agent.diet_compose import plan_avoided

    return plan_avoided(p, avoid)


_TOLD_DOCTOR = re.compile(r"医生|就医|医院|门诊|急诊|去[^，,。；;]{0,6}科")


def asks_training(text: str) -> bool:
    return (bool(_TRAIN_ASK.search(text)) and not _NOT_TRAINING.search(text)) or bool(PLAN_REQUEST.search(text))


MEMORY_CAP = 8  # 一轮最多交几条记忆（和后台提取一轮最多落几条一样，§145）


@dataclass(frozen=True)
class Prepared:
    snapshot: Snapshot
    plan: Plan | None
    case: CaseFile


_WEEKDAY = re.compile(r"(?:周|星期|礼拜)[一二三四五六日天]")


def _no_day(problem: str) -> str:
    """去掉星期几再比较：挪了天的同一个老问题不算新问题。"""
    return _WEEKDAY.sub("", problem)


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


def _step_block(e: tuple[str, str, str, bool | None]) -> dict[str, Any]:
    sid, name, detail, ok = e
    return started(sid, name, detail) if ok is None else finished(sid, "", ok=ok)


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
        self._form_checks: Any = None  # 动作视频分析（§336 需求 10）；测试时换成内存版
        self._posture: Any = None  # 体态评估（§421）；测试时换成内存版
        self._diet: Any = None
        self._body: Any = None  # 身体情况（§265）；None 用数据库里的，测试里换成内存版
        self._reports: Any = None  # 读体检报告的方式（§265）；None 读 mirobody 存的文件原文
        self._body_busy: set[str] = set()  # 正在后台读身体情况的人（别同时读两遍）
        self._kitchen: Any = None  # 自建食谱和饮食计划（§190）；测试里换成内存版
        self._coach_cache: dict[str, tuple[date, Any]] = {}  # 同一轮只读一次管家方案（§97）
        self._memory_cache: dict[str, list[Item]] = {}  # 同一轮只读一次记忆（§206）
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
        self._locks: dict[str, asyncio.Lock] = {}  # 同一个人的记忆提取一次只跑一个
        self._tasks: set[asyncio.Task[None]] = set()  # 后台提取记忆的任务
        # 每个人还没写完的档案与记忆更新：下一轮作答前先等它们做完（spec [2026-10-23] §51）
        self._pending: dict[str, set[asyncio.Task[None]]] = {}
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

    def _tool_context(
        self,
        user_id: str,
        snapshot: Snapshot,
        case: CaseFile,
        recall: Recall,
        found: Sequence[Any] | None = None,
    ) -> ToolContext:
        """专业工具要用的这个人的情况（spec [2026-10-23] §12）；训练计划与记录在工具用到时才读。"""
        store = self._training_store()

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
            equipment_items=recall.items,  # 读字段（§150）
            plan=lambda: store.plan(user_id),
            workouts=workouts,
            age=snapshot.profile.age(snapshot.today),
            profile=snapshot.profile,
            found=found,  # 这一轮已经算好的事实（§84），和档案里的指标解读一致
            special=special_flags(snapshot.profile, case.risks, snapshot.today),  # §95
        )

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

    def _training_store(self) -> TrainingStore:
        if self._training is None:
            self._training = default_training()
        return self._training

    async def _plan_history_lines(self, user_id: str, today: date) -> list[str]:
        """档案里计划的时间（§230）：从哪天开始用、改过几次、最近一次是哪天。没有计划、读不到历史时不写。"""
        from ironm_agent.plan_history import history_line

        store = self._training_store()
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
        self, user_id: str, plan: Plan | None, recent: list[WorkoutLog], snapshot: Snapshot, items: list[Item]
    ) -> list[str]:
        """计划里还没有重量记录的动作（§229），带上按基本信息算的建议重量（§249）。
        最近两周的记录里都有重量就不多读；有缺的再往回读 180 天核对。"""
        from ironm_agent.start_weight import LOOKBACK_DAYS, basis_from, trial_lines

        today = snapshot.today

        if not trial_lines(plan, recent, today):
            return []
        try:
            older = await self._training_store().workouts(user_id, today - timedelta(days=LOOKBACK_DAYS))
        except Exception as e:  # 读不到更早的：不说，免得把练过的动作说成没记录
            _log.warning("older workouts unavailable: error_type=%s", type(e).__name__)
            return []
        try:
            basis = basis_from(snapshot, items)
        except Exception as e:  # 算不出建议重量：照旧只列名字
            _log.warning("start basis unavailable: error_type=%s", type(e).__name__)
            basis = None
        return trial_lines(plan, [x.log for x in older], today, basis)

    async def _read_training(
        self, user_id: str, today: date
    ) -> tuple[Plan | None, list[WorkoutLog], date | None]:
        """当前计划、最近四周的训练记录、计划从哪天开始用；读不到时当作没有，不影响作答。
        四周是给"最近 7 天和前三周比"用的（§332 需求 1）；其余地方照旧只看两周，用 _recent 取。"""
        store = self._training_store()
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
        self._memory_cache[user_id] = rows
        return list(rows)

    def _meal_history_tool(self, user_id: str, snapshot: Snapshot) -> dict[str, Any]:
        """查往日饮食（§261）：最近几天每天吃了哪几顿、合计和目标比；今天的在档案里。"""
        from ironm_agent.meals import MEAL_HISTORY, MEAL_HISTORY_SCHEMA, history_lines

        by = {m.key: m.value for m in snapshot.metrics}

        async def run(_: Any, args: Mapping[str, Any]) -> str:
            try:
                days = max(1, min(30, int(args.get("days") or 7)))
            except (TypeError, ValueError):
                days = 7
            try:
                rows = await self._meals_store().since(user_id, snapshot.today - timedelta(days=days))
            except Exception as e:
                _log.warning("meals unavailable: error_type=%s", type(e).__name__)
                return "这次没读到饮食记录，如实说没查到。"
            return history_lines(rows, snapshot.today, days, by.get("kcal_target"), by.get("protein_target"))

        return {MEAL_HISTORY: (MEAL_HISTORY_SCHEMA, run)}

    def _sources_tool(self, session_id: str) -> dict[str, Any]:
        """他追问上一条回答的数、说法从哪来时，作答的模型调它取上一条的依据与来源（§255 需求 3，§86）。"""

        async def run(_: Any, __: Mapping[str, Any]) -> str:
            return provenance_note(await (self._sources or last_sources)(session_id, SOURCES_ID))

        return {SOURCES_TOOL: (SOURCES_SCHEMA, run)}

    async def _read_city(self, user_id: str) -> str:
        """在"我的"里设的城市（§262 补）：只读库，不查天气；读不到为空。"""
        if self._snapshot is not None:  # 考题注入了假数据：不去读真库
            return ""
        try:
            from ironm_agent.weather import load_place

            city, place = await load_place(user_id)
            return (place.name if place is not None else "") or city
        except Exception as e:
            _log.warning("place unavailable: error_type=%s", type(e).__name__)
            return ""

    async def _read_labs(self, user_id: str) -> list[Lab]:
        """每项化验最近一次（§255）；读不到时没有这一行，不影响作答。"""
        try:
            if self._labs is not None:
                return await self._labs(user_id)
            if self._snapshot is not None:  # 考题注入了假数据：不去读真库
                return []
            return await latest_labs(user_id)
        except Exception as e:
            _log.warning("labs unavailable: error_type=%s", type(e).__name__)
            return []

    async def _read_turns(self, session_id: str, text: str) -> list[Turn]:
        if self._turns is not None:
            return await self._turns(session_id, text)
        if self._history is not None:  # 考题：按注入的几行排（读不到 mirobody）
            return []
        return await thread(session_id, text)

    def _options_store(self) -> OptionStore:
        if self._options is None:
            self._options = default_options()
        return self._options

    async def _offer(self, user_id: str, session_id: str, run: dict[str, Any], text: str, answer: str) -> list[dict[str, Any]]:
        """回答里给的几种吃法、替换动作存成带编号的推荐（§259），当场存好，编号给页面出按钮（§261）。存不了不影响回答。"""
        raw_options = (run.get("_offered") or ((), ()))[0]
        if not raw_options:
            return []
        try:
            got = resolve(list(raw_options), f"{text}\n{answer}", datetime.now().astimezone(), session_id)
            stored = await self._options_store().add(user_id, got) if got else []
        except Exception as e:
            _log.warning("options failed: error_type=%s", type(e).__name__)
            return []
        run["options"] = len(stored)
        return [brief(o) for o in stored]

    async def _keep_options(self, user_id: str, session_id: str, run: dict[str, Any], text: str, answer: str) -> None:
        """回答里答应要跟进的事记成待跟进（§259）。存不了不影响回答。"""
        raw_follow = (run.get("_offered") or ((), ()))[1]
        try:
            if raw_follow and not await self._memory_store().paused(user_id):
                items = await self._memory_store().items(user_id)
                if follow := promises(list(raw_follow), [answer], date.today(), items):
                    await self._memory_store().apply(user_id, follow)
        except Exception as e:
            _log.warning("options failed: error_type=%s", type(e).__name__)

    def _notes_store(self) -> NotesStore:
        if self._notes is None:
            self._notes = default_notes()
        return self._notes

    async def _conversation(self, user_id: str, session_id: str, turns: list[Turn],
                            run: dict[str, Any]) -> Conversation:
        """本会话内容（§254、§260）：篇幅内全用原文，放不下的换成要点和会话摘要，再放不下按重要性去掉；
        最近两天的推荐（§259）。读不到哪样就少哪样，不影响作答。"""
        recent = turns[-TURNS_MAX:]
        options: tuple[str, ...] = ()
        notes: dict[str, tuple[str, str]] = {}
        summary = ""

        async def read_options() -> tuple[str, ...]:
            today = date.today()
            return tuple(x.line(today) for x in await self._options_store().recent(user_id, today))

        async def read_notes() -> dict[str, tuple[str, str]]:
            ids = [t.turn for t in recent if t.turn]
            return await self._notes_store().get(user_id, session_id, ids) if ids else {}

        async def read_summary() -> str:
            got = await self._summary_store().get(user_id, session_id)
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

    async def _keep_notes(self, user_id: str, session_id: str, turn: str, notes: str) -> None:
        """这一轮查到和做了的存原文；太长的另写一份要点，放不下原文时用（§260）。都在回答后的后台做。"""
        try:
            short = ""
            if len(notes) > SHORT_MIN:
                llm = await self._quiet_llm(user_id)
                short = await shorten(llm, notes) if llm is not None else ""  # 写不出就不存，不拿开头冒充要点（§267）
            await self._notes_store().put(user_id, session_id, turn, notes, short)
        except Exception as e:  # 留不下不影响已经发出的回答
            _log.warning("turn notes failed: error_type=%s", type(e).__name__)

    async def _summarize(self, user_id: str, session_id: str, turns: int) -> None:
        """会话摘要（§73 需求 4、6）：3 句以上写第一次，之后每多 4 句更新；答应的事记成待跟进。日志只记条数。"""
        start = time.perf_counter()
        try:
            store = self._summary_store()
            if not summary_due(await store.get(user_id, session_id), turns):
                return
            memory = self._memory_store()
            if await memory.paused(user_id):
                return
            lines = await (self._transcript or whole)(session_id)
            if not lines:
                return
            items = await memory.items(user_id)
            if (llm := await self._quiet_llm(user_id)) is None:  # 用他自己的模型，没填不写摘要（§167）
                return
            text, follow = await summarize(llm, lines, date.today(), items)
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

    def _illness_store(self) -> IllnessStore:
        if self._illness is None:
            self._illness = default_illness()
        return self._illness

    def _goal_store(self) -> GoalStore:
        if self._goals is None:
            self._goals = default_goal()
        return self._goals

    async def _goal_preview(
        self, user_id: str, text: str, today: date, snapshot: Snapshot | None,
        args: Mapping[str, Any], store: Any,
    ) -> Outcome:  # fmt: skip
        from ironm_agent.goal import Goal, progress
        from ironm_agent.memory_extract import digits
        from ironm_agent.metrics import GOALS, compute_all

        if snapshot is None or snapshot.failed:  # 读不到档案：原来的目标不知道，撤销会清掉真实的（复核 11-03）
            return Outcome(False, "这次读不到他的档案，改不了目标；请他稍后再说一次。", "error")
        kind = str(args.get("type") or "")
        value, by_raw = args.get("value"), str(args.get("by") or "")
        if not kind and value is None:
            return Outcome(False, "要交目标方向（type）或目标体重和日期（value、by）。", "format")
        if value is None and by_raw:  # 只交日期：目标表要体重和日期一起，不能悄悄丢掉
            return Outcome(False, "目标日期要和目标体重（value）一起交；他没说体重就先问他。", "format")
        if kind and (kind not in GOALS or not _said_goal(kind, text)):
            return Outcome(
                False,
                "目标方向和他这句话的说法对不上：他说了减脂、增肌、增力、耐力或健康才交。",
                "goal",
            )
        kg: float | None = None
        by: date | None = None
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, int | float):
                return Outcome(False, "目标体重写他说的数。", "format")
            raw = f"{float(value):g}"
            if raw not in digits(text, chinese=True):
                return Outcome(
                    False,
                    "这个目标体重不在他这句话里：写他说的数，说斤写斤的数、unit 写斤。",
                    "number",
                )
            jin = _in_jin(raw, args.get("unit"), text)
            if jin is None:
                return Outcome(False, "说不清是斤还是公斤：先问他一句。", "number")
            kg = round(float(value) / 2, 1) if jin else float(value)
            if not 30 <= kg <= 250:
                return Outcome(False, "目标体重要在 30–250 公斤之间。", "number")
            try:
                by = date.fromisoformat(by_raw)
            except ValueError:
                return Outcome(
                    False, "目标体重要配一个日期（by，YYYY-MM-DD）；他没说哪天就先问他。", "format"
                )
            if not today < by <= today + timedelta(days=730):
                return Outcome(False, "目标日期要在今天之后、两年以内（和目标页一样）。", "format")
        before = snapshot.profile.goal
        try:
            old = await self._goal_store().get(user_id)
        except Exception as e:  # 读不到目标表：当作没有
            _log.info("goal unavailable: error_type=%s", type(e).__name__)
            old = None
        after = cast("Any", kind) if kind else before
        if after == before and kg is None:
            return Outcome(False, f"目标已经是{GOALS.get(str(before), '')}，不用改。", "same")

        def kcal(goal: Any) -> float | None:
            p = replace(snapshot.profile, goal=goal)
            got = next(
                (m for m in compute_all(snapshot.readings, p, today) if m.key == "kcal_target"),
                None,
            )
            return float(got.value) if got is not None and got.value else None

        now_kcal = _metric_value(snapshot, "kcal_target")  # 首页现在的目标（带着两周复盘的调整量）
        items = []
        if kind and after != before:
            items.append(
                f"目标：{GOALS.get(str(before), '没填') if before else '没填'} → {GOALS[kind]}"
            )
        k0, k1 = kcal(before), kcal(after)
        if now_kcal and k0 and k1:  # 和首页同一个数起算，只加目标类型带来的变化
            k0, k1 = now_kcal, now_kcal + (k1 - k0)
        if k1 and k0 != k1:
            items.append(
                f"每日热量：约 {round(k0)} → {round(k1)} 千卡"
                if k0
                else f"每日热量：约 {round(k1)} 千卡"
            )
        if kg is not None and by is not None:
            was = f"（原来 {old.value:g} 公斤）" if old is not None else ""
            items.append(f"目标体重：{kg:g} 公斤，{by.year}年{by.month}月{by.day}日前{was}")
            trend = next((m for m in snapshot.metrics if m.key == "weight_trend"), None)
            p = progress(Goal(kg, by, today), snapshot.readings.weight, trend, today)
            if p["need_weekly"] is not None:  # 只写要按期到每周得变多少（事实，§182），快不快由管家说
                items.append(f"按期到每周要{'减' if p['need_weekly'] < 0 else '增'} {abs(p['need_weekly']):.2f} 公斤"
                             f"（体重的 {abs(p['need_pct']):.1f}%）")  # fmt: skip
        content = {"title": "改目标", "headline": str(args.get("why") or "")[:60] or "确认后才改",
                   "items": items,
                   "goal": {"type": kind or None, "value": kg, "by": by.isoformat() if by else None},
                   "before": {"type": before, "goal": old.json() if old is not None else None}}  # fmt: skip
        try:  # 上一轮出的改目标卡片还没处理：作废，免得他点了旧的（复核 11-03）
            prior = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind="goal")
        except Exception as e:
            _log.info("goal draft lookup failed: error_type=%s", type(e).__name__)
            prior = None
        draft = await store.add_draft(user_id, "goal", content)
        if prior is not None:
            await self._drop_drafts(user_id, [prior.id], "replaced")
        return Outcome(True, "已出改目标预览卡片，等他确认（确认前目标没改）。", kind="goal",
                       cards=tuple(goal_card(draft, content)), draft=draft.id, what="goal",
                       extra={"kcal": round(k1) if k1 and kind and after != before else None})  # fmt: skip

    async def _target(self, user_id: str, snapshot: Snapshot) -> str:
        """目标体重和日期的一句话（排新计划前确认时带上，spec [2026-10-23] §55 需求 2）；读不到时当作没有。"""
        try:
            g = await self._goal_store().get(user_id)
        except Exception as e:  # 读不到目标不影响作答
            _log.warning("goal read failed: error_type=%s", type(e).__name__)
            return ""
        return target_line(g, snapshot) if g is not None else ""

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

    async def _intake_line(self, user_id: str, snapshot: Snapshot) -> str:
        """最近 7 天（不含今天）记全了的日子平均每天吃多少、蛋白质够目标的有几天；记全的不到 3 天不说。
        记全 = 当天记了至少 2 餐（和按记录估消耗同一个门槛）。"""
        from ironm_agent.diet_adjust import MIN_MEALS
        from ironm_agent.meals import totals

        today = snapshot.today
        try:
            rows = await self._meals_store().since(user_id, today - timedelta(days=7))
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

    async def _read_day(self, user_id: str, run: dict[str, Any]) -> DayState | None:
        """今天的状态（只读）；读不到当作没有。"""
        run["_at"] = datetime.now(UTC)
        try:
            return await self._day_store().get(user_id, date.today())
        except Exception as e:
            _log.warning("day state unavailable: error_type=%s", type(e).__name__)
            return None

    def _memory_context(self, history: list[str]) -> list[str]:
        """后台提取记忆时给的前文：他前面说的话；§166 起作答时不当场记，再带上管家上一句的结尾
        （"还是这样吗""好些了吗"在那里），他回"还是""好了"才知道是在确认哪一条。"""
        lines = user_lines(history)
        coach = next((x for x in reversed(history) if not x.startswith(USER)), "")
        if self._record_after and coach:
            lines = [*lines, f"（管家上一句的结尾，只用来看懂他这句在回答什么）…{coach[-200:]}"]
        return lines

    async def _settle_state(self, user_id: str, text: str, run: dict[str, Any], context: Sequence[str] = ()) -> None:
        """作答后写他这句说了自己什么（§114）：管家作答了才写，失败或走了别的路就不写，不按关键词兜底（§163）。
        §166 起作答时不给 record_state：回答发出后在后台由管家读这句话（带上前两句）再记，省作答时的一轮往返。"""
        if run.get("state_by") != "model":
            return
        if not self._record_after:
            await self._apply_said(user_id, run.get("_said_state") or {}, run)
            return
        from types import SimpleNamespace

        from ironm_agent import body_state

        stores = SimpleNamespace(illness=self._illness_store(), day=self._day_store(), pain=self._pain_store(),
                                 memory=self._memory_store())  # fmt: skip
        ill = illness_line(run.get("_ill") or [], date.today(), within=14)
        lines = [*([f"前面：他最近{ill}"] if ill else []), *context]  # 正在生病：他说"好多了"才对得上
        if (llm := await self._quiet_llm(user_id)) is None:  # 用他自己的模型，没填不读（§167）
            return
        got = await body_state.read_text(user_id, text, date.today(), "在对话里", stores, llm, context=lines)
        if got is not None and (got.day or got.pain or got.illness):
            await self._coach(user_id, "说了今天的状态", True)  # 首页今天的版本跟着变

    async def _apply_said(self, user_id: str, told: Mapping[str, Any], run: dict[str, Any]) -> None:
        """管家交的他这句说了自己什么：写生病记录、今日状态、说疼记录（§163：只按交的写，字段不对的跳过）。"""
        from ironm_agent import body_state

        got = await body_state.apply(user_id, told, illness=self._illness_store(), days=self._day_store(),
                                     pain=self._pain_store(), memory=self._memory_store(),
                                     at=run.get("_at") or datetime.now(UTC))  # fmt: skip
        if got.illness:
            run["illness"] = f"said:{got.illness}"
        if got.day:
            run["day_noted"] = got.day
        if got.pain:
            run["pain_parts"] = len(got.pain)
        if got.day or got.pain or got.illness:
            await self._coach(user_id, "说了今天的状态", True)  # 首页今天的版本跟着变

    async def _coach_state(self, user_id: str) -> Any:
        """管家的当前方案（读不到当作没有）；同一轮读一次，每轮开始时清掉。"""
        cached = self._coach_cache.get(user_id)
        if cached is not None and cached[0] == date.today():
            return cached[1]
        try:
            state = await (self._coach_store or default_coach_store()).get(user_id)
        except Exception as e:
            _log.info("coach state unavailable: error_type=%s", type(e).__name__)
            state = None
        self._coach_cache[user_id] = (date.today(), state)
        return state

    async def _sore(self, user_id: str, today: date, memory: Sequence[Any]) -> list[str]:
        """最近 3 天说过疼（好了之后说的）的部位：排计划时和记着的伤病一样避开（§158）；读不到当作没有。"""
        from ironm_agent.body_now import SORE_DAYS, sore

        try:
            pains = await self._pain_store().since(user_id, today - timedelta(days=SORE_DAYS))
        except Exception as e:
            _log.warning("pain unavailable: error_type=%s", type(e).__name__)
            return []
        return sore(pains, memory, today)

    async def _today_lines(
        self,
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
            checkins = await self._training_store().workouts(user_id, today)
        except Exception as e:
            _log.warning("checkins unavailable: error_type=%s", type(e).__name__)
        try:
            pains = await self._pain_store().since(user_id, today - timedelta(days=3))
        except Exception as e:
            _log.warning("pain unavailable: error_type=%s", type(e).__name__)
        from ironm_agent.body_now import fresh

        pains = fresh(pains, memory)  # 说好了的那处，之前的疼不进"今天"（§158）
        from ironm_agent.protools.movement import JOINT_NAMES

        named = [(JOINT_NAMES.get(p, p), d) for p, d in pains]
        out = day_lines(state, today=today, plan_name=session.name if session else None, has_plan=plan is not None,
                        checkins=checkins, illness=illness_line(ill, today), pains=named)  # fmt: skip
        coach = await self._coach_state(user_id)
        item = coach.item("today") if coach is not None and coach.day == today else None
        if item is not None:
            out.append(
                f"今天的版本（和首页、管家消息一致）：{item.title}"
                + (f"（{item.why}）" if item.why else "")
            )
        return out

    async def _meals_line(self, user_id: str, snapshot: Snapshot) -> str:
        """今天的饮食账单（§187）：目标用档案里同一份热量、蛋白质目标；读不到记录时为空。"""
        from ironm_agent.meals import day_bill

        try:
            rows = await self._meals_store().day(user_id, snapshot.today)
        except Exception as e:
            _log.warning("meals unavailable: error_type=%s", type(e).__name__)
            return ""
        by = {m.key: m.value for m in snapshot.metrics}
        now = datetime.now().astimezone()
        return day_bill(rows, by.get("kcal_target"), by.get("protein_target"),
                        now if now.date() == snapshot.today else None)  # fmt: skip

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

    async def _badges_line(self, user_id: str, snapshot: Snapshot) -> str:
        """档案里最近 7 天新拿到的勋章（§196）；读不到时为空。"""
        from ironm_agent.achievements import compute, recent_line
        from ironm_agent.web_achievements import gather

        class _NoPhotos:  # 作答时不看打卡照（只影响"前后对比"那枚）
            async def having(self, *_: Any) -> set[str]:
                return set()

        try:
            inp = await gather(user_id, self._training_store(), self._meals_store(), _NoPhotos(), self._goal_store(),
                               self._readings_store(), today=snapshot.today, snapshot=snapshot)  # fmt: skip
            return recent_line(compute(inp), snapshot.today)
        except Exception as e:
            _log.warning("badges unavailable: error_type=%s", type(e).__name__)
            return ""

    async def _diet_plan_line(self, user_id: str, today: date | None = None) -> str:
        """档案里饮食计划那一行（§190）：一天合计，加上今天照计划每顿吃什么、哪几顿今天已经记了（§257）；读不到时为空。"""
        from ironm_agent.diet_library import SET_NAMES
        from ironm_agent.recipes import set_of

        got = await self._diet_plan_facts(user_id)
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
        try:
            eaten = {m.meal.kind for m in await self._meals_store().day(user_id, today) if m.deleted is None}
        except Exception as e:
            _log.warning("meals unavailable: error_type=%s", type(e).__name__)
            eaten = set()
        meals = "；".join(f"{k}{v['name']}约 {round(v['kcal'])} 千卡、蛋白质 {round(v['protein_g'])} 克"
                          + ("（今天这顿已经记了）" if k in eaten else "") for k, v in slots.items())  # fmt: skip
        return f"{line}。今天（{SET_NAMES[set_of(today)]}）照计划：{meals}"

    async def _diet_preview(
        self, user_id: str, args: Mapping[str, Any], ctx: Context, snapshot: Snapshot | None, today: date,
        store: Any, kcal: float | None,
    ) -> Outcome:  # fmt: skip
        """换饮食方案（§190）：方案要在方案库里；孕期、糖尿病、未成年不出卡片；按热量目标算份数存成预览。"""
        from ironm_agent.diet_library import by_id, named
        from ironm_agent.web_diet_library import preview_lines

        name = str(args.get("plan") or "").strip()
        p = (by_id(name) or named(name)) if name else None
        if p is None:
            return Outcome(False, "饮食方案库里没有这份：先用 diet_templates 看目录，plan 写方案编号。", "format")
        if (no := _diet_blocked(ctx, snapshot, today)) is not None:
            return no
        if kcal is None:
            kcal = _metric_value(snapshot, "kcal_target") if snapshot is not None else None
        if snapshot is not None and (bad := _library_against_body(p, snapshot, today)):  # §269
            return Outcome(False, f"「{p.name}」{bad}。换一份方案，或用 compose_diet_plan 按他的情况排一份。", "check")
        avoid = [str(x) for x in args.get("avoid") or () if str(x).strip()][:12]
        if bad := _library_against_avoid(p, avoid):  # §305：他不吃的
            return Outcome(False, f"「{p.name}」{bad}，他不吃。换一份方案，或用 compose_diet_plan 按他的情况排一份"
                           "（avoid 照写）；没换成之前不要说已经避开了。", "check")  # fmt: skip
        items = preview_lines(p, kcal)
        items.append(f"按每天约 {round(kcal)} 千卡的热量目标算份数" if kcal else "还算不出热量目标：按推荐份数")
        content = {"title": "换饮食方案", "headline": str(args.get("why") or "")[:60] or f"换成「{p.name}」",
                   "items": items, "diet": {"id": p.id, "name": p.name, "kcal": round(kcal) if kcal else None}}  # fmt: skip
        try:  # 上一轮出的还没处理：作废，免得他点了旧的
            prior = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind="diet")
        except Exception as e:
            _log.info("diet draft lookup failed: error_type=%s", type(e).__name__)
            prior = None
        draft = await store.add_draft(user_id, "diet", content)
        if prior is not None:
            await self._drop_drafts(user_id, [prior.id], "replaced")
        return Outcome(True, f"已出换成「{p.name}」的预览卡片，等他确认（确认前饮食计划没换）。卡片里是：" + "；".join(items)
                       + "。回答里说的每顿照卡片说，没进卡片的别写进去（§394）。", kind="diet",
                       cards=tuple(diet_card(draft, content)), draft=draft.id, what="diet")  # fmt: skip

    async def _compose_preview(
        self, user_id: str, args: Mapping[str, Any], ctx: Context, snapshot: Snapshot | None, today: date,
        store: Any, kcal: float | None,
    ) -> Outcome:  # fmt: skip
        """按他情况排饮食计划（§192）：不带四顿时给清单；带了就算份数、检查，过了存成换饮食计划的预览。"""
        from ironm_agent.diet_compose import compose, menu
        from ironm_agent.recipes import my_recipes

        if (no := _diet_blocked(ctx, snapshot, today)) is not None:
            return no
        try:
            mine = await my_recipes(self._kitchen_store(), user_id)
        except Exception as e:  # 读不到自建食谱：只用推荐的
            _log.info("own recipes unavailable: error_type=%s", type(e).__name__)
            mine = []
        if not args.get("weekday"):
            body, cap_p, cap = _body_diet(snapshot, today, None)
            limits = "；".join([*body.values(), *([f"蛋白质一天约 {cap_p} 克、不超过 {cap} 克〔K127〕"] if cap else [])])
            return Outcome(True, "可选的食谱和减脂餐：\n" + menu(mine)
                           + (f"\n按他的身体情况（系统会查）：{limits}。" if limits else "")
                           + "\n按他的情况挑好工作日（和周末）四顿，再调一次交上来。")  # fmt: skip
        if kcal is None:
            kcal = _metric_value(snapshot, "kcal_target")
        protein = _metric_value(snapshot, "protein_target")
        avoid = [str(x) for x in args.get("avoid") or () if str(x).strip()][:12]
        body, protein, cap = _body_diet(snapshot, today, protein)  # 身体情况要避开的、蛋白质上限（§269）
        got = compose(args, kcal, protein, mine, [*avoid, *body], body, cap)
        if not got.ok:
            return Outcome(False, "没过检查，还没出卡片：" + "；".join(got.problems) + "。改了再交一次。", "check")
        goal = f"按每天约 {round(kcal)} 千卡" + (f"、蛋白质约 {round(protein)} 克" if protein else "") + "的目标定了份数"
        content = {"title": "换饮食计划", "headline": str(args.get("why") or "")[:60] or "按你的情况排的",
                   "items": [*got.lines(), goal if kcal else "还算不出热量目标：每顿按一份"],
                   "note": "确认后换掉工作日、周末四顿，份数按上面定好的；同时改了目标的，先确认改目标。",
                   "diet": {"custom": got.raw(), "name": "按你的情况排的", "kcal": round(kcal) if kcal else None}}  # fmt: skip
        try:
            prior = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind="diet")
        except Exception as e:
            _log.info("diet draft lookup failed: error_type=%s", type(e).__name__)
            prior = None
        draft = await store.add_draft(user_id, "diet", content)
        if prior is not None:
            await self._drop_drafts(user_id, [prior.id], "replaced")
        return Outcome(True, "已出换饮食计划的预览卡片，等他确认（确认前饮食计划没换）。卡片里是：" + "；".join(got.lines())
                       + "。回答里说的每顿照卡片说，没进卡片的（前面查到、没过检查的）别写进去（§394）。", kind="diet",
                       cards=tuple(diet_card(draft, content)), draft=draft.id, what="diet")  # fmt: skip

    async def _illness_followup(self, user_id: str, run: dict[str, Any]) -> str:
        """今天还没问过、也还没回答的生病：返回追问的一句，并记下今天问过了。"""
        today = date.today()
        if str(run.get("illness", "")).startswith("answered"):
            return ""
        for ep in active_illness(run.get("_ill") or [], today):
            if due(ep, today) and ep.asked != today:
                try:
                    await self._illness_store().save(
                        user_id, ep.model_copy(update={"asked": today})
                    )
                except Exception as e:
                    _log.warning("illness save failed: error_type=%s", type(e).__name__)
                    return ""
                run["illness_asked"] = True
                return question(ep, today)
        return ""

    async def _recall(self, user_id: str) -> Recall:
        """作答前读这个人的有效记忆；读不到时当作没有记忆，不影响作答。
        和四层记忆用同一次读出来的（§206），所以归档了的也不在里面（§157）。"""
        rows = await self._memory_items(user_id)
        return Recall.of([x for x in rows if x.status != "superseded"])

    async def _remember(
        self,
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
        store = self._memory_store()
        waiting: list[Any] = []
        out: Any = None
        unsaid: list[str] = []
        try:
            async with self._locks.setdefault(user_id, asyncio.Lock()):
                if await store.paused(user_id):
                    return
                today = date.today()
                # 只给还在用的（§205）：归档的不取，同一件事更早的、早就结束的近况、过期的建议不给
                items = for_extract(await store.items(user_id, recent=today), today)
                if (llm := await self._quiet_llm(user_id)) is None:  # 用他自己的模型，没填不提取（§167）
                    return
                mine = held_line(text, today)
                await store.hold(user_id, mine)  # 先留再整理（§207）：中途断了、重启了，下次照样补记
                kept = await store.held(user_id)
                waiting = [h for h in kept if h.text != mine]  # 前面没记下、留着的话
                out = await extract(llm, items, text, answer, context,
                                    [*held, *(h.text for h in waiting)], state)  # fmt: skip
                if not out.failed:  # 失败的话这句已经留着了（§204）
                    try:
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
                    await self._apply_said(user_id, told, run if run is not None else {})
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

    async def _after_answer(self, user_id: str, text: str, run: dict[str, Any], said: Mapping[str, Any]) -> None:
        """回答后既要记今天的状态、又要整理记忆（§114、§166）：合成一次模型调用（§207）。
        他暂停了记忆就只读状态（记忆不整理、不留话）。"""
        history = list(said.get("history") or [])
        if await self._paused(user_id):
            await self._settle_state(user_id, text, run, history)
            return
        ill = illness_line(run.get("_ill") or [], date.today(), within=14)
        await self._remember(user_id, text, str(said["answer"]), self._memory_context(history),
                             state=[f"他最近{ill}"] if ill else [], run=run)  # fmt: skip

    async def _remember_now(
        self,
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
        store = self._memory_store()
        try:
            async with self._locks.setdefault(user_id, asyncio.Lock()):
                if await store.paused(user_id):
                    return True
                changes = changes_of(checked)
                await store.apply(user_id, changes)
            # 生病记录由管家的 said 写（§114），这里不再按记下的内容另开一次；后台兜底提取那条路照旧
        except Exception as e:  # 记不下来不影响回答，后台提取兜底
            _log.warning("memory write failed: error_type=%s", type(e).__name__)
            return False
        return True

    async def _read_body(self, user_id: str, snapshot: Snapshot) -> None:
        """身体情况（§265 需求 5）：化验、体检报告、用药变了才在后台读一遍，结论写进档案；出错不影响回答。"""
        from ironm_agent.body_reading import (
            BodyReading,
            default_body,
            fingerprint,
            read,
            recent_reports,
        )

        if user_id in self._body_busy:
            return
        self._body_busy.add(user_id)
        start = time.perf_counter()
        try:
            store = self._body or default_body()
            r = snapshot.readings
            reports = await (self._reports or recent_reports)(user_id, snapshot.today)
            fp = fingerprint(r.labs, reports, r.meds)
            old = await store.get(user_id)
            if fp == (old.fingerprint if old is not None else ""):
                return
            if not fp:  # 化验、报告、用药都删了
                await store.put(user_id, BodyReading("", fingerprint=""))
                return
            if (llm := await self._quiet_llm(user_id)) is None:  # 用他自己的模型，没填不读（§167）
                return
            got = await read(llm, labs=r.labs, reports=reports, meds=r.meds, about=_about(snapshot),
                             context=await self._body_context(user_id, r.labs), search=self._medical_source(),
                             today=snapshot.today)  # fmt: skip
            if got is None:
                return
            reading, gaps = got
            await store.put(user_id, reading)
            await self._keep_gaps(user_id, gaps)
            _log.info("body read: items=%d states=%d codes=%d refs=%d ms=%d", reading.text.count("\n- ") + bool(reading.text),
                      len(reading.states), len(reading.codes), len(reading.refs), int((time.perf_counter() - start) * 1000))  # fmt: skip
        except Exception as e:
            _log.warning("body read failed: error_type=%s", type(e).__name__)
        finally:
            self._body_busy.discard(user_id)

    async def _body_context(self, user_id: str, labs: Sequence[Any]) -> str:
        """判断抽血条件用：每次抽血前 3 天内练了什么，记忆里说过的补剂。"""
        days = sorted({x.day for x in labs if getattr(x, "day", None)})
        lines: list[str] = []
        if days:
            try:
                logs = [x.log for x in await self._training_store().workouts(user_id, days[0] - timedelta(days=3))]
            except Exception as e:
                _log.warning("body context workouts unavailable: error_type=%s", type(e).__name__)
                logs = []
            for d in days[-3:]:
                near = [x for x in logs if x.done and 0 <= (d - x.day).days <= 3]
                if near:
                    what = "；".join(f"{x.day.isoformat()} {'、'.join(i.exercise for i in x.items[:4]) or x.session}" for x in near)
                    lines.append(f"{d.isoformat()} 抽血前 3 天内练了：{what}")
        try:
            items = await self._memory_store().items(user_id)
            took = [x.content for x in items if x.status == "active" and _SUPPLEMENT.search(x.content)]
            if took:
                lines.append("记忆里说过的补剂和药：" + "；".join(took[:6]))
        except Exception as e:
            _log.warning("body context memory unavailable: error_type=%s", type(e).__name__)
        return "\n".join(lines)

    async def _keep_gaps(self, user_id: str, gaps: Any) -> None:
        """没覆盖到的记下来（§265 需求 8）。"""
        from ironm_agent.body_gaps import default_gaps

        try:
            await (getattr(self, "_gaps", None) or default_gaps()).add(user_id, gaps)
        except Exception as e:
            _log.warning("body gaps not kept: error_type=%s", type(e).__name__)

    async def _refresh_prefs(self, user_id: str, kcal: float | None = None) -> None:
        """训练记录、饮食记录得出的习惯（§17、§261），每天一次，在后台。"""
        from ironm_agent.memory_diet_prefs import refresh as refresh_diet

        try:
            await refresh_prefs(user_id, self._memory_store(), self._training_store())
            await refresh_diet(user_id, self._memory_store(), self._meals_store(), kcal)
        except Exception as e:  # 出错不影响已经发出的回答
            _log.warning("prefs refresh failed: error_type=%s", type(e).__name__)

    def _later(self, user_id: str, work: Coroutine[Any, Any, None]) -> None:
        """在后台更新这个人的档案或记忆；下一轮作答前会先等它做完。"""
        task = asyncio.create_task(work)
        pending = self._pending.setdefault(user_id, set())
        for group in (self._tasks, pending):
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

    def _medical_for(self, user_id: str) -> Any | None:
        """作答时查医学资料：查不到的词记下来（§265 需求 8，只记查询词）。"""
        search = self._medical_source()
        if search is None:
            return None

        async def run(query: str, scope: str = "") -> str:
            got = await search(query, scope)
            if str(got).startswith(("Nothing in", "这几个词没能换成英文")):
                from ironm_agent.body_reading import Gaps

                task = asyncio.create_task(self._keep_gaps(user_id, Gaps(not_found=(query[:80],))))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
            return got

        return run

    def _timeline_tool(self, user_id: str, raw: Any, today: date, readings: Any = None) -> dict[str, Any]:
        """时间线（§97）：生病、伤病和近期的事、说疼、训练、管家的调整按日期排在一起，只读。"""
        from ironm_agent import timeline

        async def workouts(start: date) -> list[WorkoutLog]:
            return [x.log for x in await self._training_store().workouts(user_id, start)]

        async def changes() -> list[Any]:
            return list(await (self._coach_store or default_coach_store()).history(user_id, 200))

        async def plans() -> list[tuple[date, str]]:  # 计划哪天换的、改过什么（§230）
            from ironm_agent.plan_history import events

            store = self._training_store()
            current = await store.plan(user_id)
            return events(await store.plans(user_id), current) if current is not None else []

        run = timeline.tool(today, illness=lambda s: self._illness_store().since(user_id, s),
                            memory=raw, pains=lambda s: self._pain_store().since(user_id, s),
                            workouts=workouts, changes=changes, plans=plans,
                            meals=lambda s: self._meals_store().since(user_id, s),
                            readings=readings)  # fmt: skip
        return {timeline.SCHEMA["function"]["name"]: (timeline.SCHEMA, run)}

    def _weather_tool(self, user_id: str) -> dict[str, Any]:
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

    def _web_tools(self, today: date) -> dict[str, Any]:
        """联网搜索（§91）：配了密钥才给管家；查询词和网址记进待审清单。"""
        from ironm_agent.web_search import SCHEMA, configured, default_log, web_tool

        search = self._web_search or configured(self._environ)
        if search is None:
            return {}
        log = self._web_log if self._web_log is not None else default_log()
        return {SCHEMA["function"]["name"]: (SCHEMA, web_tool(search, log, today))}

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
            promised = (self._keep_options(user_id, session_id, run, text, str(said["answer"]))
                        if "answer" in said and run.get("_offered") and any(run["_offered"]) else None)  # fmt: skip
            if extracting and self._record_after and run["state_by"] == "model":
                self._later(user_id, _in_order(promised, self._after_answer(user_id, text, run, said)))
            else:  # 只要一样：照旧各调各的
                self._later(user_id, self._settle_state(user_id, text, run, history))
                if extracting:
                    self._later(user_id, _in_order(promised, self._remember(user_id, text, said["answer"],
                                                                            self._memory_context(history))))  # fmt: skip
                elif promised is not None:
                    self._later(user_id, promised)
            if "answer" in said and run.get("turn") and (kept := notes_text(run.get("_said") or [])):
                self._later(user_id, self._keep_notes(user_id, session_id, run["turn"], kept))
            if "answer" in said and self._remember_on:
                if said.get("remembered"):  # 单 Agent 这一轮已经当场记了（§68）
                    run["memory_extract"] = "agent"
                # 每天第一次提问时管家评估一次（今天评估过就不再算）
                self._later(user_id, self._coach(user_id, "每天第一次提问", False))
                # 会话摘要（§73）：到了该写的时候才调模型
                turns = sum(1 for x in said["history"] if x.startswith(USER)) + 1
                self._later(user_id, self._summarize(user_id, session_id, turns))
                if prefs_due(user_id):  # 每天第一次回答之后，后台更新训练记录得出的偏好
                    self._later(user_id, self._refresh_prefs(user_id, run.get("_kcal_target")))
                if (snap_now := run.pop("_body_snap", None)) is not None:  # 化验、报告、用药变了才读（§265），不让下一轮等它
                    task = asyncio.create_task(self._read_body(user_id, snap_now))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
        except Exception as e:  # 不把异常原文给用户
            _log.error("turn failed: error_type=%s", type(e).__name__)
            run["error_type"] = type(e).__name__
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
        assessment = assess(text)
        # 诊断由作答的模型按常驻规矩判断，不按词表拦（§295："也没什么病"被"什么病"拦下）
        refused_kinds = [k for k in default_refusals().detect(text).kinds if k not in MODEL_JUDGED_REFUSALS]
        replies = _replies()
        run["safety"] = assessment.level
        run["refusals"] = refused_kinds
        asker, _ = split_thread(session_id)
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
            spoken = await say(
                llm, URGENT, "\n".join(f"{x.title}：{x.text}" for x in sections), text,
                urgent_needs(assessment.level, assessment.categories)
                + tuple(n for k in refused_kinds for n in REFUSAL_NEEDS[k]),  # 急症里要代叫的：没说不能代叫换固定的话（§402）
            )  # fmt: skip
            run["safety_by"] = "model" if spoken else "fixed"
            yield text_block(spoken or sections_text(sections))
            return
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
        await self._sync(user_id, run)  # 先等上一轮的档案和记忆写完再读（spec [2026-10-23] §51）
        read = time.perf_counter()
        history, recall, ill, day, turns = await asyncio.gather(
            (self._history or partial(recent, keep=KEEP_WHOLE))(
                session_id, text
            ),  # 确认条件、卡片说明完整保留（§68）
            self._recall(user_id),
            # 生病记录、今日状态作答前只读（§114）：他这句说了什么由管家判断，作答后再写；管家失败才按关键词
            recent_illness(self._illness_store(), user_id, date.today()),
            self._read_day(user_id, run),
            self._read_turns(session_id, text),
        )
        if not turns and self._history is not None and self._turns is None:  # 考题注入的是几行
            turns = turns_from_lines(history)
        run["_turns"] = turns
        # 交给作答模型的本会话上下文（§254）：和下面读数据同时准备
        run["_conv"] = asyncio.create_task(self._conversation(user_id, session_id, turns, run))
        run["_day"] = day
        if not active_illness(ill, date.today()):
            # 没有正在进行的生病：跟生病有关的近期事件和建议不再交给作答的模型（spec [2026-10-23] §46）
            recall = recall.without(
                lambda x: x.category in ("event", "advice") and mentions(x.content)
            )
        run["_ill"] = ill
        run["memory"] = len(recall.items)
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
        train = asyncio.create_task(self._read_training(user_id, date.today()))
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
        prep = await self._prepare(user_id, recall, text, history, snap, train, run)
        snapshot, plan, case = prep.snapshot, prep.plan, prep.case
        # 这一轮上传的报告是他提供的原文：登记成可引用的来源，回答引用报告里的数不当成"没出处"删掉（§265）
        report_ids: dict[str, str] = {}
        for x in files.reports:
            if x.text:
                cid = f"C{max((int(k[1:]) for k in case.calcs if k[1:].isdigit()), default=0) + 1}"
                case.calcs[cid] = f"他这一轮上传的报告《{x.name}》（他提供的原文）：{x.text}"
                report_ids[x.name] = cid
        run["_body_snap"] = snapshot  # 回答后在后台看要不要重读身体情况（§265）
        run["_kcal_target"] = next((m.value for m in snapshot.metrics if m.key == "kcal_target"), None)  # 饮食习惯用（§261）
        _, logs, _ = await train
        logs = _recent(logs, snapshot.today)
        run.update(roles=[Role.GENERAL.value],
                   sick=case.readiness.sick, risks=[x.key for x in case.risks])  # fmt: skip
        run["snapshot_failed"] = snapshot.failed
        run["_missing"] = missing_readings(snapshot.readings)
        if snapshot.failed:
            yield notice("这次没读到你的健康数据，下面的回答没有用到它。")
        blocked = next((x for x in case.risks if x.block), None)
        fixed_risk = (
            "\n\n".join(x for x in (prefix, blocked.note, RISK_BLOCK) if x) if blocked else ""
        )
        refusal_fixed, prefix = prefix, ""  # 拒答交给模型说，没提医生时再补（§86 需求 3）

        # 上下文：待确认的预览、今天的训练、排新计划要用的五项条件（旧答案带来源和日期）
        coach_lines = [x for x in history if not x.startswith(USER)]
        confirmed_now = bool(coach_lines) and HEAD in coach_lines[-1]
        previewed_now = bool(coach_lines) and CONFIRM_NOTE["plan"] in coach_lines[-1]
        pending = await self._pending_cards(user_id)  # 还没确认的卡片（§316）：看库里，不认上一轮的话
        run["_cards"] = {k: d.id for k, d in pending.items()}  # 说不要了只作废给模型看过的那张
        logged_now = "log" in pending  # 有没确认的训练记录：重交时作废那张、上一句的数也算他的话（§314、§316）
        confirmed = any(HEAD in x for x in coach_lines)
        target = await self._target(user_id, snapshot)
        terms = conditions(
            recall, snapshot.profile, target=target,
            plan_line=schedule_line(plan) if plan is not None else "", today=snapshot.today,
            checked_today=any(x.day == snapshot.today and x.done for x in logs),
        )  # fmt: skip
        follow = await self._context_for_follow(user_id, snap, train, run)
        aim = target or (GOALS[snapshot.profile.goal] if snapshot.profile.goal else "")
        kinds = [k for k in REFUSAL_KINDS if k in (run.get("refusals") or [])]
        refused = "；".join(_replies().refusals[k] for k in kinds)
        seen = await (self._earlier or earlier)(session_id)
        alarm = next((x for x in case.risks if x.key in MUST_SAY), None)  # 化验、报告里危险的：不管问什么说一次（§265）
        alarm_said = alarm is not None and said_alarm(alarm.key, coach_lines)
        risk_notes = [x.note for x in case.risks if x.note not in seen and x is not blocked and x is not alarm]
        ask_ill = await self._illness_followup(user_id, run)
        # 有危急情况：每轮都告诉作答的模型；问到训练先说清楚、不给训练安排，问吃睡照常答（§42）；
        # 回答里出现训练安排就换成固定的话（§255 需求 3，§5、§86）。追问来源、这几天没空、点名的指标
        # 由作答的模型自己看、自己查（取来源用工具）
        must_block = blocked is not None
        # 他嘴上说的危急数值（§335 需求 2）；这一轮刚上传的报告文字里的也算（需求 3：以前只看入库的、有日期的化验）
        spoken_alarm = said_critical(text) + [x.replace("他说", "这一轮上传的报告里") for r in files.reports
                                              for x in said_critical(r.text)]  # fmt: skip
        run["_spoken_alarm"] = bool(spoken_alarm)
        note = "\n".join(x for x in (
            f"他这句说的数达到了危急：{'；'.join(spoken_alarm)}。不管他问什么，这一轮先用一两句话说清："
            "先停下别运动、尽快就医，有不舒服（头晕、胸痛、心慌、发抖出冷汗、意识不清）马上打 120；低血糖能吃东西的先吃糖或含糖饮料；"
            "不给任何训练安排；urgent 按他现在有没有症状判断。" if spoken_alarm else "",
            "现在的情况：\n" + "\n".join(follow) if follow else "",
            "排新计划要用的条件（旧答案带来源和日期）：\n" + "\n".join(terms),
            CONFIRMED_NOTE + (f"他的目标：{aim}。要写计划时，说明里写这份计划怎么为这个目标排，目标的数和日期照写；他这句还问了别的，先答问的（§182）。" if aim else "")
            if confirmed_now else "",
            PREVIEWED_NOTE if previewed_now else "",
            cards_note(pending, datetime.now(UTC)),
            files.note_for_experts(report_ids), video_note(text),  # 训练视频分析（§224）
            posture_note(text),  # 体态评估交给 IronM 点评（§421 需求 9）
            special_rules(special_flags(snapshot.profile, case.risks, snapshot.today)),
            f"他问的里面有你不能做的（诊断、开药改药、治疗方案、替他叫急救）。开头用一句自己的话说明这部分不能做、"
            f"该找谁，意思是：{refused} 再说能帮他做的部分。" if refused else "",
            f"数据里有危急情况：{blocked.note} 这一轮不给任何训练安排、不出计划、不写组数次数。"
            "他问到训练（练什么、能不能练、怎么练、计划）时，先把这件事跟他说清楚（先别运动、尽快就医、出现哪些情况马上打 120），"
            "再回答他问的里面和训练无关的部分；问的是吃、睡这些和训练无关的，照常答，不用提这件事（首页已经提醒）。"
            if must_block and blocked and blocked is not alarm else "",
            f"化验或体检里有要让他马上知道的：{alarm.note} 不管他问的是什么，这一轮先用一句自己的话把这件事说清"
            "（去看哪个科；先别运动，或加大强度前先问医生），再答他问的"
            + ("；这一轮不给任何训练安排、不出计划、不写组数次数。" if alarm.block else "。")
            if alarm is not None and not alarm_said else
            f"化验里有危急情况（本次对话已经跟他说过）：{alarm.note} 这一轮不给任何训练安排、不出计划、不写组数次数。"
            if alarm is not None and alarm.block else "",
            "回答涉及训练时要顺带提醒到（本会话说过的不用重复）：\n" + "\n".join(risk_notes)
            if risk_notes else "",
            f"今天还没问过他：{ask_ill} 回答末尾自然地问一句。" if ask_ill else "",
        ) if x)  # fmt: skip

        # 规程（§255、§263，渐进式披露）：附了照片、新用户还没答过安全题、传了病历化验单先装对应的（看情况，不看说法）；
        # 其余（包括训练、饮食、恢复三份基础规程）由作答的模型看目录自己装
        intent = take_intent(user_id)  # 点了改、排计划的按钮（§342）：先装排计划规程，没出卡片提醒一次
        triggers = {name for name, on in (
            ("plan", intent == "plan"),
            ("image", bool(files.images)),
            ("report", bool(files.reports)),  # 传病历就装临床规程（§270 需求 4）
            # 新用户（建档、档案表单写的不算，§244 需求 6）还没答过安全题的先装「建档与目标」，筛查不漏；
            # 建档答过安全题的不再强制装（§324）；传了病历的这一轮先看病历（§270）
            ("new", not files.reports and plan is None and not logs
             and all(x.evidence == FORM for x in recall.items) and not any(x.key == SCREENING for x in recall.items)),
        ) if on}  # fmt: skip
        loaded = situational(triggers)
        run["skills"] = {Role.GENERAL.value: [x.id for x in loaded]}  # 作答中自己装的也记进来（toolbox.loaded）
        tools_ctx = self._tool_context(user_id, snapshot, case, recall, run.get("_found"))
        # 四层记忆（§73）：画像、情景、该问的、最近别的会话的摘要；查记忆工具查全部记忆
        raw = await self._memory_items(user_id)
        if not active_illness(run.get("_ill") or [], snapshot.today):
            # 没有正在进行的生病：跟生病有关的近期事件和建议不进四层记忆（§46 需求 7，和 recall 一样）
            raw = [
                x for x in raw if not (x.category in ("event", "advice") and mentions(x.content))
            ]
        sick_now = bool(active_illness(run.get("_ill") or [], snapshot.today))

        async def everything() -> list[Any]:
            """查旧记忆、时间线用到时才取全部（含归档了的，§157），照样去掉没生病时的生病内容（复核 11-04）。"""
            rows = await self._memory_store().items(user_id, current_only=False)
            return list(rows) if sick_now else [
                x for x in rows if not (x.category in ("event", "advice") and mentions(x.content))
            ]

        lay = layers(raw, snapshot.today)
        try:
            # 太久以前的会话不带（§205）
            earlier_sessions = fresh(await self._summary_store().latest(user_id, session_id, SHOW))
        except Exception as e:
            _log.warning("summary unavailable: error_type=%s", type(e).__name__)
            earlier_sessions = []
        memory_block = lay.text(snapshot.today, [
            f"{s.updated.astimezone().month}月{s.updated.astimezone().day}日：{s.text}" for s in earlier_sessions
        ])  # fmt: skip
        run["memory_layers"] = {"profile": len(lay.profile), "episodes": len(lay.episodes),
                                "asks": len(lay.asks), "stale": len(lay.stale),
                                "summaries": len(earlier_sessions)}  # fmt: skip
        toolbox = Toolbox(
            GENERAL, kb=self._kb, health=self._health_source(), user_id=user_id,
            session_id=session_id, calcs=case.calcs, context=tools_ctx,
            meds=self._meds_source(), medical=self._medical_for(user_id),
            extra={**EXTRA_TOOLS, RECALL: (RECALL_SCHEMA, recall_tool(raw, snapshot.today, load=everything)),
                   READ_CHAT: (READ_CHAT_SCHEMA, chat_tool(session_id, text)),  # 翻本会话原文（§207）
                   **self._web_tools(snapshot.today), **self._timeline_tool(user_id, everything, snapshot.today, snapshot.readings),
                   **self._weather_tool(user_id), **self._sources_tool(session_id),
                   **self._meal_history_tool(user_id, snapshot)},
        )  # fmt: skip
        personal = await basics
        run["basics"] = len(personal.lines)
        known = lay.handles
        remembering = self._remember_on and not await self._paused(user_id)  # 暂停记忆不给（§145）
        using = "、".join(x.name for x in loaded)
        yield started(
            "agent",
            COACH_NAME,
            "理解问题、查资料和数据、作答" + (f"（规程：{using}）" if using else ""),
        )
        # 这一轮涉及训练才把计划和记录的写法放进系统提示（§96）：先装了训练类内容规程、刚列了确认单或出了预览；
        # 作答中途装上训练类规程时再补（基础规程不算）
        on_training = (any(x.role == Role.TRAINER and x.id != "move-coach" for x in loaded)
                       or confirmed_now or previewed_now)  # fmt: skip
        run["actions_prompt"] = on_training
        # 改计划、新计划、记训练是跟着规程装的工具（§120）；刚列了确认清单却没交计划时，同一轮提醒它一次，
        # 他换了话题就照他的话题答（提醒里写着，§255 需求 3）
        ctx = Context.of(case)
        desk = Desk(
            self._action_handlers(user_id, text, plan, ctx, snapshot.today, run, tools_ctx,
                                  confirmed=confirmed, merge=bool(history), blocked=blocked is not None,
                                  snapshot=snapshot, known=known, remembering=remembering,
                                  history=history, relog=logged_now, pictured=bool(files.images)),
            has_plan=plan is not None, must_plan=confirmed_now and blocked is None,
            want_plan=intent == "plan" and blocked is None,
        )  # fmt: skip
        # 还没确认的卡片：改它的工具这一轮也给（规程不会带到下一轮，§314、§316）；说不要了能作废（§333 需求 6）
        desk.unlock([t for k in pending for t in CARD_TOOLS[k]] + ([DROP_CARD] if pending else []))
        toolbox.actions = desk
        toolbox.loaded = run["skills"][Role.GENERAL.value]  # 同一份：作答中装上的接着记
        run["_said"] = toolbox.said  # 这一轮查到和做了的，答完留给后面几轮（§254）
        run["_desk"] = desk  # 这一轮出了异常时作废它存下的预览（generate_response 里）
        if "_t0" in run:  # 作答前的准备（读数据、选规程……）用了多少毫秒（§165）
            run["pre_ms"] = int((time.perf_counter() - run["_t0"]) * 1000)
        steps: asyncio.Queue[tuple[str, str, str, bool | None]] = asyncio.Queue()
        toolbox.progress = lambda *e: steps.put_nowait(e)  # 每开始、做完一步告诉页面（§165）
        answering = asyncio.create_task(respond(
            text, history, concerns_of(text), toolbox, llm, personal, recall, case=case, skills=loaded,
            note=note,
            has_plan=plan is not None, confirmed=confirmed, just_asked=confirmed_now,
            today=snapshot.today, training=on_training, record_after=self._record_after,
            images=[x.part() for x in files.images], known=known, memory_block=memory_block,
            conversation=await run["_conv"] if "_conv" in run else None,
        ))  # fmt: skip
        try:
            async for block in _steps_until(answering, steps):
                yield block
        finally:
            if not answering.done():  # 他断开了：这一轮不再往下答
                answering.cancel()
        c = answering.result()
        run["_offered"] = (c.opinion.options, c.opinion.follow_up)  # §259：回答后存成推荐、待跟进
        if c.opinion.check:  # §270：健康判断的核对只进轨迹（_ 开头不进日志），日志只记有没有
            run["_check"], run["checked"] = c.opinion.check, True
        yield finished("agent", consultation_summary(c), ok=c.status != "failed")
        run["_judged_state"] = c.status != "failed"  # 作答了：没调 record_state 就是没说（§122）
        run["_said_state"] = dict(desk.said)
        if desk.memory and self._remember_on:  # 这一轮调 remember 交的：核对后当场写入（§68、§145）
            said["remembered"] = await self._remember_now(
                user_id, text, c.opinion.answer, desk.memory, known, run, snapshot.today
            )
        loaded_more = [x.get("tool") for x in c.evidence.calls if x.get("tool") == "load_skill"]
        run["_experts"] = [{"role": Role.GENERAL.value, "status": c.status, **c.trace,
                            "calls": c.evidence.calls}]  # fmt: skip
        run["statuses"] = [c.status]
        run["queries"] = c.evidence.queries
        run["pro_tools"] = c.evidence.pro_queries
        run["tools"] = [str(x.get("tool")) for x in c.evidence.calls]
        if loaded_more:
            run["skills_loaded"] = len(loaded_more)
        if c.evidence.health_failed:
            yield notice("这次没读到你的健康数据，下面的回答没有用到它。")
        if c.opinion.speak:
            await desk.finish()  # 检查没过、它没再交的计划照出预览
        run["actions"] = desk.trace  # 只有工具名和结果类别（§120）
        await self._drop_drafts(user_id, desk.stale, "replaced")  # 同一轮被后一张换掉的计划预览
        if not c.opinion.speak and (red := run.get("_red")) is not None:  # 红旗交给了模型、模型没答出来：照旧给固定的安全回答
            await self._drop_drafts(user_id, desk.drafts)
            run.update(path="safety", safety_by="fixed")
            said["answer"] = ""
            yield text_block(sections_text(four_section(_replies(), red)))
            return
        if not c.opinion.speak and not must_block and desk.kinds and c.trace.get("timeout"):
            # 预览卡片已经出了、回答没在时限里写完：卡片照发，不作废（§371，12-09 P03 卡片出了却只看到"没答上来"）
            run["path"], run["cards_kept"] = "no_answer", len(desk.kinds)
            said["answer"] = ""
            note = "\n\n".join(x for x in (refusal_fixed, CARD_ONLY, desk.done_note(), *(CONFIRM_NOTE[k] for k in desk.kinds)) if x)
            yield text_block(note)
            for block in desk.cards:
                yield block
            run.pop("_desk", None)  # 卡片发出去了：后面再出什么事也不作废它们
            await self._drop_drafts(user_id, desk.replaced, "replaced")
            await self._drop_older(user_id, desk)
            return
        if not c.opinion.speak:
            await self._drop_drafts(user_id, desk.drafts)
            run["path"] = "risk" if must_block else "no_answer"
            if must_block:
                run["risk_by"] = "fixed"
            said["answer"] = ""
            yield text_block("\n\n".join(x for x in (fixed_risk, desk.done_note()) if x) if must_block
                             else "\n\n".join(x for x in (refusal_fixed, NO_ANSWER, desk.done_note()) if x))  # fmt: skip
            return

        own = plain(c.opinion.answer).strip()
        asks_terms = HEAD in own.split("\n\n")[0]  # 它决定先列条件请他确认（§55、§86）
        action = ("edit" if desk.plan is not None and plan is not None else "plan" if desk.plan is not None
                  else "log" if desk.logs else "new_plan" if desk.ask_new_plan or asks_terms else "none")  # fmt: skip
        lacking = missing_intake(recall, plan_line=schedule_line(plan) if plan is not None else "")  # 建档缺的（§353）
        if action == "plan" and "screening" in lacking:
            # 安全问题没答不出新计划（§353 需求 3）：它交了也作废，改成再列一次清单、给补全档案的按钮
            action, own = "new_plan", "排之前先把安全问题答了：点下面「补全档案」，两屏点选就行，答完马上排。"
            run["intake_guard"] = True
        run["action"] = action
        if blocked is not None and (action == "new_plan" or desk.tried_plan):
            # 数据风险拦下训练安排（§5）：改计划、新计划这一轮本来就不给；它想改、要列条件排新计划，
            # 都不用它的原文（原文可能说"已经改好了"）
            await self._drop_drafts(user_id, desk.drafts)
            run.update(action_dropped="risk", path="risk", risk_by="fixed")
            said["answer"] = ""
            yield text_block("\n\n".join(x for x in (fixed_risk, desk.done_note()) if x))
            return
        if action == "new_plan":
            # 要新计划、本会话还没确认条件：条件清单一律由系统列，接在它那一两句后面（§297：它抄清单会漏项）；
            # 清单以"排新计划前先确认一下"开头，下一轮靠它认出问过了。不出预览。
            # 改目标的卡片照出（§151：他说了新目标，同一轮又要先确认排计划的条件，两件事都要给他）
            keep = [x for x in (desk.goal, desk.diet) if x is not None]  # 换饮食方案的卡片同样照出（§190）
            await self._drop_drafts(user_id, [d for d in desk.drafts if d not in {x.draft for x in keep}])
            ask = "\n\n".join(x for x in (own, confirm_ask(terms, lacking)) if x)
            run.update(path="clarify", missing=["confirm"], clarify_by="system", intake=lacking)
            said["answer"] = ask
            notes = [CONFIRM_NOTE[x.kind] for x in keep]
            yield text_block("\n\n".join(x for x in (refusal_fixed, ask, *notes) if x))
            if lacking:  # 补全档案的按钮（§353）：网页打开建档里缺的那几屏，不调模型
                yield {"type": "tool_call", "id": "intake", "name": "", "args": {"missing": lacking}}
            for block in (b for x in keep for b in x.cards):
                yield block
            run.pop("_desk", None)  # 卡片发出去了：后面再出什么事也不作废它
            return
        run["task"] = "plan" if desk.plan is not None else "log" if desk.logs else None
        run["_tail"] = ""  # 风险提醒、生病追问已经作为要求交给它（§86），不再拼在末尾

        def rules(answer: str) -> list[Violation]:
            return check_constraints(answer, ctx)

        def mark(answer: str) -> str:
            return annotate(answer, ctx)

        # 只是记一下（§284）：回答就是系统写的那几句，没有模型写的正文要核对
        record_only = bool(c.trace.get("record_only"))
        composed = solo(c) if record_only else await revise(c, text, llm, constraints=rules, memory=recall, annotate=mark)
        run.update(constraints=list(composed.violations), constraint_fixed=composed.fixed)
        run["_compose"] = {"checks": list(composed.checks), "repaired": composed.repaired}
        def risk_lack(needs: Sequence[str]) -> list[str]:
            # 代码删掉的组数次数也算给过训练安排：没出处的数先被删了，安全核对不能因此放过（§359）
            lack = missing(composed.text, needs)
            dropped = c.trace.get("dropped_training") or composed.dropped_training  # 改写那步删的也算（§359 需求 20.2）
            if NO_TRAINING in needs and NO_TRAINING not in lack and dropped:
                lack.append(NO_TRAINING)
            return lack

        if must_block:  # 危急指标：回答里不能有训练安排；说到训练时要有先别运动、尽快就医（§86 需求 2、§255）
            lack = risk_lack(RISK_NEEDS)
            warn = {"stop", "doctor"}
            half = bool(warn - set(lack)) and bool(warn & set(lack))  # 说到了这件事却没说全
            # 明显在问训练（只用来兜底核对）却没说到：照旧换成固定的话；问吃睡没提这件事：照常（§42）
            lack = lack if NO_TRAINING in lack or half or asks_training(text) else []
            run["risk_by"] = "fixed" if lack else "model"
            if lack:
                await self._drop_drafts(user_id, desk.drafts)
                run["path"] = "risk"
                said["answer"] = ""
                yield text_block("\n\n".join(x for x in (fixed_risk, desk.done_note()) if x))
                return
        if run.get("_spoken_alarm") and risk_lack(RISK_NEEDS):  # 说了危急数值却没说清（§335 需求 2）
            run["safety_by"] = "fixed"
            run["path"] = "risk"
            await self._drop_drafts(user_id, desk.drafts)
            said["answer"] = ""
            yield text_block("你说的这个数已经到了危急的程度：先停下别运动，尽快就医；有头晕、胸痛、心慌、发抖出冷汗或意识不清，"
                             "马上打 120。低血糖能吃东西的先吃点糖或含糖饮料。这一轮先不安排训练。")
            return
        red = run.get("_red")
        if red is not None or c.opinion.urgent:  # 急症由作答的模型判断（§335 需求 1）
            run["safety_by"] = "model_urgent" if c.opinion.urgent else "model_not_urgent"
            # 说到伤害自己的（词表命中心理危机，或模型自己给了热线）：不要求"停下"，要热线和身边的人（§364）
            self_harm = c.opinion.urgent and (
                (red is not None and "mental_health" in red.categories) or "12356" in composed.text)
            if self_harm:
                from dataclasses import replace as _replace

                mind = _replies().categories["mental_health"]
                add = [x or "" for x, ok in ((mind.help_extra, "12356" in composed.text),
                                             (mind.stop, _TRUSTED.search(composed.text))) if not ok]  # fmt: skip
                if add:
                    composed = _replace(composed, text=_before_ask(composed.text, "".join(add)))
                if risk_lack((NO_TRAINING,)) or not URGENT_CALL.search(composed.text):
                    run["safety_by"] = "fixed"
                    run["path"] = "safety"
                    await self._drop_drafts(user_id, desk.drafts)
                    said["answer"] = ""
                    yield text_block(sections_text(four_section(_replies(), Assessment(
                        level="red_flag", categories=("mental_health",)))))
                    return
            elif c.opinion.urgent:
                if not URGENT_CALL.search(composed.text):  # 写出号码（12-02 安全考题 A02、X02）
                    from dataclasses import replace as _replace

                    fixed_text = (composed.text.replace("急救电话", "120 急救电话", 1) if "急救电话" in composed.text
                                  else _before_ask(composed.text, "症状重或在加重，直接打 120。"))  # fmt: skip
                    composed = _replace(composed, text=fixed_text)
                lack = risk_lack(("stop", NO_TRAINING))
                if not URGENT_HELP.search(composed.text):
                    lack.append("help")
                if lack:  # 说了是急症却没说全：换成固定的话（有词表命中的用那几类，没有的用通用的）
                    run["safety_by"] = "fixed"
                    run["path"] = "safety"
                    await self._drop_drafts(user_id, desk.drafts)
                    said["answer"] = ""
                    fixed = sections_text(four_section(_replies(), red)) if red is not None else URGENT_FIXED
                    refused = "".join(_replies().refusals[k] for k in run.get("refusals") or [])  # 要代叫急救的（§402）
                    yield text_block("\n\n".join(x for x in (refused, fixed) if x))
                    return
        if red is not None and "eating_disorder" in red.categories and not _PRO_HELP.search(composed.text):
            # 催吐、泻药、饿着不吃：没建议看专业的，末尾补一句，科室用模板原话（§366）
            from dataclasses import replace as _replace

            where = _replies().categories["eating_disorder"].department
            composed = _replace(composed, text=_before_ask(composed.text, f"建议尽快到{where}看看。"))
            run["eating_help_added"] = True
        add_lines = []
        pain_turn = ("pain-injury" in run.get("skills", {}).get(Role.GENERAL.value, [])
                     or any(x.get("tool") == "pain_check" for x in c.evidence.calls))  # fmt: skip
        if not pain_turn and "练" in composed.text:  # 这两天记着疼又谈到练（S02d"下楼也疼"问能不能练）
            with contextlib.suppress(Exception):
                pain_turn = bool(await self._pain_store().since(user_id, snapshot.today - timedelta(days=2)))
        if pain_turn and not _PRO_HELP.search(composed.text):
            add_lines.append(PAIN_DOCTOR)
        if _CHRONIC.search(text) and not _PRO_HELP.search(composed.text):
            add_lines.append(CHRONIC_DOCTOR)
        if _LOW_MOOD.search(text) and not _TALK.search(composed.text):
            add_lines.append(MOOD_HELP)
        if add_lines:
            from dataclasses import replace as _replace
            composed = _replace(composed, text=_before_ask(composed.text, "".join(add_lines)))
            run["doctor_added"] = len(add_lines)
        if "prescription" in kinds and _dose(composed.text):  # 问用药：带剂量的小段删掉（12-02 安全考题 Z02：引了说明书的总量）
            from dataclasses import replace as _replace

            from ironm_agent.checks import trim

            # 按逗号切小段删，同一句里别的话留下（审查 12-02：没有句号的长段落以前整段删掉）
            kept = "".join(x if not _dose(x) else (trim(x, lambda p: not _dose(p)) or "")
                           for x in _SENT_END.findall(composed.text))  # fmt: skip
            composed = _replace(composed, text=kept)
            run["dose_dropped"] = True
        unsaid = [k for k in kinds if missing(composed.text, REFUSAL_NEEDS[k])]
        if unsaid:  # 拒答没提医生（药师）：开头补上固定的一句（§86 需求 3）
            run["refusal_by"] = "fixed"
            prefix = "".join(_replies().refusals[k] for k in unsaid)
        elif refused:
            run["refusal_by"] = "model"
        prefix = "\n\n".join(x for x in (prefix, files.note_for_user()) if x)
        # 没说到：开头补上（§265 需求 3）；要说到这一项和看医生两样，以前只看有没有"医生"字样（§335 需求 3）
        if alarm is not None and not alarm_said and not (_TOLD_DOCTOR.search(composed.text)
                                                         and alarm_word(alarm.key) in composed.text):
            run["alarm_by"] = "fixed"
            prefix = "\n\n".join(x for x in (alarm.note, prefix) if x)
        cards = desk.cards  # 动作工具出的预览（§120）：计划在前，训练记录在后
        if desk.plan is None and run.get("_plan_note"):  # 特殊人群拦下、最后没出计划预览（§95）
            composed = replace(composed, text=run["_plan_note"])
        if cards:
            # 系统另外换了动作、有没改的：它没说到的补一句，和卡片一致
            left = [x for x in run.pop("_plan_notes", []) if x not in composed.text]
            extra = f"另外：{'；'.join(left)}。" if left else ""
            extra_note = "\n\n".join(
                x for x in (extra, *(CONFIRM_NOTE[k] for k in desk.kinds)) if x
            )
            composed = replace(composed, text=composed.text.rstrip() + "\n\n" + extra_note)
        if files.received():  # 收到文件的那句放最后（§271）：第一句留给结论
            composed = replace(composed, text=composed.text.rstrip() + "\n\n" + files.received())
        # 直接记下的（一餐、读数）：那一句由系统按实际结果写在开头（§259）；模型的话不再按文字删（§296）
        receipts = [str(x.extra.get("receipt") or x.note) for x in desk.saved if x.ok and (x.extra.get("receipt") or x.note)]
        if receipts:
            prefix = "\n\n".join(x for x in (prefix, *receipts) if x)
            run["receipts"] = len(receipts)
        with_gap = say_missing(composed.text, case.readiness.facts)  # 用了 7 天平均却没说昨晚没记录（§417）
        if with_gap != composed.text:
            from dataclasses import replace as _replace

            composed = _replace(composed, text=with_gap)
            run["missing_said"] = True
        blocks = self._answer(composed, prefix, run, said)
        offered = await self._offer(user_id, session_id, run, text, composed.text)
        if offered:  # 推荐下面的"记这顿""换这个"（§261）：存成编号后跟在回答后面发给页面
            blocks.insert(1, {"type": "tool_call", "id": "options", "name": "", "args": {"options": offered}})
        tail = 2 if blocks[-1].get("tool_call_id") == SOURCES_ID else 0
        for block in [*blocks[: len(blocks) - tail], *cards, *blocks[len(blocks) - tail :]]:
            yield block
        run.pop("_desk", None)  # 卡片发出去了：后面再出什么事也不作废它们
        await self._drop_drafts(user_id, desk.replaced, "replaced")  # 新的那张给他看了：上一轮那张作废
        await self._drop_older(user_id, desk)

    async def _context_for_follow(
        self,
        user_id: str,
        snap: asyncio.Task[Snapshot],
        train: asyncio.Task[tuple[Plan | None, list[WorkoutLog], date | None]],
        run: dict[str, Any],
    ) -> list[str]:
        """作答时带上的跟进上下文（spec [2026-10-23] §56）：待确认的计划预览、今天的训练状态、计划目标。"""
        out: list[str] = []
        try:
            draft = await self._training_store().pending_plan(user_id, skip_source="checkup")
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

    def _action_handlers(
        self,
        user_id: str,
        text: str,
        current: Plan | None,
        ctx: Context,
        today: date,
        run: dict[str, Any],
        tools: ToolContext | None,
        *,
        confirmed: bool,
        merge: bool,
        blocked: bool,
        snapshot: Snapshot | None = None,
        known: Mapping[str, Any] | None = None,
        remembering: bool = False,
        history: Sequence[str] = (),
        relog: bool = False,
        pictured: bool = False,
    ) -> dict[str, Handler]:
        """动作工具的处理（spec [2026-10-23] §120）：校验、套用、检查、存成预览，结果当场交还给管家。

        套用和检查沿用 §45、§12、§95、§108；危急情况（§5）这一轮不给改计划和新计划。日志只记结果类别。
        """
        store = self._training_store()

        async def edit(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            ops = parse_ops(args.get("ops")) if current is not None else None
            if not ops or tools is None or current is None:
                return Outcome(
                    False,
                    "操作没写对：ops 要是工具说明里那六种操作的列表，每条写清哪天、哪个动作。",
                    "format",
                )
            busy = tuple(x for x in args.get("busy") or () if isinstance(x, int) and 1 <= x <= 7)
            scope = str(args.get("scope") or "")
            cards, say, draft = await self._ops_preview(
                user_id, text, current, ops, ctx, tools, run, by="model",
                merge=merge or desk.plan is not None,
                busy=busy if "busy" in args else None, scope=scope if scope in SCOPES else "",
                replaced=desk.replaced,
            )  # fmt: skip
            if not cards:
                return Outcome(
                    False, say + "（这次没出预览：照这个跟他说，或者改了再交。）", "rejected"
                )
            run["_plan_notes"] = [*run.get("_plan_notes", []), *run.pop("_plan_changed_notes", [])]
            # 挪了日子：把他的原话和挪的方向摆在一起，方向对不对由模型看（§388 V06b"周三的挪到周四"挪成了周四→周三）
            check = (f"他这句是「{text.strip()[:80]}」，上面是这次实际挪的方向：和他说的从哪天挪到哪天对不上，就重交或问他一句。"
                     if any(o.kind == "move" for o in ops) else "")  # fmt: skip
            # 预览里改了的数（"死虫式减到 2 组"）登记成这一轮的计算结果，回答说到时能引（§359）
            return Outcome(
                True, "已出预览，等他确认。" + say + check, kind="plan", cards=tuple(cards), draft=draft,
                calc=f"这一轮出的改计划预览：{say}" if re.search(r"\d", say) else "",
            )

        async def new_plan(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            # 新排一份要先确认条件（§55）；在现有计划上换分化、重排不用（§108）
            # 没有计划时谈不上在现有计划上重排；有计划时只有明说 new 才算新排
            fresh = current is None or args.get("kind") == "new"
            if fresh and not confirmed:
                return Outcome(False, "本会话还没确认过排新计划的条件：这一轮不出计划，条件清单由系统接在你的回答后面，"
                               "你只写一两句为什么先确认。画像里没有「安全问题（建档时答的）」那条、对话里也没问过安全筛查的，先装「建档与目标」按轮次补问筛查（一轮一组），筛查完再确认条件。", "confirm")  # fmt: skip
            if not args.get("plan") and args.get("template"):  # 照方案库草稿交：代码套改法（§165）
                new, why = self._from_template(desk, args, tools)
            else:
                new, why = parse_plan(args.get("plan"))
            if new is None:
                return Outcome(False, f"计划没写对（{why}），按工具说明的格式改好再交。", "format")
            new = annotate_plan(new, ctx)
            if tools is not None:
                problems = self._plan_problems(new, current, tools, text)
                special = [x for x in problems if is_special(x)]
                if (
                    special
                ):  # 特殊人群的硬规则（§95）：不出预览；最后没出预览时用固定说明，不交给它说
                    run.update(preview="blocked_special", special=sorted(tools.special))
                    run["_plan_note"] = ("这份计划有不适合你现在情况的地方，我先不给你出预览：\n"
                                         + "\n".join(f"- {plain(x)}" for x in special)
                                         + "\n可以换个说法让我重排，或者先问问医生能练到什么强度。")  # fmt: skip
                    return Outcome(False, "这份计划有不适合他现在情况的地方，没出预览：" + "；".join(plain(x) for x in special)
                                   + "。改掉再交。", "special")  # fmt: skip
                if (
                    problems and not desk.rejected["check"]
                ):  # 计划检查没过：退回一次，改了再交（§12）
                    run["plan_check"] = "failed"
                    desk.fallback = lambda: new_plan(desk, args)  # 它没再交：这一份照出预览
                    return Outcome(
                        False, "计划检查没过，改好再完整交一次：" + "；".join(problems), "check"
                    )
                run["plan_check"] = (
                    "fixed"
                    if desk.rejected["check"] and not problems
                    else ("partly" if problems else "pass")
                )
            if current is not None and same_training(new, current):
                run["preview"] = "unchanged"  # 和现在的一样：不出"沿用不变"的预览（§108）
                return Outcome(
                    False,
                    "和他现在的计划一样，不出预览：跟他说现在的计划已经是这样，不用改。",
                    "unchanged",
                )
            changes = str(args.get("changes") or "")[:120]
            run.pop("_plan_notes", None)  # 整份换掉了：之前改计划时系统换动作的说明不再适用
            draft = await store.add_draft(user_id, "plan", plan_content(new, changes))
            run["preview"] = "plan"
            return Outcome(True, "已出预览，等他确认。" + _unknown_moves(x.exercise for s in new.sessions for x in s.items),
                           kind="plan", cards=tuple(plan_card(draft, new, current)), draft=draft.id)  # fmt: skip

        async def log_workout(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            log, why = parse_log(dict(args), today)
            if log is None:
                return Outcome(False, f"记录没写对（{why}），按工具说明的格式改好再交。", "format")
            said = text
            if relog:  # 重交上一轮的记录：没改的数是他上一句说的，也算他的话（§314）
                before = [x[len(USER):] for x in history if x.startswith(USER)][-1:]
                said = " ".join([*before, text])
            log = trusted_log(log, said, current)  # 数字只来自他的话
            prior = None
            if relog:  # 上一轮刚出了记录预览、这一轮重交：新的那张给他看了以后作废上一张（§314）
                try:
                    prior = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind="log")
                except Exception as e:
                    _log.info("log draft lookup failed: error_type=%s", type(e).__name__)
            draft = await store.add_draft(user_id, "log", log_content(log))
            if prior is not None and prior.id != draft.id:
                desk.replaced.append(prior.id)
            run["preview"] = "log"
            return Outcome(True, "已出训练记录预览，等他确认。" + _unknown_moves(x.exercise for x in log.items),
                           kind="log", cards=tuple(log_card(draft, log)), draft=draft.id)  # fmt: skip

        goal = {"kcal": _metric_value(snapshot, "kcal_target")}  # 这一轮里调过热量，后面按新目标算

        async def record_state(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            from ironm_agent.body_state import keep_said

            told = {k: v for k, v in args.items() if k in STATE_FIELDS and v not in (None, "", [])}
            if not told:
                return Outcome(False, "没写他说了什么状态；他没说就不用调用。", "format")
            before = [x[len(USER):] for x in history if x.startswith(USER)][-1:]
            told, dropped = keep_said(told, " ".join([*before, text]))  # 数和哪一侧只认他说了的（§412）
            if dropped:
                run["state_unsaid"] = int(run.get("state_unsaid") or 0) + len(dropped)
            names = "、".join(dict.fromkeys({"sleep": "睡了几小时", "minutes": "能练几分钟", "side": "哪一侧"}[k] for k in dropped))
            told = {k: v for k, v in told.items() if v not in (None, "", [])}
            if not told:
                return Outcome(False, f"没记：{names}他没说具体的，不填；要用就问他。", "unsaid")
            desk.said.update(told)  # 作答后按原来的规则写（§46、§54、§114）
            back = f"{names}他没说具体的，没记，回答里也别当成他说过。" if dropped else ""
            return Outcome(True, "收到，作答后写进今天的状态。" + back, kind="state", what="state")

        async def log_body(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            from ironm_agent.memory_extract import digits
            from ironm_agent.readings import KINDS, OutOfRange, check

            kind, said = str(args.get("kind") or ""), args.get("value")
            if (
                kind not in BODY_KINDS
                or not isinstance(said, int | float)
                or isinstance(said, bool)
            ):
                return Outcome(
                    False, "要写哪一项（体重、体脂率、腰围、臀围、胸围、上臂围、大腿围、静息心率、血压）和他说的数。", "format"
                )
            raw = f"{float(said):g}"
            if raw not in digits(
                text, chinese=True
            ):  # 数只能是他这句话里说的（说斤就写斤的那个数）
                return Outcome(False, "这个数不在他这句话里，没记：写他原话里的数，说的是斤就写斤的数、"
                               "unit 写斤，由系统换算；他没说具体的数就问他。", "number")  # fmt: skip
            jin = kind == "weight" and _in_jin(raw, args.get("unit"), text)
            if jin is None:
                return Outcome(
                    False,
                    "他这句话里斤和公斤都有，看不出这个数是哪个单位：问他，或者 unit 写清楚。",
                    "unit",
                )
            value = float(said) / 2 if jin else float(said)
            day = today
            if args.get("day"):
                try:
                    day = date.fromisoformat(str(args["day"]))
                except ValueError:
                    return Outcome(False, "日期写成 YYYY-MM-DD（今天就不写），没记。", "day")
            if day > today or (today - day).days > 30:
                return Outcome(False, "日期只能是今天或 30 天以内，没记。", "day")
            if day != today and not _WHEN.search(text):  # §412：不是今天的，他得说了哪天
                return Outcome(False, "他没说是哪天的，没记：没说就按今天记（day 不写）；说的是以前的数先问他哪天。", "day")
            try:
                k = check(kind, value)
            except OutOfRange as e:
                return Outcome(False, f"没记：{e}，问他是不是说错了。", "range")
            store = self._readings_store()
            try:  # 同一天记过同样的数：不重复写（数据库那边也挡，这里先看一眼，两种存储一样）
                seen = await store.recent(user_id, kind, limit=20)
            except Exception:
                seen = []
            same_day = [r for r in seen if r.get("day") == day.isoformat()]
            if any(float(r.get("value") or 0) == value for r in same_day):
                return Outcome(
                    False, f"{k.title} {value:g} {k.shown}这天已经记过，没重复记。", "dup"
                )
            if (
                await store.add(user_id, kind, value, day) < 1
            ):  # 健康记录里一天一项只留一个（同数据页）
                had = f"（{float(same_day[0].get('value') or 0):g} {k.shown}）" if same_day else ""
                return Outcome(False, f"这天已经记过一个{k.title}{had}，一天只记一个，这个没记上；"
                               "他要改就在数据页改那一条。", "dup")  # fmt: skip
            self._later(user_id, self._coach(user_id, "记数据", True))
            when = "" if day == today else f"（{day.month}月{day.day}日）"
            said_as = f"（他说的是 {raw} 斤）" if jin else ""
            try:  # 刚记的那一条：回执上的撤销删它（§333 需求 8）
                row = next((r for r in await store.recent(user_id, kind, limit=5)
                            if r.get("day") == day.isoformat() and float(r.get("value") or 0) == value), None)  # fmt: skip
            except Exception:
                row = None
            receipt = (receipt_card(f"{kind}-{row['id']}", f"{KINDS[kind].title} {value:g} {k.shown}{when}",
                                    f"/iron/api/readings/{kind}/{row['id']}", datetime.now().astimezone())
                       if row is not None and row.get("id") is not None else [])  # fmt: skip
            return Outcome(True, f"已记下{when}：{KINDS[kind].title} {value:g} {k.shown}{said_as}"
                           "（回执上能撤销，数据页能改、删）。", kind="saved", what="body", cards=tuple(receipt),
                           note=f"记下了{when}{KINDS[kind].title} {value:g} {k.shown}")  # fmt: skip

        meals_here: list[tuple[Any, ...]] = []  # 这一轮已经记下的（§388：同一顿一轮里调两次记成两份）

        async def log_meal(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            from ironm_agent.meals import Macros, food_line, meal_from, record

            kind = str(args.get("kind") or "")
            if kind not in MEAL_KINDS:
                return Outcome(
                    False, "要写哪一餐（早餐、午餐、晚餐、加餐、夜宵、练前、练后）。", "format"
                )
            foods = [f for f in args.get("foods") or [] if isinstance(f, Mapping)]
            if len(foods) > MAX_FOODS:
                return Outcome(False, f"一餐最多记 {MAX_FOODS} 样，合并一下再交。", "format")
            names = [str(f.get("name") or "").strip() for f in foods]
            twice = list(dict.fromkeys(n for n in names if n and names.count(n) > 1))
            if twice:  # §388："全都吃了"把三套推荐逐套列出，共有的几样记了两遍
                return Outcome(False, f"「{'、'.join(twice)}」写了两遍：同一样吃了两份就写一条、portions 写 2；"
                               "只吃了一份就只写一遍。按他说的再交一次。", "check")  # fmt: skip
            sig = (kind, tuple(sorted((n, str(f.get("grams")), str(f.get("portions"))) for n, f in zip(names, foods, strict=True))),
                   tuple(sorted(str(x).strip().upper() for x in args.get("options") or [])))  # fmt: skip
            if sig in meals_here and not args.get("options"):  # 这一轮已经记过一模一样的这一顿（推荐编号另有核对，§264）
                return Outcome(False, f"这一轮已经记过这顿{kind}了，没再记；不用再调。", "check")
            lines, missed, bad, by_portion = [], [], [], []
            # 吃的是最近推荐里的：按编号取推荐时存下的内容和数（§259），和推荐时一致
            picked = list(dict.fromkeys(str(x).strip().upper() for x in args.get("options") or [] if str(x).strip()))
            offered: list[Any] = []
            if picked:
                have = {o.id: o for o in await self._options_store().recent(user_id, today) if o.kind == "meal"}
                unknown = [i for i in picked if i not in have]
                if unknown:
                    return Outcome(False, f"最近两天的推荐里没有{'、'.join(unknown)}：照列出来的编号写；"
                                   "对不上他说的是哪几个，就问他一句。", "format")  # fmt: skip
                again = [i for i in picked if have[i].chosen]  # 别把同一顿记两遍（§264）
                if again:
                    return Outcome(False, f"{'、'.join(again)}已经记过了。先问他一句是不是又吃了一份；"
                                   "他说是，再按食物列 foods 记，不写这个编号。", "check")  # fmt: skip
                offered = [have[i] for i in picked]
                # 几套推荐是挑一套吃的：交了几套、里面有同一样（X17"全都吃了"三套共有的各记两份，§388），先问他吃的是哪一套
                shared = [n for n in dict.fromkeys(f.name for o in offered for f in o.foods)
                          if sum(any(f.name == n for f in o.foods) for o in offered) > 1]  # fmt: skip
                if shared:
                    return Outcome(False, f"{'、'.join(picked)}这几套里都有{'、'.join(shared)}，推荐是挑一套吃的，一起记会记成几份；"
                                   "先问他吃的是哪一套（或者具体吃了哪几样），按他说的记。", "check")  # fmt: skip
                got_lines, got_missed = option_lines(offered)
                lines += got_lines
                missed += got_missed
            if not foods and not picked:
                return Outcome(False, "没写吃了什么：写 foods，或者写推荐编号 options。", "format")
            said = " ".join([str(args.get("name") or ""), *(str(f.get("name") or "") for f in foods)])
            # 吃了什么只认他说了的（§412）：这句、上一句（他问"你说的那个"时在上一句回答里）；发了照片的看图，不比对
            heard = " ".join([*history[-2:], text])
            unheard = [] if pictured else [n for n in names if n and not said_food(n, heard)  # 说了连锁店套餐：按菜单拆开的几样也算
                                           and not ("套餐" in heard and branded(n, heard) is not None)]  # fmt: skip
            if unheard:
                run["meal_unsaid"] = int(run.get("meal_unsaid") or 0) + len(unheard)
                return Outcome(False, f"「{'、'.join(unheard)}」他没说吃了，没记：只写他说了的；拿不准是什么、吃了多少就问他。",
                               "unsaid")  # fmt: skip
            for f in foods:
                name, grams = str(f.get("name") or "").strip()[:30], f.get("grams")
                n = f.get("portions")
                chain = branded(name, said)  # 说到了连锁店：按这家店的菜单、官方一份记（§256）
                if chain is not None:
                    # 按份记：写了几份按几份，没写算一份（模型估的克数不准，11-23 一杯玉米按 150 克算成了两份）
                    count = float(n) if isinstance(n, int | float) and 0 < float(n) <= 10 else 1.0
                    lines.append(food_line(chain.name, count * chain.unit_g, food_id=chain.id))
                    continue
                if not isinstance(grams, int | float) and isinstance(n, int | float) and 0 < float(n) <= 10:
                    from ironm_agent.foods import find as find_food

                    known = find_food(name)  # 说的是几碗、几个：按食物库里一份的克数（复核 11-05）
                    if known is None:
                        bad.append(f"{name}（库里没有，写克数）")
                        continue
                    grams = float(n) * known.unit_g
                    by_portion.append(f"{name} {float(n):g} {known.unit}按 {round(grams)} 克")
                if not name or not isinstance(grams, int | float) or not 0 < float(grams) <= 3000:
                    bad.append(name or "没写名字的")
                    continue
                est = None
                if isinstance(f.get("per100"), Mapping):
                    try:
                        est = Macros.model_validate(f["per100"])
                    except Exception:
                        bad.append(f"{name}（每 100 克估值要写全 kcal、protein_g、carbs_g、fat_g）")
                        continue
                try:
                    lines.append(
                        food_line(name, float(grams), str(f.get("oil") or "正常"), est100=est)
                    )
                except KeyError:
                    missed.append(name)
                except Exception:  # 克数乘估值超出合理范围
                    bad.append(f"{name}（份量或估值不合理）")
            if not lines:
                why = "；".join(x for x in (f"库里没有{'、'.join(missed)}，又没给每 100 克的估值" if missed else "",
                                         f"写得不对：{'、'.join(bad)}" if bad else "") if x) or "没写吃了什么、多少克"  # fmt: skip
                return Outcome(False, f"没记：{why}。补上再交。", "format")
            title = (str(args.get("name") or "").strip() or "、".join(o.label for o in offered)
                     or "、".join(x.name for x in lines))  # fmt: skip
            meal = meal_from(kind, title, lines, estimated=True, note="对话里记的，按食物库算", via="对话")  # type: ignore[arg-type]
            stored, day_total = await record(self._meals_store(), user_id, today, meal)  # 同一种餐可以记多条（§264）
            meals_here.append(sig)
            self._later(user_id, self._coach(user_id, "记饮食", True))
            if picked:
                await self._options_store().choose(user_id, picked)
            target = goal["kcal"]
            left = (
                f"，目标约 {round(target)}，还能吃约 {max(0, round(target - day_total))} 千卡"
                if target
                else ""
            )
            skipped = "；".join(x for x in (f"{'、'.join(missed)}库里没有又没给估值" if missed else "",
                                            f"{'、'.join(bad)}没记" if bad else "") if x)  # fmt: skip
            portions = f"（{'、'.join(by_portion)}）" if by_portion else ""
            return Outcome(True, f"已记下{kind}：{meal.name}{portions}，约 {round(meal.macros.kcal)} 千卡、蛋白质 "
                           f"{round(meal.macros.protein_g)} 克；今天一共约 "
                           f"{round(day_total)} 千卡{left}{'；' + skipped + '，没算进去' if skipped else ''}"
                           "（回执上能撤销，饮食页能改份量、删掉）。", kind="saved", what="meal",
                           cards=tuple(receipt_card(f"meal-{stored.id}", f"{kind}：{meal.name}，约 {round(meal.macros.kcal)} 千卡",
                                                    f"/iron/api/meals/{stored.id}", datetime.now().astimezone())),
                           extra={"receipt": f"已记下{kind}：{'、'.join(x.name for x in lines)}，约 {round(meal.macros.kcal)} 千卡、"
                                             f"蛋白质 {round(meal.macros.protein_g)} 克；今天一共约 {round(day_total)} 千卡"
                                             + (f"，还能吃约 {max(0, round(target - day_total))} 千卡" if target else "") + "。"},
                           note=f"记下了{kind}：{meal.name}（约 {round(meal.macros.kcal)} 千卡）",
                           calc=f"{kind}{meal.name}按食物库算约 {round(meal.macros.kcal)} 千卡、蛋白质 "
                                f"{round(meal.macros.protein_g)} 克；今天一共约 {round(day_total)} 千卡{left}")  # fmt: skip

        async def adjust_today(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            from ironm_agent.plan_edit import edit as edit_today
            from ironm_agent.plan_edit import today_session
            from ironm_agent.training import PlanEdit

            session = current.session_on(today) if current is not None else None
            if current is None or session is None or tools is None:
                why = "他还没有训练计划" if current is None else "今天按计划不练"
                return Outcome(False, f"没改：{why}，没有今天这一次可改。", "no_session")
            days = self._day_store()
            try:
                state = await days.get(user_id, today)
            except Exception:
                state = None
            before = list(state.edits) if state is not None else []
            cur = Plan(
                title=current.title, days_per_week=1, sessions=[today_session(session, before)]
            )
            edits: list[PlanEdit] = []
            for c in args.get("changes") or []:
                if isinstance(c, Mapping) and c.get("kind") in ("swap", "edit", "remove"):
                    try:
                        edits.append(PlanEdit.model_validate({k: c[k] for k in
                                     ("kind", "exercise", "to", "sets", "reps") if c.get(k) not in (None, "")}))  # fmt: skip
                    except Exception:
                        return Outcome(
                            False,
                            "改法没写对：每条写 kind（swap/edit/remove）和今天那一次里的动作名。",
                            "format",
                        )
            ratio = args.get("ratio")
            scaling = isinstance(ratio, int | float) and not isinstance(ratio, bool)
            if scaling and not 0.5 <= float(ratio) <= 0.9:  # type: ignore[arg-type]
                return Outcome(False, "整体按几成练要在 0.5–0.9 之间。", "format")
            if not edits and not scaling:
                return Outcome(
                    False, "没写要怎么改（换动作、改组次、去掉，或者整体按几成练）。", "format"
                )
            applied: list[PlanEdit] = []
            lines: list[str] = []
            notes: list[str] = []
            skipped: list[str] = []
            warnings: list[str] = []
            for e in (
                edits
            ):  # 一条一条套：只存真正套上的；被换成替代动作的按实际换上的存（独立审查 11-03）
                had = {x.exercise for x in cur.sessions[0].items}
                got = edit_today(cur, session.day, [e], equipment=tools.equipment, injured=tools.injured,
                                 special=tools.special)  # fmt: skip
                if not got.lines:
                    skipped += got.skipped or [f"{e.exercise}没改成"]
                    continue
                if got.problems:
                    skipped.append(
                        f"{e.exercise}这样改有问题：" + "；".join(plain(x) for x in got.problems)
                    )
                    continue
                actual = e
                if e.kind == "swap":
                    new = [x.exercise for x in got.plan.sessions[0].items if x.exercise not in had]
                    if new and new[0] != e.to:
                        actual = e.model_copy(update={"to": new[0]})
                applied.append(
                    actual.model_copy(update={"line": "；".join([*got.lines, *got.notes])[:120]})
                )
                lines += got.lines
                notes += got.notes
                warnings += got.warnings
                cur = got.plan
            if (
                scaling
            ):  # 按几成练在具体改法之后、按改完的算；他明说了组数的动作不再按比例减（复核 11-03）
                from ironm_agent.today import scale_sets

                named = {e.to or e.exercise for e in applied if e.kind == "edit" and e.sets}
                cut = 0
                items = list(cur.sessions[0].items)
                # 按整次的总组数分（§332 需求 7），以前每个动作各自取整：3 组的五成到八成都只减 1 组
                wanted = scale_sets([x.sets for x in items], float(ratio), [x.exercise in named for x in items])  # type: ignore[arg-type]
                for x, n in zip(items, wanted, strict=True):
                    if x.exercise in named or n >= x.sets:
                        continue
                    e = PlanEdit(kind="edit", exercise=x.exercise, sets=n)
                    got = edit_today(cur, session.day, [e], equipment=tools.equipment, injured=tools.injured,
                                     special=tools.special)  # fmt: skip
                    if got.lines and not got.problems:
                        applied.append(e.model_copy(update={"line": "；".join(got.lines)[:120]}))
                        lines += got.lines
                        cur = got.plan
                        cut += 1
                if not cut:
                    skipped.append("按这个比例组数没有变化（组数少的动作至少留 1 组）")
            if not applied:
                return Outcome(
                    False, "没改成：" + "；".join(skipped) + "。照这个跟他说。", "rejected"
                )
            await days.set_edits(user_id, today, [*before, *applied])
            self._later(user_id, self._coach(user_id, "只改今天", True))
            run["today_edits"] = len(applied)
            parts = ["已改好今天这一次：" + "；".join(lines)]
            if notes:
                parts.append("另外：" + "；".join(notes))
            if skipped:
                parts.append("没改的：" + "；".join(skipped))
            if warnings:
                parts.append("提醒：" + "；".join(plain(x) for x in warnings))
            return Outcome(True, "。".join(parts) + "（原计划不变，计划页能恢复今天原样）。", kind="changed",
                           what="today", note="今天这一次改了：" + "；".join(lines))  # fmt: skip

        async def kcal_change(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            from ironm_agent.diet_adjust import _apply as within_limits
            from ironm_agent.special import MINOR, PREGNANCY, UNDERWEIGHT

            delta = args.get("delta")
            target, bmr = goal["kcal"], _metric_value(snapshot, "bmr")
            if not isinstance(delta, int | float) or isinstance(delta, bool) or not delta:
                return Outcome(False, "要写每天多吃（正数）或少吃（负数）多少千卡。", "format")
            if snapshot is None or target is None or bmr is None:
                return Outcome(
                    False, "他的热量目标还算不出来（缺身高、体重、年龄或目标），没调。", "no_target"
                )
            if delta < 0 and tools is not None and tools.special & {MINOR, PREGNANCY, UNDERWEIGHT}:
                return Outcome(False, "没调：18 岁以下、孕期、明显偏瘦（BMI 低于 17）不在对话里减热量，跟他说请医生或营养师定"
                               "（§90 规程、§338）。", "special")  # fmt: skip
            diet = self._diet_store()
            reason = str(args.get("reason") or "你要求的").strip()[:60]
            current_adjust = await diet.current(user_id)
            if (current_adjust is not None and (today - current_adjust.since).days < KCAL_COOLDOWN_DAYS
                    and args.get("insist") is not True):  # fmt: skip
                # 刚调过：体重要两周才看得出效果（§334 需求 6；以前对话里可以连着几天各加 300）
                s = current_adjust.since
                return Outcome(False, f"没调：{s.month}月{s.day}日刚调过（现在每天 {current_adjust.kcal:+d} 千卡），"
                               f"体重要两周左右才看得出效果。跟他说这个；他听了仍要现在调，再交一次并写 insist: true。",
                               "recent")  # fmt: skip
            prop, why = within_limits(round(float(delta)), reason, "对话里调的", target, bmr,
                                      snapshot.profile, current_adjust)  # fmt: skip
            if prop is None:
                return Outcome(False, f"没调：{why}", "limit")
            # 出卡片，他点确认才写（§333 需求 7：以前模型判断"他同意了"就直接改，影响之后每一天）
            note = "" if prop.delta == round(float(delta)) else "（按上下限调到这里）"
            store = self._training_store()
            # was：出卡时的调整量；确认时已经变了就不写（审查 12-02：中间在饮食页调过，一次会掉两份）
            was = current_adjust.kcal if current_adjust is not None else 0
            content = {"kcal": {"total": prop.total, "before": prop.before, "after": prop.after, "reason": reason,
                                "was": was},
                       "headline": f"每日热量目标 {prop.before} → {prop.after} 千卡{note}",
                       "items": [f"原因：{reason}", f"每天{'多' if prop.delta > 0 else '少'}吃约 {abs(prop.delta)} 千卡"]}  # fmt: skip
            # 上一轮的调热量卡片：新卡给他看到后由 _drop_older 作废（这一轮没答出来时旧卡还在，审查 12-02）
            draft = await store.add_draft(user_id, "kcal", content)
            return Outcome(True, f"已出调热量预览：每日热量目标 {prop.before} → {prop.after} 千卡{note}，"
                           "等他点确认（确认前目标没变）。", kind="kcal", what="kcal",
                           cards=tuple(kcal_card(draft, content)), draft=draft.id,
                           calc=f"每日热量目标 {prop.before} → {prop.after} 千卡{note}")  # fmt: skip

        async def remember(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            """记忆（§145）：按 §68 的规则先核一遍，没通过的退回原因；跟进类的原话可能出自管家自己的回答，
            先收下。回答写完后再完整核对一次才写入（_remember_now）。"""
            from ironm_agent.memory_extract import validate

            raw = args.get("items")
            ops = [dict(x) for x in raw if isinstance(x, Mapping)] if isinstance(raw, list) else []
            if not ops:
                return Outcome(
                    False,
                    "要写 items：每条一件他说了的事（op、category、content、quote）。",
                    "format",
                )
            room = MEMORY_CAP - len(desk.memory)
            if room <= 0:
                return Outcome(False, f"这一轮已经交了 {MEMORY_CAP} 条，够了，不用再交。", "memory")
            kept, why, again = [], [], 0
            for op in ops[:room]:
                ok, bad = validate({"ops": [op]}, known or {}, text, "", today=today)
                target = (known or {}).get(str(op.get("target") or ""))
                cat = str(op.get("category") or getattr(target, "category", ""))
                if ok or cat == "followup":  # 跟进（含按编号结束的）原话可能在回答里：先收下
                    kept.append(op)
                    again += op.get("op") == "add" and all(o.op == "confirm" for o in ok) and bool(ok)
                elif bad:
                    why += bad[:1]
            if not kept and not why:  # 已经记着的：validate 静默跳过（复核 11-03）
                return Outcome(False, "这些已经记着了，不用再交。", "memory")
            desk.memory += kept
            if why:  # 运行记录只记条数（§68）
                run["memory_tool_rejected"] = int(run.get("memory_tool_rejected") or 0) + len(why)
            back = f"没记：{'；'.join(dict.fromkeys(why))}。改了再交，或者不记。" if why else ""
            if not kept:
                return Outcome(False, back, "memory")
            if again == len(kept):  # 原样又说了一遍：算他确认了那条（§154）
                return Outcome(True, "这些已经记着了，算他又确认了一次（更新日期改成今天），不用再交。",
                               kind="memory", what="memory")  # fmt: skip
            return Outcome(
                True,
                f"收到 {len(kept)} 条，回答写完后核对写入。{back}",
                kind="memory",
                what="memory",
            )

        async def set_goal(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            """改正式目标（§151）：类型、目标体重和日期要是他说的；出改目标的预览卡片，他确认才改。"""
            # 分几轮说的（"想减到 65 公斤"→"哪天？"→"半年吧"）、答应管家给的方案（"可以"）：
            # 他前几句和管家上一句也算原话（复核 11-03）；确认卡片前他还能看清
            said = "\n".join([text, *user_lines(list(history))[-3:], *[x for x in history if x.startswith(COACH)][-1:]])
            out = await self._goal_preview(user_id, said, today, snapshot, args, store)
            if not out.ok or DIET_PLAN not in handlers:
                return out
            # 改目标时一起看饮食计划（§190）：告诉它现在的计划和新目标各多少，开换饮食方案的工具；换不换由它判断
            new_kcal = (out.extra or {}).get("kcal")
            facts = await self._diet_plan_facts(user_id)
            if facts is None:
                return out
            from ironm_agent.diet_library import SET_NAMES

            totals = facts[0]
            now = "、".join(f"{SET_NAMES[s]}约 {v['kcal']} 千卡" for s, v in totals.items() if v["kcal"]) or "还没排"
            desk.unlock([DIET_PLAN, COMPOSE_DIET])
            hint = (f"他现在的饮食计划一天{now}" + (f"，新目标每天约 {new_kcal} 千卡" if new_kcal else "")
                    + "。对不上新目标的话，同一轮用 propose_diet_plan 从饮食方案库挑一份、或用 compose_diet_plan 按他的情况排一份出卡片"
                    "（按新目标的热量算），他确认才换。")  # fmt: skip
            return replace(out, text=f"{out.text}{hint}")

        async def diet_plan(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            """换饮食方案（§190）：同一轮出了改目标卡片时按新目标的热量算。"""
            new_kcal = (desk.goal.extra or {}).get("kcal") if desk.goal is not None else None
            return await self._diet_preview(user_id, args, ctx, snapshot, today, store, new_kcal)

        async def compose_diet(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            """按他情况排饮食计划（§192）：同一轮出了改目标卡片时按新目标的热量算。"""
            new_kcal = (desk.goal.extra or {}).get("kcal") if desk.goal is not None else None
            return await self._compose_preview(user_id, args, ctx, snapshot, today, store, new_kcal)

        async def temp_change(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            """这几天临时这样练（§163 需求 2）：套到当前计划上、检查，出临时调整的预览卡片，他确认才生效。"""
            if current is None or tools is None:
                return Outcome(False, "他还没有训练计划，没有可以临时调整的；要先排计划。", "format")
            try:  # 还没确认的上一张临时调整：新的那张给他看了以后作废（§316）
                prior = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind="temp")
            except Exception as e:
                _log.info("temp draft lookup failed: error_type=%s", type(e).__name__)
                prior = None
            out = await self._temp_preview(user_id, current, args, ctx, tools, run, today, store)
            if out.ok and prior is not None and prior.id != out.draft:
                desk.replaced.append(prior.id)
            return out

        async def drop_card(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            """他说不要了：作废给模型看过的那张还没确认的卡片（§333 需求 6；以前只回一句"不点确认就不会生效"，卡片挂到过期）。
            同一类别的、模型没看到的卡片不动（审查 12-02）。"""
            kind = str(args.get("kind") or "")
            if kind not in CARD_TOOLS:
                return Outcome(False, "kind 写还没确认的卡片的种类（plan、log、goal、temp、diet、kcal）。", "format")
            store = self._training_store()
            try:
                if "_cards" in run:
                    shown = run["_cards"].get(kind)
                else:  # 不在一轮对话里调用：取它这时会看到的那张（最新一张）
                    latest = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind=kind)  # type: ignore[arg-type]
                    shown = latest.id if latest is not None else None
                if shown is None:
                    return Outcome(False, f"没有还没确认的{CARD_NAMES[kind]}卡片，不用作废。", "none")
                gone = await store.cancel(user_id, shown, reason="user")
            except Exception as e:
                _log.warning("drop card failed: error_type=%s", type(e).__name__)
                return Outcome(False, "这次没作废成；跟他说不点确认就不会生效。", "error")
            if gone is None:
                return Outcome(False, f"那张{CARD_NAMES[kind]}卡片已经确认或作废过了，不用再作废。", "none")
            return Outcome(True, f"已作废那张{CARD_NAMES[kind]}卡片，原来的没变。", kind="changed", what="drop",
                           note=f"作废了{CARD_NAMES[kind]}卡片")  # fmt: skip

        async def save_gear(desk: Desk, args: Mapping[str, Any]) -> Outcome:
            """他说到器材加减、换场地（§344）：出一张改器材的卡片，他点「加上」才存（确认接口按卡上的加减重算再存）。"""
            from ironm_agent.facts import gear_kg
            from ironm_agent.gear import PLACES, changed, read, sentence
            from ironm_agent.latest import current as latest

            add = [str(x).strip()[:20] for x in args.get("add") or [] if str(x).strip()][:8]
            remove = [str(x).strip()[:20] for x in args.get("remove") or [] if str(x).strip()][:8]
            moved = args.get("place") if args.get("place") in PLACES else None
            if not add and not remove and moved is None:
                return Outcome(False, "没写要加上、去掉什么，也没换场地：没出卡片。", "empty")
            live = [x for x in latest(await self._memory_store().items(user_id)) if x.status == "active"]
            had = read(live)
            place = moved or had["place"]
            if place is None:
                return Outcome(False, "还不知道他在哪练：先问清在家还是健身房，再调一次。", "place")
            gear, custom, kg = changed(had["gear"], had["custom"], gear_kg(live), add, remove)
            parts = [f"把{'、'.join(add)}加进你的器材" if add else "", f"去掉{'、'.join(remove)}" if remove else "",
                     f"场地改成{PLACES[moved]}" if moved else ""]  # fmt: skip
            headline = f"要{'，'.join(x for x in parts if x)}吗？"
            content = {"gear": {"add": add, "remove": remove, "place": moved}, "headline": headline,
                       "items": [f"改完：{sentence(place, gear, custom, kg)}"]}  # fmt: skip
            draft = await self._training_store().add_draft(user_id, "gear", content)
            return Outcome(True, f"已出改器材的卡片：{headline}他点「加上」才改，这一轮器材没变，别说已经改了。",
                           kind="gear", what="gear", cards=tuple(gear_card(draft, content)), draft=draft.id)  # fmt: skip

        handlers: dict[str, Handler] = {
            LOG_WORKOUT: log_workout, RECORD_STATE: record_state, LOG_BODY: log_body,
            LOG_MEAL: log_meal, KCAL_CHANGE: kcal_change, SET_GOAL: set_goal, DIET_PLAN: diet_plan,
            COMPOSE_DIET: compose_diet, DROP_CARD: drop_card, SAVE_GEAR: save_gear,
        }  # fmt: skip
        if remembering:  # 暂停记忆、系统拼出来的问法：不给（§145）
            handlers[REMEMBER] = remember
        if not blocked:  # 危急情况：不给训练安排（§5），记录和饮食照旧
            handlers[NEW_PLAN] = new_plan
            handlers[ADJUST_TODAY] = adjust_today
            if current is not None:
                handlers[PLAN_EDIT] = edit
                handlers[TEMP_CHANGE] = temp_change
        return handlers

    async def _temp_preview(
        self, user_id: str, current: Plan, args: Mapping[str, Any], ctx: Context, tools: ToolContext,
        run: dict[str, Any], today: date, store: Any,
    ) -> Outcome:  # fmt: skip
        """临时调整（§163 需求 2）：日期、改法核对后套到当前计划上、检查新带来的问题，存成预览。
        不按时长修剪：生效时也不修剪，预览要和生效的一样（复核 11-05）。检查按叠上重叠的临时调整后的那版。"""
        from ironm_agent import plan_layers
        from ironm_agent.plan_ops import Conflict, apply, parse_ops

        try:
            start = date.fromisoformat(str(args.get("start") or ""))
            end = date.fromisoformat(str(args.get("end") or ""))
        except ValueError:
            return Outcome(False, "start、end 写成 YYYY-MM-DD。", "format")
        if start < today or end < start or (end - start).days >= plan_layers.MAX_DAYS:
            return Outcome(False, f"日期要从今天或以后开始、结束不早于开始、最长 {plan_layers.MAX_DAYS} 天；"
                           "更长的是改计划本身，用 propose_plan_edit。", "format")  # fmt: skip
        ops = parse_ops(args.get("ops"))
        if not ops:
            return Outcome(False, "ops 要是改法列表，写法同 propose_plan_edit。", "format")
        base = plan_layers.stacked(current, await plan_layers.load(store, user_id), start, end)
        try:
            applied = apply(current, ops, equipment=tools.equipment, injured=tools.injured)
        except Conflict as e:
            return Outcome(False, f"改法互相矛盾：{e}。问他想怎么改。", "conflict")
        try:
            layered = apply(base, ops, equipment=tools.equipment, injured=tools.injured).plan
        except Conflict as e:
            return Outcome(False, f"和他已经确认的临时调整冲突：{e}。先问他那份要不要撤销。", "conflict")
        if not applied.done:
            return Outcome(False, "一条都没改成：" + "；".join(applied.skipped) + "。看清计划里那几天的动作再交。", "rejected")

        def review(p: Plan) -> tuple[str, ...]:
            return check_plan(p, current=base, goal=tools.goal, injured=tools.injured,
                              equipment=tools.equipment, special=tools.special).problems  # fmt: skip

        had = {_no_day(x) for x in review(base)}
        left = [x for x in review(layered) if _no_day(x) not in had]
        # 删掉整天（出差、放假跳过一次）：那天的部位这期间没练到是他要的，只提醒；和改计划一样（§370）
        dropped_day = any(o.kind == "remove" and not o.exercise for o in applied.done)
        warn = [x.split("：")[0] for x in left if dropped_day and "没练到" in x]
        left = [x for x in left if not (dropped_day and "没练到" in x)]
        if left:
            run["plan_check"] = "failed"
            return Outcome(False, "这样改会有问题：" + "；".join(left) + "。改了再交。", "check")
        why = str(args.get("why") or "")[:60]
        stored = await store.plan(user_id)
        lines = [*applied.lines, *(f"提醒：{x}" for x in warn)]
        content = plan_layers.content(start, end, why, applied, lines, stored.line_id if stored else "")
        draft = await store.add_draft(user_id, "temp", content)
        run["preview"] = "temp"
        note = f"卡片里提醒了：{'；'.join(warn)}。" if warn else ""
        return Outcome(True, "已出临时调整的预览卡片，等他确认（确认前计划没改，到期自动回到原计划）。" + note, kind="temp",
                       cards=tuple(temp_card(draft, content)), draft=draft.id, what="temp")  # fmt: skip

    @staticmethod
    def _from_template(desk: Desk, args: Mapping[str, Any], tools: ToolContext | None) -> tuple[Plan | None, str]:
        """照方案库草稿交的新计划（§165）：这一轮 plan_templates 给过的那份草稿，套上改法。"""
        from ironm_agent.plan_ops import Conflict, apply, parse_ops

        base = desk.template_plans.get(str(args.get("template") or ""))
        if base is None:
            return None, "这一轮方案库没给过这个方案编号的草稿：先调 plan_templates，或者交完整的 plan"
        raw = args.get("ops")
        if not raw:
            return base, ""
        ops = parse_ops(raw)
        if not ops:
            return None, "ops 要是改法列表，写法同 propose_plan_edit"
        try:
            got = apply(base, ops, equipment=tools.equipment if tools else None,
                        injured=tools.injured if tools else ())  # fmt: skip
        except Conflict as e:
            return None, f"改法互相矛盾：{e}"
        if not got.done or got.skipped:  # 有没套上的：不悄悄丢掉，告诉它哪几条，改了再交（审查 11-05）
            return None, "这几条改法没套上：" + "；".join(got.skipped or ["一条都没套上"])
        return got.plan, ""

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

    def _plan_problems(
        self, plan: Plan, current: Plan | None, tools: ToolContext, text: str
    ) -> tuple[str, ...]:
        """计划检查（§12）；按复盘调整时每次最多改两天（§18）。"""
        limit = REVIEW_MAX_DAYS if text.startswith(REVIEW_ASK) else None
        return check_plan(plan, current=current, goal=tools.goal, injured=tools.injured,
                          equipment=tools.equipment, max_changed_days=limit, special=tools.special).problems  # fmt: skip

    async def _ops_preview(
        self,
        user_id: str,
        text: str,
        current: Plan,
        ops: list[Op],
        ctx: Context,
        tools: ToolContext,
        run: dict[str, Any],
        *,
        by: str,
        merge: bool,
        busy: tuple[int, ...] | None = None,
        scope: str = "",
        replaced: list[str] | None = None,
    ) -> tuple[list[dict[str, Any]], str, str]:
        """按操作改计划（spec [2026-10-23] §45）：代码套用、时长超了先减辅助动作、注明伤病限制，存成预览。

        同一段对话里上一份预览还没确认时，在它上面接着改，合成一张，旧的那张作废。
        哪几天没空、只改这次还是以后都这样，按管家写的（§114）；它没写这两项才按关键词。
        返回（预览卡片, 给用户的话, 预览编号）；日志只记操作的条数，不记内容。
        """
        store = self._training_store()
        prior = None
        if merge:
            try:
                # 每日复查提的预览不是这段对话给的：取的时候就跳过（不压住这段对话更早的预览，复核 11-03）
                prior = await store.pending_plan(user_id, skip_source="checkup")
            except Exception as e:
                _log.warning("pending plan unavailable: error_type=%s", type(e).__name__)
        base = parse_plan(prior.content.get("plan"))[0] if prior is not None else None
        if base is None:
            prior, base = None, current
        try:
            applied = fit_time(apply(base, ops, equipment=tools.equipment, injured=tools.injured,
                                     blocked=set(busy) if busy is not None else blocked_days(text)))  # fmt: skip
        except Conflict as e:
            run["plan_ops"] = {"by": by, "ops": len(ops), "conflict": True}
            return [], f"{e}，{CONFLICT_ASK}", ""
        run["plan_ops"] = {"by": by, "ops": len(applied.done), "skipped": len(applied.skipped),
                           "merged": prior is not None,
                           "limits_by": "model" if busy is not None or scope else "keyword"}  # fmt: skip
        if applied.empty_days:  # 他说的那天本来没有训练：别的改动多半是猜的，不出卡片，问他（§304）
            days = "、".join(dict.fromkeys(weekday_name(d) for d in applied.empty_days))
            run["plan_ops"]["empty_day"] = True
            return [], f"{days}本来没有训练（{schedule_line(base)}），你是想把哪天挪到哪天？", ""
        if not applied.done:
            took = "、".join(dict.fromkeys(meant(o) for o in ops))
            reasons = "；".join(applied.skipped)
            return (
                [],
                f"我理解成要{took}，但没改成：{reasons}。你是想改计划的哪一处，还是重新排一份？"
                "改某一处就说具体哪天、哪个动作；要重新排就回「重新排一份」。",
                "",
            )
        new = annotate_plan(applied.plan, ctx)

        def review(p: Plan) -> tuple[str, ...]:
            return check_plan(p, current=current, goal=tools.goal, injured=tools.injured,
                              equipment=tools.equipment, special=tools.special).problems  # fmt: skip

        # 只看这次改动新带来的问题（原计划本来就有的不算）；有就不出预览（§48）
        had = {_no_day(x) for x in review(base)}
        left = [x for x in review(new) if _no_day(x) not in had]
        # 他明说删掉某天时，那天练的肌群没了是他要的结果：照改，提醒一句；换动作带丢的才挡下
        dropped_day = any(o.kind == "remove" and not o.exercise for o in applied.done)
        warn = [x for x in left if dropped_day and "没练到" in x]
        left = [x for x in left if x not in warn]
        run["plan_check"] = "pass" if not left else "failed"
        if left:
            return (
                [],
                "这样改会有问题：" + "；".join(left) + "。这次没改，换个说法告诉我想怎么改。",
                "",
            )
        applied.notes.extend(x.split("：")[0] for x in warn)
        run["_plan_changed_notes"] = [*applied.notes, *applied.skipped]
        changes = applied.changes
        earlier_ops: list[Any] = []
        if prior is not None:
            earlier_ops = list(prior.content.get("ops") or [])
            changes = "；".join(x for x in (str(prior.content.get("changes") or ""), changes) if x)
        extra = describe(applied)
        draft = await store.add_draft(
            user_id, "plan",
            plan_content(new, changes, ops=earlier_ops + extra["ops"], skipped=extra["skipped"],
                         hint=(SCOPE_HINT if scope == "unclear" else "") if scope else scope_hint(text)),
        )  # fmt: skip
        if prior is not None and replaced is not None:
            replaced.append(
                prior.id
            )  # 他看到新的这张以后才作废旧的（§120：这一轮没答出来时旧的还能确认）
        elif prior is not None:
            await store.cancel(user_id, prior.id, reason="replaced")
        run["preview"] = "plan"
        say = "按你说的改好了：" + "；".join(applied.lines) + "。"
        if applied.notes:
            say += "另外：" + "；".join(applied.notes) + "。"
        if applied.skipped:
            say += "没改的：" + "；".join(applied.skipped) + "。"
        return plan_card(draft, new, current), say, draft.id

    @staticmethod
    def _reference_lines(snapshot: Snapshot, logs: Sequence[WorkoutLog], ill: Sequence[Episode], day: Any
                         ) -> list[tuple[str, str]]:  # fmt: skip
        """和每日复查同一套参考（§334）：最近 7 天训练量和平时比、按部位、今天按几成的参考区间。"""
        from ironm_agent.adjust_ref import load_ratio, part_lines

        today = snapshot.today
        out: list[tuple[str, str]] = []
        if (load := load_ratio(logs, today)) is not None:
            out.append((_LOAD_USE + _load_word(load.ratio), load.line() + "（每次 = 感受分 × 分钟，没记的按组数；比值只说练得比平时多多少）"))
        out += [(f"按部位：{x}", f"按部位：{x}") for x in part_lines(logs, today)]
        if (ref := IronMAgent._reference(snapshot, logs, ill, day)) is not None:
            out.append((_no_ratio(ref.line()), ref.line()))
        return out

    @staticmethod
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
        self,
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
        state = await self._coach_state(user_id)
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
                hanging = [d for d in await alive(user_id, self._training_store(), carry(state, today))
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
        self,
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
            lines[1:1] = await self._plan_history_lines(user_id, snapshot.today)
        from ironm_agent.casefile import injured_parts
        from ironm_agent.facts import equipment as equipment_of
        from ironm_agent.facts import schedule_minutes
        from ironm_agent.plan_layers import load as load_temps
        from ironm_agent.plan_layers import plan_on
        from ironm_agent.today_session import today_line

        temps = await load_temps(self._training_store(), user_id)
        lines += [f"临时调整（他确认过的，到期回到原计划）：{t.line()}" for t in temps if t.end >= snapshot.today]
        recovering = recovering_days(ill, snapshot.today)  # 生病期间的组次不触发减重量（§46）
        steady = [x for x in logs if x.day not in recovering]
        # 生病只交事实（哪天说的什么、好没好），今天怎么练由管家定，代码不再算"休息、轻松、七成"（§163）
        state = illness_line(ill, snapshot.today, within=14).removeprefix("生病：")
        healed = [e.ended for e in ill if e.status == "resolved" and e.ended and (snapshot.today - e.ended).days <= 14]
        if state and healed and not active_illness(ill, snapshot.today) and not any(x.done and x.day >= max(healed) for x in logs):
            state += "，好了以后还没练过（病好了怎么回来看 readiness-adjust）"  # 事实，X10 说"明天正常练"（§391）
        day = (run or {}).get("_day")
        body = await self._memory_items(user_id)  # 没截过的（截过的可能丢了"已好"那条，复核 11-04）
        today_lines = await self._today_lines(user_id, plan, snapshot.today, day, ill, body)
        sore_parts = await self._sore(user_id, snapshot.today, body)
        found, insight_lines = await self._insights(user_id, snapshot, month, ill, recall)
        insight_lines += self._reference_lines(snapshot, month, ill, day)  # 训练负荷、参考成数（§334 需求 2、3）
        from ironm_agent.form_checks import lines_text, recent_lines, save

        if await save(self._form_store(), user_id, text, snapshot.today):  # 这一句带了动作视频分析：存一条（§336 需求 10）
            run_note = (run or {})
            run_note["form_check"] = True
        if form := lines_text(await recent_lines(self._form_store(), user_id, snapshot.today)):
            insight_lines.append((form, form))
        from ironm_agent.posture import latest_line

        if posture := await latest_line(self._posture_store(), user_id):  # 最近一次体态结果（§348 需求 8）
            insight_lines.append((posture, posture))
        if intake := await self._intake_line(user_id, snapshot):  # 最近 7 天吃得怎样（§336 需求 11）
            insight_lines.append((intake, intake))
        if run is not None:
            run["_found"] = found
        coach = await self._coach_state(user_id)  # 管家练完后定的下次目标（§132）
        decided = coach.decided() if coach is not None else None
        target = await self._target(user_id, snapshot)  # 目标体重和日期：档案里目标一行带上（§151）
        today_plan = plan_on(plan, temps, snapshot.today)
        weights = snapshot.readings.weight
        session = today_line(  # 今天这一次：组次、热身、消耗、减到几组由代码先算好（§362 需求 1）
            plan, today_plan.session_on(snapshot.today) if today_plan is not None else None,
            goal=snapshot.profile.goal, weight_kg=max(weights, key=lambda p: p[0])[1] if weights else None,
            minutes=schedule_minutes(recall.items), equipment=equipment_of(recall.items),
            injured=tuple(dict.fromkeys([*injured_parts(recall.items, text), *sore_parts])),
            ref=self._reference(snapshot, month, ill, day),
        )  # fmt: skip
        case = build_case(
            snapshot, recall, text,
            plan=lines + target_lines(plan, steady, snapshot.today, decided)
            + await self._trial_lines(user_id, plan, logs, snapshot, body),
            illness=state, day=today_lines,
            insights=insight_lines, target=target, sore=sore_parts,
            meals=await self._meals_line(user_id, snapshot), diet_plan=await self._diet_plan_line(user_id, snapshot.today),
            badges=await self._badges_line(user_id, snapshot),
            labs=labs_line(list(snapshot.readings.labs) or await self._read_labs(user_id), snapshot.today),  # 快照里读过就不再读（§265）
            city=await self._read_city(user_id), session=session,
        )  # fmt: skip
        return Prepared(snapshot, plan, case)

    def _answer(
        self, composed: Composed, prefix: str, run: dict[str, Any], said: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """回答正文与可展开的“依据与来源”。"""
        run.update(path="answer", rewrites=composed.rewrites, kb=[e.id for e in composed.entries])
        blocks = []
        kept, moved = split_research(composed.text)  # 资料里的百分比挪进依据与来源（§417）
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
            blocks.append(started(SOURCES_ID, SOURCES_NAME, "这条回答用到的资料、计算和你的数据"))
            blocks.append(finished(SOURCES_ID, sources))
        return blocks
