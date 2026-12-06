"""动作的常见说法（spec [2026-10-23] §328）：从 exercise_names.yaml 读入并校验，按说法查动作的编号。

查的顺序：动作库全名 → 修正表 → 常见说法（英文名、不带器材的叫法也在里面）。同一个说法只能指一个动作，
读入时就查，写重了直接报错。不按"名字里包含"猜。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from pydantic import Field

from ironm_agent.common import ContractModel
from ironm_agent.exercises import library
from ironm_agent.yamlfile import load_yaml

NAMES_PATH = Path(__file__).with_name("exercise_names.yaml")

_BRACKET = re.compile(r"[（(].*?[)）]")
_TAIL = re.compile(r"\s+\d.*$")  # 名字后面跟着的组数、次数、重量（"哑铃卧推 3×10"）
_IGNORED = re.compile(r"[\s\-'’·]+")


def norm(text: str) -> str:
    """比对用的写法：去掉括号里的说明和后面跟的数字，不分大小写、全角半角，不看空格、连字符、撇号。"""
    text = unicodedata.normalize("NFKC", text)
    text = _TAIL.sub("", _BRACKET.sub("", text).strip())
    return _IGNORED.sub("", text).lower()


class Said(ContractModel):
    en: str
    says: tuple[str, ...]


class NamesFile(ContractModel):
    version: str
    review: str
    names: dict[str, Said]
    corrections: dict[str, str] = Field(default_factory=dict)
    bare: dict[str, str | None] = Field(default_factory=dict)


@dataclass(frozen=True)
class Table:
    names: Mapping[str, Said]
    index: Mapping[str, str]  # 比对用的写法 → 动作编号

    def lookup(self, text: str) -> str | None:
        return self.index.get(norm(text))


@cache
def table(path: Path = NAMES_PATH, complete: bool = True) -> Table:
    """读入词表。complete：动作库里每个动作都要有（正式的那份要；测试用的小表不用）。"""
    data = NamesFile.model_validate(load_yaml(path), strict=False)
    lib = library().exercises
    ids = {x.id for x in lib}
    full = {norm(x.name): x.id for x in lib}
    if unknown := sorted(set(data.names) - ids):
        raise ValueError(f"词表里有动作库没有的编号：{unknown}")
    if complete and (missing := sorted(ids - set(data.names))):
        raise ValueError(f"词表里缺这些动作：{missing}")
    said: dict[str, str] = {}

    def add(text: str, move: str) -> None:
        n = norm(text)
        if n in full:
            raise ValueError(f"说法「{text}」是动作库里的全名（{full[n]}），不用写")
        if said.get(n, move) != move:
            raise ValueError(f"说法「{text}」指向两个动作：{said[n]}、{move}")
        said[n] = move

    for move, v in data.names.items():
        add(v.en, move)
        for s in v.says:
            add(s, move)
    for text, target in data.bare.items():
        if target is None:
            if norm(text) in said:
                raise ValueError(f"「{text}」写了不认，又是常见说法")
            continue
        if target not in ids:
            raise ValueError(f"「{text}」指向动作库没有的编号：{target}")
        add(text, target)
    for text, target in data.corrections.items():
        if target not in ids:
            raise ValueError(f"修正表「{text}」指向动作库没有的编号：{target}")
    # 后面的盖前面的：常见说法 < 修正表 < 动作库全名
    index = {**said, **{norm(k): v for k, v in data.corrections.items()}, **full}
    return Table(names=data.names, index=index)


def says(move_id: str) -> tuple[str, ...]:
    """这个动作的常见说法（给图鉴显示、搜索用）；没有就是空的。"""
    v = table().names.get(move_id)
    return v.says if v is not None else ()


def english(move_id: str) -> str:
    v = table().names.get(move_id)
    return v.en if v is not None else ""
