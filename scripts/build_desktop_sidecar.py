"""Build the bundled Workbench sidecar as a PyInstaller one-directory app."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
SIDE_CAR_NAME = "spec-workbench-server"


def pyinstaller_command(
    *, python: Path = Path(sys.executable), distpath: Path | None = None
) -> list[str]:
    dist = distpath or DESKTOP / "src-tauri" / "sidecar"
    return [
        str(python),
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        SIDE_CAR_NAME,
        "--distpath",
        str(dist),
        "--workpath",
        str(DESKTOP / "build" / "pyinstaller"),
        "--specpath",
        str(DESKTOP / "build"),
        "--paths",
        str(ROOT / "src"),
        "--add-data",
        f"{ROOT / 'web' / 'dist'}:spec_workbench/_web_dist",
        str(DESKTOP / "sidecar_entry.py"),
    ]


def build(*, skip_web: bool = False, python: Path = Path(sys.executable)) -> Path:
    if not skip_web:
        subprocess.run(
            ["npm", "--prefix", str(ROOT / "web"), "run", "build"],
            cwd=ROOT,
            check=True,
        )
    if not (ROOT / "web" / "dist" / "index.html").is_file():
        raise RuntimeError("web/dist is missing; build the web workbench first")
    shutil.rmtree(DESKTOP / "src-tauri" / "sidecar" / SIDE_CAR_NAME, ignore_errors=True)
    subprocess.run(pyinstaller_command(python=python), cwd=ROOT, check=True)
    executable = DESKTOP / "src-tauri" / "sidecar" / SIDE_CAR_NAME / SIDE_CAR_NAME
    if not executable.is_file():
        executable = executable.with_suffix(".exe")
    if not executable.is_file():
        raise RuntimeError(f"PyInstaller did not create {executable}")
    return executable


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-web", action="store_true")
    args = parser.parse_args()
    print(build(skip_web=args.skip_web))


if __name__ == "__main__":
    main()
