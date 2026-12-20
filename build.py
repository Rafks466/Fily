"""Build Fily.exe using PyInstaller.

Default mode is fast-boot `--onedir` -> dist/Fily/Fily.exe (recommended for
instant right-click popup startup on 8GB RAM laptops).
Pass `--onefile` to build a single portable dist/Fily.exe instead.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def ensure_icon() -> Path:
    ico = ROOT / "assets" / "fily.ico"
    if not ico.exists():
        print("Generating assets/fily.ico ...")
        subprocess.run([sys.executable, str(ROOT / "assets" / "make_icon.py")], check=True)
    return ico


def build(*, onefile: bool = False, clean: bool = True) -> int:
    ico = ensure_icon()
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--windowed",
        "--icon",
        str(ico),
        "--name",
        "Fily",
        "--add-data",
        f"{ROOT / 'assets'};assets",
        "--onefile" if onefile else "--onedir",
    ]
    if clean:
        cmd.append("--clean")

    hidden_imports = [
        "PyQt6.QtCore",
        "PyQt6.QtGui",
        "PyQt6.QtWidgets",
        "PyQt6.QtNetwork",
        "PIL",
        "PIL.Image",
        "PIL.ImageOps",
        "PIL.ImageDraw",
        "PIL.ImageFilter",
        "cv2",
        "numpy",
        "fitz",
        "pymupdf",
        "docx",
        "pdf2docx",
        "openpyxl",
        "pptx",
        "reportlab",
        "reportlab.platypus",
        "reportlab.lib.pagesizes",
        "win32com",
        "win32com.client",
        "pythoncom",
    ]
    for mod in hidden_imports:
        cmd.extend(["--hidden-import", mod])

    # Keep bundle lean by excluding unused heavy stacks if present in environment
    excludes = [
        "tkinter",
        "matplotlib",
        "scipy",
        "pandas",
        "IPython",
        "jupyter",
        "pytest",
        "onnxruntime",
        "google",
        "fastapi",
        "uvicorn",
        "flask",
        "Flask",
        "customtkinter",
        "moviepy",
        "yt_dlp",
    ]
    for exc in excludes:
        cmd.extend(["--exclude-module", exc])

    cmd.append(str(ROOT / "main.py"))

    print("Running PyInstaller build:")
    print(" ", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode == 0:
        out_exe = ROOT / "dist" / ("Fily.exe" if onefile else "Fily/Fily.exe")
        print(f"\nBuild succeeded! Executable ready at: {out_exe}")
    return res.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Fily Windows executable")
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Bundle into a single dist/Fily.exe (slower startup than default --onedir)",
    )
    parser.add_argument("--no-clean", action="store_true", help="Skip PyInstaller --clean cache wipe")
    args = parser.parse_args()
    return build(onefile=args.onefile, clean=not args.no_clean)


if __name__ == "__main__":
    raise SystemExit(main())
