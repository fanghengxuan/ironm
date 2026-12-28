"""计划页直接改的接口（spec [2026-10-23] §106）：替代动作、改一处（只改今天 / 以后都改）、恢复今天的原计划。
套用和安全检查在 plan_edit.py；以后都改存成新一版计划（和对话里确认改计划同一条路，可以撤销）。"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ironm_agent.exercises import Equipment
from ironm_agent.memory_store import MemoryStore
from ironm_agent.plan_edit import alternatives, apply_today, edit, today_session
from ironm_agent.training import Plan, PlanEdit, TrainingStore, plan_content
from ironm_agent.web import _draft_action, _verify, memory_store, training_store
from ironm_agent.web_more import DAY, PAIN, coach_later, plan_change_later, today_edits

_log = logging.getLogger("ironm_agent.plan_edit")
router = APIRouter()
# 和打卡同一份训练记录、同一份记忆（web.py 的依赖，测试时一样能换）
TRAINING: Any = Depends(training_store)
STORE: Any = Depends(memory_store)


class EditIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: int = Field(ge=1, le=7)  # 改哪天（1 是周一）
    scope: Literal["today", "always"] = "always"  # 只改今天只能改今天那天
    edit: PlanEdit


async def _limits(
    user_id: str, memory: MemoryStore, pain: Any = None
) -> tuple[frozenset[Equipment] | None, tuple[str, ...], frozenset[str]]:
    """他的器械、伤处、特殊情况（和对话里改计划用的同一份）；记忆读不到回 503。"""
    from ironm_agent.casefile import injured_parts
    from ironm_agent.facts import equipment as equipment_in
    from ironm_agent.memory_view import Recall
    from ironm_agent.web_live import _special

    try:
        items = Recall.of(await memory.items(user_id)).items
    except Exception as e:
        _log.warning("memory unavailable: error_type=%s", type(e).__name__)
        raise HTTPException(503, "这次没读到你的伤病记录，先别改，过一会儿再试") from e  # 不能当成没有伤（§512）
    equipment = equipment_in(items)  # 读字段（§150）
    injured = injured_parts(items, "")
    if pain is not None:  # 最近 3 天说过疼的部位也避开（§158）
        from ironm_agent.body_now import SORE_DAYS, sore

        try:
            pains = await pain.since(user_id, date.today() - timedelta(days=SORE_DAYS))
            injured = tuple(dict.fromkeys([*injured, *sore(pains, items, date.today())]))
        except Exception as e:
            _log.warning("pain unavailable: error_type=%s", type(e).__name__)
    return equipment, injured, await _special(user_id, memory)


async def _plan(store: TrainingStore, user_id: str, day: int) -> Plan:
    stored = await store.plan(user_id)
    if stored is None:
        raise HTTPException(409, "还没有训练计划")
    if all(s.day != day for s in stored.plan.sessions):
        raise HTTPException(409, "这天按计划休息，没有可改的动作")
    return stored.plan


def _today_plan(plan: Plan, edits: list[PlanEdit], today: date) -> Plan:
    """只有今天那一次（已套上今天之前的改动）的计划：只改今天时在它上面改、查。"""
    s = plan.session_on(today)
    assert s is not None
    return Plan(title=plan.title, days_per_week=1, sessions=[today_session(s, edits)])


@router.get("/iron/api/plan/alternatives")
async def get_alternatives(
    day: int,
    exercise: str,
    user_id: str = Depends(_verify()),
    store: TrainingStore = TRAINING,
    memory: MemoryStore = STORE,
    days: Any = DAY,
    pain: Any = PAIN,
) -> dict[str, Any]:
    plan = await _plan(store, user_id, day)
    today = date.today()
    if day == today.isoweekday():  # 今天改过的：在改过的上面找
        plan = _today_plan(plan, await today_edits(days, user_id, today), today)
    equipment, injured, special = await _limits(user_id, memory, pain)
    logs = [x.log for x in await store.workouts(user_id, today - timedelta(days=90))]
    found = alternatives(plan, day, exercise[:30], equipment=equipment, injured=injured,
                         special=special, logs=logs)  # fmt: skip
    return {"alternatives": found}


@router.post("/iron/api/plan/edit")
async def edit_plan(
    body: EditIn,
    user_id: str = Depends(_verify()),
    store: TrainingStore = TRAINING,
    memory: MemoryStore = STORE,
    days: Any = DAY,
    pain: Any = PAIN,
) -> dict[str, Any]:
    plan = await _plan(store, user_id, body.day)
    today = date.today()
    if body.scope == "today" and body.day != today.isoweekday():
        raise HTTPException(422, "只改今天只能改今天那天")
    equipment, injured, special = await _limits(user_id, memory, pain)
    e = body.edit.model_copy(update={"line": ""})
    before = await today_edits(days, user_id, today) if body.scope == "today" else []
    base = _today_plan(plan, before, today) if body.scope == "today" else plan
    got = edit(base, body.day, [e], equipment=equipment, injured=injured, special=special)
    if not got.lines:
        raise HTTPException(409, "；".join(got.skipped) or "没有变化")
    if got.problems:
        raise HTTPException(422, "这样改有问题：" + "；".join(got.problems))
    out: dict[str, Any] = {"status": "ok", "lines": got.lines, "notes": got.notes,
                           "warnings": got.warnings}  # fmt: skip
    if body.scope == "today":
        if e.kind == "swap":  # 被换成替代动作的：存实际换上的，今天的版本重放时才对（§122 需求 9）
            had = {x.exercise for x in base.sessions[0].items}
            used = [x.exercise for x in got.plan.sessions[0].items if x.exercise not in had]
            if used and used[0] != e.to:
                e = e.model_copy(update={"to": used[0]})
        line = "；".join([*got.lines, *got.notes])[:120]
        await days.set_edits(user_id, today, [*before, e.model_copy(update={"line": line})])
        out["today"] = got.plan.sessions[0].model_dump(mode="json")
        _log.info("plan edited for today: kind=%s", e.kind)
        return out
    from ironm_agent.constraints import Context, annotate_plan

    new = annotate_plan(got.plan, Context(injuries=tuple(injured)))
    draft = await store.add_draft(
        user_id, "plan", plan_content(new, "；".join([*got.lines, *got.notes])), source="page"
    )  # 页面上自己改的：建卡即确认，来源记成 page，不算进对话卡片的确认率（§333 需求 1）
    done = await _draft_action(store, user_id, draft.id, "confirm")
    if body.day == today.isoweekday() and (old := await today_edits(days, user_id, today)):
        s = new.session_on(
            today
        )  # 今天只改今天的改动里，套不上新计划的去掉（管家看的"今天"跟着对）
        kept = apply_today(s, old)[1] if s is not None else []
        if len(kept) < len(old):
            await days.set_edits(user_id, today, kept)
    plan_change_later(user_id, done.get("draft") or {})  # 和确认改计划一样记进调整经历（§45）
    coach_later(user_id, "计划页改计划")
    _log.info("plan edited: kind=%s", e.kind)
    return {**out, "draft": done["draft"]}


# ---- 计划卡片上直接改（spec [2026-10-23] §354）：改的是还没确认的草稿，和计划页同一套套用和检查 ----


class DraftEditIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: int = Field(ge=1, le=7)
    edit: PlanEdit


async def _pending_plan(store: TrainingStore, user_id: str, draft_id: str) -> tuple[Any, Plan]:
    d = await store.draft(user_id, draft_id)
    if d is None or d.kind != "plan":
        raise HTTPException(404, "这份计划预览不存在")
    if d.state != "pending" or d.expired():
        raise HTTPException(409, "这份预览已经处理过或过期了，不能再改")
    return d, Plan.model_validate(d.content["plan"])


@router.get("/iron/api/drafts/{draft_id}/alternatives")
async def draft_alternatives(
    draft_id: str,
    day: int,
    exercise: str,
    user_id: str = Depends(_verify()),
    store: TrainingStore = TRAINING,
    memory: MemoryStore = STORE,
    pain: Any = PAIN,
) -> dict[str, Any]:
    _, plan = await _pending_plan(store, user_id, draft_id)
    equipment, injured, special = await _limits(user_id, memory, pain)
    logs = [x.log for x in await store.workouts(user_id, date.today() - timedelta(days=90))]
    return {"alternatives": alternatives(plan, day, exercise[:30], equipment=equipment, injured=injured,
                                         special=special, logs=logs)}  # fmt: skip


@router.post("/iron/api/drafts/{draft_id}/edit")
async def edit_draft(
    draft_id: str,
    body: DraftEditIn,
    user_id: str = Depends(_verify()),
    store: TrainingStore = TRAINING,
    memory: MemoryStore = STORE,
    pain: Any = PAIN,
) -> dict[str, Any]:
    from ironm_agent.constraints import Context, annotate_plan
    from ironm_agent.render import plan_card_data

    d, plan = await _pending_plan(store, user_id, draft_id)
    if body.edit.kind not in ("edit", "swap", "remove"):
        raise HTTPException(422, "卡片上只能改组次、换动作、去掉动作")
    if all(s.day != body.day for s in plan.sessions):
        raise HTTPException(409, "这天按计划休息，没有可改的动作")
    equipment, injured, special = await _limits(user_id, memory, pain)
    got = edit(plan, body.day, [body.edit.model_copy(update={"line": ""})], equipment=equipment,
               injured=injured, special=special)  # fmt: skip
    if not got.lines:
        raise HTTPException(409, "；".join(got.skipped) or "没有变化")
    if got.problems:
        raise HTTPException(422, "这样改有问题：" + "；".join(got.problems))
    new = annotate_plan(got.plan, Context(injuries=tuple(injured)))
    said = str(d.content.get("said", d.content.get("changes") or ""))  # 管家原来写的"改了什么"
    edits = [*d.content.get("edits", []), *got.lines][-20:]
    changes = "；".join(x for x in (said, "你在卡片上改了：" + "；".join(edits)) if x)[:600]
    await store.amend(user_id, draft_id, {**d.content, **plan_content(new, changes), "said": said, "edits": edits})
    now_d = await store.draft(user_id, draft_id)
    stored = await store.plan(user_id)
    _log.info("draft edited: kind=%s", body.edit.kind)
    return {"status": "ok", "lines": got.lines, "notes": got.notes, "warnings": got.warnings,
            "plan": new.model_dump(mode="json"),
            "card": plan_card_data(now_d, stored.plan if stored else None) if now_d else None}  # fmt: skip


@router.delete("/iron/api/plan/today")
async def reset_today(user_id: str = Depends(_verify()), days: Any = DAY) -> dict[str, Any]:
    """今天的改动不要了，回到原计划。"""
    await days.set_edits(user_id, date.today(), [])
    return {"status": "ok"}


# ---- 场所与器材（spec [2026-10-23] §107）-------------------------------------------------------


class IntentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["plan"]


@router.post("/iron/api/chat/intent")
async def chat_intent(body: IntentIn, user_id: str = Depends(_verify())) -> dict[str, Any]:
    """点了要改、排计划的按钮（§342）：紧接着的那一轮先装排计划规程，没出卡片提醒一次。"""
    from ironm_agent.chat_intent import put

    await put(user_id, body.kind)
    return {"ok": True}


class GearIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    place: Literal["gym", "home", "both"]
    gear: list[Equipment] = Field(default_factory=list, max_length=8)  # 家里有的；空 = 只有自重
    custom: list[str] = Field(default_factory=list, max_length=8)  # 自己加的器材（§107 补充）
    max_kg: dict[Literal["哑铃", "壶铃", "杠铃"], float] = Field(default_factory=dict)  # 最重几公斤，选填（§327）

    @field_validator("max_kg")
    @classmethod
    def _kg(cls, v: dict[str, float]) -> dict[str, float]:
        if any(not 0.5 <= x <= 300 for x in v.values()):
            raise ValueError("最重几公斤写 0.5 到 300")
        return v


@router.get("/iron/api/gear")
async def get_gear(
    user_id: str = Depends(_verify()), memory: MemoryStore = STORE
) -> dict[str, Any]:
    from ironm_agent.gear import read

    return read(await memory.items(user_id))


@router.put("/iron/api/gear")
async def put_gear(
    body: GearIn,
    user_id: str = Depends(_verify()),
    memory: MemoryStore = STORE,
    store: TrainingStore = TRAINING,
) -> dict[str, Any]:
    """存成一条"器械与场地"记忆，之前的标成被取代（对话里记的也一样）；回给他计划里要用没有的器械的动作。"""
    from ironm_agent.facts import equipment
    from ironm_agent.gear import custom_ok, missing, read, record

    if why := next((w for w in map(custom_ok, body.custom) if w), ""):
        raise HTTPException(422, why)
    old = [x for x in await memory.items(user_id) if x.category == "equipment"
           and x.status in ("active", "pending")]  # 取代所有还生效的器械记录（补充的那几句也算，§150）  # fmt: skip
    item, changes = record(old, body.place, body.gear, body.custom, {str(k): v for k, v in body.max_kg.items()})
    await memory.apply(user_id, changes)
    stored = await store.plan(user_id)
    lacking = missing(stored.plan if stored else None, equipment([item]))
    _log.info("gear saved: place=%s gear=%d lacking=%d", body.place, len(body.gear), len(lacking))
    return {**read(await memory.items(user_id)), "lacking": lacking}


# ---- 建档里问的训练条件（spec [2026-10-23] §244 需求 5）---------------------------------------------
# 训练水平、每周几天和每次多久、伤病写进记忆，和对话里记的是同一份；器材走上面的 /iron/api/gear

INTAKE_PARTS: dict[str, str] = {  # 建档的七个部位 → 关节编码；名字照 facts.PARTS 认得出的说法写
    "joint.shoulder": "肩", "joint.elbow": "手肘", "joint.wrist": "手腕", "joint.lumbar": "腰背",
    "joint.hip": "髋", "joint.knee": "膝盖", "joint.ankle": "脚踝",
}  # fmt: skip


# 建档的两屏安全题（§324）：前五样按代码存成特殊情况（和对话里说的是同一份）；全部写进"安全问题"那一条
CONDITIONS: dict[str, str] = {
    "cardiac": "心脏病", "hypertension": "高血压", "diabetes": "糖尿病", "kidney": "肾病", "medication": "在吃药",
    "pregnancy": "怀孕或产后一年内", "surgery": "近期做过手术",
}  # fmt: skip
SPECIAL_TEXT = {"cardiac": "有心脏病", "hypertension": "有高血压", "diabetes": "有糖尿病",
                "pregnancy": "怀孕或产后一年内", "surgery": "近期做过手术"}  # fmt: skip
SYMPTOMS: dict[str, str] = {
    "chest": "胸口发紧或疼", "breath": "稍微动一下就喘", "dizzy": "头晕或晕倒过", "palpitation": "心慌",
    "doctor": "医生说过不宜运动",
}  # fmt: skip


def screening_text(answered: list[str], conditions: list[str], symptoms: list[str]) -> str:
    """安全问题那一条的说法：答了什么就写什么，都没有也写；跳过的那屏写明没答（管家按轮次补问）。"""
    a = ("、".join(CONDITIONS[c] for c in conditions) or "没有心脏病、高血压、糖尿病、肾病，不在吃药，没有孕产和近期手术"
         if "conditions" in answered else "病和用药没答")  # fmt: skip
    b = ("、".join(SYMPTOMS[c] for c in symptoms) or "没有胸口发紧、气喘、头晕晕倒、心慌，医生没说过不宜运动"
         if "symptoms" in answered else "症状没答")  # fmt: skip
    return f"安全问题（建档时答的）：{a}；{b}"


class IntakeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["none", "lt6m", "6m-2y", "2y+"] | None = None
    per_week: int | None = Field(default=None, ge=2, le=6)
    minutes: Literal[30, 45, 60, 90] | None = None
    injuries: list[str] = Field(default_factory=list, max_length=7)
    note: str = Field(default="", max_length=30)
    no_injury: bool = False  # 伤病选了"都没有"（§353 需求 4）
    answered: list[Literal["conditions", "symptoms"]] = Field(default_factory=list, max_length=2)  # 答了哪屏安全题（§324）
    conditions: list[Literal["cardiac", "hypertension", "diabetes", "kidney", "medication", "pregnancy",
                             "surgery"]] = Field(default_factory=list, max_length=7)  # fmt: skip
    symptoms: list[Literal["chest", "breath", "dizzy", "palpitation", "doctor"]] = Field(default_factory=list,
                                                                                        max_length=5)  # fmt: skip


@router.put("/iron/api/intake")
async def put_intake(
    body: IntakeIn, user_id: str = Depends(_verify()), memory: MemoryStore = STORE
) -> dict[str, Any]:
    """没答的不写；答了的各写一条（来源"你改过的"、原话标"档案里填的"），同一件事之前的标成被取代。"""
    from ironm_agent.facts import INJURY, derive, derive_schedule, key_of, side_in
    from ironm_agent.gear import FORM, NO_INJURY, SCREENING
    from ironm_agent.memory_store import Change, Item, new_id, now
    from ironm_agent.protools.builder import LEVEL_NAMES

    if bad := [p for p in body.injuries if p not in INTAKE_PARTS]:
        raise HTTPException(422, f"部位不对：{'、'.join(bad)}")
    note = " ".join(body.note.split())
    if note and not body.injuries:
        raise HTTPException(422, "先选哪里有伤病，再补一句")
    if body.no_injury and body.injuries:
        raise HTTPException(422, "选了有伤病就不能再选都没有")
    if (body.conditions and "conditions" not in body.answered) or (body.symptoms and "symptoms" not in body.answered):
        raise HTTPException(422, "安全问题答了才能存")
    items = [x for x in await memory.items(user_id) if x.status in ("active", "pending")]
    t, changes, wrote = now(), [], []

    def put(category: Any, content: str, data: dict[str, Any], key: str, old: list[Item]) -> None:
        item = Item(id=new_id(), category=category, content=content, evidence=FORM, origin="edited",
                    status="active", created=t, updated=t, supersedes=old[-1].id if old else None,
                    data=data, key=key)  # fmt: skip
        changes.extend(Change(kind="status", id=x.id, status="superseded") for x in old)
        changes.append(Change(kind="insert", item=item))
        wrote.append(category)

    if body.level:
        put("level", LEVEL_NAMES[body.level], {"level": body.level}, "",
            [x for x in items if x.category == "level"])
    if body.per_week or body.minutes:
        text = "，".join(b for b in (f"每周练 {body.per_week} 天" if body.per_week else "",
                                    f"每次 {body.minutes} 分钟" if body.minutes else "") if b)  # fmt: skip
        data = derive_schedule(text)
        put("schedule", text, data, key_of("schedule", data),
            [x for x in items if x.category == "schedule" and x.key == "schedule"])
    if body.injuries:
        parts = list(dict.fromkeys(body.injuries))
        text = "、".join(INTAKE_PARTS[p] for p in parts) + "有伤病" + (f"：{note}" if note else "")
        _, data = derive(INJURY, text)
        data = {**data, "parts": parts}
        if side := side_in(note, len(parts)) if note else "":
            data["side"] = side
        else:
            data.pop("side", None)
        key = key_of(INJURY, data)
        put(INJURY, text, data, key, [x for x in items if x.category == INJURY and x.key == key])
        changes.extend(Change(kind="status", id=x.id, status="superseded") for x in items if x.key == NO_INJURY)
    if body.no_injury:
        put("special", "没有伤病", {}, NO_INJURY, [x for x in items if x.key == NO_INJURY])
    if body.answered:  # 安全题（§324）：特殊情况按代码各一条，再加一条"安全问题"写明答了什么
        for code in dict.fromkeys(c for c in body.conditions if c in SPECIAL_TEXT):
            k = f"special:{code}"
            put("special", SPECIAL_TEXT[code], {"codes": [code]}, k,
                [x for x in items if x.category == "special" and x.key == k])
        answered = list(dict.fromkeys(body.answered))
        conditions, symptoms = list(dict.fromkeys(body.conditions)), list(dict.fromkeys(body.symptoms))
        put("special", screening_text(answered, conditions, symptoms), {"answered": answered, "conditions": conditions,
            "symptoms": symptoms}, SCREENING, [x for x in items if x.key == SCREENING])  # fmt: skip
    if changes:
        await memory.apply(user_id, changes)
    _log.info("intake saved: %s", ",".join(wrote) or "-")
    return {"saved": wrote}
