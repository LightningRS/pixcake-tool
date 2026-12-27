#!/usr/bin/env python3
"""导出服务（只读）。

流程：读 ``user-base.db`` 列表 → 对选中项目生成 ``project.db`` / ``craft.db`` 一致快照 →
收集工作区文件与外部路径引用 → 写出 ``.pxproj`` 包。全程只读真实数据。
"""

import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pixcake_tool.core import package as pkg
from pixcake_tool.core.db import backup_database, collect_table_stats, readonly
from pixcake_tool.core.models import (
    DbEntry,
    ExternalRefs,
    FileEntry,
    Manifest,
    ManifestSource,
    ProjectRow,
)
from pixcake_tool.core.paths import AccountInfo, PixCakeEnv
from pixcake_tool.core.remap import (
    CRAFT_DB_PATH_COLUMNS,
    PROJECT_DB_PATH_COLUMNS,
    USERBASE_PROJECT_COLUMNS,
    collect_refs_from_conn,
    collect_workspace_files,
    dedupe_refs,
    ref_exists,
    split_list,
)
from pixcake_tool.util.log import log

#: 「当前生效」的修图记录所在表（缺失才值得提示；``_bak`` 历史记录大量指向已归档文件，不提示）
ACTIVE_REF_TABLES = {"thumb_opt_record", "presets_config_detail", "presets_suit", "fr_cluster2thumb"}


def _resolve_workspace_ref(ref, workspace_root: Path) -> bool:
    """工作区引用是否真实存在。"""
    if ref.kind == "workspace_rel":
        return (workspace_root / ref.value).is_file()
    return Path(ref.value).is_file()


@dataclass
class ExportResult:
    project: ProjectRow
    package_path: Path | None = None
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    file_count: int = 0
    total_size: int = 0
    missing_refs: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.error is None and self.package_path is not None


def list_projects(env: PixCakeEnv, account: AccountInfo) -> list[ProjectRow]:
    """读取账户下全部项目（包含 ``disable=1``）。"""
    projects: list[ProjectRow] = []
    with readonly(account.base_db) as conn:
        rows = conn.execute(
            "SELECT id, name, userId, thumbnailCount, appVersion, currentVersion, projectDBVersion,"
            " linkVersion, disable, update_time, projectIcon, path FROM project ORDER BY update_time DESC"
        ).fetchall()
    for row in rows:
        (
            pid,
            name,
            user_id,
            thumb_count,
            app_version,
            current_version,
            pdb_version,
            link_version,
            disable,
            update_time,
            icon,
            path,
        ) = row
        project_id = int(pid)
        projects.append(
            ProjectRow(
                id=project_id,
                name=name or f"project_{project_id}",
                user_id=int(user_id or account.user_id),
                thumbnail_count=int(thumb_count or 0),
                app_version=app_version,
                current_version=current_version,
                project_db_version=pdb_version,
                link_version=link_version,
                disable=bool(disable),
                update_time=update_time,
                project_icon=icon,
                path=path,
                has_project_db=(account.project_data_dir(project_id) / "project.db").is_file(),
                has_workspace=account.project_workspace_dir(project_id).is_dir(),
            )
        )
    return projects


def _project_row_template(account: AccountInfo, project_id: int) -> dict[str, object]:
    """导出端 ``project`` 行（导入时作为构造新行的模板，保留创建时间与各类设置）。"""
    with readonly(account.base_db) as conn:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(project)")]
        row = conn.execute("SELECT * FROM project WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        return {}
    data = dict(zip(columns, row, strict=False))
    # 这些字段在导入时会被重新计算
    for key in ("id", "userId", "name", "thumbnailCount", "update_time", "visit_time", "importTimes"):
        data.pop(key, None)
    return data


def _entry(archive_path: str, source: Path) -> DbEntry:
    return DbEntry(
        path=archive_path,
        sha256=pkg.sha256_file(source),
        size=source.stat().st_size,
        tables=collect_table_stats(source),
    )


def export_project(
    env: PixCakeEnv,
    account: AccountInfo,
    project: ProjectRow,
    export_dir: Path,
    slim: bool = False,
    progress: Callable[[str], None] | None = None,
) -> ExportResult:
    """导出单个项目为 ``.pxproj`` 包（只读）。"""
    notify = progress or (lambda message: log.info(message))
    result = ExportResult(project=project)
    data_dir = account.project_data_dir(project.id)
    workspace_dir = account.project_workspace_dir(project.id)
    project_db = data_dir / "project.db"
    craft_db = data_dir / "craft.db"

    if not project_db.is_file():
        result.error = f"项目数据库不存在: {project_db}"
        return result

    target = pkg.default_package_path(Path(export_dir), project.name, project.id)
    original = target
    number = 2
    while target.exists():
        target = original.with_stem(f"{original.stem} ({number})")
        number += 1
    with tempfile.TemporaryDirectory(prefix="pixcake-export-") as tmp:
        tmp_dir = Path(tmp)
        snapshot = backup_database(project_db, tmp_dir / "project.db")
        notify(f"[{project.name}] project.db 快照完成（{snapshot.stat().st_size // 1024} KB）")
        craft_snapshot: Path | None = None
        if craft_db.is_file():
            craft_snapshot = backup_database(craft_db, tmp_dir / "craft.db")

        # ---- 收集路径引用（用于 manifest.external_refs 与缺失统计）
        with readonly(project_db) as conn:
            refs = collect_refs_from_conn(conn, "project", PROJECT_DB_PATH_COLUMNS, env.workspace_root)
        refs = dedupe_refs(refs)
        if craft_snapshot is not None:
            with readonly(craft_snapshot) as conn:
                refs += dedupe_refs(collect_refs_from_conn(conn, "craft", CRAFT_DB_PATH_COLUMNS, env.workspace_root))
        with readonly(account.base_db) as conn:
            base_refs = collect_refs_from_conn(
                conn, "user-base", USERBASE_PROJECT_COLUMNS, env.workspace_root, where="id = ?", params=(project.id,)
            )

        external_images: list[str] = []
        external_dirs: list[str] = []
        for ref in base_refs:
            if ref.column == "path" and ref.kind == "external_image":
                external_images.append(ref.value)
            elif ref.kind == "external_dir":
                external_dirs.append(ref.value)
        for ref in refs:
            if ref.kind == "external_image":
                external_images.append(ref.value)
            elif ref.kind == "external_dir":
                external_dirs.append(ref.value)
        external_images = list(dict.fromkeys(external_images))
        external_dirs = [path for path in dict.fromkeys(external_dirs) if path not in external_images]
        for path in split_list(project.path):
            if path not in external_images:
                external_images.append(path)
        # 原图按文件校验、原图目录按目录校验（目录当文件判断会必然误报缺失）
        missing = [path for path in external_images if not ref_exists(path, "external_image")]
        missing_dirs = [path for path in external_dirs if not ref_exists(path, "external_dir")]
        if missing_dirs:
            notify(f"[{project.name}] 有 {len(missing_dirs)} 个外部原图目录在导出时已不存在（不影响导出）")
        export_dirs = list(dict.fromkeys(r.value for r in base_refs if r.column == "temporaryStoragePath"))
        if missing:
            notify(f"[{project.name}] 有 {len(missing)} 个外部原图在导出时已不存在（不影响导出）")
        result.missing_refs = missing

        # 当前生效记录（thumb_opt_record / presets_config_detail / fr_cluster2thumb）引用的工作区文件缺失
        missing_active = [
            ref
            for ref in dedupe_refs(refs)
            if ref.kind in ("workspace_rel", "workspace_abs")
            and ref.table in ACTIVE_REF_TABLES
            and not _resolve_workspace_ref(ref, env.workspace_root)
        ]
        if missing_active:
            samples = "；".join(f"{ref.table}.{ref.column}" for ref in missing_active[:3])
            notify(f"[{project.name}] 有 {len(missing_active)} 条当前生效记录引用的文件不存在（{samples}…）")
            result.warnings.append(f"{len(missing_active)} 条当前生效记录的文件缺失")

        # ---- 工作区文件
        files: list[tuple[str, Path]] = []
        prefix = f"project/user_{account.user_id}/{project.id}"
        if workspace_dir.is_dir():
            for relative, source in collect_workspace_files(workspace_dir, slim=slim):
                files.append((f"{prefix}/{relative}", source))
            notify(f"[{project.name}] 工作区文件 {len(files)} 个（{'精简' if slim else '全量'}模式）")
        else:
            result.warnings.append(f"工作区目录不存在: {workspace_dir}")

        # ---- 写出包
        missing_file_entries = [entry for entry in files if not entry[1].is_file()]
        file_entries = [
            FileEntry(path=pkg.workspace_member_path(relative), size=source.stat().st_size)
            for relative, source in files
            if source.is_file()
        ]
        usable = [(relative, source) for relative, source in files if source.is_file()]
        manifest = Manifest(
            slim=slim,
            source=ManifestSource(
                app_version=env.app_version,
                app_data_path=str(env.workspace_root),
                user_id=account.user_id,
                project_id=project.id,
                project_name=project.name,
                project_app_version=project.app_version,
                project_current_version=project.current_version,
                project_db_version=project.project_db_version,
                link_version=project.link_version,
                thumbnail_count=project.thumbnail_count,
            ),
            project_db=_entry(pkg.PROJECT_DB_NAME, snapshot),
            craft_db=_entry(pkg.CRAFT_DB_NAME, craft_snapshot) if craft_snapshot else None,
            files=file_entries,
            external_refs=ExternalRefs(
                original_images=external_images,
                original_dirs=external_dirs,
                missing_at_export=missing,
                export_dirs=export_dirs,
            ),
            extra={"project_row_template": _project_row_template(account, project.id)},
        )
        written = pkg.write_package(target, manifest, snapshot, usable, craft_snapshot)
        if missing_file_entries:
            result.warnings.append(f"{len(missing_file_entries)} 个文件在打包时消失，已跳过")
        result.package_path = written
        result.file_count = len(usable)
        result.total_size = written.stat().st_size
        notify(f"[{project.name}] 导出完成 → {written}（{result.total_size / 1024 / 1024:.1f} MB）")
    return result


def export_projects(
    env: PixCakeEnv,
    account: AccountInfo,
    projects: list[ProjectRow],
    export_dir: Path,
    slim: bool = False,
    progress: Callable[[str], None] | None = None,
) -> list[ExportResult]:
    """批量导出，单个失败不影响其余项目。"""
    results: list[ExportResult] = []
    for index, project in enumerate(projects, start=1):
        (progress or log.info)(f"({index}/{len(projects)}) 正在导出 {project.name}")
        try:
            results.append(export_project(env, account, project, export_dir, slim=slim, progress=progress))
        except Exception as exc:
            log.exception(f"导出 {project.name} 失败")
            results.append(ExportResult(project=project, error=str(exc)))
    return results
