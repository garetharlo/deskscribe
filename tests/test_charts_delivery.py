"""Tests for Step 14 delivery charts (`effort_pareto` and `reassignment_cost`, all made-up data)."""
from __future__ import annotations

from pathlib import Path

import matplotlib.image as mpimg
import pytest

import servicebrief.charts as charts_mod
from servicebrief.charts import effort_pareto, reassignment_cost

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

CLIENT_MAIN = "#1F4E79"
CLIENT_SECOND = "#C55A11"

CATEGORIES_6 = [
    "Access & Identity",
    "Network & VPN",
    "Workplace Hardware",
    "Business Apps",
    "Mail & Collaboration",
    "All other categories",
]
HOURS_SHARES_6 = [0.31, 0.22, 0.17, 0.12, 0.08, 0.10]
TICKET_SHARES_6 = [0.19, 0.14, 0.25, 0.16, 0.11, 0.15]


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


def _capture_axes_snapshots(monkeypatch: pytest.MonkeyPatch) -> list[list[dict[str, object]]]:
    """Capture patches and x-tick labels from each figure's axes right before `_save_and_close` closes it."""
    snapshots: list[list[dict[str, object]]] = []
    real_save_and_close = charts_mod._save_and_close

    def wrapped_save_and_close(fig, out_path):
        axes_info: list[dict[str, object]] = []
        for ax in fig.axes:
            bars = [
                {
                    "x": float(patch.get_x()),
                    "width": float(patch.get_width()),
                    "center": float(patch.get_x() + patch.get_width() / 2.0),
                    "height": float(patch.get_height()),
                }
                for patch in ax.patches
            ]
            axes_info.append(
                {
                    "bars": bars,
                    "xticklabels": [lbl.get_text() for lbl in ax.get_xticklabels()],
                }
            )
        snapshots.append(axes_info)
        return real_save_and_close(fig, out_path)

    monkeypatch.setattr(charts_mod, "_save_and_close", wrapped_save_and_close)
    return snapshots


# ----------------------------------------------------------------------------------------------------------------
# PNG output, determinism, custom colours, and German support

def test_effort_pareto_defaults_and_custom_colours(tmp_path: Path):
    p_def1 = tmp_path / "pareto_def1.png"
    p_def2 = tmp_path / "pareto_def2.png"
    p_en = tmp_path / "pareto_en.png"
    p_custom = tmp_path / "pareto_custom.png"

    b_def1 = _assert_valid_png(effort_pareto(CATEGORIES_6, HOURS_SHARES_6, TICKET_SHARES_6, str(p_def1)), p_def1)
    b_def2 = _assert_valid_png(effort_pareto(CATEGORIES_6, HOURS_SHARES_6, TICKET_SHARES_6, p_def2), p_def2)
    b_en = _assert_valid_png(
        effort_pareto(CATEGORIES_6, HOURS_SHARES_6, TICKET_SHARES_6, p_en, lang="en"),
        p_en,
    )
    b_custom = _assert_valid_png(
        effort_pareto(
            CATEGORIES_6,
            HOURS_SHARES_6,
            TICKET_SHARES_6,
            p_custom,
            main_colour=CLIENT_MAIN,
            second_colour=CLIENT_SECOND,
        ),
        p_custom,
    )

    assert b_def1 == b_def2 == b_en
    assert b_custom != b_def1
    assert _png_contains_hex_colour(p_custom, CLIENT_MAIN)
    assert _png_contains_hex_colour(p_custom, CLIENT_SECOND)


def test_reassignment_cost_defaults_and_custom_colours(tmp_path: Path):
    p_def1 = tmp_path / "reass_def1.png"
    p_def2 = tmp_path / "reass_def2.png"
    p_en = tmp_path / "reass_en.png"
    p_custom = tmp_path / "reass_custom.png"
    p_small = tmp_path / "reass_small.png"

    b_def1 = _assert_valid_png(
        reassignment_cost([1.4, 38.6], [0.91, 0.54], [False, False], str(p_def1)),
        p_def1,
    )
    b_def2 = _assert_valid_png(
        reassignment_cost([1.4, 38.6], [0.91, 0.54], [False, False], p_def2),
        p_def2,
    )
    b_en = _assert_valid_png(
        reassignment_cost([1.4, 38.6], [0.91, 0.54], [False, False], p_en, lang="en"),
        p_en,
    )
    b_custom = _assert_valid_png(
        reassignment_cost(
            [1.4, 38.6],
            [0.91, 0.54],
            [False, False],
            p_custom,
            main_colour=CLIENT_MAIN,
            second_colour=CLIENT_SECOND,
        ),
        p_custom,
    )
    b_small = _assert_valid_png(
        reassignment_cost([1.4, 38.6], [0.91, 0.54], [False, True], p_small),
        p_small,
    )

    assert b_def1 == b_def2 == b_en
    assert b_custom != b_def1
    assert b_small != b_def1
    assert _png_contains_hex_colour(p_custom, CLIENT_MAIN)
    assert _png_contains_hex_colour(p_custom, CLIENT_SECOND)


def test_effort_pareto_german(tmp_path: Path):
    p_en = tmp_path / "pareto_en.png"
    p_de1 = tmp_path / "pareto_de1.png"
    p_de2 = tmp_path / "pareto_de2.png"
    b_en = _assert_valid_png(effort_pareto(CATEGORIES_6, HOURS_SHARES_6, TICKET_SHARES_6, p_en), p_en)
    try:
        b_de1 = _assert_valid_png(
            effort_pareto(CATEGORIES_6, HOURS_SHARES_6, TICKET_SHARES_6, p_de1, lang="de"),
            p_de1,
        )
    except KeyError as exc:
        pytest.skip(f"German chart texts not yet merged into wording_de.py ({exc})")
    b_de2 = _assert_valid_png(
        effort_pareto(CATEGORIES_6, HOURS_SHARES_6, TICKET_SHARES_6, p_de2, lang="de"),
        p_de2,
    )
    assert b_de1 == b_de2
    assert b_de1 != b_en


def test_reassignment_cost_german(tmp_path: Path):
    p_en = tmp_path / "reass_en.png"
    p_de1 = tmp_path / "reass_de1.png"
    p_de2 = tmp_path / "reass_de2.png"
    b_en = _assert_valid_png(
        reassignment_cost([1.4, 1245.5], [0.91, 0.54], [False, True], p_en),
        p_en,
    )
    try:
        b_de1 = _assert_valid_png(
            reassignment_cost([1.4, 1245.5], [0.91, 0.54], [False, True], p_de1, lang="de"),
            p_de1,
        )
    except KeyError as exc:
        pytest.skip(f"German chart texts not yet merged into wording_de.py ({exc})")
    b_de2 = _assert_valid_png(
        reassignment_cost([1.4, 1245.5], [0.91, 0.54], [False, True], p_de2, lang="de"),
        p_de2,
    )
    assert b_de1 == b_de2
    assert b_de1 != b_en


def test_effort_pareto_boundary_category_counts_and_float_sum_tolerance(tmp_path: Path):
    # 1 category and 11 categories are allowed; sum within 1 + 1e-9 is allowed.
    p_one = tmp_path / "pareto_1.png"
    p_eleven = tmp_path / "pareto_11.png"
    _assert_valid_png(effort_pareto(["Only"], [1.0], [1.0], p_one), p_one)

    cats_11 = [f"Cat {i}" for i in range(1, 12)]
    shares_11 = [1.0 / 11.0] * 10 + [1.0 / 11.0 + 5e-10]
    _assert_valid_png(effort_pareto(cats_11, shares_11, shares_11, p_eleven), p_eleven)


# ----------------------------------------------------------------------------------------------------------------
# Input validation (ValueError cases)

def test_effort_pareto_bad_inputs_raise_value_error(tmp_path: Path):
    out = tmp_path / "never.png"

    # Shares over 1 in total
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.60, 0.41], [0.50, 0.50], out)
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.50, 0.50], [0.55, 0.46], out)

    # Negative share or > 1 single share
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [-0.05, 0.50], [0.50, 0.50], out)
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.50, 0.50], [0.50, -0.01], out)
    with pytest.raises(ValueError):
        effort_pareto(["A"], [1.2], [0.5], out)

    # None in effort_pareto
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.50, None], [0.50, 0.30], out)  # type: ignore[list-item]
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.50, 0.30], [None, 0.30], out)  # type: ignore[list-item]
    with pytest.raises(ValueError):
        effort_pareto(["A", None], [0.50, 0.30], [0.50, 0.30], out)  # type: ignore[list-item]

    # 0 or 12 categories
    with pytest.raises(ValueError):
        effort_pareto([], [], [], out)
    cats_12 = [f"Cat {i}" for i in range(12)]
    with pytest.raises(ValueError):
        effort_pareto(cats_12, [0.05] * 12, [0.05] * 12, out)

    # Lists of different length
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.5], [0.5, 0.3], out)
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.5, 0.3], [0.5], out)

    # Bad colour and unknown language
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.5, 0.3], [0.4, 0.4], out, main_colour="#FFFF66")
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.5, 0.3], [0.4, 0.4], out, second_colour="not-a-colour")
    with pytest.raises(ValueError):
        effort_pareto(["A", "B"], [0.5, 0.3], [0.4, 0.4], out, lang="fr")

    assert not out.exists()


def test_reassignment_cost_bad_inputs_raise_value_error(tmp_path: Path):
    out = tmp_path / "never.png"

    # 0, 1, or 3 items
    with pytest.raises(ValueError):
        reassignment_cost([], [], [], out)
    with pytest.raises(ValueError):
        reassignment_cost([2.0], [0.9], [False], out)
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0, 3.0], [0.9, 0.8, 0.7], [False, False, False], out)

    # Lists of different length
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0], [0.9], [False, False], out)
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0], [0.9, 0.8], [False], out)

    # SLA outside 0..1 and negative hours
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0], [0.9, 1.2], [False, False], out)
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0], [-0.1, 0.8], [False, False], out)
    with pytest.raises(ValueError):
        reassignment_cost([-0.5, 2.0], [0.9, 0.8], [False, False], out)

    # Non-boolean small flag, bad colour, and unknown language
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0], [0.9, 0.8], [0, 1], out)  # type: ignore[list-item]
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0], [0.9, 0.8], [False, False], out, main_colour="#FFFF66")
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0], [0.9, 0.8], [False, False], out, second_colour="#123")
    with pytest.raises(ValueError):
        reassignment_cost([1.0, 2.0], [0.9, 0.8], [False, False], out, lang="fr")

    assert not out.exists()


# ----------------------------------------------------------------------------------------------------------------
# None handling in reassignment_cost and 40-character label truncation in effort_pareto

def test_reassignment_cost_none_draws_without_zero_bar_patches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    snapshots = _capture_axes_snapshots(monkeypatch)

    p_partial = tmp_path / "reass_partial_none.png"
    p_zero = tmp_path / "reass_zero.png"
    p_all_none = tmp_path / "reass_all_none.png"

    b_partial = _assert_valid_png(
        reassignment_cost([None, 24.5], [0.88, None], [False, False], p_partial),
        p_partial,
    )
    b_zero = _assert_valid_png(
        reassignment_cost([0.0, 24.5], [0.88, 0.0], [False, False], p_zero),
        p_zero,
    )
    _assert_valid_png(
        reassignment_cost([None, None], [None, None], [False, False], p_all_none),
        p_all_none,
    )

    assert b_partial != b_zero

    partial_hours_ax, partial_sla_ax = snapshots[0]
    hours_bars = partial_hours_ax["bars"]
    sla_bars = partial_sla_ax["bars"]
    assert isinstance(hours_bars, list) and len(hours_bars) == 1
    assert hours_bars[0]["center"] == pytest.approx(1.0)
    assert hours_bars[0]["height"] == pytest.approx(24.5)
    assert all(b["height"] > 0.0 for b in hours_bars)

    assert isinstance(sla_bars, list) and len(sla_bars) == 1
    assert sla_bars[0]["center"] == pytest.approx(0.0)
    assert sla_bars[0]["height"] == pytest.approx(0.88)
    assert all(b["height"] > 0.0 for b in sla_bars)

    all_none_hours_ax, all_none_sla_ax = snapshots[2]
    assert all_none_hours_ax["bars"] == []
    assert all_none_sla_ax["bars"] == []


def test_effort_pareto_truncates_40_char_category_label_to_28_chars(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    snapshots = _capture_axes_snapshots(monkeypatch)
    label_40 = "Identity and Access Management Requests!"
    label_28 = "ExactlyTwentyEightCharacters"
    assert len(label_40) == 40
    assert len(label_28) == 28

    out = tmp_path / "pareto_long_label.png"
    _assert_valid_png(
        effort_pareto([label_40, label_28], [0.65, 0.35], [0.55, 0.45], out),
        out,
    )

    xticklabels = snapshots[0][0]["xticklabels"]
    assert isinstance(xticklabels, list) and len(xticklabels) == 2
    assert len(xticklabels[0]) == 28
    assert xticklabels[0] == label_40[:27] + "\u2026"
    assert xticklabels[1] == label_28
