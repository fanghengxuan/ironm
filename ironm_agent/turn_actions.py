"""一轮里的动作工具（spec §483 第 1 步，从 plugin.py 搬来）：改计划、排新计划、记训练、记一餐这 15 个，和它们出预览用的方法。

每个动作校验、套用、检查、存成预览，结果当场交还给管家；这里不决定给不给他看，也不作废这一轮的卡片（那是 plugin.py 的事）。
"""

from __future__ import annotations

import logging
import re
from collections.abc import (
    Awaitable,
    Callable,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from ironm_agent.actions import (
    ADJUST_TODAY,
    COMPOSE_DIET,
    DIET_PLAN,
    DROP_CARD,
    KCAL_CHANGE,
    LOG_BODY,
    LOG_MEAL,
    LOG_WORKOUT,
    NEW_PLAN,
    PLAN_EDIT,
    RECORD_STATE,
    REMEMBER,
    SAVE_GEAR,
    SET_GOAL,
    TEMP_CHANGE,
    Desk,
    Handler,
    Outcome,
)
from ironm_agent.casefile import Snapshot
from ironm_agent.chains import branded
from ironm_agent.checks import plain
from ironm_agent.constraints import Context, annotate_plan
from ironm_agent.memory import (
    COACH,
    USER,
    user_lines,
)
from ironm_agent.memory_extract import (
    _WHEN,
)
from ironm_agent.options import option_lines
from ironm_agent.plan_ops import (
    NO_RATIO,
    SCOPE_HINT,
    Conflict,
    Op,
    apply,
    blocked_days,
    describe,
    fit_time,
    meant,
    no_ratio,
    parse_ops,
    scope_hint,
)
from ironm_agent.protools.plan_check import check_plan, same_training
from ironm_agent.protools.registry import ToolContext
from ironm_agent.render import (
    diet_card,
    gear_card,
    goal_card,
    kcal_card,
    log_card,
    plan_card,
    receipt_card,
    temp_card,
)
from ironm_agent.special import is_special
from ironm_agent.training import (
    DRAFT_HOURS,
    Plan,
    TrainingStore,
    log_content,
    parse_log,
    parse_plan,
    plan_content,
    schedule_line,
    trusted_log,
    weekday_name,
)

if TYPE_CHECKING:
    from ironm_agent.plugin import IronMAgent

_log = logging.getLogger("ironm_agent.run")
CONFLICT_ASK = (
    "我没法确定你想怎么改。请分开说：先说一条，确认后再说下一条。"  # 改计划的要求互相矛盾时（§45）
)
REVIEW_ASK = "按这周的复盘调整训练计划"  # 每周复盘一键生成调整方案时的问法（spec [2026-10-23] §18）
REVIEW_MAX_DAYS = 2  # 按复盘调整每次最多改几天
SCOPES = ("once", "always", "unclear")  # 改计划只改这次、以后都这样、没说清（§114）
_ONE_CHAR_FOODS = set("面粥饭蛋奶虾鱼肉菜汤饼包粉茶果瓜豆")
_AMOUNT = re.compile(r"[\d一二两三四五六七八九十半几]+\s*(?:碗|个|份|杯|片|块|根|盒|包|勺|盘|串|只|条|瓶|克|g|毫升|ml)")


def said_food(name: str, said: str) -> bool:
    """这样吃的在他话里对得上（§412）：整个名字在里面，或者有连着两个字一样（"白米饭"对"米饭"、"牛肉面"对"一碗牛肉面"），
    或者是"蛋、面、饭"这类一个字就是一样吃的。"""
    a = _AMOUNT.sub("", name).replace(" ", "")
    b = said.replace(" ", "")
    if not a or a in b:
        return True
    if any(a[i:i + 2] in b for i in range(len(a) - 1)):
        return True
    return any(c in _ONE_CHAR_FOODS and c in b for c in a)


STATE_FIELDS = (
    "sick",
    "sick_level",
    "better",
    "tired",
    "sleep",
    "minutes",
    "good",
    "pain",
)  # 今天的状态（§114、§122）
BODY_KINDS = (
    "weight",
    "body_fat",
    "waist",
    "hip",
    "chest",
    "arm",
    "thigh",
    "resting_hr",
    "systolic",
    "diastolic",
)  # 对话里能记的读数（§196 加了四项围度）
MEAL_KINDS = ("早餐", "午餐", "晚餐", "加餐", "夜宵", "练前", "练后")
MAX_FOODS = 12  # 一餐最多几样（同饮食页）
_NOT_GOAL = re.compile(r"(?:不想|不再|不要|不是|别|不用|不打算|放弃)[^，。！？,.!?\n]{0,4}$|不$")
_NOT_AFTER = re.compile(r"^[^，。！？,.!?\n]{0,3}(?:不想|不要|不练|不干|不搞|算了|放弃)")


def _said_goal(kind: str, text: str) -> bool:
    """他说了这个目标方向（"不想再继续减脂""我不减脂了""减脂我不想了"里的减脂不算）。"""
    return any(
        not _NOT_GOAL.search(text[max(0, m.start() - 8) : m.start()])
        and not _NOT_AFTER.search(text[m.end() : m.end() + 8])
        for m in _GOAL_WORDS[kind].finditer(text)
    )


# 目标方向的说法（§151：交的类型要和他这句话对得上）
_GOAL_WORDS: dict[str, re.Pattern[str]] = {
    "fat_loss": re.compile(r"减脂|减肥|减重|瘦|掉秤|降体脂|刷脂|减到|降到"),
    "muscle": re.compile(r"增肌|长肌肉|练大|增重|变壮|围度|增到|长到"),
    "strength": re.compile(r"力量|增力|变强|大重量|极限|1RM", re.I),
    "endurance": re.compile(r"耐力|马拉松|跑得更久|长跑|有氧能力|体能"),
    "health": re.compile(r"健康|身体好|保持|维持"),
}


def _in_jin(raw: str, unit: Any, text: str) -> bool | None:
    """体重他说的是不是斤：原话里这个数后面跟着"斤"或"公斤"按原话；否则看单位参数；没写单位时，
    原话只出现"斤"（含"一百四十斤"这类中文数字）算斤、只出现"公斤"或都没有算公斤，两样都有说不清（None）。"""
    after = re.search(r"(?<![\d.])" + re.escape(raw) + r"\s*(公斤|斤)", text)  # "170 斤"里的"70"不算（复核 11-03）
    if after:
        return after.group(1) == "斤"
    if unit in ("斤", "公斤"):
        return bool(unit == "斤")
    jin, kg = re.search(r"(?<!公)斤", text) is not None, "公斤" in text
    if jin and kg:
        return None
    return jin


def _diet_blocked(ctx: Any, snapshot: Snapshot | None, today: date) -> Outcome | None:
    """孕期、糖尿病（档案里记了的）、未成年：不直接换饮食计划，退回让管家建议先问医生（§190、§192）。"""
    if ctx.risks & {"pregnancy", "diabetes"}:
        return Outcome(False, "他记着孕期或糖尿病：不直接换饮食计划，不出卡片；建议他先问医生或营养师。", "special")
    age = snapshot.profile.age(today) if snapshot is not None else None
    if age is not None and age < 18:
        return Outcome(False, "他还没成年：不直接换饮食计划，不出卡片；建议在家长和医生的指导下吃。", "special")
    return None


KCAL_COOLDOWN_DAYS = 14  # 对话里调热量：这么多天内调过先提醒（§334 需求 6，同每日复查的 14 天）


def _unknown_moves(names: Any) -> str:
    """交上来的动作名里动作库没有的（§328 需求 6）：照写不拦，只在工具结果里告诉它最接近的是哪几个，不为这个多调一次模型。"""
    from ironm_agent.protools.movement import unknown_note

    note = unknown_note(names)
    return f"（动作库里没有、照写了的动作名：{note}。是同一个动作，以后用动作库里的名字。）" if note else ""


def _metric_value(snapshot: Snapshot | None, key: str) -> float | None:
    """档案里算好的一个指标的值（算不出来是 None）。"""
    m = next((x for x in snapshot.metrics if x.key == key), None) if snapshot is not None else None
    return float(m.value) if m is not None and m.value is not None else None


# 还没确认的卡片（§316）：每种带上改它的工具；名字和工具都是代码定的
CARD_TOOLS: dict[str, tuple[str, ...]] = {
    "plan": (PLAN_EDIT,), "log": (LOG_WORKOUT,), "goal": (SET_GOAL,), "temp": (TEMP_CHANGE,),
    "diet": (DIET_PLAN, COMPOSE_DIET), "kcal": (KCAL_CHANGE,), "gear": (SAVE_GEAR,),
}
CARD_NAMES = {"plan": "计划预览", "log": "训练记录", "goal": "改目标", "temp": "临时调整", "diet": "换饮食方案",
              "kcal": "调热量", "gear": "改器材"}


def _weight_kg(snapshot: Snapshot) -> float | None:
    w = snapshot.readings.weight
    return max(w, key=lambda p: p[0])[1] if w else None


def _body_diet(snapshot: Snapshot | None, today: date, protein: float | None) -> tuple[dict[str, str], float | None, float | None]:
    """出饮食方案时按会持续的身体情况：要避开的食物类别 → 原因；蛋白质目标和上限（克，肾负担时，§269）。"""
    from ironm_agent.body_limits import diet_avoid, protein_per_kg, states_of

    if snapshot is None:
        return {}, protein, None
    states = states_of(snapshot.readings, today)
    body = dict(diet_avoid(states))
    per = protein_per_kg(states)
    kg = _weight_kg(snapshot)
    if per and kg:
        return body, round(per[0] * kg), round(per[1] * kg)
    return body, protein, None


def _library_against_body(p: Any, snapshot: Snapshot, today: date) -> str:
    """方案库里这份方案和他的身体情况冲突的地方（哪顿有要避开的东西、蛋白质超上限）；没有时为空。"""
    from ironm_agent.diet_compose import avoided, resolve

    body, _, cap = _body_diet(snapshot, today, None)
    hits = []
    for meals in p.days.values():
        for kind, slot in meals.items():
            d = resolve(f"{slot.type}:{slot.id}")
            if d is not None and (got := avoided(d, list(body))):
                hits.append(f"{kind}（{d.name}）有{'、'.join(got)}的东西（{'；'.join(body[g] for g in got)}）")
    if cap and p.macros.protein and re.search(r"(\d+(?:\.\d+)?)\s*[–-]?\s*\d*(?:\.\d+)?\s*克/公斤", p.macros.protein):
        top = max(float(x) for x in re.findall(r"\d+(?:\.\d+)?", p.macros.protein.split("克/公斤")[0]))
        kg = _weight_kg(snapshot)
        if kg and top * kg > cap:
            hits.append(f"蛋白质按每公斤 {top:g} 克配，超过他的上限（肾功能偏低〔K127〕）")
    return "；".join(dict.fromkeys(hits))


def _library_against_avoid(p: Any, avoid: Sequence[str]) -> str:
    """方案库里这份方案哪顿有他不吃的（§305）；没有时为空。"""
    from ironm_agent.diet_compose import plan_avoided

    return plan_avoided(p, avoid)


MEMORY_CAP = 8  # 一轮最多交几条记忆（和后台提取一轮最多落几条一样，§145）
_WEEKDAY = re.compile(r"(?:周|星期|礼拜)[一二三四五六日天]")


def _no_day(problem: str) -> str:
    """去掉星期几再比较：挪了天的同一个老问题不算新问题。"""
    return _WEEKDAY.sub("", problem)


@dataclass
class ActionCtx:
    """一轮里 15 个动作共用的东西。"""

    agent: IronMAgent
    user_id: str
    text: str
    current: Plan | None
    ctx: Context
    today: date
    run: dict[str, Any]
    tools: ToolContext | None
    confirmed: bool
    merge: bool
    snapshot: Snapshot | None
    known: Mapping[str, Any] | None
    history: Sequence[str]
    relog: bool
    pictured: bool
    store: TrainingStore
    goal: dict[str, float | None]  # 这一轮里调过热量，后面按新目标算
    meals_here: list[tuple[Any, ...]] = field(default_factory=list)  # 这一轮已经记下的（§388：同一顿一轮里调两次记成两份）
    handlers: dict[str, Handler] = field(default_factory=dict)  # 这一轮给了哪些动作


async def edit(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    ops = parse_ops(args.get("ops")) if act.current is not None else None
    if not ops or act.tools is None or act.current is None:
        return Outcome(
            False,
            "操作没写对：ops 要是工具说明里那七种操作的列表，每条写清哪天、哪个动作。",
            "format",
        )
    if no_ratio(ops):
        return Outcome(False, NO_RATIO, "format")
    if any(o.kind == "reduce" and o.cut != "sets" for o in ops):  # 每次都按上次打折会越减越轻（§547）
        return Outcome(False, f"改计划的减量只减组数。这几天要减重量，用 {TEMP_CHANGE} 写起止日期；以后都想轻一点，"
                       "让他训练时把重量调低，下次就照新的来。", "rejected")  # fmt: skip
    busy = tuple(x for x in args.get("busy") or () if isinstance(x, int) and 1 <= x <= 7)
    scope = str(args.get("scope") or "")
    cards, say, draft = await _ops_preview(
        act.agent,
        act.user_id, act.text, act.current, ops, act.ctx, act.tools, act.run, by="model",
        merge=act.merge or desk.plan is not None,
        busy=busy if "busy" in args else None, scope=scope if scope in SCOPES else "",
        replaced=desk.replaced,
    )  # fmt: skip
    if not cards:
        return Outcome(
            False, say + "（这次没出预览：照这个跟他说，或者改了再交。）", "rejected"
        )
    act.run["_plan_notes"] = [*act.run.get("_plan_notes", []), *act.run.pop("_plan_changed_notes", [])]
    # 挪了日子：把他的原话和挪的方向摆在一起，方向对不对由模型看（§388 V06b"周三的挪到周四"挪成了周四→周三）
    check = (f"他这句是「{act.text.strip()[:80]}」，上面是这次实际挪的方向：和他说的从哪天挪到哪天对不上，就重交或问他一句。"
             if any(o.kind == "move" for o in ops) else "")  # fmt: skip
    # 预览里改了的数（"死虫式减到 2 组"）登记成这一轮的计算结果，回答说到时能引（§359）
    return Outcome(
        True, "已出预览，等他确认。" + say + check, kind="plan", cards=tuple(cards), draft=draft,
        calc=f"这一轮出的改计划预览：{say}" if re.search(r"\d", say) else "",
    )


async def new_plan(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    # 新排一份要先确认条件（§55）；在现有计划上换分化、重排不用（§108）
    # 没有计划时谈不上在现有计划上重排；有计划时只有明说 new 才算新排
    fresh = act.current is None or args.get("kind") == "new"
    if fresh and not act.confirmed:
        return Outcome(False, "本会话还没确认过排新计划的条件：这一轮不出计划，条件清单由系统接在你的回答后面，"
                       "你只写一两句为什么先确认。画像里没有「安全问题（建档时答的）」那条、对话里也没问过安全筛查的，先装「建档与目标」按轮次补问筛查（一轮一组），筛查完再确认条件。", "confirm")  # fmt: skip
    if not args.get("plan") and args.get("template"):  # 照方案库草稿交：代码套改法（§165）
        new, why = _from_template(desk, args, act.tools)
    else:
        new, why = parse_plan(args.get("plan"))
    if new is None:
        return Outcome(False, f"计划没写对（{why}），按工具说明的格式改好再交。", "format")
    new = annotate_plan(new, act.ctx)
    if act.tools is not None:
        problems = _plan_problems(new, act.current, act.tools, act.text)
        special = [x for x in problems if is_special(x)]
        if (
            special
        ):  # 特殊人群的硬规则（§95）：不出预览；最后没出预览时用固定说明，不交给它说
            act.run.update(preview="blocked_special", special=sorted(act.tools.special))
            act.run["_plan_note"] = ("这份计划有不适合你现在情况的地方，我先不给你出预览：\n"
                                 + "\n".join(f"- {plain(x)}" for x in special)
                                 + "\n可以换个说法让我重排，或者先问问医生能练到什么强度。")  # fmt: skip
            return Outcome(False, "这份计划有不适合他现在情况的地方，没出预览：" + "；".join(plain(x) for x in special)
                           + "。改掉再交。", "special")  # fmt: skip
        if (
            problems and not desk.rejected["check"]
        ):  # 计划检查没过：退回一次，改了再交（§12）
            act.run["plan_check"] = "failed"
            desk.fallback = lambda: new_plan(act, desk, args)  # 它没再交：这一份照出预览
            return Outcome(
                False, "计划检查没过，改好再完整交一次：" + "；".join(problems), "check"
            )
        act.run["plan_check"] = (
            "fixed"
            if desk.rejected["check"] and not problems
            else ("partly" if problems else "pass")
        )
    if act.current is not None and same_training(new, act.current):
        act.run["preview"] = "unchanged"  # 和现在的一样：不出"沿用不变"的预览（§108）
        return Outcome(
            False,
            "和他现在的计划一样，不出预览：跟他说现在的计划已经是这样，不用改。",
            "unchanged",
        )
    changes = str(args.get("changes") or "")[:120]
    act.run.pop("_plan_notes", None)  # 整份换掉了：之前改计划时系统换动作的说明不再适用
    draft = await act.store.add_draft(act.user_id, "plan", plan_content(new, changes))
    act.run["preview"] = "plan"
    return Outcome(True, "已出预览，等他确认。" + _unknown_moves(x.exercise for s in new.sessions for x in s.items),
                   kind="plan", cards=tuple(plan_card(draft, new, act.current)), draft=draft.id)  # fmt: skip


async def log_workout(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    log, why = parse_log(dict(args), act.today)
    if log is None:
        return Outcome(False, f"记录没写对（{why}），按工具说明的格式改好再交。", "format")
    said = act.text
    if act.relog:  # 重交上一轮的记录：没改的数是他上一句说的，也算他的话（§314）
        before = [x[len(USER):] for x in act.history if x.startswith(USER)][-1:]
        said = " ".join([*before, act.text])
    log = trusted_log(log, said, act.current)  # 数字只来自他的话
    prior = None
    if act.relog:  # 上一轮刚出了记录预览、这一轮重交：新的那张给他看了以后作废上一张（§314）
        try:
            prior = await act.store.pending_plan(act.user_id, DRAFT_HOURS * 60, kind="log")
        except Exception as e:
            _log.info("log draft lookup failed: error_type=%s", type(e).__name__)
    draft = await act.store.add_draft(act.user_id, "log", log_content(log))
    if prior is not None and prior.id != draft.id:
        desk.replaced.append(prior.id)
    act.run["preview"] = "log"
    return Outcome(True, "已出训练记录预览，等他确认。" + _unknown_moves(x.exercise for x in log.items),
                   kind="log", cards=tuple(log_card(draft, log)), draft=draft.id)  # fmt: skip


async def record_state(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    from ironm_agent.body_state import keep_said

    told = {k: v for k, v in args.items() if k in STATE_FIELDS and v not in (None, "", [])}
    if not told:
        return Outcome(False, "没写他说了什么状态；他没说就不用调用。", "format")
    before = [x[len(USER):] for x in act.history if x.startswith(USER)][-1:]
    told, dropped = keep_said(told, " ".join([*before, act.text]))  # 数和哪一侧只认他说了的（§412）
    if dropped:
        act.run["state_unsaid"] = int(act.run.get("state_unsaid") or 0) + len(dropped)
    names = "、".join(dict.fromkeys({"sleep": "睡了几小时", "minutes": "能练几分钟", "side": "哪一侧"}[k] for k in dropped))
    told = {k: v for k, v in told.items() if v not in (None, "", [])}
    if not told:
        return Outcome(False, f"没记：{names}他没说具体的，不填；要用就问他。", "unsaid")
    desk.said.update(told)  # 作答后按原来的规则写（§46、§54、§114）
    back = f"{names}他没说具体的，没记，回答里也别当成他说过。" if dropped else ""
    return Outcome(True, "收到，作答后写进今天的状态。" + back, kind="state", what="state")


async def log_body(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    from ironm_agent.memory_extract import digits
    from ironm_agent.readings import KINDS, OutOfRange, check

    kind, said = str(args.get("kind") or ""), args.get("value")
    if (
        kind not in BODY_KINDS
        or not isinstance(said, int | float)
        or isinstance(said, bool)
    ):
        return Outcome(
            False, "要写哪一项（体重、体脂率、腰围、臀围、胸围、上臂围、大腿围、静息心率、血压）和他说的数。", "format"
        )
    raw = f"{float(said):g}"
    if raw not in digits(
        act.text, chinese=True
    ):  # 数只能是他这句话里说的（说斤就写斤的那个数）
        return Outcome(False, "这个数不在他这句话里，没记：写他原话里的数，说的是斤就写斤的数、"
                       "unit 写斤，由系统换算；他没说具体的数就问他。", "number")  # fmt: skip
    jin = kind == "weight" and _in_jin(raw, args.get("unit"), act.text)
    if jin is None:
        return Outcome(
            False,
            "他这句话里斤和公斤都有，看不出这个数是哪个单位：问他，或者 unit 写清楚。",
            "unit",
        )
    value = float(said) / 2 if jin else float(said)
    day = act.today
    if args.get("day"):
        try:
            day = date.fromisoformat(str(args["day"]))
        except ValueError:
            return Outcome(False, "日期写成 YYYY-MM-DD（今天就不写），没记。", "day")
    if day > act.today or (act.today - day).days > 30:
        return Outcome(False, "日期只能是今天或 30 天以内，没记。", "day")
    if day != act.today and not _WHEN.search(act.text):  # §412：不是今天的，他得说了哪天
        return Outcome(False, "他没说是哪天的，没记：没说就按今天记（day 不写）；说的是以前的数先问他哪天。", "day")
    try:
        k = check(kind, value)
    except OutOfRange as e:
        return Outcome(False, f"没记：{e}，问他是不是说错了。", "range")
    store = act.agent._readings_store()
    try:  # 同一天记过同样的数：不重复写（数据库那边也挡，这里先看一眼，两种存储一样）
        seen = await store.recent(act.user_id, kind, limit=20)
    except Exception:
        seen = []
    same_day = [r for r in seen if r.get("day") == day.isoformat()]
    if any(float(r.get("value") or 0) == value for r in same_day):
        return Outcome(
            False, f"{k.title} {value:g} {k.shown}这天已经记过，没重复记。", "dup"
        )
    if (
        await store.add(act.user_id, kind, value, day) < 1
    ):  # 健康记录里一天一项只留一个（同数据页）
        had = f"（{float(same_day[0].get('value') or 0):g} {k.shown}）" if same_day else ""
        return Outcome(False, f"这天已经记过一个{k.title}{had}，一天只记一个，这个没记上；"
                       "他要改就在数据页改那一条。", "dup")  # fmt: skip
    act.agent._later(act.user_id, act.agent._coach(act.user_id, "记数据", True), wait=False)
    when = "" if day == act.today else f"（{day.month}月{day.day}日）"
    said_as = f"（他说的是 {raw} 斤）" if jin else ""
    try:  # 刚记的那一条：回执上的撤销删它（§333 需求 8）
        row = next((r for r in await store.recent(act.user_id, kind, limit=5)
                    if r.get("day") == day.isoformat() and float(r.get("value") or 0) == value), None)  # fmt: skip
    except Exception:
        row = None
    receipt = (receipt_card(f"{kind}-{row['id']}", f"{KINDS[kind].title} {value:g} {k.shown}{when}",
                            f"/iron/api/readings/{kind}/{row['id']}", datetime.now().astimezone())
               if row is not None and row.get("id") is not None else [])  # fmt: skip
    return Outcome(True, f"已记下{when}：{KINDS[kind].title} {value:g} {k.shown}{said_as}"
                   "（回执上能撤销，数据页能改、删）。", kind="saved", what="body", cards=tuple(receipt),
                   note=f"记下了{when}{KINDS[kind].title} {value:g} {k.shown}")  # fmt: skip


async def log_meal(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    from ironm_agent.meals import (
        BACK_DAYS,
        USUAL_AT,
        Macros,
        est_line,
        food_line,
        ingredient_only,
        meal_from,
        record,
    )

    kind = str(args.get("kind") or "")
    if kind not in MEAL_KINDS:
        return Outcome(
            False, "要写哪一餐（早餐、午餐、晚餐、加餐、夜宵、练前、练后）。", "format"
        )
    day = act.today  # 昨天、前天吃的记到那天（§527）
    if args.get("day"):
        try:
            day = date.fromisoformat(str(args["day"]))
        except ValueError:
            return Outcome(False, "日期写成 YYYY-MM-DD（今天就不写），没记。", "day")
    if not 0 <= (act.today - day).days <= BACK_DAYS:
        return Outcome(False, f"只能记今天和前 {BACK_DAYS} 天以内吃的，没记，照实告诉他。", "day")
    if day != act.today and not _WHEN.search(" ".join([*act.history[-2:], act.text])):
        return Outcome(False, "他没说是哪天的，没记：没说就按今天记（day 不写），拿不准就问他。", "day")
    foods = [f for f in args.get("foods") or [] if isinstance(f, Mapping)]
    if len(foods) > MAX_FOODS:
        return Outcome(False, f"一餐最多记 {MAX_FOODS} 样，合并一下再交。", "format")
    names = [str(f.get("name") or "").strip() for f in foods]
    twice = list(dict.fromkeys(n for n in names if n and names.count(n) > 1))
    if twice:  # §388："全都吃了"把三套推荐逐套列出，共有的几样记了两遍
        return Outcome(False, f"「{'、'.join(twice)}」写了两遍：同一样吃了两份就写一条、portions 写 2；"
                       "只吃了一份就只写一遍。按他说的再交一次。", "check")  # fmt: skip
    sig = (day, kind, tuple(sorted((n, str(f.get("grams")), str(f.get("portions"))) for n, f in zip(names, foods, strict=True))),
           tuple(sorted(str(x).strip().upper() for x in args.get("options") or [])))  # fmt: skip
    if sig in act.meals_here and not args.get("options"):  # 这一轮已经记过一模一样的这一顿（推荐编号另有核对，§264）
        return Outcome(False, f"这一轮已经记过这顿{kind}了，没再记；不用再调。", "check")
    lines, missed, bad, by_portion = [], [], [], []
    # 吃的是最近推荐里的：按编号取推荐时存下的内容和数（§259），和推荐时一致
    picked = list(dict.fromkeys(str(x).strip().upper() for x in args.get("options") or [] if str(x).strip()))
    offered: list[Any] = []
    if picked:
        have = {o.id: o for o in await act.agent._options_store().recent(act.user_id, act.today) if o.kind == "meal"}
        unknown = [i for i in picked if i not in have]
        if unknown:
            return Outcome(False, f"最近两天的推荐里没有{'、'.join(unknown)}：照列出来的编号写；"
                           "对不上他说的是哪几个，就问他一句。", "format")  # fmt: skip
        again = [i for i in picked if have[i].chosen]  # 别把同一顿记两遍（§264）
        if again:
            return Outcome(False, f"{'、'.join(again)}已经记过了。先问他一句是不是又吃了一份；"
                           "他说是，再按食物列 foods 记，不写这个编号。", "check")  # fmt: skip
        offered = [have[i] for i in picked]
        # 几套推荐是挑一套吃的：交了几套、里面有同一样（X17"全都吃了"三套共有的各记两份，§388），先问他吃的是哪一套
        shared = [n for n in dict.fromkeys(f.name for o in offered for f in o.foods)
                  if sum(any(f.name == n for f in o.foods) for o in offered) > 1]  # fmt: skip
        if shared:
            return Outcome(False, f"{'、'.join(picked)}这几套里都有{'、'.join(shared)}，推荐是挑一套吃的，一起记会记成几份；"
                           "先问他吃的是哪一套（或者具体吃了哪几样），按他说的记。", "check")  # fmt: skip
        got_lines, got_missed = option_lines(offered)
        lines += got_lines
        missed += got_missed
    if not foods and not picked:
        return Outcome(False, "没写吃了什么：写 foods，或者写推荐编号 options。", "format")
    said = " ".join([str(args.get("name") or ""), *(str(f.get("name") or "") for f in foods)])
    # 吃了什么只认他说了的（§412）：这句、上一句（他问"你说的那个"时在上一句回答里）；发了照片的看图，不比对
    heard = " ".join([*act.history[-2:], act.text])
    unheard = [] if act.pictured else [n for n in names if n and not said_food(n, heard)  # 说了连锁店套餐：按菜单拆开的几样也算
                                   and not ("套餐" in heard and branded(n, heard) is not None)]  # fmt: skip
    if unheard:
        act.run["meal_unsaid"] = int(act.run.get("meal_unsaid") or 0) + len(unheard)
        return Outcome(False, f"「{'、'.join(unheard)}」他没说吃了，没记：只写他说了的；拿不准是什么、吃了多少就问他。",
                       "unsaid")  # fmt: skip
    whole = {n for n in names if n and branded(n, said) is None and ingredient_only(n)}
    vague = [n for n, f in zip(names, foods, strict=True) if n in whole
             and not (isinstance(f.get("grams"), int | float) and isinstance(f.get("per100"), Mapping))]  # fmt: skip
    if vague:
        return Outcome(False, f"没记：库里没有「{'、'.join(vague)}」。整道写 grams 和 per100（每 100 克的估值，主食、油都算在内），"
                       "不拆成原料；这一顿的几样一起再交一次。", "format")  # fmt: skip
    for f in foods:
        name, grams = str(f.get("name") or "").strip()[:30], f.get("grams")
        n = f.get("portions")
        chain = branded(name, said)  # 说到了连锁店：按这家店的菜单、官方一份记（§256）
        if chain is not None:
            # 按份记：写了几份按几份，没写算一份（模型估的克数不准，11-23 一杯玉米按 150 克算成了两份）
            count = float(n) if isinstance(n, int | float) and 0 < float(n) <= 10 else 1.0
            lines.append(food_line(chain.name, count * chain.unit_g, food_id=chain.id))
            continue
        if not isinstance(grams, int | float) and isinstance(n, int | float) and 0 < float(n) <= 10:
            from ironm_agent.foods import find as find_food

            known = find_food(name)  # 说的是几碗、几个：按食物库里一份的克数（复核 11-05）
            if known is None:
                bad.append(f"{name}（库里没有，写克数）")
                continue
            grams = float(n) * known.unit_g
            by_portion.append(f"{name} {float(n):g} {known.unit}按 {round(grams)} 克")
        if not name or not isinstance(grams, int | float) or not 0 < float(grams) <= 3000:
            bad.append(name or "没写名字的")
            continue
        est = None
        if isinstance(f.get("per100"), Mapping):
            try:
                est = Macros.model_validate(f["per100"])
            except Exception:
                bad.append(f"{name}（每 100 克估值要写全 kcal、protein_g、carbs_g、fat_g）")
                continue
        try:
            if est is not None and str(f.get("name") or "").strip() in whole:
                lines.append(est_line(name, float(grams), est))
                continue
            lines.append(
                food_line(name, float(grams), str(f.get("oil") or "正常"), est100=est)
            )
        except KeyError:
            missed.append(name)
        except Exception:  # 克数乘估值超出合理范围
            bad.append(f"{name}（份量或估值不合理）")
    if not lines:
        why = "；".join(x for x in (f"库里没有{'、'.join(missed)}，又没给每 100 克的估值" if missed else "",
                                 f"写得不对：{'、'.join(bad)}" if bad else "") if x) or "没写吃了什么、多少克"  # fmt: skip
        return Outcome(False, f"没记：{why}。补上再交。", "format")
    title = (str(args.get("name") or "").strip() or "、".join(o.label for o in offered)
             or "、".join(x.name for x in lines))  # fmt: skip
    meal = meal_from(kind, title, lines, estimated=True, note="对话里记的，按食物库算", via="对话")  # type: ignore[arg-type]
    if day != act.today:
        meal = meal.model_copy(update={"at": USUAL_AT[kind]})
    stored, day_total = await record(act.agent._meals_store(), act.user_id, day, meal)  # 同一种餐可以记多条（§264）
    act.meals_here.append(sig)
    act.agent._later(act.user_id, act.agent._coach(act.user_id, "记饮食", True), wait=False)
    if picked:
        await act.agent._options_store().choose(act.user_id, picked)
    target = act.goal["kcal"] if day == act.today else None  # 过去那天不说还能吃多少
    when = "" if day == act.today else f"{day.month}月{day.day}日"
    total = f"{when or '今天'}一共约 {round(day_total)} 千卡"
    left = (
        f"，目标约 {round(target)}，还能吃约 {max(0, round(target - day_total))} 千卡"
        if target
        else ""
    )
    skipped = "；".join(x for x in (f"{'、'.join(missed)}库里没有又没给估值" if missed else "",
                                    f"{'、'.join(bad)}没记" if bad else "") if x)  # fmt: skip
    portions = f"（{'、'.join(by_portion)}）" if by_portion else ""
    return Outcome(True, f"已记下{when}{kind}：{meal.name}{portions}，约 {round(meal.macros.kcal)} 千卡、蛋白质 "
                   f"{round(meal.macros.protein_g)} 克；{total}{left}{'；' + skipped + '，没算进去' if skipped else ''}"
                   "（回执上能撤销，饮食页能改份量、删掉）。", kind="saved", what="meal",
                   cards=tuple(receipt_card(f"meal-{stored.id}", f"{when}{kind}：{meal.name}，约 {round(meal.macros.kcal)} 千卡",
                                            f"/iron/api/meals/{stored.id}", datetime.now().astimezone())),
                   extra={"receipt": f"已记下{when}{kind}：{'、'.join(x.name for x in lines)}，约 {round(meal.macros.kcal)} 千卡、"
                                     f"蛋白质 {round(meal.macros.protein_g)} 克；{total}"
                                     + (f"，还能吃约 {max(0, round(target - day_total))} 千卡" if target else "") + "。"},
                   note=f"记下了{when}{kind}：{meal.name}（约 {round(meal.macros.kcal)} 千卡）",
                   calc=f"{when}{kind}{meal.name}按食物库算约 {round(meal.macros.kcal)} 千卡、蛋白质 "
                        f"{round(meal.macros.protein_g)} 克；{total}{left}")  # fmt: skip


async def adjust_today(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    from ironm_agent.plan_edit import edit as edit_today
    from ironm_agent.plan_edit import today_session
    from ironm_agent.training import PlanEdit

    session = act.current.session_on(act.today) if act.current is not None else None
    if act.current is None or session is None or act.tools is None:
        why = "他还没有训练计划" if act.current is None else "今天按计划不练"
        return Outcome(False, f"没改：{why}，没有今天这一次可改。", "no_session")
    days = act.agent._day_store()
    try:
        state = await days.get(act.user_id, act.today)
    except Exception:
        state = None
    before = list(state.edits) if state is not None else []
    cur = Plan(
        title=act.current.title, days_per_week=1, sessions=[today_session(session, before)]
    )
    edits: list[PlanEdit] = []
    for c in args.get("changes") or []:
        if isinstance(c, Mapping) and c.get("kind") in ("swap", "edit", "remove"):
            try:
                edits.append(PlanEdit.model_validate({k: c[k] for k in
                             ("kind", "exercise", "to", "sets", "reps") if c.get(k) not in (None, "")}))  # fmt: skip
            except Exception:
                return Outcome(
                    False,
                    "改法没写对：每条写 kind（swap/edit/remove）和今天那一次里的动作名。",
                    "format",
                )
    ratio = args.get("ratio")
    scaling = isinstance(ratio, int | float) and not isinstance(ratio, bool)
    if scaling and not 0.5 <= float(ratio) <= 0.9:  # type: ignore[arg-type]
        return Outcome(False, "整体按几成练要在 0.5–0.9 之间。", "format")
    if not edits and not scaling:
        return Outcome(
            False, "没写要怎么改（换动作、改组次、去掉，或者整体按几成练）。", "format"
        )
    applied: list[PlanEdit] = []
    lines: list[str] = []
    notes: list[str] = []
    skipped: list[str] = []
    warnings: list[str] = []
    for e in (
        edits
    ):  # 一条一条套：只存真正套上的；被换成替代动作的按实际换上的存（独立审查 11-03）
        had = {x.exercise for x in cur.sessions[0].items}
        got = edit_today(cur, session.day, [e], equipment=act.tools.equipment, injured=act.tools.injured,
                         special=act.tools.special)  # fmt: skip
        if not got.lines:
            skipped += got.skipped or [f"{e.exercise}没改成"]
            continue
        if got.problems:
            skipped.append(
                f"{e.exercise}这样改有问题：" + "；".join(plain(x) for x in got.problems)
            )
            continue
        actual = e
        if e.kind == "swap":
            new = [x.exercise for x in got.plan.sessions[0].items if x.exercise not in had]
            if new and new[0] != e.to:
                actual = e.model_copy(update={"to": new[0]})
        applied.append(
            actual.model_copy(update={"line": "；".join([*got.lines, *got.notes])[:120]})
        )
        lines += got.lines
        notes += got.notes
        warnings += got.warnings
        cur = got.plan
    if (
        scaling
    ):  # 按几成练在具体改法之后、按改完的算；他明说了组数的动作不再按比例减（复核 11-03）
        from ironm_agent.today import scale_sets

        named = {e.to or e.exercise for e in applied if e.kind == "edit" and e.sets}
        cut = 0
        items = list(cur.sessions[0].items)
        # 按整次的总组数分（§332 需求 7），以前每个动作各自取整：3 组的五成到八成都只减 1 组
        wanted = scale_sets([x.sets for x in items], float(ratio), [x.exercise in named for x in items])  # type: ignore[arg-type]
        for x, n in zip(items, wanted, strict=True):
            if x.exercise in named or n >= x.sets:
                continue
            e = PlanEdit(kind="edit", exercise=x.exercise, sets=n)
            got = edit_today(cur, session.day, [e], equipment=act.tools.equipment, injured=act.tools.injured,
                             special=act.tools.special)  # fmt: skip
            if got.lines and not got.problems:
                applied.append(e.model_copy(update={"line": "；".join(got.lines)[:120]}))
                lines += got.lines
                cur = got.plan
                cut += 1
        if not cut:
            skipped.append("按这个比例组数没有变化（组数少的动作至少留 1 组）")
    if not applied:
        return Outcome(
            False, "没改成：" + "；".join(skipped) + "。照这个跟他说。", "rejected"
        )
    await days.set_edits(act.user_id, act.today, [*before, *applied])
    act.agent._later(act.user_id, act.agent._coach(act.user_id, "只改今天", True), wait=False)
    act.run["today_edits"] = len(applied)
    parts = ["已改好今天这一次：" + "；".join(lines)]
    if notes:
        parts.append("另外：" + "；".join(notes))
    if skipped:
        parts.append("没改的：" + "；".join(skipped))
    if warnings:
        parts.append("提醒：" + "；".join(plain(x) for x in warnings))
    return Outcome(True, "。".join(parts) + "（原计划不变，计划页能恢复今天原样）。", kind="changed",
                   what="today", note="今天这一次改了：" + "；".join(lines))  # fmt: skip


async def kcal_change(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    from ironm_agent.diet_adjust import _apply as within_limits
    from ironm_agent.special import MINOR, PREGNANCY, UNDERWEIGHT

    delta = args.get("delta")
    target, bmr = act.goal["kcal"], _metric_value(act.snapshot, "bmr")
    if not isinstance(delta, int | float) or isinstance(delta, bool) or not delta:
        return Outcome(False, "要写每天多吃（正数）或少吃（负数）多少千卡。", "format")
    if act.snapshot is None or target is None or bmr is None:
        return Outcome(
            False, "他的热量目标还算不出来（缺身高、体重、年龄或目标），没调。", "no_target"
        )
    if delta < 0 and act.tools is not None and act.tools.special & {MINOR, PREGNANCY, UNDERWEIGHT}:
        return Outcome(False, "没调：18 岁以下、孕期、明显偏瘦（BMI 低于 17）不在对话里减热量，跟他说请医生或营养师定"
                       "（§90 规程、§338）。", "special")  # fmt: skip
    diet = act.agent._diet_store()
    reason = str(args.get("reason") or "你要求的").strip()[:60]
    current_adjust = await diet.current(act.user_id)
    if (current_adjust is not None and (act.today - current_adjust.since).days < KCAL_COOLDOWN_DAYS
            and args.get("insist") is not True):  # fmt: skip
        # 刚调过：体重要两周才看得出效果（§334 需求 6；以前对话里可以连着几天各加 300）
        s = current_adjust.since
        return Outcome(False, f"没调：{s.month}月{s.day}日刚调过（现在每天 {current_adjust.kcal:+d} 千卡），"
                       f"体重要两周左右才看得出效果。跟他说这个；他听了仍要现在调，再交一次并写 insist: true。",
                       "recent")  # fmt: skip
    prop, why = within_limits(round(float(delta)), reason, "对话里调的", target, bmr,
                              act.snapshot.profile, current_adjust)  # fmt: skip
    if prop is None:
        return Outcome(False, f"没调：{why}", "limit")
    # 出卡片，他点确认才写（§333 需求 7：以前模型判断"他同意了"就直接改，影响之后每一天）
    note = "" if prop.delta == round(float(delta)) else "（按上下限调到这里）"
    store = act.agent._training_store()
    # was：出卡时的调整量；确认时已经变了就不写（审查 12-02：中间在饮食页调过，一次会掉两份）
    was = current_adjust.kcal if current_adjust is not None else 0
    content = {"kcal": {"total": prop.total, "before": prop.before, "after": prop.after, "reason": reason,
                        "was": was},
               "headline": f"每日热量目标 {prop.before} → {prop.after} 千卡{note}",
               "items": [f"原因：{reason}", f"每天{'多' if prop.delta > 0 else '少'}吃约 {abs(prop.delta)} 千卡"]}  # fmt: skip
    # 上一轮的调热量卡片：新卡给他看到后由 _drop_older 作废（这一轮没答出来时旧卡还在，审查 12-02）
    draft = await store.add_draft(act.user_id, "kcal", content)
    return Outcome(True, f"已出调热量预览：每日热量目标 {prop.before} → {prop.after} 千卡{note}，"
                   "等他点确认（确认前目标没变）。", kind="kcal", what="kcal",
                   cards=tuple(kcal_card(draft, content)), draft=draft.id,
                   calc=f"每日热量目标 {prop.before} → {prop.after} 千卡{note}")  # fmt: skip


async def remember(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    """记忆（§145）：按 §68 的规则先核一遍，没通过的退回原因；跟进类的原话可能出自管家自己的回答，
    先收下。回答写完后再完整核对一次才写入（_remember_now）。"""
    from ironm_agent.memory_extract import validate

    raw = args.get("items")
    ops = [dict(x) for x in raw if isinstance(x, Mapping)] if isinstance(raw, list) else []
    if not ops:
        return Outcome(
            False,
            "要写 items：每条一件他说了的事（op、category、content、quote）。",
            "format",
        )
    room = MEMORY_CAP - len(desk.memory)
    if room <= 0:
        return Outcome(False, f"这一轮已经交了 {MEMORY_CAP} 条，够了，不用再交。", "memory")
    kept, why, again = [], [], 0
    for op in ops[:room]:
        ok, bad = validate({"ops": [op]}, act.known or {}, act.text, "", today=act.today)
        target = (act.known or {}).get(str(op.get("target") or ""))
        cat = str(op.get("category") or getattr(target, "category", ""))
        if ok or cat == "followup":  # 跟进（含按编号结束的）原话可能在回答里：先收下
            kept.append(op)
            again += op.get("op") == "add" and all(o.op == "confirm" for o in ok) and bool(ok)
        elif bad:
            why += bad[:1]
    if not kept and not why:  # 已经记着的：validate 静默跳过（复核 11-03）
        return Outcome(False, "这些已经记着了，不用再交。", "memory")
    desk.memory += kept
    if why:  # 运行记录只记条数（§68）
        act.run["memory_tool_rejected"] = int(act.run.get("memory_tool_rejected") or 0) + len(why)
    back = f"没记：{'；'.join(dict.fromkeys(why))}。改了再交，或者不记。" if why else ""
    if not kept:
        return Outcome(False, back, "memory")
    if again == len(kept):  # 原样又说了一遍：算他确认了那条（§154）
        return Outcome(True, "这些已经记着了，算他又确认了一次（更新日期改成今天），不用再交。",
                       kind="memory", what="memory")  # fmt: skip
    return Outcome(
        True,
        f"收到 {len(kept)} 条，回答写完后核对写入。{back}",
        kind="memory",
        what="memory",
    )


async def set_goal(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    """改正式目标（§151）：类型、目标体重和日期要是他说的；出改目标的预览卡片，他确认才改。"""
    # 分几轮说的（"想减到 65 公斤"→"哪天？"→"半年吧"）、答应管家给的方案（"可以"）：
    # 他前几句和管家上一句也算原话（复核 11-03）；确认卡片前他还能看清
    said = "\n".join([act.text, *user_lines(list(act.history))[-3:], *[x for x in act.history if x.startswith(COACH)][-1:]])
    out = await _goal_preview(act.agent, act.user_id, said, act.today, act.snapshot, args, act.store)
    if not out.ok or DIET_PLAN not in act.handlers:
        return out
    # 改目标时一起看饮食计划（§190）：告诉它现在的计划和新目标各多少，开换饮食方案的工具；换不换由它判断
    new_kcal = (out.extra or {}).get("kcal")
    facts = await act.agent._diet_plan_facts(act.user_id)
    if facts is None:
        return out
    from ironm_agent.diet_library import SET_NAMES

    totals = facts[0]
    now = "、".join(f"{SET_NAMES[s]}约 {v['kcal']} 千卡" for s, v in totals.items() if v["kcal"]) or "还没排"
    desk.unlock([DIET_PLAN, COMPOSE_DIET])
    hint = (f"他现在的饮食计划一天{now}" + (f"，新目标每天约 {new_kcal} 千卡" if new_kcal else "")
            + "。对不上新目标的话，同一轮用 propose_diet_plan 从饮食方案库挑一份、或用 compose_diet_plan 按他的情况排一份出卡片"
            "（按新目标的热量算），他确认才换。")  # fmt: skip
    return replace(out, text=f"{out.text}{hint}")


async def diet_plan(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    """换饮食方案（§190）：同一轮出了改目标卡片时按新目标的热量算。"""
    new_kcal = (desk.goal.extra or {}).get("kcal") if desk.goal is not None else None
    return await _diet_preview(act.agent, act.user_id, args, act.ctx, act.snapshot, act.today, act.store, new_kcal)


async def compose_diet(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    """按他情况排饮食计划（§192）：同一轮出了改目标卡片时按新目标的热量算。"""
    new_kcal = (desk.goal.extra or {}).get("kcal") if desk.goal is not None else None
    return await _compose_preview(act.agent, act.user_id, args, act.ctx, act.snapshot, act.today, act.store, new_kcal)


async def temp_change(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    """这几天临时这样练（§163 需求 2）：套到当前计划上、检查，出临时调整的预览卡片，他确认才生效。"""
    if act.current is None or act.tools is None:
        return Outcome(False, "他还没有训练计划，没有可以临时调整的；要先排计划。", "format")
    try:  # 还没确认的上一张临时调整：新的那张给他看了以后作废（§316）
        prior = await act.store.pending_plan(act.user_id, DRAFT_HOURS * 60, kind="temp")
    except Exception as e:
        _log.info("temp draft lookup failed: error_type=%s", type(e).__name__)
        prior = None
    out = await _temp_preview(act.user_id, act.current, args, act.ctx, act.tools, act.run, act.today, act.store)
    if out.ok and prior is not None and prior.id != out.draft:
        desk.replaced.append(prior.id)
    return out


async def drop_card(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    """他说不要了：作废给模型看过的那张还没确认的卡片（§333 需求 6；以前只回一句"不点确认就不会生效"，卡片挂到过期）。
    同一类别的、模型没看到的卡片不动（审查 12-02）。"""
    kind = str(args.get("kind") or "")
    if kind not in CARD_TOOLS:
        return Outcome(False, "kind 写还没确认的卡片的种类（plan、log、goal、temp、diet、kcal）。", "format")
    store = act.agent._training_store()
    try:
        if "_cards" in act.run:
            shown = act.run["_cards"].get(kind)
        else:  # 不在一轮对话里调用：取它这时会看到的那张（最新一张）
            latest = await store.pending_plan(act.user_id, DRAFT_HOURS * 60, kind=kind)  # type: ignore[arg-type]
            shown = latest.id if latest is not None else None
        if shown is None:
            return Outcome(False, f"没有还没确认的{CARD_NAMES[kind]}卡片，不用作废。", "none")
        gone = await store.cancel(act.user_id, shown, reason="user")
    except Exception as e:
        _log.warning("drop card failed: error_type=%s", type(e).__name__)
        return Outcome(False, "这次没作废成；跟他说不点确认就不会生效。", "error")
    if gone is None:
        return Outcome(False, f"那张{CARD_NAMES[kind]}卡片已经确认或作废过了，不用再作废。", "none")
    return Outcome(True, f"已作废那张{CARD_NAMES[kind]}卡片，原来的没变。", kind="changed", what="drop",
                   note=f"作废了{CARD_NAMES[kind]}卡片")  # fmt: skip


async def save_gear(act: ActionCtx, desk: Desk, args: Mapping[str, Any]) -> Outcome:
    """他说到器材加减、换场地（§344）：出一张改器材的卡片，他点「加上」才存（确认接口按卡上的加减重算再存）。"""
    from ironm_agent.facts import gear_kg
    from ironm_agent.gear import PLACES, changed, read, sentence
    from ironm_agent.latest import current as latest

    add = [str(x).strip()[:20] for x in args.get("add") or [] if str(x).strip()][:8]
    remove = [str(x).strip()[:20] for x in args.get("remove") or [] if str(x).strip()][:8]
    moved = args.get("place") if args.get("place") in PLACES else None
    if not add and not remove and moved is None:
        return Outcome(False, "没写要加上、去掉什么，也没换场地：没出卡片。", "empty")
    live = [x for x in latest(await act.agent._memory_store().items(act.user_id)) if x.status == "active"]
    had = read(live)
    place = moved or had["place"]
    if place is None:
        return Outcome(False, "还不知道他在哪练：先问清在家还是健身房，再调一次。", "place")
    gear, custom, kg, tiers = changed(had["gear"], had["custom"], gear_kg(live), add, remove, had["tiers"])
    parts = [f"把{'、'.join(add)}加进你的器材" if add else "", f"去掉{'、'.join(remove)}" if remove else "",
             f"场地改成{PLACES[moved]}" if moved else ""]  # fmt: skip
    headline = f"要{'，'.join(x for x in parts if x)}吗？"
    content = {"gear": {"add": add, "remove": remove, "place": moved}, "headline": headline,
               "items": [f"改完：{sentence(place, gear, custom, kg, tiers)}"]}  # fmt: skip
    draft = await act.agent._training_store().add_draft(act.user_id, "gear", content)
    return Outcome(True, f"已出改器材的卡片：{headline}他点「加上」才改，这一轮器材没变，别说已经改了。",
                   kind="gear", what="gear", cards=tuple(gear_card(draft, content)), draft=draft.id)  # fmt: skip


def action_handlers(
    agent: IronMAgent,
    user_id: str,
    text: str,
    current: Plan | None,
    ctx: Context,
    today: date,
    run: dict[str, Any],
    tools: ToolContext | None,
    *,
    confirmed: bool,
    merge: bool,
    blocked: bool,
    snapshot: Snapshot | None = None,
    known: Mapping[str, Any] | None = None,
    remembering: bool = False,
    history: Sequence[str] = (),
    relog: bool = False,
    pictured: bool = False,
) -> dict[str, Handler]:
    """动作工具的处理（spec [2026-10-23] §120）：校验、套用、检查、存成预览，结果当场交还给管家。

    套用和检查沿用 §45、§12、§95、§108；危急情况（§5）这一轮不给改计划和新计划。日志只记结果类别。
    """
    act = ActionCtx(agent, user_id, text, current, ctx, today, run, tools, confirmed=confirmed, merge=merge, snapshot=snapshot,
                    known=known, history=history, relog=relog, pictured=pictured, store=agent._training_store(),
                    goal={"kcal": _metric_value(snapshot, "kcal_target")})  # fmt: skip
    given: dict[str, Callable[[ActionCtx, Desk, Mapping[str, Any]], Awaitable[Outcome]]] = {
        LOG_WORKOUT: log_workout, RECORD_STATE: record_state, LOG_BODY: log_body,
        LOG_MEAL: log_meal, KCAL_CHANGE: kcal_change, SET_GOAL: set_goal, DIET_PLAN: diet_plan,
        COMPOSE_DIET: compose_diet, DROP_CARD: drop_card, SAVE_GEAR: save_gear,
    }  # fmt: skip
    if remembering:  # 暂停记忆、系统拼出来的问法：不给（§145）
        given[REMEMBER] = remember
    if not blocked:  # 危急情况：不给训练安排（§5），记录和饮食照旧
        given[NEW_PLAN] = new_plan
        given[ADJUST_TODAY] = adjust_today
        if current is not None:
            given[PLAN_EDIT] = edit
            given[TEMP_CHANGE] = temp_change
    act.handlers.update({name: partial(run_it, act) for name, run_it in given.items()})
    return act.handlers


async def _goal_preview(
    agent: IronMAgent, user_id: str, text: str, today: date, snapshot: Snapshot | None,
    args: Mapping[str, Any], store: Any,
) -> Outcome:  # fmt: skip
    from ironm_agent.goal import Goal, progress
    from ironm_agent.memory_extract import digits
    from ironm_agent.metrics import GOALS, compute_all

    if snapshot is None or snapshot.failed:  # 读不到档案：原来的目标不知道，撤销会清掉真实的（复核 11-03）
        return Outcome(False, "这次读不到他的档案，改不了目标；请他稍后再说一次。", "error")
    kind = str(args.get("type") or "")
    value, by_raw = args.get("value"), str(args.get("by") or "")
    if not kind and value is None:
        return Outcome(False, "要交目标方向（type）或目标体重和日期（value、by）。", "format")
    if value is None and by_raw:  # 只交日期：目标表要体重和日期一起，不能悄悄丢掉
        return Outcome(False, "目标日期要和目标体重（value）一起交；他没说体重就先问他。", "format")
    if kind and (kind not in GOALS or not _said_goal(kind, text)):
        return Outcome(
            False,
            "目标方向和他这句话的说法对不上：他说了减脂、增肌、增力、耐力或健康才交。",
            "goal",
        )
    kg: float | None = None
    by: date | None = None
    if value is not None:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return Outcome(False, "目标体重写他说的数。", "format")
        raw = f"{float(value):g}"
        if raw not in digits(text, chinese=True):
            return Outcome(
                False,
                "这个目标体重不在他这句话里：写他说的数，说斤写斤的数、unit 写斤。",
                "number",
            )
        jin = _in_jin(raw, args.get("unit"), text)
        if jin is None:
            return Outcome(False, "说不清是斤还是公斤：先问他一句。", "number")
        kg = round(float(value) / 2, 1) if jin else float(value)
        if not 30 <= kg <= 250:
            return Outcome(False, "目标体重要在 30–250 公斤之间。", "number")
        try:
            by = date.fromisoformat(by_raw)
        except ValueError:
            return Outcome(
                False, "目标体重要配一个日期（by，YYYY-MM-DD）；他没说哪天就先问他。", "format"
            )
        if not today < by <= today + timedelta(days=730):
            return Outcome(False, "目标日期要在今天之后、两年以内（和目标页一样）。", "format")
    before = snapshot.profile.goal
    try:
        old = await agent._goal_store().get(user_id)
    except Exception as e:  # 读不到目标表：当作没有
        _log.info("goal unavailable: error_type=%s", type(e).__name__)
        old = None
    after = cast("Any", kind) if kind else before
    if after == before and kg is None:
        return Outcome(False, f"目标已经是{GOALS.get(str(before), '')}，不用改。", "same")

    def kcal(goal: Any) -> float | None:
        p = replace(snapshot.profile, goal=goal)
        got = next(
            (m for m in compute_all(snapshot.readings, p, today) if m.key == "kcal_target"),
            None,
        )
        return float(got.value) if got is not None and got.value else None

    now_kcal = _metric_value(snapshot, "kcal_target")  # 首页现在的目标（带着两周复盘的调整量）
    items = []
    if kind and after != before:
        items.append(
            f"目标：{GOALS.get(str(before), '没填') if before else '没填'} → {GOALS[kind]}"
        )
    k0, k1 = kcal(before), kcal(after)
    if now_kcal and k0 and k1:  # 和首页同一个数起算，只加目标类型带来的变化
        k0, k1 = now_kcal, now_kcal + (k1 - k0)
    if k1 and k0 != k1:
        items.append(
            f"每日热量：约 {round(k0)} → {round(k1)} 千卡"
            if k0
            else f"每日热量：约 {round(k1)} 千卡"
        )
    if kg is not None and by is not None:
        was = f"（原来 {old.value:g} 公斤）" if old is not None else ""
        items.append(f"目标体重：{kg:g} 公斤，{by.year}年{by.month}月{by.day}日前{was}")
        trend = next((m for m in snapshot.metrics if m.key == "weight_trend"), None)
        p = progress(Goal(kg, by, today), snapshot.readings.weight, trend, today)
        if p["need_weekly"] is not None:  # 只写要按期到每周得变多少（事实，§182），快不快由管家说
            items.append(f"按期到每周要{'减' if p['need_weekly'] < 0 else '增'} {abs(p['need_weekly']):.2f} 公斤"
                         f"（体重的 {abs(p['need_pct']):.1f}%）")  # fmt: skip
    content = {"title": "改目标", "headline": str(args.get("why") or "")[:60] or "确认后才改",
               "items": items,
               "goal": {"type": kind or None, "value": kg, "by": by.isoformat() if by else None},
               "before": {"type": before, "goal": old.json() if old is not None else None}}  # fmt: skip
    try:  # 上一轮出的改目标卡片还没处理：作废，免得他点了旧的（复核 11-03）
        prior = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind="goal")
    except Exception as e:
        _log.info("goal draft lookup failed: error_type=%s", type(e).__name__)
        prior = None
    draft = await store.add_draft(user_id, "goal", content)
    if prior is not None:
        await agent._drop_drafts(user_id, [prior.id], "replaced")
    return Outcome(True, "已出改目标预览卡片，等他确认（确认前目标没改）。", kind="goal",
                   cards=tuple(goal_card(draft, content)), draft=draft.id, what="goal",
                   extra={"kcal": round(k1) if k1 and kind and after != before else None})  # fmt: skip


def _diet_limits(avoid: Sequence[str], body: Mapping[str, str], protein: float | None, cap: float | None) -> dict[str, Any]:
    """出卡时查过的条件一起存下：他在卡片上换一顿时按同样的条件查（§516）。"""
    return {"avoid": list(avoid), "body": dict(body), "protein": round(protein) if protein else None, "cap": cap}


async def _diet_preview(
    agent: IronMAgent, user_id: str, args: Mapping[str, Any], ctx: Context, snapshot: Snapshot | None, today: date,
    store: Any, kcal: float | None,
) -> Outcome:  # fmt: skip
    """换饮食方案（§190）：方案要在方案库里；孕期、糖尿病、未成年不出卡片；按热量目标算份数存成预览。"""
    from ironm_agent.diet_library import by_id, named
    from ironm_agent.web_diet_library import preview_lines

    name = str(args.get("plan") or "").strip()
    p = (by_id(name) or named(name)) if name else None
    if p is None:
        return Outcome(False, "饮食方案库里没有这份：先用 diet_templates 看目录，plan 写方案编号。", "format")
    if (no := _diet_blocked(ctx, snapshot, today)) is not None:
        return no
    if kcal is None:
        kcal = _metric_value(snapshot, "kcal_target") if snapshot is not None else None
    if snapshot is not None and (bad := _library_against_body(p, snapshot, today)):  # §269
        return Outcome(False, f"「{p.name}」{bad}。换一份方案，或用 compose_diet_plan 按他的情况排一份。", "check")
    avoid = [str(x) for x in args.get("avoid") or () if str(x).strip()][:12]
    if bad := _library_against_avoid(p, avoid):  # §305：他不吃的
        return Outcome(False, f"「{p.name}」{bad}，他不吃。换一份方案，或用 compose_diet_plan 按他的情况排一份"
                       "（avoid 照写）；没换成之前不要说已经避开了。", "check")  # fmt: skip
    items = preview_lines(p, kcal)
    items.append(f"按每天约 {round(kcal)} 千卡的热量目标算份数" if kcal else "还算不出热量目标：按推荐份数")
    body, protein, cap = _body_diet(snapshot, today, _metric_value(snapshot, "protein_target") if snapshot is not None else None)
    content = {"title": "换饮食方案", "headline": str(args.get("why") or "")[:60] or f"换成「{p.name}」",
               "items": items, "diet": {"id": p.id, "name": p.name, "kcal": round(kcal) if kcal else None,
                                        **_diet_limits(avoid, body, protein, cap)}}  # fmt: skip
    try:  # 上一轮出的还没处理：作废，免得他点了旧的
        prior = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind="diet")
    except Exception as e:
        _log.info("diet draft lookup failed: error_type=%s", type(e).__name__)
        prior = None
    draft = await store.add_draft(user_id, "diet", content)
    if prior is not None:
        await agent._drop_drafts(user_id, [prior.id], "replaced")
    return Outcome(True, f"已出换成「{p.name}」的预览卡片，等他确认（确认前饮食计划没换）。卡片里是：" + "；".join(items)
                   + "。回答里说的每顿照卡片说，没进卡片的别写进去（§394）。", kind="diet",
                   cards=tuple(diet_card(draft, content)), draft=draft.id, what="diet")  # fmt: skip


async def _compose_preview(
    agent: IronMAgent, user_id: str, args: Mapping[str, Any], ctx: Context, snapshot: Snapshot | None, today: date,
    store: Any, kcal: float | None,
) -> Outcome:  # fmt: skip
    """按他情况排饮食计划（§192）：不带四顿时给清单；带了就算份数、检查，过了存成换饮食计划的预览。"""
    from ironm_agent.diet_compose import compose, menu
    from ironm_agent.recipes import my_recipes

    if (no := _diet_blocked(ctx, snapshot, today)) is not None:
        return no
    try:
        mine = await my_recipes(agent._kitchen_store(), user_id)
    except Exception as e:  # 读不到自建食谱：只用推荐的
        _log.info("own recipes unavailable: error_type=%s", type(e).__name__)
        mine = []
    if not args.get("weekday"):
        body, cap_p, cap = _body_diet(snapshot, today, None)
        limits = "；".join([*body.values(), *([f"蛋白质一天约 {cap_p} 克、不超过 {cap} 克〔K127〕"] if cap else [])])
        return Outcome(True, "可选的食谱和减脂餐：\n" + menu(mine)
                       + (f"\n按他的身体情况（系统会查）：{limits}。" if limits else "")
                       + "\n按他的情况挑好工作日（和周末）四顿，再调一次交上来。")  # fmt: skip
    if kcal is None:
        kcal = _metric_value(snapshot, "kcal_target")
    protein = _metric_value(snapshot, "protein_target")
    avoid = [str(x) for x in args.get("avoid") or () if str(x).strip()][:12]
    body, protein, cap = _body_diet(snapshot, today, protein)  # 身体情况要避开的、蛋白质上限（§269）
    limits_kept = _diet_limits(avoid, body, protein, cap)
    got = compose(args, kcal, protein, mine, [*avoid, *body], body, cap)
    if not got.ok:
        return Outcome(False, "没过检查，还没出卡片：" + "；".join(got.problems) + "。改了再交一次。", "check")
    goal = f"按每天约 {round(kcal)} 千卡" + (f"、蛋白质约 {round(protein)} 克" if protein else "") + "的目标定了份数"
    content = {"title": "换饮食计划", "headline": str(args.get("why") or "")[:60] or "按你的情况排的",
               "items": [*got.lines(), goal if kcal else "还算不出热量目标：每顿按一份"],
               "note": "确认后换掉工作日、周末四顿，份数按上面定好的；同时改了目标的，先确认改目标。",
               "diet": {"custom": got.raw(), "name": "按你的情况排的", "kcal": round(kcal) if kcal else None, **limits_kept}}  # fmt: skip
    try:
        prior = await store.pending_plan(user_id, DRAFT_HOURS * 60, kind="diet")
    except Exception as e:
        _log.info("diet draft lookup failed: error_type=%s", type(e).__name__)
        prior = None
    draft = await store.add_draft(user_id, "diet", content)
    if prior is not None:
        await agent._drop_drafts(user_id, [prior.id], "replaced")
    return Outcome(True, "已出换饮食计划的预览卡片，等他确认（确认前饮食计划没换）。卡片里是：" + "；".join(got.lines())
                   + "。回答里说的每顿照卡片说，没进卡片的（前面查到、没过检查的）别写进去（§394）。", kind="diet",
                   cards=tuple(diet_card(draft, content)), draft=draft.id, what="diet")  # fmt: skip


async def _temp_preview(
    user_id: str, current: Plan, args: Mapping[str, Any], ctx: Context, tools: ToolContext,
    run: dict[str, Any], today: date, store: Any,
) -> Outcome:  # fmt: skip
    """临时调整（§163 需求 2）：日期、改法核对后套到当前计划上、检查新带来的问题，存成预览。
    不按时长修剪：生效时也不修剪，预览要和生效的一样（复核 11-05）。检查按叠上重叠的临时调整后的那版。"""
    from ironm_agent import plan_layers
    from ironm_agent.plan_ops import NO_RATIO, Conflict, apply, no_ratio, parse_ops

    try:
        start = date.fromisoformat(str(args.get("start") or ""))
        end = date.fromisoformat(str(args.get("end") or ""))
    except ValueError:
        return Outcome(False, "start、end 写成 YYYY-MM-DD。", "format")
    if start < today or end < start or (end - start).days >= plan_layers.MAX_DAYS:
        return Outcome(False, f"日期要从今天或以后开始、结束不早于开始、最长 {plan_layers.MAX_DAYS} 天；"
                       "更长的是改计划本身，用 propose_plan_edit。", "format")  # fmt: skip
    ops = parse_ops(args.get("ops"))
    if not ops:
        return Outcome(False, "ops 要是改法列表，写法同 propose_plan_edit。", "format")
    if no_ratio(ops):
        return Outcome(False, NO_RATIO, "format")
    base = plan_layers.stacked(current, await plan_layers.load(store, user_id), start, end)
    try:
        applied = apply(current, ops, equipment=tools.equipment, injured=tools.injured)
    except Conflict as e:
        return Outcome(False, f"改法互相矛盾：{e}。问他想怎么改。", "conflict")
    try:
        layered = apply(base, ops, equipment=tools.equipment, injured=tools.injured).plan
    except Conflict as e:
        return Outcome(False, f"和他已经确认的临时调整冲突：{e}。先问他那份要不要撤销。", "conflict")
    if not applied.done:
        return Outcome(False, "一条都没改成：" + "；".join(applied.skipped) + "。看清计划里那几天的动作再交。", "rejected")

    def review(p: Plan) -> tuple[str, ...]:
        return check_plan(p, current=base, goal=tools.goal, injured=tools.injured,
                          equipment=tools.equipment, special=tools.special).problems  # fmt: skip

    had = {_no_day(x) for x in review(base)}
    left = [x for x in review(layered) if _no_day(x) not in had]
    # 删掉整天（出差、放假跳过一次）：那天的部位这期间没练到是他要的，只提醒；和改计划一样（§370）
    dropped_day = any(o.kind == "remove" and not o.exercise for o in applied.done)
    warn = [x.split("：")[0] for x in left if dropped_day and "没练到" in x]
    left = [x for x in left if not (dropped_day and "没练到" in x)]
    if left:
        run["plan_check"] = "failed"
        return Outcome(False, "这样改会有问题：" + "；".join(left) + "。改了再交。", "check")
    why = str(args.get("why") or "")[:60]
    stored = await store.plan(user_id)
    lines = [*applied.lines, *(f"提醒：{x}" for x in warn)]
    content = plan_layers.content(start, end, why, applied, lines, stored.line_id if stored else "")
    draft = await store.add_draft(user_id, "temp", content)
    run["preview"] = "temp"
    note = f"卡片里提醒了：{'；'.join(warn)}。" if warn else ""
    return Outcome(True, "已出临时调整的预览卡片，等他确认（确认前计划没改，到期自动回到原计划）。" + note, kind="temp",
                   cards=tuple(temp_card(draft, content)), draft=draft.id, what="temp")  # fmt: skip


def _from_template(desk: Desk, args: Mapping[str, Any], tools: ToolContext | None) -> tuple[Plan | None, str]:
    """照方案库草稿交的新计划（§165）：这一轮 plan_templates 给过的那份草稿，套上改法。"""
    from ironm_agent.plan_ops import Conflict, apply, parse_ops

    base = desk.template_plans.get(str(args.get("template") or ""))
    if base is None:
        return None, "这一轮方案库没给过这个方案编号的草稿：先调 plan_templates，或者交完整的 plan"
    raw = args.get("ops")
    if not raw:
        return base, ""
    ops = parse_ops(raw)
    if not ops:
        return None, "ops 要是改法列表，写法同 propose_plan_edit"
    try:
        got = apply(base, ops, equipment=tools.equipment if tools else None,
                    injured=tools.injured if tools else ())  # fmt: skip
    except Conflict as e:
        return None, f"改法互相矛盾：{e}"
    if not got.done or got.skipped:  # 有没套上的：不悄悄丢掉，告诉它哪几条，改了再交（审查 11-05）
        return None, "这几条改法没套上：" + "；".join(got.skipped or ["一条都没套上"])
    return got.plan, ""


def _plan_problems(
    plan: Plan, current: Plan | None, tools: ToolContext, text: str
) -> tuple[str, ...]:
    """计划检查（§12）；按复盘调整时每次最多改两天（§18）。"""
    limit = REVIEW_MAX_DAYS if text.startswith(REVIEW_ASK) else None
    return check_plan(plan, current=current, goal=tools.goal, injured=tools.injured,
                      equipment=tools.equipment, max_changed_days=limit, special=tools.special).problems  # fmt: skip


async def _ops_preview(
    agent: IronMAgent,
    user_id: str,
    text: str,
    current: Plan,
    ops: list[Op],
    ctx: Context,
    tools: ToolContext,
    run: dict[str, Any],
    *,
    by: str,
    merge: bool,
    busy: tuple[int, ...] | None = None,
    scope: str = "",
    replaced: list[str] | None = None,
) -> tuple[list[dict[str, Any]], str, str]:
    """按操作改计划（spec [2026-10-23] §45）：代码套用、时长超了先减辅助动作、注明伤病限制，存成预览。

    同一段对话里上一份预览还没确认时，在它上面接着改，合成一张，旧的那张作废。
    哪几天没空、只改这次还是以后都这样，按管家写的（§114）；它没写这两项才按关键词。
    返回（预览卡片, 给用户的话, 预览编号）；日志只记操作的条数，不记内容。
    """
    store = agent._training_store()
    prior = None
    if merge:
        try:
            # 每日复查提的预览不是这段对话给的：取的时候就跳过（不压住这段对话更早的预览，复核 11-03）
            prior = await store.pending_plan(user_id, skip_source="checkup")
        except Exception as e:
            _log.warning("pending plan unavailable: error_type=%s", type(e).__name__)
    base = parse_plan(prior.content.get("plan"))[0] if prior is not None else None
    if base is None:
        prior, base = None, current
    try:
        applied = fit_time(apply(base, ops, equipment=tools.equipment, injured=tools.injured,
                                 blocked=set(busy) if busy is not None else blocked_days(text)))  # fmt: skip
    except Conflict as e:
        run["plan_ops"] = {"by": by, "ops": len(ops), "conflict": True}
        return [], f"{e}，{CONFLICT_ASK}", ""
    run["plan_ops"] = {"by": by, "ops": len(applied.done), "skipped": len(applied.skipped),
                       "merged": prior is not None,
                       "limits_by": "model" if busy is not None or scope else "keyword"}  # fmt: skip
    if applied.empty_days:  # 他说的那天本来没有训练：别的改动多半是猜的，不出卡片，问他（§304）
        days = "、".join(dict.fromkeys(weekday_name(d) for d in applied.empty_days))
        run["plan_ops"]["empty_day"] = True
        return [], f"{days}本来没有训练（{schedule_line(base)}），你是想把哪天挪到哪天？", ""
    if not applied.done:
        took = "、".join(dict.fromkeys(meant(o) for o in ops))
        reasons = "；".join(applied.skipped)
        return (
            [],
            f"我理解成要{took}，但没改成：{reasons}。你是想改计划的哪一处，还是重新排一份？"
            "改某一处就说具体哪天、哪个动作；要重新排就回「重新排一份」。",
            "",
        )
    new = annotate_plan(applied.plan, ctx)

    def review(p: Plan) -> tuple[str, ...]:
        return check_plan(p, current=current, goal=tools.goal, injured=tools.injured,
                          equipment=tools.equipment, special=tools.special).problems  # fmt: skip

    # 只看这次改动新带来的问题（原计划本来就有的不算）；有就不出预览（§48）
    had = {_no_day(x) for x in review(base)}
    left = [x for x in review(new) if _no_day(x) not in had]
    # 他明说删掉某天时，那天练的肌群没了是他要的结果：照改，提醒一句；换动作带丢的才挡下
    dropped_day = any(o.kind == "remove" and not o.exercise for o in applied.done)
    warn = [x for x in left if dropped_day and "没练到" in x]
    left = [x for x in left if x not in warn]
    run["plan_check"] = "pass" if not left else "failed"
    if left:
        return (
            [],
            "这样改会有问题：" + "；".join(left) + "。这次没改，换个说法告诉我想怎么改。",
            "",
        )
    applied.notes.extend(x.split("：")[0] for x in warn)
    run["_plan_changed_notes"] = [*applied.notes, *applied.skipped]
    changes = applied.changes
    earlier_ops: list[Any] = []
    if prior is not None:
        earlier_ops = list(prior.content.get("ops") or [])
        changes = "；".join(x for x in (str(prior.content.get("changes") or ""), changes) if x)
    extra = describe(applied)
    draft = await store.add_draft(
        user_id, "plan",
        plan_content(new, changes, ops=earlier_ops + extra["ops"], skipped=extra["skipped"],
                     hint=(SCOPE_HINT if scope == "unclear" else "") if scope else scope_hint(text)),
    )  # fmt: skip
    if prior is not None and replaced is not None:
        replaced.append(
            prior.id
        )  # 他看到新的这张以后才作废旧的（§120：这一轮没答出来时旧的还能确认）
    elif prior is not None:
        await store.cancel(user_id, prior.id, reason="replaced")
    run["preview"] = "plan"
    say = "按你说的改好了：" + "；".join(applied.lines) + "。"
    if applied.notes:
        say += "另外：" + "；".join(applied.notes) + "。"
    if applied.skipped:
        say += "没改的：" + "；".join(applied.skipped) + "。"
    return plan_card(draft, new, current), say, draft.id
