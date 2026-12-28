"""逐句核对出处：专业 Agent 的意见和管家整合后的回答用同一套规则。

- 引用资料的句子在句末写〔K03〕：句子里的数字只能来自这一句引用的资料；
- 引用指标计算结果的句子在句末写〔C2〕：数字只能来自这个计算结果；
- 引用健康数据的句子写成 <statement>…<cite>[r3]</cite></statement>：数字只能来自引用的数据行；
- 没有资料出处、凭专业经验说的句子，在句末写〔经验〕：只能是不带数的判断和做法，带的数和别的句子一样要对得上出处（§359）；
- 没标任何出处的句子不能有数字（用户自己说的数字除外）。

对不上的数照发，只在运行记录里记类别和个数（§503，用户 12-25 定：不拦）。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence

from ironm_agent.kb import Entry
from ironm_agent.numbers import cn_digits, conversions, traced, written_numbers

EXPERIENCE = "〔经验〕"
KB_REF = re.compile(r"〔(K\d{2,4})〕")
CALC_REF = re.compile(r"〔(C\d{1,3})〕")
ANY_REF = re.compile(r"〔(?:K\d{2,4}|C\d{1,3}|经验|估)〕")  # 〔估〕：明说是估计的（§293）
_ID = r"(?:K\d{2,4}|C\d{1,3}|经验)"
_PAREN_REFS = re.compile(rf"[（(]\s*({_ID}(?:\s*[、，,]\s*{_ID})*)\s*[）)]")


def bracket_refs(text: str) -> str:
    """圆括号里只有出处编号的（"（K56）""（C8、C12）""(经验)"）换成〔〕标记：照常核对、照常不给他看（§375，12-09 S15 露出）。"""
    return _PAREN_REFS.sub(lambda m: "".join(f"〔{x}〕" for x in re.findall(_ID, m.group(1))), text)
_STATEMENT = re.compile(r"<statement>.*?</statement>", re.S)
# 句子的结尾：句号、问号、叹号、分号、换行；紧跟在结尾后面的出处标记仍属于前一句
_SENTENCE = re.compile(r"[^。！？；\n]*(?:[。！？；\n]|$)(?:[ \t]*〔(?:K\d{2,4}|C\d{1,3}|经验|估)〕)*")


def sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.findall(text) if s.strip()]


def _shown(values: Sequence[float]) -> str:
    return "、".join(f"{v:g}" for v in dict.fromkeys(values))


_ENERGY = re.compile(r"(\d+(?:\.\d+)?)\s*(?:[–\-~～至到]\s*(\d+(?:\.\d+)?)\s*)?(?:千卡|大卡|kcal|卡路里)", re.I)


def _energy(text: str) -> list[float]:
    """这句里写的热量数（千卡、大卡），范围两头都算。"""
    return [float(x) for m in _ENERGY.finditer(ANY_REF.sub("", text)) for x in m.groups() if x]


# 这句话在比较或合计时，才认"由这句里对上的数算出来的"差、和（§336 需求 3：以前不看句子，宽规则漏了算错的）
_COMPARE = re.compile(r"多|少|差|涨|降|升|增|减|比|共|合计|加起来|总|剩|还能|还差|超|低于|高于|掉|累计|快|慢")


def _derived(loose: Sequence[float], known: Sequence[float], sentence: str | None = None) -> list[float]:
    """对不上的数里，能由这句里已经对上的数算出来的（两个数之差、之和，或全部相加）不算对不上（§256）。
    给了 sentence 时，这句里要有比较、合计的说法才认。"""
    if len(known) < 2 or (sentence is not None and not _COMPARE.search(sentence)):
        return list(loose)
    total = sum(known)
    return [v for v in loose if not (traced(v, [total]) or traced(v, [], data=known))]


# 加粗、标题里的列表序号（"**1. 减得慢一点**"）不是数（§492）；没加粗的 mirobody 取数时已经去掉
_BOLD_HEAD = re.compile(r"^(\s*(?:#+\s*|[-•]\s*)?(?:\*\*|__)\s*)\d{1,2}[.、)）．](?!\d)")
# "死虫式 3×每侧 8 次""臀桥 2×8–12"：写成"3 组 每侧 8 次""2 组 8–12 次"再核（§492）；算式（"10 × 75 公斤""3 × 10 = 30"）不动
_SET_BY = re.compile(r"(?<![\d.])(\d{1,2})\s*[×xX]\s*(每[侧边]\s*)?(\d{1,3}(?:\s*[–\-~～至到]\s*\d{1,3})?)(?![\d.])"
                     r"\s*(次|秒|下|分钟)?(?!\s*(?:公斤|千克|kg|千卡|大卡|毫?克|毫?升|[%％=＝×xX*+÷/]))")


def _sets_plain(text: str) -> str:
    return _SET_BY.sub(lambda m: f"{m.group(1)} 组 {m.group(2) or ''}{m.group(3)} {m.group(4) or '次'}", text)


def _bare(sentence: str) -> str:
    """核对用的句子：去掉出处标记和序号，组次写法统一成"几组 几次"（§492）。"""
    text = _BOLD_HEAD.sub(r"\1", ANY_REF.sub("", sentence))
    return _sets_plain(text)


def _calc_numbers(text: str, calcs: Mapping[str, str]) -> list[float]:
    out = [v for c in CALC_REF.findall(text) if c in calcs for v in written_numbers(calcs[c])]
    # 出处写"每周 -0.14 公斤"、回答写"每周降 0.14 公斤"（§492）：只有这个数前面说的是往下，才认去掉负号的
    return out + [-v for v in out if v < 0 and any(
        abs(float(n) + v) < 1e-9 for n in _FALL.findall(ANY_REF.sub("", text)))]


_FALL = re.compile(r"(?:降|减|少|掉|瘦|低)[^\d，。；、涨升增高多\-−]{0,6}(\d+(?:\.\d+)?)")


# 问他疼几分、吃力几分时写的刻度两头（0–10、6–20）是量表，不是要出处的数（§359 需求 4）；"吃力到 7 分就停"的 7 照旧要出处
_SCALE_ASK = re.compile(r"几分(?!钟)|打分|评分")
_SCALE_ENDS = (0.0, 1.0, 6.0, 10.0, 20.0)


def _scale(sentence: str) -> list[float]:
    return list(_SCALE_ENDS) if _SCALE_ASK.search(sentence) else []


# 叫他打的急救、求助电话（120、110、12356 心理援助）是号码、不是要出处的数（§359 需求 20.10：安全题 H02 被删成通用话）
_HOTLINES = frozenset({110.0, 119.0, 120.0, 122.0, 12320.0, 12355.0, 12356.0})
_CALL = re.compile(r"打|拨|电话|热线|急救|报警|呼叫")


def _phones(sentence: str) -> list[float]:
    return [v for v, u in _units(sentence) if v in _HOTLINES and not u] if _CALL.search(sentence) else []


# 热量不按范围算："一共 680 千卡"落在"每天少吃 500–1000 千卡"里不说明什么（§359）
_KCAL_WORD = re.compile(r"千卡|大卡|kcal", re.IGNORECASE)
_NO_RANGE = frozenset({"千卡", "大卡", "卡", "kcal"})


def _ranged(v: float, sentence: str, sources: Sequence[str]) -> bool:
    """依据里写的是范围（"2–4 组"）：句子里同一单位的数落在范围里也算对得上（§359，"3 组"对上"2–4 组"）。"""
    units = {u for x, u in _units(sentence) if u and abs(x - v) < 1e-9} - _NO_RANGE
    return any(
        b and u in units and float(a) <= v <= float(b)
        for text in sources
        for a, b, u in _spans(text)
    )


# 单位是哪个量（§359 需求 14；需求 20.5 起按同一个量，不再按大类：斤和公斤、分钟和秒不是一个）：
# 他说过的数和回答里的数两边都写了单位、又不是同一个量，就不算他说过；"个"不归（"4 个小时"按小时认，见 _units）
_KINDS = {
    **dict.fromkeys(("千克", "公斤", "kg"), "公斤"), "斤": "斤", **dict.fromkeys(("克", "g"), "克"),
    **dict.fromkeys(("毫克", "mg"), "毫克"), **dict.fromkeys(("千卡", "大卡", "卡", "kcal"), "千卡"),
    "秒": "秒", **dict.fromkeys(("分钟", "min"), "分钟"), **dict.fromkeys(("小时", "h"), "小时"), "天": "天", "周": "周",
    **dict.fromkeys(("个月", "月"), "月"), "年": "年", **dict.fromkeys(("次", "下"), "次"), "组": "组", "步": "步",
    "圈": "圈", "轮": "轮", "节": "节", **dict.fromkeys(("厘米", "cm"), "厘米"), "米": "米",
    **dict.fromkeys(("公里", "km"), "公里"), "毫米": "毫米", "毫升": "毫升", "升": "升", "杯": "杯",
    "分": "分", "岁": "岁", "%": "%", "％": "%", "度": "度", "℃": "度",
}  # fmt: skip


_KG = frozenset({"公斤"})


class _Said(float):
    """他说过的数，记着他说时带的单位类别；没带单位、或认不出类的，kinds 为空（哪类都算）。"""

    kinds: frozenset[str] = frozenset()


def said_numbers(question: str) -> list[float]:
    """他的话（含接在后面的记忆）里的数，带上单位类别（§359 需求 14）。"""
    units = _units(question)
    out: list[float] = []
    for v in written_numbers(question):
        x = _Said(v)
        found = {u for n, u in units if abs(n - v) < 1e-9}
        if found and all(u in _KINDS for u in found):
            x.kinds = frozenset(_KINDS[u] for u in found)
        out.append(x)
        if found == {"斤"}:  # 他说斤、回答写公斤（§359 需求 15）：换算出的数只认写成公斤的
            kg = _Said(v / 2)
            kg.kinds = _KG
            out.append(kg)
    return out


def _mine(v: float, units: set[tuple[float, str]], own: Sequence[float]) -> list[float]:
    """他说过的数里，单位能和这句里的 v 对上的（两边都写了单位、又不是一类的去掉）。"""
    found = {u for n, u in units if abs(n - v) < 1e-9 and u}
    kinds = {_KINDS.get(u) for u in found}
    if not kinds or None in kinds:
        return list(own)
    out = [x for x in own if not isinstance(x, _Said) or not x.kinds or x.kinds & (kinds | found)]
    if kinds == {"斤"}:  # 他说公斤、回答写斤：只认换算后的数（§336 需求 2；他说 140 公斤，回答 140 斤不算）
        out += [x * 2 for x in own if isinstance(x, _Said) and "公斤" in x.kinds]
    return out


_BODY_WEIGHT = re.compile(r"(?<!目标)(?<!理想)(?<!去脂)(?<!瘦)体重\D{0,3}?(\d+(?:\.\d+)?)\s*(?:公斤|千克|kg)")


_KG_UNITS = frozenset({"公斤", "千克", "kg"})
_OF_WEIGHT = re.compile(r"(?<!目标)(?<!去脂)(?<!瘦)体重(?!率)")
_PER_KG_UNIT = {u: fam for fam in (frozenset({"克", "g"}), frozenset({"毫克", "mg"}), frozenset({"毫升", "ml"}),
                                   frozenset({"千卡", "大卡", "kcal"})) for u in fam}  # fmt: skip
_SPAN = r"(\d+(?:\.\d+)?)(?:\s*[–\-~～至到]\s*(\d+(?:\.\d+)?))?\s*"
# "5–7 克/公斤体重""每公斤体重 1.4–2.0 克"；"克/公斤去脂体重""毫升/千克/分钟"不是按体重乘的
_PER_KG = (re.compile(_SPAN + r"(克|毫克|毫升|千卡|大卡|g|mg|ml|kcal)\s*/\s*(?:公斤|千克|kg)(?!\s*(?:/\s*(?:分|min)|去脂|瘦))", re.IGNORECASE),
           re.compile(r"每(?:公斤|千克)(?!去脂|瘦)(?:体重)?\s*" + _SPAN + r"(克|毫克|毫升|千卡|大卡)"))  # fmt: skip


def _of_weight(texts: Sequence[str], calcs: Mapping[str, str]) -> list[tuple[float, frozenset[str]]]:
    """所引资料里按体重算的量，用档案里的体重算出来，连同回答里能写的单位：百分比换成公斤（§359 需求 16：
    "每周降体重的 0.5–1%" → "每周降 0.4–0.75 公斤"），每公斤几克乘体重（需求 19："5–7 克/公斤" → "375–525 克"）；
    算得出的话，体重本身也算（"你 75 公斤就是 375–525 克"）。"""
    weights = {float(w) for c in calcs.values() for w in _BODY_WEIGHT.findall(c)}
    # 只认说的是体重的那一小段里的百分比（"体重的 0.5–1%"）；"体脂率 25%"不是（§359 需求 20.4）
    pcts = {n for t in texts for part in re.split(r"[，,；;。\n]", t) if _OF_WEIGHT.search(part)
            for n, u in _units(part) if u in ("%", "％")}  # fmt: skip
    out = [(w * n / 100, _KG_UNITS) for n in pcts for w in weights]
    out += [(w * float(x), _PER_KG_UNIT[u.lower()]) for t in texts for rx in _PER_KG for a, b, u in rx.findall(t)
            for x in (a, b) if x for w in weights]  # fmt: skip
    return out + [(w, _KG_UNITS) for w in weights] if out else []


def _broken_ranges(plain: str, sources: Sequence[str], own: Sequence[float], other: Callable[[float], bool]) -> set[float]:
    """写坏的范围（§498）：前面不比后面小（"360–150 克"），或出处里同一单位写的都是范围、没有一段装得下它（"还剩 2–4 次"对"2–3 次"）。
    两头都是他说过的、按体重或剂量算出来的不管。"""
    given = [(float(a), float(b), u) for t in sources for a, b, u in _spans(t) if b and u]
    out: set[float] = set()
    for a, b, u in _spans(plain):
        if not b:
            continue
        lo, hi = float(a), float(b)
        if all(any(abs(x - v) < 1e-9 for v in own) or other(x) for x in (lo, hi)):
            continue
        same = [(x, y) for x, y, g in given if _same_unit(u, g)] if u else []
        # "从 75 到 72 公斤""11 到 2 月"是正常说法，只有用短横连着又带单位的才算写反
        upside = lo >= hi and u and u != "月" and re.search(rf"{re.escape(a)}\s*[–\-~～]\s*{re.escape(b)}", plain)
        if upside or (lo < hi and same and any(lo == x or hi == y for x, y in same) and not any(x <= lo and hi <= y for x, y in same)):
            out |= {lo, hi}
    return out


_PER_WEEK = re.compile(r"每周|一周|每星期|一星期")  # "冲击 5–7 天，每天 22 克"的天不是次数


def _as_times(text: str) -> str:
    return re.sub(r"(\d)\s*天", r"\1 次", text)


# 份量举例（"2 个鸡蛋加一杯奶"）、说自己排了几个动作：不是要出处的数（§499）
_PORTION = re.compile(r"(?<![\d.–\-~])([1-4])\s*(?:个|杯|片|碗|份|根|盒|颗)\s*(?:水煮|煮|全)?(?:鸡?蛋|牛?奶|酸奶|豆浆|面包|吐司|米饭|香蕉|苹果|水果|玉米|红薯)")
_LISTED = re.compile(r"(?<![\d.–\-~])([2-8])\s*个动作")


def _portions(plain: str) -> list[float]:
    return [float(x) for rx in (_PORTION, _LISTED) for x in rx.findall(plain)]


# 每周几次对得上的只有这几条：成年人通用，不借老人、孩子、病人的（§499）
_WEEK_KB = {"有氧": ("K06",), "力量": ("K03", "K05", "K01", "K02")}
_CARDIO = re.compile(r"跑|有氧|骑|游泳|快走|单车")


def _weekly_source(sentence: str, want: set[tuple[float, str]], entries: Mapping[str, Entry],
                   calcs: Mapping[str, str]) -> tuple[str, list[Entry]] | None:  # fmt: skip
    """每周练几次、每周减多少公斤：到通用指南里找出处（§499）。一句里跑步和力量各说各的，分小段找；有一个对不上返回 None。"""
    if not _PER_WEEK.search(sentence):
        return None
    from ironm_agent.kb import default_kb

    kb = {e.id: e for e in default_kb().entries} | dict(entries)
    found: list[Entry] = []
    left = {(v, "次" if u == "天" else u) for v, u in want}
    kind = "有氧" if _CARDIO.search(sentence) else "力量"
    for part in re.split(r"[，,、；;：:]", _as_times(sentence)):
        kind = "有氧" if _CARDIO.search(part) else "力量" if re.search(r"力量|增肌|肌群|全身|抗阻", part) else kind
        spans = [(float(a), float(b or a), u) for a, b, u in _spans(part) if {(float(a), u), (float(b or a), u)} & left]
        for lo, hi, u in spans:
            ids = _WEEK_KB[kind] if u == "次" else ("K37",) if u in _KG_UNITS and re.search(r"减|降|瘦", sentence) else ()
            hit = next((kb[i] for i in ids if i in kb and lo <= hi and (
                any(x <= lo and hi <= y and g == u for p in kb[i].points if "每周" in p.text
                    for a, b, g in _spans(_as_times(p.text)) for x, y in [(float(a), float(b or a))])
                if u == "次" else all(traced(v, [x for x, fam in _of_weight([kb[i].as_evidence()], calcs) if u in fam])
                                      for v in (lo, hi))
            )), None)  # fmt: skip
            if hit is None:
                return None
            found.append(hit)
            left -= {(lo, u), (hi, u)}
    return ("".join(dict.fromkeys(f"〔{e.id}〕" for e in found)), found) if found and not left else None


def _untraced(sentence: str, entries: Mapping[str, Entry], calcs: Mapping[str, str], own: list[float]) -> list[float]:
    """这句里对不上出处的数：所引资料（原值，或落在资料写的范围里）、所引计算、他说的（单位是一类的）、量表刻度都对不上，
    也不是由这句里对上的数加减出来的。"""
    refs = [r for r in KB_REF.findall(sentence) if r in entries]
    texts = [entries[r].as_evidence() for r in refs]
    plain = _bare(sentence)
    dosed = _in_dose(plain, [calcs[c] for c in CALC_REF.findall(sentence) if c in calcs], calcs)
    if _PER_WEEK.search(plain):  # "每周 3–4 次"和资料里的"每周 3–4 天"是一回事（§498、§499）
        plain, texts = _as_times(plain), [_as_times(t) for t in texts]
    pool = _scale(plain) + _phones(plain) + _portions(plain)
    # 数和单位一起对（§498）："8 分钟"不能靠计算里的"8 次"过关；出处里没写单位的照旧只看数
    given = [v for t in [*texts, *(calcs[c] for c in CALC_REF.findall(sentence) if c in calcs)] for v in said_numbers(_sets_plain(t))]
    fallen = [v for v in _calc_numbers(sentence, calcs) if v > 0 and not any(abs(v - g) < 1e-9 for g in given)]
    written = written_numbers(plain)
    units = _units(plain)
    by_weight = _of_weight([*texts, *(calcs[c] for c in CALC_REF.findall(sentence) if c in calcs and "%" in plain)], calcs)  # 比例写在指标解读里的也认（§492）

    def weight(v: float) -> list[float]:
        found = {u for n, u in units if abs(n - v) < 1e-9 and u}
        return [x for x, fam in by_weight if found & fam]

    sources = [_sets_plain(t) for t in [*texts, *(calcs[c] for c in CALC_REF.findall(sentence) if c in calcs)]]
    broken = _broken_ranges(plain, sources, own, lambda v: bool(weight(v)) or float(v) in dosed)

    # 他说的数不再套换算（斤公斤在 said_numbers、_mine 里按单位换好了），免得"140 公斤"换成"140 斤"也对上
    ok = [traced(v, [*pool, *fallen, *weight(v), *_mine(v, units, given)], conv=conversions(plain, v)) or traced(v, _mine(v, units, own))
          or _ranged(v, plain, texts) or float(v) in dosed for v in written]
    ok = [y and float(v) not in broken for v, y in zip(written, ok, strict=True)]  # fmt: skip
    return _derived([v for v, y in zip(written, ok, strict=True) if not y],
                    [v for v, y in zip(written, ok, strict=True) if y], sentence)  # fmt: skip


def _statement_problems(seg_text: str, cites: Sequence[str], *, support: Mapping[str, Sequence[float]],
                        entries: Mapping[str, Entry], calcs: Mapping[str, str], own: list[float]) -> list[str]:  # fmt: skip
    bad_rows = [c for c in cites if c not in support]
    if bad_rows:
        where = "" if support else "（这一轮没有数据行：他的数据在档案和计算结果里，去掉 <statement> 标记，句末标〔C编号〕）"
        return [f"引用了不存在的数据编号：{'、'.join(bad_rows)}{where}"]
    refs = [r for r in KB_REF.findall(seg_text) if r in entries]
    data = [v for c in cites for v in support[c]] + _calc_numbers(seg_text, calcs)
    coefs = [v for r in refs for v in written_numbers(entries[r].as_evidence())]
    plain = cn_digits(ANY_REF.sub("", seg_text))  # 数据句里的中文数字也核（§336 需求 7）
    loose = [v for v in written_numbers(plain) if not traced(v, own, data=data, coefs=coefs, conv=conversions(plain, v))]
    return [f"带数据编号的句子里，这些数字在所引的数据行里找不到：{_shown(loose)}"] if loose else []


def _menu_items(sentence: str) -> bool:
    from ironm_agent.protools.chain_menu import mentioned

    return bool(mentioned(sentence))


def _sentence_problems(
    sentence: str,
    *,
    entries: Mapping[str, Entry],
    calcs: Mapping[str, str],
    own: list[float],
    experience: Sequence[float] | None = None,
    rows: bool = True,
) -> list[str]:
    estimate = "〔估〕" in sentence  # 写了按什么估、验过依据的估计（§293）：只看热量
    if EXPERIENCE in sentence or estimate:
        # 管家整合时：经验句里的数字必须来自某位专业 Agent 的意见，整合不能自己加数字
        if experience is not None:
            loose = [
                v
                for v in written_numbers(ANY_REF.sub("", sentence))
                if not traced(v, [*experience, *own])
            ]
            return (
                [f"「{sentence.strip()[:30]}…」里的数字 {_shown(loose)} 不在任何专业角色的意见里"]
                if loose
                else []
            )
        # 带"估"字的不核热量，但菜单库里查得到的餐品不能估（§332 需求 13，和〔估〕的规矩一致，marks.estimate）
        guessed = bool(re.search(r"(?<!评)估", sentence)) and not _menu_items(sentence)  # "评估"不算（§359 需求 20.9）
        energy = _energy(sentence)
        if estimate:  # 〔估〕：这一轮查到、算出的热量里有这个数的也算对得上（§256）
            given = [*own, *(v for c in calcs.values() for v in written_numbers(c)),
                     *(v for e in entries.values() for v in written_numbers(e.as_evidence()))]  # fmt: skip
            kcal = [] if guessed else [v for v in energy if not traced(v, given)]
        else:  # 经验句的热量和别的数一样，只认他说过的、这句引的（§359 需求 18：以前这一轮哪有同一个数都放过）
            untraced = _untraced(sentence, entries, calcs, own)
            kcal = [] if guessed else [v for v in energy if any(abs(v - u) < 1e-9 for u in untraced)]
        # 建议的范围、上限（一顿多少）不是查得到的数：照实写成估计的就行，由模型说明、代码不猜（§292）
        out = ([f"「{sentence.strip()[:30]}…」里的热量 {_shown(kcal)} 千卡没有出处：具体食物、具体一餐的热量照菜单、食物库或计算写，"
                "句末标对应的〔C编号〕，查不到就不报数；建议的范围、上限不是查来的，照实写成估计的"
                "（如「一顿估计 600–700 千卡」）"] if kcal else [])  # fmt: skip
        if estimate:
            return out
        # 经验句里热量以外的数照样要出处（§359：以前不核，组次、分钟、克数凭印象写也放过去了）
        loose = [v for v in _untraced(sentence, entries, calcs, own) if not any(abs(v - k) < 1e-9 for k in energy)]
        if loose:
            out.append(f"「{sentence.strip()[:30]}…」标了〔经验〕，但数字 {_shown(loose)} 没有出处：组次、时长、克数这类具体的量"
                       "照资料或计算写，句末标〔K编号〕或〔C编号〕（没查过就先查资料），查不到就不写这个数")  # fmt: skip
        return out
    refs = [r for r in KB_REF.findall(sentence) if r in entries]
    loose = _untraced(sentence, entries, calcs, own)
    if not loose:
        return []
    where = (
        f"所引的{'、'.join(refs)}"
        if refs
        else "这一句（没有标出处：" + ("用到用户数据要写成 <statement>这句话<cite>[r编号]</cite></statement>，" if rows
                               else "他本人的数据在档案和计算结果里，标〔C编号〕；") +  # 没有数据行不教 r 编号（§274）
        "用到资料要在句末写〔K编号〕，用到指标计算结果写〔C编号〕；凭专业经验说的写〔经验〕，但经验句不能带数）"
    )
    moves = [r for r in refs if entries[r].level == "library"]
    if moves and set(_units(ANY_REF.sub("", sentence))) & {(v, u) for v in loose for u in ("组", "次")}:
        # 动作库条目只有做法：组数次数引错了地方（§359 自测 I03、M02：改一次还是引动作库，数被删）
        where += f"（{'、'.join(moves)} 是动作库，只写做法；组数次数照他的计划〔C编号〕或写着训练量的资料〔K编号〕写，没查过就先查资料）"
    return [f"「{sentence.strip()[:30]}…」里的数字 {_shown(loose)} 在{where}里找不到"]


def check_text(
    text: str,
    *,
    support: Mapping[str, Sequence[float]],
    entries: Mapping[str, Entry],
    question: str,
    calcs: Mapping[str, str] | None = None,
    experience: Sequence[float] | None = None,
) -> list[str]:
    """返回问题清单（为空表示通过）。calcs：指标计算结果（C 编号 → 含数字的说明）；
    experience：整合时经验句允许的数字（各专业 Agent 意见里的数字），专业 Agent 自己写意见时为 None。"""
    from mirobody.kernel.citations import parse

    calcs = calcs or {}
    problems: list[str] = []
    if text.count("<statement>") != text.count("</statement>"):
        problems.append("<statement> 标记没有成对")
    unknown = [r for r in dict.fromkeys(KB_REF.findall(text)) if r not in entries]
    unknown += [r for r in dict.fromkeys(CALC_REF.findall(text)) if r not in calcs]
    if unknown:
        problems.append(f"引用了不存在的资料或计算编号：{'、'.join(unknown)}")
    own = said_numbers(question)
    for seg in parse(text):
        if seg.statement:
            problems += _statement_problems(
                seg.text, seg.cites, support=support, entries=entries, calcs=calcs, own=own
            )
            continue
        for sentence in sentences(seg.text):
            problems += _sentence_problems(
                sentence, entries=entries, calcs=calcs, own=own, experience=experience, rows=bool(support)
            )
    return problems


def drop_wrong_refs(text: str, *, entries: Mapping[str, Entry], calcs: Mapping[str, str], question: str) -> str:
    """数照发，但资料里一个都找不到这句的数时，不说出自那条资料（§503）：宁可不标，不标错。"""
    own = said_numbers(question)

    def fix(m: re.Match[str]) -> str:
        sentence = m.group(0)
        refs = [r for r in KB_REF.findall(sentence) if r in entries]
        if not refs or not _sentence_problems(sentence, entries=entries, calcs=calcs, own=own):
            return sentence
        nums = written_numbers(ANY_REF.sub("", sentence))
        for r in refs:
            if not any(traced(v, written_numbers(entries[r].as_evidence())) for v in nums):
                sentence = sentence.replace(f"〔{r}〕", "")
        return sentence

    return _SENTENCE.sub(fix, text)


_ITEM = re.compile(r"^(\s*)(\d{1,2})([.、．]\s*)")
_JOINER = re.compile(r"(^|[：:，,；;])\s*(?:或者|或是|还是|以及|并且|而且)")


def after_cut(before: str, after: str) -> str:
    """删过数的回答收拾残句（§383）：删得只剩几个字的条目整条去掉，开头剩下的"或者""以及"去掉，
    列表重新从 1 编号。只动删过的行，没删过的回答原样。"""
    if after == before:
        return after
    old = {x.strip() for x in before.split("\n")}
    lines = []
    for line in after.split("\n"):
        if line.strip() and line.strip() not in old:
            head = _ITEM.match(line)
            rest = _JOINER.sub(r"\1", line[head.end():] if head else line)
            plain = re.sub(r"<[^>]+>|〔[^〕]*〕|[\s。，、；：！？,.;:!?]", "", ANY_REF.sub("", rest))
            gone = [x[m.end():] for x in before.split("\n") if (m := _ITEM.match(x)) and head and m.group(2) == head.group(2)]
            tail = [x for x in gone if plain and plain in x and not re.sub(r"\s", "", x).startswith(plain)]
            # shortcut: 只剩 4 个字以内的尾巴才去（"补足总量"）；"动作稳了再加"这种 6 个字的照留（§359 K06），再有误删再改
            if head and len(plain) <= 4 and not re.search(r"\d", plain) and tail:
                continue  # "2. 每天 116–145 克，补足总量。"删剩"补足总量"：前半没了只剩尾巴；"1. 臀桥："这种开头留着
            line = (head.group(0) if head else "") + rest
        lines.append(line)
    # 每段里的列表：删掉了其中一条（编号断了，或前一条原来有、现在没了）才重新从 1 编号；本来就接着上段编的不动
    gone_nums = ({int(m.group(2)) for x in before.split("\n") if (m := _ITEM.match(x))}
                 - {int(m.group(2)) for x in lines if (m := _ITEM.match(x))})
    out: list[str] = []
    para: list[str] = []
    for line in [*lines, ""]:
        if line.strip():
            para.append(line)
            continue
        nums = [int(m.group(2)) for x in para if (m := _ITEM.match(x))]
        if nums and (nums != list(range(nums[0], nums[0] + len(nums))) or (nums[0] > 1 and nums[0] - 1 in gone_nums)):
            n = 0
            for i, x in enumerate(para):
                if m := _ITEM.match(x):
                    n += 1
                    para[i] = f"{m.group(1)}{n}{m.group(3)}" + x[m.end():]
        out += [*para, line]
        para = []
    return "\n".join(out[:-1])


# 说的是他本人的情况（他有什么、他是多少），不是叫他怎么做（"你先做 3 组"）：这种句子里的数要对得上（§288）
_HIS_FACT = re.compile(
    r"你(?:的|家里?|有|最重|最轻|体重|身高|腰围|体脂|已经练了|练了|之前|以前|上次|平时|昨晚|昨天|前天|前晚|最近|这几天|"
    r"这周|上周|上个月|那次|目前|血压|心率|静息|睡了|睡得|步数|体检|化验)|您(?:的|家)"
)


_CLAUSE = re.compile(r"[^，,、：:]*[，,、：:]?")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_MIN_LEFT = 4  # 删掉对不上的小段后，剩下至少几个汉字才留（§273）


# 列出来的一条开头："1. ""- "
_LIST_HEAD = re.compile(r"\s*(?:\d{1,2}(?:[.．](?!\d)|[、)）])|[-•·*])\s*")  # "1.5 小时"不是编号（§359 需求 20.7）
# 动作名后面、数前面的虚词（"每边 2 组""做 3 组"）：留名字时去掉
_BEFORE_NUM = re.compile(r"(?:每边|每侧|每组|每次|每周|每天|各|做|共|约|大概|先|用)+$")
_DOSE = re.compile(r"\d+(?:\s*[–\-~]\s*\d+)?\s*(?:组|次|个|下|秒|分钟|[×xX])")


def _is_name(name: str) -> bool:
    """动作库认得的动作、食物库认得的食物（"1. 肉包 1 个、鸡蛋 1 个……"删数后留"1. 肉包："）。"""
    from ironm_agent.exercise_names import table  # 这里才用：免得核对模块一加载就读动作库、食物库
    from ironm_agent.foods import find

    return len(_CJK.findall(name)) >= 2 and (table().lookup(name) is not None or find(name) is not None)


def _label(part: str) -> str | None:
    """列出来的一条开头那一小段（"1. 臀桥 3 组每组 12 次："）删数后留下的编号和动作名（"1. 臀桥："，§359 需求 13）；
    开头不是"动作名 + 组次"的只留编号（"2. 缺口每天不超过约 500 千卡，"不留成"2. 缺口每天不超过，"，§359 需求 17）。"""
    head = _LIST_HEAD.match(part)
    if head is None or not head.group(0).strip():
        return None
    rest = part[head.end():]
    digit = re.search(r"\d", rest)
    name = _BEFORE_NUM.sub("", rest[: digit.start()].rstrip()).rstrip() if digit else ""
    if digit is None or not _DOSE.match(rest, digit.start()) or not _is_name(name):
        return head.group(0)  # "2. 重量从能做 12–15 次的开始"：开头不是动作名，只留编号（§359 需求 20.11，题库 K06）
    sep = part[len(part.rstrip("，,、：: ")):].strip() or "："
    return head.group(0) + name + sep


def trim(sentence: str, ok: Callable[[str], bool], *, label: bool = False) -> str | None:
    """一句里对不上的数所在的那一小段（逗号、顿号、冒号隔开的）删掉，其余留下（§273）。
    ok(句子) 判断一段是否通过核对；出处标记、句末标点照留。删不出能用的（没删掉什么、剩下太短、仍不通过）返回 None。
    label：列出来的一条开头那一小段删数、留编号和动作名（§359 需求 13）；删剂量这类不留。"""
    marks = "".join(ANY_REF.findall(sentence))
    body = ANY_REF.sub("", sentence)
    m = re.search(r"[。！？；\n\s]*$", body)
    end = m.group(0) if m else ""
    core = body[: len(body) - len(end)]
    parts = [p for p in _CLAUSE.findall(core) if p]
    tail = end.strip() or "。"
    fine = [ok(p.rstrip("，,、：: ") + tail + marks) for p in parts]
    for i in range(len(parts) - 1, 0, -1):  # "肩、髋、膝成一条线停 1 秒"：最后一段删了，前面并列的短词一起删（§498）
        if not fine[i] and fine[i - 1] and parts[i - 1].endswith("、") and len(_CJK.findall(parts[i - 1])) <= 3:
            fine[i - 1] = False
    kept = [p for p, y in zip(parts, fine, strict=True) if y]
    named = bool(label and parts and kept and parts[0] is not kept[0] and (name := _label(parts[0])))
    if named:
        kept.insert(0, name)
    if not kept or (len(kept) == len(parts) and parts[0] in kept):  # 什么都没删：不用修
        return None
    if parts[0] not in kept and not named and _DANGLING.match("".join(kept)):
        return None  # 开头那一小段删了，剩下的得接着前面说（"本来就在合理区间"）：整句不留（§408 需求 6）
    left = "".join(kept).rstrip("，,、：: ")
    if len(_CJK.findall(left)) < _MIN_LEFT or (parts[-1] not in kept and _IF.match(left)):
        return None  # 太短，或删了后果只剩"要是……"条件：整句不留（§362 实测 E04）
    out = left + tail + marks + end[len(end.rstrip()) :]
    return out if ok(out) else None


_IF = re.compile(r"\s*(?:要是|如果|假如|万一|一旦|只要)")
# shortcut: 承接前文的开头按词判断，常见的几种；再有别的接不上的再补（§408 需求 6）
_DANGLING = re.compile(r"\s*(?:本来|正好|刚好|落在|属于|处在|处于|相当于|也就是|而且|并且|所以|因此|其中|"
                       r"这个(?:速度|量|数|范围|区间|水平)|已经在|也|都|就|才|又)")

# 数字后面跟的单位：补出处时要求资料里同一个数后面也是这个单位，免得"3 组"对上资料里不相干的 3（审查 11-05）
_UNIT = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:[–\-~～至到]\s*(\d+(?:\.\d+)?)\s*)?([%％℃°]|[μµ]?[a-zA-Z]{1,4}|[\u4e00-\u9fff]{1,2})?"
)
# 数后面跟的这些才算单位（§274）：别的字（"520 比参考"的"比参"）不算，那个数按没单位对
UNIT_WORDS = frozenset([
    "千卡", "大卡", "卡", "克", "毫克", "千克", "公斤", "斤", "次", "组",
    "分钟", "分", "秒", "小时", "天", "周", "个月", "月", "年", "岁",
    "厘米", "米", "公里", "步", "毫升", "升", "杯", "份", "个", "块",
    "片", "勺", "碗", "倍", "度", "次/分", "毫米", "毫摩", "微摩", "单位", "毫秒",
    "粒", "支", "瓶", "盒", "层", "节", "圈", "轮", "下", "口",
])


def _unit_of(raw: str) -> str:
    if not raw:
        return ""
    if raw in "%％℃°" or raw[0] in "μµ" or raw[0].isascii():
        return raw.lower()
    if raw in UNIT_WORDS:
        return raw
    return raw[0] if raw[0] in UNIT_WORDS else ""
# 说他自己的：带"你"，或说他自己的测量（"最近一次测是 118/76"，§378 D10）
_ABOUT_HIM = re.compile(r"你|您|最近一次|上一次|上次|这次|这两次|前一次|量的是|测的是|测是|记录里|记录的")


_GE = re.compile(r"个(?=小时|钟头|星期|礼拜)")  # "7 个小时"按小时认，不按"个"（§359 需求 20.5）


_PER_KG_AFTER = re.compile(r"\s*/\s*(?:公斤|千克|kg)", re.IGNORECASE)


def _spans(text: str) -> list[tuple[str, str, str]]:
    """数（范围写两头）和它的单位；"6–10 克/公斤"的单位记成"克/公斤"，不当成 10 克（§359 需求 20.9）。"""
    text = _GE.sub("", text).replace("钟头", "小时").replace("星期", "周").replace("礼拜", "周")
    out = []
    for m in _UNIT.finditer(text):
        unit = _unit_of(m.group(3) or "")
        out.append((m.group(1), m.group(2) or "", unit + "/公斤" if unit and _PER_KG_AFTER.match(text, m.end()) else unit))
    return out


def _units(text: str) -> set[tuple[float, str]]:
    """数和它的单位；后面不是单位的记成空字符串（§274）。范围"3–4 周"：两头都算带这个单位。"""
    return {(float(x), u) for a, b, u in _spans(text) for x in (a, b) if x}


def _bigrams(text: str) -> set[str]:
    t = "".join(_CJK.findall(text))
    return {t[i : i + 2] for i in range(len(t) - 1)}


def _closest(sentence: str, ids: Sequence[str], calcs: Mapping[str, str]) -> list[str]:
    """几份计算结果都有这个数时标哪份（§274）：和这句用词最接近的，再看内容最短（只说这件事的）。
    热量几份分不出远近时（"目标 2225"和"上周吃了 2225"）几份都标（§359 需求 21.3；以前不猜、退回模型）。"""
    if len(ids) == 1:
        return [ids[0]]
    near = {c: len(_bigrams(sentence) & _bigrams(calcs[c])) for c in ids}
    top = max(near.values())
    tied = [c for c in ids if near[c] == top]
    if len(tied) > 1 and _energy(sentence):
        # 几份是同一类结果（几次查菜单都给了"合计 680 千卡"）：说的是同一个官方数，标最近那份（§291）
        if len({calcs[c].split("：", 1)[0] for c in tied}) == 1:
            return [_latest(tied)]
        return list(tied)
    return [min(tied, key=lambda c: len(calcs[c]))]


def _latest(ids: Sequence[str]) -> str:
    return max(ids, key=lambda c: int(c[1:]) if c[1:].isdigit() else -1)


def _distinct(v: float) -> bool:
    """没带单位的数，够特别才去出处里找（三位数以上或带小数）：小整数凑巧对上的太多（§274）。"""
    return abs(v) >= 100 or v != int(v)


# 查数据工具给的表格行（"5.1|mmol/L"、"value=4.6, unit=mmol/L"）：数和单位连起来再对（§359 自测 D12：以前这类句子靠标经验放行）
_TABLE_UNIT = re.compile(r"value=(-?\d+(?:\.\d+)?),\s*unit=")


def _flat(text: str) -> str:
    return _TABLE_UNIT.sub(r"\1 ", text.replace("|", " "))


def _same_unit(a: str, b: str) -> bool:
    """同一个量（"公斤"和"kg"算一样，"分"和"分钟"、"千卡"和"千克"不算，§359 需求 20.9）；认不出的单位照旧比头一个字。"""
    if a.endswith("/公斤") != b.endswith("/公斤"):
        return False  # "6–10 克/公斤"不是 10 克
    a, b = a.removesuffix("/公斤"), b.removesuffix("/公斤")
    ka, kb = _KINDS.get(a.lower()), _KINDS.get(b.lower())
    return ka == kb if ka and kb else a[:1] == b[:1]


_OPS = "×xX*÷/+=＝−"
_NUM = re.compile(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])")


def _operands(line: str) -> list[float]:
    """算式里挨着运算符的数（"每日总消耗 2513 × 1.1 = 2764"里三个都是；"步数 8532，"不是，§359 需求 20.6）。"""
    return [float(m.group()) for m in _NUM.finditer(line)
            if line[: m.start()].rstrip()[-1:] in tuple(_OPS) or line[m.end() :].lstrip()[:1] in tuple(_OPS)]  # fmt: skip


# 计划里的"动作 组×次"（"臀桥 4×12–15"）；只认小整数，算式"2633 × 1.1"不算
_SETS_REPS = re.compile(r"([\u4e00-\u9fff]{2,})\s*(\d{1,2})\s*[×xX]\s*(?:每[侧边]\s*)?(\d{1,3}(?:\s*[–\-~]\s*\d{1,3})?)(?![\d.])(\s*秒)?")


def _sets_of(text: str, sentence: str) -> str:
    """计划、预览里这句话点到名字的动作，写成"4 组 12–15 次"，让"臀桥改成 4 组"对得上（§359 自测 E08）。
    只取点到的动作：不然"每个动作做 3 组"会凑巧对上计划里别的动作的 3 组。"""
    return "".join(f"\n{n} {a} 组 {b} {'秒' if s else '次'}" for n, a, b, s in _SETS_REPS.findall(text) if n[-2:] in sentence)


_WEEKLY = re.compile(r"每周|一周|每星期|一星期|每天|一天|每月")
_DOSE_LINE = re.compile(r"剂量：每组 (\d{1,3})–(\d{1,3}) 次、每个动作不超过 (\d{1,2}) 组")


# 这些"几次"不是做几次：心率、还剩几次力气
_NOT_REPS = re.compile(r"次\s*/|心率|呼吸|还剩|余力|还能再做")


def _ends(reps: str) -> tuple[int, int]:
    found = [int(x) for x in re.findall(r"\d+", reps)]
    return found[0], found[-1]


def _in_dose(sentence: str, given: Sequence[str], calcs: Mapping[str, str]) -> set[float]:
    """这句里的组次，落在「今天这一次」给他算的剂量里的（"每组 8–12 次、每个动作不超过 3 组"，§492）。
    计划、今天这次里写明了组次的动作要照写明的，不放宽；说一周几次的不算。"""
    line = next((m for c in given if c.startswith(SESSION_HEAD) and (m := _DOSE_LINE.search(c))), None)
    if line is None or _WEEKLY.search(sentence) or _NOT_REPS.search(sentence):
        return set()
    low, high, sets = map(int, line.groups())
    units = _units(sentence)
    reps = {(v, u) for v, u in units if u in ("组", "次")}
    fixed = {(int(a), *_ends(b)) for c in calcs.values() for n, a, b, s in _SETS_REPS.findall(c) if n in sentence and not s}
    if len(fixed) > 1:
        return set()  # 一句里几个动作、组次还不一样：分不清哪个数说哪个动作，照旧核
    if fixed:  # 写明了组次的动作：组数要一样，次数要在它自己的范围里（"臀桥 2×8–12"写成"2 组、每组 8–10 次"算）
        inside = all(any(lo <= v <= hi if u == "次" else v == a for a, lo, hi in fixed) for v, u in reps)
    else:
        inside = all(low <= v <= high if u == "次" else 1 <= v <= sets for v, u in reps)
    if not inside:
        return set()  # 有一个在外面（"12–45 次"）：整句不放宽
    return {v for v, _ in reps if {u for x, u in units if x == v} <= {"组", "次"}}


def _elsewhere(w: tuple[float, str], text: str) -> bool:
    """带小数的数，出处那一句里没跟单位、同一句别处写着这个单位（"平均 75.2 公斤，最低 74.7"），也算对得上（§492）。"""
    v, u = w
    return v != int(v) and any((v, "") in (got := _units(seg)) and any(_same_unit(u, x) for _, x in got if x)
                               for seg in re.split(r"[。；;\n]", text))


def _matches(w: tuple[float, str], text: str, *, ranges: bool = False) -> bool:
    """出处里有这个数：带单位的要单位对得上；没单位的要够特别、出处里写着这个数。
    ranges：资料里写的是范围、同一单位、数落在范围里也算（§359，只用于依据库的资料）。"""
    v, u = w
    text = _flat(text)
    if u:
        return any(abs(v - hv) < 1e-9 and _same_unit(u, hu) for hv, hu in _units(text)) or _elsewhere(w, text) or (
            ranges and u not in _NO_RANGE
            and any(b and hu == u and float(a) <= v <= float(b) for a, b, hu in _spans(text))
        ) or (u in _NO_RANGE and any(  # 算式里的热量（"每日总消耗 2513 × 1.1 = 2764"）：只认算式里的数，同一行写着千卡（§359 需求 18、20.6）
            abs(v - x) < 1e-9 for line in text.split("\n") if _KCAL_WORD.search(line) for x in _operands(line)))
    return _distinct(v) and any(abs(v - x) < 1e-9 for x in written_numbers(text))


type Library = Callable[[str], Sequence[Entry]]


def _source_for(sentence: str, loose: Sequence[float], *, cited: Sequence[str], entries: Mapping[str, Entry],
                calcs: Mapping[str, str], support: Mapping[str, Sequence[float]],
                library: Library | None = None, doses: Mapping[str, str] | None = None,
                ) -> tuple[str, Entry | None] | None:  # fmt: skip
    """先按指标名给没写单位的数找出处（§359 需求 21.2），剩下的数照 _by_units 找；有一个找不到返回 None。"""
    head = _LIST_HEAD.match(sentence)
    sentence = sentence[head.end():] if head else sentence  # 列表编号"2."不是数（不然凑成"没单位的 2"）
    bare = {v for v, u in _units(sentence) if not u} - {v for v, u in _units(sentence) if u}
    by_metric = {v: _closest(sentence, hits, calcs)[0] for v in loose
                 if v in bare and not _distinct(v) and (hits := _metric_calcs(sentence, v, calcs))}  # fmt: skip
    marks = "".join(dict.fromkeys(f"〔{c}〕" for c in by_metric.values()))
    rest = [v for v in loose if v not in by_metric]
    doses = doses or {}
    for c in doses:  # 组次落在给他算的剂量里（§492）
        if fit := _in_dose(sentence, [doses[c]], doses) & set(rest):
            marks += f"〔{c}〕" if f"〔{c}〕" not in marks else ""
            rest = [v for v in rest if v not in fit]
    if not rest:
        return (marks, None) if marks else None
    got = _by_units(sentence, rest, cited=cited, entries=entries, calcs=calcs, support=support, library=library)
    if got is None or not marks:
        return got
    if got[0].startswith("<cite>"):
        return None  # 一半是计算、一半是数据行：说不准，照旧退回
    return got[0] + "".join(m for m in re.findall(r"〔[^〕]+〕", marks) if m not in got[0]), got[1]


# 计算结果里这个数后面写的是这些，就不是读数（"最近 67 天的静息心率"的 67）
_NOT_A_READING = frozenset({"天", "周", "月", "个月", "年", "岁", "%", "％"})
_SEG = re.compile(r"[；;\n、]")


def _metric_calcs(sentence: str, v: float, calcs: Mapping[str, str]) -> list[str]:
    """没写单位的数按它前面最近的指标名找出处（§359 需求 21.2）：计算结果里说同一个指标的那一段写着这个数
    （"静息心率 67，比你平时 58 高"对上"静息心率 67""静息心率：……你平时 58 次/分"）。"""
    kinds = {_metric_before(sentence, n.start()) for n in _NUM.finditer(sentence) if abs(float(n.group()) - v) < 1e-9}
    if len(kinds) != 1 or None in kinds:
        return []
    zh = next(z for k, z, _ in _METRICS if k in kinds)
    return [c for c, text in calcs.items() if any(
        zh.search(seg) and any(abs(x - v) < 1e-9 and u not in _NOT_A_READING for x, u in _units(seg))
        for seg in _SEG.split(_flat(text)))]  # fmt: skip


SESSION_HEAD = "今天这一次（代码算的）"  # casefile 里"今天这一次"那份计算的开头（§362 需求 1）
_SESSION_TALK = re.compile(r"热身|消耗|组间|休息|还剩|成数|减组|个动作|每次[^，。；\d]{0,4}\d+ ?分钟")
_SESSION_NOW = re.compile(r"今天|今晚|这次|这一次|这套")  # 说的就是今天这一次（"今晚练腿，约 40 分钟"，§492）
_SESSION_MOVE = re.compile(r"([^\s、：:；;，,（）()]{2,}?)(?: \d+×|各 \d+ 次)")


def _for_sentence(sentence: str, calcs: Mapping[str, str]) -> Mapping[str, str]:
    """代码替句子找出处时能用的计算结果：「今天这一次」只给说到它的句子用（句子里有其中的动作名，或说热身、消耗、
    组间休息、还剩几次）。它里面小的数多，"一周练 3 次"会凑巧对上"还剩 2–3 次"（§362 自测）。模型自己标了编号的照常核对。"""
    if not any(v.startswith(SESSION_HEAD) for v in calcs.values()):
        return calcs
    now = _SESSION_NOW.search(sentence) and not _WEEKLY.search(sentence) and (
        not re.search(r"心率|血压|睡|变异", sentence) or re.search(r"\d\s*组", sentence))  # "每个动作 1 组，因为没睡够"说的还是今天怎么练
    out = {}
    for k, v in calcs.items():
        if not v.startswith(SESSION_HEAD) or now or _SESSION_TALK.search(sentence):
            out[k] = v
        elif names := [n for n in _SESSION_MOVE.findall(v) if n in sentence]:
            # 只点了动作名的：只给写着这些动作的那几小段，"猫牛式各 15 次"不能对上别的动作的 15 次（§492）
            out[k] = "；".join(x for x in re.split(r"[；;。]", v) if any(n in x for n in names))
    return out


def _metric_units(sentence: str, v: float, calcs: Mapping[str, str]) -> set[str]:
    """和 _metric_calcs 同样按指标名找，返回计算结果里这个数后面写的单位。"""
    kinds = {_metric_before(sentence, n.start()) for n in _NUM.finditer(sentence) if abs(float(n.group()) - v) < 1e-9}
    if len(kinds) != 1 or None in kinds:
        return set()
    zh = next(z for k, z, _ in _METRICS if k in kinds)
    out: set[str] = set()
    for seg in (seg for text in calcs.values() for seg in _SEG.split(_flat(text)) if zh.search(seg)):
        for n in _NUM.finditer(seg):
            if abs(float(n.group()) - v) > 1e-9:
                continue
            u = next((u for x, u in _units(seg[n.start():n.end() + 8]) if abs(x - v) < 1e-9 and u), "")
            after = seg[n.end():].lstrip()
            if u and u not in _NOT_A_READING and after[:len(u)].lower() == u.lower():
                raw = after[:len(u)]  # 照出处的写法（mmHg 不写成 mmhg）
                per = _PER.match(after[len(u):])  # "次/分"、"千卡/天"：斜杠后面的也带上
                out.add(raw + (per.group() if per else ""))
    return out


_PER = re.compile(r"/[^\s\d，,。；;（）()、]{1,2}")


_RANGE_ON = re.compile(r"\s*[–\-~～至到]\s*\d")


def fill_units(sentence: str, calcs: Mapping[str, str]) -> str:
    """说他数据的数没写单位、按指标名在计算结果里找得到的：照那里补上单位（§362 需求 5，
    "静息心率 67，比你平时 58 高"→"静息心率 67 次/分，比你平时 58 次/分高"）。单位不止一种、找不到的不动；范围只补在后一个数后面。"""
    units = _units(ANY_REF.sub("", sentence))
    bare = {v for v, u in units if not u} - {v for v, u in units if u}
    if not bare:
        return sentence

    out, at = [], 0
    for n in _NUM.finditer(sentence):
        v = float(n.group())
        if v not in bare or _RANGE_ON.match(sentence, n.end()) or len(got := _metric_units(sentence, v, calcs)) != 1:
            continue
        unit = next(iter(got))
        # "58 高"补成"58 次/分高"；英文单位后面照旧留空格（"18.2 mmol/L 很高"）
        gap = re.match(r"[ \t]+(?=[\u4e00-\u9fff])", sentence[n.end():]) if _CJK.match(unit[-1]) else None
        out += [sentence[at:n.end()], f" {unit}"]
        at = n.end() + (gap.end() if gap else 0)
    return "".join(out) + sentence[at:]


def _by_units(sentence: str, loose: Sequence[float], *, cited: Sequence[str], entries: Mapping[str, Entry],
              calcs: Mapping[str, str], support: Mapping[str, Sequence[float]],
              library: Library | None = None) -> tuple[str, Entry | None] | None:  # fmt: skip
    """这几个数字全都能对上、又不会认错的那一处出处（§165）：回答别处引过的资料优先；
    其次正好一个计算结果；再次这一轮查到的资料里正好一条；再次按这句话到整个依据库里找、正好一条（§359）；
    最后健康数据里正好一行。都不行返回 None。返回（标记，新从依据库里找到的条目或 None）。
    资料和计算要数字连同单位都对得上（"5 克"对"5 克"；它自己引的资料写范围的落在范围里也算，热量除外）；健康数据只补说他自己的句子（有"你"）。"""
    want = {(v, u) for v, u in _units(sentence) if any(abs(v - x) < 1e-9 for x in loose)}
    if {v for v, _ in want} != {float(x) for x in loose}:
        return None  # 有的数没带单位：说不准是哪来的

    def same(text: str, ranges: bool = False) -> bool:
        return all(_matches(w, text, ranges=ranges) for w in want)

    def same_one(w: tuple[float, str], e: Entry) -> bool:
        return _matches(w, e.as_evidence())

    def kb(ids: Sequence[str], ranges: bool = False) -> list[str]:
        return [r for r in ids if r in entries and same(entries[r].as_evidence(), ranges=ranges)]

    if hit := kb(cited, ranges=True):  # 它自己引的资料写的是范围、数落在里面：算（代码替它找的要一字不差）
        return f"〔{hit[0]}〕", None
    if want and (hit := [r for r in cited if r in entries and all(  # 它引过的资料按体重算的量、这句用他体重算了（§359 需求 16、19）
            traced(v, [x for x, fam in _of_weight([entries[r].as_evidence()], calcs) if u in fam]) for v, u in want)]):
        return f"〔{hit[0]}〕", None
    texts = {c: calcs[c] + _sets_of(calcs[c], sentence) for c in calcs}
    by_weight = {r: _of_weight([entries[r].as_evidence()], calcs) for r in entries if r not in cited}
    ratio = {w for w in want if w[1] in ("%", "％")}  # 句子里得写着资料里的那个比例，不然体重乘什么都可能碰上
    if hit := [r for r, got in by_weight.items() if ratio and all(same_one(w, entries[r]) for w in ratio) and any(traced(v, [x for x, fam in got if u in fam]) and not same_one((v, u), entries[r])
                                                        for v, u in want)
               and all(same_one(w, entries[r]) or traced(w[0], [x for x, fam in got if w[1] in fam]) for w in want)]:  # fmt: skip
        # 查到了没标、又用他体重算了（"每周减 0.5–1%，就是 0.4–0.75 公斤"，§492）：标用词最接近的那条
        return f"〔{max(hit, key=lambda r: len(_bigrams(sentence) & _bigrams(entries[r].as_evidence())))}〕", None
    if hit := [c for c in calcs if same(texts[c])]:  # 几份都有：标最贴近的那份，分不出的都标（§274、§359 需求 21.3）
        return "".join(f"〔{c}〕" for c in _closest(sentence, hit, calcs)), None
    # 没带单位的几个数一起出现在正好一份计算结果里（"肌酐从上次 91 降到这次 74"对上他上传的报告）：就是那份（§359）
    def fits(text: str) -> bool:
        return all(_matches(w, text) or (not w[1] and any(abs(w[0] - x) < 1e-9 for x in written_numbers(text))) for w in want)

    # 同一种查询查了两次、同一行里都写着这几个数（两次"看你的健康数据"都是总胆固醇 4.6、参考 3.0–5.18）：标最近那次（§359 需求 21.3）
    if len(want) >= 2 and (hit := [c for c in calcs if fits(texts[c])]) and (len(hit) == 1 or (
            len({calcs[c].split("：", 1)[0] for c in hit}) == 1
            and all(any(fits(line) for line in calcs[c].split("\n")) for c in hit))):  # fmt: skip
        return f"〔{_latest(hit)}〕", None
    if len(hit := kb([r for r in entries if r not in cited])) == 1:
        return f"〔{hit[0]}〕", None
    # 这一轮没查到：按这句话到整个依据库里找（§359）；说他本人情况的句子不从资料里找（资料里的数说的不是他）
    if library is not None and not _HIS_FACT.search(sentence):
        found = [e for e in library(sentence) if e.id not in entries and _same_thing(sentence, e, same)]
        if len(found) == 1:
            return f"〔{found[0].id}〕", found[0]
    if _ABOUT_HIM.search(sentence):
        hit = [r for r, vals in support.items() if all(traced(v, list(vals)) for v in loose)]
        if len(hit) == 1:
            return f"<cite>[{hit[0]}]</cite>", None
        # 数分在几行（收缩压、舒张压各一行，§378）：每个数都找得到行的，这几行一起标上
        # shortcut: 一个数在几行里都有时取第一行（75 可能对上体重那行）；只是内部留底，要按指标对行时再改
        rows = [[r for r, vals in support.items() if traced(v, list(vals))] for v in loose]
        if not hit and len(loose) > 1 and all(rows):
            return "<cite>" + "".join(f"[{r}]" for r in dict.fromkeys(x[0] for x in rows)) + "</cite>", None
    mark = _covered(want, cited=cited, entries=entries, calcs=calcs)
    return (mark, None) if mark else None


_COMMON = frozenset({"每天", "每周", "一周", "以上", "以下", "左右", "大约", "可以", "就行", "时候", "这个", "一个", "一次"})


def _grams(text: str) -> set[str]:
    """一段话里的两字词（去掉数、单位和"每天""左右"这类不说明是哪件事的）。"""
    out = {seg[i : i + 2] for seg in re.findall(r"[\u4e00-\u9fff]+", text) for i in range(len(seg) - 1)}
    return {g for g in out if g not in UNIT_WORDS and g not in _COMMON}


def _same_thing(sentence: str, entry: Entry, same: Callable[[str], bool]) -> bool:
    """依据库里这条资料写着这些数的那一段，和这句话说的是同一件事（除了数和单位至少有一个词对得上）：
    12-09 实测"先用 5 分钟原地踏步"被挂上新冠后恢复运动那条（K107），只因为它也写着"5 分钟"（§367 需求 1）。"""
    mine = _grams(ANY_REF.sub("", sentence))
    parts = [x for t in (entry.summary, *(p.text for p in entry.points)) for x in re.split(r"[。；;]", t)]
    return any(same(x) and mine & _grams(x) for x in parts)


def _covered(want: set[tuple[float, str]], *, cited: Sequence[str], entries: Mapping[str, Entry],
             calcs: Mapping[str, str]) -> str | None:  # fmt: skip
    """一句里的数分别来自几处（§256）：每个数连同单位在计算或资料里各找一处（最多三处），
    剩下的能由已对上的数相加减算出来也算。都对不上返回 None。"""
    marks: list[str] = []
    left = set(want)
    order = sorted(calcs, key=lambda c: len(calcs[c]))  # 分处找出处：短的（只说这件事的）在前
    sure = [*((f"〔{r}〕", entries[r].as_evidence()) for r in cited if r in entries),
            *((f"〔{c}〕", calcs[c]) for c in order)]  # fmt: skip
    other = [(f"〔{r}〕", entries[r].as_evidence()) for r in entries if r not in cited]
    pools = [*sure, *other]

    def has(text: str, w: tuple[float, str]) -> bool:
        return _matches(w, text)

    # 资料几条都对得上、计算结果和已引的资料里又没有：可能认错，不猜（审查 11-05）；计算结果几份都有标最短的（§274）
    if any(not any(has(t, w) for _, t in sure) and sum(has(t, w) for _, t in other) > 1 for w in want):
        return None
    # 热量几份计算结果都有、分不出是哪份（目标和吃了的）：几份都标（§359 需求 21.3；§274 原来不猜）
    for w in want:
        if w[1] in _NO_RANGE and len(cs := [c for c in order if has(calcs[c], w)]) > 1:
            marks += [f"〔{c}〕" for c in cs if f"〔{c}〕" not in marks]
            left.discard(w)
    for mark, text in pools:
        got = {w for w in left if has(text, w)}
        if got and mark not in marks:
            marks.append(mark)
            left -= got
        if not left:
            break
    if left:
        known = [v for v, _ in want - left]
        if _derived([v for v, _ in left], known):
            return None
    return "".join(marks) if marks and len(marks) <= 3 else None


_PRESSURE = re.compile(r"(?<!\d)(\d{2,3})\s*/\s*(\d{2,3})(?!\d)")


def _pressure(sentence: str, loose: Sequence[float], calcs: Mapping[str, str], support: Mapping[str, Sequence[float]]) -> str:
    """说血压的句子，数都成对写着、每一对要么整对写在血压那份计算里，要么高压低压各有一行数据：返回要标的出处（§492）。
    shortcut: 数据行不带日期，只核每个数在不在行里，错配成另一次的低压看不出；行里带上日期后再按对核
    以前最近一次在计算里、上一次在数据行里，两边凑不齐就整句删掉，问血压只剩一句"仅供参考"。"""
    pairs = _PRESSURE.findall(sentence)
    if not pairs or not {float(v) for v in loose} <= {float(x) for p in pairs for x in p}:
        return ""
    calc = next((c for c, t in calcs.items() if t.startswith("血压：")), "")
    known = set(_PRESSURE.findall(calcs[calc])) if calc else set()
    rows: list[str] = []
    for p in pairs:
        if p in known:
            continue
        hit = [next((r for r, vals in support.items() if any(abs(v - float(x)) < 1e-9 for v in vals)), "") for x in p]
        if not all(hit) or hit[0] == hit[1]:
            return ""
        rows += hit
    if not rows:
        return ""
    return f"〔{calc}〕" * bool(calc) + "<cite>" + "".join(f"[{r}]" for r in dict.fromkeys(rows)) + "</cite>"


def autocite(
    text: str,
    *,
    support: Mapping[str, Sequence[float]],
    entries: Mapping[str, Entry],
    question: str,
    calcs: Mapping[str, str] | None = None,
    library: Library | None = None,
    added: dict[str, Entry] | None = None,
) -> str:
    """出处由代码来标（§165、§274），省一次退回模型：
    - 没标或标的出处里没有这个数：数（连同单位）在这一轮的资料、计算、健康数据里找得到就标上；计算结果几份都有标最贴近的；
    - 这一轮没查到的，按这句话到整个依据库里找（library），正好一条对得上就标上，条目放进 added（§359）；
    - 写了不存在的编号的去掉；写成他本人数据却引了不存在的数据行的，拆掉标记再按上面补；
    - 标了〔经验〕却带数的，数找得到出处就换成那个出处（§359）。
    哪都找不到的不动，照旧退回模型（§359 起不再自动标〔经验〕放行）。"""
    from mirobody.kernel.citations import parse

    calcs = calcs or {}
    entries = dict(entries)  # 从依据库里新找到的条目加进来，后面的句子和复核都认
    own = said_numbers(question)
    cited = [r for r in dict.fromkeys(KB_REF.findall(text)) if r in entries]
    changed = False

    def known(ref: str) -> bool:
        return ref in entries or ref in calcs or ref == "经验"

    def _units_filled(sentence: str) -> str:  # 补了单位要照样对得上出处，不然不补（§362 需求 5）
        filled = fill_units(sentence, calcs)
        return sentence if filled == sentence or _sentence_problems(filled, entries=entries, calcs=calcs, own=own) else filled

    def fix(m: re.Match[str]) -> str:
        nonlocal changed
        sentence = m.group(0)
        if not sentence.strip() or "⟦" in sentence:
            return sentence
        s2 = re.sub(r"〔(K\d{2,4}|C\d{1,3})〕", lambda r: r.group(0) if known(r.group(1)) else "", sentence)
        if not _sentence_problems(s2, entries=entries, calcs=calcs, own=own):
            s2 = _units_filled(s2)
            changed = changed or s2 != sentence
            return s2
        if "〔估〕" in s2:  # 估计句里没出处的热量：照旧退回（§256）
            changed = changed or s2 != sentence
            return s2
        s3 = s2.replace(EXPERIENCE, "")  # 标了经验却带数：数找得到出处就换成那个出处（§359）
        bare = _bare(s3)
        pool = [v for r in KB_REF.findall(s3) if r in entries for v in written_numbers(entries[r].as_evidence())]
        pool += _calc_numbers(s3, calcs) + own + _scale(bare) + _phones(bare)
        pool += _portions(bare)
        loose = [v for v in written_numbers(bare) if not traced(v, pool)]
        got = (_source_for(bare, loose, cited=cited, entries=entries, calcs=_for_sentence(bare, calcs), support=support,
                           library=library, doses=calcs) if loose else None)  # fmt: skip
        mark, new = got if got else (None, None)
        if mark is None and loose and (week := _weekly_source(
                bare, {(v, u) for v, u in _units(bare) if any(abs(v - x) < 1e-9 for x in loose)}, entries, calcs)):  # fmt: skip
            out = s3.rstrip("\n") + week[0] + s3[len(s3.rstrip("\n")):]
            extra = {e.id: e for e in week[1] if e.id not in entries}
            if not _sentence_problems(out, entries={**entries, **extra}, calcs=calcs, own=own):
                entries.update(extra)
                if added is not None:
                    added.update(extra)
                changed = True
                return out
        if (mark is None or (mark.startswith("<cite>") and ANY_REF.search(s3))) and (
                _ABOUT_HIM.search(bare) or CALC_REF.search(s3)) and (pair := _pressure(bare, loose, calcs, support)):  # 血压读数分在计算和几行数据里（§492）
            core = s3.rstrip("\n")
            out = f"{core}{pair}"
            if not _statement_problems(out.split("<cite>")[0], re.findall(r"\[(r\d+)\]", pair), support=support, entries=entries, calcs=calcs, own=own):
                changed = True
                return f"<statement>{out}</statement>{s3[len(core):]}"
        body = s3.rstrip("\n")
        tail = s3[len(body) :]
        if mark is not None and mark.startswith("<cite>"):
            if ANY_REF.search(s3):  # 已经标了资料或计算、另一半是他的数据：说不准，照旧退回
                changed = changed or s2 != sentence
                return s2
            changed = True
            return f"<statement>{body}{mark}</statement>{tail}"
        if mark is None:  # 哪都找不到：不再标经验放行（§359），照旧退回模型改那几句
            changed = changed or s2 != sentence
            return s2
        out = body + mark + tail
        if _sentence_problems(out, entries={**entries, **({new.id: new} if new else {})}, calcs=calcs, own=own):
            changed = changed or s2 != sentence
            return s2
        if new is not None:
            entries[new.id] = new
            if added is not None:
                added[new.id] = new
        changed = True
        return _units_filled(out)

    held: list[str] = []

    def hold(m: re.Match[str]) -> str:
        nonlocal changed
        whole = m.group(0)
        seg = next((x for x in parse(whole) if x.statement), None)
        if seg is not None and seg.cites and all(c not in support for c in seg.cites):
            changed = True  # 引了不存在的数据行：拆掉标记，按普通句子补出处（§274）
            return seg.text
        held.append(whole)
        return _tag(len(held) - 1)

    body = _SENTENCE.sub(fix, _STATEMENT.sub(hold, text))  # 带数据编号的句子不动
    if not changed:
        return text
    for i, whole in enumerate(held):
        body = body.replace(_tag(i), whole, 1)
    return body


def _tag(i: int) -> str:
    """占位符里不能有数字（会被当成句子里的数字），用字母编号：⟦Sa⟧、⟦Sb⟧ … ⟦Sba⟧。"""
    letters = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        letters = "abcdefghijklmnopqrstuvwxyz"[r] + letters
    return f"⟦S{letters}⟧"


def cited_ids(text: str) -> list[str]:
    """文字里引用到的全部依据编号（资料 K、计算 C、数据行 r），按出现顺序。"""
    from mirobody.kernel.citations import parse

    ids = [i.strip("〔〕") for i in ANY_REF.findall(text) if i != EXPERIENCE]
    for seg in parse(text):
        ids.extend(seg.cites)
    return list(dict.fromkeys(ids))


_CITE = re.compile(r"<cite>.*?</cite>", re.S)
_STATEMENT_TAG = re.compile(r"</?statement>")
# 核对时删掉一句后，前后的标点会挨在一起（"提醒一句：，先别…""…上限；。"）：留后面那个句末标点
_LOOSE_PUNCT = re.compile(r"[，、；：,]+([。！？；])|([，、；：])[，、；：,]+|([。！？])[。]+")


_ECHO = re.compile(r"([^。；！？\n<>]*?)<statement>(.*?)(<cite>.*?</cite>)</statement>", re.S)


def merge_echoes(text: str) -> str:
    """模型常把同一件事写两遍：先一句普通的话，后面紧跟一个带数据编号的 <statement> 当作"出处"
    （"空腹血糖 5.1，参考范围 3.9–6.1，在范围内<statement>空腹血糖 5.1，参考范围 3.9–6.1<cite>[r3]</cite></statement>"）。
    前面那半句的数字都在紧跟的标记里时，把前面那半句当作带编号的数据句，去掉重复的标记（spec [2026-10-23] §37）。
    标记里只有编号、句子写在外面（"……参考范围 3.9–6.1<statement><cite>[r3]</cite></statement>"）也照此合并。"""

    def fix(m: re.Match[str]) -> str:
        before, inner, cite = m.group(1), m.group(2), m.group(3)
        said = set(written_numbers(before))
        if not said or (inner.strip() and not said <= set(written_numbers(inner))):
            return m.group(0)
        lead = len(before) - len(before.lstrip())
        return f"{before[:lead]}<statement>{before[lead:].rstrip()}{cite}</statement>"

    return _ECHO.sub(fix, text)


# 其他内部编号（记忆条目〔m20〕、数据行〔r3〕等）也不给用户看
_ANY_MARK = re.compile(r"〔[^〔〕\n]{1,80}〕")  # 算式、估计的依据也去掉（§293）
# 模型偶尔把括号写错一半（12-01 F17"〔C6】"）：只认代码自己的编号格式，正常文字里的【】不动（§309）
_BROKEN_MARK = re.compile(r"[〔【\[](?:K\d{2,4}|C\d{1,3}|D\d{1,3}|r\d{1,4}|m\d{1,5}|经验|估)[〕】\]]")


def plain(text: str) -> str:
    """给用户看的正文：去掉出处标记、内部编号和数据引用的标签，只留话本身。"""
    out = _STATEMENT_TAG.sub("", _CITE.sub("", _ANY_MARK.sub("", ANY_REF.sub("", _BROKEN_MARK.sub("", text)))))
    out = out.replace("（）", "").replace("()", "")
    return _LOOSE_PUNCT.sub(lambda m: m.group(1) or m.group(2) or m.group(3), out).strip()


def loose_sources(
    text: str,
    *,
    entries: Mapping[str, Entry],
    calcs: Mapping[str, str],
    support: Mapping[str, Sequence[float]],
    question: str,
    found: Sequence[str] = (),
) -> dict[str, int]:
    """初稿里对不上的数，细分是哪种出处没能自动补上（§291，运行记录只记类别和个数，不记原文）：
    在哪找得到（他的话 / 计算里哪一类 / 资料 / 数据行 / 不算出处的工具 / 哪都没有），句子带不带〔经验〕、是不是热量、说没说"你"。"""
    from collections import Counter

    own = said_numbers(question)
    out: Counter[str] = Counter()
    for sentence in sentences(_STATEMENT.sub("", text)):
        if not _sentence_problems(sentence, entries=entries, calcs=calcs, own=own):
            continue
        refs = [r for r in KB_REF.findall(sentence) if r in entries]
        pool = [v for r in refs for v in written_numbers(entries[r].as_evidence())] + own + _calc_numbers(sentence, calcs)
        exp = EXPERIENCE in sentence
        written = _energy(sentence) if "〔估〕" in sentence else written_numbers(ANY_REF.sub("", sentence))  # §359
        kcal = set(_energy(sentence))
        unit_of = dict(sorted(_units(ANY_REF.sub("", sentence)), key=lambda w: bool(w[1])))  # 有单位的优先（§362 需求 6）

        def has(v: float, text: str, unit_of: Mapping[float, str] = unit_of) -> bool:  # 带单位的要单位对得上；没写单位的照旧只比数
            u = unit_of.get(v, "")
            return _matches((v, u), text) if u else traced(v, written_numbers(text))

        for v in written:
            if traced(v, pool):
                continue
            hits = [k.split("：", 1)[0][:8] for k, c in ((c.split("：", 1)[0], c) for c in calcs.values()) if has(v, c)]
            lib = [e for e in entries.values() if has(v, e.as_evidence())]
            where = (
                "他的话" if traced(v, own) else
                f"计算:{'+'.join(sorted(set(hits)))[:24]}" + ("(多份)" if len(hits) > 1 else "") if hits else
                "资料" + ("(多条)" if len(lib) > 1 else "") if lib else
                "数据行" if any(traced(v, list(vals)) for vals in support.values()) else
                "不算出处的工具" if any(has(v, t) for t in found) else
                "哪都没有"
            )  # fmt: skip
            flags = "".join(f for f, on in (("|经验", exp), ("|热量", v in kcal), ("|你", bool(_ABOUT_HIM.search(sentence)))) if on)
            out[where + flags] += 1
    return dict(out)


# ---- 数字和指标对不上（§336 需求 1）--------------------------------------------------------------------
# 以前只看"这个数在不在所引的数据行里"，不看是哪个指标：静息心率那行的 62 说成"HRV 62"也能过。
# 句子里数前面最近的指标名，要和所引数据行里有这个数的那几行是同一个指标；两边都认得出才查。
_METRICS: tuple[tuple[str, re.Pattern[str], re.Pattern[str]], ...] = (
    ("hrv", re.compile(r"心率变异性|HRV|hrv"), re.compile(r"hrv", re.IGNORECASE)),
    ("resting_hr", re.compile(r"静息心率|心率"), re.compile(r"restingheart|heartrate", re.IGNORECASE)),
    ("sleep", re.compile(r"睡眠|睡了|睡"), re.compile(r"sleep", re.IGNORECASE)),
    ("weight", re.compile(r"体重"), re.compile(r"bodymass|weight", re.IGNORECASE)),
    ("steps", re.compile(r"步数|走了"), re.compile(r"steps", re.IGNORECASE)),
    ("bp", re.compile(r"血压|收缩压|舒张压|高压|低压"), re.compile(r"pressure", re.IGNORECASE)),
    ("body_fat", re.compile(r"体脂"), re.compile(r"bodyfat|body fat", re.IGNORECASE)),
    ("waist", re.compile(r"腰围"), re.compile(r"waist", re.IGNORECASE)),
    ("glucose", re.compile(r"血糖"), re.compile(r"glucose", re.IGNORECASE)),
)


def _metric_before(clause: str, at: int) -> str | None:
    """这一小段里，at 之前最近的指标名。"""
    best, pos = None, -1
    for k, zh, _ in _METRICS:
        for m in zh.finditer(clause[:at]):
            if m.start() > pos or (m.start() == pos and best is not None and len(m.group(0)) > 2):
                best, pos = k, m.start()
    return best


