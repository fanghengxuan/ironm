"""今天的版本（spec [2026-10-23] §18 需求 3）：把计划里今天那次改一改——按几成练、户外换室内、删到几分钟。

只是机制：按几成、为什么由管家定（§163、§182），代码不再按"状态差"自己减半。不调用模型；
每一处改动都写明为什么。原计划不变，用户可以按今天的版本练并打卡。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from ironm_agent.protools.movement import find
from ironm_agent.protools.plan_check import estimate_minutes
from ironm_agent.training import PlanItem, Session

_OUTDOOR = re.compile(r"跑|快走|户外|徒步|爬山|骑行|跳绳")


def is_outdoor(exercise: str) -> bool:
    """受天气影响的户外动作（跑步、骑车、快走等）。"""
    return bool(_OUTDOOR.search(exercise))


INDOOR = "原地踏步或室内单车"


@dataclass(frozen=True)
class TodayVersion:
    session: Session
    changes: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(self.changes)


@dataclass
class _Draft:
    items: list[PlanItem]
    changes: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def scale_sets(sets: Sequence[int], ratio: float, keep: Sequence[bool] = ()) -> list[int]:
    """整次训练按几成练（§332 需求 7）：按总组数算要留几组，各动作按比例分（向下取整、至少 1 组），
    取整省下的组数补给零头最大的，零头一样时补给排在前面的（前面的多是主项）。keep 里为真的动作不动（他明说了组数的）。
    以前每个动作各自四舍五入：3 组的动作五成到八成都是 2 组、九成还是 3 组。"""
    fixed = [bool(keep[i]) if i < len(keep) else False for i in range(len(sets))]
    free = [i for i in range(len(sets)) if not fixed[i]]
    want = max(len(free), int(sum(sets[i] for i in free) * ratio + 0.5))  # 每个动作至少留 1 组
    out = list(sets)
    for i in free:
        out[i] = max(1, int(sets[i] * ratio))
    left = want - sum(out[i] for i in free)
    order = sorted((i for i in free if sets[i] * ratio > out[i]), key=lambda i: (-(sets[i] * ratio - out[i]), i))
    for i in order[:max(0, left)]:
        out[i] += 1
    # 只有 1 组的动作也留 1 组，会比按比例多出来：从多出最多的动作上扣回（一样多时扣排在后面的），总数对上（12-02 审查）
    while left < 0 and (more := [i for i in free if out[i] > 1]):
        i = max(more, key=lambda i: (out[i] - sets[i] * ratio, i))
        out[i] -= 1
        left += 1
    return out


def _note(item: PlanItem, extra: str) -> str:
    return "；".join(x for x in (item.note, extra) if x)[:80]


def build(
    session: Session,
    *,
    indoor: bool = False,
    indoor_why: str = "",
    minutes: int | None = None,
    scale: float | None = None,
    scale_why: str = "",
) -> TodayVersion:
    """indoor：天气不宜户外；minutes：今天只有多少分钟；scale：管家定的今天按原量的几成练（scale_why 是它写的原因）。"""
    d = _Draft(list(session.items))
    if scale is not None and scale < 1:
        before = [x.sets for x in d.items]
        after = scale_sets(before, scale)
        if sum(after) < sum(before):  # 一组都没减就不说按几成（§332 需求 7）
            d.items = [x.model_copy(update={"sets": n}) for x, n in zip(d.items, after, strict=True)]
            d.changes.append(f"按原来的约 {round(scale * 10)} 成练：重量不变，共 {sum(before)} 组减到 {sum(after)} 组")
            d.reasons.append(scale_why)
    if indoor:
        swapped = []
        for i, x in enumerate(d.items):
            if _OUTDOOR.search(x.exercise):
                swapped.append(x.exercise)
                d.items[i] = x.model_copy(
                    update={"exercise": INDOOR, "note": _note(x, f"原来是{x.exercise}")}
                )
        if swapped:
            names = "、".join(swapped)
            d.changes.append(f"{'' if names.startswith('户外') else '户外的'}{names}换成{INDOOR}")
            d.reasons.append(indoor_why or "天气不宜户外")
    if minutes is not None:
        trimmed = _fit(d, session, minutes)
        if trimmed:
            d.changes.append(trimmed)
            d.reasons.append(f"今天只有 {minutes} 分钟")
    out = session.model_copy(update={"items": d.items})
    if minutes is not None:
        out = out.model_copy(update={"minutes": max(10, min(session.minutes, minutes))})
    return TodayVersion(out, tuple(d.changes), tuple(dict.fromkeys(r for r in d.reasons if r)))


def _fit(d: _Draft, session: Session, minutes: int) -> str:
    """按估算时长删减：先去掉辅助动作（从后往前），还放不下再给后面的动作减组。"""
    removed: list[str] = []
    cut = 0

    def need() -> float:
        return estimate_minutes(session.model_copy(update={"items": d.items}))

    while need() > minutes and len(d.items) > 1:
        idx = next(
            (i for i in range(len(d.items) - 1, -1, -1)
             if (m := find(d.items[i].exercise)) is None or not m.compound),
            None,
        )  # fmt: skip
        if idx is None:
            break
        removed.append(d.items.pop(idx).exercise)
    i = len(d.items) - 1
    while need() > minutes and any(x.sets > 1 for x in d.items):
        if d.items[i].sets > 1:
            d.items[i] = d.items[i].model_copy(update={"sets": d.items[i].sets - 1})
            cut += 1
        i = i - 1 if i > 0 else len(d.items) - 1
    parts = []
    if removed:
        parts.append(f"去掉{'、'.join(removed)}")
    if cut:
        parts.append(f"主项一共少做 {cut} 组")
    return "，".join(parts)
