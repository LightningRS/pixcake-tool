from PySide6.QtWidgets import (
    QHBoxLayout, QListWidget, QMainWindow, QStackedWidget, QWidget,
)


class Shell(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PixCake Tool  ·  像素蛋糕辅助工具")
        self.resize(1080, 740)
        container = QWidget()
        self.setCentralWidget(container)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        self.nav = QListWidget()
        self.nav.setFixedWidth(180)
        self.pages = QStackedWidget()
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        layout.addWidget(self.nav)
        layout.addWidget(self.pages, 1)

    def add_page(self, title: str, page: QWidget):
        self.pages.addWidget(page)
        self.nav.addItem(title)
        if self.nav.count() == 1:
            self.nav.setCurrentRow(0)
