"""他在记忆页改、删了哪类记忆（spec [2026-10-23] §333 需求 10）：算记错率用。

只记类别、来源、改还是删、这条记了多少天，不记内容。记错率 = 他改删的条数 ÷ 同来源写进去的条数，
看哪种来源（他说的、推测的、表单的……）、哪类记忆最常记错。
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

from ironm_agent.ddl import run_ddl

_log = logging.getLogger("ironm_agent.memory_fixes")

type Action = Literal["edit", "delete"]


@dataclass(frozen=True)
class Fix:
    category: str
    origin: str  # 记忆从哪来（Item.origin）
    action: str  # Action
    age_days: int  # 这条记了多少天被改删
    at: datetime


class FixStore(Protocol):
    async def add(self, user_id: str, fix: Fix) -> None: ...
    async def since(self, at: datetime) -> list[Fix]: ...


class FixBook:
    """内存版（测试用）。"""

    def __init__(self) -> None:
        self.rows: list[tuple[str, Fix]] = []

    async def add(self, user_id: str, fix: Fix) -> None:
        self.rows.append((user_id, fix))

    async def since(self, at: datetime) -> list[Fix]:
        return [f for _, f in self.rows if f.at >= at]


DDL = (
    """
CREATE TABLE IF NOT EXISTS ironm_memory_fix (
    id         bigserial PRIMARY KEY,
    user_id    text NOT NULL,
    category   text NOT NULL,
    origin     text NOT NULL,
    action     text NOT NULL,
    age_days   integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
)
""",
    "CREATE INDEX IF NOT EXISTS ironm_memory_fix_at ON ironm_memory_fix (created_at)",
)


class PgFixes:
    def __init__(self) -> None:
        self._ready = False

    async def _q(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        from mirobody.utils.db import execute_query

        if not self._ready:
            await run_ddl(*DDL)
            self._ready = True
        rows = await execute_query(sql, params, log_sql=False)
        return rows if isinstance(rows, list) else []

    async def add(self, user_id: str, fix: Fix) -> None:
        await self._q(
            "INSERT INTO ironm_memory_fix (user_id, category, origin, action, age_days, created_at)"
            " VALUES (:uid, :category, :origin, :action, :age, :at)",
            {"uid": user_id, "category": fix.category, "origin": fix.origin, "action": fix.action,
             "age": fix.age_days, "at": fix.at},
        )  # fmt: skip

    async def since(self, at: datetime) -> list[Fix]:
        rows = await self._q(
            "SELECT category, origin, action, age_days, created_at FROM ironm_memory_fix WHERE created_at >= :at",
            {"at": at},
        )
        return [Fix(r["category"], r["origin"], r["action"], int(r["age_days"]), r["created_at"]) for r in rows]


_default: FixStore | None = None


def default_fixes() -> FixStore:
    global _default
    if _default is None:
        _default = PgFixes()
    return _default


async def note(store: FixStore, user_id: str, item: Any, action: Action) -> None:
    """记一条改删（出错只记错误类型，不影响他改删）。item 是改删前的那条记忆。"""
    now = datetime.now().astimezone()
    try:
        age = max(0, (now - item.created).days)
        await store.add(user_id, Fix(str(item.category), str(item.origin), action, age, now))
    except Exception as e:
        _log.warning("memory fix note failed: error_type=%s", type(e).__name__)


def summary(fixes: Sequence[Fix], written: Counter[str] | None = None) -> dict[str, Any]:
    """按来源、类别汇总改删（只有计数）；给了各来源写进去的条数时算记错率。"""
    by_origin = Counter(f.origin for f in fixes)
    out: dict[str, Any] = {
        "total": len(fixes),
        "by_action": dict(Counter(f.action for f in fixes)),
        "by_origin": dict(by_origin),
        "by_category": dict(Counter(f.category for f in fixes).most_common()),
    }
    if written:
        out["fix_rate"] = {o: round(by_origin[o] / n, 3) for o, n in written.items() if n}
    return out
