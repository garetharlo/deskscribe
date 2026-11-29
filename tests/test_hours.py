"""Tests for the hours readers (shift plan, timesheets) and the hours figures.
All inputs are built by hand with made-up people; expected values are worked out by hand in the comments."""
import csv
import re
from datetime import datetime

import openpyxl
import pytest

from servicebrief import hours_figures
from servicebrief.figures import FigureMismatch
from servicebrief.readers.hours import HOURS_COLUMNS, read_shift_plan, read_timesheets, write
from servicebrief.readers.mapped import ReaderStop

D2, D3 = datetime(2026, 3, 2), datetime(2026, 3, 3)
KNOWN = "['F', 'FT', 'K', 'M', 'S', 'T', 'U', 'X']"


def put(ws, rows, start=1):
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            if v is not None:
                ws.cell(row=start + i, column=j + 1, value=v)


def plan_book(path, sheets):
    """sheets: list of (title, rows, start_row)."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows, start in sheets:
        put(wb.create_sheet(title), rows, start)
    wb.save(path)
    return path


GRID = [
    ["Name", "Team", D2, D3],
    ["Mia Muster", "Alpha", "F", "T"],
    ["Ben Beispiel", "Alpha", "M", "U"],
    ["Cara Test", "Alpha", "K", "X"],
    ["Dan Demo", "Beta", "S", "FT"],
    ["Eva Example", "Beta", None, "S"],
    [None, None, None, None],
    ["Total", None, "=SUM(C2:C6)", "=SUM(D2:D6)"],
]
NAMES = {"Mia Muster", "Ben Beispiel", "Cara Test", "Dan Demo", "Eva Example"}

# By hand, 2 March: Alpha F+M = 16 h, 2 people, Cara K = 1 sick day. 3 March: Alpha Mia T = 4 h, 1 person, Ben U = 1
# vacation day, Cara X nothing. Beta 2 March: Dan S = 8 h, 1 person, Eva empty = nothing. 3 March: Dan FT = 1 holiday
# day, Eva S = 8 h, 1 person.
EXPECTED_PLAN = {
    ("Alpha", "2026-03-02", "planned_hours"): "16",
    ("Alpha", "2026-03-02", "people_planned"): "2",
    ("Alpha", "2026-03-02", "sick_days"): "1",
    ("Alpha", "2026-03-03", "planned_hours"): "4",
    ("Alpha", "2026-03-03", "people_planned"): "1",
    ("Alpha", "2026-03-03", "vacation_days"): "1",
    ("Beta", "2026-03-02", "planned_hours"): "8",
    ("Beta", "2026-03-02", "people_planned"): "1",
    ("Beta", "2026-03-03", "planned_hours"): "8",
    ("Beta", "2026-03-03", "people_planned"): "1",
    ("Beta", "2026-03-03", "holiday_days"): "1",
}


def as_dict(rows):
    d = {(r["team"], r["date"], r["measure"]): r["value"] for r in rows}
    assert len(d) == len(rows)  # no duplicate keys
    return d


def check_plan(rows, names, tmp_path):
    assert as_dict(rows) == EXPECTED_PLAN
    assert all(r["client"] == "Client One" and r["source"] == "shift_plan" for r in rows)
    assert names == NAMES
    blob = repr(rows)
    for n in NAMES:
        assert n not in blob
    out = tmp_path / "plan.csv"
    write(rows, out)
    text = out.read_text(encoding="utf-8")
    for n in NAMES:
        assert n not in text


def test_shift_plan_header_in_row_1(tmp_path):
    p = plan_book(tmp_path / "a.xlsx", [("2026-03", GRID, 1), ("Codes", [["Code", "Meaning"], ["F", "Early"]], 1)])
    rows, names, notes = read_shift_plan(p, "Client One")
    check_plan(rows, names, tmp_path)
    assert any("'Codes' skipped" in n for n in notes)


def test_shift_plan_header_in_row_3_after_title(tmp_path):
    # title in A1, row 2 empty, header in row 3 (start=3 puts GRID's first row there)
    p = plan_book(tmp_path / "b.xlsx", [("2026-03", GRID, 3)])
    wb = openpyxl.load_workbook(p)
    wb["2026-03"]["A1"] = "Shift plan March 2026"
    wb.save(p)
    rows, names, _ = read_shift_plan(p, "Client One")
    check_plan(rows, names, tmp_path)


def test_shift_plan_two_teams_kept_apart(tmp_path):
    p = plan_book(tmp_path / "c.xlsx", [("M", GRID, 1)])
    rows, _, _ = read_shift_plan(p, "Client One")
    assert {r["team"] for r in rows} == {"Alpha", "Beta"}
    # Alpha total 2 March is 16, not 24 (Beta's 8 is not mixed in)
    assert as_dict(rows)[("Alpha", "2026-03-02", "planned_hours")] == "16"


def one_sheet(tmp_path, rows, start=1, name="x.xlsx"):
    return plan_book(tmp_path / name, [("2026-03", rows, start)])


def test_shift_plan_unknown_code_stops(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2], ["Mia Muster", "Alpha", "Q"]])
    with pytest.raises(ReaderStop) as e:
        read_shift_plan(p, "Client One")
    msg = str(e.value)
    assert "['Q']" in msg and KNOWN in msg


def test_shift_plan_no_header_stops(tmp_path):
    p = one_sheet(tmp_path, [["Person", "Group", D2], ["Mia Muster", "Alpha", "F"]])
    with pytest.raises(ReaderStop, match="no header row"):
        read_shift_plan(p, "Client One")


def test_shift_plan_header_text_not_date_stops(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2, "Monday"], ["Mia Muster", "Alpha", "F", "F"]])
    with pytest.raises(ReaderStop, match="'Monday', not a date"):
        read_shift_plan(p, "Client One")


def test_shift_plan_person_without_team_stops(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2], ["Mia Muster", None, "F"]])
    with pytest.raises(ReaderStop, match="has no team"):
        read_shift_plan(p, "Client One")


def test_shift_plan_planned_twice_in_two_sheets_stops(tmp_path):
    rows = [["Name", "Team", D2], ["Mia Muster", "Alpha", "F"]]
    p = plan_book(tmp_path / "t.xlsx", [("Week1", rows, 1), ("Week2", rows, 1)])
    with pytest.raises(ReaderStop, match="planned twice"):
        read_shift_plan(p, "Client One")


# ------------------------------------------------------------------------------------------------ timesheets

TS_HEADER = ["Employee", "Date", "Customer", "Team", "Hours", "Overtime", "Comment"]


def ts_file(tmp_path, rows, header=TS_HEADER, name="ts.csv"):
    p = tmp_path / name
    with open(p, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([header] + rows)
    return p


def test_timesheets_sums_and_privacy(tmp_path):
    p = ts_file(tmp_path, [
        ["Mia Muster", "02.03.2026", "Alpha", "Desk", "4", "N", "SECRETNOTE abc"],
        ["Mia Muster", "02.03.2026", "Alpha", "Desk", "3.75", "Y", "x"],
        ["Ben Beispiel", "02.03.2026", "Alpha", "Desk", "8", "N", ""],
        ["Ben Beispiel", "03.03.2026", "Alpha", "Desk", "7.75", "N", ""],
        ["Cara Test", "02.03.2026", "Beta", "Ops", "6.5", "Y", ""],
    ])
    rows, names, _ = read_timesheets(p)
    got = {(r["client"], r["team"], r["date"], r["measure"]): float(r["value"]) for r in rows}
    # Alpha/Desk 2 March: 4 + 3.75 + 8 = 15.75 booked, overtime only the 3.75 row (also inside booked).
    # 3 March: 7.75 (quarter hours exact), no overtime row. Beta/Ops 2 March: 6.5 booked and 6.5 overtime.
    assert got == {
        ("Alpha", "Desk", "2026-03-02", "booked_hours"): 15.75,
        ("Alpha", "Desk", "2026-03-02", "overtime_hours"): 3.75,
        ("Alpha", "Desk", "2026-03-03", "booked_hours"): 7.75,
        ("Beta", "Ops", "2026-03-02", "booked_hours"): 6.5,
        ("Beta", "Ops", "2026-03-02", "overtime_hours"): 6.5,
    }
    assert all(r["source"] == "timesheets" for r in rows)
    assert names == {"Mia Muster", "Ben Beispiel", "Cara Test"}
    blob = repr(rows)
    for n in names | {"SECRETNOTE"}:
        assert n not in blob
    out = tmp_path / "o.csv"
    write(rows, out)
    text = out.read_text(encoding="utf-8")
    assert "Mia" not in text and "SECRETNOTE" not in text


GOOD = ["Mia Muster", "02.03.2026", "Alpha", "Desk", "8", "N", ""]


def with_(**kw):
    idx = {"emp": 0, "date": 1, "client": 2, "team": 3, "hours": 4, "ot": 5}
    r = list(GOOD)
    for k, v in kw.items():
        r[idx[k]] = v
    return r


def test_timesheets_missing_column_stops(tmp_path):
    header = [h for h in TS_HEADER if h != "Hours"]
    p = ts_file(tmp_path, [["Mia Muster", "02.03.2026", "Alpha", "Desk", "N", ""]], header=header)
    with pytest.raises(ReaderStop, match=re.escape("missing column(s) ['Hours']")):
        read_timesheets(p)


def test_timesheets_bad_date_stops(tmp_path):
    p = ts_file(tmp_path, [with_(date="2026-03-02")])
    with pytest.raises(ReaderStop, match="date '2026-03-02'"):
        read_timesheets(p)


@pytest.mark.parametrize("bad", ["abc", "-1", "25", "7,5"])
def test_timesheets_bad_hours_stop(tmp_path, bad):
    p = ts_file(tmp_path, [with_(hours=bad)])
    with pytest.raises(ReaderStop, match=f"hours '{bad}'"):
        read_timesheets(p)


def test_timesheets_bad_overtime_stops(tmp_path):
    p = ts_file(tmp_path, [with_(ot="yes")])
    with pytest.raises(ReaderStop, match="overtime 'yes'"):
        read_timesheets(p)


def test_timesheets_wrong_cell_count_stops(tmp_path):
    p = ts_file(tmp_path, [["Mia Muster", "02.03.2026", "Alpha", "Desk", "8"]])
    with pytest.raises(ReaderStop, match="5 cells, header has 7"):
        read_timesheets(p)


def test_timesheets_blank_customer_stops(tmp_path):
    p = ts_file(tmp_path, [with_(client="")])
    with pytest.raises(ReaderStop, match="client or team is blank"):
        read_timesheets(p)


def test_timesheets_comma_decimal_mapping(tmp_path):
    mapping = {
        "delimiter": ",", "encoding": "utf-8-sig", "date_format": "%d.%m.%Y", "decimal": ",",
        "columns": {"person": "Employee", "date": "Date", "client": "Customer", "team": "Team", "hours": "Hours",
                    "overtime": "Overtime"},
        "overtime_values": {"Y": True, "N": False}, "person_columns": ["Employee"],
    }
    p = ts_file(tmp_path, [with_(hours="7,5")])  # csv module quotes the comma
    rows, _, _ = read_timesheets(p, mapping=mapping)
    # one booking of 7,5 h = 7.5 booked, no overtime
    assert [(r["measure"], float(r["value"])) for r in rows] == [("booked_hours", 7.5)]


# ------------------------------------------------------------------------------------------------ figures

def row(client, team, date, measure, value, source):
    return {"client": client, "team": team, "date": date, "measure": measure, "value": value, "source": source}


def combined(tmp_path):
    P, T = "shift_plan", "timesheets"
    rows = [
        row("Alpha", "Desk", "2026-03-02", "planned_hours", "16", P),
        row("Alpha", "Desk", "2026-03-02", "people_planned", "2", P),
        row("Alpha", "Desk", "2026-03-03", "planned_hours", "8", P),
        row("Alpha", "Desk", "2026-03-03", "vacation_days", "1", P),
        row("Alpha", "Ops", "2026-03-02", "planned_hours", "8", P),
        row("Alpha", "Ops", "2026-03-02", "sick_days", "1", P),
        row("Alpha", "Ops", "2026-03-03", "holiday_days", "1", P),
        row("Alpha", "Desk", "2026-03-02", "booked_hours", "15.75", T),
        row("Alpha", "Desk", "2026-03-02", "overtime_hours", "3.75", T),
        row("Alpha", "Desk", "2026-03-03", "booked_hours", "7.75", T),
        row("Alpha", "Desk", "2026-04-01", "planned_hours", "8", P),   # April: plan only
        row("Beta", "Desk", "2026-03-02", "booked_hours", "100", T),   # other client, must not leak
    ]
    p = tmp_path / "hours.csv"
    write(rows, p)
    return p


def test_hours_month_totals_and_teams(tmp_path):
    df, rows = hours_figures.load(combined(tmp_path))
    r = hours_figures.hours_month(df, rows, "Alpha", "2026-03")
    # Totals: planned 16+8+8 = 32; vacation 1; sick 1; holiday 1; booked 15.75+7.75 = 23.5; overtime 3.75.
    assert (r["planned_hours"], r["vacation_days"], r["sick_days"], r["holiday_days"]) == (32.0, 1.0, 1.0, 1.0)
    assert (r["booked_hours"], r["overtime_hours"]) == (23.5, 3.75)
    # Desk: planned 24, vacation 1, no sick/holiday rows (0.0, plan exists), booked 23.5, overtime 3.75.
    assert r["by_team"]["Desk"] == {"planned_hours": 24.0, "vacation_days": 1.0, "sick_days": 0.0,
                                    "holiday_days": 0.0, "booked_hours": 23.5, "overtime_hours": 3.75}
    # Ops: plan only, other team has bookings -> booked 0.0 not None.
    assert r["by_team"]["Ops"] == {"planned_hours": 8.0, "vacation_days": 0.0, "sick_days": 1.0,
                                   "holiday_days": 1.0, "booked_hours": 0.0, "overtime_hours": 0.0}
    assert (r["client"], r["month"]) == ("Alpha", "2026-03")


def test_hours_month_plan_only_gives_none_for_booked(tmp_path):
    df, rows = hours_figures.load(combined(tmp_path))
    r = hours_figures.hours_month(df, rows, "Alpha", "2026-04")
    assert r["booked_hours"] is None and r["overtime_hours"] is None
    assert r["planned_hours"] == 8.0 and r["vacation_days"] == 0.0
    assert r["by_team"]["Desk"]["booked_hours"] is None and r["by_team"]["Desk"]["planned_hours"] == 8.0


def test_hours_month_nothing_gives_all_none(tmp_path):
    df, rows = hours_figures.load(combined(tmp_path))
    r = hours_figures.hours_month(df, rows, "Alpha", "2026-05")
    for k in ("planned_hours", "vacation_days", "sick_days", "holiday_days", "booked_hours", "overtime_hours"):
        assert r[k] is None
    assert r["by_team"] == {}


def test_hours_month_double_check_catches_changed_value(tmp_path, monkeypatch):
    df, rows = hours_figures.load(combined(tmp_path))
    real = hours_figures._b

    def broken(*a, **k):
        out = real(*a, **k)
        out["booked_hours"] += 1.0
        return out

    monkeypatch.setattr(hours_figures, "_b", broken)
    with pytest.raises(FigureMismatch):
        hours_figures.hours_month(df, rows, "Alpha", "2026-03")


def test_hours_month_overtime_more_than_booked_stops(tmp_path):
    p = tmp_path / "bad.csv"
    write([row("Alpha", "Desk", "2026-03-02", "booked_hours", "5", "timesheets"),
           row("Alpha", "Desk", "2026-03-02", "overtime_hours", "6", "timesheets")], p)
    df, rows = hours_figures.load(p)
    with pytest.raises(FigureMismatch, match="overtime"):
        hours_figures.hours_month(df, rows, "Alpha", "2026-03")


def test_columns_constant_matches_written_header(tmp_path):
    p = tmp_path / "h.csv"
    write([], p)
    assert p.read_text(encoding="utf-8").strip() == ",".join(HOURS_COLUMNS)
