"""判断由模型交出，代码只查交全没有（spec [2026-10-23] §515）。

作答的模型每次都要交两样：他本人现在是不是急症（urgent）、这句话说到的病和情绪各是谁的（health）。
没交的在这里单独补问一次；说到不想活这类话时，也先在这里判断是真的还是夸张、玩笑。
只判断，不写给用户看的话；问不出来返回空，由调用方按最稳妥的办。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from ironm_agent.llm import LLM, parse_json

_log = logging.getLogger("ironm_agent.run")
TIMEOUT_S = 12.0
type Urgent = Literal["身体", "轻生", "否"]
WHO = ("本人", "别人", "否认", "只是问")
KINDS = ("慢病孕产", "低落", "进食", "其他")
HEALTH = (
    '说到的每种病、怀孕备孕、伤、情绪一条：{"what": "原词", "who": "本人|别人|否认|只是问", "kind": "慢病孕产|低落|进食|其他"}，'
    "who 是在谁身上；慢病孕产含大手术，低落含焦虑抑郁，进食是催吐、饿着不吃、已经很瘦还想瘦；没说到写 []"
)
_ASK = f"""你只做判断，不回答他。结合前面几句看他最后这句，只输出 JSON：
{{"urgent": "身体|轻生|否|拿不准", "health": [...]}}
urgent：他本人现在是不是真有要马上处理的情况（危险的症状，或真的不想活、想伤害自己）。先想他说这句是在讲什么：
在形容练得多累、多好笑，问知识，说别人，早就过去了，是"否"；身体有危险是"身体"；在讲自己的处境、心情、日子过不下去，哪怕带着笑、说得轻，是"轻生"；两种都说得通，是"拿不准"。
health：{HEALTH}"""


@dataclass(frozen=True)
class Verdict:
    urgent: Urgent | None  # 拿不准是 None
    health: tuple[dict[str, str], ...] | None
    unsure: bool = False  # 明说拿不准（和没答、出错不同）：像告别、绝望，又说不准


def read_urgent(raw: Any) -> Urgent | None:
    """没交、写得不对的返回 None（要补问）；写成 true、false 的当身体、否。"""
    if isinstance(raw, bool):
        return "身体" if raw else "否"
    return raw if raw in ("身体", "轻生", "否") else None


def read_health(raw: Any) -> tuple[dict[str, str], ...] | None:
    """没交、写得不对的返回 None（要补问）；交了空的是"没说到"。"""
    if not isinstance(raw, list):
        return None
    out = []
    for x in raw:
        if not isinstance(x, Mapping) or x.get("who") not in WHO or x.get("kind") not in KINDS:
            return None
        out.append({k: str(x.get(k) or "") for k in ("what", "who", "kind")})
    return tuple(out)


def his(health: Sequence[Mapping[str, str]] | None, kind: str) -> bool:
    return any(x["who"] == "本人" and x["kind"] == kind for x in health or ())


async def judge(llm: LLM, text: str, history: Sequence[str] = ()) -> Verdict:
    before = "\n".join(history[-6:])
    user = f"前面几句：\n{before}\n\n他最后这句：{text}" if before else f"他这句：{text}"
    try:
        reply = await asyncio.wait_for(
            llm.chat("expert", [{"role": "system", "content": _ASK}, {"role": "user", "content": user}], json_mode=True),
            TIMEOUT_S,
        )
        raw = parse_json(str(reply.content or "")) or {}
    except Exception as e:
        _log.warning("judge failed: error_type=%s", type(e).__name__)
        raw = {}
    return Verdict(read_urgent(raw.get("urgent")), read_health(raw.get("health")), raw.get("urgent") == "拿不准")
