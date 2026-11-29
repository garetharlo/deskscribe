"""Tests for the Word report. All data is made up; expected values are worked out by hand in the comments.
The charts are a fake object (it writes a tiny PNG and records its arguments), so these tests do not need
servicebrief/charts.py."""
from __future__ import annotations

import csv
import sys
from datetime import datetime

import pytest
from docx import Document
from docx.shared import Cm
from PIL import Image

from servicebrief import figures, report
from servicebrief.readers.hours import HOURS_COLUMNS
from servicebrief.ticket_format import COLUMNS, check_file

NAMES = ["Mia Muster", "Ben Beispiel"]  # made-up people: must never appear in a report


# ----------------------------------------------------------------------------------------------------------------
# Fake charts

class FakeCharts:
    def __init__(self):
        self.calls: dict[str, tuple] = {}

    def _make(self, name, args):
        *data, out_path = args
        self.calls[name] = tuple(data)
        Image.new("RGB", (4, 4), "white").save(out_path, "PNG")
        return out_path

    def volume_trend(self, *a, lang="en"):
        self.lang = lang
        return self._make("volume_trend", a)

    def backlog_trend(self, *a, lang="en"):
        self.lang = lang
        return self._make("backlog_trend", a)

    def sla_trend(self, *a, lang="en"):
        self.lang = lang
        return self._make("sla_trend", a)

    def sla_by_priority(self, *a, targets=None, lang="en"):
        self.lang = lang  # the report language (Step 13); colours are not taken here on purpose
        self.calls["sla_by_priority_targets"] = targets
        return self._make("sla_by_priority", a)

    def backlog_ageing(self, *a, lang="en"):
        self.lang = lang
        return self._make("backlog_ageing", a)

    def hours_by_team(self, *a, lang="en"):
        self.lang = lang
        return self._make("hours_by_team", a)

    def effort_pareto(self, *a, lang="en"):
        self.lang = lang
        return self._make("effort_pareto", a)

    def reassignment_cost(self, *a, lang="en"):
        self.lang = lang
        return self._make("reassignment_cost", a)


# ----------------------------------------------------------------------------------------------------------------
# Ticket and hours inputs

_n = {"n": 0}


def row(**kw) -> dict:
    _n["n"] += 1
    r = {c: "" for c in COLUMNS}
    r.update({"ticket_id": f"T{_n['n']:05d}", "client": "Acme", "type": "incident", "priority": "P3",
              "short_description": NAMES[_n["n"] % 2] + " cannot log in"})
    r.update(kw)
    if not r["status"]:
        r["status"] = "resolved" if r["resolved_at"] else "open"
    return r


def write_tickets(tmp_path, rows, name="tickets.csv"):
    path = tmp_path / name
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    assert check_file(path) == []
    return path


def sla_file(tmp_path, client="Acme", overall_resolution=0.9, overall_response="none", per_priority=None,
             name=None, holidays="2026 = []"):
    """An SLA settings file. By default only the overall resolution target is set (the old single --sla-target):
    every per-priority target is "none". per_priority: {"P1": (response_target, resolution_target), ...}."""
    per_priority = per_priority or {}

    def t(v):
        return '"none"' if v in (None, "none") else repr(v)

    text = [f'client = "{client}"', "[business_hours]", 'days = ["Mon", "Tue", "Wed", "Thu", "Fri"]',
            'start = "08:00"', 'end = "18:00"', "[overall]", f"resolution_target = {t(overall_resolution)}",
            f"response_target = {t(overall_response)}"]
    for p, (resp_h, res_h) in {"P1": (0.25, 4), "P2": (0.5, 8), "P3": (4, 72), "P4": (8, 120)}.items():
        resp_t, res_t = per_priority.get(p, ("none", "none"))
        text += [f"[priority.{p}]", f"respond_within_hours = {resp_h}", f"resolve_within_hours = {res_h}",
                 'clock = "24x7"', f"response_target = {t(resp_t)}", f"resolution_target = {t(res_t)}"]
    text += ["[holidays]", holidays]
    path = tmp_path / (name or f"sla_{client}_{overall_resolution}_{len(list(tmp_path.iterdir()))}.toml")
    path.write_text("\n".join(text) + "\n", encoding="utf-8")
    return path


def write_hours(tmp_path, rows, name="hours.csv"):
    path = tmp_path / name
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HOURS_COLUMNS)
        w.writerows(rows)
    return path


def resolved(client, month, priority="P3", sla_res="true", reassign="0", **kw):
    """One ticket opened 10:00 and resolved 12:00 on the 10th of `month` (2.0 hours), all flags known."""
    base = dict(client=client, priority=priority, channel="email", opened_at=f"{month}-10 10:00:00",
                resolved_at=f"{month}-10 12:00:00", sla_response_met="true", sla_resolution_met=sla_res,
                first_contact_resolution="true", reassignment_count=reassign, reopen_count="0")
    base.update(kw)
    return row(**base)


def calm(month, client="Calm", per_priority=10):
    """40 quiet tickets in a month: 10 per priority, every SLA met, no reassignment, nothing open."""
    return [resolved(client, month, priority=p) for p in ("P1", "P2", "P3", "P4") for _ in range(per_priority)]


def plain_hours(overtime=6.0, client="Calm", plan=True, timesheets=True):
    """Alpha + Beta in March 2026. Booked 90 + 30 = 120; overtime `overtime` + 0; planned 80 + 40 = 120."""
    rows = []
    if plan:
        rows += [(client, "Alpha", "2026-03-02", "planned_hours", 80, "shift_plan"),
                 (client, "Alpha", "2026-03-02", "vacation_days", 1, "shift_plan"),
                 (client, "Alpha", "2026-03-02", "sick_days", 0, "shift_plan"),
                 (client, "Beta", "2026-03-02", "planned_hours", 40, "shift_plan")]
    if timesheets:
        rows += [(client, "Alpha", "2026-03-02", "booked_hours", 90, "timesheets"),
                 (client, "Alpha", "2026-03-02", "overtime_hours", overtime, "timesheets"),
                 (client, "Beta", "2026-03-02", "booked_hours", 30, "timesheets"),
                 (client, "Beta", "2026-03-02", "overtime_hours", 0, "timesheets")]
    return rows


def acme_rows():
    """Acme, report month 2026-03.
    Jan: 1 ticket (opened and resolved 5 Jan, SLA met)            -> the client's first month is January.
    Feb: 10 resolved, 2 h each, SLA resolution 8 of 10 met, response 10 of 10, no reassignment.
    Mar: 10 resolved, 4 h each: 2 P1 (SLA met) + 8 P3 (7 met, 1 not) -> 9 of 10 = 90.0%; response flags blank;
         channel email 4 + portal 6; 4 reassigned (40.0%); plus 1 ticket opened 20 Mar still open (11.7 days old).
    """
    rows = [row(opened_at="2026-01-05 08:00:00", resolved_at="2026-01-05 09:00:00", sla_resolution_met="true")]
    for i in range(10):
        rows.append(row(opened_at="2026-02-10 08:00:00", resolved_at="2026-02-10 10:00:00", channel="portal",
                        sla_resolution_met="true" if i < 8 else "false", sla_response_met="true",
                        reassignment_count="0", reopen_count="0"))
    for i in range(10):
        rows.append(row(priority="P1" if i < 2 else "P3", opened_at="2026-03-10 08:00:00",
                        resolved_at="2026-03-10 12:00:00", channel="email" if i < 4 else "portal",
                        sla_resolution_met="false" if i == 9 else "true",
                        reassignment_count="1" if i < 4 else "0", reopen_count="0"))
    rows.append(row(opened_at="2026-03-20 08:00:00", channel="portal"))
    return rows


# ----------------------------------------------------------------------------------------------------------------
# Reading a document back

def doc_text(doc) -> str:
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        parts += [c.text for r in t.rows for c in r.cells]
    parts += [p.text for p in doc.sections[0].footer.paragraphs]
    cp = doc.core_properties
    parts += [cp.author, cp.title]
    return "\n".join(parts)


def table_rows(table) -> dict[str, list[str]]:
    return {r.cells[0].text: [c.text for c in r.cells[1:]] for r in table.rows[1:]}


def build(tmp_path, rows, client="Acme", month="2026-03", hours=None, name="r.docx", **kw):
    charts = FakeCharts()
    path = report.build_report(write_tickets(tmp_path, rows, f"t_{name}.csv"), client, month, tmp_path / name,
                               hours_csv=hours, charts=charts, **kw)
    return Document(str(path)), charts


def bullets(doc) -> list[str]:
    return [p.text for p in doc.paragraphs if p.style.name == "List Bullet"]


# ----------------------------------------------------------------------------------------------------------------
# Summary table

def test_summary_values_match_the_engine_for_both_months(tmp_path):
    rows = acme_rows()
    doc, _ = build(tmp_path, rows)
    df, raw = figures.load(write_tickets(tmp_path, rows, "check.csv"))
    cur, prev = figures.month_figures(df, raw, "Acme", "2026-03"), figures.month_figures(df, raw, "Acme", "2026-02")
    s = table_rows(doc.tables[0])
    assert s["Opened"][:2] == [f"{cur['opened']:,}", f"{prev['opened']:,}"] == ["11", "10"]
    assert s["Resolved"][:2] == ["10", "10"]
    assert s["Open at month end"][:2] == [str(cur["backlog_end"]), str(prev["backlog_end"])] == ["1", "0"]
    assert s["Resolution SLA met"][:2] == [figures.describe_rate(cur["sla_resolution"]),
                                           figures.describe_rate(prev["sla_resolution"])]
    # by hand: 9 of 10 = 90.0% (March), 8 of 10 = 80.0% (February)
    assert s["Resolution SLA met"][:2] == ["90.0% (9 of 10)", "80.0% (8 of 10)"]
    assert s["Median resolution time (hours)"][:2] == ["4.0", "2.0"]
    assert s["Reassigned"][:2] == ["40.0% (4 of 10)", "0.0% (0 of 10)"]
    assert s["Reopened"][:2] == ["0.0% (0 of 10)", "0.0% (0 of 10)"]


def test_change_column_counts_points_and_dash(tmp_path):
    doc, _ = build(tmp_path, acme_rows())
    s = table_rows(doc.tables[0])
    assert s["Opened"][2] == "+1"  # 11 - 10
    assert s["Resolved"][2] == "0"  # 10 - 10
    assert s["Open at month end"][2] == "+1"  # 1 - 0
    assert s["Resolution SLA met"][2] == "+10.0 pts"  # 90.0 - 80.0
    assert s["Reassigned"][2] == "+40.0 pts"
    assert s["Reopened"][2] == "0.0 pts"
    assert s["Median resolution time (hours)"][2] == "+2.0"
    assert s["Response SLA met"][2] == "-"  # March response flags are all blank: unknown
    assert s["First contact resolution"][2] == "-"
    assert report.change_count(7, 10) == "-3"


def test_change_is_dash_for_a_small_sample(tmp_path):
    # January has 1 ticket (small); February 10: February's change against January must be "-".
    doc, _ = build(tmp_path, acme_rows(), month="2026-02")
    s = table_rows(doc.tables[0])
    assert s["Resolution SLA met"][:2] == ["80.0% (8 of 10)", "1 of 1 (small sample)"]
    assert s["Resolution SLA met"][2] == "-"
    assert s["Opened"][2] == "+9"  # 10 - 1


def test_first_month_has_no_last_month(tmp_path):
    doc, charts = build(tmp_path, acme_rows(), month="2026-01")
    s = table_rows(doc.tables[0])
    assert s["Opened"] == ["1", "-", "-"]
    assert charts.calls["volume_trend"][0] == ["2026-01"]


def test_unknown_rate_and_missing_hours_say_not_provided(tmp_path):
    doc, _ = build(tmp_path, acme_rows())
    s = table_rows(doc.tables[0])
    assert s["Response SLA met"][0] == "not provided"
    assert s["First contact resolution"][0] == "not provided"
    for key in ("Response SLA met", "First contact resolution"):
        assert s[key][0] not in ("0", "0.0%", "0.0% (0 of 0)")
    text = doc_text(doc)
    assert "Hours not provided for this month." in text
    assert "0 of 0" not in text
    # in the SLA by priority table P2 and P4 had no tickets at all: not provided, not 0
    by_prio = table_rows(doc.tables[4])
    assert by_prio["P2"] == ["not provided", "not provided"]


# ----------------------------------------------------------------------------------------------------------------
# Trend months and the values passed to the charts

def test_trend_months_start_at_the_first_month_and_cap_at_13():
    assert report.trend_months("2026-03", "2026-01") == ["2026-01", "2026-02", "2026-03"]
    assert report.trend_months("2026-03", "2026-03") == ["2026-03"]
    long = report.trend_months("2026-12", "2024-01")
    assert len(long) == 13 and long[0] == "2025-12" and long[-1] == "2026-12"


def test_values_passed_to_the_charts_equal_the_engine(tmp_path):
    _, charts = build(tmp_path, acme_rows(), sla_settings=sla_file(tmp_path))
    c = charts.calls
    # opened 1 / 10 / 11, resolved 1 / 10 / 10 (Jan, Feb, Mar)
    assert c["volume_trend"] == (["2026-01", "2026-02", "2026-03"], [1, 10, 11], [1, 10, 10])
    assert c["backlog_trend"] == (["2026-01", "2026-02", "2026-03"], [0, 0, 1])
    # resolution SLA 1 of 1, 8 of 10, 9 of 10
    assert c["sla_trend"] == (["2026-01", "2026-02", "2026-03"], [1.0, 0.8, 0.9], 0.9)
    # March: P1 2 of 2 (small), P2 none (None), P3 7 of 8 = 0.875 (small, under 10), P4 none (None)
    assert c["sla_by_priority"] == (["P1", "P2", "P3", "P4"], [1.0, None, 0.875, None], [True, False, True, False])
    # the open ticket (opened 20 Mar 08:00) is 11.7 days old at month end: bucket "7-30 days"
    names = [b[0] for b in figures.AGEING_BUCKETS]
    assert c["backlog_ageing"] == (names, [0, 0, 0, 1, 0])
    assert "hours_by_team" not in c


def test_no_target_passes_none_to_sla_trend(tmp_path):
    _, charts = build(tmp_path, acme_rows())
    assert charts.calls["sla_trend"][2] is None


def test_unknown_sla_months_stay_none_in_the_trend(tmp_path):
    rows = [resolved("Acme", "2026-01", sla_res=""), resolved("Acme", "2026-02")]
    _, charts = build(tmp_path, rows, month="2026-02")
    assert charts.calls["sla_trend"][1] == [None, 1.0]  # January's only ticket had no SLA flag: None, not 0


def test_hours_values_and_table(tmp_path):
    doc, charts = build(tmp_path, calm("2026-03"), client="Calm", hours=write_hours(tmp_path, plain_hours()))
    assert charts.calls["hours_by_team"] == (["Alpha", "Beta"], [90.0, 30.0], [80.0, 40.0])
    h = table_rows(doc.tables[-1])
    assert h["Alpha"] == ["90.00", "6.00", "80.00", "1", "0", "0"]
    assert h["Beta"] == ["30.00", "0.00", "40.00", "0", "0", "0"]
    assert h["Total"] == ["120.00", "6.00", "120.00", "1", "0", "0"]


def test_missing_plan_is_not_provided_never_zero(tmp_path):
    doc, charts = build(tmp_path, calm("2026-03"), client="Calm",
                        hours=write_hours(tmp_path, plain_hours(plan=False)))
    assert charts.calls["hours_by_team"][2] == [None, None]
    h = table_rows(doc.tables[-1])
    assert h["Total"] == ["120.00", "6.00", "not provided", "not provided", "not provided", "not provided"]
    assert "Planned hours are not provided for this month." in bullets(doc)


def test_hours_file_without_this_client_says_not_provided(tmp_path):
    doc, charts = build(tmp_path, calm("2026-03"), client="Calm",
                        hours=write_hours(tmp_path, plain_hours(client="Other")))
    assert "Hours not provided for this month." in doc_text(doc)
    assert "hours_by_team" not in charts.calls


# ----------------------------------------------------------------------------------------------------------------
# Risk rules

def quiet(tmp_path, extra=None, hours_overtime=6.0, **kw):
    rows = calm("2026-02") + calm("2026-03") + (extra or [])
    return build(tmp_path, rows, client="Calm",
                 hours=write_hours(tmp_path, plain_hours(overtime=hours_overtime)), **kw)


def test_quiet_month_has_no_points(tmp_path):
    doc, _ = quiet(tmp_path, sla_settings=sla_file(tmp_path, client="Calm"))
    assert bullets(doc) == []
    assert "No points from the standard checks." in doc_text(doc)


def test_rule_resolution_sla_below_target(tmp_path):
    rows = calm("2026-03")
    rows[20] = resolved("Calm", "2026-03", sla_res="false")  # 39 of 40 = 97.5%
    rows = calm("2026-02") + rows
    hours = write_hours(tmp_path, plain_hours())
    doc, _ = build(tmp_path, rows, client="Calm", hours=hours, sla_settings=sla_file(tmp_path, "Calm", 0.99))
    assert any("Resolution SLA met is 97.5%, below the target of 99.0%" in b for b in bullets(doc))
    doc, _ = build(tmp_path, rows, client="Calm", hours=hours, sla_settings=sla_file(tmp_path, "Calm", 0.95),
                   name="b.docx")
    assert not any("Resolution SLA" in b for b in bullets(doc))
    doc, _ = build(tmp_path, rows, client="Calm", hours=hours, name="c.docx")  # no settings: rule off, and said
    assert not any("Resolution SLA" in b for b in bullets(doc))
    assert "No SLA settings were given for this client, so SLA targets were not checked." in bullets(doc)


def test_rule_backlog_growth_over_ten_percent(tmp_path):
    def open_rows(month_day, n):
        return [row(client="Calm", opened_at=f"{month_day} 08:00:00") for _ in range(n)]
    # 10 open at the start of March (opened 5 Feb, 54+ days old at month end: also hits the ageing rule)
    base = calm("2026-02") + calm("2026-03") + open_rows("2026-02-05", 10)
    hours = write_hours(tmp_path, plain_hours())
    # +1 in March: 11 against 10 is exactly 10%, not more than 10%
    doc, _ = build(tmp_path, base + open_rows("2026-03-25", 1), client="Calm", hours=hours)
    assert not any("more than 10% up" in b for b in bullets(doc))
    # +2: 12 against 10
    doc, _ = build(tmp_path, base + open_rows("2026-03-25", 2), client="Calm", hours=hours, name="b.docx")
    assert any("grew from 10 to 12" in b for b in bullets(doc))


def test_rule_oldest_ageing_bucket(tmp_path):
    # one ticket still open from 1 Feb: 58 days old at the end of March -> "over 30 days"
    doc, _ = quiet(tmp_path, extra=[row(client="Calm", opened_at="2026-02-01 08:00:00")])
    assert any("1 open ticket(s) are in the oldest age bucket (over 30 days)" in b for b in bullets(doc))
    assert not any("more than 10% up" in b for b in bullets(doc))  # 1 at start, 1 at end


def test_rule_reassigned_share_40_percent(tmp_path):
    hours = write_hours(tmp_path, plain_hours())

    def with_reassigned(n):
        rows = calm("2026-03")
        for i in range(n):
            rows[i]["reassignment_count"] = "1"
        return calm("2026-02") + rows

    doc, _ = build(tmp_path, with_reassigned(16), client="Calm", hours=hours)  # 16 of 40 = 40.0%
    assert any("40.0% of resolved tickets were reassigned" in b for b in bullets(doc))
    doc, _ = build(tmp_path, with_reassigned(15), client="Calm", hours=hours, name="b.docx")  # 37.5%
    assert not any("reassigned" in b for b in bullets(doc))


def test_rule_overtime_over_five_percent(tmp_path):
    doc, _ = quiet(tmp_path, hours_overtime=6.0)  # 6 of 120 = exactly 5%: not above
    assert not any("Overtime" in b for b in bullets(doc))
    doc, _ = quiet(tmp_path, hours_overtime=7.0, name="b.docx")  # 7 of 120 = 5.8%
    assert any("Overtime is 7.0 of 120.0 booked hours" in b for b in bullets(doc))


def test_rule_not_provided(tmp_path):
    rows = calm("2026-02") + calm("2026-03")
    doc, _ = build(tmp_path, rows, client="Calm")  # no hours file
    assert "Hours were not provided for this month." in bullets(doc)
    # response flags unknown for every March ticket
    rows = calm("2026-02") + [resolved("Calm", "2026-03", priority=p, sla_response_met="")
                              for p in ("P1", "P2", "P3", "P4") for _ in range(10)]
    doc, _ = build(tmp_path, rows, client="Calm", hours=write_hours(tmp_path, plain_hours()), name="b.docx")
    assert "Not provided in the summary: Response SLA met." in bullets(doc)


def test_rule_small_sample_in_sla_by_priority(tmp_path):
    rows = calm("2026-02") + calm("2026-03", per_priority=10)
    rows = [r for r in rows if not (r["priority"] == "P1" and r["opened_at"].startswith("2026-03"))]
    rows += [resolved("Calm", "2026-03", priority="P1") for _ in range(5)]
    doc, charts = build(tmp_path, rows, client="Calm", hours=write_hours(tmp_path, plain_hours()))
    assert "Small samples in the SLA by priority table: P1." in bullets(doc)
    assert charts.calls["sla_by_priority"][2] == [True, False, False, False]


# ----------------------------------------------------------------------------------------------------------------
# Layout, people, errors, command line

def test_layout_properties_and_footer(tmp_path):
    doc, charts = build(tmp_path, acme_rows(), sla_settings=sla_file(tmp_path))
    sec = doc.sections[0]
    assert abs(sec.page_width - Cm(21.0)) < 1000 and abs(sec.page_height - Cm(29.7)) < 1000  # stored in twips
    assert abs(sec.left_margin - Cm(2)) < 1000 and abs(sec.top_margin - Cm(2)) < 1000
    assert sec.footer.paragraphs[0].text == "INTERNAL - DeskScribe draft - Acme - 2026-03"
    cp = doc.core_properties
    assert cp.author == "DeskScribe" and cp.title == "Monthly service review Acme 2026-03"
    assert cp.created.replace(tzinfo=None) == cp.modified.replace(tzinfo=None) == datetime(2026, 4, 1)  # stored as UTC
    assert len(doc.inline_shapes) == 7 and all(s.width == Cm(16) for s in doc.inline_shapes)
    paras = [(p.style.name, p.text) for p in doc.paragraphs]
    assert paras[0] == ("Title", "Monthly service review")
    assert paras[1][1] == "Acme" and paras[2][1] == "March 2026"
    assert paras[3][1] == "INTERNAL - not for the client. Includes hours and points to watch."
    assert paras[4][1] == ("Draft. Figures checked two ways; commentary written from fixed rules, every number in "
                           "it checked against the figures.")
    headings = [t for s, t in paras if s == "Heading 1"]
    assert headings == ["Summary", "From the service manager", "Volumes", "Service levels", "Backlog",
                        "Where the hours go", "Year view", "Hours", "Risks and points to watch",
                        "How the commentary was written"]
    assert "No service manager's notes were given for this month." in [t for _, t in paras]
    captions = [t for s, t in paras if s == "Caption"]
    assert [c.split(":")[0] for c in captions if c.startswith("Figure")] == [f"Figure {i}" for i in range(1, 8)]
    # 12 tables: the 5 of Day 5, the SLA targets table (shown because an SLA settings file is given), the year view
    # and Step 14's five (by category, quick and long, reassignment, automation candidates, if automated)
    assert [c.split(":")[0] for c in captions if c.startswith("Table")] == [f"Table {i}" for i in range(1, 13)]
    # one commentary box per section (Step 10: the rule sentences, or the empty box where a section has none;
    # Step 14's "Where the hours go" always has the empty box)
    assert sum(1 for s, t in paras if t.startswith("Commentary: ")) == 7
    assert "Open at month start 0, at month end 1 (change +1)." in [t for s, t in paras]
    assert all(t.style.name == "Light Grid Accent 1" for t in doc.tables)


def test_same_input_gives_same_text(tmp_path):
    a, _ = build(tmp_path, acme_rows(), name="a.docx")
    b, _ = build(tmp_path, acme_rows(), name="b.docx")
    assert doc_text(a) == doc_text(b)
    assert a.core_properties.created == b.core_properties.created


def test_no_person_name_in_the_document(tmp_path):
    rows = acme_rows()
    assert any(NAMES[0] in r["short_description"] for r in rows)  # the names really are in the input
    doc, _ = build(tmp_path, rows, hours=write_hours(tmp_path, plain_hours(client="Acme")))
    text = doc_text(doc)
    for name in NAMES:
        assert name not in text
        assert name.split()[0] not in text


def test_unknown_client_and_empty_month_stop_with_value_error(tmp_path):
    path = write_tickets(tmp_path, acme_rows())
    with pytest.raises(ValueError, match="Nobody"):
        report.build_report(path, "Nobody", "2026-03", tmp_path / "x.docx", charts=FakeCharts())
    with pytest.raises(ValueError, match="2026-07"):
        report.build_report(path, "Acme", "2026-07", tmp_path / "x.docx", charts=FakeCharts())
    with pytest.raises(ValueError, match="2025-12"):  # before the data starts
        report.build_report(path, "Acme", "2025-12", tmp_path / "x.docx", charts=FakeCharts())
    with pytest.raises(ValueError):
        report.build_report(path, "Acme", "2026-03", tmp_path / "x.docx", charts=FakeCharts(),
                            sla_settings=sla_file(tmp_path, overall_resolution=90))
    assert not (tmp_path / "x.docx").exists()


def test_month_with_only_resolved_tickets_is_fine(tmp_path):
    rows = [row(opened_at="2026-03-20 08:00:00", resolved_at="2026-04-05 08:00:00")]
    doc, _ = build(tmp_path, rows, month="2026-04")
    assert table_rows(doc.tables[0])["Opened"][0] == "0"
    assert table_rows(doc.tables[0])["Resolved"][0] == "1"


def test_charts_go_to_work_dir(tmp_path):
    charts = FakeCharts()
    report.build_report(write_tickets(tmp_path, acme_rows()), "Acme", "2026-03", tmp_path / "o" / "r.docx",
                        charts=charts, work_dir=tmp_path / "pics")
    assert (tmp_path / "pics" / "volume_trend.png").exists()
    # default folder: next to the output, named <stem>_charts
    report.build_report(write_tickets(tmp_path, acme_rows()), "Acme", "2026-03", tmp_path / "o" / "r.docx",
                        charts=charts)
    assert (tmp_path / "o" / "r_charts" / "sla_trend.png").exists()


def test_month_in_words():
    assert report.month_in_words("2026-10") == "October 2026"
    assert report.month_in_words("2026-01") == "January 2026"


def test_command_line_writes_a_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "servicebrief.charts", FakeCharts())
    tickets = write_tickets(tmp_path, acme_rows())
    out = tmp_path / "out" / "x.docx"
    names = tmp_path / "names.txt"
    names.write_text("# made-up\nZora Quellmatt\n", encoding="utf-8")
    report.main(["--tickets", str(tickets), "--client", "Acme", "--month", "2026-03", "--out", str(out),
                 "--hours", str(write_hours(tmp_path, plain_hours(client="Acme"))), "--sla-settings", str(sla_file(tmp_path)),
                 "--names", str(names)])
    client, internal = out.with_name("x_client.docx"), out.with_name("x_internal.docx")
    assert capsys.readouterr().out.split() == [str(client), str(internal)]
    doc = Document(str(internal))
    assert doc.core_properties.title == "Monthly service review Acme 2026-03"
    assert len(doc.inline_shapes) == 8
    assert len(Document(str(client)).inline_shapes) == 7  # no hours chart in the client copy
