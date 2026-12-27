#!/usr/bin/env python3
"""测试夹具：在临时目录里构造一个「像素蛋糕数据根 + 工作区」的仿真环境。

**严禁**指向真实数据目录：所有测试都在 ``tmp_path`` 中进行。
"""

import shutil
import sqlite3
from pathlib import Path

import pytest

from pixcake_tool.core.paths import load_env

# ---------------------------------------------------------------- 建库工具


PROJECT_TABLE_SQL = """
CREATE TABLE project (
    id INTEGER PRIMARY KEY,
    userId INTEGER,
    name TEXT,
    projectIcon TEXT,
    type INTEGER DEFAULT 1,
    path TEXT,
    update_time INTEGER,
    created_time INTEGER,
    temporaryStoragePath TEXT,
    visit_time INTEGER,
    disable INTEGER DEFAULT 0,
    importTimes INTEGER DEFAULT 0,
    appVersion TEXT,
    lastSelectImagePath TEXT,
    thumbnailCount INTEGER DEFAULT 0,
    projectDBVersion INTEGER DEFAULT 1,
    currentVersion TEXT,
    linkVersion INTEGER,
    organizationId INTEGER DEFAULT 0
);
CREATE TABLE recycle_bin_project (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE craft_project (id INTEGER PRIMARY KEY AUTOINCREMENT, projectId INTEGER, exportConfigJson TEXT);
"""

PROJECT_DB_SQL = """
CREATE TABLE thumbnail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    extendId TEXT,
    projectId INTEGER,
    originalImagePath TEXT,
    importParentPath TEXT,
    thumbnailImagePath TEXT,
    smallOriginPath TEXT,
    uuidKey TEXT,
    originalUrl TEXT,
    thumnailUrl TEXT
);
CREATE TABLE thumb_opt_record (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thumbnailId INTEGER,
    presetJsonPath TEXT,
    paletteJsonPath TEXT,
    optExtInfo TEXT
);
CREATE TABLE thumb_opt_record_bak (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thumbnailId INTEGER,
    presetJsonPath TEXT,
    paletteJsonPath TEXT,
    optExtInfo TEXT
);
CREATE TABLE presets_config_detail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    extendId TEXT,
    projectId INTEGER,
    thumbId INTEGER,
    beautifyCfg TEXT,
    paletteCfg TEXT
);
CREATE TABLE fr_cluster2thumb (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thumb_id INTEGER,
    cluster_id INTEGER,
    project_id TEXT,
    icon TEXT
);
CREATE TABLE fr_cluster_info (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cluster_id INTEGER,
    project_id TEXT,
    name TEXT
);
CREATE TABLE fr_preset_suit (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, user_id INTEGER);
CREATE TABLE sub_thumbnail (id INTEGER PRIMARY KEY AUTOINCREMENT, thumbnailId INTEGER, originalImagePath TEXT);
CREATE TABLE scene_enhance_cache (id INTEGER PRIMARY KEY AUTOINCREMENT, localProjectId INTEGER, cachePath TEXT);
CREATE TABLE ai_culling_info (id INTEGER PRIMARY KEY AUTOINCREMENT, projectId INTEGER, imageId INTEGER);
CREATE TABLE agent_workflow_image_task (id INTEGER PRIMARY KEY AUTOINCREMENT, projectId INTEGER, imageId INTEGER);
"""


def build_fixture_env(root: Path, *, project_id: int = 470000001, user_id: int = 1001) -> dict:
    """在 ``root`` 下构造一套数据根 + 工作区，返回各关键路径。"""
    data_root = root / "AppData" / "PixCake-qt_pro"
    workspace_root = root / "AppData" / "Workspace"
    user_dir = data_root / "db" / f"user_{user_id}"
    personal = user_dir / "db" / "personal"
    personal.mkdir(parents=True)
    workspace_project = workspace_root / "project" / f"user_{user_id}" / str(project_id)
    workspace_project.mkdir(parents=True)

    # ---- user-base.db
    base_db = personal / "user-base.db"
    conn = sqlite3.connect(base_db)
    conn.executescript(PROJECT_TABLE_SQL)
    conn.execute(
        "INSERT INTO project (id, userId, name, projectIcon, path, update_time, created_time,"
        " temporaryStoragePath, visit_time, appVersion, lastSelectImagePath, thumbnailCount,"
        " projectDBVersion, currentVersion, linkVersion) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            project_id,
            user_id,
            "测试项目",
            f"project/user_{user_id}/{project_id}/albumnThumbnail/a.jpg",
            "L:/照片/测试/DSC0001.ARW,L:/照片/测试/DSC0002.ARW",
            1700000000000,
            1690000000000,
            "L:/照片/测试/PixCake",
            1700000001000,
            "10.1.0-343",
            "L:/照片/测试/DSC0002.ARW",
            2,
            1,
            "10.1.0-343",
            19,
        ),
    )
    conn.execute("INSERT INTO craft_project (projectId, exportConfigJson) VALUES (?, ?)", (project_id, '{"id": 1}'))
    conn.commit()
    conn.close()

    # ---- project.db
    project_data_dir = user_dir / f"project_{project_id}"
    project_data_dir.mkdir()
    project_db = project_data_dir / "project.db"
    conn = sqlite3.connect(project_db)
    conn.executescript(PROJECT_DB_SQL)
    uuid_key = f"{user_id}_abcdef0123456789abcdef0123456789"
    preset_rel = f"project/user_{user_id}/{project_id}/thumbnail_cache/thumbnail_1_hash/opt_record/preset/abc.json"
    palette_abs = (
        f"{workspace_root.as_posix()}/project/user_{user_id}/{project_id}"
        "/thumbnail_cache/thumbnail_1_hash/opt_record/palette/def.json"
    )
    for index, (path, suffix) in enumerate(
        [
            ("L:/照片/测试/DSC0001.ARW", "1"),
            ("L:/照片/测试/DSC0002.ARW", "2"),
        ],
        start=1,
    ):
        conn.execute(
            "INSERT INTO thumbnail (id, extendId, projectId, originalImagePath, importParentPath,"
            " thumbnailImagePath, uuidKey) VALUES (?,?,?,?,?,?,?)",
            (index, f"{path}_{project_id}", project_id, path, "L:/照片/测试", None, f"{uuid_key[:-1]}{suffix}"),
        )
    conn.execute(
        "INSERT INTO thumb_opt_record (thumbnailId, presetJsonPath, paletteJsonPath, optExtInfo) VALUES (?,?,?,?)",
        (
            1,
            preset_rel,
            palette_abs,
            f'{{"inpaintPath": "{palette_abs}", "localTuningMaskSetPathList": [{{"localTuningMaskRecordPATH":'
            f' "project/user_{user_id}/{project_id}/thumbnail_cache/mask/m1.bin"}}]}}',
        ),
    )
    conn.execute(
        "INSERT INTO thumb_opt_record_bak (thumbnailId, presetJsonPath, paletteJsonPath) VALUES (?,?,?)",
        (1, preset_rel, palette_abs),
    )
    conn.execute(
        "INSERT INTO presets_config_detail (extendId, projectId, thumbId, beautifyCfg, paletteCfg) VALUES (?,?,?,?,?)",
        (
            f"{uuid_key[:-1]}1",
            project_id,
            1,
            "{}",
            f'{{"LastRelativeRecordPath": "project/user_{user_id}/{project_id}/opt_record/palette/x.json"}}',
        ),
    )
    conn.execute(
        "INSERT INTO fr_cluster2thumb (thumb_id, cluster_id, project_id, icon) VALUES (?,?,?,?)",
        (
            1,
            7,
            str(project_id),
            f"project/user_{user_id}/{project_id}/config_cache/fr/c_7/face/icon.jpg",
        ),
    )
    conn.execute("INSERT INTO fr_cluster_info (cluster_id, project_id, name) VALUES (?,?,?)", (7, str(project_id), "A"))
    conn.execute(
        "INSERT INTO fr_preset_suit (project_id, user_id) VALUES (?, ?)",
        (str(project_id), user_id),
    )
    conn.execute(
        "INSERT INTO sub_thumbnail (thumbnailId, originalImagePath) VALUES (?, ?)",
        (1, f"{workspace_root.as_posix()}/creative/user_{user_id}/{project_id}/photo_craft/x.jpg"),
    )
    conn.execute(
        "INSERT INTO scene_enhance_cache (localProjectId, cachePath) VALUES (?, ?)",
        (project_id, "M:/cache/scene.bin"),
    )
    conn.execute("INSERT INTO ai_culling_info (projectId, imageId) VALUES (?, ?)", (project_id, 1))
    conn.execute("INSERT INTO agent_workflow_image_task (projectId, imageId) VALUES (?, ?)", (project_id, 1))
    conn.commit()
    conn.close()

    # ---- 工作区文件
    for relative in (
        "albumnThumbnail/a.jpg",
        "thumbnail_cache/thumbnail_1_hash/opt_record/preset/abc.json",
        "thumbnail_cache/thumbnail_1_hash/opt_record/palette/def.json",
        "thumbnail_cache/thumbnail_1_hash/opt_record/mask/m1.bin",
        "thumbnail_cache/thumbnail_1_hash/c_p_f_e/cache.jpg",
        "thumbnail_cache/thumbnail_2_hash/rawOrignCache/x.bin",
        "config_cache/fr/c_7/face/icon.jpg",
        "opt_record/palette/x.json",
    ):
        target = workspace_project / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"data:" + relative.encode())

    return {
        "data_root": data_root,
        "workspace_root": workspace_root,
        "user_id": user_id,
        "project_id": project_id,
        "base_db": base_db,
        "project_db": project_db,
        "workspace_project": workspace_project,
    }


@pytest.fixture
def fixture_env(tmp_path) -> dict:
    return build_fixture_env(tmp_path)


@pytest.fixture
def env(fixture_env):
    return load_env(fixture_env["data_root"], fixture_env["workspace_root"])


@pytest.fixture(autouse=True)
def _isolate_cwd(tmp_path, monkeypatch):
    """所有相对路径（logs/backups）落到临时目录，避免污染仓库。"""
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    yield


def copy_env(src: dict, dest_root: Path) -> dict:
    """复制一份 fixture 环境（用于「导入到另一个数据根」的测试）。"""
    shutil.copytree(src["data_root"], dest_root / "AppData" / "PixCake-qt_pro")
    shutil.copytree(src["workspace_root"], dest_root / "AppData" / "Workspace")
    data_root = dest_root / "AppData" / "PixCake-qt_pro"
    workspace_root = dest_root / "AppData" / "Workspace"
    user_dir = data_root / "db" / f"user_{src['user_id']}"
    return {
        "data_root": data_root,
        "workspace_root": workspace_root,
        "user_id": src["user_id"],
        "project_id": src["project_id"],
        "base_db": user_dir / "db" / "personal" / "user-base.db",
        "project_db": user_dir / f"project_{src['project_id']}" / "project.db",
        "workspace_project": workspace_root / "project" / f"user_{src['user_id']}" / str(src["project_id"]),
    }
