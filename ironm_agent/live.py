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

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ironm_agent.comeback import eased_why, fewer, idle, lighter, shorter
from ironm_agent.ddl import run_ddl
from ironm_agent.exercises import library
from ironm_agent.gear import step_down, too_heavy
from ironm_agent.progression import Decided, coach_target, eased_target, history
from ironm_agent.protools.movement import same
from ironm_agent.start_weight import needs_weight, start_of
from ironm_agent.training import LogItem, Plan, SetDone, SetKind, WorkoutLog, tidy_pairs

IDLE = timedelta(hours=6)
REST_BARBELL, REST_DEFAULT = 120, 90
MAX_MINUTES = 300
DEFAULT_SETS = 3
MAX_SECONDS = 36000  # 一组最多记多久：和页面能填的 600 分钟一样


class LiveSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight_kg: float | None = Field(default=None, ge=0, le=500)
    reps: int | None = Field(default=None, ge=0, le=100)
    seconds: int | None = Field(default=None, ge=1, le=MAX_SECONDS)  # 这组用时：计时了才有
    done: bool = False
    at: datetime | None = None  # 完成的时间
    edited: datetime | None = None  # 最后改动的时间：手机和网页都改过时按它合（§517）
    kind: SetKind = ""  # 热身、递减、力竭，空的是正式（§519）
    look: str = Field(default="", max_length=80)  # 摄像头看完这组的总结（§558）
    id: str = Field(default="", max_length=16)  # 这一组的编号：前面插了热身，两边合的时候还对得上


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
    pair: str = Field(default="", max_length=8)  # 超级组：和挨着的那个动作写同一个编号（§519）
    tiers: list[float] = Field(default_factory=list, max_length=60)  # 家里有的哑铃、壶铃档位（§521）：加减一档按它；空的不限
    cut: bool = False  # 做了几组换成别的动作了（§536），这里只剩做完的组
    goal_s: int | None = Field(default=None, ge=1, le=3600)  # 按秒做的：每组目标几秒，计时到点会响（§343 需求 2）


class Live(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    started: datetime
    updated: datetime
    session: str = Field(default="", max_length=16)  # 按计划的哪一次（从首页开始时）
    items: list[LiveItem] = Field(default_factory=list, max_length=15)
    no_heavier: bool = False  # 不能比计划重：特殊人群（§95）或这次训练说过疼（§104）
    by: str = Field(default="", max_length=32)  # 最后是哪个页面存的：同一个页面接着存不用合（§517）

    @model_validator(mode="after")
    def _tidy(self) -> Live:
        self.items = tidy_pairs(self.items)
        return self


def tidy(items: list[LiveItem]) -> list[LiveItem]:
    """存之前：落单的超级组拆开；没编号、编号重了的组（照上一组复制出来的）补一个（§519）。
    只在存的时候补：读的时候补，每次读出来都不一样，两边就对不上了。"""
    out = tidy_pairs(items)
    for it in out:
        seen: set[str] = set()
        for x in it.sets:
            if not x.id or x.id in seen:
                x.id = uuid.uuid4().hex[:8]
            seen.add(x.id)
    return out


class LiveError(ValueError):
    """用户可以看懂的错误（接口返回 422）。"""


class LiveStore(Protocol):
    async def get(self, user_id: str) -> Live | None: ...
    async def save(self, user_id: str, live: Live) -> None: ...
    async def clear(self, user_id: str) -> None: ...
    async def mark_ended(self, user_id: str, id: str) -> None: ...
    async def ended(self, user_id: str) -> list[str]: ...
    async def rests(self, user_id: str) -> dict[str, int]: ...
    async def set_rest(self, user_id: str, exercise: str, seconds: int) -> None: ...


class LiveBook:
    """内存版（测试用）。"""

    def __init__(self) -> None:
        self.live: dict[str, Live] = {}
        self.rest: dict[str, dict[str, int]] = {}
        self.over: dict[str, list[str]] = {}

    async def get(self, user_id: str) -> Live | None:
        return self.live.get(user_id)

    async def save(self, user_id: str, live: Live) -> None:
        self.live[user_id] = live

    async def clear(self, user_id: str) -> None:
        self.live.pop(user_id, None)

    async def mark_ended(self, user_id: str, id: str) -> None:
        self.over.setdefault(user_id, []).append(id)

    async def ended(self, user_id: str) -> list[str]:
        return list(self.over.get(user_id, []))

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
# 结束过、放弃过的训练编号（§517）：手机晚到的那份凭它认出"记录已经被删了"，不再存回来
DDL_ENDED = "ALTER TABLE ironm_live ADD COLUMN IF NOT EXISTS ended text[] NOT NULL DEFAULT '{}'"
KEEP_ENDED = 50


class PgLive:
    """数据库版：每人一行；进行中的训练和改过的休息秒数都加密后存。"""

    def __init__(self) -> None:
        self._ready = False

    async def _q(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        from mirobody.utils.db import execute_query

        if not self._ready:
            await run_ddl(DDL, DDL_ENDED)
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

    async def mark_ended(self, user_id: str, id: str) -> None:
        await self._q(
            "INSERT INTO ironm_live (user_id, ended) VALUES (:uid, ARRAY[CAST(:e AS text)])"
            " ON CONFLICT (user_id) DO UPDATE SET ended = (ironm_live.ended || EXCLUDED.ended)"
            f"[greatest(1, cardinality(ironm_live.ended) + 2 - {KEEP_ENDED}):]",
            {"uid": user_id, "e": id},
        )

    async def ended(self, user_id: str) -> list[str]:
        rows = await self._q("SELECT ended FROM ironm_live WHERE user_id = :uid", {"uid": user_id})
        return [str(x) for x in rows[0]["ended"] or []] if rows else []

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


def _secs(x: SetDone) -> int | None:
    """上次这组多少秒，拿来预填；导入的旧记录可能超出训练中能记的，封顶（§518）。"""
    return min(x.seconds, MAX_SECONDS) if x.seconds else None


def new_item(
    name: str,
    plan: Plan | None,
    logs: Sequence[WorkoutLog],
    rests: dict[str, int],
    decided: Mapping[str, Decided] | None = None,
    mode: str | None = None,
    basis: Any = None,
    back: Any = None,
) -> LiveItem:
    """一个动作：重量和次数按管家定的下次目标预先填好；管家没定（或已经不适用）的逐组照上次，
    没做过的按计划写组数；都没有时空着（§163 需求 6：不按规则算进阶）。
    mode：我的动作（§198）自己选的记法（strength / timed / cardio），有就按它。
    back（comeback.back_of）：停练回来的先打折（§525）；有氧照计划的分钟，不打折。"""
    move = _found(name) or _said(name)
    cardio = mode == "cardio" if mode else bool(move is not None and move.part == "有氧")
    timed = (mode == "timed" if mode else bool(move is not None and move.timed)) or cardio
    planned = (
        next((x for s in sorted(plan.sessions, key=lambda s: s.day != date.today().isoweekday())
              for x in s.items if same(x.exercise, name)), None)  # 今天那一次排前面（复核 11-05）
        if plan
        else None
    )
    off = back.off(name) if back is not None and not cardio else None
    if off is not None:  # 停了很久的：上次在很久以前
        logs = back.trained
    if back is not None:  # 临时减重量那几天练的不当成上次（§547）
        logs = back.steady(name, logs)
    eased = back.eased(name) if back is not None and off is None and not timed else None
    last = history(name, logs)
    n = planned.sets if planned else len(last[0][1]) if last else DEFAULT_SETS
    weight: float | None = None
    reps: int | None = None
    seconds: int | None = None
    target = ""
    cut = back.cut(name, max((x.weight_kg or 0 for x in last[0][1]), default=0)) if off is not None and last else None
    # 临时调整改了组数，管家定的按原计划那一项认，才和首页、对话是同一个重量（§547）
    mine = coach_target(eased[1] if eased else planned, logs, decided, off) if planned is not None and cut is None else None
    if mine is not None and eased and mine.weight_kg:
        mine = eased_target(mine, eased, basis.tiers.of(name) if basis is not None and basis.tiers else ())
    if mine is not None:
        weight, target, n = mine.weight_kg, f"目标 {mine.text()}", mine.sets
        nums = [int(x) for x in mine.reps.replace("–", "-").split("-") if x.strip().isdigit()]
        reps = nums[0] if nums else None
    elif last:
        prev = last[0][1][-1]
        weight, reps, seconds = prev.weight_kg, prev.reps or None, _secs(prev)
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
        secs = int(mins.group(1)) * 60 if mins else (_secs(last[0][1][-1]) if last else None)
        target = (
            f"计划 {planned.reps}"
            if planned is not None
            else (f"上次 {round(secs / 60)} 分钟" if secs else "")
        )
        return LiveItem(exercise=name, timed=True, cardio=True, rest=rest_of(name, rests), target=target[:40],
                        best=None, plan_kg=None, sets=[LiveSet(seconds=min(secs, MAX_SECONDS) if secs else None)])  # fmt: skip
    one = LiveSet(
        weight_kg=weight, reps=None if timed else reps, seconds=seconds if timed else None
    )
    sets = [one.model_copy() for _ in range(max(1, min(n, 20)))]
    if mine is None and last:  # 管家没定：逐组照上次填，组数照计划（多出的组照上次最后一组）
        was = [LiveSet(weight_kg=x.weight_kg, reps=None if timed else (x.reps or None),
                       seconds=_secs(x) if timed else None) for x in last[0][1][:20]]  # fmt: skip
        k = max(1, min(n, 20)) if planned is not None else len(was)
        sets = [(was[i] if i < len(was) else was[-1]).model_copy() for i in range(k)]
    tip = ""
    if not timed and sets[0].weight_kg is None and needs_weight(name, planned.reps if planned else None):
        start = start_of(name, logs, date.today(), basis=basis)  # 没记过重量：按基本信息的建议重量先填好（§249）
        tip = start.hint
        if start.kind == "suggest" and not last:
            sets = [x.model_copy(update={"weight_kg": start.weight_kg}) for x in sets]
    if last and not cardio:  # 上次的热身、递减也照样摆上：计划的组数只指正式组（§519）
        sets = _with_kinds(sets, history(name, logs, every=True)[0][1], timed)
    steps = basis.tiers.of(name) if basis is not None and basis.tiers and not timed else ()
    if off is not None and last:
        ratio = cut or off.ratio
        sets, light = _eased(sets, ratio, steps, only_kinds=mine is not None)
        tip = off.head() + "，先从轻的开始" + off.tail() if mine is not None else off.say(cut)
        if not light:
            tip = too_heavy(steps, "打完折")
    elif eased and last and any(x.weight_kg for x in sets):
        usual = max(x.weight_kg or 0 for x in last[0][1])
        sets, light = _eased(sets, eased[0], steps, only_kinds=mine is not None)
        tip = mine.why if mine is not None else eased_why(eased[0], usual) if light else too_heavy(steps, "减完")
    elif back is not None and not cardio and not tip:
        tip = idle(name, back.trained, back.today)
    if steps:  # 预填的都落在他有的档位上（§521）
        heavy = next((x.weight_kg for x in sets if not x.kind and x.weight_kg), None)
        sets = [x.model_copy(update={"weight_kg": step_down(steps, x.weight_kg)}) if x.weight_kg else x for x in sets]
        if heavy and step_down(steps, heavy) is None:
            tip = too_heavy(steps, "目标" if mine is not None else "上次")
    top = best_set(name, logs)
    goal = None
    if timed:  # 教练定的、计划写的（"30–45 秒"取前一个数），都没有用上次做的（§343 需求 2）
        goal = (goal_seconds(mine.reps) if mine is not None else None) or (
            goal_seconds(planned.reps) if planned is not None else None) or (last[0][1][-1].seconds if last else None)
        if off is not None and mine is None and (eased := next((x.seconds for x in sets if x.seconds), None)):
            goal = min(goal or eased, eased)  # 打完折的秒数：计时响的那下也跟着提前
    return LiveItem(exercise=name, timed=timed, rest=rest_of(name, rests), target=target[:40],
                    pair=planned.pair if planned is not None else "",
                    best=best_e1rm(name, logs), best_kg=top[0] if top else None, best_reps=top[1] if top else None,
                    plan_kg=next(x.weight_kg for x in sets if not x.kind), sets=sets, tip=tip, tiers=list(steps),
                    goal_s=goal if goal and 1 <= goal <= 3600 else None)  # fmt: skip


def _eased(sets: list[LiveSet], ratio: float, steps: Sequence[float], *, only_kinds: bool) -> tuple[list[LiveSet], bool]:
    """停练回来（§525）：重量打折，没重量的减次数，按秒的减秒数。only_kinds：正式组是管家定的，只减照上次摆上的热身、递减。
    第二项为 False：最轻那档也比打完折的重，重量空着。"""
    out, ok = [], True
    for x in sets:
        if only_kinds and not x.kind:
            out.append(x)
        elif x.weight_kg:
            kg = lighter(x.weight_kg, ratio, steps)
            ok = ok and (kg is not None or bool(x.kind))
            out.append(x.model_copy(update={"weight_kg": kg}))
        elif x.seconds:
            out.append(x.model_copy(update={"seconds": shorter(x.seconds, ratio)}))
        else:
            out.append(x.model_copy(update={"reps": fewer(x.reps, ratio)}) if x.reps else x)
    return out, ok


def swapped(items: list[LiveItem], i: int, new: LiveItem, now: datetime) -> list[LiveItem]:
    """把第 i 个动作换成 new（§536）：做完的组留在原动作里，新动作接在原来的位置，做剩下的正式组数。"""
    old = items[i]
    done = [x for x in old.sets if x.done]
    left = [x for x in old.sets if not x.done and x.kind not in ("warmup", "drop")]
    if not left:
        raise LiveError("这个动作已经做完了，不用换")
    if done and len(items) >= 15:
        raise LiveError("一次最多 15 个动作，换不了；先去掉一个还没做的")
    main = [x for x in new.sets if x.kind not in ("warmup", "drop")]
    sets = main if new.cardio else [main[min(k, len(main) - 1)].model_copy() for k in range(len(left))]
    if not (new.timed or old.timed) and sets[0].reps is None:  # 没练过的：次数照原来要做的，重量不照搬
        sets = [x.model_copy(update={"reps": y.reps}) for x, y in zip(sets, left, strict=True)]
    # edited：别的页面还没看到它们，合的时候当新加的（§517）
    new = new.model_copy(update={"pair": old.pair, "sets": [x.model_copy(update={"edited": now, "id": ""}) for x in sets]})
    out = [*items[:i], new, *items[i + 1 :]]
    if done:  # 做过的那份放在超级组前面，新动作和另一个还挨着
        first = i - 1 if old.pair and i and items[i - 1].pair == old.pair else i
        out.insert(first, old.model_copy(update={"pair": "", "sets": done, "cut": True}))
    return out


def _with_kinds(main: list[LiveSet], was: Sequence[SetDone], timed: bool) -> list[LiveSet]:
    """把上次的热身、递减插回正式组中间原来的位置；力竭是做出来的结果，不预先标。"""
    out, k = list(main), 0  # k：已经过了几个正式组
    at: list[tuple[int, LiveSet]] = []
    for x in was:
        if x.kind in ("warmup", "drop"):
            at.append((min(k, len(main)), LiveSet(weight_kg=x.weight_kg, reps=None if timed else (x.reps or None),
                                                  seconds=_secs(x) if timed else None, kind=x.kind)))  # fmt: skip
        else:
            k += 1
    for n, (i, one) in enumerate(at):
        out.insert(i + n, one)
    return out[:20]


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
    got = [e for _, sets in history(name, logs, cut=True) for s in sets if (e := _e1rm(s.weight_kg, s.reps))]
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


# ---- 手机和网页都改过：合成一份（§517）-----------------------------------------------------------


def _ts(t: datetime | None) -> float:
    """带时区的和不带的（服务器本地时间）都能比；没有当作最早。"""
    return t.timestamp() if t else 0.0


def _keyed[T: (LiveItem, LogItem)](items: list[T]) -> dict[tuple[str, int], T]:
    """按动作名认同一个动作；同名的按第几个分开。"""
    out: dict[tuple[str, int], T] = {}
    for x in items:
        out[(x.exercise, sum(k[0] == x.exercise for k in out))] = x
    return out


def _one(mine: LiveSet, theirs: LiveSet, seen: float) -> LiveSet:
    """同一组：只有一边改过就用那边；都改过的，做完的不丢，再看谁后改。"""
    a, b = _ts(mine.edited), _ts(theirs.edited)
    if a <= seen or b <= seen:
        return theirs if b > seen else mine
    if mine.done != theirs.done:
        return mine if mine.done else theirs
    return mine if a >= b else theirs


def merge(mine: list[LiveItem], theirs: list[LiveItem], seen: datetime | None) -> list[LiveItem]:
    """mine 是交上来的，theirs 是服务器上的，seen 是交的那边上次看到服务器的时间。
    只在一边有的动作、组：看过以后又改过的是新加的，留；没改过的是另一边删了的，不留。
    组按编号对；老 App 存的没有编号，按第几个对。"""
    since = _ts(seen)

    def newer(sets: list[LiveSet]) -> list[LiveSet]:
        return [x for x in sets if _ts(x.edited) > since]

    ours, other = _keyed(mine), _keyed(theirs)
    got: list[LiveItem] = []
    for k, it in ours.items():
        if (twin := other.get(k)) is None:
            if newer(it.sets):
                got.append(it)
            continue
        if all(x.id for x in [*it.sets, *twin.sets]):  # 按编号对：前面插了、删了也不会错位（§519）
            by = {y.id: y for y in twin.sets}
            here = {x.id for x in it.sets}
            sets = [_one(x, by[x.id], since) if x.id in by else x for x in it.sets
                    if x.id in by or newer([x])]  # fmt: skip
            sets += [y for y in twin.sets if y.id not in here and newer([y])]
        else:
            n = min(len(it.sets), len(twin.sets))
            sets = [_one(x, y, since) for x, y in zip(it.sets, twin.sets, strict=False)]
            sets += [*newer(it.sets[n:]), *newer(twin.sets[n:])]
        got.append(it.model_copy(update={"sets": sets[:20]}))
    got += [x for k, x in other.items() if k not in ours and newer(x.sets)]
    return got[:15]


def _unseen(old: WorkoutLog, new: WorkoutLog) -> list[LogItem]:
    """晚到的那份里，他改记录时还没见过的组：已经有的、他删掉的、没写时间的都不算。"""
    known = {_ts(x.at) for it in old.items for x in it.done_sets} | {_ts(x) for x in old.gone}
    items = [it.model_copy(update={"done_sets": [x for x in it.done_sets if x.at and _ts(x.at) not in known]})
             for it in new.items]  # fmt: skip
    return [it.model_copy(update={"sets": len(it.done_sets)}) for it in items if it.done_sets]


def fill(old: WorkoutLog, new: WorkoutLog, minutes: int | None = None) -> WorkoutLog:
    """已经存好的记录用晚到的那份补全：同一时刻做完的是同一组，用晚到的；两边各有的都留。
    他手动改过的（§535）以他改的为准，只补他没见过的组。minutes：结束页上写的时长（§538），有就用它。"""
    if old.edited is not None:
        items = _unseen(old, new)
        if not items:
            return old
        new = WorkoutLog(day=old.day, items=items)
    late = _keyed(new.items)
    out: list[LogItem] = []
    for k, it in _keyed(old.items).items():
        more = late.pop(k, None)
        if more is None:
            out.append(it)
            continue
        sets = {_ts(x.at) or -i - 1: x for i, x in enumerate(it.done_sets)}
        sets |= {_ts(x.at) or -i - 1: x for i, x in enumerate(more.done_sets)}
        done = [sets[t] for t in sorted(sets, key=lambda t: (t < 0, abs(t)))][:20]
        out.append(it.model_copy(update={"done_sets": done, "sets": len(done)}))
    said = {k: v for k in ("rpe", "energy", "slept", "sore", "note") if (v := getattr(new, k))}
    return old.model_copy(update={**said, "items": [*out, *late.values()][:15],
                                  "minutes": minutes or max(old.minutes or 0, new.minutes or 0) or None})  # fmt: skip


# ---- 结束：存成训练记录 -------------------------------------------------------------------------


def summary(live: Live, now: datetime, minutes: int | None = None) -> dict[str, Any]:
    done = [(it, s) for it in live.items for s in it.sets if s.done and s.kind != "warmup"]
    return {
        "minutes": minutes or minutes_of(live, now),
        "exercises": len({it.exercise for it, _ in done}),
        "sets": len(done),
        "volume": round(
            sum((s.weight_kg or 0) * (s.reps or 0) for it, s in done if not it.timed), 1
        ),
    }


def minutes_of(live: Live, now: datetime) -> int:
    """从开始算到最后做完的那一组，不管什么时候点的结束（§538）。
    有做完的组没写时间（旧版 App）、或时间比开始还早（手机的钟不准）：看不出最后一组，算到 now。"""
    start, end = _ts(live.started), _ts(now)
    ats = [_ts(s.at) for it in live.items for s in it.sets if s.done]
    if ats and min(ats) >= start:
        end = min(end, max(ats))
    return max(1, min(MAX_MINUTES, round((end - start) / 60)))


def to_log(
    live: Live, day: date, now: datetime, rpe: int | None = None, note: str = "", minutes: int | None = None
) -> WorkoutLog | None:
    """只含完成的组；一组都没完成时为 None。"""
    items = [
        LogItem(
            exercise=it.exercise,
            done_sets=[
                SetDone(reps=s.reps or 0, weight_kg=s.weight_kg, seconds=s.seconds, at=s.at, kind=s.kind, look=s.look)
                for s in it.sets
                if s.done
            ],
            cut=it.cut,
        )
        for it in live.items
        if any(s.done for s in it.sets)
    ]
    if not items:
        return None
    return WorkoutLog(day=day, session=live.session, items=items[:15], rpe=rpe,
                      minutes=minutes or minutes_of(live, now), note=note)  # fmt: skip


def fresh(session: str, items: list[LiveItem], now: datetime) -> Live:
    return Live(id=uuid.uuid4().hex[:16], started=now, updated=now, session=session, items=tidy(items))
