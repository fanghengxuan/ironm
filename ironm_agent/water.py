"""喝水（spec [2026-10-23] §448）：每次喝的记成 mirobody 的"饮水量"健康记录，撤回用它自带的撤回；
目标存在 iron-m 自己的小表，没设就按中国居民膳食指南（2022）：女 1500、男 1700，不知道性别按 1500。

一天按这个人的时区算。日志不写数值。
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from ironm_agent.ddl import run_ddl

_log = logging.getLogger("ironm_agent.water")

NAME = "waters"  # mirobody 指标目录里饮水量（DIETARY_WATER）的名字，标准单位是升
SOURCE = "iron-m 手动记录"
GUIDE = {"female": 1500, "male": 1700}  # 中国居民膳食指南（2022），见 kb.yaml K13
GUIDE_UNKNOWN = 1500
MIN_ML, MAX_ML = 10, 2000  # 一次记的量
GOAL_MIN, GOAL_MAX = 500, 6000

DDL = """
CREATE TABLE IF NOT EXISTS ironm_water_goal (
    user_id    text PRIMARY KEY,
    ml         integer NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
)
"""


@dataclass(frozen=True)
class Drink:
    id: int
    ml: int
    at: datetime  # 这个人当地的钟点


def _server_zone() -> str:
    """服务器的时区名（容器里 TZ=Asia/Shanghai，§204）；认不出就 UTC。"""
    name = os.environ.get("TZ", "")
    if not name and os.path.islink("/etc/localtime"):
        name = os.readlink("/etc/localtime").split("zoneinfo/")[-1]
    try:
        ZoneInfo(name)
    except Exception:
        return "UTC"
    return name


def default_goal(sex: str | None) -> int:
    return GUIDE.get(sex or "", GUIDE_UNKNOWN)


def to_ml(value: Any, unit: Any) -> int | None:
    """底座按标准单位（升）存；手动记的也可能是毫升。认不出的单位不算。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    u = str(unit or "").strip().lower()
    if u in ("l", "升"):
        return round(v * 1000)
    if u in ("ml", "毫升"):
        return round(v)
    return None


class WaterStore(Protocol):
    async def add(self, user_id: str, ml: int) -> None: ...
    async def day(self, user_id: str, day: date | None = None) -> list[Drink]: ...
    async def remove(self, user_id: str, drink_id: int) -> bool: ...
    async def goal(self, user_id: str) -> int | None: ...
    async def set_goal(self, user_id: str, ml: int | None) -> None: ...
    async def today(self, user_id: str) -> date: ...


class MemoryWater:
    """测试用。"""

    def __init__(self, now: datetime | None = None) -> None:
        self.rows: list[tuple[str, Drink]] = []
        self.goals: dict[str, int] = {}
        self.now = now

    def _now(self) -> datetime:
        return self.now or datetime.now()

    async def today(self, user_id: str) -> date:
        return self._now().date()

    async def add(self, user_id: str, ml: int) -> None:
        self.rows.append((user_id, Drink(len(self.rows) + 1, ml, self._now())))

    async def day(self, user_id: str, day: date | None = None) -> list[Drink]:
        d = day or await self.today(user_id)
        return [x for u, x in self.rows if u == user_id and x.at.date() == d]

    async def remove(self, user_id: str, drink_id: int) -> bool:
        before = len(self.rows)
        self.rows = [(u, x) for u, x in self.rows if not (u == user_id and x.id == drink_id)]
        return len(self.rows) < before

    async def goal(self, user_id: str) -> int | None:
        return self.goals.get(user_id)

    async def set_goal(self, user_id: str, ml: int | None) -> None:
        if ml is None:
            self.goals.pop(user_id, None)
        else:
            self.goals[user_id] = ml


class MirobodyWater:
    """线上：写进 mirobody 的健康记录。"""

    _ready = False

    async def _q(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        from mirobody.utils.db import execute_query

        if not MirobodyWater._ready:
            await run_ddl(DDL)
            MirobodyWater._ready = True
        rows = await execute_query(sql, params, log_sql=False)
        return rows if isinstance(rows, list) else []

    async def _tz(self, user_id: str) -> str:
        from mirobody.collect import observations

        tz = await observations.user_tz(str(user_id))
        return (
            _server_zone() if tz == "UTC" else tz
        )  # 账户没设时区（底座当 UTC）：和记录页、饮食一样按服务器的日子

    async def today(self, user_id: str) -> date:
        return datetime.now(ZoneInfo(await self._tz(user_id))).date()

    async def add(self, user_id: str, ml: int) -> None:
        from mirobody.collect import observations
        from mirobody.kernel import series

        tz = await self._tz(user_id)
        when = datetime.now(ZoneInfo(tz)).replace(
            tzinfo=None
        )  # 当地钟点；连点两下也是两条（时间到微秒）
        draft = observations.Draft(name_text=NAME, observed_start=when, value_text=str(ml),
                                   unit_text="mL", note_text=SOURCE)  # fmt: skip
        prov = observations.Provenance(observations.MODALITY_MANUAL, "api", "api:iron-m",
                                       source_class=series.SOURCE_MANUAL)  # fmt: skip
        report = await observations.ingest(str(user_id), [draft], prov, user_tz=tz,
                                           on_conflict=observations.ON_CONFLICT_REASSERT)  # fmt: skip
        _log.info("water added: inserted=%d", int(report.inserted))

    async def day(self, user_id: str, day: date | None = None) -> list[Drink]:
        from mirobody.collect import PostgresHealthQuery

        tz = ZoneInfo(await self._tz(user_id))
        d = day or datetime.now(tz).date()
        page = await PostgresHealthQuery(reported=True).records(
            str(user_id), kind="all", keywords=NAME, start_time=d, end_time=d, limit=200
        )
        out = []
        for r in page["rows"]:
            ml = to_ml(r.get("value"), r.get("unit"))
            try:
                at = datetime.fromisoformat(
                    str(r.get("observed_start") or "")
                )  # 底座给的是 ISO 文字
            except ValueError:
                continue
            if str(r.get("name") or "").lower() != NAME or ml is None:
                continue
            at = at.astimezone(tz).replace(tzinfo=None) if at.tzinfo else at
            if at.date() == d:
                out.append(Drink(int(r["row_id"]), ml, at))
        return sorted(out, key=lambda x: (x.at, x.id))

    async def remove(self, user_id: str, drink_id: int) -> bool:
        from mirobody.collect import observations

        done = bool(await observations.retract(str(user_id), [drink_id]) > 0)
        _log.info("water removed: done=%s", done)
        return done

    async def goal(self, user_id: str) -> int | None:
        rows = await self._q(
            "SELECT ml FROM ironm_water_goal WHERE user_id = :uid", {"uid": user_id}
        )
        return int(rows[0]["ml"]) if rows else None

    async def set_goal(self, user_id: str, ml: int | None) -> None:
        if ml is None:
            await self._q("DELETE FROM ironm_water_goal WHERE user_id = :uid", {"uid": user_id})
            return
        await self._q(
            "INSERT INTO ironm_water_goal (user_id, ml) VALUES (:uid, :ml)"
            " ON CONFLICT (user_id) DO UPDATE SET ml = EXCLUDED.ml, updated_at = now()",
            {"uid": user_id, "ml": ml},
        )


_default: WaterStore | None = None


def default_water() -> WaterStore:
    global _default
    if _default is None:
        _default = MirobodyWater()
    return _default
