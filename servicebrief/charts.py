"""Deterministic, colour-blind safe charts for monthly service review reports.

Every function takes plain sequences (no figure-engine calls), checks its inputs strictly,
saves a 16 cm x 7 cm (6.3 x 2.75 in) 200 dpi PNG to `out_path`, closes the figure, and
returns `Path(out_path)`. Blank (`None`) values are never drawn as zero: they leave a gap
or empty slot marked "not provided".
"""
from __future__ import annotations

import colorsys
import math
import re
from collections.abc import Sequence
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter, MaxNLocator

from servicebrief.wording import check_language, num, tr

PALETTE: dict[str, str] = {
    "main": "#0072B2",     # opened / booked / main series (Okabe-Ito blue)
    "second": "#E69F00",   # resolved / second series (Okabe-Ito orange)
    "planned": "#999999",  # planned / reference / "not provided" label (grey)
    "target": "#000000",   # target line (black, dashed)
    "bad": "#D55E00",      # under target / oldest backlog highlight (Okabe-Ito vermillion)
    "good": "#009E73",     # good highlight (Okabe-Ito bluish green)
}

FIG_WIDTH_IN = 6.3
FIG_HEIGHT_IN = 2.75
FIG_DPI = 200

_MONTH_NAMES = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)
_MONTH_NAMES_BY_LANG: dict[str, tuple[str, ...]] = {
    "en": _MONTH_NAMES,
    "de": (
        "Jan", "Feb", "Mär", "Apr", "Mai", "Jun",
        "Jul", "Aug", "Sep", "Okt", "Nov", "Dez",
    ),
    "es": (
        "ene", "feb", "mar", "abr", "may", "jun",
        "jul", "ago", "sep", "oct", "nov", "dic",
    ),
}
_MONTH_RE = re.compile(r"([0-9]{4})-([0-9]{2})")
_HEX_COLOUR_RE = re.compile(r"#[0-9A-Fa-f]{6}")
_MIN_WHITE_CONTRAST = 3.0
_MIN_PAIR_CONTRAST = 1.3
_MIN_HUE_DIFF_DEG = 30.0

_SMALL_SAMPLE_FILL = (0.0, 114 / 255, 178 / 255, 0.32)
_PRIOR_BAR_FILL = (0.0, 114 / 255, 178 / 255, 0.40)

_RC_STYLE: dict[str, object] = {
    "font.family": "DejaVu Sans",
    "font.size": 9,
    "axes.labelsize": 9,
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.5,
    "legend.fontsize": 8.5,
    "axes.edgecolor": "#555555",
    "axes.linewidth": 0.8,
    "xtick.color": "#333333",
    "ytick.color": "#333333",
    "text.color": "#222222",
    "axes.labelcolor": "#222222",
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
}


# ----------------------------------------------------------------------------------------------------------------
# Validation and formatting helpers

def _parse_hex_colour(value: str | None, default: str, role: str) -> str:
    if value is None:
        return default.upper()
    if not isinstance(value, str) or _HEX_COLOUR_RE.fullmatch(value) is None:
        raise ValueError(f"{role} colour must be #RRGGBB (6 hex digits), got {value!r}")
    return value.upper()


def _hex_to_rgb(hex_colour: str) -> tuple[float, float, float]:
    return (
        int(hex_colour[1:3], 16) / 255,
        int(hex_colour[3:5], 16) / 255,
        int(hex_colour[5:7], 16) / 255,
    )


def _with_alpha(hex_colour: str, alpha: float) -> tuple[float, float, float, float]:
    r, g, b = _hex_to_rgb(hex_colour)
    return (r, g, b, alpha)


def _linearise_channel(channel: float) -> float:
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def _relative_luminance(rgb: tuple[float, float, float]) -> float:
    r, g, b = rgb
    return (
        0.2126 * _linearise_channel(r)
        + 0.7152 * _linearise_channel(g)
        + 0.0722 * _linearise_channel(b)
    )


def _contrast_ratio(rgb1: tuple[float, float, float], rgb2: tuple[float, float, float]) -> float:
    lum1 = _relative_luminance(rgb1)
    lum2 = _relative_luminance(rgb2)
    lighter = max(lum1, lum2)
    darker = min(lum1, lum2)
    return (lighter + 0.05) / (darker + 0.05)


def _hue_diff_degrees(rgb1: tuple[float, float, float], rgb2: tuple[float, float, float]) -> float:
    h1 = colorsys.rgb_to_hsv(*rgb1)[0] * 360.0
    h2 = colorsys.rgb_to_hsv(*rgb2)[0] * 360.0
    diff = abs(h1 - h2)
    return min(diff, 360.0 - diff)


def check_colours(
    main: str | None = None,
    second: str | None = None,
) -> tuple[str, str]:
    """Validate and normalise (main, second) hex colours to upper-case '#RRGGBB'.

    Either argument may be None to use the default from PALETTE. Each colour must
    meet WCAG 2.1 non-text contrast (>= 3:1 against white; the built-in Okabe-Ito
    default for second, #E69F00, is grandfathered so default charts remain valid),
    and the pair must not be too similar (contrast < 1.3 and circular HSV hue
    difference < 30 degrees).
    """
    default_main = PALETTE["main"].upper()
    default_second = PALETTE["second"].upper()
    main_hex = _parse_hex_colour(main, default_main, "main")
    second_hex = _parse_hex_colour(second, default_second, "second")

    white_rgb = (1.0, 1.0, 1.0)
    main_rgb = _hex_to_rgb(main_hex)
    second_rgb = _hex_to_rgb(second_hex)

    main_white_ratio = _contrast_ratio(main_rgb, white_rgb)
    if main_white_ratio < _MIN_WHITE_CONTRAST:
        raise ValueError(
            f"main colour {main_hex} is too light against white "
            f"(contrast ratio {main_white_ratio:.2f}:1, need at least {_MIN_WHITE_CONTRAST:.2f}:1)"
        )

    if second_hex != default_second:
        second_white_ratio = _contrast_ratio(second_rgb, white_rgb)
        if second_white_ratio < _MIN_WHITE_CONTRAST:
            raise ValueError(
                f"second colour {second_hex} is too light against white "
                f"(contrast ratio {second_white_ratio:.2f}:1, need at least {_MIN_WHITE_CONTRAST:.2f}:1)"
            )

    pair_ratio = _contrast_ratio(main_rgb, second_rgb)
    hue_diff = _hue_diff_degrees(main_rgb, second_rgb)
    if pair_ratio < _MIN_PAIR_CONTRAST and hue_diff < _MIN_HUE_DIFF_DEG:
        raise ValueError(
            f"main colour {main_hex} and second colour {second_hex} are too similar "
            f"(contrast ratio {pair_ratio:.2f}:1, hue difference {hue_diff:.1f} degrees)"
        )

    return main_hex, second_hex


def month_label(month: str, lang: str = "en") -> str:
    """Turn 'YYYY-MM' into 'Nov 25' (or German 'Mär 26', Spanish 'ene 26'). Raises ValueError if invalid."""
    check_language(lang)
    if not isinstance(month, str):
        raise ValueError(f"Month must be a 'YYYY-MM' string, got {month!r}")
    match = _MONTH_RE.fullmatch(month)
    if match is None:
        raise ValueError(f"Month must be 'YYYY-MM', got {month!r}")
    year = int(match.group(1))
    mon = int(match.group(2))
    if year < 1 or not (1 <= mon <= 12):
        raise ValueError(f"Month must be 'YYYY-MM' with month 01..12, got {month!r}")
    return f"{_MONTH_NAMES_BY_LANG[lang][mon - 1]} {month[2:4]}"


def _as_non_empty_list(values: Sequence, name: str) -> list:
    if isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be a sequence, not {type(values).__name__}")
    items = list(values)
    if not items:
        raise ValueError(f"{name} must not be empty")
    return items


def _check_same_length(*named_lists: tuple[str, list]) -> None:
    first_name, first_list = named_lists[0]
    expected = len(first_list)
    for name, items in named_lists[1:]:
        if len(items) != expected:
            raise ValueError(
                f"{first_name} and {name} must have the same length (got {expected} and {len(items)})"
            )


def _check_months(months: Sequence[str], lang: str = "en") -> list[str]:
    raw = _as_non_empty_list(months, "months")
    return [month_label(m, lang) for m in raw]


def _check_labels(labels: Sequence[str], name: str) -> list[str]:
    raw = _as_non_empty_list(labels, name)
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"{name} items must be strings, got {item!r}")
    return raw


def _check_non_negative(values: Sequence[int | float | None], name: str) -> list[float | None]:
    raw = _as_non_empty_list(values, name)
    checked: list[float | None] = []
    for item in raw:
        if item is None:
            checked.append(None)
        elif isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
            raise ValueError(f"{name} values must be finite numbers or None, got {item!r}")
        elif item < 0:
            raise ValueError(f"{name} values must not be negative, got {item!r}")
        else:
            checked.append(float(item))
    return checked


def _check_fraction_value(value: int | float | None, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a fraction between 0 and 1 or None, got {value!r}")
    if value < 0.0 or value > 1.0:
        raise ValueError(f"{name} must be between 0 and 1, got {value!r}")
    return float(value)


def _check_fractions(values: Sequence[int | float | None], name: str) -> list[float | None]:
    raw = _as_non_empty_list(values, name)
    return [_check_fraction_value(item, name) for item in raw]


def _check_bools(flags: Sequence[bool], name: str) -> list[bool]:
    raw = _as_non_empty_list(flags, name)
    for item in raw:
        if not isinstance(item, bool):
            raise ValueError(f"{name} items must be booleans, got {item!r}")
    return raw


def _fmt_count(value: float, lang: str = "en") -> str:
    if abs(value - round(value)) < 1e-9:
        text = f"{int(round(value)):,}"
    else:
        text = f"{value:,.1f}"
    return num(text, lang)


def _fmt_percent(value: float, lang: str = "en") -> str:
    return num(f"{value * 100:.1f}%", lang)


def _thousands_tick(value: float, _pos: int, lang: str = "en") -> str:
    if abs(value - round(value)) < 1e-9:
        text = f"{int(round(value)):,}"
    else:
        text = f"{value:,.1f}"
    return num(text, lang)


def _percent_tick(value: float, _pos: int, lang: str = "en") -> str:
    return num(f"{value * 100:.0f}%", lang)


def _thousands_formatter(lang: str) -> FuncFormatter:
    if lang == "en":
        return FuncFormatter(_thousands_tick)
    return FuncFormatter(lambda value, pos: _thousands_tick(value, pos, lang))


def _percent_formatter(lang: str) -> FuncFormatter:
    if lang == "en":
        return FuncFormatter(_percent_tick)
    return FuncFormatter(lambda value, pos: _percent_tick(value, pos, lang))


# ----------------------------------------------------------------------------------------------------------------
# Shared figure setup and saving

def _new_figure() -> tuple[Figure, Axes]:
    fig, ax = plt.subplots(figsize=(FIG_WIDTH_IN, FIG_HEIGHT_IN), dpi=FIG_DPI)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.yaxis.grid(True, linestyle="-", linewidth=0.6, color="#E6E6E6")
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)
    return fig, ax


def _save_and_close(fig: Figure, out_path: str | Path) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(pad=0.5)
    fig.savefig(out, format="png", dpi=FIG_DPI, facecolor="white", metadata={"Software": None})
    plt.close(fig)
    return out


def _set_month_ticks(ax: Axes, labels: list[str]) -> None:
    x = list(range(len(labels)))
    ax.set_xticks(x)
    if len(labels) > 8:
        ax.set_xticklabels(labels, rotation=30, ha="right", rotation_mode="anchor")
    else:
        ax.set_xticklabels(labels)


def _draw_not_provided_vertical(ax: Axes, x: float, y: float, rotate: bool, lang: str = "en") -> None:
    ax.text(
        x,
        y,
        tr("not provided", lang),
        color=PALETTE["planned"],
        fontsize=7.5,
        ha="center",
        va="bottom",
        rotation=90 if rotate else 0,
        zorder=2,
    )


# ----------------------------------------------------------------------------------------------------------------
# Public chart functions

def volume_trend(
    months: Sequence[str],
    opened: Sequence[int | float | None],
    resolved: Sequence[int | float | None],
    out_path: str | Path,
    *,
    main_colour: str | None = None,
    second_colour: str | None = None,
    lang: str = "en",
) -> Path:
    """Monthly tickets opened and resolved as two lines, with last month's values labelled."""
    check_language(lang)
    main_hex, second_hex = check_colours(main_colour, second_colour)
    month_labels = _check_months(months, lang)
    opened_vals = _check_non_negative(opened, "opened")
    resolved_vals = _check_non_negative(resolved, "resolved")
    _check_same_length(("months", month_labels), ("opened", opened_vals), ("resolved", resolved_vals))

    known = [v for v in opened_vals + resolved_vals if v is not None]
    max_val = max(known) if known else 0.0
    y_top = max_val * 1.18 if max_val > 0 else 10.0

    n = len(month_labels)
    xs = list(range(n))
    opened_plot = [float("nan") if v is None else v for v in opened_vals]
    resolved_plot = [float("nan") if v is None else v for v in resolved_vals]

    with matplotlib.rc_context(_RC_STYLE):
        fig, ax = _new_figure()
        try:
            ax.plot(
                xs,
                opened_plot,
                color=main_hex,
                marker="o",
                markersize=4.5,
                linewidth=1.8,
                clip_on=False,
                label=tr("Opened", lang),
                zorder=3,
            )
            ax.plot(
                xs,
                resolved_plot,
                color=second_hex,
                marker="s",
                markersize=4.5,
                linewidth=1.8,
                clip_on=False,
                label=tr("Resolved", lang),
                zorder=3,
            )

            rotate_missing = n > 6
            for i in range(n):
                if opened_vals[i] is None or resolved_vals[i] is None:
                    _draw_not_provided_vertical(ax, i, y_top * 0.03, rotate=rotate_missing, lang=lang)

            last = n - 1
            last_open = opened_vals[last]
            last_res = resolved_vals[last]
            if last_open is not None and last_res is not None and abs(last_open - last_res) < 0.09 * y_top:
                if last_open >= last_res:
                    open_dy, res_dy = 5, -5
                else:
                    open_dy, res_dy = -5, 5
            else:
                open_dy, res_dy = 0, 0

            if last_open is not None:
                ax.annotate(
                    _fmt_count(last_open, lang),
                    xy=(last, last_open),
                    xytext=(6, open_dy),
                    textcoords="offset points",
                    ha="left",
                    va="center",
                    fontsize=8.5,
                )
            if last_res is not None:
                ax.annotate(
                    _fmt_count(last_res, lang),
                    xy=(last, last_res),
                    xytext=(6, res_dy),
                    textcoords="offset points",
                    ha="left",
                    va="center",
                    fontsize=8.5,
                )

            _set_month_ticks(ax, month_labels)
            ax.set_xlim(-0.5, (n - 1) + 0.9)
            ax.set_ylim(0.0, y_top)
            ax.yaxis.set_major_locator(MaxNLocator(integer=True, steps=[1, 2, 2.5, 5, 10]))
            ax.yaxis.set_major_formatter(_thousands_formatter(lang))
            ax.set_ylabel(tr("Tickets", lang))
            ax.legend(
                frameon=False,
                loc="lower left",
                bbox_to_anchor=(0.0, 1.01),
                ncol=2,
                borderaxespad=0.0,
            )
            return _save_and_close(fig, out_path)
        finally:
            plt.close(fig)


def backlog_trend(
    months: Sequence[str],
    backlog_end: Sequence[int | float | None],
    out_path: str | Path,
    *,
    main_colour: str | None = None,
    second_colour: str | None = None,
    lang: str = "en",
) -> Path:
    """Open tickets at each month end as bars, with the last month highlighted."""
    check_language(lang)
    main_hex, _ = check_colours(main_colour, second_colour)
    month_labels = _check_months(months, lang)
    values = _check_non_negative(backlog_end, "backlog_end")
    _check_same_length(("months", month_labels), ("backlog_end", values))

    known = [v for v in values if v is not None]
    max_val = max(known) if known else 0.0
    y_top = max_val * 1.18 if max_val > 0 else 10.0

    n = len(month_labels)
    last = n - 1
    prior_bar_fill = _with_alpha(main_hex, 0.40)

    with matplotlib.rc_context(_RC_STYLE):
        fig, ax = _new_figure()
        try:
            rotate_missing = n > 6
            for i, val in enumerate(values):
                if val is None:
                    _draw_not_provided_vertical(ax, i, y_top * 0.03, rotate=rotate_missing, lang=lang)
                elif i == last:
                    ax.bar(
                        i,
                        val,
                        width=0.6,
                        color=main_hex,
                        edgecolor=main_hex,
                        linewidth=0.8,
                        zorder=3,
                    )
                else:
                    ax.bar(
                        i,
                        val,
                        width=0.6,
                        color=prior_bar_fill,
                        edgecolor=main_hex,
                        linewidth=0.6,
                        zorder=3,
                    )

            _set_month_ticks(ax, month_labels)
            ax.set_xlim(-0.6, (n - 1) + 0.6)
            ax.set_ylim(0.0, y_top)
            ax.yaxis.set_major_locator(MaxNLocator(integer=True, steps=[1, 2, 2.5, 5, 10]))
            ax.yaxis.set_major_formatter(_thousands_formatter(lang))
            ax.set_ylabel(tr("Open tickets", lang))
            return _save_and_close(fig, out_path)
        finally:
            plt.close(fig)


def sla_trend(
    months: Sequence[str],
    sla: Sequence[int | float | None],
    target: int | float | None,
    out_path: str | Path,
    *,
    main_colour: str | None = None,
    second_colour: str | None = None,
    lang: str = "en",
) -> Path:
    """Monthly resolution SLA attainment as a line, with points below target in vermillion."""
    check_language(lang)
    main_hex, _ = check_colours(main_colour, second_colour)
    month_labels = _check_months(months, lang)
    sla_vals = _check_fractions(sla, "sla")
    target_val = _check_fraction_value(target, "target")
    _check_same_length(("months", month_labels), ("sla", sla_vals))

    n = len(month_labels)
    xs = list(range(n))
    line_vals = [float("nan") if v is None else v for v in sla_vals]

    with matplotlib.rc_context(_RC_STYLE):
        fig, ax = _new_figure()
        try:
            if target_val is not None:
                ax.axhline(
                    target_val,
                    color=PALETTE["target"],
                    linestyle="--",
                    linewidth=1.1,
                    zorder=2,
                )

            ax.plot(
                xs,
                line_vals,
                color=main_hex,
                linewidth=1.8,
                clip_on=False,
                zorder=3,
            )

            ok_x: list[int] = []
            ok_y: list[float] = []
            bad_x: list[int] = []
            bad_y: list[float] = []
            rotate_missing = n > 6

            for i, val in enumerate(sla_vals):
                if val is None:
                    _draw_not_provided_vertical(ax, i, 0.03, rotate=rotate_missing, lang=lang)
                elif target_val is not None and val < target_val:
                    bad_x.append(i)
                    bad_y.append(val)
                else:
                    ok_x.append(i)
                    ok_y.append(val)

            if ok_x:
                ax.plot(
                    ok_x,
                    ok_y,
                    linestyle="None",
                    marker="o",
                    markersize=5.0,
                    color=main_hex,
                    clip_on=False,
                    zorder=4,
                )
            if bad_x:
                ax.plot(
                    bad_x,
                    bad_y,
                    linestyle="None",
                    marker="s",
                    markersize=5.2,
                    color=PALETTE["bad"],
                    clip_on=False,
                    zorder=5,
                )

            handles: list[Line2D] = []
            if target_val is not None:
                handles.append(
                    Line2D([0], [0], color=main_hex, marker="o", markersize=5.0, linewidth=1.8,
                           label=tr("SLA met", lang))
                )
                handles.append(
                    Line2D([0], [0], color=PALETTE["target"], linestyle="--", linewidth=1.1,
                           label=tr("Target", lang))
                )
                if bad_x:
                    handles.append(
                        Line2D([0], [0], color=PALETTE["bad"], marker="s", markersize=5.2, linestyle="None",
                               label=tr("Below target", lang))
                    )

            _set_month_ticks(ax, month_labels)
            ax.set_xlim(-0.5, (n - 1) + 0.5)
            ax.set_ylim(0.0, 1.08)
            ax.set_yticks([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
            ax.spines["left"].set_bounds(0.0, 1.0)
            ax.yaxis.set_major_formatter(_percent_formatter(lang))
            ax.set_ylabel(tr("SLA met", lang))
            if handles:
                ax.legend(
                    handles=handles,
                    frameon=False,
                    loc="lower left",
                    bbox_to_anchor=(0.0, 1.01),
                    ncol=len(handles),
                    borderaxespad=0.0,
                )
            return _save_and_close(fig, out_path)
        finally:
            plt.close(fig)


def sla_by_priority(
    priorities: Sequence[str],
    rates: Sequence[int | float | None],
    small: Sequence[bool],
    out_path: str | Path,
    targets: Sequence[int | float | None] | None = None,
    *,
    main_colour: str | None = None,
    second_colour: str | None = None,
    lang: str = "en",
) -> Path:
    """Resolution SLA attainment per priority as bars, with optional targets and small-sample hatching."""
    check_language(lang)
    main_hex, _ = check_colours(main_colour, second_colour)
    prio_labels = _check_labels(priorities, "priorities")
    rate_vals = _check_fractions(rates, "rates")
    small_flags = _check_bools(small, "small")
    _check_same_length(("priorities", prio_labels), ("rates", rate_vals), ("small", small_flags))

    n = len(prio_labels)
    if targets is None:
        target_vals: list[float | None] = [None] * n
    else:
        if isinstance(targets, (str, bytes)):
            raise ValueError(f"targets must be a sequence, not {type(targets).__name__}")
        try:
            raw_targets = list(targets)
        except TypeError as exc:
            raise ValueError(f"targets must be a sequence or None, got {targets!r}") from exc
        if not raw_targets:
            raise ValueError("targets must not be empty")
        _check_same_length(("priorities", prio_labels), ("targets", raw_targets))
        target_vals = []
        for item in raw_targets:
            if item is None:
                target_vals.append(None)
            elif isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
                raise ValueError(f"targets values must be a fraction (0 < t <= 1) or None, got {item!r}")
            elif item <= 0.0 or item > 1.0:
                raise ValueError(f"targets values must be > 0 and <= 1, got {item!r}")
            else:
                target_vals.append(float(item))

    has_any_target = any(t is not None for t in target_vals)
    small_sample_fill = _with_alpha(main_hex, 0.32)
    small_bad_fill = (213 / 255, 94 / 255, 0.0, 0.32)
    rotate_missing = n > 5

    with matplotlib.rc_context(_RC_STYLE):
        fig, ax = _new_figure()
        try:
            any_below = False
            for i, (rate, is_sm, target) in enumerate(zip(rate_vals, small_flags, target_vals)):
                if rate is None:
                    _draw_not_provided_vertical(ax, i, 0.03, rotate=rotate_missing, lang=lang)
                else:
                    is_below = target is not None and rate < target
                    if is_below:
                        any_below = True
                    if is_sm:
                        ax.bar(
                            i,
                            rate,
                            width=0.5,
                            facecolor=small_bad_fill if is_below else small_sample_fill,
                            edgecolor=PALETTE["bad"] if is_below else main_hex,
                            hatch="///",
                            linewidth=0.8,
                            zorder=3,
                        )
                    else:
                        ax.bar(
                            i,
                            rate,
                            width=0.5,
                            color=PALETTE["bad"] if is_below else main_hex,
                            zorder=3,
                        )
                    if is_sm:
                        label_text = tr("small, below", lang) if is_below else tr("small", lang)
                    else:
                        pct_text = _fmt_percent(rate, lang)
                        label_text = tr("{pct} below", lang).format(pct=pct_text) if is_below else pct_text
                    # The label is about 0.08 high and starts 0.02 above the bar: a target line within 0.11 would cross it.
                    if target is not None and 0.0 <= target - rate <= 0.11 + 1e-9:
                        label_y = target + 0.02
                    else:
                        label_y = rate + 0.02
                    ax.text(
                        i,
                        label_y,
                        # A percentage over a handful of tickets reads as more certain than it is: say "small".
                        label_text,
                        ha="center",
                        va="bottom",
                        fontsize=8.5,
                    )

                if target is not None:
                    ax.plot(
                        [i - 0.35, i + 0.35],
                        [target, target],
                        color=PALETTE["target"],
                        linestyle="--",
                        linewidth=1.1,
                        zorder=4,
                    )

            ax.set_xticks(list(range(n)))
            ax.set_xticklabels(prio_labels)
            ax.set_xlim(-0.6, (n - 1) + 0.6)
            ax.set_ylim(0.0, 1.14)
            ax.set_yticks([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
            ax.spines["left"].set_bounds(0.0, 1.0)
            ax.yaxis.set_major_formatter(_percent_formatter(lang))
            ax.set_xlabel(tr("Priority", lang))
            ax.set_ylabel(tr("SLA met", lang))

            if has_any_target:
                handles: list[Line2D | Patch] = [
                    Line2D([0], [0], color=PALETTE["target"], linestyle="--", linewidth=1.1,
                           label=tr("Target", lang)),
                ]
                if any_below:
                    handles.append(
                        Patch(facecolor=PALETTE["bad"], label=tr("Below target", lang))
                    )
                if any(small_flags):
                    handles.append(
                        Patch(
                            facecolor=small_sample_fill,
                            edgecolor=main_hex,
                            hatch="///",
                            linewidth=0.8,
                            label=tr("small sample", lang),
                        )
                    )
                ax.legend(
                    handles=handles,
                    frameon=False,
                    loc="lower left",
                    bbox_to_anchor=(0.0, 1.01),
                    ncol=len(handles),
                    borderaxespad=0.0,
                )
            elif any(small_flags):
                handle = Patch(
                    facecolor=small_sample_fill,
                    edgecolor=main_hex,
                    hatch="///",
                    linewidth=0.8,
                    label=tr("small sample", lang),
                )
                ax.legend(
                    handles=[handle],
                    frameon=False,
                    loc="lower right",
                    bbox_to_anchor=(1.0, 1.01),
                    borderaxespad=0.0,
                )
            return _save_and_close(fig, out_path)
        finally:
            plt.close(fig)


def backlog_ageing(
    buckets: Sequence[str],
    counts: Sequence[int | float | None],
    out_path: str | Path,
    *,
    main_colour: str | None = None,
    second_colour: str | None = None,
    lang: str = "en",
) -> Path:
    """Open tickets by age bucket as horizontal bars, oldest bucket in vermillion when non-zero."""
    check_language(lang)
    main_hex, _ = check_colours(main_colour, second_colour)
    bucket_labels = _check_labels(buckets, "buckets")
    count_vals = _check_non_negative(counts, "counts")
    _check_same_length(("buckets", bucket_labels), ("counts", count_vals))

    known = [v for v in count_vals if v is not None]
    max_val = max(known) if known else 0.0
    x_top = max_val * 1.18 if max_val > 0 else 10.0

    n = len(bucket_labels)
    oldest = n - 1

    with matplotlib.rc_context(_RC_STYLE):
        fig, ax = _new_figure()
        try:
            for i, count in enumerate(count_vals):
                if count is None:
                    ax.text(
                        x_top * 0.015,
                        i,
                        tr("not provided", lang),
                        color=PALETTE["planned"],
                        fontsize=7.5,
                        ha="left",
                        va="center",
                        zorder=2,
                    )
                else:
                    is_oldest_nonzero = (i == oldest) and (count > 0)
                    color = PALETTE["bad"] if is_oldest_nonzero else main_hex
                    ax.barh(
                        i,
                        count,
                        height=0.58,
                        color=color,
                        zorder=3,
                    )
                    ax.text(
                        count + x_top * 0.015,
                        i,
                        _fmt_count(count, lang),
                        ha="left",
                        va="center",
                        fontsize=8.5,
                    )

            ax.set_yticks(list(range(n)))
            ax.set_yticklabels(bucket_labels)
            ax.set_ylim(n - 0.4, -0.6)
            ax.set_xlim(0.0, x_top)
            ax.xaxis.set_major_locator(MaxNLocator(integer=True, steps=[1, 2, 2.5, 5, 10]))
            ax.xaxis.set_major_formatter(_thousands_formatter(lang))
            ax.set_xlabel(tr("Open tickets", lang))
            return _save_and_close(fig, out_path)
        finally:
            plt.close(fig)


def hours_by_team(
    teams: Sequence[str],
    booked: Sequence[int | float | None],
    planned: Sequence[int | float | None],
    out_path: str | Path,
    *,
    main_colour: str | None = None,
    second_colour: str | None = None,
    lang: str = "en",
) -> Path:
    """Booked hours (first, main colour) next to planned hours (grey, reference) per team."""
    check_language(lang)
    main_hex, _ = check_colours(main_colour, second_colour)
    team_labels = _check_labels(teams, "teams")
    booked_vals = _check_non_negative(booked, "booked")
    planned_vals = _check_non_negative(planned, "planned")
    _check_same_length(("teams", team_labels), ("booked", booked_vals), ("planned", planned_vals))

    known = [v for v in booked_vals + planned_vals if v is not None]
    max_val = max(known) if known else 0.0
    y_top = max_val * 1.18 if max_val > 0 else 10.0

    n = len(team_labels)
    width = 0.36
    offset = width / 2

    with matplotlib.rc_context(_RC_STYLE):
        fig, ax = _new_figure()
        try:
            for i, (b_val, p_val) in enumerate(zip(booked_vals, planned_vals)):
                if b_val is None:
                    _draw_not_provided_vertical(ax, i - offset, y_top * 0.03, rotate=True, lang=lang)
                else:
                    ax.bar(
                        i - offset,
                        b_val,
                        width=width,
                        color=main_hex,
                        zorder=3,
                    )

                if p_val is None:
                    _draw_not_provided_vertical(ax, i + offset, y_top * 0.03, rotate=True, lang=lang)
                else:
                    ax.bar(
                        i + offset,
                        p_val,
                        width=width,
                        facecolor=PALETTE["planned"],
                        edgecolor="#666666",
                        hatch="//",
                        linewidth=0.6,
                        zorder=3,
                    )

            ax.set_xticks(list(range(n)))
            if n > 5 or any(len(lbl) > 14 for lbl in team_labels):
                ax.set_xticklabels(team_labels, rotation=20, ha="right", rotation_mode="anchor")
            else:
                ax.set_xticklabels(team_labels)
            ax.set_xlim(-0.6, (n - 1) + 0.6)
            ax.set_ylim(0.0, y_top)
            ax.yaxis.set_major_formatter(_thousands_formatter(lang))
            ax.set_ylabel(tr("Hours", lang))

            handles = [
                Patch(facecolor=main_hex, label=tr("Booked", lang)),
                Patch(facecolor=PALETTE["planned"], edgecolor="#666666", hatch="//", linewidth=0.6,
                      label=tr("Planned", lang)),
            ]
            ax.legend(
                handles=handles,
                frameon=False,
                loc="lower left",
                bbox_to_anchor=(0.0, 1.01),
                ncol=2,
                borderaxespad=0.0,
            )
            return _save_and_close(fig, out_path)
        finally:
            plt.close(fig)


def _check_known_shares(values: Sequence[float], name: str) -> list[float]:
    if values is None:
        raise ValueError(f"{name} must be a sequence, not None")
    raw = _as_non_empty_list(values, name)
    checked: list[float] = []
    for item in raw:
        if item is None:
            raise ValueError(f"{name} values must not be None")
        val = _check_fraction_value(item, name)
        assert val is not None
        checked.append(val)
    total = math.fsum(checked)
    if total > 1.0 + 1e-9:
        raise ValueError(f"{name} must add up to at most 1, got {total:.6g}")
    return checked


def _truncate_category_label(label: str) -> str:
    if len(label) > 28:
        return label[:27] + "\u2026"
    return label


def effort_pareto(
    categories: Sequence[str],
    hours_shares: Sequence[float],
    ticket_shares: Sequence[float],
    out_path: str | Path,
    *,
    main_colour: str | None = None,
    second_colour: str | None = None,
    lang: str = "en",
) -> Path:
    """Elapsed-time share and ticket share per category with a running-total Pareto line."""
    check_language(lang)
    main_hex, second_hex = check_colours(main_colour, second_colour)
    if categories is None:
        raise ValueError("categories must be a sequence, not None")
    cat_labels = _check_labels(categories, "categories")
    if len(cat_labels) > 11:
        raise ValueError(f"categories must have 1 to 11 items, got {len(cat_labels)}")
    h_vals = _check_known_shares(hours_shares, "hours_shares")
    t_vals = _check_known_shares(ticket_shares, "ticket_shares")
    _check_same_length(
        ("categories", cat_labels),
        ("hours_shares", h_vals),
        ("ticket_shares", t_vals),
    )

    display_labels = [_truncate_category_label(lbl) for lbl in cat_labels]
    n = len(display_labels)
    xs = list(range(n))
    width = 0.36
    offset = width / 2
    running_total = [min(1.0, math.fsum(h_vals[: i + 1])) for i in range(n)]

    with matplotlib.rc_context(_RC_STYLE):
        fig, ax = _new_figure()
        try:
            for i, (h_share, t_share) in enumerate(zip(h_vals, t_vals)):
                ax.bar(
                    i - offset,
                    h_share,
                    width=width,
                    color=main_hex,
                    zorder=3,
                )
                ax.bar(
                    i + offset,
                    t_share,
                    width=width,
                    color=second_hex,
                    zorder=3,
                )

            ax.plot(
                xs,
                running_total,
                color=PALETTE["target"],
                linestyle="-",
                linewidth=1.8,
                marker="o",
                markersize=4.5,
                clip_on=False,
                zorder=4,
            )

            ax.set_xticks(xs)
            if n > 5 or any(len(lbl) > 14 for lbl in display_labels):
                ax.set_xticklabels(display_labels, rotation=20, ha="right", rotation_mode="anchor")
            else:
                ax.set_xticklabels(display_labels)
            ax.set_xlim(-0.6, (n - 1) + 0.6)
            ax.set_ylim(0.0, 1.08)
            ax.set_yticks([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
            ax.spines["left"].set_bounds(0.0, 1.0)
            ax.yaxis.set_major_formatter(_percent_formatter(lang))
            ax.set_ylabel(tr("Share", lang))

            handles: list[Patch | Line2D] = [
                Patch(facecolor=main_hex, label=tr("Share of elapsed time", lang)),
                Patch(facecolor=second_hex, label=tr("Share of tickets", lang)),
                Line2D(
                    [0],
                    [0],
                    color=PALETTE["target"],
                    linestyle="-",
                    linewidth=1.8,
                    marker="o",
                    markersize=4.5,
                    label=tr("Running total of elapsed time", lang),
                ),
            ]
            ax.legend(
                handles=handles,
                frameon=False,
                loc="lower left",
                bbox_to_anchor=(0.0, 1.01),
                ncol=3,
                columnspacing=1.2,
                handletextpad=0.5,
                borderaxespad=0.0,
            )
            return _save_and_close(fig, out_path)
        finally:
            plt.close(fig)


def reassignment_cost(
    median_hours: Sequence[float | None],
    sla_met: Sequence[float | None],
    small: Sequence[bool],
    out_path: str | Path,
    *,
    main_colour: str | None = None,
    second_colour: str | None = None,
    lang: str = "en",
) -> Path:
    """Two-panel comparison of not reassigned vs reassigned tickets: median elapsed hours and SLA met."""
    check_language(lang)
    main_hex, second_hex = check_colours(main_colour, second_colour)
    if median_hours is None or sla_met is None or small is None:
        raise ValueError("median_hours, sla_met and small must be sequences, not None")
    hours_vals = _check_non_negative(median_hours, "median_hours")
    sla_vals = _check_fractions(sla_met, "sla_met")
    small_flags = _check_bools(small, "small")
    _check_same_length(
        ("median_hours", hours_vals),
        ("sla_met", sla_vals),
        ("small", small_flags),
    )
    if len(hours_vals) != 2:
        raise ValueError(
            f"reassignment_cost expects exactly 2 items (not reassigned, reassigned), got {len(hours_vals)}"
        )

    known_hours = [v for v in hours_vals if v is not None]
    max_hours = max(known_hours) if known_hours else 0.0
    y_top_hours = max_hours * 1.18 if max_hours > 0 else 10.0

    group_colours = (second_hex, main_hex)
    x_labels = [tr("Not reassigned", lang), tr("Reassigned", lang)]
    rotate_xticks = any(len(lbl) > 14 for lbl in x_labels)

    with matplotlib.rc_context(_RC_STYLE):
        fig, (ax_hours, ax_sla) = plt.subplots(
            1, 2, figsize=(FIG_WIDTH_IN, FIG_HEIGHT_IN), dpi=FIG_DPI
        )
        try:
            for ax in (ax_hours, ax_sla):
                ax.spines["top"].set_visible(False)
                ax.spines["right"].set_visible(False)
                ax.yaxis.grid(True, linestyle="-", linewidth=0.6, color="#E6E6E6")
                ax.xaxis.grid(False)
                ax.set_axisbelow(True)

            for i, (h_val, col) in enumerate(zip(hours_vals, group_colours)):
                if h_val is None:
                    _draw_not_provided_vertical(
                        ax_hours, i, y_top_hours * 0.03, rotate=False, lang=lang
                    )
                else:
                    ax_hours.bar(i, h_val, width=0.5, color=col, zorder=3)
                    ax_hours.text(
                        i,
                        h_val + y_top_hours * 0.02,
                        num(f"{h_val:,.1f}", lang),
                        ha="center",
                        va="bottom",
                        fontsize=8.5,
                    )

            ax_hours.set_xticks([0, 1])
            if rotate_xticks:
                ax_hours.set_xticklabels(x_labels, rotation=20, ha="right", rotation_mode="anchor")
            else:
                ax_hours.set_xticklabels(x_labels)
            ax_hours.set_xlim(-0.6, 1.6)
            ax_hours.set_ylim(0.0, y_top_hours)
            ax_hours.yaxis.set_major_formatter(_thousands_formatter(lang))
            ax_hours.set_ylabel(tr("Median elapsed time (hours)", lang))

            for i, (s_val, is_sm, col) in enumerate(zip(sla_vals, small_flags, group_colours)):
                if s_val is None:
                    _draw_not_provided_vertical(ax_sla, i, 0.03, rotate=False, lang=lang)
                else:
                    if is_sm:
                        ax_sla.bar(
                            i,
                            s_val,
                            width=0.5,
                            facecolor=_with_alpha(col, 0.32),
                            edgecolor=col,
                            hatch="///",
                            linewidth=0.8,
                            zorder=3,
                        )
                    else:
                        ax_sla.bar(i, s_val, width=0.5, color=col, zorder=3)
                    ax_sla.text(
                        i,
                        s_val + 0.02,
                        num(f"{s_val * 100:.0f}%", lang),
                        ha="center",
                        va="bottom",
                        fontsize=8.5,
                    )

            ax_sla.set_xticks([0, 1])
            if rotate_xticks:
                ax_sla.set_xticklabels(x_labels, rotation=20, ha="right", rotation_mode="anchor")
            else:
                ax_sla.set_xticklabels(x_labels)
            ax_sla.set_xlim(-0.6, 1.6)
            ax_sla.set_ylim(0.0, 1.14)
            ax_sla.set_yticks([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
            ax_sla.spines["left"].set_bounds(0.0, 1.0)
            ax_sla.yaxis.set_major_formatter(_percent_formatter(lang))
            ax_sla.set_ylabel(tr("Resolution SLA met", lang))

            if any(small_flags):
                legend_col = main_hex if (small_flags[1] or not small_flags[0]) else second_hex
                handle = Patch(
                    facecolor=_with_alpha(legend_col, 0.32),
                    edgecolor=legend_col,
                    hatch="///",
                    linewidth=0.8,
                    label=tr("small sample", lang),
                )
                ax_sla.legend(
                    handles=[handle],
                    frameon=False,
                    loc="lower right",
                    bbox_to_anchor=(1.0, 1.01),
                    borderaxespad=0.0,
                )

            return _save_and_close(fig, out_path)
        finally:
            plt.close(fig)
