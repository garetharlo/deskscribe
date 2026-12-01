"""Build the Windows program (Step 18): out/exe/dist/DeskScribe/DeskScribe.exe plus a zip to hand out.

    python tools/build_exe.py
    out/exe/venv/Scripts/python.exe tools/smoke_exe.py    (then test the built program on made-up data)

Builds from a clean Python folder (out/exe/venv) holding only tools/program-requirements.txt, so nothing else
installed on this computer (for example torch, 3.9 GB) gets into the program. Uses PyInstaller (free). One folder,
not one file: it starts faster and is less often taken for a virus by Windows Defender. The program carries Python
and every library; it does NOT carry LibreOffice, so PDF copies need LibreOffice on that computer (Word copies
never do).
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out" / "exe"
VENV = OUT / "venv"
REQS = ROOT / "tools" / "program-requirements.txt"
NAME = "DeskScribe"
MAX_MB = 600  # a much bigger program means something unwanted got in: stop, never hand it out

# checks first: a wrong assumption stops before a long build
if sys.platform != "win32":
    sys.exit("Stopped: build the Windows program on Windows.")
if not (ROOT / "servicebrief" / "readers" / "maps" / "servicenow.json").is_file():
    sys.exit("Stopped: the column maps are missing.")
if not (ROOT / "docs" / "how-to-windows-program.md").is_file():
    sys.exit("Stopped: docs/how-to-windows-program.md is missing.")


def venv_python() -> Path:
    py = VENV / "Scripts" / "python.exe"
    if not py.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    subprocess.run([str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(REQS)],
                   check=True)
    return py


def build(py: Path) -> Path:
    entry = OUT / "servicebrief_entry.py"
    entry.write_text("from servicebrief.app import run\nrun()\n", encoding="utf-8")
    cmd = [
        str(py), "-m", "PyInstaller", str(entry),
        "--name", NAME, "--onedir", "--console", "--noconfirm", "--clean",
        "--distpath", str(OUT / "dist"), "--workpath", str(OUT / "build"), "--specpath", str(OUT),
        "--paths", str(ROOT),
        "--collect-submodules", "servicebrief",
        "--collect-data", "servicebrief",          # the column maps (*.json)
        "--collect-data", "pptx",                  # the empty presentation python-pptx starts from
        "--exclude-module", "pytest", "--exclude-module", "tkinter",
    ]
    subprocess.run(cmd, check=True, cwd=ROOT)
    folder = OUT / "dist" / NAME
    exe = folder / f"{NAME}.exe"
    if not exe.is_file():
        sys.exit(f"Stopped: the build finished but {exe} is not there.")
    if not list(folder.rglob("servicenow.json")):
        sys.exit("Stopped: the column maps did not get into the program.")
    size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) / 1e6
    if size > MAX_MB:
        sys.exit(f"Stopped: the program folder is {size:.0f} MB (limit {MAX_MB}); something unwanted got in.")
    shutil.copy(ROOT / "docs" / "how-to-windows-program.md", folder / "HOW TO.txt")
    shutil.copy(ROOT / "LICENSE", folder / "LICENSE.txt")  # the licence goes with every copy handed out
    return folder


def make_zip(folder: Path) -> Path:
    zpath = OUT / f"{NAME}-windows.zip"
    if zpath.exists():
        zpath.unlink()
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, Path(NAME) / p.relative_to(folder))
    return zpath


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    f = build(venv_python())
    z = make_zip(f)
    size = sum(p.stat().st_size for p in f.rglob("*") if p.is_file()) / 1e6
    print(f"Built {f / (NAME + '.exe')}  ({size:.0f} MB folder)\nZip to hand out: {z}  ({z.stat().st_size / 1e6:.0f} MB)")
