# PixCake Tool GUI

面向 Windows 和 macOS 的像素蛋糕项目迁移工具。使用 Python 3.12+、PySide6 Essentials（Qt Widgets）、SQLite、Pydantic 和 Loguru。

[更新日志](CHANGELOG.md) · [开发指南](CONTRIBUTING.md) · [协作规范](AGENTS.md) · [MIT 许可](LICENSE) · [GitHub 项目主页](https://github.com/LightningRS/pixcake-tool)

## 独立运行版

在仓库的 Releases 中选择与设备匹配的 ZIP，核对 SHA256SUMS.txt 后完整解压。无需安装 Python。

| 系统 | 文件名后缀 | 启动方式 |
| --- | --- | --- |
| Windows Intel / AMD 64 位 | windows-x86_64.zip | 双击 PixCakeTool.exe |
| Windows ARM64 | windows-arm64.zip | 双击 PixCakeTool.exe |
| macOS 14+ Intel | macos-x86_64.zip | 打开 PixCakeTool.app |
| macOS 14+ Apple Silicon | macos-arm64.zip | 打开 PixCakeTool.app |

Windows 的 runtime 目录需要与 exe 放在一起。当前自动构建未使用开发者证书签名，也未做 Apple 公证，系统可能提示来源未知或限制启动。macOS 的实际像素蛋糕目录和数据库兼容性还需在目标设备上验证，首次使用请先核对设置并备份。

## 源码启动

安装 uv 和 Python 后，在仓库目录双击 `start.cmd`，或运行以下命令。首次运行需要能访问 Python 软件源。uv 会自动创建本仓库的虚拟环境并安装依赖。

```powershell
uv run --no-dev python -m gui
```

## 使用

默认导出目录为当前运行目录下的 `exports`。选择导入包时优先打开该目录，若尚未创建则打开当前运行目录。双击 start.cmd 时运行目录为脚本所在目录。

1. 在「设置」核对数据目录、工作区和本机版本。数据目录通常为 `%APPDATA%\PixCake-qt_pro`，下一级为 `db`。工作区下一级为 `project`，可与数据目录相同。清空自定义路径即可恢复自动检测。手动指定优先于注册表中的 AppDataPath。注册表缺失且默认工作区不存在时，程序会检查数据目录中的 project 文件夹。
2. 在「导出项目」选择本地用户，按项目名或 ID 筛选，点击封面可多选。搜索会取消隐藏项目的选中状态。悬停卡片可按原比例查看最多 5 张平铺预览。项目卡片优先使用 projectIcon 中能读取的图片，其次检查 albumnThumbnail。缺少数据库或工作区的卡片无法导出。每个项目写入一个独立的 `.pxproj`，重名时自动编号。
3. 默认完整导出保留工作区缓存。精简模式跳过原工具识别的可再生缓存，保留编辑记录、蒙版及项目封面。建议首次迁移使用完整模式。**外部原图均需另行备份。**
4. 导入前完全退出像素蛋糕。仅选择可信来源的包，检查版本和目标用户。可修改建议的项目名称，ID 冲突会自动分配。已删除的项目不占用名称。若保留与现有项目相同的名称，二次确认后会新建独立项目，不会覆盖原项目。若原图位置发生变化，点击「重新定位」选择原路径前缀和本机文件夹，可多次映射。缺失项可在最终确认前核对。
5. 导入会备份目标用户的 user-base.db，失败时尝试回滚。成功后启动像素蛋糕检查结果，再决定是否清理原数据。跨用户导入沿用原工具的关联字段处理，部分缩略图关联可能需要重新建立。

## 设置与日志

自动检测的数据目录和工作区会填入可编辑框。窗口左下角和「设置」中的「关于」显示本机像素蛋糕版本与工具版本。点击 MIT 可阅读许可全文，点击 GitHub 链接可打开项目主页。

在「设置」选择详细、常规、警告或错误，保存后生效。配置、日志和导入备份分别位于 `%LOCALAPPDATA%\PixCake Tool` 下的 `settings.ini`、`logs` 和 `backups`。日志每 8 MB 轮转，保留 14 天。备份请自行保管。

macOS 优先尝试 `~/Library/Application Support/PixCake-qt_pro` 作为像素蛋糕数据目录。若自动定位失败，在设置中选取包含 db 和 project 的相应目录。工具自己的配置保存在 Qt 的 AppLocalDataLocation 下。

## 构建版

独立运行版在目标操作系统和架构上运行 `uv run --no-sync python -m tools.package` 生成。构建前需安装构建依赖，详见 [开发指南](CONTRIBUTING.md)。

若只需要 Python 程序包，在 Git 仓库中运行 `uv run --locked python build.py`，将当前 HEAD 打包到 dist。构建版在「关于」中显示该提交的日期及短哈希。使用安装了项目依赖的 Python 运行 .pyz，具体步骤见 [开发指南](CONTRIBUTING.md)。

## 扩展与测试

- `gui/__main__.py` 中的 TOOLS 注册导航名称和页面工厂。新增工具可继承 `gui.widgets.Page`，实现 reload，然后注册到 TOOLS。设置页固定放在工具列表后。
- `gui/shell.py` 管理用户环境与串行后台任务。通过 host.submit 提交工作函数，文件和数据库操作在工作线程执行，在完成回调中更新界面。线程中只读取提交前捕获的参数。
- `gui/gallery.py` 负责缩略图和卡片绘制。`gui/transfer.py` 负责预览、冲突检查和写入前复查。
- `pixcake_tool/core` 从同级 pixcake-tool 仓库的 b4f2c5c 基线移植并独立维护，不依赖命令行项目。包格式保持 v1。测试数据由临时目录生成，不向真实账户写入。

```powershell
uv sync
uv run ruff check .
uv run pytest -q -rs
```

窗口测试使用 Qt offscreen 平台模拟选择封面、精简导出和导入。缺少 PySide6 时会跳过该项，请检查 pytest 的跳过摘要。
