"""Tests for the month history (servicebrief/history.py) and the year view / history wiring in the report.
All data is made up; expected values are worked out by hand in the comments."""
from __future__ import annotations

import copy
import json

import pytest
from docx import Document
from test_report import (NAMES, FakeCharts, bullets, resolved, row, table_rows, write_hours, write_tickets)

from servicebrief import figures, history, hours_figures, report
from servicebrief.figures import FigureMismatch

CLIENT = "Hist"


# ----------------------------------------------------------------------------------------------------------------
# Helpers

def figs_for(tmp_path, rows, month, client=CLIENT, name="f.csv"):
    df, raw = figures.load(write_tickets(tmp_path, rows, name))
    return figures.month_figures(df, raw, client, month)


def rate(num, den, blank=0):
    return {"num": num, "den": den, "blank": blank}


def mf(month, opened, resolved_, res, resp, client=CLIENT):
    """Hand-made month figures with just what year_totals reads. Everything is P1, so the by-priority figures
    are the headline figures with the other priorities empty."""
    zero = {p: 0 for p in figures.PRIORITIES}
    empty = {p: rate(0, 0) for p in figures.PRIORITIES}
    return {"client": client, "month": month, "opened": opened, "resolved": resolved_,
            "opened_by_priority": {**zero, "P1": opened}, "resolved_by_priority": {**zero, "P1": resolved_},
            "sla_resolution": rate(*res), "sla_response": rate(*resp),
            "sla_resolution_by_priority": {**empty, "P1": rate(*res)},
            "sla_response_by_priority": {**empty, "P1": rate(*resp)}}


def hrs(booked, **teams):
    return {"booked_hours": booked, "by_team": {t: {"booked_hours": v} for t, v in teams.items()}}


def small_export(tmp_path, client=CLIENT):
    """Jan 2 resolved, Feb 3 resolved, Mar 1 resolved; nothing open at any month end."""
    rows = ([resolved(client, "2026-01") for _ in range(2)] + [resolved(client, "2026-02") for _ in range(3)]
            + [resolved(client, "2026-03")])
    return write_tickets(tmp_path, rows, "small.csv")


# ----------------------------------------------------------------------------------------------------------------
# Store

def test_save_and_load_round_trip(tmp_path):
    h = tmp_path / "hist"
    jan = figs_for(tmp_path, [resolved(CLIENT, "2026-01") for _ in range(4)], "2026-01")
    assert history.save_month(h, CLIENT, jan, {"booked_hours": 12.5}) == "saved"
    stored = history.load(h, CLIENT)
    assert list(stored) == ["2026-01"]
    kept = {k: v for k, v in jan.items() if k not in history.NOT_STORED}  # month-only figures are not stored
    assert stored["2026-01"]["figures"] == json.loads(json.dumps(kept))
    assert stored["2026-01"]["figures"]["opened"] == 4  # 4 tickets opened and resolved by hand
    assert stored["2026-01"]["hours"] == {"booked_hours": 12.5}
    assert history.load(h, "Nobody Else") == {}  # nothing stored for another client: empty, not an error
    assert history.load(tmp_path / "no_folder", CLIENT) == {}


def test_months_load_in_month_order(tmp_path):
    h = tmp_path / "hist"
    for m in ("2026-03", "2026-01", "2026-02"):
        history.save_month(h, CLIENT, figs_for(tmp_path, [resolved(CLIENT, m)], m), None)
    assert list(history.load(h, CLIENT)) == ["2026-01", "2026-02", "2026-03"]


def test_same_figures_again_is_unchanged(tmp_path):
    h = tmp_path / "hist"
    jan = figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01")
    history.save_month(h, CLIENT, jan, None)
    before = history.path_for(h, CLIENT).read_bytes()
    assert history.save_month(h, CLIENT, copy.deepcopy(jan), None) == "unchanged"
    assert history.path_for(h, CLIENT).read_bytes() == before


def test_conflict_lists_the_differences_and_leaves_the_file_alone(tmp_path):
    h = tmp_path / "hist"
    history.save_month(h, CLIENT, figs_for(tmp_path, [resolved(CLIENT, "2026-01") for _ in range(4)], "2026-01"), None)
    before = history.path_for(h, CLIENT).read_bytes()
    five = figs_for(tmp_path, [resolved(CLIENT, "2026-01") for _ in range(5)], "2026-01", name="five.csv")
    with pytest.raises(history.HistoryConflict) as e:
        history.save_month(h, CLIENT, five, None)
    msg = str(e.value)
    assert "2026-01" in msg and "--replace-month" in msg
    assert "figures.opened: stored 4, now 5" in msg  # 4 stored by hand, 5 now
    assert "difference(s)" in msg
    assert isinstance(e.value, history.HistoryError)
    assert history.path_for(h, CLIENT).read_bytes() == before


def test_conflict_when_only_the_hours_differ(tmp_path):
    h = tmp_path / "hist"
    jan = figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01")
    history.save_month(h, CLIENT, jan, {"booked_hours": 10.0})
    with pytest.raises(history.HistoryConflict, match="hours"):
        history.save_month(h, CLIENT, jan, {"booked_hours": 11.0})
    with pytest.raises(history.HistoryConflict):
        history.save_month(h, CLIENT, jan, None)


def test_replace_overwrites(tmp_path):
    h = tmp_path / "hist"
    history.save_month(h, CLIENT, figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01"), None)
    two = figs_for(tmp_path, [resolved(CLIENT, "2026-01") for _ in range(2)], "2026-01", name="two.csv")
    assert history.save_month(h, CLIENT, two, None, replace=True) == "replaced"
    assert history.load(h, CLIENT)["2026-01"]["figures"]["opened"] == 2


def test_dry_run_writes_nothing(tmp_path):
    h = tmp_path / "hist"
    one = figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01")
    assert history.save_month(h, CLIENT, one, None, dry_run=True) == "saved"
    assert not h.exists()  # not even the folder
    history.save_month(h, CLIENT, one, None)
    before = history.path_for(h, CLIENT).read_bytes()
    two = figs_for(tmp_path, [resolved(CLIENT, "2026-01") for _ in range(2)], "2026-01", name="two.csv")
    with pytest.raises(history.HistoryConflict):
        history.save_month(h, CLIENT, two, None, dry_run=True)
    assert history.save_month(h, CLIENT, two, None, replace=True, dry_run=True) == "replaced"
    assert history.save_month(h, CLIENT, one, None, dry_run=True) == "unchanged"
    assert history.path_for(h, CLIENT).read_bytes() == before


def test_figures_for_another_client_or_a_bad_month_are_refused(tmp_path):
    h = tmp_path / "hist"
    other = figs_for(tmp_path, [resolved("Other", "2026-01")], "2026-01", client="Other")
    with pytest.raises(history.HistoryError, match="Other"):
        history.save_month(h, CLIENT, other, None)
    bad = dict(figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01", name="b.csv"), month="2026-13")
    with pytest.raises(history.HistoryError, match="YYYY-MM"):
        history.save_month(h, CLIENT, bad, None)
    assert not h.exists()


def _write(h, client, data):
    p = history.path_for(h, client)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_a_file_for_another_client_stops(tmp_path):
    h = tmp_path / "hist"
    jan = figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01")
    _write(h, CLIENT, {"format": 1, "client": "Someone Else", "months": {"2026-01": {"figures": jan, "hours": None}}})
    with pytest.raises(history.HistoryError, match="Someone Else"):
        history.load(h, CLIENT)
    with pytest.raises(history.HistoryError):
        history.save_month(h, CLIENT, jan, None)


def test_a_month_stored_under_the_wrong_key_stops(tmp_path):
    h = tmp_path / "hist"
    jan = figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01")
    _write(h, CLIENT, {"format": 1, "client": CLIENT, "months": {"2026-02": {"figures": jan, "hours": None}}})
    with pytest.raises(history.HistoryError, match="2026-02"):
        history.load(h, CLIENT)
    _write(h, CLIENT, {"format": 1, "client": CLIENT, "months": {"Feb": {"figures": jan, "hours": None}}})
    with pytest.raises(history.HistoryError, match="YYYY-MM"):
        history.load(h, CLIENT)
    _write(h, CLIENT, {"format": 1, "client": CLIENT, "months": {"2026-01": {"hours": None}}})
    with pytest.raises(history.HistoryError):
        history.load(h, CLIENT)


def test_a_figure_entry_for_another_client_inside_the_right_file_stops(tmp_path):
    h = tmp_path / "hist"
    other = figs_for(tmp_path, [resolved("Other", "2026-01")], "2026-01", client="Other")
    _write(h, CLIENT, {"format": 1, "client": CLIENT, "months": {"2026-01": {"figures": other, "hours": None}}})
    with pytest.raises(history.HistoryError):
        history.load(h, CLIENT)


@pytest.mark.parametrize("text", ["{not json", "", "[]", '{"format": 2, "client": "Hist", "months": {}}',
                                  '{"format": 1, "client": "Hist"}', '{"client": "Hist", "months": {}}',
                                  '{"format": 1, "client": "Hist", "months": []}'])
def test_a_broken_or_wrong_format_file_stops(tmp_path, text):
    h = tmp_path / "hist"
    _write(h, CLIENT, text)
    with pytest.raises(history.HistoryError):
        history.load(h, CLIENT)
    with pytest.raises(history.HistoryError):  # saving must not overwrite a file it cannot read
        history.save_month(h, CLIENT, figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01"), None)
    assert history.path_for(h, CLIENT).read_text(encoding="utf-8") == text


def test_odd_client_names_give_a_safe_file_name(tmp_path):
    h = tmp_path / "hist"
    for client in ("Müller & Söhne AG/Zürich", "../../evil", 'Acme: "Co" <1>', "A B", "a-b"):
        name = history.path_for(h, client).name
        assert name.endswith(".json") and name[:-5].replace("-", "").isalnum() and name == name.lower()
        assert history.path_for(h, client).parent == h  # never leaves the folder
    assert history.slug("Müller & Söhne AG/Zürich") == "m-ller-s-hne-ag-z-rich"
    assert history.slug("../../evil") == "evil"
    # a real save under an odd name works, and the name inside the file is exact
    client = "Müller & Söhne AG/Zürich"
    history.save_month(h, client, figs_for(tmp_path, [resolved(client, "2026-01")], "2026-01", client=client), None)
    assert list(p.name for p in h.iterdir()) == ["m-ller-s-hne-ag-z-rich.json"]
    assert list(history.load(h, client)) == ["2026-01"]
    with pytest.raises(history.HistoryError):
        history.slug("???")
    with pytest.raises(history.HistoryError):
        history.slug("")


def test_two_clients_with_the_same_slug_do_not_mix(tmp_path):
    h = tmp_path / "hist"
    history.save_month(h, "A B", figs_for(tmp_path, [resolved("A B", "2026-01")], "2026-01", client="A B"), None)
    with pytest.raises(history.HistoryError, match="A B"):
        history.load(h, "a-b")


def test_no_temp_file_is_left_behind(tmp_path):
    h = tmp_path / "hist"
    history.save_month(h, CLIENT, figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01"), None)
    assert [p.name for p in h.iterdir()] == ["hist.json"]


# ----------------------------------------------------------------------------------------------------------------
# breaks

def bl(start, end):
    return {"backlog_start": start, "backlog_end": end}


def test_breaks_nothing_for_consecutive_consistent_months():
    assert history.breaks({"2026-01": bl(0, 3), "2026-02": bl(3, 5), "2026-03": bl(5, 0)}) == []
    assert history.breaks({}) == [] and history.breaks({"2026-01": bl(0, 3)}) == []


def test_breaks_one_missing_month():
    assert history.breaks({"2026-01": bl(0, 3), "2026-03": bl(3, 4)}) == [
        "No figures for 2026-02 (between 2026-01 and 2026-03)."]


def test_breaks_several_missing_months_across_a_year_end():
    assert history.breaks({"2025-11": bl(0, 3), "2026-03": bl(9, 9)}) == [
        "No figures for 2025-12, 2026-01, 2026-02 (between 2025-11 and 2026-03)."]


def test_breaks_a_gap_hides_the_carry_over_check_but_later_pairs_are_still_checked():
    # Jan -> Mar is a gap (no carry-over comparison), Mar -> Apr: end 4, start 7 differ.
    assert history.breaks({"2026-01": bl(0, 3), "2026-03": bl(9, 4), "2026-04": bl(7, 7)}) == [
        "No figures for 2026-02 (between 2026-01 and 2026-03).",
        "Open tickets at the end of 2026-03 were 4 in that month's figures, but 7 at the start of 2026-04 "
        "(the exports differ: tickets changed or missing between them)."]


def test_breaks_carry_over_difference_with_thousands_and_any_order():
    notes = history.breaks({"2026-02": bl(1500, 0), "2026-01": bl(0, 1200)})
    assert notes == ["Open tickets at the end of 2026-01 were 1,200 in that month's figures, but 1,500 at the "
                     "start of 2026-02 (the exports differ: tickets changed or missing between them)."]


def test_breaks_accepts_stored_entries():
    entries = {"2026-01": {"figures": bl(0, 3), "hours": None}, "2026-02": {"figures": bl(4, 4), "hours": None}}
    assert len(history.breaks(entries)) == 1 and "3" in history.breaks(entries)[0]


# ----------------------------------------------------------------------------------------------------------------
# year_months and year_totals

def test_year_months_window():
    assert history.year_months("2026-03", ["2026-03"]) == ["2026-03"]
    assert history.year_months("2026-03", []) == ["2026-03"]
    assert history.year_months("2026-03", ["2026-01", "2026-03"]) == ["2026-01", "2026-02", "2026-03"]
    # 12 months ending March 2026 start in April 2025, even if figures go back further
    w = history.year_months("2026-03", ["2024-06", "2026-03"])
    assert len(w) == 12 and w[0] == "2025-04" and w[-1] == "2026-03"
    # exactly 12 months of data: Apr 2025 to Mar 2026
    assert history.year_months("2026-03", ["2025-04"])[0] == "2025-04"
    assert history.year_months("2026-03", ["2025-05"])[0] == "2025-05"


def totals_series():
    # Jan: opened 4, resolved 3, resolution 2 of 3, response 3 of 3
    # Feb: no figures
    # Mar: opened 6, resolved 5, resolution 4 of 5 (1 blank), response 5 of 5
    # Apr: opened 2, resolved 2, resolution 1 of 2, response 2 of 2
    return {"2026-01": mf("2026-01", 4, 3, (2, 3), (3, 3)), "2026-02": None,
            "2026-03": mf("2026-03", 6, 5, (4, 5, 1), (5, 5)), "2026-04": mf("2026-04", 2, 2, (1, 2), (2, 2))}


def test_year_totals_hand_worked_with_a_gap_month():
    t = history.year_totals(totals_series())
    # opened 4 + 6 + 2 = 12, resolved 3 + 5 + 2 = 10, resolution 2+4+1 = 7 of 3+5+2 = 10 (blank 1), response 10 of 10
    assert t["months_with_figures"] == 3 and t["months_without"] == ["2026-02"]
    assert (t["opened"], t["resolved"]) == (12, 10)
    assert t["sla_resolution"] == {"num": 7, "den": 10, "blank": 1}
    assert t["sla_response"] == {"num": 10, "den": 10, "blank": 0}
    assert "booked_hours" not in t  # only when hours are given


def test_year_totals_all_months_without_figures():
    t = history.year_totals({"2026-01": None, "2026-02": None})
    assert t["months_with_figures"] == 0 and t["months_without"] == ["2026-01", "2026-02"]
    assert t["opened"] == 0 and t["sla_resolution"]["den"] == 0  # den 0 is "not provided", the report never shows 0%


def test_year_totals_does_not_change_its_input():
    s = totals_series()
    before = copy.deepcopy(s)
    history.year_totals(s)
    assert s == before


def test_year_totals_stops_when_opened_is_not_the_sum_of_opened_by_priority():
    s = totals_series()
    s["2026-03"]["opened_by_priority"]["P2"] = 1  # priorities now add up to 7, the headline says 6
    with pytest.raises(FigureMismatch, match="opened"):
        history.year_totals(s)


def test_year_totals_stops_when_resolved_by_priority_differs():
    s = totals_series()
    s["2026-04"]["resolved_by_priority"]["P1"] = 1  # headline says 2
    with pytest.raises(FigureMismatch, match="resolved"):
        history.year_totals(s)


def test_year_totals_stops_when_an_sla_figure_differs_by_priority():
    for key in ("sla_resolution", "sla_response"):
        s = totals_series()
        s["2026-01"][f"{key}_by_priority"]["P1"]["num"] -= 1
        with pytest.raises(FigureMismatch, match=key):
            history.year_totals(s)
        s = totals_series()
        s["2026-01"][f"{key}_by_priority"]["P1"]["blank"] += 1
        with pytest.raises(FigureMismatch, match=key):
            history.year_totals(s)


def test_year_totals_booked_hours_two_ways():
    hours = {"2026-01": hrs(10.5, A=6.25, B=4.25), "2026-02": hrs(99.0, A=99.0),  # Feb has no figures: left out
             "2026-03": {"booked_hours": None, "by_team": {}},  # no timesheets: not provided, left out
             "2026-04": hrs(4.0, A=4.0)}
    t = history.year_totals(totals_series(), hours)
    assert t["booked_hours"] == 14.5 and t["booked_months"] == 2  # 10.5 + 4.0
    assert (t["opened"], t["resolved"]) == (12, 10)  # the headline totals are unchanged
    none = history.year_totals(totals_series(), {"2026-03": None})
    assert none["booked_hours"] is None and none["booked_months"] == 0


def test_year_totals_stops_when_booked_teams_do_not_add_to_the_month():
    hours = {"2026-01": hrs(10.5, A=6.25, B=4.0), "2026-04": hrs(4.0, A=4.0)}  # teams add up to 10.25
    with pytest.raises(FigureMismatch, match="booked hours"):
        history.year_totals(totals_series(), hours)


# ----------------------------------------------------------------------------------------------------------------
# fill and the command line

def test_fill_stores_every_month_from_the_first_to_until(tmp_path):
    h = tmp_path / "hist"
    done = history.fill(h, small_export(tmp_path), CLIENT, "2026-03")
    assert done == {"2026-01": "saved", "2026-02": "saved", "2026-03": "saved"}
    stored = history.load(h, CLIENT)
    assert [stored[m]["figures"]["opened"] for m in stored] == [2, 3, 1]  # by hand: 2, 3 and 1 tickets
    assert [stored[m]["figures"]["backlog_end"] for m in stored] == [0, 0, 0]
    assert all(e["hours"] is None for e in stored.values())
    assert history.breaks(stored) == []


def test_fill_twice_is_all_unchanged_and_replace_is_needed_for_other_figures(tmp_path):
    h = tmp_path / "hist"
    path = small_export(tmp_path)
    history.fill(h, path, CLIENT, "2026-03")
    before = history.path_for(h, CLIENT).read_bytes()
    assert history.fill(h, path, CLIENT, "2026-03") == {m: "unchanged" for m in ("2026-01", "2026-02", "2026-03")}
    assert history.path_for(h, CLIENT).read_bytes() == before
    # a longer export where January has one more ticket: January now differs
    rows = [resolved(CLIENT, "2026-01") for _ in range(3)] + [resolved(CLIENT, "2026-02") for _ in range(3)] \
        + [resolved(CLIENT, "2026-03")]
    longer = write_tickets(tmp_path, rows, "longer.csv")
    with pytest.raises(history.HistoryConflict, match="2026-01"):
        history.fill(h, longer, CLIENT, "2026-03")
    assert history.path_for(h, CLIENT).read_bytes() == before
    assert history.fill(h, longer, CLIENT, "2026-03", replace=True) == {
        "2026-01": "replaced", "2026-02": "unchanged", "2026-03": "unchanged"}


def test_fill_with_from_and_until_inside_the_export(tmp_path):
    h = tmp_path / "hist"
    assert history.fill(h, small_export(tmp_path), CLIENT, "2026-02", first="2026-02") == {"2026-02": "saved"}
    assert list(history.load(h, CLIENT)) == ["2026-02"]


def test_fill_until_before_the_first_month_stops(tmp_path):
    h = tmp_path / "hist"
    with pytest.raises(history.HistoryError, match="after --until"):
        history.fill(h, small_export(tmp_path), CLIENT, "2025-12")
    with pytest.raises(history.HistoryError, match="after --until"):
        history.fill(h, small_export(tmp_path), CLIENT, "2026-01", first="2026-02")
    with pytest.raises(history.HistoryError, match="YYYY-MM"):
        history.fill(h, small_export(tmp_path), CLIENT, "2026-1")
    assert not h.exists()


def test_fill_unknown_client_stops(tmp_path):
    with pytest.raises(history.HistoryError, match="Nobody"):
        history.fill(tmp_path / "hist", small_export(tmp_path), "Nobody", "2026-03")


def test_fill_with_hours_stores_each_months_hours(tmp_path):
    h = tmp_path / "hist"
    hours = write_hours(tmp_path, [(CLIENT, "Alpha", "2026-01-05", "booked_hours", 8, "timesheets"),
                                   (CLIENT, "Alpha", "2026-01-05", "overtime_hours", 0, "timesheets"),
                                   (CLIENT, "Alpha", "2026-03-05", "booked_hours", 5.5, "timesheets"),
                                   (CLIENT, "Alpha", "2026-03-05", "overtime_hours", 0, "timesheets")])
    history.fill(h, small_export(tmp_path), CLIENT, "2026-03", hours_csv=hours)
    stored = history.load(h, CLIENT)
    assert stored["2026-01"]["hours"]["booked_hours"] == 8.0
    assert stored["2026-02"]["hours"]["booked_hours"] is None  # no timesheet rows in February: not provided
    assert stored["2026-03"]["hours"]["booked_hours"] == 5.5


def test_cli_fill_and_show_print_what_they_did(tmp_path, capsys):
    h = tmp_path / "hist"
    path = small_export(tmp_path)
    history.main(["fill", "--tickets", str(path), "--client", CLIENT, "--until", "2026-03", "--history", str(h)])
    assert capsys.readouterr().out.splitlines() == [
        "2026-01: saved", "2026-02: saved", "2026-03: saved", "Hist: 3 month(s) stored, 2026-01 to 2026-03"]
    history.main(["fill", "--tickets", str(path), "--client", CLIENT, "--until", "2026-03", "--history", str(h)])
    assert capsys.readouterr().out.splitlines()[:3] == ["2026-01: unchanged", "2026-02: unchanged",
                                                       "2026-03: unchanged"]
    history.main(["show", "--client", CLIENT, "--history", str(h)])
    assert capsys.readouterr().out.splitlines() == ["Hist: 3 month(s) stored, 2026-01 to 2026-03"]


def test_cli_show_lists_breaks_and_an_empty_store(tmp_path, capsys):
    h = tmp_path / "hist"
    history.main(["show", "--client", CLIENT, "--history", str(h)])
    assert capsys.readouterr().out.splitlines() == ["Hist: 0 month(s) stored"]
    for m in ("2026-01", "2026-03"):
        history.save_month(h, CLIENT, figs_for(tmp_path, [resolved(CLIENT, m)], m), None)
    history.main(["show", "--client", CLIENT, "--history", str(h)])
    assert capsys.readouterr().out.splitlines() == [
        "Hist: 2 month(s) stored, 2026-01 to 2026-03", "  No figures for 2026-02 (between 2026-01 and 2026-03)."]


def test_cli_stops_with_a_plain_message(tmp_path):
    with pytest.raises(SystemExit) as e:
        history.main(["fill", "--tickets", str(small_export(tmp_path)), "--client", CLIENT, "--until", "2025-12",
                      "--history", str(tmp_path / "hist")])
    assert str(e.value).startswith("Stopped: ") and "after --until" in str(e.value)
    with pytest.raises(SystemExit) as e:
        history.main(["show", "--client", CLIENT, "--history", str(tmp_path / "x.txt" / "y")]) \
            if False else history.main(["fill", "--tickets", str(tmp_path / "missing.csv"), "--client", CLIENT,
                                         "--until", "2026-03", "--history", str(tmp_path / "hist")])
    assert str(e.value).startswith("Stopped: ")


# ----------------------------------------------------------------------------------------------------------------
# Report with a history
#
# Client Hist. Stored: January and March. Report month: April, from an export that holds only April's tickets plus
# the one ticket still open from 20 March (as a real month-end export would).
#   Jan: 4 resolved (2 P1 met; 2 P3, one met, one not) -> opened 4, resolved 4, open at end 0,
#        resolution 3 of 4, response 4 of 4 (all flags true), median 2.0 h; booked hours stored: 100.25
#   Feb: not stored (gap)
#   Mar: 10 resolved P3 met + 1 ticket opened 20 Mar, still open -> opened 11, resolved 10, open at end 1,
#        resolution 10 of 10 = 100.0%, response 10 of 10, median 2.0 h; hours stored as None (not provided)
#   Apr: 5 resolved P3 (resolution all met, response met 4 of 5) -> opened 5, resolved 5, open at start 1 and at
#        end 1 (the March ticket), resolution 5 of 5 (small), response 4 of 5 (small), median 2.0 h; booked 15.0
# Year view: Jan, Feb (no figures), Mar, Apr. Total (3 months): opened 4+11+5 = 20, resolved 4+10+5 = 19,
# resolution (3+10+5) of (4+10+5) = 18 of 19 = 94.7%, response (4+10+4) of (4+10+5) = 18 of 19 = 94.7%.
# Booked hours total 100.25 + 15.0 = 115.25, covering 2 of 3 months.

def hist_rows():
    jan = [resolved(CLIENT, "2026-01", priority="P1") for _ in range(2)] + \
          [resolved(CLIENT, "2026-01", priority="P3"), resolved(CLIENT, "2026-01", priority="P3", sla_res="false")]
    mar = [resolved(CLIENT, "2026-03") for _ in range(10)]
    open_mar = row(client=CLIENT, opened_at="2026-03-20 08:00:00", channel="portal")
    apr = [resolved(CLIENT, "2026-04", sla_response_met="false" if i == 0 else "true") for i in range(5)]
    return jan, mar, open_mar, apr


def hours_rows(month, a, b):
    d = f"{month}-05"
    return [(CLIENT, "Alpha", d, "booked_hours", a, "timesheets"), (CLIENT, "Alpha", d, "overtime_hours", 0, "timesheets"),
            (CLIENT, "Beta", d, "booked_hours", b, "timesheets"), (CLIENT, "Beta", d, "overtime_hours", 0, "timesheets")]


class Setup:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.dir = tmp_path / "hist"
        jan, mar, open_mar, apr = hist_rows()
        # the full picture, as a long export would have it: used to store January and March
        full = write_tickets(tmp_path, jan + mar + [open_mar] + apr, "full.csv")
        df, raw = figures.load(full)
        jan_hours_csv = write_hours(tmp_path, hours_rows("2026-01", 60.25, 40.0), "jan_hours.csv")
        hdf, hraw = hours_figures.load(jan_hours_csv)
        history.save_month(self.dir, CLIENT, figures.month_figures(df, raw, CLIENT, "2026-01"),
                           hours_figures.hours_month(hdf, hraw, CLIENT, "2026-01"))
        history.save_month(self.dir, CLIENT, figures.month_figures(df, raw, CLIENT, "2026-03"), None)
        self.tickets = write_tickets(tmp_path, [open_mar] + apr, "april.csv")  # only April and the old open ticket
        self.hours = write_hours(tmp_path, hours_rows("2026-04", 10.0, 5.0), "apr_hours.csv")
        self.names = {"Zora Quellmatt"}

    def build(self, copy_="internal", history_=True, hours=True, name="r.docx"):
        charts = FakeCharts()
        path = report.build_report(self.tickets, CLIENT, "2026-04", self.tmp / name, hours_csv=self.hours if hours else None,
                                   charts=charts, copy=copy_, names=self.names,
                                   history=history.load(self.dir, CLIENT) if history_ else None)
        return Document(str(path)), charts


def year_table(doc):
    return next(t for t in doc.tables if t.rows[0].cells[0].text == "Month")


def test_stored_months_are_stored_as_worked_out_by_hand(tmp_path):
    s = Setup(tmp_path)
    st = history.load(s.dir, CLIENT)
    assert list(st) == ["2026-01", "2026-03"]
    jan, mar = st["2026-01"]["figures"], st["2026-03"]["figures"]
    assert (jan["opened"], jan["resolved"], jan["backlog_end"]) == (4, 4, 0)
    assert (jan["sla_resolution"]["num"], jan["sla_resolution"]["den"]) == (3, 4)
    assert (mar["opened"], mar["resolved"], mar["backlog_end"]) == (11, 10, 1)
    assert st["2026-01"]["hours"]["booked_hours"] == 100.25 and st["2026-03"]["hours"] is None


def test_year_view_table_internal_hand_worked(tmp_path):
    doc, _ = Setup(tmp_path).build()
    assert "Year view" in [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
    t = year_table(doc)
    assert [c.text for c in t.rows[0].cells] == [
        "Month", "Opened", "Resolved", "Open at month end", "Resolution SLA met", "Response SLA met",
        "Median resolution time (hours)", "Booked hours"]
    r = table_rows(t)
    assert list(r) == ["January 2026", "February 2026", "March 2026", "April 2026", "Total (3 months)"]
    assert r["January 2026"] == ["4", "4", "0", "3 of 4", "4 of 4", "2.0", "100.25"]
    assert r["February 2026"] == ["no figures"] * 7
    assert r["March 2026"] == ["11", "10", "1", "100.0%", "100.0%", "2.0", "not provided"]  # 10 of 10, hours not stored
    assert r["April 2026"] == ["5", "5", "1", "5 of 5", "4 of 5", "2.0", "15.00"]
    assert r["Total (3 months)"] == ["20", "19", "-", "94.7%", "94.7%", "-", "115.25"]
    text = [p.text for p in doc.paragraphs]
    assert "Booked hours total covers 2 of 3 months." in text
    assert "No figures for: February 2026 (shown as gaps, not as 0)." in text
    # the section ends with its commentary (Step 10: the year view's rule sentences), before Hours
    i = text.index("Year view")
    assert text[text.index("Hours") - 1] == ("Commentary: In the 3 months of the year view, 20 tickets were opened "
                                             "and 19 resolved. Resolution SLA met for the year view was 94.7%. "
                                             "1 month(s) have no figures and are shown as gaps.")
    assert i < text.index("Hours")
    assert [p.text for p in doc.paragraphs if p.style.name == "Caption" and p.text.endswith("Month by month")] == [
        "Table 10: Month by month"]  # after summary, priority, type, channel, SLA by priority (no SLA settings) and
    # Step 14's by category, quick and long, reassignment, automation candidates (no candidate, so no savings): 9


def test_year_view_client_copy_has_no_hours(tmp_path):
    s = Setup(tmp_path)
    doc, _ = s.build("client")
    t = year_table(doc)
    assert [c.text for c in t.rows[0].cells] == [
        "Month", "Opened", "Resolved", "Open at month end", "Resolution SLA met", "Response SLA met",
        "Median resolution time (hours)"]
    r = table_rows(t)
    assert r["January 2026"] == ["4", "4", "0", "3 of 4", "4 of 4", "2.0"]
    assert r["February 2026"] == ["no figures"] * 6
    assert r["Total (3 months)"] == ["20", "19", "-", "94.7%", "94.7%", "-"]
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Booked hours" not in text and "booked" not in text.lower()
    assert "No figures for: February 2026 (shown as gaps, not as 0)." in text
    assert "Month history" not in text and "100.25" not in text
    assert [p.text for p in doc.paragraphs if p.style.name == "Heading 1"][-1] == "Year view"


def test_months_come_only_from_the_history_and_gaps_reach_the_charts_as_none(tmp_path):
    s = Setup(tmp_path)
    doc, charts = s.build()
    months, opened, resolved_ = charts.calls["volume_trend"]
    assert months == ["2026-01", "2026-02", "2026-03", "2026-04"]  # the export alone would start in March
    assert opened == [4, None, 11, 5] and resolved_ == [4, None, 10, 5]  # February is a gap, never 0
    assert charts.calls["backlog_trend"][1] == [0, None, 1, 1]
    assert charts.calls["sla_trend"][1] == [0.75, None, 1.0, 1.0]  # 3 of 4, 10 of 10, 5 of 5
    # summary "last month" is March, taken from the history: 11 opened, not the 1 the April export would give
    rows = table_rows(doc.tables[0])
    assert rows["Opened"][:3] == ["5", "11", "-6"]


def test_an_old_open_ticket_in_a_single_month_export_does_not_invent_earlier_months(tmp_path):
    s = Setup(tmp_path)
    # an empty history: the export has a ticket opened in March, but March is NOT worked out from it
    empty = tmp_path / "empty_hist"
    charts = FakeCharts()
    path = report.build_report(s.tickets, CLIENT, "2026-04", tmp_path / "x.docx", charts=charts,
                               history=history.load(empty, CLIENT))
    assert charts.calls["volume_trend"][0] == ["2026-04"]
    doc = Document(str(path))
    assert table_rows(doc.tables[0])["Opened"][1] == "-"  # no last month
    r = table_rows(year_table(doc))
    assert list(r) == ["April 2026", "Total (1 month)"]
    # without a history the old behaviour stays: March is worked out from the export (1 ticket opened in March)
    doc2, charts2 = s.build(history_=False)
    assert charts2.calls["volume_trend"][0] == ["2026-03", "2026-04"]
    assert charts2.calls["volume_trend"][1] == [1, 5]
    r2 = table_rows(year_table(doc2))
    assert list(r2) == ["March 2026", "April 2026", "Total (2 months)"]
    assert r2["March 2026"][:3] == ["1", "0", "1"]  # opened 1, resolved 0, open at end 1


def test_month_history_bullets_only_in_the_internal_copy(tmp_path):
    s = Setup(tmp_path)
    internal, _ = s.build()
    assert "Month history: No figures for 2026-02 (between 2026-01 and 2026-03)." in bullets(internal)
    assert sum(1 for b in bullets(internal) if b.startswith("Month history:")) == 1  # Mar -> Apr carries over (1 and 1)
    client, _ = s.build("client", name="c.docx")
    assert not any("Month history" in p.text for p in client.paragraphs)
    assert "Month history" not in "\n".join(c.text for t in client.tables for r in t.rows for c in r.cells)


def test_carry_over_difference_shows_as_a_bullet(tmp_path):
    s = Setup(tmp_path)
    # replace stored March with figures that end with 3 open tickets, while April starts with 1
    st = history.load(s.dir, CLIENT)["2026-03"]["figures"]
    p = history.path_for(s.dir, CLIENT)
    data = json.loads(p.read_text(encoding="utf-8"))
    data["months"]["2026-03"]["figures"]["backlog_end"] = 3
    p.write_text(json.dumps(data), encoding="utf-8")
    assert st["backlog_end"] == 1
    doc, _ = s.build()
    assert any(b.startswith("Month history: Open tickets at the end of 2026-03 were 3") and "but 1 at the start of "
               "2026-04" in b for b in bullets(doc))


def test_year_view_full_twelve_months_window(tmp_path):
    # 14 consecutive months of one ticket each, filled into a history, report for the 14th: year view shows 12
    rows = []
    month = "2025-01"
    months = []
    for _ in range(14):
        months.append(month)
        rows.append(resolved(CLIENT, month))
        month = figures.month_bounds(month)[1].strftime("%Y-%m")
    path = write_tickets(tmp_path, rows, "long.csv")
    h = tmp_path / "hist"
    history.fill(h, path, CLIENT, months[-1])
    charts = FakeCharts()
    doc = Document(str(report.build_report(path, CLIENT, months[-1], tmp_path / "l.docx", charts=charts,
                                           history=history.load(h, CLIENT))))
    r = table_rows(year_table(doc))
    assert len(r) == 13 and list(r)[0] == "March 2025" and list(r)[-2] == "February 2026"  # 12 months + total
    assert list(r)[-1] == "Total (12 months)"
    assert r["Total (12 months)"][:2] == ["12", "12"]  # one opened and one resolved in each of the 12 months
    assert not any(p.text.startswith("No figures for:") for p in doc.paragraphs)
    assert len(charts.calls["volume_trend"][0]) == 13  # the trend charts keep their 13 months


# ----------------------------------------------------------------------------------------------------------------
# build_copies and the command line

def run_copies(s, out_name="o.docx", **kw):
    return report.build_copies(s.tickets, CLIENT, "2026-04", s.tmp / out_name, s.names, hours_csv=s.hours,
                               charts=FakeCharts(), history_dir=s.dir, **kw)


def test_build_copies_saves_the_month_after_both_copies(tmp_path):
    s = Setup(tmp_path)
    out = run_copies(s)
    assert set(out) == {"client", "internal"} and all(p.exists() for p in out.values())
    st = history.load(s.dir, CLIENT)
    assert list(st) == ["2026-01", "2026-03", "2026-04"]
    assert st["2026-04"]["figures"]["opened"] == 5 and st["2026-04"]["hours"]["booked_hours"] == 15.0
    # running the same report again changes nothing and still works (April is read from the history only for
    # months before April, so the figures are the same)
    before = history.path_for(s.dir, CLIENT).read_bytes()
    run_copies(s, "o2.docx")
    assert history.path_for(s.dir, CLIENT).read_bytes() == before


def test_a_failed_leak_check_saves_nothing(tmp_path):
    s = Setup(tmp_path)
    s.names = {"Hist"}  # the client name itself is on the names list: the leak check stops the run
    with pytest.raises(Exception) as e:
        run_copies(s)
    assert "leak" in str(e.value).lower()
    assert list(history.load(s.dir, CLIENT)) == ["2026-01", "2026-03"]
    assert not list(tmp_path.glob("o_*.docx"))


def test_a_conflict_stops_before_any_file_is_written(tmp_path):
    s = Setup(tmp_path)
    # April already stored with other figures (one ticket more than the export has)
    jan, mar, open_mar, apr = hist_rows()
    other = figs_for(tmp_path, apr + [resolved(CLIENT, "2026-04")], "2026-04", name="other.csv")
    history.save_month(s.dir, CLIENT, other, None)
    before = history.path_for(s.dir, CLIENT).read_bytes()
    charts = FakeCharts()
    with pytest.raises(history.HistoryConflict, match="2026-04"):
        report.build_copies(s.tickets, CLIENT, "2026-04", tmp_path / "o.docx", s.names, hours_csv=s.hours,
                            charts=charts, history_dir=s.dir)
    assert not list(tmp_path.glob("o_*.docx")) and not (tmp_path / "o_charts").exists()
    assert charts.calls == {}  # nothing was even built
    assert history.path_for(s.dir, CLIENT).read_bytes() == before


def test_replace_month_overwrites(tmp_path):
    s = Setup(tmp_path)
    jan, mar, open_mar, apr = hist_rows()
    other = figs_for(tmp_path, apr + [resolved(CLIENT, "2026-04")], "2026-04", name="other.csv")
    history.save_month(s.dir, CLIENT, other, None)
    assert history.load(s.dir, CLIENT)["2026-04"]["figures"]["opened"] == 6
    out = run_copies(s, replace_month=True)
    assert all(p.exists() for p in out.values())
    assert history.load(s.dir, CLIENT)["2026-04"]["figures"]["opened"] == 5
    # the stored April is not read for the April report itself: the year view shows this run's April
    r = table_rows(year_table(Document(str(out["internal"]))))
    assert r["April 2026"][0] == "5"


def test_build_copies_without_history_dir_writes_no_history(tmp_path):
    s = Setup(tmp_path)
    out = report.build_copies(s.tickets, CLIENT, "2026-04", tmp_path / "n.docx", s.names, charts=FakeCharts())
    assert all(p.exists() for p in out.values())
    assert list(history.load(s.dir, CLIENT)) == ["2026-01", "2026-03"]


def test_command_line_history_and_replace_month(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(__import__("sys").modules, "servicebrief.charts", FakeCharts())
    s = Setup(tmp_path)
    names = tmp_path / "names.txt"
    names.write_text("# made-up\nZora Quellmatt\n", encoding="utf-8")
    args = ["--tickets", str(s.tickets), "--client", CLIENT, "--month", "2026-04", "--out", str(tmp_path / "c" / "x.docx"),
            "--hours", str(s.hours), "--names", str(names), "--history", str(s.dir)]
    report.main(args)
    assert len(capsys.readouterr().out.split()) == 2
    assert list(history.load(s.dir, CLIENT)) == ["2026-01", "2026-03", "2026-04"]
    doc = Document(str(tmp_path / "c" / "x_internal.docx"))
    assert table_rows(year_table(doc))["Total (3 months)"][0] == "20"
    # a changed April (history says 5, the new export has one more) stops with the differences ...
    jan_, mar_, open_mar, apr = hist_rows()
    more = write_tickets(tmp_path, [open_mar] + apr + [resolved(CLIENT, "2026-04")], "april2.csv")
    args2 = ["--tickets", str(more), "--client", CLIENT, "--month", "2026-04", "--out", str(tmp_path / "d" / "y.docx"),
             "--names", str(names), "--history", str(s.dir)]
    with pytest.raises(SystemExit) as e:
        report.main(args2)
    assert str(e.value).startswith("Stopped: ") and "--replace-month" in str(e.value)
    assert not (tmp_path / "d").exists() or not list((tmp_path / "d").glob("*.docx"))
    # ... and goes through with --replace-month
    report.main(args2 + ["--replace-month"])
    assert history.load(s.dir, CLIENT)["2026-04"]["figures"]["opened"] == 6


# ----------------------------------------------------------------------------------------------------------------
# Small formatting helpers

def test_rate_short():
    assert report.rate_short(rate(0, 0)) == "not provided"
    assert report.rate_short(rate(0, 0, 3)) == "not provided"
    assert report.rate_short(None) == "not provided"
    assert report.rate_short(rate(3, 4)) == "3 of 4"
    assert report.rate_short(rate(0, 9)) == "0 of 9"  # a real 0 of 9, shown plainly
    assert report.rate_short(rate(35, 40)) == "87.5%"
    assert report.rate_short(rate(9, 10)) == "90.0%"  # 10 known is not a small sample
    assert report.rate_short(rate(1, 3000)) == "0.0%"
    assert report.rate_short(rate(1234, 1235)) == "99.9%"


def test_names_in_made_up_tickets_never_reach_the_year_view(tmp_path):
    doc, _ = Setup(tmp_path).build()
    assert any(NAMES[0] in r["short_description"] or NAMES[1] in r["short_description"] for r in hist_rows()[1])
    text = "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
    for n in NAMES:
        assert n not in text


# ----------------------------------------------------------------------------------------------------------------
# Checker review fixes (Step 9)

def test_a_name_in_a_category_is_never_written_to_the_history(tmp_path):
    from servicebrief.leakcheck import LeakFound
    rows = [resolved(CLIENT, "2026-01", category="Mia Muster laptop")]  # a person's name used as a category
    f = figs_for(tmp_path, rows, "2026-01")
    with pytest.raises(LeakFound, match="NOT stored"):
        history.save_month(tmp_path / "h", CLIENT, f, names={"Mia Muster"})
    assert not history.path_for(tmp_path / "h", CLIENT).exists()
    with pytest.raises(LeakFound):  # an e-mail address is caught even without a names list
        history.save_month(tmp_path / "h", CLIENT, figs_for(tmp_path, [resolved(CLIENT, "2026-01", category=
                                                                                 "mail to a.b@example.com")],
                                                              "2026-01", name="g.csv"))
    assert not history.path_for(tmp_path / "h", CLIENT).exists()


def test_a_name_as_team_in_the_hours_is_never_written(tmp_path):
    from servicebrief.leakcheck import LeakFound
    f = figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01")
    with pytest.raises(LeakFound):
        history.save_month(tmp_path / "h", CLIENT, f, hours=hrs(8.0, **{"Ben Beispiel": 8.0}),
                           names={"Ben Beispiel"})
    assert not history.path_for(tmp_path / "h", CLIENT).exists()


def test_fill_writes_nothing_when_a_later_month_has_a_leak(tmp_path):
    from servicebrief.leakcheck import LeakFound
    rows = [resolved(CLIENT, "2026-01"), resolved(CLIENT, "2026-02", category="Mia Muster laptop")]
    with pytest.raises(LeakFound):
        history.fill(tmp_path / "h", write_tickets(tmp_path, rows, "x.csv"), CLIENT, "2026-02",
                     names={"Mia Muster"})
    assert not history.path_for(tmp_path / "h", CLIENT).exists()  # January was not stored either


def test_fill_writes_nothing_when_a_later_month_conflicts(tmp_path):
    path = small_export(tmp_path)
    df, raw = figures.load(path)
    feb = figures.month_figures(df, raw, CLIENT, "2026-02")
    feb["opened"] += 1  # a different February is already stored
    history.save_month(tmp_path / "h", CLIENT, feb)
    before = history.path_for(tmp_path / "h", CLIENT).read_bytes()
    with pytest.raises(history.HistoryConflict):
        history.fill(tmp_path / "h", path, CLIENT, "2026-03")
    assert history.path_for(tmp_path / "h", CLIENT).read_bytes() == before  # January and March not written


@pytest.mark.parametrize("key", ["opened_by_priority", "backlog_end", "sla_source"])
def test_a_damaged_entry_stops_with_a_clear_message(tmp_path, key, capsys):
    f = figs_for(tmp_path, [resolved(CLIENT, "2026-01")], "2026-01")
    history.save_month(tmp_path / "h", CLIENT, f)
    p = history.path_for(tmp_path / "h", CLIENT)
    data = json.loads(p.read_text(encoding="utf-8"))
    del data["months"]["2026-01"]["figures"][key]
    p.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(history.HistoryError, match=f"damaged.*{key}"):
        history.load(tmp_path / "h", CLIENT)
    with pytest.raises(SystemExit) as e:
        history.main(["show", "--client", CLIENT, "--history", str(tmp_path / "h")])
    assert str(e.value).startswith("Stopped:") and key in str(e.value)


def test_build_copies_leak_in_history_leaves_no_report_and_no_history(tmp_path):
    rows = [resolved(CLIENT, "2026-01", category="Mia Muster laptop")]
    path = write_tickets(tmp_path, rows, "t.csv")
    from servicebrief.leakcheck import LeakFound
    with pytest.raises(LeakFound):
        report.build_copies(path, CLIENT, "2026-01", tmp_path / "out" / "r.docx", NAMES, charts=FakeCharts(),
                            history_dir=tmp_path / "h")
    assert not list((tmp_path / "out").glob("*.docx")) if (tmp_path / "out").exists() else True
    assert not history.path_for(tmp_path / "h", CLIENT).exists()


def test_month_stored_before_step14_matches_a_rerun(tmp_path):
    """A month stored before 'where the hours go' existed must not count as different figures on a rerun."""
    h = tmp_path / "hist"
    jan = figs_for(tmp_path, [resolved(CLIENT, "2026-01") for _ in range(4)], "2026-01")
    assert "category_effort" in jan
    old = {k: v for k, v in jan.items() if k != "category_effort"}
    assert history.save_month(h, CLIENT, old) == "saved"
    assert history.save_month(h, CLIENT, jan) == "unchanged"
    assert "category_effort" not in history.load(h, CLIENT)["2026-01"]["figures"]
