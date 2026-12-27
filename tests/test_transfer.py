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
    with pytest.raises(ValueError, match="已存在"):
        transfer.prepare(env, account, preview, name, {})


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
