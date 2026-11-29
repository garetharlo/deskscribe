"""Step 18 check: the built program makes the same reports as the Python tool on the same made-up inputs.

    python tools/build_exe.py          # first
    python tools/compare_exe.py [--exe PATH]

Runs `batch` both ways and compares every Word copy: all text, every table cell and every picture (charts).
Sets (all made-up):
  problems     data/demo/problems (5 clients with known problems; `python tools/make_problem_demo.py`)
  demo-en      the full demo export (3 clients, 28,411 tickets), October 2026, hours, SLA settings, English
  demo-de      the same in German
Exit code 1 on any difference. Run dates and run folders are the only things allowed to differ.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data" / "demo"
SET = DEMO / "problems"
DEFAULT_EXE = ROOT / "out" / "exe" / "dist" / "DeskScribe" / "DeskScribe.exe"
BASE = ROOT / "out" / "exe_compare"


def docx_parts(path: Path) -> dict:
    import docx
    d = docx.Document(str(path))
    text = [p.text for p in d.paragraphs]
    tables = [[[c.text for c in row.cells] for row in t.rows] for t in d.tables]
    pics = sorted(hashlib.sha256(r.target_part.blob).hexdigest()
                  for r in d.part.rels.values() if "image" in r.reltype)
    return {"text": text, "tables": tables, "pictures": pics}


def sets() -> dict[str, list[str]]:
    if not (SET / "expected.json").exists():
        sys.exit("Stopped: no problem demo set; run python tools/make_problem_demo.py first")
    if not (DEMO / "tickets.csv").exists():
        sys.exit("Stopped: no demo export; run python tools/make_demo_data.py first")
    sla = BASE / "demo_sla"
    sla.mkdir(parents=True, exist_ok=True)
    for c in ("brisenwerk", "lindenquell", "veltora"):
        shutil.copy(DEMO / f"sla_{c}.toml", sla / f"sla_{c}.toml")
    month = json.loads((SET / "expected.json").read_text(encoding="utf-8"))["month"]
    problems = ["--tickets", str(SET / "tickets.csv"), "--month", month, "--names", str(SET / "staff_names.txt"),
                "--hours", str(SET / "hours.csv"), "--sla-dir", str(SET / "sla"), "--notes-dir", str(SET / "notes")]
    demo = ["--tickets", str(DEMO / "tickets.csv"), "--month", "2026-10", "--names", str(DEMO / "staff_names.txt"),
            "--hours", str(DEMO / "hours.csv"), "--sla-dir", str(sla)]
    return {"problems": problems, "demo-en": demo, "demo-de": demo + ["--language", "de"]}


def run_batch(cmd_head: list[str], args: list[str], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.docx"):
        old.unlink()
    r = subprocess.run(cmd_head + ["batch"] + args + ["--out", str(out)], capture_output=True, text=True, cwd=ROOT)
    if r.returncode not in (0, 1):  # 1 = some clients had problems (expected in the problem set)
        sys.exit(f"Stopped: {' '.join(cmd_head)} batch failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(DEFAULT_EXE))
    a = ap.parse_args(argv)
    exe = Path(a.exe)
    if not exe.is_file():
        sys.exit(f"Stopped: no program at {exe}; run python tools/build_exe.py first")
    problems, total = [], 0
    for name, args in sets().items():
        py_out, exe_out = BASE / name / "python", BASE / name / "program"
        run_batch([sys.executable, "-m", "servicebrief.app"], args, py_out)
        run_batch([str(exe)], args, exe_out)
        py_files = sorted(p.name for p in py_out.glob("*.docx"))
        exe_files = sorted(p.name for p in exe_out.glob("*.docx"))
        if not py_files:
            problems.append(f"{name}: the Python run made no Word copies at all")
        if py_files != exe_files:
            problems.append(f"{name}: different files: python {py_files} vs program {exe_files}")
        for f in sorted(set(py_files) & set(exe_files)):
            x, y = docx_parts(py_out / f), docx_parts(exe_out / f)
            for k in ("text", "tables", "pictures"):
                if x[k] != y[k]:
                    problems.append(f"{name}/{f}: {k} differ")
        total += len(py_files)
        print(f"{name}: {len(py_files)} Word copies (python), {len(exe_files)} (program)")
    for p in problems:
        print("  DIFFERENT:", p)
    print(f"Compared {total} Word copies: " + ("0 differences." if not problems else f"{len(problems)} differences."))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
