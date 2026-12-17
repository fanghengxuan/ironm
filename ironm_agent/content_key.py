"""数据库内容加密的密钥（spec §425）。

mirobody 的 encrypt_content 用 PG_ENCRYPTION_KEY 加密聊天、计划、记忆、模型密钥、文件内容。以前没设这把密钥，
用的是它配置文件里公开的默认值。网站启动前跑一遍 ensure：还用默认值加密的换成自己的密钥，全对才算数；
不能只换密钥——decrypt_content 解不开时不报错，会把密文当内容返回。

    python -m ironm_agent.content_key .env     .env 里没有这把密钥时补一行
"""

from __future__ import annotations

import os
import re
import secrets
import sys
import time
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

NAME = "PG_ENCRYPTION_KEY"
PUBLIC = "REPLACE_THIS_VALUE_IN_PRODUCTION"  # mirobody config.yaml 里公开的默认值
OTHER_KEY = (
    "th_ephemeral"  # 也以 gAAAA 开头，但用的是 CONFIG_ENCRYPTION_KEY（登录验证码这类临时数据）
)
CHECK = "ironm"
LOCK_TIMEOUT = "10s"

# seal 和 mirobody 的 encrypt_content 一样；unseal 解不开时返回 NULL（decrypt_content 会返回密文，分不出来）
SETUP = """
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;
CREATE TABLE IF NOT EXISTS ironm_key_check (content TEXT NOT NULL, dirty TEXT[] NOT NULL DEFAULT '{}');
CREATE FUNCTION pg_temp.seal(plain TEXT, key TEXT) RETURNS TEXT LANGUAGE sql AS $$
    SELECT 'gAAAA' || encode(encrypt(convert_to(plain, 'UTF8'), key::bytea, 'aes'), 'base64')
$$;
CREATE FUNCTION pg_temp.unseal(sealed TEXT, key TEXT) RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE plain TEXT;
BEGIN
    plain := convert_from(decrypt(decode(substring(sealed FROM 6), 'base64'), key::bytea, 'aes'), 'UTF8');
    RETURN CASE WHEN pg_temp.seal(plain, key) = sealed THEN plain END;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END $$;
"""

TEXT_COLUMNS = """
SELECT c.relname, a.attname
  FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
 WHERE c.relkind = 'r' AND c.relnamespace = current_schema()::regnamespace
   AND a.attnum > 0 AND NOT a.attisdropped AND a.atttypid IN ('text'::regtype, 'varchar'::regtype)
   AND c.relname NOT IN ('ironm_key_check', %s)
 ORDER BY 1, 2
"""

# shortcut: 每次启动都整库查一遍（1 GB 约 10 秒），好把退回旧版本时写进来的也补上；库到几十 GB 再改成只查新写的
COUNT = """
SELECT count(*) FILTER (WHERE old AND NOT mine), count(*) FILTER (WHERE old AND mine),
       count(*) FILTER (WHERE mine), count(*) FILTER (WHERE NOT old AND NOT mine)
  FROM (SELECT pg_temp.unseal({col}, %(old)s) IS NOT NULL AS old, pg_temp.unseal({col}, %(key)s) IS NOT NULL AS mine
          FROM {table} WHERE {col} LIKE 'gAAAA%%') s
"""

CHANGE = """
WITH s AS MATERIALIZED (
    SELECT ctid AS id, pg_temp.unseal({col}, %(old)s) AS plain FROM {table}
     WHERE {col} LIKE 'gAAAA%%' AND (%(all)s OR pg_temp.unseal({col}, %(key)s) IS NULL))
UPDATE {table} t SET {col} = pg_temp.seal(s.plain, %(key)s) FROM s
 WHERE t.ctid = s.id AND s.plain IS NOT NULL AND pg_temp.unseal(pg_temp.seal(s.plain, %(key)s), %(key)s) = s.plain
"""

WRONG_KEY = (
    f"没有启动：现在的 {NAME} 打不开数据库里已有的内容，密钥换过或丢了。"
    "找回原来的密钥再启动（一般和数据库备份放在一起）；用新密钥往里写，旧内容就更难救回来。数据没动。"
)


def ensure(pg_url: str, key: str, wait: float = 60) -> None:
    """让库里的加密内容都用 key；做不到就退出，不让网站启动。"""
    try:
        with psycopg.connect(
            pg_url, autocommit=True, connect_timeout=10, application_name="ironm-content-key",
            options=f"-c search_path=public -c app.encryption_key={key} -c lock_timeout={LOCK_TIMEOUT} -c client_min_messages=warning",
        ) as c:  # fmt: skip
            _ensure(c, wait)
    except psycopg.Error as e:
        # 只写错误类别：报错正文里可能带着那一行的内容
        sys.exit(f"没有启动：检查数据库加密密钥时出错（{type(e).__name__} {e.sqlstate or ''}）。"
                 "转换要么全做完、要么没动，问题解决后重新启动就行。")  # fmt: skip


def _ensure(c: psycopg.Connection[Any], wait: float) -> None:
    c.execute(SETUP)
    # 从连接参数里读回来：和 encrypt_content 看到的一样
    key = _rows(c, "SELECT current_setting('app.encryption_key')")[0][0]
    keys = {"old": PUBLIC, "key": key}
    mark = _rows(c, "SELECT pg_temp.unseal(content, %s) FROM ironm_key_check", (key,))
    if mark and mark[0][0] != CHECK:
        sys.exit(WRONG_KEY)

    counts = {}
    for table, col in _rows(c, TEXT_COLUMNS, (OTHER_KEY,)):
        counts[table, col] = _rows(c, _on(COUNT, table, col), keys)[0]
    old, both, mine, neither = (sum(n[i] for n in counts.values()) for i in range(4))
    if not mark and neither > old + mine:  # 大半都解不开：他原来用的是另一把密钥，没拿来
        sys.exit(WRONG_KEY)
    for (table, col), n in counts.items():
        if n[3]:
            print(f"数据库加密：{table}.{col}：{n[3]} 条用哪把密钥都解不开，没动")
    # 一两个字的内容偶尔两把密钥都"解得开"（百万分之一二）：还没转过的库算旧的，转过的算自己的
    everything = not mark and old > mine - both
    todo = {at: n[0] + (n[1] if everything else 0) for at, n in counts.items()}
    todo = {at: n for at, n in todo.items() if n}
    if todo:
        _wait_until_alone(c, wait)
        print(
            f"数据库加密：{sum(todo.values())} 条内容还在用公开的默认密钥，换成自己的……", flush=True
        )
    with c.transaction():
        for (table, col), n in todo.items():
            c.execute(_on("LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE", table, col))
            done = c.execute(_on(CHANGE, table, col), {**keys, "all": everything}).rowcount
            if done != n:
                raise psycopg.DataError  # 有一条没转对，或刚好有别的程序写进来：整体不动
        if not mark:
            c.execute(
                "INSERT INTO ironm_key_check (content) VALUES (pg_temp.seal(%s, %s))", (CHECK, key)
            )
        c.execute(
            "UPDATE ironm_key_check SET dirty = dirty || %s::text[]",
            (sorted({t for t, _ in todo}),),
        )
    if todo:
        print("数据库加密：都换好了")
    _clean(c)


def _clean(c: psycopg.Connection[Any]) -> None:
    """动过的表整理一遍，旧密文不留在数据库文件里。没做成不碍事，下次启动再做。"""
    for table in dict.fromkeys(_rows(c, "SELECT dirty FROM ironm_key_check")[0][0]):
        try:
            c.execute(_on("VACUUM (FULL, ANALYZE) {table}", table, ""))
        except psycopg.Error as e:
            print(
                f"数据库加密：{table} 的旧内容没清掉（{type(e).__name__}），不影响使用，下次启动再清"
            )
        else:
            c.execute("UPDATE ironm_key_check SET dirty = array_remove(dirty, %s)", (table,))


def _wait_until_alone(c: psycopg.Connection[Any], wait: float) -> None:
    """别的程序还拿着旧密钥在写的话，转完又会混进旧的：等它们断开。"""
    until = time.monotonic() + wait
    while True:
        others = _rows(c, """
            SELECT DISTINCT coalesce(nullif(application_name, ''), '没写名字的程序') || '（' || coalesce(host(client_addr), '本机') || '）'
              FROM pg_stat_activity
             WHERE datname = current_database() AND usesysid IS NOT NULL AND pid <> pg_backend_pid()
        """)  # fmt: skip
        if not others:
            return
        if time.monotonic() >= until:
            sys.exit("没有启动：数据库里的内容要换一把密钥加密，但还有别的程序连着："
                     f"{'、'.join(o[0] for o in others)}。多半是另一个还开着的 IronM，先把它停掉再启动。数据没动。")  # fmt: skip
        time.sleep(1)


def _on(text: str, table: str, col: str) -> sql.Composed:
    return sql.SQL(text).format(table=sql.Identifier(table), col=sql.Identifier(col))


def _rows(c: psycopg.Connection[Any], text: Any, args: Any = None) -> list[Any]:
    return c.execute(text, args).fetchall()


def own_key() -> str:
    """网站用的密钥；没设或还是公开的默认值就不启动。"""
    key = os.environ.get(NAME, "")
    if key in ("", PUBLIC):
        sys.exit(f"没有启动：.env 里没有 {NAME}（数据库内容的加密密钥），或者还是公开的默认值。"
                 "在 iron-m 目录里跑一次，会随机生成一把补进去：\n\n"
                 "  .venv/bin/python -m ironm_agent.content_key .env\n")  # fmt: skip
    return key


def add_to_env(path: Path) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    mine = [x for x in lines if x.split("=")[0].removeprefix("export ").strip() == NAME]
    blank = [
        x for x in mine if re.sub(r"\s+#.*", "", x.partition("=")[2]).strip(" '\"") in ("", PUBLIC)
    ]
    if len(mine) > len(blank):
        return
    lines = [x for x in lines if x not in blank]
    lines += ["", "# 数据库里聊天、计划、记忆、模型密钥这些内容的加密密钥（§425）。丢了就永远打不开：备份数据库时把这个文件一起备",
              f"{NAME}={secrets.token_hex(32)}", ""]  # fmt: skip
    with path.open("r+", encoding="utf-8") as f:
        f.write("\n".join(lines))
        f.truncate()
        f.flush()
        os.fsync(f.fileno())  # 先落盘：数据转好了密钥却没存下，就全打不开了
    print(f"{path.name} 里补了一把数据库内容的加密密钥（{NAME}），备份数据库时把这个文件一起备")


if __name__ == "__main__":
    add_to_env(Path(sys.argv[1]))
