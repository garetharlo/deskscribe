"""Write made-up SLA settings files for the three demo clients (Step 8).

    python tools/make_demo_sla.py            -> data/demo/sla_<client>.toml (never overwrites)

The demo ticket generator (tools/make_demo_data.py) sets its SLA flags on a calendar clock (around the clock) with
its own time targets, so the default demo settings say exactly that: clock "24x7" and the generator's targets. Then a
run that works the flags out from the ticket times must give the generator's own flags back (tools/check_sla_calc.py
checks this). `business=True` gives a business-hours variant (P1 around the clock, P2-P4 Mon-Fri 08:00-18:00,
Swiss public holidays) for the worked-out sample report and the two-path check at full scale.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from servicebrief.sla_settings import read_settings  # noqa: E402
from tools.make_demo_data import CLIENTS, SLA_TARGETS_SECONDS, swiss_holidays  # noqa: E402

SHORT = {"Veltora Metallbau AG": "veltora", "Lindenquell Versand GmbH": "lindenquell",
         "Brisenwerk Industrie AG": "brisenwerk"}
SHARE_TARGETS = {"P1": (0.95, 0.95), "P2": (0.90, 0.90), "P3": (0.90, 0.85), "P4": ("none", 0.80)}
YEARS = (2025, 2026)


def _v(x) -> str:
    return '"none"' if x == "none" else f"{x}"


def settings_text(client: str, business: bool = False) -> str:
    lines = ["# Made-up SLA settings for a demo client (tools/make_demo_sla.py).", f'client = "{client}"', "",
             "[business_hours]", 'days = ["Mon", "Tue", "Wed", "Thu", "Fri"]', 'start = "08:00"', 'end = "18:00"', "",
             "[overall]", "resolution_target = 0.90", "response_target = 0.90", ""]
    for p, (resp_s, res_s) in SLA_TARGETS_SECONDS.items():
        resp_t, res_t = SHARE_TARGETS[p]
        clock = "business" if business and p != "P1" else "24x7"
        lines += [f"[priority.{p}]", f"respond_within_hours = {resp_s / 3600:g}",
                  f"resolve_within_hours = {res_s / 3600:g}", f'clock = "{clock}"',
                  f"response_target = {_v(resp_t)}", f"resolution_target = {_v(res_t)}", ""]
    lines.append("[holidays]")
    for y in YEARS:
        lines.append(f"{y} = [" + ", ".join(d.isoformat() for d in sorted(swiss_holidays(y))) + "]")
    return "\n".join(lines) + "\n"


def write(out_dir: Path, business: bool = False) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    done = []
    for c in CLIENTS:
        name = c["name"]
        path = out_dir / f"sla_{SHORT[name]}{'_business' if business else ''}.toml"
        with open(path, "x", encoding="utf-8") as f:
            f.write(settings_text(name, business))
        read_settings(path, name)  # must pass the reader
        done.append(path)
    return done


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="data/demo")
    ap.add_argument("--business", action="store_true", help="business-hours variant (P2-P4)")
    a = ap.parse_args(argv)
    try:
        for p in write(Path(a.out_dir), a.business):
            print(p)
    except FileExistsError as e:
        sys.exit(f"Stopped: {e.filename} already exists (never overwritten)")


if __name__ == "__main__":
    main()
