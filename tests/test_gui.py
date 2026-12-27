"""Exercise the real Qt widgets without opening a desktop window or touching live data."""

import time
from pathlib import Path

import pytest


def test_window_round_trip(tmp_path, fixture_env, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QSettings, Qt, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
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
    monkeypatch.chdir(tmp_path)
    settings.sync()
    image = QImage(48, 30, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.blue)
    assert image.save(str(fixture_env["workspace_project"] / "albumnThumbnail/a.jpg"))
    for n in range(6):
        image = QImage(36 if n % 2 else 80, 54, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        assert image.save(str(fixture_env["workspace_project"] / f"albumnThumbnail/{n}.jpg"))
    errors = []
    monkeypatch.setattr(shell, "message", lambda parent, title, text: errors.append(text))
    monkeypatch.setattr(export, "message", lambda *args: None)
    dialogs = []
    allow_duplicate = False

    def respond(parent, title, text, confirm=False):
        dialogs.append((title, text))
        return title != "确认导入同名项目" or allow_duplicate

    monkeypatch.setattr(import_page, "message", respond)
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
        assert Path(page.folder.value()) == tmp_path / "exports"
        gallery = page.gallery
        item = gallery.item(0)
        images = item.data(Qt.ItemDataRole.UserRole)[1]
        assert len(images) == 5
        QTest.mouseMove(gallery.viewport(), gallery.visualItemRect(item).center())
        QTest.qWait(350)
        assert gallery.strip.isVisible()
        for tile, original in zip(gallery.strip.tiles, images, strict=True):
            assert tile.isVisible()
            assert abs(tile.width() - tile.height() * original.width() / original.height()) < 1.1
        assert not gallery.selectedItems()
        QTest.mouseMove(gallery.viewport(), gallery.viewport().rect().bottomRight())
        QTest.qWait(50)
        assert not gallery.strip.isVisible()
        page.search.setText("no-match")
        assert page.visible_count == 0
        page.search.clear()
        page.filter(True)
        assert len(page.gallery.projects()) == 1
        dirs = []
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (dirs.append(args[2]) or "", ""))
        window.pages.widget(1).pick()
        assert Path(dirs[0]) == tmp_path
        page.mode.setCurrentIndex(1)
        window.env.app_version = "10.0.5-199"
        page.start.click()
        wait()
        archive = next((tmp_path / "exports").glob("*.pxproj"))
        window.pages.widget(1).pick()
        assert Path(dirs[-1]) == tmp_path / "exports"
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(archive), ""))
        window.nav.setCurrentRow(1)
        target = window.pages.widget(1)
        window.resize(window.minimumSize())
        window.env.app_version = "10.1.0-343"
        target.choose.click()
        wait()
        assert target.preview.manifest.slim
        assert target.name.text() != target.preview.manifest.source.project_name
        assert window.size() == window.minimumSize()
        assert target.visibleRegion().contains(target.start.mapTo(target, target.start.rect().center()))
        assert target.missing and "#c62828" in target.refs.text()
        original_name = target.preview.manifest.source.project_name
        assert target.info.isVisible()
        assert target.info.text().splitlines() == [
            f"提示：本地已存在名为【{original_name}】的项目，建议改名以防混淆",
            "提示：项目版本 10.0.5-199 低于本机版本 10.1.0-343",
        ]
        assert target.info.palette().windowText().color().name() == "#1a3f8f"
        assert target.info.height() >= target.info.heightForWidth(target.info.width())
        assert target.hint.text() == "检查通过前，不会实际写入项目"
        for hint in (target.refs, target.hint):
            assert not hint.wordWrap()
            assert hint.width() >= hint.sizeHint().width()

        def answer_warning(proceed):
            box = app.activeModalWidget()
            assert box.defaultButton().text() == "返回映射"
            assert str(len(target.missing)) in box.text()
            if proceed:
                next(button for button in box.buttons() if button.text() == "继续检查").click()
            else:
                box.defaultButton().click()

        QTimer.singleShot(0, lambda: answer_warning(False))
        target.start.click()
        assert window.job is None and not dialogs
        QTimer.singleShot(0, lambda: answer_warning(True))
        target.name.setText(target.preview.manifest.source.project_name)
        target.start.click()
        wait()
        assert [title for title, _ in dialogs] == ["确认导入", "确认导入同名项目"]
        assert "不会覆盖原项目" in dialogs[-1][1]
        assert not (tmp_path / "backups").exists()
        allow_duplicate = True
        QTimer.singleShot(0, lambda: answer_warning(True))
        target.start.click()
        wait()
        assert [title for title, _ in dialogs[2:]] == ["确认导入", "确认导入同名项目", "导入完成"]
        assert page.gallery.count() == 2
    finally:
        window.close()
        log.remove()
