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
    from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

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
    monkeypatch.setattr(import_page, "message", lambda parent, title, text: dialogs.append((title, text)))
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

        selected = tmp_path / "相册" / "原图"
        selected.mkdir(parents=True)
        starts = []

        def choose_directory(parent, title, directory):
            starts.append(Path(directory))
            return str(selected) if len(starts) == 1 else ""

        monkeypatch.setattr(QInputDialog, "getItem", lambda *args: (args[3][0], True))
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", choose_directory)
        target.add.click()
        wait()
        assert str(selected) in target.mappings.values()
        target.reset.click()
        wait()
        target.add.click()
        target.add.click()
        selected.parent.rename(tmp_path / "已移动")
        target.add.click()
        assert starts == [tmp_path, selected.parent, selected.parent, tmp_path]

        execute_dialog = QMessageBox.exec
        cancel_at = "仍有原图或目录缺失"
        backgrounds = []

        def respond(box):
            title = box.windowTitle()
            dialogs.append((title, box.text()))
            buttons = {button.text(): button for button in box.buttons()}
            action = "确认导入" if title == "确认导入" else "继续导入"
            assert set(buttons) == {action, "取消"}
            assert box.defaultButton() == buttons["取消"]
            if title != "确认导入":
                assert box.icon() == QMessageBox.Icon.Warning

            def click():
                if title == "确认导入":
                    image = buttons[action].grab().toImage()
                    backgrounds.append(image.pixelColor(image.width() // 2, image.height() // 8).name())
                buttons["取消" if title == cancel_at else action].click()

            QTimer.singleShot(0, click)
            return execute_dialog(box)

        monkeypatch.setattr(QMessageBox, "exec", respond)
        target.start.click()
        assert window.job is None and len(dialogs) == 1
        assert str(len(target.missing)) in dialogs[0][1]
        dialogs.clear()
        cancel_at = "确认导入"
        target.start.click()
        wait()
        assert [title for title, _ in dialogs] == ["仍有原图或目录缺失", "确认导入"]
        assert backgrounds == ["#ffda57"]
        lines = dialogs[-1][1].splitlines()
        assert lines[:3] == [
            f"原项目名：{original_name}",
            f"新项目名：{target.name.text()}",
            f"原项目ID：{target.preview.manifest.source.project_id}",
        ]
        assert lines[3].startswith("新项目ID：")
        assert lines[4:7] == ["目录映射：0 项", "", "提示：项目版本 10.0.5-199 低于本机版本 10.1.0-343"]
        assert lines[7].startswith(f"提示：仍有 {len(target.missing)} 个外部原图或目录缺失")
        assert not (tmp_path / "backups").exists()
        dialogs.clear()
        cancel_at = "确认导入同名项目"
        target.name.setText(original_name)
        target.start.click()
        wait()
        assert [title for title, _ in dialogs] == ["仍有原图或目录缺失", "确认导入同名项目"]
        assert dialogs[-1][1] == (
            f"本地已存在名为【{original_name}】的项目，可能引起混淆（不会覆盖已有项目），是否确定继续导入？"
        )
        assert not (tmp_path / "backups").exists()
        dialogs.clear()
        cancel_at = None
        target.start.click()
        wait()
        assert [title for title, _ in dialogs] == [
            "仍有原图或目录缺失", "确认导入同名项目", "确认导入", "导入完成"
        ]
        assert page.gallery.count() == 2
    finally:
        window.close()
        log.remove()
