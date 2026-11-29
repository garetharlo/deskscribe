"""Tests for the figure engine. Every expected number below was worked out by hand (see the comments)."""
from __future__ import annotations

import copy
import csv
from datetime import datetime

import pytest

from servicebrief import figures
from servicebrief.figures import (FigureMismatch, InvalidTickets, describe_rate, is_small, load, month_bounds,
                                  month_figures, period_figures, previous_month, rate_value)
from servicebrief.ticket_format import COLUMNS, check_file


# ----------------------------------------------------------------------------------------------------------------
# Helpers: tiny made-up ticket sets

_counter = {"n": 0}


def row(**kw) -> dict:
    """One ticket in the common format. Status is 'resolved' if resolved_at is given, else 'open', unless set."""
    _counter["n"] += 1
    r = {c: "" for c in COLUMNS}
    r.update({"ticket_id": f"T{_counter['n']:04d}", "client": "Acme", "type": "incident", "priority": "P3"})
    r.update(kw)
    if not r["status"]:
        r["status"] = "resolved" if r["resolved_at"] else "open"
    return r


def write(tmp_path, rows: list[dict], name: str = "tickets.csv"):
    path = tmp_path / name
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    assert check_file(path) == []  # the test file itself must be valid
    return path


def figs(tmp_path, rows, month="2026-03", client="Acme"):
    df, raw = load(write(tmp_path, rows))
    return month_figures(df, raw, client, month)


# ----------------------------------------------------------------------------------------------------------------
# 1 + 2. Month boundaries and backlog

BOUNDARY_ROWS = lambda: [  # noqa: E731
    row(ticket_id="A", opened_at="2026-03-01 00:00:00", resolved_at="2026-03-01 05:00:00"),
    row(ticket_id="B", opened_at="2026-02-28 23:59:59", resolved_at="2026-03-01 00:00:00"),
    row(ticket_id="C", opened_at="2026-03-31 23:59:59", resolved_at="2026-04-01 00:00:00"),
    row(ticket_id="D", opened_at="2026-04-01 00:00:00"),
    row(ticket_id="E", opened_at="2026-02-10 08:00:00", resolved_at="2026-02-28 23:59:59"),
    row(ticket_id="F", opened_at="2026-03-10 10:00:00", resolved_at="2026-03-31 23:59:59"),
]


def test_march_boundaries_opened_resolved_backlog(tmp_path):
    f = figs(tmp_path, BOUNDARY_ROWS())
    # Opened in March: A (1 Mar 00:00:00), C (31 Mar 23:59:59), F = 3. B opened 28 Feb, D opened 1 Apr: not counted.
    assert f["opened"] == 3
    # Resolved in March: A, B (exactly 1 Mar 00:00:00), F (31 Mar 23:59:59) = 3. C resolved exactly 1 Apr: April.
    # E resolved 28 Feb 23:59:59: February.
    assert f["resolved"] == 3
    # Backlog at the end of March (moment 1 Apr 00:00): only C. It was resolved exactly at that moment, so it is
    # still in March's backlog. D opened at that moment, so it is not.
    assert f["backlog_end"] == 1
    # Backlog at the start of March (moment 1 Mar 00:00): only B (resolved exactly at that moment, so still waiting).
    # E was resolved on 28 Feb; A opened at that moment.
    assert f["backlog_start"] == 1
    # 1 + 3 - 3 = 1, so the change is 0.
    assert f["backlog_start"] + f["opened"] - f["resolved"] == f["backlog_end"]
    assert f["backlog_change"] == 0


def test_february_and_april_boundaries(tmp_path):
    df, raw = load(write(tmp_path, BOUNDARY_ROWS()))
    feb = month_figures(df, raw, "Acme", "2026-02")
    # February opened: B (28 Feb 23:59:59) and E = 2; A opened 1 Mar 00:00:00 is March.
    assert feb["opened"] == 2
    # February resolved: only E (28 Feb 23:59:59). B was resolved at 1 Mar 00:00:00.
    assert feb["resolved"] == 1
    # Feb end backlog: B (resolved exactly at the end moment) = 1. Start: nothing opened before 1 Feb = 0.
    assert feb["backlog_start"] == 0
    assert feb["backlog_end"] == 1
    assert feb["backlog_change"] == 1

    apr = month_figures(df, raw, "Acme", "2026-04")
    # April opened: D (1 Apr 00:00:00) = 1. C opened 31 Mar 23:59:59.
    assert apr["opened"] == 1
    # April resolved: C (1 Apr 00:00:00) = 1.
    assert apr["resolved"] == 1
    # April start backlog: C (resolved exactly at the moment) = 1. End (1 May): D = 1. 1 + 1 - 1 = 1.
    assert apr["backlog_start"] == 1
    assert apr["backlog_end"] == 1
    assert apr["backlog_change"] == 0


def test_backlog_grows_when_more_opened_than_resolved(tmp_path):
    rows = [
        # Open since January: in the backlog at both ends.
        row(opened_at="2026-01-15 09:00:00"),
        # Opened in March, still open.
        row(opened_at="2026-03-05 09:00:00"),
        row(opened_at="2026-03-06 09:00:00"),
        # Opened in March and resolved in March: never in the March-end backlog.
        row(opened_at="2026-03-07 09:00:00", resolved_at="2026-03-08 09:00:00"),
        # Opened in January, resolved in March: in the start backlog, not the end backlog.
        row(opened_at="2026-01-20 09:00:00", resolved_at="2026-03-02 09:00:00"),
    ]
    f = figs(tmp_path, rows)
    # Start (1 Mar): the two January tickets = 2. Opened in March: 3. Resolved in March: 2.
    # End: 2 + 3 - 2 = 3 (Jan-open, and the two open March tickets). Change +1.
    assert (f["backlog_start"], f["opened"], f["resolved"], f["backlog_end"]) == (2, 3, 2, 3)
    assert f["backlog_change"] == 1


def test_volumes_by_priority_type_category_channel(tmp_path):
    rows = [
        row(type="incident", priority="P1", category="Email", channel="phone", opened_at="2026-03-02 08:00:00"),
        row(type="request", priority="P2", category="", channel="", opened_at="2026-03-03 08:00:00"),
        row(type="incident", priority="P2", category="Email", channel="portal", opened_at="2026-03-04 08:00:00"),
        row(type="change", priority="P4", category="Network", channel="phone", opened_at="2026-03-05 08:00:00"),
    ]
    f = figs(tmp_path, rows)
    # 4 opened. Types: incident 2, request 1, change 1. Priorities: P1 1, P2 2, P3 0, P4 1.
    assert f["opened"] == 4
    assert f["opened_by_type"] == {"change": 1, "incident": 2, "request": 1}
    assert f["opened_by_priority"] == {"P1": 1, "P2": 2, "P3": 0, "P4": 1}
    # Categories: Email 2, Network 1, the blank one is "uncategorised" 1.
    assert f["opened_by_category"] == {"Email": 2, "Network": 1, "uncategorised": 1}
    # Channels: phone 2, portal 1, the blank one is "not provided" 1.
    assert f["opened_by_channel"] == {"phone": 2, "portal": 1, "not provided": 1}
    # Nothing resolved.
    assert f["resolved"] == 0
    assert f["resolved_by_type"] == {}


# ----------------------------------------------------------------------------------------------------------------
# 3. Ageing buckets

def test_ageing_bucket_boundaries(tmp_path):
    rows = [
        # Month end is 2026-04-01 00:00:00.
        row(opened_at="2026-03-31 23:59:59"),  # 1 second old: under 1 day
        row(opened_at="2026-03-31 12:00:00", resolved_at="2026-04-05 09:00:00"),  # 12 h old, resolved in April: under 1 day
        row(opened_at="2026-03-31 00:00:00"),  # exactly 1 day: 1-3 days
        row(opened_at="2026-03-30 00:00:00"),  # 2 days: 1-3 days
        row(opened_at="2026-03-29 00:00:00"),  # exactly 3 days: 3-7 days
        row(opened_at="2026-03-28 12:00:00"),  # 3.5 days: 3-7 days
        row(opened_at="2026-03-26 00:00:00"),  # 6 days: 3-7 days
        row(opened_at="2026-03-25 00:00:00"),  # exactly 7 days: 7-30 days
        row(opened_at="2026-03-03 00:00:00"),  # 29 days: 7-30 days
        row(opened_at="2026-03-02 00:00:00"),  # exactly 30 days: over 30 days
        row(opened_at="2026-03-01 12:00:00"),  # 30.5 days: over 30 days
        row(opened_at="2026-02-15 00:00:00"),  # 44 days: over 30 days
        # Cancelled and still "open" for ages: never in the backlog.
        row(opened_at="2026-01-05 00:00:00", status="cancelled"),
    ]
    f = figs(tmp_path, rows)
    # under 1 day: 2 | 1-3: 2 | 3-7: 3 | 7-30: 2 | over 30: 3 | total 12 (the cancelled one is left out).
    assert f["backlog_ageing"] == {"under 1 day": 2, "1-3 days": 2, "3-7 days": 3, "7-30 days": 2, "over 30 days": 3}
    assert f["backlog_end"] == 12
    # Opened in March: the 11 non-February, non-cancelled tickets; start backlog = the 15 Feb ticket = 1.
    # 1 + 11 - 0 = 12.
    assert f["opened"] == 11
    assert f["backlog_start"] == 1
    assert f["backlog_change"] == 11


# ----------------------------------------------------------------------------------------------------------------
# 4. Cancelled tickets

def test_cancelled_only_in_cancelled_count(tmp_path):
    rows = [
        row(ticket_id="N1", opened_at="2026-03-05 08:00:00", resolved_at="2026-03-05 10:00:00",
            sla_resolution_met="true", sla_response_met="true"),
        row(ticket_id="N2", opened_at="2026-03-06 09:00:00"),
        # Cancelled, opened in March, with a resolved_at in March and SLA flags: must be ignored everywhere.
        row(ticket_id="X1", opened_at="2026-03-07 09:00:00", resolved_at="2026-03-08 09:00:00", status="cancelled",
            sla_resolution_met="false", sla_response_met="false"),
        # Cancelled, opened in March, never resolved: would be backlog if it were counted.
        row(ticket_id="X2", opened_at="2026-03-09 09:00:00", status="cancelled"),
        # Cancelled, opened in February: not counted as cancelled in March.
        row(ticket_id="X3", opened_at="2026-02-20 09:00:00", resolved_at="2026-03-02 09:00:00", status="cancelled"),
    ]
    f = figs(tmp_path, rows)
    # Cancelled opened in March: X1, X2 = 2 (X3 opened in February).
    assert f["cancelled"] == 2
    # Real tickets: N1 and N2 opened = 2; only N1 resolved = 1; backlog end: N2 = 1; backlog start 0.
    assert f["opened"] == 2
    assert f["resolved"] == 1
    assert f["backlog_end"] == 1
    assert f["backlog_start"] == 0
    # SLA only from N1: 1 of 1 for both. Resolution time N1 = 2 hours, one ticket.
    assert f["sla_resolution"] == {"num": 1, "den": 1, "blank": 0}
    assert f["sla_response"] == {"num": 1, "den": 1, "blank": 0}
    assert f["resolution_hours"]["n"] == 1
    assert f["resolution_hours"]["median"] == pytest.approx(2.0)


# ----------------------------------------------------------------------------------------------------------------
# 5. SLA rates

def _sla_rows():
    t = {"opened_at": "2026-03-02 00:00:00", "resolved_at": "2026-03-02 02:00:00"}
    rows = []
    # P1: 4 resolved. Resolution flags: true, true, false, blank. Response flags: true, blank, blank, blank.
    for res, resp in (("true", "true"), ("true", ""), ("false", ""), ("", "")):
        rows.append(row(priority="P1", sla_resolution_met=res, sla_response_met=resp, **t))
    # P2: 11 resolved. Resolution: 8 true, 2 false, 1 blank. Response: 9 true, 2 false.
    res_p2 = ["true"] * 8 + ["false"] * 2 + [""]
    resp_p2 = ["true"] * 9 + ["false"] * 2
    for res, resp in zip(res_p2, resp_p2):
        rows.append(row(priority="P2", sla_resolution_met=res, sla_response_met=resp, **t))
    # P3: nothing resolved in March (one open, one resolved in April with flags that must not count).
    rows.append(row(priority="P3", opened_at="2026-03-03 00:00:00"))
    rows.append(row(priority="P3", opened_at="2026-03-30 00:00:00", resolved_at="2026-04-02 00:00:00",
                    sla_resolution_met="false", sla_response_met="false"))
    # P4: 2 resolved, every flag blank.
    for _ in range(2):
        rows.append(row(priority="P4", **t))
    return rows


def test_sla_rates_overall_and_by_priority_with_blanks(tmp_path):
    f = figs(tmp_path, _sla_rows())
    # Resolved in March: 4 (P1) + 11 (P2) + 2 (P4) = 17.
    assert f["resolved"] == 17
    # Resolution SLA by priority:
    #   P1: known = true,true,false = 3 -> num 2, den 3, 1 blank
    #   P2: known = 8 true + 2 false = 10 -> num 8, den 10, 1 blank
    #   P3: nothing resolved in March -> 0, 0, 0
    #   P4: both blank -> num 0, den 0, 2 blank
    by_p = f["sla_resolution_by_priority"]
    assert by_p["P1"] == {"num": 2, "den": 3, "blank": 1}
    assert by_p["P2"] == {"num": 8, "den": 10, "blank": 1}
    assert by_p["P3"] == {"num": 0, "den": 0, "blank": 0}
    assert by_p["P4"] == {"num": 0, "den": 0, "blank": 2}
    # Overall: num 2 + 8 = 10, den 3 + 10 = 13, blank 1 + 1 + 2 = 4 (and 13 + 4 = 17 resolved).
    assert f["sla_resolution"] == {"num": 10, "den": 13, "blank": 4}
    # Response SLA by priority:
    #   P1: only 1 known (true) -> num 1, den 1, 3 blank
    #   P2: 9 true + 2 false -> num 9, den 11, 0 blank
    #   P4: 0, 0, 2 blank
    rp = f["sla_response_by_priority"]
    assert rp["P1"] == {"num": 1, "den": 1, "blank": 3}
    assert rp["P2"] == {"num": 9, "den": 11, "blank": 0}
    assert rp["P3"] == {"num": 0, "den": 0, "blank": 0}
    assert rp["P4"] == {"num": 0, "den": 0, "blank": 2}
    # Overall response: num 10, den 12, blank 5 (12 + 5 = 17).
    assert f["sla_response"] == {"num": 10, "den": 12, "blank": 5}


def test_sla_describe_and_rate_value(tmp_path):
    f = figs(tmp_path, _sla_rows())
    by_p = f["sla_resolution_by_priority"]
    # P3 has no resolved tickets: den 0, no value, "not provided".
    assert rate_value(by_p["P3"]) is None
    assert describe_rate(by_p["P3"]) == "not provided"
    # P4: all blank -> "not provided" (no left-out note when nothing is shown).
    assert rate_value(by_p["P4"]) is None
    assert describe_rate(by_p["P4"]) == "not provided"
    # P1: 2 of 3, under 10 -> small sample, plus the 1 left out.
    assert rate_value(by_p["P1"]) == pytest.approx(2 / 3)
    assert is_small(by_p["P1"])
    assert describe_rate(by_p["P1"]) == "2 of 3 (small sample); 1 without a value left out"
    # P2: 8 of 10 = 80.0%, 10 is not small, 1 left out.
    assert not is_small(by_p["P2"])
    assert describe_rate(by_p["P2"]) == "80.0% (8 of 10); 1 without a value left out"
    # Overall: 10 of 13 = 76.9%, 4 left out. Response: 10 of 12 = 83.3%, 5 left out.
    assert describe_rate(f["sla_resolution"]) == "76.9% (10 of 13); 4 without a value left out"
    assert describe_rate(f["sla_response"]) == "83.3% (10 of 12); 5 without a value left out"
    # Response P1: 1 of 1, small, 3 left out.
    assert describe_rate(f["sla_response_by_priority"]["P1"]) == "1 of 1 (small sample); 3 without a value left out"


def test_describe_rate_directly():
    assert describe_rate({"num": 35, "den": 40, "blank": 0}) == "87.5% (35 of 40)"
    assert describe_rate({"num": 3, "den": 4, "blank": 0}) == "3 of 4 (small sample)"
    # 9 is still small, 10 is not.
    assert describe_rate({"num": 9, "den": 9, "blank": 0}) == "9 of 9 (small sample)"
    assert describe_rate({"num": 10, "den": 10, "blank": 0}) == "100.0% (10 of 10)"
    assert describe_rate({"num": 0, "den": 0, "blank": 0}) == "not provided"
    assert describe_rate({"num": 35, "den": 40, "blank": 2}) == "87.5% (35 of 40); 2 without a value left out"
    assert rate_value({"num": 35, "den": 40, "blank": 0}) == pytest.approx(0.875)
    assert not is_small({"num": 0, "den": 0, "blank": 0})


# ----------------------------------------------------------------------------------------------------------------
# 6. Resolution and first response hours

def test_resolution_hours_median_and_mean_and_first_response(tmp_path):
    rows = [
        row(opened_at="2026-03-02 08:00:00", first_response_at="2026-03-02 08:30:00",
            resolved_at="2026-03-02 10:00:00"),  # 2 h; response 0.5 h
        row(opened_at="2026-03-03 08:00:00", first_response_at="2026-03-03 09:30:00",
            resolved_at="2026-03-03 12:00:00"),  # 4 h; response 1.5 h
        row(opened_at="2026-03-04 00:00:00", resolved_at="2026-03-04 10:00:00"),  # 10 h; no first response
        row(opened_at="2026-03-05 00:00:00", first_response_at="2026-03-05 03:00:00",
            resolved_at="2026-03-06 16:00:00"),  # 40 h; response 3 h
        # Open ticket with a first response: not resolved, so not in either figure.
        row(opened_at="2026-03-07 00:00:00", first_response_at="2026-03-07 20:00:00"),
        # Resolved in April: not in March figures.
        row(opened_at="2026-03-30 00:00:00", first_response_at="2026-03-30 10:00:00",
            resolved_at="2026-04-10 00:00:00"),
    ]
    f = figs(tmp_path, rows)
    # Resolution hours: 2, 4, 10, 40 -> n 4; median = (4 + 10) / 2 = 7.0; mean = 56 / 4 = 14.0; nothing blank.
    h = f["resolution_hours"]
    assert h["n"] == 4
    assert h["median"] == pytest.approx(7.0)
    assert h["mean"] == pytest.approx(14.0)
    assert h["blank"] == 0
    # First response hours: 0.5, 1.5, 3.0 known (n 3); median 1.5; mean 5.0 / 3; 1 blank (the 10 h ticket).
    r = f["first_response_hours"]
    assert r["n"] == 3
    assert r["median"] == pytest.approx(1.5)
    assert r["mean"] == pytest.approx(5.0 / 3)
    assert r["blank"] == 1


def test_hours_with_nothing_resolved_are_none(tmp_path):
    rows = [row(opened_at="2026-03-02 08:00:00")]
    f = figs(tmp_path, rows, month="2026-01")
    # Nothing at all in January.
    assert f["resolved"] == 0
    assert f["resolution_hours"] == {"n": 0, "median": None, "mean": None, "blank": 0}
    assert f["first_response_hours"] == {"n": 0, "median": None, "mean": None, "blank": 0}


# ----------------------------------------------------------------------------------------------------------------
# 7. FCR, reopen, reassignment rates

def test_fcr_reopen_reassignment_rates(tmp_path):
    t = {"opened_at": "2026-03-02 08:00:00", "resolved_at": "2026-03-02 10:00:00"}
    rows = [
        row(first_contact_resolution="true", reopen_count="0", reassignment_count="0", **t),
        row(first_contact_resolution="true", reopen_count="1", reassignment_count="2", **t),
        row(first_contact_resolution="false", reopen_count="0", reassignment_count="1", **t),
        row(first_contact_resolution="", reopen_count="", reassignment_count="", **t),
        row(first_contact_resolution="false", reopen_count="3", reassignment_count="0", **t),
        # Beta: FCR never provided, reopen all 0, reassignment never provided.
        row(client="Beta", first_contact_resolution="", reopen_count="0", reassignment_count="", **t),
        row(client="Beta", first_contact_resolution="", reopen_count="0", reassignment_count="", **t),
        row(client="Beta", first_contact_resolution="", reopen_count="0", reassignment_count="", **t),
    ]
    path = write(tmp_path, rows)
    df, raw = load(path)
    a = month_figures(df, raw, "Acme", "2026-03")
    # Acme FCR: true, true, false, (blank), false -> 2 of 4 known, 1 blank.
    assert a["fcr"] == {"num": 2, "den": 4, "blank": 1}
    # Reopen count >= 1: 1 (second ticket) and 3 (fifth) -> 2 of 4 known, 1 blank.
    assert a["reopened"] == {"num": 2, "den": 4, "blank": 1}
    # Reassignment count >= 1: 2 (second) and 1 (third) -> 2 of 4 known, 1 blank.
    assert a["reassigned"] == {"num": 2, "den": 4, "blank": 1}
    assert describe_rate(a["fcr"]) == "2 of 4 (small sample); 1 without a value left out"

    b = month_figures(df, raw, "Beta", "2026-03")
    # Beta FCR: all 3 blank -> den 0, "not provided".
    assert b["fcr"] == {"num": 0, "den": 0, "blank": 3}
    assert rate_value(b["fcr"]) is None
    assert describe_rate(b["fcr"]) == "not provided"
    # Beta reassigned: all blank -> not provided. Reopened: 0 of 3 known.
    assert b["reassigned"] == {"num": 0, "den": 0, "blank": 3}
    assert describe_rate(b["reassigned"]) == "not provided"
    assert b["reopened"] == {"num": 0, "den": 3, "blank": 0}
    assert describe_rate(b["reopened"]) == "0 of 3 (small sample)"


# ----------------------------------------------------------------------------------------------------------------
# 8. Reassignment cost and quick vs long

def _cost_rows():
    return [
        # not reassigned (count 0)
        row(reassignment_count="0", sla_resolution_met="true",
            opened_at="2026-03-02 08:00:00", resolved_at="2026-03-02 08:30:00"),  # 0.5 h
        row(reassignment_count="0", sla_resolution_met="true",
            opened_at="2026-03-02 09:00:00", resolved_at="2026-03-02 10:00:00"),  # exactly 1.0 h
        row(reassignment_count="0", sla_resolution_met="false",
            opened_at="2026-03-02 09:00:00", resolved_at="2026-03-02 12:00:00"),  # 3.0 h
        # reassigned (count >= 1)
        row(reassignment_count="1", sla_resolution_met="false",
            opened_at="2026-03-03 00:00:00", resolved_at="2026-03-06 00:00:00"),  # exactly 72.0 h
        row(reassignment_count="2", sla_resolution_met="",
            opened_at="2026-03-10 00:00:00", resolved_at="2026-03-14 04:00:00"),  # 100.0 h
        row(reassignment_count="1", sla_resolution_met="true",
            opened_at="2026-03-11 00:00:00", resolved_at="2026-03-11 10:00:00"),  # 10.0 h
        # reassignment_count blank: left out of the cost figures, still in quick/long
        row(reassignment_count="", sla_resolution_met="false",
            opened_at="2026-03-12 00:00:00", resolved_at="2026-03-20 08:00:00"),  # 200.0 h
    ]


def test_reassignment_cost(tmp_path):
    f = figs(tmp_path, _cost_rows())
    c = f["reassignment_cost"]
    # Not reassigned: 0.5, 1.0, 3.0 h -> total 4.5, n 3, median 1.0, mean 1.5.
    assert c["not_reassigned_hours_total"] == pytest.approx(4.5)
    assert c["not_reassigned_hours"]["n"] == 3
    assert c["not_reassigned_hours"]["median"] == pytest.approx(1.0)
    assert c["not_reassigned_hours"]["mean"] == pytest.approx(1.5)
    # Their SLA: true, true, false -> 2 of 3, none blank.
    assert c["not_reassigned_sla"] == {"num": 2, "den": 3, "blank": 0}
    # Reassigned: 72, 100, 10 h -> total 182, n 3, median 72, mean 182 / 3.
    assert c["reassigned_hours_total"] == pytest.approx(182.0)
    assert c["reassigned_hours"]["n"] == 3
    assert c["reassigned_hours"]["median"] == pytest.approx(72.0)
    assert c["reassigned_hours"]["mean"] == pytest.approx(182.0 / 3)
    # Their SLA: false, blank, true -> 1 of 2 known, 1 blank.
    assert c["reassigned_sla"] == {"num": 1, "den": 2, "blank": 1}
    # The 200 h ticket (blank reassignment_count) is in neither group: 3 + 3 = 6 of the 7 resolved.
    assert f["resolved"] == 7
    assert c["not_reassigned_hours"]["n"] + c["reassigned_hours"]["n"] == 6
    # Reassigned rate: 3 of 6 known, 1 blank.
    assert f["reassigned"] == {"num": 3, "den": 6, "blank": 1}


def test_quick_and_long(tmp_path):
    f = figs(tmp_path, _cost_rows())
    q = f["quick_long"]
    # Durations: 0.5, 1.0, 3.0, 72.0, 100.0, 10.0, 200.0 h.
    # Quick (< 1 h): only 0.5 (exactly 1.0 is not quick) -> 1, 0.5 h total.
    assert q["quick"] == 1
    assert q["quick_hours_total"] == pytest.approx(0.5)
    # Long (>= 72 h): 72.0 (exactly 72 counts), 100.0, 200.0 -> 3, total 372 h.
    assert q["long"] == 3
    assert q["long_hours_total"] == pytest.approx(372.0)
    # All hours: 0.5 + 1 + 3 + 72 + 100 + 10 + 200 = 386.5.
    assert q["all_hours_total"] == pytest.approx(386.5)


# ----------------------------------------------------------------------------------------------------------------
# 9. Two clients in one file

def test_clients_do_not_mix(tmp_path):
    rows = [
        # Acme: x1 resolved, x2 open, x3 resolved.
        row(ticket_id="x1", opened_at="2026-03-02 08:00:00", resolved_at="2026-03-03 08:00:00",
            sla_resolution_met="true"),
        row(ticket_id="x2", opened_at="2026-03-04 08:00:00"),
        row(ticket_id="x3", opened_at="2026-03-05 08:00:00", resolved_at="2026-03-06 08:00:00",
            sla_resolution_met="false"),
        # Beta: same ticket ids are fine for a different client.
        row(ticket_id="x1", client="Beta", opened_at="2026-03-07 08:00:00", resolved_at="2026-03-07 09:00:00",
            sla_resolution_met="true"),
        row(ticket_id="y2", client="Beta", opened_at="2026-02-01 08:00:00"),
        row(ticket_id="z1", client="Beta", opened_at="2026-03-08 08:00:00", status="cancelled"),
    ]
    path = write(tmp_path, rows)
    df, raw = load(path)
    a = month_figures(df, raw, "Acme", "2026-03")
    # Acme: 3 opened, 2 resolved, start backlog 0, end backlog 1 (x2); SLA 1 of 2; no cancelled.
    assert (a["opened"], a["resolved"], a["backlog_start"], a["backlog_end"], a["cancelled"]) == (3, 2, 0, 1, 0)
    assert a["sla_resolution"] == {"num": 1, "den": 2, "blank": 0}
    # Acme durations: 24 h and 24 h -> median 24.
    assert a["resolution_hours"]["median"] == pytest.approx(24.0)

    b = month_figures(df, raw, "Beta", "2026-03")
    # Beta: x1 opened and resolved (1 h); y2 opened in Feb, open all along; z1 cancelled.
    # Opened 1, resolved 1, start backlog 1 (y2), end backlog 1 (y2), cancelled 1. 1 + 1 - 1 = 1.
    assert (b["opened"], b["resolved"], b["backlog_start"], b["backlog_end"], b["cancelled"]) == (1, 1, 1, 1, 1)
    assert b["sla_resolution"] == {"num": 1, "den": 1, "blank": 0}
    assert b["resolution_hours"]["median"] == pytest.approx(1.0)

    # A client with no tickets gets all zeros.
    n = month_figures(df, raw, "Nobody", "2026-03")
    assert (n["opened"], n["resolved"], n["backlog_start"], n["backlog_end"], n["cancelled"]) == (0, 0, 0, 0, 0)
    assert n["backlog_ageing"] == {"under 1 day": 0, "1-3 days": 0, "3-7 days": 0, "7-30 days": 0,
                                   "over 30 days": 0}


# ----------------------------------------------------------------------------------------------------------------
# 10. The double check

def _small_set(tmp_path):
    rows = [
        row(opened_at="2026-03-02 08:00:00", resolved_at="2026-03-02 10:00:00", sla_resolution_met="true"),
        row(opened_at="2026-03-03 08:00:00"),
        row(opened_at="2026-02-03 08:00:00"),
    ]
    df, raw = load(write(tmp_path, rows))
    return df, raw


def _period(df, raw):
    start, end = month_bounds("2026-03")
    return period_figures(df, raw, "Acme", start, end)


def test_double_check_passes_when_paths_agree(tmp_path):
    df, raw = _small_set(tmp_path)
    f = _period(df, raw)
    # Opened 2 (Mar 2, Mar 3), resolved 1, start backlog 1 (Feb 3), end backlog 2 (Feb 3 and Mar 3): 1 + 2 - 1 = 2.
    assert (f["opened"], f["resolved"], f["backlog_start"], f["backlog_end"]) == (2, 1, 1, 2)


def test_double_check_stops_when_a_count_differs(tmp_path, monkeypatch):
    df, raw = _small_set(tmp_path)
    original = figures._figures_b

    def broken(*args, **kwargs):
        out = copy.deepcopy(original(*args, **kwargs))
        out["opened"] += 1
        return out

    monkeypatch.setattr(figures, "_figures_b", broken)
    with pytest.raises(FigureMismatch, match="opened"):
        _period(df, raw)


def test_double_check_stops_when_a_float_differs(tmp_path, monkeypatch):
    df, raw = _small_set(tmp_path)
    original = figures._figures_b

    def broken(*args, **kwargs):
        out = copy.deepcopy(original(*args, **kwargs))
        out["resolution_hours"]["median"] += 0.5
        return out

    monkeypatch.setattr(figures, "_figures_b", broken)
    with pytest.raises(FigureMismatch, match="resolution_hours"):
        _period(df, raw)


def test_self_check_stops_when_backlog_does_not_add_up(tmp_path, monkeypatch):
    df, raw = _small_set(tmp_path)
    original_a, original_b = figures._figures_a, figures._figures_b

    def wrong(original):
        def inner(*args, **kwargs):
            out = copy.deepcopy(original(*args, **kwargs))
            # Same wrong answer on both paths, and ageing kept in step, so only the add-up check can catch it.
            out["backlog_end"] += 1
            out["backlog_ageing"]["under 1 day"] += 1
            return out
        return inner

    monkeypatch.setattr(figures, "_figures_a", wrong(original_a))
    monkeypatch.setattr(figures, "_figures_b", wrong(original_b))
    # Real answer: 1 + 2 - 1 = 2, but both now say 3.
    with pytest.raises(FigureMismatch, match="backlog start"):
        _period(df, raw)


# ----------------------------------------------------------------------------------------------------------------
# 11. A file that breaks the format

def test_load_rejects_wrong_header(tmp_path):
    path = tmp_path / "bad_header.csv"
    path.write_text("ticket_id,client,opened_at\nT1,Acme,2026-03-01 00:00:00\n", encoding="utf-8")
    with pytest.raises(InvalidTickets):
        load(path)


def test_load_rejects_bad_values(tmp_path):
    good = row(opened_at="2026-03-02 08:00:00")
    cases = {
        "bad_priority": row(opened_at="2026-03-02 08:00:00", priority="P9"),
        "bad_date": row(opened_at="02/03/2026 08:00"),
        "resolved_before_opened": row(opened_at="2026-03-02 08:00:00", resolved_at="2026-03-01 08:00:00"),
        "resolved_without_date": row(opened_at="2026-03-02 08:00:00", status="resolved"),
    }
    for name, bad in cases.items():
        path = tmp_path / f"{name}.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows([good, bad])
        assert check_file(path) != [], name
        with pytest.raises(InvalidTickets):
            load(path)


def test_load_rejects_duplicate_ticket_id_for_one_client(tmp_path):
    path = tmp_path / "dupes.csv"
    rows = [row(ticket_id="D1", opened_at="2026-03-02 08:00:00"), row(ticket_id="D1", opened_at="2026-03-03 08:00:00")]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    with pytest.raises(InvalidTickets):
        load(path)


# ----------------------------------------------------------------------------------------------------------------
# 12. Periods

def test_month_bounds():
    # December rolls over into the next year.
    assert month_bounds("2026-12") == (datetime(2026, 12, 1), datetime(2027, 1, 1))
    assert month_bounds("2026-03") == (datetime(2026, 3, 1), datetime(2026, 4, 1))
    assert month_bounds("2026-01") == (datetime(2026, 1, 1), datetime(2026, 2, 1))


def test_previous_month():
    assert previous_month("2026-01") == "2025-12"
    assert previous_month("2026-03") == "2026-02"
    assert previous_month("2026-12") == "2026-11"
    assert previous_month("2024-03") == "2024-02"
