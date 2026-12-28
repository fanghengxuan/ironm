"""按钮带来的对话意图（spec [2026-10-23] §342）：网页上"让 IronM 按现在的器械调""让 IronM 排一份"这类按钮，
发问题前先告诉这里"这一轮是要改或排计划"，紧接着的那一轮取走。

mirobody 的 /api/chat 拒收多余字段、vendor 不改，所以意图不跟问题一起走，单独记一下。存在库里（§485：服务重启、
换进程都认得）；只管紧接着的一轮，过 TTL 秒没发就作废。存不了、读不到只是少一次提醒，不影响回答。
"""

from __future__ import annotations

import logging
import time
from typing import Literal

from ironm_agent.recipes import DietStore, default_diet_store

type Intent = Literal["plan"]
INTENTS: frozenset[str] = frozenset({"plan"})
TTL = 120.0  # 点了按钮到问题发出去，正常一两秒；留足网慢、要先建会话的时间
KIND = "chat_intent"
_log = logging.getLogger("ironm_agent.run")


async def put(user_id: str, kind: Intent, now: float | None = None, store: DietStore | None = None) -> None:
    try:
        at = time.time() if now is None else now
        await (store or default_diet_store()).put(user_id, KIND, "now", {"kind": kind, "at": at})
    except Exception as e:
        _log.warning("chat intent not kept: error_type=%s", type(e).__name__)


async def take(user_id: str, now: float | None = None, store: DietStore | None = None) -> Intent | None:
    """取走这个人刚点按钮带来的意图（取一次就没了）；过期的、没有的、读不到的返回 None。"""
    try:
        db = store or default_diet_store()
        got = await db.get(user_id, KIND, "now")
        if not got or not await db.delete(user_id, KIND, "now"):  # 删成了的那一轮才算取到
            return None
    except Exception as e:
        _log.warning("chat intent unavailable: error_type=%s", type(e).__name__)
        return None
    t = time.time() if now is None else now
    return "plan" if got.get("kind") == "plan" and t - float(got.get("at") or 0) <= TTL else None
