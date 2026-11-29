"""Tests for German language support in servicebrief.charts (all made-up data)."""
from __future__ import annotations

from pathlib import Path

import matplotlib.image as mpimg
import pytest

from servicebrief.charts import (
    _fmt_count,
    _fmt_percent,
    _percent_tick,
    _thousands_tick,
    backlog_ageing,
    backlog_trend,
    hours_by_team,
    month_label,
    sla_by_priority,
    sla_trend,
    volume_trend,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

MONTHS = ["2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-10"]
PRIORITIES = ["P1", "P2", "P3", "P4"]
BUCKETS_EN = ["under 1 day", "1-3 days", "3-7 days", "7-30 days", "over 30 days"]
BUCKETS_DE = ["unter 1 Tag", "1-3 Tage", "3-7 Tage", "7-30 Tage", "über 30 Tage"]
TEAMS = ["Service Desk", "Infrastruktur", "Applikationen"]


def _assert_valid_png(result: Path, expected_path: Path) -> bytes:
    assert isinstance(result, Path)
    assert result == expected_path
    assert result.is_file()
    raw = result.read_bytes()
    assert raw.startswith(PNG_SIGNATURE)
    img = mpimg.imread(result)
    height, width = img.shape[:2]
    assert abs(width - 1260) <= 2, f"expected width ~1260, got {width}"
    assert abs(height - 550) <= 2, f"expected height ~550, got {height}"
    return raw


# ----------------------------------------------------------------------------------------------------------------
# Month labels and German number formatters

def test_month_label_german():
    assert month_label("2026-03", lang="de") == "Mär 26"
    all_de = [month_label(f"2026-{m:02d}", lang="de") for m in range(1, 13)]
    assert all_de == [
        "Jan 26", "Feb 26", "Mär 26", "Apr 26", "Mai 26", "Jun 26",
        "Jul 26", "Aug 26", "Sep 26", "Okt 26", "Nov 26", "Dez 26",
    ]
    assert month_label("2026-03", lang="en") == month_label("2026-03") == "Mar 26"


def test_month_label_rejects_unknown_language():
    with pytest.raises(ValueError):
        month_label("2026-03", lang="fr")


def test_german_tick_and_value_formatters():
    assert _fmt_count(1416, "de") == "1.416"
    assert _fmt_count(1416.5, "de") == "1.416,5"
    assert _thousands_tick(1416, 0, "de") == "1.416"
    assert _percent_tick(0.85, 0, "de") == "85 %"
    assert _fmt_percent(0.875, "de") == "87,5 %"

    assert _fmt_count(1416, "en") == "1,416"
    assert _thousands_tick(1416, 0, "en") == "1,416"
    assert _percent_tick(0.85, 0, "en") == "85%"
    assert _fmt_percent(0.875, "en") == "87.5%"


# ----------------------------------------------------------------------------------------------------------------
# All six chart functions: German PNGs valid and distinct; lang="en" byte-identical to default

def _chart_cases():
    return [
        (
            "volume_trend",
            lambda p, **kw: volume_trend(
                MONTHS,
                [1180, 1210, 1305, None, 1240, 1280, 1350, 1416],
                [1150, 1200, 1290, None, 1230, 1270, 1340, 1400],
                p,
                **kw,
            ),
        ),
        (
            "backlog_trend",
            lambda p, **kw: backlog_trend(MONTHS, [84, 94, None, 89, 99, 109, 114, 124], p, **kw),
        ),
        (
            "sla_trend",
            lambda p, **kw: sla_trend(MONTHS, [0.92, 0.91, None, 0.88, 0.94, 0.87, 0.93, 0.95], 0.90, p, **kw),
        ),
        (
            "sla_by_priority",
            lambda p, **kw: sla_by_priority(
                PRIORITIES,
                [0.75, 0.875, 0.932, None],
                [True, False, False, False],
                p,
                targets=[0.95, 0.90, 0.85, None],
                **kw,
            ),
        ),
        (
            "backlog_ageing",
            lambda p, **kw: backlog_ageing(
                BUCKETS_DE if kw.get("lang") == "de" else BUCKETS_EN,
                [18, 25, None, 1416, 10],
                p,
                **kw,
            ),
        ),
        (
            "hours_by_team",
            lambda p, **kw: hours_by_team(
                TEAMS,
                [1416.0, None, 315.0],
                [1400.0, 500.0, None],
                p,
                **kw,
            ),
        ),
    ]


def test_all_six_charts_german_and_english_byte_identical(tmp_path: Path):
    for name, fn in _chart_cases():
        p_default = tmp_path / f"{name}_default.png"
        p_en = tmp_path / f"{name}_en.png"
        p_de1 = tmp_path / f"{name}_de1.png"
        p_de2 = tmp_path / f"{name}_de2.png"

        b_default = _assert_valid_png(fn(p_default), p_default)
        b_en = _assert_valid_png(fn(p_en, lang="en"), p_en)
        b_de1 = _assert_valid_png(fn(p_de1, lang="de"), p_de1)
        b_de2 = _assert_valid_png(fn(p_de2, lang="de"), p_de2)

        assert b_en == b_default, f"{name}: lang='en' must be byte-identical to default"
        assert b_de1 == b_de2, f"{name}: German output must be deterministic"
        assert b_de1 != b_default, f"{name}: German output should differ from English"


def test_unknown_language_raises_before_writing_file(tmp_path: Path):
    out = tmp_path / "never.png"
    with pytest.raises(ValueError):
        volume_trend(MONTHS, [10] * len(MONTHS), [10] * len(MONTHS), out, lang="fr")
    with pytest.raises(ValueError):
        backlog_trend(MONTHS, [10] * len(MONTHS), out, lang="fr")
    with pytest.raises(ValueError):
        sla_trend(MONTHS, [0.9] * len(MONTHS), 0.9, out, lang="fr")
    with pytest.raises(ValueError):
        sla_by_priority(PRIORITIES, [0.9] * 4, [False] * 4, out, lang="fr")
    with pytest.raises(ValueError):
        backlog_ageing(BUCKETS_EN, [5] * 5, out, lang="fr")
    with pytest.raises(ValueError):
        hours_by_team(TEAMS, [100.0] * 3, [100.0] * 3, out, lang="fr")
    assert not out.exists()
