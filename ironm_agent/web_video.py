"""视频转文字的接口（spec [2026-10-23] §200）：方案库里上传视频，后台转成按句带时间的文字，存下来给下一步生成方案用。

- 上传先存到系统临时目录里的一个工作目录，读完时长不对的当场拒；转写在后台跑，整台服务器同时只转一个，
  别人在转时排队。工作目录在转完（成功或失败）后整个删掉：视频、声音都不留。
- 进度放在内存里（服务重启就没了，起来后写一条系统消息让他再传一次，§485）；转好的文字加密存在 DietStore 的 "videotext" 种类下。
- 文字只是中间稿（§200 需求 5）：长期只留核对过的两份方案；下一步做好之前最多留 7 天，读列表、点开、再传时把过期的删掉；
  所有人过期的（连同方案、画面）服务起来后第一次用到时扫一遍、之后每天最多一次，他不回来也不一直留着。
- 画面（§337 需求 10）：转完声音再每 2 秒取一帧，留下画面变了的最多 20 张小图，加密存在 "videoframes"（和文字同一个编号、
  一起删）；出方案时一次交给他自己的看图模型读字，读过就只留读出的字、删掉图。取不出画面照旧只用声音。
  视频本身照旧转完就删（"点秒数回看"要留视频到存或放弃为止，还没做）。
- 转写质量（§337 需求 11）：字太少、没字的时段太多时记 poor，页面提示"声音不清楚，方案可能不全"。
- 日志只记时长、句数、帧数、耗时，不记文件名和文字。
"""

from __future__ import annotations

import asyncio
import base64
import logging
import shutil
import tempfile
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from ironm_agent import asr, jobs, video_text
from ironm_agent.notices import notify
from ironm_agent.web_voice import _verify

PLANS_LINK = "#atlas/plans"  # 消息点了去哪：图鉴的方案页（跟着博主练在那）
_log = logging.getLogger("ironm_agent.video_text")
router: APIRouter = APIRouter()
KIND = "videotext"
PLAN_KIND = "videoplan"  # 按这段文字生成的两份方案（§201），和文字同一个编号，文字删了它也删
FRAME_KIND = "videoframes"  # 视频里画面变了的几张小图（§337 需求 10），和文字同一个编号，文字删了它也删
LIMIT = 20
KEEP_DAYS = 7  # 转好的文字最多留几天
CHUNK = 1024 * 1024
_jobs: dict[str, dict[str, Any]] = {}  # 用户 → 正在转的这一个（或刚失败、还没看到的）
_tasks: set[asyncio.Task[None]] = set()
_one = asyncio.Lock()  # 整台服务器同时只转一个
_swept: float | None = None  # 上次扫所有人过期的是什么时候（time.monotonic）


def store_dep() -> Any:
    from ironm_agent.recipes import default_diet_store

    return default_diet_store()


STORE = Depends(store_dep)


def _expires(x: dict[str, Any]) -> datetime | None:
    try:
        made = datetime.fromisoformat(str(x.get("created") or ""))
    except ValueError:
        return None
    return (made if made.tzinfo else made.replace(tzinfo=UTC)) + timedelta(days=KEEP_DAYS)


def _days_left(x: dict[str, Any], now: datetime) -> int:
    end = _expires(x)
    return max(0, -(-(end - now) // timedelta(days=1))) if end else 0


async def _sweep(store: Any) -> None:
    """所有人过期的视频文字、方案、画面一起删（他不回来，图也不一直留在库里）：服务起来后第一次用到时扫一遍，之后每天最多一次。
    看最后写入的时间：7 天没动过的一定过期了（created 不晚于它）。内存版（测试、自测）不用扫。"""
    global _swept
    from ironm_agent.recipes import PgDiet

    if not isinstance(store, PgDiet) or (_swept is not None and time.monotonic() - _swept < 86400):
        return
    _swept = time.monotonic()
    from mirobody.utils.db import execute_query

    try:
        await execute_query("DELETE FROM ironm_diet_kv WHERE kind IN (:a, :b, :c) AND updated_at < now() - make_interval(days => :d)",
                            {"a": KIND, "b": PLAN_KIND, "c": FRAME_KIND, "d": KEEP_DAYS}, log_sql=False)  # fmt: skip
    except Exception as e:  # 扫不成：下次再扫，不影响这次
        _swept = None
        _log.warning("video sweep failed: error_type=%s", type(e).__name__)


async def _alive(store: Any, user_id: str) -> list[dict[str, Any]]:
    """本人还没过期的视频文字；过期的（和读不出时间的）顺手删掉。所有人的也顺带扫（_sweep）。"""
    await _sweep(store)
    now = datetime.now(UTC)
    keep = []
    for x in await store.all(user_id, KIND):
        if not isinstance(x, dict) or not x.get("id"):
            continue
        end = _expires(x)
        if end is None or end <= now:
            await store.delete(user_id, KIND, x["id"])
            await store.delete(user_id, PLAN_KIND, x["id"])
            await store.delete(user_id, FRAME_KIND, x["id"])
            continue
        keep.append(x)
    return keep


def _summary(x: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    return {
        "id": x["id"], "name": x.get("name", ""), "seconds": x.get("seconds", 0),
        "created": x.get("created", ""), "count": len(x.get("sentences") or []),
        "days_left": _days_left(x, now or datetime.now(UTC)),
        "plan_failed": bool(x.get("plan_failed")),  # 出方案失败过：页面不再自动出（§332 需求 11）
        "poor": bool(x.get("poor")),  # 声音不清楚，方案可能不全（§337 需求 11）
        "frames": x.get("frames") or "none",  # 画面：ok 留了图、read 读过字、none 没有画面、failed 取不出或看图失败（图已删）
    }  # fmt: skip


def _clean_name(name: str) -> str:
    stem = Path(name or "").name.rsplit(".", 1)[0].strip()
    return " ".join(stem.split())[:40] or "视频"


async def _run(user_id: str, job: dict[str, Any], work: Path, store: Any) -> None:
    loop = asyncio.get_running_loop()

    def progress(state: str, p: float) -> None:  # 在转写线程里调
        loop.call_soon_threadsafe(job.update, {"state": state, "progress": round(p, 2)})

    try:
        job["state"] = "queued" if _one.locked() else "audio"
        async with _one:
            job["state"] = "audio"
            out = await asyncio.to_thread(video_text.transcribe_file, work / "upload", progress)
        frames, frames_state = list(out.get("frames") or []), str(out.get("frames_state") or "none")
        item = {
            "id": job["id"], "name": job["name"], "seconds": out["seconds"],
            "created": datetime.now(UTC).isoformat(timespec="seconds"), "sentences": out["sentences"],
            "poor": video_text.quality(out["sentences"], out["seconds"])["poor"], "frames": frames_state,
        }  # fmt: skip
        if frames:
            await store.put(user_id, FRAME_KIND, job["id"], {"id": job["id"], "frames": [
                {"t": f["t"], "jpeg": base64.b64encode(f["jpeg"]).decode()} for f in frames]})  # fmt: skip
        await store.put(user_id, KIND, job["id"], item)
        _jobs.pop(user_id, None)
        _log.info(
            "video text done: seconds=%d sentences=%d frames=%d poor=%s ms=%d",
            out["seconds"], len(out["sentences"]), len(frames), item["poor"], out["ms"],
        )  # fmt: skip
        # 离开了页面也看得到结果：写一条系统消息（§235）
        await notify(user_id, "video_text", "视频转成文字了", f"「{job['name']}」可以生成方案了", link=PLANS_LINK)
    except video_text.VideoError as e:
        job.update(state="failed", error=str(e))
        _log.info("video text refused: reason=%s", type(e).__name__)
        await notify(user_id, "video_text", "视频没转成文字", str(e), level="warn", link=PLANS_LINK)
    except Exception as e:
        job.update(state="failed", error="这次没转成，稍后再传一次")
        _log.warning("video text failed: error_type=%s", type(e).__name__)
        await notify(user_id, "video_text", "视频没转成文字", "这次没转成，稍后再传一次", level="warn", link=PLANS_LINK)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _job_view(job: dict[str, Any] | None) -> dict[str, Any] | None:
    if job is None:
        return None
    keys = ("id", "name", "state", "progress", "error")
    return {k: job.get(k) for k in keys if k in job}


@router.get("/iron/api/video-text")
async def list_video_text(user_id: str = Depends(_verify()), store: Any = STORE) -> dict[str, Any]:
    from ironm_agent.web_video_plan import plan_job_view

    rows = sorted(await _alive(store, user_id), key=lambda x: x.get("created", ""), reverse=True)
    planned = {x.get("id") for x in await store.all(user_id, PLAN_KIND) if isinstance(x, dict)}
    job = _jobs.get(user_id)
    if job and job.get("state") == "failed":
        _jobs.pop(user_id, None)  # 失败的说一次就清掉
    return {
        "available": asr.available(),
        "limit": LIMIT,
        "max_mb": video_text.MAX_BYTES // (1024 * 1024),
        "max_minutes": video_text.MAX_SECONDS // 60,
        "keep_days": KEEP_DAYS,
        "job": _job_view(job),
        "items": [{**_summary(x), "planned": x["id"] in planned} for x in rows],
        "plan_job": plan_job_view(user_id),
    }


@router.get("/iron/api/video-text/{item_id}")
async def get_video_text(item_id: str, user_id: str = Depends(_verify()), store: Any = STORE) -> dict[str, Any]:
    x = next((r for r in await _alive(store, user_id) if r["id"] == item_id), None)
    if not x:
        raise HTTPException(404, "没有这条视频文字")
    return {**_summary(x), "sentences": x.get("sentences") or []}


@router.delete("/iron/api/video-text/{item_id}")
async def delete_video_text(item_id: str, user_id: str = Depends(_verify()), store: Any = STORE) -> dict[str, Any]:
    from ironm_agent.web_video_plan import busy, lock

    async with lock(user_id):  # 方案还在后台生成时回 429：不然跑完又写回一份删不掉的
        busy(user_id, item_id)
        if not await store.delete(user_id, KIND, item_id):
            raise HTTPException(404, "没有这条视频文字")
        await store.delete(user_id, PLAN_KIND, item_id)
        await store.delete(user_id, FRAME_KIND, item_id)
    return {"deleted": item_id}


@router.post("/iron/api/video-text")
async def upload_video(
    video: Annotated[UploadFile | None, File()] = None,
    user_id: str = Depends(_verify()),
    store: Any = STORE,
) -> dict[str, Any]:
    if not asr.available():
        raise HTTPException(503, "语音模型还没装好，暂时转不了")
    if video is None or not video.filename:
        raise HTTPException(422, "选一个视频")
    mime = (video.content_type or "").lower()
    if mime and not mime.startswith(("video/", "audio/")) and mime != "application/octet-stream":
        raise HTTPException(415, "只收视频或声音文件")
    if (job := _jobs.get(user_id)) and job.get("state") != "failed":
        raise HTTPException(429, "上一个视频还在转，转完再传")
    if len(await _alive(store, user_id)) >= LIMIT:
        raise HTTPException(409, f"最多存 {LIMIT} 条视频文字，先删掉几条不用的")
    work = Path(tempfile.mkdtemp(prefix=jobs.temp_prefix("video")))
    try:
        size = 0
        with (work / "upload").open("wb") as f:
            while chunk := await video.read(CHUNK):
                size += len(chunk)
                if size > video_text.MAX_BYTES:
                    raise HTTPException(413, "视频太大了，最大 500 MB")
                f.write(chunk)
        if size == 0:
            raise HTTPException(422, "这个文件是空的")
        try:
            seconds = await asyncio.to_thread(video_text.probe_seconds, work / "upload")
        except video_text.VideoError as e:
            raise HTTPException(415, str(e)) from None
        if seconds > video_text.MAX_SECONDS:
            raise HTTPException(413, "视频太长了，最长 30 分钟")
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    job = {"id": uuid.uuid4().hex[:12], "name": _clean_name(video.filename), "state": "queued", "progress": 0}
    _jobs[user_id] = job
    task = asyncio.create_task(jobs.tracked(user_id, "video_text", _run(user_id, job, work, store), store))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"job": _job_view(job)}
