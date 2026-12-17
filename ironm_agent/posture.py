"""体态评分（spec [2026-10-23] §421）。

读数在用户自己的设备上从照片、视频量出来（web/posture.js），这里只拿到数字：按 posture_refs.yaml 的参考值
打分、定档、写两句原因、算总分、和上次比。阈值只在这一处，历史记录换参考值版本时能按新版重算。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cache
from pathlib import Path
from statistics import mean
from typing import Any, Literal, Protocol, cast

from ironm_agent.ddl import run_ddl
from ironm_agent.metrics import Sex
from ironm_agent.yamlfile import load_yaml

_log = logging.getLogger("ironm_agent.posture")
REFS_PATH = Path(__file__).with_name("posture_refs.yaml")
SOURCE_KINDS = ("文献", "人群数据", "借用外部人群", "IronM 自定")
type Band = Literal["ok", "near", "watch", "far"]


@dataclass(frozen=True)
class Ref:
    id: str
    name: str
    view: Literal["front", "side"]
    unit: str
    sides: Literal["both", "plus"]
    center: float
    t1: float
    t2: float
    sem: float
    source_kind: str
    source: str
    why: Mapping[str, str]

    @property
    def mdc(self) -> float:
        """最小可检测变化：两次读数之差小于它就当没变（2.77 × 测量误差）。"""
        return round(2.77 * self.sem, 2)


@dataclass(frozen=True)
class Refs:
    version: str
    items: Mapping[str, Mapping[str, Ref]]  # 项 → male / female / any

    def for_sex(self, sex: Sex | None) -> dict[str, Ref]:
        """按性别取每项的参考值；性别不明时取两套里宽的那套（宁可少判偏）。"""
        out: dict[str, Ref] = {}
        for key, by in self.items.items():
            if "any" in by:
                out[key] = by["any"]
            elif sex in by:
                out[key] = by[cast(str, sex)]
            else:
                out[key] = max(by.values(), key=lambda r: r.t2 if r.sides == "both" else r.center + r.t2)
        return out


def _parse(raw: Any) -> Refs:
    out: dict[str, dict[str, Ref]] = {}
    for key, it in raw["items"].items():
        if it["source_kind"] not in SOURCE_KINDS:
            raise ValueError(f"{key} 的出处类别不认识：{it['source_kind']}")
        common = {k: it[k] for k in ("name", "view", "unit", "sides", "source_kind", "source")}
        out[key] = {
            sex: Ref(
                id=key, **common, center=float(v["center"]), t1=float(v["t1"]), t2=float(v["t2"]),
                sem=float(it["sem"]), why=dict(it["why"]),
            )
            for sex, v in it.items()
            if sex in ("male", "female", "any")
        }
    return Refs(version=str(raw["version"]), items=out)


@cache
def _default() -> Refs:
    return _parse(load_yaml(REFS_PATH))


def load_refs(path: Path | None = None) -> Refs:
    return _default() if path is None else _parse(load_yaml(path))


def deviation(ref: Ref, value: float) -> float:
    d = round(value - ref.center, 6)  # 17.3 − 12.7 会多出一点点，不取整就跳档
    return abs(d) if ref.sides == "both" else max(0.0, d)


def item_score(ref: Ref, value: float) -> int:
    """理想值 100，到常见范围边上 80，到值得留意线 60，再往外掉得快一倍，最低 0（§421 需求 3、16）。"""
    d, width = deviation(ref, value), ref.t2 - ref.t1
    if d <= ref.t1:
        return round(100 - 20 * d / ref.t1)
    if d <= ref.t2:
        return round(80 - 20 * (d - ref.t1) / width)
    return max(0, round(60 - 40 * (d - ref.t2) / width))


def band(ref: Ref, value: float) -> Band:
    """超出常见范围不到一个测量误差的算"接近边界"，分数照算（§421 需求 3）。"""
    d = deviation(ref, value)
    if d <= ref.t1:
        return "ok"
    if d - ref.t1 < ref.sem:
        return "near"
    return "watch" if d <= ref.t2 else "far"


# ---- 一次评估的结果（§421 需求 1、4–8、11）-------------------------------------------------------
SCORED = tuple(f"P{i:02d}" for i in range(1, 12))
EXTRA_NAMES = {"P12": "脚尖朝向", "P13": "重心", "P14": "背部明显不对称", "P15": "骨盆旋转"}
BAND_NAMES: dict[str, str] = {"ok": "常见范围", "near": "接近边界", "watch": "值得留意", "far": "明显偏离"}
FACE = {"front": "正面", "side": "侧面"}
PHOTO_NOTE = "按单张照片算，误差比现场拍大"
PREGNANT = "孕期和产后一年内不评这一项"
SHAKY = "这一项读数不稳，再拍一次"
FIXED_NOT_DONE = {"P14": "判断依据还不够，这一版先不评", "P15": "这一项需要三维设备"}


@dataclass(frozen=True)
class Reading:
    value: float
    stands: tuple[float, ...] = ()
    iqr: float | None = None
    upright: float | None = None
    detail: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Group:
    sex: Sex | None
    age: int | None
    pregnant: bool


def _n(x: float) -> str:
    """界值写法：整数不带小数点。"""
    return f"{x:g}"


def _side(v: float, plus: str, minus: str) -> str:
    return plus if v > 0 else minus


def _shown(key: str, v: float, detail: Mapping[str, float]) -> str:
    """页面上"你的读数"那几个字。"""
    a = f"{abs(v):.1f}"
    match key:
        case "P02":
            return f"向{_side(v, '左', '右')}歪 {a}°"
        case "P03":
            return f"{_side(v, '右', '左')}肩低 {a}°"
        case "P04":
            return f"{v * 100:.0f}%"
        case "P05" | "P09":
            return f"{v:.1f}"
        case "P06":
            return f"向{_side(v, '左', '右')}倾 {a}°"
        case "P07":
            return f"{_side(v, '左', '右')}髋高 {a}°"
        case "P08":
            return f"偏{_side(v, '左', '右')} {a}%"
        case "P10":
            return f"{_leg(v, detail)} {_side(v, 'X', 'O')} 型 {a}°".lstrip()
        case "P11":
            return f"超伸 {a}°" if v > 0 else f"没有超伸（微屈 {a}°）"
    return f"{v:.1f}°"


def _leg(v: float, detail: Mapping[str, float]) -> str:
    for leg, name in (("left", "左腿"), ("right", "右腿")):
        if leg in detail and abs(detail[leg] - v) < 1e-6:
            return name
    return ""


def _range(ref: Ref) -> str:
    top = ref.center + ref.t1
    if ref.id == "P01":  # 按站姿标准定的线，多数人其实在线外，不能说"常见"
        return f"最好在 {_n(top)}{ref.unit} 以内"
    if ref.id == "P04":
        return f"常见在 {top * 100:.0f}% 以内"
    if ref.id == "P09":
        return f"常见在 {_n(round(ref.center - ref.t1, 1))}–{_n(round(top, 1))}"
    return f"常见在 {_n(round(top, 1))}{ref.unit} 以内"


def _first(ref: Ref, v: float, detail: Mapping[str, float]) -> str:
    """原因第一句：由读数生成（§421 需求 6）。"""
    a, rng = f"{abs(v):.1f}", _range(ref)
    match ref.id:
        case "P01":
            return f"头比肩靠前 {a}°，{rng}。"
        case "P02":
            return f"头向{_side(v, '左', '右')}歪 {a}°，{rng}。"
        case "P03":
            return f"{_side(v, '右', '左')}肩比{_side(v, '左', '右')}肩低 {a}°，{rng}。"
        case "P04":
            return f"肩点在胸背厚度的 {v * 100:.0f}% 处，{rng}。"
        case "P05":
            return f"上背弧度指数 {v:.1f}，{rng}。"
        case "P06":
            return f"上身向{_side(v, '左', '右')}倾 {a}°，{rng}。"
        case "P07":
            return f"{_side(v, '左', '右')}髋比另一侧高 {a}°，{rng}。"
        case "P08":
            return f"骨盆偏向{_side(v, '左', '右')}侧 {a}%，{rng}。"
        case "P09":
            return f"腰后凹陷指数 {v:.1f}，{rng}。"
        case "P10":
            return f"{_leg(v, detail) or '腿'}有 {_side(v, 'X', 'O')} 型倾向 {a}°，{rng}。"
    return f"膝盖往后伸过直线 {a}°，{rng}。"


def _why(ref: Ref, v: float) -> str:
    if ref.id == "P09":
        return ref.why["plus" if v > ref.center else "minus"]
    return ref.why.get("any") or ref.why["plus"]


def _ref_info(ref: Ref) -> dict[str, Any]:
    return {"t1": ref.t1, "t2": ref.t2, "center": ref.center, "sem": ref.sem, "mdc": ref.mdc,
            "source_kind": ref.source_kind, "source": ref.source, "range": _range(ref)}  # fmt: skip


def _scored_item(ref: Ref, r: Reading, minor: bool, last: Mapping[str, Any] | None) -> dict[str, Any]:
    v = round(r.value, 2 if ref.id == "P04" else 1)
    got = band(ref, v)
    out: dict[str, Any] = {
        "status": "no_score" if minor else "done", "value": v, "shown": _shown(ref.id, v, r.detail),
        "band": got, "score": None if minor else item_score(ref, v),
        "reasons": [] if got == "ok" else [_first(ref, v, r.detail), _why(ref, v)],
        "detail": dict(r.detail), "last": None, "upright": None,
    }  # fmt: skip
    if r.upright is not None:
        out["upright"] = {"value": round(r.upright, 1), "habit": deviation(ref, r.upright) <= ref.t1}
    if last and last.get("status") == "done" and not minor:
        out["last"] = {"score": last["score"], "value": last["value"], "same": abs(v - last["value"]) < ref.mdc}
    return out


def _describe(key: str, r: Reading, pregnant: bool) -> str:
    d = r.detail
    if key == "P12":
        bits = [f"{name}脚尖向{'外' if d[leg] > 0 else '内'}"
                for leg, name in (("left", "左"), ("right", "右")) if leg in d and abs(d[leg]) > 0.15]  # fmt: skip
        return "、".join(bits) or "脚尖朝前"
    bits = []
    if abs(d.get("lr", 0.0)) > 2:
        bits.append(f"重心偏向{'左' if d['lr'] > 0 else '右'}脚")
    if not pregnant and abs(d.get("fb", 0.0)) > 2:
        bits.append(f"上半身整体偏{'前' if d['fb'] > 0 else '后'}")
    return "，".join(bits) or "重心居中"


def assess(
    readings: Mapping[str, Reading], not_done: Mapping[str, str], group: Group, refs: Refs,
    last: Mapping[str, Any] | None = None, source: str = "photo",
) -> dict[str, Any]:  # fmt: skip
    """一次评估：读数 → 每项分数、档位、原因，总分，和上次比。不调用模型，同样的输入结果逐字一样。"""
    table = refs.for_sex(group.sex)
    minor = group.age is not None and group.age < 18
    before = {x["id"]: x for x in (last or {}).get("items", [])}
    items: list[dict[str, Any]] = []
    unsteady: list[str] = []
    for key in SCORED:
        ref = table[key]
        it: dict[str, Any] = {"id": key, "name": ref.name, "view": ref.view, "unit": ref.unit, "ref": _ref_info(ref)}
        r = readings.get(key)
        if key == "P09" and group.pregnant:
            it |= {"status": "not_done", "reason": PREGNANT}
        elif r is not None and r.iqr is not None and r.iqr > 2 * ref.sem:
            it |= {"status": "not_done", "reason": SHAKY}
        elif r is not None:
            it |= _scored_item(ref, r, minor, before.get(key))
            if len(r.stands) == 2 and abs(r.stands[0] - r.stands[1]) > ref.mdc:
                unsteady.append(key)
        else:
            it |= {"status": "not_done", "reason": not_done.get(key) or f"没拍{FACE[ref.view]}"}
        items.append(it)
    for key, name in EXTRA_NAMES.items():
        it = {"id": key, "name": name, "view": "front"}
        r = readings.get(key)
        if key in FIXED_NOT_DONE:
            it |= {"status": "not_done", "reason": FIXED_NOT_DONE[key]}
        elif r is not None:
            it |= {"status": "describe", "text": _describe(key, r, group.pregnant)}
        else:
            it |= {"status": "not_done", "reason": not_done.get(key) or "没拍正面"}
        items.append(it)
    done = [x for x in items if x["status"] == "done"]
    total = round(mean(x["score"] for x in done)) if len(done) * 2 > len(SCORED) else None
    missing = [] if total is not None or minor else [
        FACE[v] for v in ("front", "side") if not any(x["view"] == v and "value" in x for x in items[:11])]  # fmt: skip
    return {
        "version": refs.version, "minor": minor, "total": total, "n": len(done), "missing": missing,
        "counts": {b: sum(x["band"] == b for x in done) for b in ("far", "watch", "near")},
        "unsteady": unsteady, "last_total": (last or {}).get("total"),
        "note": PHOTO_NOTE if source == "photo" else "", "items": items,
    }  # fmt: skip


def _md(day: date) -> str:
    return f"{day.month} 月 {day.day} 日"


def _off(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """评上但不在常见范围的项，分数低的在前。"""
    return sorted((x for x in result["items"] if x["status"] == "done" and x["band"] != "ok"), key=lambda x: x["score"])


def _head(result: Mapping[str, Any]) -> str:
    if result["minor"]:
        return "未满 18 岁只看读数、不打分"
    if result["total"] is None:
        miss = "、".join(result["missing"])
        return f"评上的项不到一半，没出总分{f'（缺{miss}）' if miss else ''}"
    return f"总分 {result['total']}（按 {result['n']} 项算）"


def report_text(result: Mapping[str, Any], taken: date) -> str:
    """"交给 IronM 点评"发出去的那一段（§348 需求 8、§421 需求 9）：都是算好的数和字，不含照片。"""
    lines = [OPEN, f"{_md(taken)}，{_head(result)}"]
    for x in _off(result):
        lines.append(f"{x['name']}：{x['shown']}，{x['score']} 分，{BAND_NAMES[x['band']]}；{x['ref']['range']}")
    ok = [x["name"] for x in result["items"] if x["status"] == "done" and x["band"] == "ok"]
    if ok:
        lines.append("在常见范围：" + "、".join(ok))
    if result["minor"]:
        lines += [f"{x['name']}：{x['shown']}，{BAND_NAMES[x['band']]}" for x in result["items"] if x["status"] == "no_score"]
    lines += [f"{x['name']}：{x['text']}" for x in result["items"] if x["status"] == "describe"]
    skipped = [f"{x['name']}（{x['reason']}）" for x in result["items"] if x["status"] == "not_done"]
    if skipped:
        lines.append("没评：" + "、".join(skipped))
    if result.get("note"):
        lines.append(result["note"])
    lines += ["参考值是 IronM 自己定的，读数是他手机上按规则从站姿照片量的。", CLOSE]
    return "\n".join(lines)


def profile_line(result: Mapping[str, Any], taken: date) -> str:
    """对话档案里的一行（§348 需求 8）：最近一次体态结果，怎么用由模型判断。"""
    head = f"体态（{_md(taken)}，他手机上按规则算的）："
    if result["minor"]:
        return head + "未满 18 岁只看读数、不打分"
    off = _off(result)
    parts = [_head(result)]
    for b in ("far", "watch", "near"):
        names = [x["name"] for x in off if x["band"] == b]
        if names:
            parts.append(f"{BAND_NAMES[b]}：{'、'.join(names)}")
    if not off:
        parts.append(f"评上的 {result['n']} 项都在常见范围")
    return head + "；".join(parts)


OPEN, CLOSE = "〔体态评估〕", "〔/体态评估〕"
NOTE = (
    "他这句带了一段〔体态评估〕：是他手机上按固定规则从站姿照片算的读数和分数，参考值是 IronM 自己定的，"
    "不是你看了照片，也不是医学检查。点评时先一句话说整体，再挑最值得练的一两项，照体态改善规程说怎么练、"
    "能期待什么；不说诊断和病名；他觉得不准可以换个角度再拍。"
)


def posture_note(text: str) -> str:
    i = text.find(OPEN)
    return NOTE if i >= 0 and text.find(CLOSE, i) > i else ""


# ---- 存历次结果（§348 需求 8、§421 需求 9）：只存数字和算好的字，不存照片、视频、关节点 ----------------
class PostureStore(Protocol):
    async def add(self, user_id: str, record: dict[str, Any]) -> str: ...
    async def set_advice(self, user_id: str, aid: str, advice: dict[str, Any]) -> None: ...
    async def recent(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]: ...
    async def get(self, user_id: str, aid: str) -> dict[str, Any] | None: ...
    async def delete(self, user_id: str, aid: str) -> bool: ...


class PostureBook:
    """内存版（测试用）。"""

    def __init__(self) -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {}
        self._n = 0

    async def add(self, user_id: str, record: dict[str, Any]) -> str:
        self._n += 1
        self.rows.setdefault(user_id, []).append({**record, "id": str(self._n)})
        return str(self._n)

    async def set_advice(self, user_id: str, aid: str, advice: dict[str, Any]) -> None:
        for x in self.rows.get(user_id, []):
            if x["id"] == aid:
                x["advice"] = advice

    async def recent(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return [dict(x) for x in reversed(self.rows.get(user_id, []))][:limit]

    async def get(self, user_id: str, aid: str) -> dict[str, Any] | None:
        return next((dict(x) for x in self.rows.get(user_id, []) if x["id"] == aid), None)

    async def delete(self, user_id: str, aid: str) -> bool:
        rows = self.rows.get(user_id, [])
        keep = [x for x in rows if x["id"] != aid]
        self.rows[user_id] = keep
        return len(keep) < len(rows)


DDL = (
    """
CREATE TABLE IF NOT EXISTS ironm_posture_assessment (
    id       bigserial PRIMARY KEY,
    user_id  text NOT NULL,
    taken_at timestamptz NOT NULL DEFAULT now(),
    content  text NOT NULL
)
""",
    "CREATE INDEX IF NOT EXISTS ironm_posture_assessment_user ON ironm_posture_assessment (user_id, taken_at)",
)


class PgPosture:
    def __init__(self) -> None:
        self._ready = False

    async def _q(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        from mirobody.utils.db import execute_query

        if not self._ready:
            await run_ddl(*DDL)
            self._ready = True
        rows = await execute_query(sql, params, log_sql=False)
        return rows if isinstance(rows, list) else []

    @staticmethod
    def _row(r: Mapping[str, Any]) -> dict[str, Any]:
        return {**json.loads(r["content"]), "id": str(r["id"])}

    async def add(self, user_id: str, record: dict[str, Any]) -> str:
        rows = await self._q(
            "INSERT INTO ironm_posture_assessment (user_id, taken_at, content) VALUES (:uid, :at, encrypt_content(:content))"
            " RETURNING id",
            {"uid": user_id, "at": datetime.fromisoformat(record["taken_at"]),
             "content": json.dumps(record, ensure_ascii=False)},
        )  # fmt: skip
        return str(rows[0]["id"])

    async def set_advice(self, user_id: str, aid: str, advice: dict[str, Any]) -> None:
        got = await self.get(user_id, aid)
        if got is None:
            return
        got.pop("id")
        await self._q(
            "UPDATE ironm_posture_assessment SET content = encrypt_content(:content) WHERE user_id = :uid AND id = :id",
            {"uid": user_id, "id": int(aid), "content": json.dumps({**got, "advice": advice}, ensure_ascii=False)},
        )

    async def recent(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = await self._q(
            "SELECT id, decrypt_content(content) AS content FROM ironm_posture_assessment WHERE user_id = :uid"
            " ORDER BY taken_at DESC, id DESC LIMIT :n",
            {"uid": user_id, "n": limit},
        )
        return [self._row(r) for r in rows]

    async def get(self, user_id: str, aid: str) -> dict[str, Any] | None:
        if not aid.isdigit():
            return None
        rows = await self._q(
            "SELECT id, decrypt_content(content) AS content FROM ironm_posture_assessment WHERE user_id = :uid AND id = :id",
            {"uid": user_id, "id": int(aid)},
        )
        return self._row(rows[0]) if rows else None

    async def delete(self, user_id: str, aid: str) -> bool:
        if not aid.isdigit():
            return False
        rows = await self._q(
            "DELETE FROM ironm_posture_assessment WHERE user_id = :uid AND id = :id RETURNING id", {"uid": user_id, "id": int(aid)}
        )
        return bool(rows)


_default_store: PostureStore | None = None


def default_posture() -> PostureStore:
    global _default_store
    if _default_store is None:
        _default_store = PgPosture()
    return _default_store


def readings_of(raw: Mapping[str, Any]) -> dict[str, Reading]:
    """存下的读数（JSON）→ Reading。"""
    return {
        k: Reading(float(v["value"]), tuple(v.get("stands") or ()), v.get("iqr"), v.get("upright"), dict(v.get("detail") or {}))
        for k, v in raw.items()
    }  # fmt: skip


def result_now(rec: Mapping[str, Any], refs: Refs, last: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """存下的一条按现在的参考值重算，和给的上一条比（§421 需求 2：改版后按新版重算）。"""
    g = rec["group"]
    return assess(readings_of(rec["readings"]), rec["not_done"], Group(g["sex"], g["age"], g["pregnant"]), refs,
                  last=last, source=rec["source"])  # fmt: skip


def current(rec: Mapping[str, Any], refs: Refs) -> dict[str, Any]:
    """这一条按现在版本的分数：同一版用存的，换了版重算（总分、档位不看上一条）。"""
    return dict(rec["result"]) if rec["versions"]["refs"] == refs.version else result_now(rec, refs)


async def latest_line(store: PostureStore, user_id: str) -> str:
    """档案里一行：最近一次体态结果；没有或出错返回空（只记错误类型）。"""
    try:
        got = await store.recent(user_id, limit=1)
    except Exception as e:
        _log.warning("posture unavailable: error_type=%s", type(e).__name__)
        return ""
    if not got:
        return ""
    return profile_line(current(got[0], load_refs()), datetime.fromisoformat(got[0]["taken_at"]).date())
