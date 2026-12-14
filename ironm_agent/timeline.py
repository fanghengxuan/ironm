"""时间线（spec [2026-10-23] §97）：把最近一段时间散在各处的事按日期排在一起，只读。

来源：生病记录（开始、好了）、记忆里的伤病和近期事件（发生的那天、到哪天、不再适用，§286）、说疼的部位、
训练记录和没练的原因、管家的调整（调了什么、原因、到期核对的效果）、每天吃了多少、身体数据（睡眠、心率、
HRV、步数、体重、血压、体脂、腰围）和化验（§289）；最后写哪几天什么记录都没有。用来回答"上周为什么给我减量了""这个月发生了什么"。
读不到的那一类跳过；日志只记条数。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import date, timedelta
from typing import Any

_log = logging.getLogger("ironm_agent.run")

DEFAULT_DAYS, MAX_DAYS, MAX_LINES = 28, 90, 80
_KINDS = {"injury": "伤病", "special": "特殊情况", "event": "近期的事"}

SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "timeline",
        "description": (
            "查这个人最近一段时间发生了什么：生病和好了、伤病和近期的事、说疼的部位、训练记录和没练的原因、管家做过的调整（原因和效果）、"
            "计划哪天换的、改过什么、每天吃了多少、每天的睡眠心率步数体重血压、化验；也写哪几天什么记录都没有。"
            '问"为什么最近状态差""膝盖怎么又疼了"这类要把几件事对起来看的，也用它。'
            '回答"上周为什么给我减量了""这个月怎么样""最近发生了什么""我的计划上次什么时候改的"时用。'
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "days": {"type": "integer", "description": "往前看几天，默认 28，最多 90"}
            },
        },
    },
}


def _md(d: date) -> str:
    return f"{d.month}月{d.day}日"


async def _safely(what: str, coro: Awaitable[Any]) -> Any:
    try:
        return await coro
    except Exception as e:  # 某一类读不到：跳过，其余照常
        _log.info("timeline part unavailable: part=%s error_type=%s", what, type(e).__name__)
        return None


def build(
    today: date,
    days: int,
    *,
    illness: Sequence[Any] = (),
    memory: Sequence[Any] = (),
    pains: Sequence[tuple[str, date]] = (),
    workouts: Sequence[Any] = (),
    changes: Sequence[Any] = (),
    plans: Sequence[tuple[date, str]] = (),
    meals: Sequence[Any] = (),
    readings: Any = None,
    blanks: bool = False,
) -> list[str]:
    """按日期排好的时间线（新的在后）。plans 是计划的改动（哪天、换了还是改了什么，§230）。
    readings 是 mirobody 读好的身体数据（metrics.Readings）：每天一行睡眠、心率、步数、体重等，化验按出报告那天（§289）。
    blanks 时最后一行写哪几天什么记录都没有（§289）：那几天的情况不知道，不能当成没发生。"""
    from ironm_agent.latest import shadowed
    from ironm_agent.memory_store import happened

    start = today - timedelta(days=days - 1)
    gone = shadowed(
        memory
    )  # 被同一件事更近的说法替换的：照样列出当时说过，但不写到哪天为止（§113）
    rows: list[tuple[date, int, str]] = []
    for ep in illness:
        if start <= ep.started <= today:
            rows.append((ep.started, 0, f"说{ep.what()}"))
        if ep.ended is not None and start <= ep.ended <= today:
            rows.append((ep.ended, 0, f"{ep.what()}好了"))
    for x in memory:
        if x.category not in _KINDS:
            continue
        said = happened(x) or x.created.astimezone().date()  # 补说的以前的事排在发生的那天（§286）
        if start <= said <= today:
            until = f"，到{_md(x.until)}" if x.until is not None and x.id not in gone else ""
            later = "（后来说法变了）" if x.id in gone and x.status == "active" else ""
            rows.append((said, 1, f"{_KINDS[x.category]}：{x.content}{until}{later}"))
        ended = x.updated.astimezone().date()
        if x.status != "active" and start <= ended <= today:
            rows.append((ended, 1, f"{_KINDS[x.category]}不再适用：{x.content}"))
    for part, d in pains:
        if start <= d <= today:
            rows.append((d, 2, f"说{part}疼"))
    for log in workouts:
        if not (start <= log.day <= today):
            continue
        if log.done:
            rows.append((log.day, 3, "练了：" + log.line().split(" ", 1)[-1]))
        elif getattr(log, "rest", None) is not None:  # 没练的那天和原因（出差、生病、忙，§289）
            rows.append((log.day, 3, log.line().split(" ", 1)[-1]))
    seen: set[tuple[str, date, str]] = set()
    for c in changes:
        k = (c.key, c.day, c.after)
        if (
            k in seen
            or c.change not in ("added", "changed", "declined")
            or not (start <= c.day <= today)
        ):
            continue
        seen.add(k)
        if c.change == "declined":
            rows.append((c.day, 4, f"管家的调整被撤销：{c.after}"))
            continue
        why = f"（原因：{c.why}）" if c.why else ""
        effect = f"；效果：{c.outcome}" if c.outcome else ""
        rows.append((c.day, 4, f"管家：{c.after}{why}{effect}"))
    rows += [(d, 5, text) for d, text in plans if start <= d <= today]
    by_day: dict[date, list[Any]] = {}  # 每天吃了多少（§261）：一天一行
    for m in meals:
        if start <= m.day <= today and getattr(m, "deleted", None) is None:
            by_day.setdefault(m.day, []).append(m)
    for d, ms in by_day.items():
        kcal = round(sum(m.meal.macros.kcal for m in ms))
        protein = round(sum(m.meal.macros.protein_g for m in ms))
        rows.append((d, 6, f"吃了 {len(ms)} 顿约 {kcal} 千卡、蛋白质 {protein} 克"))
    rows += body_rows(readings, start, today)
    rows.sort(key=lambda r: (r[0], r[1]))
    lines = [f"{_md(d)} {text}" for d, _, text in rows][-MAX_LINES:]
    if done := {x.day for x in workouts if x.done}:  # 练了几次由代码数（§395：模型自己数过先说 4 次又说 3 次）
        month, monday, week = today.replace(day=1), today - timedelta(days=today.weekday()), today - timedelta(days=6)
        def n(lo: date) -> int:
            return sum(1 for d in done if lo <= d <= today)

        mon = f"这个月（{_md(month)}起）{n(month)} 天，" if start <= month else ""  # 往前看得不够远就不数这个月
        lines.insert(0, f"（练了几天：{mon}这周（周一起）{n(monday)} 天，最近 7 天 {n(week)} 天；同一天练两次算一天）")
    blank = blank_days({d for d, _, _ in rows}, start, today) if blanks else ""
    if lines and blank:
        lines.append(f"（这几天什么记录都没有：{blank}。那几天的情况不知道，别当成没发生）")
    return lines


# 身体数据每天一行（§289）：(Readings 里的名字, 怎么写)；值是这一天的读数
_BODY: tuple[tuple[str, Callable[[float], str]], ...] = (
    ("sleep_hours", lambda v: f"睡 {v:.1f} 小时"),
    ("resting_hr", lambda v: f"静息心率 {v:.0f}"),
    ("hrv_sdnn", lambda v: f"HRV {v:.0f}"),
    ("hrv_rmssd", lambda v: f"HRV(RMSSD) {v:.0f}"),
    ("steps", lambda v: f"{v:.0f} 步"),
    ("weight", lambda v: f"体重 {v:g} 公斤"),
    ("body_fat", lambda v: f"体脂 {v:.1f}%"),
    ("waist", lambda v: f"腰围 {v:g} 厘米"),
    ("exercise_min", lambda v: f"运动 {v:.0f} 分钟"),
)


def body_rows(readings: Any, start: date, today: date) -> list[tuple[date, int, str]]:
    """身体数据按天合成一行；血压收缩、舒张写在一起；化验按报告那天。读不到的那一项跳过。"""
    if readings is None:
        return []
    by_day: dict[date, list[str]] = {}
    for name, say in _BODY:
        for d, v in getattr(readings, name, ()) or ():
            if start <= d <= today:
                by_day.setdefault(d, []).append(say(v))
    low = dict(getattr(readings, "diastolic", ()) or ())
    for d, v in getattr(readings, "systolic", ()) or ():
        if start <= d <= today and d in low:
            by_day.setdefault(d, []).append(f"血压 {v:.0f}/{low[d]:.0f}")
    out = [(d, 7, "身体数据：" + "、".join(bits)) for d, bits in by_day.items()]
    labs: dict[date, list[str]] = {}
    for lab in getattr(readings, "labs", ()) or ():
        if lab.day is not None and start <= lab.day <= today:
            labs.setdefault(lab.day, []).append(f"{lab.name} {lab.value}{lab.unit}" + (f"（{lab.verdict}）" if lab.verdict else ""))
    out += [(d, 8, "化验：" + "、".join(items)) for d, items in labs.items()]
    return out


def blank_days(seen: set[date], start: date, today: date) -> str:
    """窗口里什么记录都没有的日子，连着的写成一段（"11月5日–11月7日"）；今天还没过完不算。"""
    spans: list[tuple[date, date]] = []
    d = start
    while d < today:
        if d not in seen:
            if spans and spans[-1][1] == d - timedelta(days=1):
                spans[-1] = (spans[-1][0], d)
            else:
                spans.append((d, d))
        d += timedelta(days=1)
    return "、".join(_md(a) if a == b else f"{_md(a)}–{_md(b)}" for a, b in spans)


def tool(
    today: date,
    *,
    illness: Callable[[date], Awaitable[Sequence[Any]]] | None = None,
    memory: Sequence[Any] | Callable[[], Awaitable[Sequence[Any]]] = (),
    pains: Callable[[date], Awaitable[Sequence[tuple[str, date]]]] | None = None,
    workouts: Callable[[date], Awaitable[Sequence[Any]]] | None = None,
    changes: Callable[[], Awaitable[Sequence[Any]]] | None = None,
    plans: Callable[[], Awaitable[Sequence[tuple[date, str]]]] | None = None,
    meals: Callable[[date], Awaitable[Sequence[Any]]] | None = None,
    readings: Any = None,
) -> Any:
    """给管家的时间线工具（只读）。readings：这一轮已经读好的身体数据（§289），不另外再读。"""

    async def run(box: Any, args: Mapping[str, Any]) -> str:
        try:
            days = max(1, min(MAX_DAYS, int(args.get("days") or DEFAULT_DAYS)))
        except (TypeError, ValueError):
            days = DEFAULT_DAYS
        start = today - timedelta(days=days - 1)
        lines = build(
            today, days,
            illness=(await _safely("illness", illness(start)) if illness else None) or (),
            memory=(await _safely("memory", memory()) or () if callable(memory) else memory),  # 用到才取全部（§157）
            pains=(await _safely("pain", pains(start)) if pains else None) or (),
            workouts=(await _safely("workouts", workouts(start)) if workouts else None) or (),
            changes=(await _safely("coach", changes()) if changes else None) or (),
            plans=(await _safely("plans", plans()) if plans else None) or (),
            meals=(await _safely("meals", meals(start)) if meals else None) or (),
            readings=readings, blanks=True,
        )  # fmt: skip
        _log.info("timeline: days=%d lines=%d", days, len(lines))
        if not lines:
            return f"最近 {days} 天没有记下什么事。"
        return f"最近 {days} 天（按日期，新的在后）：\n" + "\n".join(lines)

    return run
