"""Run the many-clients report on the problem demo set and compare each client's result with expected.json.

    python tools/make_problem_demo.py     # once: builds data/demo/problems (made-up)
    python tools/check_batch.py [--language de|es]

Every client must come out as expected; any difference is listed and the exit code is 1.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from servicebrief import batch  # noqa: E402

SET = ROOT / "data" / "demo" / "problems"


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--language", choices=("en", "de", "es"), default="en",
                    help="report and summary sheet language (de: out/batch_check_de, es: out/batch_check_es)")
    a = ap.parse_args(argv)
    if not (SET / "expected.json").exists():
        sys.exit("Stopped: no problem demo set; run python tools/make_problem_demo.py first")
    expected = json.loads((SET / "expected.json").read_text(encoding="utf-8"))
    out = ROOT / "out" / ("batch_check" if a.language == "en" else f"batch_check_{a.language}")
    rows, sheet = batch.run(SET / "tickets.csv", expected["month"], SET / "staff_names.txt", out,
                            hours=SET / "hours.csv", sla_dir=SET / "sla", notes_dir=SET / "notes", log=lambda _: None,
                            language=a.language)
    got = {r.client: ("ready" if r.status in (batch.READY, batch.WARN) else r.problem or r.status) for r in rows}
    wrong = [f"{c}: expected {e!r}, got {got.get(c)!r}" for c, e in expected["clients"].items() if got.get(c) != e]
    wrong += [f"{c}: not expected on the sheet ({g})" for c, g in got.items() if c not in expected["clients"]]
    for r in rows:
        if r.status in (batch.READY, batch.WARN) and not (sheet.parent / r.internal_copy).exists():
            wrong.append(f"{r.client}: marked ready but {r.internal_copy} is missing")
        if r.status == batch.PROBLEM and list(sheet.parent.glob(f"{batch.history.slug(r.client)}_*.docx")):
            wrong.append(f"{r.client}: has a problem but a report file was left behind")
    print(f"{len(expected['clients'])} clients checked, {len(wrong)} difference(s). Sheet: {sheet}")
    for w in wrong:
        print("  " + w)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
