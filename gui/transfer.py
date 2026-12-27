"""GUI 导入流程中不依赖 Qt 的检查和执行步骤。"""

from dataclasses import dataclass
from pathlib import Path

from pixcake_tool.core import importer, paths
from pixcake_tool.core.models import ImportPlan, Manifest
from pixcake_tool.util.log import log


@dataclass
class Preview:
    path: Path
    manifest: Manifest
    warnings: list[str]
    stamp: tuple[int, int]

    def check(self):
        if signature(self.path) != self.stamp:
            raise ValueError("项目包已更改，请重新选择文件。")


def signature(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def inspect_package(env, path):
    stamp = signature(path)
    manifest, warnings = importer.prepare_package(env, path)
    preview = Preview(path, manifest, warnings, stamp)
    preview.check()
    return preview


def check_target(env: paths.PixCakeEnv, account: paths.AccountInfo | None, name: str) -> None:
    if not account or not env.workspace_root.is_dir():
        raise ValueError("请在设置中检查数据目录和工作区。")
    if paths.is_app_running():
        raise ValueError("导入会写入数据库，请先完全退出像素蛋糕。")
    if not name:
        raise ValueError("请输入项目名称。")


def prepare(env, account, preview, name, mappings):
    preview.check()
    check_target(env, account, name)
    return importer.build_plan(env, account, preview.path, preview.manifest, name, mappings)


def execute(env, account, preview, plan: ImportPlan, backup_root, report):
    preview.check()
    check_target(env, account, plan.project_name)
    if (
        account.user_id != plan.target_user_id
        or importer.project_id_exists(account, plan.new_project_id)
        or importer.active_project_ids_by_name(account, plan.project_name) != plan.same_name_ids
    ):
        raise ValueError("目标用户或项目列表有变化，请重新检查导入计划。")
    log.info("确认导入 {} 到 {}", plan.project_name, account.name)
    result = importer.import_package(env, account, plan, progress=report, backup_root=backup_root)
    log.info("已导入 {}，数据库改写 {}", result.new_project_id, result.rewrite_summary)
    return result
