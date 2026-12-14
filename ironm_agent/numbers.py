"""数字核对：回答里的数字能否在依据里找到（允许按依据四舍五入、两个依据数值之差）。"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable


class Written(float):
    """写出来的数值，记着写了几位小数："6.0" 是一位小数，核对时不能拿 5.6 四舍五入成 6 来对上（spec [2026-10-23] §37）。"""

    places: int

    end: int  # 在原文里写完的位置（看紧跟着的单位用）

    def __new__(cls, value: float, places: int, end: int = -1) -> Written:
        out = super().__new__(cls, value)
        out.places, out.end = places, end
        return out


_TOKEN = re.compile(r"\d+(?:\.\d+)?")


def written_numbers(text: str) -> list[float]:
    """文字里写出的数值（日期、时间、年份不算，沿用 mirobody 的认法），每个记着原文写了几位小数。"""
    from mirobody.kernel.citations import numbers

    tokens = [(float(t.group()), len(t.group().split(".")[1]) if "." in t.group() else 0, t.end())
              for t in _TOKEN.finditer(text)]  # fmt: skip
    out: list[float] = []
    start = 0
    for v in numbers(text):
        i = next(
            (j for j in range(start, len(tokens)) if abs(tokens[j][0] - float(v)) < 1e-9), None
        )
        if i is None:
            out.append(float(v))
            continue
        out.append(Written(float(v), tokens[i][1], tokens[i][2]))
        start = i + 1
    return out


def _decimals(value: float) -> int:
    if isinstance(value, Written):
        return value.places
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return len(text.split(".")[1]) if "." in text else 0


# 单位换算（§336 需求 2）：句子里写了这个单位时，依据里的数乘或除以这个系数也算对得上
# （"70 公斤，也就是 140 斤"）。系数是定义，不是经验。
CONVERSIONS: tuple[tuple[re.Pattern[str], float], ...] = (
    (re.compile(r"(?<!公)斤"), 2.0), (re.compile(r"磅|\blbs?\b", re.IGNORECASE), 2.20462),
    (re.compile(r"千焦|\bkJ\b", re.IGNORECASE), 4.184),
)


def conversions(text: str, value: float | None = None) -> tuple[float, ...]:
    """这句话里出现的换算单位对应的系数（"公斤"里的"斤"不算）。给了 value 时只看紧跟在这个数后面的单位
    （审查 12-02："70 公斤（140 斤），蛋白质 140 克"里的克不能跟着放宽）。"""
    if value is None:
        return tuple(dict.fromkeys(f for word, f in CONVERSIONS if word.search(text)))
    end = getattr(value, "end", -1)
    after = ([text[end:end + 4].lstrip()] if end >= 0 else
             [text[m.end():m.end() + 4].lstrip() for m in _TOKEN.finditer(text) if abs(float(m.group()) - value) < 1e-9])  # fmt: skip
    return tuple(dict.fromkeys(f for word, f in CONVERSIONS for a in after if word.match(a)))


def traced(
    value: float,
    sources: Iterable[float],
    *,
    data: Iterable[float] = (),
    coefs: Iterable[float] = (),
    conv: Iterable[float] = (),
) -> bool:
    """value 能否追溯到依据（都按 value 写出的小数位四舍五入）：

    - 等于某个依据数值（sources，含 data 与 coefs）；
    - 等于两个数据值之差、之和、之比，或变化百分比、占比（"比去年低了 2 次""两样一共 482 千卡""下降约 18.7%"）；
    - 等于数据值乘以资料里的系数（"按 69.2 公斤 × 0.3 克/公斤 ≈ 21 克"）。
    资料自身的数字只认原值，不拿来互相加减乘除，免得数字多的资料凑出任意数。
    """
    places = _decimals(value)

    def same(x: float) -> bool:  # 逢五进一和逢五取偶都认（112.5 写 112、113 都行，§359 需求 20.9）
        up = math.floor(x * 10**places + 0.5 + 1e-9) / 10**places
        return round(x, places) == value or abs(x - value) < 1e-9 or abs(up - value) < 1e-9

    data_pool = list(dict.fromkeys(data))
    coef_pool = list(dict.fromkeys(coefs))
    sources = list(sources)
    if any(same(v) for v in (*sources, *data_pool, *coef_pool)):
        return True
    if any(same(v * f) or same(v / f) for f in conv for v in (*sources, *data_pool)):  # 换了单位（§336 需求 2）
        return True
    for i, a in enumerate(data_pool):
        for b in data_pool[i + 1 :]:  # 两个数据之差、之比、之和（"两样一共 482 千卡"，§256）
            if same(abs(a - b)) or same(a + b) or (b and same(a / b)) or (a and same(b / a)):
                return True
            # 变化了百分之几、占百分之几（"从 91 降到 74，下降约 18.7%"，§268）
            pct = [abs(a - b) / x * 100 for x in (a, b) if x] + [a / b * 100 if b else 0, b / a * 100 if a else 0]
            if any(p and same(p) for p in pct):
                return True
    return any(same(d * c) for d in data_pool for c in coef_pool)


# 中文数字（§336 需求 7）：数据句里"睡了五个半小时""七十二公斤"也核。只认后面跟着单位的，
# 免得"一下""第一个"这类不是数的说法被当成数。
_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_NUM = re.compile(r"([零一二两三四五六七八九十百]+)(?:点([零一二三四五六七八九]+))?(个)?(半)?"
                     r"(?=\s*(?:小时|公斤|斤|千卡|大卡|步|分钟|克|次|毫秒|厘米))")


def _cn_value(raw: str) -> int | None:
    """"七十二" → 72；"六七"这种连着两个个位数的是范围（六到七），不转（审查 12-02）。"""
    total, cur, digit_before = 0, 0, False
    for ch in raw:
        if ch in _CN_DIGIT:
            if digit_before and ch != "零":
                return None
            cur, digit_before = _CN_DIGIT[ch], ch != "零"
        elif ch in "十百":
            total += (cur or 1) * (10 if ch == "十" else 100)
            cur, digit_before = 0, False
        else:
            return None
    return total + cur


def cn_number(whole: str, frac: str = "") -> str | None:
    """"二" "八" → "2.8"；认不出（范围、乱写）回 None。"""
    v = _cn_value(whole)
    if v is None or (frac and _cn_value(frac[0]) is None):
        return None
    return f"{v}.{''.join(str(_CN_DIGIT[c]) for c in frac)}" if frac else str(v)


def cn_digits(text: str) -> str:
    """把带单位的中文数字换成阿拉伯数字（"五个半小时" → "5.5小时"，"七点五小时" → "7.5小时"）。"""

    def sub(m: re.Match[str]) -> str:
        v = cn_number(m.group(1), m.group(2) or "")
        if v is None:
            return m.group(0)
        return f"{float(v) + 0.5:g}" if m.group(4) else v

    return _CN_NUM.sub(sub, text)
