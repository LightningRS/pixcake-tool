#!/usr/bin/env python3
"""版本解析与导入版本判定测试。"""

import pytest

from pixcake_tool.core.models import DbEntry, Manifest, ManifestSource
from pixcake_tool.core.versioning import Verdict, check_app_version, check_package_header
from pixcake_tool.util.version import compare_versions, parse_version


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("10.1.0-343", "9.3.1-23", 1),
        ("9.3.1-23", "10.1.0-343", -1),
        ("10.1.0-343", "10.1.0-343", 0),
        ("10.1.0-343", "10.1.0-271", 1),
        ("7.2.0-423", "10.1.0-343", -1),
    ],
)
def test_compare_versions(left, right, expected):
    assert compare_versions(left, right) == expected


def test_compare_versions_unparsable():
    assert compare_versions(None, "10.1.0-343") is None
    assert compare_versions("abc", "10.1.0-343") is None


def test_parse_version_from_setup_name():
    version = parse_version("像素蛋糕_Setup_10.1.0-343.exe")
    assert (version.major, version.minor, version.patch, version.build) == (10, 1, 0, 343)


@pytest.mark.parametrize(
    ("package", "local", "verdict"),
    [
        ("10.2.0-1", "10.1.0-343", Verdict.REJECT),
        ("10.0.5-199", "10.1.0-343", Verdict.WARN),
        ("10.1.0-343", "10.1.0-343", Verdict.OK),
        (None, "10.1.0-343", Verdict.WARN),
        ("10.1.0-343", None, Verdict.WARN),
    ],
)
def test_check_app_version(package, local, verdict):
    assert check_app_version(package, local).verdict is verdict


def test_older_package_message_is_short():
    """旧包只提示版本差异，迁移由像素蛋糕自行处理。"""
    result = check_app_version("10.0.5-199", "10.1.0-343")
    assert result.message == "提示：项目版本 10.0.5-199 低于本机版本 10.1.0-343"
    assert result.needs_confirm


def _manifest(**kwargs) -> Manifest:
    source = ManifestSource(user_id=1, project_id=2, project_name="p")
    return Manifest(source=source, project_db=DbEntry(path="db/project.db", sha256="x"), **kwargs)


def test_package_header():
    assert check_package_header(_manifest()).verdict is Verdict.OK
    assert check_package_header(_manifest(format_version=99)).verdict is Verdict.REJECT
    assert check_package_header(_manifest(format="other")).verdict is Verdict.REJECT


def test_detect_app_version_prefers_newest_log_dir(tmp_path):
    """注册表 ``SetupExeFile`` 不随原地升级更新，日志目录里的版本才是本机真实版本。"""
    from pathlib import Path

    from pixcake_tool.core.paths import detect_app_version

    logs = tmp_path / "logs"
    for name in ("26_10_01-10_00_00-10.1.0-343", "26_12_25-22_34_41-10.2.5-23"):
        (logs / name).mkdir(parents=True)

    registry = {"SetupExeFile": "像素蛋糕_Setup_10.1.0-343.exe"}
    assert detect_app_version(registry, Path(tmp_path)) == "10.2.5-23"
    # 没有日志目录时回退到注册表
    assert detect_app_version(registry, Path(tmp_path / "nowhere")) == "10.1.0-343"
