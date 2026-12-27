from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def label(text="", role="muted"):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(role)
    widget.setWordWrap(True)
    return widget


def button(text, handler, primary=False):
    widget = QPushButton(text)
    widget.clicked.connect(handler)
    if primary:
        widget.setObjectName("primary")
    return widget


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(10)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def message(parent, title, text, confirm=False):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text[:1200])
    if len(text) > 1200:
        box.setDetailedText(text)
    if confirm:
        yes = box.addButton("确认导入", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() == yes
    box.addButton("知道了", QMessageBox.ButtonRole.AcceptRole)
    box.exec()


class Directory(QWidget):
    def __init__(self, default="", placeholder="选择文件夹"):
        super().__init__()
        self.edit = QLineEdit(str(default))
        self.edit.setPlaceholderText(placeholder)
        layout = row(self.edit, button("浏览…", self.browse))
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "选择文件夹", self.value())
        if path:
            self.edit.setText(str(Path(path)))

    def value(self):
        return self.edit.text().strip()


class Page(QWidget):
    def __init__(self, host, title, subtitle):
        super().__init__()
        self.host = host
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(30, 24, 30, 20)
        self.body.setSpacing(14)
        self.body.addWidget(label(title, "heading"))
        self.body.addWidget(label(subtitle))

    def reload(self):
        pass


class Accounts(QComboBox):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.currentIndexChanged.connect(self.select_account)
        host.account_changed.connect(self.sync)

    def select_account(self, index):
        self.host.switch(self.itemData(index))

    def sync(self):
        self.blockSignals(True)
        self.clear()
        if self.host.env:
            for account in self.host.env.accounts:
                self.addItem(account.name, account.user_id)
            self.setCurrentIndex(self.findData(self.host.uid))
        self.blockSignals(False)
