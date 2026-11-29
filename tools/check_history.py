"""Check the month history (Step 9) against the demo data. Made-up data only.

    python tools/check_history.py

Builds two histories for every demo client into out/history_check/:
  - "once":    filled once from the full 13-month export (data/demo/tickets.csv);
  - "monthly": built month by month, each month from the export as it looked at that month's end
               (data/demo/monthly/tickets_<YYYY-MM>.csv, from tools/make_monthly_exports.py).
Then checks: every stored month is identical in both (0 differences), no breaks across months in either (open
tickets at each month end = open at the next month start; no gaps), and the year view totals add up two ways.
Shows why earlier months must come from the history: working the previous month out from a month-end export alone
gives different (wrong) figures.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from servicebrief import figures, history, hours_figures  # noqa: E402
from servicebrief.sla_settings import read_settings  # noqa: E402
from tools.make_demo_sla import SHORT  # noqa: E402

DEMO = ROOT / "data" / "demo"
OUT = ROOT / "out" / "history_check"


def main() -> int:
    monthly = sorted((DEMO / "monthly").glob("tickets_*.csv"))
    if not monthly:
        sys.exit("Stopped: no data/demo/monthly/tickets_*.csv (run python tools/make_monthly_exports.py)")
    months = [p.stem.split("_")[1] for p in monthly]
    if OUT.exists():
        shutil.rmtree(OUT)  # our own scratch output, rebuilt on every run
    once, by_month = OUT / "once", OUT / "monthly"
    hours = DEMO / "hours.csv"
    hdf, hrows = hours_figures.load(hours)
    problems: list[str] = []
    for client, short in SHORT.items():
        sla = read_settings(DEMO / f"sla_{short}.toml", client)
        history.fill(once, DEMO / "tickets.csv", client, months[-1], sla=sla, hours_csv=hours, first=months[0])
        for m, path in zip(months, monthly):
            df, rows = figures.load(path)
            figs = figures.month_figures(df, rows, client, m, sla=sla)
            history.save_month(by_month, client, figs, hours_figures.hours_month(hdf, hrows, client, m))
        a, b = history.load(once, client), history.load(by_month, client)
        if list(a) != list(b):
            problems.append(f"{client}: months differ {list(a)} vs {list(b)}")
        for m in a:
            diffs = history._differences(a[m], b.get(m, {}))
            problems += [f"{client} {m}: {d}" for d in diffs[:5]]
        for name, h in (("once", a), ("monthly", b)):
            problems += [f"{client} ({name}): {n}" for n in history.breaks(h)]
        totals = history.year_totals({m: b[m]["figures"] for m in months[-12:]})
        print(f"{client}: {len(a)} months; last 12 months opened {totals['opened']:,}, resolved {totals['resolved']:,}, "
              f"resolution SLA {totals['sla_resolution']['num'] / totals['sla_resolution']['den'] * 100:.1f}%")

    # Why the history matters: October worked out from November's month-end export alone.
    client = "Brisenwerk Industrie AG"
    df, rows = figures.load(DEMO / "monthly" / "tickets_2026-11.csv")
    wrong = figures.month_figures(df, rows, client, "2026-10")
    right = history.load(by_month, client)["2026-10"]["figures"]
    print(f"Brisenwerk 2026-10 from the history: opened {right['opened']:,}, resolved {right['resolved']:,}; "
          f"worked out from the November export alone: opened {wrong['opened']:,}, resolved {wrong['resolved']:,}")

    print(f"{len(problems)} problem(s)")
    for p in problems[:40]:
        print("  " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
