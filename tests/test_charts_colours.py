"""Tests for custom client colours and check_colours in servicebrief.charts (all made-up data)."""
from __future__ import annotations

from pathlib import Path

import matplotlib.image as mpimg
import pytest

from servicebrief.charts import (
    PALETTE,
    backlog_ageing,
    backlog_trend,
    check_colours,
    hours_by_team,
    sla_by_priority,
    sla_trend,
    volume_trend,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

CLIENT_MAIN = "#1F4E79"
CLIENT_SECOND = "#C55A11"

MONTHS = ["2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04"]
PRIORITIES = ["P1", "P2", "P3", "P4"]
BUCKETS = ["under 1 day", "1-3 days", "3-7 days", "7-30 days", "over 30 days"]
TEAMS = ["Service Desk", "Infrastructure", "Applications"]


def _assert_png(result: Path, expected_path: Path) -> bytes:
    assert isinstance(result, Path)
    assert result == expected_path
    assert result.is_file()
    raw = result.read_bytes()
    assert raw.startswith(PNG_SIGNATURE)
    return raw


def _png_contains_hex_colour(png_path: Path, hex_colour: str, tolerance: float = 2 / 255) -> bool:
    img = mpimg.imread(png_path)
    rgb = img[..., :3]
    target_r = int(hex_colour[1:3], 16) / 255.0
    target_g = int(hex_colour[3:5], 16) / 255.0
    target_b = int(hex_colour[5:7], 16) / 255.0
    matches = (
        (abs(rgb[..., 0] - target_r) <= tolerance)
        & (abs(rgb[..., 1] - target_g) <= tolerance)
        & (abs(rgb[..., 2] - target_b) <= tolerance)
    )
    return bool(matches.any())


# ----------------------------------------------------------------------------------------------------------------
# check_colours

def test_check_colours_valid_pairs_returned_uppercase():
    assert check_colours("#1f4e79", "#c55a11") == ("#1F4E79", "#C55A11")
    assert check_colours("#1F4E79", "#C55A11") == ("#1F4E79", "#C55A11")
    # Same hue is allowed when luminance contrast between the two is at least 1.3.
    assert check_colours("#0a2240", "#2b7bba") == ("#0A2240", "#2B7BBA")
    # Similar luminance is allowed when HSV hue differs by at least 30 degrees.
    assert check_colours("#0072b2", "#008050") == ("#0072B2", "#008050")


def test_check_colours_none_uses_defaults():
    default_main = PALETTE["main"].upper()
    default_second = PALETTE["second"].upper()
    assert check_colours(None, None) == (default_main, default_second)
    assert check_colours("#1f4e79", None) == ("#1F4E79", default_second)
    assert check_colours(None, "#c55a11") == (default_main, "#C55A11")
    # Passing the resolved defaults back in must succeed (idempotent).
    assert check_colours(*check_colours(None, None)) == (default_main, default_second)
    # A colour that clashes with the default for the other slot is still rejected.
    with pytest.raises(ValueError) as exc_info:
        check_colours(None, "#0070b0")
    msg = str(exc_info.value)
    assert default_main in msg
    assert "#0070B0" in msg


@pytest.mark.parametrize(
    "bad_value",
    ["#FFF", "blue", "#12345G", "123456", "#1234567", "#1F4E79\n", "", 123456],
)
def test_check_colours_invalid_format_raises(bad_value: object):
    with pytest.raises(ValueError) as exc_main:
        check_colours(bad_value, CLIENT_SECOND)  # type: ignore[arg-type]
    assert repr(bad_value) in str(exc_main.value)

    with pytest.raises(ValueError) as exc_second:
        check_colours(CLIENT_MAIN, bad_value)  # type: ignore[arg-type]
    assert repr(bad_value) in str(exc_second.value)


def test_check_colours_too_light_raises():
    with pytest.raises(ValueError) as exc_main:
        check_colours("#FFFF66", CLIENT_MAIN)
    msg_main = str(exc_main.value)
    assert "too light" in msg_main.lower()
    assert "#FFFF66" in msg_main
    assert "1.06" in msg_main

    with pytest.raises(ValueError) as exc_second:
        check_colours(CLIENT_MAIN, "#ffff66")
    msg_second = str(exc_second.value)
    assert "too light" in msg_second.lower()
    assert "#FFFF66" in msg_second
    assert "1.06" in msg_second


def test_check_colours_near_identical_pair_raises():
    with pytest.raises(ValueError) as exc_blue:
        check_colours("#1F4E79", "#245580")
    msg_blue = str(exc_blue.value)
    assert "#1F4E79" in msg_blue
    assert "#245580" in msg_blue

    # Circular HSV hue wrap-around across 0 / 360 degrees (349.8 deg vs 10.2 deg).
    with pytest.raises(ValueError) as exc_wrap:
        check_colours("#99001A", "#991A00")
    msg_wrap = str(exc_wrap.value)
    assert "#99001A" in msg_wrap
    assert "#991A00" in msg_wrap


# ----------------------------------------------------------------------------------------------------------------
# All six chart functions with custom and default colours

def test_all_six_charts_with_custom_and_default_colours(tmp_path: Path):
    cases = [
        (
            "volume_trend",
            lambda p, **kw: volume_trend(
                MONTHS,
                [120, 135, 128, 140, 150, 142],
                [115, 130, 125, 138, 145, 140],
                p,
                **kw,
            ),
        ),
        (
            "backlog_trend",
            lambda p, **kw: backlog_trend(MONTHS, [40, 45, 48, 50, 55, 57], p, **kw),
        ),
        (
            "sla_trend",
            lambda p, **kw: sla_trend(MONTHS, [0.92, 0.91, 0.88, 0.94, 0.95, 0.93], 0.90, p, **kw),
        ),
        (
            "sla_by_priority",
            lambda p, **kw: sla_by_priority(
                PRIORITIES,
                [0.80, 0.92, 0.94, 0.98],
                [True, False, False, False],
                p,
                targets=[0.95, 0.90, 0.85, None],
                **kw,
            ),
        ),
        (
            "backlog_ageing",
            lambda p, **kw: backlog_ageing(BUCKETS, [12, 18, 22, 15, 4], p, **kw),
        ),
        (
            "hours_by_team",
            lambda p, **kw: hours_by_team(
                TEAMS,
                [610.0, 470.0, 320.0],
                [600.0, 500.0, 340.0],
                p,
                **kw,
            ),
        ),
    ]

    for name, fn in cases:
        p_custom = tmp_path / f"{name}_custom.png"
        p_default = tmp_path / f"{name}_default.png"
        p_none = tmp_path / f"{name}_none.png"

        b_custom = _assert_png(
            fn(p_custom, main_colour=CLIENT_MAIN, second_colour=CLIENT_SECOND),
            p_custom,
        )
        b_default = _assert_png(fn(p_default), p_default)
        b_none = _assert_png(fn(p_none, main_colour=None, second_colour=None), p_none)

        assert b_default == b_none
        assert b_custom != b_default


def test_custom_main_colour_pixels_present_in_volume_trend_and_hours_by_team(tmp_path: Path):
    p_vol = tmp_path / "vol_custom.png"
    volume_trend(
        MONTHS,
        [120, 135, 128, 140, 150, 142],
        [115, 130, 125, 138, 145, 140],
        p_vol,
        main_colour=CLIENT_MAIN,
        second_colour=CLIENT_SECOND,
    )
    assert _png_contains_hex_colour(p_vol, CLIENT_MAIN)
    assert _png_contains_hex_colour(p_vol, CLIENT_SECOND)

    p_hrs = tmp_path / "hrs_custom.png"
    hours_by_team(
        TEAMS,
        [610.0, 470.0, 320.0],
        [600.0, 500.0, 340.0],
        p_hrs,
        main_colour=CLIENT_MAIN,
        second_colour=CLIENT_SECOND,
    )
    assert _png_contains_hex_colour(p_hrs, CLIENT_MAIN)


def test_invalid_colour_raises_before_writing_file(tmp_path: Path):
    out = tmp_path / "never.png"
    with pytest.raises(ValueError):
        volume_trend(MONTHS, [10] * 6, [10] * 6, out, main_colour="#FFFF66")
    with pytest.raises(ValueError):
        backlog_trend(MONTHS, [10] * 6, out, main_colour="#FFFF66")
    with pytest.raises(ValueError):
        sla_trend(MONTHS, [0.9] * 6, 0.9, out, main_colour="#FFFF66")
    with pytest.raises(ValueError):
        sla_by_priority(PRIORITIES, [0.9] * 4, [False] * 4, out, main_colour="#FFFF66")
    with pytest.raises(ValueError):
        backlog_ageing(BUCKETS, [5] * 5, out, main_colour="#FFFF66")
    with pytest.raises(ValueError):
        hours_by_team(TEAMS, [100] * 3, [100] * 3, out, main_colour="#FFFF66")
    assert not out.exists()
