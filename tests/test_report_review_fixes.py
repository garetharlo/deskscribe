"""Tests for the 6 small faults the Day 5 checker review found in servicebrief/report.py. Made-up data only."""
import pytest

from servicebrief import report, sla_settings
from servicebrief.figures import AGEING_BUCKETS, PRIORITIES


def rate(num, den):
    return {"num": num, "den": den, "blank": 0}


def cur(**kw):
    """A month's figures with nothing worth a risk bullet; override what a test needs."""
    c = {"sla_resolution": rate(95, 100), "sla_response": rate(95, 100), "fcr": rate(50, 100),
         "reopened": rate(2, 100), "reassigned": rate(10, 100), "resolution_hours": {"median": 5.0},
         "backlog_start": 10, "backlog_end": 10, "backlog_ageing": {b[0]: 0 for b in AGEING_BUCKETS},
         "sla_resolution_by_priority": {p: rate(20, 25) for p in PRIORITIES},
         "sla_response_by_priority": {p: rate(20, 25) for p in PRIORITIES}}
    c.update(kw)
    return c


HOURS = {"booked_hours": 100.0, "overtime_hours": 1.0, "planned_hours": 100.0, "by_team": {"A": {}}}


def settings(overall_resolution=0.9):
    """SLA settings with only the overall resolution target set (what the old single sla_target was)."""
    rule = {"respond_within_hours": 1, "resolve_within_hours": 8, "clock": "24x7", "response_target": "none",
            "resolution_target": "none"}
    return sla_settings.parse_settings({
        "client": "X", "business_hours": {"days": ["Mon"], "start": "08:00", "end": "17:00"},
        "overall": {"resolution_target": overall_resolution, "response_target": "none"},
        "priority": {p: dict(rule) for p in PRIORITIES}, "holidays": {}}, "X")


def points(c, first_month=False):
    return report.risk_points(c, settings(), HOURS, True, first_month=first_month)


def test_quiet_month_baseline():
    assert points(cur()) == []


# 1. 89.95% against 90%: the text must not say "90.0%, below 90.0%"
def test_sla_just_under_target_shows_two_decimals():
    p = points(cur(sla_resolution=rate(1799, 2000)))
    assert p == ["Resolution SLA met is 89.95%, below the target of 90.0%."]


def test_sla_clearly_under_target_keeps_one_decimal():
    assert points(cur(sla_resolution=rate(1600, 2000))) == ["Resolution SLA met is 80.0%, below the target of 90.0%."]


# 2. Backlog growth is not checked in the client's first data month
def test_backlog_growth_skipped_in_first_month():
    assert points(cur(backlog_start=0, backlog_end=2), first_month=True) == []


def test_backlog_growth_still_fires_later():
    p = points(cur(backlog_start=0, backlog_end=2))
    assert p == ["Open tickets grew from 0 to 2, more than 10% up on month start."]


# 3. Small samples are named as such in the bullets
def test_small_sample_reassigned_bullet_says_small():
    p = points(cur(reassigned=rate(1, 1)))
    assert p == ["100.0% (1 of 1, small sample) of resolved tickets were reassigned (40% or more)."]


def test_small_sample_sla_bullet_says_small():
    p = points(cur(sla_resolution=rate(2, 4)))
    assert p == ["Resolution SLA met is 50.0% (2 of 4, small sample), below the target of 90.0%."]


# 4. A month not written as YYYY-MM stops at once
@pytest.mark.parametrize("bad", ["2026-8", "2026-13", "26-08", "2026/08", "2026-00"])
def test_bad_month_stops_early(tmp_path, bad):
    with pytest.raises(ValueError, match="month must be YYYY-MM"):
        report.build_report(tmp_path / "missing.csv", "X", bad, tmp_path / "r.docx", charts=object())


# 5. A target of 0 is refused (now in the SLA settings file), and the rules doc says so
def test_zero_target_refused_and_documented(tmp_path):
    with pytest.raises(ValueError, match="between 0 and 1"):
        settings(overall_resolution=0)
    from pathlib import Path
    doc = (Path(report.__file__).parents[1] / "docs" / "report-rules.md").read_text(encoding="utf-8")
    assert "target not above 0" in doc


# 6. The command line prints one line, not a traceback
def test_cli_prints_stopped_line(tmp_path, capsys):
    (tmp_path / "names.txt").write_text("Zora Quellmatt\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        report.main(["--tickets", str(tmp_path / "x.csv"), "--client", "X", "--month", "2026-8",
                     "--out", str(tmp_path / "r.docx"), "--names", str(tmp_path / "names.txt")])
    assert str(e.value).startswith("Stopped: month must be YYYY-MM")
