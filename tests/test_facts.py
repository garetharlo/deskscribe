"""Tests for servicebrief.facts.build_facts. All data is made up (the small ticket CSV helpers of test_report.py)."""
from __future__ import annotations

import copy

import pytest

from servicebrief import figures, history, hours_figures, sla_settings
from servicebrief.facts import SECTIONS, FactMismatch, build_facts, pct_change
from tests.test_report import acme_rows, plain_hours, sla_file, write_hours, write_tickets


@pytest.fixture()
def acme(tmp_path):
    """Acme figures for 2026-03 (cur) and 2026-02 (prev). Feb: 10 opened, 10 resolved, resolution 8 of 10.
    Mar: 11 opened, 10 resolved, resolution 9 of 10, response not provided, backlog 0 -> 1."""
    path = write_tickets(tmp_path, acme_rows())
    df, rows = figures.load(path)
    return {"cur": figures.month_figures(df, rows, "Acme", "2026-03"),
            "prev": figures.month_figures(df, rows, "Acme", "2026-02"), "tmp": tmp_path}


def by_key(facts):
    return {f.key: f for f in facts}


def test_pct_change_worked_out():
    assert pct_change(1416, 1662) == pytest.approx(-14.8014440433213)
    assert pct_change(110, 100) == pytest.approx(10.0)
    assert pct_change(5, 5) == 0.0


def test_pct_change_none_when_before_is_zero():
    assert pct_change(5, 0) is None
    assert pct_change(0, 0) is None


def test_with_previous_month(acme):
    f = build_facts(acme["cur"], acme["prev"])
    s = by_key(f["summary"])
    assert s["opened"].value == 11 and s["opened"].unit == "count"
    assert s["opened.before"].value == 10
    assert s["opened.change"].value == 1 and s["opened.change"].unit == "count_change"
    assert s["opened.change_pct"].value == pytest.approx(10.0) and s["opened.change_pct"].unit == "change_pct"
    assert s["resolved.change"].value == 0
    assert s["resolved.change_pct"].value == 0.0
    assert s["sla_resolution"].value == pytest.approx(90.0)
    assert s["sla_resolution.before"].value == pytest.approx(80.0)
    assert s["sla_resolution.change_pts"].value == pytest.approx(10.0)
    assert s["sla_resolution.change_pts"].unit == "pts"
    assert s["resolution_hours.median"].value == 4.0
    assert s["resolution_hours.median.change"].value == 2.0  # Feb median 2.0 h


def test_no_previous_month_has_no_before_or_change(acme):
    f = build_facts(acme["cur"], None)
    for sec in ("summary", "volumes", "service_levels"):
        for fact in f[sec]:
            assert not fact.key.endswith(".before"), fact.key
            assert not fact.key.endswith(".change"), fact.key
            assert not fact.key.endswith(".change_pct"), fact.key
            assert not fact.key.endswith(".change_pts"), fact.key
    assert "opened" in by_key(f["summary"])


def test_a_rate_with_den_zero_gives_no_fact(acme):
    # Mar response: den 0 ("not provided")
    f = by_key(build_facts(acme["cur"], acme["prev"])["summary"])
    assert not any(k.startswith("sla_response") for k in f)
    assert not any(k.startswith("fcr") for k in f)  # fcr den 0 too
    assert "reopened" in f


def test_small_sample_gives_counts_but_no_pct(acme):
    cur = copy.deepcopy(acme["cur"])
    cur["sla_resolution"] = {"num": 3, "den": 4, "blank": 0}
    f = by_key(build_facts(cur, acme["prev"])["summary"])
    assert "sla_resolution" not in f
    assert f["sla_resolution.num"].value == 3 and f["sla_resolution.den"].value == 4
    assert "sla_resolution.change_pts" not in f
    assert f["sla_resolution.before"].value == pytest.approx(80.0)  # last month is a full sample


def test_small_sample_last_month_gives_no_before_or_change(acme):
    prev = copy.deepcopy(acme["prev"])
    prev["sla_resolution"] = {"num": 3, "den": 4, "blank": 0}
    f = by_key(build_facts(acme["cur"], prev)["summary"])
    assert f["sla_resolution"].value == pytest.approx(90.0)
    assert "sla_resolution.before" not in f and "sla_resolution.change_pts" not in f


def test_pct_change_none_gives_no_change_pct_fact(acme):
    prev = copy.deepcopy(acme["prev"])
    prev["opened"] = 0
    f = by_key(build_facts(acme["cur"], prev)["summary"])
    assert f["opened.change"].value == 11
    assert "opened.change_pct" not in f


def test_backlog_section(acme):
    f = by_key(build_facts(acme["cur"], acme["prev"])["backlog"])
    assert f["backlog_start"].value == 0 and f["backlog_end"].value == 1
    assert f["backlog_end.change"].value == 1
    assert "backlog_end.change_pct" not in f  # start is 0
    assert f["ageing.7-30 days"].value == 1


def test_no_client_or_team_name_in_any_fact(acme):
    tmp = acme["tmp"]
    hdf, hrows = hours_figures.load(write_hours(tmp, plain_hours(client="Acme")))
    hours = hours_figures.hours_month(hdf, hrows, "Acme", "2026-03")
    assert set(hours["by_team"]) == {"Alpha", "Beta"}
    sla = sla_settings.read_settings(sla_file(tmp), "Acme")
    year = {"months": {"2026-02": acme["prev"], "2026-03": acme["cur"]},
            "totals": history.year_totals({"2026-02": acme["prev"], "2026-03": acme["cur"]})}
    facts = build_facts(acme["cur"], acme["prev"], sla, hours, year)
    n = 0
    for sec in facts.values():
        for fact in sec:
            n += 1
            for name in ("Acme", "Alpha", "Beta"):
                assert name.lower() not in fact.key.lower(), fact.key
                assert name.lower() not in fact.label.lower(), fact.label
    assert n > 40


def test_hours_section_empty_when_hours_is_none(acme):
    f = build_facts(acme["cur"], acme["prev"], hours=None)
    assert f["hours"] == []
    assert set(f) == set(SECTIONS)


def test_hours_section_from_hours(acme):
    hdf, hrows = hours_figures.load(write_hours(acme["tmp"], plain_hours(client="Acme")))
    hours = hours_figures.hours_month(hdf, hrows, "Acme", "2026-03")
    f = by_key(build_facts(acme["cur"], acme["prev"], hours=hours)["hours"])
    assert f["booked_hours"].value == 120 and f["planned_hours"].value == 120
    assert f["overtime_hours"].value == 6
    assert f["overtime_share"].value == pytest.approx(5.0) and f["overtime_share"].unit == "pct"
    assert f["vacation_days"].value == 1 and f["vacation_days"].unit == "days"


def test_year_empty_without_year_dict(acme):
    assert build_facts(acme["cur"], acme["prev"])["year"] == []


def test_year_section(acme):
    months = {"2026-02": acme["prev"], "2026-03": acme["cur"]}
    year = {"months": months, "totals": history.year_totals(months)}
    f = by_key(build_facts(acme["cur"], acme["prev"], year=year)["year"])
    assert f["year.months"].value == 2
    assert "year.months_without" not in f
    assert f["year.opened"].value == 21 and f["year.resolved"].value == 20
    assert f["year.2026-03.opened"].value == 11
    assert f["year.2026-02.sla_resolution"].value == pytest.approx(80.0)
    assert f["year.sla_resolution"].value == pytest.approx(85.0)  # 17 of 20


def test_year_section_counts_months_without_figures(acme):
    months = {"2026-01": None, "2026-02": acme["prev"], "2026-03": acme["cur"]}
    year = {"months": months, "totals": history.year_totals(months)}
    f = by_key(build_facts(acme["cur"], acme["prev"], year=year)["year"])
    assert f["year.months"].value == 2 and f["year.months_without"].value == 1
    assert not any(k.startswith("year.2026-01") for k in f)


def test_sla_targets(acme):
    sla = sla_settings.read_settings(sla_file(acme["tmp"], per_priority={"P1": (0.95, 0.85)}), "Acme")
    f = by_key(build_facts(acme["cur"], acme["prev"], sla)["service_levels"])
    assert f["target.resolution"].value == pytest.approx(90.0) and f["target.resolution"].unit == "pct"
    assert "target.response" not in f  # "none"
    assert f["target.resolution.P1"].value == pytest.approx(85.0)
    assert f["target.response.P1"].value == pytest.approx(95.0)
    assert "target.resolution.P2" not in f
    assert f["target.respond_hours.P1"].value == pytest.approx(0.25) and f["target.respond_hours.P1"].unit == "hours"
    assert f["target.resolve_hours.P1"].value == pytest.approx(4.0)
    assert f["target.resolve_hours.P4"].value == pytest.approx(120.0)


def test_no_sla_gives_no_target_facts(acme):
    f = build_facts(acme["cur"], acme["prev"], None)["service_levels"]
    assert not any(x.key.startswith("target.") for x in f)


def test_types_and_channels_are_named(acme):
    f = by_key(build_facts(acme["cur"], acme["prev"])["volumes"])
    assert f["opened.type.incident"].value == 11
    assert f["opened.channel.email"].value == 4 and f["opened.channel.portal"].value == 7
    assert f["opened.P3"].value == 9 and f["opened.P3.change"].value == -1  # Feb: 10 P3
    assert f["priorities"].value == 4


def test_fact_mismatch_is_an_assertion_error():
    assert issubclass(FactMismatch, AssertionError)
