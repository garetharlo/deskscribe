"""Build both report copies for every demo client-month and count leak-check stops. Made-up data only.

    python tools/build_demo_reports.py [--business | --monthly] [--commentary none|rules] [--language en|de|es]
        [--branding]

Uses data/demo (tickets, hours, staff names, the notes for Brisenwerk 2026-10) and the demo SLA settings
(data/demo/sla_<client>.toml; with --business the business-hours variant on tickets with the SLA columns blanked,
so every flag is worked out). Writes to out/demo_reports/. Every failure is listed; nothing is skipped quietly.
--branding: each client's branding file from data/demo/branding (python tools/make_demo_branding.py writes them);
reports go to a folder with "_branding" in its name.
--language de|es: the whole report in German or Spanish. Each such copy is also read back and checked: no English
text of the report left in it (a missed translation), and no sharp s (Swiss style writes "ss"); each is a failure.
Commentary: the fixed rules (default) or none. The cloud and local models are not offered here: 39 calls would use
the API credit or tie up the local model; try them on one report with python -m servicebrief.report.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from servicebrief import commentary, figures, leakcheck, report, wording  # noqa: E402
from tools.make_demo_sla import SHORT  # noqa: E402

DEMO = ROOT / "data" / "demo"


def english_left(docx_path, lang: str) -> list[str]:
    """English report texts still in a non-English copy, and any sharp s. Only texts of two words or more whose
    German differs are looked for (single words like "Status" or "Ticket" are German too)."""
    from docx import Document
    if lang == "en":
        return []
    d = Document(str(docx_path))
    parts = [p.text for p in d.paragraphs]
    parts += [c.text for t in d.tables for r in t.rows for c in r.cells]
    parts += [p.text for p in d.sections[0].footer.paragraphs]
    text = "\n".join(parts)
    found = []
    for en in wording.english_texts():
        if " " not in en.strip():
            continue
        for piece in en.split("{"):
            piece = piece.split("}")[-1].strip(" .,:;()")
            if len(piece.split()) >= 2 and piece != wording.tr(en, lang) and piece in text:
                found.append(piece)
    if "ß" in text:
        found.append("ß")
    return sorted(set(found))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--business", action="store_true")
    ap.add_argument("--monthly", action="store_true",
                    help="each month from its own month-end export (data/demo/monthly) plus the month history "
                         "(out/demo_history, started empty), as a customer would run it")
    ap.add_argument("--branding", action="store_true",
                    help="use the demo branding files (data/demo/branding, from tools/make_demo_branding.py)")
    ap.add_argument("--commentary", choices=("none", "rules"), default="rules")
    ap.add_argument("--language", choices=commentary.LANGUAGES, default="en")
    a = ap.parse_args(argv)
    if a.business and a.monthly:
        sys.exit("Stopped: use --business or --monthly, not both")
    tickets = DEMO / "tickets.csv"
    if a.business:
        tickets = ROOT / "out" / "sla_check" / "tickets_no_sla_flags.csv"
    needed = [tickets, DEMO / "hours.csv", DEMO / "staff_names.txt"]
    needed += [DEMO / f"sla_{s}{'_business' if a.business else ''}.toml" for s in SHORT.values()]
    missing = [str(p) for p in needed if not p.exists()]
    if missing:
        sys.exit("Stopped: missing " + ", ".join(missing))
    if a.branding:
        needed += [DEMO / "branding" / f"{s}.toml" for s in SHORT.values()]
        missing = [str(p) for p in needed if not p.exists()]
        if missing:
            sys.exit("Stopped: missing " + ", ".join(missing) + " (run python tools/make_demo_branding.py)")
    names = leakcheck.read_names(DEMO / "staff_names.txt")
    _, rows = figures.load(tickets)
    months = sorted({r["opened_at"][:7] for r in rows})
    out = ROOT / "out" / ("demo_reports_business" if a.business else "demo_reports_monthly" if a.monthly
                          else "demo_reports")
    if a.branding:
        out = out.with_name(out.name + "_branding")
    if (a.commentary, a.language) != ("rules", "en"):
        out = out.with_name(f"{out.name}_{a.commentary}_{a.language}")
    history_dir = None
    if a.monthly:
        history_dir = ROOT / "out" / "demo_history"
        if history_dir.exists():
            shutil.rmtree(history_dir)  # our own scratch output: the run starts from an empty history
        missing = [m for m in months if not (DEMO / "monthly" / f"tickets_{m}.csv").exists()]
        if missing:
            sys.exit("Stopped: no month-end export for " + ", ".join(missing)
                     + " (run python tools/make_monthly_exports.py)")
    failures, done, t0 = [], 0, time.time()
    for client, short in SHORT.items():
        sla = DEMO / f"sla_{short}{'_business' if a.business else ''}.toml"
        for m in months:
            notes = DEMO / f"notes_{short}_{m}.txt"
            if a.language == "es":
                notes = DEMO / "no_spanish_notes"  # the demo notes are English and German only
            elif a.language == "de" and (DEMO / "notes_de" / f"notes_{short}_{m}_de.txt").exists():
                notes = DEMO / "notes_de" / f"notes_{short}_{m}_de.txt"  # German headings and text
            try:
                report.build_copies(DEMO / "monthly" / f"tickets_{m}.csv" if a.monthly else tickets, client, m,
                                    out / f"{short}_{m}.docx", names, hours_csv=DEMO / "hours.csv",
                                    sla_settings=sla, notes_path=notes if notes.exists() else None,
                                    history_dir=history_dir,
                                    branding=DEMO / "branding" / f"{short}.toml" if a.branding else None,
                                    commentator=commentary.Commentator(a.commentary, a.language, log=lambda _: None))
                for copy in report.COPIES:
                    left = english_left(out / f"{short}_{m}_{copy}.docx", a.language)
                    if left:
                        failures.append(f"{client} {m} {copy}: English left in a {a.language} copy: {left[:5]}")
                done += 1
            except Exception as e:  # list every failure, never skip quietly
                failures.append(f"{client} {m}: {type(e).__name__}: {str(e).splitlines()[0]}")
    print(f"{done} of {len(SHORT) * len(months)} client-months built (both copies) in {time.time() - t0:.0f} s; "
          f"{len(failures)} failure(s)")
    for f in failures:
        print("  " + f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
