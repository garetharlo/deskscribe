"""Tests for servicebrief.charts (all made-up data)."""
from __future__ import annotations

from pathlib import Path

import matplotlib.image as mpimg
import pytest

from servicebrief.charts import (
    PALETTE,
    backlog_ageing,
    backlog_trend,
    hours_by_team,
    month_label,
    sla_by_priority,
    sla_trend,
    volume_trend,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

MONTHS_13 = [
    "2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04",
    "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11",
]
PRIORITIES = ["P1", "P2", "P3", "P4"]
BUCKETS = ["under 1 day", "1-3 days", "3-7 days", "7-30 days", "over 30 days"]
TEAMS = ["Service Desk", "Infrastructure", "Applications"]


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
# Palette and month helper

def test_palette_has_six_colours():
    expected = {"#0072B2", "#E69F00", "#999999", "#000000", "#D55E00", "#009E73"}
    assert len(PALETTE) == 6
    assert {c.upper() for c in PALETTE.values()} == expected


def test_month_label_turns_yyyy_mm_into_short_english_label():
    assert month_label("2025-11") == "Nov 25"
    assert month_label("2025-12") == "Dec 25"
    assert month_label("2026-01") == "Jan 26"
    all_months = [month_label(f"2026-{m:02d}") for m in range(1, 13)]
    assert all_months == [
        "Jan 26", "Feb 26", "Mar 26", "Apr 26", "May 26", "Jun 26",
        "Jul 26", "Aug 26", "Sep 26", "Oct 26", "Nov 26", "Dec 26",
    ]


@pytest.mark.parametrize(
    "bad_month",
    ["", "2025-00", "2025-13", "2025-1", "25-11", "2025/11", "2025-11-01", "Nov 25", "2025-11\n", 202511],
)
def test_month_label_rejects_invalid_format(bad_month):
    with pytest.raises(ValueError):
        month_label(bad_month)  # type: ignore[arg-type]


# ----------------------------------------------------------------------------------------------------------------
# Valid PNG output and determinism for each chart

def test_volume_trend_valid_and_deterministic(tmp_path: Path):
    opened = [1180, 1210, 1305, 1190, 1240, 1280, 1150, 1175, 1220, 1260, 1295, 1310, 1275]
    resolved = [1150, 1200, 1290, 1210, 1230, 1270, 1160, 1180, 1215, 1255, 1285, 1305, 1270]
    p1 = tmp_path / "vol1.png"
    p2 = tmp_path / "vol2.png"
    out1 = volume_trend(MONTHS_13, opened, resolved, str(p1))
    out2 = volume_trend(MONTHS_13, opened, resolved, p2)
    b1 = _assert_valid_png(out1, p1)
    b2 = _assert_valid_png(out2, p2)
    assert b1 == b2


def test_backlog_trend_valid_and_deterministic(tmp_path: Path):
    backlog = [84, 94, 109, 89, 99, 109, 99, 94, 99, 104, 114, 119, 124]
    p1 = tmp_path / "backlog1.png"
    p2 = tmp_path / "backlog2.png"
    b1 = _assert_valid_png(backlog_trend(MONTHS_13, backlog, p1), p1)
    b2 = _assert_valid_png(backlog_trend(MONTHS_13, backlog, p2), p2)
    assert b1 == b2


def test_sla_trend_valid_and_deterministic_with_and_without_target(tmp_path: Path):
    sla = [0.92, 0.91, 0.88, 0.90, 0.94, 0.87, 0.93, 0.95, 0.91, 0.89, 0.92, 0.94, 0.93]
    p1 = tmp_path / "sla_t1.png"
    p2 = tmp_path / "sla_t2.png"
    p_no_target = tmp_path / "sla_none.png"
    b1 = _assert_valid_png(sla_trend(MONTHS_13, sla, 0.90, p1), p1)
    b2 = _assert_valid_png(sla_trend(MONTHS_13, sla, 0.90, p2), p2)
    b_no = _assert_valid_png(sla_trend(MONTHS_13, sla, None, p_no_target), p_no_target)
    assert b1 == b2
    assert b1 != b_no


def test_sla_by_priority_valid_and_deterministic(tmp_path: Path):
    rates = [0.75, 0.875, 0.932, 1.0]
    small = [True, False, False, False]
    p1 = tmp_path / "prio1.png"
    p2 = tmp_path / "prio2.png"
    b1 = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p1), p1)
    b2 = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p2), p2)
    assert b1 == b2


def test_backlog_ageing_valid_and_deterministic(tmp_path: Path):
    counts = [18, 25, 31, 40, 10]
    p1 = tmp_path / "age1.png"
    p2 = tmp_path / "age2.png"
    p_zero_oldest = tmp_path / "age_zero.png"
    b1 = _assert_valid_png(backlog_ageing(BUCKETS, counts, p1), p1)
    b2 = _assert_valid_png(backlog_ageing(BUCKETS, counts, p2), p2)
    b_zero = _assert_valid_png(backlog_ageing(BUCKETS, [18, 25, 31, 40, 0], p_zero_oldest), p_zero_oldest)
    assert b1 == b2
    assert b1 != b_zero


def test_hours_by_team_valid_and_deterministic(tmp_path: Path):
    booked = [642.5, 480.0, 315.0]
    planned = [640.0, 500.0, 320.0]
    p1 = tmp_path / "hours1.png"
    p2 = tmp_path / "hours2.png"
    b1 = _assert_valid_png(hours_by_team(TEAMS, booked, planned, p1), p1)
    b2 = _assert_valid_png(hours_by_team(TEAMS, booked, planned, p2), p2)
    assert b1 == b2


# ----------------------------------------------------------------------------------------------------------------
# Blank (None) handling: never raises, still writes a valid PNG, and differs from zero

def test_none_values_do_not_raise_and_differ_from_zero(tmp_path: Path):
    months = ["2025-11", "2025-12", "2026-01", "2026-02"]

    p_vol_none = tmp_path / "vol_none.png"
    p_vol_zero = tmp_path / "vol_zero.png"
    b_vol_none = _assert_valid_png(volume_trend(months, [100, None, 120, None], [95, None, None, 115], p_vol_none), p_vol_none)
    b_vol_zero = _assert_valid_png(volume_trend(months, [100, 0, 120, 0], [95, 0, 0, 115], p_vol_zero), p_vol_zero)
    assert b_vol_none != b_vol_zero

    p_bl_none = tmp_path / "bl_none.png"
    p_bl_zero = tmp_path / "bl_zero.png"
    b_bl_none = _assert_valid_png(backlog_trend(months, [40, None, 50, None], p_bl_none), p_bl_none)
    b_bl_zero = _assert_valid_png(backlog_trend(months, [40, 0, 50, 0], p_bl_zero), p_bl_zero)
    assert b_bl_none != b_bl_zero

    p_sla_none = tmp_path / "sla_gap.png"
    p_sla_zero = tmp_path / "sla_zero.png"
    b_sla_none = _assert_valid_png(sla_trend(months, [0.91, None, 0.88, 0.94], 0.90, p_sla_none), p_sla_none)
    b_sla_zero = _assert_valid_png(sla_trend(months, [0.91, 0.0, 0.88, 0.94], 0.90, p_sla_zero), p_sla_zero)
    assert b_sla_none != b_sla_zero

    p_prio_none = tmp_path / "prio_none.png"
    p_prio_zero = tmp_path / "prio_zero.png"
    b_prio_none = _assert_valid_png(
        sla_by_priority(PRIORITIES, [0.8, 0.9, None, None], [True, False, False, False], p_prio_none), p_prio_none
    )
    b_prio_zero = _assert_valid_png(
        sla_by_priority(PRIORITIES, [0.8, 0.9, 0.0, 0.0], [True, False, False, False], p_prio_zero), p_prio_zero
    )
    assert b_prio_none != b_prio_zero

    p_age_none = tmp_path / "age_none.png"
    _assert_valid_png(backlog_ageing(BUCKETS, [5, None, 12, 8, None], p_age_none), p_age_none)

    p_hrs_none = tmp_path / "hrs_none.png"
    p_hrs_zero = tmp_path / "hrs_zero.png"
    b_hrs_none = _assert_valid_png(
        hours_by_team(TEAMS, [600.0, None, None], [620.0, 480.0, None], p_hrs_none), p_hrs_none
    )
    b_hrs_zero = _assert_valid_png(
        hours_by_team(TEAMS, [600.0, 0.0, 0.0], [620.0, 480.0, 0.0], p_hrs_zero), p_hrs_zero
    )
    assert b_hrs_none != b_hrs_zero


def test_all_none_series_still_write_valid_pngs(tmp_path: Path):
    months = ["2025-11", "2025-12", "2026-01"]
    _assert_valid_png(volume_trend(months, [None, None, None], [None, None, None], tmp_path / "v.png"), tmp_path / "v.png")
    _assert_valid_png(backlog_trend(months, [None, None, None], tmp_path / "b.png"), tmp_path / "b.png")
    _assert_valid_png(sla_trend(months, [None, None, None], None, tmp_path / "s.png"), tmp_path / "s.png")
    _assert_valid_png(
        sla_by_priority(PRIORITIES, [None, None, None, None], [False, False, False, False], tmp_path / "p.png"),
        tmp_path / "p.png",
    )
    _assert_valid_png(backlog_ageing(BUCKETS, [None] * 5, tmp_path / "a.png"), tmp_path / "a.png")
    _assert_valid_png(hours_by_team(TEAMS, [None, None, None], [None, None, None], tmp_path / "h.png"), tmp_path / "h.png")


# ----------------------------------------------------------------------------------------------------------------
# Input validation (ValueError cases)

def test_empty_lists_raise_value_error(tmp_path: Path):
    out = tmp_path / "never.png"
    with pytest.raises(ValueError):
        volume_trend([], [], [], out)
    with pytest.raises(ValueError):
        backlog_trend([], [], out)
    with pytest.raises(ValueError):
        sla_trend([], [], 0.9, out)
    with pytest.raises(ValueError):
        sla_by_priority([], [], [], out)
    with pytest.raises(ValueError):
        backlog_ageing([], [], out)
    with pytest.raises(ValueError):
        hours_by_team([], [], [], out)
    assert not out.exists()


def test_mismatched_lengths_raise_value_error(tmp_path: Path):
    out = tmp_path / "never.png"
    with pytest.raises(ValueError):
        volume_trend(["2025-11", "2025-12"], [10, 20], [10], out)
    with pytest.raises(ValueError):
        volume_trend(["2025-11", "2025-12"], [10], [10, 20], out)
    with pytest.raises(ValueError):
        backlog_trend(["2025-11", "2025-12"], [10], out)
    with pytest.raises(ValueError):
        sla_trend(["2025-11", "2025-12"], [0.9], 0.9, out)
    with pytest.raises(ValueError):
        sla_by_priority(["P1", "P2"], [0.9], [False, False], out)
    with pytest.raises(ValueError):
        sla_by_priority(["P1", "P2"], [0.9, 0.8], [False], out)
    with pytest.raises(ValueError):
        backlog_ageing(["under 1 day", "1-3 days"], [3], out)
    with pytest.raises(ValueError):
        hours_by_team(["Desk", "Infra"], [160.0], [160.0, 160.0], out)
    with pytest.raises(ValueError):
        hours_by_team(["Desk", "Infra"], [160.0, 160.0], [160.0], out)
    assert not out.exists()


@pytest.mark.parametrize("bad_frac", [-0.01, 1.01, 87.5, -1.0, float("nan"), float("inf")])
def test_fractions_outside_0_to_1_raise_value_error(tmp_path: Path, bad_frac: float):
    out = tmp_path / "never.png"
    with pytest.raises(ValueError):
        sla_trend(["2025-11"], [bad_frac], 0.9, out)
    with pytest.raises(ValueError):
        sla_trend(["2025-11"], [0.9], bad_frac, out)
    with pytest.raises(ValueError):
        sla_by_priority(["P1"], [bad_frac], [False], out)
    assert not out.exists()


def test_negative_counts_and_hours_raise_value_error(tmp_path: Path):
    out = tmp_path / "never.png"
    with pytest.raises(ValueError):
        volume_trend(["2025-11"], [-1], [10], out)
    with pytest.raises(ValueError):
        volume_trend(["2025-11"], [10], [-1], out)
    with pytest.raises(ValueError):
        backlog_trend(["2025-11"], [-5], out)
    with pytest.raises(ValueError):
        backlog_ageing(["under 1 day"], [-2], out)
    with pytest.raises(ValueError):
        hours_by_team(["Service Desk"], [-0.1], [160.0], out)
    with pytest.raises(ValueError):
        hours_by_team(["Service Desk"], [160.0], [-10.0], out)
    assert not out.exists()


@pytest.mark.parametrize("bad_month", ["2025-00", "2025-13", "2025-3", "25-03", "2025/03", "Mar 25", ""])
def test_bad_months_in_chart_functions_raise_value_error(tmp_path: Path, bad_month: str):
    out = tmp_path / "never.png"
    with pytest.raises(ValueError):
        volume_trend([bad_month], [10], [10], out)
    with pytest.raises(ValueError):
        backlog_trend([bad_month], [10], out)
    with pytest.raises(ValueError):
        sla_trend([bad_month], [0.9], 0.9, out)
    assert not out.exists()


# ----------------------------------------------------------------------------------------------------------------
# Per-priority SLA targets on sla_by_priority

def test_sla_by_priority_targets_none_is_byte_identical(tmp_path: Path):
    rates = [0.75, 0.875, 0.932, 1.0]
    for tag, small in [("with_small", [True, False, False, False]), ("no_small", [False, False, False, False])]:
        p_default = tmp_path / f"prio_default_{tag}.png"
        p_none = tmp_path / f"prio_none_{tag}.png"
        b_default = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p_default), p_default)
        b_none = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p_none, targets=None), p_none)
        assert b_default == b_none


def test_sla_by_priority_with_targets_valid_deterministic_and_distinct(tmp_path: Path):
    rates = [0.75, 0.875, 0.932, 1.0]
    small = [True, False, False, False]
    targets = [0.95, 0.90, 0.85, None]
    p1 = tmp_path / "prio_t1.png"
    p2 = tmp_path / "prio_t2.png"
    p_no_target = tmp_path / "prio_no_t.png"
    b1 = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p1, targets=targets), p1)
    b2 = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p2, targets=targets), p2)
    b_no = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p_no_target), p_no_target)
    assert b1 == b2
    assert b1 != b_no


def test_sla_by_priority_targets_mix_and_edge_cases(tmp_path: Path):
    # Mix: P1 below target, P2 above target, P3 None rate with target, P4 target None.
    rates = [0.824, 0.94, None, 0.98]
    small = [False, False, False, False]
    targets = [0.95, 0.90, 0.85, None]
    p_mix1 = tmp_path / "prio_mix1.png"
    p_mix2 = tmp_path / "prio_mix2.png"
    p_plain = tmp_path / "prio_plain.png"
    b_mix1 = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p_mix1, targets=targets), p_mix1)
    b_mix2 = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p_mix2, targets=targets), p_mix2)
    b_plain = _assert_valid_png(sla_by_priority(PRIORITIES, rates, small, p_plain), p_plain)
    assert b_mix1 == b_mix2
    assert b_mix1 != b_plain

    # Target line is still drawn when every rate is None.
    p_all_none_t = tmp_path / "prio_all_none_t.png"
    p_all_none = tmp_path / "prio_all_none.png"
    b_all_none_t = _assert_valid_png(
        sla_by_priority(PRIORITIES, [None, None, None, None], small, p_all_none_t, targets=[0.95, 0.90, 0.85, None]),
        p_all_none_t,
    )
    b_all_none = _assert_valid_png(
        sla_by_priority(PRIORITIES, [None, None, None, None], small, p_all_none),
        p_all_none,
    )
    assert b_all_none_t != b_all_none

    # Target within 0.06 above bar top (including target == 1.0) and small-sample below target.
    p_close = tmp_path / "prio_close.png"
    p_all_met = tmp_path / "prio_all_met.png"
    b_close = _assert_valid_png(
        sla_by_priority(
            PRIORITIES,
            [0.91, 0.96, 0.80, 0.85],
            [False, False, True, False],
            p_close,
            targets=[0.95, 1.0, 0.90, 0.85],
        ),
        p_close,
    )
    b_all_met = _assert_valid_png(
        sla_by_priority(
            PRIORITIES,
            [0.96, 0.95, 0.92, 0.90],
            [False, False, True, False],
            p_all_met,
            targets=[0.95, 0.90, 0.85, None],
        ),
        p_all_met,
    )
    assert b_close != b_all_met

    # All-None targets list behaves like targets=None.
    p_list_none = tmp_path / "prio_list_none.png"
    b_list_none = _assert_valid_png(
        sla_by_priority(PRIORITIES, rates, small, p_list_none, targets=[None, None, None, None]),
        p_list_none,
    )
    assert b_list_none == b_plain


def test_sla_by_priority_bad_targets_container_raises_value_error(tmp_path: Path):
    out = tmp_path / "never.png"
    rates = [0.9, 0.85, 0.92, 0.98]
    small = [False, False, False, False]
    bad_containers: list[object] = [
        [],
        [0.95, 0.90],
        [0.95, 0.90, 0.85, 0.80, 0.75],
        "0.95",
        "1234",
        b"1234",
        0.95,
        True,
    ]
    for bad in bad_containers:
        with pytest.raises(ValueError):
            sla_by_priority(PRIORITIES, rates, small, out, targets=bad)  # type: ignore[arg-type]
    assert not out.exists()


@pytest.mark.parametrize(
    "bad_target",
    [0, 0.0, -0.01, -1.0, 1.01, 95, float("nan"), float("inf"), float("-inf"), True, False, "0.95"],
)
def test_sla_by_priority_invalid_target_items_raise_value_error(tmp_path: Path, bad_target: object):
    out = tmp_path / "never.png"
    with pytest.raises(ValueError):
        sla_by_priority(
            ["P1", "P2"],
            [0.9, 0.8],
            [False, False],
            out,
            targets=[bad_target, 0.85],  # type: ignore[list-item]
        )
    assert not out.exists()
