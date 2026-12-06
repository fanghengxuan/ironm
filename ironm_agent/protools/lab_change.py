"""两次化验的变化和正常波动比（spec [2026-10-23] §271 需求 2）。

变化多少、两次测量的参考变化量（RCV）由代码算，是不是真变了、为什么变由作答的模型判断。
RCV 按小变异的对数近似：每次的总波动 CV = √(CVI² + CVA²)，双侧 95% RCV = 1.96 × √(CV前² + CV后²)
（两次同一方法时等于 √2 × 1.96 × √(CVI² + CVA²)，Fraser 的写法）；观测变化用 ln(后/前)。
波动参数先用他给的规程、报告里写的；没给个体内波动时，常见指标按名字查内置表 lab_variation.yaml
（发表文献里的个体内生物学变异），检测误差没给时按 0.5 × 个体内波动（Fraser 期望分析性能的经验假设）。
表里没有的只说变了多少。
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from pydantic import Field

from ironm_agent.common import ContractModel
from ironm_agent.protools.result import Finding, Result
from ironm_agent.yamlfile import load_yaml

Z95 = 1.96
CVA_SHARE = 0.5  # 检测误差没给时按 0.5 × 个体内波动（Fraser 期望分析性能）
VARIATION_PATH = Path(__file__).resolve().parent.parent / "lab_variation.yaml"
SOURCE = "参考变化量 RCV = 1.96 × √(CV前² + CV后²)，CV = √(个体内波动² + 检测误差²)（Fraser，Biological Variation 的 RCV）"
NO_SOURCE_ROLE = "参考变化量只说变化幅度，不单独决定来源：采样条件、检测方法、用药、病程有证据的照证据判。"
ASSUMED_CVA = "检测误差没给，按 0.5 × 个体内波动算（Fraser 期望分析性能的经验假设）；化验单或实验室印了检测误差的照那个"


class _Item(ContractModel):
    name: str
    aliases: tuple[str, ...] = Field(min_length=1)
    exclude: tuple[str, ...] = ()
    cv_i: float = Field(gt=0, lt=100)
    ci: str
    source: str
    where: str
    checked: str


class _File(ContractModel):
    version: str
    sources: dict[str, str]
    items: dict[str, _Item]


@dataclass(frozen=True)
class Variation:
    """内置表里的一项：认出来的指标和它的个体内生物学变异。"""

    key: str
    name: str
    cv_i: float
    ci: str
    source: str  # 文献、表格位置、查询日期


# 认名字（和 body_risks 一样看化验单上印的名字或标准名、不分大小写、先排除再认）
_CJK = "一-鿿"
_PIECES = re.compile(r"[()\[\]【】/,、:;]+")
_SEPS = re.compile(r"[\s\-_()\[\]【】/,、:;]+")
_RATIO = re.compile(r"比值|比率|清除率|ratio|clearance")  # 表里都是单项：两项的比值、清除率一律不认（审查 12-02）
_CJK_SPACE = re.compile(rf" (?=[{_CJK}])|(?<=[{_CJK}]) ")


def _norm(text: str) -> str:
    """全角转半角、小写，空格横线下划线括号斜杠都当一个空格，挨着汉字的空格去掉。"""
    t = _SEPS.sub(" ", unicodedata.normalize("NFKC", text).lower()).strip()
    return _CJK_SPACE.sub("", t)


def _word(alias: str) -> re.Pattern[str]:
    """写法里的空格可有可无（ldl c 认 LDL-C、LDLC）；英文开头结尾要整词。"""
    a = _norm(alias)
    body = " ?".join(re.escape(x) for x in a.split(" "))
    left = r"(?<![a-z0-9])" if re.match(r"[a-z0-9]", a) else ""
    right = r"(?![a-z0-9])" if re.search(r"[a-z0-9]$", a) else ""
    return re.compile(left + body + right)


@dataclass(frozen=True)
class _Rule:
    key: str
    exact: frozenset[str]
    words: tuple[re.Pattern[str], ...]
    exclude: tuple[re.Pattern[str], ...]

    def named(self, text: str) -> bool:
        n = _norm(text)
        if not n or _RATIO.search(n) or any(x.search(n) for x in self.exclude):
            return False
        pieces = {n, *(_norm(p) for p in _PIECES.split(unicodedata.normalize("NFKC", text).lower()))}
        return bool(self.exact & pieces) or any(x.search(n) for x in self.words)


@dataclass(frozen=True)
class VariationTable:
    items: dict[str, Variation]
    rules: tuple[_Rule, ...]

    def matches(self, name: str) -> list[str]:
        got = [r.key for r in self.rules if r.named(name)]
        parts = [p for p in re.split(r"[/／]", re.sub(r"\[[^\]]*\]", "", name)) if p.strip()]
        # shortcut: 只查带汉字的名字（LOINC 英文长名里的斜杠是单位或本来就是这一项），英文缩写的比值如 BUN/Cr 认不出
        if len(parts) > 1 and re.search(f"[{_CJK}]", name) and any([r.key for r in self.rules if r.named(p)] != got for p in parts):
            return []  # "尿素氮/肌酐"这种两项的比值：每段都得是同一项（"ALT/GPT"）才认
        return got

    def lookup(self, name: str) -> Variation | None:
        """按化验单上的名字或标准名找；认不出或同时像两项（如 ALT/AST）时不给。"""
        got = self.matches(name)
        return self.items[got[0]] if len(got) == 1 else None


@cache
def variation_table(path: Path = VARIATION_PATH) -> VariationTable:
    data = _File.model_validate(load_yaml(path), strict=False)
    items: dict[str, Variation] = {}
    rules: list[_Rule] = []
    for key, x in data.items.items():
        if x.source not in data.sources:
            raise ValueError(f"{key} 的出处 {x.source} 不在 sources 里")
        cite = f"{data.sources[x.source]}，{x.where}；{x.checked} 查"
        items[key] = Variation(key, x.name, x.cv_i, x.ci, cite)
        exact = frozenset(_norm(a[1:]) for a in x.aliases if a.startswith("="))
        words = tuple(_word(a) for a in x.aliases if not a.startswith("="))
        rules.append(_Rule(key, exact, words, tuple(_word(a) for a in x.exclude)))
    return VariationTable(items, tuple(rules))


def _pct(x: float) -> str:
    return f"{x:+.1f}%"


def lab_change(
    name: str,
    before: float | None,
    after: float | None,
    *,
    cv_i: float | None = None,
    cv_a: float | None = None,
    cv_a_before: float | None = None,
    cv_a_after: float | None = None,
    rcv: float | None = None,
) -> Result:
    if before is None or after is None or before <= 0 or after <= 0:
        return Result.note("要两次读数（都大于 0）才能算变化：before 写上次，after 写这次。")
    what = name.strip() or "这项"
    change = (after - before) / before * 100
    log = math.log(after / before) * 100
    data = f"{what} 上次 {before:g}，这次 {after:g}"
    moved = f"{what}从 {before:g} 到 {after:g}，变了 {_pct(change)}（按对数算 {_pct(log)}）"
    how = "变化 = (这次 − 上次) ÷ 上次；对数变化 = ln(这次 ÷ 上次)"
    source = SOURCE
    known = variation_table().lookup(name) if rcv is None and cv_i is None else None
    ci = cv_i if cv_i is not None else known.cv_i if known is not None else None
    if rcv is None and ci is not None:
        a0 = cv_a_before if cv_a_before is not None else cv_a
        a1 = cv_a_after if cv_a_after is not None else cv_a
        assumed = a0 is None or a1 is None
        a0 = a0 if a0 is not None else CVA_SHARE * ci
        a1 = a1 if a1 is not None else CVA_SHARE * ci
        if min(ci, a0, a1) < 0:
            return Result.note("波动参数是百分数，不能是负的。")
        rcv = Z95 * math.sqrt(ci**2 + a0**2 + ci**2 + a1**2)
        same = "两次同一方法" if a0 == a1 else f"两次方法不同，检测误差各 {a0:g}% 和 {a1:g}%"
        whose = f"（内置的{known.name}）" if known is not None else ""
        how += f"；参考变化量按个体内波动 {ci:g}%{whose}、检测误差 {a0:g}%/{a1:g}% 算（{same}）"
        if known is not None:
            source += f"；{known.name}的个体内波动 {known.cv_i:g}%（95% 置信区间 {known.ci}）出自 {known.source}"
        if assumed:
            how += f"；{ASSUMED_CVA}"
    elif rcv is not None:
        how += "；参考变化量用他给的规程或报告里写好的数"
    if rcv is None or rcv <= 0:
        return Result(
            findings=(Finding("化验变化", moved, how, data),),
            notes=(f"没有这项的波动参数（个体内波动、检测误差或参考变化量），内置的常见指标里也没有「{what}」，"
                   "不能判断是不是正常波动：看他给的规程、报告里有没有；没有就只说变了多少。",),
        )  # fmt: skip
    inside = abs(log) <= rcv
    edge = abs(abs(log) - rcv) < 1.0
    verdict = (
        "没超过，在正常波动内（测量误差和个体正常波动以内）" if inside
        else "超过了，超出正常波动（不只是测量误差和个体波动）"
    ) + ("（离界限不到 1 个百分点，说不准）" if edge else "")  # fmt: skip
    text = f"{moved}；两次测量的参考变化量 ±{rcv:.1f}%，{verdict}"
    return Result(findings=(Finding("化验变化和正常波动比", text, how, data, source),), notes=(NO_SOURCE_ROLE,))
