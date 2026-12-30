"""停练回来，重量先打折（spec [2026-10-23] §525）：算停没停、停了多久、按几成、还没回到原来时一次能加多少。

只减不加，不调用模型。管家定了用管家的（next_targets.come_back），没定时照这里填。
七成、一半、两成都是经验值，不写成研究结论。
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

from ironm_agent.gear import step_down
from ironm_agent.protools.movement import find, key
from ironm_agent.training import Plan, PlanItem, WorkoutLog

STOP_DAYS = 8  # 什么都没练这么多天算停练
PART_DAYS = 28  # 别的部位照常、只有这个部位没练这么多天，也算
HALF_DAYS = 21  # 从这天起按一半，以前按七成
LONG_DAYS = 60  # 从这天起多写一句怎么试
RECENT_DAYS = 28  # 回来以后这么多天里，还没做过的动作照样打折；再久就不算刚回来
CLIMB_DAYS = 56  # 回来以后最多这么多天按"没回到原来"算，一次能多加一点
UP_BACK = 0.20  # 没回到原来时一次最多加停之前重量的几成


@dataclass(frozen=True)
class Off:
    days: int
    part: str = ""  # 只有这个部位停了；空的是什么都没练

    @property
    def ratio(self) -> float:
        return 0.5 if self.days >= HALF_DAYS else 0.7

    def long(self) -> str:
        """"5 周""12 天"。"""
        return f"{self.days // 7} 周" if self.days >= HALF_DAYS else f"{self.days} 天"

    def head(self) -> str:
        return f"{self.part} {self.long()}没练" if self.part else f"停了 {self.long()}"

    def tail(self) -> str:
        return "；做完还能再做 2–3 次就对，太轻可以加" if self.days >= LONG_DAYS else ""

    def say(self, ratio: float | None = None) -> str:
        """没定时写给他看的一句；ratio 是他确认过的临时调整里的几成。"""
        return f"{self.head()}，先按{tenths(ratio or self.ratio)}{self.tail()}"


def _part(exercise: str) -> str:
    m = find(exercise)
    return m.exercise.part if m is not None else ""


def _last(exercise: str, logs: Sequence[WorkoutLog], today: date) -> date | None:
    k = key(exercise)
    return max((x.day for x in logs if x.done and x.day <= today
                for it in x.items if not it.cut and key(it.exercise) == k and it.performed()), default=None)  # fmt: skip


def off(exercise: str, logs: Sequence[WorkoutLog], today: date) -> Off | None:
    """这个动作现在练算不算停练回来；没记过它的、没停的是 None。logs 要带上很久以前的，生病那几天练的也算练过。"""
    mine = _last(exercise, logs, today)
    if mine is None:
        return None
    since = [x for x in logs if x.done and mine <= x.day <= today]
    days = sorted({x.day for x in since} | {today})
    # 停练以后他先练了别的，这个动作还没做过：一样算停练回来
    stops = [(b - a).days for a, b in pairwise(days)
             if (b - a).days >= STOP_DAYS and (today - b).days <= RECENT_DAYS]  # fmt: skip
    part = _part(exercise)
    # 只打了卡、没写练了什么的，看不出练了哪里：当作都练到
    seen = max(x.day for x in since if not x.items or any(_part(it.exercise) == part for it in x.items) or x.day == mine)
    if part and (today - seen).days >= PART_DAYS and max(stops, default=0) < HALF_DAYS:  # 整个停了的按整个停了说
        return Off((today - seen).days, part)
    return Off(max(stops)) if stops else None


def idle(exercise: str, logs: Sequence[WorkoutLog], today: date) -> str:
    """没停练，只是这个动作很久没做（同部位别的在练）：写一句，不打折。"""
    mine = _last(exercise, logs, today)
    if mine is None or (n := (today - mine).days) < PART_DAYS:
        return ""
    return f"这个动作 {n // 7} 周没做了"


def lighter(kg: float, ratio: float, steps: Sequence[float] = ()) -> float | None:
    """打折后的重量：他有档位的取不超过的那档，最轻的也比它重是 None（§521）；没档位的往下取到 2.5 的整数倍。"""
    if steps:
        return step_down(steps, kg * ratio)
    return max(math.floor(kg * ratio / 2.5 + 1e-9) * 2.5, min(2.5, kg))


def fewer(reps: int, ratio: float) -> int:
    return max(1, math.floor(reps * ratio + 1e-9))


def shorter(seconds: int, ratio: float) -> int:
    return max(math.floor(seconds * ratio / 5 + 1e-9) * 5, min(5, seconds))


_WORD = re.compile(r"重量减到约(七成|一半|(\d+)%)")
_KG = re.compile(r"(\d+(?:\.\d+)?)\s*(?:[-–~～到至]\s*\d+(?:\.\d+)?\s*)?(?:kg|公斤)", re.I)


def cut_of(load: str, last: float | None) -> float | None:
    """他确认过的临时调整把重量减到几成：写了几成的照它，写了公斤的和上次比；看不出、没减的是 None。"""
    if m := _WORD.search(load):
        r = {"七成": 0.7, "一半": 0.5}.get(m.group(1)) or int(m.group(2)) / 100
    elif last and (m := _KG.search(load)):
        r = float(m.group(1)) / last
    else:
        return None
    return r if 0 < r < 1 else None


@dataclass(frozen=True)
class Back:
    """判断停练要用的：今天、训练记录（带上很久以前的）、临时调整改过重量的动作。
    停之前多重也从 trained 取：训练页、首页、对话才是同一个数。"""

    today: date
    trained: Sequence[WorkoutLog]
    loads: Mapping[str, str] = field(default_factory=dict)  # 动作的键 → 临时调整写的重量
    items: Mapping[str, tuple[PlanItem, PlanItem]] = field(default_factory=dict)  # 同上 → 原计划和临时调整后的那一项
    light: frozenset[date] = frozenset()  # 临时减重量的那几天（§547）

    def steady(self, exercise: str, logs: Sequence[WorkoutLog]) -> Sequence[WorkoutLog]:
        """"上次"照哪些记录算：临时减重量那几天练的不算，到期才回得到原来的重量；除了那几天没练过的，只好照那几天。"""
        kept = [x for x in logs if x.day not in self.light]
        return kept if _last(exercise, kept, self.today) is not None else logs

    def eased(self, exercise: str) -> tuple[float, PlanItem, PlanItem] | None:
        """没停练、但他确认过这几天减重量：（按几成，原计划那一项，临时调整后的那一项）。"""
        k = key(exercise)
        r = cut_of(self.loads.get(k, ""), None)
        if r is None or _last(exercise, [x for x in self.trained if x.day not in self.light], self.today) is None:
            return None  # 只在减量那几天练过：记录里已经是轻的，不再减
        return (r, *self.items[k])

    def off(self, exercise: str) -> Off | None:
        return off(exercise, self.trained, self.today)

    def cut(self, exercise: str, last: float | None) -> float | None:
        return cut_of(self.loads.get(key(exercise), ""), last)


def back_of(today: date, trained: Sequence[WorkoutLog], plan: Plan | None = None, temps: Sequence[Any] = ()) -> Back:
    """temps：他确认过的临时调整。往后一周里每个动作先碰到的那次，重量和原计划写的不一样的记下来。"""
    from ironm_agent.plan_layers import plan_on

    loads: dict[str, str] = {}
    items: dict[str, tuple[PlanItem, PlanItem]] = {}
    if plan is not None and any(not t.shift for t in temps):
        old = {key(x.exercise): x for s in plan.sessions for x in s.items}
        base = {k: x.load for k, x in old.items()}
        for d in (today + timedelta(days=i) for i in range(7)):
            s = (plan_on(plan, temps, d) or plan).session_on(d)
            for x in s.items if s is not None else ():
                loads.setdefault(key(x.exercise), x.load)
                items.setdefault(key(x.exercise), (old.get(key(x.exercise), x), x))
        loads = {k: v for k, v in loads.items() if v and v != base.get(k)}
    return Back(today, trained, loads, items, light_days(temps))


def light_days(temps: Sequence[Any]) -> frozenset[date]:
    """他确认过的临时调整里，哪几天是减了重量练的（§547）。"""
    from ironm_agent.plan_ops import parse_ops

    out: set[date] = set()
    for t in temps:
        cuts = [o for o in parse_ops(list(t.ops)) or () if o.kind == "reduce" and o.cut != "sets"]
        days = (t.start + timedelta(days=i) for i in range((t.end - t.start).days + 1))
        out |= {d for d in days if any(o.day in (None, d.isoweekday()) for o in cuts)}
    return frozenset(out)


def tenths(ratio: float) -> str:
    n = max(1, min(9, round(ratio * 10)))
    return "一半" if n == 5 else f"{'一二三四五六七八九'[n - 1]}成"


def eased_why(ratio: float, kg: float) -> str:
    return f"这几天按{tenths(ratio)}练，平时 {kg:g} 公斤"


def before(exercise: str, logs: Sequence[WorkoutLog], today: date) -> float | None:
    """停练回来还没回到原来的：停之前最重那组多重；没停过、已经回到、回来太久了的是 None。"""
    k = key(exercise)
    top: dict[date, float] = {}
    for x in logs:
        for it in x.items if x.done and x.day <= today else ():
            if not it.cut and key(it.exercise) == k:
                kg = max((s.weight_kg or 0 for s in it.performed()), default=0)
                if kg:
                    top[x.day] = max(top.get(x.day, 0), kg)
    days = sorted(top, reverse=True)
    for new, old in pairwise(days):
        if (days[0] - new).days > CLIMB_DAYS:
            return None
        if top[days[0]] < top[old] and off(exercise, [x for x in logs if x.day < new], new) is not None:
            return top[old]
    return None


def up_to(last: float, was: float) -> float:
    """没回到原来时一次最多加到多少：上次加停之前的两成，不超过停之前的；照平常的一成更多就按一成。"""
    return max(last * 1.1, min(was, last + was * UP_BACK))
