#!/usr/bin/env python3
"""像素蛋糕安装信息定位：注册表 / AppData 数据根 / 工作区根 / 版本推断。

约定：
- 数据根 ``data_root``：``%APPDATA%\\PixCake-qt_pro``（可用 ``--data-root`` 覆盖）；
- 工作区根 ``workspace_root``：注册表 ``AppDataPath``（可用 ``--workspace-root`` 覆盖）；
- 账户目录：``<data_root>/db/user_<uid>``，当前使用的用户库在 ``db/personal/`` 下。
"""

import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pixcake_tool import APP_PROCESS_NAME, REGISTRY_KEY
from pixcake_tool.util.log import log
from pixcake_tool.util.version import parse_version

_LOG_DIR_RE = re.compile(r"-(\d+\.\d+\.\d+-\d+)$")
_SETUP_VER_RE = re.compile(r"(\d+\.\d+\.\d+-\d+)")


class PixCakeNotFoundError(RuntimeError):
    """未找到像素蛋糕安装信息。"""


@dataclass(frozen=True)
class AccountInfo:
    """一个账户（``user_<uid>``）的数据位置。"""

    user_id: int
    user_dir: Path  # <data_root>/db/user_<uid>
    base_db: Path  # <user_dir>/db/personal/user-base.db
    project_db_dir: Path  # <data_root>/db/user_<uid>/project_<pid> 的父目录
    workspace_user_dir: Path  # <workspace_root>/project/user_<uid>

    @property
    def name(self) -> str:
        return f"user_{self.user_id}"

    def project_data_dir(self, project_id: int) -> Path:
        """``project_<id>`` 目录（存放 project.db / craft.db）。"""
        return self.project_db_dir / f"project_{project_id}"

    def project_workspace_dir(self, project_id: int) -> Path:
        """工作区中该项目的文件目录。"""
        return self.workspace_user_dir / str(project_id)


@dataclass
class PixCakeEnv:
    """本机像素蛋糕环境。"""

    data_root: Path
    workspace_root: Path
    install_dir: Path | None = None
    setup_exe: str | None = None
    app_version: str | None = None
    accounts: list[AccountInfo] = field(default_factory=list)

    @property
    def db_dir(self) -> Path:
        return self.data_root / "db"

    def account(self, user_id: int) -> AccountInfo:
        for account in self.accounts:
            if account.user_id == user_id:
                return account
        raise KeyError(f"账户 user_{user_id} 不存在")

    def describe(self) -> str:
        return f"数据根={self.data_root} 工作区={self.workspace_root} 本机版本={self.app_version or '未知'}"


# ---------------------------------------------------------------- 注册表


def read_registry() -> dict[str, str]:
    """读取 ``HKCU\\Software\\PixCake-qt_pro``，非 Windows 或读取失败返回空字典。"""
    if os.name != "nt":
        return {}
    try:
        import winreg
    except ImportError:  # pragma: no cover - 仅非 Windows
        return {}
    result: dict[str, str] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY) as key:
            index = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                if isinstance(value, str):
                    result[name] = value
    except FileNotFoundError:
        return {}
    except OSError as exc:  # pragma: no cover - 权限等异常
        log.warning(f"读取注册表 {REGISTRY_KEY} 失败: {exc}")
        return {}
    return result


def default_data_root() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata and sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PixCake-qt_pro"
    if not appdata:
        raise PixCakeNotFoundError("环境变量 APPDATA 不存在，无法定位像素蛋糕数据目录")
    return Path(appdata) / "PixCake-qt_pro"


# ---------------------------------------------------------------- 版本推断


def version_from_logs(workspace_root: Path) -> str | None:
    """从 ``<workspace>/logs/<yy_mm_dd-hh_mm_ss>-<version>/`` 目录名推断应用版本。

    取**数值最大**的版本号（不是目录名排最后的那个）：旧版日志目录会一直留着，
    按字符串排序会把 ``10.1.0-343`` 排在 ``10.2.5-23`` 之后，从而误判本机版本。
    """
    log_root = workspace_root / "logs"
    if not log_root.is_dir():
        return None
    candidates: list[tuple[tuple[int, ...], str]] = []
    try:
        entries = list(log_root.iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.is_dir():
            continue
        match = _LOG_DIR_RE.search(entry.name)
        if not match:
            continue
        version = parse_version(match.group(1))
        if version is None:
            continue
        candidates.append(((version.major, version.minor, version.patch, version.build), match.group(1)))
    if not candidates:
        return None
    candidates.sort()
    return candidates[-1][1]


def detect_app_version(
    registry: dict[str, str], workspace_root: Path | None, data_root: Path | None = None
) -> str | None:
    """按可靠度推断本机应用版本：最新日志目录 → 注册表 SetupExeFile → base.db.dictionary。

    注册表 ``SetupExeFile`` 只记录**装过的安装包名**，应用原地升级后不会更新，
    因此日志目录（应用每次启动真的写出来的版本）比它更可信。
    """
    if workspace_root is not None:
        version = version_from_logs(workspace_root)
        if version:
            return version
    setup = registry.get("SetupExeFile") or ""
    match = _SETUP_VER_RE.search(setup)
    if match:
        return match.group(1)
    if data_root is not None:
        version = version_from_base_db(data_root / "base.db")
        if version:
            return version
    return None


def version_from_base_db(base_db: Path) -> str | None:
    """从遗留 ``base.db`` 的 ``dictionary.versionGuideData`` 读取版本（只读、失败静默）。"""
    import json
    import sqlite3

    if not base_db.is_file():
        return None
    try:
        from pixcake_tool.core.db import open_readonly

        conn = open_readonly(base_db)
    except Exception:
        return None
    try:
        row = conn.execute("SELECT value FROM dictionary WHERE key = 'versionGuideData'").fetchone()
        if not row or not row[0]:
            return None
        data = json.loads(row[0]) if isinstance(row[0], str) else row[0]
        version = data.get("version") if isinstance(data, dict) else None
        return version or None
    except (sqlite3.Error, ValueError):
        return None
    finally:
        conn.close()


# ---------------------------------------------------------------- 账户扫描


def scan_accounts(data_root: Path, workspace_root: Path) -> list[AccountInfo]:
    """扫描 ``<data_root>/db/user_<uid>/db/personal/user-base.db``，返回账户列表。"""
    accounts: list[AccountInfo] = []
    db_dir = data_root / "db"
    if not db_dir.is_dir():
        return accounts
    for user_dir in sorted(db_dir.iterdir()):
        if not user_dir.is_dir() or not user_dir.name.startswith("user_"):
            continue
        suffix = user_dir.name[len("user_") :]
        if not suffix.isdigit():
            continue
        base_db = user_dir / "db" / "personal" / "user-base.db"
        if not base_db.is_file():
            log.debug(f"跳过账户 {user_dir.name}: 缺少 {base_db}")
            continue
        accounts.append(
            AccountInfo(
                user_id=int(suffix),
                user_dir=user_dir,
                base_db=base_db,
                project_db_dir=user_dir,
                workspace_user_dir=workspace_root / "project" / user_dir.name,
            )
        )
    return accounts


def load_env(
    data_root: str | Path | None = None,
    workspace_root: str | Path | None = None,
) -> PixCakeEnv:
    """定位本机环境（只读，不创建任何目录）。"""
    registry = read_registry()
    resolved_data_root = Path(data_root) if data_root else default_data_root()
    if not resolved_data_root.is_dir():
        raise PixCakeNotFoundError(f"像素蛋糕数据目录不存在: {resolved_data_root}")

    raw_workspace = workspace_root or registry.get("AppDataPath")
    if raw_workspace:
        resolved_workspace = Path(raw_workspace)
    else:
        log.warning("未从注册表读取到 AppDataPath，尝试使用默认工作区路径")
        resolved_workspace = resolved_data_root.parent / ".PixCake-qt_pro Workspace"
        if not resolved_workspace.is_dir() and (resolved_data_root / "project").is_dir():
            resolved_workspace = resolved_data_root
            log.info("使用包含 project 子目录的数据根作为工作区")
    if not resolved_workspace.is_dir():
        log.warning(f"工作区目录不存在: {resolved_workspace}")

    install_dir = Path(registry[""]) if registry.get("") else None
    env = PixCakeEnv(
        data_root=resolved_data_root,
        workspace_root=resolved_workspace,
        install_dir=install_dir,
        setup_exe=registry.get("SetupExeFile"),
        app_version=detect_app_version(registry, resolved_workspace, resolved_data_root),
    )
    env.accounts = scan_accounts(env.data_root, env.workspace_root)
    return env


# ---------------------------------------------------------------- 运行状态


def is_app_running(process_name: str = APP_PROCESS_NAME) -> bool:
    """写入前按平台检查进程，检查失败时停止导入。"""
    if sys.platform == "darwin":
        try:
            output = subprocess.run(
                ["/bin/ps", "-ax", "-o", "comm="], capture_output=True, text=True, timeout=15, check=True
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"无法检查像素蛋糕运行状态: {exc}") from exc
        names = {Path(process_name).stem.casefold(), "pixcake-qt_pro", "像素蛋糕"}
        return any(Path(line.strip()).name.casefold() in names for line in output.splitlines())
    if os.name != "nt":
        return False
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {process_name}", "/NH"],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=15,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"无法检查像素蛋糕运行状态: {exc}") from exc
    return process_name.lower() in (completed.stdout or "").lower()
