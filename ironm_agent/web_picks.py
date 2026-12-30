"""没有计划时直接挑一套就能练（spec [2026-10-23] §545）：照他存下的资料从方案库挑几套、换好动作、排好周几。不调用模型。

有症状、有病史、孕期这些先问医生的，不给方案；这一关在服务端，页面绕不过去。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ironm_agent.protools.templates import (
    GOALS,
    LEVELS,
    PEOPLE,
    Template,
    choose,
    draft,
    people_of,
    templates,
)
from ironm_agent.training import Plan, TrainingStore, plan_content
from ironm_agent.web import _draft_action, _verify, memory_store, training_store
from ironm_agent.web_more import PAIN, coach_later, plan_change_later

_log = logging.getLogger("ironm_agent.web")
router = APIRouter()
TRAINING: Any = Depends(training_store)
MEMORY: Any = Depends(memory_store)

SHOW = 3
OVER = 10  # 比他说的每次时长多出这么多分钟的不给（跑步那几次裁不短）
ONLY_FOR = {"comeback-4w", "hotel-30"}  # 停练回来、出差专用的，不在这里推
DAYS, MINUTES = 3, 60  # 没说过每周几天、每次多久时
SEE_DOCTOR = "这些情况先请医生看过再开始运动。"  # 和建档页同一句（§324）
ASK_DOCTOR = "开始练之前先问一下医生。"
NOT_ASKED = "有心脏病、高血压、怀孕，或运动时胸口发紧的，先问医生再练。"  # 安全题没答过的提醒一句


class UseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int | None = Field(default=None, ge=1, le=7)  # 用哪档天数；不给就按他说过的


@dataclass(frozen=True)
class Me:
    """挑方案用到的这个人的情况，全是他存下的。"""

    level: Any
    goal: Any
    age: int | None
    days: int
    weekdays: tuple[int, ...]
    minutes: int
    place: Any
    equipment: Any
    injured: tuple[str, ...]
    special: frozenset[str]
    note: str  # 不能给方案时跟他说的话；空的就能给
    screened: bool


def doctor_note(items: Sequence[Any], special: frozenset[str]) -> tuple[str, bool]:
    """（先问医生的话, 安全题答过没有）。年龄不算：60 岁以上、18 岁以下有专门的方案。"""
    from ironm_agent.gear import SCREENING
    from ironm_agent.special import MINOR, SENIOR

    live = [x for x in items if x.status == "active" and x.category == "special"]
    screens = [x.data or {} for x in live if x.key == SCREENING]
    if any(d.get("symptoms") for d in screens):
        return SEE_DOCTOR, True
    told = any(d.get("conditions") for d in screens) or any((x.data or {}).get("codes") for x in live)
    return (ASK_DOCTOR if told or special - {MINOR, SENIOR} else ""), bool(screens)


async def about(user_id: str, memory: Any, pain: Any) -> Me:
    from ironm_agent import gear, web
    from ironm_agent.casefile import risks
    from ironm_agent.facts import schedule_minutes
    from ironm_agent.latest import current
    from ironm_agent.special import flags
    from ironm_agent.web_plan import _limits

    equipment, injured, _, _ = await _limits(user_id, memory, pain)
    today = date.today()
    try:  # 读不到就不给，不能当成没有病史（§545 约束）
        items = await memory.items(user_id)
        snap = await web.snapshot_for(user_id)
        special = flags(snap.profile, risks(snap.readings, items, today), today)
    except Exception as e:
        _log.warning("plan picks unavailable: error_type=%s", type(e).__name__)
        raise HTTPException(503, "这次没读到你的资料，过一会儿再试") from e
    now = [x for x in current(items) if x.status == "active"]

    def last(category: str, field: str) -> Any:
        got = [(x.created, v) for x in now if x.category == category and (v := (x.data or {}).get(field))]
        return max(got, key=lambda t: t[0])[1] if got else None

    place = gear.read(items)["place"]
    place = place if place in ("gym", "home") else None
    if place == "home" and equipment is None:
        equipment = frozenset({"自重"})
    level, goal = last("level", "level"), snap.profile.goal if snap.profile else None
    note, screened = doctor_note(items, special)
    return Me(
        level=level if level in LEVELS else None, goal=goal if goal in GOALS else None,
        age=snap.profile.age(today) if snap.profile else None, days=last("schedule", "per_week") or DAYS,
        weekdays=tuple(last("schedule", "days") or ()), minutes=schedule_minutes(items) or MINUTES, place=place,
        equipment=equipment, injured=tuple(injured), special=special, note=note, screened=screened,
    )  # fmt: skip


def make(me: Me, t: Template, days: int) -> tuple[Plan, list[str]] | None:
    """按他的情况排好的这一套；排不出来、或碰到特殊人群的硬规则（§95）返回 None。"""
    from ironm_agent.special import plan_problems

    try:
        plan, changes = draft(t, days, goal=me.goal, equipment=me.equipment, injured=me.injured,
                              weekdays=me.weekdays, minutes=me.minutes, level=me.level or "none")  # fmt: skip
    except ValueError:
        return None
    return None if plan_problems(plan, me.special)[0] else (plan, changes)


def picks(me: Me) -> list[dict[str, Any]]:
    if me.note:
        return []
    found = choose(level=me.level or "none", goal=me.goal, days=me.days, minutes=me.minutes, place=me.place,
                   people=people_of(me.age), equipment=me.equipment, k=len(templates()))  # fmt: skip
    out: list[dict[str, Any]] = []
    for c in found:
        t = c.template
        if t.kind == "blogger" or t.id in ONLY_FOR or (out and me.goal and me.goal not in t.goals):
            continue  # 目标对不上的，只在一套都没有时才给
        got = make(me, t, c.days)
        if got is None or (one := shown(t, *got))["minutes"] > me.minutes + OVER:
            continue
        out.append(one)
        if len(out) == SHOW:
            break
    return out


def shown(t: Template, plan: Plan, changes: Sequence[str]) -> dict[str, Any]:
    from ironm_agent.protools.plan_check import estimate_minutes

    names = {s.day: s.name for s in plan.sessions}
    short = {d: n[:1] for d, n in names.items()}
    if len(set(short.values())) < 2:  # 几天叫法都一个样，写"练"更明白
        short = dict.fromkeys(short, "练")
    return {
        "id": t.id, "name": plan.title, "days": plan.days_per_week,
        "minutes": round(max(estimate_minutes(s) for s in plan.sessions)),
        "week": [short.get(d, "休") for d in range(1, 8)],
        "sessions": [{"day": s.day, "name": s.name,
                      "items": [{"exercise": x.exercise, "sets": x.sets, "reps": x.reps} for x in s.items]}
                     for s in plan.sessions],
        "changes": list(changes),
    }  # fmt: skip


@router.get("/iron/api/plan-picks")
async def get_picks(user_id: str = Depends(_verify()), memory: Any = MEMORY, pain: Any = PAIN) -> dict[str, Any]:
    me = await about(user_id, memory, pain)
    return {"note": me.note, "hint": "" if me.note or me.screened else NOT_ASKED, "plans": picks(me)}


@router.post("/iron/api/plan-picks/{template_id}/use")
async def use_pick(
    template_id: str,
    body: UseIn | None = None,
    user_id: str = Depends(_verify()),
    training: TrainingStore = TRAINING,
    memory: Any = MEMORY,
    pain: Any = PAIN,
) -> dict[str, Any]:
    """用这套：照他的情况重新排一遍，换成当前计划；和别处换计划走同一套预览、确认，能撤销。"""
    from ironm_agent.constraints import Context, annotate_plan

    t = next((x for x in templates() if x.id == template_id), None)
    if t is None:
        raise HTTPException(404, "这个方案不存在")
    me = await about(user_id, memory, pain)
    if me.note:
        raise HTTPException(409, me.note)
    who = people_of(me.age)
    if who != "adult" and who not in t.people:
        raise HTTPException(422, f"这套是给{'、'.join(PEOPLE[x] for x in t.people)}排的，换一套")
    want = body.days if body and body.days in t.weeks else None
    days = want or choose(level=None, goal=None, days=me.days, minutes=None, place=None, people=who,
                          equipment=me.equipment, only=(t,))[0].days  # fmt: skip
    got = make(me, t, days)
    if got is None:
        raise HTTPException(422, "照你的情况排不出这一套，换一套试试")
    plan = annotate_plan(got[0], Context(injuries=me.injured))
    d = await training.add_draft(user_id, "plan", plan_content(plan, f"用方案库的「{plan.title}」"), source="page")
    done = await _draft_action(training, user_id, d.id, "confirm")
    plan_change_later(user_id, done.get("draft") or {})
    coach_later(user_id, "用方案库的方案")
    _log.info("plan pick used: template=%s days=%d", t.id, days)
    return {"draft": done["draft"]}
