#!/usr/bin/env python3
"""导出 / 导入端到端测试（全部在临时目录中进行）。"""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from conftest import copy_env

from pixcake_tool.core import exporter, importer
from pixcake_tool.core import package as pkg
from pixcake_tool.core.importer import ImportError_, build_plan, generate_project_id, prepare_package
from pixcake_tool.core.paths import PixCakeEnv, load_env


def _export(env, export_dir) -> list:
    account = env.accounts[0]
    projects = exporter.list_projects(env, account)
    return exporter.export_projects(env, account, projects, export_dir)


def test_list_projects(env, fixture_env):
    projects = exporter.list_projects(env, env.accounts[0])
    assert len(projects) == 1
    project = projects[0]
    assert project.id == fixture_env["project_id"]
    assert project.thumbnail_count == 2
    assert project.has_project_db and project.has_workspace


@pytest.mark.parametrize("visible, original_count", [(7, 7), (7, 19), (0, 0)])
def test_import_excludes_recycled_photos(
    env: PixCakeEnv, tmp_path: Path, visible: int, original_count: int
) -> None:
    account = env.accounts[0]
    pid = exporter.list_projects(env, account)[0].id
    with closing(sqlite3.connect(account.project_data_dir(pid) / "project.db")) as conn:
        conn.execute("ALTER TABLE thumbnail ADD COLUMN inRecycleBin INTEGER DEFAULT 0")
        conn.execute("DELETE FROM thumbnail")
        conn.executemany(
            "INSERT INTO thumbnail (projectId, inRecycleBin) VALUES (?, ?)",
            [(pid, 0)] * visible + [(pid, 1)] * 12,
        )
        conn.commit()
    with closing(sqlite3.connect(account.base_db)) as conn:
        conn.execute("UPDATE project SET thumbnailCount = ? WHERE id = ?", (original_count, pid))
        conn.commit()

    package_path = _export(env, tmp_path / "exports")[0].package_path
    manifest, _ = prepare_package(env, package_path)
    result = importer.import_package(env, account, build_plan(env, account, package_path, manifest))
    assert result.ok
    imported = next(p for p in exporter.list_projects(env, account) if p.id == result.new_project_id)
    assert imported.thumbnail_count == visible
    with closing(sqlite3.connect(account.project_data_dir(imported.id) / "project.db")) as conn:
        assert conn.execute("SELECT COUNT(*) FROM thumbnail WHERE inRecycleBin = 1").fetchone() == (12,)


def test_export_then_import_same_account(env, tmp_path):
    export_dir = tmp_path / "exports"
    results = _export(env, export_dir)
    assert len(results) == 1 and results[0].ok, results[0].error
    package_path = results[0].package_path

    env.accounts[0]
    manifest, warnings = prepare_package(env, package_path)
    assert warnings == [] or all("版本" in warning for warning in warnings)

    target_root = tmp_path / "target"
    fixture = copy_env(_as_fixture(env), target_root)
    target_env = load_env(fixture["data_root"], fixture["workspace_root"])
    target_account = target_env.accounts[0]

    plan = build_plan(target_env, target_account, package_path, manifest)
    assert plan.new_project_id != plan.old_project_id  # 原 ID 已占用 ⇒ 重新生成

    result = importer.import_package(target_env, target_account, plan)
    assert result.ok
    assert result.files_copied == 8

    new_pid = result.new_project_id
    # ---- 数据库校验
    conn = sqlite3.connect(target_account.base_db)
    row = conn.execute("SELECT name, userId, thumbnailCount, id FROM project WHERE id = ?", (new_pid,)).fetchone()
    assert row[0] == "测试项目"
    assert row[1] == target_account.user_id
    assert row[2] == 2
    conn.close()

    new_db = target_account.project_data_dir(new_pid) / "project.db"
    assert new_db.is_file()
    conn = sqlite3.connect(new_db)
    thumb = conn.execute("SELECT projectId, extendId FROM thumbnail WHERE id = 1").fetchone()
    assert thumb[0] == new_pid
    assert thumb[1].endswith(f"_{new_pid}")
    preset, palette, ext = conn.execute(
        "SELECT presetJsonPath, paletteJsonPath, optExtInfo FROM thumb_opt_record"
    ).fetchone()
    assert str(new_pid) in preset
    assert palette.startswith(str(target_env.workspace_root.as_posix()))
    assert str(new_pid) in ext
    conn.close()

    # ---- 文件校验（工作区路径已改号，DB 引用应指向新目录）
    new_workspace = target_account.project_workspace_dir(new_pid)
    assert (new_workspace / "albumnThumbnail" / "a.jpg").is_file()
    assert (new_workspace / "thumbnail_cache" / "thumbnail_1_hash" / "opt_record" / "preset" / "abc.json").is_file()
    resolved = target_env.workspace_root / preset
    assert resolved.is_file()


def _as_fixture(env) -> dict:
    """把 PixCakeEnv 转成 conftest.copy_env 需要的字典。"""
    account = env.accounts[0]
    conn = sqlite3.connect(account.base_db)
    project_id = int(conn.execute("SELECT id FROM project LIMIT 1").fetchone()[0])
    conn.close()
    return {
        "data_root": env.data_root,
        "workspace_root": env.workspace_root,
        "user_id": account.user_id,
        "project_id": project_id,
    }


def test_import_into_empty_account(env, tmp_path):
    """模拟新机器：目标账户下没有该项目，导入时仅凭包内模板即可完整重建 project 行。"""
    package_path = _export(env, tmp_path / "exports")[0].package_path
    manifest, _ = prepare_package(env, package_path)

    target_root = tmp_path / "target"
    fixture = copy_env(_as_fixture(env), target_root)
    target_env = load_env(fixture["data_root"], fixture["workspace_root"])
    account = target_env.accounts[0]
    conn = sqlite3.connect(account.base_db)
    conn.execute("DELETE FROM project")
    conn.execute("DELETE FROM craft_project")
    conn.commit()
    conn.close()
    shutil.rmtree(account.project_data_dir(manifest.source.project_id))
    shutil.rmtree(account.project_workspace_dir(manifest.source.project_id))

    plan = build_plan(target_env, account, package_path, manifest)
    assert plan.new_project_id == plan.old_project_id  # 无 ID 冲突，沿用原 ID
    result = importer.import_package(target_env, account, plan)
    assert result.ok

    conn = sqlite3.connect(account.base_db)
    row = conn.execute("SELECT id, name, userId, thumbnailCount, created_time FROM project").fetchone()
    conn.close()
    assert row[0] == plan.old_project_id
    assert row[1] == "测试项目"
    assert row[2] == account.user_id
    assert row[3] == 2
    assert row[4]  # 保留了导出端的创建时间
    assert account.project_workspace_dir(plan.old_project_id).is_dir()


def test_name_conflict_and_rename(env, tmp_path):
    package_path = _export(env, tmp_path / "exports")[0].package_path
    manifest, _ = prepare_package(env, package_path)
    account = env.accounts[0]

    suggestion = importer.suggest_import_name(account, manifest.source.project_name)
    assert suggestion != manifest.source.project_name
    assert not importer.project_name_exists(account, suggestion)

    plan = build_plan(env, account, package_path, manifest, new_name=suggestion)
    assert plan.renamed
    result = importer.import_package(env, account, plan)
    assert result.ok
    conn = sqlite3.connect(account.base_db)
    names = {row[0] for row in conn.execute("SELECT name FROM project")}
    conn.close()
    assert suggestion in names


def test_generate_project_id_no_conflict(env):
    account = env.accounts[0]
    new_id = generate_project_id(account)
    assert len(str(new_id)) >= 9
    assert not importer.project_id_exists(account, new_id)


def test_rollback_on_failure(env, tmp_path, monkeypatch):
    package_path = _export(env, tmp_path / "exports")[0].package_path
    manifest, _ = prepare_package(env, package_path)
    account = env.accounts[0]
    plan = build_plan(env, account, package_path, manifest)

    before = sorted(account.project_data_dir(plan.old_project_id).iterdir())
    before_rows = _project_rows(account)

    def boom(*args, **kwargs):
        raise RuntimeError("模拟写入失败")

    monkeypatch.setattr(importer, "_write_user_base", boom)
    with pytest.raises(ImportError_, match="模拟写入失败"):
        importer.import_package(env, account, plan)

    assert _project_rows(account) == before_rows
    assert not account.project_data_dir(plan.new_project_id).exists()
    assert not account.project_workspace_dir(plan.new_project_id).exists()
    assert before  # 原项目未受影响


def _project_rows(account) -> list:
    conn = sqlite3.connect(account.base_db)
    rows = conn.execute("SELECT id, name FROM project ORDER BY id").fetchall()
    conn.close()
    return rows


def test_reject_newer_package(env, tmp_path):
    env.app_version = "10.2.5-23"
    package_path = _export(env, tmp_path / "exports")[0].package_path
    manifest, _ = prepare_package(env, package_path)
    manifest.source.app_version = "99.0.0-1"
    project_db = env.accounts[0].project_data_dir(manifest.source.project_id) / "project.db"
    rebuilt = tmp_path / "newer.pxproj"
    pkg.write_package(rebuilt, manifest, project_db, [])
    with pytest.raises(ImportError_, match="高于本机版本"):
        prepare_package(env, rebuilt)


def test_external_path_remap_via_root_mapping(env, tmp_path):
    package_path = _export(env, tmp_path / "exports")[0].package_path
    manifest, _ = prepare_package(env, package_path)
    # 只保留单个外部原图，避免 fixture 自带的占位路径干扰断言
    manifest.external_refs.original_images = ["L:/照片/测试/DSC0001.ARW"]
    manifest.external_refs.original_dirs = []
    still_missing, ancestors = importer.plan_external_refs(manifest, {"L:/照片": str(tmp_path)})
    assert still_missing == [str(Path("L:/照片/测试/DSC0001.ARW"))]
    assert ancestors
    mapped, ok = importer.PathMapper(
        old_user_id=1,
        new_user_id=1,
        old_project_id=1,
        new_project_id=1,
        old_workspace_root=None,
        new_workspace_root=None,
        root_mappings={"L:/照片": "E:/photos"},
    ).map_external("L:/照片/测试/DSC0001.ARW")
    assert ok and mapped == str(Path("E:/photos/测试/DSC0001.ARW"))


def test_import_directory_refs_not_reported_missing(env, tmp_path):
    """``importParentPath`` 存的是**目录**，不能当外部原图按文件校验（否则必然误报缺失）。"""
    package_path = _export(env, tmp_path / "exports")[0].package_path
    manifest, _ = prepare_package(env, package_path)

    external_dir = tmp_path / "原图目录"
    external_dir.mkdir()
    manifest.external_refs.original_images = []
    manifest.external_refs.original_dirs = [str(external_dir)]
    missing, _ = importer.plan_external_refs(manifest)
    assert missing == []

    # 目录不存在时才提示，且它不在原图清单里
    manifest.external_refs.original_dirs = [str(tmp_path / "不存在")]
    missing, _ = importer.plan_external_refs(manifest)
    assert missing == [str(tmp_path / "不存在")]


def test_imported_project_row_keeps_cloud_state_columns(env, tmp_path):
    """导入行不能把 ``cloudProjectFrom`` 等状态列写成 NULL，否则应用列表查询会过滤掉该项目。"""
    package_path = _export(env, tmp_path / "exports")[0].package_path
    manifest, _ = prepare_package(env, package_path)

    target_root = tmp_path / "target"
    fixture = copy_env(_as_fixture(env), target_root)
    target_env = load_env(fixture["data_root"], fixture["workspace_root"])
    account = target_env.accounts[0]
    conn = sqlite3.connect(account.base_db)
    conn.execute("DELETE FROM project")
    conn.commit()
    conn.close()

    result = importer.import_package(target_env, account, build_plan(target_env, account, package_path, manifest))
    assert result.ok

    conn = sqlite3.connect(account.base_db)
    columns = [row[1] for row in conn.execute("PRAGMA table_info(project)")]
    row = dict(zip(columns, conn.execute("SELECT * FROM project").fetchone(), strict=False))
    conn.close()

    for column in ("cloudProjectFrom", "cloudSyncStatus", "nasConnectType", "erpImportTaskId"):
        if column in row:
            assert row[column] == -1, column
    for column in ("cloudDeleteType", "preId", "cheeseSelectionStatus", "nasImageStorageMode"):
        if column in row:
            assert row[column] == 0, column
    # 指向导出端机器的云/NAS 路径仍然清空
    for column in ("cloudSavePath", "nasAbsolutePath", "nasOriginImagePath", "nasExportPath"):
        if column in row:
            assert row[column] is None, column


def test_mixed_separators_and_common_directory(env, tmp_path):
    manifest, _ = prepare_package(env, _export(env, tmp_path / "exports")[0].package_path)
    refs = manifest.external_refs
    root = "C:/temp/20261127-29绝区零FES"
    photo = root + "/20261128/原始RAW/a.ARW"
    folder = root + "/PixCake"
    refs.original_images = [photo, photo.replace("/", "\\")]
    refs.original_dirs = [folder.replace("/", "\\"), folder]
    dest = tmp_path / "new"
    mappings = {str(Path(root)): str(dest)}
    missing, choices = importer.plan_external_refs(manifest, mappings)
    assert missing == [str(Path(photo)), str(Path(folder))]
    assert choices[0] == (str(Path(root)), 2)
    assert len({Path(path) for path, _ in choices}) == len(choices)
    assert all(path == str(Path(path.replace("\\", "/"))) for path, _ in choices)
    raw = dest / "20261128/原始RAW"
    raw.mkdir(parents=True)
    (raw / "a.ARW").touch()
    missing, choices = importer.plan_external_refs(manifest, mappings)
    assert missing == [str(Path(folder))]
    assert choices[0] == (str(Path(folder)), 1)
    (dest / "PixCake").mkdir()
    assert importer.plan_external_refs(manifest, mappings) == ([], [])
