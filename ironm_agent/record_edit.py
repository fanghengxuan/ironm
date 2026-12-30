"""改练过的一次（spec [2026-10-23] §535）：每组的重量、次数、秒数，加组、删组、删动作，时长、多累、备注。
只算改完是什么样，不读写存储。数的范围和训练中一样；没动过的数照原样留着（导入的旧记录可能更大）。"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from ironm_agent.exercises import library
from ironm_agent.protools.movement import find
from ironm_agent.training import LogItem, SetDone, SetKind, WorkoutLog

MAX_KG, MAX_REPS, MAX_SECONDS, MAX_MINUTES, MAX_NOTE = 500, 100, 36000, 300, 80
MAX_KM = 300


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SetIn(_In):
    was: int | None = Field(default=None, ge=0, lt=200)  # 原来的第几组，从 0 数；新加的不写
    weight_kg: float | None = Field(default=None, ge=0, le=1000)
    reps: int = Field(default=0, ge=0, le=1000)
    seconds: int | None = Field(default=None, ge=1, le=86400)
    kind: SetKind = ""


class MoveIn(_In):
    item: int = Field(ge=0, lt=200)  # 原来的第几个动作；没交上来的就是删了
    sets: list[SetIn] | None = Field(default=None, max_length=200)  # 不写是没动过
    distance_km: float | None = Field(default=None, gt=0, le=1000)
    minutes: int | None = Field(default=None, ge=1, le=1440)


class EditIn(_In):
    rev: str = Field(max_length=16)  # 打开时看到的是哪一版：别处改过了就不盖掉
    items: list[MoveIn] = Field(max_length=200)
    minutes: int | None = Field(default=None, ge=1, le=1440)
    rpe: int | None = Field(default=None, ge=1, le=10)
    note: str = Field(default="", max_length=1000)


class EditError(ValueError):
    """能直接给他看的原因（接口返回 422）。"""


def rev_of(log: WorkoutLog) -> str:
    return hashlib.sha256(log.model_dump_json().encode()).hexdigest()[:12]


def mode_of(it: LogItem) -> str:
    """这个动作怎么改：strength 重量和次数，timed 秒数，cardio 时长和距离。看动作库，库里没有的看记了什么。"""
    move = find(it.exercise)
    if move is not None:
        x = next((x for x in library().exercises if x.name == move.name), None)
        if x is not None:
            return "cardio" if x.part == "有氧" else "timed" if x.timed else "strength"
    if it.distance_km or it.minutes:
        return "cardio"
    return "timed" if it.done_sets and all(x.seconds and not x.reps for x in it.done_sets) else "strength"


def _set(new: SetIn, old: SetDone | None, name: str) -> SetDone:
    def moved(field: str) -> bool:
        return old is None or getattr(new, field) != getattr(old, field)

    if moved("weight_kg") and (new.weight_kg or 0) > MAX_KG:
        raise EditError(f"{name}：重量最多 {MAX_KG} 公斤")
    if moved("reps") and new.reps > MAX_REPS:
        raise EditError(f"{name}：每组最多 {MAX_REPS} 次")
    if moved("seconds") and (new.seconds or 0) > MAX_SECONDS:
        raise EditError(f"{name}：一组最多 {MAX_SECONDS // 60} 分钟")
    if not new.reps and not new.seconds and (old is None or old.reps or old.seconds):
        raise EditError(f"{name}：有一组没填做了几次或多久")
    return SetDone(reps=new.reps, weight_kg=new.weight_kg, seconds=new.seconds, kind=new.kind,
                   at=old.at if old else None, look=old.look if old else "")  # fmt: skip


def _item(new: MoveIn, old: LogItem) -> LogItem | None:
    name, up = old.exercise, {}
    for k, top, unit in (("distance_km", MAX_KM, "公里"), ("minutes", MAX_MINUTES * 2, "分钟")):
        if k in new.model_fields_set and (v := getattr(new, k)) != getattr(old, k):
            if (v or 0) > top:
                raise EditError(f"{name}：最多 {top} {unit}")
            up[k] = v
    if new.sets is not None:
        base = old.done_sets or old.performed()
        if any(x.was is not None and x.was >= len(base) for x in new.sets):
            raise EditError(f"{name}：没有这一组")
        done = [_set(x, base[x.was] if x.was is not None else None, name) for x in new.sets]
        if not done:
            return None
        if done != base:  # 逐组记了以后，"3 组 × 8 次"那种写法就不用了
            up |= {"done_sets": done, "sets": len(done), "reps": "", "weight_kg": None}
    return old.model_copy(update=up) if up else old


def edited(log: WorkoutLog, body: EditIn, at: datetime) -> WorkoutLog:
    """改完的这一次；什么都没变时返回原来那份。"""
    seen: set[int] = set()
    items: list[LogItem] = []
    for x in body.items:
        if x.item >= len(log.items) or x.item in seen:
            raise EditError("动作对不上，重新打开再改")
        seen.add(x.item)
        if (it := _item(x, log.items[x.item])) is not None:
            items.append(it)
    if log.items and not items:
        raise EditError("至少留一组。这次都不要了，用「删掉这次」")
    if body.minutes != log.minutes and (body.minutes or 0) > MAX_MINUTES:
        raise EditError(f"总时长写 1 到 {MAX_MINUTES} 分钟")
    if body.note != log.note and len(body.note) > max(MAX_NOTE, len(log.note)):
        raise EditError(f"备注最多 {MAX_NOTE} 个字")
    new = log.model_copy(update={"items": items, "minutes": body.minutes, "rpe": body.rpe, "note": body.note.strip()})
    if new == log:
        return log
    left = {x.at for it in items for x in it.done_sets}
    gone = [x.at for it in log.items for x in it.done_sets if x.at and x.at not in left]
    return new.model_copy(update={"edited": at, "gone": [*log.gone, *gone][-400:]})


def changed(old: WorkoutLog, new: WorkoutLog) -> list[LogItem]:
    """组次变了的动作（改完的样子）：下次重量要按改后的重新定。"""

    def did(items: Sequence[LogItem], name: str) -> list[SetDone]:
        return [s for x in items if x.exercise == name for s in x.performed()]

    return [it for it in new.items if did(old.items, it.exercise) != did(new.items, it.exercise)]
