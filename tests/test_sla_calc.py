"""Tests for the worked-out SLA flags (Step 8). All data is made up; every expected number is worked out by hand in a
comment next to its case.

Calendar used (checked): Mon 2026-11-23, Tue 24, Wed 25, Thu 26, Fri 27, Sat 28, Sun 29, Mon 30, Tue 2026-12-01;
Fri 2026-10-30; Mon 2026-11-02; Thu 2026-12-24, Fri 12-25 (Christmas), Sat 12-26, Mon 12-28, Tue 12-29, Wed 12-30,
Thu 12-31; Fri 2027-01-01, Sat 01-02, Mon 01-04; Fri 2026-12-04; Mon 2026-03-09, Fri 03-13, Mon 03-16.
Standard business hours: Mon-Fri 08:00-18:00 = 10 h = 36000 s a day.
"""
from __future__ import annotations

import tomllib
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
from docx import Document

from servicebrief import figures, report
from servicebrief import sla_settings as sm
from servicebrief.sla_settings import SettingsError
from tests.test_report import FakeCharts, bullets, build, resolved, row, table_rows, write_tickets

MON_FRI = ("Mon", "Tue", "Wed", "Thu", "Fri")


# ----------------------------------------------------------------------------------------------------------------
# Settings helpers

def make(days=MON_FRI, start="08:00", end="18:00", holidays=None, clocks=None, limits=None, targets=None,
         overall=(0.9, 0.9), client="Acme") -> sm.SlaSettings:
    """Settings built from the template, then changed. holidays: {year: [date, ...]}.
    clocks: {"P1": "business", ...}; limits: {"P1": (respond_hours, resolve_hours)}; targets: {"P1": (resp, res)}."""
    d = tomllib.loads(sm.template(client))
    d["business_hours"].update(days=list(days), start=start, end=end)
    d["holidays"] = {str(y): list(v) for y, v in (holidays if holidays is not None else {2026: [], 2027: []}).items()}
    d["overall"].update(response_target=overall[0], resolution_target=overall[1])
    for p, c in (clocks or {}).items():
        d["priority"][p]["clock"] = c
    for p, (a, b) in (limits or {}).items():
        d["priority"][p].update(respond_within_hours=a, resolve_within_hours=b)
    for p, (a, b) in (targets or {}).items():
        d["priority"][p].update(response_target=a, resolution_target=b)
    return sm.parse_settings(d, client)


def all_24x7(**kw) -> sm.SlaSettings:
    return make(clocks={p: "24x7" for p in ("P1", "P2", "P3", "P4")}, **kw)


def mix(**kw) -> sm.SlaSettings:
    """P1 24x7 (respond 15 min = 900 s, resolve 4 h = 14400 s); P2 business (30 min = 1800 s, 8 h = 28800 s);
    P3 business (4 h = 14400 s, 24 h = 86400 s); P4 24x7 (8 h = 28800 s, 120 h = 432000 s)."""
    kw.setdefault("holidays", {2026: [date(2026, 11, 24)]})  # Tuesday 24 Nov 2026 is a made-up public holiday
    return make(clocks={"P1": "24x7", "P2": "business", "P3": "business", "P4": "24x7"},
                limits={"P1": (0.25, 4), "P2": (0.5, 8), "P3": (4, 24), "P4": (8, 120)}, **kw)


D = date
SETTINGS = {
    "std": make(holidays={2026: [], 2027: []}),
    "xmas": make(holidays={2026: [D(2026, 12, 25)], 2027: []}),
    "xmasny": make(holidays={2026: [D(2026, 12, 25)], 2027: [D(2027, 1, 1)]}),
    "tue_hol": make(holidays={2026: [D(2026, 11, 24)]}),
    "sat_hol": make(holidays={2026: [D(2026, 11, 28)]}),
    "wed_hol": make(holidays={2026: [D(2026, 11, 11)]}),
    "tuesat": make(days=("Tue", "Wed", "Thu", "Fri", "Sat"), holidays={2026: []}),
    "short": make(start="09:00", end="12:30", holidays={2026: []}),
    "late": make(start="08:00", end="24:00", holidays={2026: []}),
    "allday": make(start="00:00", end="24:00", holidays={2026: []}),
}

# (case name, settings key, opened, resolved, expected business seconds)
CASES = [
    # --- inside one day ---------------------------------------------------------------------------------------
    # Mon 09:00 -> 11:30 = 2.5 h = 9000 s
    ("inside_one_day", "std", "2026-11-23 09:00:00", "2026-11-23 11:30:00", 9000),
    # --- before 08:00 / after 18:00 ---------------------------------------------------------------------------
    # opened Mon 06:00, resolved 09:00: the clock starts at 08:00 -> 1 h = 3600 s
    ("opened_before_open", "std", "2026-11-23 06:00:00", "2026-11-23 09:00:00", 3600),
    # opened Mon 19:00 (Mon after close = 0) -> Tue 09:00: Tue 08:00-09:00 = 3600 s
    ("opened_after_close", "std", "2026-11-23 19:00:00", "2026-11-24 09:00:00", 3600),
    # opened and resolved before the day starts, same day: 0
    ("both_before_open", "std", "2026-11-23 05:00:00", "2026-11-23 07:00:00", 0),
    # opened and resolved after close, same day: 0
    ("both_after_close", "std", "2026-11-23 19:00:00", "2026-11-23 22:00:00", 0),
    # --- weekend ----------------------------------------------------------------------------------------------
    # opened Sat 10:00 (0) -> Mon 09:00: Sat 0, Sun 0, Mon 08:00-09:00 = 3600 s
    ("sat_to_mon", "std", "2026-11-28 10:00:00", "2026-11-30 09:00:00", 3600),
    # Fri 16:00 -> Mon 10:00: Fri 16-18 = 7200 + Mon 08-10 = 7200 = 14400 s
    ("across_weekend", "std", "2026-11-27 16:00:00", "2026-11-30 10:00:00", 14400),
    # Sat 10:00 -> Sun 15:00: nothing is a working day = 0
    ("fully_on_weekend", "std", "2026-11-28 10:00:00", "2026-11-29 15:00:00", 0),
    # Sat 10:00 -> Sat 12:00 (same day, a weekend) = 0
    ("same_day_saturday", "std", "2026-11-28 10:00:00", "2026-11-28 12:00:00", 0),
    # --- holidays ---------------------------------------------------------------------------------------------
    # Tue 24 Nov is a holiday. Mon 17:00 -> Wed 09:00: Mon 17-18 = 3600, Tue 0, Wed 08-09 = 3600 -> 7200 s
    ("across_holiday", "tue_hol", "2026-11-23 17:00:00", "2026-11-25 09:00:00", 7200),
    # same ticket, year listed with no holidays: 3600 + Tue 36000 + 3600 = 43200 s
    ("across_holiday_not_listed", "std", "2026-11-23 17:00:00", "2026-11-25 09:00:00", 43200),
    # opened on the holiday: Tue 17:00 (0) -> Wed 09:00 = 3600 s
    ("opened_on_holiday", "tue_hol", "2026-11-24 17:00:00", "2026-11-25 09:00:00", 3600),
    # resolved on the holiday: Mon 17:00 -> Tue 09:00: Mon 3600 + Tue 0 = 3600 s
    ("resolved_on_holiday", "tue_hol", "2026-11-23 17:00:00", "2026-11-24 09:00:00", 3600),
    # fully inside the holiday = 0
    ("fully_on_holiday", "tue_hol", "2026-11-24 09:00:00", "2026-11-24 15:00:00", 0),
    # Christmas Fri 25 Dec 2026. Thu 12-24 16:00 -> Mon 12-28 09:00: Thu 16-18 = 7200, Fri 0, Sat/Sun 0, Mon 3600 = 10800
    ("christmas_listed", "xmas", "2026-12-24 16:00:00", "2026-12-28 09:00:00", 10800),
    # same, Christmas not listed: 7200 + Fri 36000 + 3600 = 46800 s
    ("christmas_not_listed", "std", "2026-12-24 16:00:00", "2026-12-28 09:00:00", 46800),
    # inside Christmas day = 0
    ("inside_christmas", "xmas", "2026-12-25 09:00:00", "2026-12-25 15:00:00", 0),
    # holiday on a weekend (Sat 28 Nov listed): Fri 17:00 -> Mon 09:00: Fri 3600 + Mon 3600 = 7200 (nothing to take off)
    ("holiday_on_saturday", "sat_hol", "2026-11-27 17:00:00", "2026-11-30 09:00:00", 7200),
    ("no_holiday_on_saturday", "std", "2026-11-27 17:00:00", "2026-11-30 09:00:00", 7200),
    # --- edges ------------------------------------------------------------------------------------------------
    # exactly 08:00 -> exactly 18:00 = the whole day = 36000 s
    ("edge_open_to_close", "std", "2026-11-23 08:00:00", "2026-11-23 18:00:00", 36000),
    # Mon 18:00 -> Tue 08:00: both exactly on the edges, nothing inside = 0
    ("edge_close_to_next_open", "std", "2026-11-23 18:00:00", "2026-11-24 08:00:00", 0),
    ("edge_zero_length_at_open", "std", "2026-11-23 08:00:00", "2026-11-23 08:00:00", 0),
    ("edge_zero_length_at_close", "std", "2026-11-23 18:00:00", "2026-11-23 18:00:00", 0),
    # 08:00:00 -> 08:00:01 = 1 s;  17:59:59 -> 18:00:00 = 1 s
    ("edge_first_second", "std", "2026-11-23 08:00:00", "2026-11-23 08:00:01", 1),
    ("edge_last_second", "std", "2026-11-23 17:59:59", "2026-11-23 18:00:00", 1),
    # 4 h exactly = 14400; one second over = 14401
    ("exactly_four_hours", "std", "2026-11-23 09:00:00", "2026-11-23 13:00:00", 14400),
    ("four_hours_one_second", "std", "2026-11-23 09:00:00", "2026-11-23 13:00:01", 14401),
    # --- several weeks ----------------------------------------------------------------------------------------
    # Mon 2 Nov 09:00 -> Mon 30 Nov 09:00. Mon 2 Nov 09-18 = 32400. Whole working days from Tue 3 to Fri 27 Nov:
    # Tue-Fri 3-6 = 4, 9-13 = 5, 16-20 = 5, 23-27 = 5 -> 19 days * 36000 = 684000. Mon 30 08-09 = 3600.
    # 32400 + 684000 + 3600 = 720000 s (= 200 h)
    ("four_weeks", "std", "2026-11-02 09:00:00", "2026-11-30 09:00:00", 720000),
    # same with Wed 11 Nov a holiday: 18 days * 36000 = 648000 -> 32400 + 648000 + 3600 = 684000 s
    ("four_weeks_one_holiday", "wed_hol", "2026-11-02 09:00:00", "2026-11-30 09:00:00", 684000),
    # Fri 30 Oct 17:00 -> Fri 27 Nov 09:00: Fri 30 Oct 17-18 = 3600; Mon 2 - Thu 26 Nov = 5 + 5 + 5 + 4 = 19 days
    # = 684000; Fri 27 Nov 08-09 = 3600 -> 3600 + 684000 + 3600 = 691200 s
    ("four_weeks_friday_to_friday", "std", "2026-10-30 17:00:00", "2026-11-27 09:00:00", 691200),
    # --- year end ---------------------------------------------------------------------------------------------
    # Tue 29 Dec 2026 16:00 -> Mon 4 Jan 2027 10:00, Christmas and Fri 1 Jan 2027 listed:
    # Tue 16-18 = 7200; Wed 30 and Thu 31 Dec = 72000; Fri 1 Jan holiday 0; Sat/Sun 0; Mon 4 Jan 08-10 = 7200 -> 86400 s
    ("year_end_with_new_year_holiday", "xmasny", "2026-12-29 16:00:00", "2027-01-04 10:00:00", 86400),
    # 1 Jan listed as no holiday ([] for 2027): 86400 + Fri 36000 = 122400 s
    ("year_end_no_new_year_holiday", "std", "2026-12-29 16:00:00", "2027-01-04 10:00:00", 122400),
    # --- a different week: Tue-Sat 08:00-18:00 ---------------------------------------------------------------
    # Sat 28 Nov 09:00 -> Tue 1 Dec 10:00: Sat 09-18 = 32400; Sun 0; Mon 0 (not a working day); Tue 08-10 = 7200 -> 39600
    ("tuesat_sat_to_tue", "tuesat", "2026-11-28 09:00:00", "2026-12-01 10:00:00", 39600),
    # Fri 17:00 -> Sat 09:00: Fri 3600 + Sat 08-09 3600 = 7200
    ("tuesat_fri_to_sat", "tuesat", "2026-11-27 17:00:00", "2026-11-28 09:00:00", 7200),
    # Mon 10:00 -> Tue 09:00: Mon 0 (not working) + Tue 08-09 = 3600
    ("tuesat_mon_to_tue", "tuesat", "2026-11-23 10:00:00", "2026-11-24 09:00:00", 3600),
    # Mon 09:00 -> Mon 17:00 (Monday is not a working day) = 0
    ("tuesat_monday_only", "tuesat", "2026-11-23 09:00:00", "2026-11-23 17:00:00", 0),
    # Fri 27 Nov 09:00 -> Fri 4 Dec 09:00: Fri 09-18 = 32400; between: Sat 28 (1), Sun 0, Mon 0, Tue 1 Dec, Wed 2, Thu 3
    # = 4 days = 144000; Fri 4 Dec 08-09 = 3600 -> 32400 + 144000 + 3600 = 180000 s
    ("tuesat_week", "tuesat", "2026-11-27 09:00:00", "2026-12-04 09:00:00", 180000),
    # --- short day 09:00-12:30 (3.5 h = 12600 s) -------------------------------------------------------------
    # Mon 08:00 -> 13:00: the whole short day = 12600
    ("short_whole_day", "short", "2026-11-23 08:00:00", "2026-11-23 13:00:00", 12600),
    # Mon 11:00 -> Tue 10:00: Mon 11:00-12:30 = 5400 + Tue 09:00-10:00 = 3600 -> 9000
    ("short_two_days", "short", "2026-11-23 11:00:00", "2026-11-24 10:00:00", 9000),
    # Mon 10:00 -> Thu 10:00: Mon 10-12:30 = 9000; Tue 12600; Wed 12600; Thu 09-10 = 3600 -> 9000 + 25200 + 3600 = 37800
    ("short_four_days", "short", "2026-11-23 10:00:00", "2026-11-26 10:00:00", 37800),
    # Mon 12:30 -> Tue 09:00: both exactly on the edges = 0
    ("short_edges", "short", "2026-11-23 12:30:00", "2026-11-24 09:00:00", 0),
    # --- end at 24:00 (08:00-24:00 = 16 h = 57600 s) ----------------------------------------------------------
    # Mon 23:00 -> Tue 01:00: Mon 23-24 = 3600; Tue 01:00 is before 08:00 = 0 -> 3600
    ("late_over_midnight", "late", "2026-11-23 23:00:00", "2026-11-24 01:00:00", 3600),
    # Mon 20:00 -> Wed 09:00: Mon 20-24 = 14400; Tue 57600; Wed 08-09 = 3600 -> 75600
    ("late_three_days", "late", "2026-11-23 20:00:00", "2026-11-25 09:00:00", 75600),
    # Fri 23:00 -> Mon 09:00: Fri 3600 + Mon 3600 = 7200
    ("late_weekend", "late", "2026-11-27 23:00:00", "2026-11-30 09:00:00", 7200),
    # Mon 23:59:59 -> Tue 00:00:00 = 1 s
    ("late_last_second", "late", "2026-11-23 23:59:59", "2026-11-24 00:00:00", 1),
    # --- 00:00-24:00 on working days ---------------------------------------------------------------------------
    # Mon 00:00 -> Tue 00:00 = 86400
    ("allday_one_day", "allday", "2026-11-23 00:00:00", "2026-11-24 00:00:00", 86400),
    # Fri 12:00 -> Mon 12:00: Fri 12 h = 43200 + Mon 12 h = 43200 = 86400 (the weekend is not counted)
    ("allday_weekend", "allday", "2026-11-27 12:00:00", "2026-11-30 12:00:00", 86400),
    # Fri 23:59:59 -> Sat 00:00:00 = 1
    ("allday_fri_last_second", "allday", "2026-11-27 23:59:59", "2026-11-28 00:00:00", 1),
]


def _dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def _path_a(sla, opened: list[str], done: list[str]) -> list[int]:
    t0 = figures._seconds_a(pd.Series(pd.to_datetime(opened)))
    t1 = figures._seconds_a(pd.Series(pd.to_datetime(done)))
    assert t0.dtype == np.int64
    return [int(x) for x in figures._business_seconds_a(t0, t1, sla)]


def test_case_names_are_unique():
    names = [c[0] for c in CASES]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("name, key, opened, done, expected", CASES, ids=[c[0] for c in CASES])
def test_business_seconds_both_paths(name, key, opened, done, expected):
    sla = SETTINGS[key]
    assert _path_a(sla, [opened], [done]) == [expected], "path A"
    assert figures._business_seconds_b(_dt(opened), _dt(done), sla) == expected, "path B"


@pytest.mark.parametrize("key", sorted(SETTINGS))
def test_business_seconds_path_a_in_one_batch(key):
    """The vectorised path gives the same answers when many tickets are worked out together."""
    group = [c for c in CASES if c[1] == key]
    assert group
    assert _path_a(SETTINGS[key], [c[2] for c in group], [c[3] for c in group]) == [c[4] for c in group]


def test_all_cases_in_one_batch_for_one_setting_reordered():
    group = [c for c in CASES if c[1] == "std"][::-1]
    assert _path_a(SETTINGS["std"], [c[2] for c in group], [c[3] for c in group]) == [c[4] for c in group]


# ----------------------------------------------------------------------------------------------------------------
# Whole batches through period_figures

NOV = (datetime(2026, 11, 1), datetime(2026, 12, 1))


def figs(tmp_path, rows, sla, period=NOV, client="Acme"):
    path = write_tickets(tmp_path, rows, f"calc_{len(list(tmp_path.iterdir()))}.csv")
    df, raw = figures.load(path)
    return figures.period_figures(df, raw, client, period[0], period[1], sla=sla)  # raises FigureMismatch if A != B


def tk(priority, opened, resolved, response="", **kw):
    return row(client="Acme", priority=priority, opened_at=opened, resolved_at=resolved, first_response_at=response, **kw)


def mixed_batch():
    """11 tickets, all flags blank, settings mix() (Tue 24 Nov 2026 a holiday). Worked out by hand:

    P1 (24x7, respond 900 s, resolve 14400 s):
      a Fri 27 Nov 22:00 -> Sat 28 Nov 02:00 = 14400 s: met (inclusive); response 22:15:00 = 900 s: met
      b Mon 23 Nov 09:00 -> 13:00:01 = 14401 s: not met; response 09:15:01 = 901 s: not met
      c Mon 23 Nov 10:00 -> 10:30 = 1800 s: met; no first response: response stays blank
      resolution 2 of 3 (blank 0); response 1 of 2 (blank 1)
    P2 (business, respond 1800 s, resolve 28800 s):
      a Mon 23 Nov 17:00 -> Wed 25 Nov 09:00: Mon 3600 + Tue holiday 0 + Wed 3600 = 7200 s: met; response Mon 17:30 =
        1800 s: met
      b Fri 27 Nov 16:00 -> Mon 30 Nov 15:00: Fri 7200 + Mon 08-15 = 25200 -> 32400 s > 28800: not met; response Mon
        08:30: Fri 7200 + 1800 = 9000 s: not met
      c Sat 28 Nov 10:00 -> Mon 30 Nov 16:00: Mon 08-16 = 28800 s: met (exactly); response Mon 08:30 = 1800 s: met
      resolution 2 of 3; response 2 of 3
    P3 (business, respond 14400 s, resolve 86400 s):
      a Mon 23 Nov 08:00 -> Wed 25 Nov 08:00: Mon 36000 + Tue 0 + Wed 0 = 36000 s: met; no response
      b Mon 30 Nov 09:00 -> 17:00 = 28800 s: met; no response
      c Wed 25 Nov 08:00 -> Mon 30 Nov 18:00: Wed + Thu + Fri + Mon = 4 * 36000 = 144000 s > 86400: not met; response
        Wed 12:00:01: 4 h 1 s = 14401 s > 14400: not met
      resolution 2 of 3; response 0 of 1 (blank 2)
    P4 (24x7, respond 28800 s, resolve 432000 s):
      a Sun 1 Nov 00:00 -> Fri 6 Nov 00:00 = 5 days = 432000 s: met; response 08:00 = 28800 s: met
      b Sun 1 Nov 00:00 -> Fri 6 Nov 00:00:01 = 432001 s: not met; no response
      resolution 1 of 2; response 1 of 1 (blank 1)
    Overall: resolution 2+2+2+1 = 7 of 11 (blank 0); response 1+2+0+1 = 4 of 2+3+1+1 = 7 (blank 1+0+2+1 = 4).
    """
    return [
        tk("P1", "2026-11-27 22:00:00", "2026-11-28 02:00:00", "2026-11-27 22:15:00"),
        tk("P1", "2026-11-23 09:00:00", "2026-11-23 13:00:01", "2026-11-23 09:15:01"),
        tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:30:00"),
        tk("P2", "2026-11-23 17:00:00", "2026-11-25 09:00:00", "2026-11-23 17:30:00"),
        tk("P2", "2026-11-27 16:00:00", "2026-11-30 15:00:00", "2026-11-30 08:30:00"),
        tk("P2", "2026-11-28 10:00:00", "2026-11-30 16:00:00", "2026-11-30 08:30:00"),
        tk("P3", "2026-11-23 08:00:00", "2026-11-25 08:00:00"),
        tk("P3", "2026-11-30 09:00:00", "2026-11-30 17:00:00"),
        tk("P3", "2026-11-25 08:00:00", "2026-11-30 18:00:00", "2026-11-25 12:00:01"),
        tk("P4", "2026-11-01 00:00:00", "2026-11-06 00:00:00", "2026-11-01 08:00:00"),
        tk("P4", "2026-11-01 00:00:00", "2026-11-06 00:00:01"),
    ]


def rate(num, den, blank=0):
    return {"num": num, "den": den, "blank": blank}


def test_batch_overall_and_per_priority_counts(tmp_path):
    f = figs(tmp_path, mixed_batch(), mix())
    assert f["resolved"] == 11
    assert f["sla_resolution"] == rate(7, 11, 0)
    assert f["sla_response"] == rate(4, 7, 4)
    assert f["sla_resolution_by_priority"] == {"P1": rate(2, 3), "P2": rate(2, 3), "P3": rate(2, 3), "P4": rate(1, 2)}
    assert f["sla_response_by_priority"] == {"P1": rate(1, 2, 1), "P2": rate(2, 3), "P3": rate(0, 1, 2),
                                             "P4": rate(1, 1, 1)}
    assert f["sla_source"] == {"resolution": "calculated", "response": "calculated"}


def test_batch_without_the_holiday_changes_only_what_it_should(tmp_path):
    # Without Tue 24 Nov as a holiday: P2 a = Mon 3600 + Tue 36000 + Wed 3600 = 43200 s > 28800: not met, so P2
    # resolution is 1 of 3 (only c). P2 a's response (Mon 17:30 = 1800 s) is the same. P3 a = 36000 + 36000 + 0 =
    # 72000 s <= 86400: still met. Everything else is unchanged: overall resolution 6 of 11.
    f = figs(tmp_path, mixed_batch(), mix(holidays={2026: []}))
    assert f["sla_resolution_by_priority"]["P2"] == rate(1, 3)
    assert f["sla_resolution_by_priority"]["P3"] == rate(2, 3)
    assert f["sla_response_by_priority"]["P2"] == rate(2, 3)
    assert f["sla_resolution"] == rate(6, 11)
    assert f["sla_response"] == rate(4, 7, 4)


def test_batch_all_priorities_24x7(tmp_path):
    # Same tickets, every priority around the clock (limits as in mix()). Only P2 and P3 change:
    # P2 a: Mon 23 Nov 17:00 -> Wed 25 Nov 09:00 = 40 h = 144000 s > 28800: not met
    # P2 b: Fri 27 Nov 16:00 -> Mon 30 Nov 15:00 = 71 h = 255600 s: not met
    # P2 c: Sat 28 Nov 10:00 -> Mon 30 Nov 16:00 = 54 h = 194400 s: not met -> P2 resolution 0 of 3
    # P3 a: Mon 08:00 -> Wed 08:00 = 48 h = 172800 s > 86400: not met
    # P3 b: Mon 09:00 -> 17:00 = 28800 s: met
    # P3 c: Wed 25 Nov 08:00 -> Mon 30 Nov 18:00 = 5 d 10 h = 130 h: not met -> P3 resolution 1 of 3
    # P2 responses: a 1800 s met; b Fri 16:00 -> Mon 08:30 = 64.5 h: not met; c Sat 10:00 -> Mon 08:30 = 46.5 h: not
    # met -> 1 of 3. P3 response c: 4 h 1 s: not met, 0 of 1.
    sla = make(clocks={p: "24x7" for p in ("P1", "P2", "P3", "P4")},
               limits={"P1": (0.25, 4), "P2": (0.5, 8), "P3": (4, 24), "P4": (8, 120)})
    f = figs(tmp_path, mixed_batch(), sla)
    assert f["sla_resolution_by_priority"] == {"P1": rate(2, 3), "P2": rate(0, 3), "P3": rate(1, 3), "P4": rate(1, 2)}
    assert f["sla_response_by_priority"]["P2"] == rate(1, 3)
    assert f["sla_response_by_priority"]["P3"] == rate(0, 1, 2)
    assert f["sla_resolution"] == rate(4, 11)


def test_batch_ticket_resolved_outside_the_period_does_not_count(tmp_path):
    rows = mixed_batch() + [tk("P1", "2026-11-30 23:00:00", "2026-12-01 00:00:00")]
    f = figs(tmp_path, rows, mix())
    assert f["resolved"] == 11 and f["sla_resolution"] == rate(7, 11)


def test_batch_unresolved_ticket_does_not_count(tmp_path):
    rows = mixed_batch() + [row(client="Acme", priority="P2", opened_at="2026-11-10 09:00:00")]
    f = figs(tmp_path, rows, mix())
    assert f["resolved"] == 11 and f["sla_resolution_by_priority"]["P2"] == rate(2, 3)


# ----------------------------------------------------------------------------------------------------------------
# Year end and the holidays stop

YEAR_END = (datetime(2026, 12, 1), datetime(2027, 2, 1))


def test_year_end_needs_both_years_business_clock(tmp_path):
    # P2 (business, 8 h = 28800 s): Tue 29 Dec 16:00 -> Mon 4 Jan 10:00 with 25 Dec and 1 Jan listed = 86400 s: not met
    rows = [tk("P2", "2026-12-29 16:00:00", "2027-01-04 10:00:00")]
    f = figs(tmp_path, rows, make(holidays={2026: [D(2026, 12, 25)], 2027: [D(2027, 1, 1)]}), period=YEAR_END)
    assert f["sla_resolution_by_priority"]["P2"] == rate(0, 1)
    # P2: Wed 30 Dec 09:00 -> Fri 1 Jan 2027 17:00 with 1 Jan a holiday: Wed 9 h + Thu 10 h = 19 h > 8: still not met.
    # Use a short one: Thu 31 Dec 16:00 -> Fri 1 Jan 17:00: Thu 2 h = 7200 s, Fri holiday 0 = 7200 s <= 28800: met
    rows = [tk("P2", "2026-12-31 16:00:00", "2027-01-01 17:00:00")]
    f = figs(tmp_path, rows, make(holidays={2026: [], 2027: [D(2027, 1, 1)]}), period=YEAR_END)
    assert f["sla_resolution_by_priority"]["P2"] == rate(1, 1)
    # and with 1 Jan not a holiday: Thu 7200 + Fri 08:00-17:00 = 32400 -> 39600 s > 28800: not met
    f = figs(tmp_path, rows, make(holidays={2026: [], 2027: []}), period=YEAR_END)
    assert f["sla_resolution_by_priority"]["P2"] == rate(0, 1)


def test_missing_second_year_stops(tmp_path):
    rows = [tk("P2", "2026-12-29 16:00:00", "2027-01-04 10:00:00")]
    with pytest.raises(figures.MissingHolidays) as e:
        figs(tmp_path, rows, make(holidays={2026: [D(2026, 12, 25)]}), period=YEAR_END)
    import re
    missing = re.search(r"no public holidays for ([\d, ]+):", str(e.value)).group(1)
    assert missing == "2027"  # only the unlisted year is named as missing
    assert "tickets resolved 2026-12-01 to" in str(e.value)  # and the message says which period it was for
    assert isinstance(e.value, ValueError)


def test_missing_first_year_stops(tmp_path):
    # opened in 2026 but only 2027 is listed (the opening year matters, not just the resolved year)
    rows = [tk("P2", "2026-12-29 16:00:00", "2027-01-04 10:00:00")]
    with pytest.raises(figures.MissingHolidays) as e:
        figs(tmp_path, rows, make(holidays={2027: []}), period=YEAR_END)
    assert "2026" in str(e.value)


def test_missing_year_in_the_middle_stops():
    sla = make(holidays={2025: [], 2027: []})
    assert sla.missing_holiday_years(2025, 2027) == [2026]


def test_single_year_missing_stops(tmp_path):
    # nothing listed for 2026 at all, business ticket entirely in 2026
    rows = [tk("P2", "2026-11-23 09:00:00", "2026-11-23 10:00:00")]
    with pytest.raises(figures.MissingHolidays):
        figs(tmp_path, rows, make(holidays={2027: []}))


def test_no_stop_when_every_priority_is_24x7(tmp_path):
    # Settings list 2026 only, but nothing uses the business clock: P1 Wed 30 Dec 10:00 -> Sat 2 Jan 10:00 = 72 h
    # = 259200 s > 14400: not met, and no stop.
    rows = [tk("P1", "2026-12-30 10:00:00", "2027-01-02 10:00:00")]
    f = figs(tmp_path, rows, all_24x7(holidays={2026: []}), period=YEAR_END)
    assert f["sla_resolution_by_priority"]["P1"] == rate(0, 1)
    assert f["sla_source"]["resolution"] == "calculated"


def test_24x7_ticket_spanning_unlisted_year_does_not_stop_business_tickets_in_listed_year(tmp_path):
    # mix(): P1 24x7 spans into 2027 (not listed), P2 business ticket entirely in 2026. Only business tickets matter.
    # P1 Wed 30 Dec 10:00 -> Fri 1 Jan 10:00 = 48 h: not met. P2 Mon 14 Dec 09:00 -> 11:00 = 7200 s: met.
    rows = [tk("P1", "2026-12-30 10:00:00", "2027-01-01 10:00:00"), tk("P2", "2026-12-14 09:00:00", "2026-12-14 11:00:00")]
    f = figs(tmp_path, rows, mix(holidays={2026: []}), period=YEAR_END)
    assert f["sla_resolution_by_priority"]["P1"] == rate(0, 1)
    assert f["sla_resolution_by_priority"]["P2"] == rate(1, 1)


def test_business_ticket_resolved_outside_the_period_does_not_trigger_the_stop(tmp_path):
    # the period is Dec 2026; the 2027 business ticket is resolved after it, so it is not worked out and 2027 is not needed
    rows = [tk("P2", "2026-12-14 09:00:00", "2026-12-14 11:00:00"), tk("P2", "2026-12-30 09:00:00", "2027-01-04 10:00:00")]
    f = figs(tmp_path, rows, make(holidays={2026: []}), period=(datetime(2026, 12, 1), datetime(2027, 1, 1)))
    assert f["sla_resolution_by_priority"]["P2"] == rate(1, 1)


# ----------------------------------------------------------------------------------------------------------------
# sla_source

def test_source_tool_when_flags_present_and_settings_change_nothing(tmp_path):
    # P2 Mon 23 Nov 09:00 -> 17:00 = 28800 s: the settings would say met; the tool says false -> the tool wins.
    # P1 Mon 10:00 -> 10:10 = 600 s <= 900: the settings would say met on response; the tool says false.
    rows = [tk("P2", "2026-11-23 09:00:00", "2026-11-23 17:00:00", "2026-11-23 09:10:00",
               sla_resolution_met="false", sla_response_met="true"),
            tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:10:00", "2026-11-23 10:10:00",
               sla_resolution_met="true", sla_response_met="false")]
    with_settings = figs(tmp_path, rows, mix())
    without = figs(tmp_path, rows, None)
    assert with_settings == without
    assert with_settings["sla_source"] == {"resolution": "tool", "response": "tool"}
    assert with_settings["sla_resolution"] == rate(1, 2)
    assert with_settings["sla_resolution_by_priority"]["P2"] == rate(0, 1)
    assert with_settings["sla_response_by_priority"]["P1"] == rate(0, 1)


def test_source_calculated_when_all_blank_and_settings_given(tmp_path):
    f = figs(tmp_path, [tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:30:00")], mix())
    assert f["sla_source"] == {"resolution": "calculated", "response": "calculated"}
    assert f["sla_resolution"] == rate(1, 1)           # 1800 s <= 14400
    assert f["sla_response"] == rate(0, 0, 1)          # no first response: stays blank


def test_source_none_without_settings(tmp_path):
    rows = [tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:30:00"), tk("P2", "2026-11-24 10:00:00", "2026-11-24 10:30:00")]
    f = figs(tmp_path, rows, None)
    assert f["sla_source"] == {"resolution": "none", "response": "none"}
    assert f["sla_resolution"] == rate(0, 0, 2) and f["sla_response"] == rate(0, 0, 2)
    assert figures.rate_value(f["sla_resolution"]) is None
    assert figures.describe_rate(f["sla_resolution"]) == "not provided"


def test_source_mixed_resolution_blank_response_present(tmp_path):
    # Response flags come from the tool; resolution is worked out. P2 Mon 23 Nov 09:00 -> 16:00 = 25200 s <= 28800: met.
    # The tool's response flag is kept as written ("false" although 10 min would have been inside 30 min).
    rows = [tk("P2", "2026-11-23 09:00:00", "2026-11-23 16:00:00", "2026-11-23 09:10:00", sla_response_met="false")]
    f = figs(tmp_path, rows, mix())
    assert f["sla_source"] == {"resolution": "calculated", "response": "tool"}
    assert f["sla_resolution"] == rate(1, 1)
    assert f["sla_response"] == rate(0, 1)
    f = figs(tmp_path, rows, None)
    assert f["sla_source"] == {"resolution": "none", "response": "tool"}
    assert f["sla_resolution"] == rate(0, 0, 1) and f["sla_response"] == rate(0, 1)


def test_source_mixed_resolution_present_response_blank(tmp_path):
    rows = [tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:30:00", "2026-11-23 10:20:00", sla_resolution_met="false")]
    f = figs(tmp_path, rows, mix())
    # response: 1200 s > 900 s: not met (worked out); resolution: the tool's false
    assert f["sla_source"] == {"resolution": "tool", "response": "calculated"}
    assert f["sla_resolution"] == rate(0, 1) and f["sla_response"] == rate(0, 1)


def test_cancelled_ticket_flags_do_not_make_the_source_tool(tmp_path):
    rows = [tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:30:00"),
            row(client="Acme", priority="P1", status="cancelled", opened_at="2026-11-23 11:00:00",
                sla_resolution_met="true", sla_response_met="false")]
    f = figs(tmp_path, rows, mix())
    assert f["sla_source"] == {"resolution": "calculated", "response": "calculated"}
    assert f["sla_resolution"] == rate(1, 1)
    f = figs(tmp_path, rows, None)
    assert f["sla_source"] == {"resolution": "none", "response": "none"}
    assert f["cancelled"] == 1


def test_another_clients_flags_do_not_make_this_client_tool(tmp_path):
    rows = [tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:30:00"),
            row(client="Other", priority="P1", opened_at="2026-11-23 10:00:00", resolved_at="2026-11-23 10:30:00",
                sla_resolution_met="false", sla_response_met="false")]
    f = figs(tmp_path, rows, mix())
    assert f["sla_source"] == {"resolution": "calculated", "response": "calculated"}
    assert f["sla_resolution"] == rate(1, 1)


def test_a_flag_on_an_unresolved_ticket_still_means_the_tool_gives_flags(tmp_path):
    # "blank on every non-cancelled ticket of the client" is the test: an open ticket with a flag counts as a flag.
    rows = [tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:30:00"),
            row(client="Acme", priority="P1", opened_at="2026-11-23 11:00:00", sla_resolution_met="false")]
    f = figs(tmp_path, rows, mix())
    assert f["sla_source"] == {"resolution": "tool", "response": "calculated"}
    assert f["sla_resolution"] == rate(0, 0, 1)  # the resolved ticket has no flag from the tool: blank


def test_settings_for_another_client_stop_period_figures(tmp_path):
    rows = [tk("P1", "2026-11-23 10:00:00", "2026-11-23 10:30:00")]
    with pytest.raises(ValueError):
        figs(tmp_path, rows, make(client="Other"))


def test_month_figures_pass_settings_through(tmp_path):
    path = write_tickets(tmp_path, mixed_batch())
    df, raw = figures.load(path)
    f = figures.month_figures(df, raw, "Acme", "2026-11", sla=mix())
    assert f["sla_resolution"] == rate(7, 11) and f["month"] == "2026-11"


# ----------------------------------------------------------------------------------------------------------------
# Report level

def settings_file(tmp_path, client="Acme", holidays="2026 = []", name="sla.toml", replace=()):
    text = sm.template(client, holiday_lines=holidays)
    for a, b in replace:
        assert a in text
        text = text.replace(a, b)
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def sla_rows(priority, met, total, response=None):
    """`total` tickets of one priority resolved in March 2026, `met` with the resolution flag true, the rest false.
    response: how many have the response flag true (default all)."""
    response = total if response is None else response
    return [resolved("Acme", "2026-03", priority=priority, sla_res="true" if i < met else "false",
                     sla_response_met="true" if i < response else "false") for i in range(total)]


def sla_file(tmp_path, per_priority=None, overall_resolution=0.9, overall_response="none", client="Acme",
             name="sla_all24.toml"):
    from tests.test_report import sla_file as base
    return base(tmp_path, client=client, overall_resolution=overall_resolution, overall_response=overall_response,
                per_priority=per_priority, name=name)


def risk_bullets(tmp_path, rows, **kw):
    doc, charts = build(tmp_path, rows, **kw)
    return bullets(doc), doc, charts


def test_no_settings_bullet_and_no_targets(tmp_path):
    b, doc, charts = risk_bullets(tmp_path, sla_rows("P2", 5, 10))
    assert "No SLA settings were given for this client, so SLA targets were not checked." in b
    assert not any("below the" in x for x in b)
    assert charts.calls["sla_trend"][2] is None and charts.calls["sla_by_priority_targets"] is None


def test_priority_resolution_bullet_fires_below_target(tmp_path):
    # P2 target 90%: 8 of 10 = 80.0% (10 tickets, not a small sample) -> fires. Overall target "none".
    sla = sla_file(tmp_path, per_priority={"P2": ("none", 0.9)}, overall_resolution="none")
    b, _, _ = risk_bullets(tmp_path, sla_rows("P2", 8, 10), sla_settings=sla)
    assert "P2 resolution SLA met is 80.0%, below the P2 target of 90.0%." in b
    assert sum("below the" in x for x in b) == 1


def test_priority_resolution_bullet_silent_exactly_at_target(tmp_path):
    # 9 of 10 = 0.9, target 0.9: not below -> no bullet
    sla = sla_file(tmp_path, per_priority={"P2": ("none", 0.9)}, overall_resolution="none")
    b, _, _ = risk_bullets(tmp_path, sla_rows("P2", 9, 10), sla_settings=sla)
    assert not any("below the" in x for x in b)


def test_priority_resolution_bullet_silent_above_target(tmp_path):
    sla = sla_file(tmp_path, per_priority={"P2": ("none", 0.9)}, overall_resolution="none")
    b, _, _ = risk_bullets(tmp_path, sla_rows("P2", 10, 10), sla_settings=sla)
    assert not any("below the" in x for x in b)


def test_priority_without_target_never_fires(tmp_path):
    # P3 has no target ("none"): 0 of 10 met gives no bullet. P4 target 50%: 0 of 10 fires.
    sla = sla_file(tmp_path, per_priority={"P4": ("none", 0.5)}, overall_resolution="none")
    b, _, _ = risk_bullets(tmp_path, sla_rows("P3", 0, 10) + sla_rows("P4", 0, 10), sla_settings=sla)
    assert "P4 resolution SLA met is 0.0%, below the P4 target of 50.0%." in b
    assert not any(x.startswith("P3 ") for x in b)


def test_priority_response_bullet_and_small_sample_wording(tmp_path):
    # P1 response target 95%: 3 tickets, no response flag true -> 0.0%, small sample (fewer than 10)
    sla = sla_file(tmp_path, per_priority={"P1": (0.95, "none")}, overall_resolution="none")
    b, _, _ = risk_bullets(tmp_path, sla_rows("P1", 3, 3, response=0), sla_settings=sla)
    assert "P1 response SLA met is 0.0% (0 of 3, small sample), below the P1 target of 95.0%." in b
    # 10 tickets, 9 with response met = 90.0% < 95% -> fires, no small-sample note
    b, _, _ = risk_bullets(tmp_path, sla_rows("P1", 10, 10, response=9), sla_settings=sla, name="r2.docx")
    assert "P1 response SLA met is 90.0%, below the P1 target of 95.0%." in b


def test_priority_with_no_known_flags_never_fires(tmp_path):
    # P2 has a target but the only tickets are P3: P2's rate is "not provided" -> no bullet
    sla = sla_file(tmp_path, per_priority={"P2": (0.9, 0.9)}, overall_resolution="none")
    b, _, _ = risk_bullets(tmp_path, sla_rows("P3", 10, 10), sla_settings=sla)
    assert not any(x.startswith("P2 ") for x in b)


def test_overall_resolution_and_response_bullets(tmp_path):
    # overall resolution target 90%: 8 of 10 = 80.0% -> "Resolution SLA met is 80.0%, below the target of 90.0%."
    # overall response target 99%: 9 of 10 = 90.0% -> "Response SLA met is 90.0%, below the target of 99.0%."
    sla = sla_file(tmp_path, overall_resolution=0.9, overall_response=0.99)
    b, _, _ = risk_bullets(tmp_path, sla_rows("P2", 8, 10, response=9), sla_settings=sla)
    assert "Resolution SLA met is 80.0%, below the target of 90.0%." in b
    assert "Response SLA met is 90.0%, below the target of 99.0%." in b


def test_two_priorities_fire_independently_and_in_priority_order(tmp_path):
    sla = sla_file(tmp_path, per_priority={"P1": ("none", 0.95), "P3": ("none", 0.85)}, overall_resolution="none")
    # P1: 9 of 10 = 90.0% < 95 fires. P3: 17 of 20 = 85.0%: not below 85 -> silent.
    b, _, _ = risk_bullets(tmp_path, sla_rows("P1", 9, 10) + sla_rows("P3", 17, 20), sla_settings=sla)
    assert "P1 resolution SLA met is 90.0%, below the P1 target of 95.0%." in b
    assert not any(x.startswith("P3 ") for x in b)


def test_targets_table_rows(tmp_path):
    sla = sla_file(tmp_path, per_priority={"P1": (0.95, 0.9), "P2": ("none", 0.8)}, overall_resolution=0.85,
                   overall_response=0.955)
    _, doc, _ = risk_bullets(tmp_path, sla_rows("P2", 10, 10), sla_settings=sla)
    tables = [t for t in doc.tables if [c.text for c in t.rows[0].cells][:3] == ["Priority", "Respond within",
                                                                                "Resolve within"]]
    assert len(tables) == 1
    rows = table_rows(tables[0])
    # the sla_file helper: P1 0.25 h / 4 h, P2 0.5 h / 8 h, P3 4 h / 72 h, P4 8 h / 120 h, all around the clock
    assert rows["P1"] == ["15 min", "4 h", "around the clock", "95%", "90%"]       # 0.25 h = 900 s = 15 min
    assert rows["P2"] == ["30 min", "8 h", "around the clock", "-", "80%"]
    assert rows["P3"] == ["4 h", "72 h", "around the clock", "-", "-"]
    assert rows["P4"] == ["8 h", "120 h", "around the clock", "-", "-"]
    assert rows["All priorities"] == ["-", "-", "-", "95.5%", "85%"]


def test_targets_table_absent_without_settings(tmp_path):
    doc, _ = build(tmp_path, sla_rows("P2", 10, 10))
    assert not any([c.text for c in t.rows[0].cells][:2] == ["Priority", "Respond within"] for t in doc.tables)


def test_targets_table_shows_business_clock(tmp_path):
    p = settings_file(tmp_path)
    doc, _ = build(tmp_path, sla_rows("P2", 10, 10), sla_settings=p)
    t = [t for t in doc.tables if t.rows[0].cells[1].text == "Respond within"][0]
    rows = table_rows(t)
    assert rows["P1"][2] == "around the clock" and rows["P2"][2] == "business hours"
    assert rows["P2"][:2] == ["30 min", "8 h"] and rows["P3"][:2] == ["4 h", "24 h"]


@pytest.mark.parametrize("seconds, text", [(900, "15 min"), (1800, "30 min"), (60, "1 min"), (3600, "1 h"),
                                          (14400, "4 h"), (5400, "1.5 h"), (45, "45 s"), (90, "90 s"),
                                          (86400 * 5, "120 h"), (3660, "1 h 1 min"), (3601, "3,601 s")])
def test_duration_text(seconds, text):
    assert report.duration_text(seconds) == text


@pytest.mark.parametrize("value, text", [(None, "-"), (0.95, "95%"), (0.9, "90%"), (0.955, "95.5%"), (1.0, "100%"),
                                         (0.999, "99.9%")])
def test_target_text(value, text):
    assert report.target_text(value) == text


def test_charts_get_the_targets(tmp_path):
    sla = sla_file(tmp_path, per_priority={"P1": (0.95, 0.9), "P2": ("none", 0.8)}, overall_resolution=0.85)
    _, _, charts = risk_bullets(tmp_path, sla_rows("P2", 10, 10), sla_settings=sla)
    months, values, target = charts.calls["sla_trend"]
    assert target == 0.85 and months == ["2026-03"] and values == [1.0]
    assert charts.calls["sla_by_priority_targets"] == [0.9, 0.8, None, None]


def test_charts_get_none_when_overall_target_is_none(tmp_path):
    sla = sla_file(tmp_path, overall_resolution="none")
    _, _, charts = risk_bullets(tmp_path, sla_rows("P2", 10, 10), sla_settings=sla)
    assert charts.calls["sla_trend"][2] is None
    assert charts.calls["sla_by_priority_targets"] == [None, None, None, None]


BUSINESS_SENTENCE = ("The SLA clock runs in business hours (Mon-Fri 08:00-18:00, public holidays excluded) for P2, P3, P4 "
                     "and around the clock for P1. Time on hold is not taken off.")
CALC_WORDS = "worked out from the ticket times and this client's SLA settings"
TOOL_WORDS = "as recorded by the ticket tool"


def paragraphs(doc):
    return [p.text for p in doc.paragraphs]


def test_source_sentence_tool(tmp_path):
    doc, _ = build(tmp_path, sla_rows("P2", 10, 10), sla_settings=settings_file(tmp_path))
    assert f"Resolution and response SLA met: {TOOL_WORDS}." in paragraphs(doc)
    assert not any("The SLA clock runs" in p for p in paragraphs(doc))


def test_source_sentence_without_settings_and_flags(tmp_path):
    rows = [resolved("Acme", "2026-03", sla_res="", sla_response_met="") for _ in range(3)]
    doc, _ = build(tmp_path, rows)
    assert ("Resolution and response SLA met: not provided (the export has no SLA flags and no SLA settings were given "
            "to work them out).") in paragraphs(doc)


def test_source_sentence_calculated_and_worked_out_numbers(tmp_path):
    # P2 (business, resolve 8 h): 8 tickets Mon 9 Mar 09:00 -> 16:00 = 25200 s: met. 2 tickets Fri 13 Mar 16:00 ->
    # Mon 16 Mar 15:00 = 2 h + 7 h = 32400 s > 28800: not met. Resolution 8 of 10 = 80.0%. No flags in the file.
    rows = [row(client="Acme", priority="P2", opened_at="2026-03-09 09:00:00", resolved_at="2026-03-09 16:00:00")
            for _ in range(8)]
    rows += [row(client="Acme", priority="P2", opened_at="2026-03-13 16:00:00", resolved_at="2026-03-16 15:00:00")
             for _ in range(2)]
    doc, charts = build(tmp_path, rows, sla_settings=settings_file(tmp_path))
    assert (f"Resolution and response SLA met: {CALC_WORDS}. {BUSINESS_SENTENCE}") in paragraphs(doc)
    b = bullets(doc)
    assert "P2 resolution SLA met is 80.0%, below the P2 target of 90.0%." in b
    assert "Resolution SLA met is 80.0%, below the target of 90.0%." in b
    assert not any("response SLA met is" in x.lower() for x in b)  # no first responses: response not provided
    sla_by_priority_row = table_rows([t for t in doc.tables if t.rows[0].cells[0].text == "Priority"
                                      and t.rows[0].cells[1].text == "Resolution SLA met"][0])
    assert sla_by_priority_row["P2"][0] == "80.0% (8 of 10)"
    assert sla_by_priority_row["P2"][1] == "not provided"


def test_source_sentence_mixed(tmp_path):
    # resolution flags blank, response flags present
    rows = [resolved("Acme", "2026-03", priority="P2", sla_res="") for _ in range(3)]
    doc, _ = build(tmp_path, rows, sla_settings=settings_file(tmp_path))
    assert (f"Resolution SLA met: {CALC_WORDS}. Response SLA met: {TOOL_WORDS}. {BUSINESS_SENTENCE}") in paragraphs(doc)


def test_source_sentence_all_24x7_only_names_around_the_clock():
    sla = all_24x7()
    text = report.sla_source_text({"resolution": "calculated", "response": "calculated"}, sla)
    assert text.endswith("The SLA clock runs around the clock for P1, P2, P3, P4. Time on hold is not taken off.")
    assert "business hours" not in text.split("clock runs")[1]


def test_source_sentence_function_cases():
    sla = mix()
    assert report.sla_source_text({"resolution": "tool", "response": "tool"}, sla) == \
        f"Resolution and response SLA met: {TOOL_WORDS}."
    assert report.sla_source_text({"resolution": "none", "response": "none"}, None).startswith(
        "Resolution and response SLA met: not provided")
    mixed = report.sla_source_text({"resolution": "tool", "response": "calculated"}, sla)
    assert mixed.startswith(f"Resolution SLA met: {TOOL_WORDS}. Response SLA met: {CALC_WORDS}. The SLA clock runs in "
                            "business hours (Mon-Fri 08:00-18:00, public holidays excluded) for P2, P3 and around the "
                            "clock for P1, P4.")


def test_settings_for_another_client_stop_the_report(tmp_path):
    sla = sla_file(tmp_path, client="Other Ltd")
    with pytest.raises(SettingsError) as e:
        build(tmp_path, sla_rows("P2", 10, 10), sla_settings=sla)
    assert "Other Ltd" in str(e.value) and "Acme" in str(e.value)
    assert not (tmp_path / "r.docx").exists()


def test_report_stops_when_a_business_ticket_needs_an_unlisted_year(tmp_path):
    # Template settings (P2 business) list 2026 only; a P2 ticket opened Dec 2025 is resolved in March 2026.
    rows = [resolved("Acme", "2026-03", priority="P2", sla_res="", sla_response_met="") for _ in range(2)]
    rows += [row(client="Acme", priority="P2", opened_at="2025-12-30 09:00:00", resolved_at="2026-03-05 10:00:00")]
    with pytest.raises(figures.MissingHolidays):
        build(tmp_path, rows, sla_settings=settings_file(tmp_path))


# Checker review (Step 8): with the tool's own flags the time targets in the table were not used; the report says so.
TOOL_NOTE = "they were not used to work out those figures."


def test_note_under_targets_table_only_when_tool_flags_used(tmp_path):
    from tests.test_report import calm, sla_file
    doc, _ = build(tmp_path, calm("2026-03"), client="Calm", sla_settings=sla_file(tmp_path, client="Calm"))
    assert any(TOOL_NOTE in p.text for p in doc.paragraphs)  # calm() tickets carry tool flags
    rows = [resolved("Calm", "2026-03", sla_res="", sla_response_met="") for _ in range(3)]
    doc, _ = build(tmp_path, rows, client="Calm", sla_settings=sla_file(tmp_path, client="Calm"), name="b.docx")
    assert not any(TOOL_NOTE in p.text for p in doc.paragraphs)  # all worked out: no note
