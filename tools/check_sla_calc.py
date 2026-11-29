"""Check the worked-out SLA flags (Step 8) against the demo data, at full scale. Made-up data only.

    python tools/check_sla_calc.py

1. Per ticket: the demo generator set its flags on a calendar clock with its own targets. With the demo settings
   (data/demo/sla_<client>.toml, clock "24x7", the same targets) both calculation paths must give back the
   generator's flag on every resolved ticket that has one: 0 differences.
2. Per client-month: with the SLA columns blanked, the engine works the flags out (both paths, FigureMismatch on any
   difference) and the resolution SLA figures must equal the ones from the tool's own flags, for all 39
   client-months.
3. The business-hours variant (data/demo/sla_<client>_business.toml): both paths must agree for all 39
   client-months (the engine stops on any difference); prints how far attainment moves against the calendar clock.
Needs data/demo (python tools/make_demo_data.py) and the settings (python tools/make_demo_sla.py [--business]).
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from servicebrief import figures  # noqa: E402
from servicebrief.sla_settings import read_settings  # noqa: E402
from servicebrief.ticket_format import COLUMNS  # noqa: E402
from tools.make_demo_sla import SHORT  # noqa: E402

DEMO = ROOT / "data" / "demo"
WORK = ROOT / "out" / "sla_check"


def main() -> int:
    tickets = DEMO / "tickets.csv"
    for p in [tickets] + [DEMO / f"sla_{s}{v}.toml" for s in SHORT.values() for v in ("", "_business")]:
        if not p.exists():
            sys.exit(f"Stopped: {p} is missing (see the top of this file)")
    df, rows = figures.load(tickets)
    clients = sorted(SHORT)
    months = sorted({r["opened_at"][:7] for r in rows})
    print(f"{len(rows):,} tickets, {len(clients)} clients, months {months[0]}..{months[-1]}")

    # 1. per ticket
    diffs = checked = 0
    for c in clients:
        sla = read_settings(DEMO / f"sla_{SHORT[c]}.toml", c)
        sub = df[(df["client"] == c) & (df["status"] != "cancelled") & df["resolved_at"].notna()]
        a_res = figures._calculated_flags_a(sub, "resolved_at", "resolution", sla)
        a_resp = figures._calculated_flags_a(sub, "first_response_at", "response", sla)
        for idx in sub.index:
            r = rows[idx]
            rule = sla.priorities[r["priority"]]
            opened = figures._dt(r["opened_at"])
            b_res = figures._flag_b(opened, figures._dt(r["resolved_at"]), rule.resolution_seconds, rule.clock, sla)
            b_resp = figures._flag_b(opened, figures._dt(r["first_response_at"]), rule.response_seconds, rule.clock,
                                     sla)
            for tool, a, b in ((r["sla_resolution_met"], a_res[idx], b_res),
                               (r["sla_response_met"], a_resp[idx], b_resp)):
                if a != b:
                    diffs += 1
                    print(f"  path A {a!r} vs path B {b!r}: {r['ticket_id']}")
                if tool:
                    checked += 1
                    if a != tool:
                        diffs += 1
                        print(f"  worked out {a!r} vs tool {tool!r}: {r['ticket_id']}")
    print(f"1. per ticket: {checked:,} tool flags compared, {diffs} difference(s)")

    # 2. blanked columns, per client-month
    WORK.mkdir(parents=True, exist_ok=True)
    blank = WORK / "tickets_no_sla_flags.csv"
    with open(blank, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({**r, "sla_resolution_met": "", "sla_response_met": ""})
    bdf, brows = figures.load(blank)
    bad2 = n2 = 0
    for c in clients:
        sla = read_settings(DEMO / f"sla_{SHORT[c]}.toml", c)
        for m in months:
            tool = figures.month_figures(df, rows, c, m)
            calc = figures.month_figures(bdf, brows, c, m, sla=sla)
            n2 += 1
            assert calc["sla_source"] == {"resolution": "calculated", "response": "calculated"}
            assert tool["sla_source"] == {"resolution": "tool", "response": "tool"}
            same = (calc["sla_resolution"] == tool["sla_resolution"]
                    and calc["sla_resolution_by_priority"] == tool["sla_resolution_by_priority"]
                    and calc["reassignment_cost"]["reassigned_sla"] == tool["reassignment_cost"]["reassigned_sla"])
            if not same:
                bad2 += 1
                print(f"  {c} {m}: worked out {calc['sla_resolution']} vs tool {tool['sla_resolution']}")
    print(f"2. blanked columns: {n2} client-months, {bad2} with a different resolution SLA figure")

    # 3. business-hours variant, both paths at full scale
    n3 = 0
    for c in clients:
        sla_b = read_settings(DEMO / f"sla_{SHORT[c]}_business.toml", c)
        for m in months:
            cal = figures.month_figures(df, rows, c, m)
            bus = figures.month_figures(bdf, brows, c, m, sla=sla_b)  # raises FigureMismatch on any difference
            n3 += 1
            if m == months[-2]:
                v = figures.rate_value
                print(f"   {c} {m}: resolution SLA calendar {v(cal['sla_resolution']) * 100:.1f}% -> business "
                      f"hours {v(bus['sla_resolution']) * 100:.1f}%")
    print(f"3. business hours: {n3} client-months, both paths agree")
    return 1 if diffs or bad2 else 0


if __name__ == "__main__":
    sys.exit(main())
