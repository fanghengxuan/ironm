"""估的近况还在不在（§457）：按类别的持续时间分布、后来的话当证据、按答错的代价选怎么答。

模型只判断语言（哪一类、说的长短、后来的话像结束了还是像还在），这里只做算术。
持续时间用对数正态分布（生存分析里最常用的一种）；后来的话按似然比更新（贝叶斯）；
"照它答 / 拿不准 / 按平时"两条线由代价算（临床决策的两阈值法，Pauker & Kassirer 1980）。
"""

from __future__ import annotations

import contextlib
import math
from datetime import date

from ironm_agent.memory_store import Item, happened

# 类别 → (10%, 50%, 90%) 天：从他说的那天算起再过多少天结束。gpt-6.3 问三次一致（12-21，按普通成年人一般情况）；
# 生病按文献改（§464）：运动员呼吸道疾病症状平均 7.1 天（10.1136/bjsports-2021-104719），
# 恢复完整训练中位 8 天、四分位 6–11（10.1136/bjsports-2025-111446）
PRIORS: dict[str, tuple[float, float, float]] = {
    "illness": (4, 7, 14),  # 生病：感冒、发烧、肠胃炎
    "minor_injury": (2, 6, 21),  # 小伤、酸痛
    "facility": (1, 7, 30),  # 场地设施暂时用不了：装修、维修
    "travel": (1, 4, 14),  # 出差、旅行
    "waiting": (1, 3, 10),  # 等东西到：快递、器械
    "busy": (1, 5, 14),  # 忙一阵：加班、考试、搬家
    "family": (1, 4, 14),  # 家里有事：孩子生病、照顾家人
    "other": (1, 4, 14),
}
SPAN = {"few": 0.7, "while": 1.5, "none": 1.0}  # 这几天 / 这阵子、先…… / 没说：中位数乘几
HIGH = frozenset({"illness", "minor_injury"})  # 当成好了、其实没好，代价大
SIGN = {"ended": 0.25, "ongoing": 4.0}  # 后来的话像是结束了 / 像是还在：似然比
ASK, USE_WRONG = 0.35, 1.0  # 问一句的代价；当成还在、其实结束了的代价
ASK_AGAIN = 7  # 问过几天内不再问（§464）
REVERT_WRONG = {True: 4.0, False: 1.0}  # 当成结束、其实还在的代价：生病受伤 / 别的
_Z90, _Z98 = 1.2816, 2.0537


def _mu_sigma(kind: str, span: str) -> tuple[float, float]:
    p10, p50, p90 = PRIORS.get(kind, PRIORS["other"])
    return math.log(p50 * SPAN.get(span, 1.0)), (math.log(p90) - math.log(p10)) / (2 * _Z90)


def survive(kind: str, span: str, days: float) -> float:
    """说了以后过 days 天还在的可能性（只按先验）。"""
    if days <= 0:
        return 1.0
    mu, sigma = _mu_sigma(kind, span)
    return 0.5 * math.erfc((math.log(days) - mu) / (sigma * math.sqrt(2)))


def horizon(kind: str, span: str) -> int:
    """先验下只剩 2% 还在的天数：过了这天当作过期（到期日、整理记忆给不给模型看都按这个）。"""
    mu, sigma = _mu_sigma(kind, span)
    return math.ceil(math.exp(mu + _Z98 * sigma))


def kind_of(x: Item) -> str:
    """持续时间类别：近况看模型写的 kind；会好转的伤病按小伤算（§462，伤病的 kind 字段是扭伤、术后这类）。"""
    if x.category == "injury":
        return "minor_injury" if x.data.get("recovers") is True else ""
    return str(x.data.get("kind"))


def began(x: Item) -> date:
    """从哪天算：补说的以前开始的照写，被证据改写过的沿用最早那天。"""
    try:
        return date.fromisoformat(str(x.data.get("began") or "")[:10])
    except ValueError:
        return happened(x) or x.created.astimezone().date()


def _last_seen(x: Item) -> tuple[date, float]:
    """最近一次有消息是哪天、那天还在的可能性：明说还没结束的那天（confirm 会改 updated）算 1，
    后来的话算出来的写在 seen_on、seen_p（§464）；都没有就是说的那天。"""
    seen = [(began(x), 1.0)]
    if (day := x.updated.astimezone().date()) > x.created.astimezone().date():
        seen.append((day, 1.0))
    with contextlib.suppress(ValueError):
        seen.append((date.fromisoformat(str(x.data.get("seen_on") or "")[:10]), float(x.data.get("seen_p") or 0.0)))
    return max(reversed(seen), key=lambda d: d[0])  # 同一天的以后来的话为准


def still(x: Item, today: date) -> float:
    """今天还在的可能性：最近一次有消息那天的可能性，再按这类事的持续时间往后降。"""
    kind, span = kind_of(x), str(x.data.get("span") or "none")
    start, (day, p) = began(x), _last_seen(x)
    if today <= day:
        return p
    return p * survive(kind, span, (today - start).days) / max(survive(kind, span, (day - start).days), 1e-9)


def hint(x: Item, sign: str, today: date) -> dict[str, object]:
    """后来的话像是结束了 / 像是还在：按似然比改今天的可能性（贝叶斯），记成今天的，以后从今天往后降。"""
    p = min(max(still(x, today), 1e-6), 1 - 1e-6)
    odds = p / (1 - p) * SIGN[sign]
    return {"began": began(x).isoformat(), "seen_on": today.isoformat(), "seen_p": odds / (1 + odds)}


def asked_lately(x: Item, today: date) -> bool:
    """这几天刚问过他这件事现在怎么样（§464）。"""
    with contextlib.suppress(ValueError):
        return 0 <= (today - date.fromisoformat(str(x.data.get("asked") or "")[:10])).days < ASK_AGAIN
    return False


def band(kind: str, p: float) -> str:
    """still 照它答 / unsure 拿不准 / over 按平时。两条线：照它答比问一句划算、按平时比问一句划算。"""
    if p >= 1 - ASK / USE_WRONG:
        return "still"
    return "unsure" if p >= ASK / REVERT_WRONG[kind in HIGH] else "over"


def unsure_since(x: Item, today: date) -> int:
    """进入"拿不准"几天了（只在刚进入的几天问，不天天追问）。"""
    kind, start = kind_of(x), began(x)
    for n in range(0, (today - start).days + 1):
        day = date.fromordinal(start.toordinal() + n)
        if band(kind, still(x, day)) != "still":
            return (today - day).days
    return 0


if __name__ == "__main__":
    assert survive("illness", "none", 7) == 0.5 and survive("illness", "none", 0) == 1.0
    assert survive("illness", "few", 7) < 0.5 < survive("illness", "while", 7)
    assert band("illness", 0.2) == "unsure" and band("facility", 0.2) == "over" and band("travel", 0.9) == "still"
    assert horizon("illness", "none") > 10
    print("ok", {k: horizon(k, "none") for k in PRIORS})
