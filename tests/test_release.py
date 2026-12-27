"""发布测试只操作仿真产物和离线的 GitHub 响应。"""

import hashlib
import io
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from pixcake_tool import __version__
from pixcake_tool.core import paths
from tools import package, release


def connection(*nodes: dict) -> dict:
    return {"nodes": list(nodes), "pageInfo": {"hasNextPage": False}}


def test_credits(monkeypatch):
    repo = "owner/pixcake"
    project = {"nameWithOwner": repo}
    issue = {"number": 12, "repository": project, "author": {"login": "reporter"}}
    pr = {
        "number": 15,
        "repository": project,
        "author": {"login": "developer"},
        "merged": True,
        "body": "Closes #12，参考 #17 与 other/repo#25。",
        "closingIssuesReferences": connection(issue),
    }
    obj = {
        "authors": connection(
            {"user": {"login": "developer"}}, {"user": {"login": "helper"}}, {"user": {"login": "owner"}}
        ),
        "associatedPullRequests": connection(pr),
    }

    def github(endpoint, *args):
        if endpoint == "graphql":
            return {"data": {"repository": {"object": obj}}}
        assert endpoint == "repos/owner/pixcake/issues/17"
        return {"user": {"login": "another"}}

    monkeypatch.setattr(release, "api", github)
    text = release.credits(
        repo, [("a", "修复 #12"), ("b", "合并 #15")], "参考 https://github.com/owner/pixcake/issues/17"
    )
    for item in ("PR #15 · @developer", "Issue #12 · @reporter", "Issue #17 · @another", "@helper"):
        assert text.count(item) == 1
    assert "@owner" not in text and "#25" not in text


def artifacts(folder: Path) -> None:
    for target in release.TARGETS:
        name = f"pixcake-tool-gui-{__version__}-{target}"
        binary = (
            "PixCakeTool.exe"
            if target.startswith("windows")
            else "PixCakeTool.app/Contents/MacOS/PixCakeTool"
        )
        with zipfile.ZipFile(folder / f"{name}.zip", "w") as archive:
            archive.writestr(f"{name}/{binary}", b"fixture")


def test_prepare_release(tmp_path, monkeypatch):
    artifacts(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "test/project")
    monkeypatch.setattr(release, "git", lambda *args: b"head")
    monkeypatch.setattr(release, "history", lambda: ("v0.1.1", []))
    monkeypatch.setattr(release, "changes", lambda tag: "新增可执行包")
    release.prepare("v" + __version__, tmp_path)
    notes = (tmp_path / "notes.md").read_text(encoding="utf8")
    assert "新增可执行包" in notes and "compare/v0.1.1..." in notes
    assert "贡献者" not in notes
    hashes = (tmp_path / "SHA256SUMS.txt").read_text().splitlines()
    assert len(hashes) == 4
    for line in hashes:
        digest, name = line.split("  ")
        assert name in notes and hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == digest


def test_reject_incomplete_release(tmp_path):
    with pytest.raises(ValueError, match="标签"):
        release.changes("v0.0.0")
    with pytest.raises(ValueError, match="缺失"):
        release.checksums(tmp_path, __version__)
    artifacts(tmp_path)
    with zipfile.ZipFile(next(tmp_path.glob("*.zip")), "w") as archive:
        archive.writestr("wrong", b"")
    with pytest.raises(ValueError, match="无效"):
        release.checksums(tmp_path, __version__)


def test_macos_paths_and_process(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("APPDATA", raising=False)
    assert paths.default_data_root() == Path.home() / "Library/Application Support/PixCake-qt_pro"

    def ps(args, **kwargs):
        assert args[0] == "/bin/ps" and kwargs["check"]
        return SimpleNamespace(stdout="/Applications/PixCake.app/Contents/MacOS/PixCake\n")

    monkeypatch.setattr(paths.subprocess, "run", ps)
    assert paths.is_app_running()


def test_architecture_gate(monkeypatch):
    monkeypatch.setattr(package.platform, "machine", lambda: "ARM64")
    monkeypatch.setattr(package.build, "git", lambda *args: b"test")
    monkeypatch.setattr(sys, "platform", "win32")
    assert package.Target.current("1.0.0").name == "pixcake-tool-gui-1.0.0-windows-arm64"
    monkeypatch.setattr(package.platform, "machine", lambda: "i686")
    with pytest.raises(RuntimeError, match="架构"):
        package.Target.current("1.0.0")


@pytest.mark.parametrize("arch", ["x86_64", "arm64"])
def test_windows_archive_cp1252(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arch: str) -> None:
    """模拟英文 Windows Runner 重定向输出，确保体积日志不会中断启动检查。"""
    target = package.Target(system="windows", arch=arch, version="0.1.2", commit="abc", date="2026-12-27")
    root = tmp_path / target.name
    root.mkdir()
    exe = root / "PixCakeTool.exe"
    exe.write_bytes(b"fixture")
    (tmp_path / "dist").mkdir()
    monkeypatch.setattr(package.build, "ROOT", tmp_path)
    checked = []
    monkeypatch.setattr(package, "smoke", lambda path, *_: checked.append(path.read_bytes()))
    output = io.BytesIO()
    with io.TextIOWrapper(output, encoding="cp1252", errors="strict") as stream:
        with monkeypatch.context() as context:
            context.setattr(sys, "stdout", stream)
            archive = package.archive(root, exe, target, tmp_path)
        assert b"MiB" in output.getvalue()
    assert checked == [b"fixture"]
    assert archive.is_file()
