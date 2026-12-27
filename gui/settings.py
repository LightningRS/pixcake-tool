from importlib.resources import files
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QDialog, QGridLayout, QPlainTextEdit, QVBoxLayout

from pixcake_tool import __version__
from pixcake_tool.util.log import LEVELS

from . import about
from .widgets import Directory, Page, button, label, message, row


class Settings(Page):
    def __init__(self, host):
        super().__init__(host, "设置", "可以直接编辑检测到的目录。清空后保存可恢复自动检测。")
        self.body.setSpacing(10)
        self.data = Directory(placeholder="自动检测包含 db 的目录")
        self.workspace = Directory(placeholder="自动检测包含 project 的目录")
        self.detected = label()
        self.level = QComboBox()
        for name, value in LEVELS.items():
            self.level.addItem(f"{name}  ·  {value}", value)
        self.level.setCurrentIndex(max(0, self.level.findData(host.settings.value("level", "INFO"))))
        for title, field in (("数据目录", self.data), ("工作区", self.workspace)):
            self.body.addWidget(label(title, "section"))
            self.body.addWidget(field)
        self.body.addWidget(self.detected)
        self.body.addSpacing(6)
        self.body.addLayout(
            row(label("日志级别", "section"), self.level, button("打开日志目录", self.open_logs), None)
        )
        self.body.addWidget(label("日志每 8 MB 分卷，保留 14 天。分享详细日志前请检查个人信息。"))
        self.body.addLayout(row(None, button("保存并重新扫描", self.save, True)))
        self.body.addStretch()
        self.body.addWidget(label("关于 PixCake Tool", "section"))
        versions = QGridLayout()
        versions.setHorizontalSpacing(14)
        versions.setVerticalSpacing(2)
        versions.setColumnMinimumWidth(2, 16)
        versions.setColumnStretch(5, 1)
        self.local_version = label()
        versions.addWidget(label("像素蛋糕"), 0, 0)
        versions.addWidget(self.local_version, 0, 1)
        versions.addWidget(label("工具版本"), 0, 3)
        versions.addWidget(label(__version__), 0, 4)
        if about.UPDATED:
            versions.addWidget(label("更新日期"), 1, 0)
            versions.addWidget(label(about.UPDATED), 1, 1)
        if about.DISPLAY_COMMIT:
            versions.addWidget(label("构建提交" if about.COMMIT else "当前提交"), 1, 3)
            versions.addWidget(label(about.DISPLAY_COMMIT), 1, 4)
        for index in range(versions.count()):
            field = versions.itemAt(index).widget()
            field.setWordWrap(False)
            field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addLayout(versions)
        self.links = label()
        self.links.setTextFormat(Qt.TextFormat.RichText)
        self.links.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.links.setText(
            f'开源协议　<a href="license">MIT</a>　　 GitHub　<a href="{about.HOMEPAGE}">{about.HOMEPAGE}</a>'
        )
        self.links.linkActivated.connect(self.open_link)
        self.body.addWidget(self.links)

    def open_link(self, url):
        if url == about.HOMEPAGE:
            if not QDesktopServices.openUrl(QUrl(url)):
                message(self, "无法打开浏览器", url)
        elif url == "license":
            resource = (
                files("gui").joinpath("LICENSE")
                if about.COMMIT
                else Path(__file__).resolve().parents[1] / "LICENSE"
            )
            dialog = QDialog(self)
            dialog.setWindowTitle("MIT License")
            dialog.resize(620, 510)
            body = QVBoxLayout(dialog)
            text = QPlainTextEdit(resource.read_text(encoding="utf-8"))
            text.setReadOnly(True)
            body.addWidget(text)
            body.addWidget(button("关闭", dialog.accept))
            dialog.exec()

    def open_logs(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.host.home / "logs")))

    def reload(self):
        env = self.host.env
        self.detected.setText(f"找到 {len(env.accounts)} 个本地用户" if env else self.host.status.text())
        self.auto = {}
        for key, field in (("data", self.data), ("workspace", self.workspace)):
            saved = self.host.settings.value(key, "")
            detected = str(getattr(env, key + "_root")) if env else ""
            self.auto[key] = detected if not saved else None
            field.edit.setText(saved or detected)
            field.edit.setCursorPosition(0)
        self.local_version.setText(env.app_version if env and env.app_version else "未知")

    def save(self):
        values = {}
        for key, field in (("data", self.data), ("workspace", self.workspace)):
            path = field.value()
            if path == self.auto[key]:
                path = ""
            if path and not Path(path).is_dir():
                message(self, "目录不可用", path)
                return
            values[key] = path
        values["level"] = self.level.currentData()
        for key, value in values.items():
            self.host.settings.setValue(key, value)
        self.host.settings.sync()
        self.host.reload()
