from pathlib import Path

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit, QListWidget, QMessageBox, QPushButton

from pixcake_tool.core import importer
from pixcake_tool.core.models import ImportPlan
from pixcake_tool.core.remap import PathMapper, native_path
from pixcake_tool.util.log import log

from . import transfer
from .widgets import Accounts, Page, button, label, message, row


class ImportPage(Page):
    def __init__(self, host):
        super().__init__(
            host,
            "导入项目",
            "仅导入可信来源的 .pxproj 文件。写入前请完全退出像素蛋糕，工具会自动备份用户数据库。",
        )
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.path.setPlaceholderText("尚未选择项目包")
        self.choose = button("选择项目包…", self.pick)
        self.body.addLayout(row(self.path, self.choose))
        self.summary = label()
        self.body.addWidget(self.summary)
        self.info = label(role="info")
        self.body.addWidget(self.info)
        self.accounts = Accounts(host, shared=False)
        self.accounts.currentIndexChanged.connect(self.change_target)
        self.name = QLineEdit()
        self.name.setPlaceholderText("校验后可编辑项目名")
        self.body.addLayout(
            row(label("目标用户", "section"), self.accounts, label("项目名称", "section"), self.name)
        )
        self.refs = label("外部原图", "section")
        self.refs.setWordWrap(False)
        self.refs.setTextFormat(Qt.TextFormat.RichText)
        self.add = button("重新定位…", self.remap)
        self.reset = button("重置映射", self.clear_maps)
        self.body.addLayout(row(self.refs, None, self.add, self.reset))
        self.paths = QListWidget()
        self.body.addWidget(self.paths, 1)
        self.start = button("检查并导入", self.prepare, True)
        self.hint = label("检查通过前，不会实际写入项目")
        self.hint.setWordWrap(False)
        self.body.addLayout(row(self.hint, None, self.start))
        self.preview = None

    @property
    def target(self):
        uid = self.accounts.currentData()
        return self.host.env.account(uid) if uid is not None else None

    def change_target(self):
        if self.preview:
            preview, account = self.preview, self.target
            self.start.setEnabled(False)
            self.host.submit(
                "正在检查项目名称…",
                lambda report: importer.suggest_import_name(account, preview.manifest.source.project_name),
                self.show_name,
            )

    def reload(self):
        self.accounts.sync()
        self.choose.setEnabled(bool(self.host.account))
        self.preview = None
        self.mappings = {}
        self.path.clear()
        self.name.clear()
        self.name.setEnabled(False)
        self.summary.setText("选择项目包后将检查版本、数据库和工作区文件清单。")
        self.info.hide()
        self.refs.setText("外部原图")
        self.paths.clear()
        for widget in (self.start, self.add, self.reset):
            widget.setEnabled(False)

    def pick(self):
        folder = Path.cwd() / "exports"
        filename, _ = QFileDialog.getOpenFileName(
            self, "选择项目包", str(folder if folder.is_dir() else Path.cwd()), "像素蛋糕项目包 (*.pxproj)"
        )
        if not filename:
            return
        uid = self.accounts.currentData()
        self.reload()
        self.accounts.setCurrentIndex(self.accounts.findData(uid))
        path = Path(filename)
        env, account = self.host.env, self.target

        def inspect(report):
            preview = transfer.inspect_package(env, path)
            name = importer.suggest_import_name(account, preview.manifest.source.project_name)
            return preview, name, importer.plan_external_refs(preview.manifest)

        self.host.submit("正在校验项目包…", inspect, self.loaded)

    def loaded(self, data):
        self.preview, name, refs = data
        self.mappings = {}
        self.show_refs(refs)
        self.show_name(name)

    def show_name(self, name):
        manifest = self.preview.manifest
        src = manifest.source
        self.name.setEnabled(True)
        self.name.setText(name)
        self.path.setText(str(self.preview.path))
        mode = "精简" if manifest.slim else "完整"
        lines = [
            f"来自 user_{src.user_id}    ·    {src.thumbnail_count} 张    ·    {mode}包"
            f"    ·    版本 {src.app_version or '未知'}    ·    {manifest.total_size() / 1048576:.1f} MB"
        ]
        tips = []
        if name != src.project_name:
            tips.append(f"提示：本地已存在名为【{src.project_name}】的项目，建议改名以防混淆")
        self.warnings = self.preview.warnings.copy()
        if src.user_id != self.target.user_id:
            self.warnings.append("跨用户导入可能影响部分编辑记录和缩略图关联，请核对导入结果。")
        for warning in self.warnings:
            if warning.startswith("提示："):
                tips.append(warning)
            else:
                lines.append(warning)
        self.summary.setText("\n".join(lines))
        self.info.setText("\n".join(tips))
        self.info.setVisible(bool(tips))
        self.start.setEnabled(True)

    def show_refs(self, data):
        self.missing, self.ancestors = data
        self.paths.clear()
        status = f"缺失 {len(self.missing)} 项"
        if self.missing:
            status = f'<b style="color: #c62828">{status}</b>'
        self.refs.setText(f"外部原图及目录 &nbsp; · &nbsp; {status}")
        for source, target in self.mappings.items():
            self.paths.addItem(f"已映射    {source}   →   {target}")
        self.paths.addItems(self.missing[:100])
        if len(self.missing) > 100:
            self.paths.addItem("仅显示前 100 项")
        if not self.missing:
            self.paths.addItem("未发现缺失的外部引用")
        self.add.setEnabled(bool(self.missing))
        self.reset.setEnabled(bool(self.mappings))

    def update_maps(self, mappings):
        manifest = self.preview.manifest

        def apply(data):
            self.mappings = mappings
            self.show_refs(data)

        self.host.submit(
            "正在检查原图路径…", lambda report: importer.plan_external_refs(manifest, mappings), apply
        )

    def clear_maps(self):
        self.update_maps({})

    def remap(self) -> None:
        roots = [directory for directory, _ in self.ancestors]
        old, ok = QInputDialog.getItem(
            self, "重新定位原图", "选择或输入原文件夹路径", roots, 0, True
        )
        old = old.strip()
        if not ok or not old:
            return
        start = Path(self.host.settings.value("remap_parent", "", type=str))
        if not start.is_absolute() or not start.is_dir():
            start = Path.cwd()
        new = QFileDialog.getExistingDirectory(self, "选择本机对应文件夹", str(start))
        if not new:
            return
        old, new = native_path(old), native_path(new)
        if Path(old) == Path(new) or not any(PathMapper.map_root(p, old, new) != p for p in self.missing):
            message(self, "映射无效", "原文件夹与缺失路径不匹配，或新旧文件夹相同。")
            return
        self.host.settings.setValue("remap_parent", str(Path(new).parent))
        self.update_maps({**self.mappings, old: new})

    def _confirm_import(self, title: str, text: str, *, final: bool = False) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        if not final:
            box.setIcon(QMessageBox.Icon.Warning)
        proceed = QPushButton("确认导入" if final else "继续导入")
        if final:
            proceed.setObjectName("confirmImport")
        box.addButton(proceed, QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() == proceed

    def prepare(self) -> None:
        if self.missing and not self._confirm_import(
            "仍有原图或目录缺失",
            f"仍有 {len(self.missing)} 项外部原图或目录未找到。\n"
            "继续导入后，部分照片可能无法打开。建议先重新定位缺失路径。",
        ):
            return
        env, account = self.host.env, self.target
        name = self.name.text().strip()
        preview, mappings = self.preview, self.mappings.copy()
        self.host.submit(
            "正在检查目标用户及项目冲突…",
            lambda report: transfer.prepare(env, account, preview, name, mappings),
            self.confirm,
        )

    def confirm(self, plan: ImportPlan) -> None:
        env, account, preview = self.host.env, self.target, self.preview
        if plan.same_name_ids and not self._confirm_import(
            "确认导入同名项目",
            f"本地已存在名为【{plan.project_name}】的项目，可能引起混淆（不会覆盖已有项目），是否确定继续导入？",
        ):
            return
        lines = [
            f"原项目名：{preview.manifest.source.project_name}",
            f"新项目名：{plan.project_name}",
            f"原项目ID：{plan.old_project_id}",
            f"新项目ID：{plan.new_project_id}",
            f"目录映射：{len(plan.root_mappings)} 项",
        ]
        warnings = self.warnings + plan.path_warnings
        if warnings:
            lines.append("")
        for warning in warnings:
            log.warning(warning)
            lines.append("提示：" + warning.removeprefix("提示："))
        if not self._confirm_import("确认导入", "\n".join(lines), final=True):
            return
        home = self.host.home

        def run(report):
            lock = QLockFile(str(home / "import.lock"))
            lock.setStaleLockTime(0)
            if not lock.tryLock(0):
                raise RuntimeError("无法取得导入锁，请检查其他窗口或目录权限。")
            try:
                return transfer.execute(env, account, preview, plan, home / "backups", report)
            finally:
                lock.unlock()

        self.host.submit("正在导入项目…", run, self.complete)

    def complete(self, result):
        message(
            self,
            "导入完成",
            f"已导入「{result.new_project_name}」，复制 {result.files_copied} 个文件。\n数据库备份目录\n{result.backup_dir}\n请启动像素蛋糕核对项目。",
        )
        self.host.reload()
