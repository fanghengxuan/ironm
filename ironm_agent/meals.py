"""饮食记录与推荐（spec [2026-10-23] §13）。

- 饮食记录：照片加一句描述，由营养（看图的模型）估算热量和三大营养素，规则核对热量与营养素是否对得上；
- 推荐饮食：营养按目标、今天还差多少、天气、身体状态、胃口、饮食限制推荐一餐，规则核对不超出额度太多；
- 减脂餐：常见搭配（meals.yaml，Claude 整理，待审定），可以一键记为这一餐。

记录和照片只属于本人，用 mirobody 的加密函数加密存储；日志只记次数和错误类型，不记内容。
"""

from __future__ import annotations

import base64
import json
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ironm_agent.common import ContractModel
from ironm_agent.ddl import run_ddl
from ironm_agent.llm import LLM, ModelUnavailable, parse_json
from ironm_agent.yamlfile import load_yaml

_log = logging.getLogger("ironm_agent.meals")

PRESETS_PATH = Path(__file__).with_name("meals.yaml")
MAX_PHOTO_BYTES = 5 * 1024 * 1024
KCAL_TOLERANCE = 0.2  # 热量和"蛋白质×4 + 碳水×4 + 脂肪×9"相差超过 20% 时，按营养素重算
OVER_REMAINING = 1.2  # 推荐一餐的热量超过今天剩余额度的 1.2 倍（且多出 100 千卡以上）就退回

type MealKind = Literal["早餐", "午餐", "晚餐", "加餐", "夜宵", "练前", "练后"]
type Appetite = Literal["清淡", "正常", "很饿"]
# 覆盖全天的餐次；同一种餐可以记多条（§247、§264，取代 §43 的只留一条）
MEAL_KINDS: tuple[MealKind, ...] = ("早餐", "午餐", "晚餐", "加餐", "夜宵", "练前", "练后")


class Macros(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kcal: float = Field(ge=0, le=5000)
    protein_g: float = Field(ge=0, le=400)
    carbs_g: float = Field(ge=0, le=800)
    fat_g: float = Field(ge=0, le=400)

    def from_macros(self) -> float:
        return self.protein_g * 4 + self.carbs_g * 4 + self.fat_g * 9

    def reconciled(self) -> tuple[Macros, bool]:
        """热量和三大营养素对不上时，按营养素重算热量（返回是否改过）。"""
        calc = self.from_macros()
        if calc and abs(self.kcal - calc) > KCAL_TOLERANCE * calc:
            return self.model_copy(update={"kcal": round(calc)}), True
        return self, False

    def rounded(self) -> Macros:
        return Macros(
            kcal=round(self.kcal),
            protein_g=round(self.protein_g),
            carbs_g=round(self.carbs_g),
            fat_g=round(self.fat_g),
        )


class FoodLine(BaseModel):
    """一餐里的一样食物（§118）：库里有的按库算；库里没有的按模型给的每 100 克估值（est100）算。"""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=30)
    grams: float = Field(gt=0, le=3000)
    oil: Literal["少油", "正常", "多油"] = "正常"
    food_id: str | None = None
    est100: Macros | None = None  # 库里没有时模型估的每 100 克
    dish: bool = False  # 菜品（有油量可改）
    macros: Macros
    # 按份记（§360）：一份叫什么、多少克，按份估的还是称过的；以前的记录没有
    unit: str = Field(default="", max_length=6)
    unit_g: float = Field(default=0, ge=0, le=3000)
    how: Literal["", "按份", "称重", "自填"] = ""  # 自填（§555）：他自己写的一份多少千卡，没有克数
    box: list[int] | None = None  # 在照片里的位置 [左, 上, 右, 下]，按宽高的千分比（§466）；认的时候给，以前的记录没有


def food_line(
    name: str,
    grams: float,
    oil: str = "正常",
    food_id: str | None = None,
    est100: Macros | None = None,
    how: str = "",
    unit: str = "份",
    unit_g: float = 0,
) -> FoodLine:
    """按食物库算一样食物；库里找不到又没有估值时报 KeyError。unit、unit_g 只给库里没有的用（库里的按库）。"""
    from ironm_agent.foods import by_id, find

    food = by_id().get(food_id) if food_id else find(name)
    oil = oil if oil in ("少油", "正常", "多油") else "正常"
    grams = round(float(grams))
    if food is not None:
        n = food.nutrition(grams, oil)
        m = Macros(kcal=n.kcal, protein_g=n.protein_g, carbs_g=n.carbs_g, fat_g=n.fat_g).rounded()
        return FoodLine(name=food.name, grams=grams, oil=oil if food.dish else "正常", food_id=food.id,
                        dish=food.dish, macros=m, unit=food.unit, unit_g=food.unit_g, how=how)  # fmt: skip
    if est100 is None:
        raise KeyError(name)
    return est_line(name, grams, est100, how, unit, unit_g)


def ingredient_only(name: str) -> bool:
    """库里没有这道菜，只是名字里带着库里一样原料（牛肉番茄汤面→瘦牛肉（生））：不能拿那样原料顶替（§360、§531）。"""
    from ironm_agent.foods import find

    food = find(name)
    return food is not None and not food.dish and find(name, near=False) is None


def est_line(name: str, grams: float, est100: Macros, how: str = "", unit: str = "份", unit_g: float = 0) -> FoodLine:
    """库里没有的一样：按估的每 100 克算，不再到库里找。"""
    grams = round(float(grams))
    k = grams / 100
    m = Macros(kcal=est100.kcal * k, protein_g=est100.protein_g * k, carbs_g=est100.carbs_g * k,
               fat_g=est100.fat_g * k).rounded()  # fmt: skip
    return FoodLine(name=name[:30], grams=grams, oil="正常", est100=est100, macros=m,
                    unit=unit, unit_g=round(unit_g, 1), how=how)  # fmt: skip


def sum_lines(lines: Sequence[FoodLine]) -> Macros:
    return Macros(
        kcal=round(sum(x.macros.kcal for x in lines)),
        protein_g=round(sum(x.macros.protein_g for x in lines)),
        carbs_g=round(sum(x.macros.carbs_g for x in lines)),
        fat_g=round(sum(x.macros.fat_g for x in lines)),
    )


def line_text(x: FoodLine) -> str:
    if x.how == "自填" and x.unit_g:
        return f"{x.name} {round(x.grams / x.unit_g, 1):g} 份（自己填的热量）"
    return f"{x.name} {x.grams:g} 克" + (f"（{x.oil}）" if x.oil != "正常" else "")


class Meal(BaseModel):
    """一条饮食记录。"""

    model_config = ConfigDict(extra="ignore")

    kind: MealKind = "午餐"
    name: str = Field(min_length=1, max_length=40)
    items: list[str] = Field(default_factory=list, max_length=12)
    macros: Macros
    # 逐样食物（§118），以前的记录没有
    foods: list[FoodLine] = Field(default_factory=list, max_length=12)
    image_key: str = Field(default="", max_length=60)  # 从食谱、减脂餐记的：用它的配图（§119）
    estimated: bool = True  # 照片和描述估算的（减脂餐列表里的也是估算）
    confidence: str = ""  # 低 / 中 / 高
    note: str = Field(default="", max_length=120)
    said: str = Field(default="", max_length=120)  # 用户的描述
    at: str = Field(default="", pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")  # 几点吃的（§247），以前的记录没有
    via: str = Field(default="", max_length=8)  # 怎么记的：照片、页面、对话、推荐、食谱（§336 需求 9），以前的记录没有


def meal_image(meal: Meal) -> dict[str, Any] | None:
    """这一餐的配图（§119）：从食谱、减脂餐记的用它的图；否则用分量最大、有图的那样食物的图。"""
    from ironm_agent.food_images import image_for

    if meal.image_key and (im := image_for(meal.image_key)):
        return im
    for x in sorted(meal.foods, key=lambda f: -f.grams):
        if x.food_id and (im := image_for(f"food:{x.food_id}")):
            return im
    return None


def meal_from(kind: MealKind, name: str, lines: Sequence[FoodLine], **extra: Any) -> Meal:
    """按逐样食物拼一条记录：整餐营养是各样加起来。"""
    note = extra.pop("note", "")
    if guess := "、".join(x.name for x in lines if x.est100 is not None and x.how != "自填"):
        note = "；".join(s for s in (note, f"库里没有，按估算：{guess}") if s)
    return Meal(kind=kind, name=name[:40] or "这一餐", items=[line_text(x) for x in lines],
                macros=sum_lines(lines), foods=list(lines), note=note[:120], **extra)  # fmt: skip


# ---- 估算 -----------------------------------------------------------------------------------

_ESTIMATE = """你是健身管家 IronM，根据用户拍的照片和描述，说出这一餐吃了哪几样、各多少。

做法：
1. 一道菜记一行，按整道菜认（扬州炒饭、宫保鸡丁、牛肉面），不要拆成米饭、鸡蛋、肉、油这些原料；分开盛的才各记一行（一碗米饭、一杯饮料、一个水果）。
2. 名字尽量用下面库里的叫法；认不出具体是哪道时写最接近的常见菜名。菜名带"饭"的（扬州炒饭、卤肉饭、黄焖鸡米饭）已经含米饭，不另记米饭。
3. 分量：库里按个、块、杯这类记的，在 count 写几个（可以写 0.5）；按份、碗、盘记的，在 portion 写小份、一份、大份（一份是一个人一顿的常见量），吃了一半写半份。描述里说的量（"吃了一半"）优先于照片。便当、分格餐盒、食堂餐盘里的一小格不是一份：不写 portion，只在 grams 写这一小格看到的克数（论个的照旧写 count）。
4. 每行再写 grams（你看到的这一样大约多少克）和 per100（每 100 克营养，炒菜连油算），库里没有这道菜时用。
5. 炒菜、外卖菜写油量：少油、正常、多油；看不出就写正常。不用你算热量，系统按食物库算。
6. 拿不准的地方写进 note，一句话，是给用户看的：别写 portion、grams 这类字段名，也别讲怎么填的；照片里不是食物或看不清时，confidence 写"低"并在 note 里说明。
7. 有照片时每行写 box：这一样在照片里的位置 [左, 上, 右, 下]，按照片宽、高的千分比（0–1000）；描述里说的、照片里看不到的不写。

库里的叫法（按什么记）：
〔库〕

只输出 JSON：{"name": "这一餐的简短名字", "foods": [{"name": "扬州炒饭", "portion": "一份", "grams": 350, "oil": "正常", "box": [80, 120, 620, 900], "per100": {"kcal": 185, "protein_g": 6, "carbs_g": 26, "fat_g": 6.5}}, {"name": "茶叶蛋", "count": 2, "grams": 100, "per100": {"kcal": 150, "protein_g": 12.5, "carbs_g": 2, "fat_g": 10}}], "confidence": "低/中/高", "note": "拿不准的地方"}"""
_RAW = re.compile(r"[（(][^）)]*生")  # 生的原料不给：照片里是做好的
COUNTED = frozenset({"个", "块", "根", "片", "只", "串", "条", "张", "颗", "瓣", "段", "杯", "盒", "罐", "瓶", "包", "小包", "勺", "把",
                     "袋", "粒", "枚", "支", "听"})  # 论个记；页面 app.js 里有同一份
TIERS = {"小": 0.7, "一": 1.0, "大": 1.4, "半": 0.5}  # 小份、一份、大份（§360）；吃了一半的写半份


@cache
def _prompt() -> str:
    from ironm_agent.foods import foods

    by_unit: dict[str, list[str]] = {}
    for f in foods():
        if not f.exact and not _RAW.search(f.name):
            by_unit.setdefault(f.unit, []).append(f.name)
    return _ESTIMATE.replace("〔库〕", "\n".join(f"按{u}：{'、'.join(ns)}" for u, ns in by_unit.items()))


async def estimate(
    llm: LLM, said: str, kind: MealKind, image: Mapping[str, Any] | None = None
) -> Meal | None:
    """照片加描述 → 一条估算的记录；模型不可用或输出不合格时返回 None。"""
    text = f"这一餐：{kind}。用户的描述：{said or '（没写描述，只看照片）'}"
    content: str | list[Any] = [{"type": "text", "text": text}, image] if image else text
    try:
        reply = await llm.chat(
            "expert",
            [{"role": "system", "content": _prompt()}, {"role": "user", "content": content}],
            json_mode=True,
        )
    except ModelUnavailable:
        return None
    raw = parse_json(reply.content) or {}
    lines = _lines(raw.get("foods"))
    if lines:  # 模型只认食物和分量，营养由食物库算（§118）
        return meal_from(kind, str(raw.get("name") or said or "这一餐"), lines,
                         confidence=str(raw.get("confidence") or "")[:4],
                         note=str(raw.get("note") or ""), said=said[:120])  # fmt: skip
    try:  # 没给逐样食物时照旧用它估的整餐营养
        macros, changed = Macros.model_validate(raw).reconciled()
        note = str(raw.get("note") or "")
        if changed:
            note = (note + "；" if note else "") + "热量按营养素重新算过"
        return Meal(
            kind=kind,
            name=str(raw.get("name") or said or "这一餐")[:40],
            items=[str(x)[:40] for x in (raw.get("items") or [])][:12],
            macros=macros.rounded(),
            confidence=str(raw.get("confidence") or "")[:4],
            note=note[:120],
            said=said[:120],
        )
    except ValidationError:
        return None


def _num(v: Any) -> float:
    try:
        return max(0.0, float(v or 0))
    except (TypeError, ValueError):
        return 0.0


def _servings(x: Mapping[str, Any], unit: str) -> float | None:
    """模型给的分量（§360）→ 一份的几倍；没给能用的时 None（照旧用它估的克数）。"""
    count, portion = _num(x.get("count")), str(x.get("portion") or "")
    if unit == "克":
        return None
    if unit in COUNTED:
        return min(20.0, max(0.5, round(count * 2) / 2)) if count else None
    if portion[:1] in TIERS:
        return TIERS[portion[:1]]
    # 按碗按份的只信 3 以内（两碗饭）：更大的多半是在数个数（12 个饺子）
    return round(count * 2) / 2 if 0 < count <= 3 else None


def photo_box(v: Any) -> list[int] | None:
    """模型给的位置 → [左, 上, 右, 下] 千分比；不像样的不要（§466）。"""
    try:
        b = [round(float(x)) for x in v] if isinstance(v, list) and len(v) == 4 else None
    except (TypeError, ValueError):
        return None
    return b if b and all(0 <= x <= 1000 for x in b) and b[0] < b[2] and b[1] < b[3] else None


def _lines(raw: Any) -> list[FoodLine]:
    """模型给的逐样食物 → 按库算好的：库里有的按份算克数，没有的按它估的克数和每 100 克；不合理的跳过。"""
    from ironm_agent.foods import find

    out: list[FoodLine] = []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not str(x.get("name") or "").strip():
            continue
        name, oil, grams = str(x["name"]), str(x.get("oil") or "正常"), _num(x.get("grams"))
        try:
            est = Macros.model_validate(x["per100"]).reconciled()[0] if isinstance(x.get("per100"), dict) else None
            food = find(name)
            if est is not None and ingredient_only(name):
                food = None  # 库里没有的菜只是名字里带着一样原料（外婆菜炒肉末→猪肉末）：整道按估值算，不落到单样原料（§360）
            if food is not None:
                n = _servings(x, food.unit)
                grams = min(3000.0, n * food.unit_g) if n else grams
                if 0 < grams <= 3000:
                    out.append(food_line(name, grams, oil, food_id=food.id, how="按份" if n else "").model_copy(update={"box": photo_box(x.get("box"))}))
                continue
            counted = _num(x.get("count")) > 0
            n = _servings(x, "个" if counted else "份")
            if est is not None and 0 < grams <= 3000:
                line = est_line(name, grams, est, "按份" if n else "", "个" if counted else "份", min(3000.0, grams / n if n else grams))
                out.append(line.model_copy(update={"box": photo_box(x.get("box"))}))
        except (KeyError, ValueError, ValidationError):
            continue
    return out[:12]


# ---- 推荐 -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class DayContext:
    """推荐一餐时要考虑的情况（都已经是给人看的短句，不含原始健康数据）。"""

    kind: MealKind
    appetite: Appetite
    goal: str = ""  # 目标
    target: Macros | None = None  # 今日目标
    eaten: Macros | None = None  # 今天已经吃的
    weather: str = ""  # 天气与对训练的影响
    state: str = ""  # 今天的身体数据（数值和与他平时的差，不定级，§182）
    limits: tuple[str, ...] = ()  # 饮食限制与喜好（来自记忆）
    trained_today: bool = False

    def remaining(self) -> Macros | None:
        if self.target is None:
            return None
        e = self.eaten or Macros(kcal=0, protein_g=0, carbs_g=0, fat_g=0)
        return Macros(
            kcal=max(0.0, self.target.kcal - e.kcal),
            protein_g=max(0.0, self.target.protein_g - e.protein_g),
            carbs_g=0,
            fat_g=0,
        )

    def text(self) -> str:
        lines = [f"这一餐：{self.kind}；胃口：{self.appetite}"]
        if self.goal:
            lines.append(f"目标：{self.goal}")
        rest = self.remaining()
        if self.target is not None and rest is not None:
            lines.append(
                f"今日目标：热量约 {self.target.kcal:.0f} 千卡、蛋白质 {self.target.protein_g:.0f} 克；"
                f"今天还剩：热量约 {rest.kcal:.0f} 千卡、蛋白质约 {rest.protein_g:.0f} 克"
            )
        if self.state:
            lines.append(self.state)
        if self.weather:
            lines.append(self.weather)
        if self.trained_today:
            lines.append("今天已经练过")
        if self.limits:
            lines.append("饮食限制与喜好（一定要照顾）：" + "；".join(self.limits))
        return "\n".join(lines)


class Dish(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=30)
    amount: str = Field(default="", max_length=30)
    kcal: float = Field(ge=0, le=3000)
    protein_g: float = Field(ge=0, le=300)
    carbs_g: float = Field(ge=0, le=500)
    fat_g: float = Field(ge=0, le=300)


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1, max_length=30)
    why: str = Field(default="", max_length=200)
    dishes: list[Dish] = Field(min_length=1, max_length=8)
    tips: str = Field(default="", max_length=120)

    def total(self) -> Macros:
        return Macros(
            kcal=round(sum(d.kcal for d in self.dishes)),
            protein_g=round(sum(d.protein_g for d in self.dishes)),
            carbs_g=round(sum(d.carbs_g for d in self.dishes)),
            fat_g=round(sum(d.fat_g for d in self.dishes)),
        )


_RECOMMEND = """你是健身管家 IronM，给用户推荐这一餐吃什么。

要求：
1. 先满足目标：今天还缺的蛋白质尽量在这一餐补上一部分；热量不要超出今天剩下的额度。
2. 按胃口调整：想吃清淡就少油少辣、汤和蒸煮为主；很饿就选饱腹感强的（蛋白质、蔬菜、粗粮多一些），总热量仍然在额度内。
3. 按天气调整：天热选清爽、补水多的，天冷选热乎的；睡眠、心率比他平时差得多，或者他说累、不舒服时选好消化的。
4. 一定照顾饮食限制与喜好（比如乳糖不耐就不用牛奶）。
5. 推荐在中国常见、容易买到或做的饭菜，一个人一餐 2–4 样就够；每道写清分量，并估算热量、蛋白质、碳水、脂肪（蛋白质 × 4 + 碳水 × 4 + 脂肪 × 9 ≈ 热量）。
6. why 用一两句话说明为什么这样推荐（提到目标、胃口、天气或状态里起作用的那几条）。

只输出 JSON：{"title": "推荐的名字", "why": "为什么", "dishes": [{"name": "", "amount": "", "kcal": 0, "protein_g": 0, "carbs_g": 0, "fat_g": 0}], "tips": "一句吃法上的提醒"}"""


_LIMITS = {"title": 30, "why": 200, "tips": 120, "name": 30, "amount": 30}


def _clip(raw: Any) -> Any:
    """模型写的推荐常常某段字多一点、菜多一两道：截短，而不是整份作废。"""
    if isinstance(raw, dict):
        out = {}
        for k, v in raw.items():
            if isinstance(v, str) and k in _LIMITS:
                v = v.strip()[: _LIMITS[k]]
            elif k == "dishes" and isinstance(v, list):
                v = v[:8]
            out[k] = _clip(v)
        return out
    if isinstance(raw, list):
        return [_clip(x) for x in raw]
    return raw


def over_budget(rec: Recommendation, ctx: DayContext) -> str:
    """推荐超出今天剩余热量太多时返回原因，否则为空。"""
    rest = ctx.remaining()
    if rest is None:
        return ""
    total = rec.total().kcal
    if total > rest.kcal * OVER_REMAINING and total - rest.kcal > 100:
        return f"这一餐约 {total:.0f} 千卡，超出了今天剩下的约 {rest.kcal:.0f} 千卡"
    return ""


async def recommend(llm: LLM, ctx: DayContext) -> tuple[Recommendation | None, str]:
    """推荐一餐：不合格或超额时带着原因重写一次；返回推荐与没能解决的问题。"""
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _RECOMMEND},
        {"role": "user", "content": ctx.text()},
    ]
    problem = ""
    last: Recommendation | None = None
    for _ in range(2):
        try:
            reply = await llm.chat("expert", messages, json_mode=True)
        except ModelUnavailable:
            return None, "这次没能调用模型"
        raw = _clip(parse_json(reply.content) or {})
        try:
            last = Recommendation.model_validate(raw)
        except ValidationError:
            problem = "输出不是规定的格式"
        else:
            problem = over_budget(last, ctx)
            if not problem:
                return last, ""
        messages += [
            {"role": "assistant", "content": reply.content},
            {"role": "user", "content": f"这份推荐不合格（{problem}），请改好后只输出 JSON。"},
        ]
    return last, problem  # 改了一次仍超额：照样给出，并说明超出了多少


# ---- 减脂餐 ---------------------------------------------------------------------------------


class Preset(ContractModel):
    id: str = Field(pattern=r"^[a-z0-9-]+$")
    name: str
    scene: Literal["外卖", "食堂", "便利店", "自己做"]
    items: tuple[str, ...] = Field(min_length=1)
    kcal: int
    protein_g: int
    carbs_g: int
    fat_g: int
    tip: str = ""


class PresetFile(ContractModel):
    version: str
    review: str
    presets: tuple[Preset, ...]


@cache
def presets(path: Path = PRESETS_PATH) -> tuple[Preset, ...]:
    out = PresetFile.model_validate(load_yaml(path), strict=False).presets
    ids = [x.id for x in out]
    if len(ids) != len(set(ids)):
        raise ValueError("减脂餐编号重复")
    for x in out:  # 热量要和营养素对得上
        calc = x.protein_g * 4 + x.carbs_g * 4 + x.fat_g * 9
        if abs(x.kcal - calc) > KCAL_TOLERANCE * calc:
            raise ValueError(f"减脂餐 {x.id} 的热量和营养素对不上")
    return out


def preset_meal(p: Preset, kind: MealKind) -> Meal:
    return Meal(
        kind=kind,
        name=p.name,
        items=list(p.items),
        macros=Macros(kcal=p.kcal, protein_g=p.protein_g, carbs_g=p.carbs_g, fat_g=p.fat_g),
        note="按常见分量估算",
        image_key=f"preset:{p.id}",
    )


# ---- 存储 -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class StoredMeal:
    id: str
    day: date
    meal: Meal
    created: datetime
    has_photo: bool = False
    deleted: datetime | None = None  # 自己删掉的时间：不显示、不算热量，留底能查（§247）

    def json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "day": self.day.isoformat(),
            "created": self.created.isoformat(),
            "has_photo": self.has_photo,
            "deleted": self.deleted.isoformat() if self.deleted else None,
            **self.meal.model_dump(mode="json"),
            "image": meal_image(self.meal),
        }


class MealStore(Protocol):
    async def add(
        self, user_id: str, day: date, meal: Meal, photo: bytes | None = None, mime: str = ""
    ) -> StoredMeal: ...
    async def day(self, user_id: str, day: date) -> list[StoredMeal]: ...
    async def since(self, user_id: str, day: date) -> list[StoredMeal]: ...
    async def replace(self, user_id: str, meal_id: str, meal: Meal) -> StoredMeal | None: ...
    async def photo(self, user_id: str, meal_id: str) -> tuple[bytes, str] | None: ...
    async def delete(self, user_id: str, meal_id: str) -> bool: ...
    async def deleted(self, user_id: str, day: date) -> list[StoredMeal]: ...


def totals(meals: Sequence[StoredMeal]) -> Macros:
    # 几顿加起来不套单顿的上限（§532）：超了就报错的话，饮食页打不开，记错的那顿也删不掉
    return Macros.model_construct(
        kcal=round(sum(m.meal.macros.kcal for m in meals)),
        protein_g=round(sum(m.meal.macros.protein_g for m in meals)),
        carbs_g=round(sum(m.meal.macros.carbs_g for m in meals)),
        fat_g=round(sum(m.meal.macros.fat_g for m in meals)),
    )


# 过了这个钟点还没记的正餐写明没记（§332 需求 6，经验）：没记不等于没吃，这时不算还能吃多少
MEAL_LATE = {"早餐": 10, "午餐": 14, "晚餐": 21}


def day_bill(
    meals: Sequence[StoredMeal], kcal: float | None, protein: float | None, now: datetime | None = None
) -> str:
    """今天的饮食账单一行（§187，和首页饮食账单同一份）：各餐、合计、目标、还能吃多少。
    now：现在几点（今天的账单才给）；过了饭点没记的正餐写明没记，不再按已记的算还能吃多少、还差多少。"""
    order = {k: i for i, k in enumerate(MEAL_KINDS)}
    got = totals(meals)
    kinds = {m.meal.kind for m in meals}
    late = [k for k, hour in MEAL_LATE.items() if now is not None and now.hour >= hour and k not in kinds]
    if meals:
        each = "、".join(f"{m.meal.kind}{m.meal.name}约 {round(m.meal.macros.kcal)} 千卡"
                         for m in sorted(meals, key=lambda m: (order.get(m.meal.kind, 99), m.created)))  # fmt: skip
        parts = [f"已记 {len(meals)} 餐：{each}",
                 f"合计约 {round(got.kcal)} 千卡、蛋白质 {round(got.protein_g)} 克"]  # fmt: skip
    else:
        parts = ["今天还没记饮食"]
    if late:
        parts.append(f"{'、'.join(late)}还没记（没记不等于没吃）")
    if kcal:
        left = max(0, round(kcal - got.kcal))
        parts.append(f"热量目标约 {round(kcal)} 千卡" + ("" if late else f"，还能吃约 {left} 千卡"))
    if protein:
        short = max(0, round(protein - got.protein_g))
        parts.append(f"蛋白质目标约 {round(protein)} 克" + ("" if late else f"，还差约 {short} 克"))
    return "；".join(parts)


class MealBook:
    """内存版（测试与考题用）。"""

    def __init__(self) -> None:
        self.rows: dict[str, tuple[str, StoredMeal, bytes | None, str]] = {}

    async def add(
        self, user_id: str, day: date, meal: Meal, photo: bytes | None = None, mime: str = ""
    ) -> StoredMeal:
        row = StoredMeal(
            uuid.uuid4().hex, day, meal, datetime.now().astimezone(), photo is not None
        )
        self.rows[row.id] = (user_id, row, photo, mime)
        return row

    async def day(self, user_id: str, day: date) -> list[StoredMeal]:
        return sorted(
            (r for u, r, _, _ in self.rows.values() if u == user_id and r.day == day and r.deleted is None),
            key=lambda r: r.created,
        )

    async def since(self, user_id: str, day: date) -> list[StoredMeal]:
        return sorted(
            (r for u, r, _, _ in self.rows.values() if u == user_id and r.day >= day and r.deleted is None),
            key=lambda r: (r.day, r.created),
        )

    async def deleted(self, user_id: str, day: date) -> list[StoredMeal]:
        return sorted(
            (r for u, r, _, _ in self.rows.values() if u == user_id and r.day == day and r.deleted is not None),
            key=lambda r: r.deleted or r.created,
        )

    async def replace(self, user_id: str, meal_id: str, meal: Meal) -> StoredMeal | None:
        found = self.rows.get(meal_id)
        if found is None or found[0] != user_id or found[1].deleted is not None:
            return None
        row = StoredMeal(found[1].id, found[1].day, meal, found[1].created, found[1].has_photo)
        self.rows[meal_id] = (user_id, row, found[2], found[3])
        return row

    async def photo(self, user_id: str, meal_id: str) -> tuple[bytes, str] | None:
        found = self.rows.get(meal_id)
        if found is None or found[0] != user_id or found[2] is None:
            return None
        return found[2], found[3]

    async def delete(self, user_id: str, meal_id: str) -> bool:
        found = self.rows.get(meal_id)
        if found is None or found[0] != user_id or found[1].deleted is not None:
            return False
        self.rows[meal_id] = (user_id, replace(found[1], deleted=datetime.now().astimezone()), found[2], found[3])
        return True


DDL = """
CREATE TABLE IF NOT EXISTS ironm_meal (
    id         text PRIMARY KEY,
    user_id    text NOT NULL,
    day        date NOT NULL,
    content    text NOT NULL,
    photo      text,
    photo_mime text,
    created_at timestamptz NOT NULL DEFAULT now()
)
"""
INDEX = "CREATE INDEX IF NOT EXISTS ironm_meal_user_day ON ironm_meal (user_id, day)"
# 删掉的留底（§247）：删除只写删除时间，查今天吃的时不带
SOFT_DELETE = "ALTER TABLE ironm_meal ADD COLUMN IF NOT EXISTS deleted_at timestamptz"


class PgMeals:
    """数据库版：记录内容和照片（base64）都用 mirobody 的加密函数加密。"""

    def __init__(self) -> None:
        self._ready = False

    async def _q(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        from mirobody.utils.db import execute_query

        if not self._ready:
            await run_ddl(DDL, INDEX, SOFT_DELETE)
            self._ready = True
        rows = await execute_query(sql, params or {}, log_sql=False)
        return rows if isinstance(rows, list) else []

    async def add(
        self, user_id: str, day: date, meal: Meal, photo: bytes | None = None, mime: str = ""
    ) -> StoredMeal:
        row = StoredMeal(
            uuid.uuid4().hex, day, meal, datetime.now().astimezone(), photo is not None
        )
        await self._q(
            "INSERT INTO ironm_meal (id, user_id, day, content, photo, photo_mime, created_at) VALUES "
            "(:id, :uid, :day, encrypt_content(:content), "
            "CASE WHEN CAST(:photo AS text) IS NULL THEN NULL ELSE encrypt_content(:photo) END, :mime, :created)",
            {
                "id": row.id,
                "uid": user_id,
                "day": day,
                "content": json.dumps(meal.model_dump(mode="json"), ensure_ascii=False),
                "photo": base64.b64encode(photo).decode() if photo else None,
                "mime": mime or None,
                "created": row.created,
            },
        )
        return row

    async def day(self, user_id: str, day: date) -> list[StoredMeal]:
        rows = await self._q(
            "SELECT id, day, decrypt_content(content) AS content, photo IS NOT NULL AS has_photo, created_at "
            "FROM ironm_meal WHERE user_id = :uid AND day = :day AND deleted_at IS NULL ORDER BY created_at",
            {"uid": user_id, "day": day},
        )
        return self._rows(rows)

    async def since(self, user_id: str, day: date) -> list[StoredMeal]:
        rows = await self._q(
            "SELECT id, day, decrypt_content(content) AS content, photo IS NOT NULL AS has_photo, created_at "
            "FROM ironm_meal WHERE user_id = :uid AND day >= :day AND deleted_at IS NULL ORDER BY day, created_at",
            {"uid": user_id, "day": day},
        )
        return self._rows(rows)

    async def replace(self, user_id: str, meal_id: str, meal: Meal) -> StoredMeal | None:
        rows = await self._q(
            "UPDATE ironm_meal SET content = encrypt_content(:content) WHERE user_id = :uid AND id = :id AND deleted_at IS NULL "
            "RETURNING id, day, photo IS NOT NULL AS has_photo, created_at",
            {"uid": user_id, "id": meal_id,
             "content": json.dumps(meal.model_dump(mode="json"), ensure_ascii=False)},
        )  # fmt: skip
        if not rows:
            return None
        r = rows[0]
        return StoredMeal(str(r["id"]), r["day"], meal, r["created_at"], bool(r["has_photo"]))

    @staticmethod
    def _rows(rows: list[dict[str, Any]]) -> list[StoredMeal]:
        out = []
        for r in rows:
            try:
                meal = Meal.model_validate(json.loads(r["content"]))
            except (ValidationError, json.JSONDecodeError, TypeError):
                continue
            out.append(
                StoredMeal(str(r["id"]), r["day"], meal, r["created_at"], bool(r["has_photo"]))
            )
        return out

    async def photo(self, user_id: str, meal_id: str) -> tuple[bytes, str] | None:
        rows = await self._q(
            "SELECT decrypt_content(photo) AS photo, photo_mime FROM ironm_meal "
            "WHERE user_id = :uid AND id = :id AND photo IS NOT NULL",
            {"uid": user_id, "id": meal_id},
        )
        if not rows or not rows[0].get("photo"):
            return None
        return base64.b64decode(rows[0]["photo"]), str(rows[0].get("photo_mime") or "image/jpeg")

    async def delete(self, user_id: str, meal_id: str) -> bool:
        rows = await self._q(  # 不真删（§247）：写上删除时间，留底能查
            "UPDATE ironm_meal SET deleted_at = now() WHERE user_id = :uid AND id = :id AND deleted_at IS NULL "
            "RETURNING id",
            {"uid": user_id, "id": meal_id},
        )
        return bool(rows)

    async def deleted(self, user_id: str, day: date) -> list[StoredMeal]:
        rows = await self._q(
            "SELECT id, day, decrypt_content(content) AS content, photo IS NOT NULL AS has_photo, created_at, "
            "deleted_at FROM ironm_meal WHERE user_id = :uid AND day = :day AND deleted_at IS NOT NULL "
            "ORDER BY deleted_at",
            {"uid": user_id, "day": day},
        )
        return [replace(m, deleted=r["deleted_at"]) for r in rows for m in self._rows([r])]


_default: MealStore | None = None


def default_meals() -> MealStore:
    global _default
    if _default is None:
        _default = PgMeals()
    return _default


def history_lines(meals: Sequence[StoredMeal], today: date, days: int, kcal: float | None = None,
                  protein: float | None = None) -> str:
    """查往日饮食（§261）：最近 days 天（不含今天，今天的在档案里）每天记了哪几顿、各是什么、合计和目标比；
    没记的那天写没记，不当成没吃；记了不到 MIN_MEALS 餐的标记录不全、不和目标比（§332 需求 6）。"""
    from ironm_agent.diet_adjust import MIN_MEALS

    order = {k: i for i, k in enumerate(MEAL_KINDS)}
    by: dict[date, list[StoredMeal]] = {}
    for m in meals:
        if m.deleted is None and today - timedelta(days=days) <= m.day < today:
            by.setdefault(m.day, []).append(m)
    if not by:
        return f"最近 {days} 天没有饮食记录。"
    lines = []
    for i in range(days, 0, -1):
        d = today - timedelta(days=i)
        got = sorted(by.get(d, []), key=lambda m: (order.get(m.meal.kind, 99), m.created))
        if not got:
            lines.append(f"{d.month}月{d.day}日：没记")
            continue
        t = totals(got)
        each = "；".join(f"{m.meal.kind}{m.meal.name}约 {round(m.meal.macros.kcal)} 千卡" + ("（照片估的）" if m.meal.via == "照片" else "")
                         for m in got)  # 怎么记的（§336 需求 9）：照片估的误差大  # fmt: skip
        part = len(got) < MIN_MEALS  # 和按记录估消耗数法一样：记了几条（diet_adjust.by_day）
        vs = "；只记了一部分，记录不全，不和目标比" if part else f"，目标约 {round(kcal)}" if kcal else ""
        lines.append(f"{d.month}月{d.day}日：{each}；合计约 {round(t.kcal)} 千卡、蛋白质 {round(t.protein_g)} 克{vs}")
    return "\n".join(lines) + ("" if protein is None else f"\n（蛋白质目标约 {round(protein)} 克）")


MEAL_HISTORY = "meal_history"
MEAL_HISTORY_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": MEAL_HISTORY,
        "description": "查他最近几天吃了什么：每天记了哪几顿、各是什么、热量蛋白质合计和目标比（今天的在档案里，不用查）。"
        "问这周吃得怎么样、昨天是不是吃多了、最近蛋白质够不够时用。",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": {"type": "integer", "description": "往前看几天，默认 7，最多 30"}},
        },
    },
}


BACK_DAYS = 6  # 往前最多补记几天（§527），和饮食页能翻到的一样
USUAL_AT = {"早餐": "08:00", "加餐": "15:30", "午餐": "12:00", "晚餐": "18:30", "夜宵": "22:00", "练前": "17:00", "练后": "19:30"}


async def record(store: Any, user_id: str, day: date, meal: Meal) -> tuple[StoredMeal, float]:
    """记下一餐，返回存下的这条和今天一共多少千卡。同一种餐可以记多条，不替换原来的（§247、§264，和饮食页一样）。
    对话里记（log_meal）和推荐下面点"记这顿"（§261）都走这里。"""
    row = await store.add(user_id, day, meal)
    return row, totals(await store.day(user_id, day)).kcal
