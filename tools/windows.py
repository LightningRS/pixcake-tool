"""Windows 便携目录，按白名单复制 CPython、Qt Widgets 和必要的插件。"""

import importlib.util
import io
import shutil
import sys
import zipfile
from importlib.metadata import distribution
from pathlib import Path

RUNTIME_PACKAGES = (
    "loguru",
    "pydantic",
    "pydantic-core",
    "typing-inspection",
    "annotated-types",
    "typing-extensions",
    "PySide6-Essentials",
    "shiboken6",
)
WINDOWS_PACKAGES = ("colorama", "win32-setctime")
QT_MODULES = ("Core", "Gui", "Widgets")
PLUGINS = (
    "platforms/qwindows.dll",
    "platforms/qoffscreen.dll",
    "imageformats/qjpeg.dll",
    "imageformats/qico.dll",
    "imageformats/qgif.dll",
    "imageformats/qwebp.dll",
    "imageformats/qtiff.dll",
)


def copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def python_runtime(runtime: Path) -> None:
    base = Path(sys.base_prefix)
    name = f"python{sys.version_info.major}{sys.version_info.minor}"
    for file in ("pythonw.exe", "python3.dll", f"{name}.dll"):
        copy_file(base / file, runtime / file)
    # _pth 隔离用户 site-packages、PYTHONPATH 和当前工作目录。
    (runtime / f"{name}._pth").write_text(f"{name}.zip\n.\napp\n", encoding="ascii")
    skip = {
        "site-packages",
        "__pycache__",
        "test",
        "tests",
        "ensurepip",
        "idlelib",
        "venv",
        "tkinter",
        "turtledemo",
        "lib2to3",
    }
    with zipfile.ZipFile(runtime / f"{name}.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as library:
        for folder, dirs, files in (base / "Lib").walk():
            dirs[:] = sorted(set(dirs) - skip)
            for filename in sorted(files):
                path = folder / filename
                if path.suffix == ".py":
                    library.write(path, path.relative_to(base / "Lib").as_posix())
    for ext in (base / "DLLs").glob("*.pyd"):
        if not ext.name.startswith(("_test", "_tkinter", "xxlimited", "_ctypes_test")):
            copy_file(ext, runtime / ext.name)
    # python.org、uv 独立发行版和 Conda 的 DLL 布局不同。
    for folder in (base, base / "DLLs", base / "Library/bin"):
        for pattern in (
            "vcruntime*.dll",
            "msvcp140*.dll",
            "libcrypto-*.dll",
            "libssl-*.dll",
            "libffi*.dll",
            "ffi*.dll",
            "sqlite3.dll",
            "liblzma.dll",
            "libbz2.dll",
            "zlib.dll",
            "*expat.dll",
        ):
            for dll in folder.glob(pattern):
                copy_file(dll, runtime / dll.name)


def packages(runtime: Path) -> None:
    for name in (*RUNTIME_PACKAGES, *WINDOWS_PACKAGES):
        dist = distribution(name)
        for entry in dist.files or ():
            rel = Path(entry)
            if ".." in rel.parts or rel.is_absolute() or "tests" in rel.parts:
                continue
            if rel.parts[0] == "PySide6":
                if rel.name not in {f"Qt{m}.pyd" for m in QT_MODULES} and not (
                    len(rel.parts) == 2 and rel.suffix == ".py"
                ):
                    continue
            elif rel.suffix not in {".py", ".pyd"}:
                continue
            copy_file(Path(entry.locate()), runtime / rel)
    qt = Path(distribution("PySide6-Essentials").locate_file("PySide6"))
    for dll in [*(f"Qt6{m}.dll" for m in QT_MODULES), "pyside6.abi3.dll", *("plugins/" + p for p in PLUGINS)]:
        copy_file(qt / dll, runtime / "PySide6" / dll)
    for pattern in ("msvcp140*.dll", "vcruntime140*.dll", "concrt140.dll"):
        for dll in qt.glob(pattern):
            copy_file(dll, runtime / dll.name)
    for dll in qt.parent.glob("shiboken6/shiboken6*.dll"):
        copy_file(dll, runtime / "shiboken6" / dll.name)


def launcher(root: Path, arch: str) -> Path:
    # distlib 的窗口启动器按自身位置寻找解释器，移动目录后仍可直接双击。
    spec = importlib.util.find_spec("distlib")
    folder = (
        Path(spec.origin).parent
        if spec and spec.origin
        else Path(sys.base_prefix) / "Lib/site-packages/pip/_vendor/distlib"
    )
    stub = folder / ("w64-arm.exe" if arch == "arm64" else "w64.exe")
    if not stub.is_file():
        raise RuntimeError("请在构建环境安装 distlib==0.4.0")
    executable = root / "PixCakeTool.exe"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("__main__.py", "from gui.__main__ import main\nraise SystemExit(main())\n")
    executable.write_bytes(stub.read_bytes() + b"#!<launcher_dir>\\runtime\\pythonw.exe\n" + data.getvalue())
    if (folder / "LICENSE.txt").is_file():
        copy_file(folder / "LICENSE.txt", root / "licenses/distlib.txt")
    return executable


def bundle(root: Path, app: Path, arch: str) -> Path:
    runtime = root / "runtime"
    python_runtime(runtime)
    packages(runtime)
    shutil.copytree(app, runtime / "app")
    return launcher(root, arch)
