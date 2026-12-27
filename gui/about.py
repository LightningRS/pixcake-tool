import subprocess
from pathlib import Path

from pixcake_tool import __version__
from pixcake_tool.core.paths import PixCakeEnv

try:
    from ._build import COMMIT, UPDATED
except ModuleNotFoundError:
    COMMIT = UPDATED = None

HOMEPAGE = "https://github.com/LightningRS/pixcake-tool"


def _current_commit(root: Path) -> str | None:
    if not (root / ".git").exists():
        return None
    try:
        # 限定源码仓库，避免读取启动目录或上级仓库的提交。
        head = subprocess.check_output(
            ["git", "--git-dir=.git", "rev-parse", "--verify", "HEAD"],
            cwd=root,
            stderr=subprocess.DEVNULL,
            timeout=2,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return head.decode("ascii").strip()[:12]


DISPLAY_COMMIT = COMMIT or _current_commit(Path(__file__).resolve().parents[1])


def versions(env: PixCakeEnv | None) -> str:
    local = env.app_version if env else None
    suffix = f" ({DISPLAY_COMMIT[:7]})" if DISPLAY_COMMIT else ""
    return f"像素蛋糕 {local or '未知'}\n工具版本 {__version__}{suffix}"
