"""服务重启时，做到一半的后台工作别没了下文（spec [2026-10-23] §485 需求 4）。

- 要跑几十秒以上的（视频转文字、出方案、导入健康数据）：开始时在库里留个记号，做完删掉；服务起来时还在的就是
  被打断的，写一条系统消息告诉他重来。没删掉的上传文件一起清掉（视频不留）。
- 答完之后在后台存的（记忆、轨迹、管家评估）：关停时等它们做完，最多 DRAIN_S 秒。
shortcut: 按"一个服务进程"写的：同一台机器上另一个活着的进程不动它，别的机器上的一律当作已停；要开多台时改成按心跳判断。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import socket
import tempfile
import time
import weakref
from collections.abc import AsyncIterator, Coroutine
from pathlib import Path
from typing import Any, Literal

from ironm_agent.notices import notify
from ironm_agent.recipes import DietBook, DietStore, PgDiet, default_diet_store

type What = Literal["video_text", "video_plan", "apple_import"]
KIND = "bg_job"
DRAIN_S = 8.0  # docker stop 默认 10 秒后强杀，留 2 秒收尾
SAID: dict[str, tuple[str, str, str]] = {  # 标题、说明、点了去哪
    "video_text": ("视频没转完", "服务重启，转到一半断了，再传一次就行", "#atlas/plans"),
    "video_plan": ("视频方案没生成完", "服务重启，做到一半断了，再点一次生成", "#atlas/plans"),
    "apple_import": ("健康数据没导完", "服务重启，导到一半断了，再传一次就行，导过的不会重复", ""),
}
AGENTS: weakref.WeakSet[Any] = weakref.WeakSet()  # 活着的 IronMAgent，关停时等它们的后台任务
_TEMP = re.compile(r"^ironm-(?:video|upload|apple)-(\d+)-")
_log = logging.getLogger("ironm_agent.jobs")


def temp_prefix(name: Literal["video", "upload", "apple"]) -> str:
    """临时文件名里带进程号：启动时只清已经停了的进程留下的。"""
    return f"ironm-{name}-{os.getpid()}-"


def _running(pid: int) -> bool:
    if pid == os.getpid():  # 刚起来，自己还没开始做事：是上一个用这个号的（容器里总是同一个号）
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


async def tracked(user_id: str, what: What, work: Coroutine[Any, Any, None], store: DietStore | None = None) -> None:
    """做 work；做的时候库里有记号，被打断（取消、进程没了）时记号留着。记不下不影响做事。"""
    db = store or default_diet_store()
    try:
        await db.put(user_id, KIND, what, {"pid": os.getpid(), "host": socket.gethostname()})
    except Exception as e:
        _log.warning("job mark failed: error_type=%s", type(e).__name__)
    try:
        await work
    except Exception as e:  # work 自己会记下失败，这里只保证记号删掉
        _log.warning("job failed: what=%s error_type=%s", what, type(e).__name__)
    try:
        await db.delete(user_id, KIND, what)
    except Exception as e:
        _log.warning("job unmark failed: error_type=%s", type(e).__name__)


async def _marks(db: DietStore) -> list[tuple[str, str, dict[str, Any]]]:
    if isinstance(db, PgDiet):
        rows = await db._q("SELECT user_id, key, decrypt_content(content) AS content FROM ironm_diet_kv WHERE kind = :k", {"k": KIND})
        return [(str(r["user_id"]), str(r["key"]), json.loads(r["content"] or "{}")) for r in rows]
    return [(u, key, v) for (u, k, key), v in db.rows.items() if k == KIND] if isinstance(db, DietBook) else []


async def recover(store: DietStore | None = None, temp: Path | None = None) -> int:
    """服务起来时：清掉没删的上传文件，告诉被打断的人。返回通知了几条。"""
    for p in (temp or Path(tempfile.gettempdir())).glob("ironm-*"):
        if (m := _TEMP.match(p.name)) and not _running(int(m[1])):
            with contextlib.suppress(OSError):
                shutil.rmtree(p) if p.is_dir() else p.unlink()
    told = 0
    try:
        db = store or default_diet_store()
        for user_id, what, mark in await _marks(db):
            if mark.get("host") == socket.gethostname() and _running(int(mark.get("pid") or 0) or os.getpid()):
                continue
            if await db.delete(user_id, KIND, what) and what in SAID:
                title, text, link = SAID[what]
                told += await notify(user_id, what, title, text, level="warn", link=link)
    except Exception as e:
        _log.warning("job recover failed: error_type=%s", type(e).__name__)
    return told


def _pending() -> set[asyncio.Task[Any]]:
    from ironm_agent import coach_state, next_targets, review, web

    groups = [coach_state._BACKGROUND, next_targets._BACKGROUND, review._BACKGROUND, web._BACKGROUND, *(a._tasks for a in AGENTS)]
    return {t for g in groups for t in g if not t.done()}


async def drain(limit: float = DRAIN_S) -> int:
    """等答后要存的做完（做完的可能又带出新的，接着等）；到时间就不等了。返回还剩几件。"""
    end = time.monotonic() + limit
    while (left := _pending()) and (wait := end - time.monotonic()) > 0:
        await asyncio.wait(left, timeout=wait)
    if left:
        _log.warning("shutdown: background tasks left=%d", len(left))
    return len(left)


@contextlib.asynccontextmanager
async def lifespan(_: Any) -> AsyncIterator[None]:
    recovering = asyncio.create_task(recover())  # 不耽误启动
    try:
        yield
    finally:
        recovering.cancel()
        await drain()
