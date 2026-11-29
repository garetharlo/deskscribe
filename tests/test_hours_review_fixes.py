"""Tests for the 8 faults the Day 4 checker review found in the hours readers. Made-up people only."""
from datetime import datetime

import openpyxl
import pytest

from servicebrief.readers.hours import read_shift_plan, read_timesheets
from servicebrief.readers.mapped import ReaderStop
from tests.test_hours import D2, D3, GOOD, one_sheet, plan_book, ts_file, with_


# 1. Hidden sheets
def test_hidden_sheet_stops(tmp_path):
    p = tmp_path / "h.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "2026-03"
    for r in [["Name", "Team", D2], ["Mia Muster", "Alpha", "F"]]:
        ws.append(r)
    old = wb.create_sheet("2026-03 old")
    for r in [["Name", "Team", D3], ["Ben Beispiel", "Alpha", "F"]]:
        old.append(r)
    old.sheet_state = "hidden"
    wb.save(p)
    with pytest.raises(ReaderStop, match="is hidden"):
        read_shift_plan(p, "Client One")


# 2. Code under a column without a date (merged header)
def test_code_under_undated_column_stops(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2, None], ["Mia Muster", "Alpha", "F", "F"]])
    with pytest.raises(ReaderStop, match="no date in the header"):
        read_shift_plan(p, "Client One")


def test_empty_undated_column_is_fine(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2, None], ["Mia Muster", "Alpha", "F", None]])
    rows, _, _ = read_shift_plan(p, "Client One")
    assert {(r["measure"], r["value"]) for r in rows} == {("planned_hours", "8"), ("people_planned", "1")}


# 3. One sheet spanning two months, or the same date twice
def test_sheet_spanning_two_months_stops(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", datetime(2026, 3, 31), datetime(2026, 4, 1)],
                             ["Mia Muster", "Alpha", "F", "F"]])
    with pytest.raises(ReaderStop, match="one sheet must be one month"):
        read_shift_plan(p, "Client One")


def test_duplicate_header_date_stops(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2, D2], ["Mia Muster", "Alpha", "F", None]])
    with pytest.raises(ReaderStop, match="same date appears twice"):
        read_shift_plan(p, "Client One")


# 4. A row with a deleted name (or a person called like a total label) but with codes
def test_row_without_name_but_with_codes_stops(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2], ["Mia Muster", "Alpha", "F"], [None, "Alpha", "F"]])
    with pytest.raises(ReaderStop, match="not a person row"):
        read_shift_plan(p, "Client One")


def test_total_row_with_plain_codes_stops(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2], ["Mia Muster", "Alpha", "F"], ["Total", None, "F"]])
    with pytest.raises(ReaderStop, match="not a person row"):
        read_shift_plan(p, "Client One")


def test_total_row_with_formulas_is_skipped(tmp_path):
    p = one_sheet(tmp_path, [["Name", "Team", D2], ["Mia Muster", "Alpha", "F"], ["Total", None, "=COUNTA(C2)"]])
    rows, _, _ = read_shift_plan(p, "Client One")
    assert any(r["measure"] == "planned_hours" and r["value"] == "8" for r in rows)


# 5. Rounding: booked minutes must not be rounded away
def test_twenty_minutes_kept_to_six_decimals(tmp_path):
    # 20 minutes = 0.333333 h; 4-decimal rounding would have written 0.3333 and lost about a second per booking.
    p = ts_file(tmp_path, [with_(hours="0.333333")])
    rows, _, _ = read_timesheets(p)
    assert [r["value"] for r in rows if r["measure"] == "booked_hours"] == ["0.333333"]


# 6. Bookings outside the file's months
def test_lone_booking_years_away_stops(tmp_path):
    p = ts_file(tmp_path, [GOOD, with_(date="02.03.2020")])
    with pytest.raises(ReaderStop, match="bookings jump from 2020-03 to 2026-03"):
        read_timesheets(p)


def test_neighbouring_months_are_fine(tmp_path):
    p = ts_file(tmp_path, [GOOD, with_(date="27.02.2026"), with_(date="01.04.2026")])
    rows, _, _ = read_timesheets(p)
    assert {r["date"][:7] for r in rows} == {"2026-02", "2026-03", "2026-04"}


def test_expected_months_stops_on_other_month(tmp_path):
    p = ts_file(tmp_path, [GOOD, with_(date="01.04.2026")])
    with pytest.raises(ReaderStop, match="outside the expected months"):
        read_timesheets(p, expected_months={"2026-03"})


# 7. Customer spelling that differs from the ticket client
def test_unknown_customer_stops_and_names_it(tmp_path):
    p = ts_file(tmp_path, [GOOD, with_(client="Alpha AG")])
    with pytest.raises(ReaderStop) as e:
        read_timesheets(p, known_clients={"Alpha"})
    assert "'Alpha AG'" in str(e.value) and "client_aliases" in str(e.value)


def test_alias_and_extra_spaces_map_to_ticket_client(tmp_path):
    p = ts_file(tmp_path, [GOOD, with_(client="  Alpha   AG "), with_(client="Alpha Ltd")])
    rows, _, _ = read_timesheets(p, known_clients={"Alpha"}, client_aliases={"Alpha AG": "Alpha", "Alpha Ltd": "Alpha"})
    booked = [r for r in rows if r["measure"] == "booked_hours"]
    assert [(r["client"], r["value"]) for r in booked] == [("Alpha", "24")]


# 8. Exact duplicate bookings: counted, with a note
def test_duplicate_bookings_counted_with_note(tmp_path):
    p = ts_file(tmp_path, [GOOD, GOOD, with_(hours="2")])
    rows, _, notes = read_timesheets(p)
    booked = [r for r in rows if r["measure"] == "booked_hours"]
    assert booked[0]["value"] == "18"
    assert any("1 booking row(s) are exact copies" in n for n in notes)


def test_no_duplicate_note_when_none(tmp_path):
    p = ts_file(tmp_path, [GOOD, with_(hours="2")])
    _, _, notes = read_timesheets(p)
    assert not any("exact copies" in n for n in notes)
