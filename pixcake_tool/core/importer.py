#!/usr/bin/env python3
"""导入服务：冲突处理、备份、事务写入与回滚。

流程（调研文档 §5.3）：
1. 读包 + 校验（格式/格式版本/文件完整性）；
2. 版本判定（导出端 > 本机 ⇒ 拒绝）；
3. 选择目标账户、处理名称冲突（强制改名）与项目 ID 冲突（重新生成）；
4. 路径核对与重映射（外部原图缺失时按根目录映射）；
5. 在临时目录准备好数据库副本与工作区文件后落位，并事务写入 ``user-base.db``；
6. 任一步失败自动回滚（删除新建目录、恢复 ``user-base.db`` 备份）。
"""

import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from pixcake_tool.core import package as pkg
from pixcake_tool.core.db import backup_database, collect_table_stats, integrity_check, readonly, table_columns
from pixcake_tool.core.models import ImportPlan, Manifest
from pixcake_tool.core.paths import AccountInfo, PixCakeEnv
from pixcake_tool.core.remap import PathMapper, common_ancestors, ref_exists
from pixcake_tool.core.rewrite import map_path_list, map_path_value, rewrite_database
from pixcake_tool.core.versioning import check_app_version, check_package_header
from pixcake_tool.util.log import log


class ImportError_(RuntimeError):
    """导入失败（可回滚）。"""


@dataclass
class ImportResult:
    plan: ImportPlan
    ok: bool = False
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    new_project_id: int | None = None
    new_project_name: str | None = None
    files_copied: int = 0
    backup_dir: Path | None = None
    rewrite_summary: str = ""


# ---------------------------------------------------------------- 包准备


def prepare_package(env: PixCakeEnv, package_path: Path) -> tuple[Manifest, list[str]]:
    """读包并做格式/版本/完整性校验，返回 ``(manifest, 警告列表)``；不通过时抛 ``ImportError_``。"""
    manifest = pkg.read_manifest(package_path)
    header = check_package_header(manifest)
    if header.rejected:
        raise ImportError_(header.message)

    warnings: list[str] = []
    version_check = check_app_version(manifest.source.app_version, env.app_version)
    if version_check.rejected:
        raise ImportError_(version_check.message)
    if version_check.needs_confirm:
        warnings.append(version_check.message)

    problems = pkg.verify_package(package_path, manifest)
    if problems:
        raise ImportError_("包完整性校验失败：" + "；".join(problems[:5]))
    return manifest, warnings


# ---------------------------------------------------------------- 冲突处理


def project_name_exists(account: AccountInfo, name: str) -> bool:
    """目标账户中是否已存在同名项目（``recycle_bin_project`` 中的名称也算冲突）。"""
    with readonly(account.base_db) as conn:
        row = conn.execute("SELECT 1 FROM project WHERE name = ? LIMIT 1", (name,)).fetchone()
        if row:
            return True
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "recycle_bin_project" in tables:
            return (
                conn.execute("SELECT 1 FROM recycle_bin_project WHERE name = ? LIMIT 1", (name,)).fetchone() is not None
            )
    return False


def suggest_import_name(account: AccountInfo, name: str) -> str:
    """为冲突的项目名生成一个可用建议名（追加 ``_导入`` / ``_导入2``…）。"""
    if not project_name_exists(account, name):
        return name
    candidate = f"{name}_导入"
    index = 2
    while project_name_exists(account, candidate):
        candidate = f"{name}_导入{index}"
        index += 1
    return candidate


def project_id_exists(account: AccountInfo, project_id: int) -> bool:
    """项目 ID 是否冲突（表 + AppData 目录 + 工作区目录 + 回收站）。"""
    if account.project_data_dir(project_id).exists() or account.project_workspace_dir(project_id).exists():
        return True
    with readonly(account.base_db) as conn:
        if conn.execute("SELECT 1 FROM project WHERE id = ? LIMIT 1", (project_id,)).fetchone():
            return True
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "recycle_bin_project" in tables:
            return (
                conn.execute("SELECT 1 FROM recycle_bin_project WHERE id = ? LIMIT 1", (project_id,)).fetchone()
                is not None
            )
    return False


def generate_project_id(account: AccountInfo) -> int:
    """生成不冲突的 9 位项目 ID（取当前最大值 + 1 起递增，超出范围后退化为随机）。"""
    with readonly(account.base_db) as conn:
        row = conn.execute("SELECT MAX(id) FROM project").fetchone()
        max_id = int(row[0]) if row and row[0] is not None else 0
    candidate = max(max_id + 1, 100_000_000)
    for _ in range(10000):
        if not project_id_exists(account, candidate):
            return candidate
        candidate += 1
    import random

    while True:  # pragma: no cover - 极端情况
        candidate = random.randint(100_000_000, 999_999_999)
        if not project_id_exists(account, candidate):
            return candidate


# ---------------------------------------------------------------- 路径规划


def plan_external_refs(
    manifest: Manifest,
    root_mappings: dict[str, str] | None = None,
) -> tuple[list[str], list[tuple[str, int]]]:
    """返回 ``(仍缺失的外部原图列表, 缺失父目录聚类)``。"""
    mapper = PathMapper(
        old_user_id=manifest.source.user_id,
        new_user_id=manifest.source.user_id,
        old_project_id=manifest.source.project_id,
        new_project_id=manifest.source.project_id,
        old_workspace_root=None,
        new_workspace_root=None,
        root_mappings=root_mappings or {},
    )
    still_missing: list[str] = []
    for path in manifest.external_refs.original_images:
        mapped, _ = mapper.map_external(path)
        if not ref_exists(mapped, "external_image"):
            still_missing.append(path)
    # 外部目录只在完全没有命中时作为提示，不参与「外部原图缺失」计数
    for path in manifest.external_refs.original_dirs:
        mapped, _ = mapper.map_external(path)
        if not ref_exists(mapped, "external_dir") and mapped not in still_missing:
            still_missing.append(mapped)
    return still_missing, common_ancestors(still_missing)


def build_plan(
    env: PixCakeEnv,
    account: AccountInfo,
    package_path: Path,
    manifest: Manifest,
    new_name: str | None = None,
    root_mappings: dict[str, str] | None = None,
) -> ImportPlan:
    """构造导入计划（不改动任何数据）。"""
    old_pid = manifest.source.project_id
    new_pid = generate_project_id(account) if project_id_exists(account, old_pid) else old_pid

    old_name = manifest.source.project_name
    project_name = new_name or old_name
    renamed = project_name != old_name

    missing, _ = plan_external_refs(manifest, root_mappings)
    missing_files = 0
    return ImportPlan(
        package_path=Path(package_path),
        manifest=manifest,
        target_user_id=account.user_id,
        old_project_id=old_pid,
        new_project_id=new_pid,
        project_name=project_name,
        renamed=renamed,
        missing_external=len(missing),
        missing_files=missing_files,
        root_mappings=root_mappings or {},
        path_warnings=[f"仍有 {len(missing)} 个外部原图缺失（可继续导入，参数不丢，但运行时需重新指向原图）"]
        if missing
        else [],
    )


# ---------------------------------------------------------------- 执行


def build_project_row(
    columns: list[str],
    template: dict[str, object] | None,
    new_pid: int,
    new_user_id: int,
    new_name: str,
    mapper: PathMapper,
    thumbnail_count: int,
) -> dict[str, object]:
    """构造要写入目标 ``user-base.db`` 的 ``project`` 行。

    - ``template``：导出端该项目的 ``project`` 行（来自包内快照，保留创建时间、策略等设置）；
    - 目标库中不存在旧行时，也能仅凭模板完整重建该行（跨账户 / 目标库已无该项目的情况）。
    """
    now_ms = int(datetime.now().timestamp() * 1000)
    data: dict[str, object] = dict.fromkeys(columns)
    if template:
        data.update({key: value for key, value in template.items() if key in data})
    data["id"] = new_pid
    data["userId"] = new_user_id
    data["name"] = new_name
    data["type"] = data.get("type") or 1
    data["thumbnailCount"] = thumbnail_count
    data["created_time"] = data.get("created_time") or now_ms
    data["update_time"] = now_ms
    data["visit_time"] = now_ms
    data["disable"] = 0
    data["importTimes"] = int(data.get("importTimes") or 0) + 1
    # 云 / NAS / ERP 的**路径**字段清空（这些路径指向导出端机器，导入端必然失效）；
    # 状态字段（cloudProjectFrom / cloudSyncStatus / nasConnectType / erpImportTaskId ...）**保留原值**：
    # 应用的项目列表查询依赖这些列参与比较，置 NULL 会让该行在「最近浏览 / 本地项目」里被过滤掉。
    for column in (
        "cloudId",
        "cloudSavePath",
        "nasAbsolutePath",
        "nasOriginImagePath",
        "nasExportPath",
        "nasLocalCachePath",
    ):
        if column in data:
            data[column] = None
    data.setdefault("cloudProjectFrom", -1)
    data.setdefault("cloudSyncStatus", -1)
    data.setdefault("nasConnectType", -1)
    data.setdefault("erpImportTaskId", -1)
    for column in ("cloudDeleteType", "preId", "cheeseSelectionStatus", "nasImageStorageMode"):
        data.setdefault(column, 0)
    data.setdefault("erpNo", "")
    if "cloudIsDeleted" in data:
        data["cloudIsDeleted"] = 0
    for column in ("projectIcon", "path", "lastSelectImagePath", "temporaryStoragePath"):
        value = data.get(column)
        if isinstance(value, str):
            data[column] = map_path_list(value, mapper) if "," in value else map_path_value(value, mapper)
    return data


def _insert_project_row(conn: sqlite3.Connection, data: dict[str, object]) -> None:
    columns = table_columns(conn, "project")
    payload = {key: value for key, value in data.items() if key in columns}
    names = list(payload)
    placeholders = ", ".join("?" for _ in names)
    columns_sql = ", ".join(f'"{name}"' for name in names)
    conn.execute(f'INSERT INTO "project" ({columns_sql}) VALUES ({placeholders})', [payload[name] for name in names])


def _clone_related_rows(conn: sqlite3.Connection, old_pid: int, new_pid: int, new_user_id: int) -> list[str]:
    """同步目标 ``user-base.db`` 中其它含 ``projectId`` 的表。

    目标库中原本就属于该项目的行 → 复制一份并改号；若目标库没有（跨账户/新机器），
    但包内模板带了对应行，则直接按模板插入。
    """
    touched: list[str] = []
    tables = [
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
    ]
    for table in tables:
        if table in ("project", "recycle_bin_project"):
            continue
        columns = table_columns(conn, table)
        id_columns = [col for col in columns if col in ("projectId", "project_id", "localProjectId")]
        if not id_columns:
            continue
        where = " OR ".join(f'"{col}" = ?' for col in id_columns)
        try:
            rows = conn.execute(f'SELECT * FROM "{table}" WHERE {where}', tuple(old_pid for _ in id_columns)).fetchall()
        except sqlite3.Error:
            continue
        if not rows:
            continue
        has_pk = any(row[1] == "id" and row[5] for row in conn.execute(f'PRAGMA table_info("{table}")'))
        for row in rows:
            record = dict(zip(columns, row, strict=False))
            if has_pk and "id" in record:
                record.pop("id", None)
            for col in id_columns:
                if str(record.get(col)) == str(old_pid):
                    record[col] = new_pid if col != "project_id" else str(new_pid)
            if "userId" in record:
                record["userId"] = new_user_id
            names = list(record)
            conn.execute(
                f'INSERT INTO "{table}" ({", ".join(f"{chr(34)}{n}{chr(34)}" for n in names)})'
                f" VALUES ({', '.join('?' for _ in names)})",
                [record[name] for name in names],
            )
        touched.append(table)
    return touched


def _prepare_databases(
    plan: ImportPlan,
    mapper: PathMapper,
    extracted: Path,
    work_dir: Path,
) -> tuple[Path, Path | None, str, int]:
    """解包后的数据库改写（工作副本），返回 ``(project.db 路径, craft.db 路径, 摘要, 缩略图行数)``。"""
    work_project_db = work_dir / "project.db"
    work_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(extracted / pkg.PROJECT_DB_NAME, work_project_db)
    project_stats = rewrite_database(work_project_db, mapper)

    work_craft_db: Path | None = None
    summary = f"project.db：{project_stats.describe()}"
    if plan.manifest.craft_db and (extracted / pkg.CRAFT_DB_NAME).is_file():
        work_craft_db = work_dir / "craft.db"
        shutil.copy2(extracted / pkg.CRAFT_DB_NAME, work_craft_db)
        craft_stats = rewrite_database(work_craft_db, mapper)
        summary += f"；craft.db：{craft_stats.describe()}"

    ok, message = integrity_check(work_project_db)
    if not ok:
        raise ImportError_(f"改写后的 project.db 完整性校验失败: {message}")
    thumb_count = collect_table_stats(work_project_db).get("thumbnail", plan.manifest.source.thumbnail_count)
    return work_project_db, work_craft_db, summary, int(thumb_count or 0)


def _write_user_base(
    account: AccountInfo,
    plan: ImportPlan,
    mapper: PathMapper,
    thumbnail_count: int,
    notify: Callable[[str], None],
) -> list[str]:
    """在单个事务中插入 ``project`` 行并同步附属表；失败时回滚事务。"""
    conn = sqlite3.connect(account.base_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        columns = table_columns(conn, "project")
        row_data = build_project_row(
            columns,
            plan.manifest.extra.get("project_row_template"),
            plan.new_project_id,
            account.user_id,
            plan.project_name,
            mapper,
            thumbnail_count,
        )
        _insert_project_row(conn, row_data)
        touched = _clone_related_rows(conn, plan.old_project_id, plan.new_project_id, account.user_id)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if touched:
        notify(f"同步附属表: {', '.join(touched)}")
    return touched


def import_package(
    env: PixCakeEnv,
    account: AccountInfo,
    plan: ImportPlan,
    progress: Callable[[str], None] | None = None,
    backup_root: Path | None = None,
) -> ImportResult:
    """按计划执行导入（带备份与自动回滚）。

    任一步失败：删除本次新建的项目目录 / 工作区目录，并从备份恢复 ``user-base.db``。
    """
    notify = progress or (lambda message: log.info(message))
    result = ImportResult(plan=plan)
    manifest = plan.manifest
    old_pid, new_pid = plan.old_project_id, plan.new_project_id
    new_data_dir = account.project_data_dir(new_pid)
    new_workspace_dir = account.project_workspace_dir(new_pid)
    backup_dir = Path(backup_root or "./backups") / f"{new_pid}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    mapper = PathMapper(
        old_user_id=manifest.source.user_id,
        new_user_id=account.user_id,
        old_project_id=old_pid,
        new_project_id=new_pid,
        old_workspace_root=Path(manifest.source.app_data_path) if manifest.source.app_data_path else None,
        new_workspace_root=env.workspace_root,
        root_mappings=plan.root_mappings,
    )

    created_dirs: list[Path] = []
    base_backup: Path | None = None
    files_copied = 0
    summary = ""
    committed = False
    try:
        with tempfile.TemporaryDirectory(prefix="pixcake-import-") as tmp:
            tmp_dir = Path(tmp)
            extracted = pkg.extract_package(plan.package_path, tmp_dir / "extract")
            notify("项目包已解压，开始改写数据库副本")

            work_project_db, work_craft_db, summary, thumb_count = _prepare_databases(
                plan, mapper, extracted, tmp_dir / "work"
            )
            notify(f"数据库改写完成：{summary}")

            # ---- 落位 AppData 项目目录
            try:
                new_data_dir.mkdir(parents=True, exist_ok=False)
            except FileExistsError as exc:
                raise ImportError_(f"目标目录已存在: {new_data_dir}") from exc
            created_dirs.append(new_data_dir)
            shutil.copy2(work_project_db, new_data_dir / "project.db")
            if work_craft_db is not None:
                shutil.copy2(work_craft_db, new_data_dir / "craft.db")

            # ---- 落位工作区文件
            new_workspace_dir.mkdir(parents=True, exist_ok=False)
            created_dirs.append(new_workspace_dir)
            files_copied = pkg.copy_workspace_files(extracted, account.workspace_user_dir, new_pid)
            notify(f"工作区文件复制完成：{files_copied} 个")

            # ---- 备份 user-base.db 后写入
            backup_dir.mkdir(parents=True, exist_ok=True)
            base_backup = backup_database(account.base_db, backup_dir / "user-base.db")
            result.backup_dir = backup_dir
            notify(f"已备份 user-base.db → {base_backup}")
            _write_user_base(account, plan, mapper, thumb_count, notify)
            _verify_written(account, plan.new_project_id, created_dirs)
            committed = True
    except Exception as exc:
        result.ok = False
        result.error = str(exc) if isinstance(exc, ImportError_) else f"导入失败：{exc}"
        if not isinstance(exc, ImportError_):
            log.exception("导入过程中发生未预期错误")
        _rollback(account, created_dirs, base_backup)
        raise ImportError_(result.error) from exc

    if committed:
        result.ok = True
        result.new_project_id = new_pid
        result.new_project_name = plan.project_name
        result.files_copied = files_copied
        result.rewrite_summary = summary
        result.warnings.extend(plan.path_warnings)
    return result


def _verify_written(account: AccountInfo, project_id: int, created_dirs: list[Path]) -> None:
    """写入后的自检：``project`` 行、项目数据库、工作区目录都必须存在。"""
    with readonly(account.base_db) as conn:
        row = conn.execute("SELECT id FROM project WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise ImportError_("自检失败：user-base.db 中未找到新写入的项目行")
    if not (account.project_data_dir(project_id) / "project.db").is_file():
        raise ImportError_("自检失败：项目目录中缺少 project.db")
    if not account.project_workspace_dir(project_id).is_dir():
        raise ImportError_(f"自检失败：工作区目录不存在 {account.project_workspace_dir(project_id)}")
    log.debug(f"写入自检通过：project_id={project_id}，新建目录 {len(created_dirs)} 个")


def _rollback(account: AccountInfo, created_dirs: list[Path], base_backup: Path | None) -> None:
    """删除本次新建的目录，并恢复 ``user-base.db`` 备份。"""
    for path in reversed(created_dirs):
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
            log.warning(f"回滚：已删除 {path}")
    if base_backup is not None and base_backup.is_file():
        shutil.copy2(base_backup, account.base_db)
        log.warning("回滚：已从备份恢复 user-base.db")


def undo_import(account: AccountInfo, project_id: int, backup_path: Path | None = None) -> None:
    """撤销一次导入：删除新建目录（可选恢复 ``user-base.db`` 备份）。"""
    for path in (account.project_data_dir(project_id), account.project_workspace_dir(project_id)):
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
            log.warning(f"已删除: {path}")
    if backup_path and backup_path.is_file():
        shutil.copy2(backup_path, account.base_db)
        log.warning("已恢复 user-base.db")
