"""视频出方案（spec [2026-10-23] §201、§337）：视频文字（和画面上的字）→ 原博主方案（照原话、标秒数）→ 按这个人改的方案。

判断交给模型，按页面规程「视频出方案」（page_skills/video-plan/SKILL.md）；确定的事由代码做：
- 原版核对：每项的原话要在那一秒附近的转写（或画面上的字）里找得到；动作名或它的常见说法要在那段原文里出现（§337 需求 1）；
  组数、次数、重量、休息、每周几次的数要挨着它的单位出现在那段原文里（"三组""12次""60秒"，肌肉名、序数里的数不算，需求 2）；
  同一个动作那段里同一项说了两个数的，以后说的为准（需求 3）；说的和画面上写的不一样，两个都列给他选（需求 10）。
  找不到就退回重写；离谱的数（30 组、900 秒休息）标出来请他看一眼。
- 动作名对到动作库（protools.movement.find），对不上的留原叫法、存的时候加进"我的动作"。
- 讲了几套就存几套；"按你改"按他选的那套改（默认第一套），不让模型挑（需求 4）。
- 改的版本过现有的计划检查（器械、伤处、特殊人群、天数时长），过不了退回重改；不出时写明原因。
  改了哪里由代码逐项对比原版得出，模型只写每处的理由（需求 6）；%1RM、RPE 由代码按他的记录换成公斤（需求 9）。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from ironm_agent.exercises import EQUIPMENT, Equipment
from ironm_agent.llm import LLM, parse_json
from ironm_agent.protools.movement import find, same
from ironm_agent.skills import page_skill
from ironm_agent.training import Plan, PlanItem, Session

SKILL_ID = "video-plan"
WINDOW = 25.0  # 原话、数字在那一秒前后多少秒里找
EXTRACT_TRIES = 3  # 原版最多交几次（第一次 + 退回两次）
ADAPT_TRIES = 4
NEXT_PAD = 10.0  # 数字可以在这个动作开头到下一个动作开头（再多 10 秒）之间说
LAST_SPAN = 120.0  # 最后一个动作往后找多久
DEFAULT_DAYS = (1, 3, 5)  # 博主没说每周几次：至少按每周 3 次排（周一三五）；讲了更多天按讲的（§332 需求 10）
SPREAD = {1: (1,), 2: (1, 4), 3: (1, 3, 5), 4: (1, 2, 4, 5), 5: (1, 2, 3, 5, 6), 6: (1, 2, 3, 4, 5, 6), 7: (1, 2, 3, 4, 5, 6, 7)}
DEFAULT_SETS = 3
MAX_DAYS = 7
MAX_ITEMS = 10  # 一次训练最多几个动作（和计划的上限一样，training.Session）
WEEK_CN = "一二三四五六日"
NOTE_MAX = 80  # 和 training.PlanItem.note 的上限一样：存进"我的方案"的出处只能放这么多（§337 需求 8）
QUOTE_MIN = 8  # 备注放不下时原话至少留几个字
KG_STEP = 2.5  # %1RM、RPE 换成公斤后向下取到 2.5 公斤（偏保守，和 protools.strength.load_for 一样）
MAX_SCREEN_LINES = 80
KINDS = ("plan", "not_plan", "diet")
_PUNCT = re.compile(r"[\s，。？！、,.?!；;：:“”\"'（）()《》「」…—\-·]")
_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_NUM = re.compile(r"[零〇一二两三四五六七八九十百]+")
_AR_NUM = re.compile(r"\d+(?:\.\d+)?")


# ---- 数字和原文 ---------------------------------------------------------------------------------


def _cn_value(s: str) -> int | None:
    """中文数字（到几百）→ 整数；"十二"→12，"八十"→80，"一百二十"→120，"两"→2。"""
    if not s:
        return None
    total, cur = 0, 0
    for ch in s:
        if ch in _CN:
            cur = _CN[ch]
        elif ch == "十":
            total += (cur or 1) * 10
            cur = 0
        elif ch == "百":
            total += (cur or 1) * 100
            cur = 0
    return total + cur


def numbers_in(text: str) -> set[float]:
    """一段话里出现的所有数：阿拉伯数字和中文数字都算（"12次""十二次""两轮"）。只用来看一项有没有写数；
    核对原版用 bound_numbers（数要挨着单位）。"""
    out = {float(x) for x in _AR_NUM.findall(text or "")}
    for m in _CN_NUM.findall(text or ""):
        v = _cn_value(m)
        if v is not None:
            out.add(float(v))
    return out


# 数挨着的单位 → 这个数说的是什么（§337 需求 2）。"三角肌""四头肌""第一个""做一下"里的数不挨这些单位，不算
_UNIT_KIND = {
    "组": "sets", "轮": "sets", "遍": "sets", "sets": "sets", "set": "sets",
    "次": "count", "个": "count", "下": "count", "reps": "count", "rep": "count",
    "秒钟": "time", "秒": "time", "分钟": "time", "分": "time", "s": "time", "min": "time",
    "公斤": "weight", "千克": "weight", "kg": "weight", "斤": "weight", "磅": "weight", "lbs": "weight", "lb": "weight",
    "%": "percent",
    "天": "day", "练": "day",
}  # fmt: skip
_NUM = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百]+)"
_SEP = r"\s*(?:到|至|或者|或|、|-|–|—|~|～)\s*"
_START = r"(?<![\d.零〇一二两三四五六七八九十百第])"  # 从一个数的开头算起；"第"后面的是序数
_UNITS = "|".join(sorted(map(re.escape, _UNIT_KIND), key=len, reverse=True))
_WITH_UNIT = re.compile(rf"{_START}({_NUM}(?:{_SEP}{_NUM})*)\s*({_UNITS})", re.I)
_PERCENT = re.compile(rf"百分之({_NUM})")
_RPE = re.compile(rf"RPE\s*({_NUM})", re.I)
_TIMES = re.compile(rf"{_START}({_NUM})\s*[×xX*]\s*({_NUM})(?![\d])")  # 画面上的表格常写"4×10"：组 × 次
_ONE_RM = re.compile(r"1\s*RM", re.I)
_NOT_COUNT = ("动作", "训练", "部分", "阶段", "问题", "方面", "月", "星期", "礼拜", "小时", "人", "要点", "地方", "肌", "点")
_ROUNDS = ("循环", "回合")
_REST_WORDS = ("休息", "歇", "间歇", "间隔", "停")
_WEEK_WORDS = ("周", "星期", "礼拜")
_CORRECTION = re.compile(r"不对|改成|改为|换成|算了|还是|说错|更正|不是.{0,6}是")
_STEP_WORDS = ("加", "增", "减", "涨", "多")  # 12-02 视频考题："下周每个加两公斤半"被当成硬拉强度的改口
_RIR_WORDS = ("还能", "还可以", "再做", "还剩", "余力", "留")  # 12-02 视频考题："RPE 八，就是做完还能再做两个"被当成改口
# 一项能用哪几种数：次数可以是次也可以是秒（平板支撑 30 秒）；每周几次可以说"次"也可以说"天""练"
FIELD_KINDS: dict[str, frozenset[str]] = {
    "sets": frozenset({"sets"}),
    "reps": frozenset({"count", "time", "rest"}),
    "rest": frozenset({"rest", "time"}),
    "load": frozenset({"weight", "percent", "rpe", "count"}),
    "days": frozenset({"count", "day"}),
}
# 中途改口看哪几种（§337 需求 3）：次数不看"休息 30 秒"，休息只看挨着"休息"的
CHANGE_KINDS: dict[str, frozenset[str]] = {
    "sets": frozenset({"sets"}),
    "reps": frozenset({"count", "time"}),
    "rest": frozenset({"rest"}),
    "load": frozenset({"weight", "percent", "rpe"}),
}
FIELD_CN = {"sets": "组数", "reps": "次数", "rest": "休息", "load": "重量", "days": "每周几次"}


@dataclass(frozen=True)
class Num:
    kind: str  # sets / count / time / rest / weight / percent / rpe / day
    values: tuple[float, ...]  # 时间一律换成秒（"一分钟"是 60）
    text: str  # 原文里那几个字，给人看
    span: bool = False  # "三到五组""三四组"：说的是一个范围，范围里的数都算

    def hits(self, v: float) -> bool:
        return v in self.values or (self.span and min(self.values) <= v <= max(self.values))


def _values(s: str) -> tuple[float, ...]:
    out: list[float] = []
    for m in re.finditer(_NUM, s):
        tok = m.group()
        if tok[0].isdigit():
            out.append(float(tok))
        elif re.fullmatch(r"[一二两三四五六七八九]{2}", tok):  # "三四组"：说的是 3 到 4
            out += [float(_CN[tok[0]]), float(_CN[tok[1]])]
        elif (v := _cn_value(tok)) is not None:
            out.append(float(v))
    return tuple(out)


def bound_numbers(text: str) -> list[Num]:
    """一段话里挨着单位的数（§337 需求 2）：每个数说的是组、次、秒、休息、重量、百分比、RPE 还是天。"""
    text = _ONE_RM.sub("RM", unicodedata.normalize("NFKC", text or ""))
    out: list[Num] = []
    taken: list[tuple[int, int]] = []
    for m in _TIMES.finditer(text):
        out += [Num("sets", _values(m.group(1)), f"{m.group(1)}组"), Num("count", _values(m.group(2)), f"{m.group(2)}次")]
        taken.append(m.span())
    for m in _PERCENT.finditer(text):
        out.append(Num("percent", _values(m.group(1)), m.group()))
        taken.append(m.span())
    for m in _RPE.finditer(text):
        out.append(Num("rpe", _values(m.group(1)), m.group()))
    for m in _WITH_UNIT.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        num, unit = m.group(1), m.group(2)
        kind = _UNIT_KIND[unit.lower()]
        after = text[m.end() : m.end() + 4]
        if unit.isascii() and unit.isalpha() and after[:1].isascii() and after[:1].isalpha():  # "3 squats"不是 3 秒
            continue
        before = text[max(0, m.start() - 6) : m.start()]
        if unit in ("个", "下"):
            if num == "一":  # "做一个俯卧撑""来一下"：不是次数
                continue
            if after.startswith(_ROUNDS):
                kind = "sets"
            elif after.startswith(_NOT_COUNT):
                continue
        if unit == "组" and after.startswith(("之间", "中间", "间")):
            continue
        if unit == "分" and after.startswith(("之", "化")):  # "三分之一""三分化"
            continue
        if kind == "time" and (any(w in before for w in _REST_WORDS) or after.lstrip().startswith(_REST_WORDS)):
            kind = "rest"
        if kind == "count" and unit == "次" and any(w in before[-4:] for w in _WEEK_WORDS):  # "一周练三次"说的是每周几次
            kind = "day"
        if kind == "count" and any(w in before for w in _RIR_WORDS):  # "还能再做两个"说的是余力（RPE 的解释），不是次数
            kind = "rir"
        values = _values(num)
        if after.startswith("半") and len(values) == 1:  # "两公斤半" = 2.5 公斤
            values = (values[0] + 0.5,)
        if unit.lower() in ("分钟", "分", "min"):  # 时间换成秒再比："休息一分钟"写成"60 秒"也对
            values = tuple(v * 60 for v in values)
        if kind == "weight" and any(w in before[-3:] for w in _STEP_WORDS):  # "下周每个加两公斤半"是每次加多少，不是用多重
            kind = "step"
        span = len(values) == 2 and not re.search("、|或", num)
        out.append(Num(kind, values, m.group().strip(), span))
    return out


def _bare(text: str) -> str:
    """去掉挨着单位的数（bound_numbers 读过的），剩下没写单位的。"""
    bare = unicodedata.normalize("NFKC", text)
    for rx in (_TIMES, _PERCENT, _RPE, _WITH_UNIT):
        bare = rx.sub(" ", bare)
    return bare


def value_numbers(value: Any) -> set[float]:
    """一项写的数：挨着单位的按单位读（分钟换成秒），没写单位的照原样。"""
    text = _ONE_RM.sub("RM", str(value))
    return {v for n in bound_numbers(text) for v in n.values} | numbers_in(_bare(text))


def _accepts(field_name: str, kind: str) -> frozenset[str]:
    if kind in ("time", "rest"):
        return frozenset({"time", "rest"})
    if field_name == "days" and kind in ("count", "day"):
        return frozenset({"count", "day"})
    return frozenset({kind})


def missing_numbers(field_name: str, value: Any, have: Sequence[Num]) -> list[float]:
    """value 里的数在 have 里找不到（要同一种：组对组、次对次）的那些。value 里没写单位的数按这一项的几种算。
    原文说的是范围（"三到五组"）时，范围里的数都算找得到。"""
    text = _ONE_RM.sub("RM", str(value))
    missing: list[float] = []
    covered: set[float] = set()

    def found(v: float, kinds: frozenset[str]) -> bool:
        return any(n.kind in kinds and n.hits(v) for n in have)

    for n in bound_numbers(text):
        for v in n.values:
            covered.add(v)
            if not found(v, _accepts(field_name, n.kind)):
                missing.append(v)
    kinds = frozenset().union(*(_accepts(field_name, k) for k in FIELD_KINDS[field_name]))
    for v in sorted(numbers_in(_bare(text)) - covered):  # 挨着单位的已经比过了，剩下没写单位的按这一项的几种比
        if not found(v, kinds):
            missing.append(v)
    return missing


def _plain(s: str) -> str:
    return _PUNCT.sub("", s or "")


def _flat(s: str) -> str:
    """比对动作名用：不分全角半角、大小写，去掉标点和空格。"""
    return _plain(unicodedata.normalize("NFKC", s or "")).lower()


def window(sentences: Sequence[Mapping[str, Any]], t: float, span: float = WINDOW) -> str:
    """那一秒前后的原文（接起来，便于找原话和数字）。"""
    return "".join(str(x.get("text", "")) for x in sentences if abs(float(x.get("t", 0)) - t) <= span)


def transcript_lines(sentences: Sequence[Mapping[str, Any]]) -> str:
    return "\n".join(f"[{float(x['t']):.0f}] {x['text']}" for x in sentences)


# ---- 动作名（§337 需求 1）-----------------------------------------------------------------------------

_GEAR_PREFIX = re.compile(r"^(自重|徒手|哑铃|杠铃|壶铃|弹力带|器械|绳索|史密斯|单臂|双臂)")
_BRACKET = re.compile(r"[（(].*?[)）]")


@cache
def _alias_map() -> dict[str, frozenset[str]]:
    from ironm_agent import exercise_names

    out: dict[str, set[str]] = {}
    for k, v in exercise_names.table().index.items():
        out.setdefault(v, set()).add(k)
    return {k: frozenset(v) for k, v in out.items()}


def _aliases(move_id: str) -> frozenset[str]:
    """动作库里这个动作的全名、常见说法、英文名、修正表和光秃秃的叫法（exercise_names 的词表，只读）。"""
    return _alias_map().get(move_id, frozenset())


def name_words(name: str) -> set[str]:
    """这个动作在原文里可能的叫法：写的名字、动作库里它的各种说法，再各去掉开头的器械词（"自重深蹲"→"深蹲"）。"""
    base = _flat(_BRACKET.sub("", name or ""))
    words = {base}
    m = find(name)
    if m is not None:
        words |= {_flat(w) for w in _aliases(m.exercise.id)} | {_flat(m.name)}
    words |= {_GEAR_PREFIX.sub("", w) for w in list(words)}
    return {w for w in words if len(w) >= 2}


def _close(heard: str, words: set[str]) -> bool:
    """原文里的叫法和动作名有一半以上的字一样、至少两个字（同音错字、少说了器械）。"""
    h = set(_flat(heard))
    return any(len(h & set(w)) >= 2 and len(h & set(w)) * 2 >= len(set(w)) for w in words if w)


# ---- 原版：格式和核对 ----------------------------------------------------------------------------


@dataclass
class Checked:
    problems: list[str] = field(default_factory=list)  # 退回重写的（给模型看）
    flags: list[str] = field(default_factory=list)  # 请他看一眼的（离谱的数、推算的、改口的、说的和画面不一样的）
    said: list[str] = field(default_factory=list)  # 和 problems 对应、给他看的话（不带内部字段名，§337 需求 12）
    sources: dict[tuple[int, str], dict[str, str]] = field(default_factory=dict)  # (第几套, 第几项) → 每项数的出处
    conflicts: list[dict[str, Any]] = field(default_factory=list)  # 说的和画面上写的不一样（§337 需求 10）

    def refuse(self, problem: str, said: str) -> None:
        self.problems.append(problem)
        self.said.append(said)


def each_item(raw: Mapping[str, Any], cap: bool = True) -> list[tuple[str, Any]]:
    """原版一份里每项的编号（"第几天.第几个"）和那一项：跳过没有动作的天；cap 时只要前 7 天、每天前 10 个（存进计划的那些）。
    核对、交给模型改、页面标出处和冲突（和页面上一样跳过空的天）、换回原版、选说的还是画面上的，都用这一个编号。"""
    days = [s for s in raw.get("sessions") or [] if isinstance(s, Mapping) and s.get("items")]
    return [(f"{si + 1}.{ii + 1}", it) for si, s in enumerate(days[:MAX_DAYS] if cap else days)
            for ii, it in enumerate(s["items"][:MAX_ITEMS] if cap else s["items"])]  # fmt: skip


def check_original(
    data: Mapping[str, Any], sentences: Sequence[Mapping[str, Any]], screen: Sequence[Mapping[str, Any]] = ()
) -> Checked:
    out = Checked()
    end = max((float(x.get("t", 0)) for x in [*sentences, *screen]), default=0.0) + 30
    kind = data.get("kind")
    if kind not in KINDS:
        out.refuse('kind 只能是 "plan"、"not_plan" 或 "diet"', "没判断出讲的是不是训练计划")
        return out
    plans = data.get("plans") or []
    if kind != "plan":
        if not str(data.get("about") or "").strip():
            out.refuse("不是训练计划时 about 要写一句它讲了什么", "没说清这个视频讲了什么")
        return out
    if not isinstance(plans, list) or not plans:
        out.refuse("kind 是 plan 时 plans 至少一份", "没整理出训练内容")
        return out
    derived_sets: dict[str, list[str]] = {}  # 同一个算法推出来的组数合成一句（"一轮加两轮，共 3 轮"：五个动作说一次）
    # 一个动作讲到下一个动作开始为止：讲了两套时，下一套的动作也算"下一个"，不把下一套的数算成这个动作的改口
    starts = sorted(float(it["t"]) for p in plans if isinstance(p, Mapping) for s in p.get("sessions") or []
                    for it in s.get("items") or [] if isinstance(it.get("t"), int | float))  # fmt: skip
    for pi, p in enumerate(plans):
        tag = f"第 {pi + 1} 份" if len(plans) > 1 else ""
        dq = p.get("days_quote") or None
        if p.get("days_per_week") is not None:
            near_days = bound_numbers(window(sentences, float(dq.get("t", -999)))) if isinstance(dq, Mapping) else []
            if missing_numbers("days", p["days_per_week"], near_days):
                out.refuse(f"{tag}每周 {p['days_per_week']} 次在原文里找不到；博主没说就写 null", "每周练几次在视频里没找到")
        sessions = p.get("sessions") or []
        if not sessions:
            out.refuse(f"{tag}没有训练内容", "没整理出训练内容")
        for s in sessions:
            names = [str(it.get("exercise") or "") for it in s.get("items") or []]
            twice = [n for n in dict.fromkeys(names) if n and names.count(n) > 1]
            if twice:
                out.refuse(f"「{'、'.join(twice)}」在同一天写了两项：先报动作、过一会儿说做几次的，合成一项（t 写开始讲这个动作的那一秒）",
                           f"「{'、'.join(twice)}」重复了")  # fmt: skip
        for no, it in each_item(p, cap=False):
            _check_item(out, pi, no, it, sentences, screen, starts, end, derived_sets)
    for how, names in derived_sets.items():
        who = "、".join(f"「{n}」" for n in dict.fromkeys(names))
        out.flags.insert(0, f"{who}的组数是推算的：{how}")
    return out


def _check_item(
    out: Checked, pi: int, no: str, it: Mapping[str, Any], sentences: Sequence[Mapping[str, Any]],
    screen: Sequence[Mapping[str, Any]], starts: list[float], end: float, derived_sets: dict[str, list[str]],
) -> None:  # fmt: skip
    name = str(it.get("exercise") or "").strip() or "?"
    try:
        t = float(it.get("t"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        out.refuse(f"「{name}」没写出自第几秒", f"「{name}」没标出自视频第几秒")
        return
    if not 0 <= t <= end:
        out.refuse(f"「{name}」的秒数 {t:.0f} 超出视频长度", f"「{name}」标的秒数超出了视频长度")
        return
    near = window(sentences, t)
    nxt = next((x for x in starts if x > t), t + LAST_SPAN)  # 跟练常是先报动作、过一会儿才说做几次
    prv = max((x for x in starts if x < t), default=-1.0)
    # 讲这个动作的那段（数要在这里找，§337 需求 2）：上一个动作开始以后（最多往前 25 秒）到下一个动作开始以前；
    # 以前前后各放宽 25 秒和 10 秒，相邻动作的"四组"也算进来，写错组数照样过
    end_at = nxt if nxt < t + LAST_SPAN else nxt + NEXT_PAD
    said = "".join(str(x.get("text", "")) for x in sentences
                   if (float(x.get("t", 0)) >= t - 0.5 or (prv < float(x.get("t", 0)) and float(x.get("t", 0)) >= t - WINDOW))
                   and float(x.get("t", 0)) < end_at)  # fmt: skip
    # 这个动作自己的那段（不含上一个动作；最后一个动作只看 25 秒，免得把结尾的闲话算成改口）
    own = [x for x in sentences if t - 0.5 <= float(x.get("t", 0)) < min(nxt, t + WINDOW if nxt == t + LAST_SPAN else nxt)]
    words = name_words(name)
    by_name = [x for x in screen if any(w in _flat(str(x.get("text", ""))) for w in words)]
    by_time = [x for x in screen if t - WINDOW <= float(x.get("t", 0)) <= nxt + NEXT_PAD]
    seen = "".join(str(x.get("text", "")) for x in [*by_name, *by_time])
    quote = _plain(str(it.get("quote") or ""))
    if not quote or quote not in _plain(near + "".join(str(x.get("text", "")) for x in own) + seen):
        out.refuse(f"「{name}」的原话在第 {t:.0f} 秒附近找不到，原话要照抄转写里的字", f"「{name}」的原话在视频那一秒附近没找到")
    # 需求 1：动作名（或它的常见说法）要在那段原文里，编一个动作配一句真原话过不了
    seg = _flat(near + "".join(str(x.get("text", "")) for x in own) + seen)
    if not any(w in seg for w in words):
        heard = str(it.get("said_as") or "")
        if heard and _flat(heard) and _flat(heard) in seg and _close(heard, words):
            out.flags.append(f"「{name}」原话里叫「{heard}」，看一眼是不是同一个动作")
        else:
            out.refuse(f"「{name}」这个动作名在第 {t:.0f} 秒那段原文里没有（动作库里它的各种叫法也没有）；照原文的叫法写，"
                       "原文是同音错字或叫法不同的，把原文里的字写进 said_as", f"「{name}」这个动作在视频那段里没听到")  # fmt: skip
    # 需求 2：数要挨着它的单位；需求 10：说的里没有、画面上写着的也算，记下出处
    derived = bool(str(it.get("how") or "").strip())
    said_nums, seen_nums = bound_numbers(said), bound_numbers(seen)
    src: dict[str, str] = {}
    for key in ("reps", "load", "rest") + (() if derived else ("sets",)):
        v = it.get(key)
        if v in (None, ""):
            continue
        if not missing_numbers(key, v, said_nums):
            src[key] = "said"
        elif seen_nums and not missing_numbers(key, v, seen_nums):
            src[key] = "screen"
        else:
            out.refuse(f"「{name}」的 {key}「{v}」在讲这个动作的那段原文里没有（数要挨着单位：几组、几次、几秒）；没说就写 null",
                       f"「{name}」的{FIELD_CN[key]}「{v}」在视频里没找到")  # fmt: skip
    if src:
        out.sources[(pi, no)] = src
    if derived and it.get("sets") is not None:
        derived_sets.setdefault(str(it["how"]).strip(), []).append(name)
    _changed_mind(out, name, t, it, own, derived)
    _said_vs_seen(out, pi, no, name, it, own, by_name or [x for x in screen if t - 0.5 <= float(x.get("t", 0)) < nxt])
    sets = it.get("sets")
    if isinstance(sets, int | float) and not 1 <= sets <= 10:
        out.flags.append(f"「{name}」{sets} 组，不太常见，看一眼视频")
    reps_n = max(numbers_in(str(it.get("reps") or "")), default=0)
    if reps_n > 100:
        out.flags.append(f"「{name}」{it.get('reps')}，不太常见，看一眼视频")
    rest = str(it.get("rest") or "")
    if rest and max(numbers_in(rest), default=0) > (10 if "分" in rest else 600):
        out.flags.append(f"「{name}」休息 {rest}，不太常见，看一眼视频")


def _changed_mind(
    out: Checked, name: str, t: float, it: Mapping[str, Any], own: Sequence[Mapping[str, Any]], derived: bool
) -> None:
    """需求 3：这个动作那段里同一项说了两个不同的数，以后说的为准，原话换成后说的那句。都写上了（金字塔、递减组）的不算改口。"""
    for key, kinds in CHANGE_KINDS.items():
        v = it.get(key)
        if v in (None, "") or (key == "sets" and derived):
            continue
        seq = [(x, n) for x in own for n in bound_numbers(str(x.get("text", ""))) if n.kind in kinds]
        distinct = list(dict.fromkeys(n.values for _, n in seq))
        if len(distinct) < 2:
            continue
        mine = value_numbers(v)
        if set().union(*map(set, distinct)) <= mine:
            continue
        first, (last_x, last) = seq[0][1], seq[-1]
        later = str(last_x.get("text", ""))
        if not _CORRECTION.search(later):  # 跟练里"最后一组了""最后十秒"不是改口：后说的那句要有改口的话才算（12-02 审查）
            continue
        if set(last.values) != mine:
            out.refuse(f"「{name}」的 {key} 前面说「{first.text}」、后面又说「{last.text}」（第 {float(last_x.get('t', t)):.0f} 秒）："
                       f"中途改口以后说的为准，{key} 写「{last.text}」，quote 换成后说的那句「{later}」",
                       f"「{name}」的{FIELD_CN[key]}中途改了口，没按后说的写")  # fmt: skip
        elif _plain(str(it.get("quote") or "")) not in _plain(later):
            out.refuse(f"「{name}」的 {key} 中途改口，按后说的「{last.text}」写对了，quote 也换成后说的那句「{later}」",
                       f"「{name}」中途改口的原话没换成后说的那句")  # fmt: skip
        else:
            out.flags.append(f"「{name}」中途改口：先说{first.text}，后来说{last.text}，按后说的")


def _said_vs_seen(
    out: Checked, pi: int, no: str, name: str, it: Mapping[str, Any],
    own: Sequence[Mapping[str, Any]], shown: Sequence[Mapping[str, Any]],
) -> None:  # fmt: skip
    """需求 10：同一个动作同一项，说的和画面上写的不一样：两个都列出来让他选。
    chosen 是现在用的那个（模型写的数是画面上的就是 screen，不然是 said），页面按它标选中。"""
    if not shown:
        return
    for key, kinds in CHANGE_KINDS.items():
        said = [n for x in own for n in bound_numbers(str(x.get("text", ""))) if n.kind in kinds]
        seen = [n for x in shown for n in bound_numbers(str(x.get("text", ""))) if n.kind in kinds]
        if not said or not seen or any(said[-1].hits(v) for v in seen[-1].values) or any(seen[-1].hits(v) for v in said[-1].values):
            continue
        a, b = said[-1].text, seen[-1].text
        mine = value_numbers(it.get(key) or "")
        use = "screen" if mine and all(seen[-1].hits(v) for v in mine) else "said"
        out.conflicts.append({"plan": pi, "no": no, "exercise": name, "field": key, "said": a, "screen": b,
                              "value": str(it.get(key) or ""), "chosen": use})  # fmt: skip
        out.flags.append(f"「{name}」的{FIELD_CN[key]}：视频里说的和画面上写的不一样（说的{a}，画面上{b}）")


# ---- 原版 → 能存的计划 -----------------------------------------------------------------------------


def _mmss(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def library_name(spoken: str) -> str | None:
    m = find(spoken)
    return m.name if m is not None else None


def source_note(it: Mapping[str, Any], fills: Sequence[str] = ()) -> str:
    """一项存进"我的方案"时的备注（§337 需求 8）：出自第几秒和原话放最前面，再放休息、推算、按常规补的；
    一共只能 80 字（PlanItem.note），放不下先截原话（至少留 8 个字），再截后面的。"""
    head = _mmss(float(it.get("t") or 0))
    tail_parts = []
    if it.get("rest"):
        tail_parts.append(f"休息{_clip(str(it['rest']), 12)}")
    if str(it.get("note") or "").strip():
        tail_parts.append(_clip(str(it["note"]), 12))
    if str(it.get("how") or "").strip():
        tail_parts.append(str(it["how"]).strip())
    tail_parts += list(fills)
    tail = "；".join(tail_parts)
    room = NOTE_MAX - len(head) - 2 - (len(tail) + 1 if tail else 0)
    if room < QUOTE_MIN and tail:
        tail = _clip(tail, max(1, NOTE_MAX - len(head) - 3 - QUOTE_MIN))
        room = NOTE_MAX - len(head) - 3 - len(tail)
    quote = _clip(str(it.get("quote") or ""), max(1, room))
    return _clip("；".join(x for x in (f"{head}「{quote}」", tail) if x), NOTE_MAX)


def _item_of(it: Mapping[str, Any]) -> tuple[PlanItem, bool]:
    """原版的一项 → 计划里的一项（没说的按常规补并写进备注）、是不是动作库里的。"""
    spoken = _clip(str(it.get("exercise") or "动作"), 20)  # 库里没有的存成"我的动作"，名字最长 20 字
    lib = library_name(spoken) if it.get("in_library", True) else None
    sets = it.get("sets")
    fills = []
    if not isinstance(sets, int | float) or isinstance(sets, bool) or not 1 <= sets <= 10:
        sets = DEFAULT_SETS
        fills.append("博主没说组数，按常规填的")
    reps = str(it.get("reps") or "").strip()
    if not reps:
        reps = "30 秒" if it.get("mode") in ("timed", "cardio") else "8–12"
        fills.append("博主没说次数，按常规填的")
    item = PlanItem(exercise=lib or spoken, sets=int(sets), reps=_clip(reps, 20),
                    load=_clip(str(it.get("load") or ""), 40), note=source_note(it, fills))  # fmt: skip
    return item, lib is not None


def numbered(raw: Mapping[str, Any]) -> dict[str, PlanItem]:
    """原版每项的编号（"第几天.第几个"，和交给模型、页面上的一样）→ 存进计划时的样子（库里的名字、按常规补过的）。"""
    out: dict[str, PlanItem] = {}
    for no, it in each_item(raw):
        try:
            out[no] = _item_of(it)[0]
        except Exception:  # 一项写坏了：这项没有编号，不影响别的
            continue
    return out


def to_plan(p: Mapping[str, Any]) -> tuple[Plan, list[str], list[dict[str, Any]]]:
    """原版的一份 → (能存进"我的方案"的计划, 存的时候补了什么, 库里没有的动作)。没说的按常规补并写进备注。"""
    filled: list[str] = []
    unknown: list[dict[str, Any]] = []
    raw_sessions = [s for s in p.get("sessions") or [] if s.get("items")]
    if not raw_sessions:
        raise ValueError("原版里没有能排的训练")
    if len(raw_sessions) > MAX_DAYS:  # 一周最多 7 天：多出来的写明没存（§332 需求 10）
        dropped = "、".join(_clip(str(s.get("name") or "训练"), 16) for s in raw_sessions[MAX_DAYS:])
        filled.append(f"讲了 {len(raw_sessions)} 天，一周最多排 {MAX_DAYS} 天，后面的没存：{dropped}")
        raw_sessions = raw_sessions[:MAX_DAYS]
    n = p.get("days_per_week")
    told = isinstance(n, int | float) and not isinstance(n, bool) and 1 <= n <= MAX_DAYS
    # 没说每周几次：照旧至少按每周 3 次排，讲了更多天就排更多天（以前一律周一三五，讲了 5 天只存前 3 天，§332 需求 10）
    count = max(int(n) if told else len(DEFAULT_DAYS), len(raw_sessions))  # type: ignore[arg-type]
    days = SPREAD.get(count, DEFAULT_DAYS)
    if not told:
        filled.append("没说每周几次，排在周" + "、".join(WEEK_CN[d - 1] for d in days))
    sessions: list[Session] = []
    for i, day in enumerate(days):
        s = raw_sessions[i % len(raw_sessions)]
        items: list[PlanItem] = []
        listed = s.get("items") or []
        if len(listed) > MAX_ITEMS and i < len(raw_sessions):  # 一天最多存 10 个动作：多的写明（§332 需求 10）
            rest = "、".join(_clip(str(x.get("exercise") or "动作"), 20) for x in listed[MAX_ITEMS:])
            filled.append(f"「{_clip(str(s.get('name') or '训练'), 16)}」讲了 {len(listed)} 个动作，一天最多存 {MAX_ITEMS} 个，没存：{rest}")
        for it in listed[:MAX_ITEMS]:
            item, in_lib = _item_of(it)
            if not in_lib and item.exercise not in {u["name"] for u in unknown}:
                unknown.append({"name": item.exercise, "part": it.get("part") or "", "equipment": it.get("equipment") or "",
                                "mode": it.get("mode") or "strength"})  # fmt: skip
            items.append(item)
        if items:
            sessions.append(Session(day=day, name=_clip(str(s.get("name") or "训练"), 16), items=items))
    if not raw_sessions or not sessions:
        raise ValueError("原版里没有能排的训练")
    plan = Plan(title=_clip(str(p.get("title") or "博主方案"), 24), goal=_clip(str(p.get("goal") or ""), 16),
                days_per_week=len(sessions), sessions=sessions)  # fmt: skip
    return plan, filled, unknown


# ---- 这个人 -----------------------------------------------------------------------------------


@dataclass
class Who:
    """改方案时看的这个人：给模型看的档案，和代码检查用的限制（与对话里改计划同一份）。"""

    text: str
    equipment: frozenset[Equipment] | None = None
    injured: tuple[str, ...] = ()
    special: frozenset[str] = frozenset()
    days: int | None = None
    minutes: int | None = None
    novice: bool = False
    goal: str | None = None  # 档案里的目标（增肌、减脂……），改的时候带上（§337 需求 12）
    strength: str = ""  # 力量记录（每个动作最好的一组），给模型看
    best: dict[str, float] = field(default_factory=dict)  # 近 90 天每个动作估的 1RM（12 次以内的组，Epley），%1RM、RPE 换公斤用

    def limits_text(self) -> str:
        parts = []
        if self.goal:
            parts.append(f"目标：{self.goal}")
        if self.equipment is not None:
            parts.append("他有的器械：" + "、".join(e for e in EQUIPMENT if e in self.equipment))
        if self.injured:
            parts.append("要避开的部位：" + "、".join(self.injured))
        if self.days:
            parts.append(f"每周最多练 {self.days} 天")
        if self.minutes:
            parts.append(f"每次最多 {self.minutes} 分钟")
        if self.novice:
            parts.append("新手")
        return "；".join(parts)


# ---- %1RM、RPE 换成公斤（§337 需求 9）---------------------------------------------------------------

_PCT_LOAD = re.compile(rf"(\d+(?:\.\d+)?)\s*[%％]|百分之({_NUM})")


def intensity(load: str) -> tuple[str, float] | None:
    """load 里写的强度：("pct", 70) 或 ("rpe", 8)；都没有返回 None。"""
    text = _ONE_RM.sub("RM", unicodedata.normalize("NFKC", load or ""))
    if m := _RPE.search(text):
        vals = _values(m.group(1))
        if vals and 1 <= vals[0] <= 10:
            return ("rpe", vals[0])
    if m := _PCT_LOAD.search(text):
        vals = _values(m.group(1) or m.group(2) or "")
        if vals and 0 < vals[0] <= 110:
            return ("pct", vals[0])
    return None


def _floor_kg(kg: float) -> float:
    return math.floor(kg / KG_STEP + 1e-9) * KG_STEP


def kg_load(load: str, reps: str, e1rm: float | None) -> str | None:
    """强度 → 给他的重量。%1RM：估的 1RM × 百分比；RPE：还剩 10−RPE 次，按 Epley 倒推（重量 = 1RM ÷ (1 + (次数+还剩)/30)）。
    都向下取到 2.5 公斤。没有这个动作的记录写"先试重"。不是强度写法的返回 None（不动）。"""
    got = intensity(load)
    if got is None:
        return None
    kind, v = got
    label = f"{v:g}%1RM" if kind == "pct" else f"RPE {v:g}"
    if not e1rm:
        return _clip(f"先试重（{label}）", 40)
    if kind == "pct":
        kg = _floor_kg(e1rm * v / 100)
    else:
        n = max(numbers_in(reps) or {10.0})
        kg = _floor_kg(e1rm / (1 + (n + max(0.0, 10 - v)) / 30))
    return _clip(f"{kg:g} kg（{label}，按你近 90 天记录）" if kg > 0 else f"先试重（{label}）", 40)


def best_for(name: str, best: Mapping[str, float]) -> float | None:
    for logged, e in best.items():
        if logged == name or same(logged, name):
            return e
    return None


def convert_loads(
    plan: Plan, srcs: Mapping[str, Sequence[str | None]], orig: Mapping[str, PlanItem], who: Who
) -> tuple[Plan, dict[tuple[int, int], str]]:
    """改版里写了 %1RM、RPE 的（或原版那项写了的），代码换成公斤。返回（新计划, 换了的位置 → 理由，代码写的）。"""
    p = plan.model_copy(deep=True)
    done: dict[tuple[int, int], str] = {}
    for s in p.sessions:
        nos = list(srcs.get(str(s.day)) or [])
        for i, x in enumerate(s.items):
            no = nos[i] if i < len(nos) else None
            o = orig.get(no) if no else None
            # 只有没换动作才沿用原版写的强度（杠铃卧推的 70%1RM 不给换上的俯卧撑）
            said = x.load if intensity(x.load) else (o.load if o is not None and same(o.exercise, x.exercise) and intensity(o.load) else "")
            if said and (kg := kg_load(said, x.reps, best_for(x.exercise, who.best))) is not None:
                x.load = kg
                done[(s.day, i)] = ("没有你这个动作的记录，先试出合适的重量" if kg.startswith("先试重")
                                    else "按你近 90 天的记录把强度换成了公斤")  # fmt: skip
    return p, done


# ---- 调模型 -----------------------------------------------------------------------------------


def _system(sections: Sequence[str]) -> str:
    sk = page_skill(SKILL_ID)
    body = dict(sk.sections())
    picked = "\n\n".join(f"## {name}\n{body[name]}" for name in sections if name in body)
    return (
        f"你在按规程「{sk.name}」工作。只输出一个 JSON 对象，不要别的文字。\n\n## 步骤卡\n{sk.card}\n\n{picked}"
    )


async def _ask(llm: LLM, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    reply = await llm.chat("expert", messages, json_mode=True)
    messages.append({"role": "assistant", "content": reply.content})
    return parse_json(reply.content)


SCREEN_ASK = (
    "这些是一段健身视频里每隔几秒截的画面，每张前面写了是第几秒。只抄画面上写着的、和训练有关的字："
    "动作名、组数、次数、时间、休息、倒计时、表格的每一行、字幕里的数字。照抄原字，不推算、不翻译，"
    "不描述人在做什么；表格一行写一条；同一行字在后面几张里没变的只写一次；没有字的画面不写。"
    '只输出 JSON：{"lines": [{"t": 秒, "text": "画面上的原字"}]}'
)


async def read_screen(llm: LLM, frames: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """一次看图调用读出画面上的字（§337 需求 10）：[{t, text}]。frames 里是 {t, jpeg: bytes 或 base64}。"""
    import base64

    content: list[dict[str, Any]] = [{"type": "text", "text": SCREEN_ASK}]
    times = []
    for f in frames:
        data = f.get("jpeg") or b""
        b64 = data if isinstance(data, str) else base64.b64encode(data).decode()
        if not b64:
            continue
        times.append(float(f.get("t") or 0))
        content += [{"type": "text", "text": f"第 {float(f.get('t') or 0):.0f} 秒："},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]  # fmt: skip
    if not times:
        return []
    reply = await llm.chat("vision", [{"role": "user", "content": content}], json_mode=True)
    got = parse_json(reply.content) or {}
    rows = got.get("lines") if isinstance(got, Mapping) else None
    out: list[dict[str, Any]] = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, Mapping) or not str(r.get("text") or "").strip():
            continue
        try:
            t = float(r.get("t"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if not min(times) - 1 <= t <= max(times) + 1:
            continue
        out.append({"t": round(t, 1), "text": _clip(str(r["text"]), 120)})
    return sorted(out, key=lambda x: x["t"])[:MAX_SCREEN_LINES]


async def extract(
    llm: LLM, sentences: Sequence[Mapping[str, Any]], screen: Sequence[Mapping[str, Any]] = ()
) -> tuple[dict[str, Any], Checked, int]:
    """出原版：交上来先核对，没过的把问题列给它重交（最多 EXTRACT_TRIES 次）。返回（原版, 核对结果, 交了几次）。"""
    asked = "这是视频转成的文字，每行前面是这句话开始的秒数。按规程交原版（第一个格式）。\n\n" + transcript_lines(sentences)
    if screen:
        asked += "\n\n画面上写的字（每隔几秒看一次，前面是那一帧的秒数）：\n" + transcript_lines(screen)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _system(["一、是不是训练计划", "二、出原版", "参考：交的格式"])},
        {"role": "user", "content": asked},
    ]
    got: dict[str, Any] = {}
    checked = Checked(problems=["没交上来"], said=["这次没整理出来"])
    for tries in range(1, EXTRACT_TRIES + 1):
        data = await _ask(llm, messages)
        if data is None:
            checked = Checked(problems=["交的不是 JSON"], said=["这次没整理出来"])
        else:
            got, checked = data, check_original(data, sentences, screen)
        if not checked.problems:
            return got, checked, tries
        messages.append({"role": "user", "content": "核对没过，改了重交整份（还是只要 JSON）：\n- " + "\n- ".join(checked.problems[:12])})
    return got, checked, EXTRACT_TRIES


def _src_of(it: Mapping[str, Any], orig: Mapping[str, PlanItem]) -> str | None:
    for k in ("no", "src", "item"):
        v = it.get(k)
        if v is not None and str(v).strip() in orig:
            return str(v).strip()
    return None


def _adapted_plan(
    data: Mapping[str, Any], who: Who | None = None, orig: Mapping[str, PlanItem] | None = None
) -> tuple[Plan | None, list[str], dict[str, list[str | None]], dict[str, str]]:
    """模型交的改版 → (计划, 问题, 每天每项对应原版第几项, 每项自己写的理由按原版编号)。
    每次多长由代码定：有他的上限就用上限（检查按估的时长比它），没有就按估的时长。
    模型一项都没写 no 时按位置对（第几天第几个对原版第几天第几个），旧格式的回复也能比。"""
    orig = orig or {}
    raw = data.get("plan")
    if not isinstance(raw, Mapping):
        return None, ["没有 plan"], {}, {}
    problems: list[str] = []
    sessions: list[Session] = []
    srcs: dict[str, list[str | None]] = {}
    item_why: dict[str, str] = {}
    raw_sessions = [s for s in raw.get("sessions") or [] if isinstance(s, Mapping)]
    any_no = any(_src_of(it, orig) for s in raw_sessions for it in s.get("items") or [] if isinstance(it, Mapping))
    n_orig = len({k.split(".")[0] for k in orig}) or 1
    for k, s in enumerate(raw_sessions):
        items: list[PlanItem] = []
        nos: list[str | None] = []
        for j, it in enumerate((s.get("items") or [])[:MAX_ITEMS]):
            if not isinstance(it, Mapping):
                continue
            name = str(it.get("exercise") or "")
            lib = library_name(name)
            if lib is None:
                problems.append(f"「{name}」不在动作库里，换成库里的动作")
                continue
            try:
                items.append(PlanItem(exercise=lib, sets=int(it.get("sets") or 0), reps=str(it.get("reps") or "8–12"),
                                      load=_clip(str(it.get("load") or ""), 40), note=_clip(str(it.get("note") or ""), NOTE_MAX)))  # fmt: skip
            except Exception as e:
                problems.append(f"「{name}」写得不对：{type(e).__name__}（组数 1–10）")
                continue
            no = _src_of(it, orig) if any_no else (pos if (pos := f"{k % n_orig + 1}.{j + 1}") in orig else None)
            nos.append(no)
            if no and str(it.get("why") or "").strip():
                item_why.setdefault(no, str(it["why"]).strip())
        days: list[Any] = s["days"] if isinstance(s.get("days"), list) else [s.get("day")]
        for d in days if items else []:
            try:
                sess = Session(day=int(d or 0), name=_clip(str(s.get("name") or "训练"), 16),
                               items=[x.model_copy() for x in items])  # fmt: skip
                sess.minutes = _session_minutes(sess, who)
                sessions.append(sess)
                srcs[str(sess.day)] = list(nos)
            except Exception:
                problems.append(f"「{s.get('name')}」这一天写得不对（day 1–7、minutes 10–180）")
    if not sessions:
        return None, problems or ["没有训练内容"], {}, {}
    try:
        plan = Plan(title=_clip(str(raw.get("title") or "按你调整"), 24), goal=_clip(str(raw.get("goal") or ""), 16),
                    days_per_week=len(sessions), sessions=sessions)  # fmt: skip
    except Exception as e:
        return None, [*problems, f"计划写得不对：{e}"[:120]], {}, {}
    return plan, problems, srcs, item_why


def _session_minutes(s: Session, who: Who | None) -> int:
    """每次多长：有他的上限就用上限（检查按估的时长比它），没有就按估的时长。"""
    from ironm_agent.protools.plan_check import estimate_minutes

    return int(min(180, max(10, who.minutes if who and who.minutes else round(estimate_minutes(s)))))


def usable_moves(who: Who) -> str:
    """他的器械做得了的动作库名字（按部位），给改方案时挑。"""
    from ironm_agent.exercises import library

    by: dict[str, list[str]] = {}
    for e in library().exercises:
        if who.equipment is None or any(g in who.equipment for g in e.equipment):  # 和计划检查一样：列的器械有一样就能做
            by.setdefault(e.part, []).append(e.name)
    return "\n".join(f"{k}：{'、'.join(v)}" for k, v in by.items())


def check_adapted(plan: Plan, who: Who) -> list[str]:
    from ironm_agent.protools.plan_check import check_plan

    r = check_plan(plan, goal=who.goal, novice=who.novice, injured=who.injured, equipment=who.equipment,
                   available_days=who.days, available_minutes=who.minutes, special=who.special)  # fmt: skip
    return list(r.problems)


def numbered_raw(raw: Mapping[str, Any]) -> dict[str, Any]:
    """交给模型改的原版：每项标上编号 no（改版每项写它对应原版哪一项，理由也按编号写）。"""
    out: dict[str, Any] = json.loads(json.dumps(raw, ensure_ascii=False))
    for no, it in each_item(out):
        if isinstance(it, dict):
            it["no"] = no
    return out


# ---- 改了哪里：代码逐项对比（§337 需求 6）-------------------------------------------------------------


def _line(x: PlanItem) -> str:
    return f"{x.exercise} {x.sets} 组 × {x.reps}" + (f"，{x.load}" if x.load else "")


def _same_reps(a: str, b: str) -> bool:
    timed = ("秒", "分")
    return numbers_in(a) == numbers_in(b) and any(w in a for w in timed) == any(w in b for w in timed)


def compute_diffs(orig: Mapping[str, PlanItem], plan: Plan, srcs: Mapping[str, Sequence[str | None]]) -> list[dict[str, Any]]:
    """改版和原版逐项比：换了动作（swap）、组次重量变了（edit）、加的（add）、删的（remove）。内容一样的几天合成一条，
    slots 记它在改版里的位置（[周几, 第几项]），页面标行、存的时候写理由都按位置，不按名字。"""
    rows: dict[tuple[Any, ...], dict[str, Any]] = {}
    used: set[str] = set()
    for s in plan.sessions:
        nos = list(srcs.get(str(s.day)) or [])
        for i, x in enumerate(s.items):
            no = nos[i] if i < len(nos) else None
            o = orig.get(no) if no else None
            if o is None:
                kind, what, frm = "add", [], ""
            else:
                used.add(str(no))
                frm = _line(o)
                if not same(o.exercise, x.exercise):
                    kind, what = "swap", ["动作"]
                else:
                    what = [w for w, changed in (("组数", o.sets != x.sets), ("次数", not _same_reps(o.reps, x.reps)),
                                                 ("重量", _plain(o.load) != _plain(x.load))) if changed]  # fmt: skip
                    if not what:
                        continue
                    kind = "edit"
            key = (kind, no, _line(x))
            if key in rows:
                rows[key]["days"].append(s.day)
                rows[key]["slots"].append([s.day, i])
                continue
            rows[key] = {"kind": kind, "no": no, "days": [s.day], "slots": [[s.day, i]], "exercise": x.exercise,
                         "from": frm, "to": _line(x), "what": what, "why": ""}  # fmt: skip
    out = list(rows.values())
    for no, o in orig.items():
        if no not in used:
            out.append({"kind": "remove", "no": no, "days": [], "slots": [], "exercise": o.exercise, "from": _line(o),
                        "to": "", "what": [], "why": ""})  # fmt: skip
    for d in out:  # 编号按内容定、不按排在第几：换回一处后别处的编号不变，旧页面上再点不会换错项
        same_diff = json.dumps([d["kind"], d["no"], d["to"]], ensure_ascii=False)
        d["id"] = "d" + hashlib.sha256(same_diff.encode()).hexdigest()[:10]
    return out


def attach_reasons(
    diffs: list[dict[str, Any]], changes: Any, item_why: Mapping[str, str], trims: Sequence[Mapping[str, Any]] = (),
    loads: Mapping[tuple[int, int], str] | None = None,
) -> None:
    """模型写的理由按原版编号对上每处改动；加的那项按名字对（加的没有编号）。
    代码按时长减的组数、代码换的公斤，理由由代码写（by_code：不为它们退回去要理由）。"""
    by_no: dict[str, str] = dict(item_why)
    loose: list[Mapping[str, Any]] = []
    for c in changes if isinstance(changes, list) else []:
        if not isinstance(c, Mapping):
            continue
        why = str(c.get("why") or c.get("reason") or c.get("理由") or "").strip()
        if not why:
            continue
        no = next((str(c[k]).strip() for k in ("no", "item", "src") if c.get(k) not in (None, "")), "")
        if no and no in {str(d["no"]) for d in diffs}:
            by_no.setdefault(no, why)
        else:
            loose.append({**c, "why": why})
    for d in diffs:
        if d["no"] and d["kind"] != "add" and d["no"] in by_no:
            d["why"] = by_no[d["no"]]
    for c in loose:  # 没写编号的（旧格式、加的那项）：按改后的动作名对上还没理由的那处
        name = str(c.get("exercise") or c.get("to") or "")
        hit = next((d for d in diffs if not d["why"] and name and (same(d["exercise"], name) or name in d["to"])), None)
        if hit is not None:
            hit["why"] = str(c["why"])
    for tr in trims:
        for d in diffs:
            if d["no"] == tr.get("no") and int(tr.get("day") or 0) in d["days"] and "组数" in d["what"]:
                d["why"] = "；".join(x for x in (d["why"], str(tr.get("why") or "")) if x and x not in d["why"])
                d["by_code"] = d["what"] == ["组数"]
    for d in diffs:
        slots = [tuple(x) for x in d.get("slots") or []]
        if loads and d["what"] == ["重量"] and slots and all(x in loads for x in slots):
            d["why"] = d["why"] or loads[(int(slots[0][0]), int(slots[0][1]))]
            d["by_code"] = True


def summarize(diffs: Sequence[Mapping[str, Any]], orig: Mapping[str, PlanItem]) -> dict[str, Any]:
    """same：一处没改；big：换掉、删掉的动作超过原版一半（页面提示"改动较大"）。"""
    big = sum(1 for d in diffs if d["kind"] in ("swap", "remove") and d["no"]) * 2 > max(1, len(orig))
    return {"same": not diffs, "big": big}


def kept_constraints(plan: Plan, original: Mapping[str, Any]) -> list[str]:
    """博主特意说的做法（现在查"不跳"）：改的版本换动作时不能丢。"""
    said = json.dumps(original, ensure_ascii=False)
    if "不跳" not in said:
        return []
    jumps = list(dict.fromkeys(x.exercise for s in plan.sessions for x in s.items
                               if (m := find(x.exercise)) is not None and m.tag.pattern == "plyo"))  # fmt: skip
    return [f"博主说了不跳：{'、'.join(jumps)}是跳跃类，换成不跳的动作（比如自重深蹲）"] if jumps else []


async def adapt(
    llm: LLM, original: Mapping[str, Any], who: Who
) -> tuple[dict[str, Any], Plan | None, list[str], int]:
    """按这个人改：交上来过计划检查，没过退回重改。返回（模型交的 + 代码算的 diffs/srcs/same/big, 计划或 None, 最后还剩的问题, 交了几次）。
    改了哪里由代码比出来；改了却一条理由都没写的退回一次，写了一部分的照收（没写的显示"没写理由"），不为理由多调模型。"""
    orig = numbered(original)
    goal = f"\n\n他的目标：{who.goal}" if who.goal else ""
    asked = (
        f"他的档案：\n{who.text}{goal}\n\n代码检查会按这些限制查：{who.limits_text() or '没有特别的'}"
        + (f"\n\n他的力量记录：\n{who.strength}" if who.strength else "")
        + "\n\n动作只能从这些动作库名字里挑（他的器械做得了的）：\n" + usable_moves(who)
        + "\n\n代码估每次时长：热身 10 分钟，加上每组约 3.5 分钟（多关节动作）、2.5 分钟（单关节、核心）、"
          "1.5 分钟（备注写了「循环」的），有氧按写的分钟数；不能超过他每次能练的时长。"
        + "\n\n博主原版（照原话整理的，每项的 no 是编号）：\n" + json.dumps(numbered_raw(original), ensure_ascii=False)
        + "\n\n按规程「三、改成他的」交改的版本（第二个格式）。"
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _system(["三、改成他的", "参考：交的格式"])},
        {"role": "user", "content": asked},
    ]
    data: dict[str, Any] = {}
    problems: list[str] = ["没交上来"]
    plan: Plan | None = None
    for tries in range(1, ADAPT_TRIES + 1):
        got = await _ask(llm, messages)
        if got is None:
            problems = ["交的不是 JSON"]
        else:
            data = got
            if str(data.get("blocked") or "").strip():
                return data, None, [], tries
            plan, problems, srcs, item_why = _adapted_plan(data, who, orig)
            if plan is not None and not problems:
                problems = check_adapted(plan, who) + kept_constraints(plan, original)
                trims: list[dict[str, Any]] = []
                if problems and all("分钟" in x for x in problems):  # 只差时长：代码按时长减组数（纯算术），记成改动
                    plan, trims = fit_time(plan, who, srcs)
                    problems = check_adapted(plan, who)
                    if not problems:
                        data = {**data, "changes": [*(data.get("changes") or []), *trims]}
                if not problems:
                    plan, loads = convert_loads(plan, srcs, orig, who)
                    diffs = compute_diffs(orig, plan, srcs)
                    attach_reasons(diffs, data.get("changes"), item_why, trims, loads)
                    asked_why = [d for d in diffs if not d.get("by_code")]
                    if asked_why and not any(d["why"] for d in asked_why) and tries < ADAPT_TRIES:
                        nos = "、".join(str(d["no"] or d["exercise"]) for d in asked_why[:12])
                        problems = [f"改了 {len(asked_why)} 处（{nos}），changes 里按原版编号 no 给每处写一句 why（他的情况）；加的写 exercise"]
                    else:
                        data = {**data, "diffs": diffs, "srcs": srcs, **summarize(diffs, orig)}
                        return data, plan, [], tries
        tip = "\n- ".join(problems[:12])
        if plan is not None and any("分钟" in p for p in problems):
            tip += "\n代码估的时长（分钟）：\n" + time_breakdown(plan)
        messages.append({"role": "user", "content": "检查没过，改了重交整份（还是只要 JSON）：\n- " + tip})
    return data, None, problems, ADAPT_TRIES


def _compound(x: PlanItem) -> bool:
    m = find(x.exercise)
    return m is None or m.compound  # 认不到的按多关节算（和估时长一样），留到最后减


def fit_time(
    plan: Plan, who: Who, srcs: Mapping[str, Sequence[str | None]] | None = None
) -> tuple[Plan, list[dict[str, Any]]]:
    """每次超了他的时长：先减辅助动作（单关节、核心）的组数，辅助都只剩 1 组了才减多关节主项（和规程一样），
    每次从组数最多的那项减一组，直到估的时长放得下。返回（新计划, 记下的改动）。"""
    from ironm_agent.protools.plan_check import SLACK, estimate_minutes

    if not who.minutes:
        return plan, []
    p = plan.model_copy(deep=True)
    trims: list[dict[str, Any]] = []
    for s in p.sessions:
        before = [x.sets for x in s.items]
        while estimate_minutes(s) > who.minutes * SLACK:
            pool = [x for x in s.items if x.sets > 1 and not _compound(x)] or [x for x in s.items if x.sets > 1]
            if not pool:
                break
            max(pool, key=lambda x: x.sets).sets -= 1
        nos = list((srcs or {}).get(str(s.day)) or [])
        for i, x in enumerate(s.items):
            if x.sets != before[i]:
                trims.append({"day": s.day, "no": nos[i] if i < len(nos) else None, "exercise": x.exercise,
                              "from": f"{before[i]} 组", "to": f"{x.sets} 组",
                              "why": f"你每次只有 {who.minutes} 分钟，按时长减了组数"})  # fmt: skip
    return p, trims


def time_breakdown(plan: Plan) -> str:
    """每天每项估多少分钟（退回时给它看，好知道该减哪里）。"""
    from ironm_agent.protools.plan_check import WARMUP_MIN, _minutes, estimate_minutes

    rows = []
    for s in plan.sessions:
        parts = "、".join(f"{x.exercise} {x.sets} 组 {_minutes(x, find(x.exercise)):.1f}" for x in s.items)
        rows.append(f"{s.name}：热身 {WARMUP_MIN} + {parts} = {estimate_minutes(s):.0f}")
    return "\n".join(rows)


# ---- 单项换回原版（§337 需求 7）、说的和画面不一样时他选哪个（需求 10）--------------------------------------------


def revert(original: Mapping[str, Any], adapted: Mapping[str, Any], diff_id: str, who: Who) -> tuple[dict[str, Any] | None, str]:
    """把改版里的一处换回原版那项（加的去掉、删的放回），再过一次计划检查；过不了返回 (None, 原因)，不换。"""
    diff = next((d for d in adapted.get("diffs") or [] if d.get("id") == diff_id), None)
    if diff is None:
        return None, "这处改动已经不在了，刷新再看"
    orig = numbered(original)
    no, kind = diff.get("no"), diff.get("kind")
    from ironm_agent.mine import library_names

    if kind != "add" and no in orig and orig[no].exercise not in library_names():  # 放回去了改版也存不进"我的方案"
        return None, f"「{orig[no].exercise}」动作库里没有，不能单独换回；想照博主的练，存原版那份"
    plan = Plan.model_validate(adapted["plan"])
    srcs = {k: list(v) for k, v in (adapted.get("srcs") or {}).items()}
    touched = False
    for s in plan.sessions:
        nos = srcs.setdefault(str(s.day), [None] * len(s.items))
        if kind in ("swap", "edit") and no in orig:
            for i, n in enumerate(nos):
                if n == no:
                    s.items[i] = orig[no].model_copy()
                    touched = True
        elif kind == "add":
            idx = [i for i, x in enumerate(s.items) if (nos[i] if i < len(nos) else None) is None and _line(x) == diff.get("to")]
            if idx and len(s.items) - len(idx) < 1:
                return None, "这一天只剩这一项，去掉就空了"
            for i in reversed(idx):
                del s.items[i]
                del nos[i]
                touched = True
        elif kind == "remove" and no in orig:
            head = str(no).split(".")[0] + "."
            sib = [i for i, n in enumerate(nos) if n and n.startswith(head)]
            if not sib:
                continue
            if len(s.items) >= MAX_ITEMS:
                return None, f"这一天已经有 {MAX_ITEMS} 个动作，放不回去了"
            later = [i for i in sib if _order(nos[i]) > _order(str(no))]
            at = later[0] if later else sib[-1] + 1
            s.items.insert(at, orig[no].model_copy())
            nos.insert(at, str(no))
            touched = True
    if not touched:
        return None, "原版那几天已经整个换掉了，这项没法单独放回"
    for s in plan.sessions:
        s.minutes = _session_minutes(s, who)
    problems = check_adapted(plan, who) + kept_constraints(plan, original)
    if problems:
        return None, "换回原版过不了检查：" + problems[0]
    old_why = {d.get("id"): d.get("why") or "" for d in adapted.get("diffs") or []}
    diffs = compute_diffs(orig, plan, srcs)
    for d in diffs:
        d["why"] = old_why.get(d["id"], "")
    return {**adapted, "plan": plan.model_dump(mode="json"), "srcs": srcs, "diffs": diffs, **summarize(diffs, orig)}, ""


def _order(no: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in no.split("."))
    except ValueError:
        return (0,)


def pick_value(out: dict[str, Any], conflict: int, use: str) -> str:
    """说的和画面上写的不一样时，他选用哪个（"said" / "screen"）：改原版那项，重排原版的计划。返回出错的话，成功返回空。"""
    rows = out.get("conflicts") or []
    if not 0 <= conflict < len(rows) or use not in ("said", "screen"):
        return "选的不存在"
    c = rows[conflict]
    originals = out.get("originals") or []
    if not 0 <= int(c.get("plan", -1)) < len(originals):
        return "选的不存在"
    entry = originals[int(c["plan"])]
    item = dict(each_item(entry["raw"], cap=False)).get(str(c["no"]))
    if not isinstance(item, dict):
        return "选的不存在"
    value = str(c[use])
    item[c["field"]] = int(n) if c["field"] == "sets" and (n := max(numbers_in(value), default=0)) else value
    c["chosen"] = use
    plan, filled, unknown = to_plan(entry["raw"])
    entry.update(plan=plan.model_dump(mode="json"), filled=filled, unknown=unknown)
    if out.get("adapted") and int(c["plan"]) == int(out.get("adapted_from") or 0):
        out["adapt_stale"] = True  # 按你改的那份还是按原来的数改的：页面提示他重出（POST /plan/adapt，只讲一套的也行）
    return ""


# ---- 整条 -------------------------------------------------------------------------------------


def _attach_sources(original: dict[str, Any], checked: Checked) -> None:
    """每项的数从哪来（说的 / 画面上的），代码核对时定的，写回原版给页面标出来。"""
    for pi, p in enumerate(original.get("plans") or []):
        for no, it in each_item(p, cap=False):
            src = checked.sources.get((pi, no))
            if src and isinstance(it, dict):
                it["src"] = src


async def adapt_into(llm: LLM, out: dict[str, Any], which: int, who: Who) -> None:
    """按第 which 套改（§337 需求 4：他选哪套就按哪套，默认第一套），结果写进 out（旧的改版作废）。"""
    raw = out["originals"][which]["raw"]
    for k in ("adapted", "blocked", "adapt_failed", "adapt_stale"):
        out.pop(k, None)
    data, plan, left, n2 = await adapt(llm, raw, who)
    out["tries"] = [*(out.get("tries") or [])[:1], n2]
    out["adapted_from"] = which
    if plan is not None:
        out["adapted"] = {"plan": plan.model_dump(mode="json"), "changes": data.get("changes") or [],
                          "diffs": data.get("diffs") or [], "srcs": data.get("srcs") or {},
                          "same": bool(data.get("same")), "big": bool(data.get("big")), "goal": who.goal or ""}  # fmt: skip
    elif str(data.get("blocked") or "").strip():
        out["blocked"] = str(data["blocked"])
    else:
        out["adapt_failed"] = left[:6]


async def generate(
    llm: LLM, sentences: Sequence[Mapping[str, Any]], who: Who, progress: Callable[[str], None] | None = None,
    frames: Sequence[Mapping[str, Any]] | None = None, screen: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """整条：（读画面）→ 原版 → 按第一套改 → 能存的计划。出不来的写明原因，不抛（模型调不通时照常抛给调用方）。
    progress：走到哪一步（"screen" 看画面、"original" 整理原版、"adapt" 按他改）。
    frames：视频里留下的画面（一次看图调用读字）；screen：以前读好的画面上的字（不再读）。读画面失败照旧只用声音。"""
    started = time.monotonic()
    lines: list[dict[str, Any]] = [dict(x) for x in screen or []]
    state = "ok" if screen else "none"
    if screen is None and frames:
        if progress:
            progress("screen")
        try:
            lines = await read_screen(llm, frames)
            state = "ok" if lines else "empty"
        except Exception:  # 看图模型调不通、不会看图：只用声音（§337 需求 10）
            lines, state = [], "failed"
    if progress:
        progress("original")
    original, checked, n1 = await extract(llm, sentences, lines)
    out: dict[str, Any] = {"kind": original.get("kind"), "about": original.get("about") or "", "tries": [n1],
                           "screen": state, "screen_lines": lines}  # fmt: skip
    if checked.problems:
        why = checked.said[0] if checked.said else "这次没整理出来"
        out.update(status="failed", reason=f"原版没核对过：{why}。可以再生成一次", problems=checked.problems[:6])
        return out
    if original.get("kind") != "plan":
        out.update(status="not_plan", reason="这个视频讲的不是训练计划")
        return out
    _attach_sources(original, checked)
    plans = []
    for p in original.get("plans") or []:
        try:
            plan, filled, unknown = to_plan(p)
        except Exception as e:
            out.update(status="failed", reason="原版排不成计划，可以再生成一次", problems=[str(e)[:120]])
            return out
        plans.append({"raw": p, "plan": plan.model_dump(mode="json"), "filled": filled, "unknown": unknown})
    out.update(originals=plans, flags=checked.flags, unclear=original.get("unclear") or [], conflicts=checked.conflicts)
    if progress:
        progress("adapt")
    await adapt_into(llm, out, 0, who)
    out.update(status="ok", ms=round((time.monotonic() - started) * 1000))
    return out
