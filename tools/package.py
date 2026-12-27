"""从同一 Git 快照生成本机可执行包，并在解压后离线启动自检。"""

import argparse
import importlib.util
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from importlib.metadata import distribution
from pathlib import Path

from pydantic import BaseModel

import build
from tools import windows

MAX_MIB = 85


class Target(BaseModel):
    system: str
    arch: str
    version: str
    commit: str
    date: str

    @property
    def name(self) -> str:
        return f"pixcake-tool-gui-{self.version}-{self.system}-{self.arch}"

    @classmethod
    def current(cls, version: str) -> "Target":
        system = {"win32": "windows", "darwin": "macos"}.get(sys.platform)
        machine = platform.machine().lower()
        arch = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
        if not system or not arch or sys.maxsize <= 2**32:
            raise RuntimeError("请在目标架构的 Windows 或 macOS 上使用原生 64 位 Python")
        return cls(
            system=system,
            arch=arch,
            version=version,
            commit=build.git("rev-parse", "HEAD").decode().strip()[:12],
            date=build.git("show", "-s", "--format=%cs", "HEAD").decode().strip(),
        )


def notices(root: Path, system: str) -> None:
    dest = root / "licenses"
    dest.mkdir(exist_ok=True)
    names = list(windows.RUNTIME_PACKAGES)
    if system == "windows":
        names.extend(windows.WINDOWS_PACKAGES)
        if importlib.util.find_spec("distlib"):
            names.append("distlib")
    versions = [f"Python {platform.python_version()}"]
    for name in names:
        dist = distribution(name)
        versions.append(f"{name} {dist.version}")
        for entry in dist.files or ():
            if entry.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
                windows.copy_file(Path(entry.locate()), dest / name / entry.name)
    for folder in (Path(sys.base_prefix), Path(os.__file__).parent):
        for license_path in folder.glob("LICENSE*"):
            if license_path.is_file():
                windows.copy_file(license_path, dest / "Python.txt")
                break
    (dest / "DEPENDENCIES.txt").write_text("\n".join(versions) + "\n", encoding="utf8")
    for path in (build.ROOT / "tools" / "licenses").glob("*.txt"):
        windows.copy_file(path, dest / path.name)


def mac_bundle(root: Path, app: Path, arch: str) -> Path:
    work = app.parent
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--windowed",
        "--onedir",
        "--noupx",
        "--name",
        "PixCakeTool",
        "--target-architecture",
        arch,
        "--osx-bundle-identifier",
        "site.ldby.pixcake-tool",
        "--distpath",
        str(work / "dist"),
        "--workpath",
        str(work / "work"),
        "--specpath",
        str(work),
        "--paths",
        str(app),
        "--add-data",
        f"{app / 'gui' / 'LICENSE'}:gui",
    ]
    for module in (
        "tkinter",
        "unittest",
        "pytest",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtWebEngineCore",
        "PySide6.QtPdf",
    ):
        command.extend(["--exclude-module", module])
    subprocess.run([*command, str(app / "__main__.py")], cwd=work, check=True)
    bundle = root / "PixCakeTool.app"
    (work / "dist" / bundle.name).rename(bundle)
    return bundle / "Contents/MacOS/PixCakeTool"


def smoke(exe: Path, target: Target, work: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "QT_", "QML", "VIRTUAL_ENV"))}
    env["QT_QPA_PLATFORM"] = "offscreen"
    if target.system == "windows":
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    home = work / "check"
    subprocess.run([str(exe), "--smoke-test", str(home)], cwd=work, env=env, check=True, timeout=60)
    if (home / "ok").read_text(encoding="utf8") != f"{target.version} {target.commit} {target.date}":
        raise RuntimeError("程序返回的构建信息不匹配")


def archive(root: Path, exe: Path, target: Target, work: Path) -> Path:
    output = work / f"{target.name}.zip"
    extracted = work / "解压 测试"
    extracted.mkdir()
    if target.system == "macos":
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(root), str(output)], check=True)
        subprocess.run(["ditto", "-x", "-k", str(output), str(extracted)], check=True)
    else:
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for file in sorted(root.rglob("*")):
                if file.is_file():
                    z.write(file, file.relative_to(root.parent).as_posix())
        with zipfile.ZipFile(output) as z:
            z.extractall(extracted)
    size = output.stat().st_size / 2**20
    total = sum(p.stat().st_size for p in root.rglob("*") if p.is_file() and not p.is_symlink()) / 2**20
    print(f"{output.name}  ZIP {size:.2f} MiB / unpacked {total:.2f} MiB", flush=True)
    if size > MAX_MIB:
        raise RuntimeError(f"压缩包超过 {MAX_MIB} MiB，检查新增依赖")
    smoke(extracted / exe.relative_to(root.parent), target, work)
    final = build.ROOT / "dist" / output.name
    output.replace(final)
    return final


def package(expected: str | None = None) -> Path:
    pyz = build.build()
    target = Target.current(pyz.stem.removeprefix("pixcake-tool-gui-"))
    if expected and expected != f"{target.system}-{target.arch}":
        raise RuntimeError(f"解释器架构与预期 {expected} 不符")
    with tempfile.TemporaryDirectory(dir=pyz.parent) as tmp:
        work = Path(tmp)
        root = work / target.name
        root.mkdir()
        app = work / "app"
        with zipfile.ZipFile(pyz) as z:
            z.extractall(app)
        shutil.copyfile(app / "gui/LICENSE", root / "LICENSE")
        notices(root, target.system)
        builder = windows.bundle if target.system == "windows" else mac_bundle
        exe = builder(root, app, target.arch)
        return archive(root, exe, target, work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--expect")
    print(package(parser.parse_args().expect))
