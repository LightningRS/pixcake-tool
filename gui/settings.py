from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox

from pixcake_tool.util.log import LEVELS

from .widgets import Directory, Page, button, label, message, row


class Settings(Page):
    def __init__(self, host):
        super().__init__(
            host, "设置", "留空时自动查找像素蛋糕的数据目录和工作区。更改路径后请保存并重新扫描。"
        )
        s = host.settings
        self.data = Directory(s.value("data", ""), "自动检测  ·  包含 db 的目录")
        self.workspace = Directory(s.value("workspace", ""), "自动检测  ·  包含 project 的目录")
        self.detected = label()
        self.level = QComboBox()
        for name, value in LEVELS.items():
            self.level.addItem(f"{name}  ·  {value}", value)
        self.level.setCurrentIndex(max(0, self.level.findData(s.value("level", "INFO"))))
        self.body.addWidget(label("数据目录", "section"))
        self.body.addWidget(self.data)
        self.body.addWidget(label("工作区", "section"))
        self.body.addWidget(self.workspace)
        self.body.addWidget(self.detected)
        self.body.addWidget(label("日志级别", "section"))
        self.body.addLayout(row(self.level, button("打开日志目录", self.open_logs), None))
        self.body.addWidget(
            label("详细日志包含文件路径，分享前请检查个人信息。日志按 8 MB 分卷，保留 14 天。")
        )
        self.body.addStretch()
        self.body.addLayout(row(None, button("保存并重新扫描", self.save, True)))

    def open_logs(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.host.home / "logs")))

    def reload(self):
        env = self.host.env
        if env:
            self.detected.setText(
                f"当前数据目录   {env.data_root}\n当前工作区       {env.workspace_root}\n找到 {len(env.accounts)} 个用户"
            )
        else:
            self.detected.setText(self.host.status.text())

    def save(self):
        for path in (self.data.value(), self.workspace.value()):
            if path and not Path(path).is_dir():
                message(self, "目录不可用", path)
                return
        for key, value in (
            ("data", self.data.value()),
            ("workspace", self.workspace.value()),
            ("level", self.level.currentData()),
        ):
            self.host.settings.setValue(key, value)
        self.host.settings.sync()
        self.host.reload()
