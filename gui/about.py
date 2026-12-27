from pixcake_tool import __version__

try:
    from ._build import COMMIT, UPDATED
except ModuleNotFoundError:
    COMMIT = UPDATED = None

HOMEPAGE = "https://github.com/LightningRS/pixcake-tool"


def versions(env):
    local = env.app_version if env else None
    return f"像素蛋糕    {local or '未知'}\n工具版本    {__version__}"
