"""视频出方案第二步的接口（spec [2026-10-23] §201）：按一段视频文字生成原博主方案和按本人改的方案，本人选存不存。

- 生成用本人自己填的模型（§167，没填回 428）；在后台跑，同一个人同时只生成一个，进度放内存。
- 结果和文字同一个编号存在 "videoplan"；选完（存了任意一份或"都不要了"）就删掉文字和结果（§200 需求 5）。
- 存进"我的方案"：原版标"原版·"、按你改的标"按你·"；原版里库里没有的动作加进"我的动作"；
  每项的出处（第几秒、原话）和每处改动的理由写在动作备注里，以后在对话里问为什么，IronM 照这些答。
- 两份都不会自动换成当前计划，只有本人在"我的方案"里点"用这套"才换（§198，能撤销）。
- 讲了几套：原版都存；"按你改"默认按第一套，他在页面上换一套就只重出改的那份（§337 需求 4）。
- 改了哪里由代码比出来；每处可以"这项用原版"，代码换回、再过一次计划检查，过不了说原因不换（§337 需求 7）。
- 说的和画面上写的不一样：他选用哪个，代码改原版那项（§337 需求 10）。
- 同一个人的方案读、改、存一个一个来（每人一把锁）；后台在生成这条时，换回原版、选数、存、删回 429；
  后台写回前再读一次，已删或已存好就不写。
- 日志只记状态、耗时、交了几次，不记文字和方案内容。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from ironm_agent import jobs, video_plan
from ironm_agent.notices import notify
from ironm_agent.web_video import FRAME_KIND, KIND, PLAN_KIND, PLANS_LINK, STORE, _alive
from ironm_agent.web_voice import _verify

_log = logging.getLogger("ironm_agent.video_plan")
router: APIRouter = APIRouter()
_jobs: dict[str, dict[str, Any]] = {}  # 用户 → 正在生成的（或刚失败、还没看到的）
_tasks: set[asyncio.Task[None]] = set()
_locks: dict[str, asyncio.Lock] = {}  # 用户 → 一把锁：方案的读、改、存一个一个来（单进程服务）
STEP = {"screen": "正在看视频画面…", "original": "正在整理博主原版…", "adapt": "正在按你的情况改…"}


def lock(user_id: str) -> asyncio.Lock:
    return _locks.setdefault(user_id, asyncio.Lock())


def busy(user_id: str, item_id: str) -> None:
    """这条的方案正在后台生成时，换回原版、选数、存、删都回 429：不然跑完又把方案写回去，或者改了的被盖掉。"""
    job = _jobs.get(user_id)
    if job and job.get("state") != "failed" and job.get("id") == item_id:
        raise HTTPException(429, "方案还在生成，好了再来")


def plan_job_view(user_id: str) -> dict[str, Any] | None:
    job = _jobs.get(user_id)
    if job is None:
        return None
    if job.get("state") == "failed":
        _jobs.pop(user_id, None)  # 失败的说一次就清掉
    return {k: job[k] for k in ("id", "state", "step", "error") if k in job}


def training_dep() -> Any:
    from ironm_agent.web import training_store

    return training_store()


def memory_dep() -> Any:
    from ironm_agent.web import memory_store

    return memory_store()


def pain_dep() -> Any:
    from ironm_agent.web_more import pain_store

    return pain_store()


TRAINING = Depends(training_dep)
MEMORY = Depends(memory_dep)
PAIN = Depends(pain_dep)


async def who_for(user_id: str, memory: Any, training: Any, pain: Any) -> video_plan.Who:
    """这个人：档案（和对话里给 Agent 看的同一份）、器械伤处特殊情况（和计划页改计划同一份）、每周几天每次多久、力量记录。"""
    from ironm_agent.memory_view import Recall
    from ironm_agent.web_plan import _limits

    equipment, injured, special, _ = await _limits(user_id, memory, pain)
    try:
        items = Recall.of(await memory.items(user_id)).items
    except Exception as e:
        _log.warning("memory unavailable: error_type=%s", type(e).__name__)
        items = ()
    days = minutes = None
    novice = False
    goal = None
    for it in items:
        data = getattr(it, "data", None) or {}
        if it.category == "goal" and not goal:  # 按你改带上他的目标（§337 需求 12）
            goal = " ".join(str(it.content).split())[:40]
        if it.category == "schedule":
            days = data.get("per_week") or days
            minutes = data.get("minutes") or minutes
        if it.category == "level" and any(w in it.content for w in ("零基础", "新手", "刚开始", "没练过", "不到")):
            novice = True
    text = ""
    try:
        from ironm_agent.casefile import build
        from ironm_agent.web import snapshot_for

        text = build(await snapshot_for(user_id), Recall.of(list(items)), "").text()
    except Exception as e:
        _log.warning("casefile unavailable: error_type=%s", type(e).__name__)
        text = "\n".join(f"- {it.content}" for it in items)
    sets = await _sets(user_id, training)
    return video_plan.Who(text=text or "（还没建档）", equipment=equipment, injured=tuple(injured), special=frozenset(special),
                          days=days, minutes=minutes, novice=novice, goal=goal, strength=_strength_text(sets),
                          best=_best_1rm(sets))  # fmt: skip


async def _sets(user_id: str, training: Any) -> list[tuple[str, float, int]]:
    """最近 90 天记了重量和次数的每一组：(动作, 公斤, 次数)。读不到就是空的。"""
    try:
        logs = await training.workouts(user_id, date.today() - timedelta(days=90))
    except Exception:
        return []
    out = []
    for w in logs:  # workouts() 返回的是 StoredLog（编号、记录、保存时间），动作在里面那层（§226）
        for it in w.log.items:
            for st in it.performed() if it.done_sets else []:
                if st.weight_kg and st.reps:
                    out.append((it.exercise, float(st.weight_kg), int(st.reps)))
    return out


def _strength_text(sets: list[tuple[str, float, int]], k: int = 8) -> str:
    from ironm_agent.protools.strength import epley

    best: dict[str, tuple[float, float, int]] = {}
    for name, kg, reps in sets:
        if 1 <= reps <= 20:
            e = epley(kg, reps)
            if e > best.get(name, (0, 0, 0))[0]:
                best[name] = (e, kg, reps)
    rows = sorted(best.items(), key=lambda kv: -kv[1][0])[:k]
    return "\n".join(f"- {n}：{kg:g} kg × {r} 次（估最大约 {e:.0f} kg）" for n, (e, kg, r) in rows)


def _best_1rm(sets: list[tuple[str, float, int]]) -> dict[str, float]:
    """每个动作估的 1RM（只用 12 次以内的组，Epley：次数再多公式不准），代码把 %1RM、RPE 换成公斤用（§337 需求 9）。"""
    from ironm_agent.protools.strength import MAX_REPS, epley

    best: dict[str, float] = {}
    for name, kg, reps in sets:
        if 1 <= reps <= MAX_REPS:
            best[name] = max(best.get(name, 0.0), epley(kg, reps))
    return best


async def _mark_failed(store: Any, user_id: str, item_id: str, failed: bool) -> None:
    """在视频那条上记下出方案失败过（§332 需求 11）：刷新、重开页面也不再自动出，要他自己点。以前只记在页面内存里。"""
    try:
        text = await store.get(user_id, KIND, item_id)
        if isinstance(text, dict) and bool(text.get("plan_failed")) != failed:
            await store.put(user_id, KIND, item_id, {**text, "plan_failed": failed})
    except Exception as e:  # 记不下：最多是刷新后再自动出一次，不影响这次
        _log.warning("video plan mark failed: error_type=%s", type(e).__name__)


async def _run(
    user_id: str, job: dict[str, Any], llm: Any, sentences: list[Any], who: video_plan.Who, store: Any,
    frames: list[Any] | None = None, screen: list[Any] | None = None,
) -> None:  # fmt: skip
    def step(name: str) -> None:
        job["step"] = name

    try:
        out = await video_plan.generate(llm, sentences, who, step, frames, screen)
        if frames:  # 看过画面（读出了、没字、看图失败）：删图，再出方案不再看图
            await _keep_screen(store, user_id, job["id"], out.get("screen_lines") or [], out.get("screen") == "failed")
        out.pop("screen_lines", None)
        if out.get("status") == "failed":
            job.update(state="failed", error=out.get("reason") or "这次没整理出来，可以再生成一次")
            await _mark_failed(store, user_id, job["id"], True)
            _log.info("video plan failed: tries=%s", out.get("tries"))
            await notify(user_id, "video_plan", "视频方案没生成出来", job["error"], level="warn", link=PLANS_LINK)  # §235
            return
        out["created"] = datetime.now(UTC).isoformat(timespec="seconds")
        async with lock(user_id):
            _jobs.pop(user_id, None)
            if await store.get(user_id, KIND, job["id"]) is not None:  # 跑的时候视频文字过期删了：不再写回
                await store.put(user_id, PLAN_KIND, job["id"], {"id": job["id"], **out})
        _log.info("video plan done: status=%s tries=%s ms=%s adapted=%s",
                  out.get("status"), out.get("tries"), out.get("ms"), "adapted" in out)  # fmt: skip
        await notify(user_id, "video_plan", "视频方案生成好了", "原版和按你改过的都在，去看看要不要存", link=PLANS_LINK)
    except Exception as e:
        job.update(state="failed", error="这次没能调用你的模型，稍后再试")
        _log.warning("video plan error: error_type=%s", type(e).__name__)
        await _mark_failed(store, user_id, job["id"], True)
        await notify(user_id, "video_plan", "视频方案没生成出来", "这次没能调用你的模型，稍后再试", level="warn", link=PLANS_LINK)


async def _keep_screen(store: Any, user_id: str, item_id: str, lines: list[Any], failed: bool = False) -> None:
    """画面看过了：只留读出的字（再出方案不再看图、少调一次模型），删掉存的图。看图失败也删、记下 failed，不再白调。"""
    try:
        text = await store.get(user_id, KIND, item_id)
        await store.delete(user_id, FRAME_KIND, item_id)
        if isinstance(text, dict):
            await store.put(user_id, KIND, item_id, {**text, "screen": lines, "frames": "failed" if failed else "read"})
    except Exception as e:
        _log.warning("video screen keep failed: error_type=%s", type(e).__name__)


async def _frames_of(store: Any, user_id: str, text: dict[str, Any]) -> tuple[list[Any] | None, list[Any] | None]:
    """（还没读的画面, 读过的画面上的字）：读过的就不再看图。"""
    if isinstance(text.get("screen"), list):
        return None, list(text["screen"])
    got = await store.get(user_id, FRAME_KIND, text["id"])
    return (list(got.get("frames") or []) if isinstance(got, dict) else None), None


@router.post("/iron/api/video-text/{item_id}/plan")
async def start_plan(
    item_id: str,
    user_id: str = Depends(_verify()),
    store: Any = STORE,
    memory: Any = MEMORY,
    training: Any = TRAINING,
    pain: Any = PAIN,
) -> dict[str, Any]:
    async with lock(user_id):
        text = next((x for x in await _alive(store, user_id) if x["id"] == item_id), None)
        if text is None:
            raise HTTPException(404, "没有这条视频文字（可能过了 7 天删掉了）")
        if (job := _jobs.get(user_id)) and job.get("state") != "failed":
            raise HTTPException(429, "上一个还在生成，好了再来")
        from ironm_agent.web_more import need_llm

        llm = await need_llm(user_id)  # 用他自己的模型（§167），没填回 428
        who = await who_for(user_id, memory, training, pain)
        await store.delete(user_id, PLAN_KIND, item_id)  # 重新生成：旧的那份作废
        await _mark_failed(store, user_id, item_id, False)  # 他自己点了再出：清掉失败的记号
        frames, screen = await _frames_of(store, user_id, text)
        job = {"id": item_id, "state": "working", "step": "screen" if frames else "original"}
        _jobs[user_id] = job
    task = asyncio.create_task(jobs.tracked(
        user_id, "video_plan", _run(user_id, job, llm, list(text.get("sentences") or []), who, store, frames, screen), store))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"plan_job": plan_job_view(user_id)}


@router.get("/iron/api/video-text/{item_id}/plan")
async def get_plan(item_id: str, user_id: str = Depends(_verify()), store: Any = STORE) -> dict[str, Any]:
    if not any(x["id"] == item_id for x in await _alive(store, user_id)):
        raise HTTPException(404, "没有这条视频文字（可能过了 7 天删掉了）")
    got = await store.get(user_id, PLAN_KIND, item_id)
    if not got:
        raise HTTPException(404, "还没生成方案")
    return got  # type: ignore[no-any-return]


async def _plan_doc(store: Any, user_id: str, item_id: str) -> dict[str, Any]:
    if not any(x["id"] == item_id for x in await _alive(store, user_id)):
        raise HTTPException(404, "没有这条视频文字（可能过了 7 天删掉了）")
    got = await store.get(user_id, PLAN_KIND, item_id)
    if not got or not got.get("originals"):
        raise HTTPException(404, "还没生成方案")
    return got  # type: ignore[no-any-return]


class Which(BaseModel):
    model_config = ConfigDict(extra="forbid")

    which: int = 0  # 按原版第几套改（§337 需求 4）


async def _run_adapt(user_id: str, job: dict[str, Any], llm: Any, doc: dict[str, Any], which: int, who: video_plan.Who, store: Any) -> None:
    try:
        await video_plan.adapt_into(llm, doc, which, who)
        async with lock(user_id):  # 写回前再读一次：跑的时候存好了、删了（或过期了）就不写，免得留下删不掉的
            _jobs.pop(user_id, None)
            if await store.get(user_id, PLAN_KIND, job["id"]) is None:
                return
            await store.put(user_id, PLAN_KIND, job["id"], doc)
        _log.info("video plan readapted: tries=%s adapted=%s", doc.get("tries"), "adapted" in doc)
        await notify(user_id, "video_plan", "按你改的那份重出好了", "去看看要不要存", link=PLANS_LINK)
    except Exception as e:
        job.update(state="failed", error="这次没能调用你的模型，稍后再试")
        _log.warning("video plan readapt error: error_type=%s", type(e).__name__)


@router.post("/iron/api/video-text/{item_id}/plan/adapt")
async def readapt(
    item_id: str,
    body: Which,
    user_id: str = Depends(_verify()),
    store: Any = STORE,
    memory: Any = MEMORY,
    training: Any = TRAINING,
    pain: Any = PAIN,
) -> dict[str, Any]:
    """按他选的那套重出"按你改"（原版不动，只调一次改的那步）。只讲一套的，选完说的还是画面上的数也用这个重出（which 0）。"""
    async with lock(user_id):
        doc = await _plan_doc(store, user_id, item_id)
        if not 0 <= body.which < len(doc["originals"]):
            raise HTTPException(422, "选的那套不存在")
        if (job := _jobs.get(user_id)) and job.get("state") != "failed":
            raise HTTPException(429, "上一个还在生成，好了再来")
        from ironm_agent.web_more import need_llm

        llm = await need_llm(user_id)
        who = await who_for(user_id, memory, training, pain)
        job = {"id": item_id, "state": "working", "step": "adapt"}
        _jobs[user_id] = job
    task = asyncio.create_task(jobs.tracked(user_id, "video_plan", _run_adapt(user_id, job, llm, doc, body.which, who, store), store))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"plan_job": plan_job_view(user_id)}


class Revert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diff: str  # 哪一处改动换回原版（diffs 里的 id）


@router.post("/iron/api/video-text/{item_id}/plan/revert")
async def revert_one(
    item_id: str,
    body: Revert,
    user_id: str = Depends(_verify()),
    store: Any = STORE,
    memory: Any = MEMORY,
    training: Any = TRAINING,
    pain: Any = PAIN,
) -> dict[str, Any]:
    """"这项用原版"（§337 需求 7）：代码换回原版那项，再过一次计划检查；过不了（或那项动作库里没有）回 409 和原因，不换。"""
    async with lock(user_id):
        busy(user_id, item_id)
        doc = await _plan_doc(store, user_id, item_id)
        adapted = doc.get("adapted")
        if not adapted:
            raise HTTPException(404, "还没有按你改的那份")
        who = await who_for(user_id, memory, training, pain)
        raw = doc["originals"][int(doc.get("adapted_from") or 0)]["raw"]
        new, why = video_plan.revert(raw, adapted, body.diff, who)
        if new is None:
            raise HTTPException(409, why)
        doc["adapted"] = new
        await store.put(user_id, PLAN_KIND, item_id, doc)
    _log.info("video plan item reverted: diffs=%d", len(new.get("diffs") or []))
    return doc


class Pick(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conflict: int  # conflicts 里第几条
    use: str  # "said" 用说的，"screen" 用画面上写的


@router.post("/iron/api/video-text/{item_id}/plan/pick")
async def pick_value(item_id: str, body: Pick, user_id: str = Depends(_verify()), store: Any = STORE) -> dict[str, Any]:
    """说的和画面上写的不一样时他选哪个（§337 需求 10）：改原版那项，重排原版；按你改的那份标 adapt_stale，
    他点重出（POST .../plan/adapt）才跟着变。"""
    async with lock(user_id):
        busy(user_id, item_id)
        doc = await _plan_doc(store, user_id, item_id)
        try:
            why = video_plan.pick_value(doc, body.conflict, body.use)
        except Exception as e:  # 原版那项写坏了：不改
            _log.warning("video plan pick failed: error_type=%s", type(e).__name__)
            why = "这项改不了"
        if why:
            raise HTTPException(422, why)
        await store.put(user_id, PLAN_KIND, item_id, doc)
    return doc


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original: list[int] = []  # 存哪几份原版（讲了两套时可以都存）
    adapted: bool = False


def _marked(title: str, mark: str) -> str:
    return (mark + title)[:24]


def _adapted_with_reasons(a: dict[str, Any]) -> Any:
    """改版存进"我的方案"：每处改动的理由按原版编号对到那一天的那一项（§337 需求 8；以前按动作名对，名字不一致就丢了），
    写在备注最前面；放不下 80 字的截后面原来的备注。"""
    from ironm_agent.training import Plan

    p = Plan.model_validate(a["plan"])
    by_slot: dict[tuple[int, int], str] = {}
    for d in a.get("diffs") or []:
        why = str(d.get("why") or "").strip()
        for slot in d.get("slots") or [] if why else []:
            by_slot.setdefault((int(slot[0]), int(slot[1])), why)
    for s in p.sessions:
        for i, x in enumerate(s.items):
            if (reason := by_slot.get((s.day, i))) and "改：" not in x.note:
                x.note = video_plan._clip("；".join(y for y in ("改：" + reason, x.note) if y), video_plan.NOTE_MAX)
    return p


@router.post("/iron/api/video-text/{item_id}/plan/save")
async def save_plan(item_id: str, choice: Choice, user_id: str = Depends(_verify()), store: Any = STORE) -> dict[str, Any]:
    """存选中的进"我的方案"（都不选就是"都不要了"），然后删掉这段文字和结果。"""
    from ironm_agent.mine import (
        MOVE,
        PLAN,
        LimitError,
        MyMove,
        MyPlan,
        check_move,
        check_plan,
        check_room,
        load,
        new_id,
    )
    from ironm_agent.training import Plan

    async with lock(user_id):  # 存的时候后台不能在跑，也不和换回原版、选数同时改
        busy(user_id, item_id)
        got = await store.get(user_id, PLAN_KIND, item_id)
        if not got:
            raise HTTPException(404, "还没生成方案")
        originals = got.get("originals") or []
        if any(not 0 <= i < len(originals) for i in choice.original) or (choice.adapted and not got.get("adapted")):
            raise HTTPException(422, "选的方案不存在")
        plans: list[Plan] = []
        moves: list[MyMove] = []
        mine_moves = await load(store, user_id, MOVE)
        for i in dict.fromkeys(choice.original):
            o = originals[i]
            p = Plan.model_validate(o["plan"])
            p.title = _marked(p.title, "原版·")
            plans.append(p)
            for u in o.get("unknown") or []:
                if any(m.name == u["name"] for m in [*mine_moves, *moves]):
                    continue
                part = u.get("part") if u.get("part") in ("腿臀", "胸", "背", "肩", "手臂", "核心", "全身", "有氧", "拉伸放松") else "全身"
                gear = u.get("equipment") if u.get("equipment") in ("自重", "哑铃", "壶铃", "弹力带", "杠铃", "单杠", "器械", "泡沫轴") else "自重"
                mode = u.get("mode") if u.get("mode") in ("strength", "timed", "cardio") else "strength"
                moves.append(MyMove(id=new_id(), name=u["name"], part=part, equipment=[gear], mode=mode,
                                    note="从视频方案里加的（博主的叫法，动作库里没有）"))  # fmt: skip
        if choice.adapted:
            p = _adapted_with_reasons(got["adapted"])
            p.title = _marked(p.title, "按你·")
            plans.append(p)
        try:
            have = await load(store, user_id, PLAN)
            for _ in plans:
                check_room(have, PLAN, "")
                have.append(None)
            all_moves = list(mine_moves)
            for m in moves:
                check_move(m, all_moves)
                check_room(all_moves, MOVE, "")
                all_moves.append(m)
            for p in plans:
                check_plan(p, all_moves)
        except LimitError as e:
            raise HTTPException(409, str(e)) from None
        for m in moves:
            await store.put(user_id, MOVE, m.id, m.model_dump(mode="json"))
        saved = []
        for p in plans:
            mp = MyPlan(id=new_id(), plan=p, source="video")
            await store.put(user_id, PLAN, mp.id, mp.model_dump(mode="json"))
            saved.append({"id": mp.id, "title": p.title})
        await store.delete(user_id, PLAN_KIND, item_id)
        await store.delete(user_id, KIND, item_id)
        await store.delete(user_id, FRAME_KIND, item_id)
        _log.info("video plan chosen: plans=%d moves=%d", len(saved), len(moves))
        return {"saved": saved, "moves": [m.name for m in moves]}
