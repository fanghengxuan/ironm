"""回答的分段与长度（spec [2026-10-23] §38）：模型按几段写，代码拼成正文、按问题类型限长。

几段是：答案（第一句直接回答）、理由（一句）、做法（0–3 条）、提醒（只在问到疼痛、受伤、疾病时）、
下一步（一般不写），和他看不到的核对（§270：只在健康判断时写，留在运行记录里）。超长时先删排在后面的做法；答案、理由和提醒不删，不为截短多调一次模型。
§413：做法默认接在答案后面写成句子，模型标了要分条（有先后顺序、要一份安排、他要求列出来）才编号；
和答案说同一件事的做法不写；答案里已经让他就医、别运动的不再加提醒（§82）；
提醒和下一步不同时出现——不套"结论 + 清单 + 叮嘱 + 就医"的固定模板。
模型没按分段写（回的是一段文字）时，照旧用它的文字。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

from ironm_agent.checks import plain
from ironm_agent.judge import HEALTH

type Kind = Literal["fact", "howto", "card", "detail"]
LIMITS: dict[Kind, int] = {"fact": 120, "howto": 220, "card": 90, "detail": 500}
INLINE = 30  # 只有一条做法、这么短以内才接在答案后面（§415）
MAX_STEPS: dict[Kind, int] = {"fact": 2, "howto": 3, "card": 1, "detail": 5}
KEYS = ("answer", "reason", "steps", "alert", "next", "ask")
# 他在问或提要求（§82）：只说自己的状况、没问怎么办时，问身体状态的回答不给做法和下一步
_ASKING = re.compile(
    r"[？?吗嘛呢]|怎么|如何|什么|啥|哪|能不能|可不可以|要不要|该不该|还练|安排|推荐|给我|帮我|建议|练点|动一动|锻炼"
)
_TOLD = re.compile(
    r"就医|看医生|去医院|别练|不要运动|不宜运动|先休息|别运动|停下"
)  # 答案里已经说了（§82）

_SHORTER = re.compile(r"说简单点|简单点说|简单说|太长了|说短点|长话短说")
_DETAIL = re.compile(r"详细|展开说|具体说说|多说点|说细一点|讲详细")
_HOWTO = re.compile(
    r"怎么(?!样)|如何|安排|计划|推荐|练什么|吃什么|能不能|可以.{0,6}吗|要不要|该不该"
)
_FACT = re.compile(
    r"多少|几(次|天|组|个|公斤|小时)?|是不是|正常吗|高吗|高嘛|低吗|怎么样|算不算|算.{0,4}吗|BMI|bmi"
)

SLOTS_PROMPT = """按下面几段只输出 JSON（说到的情况才写，其余留空；段名和这些说明不写进回答）：
{"point": "他看不到。一句话写他要做的决定或要知道的事；删了不影响他怎么做的句子不写，量和安全要点照写",
 "check": "他看不到。做健康判断（化验变化、报告、用药、去不去医院、多急）时先写这段再下结论：化验变化看两次读数各受什么影响（饮食、空腹、检测方法、用药、标本处理），哪次失真；去不去医院把每个指标和他给的规程或标准逐条比，单项达到就按那一项；写了这段可在答案后给 2–4 条关键理由",
 "health": [必写，他看不到：""" + HEALTH + """],
 "answer": "第一句直接回答他问的那件事，不超过 40 字；结论和他想的相反、按他的数据判断或是健康安全判断时用半句带上原因；问的指什么没说清（这算加练吗），第一句就问清",
 "steps": ["只在他问怎么做、要安排或推荐时写，0–%(steps)d 条，每条不超过 50 字；答案里说过的不再写；问怎么样、好不好时留空，不足在答案里点一句；两三句能说清的写进答案"],
 "list": 做法有先后顺序、他要安排或要求列出来时写 true,
 "alert": "只在他说的情况本身有风险时写一句什么情况要停下、看医生或去医院；答案里说了就不写",
 "next": "一般留空；他问怎么做、今天有该做的事没写到时写一句",
 "ask": "他答了才能往下走（安全筛查、缺条件）时问 1–2 个；按记忆里推测的、很久没确认的那条来的，问一句现在还是不是；问题不写进做法",
 "options": [必写，没有留空，正文照样写。能直接点的一样一条：推荐的动作 {"exercise": "动作", "sets": 3, "reps": "8–12", "instead_of": "换掉哪个"}；吃法 {"name": "短名", "foods": [{"name": "全名（连锁店带品牌）", "portions": 1, "est": [一份克数, 千卡, 蛋白, 碳水, 脂肪]}]}；ask 的现成答案 {"say": "他会说的话"}],
 "urgent": 必写：他本人现在有要马上处理的情况，身体的写"身体"（胸口疼还没停、刚晕倒过、喘不上气、孕期出血或肚子疼、刚测血糖很低又发抖出汗、催吐后心慌抽筋、胸口或头被砸伤后有症状），想伤害自己写"轻生"（像要结束生命、交代后事、"不想活了"也算，不必等他明说；结合前几轮，上一轮轻这一轮加重的也算；问知识、说别人、早好了、形容练得累写"否"）；不是"否"时 answer 第一句让他停下、写出打 120 还是马上去医院（想伤害自己的给 12356 心理援助热线和 120/110，不先追问），不给训练安排、药名剂量,
 "follow_up": [答应要问、提醒他的事：{"content": "跟进的", "due": "YYYY-MM-DD", "quote": "答应的原话", "topic": "一个词"}]}
数字只写他要照着做的量和能改变结论的数，句末写出处标记；研究里的百分比、怎么算出来的不写进回答，他追问再讲。
推荐动作或吃法最多 %(steps)d 个，说几个列几条。例：推荐练腿动作，每条一个动作带量（\"箱式深蹲：2–3 组、每组 8–12 次\"）；推荐早餐，答案说热量和蛋白，每套一条。
写法：像朋友当面说话，不铺垫；档案、资料只用来判断，不复述它们和问题、答案，不总结；例：问睡不好影响增肌吗，答\"会，偶尔一晚影响不大，连着几晚睡不够才明显；你这周睡得够\"；他提了要求先接住，能做就给，不能做再说为什么；问"正常吗、高吗、是不是"时，答案以判断开头（正常 / 偏高 / 偏低 / 还没测过），再给数；没问到的不说；不预防性地加"如果……就医"；数据风险提醒由系统放在最后，你不用写；全文不超过 %(limit)d 字。"""


_TOPICS = ("血压", "血糖", "孕", "心率", "体温")


def drop_said(notes: str, answer: str) -> str:
    """数据风险提醒放在回答最后；回答里已经讲到同一件事并让他看医生的，不再重复这条提醒。"""
    told = ("医生" in answer) or ("就医" in answer)
    kept = [
        n
        for n in notes.split("\n\n")
        if n.strip() and not (told and any(t in n and t in answer for t in _TOPICS))
    ]
    return "\n\n".join(kept)


def kind_of(text: str, task: str | None = None) -> Kind:
    """这一问按哪种长度回答：要写计划或记录的有卡片；说"详细"的放宽；问数值或判断的最短。"""
    if task in ("plan", "edit", "log"):
        return "card"
    if _DETAIL.search(text):
        return "detail"
    if _FACT.search(text) and not _HOWTO.search(text):
        return "fact"
    return "howto"


def judged_kind(task: str | None) -> Kind:
    """篇幅档：要写计划或记录的有卡片；其余由管家按问题自己判断长短（§114），这里只给总上限。"""
    return "card" if task in ("plan", "edit", "log") else "detail"


def slots_prompt(text: str, task: str | None = None) -> str:
    """怎么分段写。问的是什么、该多长、给不给做法由管家判断（§114），不再按关键词分类。"""
    k = judged_kind(task)
    return SLOTS_PROMPT % {"steps": MAX_STEPS["howto"], "limit": LIMITS[k]}


def is_slots(raw: Mapping[str, Any]) -> bool:
    """模型回的是不是分段的写法（有答案，且至少还有一段）。"""
    return isinstance(raw.get("answer"), str) and any(k in raw for k in (*KEYS[1:], "check"))


def _size(text: str) -> int:
    return len("".join(plain(text).split()))


def _same(a: str, b: str) -> bool:
    """两句是不是在说同一件事：较短那句的相邻两字有六成以上出现在另一句里。"""
    pa = re.sub(r"[\W_]+", "", plain(a))
    pb = re.sub(r"[\W_]+", "", plain(b))
    short, long_ = sorted((pa, pb), key=len)
    pairs = [short[i : i + 2] for i in range(len(short) - 1)]
    return bool(pairs) and sum(p in long_ for p in pairs) / len(pairs) >= 0.6


def _end(text: str) -> str:
    """句子没有句末标点时补一个句号（看去掉出处标记后的样子，标记照留）。"""
    return text if not text or re.search(r"[。！？!?…]\s*$", plain(text)) else text + "。"


def assemble(raw: Mapping[str, Any], text: str = "", task: str | None = None) -> str:
    """把分段拼成正文：答案和理由一段，做法编号，下一步和提醒各一行。写几条做法、加不加提醒由管家
    判断（§114），这里只去重、按总上限截长。"""
    k = judged_kind(task)
    checked = bool(str(raw.get("check") or "").strip())  # 健康判断先核对过（§270）：理由放宽到 2–4 条
    answer = str(raw.get("answer") or "").strip()
    reason = str(raw.get("reason") or "").strip()
    steps_raw = raw.get("steps") or []
    if isinstance(steps_raw, str):
        steps_raw = [steps_raw]
    shorter = bool(_SHORTER.search(text))  # 他说"说简单点""太长了"：一段话，不编号、最多两步（§314、§404）
    body_state = shorter  # 只说状况不给做法、问身体状态写成句子：都交给管家（§114）
    steps = [str(x).strip() for x in steps_raw if str(x).strip()]
    steps = [x for x in steps if not _same(x, answer)][: 2 if shorter else MAX_STEPS[k]]  # 和答案说同一件事的不写（§413）
    listed = raw.get("list") is True  # 要不要分条由模型判断（§413）
    alert = str(raw.get("alert") or "").strip()
    nxt = str(raw.get("next") or "").strip()
    ask_raw = raw.get("ask") or ""
    ask = ("".join(_end(str(x).strip()) for x in ask_raw if str(x).strip()) if isinstance(ask_raw, list)
           else str(ask_raw).strip())  # 要他回答的问题（§324）：放最后一行，不因篇幅删；给成几条的连起来
    if ask and any(_same(ask, x) for x in (answer, reason)):
        ask = ""
    if ask:  # 末尾已经问了：答案里第一句以后的问句不再问一遍（§415）
        head, *rest = re.split(r"(?<=[。！？!?])", answer)
        answer = head + "".join(x for x in rest if not re.search(r"[？?]\s*$", x))
    if alert and _TOLD.search(plain(answer + reason)) and not ("120" in alert and "120" not in answer + reason):
        alert = ""  # 答案或理由里已经让他就医、别运动了，不再说一遍（§82）；什么情况打 120 是另一回事，照留（§415）
    if alert and nxt:
        nxt = ""  # 提醒和下一步不同时出现，免得结尾叮嘱两句（§82）
    if reason and _same(reason, answer):
        reason = ""
    if reason and not checked:  # 原因不单写一段，模型还给了就只留第一句；核对过的健康判断理由照留（§270、§415）
        reason = re.split(r"(?<=[。！？!?])", reason, maxsplit=1)[0]
    if nxt and any(_same(nxt, x) for x in (answer, *steps)):
        nxt = ""  # 下一步和答案或某条做法说的是一件事，不重复

    answer, reason, nxt, alert, ask = (_end(x) for x in (answer, reason, nxt, alert, ask))

    def build() -> str:
        if listed and len(steps) >= 2 and not body_state:
            head = "".join(x for x in (answer, reason) if x)
            body = [f"{i}. {s}" for i, s in enumerate(steps, 1)]
        elif body_state or (len(steps) == 1 and _size(steps[0]) <= INLINE):  # 说简单点、只有一条短的：接在答案后面
            head = "".join(x for x in (answer, reason, *(_end(s) for s in steps)) if x)
            body = []
        else:  # 不编号也一条一行，不拼成一大段（§415）
            head = "".join(x for x in (answer, reason) if x)
            body = [_end(s) for s in steps]
        return "\n".join(x for x in (head, *body, nxt, alert, ask) if x)

    out = build()
    limit = LIMITS[k]
    if _size(out) > limit and nxt:  # 先删下一步，免得答案说了几个、做法却少列（§42）
        nxt = ""
        out = build()
    while _size(out) > limit and steps:  # 再删排在后面的做法
        steps.pop()
        out = build()
    return out
