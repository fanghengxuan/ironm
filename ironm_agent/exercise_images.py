"""动作配图（spec [2026-10-23] §32）：读图片清单，给动作库接口带上配图和署名。

图片来自 wger 和 Everkinetic 开源动作库（§144），许可都是 CC BY-SA；清单（exercise_images.yaml、
exercise_images_everkinetic.yaml，后者有的动作用后者的）记着每张图的作者、许可和来源，页面上署名。
图片文件在本机数据目录（scripts/fetch_exercise_images.py 下载），没下载的不返回，页面就用部位色块。
有起止两张图的动作合成一张来回切换的动图（scripts/make_exercise_gifs.py，§144），同许可、署原图作者。
本机数据目录里有动图清单（exercise_gifs_local.json，§194）时，清单里有的动作优先用那里的动图、署清单写的作者；
清单和图都只在本机，不进仓库。
IronM 自己画的动作图（§352，scripts/make_ironm_images.py 生成）有的动作，图鉴改用它：动图、三张分解图（第 3 帧当封面），
"跟着图做"的说明在 exercise_frames.yaml；图只在本机。
"""

from __future__ import annotations

import os
import re
from functools import cache
from pathlib import Path
from typing import Any

from ironm_agent.yamlfile import load_yaml

MANIFEST = Path(__file__).with_name("exercise_images.yaml")
EVERKINETIC = Path(__file__).with_name("exercise_images_everkinetic.yaml")
ROOT = Path(__file__).resolve().parents[1]
FILE_NAME = re.compile(r"^[a-z0-9-]+-(\d|local|ironm)\.(png|jpe?g|gif|webp)$")
URL = "/iron/api/exercise-images/"
FRAMES = Path(__file__).with_name("exercise_frames.yaml")
OWN = "IronM 绘制"


def image_dir() -> Path:
    return Path(os.environ.get("IRONM_DATA_DIR") or ROOT / "data") / "exercise-images"


def local_gifs_path() -> Path:
    """本机动图清单（§194）：只在本机，不进仓库。"""
    return image_dir().parent / "exercise_gifs_local.json"


def _local_gif(exercise_id: str) -> dict[str, Any] | None:
    import json

    try:
        data = json.loads(local_gifs_path().read_text(encoding="utf-8"))
        im = (data.get("gifs") or {}).get(exercise_id)
    except (OSError, ValueError, AttributeError):
        return None
    name = str((im or {}).get("file", ""))
    if not im or not FILE_NAME.match(name) or not (image_dir() / name).is_file():
        return None
    return {"url": URL + name, "author": str(im.get("author", "")), "author_url": "",
            "license": str(im.get("license", "")), "license_url": "", "page": str(im.get("page", "")),
            "site": str(im.get("site", "")), "made": ""}  # fmt: skip


@cache
def _load(path: Path) -> dict[str, tuple[dict[str, str], ...]]:
    if not path.exists():
        return {}
    data = load_yaml(path)
    images = data.get("images") if isinstance(data, dict) else None
    return {str(k): tuple(v) for k, v in (images or {}).items()}


def manifest() -> dict[str, tuple[dict[str, str], ...]]:
    return {**_load(MANIFEST), **_load(EVERKINETIC)}


def images_for(exercise_id: str) -> list[dict[str, Any]]:
    """这个动作已经下载好的配图：地址、作者、许可、来源。"""
    out = []
    for im in manifest().get(exercise_id, ()):
        name = str(im.get("file", ""))
        if not FILE_NAME.match(name) or not (image_dir() / name).is_file():
            continue
        out.append({"url": URL + name, "author": im.get("author", ""), "author_url": im.get("author_url", ""),
                    "license": im.get("license", ""), "license_url": im.get("license_url", ""),
                    "page": im.get("page", ""), "site": im.get("site", "wger")})  # fmt: skip
    return out


def gif_for(exercise_id: str) -> dict[str, Any] | None:
    """这个动作的动图：本机清单里有的先用（§194）；否则用合成好的（§144，由清单里前两张图合成，署名照原图）；都没有返回 None。"""
    if (local := _local_gif(exercise_id)) is not None:
        return local
    frames = manifest().get(exercise_id, ())
    name = f"{exercise_id}-0.gif"
    if len(frames) < 2 or not FILE_NAME.match(name) or not (image_dir() / name).is_file():
        return None
    im = frames[0]
    return {"url": URL + name, "author": im.get("author", ""), "author_url": im.get("author_url", ""),
            "license": im.get("license", ""), "license_url": im.get("license_url", ""),
            "page": im.get("page", ""), "site": im.get("site", "wger"), "made": "由两张图合成"}  # fmt: skip


@cache
def _follow() -> dict[str, dict[str, Any]]:
    data = load_yaml(FRAMES) if FRAMES.exists() else {}
    return {str(k): v for k, v in ((data or {}).get("frames") or {}).items()}


def ironm_for(exercise_id: str) -> dict[str, Any] | None:
    """IronM 动作图（§352）：动图、三张分解图地址、封面（第 3 帧）和跟着图做的说明（没写好为 None）；本机图不全返回 None。"""
    names = [f"{exercise_id}-ironm.webp", *(f"{exercise_id}-ironm-{n}.webp" for n in (1, 2, 3))]
    if not all(FILE_NAME.match(n) and (image_dir() / n).is_file() for n in names):
        return None
    gif, *frames = ({"url": URL + n, "author": OWN, "own": True} for n in names)
    return {"gif": gif, "frames": [f["url"] for f in frames], "cover": frames[2], "follow": _follow().get(exercise_id)}


# 图鉴部位卡（§405）：IronM 自己画的部位图，文件名 part-<key>-ironm.webp
PART_KEYS = {"腿臀": "legs", "胸": "chest", "背": "back", "肩": "shoulders", "手臂": "arms",
             "核心": "core", "全身": "fullbody", "有氧": "cardio", "拉伸放松": "stretch"}  # fmt: skip


def part_covers() -> dict[str, dict[str, Any]]:
    """每个部位的封面图（本机下好了的才有）。"""
    names = {part: f"part-{key}-ironm.webp" for part, key in PART_KEYS.items()}
    return {part: _own(n) for part, n in names.items() if (image_dir() / n).is_file()}


def machine_picture(machine_id: str) -> dict[str, Any] | None:
    """器械自己的图（§406）：只有器械、要调的地方标橙色；本机没有返回 None。"""
    n = f"machine-{machine_id}-ironm.webp"
    return _own(n) if FILE_NAME.match(n) and (image_dir() / n).is_file() else None


def _own(n: str) -> dict[str, Any]:
    # 图片缓存一天：地址带文件修改时间，重画后换了地址就不会继续显示旧图
    return {"url": f"{URL}{n}?v={int((image_dir() / n).stat().st_mtime)}", "author": OWN, "own": True}


def image_path(name: str) -> Path | None:
    if not FILE_NAME.match(name):
        return None
    p = image_dir() / name
    return p if p.is_file() else None
