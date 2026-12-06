"""进行中的训练（spec [2026-10-23] §71）：选动作开始训练，一组一组记重量、次数、用时，结束后存成训练记录。

存在服务端（浏览器只存登录凭证，§19）：每改一处都存，刷新、锁屏回来接着练。一个人同时只有一个；
6 小时没动自动结束，只保存完成的组。另存每个动作改过的组间休息秒数，下次照用。
数据库版内容用 mirobody 的加密函数加密；日志不写内容。
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from ironm_agent.ddl import run_ddl
from ironm_agent.exercises import library
from ironm_agent.progression import Decided, coach_target, history
from ironm_agent.protools.movement import same
from ironm_agent.start_weight import needs_weight, start_of
from ironm_agent.training import LogItem, Plan, SetDone, WorkoutLog

IDLE = timedelta(hours=6)
REST_BARBELL, REST_DEFAULT = 120, 90
MAX_MINUTES = 300
DEFAULT_SETS = 3


class LiveSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight_kg: float | None = Field(default=None, ge=0, le=500)
    reps: int | None = Field(default=None, ge=0, le=100)
    seconds: int | None = Field(default=None, ge=1, le=3600)  # 这组用时：计时了才有
    done: bool = False
    at: datetime | None = None  # 完成的时间


class LiveItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise: str = Field(min_length=1, max_length=30)
    timed: bool = False  # 计时类：记秒数不记次数
    rest: int = Field(default=REST_DEFAULT, ge=15, le=600)  # 组间休息秒数
    target: str = Field(default="", max_length=40)  # 计划目标或上次做的，给他看
    best: float | None = Field(
        default=None, ge=0, le=1000
    )  # 以前最好的一组的估算最大重量：只用来提醒"比以前重不少，是不是多按了"
    best_kg: float | None = Field(default=None, ge=0, le=1000)  # 以前最好的一组（更重的优先，一样重看次数）：破纪录按它比
    best_reps: int | None = Field(default=None, ge=0, le=1000)
    plan_kg: float | None = Field(
        default=None, ge=0, le=1000
    )  # 开始时预填的重量（计划目标或上次的），训练中自己调的上下限按它算（§104）
    sets: list[LiveSet] = Field(default_factory=list, max_length=20)
    cardio: bool = False  # 有氧：一段一行只记时长（页面填分钟，存秒）（§130）
    tip: str = Field(default="", max_length=40)  # 没记过重量的动作：怎么试出重量的一句话（§229）
    goal_s: int | None = Field(default=None, ge=1, le=3600)  # 按秒做的：每组目标几秒，计时到点会响（§343 需求 2）


class Live(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    started: datetime
    updated: datetime
    session: str = Field(default="", max_length=16)  # 按计划的哪一次（从首页开始时）
    items: list[LiveItem] = Field(default_factory=list, max_length=15)
    no_heavier: bool = False  # 不能比计划重：特殊人群（§95）或这次训练说过疼（§104）


class LiveError(ValueError):
    """用户可以看懂的错误（接口返回 422）。"""


class LiveStore(Protocol):
    async def get(self, user_id: str) -> Live | None: ...
    async def save(self, user_id: str, live: Live) -> None: ...
    async def clear(self, user_id: str) -> None: ...
    async def rests(self, user_id: str) -> dict[str, int]: ...
    async def set_rest(self, user_id: str, exercise: str, seconds: int) -> None: ...


class LiveBook:
    """内存版（测试用）。"""

    def __init__(self) -> None:
        self.live: dict[str, Live] = {}
        self.rest: dict[str, dict[str, int]] = {}

    async def get(self, user_id: str) -> Live | None:
        return self.live.get(user_id)

    async def save(self, user_id: str, live: Live) -> None:
        self.live[user_id] = live

    async def clear(self, user_id: str) -> None:
        self.live.pop(user_id, None)

    async def rests(self, user_id: str) -> dict[str, int]:
        return dict(self.rest.get(user_id, {}))

    async def set_rest(self, user_id: str, exercise: str, seconds: int) -> None:
        self.rest.setdefault(user_id, {})[exercise] = seconds


DDL = """
CREATE TABLE IF NOT EXISTS ironm_live (
    user_id    text PRIMARY KEY,
    content    text,
    rests      text,
    updated_at timestamptz NOT NULL DEFAULT now()
)
"""


class PgLive:
    """数据库版：每人一行；进行中的训练和改过的休息秒数都加密后存。"""

    def __init__(self) -> None:
        self._ready = False

    async def _q(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        from mirobody.utils.db import execute_query

        if not self._ready:
            await run_ddl(DDL)
            self._ready = True
        rows = await execute_query(sql, params, log_sql=False)
        return rows if isinstance(rows, list) else []

    async def _row(self, user_id: str) -> dict[str, Any]:
        rows = await self._q(
            "SELECT decrypt_content(content) AS content, decrypt_content(rests) AS rests"
            " FROM ironm_live WHERE user_id = :uid",
            {"uid": user_id},
        )
        return rows[0] if rows else {}

    async def get(self, user_id: str) -> Live | None:
        raw = (await self._row(user_id)).get("content")
        return Live.model_validate_json(raw) if raw else None

    async def save(self, user_id: str, live: Live) -> None:
        await self._q(
            "INSERT INTO ironm_live (user_id, content) VALUES (:uid, encrypt_content(:c))"
            " ON CONFLICT (user_id) DO UPDATE SET content = EXCLUDED.content, updated_at = now()",
            {"uid": user_id, "c": live.model_dump_json()},
        )

    async def clear(self, user_id: str) -> None:
        await self._q(
            "UPDATE ironm_live SET content = NULL, updated_at = now() WHERE user_id = :uid",
            {"uid": user_id},
        )

    async def rests(self, user_id: str) -> dict[str, int]:
        raw = (await self._row(user_id)).get("rests")
        return {str(k): int(v) for k, v in json.loads(raw).items()} if raw else {}

    async def set_rest(self, user_id: str, exercise: str, seconds: int) -> None:
        rests = await self.rests(user_id)
        rests[exercise] = seconds
        await self._q(
            "INSERT INTO ironm_live (user_id, rests) VALUES (:uid, encrypt_content(:r))"
            " ON CONFLICT (user_id) DO UPDATE SET rests = EXCLUDED.rests",
            {"uid": user_id, "r": json.dumps(rests, ensure_ascii=False)},
        )


_default: LiveStore | None = None


def default_live() -> LiveStore:
    global _default
    if _default is None:
        _default = PgLive()
    return _default


# ---- 开始、预先填好 ---------------------------------------------------------------------------


def _move(name: str) -> Any:
    return next((x for x in library().exercises if x.name == name), None)


def _found(name: str) -> Any:
    """按名字认到的动作（全名、常见说法，§328）；记什么、休息多久照它来。能加哪些动作仍只认全名（known）。"""
    from ironm_agent.protools.movement import find

    m = find(name)
    return m.exercise if m is not None else None


def _said(name: str) -> Any:
    """常见叫法对应的动作（"骑车"是骑行）：只用来判断记什么（有氧只记时长、不让填重量，§196 复核），不放宽能加哪些动作。"""
    from ironm_agent.protools.movement import SAYS

    real = next((v for k, v in sorted(SAYS.items(), key=lambda kv: -len(kv[0])) if k in name), None)
    return _move(real) if real else None


def rest_of(name: str, rests: dict[str, int]) -> int:
    """组间休息：改过的照用；杠铃动作 120 秒，其余 90 秒。"""
    if name in rests:
        return rests[name]
    move = _found(name)
    return REST_BARBELL if move is not None and "杠铃" in move.equipment else REST_DEFAULT


def new_item(
    name: str,
    plan: Plan | None,
    logs: Sequence[WorkoutLog],
    rests: dict[str, int],
    decided: Mapping[str, Decided] | None = None,
    mode: str | None = None,
    basis: Any = None,
) -> LiveItem:
    """一个动作：重量和次数按管家定的下次目标预先填好；管家没定（或已经不适用）的逐组照上次，
    没做过的按计划写组数；都没有时空着（§163 需求 6：不按规则算进阶）。
    mode：我的动作（§198）自己选的记法（strength / timed / cardio），有就按它。"""
    move = _found(name) or _said(name)
    cardio = mode == "cardio" if mode else bool(move is not None and move.part == "有氧")
    timed = (mode == "timed" if mode else bool(move is not None and move.timed)) or cardio
    planned = (
        next((x for s in sorted(plan.sessions, key=lambda s: s.day != date.today().isoweekday())
              for x in s.items if same(x.exercise, name)), None)  # 今天那一次排前面（复核 11-05）
        if plan
        else None
    )
    last = history(name, logs)
    n = planned.sets if planned else len(last[0][1]) if last else DEFAULT_SETS
    weight: float | None = None
    reps: int | None = None
    seconds: int | None = None
    target = ""
    mine = coach_target(planned, logs, decided) if planned is not None else None
    if mine is not None:
        weight, target, n = mine.weight_kg, f"目标 {mine.text()}", mine.sets
        nums = [int(x) for x in mine.reps.replace("–", "-").split("-") if x.strip().isdigit()]
        reps = nums[0] if nums else None
    elif last:
        prev = last[0][1][-1]
        weight, reps, seconds = prev.weight_kg, prev.reps or None, prev.seconds
        target = "上次 " + "、".join(
            (f"{x.seconds} 秒" if not x.reps and x.seconds else
             f"{x.weight_kg:g}×{x.reps}" if x.weight_kg else f"{x.reps} 次") for x in last[0][1]
        )  # fmt: skip
    elif planned is not None:
        target = f"计划 {planned.sets} 组 × {planned.reps}"
    if cardio:  # 有氧（§130）：一段，按计划写的分钟或上次的时长预填，不记重量和次数
        mins = (
            re.match(r"\s*(\d+)", planned.reps)
            if planned is not None and "分钟" in planned.reps
            else None
        )
        secs = int(mins.group(1)) * 60 if mins else (last[0][1][-1].seconds if last else None)
        target = (
            f"计划 {planned.reps}"
            if planned is not None
            else (f"上次 {round(secs / 60)} 分钟" if secs else "")
        )
        return LiveItem(exercise=name, timed=True, cardio=True, rest=rest_of(name, rests), target=target[:40],
                        best=None, plan_kg=None, sets=[LiveSet(seconds=secs)])  # fmt: skip
    one = LiveSet(
        weight_kg=weight, reps=None if timed else reps, seconds=seconds if timed else None
    )
    sets = [one.model_copy() for _ in range(max(1, min(n, 20)))]
    if mine is None and last:  # 管家没定：逐组照上次填，组数照计划（多出的组照上次最后一组）
        was = [LiveSet(weight_kg=x.weight_kg, reps=None if timed else (x.reps or None),
                       seconds=x.seconds if timed else None) for x in last[0][1][:20]]  # fmt: skip
        k = max(1, min(n, 20)) if planned is not None else len(was)
        sets = [(was[i] if i < len(was) else was[-1]).model_copy() for i in range(k)]
    tip = ""
    if not timed and sets[0].weight_kg is None and needs_weight(name, planned.reps if planned else None):
        start = start_of(name, logs, date.today(), basis=basis)  # 没记过重量：按基本信息的建议重量先填好（§249）
        tip = start.hint
        if start.kind == "suggest" and not last:
            sets = [x.model_copy(update={"weight_kg": start.weight_kg}) for x in sets]
    top = best_set(name, logs)
    goal = None
    if timed:  # 教练定的、计划写的（"30–45 秒"取前一个数），都没有用上次做的（§343 需求 2）
        goal = (goal_seconds(mine.reps) if mine is not None else None) or (
            goal_seconds(planned.reps) if planned is not None else None) or (last[0][1][-1].seconds if last else None)
    return LiveItem(exercise=name, timed=timed, rest=rest_of(name, rests), target=target[:40],
                    best=best_e1rm(name, logs), best_kg=top[0] if top else None, best_reps=top[1] if top else None,
                    plan_kg=sets[0].weight_kg, sets=sets, tip=tip,
                    goal_s=goal if goal and 1 <= goal <= 3600 else None)  # fmt: skip


_GOAL = re.compile(r"(\d+)\s*(?:[-–~～到至]\s*\d+\s*)?(秒|分钟)")


def goal_seconds(reps: str) -> int | None:
    """次数写法里的目标秒数："30–45 秒"→30、"每侧 20 秒"→20、"1–2 分钟"→60；没写秒、分钟的返回 None。"""
    m = _GOAL.search(reps or "")
    if m is None:
        return None
    n = int(m.group(1))
    return n * 60 if m.group(2) == "分钟" else n


def _e1rm(weight: float | None, reps: int | None) -> float | None:
    from ironm_agent.protools.strength import epley

    if not weight or not reps or reps > 30:
        return None
    return round(epley(weight, reps), 1)


def best_e1rm(name: str, logs: Sequence[WorkoutLog]) -> float | None:
    """这个动作以前最好的一组（估算最大重量）；没做过、没记重量返回 None。"""
    got = [e for _, sets in history(name, logs) for s in sets if (e := _e1rm(s.weight_kg, s.reps))]
    return max(got) if got else None


def best_set(name: str, logs: Sequence[WorkoutLog]) -> tuple[float, int] | None:
    """这个动作以前最好的一组（重量、次数）：更重的优先，一样重次数多的优先；没做过、没记重量返回 None。"""
    from ironm_agent.share import best

    got = [b for x in logs if x.done for it in x.items if same(it.exercise, name) and (b := best(it))]
    return max(got) if got else None


def records(log: WorkoutLog, before: Sequence[WorkoutLog]) -> list[dict[str, Any]]:
    """这次破了的纪录：最好的一组比以前最好的更重，一样重看次数（以前没做过的不算）。
    和分享卡、记录页是同一个算法（负责人 12-02 定，§328），只多带上以前最好的那一组。"""
    from ironm_agent import share
    from ironm_agent.protools.movement import key

    earlier = share.earlier_best(log, before)
    return [{**r, "before_kg": earlier[key(r["exercise"])][0], "before_reps": earlier[key(r["exercise"])][1]}
            for r in share.records(log, before)]  # fmt: skip


def known(name: str) -> str:
    move = _move(" ".join(str(name).split()))
    if move is None:
        raise LiveError("动作库里没有这个动作")
    return str(move.name)


def stale(live: Live, now: datetime) -> bool:
    return now - live.updated > IDLE


# ---- 结束：存成训练记录 -------------------------------------------------------------------------


def summary(live: Live, now: datetime) -> dict[str, Any]:
    done = [(it, s) for it in live.items for s in it.sets if s.done]
    return {
        "minutes": minutes_of(live, now),
        "exercises": len({it.exercise for it, _ in done}),
        "sets": len(done),
        "volume": round(
            sum((s.weight_kg or 0) * (s.reps or 0) for it, s in done if not it.timed), 1
        ),
    }


def minutes_of(live: Live, now: datetime) -> int:
    return max(1, min(MAX_MINUTES, round((now - live.started).total_seconds() / 60)))


def to_log(
    live: Live, day: date, now: datetime, rpe: int | None = None, note: str = ""
) -> WorkoutLog | None:
    """只含完成的组；一组都没完成时为 None。"""
    items = [
        LogItem(
            exercise=it.exercise,
            done_sets=[
                SetDone(reps=s.reps or 0, weight_kg=s.weight_kg, seconds=s.seconds, at=s.at)
                for s in it.sets
                if s.done
            ],
        )
        for it in live.items
        if any(s.done for s in it.sets)
    ]
    if not items:
        return None
    return WorkoutLog(day=day, session=live.session, items=items[:15], rpe=rpe,
                      minutes=minutes_of(live, now), note=note)  # fmt: skip


def fresh(session: str, items: list[LiveItem], now: datetime) -> Live:
    return Live(id=uuid.uuid4().hex[:16], started=now, updated=now, session=session, items=items)
