"""数字自带算式（spec [2026-10-23] §293）：模型写明数是怎么来的，代码只验算。

- 〔算：391+289〕写在算出来的数后面：式子里每个数要在这一轮的出处里出现过（不要求是哪一份），单位和写的数一样，
  算出来等于写的数就算对，登记成一条计算结果、换成〔C编号〕。算出来对不上的不替它改（不知道是式子挂错了还是数写错了，
  11-27 实测把对的蛋白质 25 克"改"成了 444），照原来核对、退回时说清。
- 〔估：按什么估〕写在估计的数后面：依据里的数要对得上；菜单库里的餐品热量、说他本人情况的数不能估。对的换成〔估〕
  （核对时和〔经验〕一样只看热量，明说是估的热量不要出处，§256），依据登记成一条计算结果，在依据与来源里看得到。
- 对不上的去掉标记，照原来的流程核对，并给出说清哪个数、哪一步不对的提示（退回时交给模型）。

只认这两种写法，不猜别的；不调用模型。
"""

from __future__ import annotations

import ast
import operator
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ironm_agent.kb import Entry
from ironm_agent.numbers import conversions, traced, written_numbers

ESTIMATE = "〔估〕"
# 数（可带范围）+ 可有可无的单位（几个字）+ 标记
_NUM = r"(\d+(?:\.\d+)?)"
_CALC = re.compile(_NUM + r"(\s*[^\s\d〔〕，。；、,.!?！？]{0,4}\s*)〔算[：:]([^〔〕\n]{1,80})〕")
_EST = re.compile(r"〔估(?:[：:]([^〔〕\n]{0,80}))?〕")
_LEFT = re.compile(r"〔算[：:][^〔〕\n]{0,80}〕")
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_HIS_FACT = re.compile(
    r"你(?:的|家里?|有|最重|最轻|体重|身高|腰围|体脂|已经练了|练了|之前|以前|上次|平时)|您(?:的|家)"
)
_CLAUSE = re.compile(r"[^，,。；;！？!?\n]*")


@dataclass
class Resolved:
    answer: str
    calcs: dict[str, str] = field(default_factory=dict)  # 新登记的计算结果
    notes: list[str] = field(default_factory=list)  # 对不上的，退回时交给模型
    counts: dict[str, int] = field(default_factory=dict)  # 运行记录只记类别和个数
    failed: list[float] = field(default_factory=list)  # 算式验不过的数：要退回，退回后仍不过就删（§333 需求 11）


def _norm_expr(expr: str) -> str:
    return (expr.replace("×", "*").replace("x", "*").replace("X", "*").replace("＊", "*")
            .replace("÷", "/").replace("／", "/").replace("−", "-").replace("－", "-").replace("–", "-")
            .replace("＋", "+").replace("（", "(").replace("）", ")").replace(" ", ""))  # fmt: skip


def evaluate(expr: str) -> float | None:
    """只算加减乘除和括号；别的写法（单位、文字）算不了返回 None。"""
    text = _norm_expr(expr)
    if not text or not re.fullmatch(r"[\d.+\-*/()]+", text):
        return None
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None

    def run(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return run(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return float(_OPS[type(node.op)](run(node.left), run(node.right)))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -run(node.operand)
        raise ValueError

    try:
        return run(tree)
    except (ValueError, ZeroDivisionError):
        return None


def _known(calcs: Mapping[str, str], entries: Mapping[str, Entry], support: Mapping[str, Sequence[float]],
           question: str) -> list[float]:  # fmt: skip
    """这一轮出现过的数：他的话（含记忆里的数）、档案和计算、查到的结果、资料、健康数据。"""
    return [*written_numbers(question), *(v for c in calcs.values() for v in written_numbers(c)),
            *(v for e in entries.values() for v in written_numbers(e.as_evidence())),
            *(v for vals in support.values() for v in vals)]  # fmt: skip


def _shown(v: float, like: str) -> str:
    """按他写的位数写算出来的数：写的是整数就取整，写了小数就留一位。"""
    return f"{round(v):d}" if "." not in like else f"{round(v, 1):g}"


def _next_id(*maps: Mapping[str, str]) -> str:
    used = [int(k[1:]) for m in maps for k in m if k[1:].isdigit()]
    return f"C{max(used, default=0) + 1}"


def _unit_of_stated(stated: str, unit: str) -> str:
    """写的这个数的单位（千卡、克……）；没写单位是空的。"""
    from ironm_agent.checks import _units

    got = [u for v, u in _units(f"{stated}{unit}") if u]
    return got[0] if got else ""


def _same_unit(term: float, want: str, units: set[tuple[float, str]], rows: Sequence[float]) -> bool:
    """式子里的这个数，这一轮出现时是不是这个单位（出现时没写单位的也算；健康数据行不带单位，也算）。"""
    return any(traced(term, [v]) and (u == want or not u) for v, u in units) or traced(term, list(rows))


def _clause_at(text: str, at: int) -> str:
    """text 里 at 这个位置所在的那一小段（逗号、句号隔开）。"""
    start = max(text.rfind(c, 0, at) for c in "，,。；;！？!?\n") + 1
    ends = [i for c in "，,。；;！？!?\n" if (i := text.find(c, at)) >= 0]
    return text[start : min(ends) if ends else len(text)]


def resolve(answer: str, *, calcs: Mapping[str, str], entries: Mapping[str, Entry],
            support: Mapping[str, Sequence[float]], question: str) -> Resolved:  # fmt: skip
    """把回答里的〔算〕〔估〕验算、换成平常的标记（见文件开头）。没有这两种标记时原样返回。"""
    if "〔算" not in answer and "〔估" not in answer:
        return Resolved(answer)
    from ironm_agent.checks import _energy, _units
    from ironm_agent.protools.chain_menu import mentioned

    known = _known(calcs, entries, support, question)
    units = _units(question).union(*(_units(c) for c in calcs.values()),
                                   *(_units(e.as_evidence()) for e in entries.values()))  # fmt: skip
    rows = [v for vals in support.values() for v in vals]
    out = Resolved(answer)

    def count(kind: str) -> None:
        out.counts[kind] = out.counts.get(kind, 0) + 1

    def calc(m: re.Match[str]) -> str:
        stated, unit, expr = m.group(1), m.group(2), m.group(3).strip()
        terms = written_numbers(expr)
        result = evaluate(expr)
        # 换单位的系数（×2 换成斤）不用是这一轮查到的数（§336 需求 2）
        factors = conversions(_clause_at(answer, m.start()))
        missing = [t for t in terms if not traced(t, known) and not any(abs(t - f) < 1e-9 for f in factors)]
        if result is None or not terms:
            count("算式看不懂")
            out.notes.append(f"「{stated}{unit.strip()}」后面的〔算：{expr}〕不是只有数和加减乘除的式子：只写数和 + − × ÷")
            return stated + unit
        if missing:
            count("算式缺数")
            out.failed.append(float(stated))
            out.notes.append(f"「{stated}{unit.strip()}」的式子里 {'、'.join(f'{x:g}' for x in missing)} 这一轮没查到："
                             "先用工具查到再算，查不到就不写这个数")  # fmt: skip
            return stated + unit
        want = _unit_of_stated(stated, unit)
        # 换单位的式子（70×2 换成斤）：式子里的数本来就是另一个单位，不查同单位（§336 需求 2）
        if want and not factors and (odd := [t for t in terms if not _same_unit(t, want, units, rows)]):
            # 式子里的数这一轮是别的单位（算蛋白质的式子里放了千卡）：多半挂错了式子，不认
            count("算式单位不对")
            out.failed.append(float(stated))
            out.notes.append(f"「{stated}{unit.strip()}」的式子里 {'、'.join(f'{x:g}' for x in odd)} 在这一轮不是{want}："
                             "式子只用和这个数同一种单位的数")  # fmt: skip
            return stated + unit
        value = float(stated)
        if abs(value - result) > max(0.5, abs(result) * 0.005):
            # 式子和写的数对不上：不知道是式子挂错了还是数写错了，代码不替它改，照原来核对、退回时说清
            count("算出来对不上")
            out.failed.append(float(stated))
            out.notes.append(f"「{stated}{unit.strip()}」后面的式子 {expr} 算出来是 {_shown(result, stated)}，和写的不一样："
                             "核对一下是数写错了还是式子挂错了")  # fmt: skip
            return stated + unit
        shown = stated
        count("算对")
        cid = _next_id(calcs, out.calcs)
        out.calcs[cid] = f"计算：{expr} = {_shown(result, stated)}（式子里的数都是这一轮查到、算出或他说的）"
        return f"{shown}{unit}〔{cid}〕"

    text = _CALC.sub(calc, answer)

    def estimate(m: re.Match[str]) -> str:
        basis = (m.group(1) or "").strip()
        clause = _clause_at(text, m.start())
        about_him = bool(_HIS_FACT.search(clause))
        menu_kcal = bool(_energy(clause)) and bool(mentioned(clause))
        bad = [x for x in written_numbers(basis) if not traced(x, known)]
        if about_him or menu_kcal or bad:
            count("估不该用" if (about_him or menu_kcal) else "估的依据对不上")
            why = ("他本人情况的数不能估，要照档案、数据或他说的写" if about_him
                   else "菜单库里的餐品热量不能估，用 chain_menu 查" if menu_kcal
                   else f"估计的依据里 {'、'.join(f'{x:g}' for x in bad)} 这一轮没有")  # fmt: skip
            out.notes.append(f"「{clause.strip()[:24]}」：{why}")
            return ""
        count("估")
        if not basis:
            return ESTIMATE
        cid = _next_id(calcs, out.calcs)
        out.calcs[cid] = f"估计的依据：{basis}"
        return ESTIMATE + f"〔{cid}〕"

    text = _EST.sub(estimate, text)
    left = _LEFT.findall(text)  # 没跟在数后面的〔算〕：认不出是哪个数的，去掉，照原来核对
    if left:
        count("算式没跟着数")
        out.notes.append("〔算：……〕要紧跟在算出来的那个数（和单位）后面，如「一共 680 千卡〔算：391+289〕」")
        text = _LEFT.sub("", text)
    out.answer = text
    return out
