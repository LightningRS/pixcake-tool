#!/usr/bin/env python3
"""引用收集、分类与重映射测试。"""

import json
import shutil
import sqlite3
from pathlib import Path, PurePosixPath, PureWindowsPath

from pixcake_tool.core import remap
from pixcake_tool.core.remap import (
    PROJECT_DB_PATH_COLUMNS,
    PathMapper,
    classify,
    collect_refs_from_conn,
    is_cache_file,
    split_list,
)
from pixcake_tool.core.rewrite import rewrite_database

WORKSPACE = Path("M:/Programs/像素蛋糕/.PixCake-qt_pro Workspace")


def test_classify():
    assert classify("project/user_1/2/albumnThumbnail/a.jpg", WORKSPACE) == "workspace_rel"
    assert classify(f"{WORKSPACE.as_posix()}/project/user_1/2/x", WORKSPACE) == "workspace_abs"
    assert classify("L:/照片/测试/DSC1.ARW", WORKSPACE) == "other"
    assert classify("https://example.com/a.jpg", WORKSPACE) == "url"
    assert classify("NULL", WORKSPACE) == "none"


def test_split_list():
    assert split_list("a,b,c") == ["a", "b", "c"]
    assert split_list("NULL") == []
    assert split_list(None) == []
    assert split_list("a,,b") == ["a", "b"]


def test_map_segments_keeps_style():
    mapper = PathMapper(
        old_user_id=1,
        new_user_id=9,
        old_project_id=100,
        new_project_id=200,
        old_workspace_root=None,
        new_workspace_root=None,
    )
    assert mapper.map_segments("project/user_1/100/a.jpg") == "project/user_9/200/a.jpg"
    assert mapper.map_segments("project\\user_1\\100\\a.jpg") == "project\\user_9\\200\\a.jpg"
    # 不能误伤 1000 / 1001 之类的相邻数字
    assert mapper.map_segments("project/user_10/1000/a.jpg") == "project/user_10/1000/a.jpg"


def test_map_root_case_insensitive():
    assert (
        PathMapper.map_root("m:/Data/Workspace/project/user_1/2/x", "M:/Data/Workspace", "D:/New")
        == "D:/New/project/user_1/2/x"
    )


def test_rewrite_json_text():
    mapper = PathMapper(
        old_user_id=1,
        new_user_id=9,
        old_project_id=100,
        new_project_id=200,
        old_workspace_root=WORKSPACE,
        new_workspace_root=Path("D:/Workspace"),
        root_mappings={"L:/照片": "E:/photos"},
    )
    raw = json.dumps(
        {
            "inpaintPath": f"{WORKSPACE.as_posix()}/project/user_1/100/x.bin",
            "list": [{"localTuningMaskRecordPATH": "project/user_1/100/mask/a.bin"}],
            "original": "L:/照片/测试/DSC1.ARW",
            "url": "https://example.com/a.jpg",
            "keep": "hello",
        }
    )
    new_text, count = mapper.rewrite_json_text(raw)
    data = json.loads(new_text)
    assert count == 3
    assert data["list"][0]["localTuningMaskRecordPATH"] == "project/user_9/200/mask/a.bin"
    assert data["original"] == str(Path("E:/photos/测试/DSC1.ARW"))
    assert data["url"] == "https://example.com/a.jpg"
    assert data["keep"] == "hello"


def test_map_workspace_abs_root_replacement():
    mapper = PathMapper(
        old_user_id=1,
        new_user_id=9,
        old_project_id=100,
        new_project_id=200,
        old_workspace_root=WORKSPACE,
        new_workspace_root=Path("D:/Workspace"),
    )
    from pixcake_tool.core.rewrite import map_path_value

    assert (
        map_path_value(f"{WORKSPACE.as_posix()}/project/user_1/100/x.bin", mapper)
        == "D:/Workspace/project/user_9/200/x.bin"
    )
    assert map_path_value("project/user_1/100/x.bin", mapper) == "project/user_9/200/x.bin"
    assert map_path_value("L:/照片/a.ARW", mapper) == str(Path("L:/照片/a.ARW"))
    assert map_path_value("https://example.com/a.jpg", mapper) == "https://example.com/a.jpg"


def test_is_cache_file():
    assert is_cache_file("thumbnail_cache/x/c_p_f_e/a.jpg")
    assert is_cache_file("thumbnail_cache/x/rawOrignCache/a.bin")
    assert is_cache_file("thumbnail_cache/x/ars19/a.bin")
    assert not is_cache_file("thumbnail_cache/x/opt_record/preset/a.json")
    assert not is_cache_file("albumnThumbnail/a.jpg")
    assert not is_cache_file("archive/2026-01-01/opt_record_archive_1.zip")


def test_collect_and_rewrite(fixture_env):
    project_id, user_id = fixture_env["project_id"], fixture_env["user_id"]
    conn = sqlite3.connect(fixture_env["project_db"])
    refs = collect_refs_from_conn(conn, "project", PROJECT_DB_PATH_COLUMNS, fixture_env["workspace_root"])
    conn.close()
    kinds = {ref.kind for ref in refs}
    assert {"workspace_rel", "workspace_abs", "external_image"} <= kinds

    mapper = PathMapper(
        old_user_id=user_id,
        new_user_id=user_id,
        old_project_id=project_id,
        new_project_id=999,
        old_workspace_root=fixture_env["workspace_root"],
        new_workspace_root=Path("D:/NewWorkspace"),
    )
    db_copy = project_id  # 改名避免误用
    del db_copy
    work = fixture_env["project_db"].parent / "copy.db"
    shutil.copy2(fixture_env["project_db"], work)
    stats = rewrite_database(work, mapper)
    assert stats.rows_scanned > 0

    conn = sqlite3.connect(work)
    thumb = conn.execute("SELECT projectId, extendId, originalImagePath FROM thumbnail ORDER BY id").fetchone()
    assert thumb[0] == 999
    assert thumb[1] == str(Path("L:/照片/测试/DSC0001.ARW_999"))
    assert thumb[2] == str(Path("L:/照片/测试/DSC0001.ARW"))

    row = conn.execute("SELECT presetJsonPath, paletteJsonPath, optExtInfo FROM thumb_opt_record").fetchone()
    assert f"/user_{user_id}/999/" in row[0]
    assert row[1].startswith("D:/NewWorkspace/project/")
    ext = json.loads(row[2])
    assert "999" in ext["inpaintPath"]
    assert ext["localTuningMaskSetPathList"][0]["localTuningMaskRecordPATH"].startswith(f"project/user_{user_id}/999/")

    assert conn.execute("SELECT projectId FROM presets_config_detail").fetchone()[0] == 999
    assert conn.execute("SELECT project_id FROM fr_cluster2thumb").fetchone()[0] == "999"
    assert conn.execute("SELECT project_id FROM fr_cluster_info").fetchone()[0] == "999"
    assert conn.execute("SELECT project_id FROM fr_preset_suit").fetchone()[0] == "999"
    assert conn.execute("SELECT localProjectId FROM scene_enhance_cache").fetchone()[0] == 999
    assert conn.execute("SELECT projectId FROM ai_culling_info").fetchone()[0] == 999
    assert conn.execute("SELECT projectId FROM agent_workflow_image_task").fetchone()[0] == 999
    icon = conn.execute("SELECT icon FROM fr_cluster2thumb").fetchone()[0]
    assert f"/user_{user_id}/999/" in icon
    conn.close()


def test_rewrite_extend_id_legacy_format(fixture_env):
    """老格式 ``<路径>_<路径>`` 不应被改写。"""
    project_id, user_id = fixture_env["project_id"], fixture_env["user_id"]
    work = fixture_env["project_db"].parent / "legacy.db"
    shutil.copy2(fixture_env["project_db"], work)
    conn = sqlite3.connect(work)
    legacy = "L:/照片/测试/DSC0001.ARW_L:/照片/测试/DSC0001.ARW"
    conn.execute("UPDATE thumbnail SET extendId = ? WHERE id = 2", (legacy,))
    conn.commit()
    conn.close()
    mapper = PathMapper(
        old_user_id=user_id,
        new_user_id=user_id,
        old_project_id=project_id,
        new_project_id=555,
        old_workspace_root=fixture_env["workspace_root"],
        new_workspace_root=fixture_env["workspace_root"],
    )
    rewrite_database(work, mapper)
    conn = sqlite3.connect(work)
    assert conn.execute("SELECT extendId FROM thumbnail WHERE id = 2").fetchone()[0] == legacy
    conn.close()


def test_native_external_paths_on_both_platforms(monkeypatch):
    root = "C:/temp/20261127-29绝区零FES"
    paths = [root + r"\20261128/原始RAW", root + r"/PixCake\导出"]
    for flavor, dest in ((PureWindowsPath, "D:/照片"), (PurePosixPath, "/Volumes/照片")):
        monkeypatch.setattr(remap, "Path", flavor)
        directories = [flavor(remap.native_path(path)) for path in paths]
        choices = remap.common_ancestors(directories)
        assert choices[0] == (str(flavor(root)), 2)
        mapper = PathMapper(1, 1, 1, 1, None, None, {choices[0][0]: dest})
        assert mapper.map_external(paths[0] + r"\a.ARW") == (
            str(flavor(dest) / "20261128/原始RAW/a.ARW"), True
        )
