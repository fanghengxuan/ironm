"""专业工具的清单：名字、给模型看的说明与参数、哪些角色能用、怎么执行。

工具箱（tools.Toolbox）拿到 ToolContext 后，把本角色能用的工具交给模型；结果里带数字的结论各领一个
C 编号写进这一轮的计算结果，用到的动作库条目记为可以引用的依据。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any

from ironm_agent.body import joint_code
from ironm_agent.exercises import Equipment
from ironm_agent.facts import equipment as equipment_in
from ironm_agent.facts import gear_kg
from ironm_agent.gear import tiers_of
from ironm_agent.gear_words import kg_line, weights_in
from ironm_agent.kb import Entry
from ironm_agent.protools.movement import JOINT_NAMES, equipment_of, substitutes
from ironm_agent.protools.nutrition import ITEMS, Item, nutrition
from ironm_agent.protools.pain import SIGNS, SPINE, pain_check
from ironm_agent.protools.patterns import WINDOWS, training_patterns
from ironm_agent.protools.plan_check import check_plan
from ironm_agent.protools.result import Finding, Result
from ironm_agent.protools.strength import load_for, one_rep_max
from ironm_agent.protools.templates import GOALS, LEVELS, PLACES, plan_templates
from ironm_agent.protools.templates import catalog as plan_catalog
from ironm_agent.protools.trends import INDICATORS, MAX_DAYS, MIN_DAYS, series, trend
from ironm_agent.training import StoredPlan, WorkoutLog, parse_plan

_log = logging.getLogger("ironm_agent.protools")

type Loader[T] = Callable[[], Awaitable[T]]


@dataclass
class ToolContext:
    """这一轮工具要用到的这个人的情况（只读）。训练记录与计划在用到时才读。"""

    today: date
    goal: str | None = None
    weight_kg: float | None = None  # 最新体重（来自健康数据）
    kcal_target: float | None = None  # 每日热量目标（与数据页同一份计算）
    readings: Any = None  # metrics.Readings；趋势分析用
    injured: tuple[str, ...] = ()  # 有伤病的部位（关节编码 joint.knee、joint.lumbar……）
    sore: tuple[str, ...] = ()  # 其中这几天正疼的（§544）：换动作时压它的那几类整类不给
    equipment: frozenset[Equipment] | None = None  # None 表示不知道
    plan: Loader[StoredPlan | None] | None = None
    workouts: Callable[[date], Awaitable[list[WorkoutLog]]] | None = None
    age: int | None = None  # 选初步方案时分人群（§77）
    profile: Any = None  # metrics.Profile：和标准比时用身高、性别、目标（§84）
    found: tuple[Any, ...] | None = (
        None  # 这一轮算好的事实（§84，对话里已经算好；None 时工具自己算）
    )
    special: frozenset[str] = frozenset()  # 特殊人群（§95）：计划检查按硬规则查
    gear_kg: Mapping[str, float] = field(default_factory=dict)  # 家里的哑铃、壶铃、杠铃最重几公斤（§327）
    tiers: Mapping[str, Sequence[float]] = field(default_factory=dict)  # 家里有哪几档哑铃、壶铃（§521）
    _cache: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        today: date,
        *,
        goal: str | None,
        weight_kg: float | None,
        readings: Any,
        kcal_target: float | None = None,
        injured: Iterable[str],
        sore: Iterable[str] = (),
        equipment_said: Iterable[str] = (),
        equipment_items: Sequence[Any] | None = None,  # 器械与场地的记忆条目（读字段，§150）
        plan: Loader[StoredPlan | None] | None = None,
        workouts: Callable[[date], Awaitable[list[WorkoutLog]]] | None = None,
        age: int | None = None,
        profile: Any = None,
        found: Sequence[Any] | None = None,
        special: Iterable[str] = (),
    ) -> ToolContext:
        return cls(
            today,
            goal,
            weight_kg,
            kcal_target,
            readings,
            tuple(injured),
            tuple(sore),
            equipment_in(equipment_items)
            if equipment_items is not None
            else equipment_of(equipment_said),
            plan,
            workouts,
            age,
            profile,
            tuple(found) if found is not None else None,
            frozenset(special),
            gear_kg(equipment_items) if equipment_items is not None else weights_in("".join(equipment_said)),
            tiers_of(equipment_items).kg if equipment_items is not None else {},
        )

    async def stored_plan(self) -> StoredPlan | None:
        if "plan" not in self._cache:
            self._cache["plan"] = await self.plan() if self.plan else None
        result: StoredPlan | None = self._cache["plan"]
        return result


type Handler = Callable[[ToolContext, Mapping[str, Any]], Awaitable[Result]]


@dataclass(frozen=True)
class ProTool:
    name: str
    roles: frozenset[str]
    description: str
    parameters: dict[str, Any]
    handler: Handler

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _obj(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(required),
    }


def _num(args: Mapping[str, Any], key: str) -> float | None:
    v = args.get(key)
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def _int(args: Mapping[str, Any], key: str) -> int | None:
    v = _num(args, key)
    return round(v) if v is not None else None


# ---- 执行 -----------------------------------------------------------------------------------


async def _strength(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    weight, reps = _num(args, "weight_kg"), _int(args, "reps")
    target, rir = _int(args, "target_reps"), _int(args, "reps_in_reserve")
    if target is not None:
        return load_for(
            target, rir if rir is not None else 2, max_kg=_num(args, "max_kg"), weight=weight, reps=reps,
            step=_num(args, "step_kg") or 2.5, left=_int(args, "set_reserve"),
        )  # fmt: skip
    if weight is None or reps is None:
        return Result.note(
            "估算最大重量需要 weight_kg 和 reps；推重量需要 target_reps，再加 max_kg 或最近一组的 weight_kg 和 reps。"
        )
    return one_rep_max(weight, reps)


async def _check(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    plan, why = parse_plan(args.get("plan"))
    if plan is None:
        return Result.note(f"{why}，按 plan 的格式写好再检查。")
    stored = await ctx.stored_plan()
    level = str(args.get("level") or "")
    return check_plan(
        plan,
        current=stored.plan if stored else None,
        goal=ctx.goal,
        novice=level == "novice",
        injured=ctx.injured,
        equipment=ctx.equipment,
        available_days=_int(args, "available_days"),
        available_minutes=_int(args, "available_minutes"),
        special=ctx.special,
    )


async def _templates(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    days = _int(args, "days_per_week")
    name = str(args.get("name") or "").strip()
    if days is None and not name:  # 问"有多少计划、有哪些"：列出方案库（§83）
        return plan_catalog()
    if days is None or not 1 <= days <= 7:
        return Result.note("要写每周能练几天（days_per_week，1–7）。")
    level, goal, place = (str(args.get(k) or "") for k in ("level", "goal", "place"))
    goal = goal or str(ctx.goal or "")
    weekdays = [d for d in args.get("weekdays") or [] if isinstance(d, int) and 1 <= d <= 7]
    return _with_kg(ctx, plan_templates(
        level=level if level in LEVELS else None,  # type: ignore[arg-type]
        goal=goal if goal in GOALS else None,  # type: ignore[arg-type]
        days=days,
        minutes=_int(args, "minutes"),
        place=place if place in PLACES else None,  # type: ignore[arg-type]
        age=_int(args, "age") or ctx.age,
        equipment=ctx.equipment,
        injured=ctx.injured,
        weekdays=weekdays,
        name=str(args.get("name") or "").strip(),
        special=ctx.special,
        prefer=_names(args, "prefer"),
        avoid=_names(args, "avoid"),
        focus=_names(args, "focus"),
        done=await _done(ctx),
        week=_int(args, "week") or 1,
    ))


def _with_kg(ctx: ToolContext, result: Result) -> Result:
    """器材有重量的，把事实交给作答模型（§327）：够不够做由模型判断，代码不按重量拦。"""
    line = kg_line(ctx.gear_kg, ctx.tiers)
    if not line:
        return result
    note = f"他家里的{line}：哪个动作要的重量他够不着，就换成他做得动的（弹力带、自重或别的），或说清怎么用这个重量练。"
    return replace(result, notes=(*result.notes, note))


def _names(args: Mapping[str, Any], key: str) -> list[str]:
    raw = args.get(key)
    return [str(x).strip() for x in raw if str(x).strip()][:8] if isinstance(raw, list) else []


async def _done(ctx: ToolContext) -> list[str]:
    """最近 8 周练过哪些动作（§217：挑动作时接着用）；读不到当作没有。"""
    if ctx.workouts is None:
        return []
    try:
        logs = await ctx.workouts(ctx.today - timedelta(days=56))
    except Exception as e:
        _log.warning("workouts unavailable: error_type=%s", type(e).__name__)
        return []
    return list(dict.fromkeys(i.exercise for log in logs for i in log.items))


async def _cardio(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    from ironm_agent.protools.cardio import cardio

    return cardio(ctx.weight_kg, str(args.get("kind") or ""), weekly_kcal=_num(args, "weekly_kcal"),
                  session_kcal=_num(args, "session_kcal"), sessions=_int(args, "sessions"),
                  minutes=_num(args, "minutes"))  # fmt: skip


async def _lab_change(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    from ironm_agent.protools.lab_change import lab_change

    return lab_change(str(args.get("name") or ""), _num(args, "before"), _num(args, "after"), cv_i=_num(args, "cv_i"),
                      cv_a=_num(args, "cv_a"), cv_a_before=_num(args, "cv_a_before"),
                      cv_a_after=_num(args, "cv_a_after"), rcv=_num(args, "rcv"))  # fmt: skip


async def _diet_templates(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    """饮食方案库（§184）：不填 name 给目录，填了给那一份（有热量目标时按目标缩放份数）。"""
    from dataclasses import replace

    from ironm_agent.diet_compose import plan_avoided
    from ironm_agent.diet_library import by_id, diet_templates, named

    name = str(args.get("name") or "").strip()
    got = diet_templates(name, ctx.kcal_target)
    avoid = [str(x) for x in args.get("avoid") or () if str(x).strip()][:12]
    plan = (by_id(name) or named(name)) if name and avoid else None
    if plan is not None and (bad := plan_avoided(plan, avoid)):  # 先告诉它哪几顿他不吃，别照着写（§394）
        warn = (f"这份里有他不吃的：{bad}。不能照搬推荐，回答里也别写这几顿；他要的是一整天的吃法才用 compose_diet_plan "
                "把这几顿换掉出卡片，只问某一顿吃什么就挑他能吃的直接说（§395）")
        return replace(got, notes=(warn, *got.notes))
    return got


async def _chain_menu(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    """连锁店菜单库（§214）：查官方数据，几样的合计由系统算。"""
    from ironm_agent.protools.chain_menu import chain_menu

    raw = args.get("pick")
    pick = [str(x) for x in raw if str(x).strip()] if isinstance(raw, list) else []
    return chain_menu(str(args.get("query") or ""), pick)


def _sources(refs: Iterable[str]) -> str:
    """资料编号 → "名称（机构 年份）"，追问依据时讲得出来。"""
    from ironm_agent.kb import default_kb

    kb = default_kb()
    names = [
        f"{e.title}（{e.publisher.split('（')[0]} {e.year}）" for r in refs if (e := kb.get(r))
    ]
    return "；".join(names)


def _standard(ctx: ToolContext, indicator: str) -> str:
    """趋势工具带上和标准比的一句（§84）。"""
    from ironm_agent.insights import compare

    if ctx.readings is None or ctx.profile is None:
        return ""
    key = {"sleep_hours": "sleep", "systolic": "blood_pressure", "diastolic": "blood_pressure"}.get(
        indicator, indicator
    )
    got = next((r for r in compare(ctx.readings, ctx.profile, ctx.today) if r.key == key), None)
    return f"和标准比：{got.standard}（{_sources(got.refs)}）" if got is not None else ""


async def _explain(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    """综合解读（§84）：各指标和自己比、和标准比；同期发生的事；每条带出处。只给事实，不贴标签（§182）。"""
    from ironm_agent.insights import CONTEXT, compare, observations

    if ctx.readings is None or ctx.profile is None:
        return Result.note("这次读不到健康数据，不能解读，也不能推测为正常。")
    found = ctx.found
    if found is None:
        logs = await ctx.workouts(ctx.today - timedelta(days=28)) if ctx.workouts else []
        found = tuple(observations(ctx.readings, ctx.profile, ctx.today, logs=logs))
    readings = compare(ctx.readings, ctx.profile, ctx.today)
    if not readings and not found:
        return Result.note(
            "还没有心率、睡眠、步数、体重、血压的记录，不能解读；可以连上手表或每天记一次体重。"
        )
    findings = [
        Finding(f"{r.name}（两种比较）", r.line(),
                "和自己比：最近 7 天和之前几周（或本人基线）的平均；和标准比：按年龄、性别的成年人标准",
                "他的健康数据", _sources(r.refs))
        for r in readings
    ]  # fmt: skip
    findings += [
        Finding(f"同期：{s.name}", s.line(), "代码按记录数的，只是同时发生、可能有关，不说成因果",
                s.data, _sources(s.refs))
        for s in found if s.kind in CONTEXT
    ]  # fmt: skip
    notes = [s.line() for s in found if s.kind == "thin"]
    notes.append(
        "回答时：先说数（和他自己比、和标准比），同期发生的事只说可能有关；好不好、要不要调由你看这些数判断。"
    )
    return Result(tuple(findings), tuple(notes))


async def _patterns(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    if ctx.workouts is None:
        return Result.note("这次读不到训练记录。")
    days = _int(args, "days") or 28
    logs = await ctx.workouts(ctx.today - timedelta(days=max(WINDOWS) - 1))
    stored = await ctx.stored_plan()
    return training_patterns(
        logs, ctx.today, days=days, plan=stored.plan if stored else None,
        plan_since=stored.since if stored else None,
    )  # fmt: skip


async def _substitutes(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    name = str(args.get("exercise") or "").strip()
    if not name:
        return Result.note("要写明替代哪个动作。")
    extra = [
        c for x in args.get("avoid_parts") or [] if isinstance(x, str) and (c := joint_code(x))
    ]
    now = [c for x in args.get("sore_parts") or [] if isinstance(x, str) and (c := joint_code(x))]
    direction = str(args.get("direction") or "any")
    return _with_kg(ctx, substitutes(
        name,
        equipment=ctx.equipment,
        injured=tuple(dict.fromkeys([*ctx.injured, *extra])),
        sore=tuple(dict.fromkeys([*ctx.sore, *now])),
        direction=direction if direction in ("easier", "similar", "harder", "any") else "any",  # type: ignore[arg-type]
    ))


async def _nutrition(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    said = _num(args, "weight_kg")
    weight, source = (
        (said, "这句话里说的体重") if said is not None else (ctx.weight_kg, "最新的体重记录")
    )
    raw = args.get("items") or ["protein"]
    items: list[Item] = [x for x in ITEMS if x in raw]
    return nutrition(
        weight,
        goal=ctx.goal,
        items=items or ["protein"],
        training_minutes=_int(args, "training_minutes"),
        weight_source=source if weight is not None else "",
        kcal_target=ctx.kcal_target,
    )


async def _pain(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    signs = [str(x) for x in args.get("signs") or [] if isinstance(x, str)]
    return pain_check(_int(args, "score"), signs, part=str(args.get("part") or ""))


async def _trend(ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    indicator = str(args.get("indicator") or "")
    if ctx.readings is None:
        return Result.note("这次没读到健康数据。")
    days = _int(args, "days") or 28
    got = trend(series(ctx.readings, indicator), ctx.today, indicator=indicator, days=days)
    std = _standard(ctx, indicator)
    return Result(got.findings, (*got.notes, std) if std else got.notes, got.entries, got.problems)


# ---- 清单 -----------------------------------------------------------------------------------

_PLAN_ITEM = _obj(
    {
        "exercise": {"type": "string"},
        "sets": {"type": "integer"},
        "reps": {"type": "string"},
        "load": {"type": "string"},
        "note": {"type": "string"},
    },
    ("exercise", "sets", "reps"),
)
_PLAN = _obj(
    {
        "title": {"type": "string"},
        "goal": {"type": "string"},
        "days_per_week": {"type": "integer"},
        "sessions": {
            "type": "array",
            "items": _obj(
                {
                    "day": {"type": "integer", "description": "1 = 周一 … 7 = 周日"},
                    "name": {"type": "string"},
                    "minutes": {"type": "integer"},
                    "items": {"type": "array", "items": _PLAN_ITEM},
                },
                ("day", "name", "items"),
            ),
        },
    },
    ("title", "days_per_week", "sessions"),
)

TOOLS: dict[str, ProTool] = {
    t.name: t
    for t in (
        ProTool(
            "estimate_strength",
            frozenset({"trainer", "general"}),
            "力量计算：给 weight_kg 和 reps 估算最大重量（1RM）；给 target_reps、reps_in_reserve（还剩几次）"
            "和 max_kg（或最近一组的 weight_kg、reps）推出这组该用多重。数字用户说过才能填，不要自己编。",
            _obj(
                {
                    "weight_kg": {"type": "number", "description": "一组用的重量（公斤）"},
                    "reps": {"type": "integer", "description": "这组做了几次"},
                    "target_reps": {"type": "integer", "description": "想做几次"},
                    "reps_in_reserve": {
                        "type": "integer",
                        "description": "做完还剩几次（0–4），默认 2",
                    },
                    "set_reserve": {
                        "type": "integer",
                        "description": "最近那组做完还剩几次（感受 8 分约剩 2 次）；不知道不填，按和 reps_in_reserve 一样算",
                    },
                    "max_kg": {"type": "number", "description": "已知的最大重量"},
                    "step_kg": {
                        "type": "number",
                        "description": "重量最小档位，杠铃 2.5，哑铃常见 1 或 2",
                    },
                }
            ),
            _strength,
        ),
        ProTool(
            "check_plan",
            frozenset({"trainer", "general"}),
            "检查一份训练计划：各肌群每周组数与练几次、新手的天数与组数、同一肌群是否连续两天、"
            "伤病部位的动作、器械是否齐、每次时长，以及和当前计划相比改了什么。他让检查他自己的计划时用；交计划时系统会自己检查。",
            _obj(
                {
                    "plan": _PLAN,
                    "level": {"type": "string", "enum": ["novice", "experienced", "unknown"]},
                    "available_days": {
                        "type": "integer",
                        "description": "他每周能练几天（他说过才填）",
                    },
                    "available_minutes": {
                        "type": "integer",
                        "description": "每次能练多少分钟（他说过才填）",
                    },
                },
                ("plan",),
            ),
            _check,
        ),
        ProTool(
            "plan_templates",
            frozenset({"trainer", "general"}),
            "选初步方案：没点名时第一份是按他的情况一步步算出来的（分化结构、每周组数、挑动作、次数、8 周的阶段，"
            "每一步都写了为什么），第二份是方案库里最合适的一份；都按他有的器械和伤病排好了具体动作和周几，"
            "给出能直接改的计划草稿。他说过喜欢、不想做的动作和想重点练的部位，填进 prefer、avoid、focus。"
            "排新计划时先调它，再照这个人改；他的器械、伤病、年龄系统已经知道，他这几轮说的新条件填进参数。"
            "他点名要某个博主或某套计划时，把他说的名字填进 name。"
            "问有多少训练计划、有哪些计划时，什么都不填，返回方案库的全部方案。",
            _obj(
                {
                    "level": {
                        "type": "string",
                        "enum": list(LEVELS),
                        "description": "none 零基础、lt6m 不到 6 个月、6m-2y 6 个月到 2 年、2y+ 2 年以上",
                    },
                    "goal": {"type": "string", "enum": list(GOALS)},
                    "days_per_week": {"type": "integer", "minimum": 1, "maximum": 7},
                    "minutes": {"type": "integer", "description": "每次能练几分钟（他说过才填）"},
                    "place": {"type": "string", "enum": list(PLACES)},
                    "age": {"type": "integer", "description": "年龄（档案里没有、他说过才填）"},
                    "weekdays": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1, "maximum": 7},
                        "description": "他能练的周几，1 是周一（他说过才填）",
                    },
                    "name": {
                        "type": "string",
                        "description": "他点名要的博主或计划名（如“谭成义”），没点名不填",
                    },
                    "prefer": {"type": "array", "items": {"type": "string"},
                               "description": "他说过喜欢的动作名（他说过才填）"},
                    "avoid": {"type": "array", "items": {"type": "string"},
                              "description": "他说过不想做的动作名（他说过才填）"},
                    "focus": {"type": "array", "items": {"type": "string", "enum": ["胸", "背", "股四头肌", "臀", "肩"]},
                              "description": "他说了想重点练的部位（他说过才填）"},
                    "week": {"type": "integer", "minimum": 1, "maximum": 8,
                             "description": "现在是 8 周周期的第几周；新排的不填（第 1 周）"},
                },
            ),
            _templates,
        ),
        ProTool(
            "training_patterns",
            frozenset({"trainer", "recovery", "general"}),
            "汇总这个人最近 14、28 或 56 天的训练：次数、每周平均、常在周几、每次时长、感受、按计划的完成率、"
            "常练和常跳过的动作。记录太少时会说明数据不足。",
            _obj({"days": {"type": "integer", "enum": list(WINDOWS)}}),
            _patterns,
        ),
        ProTool(
            "find_substitutes",
            frozenset({"trainer", "recovery", "general"}),
            "在动作库里找替代动作：按同一动作模式、他有的器械、有伤病的部位，找更容易、相近或更难的动作，并写明为什么。"
            "他的伤病和器械系统已经知道；这句话里新说到的：正疼的放 sore_parts（这个部位先停，整类不给），"
            "旧伤、只在做某个动作时轻微疼的放 avoid_parts。",
            _obj(
                {
                    "exercise": {"type": "string", "description": "要替代的动作名"},
                    "direction": {"type": "string", "enum": ["easier", "similar", "harder", "any"]},
                    "avoid_parts": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": list(JOINT_NAMES),
                        },
                    },
                    "sore_parts": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(JOINT_NAMES)},
                        "description": "正疼的部位：这两天正疼、走路下楼都疼、刚扭伤",
                    },
                },
                ("exercise",),
            ),
            _substitutes,
        ),
        ProTool(
            "nutrition_calc",
            frozenset({"nutrition", "general"}),
            "营养计算（按他的体重）：protein 每天与每餐蛋白质、carbs 按训练量的碳水（需要 training_minutes）、"
            "creatine 肌酸、caffeine 咖啡因、beta_alanine β-丙氨酸、hydration 运动前补水。热量目标在档案的指标计算里。",
            _obj(
                {
                    "items": {"type": "array", "items": {"type": "string", "enum": list(ITEMS)}},
                    "training_minutes": {
                        "type": "integer",
                        "description": "每天大概练几分钟（他说过才填）",
                    },
                    "weight_kg": {"type": "number", "description": "只在他这句话里说了体重时填"},
                }
            ),
            _nutrition,
        ),
        ProTool(
            "cardio_calc",
            frozenset({"trainer", "general"}),
            "有氧按热量算时长（§193）：kind 选快走 walk、慢跑 jog、骑行 bike、椭圆机 elliptical、划船机 row、跳绳 rope，"
            "写每周想多消耗多少千卡 weekly_kcal（配每周几次 sessions）或每次多少 session_kcal，按代谢当量 × 他的体重算每次、"
            "每周练多久；写 minutes 就反过来算一次多消耗多少。选哪种由你按他的伤病、器械、喜好定；他没指定哪种时快走、慢跑、骑行各调一次，各说要练多久，数照这里交回的说（§402 B15）。力量训练不按动作凑热量。",
            _obj(
                {
                    "kind": {"type": "string", "enum": ["walk", "jog", "bike", "elliptical", "row", "rope"]},
                    "weekly_kcal": {"type": "number", "description": "每周想靠有氧多消耗多少千卡"},
                    "session_kcal": {"type": "number", "description": "每次多消耗多少千卡"},
                    "sessions": {"type": "integer", "description": "每周几次，1–7"},
                    "minutes": {"type": "number", "description": "反过来算：练多少分钟"},
                },
                ("kind",),
            ),
            _cardio,
        ),
        ProTool(
            "lab_change",
            frozenset({"recovery", "general"}),
            "两次化验比较（§271）：算这次比上次变了多少，再和两次测量的参考变化量（正常波动）比，说没超过还是超过了。"
            "波动参数从他给的规程、报告里取：个体内波动 cv_i、检测误差 cv_a（两次方法不同时分别写 cv_a_before、cv_a_after），"
            "或者写好的参考变化量 rcv（都是百分数）；没有就不填：血糖、血脂、肝肾功能、血常规、甲功、电解质、CRP 等常见指标按 name 用内置的个体内波动算，别的只算变了多少。只算幅度，变化来源由你按采样条件、方法、用药、病程的证据判断。",
            _obj(
                {
                    "name": {"type": "string", "description": "指标名，如 肌酐"},
                    "before": {"type": "number", "description": "上次的读数"},
                    "after": {"type": "number", "description": "这次的读数"},
                    "cv_i": {"type": "number", "description": "个体内波动 CVI，百分数"},
                    "cv_a": {"type": "number", "description": "检测误差 CVA，百分数（两次同一方法）"},
                    "cv_a_before": {"type": "number", "description": "上次那种方法的检测误差，百分数"},
                    "cv_a_after": {"type": "number", "description": "这次那种方法的检测误差，百分数"},
                    "rcv": {"type": "number", "description": "规程或报告里写好的双侧参考变化量，百分数"},
                },
                ("before", "after"),
            ),
            _lab_change,
        ),
        ProTool(
            "diet_templates",
            frozenset({"nutrition", "general"}),
            "饮食方案库：每份是一整天怎么吃（均衡家常、减脂高蛋白、外卖食堂、增肌、地中海、控血压、控糖、蛋奶素、"
            "60 岁以上、限时进食等），写明适合谁、谁要先问医生、热量和三大营养素怎么定、吃法要点、工作日和周末各四顿。"
            "要给他排饮食、他问有哪些饮食方案时先调它：什么都不填给目录；name 填方案编号或名字给那一份的内容，"
            "按他的热量目标算好每顿几份。推荐时说清参考的是哪一份；他要换就用 propose_diet_plan 出卡片，他确认才换（§190）。",
            _obj({"name": {"type": "string", "description": "方案编号或名字，如“地中海”“控糖”；要目录时不填"},
                  "avoid": {"type": "array", "items": {"type": "string"},
                            "description": "他说过、记忆里有的不吃、过敏、吃了不舒服的，如 [\"猪肉\", \"奶\"]；系统标出这份哪几顿有"}}),
            _diet_templates,
        ),
        ProTool(
            "chain_menu",
            frozenset({"nutrition", "general"}),
            "连锁店菜单库（现在有麦当劳，数来自品牌官网的营养计算器）：他问在这类连锁店吃什么、点什么、某样多少热量时先调它。"
            "单品的热量和蛋白质只用它返回的数，不凭印象说；要推荐一顿的搭配时，把选好的几样写进 pick，"
            "每样的数和合计都由它算，回答里的总数照它给的写、不自己加。库里没有的品牌或餐品，如实说没有官方数据。"
            "这里只查和算，不替他记；他说已经吃了才用 log_meal 记。",
            _obj(
                {
                    "query": {"type": "string", "description": "餐品名或类别（板烧、汉堡、薯条、饮品）；不写给有哪些品牌和类别"},
                    "pick": {"type": "array", "items": {"type": "string"},
                             "description": "选好的几样，写名字，带份量和个数（如 板烧鸡腿堡、中薯条、2 个麦乐鸡）；给了就返回每样的数和合计"},
                }
            ),
            _chain_menu,
        ),
        ProTool(
            "pain_check",
            frozenset({"recovery", "general"}),
            "疼痛判断：按疼痛分数（0–10）和就医信号，给出可以继续、减量改动作，还是停下就医。他没说分数时不要填 score。"
            "腰背疼有单独的急症信号，part 要写明是腰还是背。",
            _obj(
                {
                    "score": {"type": "integer", "description": "疼痛分数 0–10（他说过才填）"},
                    "signs": {"type": "array", "items": {"type": "string", "enum": list(SIGNS)},
                              "description": "他说到的就医信号；腰背疼：" + "、".join(f"{k} {SIGNS[k]}" for k in SPINE)},
                    "part": {"type": "string", "description": "哪里疼"},
                }
            ),
            _pain,
        ),
        ProTool(
            "explain_trends",
            frozenset({"trainer", "nutrition", "recovery", "general"}),
            "综合解读他的指标：每项和他自己比、和标准比（静息心率、心率变异性、睡眠、步数、血压、体重），"
            "同期发生的事（练的次数、生病、出差），每条带出处；只给数和差、不下结论，怎么看由你判断。"
            '问"我最近怎么样、这些数说明什么、为什么这样调"时用。',
            _obj({}),
            _explain,
        ),
        ProTool(
            "trend_analysis",
            frozenset({"trainer", "nutrition", "recovery", "general"}),
            "按指定的指标和时间范围分析趋势：平均、最高最低、头尾一周的平均、每周变化、变化是否超过日常波动。"
            "按用户问的范围填 days（这周 7、这个月 30、两个月 60、三个月 90、半年 180）。",
            _obj(
                {
                    "indicator": {"type": "string", "enum": list(INDICATORS)},
                    "days": {"type": "integer", "minimum": MIN_DAYS, "maximum": MAX_DAYS},
                },
                ("indicator",),
            ),
            _trend,
        ),
    )
}


def tools_for(role: str) -> list[ProTool]:
    return [t for t in TOOLS.values() if role in t.roles]


def allowed(role: str, name: str) -> bool:
    tool = TOOLS.get(name)
    return tool is not None and role in tool.roles


# 工具结果的编号段：同一层的几位角色同时作答、各自编号，整合时合在一起，所以每个角色用自己的一段，
# 不会撞号；档案里的计算结果用 C0 起的前十几个号（编号最多两位）
CALC_RANGES: dict[str, tuple[int, int]] = {
    "trainer": (20, 51), "nutrition": (52, 67), "recovery": (68, 99), "general": (20, 99),
}  # fmt: skip


def render(
    result: Result,
    *,
    role: str,
    calcs: MutableMapping[str, str],
    entries: MutableMapping[str, Entry],
    library: Mapping[str, Entry],
) -> str:
    """把结果写给模型：带数字的结论各领一个 C 编号（记进这一轮的计算结果，回答引用时核对）。"""
    lines = []
    low, high = CALC_RANGES.get(role, (20, 99))
    free = (n for n in range(low, high + 1) if f"C{n}" not in calcs)
    for f in result.findings:
        n = next(free, None)
        if n is None:  # 这一段的编号用完了：照样给模型看，但不能引用
            lines.append(f"- {f.detail()}")
            continue
        calcs[f"C{n}"] = f.detail()
        lines.append(f"[C{n}] {f.detail()}")
    for ref in result.entries:
        if ref in library:
            entries[ref] = library[ref]
    lines += list(result.notes)
    return "\n".join(lines) or "没有结果。"


async def run(name: str, ctx: ToolContext, args: Mapping[str, Any]) -> Result:
    tool = TOOLS[name]
    try:
        return await tool.handler(ctx, args)
    except Exception as e:  # 工具出错不影响作答：如实告诉模型
        _log.warning("pro tool failed: tool=%s error_type=%s", name, type(e).__name__)
        return Result.note("这次计算没有成功，请不用这个工具作答。")


__all__ = [
    "CALC_RANGES",
    "TOOLS",
    "ProTool",
    "ToolContext",
    "allowed",
    "render",
    "run",
    "tools_for",
]
