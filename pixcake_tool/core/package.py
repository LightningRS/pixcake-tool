#!/usr/bin/env python3
"""项目包（``.pxproj``，实际为 zip）的读写。

包内结构::

    <name>_<projectId>.pxproj
    ├─ manifest.json
    ├─ db/
    │  ├─ project.db
    │  └─ craft.db             # 可选
    └─ files/
       └─ project/user_<uid>/<pid>/...   # 工作区文件
"""

import hashlib
import json
import shutil
import zipfile
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from pixcake_tool import PACKAGE_SUFFIX
from pixcake_tool.core.models import Manifest
from pixcake_tool.util.log import log

MANIFEST_NAME = "manifest.json"
PROJECT_DB_NAME = "db/project.db"
CRAFT_DB_NAME = "db/craft.db"
FILES_PREFIX = "files/"


class PackageError(RuntimeError):
    """包读写异常。"""


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_package_name(name: str) -> str:
    """把项目名转换为可用的文件名（去掉 Windows 非法字符）。"""
    invalid = '<>:"/\\|?*'
    cleaned = "".join("_" if char in invalid or ord(char) < 32 else char for char in name).strip(" .")
    return cleaned or "project"


def default_package_path(export_dir: Path, project_name: str, project_id: int) -> Path:
    return Path(export_dir) / f"{safe_package_name(project_name)}_{project_id}{PACKAGE_SUFFIX}"


def workspace_member_path(relative: str) -> str:
    """工作区文件在包内的路径：``files/<relative>``。"""
    return f"{FILES_PREFIX}{relative.lstrip('/')}"


class PackageWriter:
    """流式写出项目包。"""

    def __init__(self, target: Path, manifest: Manifest) -> None:
        self.target = Path(target)
        self.manifest = manifest
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self._zip = zipfile.ZipFile(self.target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6)
        self._closed = False

    def __enter__(self) -> "PackageWriter":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close(discard=exc_type is not None)

    def _write_bytes(self, arcname: str, data: bytes) -> None:
        info = zipfile.ZipInfo(arcname, date_time=datetime.now().timetuple()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        self._zip.writestr(info, data)

    def add_manifest(self) -> None:
        payload = json.dumps(self.manifest.model_dump(mode="json"), ensure_ascii=False, indent=2)
        self._write_bytes(MANIFEST_NAME, payload.encode("utf-8"))

    def add_file(self, arcname: str, source: Path) -> None:
        self._zip.write(source, arcname)

    def close(self, discard: bool = False) -> None:
        if self._closed:
            return
        self._zip.close()
        self._closed = True
        if discard:
            self.target.unlink(missing_ok=True)
            log.warning(f"已丢弃未完成的包: {self.target}")


def write_package(
    target: Path,
    manifest: Manifest,
    project_db: Path,
    files: Iterable[tuple[str, Path]],
    craft_db: Path | None = None,
) -> Path:
    """写出完整的项目包（manifest 最后写入，保证读包时能先校验）。"""
    target = Path(target)
    writer = PackageWriter(target, manifest)
    try:
        writer.add_file(PROJECT_DB_NAME, project_db)
        if craft_db is not None:
            writer.add_file(CRAFT_DB_NAME, craft_db)
        for relative, source in files:
            writer.add_file(workspace_member_path(relative), source)
        writer.add_manifest()
    finally:
        writer.close(discard=False)
    return target


def read_manifest(package_path: Path) -> Manifest:
    """读取并解析包内 ``manifest.json``。"""
    package_path = Path(package_path)
    if not package_path.is_file():
        raise PackageError(f"包文件不存在: {package_path}")
    try:
        with zipfile.ZipFile(package_path) as archive:
            if MANIFEST_NAME not in archive.namelist():
                raise PackageError(f"包内缺少 {MANIFEST_NAME}，不是有效的像素蛋糕项目包")
            raw = archive.read(MANIFEST_NAME).decode("utf-8")
    except zipfile.BadZipFile as exc:
        raise PackageError(f"不是有效的 zip 包: {exc}") from exc
    try:
        return Manifest.model_validate_json(raw)
    except ValueError as exc:
        raise PackageError(f"manifest.json 解析失败: {exc}") from exc


def verify_package(package_path: Path, manifest: Manifest | None = None) -> list[str]:
    """校验包内文件完整性，返回问题列表（空列表表示通过）。"""
    manifest = manifest or read_manifest(package_path)
    problems: list[str] = []
    with zipfile.ZipFile(package_path) as archive:
        names = set(archive.namelist())
        for entry in [manifest.project_db, manifest.craft_db]:
            if entry is None:
                continue
            if entry.path not in names:
                problems.append(f"缺少文件: {entry.path}")
                continue
            digest = hashlib.sha256()
            with archive.open(entry.path) as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            if entry.sha256 and digest.hexdigest() != entry.sha256:
                problems.append(f"校验和不匹配: {entry.path}")
        for entry in manifest.files:
            if entry.path not in names:
                problems.append(f"缺少文件: {entry.path}")
    return problems


def extract_package(package_path: Path, dest_dir: Path) -> Path:
    """把包解压到临时目录（返回解压目录）。"""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package_path) as archive:
        for member in archive.infolist():
            member_path = Path(member.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise PackageError(f"包内存在非法路径: {member.filename}")
        archive.extractall(dest_dir)
    return dest_dir


def copy_workspace_files(extracted_dir: Path, target_workspace_user_dir: Path, project_id: int) -> int:
    """把包内 ``files/project/user_<uid>/<pid>/...`` 复制到新的工作区项目目录。

    包内的 ``user_<uid>`` / ``<pid>`` 段一律丢弃，统一落到 ``target_workspace_user_dir/<new_pid>/``。
    """
    source_root = Path(extracted_dir) / FILES_PREFIX
    if not source_root.is_dir():
        return 0
    target_root = Path(target_workspace_user_dir) / str(project_id)
    count = 0
    for source in sorted(source_root.rglob("*")):
        if not source.is_file():
            continue
        relative = source.relative_to(source_root).as_posix()
        parts = relative.split("/")
        # project/user_<old_uid>/<old_pid>/<rest...>
        if len(parts) < 4 or parts[0] != "project":
            log.warning(f"忽略结构异常的包内文件: {relative}")
            continue
        rest = "/".join(parts[3:])
        target = target_root / rest
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        count += 1
    return count
