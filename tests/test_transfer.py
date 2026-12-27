import sqlite3
from contextlib import closing

import pytest

from gui import transfer
from pixcake_tool.core import exporter, importer, package, paths
from pixcake_tool.core.remap import PathMapper
from pixcake_tool.util.log import configure, log


@pytest.fixture
def preview(env, tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "is_app_running", lambda: False)
    account = env.accounts[0]
    project = exporter.list_projects(env, account)[0]
    result = exporter.export_project(env, account, project, tmp_path)
    return transfer.inspect_package(env, result.package_path)


def test_repeated_export_preserves_full_and_slim(env, preview, tmp_path):
    account = env.accounts[0]
    project = exporter.list_projects(env, account)[0]
    result = exporter.export_project(env, account, project, tmp_path, slim=True)
    assert result.package_path != preview.path
    full = package.read_manifest(preview.path)
    slim = package.read_manifest(result.package_path)
    assert not full.slim and slim.slim

    def files(manifest):
        return {f.path for f in manifest.files}

    assert files(slim) < files(full)
    assert any("opt_record/" in name for name in files(slim))
    assert all("rawOrignCache/" in name or "c_p_f_e/" in name for name in files(full) - files(slim))


def test_guarded_round_trip(env, preview, tmp_path):
    account = env.accounts[0]
    name = importer.suggest_import_name(account, preview.manifest.source.project_name)
    plan = transfer.prepare(env, account, preview, name, {})
    assert plan.renamed
    result = transfer.execute(env, account, preview, plan, tmp_path / "backups", lambda text: None)
    assert result.ok
    assert (result.backup_dir / "user-base.db").is_file()
    assert importer.project_name_exists(account, name)
    repeat = transfer.prepare(env, account, preview, name, {})
    assert repeat.same_name_ids == (plan.new_project_id,)
    original = account.project_data_dir(plan.new_project_id) / "project.db"
    before = original.read_bytes()
    assert transfer.execute(env, account, preview, repeat, tmp_path / "backups", print).ok
    assert original.read_bytes() == before
    assert importer.active_project_ids_by_name(account, name) == (plan.new_project_id, repeat.new_project_id)


@pytest.mark.parametrize("table", ["project", "recycle_bin_project"])
def test_deleted_name_is_available_but_id_reserved(env, preview, tmp_path, table):
    account = env.accounts[0]
    source = preview.manifest.source
    name = f"{source.project_name}_导入"
    reserved = source.project_id + 1
    with closing(sqlite3.connect(account.base_db)) as conn, conn:
        if table == "project":
            conn.execute("INSERT INTO project (id, name, disable) VALUES (?, ?, 1)", (reserved, name))
        else:
            conn.execute("INSERT INTO recycle_bin_project VALUES (?, ?)", (reserved, name))
    assert importer.suggest_import_name(account, source.project_name) == name
    assert importer.project_id_exists(account, reserved)
    plan = transfer.prepare(env, account, preview, name, {})
    assert not plan.same_name_ids and plan.new_project_id != reserved
    assert transfer.execute(env, account, preview, plan, tmp_path / "backups", print).ok
    assert importer.active_project_ids_by_name(account, name) == (plan.new_project_id,)


def test_new_name_conflict_requires_reconfirmation(env, preview, tmp_path):
    account = env.accounts[0]
    plan = transfer.prepare(env, account, preview, "new", {})
    with closing(sqlite3.connect(account.base_db)) as conn, conn:
        conn.execute("INSERT INTO project (id, name) VALUES (?, 'new')", (plan.new_project_id + 1,))
    with pytest.raises(ValueError, match="变化"):
        transfer.execute(env, account, preview, plan, tmp_path, print)
    assert not importer.project_id_exists(account, plan.new_project_id)


def test_recheck_before_writing(env, preview, tmp_path, monkeypatch):
    account = env.accounts[0]
    plan = transfer.prepare(env, account, preview, "new", {})
    monkeypatch.setattr(paths, "is_app_running", lambda: True)
    with pytest.raises(ValueError, match="退出"):
        transfer.execute(env, account, preview, plan, tmp_path, print)
    assert not importer.project_id_exists(account, plan.new_project_id)
    monkeypatch.setattr(paths, "is_app_running", lambda: False)
    existing = account.project_workspace_dir(plan.new_project_id)
    existing.mkdir()
    with pytest.raises(ValueError, match="变化"):
        transfer.execute(env, account, preview, plan, tmp_path, print)
    assert existing.exists()
    preview.path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="更改"):
        transfer.prepare(env, account, preview, "new", {})


def test_mapping_boundaries():
    assert PathMapper.map_root("D:/photo2/1.jpg", "D:/photo", "E:/x") == "D:/photo2/1.jpg"
    assert PathMapper.map_root("D:/photo/1.jpg", "D:/photo/", "E:/x/") == "E:/x/1.jpg"
    assert PathMapper.map_root("D:/photo/1.jpg", "D:/", "E:/x") == "E:/x/photo/1.jpg"


def test_failed_pack_does_not_leave_archive(preview, tmp_path):
    target = tmp_path / "failed.pxproj"
    with pytest.raises(FileNotFoundError):
        package.write_package(target, preview.manifest, tmp_path / "absent.db", [])
    assert not target.exists()


def test_log_levels(tmp_path):
    try:
        configure(tmp_path, "WARNING")
        log.info("hidden-info")
        log.warning("visible-warning")
        configure(tmp_path, "DEBUG")
        log.debug("visible-debug")
        contents = (tmp_path / "pixcake.log").read_text(encoding="utf8")
        assert "hidden-info" not in contents
        assert "visible-warning" in contents and "visible-debug" in contents
    finally:
        log.remove()


def test_workspace_fallback_and_override(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "read_registry", lambda: {})
    data = tmp_path / "data"
    (data / "project").mkdir(parents=True)
    assert paths.load_env(data).workspace_root == data
    explicit = tmp_path / "custom"
    explicit.mkdir()
    assert paths.load_env(data, explicit).workspace_root == explicit
    monkeypatch.setattr(paths, "read_registry", lambda: {"AppDataPath": str(explicit)})
    assert paths.load_env(data).workspace_root == explicit
    assert paths.load_env(data, data).workspace_root == data
