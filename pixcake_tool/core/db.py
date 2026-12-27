#!/usr/bin/env python3
"""SQLite 只读访问与一致快照工具。

所有对真实数据的读取都必须走 ``open_readonly``（``mode=ro`` URI）；
需要分析/打包时用 ``backup_database`` 生成一致快照（会合并 WAL）。
**注意**：Windows 下 SQLite 打开不存在的路径会创建 0 字节文件，因此打开前必须先判断存在。
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pixcake_tool.util.log import log


def _file_uri(path: Path, mode: str) -> str:
    # Windows 路径需要正斜杠，并用 URI 转义 ''?' '#' '%' 等字符
    raw = Path(path).resolve().as_posix()
    for char in ("%", "?", "#"):
        raw = raw.replace(char, f"%{ord(char):02X}")
    return f"file:{raw}?mode={mode}"


def open_readonly(path: str | Path) -> sqlite3.Connection:
    """以只读方式打开数据库；文件不存在直接抛 ``FileNotFoundError``（避免 SQLite 创建空文件）。"""
    db_path = Path(path)
    if not db_path.is_file():
        raise FileNotFoundError(f"数据库不存在: {db_path}")
    return sqlite3.connect(_file_uri(db_path, "ro"), uri=True)


@contextmanager
def readonly(path: str | Path) -> Iterator[sqlite3.Connection]:
    conn = open_readonly(path)
    try:
        yield conn
    finally:
        conn.close()


def open_readwrite(path: str | Path) -> sqlite3.Connection:
    """在**副本**上以读写方式打开（仅用于工作副本，切勿直接指向真实库）。"""
    db_path = Path(path)
    if not db_path.is_file():
        raise FileNotFoundError(f"数据库不存在: {db_path}")
    return sqlite3.connect(_file_uri(db_path, "rw"), uri=True)


def backup_database(src: str | Path, dst: str | Path) -> Path:
    """用 ``sqlite3.Connection.backup()`` 生成一致快照（合并 WAL），返回快照路径。"""
    src_path, dst_path = Path(src), Path(dst)
    if not src_path.is_file():
        raise FileNotFoundError(f"数据库不存在: {src_path}")
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    source = open_readonly(src_path)
    target = sqlite3.connect(dst_path)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return dst_path


def list_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return [row[0] for row in rows]


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def table_row_count(conn: sqlite3.Connection, table: str) -> int:
    row = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
    return int(row[0]) if row else 0


def collect_table_stats(path: str | Path) -> dict[str, int]:
    """返回 ``{表名: 行数}``，用于 manifest 中的校验信息。"""
    stats: dict[str, int] = {}
    try:
        with readonly(path) as conn:
            for table in list_tables(conn):
                stats[table] = table_row_count(conn, table)
    except (sqlite3.Error, FileNotFoundError) as exc:
        log.warning(f"统计数据库表行数失败 {path}: {exc}")
    return stats


def integrity_check(path: str | Path) -> tuple[bool, str]:
    """对数据库执行 ``PRAGMA integrity_check``。"""
    try:
        with readonly(path) as conn:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
    except (sqlite3.Error, FileNotFoundError) as exc:
        return False, str(exc)
    messages = [str(row[0]) for row in rows]
    ok = messages == ["ok"]
    return ok, "; ".join(messages)
