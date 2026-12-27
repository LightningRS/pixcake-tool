import subprocess
import tomllib
from pathlib import Path

import pytest

from pixcake_tool import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_version_consistency():
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]
    assert metadata["version"] == __version__
    assert metadata["license"] == "MIT"
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf8"))
    assert next(p["version"] for p in lock["package"] if p["name"] == metadata["name"]) == __version__


def test_current_commit(tmp_path, monkeypatch):
    from gui import about

    monkeypatch.chdir(tmp_path)
    assert about._current_commit(tmp_path) is None
    if (ROOT / ".git").exists():
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT)
        assert about._current_commit(ROOT) == about.DISPLAY_COMMIT == head.decode("ascii")[:12]
    monkeypatch.setenv("PATH", "")
    assert about._current_commit(ROOT) is None
    monkeypatch.setattr(about, "DISPLAY_COMMIT", None)
    assert about.versions(None).endswith(__version__)


@pytest.mark.parametrize("built", [False, True])
def test_auto_paths_and_about(tmp_path, monkeypatch, built):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPlainTextEdit

    from gui import about, settings
    from gui.__main__ import build_window
    from gui.theme import STYLE
    from pixcake_tool.core import paths
    from pixcake_tool.util.log import log

    monkeypatch.setenv("APPDATA", str(tmp_path))
    data = tmp_path / "PixCake-qt_pro"
    data.mkdir()
    workspace = tmp_path / "original"
    workspace.mkdir()
    custom = tmp_path / "custom"
    custom.mkdir()
    registry = {"AppDataPath": str(workspace), "SetupExeFile": "PixCake10.2.5-123"}
    monkeypatch.setattr(paths, "read_registry", lambda: registry)
    commit = "0123abcdef45"
    monkeypatch.setattr(about, "COMMIT", commit if built else None)
    monkeypatch.setattr(about, "UPDATED", "2026-12-27" if built else None)
    monkeypatch.setattr(about, "DISPLAY_COMMIT", commit)
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STYLE)
    window = build_window(tmp_path)
    try:
        window.resize(window.minimumSize())
        window.show()
        app.processEvents()
        page = window.pages.widget(window.settings_index)
        assert page.data.value() == str(data)
        assert page.workspace.value() == str(workspace)
        assert "10.2.5-123" in window.version.text()
        assert window.version.text().endswith(f"工具版本 {__version__} (0123abc)")
        assert window.size() == window.minimumSize()
        assert window.version.fontMetrics().horizontalAdvance("(0123abc)") <= window.version.width()
        assert window.version.height() >= window.version.heightForWidth(window.version.width())
        fields = {widget.text(): widget for widget in page.findChildren(QLabel)}
        assert "10.2.5-123" in fields
        assert ("2026-12-27" in fields) == built
        title = "构建提交" if built else "当前提交"
        assert fields["工具版本"].x() == fields[title].x()
        assert fields[__version__].x() == fields[commit].x()
        assert fields[commit].isVisible()
        page.workspace.edit.setText(str(custom))
        page.save()
        assert window.env.workspace_root == custom
        assert not window.settings.value("data", "")
        page.workspace.edit.clear()
        page.save()
        assert page.workspace.value() == str(workspace)
        urls = []
        monkeypatch.setattr(
            settings.QDesktopServices, "openUrl", lambda url: urls.append(url.toString()) or True
        )
        page.links.linkActivated.emit(about.HOMEPAGE)
        assert urls == ["https://github.com/LightningRS/pixcake-tool"]
        dialogs = []
        monkeypatch.setattr(
            QDialog, "exec", lambda dialog: dialogs.append(dialog.findChild(QPlainTextEdit).toPlainText())
        )
        if not built:
            page.links.linkActivated.emit("license")
            assert dialogs == [(ROOT / "LICENSE").read_text(encoding="utf8")]
        app.processEvents()
    finally:
        window.close()
        log.remove()
