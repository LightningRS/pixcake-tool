from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QMainWindow,
    QProgressBar,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from pixcake_tool.core.paths import load_env
from pixcake_tool.util.log import configure, log

from .about import versions
from .widgets import label, message, row


class Job(QThread):
    progress = Signal(str)

    def __init__(self, work, done):
        super().__init__()
        self.work = work
        self.done = done
        self.error = None

    def report(self, text):
        log.info(text)
        self.progress.emit(text)

    def run(self):
        try:
            self.result = self.work(self.report)
        except Exception as exc:
            log.exception("任务失败")
            self.error = str(exc) or type(exc).__name__


class Shell(QMainWindow):
    account_changed = Signal()

    def __init__(self, home: Path):
        super().__init__()
        self.home = home
        self.settings = QSettings(str(home / "settings.ini"), QSettings.Format.IniFormat)
        self.job = None
        self.uid = None
        self.env = None
        self.setWindowTitle("PixCake Tool  ·  像素蛋糕辅助工具")
        self.resize(1100, 760)
        self.setMinimumSize(900, 660)
        container = QWidget()
        self.setCentralWidget(container)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(198)
        rail = QVBoxLayout(sidebar)
        rail.setContentsMargins(14, 26, 14, 18)
        rail.setSpacing(14)
        rail.addWidget(label("  PixCake Tool", "brand"))
        rail.addWidget(label("   像素蛋糕辅助工具", "sideText"))
        rail.addSpacing(12)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setSpacing(3)
        rail.addWidget(self.nav, 1)
        self.version = label("", "sideText")
        rail.addWidget(self.version)
        layout.addWidget(sidebar)
        right = QVBoxLayout()
        self.pages = QStackedWidget()
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        right.addWidget(self.pages, 1)
        self.status = label()
        self.status.setWordWrap(False)
        self.status.setMinimumWidth(1)
        self.status.setMaximumHeight(26)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.spinner = QProgressBar()
        self.spinner.setRange(0, 0)
        self.spinner.setFixedSize(108, 5)
        self.spinner.hide()
        footer = row(self.spinner, self.status)
        footer.setContentsMargins(30, 0, 30, 14)
        right.addLayout(footer)
        layout.addLayout(right, 1)

    def add_page(self, title, page):
        self.pages.addWidget(page)
        self.nav.addItem(title)
        if self.nav.count() == 1:
            self.nav.setCurrentRow(0)

    @property
    def account(self):
        return self.env.account(self.uid) if self.env and self.uid is not None else None

    def switch(self, uid):
        if uid is not None and uid != self.uid:
            self.uid = uid
            self.settings.setValue("uid", str(uid))
            self.account_changed.emit()

    def reload(self):
        self.uid = None
        self.env = None
        s = self.settings
        try:
            configure(self.home / "logs", s.value("level", "INFO"))
            self.env = load_env(s.value("data", ""), s.value("workspace", ""))
            log.debug(self.env.describe())
            accounts = self.env.accounts
            if accounts:
                self.uid = next(
                    (a.user_id for a in accounts if str(a.user_id) == s.value("uid", "")), accounts[0].user_id
                )
            self.version.setText(versions(self.env))
            self.status.setText("就绪" if accounts else "没有找到本地用户，请检查设置中的数据目录")
        except Exception as exc:
            log.exception("初始化失败")
            self.version.setText(versions(None))
            self.status.setText(str(exc))
            self.status.setToolTip(str(exc))
        for i in range(self.pages.count()):
            self.pages.widget(i).reload()
        if not self.account:
            self.nav.setCurrentRow(self.settings_index)

    def submit(self, title, work, done):
        if self.job is not None:
            raise RuntimeError("已有任务在运行")
        self.centralWidget().setEnabled(False)
        self.spinner.show()
        self.status.setText(title)
        log.info(title)
        self.job = Job(work, done)
        self.job.progress.connect(self.status.setText)
        self.job.finished.connect(self.finish)
        self.job.start()

    @Slot()
    def finish(self):
        job = self.job
        self.job = None
        job.deleteLater()
        self.centralWidget().setEnabled(True)
        self.spinner.hide()
        self.status.setText(job.error or "就绪")
        self.status.setToolTip(job.error or "")
        if job.error:
            message(self, "任务失败", job.error)
        else:
            job.done(job.result)

    def closeEvent(self, event):
        if self.job:
            event.ignore()
            self.status.setText("任务正在进行，请待任务完成后关闭窗口")
        else:
            super().closeEvent(event)
