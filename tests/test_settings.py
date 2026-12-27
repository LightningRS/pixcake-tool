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


def test_auto_paths_and_about(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit

    from gui import about, settings
    from gui.__main__ import build_window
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
    app = QApplication.instance() or QApplication([])
    window = build_window(tmp_path)
    try:
        page = window.pages.widget(window.settings_index)
        assert page.data.value() == str(data)
        assert page.workspace.value() == str(workspace)
        for text in [window.version.text(), page.versions.text()]:
            assert "10.2.5-123" in text and __version__ in text
        assert "构建提交" not in page.versions.text()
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
        page.links.linkActivated.emit("license")
        assert dialogs == [(ROOT / "LICENSE").read_text(encoding="utf8")]
        app.processEvents()
    finally:
        window.close()
        log.remove()
