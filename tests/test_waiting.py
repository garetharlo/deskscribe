"""Waiting-for-customer time taken off worked-out resolution SLAs. All data is made up; every expected number is worked
out by hand in a comment next to its case.

Calendar used: Fri 2026-11-20, Mon 11-23, Tue 11-24 (a made-up public holiday), Wed 11-25, Fri 11-27, Sat 11-28,
Sun 11-29, Mon 11-30. Business hours Mon-Fri 08:00-18:00.
Targets (mix): P1 around the clock, resolve 4 h = 14400 s; P2 business, 8 h = 28800 s; P3 business, 24 h = 86400 s;
P4 around the clock, 120 h.
"""
from __future__ import annotations

import csv
import io
import tomllib
from dataclasses import replace
from datetime import datetime, time, timedelta
from urllib.parse import urlencode

import pytest
from docx import Document
from openpyxl import Workbook

from servicebrief import batch, columns, commentary, figures, history, page, report, settings_edit, sla_settings
from servicebrief.readers import mapped, matching, xlsx
from servicebrief.readers.mapped import ReaderStop, waiting_seconds
from servicebrief.sla_settings import SettingsError, WaitingRule
from servicebrief.ticket_format import COLUMNS, check_file
from tests.test_page import (DEMO, LIN, MONTH, VEL, demo_rows, location_run, post_check, request,  # noqa: F401
                             server, servicenow_export)
from tests.test_page_remember import SLA_LIN, SLA_VEL, make, screen2, stored
from tests.test_page_settings import NEW, fields_of, open_form, save, settings
from tests.test_report import NAMES, FakeCharts, row
from tests.test_sla_calc import mix

WITH = [*COLUMNS, "waiting_seconds"]
SECTION = '\n[waiting_time]\ntake_off = true\ncolumn = "On hold minutes"\nunit = "minutes"\nmeasured_in = "calendar"\n'
COUNTS = ("used", "no_value", "not_usable", "other_clock")


def sla(basis="calendar"):
    return replace(mix(), waiting=WaitingRule("On hold minutes", "minutes", basis))


def write(tmp_path, rows, header=WITH, name="tickets.csv"):
    path = tmp_path / name
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header, restval="", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    assert check_file(path) == []
    return path


def ticket(priority, opened, resolved, waiting, **kw):
    r = row(priority=priority, opened_at=f"2026-{opened}:00", resolved_at=f"2026-{resolved}:00", **kw)
    r["waiting_seconds"] = waiting
    return r


def tickets():
    return [
        # A: Fri 20:00 -> Sat 02:00 = 21600 s around the clock; 21600 - 7200 = 14400: exactly on target
        ticket("P1", "11-27 20:00", "11-28 02:00", "7200"),
        # B: Sat 10:00 -> 15:00 = 18000; - 3599 = 14401: one second over
        ticket("P1", "11-28 10:00", "11-28 15:00", "3599"),
        # C: Sun 08:00 -> 09:00 = 3600; waiting equals the whole time: used, 0 <= target
        ticket("P1", "11-29 08:00", "11-29 09:00", "3600"),
        # D: Sun 08:00 -> 14:00 = 21600; waiting 21601 is longer than the ticket: full time, over
        ticket("P1", "11-29 08:00", "11-29 14:00", "21601"),
        # E: the same with no value: full time, over
        ticket("P1", "11-29 08:00", "11-29 14:00", ""),
        # F: Mon 08:00 -> 09:00 = 3600, waiting 0 (a real value): met
        ticket("P1", "11-23 08:00", "11-23 09:00", "0"),
        # G: P2 Fri 20th 09:00 -> Mon 23rd 17:00: business 9 h + 9 h = 64800; - 36000 = 28800: on target
        ticket("P2", "11-20 09:00", "11-23 17:00", "36000"),
        # H: P2 Mon 08:00 -> Wed 09:00: business 36000 (Mon) + 0 (holiday) + 3600 = 39600; - 10799 = 28801: over
        ticket("P2", "11-23 08:00", "11-25 09:00", "10799"),
        # I: P3 Fri 17:00 -> Mon 09:00: business 7200 (calendar 230400); waiting 7201 is longer than the business time
        ticket("P3", "11-27 17:00", "11-30 09:00", "7201"),
        # J: P2 Mon 08:00 -> 09:00, no value
        ticket("P2", "11-23 08:00", "11-23 09:00", ""),
    ]


def paths(path, settings_, month="2026-11"):
    """The result of each calculation path on its own, then of the checked engine."""
    df, rows = figures.load(path)
    start, end = figures.month_bounds(month)
    return (figures._figures_a(df, "Acme", start, end, start, settings_),
            figures._figures_b(rows, "Acme", start, end, start, settings_),
            figures.month_figures(df, rows, "Acme", month, sla=settings_))


def rate(num, den):
    return {"num": num, "den": den, "blank": 0}


def counts(f):
    return {k: f["sla_waiting"][k] for k in COUNTS}


# ---------------------------------------------------------------------------------------------------------------
# Figures

@pytest.mark.parametrize("basis, expected_counts, total, by_priority", [
    # calendar: A B C F used (4), E no value, D not usable, G H I J are business-hours priorities (4).
    # met: A C F (P1 3 of 6), I J (their full business time: G 64800 and H 39600 are over): 5 of 10
    ("calendar", {"used": 4, "no_value": 1, "not_usable": 1, "other_clock": 4}, 5,
     {"P1": (3, 6), "P2": (1, 3), "P3": (1, 1)}),
    # business: G H used, J no value, I not usable (7201 > 7200), the six P1 not adjusted.
    # met: C F (full time) of P1; G J of P2; I of P3: 5 of 10
    ("business", {"used": 2, "no_value": 1, "not_usable": 1, "other_clock": 6}, 5,
     {"P1": (2, 6), "P2": (2, 3), "P3": (1, 1)}),
])
def test_both_paths_by_hand(tmp_path, basis, expected_counts, total, by_priority):
    for f in paths(write(tmp_path, tickets()), sla(basis)):
        assert f["sla_waiting"] == {"state": "applied", "basis": basis, **expected_counts}
        assert f["resolved"] == 10 == sum(expected_counts.values())
        assert f["sla_resolution"] == rate(total, 10)
        for p, (n, d) in by_priority.items():
            assert f["sla_resolution_by_priority"][p] == rate(n, d), p


def test_off_is_today_and_only_resolution_flags_change(tmp_path):
    rows = tickets()
    for r in rows:
        r["first_response_at"] = r["resolved_at"]
    path = write(tmp_path, rows)
    off = paths(path, mix())[2]
    # off: only C F (P1), I and J are within target on the full time
    assert "sla_waiting" not in off and off["sla_resolution"] == rate(4, 10)
    for basis in ("calendar", "business"):
        on = paths(path, sla(basis))[2]
        for key in set(off) - {"sla_resolution", "sla_resolution_by_priority", "reassignment_cost",
                               "category_effort"}:
            assert on[key] == off[key], key  # response SLA, cycle time and the rest are untouched
    # the setting off reads a file with the column exactly as one without it
    assert paths(write(tmp_path, rows, COLUMNS, "plain.csv"), mix())[2] == off


def test_tool_flags_are_used_as_they_are(tmp_path):
    rows = tickets()
    for r in rows:
        r["sla_resolution_met"] = "false"
    for header in (WITH, COLUMNS):  # no column needed when nothing is worked out
        for f in paths(write(tmp_path, rows, header), sla()):
            assert f["sla_waiting"] == {"state": "tool_flags", "basis": "calendar", **dict.fromkeys(COUNTS, 0)}
            assert f["sla_resolution"] == rate(0, 10)


def test_a_file_without_the_column_stops_both_paths_and_an_all_blank_one_does_not(tmp_path):
    path = write(tmp_path, tickets(), COLUMNS)
    df, rows = figures.load(path)
    start, end = figures.month_bounds("2026-11")
    for call in (lambda: figures._figures_a(df, "Acme", start, end, None, sla()),
                 lambda: figures._figures_b(rows, "Acme", start, end, None, sla())):
        with pytest.raises(figures.WaitingNotRead, match="read the export again with the SLA settings"):
            call()
    blank = write(tmp_path, [dict(r, waiting_seconds="") for r in tickets()], name="blank.csv")
    for f in paths(blank, sla()):
        assert counts(f) == {"used": 0, "no_value": 6, "not_usable": 0, "other_clock": 4}
        assert f["sla_resolution"] == rate(4, 10)


def test_counts_that_do_not_add_up_stop(tmp_path):
    f = paths(write(tmp_path, tickets()), sla())[2]
    f["sla_waiting"]["used"] += 1
    assert "waiting time counts do not add up" in " ".join(figures._self_checks(f, "x"))


# ---------------------------------------------------------------------------------------------------------------
# Settings

def toml_for(extra="", client="Acme"):
    return sla_settings.template(client) + extra


def test_settings_off_on_and_template():
    assert sla_settings.parse_settings(tomllib.loads(toml_for()), "Acme").waiting is None
    on = sla_settings.parse_settings(tomllib.loads(toml_for(SECTION)), "Acme")
    assert on.waiting == WaitingRule("On hold minutes", "minutes", "calendar")
    off = tomllib.loads(toml_for(SECTION.replace("true", "false")))
    assert sla_settings.parse_settings(off, "Acme").waiting is None
    # the template's commented lines, uncommented, pass the strict reader
    text = toml_for()
    for line in SECTION.strip().splitlines():
        assert f"# {line}" in text
        text = text.replace(f"# {line}", line)
    assert sla_settings.parse_settings(tomllib.loads(text), "Acme").waiting == on.waiting


@pytest.mark.parametrize("old, new, words", [
    ("take_off = true\n", "", "missing setting.s. take_off"), ('unit = "minutes"\n', "", "missing setting.s. unit"),
    ("take_off = true", 'take_off = "yes"', "must be true or false"),
    ('"On hold minutes"', '"  "', "column"), ('"minutes"', '"days"', "must be one of"),
    ('"calendar"', '"24x7"', "must be"), ("take_off = true", "take_off = true\nsubtract = 1", "unknown setting.s."),
    ("[waiting_time]", "[waiting_times]", "unknown setting.s. waiting_times")])
def test_bad_settings_stop(old, new, words):
    with pytest.raises(SettingsError, match=words):
        sla_settings.parse_settings(tomllib.loads(toml_for(SECTION.replace(old, new))), "Acme")


# ---------------------------------------------------------------------------------------------------------------
# The input

@pytest.mark.parametrize("value, unit, seconds", [
    ("5400", "seconds", 5400), ("0", "seconds", 0), ("90", "minutes", 5400), ("90.5", "minutes", 5430),
    ("0.0125", "minutes", 1), ("1.5", "hours", 5400), ("30:15", "h:mm", 108900), ("0:00", "h:mm", 0),
    ("100:00:59", "h:mm:ss", 360059), ("", "minutes", None), ("  ", "h:mm", None)])
def test_each_unit(value, unit, seconds):
    assert waiting_seconds(value, unit) == seconds


@pytest.mark.parametrize("value, unit", [
    ("-1", "seconds"), ("1.5", "seconds"), ("-5", "minutes"), ("1,5", "hours"), ("1,000", "minutes"),
    ("1 000", "minutes"), ("1'000", "seconds"), ("2 days", "hours"), ("1:30", "minutes"), ("90", "h:mm"),
    ("1:60", "h:mm"), ("1:5", "h:mm"), ("1:30", "h:mm:ss"), ("1:30:00", "h:mm"), ("1:00:60", "h:mm:ss"),
    ("1e3", "minutes"), (".5", "hours"), ("12345678901", "seconds"), ("١", "seconds")])
def test_anything_else_is_refused(value, unit):
    with pytest.raises(ValueError):
        waiting_seconds(value, unit)


# ---------------------------------------------------------------------------------------------------------------
# The reader

MAP = {"tool": "Test", "client": {"column": "Company"}, "columns": {"ticket_id": "Number"},
       "dates": {"opened_at": "Opened", "resolved_at": "Resolved"},
       "values": {"type": {"fixed": "incident"}, "priority": {"fixed": "P1"}, "status": {"fixed": "resolved"}}}
HEAD = ["Number", "Company", "Opened", "Resolved", "On hold minutes", "Paused"]
RULE = WaitingRule("On hold minutes", "minutes", "calendar")


def line(n, client="Acme", minutes="", paused=""):
    return [f"T{n}", client, "2026-11-23 08:00:00", "2026-11-23 18:00:00", minutes, paused]


def export(tmp_path, lines, head=HEAD, name="export.csv"):
    path = tmp_path / name
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([head, *lines])
    return path


def read(path, waiting=None):
    return mapped.read(path, "test", mapping=MAP, waiting=waiting)


def test_each_rule_applies_to_its_own_client_only(tmp_path):
    path = export(tmp_path, [line(1, minutes="30", paused="9:00"), line(2, minutes="0"), line(3),
                             line(4, "Borealis  Ltd", minutes="junk", paused="1:30"), line(5, "Cobalt", minutes="x")])
    rows, _, _, notes = read(path, {"Acme": RULE, "Borealis Ltd": WaitingRule("Paused", "h:mm", "business")})
    assert [r["waiting_seconds"] for r in rows] == ["1800", "0", "", "5400", ""]
    assert any(n.startswith("waiting_seconds:") for n in notes)
    assert not any("On hold" in n or "Paused" in n for n in notes)
    out = tmp_path / "common.csv"
    mapped.write(rows, out, notes)
    assert out.read_text(encoding="utf-8").splitlines()[0] == ",".join(WITH) and check_file(out) == []


def test_off_gives_the_same_file_as_before(tmp_path):
    path = export(tmp_path, [line(1, minutes="junk")])
    for waiting in (None, {}, {"Somebody Else": RULE}):
        rows, _, _, notes = read(path, waiting)
        mapped.write(rows, tmp_path / "common.csv", notes)
        assert (tmp_path / "common.csv").read_text(encoding="utf-8").splitlines()[0] == ",".join(COLUMNS)
        assert not any("waiting" in n for n in notes)


@pytest.mark.parametrize("head, words", [
    ([*HEAD[:4], "Renamed", "Paused"], "which this export does not have"),
    ([*HEAD[:4], "On hold minutes", "On hold minutes"], "appears more than once")])
def test_a_missing_or_repeated_column_stops(tmp_path, head, words):
    with pytest.raises(ReaderStop, match=words) as e:
        read(export(tmp_path, [line(1)], head), {"Acme": RULE})
    assert "missing column" not in str(e.value)  # that wording would point the page at another ticket tool
    read(export(tmp_path, [line(1, "Cobalt")], head), {"Acme": RULE})  # no ticket of that client: nothing to read


def test_bad_values_stop_with_their_line_numbers_only(tmp_path):
    path = export(tmp_path, [line(1, minutes="5"), line(2, minutes="-3"), line(3, minutes="1,5"),
                             line(4, minutes="Zed Secret")])
    with pytest.raises(ReaderStop) as e:
        read(path, {"Acme": RULE})
    assert "3 waiting time(s)" in str(e.value) and "line(s) 3, 4, 5." in str(e.value)
    assert "Secret" not in str(e.value) and "-3" not in str(e.value)


def test_common_format_headers(tmp_path):
    good = write(tmp_path, tickets())
    assert check_file(good) == []
    for header, value in (([*COLUMNS[:-1], "waiting_seconds", COLUMNS[-1]], "5"), ([*WITH, "x"], "5")):
        p = tmp_path / "h.csv"
        p.write_text(",".join(header) + "\n", encoding="utf-8")
        assert "header does not match" in check_file(p)[0]
    for value in ("-1", "1.5", "x"):
        p = tmp_path / "v.csv"
        r = dict(tickets()[0], waiting_seconds=value)
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=WITH)
            w.writeheader()
            w.writerow(r)
        assert "waiting_seconds" in check_file(p)[0]


def servicenow_row():
    """One made-up ticket under every ServiceNow column, with a waiting column added."""
    m = mapped.load_map("servicenow")
    head = ["number", "company", "opened_at", "first_response_at", "resolved_at", "closed_at", "priority", "state",
            "sys_class_name", "contact_type", "category", "subcategory", "assignment_group", "short_description",
            *(s["column"] for k in ("counts", "flags") for s in m[k].values()), *m["person_columns"], "On hold minutes"]
    r = dict.fromkeys(head, "")
    r.update(number="T1", company="Acme", opened_at="2026-11-23 08:00:00", resolved_at="2026-11-23 09:00:00",
             priority="1 - Critical", state="Resolved", sys_class_name="incident")
    r["On hold minutes"] = "30"
    return r


# ---------------------------------------------------------------------------------------------------------------
# Excel

def workbook(path, cells, formats=None, head=HEAD):
    """One ticket per entry of `cells` (the waiting cell); formats: {entry index: number format}."""
    wb = Workbook()
    ws = wb.active
    ws.append(head)
    for n, value in enumerate(cells):
        ws.append([f"T{n}", "Acme", datetime(2026, 11, 23, 8), datetime(2026, 11, 23, 18), value, None])
        if formats and n in formats:
            ws.cell(ws.max_row, 5).number_format = formats[n]
    wb.save(path)
    return path


def seconds_of(path, unit):
    rows, _, _, _ = read(path, {"Acme": WaitingRule("On hold minutes", unit, "calendar")})
    return [r["waiting_seconds"] for r in rows]


def test_excel_numbers_are_numbers_in_the_declared_unit(tmp_path):
    path = workbook(tmp_path / "a.xlsx", [90, 90.5, 0, None, "45"], {1: "0.00"})
    assert seconds_of(path, "minutes") == ["5400", "5430", "0", "", "2700"]
    assert seconds_of(workbook(tmp_path / "b.xlsx", [5400, 0]), "seconds") == ["5400", "0"]
    assert seconds_of(workbook(tmp_path / "c.xlsx", [1.5]), "hours") == ["5400"]


@pytest.mark.parametrize("unit", ["h:mm", "h:mm:ss"])
def test_excel_durations_are_converted_for_the_clock_units(tmp_path, unit):
    # 30 h 15 min = 108900 s; 0; 25 h 0 min 30 s = 90030 s
    values = [timedelta(hours=30, minutes=15), timedelta(0), timedelta(hours=25, seconds=30)]
    path = workbook(tmp_path / "d.xlsx", values, {0: "[h]:mm", 1: "[h]:mm:ss", 2: "[h]:mm:ss"})
    assert seconds_of(path, unit) == ["108900", "0", "90030"]


@pytest.mark.parametrize("value, fmt, unit", [
    (timedelta(hours=2), "[h]:mm", "minutes"), (timedelta(hours=2), "[h]:mm", "seconds"),
    (time(2, 30), "h:mm", "h:mm"), (time(2, 30), "h:mm:ss", "h:mm:ss"), (0.5, "General", "h:mm"),
    (90, "General", "h:mm"), (datetime(2026, 11, 1), "dd.mm.yyyy", "minutes"), (-5, "General", "minutes"),
    (1.5, "General", "seconds"), (0.5, "0%", "hours"), (90, '0 "min"', "minutes"), (True, "General", "seconds"),
    ("=A1", "General", "minutes"), ("#N/A", "General", "minutes")])
def test_other_excel_cells_stop_with_row_and_column(tmp_path, value, fmt, unit):
    path = workbook(tmp_path / "e.xlsx", [None, value], {1: fmt})
    with pytest.raises(ReaderStop) as e:
        seconds_of(path, unit)
    assert "row(s) 3." in str(e.value) and "row 3, column 'On hold minutes' (cell E3)" in str(e.value)


def test_excel_common_file_with_the_column(tmp_path):
    path = tmp_path / "common.xlsx"
    wb = Workbook()
    wb.active.append(WITH)
    for r in tickets():
        wb.active.append([int(r[c]) if c == "waiting_seconds" and r[c] else r[c] or None for c in WITH])
    wb.save(path)
    assert check_file(path) == []
    assert paths(path, sla())[2] == paths(write(tmp_path, tickets()), sla())[2]


def test_an_extra_column_raises_no_question(tmp_path):
    path = export(tmp_path, [list(servicenow_row().values())], list(servicenow_row()))
    assert matching.questions(path, mapped.load_map("servicenow")) == []


# ---------------------------------------------------------------------------------------------------------------
# The command line reader

def test_columns_cli_takes_the_settings(tmp_path):
    r = servicenow_row()
    sn = export(tmp_path, [list(r.values())], list(r), "sn.csv")
    settings_file = tmp_path / "sla.toml"
    settings_file.write_text(toml_for(SECTION), encoding="utf-8")
    out, said = tmp_path / "common.csv", []
    args = ["--export", str(sn), "--tool", "servicenow", "--matches", str(tmp_path / "m.json"), "--out", str(out),
            "--no-questions"]
    assert columns.main(args + ["--sla-settings", str(settings_file)], say=said.append) == 0, said
    assert list(csv.DictReader(io.StringIO(out.read_text(encoding="utf-8"))))[0]["waiting_seconds"] == "1800"
    assert columns.main(args, say=said.append) == 0
    assert "waiting_seconds" not in out.read_text(encoding="utf-8")
    assert columns.main(args + ["--sla-settings", str(settings_file)] * 2, say=said.append) == 2
    assert "two SLA settings files" in said[-1]


# ---------------------------------------------------------------------------------------------------------------
# History

def test_history_keeps_old_months_and_asks_before_a_method_changes(tmp_path):
    path = write(tmp_path, tickets())
    off, on = paths(path, mix())[2], paths(path, sla())[2]
    store = tmp_path / "h"
    assert history.save_month(store, "Acme", off) == "saved"
    assert "sla_waiting" not in history.load(store, "Acme")["2026-11"]["figures"]
    assert history.save_month(store, "Acme", off) == "unchanged"
    with pytest.raises(history.HistoryConflict, match="sla_waiting"):
        history.save_month(store, "Acme", on)
    assert history.save_month(store, "Acme", on, replace=True) == "replaced"
    assert history.save_month(store, "Acme", on) == "unchanged"
    with pytest.raises(history.HistoryConflict):
        history.save_month(store, "Acme", off)


# ---------------------------------------------------------------------------------------------------------------
# The report

CALENDAR_EN = ("Waiting time recorded in the ticket export was taken off the resolution time for P1, P4 (around the "
               "clock). It was not taken off for P2, P3: a total waiting time cannot be placed inside or outside "
               "business hours.")
CALENDAR_DE = ("Die im Ticket-Export erfasste Wartezeit wurde bei der Lösungszeit für P1, P4 abgezogen (rund um die "
               "Uhr). Für P2, P3 wurde sie nicht abgezogen: Eine gesamte Wartezeit lässt sich nicht innerhalb oder "
               "ausserhalb der Geschäftszeiten einordnen.")
BUSINESS_EN = ("Waiting time in business hours, as recorded in the ticket export, was taken off the resolution time for "
               "P2, P3. This assumes the export counts the same business hours and public holidays as above. It was not "
               "taken off for P1, P4, which run around the clock.")
BUSINESS_DE = ("Die im Ticket-Export erfasste Wartezeit innerhalb der Geschäftszeiten wurde bei der Lösungszeit für P2, "
               "P3 abgezogen. Dies setzt voraus, dass der Export dieselben Geschäftszeiten und Feiertage zählt wie oben. "
               "Für P1, P4 (rund um die Uhr) wurde sie nicht abgezogen.")
NEVER = ("Waiting time is never taken off response times.", "Bei Reaktionszeiten wird nie Wartezeit abgezogen.")
TOOL = ("Resolution SLA results come from the ticket tool; DeskScribe took no waiting time off them.",
        "Die Ergebnisse zum Lösungs-SLA stammen aus dem Ticket-Tool; DeskScribe hat davon keine Wartezeit abgezogen.")
NONE_FITS = ("Waiting time was not taken off: its time basis does not match the clock of any priority.",
             "Es wurde keine Wartezeit abgezogen: Ihre Zeitbasis passt zu keiner SLA-Uhr der Prioritäten.")
OLD = "Time on hold is not taken off."
MIXED = ("Not all months shown were worked out with the same waiting-time method; compare them with care.",
         "Nicht alle gezeigten Monate wurden mit derselben Methode zur Wartezeit berechnet; vergleichen Sie sie mit "
         "Vorsicht.")


def source(resolution="calculated", response="calculated"):
    return {"resolution": resolution, "response": response}


def applied(basis, used=4, no_value=1, not_usable=1, other_clock=4):
    return {"state": "applied", "basis": basis, "used": used, "no_value": no_value, "not_usable": not_usable,
            "other_clock": other_clock}


@pytest.mark.parametrize("basis, lang, words", [("calendar", "en", CALENDAR_EN), ("calendar", "de", CALENDAR_DE),
                                                ("business", "en", BUSINESS_EN), ("business", "de", BUSINESS_DE)])
def test_each_wording(basis, lang, words):
    i = lang == "de"
    text = report.sla_source_text(source(), sla(basis), lang, applied(basis, used=1200, other_clock=0))
    n = "1.202" if i else "1,202"
    counted = (f"Gelöste Tickets: {n}. Wartezeit berücksichtigt: 1.200. Ohne Angabe, mit der vollen Zeit beurteilt: 1. "
               "Angabe länger als die Zeit des Tickets, mit der vollen Zeit beurteilt: 1. Priorität nicht angepasst: 0."
               if i else
               f"Resolved tickets: {n}. Waiting value used: 1,200. No value, judged on the full time: 1. Value longer "
               "than the ticket's own time, judged on the full time: 1. Priority not adjusted: 0.")
    assert text.endswith(f"{words} {NEVER[i]} {counted}")
    assert OLD not in text and "On Hold" not in text and "On hold minutes" not in text


@pytest.mark.parametrize("lang", ["en", "de"])
def test_wording_none_fits_tool_flags_and_all_adjusted(lang):
    i = lang == "de"
    business_only = replace(sla("calendar"),
                            priorities={p: replace(r, clock="business") for p, r in mix().priorities.items()})
    text = report.sla_source_text(source(), business_only, lang, applied("calendar", 0, 0, 0, 10))
    assert NONE_FITS[i] in text and (CALENDAR_DE if i else CALENDAR_EN)[:40] not in text
    all_day = replace(sla("calendar"), priorities={p: replace(r, clock="24x7") for p, r in mix().priorities.items()})
    text = report.sla_source_text(source(), all_day, lang, applied("calendar"))
    assert "P1, P2, P3, P4" in text and ("nicht abgezogen" if i else "not taken off for") not in text
    flags = dict(applied("calendar", 0, 0, 0, 0), state="tool_flags")
    assert report.sla_source_text(source("tool", "tool"), sla(), lang, flags).endswith(f". {TOOL[i]}")
    mixed = report.sla_source_text(source("tool", "calculated"), sla(), lang, flags)
    assert mixed.endswith(f"{NEVER[i]} {TOOL[i]}") and OLD not in mixed


def test_off_keeps_the_old_sentence():
    assert report.sla_source_text(source(), mix()).endswith(OLD)


@pytest.mark.parametrize("lang", ["en", "de"])
def test_report_has_the_words_the_mixed_line_and_no_column_name(tmp_path, lang):
    i = lang == "de"
    rows = tickets() + [ticket("P1", "10-05 08:00", "10-05 09:00", "")]
    path = write(tmp_path, rows)
    settings_file = tmp_path / "sla.toml"
    settings_file.write_text(toml_for(SECTION).replace("2026 = []", "2026 = [2026-11-24]"), encoding="utf-8")
    df, loaded = figures.load(path)
    old = figures.month_figures(df, loaded, "Acme", "2026-10", sla=mix())  # stored before the setting was on

    def build(stored_months, name):
        out = report.build_report(path, "Acme", "2026-11", tmp_path / name, sla_settings=settings_file,
                                  charts=FakeCharts(), names=set(NAMES), copy="client", history=stored_months,
                                  commentator=commentary.Commentator("rules", lang))
        doc = Document(out)
        text = [p.text for p in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells]
        assert not any("On hold minutes" in t for t in text)
        return text

    said = build({"2026-10": {"figures": old, "hours": None}}, "a.docx")
    assert MIXED[i] in said and any((CALENDAR_DE if i else CALENDAR_EN)[:60] in t for t in said)
    # without a history every month is worked out the same way
    assert MIXED[i] not in build(None, "b.docx")


# ---------------------------------------------------------------------------------------------------------------
# The batch and the page

def test_batch_says_to_read_the_export_again(tmp_path):
    path = write(tmp_path, tickets(), COLUMNS)
    (tmp_path / "sla").mkdir()
    (tmp_path / "sla" / "a.toml").write_text(toml_for(SECTION), encoding="utf-8")
    (tmp_path / "names.txt").write_text("Mia Muster\n", encoding="utf-8")
    rows, _ = batch.run(path, "2026-11", tmp_path / "names.txt", tmp_path / "out", sla_dir=tmp_path / "sla")
    assert rows[0].problem == "SLA settings problem" and "read the export again" in rows[0].details


def with_waiting(path):
    """The demo ServiceNow export with an 'On hold minutes' column and no made_sla values for one client."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["On hold minutes"] = "0"
        if r["company"] == VEL:
            r["made_sla"] = ""
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode("utf-8")


def test_page_second_month_uses_the_remembered_setting(server, demo_rows, tmp_path):
    export_path, callers = servicenow_export(tmp_path, demo_rows)
    data = with_waiting(export_path)
    fields = {"tool": "servicenow", "export_lang": "en", "month": MONTH, "commentary": "rules", "remember": "1"}
    files = [("export", "e.csv", data)]
    first = files + [("sla", "lin.toml", SLA_LIN), ("sla", "vel.toml", SLA_VEL + SECTION.encode())]
    for upload in (first, files):  # month one with the settings files, then the export only
        run_id, _ = screen2(server, post_check(server, fields, upload))
        run = server.work / run_id
        assert (run / "inputs" / "tickets_common.csv").read_text(encoding="utf-8").splitlines()[0] == ",".join(WITH)
        assert make(server, run_id)[0] == 303
        made = {r["client"]: r for r in page.read_state(run)["rows"]}
        assert [r["problem"] for r in made.values()] == ["", ""], made
        doc = Document(run / "reports" / made[VEL]["client_copy"])
        assert any("Waiting time recorded in the ticket export" in p.text for p in doc.paragraphs)
        other = Document(run / "reports" / made[LIN]["client_copy"])
        assert not any("aiting time" in p.text for p in other.paragraphs)
    # an export without the column then stops in plain words
    resp = post_check(server, fields, [("export", "e.csv", export_path.read_bytes())])
    assert resp[0] == 200 and "take waiting time from the column" in resp[2]
    assert "Its columns fit" not in resp[2] and "do not fit any of the five tools" not in resp[2]


def test_page_broken_sla_file_still_gives_its_own_stop(server, demo_rows, tmp_path):
    export_path, _ = servicenow_export(tmp_path, demo_rows)
    fields = {"tool": "servicenow", "export_lang": "en", "month": MONTH, "commentary": "rules", "remember": "1"}
    files = [("export", "e.csv", with_waiting(export_path))]
    screen2(server, post_check(server, fields, files + [("sla", "vel.toml", SLA_VEL + SECTION.encode())]))
    stored(server, "sla", VEL).write_bytes(b"not = [toml")
    resp = post_check(server, fields, files)
    assert resp[0] == 200 and f"The remembered SLA settings file for {VEL} is broken" in resp[2]


FILLED = {"waiting_take_off": "1", "waiting_column": "On hold minutes", "waiting_unit": "h:mm",
          "waiting_measured_in": "business"}


def test_page_form_sets_keeps_and_removes_the_setting(server):
    text = open_form(server, "sla", NEW)[2]
    assert "Waiting time" in text and "Take waiting time off resolution times" in text
    assert ("waiting_take_off", "1") not in fields_of(text)  # off unless chosen
    assert save(server, text, {"holidays": "2026:"})[0] == 303
    assert "waiting_time" not in stored(server, "sla", NEW).read_text(encoding="utf-8")
    assert save(server, open_form(server, "sla", NEW)[2], FILLED)[0] == 303
    rule = WaitingRule("On hold minutes", "h:mm", "business")
    assert settings(server).waiting == rule
    # every later save keeps it, whether or not it is what was changed
    again = open_form(server, "sla", NEW)[2]
    assert ("waiting_take_off", "1") in fields_of(again) and ("waiting_unit", "h:mm") in fields_of(again)
    before = stored(server, "sla", NEW).read_bytes()
    assert save(server, again)[0] == 303 and stored(server, "sla", NEW).read_bytes() == before
    assert save(server, open_form(server, "sla", NEW)[2], {"P3_resolve": "48"})[0] == 303
    assert settings(server).waiting == rule
    # unticked: switched off, the choices kept
    text = open_form(server, "sla", NEW)[2]
    assert save(server, text, {"waiting_take_off": ""})[0] == 303
    assert settings(server).waiting is None
    assert ("waiting_column", "On hold minutes") in fields_of(open_form(server, "sla", NEW)[2])
    # everything emptied: no section
    assert save(server, open_form(server, "sla", NEW)[2], {k: "" for k in FILLED})[0] == 303
    assert "waiting_time" not in stored(server, "sla", NEW).read_text(encoding="utf-8")


@pytest.mark.parametrize("change, words", [
    ({"waiting_column": ""}, "type the column"), ({"waiting_unit": ""}, "how the column is written"),
    ({"waiting_measured_in": "weekends"}, "what the column counts")])
def test_page_form_half_filled_stops(server, change, words):
    resp = save(server, open_form(server, "sla", NEW)[2], {**FILLED, "holidays": "2026:", **change})
    assert resp[0] == 200 and words in resp[2] and not server.remember.exists()


def test_a_hand_written_unknown_waiting_setting_is_never_dropped():
    old = tomllib.loads(toml_for(SECTION + "extra = 1\n"))
    values = dict(settings_edit.new_sla_values(), holidays="2026:")
    assert settings_edit.sla_data(values, old, "Acme")["waiting_time"]["extra"] == 1
