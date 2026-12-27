"""Exercise the real Qt widgets without opening a desktop window or touching live data."""

import time

import pytest


def test_window_round_trip(tmp_path, fixture_env, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog

    from gui import export, import_page, shell
    from gui.__main__ import build_window
    from gui.theme import STYLE
    from pixcake_tool.core import paths
    from pixcake_tool.util.log import log

    monkeypatch.setattr(paths, "is_app_running", lambda: False)
    monkeypatch.setattr(paths, "read_registry", lambda: {})
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STYLE)
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    for key in ("data", "workspace"):
        settings.setValue(key, str(fixture_env[key + "_root"]))
    settings.setValue("output", str(tmp_path / "out"))
    settings.sync()
    image = QImage(48, 30, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.blue)
    assert image.save(str(fixture_env["workspace_project"] / "albumnThumbnail/a.jpg"))
    errors = []
    monkeypatch.setattr(shell, "message", lambda parent, title, text: errors.append(text))
    monkeypatch.setattr(export, "message", lambda *args: None)
    monkeypatch.setattr(import_page, "message", lambda *args: True)
    window = build_window(tmp_path)
    window.show()

    def wait():
        limit = time.monotonic() + 15
        while window.job is not None and time.monotonic() < limit:
            app.processEvents()
            time.sleep(0.005)
        app.processEvents()
        assert window.job is None and not errors, errors

    try:
        wait()
        page = window.pages.widget(0)
        assert page.gallery.count() == 1
        assert page.gallery.item(0).data(Qt.ItemDataRole.UserRole)[1] is not None
        page.search.setText("no-match")
        assert page.visible_count == 0
        page.search.clear()
        page.filter(True)
        assert len(page.gallery.projects()) == 1
        page.mode.setCurrentIndex(1)
        page.start.click()
        wait()
        archive = next((tmp_path / "out").glob("*.pxproj"))
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(archive), ""))
        window.nav.setCurrentRow(1)
        target = window.pages.widget(1)
        target.choose.click()
        wait()
        assert target.preview.manifest.slim
        assert target.name.text() != target.preview.manifest.source.project_name
        target.start.click()
        wait()
        assert page.gallery.count() == 2
    finally:
        window.close()
        log.remove()
