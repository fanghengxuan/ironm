"""读 Hevy、Strong 导出的训练记录（spec §518）：认是哪家、读出每次训练的每一组、换成 IronM 的记录。
只读文件，不存、不调用模型；文件里的文字都当数据。"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from ironm_agent.exercise_names import imported
from ironm_agent.training import LogItem, SetDone, SetKind, WorkoutLog

type Source = Literal["hevy", "strong"]
type Unit = Literal["kg", "lb"]

LB, MILE = 0.45359237, 1.609344
FIRST = date(2000, 1, 1)  # 更早的当作日期写坏了：记录页也只从这天算起
CARDIO_SECONDS = 600  # 只有时长、每组都到 10 分钟的按有氧记分钟（羽毛球一小时），更短的按每组几秒（平板支撑）
_KINDS: dict[str, SetKind] = {"warmup": "warmup", "w": "warmup", "dropset": "drop", "drop": "drop", "d": "drop",
                              "failure": "failure", "f": "failure"}  # fmt: skip
_DATES = ("%d %b %Y, %H:%M", "%d %b %Y, %I:%M %p", "%b %d, %Y, %I:%M %p", "%b %d, %Y, %H:%M")
_KM = {"km": 1.0, "m": 0.001, "meters": 0.001, "mi": MILE, "miles": MILE}


class BadFile(ValueError):
    """读不了的文件：说明写给用户看。"""


@dataclass(frozen=True)
class Set:
    weight: float | None
    reps: int | None
    seconds: int | None
    distance: float | None
    kind: SetKind
    unit: Unit | None  # 文件里没写单位的为空，由他选
    km: float | None  # 距离乘多少是公里；空的跟着重量单位走


@dataclass
class Move:
    name: str
    sets: list[Set] = field(default_factory=list)


@dataclass
class Workout:
    start: datetime
    title: str
    minutes: int | None
    moves: list[Move] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Parsed:
    source: Source
    sessions: list[Workout]
    bad_rows: int  # 日期或数字读不懂、没有收进来的行

    @property
    def unit(self) -> Unit | None:
        return next((s.unit for w in self.sessions for m in w.moves for s in m.sets if s.unit), None)

    @property
    def needs_unit(self) -> bool:
        return any(
            (s.weight and s.unit is None) or (s.distance and s.km is None and s.unit is None)
            for w in self.sessions for m in w.moves for s in m.sets
        )  # fmt: skip


def _num(text: str | None) -> float | None:
    text = (text or "").strip()
    if not text:
        return None
    value = float(text.replace(",", "") if "." in text else text.replace(",", "."))  # "82,5" 是 82.5
    if not 0 <= value < 1e6:  # 负数、nan 也在这里挡住
        raise ValueError("out of range")
    return value


def _when(text: str) -> datetime:
    text = " ".join(text.split())
    for f in _DATES:
        try:
            return datetime.strptime(text, f)
        except ValueError:
            continue
    return datetime.fromisoformat(text).replace(tzinfo=None)


def _minutes(text: str, seconds: bool) -> int | None:
    """"1h 5m"、"45m"，或者整秒数。"""
    if seconds or text.strip().isdigit():
        total = _num(text) or 0
    else:
        total = sum(int(n) * {"h": 3600, "m": 60, "s": 1}[u] for n, u in re.findall(r"(\d+)\s*([hms])", text.lower()))
    return _span(total)


def _span(seconds: float) -> int | None:
    return max(1, round(seconds / 60)) if 0 < seconds <= 86400 else None


def _unit_of(text: str) -> Unit | None:
    low = text.lower()
    return "lb" if "lb" in low else "kg" if "kg" in low else None


def _table(data: bytes) -> tuple[list[str], list[dict[str, str]]]:
    if not data.strip():
        raise BadFile("文件是空的。")
    if data[:2] == b"PK":
        raise BadFile("这是压缩包，先解压，选里面的 .csv 文件。")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BadFile("这个文件打不开，请选 Hevy 或 Strong 导出的 .csv 文件。") from None
    first = text.lstrip().split("\n", 1)[0]
    try:
        reader = csv.reader(io.StringIO(text.lstrip()), delimiter=";" if first.count(";") > first.count(",") else ",")
        head = [x.strip().lower() for x in next(reader, [])]
        return head, [dict(zip(head, r, strict=False)) for r in reader if any(x.strip() for x in r)]
    except csv.Error:
        raise BadFile("这个文件坏了，请重新导出一份。") from None


def parse(data: bytes) -> Parsed:
    head, rows = _table(data)
    source: Source
    if {"exercise_title", "start_time"} <= set(head):
        source = "hevy"
    elif {"exercise name", "set order", "date"} <= set(head):
        source = "strong"
    else:
        raise BadFile("没认出来，现在能导入 Hevy 和 Strong 导出的训练记录。")
    read = _hevy if source == "hevy" else _strong(head)
    by: dict[datetime, Workout] = {}
    bad = 0
    for r in rows:
        try:
            got = read(r)
            if got is None:
                continue
            w, name, s, notes = got
            if not FIRST <= w.start.date() <= date.today():
                raise ValueError("day")
        except (ValueError, OverflowError):
            bad += 1
            continue
        w = by.setdefault(w.start, w)
        if s is not None:
            if not w.moves or w.moves[-1].name != name:
                w.moves.append(Move(name))
            w.moves[-1].sets.append(s)
        w.notes += [x for x in notes if x and x not in w.notes]
    sessions = sorted((w for w in by.values() if w.moves), key=lambda w: w.start)
    if not sessions:
        raise BadFile("里面没有能读出来的训练。")
    return Parsed(source, sessions, bad)


type _Row = tuple[Workout, str, Set | None, list[str]]


def _set(weight: float | None, reps: float | None, seconds: float | None, distance: float | None, kind: str,
         unit: Unit | None, km: float | None) -> Set:  # fmt: skip
    kg = (weight or 0) * (LB if unit == "lb" else 1)
    far = (distance or 0) * (km or MILE)
    if kg > 1000 or (reps or 0) > 1000 or (seconds or 0) > 86400 or far > 1000:
        raise ValueError("out of range")
    return Set(weight, None if reps is None else round(reps), round(seconds or 0) or None, distance or None,
               _KINDS.get(kind.strip().lower(), ""), unit, km)  # fmt: skip


def _name(text: str) -> str:
    name = " ".join(text.split())[:80]
    if not name:
        raise ValueError("no exercise")
    return name


def _hevy(r: dict[str, str]) -> _Row:
    start = _when(r["start_time"])
    try:
        minutes = _span((_when(r.get("end_time", "")) - start).total_seconds())
    except ValueError:
        minutes = None
    kg, lb = _num(r.get("weight_kg")), _num(r.get("weight_lbs"))
    unit: Unit = "lb" if kg is None and (lb is not None or "weight_kg" not in r) else "kg"
    km, mi = _num(r.get("distance_km")), _num(r.get("distance_miles"))
    name = _name(r["exercise_title"])
    s = _set(lb if kg is None else kg, _num(r.get("reps")), _num(r.get("duration_seconds")),
             mi if km is None else km, r.get("set_type", ""), unit, MILE if km is None else 1.0)  # fmt: skip
    note = r.get("exercise_notes", "").strip()
    return (Workout(start, r.get("title", "").strip(), minutes), name, s,
            [r.get("description", "").strip(), f"{name}：{note}" if note else ""])  # fmt: skip


def _strong(head: Sequence[str]):  # type: ignore[no-untyped-def]
    weight = next((x for x in head if re.match(r"weight( \(.*\))?$", x)), "weight")
    far = next((x for x in head if re.match(r"distance( \(.*\))?$", x)), "distance")
    long = next((x for x in head if re.match(r"(workout )?duration", x)), "duration")
    far_unit = re.search(r"\((.*)\)", far)

    def read(r: dict[str, str]) -> _Row | None:
        order = r["set order"].strip().lower()
        if order == "rest timer":
            return None
        w = Workout(_when(r["date"]), r.get("workout name", "").strip(), _minutes(r.get(long, ""), "sec" in long))
        name = _name(r["exercise name"])
        note = r.get("notes", "").strip()
        notes = [r.get("workout notes", "").strip(), f"{name}：{note}" if note else ""]
        if order == "note":  # 单独一行的备注，不是一组
            return w, name, None, notes
        s = _set(_num(r.get(weight)), _num(r.get("reps")), _num(r.get("seconds")), _num(r.get(far)), order,
                 _unit_of(r.get("weight unit", "") or weight),
                 _KM.get((r.get("distance unit", "").strip() or (far_unit[1] if far_unit else "")).lower()))  # fmt: skip
        return w, name, s, notes

    return read


def names(f: Parsed) -> dict[str, int]:
    """文件里有哪些动作、各几组，按先后。"""
    out: dict[str, int] = {}
    for w in f.sessions:
        for m in w.moves:
            out[m.name] = out.get(m.name, 0) + len(m.sets)
    return out


def guess(name: str) -> str:
    """对到动作库里的哪个动作；没认出为空。"""
    from ironm_agent.exercises import library

    hit = imported(name)
    return next((x.name for x in library().exercises if x.id == hit), "") if hit else ""


def key(user_id: str, source: str, start: datetime) -> str:
    """记录的编号按人、哪家、几点开始算：同一次训练再导一遍编号不变，就不会多出一条。"""
    return "imp" + hashlib.sha256(f"{user_id}|{source}|{start.isoformat()}".encode()).hexdigest()[:29]


def to_logs(f: Parsed, unit: Unit | None, moves: Mapping[str, str]) -> list[tuple[datetime, WorkoutLog]]:
    """换成 IronM 的记录。moves：他改过的名字 → 动作库里的，空的是照原名存；没写的按认出来的。"""
    if f.needs_unit and unit is None:
        raise ValueError("先选文件里的重量是公斤还是磅")
    to = {n: moves.get(n, guess(n)) or n for n in names(f)}
    return [
        (w.start, WorkoutLog(
            day=w.start.date(), at=w.start.strftime("%H:%M"), session=w.title[:40], minutes=w.minutes, source=f.source,
            note="；".join(w.notes)[:1000],  # shortcut: 备注只留前 1000 字，有人嫌不够再放宽
            items=[_item(to[m.name], m.sets, unit) for m in w.moves],
        ))
        for w in f.sessions
    ]  # fmt: skip


def _item(name: str, sets: Sequence[Set], unit: Unit | None) -> LogItem:
    done, km = [], 0.0
    for s in sets:
        u = s.unit or unit
        # Strong 旧版的文件不写距离单位：选磅的当作英里
        km += (s.distance or 0) * (s.km or (MILE if u == "lb" else 1.0))
        kg = None if s.weight is None or (not s.weight and not s.reps) else round(s.weight * (LB if u == "lb" else 1), 2)
        done.append(SetDone(reps=s.reps or 0, weight_kg=kg, seconds=s.seconds, kind=s.kind))
    seconds = [s.seconds or 0 for s in sets]
    if km or all(x >= CARDIO_SECONDS for x in seconds):
        return LogItem(exercise=name, sets=len(sets), distance_km=round(km, 3) or None, minutes=_span(sum(seconds)),
                       done_sets=done if len(sets) > 1 else [])  # fmt: skip
    return LogItem(exercise=name, done_sets=done)
