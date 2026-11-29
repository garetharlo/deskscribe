"""The common ticket format (see docs/ticket-format.md) and a strict checker for it.

The checker never fixes or drops rows: it returns every problem it finds, so a caller can stop with a clear list.
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

COLUMNS = [
    "ticket_id", "client", "type", "priority", "category", "subcategory", "channel", "assignment_group",
    "opened_at", "first_response_at", "resolved_at", "closed_at", "status",
    "reassignment_count", "reopen_count", "first_contact_resolution",
    "sla_response_met", "sla_resolution_met", "short_description",
]
REQUIRED = {"ticket_id", "client", "type", "priority", "opened_at", "status"}
TYPES = {"incident", "request", "change", "problem"}
PRIORITIES = {"P1", "P2", "P3", "P4"}
CHANNELS = {"phone", "email", "portal", "chat", "walk-in", "monitoring", "other"}
STATUSES = {"open", "in_progress", "on_hold", "resolved", "closed", "cancelled"}
BOOLS = {"true", "false"}
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
DATETIME_COLUMNS = ("opened_at", "first_response_at", "resolved_at", "closed_at")
COUNT_COLUMNS = ("reassignment_count", "reopen_count")
BOOL_COLUMNS = ("first_contact_resolution", "sla_response_met", "sla_resolution_met")


def parse_datetime(value: str) -> datetime:
    return datetime.strptime(value, DATETIME_FORMAT)


def check_row(row: dict[str, str], line: int) -> list[str]:
    """Return every problem in one row (empty list = fine). `line` is the file line number, for messages."""
    problems: list[str] = []
    where = f"line {line}"
    for col in REQUIRED:
        if not (row.get(col) or "").strip():
            problems.append(f"{where}: required column '{col}' is blank")
    allowed = {"type": TYPES, "priority": PRIORITIES, "channel": CHANNELS, "status": STATUSES}
    for col, values in allowed.items():
        v = row.get(col) or ""
        if v and v not in values:
            problems.append(f"{where}: '{col}' has '{v}', expected one of {sorted(values)}")
    times: dict[str, datetime] = {}
    for col in DATETIME_COLUMNS:
        v = row.get(col) or ""
        if v:
            try:
                times[col] = parse_datetime(v)
            except ValueError:
                problems.append(f"{where}: '{col}' is '{v}', expected YYYY-MM-DD HH:MM:SS")
    for col in COUNT_COLUMNS:
        v = row.get(col) or ""
        if v and not (v.isdigit()):
            problems.append(f"{where}: '{col}' is '{v}', expected a whole number 0 or more")
    for col in BOOL_COLUMNS:
        v = row.get(col) or ""
        if v and v not in BOOLS:
            problems.append(f"{where}: '{col}' is '{v}', expected true or false")
    opened = times.get("opened_at")
    for later in ("first_response_at", "resolved_at"):
        if opened and later in times and times[later] < opened:
            problems.append(f"{where}: '{later}' is before 'opened_at'")
    if "resolved_at" in times and "closed_at" in times and times["closed_at"] < times["resolved_at"]:
        problems.append(f"{where}: 'closed_at' is before 'resolved_at'")
    status = row.get("status") or ""
    if status in {"resolved", "closed"} and "resolved_at" not in times:
        problems.append(f"{where}: status is '{status}' but 'resolved_at' is blank")
    if status in {"open", "in_progress", "on_hold"} and "resolved_at" in times:
        problems.append(f"{where}: status is '{status}' but 'resolved_at' is filled")
    return problems


def check_file(path: str | Path) -> list[str]:
    """Check a whole common-format CSV. Returns every problem found (empty list = the file is valid)."""
    problems: list[str] = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        if header != COLUMNS:
            missing = [c for c in COLUMNS if c not in header]
            extra = [c for c in header if c not in COLUMNS]
            problems.append(f"header does not match the format (missing {missing}, extra {extra}, "
                            f"or wrong order)")
            return problems
        seen: set[tuple[str, str]] = set()
        for line, row in enumerate(reader, start=2):
            problems.extend(check_row(row, line))
            key = (row.get("client") or "", row.get("ticket_id") or "")
            if key in seen:
                problems.append(f"line {line}: ticket_id '{key[1]}' appears twice for client '{key[0]}'")
            seen.add(key)
    return problems


if __name__ == "__main__":
    import sys

    found = check_file(sys.argv[1])
    for p in found:
        print(p)
    print(f"{len(found)} problem(s)")
    sys.exit(1 if found else 0)
