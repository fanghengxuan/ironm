"""喝水接口（spec [2026-10-23] §448）：今天喝了多少、记一次、撤回最后一次、改目标。日志不写数值。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ironm_agent.water import (
    GOAL_MAX,
    GOAL_MIN,
    MAX_ML,
    MIN_ML,
    WaterStore,
    default_goal,
    default_water,
)

router: APIRouter = APIRouter()


def _verify() -> Any:
    """和 web._verify 一样（mirobody 的登录校验）；不从 web 导入，免得互相导入。"""
    from mirobody.server.auth import verify_token

    return verify_token


def water_store() -> WaterStore:
    return default_water()


def profile_loader() -> Callable[[str], Awaitable[tuple[Any, dict[str, str]]]]:
    from ironm_agent.profile import load

    return load


STORE = Depends(water_store)
PROFILE = Depends(profile_loader)


class DrinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ml: int = Field(ge=MIN_ML, le=MAX_ML)


class GoalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ml: int | None = Field(default=None, ge=GOAL_MIN, le=GOAL_MAX)  # None：回到按指南的默认


async def _today(user_id: str, store: WaterStore, load: Any) -> dict[str, Any]:
    drinks = await store.day(user_id)
    profile, _ = await load(user_id)
    fallback = default_goal(profile.sex)
    mine = await store.goal(user_id)
    return {
        "day": (await store.today(user_id)).isoformat(),
        "total": sum(d.ml for d in drinks),
        "goal": mine or fallback,
        "goal_default": fallback,
        "goal_set": mine is not None,
        "drinks": [{"id": d.id, "ml": d.ml, "at": d.at.strftime("%H:%M")} for d in drinks],
    }


@router.get("/iron/api/water")
async def water_today(
    user_id: str = Depends(_verify()), store: WaterStore = STORE, load: Any = PROFILE
) -> dict[str, Any]:
    return await _today(user_id, store, load)


@router.post("/iron/api/water")
async def water_add(
    body: DrinkIn, user_id: str = Depends(_verify()), store: WaterStore = STORE, load: Any = PROFILE
) -> dict[str, Any]:
    await store.add(user_id, body.ml)
    return await _today(user_id, store, load)


@router.delete("/iron/api/water/last")
async def water_undo(
    user_id: str = Depends(_verify()), store: WaterStore = STORE, load: Any = PROFILE
) -> dict[str, Any]:
    drinks = await store.day(user_id)
    if not drinks or not await store.remove(user_id, drinks[-1].id):
        raise HTTPException(404, "今天没有可撤回的")
    return await _today(user_id, store, load)


@router.put("/iron/api/water/goal")
async def water_goal(
    body: GoalIn, user_id: str = Depends(_verify()), store: WaterStore = STORE, load: Any = PROFILE
) -> dict[str, Any]:
    await store.set_goal(user_id, body.ml)
    return await _today(user_id, store, load)
