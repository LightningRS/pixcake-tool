# 开发指南

## 环境和检查

在仓库根目录运行。推荐 Windows 和 Python 3.12 以上版本。窗口测试使用 Qt 的 offscreen 平台，测试图片、数据库和配置都在临时目录创建。

```powershell
uv sync --locked
uv run --locked python -m gui
uv run --locked ruff check .
uv run --locked pytest -q -rs
```

提交前对改动的 Python 文件执行 `uv run --locked ruff format` 并附上具体文件路径。调整依赖后使用 `uv lock` 并检查锁文件差异。若 pytest 跳过 PySide6 测试，检查当前解释器和虚拟环境，再运行 `uv run --locked pytest tests/test_gui.py tests/test_settings.py -q -rs`。

## 添加辅助工具

1. 在 `gui/` 建立页面模块，继承 `gui.widgets.Page`。构造函数接收 host、创建控件、连接信号。通过 reload 读取新的环境，处理未找到用户、路径不可用和空列表等情况。
2. 在 `gui/__main__.py` 的 TOOLS 中加入 `("工具名称", PageClass)`。导航和设置页由 Shell 管理。与当前用户联动的页面可以监听 account_changed，独立目标用户可参考 ImportPage。
3. 将可单独测试的操作放入核心层或独立服务。调用 `host.submit(title, work, done)` 前读取控件参数。work 接收进度回调，返回数据，由 done 在主线程更新界面。工作线程可以使用 QImage，QPixmap 和 QWidget 留在主线程。
4. 在 tests 下补充正常、取消、缺失数据和失败路径。窗口测试可参考 test_gui.py，使用 `monkeypatch` 替换文件选择与确认对话框。手动检查 900 × 660 和高缩放下的控件、长路径与中文显示。

## 数据和兼容性

- 使用 tests/conftest.py 的 fixture_env 或 build_fixture_env 在 tmp_path 下构造项目，测试日志与设置也须隔离。真实数据仅在确有需要时只读观察。
- 导出使用只读 SQLite 连接及 backup 快照，避免直接复制带 WAL 的活动库。完整模式保留缓存，精简模式仅过滤已识别的可重建文件。旧包不得被覆盖。
- 导入先校验和预览，再明确确认。写入前复查进程、目标及文件状态，保留导入锁、数据库备份、自检与回滚。涉及路径或 ID 的改动应覆盖跨用户、同名、相邻目录及失败回滚。
- 项目包的 `PACKAGE_FORMAT_VERSION` 仅随格式兼容性变化。新增字段尽量提供默认值，并验证旧版 .pxproj 包的读取。

## 提交和发布

提交采用 `类型(模块): 中文摘要`，使用半角括号及冒号，冒号后一个空格。常用类型为 feat、fix、refactor、test、docs、build 和 chore。每次提交聚焦一项可核验的改变，例如 `fix(导入): 重新检查同名项目`。提交前运行 `git diff --cached --check` 并阅读暂存差异。

版本从 0.1.0 开始。默认按补丁号逐次递增，例如 0.1.0 → 0.1.1 → 0.1.2。每次发布递增一次，发布计划指定升级次版本或主版本时再调整相应位。

1. 对照最新 v 标签，更新 pyproject.toml 的 version 与 pixcake_tool/__init__.py 的 __version__，执行 `uv lock`。将 CHANGELOG.md 的未发布条目归入新版本并填写日期。
2. 完成测试、静态检查及代码审阅，提交发布改动，确认 `git status -sb` 工作区干净。
3. 执行 `uv run --locked python build.py`。构建脚本从 Git HEAD 读取已提交文件，输出 dist 下的 .pyz，内含 MIT 全文、提交日期和 12 位提交号。构建物需在装有项目依赖的 Python 环境运行。
4. 使用 `uv run --locked python dist/pixcake-tool-gui-0.1.1.pyz` 验证构建，将示例版本换成本次版本。打开设置，核对工具版本、GitHub 链接、许可全文、更新日期和提交号。源码调试运行时隐藏构建信息。
5. 验证通过后为同一提交添加对应的本地标签，如 `git tag v0.1.1`。发布和推送由维护者安排。
