"""训练计划与训练记录（spec [2026-10-23] §9）：写入前先给预览，用户确认才写入，写入后能撤销。

- 计划：每人一份当前的每周计划；改计划时新版本成为当前计划，旧版本留着（撤销时恢复）；
- 记录：每次训练一条（日期、按计划的哪一次、动作组次重量、感受 1–10、备注）；
- 预览（草稿）：Agent 生成或修改计划、整理训练记录时先存成草稿，24 小时内确认有效，确认一次只写入一次；
- 内容加密存储（与 mirobody 对话内容同一种加密），日志里不写内容；
- 测试和考题用内存版（TrainingBook），线上用数据库版（PgTraining），两者接口一样。
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections import Counter, defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, Protocol, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

from ironm_agent.ddl import run_ddl
from ironm_agent.memory_extract import digits
from ironm_agent.numbers import written_numbers

_log = logging.getLogger("ironm_agent.training")

DRAFT_HOURS = 24
MERGE_MINUTES = 30  # 这么久之内没确认的计划预览，再改一下时在它上面接着改（§45）
WEEKDAYS = "一二三四五六日"
type Kind = Literal[
    "plan", "log", "goal", "temp", "diet", "kcal", "gear"
]  # goal：改目标的预览（§151），确认后由网页那层写档案和目标表；temp：临时调整（§163），确认了才算数；
# diet：换饮食方案（§190），确认后由网页那层换饮食计划；kcal：调每日热量目标（§333 需求 7），确认后由网页那层写饮食调整；
# gear：对话里说到的器材加减（§344），确认后由网页那层写器材记忆
type DraftState = Literal["pending", "confirmed", "cancelled", "undone"]
# 卡片从哪来、怎么结束的（§333 需求 1）：算确认率、撤销率要分清。过期不是状态，按创建时间算（Draft.expired）
type DraftSource = Literal["chat", "checkup", "page", "video"]
type EndReason = Literal["confirmed", "user", "replaced", "unsent", "failed", "undone"]


class StaleDraft(Exception):
    """确认一张计划预览时，计划在出卡之后又被改过（§333 需求 3）：不悄悄整份覆盖，交给页面问他。"""

    def __init__(self, changed: datetime) -> None:
        super().__init__("plan changed after the preview")
        self.changed = changed


def now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def weekday_name(day: int) -> str:
    return f"周{WEEKDAYS[day - 1]}"


# ---- 计划与记录的内容 ------------------------------------------------------------------------


# 出处标记（〔K03〕〔C2〕〔经验〕这类）只用于内部核对，计划和记录里不留，用户看不到
REF_MARK = re.compile(r"〔[^〔〕\n]{1,12}〕")


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def _no_refs(cls, v: Any) -> Any:
        return REF_MARK.sub("", v) if isinstance(v, str) else v


def tidy_pairs[T: Any](items: list[T]) -> list[T]:
    """超级组（§519）：两个挨着的动作写同一个编号才算连着；落了单、被隔开、多出来的第三个，都变回普通动作。"""
    out, i = list(items), 0
    while i < len(out):
        mate = i + 1 < len(out) and out[i].pair and out[i + 1].pair == out[i].pair
        if not mate and out[i].pair:
            out[i] = out[i].model_copy(update={"pair": ""})
        i += 2 if mate else 1
    seen: set[str] = set()  # 前后两对写了同一个编号：后一对换一个，免得挪动以后连错
    for i in range(len(out) - 1):
        if out[i].pair and out[i].pair == out[i + 1].pair:
            if out[i].pair in seen:
                new = uuid.uuid4().hex[:6]
                out[i], out[i + 1] = (x.model_copy(update={"pair": new}) for x in out[i : i + 2])
            seen.add(out[i].pair)
    return out


class PlanItem(_Model):
    exercise: str = Field(min_length=1, max_length=30)
    sets: int = Field(ge=1, le=10)
    reps: str = Field(min_length=1, max_length=20)  # "8–12"、"每侧 8 次"、"30–45 秒"
    load: str = Field(default="", max_length=40)  # 重量或强度说明
    note: str = Field(default="", max_length=80)
    pair: str = Field(default="", max_length=8)  # 超级组：和挨着的那个动作写同一个编号（§519）

    @field_validator("reps", mode="before")
    @classmethod
    def _reps(cls, v: Any) -> Any:
        return str(v) if isinstance(v, int | float) else v

    def line(self) -> str:
        extra = "，".join(x for x in (self.load, self.note) if x)
        return f"{self.exercise} {self.sets}×{self.reps}" + (f"（{extra}）" if extra else "")


type EditKind = Literal["swap", "edit", "remove", "order", "pair"]  # pair：exercise 和 to 连成超级组，to 空着是拆开（§519）


class PlanEdit(_Model):
    """计划页上的一处改动（spec [2026-10-23] §106）：只改今天时存在今天的状态里，按先后套到今天那一次上。"""

    kind: EditKind
    exercise: str = Field(default="", max_length=30)  # 换、改、去掉的是哪个动作
    to: str = Field(default="", max_length=30)  # 换成什么
    sets: int | None = Field(default=None, ge=1, le=10)
    reps: str | None = Field(default=None, max_length=20)
    names: list[str] = Field(default_factory=list, max_length=10)  # 排顺序：排好后的动作名
    line: str = Field(
        default="", max_length=120
    )  # 改了什么（存的时候写上，给管家看的"今天"一段用）

    @field_validator("reps", mode="before")
    @classmethod
    def _reps(cls, v: Any) -> Any:
        return str(v) if isinstance(v, int | float) and not isinstance(v, bool) else v


class Session(_Model):
    day: int = Field(ge=1, le=7)  # 1 = 周一 … 7 = 周日
    name: str = Field(min_length=1, max_length=16)
    minutes: int = Field(default=45, ge=10, le=180)
    items: list[PlanItem] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def _pairs(self) -> Session:
        self.items = tidy_pairs(self.items)
        return self

    def pairs(self) -> list[tuple[str, str]]:
        """连成超级组的每一对动作名（§519）。"""
        return [(a.exercise, b.exercise) for a, b in zip(self.items, self.items[1:], strict=False)
                if a.pair and a.pair == b.pair]  # fmt: skip

    def line(self) -> str:
        both = [f"{a}和{b}" for a, b in self.pairs()]
        return (f"{weekday_name(self.day)} {self.name}（约 {self.minutes} 分钟）：" + "、".join(x.line() for x in self.items)
                + (f"（超级组，交替做：{'；'.join(both)}）" if both else ""))  # fmt: skip


class Plan(_Model):
    title: str = Field(min_length=1, max_length=24)
    goal: str = Field(default="", max_length=16)
    days_per_week: int = Field(ge=1, le=7)
    sessions: list[Session] = Field(min_length=1, max_length=7)
    # 这周早些天用过的计划（启用日期, 计划），由存储读当前计划时带上，不存进数据（§93）：
    # 本周进度按每天当时用的那一版算应练，这周中间换了计划，前几天不会只剩新计划的一两次
    _earlier: tuple[tuple[date, Plan], ...] = PrivateAttr(default=())

    @model_validator(mode="after")
    def _days(self) -> Plan:
        days = [s.day for s in self.sessions]
        if len(days) != len(set(days)):
            raise ValueError("同一天排了两次训练")
        self.sessions.sort(key=lambda s: s.day)
        self.days_per_week = len(self.sessions)
        return self

    def session_on(self, day: date) -> Session | None:
        return next((s for s in self.sessions if s.day == day.isoweekday()), None)

    def lines(self) -> list[str]:
        head = f"《{self.title}》每周 {self.days_per_week} 练" + (
            f"，目标{self.goal}" if self.goal else ""
        )
        return [head, *(s.line() for s in self.sessions)]


def schedule_line(plan: Plan) -> str:
    """现在的计划练哪几天、每次多久（排新计划前确认时间用，spec [2026-10-23] §55）。"""
    days = "、".join(weekday_name(s.day) for s in sorted(plan.sessions, key=lambda s: s.day))
    lo, hi = min(s.minutes for s in plan.sessions), max(s.minutes for s in plan.sessions)
    minutes = f"{lo} 分钟" if lo == hi else f"{lo}–{hi} 分钟"
    return f"现在的计划每周 {plan.days_per_week} 练：{days}，每次约 {minutes}"


type SetKind = Literal["", "warmup", "drop", "failure"]  # 空的是正式组（§519）
KIND_WORDS: dict[str, str] = {"warmup": "热身", "drop": "递减", "failure": "力竭"}


class SetDone(_Model):
    """一组实际做了多少（spec [2026-10-23] §18 需求 4）。"""

    # 上限放得比平时记的宽：导入的旧记录一组都不能丢（§518）；训练中和打卡另有自己的上限
    reps: int = Field(ge=0, le=1000)
    weight_kg: float | None = Field(default=None, ge=0, le=1000)
    seconds: int | None = Field(default=None, ge=1, le=86400)  # 这组用时（计时了才有，§71）
    at: datetime | None = None  # 这组完成的时间（训练记录器记的，§71）
    kind: SetKind = ""
    look: str = Field(default="", max_length=80)  # 摄像头看完这组的总结（§558）。只给他自己看，不写进给教练的那行：误报还没压下来


_EACH = re.compile(r"\d+")


class LogItem(_Model):
    exercise: str = Field(min_length=1, max_length=80)
    sets: int | None = Field(default=None, ge=1, le=200)
    reps: str = Field(default="", max_length=20)
    weight_kg: float | None = Field(default=None, ge=0, le=500)
    done_sets: list[SetDone] = Field(
        default_factory=list, max_length=200
    )  # 每组的重量和次数（可不填）
    # 有氧（§290）：跑步、骑车、游泳、走路这类记距离和时长，跑量才算得出来；他没说就不填
    distance_km: float | None = Field(default=None, gt=0, le=1000)
    minutes: int | None = Field(default=None, ge=1, le=1440)
    cut: bool = False  # 做了几组就换成别的动作了（§536）：组数照算，但不拿来定下次重量

    @field_validator("reps", mode="before")
    @classmethod
    def _reps(cls, v: Any) -> Any:
        return str(v) if isinstance(v, int | float) else (v or "")

    @model_validator(mode="after")
    def _count(self) -> LogItem:
        if self.done_sets and self.sets is None:  # 只填了每组的：组数按填了几组算
            self.sets = len(self.done_sets)
        return self

    def counted(self) -> int:
        """算进组数的有几组：热身不算，递减算（§519）；没逐组记的按填的组数。"""
        return sum(x.kind != "warmup" for x in self.done_sets) if self.done_sets else self.sets or 0

    def performed(self) -> list[SetDone]:
        """每个正式组（含力竭）做了多少，判断进步、做没做满、定下次重量用：热身、递减不在里面（§519）。
        填了每组的用每组的；否则按"3 组 × 8 次"或"3 组，8、8、7 次"展开；看不出来时为空。"""
        if self.done_sets:
            return [x for x in self.done_sets if x.kind not in ("warmup", "drop")]
        if not self.sets or not self.reps or re.search(r"秒|分钟|米|公里|[-–~～到至]", self.reps):
            return []
        each = [int(x) for x in _EACH.findall(self.reps)]
        if len(each) == 1:
            each = each * self.sets
        if len(each) != self.sets:
            return []
        return [SetDone(reps=r, weight_kg=self.weight_kg) for r in each]

    def line(self) -> str:
        if self.done_sets:
            def one(x: SetDone) -> str:
                did = (f"{x.seconds} 秒" if not x.reps and x.seconds else
                       f"{x.weight_kg:g}×{x.reps}" if x.weight_kg is not None else f"{x.reps} 次")  # fmt: skip
                word = KIND_WORDS.get(x.kind, "")
                return f"{did}（力竭）" if x.kind == "failure" else f"{word} {did}" if word else did

            sets = "、".join(one(x) for x in self.done_sets)
            return f"{self.exercise} {sets}"
        parts = [self.exercise]
        if self.sets:
            parts.append(f"{self.sets} 组" + (f" × {self.reps} 次" if self.reps else ""))
        elif self.reps:
            parts.append(f"{self.reps} 次")
        if self.weight_kg is not None:
            parts.append(f"{self.weight_kg:g} 公斤")
        if self.distance_km is not None:
            parts.append(f"{self.distance_km:g} 公里")
        if self.minutes is not None:
            parts.append(f"{self.minutes} 分钟")
        if self.distance_km and self.minutes:  # 配速：每公里几分几秒
            pace = self.minutes * 60 / self.distance_km
            parts.append(f"配速 {int(pace // 60)}:{round(pace % 60):02d}/公里")
        return " ".join(parts)


def distance_km(logs: Sequence[WorkoutLog], start: date, end: date) -> float:
    """这段时间（含两头）记下的有氧距离一共多少公里（§290）：跑量、骑行量按这个算。"""
    return round(sum(x.distance_km or 0 for log in logs if start <= log.day <= end for x in log.items), 1)


def rpe_word(rpe: int) -> str:
    """感受分数的意思（1 很轻松 … 10 到极限）：档案里只写"感受 10 分"，实测模型会说成"很轻松"（spec [2026-10-23] §52）。"""
    word = "很轻松" if rpe <= 3 else "中等" if rpe <= 6 else "吃力" if rpe <= 8 else "到极限"
    return f"（{word}）"


type Feeling = Literal["good", "ok", "poor"]
type RestWhy = Literal["rest", "sick", "travel", "busy"]
FEELING_WORDS: dict[str, str] = {"good": "好", "ok": "一般", "poor": "差"}
SOURCE_WORDS: dict[str, str] = {"hevy": "Hevy", "strong": "Strong"}
REST_WORDS: dict[str, str] = {"rest": "休息", "sick": "生病", "travel": "出差", "busy": "太忙"}
SORE_PARTS: tuple[str, ...] = ("胸", "背", "肩", "手臂", "大腿前", "大腿后", "臀", "小腿", "核心")


class WorkoutLog(_Model):
    day: date
    session: str = Field(default="", max_length=40)  # 按计划的哪一次（如"下肢"），没有计划时为空
    items: list[LogItem] = Field(default_factory=list, max_length=200)
    done: bool = True
    rpe: int | None = Field(default=None, ge=1, le=10)  # 感受（1 很轻松 … 10 到极限）
    minutes: int | None = Field(default=None, ge=1, le=1440)
    note: str = Field(default="", max_length=1000)
    source: Literal["", "hevy", "strong"] = ""  # 从哪家导入的（§518），自己记的为空
    at: str = Field(default="", pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")  # 几点打的卡（§247），以前的没有
    # 打卡多记的（§105，都可以不填）：精力、昨晚睡得、哪里酸；没练的那天记原因（不算练了，done 为 False）
    energy: Feeling | None = None
    slept: Feeling | None = None
    sore: list[str] = Field(default_factory=list, max_length=len(SORE_PARTS))
    rest: RestWhy | None = None
    # 手动改过记录（§535）：什么时候改的、删掉的组是几点做完的。晚到的补传不盖掉他改的，也不把删的加回来
    edited: datetime | None = None
    gone: list[datetime] = Field(default_factory=list, max_length=400)

    @model_validator(mode="after")
    def _rest_is_not_a_workout(self) -> WorkoutLog:
        if self.rest is not None and (self.done or self.items):
            raise ValueError("记没练的那条不能同时写练了什么")
        if any(x not in SORE_PARTS for x in self.sore):
            raise ValueError("酸的部位不认识")
        return self

    def state(self) -> str:
        """这次打卡记的状态（§105）：精力、睡眠、哪里酸。"""
        bits = [
            f"精力{FEELING_WORDS[self.energy]}" if self.energy else "",
            f"前一晚睡得{FEELING_WORDS[self.slept]}" if self.slept else "",  # 列在最近记录里，"昨晚"会被当成今天的昨晚（§409）
            f"{'、'.join(self.sore)}酸" if self.sore else "",
        ]
        return "，".join(b for b in bits if b)

    def title(self) -> str:
        """这次练的叫什么，给模型看的那些行用。导入的标题是别家文件里的字，不拿去（§518）；记录页照样显示。"""
        return f"训练（从 {SOURCE_WORDS[self.source]} 导入）" if self.source else self.session or "训练"

    def line(self) -> str:
        head = f"{self.day.month}月{self.day.day}日（{weekday_name(self.day.isoweekday())}）"
        if self.rest is not None:  # 没练的那天（§105）
            return f"{head} 没练（{REST_WORDS[self.rest]}）" + "".join(
                f"，{x}" for x in (self.state(), self.note) if x
            )
        what = self.title()
        parts = [f"{head} {what}{'' if self.done else '（没练完）'}"]
        if self.items:
            parts.append("、".join(x.line() for x in self.items))
        if self.minutes:
            parts.append(f"{self.minutes} 分钟")
        if self.rpe:
            parts.append(f"感受 {self.rpe} 分{rpe_word(self.rpe)}")
        if self.state():
            parts.append(self.state())
        if self.note and not self.source:  # 导入的备注同标题，不给模型看
            parts.append(self.note)
        return "：".join(parts[:2]) + ("，" + "，".join(parts[2:]) if len(parts) > 2 else "")


_LIMITS = {"title": 24, "goal": 16, "name": 16, "exercise": 30, "reps": 20, "load": 40, "note": 80}


def _clip(raw: Any) -> Any:
    """模型写的计划常常某个字段长一点、动作多一两个：截短，而不是整份作废。"""
    if isinstance(raw, dict):
        out = {}
        for k, v in raw.items():
            if isinstance(v, str) and k in _LIMITS:
                v = v.strip()[: _LIMITS[k]]
            elif k == "items" and isinstance(v, list):
                v = v[:10]
            elif k == "sessions" and isinstance(v, list):
                v = v[:7]
            out[k] = _clip(v)
        return out
    if isinstance(raw, list):
        return [_clip(x) for x in raw]
    return raw


def parse_plan(raw: Any) -> tuple[Plan | None, str]:
    try:
        return Plan.model_validate(_clip(raw)), ""
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(x) for x in first.get("loc", ()))
        return None, f"计划的格式不对（{where}：{first.get('msg', '')}）"


def parse_log(raw: Any, today: date) -> tuple[WorkoutLog | None, str]:
    if isinstance(raw, dict) and not raw.get("day"):
        raw = {**raw, "day": today.isoformat()}
    try:
        log = WorkoutLog.model_validate(_clip(raw))
    except ValidationError as e:
        first = e.errors()[0]
        return None, f"训练记录的格式不对（{'.'.join(str(x) for x in first.get('loc', ()))}）"
    if log.day > today or (today - log.day).days > 14:
        return None, "训练记录的日期只能是今天或最近两周"
    return log, ""


def trusted_log(log: WorkoutLog, said: str, plan: Plan | None) -> WorkoutLog:
    """训练记录里的数字只能来自用户这句话（或当前计划里那一次的安排），对不上的去掉，不编造。"""
    allowed = set(written_numbers(said)) | {
        float(x) for x in digits(said, chinese=True) if x.replace(".", "", 1).isdigit()
    }
    session = next((s for s in plan.sessions if s.name == log.session), None) if plan else None
    planned = set(written_numbers(" ".join(x.line() for x in session.items))) if session else set()

    def ok(v: float | None, pool: set[float]) -> bool:
        return v is None or v in pool

    items = []
    for x in log.items:
        pool = allowed | planned
        reps_ok = all(v in pool for v in written_numbers(x.reps))
        done = [d for d in x.done_sets if d.reps in allowed and ok(d.weight_kg, allowed)]
        items.append(
            x.model_copy(
                update={
                    "sets": x.sets if ok(x.sets, pool) else None,
                    "reps": x.reps if reps_ok else "",
                    "weight_kg": x.weight_kg if ok(x.weight_kg, allowed) else None,
                    "done_sets": done if len(done) == len(x.done_sets) else [],
                }
            )
        )
    return log.model_copy(
        update={
            "items": items,
            "rpe": log.rpe if ok(log.rpe, allowed) else None,
            "minutes": log.minutes if ok(log.minutes, allowed | planned) else None,
        }
    )


# ---- 这一轮要不要写计划或记录（规则）-----------------------------------------------------------

PLAN_TASK = re.compile(
    r"(?:计划|课表).{0,4}(?:改|换|调|减|加|删|重新|更新)"
    r"|(?:排|做|制定|定|设计|生成|给我|来|出|重新|更新|调整|修改|改一?下)[^，。？！?!]{0,14}(?:计划|课表)"
    r"|把?周[一二三四五六日天].{0,8}(?:改|换|调|挪|移|取消|不练|休息|删|去掉)"
    r"|(?:这周|本周|下周).{0,12}(?:出差|练不了|没时间|减成|改成|调整|少练|多练|加一练|只能练|轻一?点|轻很多|减量)"
    r"|(?:计划|每次训练|训练量).{0,6}(?:轻一?点|轻很多|减量|减半)"
)
LOG_TASK = re.compile(
    r"(?:记录|记一下|记下|打卡)[^？?]{0,12}(?:训练|练|跑|运动|组|次)"
    r"|(?:今天|今早|今晚|刚才|刚刚|昨天|昨晚|早上|晚上|上午|下午|中午)[^，。？?！!]{0,12}"
    r"(?:练了|练完|做了|完成了|跑了)[^？?]{0,40}(?:组|次|公斤|千克|kg|分钟|公里|计划|分)"
    r"|(?:感觉|感受|自评)\s*(?:打)?\s*\d+\s*分"
)
# 问句不是在报训练（"今天练完能吃夜宵吗"）；饮食计划不是训练计划
_QUESTION = re.compile(
    r"[？?]\s*$|[吗呢]\s*$|怎么|为什么|是不是|要不要|能不能|该不该|可以吗|行不行|会不会"
)
_DIET = re.compile(r"饮食|食谱|吃|菜单|营养|餐")
_TRAINING_WORD = re.compile(r"训练|练|健身|运动")


def task_of(text: str) -> Kind | None:
    """这句话是要记一次训练（log）、排或改训练计划（plan），还是都不是。"""
    if LOG_TASK.search(text) and not _QUESTION.search(text):
        return "log"
    if PLAN_TASK.search(text) and not (_DIET.search(text) and not _TRAINING_WORD.search(text)):
        from ironm_agent.clarify import _ASK_FOR_ONE, ASK_ABOUT_PLANS

        if ASK_ABOUT_PLANS.search(text) and not _ASK_FOR_ONE.search(text):
            return None  # 问有多少、有哪些计划，不是要写计划（§83）
        return "plan"
    return None


# ---- 存储 -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class StoredPlan:
    id: str
    plan: Plan
    created: datetime
    edit: bool = False  # 在上一版上按操作改出来的（管家复盘、对话里挪一天换动作，§93）
    start: date | None = None  # 这条改动链最早那一版的启用日期
    root: str = ""  # 这条改动链最早那一版（新排的那份）的编号：临时调整只跟着这条链（复核 11-05）

    @property
    def line_id(self) -> str:
        return self.root or self.id

    @property
    def since(self) -> date:
        """这份计划从哪天开始用（本地日期）：在原计划上改的沿用原计划的日期，新排的从那天起算（§93）。"""
        return self.start or self.created.astimezone().date()


def lineage(
    versions: Sequence[StoredPlan], current: StoredPlan, today: date | None = None
) -> StoredPlan:
    """当前这一版带上开始日期：往前找，直到一版不是按操作改出来的（新排的计划）。
    开始日期在这周中间时，再带上这周早些天用过的版本（本周进度按天用当时那一版）。"""
    ordered = sorted(versions, key=lambda p: p.created)
    i = next((k for k, p in enumerate(ordered) if p.id == current.id), None)
    if i is None:
        return current
    while i > 0 and ordered[i].edit:
        i -= 1
    start = ordered[i].created.astimezone().date()
    plan = current.plan.model_copy()
    if start > week_start(today or date.today()):
        plan._earlier = tuple(
            (d, p.plan) for p in ordered[:i] if (d := p.created.astimezone().date()) < start
        )
    return replace(current, plan=plan, start=start, root=ordered[i].id)


def _is_edit(content: dict[str, Any]) -> bool:
    return bool(content.get("ops"))


@dataclass(frozen=True)
class StoredLog:
    id: str
    log: WorkoutLog
    created: datetime


@dataclass(frozen=True)
class ImportBatch:
    id: str  # "hevy-…"、"strong-…"
    created: datetime
    workouts: int
    first: date
    last: date


@dataclass(frozen=True)
class Draft:
    id: str
    kind: Kind
    content: dict[str, Any]  # {"plan": …, "changes": "…"} 或 {"log": …}
    state: DraftState
    created: datetime
    applied: str | None = None  # 确认后写入的计划或记录
    previous: str | None = None  # 确认时被替换的旧计划（撤销时恢复）
    source: str = "chat"  # DraftSource
    ended: str = ""  # EndReason；还没结束的为空
    base: str | None = None  # 出卡时的当前计划（计划预览才有，§333 需求 3）
    decided: datetime | None = None  # 确认或取消的时间
    undone_at: datetime | None = None

    def expired(self, at: datetime | None = None) -> bool:
        if self.kind == "temp":  # 临时调整：过了开始日期还没确认就作废（§163）
            try:
                start = date.fromisoformat(str((self.content.get("temp") or {}).get("start")))
            except ValueError:
                return True
            return (at or now()).astimezone().date() > start
        return (at or now()) - self.created > timedelta(hours=DRAFT_HOURS)

    def _expires(self) -> datetime:
        """什么时候作废：临时调整是开始那天结束时（§163），其余 24 小时。"""
        if self.kind == "temp":
            try:
                start = date.fromisoformat(str((self.content.get("temp") or {}).get("start")))
                return datetime.combine(start + timedelta(days=1), datetime.min.time()).astimezone()
            except ValueError:
                return self.created
        return self.created + timedelta(hours=DRAFT_HOURS)

    def json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "state": self.state,
            "expired": self.state == "pending" and self.expired(),
            "created": self.created.isoformat(),
            "expires": self._expires().isoformat(),
            **self.content,
        }


class TrainingStore(Protocol):
    async def plan(self, user_id: str) -> StoredPlan | None: ...
    async def plans(self, user_id: str) -> list[StoredPlan]: ...
    async def workouts(self, user_id: str, since: date) -> list[StoredLog]: ...
    async def add_draft(
        self, user_id: str, kind: Kind, content: dict[str, Any], *, source: str = "chat"
    ) -> Draft: ...
    async def draft(self, user_id: str, draft_id: str) -> Draft | None: ...
    async def pending_plan(
        self, user_id: str, minutes: int = MERGE_MINUTES, *, skip_source: str = "", kind: Kind = "plan"
    ) -> Draft | None: ...  # 最近一份没处理的预览（默认计划；kind="goal" 取改目标的，§151）
    async def pending(self, user_id: str, kind: Kind) -> list[Draft]: ...  # 同一类还没处理的（§333 需求 5）
    # force：计划在出卡之后改过也照样覆盖（他看过提示后选的，§333 需求 3）；不 force 时改过就抛 StaleDraft
    async def confirm(self, user_id: str, draft_id: str, *, force: bool = False) -> Draft | None: ...
    async def cancel(self, user_id: str, draft_id: str, *, reason: str = "user") -> Draft | None: ...
    async def undo(self, user_id: str, draft_id: str, *, reason: str = "undone") -> Draft | None: ...
    async def amend(self, user_id: str, draft_id: str, content: dict[str, Any]) -> None: ...
    async def temps(self, user_id: str) -> list[Draft]: ...  # 确认过、还没撤销的临时调整（§163）
    async def log(self, user_id: str, log: WorkoutLog) -> StoredLog: ...
    async def log_once(self, user_id: str, id: str, log: WorkoutLog) -> StoredLog | None: ...
    async def replace_log(self, user_id: str, id: str, log: WorkoutLog) -> None: ...
    async def delete_workout(self, user_id: str, workout_id: str) -> bool: ...
    # 导入别家的记录（§518）：一批要么全存要么一条不存，已有的编号跳过，返回新存了几条
    async def import_logs(self, user_id: str, batch: str, logs: Sequence[tuple[str, WorkoutLog]]) -> int: ...
    async def imports(self, user_id: str) -> list[ImportBatch]: ...
    async def drop_import(self, user_id: str, batch: str) -> list[str]: ...  # 删掉的记录编号


def card_summary(drafts: Sequence[Draft], at: datetime | None = None) -> dict[str, Any]:
    """卡片去向汇总（§333 需求 1，只有计数）：按类和来源，确认、他取消、被换掉、没发出去、写失败、
    过期没理、还在等、确认后撤销各几张，确认率按发到他眼前的算（不含被换掉、没发出去的）。"""
    at = at or now()
    groups: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    waits: dict[tuple[str, str], list[float]] = defaultdict(list)
    for d in drafts:
        c = groups[(d.kind, d.source)]
        c["total"] += 1
        if d.state == "pending":
            c["expired" if d.expired(at) else "waiting"] += 1
        elif d.state == "undone":
            c["confirmed"] += 1
            c["undone"] += d.ended != "failed"
            c["failed"] += d.ended == "failed"
        else:
            c[d.ended or ("confirmed" if d.state == "confirmed" else "user")] += 1
        if d.decided is not None and d.ended in ("confirmed", "user"):
            waits[(d.kind, d.source)].append((d.decided - d.created).total_seconds() / 60)
    out = {}
    for (kind, source), c in sorted(groups.items()):
        shown = c["total"] - c["replaced"] - c["unsent"] - c["waiting"]
        mins = sorted(waits[(kind, source)])
        out[f"{kind}/{source}"] = {
            **{k: c[k] for k in ("total", "confirmed", "user", "replaced", "unsent", "failed", "expired", "waiting", "undone")},
            "confirm_rate": round(c["confirmed"] / shown, 3) if shown else None,
            "undo_rate": round(c["undone"] / c["confirmed"], 3) if c["confirmed"] else None,
            "minutes_to_decide_p50": round(mins[len(mins) // 2], 1) if mins else None,
        }  # fmt: skip
    return out


def _plan_of(content: dict[str, Any]) -> Plan:
    return Plan.model_validate(content["plan"])


def _log_of(content: dict[str, Any]) -> WorkoutLog:
    return WorkoutLog.model_validate(content["log"])


class TrainingBook:
    """内存版：测试与考题用。"""

    def __init__(self) -> None:
        self._plans: dict[str, list[tuple[StoredPlan, bool]]] = {}  # (计划, 是否当前)
        self._logs: dict[str, list[StoredLog]] = {}
        self._drafts: dict[str, dict[str, Draft]] = {}
        self._batch: dict[str, str] = {}  # 记录编号 → 哪一次导入（§518）

    def seed(self, user_id: str, plan: Plan | None, logs: Sequence[WorkoutLog] = ()) -> None:
        if plan is not None:
            self._plans[user_id] = [(StoredPlan(new_id(), plan, now()), True)]
        self._logs[user_id] = [StoredLog(new_id(), x, now()) for x in logs]

    async def plan(self, user_id: str) -> StoredPlan | None:
        current = next((p for p, active in self._plans.get(user_id, []) if active), None)
        return lineage([p for p, _ in self._plans[user_id]], current) if current else None

    async def plans(self, user_id: str) -> list[StoredPlan]:
        return sorted((p for p, _ in self._plans.get(user_id, [])), key=lambda p: p.created)

    async def workouts(self, user_id: str, since: date) -> list[StoredLog]:
        rows = [x for x in self._logs.get(user_id, []) if x.log.day >= since]
        return sorted(rows, key=lambda x: (x.log.day, x.created))

    async def add_draft(
        self, user_id: str, kind: Kind, content: dict[str, Any], *, source: str = "chat"
    ) -> Draft:
        current = next((p.id for p, active in self._plans.get(user_id, []) if active), None)
        d = Draft(new_id(), kind, content, "pending", now(), source=source,
                  base=current if kind == "plan" else None)  # fmt: skip
        self._drafts.setdefault(user_id, {})[d.id] = d
        return d

    async def pending(self, user_id: str, kind: Kind) -> list[Draft]:
        rows = [d for d in self._drafts.get(user_id, {}).values() if d.kind == kind and d.state == "pending"]
        return sorted(rows, key=lambda d: d.created)

    async def all_drafts(self, since: datetime) -> list[Draft]:
        return [d for book in self._drafts.values() for d in book.values() if d.created >= since]

    async def draft(self, user_id: str, draft_id: str) -> Draft | None:
        return self._drafts.get(user_id, {}).get(draft_id)

    async def pending_plan(
        self, user_id: str, minutes: int = MERGE_MINUTES, *, skip_source: str = "", kind: Kind = "plan"
    ) -> Draft | None:
        since = now() - timedelta(minutes=minutes)
        rows = [d for d in self._drafts.get(user_id, {}).values()
                if d.kind == kind and d.state == "pending" and d.created >= since
                and not (skip_source and d.content.get("source") == skip_source)]  # fmt: skip
        return max(rows, key=lambda d: d.created, default=None)

    def _put(self, user_id: str, d: Draft) -> Draft:
        self._drafts[user_id][d.id] = d
        return d

    async def confirm(self, user_id: str, draft_id: str, *, force: bool = False) -> Draft | None:
        d = await self.draft(user_id, draft_id)
        if d is None or d.state != "pending" or d.expired():
            return None
        at = now()
        if d.kind == "plan":
            plans = self._plans.setdefault(user_id, [])
            previous = next((p.id for p, active in plans if active), None)
            if d.base is not None and previous != d.base and not force:
                raise StaleDraft(next((p.created for p, active in plans if active), at))
            self._plans[user_id] = [(p, False) for p, _ in plans]
            new = StoredPlan(new_id(), _plan_of(d.content), at, edit=_is_edit(d.content))
            self._plans[user_id].append((new, True))
            return self._put(user_id, replace(d, state="confirmed", ended="confirmed", decided=at, applied=new.id,
                                              previous=previous))  # fmt: skip
        if d.kind in ("goal", "temp", "diet", "kcal", "gear"):
            return self._put(user_id, replace(d, state="confirmed", ended="confirmed", decided=at))
        row = StoredLog(new_id(), _log_of(d.content), at)
        self._logs.setdefault(user_id, []).append(row)
        return self._put(user_id, replace(d, state="confirmed", ended="confirmed", decided=at, applied=row.id))

    async def cancel(self, user_id: str, draft_id: str, *, reason: str = "user") -> Draft | None:
        d = await self.draft(user_id, draft_id)
        if d is None or d.state != "pending":
            return None
        return self._put(user_id, replace(d, state="cancelled", ended=reason, decided=now()))

    async def amend(self, user_id: str, draft_id: str, content: dict[str, Any]) -> None:
        """改一份预览的内容（改目标确认时记下确认前的目标，§151）。"""
        d = await self.draft(user_id, draft_id)
        if d is not None:
            self._put(user_id, replace(d, content=content))

    async def temps(self, user_id: str) -> list[Draft]:
        rows = [d for d in self._drafts.get(user_id, {}).values() if d.kind == "temp" and d.state == "confirmed"]
        return sorted(rows, key=lambda d: d.created)

    async def undo(self, user_id: str, draft_id: str, *, reason: str = "undone") -> Draft | None:
        d = await self.draft(user_id, draft_id)
        if d is None or d.state != "confirmed":
            return None
        if d.kind == "plan":
            plans = self._plans.get(user_id, [])
            if not any(p.id == d.applied and active for p, active in plans):
                return None  # 之后又换过计划：不能再撤销这一次
            self._plans[user_id] = [(p, p.id == d.previous) for p, _ in plans if p.id != d.applied]
        elif d.kind == "log":
            self._logs[user_id] = [x for x in self._logs.get(user_id, []) if x.id != d.applied]
        return self._put(user_id, replace(d, state="undone", ended=reason, undone_at=now()))

    async def log(self, user_id: str, log: WorkoutLog) -> StoredLog:
        row = StoredLog(new_id(), log, now())
        self._logs.setdefault(user_id, []).append(row)
        return row

    async def log_once(self, user_id: str, id: str, log: WorkoutLog) -> StoredLog | None:
        if any(x.id == id for x in self._logs.get(user_id, [])):
            return None
        row = StoredLog(id, log, now())
        self._logs.setdefault(user_id, []).append(row)
        return row

    async def replace_log(self, user_id: str, id: str, log: WorkoutLog) -> None:
        self._logs[user_id] = [replace(x, log=log) if x.id == id else x for x in self._logs.get(user_id, [])]

    async def delete_workout(self, user_id: str, workout_id: str) -> bool:
        rows = self._logs.get(user_id, [])
        kept = [x for x in rows if x.id != workout_id]
        self._logs[user_id] = kept
        return len(kept) != len(rows)

    async def import_logs(self, user_id: str, batch: str, logs: Sequence[tuple[str, WorkoutLog]]) -> int:
        n = 0
        for id, log in logs:
            if await self.log_once(user_id, id, log) is not None:
                self._batch[id], n = batch, n + 1
        return n

    async def imports(self, user_id: str) -> list[ImportBatch]:
        by: dict[str, list[StoredLog]] = {}
        for x in self._logs.get(user_id, []):
            if x.id in self._batch:
                by.setdefault(self._batch[x.id], []).append(x)
        out = [ImportBatch(b, min(x.created for x in v), len(v), min(x.log.day for x in v), max(x.log.day for x in v))
               for b, v in by.items()]  # fmt: skip
        return sorted(out, key=lambda x: x.created, reverse=True)

    async def drop_import(self, user_id: str, batch: str) -> list[str]:
        gone = [x.id for x in self._logs.get(user_id, []) if self._batch.get(x.id) == batch]
        self._logs[user_id] = [x for x in self._logs.get(user_id, []) if x.id not in gone]
        return gone


DDL = (
    """
CREATE TABLE IF NOT EXISTS ironm_plan (
    id         text PRIMARY KEY,
    user_id    text NOT NULL,
    content    text NOT NULL,
    active     boolean NOT NULL,
    previous   text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
)
""",
    "CREATE INDEX IF NOT EXISTS ironm_plan_user ON ironm_plan (user_id, active)",
    # 曾经加过"每人只有一个当前计划"的唯一索引，会和确认、撤销里先写入后换下的顺序冲突：删掉，改用按人加锁
    "DROP INDEX IF EXISTS ironm_plan_one_active",
    """
CREATE TABLE IF NOT EXISTS ironm_workout (
    id         text PRIMARY KEY,
    user_id    text NOT NULL,
    day        date NOT NULL,
    content    text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
)
""",
    "CREATE INDEX IF NOT EXISTS ironm_workout_user ON ironm_workout (user_id, day)",
    "ALTER TABLE ironm_workout ADD COLUMN IF NOT EXISTS batch text",  # 哪一次导入的（§518），自己记的为空
    """
CREATE TABLE IF NOT EXISTS ironm_draft (
    id         text PRIMARY KEY,
    user_id    text NOT NULL,
    kind       text NOT NULL,
    content    text NOT NULL,
    state      text NOT NULL,
    applied    text,
    previous   text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
)
""",
    # 卡片从哪来、怎么结束、什么时候决定的、基于哪版计划（§333 需求 1、3）；以前的行这几列为空
    "ALTER TABLE ironm_draft ADD COLUMN IF NOT EXISTS source text",
    "ALTER TABLE ironm_draft ADD COLUMN IF NOT EXISTS ended text",
    "ALTER TABLE ironm_draft ADD COLUMN IF NOT EXISTS base text",
    "ALTER TABLE ironm_draft ADD COLUMN IF NOT EXISTS decided_at timestamptz",
    "ALTER TABLE ironm_draft ADD COLUMN IF NOT EXISTS undone_at timestamptz",
)
_FRESH = f"created_at > now() - interval '{DRAFT_HOURS} hours'"
# 同一个人的确认、撤销一个接一个地做（事务结束时自动放开）
_LOCK = "SELECT pg_advisory_xact_lock(hashtext('ironm_training:' || :uid))"
_COLS = (
    "SELECT id, kind, decrypt_content(content) AS content, state, applied, previous, created_at,"
    " source, ended, base, decided_at, undone_at"
)
_DRAFT = _COLS + " FROM ironm_draft WHERE user_id = :uid AND id = :id"


def _draft_row(r: dict[str, Any]) -> Draft:
    return Draft(
        id=str(r["id"]),
        kind=cast(Kind, r["kind"]),
        content=json.loads(r.get("content") or "{}"),
        state=cast(DraftState, r["state"]),
        created=r["created_at"],
        applied=r.get("applied"),
        previous=r.get("previous"),
        source=str(r.get("source") or "chat"),
        ended=str(r.get("ended") or ""),
        base=r.get("base"),
        decided=r.get("decided_at"),
        undone_at=r.get("undone_at"),
    )


class PgTraining:
    """数据库版：与 mirobody 同一个数据库里 iron-m 自己的表；内容用 mirobody 的加密函数加密。

    确认与撤销各用一条语句完成（几张表的改动要么都做、要么都不做）；同一份预览点两次确认只写入一次。
    """

    def __init__(self) -> None:
        self._ready = False

    async def _ready_tables(self) -> None:
        if not self._ready:
            await run_ddl(*DDL)
            self._ready = True

    async def _q(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        from mirobody.utils.db import execute_query

        await self._ready_tables()
        rows = await execute_query(sql, params or {}, log_sql=False)
        return rows if isinstance(rows, list) else []

    async def plan(self, user_id: str) -> StoredPlan | None:
        """当前计划，带上改动链最早那一版的开始日期（§93）。"""
        rows = await self._q(
            "SELECT id, decrypt_content(content) AS content, created_at, active FROM ironm_plan"
            " WHERE user_id = :uid ORDER BY created_at",
            {"uid": user_id},
        )
        versions = []
        current = None
        for r in rows:
            content = json.loads(r["content"])
            p = StoredPlan(str(r["id"]), _plan_of(content), r["created_at"], edit=_is_edit(content))
            versions.append(p)
            if r["active"]:
                current = p
        return lineage(versions, current) if current is not None else None

    async def plans(self, user_id: str) -> list[StoredPlan]:
        """所有计划版本（撤销掉的已删除），按启用先后排。"""
        rows = await self._q(
            "SELECT id, decrypt_content(content) AS content, created_at FROM ironm_plan"
            " WHERE user_id = :uid ORDER BY created_at",
            {"uid": user_id},
        )
        out = []
        for r in rows:  # 和取当前计划时一样带上"是在上一版上改的"：计划的改动历史靠它分清换了还是改了（§230）
            content = json.loads(r["content"])
            out.append(StoredPlan(str(r["id"]), _plan_of(content), r["created_at"], edit=_is_edit(content)))
        return out

    async def workouts(self, user_id: str, since: date) -> list[StoredLog]:
        rows = await self._q(
            "SELECT id, decrypt_content(content) AS content, created_at FROM ironm_workout"
            " WHERE user_id = :uid AND day >= :since ORDER BY day, created_at",
            {"uid": user_id, "since": since},
        )
        return [
            StoredLog(str(r["id"]), _log_of(json.loads(r["content"])), r["created_at"])
            for r in rows
        ]

    async def add_draft(
        self, user_id: str, kind: Kind, content: dict[str, Any], *, source: str = "chat"
    ) -> Draft:
        base = None
        if kind == "plan":  # 记下出卡时的当前计划：确认时它已被换掉就先问（§333 需求 3）
            rows = await self._q(
                "SELECT id FROM ironm_plan WHERE user_id = :uid AND active ORDER BY created_at DESC LIMIT 1",
                {"uid": user_id},
            )
            base = str(rows[0]["id"]) if rows else None
        d = Draft(new_id(), kind, content, "pending", now(), source=source, base=base)
        await self._q(
            "INSERT INTO ironm_draft (id, user_id, kind, content, state, created_at, source, base)"
            " VALUES (:id, :uid, :kind, encrypt_content(:content), 'pending', :created, :source, :base)",
            {"id": d.id, "uid": user_id, "kind": kind, "content": _dumps(content), "created": d.created,
             "source": source, "base": base},
        )  # fmt: skip
        return d

    async def all_drafts(self, since: datetime) -> list[Draft]:
        """所有人的卡片（管理员看汇总用，§333 需求 1）：不解密内容，只取状态和时间。"""
        rows = await self._q(
            # 只有临时调整要看开始日期算过没过期，其余不解密
            "SELECT id, kind, CASE WHEN kind = 'temp' THEN decrypt_content(content) ELSE '{}' END AS content, state,"
            " applied, previous, created_at, source, ended, base, decided_at, undone_at"
            " FROM ironm_draft WHERE created_at >= :since",
            {"since": since},
        )
        return [_draft_row(r) for r in rows]

    async def pending(self, user_id: str, kind: Kind) -> list[Draft]:
        rows = await self._q(
            _COLS + " FROM ironm_draft WHERE user_id = :uid AND kind = :kind AND state = 'pending' ORDER BY created_at",
            {"uid": user_id, "kind": kind},
        )
        return [_draft_row(r) for r in rows]

    async def draft(self, user_id: str, draft_id: str) -> Draft | None:
        rows = await self._q(_DRAFT, {"uid": user_id, "id": draft_id})
        return _draft_row(rows[0]) if rows else None

    async def pending_plan(
        self, user_id: str, minutes: int = MERGE_MINUTES, *, skip_source: str = "", kind: Kind = "plan"
    ) -> Draft | None:
        # 内容是加密的，来源只能取出来再看：取最近几份，跳过 skip_source 那种（每日复查存的预览，§129）
        rows = await self._q(
            _COLS + " FROM ironm_draft WHERE user_id = :uid AND kind = :kind AND state = 'pending'"
            f" AND created_at > now() - interval '{int(minutes)} minutes'"
            " ORDER BY created_at DESC LIMIT 5",
            {"uid": user_id, "kind": kind},
        )
        found = (_draft_row(r) for r in rows)
        return next(
            (d for d in found if not (skip_source and d.content.get("source") == skip_source)), None
        )

    async def confirm(self, user_id: str, draft_id: str, *, force: bool = False) -> Draft | None:
        """确认一份预览：在一个事务里先按人加锁，再改预览状态、换下旧计划、写入新计划（或记录）。

        锁让同一个人的两份预览同时确认时一个接一个地做：后一个能看到前一个刚写入的计划，并把它换下，
        不会留下两个当前计划；同一份预览点两次，第二次看到它已经确认过，什么也不写。
        """
        from mirobody.utils.db import transaction

        await self._ready_tables()
        d = await self.draft(user_id, draft_id)
        if d is None or d.state != "pending" or d.expired():
            return None
        target = new_id()
        async with transaction() as tx:
            await tx.execute(_LOCK, {"uid": user_id})
            if d.kind == "plan":
                # 锁里再看一次状态：同一张卡点两次时，第二次在这里就停，不会把第一次写的计划当成"后来改过"
                st = await tx.execute("SELECT state FROM ironm_draft WHERE id = :id AND user_id = :uid",
                                      {"id": draft_id, "uid": user_id})  # fmt: skip
                if not st or st[0]["state"] != "pending":
                    return None
                if d.base is not None and not force:  # 出卡之后计划被换过（他在计划页改了）：先问，不悄悄覆盖（§333 需求 3）
                    cur = await tx.execute(
                        "SELECT id, created_at FROM ironm_plan WHERE user_id = :uid AND active"
                        " ORDER BY created_at DESC LIMIT 1",
                        {"uid": user_id},
                    )
                    if cur and str(cur[0]["id"]) != d.base:
                        raise StaleDraft(cur[0]["created_at"])
                rows = await tx.execute(
                    "UPDATE ironm_draft SET state = 'confirmed', applied = :target, updated_at = now(),"
                    " ended = 'confirmed', decided_at = now(),"
                    " previous = (SELECT id FROM ironm_plan WHERE user_id = :uid AND active"
                    " ORDER BY created_at DESC LIMIT 1)"
                    f" WHERE id = :id AND user_id = :uid AND kind = 'plan' AND state = 'pending' AND {_FRESH}"
                    " RETURNING content, previous",
                    {"id": draft_id, "uid": user_id, "target": target},
                )
                if not rows:
                    return None
                await tx.execute(
                    "UPDATE ironm_plan SET active = false, updated_at = now() WHERE user_id = :uid AND active",
                    {"uid": user_id},
                )
                await tx.execute(
                    "INSERT INTO ironm_plan (id, user_id, content, active, previous)"
                    " VALUES (:target, :uid, :content, true, :previous)",
                    {"target": target, "uid": user_id, "content": rows[0]["content"],
                     "previous": rows[0]["previous"]},
                )  # fmt: skip
            elif d.kind in ("goal", "diet", "kcal", "gear"):  # 改目标、换饮食方案、调热量、改器材：这里只改状态，写档案、换计划、写器材在网页那层（§151、§190、§344）
                rows = await tx.execute(
                    "UPDATE ironm_draft SET state = 'confirmed', updated_at = now(), ended = 'confirmed', decided_at = now()"
                    f" WHERE id = :id AND user_id = :uid AND kind = :kind AND state = 'pending' AND {_FRESH}"
                    " RETURNING id",
                    {"id": draft_id, "uid": user_id, "kind": d.kind},
                )
                if not rows:
                    return None
            elif d.kind == "temp":  # 临时调整：只改状态；过没过开始日期上面已经看过（§163）
                rows = await tx.execute(
                    "UPDATE ironm_draft SET state = 'confirmed', updated_at = now(), ended = 'confirmed', decided_at = now()"
                    " WHERE id = :id AND user_id = :uid AND kind = 'temp' AND state = 'pending' RETURNING id",
                    {"id": draft_id, "uid": user_id},
                )
                if not rows:
                    return None
            else:
                rows = await tx.execute(
                    "UPDATE ironm_draft SET state = 'confirmed', applied = :target, updated_at = now(),"
                    " ended = 'confirmed', decided_at = now()"
                    f" WHERE id = :id AND user_id = :uid AND kind = 'log' AND state = 'pending' AND {_FRESH}"
                    " RETURNING content",
                    {"id": draft_id, "uid": user_id, "target": target},
                )
                if not rows:
                    return None
                await tx.execute(
                    "INSERT INTO ironm_workout (id, user_id, day, content) VALUES (:target, :uid, :day, :content)",
                    {"target": target, "uid": user_id, "day": _log_of(d.content).day,
                     "content": rows[0]["content"]},
                )  # fmt: skip
        return await self.draft(user_id, draft_id)

    async def temps(self, user_id: str) -> list[Draft]:
        rows = await self._q(
            _COLS + " FROM ironm_draft WHERE user_id = :uid AND kind = 'temp' AND state = 'confirmed'"
            " ORDER BY created_at",
            {"uid": user_id},
        )
        return [_draft_row(r) for r in rows]

    async def amend(self, user_id: str, draft_id: str, content: dict[str, Any]) -> None:
        """改一份预览的内容（改目标确认时记下确认前的目标，§151）。"""
        await self._q(
            "UPDATE ironm_draft SET content = encrypt_content(:content), updated_at = now()"
            " WHERE id = :id AND user_id = :uid",
            {"id": draft_id, "uid": user_id, "content": _dumps(content)},
        )

    async def cancel(self, user_id: str, draft_id: str, *, reason: str = "user") -> Draft | None:
        rows = await self._q(
            "UPDATE ironm_draft SET state = 'cancelled', updated_at = now(), ended = :reason, decided_at = now()"
            " WHERE id = :id AND user_id = :uid AND state = 'pending' RETURNING id",
            {"id": draft_id, "uid": user_id, "reason": reason},
        )
        return await self.draft(user_id, draft_id) if rows else None

    async def undo(self, user_id: str, draft_id: str, *, reason: str = "undone") -> Draft | None:
        """撤销一次确认：计划回到上一版（之后又换过计划时不能撤销），记录删掉。同样在一个加锁的事务里。"""
        from mirobody.utils.db import transaction

        await self._ready_tables()
        async with transaction() as tx:
            await tx.execute(_LOCK, {"uid": user_id})
            rows = await tx.execute(
                "UPDATE ironm_draft SET state = 'undone', updated_at = now(), ended = :reason, undone_at = now()"
                " WHERE id = :id AND user_id = :uid AND state = 'confirmed' AND (kind IN ('log', 'goal', 'temp', 'diet', 'kcal', 'gear') OR EXISTS ("
                " SELECT 1 FROM ironm_plan p WHERE p.id = ironm_draft.applied AND p.user_id = :uid AND p.active))"
                " RETURNING kind, applied, previous",
                {"id": draft_id, "uid": user_id, "reason": reason},
            )
            if not rows:
                return None
            kind, applied, previous = rows[0]["kind"], rows[0]["applied"], rows[0]["previous"]
            if kind == "plan":
                await tx.execute(
                    "DELETE FROM ironm_plan WHERE id = :applied AND user_id = :uid",
                    {"applied": applied, "uid": user_id},
                )
                if previous:
                    await tx.execute(
                        "UPDATE ironm_plan SET active = true, updated_at = now()"
                        " WHERE id = :previous AND user_id = :uid",
                        {"previous": previous, "uid": user_id},
                    )
            elif kind == "log":
                await tx.execute(
                    "DELETE FROM ironm_workout WHERE id = :applied AND user_id = :uid",
                    {"applied": applied, "uid": user_id},
                )
        return await self.draft(user_id, draft_id)

    async def log(self, user_id: str, log: WorkoutLog) -> StoredLog:
        row = StoredLog(new_id(), log, now())
        await self._q(
            "INSERT INTO ironm_workout (id, user_id, day, content, created_at)"
            " VALUES (:id, :uid, :day, encrypt_content(:content), :created)",
            {"id": row.id, "uid": user_id, "day": log.day, "content": _dumps({"log": _dump(log)}),
             "created": row.created},
        )  # fmt: skip
        return row

    async def log_once(self, user_id: str, id: str, log: WorkoutLog) -> StoredLog | None:
        """训练记录器用训练的编号当记录编号：同一次交几遍只存一条，已经有了返回 None（§517）。"""
        row = StoredLog(id, log, now())
        got = await self._q(
            "INSERT INTO ironm_workout (id, user_id, day, content, created_at)"
            " VALUES (:id, :uid, :day, encrypt_content(:content), :created)"
            " ON CONFLICT (id) DO NOTHING RETURNING id",
            {"id": id, "uid": user_id, "day": log.day, "content": _dumps({"log": _dump(log)}),
             "created": row.created},
        )  # fmt: skip
        return row if got else None

    async def replace_log(self, user_id: str, id: str, log: WorkoutLog) -> None:
        await self._q(
            "UPDATE ironm_workout SET content = encrypt_content(:content) WHERE id = :id AND user_id = :uid",
            {"id": id, "uid": user_id, "content": _dumps({"log": _dump(log)})},
        )

    async def delete_workout(self, user_id: str, workout_id: str) -> bool:
        rows = await self._q(
            "DELETE FROM ironm_workout WHERE id = :id AND user_id = :uid RETURNING id",
            {"id": workout_id, "uid": user_id},
        )
        return bool(rows)

    async def import_logs(self, user_id: str, batch: str, logs: Sequence[tuple[str, WorkoutLog]]) -> int:
        from mirobody.utils.db import transaction

        await self._ready_tables()
        at, n = now(), 0
        async with transaction() as tx:
            await tx.execute(_LOCK, {"uid": user_id})
            for i, (id, log) in enumerate(logs):  # 时间错开一点：同一天练两次的按文件里的先后排
                n += bool(await tx.execute(
                    "INSERT INTO ironm_workout (id, user_id, day, content, created_at, batch)"
                    " VALUES (:id, :uid, :day, encrypt_content(:content), :created, :batch)"
                    " ON CONFLICT (id) DO NOTHING RETURNING id",
                    {"id": id, "uid": user_id, "day": log.day, "content": _dumps({"log": _dump(log)}),
                     "created": at + timedelta(microseconds=i), "batch": batch},
                ))  # fmt: skip
        return n

    async def imports(self, user_id: str) -> list[ImportBatch]:
        rows = await self._q(
            "SELECT batch, min(created_at) AS created, count(*) AS n, min(day) AS first, max(day) AS last"
            " FROM ironm_workout WHERE user_id = :uid AND batch IS NOT NULL GROUP BY batch ORDER BY created DESC",
            {"uid": user_id},
        )
        return [ImportBatch(str(r["batch"]), r["created"], int(r["n"]), r["first"], r["last"]) for r in rows]

    async def drop_import(self, user_id: str, batch: str) -> list[str]:
        rows = await self._q(
            "DELETE FROM ironm_workout WHERE user_id = :uid AND batch = :batch RETURNING id",
            {"uid": user_id, "batch": batch},
        )
        return [str(r["id"]) for r in rows]


def _dump(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


def _dumps(content: dict[str, Any]) -> str:
    return json.dumps(content, ensure_ascii=False)


def plan_content(plan: Plan, changes: str = "", **extra: Any) -> dict[str, Any]:
    """extra：按操作改的计划还带上操作、没改成的原因等（§45）。"""
    return {"plan": _dump(plan), "changes": changes, **extra}


def log_content(log: WorkoutLog) -> dict[str, Any]:
    return {"log": _dump(log)}


_default: PgTraining | None = None


def default_training() -> TrainingStore:
    global _default
    if _default is None:
        _default = PgTraining()
    return _default


# ---- 档案里的计划与记录、本周进度 ----------------------------------------------------------------


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


@dataclass(frozen=True)
class Week:
    planned: int  # 本周计划练几次
    due: int  # 截至今天应该练了几次
    done: int  # 本周已经练了几次（完成的记录，同一天算一次）
    sessions: tuple[tuple[Session, bool], ...] = ()  # 本周每一次计划和是否已练

    def line(self) -> str:
        return f"本周已完成 {self.done} 次（计划 {self.planned} 次，截至今天应练 {self.due} 次）"


def week_of(
    plan: Plan | None,
    logs: Sequence[WorkoutLog],
    today: date,
    since: date | None = None,
    sick: Collection[date] = (),
) -> Week:
    """本周进度。since：这份计划从哪天开始用（计划是这周中间才定的，之前那几天不算没练）。
    sick：生病的日子，那天的训练不算应练（spec [2026-10-23] §46）。

    每条完成的记录只对上一次计划：先按日期对（那天该练的那一次），对不上再按名字对到还没对上的、
    日期不晚于记录那天的那一次（周一、周三、周五都叫"全身"时，记一次不会三天都打勾）。
    """
    start = week_start(today)
    this_week = sorted((x for x in logs if x.done and start <= x.day <= today), key=lambda x: x.day)
    done_days = {x.day for x in this_week}
    if plan is None:
        return Week(0, 0, len(done_days))

    def plan_on(d: date) -> Plan | None:
        """那天用的计划：开始日期之后用当前的；之前用这周早些天那一版（§93），没有就不算。"""
        if since is None or d >= since:
            return plan
        got = [p for s, p in plan._earlier if s <= d]
        return got[-1] if got else None

    counted = []
    for i in range(7):
        d = start + timedelta(days=i)
        p = plan_on(d)
        s = next((x for x in p.sessions if x.day == d.isoweekday()), None) if p else None
        if s is not None and d not in sick:
            counted.append(s)
    day_of = {s.day: start + timedelta(days=s.day - 1) for s in counted}
    matched: set[int] = set()
    for log in this_week:
        same_day = [s for s in counted if day_of[s.day] == log.day and s.day not in matched]
        by_name = [s for s in counted if s.name == log.session and s.day not in matched
                   and day_of[s.day] <= log.day]  # fmt: skip
        pick = same_day or by_name
        if pick:
            matched.add(pick[0].day)
    sessions = tuple((s, s.day in matched) for s in counted)
    due = sum(1 for s in counted if s.day <= today.isoweekday())
    # 还没有计划的那几天练了的也算进计划次数，不然会写成"练了 2 / 1 次"（§513）
    extra = sum(1 for d in done_days if plan_on(d) is None)
    return Week(len(counted) + extra, due + extra, len(done_days), sessions)


def case_lines(
    plan: Plan | None, logs: Sequence[WorkoutLog], today: date, since: date | None = None,
    history: Sequence[WorkoutLog] = (),
) -> list[str]:
    """共享档案里的计划与最近 7 天的训练记录（规则，不调用模型）。history：本月和前四周的记录，算次数比较用（§409）。"""
    out: list[str] = []
    if plan is None:
        out.append("当前计划：还没有（他要的话可以排一份）")
    else:
        out.append("当前计划：" + "；".join(plan.lines()))
        s = plan.session_on(today)
        name = weekday_name(today.isoweekday())
        out.append(f"今天（{name}）按计划：{s.name}" if s else f"今天（{name}）按计划：休息")
    done_today = today_done(logs, today)
    if done_today is not None:
        out.append(done_today)
    if plan is not None:
        # 昨天是周几、按计划练什么、练没练：代码确定知道，免得模型自己推星期几推错（§310，12-01"昨天本来是休息日"）
        y = today - timedelta(days=1)
        ys = plan.session_on(y)
        trained = any(x.day == y and x.done is not False and not x.rest for x in logs)
        why = next((REST_WORDS.get(x.rest, "") for x in logs if x.day == y and x.rest and not trained), "")
        plan_y = f"按计划：{ys.name}" if ys else "按计划：休息"
        out.append(f"昨天（{weekday_name(y.isoweekday())}）{plan_y}，"
                   + ("有训练记录" if trained else f"没练（{why}）" if why else "没有训练记录"))  # 记了原因写原因（§409 G10）
    recent = [x for x in logs if (today - x.day).days < 7]
    if recent:
        out.append("最近 7 天的训练记录：" + "；".join(x.line() for x in recent))
    if plan is not None:
        week = week_of(plan, logs, today, since).line()
        out.append(week + ("，已含今天这一次" if done_today is not None else ""))
        out += count_lines(plan, history, today, since)
    return out


def count_lines(plan: Plan, logs: Sequence[WorkoutLog], today: date, since: date | None = None) -> list[str]:
    """本月练了几次、按计划截至今天应练几次（§409，Q06）。最近 7 天和平时比在身体情况的观察里（insights，§383）。
    同一天练两次算一次；计划是这个月中间才用的，之前那几天不算应练，写明。"""
    days = {x.day for x in logs if x.done and x.day <= today}
    first = today.replace(day=1)
    start = max(first, since) if since else first
    due = sum(1 for i in range((today - start).days + 1) if plan.session_on(start + timedelta(days=i)))
    month = sum(1 for d in days if d >= first)
    short = f"，少 {due - month} 次" if due > month else ""
    late = f"（这份计划 {start.month} 月 {start.day} 日起用，之前的不算应练）" if start > first else ""
    return [f"本月（{today.month} 月 1 日起）练了 {month} 次，按计划截至今天应练 {due} 次{short}{late}"
            "；他问练了几次就连应练几次一起说"]


def today_done(logs: Sequence[WorkoutLog], today: date) -> str | None:
    """今天已经打卡练完时的一句（spec [2026-10-23] §52）：告诉专业角色今天的任务完成了，别再安排今天怎么练。
    和首页"已拿下"同一个判断：今天有一条练完的记录。"""
    log = next((x for x in logs if x.day == today and x.done), None)
    if log is None:
        return None
    detail = "、".join(
        p
        for p in (
            f"{log.minutes} 分钟" if log.minutes else "",
            f"感受 {log.rpe} 分{rpe_word(log.rpe)}" if log.rpe else "",
        )
        if p
    )
    what = log.title()
    return (
        f"今天的{what}已打卡完成" + (f"（{detail}）" if detail else "")
        + "：今天的训练任务已经完成，不要再安排今天怎么练、也不要把这次当成额外加练；"
        "问今天就只答今天已经练完，复盘这次、明天或下一次怎么练等他问到再说（这时做法和下一步都留空）"
    )  # fmt: skip
