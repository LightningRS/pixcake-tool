#!/usr/bin/env python3
"""包级常量。"""

__version__ = "0.1.0"

#: 项目包标识（写入 manifest.format）
PACKAGE_FORMAT = "pixcake-project-package"
#: 工具支持的最高包格式版本
PACKAGE_FORMAT_VERSION = 1
#: 建议的包扩展名
PACKAGE_SUFFIX = ".pxproj"

#: 像素蛋糕主程序名（用于运行状态检测）
APP_PROCESS_NAME = "pixcake.exe"
#: 注册表根路径
REGISTRY_KEY = r"Software\PixCake-qt_pro"
