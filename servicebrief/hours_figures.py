"""Hours figures per client and month from the common hours format (docs/hours-format.md). Team totals only.

As in figures.py, every number is made by two independent paths (pandas, and a plain loop over the CSV rows) and the
run stops (FigureMismatch) if they differ. "Blank is not zero": a client-month without any shift plan rows has
planned figures None ("not provided"); without any timesheet rows, booked and overtime are None.
"""
from __future__ import annotations

import csv
import math
from pathlib import Path

import pandas as pd

from servicebrief.figures import FigureMismatch, _compare
from servicebrief.readers.hours import HOURS_COLUMNS

PLAN = ("planned_hours", "vacation_days", "sick_days", "holiday_days")
BOOKED = ("booked_hours", "overtime_hours")


def load(path: str | Path) -> tuple[pd.DataFrame, list[dict[str, str]]]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        if rows and list(rows[0]) != HOURS_COLUMNS:
            raise ValueError(f"{path}: header is not the common hours format {HOURS_COLUMNS}")
    df = pd.read_csv(path, dtype={"client": str, "team": str, "date": str, "measure": str, "source": str},
                     keep_default_na=False)
    df["value"] = df["value"].astype(float)
    return df, rows


def _a(df: pd.DataFrame, client: str, month: str) -> dict:
    c = df[(df["client"] == client) & (df["date"].str[:7] == month)]
    plan, ts = c[c["source"] == "shift_plan"], c[c["source"] == "timesheets"]

    def sums(frame, measures, present):
        if not present:
            return {k: None for k in measures}
        g = frame.groupby("measure")["value"].sum()
        return {k: float(g.get(k, 0.0)) for k in measures}

    out = {**sums(plan, PLAN, len(plan) > 0), **sums(ts, BOOKED, len(ts) > 0), "by_team": {}}
    for team in sorted(c["team"].unique()):
        p, t = plan[plan["team"] == team], ts[ts["team"] == team]
        out["by_team"][team] = {**sums(p, PLAN, len(plan) > 0), **sums(t, BOOKED, len(ts) > 0)}
    return out


def _b(rows: list[dict[str, str]], client: str, month: str) -> dict:
    total: dict[str, float] = {}
    team_total: dict[str, dict[str, float]] = {}
    has_plan = has_ts = False
    for r in rows:
        if r["client"] != client or not r["date"].startswith(month + "-"):
            continue
        if r["source"] == "shift_plan":
            has_plan = True
        elif r["source"] == "timesheets":
            has_ts = True
        v = float(r["value"])
        total[r["measure"]] = total.get(r["measure"], 0.0) + v
        team_total.setdefault(r["team"], {})
        team_total[r["team"]][r["measure"]] = team_total[r["team"]].get(r["measure"], 0.0) + v

    def pick(src: dict[str, float]) -> dict:
        out = {}
        for k in PLAN:
            out[k] = src.get(k, 0.0) if has_plan else None
        for k in BOOKED:
            out[k] = src.get(k, 0.0) if has_ts else None
        return out

    return {**pick(total), "by_team": {t: pick(v) for t, v in sorted(team_total.items())}}


def hours_month(df: pd.DataFrame, rows: list[dict[str, str]], client: str, month: str) -> dict:
    a, b = _a(df, client, month), _b(rows, client, month)
    problems: list[str] = []
    _compare(a, b, "hours", problems)
    if a["booked_hours"] is not None and a["overtime_hours"] > a["booked_hours"] + 1e-9:
        problems.append("overtime hours are more than booked hours")
    if a["by_team"]:
        for k in PLAN + BOOKED:
            if a[k] is not None and not math.isclose(sum(t[k] for t in a["by_team"].values()), a[k], abs_tol=1e-6):
                problems.append(f"{k}: teams do not add up to the total")
    if problems:
        raise FigureMismatch(f"hours checks failed for {client} {month}:\n" + "\n".join(problems))
    a["client"], a["month"] = client, month
    return a
