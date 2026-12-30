"""告诉我们（spec §529）：用户写一段话，团队在管理后台看。内容加密存；表里有 user_id，导出、注销自动带上。
不发给模型、不发给第三方；日志只记发生了。"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ironm_agent import web_account
from ironm_agent.ddl import run_ddl

_log = logging.getLogger("ironm_agent.feedback")
router = APIRouter()

PER_DAY = 10
DDL = """
CREATE TABLE IF NOT EXISTS ironm_feedback (
    id         text PRIMARY KEY,
    user_id    text NOT NULL,
    content    text NOT NULL,
    app        text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    done_at    timestamptz
)
"""
_ready = False


async def query(sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    global _ready
    if not _ready:
        await run_ddl(DDL)
        _ready = True
    return await web_account._query(sql, params or {})


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=500)
    app: str = Field(default="", max_length=60)  # App 版本和手机系统


@router.post("/iron/api/feedback")
async def send(body: FeedbackIn, user_id: str = Depends(web_account._verify())) -> dict[str, Any]:
    rows = await query(
        "SELECT count(*) AS n FROM ironm_feedback WHERE user_id = :uid AND created_at > now() - interval '1 day'",
        {"uid": user_id},
    )
    if rows and rows[0]["n"] >= PER_DAY:
        raise HTTPException(429, f"一天最多发 {PER_DAY} 条，明天再发")
    await query(
        "INSERT INTO ironm_feedback (id, user_id, content, app) VALUES (:id, :uid, encrypt_content(:text), :app)",
        {"id": uuid.uuid4().hex, "uid": user_id, "text": body.text, "app": body.app},
    )
    _log.info("feedback received")
    return {"ok": True}


async def inbox(tz: str) -> list[dict[str, Any]]:
    """给管理后台看的：没处理的在前，最多 200 条。用户写之前就告诉了他团队会看，所以这里解密。"""
    return await query(
        "SELECT id, user_id AS author, decrypt_content(content) AS text, app, done_at IS NOT NULL AS done,"
        " to_char(created_at AT TIME ZONE :tz, 'YYYY-MM-DD HH24:MI') AS at FROM ironm_feedback"
        " ORDER BY done_at IS NOT NULL, created_at DESC LIMIT 200",
        {"tz": tz},
    )


async def finish(id: str) -> str:
    """标成处理了；返回是谁发的，没有这条或已经处理过为空。"""
    rows = await query(
        "UPDATE ironm_feedback SET done_at = now() WHERE id = :id AND done_at IS NULL RETURNING user_id", {"id": id}
    )
    return str(rows[0]["user_id"]) if rows else ""
