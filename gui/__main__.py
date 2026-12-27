import sys

from PySide6.QtWidgets import QApplication, QLabel

from .shell import Shell


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("PixCake Tool")
    app.setStyle("Fusion")
    window = Shell()
    window.add_page("工具箱", QLabel("像素蛋糕辅助工具"))
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
