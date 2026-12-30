"""器材的说法（§327）：同一样器材的各种叫法认成同一样，哑铃、壶铃、杠铃带的重量也认出来。

器材页、建档、对话里记的、排计划、换动作、建议重量都用这一份，不另写一套。不读写存储。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from ironm_agent.exercises import Equipment

# 家里可能有的几样 → 说法。自重不用认；"健身房""器械都有"由调用的地方单独处理。
WORDS: dict[Equipment, re.Pattern[str]] = {
    "哑铃": re.compile(r"哑铃"),
    "壶铃": re.compile(r"壶铃"),
    "弹力带": re.compile(r"弹力带|弹力绳|弹力圈|拉力带|拉力绳|阻力带|阻力绳|阻力圈|迷你带"),
    "杠铃": re.compile(r"杠铃(?!片)"),
    "单杠": re.compile(r"单杠|引体杆|引体|门框杆"),
    "器械": re.compile(r"器械|动感单车|单车|跑步机|划船机|椭圆机|龙门架|史密斯"),
}
HEAVY: tuple[Equipment, ...] = ("哑铃", "壶铃", "杠铃")  # 记得下"最重几公斤"的几样
STEPPED: tuple[Equipment, ...] = ("哑铃", "壶铃")  # 记得下有哪几档的（§521）
MAX_KG = 300.0
MAX_STEPS = 30  # 一样最多记几档

_NUM = r"(\d{1,3}(?:\.\d{1,2})?)"
_UNIT = r"\s*(kg|KG|Kg|公斤|千克|斤)"
_AMOUNT = rf"{_NUM}(?:\s*(?:kg|KG|Kg|公斤|千克|斤)?\s*[-–~～到至]\s*{_NUM})?{_UNIT}"
# "1kg哑铃""一对 5 公斤的哑铃""哑铃 10kg""哑铃（最重 8 公斤）""可调哑铃 2–24 公斤"
_BEFORE = re.compile(rf"{_AMOUNT}[^、，,；;。和及\d]{{0,4}}?(哑铃|壶铃|杠铃)(?!片)")
_AFTER = re.compile(rf"(哑铃|壶铃|杠铃)(?!片)[^、，,；;。和及\d]{{0,5}}?{_AMOUNT}")
_NOT = re.compile(r"没有|没|无|不是|不要|送人|卖了|扔了")


def kinds_in(text: str) -> set[Equipment]:
    """原话里提到的器材（不管否定，否定由调用的地方判断）。"""
    return {g for g, p in WORDS.items() if p.search(text)}


def _kg(raw: str, unit: str) -> float:
    v = float(raw)
    return v / 2 if unit == "斤" else v


def weights_in(text: str) -> dict[Equipment, float]:
    """说到的哑铃、壶铃、杠铃最重几公斤；同一样说了几次取最重的。前面紧挨着"没有"的不算。"""
    out: dict[Equipment, float] = {}

    def keep(kind: str, lo: str, hi: str | None, unit: str, start: int) -> None:
        if _NOT.search(text[max(0, start - 4) : start]):
            return
        kg = _kg(hi or lo, unit)
        if 0 < kg <= MAX_KG:
            k: Equipment = kind  # type: ignore[assignment]
            out[k] = max(out.get(k, 0.0), kg)

    for m in _BEFORE.finditer(text):
        keep(m.group(4), m.group(1), m.group(2), m.group(3), m.start())
    for m in _AFTER.finditer(text):
        keep(m.group(1), m.group(2), m.group(3), m.group(4), m.start())
    return out


def steps_in(text: str) -> dict[Equipment, float]:
    """"5 公斤哑铃"这样说的是哪一档（§521）；可调的、写范围的（"2–24 公斤"）不是一档。"""
    if "可调" in text or any(m.group(2) for m in _BEFORE.finditer(text)) or any(m.group(3) for m in _AFTER.finditer(text)):
        return {}
    return {k: v for k, v in weights_in(text).items() if k in STEPPED}


def steps_text(steps: Iterable[float]) -> str:
    """"5、7.5、10 公斤"。"""
    return "、".join(f"{x:g}" for x in steps) + " 公斤"


def merge(*parts: Mapping[str, float]) -> dict[Equipment, float]:
    """后面的盖前面的（同一件事最近的说法为准）。"""
    out: dict[Equipment, float] = {}
    for p in parts:
        for k, v in p.items():
            if k in HEAVY and isinstance(v, (int, float)) and 0 < v <= MAX_KG:
                out[k] = float(v)
    return out


def kg_line(kg: Mapping[str, float], tiers: Mapping[str, Iterable[float]] | None = None) -> str:
    """"哑铃只有 5、10 公斤的、壶铃最重 8 公斤"；没有就是空串。"""
    tiers = tiers or {}
    return "、".join(f"{g}只有 {steps_text(tiers[g])}的" if g in tiers else f"{g}最重 {kg[g]:g} 公斤"
                     for g in HEAVY if g in kg or g in tiers)  # fmt: skip


def labelled(equipment: Iterable[str], kg: Mapping[str, float]) -> str:
    """器材清单带上重量："自重、哑铃（最重 1 公斤）、弹力带"。"""
    return "、".join(f"{e}（最重 {kg[e]:g} 公斤）" if e in kg else e for e in equipment)
