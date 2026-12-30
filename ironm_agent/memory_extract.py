"""从一轮问答里提取记忆（L1）：模型给出增、改、解决的操作，规则逐条核对后才落库。

核对规则（防编造）：
- 每条必须附原话片段，片段要能在用户这句话里找到（给过的建议在回答里找）；
- 内容里的数字只能来自片段（更新时也可以来自被更新的那条）；
- 更新、解决只能指向这个人现有的记忆；模型自己推测的放"待确认"，确认前不用于回答。
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Literal, cast

from ironm_agent import durations
from ironm_agent.facts import PARTS, STRUCTURED, key_of, parts_in, said_side, side_in, structured
from ironm_agent.llm import LLM, ModelUnavailable, parse_json
from ironm_agent.memory_store import (
    CATEGORIES,
    Category,
    Change,
    Item,
    Origin,
    Status,
    absolute,
    new_id,
    now,
)

_log = logging.getLogger("ironm_agent.memory_extract")

MAX_OPS = 8  # 一轮最多落几条
MAX_ADVICE = 1  # 一轮最多记几条"给过的建议"（只记最关键的那个决定）
MAX_CONTENT = 60  # 一条记忆最多几个字
ANSWER_CHARS = 6000  # 给提取看的回答的防异常上限（§267：回答末尾的回访承诺、关键建议要看得到）

_PROMPT = """你负责替健身管家 IronM 记住"这个用户本人"的情况，供以后回答时参考。根据这一轮对话，决定要新增、更新或标为已解决的记忆。

类别（category 用英文代号）：
- special 特殊情况：孕期、心脏病、糖尿病、高血压、近期做过手术（系统按这一类提醒运动风险）
- injury 伤病与身体状况：伤病的部位和左右、怎么引起、什么动作会疼、医生的诊断与限制（如不建议跳）、慢性病。体态问题（圆肩、驼背、骨盆前倾）不是伤病：他说想改善的记成 goal，只是问怎么改善（「久坐圆肩怎么改善」）不记
- equipment 器械与场地：不在这里记（器材变了由管家先问他、确认后存，§344）；他对器材的评价（太轻、不好用、不想用）记成 preference；临时的（"这几天出差住酒店，只带了弹力带""小区健身房这周装修，去公司楼下练"）记成 event，instead_of 写已有记忆里"器械与场地"那条的编号
- schedule 可练时间与作息：哪几天能练、几点、每次多久，几点睡、几点起
- diet 饮食限制与习惯：素食、过敏、不耐受、忌口、正在吃的补剂和剂量、饮食习惯
- preference 喜好与讨厌：喜欢或讨厌的运动、动作、训练方式
- goal 目标：增肌、减脂、力量、耐力等，目标数字和期限，现在的情况（如现在多重）。现在多重这类数和增肌、减脂、备赛这些目标分开记，各一条，写 topic：现在多重、体脂这类数写"体重"，增肌、减脂、备赛这些写"目标"；说了新体重只更新原来记体重的那条，不动目标那条（§455）
- style 回答风格：希望回答是什么样（简短、不讲原理、多举例等）
- event 近期事件：最近几天发生、会影响这几天训练的事（练后酸痛、感冒、出差、没睡好等）
- level 训练水平：零基础 / 练了不到 6 个月 / 6 个月到 2 年 / 2 年以上（持续规律地练），加上做过的主要动作和用过的重量（如"练了一年，深蹲 60 公斤"）；变了用 update
- followup 待跟进：教练这一轮答应过的回访或用户要的提醒（如"下周问问膝盖""两周后复测体重"），until 写到期日（"下周"是 7 天后、"过两天"是 2 天后、"两周后"是 14 天后，不往后推到周末；回答里已经写了哪天问就用那天，§391 X03）；quote 从这一轮的对话里摘
- advice 给过的关键建议：教练这一轮针对这个人的情况做出的最关键的那个决定（如把全蹲换成箱式深蹲、练 4 周再看）。每轮最多 1 条；一般的训练原则（组数次数、休息多久、加重规则、热身放松、疼到几分就停、建议就医）不记，只是讲解知识时也不记

规则：
1. 只记用户明确说的、关于他本人的情况。不记：打招呼和闲聊；一般知识提问（问"肌酸怎么吃"不代表他在吃）；别人的情况（"我爸有高血压"是他爸的事）；假设（"如果我膝盖疼怎么办"不代表他膝盖疼）；否定的说法不能记成有（"没有伤病"不能记出任何伤病）；问句里带出的事不等于他有这件事（"肌酐含量高了怎么办""今天不是周一吗"不能记成他肌酐高、今天练什么），问句里顺带说了自己的近况（"我吃了布洛芬能练吗"）可以记那部分。
2. content 是一句简短的陈述，不超过 40 字，保留原话里的具体信息：部位和左右、重量、时间、次数、程度、原因；不加原话里没有的推测和判断（如"未痊愈""没有就医""需要注意"）。数字照原话写，不换算。只写他说了的：教练这一轮怎么安排、建议了什么不写进他的记忆（关键决定记成 advice），也不写"还没说""没问"这类旁白。一句话里说了几类事（目标和器械）分开记。别的记忆里的事不当背景写进这一条（建议写"先减少跑量"，不写"针对左膝旧伤，先减少跑量"；饮食写"现在能吃一点辣"，不写"去成都出差一周后能吃一点辣"）：背景变了（改口成右膝、出差结束）这条就跟着错了。
3. quote 是从用户这一轮的话里一字不差摘出的一段，能支撑这条记忆；advice 的 quote 从教练这一轮的回答里一字不差地摘。
4. 和已有记忆是同一件事的新情况，用 update，target 写那条记忆的编号，content 写合并后的完整新说法（如原来"家里有一对哑铃"，现在说"最重的是 15 公斤"，更新成"家里有一对哑铃，最重 15 公斤"；目标、可练时间、伤病情况变了也用 update）。已经好了、不再适用的，用 resolve，target 写编号，content 写现在的情况；他说好了、结束了、取消了（"身体好了""不出差了"），把还在生效的那几条近况和待跟进都 resolve，不新增"已结束"。他说伤、疼、病好了（"不疼了""好利索了""走路没事了"），哪怕没说是哪一处，已有记忆里对得上的伤病、特殊情况和近况也 resolve（§460）。他没直接说结束，但这一轮说的事表明某件近况、临时情况已经不在了（又照原来那样做了，如说过跑道在修、现在说在小区跑了一圈），也 resolve 那一条（§451）。改了以前给过的建议（同一件事给了新的量），用 update 指向那条建议。他说已有的长期情况还是这样、推测的（待确认）那条说对了，用 confirm，target 写编号，content 不写；推测的说不对，resolve 那条。新的、不同的事用 add。后来说的、新买的器械是给原来那条器械补充，用 update，content 写合起来的（原来"在家练，有哑铃"，现在说"还买了壶铃"，更新成"在家练，有哑铃和壶铃"）。
5. inferred 只在内容是你根据他的话推测出来、他并没有直接说的时候写 true。能不推测就不推测。
6. 每条写 lasting：long（以后一直要照顾到：习惯、伤病、器械、目标、水平）或 short（只关于某一天、这几天：这顿吃了什么、今天练了什么、今天累、这周出差）；short 的系统记成 event。一顿饭吃了什么、一次训练练了什么不记（饮食记录、训练记录里有）。明显是临时的变化（"这两周出差""下周旅游""最近加班"）记成 event，不要 update 或 resolve 原来的器械、时间和目标；长期的变化（"我换健身房了""现在每天只有半小时"）才 update 原来那条。
   临时的变化暂时代替了一条已有的长期记忆（"蛋白粉喝完了，这几天先吃鸡蛋"代替"每天一勺蛋白粉"，"孩子发烧，这几天只能早上练"代替"晚上 8 点练"）：记成 event，写 instead_of：被代替的那条的编号，原来那条不 update、不 resolve，到期后它照常算数。
7. 没有要记的，输出空列表。

8. event 写 until（到哪天为止，YYYY-MM-DD，含这天），按今天的日期算："这周"写这周日，"这两天"写明天，"这几天"写 3 天后，"下周"写下周日，说了具体日子照写；他没说多久的，按这类事一般多久估一个日子（等快递到货几天、感冒一周左右、扭伤两三周、出差按说的行程）。同时写 until_by：他说了具体日子或明确多久（这周、这两天、下周一、出差到周五）写 said，要你估的（这几天、先……、还没到货）写 guess。估的还要写 kind：这件事属于哪类（illness 生病、minor_injury 小伤或酸痛、facility 场地设施暂时用不了、travel 出差旅行、waiting 等东西到、busy 忙一阵、family 家里有事、other 其他），和 span：他说的长短（few：这几天、这两天；while：这阵子、最近、暂时、先……；none：没说）；系统按这类事一般多久算它还在不在（§457）。之后他说这件事还没结束：confirm 那一条。他没直接说，但这一轮的话像是已经结束了或像是还在（说过健身房装修，现在说路过看到里面灯亮着有人练；说过感冒，现在说还有点咳嗽），写 evidence：target 写那条的编号，sign 写 ended（像是结束了）或 ongoing（像是还在）；教练这一轮问了他某条近况、伤病现在怎么样、好了没有，也写 evidence，sign 写 asked（只记问过，他答了什么照旧另写）；明说结束了、又照原来那样做了，照旧 resolve。
9. preference、diet、style、event、advice、followup 写 topic：这条说的是哪样东西、关于什么事，一个词（跑步、牛肉、蛋白粉、回答长短；出差、感冒、搬家；深蹲、蛋白质），要是他的话或 content 里有的词（advice 是回答或 content 里有的）。已有记忆写了主题、说的又是同一样东西，就用同一个词；同一样东西有了新说法（原来喜欢、现在不想了；原来不吃、现在吃了），用 update 指向原来那条。
10. 他说的是以前发生、以前开始的事（"上周三扭了脚""上个月开始吃肌酸""去年做过手术""三天前开始咳嗽"），写 since：那天或开始那天（YYYY-MM-DD），按今天的日期算；说的是一段时间（上个月、去年）写那段时间的第一天。今天的事、只说"最近""以前""一直"看不出哪天的不写。
11. advice 只在某件近况期间有效的（"出差那几天用跑步机""断货期间多吃鸡蛋""脚好之前先骑车"），写 during：那条近况的编号；是这一轮新记的近况写 new。那件事结束了，这条建议也就不用了。advice 是因为他的某条情况（伤病、特殊情况、饮食、目标、体重身体、可练时间、器械）才这样给的，写 because：那条记忆的编号；是这一轮新记的写 new。他后来改正、推翻了那条（"之前说的是记错了""不是我，是我爸"），或那条变了、建议跟着不对了，resolve 或 update 依据它的建议（§453）。
12. resolve 的是他说以前那条本来就不对（记错了、说错了、说的是别人），写 corrected: true，content 写更正后的说法（"没有乳糖不耐受，不耐受的是他老婆""膝盖没做过手术，做手术的是他爸"）；医生看过说没问题、是别的原因（"医生说膝盖没问题，是姿势不对"）也是以前那条不成立：resolve 并写 corrected，不用 update 改成新说法（§455）；只是好了、结束了的不写（§454）。
12. 说的是以后才开始的事（"下周开始控糖""下周搬家""月底开始备赛"），写 starts：开始那天（YYYY-MM-DD），按今天的日期算；现在已经在做的不写（§451）。
13. injury、special 写 recovers：会随时间好转或变化的（扭伤、拉伤、酸痛、感冒发烧、术后恢复、停药观察中、吃一个疗程的药）写 true；长期的（脂肪肝、高血压在吃药、糖尿病、腰椎间盘突出）写 false（§452）。
14. injury 写 parts：练的时候哪些关节的动作会碰到这处伤，按意思判断，不必是他的原词，从 joint.shoulder（肩）、joint.elbow（手肘）、joint.wrist（手腕）、joint.cervical（颈椎）、joint.lumbar（腰）、joint.hip（髋）、joint.knee（膝）、joint.ankle（踝）里选，都碰不到写 []。injury、special 写 codes：他本人属于哪几种，从 pregnancy（孕期）、cardiac（心脏病）、diabetes（糖尿病）、hypertension（高血压）、surgery（近期手术）里选，按意思判断，不必说出病名；都不是写 []（§515）。

只输出 JSON：{"ops": [{"op": "add|update|resolve|confirm|evidence", "target": "已有记忆的编号（add 不写）", "category": "...", "content": "...", "quote": "...", "inferred": false, "lasting": "long|short", "until": "event 才写", "until_by": "said|guess，写了 until 才写", "kind": "估的 event 才写", "span": "few|while|none，估的 event 才写", "sign": "ended|ongoing|asked，evidence 才写", "topic": "preference、diet、style、event、advice、followup、goal 才写", "since": "以前发生、以前开始的才写", "instead_of": "临时代替已有长期记忆时才写", "during": "advice 只在某件近况期间有效时才写", "because": "advice 依据某条情况时才写", "corrected": "resolve 以前那条本来就不对时写 true", "starts": "以后才开始的事才写", "recovers": "injury、special 才写 true|false", "parts": "injury 必写，列表", "codes": "injury、special 必写，列表"}]}"""

# 回答后既要整理记忆又要记今天的状态时，合成一次调用（§207）：在上面的提示词后面加这一段
_STATE_PROMPT = """

先照上面的规则把 ops 写完（和只整理记忆时写的一模一样，下面的内容不改变 ops 该记什么）。
然后另外加一个 "state"：他这一轮有没有说自己今天身体的状况——哪里疼（在做哪个动作、左右、多疼）、生病了或病好了、累、昨晚睡了几小时、今天只能练多少分钟、状态很好。只写他这一轮说了的；问话、假设、说别人的不写；前面说过的不再写一遍；没说就写 {}。
state 里的 pain（疼）只指关节、某一处一按就疼、扭了拉了；肚子疼、头疼、嗓子疼这类身体不舒服写进 sick；练完肌肉酸是练后酸痛，state 里不写疼也不写生病。
他这句是在回答教练上一句的问话时（"好多了"回的是"感冒好些了吗"），按回答的意思写（好些了）。
例：他说"前天练了背，现在胳膊抬起来都酸" → ops 里照记一条 event（近况），state 写 {}（练后酸痛不算疼）；他说"今天好累，昨晚只睡了 5 小时" → ops 里照记 event，state 写 {"tired": true, "sleep": 5}。
state 的字段（没说的不写，每个字段照下面写成一句话、一个数或 true，不要写成带 type、description 的对象）：
__PROPS__
示例："肚子疼，今天能练吗" → "state": {"sick": "肚子疼", "sick_level": "颈部以下"}；"左膝深蹲的时候疼" → "state": {"pain": [{"part": "膝", "side": "左", "exercise": "深蹲"}]}。
输出：{"ops": [...], "state": {...}}"""


def _state_prompt() -> str:
    from ironm_agent.body_state import STATE_SCHEMA_PROPS  # 字段只定义一处（§163）

    return _STATE_PROMPT.replace("__PROPS__", fields_in_words(STATE_SCHEMA_PROPS))


_KINDS = {"string": "一句话", "boolean": "true", "number": "数", "integer": "整数", "array": "列表", "object": "对象"}


def fields_in_words(props: Mapping[str, Any], indent: str = "- ") -> str:
    """字段说明写成一行行话（§298）：贴 JSON 结构时模型会照抄结构，把一句话写成 {"type":..,"description":..}。"""
    lines = []
    for name, spec in props.items():
        enum = f"只能写 {' / '.join(map(str, spec['enum']))} 之一" if spec.get("enum") else ""
        kind = enum or _KINDS.get(str(spec.get("type")), "")
        about = f"；{spec['description']}" if spec.get("description") else ""
        lines.append(f"{indent}{name}：{kind}{about}")
        items = spec.get("items") if isinstance(spec.get("items"), Mapping) else None
        if items and isinstance(items.get("properties"), Mapping):
            lines.append("  每一项写成对象，字段：")
            lines.append(fields_in_words(items["properties"], indent="  - "))
    return "\n".join(lines)


UNTIL_DAYS = 60  # 近况最多记多少天
TOPICAL = ("preference", "diet", "style")  # 按主题认同一件事（§207）；主题由模型写，代码不按关键词猜
TOPIC_CHARS = 8
EPISODIC = ("event", "advice", "followup")  # 近况、建议、待跟进也按模型写的主题认同一件事（§321、§323）；没主题的旧记录照旧按说法认


def _same_topic(category: str, topic: str, items: Iterable[Item], today: date) -> Item | None:
    """同类同主题、还在生效的那条（近况还没过期，§321）。"""
    key = f"{category}:{norm(topic)}"
    for x in sorted(items, key=lambda x: x.created, reverse=True):
        if x.key != key or x.status != "active":
            continue
        if category == "event" and not _live(x, today):
            continue
        return x
    return None


def _live(x: Item, today: date) -> bool:
    """近况还在有效期里：写了到期日的没过，没写的 7 天内记的。"""
    if x.until is not None:
        return x.until >= today
    return (today - x.created.astimezone().date()).days <= 7


def _untopical(items: Iterable[Item]) -> list[Item]:
    return [x for x in items if not x.data.get("topic")]


def topic_of(raw: Mapping[str, Any], content: str, quote: str) -> str:
    """模型写的主题词：两到八个字、在他的话或记下的内容里找得到才用；对不上就当没写（§207）。"""
    topic = str(raw.get("topic") or "").strip()
    t = norm(topic)
    return topic if 2 <= len(t) <= TOPIC_CHARS and t in norm(f"{quote}\n{content}") else ""

# 明显是临时的说法（spec [2026-10-23] §55 需求 7）：记成近期事件，不改长期的器械、时间和目标
# 改原来那条时：带这些词的都算临时；新增一条时只认更明确的（"这周买了壶铃"不是临时的）
_TEMPORARY = re.compile(
    r"这两周|这一两周|这几天|这阵子|这段时间|这周|下周|出差|旅游|旅行|度假|回老家|加班|临时|暂时"
)
_SURELY_TEMPORARY = re.compile(r"这两周|这一两周|这几天|出差|旅游|旅行|度假|回老家|临时|暂时")
_LONG_TERM: frozenset[str] = frozenset({"equipment", "schedule", "goal"})
# 长期类别（用户画像）：模型标了 lasting=short 的不进这些，记成近期事件（§103）
_PROFILE: frozenset[str] = frozenset(
    {"goal", "level", "injury", "special", "equipment", "schedule", "diet", "preference", "style"}
)

_STATUS_NAMES = {"active": "有效", "pending": "待确认", "resolved": "已解决"}
_PUNCT = re.compile(r"[\s\W_]+", re.U)
_DIGITS = re.compile(r"\d+(?:\.\d+)?")


def norm(text: str) -> str:
    """比较原话片段用：统一全半角，去掉空白和标点。"""
    return _PUNCT.sub("", unicodedata.normalize("NFKC", text)).lower()


def query_words(query: str) -> list[str]:
    """一次搜的几个词，对上任何一个就算（§539）；数字中间的斜杠、逗号不拆（120/80、1,500）。"""
    return [w for w in (norm(x) for x in re.split(r"[\s，、；;]+|(?<!\d)[/,]|[/,](?!\d)", query)) if w]


_CN_RUN = re.compile(r"[零〇一二两三四五六七八九十百]+")
_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
             "七": 7, "八": 8, "九": 9}  # fmt: skip


def _cn_value(run: str) -> int:
    """ "十二" → 12，"三十" → 30，"一百二十" → 120（只管日常说法里的小数目）。"""
    total, cur = 0, 0
    for ch in run:
        if ch in _CN_DIGIT:
            cur = _CN_DIGIT[ch]
        else:
            total += (cur or 1) * (10 if ch == "十" else 100)
            cur = 0
    return total + cur


def digits(text: str, *, chinese: bool = False) -> set[str]:
    """写出来的数字；chinese=True 时把"一个小时""十二点"里的中文数字也算上（模型常把它们改写成阿拉伯数字）。"""
    plain = unicodedata.normalize("NFKC", text)
    out = {d.rstrip("0").rstrip(".") if "." in d else d for d in _DIGITS.findall(plain)}
    if chinese:
        out |= {str(_cn_value(r)) for r in _CN_RUN.findall(plain)}
    return out


@dataclass(frozen=True)
class Op:
    op: Literal["add", "update", "resolve", "confirm"]
    category: Category
    content: str
    quote: str
    target: Item | None = None
    inferred: bool = False
    until: date | None = None  # 近况到哪天为止
    data: dict[str, Any] = field(default_factory=dict)  # 伤病、特殊情况的字段（§148）
    key: str = ""
    doubt: str = ""  # 证据对不上、改记成待确认的原因（§315）；空的是核对通过的
    quiet: bool = False  # 不是他说的（只记问过，§464）：说的日期、更新日期、来源照旧


@dataclass
class Extraction:
    changes: list[Change] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)  # 被拒的原因（不含记忆内容，可以进日志）
    confirmed: set[str] = field(default_factory=set)  # 推测的说对了、换成的新条目（不再当新说的事）
    failed: str = ""  # 模型没能给出结果的原因
    state: dict[str, Any] = field(default_factory=dict)  # 他这一轮说的今天的状态（要了才有，§207）
    doubted: int = 0  # 证据对不上、改记成待确认的条数（§315）
    retry: bool = False  # 近况、待跟进证据对不上：他这句话留到下一轮再看一次（§315）


HELD_CHARS = 2000  # 留着等补记的一句的防异常上限（§267）


def held_line(text: str, day: date) -> str:
    """没记下、留着等下次补记的一句（§204）：开头写明哪天说的，"今天、昨晚"按那天换成日期，一句一行。"""
    said = absolute(" ".join(text.split()), day)[:HELD_CHARS]
    return f"（{day.month}月{day.day}日说的）{said}"


def handles(items: Sequence[Item]) -> dict[str, Item]:
    """给模型看的短编号 m1、m2…（不把内部编号交给模型）。"""
    current = [x for x in items if x.status in ("active", "pending", "resolved")]
    return {f"m{i}": x for i, x in enumerate(current, 1)}


def messages_for(
    items: Mapping[str, Item],
    user_text: str,
    answer: str,
    context: Sequence[str],
    held: Sequence[str] = (),
    state: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    known = "\n".join(
        f"{h}：{x.category}｜{x.content}｜{_STATUS_NAMES.get(x.status, x.status)}"
        + (f"｜主题：{x.data['topic']}" if x.category in (*TOPICAL, *EPISODIC) and x.data.get("topic") else "")
        for h, x in items.items()
    )
    parts = [f"已有记忆（编号：类别｜内容｜状态）：\n{known or '（无）'}"]
    if context:
        parts.append("这次会话里用户前面说过的话（只用来理解指代，不从这里摘 quote）：\n"
                     + "\n".join(context))  # fmt: skip
    if held:
        parts.append("用户前面说过、还没整理成记忆的话（也可以从这里摘 quote；开头括号里是说的那天，"
                     "句子里的日期已经写好，记这些话里的事时 content 照写那个日期，不写「今天」）：\n"
                     + "\n".join(f"用户：{x}" for x in held))  # fmt: skip
    if state:  # 记状态要用的前情（正在生病：他说"好多了"才对得上）
        parts.append("记 state 时参考（不从这里摘 quote）：\n" + "\n".join(state))
    parts.append(f"这一轮：\n用户：{user_text}\n教练：{answer[:ANSWER_CHARS] or '（无）'}")
    today = date.today()
    parts.append(f"今天是 {today.isoformat()}（周{'一二三四五六日'[today.weekday()]}）。")
    return [
        {"role": "system", "content": _PROMPT + (_state_prompt() if state is not None else "")},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def _confirm(
    raw: Mapping[str, Any], items: Mapping[str, Item], user_text: str, held: str
) -> tuple[Op | None, str]:
    """确认一条画像记忆（§154）：要按编号指向还在用的那条，原话是他说的；内容和字段照旧。"""
    target = items.get(str(raw.get("target") or ""))
    timed = target is not None and target.category == "event" and target.data.get("kind") in durations.PRIORS
    if target is None or target.status not in ("active", "pending") or (target.category not in _PROFILE and not timed):
        return None, "确认的目标不存在，或不是还在用的画像记忆"  # 估的近况他说还没结束也能确认（§457）
    quote = str(raw.get("quote") or "").strip()
    q, said = norm(quote), norm(f"{user_text}\n{held}")  # 标点、全半角不同也算同一句（复核 11-03）
    if len(q) < 2 or q not in said:
        return None, "原话片段在原文里找不到"
    if all(i > 0 and said[i - 1] in "不没别" for i in _find_all(said, q)):  # "不对"里的"对"（复核 11-03）
        return None, "他说的是不对"
    content, data = target.content, dict(target.data)
    if target.status == "pending":  # 推测的说对了：同一件事他说过的那条，内容和字段一起带上，不被顶掉（复核 11-03）
        from ironm_agent.latest import keys

        mine = keys(target)
        firm = max((x for x in items.values() if x.status == "active" and x.id != target.id
                    and x.category == target.category and keys(x) & mine),
                   key=lambda x: x.created, default=None)  # fmt: skip
        if firm is not None:
            if norm(firm.content) not in norm(content) and len(content) + len(firm.content) < MAX_CONTENT:
                content = f"{content}，{firm.content}"
            data = {**firm.data, **target.data}
            for name in ("triggers", "avoid", "codes", "gear", "custom", "days"):
                both = [*firm.data.get(name, []), *target.data.get(name, [])]
                if both:
                    data[name] = list(dict.fromkeys(both))
    return Op("confirm", target.category, content, quote, target, data=data, key=target.key or ""), ""


def _evidence(raw: Mapping[str, Any], items: Mapping[str, Item], today: date | None = None) -> tuple[Op | None, str]:
    """后来的话像是结束了 / 像是还在（§457）：只改那条估的近况的可能性，内容和从哪天算不变；
    asked：教练问过他现在怎么样（§464），只记问的日子，说的日期、更新日期都不动。"""
    target, day = items.get(str(raw.get("target") or "")), today or date.today()
    sign = raw.get("sign")
    if target is None or target.category not in ("event", "injury", "special") or target.status != "active":
        return None, "证据只给还在的近况、伤病"
    op = Op("update", target.category, target.content, target.evidence, target, False, target.until, key=target.key)
    if sign == "asked":
        return replace(op, data={**target.data, "asked": day.isoformat()}, quiet=True), ""
    if durations.kind_of(target) not in durations.PRIORS:
        return None, "这条近况的期限不是估的"
    if sign not in durations.SIGN:
        return None, "sign 只能是 ended、ongoing 或 asked"
    return replace(op, data={**target.data, **durations.hint(target, str(sign), day)}), ""


def _other_side(raw: Mapping[str, Any], target: Item, content: str, quote: str) -> bool:
    """更正的是左右（§487）：同一处、他说了另一侧，而且说的不是没有这个伤。"""
    if raw.get("corrected") is not True or target.category != "injury" or raw.get("category") not in (None, "injury"):
        return False
    parts, old = parts_in(content), str(target.data.get("side") or "")
    side = side_in(content, len(parts))
    return (old in ("左", "右") and side in ("左", "右") and side != old and said_side(side, quote)
            and set(parts) == set(target.data.get("parts") or []) and not re.search(r"没有|没事|好了|不疼", content))


def _with_side(content: str, data: Mapping[str, Any]) -> str:
    """更新时没再说左右：内容里也补上原来的（§487，以前只有字段里有）。"""
    side, parts = str(data.get("side") or ""), data.get("parts") or []
    if side not in ("左", "右") or len(parts) != 1 or re.search(r"左|右|两侧|双", content):
        return content
    m = PARTS[parts[0]].search(content)
    return content[: m.start()] + side + content[m.start() :] if m else content


def _find_all(text: str, part: str) -> list[int]:
    out, i = [], text.find(part)
    while i >= 0:
        out.append(i)
        i = text.find(part, i + 1)
    return out


def _problem(
    raw: Mapping[str, Any],
    items: Mapping[str, Item],
    user_text: str,
    answer: str,
    held: str = "",
    today: date | None = None,
    guess: bool = False,
) -> tuple[Op | None, str]:
    """guess：回答后整理记忆时为真——证据对不上的改记待确认或留着补记（§315）；作答时管家自己交的照旧退回，它当轮能改。"""
    kind = raw.get("op")
    if kind == "confirm":  # 他说还是这样、推测的说对了：确认那一条（§154）
        return _confirm(raw, items, user_text, held)
    if kind == "evidence":  # 后来的话像是结束了 / 像是还在（§457）
        return _evidence(raw, items, today)
    if kind not in ("add", "update", "resolve"):
        return None, "未知的操作"
    target = None
    if kind != "add":
        target = items.get(str(raw.get("target") or ""))
        if target is None:
            return None, "更新或解决的目标不存在"
    category = raw.get("category") or (target.category if target else None)
    if category not in CATEGORIES:
        return None, "未知的类别"
    instead = items.get(str(raw.get("instead_of") or ""))
    if (instead is not None and kind in ("add", "update") and instead.status == "active"
            and instead.category in _PROFILE and instead.category not in ("injury", "special")):  # fmt: skip
        kind, category, target = "add", "event", None  # 标了临时代替哪条：另记近况（§445、器材 §446）
    else:
        instead = None
    if category == "equipment":  # 器材先在回答里问他、确认了由保存器材的工具存（§344），这里不记、不合并
        return None, "器材不在这里记：要先在回答里问他，他确认了用保存器材的工具存"
    content = str(raw.get("content") or "").strip() or (target.content if target else "")
    if not content:
        return None, "内容是空的"
    if len(content) > MAX_CONTENT:
        return None, "内容太长"
    quote = str(raw.get("quote") or "").strip()
    if not quote and kind == "resolve" and target is not None and set(parts_in(user_text)) & set(target.data.get("parts") or []):
        quote = user_text.strip()  # 判对了只是漏写原话：他这句说到了同一处，就用他这句（§506）
    source = (answer if category == "advice"
              else f"{user_text}\n{held}\n{answer}" if category == "followup"  # 答应的事可能是教练说的
              else f"{user_text}\n{held}")  # fmt: skip
    doubt = ""
    if len(norm(quote)) < 2 or norm(quote) not in norm(source):
        doubt = "原话片段在原文里找不到"
    else:
        allowed = digits(quote, chinese=True) | (
            digits(target.content, chinese=True) if target else set()
        )
        for line in held.split("\n"):  # 原话出自留着的那句（§204）：那句开头写的哪天说的也算他说的
            if line.startswith("（") and "说的）" in line and norm(quote) in norm(line):
                allowed |= digits(line.split("说的）", 1)[0])
        if not digits(content) <= allowed:
            doubt = "内容里有原话里没有的数字"
    if doubt:  # §315：长期情况另记一条待确认（不顶掉原来那条）；近况、待跟进留着补记；建议、说好了的照旧拦
        if not guess:
            return None, doubt
        if category in ("event", "followup") and kind == "add":
            return None, f"补记：{doubt}"
        if category not in _PROFILE or kind == "resolve":
            return None, doubt
        kind, target = "add", None
    # 某一次的训练、某一顿饭不进训练水平和饮食习惯，最多是当天的近况（§109 需求 5，和 §103 一致）
    once = (
        category in _ONE_OFF_KINDS
        and kind == "add"
        and raw.get("lasting") != "long"  # 模型标了长期就听模型的（"我午饭都是自己带饭"，§444）
        and bool(_ONE_OFF.search(quote))
        and not _HABIT.search(quote)
    )
    if category not in ("advice", "followup"):
        said = f"{user_text}\n{held}\n{target.content if target else ''}"
        content = own_part(content, said, answer)
        if not content:
            return None, "内容是教练说的，不是他说的"
    inferred = (raw.get("inferred") is True or bool(doubt)) and category not in ("advice", "followup")
    if category == "injury" and not inferred and _unsaid(content, quote + (target.content if target else "")):
        inferred = True  # 左右、诊断词原话里没有（更新时原来那条里也没有，§215）：是推测的，先放着等他确认
    if category in _PROFILE_FACTS and kind == "add" and asked_in(quote, f"{user_text}\n{held}"):
        inferred = True  # 问句里带出的（"肌酐高了怎么办"）不等于他有这件事：待确认（§109 需求 2）
    if category in ("injury", "special") and raw.get("lasting") == "short":
        raw = {**raw, "lasting": "long", "recovers": True}  # 会好的伤病照记伤病，不转成只关于今天（§462）
    short = (raw.get("lasting") == "short" and category in _PROFILE) or once  # 只关于某一天、这几天
    if short or (
        category in _LONG_TERM
        and (_TEMPORARY.search(quote) if target is not None else _SURELY_TEMPORARY.search(quote))
    ):
        kind, category, target = "add", "event", None  # 临时的变化不覆盖长期记忆
    until = None
    link: dict[str, str] = {}
    if category == "advice":  # 说今天、明天、这周的建议到那天为止（§109 需求 4）；在写成日期之前看
        until = advice_until(content, today or date.today())
        during = str(raw.get("during") or "")
        event = items.get(during)
        if event is not None and event.category == "event" and event.status == "active":  # 属于哪件近况（§445）
            until = (None if event.data.get("kind") else  # 估的近况到期日是远端，不抄，跟着近况显示（§459）
                     event.until or event.created.astimezone().date() + timedelta(days=7))  # 没写到期日的近况按 7 天（§73）
            link = {"event": event.id, "event_key": event.key or ""}
        elif during == "new":  # 这一轮新记的近况：validate 里接上
            link = {"event": "new"}
        because = str(raw.get("because") or "")
        basis = items.get(because)
        if basis is not None and basis.category not in EPISODIC:  # 依据哪条情况（§453）
            link["because"] = basis.id
        elif because == "new":  # 这一轮新记的：写进库时接上
            link["because"] = "new"
    given = until_of(raw.get("until"), today)
    if category in ("event", "followup"):
        until = given or (target.until if target else None)
        if until is None and short:  # 只关于这一天：到说的那天为止
            until = today or date.today()
        if until is None and category == "followup":  # 待跟进没写哪天：一周后（§73）
            until = (today or date.today()) + timedelta(days=7)
    topic = ""
    if category in EPISODIC and kind != "resolve":  # 同一件事看模型写的主题（§321）；更新时没再写沿用原来那条的
        topic = topic_of(raw, content, quote) or (
            str(target.data.get("topic") or "") if target is not None and target.category == category else ""
        )
    if kind == "add" and category == "advice":
        older = (_same_topic(category, topic, items.values(), today or date.today()) if topic else None) or \
            same_advice(content, _untopical(items.values()) if topic else items.values())  # fmt: skip
        if older is not None:  # 同一件事（蛋白质每天多少）的新建议：取代旧的那条
            kind, target = "update", older
    ended = (category == "event" and bool(_ENDED.search(content))) or (
        category == "injury" and bool(_HEALED.search(content))
        and not _STILL.search(content) and not _STILL.search(quote)
    )  # 伤病说好了也按结束（§158）；原话是"好多了、还有点"这类好转的说法不算好了，旧伤照旧生效（§215）
    if ended and category == "event" and given is not None and given > (today or date.today()):
        ended = False  # 模型给了今天以后的新期限：还在继续，"还没结束"不当结束（§448）
    if kind == "resolve" and target is not None and _other_side(raw, target, content, quote):
        kind, raw = "update", {**raw, "corrected": False}  # "不是左膝，是右膝"：伤还在，只是换一侧（§487）
    if (kind == "resolve" and category == "injury" and target is not None and target.status != "pending"
            and (_EASING.search(content) or _EASING.search(quote))):  # fmt: skip
        kind = "update"  # 模型直接交"已解决"、原话却是好转的说法：同样按更新记（§285）；推测的说不对照旧作废（§154）
    if kind == "update" and ended:
        kind = "resolve"  # 更新成"已经结束"就是已解决
    if (
        kind == "add" and category == "event" and target is None and not ended
    ):  # 说结束的交给 validate
        day = today or date.today()
        same = (_same_topic(category, topic, items.values(), day) if topic else None) or \
            same_event(content, _untopical(items.values()) if topic else items.values(), day)  # fmt: skip
        if same is not None:  # 同一件事又说了一遍：改原来那条，不新增（§73 需求 3）
            kind, target = "update", same
            until = until or same.until
    if kind == "add" and category == "followup" and topic:
        same = _same_topic(category, topic, items.values(), today or date.today())
        if same is not None:  # 同一件回访（回答里答应的、他自己要的）：改那一条，到期日取早的（§323）
            kind, target = "update", same
            if same.until is not None and (until is None or same.until < until):
                until = same.until
    data: dict[str, Any] = {}
    key = ""
    if kind == "resolve" and target is not None:  # 结束一条：字段照旧
        data, key = dict(target.data), target.key
    elif category in STRUCTURED:  # 伤病、特殊情况带字段，和原话对不上就退回（§148）
        category, data, why = structured(category, raw, content, quote)
        if why and target is not None and target.category == "special" and target.data.get("codes") and not (raw.get("codes") or raw.get("code")):
            category, data, why = "special", {"codes": list(target.data["codes"])}, ""  # 更新同一种特殊情况，新说法里没提病名（§452）
        if why and category == "special" and not (raw.get("codes") or raw.get("code")):
            category, data, why = structured("injury", raw, content, quote)  # 不是那五种：当会好转的伤病，不丢（§462）
            if not isinstance(raw.get("recovers"), bool):
                raw = {**raw, "recovers": True}
        if why:
            return None, why
        if isinstance(raw.get("recovers"), bool):  # 会不会好转：模型判断（§452）
            data["recovers"] = raw["recovers"]
        elif target is not None and "recovers" in target.data:
            data["recovers"] = target.data["recovers"]
        if (target is not None and target.category == category and not data.get("side")
                and data.get("parts") == target.data.get("parts") and target.data.get("side")):  # fmt: skip
            # 改的是同一处、这次没说左右：沿用原来的（复核 11-03）
            data["side"] = target.data["side"]
            content = _with_side(content, data)
        key = key_of(category, data)
        side = str(data.get("side") or "")
        known_side = target is not None and target.category == category and target.data.get("side") == side
        if side and not inferred and not known_side and not said_side(side, quote):
            inferred = True  # 左右原话里没说（原来那条也不是这一侧，§215）：推测的，先放着等他确认
        same = next((x for x in items.values() if key and x.key == key
                     and x.status in ("active", "pending") and x is not target), None)  # fmt: skip
        # 同一件事（同部位同侧、同一种特殊情况）说法变了：更新那一条；一样的照旧当成已经记着了。
        # 推测的不顶掉他说过、正生效的那条（复核 11-03）：另记一条待确认
        if (kind == "add" and same is not None and norm(same.content) != norm(content)
                and not (inferred and same.status == "active")):  # fmt: skip
            kind, target = "update", same
        if kind == "update" and ended and target is not None:  # 新增撞上同一处、说的是好了：结束那一条（复核 11-04）
            kind, data, key = "resolve", dict(target.data), target.key
        if target is not None and target.category == category:  # 更新时没再交的字段沿用原来那条
            for name in ("kind", "severity", "triggers", "avoid", "codes", "since",  # 伤病（§148）
                         "per_week", "days", "minutes"):  # 可练时间（§150）
                if name not in data and name in target.data:
                    data[name] = target.data[name]
        # 术后从第一次记的那天算，更新不重新计时
        if data.get("kind") == "术后" and not data.get("since"):
            data["since"] = (today or date.today()).isoformat()
        key = key_of(category, data)  # 沿用了原来的字段（每周几次、左右）：键按最后的字段算（§150）
    elif category == "goal":  # 现在多重和目标分开（§455）：主题由模型写，只分这两种
        aspect = "体重" if str(raw.get("topic") or "").strip() == "体重" else "目标"
        data, key = {"topic": aspect}, f"goal:{aspect}"
    elif topic:  # 近况、建议写了主题（§321）
        data, key = {"topic": topic}, f"{category}:{norm(topic)}"
    elif category in TOPICAL:  # 喜好、饮食、风格：同类同主题是同一件事，新说法替换旧的（§207）
        topic = topic_of(raw, content, quote) or (
            str(target.data.get("topic") or "") if target is not None and target.category == category else ""
        )  # 更新时没再写主题：沿用原来那条的
        if topic:
            data, key = {"topic": topic}, f"{category}:{norm(topic)}"
            same = next((x for x in items.values() if x.key == key
                         and x.status in ("active", "pending") and x is not target), None)  # fmt: skip
            if (kind == "add" and same is not None and norm(same.content) != norm(content)
                    and not (inferred and same.status == "active")):  # 推测的不顶掉他说过的  # fmt: skip
                kind, target = "update", same
    again = (target is not None and target.category == "event" and (tk := durations.kind_of(target)) in durations.PRIORS
             and (target.status != "active" or durations.band(tk, durations.still(target, today or date.today())) == "over"))  # 上次多半早过了：新的一次（§464）  # fmt: skip
    # 补说以前的事：记下发生、开始的那天（§286）；更新时没再说就沿用原来那条的
    if kind != "resolve" and category not in ("advice", "followup"):
        since = since_of(raw.get("since"), today, quote)
        if since is not None:
            data = {**data, "since": since.isoformat()}
        elif target is not None and target.data.get("since") and "since" not in data and not again:
            data = {**data, "since": target.data["since"]}
        if kind == "update" and category == "injury":  # 又说起这处伤：今天还在；分不清没好还是又犯，起始日照留（§464）
            data = {**data, "seen_on": (today or date.today()).isoformat(), "seen_p": 1.0}
    if kind != "resolve" and category not in ("advice", "followup"):  # 以后才开始的事：开始那天（§451）
        starts = starts_of(raw.get("starts"), today)
        if starts is not None:
            data = {**data, "starts": starts.isoformat()}
        elif target is not None and target.data.get("starts") and "starts" not in data:
            data = {**data, "starts": target.data["starts"]}
    if category == "event" and kind != "resolve" and _guessed(raw, given, target, until, today):
        data = {**data, "guessed_until": True}  # 期限是估的：过了先当"没确认"，不悄悄丢掉（§447）
        old = target.data if target is not None and target.category == "event" else {}
        dk = raw.get("kind") if raw.get("kind") in durations.PRIORS else old.get("kind")
        if dk in durations.PRIORS:  # 按类别算还在不在（§457）：从哪天算、证据沿用原来那条，到期日由先验定
            span = str(raw.get("span") if raw.get("span") in durations.SPAN else old.get("span", "none"))
            data = {**data, "kind": dk, "span": span,
                    "seen_on": (today or date.today()).isoformat(), "seen_p": 1.0}  # 今天说的：今天还在（§464）
            start = (durations.began(target) if target is not None and old.get("kind") and not again else
                     date.fromisoformat(data["since"][:10]) if data.get("since") else today or date.today())  # fmt: skip
            data["began"] = start.isoformat()
            until = start + timedelta(days=durations.horizon(dk, span))
    if instead is not None:
        data = {**data, "instead_of": instead.id}
    if link:
        data = {**data, **link}
    if kind == "resolve" and raw.get("corrected") is True and category in _PROFILE:  # 记错了的更正也是要记住的事（§454）
        data = {**data, "corrected": True}
    content = absolute(content, today or date.today())  # "今天"写成日期（§103），数字核对在这之前
    op = Op(cast(Literal["add", "update", "resolve", "confirm"], kind), cast(Category, category), content,
            quote, target, inferred, until, data, key, doubt)  # fmt: skip
    return op, ""


# ---- 只记他说了的（spec [2026-10-23] §109）--------------------------------------------------

_CLAUSE = re.compile(r"[，,；;。]")
_ASIDE = re.compile(r"还没说|没有说|还没问|没问过")  # 记录者的旁白，不是他的情况
_CHAR = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_ONE_OFF_KINDS: frozenset[str] = frozenset({"level", "diet"})
_ONE_OFF = re.compile(
    r"今天|今早|今晚|昨天|昨晚|刚才|刚刚|这顿|这次|早上|中午|晚上|早餐|午餐|晚餐|早饭|午饭|晚饭"
)
_HABIT = re.compile(r"每天|每周|每次|一直|平时|经常|习惯|通常|总是|开始")
_PROFILE_FACTS: frozenset[str] = frozenset({"injury", "special", "goal", "level", "diet"})
_ASKING = re.compile(
    r"[？?]|吗$|(什么|哪|谁|多少|几|多久|咋)[^，。]*呢$|怎么办|怎么改善|怎么|如何|能不能|可不可以|要不要|是不是|为什么|有没有|行不行|会不会"
)  # "呢"结尾只有带疑问词才算问："麻着呢""还疼着呢"是在说（§462）


def _cover(text: str, source: str) -> float:
    chars = _CHAR.findall(text)
    return sum(c in source for c in chars) / len(chars) if chars else 1.0


def own_part(content: str, said: str, answer: str) -> str:
    """只留他说了的部分：哪一小句大半不在他的话里、却在教练的回答里，是把教练的话记成了他说的，去掉；
    "还没说"这类旁白也去掉。都去掉了返回空。"""
    keep = []
    for clause in (c.strip() for c in _CLAUSE.split(content)):
        if not clause or _ASIDE.search(clause):
            continue
        coach = _cover(clause, said) < 0.5 and _cover(clause, answer) >= 0.7
        if len(_CHAR.findall(clause)) >= 3 and coach:
            continue
        keep.append(clause)
    return "，".join(keep)


def _touches(clause: str, key: str) -> bool:
    """这一小句和原话片段有没有重合：谁包含谁，或者首尾接上至少两个字。"""
    c = norm(clause)
    if not c or not key:
        return False
    if c in key or key in c:
        return True
    return any(key.startswith(c[i:]) for i in range(1, len(c) - 1)) or any(
        key.endswith(c[:i]) for i in range(2, len(c))
    )


def asked_in(quote: str, text: str) -> bool:
    """原话片段所在的那一小句是不是在问（"肌酐含量高了怎么办""今天不是周一吗"）。
    一句话里先说了自己的情况、后面才问的（"我膝盖不好，上下楼梯会疼，还能跳绳吗"），陈述的那几小句不算（§215）。"""
    key = norm(quote)
    for sentence in re.split(r"(?<=[。！!？?\n])", text):
        if key and key in norm(sentence):
            clauses = [c for c in _CLAUSE.split(sentence) if _touches(c, key)]
            return any(_ASKING.search(c.strip()) for c in clauses or [sentence])
    return False


_TODAY_WORDS = re.compile(r"今天|今晚|今早|今日|这次|这一次|本次|当天")
_TOMORROW_WORDS = re.compile(r"明天|明早|明晚")
_WEEK_WORDS = re.compile(r"这周|本周|这一周")
_FEW_DAYS_WORDS = re.compile(r"这几天|这两天")
FEW_DAYS = 3  # "这几天"的建议到说的那天往后第几天（§444）


def advice_until(content: str, today: date) -> date | None:
    """建议说的是今天、明天、这周、这几天：到那天为止；别的不写（按 14 天过期）。"""
    if _TODAY_WORDS.search(content):
        return today
    if _TOMORROW_WORDS.search(content):
        return today + timedelta(days=1)
    if _WEEK_WORDS.search(content):
        return today + timedelta(days=6 - today.weekday())
    if _FEW_DAYS_WORDS.search(content):
        return today + timedelta(days=FEW_DAYS)
    return None


# 同一件事的建议：新的取代旧的（§109 需求 4）；只认说了具体量的几件事
_ADVICE_TOPICS = tuple(
    re.compile(p) for p in (r"蛋白", r"千卡|热量|卡路里", r"碳水", r"脂肪", r"喝水|饮水")
)


def same_advice(content: str, items: Iterable[Item]) -> Item | None:
    if not _DIGITS.search(content):
        return None
    topics = [t for t in _ADVICE_TOPICS if t.search(content)]
    for x in sorted(items, key=lambda x: x.created, reverse=True):
        if (
            x.category == "advice"
            and x.status == "active"
            and _DIGITS.search(x.content)
            and any(t.search(x.content) for t in topics)
        ):
            return x
    return None


# 近期事件的种类：同一种、还在有效期里的，算同一件事（§73：出差说 3 遍只有一条）
_EVENT_KINDS = tuple(re.compile(p) for p in (
    r"出差|酒店|外地|回老家", r"旅游|旅行|度假",
    r"感冒|发烧|咳嗽|生病|病了|拉肚子|嗓子|不舒服|难受|肚子|身体",
    r"加班|很忙|太忙|没空|没时间", r"失眠|没睡好|睡不好|熬夜", r"经期|月经|生理期",
))  # fmt: skip


def _same_kind(a: str, b: str) -> bool:
    return any(k.search(a) and k.search(b) for k in _EVENT_KINDS)


def same_event(content: str, items: Iterable[Item], today: date) -> Item | None:
    """已有的、还在有效期里的同一种近期事件（出差、生病、忙……）；没有就是 None。"""
    kinds = [k for k in _EVENT_KINDS if k.search(content)]
    if not kinds:
        return None
    for x in items:
        if x.category != "event" or x.status != "active":
            continue
        if x.until is not None and x.until < today:
            continue
        if x.until is None and (today - x.created.astimezone().date()).days > 7:
            continue
        if any(k.search(x.content) for k in kinds):
            return x
    return None


def _guessed(raw: Mapping[str, Any], given: date | None, target: Item | None, until: date | None,
             today: date | None) -> bool:
    """近况的期限是不是估的（§447）：这次写了日子看模型标的 until_by，没写就沿用原来那条；
    都没有的按 7 天兜底，也是估的；只关于今天的不算。"""
    if given is not None:
        return raw.get("until_by") != "said"
    if target is not None and target.category == "event" and target.until is not None and target.until == until:
        return bool(target.data.get("guessed_until"))
    return until is None or until > (today or date.today())


def until_of(raw: Any, today: date | None = None) -> date | None:
    """近况的到期日：今天到 UNTIL_DAYS 天以内的日期才认，别的当作没写。"""
    try:
        day = date.fromisoformat(str(raw or "").strip()[:10])
    except ValueError:
        return None
    today = today or date.today()
    return day if today <= day <= today + timedelta(days=UNTIL_DAYS) else None


SINCE_DAYS = 3 * 365  # 补说的事最早认到几年前（§286）
# 原话里要说了是哪天、哪段时间（§286）：没说的日子不认，免得模型自己定一个
_WHEN = re.compile(
    r"上周|上个?星期|上个?礼拜|上个?月|上上|去年|前年|前天|昨天|昨晚|大前天|[一二三四五六七八九十两几\d]+\s*(?:天|周|个?星期|个?礼拜|个?月|年)(?:以?前|之前)|"
    r"周[一二三四五六日天]|星期[一二三四五六日天]|礼拜[一二三四五六日天]|\d+\s*[号日]|\d+\s*月|[一二三四五六七八九十]+月|年初|年底|月初|月底|开年|春节|国庆|那天|那次"
)


STARTS_DAYS = 90  # 以后才开始的事最远记多久以后的


def starts_of(raw: Any, today: date | None) -> date | None:
    """以后才开始的事哪天开始（§451）：今天以后、STARTS_DAYS 天以内才认，别的当作没写。由模型判断，不看字面。"""
    try:
        day = date.fromisoformat(str(raw or "").strip()[:10])
    except ValueError:
        return None
    today = today or date.today()
    return day if today < day <= today + timedelta(days=STARTS_DAYS) else None


def since_of(raw: Any, today: date | None, quote: str) -> date | None:
    """补说的事发生、开始的那天（§286）：今天以前、不早于几年前，原话里说了是哪天哪段时间才认；别的当作没写。"""
    try:
        day = date.fromisoformat(str(raw or "").strip()[:10])
    except ValueError:
        return None
    today = today or date.today()
    if not (today - timedelta(days=SINCE_DAYS) <= day < today) or not _WHEN.search(quote):
        return None
    return day


_DIAGNOSIS = re.compile(r"半月板|韧带|撕裂|损伤|骨折|劳损|突出|错位|积液|炎")


def _unsaid(content: str, quote: str) -> bool:
    """伤病内容里的左右和诊断词有没有不在原话里的。"""
    words = [s for s in ("左", "右") if s in content] + _DIAGNOSIS.findall(content)
    return any(w not in quote for w in words)


def validate(
    raw: Mapping[str, Any] | None,
    items: Mapping[str, Item],
    user_text: str,
    answer: str,
    held: Sequence[str] = (),
    today: date | None = None,
    guess: bool = False,
) -> tuple[list[Op], list[str]]:
    """核对模型给出的操作，返回通过的操作与被拒的原因。guess 见 _problem（§315）。"""
    ops_raw = raw.get("ops") if raw else None
    if not isinstance(ops_raw, list):
        return [], ["输出不是规定格式的 JSON"]
    ops: list[Op] = []
    rejected: list[str] = []
    touched: set[str] = set()
    for one in sorted(ops_raw[: MAX_OPS * 2], key=lambda x: isinstance(x, Mapping) and x.get("sign") == "asked"):
        if not isinstance(one, Mapping):
            rejected.append("操作不是对象")
            continue
        op, problem = _problem(one, items, user_text, answer, "\n".join(held), today, guess)
        if op is None:
            rejected.append(problem)
            continue
        if op.quiet and any(o.target is op.target for o in ops):
            continue  # 他这一轮自己说到了这条：按他说的，不用记问过（§464）
        twin = next((i for i, o in enumerate(ops)
                     if op.key and o.key == op.key and o.op not in ("resolve", "confirm")), None)  # fmt: skip
        if (
            twin is not None and op.op not in ("resolve", "confirm")
        ):  # 同一轮同一件事交了两条：合成一条（复核 11-03）
            first = ops[twin]
            if first.target is not None and op.target is not None and first.target is not op.target:
                rejected.append("同一件事交了两条，改的不是同一条")
                continue
            merged = {**first.data, **op.data}
            for name in ("triggers", "avoid", "codes", "gear", "custom", "days"):
                both = [*first.data.get(name, []), *op.data.get(name, [])]
                if both:
                    merged[name] = list(dict.fromkeys(both))
            # 他说的那条为准（推测的不顶掉他说的）；两条都是他说的，以后一条为准；都是推测才算推测（复核 11-03）
            keep = op if (not op.inferred or first.inferred) else first
            target = first.target or op.target
            if target is not None and target.id not in touched:
                touched.add(target.id)
            content = joined(first.content, op.content) if first.inferred == op.inferred else keep.content
            ops[twin] = replace(keep, op="update" if target is not None else "add", target=target, content=content,
                                data=merged, inferred=first.inferred and op.inferred)  # fmt: skip
            continue
        if op.target is not None and op.op != "confirm":  # 确认不占这一条：同一轮还能接着改（复核 11-03）
            if op.target.id in touched:
                rejected.append("同一条记忆改了两次")
                continue
            touched.add(op.target.id)
        seen = [(x.category, x.content) for x in items.values()]
        seen += [(o.category, o.content) for o in ops if o.op == "add"]
        if op.op == "add" and any(
            c == op.category and norm(t) == norm(op.content) for c, t in seen
        ):
            same = next((x for x in items.values() if x.category == op.category and x.category in _PROFILE
                         and x.status in ("active", "pending") and norm(x.content) == norm(op.content)
                         and x.id not in touched), None)  # fmt: skip
            if same is not None and not op.inferred:  # 原样又说了一遍：算确认那一条（§154）
                ops.append(Op("confirm", same.category, same.content, op.quote, same,
                              data=dict(same.data), key=same.key))  # fmt: skip
            continue  # 已经记着了，不重复
        if (
            op.op == "add"
            and op.category == "event"
            and any(
                o.op == "add" and o.category == "event" and _same_kind(o.content, op.content)
                for o in ops
            )
        ):
            continue  # 同一轮里同一类近期事件只记一条（§103：同一次发烧记了两条）
        if op.category == "advice" and sum(o.category == "advice" for o in ops) >= MAX_ADVICE:
            rejected.append("给过的建议超过每轮上限")
            continue
        if (op.op == "add" and op.category == "event" and _ENDED.search(op.content)
                and not (op.until is not None and op.until > (today or date.today()))):  # 带新期限的是还在继续（§448）
            # 说的是结束、好了、取消了：关掉同一类还在生效的近况和待跟进，不新增"已结束"（§109 需求 3）
            for x in items.values():
                if (x.category in ("event", "followup") and x.status == "active" and x.id not in touched
                        and (_same_kind(x.content, op.content) or (op.key and x.key == op.key))):  # fmt: skip
                    touched.add(x.id)
                    ops.append(Op("resolve", x.category, op.content, op.quote, x))
            continue
        ops += _one_per_code(op, items, touched)
    ops = _tie_advice(ops, items, touched, today or date.today())
    changed = {o.target.id for o in ops if o.target is not None and o.op != "confirm"}
    kept: list[Op] = []
    for o in ops:  # 同一条这一轮已经改了、结束了，或确认了两次：确认不再另算
        if o.op == "confirm" and o.target is not None:
            if o.target.id in changed:
                continue
            changed.add(o.target.id)
        kept.append(o)
    kept.sort(key=lambda o: o.op == "confirm")  # 确认排在最后：超过上限时先丢确认，不丢新说的（复核 11-03）
    return kept[:MAX_OPS], rejected


def _tie_advice(ops: list[Op], items: Mapping[str, Item], touched: set[str], today: date) -> list[Op]:
    """建议跟着所属的近况（§445）：属于这一轮新记的近况的，期限跟它；近况这一轮结束了，属于它的建议一起结束。"""
    new_event = next((o for o in ops if o.category == "event" and o.op in ("add", "update")), None)
    out = []
    for o in ops:
        if o.category == "advice" and o.data.get("event") == "new":
            data = {k: v for k, v in o.data.items() if k != "event"}
            if new_event is not None:
                data["event_key"] = new_event.key
                until = None if new_event.data.get("kind") else new_event.until or today + timedelta(days=7)  # §459、§73
                o = replace(o, until=until, data=data)
            else:
                o = replace(o, data=data)
        out.append(o)
    for ended in [o.target for o in out if o.op == "resolve" and o.target is not None and o.target.category != "advice"]:
        for x in items.values():
            if (x.category == "advice" and x.status == "active" and x.id not in touched
                    and (x.data.get("because") == ended.id  # 依据被推翻、结束（§453）
                         or (ended.category == "event" and (x.data.get("event") == ended.id
                             or (ended.key and x.data.get("event_key") == ended.key))))):  # fmt: skip
                touched.add(x.id)
                out.append(Op("resolve", "advice", x.content, x.evidence, x))
    return out


def joined(first: str, second: str) -> str:
    """同一件事的两种说法接成一句（§318）：一句已经包含另一句的取长的。"""
    a, b = norm(first), norm(second)
    if b in a:
        return first
    if a in b:
        return second
    return f"{first.rstrip('。；，')}；{second}"


def _one_per_code(op: Op, items: Mapping[str, Item], touched: set[str]) -> list[Op]:
    """一句话里说了几种特殊情况（"有糖尿病和高血压"）：一种一条，各自按代码更新（复核 11-03），
    免得以后单说"高血压控制住了"时把糖尿病一起盖掉。"""
    codes = list(op.data.get("codes") or [])
    if op.category != "special" or op.op != "add" or len(codes) < 2:
        return [op]
    out = []
    for code in codes:
        key = f"special:{code}"
        same = next((x for x in items.values() if x.key == key and x.status in ("active", "pending")
                     and x.id not in touched), None)  # fmt: skip
        if same is not None and norm(same.content) == norm(op.content):
            continue  # 已经记着了
        if same is not None and not (op.inferred and same.status == "active"):
            touched.add(same.id)
            out.append(replace(op, op="update", target=same, data={"codes": [code]}, key=key))
        else:
            out.append(replace(op, data={"codes": [code]}, key=key))
    return out


_HEALED = re.compile(r"好了|已好|不疼了|不痛了|恢复了|痊愈|没事了")
_STILL = re.compile(r"还|仍|但|有点|偶尔|没好|不太|很多|好多|多了|一些|一点|些|几成|成|差不多|大部分|基本")  # 好转不是好了（复核 11-04）
# 模型交"已解决"时认好转（§285）：只认明确的好转说法——"一点问题都没有""一点都不疼"是好了，不能按"一点"留着
_EASING = re.compile(
    r"好多了|好些|好一些|好一点|好点了|减轻|轻多了|还有点|还会|还是|还疼|还痛|仍然|偶尔|有时候|没完全|没好全|不太疼|"
    r"差不多|基本|大部分|几成|七八成"
)
_ENDED = re.compile(
    r"结束|取消|好了|已好|痊愈|不疼了|不痛了|没事了|恢复了|身体恢复|已恢复|恢复正常|不出差|回来了|不再"
)


def changes_of(ops: Sequence[Op], at: datetime | None = None) -> list[Change]:
    """把核对过的操作变成存储上的改动：改动原来那条 = 旧的标为被取代 + 新增一条。"""
    at = at or now()
    out: list[Change] = []
    ids = [new_id() for _ in ops]
    basis = next((i for i, o in zip(ids, ops, strict=True) if o.op in ("add", "update") and o.category not in EPISODIC), None)
    for item_id, op in zip(ids, ops, strict=True):
        if op.target is not None and op.op == "confirm" and op.target.status != "pending":
            out.append(Change("status", id=op.target.id, status="active"))  # 还是这样：更新日期改成今天（§154）
            continue
        if (op.target is not None and op.op == "resolve" and op.target.status == "pending"
                and op.category in _PROFILE):  # fmt: skip
            out.append(Change("status", id=op.target.id, status="superseded"))  # 推测的说不对：作废
            continue
        origin: Origin = (
            "advice" if op.category == "advice" else ("inferred" if op.inferred else "said")
        )
        status: Status = (  # 推测的他说对了：记成他说的，原话换成他这句（§154）
            "resolved" if op.op == "resolve" else ("pending" if op.inferred else "active")
        )
        if op.target is not None:
            out.append(Change("status", id=op.target.id, status="superseded"))
        if op.quiet and op.target is not None:
            out.append(Change("insert", item=replace(op.target, id=item_id, supersedes=op.target.id, data=op.data)))
            continue
        data = op.data
        if data.get("because") == "new":  # 依据这一轮新记的情况（§453）；没有就不留链接
            data = {k: v for k, v in data.items() if k != "because"} | ({"because": basis} if basis else {})
        item = Item(item_id, op.category, op.content, op.quote, origin, status, at, at,
                    op.target.id if op.target else None, op.until, data, op.key)  # fmt: skip
        out.append(Change("insert", item=item))
    return out


async def extract(
    llm: LLM,
    items: Sequence[Item],
    user_text: str,
    answer: str,
    context: Sequence[str] = (),
    held: Sequence[str] = (),
    state: Sequence[str] | None = None,
) -> Extraction:
    """调一次模型提取这一轮的记忆；模型不可用或输出不对时返回空结果，不向外抛。

    held：前面没记下、先留着的用户原话（§204），原话片段也可以出自这里。
    state：给了（空列表也算）就让模型在同一次调用里把他说的今天的状态也交出来（§207），放在结果的 state 里，
    由调用的地方照 §163 的规则写；不给时提示词和原来一样。
    """
    known = handles(items)
    try:
        reply = await llm.chat("memory", messages_for(known, user_text, answer, context, held, state),
                               json_mode=True)  # fmt: skip
    except ModelUnavailable as e:
        return Extraction(failed=f"模型不可用：{e}")
    raw = parse_json(reply.content)
    if not isinstance(raw, Mapping) or not isinstance(raw.get("ops"), list):
        return Extraction(rejected=["输出不是规定格式的 JSON"], failed="输出不是规定格式")  # 这句留着下次补记（§204）
    ops, rejected = validate(raw, known, user_text, answer, held, guess=True)  # 回答后整理：对不上的改记待确认（§315）
    if rejected:
        _log.info("memory ops rejected: %s", json.dumps(rejected, ensure_ascii=False))
    changes = changes_of(ops)
    guesses = {o.target.id for o in ops if o.op == "confirm" and o.target is not None and o.target.status == "pending"}
    confirmed = {c.item.id for c in changes if c.item is not None and c.item.supersedes in guesses}
    told = raw.get("state") if state is not None else None
    said = {k: v for k, v in told.items() if v not in (None, "", [])} if isinstance(told, Mapping) else {}
    return Extraction(changes, rejected, confirmed=confirmed, state=said,
                      doubted=sum(1 for o in ops if o.doubt),
                      retry=any(r.startswith("补记：") for r in rejected))  # §315

