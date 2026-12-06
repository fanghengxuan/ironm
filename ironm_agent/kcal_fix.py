"""热量对不上由代码去查（spec [2026-10-23] §291 需求 3）：核对前，句子里的热量哪都找不到、又说到了连锁店菜单库里的
餐品时，按菜单库算这几样的官方合计——对得上就登记成出处标上，对不上（差得不多、这句只有一个热量数）就换成算出来的数。

认不出餐品、差得太多（多半有没认出的那几样）、说的是还能吃多少这类的不动，照旧走核对、退回模型。不调用模型。
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from ironm_agent.checks import _SENTENCE, ANY_REF, _energy
from ironm_agent.kb import Entry
from ironm_agent.numbers import traced, written_numbers

NEAR = 0.35  # 差 35% 以内才替换：差得更多多半是有几样没认出来，不能用少算的数顶掉
# 说的不是这几样吃的东西本身（还能吃多少、目标、消耗、一天一共）：不动
_NOT_FOOD = re.compile(r"还能吃|还剩|剩下|目标|缺口|消耗|一天|每天|今天一共|今天总共|本周|这周|上限|下限")


def _next_id(calcs: Mapping[str, str]) -> str:
    used = [int(k[1:]) for k in calcs if k[1:].isdigit()]
    return f"C{max(used, default=0) + 1}"


def _cite(sentence: str, cid: str) -> str:
    """出处标在句末标点前（已有的标记后面）。"""
    body = sentence.rstrip("\n")
    m = re.search(r"((?:〔[^〔〕]{1,12}〕)*)([。！？；]?)((?:〔[^〔〕]{1,12}〕)*)$", body)
    if not m:
        return sentence
    head = body[: m.start()]
    marks = m.group(1) + m.group(3)
    return head + marks + f"〔{cid}〕" + m.group(2) + sentence[len(body):]


def fix_kcal(
    answer: str, *, calcs: Mapping[str, str], entries: Mapping[str, Entry], question: str
) -> tuple[str, dict[str, str], int]:
    """返回 (改后的回答, 新登记的出处, 改了几句)。"""
    from ironm_agent.protools.chain_menu import mentioned, names_of, total_kcal

    own = written_numbers(question)
    known = own + [v for c in calcs.values() for v in written_numbers(c)]
    known += [v for e in entries.values() for v in written_numbers(e.as_evidence())]
    added: dict[str, str] = {}
    changed = 0
    out: list[str] = []
    for sentence in _SENTENCE.findall(answer):
        kcal = _energy(sentence)
        loose = [v for v in kcal if not traced(v, known)]
        if not loose or "<" in sentence or _NOT_FOOD.search(sentence):
            out.append(sentence)
            continue
        picked = mentioned(sentence)
        total = total_kcal(picked) if picked else 0
        if total <= 0:
            out.append(sentence)
            continue
        new = sentence
        each = [float(round(it.sizes[i].kcal) * n) for it, i, n in picked]  # 每一样自己的官方数
        if all(traced(v, [float(total), *each]) for v in loose):
            pass  # 他写的就是这几样各自的数和合计：登记成出处就行
        elif len(loose) == 1 and len(kcal) == 1 and abs(loose[0] - total) <= NEAR * total:
            # 只有这一个热量数、和算出来的差得不多：换成菜单算的数（差 3% 以内的约数也换，核对按原数比）
            num = re.compile(rf"(?<![\d.]){re.escape(f'{loose[0]:g}')}(?=\s*(?:千卡|大卡|kcal|卡路里))", re.I)
            if not num.search(ANY_REF.sub("", new)):
                out.append(sentence)
                continue
            new = num.sub(str(total), new, count=1)
        else:
            out.append(sentence)
            continue
        cid = _next_id({**calcs, **added})
        from ironm_agent.chains import food_name

        parts = "；".join(f"{food_name(it, i)}{f' × {n}' if n > 1 else ''} {round(it.sizes[i].kcal) * n} 千卡"
                          for it, i, n in picked)  # fmt: skip
        added[cid] = f"查连锁店菜单：{parts}；合计 {total} 千卡（{names_of(picked)}，各样的官方数相加）"
        out.append(_cite(new, cid))  # 经验句照旧是经验句（别的数不核对），热量这下有了出处
        changed += 1
    return "".join(out), added, changed
