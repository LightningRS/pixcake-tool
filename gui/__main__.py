import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication

from .export import Export
from .import_page import ImportPage
from .settings import Settings
from .shell import Shell
from .theme import STYLE

TOOLS = [("导出项目", Export), ("导入项目", ImportPage)]


def build_window(home):
    window = Shell(home)
    for title, factory in TOOLS:
        window.add_page(title, factory(window))
    window.settings_index = window.pages.count()
    window.add_page("设置", Settings(window))
    window.reload()
    return window


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--smoke-test":
        from .smoke import smoke_test

        return smoke_test(Path(sys.argv[2]), build_window)
    app = QApplication(sys.argv)
    app.setApplicationName("PixCake Tool")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    home = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    window = build_window(home)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
