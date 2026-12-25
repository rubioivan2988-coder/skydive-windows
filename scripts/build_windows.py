"""Build SkyDive-Windows-x64.exe (onefile) and SkyDive-Windows-Portable-x64.zip (onedir) with PyInstaller."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"

EXCLUDED_MODULES = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtSql",
    "PySide6.QtSvg",
    "PySide6.QtTest",
    "tkinter",
    "matplotlib",
    "scipy",
]

HIDDEN_IMPORTS = [
    "mss.windows",
    "edge_tts",
    "sounddevice",
    "httpx",
]


def _common_args(name: str, onefile: bool) -> list[str]:
    sep = ";" if sys.platform == "win32" else ":"
    ico = ROOT / "assets" / "skydive.ico"
    png = ROOT / "assets" / "skydive.png"
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noconsole",
        "--name",
        name,
        "--onefile" if onefile else "--onedir",
        "--add-data",
        f"{ico}{sep}assets",
        "--add-data",
        f"{png}{sep}assets",
    ]
    if ico.exists():
        args.extend(["--icon", str(ico)])
    for mod in EXCLUDED_MODULES:
        args.extend(["--exclude-module", mod])
    for mod in HIDDEN_IMPORTS:
        args.extend(["--hidden-import", mod])
    args.append(str(ROOT / "skydive" / "__main__.py"))
    return args


def build() -> None:
    # Ensure icons exist
    subprocess.run([sys.executable, "-m", "assets.icon"], cwd=ROOT, check=True)

    if BUILD.exists():
        shutil.rmtree(BUILD)
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True, exist_ok=True)

    print("==> Building single-file executable: SkyDive-Windows-x64.exe")
    subprocess.run(_common_args("SkyDive-Windows-x64", onefile=True), cwd=ROOT, check=True)

    print("==> Building portable folder bundle: SkyDive-Windows-Portable-x64")
    subprocess.run(_common_args("SkyDive-Windows-Portable-x64", onefile=False), cwd=ROOT, check=True)

    portable_dir = DIST / "SkyDive-Windows-Portable-x64"
    readme = ROOT / "README.md"
    if readme.exists():
        shutil.copy2(readme, portable_dir / "README.md")

    zip_path = DIST / "SkyDive-Windows-Portable-x64.zip"
    print(f"==> Packing {zip_path}")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in portable_dir.rglob("*"):
            if file_path.is_file():
                arcname = Path("SkyDive-Windows-Portable-x64") / file_path.relative_to(portable_dir)
                zf.write(file_path, arcname)

    print("==> Build completed:")
    for item in sorted(DIST.iterdir()):
        if item.is_file():
            mb = item.stat().st_size / (1024 * 1024)
            print(f"    {item.name} ({mb:.1f} MB)")


if __name__ == "__main__":
    build()
