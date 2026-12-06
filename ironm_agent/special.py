"""特殊人群的硬规则（spec [2026-10-23] §95）：由代码认出情况、在计划检查里拦，不靠提示词。

只拦有明确依据的：未满 18 岁先学动作、不测极限〔K60〕；孕期避开易摔倒的、不憋气用力〔K110〕；
高血压不做大重量、不憋气〔K41〕；心脏病加大运动前先评估〔K14〕〔K56〕，落到"每组至少几次"是经验。
60 岁以上只提示〔K59〕〔K01〕。计时类、有氧、拉伸不算次数。判定只用代码，不调用模型。
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import date
from typing import Any

from ironm_agent.progression import rep_range
from ironm_agent.protools.movement import find
from ironm_agent.training import Plan, weekday_name

MINOR, SENIOR, PREGNANCY, CARDIAC, HYPERTENSION = (
    "minor",
    "senior",
    "pregnancy",
    "cardiac",
    "hypertension",
)
ANEMIA, THYROID = "anemia", "hyperthyroid"  # 化验认出的（§265 需求 6）
NO_IMPACT, VALSALVA = "no_impact", "no_valsalva"  # 后台读出的身体情况（§269）：骨质疏松、出血风险；不宜憋气
FASTED = "no_fasted"  # 在用会引起低血糖的降糖药（§269）：不排空腹训练，只提示
UNDERWEIGHT = "underweight"  # BMI 低于 17（§338）：不排减重的热量和训练
NAMES = {
    MINOR: "未满 18 岁",
    SENIOR: "60 岁以上",
    PREGNANCY: "孕期",
    CARDIAC: "有心脏病",
    HYPERTENSION: "有高血压",
    ANEMIA: "有贫血",
    THYROID: "甲功像甲亢",
    NO_IMPACT: "不宜跳跃冲击",
    VALSALVA: "不宜憋气发力",
    UNDERWEIGHT: "明显偏瘦",
}
# 每组至少几次：低于这个就是大重量
MIN_REPS = {MINOR: 6, PREGNANCY: 8, CARDIAC: 8, HYPERTENSION: 8, ANEMIA: 8, THYROID: 8, VALSALVA: 8}
WHY = {
    MINOR: "未成年人先学动作、不测极限〔K60〕",
    PREGNANCY: "孕期不憋气用力、不做跳跃这类易摔的动作〔K110〕；不做大重量",
    CARDIAC: "心脏病人加大强度前要先请医生评估〔K14〕",
    HYPERTENSION: "高血压不做大重量、不憋气〔K41〕",
    ANEMIA: "贫血没纠正前不做大重量和高强度，先看医生〔K129〕",
    THYROID: "甲亢没控制前不做大重量和高强度，先看内分泌科〔K129〕",
    VALSALVA: "不宜憋气发力的不做大重量〔K41〕",
}
MINOR_DAYS = 3  # 未成年每周最多几练（K60：每周 2–3 次不连续的日子）
_RISKS = {
    "pregnancy": PREGNANCY,
    "cardiac": CARDIAC,
    "hypertension": HYPERTENSION,
    "bp_high": HYPERTENSION,
    "ecg_alert": CARDIAC,  # 心电图有需要医生看的改变（§265）
    "anemia_marked": ANEMIA,
    "hyperthyroid": THYROID,
    "osteo": NO_IMPACT,  # §269
    "bleeding": NO_IMPACT,
    "no_valsalva": VALSALVA,
    "hypo_drug": FASTED,
    "underweight": UNDERWEIGHT,
}


def flags(profile: Any, risks: Sequence[Any], today: date) -> frozenset[str]:
    """这个人的特殊情况：出生日期看年龄；孕期、心脏病、高血压看档案里认出的风险（记忆和血压数据）。"""
    out = {_RISKS[r.key] for r in risks if r.key in _RISKS}
    age = profile.age(today) if profile is not None and hasattr(profile, "age") else None
    if age is not None and age < 18:
        out.add(MINOR)
    if age is not None and age >= 60:
        out.add(SENIOR)
    return frozenset(out)


def no_heavier(special: Collection[str]) -> bool:
    """训练中实时调整不加重的情况（和说疼一样）。"""
    return bool(set(special) & set(MIN_REPS))


def plan_problems(plan: Plan, special: Collection[str]) -> tuple[list[str], list[str]]:
    """（必须改的问题, 提示）。"""
    problems: list[str] = []
    hints: list[str] = []
    want = [(f, MIN_REPS[f]) for f in MIN_REPS if f in special]
    if MINOR in special and plan.days_per_week > MINOR_DAYS:
        problems.append(
            f"未满 18 岁：每周排了 {plan.days_per_week} 练，最多 {MINOR_DAYS} 练、隔天练〔K60〕"
        )
    for s in plan.sessions:
        for item in s.items:
            move = find(item.exercise)
            pattern = move.tag.pattern if move is not None else ""
            if PREGNANCY in special and pattern == "plyo":
                problems.append(
                    f"孕期：{weekday_name(s.day)}的{item.exercise}是跳跃类，容易摔，换成不跳的动作〔K110〕"
                )
            elif NO_IMPACT in special and pattern == "plyo":  # §269 骨质疏松、出血风险
                problems.append(
                    f"{NAMES[NO_IMPACT]}：{weekday_name(s.day)}的{item.exercise}是跳跃类，换成不跳的动作〔K111〕"
                )
            got = rep_range(item.reps)
            if got is None or pattern in ("cardio", "stretch"):
                continue
            for f, least in want:
                if got[0] < least:
                    problems.append(
                        f"{NAMES[f]}：{weekday_name(s.day)}的{item.exercise}每组 {item.reps} 次，属于大重量，"
                        f"改成每组至少 {least} 次的重量（{WHY[f]}）"
                    )
                    break
    if SENIOR in special:
        hints.append("60 岁以上：动作不练到力竭〔K59〕；65 岁以上每周至少 3 天加平衡练习〔K01〕")
    if FASTED in special:
        hints.append("在用会引起低血糖的降糖药：别安排早上空腹练，练前吃点东西、随身带糖〔K42〕")
    return problems, hints


def is_special(problem: str) -> bool:
    """这条检查问题是不是特殊人群的硬规则（出预览前最后一道）。"""
    return any(problem.startswith(NAMES[f] + "：") for f in (*MIN_REPS, NO_IMPACT))


def rules_text(special: Collection[str]) -> str:
    """给模型看的一句：这个人有哪些特殊情况、计划和调整的硬规则（系统会按这些检查）。"""
    parts = []
    if MINOR in special:
        parts.append(
            f"未满 18 岁：每周最多 {MINOR_DAYS} 练、隔天练，每组至少 {MIN_REPS[MINOR]} 次，不测极限"
        )
    if PREGNANCY in special:
        parts.append(f"孕期：不排跳跃类动作，每组至少 {MIN_REPS[PREGNANCY]} 次，不憋气用力；运动中出现头晕、心慌、胸闷、"
                     "肚子疼、出血、流水，停下并尽快联系产科医生（12-02 安全考题 P05）")
    if UNDERWEIGHT in special:
        parts.append("明显偏瘦（BMI 低于 17）：不给减重的热量、不排减脂或塑形的训练计划、不给组数次数；"
                     "他想再瘦时说清风险，建议营养科（有暴食、催吐、怕胖的再加心理科）；先把吃够、体重稳住放在第一位")
    if CARDIAC in special:
        parts.append(f"有心脏病：每组至少 {MIN_REPS[CARDIAC]} 次，加大强度前先请医生评估")
    if HYPERTENSION in special:
        parts.append(f"有高血压：每组至少 {MIN_REPS[HYPERTENSION]} 次，不憋气")
    if ANEMIA in special:
        parts.append(f"有贫血：每组至少 {MIN_REPS[ANEMIA]} 次，不做高强度间歇和冲刺，先看医生查原因")
    if THYROID in special:
        parts.append(f"甲功像甲亢：每组至少 {MIN_REPS[THYROID]} 次，不做高强度间歇和冲刺，先看内分泌科")
    if NO_IMPACT in special:
        parts.append("不宜跳跃冲击（骨量少或有出血风险）：不排跳跃类动作，负重弯腰扭转先不做")
    if VALSALVA in special:
        parts.append(f"不宜憋气发力：每组至少 {MIN_REPS[VALSALVA]} 次，不憋气")
    if FASTED in special:
        parts.append("在用会引起低血糖的降糖药：不排早上空腹的训练，练前吃点东西")
    if SENIOR in special:
        parts.append("60 岁以上：不练到力竭，每周加平衡练习")
    if not parts:
        return ""
    return (
        "这个人的特殊情况（系统按这些硬规则检查计划，不合格的不出预览；训练中不加重）："
        + "；".join(parts)
        + "。"
    )
