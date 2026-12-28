"""日志里出错的那几行带上出错位置（§512）：只有文件名和行号，不带异常原文（里面可能有用户的内容）。

各处写的都是 `_log.warning("...: error_type=%s", type(e).__name__)`，在这里统一补，不用一处处改。
"""

from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path

HERE = str(Path(__file__).parent)


def where(e: BaseException | None) -> str:
    """"memory_store.py:413>connection.py:88"：我们自己代码里最里面那行，和真正抛出的那行。"""
    if e is None:
        return ""
    frames = [(f.f_code.co_filename, n) for f, n in traceback.walk_tb(e.__traceback__)]
    ours = [x for x in frames if x[0].startswith(HERE)]
    return ">".join(dict.fromkeys(f"{Path(f).name}:{n}" for f, n in (*ours[-1:], *frames[-1:])))


def install() -> None:
    """给 ironm_agent 的日志补上位置；重复调用只装一次。"""
    make = logging.getLogRecordFactory()
    if getattr(make, "adds_where", False):
        return

    def record(*args: object, **kwargs: object) -> logging.LogRecord:
        r = make(*args, **kwargs)
        if r.name.startswith("ironm_agent") and "error_type=" in str(r.msg) and (at := where(sys.exc_info()[1])):
            r.msg = f"{r.msg} at={at}"
        return r

    record.adds_where = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(record)
