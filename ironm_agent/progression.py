"""下次目标（spec [2026-10-23] §132、§163 需求 6）：每个动作下次练多重、几次、几组。

只由管家定：练完后叫醒管家定（next_targets），代码只核对上下限（加重一次不超过一成〔K03〕、减重不超过三成、
有重量的不去掉、没重量的不新加）。管家没定、或定的已经不适用（之后又记了、改了计划），下次照上次实际做的
重量和次数，不按规则算进阶。不调用模型；只看填了每组次数（或"3 组 × 8 次"这样能展开）的记录。
停练回来（§525）：停之前定的不算数，管家没重新定时按 comeback 打折；这段时间能减到一半、回来时一次能多加一点。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from ironm_agent.comeback import Back, Off, eased_why, fewer, lighter, up_to
from ironm_agent.gear import BAR_STEP, fits, step_down, step_kg, too_heavy
from ironm_agent.gear_words import steps_text
from ironm_agent.protools.movement import same
from ironm_agent.training import Plan, PlanItem, SetDone, WorkoutLog

type Action = Literal["up", "more", "hold", "down"]

UP_MAX = 0.10  # 管家定的一次最多加多少〔K03〕
DOWN_MAX = 0.30  # 管家定的一次最多减多少（§132）
REPS_CAP = 30  # 管家定的每组次数上限（§132）
_REPS_ONLY = re.compile(r"\d+(?:\s*[-–~～到至]\s*\d+)?")
_NUM = re.compile(r"\d+")
_RANGE = re.compile(r"(\d+)\s*(?:[-–~～到至]\s*(\d+))?")


@dataclass(frozen=True)
class Target:
    exercise: str
    sets: int
    reps: str
    weight_kg: float | None
    action: Action
    why: str
    by: str = "last"  # coach：管家定的（§132）；last：管家没定，照上次（§163 需求 6）；back：停练回来先打折（§525）；temp：他确认过这几天减重量（§547）

    def text(self) -> str:
        w = f"{self.weight_kg:g} 公斤 × " if self.weight_kg else ""
        return f"{w}{self.reps} 次 × {self.sets} 组"

    def line(self) -> str:
        who = "〔管家定的〕" if self.by == "coach" else ""
        return f"{self.exercise} 下次 {self.text()}（{self.why}）{who}"


def rep_range(reps: str) -> tuple[int, int] | None:
    """计划里的次数："8–12" → (8, 12)，"10" → (10, 10)；按秒、分钟、距离计的不算。"""
    if re.search(r"秒|分钟|米|公里", reps):
        return None
    m = _RANGE.search(reps)
    if m is None:
        return None
    lo = int(m.group(1))
    hi = int(m.group(2)) if m.group(2) else lo
    return (lo, hi) if 0 < lo <= hi else None


def _same(a: str, b: str) -> bool:
    return a == b or same(a, b)  # §328 需求 5


def history(exercise: str, logs: Sequence[WorkoutLog], *, every: bool = False,
            cut: bool = False) -> list[tuple[date, list[SetDone]]]:  # fmt: skip
    """这个动作最近几次（新的在前）每个正式组做了多少；every：热身、递减也带上（预填用，§519）。
    cut：做到一半换掉的也算上；平常不算，下次重量不因为那次换掉而变（§536）。"""
    out = []
    for log in sorted((x for x in logs if x.done), key=lambda x: x.day, reverse=True):
        for it in log.items:
            if (cut or not it.cut) and _same(it.exercise, exercise) and (sets := it.performed()):
                out.append((log.day, list(it.done_sets) if every and it.done_sets else sets))
                break
    return out


def _fmt(x: float) -> str:
    return f"{x:g}"


def last_target(item: PlanItem, logs: Sequence[WorkoutLog]) -> Target | None:
    """管家没定（或定的已经不适用）时的下次目标：照上次实际做的重量和次数，不算进阶（§163 需求 6）。
    重量取上次最重的一组，次数取那个重量下做到的次数，组数照计划；按秒、分钟、距离计的、没记过的为 None。"""
    if rep_range(item.reps) is None:
        return None
    seen = latest(item.exercise, logs)
    if seen is None:
        return None
    day, w = seen
    done = [x for log in logs if log.done and log.day == day for it in log.items
            if _same(it.exercise, item.exercise) for x in it.performed()]  # fmt: skip
    at = [x.reps for x in done if (x.weight_kg or None) == w and x.reps]
    if not at:
        return None
    lo, hi = min(at), max(at)
    reps = str(lo) if lo == hi else f"{lo}–{hi}"
    return Target(
        item.exercise,
        item.sets,
        reps,
        w,
        "hold",
        f"照上次：{day.month}月{day.day}日做的",
        by="last",
    )


def back_target(item: PlanItem, back: Back, off: Off, steps: Sequence[float] = ()) -> Target | None:
    """停练回来、管家还没定：上次的重量打折，没重量的减次数，组数照计划（§525 需求 4）。
    他确认过的临时调整已经减了重量的，按那个减，不减第二次。"""
    t = last_target(item, back.steady(item.exercise, back.trained))
    if t is None:
        return None
    cut = back.cut(item.exercise, t.weight_kg)
    ratio, why = cut or off.ratio, off.say(cut)
    if not t.weight_kg:
        return replace(t, reps=_NUM.sub(lambda m: str(fewer(int(m.group()), ratio)), t.reps), action="down", why=why, by="back")
    kg = lighter(t.weight_kg, ratio, steps)
    if kg is None:
        why = f"{off.head()}；{too_heavy(steps, '打完折')}"
    return replace(t, weight_kg=kg, action="down", why=why, by="back")


def coach_target(
    item: PlanItem, logs: Sequence[WorkoutLog], decided: Mapping[str, Decided] | None, off: Off | None = None
) -> Target | None:
    """管家按最新一次记录定的下次目标（§132）；没定过、之后又有新记录、改了计划的为 None。
    off：停练回来时，只有回来以后按现在这个停法定的才算数（§525 需求 2）。"""
    d = (decided or {}).get(item.exercise)
    seen = latest(item.exercise, logs)
    if d is None or seen is None or d.off != (off.ratio if off else None) or not d.holds(item, logs):
        return None
    last = seen[1]
    move: Action = ("up" if d.weight_kg and last and d.weight_kg > last
                    else "down" if d.weight_kg and last and d.weight_kg < last else "hold")  # fmt: skip
    return Target(
        item.exercise,
        d.sets,
        d.reps,
        d.weight_kg,
        move,
        d.why or "管家按这次的记录定的",
        by="coach",
    )


class Decided(BaseModel):
    """管家练完后定的一个动作的下次目标（§132）。after、mark、plan 记着它依据的是哪天、那天记了哪些组、
    当时计划的组次：同一天又记了、删了重记、改了计划，都对不上，照上次（§163 需求 6）。"""

    exercise: str
    sets: int = Field(ge=1, le=10)
    reps: str = Field(min_length=1, max_length=20)
    weight_kg: float | None = Field(default=None, ge=0, le=500)
    why: str = Field(default="", max_length=120)
    after: date
    mark: str = ""
    plan: str = ""
    off: float | None = None  # 停练回来时定的：当时该按几成（§525）；停得更久、换了一档就要重新定

    def holds(self, item: PlanItem, logs: Sequence[WorkoutLog]) -> bool:
        """还算数：依据的就是这个动作最近一次的记录，计划的组次也没改。"""
        seen = latest(item.exercise, logs)
        return (seen is not None and self.after == seen[0] and self.plan == plan_mark(item)
                and self.mark == day_mark(item.exercise, logs, seen[0]))  # fmt: skip


def plan_mark(item: PlanItem) -> str:
    return f"{item.sets}×{item.reps}"


def day_mark(exercise: str, logs: Sequence[WorkoutLog], day: date) -> str:
    """那天这个动作记下的每组（几条记录合在一起，顺序无关）：同一天又记了或改了，标记就变。"""
    rows = []
    for log in logs:
        if log.done and log.day == day:
            for it in log.items:
                if _same(it.exercise, exercise):
                    rows += [f"{x.weight_kg or 0:g}x{x.reps}" for x in it.performed()]
    return ",".join(sorted(rows))


def latest(exercise: str, logs: Sequence[WorkoutLog]) -> tuple[date, float | None] | None:
    """这个动作最近一次记了每组的那天和那天最重的一组（同一天几条记录一起看，没有重量为 None）。"""
    hist = history(exercise, logs)
    if not hist:
        return None
    day = hist[0][0]
    weights = [x.weight_kg for log in logs if log.done and log.day == day for it in log.items
               if _same(it.exercise, exercise) for x in it.performed() if x.weight_kg]  # fmt: skip
    return day, (max(weights) if weights else None)


SETS_STEP = 1  # 一次最多加几组（§334 需求 7，经验）


def check_decided(item: PlanItem, d: Decided, last: float | None, *, full: bool | None = None,
                  despite: bool = False, steps: Sequence[float] = (), off: Off | None = None,
                  was: float | None = None, held: str = "") -> str:  # fmt: skip
    """管家定的下次目标过不过得了代码这一关（§132）；过了返回空字符串，否则返回退回的原因。
    full：最近两次每组是否都做满（None 是看不出）；没都做满却加重，要写明为什么（despite，§334 需求 7）。
    steps：他家里有的哑铃、壶铃档位，空的不限（§521）。
    §525：off 停练回来、还没练；was 回来了、还没到停之前的重量，held 是这次为什么不能加（没做满、说了疼）。"""
    if not _same(item.exercise, d.exercise):
        return f"{d.exercise} 不在当前计划里"
    if not d.why.strip():
        return "要写原因（像当面对他说）"
    if rep_range(item.reps) is None:  # 按秒、分钟、距离计的：次数照计划
        if d.reps != item.reps:
            return f"这个动作按「{item.reps}」计，次数照计划写"
    elif (
        not _REPS_ONLY.fullmatch(d.reps) or (rng := rep_range(d.reps)) is None or rng[1] > REPS_CAP
    ):
        return f"次数要写成 8–12 或 10 这样（不超过 {REPS_CAP} 次）"
    if last and not d.weight_kg:
        return f"上次用了 {_fmt(last)} 公斤，重量不能去掉；要减重写具体公斤"
    if d.weight_kg and last and off and d.weight_kg > last + 1e-9:
        return f"停练回来只减不加，不超过上次的 {_fmt(last)} 公斤"
    if d.weight_kg and last and held and d.weight_kg > last + 1e-9:
        return f"{held}，先别加重"
    if d.weight_kg and last and was and d.weight_kg > up_to(last, was) + 1e-9:
        return f"还没回到停之前的 {_fmt(was)} 公斤，这次最多到 {_fmt(up_to(last, was))} 公斤"
    step = step_kg(item.exercise)
    # 杠铃轻的时候一档就超过一成（20 加一档是 22.5）：最近两次都做满才放行这一档（§546）
    one_up = bool(last and full and not steps and step == BAR_STEP and d.weight_kg and d.weight_kg <= last + BAR_STEP + 1e-9)
    if d.weight_kg and last and not was and not one_up and d.weight_kg > last * (1 + UP_MAX) + 1e-9:
        return f"一次加重不超过上次重量（{_fmt(last)} 公斤）的一成〔K03〕"
    if d.weight_kg and not steps and not fits(item.exercise, d.weight_kg, last):
        return f"{_fmt(d.weight_kg)} 公斤配不出来，这个动作按 {_fmt(step)} 公斤一档写"
    if steps and d.weight_kg and d.weight_kg not in steps:
        return f"他只有 {steps_text(steps)}的，重量只能用这几档；下一档超过一成就先加次数"
    floor = last * (0.5 if off else 1 - DOWN_MAX) if last else 0
    if off and last:  # 落到 2.5 的整数倍会比一半略低，也算到一半
        floor = min(floor, lighter(last, 0.5) or floor)
    near = step_down(steps, floor if off else last) if steps and last else None  # 上次的重量他没有：退到有的那档不算减太多
    if d.weight_kg and last and off and d.weight_kg < floor - 1e-9 and d.weight_kg != near:
        return f"停练回来最多减到停之前（{_fmt(last)} 公斤）的一半"
    if d.weight_kg and last and not off and d.weight_kg < floor - 1e-9 and d.weight_kg != near:
        return f"一次减重不超过上次重量（{_fmt(last)} 公斤）的三成；不舒服到要减更多就先停这个动作、问他"
    if d.weight_kg and not last:
        return "上次没用重量，这里不新加重量（要加先改计划）"
    if off and d.sets > item.sets:
        return f"停练回来组数照计划的 {item.sets} 组"
    if d.sets > item.sets + SETS_STEP:
        return f"计划 {item.sets} 组，一次最多加 {SETS_STEP} 组"
    if d.weight_kg and last and not was and d.weight_kg > last + 1e-9 and full is False and not despite:
        return "最近两次没都做满计划的次数，先别加重；确实要加，在 despite 里写为什么"
    return ""


def targets(
    plan: Plan | None, logs: Sequence[WorkoutLog], decided: Mapping[str, Decided] | None = None, tiers: Any = None,
    back: Back | None = None,
) -> dict[str, Target]:
    """计划里每个动作的下次目标（同名动作只算一次）。管家按最新一次记录定过的用它的（§132），
    没定过、之后又有新记录的照上次（§163 需求 6）。tiers（gear.Tiers）：重量落到他家里有的那档（§521）。
    back（comeback.back_of）：停练回来的先打折（§525）；不给就不看停没停。"""
    out: dict[str, Target] = {}
    for s in plan.sessions if plan else ():
        for item in s.items:
            if item.exercise in out:
                continue
            steps = tiers.of(item.exercise) if tiers else ()
            if back is not None and (off := back.off(item.exercise)) is not None:
                t = resting_target(item, back, off, decided, steps)
                if t is not None:
                    out[item.exercise] = t if t.by == "back" else _on_step(t, steps)
                continue
            seen = back.steady(item.exercise, logs) if back is not None else logs
            if (t := coach_target(item, seen, decided) or last_target(item, seen)) is not None:
                eased = back.eased(item.exercise) if back is not None else None
                out[item.exercise] = eased_target(t, eased, steps) if eased and t.weight_kg else _on_step(t, steps)
    return out


def eased_target(t: Target, eased: tuple[float, PlanItem, PlanItem], steps: Sequence[float] = ()) -> Target:
    """他确认过这几天减重量（§547）：平时的重量乘几成，组数照临时调整后的。"""
    ratio, _, now = eased
    kg, why = lighter(t.weight_kg or 0, ratio, steps), eased_why(ratio, t.weight_kg or 0)
    if kg is None:
        why = f"{why}；{too_heavy(steps, '减完')}"
    return replace(t, weight_kg=kg, sets=now.sets, action="down", why=why, by="temp")


def resting_target(item: PlanItem, back: Back, off: Off, decided: Mapping[str, Decided] | None,
                   steps: Sequence[float] = ()) -> Target | None:  # fmt: skip
    """停练回来的下次目标：他确认过的临时调整已经减了重量的照它，再是管家重新定的，都没有就打折（§525）。
    训练页、首页、对话都从这里取，才是同一个重量。"""
    trained = back.steady(item.exercise, back.trained)
    seen = latest(item.exercise, trained)
    cut = back.cut(item.exercise, seen[1] if seen else None)
    if cut is None and (t := coach_target(item, trained, decided, off)) is not None:
        return t
    return back_target(item, back, off, steps)


def _on_step(t: Target, steps: Sequence[float]) -> Target:
    if not steps or not t.weight_kg or t.weight_kg in steps:
        return t
    kg = step_down(steps, t.weight_kg)
    why = f"{t.why}；你没有 {_fmt(t.weight_kg)} 公斤的" if kg else f"{t.why}；{too_heavy(steps, '上次')}"
    return replace(t, weight_kg=kg, why=why, action="down" if kg else "hold")


def target_lines(
    plan: Plan | None,
    logs: Sequence[WorkoutLog],
    today: date,
    decided: Mapping[str, Decided] | None = None,
    tiers: Any = None,
    back: Back | None = None,
) -> list[str]:
    """共享档案里的下次目标：今天有训练只列今天的动作；今天不练列下一次要练的那天的（§383：以前按计划顺序
    列全部、最多 8 个，四练的上肢 B 被截掉，模型拿上肢 A 的重量顶）；一周里都排不到才列全部。"""
    found = targets(plan, logs, decided, tiers, back)
    s = plan.session_on(today) if plan else None
    which = ""
    if s is None and plan is not None:
        nxt = next(((d, x) for k in range(1, 8) if (x := plan.session_on(d := today + timedelta(days=k)))), None)
        if nxt is not None:
            s = nxt[1]
            which = f"今天不练，下一次是周{'一二三四五六日'[nxt[0].weekday()]}的「{s.name}」；"
    names = [x.exercise for x in s.items] if s else list(found)
    shown = [found[n].line() for n in dict.fromkeys(names) if n in found][:8]
    off = back is not None and any(back.off(n) for n in found)
    eased = any(t.by == "temp" for t in found.values())
    if off:  # 停之前多重在很久以前的记录里，档案别处看不到：他问别的动作时也要答得出同一个数（§525 需求 7）
        shown += [f"{n} 下次 {found[n].text()}" for n in found if n not in names]
    return (
        [f"下次目标（{which}管家练完后定的标了出来，其余照上次的重量和次数"
         f"{'；他停练了刚回来，这些重量都已经减过，照这个说，不再减第二次' if off else '；他确认过这几天减重量，标了「这几天按几成」的已经减过，照这个说' if eased else ''}）：" + "；".join(shown)]
        if shown
        else []
    )


DONE_PLAIN = "练完了，好好恢复。"


def _did(sets: Sequence[SetDone]) -> list[SetDone]:
    """真做了的组：次数是 0 的（试了没起来）不算。"""
    return [x for x in sets if x.reps > 0]


def _last_time(exercise: str, logs: Sequence[WorkoutLog]) -> tuple[list[SetDone], bool] | None:
    """这个动作上一次（最近的一天）做了的组，同一天几条一起看；第二项：是不是都按组记了实际做的（不是照计划打卡）。"""
    days = sorted({x.day for x in logs if x.done}, reverse=True)
    for day in days:
        items = [it for x in logs if x.done and x.day == day for it in x.items if _same(it.exercise, exercise)]
        sets = _did([s for it in items for s in it.performed()])
        if sets:
            return sets, all(it.done_sets for it in items)
    return None


def progress_line(logs: Sequence[WorkoutLog], today: date) -> str:
    """练完那一句（spec §188 需求 2）：今天练到的动作里，和上次比最明显的一点进步；没得比就说练完了。

    先看最重一组重了多少（重得最多的那个动作）；重量一样再看那个重量下多做了几次——
    次数只在两次都按组记了实际做的时才比（直接打卡照计划记的次数不算）。0 次的组不算。只用记录里的数，不调用模型。
    """
    before = [x for x in logs if x.done and x.day < today]
    heavier: tuple[float, str] | None = None
    more: tuple[int, str] | None = None
    seen: set[str] = set()
    for log in (x for x in logs if x.done and x.day == today):
        for it in log.items:
            if it.exercise in seen:
                continue
            seen.add(it.exercise)
            today_items = [y for x in logs if x.done and x.day == today for y in x.items if _same(y.exercise, it.exercise)]
            now = _did([s for y in today_items for s in y.performed()])
            past = _last_time(it.exercise, before)
            if not now or past is None:
                continue
            was, was_actual = past
            w_now = max((s.weight_kg or 0.0) for s in now)
            w_was = max((s.weight_kg or 0.0) for s in was)
            if w_now > w_was and w_was > 0:
                if heavier is None or w_now - w_was > heavier[0]:
                    heavier = (w_now - w_was, it.exercise)
            elif w_now == w_was and was_actual and all(y.done_sets for y in today_items):
                r_now = max(s.reps for s in now if (s.weight_kg or 0.0) == w_now)
                r_was = max(s.reps for s in was if (s.weight_kg or 0.0) == w_was)
                if r_now > r_was and (more is None or r_now - r_was > more[0]):
                    more = (r_now - r_was, it.exercise)
    if heavier is not None:
        return f"{heavier[1]}比上次多 {_fmt(heavier[0])} 公斤。"
    if more is not None:
        return f"{more[1]}比上次多做了 {more[0]} 次。"
    return DONE_PLAIN
