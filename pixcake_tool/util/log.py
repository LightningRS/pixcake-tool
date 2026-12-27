"""应用启动后配置文件日志，导入模块时不访问磁盘。"""

from pathlib import Path

from loguru import logger as log

LEVELS = {"详细": "DEBUG", "常规": "INFO", "警告": "WARNING", "错误": "ERROR"}


def configure(directory: Path, level: str):
    directory.mkdir(parents=True, exist_ok=True)
    log.remove()
    # Loguru interprets braces in a file path as formatting placeholders.
    target = str(directory / "pixcake.log").replace("{", "{{").replace("}", "}}")
    log.add(target, level=level, encoding="utf8", rotation="8 MB", retention="14 days", diagnose=False)
    log.info("日志级别 {}", level)
