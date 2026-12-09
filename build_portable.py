"""
Build portable Windows x64 package (.exe + sdk + ui + clean zero-data .zip)
for MinShopee Live Studio Client into F:\\Project\\MinShopee\\Release_Packages.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
RELEASE_ROOT = PROJECT_DIR.parent / "Release_Packages"
WORK_DIR = PROJECT_DIR.parent / "_pyinstaller_live_client_work"
APP_NAME = "MinShopee_Live_Client"
OUT_FOLDER = RELEASE_ROOT / f"{APP_NAME}_v1.0"
ZIP_PATH = RELEASE_ROOT / f"{APP_NAME}_v1.0_win_x64.zip"


def main() -> None:
    RELEASE_ROOT.mkdir(parents=True, exist_ok=True)
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR, ignore_errors=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    temp_dist = WORK_DIR / "dist"
    tmp_os_dir = WORK_DIR / "tmp"
    tmp_os_dir.mkdir(parents=True, exist_ok=True)

    icon_path = PROJECT_DIR / "assets" / "app.ico"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--noupx",
        "--name",
        APP_NAME,
        "--workpath",
        str(WORK_DIR / "build"),
        "--specpath",
        str(WORK_DIR),
        "--distpath",
        str(temp_dist),
        "--paths",
        str(PROJECT_DIR / "sdk"),
    ]
    for excluded in (
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "qtpy",
        "wx",
        "gtk",
        "gi",
        "tkinter",
        "playwright",
        "PIL",
        "numpy",
        "pandas",
        "matplotlib",
        "scipy",
        "cv2",
        "torch",
    ):
        cmd.extend(["--exclude-module", excluded])
    if icon_path.is_file():
        cmd.extend(["--icon", str(icon_path)])

    cmd.append(str(PROJECT_DIR / "app.py"))

    env = os.environ.copy()
    env["TEMP"] = str(tmp_os_dir)
    env["TMP"] = str(tmp_os_dir)

    print("Building MinShopee_Live_Client.exe via PyInstaller...")
    subprocess.run(cmd, cwd=str(PROJECT_DIR), env=env, check=True)

    built_dir = temp_dist / APP_NAME
    if OUT_FOLDER.exists():
        shutil.rmtree(OUT_FOLDER)
    shutil.copytree(built_dir, OUT_FOLDER)

    # Copy visible sdk/, ui/, assets/, and README.md to portable root
    shutil.copytree(PROJECT_DIR / "sdk", OUT_FOLDER / "sdk", dirs_exist_ok=True)
    shutil.copytree(PROJECT_DIR / "ui", OUT_FOLDER / "ui", dirs_exist_ok=True)
    if (PROJECT_DIR / "assets").is_dir():
        shutil.copytree(PROJECT_DIR / "assets", OUT_FOLDER / "assets", dirs_exist_ok=True)
    if (PROJECT_DIR / "README.md").is_file():
        shutil.copy2(PROJECT_DIR / "README.md", OUT_FOLDER / "README.md")

    # Guarantee zero user data / config inside portable package
    data_dir = OUT_FOLDER / "live_client_data"
    if data_dir.exists():
        shutil.rmtree(data_dir, ignore_errors=True)

    if ZIP_PATH.exists():
        ZIP_PATH.unlink()

    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(OUT_FOLDER.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(OUT_FOLDER)
                assert "live_client_data" not in rel.parts, f"Unexpected user data in release: {rel}"
                zf.write(file_path, arcname=str(Path(OUT_FOLDER.name) / rel))

    shutil.rmtree(WORK_DIR, ignore_errors=True)
    size_mb = ZIP_PATH.stat().st_size / (1024 * 1024)
    print(f"PORTABLE_DIR={OUT_FOLDER}")
    print(f"PORTABLE_ZIP={ZIP_PATH} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
