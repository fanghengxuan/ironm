"""计划分三层（spec [2026-10-23] §163 需求 2）：基础计划 + 临时调整 + 今天的版本。

临时调整是他确认过的、带开始和结束日期的一组改法（出差这三天换哑铃版、病后这一周减量……），存成预览卡片
（kind "temp"），他点确认才生效，确认后能撤销；没确认的过了开始日期作废。哪天在有效期里，那天的计划就是
基础计划套上这些改法；过了结束日期自动回到基础计划。改法每次读的时候重新套到当前的基础计划上：基础计划
后来改了、套不上的那条就不算（不替他猜）。只是机制，不判断要不要调——那是管家的事。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ironm_agent.training import Plan

_log = logging.getLogger("ironm_agent.plan_layers")

MAX_DAYS = 28  # 临时调整最长多久（再长就是改基础计划了）


@dataclass(frozen=True)
class Temp:
    id: str
    start: date
    end: date
    why: str
    ops: tuple[dict[str, Any], ...]
    lines: tuple[str, ...] = ()
    shift: tuple[date, date] | None = None  # 他自己把哪天的那次挪到哪天（§528）；管家出的临时调整没有
    root: str = ""  # 做这份临时调整时那条计划链的编号；换了新排的计划就不再套（撤销新计划后又回来）

    def covers(self, day: date) -> bool:
        return self.start <= day <= self.end

    def line(self) -> str:
        span = f"{self.start.month}月{self.start.day}日" + (
            f"–{self.end.month}月{self.end.day}日" if self.end != self.start else ""
        )
        return f"{span}{('（' + self.why + '）') if self.why else ''}：{'；'.join(self.lines) or '按改法'}"


def of_draft(d: Any) -> Temp | None:
    """确认过的临时调整预览 → Temp；内容不对的不要。"""
    t = (getattr(d, "content", None) or {}).get("temp") or {}
    try:
        start, end = date.fromisoformat(str(t["start"])), date.fromisoformat(str(t["end"]))
    except (KeyError, ValueError):
        return None
    ops = tuple(x for x in t.get("ops") or [] if isinstance(x, dict))
    if not ops or end < start:
        return None
    try:
        shift = (date.fromisoformat(str(t["shift"][0])), date.fromisoformat(str(t["shift"][1]))) if t.get("shift") else None
    except (KeyError, IndexError, TypeError, ValueError):
        shift = None
    return Temp(str(d.id), start, end, str(t.get("why") or ""), ops, tuple(str(x) for x in t.get("lines") or []),
                shift, str(t.get("root") or ""))  # fmt: skip


def active(temps: Sequence[Temp], day: date) -> list[Temp]:
    return [t for t in temps if t.covers(day)]


def plan_on(plan: Plan | None, temps: Sequence[Temp], day: date) -> Plan | None:
    """这一天实际的计划：基础计划套上这天在有效期里的临时调整（按确认的先后）；套不上的跳过。"""
    from ironm_agent.plan_ops import Conflict, apply, parse_ops

    if plan is None:
        return None
    if any(t.shift for t in temps):
        return _by_date(plan, temps, day)
    out = plan
    for t in active(temps, day):
        ops = parse_ops(list(t.ops))
        if not ops:
            continue
        try:
            got = apply(out, ops)
        except Conflict:
            _log.info("temp skipped: conflict")
            continue
        if got.done:
            out = got.plan
    return out


def _by_date(plan: Plan, temps: Sequence[Temp], day: date) -> Plan:
    """有自己挪过的（§528）：一天一天摆在日历上，按确认的先后走一遍，返回 day 这一周的计划。
    只按星期几套会错：前一次挪动不管 day 这天，后一次就看不到那天已经空出来了，会对调或者丢一次。"""
    from ironm_agent.plan_ops import Conflict, apply, parse_ops

    monday = day - timedelta(days=day.weekday())
    lo, hi, use = monday, monday + timedelta(days=6), []
    for t in reversed(temps):  # 只留影响得到这一周的：从后往前，挪动牵到的日子也算进来
        if t.start <= hi and t.end >= lo:
            use.append(t)
            lo, hi = min(lo, *(t.shift or (lo,))), max(hi, *(t.shift or (hi,)))
    lo, hi = lo - timedelta(days=lo.weekday()), hi + timedelta(days=6 - hi.weekday())
    dates = [lo + timedelta(days=i) for i in range((hi - lo).days + 1)]
    at = {d: plan.session_on(d) for d in dates}

    def week(first: date) -> Plan:
        got = [(d, at[d]) for d in (first + timedelta(days=i) for i in range(7))]
        return plan.model_copy(update={"sessions": [s.model_copy(update={"day": d.isoweekday()}) for d, s in got if s]})

    for t in reversed(use):
        if t.shift:
            src, dst = t.shift
            if at[src] is None or at[dst] is not None:  # 前面的撤销了、计划改了，对不上：这次不算
                continue
            moved = at[src]
            at.update({d: s for d, s in ((dst, moved), (src, None)) if t.covers(d)})
            continue
        ops = parse_ops(list(t.ops))
        for first in dates[::7]:
            if not ops or not any(t.covers(first + timedelta(days=i)) for i in range(7)):
                continue
            try:
                got = apply(week(first), ops)
            except Conflict:
                _log.info("temp skipped: conflict")
                continue
            if got.done:
                at.update({d: got.plan.session_on(d) for d in (first + timedelta(days=i) for i in range(7)) if t.covers(d)})
    return week(monday)


def stacked(plan: Plan, temps: Sequence[Temp], start: date, end: date) -> Plan:
    """新的临时调整要和哪版计划比：基础计划套上和它日期有重叠的、已经确认的临时调整（复核 11-05）。
    检查用这一版，免得两份临时调整叠在一起才出问题（比如两份各删一天，叠起来一周只剩一天）。"""
    from ironm_agent.plan_ops import Conflict, apply, parse_ops

    out = plan
    for t in temps:
        if t.start > end or t.end < start:
            continue
        ops = parse_ops(list(t.ops))
        try:
            got = apply(out, ops) if ops else None
        except Conflict:
            continue
        if got is not None and got.done:
            out = got.plan
    return out


def content(
    start: date, end: date, why: str, applied: Any, lines: Sequence[str], root: str = ""
) -> dict[str, Any]:
    """存进预览卡片的内容：网页沿用训练记录那种卡片（标题、一句说明、几行）。"""
    from ironm_agent.plan_ops import describe

    span = f"{start.month}月{start.day}日" + (f"到{end.month}月{end.day}日" if end != start else "")
    return {
        "title": "临时调整",
        "headline": f"{span}这样练，之后回到原计划" + (f"：{why}" if why else ""),
        "items": list(lines),
        "temp": {"start": start.isoformat(), "end": end.isoformat(), "why": why,
                 "ops": describe(applied)["ops"], "lines": list(lines), "root": root},
    }  # fmt: skip


async def load(store: Any, user_id: str) -> list[Temp]:
    """他确认过、还没撤销的临时调整，只要做在当前这条计划链上的：后来确认了一份新排的计划，旧计划上的临时调整
    不再套（撤销新计划、回到旧的，又会套上）；按操作改的计划还是同一条链（复核 11-05）。读不到当作没有。"""
    try:
        drafts = await store.temps(user_id)
        stored = await store.plan(user_id) if drafts else None
    except Exception as e:
        _log.warning("temps unavailable: error_type=%s", type(e).__name__)
        return []
    line = stored.line_id if stored is not None else ""
    return [t for t in (of_draft(d) for d in drafts) if t is not None and (not t.root or t.root == line)]
