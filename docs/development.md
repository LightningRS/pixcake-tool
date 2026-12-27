# 开发与运行说明

PixCake Tool 使用 Python 3.12+、PySide6 Essentials（Qt Widgets）、SQLite、Pydantic 和 Loguru。普通用户请参阅[图文使用指南](../README.md)。

## 源码启动

安装 uv 和 Python 后，在仓库目录双击 `start.cmd`，或运行以下命令。首次运行需要能访问 Python 软件源。uv 会自动创建本仓库的虚拟环境并安装依赖。

```powershell
uv run --no-dev python -m gui
```

## 设置与日志

Windows 数据目录通常为 `%APPDATA%\PixCake-qt_pro`。工作区优先使用手动指定的目录，其次读取注册表中的 `AppDataPath`。缺少注册表配置且默认工作区不存在时，程序还会检查数据目录下的 `project` 文件夹。

默认导出目录是当前运行目录下的 `exports`。用 `start.cmd` 启动时，运行目录为脚本所在目录。选择导入包时优先打开 `exports`，找不到时打开当前运行目录。

自动检测的数据目录和工作区会填入可编辑框。窗口左下角和「设置」中的「关于」显示本机像素蛋糕版本与工具版本。点击 MIT 可阅读许可全文，点击 GitHub 链接可打开项目主页。

在「设置」选择详细、常规、警告或错误，保存后生效。Windows 上的配置、日志和导入备份分别位于 `%LOCALAPPDATA%\PixCake Tool` 下的 `settings.ini`、`logs` 和 `backups`。日志每 8 MB 轮转，保留 14 天。备份请自行保管。

macOS 优先尝试 `~/Library/Application Support/PixCake-qt_pro` 作为像素蛋糕数据目录。若自动定位失败，在设置中选取包含 db 和 project 的相应目录。工具自己的配置保存在 Qt 的 AppLocalDataLocation 下。

## 构建版

独立运行版在目标操作系统和架构上运行 `uv run --no-sync python -m tools.package` 生成。构建前需安装构建依赖，详见 [开发指南](../CONTRIBUTING.md)。

若只需要 Python 程序包，在 Git 仓库中运行 `uv run --locked python build.py`，将当前 HEAD 打包到 dist。构建版在「关于」中显示该提交的日期及短哈希。使用安装了项目依赖的 Python 运行 .pyz，具体步骤见 [开发指南](../CONTRIBUTING.md)。

## 扩展与测试

- `gui/__main__.py` 中的 TOOLS 注册导航名称和页面工厂。新增工具可继承 `gui.widgets.Page`，实现 reload，然后注册到 TOOLS。设置页固定放在工具列表后。
- `gui/shell.py` 管理用户环境与串行后台任务。通过 host.submit 提交工作函数，文件和数据库操作在工作线程执行，在完成回调中更新界面。线程中只读取提交前捕获的参数。
- `gui/gallery.py` 负责缩略图和卡片绘制。`gui/transfer.py` 负责预览、冲突检查和写入前复查。
- `pixcake_tool/core` 从同级 pixcake-tool 仓库的 b4f2c5c 基线移植并独立维护，不依赖命令行项目。包格式保持 v1。测试数据由临时目录生成，不向真实账户写入。

```powershell
uv sync --locked
uv run --locked ruff check .
uv run --locked pytest -q -rs
```

窗口测试使用 Qt offscreen 平台模拟选择封面、精简导出和导入。缺少 PySide6 时会跳过该项，请检查 pytest 的跳过摘要。
