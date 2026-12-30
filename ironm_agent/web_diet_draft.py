"""换饮食计划的预览在对话里逐顿改（spec [2026-10-23] §516）：换一顿、改几份、去掉，一天合计跟着变，确认时按改过的换。

改的是还没确认的草稿，饮食计划本身不动。出卡时查过的条件（他不吃的、身体情况要避开的、蛋白质上限）存在草稿里，
换上的这一顿按同样的条件再查：身体情况要避开的不让换，他说过不吃的只提醒。不调用模型。
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from ironm_agent.diet_compose import SET_NAMES, Dish, avoided
from ironm_agent.diet_library import by_id as plan_by_id
from ironm_agent.foods import by_id as food_by_id
from ironm_agent.meals import Meal
from ironm_agent.recipes import SLOTS, PlanSet, SlotRef
from ironm_agent.render import _no_refs
from ironm_agent.web import TRAINING, _verify
from ironm_agent.web_diet import KITCHEN, MEALS, _slot_meal, days_of, refs_of, usable_ref
from ironm_agent.web_diet_library import plan_raw

_log = logging.getLogger("ironm_agent.diet")
router = APIRouter()
EDITED = "确认后换掉工作日、周末四顿，份数按上面改好的。"


def raw_of(d: Any) -> dict[str, Any]:
    """这张预览现在是哪几顿：改过的、按他情况排的原样；方案库的按出卡时的热量目标算份数。"""
    diet = d.content.get("diet") or {}
    if diet.get("custom"):
        return dict(diet["custom"])
    p = plan_by_id(str(diet.get("id") or ""))
    return plan_raw(p, diet.get("kcal")) if p is not None else {}


async def view(d: Any, user_id: str, kitchen: Any, meals: Any) -> dict[str, Any]:
    """给页面画每顿一行：和 GET /iron/api/diet/plan 同样的样子。"""
    diet = d.content.get("diet") or {}
    sets, totals = await days_of(kitchen, meals, user_id, refs_of(raw_of(d)))
    kcal = diet.get("kcal")
    return {"slots": list(SLOTS), "sets": sets, "totals": totals,
            "target": {"kcal": kcal, "protein_g": diet.get("protein")} if kcal else None}  # fmt: skip


def _dish(ref: SlotRef, meal: Meal) -> Dish:
    """这一顿里有什么（查忌口用）：菜名、每样食物和它的原料。"""
    from ironm_agent.diet_compose import _expand

    foods = tuple(x for f in meal.foods if f.food_id in food_by_id() for x in _expand(str(f.food_id)))
    return Dish(ref, meal.name, meal.macros, False, foods, text="、".join([*meal.items, *(f.name for f in meal.foods)]))


def _lines(v: dict[str, Any]) -> list[str]:
    out = []
    for s, slots in v["sets"].items():
        eat = "、".join(f"{k}{x['name']}" for k, x in slots.items() if x)  # 菜名里已经带份数
        out.append(f"{SET_NAMES[s]}：{eat or '空着'}；一天约 {v['totals'][s]['kcal']} 千卡、蛋白质 {v['totals'][s]['protein_g']} 克")
    return out


class SlotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    set: PlanSet
    slot: Literal["早餐", "午餐", "晚餐", "加餐"]
    ref: SlotRef | None = None  # 空的是这顿不要


@router.post("/iron/api/drafts/{draft_id}/diet")
async def edit_diet(
    draft_id: str, body: SlotIn, user_id: str = Depends(_verify()), store: Any = TRAINING, kitchen: Any = KITCHEN, meals: Any = MEALS
) -> dict[str, Any]:
    d = await store.draft(user_id, draft_id)
    if d is None or d.kind != "diet":
        raise HTTPException(404, "这份饮食计划预览不存在")
    if d.state != "pending" or d.expired():
        raise HTTPException(409, "这份预览已经处理过或过期了，不能再改")
    diet, raw = d.content.get("diet") or {}, raw_of(d)
    before = await view(d, user_id, kitchen, meals)
    ref = await usable_ref(kitchen, meals, user_id, body.ref, body.slot, (raw.get(body.set) or {}).get(body.slot))
    warnings = []
    if ref is not None and (meal := await _slot_meal(kitchen, meals, user_id, ref, body.slot)) is not None:
        dish, why = _dish(ref, meal), diet.get("body") or {}
        if hit := avoided(dish, why):
            raise HTTPException(422, _no_refs(f"{meal.name}里有{'、'.join(hit)}的东西（{'；'.join(why[w] for w in hit)}），换一样"))
        if hit := avoided(dish, diet.get("avoid") or ()):
            warnings.append(f"{meal.name}里有你说过不吃的{'、'.join(hit)}")
    raw = {**raw, body.set: {**(raw.get(body.set) or {}), body.slot: ref.model_dump(mode="json") if ref else None}}
    if not any(x for slots in raw.values() for x in slots.values()):
        raise HTTPException(409, "至少留一顿；整份不要就点取消")
    content = {**d.content, "note": EDITED, "diet": {**diet, "custom": raw}}
    after = await view(_with(d, content), user_id, kitchen, meals)
    cap, now, was = diet.get("cap"), after["totals"][body.set]["protein_g"], before["totals"][body.set]["protein_g"]
    if cap and now > cap and now > was:
        raise HTTPException(422, f"这样一天蛋白质约 {now} 克，超过你的上限约 {round(cap)} 克（肾功能偏低）")
    content["items"] = _lines(after)
    await store.amend(user_id, draft_id, content)
    _log.info("diet draft edited: cleared=%s", ref is None)
    return {"diet": after, "warnings": warnings, "card": {"items": content["items"], "note": EDITED}}


def _with(d: Any, content: dict[str, Any]) -> Any:
    from dataclasses import replace

    return replace(d, content=content)
