"""Reader for the UCI 498 'Incident management process enriched event log' (public, anonymised, CC BY 4.0).

Source: https://archive.ics.uci.edu/dataset/498/incident+management+process+enriched+event+log
A real ServiceNow-like export with one row per EVENT (141,712 events, 24,918 incidents). This reader turns it into
the common ticket format, one row per incident, following the method of delivery-analytics
(scripts/01_build_incidents.py):
  - SLA flag = `made_sla` on the incident's LAST event (sorted by sys_updated_at, sys_mod_count): the flag flips to
    false once breached, so taking the max over events would give a false 100%.
  - priority, category, subcategory, contact type, assignment group = the most common value over the events
    ('?' counts as blank).
  - opened/resolved/closed = earliest value over the events; reassignment and reopen counts = largest value.
  - status = incident_state on the last event.
Person columns (caller_id, opened_by, assigned_to, resolved_by, sys_*_by) are dropped; their values are returned
only as the name list for the leak check.

Incidents that cannot be put in the common format (for example resolved before opened, or closed with no resolved
time) are NOT dropped quietly: they are returned as rejects with the reason, and the caller must report them.
"""
from __future__ import annotations

import csv
import zipfile
from pathlib import Path

import pandas as pd

from servicebrief.ticket_format import COLUMNS, check_row

CLIENT = "UCI 498 (public log)"
PRIORITY = {"1 - Critical": "P1", "2 - High": "P2", "3 - Moderate": "P3", "4 - Low": "P4"}
CHANNEL = {"Phone": "phone", "Email": "email", "Self service": "portal", "IVR": "other", "Direct opening": "walk-in"}
STATE = {"New": "open", "Active": "in_progress", "Awaiting User Info": "on_hold", "Awaiting Vendor": "on_hold",
         "Awaiting Problem": "on_hold", "Awaiting Evidence": "on_hold", "Resolved": "resolved", "Closed": "closed"}
PERSON_COLUMNS = ("caller_id", "opened_by", "sys_created_by", "sys_updated_by", "assigned_to", "resolved_by")
SOURCE_FORMAT = "%d/%m/%Y %H:%M"


def _mode(values: pd.Series) -> str:
    v = values[(values != "") & (values != "?")]
    if v.empty:
        return ""
    counts = v.value_counts()
    top = counts[counts == counts.iloc[0]].index
    return sorted(top)[0]  # ties broken alphabetically, so the result never depends on row order


def read(zip_path: str | Path) -> tuple[list[dict[str, str]], list[tuple[str, str]], set[str]]:
    """Return (rows in the common format, rejects as (incident number, reason), person names for the leak check)."""
    with zipfile.ZipFile(zip_path) as z:
        df = pd.read_csv(z.open("incident_event_log.csv"), dtype=str, keep_default_na=False)
    expected = {"number", "incident_state", "made_sla", "opened_at", "resolved_at", "closed_at", "sys_updated_at",
                "sys_mod_count", "priority", "category", "subcategory", "contact_type", "assignment_group",
                "reassignment_count", "reopen_count"}
    missing = expected - set(df.columns)
    if missing:
        raise ValueError(f"UCI 498 file is missing columns: {sorted(missing)}")

    names = set()
    for col in PERSON_COLUMNS:
        names.update(v for v in df[col].unique() if v and v != "?")

    for col in ("opened_at", "resolved_at", "closed_at", "sys_updated_at"):
        df[col + "_dt"] = pd.to_datetime(df[col].replace({"": None, "?": None}), format=SOURCE_FORMAT)
    df["sys_mod_count_n"] = pd.to_numeric(df["sys_mod_count"])
    last = (df.sort_values(["number", "sys_updated_at_dt", "sys_mod_count_n"], kind="stable")
              .groupby("number").tail(1).set_index("number"))
    g = df.groupby("number")

    def fmt(ts) -> str:
        return "" if pd.isna(ts) else ts.strftime("%Y-%m-%d %H:%M:%S")

    opened = g["opened_at_dt"].min()
    resolved = g["resolved_at_dt"].min()
    closed = g["closed_at_dt"].min()
    reassign = g["reassignment_count"].apply(lambda s: str(pd.to_numeric(s).max()))
    reopen = g["reopen_count"].apply(lambda s: str(pd.to_numeric(s).max()))
    fields = {c: g[c].apply(_mode) for c in ("priority", "category", "subcategory", "contact_type", "assignment_group")}

    rows: list[dict[str, str]] = []
    rejects: list[tuple[str, str]] = []
    for number in last.index:
        state = last.at[number, "incident_state"]
        if state not in STATE:
            rejects.append((number, f"unknown last state '{state}'"))
            continue
        priority = PRIORITY.get(fields["priority"][number], "")
        row = {c: "" for c in COLUMNS}
        row.update({
            "ticket_id": number, "client": CLIENT, "type": "incident", "priority": priority,
            "category": fields["category"][number], "subcategory": fields["subcategory"][number],
            "channel": CHANNEL.get(fields["contact_type"][number], "other" if fields["contact_type"][number] else ""),
            "assignment_group": fields["assignment_group"][number],
            "opened_at": fmt(opened[number]), "resolved_at": fmt(resolved[number]), "closed_at": fmt(closed[number]),
            "status": STATE[state],
            "reassignment_count": reassign[number], "reopen_count": reopen[number],
            "sla_resolution_met": last.at[number, "made_sla"],
        })
        problems = check_row(row, 0)
        if problems:
            rejects.append((number, "; ".join(p.replace("line 0: ", "") for p in problems)))
            continue
        rows.append(row)
    return rows, rejects, names


def write(rows: list[dict[str, str]], out_path: str | Path) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
