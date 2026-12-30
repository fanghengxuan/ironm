"""场所与器材（spec [2026-10-23] §107）：开头填一次、档案里改、跟管家说也能改，都是记忆里同一份"器械与场地"。

表单填的存成字段（场所、器械、自己加的，§150），句子照写给人看；读的时候先看字段，§150 之前的旧记录按句子认。
不读写存储。
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from ironm_agent.exercises import Equipment
from ironm_agent.gear_words import MAX_STEPS, STEPPED, steps_text
from ironm_agent.memory_store import Change, Item, new_id, now
from ironm_agent.protools.movement import equipment_of, equipment_ok, find
from ironm_agent.training import Plan

type Place = Literal["gym", "home", "both"]
PLACES: dict[Place, str] = {"gym": "健身房", "home": "家里", "both": "都有"}
# 家里可能有的（自重不用选；"只有自重"就是一样都不选）
GEAR: tuple[Equipment, ...] = ("哑铃", "壶铃", "弹力带", "杠铃", "单杠", "器械")
GEAR_NAMES: dict[Equipment, str] = {"器械": "健身器械"}
_GYM = re.compile(r"健身房|健身中心|器械都有")
FORM = "档案里填的"  # 表单存的记忆写在"原话"里的标记
SCREENING = "screening"  # 建档的"安全问题（建档时答的）"那一条记忆的键（§324）：有它，管家就知道筛查做过了
NO_INJURY = "injury:none"  # 建档、补全档案时伤病选了"都没有"（§353 需求 4）：记下来，排计划前不再问
_HOME = re.compile(r"家里|在家|家中|宿舍|小区")


MAX_CUSTOM = 8
_NOT = re.compile(r"没有|无|不")
_SPLIT = "、"


def custom_ok(name: str) -> str:
    """一样自己加的器材：可以就返回整理好的名字，不行返回为什么。"""
    n = re.sub(r"[、，,；;。\s]+", "", name)
    if not n or len(n) > 12:
        return "每样器材写 1 到 12 个字"
    if _NOT.search(n):
        return "写有的器材就行，没有的不用写"
    return ""


def clean_custom(names: Sequence[str]) -> list[str]:
    """去掉标点、和勾选项同名的、重复的。"""
    taken = {GEAR_NAMES.get(g, g) for g in GEAR} | set(GEAR)
    out: list[str] = []
    for name in names:
        n = re.sub(r"[、，,；;。\s]+", "", name)
        if n and n not in taken and n not in out:
            out.append(n)
    return out[:MAX_CUSTOM]


def sentence(place: Place, gear: Sequence[Equipment], custom: Sequence[str] = (),
             kg: Mapping[str, float] | None = None, tiers: Mapping[str, Sequence[float]] | None = None) -> str:  # fmt: skip
    """存进记忆的那句话。没有的器械不写出来：写"没有器械"会被认成有器械。填了有哪几档（§521）、最重几公斤的带上（§327）。"""
    kg, tiers = kg or {}, tiers or {}
    have = [f"{g}（{steps_text(tiers[g])}）" if g in tiers else f"{g}（最重 {kg[g]:g} 公斤）" if g in kg
            else GEAR_NAMES.get(g, g) for g in GEAR if g in gear]  # fmt: skip
    have += clean_custom(custom)
    home = f"家里有{_SPLIT.join(have)}" if have else "家里只有自重，不用工具"
    if place == "gym":
        return "在健身房练，器械都有"
    if place == "home":
        return f"在家练，{home}"
    return f"健身房和家里都练；{home}"


def record(old: Sequence[Item], place: Place, gear: Sequence[str], custom: Sequence[str],
           kg: Mapping[str, float], tiers: Mapping[str, Sequence[float]] | None = None, *, evidence: str = FORM, origin: str = "edited") -> tuple[Item, list[Change]]:  # fmt: skip
    """存成一条"器械与场地"记忆，之前还生效的都标成被取代（器材页 §150、对话里确认后 §344 共用）。
    data 里 was 记着取代了哪几条：对话里存的回执上点撤销时恢复它们（§344）。"""
    gym = place == "gym"
    custom = [] if gym else clean_custom(custom)
    steps = {} if gym else {k: sorted(set(v))[:MAX_STEPS] for k, v in (tiers or {}).items() if k in gear and k in STEPPED and v}
    kg = {} if gym else {**{k: v for k, v in kg.items() if k in gear}, **{k: v[-1] for k, v in steps.items()}}  # 勾了的才记（§327）；填了档位的，最重就是最后一档
    data: dict[str, Any] = {"place": place, "gear": [g for g in gear if g != "自重"], "custom": custom,
                            "was": [x.id for x in old]}  # fmt: skip
    if kg:
        data["max_kg"] = kg
    if steps:
        data["tiers"] = steps
    t = now()
    item = Item(id=new_id(), category="equipment", content=sentence(place, gear, custom, kg, steps),  # type: ignore[arg-type]
                evidence=evidence, origin=origin, status="active", created=t, updated=t,  # type: ignore[arg-type]
                supersedes=old[-1].id if old else None, data=data, key="equipment")  # fmt: skip
    return item, [*(Change(kind="status", id=x.id, status="superseded") for x in old), Change(kind="insert", item=item)]


def changed(gear: Sequence[str], custom: Sequence[str], kg: Mapping[str, float],
            add: Sequence[str], remove: Sequence[str], tiers: Mapping[str, Sequence[float]] | None = None,
            ) -> tuple[list[Equipment], list[str], dict[str, float], dict[str, list[float]]]:  # fmt: skip
    """对话里他确认了加上、去掉的几样（§344）：原来的都留着，只动这几样。
    带重量的（"12 公斤壶铃"）、就是勾选项名字的进勾选并记重量；别的照他的说法进自己加的（"弹力绳""瑜伽垫"）。
    去掉一样时，同一样器材的勾选、重量、自己加的写法（去掉哑铃连"1kg哑铃"一起）都去掉。
    记着有哪几档的（§521），加的、去的是那一档；没记过的，一次说了几个重量才当成几档（只说一个还是"最重"）。"""
    from ironm_agent.gear_words import kinds_in, steps_in, weights_in

    steps = {k: set(v) for k, v in (tiers or {}).items()}
    said: dict[str, set[float]] = {}

    gear, custom, kg = list(gear), list(custom), dict(kg)
    names = {GEAR_NAMES.get(g, g): g for g in GEAR} | {g: g for g in GEAR}
    for name in (re.sub(r"\s+", "", n) for n in add if n.strip()):
        heavy = weights_in(name)
        got = list(heavy) or ([names[name]] if name in names else [])
        if not got:
            custom.append(name)
        gear += [g for g in got if g not in gear]
        kg.update({str(k): v for k, v in heavy.items()})
        for k, v in steps_in(name).items():
            said.setdefault(k, set()).add(v)
    for kind, got_kg in said.items():
        if kind in steps or len(got_kg) > 1:
            steps[kind] = steps.get(kind, set()) | got_kg
    for name in (re.sub(r"\s+", "", n) for n in remove if n.strip()):
        one = {k: v for k, v in steps_in(name).items() if v in steps.get(k, ()) and len(steps[k]) > 1}
        if one:
            for k, v in one.items():
                steps[k].discard(v)
            continue
        kinds = kinds_in(name) | ({names[name]} if name in names else set())
        steps = {k: v for k, v in steps.items() if k not in kinds}
        gear = [g for g in gear if g not in kinds]
        kg = {k: v for k, v in kg.items() if k not in kinds}
        custom = [c for c in custom if c != name and not (kinds & kinds_in(c))]
    kg.update({k: max(v) for k, v in steps.items()})
    return [g for g in GEAR if g in gear], clean_custom(custom), kg, {k: sorted(v) for k, v in steps.items()}


def undo_changes(items: Sequence[Item], item_id: str) -> list[Change] | None:
    """撤销对话里确认后存的那一条器材（§344）：它标成被取代、它取代的那几条恢复；它已经不是现在这条（之后又改过）返回 None。"""
    it = next((x for x in items if x.id == item_id and x.category == "equipment"), None)
    if it is None or it.status != "active":
        return None
    was = [x for x in items if x.id in (it.data.get("was") or [])]
    return [Change(kind="status", id=it.id, status="superseded"), *(Change(kind="status", id=x.id, status="active") for x in was)]


def current(items: Sequence[Item]) -> list[Item]:
    from ironm_agent.latest import current as latest

    return [x for x in latest(items) if x.category == "equipment" and x.status == "active"]


def read(items: Sequence[Item]) -> dict[str, Any]:
    """现在记的场所与器材：known（记过没有）、place、gear（家里有的）、text（记的原话，给他看）。"""
    mine = current(items)
    if not mine:
        return {"known": False, "place": None, "gear": [], "custom": [], "max_kg": {}, "tiers": {}, "text": "", "form": False}
    texts = [x.content for x in mine]
    joined = "；".join(texts)
    form = len(mine) == 1 and mine[0].evidence == FORM  # 就是档案里填的那一条：页面不再重复原话
    if all(x.data for x in mine) and (
        not form or "custom" in mine[0].data
    ):  # 有字段：照字段（§150）
        placed = [x.data["place"] for x in mine if x.data.get("place")]
        have = {g for x in mine for g in x.data.get("gear") or []}
        added = clean_custom([c for x in mine for c in x.data.get("custom") or []])
        if not placed:  # 都是补充一句的（没说在哪练）：照原来按句子认（"家里有…"算在家）
            gym, home = bool(_GYM.search(joined)), bool(_HOME.search(joined))
            placed = ["both" if gym and home else "gym" if gym else "home"] if gym or home else []
        kg = {k: v for x in mine for k, v in (x.data.get("max_kg") or {}).items() if k in have}
        steps = {k: v for x in mine for k, v in (x.data.get("tiers") or {}).items() if k in have}
        return {"known": True, "place": placed[-1] if placed else None,
                "gear": [g for g in GEAR if g in have], "custom": added, "max_kg": kg, "tiers": steps, "text": joined, "form": form}  # fmt: skip
    gym, home = bool(_GYM.search(joined)), bool(_HOME.search(joined))
    place: Place | None = "both" if gym and home else "gym" if gym else "home" if home else None
    # 家里有什么：只看说家里的那几句（健身房那句会被认成"器械都有"）
    home_texts = [t for t in texts if not _GYM.search(t) or _HOME.search(t)]
    found = equipment_of([_GYM.sub("", t) for t in home_texts]) or frozenset()
    gear = [g for g in GEAR if g in found]
    custom: list[str] = []
    if (
        form
    ):  # 表单写的那句"家里有 A、B、C"：按原样分出勾的和自己加的（划船机不会让"健身器械"被勾上）
        names = [re.sub(r"（.*?）", "", n) for n in joined.split("家里有", 1)[1].split(_SPLIT)] if "家里有" in joined else []
        gear = [g for g in GEAR if GEAR_NAMES.get(g, g) in names]
        custom = clean_custom(names)
    return {"known": True, "place": place, "gear": gear, "custom": custom, "max_kg": {}, "tiers": {},
            "text": joined, "form": form}  # fmt: skip


@dataclass(frozen=True)
class Tiers:
    """他家里有哪几档哑铃、壶铃（§521）。没填档位、去健身房练的 kg 是空的，哪个动作都不限。"""

    kg: Mapping[str, tuple[float, ...]]
    gear: frozenset[str]

    def of(self, exercise: str) -> tuple[float, ...]:
        """这个动作能用的档位；空表示不限（没填、不用哑铃壶铃、还能用别的加重）。"""
        m = find(exercise) if self.kg else None
        if m is None:
            return ()
        have = [e for e in m.exercise.equipment if e in self.gear and e in ("哑铃", "杠铃", "壶铃", "器械")]
        if not have or any(e not in self.kg for e in have):
            return ()
        return tuple(sorted({x for e in have for x in self.kg[e]}))

    def down(self, exercise: str, kg: float) -> float | None:
        return step_down(self.of(exercise), kg)


def step_down(steps: Sequence[float], kg: float) -> float | None:
    """落到有的那档，两档之间取轻的；最轻的也比它重是 None；不限的原样返回。"""
    return kg if not steps else max((x for x in steps if x <= kg + 1e-9), default=None)


BAR_STEP = 2.5  # 杠铃两边各加最小的片，一档差这么多


def step_kg(exercise: str) -> float:
    """这个动作的重量差多少才配得出来（§546）：只能用杠铃做的 2.5 公斤，别的 0.5 公斤。"""
    m = find(exercise)
    return BAR_STEP if m is not None and set(m.exercise.equipment) & {"杠铃", "哑铃", "壶铃", "器械"} == {"杠铃"} else 0.5


def fits(exercise: str, kg: float, last: float | None = None) -> bool:
    """配不配得出来：档位的整数倍，或者从上次真用过的重量加减几档（他的杆可能不是 20 公斤）。"""
    step = step_kg(exercise)
    return any(abs(x / step - round(x / step)) < 1e-6 for x in (kg, kg - (last or 0)))


def fit_down(exercise: str, kg: float) -> float:
    step = step_kg(exercise)
    return math.floor(kg / step + 1e-9) * step


def too_heavy(steps: Sequence[float], than: str = "建议") -> str:
    return f"你最轻的是 {steps[0]:g} 公斤，比{than}的重"


def tiers_of(items: Sequence[Any]) -> Tiers:
    from ironm_agent.exercises import EQUIPMENT as ALL
    from ironm_agent.facts import equipment

    have = equipment(items) or frozenset()
    got = {} if have == frozenset(ALL) else read(items)["tiers"]
    return Tiers({k: tuple(v) for k, v in got.items()}, frozenset(have))


def missing(plan: Plan | None, equipment: frozenset[Equipment] | None) -> list[str]:
    """计划里要用他没有的器械的动作（去重，按出现先后）。"""
    if plan is None or equipment is None:
        return []
    out: list[str] = []
    for s in plan.sessions:
        for x in s.items:
            m = find(x.exercise)
            if m is not None and not equipment_ok(m, equipment) and x.exercise not in out:
                out.append(x.exercise)
    return out
