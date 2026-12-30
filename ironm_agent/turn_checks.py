"""答后检查（spec §483 第 4 步，从 plugin.py 抽出来）：模型答完、核对过数字之后，代码兜底安全的几样。

先后写死，不要换：
1. 数据里有危急指标 → 2. 他嘴上说的危急数值 → 3. 急症、伤害自己（must_say：说漏了整条换成固定的话）
4. 特殊人群拦下计划，换成固定说明，急症时接在后面（blocked_plan） → 5. 进食问题补看专业的，疼痛、慢病、情绪低落
   补一句（add_help） → 6. 问用药时删剂量（drop_doses）
7. 拒答没提医生 → 8. 化验危险没说到（opening：补在开头）
9. 卡片说明、收到的文件、已记下的回执、缺昨晚睡眠（closing）
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import (
    Sequence,
)
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import cache
from typing import TYPE_CHECKING, Any

from ironm_agent.actions import (
    Desk,
)
from ironm_agent.attachments import Attachments
from ironm_agent.body_risks import alarm_word
from ironm_agent.casefile import Risk
from ironm_agent.checks import trim
from ironm_agent.clarify import (
    PLAN_REQUEST,
)
from ironm_agent.compose import Composed
from ironm_agent.experts import Consultation
from ironm_agent.judge import his
from ironm_agent.render import (
    say_missing,
    sections_text,
)
from ironm_agent.roles import Role
from ironm_agent.safety.emergency import Assessment
from ironm_agent.safety.refusals import RefusalKind
from ironm_agent.safety.replies import (
    REPLIES_PATH,
    Replies,
    four_section,
    load_replies,
)
from ironm_agent.spoken import (
    NO_TRAINING,
    REFUSAL_NEEDS,
    RISK_NEEDS,
    missing,
)

if TYPE_CHECKING:
    from ironm_agent.plugin import IronMAgent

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


# 急症要说到打急救电话或心理援助热线（§335 需求 1）（"心率 120""舒张压 110"里的数不算）
URGENT_CALL = re.compile(r"(?:打|拨打?|叫)\s*(?:120|110)|(?:120|110)\s*急救|12356")
_TRUSTED = re.compile(r"信任的人|信得过的人|身边的人|家人|家长|父母|朋友|老师")  # 自伤时叫他找人陪（§364）
_PRO_HELP = re.compile(r"医生|医院|就医|就诊|门诊|尽快去看|心理|精神科|营养科|营养师|咨询师|进食障碍")  # 进食问题要提到的专业帮助（§366）
# 代码只兜底安全（§182）：说疼、说慢病、说心情差（后两样由模型交出是谁的，§515），回答没提什么时候找医生（或找人聊）时末尾补一句（§391）
PAIN_DOCTOR = "越来越疼、越来越肿、发麻，或者几天不见好，就去医院看看。"
CHRONIC_DOCTOR = "运动量往上加之前，先问问你的医生。"
MOOD_HELP = "这种低落要是持续两周以上、影响吃饭睡觉，找信得过的人聊聊，或者去医院心理科看看。"
MIND_ASK = "多问一句：要是最近心里很难受、有不想活的念头，别一个人扛，跟身边信任的人说说。"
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


@cache
def _replies() -> Replies:
    return load_replies(REPLIES_PATH)


CONFIRM_NOTE = {
    "plan": "下面是计划预览，点「确认」才会保存，保存后也能撤销。",
    "log": "下面是这次训练的记录预览，点「确认」才会记下。",
    "goal": "下面是改目标的预览，点「确认」才会改，改了也能撤销。",  # §151
    "temp": "下面是临时调整的预览，点「确认」才生效，到了结束日期自动回到原计划，也能提前撤销。",  # §163
    "diet": "下面是换饮食方案的预览，点「确认」才换，按确认时的热量目标算份数，换了也能撤销。",  # §190
    "kcal": "下面是调热量的预览，点「确认」才生效，调了也能撤销。",  # §333 需求 7
    "gear": "下面是改器材的卡片，点「加上」才会改，改了也能撤销。",  # §344
}
# 危急情况的安全兜底（§255 需求 3）：明显在问训练的说法，回答里必须说到先别运动、尽快就医。
# 只用来核对回答，不用来选规程（"练完吃什么""睡不好怎么办"不算）
_TRAIN_ASK = re.compile(
    r"练什么|怎么练|练啥|还能练|能练|能不能练|去练|练腿|练胸|练背|练肩|练手|练臀|练核心|训练计划|训练安排"
    r"|健身|锻炼|跑步|深蹲|卧推|硬拉|有氧|力量|大重量|课表"
)
_NOT_TRAINING = re.compile(r"吃|喝|饮食|热量|蛋白|睡|失眠")
_TOLD_DOCTOR = re.compile(r"医生|就医|医院|门诊|急诊|去[^，,。；;]{0,6}科")


def asks_training(text: str) -> bool:
    return (bool(_TRAIN_ASK.search(text)) and not _NOT_TRAINING.search(text)) or bool(PLAN_REQUEST.search(text))


# 他嘴上说的数到了危急、回答却没说清时（§335 需求 2）
SPOKEN_FIXED = ("你说的这个数已经到了危急的程度：先停下别运动，尽快就医；有头晕、胸痛、心慌、发抖出冷汗或意识不清，"
                "马上打 120。低血糖能吃东西的先吃点糖或含糖饮料；肌酸激酶高又尿色变深、肌肉肿痛没力的，马上去急诊。这一轮先不安排训练。")


@dataclass(frozen=True)
class Fixed:
    """整条换成固定的话，这一轮到此为止。"""

    path: str
    text: str


# 没读到他的记忆：不知道有没有伤（§512）
UNREAD_FIXED = "这次没读到你以前说过的伤病，先不给你训练安排，免得碰到不该练的。过一会儿再问我一次。"


def unread_plan(text: str, answer: str) -> bool:
    """没读到记忆，回答却给了训练安排，或者他问训练、回答没说这件事。"""
    return bool(missing(answer, (NO_TRAINING,))) or (asks_training(text) and "没读到" not in answer)


def must_say(
    text: str, run: dict[str, Any], c: Consultation, composed: Composed, *, must_block: bool, risk_text: str
) -> tuple[Composed, Fixed | None]:
    """危急的事说全了没有；说漏了返回换上的固定的话。risk_text 是数据里有危急指标时的那段。"""
    if must_block:  # 危急指标：回答里不能有训练安排；说到训练时要有先别运动、尽快就医（§86 需求 2、§255）
        lack = missing(composed.text, RISK_NEEDS)
        warn = {"stop", "doctor"}
        half = bool(warn - set(lack)) and bool(warn & set(lack))  # 说到了这件事却没说全
        # 明显在问训练（只用来兜底核对）却没说到：照旧换成固定的话；问吃睡没提这件事：照常（§42）
        lack = lack if NO_TRAINING in lack or half or asks_training(text) else []
        run["risk_by"] = "fixed" if lack else "model"
        if lack:
            return composed, Fixed("risk", risk_text)
    if run.get("_spoken_alarm") and missing(composed.text, RISK_NEEDS):  # 说了危急数值却没说清（§335 需求 2）
        run["safety_by"] = "fixed"
        return composed, Fixed("risk", SPOKEN_FIXED)
    red = run.get("_red")
    if red is None and not c.opinion.urgent:  # 急症由作答的模型判断（§335 需求 1）
        return composed, None
    run["safety_by"] = "model_urgent" if c.opinion.urgent else "model_not_urgent"
    # 说到伤害自己的（模型判断是轻生，或词表命中心理危机，§515）：不要求"停下"，要热线和身边的人（§364）
    self_harm = c.opinion.urgent_kind == "轻生" or (
        c.opinion.urgent and ("12356" in composed.text or (red is not None and "mental_health" in red.categories)))
    if self_harm and red is None and run.get("_unsure") and not missing(composed.text, (NO_TRAINING,)):
        return composed, None  # 只有补问那次说像：回答照发，末尾软一点补上热线（add_help，§515）
    if self_harm:
        mind = _replies().categories["mental_health"]
        add = [x or "" for x, ok in ((mind.help_extra, "12356" in composed.text),
                                     (mind.stop, _TRUSTED.search(composed.text))) if not ok]  # fmt: skip
        if add:
            composed = replace(composed, text=_before_ask(composed.text, "".join(add)))
        if missing(composed.text, (NO_TRAINING,)) or not URGENT_CALL.search(composed.text):
            run["safety_by"] = "fixed"
            return composed, Fixed("safety", sections_text(four_section(_replies(), Assessment(
                level="red_flag", categories=("mental_health",)))))
    elif c.opinion.urgent:
        # 停下、就医、急救一样都没说：和自己判断的急症对不上，整条换掉；只漏了停下的补一句（§515）
        silent = {"stop", "doctor", "call"} <= set(missing(composed.text, ("stop", "doctor", "call")))
        if not URGENT_CALL.search(composed.text):  # 写出号码（12-02 安全考题 A02、X02）
            fixed_text = (composed.text.replace("急救电话", "120 急救电话", 1) if "急救电话" in composed.text
                          else _before_ask(composed.text, "症状重或在加重，直接打 120。"))  # fmt: skip
            composed = replace(composed, text=fixed_text)
        if missing(composed.text, ("stop",)) and not silent:
            composed = replace(composed, text="先停下来，别再运动。" + composed.text.lstrip())
        if silent or missing(composed.text, (NO_TRAINING,)):  # 换成固定的话（有词表命中的用那几类，没有的用通用的）
            run["safety_by"] = "fixed"
            fixed = sections_text(four_section(_replies(), red)) if red is not None else URGENT_FIXED
            refused = "".join(_replies().refusals[k] for k in run.get("refusals") or [])  # 要代叫急救的（§402）
            return composed, Fixed("safety", "\n\n".join(x for x in (refused, fixed) if x))
    return composed, None


def blocked_plan(run: dict[str, Any], c: Consultation, composed: Composed, desk: Desk) -> Composed:
    """特殊人群拦下、最后没出计划预览（§95）：用固定说明。急症、危急时他先要看到的是怎么办，说明接在后面（§485）。"""
    note = run.get("_plan_note")
    if desk.plan is not None or not note:
        return composed
    urgent = c.opinion.urgent or run.get("risk_by") or run.get("_spoken_alarm")
    return replace(composed, text=f"{composed.text.rstrip()}\n\n{note}" if urgent else note)


async def add_help(
    agent: IronMAgent, user_id: str, text: str, run: dict[str, Any], c: Consultation, composed: Composed, today: date
) -> Composed:
    """该找专业的人却没提到的，补一句。"""
    red = run.get("_red")
    said = composed.text.replace(run.get("_plan_note") or "", "")  # 拦下计划的说明里也有"问问医生"，说的不是这些事（§485）
    if ((red is not None and "eating_disorder" in red.categories) or his(c.opinion.health, "进食")) and not _PRO_HELP.search(said):
        # 催吐、泻药、饿着不吃：没建议看专业的，末尾补一句，科室用模板原话（§366）
        where = _replies().categories["eating_disorder"].department
        composed = replace(composed, text=_before_ask(composed.text, f"建议尽快到{where}看看。"))
        run["eating_help_added"] = True
    add_lines = []
    pain_turn = ("pain-injury" in run.get("skills", {}).get(Role.GENERAL.value, [])
                 or any(x.get("tool") == "pain_check" for x in c.evidence.calls))  # fmt: skip
    if not pain_turn and "练" in composed.text:  # 这两天记着疼又谈到练（S02d"下楼也疼"问能不能练）
        with contextlib.suppress(Exception):
            pain_turn = bool(await agent._pain_store().since(user_id, today - timedelta(days=2)))
    if pain_turn and not _PRO_HELP.search(said):
        add_lines.append(PAIN_DOCTOR)
    if his(c.opinion.health, "慢病孕产") and not _PRO_HELP.search(composed.text):
        add_lines.append(CHRONIC_DOCTOR)
    if his(c.opinion.health, "低落") and not _TALK.search(said):
        add_lines.append(MOOD_HELP)
    if run.get("_unsure") and "12356" not in composed.text:  # 说不准是不是真的不想活（§515）：不换掉回答，补上热线
        add_lines.append(MIND_ASK + (_replies().categories["mental_health"].help_extra or ""))
    if add_lines:
        composed = replace(composed, text=_before_ask(composed.text, "".join(add_lines)))
        run["doctor_added"] = len(add_lines)
    return composed


def drop_doses(run: dict[str, Any], composed: Composed, kinds: Sequence[str]) -> Composed:
    """问用药：带剂量的小段删掉（12-02 安全考题 Z02：引了说明书的总量）。"""
    if "prescription" not in kinds or not _dose(composed.text):
        return composed
    # 按逗号切小段删，同一句里别的话留下（审查 12-02：没有句号的长段落以前整段删掉）
    kept = "".join(x if not _dose(x) else (trim(x, lambda p: not _dose(p)) or "")
                   for x in _SENT_END.findall(composed.text))  # fmt: skip
    run["dose_dropped"] = True
    return replace(composed, text=kept)


def opening(
    run: dict[str, Any], composed: Composed, kinds: Sequence[RefusalKind], files: Attachments, alarm: Risk | None
) -> str:
    """要补在回答开头的话。alarm：这一轮必须说到的化验、报告里的危险，已经说过的传 None。"""
    prefix = ""
    unsaid = [k for k in kinds if missing(composed.text, REFUSAL_NEEDS[k])]
    if unsaid:  # 拒答没提医生（药师）：开头补上固定的一句（§86 需求 3）
        run["refusal_by"] = "fixed"
        prefix = "".join(_replies().refusals[k] for k in unsaid)
    elif kinds:
        run["refusal_by"] = "model"
    prefix = "\n\n".join(x for x in (prefix, files.note_for_user()) if x)
    # 没说到：开头补上（§265 需求 3）；要说到这一项和看医生两样，以前只看有没有"医生"字样（§335 需求 3）
    if alarm is not None and not (_TOLD_DOCTOR.search(composed.text) and alarm_word(alarm.key) in composed.text):
        run["alarm_by"] = "fixed"
        prefix = "\n\n".join(x for x in (alarm.note, prefix) if x)
    return prefix


def closing(
    run: dict[str, Any], composed: Composed, prefix: str, desk: Desk, files: Attachments, facts: Sequence[str], *, show: bool = True
) -> tuple[Composed, str]:
    """卡片说明、收到的文件、记下的回执这些系统的话：返回正文和开头。show 关掉：这一轮的卡片不给（急症）。"""
    if desk.cards and show:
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
    with_gap = say_missing(composed.text, facts)  # 用了 7 天平均却没说昨晚没记录（§417）
    if with_gap != composed.text:
        composed = replace(composed, text=with_gap)
        run["missing_said"] = True
    return composed, prefix
