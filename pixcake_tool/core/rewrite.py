#!/usr/bin/env python3
"""导入时的数据库改写：项目 ID 改号、路径段/前缀替换、JSON 列改写。

全部操作作用于**导入前复制出来的工作副本**，不会触碰真实数据。
"""

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from pixcake_tool.core.db import table_columns
from pixcake_tool.core.remap import PathMapper, classify, is_workspace_rel, split_list
from pixcake_tool.util.log import log

#: 值为「项目 ID（整数）」的列
_PROJECT_ID_INT_COLUMNS = {"projectId", "localProjectId"}
#: 值为「项目 ID（文本）」的列
_PROJECT_ID_TEXT_COLUMNS = {"project_id"}
#: 值为「逗号分隔的项目 ID 列表」的列
_PROJECT_ID_LIST_COLUMNS = {"cluster_ids"}
#: 值为「路径」的列（做段替换 / 前缀映射）
_PATH_COLUMNS = {
    "projectIcon",
    "path",
    "lastSelectImagePath",
    "temporaryStoragePath",
    "nasAbsolutePath",
    "nasOriginImagePath",
    "nasExportPath",
    "presetJsonPath",
    "paletteJsonPath",
    "icon",
    "iconPath",
    "cfgPath",
    "palettePath",
    "beautifyCfgPath",
    "craftThumbFile",
}
#: 路径清单型列（逗号分隔）
_PATH_LIST_COLUMNS = {"projectIcon", "path", "nasOriginImagePath", "nasExportPath"}
#: JSON 文本列（内部可能含路径）
_JSON_COLUMNS = {"optExtInfo", "paletteCfg", "exportConfigJson", "nasChooseTypesetPath"}
#: 单值外部路径列
_EXTERNAL_COLUMNS = {"originalImagePath", "importParentPath", "originalFilePath"}
_URL_PREFIX_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
#: 需要一并读取以推断 extendId 的列
_EXTRA_SELECT = {"extendId", "originalImagePath"}


@dataclass
class RewriteStats:
    rows_scanned: int = 0
    rows_changed: int = 0
    fields_changed: int = 0
    extend_id_changed: int = 0
    warnings: list[str] = field(default_factory=list)

    def describe(self) -> str:
        return (
            f"扫描 {self.rows_scanned} 行，改写 {self.rows_changed} 行 / {self.fields_changed} 个字段"
            f"（extendId {self.extend_id_changed} 条）"
        )


def map_path_value(value: str, mapper: PathMapper) -> str:
    """对单个路径字段做映射（工作区段替换 / 工作区前缀替换 / 外部根映射）。"""
    text = value.strip()
    if not text or text.upper() == "NULL" or _URL_PREFIX_RE.match(text):
        return value
    if is_workspace_rel(text):
        return mapper.map_workspace(text, "workspace_rel")
    kind = classify(text, mapper.old_workspace_root)
    if kind == "workspace_abs":
        return mapper.map_workspace(text, kind)
    if kind == "other":
        mapped, _ = mapper.map_external(text)
        return mapped
    return value


def map_path_list(value: str, mapper: PathMapper, sep: str = ",") -> str:
    """映射逗号分隔的路径清单。"""
    parts = split_list(value, sep)
    if not parts:
        return value
    return ",".join(map_path_value(part, mapper) for part in parts)


def _rewrite_extend_id(record: dict, columns: set[str], new_pid: int, mapper: PathMapper) -> str | None:
    """改写 ``extendId``：标准格式 ``<原图路径>_<pid>`` 时按（已映射的）原图路径重建。"""
    extend_id = record.get("extendId")
    if not extend_id:
        return None
    extend_id = str(extend_id)
    suffix_old = f"_{mapper.old_project_id}"
    original_path = record.get("originalImagePath")
    if "originalImagePath" in columns and original_path:
        original_text = str(original_path)
        if not extend_id.startswith(original_text + "_") and not extend_id.endswith(suffix_old):
            # 老格式（<路径>_<路径>），不做改写
            return None
        mapped_path = map_path_value(original_text, mapper)
        expected = f"{mapped_path}_{new_pid}"
        return None if extend_id == expected else expected
    if extend_id.endswith(suffix_old):
        return f"{extend_id[: -len(suffix_old)]}_{new_pid}"
    return None


def rewrite_table(conn: sqlite3.Connection, table: str, mapper: PathMapper, stats: RewriteStats) -> None:
    """改写单张表中的项目 ID 与路径字段。"""
    columns = table_columns(conn, table)
    if not columns:
        return
    column_set = set(columns)
    wanted = [
        col
        for col in columns
        if col in _PROJECT_ID_INT_COLUMNS
        or col in _PROJECT_ID_TEXT_COLUMNS
        or col in _PROJECT_ID_LIST_COLUMNS
        or col in _PATH_COLUMNS
        or col in _JSON_COLUMNS
        or col in _EXTRA_SELECT
    ]
    if not wanted:
        return
    select_sql = ", ".join(f'"{col}"' for col in wanted)
    try:
        rows = conn.execute(f'SELECT {select_sql}, rowid FROM "{table}"').fetchall()
    except sqlite3.Error as exc:
        log.debug(f"读取 {table} 失败: {exc}")
        return

    for row in rows:
        rowid = row[-1]
        record = dict(zip(wanted, row[:-1], strict=False))
        stats.rows_scanned += 1
        updates: dict[str, object] = {}
        for column in wanted:
            value = record.get(column)
            if value is None or isinstance(value, bytes):
                continue
            text = str(value)
            if column in _PROJECT_ID_INT_COLUMNS:
                if text == str(mapper.old_project_id):
                    updates[column] = mapper.new_project_id
            elif column in _PROJECT_ID_TEXT_COLUMNS:
                if text == str(mapper.old_project_id):
                    updates[column] = str(mapper.new_project_id)
            elif column in _PROJECT_ID_LIST_COLUMNS:
                ids = split_list(text)
                if str(mapper.old_project_id) in ids:
                    updates[column] = ",".join(
                        str(mapper.new_project_id) if item == str(mapper.old_project_id) else item for item in ids
                    )
            elif column in _JSON_COLUMNS:
                new_text, count = mapper.rewrite_json_text(text)
                if count and new_text != text:
                    try:
                        json.loads(new_text)
                    except ValueError:
                        stats.warnings.append(f"{table}.{column} 改写后不是合法 JSON，已跳过")
                        continue
                    updates[column] = new_text
            elif column == "extendId":
                new_extend = _rewrite_extend_id(record, column_set, mapper.new_project_id, mapper)
                if new_extend and new_extend != text:
                    updates[column] = new_extend
                    stats.extend_id_changed += 1
            elif column in _PATH_COLUMNS:
                mapped = map_path_list(text, mapper) if column in _PATH_LIST_COLUMNS else map_path_value(text, mapper)
                if mapped != text:
                    updates[column] = mapped
            elif column in _EXTERNAL_COLUMNS:
                mapped = map_path_value(text, mapper)
                if mapped != text:
                    updates[column] = mapped
        if not updates:
            continue
        stats.rows_changed += 1
        stats.fields_changed += len(updates)
        set_clause = ", ".join(f'"{col}" = ?' for col in updates)
        conn.execute(f'UPDATE "{table}" SET {set_clause} WHERE rowid = ?', (*updates.values(), rowid))


def rewrite_database(db_path: Path, mapper: PathMapper) -> RewriteStats:
    """改写整个数据库文件（工作副本）中的项目 ID 与路径，返回统计信息。"""
    stats = RewriteStats()
    conn = sqlite3.connect(db_path)
    try:
        tables = [
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
        ]
        with conn:
            for table in tables:
                rewrite_table(conn, table, mapper, stats)
    finally:
        conn.close()
    return stats
