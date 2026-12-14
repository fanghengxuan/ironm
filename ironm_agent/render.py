"""把这一轮的结果转成 mirobody 网页认识的流式块。

每个参与的 Agent 显示为一对"工具调用 / 结果"（网页上可以展开）；正文是一个 text 块，
引用健康数据的句子用 mirobody 的 <statement>…<cite>[r3]</cite></statement> 格式，网页上可以点开。
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from functools import cache
from typing import Any

from ironm_agent.answer_format import drop_said
from ironm_agent.checks import plain
from ironm_agent.compose import Composed
from ironm_agent.experts import Consultation
from ironm_agent.safety.replies import ReplySection
from ironm_agent.training import Draft, Plan, WorkoutLog, weekday_name

STATUS = {"spoke": "写出了意见", "silent": "没能给出意见", "failed": "没能作答（模型不可用）"}


def started(call_id: str, name: str, task: str) -> dict[str, Any]:
    return {"type": "tool_call", "id": call_id, "name": name, "args": {"任务": task}}


def finished(call_id: str, content: str, *, ok: bool = True) -> dict[str, Any]:
    return {
        "type": "tool_result",
        "tool_call_id": call_id,
        "content": content,
        "status": "ok" if ok else "error",
    }


def consultation_summary(c: Consultation) -> str:
    ev = c.evidence
    lines = [STATUS[c.status]]
    if not c.opinion.speak and c.opinion.reason:
        lines.append(f"原因：{c.opinion.reason}")
    if ev.health_queries:
        lines.append(
            f"查询健康数据 {ev.health_queries} 次" + ("（读取失败）" if ev.health_failed else "")
        )
    if ev.knowledge_queries:
        lines.append(f"查询依据库 {ev.knowledge_queries} 次，查到：{'、'.join(ev.entries) or '无'}")
    if c.opinion.speak:
        first = plain(c.opinion.answer).split("。")[0]
        lines.append(f"结论：{first[:60]}")
    return "\n".join(lines)


def notice(text: str) -> dict[str, Any]:
    return {"type": "notice", "text": text}


def text_block(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def sections_text(sections: tuple[ReplySection, ...]) -> str:
    return "\n\n".join(f"**{s.title}**\n{s.text}" for s in sections)


def answer_text(composed: Composed, *, prefix: str = "", suffix: str = "") -> str:
    """正文：精炼的回答本身，不带出处标记（出处在“依据与来源”里）；拒答在前，数据风险提醒在后。"""
    body = re.sub(r"^[。，；、\s]+", "", plain(composed.text))  # 修正删掉第一句后留下的标点
    return "\n\n".join(p for p in (prefix, body, drop_said(suffix, body)) if p)


SOURCES_ID = "sources"
TURN_ID = "turn"  # 这一轮的编号（页面评价时带回，spec [2026-10-23] §31），页面上不显示
SOURCES_NAME = "依据与来源"


PLAN_ROW = "计划与训练记录："


def shown(detail: str) -> str:
    """来源区给他看的那一句（§112）：计划这条在档案里写给模型的是整份计划和要照着说的话，
    这里只留第一句（计划名、每周几练），不展开每天的动作，也不带给模型的指令。"""
    if detail.startswith(PLAN_ROW):
        return PLAN_ROW + detail.removeprefix(PLAN_ROW).split("；", 1)[0]
    return detail


REFS_SHOWN = 3  # 资料最多列几条（§413）
LONG = 40  # 一条超过这么长就只写名字（账单、化验、档案、查到的整段）


def _ref(e: Any) -> str:
    """资料写短：中文标题加机构或第一作者、年份（§413），不写英文全名；标题里有年份的不重复。"""
    if getattr(e, "review", "") == "web":  # 联网查的：照留"未审"和网址，追问时讲得出机构和网址
        return str(e.cite_label()).split("〕", 1)[1]
    pub = str(e.publisher).strip()
    who = re.split(r"[（(，、]", pub, maxsplit=1)[0].strip()  # 括号、逗号前面那段：机构或第一作者
    if pub[len(who):].startswith("、") and not who.endswith("等"):
        who += " 等"
    tail = "，".join(x for x in (who, "" if str(e.year) in e.title else str(e.year)) if x)
    return f"{e.title}（{tail}）" if tail else e.title


def _calc(detail: str) -> str:
    """计算写短：结果，有数字算式的带上算式；不写用了哪些数据、依据哪份资料；大块只写名字（§413）。"""
    parts = [x.strip() for x in shown(detail).split("。") if x.strip()]
    head = parts[0] if parts else ""
    label, sep, value = head.partition("：")
    if label == "计算":  # 这一轮算的式子：只留式子和结果
        return re.sub(r"（式子里.*?）$", "", value).strip()
    metric = any(x.startswith("计算：") for x in parts[1:])  # 指标：结果再长也照写
    if not metric and (not sep or len(head) > LONG):
        return "" if label.strip() in _lookups() else label.strip()  # 查了什么的整段结果不列，大块只写名字
    how = next((x.removeprefix("计算：") for x in parts[1:] if x.startswith("计算：")), "")
    return f"{head}（{how}）" if re.search(r"\d.*=|=.*\d", how) else head  # 是带数的等式才写算式


_PCT = re.compile(r"\d\s*[%％]")
_MINE = re.compile(r"〔C\d+〕|\[r\d+\]|〔(?:算|估)")  # 他的数据、算出来的、估的
_REF = re.compile(r"〔K\d+〕")
_NUM_LINE = re.compile(r"^(\d+)\.\s*")


def split_research(text: str) -> tuple[str, tuple[str, ...]]:
    """只引了资料又带百分比的句子挪出正文，放进依据与来源（§417）；他的数据、算出来的数、说他的（有"你"）、第一句照留。"""
    moved: list[str] = []
    lines: list[str] = []
    first = True
    for line in text.split("\n"):
        num = _NUM_LINE.match(line)
        body = line[num.end():] if num else line
        keep = []
        for sent in re.split(r"(?<=[。！？!?])", body):
            if not sent.strip():
                continue
            if not first and _PCT.search(sent) and _REF.search(sent) and not _MINE.search(sent) and "你" not in sent:
                moved.append(plain(sent).strip())
            else:
                keep.append(sent)
            first = False
        if keep:
            lines.append((num.group(0) if num else "") + "".join(keep))
        elif not line.strip():
            lines.append(line)
    if not moved:
        return text, ()
    n = 0
    for i, line in enumerate(lines):  # 删了编号的一条，后面的顺着重编
        if (m := _NUM_LINE.match(line)) is not None:
            n += 1
            lines[i] = f"{n}. " + line[m.end():]
    return "\n".join(lines), tuple(moved)


_AVG = re.compile(r"(?:最近\s*)?7\s*天平均")
_NO_RECORD = re.compile(r"没有[^。，；]{0,6}记录|没记录|没记")


def say_missing(text: str, facts: Sequence[str]) -> str:
    """昨晚没有睡眠记录、给的是 7 天平均时，回答用了平均却没说没有记录：在平均前补半句（§208、§417）。"""
    sleep_missing = any(x.startswith("睡眠：昨晚没有记录") for x in facts)
    if not sleep_missing or _NO_RECORD.search(text) or not _AVG.search(text):
        return text
    return _AVG.sub(lambda m: "昨晚没有睡眠记录，" + m.group(0), text, count=1)


@cache
def _lookups() -> frozenset[str]:
    """工具查回来的整段结果的名字（查资料、看趋势……）：只写名字他看不出什么，不列。"""
    from ironm_agent.tool_catalog import CATALOG
    from ironm_agent.tools import STEP_NAMES

    return frozenset({*STEP_NAMES.values(), *(x.title for x in CATALOG), "查一下"})


def sources_text(composed: Composed, moved: Sequence[str] = ()) -> str:
    """这条回答真用到的资料、计算和他的数据，每条一行、写短；放在可展开的"依据与来源"里（§413）。
    moved 是从正文挪出来的资料里的数（§417）。"""
    parts: list[str] = []
    if composed.rows:
        parts.append("你的数据：\n" + "\n".join(f"- {desc}" for desc in dict.fromkeys(d for _, d in composed.rows)))
    calcs = [x for x in dict.fromkeys(_calc(d) for _, d in composed.calcs) if x]
    if calcs:
        parts.append("计算：\n" + "\n".join(f"- {x}" for x in calcs))
    if composed.entries:
        parts.append("资料：\n" + "\n".join(f"- {_ref(e)}" for e in composed.entries[:REFS_SHOWN]))
    if moved:
        parts.append("资料里的数：\n" + "\n".join(f"- {x}" for x in moved))
    return "\n\n".join(parts)


# ---- 预览卡片（spec [2026-10-23] §9）：一对"工具调用 / 结果"，id 以 card- 开头，网页显示成可以确认的卡片 ----


def _no_refs(v: Any) -> Any:
    """卡片上的文字不带出处标记（模型写的"改了什么"等）。"""
    if isinstance(v, str):
        return plain(v)
    if isinstance(v, list):
        return [_no_refs(x) for x in v]
    if isinstance(v, dict):
        return {k: _no_refs(x) for k, x in v.items()}
    return v


def _card(draft: Draft, title: str, body: dict[str, Any]) -> list[dict[str, Any]]:
    cid = f"card-{draft.id}"
    body = _no_refs(body)
    content = {
        "kind": draft.kind,
        "draft": draft.id,
        "title": title,
        "expires": draft.json()["expires"],
        **body,
    }
    return [
        {"type": "tool_call", "id": cid, "name": title, "args": {"kind": draft.kind, "draft": draft.id}},
        {"type": "tool_result", "tool_call_id": cid, "content": json.dumps(content, ensure_ascii=False), "status": "ok"},
    ]  # fmt: skip


def plan_card(draft: Draft, plan: Plan, current: Plan | None) -> list[dict[str, Any]]:
    before = {s.day: s.name for s in current.sessions} if current else {}
    sessions = [
        {
            "day": weekday_name(s.day),
            "name": s.name,
            "minutes": s.minutes,
            "items": [x.line() for x in s.items],
            "changed": before.get(s.day) != s.name,
        }
        for s in plan.sessions
    ]
    gone = [
        f"{weekday_name(d)} {n}"
        for d, n in before.items()
        if d not in {s.day for s in plan.sessions}
    ]
    body = {
        "headline": f"《{plan.title}》每周 {plan.days_per_week} 练"
        + (f" · {plan.goal}" if plan.goal else ""),
        "changes": str(draft.content.get("changes") or ""),
        "sessions": sessions,
        "removed": gone,
        "replaces": bool(current),
    }
    if current is not None and "ops" in draft.content:  # 按操作改的：只列有变化的行和影响（§45）
        from ironm_agent.plan_ops import impact, rows

        body |= {
            "rows": rows(current, plan),
            "impact": impact(current, plan),
            "skipped": list(draft.content.get("skipped") or []),
            "hint": str(draft.content.get("hint") or ""),
        }
    return _card(draft, "计划预览", body)


def plan_card_data(draft: Draft, current: Plan | None) -> dict[str, Any]:
    """卡片上改过的计划预览（§354）：按草稿现在的内容重出卡片那份数据，刷新、改完都用它。"""
    plan = Plan.model_validate(draft.content["plan"])
    return dict(json.loads(plan_card(draft, plan, current)[1]["content"]))


def goal_card(draft: Draft, content: dict[str, Any]) -> list[dict[str, Any]]:
    """改目标的预览（§151）：网页沿用训练记录那种卡片（标题、一句说明、几行）。"""
    body = {"headline": content.get("headline", ""), "items": list(content.get("items") or [])}
    return _card(draft, "改目标预览", body)


def gear_card(draft: Draft, content: dict[str, Any]) -> list[dict[str, Any]]:
    """对话里说到的器材加减（§344）：标题问要不要改，几行是改完的整份器材；网页上是"加上 / 不用"。"""
    body = {"headline": content.get("headline", ""), "items": list(content.get("items") or [])}
    return _card(draft, "改器材", body)


def diet_card(draft: Draft, content: dict[str, Any]) -> list[dict[str, Any]]:
    """换饮食方案（§190）、按他情况排的饮食计划（§192）的预览：网页沿用训练记录那种卡片（标题、一句说明、几行、说明）。"""
    body = {"headline": content.get("headline", ""), "items": list(content.get("items") or []),
            "note": str(content.get("note") or "")}  # fmt: skip
    return _card(draft, f"{content.get('title') or '换饮食方案'}预览", body)


RECEIPT_HOURS = 24  # 对话里直接记下的，回执上的"撤销"这么久内有效（§333 需求 8）


def receipt_card(rid: str, title: str, undo: str, at: datetime) -> list[dict[str, Any]]:
    """直接记下的一餐、一个读数（§333 需求 8）：回执带"撤销"，24 小时内点了就删掉这一条。
    undo 是删这一条的接口地址；记错了不用再去饮食页、数据页找。"""
    cid = f"receipt-{rid}"
    content = {"title": title, "undo": undo, "until": (at + timedelta(hours=RECEIPT_HOURS)).isoformat()}
    return [
        {"type": "tool_call", "id": cid, "name": "已记下", "args": {"kind": "receipt"}},
        {"type": "tool_result", "tool_call_id": cid, "content": json.dumps(content, ensure_ascii=False), "status": "ok"},
    ]  # fmt: skip


def kcal_card(draft: Draft, content: dict[str, Any]) -> list[dict[str, Any]]:
    """调每日热量目标的预览（§333 需求 7）：标题、一句说明、几行；before / after 给网页画刻度尺（§341）。"""
    k = content.get("kcal") or {}
    body = {"headline": content.get("headline", ""), "items": list(content.get("items") or []),
            "before": k.get("before"), "after": k.get("after")}  # fmt: skip
    return _card(draft, "调热量预览", body)


def temp_card(draft: Draft, content: dict[str, Any]) -> list[dict[str, Any]]:
    """临时调整的预览（§163）：网页沿用训练记录那种卡片（标题、一句说明、几行）。"""
    body = {"headline": content.get("headline", ""), "items": list(content.get("items") or [])}
    return _card(draft, "临时调整预览", body)


def log_card(draft: Draft, log: WorkoutLog) -> list[dict[str, Any]]:
    body = {
        "headline": log.line(),
        "items": [x.line() for x in log.items],
        "rpe": log.rpe,
        "note": log.note,
    }
    return _card(draft, "训练记录预览", body)
