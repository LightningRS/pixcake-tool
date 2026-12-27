#!/usr/bin/env python3
"""包格式读写测试。"""

import sqlite3

import pytest

from pixcake_tool.core import package as pkg
from pixcake_tool.core.models import DbEntry, FileEntry, Manifest, ManifestSource
from pixcake_tool.core.package import PackageError, default_package_path, safe_package_name


def _manifest(tmp_path) -> Manifest:
    db = tmp_path / "project.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.commit()
    conn.close()
    file_a = tmp_path / "a.txt"
    file_a.write_bytes(b"hello")
    return (
        Manifest(
            source=ManifestSource(user_id=1, project_id=2, project_name="项目/名:称"),
            project_db=DbEntry(path=pkg.PROJECT_DB_NAME, sha256=pkg.sha256_file(db), size=db.stat().st_size),
            files=[FileEntry(path=pkg.workspace_member_path("project/user_1/2/a.txt"), size=5)],
        ),
        db,
        file_a,
    )


def test_write_read_verify(tmp_path):
    manifest, db, file_a = _manifest(tmp_path)
    target = tmp_path / "out.pxproj"
    pkg.write_package(target, manifest, db, [("project/user_1/2/a.txt", file_a)])
    loaded = pkg.read_manifest(target)
    assert loaded.source.project_name == "项目/名:称"
    assert loaded.format_version == 1
    assert pkg.verify_package(target, loaded) == []


def test_verify_detects_missing_file(tmp_path):
    manifest, db, file_a = _manifest(tmp_path)
    target = tmp_path / "out.pxproj"
    pkg.write_package(target, manifest, db, [("project/user_1/2/a.txt", file_a)])
    loaded = pkg.read_manifest(target)
    loaded.files.append(FileEntry(path="files/missing.bin"))
    problems = pkg.verify_package(target, loaded)
    assert any("missing.bin" in item for item in problems)


def test_verify_detects_checksum_mismatch(tmp_path):
    manifest, db, _file_a = _manifest(tmp_path)
    manifest.project_db.sha256 = "0" * 64
    target = tmp_path / "out.pxproj"
    pkg.write_package(target, manifest, db, [])
    problems = pkg.verify_package(target)
    assert any("校验和" in item for item in problems)


def test_read_bad_package(tmp_path):
    bad = tmp_path / "bad.pxproj"
    bad.write_bytes(b"not a zip")
    with pytest.raises(PackageError):
        pkg.read_manifest(bad)
    with pytest.raises(PackageError):
        pkg.read_manifest(tmp_path / "missing.pxproj")


def test_extract_rejects_traversal(tmp_path):
    import zipfile

    target = tmp_path / "evil.pxproj"
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("../evil.txt", b"x")
    with pytest.raises(PackageError):
        pkg.extract_package(target, tmp_path / "out")


def test_safe_package_name(tmp_path):
    assert safe_package_name('a/b:c*?"') == "a_b_c___"
    assert safe_package_name("   ") == "project"
    path = default_package_path(tmp_path, "名称/带斜杠", 123)
    assert path.name == "名称_带斜杠_123.pxproj"
