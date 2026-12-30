"""饮食和训练配图（spec [2026-10-23] §119、§126、§131）：食物库里的原料和菜品、推荐食谱、减脂餐、按部位的训练照片。

图片来自 Wikimedia Commons（允许再用的许可）或 Unsplash / Pexels（免费许可，不收 Unsplash+）；清单（food_images.yaml）记着
每张图的作者、许可和来源，页面上署名。图片文件在本机数据目录（scripts/fetch_stock_images.py 下载），不进仓库；
没下载的不返回，页面用占位。
自己生成的图（§549，文件名 own-<键>.jpg）在的话先用它，写明是 AI 生成；不在就用原来的照片和署名。
"""

from __future__ import annotations

import os
import re
from functools import cache
from pathlib import Path
from typing import Any

from ironm_agent.rank_images import LICENSES
from ironm_agent.yamlfile import load_yaml

MANIFEST = Path(__file__).with_name("food_images.yaml")
QUERIES = Path(__file__).with_name("food_photos.yaml")
ROOT = Path(__file__).resolve().parents[1]
FILE_NAME = re.compile(r"^(own-)?(food|recipe|preset|train)-[a-z0-9-]{1,40}\.(png|jpe?g|webp)$")
# Unsplash、Pexels 的免费许可也收（§126、§131，项目负责人同意下载）；Unsplash+ 付费图不收
STOCK_LICENSES = frozenset({"Unsplash License", "Pexels License"})
# 训练照片按部位（§131）：首页"今日委托"的大图
TRAIN_PARTS = {"腿臀": "legs", "胸": "chest", "背": "back", "肩": "shoulders", "手臂": "arms",
               "核心": "core", "全身": "fullbody", "有氧": "cardio", "休息": "rest"}  # fmt: skip


def allowed(license: str) -> bool:
    return bool(LICENSES.match(license)) or license in STOCK_LICENSES


URL = "/iron/api/food-images/"
OWN = "IronM，AI 生成"
# 方案配哪张人物图（§549）：一个流派一个人；power、street、older 是方案专用的，其余和部位封面同一张
_PLAN_PICS = {
    "back": "kai-tan-ppl ppl-6 upper-lower-4", "chest": "ppl-3 mid-full-3", "arms": "bro-5 home-db-4",
    "power": "big3-4 start-full-3", "shoulders": "strength-3 ul-ppl-5", "legs": "glutes-3 start-full-2",
    "street": "calisthenics-3", "core": "home-3 hotel-30 youth-2-3", "fullbody": "kb-full-3 short-30 mid-full-2",
    "cardio": "run-strength fatloss-mix", "older": "older-2-3", "rest": "comeback-4w",
}  # fmt: skip
PLAN_PICS = {plan: pic for pic, plans in _PLAN_PICS.items() for plan in plans.split()}


def image_dir() -> Path:
    return Path(os.environ.get("IRONM_DATA_DIR") or ROOT / "data") / "food-images"


@cache
def _load(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    data = load_yaml(path)
    images = data.get("images") if isinstance(data, dict) else None
    return {str(k): dict(v) for k, v in (images or {}).items() if isinstance(v, dict)}


def image_for(key: str) -> dict[str, Any] | None:
    """key 是 food:<编号>、recipe:<编号>、preset:<编号>、train:<部位>；没有下载好或许可不合格的不返回。"""
    own = f"own-{key.replace(':', '-')}.jpg"
    if image_path(own):
        return {"url": URL + own, "author": OWN, "license": "", "license_url": "", "page": ""}
    im = _load(MANIFEST).get(key)
    if im is None:
        return None
    name = str(im.get("file", ""))
    if not FILE_NAME.match(name) or not allowed(str(im.get("license", ""))):
        return None
    if not (image_dir() / name).is_file():
        return None
    return {"url": URL + name, "author": im.get("author", ""), "license": im.get("license", ""),
            "license_url": im.get("license_url", ""), "page": im.get("page", "")}  # fmt: skip


def image_path(name: str) -> Path | None:
    if not FILE_NAME.match(name):
        return None
    p = image_dir() / name
    return p if p.is_file() else None


def train_images() -> dict[str, dict[str, Any]]:
    """每个部位的训练封面；"plan:<方案编号>" 是这份方案的人物图（§549）。没有图的不返回。"""
    out = {part: im for part, key in TRAIN_PARTS.items() if (im := image_for(f"train:{key}"))}
    return out | {f"plan:{p}": im for p in PLAN_PICS if (im := plan_image(p))}


def plan_image(plan_id: str) -> dict[str, Any] | None:
    """这份方案的人物图；自己的图没放上来时返回 None，页面照旧用原来的。"""
    im = image_for(f"train:{PLAN_PICS[plan_id]}") if plan_id in PLAN_PICS else None
    return im if im and im["author"] == OWN else None
