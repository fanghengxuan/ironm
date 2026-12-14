"""今天这一次（spec [2026-10-23] §362 需求 1）：回答要用的组次、热身、消耗、减到几组，由代码先算好放进档案。

- 有计划、今天是训练日：用计划里今天那次；没有计划：用排计划同一套算法只排一次全身训练（不知道训练水平按新手剂量）；
  有计划、今天不练：不排（各天的组次已在计划里）。
- 热身和估算消耗和计划页同一份计算（warmup）。
- 参考是休息时整份不给；参考成数（§334）不是休息时：按区间两头算出每个动作减到几组、重量不变。用不用由模型判断（§182），这里不说状态好坏。
不调用模型、不看他问了什么：每轮都一样带。
"""

from __future__ import annotations

from collections.abc import Collection

from ironm_agent.adjust_ref import Reference
from ironm_agent.exercises import Equipment
from ironm_agent.metrics import Goal
from ironm_agent.plan_ops import _scale
from ironm_agent.protools.builder import build
from ironm_agent.training import Plan, Session
from ironm_agent.warmup import burn, warmup


def _items(session: Session) -> str:
    return "、".join(x.line() for x in session.items)


def _lighter(session: Session, ref: Reference | None) -> str:
    """参考成数两头各减到几组（重量不变）；参考是休息、没有参考、减完和原来一样时为空。"""
    if ref is None or ref.rest:
        return ""
    same = [f"{x.exercise} {x.sets} 组" for x in session.items]
    cuts: dict[str, list[float]] = {}  # 减出来一样的两头合成一句（"按 6–7 成"）
    for ratio in dict.fromkeys((ref.low, ref.high)):
        cut = [f"{x.exercise} {_scale(x.sets, ratio)} 组" for x in session.items]
        if cut != same:
            cuts.setdefault("、".join(cut), []).append(ratio)
    out = [f"按 {'–'.join(f'{r * 10:.0f}' for r in rs)} 成：{cut}" for cut, rs in cuts.items()]
    return "按参考成数减组（重量不变，组数四舍五入、至少 1 组）：" + "；".join(out) if out else ""


def today_line(
    plan: Plan | None,
    session: Session | None,
    *,
    goal: Goal | None,
    weight_kg: float | None,
    minutes: int | None,
    equipment: frozenset[Equipment] | None,
    injured: Collection[str],
    ref: Reference | None,
) -> str:
    """档案里"今天这一次"那一份；有计划但今天不练、或排不出来时为空。"""
    if ref is not None and ref.rest:  # 参考是休息（生病、伤病）：不递现成的训练（§362 实测）
        return ""
    head: str
    why = ""
    if session is not None:
        head = f"计划里今天的「{session.name}」（约 {session.minutes} 分钟）"
    elif plan is None:
        try:
            built = build(level=None, goal=goal, days=1, minutes=minutes, equipment=equipment, injured=injured)
        except ValueError:
            return ""
        session = built.plan.sessions[0]
        how = [f"按他说的每次 {minutes} 分钟" if minutes else "没说过每次能练多久，按 45 分钟左右",
               "不知道他有哪些器械，按健身房排" if equipment is None else "按他有的器械",
               "避开伤病和最近说疼的部位" if injured else "",
               "不知道训练水平，按新手剂量"]  # fmt: skip
        head = (f"他还没有计划，代码排的一次全身训练（不是他的计划；{'；'.join(x for x in how if x)}）"
                f"，约 {session.minutes} 分钟：{_items(session)}")
        why = next((w for w in built.why if w.startswith("剂量")), "")
    else:
        return ""
    parts = [head, why]
    w = warmup(session)
    parts.append(f"热身约 {w.minutes} 分钟：" + "；".join(w.steps) + f"（{w.basis}）")
    if (b := burn(session.minutes, weight_kg)) is not None:
        parts.append(f"这一次估算消耗 {b.low}–{b.high} 千卡（{b.how}）")
    parts.append(_lighter(session, ref))
    return "。".join(x for x in parts if x)


# 三餐各占全天热量多少（§362 需求 3）：国家卫健委《体重管理指导原则（2024 年版）》早、晚各 30%、午 40%（K136）
# 膳食指南 2022 的 25–30%、30–40%、30–35% 只找到转述、原书没核，不用
MEAL_SHARES = (("早餐", 0.30), ("午餐", 0.40), ("晚餐", 0.30))
MEAL_REF = "K136"


def meals_line(kcal_target: float | None) -> str:
    """按每日热量目标算三餐各多少千卡（取整到 10）；没有目标时为空。"""
    if not kcal_target or kcal_target <= 0:
        return ""
    parts = [f"{name}约 {round(kcal_target * share / 10) * 10} 千卡（{share:.0%}）" for name, share in MEAL_SHARES]
    return f"按每日热量目标 {round(kcal_target)} 千卡和卫健委体重管理指导原则的三餐比例（{MEAL_REF}）：" + "、".join(parts)
