"""在临时目录中验证可执行包，退出时输出构建身份供发布脚本核对。"""

import os
import sqlite3
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from pixcake_tool import __version__
from pixcake_tool.core.models import ProjectRow

from . import about
from .shell import Shell


def smoke_test(home: Path, factory: Callable[[Path], Shell]) -> int:
    home.mkdir()
    os.environ["APPDATA"] = str(home)
    (home / "PixCake-qt_pro").mkdir()
    app = QApplication([])
    window = factory(home)
    window.show()
    app.processEvents()
    try:
        with sqlite3.connect(":memory:") as conn:
            conn.execute("SELECT 1")
        ProjectRow(id=1, user_id=1, name="临时项目")
        image = QImage(16, 16, QImage.Format.Format_RGB32)
        image.fill(0)
        path = str(home / "test.jpg")
        if not image.save(path) or QImage(path).isNull():
            raise RuntimeError("JPEG 插件不可用")
        if not window.env or window.pages.count() < 3 or not about.COMMIT or not about.UPDATED:
            raise RuntimeError("窗口或构建信息缺失")
        if "MIT License" not in files("gui").joinpath("LICENSE").read_text(encoding="utf8"):
            raise RuntimeError("缺少许可声明")
        (home / "ok").write_text(f"{__version__} {about.COMMIT} {about.UPDATED}", encoding="utf8")
    finally:
        window.close()
    return 0
