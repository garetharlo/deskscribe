"""Deterministic synthetic shift-plan (XLSX) and timesheet (CSV) generator for DeskScribe.

Uses Python standard library modules plus `openpyxl` only.
All companies, staff names, shift plans, timesheets and figures are completely fictional.
"""
from __future__ import annotations

import calendar
from collections.abc import Sequence
import csv
from dataclasses import dataclass
from datetime import date, timedelta
import json
from pathlib import Path
import random

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

try:
    from tools.make_demo_data import (
        CLIENTS,
        STAFF_NAMES_BY_CLIENT,
        month_range,
        swiss_holidays,
    )
except ImportError:
    from make_demo_data import (  # type: ignore[no-redef]
        CLIENTS,
        STAFF_NAMES_BY_CLIENT,
        month_range,
        swiss_holidays,
    )

# Exact shift codes for the Codes sheet and month grids: (Code, Meaning, Hours, Kind).
SHIFT_CODES: tuple[tuple[str, str, float, str], ...] = (
    ("F", "Early shift (07:00-16:00)", 8.0, "work"),
    ("M", "Middle shift (08:00-17:00)", 8.0, "work"),
    ("S", "Late shift (10:00-19:00)", 8.0, "work"),
    ("T", "Part-time shift", 4.0, "work"),
    ("U", "Vacation", 0.0, "absence"),
    ("K", "Sick", 0.0, "absence"),
    ("FT", "Public holiday", 0.0, "holiday"),
    ("X", "Day off", 0.0, "off"),
)

CODE_ORDER: tuple[str, ...] = tuple(code for code, _, _, _ in SHIFT_CODES)
CODE_HOURS: dict[str, float] = {code: hours for code, _, hours, _ in SHIFT_CODES}
WORK_CODES: frozenset[str] = frozenset(code for code, _, _, kind in SHIFT_CODES if kind == "work")

# Exact column order for timesheets.csv.
TIMESHEET_COLUMNS: list[str] = [
    "Employee",
    "Employee ID",
    "Date",
    "Customer",
    "Team",
    "Activity",
    "Hours",
    "Overtime",
    "Comment",
]

ACTIVITIES: tuple[str, ...] = ("Support", "Meeting", "Training", "Admin")

# Fixed English month names so sheet titles never depend on OS locale.
ENGLISH_MONTH_NAMES: tuple[str, ...] = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

# Team sizes per client (drawn from the front of each client's staff_names.txt list).
TEAM_SIZE_BY_CLIENT: dict[str, int] = {
    "Veltora Metallbau AG": 5,
    "Lindenquell Versand GmbH": 10,
    "Brisenwerk Industrie AG": 20,
}

# For one client only (Veltora), selected sheets carry a title in A1, empty row 2, and header in row 3.
TITLE_ROW_CLIENT = "Veltora Metallbau AG"
TITLE_ROW_MONTHS: frozenset[str] = frozenset({"2026-01", "2026-03", "2026-06", "2026-09"})

# Incomplete timesheet export: Lindenquell 2026-08 is omitted entirely ("blank is not zero").
MISSING_TIMESHEET_MONTHS: tuple[tuple[str, str], ...] = (
    ("Lindenquell Versand GmbH", "2026-08"),
)

# Brisenwerk staffing changes: one mid-year joiner (empty before) and one leaver (empty after).
BRISENWERK_NAME = "Brisenwerk Industrie AG"
BRISENWERK_JOINER_INDEX = 13
BRISENWERK_JOIN_DATE = date(2026, 5, 18)   # Monday
BRISENWERK_LEAVER_INDEX = 19
BRISENWERK_LEAVE_DATE = date(2026, 8, 14)  # Friday

# Short realistic comments with no person names (used on a minority of non-leak rows).
NORMAL_COMMENTS: dict[str, tuple[str, ...]] = {
    "Support": (
        "ticket queue",
        "phone duty",
        "backlog follow-up",
        "escalation check",
        "morning triage",
        "user follow-up",
    ),
    "Support_overtime": (
        "incident response",
        "evening recovery",
        "major outage support",
        "backlog catch-up",
        "after-hours escalation",
    ),
    "Meeting": (
        "daily standup",
        "weekly team sync",
        "service review prep",
        "handover call",
        "problem review",
    ),
    "Training": (
        "security awareness",
        "ITSM tool refresher",
        "knowledge base workshop",
        "process briefing",
    ),
    "Admin": (
        "shift handover notes",
        "KB article update",
        "documentation update",
        "queue housekeeping",
        "time logging",
    ),
}


@dataclass(frozen=True)
class StaffMember:
    """Fictional staff member on a client's delivery team."""

    name: str
    employee_id: str
    team: str
    part_time: bool
    works_friday: bool
    start_date: date | None = None
    end_date: date | None = None

    def is_active(self, day: date) -> bool:
        if self.start_date is not None and day < self.start_date:
            return False
        if self.end_date is not None and day > self.end_date:
            return False
        return True

    def is_scheduled_weekday(self, day: date) -> bool:
        if day.weekday() >= 5:
            return False
        if day.weekday() == 4 and not self.works_friday:
            return False
        return self.is_active(day)


def client_slug(client_name: str) -> str:
    """Return lower-case ASCII letters of the client's short name (e.g. 'Veltora Metallbau AG' -> 'veltora')."""
    first_word = client_name.strip().split()[0]
    slug = "".join(ch for ch in first_word.lower() if ch.isascii() and ch.isalpha())
    if not slug:
        raise ValueError(f"Cannot derive client slug from {client_name!r}")
    return slug


def month_dates(month_key: str) -> list[date]:
    """Return all calendar dates in a 'YYYY-MM' month in order."""
    year_s, month_s = month_key.split("-")
    year, month = int(year_s), int(month_s)
    num_days = calendar.monthrange(year, month)[1]
    return [date(year, month, d) for d in range(1, num_days + 1)]


def build_rosters() -> dict[str, list[StaffMember]]:
    """Build deterministic team rosters for the three demo clients.

    Pattern:
    - Team sizes: Veltora 5, Lindenquell 10, Brisenwerk 20 (from STAFF_NAMES_BY_CLIENT).
    - Teams: mostly Service Desk, ~30% 2nd Level.
    - Two part-timers per client (one Mon-Fri 4h/day, one Mon-Thu 4h/day).
    - Brisenwerk has one mid-year joiner and one mid-year leaver.
    """
    rosters: dict[str, list[StaffMember]] = {}
    emp_seq = 1000

    # Two part-timer indices per client (one Service Desk, one 2nd Level; disjoint from joiner/leaver).
    part_timer_indices_by_client: dict[str, tuple[int, int]] = {
        "Veltora Metallbau AG": (1, 4),
        "Lindenquell Versand GmbH": (2, 8),
        "Brisenwerk Industrie AG": (2, 15),
    }

    for client in CLIENTS:
        client_name = client["name"]
        size = TEAM_SIZE_BY_CLIENT[client_name]
        names = STAFF_NAMES_BY_CLIENT[client_name][:size]
        if len(names) < size:
            raise ValueError(f"Not enough staff names for {client_name!r}: need {size}, got {len(names)}")

        n_second_level = round(size * 0.30)
        sd_count = size - n_second_level
        pt_pair = part_timer_indices_by_client[client_name]

        members: list[StaffMember] = []
        for idx, person_name in enumerate(names):
            emp_seq += 1
            team = "Service Desk" if idx < sd_count else "2nd Level"
            is_pt = idx in pt_pair
            # Second part-timer per client has Fridays off; first part-timer works Mon-Fri 4h/day.
            works_friday = not (idx == pt_pair[1])

            start_d: date | None = None
            end_d: date | None = None
            if client_name == BRISENWERK_NAME:
                if idx == BRISENWERK_JOINER_INDEX:
                    start_d = BRISENWERK_JOIN_DATE
                elif idx == BRISENWERK_LEAVER_INDEX:
                    end_d = BRISENWERK_LEAVE_DATE

            members.append(
                StaffMember(
                    name=person_name,
                    employee_id=f"EMP-{emp_seq}",
                    team=team,
                    part_time=is_pt,
                    works_friday=works_friday,
                    start_date=start_d,
                    end_date=end_d,
                )
            )
        rosters[client_name] = members

    return rosters


def _plan_vacations_for_person(
    rng: random.Random,
    person: StaffMember,
    all_days: Sequence[date],
    holidays: set[date],
) -> set[date]:
    """Choose vacation ('U') dates for one person.

    Pattern:
    - Heavier vacations in July-August (one 1-to-2-week summer block per active person).
    - Heavier vacations around Christmas / New Year (Dec 22 to Jan 2, ~55% of active staff).
    - Light off-peak vacation blocks (1-2 short 2-to-4-day breaks during the rest of the year).
    """
    vacation_days: set[date] = set()
    scheduled_days = [
        d for d in all_days
        if person.is_scheduled_weekday(d) and d not in holidays
    ]
    if not scheduled_days:
        return vacation_days

    # 1. Summer vacation block (July-August): 5 to 10 consecutive scheduled workdays.
    summer_days = [d for d in scheduled_days if d.month in (7, 8)]
    if len(summer_days) >= 5:
        block_len = min(len(summer_days), rng.randint(5, 10))
        start_idx = rng.randint(0, len(summer_days) - block_len)
        vacation_days.update(summer_days[start_idx : start_idx + block_len])

    # 2. Christmas / New Year bridge days (Dec 22 - Jan 2, skipping public holidays).
    christmas_days = [
        d for d in scheduled_days
        if (d.month == 12 and d.day >= 22) or (d.month == 1 and d.day <= 2)
    ]
    if christmas_days and rng.random() < 0.55:
        mode = rng.choice(("pre", "post", "full"))
        if mode == "pre":
            picked = [d for d in christmas_days if d.month == 12 and d.day <= 24]
        elif mode == "post":
            picked = [d for d in christmas_days if (d.month == 12 and d.day >= 29) or d.month == 1]
        else:
            picked = christmas_days
        vacation_days.update(picked)

    # 3. Off-peak short breaks (outside July-August and Christmas window).
    off_peak_days = [
        d for d in scheduled_days
        if d.month not in (7, 8)
        and not ((d.month == 12 and d.day >= 22) or (d.month == 1 and d.day <= 4))
    ]
    if len(off_peak_days) >= 4:
        num_breaks = rng.choice((1, 1, 2))
        for _ in range(num_breaks):
            block_len = min(len(off_peak_days), rng.randint(2, 4))
            start_idx = rng.randint(0, len(off_peak_days) - block_len)
            vacation_days.update(off_peak_days[start_idx : start_idx + block_len])

    return vacation_days


def _pick_weekly_shift(rng: random.Random, team: str) -> str:
    """Pick a full-time weekly shift ('F', 'M', or 'S'); middle shift is most common."""
    r = rng.random()
    if team == "2nd Level":
        if r < 0.15:
            return "F"
        if r < 0.85:
            return "M"
        return "S"
    if r < 0.25:
        return "F"
    if r < 0.75:
        return "M"
    return "S"


def generate_client_shift_plan(
    rng: random.Random,
    client_name: str,
    roster: Sequence[StaffMember],
    all_days: Sequence[date],
    holidays: set[date],
) -> dict[tuple[str, date], str | None]:
    """Generate shift codes for every (person.name, day) cell across all_days.

    Patterns encoded:
    - Inactive days (Brisenwerk joiner before start, leaver after end): empty (None).
    - Swiss public holidays: 'FT' for every active person.
    - Weekends: mostly 'X' (~70%) or empty (~30%), except Brisenwerk has exactly one
      active full-time person on 'M' every non-holiday Saturday.
    - Part-timers: 'T' (4.0h) on their scheduled work weekdays.
    - Vacations ('U'): heavier in July-August and around Christmas.
    - Sickness ('K'): ~3% of scheduled workdays overall, markedly higher in January-February.
    """
    grid: dict[tuple[str, date], str | None] = {}

    # Pre-plan vacation days per person so multi-day blocks are contiguous.
    vacations_by_person: dict[str, set[date]] = {
        person.name: _plan_vacations_for_person(rng, person, all_days, holidays)
        for person in roster
    }

    for person in roster:
        person_vacations = vacations_by_person[person.name]
        sick_until: date | None = None
        current_week_key: tuple[int, int] | None = None
        weekly_shift = "M"

        for day in all_days:
            # Inactive before joining or after leaving -> empty cell (None).
            if not person.is_active(day):
                grid[(person.name, day)] = None
                continue

            # Swiss public holidays apply to all active staff.
            if day in holidays:
                grid[(person.name, day)] = "FT"
                continue

            # Weekends default to day off ('X' or empty cell). Saturday duty for Brisenwerk is applied below.
            if day.weekday() >= 5:
                grid[(person.name, day)] = "X" if rng.random() < 0.70 else None
                continue

            # Scheduled off-day for part-timers who do not work Fridays.
            if not person.is_scheduled_weekday(day):
                grid[(person.name, day)] = "X" if rng.random() < 0.70 else None
                continue

            # Planned vacation.
            if day in person_vacations:
                grid[(person.name, day)] = "U"
                continue

            # Sickness spells: ~7.5-8% in Jan-Feb vs ~2.1% in other months (~3% overall).
            if sick_until is not None and day <= sick_until:
                grid[(person.name, day)] = "K"
                continue

            p_sick_start = 0.055 if day.month in (1, 2) else 0.0145
            if rng.random() < p_sick_start:
                spell_days = rng.choices((1, 2, 3), weights=(55, 30, 15), k=1)[0]
                sick_until = day + timedelta(days=spell_days - 1)
                grid[(person.name, day)] = "K"
                continue

            # Normal work day: part-timers work 'T'; full-timers rotate 'F'/'M'/'S' by ISO week.
            if person.part_time:
                grid[(person.name, day)] = "T"
            else:
                iso_cal = day.isocalendar()
                wk_key = (iso_cal[0], iso_cal[1])
                if wk_key != current_week_key:
                    weekly_shift = _pick_weekly_shift(rng, person.team)
                    current_week_key = wk_key
                grid[(person.name, day)] = weekly_shift

    # Brisenwerk-only pattern: one active full-time person covers Saturday on 'M' (non-holiday Saturdays).
    if client_name == BRISENWERK_NAME:
        full_timers = [p for p in roster if not p.part_time]
        sat_cursor = 0
        for day in all_days:
            if day.weekday() != 5 or day in holidays:
                continue
            prev_friday = day - timedelta(days=1)
            # Prefer active full-timers who were not on vacation or sick on Friday.
            eligible = [
                p for p in full_timers
                if p.is_active(day)
                and grid.get((p.name, prev_friday)) not in ("U", "K")
            ]
            if not eligible:
                eligible = [p for p in full_timers if p.is_active(day)]
            if eligible:
                chosen = eligible[sat_cursor % len(eligible)]
                sat_cursor += 1
                grid[(chosen.name, day)] = "M"

    return grid


def write_shift_plan_workbook(
    out_path: Path,
    client_name: str,
    roster: Sequence[StaffMember],
    months_list: Sequence[str],
    grid: dict[tuple[str, date], str | None],
) -> tuple[Path, dict[str, dict]]:
    """Write shift_plan_<slug>.xlsx and return (path, per-month planned answer-key counters)."""
    slug = client_slug(client_name)
    short_name = client_name.strip().split()[0]
    xlsx_path = out_path / f"shift_plan_{slug}.xlsx"

    wb = Workbook()
    month_stats: dict[str, dict] = {}

    for sheet_idx, month_key in enumerate(months_list):
        ws = wb.active if sheet_idx == 0 else wb.create_sheet(title=month_key)
        ws.title = month_key

        days = month_dates(month_key)
        year_s, month_s = month_key.split("-")
        year, month_num = int(year_s), int(month_s)

        # Realistic clutter: selected sheets for Veltora put a title in A1, blank row 2, header in row 3.
        use_title_row = (client_name == TITLE_ROW_CLIENT) and (month_key in TITLE_ROW_MONTHS)
        if use_title_row:
            month_label = ENGLISH_MONTH_NAMES[month_num - 1]
            ws.cell(row=1, column=1, value=f"Shift plan {short_name} - {month_label} {year}")
            header_row = 3
        else:
            header_row = 1

        # Header row: Name, Team, then one real Excel date per day of the month.
        ws.cell(row=header_row, column=1, value="Name")
        ws.cell(row=header_row, column=2, value="Team")
        for col_offset, day in enumerate(days, start=3):
            cell = ws.cell(row=header_row, column=col_offset, value=day)
            cell.number_format = "yyyy-mm-dd"

        planned_days_by_code = {code: 0 for code in CODE_ORDER}
        planned_work_hours = 0.0
        people_in_plan = 0

        first_person_row = header_row + 1
        for p_offset, person in enumerate(roster):
            row_idx = first_person_row + p_offset
            ws.cell(row=row_idx, column=1, value=person.name)
            ws.cell(row=row_idx, column=2, value=person.team)

            has_any_code = False
            for col_offset, day in enumerate(days, start=3):
                code = grid[(person.name, day)]
                if code is not None:
                    ws.cell(row=row_idx, column=col_offset, value=code)
                    planned_days_by_code[code] += 1
                    if code in WORK_CODES:
                        planned_work_hours += CODE_HOURS[code]
                    has_any_code = True

            if has_any_code:
                people_in_plan += 1

        last_person_row = first_person_row + len(roster) - 1

        # Realistic clutter: two empty rows followed by a Total row with COUNTA formulas per day column.
        total_row = last_person_row + 3
        ws.cell(row=total_row, column=1, value="Total")
        for col_offset in range(3, 3 + len(days)):
            col_letter = get_column_letter(col_offset)
            ws.cell(
                row=total_row,
                column=col_offset,
                value=f"=COUNTA({col_letter}{first_person_row}:{col_letter}{last_person_row})",
            )

        month_stats[month_key] = {
            "planned_work_hours": round(planned_work_hours, 2),
            "planned_days_by_code": planned_days_by_code,
            "people_in_plan": people_in_plan,
        }

    # Final sheet: shift code legend.
    codes_ws = wb.create_sheet(title="Codes")
    codes_ws.append(["Code", "Meaning", "Hours", "Kind"])
    for code, meaning, hours, kind in SHIFT_CODES:
        codes_ws.append([code, meaning, hours, kind])

    wb.save(xlsx_path)
    return xlsx_path, month_stats


def _format_quarter_hours(quarters: int) -> str:
    """Format an integer number of quarter-hours as a dot-decimal string (e.g. 31 -> '7.75', 26 -> '6.5')."""
    return str(quarters * 0.25)


def _split_regular_day(rng: random.Random, regular_quarters: int) -> list[tuple[str, int]]:
    """Split a person's regular booked quarter-hours into 2-3 Activity rows (Support + Admin/Meeting/Training)."""
    if regular_quarters < 4:
        return [("Support", max(1, regular_quarters))]

    num_extra = 1 if rng.random() < 0.55 else 2
    # Weighted pick without replacement from Admin, Meeting, Training.
    pool: list[tuple[str, float]] = [("Admin", 0.50), ("Meeting", 0.38), ("Training", 0.12)]
    chosen_extras: list[str] = []
    for _ in range(num_extra):
        total_w = sum(w for _, w in pool)
        pick = rng.random() * total_w
        upto = 0.0
        selected_idx = len(pool) - 1
        for idx, (_, weight) in enumerate(pool):
            upto += weight
            if pick <= upto:
                selected_idx = idx
                break
        chosen_extras.append(pool.pop(selected_idx)[0])

    extra_rows: list[tuple[str, int]] = []
    extra_total_q = 0
    for act in chosen_extras:
        if regular_quarters >= 24:
            q = rng.choice((2, 4, 6)) if act == "Training" else rng.choice((2, 3, 4, 5, 6))
        else:
            q = rng.choice((1, 2, 3))
        extra_rows.append((act, q))
        extra_total_q += q

    support_q = regular_quarters - extra_total_q
    if support_q < 1:
        # Defensive guard: keep Support positive and preserve exact sum.
        return [("Support", regular_quarters - 1), (chosen_extras[0], 1)]

    return [("Support", support_q)] + extra_rows


def _build_timesheet_comment(
    rng: random.Random,
    activity: str,
    is_overtime: bool,
    colleagues: Sequence[str],
) -> tuple[str, bool]:
    """Return (comment, is_seeded_leak).

    Pattern:
    - ~0.5% of rows contain a fictional colleague's name for leak-check testing.
    - ~17.5% contain a short non-PII operational note.
    - ~82% are empty.
    """
    if colleagues and rng.random() < 0.005:
        colleague = rng.choice(colleagues)
        template = rng.choice((
            "covered for {name}",
            "handover with {name}",
            "backup for {name}",
            "paired with {name} on escalation",
        ))
        return template.format(name=colleague), True

    # Overtime rows carry a short operational note more often than regular rows.
    note_prob = 0.45 if is_overtime else 0.175
    if rng.random() < note_prob:
        key = "Support_overtime" if is_overtime else activity
        return rng.choice(NORMAL_COMMENTS[key]), False

    return "", False


def write_timesheets_csv(
    out_path: Path,
    rng: random.Random,
    rosters: dict[str, list[StaffMember]],
    grids_by_client: dict[str, dict[tuple[str, date], str | None]],
    months_list: Sequence[str],
    all_days: Sequence[date],
) -> tuple[Path, dict[str, dict[str, dict]], list[list[str]], list[int]]:
    """Write timesheets.csv for all clients and count booked/overtime totals and name leaks live."""
    csv_path = out_path / "timesheets.csv"
    months_set = set(months_list)
    missing_set = {(c, m) for c, m in MISSING_TIMESHEET_MONTHS if m in months_set}
    missing_list = [[c, m] for c, m in MISSING_TIMESHEET_MONTHS if m in months_set]

    booked_stats: dict[str, dict[str, dict]] = {
        c["name"]: {
            m: {"booked_quarters": 0, "overtime_quarters": 0, "booked_rows": 0}
            for m in months_list
        }
        for c in CLIENTS
    }

    bad_month_by_client: dict[str, str] = {c["name"]: c["bad_month"] for c in CLIENTS}
    incident_date_by_client: dict[str, date] = {c["name"]: c["incident_date"] for c in CLIENTS}
    seeded_name_leaks: list[int] = []

    # Header is row 1; first data row is row 2.
    csv_row_num = 1
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=TIMESHEET_COLUMNS, lineterminator="\n")
        writer.writeheader()

        for day in all_days:
            month_key = f"{day.year:04d}-{day.month:02d}"
            date_str = day.strftime("%d.%m.%Y")

            for client in CLIENTS:
                client_name = client["name"]
                # Blank is not zero: skip the incomplete export month entirely.
                if (client_name, month_key) in missing_set:
                    continue

                roster = rosters[client_name]
                grid = grids_by_client[client_name]
                in_bad_month = month_key == bad_month_by_client[client_name]
                inc_date = incident_date_by_client[client_name]
                in_incident_week = in_bad_month and (inc_date <= day <= inc_date + timedelta(days=6))

                bucket = booked_stats[client_name][month_key]

                for person in roster:
                    code = grid[(person.name, day)]
                    # Book only on planned work days; never on vacation, sick, holiday, or off days.
                    if code not in WORK_CODES:
                        continue

                    plan_q = int(round(CODE_HOURS[code] * 4))
                    colleagues = [other.name for other in roster if other.name != person.name]

                    # Regular hours close to plan (within +/- 0.5h on normal days; slight upward pressure in bad month).
                    if in_bad_month:
                        delta_q = rng.choices((0, 1, 2), weights=(45, 35, 20), k=1)[0]
                    else:
                        delta_q = rng.choices((-2, -1, 0, 1, 2), weights=(8, 17, 50, 17, 8), k=1)[0]
                    regular_q = plan_q + delta_q

                    # Overtime spike on each client's bad month (heaviest during the incident week).
                    overtime_q = 0
                    if in_incident_week:
                        if rng.random() < 0.85:
                            overtime_q = rng.randint(4, 8) if person.part_time else rng.randint(6, 14)
                    elif in_bad_month:
                        if rng.random() < 0.35:
                            overtime_q = rng.randint(2, 6) if person.part_time else rng.randint(4, 10)
                    else:
                        if rng.random() < 0.04:
                            overtime_q = rng.randint(2, 4) if person.part_time else rng.randint(2, 6)

                    # Emit regular activity rows (Overtime = 'N').
                    for activity, act_q in _split_regular_day(rng, regular_q):
                        comment, has_leak = _build_timesheet_comment(
                            rng, activity, is_overtime=False, colleagues=colleagues
                        )
                        csv_row_num += 1
                        if has_leak:
                            seeded_name_leaks.append(csv_row_num)
                        writer.writerow({
                            "Employee": person.name,
                            "Employee ID": person.employee_id,
                            "Date": date_str,
                            "Customer": client_name,
                            "Team": person.team,
                            "Activity": activity,
                            "Hours": _format_quarter_hours(act_q),
                            "Overtime": "N",
                            "Comment": comment,
                        })
                        bucket["booked_quarters"] += act_q
                        bucket["booked_rows"] += 1

                    # Emit dedicated overtime row when overtime was worked (Overtime = 'Y').
                    if overtime_q > 0:
                        comment, has_leak = _build_timesheet_comment(
                            rng, "Support", is_overtime=True, colleagues=colleagues
                        )
                        csv_row_num += 1
                        if has_leak:
                            seeded_name_leaks.append(csv_row_num)
                        writer.writerow({
                            "Employee": person.name,
                            "Employee ID": person.employee_id,
                            "Date": date_str,
                            "Customer": client_name,
                            "Team": person.team,
                            "Activity": "Support",
                            "Hours": _format_quarter_hours(overtime_q),
                            "Overtime": "Y",
                            "Comment": comment,
                        })
                        bucket["booked_quarters"] += overtime_q
                        bucket["overtime_quarters"] += overtime_q
                        bucket["booked_rows"] += 1

    # Convert exact integer quarter-hours to decimal hours.
    booked_out: dict[str, dict[str, dict]] = {}
    for client_name, months_map in booked_stats.items():
        booked_out[client_name] = {}
        for m, counts in months_map.items():
            booked_out[client_name][m] = {
                "booked_hours": round(counts["booked_quarters"] * 0.25, 2),
                "overtime_hours": round(counts["overtime_quarters"] * 0.25, 2),
                "booked_rows": counts["booked_rows"],
            }

    return csv_path, booked_out, missing_list, seeded_name_leaks


def generate_demo_hours(
    out_dir: str | Path,
    seed: int = 7,
    months_list: Sequence[str] | None = None,
) -> dict:
    """Generate shift_plan_<slug>.xlsx workbooks, timesheets.csv, and hours_answer_key.json.

    Uses its own RNG seeded with `seed + 2002` so ticket files are never affected.
    Hours files are always generated at full team size (independent of ticket `--scale`).
    """
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    if months_list is None:
        resolved_months, _, _ = month_range(13)
    else:
        resolved_months = list(months_list)
    if not resolved_months:
        raise ValueError("months_list must contain at least one YYYY-MM month")

    all_days: list[date] = []
    years: set[int] = set()
    for month_key in resolved_months:
        days = month_dates(month_key)
        all_days.extend(days)
        years.add(days[0].year)

    holidays: set[date] = set()
    for y in sorted(years):
        holidays.update(swiss_holidays(y))

    # Dedicated RNG so ticket generation remains byte-identical whether --hours is on or off.
    rng = random.Random(seed + 2002)
    rosters = build_rosters()

    grids_by_client: dict[str, dict[tuple[str, date], str | None]] = {}
    planned_by_client: dict[str, dict[str, dict]] = {}

    for client in CLIENTS:
        client_name = client["name"]
        roster = rosters[client_name]
        grid = generate_client_shift_plan(rng, client_name, roster, all_days, holidays)
        grids_by_client[client_name] = grid
        _, month_planned = write_shift_plan_workbook(out_path, client_name, roster, resolved_months, grid)
        planned_by_client[client_name] = month_planned

    _, booked_by_client, missing_list, seeded_name_leaks = write_timesheets_csv(
        out_path=out_path,
        rng=rng,
        rosters=rosters,
        grids_by_client=grids_by_client,
        months_list=resolved_months,
        all_days=all_days,
    )

    clients_answer: dict[str, dict[str, dict]] = {}
    for client in CLIENTS:
        client_name = client["name"]
        clients_answer[client_name] = {}
        for m in resolved_months:
            p = planned_by_client[client_name][m]
            b = booked_by_client[client_name][m]
            clients_answer[client_name][m] = {
                "planned_work_hours": p["planned_work_hours"],
                "planned_days_by_code": p["planned_days_by_code"],
                "people_in_plan": p["people_in_plan"],
                "booked_hours": b["booked_hours"],
                "overtime_hours": b["overtime_hours"],
                "booked_rows": b["booked_rows"],
            }

    hours_answer_key = {
        "seed": seed,
        "months": resolved_months,
        "note": (
            "Counted while generating (not by re-reading output files). Months listed in "
            "'timesheets_missing' have 0 booked_rows/booked_hours/overtime_hours because the "
            "timesheet export was incomplete (blank is not zero)."
        ),
        "clients": clients_answer,
        "timesheets_missing": missing_list,
        "seeded_name_leaks": seeded_name_leaks,
    }

    answer_path = out_path / "hours_answer_key.json"
    with open(answer_path, "w", encoding="utf-8", newline="\n") as jf:
        json.dump(hours_answer_key, jf, indent=2)
        jf.write("\n")

    return hours_answer_key
