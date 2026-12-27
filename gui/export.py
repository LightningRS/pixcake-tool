from pathlib import Path

from PySide6.QtCore import QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QLineEdit

from pixcake_tool.core.exporter import export_projects
from pixcake_tool.util.log import log

from .gallery import Gallery, scan
from .widgets import Accounts, Directory, Page, button, label, message, row


class Export(Page):
    def __init__(self, host):
        super().__init__(
            host, "导出项目", "单击卡片可多选。每个项目生成一个 .pxproj 包，外部原图需另行备份。"
        )
        self.accounts = Accounts(host)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索项目名称或 ID")
        self.body.addLayout(
            row(label("用户", "section"), self.accounts, self.search, button("刷新", self.refresh))
        )
        self.gallery = Gallery()
        self.count = label()
        self.body.addLayout(
            row(
                self.count,
                None,
                button("全选当前结果", lambda: self.filter(True)),
                button("清空", self.gallery.clearSelection),
            )
        )
        self.body.addWidget(self.gallery, 1)
        self.mode = QComboBox()
        self.mode.addItem("完整导出  ·  保留缓存", False)
        self.mode.addItem("精简导出  ·  跳过预览缓存", True)
        default = (
            Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))
            / "PixCake Exports"
        )
        self.folder = Directory(host.settings.value("output", str(default)))
        self.body.addLayout(
            row(label("保存到", "section"), self.folder, button("打开目录", self.open_folder))
        )
        self.start = button("导出所选项目", self.export, True)
        self.body.addLayout(row(self.mode, None, self.start))
        self.search.textChanged.connect(lambda: self.filter())
        self.gallery.itemSelectionChanged.connect(self.update_selection)
        host.account_changed.connect(self.refresh)
        self.visible_count = 0
        self.update_selection()

    def open_folder(self):
        path = Path(self.folder.value())
        if self.folder.value() and path.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))
        else:
            message(self, "目录不存在", "首次导出时将自动创建目录。")

    def reload(self):
        self.accounts.sync()
        self.refresh()

    def refresh(self):
        env, account = self.host.env, self.host.account
        self.gallery.clear()
        self.filter()
        if account:
            self.host.submit("正在读取项目封面…", lambda report: scan(env, account), self.show_projects)

    def show_projects(self, projects):
        self.gallery.populate(projects)
        self.filter()
        if projects and not any(p.has_workspace for p, _ in projects):
            self.host.status.setText("找不到项目文件，请在设置中检查工作区目录。")

    def filter(self, select=False):
        self.visible_count = self.gallery.filter_items(self.search.text(), select)
        self.update_selection()

    def update_selection(self):
        size = len(self.gallery.selectedItems())
        self.count.setText(
            f"{self.visible_count} 个项目    ·    已选 {size}" if self.visible_count else "暂无匹配项目"
        )
        self.start.setEnabled(size > 0)

    def export(self):
        path = self.folder.value()
        projects = self.gallery.projects()
        env, account = self.host.env, self.host.account
        slim = self.mode.currentData()
        if not path or not Path(path).is_absolute():
            message(self, "请选择导出目录", "请使用完整的文件夹路径。")
            return
        target = Path(path).resolve()
        if any(
            target.is_relative_to(root.resolve()) for root in (env.db_dir, env.workspace_root / "project")
        ):
            message(self, "请选择其他位置", "请将备份保存在像素蛋糕项目目录之外。")
            return
        self.host.settings.setValue("output", str(target))
        self.host.submit(
            "正在打包项目…",
            lambda report: export_projects(env, account, projects, target, slim, report),
            self.complete,
        )

    def complete(self, results):
        success = sum(r.ok for r in results)
        lines = [f"成功 {success} 个，失败 {len(results) - success} 个"]
        for result in results:
            lines.append(str(result.package_path) if result.ok else f"{result.project.name}：{result.error}")
            if not result.ok:
                log.error(lines[-1])
            for warning in result.warnings:
                log.warning(warning)
                lines.append(warning)
            if result.missing_refs:
                lines.append(f"{len(result.missing_refs)} 个外部原图引用缺失")
                log.warning(lines[-1])
        message(self, "导出结果", "\n".join(lines))
