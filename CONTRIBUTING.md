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

### 本地构建

在目标平台用原生 64 位 CPython 3.13 构建。建议使用干净的虚拟环境。构建脚本从 HEAD 取应用代码，先提交改动，并确保工具脚本与 HEAD 一致。

```powershell
uv sync --locked --no-dev --python 3.13
uv pip install -r tools/build-requirements.txt
uv run --no-sync python -m tools.package
```

构建工具单独安装，用 --no-sync 保留它们。完成后用 `uv sync --locked` 恢复开发环境。若只需要复用本机依赖的 .pyz，直接运行 `uv run --locked python build.py`。

- Windows 从 CPython 目录收集标准库及扩展，使用 distlib 的原生窗口启动器和隔离的 ._pth。保留 PySide6 Essentials 的 Core、Gui、Widgets、Windows 平台、离屏和图片插件。新增导入或插件时同步检查 tools/windows.py 的白名单。保留 runtime、LICENSE 和 licenses。
- macOS 使用 PyInstaller 的 onedir 和 windowed 模式分别生成 Intel、Apple Silicon 应用，通过 ditto 保存符号链接和执行权限。当前配置未接入开发者证书签名或公证。
- 打包脚本在 dist 输出 ZIP 前，会检查架构、压缩体积和解压启动。每包目前限 85 MiB，超过时先核对打入的模块及插件，评估后记录调整理由。请保留第三方许可、版本与对应源码获取信息。可替换的 Qt 动态库独立保留。
- 自检使用独立临时目录和离屏 Qt，验证窗口初始化、SQLite、JPEG、许可文本、提交号和日期。发布前仍需在目标系统检查真实窗口和文件对话框，确认像素蛋糕目录识别正确。只使用隔离的仿真项目做导入测试。

### 发布说明与署名

每个发布版本使用 CHANGELOG.md 中独立的 `## 0.1.2（2026-12-27）` 格式标题，正文按用户可见的变化分条描述。外部贡献须在对应变更中列出实际存在的 Issue、PR，分别 @问题报告者、PR 原作者及重要共同作者。格式示意为 `修复导入路径识别（Issue #123 @reporter，PR #456 @author）`。没有对应记录时只写已有信息，不能编造编号或以合并者替代作者。

tools/release.py 从上一可达版本标签收集提交，通过 GitHub GraphQL 查询关联的已合并 PR、关闭的 Issue 和已关联账号的提交作者，补查提交信息、PR 描述及更新日志里的本仓库编号。自动归属会去重。未关联 GitHub 账号的作者、跨仓库引用和未被记录的外部贡献需人工核对，在更新日志中明确写入链接及 @账号。接口失败、记录超出单页限制或关联编号无效时，先补全数据或修复查询，再重试。没有外部贡献时不添加虚构的致谢。

### 发布步骤

1. 对照上一版本递增 pyproject.toml 的 version 与 pixcake_tool/__init__.py 的 __version__，执行 `uv lock`。将“未发布”条目移入本版，核对日期和署名。运行 `uv run --locked python -m tools.release v0.1.2` 检查版本和更新内容，替换为实际版本。
2. 完成检查、测试和审阅后提交。推送任意分支或创建、更新拉取请求时只运行[检查与测试](.github/workflows/check.yml)。两个工作流均可手动运行。[构建与发布](.github/workflows/release.yml) 会先调用检查流程，通过后生成四个平台的构建产物，保留 14 天。手动运行不会创建 Release。
3. 确认工作区干净，在同一提交创建本地版本标签，例如 `git tag v0.1.2`。配置好 GitHub 远端并获得发布授权后，推送对应提交和该标签。只推本次发布标签，避免触发历史版本的工作流。
4. 推送 v 开头的标签会触发正式发布。检查任务校验版本、更新日志和锁文件，四个独立构建都成功后，发布任务再检查标签指向、产物数量和 ZIP 完整性，生成 SHA256SUMS.txt，通过 GitHub CLI 创建 Release。只有发布任务需要 contents 写入及 issues、pull-requests 读取权限。仓库应限制发布标签的创建和修改权限。
5. 核对 Release 正文、署名和四个下载包的校验值。若上传中断，先查看是否已存在草稿或正式版本，避免重复发布。已公开的版本不移动标签，修正内容后递增版本号。
