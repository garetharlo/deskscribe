"""Readers for shift plans (Excel grid) and timesheet exports (CSV) into the common hours format
(docs/hours-format.md). Team totals per day only: names are returned as the leak-check list and go nowhere else.

Both readers stop (ReaderStop) instead of guessing: unknown shift code, missing column, bad date or number, a sheet
whose header cannot be found, a person planned twice on one day.
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from servicebrief.readers.mapped import MAPS, ReaderStop

HOURS_COLUMNS = ["client", "team", "date", "measure", "value", "source"]
PLAN_MEASURES = {"work": "planned_hours", "vacation": "vacation_days", "sick": "sick_days", "holiday": "holiday_days"}


def _load(name: str) -> dict:
    return json.loads((MAPS / f"{name}.json").read_text(encoding="utf-8"))


def _as_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return None


# ----------------------------------------------------------------------------------------------------------------
# Shift plan: one workbook per client, one sheet per month, people in rows, days in columns

def read_shift_plan(path: str | Path, client: str, map_name: str = "shift_plan_grid", mapping: dict | None = None):
    """Returns (hours_rows, names, notes)."""
    import openpyxl  # only needed here

    m = mapping or _load(map_name)
    codes = m["codes"]
    wb = openpyxl.load_workbook(path, data_only=False)  # not read-only: we need sheet_state (hidden sheets)
    totals: dict[tuple[str, str, str], float] = defaultdict(float)
    seen: set[tuple[str, date]] = set()
    names: set[str] = set()
    unknown: dict[str, set[str]] = defaultdict(set)
    problems: list[str] = []
    notes: list[str] = []
    months: set[str] = set()

    for ws in wb.worksheets:
        if ws.title in m.get("skip_sheets", []):
            notes.append(f"sheet '{ws.title}' skipped (listed in the map as not a plan sheet)")
            continue
        if ws.sheet_state != "visible":
            problems.append(f"sheet '{ws.title}' is hidden: unhide it or delete it, so it is clear whether it counts")
            continue
        rows = list(ws.iter_rows(values_only=True))
        header_at = None
        for i, r in enumerate(rows[: m.get("header_search_rows", 10)]):
            if r and len(r) > 2 and str(r[0] or "").strip() == m["name_header"] \
                    and str(r[1] or "").strip() == m["team_header"]:
                header_at = i
                break
        if header_at is None:
            problems.append(f"sheet '{ws.title}': no header row with '{m['name_header']}' and '{m['team_header']}' "
                            f"in the first {m.get('header_search_rows', 10)} rows")
            continue
        header = rows[header_at]
        day_cols = []
        undated_cols = []  # columns with a blank header (e.g. the second half of a merged cell)
        for j, v in enumerate(header[2:], start=2):
            d = _as_date(v)
            if d is not None:
                day_cols.append((j, d))
            elif v in (None, ""):
                undated_cols.append(j)
            else:
                problems.append(f"sheet '{ws.title}': header cell {j + 1} is '{v}', not a date")
        if not day_cols:
            problems.append(f"sheet '{ws.title}': no date columns in the header")
            continue
        sheet_months = sorted({d.strftime("%Y-%m") for _, d in day_cols})
        if len(sheet_months) > 1:
            problems.append(f"sheet '{ws.title}': header dates span {sheet_months}; one sheet must be one month")
            continue
        if len({d for _, d in day_cols}) != len(day_cols):
            problems.append(f"sheet '{ws.title}': the same date appears twice in the header")
            continue
        months.update(sheet_months)

        for r in rows[header_at + 1:]:
            if not r:
                continue
            person = str(r[0]).strip() if r[0] is not None else ""
            team = str(r[1]).strip() if len(r) > 1 and r[1] is not None else ""
            if person == "" or person in m.get("skip_row_labels", []):
                # An empty or total row is skipped only if it holds no shift codes and no team; otherwise a
                # deleted name cell (or a person called like a total label) would silently lose planned days.
                codes_here = [r[j] for j, _ in day_cols if j < len(r) and r[j] not in (None, "")
                              and not str(r[j]).startswith("=")]
                if team or codes_here:
                    label = person or "(no name)"
                    problems.append(f"sheet '{ws.title}': row '{label}' has a team or shift codes but is not a "
                                    f"person row; fill in the name or clear the row")
                continue
            for j in undated_cols:
                if j < len(r) and r[j] not in (None, ""):
                    problems.append(f"sheet '{ws.title}': a person row has a code in column {j + 1}, which has no "
                                    f"date in the header (merged header cell?)")
                    break
            if not team:
                problems.append(f"sheet '{ws.title}': a person row has no team")
                continue
            names.add(person)
            for j, d in day_cols:
                cell = r[j] if j < len(r) else None
                code = "" if cell is None else str(cell).strip()
                if code == "":
                    continue  # blank means day off (map: blank_means)
                if code.startswith("="):
                    problems.append(f"sheet '{ws.title}': a formula in a person row ({code[:20]})")
                    continue
                if code not in codes:
                    unknown[ws.title].add(code)
                    continue
                if (person, d) in seen:
                    problems.append(f"sheet '{ws.title}': a person is planned twice on {d}")
                    continue
                seen.add((person, d))
                spec = codes[code]
                key_base = (team, d.isoformat())
                if spec["kind"] == "work":
                    totals[key_base + ("planned_hours",)] += float(spec["hours"])
                    totals[key_base + ("people_planned",)] += 1
                elif spec["kind"] in PLAN_MEASURES:
                    totals[key_base + (PLAN_MEASURES[spec["kind"]],)] += 1
    wb.close()
    for sheet, vals in sorted(unknown.items()):
        problems.append(f"sheet '{sheet}': unknown shift code(s) {sorted(vals)}; known: {sorted(codes)}")
    if problems:
        raise ReaderStop(f"Shift plan {path} cannot be read safely:\n" + "\n".join(problems[:20]))
    out = [{"client": client, "team": t, "date": d, "measure": ms, "value": _fmt(v), "source": "shift_plan"}
           for (t, d, ms), v in sorted(totals.items())]
    notes.append(f"shift plan months: {sorted(months)}; blank cells count as days off")
    return out, names, notes


def _fmt(v: float) -> str:
    """Whole numbers without decimals; otherwise up to 6 decimals, so no booked minutes are rounded away."""
    if float(v).is_integer():
        return str(int(v))
    return f"{v:.6f}".rstrip("0").rstrip(".")


# ----------------------------------------------------------------------------------------------------------------
# Timesheets: one row per booking

def _months_between(a: str, b: str) -> int:
    ya, ma = map(int, a.split("-"))
    yb, mb = map(int, b.split("-"))
    return (yb - ya) * 12 + (mb - ma)


def read_timesheets(path: str | Path, map_name: str = "timesheets_basic", mapping: dict | None = None,
                    known_clients: set[str] | None = None, client_aliases: dict[str, str] | None = None,
                    expected_months: set[str] | None = None):
    """Returns (hours_rows, names, notes). Client-months without any booking produce no rows (= not provided).

    known_clients: the client names used in the ticket data. A Customer that is not one of them (after
    client_aliases, e.g. {"Veltora Metallbau": "Veltora Metallbau AG"}) stops the read, because its hours would
    otherwise silently show as "not provided" for the real client.
    expected_months: if given, a booking in any other month stops the read. If not given, the months in the file
    must follow each other without a gap (a lone 2020 row in a 2026 file is a typo, not data).
    """
    m = mapping or _load(map_name)
    c = m["columns"]
    try:
        text = Path(path).read_text(encoding=m.get("encoding", "utf-8-sig"))
    except UnicodeDecodeError as e:
        raise ReaderStop(f"Timesheets {path} are not in the expected encoding '{m.get('encoding', 'utf-8-sig')}'. "
                         f"Save as UTF-8 or set \"encoding\" in the map.") from e
    table = list(csv.reader(io.StringIO(text, newline=""), delimiter=m.get("delimiter", ",")))
    if not table:
        raise ReaderStop(f"Timesheets {path} are empty")
    header = [h.strip() for h in table[0]]
    needed = set(c.values()) | set(m.get("person_columns", []))
    missing = sorted(x for x in needed if x not in header)
    if missing:
        raise ReaderStop(f"Timesheets {path}: missing column(s) {missing}")
    repeated = sorted({h for h in header if header.count(h) > 1 and h in needed})
    if repeated:
        raise ReaderStop(f"Timesheets {path}: column(s) {repeated} appear more than once")
    idx = {h: header.index(h) for h in needed}
    totals: dict[tuple[str, str, str, str], float] = defaultdict(float)
    names: set[str] = set()
    problems: list[str] = []
    unknown_clients: set[str] = set()
    seen_bookings: set[tuple[str, ...]] = set()
    duplicates = 0
    for line, cells in enumerate(table[1:], start=2):
        if not any(x.strip() for x in cells):
            continue
        if len(cells) != len(header):
            problems.append(f"line {line}: {len(cells)} cells, header has {len(header)}")
            continue
        get = lambda col: cells[idx[col]].strip()  # noqa: E731
        for col in m.get("person_columns", []):
            if get(col):
                names.add(get(col))
        client, team = " ".join(get(c["client"]).split()), get(c["team"])
        if client_aliases and client in client_aliases:
            client = client_aliases[client]
        if not client or not team:
            problems.append(f"line {line}: client or team is blank")
            continue
        try:
            d = datetime.strptime(get(c["date"]), m.get("date_format", "%Y-%m-%d")).date()
        except ValueError:
            problems.append(f"line {line}: date '{get(c['date'])}' is not {m.get('date_format')}")
            continue
        raw = get(c["hours"])
        dec = m.get("decimal", ".")
        norm = raw.replace(dec, ".") if dec != "." else raw
        try:
            if not re.fullmatch(r"\d+(\.\d+)?", norm):
                raise ValueError
            hours = float(norm)
            if hours > 24:
                raise ValueError
        except ValueError:
            problems.append(f"line {line}: hours '{raw}' is not a number between 0 and 24")
            continue
        ot = get(c["overtime"])
        if ot not in m["overtime_values"]:
            problems.append(f"line {line}: overtime '{ot}' is not one of {sorted(m['overtime_values'])}")
            continue
        if known_clients is not None and client not in known_clients:
            unknown_clients.add(client)
            continue
        if expected_months is not None and d.strftime("%Y-%m") not in expected_months:
            problems.append(f"line {line}: date {d} is outside the expected months {sorted(expected_months)}")
            continue
        booking = tuple(x.strip() for x in cells)
        duplicates += booking in seen_bookings
        seen_bookings.add(booking)
        key = (client, team, d.isoformat())
        totals[key + ("booked_hours",)] += hours
        if m["overtime_values"][ot]:
            totals[key + ("overtime_hours",)] += hours
    if unknown_clients:
        problems.insert(0, f"Customer name(s) {sorted(unknown_clients)} do not match any client in the ticket data "
                           f"{sorted(known_clients or [])}; add them to client_aliases")
    file_months = sorted({key[2][:7] for key in totals})
    if expected_months is None:
        for a, b in zip(file_months, file_months[1:]):
            if _months_between(a, b) > 1:
                problems.append(f"bookings jump from {a} to {b}; a date may have a wrong year or month "
                                f"(pass the expected months to read them anyway)")
    if problems:
        raise ReaderStop(f"Timesheets {path} cannot be read safely ({len(problems)} problem(s)):\n"
                         + "\n".join(problems[:20]))
    out = [{"client": cl, "team": t, "date": d, "measure": ms, "value": _fmt(round(v, 6)), "source": "timesheets"}
           for (cl, t, d, ms), v in sorted(totals.items())]
    months = sorted({(r["client"], r["date"][:7]) for r in out})
    notes = [f"timesheets cover {len(months)} client-month(s); a client-month with no bookings is 'not provided'"]
    if duplicates:
        notes.append(f"{duplicates} booking row(s) are exact copies of another row; they are counted (two equal "
                     f"bookings can be real), but check the export was not doubled")
    return out, names, notes


def write(rows: list[dict[str, str]], out_path: str | Path) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HOURS_COLUMNS)
        w.writeheader()
        w.writerows(rows)
