"""动作的结构化标注与替代动作：按同一动作模式、现有器械、伤病部位找更容易、相近或更难的动作。"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator

from ironm_agent import body
from ironm_agent.common import ContractModel
from ironm_agent.exercises import EQUIPMENT, LIBRARY_BASE, Equipment, Exercise, library
from ironm_agent.protools.result import Result
from ironm_agent.yamlfile import load_yaml

TAGS_PATH = Path(__file__).parent.parent / "exercise_tags.yaml"

type Pattern = Literal[
    "squat", "hinge", "lunge", "bridge", "h_push", "v_push", "h_pull", "v_pull", "shoulder",
    "curl", "extension", "calf", "abduction", "core", "plyo", "cardio", "stretch",
]  # fmt: skip
type Joint = Literal[
    "joint.shoulder", "joint.elbow", "joint.wrist", "joint.cervical", "joint.lumbar", "joint.hip",
    "joint.knee", "joint.ankle",
]  # fmt: skip
type Direction = Literal["easier", "similar", "harder", "any"]

PATTERN_NAMES: dict[str, str] = {
    "squat": "蹲", "hinge": "髋铰链（硬拉类）", "lunge": "单腿", "bridge": "臀桥类",
    "h_push": "水平推", "v_push": "垂直推（推举）", "h_pull": "水平拉（划船）",
    "v_pull": "垂直拉（下拉、引体）", "shoulder": "肩部小肌群", "curl": "弯举", "extension": "臂屈伸",
    "calf": "小腿", "abduction": "髋外展", "core": "核心", "plyo": "跳跃全身", "cardio": "有氧",
    "stretch": "拉伸放松",
}  # fmt: skip
JOINT_NAMES: dict[str, str] = {n.code: n.name for n in body.table().of_level("joint")}
# 同一模式里找不到合适的动作时，到相近的模式里找
RELATED: dict[str, tuple[str, ...]] = {
    "squat": ("lunge", "bridge"), "lunge": ("squat", "bridge"), "hinge": ("bridge",),
    "bridge": ("hinge",), "h_push": ("v_push",), "v_push": ("shoulder", "h_push"),
    "h_pull": ("v_pull",), "v_pull": ("h_pull",), "shoulder": ("v_push",), "extension": ("h_push",),
    "abduction": ("bridge",), "plyo": ("cardio", "squat"),
}  # fmt: skip
# 多关节的主要动作（估算时长时组间休息按大动作算）
COMPOUND: frozenset[str] = frozenset(
    {"squat", "hinge", "lunge", "h_push", "v_push", "h_pull", "v_pull", "plyo"}
)
LEVELS = {"入门": 0, "进阶": 1}


class Tag(ContractModel):
    pattern: Pattern
    groups: tuple[str, ...] = ()  # 算每周组数的分组（编码）；有氧、拉伸、全身跳跃类不写
    muscles: tuple[str, ...] = ()  # 人体图的细分肌肉（编码）：主要练到
    assist: tuple[str, ...] = ()  # 辅助练到
    stress: tuple[Joint, ...] = ()
    friendly: tuple[Joint, ...] = ()

    @model_validator(mode="after")
    def _codes(self) -> Tag:
        nodes = body.table().nodes
        for code in self.groups:
            if code not in nodes or nodes[code].level not in ("part", "group"):
                raise ValueError(f"分组不是部位或肌群编码：{code}")
        for code in (*self.muscles, *self.assist):
            if code not in nodes or nodes[code].level != "muscle":
                raise ValueError(f"不是细分肌肉编码：{code}")
        if set(self.muscles) & set(self.assist):
            raise ValueError("同一块肌肉不能既是主要又是辅助")
        return self


class TagFile(ContractModel):
    version: str
    review: str
    tags: dict[str, Tag]


@dataclass(frozen=True)
class Move:
    exercise: Exercise
    tag: Tag
    ref: str  # 动作库条目编号（K9..），引用时写这个

    @property
    def name(self) -> str:
        return self.exercise.name

    @property
    def compound(self) -> bool:
        return self.tag.pattern in COMPOUND


@cache
def moves(path: Path = TAGS_PATH) -> tuple[Move, ...]:
    """动作库里每个动作和它的标注；两边的编号对不上时报错（加了动作要同时补标注）。"""
    tags = TagFile.model_validate(load_yaml(path), strict=False).tags
    lib = library().exercises
    ids = {x.id for x in lib}
    if set(tags) != ids:
        raise ValueError(f"动作标注与动作库对不上：{sorted(set(tags) ^ ids)}")
    return tuple(Move(x, tags[x.id], f"K{LIBRARY_BASE + i}") for i, x in enumerate(lib, start=1))


_BRACKET = re.compile(r"[（(].*?[)）]")


# 常见叫法 → 动作库里的名字：名字里看不出来的（"骑车"认不到"骑行（动感单车）"，记录器就会让人填重量，§196 复核）
SAYS: dict[str, str] = {
    "动感单车": "骑行（动感单车）", "健身车": "骑行（动感单车）", "骑自行车": "骑行（动感单车）", "自行车": "骑行（动感单车）",
    "骑车": "骑行（动感单车）", "单车": "骑行（动感单车）",
    "散步": "快走", "步行": "快走", "健走": "快走", "走路": "快走",
}  # fmt: skip


_TIME = re.compile(r"秒|分钟")
TIMED_REPS = "30–45 秒"  # 换成按秒做的动作时的写法（同排计划，〔经验〕）
_SIDES = re.compile(r"每侧\s*")


def _same_gear(text: str) -> str:
    """名字里器材的别的叫法换成动作库用的（"弹力绳划船"→"弹力带划船"，§327）。"""
    from ironm_agent.gear_words import WORDS

    return WORDS["弹力带"].sub("弹力带", text)


def exact(name: str) -> Move | None:
    """只认动作库里的全名（括号里的说明不算）：改次数写法时不按相近的名字猜。"""
    text = _same_gear(_BRACKET.sub("", name).strip())
    return next((m for m in moves() if m.name == text or _BRACKET.sub("", m.name) == text), None)


def fit_reps(name: str, reps: str) -> str:
    """次数写法跟着动作走（§316）：双腿一起做的动作去掉"每侧"；认不出的动作不动。"""
    m = exact(name)
    if m is None or m.exercise.sides or "每侧" not in reps:
        return reps
    return _SIDES.sub("", reps).strip() or reps


def timed_as_count(name: str, reps: str) -> bool:
    """按秒做的动作次数写成了次数（§316）。"""
    m = exact(name)
    return m is not None and m.exercise.timed and not _TIME.search(reps)


@cache
def _by_id() -> dict[str, Move]:
    return {m.exercise.id: m for m in moves()}


def find(name: str) -> Move | None:
    """按名字找动作（§328）：动作库全名 → 修正表 → 常见说法 → 器材换成动作库的叫法后再查一遍。
    不按"名字里包含"猜；都对不上就是动作库里没有。"""
    from ironm_agent import exercise_names

    if not name or not name.strip():
        return None
    table = exercise_names.table()
    found = table.lookup(name) or table.lookup(_same_gear(name))
    return _by_id().get(found) if found else None


def key(name: str) -> str:
    """判断是不是同一个动作用的键：认得到的是动作的码，认不到的就是名字本身（只和一字不差的算同一个）。"""
    m = find(name)
    return m.exercise.id if m is not None else " ".join(name.split())


def same(a: str, b: str) -> bool:
    """两个名字是不是同一个动作（§328 需求 5：各处都用这一个办法）。"""
    return bool(a and b and a.strip() and key(a) == key(b))


def nearest(name: str, k: int = 3) -> list[Move]:
    """认不到的名字最接近动作库里的哪几个（给作答模型提示用，§328 需求 6）；认得到的返回空。"""
    from difflib import SequenceMatcher

    from ironm_agent import exercise_names

    if not name.strip() or find(name) is not None:
        return []
    text = exercise_names.norm(_same_gear(name))
    names = exercise_names.table().names
    scored: list[tuple[float, int, Move]] = []
    for i, m in enumerate(moves()):
        said = names.get(m.exercise.id)
        texts = [m.name, *(said.says if said else ())]
        best = max(SequenceMatcher(None, text, exercise_names.norm(t)).ratio() for t in texts)
        if exercise_names.norm(m.name) in text:  # 名字里带着整个动作名的排前面
            best += 1
        scored.append((best, -i, m))
    return [
        m for score, _, m in sorted(scored, key=lambda x: x[:2], reverse=True)[:k] if score >= 0.4
    ]


def unknown_note(names: Iterable[str]) -> str:
    """这些名字里动作库没有的，和各自最接近的动作（§328 需求 6）：照写不拦，只告诉作答模型；都认得到返回空。"""
    parts = []
    for name in dict.fromkeys(n for n in names if n and n.strip()):
        if find(name) is not None:
            continue
        close = "、".join(m.name for m in nearest(name))
        parts.append(f"{name}（最接近的是{close}）" if close else name)
    return "、".join(parts)


def equipment_ok(move: Move, available: frozenset[Equipment] | None) -> bool:
    """None 表示不知道他有什么器械：不拦。"""
    return available is None or any(e in available for e in move.exercise.equipment)


def stressed(move: Move, injured: Collection[str]) -> list[str]:
    return [j for j in move.tag.stress if j in injured]


def equipment_of(texts: Iterable[str]) -> frozenset[Equipment] | None:
    """从他说过的器械与场地（记忆）认出有哪些器械；什么都没说过时返回 None（不知道）。"""
    joined = "".join(texts)
    if not joined.strip():
        return None
    if re.search(r"健身房|健身中心|器械都有", joined):
        return frozenset(EQUIPMENT)
    from ironm_agent.gear_words import kinds_in  # 说法只有一份（§327）

    return frozenset({"自重", *kinds_in(joined)})


@cache
def _loading(joint: str) -> frozenset[str]:
    """哪几类动作算压这个部位：这类里过半的动作标了压它（§544）。"""
    seen: dict[str, list[bool]] = {}
    for m in moves():
        seen.setdefault(m.tag.pattern, []).append(joint in m.tag.stress)
    return frozenset(p for p, hits in seen.items() if sum(hits) * 2 > len(hits))


def _reasons(target: Move, m: Move, injured: Collection[str]) -> str:
    out = []
    if m.tag.pattern == target.tag.pattern:
        out.append(f"同为{PATTERN_NAMES[m.tag.pattern]}动作")
    else:
        out.append(f"相近的{PATTERN_NAMES[m.tag.pattern]}动作")
    spared = [JOINT_NAMES[j] for j in injured if j in target.tag.stress and j not in m.tag.stress]
    if spared:
        out.append("不给" + "、".join(spared) + "加负担")
    kind = [JOINT_NAMES[j] for j in m.tag.friendly if j in injured]
    if kind:
        out.append("常用来照顾" + "、".join(kind))
    diff = LEVELS[m.exercise.level] - LEVELS[target.exercise.level]
    out.append({-1: "比原动作容易", 0: "难度相近", 1: "比原动作难"}[diff])
    return "，".join(out)


def ranked(
    target: Move,
    *,
    equipment: frozenset[Equipment] | None,
    injured: Collection[str] = (),
    sore: Collection[str] = (),
    direction: Direction = "any",
    k: int = 4,
) -> list[Move]:
    """按器械、伤处和难度方向给一个动作排出替代动作（第一个最合适）。
    sore 是这几天正疼的部位：先停负重，压它的那几类整类不给，轻一点的同类也不给（§544）。"""
    level = LEVELS[target.exercise.level]
    scored: list[tuple[int, int, Move]] = []
    for i, m in enumerate(moves()):
        if m is target or not equipment_ok(m, equipment) or stressed(m, [*injured, *sore]):
            continue
        if any(m.tag.pattern in _loading(j) for j in sore):
            continue
        same = m.tag.pattern == target.tag.pattern
        if not same and (
            direction == "similar" or m.tag.pattern not in RELATED.get(target.tag.pattern, ())
        ):
            continue
        diff = LEVELS[m.exercise.level] - level
        if (direction == "easier" and diff > 0) or (direction == "harder" and diff < 0):
            continue
        score = (3 if same else 1) + 2 * len([j for j in m.tag.friendly if j in injured])
        score += (
            1 if (direction == "easier" and diff < 0) or (direction == "harder" and diff > 0) else 0
        )
        scored.append((score, i, m))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [m for _, _, m in scored[:k]]


def substitutes(
    name: str,
    *,
    equipment: frozenset[Equipment] | None,
    injured: Collection[str] = (),
    sore: Collection[str] = (),
    direction: Direction = "any",
    k: int = 4,
) -> Result:
    target = find(name)
    if target is None:
        return Result.note(
            f"动作库里没有「{name}」，找不到它的替代；可以按动作模式凭经验给，并说明是经验。"
        )
    picked = ranked(target, equipment=equipment, injured=injured, sore=sore, direction=direction, k=k)
    injured = tuple(dict.fromkeys([*injured, *sore]))
    have = "、".join(sorted(equipment)) if equipment is not None else "不知道（没说过）"
    hurt = "、".join(JOINT_NAMES[j] for j in injured) or "无"
    load = (
        "会给" + "、".join(JOINT_NAMES[j] for j in target.tag.stress) + "加负担"
        if target.tag.stress
        else "对关节的负担较小"
    )
    head = (
        f"「{target.name}」〔{target.ref}〕是{PATTERN_NAMES[target.tag.pattern]}动作，{load}。"
        f"条件：器械 {have}；伤病部位 {hurt}。"
        + (f"{'、'.join(JOINT_NAMES[j] for j in sore)}这几天正疼：这个部位先停负重，会压到它的那几类动作都没列，轻一点的同类也先不做。"
           "只有问清是做某个动作才疼、不超过 5 分、第二天早上前消退、不一周比一周重的，才改着练（K33）。" if sore else "")
    )
    library_says = "" if sore else f"动作库给它的替代〔{target.ref}〕：更容易 {target.exercise.easier}；更难 {target.exercise.harder}"
    if not picked:
        return Result(
            notes=tuple(x for x in (head, "按这些条件，动作库里没有合适的替代动作" + ("，这几天先练别的部位。" if sore else "。"), library_says) if x),
            entries=(target.ref,),
        )
    lines = [
        f"- {m.name}〔{m.ref}〕（{m.exercise.level}；器械：{'、'.join(m.exercise.equipment)}）：{_reasons(target, m, injured)}"
        for m in picked
    ]
    return Result(
        notes=tuple(x for x in (head, "可以换成：", *lines, library_says) if x),
        entries=(target.ref, *(m.ref for m in picked)),
    )
