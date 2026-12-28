"""他说了新情况之后，核对以前记的还成不成立（spec §487 需求 1）。

记新的和查旧的分开：整理完这一轮的记忆，再让模型逐条看还在用的长期记忆——还成立、像是结束了、拿不准。
后两种只在那条上记一笔（doubt），不删、不标已好；作答时单独列成"可能过时的"，写明怎么答。
他之后又说到这条（确认、更新、好了），那条的更新日期比这一笔晚，这一笔就不算数了。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ironm_agent import durations
from ironm_agent.llm import LLM, ModelUnavailable, parse_json
from ironm_agent.memory_extract import norm
from ironm_agent.memory_store import CATEGORIES, Change, Item, absolute, now
from ironm_agent.memory_view import in_effect, keeps_safe

_log = logging.getLogger("ironm_agent.run")

LASTING = ("injury", "special", "level", "equipment", "schedule", "diet", "preference", "goal")
SAID, ENDED, UNSURE, HOLDS = "said", "ended", "unsure", "holds"
QUOTE_MAX = 60

_PROMPT = """你替健身管家核对旧记忆。用户刚说了新情况，但很少会明说"以前那条作废"。逐条判断以前记的现在还成不成立。

每条只选一种：
- holds：还成立。他的话跟它无关，或说不出哪里对不上，都选这个。多数条目应该是 holds。
- said：他这句话直接说了这一条已经好了、结束了、不再这样（以前"右脚踝扭伤"，现在"我脚好了，能练腿了吗""脚踝没事了"；以前"在吃肌酸"，现在"肌酸停了"）。说法不用一样，看得出说的就是这一处、这件事就算；他只记着一处伤，说"伤好了"就是那一处。
- ended：他没直说，但这句话说的情况，只有这条已经不成立才说得通（以前"左膝蹲深会疼"，现在"昨天深蹲 100 公斤蹲到底，一点感觉都没有"；以前"只能晚上练"，现在"退休了，整天在家"）。
- unsure：他这句话让这条变得可疑，但说不准（以前"腰疼不能硬拉"，现在"昨天搬了一天家"）。

注意：
- 同一个部位、同一件事才算对得上：说的是右肩，不影响左膝；说的是别人，不影响他。
- 硬撑着做、做完疼了、吃了止痛药才做的，不算好了：holds。
- 他只是想做、问能不能做、打算做，不算新情况：holds。
- 好多了、快好了、还有点疼、希望快点好、问好没好，都不是 said：没好全就选 holds，说不准选 unsure。分不清是已经好了还是在假设（"腰好了是不是就能硬拉"），选 unsure。

只输出 JSON，每条都要写：{"m1": ["holds"], "m2": ["ended", "他这句话里一字不差的一段"]}。said、ended、unsure 要带那一段原话。"""


@dataclass(frozen=True)
class Doubt:
    kind: str  # ended / unsure
    said: str  # 他后来说的原话
    day: date


def doubt_of(x: Item) -> Doubt | None:
    """这条现在有没有被判成可能过时；判完之后他又说到它（更新日期更晚）就不算数。"""
    raw = x.data.get("doubt")
    if not isinstance(raw, Mapping) or x.status != "active":
        return None
    try:
        at = datetime.fromisoformat(str(raw.get("at")))
    except ValueError:
        return None
    if at <= x.updated or raw.get("as") not in (ENDED, UNSURE):
        return None
    return Doubt(str(raw["as"]), str(raw.get("said") or ""), at.astimezone().date())


def _md(d: date) -> str:
    return f"{d.month}月{d.day}日"


def doubt_line(x: Item, d: Doubt, today: date) -> str:
    """给作答模型看的一条：以前怎么说、后来怎么说、该怎么答。"""
    if x.category == "injury":
        ask = "问过他、还没听他说：不再问，" if durations.asked_lately(x, today) else "用得到时先问一句现在怎么样，"
        how = ask + ("别照旧限制他，也别当他全好了：从轻一点开始，不舒服就停" if d.kind == ENDED
                     else "没问清前按稳妥的来")  # fmt: skip
    else:
        how = "按他后来说的来，不再照旧" if d.kind == ENDED else "按他后来说的来，顺带问一句还是不是这样"
    first = x.updated.astimezone().date()
    like = "像是已经不是这样了" if d.kind == ENDED else "拿不准还是不是这样"
    return (f"{CATEGORIES[x.category]}：{_md(first)}说「{absolute(x.content, x.created.astimezone().date())}」；"
            f"{_md(d.day)}又说「{d.said}」，{like}。{how}")  # fmt: skip


def candidates(items: Sequence[Item]) -> list[Item]:
    """要核对的：他说过的、还在用的长期情况；这一轮刚记的也核：提取有时把旧说法原样"更新"一遍。
    慢性病、过敏不会因为一次没事就结束，不核。"""
    return [x for x in in_effect(items) if x.status == "active" and x.category in LASTING
            and x.origin not in ("data", "system") and not keeps_safe(x)]  # fmt: skip


def read_verdicts(raw: Any, asked: Mapping[str, Item], text: str) -> list[tuple[Item, str, str]]:
    """模型的判断里能用的：编号对得上、有他这一轮的原话作证。"""
    out: list[tuple[Item, str, str]] = []
    said = norm(text)
    for handle, verdict in (raw.items() if isinstance(raw, Mapping) else ()):
        x = asked.get(str(handle))
        if x is None or not isinstance(verdict, list) or len(verdict) < 2 or verdict[0] not in (SAID, ENDED, UNSURE):
            continue
        quote = str(verdict[1]).strip()
        if len(norm(quote)) < 2 or norm(quote) not in said:
            continue
        out.append((x, verdict[0], quote[:QUOTE_MAX]))
    return out


def healed(item: Item, items: Sequence[Item]) -> list[Change]:
    """这处伤已经好了：标为已好，因为它才给的建议一起结束（§453、§487）。"""
    return [Change("status", id=item.id, status="resolved"), *(
        Change("status", id=x.id, status="resolved") for x in items
        if x.category == "advice" and x.status == "active" and x.data.get("because") == item.id)]  # fmt: skip


async def recheck(llm: LLM, items: Sequence[Item], text: str) -> list[tuple[Item, dict[str, Any]]]:
    """调一次模型核对；返回要改的条目和新的字段。模型不可用、格式不对时什么都不改。"""
    if not items:
        return []
    asked = {f"m{i}": x for i, x in enumerate(items, 1)}
    today = now().astimezone().date()
    listed = "\n".join(f"{h}：{CATEGORIES[x.category]}｜{x.content}"
                       for h, x in asked.items())  # fmt: skip
    user = f"以前记的：\n{listed}\n\n今天是 {today.isoformat()}。用户刚说：{text}"
    try:
        reply = await llm.chat("memory", [{"role": "system", "content": _PROMPT}, {"role": "user", "content": user}],
                               json_mode=True)  # fmt: skip
    except ModelUnavailable:
        return []
    at = now().isoformat()
    found = read_verdicts(parse_json(reply.content), asked, text)
    _log.info("memory recheck %s", json.dumps({"asked": len(asked), "doubted": len(found)}))
    return [(x, {**x.data, "doubt": {"as": kind, "said": absolute(quote, today), "at": at}}) for x, kind, quote in found]
