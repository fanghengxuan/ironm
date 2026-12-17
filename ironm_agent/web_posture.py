"""体态评估接口（spec [2026-10-23] §421、§348、§350）。

设备上量好的读数发过来，这里打分、存下；历次结果、删除；每个偏了的项由他自己的模型写一条建议（需求 12），
写一次就存下，再打开不再调模型。照片、视频、关节点坐标不会到这里。日志只记 id、条数和错误类型。
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ironm_agent.posture import (
    BAND_NAMES,
    Group,
    PostureStore,
    Refs,
    assess,
    current,
    default_posture,
    load_refs,
    readings_of,
    report_text,
    result_now,
)

_log = logging.getLogger("ironm_agent.web_posture")
router: APIRouter = APIRouter()

ITEM = re.compile(r"^P(0[1-9]|1[0-3])$")
ANGLES = {"P01", "P02", "P03", "P06", "P07", "P10", "P11"}
BANNED = ("诊断", "异常", "矫正", "侧弯", "综合征", "一定是", "练了就能")  # 同计划 Global Constraints、§349 验收（"上交叉综合征"这类病名）
ADVICE_MAX = 120
TIMEOUT_S = 60.0
NO_MODEL = "先在「我 → 模型」里填自己的模型，才能出建议"
MODEL_FAILED = "建议没生成好，点重试"


def _verify() -> Any:
    """和 web._verify 一样（mirobody 的登录校验）；不从 web 导入，免得互相导入。"""
    from mirobody.server.auth import verify_token

    return verify_token


# ---- 依赖：测试时用 dependency_overrides 换掉 ----------------------------------------------------
def posture_store() -> PostureStore:
    return default_posture()


def profile_loader() -> Callable[[str], Awaitable[tuple[Any, dict[str, str]]]]:
    from ironm_agent.profile import load

    return load


def model_picker() -> Callable[[str], Awaitable[Any]]:
    from ironm_agent.user_models import pick

    async def go(user_id: str) -> Any:
        return await pick(user_id)

    return go


def memory() -> Any:
    from ironm_agent.memory_store import default_store

    return default_store()


def training() -> Any:
    from ironm_agent.training import default_training

    return default_training()


STORE = Depends(posture_store)
PROFILE = Depends(profile_loader)
MODEL = Depends(model_picker)
MEMORY = Depends(memory)
TRAINING = Depends(training)


# ---- 请求体 -----------------------------------------------------------------------------------
class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaptureIn(_In):
    view: Literal["front", "side", "back"]
    kind: Literal["natural", "upright"]
    frames: int = Field(ge=1, le=10_000)
    roll: float | None = None
    stands: int = Field(ge=1, le=2)


class ReadingIn(_In):
    value: float
    stands: list[float] = Field(default_factory=list, max_length=2)
    iqr: float | None = None
    upright: float | None = None
    detail: dict[str, float] = Field(default_factory=dict, max_length=4)


class PostureIn(_In):
    source: Literal["photo", "live", "video"]
    tilt: Literal["gravity", "frame"]
    model: str = Field(max_length=60)
    measure: str = Field(max_length=60)
    captures: list[CaptureIn] = Field(max_length=8)
    readings: dict[str, ReadingIn] = Field(max_length=13)
    not_done: dict[str, str] = Field(default_factory=dict, max_length=13)
    pregnant: bool = False


OUT_OF_RANGE = "读数超出能量出的范围"


def _limit(key: str) -> tuple[float, float]:
    if key in ANGLES:
        return -60.0, 60.0
    return {"P04": (0.0, 1.5), "P05": (0.0, 60.0), "P09": (0.0, 60.0), "P08": (-60.0, 60.0)}.get(key, (-1.0, 1.0))


def _check(body: PostureIn) -> None:
    """数必须有限、在合理范围；项目只能是 P01–P13（P14、P15 这一版不评）。"""
    if not body.readings and not body.not_done:
        raise HTTPException(400, "没有能评的项")
    for key, why in body.not_done.items():
        if not ITEM.match(key) or len(why) > 40:
            raise HTTPException(400, "没评的项写得不对")
    for key, r in list(body.readings.items()):
        if not ITEM.match(key):
            raise HTTPException(400, "不认识的项")
        nums = [r.value, *r.stands, *(x for x in (r.iqr, r.upright) if x is not None), *r.detail.values()]
        if not all(math.isfinite(x) for x in nums):
            raise HTTPException(400, "读数不对")
        lo, hi = _limit(key)
        if key not in ("P12", "P13") and not all(lo <= x <= hi for x in (r.value, *r.stands)):
            raise HTTPException(400, OUT_OF_RANGE)
        # P12 两脚的朝向按髋宽的倍数；P13 重心偏移按百分比（posture.py 里 >2 算偏）。只描述不打分，超了只这一项不评
        cap = 1.0 if key == "P12" else 60.0
        if any(abs(x) > cap for x in r.detail.values()):
            del body.readings[key]
            body.not_done[key] = OUT_OF_RANGE


def _summary(rec: Mapping[str, Any], refs: Refs) -> dict[str, Any]:
    r = current(rec, refs)
    return {"id": rec["id"], "taken_at": rec["taken_at"], "total": r["total"], "n": r["n"], "counts": r["counts"]}


async def _before(store: PostureStore, user_id: str, aid: str) -> dict[str, Any] | None:
    """这一条之前的上一条（新的在前的列表里排在它后面的那条）。"""
    rows = await store.recent(user_id, limit=50)
    ids = [x["id"] for x in rows]
    if aid not in ids:
        return None
    i = ids.index(aid)
    return rows[i + 1] if i + 1 < len(rows) else None


async def _detail(store: PostureStore, user_id: str, rec: dict[str, Any]) -> dict[str, Any]:
    # 和上次比在读的时候算：删掉中间一次后和现在的上一条比；两条都按现在的参考值算（§421 需求 2）
    refs = load_refs()
    prev = await _before(store, user_id, rec["id"])
    now = result_now(rec, refs, last=current(prev, refs) if prev else None)
    same = rec["versions"]["refs"] == refs.version  # 改过版：原分数照旧在 result，新版在 rescored
    taken = datetime.fromisoformat(rec["taken_at"]).date()
    return {
        "id": rec["id"], "taken_at": rec["taken_at"], "source": rec["source"], "tilt": rec["tilt"],
        "result": now if same else rec["result"], "rescored": None if same else now, "report": report_text(now, taken),
        "advice": rec.get("advice"),
    }  # fmt: skip


# ---- 接口 -------------------------------------------------------------------------------------
@router.get("/iron/api/posture")
async def posture_list(
    user_id: str = Depends(_verify()),
    store: PostureStore = STORE,
    load: Any = PROFILE,
) -> dict[str, Any]:
    rows = await store.recent(user_id)
    profile, _ = await load(user_id)
    age = profile.age(datetime.now().astimezone().date())
    refs = load_refs()
    history = [_summary(x, refs) for x in rows]
    return {"history": history, "latest": history[0] if history else None, "sex": profile.sex,
            "minor": age is not None and age < 18}  # fmt: skip


@router.post("/iron/api/posture")
async def posture_add(
    body: PostureIn,
    user_id: str = Depends(_verify()),
    store: PostureStore = STORE,
    load: Any = PROFILE,
) -> dict[str, Any]:
    _check(body)
    now = datetime.now().astimezone()
    profile, _ = await load(user_id)
    group = Group(profile.sex, profile.age(now.date()), body.pregnant and profile.sex != "male")
    refs = load_refs()
    raw = {k: v.model_dump() for k, v in body.readings.items()}
    prev = await store.recent(user_id, limit=1)
    result = assess(readings_of(raw), body.not_done, group, refs, last=prev[0]["result"] if prev else None,
                    source=body.source)  # fmt: skip
    rec: dict[str, Any] = {
        "taken_at": now.isoformat(), "source": body.source, "tilt": body.tilt,
        "versions": {"measure": body.measure, "refs": refs.version, "model": body.model},
        "group": {"sex": group.sex, "age": group.age, "pregnant": group.pregnant},
        "captures": [c.model_dump() for c in body.captures], "readings": raw, "not_done": dict(body.not_done),
        "result": result, "advice": None,
    }  # fmt: skip
    rec["id"] = await store.add(user_id, rec)
    _log.info("posture saved: id=%s items=%d", rec["id"], result["n"])
    return await _detail(store, user_id, rec)


@router.get("/iron/api/posture/{aid}")
async def posture_get(
    aid: str, user_id: str = Depends(_verify()), store: PostureStore = STORE
) -> dict[str, Any]:
    rec = await store.get(user_id, aid)
    if rec is None:
        raise HTTPException(404, "没有这一次")
    return await _detail(store, user_id, rec)


@router.delete("/iron/api/posture/{aid}")
async def posture_delete(
    aid: str, user_id: str = Depends(_verify()), store: PostureStore = STORE
) -> dict[str, bool]:
    if not await store.delete(user_id, aid):
        raise HTTPException(404, "没有这一次")
    return {"ok": True}


# ---- 建议（§421 需求 12）：他自己的模型，按他的情况写，一次评估只调一次 --------------------------------
def _rules() -> str:
    """体态改善规程步骤卡里写建议要守的几条（①③④和验收），去掉引用编号和工具名。"""
    from pathlib import Path

    text = (Path(__file__).with_name("skills") / "posture" / "SKILL.md").read_text(encoding="utf-8")
    card = text.split("## 步骤卡", 1)[1].split("\n## ", 1)[0]
    keep = [x for x in card.splitlines() if x.startswith(("①", "③", "④", "验收"))]
    return re.sub(r"〔K\d+〕|（`[a-z_]+`）", "", "\n".join(keep))


def _moves(text: str) -> list[dict[str, str]]:
    """建议里点到的动作库动作（长名字优先，"哑铃划船"不再算进"单臂哑铃划船"里）。"""
    from ironm_agent.exercises import library

    out: list[dict[str, str]] = []
    for x in sorted(library().exercises, key=lambda e: -len(e.name)):
        if x.name in text and not any(x.name in m["name"] for m in out):
            out.append({"name": x.name, "id": x.id})
    return out[:4]


def _clean(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    text = text.strip()
    if len(text) > ADVICE_MAX:  # 超长的截到最后一个句号；截不出就不要
        cut = text[:ADVICE_MAX].rfind("。")
        text = text[: cut + 1] if cut > 0 else ""
    return "" if any(w in text for w in BANNED) else text


async def _situation(user_id: str, mem: Any, train: Any) -> str:
    from ironm_agent import facts

    bits = []
    try:
        items = await mem.items(user_id)
        eq = facts.equipment(items)
        bits.append("器械：" + ("、".join(sorted(eq)) if eq else "没说过"))
        if facts.injured(items):  # 给原话：只给部位时模型会猜左右（走查里把左膝写成了右膝）
            said = [x.content for x in items if x.category == facts.INJURY and x.status == "active"]
            bits.append("有效伤病（他的原话）：" + "；".join(said))
    except Exception as e:
        _log.warning("posture advice memory unavailable: error_type=%s", type(e).__name__)
    try:
        plan = await train.plan(user_id)
        if plan is not None:
            names = dict.fromkeys(i.exercise for s in plan.plan.sessions for i in s.items)
            bits.append("计划里的动作：" + "、".join(list(names)[:20]))
    except Exception as e:
        _log.warning("posture advice plan unavailable: error_type=%s", type(e).__name__)
    return "\n".join(bits) or "没有他的器械、伤病和计划记录"


ADVICE_SYSTEM = (
    "你是 IronM 的健身教练。下面是他手机上按固定规则从站姿照片算出来的体态结果（不是医学检查），"
    "请给每个列出的项各写一条建议，两三句、一百字以内：照下面的规程，以力量练习为主，动作尽量用常见的动作名，"
    "优先用他计划里已有的动作，照他有的器械选；有伤病的部位先说别练会疼的，有疼麻先建议看医生。"
    "不说诊断、病名、异常、矫正，不承诺效果和时间，不重复读数和分数。"
    "规程是你写建议时守的口径，不把规程原话写进建议（比如“证据不足”“不承诺效果”这类话不要写给他）。"
    '只回 JSON：{"P03": "建议", …}，键只用列出的项。\n规程：\n'
)


@router.post("/iron/api/posture/{aid}/advice")
async def posture_advice(
    aid: str,
    user_id: str = Depends(_verify()),
    store: PostureStore = STORE,
    pick: Any = MODEL,
    mem: Any = MEMORY,
    train: Any = TRAINING,
    retry: bool = False,
) -> dict[str, Any]:
    rec = await store.get(user_id, aid)
    if rec is None:
        raise HTTPException(404, "没有这一次")
    off = [x for x in current(rec, load_refs())["items"] if x["status"] in ("done", "no_score") and x["band"] != "ok"]
    saved = rec.get("advice")
    if saved is not None:  # 存过就不再调；点重试只补还没有建议的项（被滤掉或模型漏写的）
        off = [x for x in off if x["id"] not in saved] if retry else []
        if not off:
            return {"advice": saved}
    elif not off:
        await store.set_advice(user_id, aid, {})
        return {"advice": {}}
    llm = await pick(user_id)
    if llm is None:
        raise HTTPException(428, NO_MODEL)
    lines = [f"{x['id']} {x['name']}：{x['shown']}，{BAND_NAMES[x['band']]}。{''.join(x['reasons'])}" for x in off]
    messages = [
        {"role": "system", "content": ADVICE_SYSTEM + _rules()},
        {"role": "user", "content": "他的情况：\n" + await _situation(user_id, mem, train) + "\n\n要写建议的项：\n" + "\n".join(lines)},
    ]  # fmt: skip
    try:
        reply = await asyncio.wait_for(llm.chat("coach", messages, json_mode=True), TIMEOUT_S)
    except Exception as e:
        _log.warning("posture advice failed: id=%s error_type=%s", aid, type(e).__name__)
        raise HTTPException(502, MODEL_FAILED) from e
    from ironm_agent.llm import parse_json

    got = parse_json(reply.content)
    if got is None:
        _log.warning("posture advice failed: id=%s error_type=NotJson", aid)
        raise HTTPException(502, MODEL_FAILED)
    wanted = {x["id"] for x in off}
    advice = {**(saved or {}), **{k: {"text": t, "moves": _moves(t)} for k, v in got.items() if k in wanted and (t := _clean(v))}}
    await store.set_advice(user_id, aid, advice)
    _log.info("posture advice saved: id=%s items=%d", aid, len(advice))
    return {"advice": advice}
