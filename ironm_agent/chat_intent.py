"""按钮带来的对话意图（spec [2026-10-23] §342）：网页上"让 IronM 按现在的器械调""让 IronM 排一份"这类按钮，
发问题前先告诉这里"这一轮是要改或排计划"，紧接着的那一轮取走。

mirobody 的 /api/chat 拒收多余字段、vendor 不改，所以意图不跟问题一起走，单独记一下。只记在进程里：
只管紧接着的一轮，过 TTL 秒没发就作废；服务重启丢了也只是少一次提醒，不影响回答。不读写存储。
"""

from __future__ import annotations

import time
from typing import Literal

type Intent = Literal["plan"]
INTENTS: frozenset[str] = frozenset({"plan"})
TTL = 120.0  # 点了按钮到问题发出去，正常一两秒；留足网慢、要先建会话的时间

_pending: dict[str, tuple[Intent, float]] = {}


def put(user_id: str, kind: Intent, now: float | None = None) -> None:
    t = time.monotonic() if now is None else now
    for k in [k for k, (_, at) in _pending.items() if t - at > TTL]:  # 顺手清掉过期的，不会越攒越多
        del _pending[k]
    _pending[user_id] = (kind, t)


def take(user_id: str, now: float | None = None) -> Intent | None:
    """取走这个人刚点按钮带来的意图（取一次就没了）；过期的、没有的返回 None。"""
    got = _pending.pop(user_id, None)
    if got is None:
        return None
    kind, at = got
    t = time.monotonic() if now is None else now
    return kind if t - at <= TTL else None
