"""Tests for synthetic shift plans and timesheets (tools/make_demo_hours.py and --hours)."""
from __future__ import annotations

import calendar
import csv
from datetime import date, datetime
import json
from pathlib import Path
import re
import statistics

import openpyxl
from openpyxl.utils import get_column_letter
import pytest

from tools.make_demo_data import CLIENTS, STAFF_NAMES_BY_CLIENT, main, swiss_holidays
from tools.make_demo_hours import (
    ACTIVITIES,
    CODE_HOURS,
    CODE_ORDER,
    SHIFT_CODES,
    TEAM_SIZE_BY_CLIENT,
    TIMESHEET_COLUMNS,
    WORK_CODES,
    client_slug,
)

EXPECTED_MONTHS = [
    "2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04",
    "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11",
]

SWISS_DATE_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")


def _as_date(value: object) -> date:
    """Convert an openpyxl date/datetime cell value to a plain date, asserting it is not text."""
    assert isinstance(value, (date, datetime)), f"expected Excel date/datetime, got {type(value).__name__}: {value!r}"
    return value.date() if isinstance(value, datetime) else value


def _find_header_row(ws) -> int:
    """Locate the header row ('Name' in col A) on a month sheet (row 1 or row 3)."""
    for row_idx in range(1, min(ws.max_row, 10) + 1):
        if ws.cell(row=row_idx, column=1).value == "Name":
            return row_idx
    raise AssertionError(f"Could not find 'Name' header row in sheet {ws.title!r}")


def _extract_workbook_values(xlsx_path: Path) -> dict[str, list[list[object]]]:
    """Read all sheet names and cell values from a workbook (ignores zip timestamps)."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    try:
        out: dict[str, list[list[object]]] = {}
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows: list[list[object]] = []
            for row in ws.iter_rows(values_only=True):
                rows.append(list(row))
            out[sheet_name] = rows
        return out
    finally:
        wb.close()


def _recount_shift_plan(xlsx_path: Path) -> tuple[dict[str, dict], dict[tuple[str, str, date], str | None]]:
    """Independently recount a shift-plan workbook from cell values and its Codes sheet."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    try:
        # Read code -> (hours, kind) from Codes sheet.
        codes_ws = wb["Codes"]
        code_hours: dict[str, float] = {}
        work_codes: set[str] = set()
        for row_idx in range(2, codes_ws.max_row + 1):
            code = codes_ws.cell(row=row_idx, column=1).value
            hours = codes_ws.cell(row=row_idx, column=3).value
            kind = codes_ws.cell(row=row_idx, column=4).value
            if code is not None:
                code_hours[str(code)] = float(hours)
                if kind == "work":
                    work_codes.add(str(code))

        recount: dict[str, dict] = {}
        grid_lookup: dict[tuple[str, str, date], str | None] = {}

        for sheet_name in wb.sheetnames:
            if sheet_name == "Codes":
                continue
            ws = wb[sheet_name]
            header_row = _find_header_row(ws)

            # Collect day dates across columns starting at col 3.
            day_cols: list[tuple[int, date]] = []
            for col_idx in range(3, ws.max_column + 1):
                val = ws.cell(row=header_row, column=col_idx).value
                if val is None:
                    break
                day_cols.append((col_idx, _as_date(val)))

            days_by_code = {c: 0 for c in code_hours}
            planned_work_hours = 0.0
            people_in_plan = 0

            for row_idx in range(header_row + 1, ws.max_row + 1):
                name_val = ws.cell(row=row_idx, column=1).value
                if name_val is None or str(name_val).strip() == "":
                    continue
                if str(name_val).strip() == "Total":
                    break
                team_val = str(ws.cell(row=row_idx, column=2).value or "")
                person_name = str(name_val)

                has_any_code = False
                for col_idx, day_date in day_cols:
                    raw = ws.cell(row=row_idx, column=col_idx).value
                    if raw is None or str(raw).strip() == "":
                        grid_lookup[(person_name, team_val, day_date)] = None
                        continue
                    code_str = str(raw).strip()
                    assert code_str in code_hours, f"Unknown code {code_str!r} in {xlsx_path.name}:{sheet_name}"
                    days_by_code[code_str] += 1
                    if code_str in work_codes:
                        planned_work_hours += code_hours[code_str]
                    has_any_code = True
                    grid_lookup[(person_name, team_val, day_date)] = code_str

                if has_any_code:
                    people_in_plan += 1

            recount[sheet_name] = {
                "planned_work_hours": round(planned_work_hours, 2),
                "planned_days_by_code": days_by_code,
                "people_in_plan": people_in_plan,
            }

        return recount, grid_lookup
    finally:
        wb.close()


@pytest.fixture(scope="module")
def hours_run(tmp_path_factory):
    """Generate a full 13-month dataset with --hours enabled (--scale 0.1 for fast tickets)."""
    out_dir = tmp_path_factory.mktemp("demo_hours")
    rc = main(["--out", str(out_dir), "--seed", "7", "--months", "13", "--scale", "0.1", "--hours"])
    assert rc == 0

    hours_key = json.loads((out_dir / "hours_answer_key.json").read_text(encoding="utf-8"))
    staff_names = [
        line.strip()
        for line in (out_dir / "staff_names.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    with open(out_dir / "timesheets.csv", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        ts_header = list(reader.fieldnames or [])
        ts_rows = list(reader)

    return {
        "out_dir": out_dir,
        "hours_key": hours_key,
        "staff_names": staff_names,
        "ts_header": ts_header,
        "ts_rows": ts_rows,
    }


def test_existing_outputs_byte_identical_with_hours_on_and_off(tmp_path, hours_run):
    dir_off = tmp_path / "hours_off"
    rc = main(["--out", str(dir_off), "--seed", "7", "--months", "13", "--scale", "0.1"])
    assert rc == 0

    base_files = {"tickets.csv", "answer_key.json", "staff_names.txt", "README.md"}
    hours_files = {
        "shift_plan_veltora.xlsx",
        "shift_plan_lindenquell.xlsx",
        "shift_plan_brisenwerk.xlsx",
        "timesheets.csv",
        "hours_answer_key.json",
    }

    # With --hours off, no hours files are created.
    assert {p.name for p in dir_off.iterdir()} == base_files

    # With --hours on, all expected hours files are created alongside existing outputs.
    dir_on: Path = hours_run["out_dir"]
    assert {p.name for p in dir_on.iterdir()} == (base_files | hours_files)

    # Every existing output file stays byte-identical whether --hours is off or on.
    for fname in base_files:
        assert (dir_off / fname).read_bytes() == (dir_on / fname).read_bytes(), (
            f"{fname} changed when --hours was enabled"
        )


def test_workbooks_structure_dates_codes_and_clutter(hours_run):
    out_dir: Path = hours_run["out_dir"]
    expected_codes = set(CODE_ORDER)

    for client in CLIENTS:
        client_name = client["name"]
        slug = client_slug(client_name)
        xlsx_path = out_dir / f"shift_plan_{slug}.xlsx"
        assert xlsx_path.is_file()

        wb = openpyxl.load_workbook(xlsx_path, data_only=False)
        try:
            assert wb.sheetnames == EXPECTED_MONTHS + ["Codes"]

            # Verify Codes sheet columns and exact 8 shift codes.
            codes_ws = wb["Codes"]
            codes_header = [codes_ws.cell(row=1, column=c).value for c in range(1, 5)]
            assert codes_header == ["Code", "Meaning", "Hours", "Kind"]
            code_rows = [
                (
                    codes_ws.cell(row=r, column=1).value,
                    codes_ws.cell(row=r, column=2).value,
                    float(codes_ws.cell(row=r, column=3).value),
                    codes_ws.cell(row=r, column=4).value,
                )
                for r in range(2, codes_ws.max_row + 1)
            ]
            assert [(c, h, k) for c, _, h, k in code_rows] == [(c, h, k) for c, _, h, k in SHIFT_CODES]
            assert all(isinstance(meaning, str) and len(meaning) > 0 for _, meaning, _, _ in code_rows)

            title_row_sheets: list[str] = []
            plain_header_sheets: list[str] = []
            allowed_staff = set(STAFF_NAMES_BY_CLIENT[client_name])
            expected_team_size = TEAM_SIZE_BY_CLIENT[client_name]

            for month_key in EXPECTED_MONTHS:
                ws = wb[month_key]
                year, month_num = map(int, month_key.split("-"))
                num_days = calendar.monthrange(year, month_num)[1]

                header_row = _find_header_row(ws)
                if header_row == 3:
                    title_row_sheets.append(month_key)
                    title_val = ws.cell(row=1, column=1).value
                    assert isinstance(title_val, str) and title_val.startswith("Shift plan Veltora - ")
                    # Row 2 must be empty between title and header.
                    assert all(ws.cell(row=2, column=c).value is None for c in range(1, 3 + num_days))
                    if month_key == "2026-03":
                        assert title_val == "Shift plan Veltora - March 2026"
                else:
                    assert header_row == 1
                    plain_header_sheets.append(month_key)

                # Header row: Name, Team, then real Excel date cells for every day of the month.
                assert ws.cell(row=header_row, column=1).value == "Name"
                assert ws.cell(row=header_row, column=2).value == "Team"
                for d in range(1, num_days + 1):
                    cell = ws.cell(row=header_row, column=2 + d)
                    assert cell.is_date, f"Header cell {cell.coordinate} in {slug}:{month_key} is not an Excel date"
                    assert _as_date(cell.value) == date(year, month_num, d)

                # Person rows: exact team size, known staff names, valid teams, only known shift codes or blank.
                first_person_row = header_row + 1
                last_person_row = header_row + expected_team_size
                teams_seen: list[str] = []
                names_seen: list[str] = []

                for row_idx in range(first_person_row, last_person_row + 1):
                    person_name = ws.cell(row=row_idx, column=1).value
                    team_name = ws.cell(row=row_idx, column=2).value
                    assert person_name in allowed_staff
                    assert team_name in {"Service Desk", "2nd Level"}
                    names_seen.append(person_name)
                    teams_seen.append(team_name)

                    for d in range(1, num_days + 1):
                        val = ws.cell(row=row_idx, column=2 + d).value
                        if val is not None:
                            assert val in expected_codes, f"Unexpected shift code {val!r} in {slug}:{month_key}"

                assert len(set(names_seen)) == expected_team_size
                second_level_share = teams_seen.count("2nd Level") / expected_team_size
                assert 0.20 <= second_level_share <= 0.45

                # Two empty rows followed by a Total row with =COUNTA(...) formulas.
                for empty_r in (last_person_row + 1, last_person_row + 2):
                    assert all(ws.cell(row=empty_r, column=c).value is None for c in range(1, 3 + num_days))

                total_row = last_person_row + 3
                assert ws.cell(row=total_row, column=1).value == "Total"
                for d in range(1, num_days + 1):
                    col_idx = 2 + d
                    col_letter = get_column_letter(col_idx)
                    expected_formula = f"=COUNTA({col_letter}{first_person_row}:{col_letter}{last_person_row})"
                    assert ws.cell(row=total_row, column=col_idx).value == expected_formula

            # Title-row clutter appears on some sheets for Veltora only; other clients always use row 1.
            if client_name == "Veltora Metallbau AG":
                assert len(title_row_sheets) >= 2
                assert len(plain_header_sheets) >= 2
                assert "2026-03" in title_row_sheets
            else:
                assert title_row_sheets == []
        finally:
            wb.close()


def test_answer_key_equals_simple_recount(hours_run):
    out_dir: Path = hours_run["out_dir"]
    hours_key = hours_run["hours_key"]
    ts_rows = hours_run["ts_rows"]
    staff_names = hours_run["staff_names"]

    assert hours_key["months"] == EXPECTED_MONTHS
    assert hours_key["timesheets_missing"] == [["Lindenquell Versand GmbH", "2026-08"]]

    # 1. Recount all three workbooks.
    recounted_clients: dict[str, dict[str, dict]] = {}
    for client in CLIENTS:
        client_name = client["name"]
        xlsx_path = out_dir / f"shift_plan_{client_slug(client_name)}.xlsx"
        planned_recount, _ = _recount_shift_plan(xlsx_path)
        recounted_clients[client_name] = {
            m: {
                "planned_work_hours": planned_recount[m]["planned_work_hours"],
                "planned_days_by_code": planned_recount[m]["planned_days_by_code"],
                "people_in_plan": planned_recount[m]["people_in_plan"],
                "booked_hours": 0.0,
                "overtime_hours": 0.0,
                "booked_rows": 0,
            }
            for m in EXPECTED_MONTHS
        }

    # 2. Recount timesheets.csv and detect seeded staff-name leaks in Comment (header = row 1).
    staff_re = re.compile("|".join(re.escape(n) for n in staff_names))
    found_leaks: list[int] = []

    for row_num, row in enumerate(ts_rows, start=2):
        match = SWISS_DATE_RE.match(row["Date"])
        assert match is not None, f"Invalid Swiss date {row['Date']!r} at row {row_num}"
        day_s, month_s, year_s = match.groups()
        month_key = f"{year_s}-{month_s}"

        hrs = float(row["Hours"])
        bucket = recounted_clients[row["Customer"]][month_key]
        bucket["booked_hours"] = round(bucket["booked_hours"] + hrs, 2)
        if row["Overtime"] == "Y":
            bucket["overtime_hours"] = round(bucket["overtime_hours"] + hrs, 2)
        bucket["booked_rows"] += 1

        if staff_re.search(row["Comment"]):
            found_leaks.append(row_num)

    assert hours_key["clients"] == recounted_clients
    assert hours_key["seeded_name_leaks"] == found_leaks
    assert len(found_leaks) >= 20
    leak_rate = len(found_leaks) / len(ts_rows)
    assert 0.0015 <= leak_rate <= 0.012


def test_timesheets_format_employees_and_plan_alignment(hours_run):
    out_dir: Path = hours_run["out_dir"]
    ts_header = hours_run["ts_header"]
    ts_rows = hours_run["ts_rows"]
    bad_month_by_client = {c["name"]: c["bad_month"] for c in CLIENTS}

    assert ts_header == TIMESHEET_COLUMNS
    assert len(ts_rows) > 10000

    # Load all shift plan grids to cross-check booked days against planned codes.
    plan_by_client: dict[str, dict[tuple[str, str, date], str | None]] = {}
    for client in CLIENTS:
        client_name = client["name"]
        _, grid_lookup = _recount_shift_plan(out_dir / f"shift_plan_{client_slug(client_name)}.xlsx")
        plan_by_client[client_name] = grid_lookup

    activities_seen: set[str] = set()
    overtime_seen: set[str] = set()
    daily_regular_hours: dict[tuple[str, str, date], float] = {}
    daily_row_counts: dict[tuple[str, str, date], int] = {}
    daily_planned_hours: dict[tuple[str, str, date], float] = {}

    for row in ts_rows:
        customer = row["Customer"]
        employee = row["Employee"]
        team = row["Team"]
        assert customer in STAFF_NAMES_BY_CLIENT
        assert employee in STAFF_NAMES_BY_CLIENT[customer]
        assert team in {"Service Desk", "2nd Level"}
        assert row["Employee ID"].startswith("EMP-")

        match = SWISS_DATE_RE.match(row["Date"])
        assert match is not None
        day_date = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))

        activity = row["Activity"]
        assert activity in ACTIVITIES
        activities_seen.add(activity)

        ot = row["Overtime"]
        assert ot in {"Y", "N"}
        overtime_seen.add(ot)

        # Hours must be dot-decimal positive quarter hours.
        assert "." in row["Hours"] and "," not in row["Hours"]
        hrs = float(row["Hours"])
        assert hrs > 0
        assert abs(hrs * 4 - round(hrs * 4)) < 1e-9, f"Hours {row['Hours']!r} is not a quarter hour"

        # Every booked day must be a planned work day (never U, K, FT, X, or blank).
        planned_code = plan_by_client[customer][(employee, team, day_date)]
        assert planned_code in WORK_CODES, (
            f"{employee} booked {hrs}h on {day_date} with non-work code {planned_code!r}"
        )

        key = (customer, employee, day_date)
        daily_row_counts[key] = daily_row_counts.get(key, 0) + 1
        daily_planned_hours[key] = CODE_HOURS[planned_code]
        if ot == "N":
            daily_regular_hours[key] = round(daily_regular_hours.get(key, 0.0) + hrs, 2)

    assert activities_seen == set(ACTIVITIES)
    assert overtime_seen == {"Y", "N"}

    # Several rows per person-day (regular days split into 2-3 activities).
    assert statistics.mean(daily_row_counts.values()) >= 2.0

    # On non-bad-month work days, regular booked hours stay within plan +/- 0.5h.
    for (customer, employee, day_date), reg_hrs in daily_regular_hours.items():
        month_key = f"{day_date.year:04d}-{day_date.month:02d}"
        if month_key == bad_month_by_client[customer]:
            continue
        plan_hrs = daily_planned_hours[(customer, employee, day_date)]
        assert abs(reg_hrs - plan_hrs) <= 0.5 + 1e-9, (
            f"{customer} {employee} {day_date}: regular {reg_hrs}h vs plan {plan_hrs}h"
        )


def test_realistic_patterns_visible(hours_run):
    out_dir: Path = hours_run["out_dir"]
    hours_key = hours_run["hours_key"]
    ts_rows = hours_run["ts_rows"]
    clients_data = hours_key["clients"]

    # 1. Missing Lindenquell 2026-08 ("blank is not zero"): shift plan has hours, timesheets have 0 rows.
    linden_aug = clients_data["Lindenquell Versand GmbH"]["2026-08"]
    assert linden_aug["planned_work_hours"] > 0
    assert linden_aug["booked_rows"] == 0
    assert linden_aug["booked_hours"] == 0.0
    assert linden_aug["overtime_hours"] == 0.0
    assert not any(
        r["Customer"] == "Lindenquell Versand GmbH" and r["Date"].endswith(".08.2026")
        for r in ts_rows
    )
    for client in CLIENTS:
        cname = client["name"]
        for m in EXPECTED_MONTHS:
            if (cname, m) == ("Lindenquell Versand GmbH", "2026-08"):
                continue
            assert clients_data[cname][m]["booked_rows"] > 0

    # 2. Bad-month overtime spike for every client.
    for client in CLIENTS:
        cname = client["name"]
        bad_m = client["bad_month"]
        bad_ot = clients_data[cname][bad_m]["overtime_hours"]
        other_ots = [
            clients_data[cname][m]["overtime_hours"]
            for m in EXPECTED_MONTHS
            if m != bad_m and (cname, m) != ("Lindenquell Versand GmbH", "2026-08")
        ]
        assert bad_ot > 25.0
        assert bad_ot > statistics.mean(other_ots) * 5.0

    # 3. Summer (July-August) and Christmas (December) vacations heavier than baseline months.
    u_by_month = {
        m: sum(clients_data[c["name"]][m]["planned_days_by_code"]["U"] for c in CLIENTS)
        for m in EXPECTED_MONTHS
    }
    summer_avg_u = statistics.mean([u_by_month["2026-07"], u_by_month["2026-08"]])
    dec_u = u_by_month["2025-12"]
    baseline_months = ["2025-11", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06", "2026-09", "2026-10", "2026-11"]
    baseline_avg_u = statistics.mean([u_by_month[m] for m in baseline_months])
    assert summer_avg_u > baseline_avg_u * 3.0
    assert dec_u > baseline_avg_u * 2.0

    # 4. Sickness ('K') about 3% of work days overall, visibly higher in January and January-February.
    def _sick_rate(months_subset: list[str]) -> float:
        k_days = 0
        work_and_k = 0
        for m in months_subset:
            for c in CLIENTS:
                by_code = clients_data[c["name"]][m]["planned_days_by_code"]
                k_m = by_code["K"]
                w_m = sum(by_code[wc] for wc in WORK_CODES)
                k_days += k_m
                work_and_k += w_m + k_m
        return k_days / work_and_k

    overall_sick = _sick_rate(EXPECTED_MONTHS)
    jan_sick = _sick_rate(["2026-01"])
    jan_feb_sick = _sick_rate(["2026-01", "2026-02"])
    other_sick = _sick_rate([m for m in EXPECTED_MONTHS if m not in {"2026-01", "2026-02"}])
    assert 0.015 <= overall_sick <= 0.055
    assert jan_sick > other_sick * 1.5
    assert jan_feb_sick > other_sick * 1.5

    # 5. Inspect workbooks directly for part-timers ('T'), holidays ('FT'), weekends, and Brisenwerk joiner/leaver.
    holidays = swiss_holidays(2025) | swiss_holidays(2026)

    for client in CLIENTS:
        cname = client["name"]
        _, grid = _recount_shift_plan(out_dir / f"shift_plan_{client_slug(cname)}.xlsx")

        codes_by_person: dict[str, set[str]] = {}
        active_months_by_person: dict[str, set[str]] = {}
        sat_workers_by_day: dict[date, int] = {}

        for (person_name, _, day_date), code in grid.items():
            codes_by_person.setdefault(person_name, set())
            active_months_by_person.setdefault(person_name, set())
            if code is not None:
                codes_by_person[person_name].add(code)
                active_months_by_person[person_name].add(f"{day_date.year:04d}-{day_date.month:02d}")

            # Every active person on a Swiss public holiday gets 'FT'.
            if day_date in holidays and code is not None:
                assert code == "FT", f"{cname} {person_name} on holiday {day_date} had {code!r}"

            # Sundays are never work shifts for any client.
            if day_date.weekday() == 6:
                assert code not in WORK_CODES

            # Saturdays: 1 person on 'M' for Brisenwerk (non-holidays), 0 work codes for other clients.
            if day_date.weekday() == 5 and day_date not in holidays:
                sat_workers_by_day.setdefault(day_date, 0)
                if code in WORK_CODES:
                    assert cname == "Brisenwerk Industrie AG"
                    assert code == "M"
                    sat_workers_by_day[day_date] += 1

        # Exactly two part-timers per client: they have 'T' and never F/M/S.
        part_timers = [p for p, cs in codes_by_person.items() if "T" in cs]
        assert len(part_timers) == 2, f"Expected 2 part-timers for {cname}, got {len(part_timers)}"
        for pt in part_timers:
            assert codes_by_person[pt].isdisjoint({"F", "M", "S"})

        if cname == "Brisenwerk Industrie AG":
            assert sat_workers_by_day
            assert all(cnt == 1 for cnt in sat_workers_by_day.values())

            # One mid-year joiner (empty before May 2026) and one leaver (empty after Aug 2026).
            joiners = [
                p for p, ms in active_months_by_person.items()
                if "2025-11" not in ms and "2026-04" not in ms and "2026-06" in ms and "2026-11" in ms
            ]
            leavers = [
                p for p, ms in active_months_by_person.items()
                if "2025-11" in ms and "2026-07" in ms and "2026-09" not in ms and "2026-11" not in ms
            ]
            assert len(joiners) == 1
            assert len(leavers) == 1
            assert clients_data[cname]["2025-11"]["people_in_plan"] == 19
            assert clients_data[cname]["2026-06"]["people_in_plan"] == 20
            assert clients_data[cname]["2026-11"]["people_in_plan"] == 19
        else:
            assert all(cnt == 0 for cnt in sat_workers_by_day.values())


def test_same_seed_identical_and_different_seed_differs(tmp_path):
    dir_a = tmp_path / "seed_19_a"
    dir_b = tmp_path / "seed_19_b"
    dir_c = tmp_path / "seed_20"

    for out_dir, seed in ((dir_a, "19"), (dir_b, "19"), (dir_c, "20")):
        rc = main(["--out", str(out_dir), "--seed", seed, "--months", "3", "--scale", "0.1", "--hours"])
        assert rc == 0

    # Same seed -> byte-identical CSV and JSON, and cell-value-identical Excel workbooks.
    for fname in ("timesheets.csv", "hours_answer_key.json"):
        assert (dir_a / fname).read_bytes() == (dir_b / fname).read_bytes(), f"{fname} differed for same seed"

    workbooks = ("shift_plan_veltora.xlsx", "shift_plan_lindenquell.xlsx", "shift_plan_brisenwerk.xlsx")
    for wb_name in workbooks:
        assert _extract_workbook_values(dir_a / wb_name) == _extract_workbook_values(dir_b / wb_name), (
            f"{wb_name} cell values differed for same seed"
        )

    # Different seed -> different timesheets, answer key, and shift plans.
    assert (dir_a / "timesheets.csv").read_bytes() != (dir_c / "timesheets.csv").read_bytes()
    assert (dir_a / "hours_answer_key.json").read_bytes() != (dir_c / "hours_answer_key.json").read_bytes()
    assert any(
        _extract_workbook_values(dir_a / wb_name) != _extract_workbook_values(dir_c / wb_name)
        for wb_name in workbooks
    )
