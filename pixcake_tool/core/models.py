#!/usr/bin/env python3
"""数据模型（Pydantic）。"""

from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from pixcake_tool import PACKAGE_FORMAT, PACKAGE_FORMAT_VERSION, __version__

# ---------------------------------------------------------------- 项目列表


class ProjectRow(BaseModel):
    """``user-base.db`` 中 ``project`` 表的摘要信息。"""

    id: int
    name: str
    user_id: int
    thumbnail_count: int = 0
    app_version: str | None = None
    current_version: str | None = None
    project_db_version: int | None = None
    link_version: int | None = None
    disable: bool = False
    update_time: int | None = None
    project_icon: str | None = None
    path: str | None = None
    has_project_db: bool = False
    has_workspace: bool = False

    @property
    def status_text(self) -> str:
        return "已删除" if self.disable else "正常"

    def describe(self) -> str:
        version = self.current_version or self.app_version or "未知"
        flags = []
        if self.disable:
            flags.append("disable")
        if not self.has_project_db:
            flags.append("缺project.db")
        if not self.has_workspace:
            flags.append("缺工作区")
        suffix = f" [{','.join(flags)}]" if flags else ""
        return f"{self.name}  (id={self.id}, {self.thumbnail_count}图, v{version}){suffix}"


# ---------------------------------------------------------------- 包清单


class ManifestSource(BaseModel):
    """导出端项目来源信息。"""

    app_version: str | None = None
    app_data_path: str | None = None
    user_id: int
    project_id: int
    project_name: str
    project_app_version: str | None = None
    project_current_version: str | None = None
    project_db_version: int | None = None
    link_version: int | None = None
    thumbnail_count: int = 0


class DbEntry(BaseModel):
    """包内数据库文件条目。"""

    path: str
    sha256: str
    size: int = 0
    tables: dict[str, int] = Field(default_factory=dict)


class FileEntry(BaseModel):
    """包内普通文件条目。"""

    path: str
    size: int = 0
    sha256: str | None = None


class ExternalRefs(BaseModel):
    """包外引用（不随包携带的外部路径）。"""

    original_images: list[str] = Field(default_factory=list)
    #: 外部原图**目录**（如 ``thumbnail.importParentPath``），按目录校验存在性
    original_dirs: list[str] = Field(default_factory=list)
    missing_at_export: list[str] = Field(default_factory=list)
    export_dirs: list[str] = Field(default_factory=list)


class Manifest(BaseModel):
    format: str = PACKAGE_FORMAT
    format_version: int = PACKAGE_FORMAT_VERSION
    tool_version: str = __version__
    created_at: str = Field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))
    slim: bool = False
    source: ManifestSource
    project_db: DbEntry
    craft_db: DbEntry | None = None
    files: list[FileEntry] = Field(default_factory=list)
    external_refs: ExternalRefs = Field(default_factory=ExternalRefs)
    extra: dict[str, Any] = Field(default_factory=dict)

    def file_count(self) -> int:
        return len(self.files)

    def total_size(self) -> int:
        return (
            sum(entry.size for entry in self.files)
            + self.project_db.size
            + (self.craft_db.size if self.craft_db else 0)
        )


# ---------------------------------------------------------------- 路径与重映射

PathKind = Literal[
    "workspace_rel",
    "workspace_abs",
    "external_image",
    "external_dir",
    "external_other",
    "url",
    "none",
]

#: 导出时对工作区文件的选择策略
FileMode = Literal["full", "slim"]


class PathRef(BaseModel):
    """一条路径引用（导出时收集、导入时校验）。"""

    db: Literal["project", "craft", "user-base"]
    table: str
    column: str
    row_id: Any = None
    value: str
    kind: PathKind
    #: 对于 ``original_images`` 等清单型列，值在列表中的下标
    list_index: int | None = None
    #: 与 packable_key 去重用的键
    key: str = ""

    @property
    def is_packable(self) -> bool:
        return self.kind in ("workspace_rel", "workspace_abs")


class RemapResult(BaseModel):
    """旧路径 → 新路径的重映射规则结果。"""

    value: str
    changed: bool
    kind: PathKind
    mapped: bool = True


class ImportPlan(BaseModel):
    """导入计划的摘要（用于交互展示）。"""

    package_path: Path
    manifest: Manifest
    target_user_id: int
    old_project_id: int
    new_project_id: int
    project_name: str
    renamed: bool = False
    same_name_ids: tuple[int, ...] = ()
    path_warnings: list[str] = Field(default_factory=list)
    missing_external: int = 0
    missing_files: int = 0
    root_mappings: dict[str, str] = Field(default_factory=dict)
