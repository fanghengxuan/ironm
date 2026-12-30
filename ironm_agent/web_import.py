"""导入别家训练记录的接口（spec §518）：先预览，确认了才存，整批能撤销。

预览和确认都要带上文件：服务器不留文件，也就没有"预览过、还没确认"的半截数据要清理。"""

from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ironm_agent import import_logs
from ironm_agent.exercises import library
from ironm_agent.import_logs import Parsed, Unit
from ironm_agent.training import StoredLog, TrainingStore, new_id
from ironm_agent.web import memory_store, refresh_later
from ironm_agent.web_more import PHOTOS, TRAINING, _verify, coach_later

_log = logging.getLogger(__name__)
MAX_BYTES = 10 * 1024**2
SINCE = date(2000, 1, 1)
STORE: Any = Depends(memory_store)
UPLOAD = File(..., description="Hevy 或 Strong 导出的 .csv")
OPTS = Form("{}", description="确认时的选择，JSON：unit、moves、days")

router = APIRouter()


class Opts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit: Unit | None = None  # 文件里没写单位时他选的
    moves: dict[str, str] = Field(default_factory=dict)  # 文件里的名字 → 动作库里的；空的照原名存
    days: set[date] = Field(default_factory=set)  # IronM 里已有记录、他勾上照样导的日子


async def _read(file: UploadFile) -> Parsed:
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "文件超过 10 MB，导不了。")
    try:
        return await asyncio.to_thread(import_logs.parse, data)
    except import_logs.BadFile as e:
        raise HTTPException(400, str(e)) from None


def _split(user_id: str, f: Parsed, rows: list[StoredLog]) -> tuple[set[str], set[date]]:
    """（已经导过的编号，IronM 里已有别的训练记录的日子）。"""
    ids = {import_logs.key(user_id, f.source, w.start) for w in f.sessions}
    mine = {w.start.date() for w in f.sessions}
    return ids & {x.id for x in rows}, {x.log.day for x in rows if x.log.done and x.id not in ids} & mine


@router.post("/iron/api/import/workouts/preview")
async def preview(
    file: UploadFile = UPLOAD, user_id: str = Depends(_verify()), store: TrainingStore = TRAINING
) -> dict[str, Any]:
    f = await _read(file)
    already, taken = _split(user_id, f, await store.workouts(user_id, SINCE))
    return {
        "source": f.source, "workouts": len(f.sessions), "already": len(already),
        "from": f.sessions[0].start.date().isoformat(), "to": f.sessions[-1].start.date().isoformat(),
        "unit": f.unit, "needs_unit": f.needs_unit, "bad_rows": f.bad_rows,
        "moves": [{"name": n, "to": import_logs.guess(n), "sets": k} for n, k in import_logs.names(f).items()],
        "taken": sorted(d.isoformat() for d in taken),
    }  # fmt: skip


@router.post("/iron/api/import/workouts")
async def confirm(
    file: UploadFile = UPLOAD,
    opts: str = OPTS,
    user_id: str = Depends(_verify()),
    store: TrainingStore = TRAINING,
    memory: Any = STORE,
) -> dict[str, Any]:
    f = await _read(file)
    try:
        o = Opts.model_validate_json(opts)
    except ValidationError:
        raise HTTPException(422, "选的内容不对，重新选一次文件。") from None
    known = {x.name for x in library().exercises}
    if set(o.moves) - set(import_logs.names(f)) or {x for x in o.moves.values() if x} - known:
        raise HTTPException(422, "有个动作不在动作库里，重新选一下。")
    if f.needs_unit and o.unit is None:
        raise HTTPException(422, "先选文件里的重量是公斤还是磅。")
    already, taken = _split(user_id, f, await store.workouts(user_id, SINCE))
    logs, skipped = [], 0
    for start, log in import_logs.to_logs(f, o.unit, o.moves):
        id = import_logs.key(user_id, f.source, start)
        if id in already:
            continue
        if log.day in taken - o.days:
            skipped += 1
            continue
        logs.append((id, log))
    batch, added = f"{f.source}-{new_id()}", 0
    if logs:
        try:
            added = await store.import_logs(user_id, batch, logs)
        except Exception as e:
            _log.warning("workout import failed: error_type=%s", type(e).__name__)
            raise HTTPException(503, "没存上，一条都没存。请稍后再试。") from e
    if added:  # 整批只叫一次；不给每次旧训练各定一遍下次怎么练
        refresh_later(user_id, memory, store)
        coach_later(user_id, "导入训练记录")
    _log.info("workouts imported: source=%s added=%d already=%d skipped=%d bad_rows=%d",
              f.source, added, len(already), skipped, f.bad_rows)  # fmt: skip
    return {"id": batch if added else None, "added": added, "already": len(already), "skipped": skipped}


@router.get("/iron/api/import/workouts")
async def imports(user_id: str = Depends(_verify()), store: TrainingStore = TRAINING) -> dict[str, Any]:
    return {"imports": [
        {"id": x.id, "source": x.id.split("-", 1)[0], "at": x.created.isoformat(), "workouts": x.workouts,
         "from": x.first.isoformat(), "to": x.last.isoformat()}
        for x in await store.imports(user_id)
    ]}  # fmt: skip


@router.delete("/iron/api/import/workouts/{batch}")
async def undo(
    batch: str,
    user_id: str = Depends(_verify()),
    store: TrainingStore = TRAINING,
    memory: Any = STORE,
    photos: Any = PHOTOS,
) -> dict[str, Any]:
    gone = await store.drop_import(user_id, batch)
    if not gone:
        raise HTTPException(404, "这次导入已经撤销了。")
    for id in gone:
        try:  # 后来给导入的记录补的打卡照也一起删
            await photos.drop(user_id, id)
        except Exception as e:
            _log.warning("import photo delete failed: error_type=%s", type(e).__name__)
    refresh_later(user_id, memory, store)
    coach_later(user_id, "撤销导入")
    _log.info("workout import undone: deleted=%d", len(gone))
    return {"deleted": len(gone)}
