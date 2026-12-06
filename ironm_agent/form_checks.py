"""动作视频分析落库（spec [2026-10-23] §336 需求 10）。

他发来的〔动作视频分析〕（设备上按规则从视频算的，video_check.py）以前只是一段聊天文字：没有日期，
不进记录，下次问"上次深蹲什么问题"无据可查。这里从那段文字里认出动作、结果和出现过的问题，
按天存一条；对话档案带最近 30 天的几条。内容加密存储，日志只记条数。
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from ironm_agent.ddl import run_ddl
from ironm_agent.video_check import CLOSE, OPEN

_log = logging.getLogger("ironm_agent.form_checks")

KEEP_DAYS = 30  # 档案带最近多少天的
SHOWN = 3  # 档案最多带几条
_MOVE = re.compile(r"动作：([^；;\n]{1,20})")
_RESULT = re.compile(r"结果：([^\n]{1,120})")
_FAULTS = re.compile(r"第 \d+ 个（第 \d+ 秒）：([^（\n]+)")
_CUE = re.compile(r"第 \d+ 秒：([^\n]{1,20})$", re.M)


@dataclass(frozen=True)
class FormCheck:
    day: date
    exercise: str
    result: str  # 设备算的结果那一句（做了几个、几个有问题）
    problems: tuple[str, ...] = field(default=())  # 出现过的问题，按出现的先后、去重

    def line(self) -> str:
        bits = f"{self.day.month}月{self.day.day}日 {self.exercise}：{self.result}"
        return bits + (f"；出现过：{'、'.join(self.problems)}" if self.problems else "")


def parse(text: str, day: date) -> FormCheck | None:
    """从他这句里认出〔动作视频分析〕那段；没有或认不出动作返回 None。"""
    i = text.find(OPEN)
    j = text.find(CLOSE, i)
    if i < 0 or j < 0:
        return None
    block = text[i + len(OPEN) : j]
    move = _MOVE.search(block)
    if move is None:
        return None
    result = _RESULT.search(block)
    names: list[str] = []
    for m in _FAULTS.finditer(block):
        names += [x.strip() for x in m.group(1).split("、") if x.strip()]
    for m in _CUE.finditer(block):
        names.append(m.group(1).strip())
    return FormCheck(day, move.group(1).strip(), result.group(1).strip() if result else "没写结果",
                     tuple(dict.fromkeys(names))[:6])  # fmt: skip


class FormCheckStore(Protocol):
    async def add(self, user_id: str, check: FormCheck) -> None: ...
    async def since(self, user_id: str, day: date) -> list[FormCheck]: ...


class FormCheckBook:
    """内存版（测试用）。"""

    def __init__(self) -> None:
        self.rows: dict[str, list[FormCheck]] = {}

    async def add(self, user_id: str, check: FormCheck) -> None:
        self.rows.setdefault(user_id, []).append(check)

    async def since(self, user_id: str, day: date) -> list[FormCheck]:
        return [x for x in self.rows.get(user_id, []) if x.day >= day]


DDL = (
    """
CREATE TABLE IF NOT EXISTS ironm_form_check (
    id         bigserial PRIMARY KEY,
    user_id    text NOT NULL,
    day        date NOT NULL,
    content    text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
)
""",
    "CREATE INDEX IF NOT EXISTS ironm_form_check_user ON ironm_form_check (user_id, day)",
)


class PgFormChecks:
    def __init__(self) -> None:
        self._ready = False

    async def _q(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        from mirobody.utils.db import execute_query

        if not self._ready:
            await run_ddl(*DDL)
            self._ready = True
        rows = await execute_query(sql, params, log_sql=False)
        return rows if isinstance(rows, list) else []

    async def add(self, user_id: str, check: FormCheck) -> None:
        body = {**asdict(check), "day": check.day.isoformat()}
        await self._q(
            "INSERT INTO ironm_form_check (user_id, day, content) VALUES (:uid, :day, encrypt_content(:content))",
            {"uid": user_id, "day": check.day, "content": json.dumps(body, ensure_ascii=False)},
        )

    async def since(self, user_id: str, day: date) -> list[FormCheck]:
        rows = await self._q(
            "SELECT decrypt_content(content) AS content FROM ironm_form_check WHERE user_id = :uid AND day >= :day"
            " ORDER BY day, created_at",
            {"uid": user_id, "day": day},
        )
        out = []
        for r in rows:
            d = json.loads(r["content"])
            out.append(FormCheck(date.fromisoformat(d["day"]), d["exercise"], d["result"], tuple(d.get("problems") or ())))
        return out


_default: FormCheckStore | None = None


def default_form_checks() -> FormCheckStore:
    global _default
    if _default is None:
        _default = PgFormChecks()
    return _default


async def save(store: FormCheckStore, user_id: str, text: str, day: date) -> bool:
    """他这句带了分析就存一条；同一天同样的内容已经存过就不再存（12-02 审查）；出错只记错误类型。"""
    got = parse(text, day)
    if got is None:
        return False
    try:
        if got in await store.since(user_id, day):
            return True  # 已经存着了
        await store.add(user_id, got)
    except Exception as e:
        _log.warning("form check save failed: error_type=%s", type(e).__name__)
        return False
    return True


async def recent_lines(store: FormCheckStore, user_id: str, today: date) -> list[str]:
    """档案里一行：最近 30 天的几次动作检查（新的在前）。"""
    try:
        got = await store.since(user_id, today - timedelta(days=KEEP_DAYS))
    except Exception as e:
        _log.warning("form checks unavailable: error_type=%s", type(e).__name__)
        return []
    # since 按存的先后（旧的在前）；倒过来再按天排，同一天也是新存的在前（12-02 审查：以前留的是最早 3 段）
    return [x.line() for x in sorted(reversed(got), key=lambda x: x.day, reverse=True)[:SHOWN]]


def lines_text(lines: Sequence[str]) -> str:
    return "最近的动作视频检查（他手机上按规则算的，不是看了视频）：" + "；".join(lines) if lines else ""


def _now() -> datetime:
    return datetime.now().astimezone()
