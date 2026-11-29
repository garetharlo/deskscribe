"""Real-data check: run the UCI 498 public log through our reader and figure engine and compare with the figures
published in delivery-analytics (README, phase 1).

    python tools/check_uci498.py            (needs data/uci498/uci498.zip; see README of delivery-analytics)

Stops with exit code 1 if any figure is more than 0.5 percentage points (or 0.1 h) away from the published one.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from servicebrief.figures import load, period_figures, rate_value  # noqa: E402
from servicebrief.readers import uci498  # noqa: E402

ZIP = Path("data/uci498/uci498.zip")
OUT = Path("out/uci498_common.csv")

# Published in delivery-analytics README (phase 1, 24,918 incidents), as percentages / hours
PUBLISHED = {
    "incidents in the log": 24918,
    "SLA met, resolved incidents (%)": 62,
    "SLA met, Critical (%)": 9,
    "SLA met, High (%)": 1,
    "reassigned (%)": 49,
    "reassigned share of elapsed hours (%)": 73,
    "median hours, reassigned": 79.9,
    "median hours, not reassigned": 0.7,
    "SLA met when reassigned (%)": 46,
    "SLA met when not reassigned (%)": 77,
    "closed in under 1 hour (%)": 32,
    "run 72 hours or more (%)": 35,
    "72 hours or more, share of elapsed hours (%)": 96,
    "phone contacts (%)": 99,
}


def main() -> int:
    if not ZIP.exists():
        print(f"STOP: {ZIP} not found. Download it first (UCI dataset 498).")
        return 1
    rows, rejects, names = uci498.read(ZIP)
    OUT.parent.mkdir(exist_ok=True)
    uci498.write(rows, OUT)
    df, raw = load(OUT)
    f = period_figures(df, raw, uci498.CLIENT, datetime(2000, 1, 1), datetime(2100, 1, 1), with_backlog_start=False)
    rc, q, n = f["reassignment_cost"], f["quick_long"], f["resolved"]
    pct = lambda r: rate_value(r) * 100  # noqa: E731
    ours = {
        "incidents in the log": len(rows) + len(rejects),
        "SLA met, resolved incidents (%)": pct(f["sla_resolution"]),
        "SLA met, Critical (%)": pct(f["sla_resolution_by_priority"]["P1"]),
        "SLA met, High (%)": pct(f["sla_resolution_by_priority"]["P2"]),
        "reassigned (%)": pct(f["reassigned"]),
        "reassigned share of elapsed hours (%)":
            rc["reassigned_hours_total"] / (rc["reassigned_hours_total"] + rc["not_reassigned_hours_total"]) * 100,
        "median hours, reassigned": rc["reassigned_hours"]["median"],
        "median hours, not reassigned": rc["not_reassigned_hours"]["median"],
        "SLA met when reassigned (%)": pct(rc["reassigned_sla"]),
        "SLA met when not reassigned (%)": pct(rc["not_reassigned_sla"]),
        "closed in under 1 hour (%)": q["quick"] / n * 100,
        "run 72 hours or more (%)": q["long"] / n * 100,
        "72 hours or more, share of elapsed hours (%)": q["long_hours_total"] / q["all_hours_total"] * 100,
        "phone contacts (%)": f["resolved_by_channel"].get("phone", 0) / n * 100,
    }
    print(f"Read {len(rows):,} incidents into the common format; {len(rejects):,} set aside "
          f"(reasons: {sorted({r for _, r in rejects})}); {len(names):,} anonymised person labels dropped.")
    print(f"{'figure':48} {'published':>10} {'ours':>10}  result")
    failed = 0
    for name, published in PUBLISHED.items():
        value = ours[name]
        # Published percentages are whole numbers, so allow rounding (0.5) plus a small margin.
        limit = 0 if name == "incidents in the log" else (0.1 if "hours," in name else 0.55)
        ok = abs(value - published) <= limit
        failed += not ok
        print(f"{name:48} {published:>10} {value:>10.1f}  {'match' if ok else 'DIFFERENT'}")
    print("All figures match." if not failed else f"{failed} figure(s) differ.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
