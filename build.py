"""将已提交的应用代码打包为 .pyz，运行时复用 Python 环境中的依赖。"""

import io
import subprocess
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def build():
    revision = git("rev-parse", "HEAD").decode().strip()
    date = git("show", "-s", "--format=%cs", revision).decode().strip()
    snapshot = git("archive", "--format=zip", revision, "gui", "pixcake_tool", "LICENSE", "pyproject.toml")
    with zipfile.ZipFile(io.BytesIO(snapshot)) as source:
        version = tomllib.loads(source.read("pyproject.toml").decode())["project"]["version"]
        target = ROOT / "dist" / f"pixcake-tool-gui-{version}.pyz"
        target.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as app:
            for name in source.namelist():
                if name.endswith(".py") or name == "LICENSE":
                    app.writestr("gui/LICENSE" if name == "LICENSE" else name, source.read(name))
            app.writestr("gui/_build.py", f"UPDATED = {date!r}\nCOMMIT = {revision[:12]!r}\n")
            app.writestr("__main__.py", "from gui.__main__ import main\nraise SystemExit(main())\n")
    print(f"{target}  {revision[:12]}  {date}")
    return target


if __name__ == "__main__":
    build()
