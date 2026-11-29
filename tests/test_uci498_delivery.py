"""Real-log delivery checks on the public UCI 498 dataset against published `delivery-analytics` figures."""
from __future__ import annotations

import csv
import math
from datetime import datetime
from pathlib import Path

import pytest

from servicebrief.figures import load, period_figures, rate_value
from servicebrief.readers import uci498

REPO_ROOT = Path(__file__).resolve().parents[1]
UCI_ZIP = REPO_ROOT / "data" / "uci498" / "uci498.zip"
PUBLISHED_CSV = REPO_ROOT / "tests" / "data" / "delivery_analytics_effort_by_category.csv"
# delivery-analytics (scripts/02_economics.py, driver_table) keeps categories with at least 30 tickets and works out
# its shares over those only; the report's shares are over all resolved tickets (checked separately below).
PUBLISHED_MIN_TICKETS = 30


def _published_universe(category_effort: dict) -> tuple[int, float]:
    kept = [v for v in category_effort.values() if v["tickets"] >= PUBLISHED_MIN_TICKETS]
    return sum(v["tickets"] for v in kept), math.fsum(v["hours_total"] for v in kept)

pytestmark = pytest.mark.skipif(
    not UCI_ZIP.is_file(),
    reason="data/uci498/uci498.zip is missing (public UCI 498 log is not stored in git)",
)


@pytest.fixture(scope="module")
def uci498_figures(tmp_path_factory: pytest.TempPathFactory) -> dict:
    common_csv = tmp_path_factory.mktemp("uci498_delivery") / "uci498_common.csv"
    rows, _rejects, _names = uci498.read(UCI_ZIP)
    uci498.write(rows, common_csv)
    df, raw = load(common_csv)
    return period_figures(
        df,
        raw,
        uci498.CLIENT,
        datetime(2000, 1, 1),
        datetime(2100, 1, 1),
        with_backlog_start=False,
    )


def _read_published_rows() -> list[dict[str, str]]:
    with open(PUBLISHED_CSV, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_uci498_category_effort_matches_published_csv(uci498_figures: dict):
    category_effort = uci498_figures["category_effort"]
    total_resolved = uci498_figures["resolved"]
    all_hours_total = uci498_figures["quick_long"]["all_hours_total"]
    assert math.isclose(
        all_hours_total,
        math.fsum(v["hours_total"] for v in category_effort.values()),
        rel_tol=1e-9,
        abs_tol=1e-9,
    )

    published_rows = _read_published_rows()
    assert len(published_rows) > 0
    # the published file holds exactly the categories with 30 or more tickets
    assert {r["category"] for r in published_rows} == {
        k for k, v in category_effort.items() if v["tickets"] >= PUBLISHED_MIN_TICKETS}
    total_resolved, all_hours_total = _published_universe(category_effort)

    for row in published_rows:
        cat = row["category"]
        assert cat in category_effort, f"missing category {cat!r} in category_effort"
        ours = category_effort[cat]

        exp_tickets = int(row["tickets"])
        exp_median_h = float(row["median_h"])
        exp_total_h = float(row["total_h"])
        exp_sla_rate = float(row["sla_rate"])
        exp_vol_share = float(row["vol_share"])
        exp_effort_share = float(row["effort_share"])

        assert ours["tickets"] == exp_tickets, f"{cat}: tickets {ours['tickets']} != {exp_tickets}"

        ours_median_h = ours["hours"]["median"]
        assert ours_median_h is not None
        assert abs(ours_median_h - exp_median_h) <= 0.05, (
            f"{cat}: median hours {ours_median_h} vs {exp_median_h}"
        )

        assert abs(ours["hours_total"] - exp_total_h) <= 1.0, (
            f"{cat}: total hours {ours['hours_total']} vs {exp_total_h}"
        )

        ours_sla_rate = rate_value(ours["sla"])
        assert ours_sla_rate is not None
        assert abs(ours_sla_rate - exp_sla_rate) <= 0.005, (
            f"{cat}: SLA rate {ours_sla_rate} vs {exp_sla_rate}"
        )

        ours_vol_share = ours["tickets"] / total_resolved
        assert abs(ours_vol_share - exp_vol_share) <= 0.0005, (
            f"{cat}: volume share {ours_vol_share} vs {exp_vol_share}"
        )

        ours_effort_share = ours["hours_total"] / all_hours_total
        assert abs(ours_effort_share - exp_effort_share) <= 0.0005, (
            f"{cat}: effort share {ours_effort_share} vs {exp_effort_share}"
        )


def test_uci498_top_10_categories_headline_shares(uci498_figures: dict):
    category_effort = uci498_figures["category_effort"]
    total_resolved = uci498_figures["resolved"]
    all_hours_total = uci498_figures["quick_long"]["all_hours_total"]

    total_resolved, all_hours_total = _published_universe(category_effort)
    top_10 = sorted(
        category_effort.values(),
        key=lambda item: item["hours_total"],
        reverse=True,
    )[:10]
    assert len(top_10) == 10

    top_10_ticket_pct = sum(item["tickets"] for item in top_10) / total_resolved * 100.0
    top_10_hours_pct = math.fsum(item["hours_total"] for item in top_10) / all_hours_total * 100.0

    assert abs(top_10_ticket_pct - 69.0) <= 0.55, (
        f"top 10 ticket share {top_10_ticket_pct:.2f}% outside 69% +/- 0.55 pts"
    )
    assert abs(top_10_hours_pct - 79.0) <= 0.55, (
        f"top 10 elapsed-time share {top_10_hours_pct:.2f}% outside 79% +/- 0.55 pts"
    )


def test_uci498_report_view_over_all_tickets(uci498_figures: dict):
    """The report's own view (delivery.hours_view) on the real log: shares over ALL resolved tickets."""
    from servicebrief import delivery
    v = delivery.hours_view(uci498_figures)
    ce = uci498_figures["category_effort"]
    assert sum(r["tickets"] for r in v["rows"]) == uci498_figures["resolved"] == sum(c["tickets"] for c in ce.values())
    top = sorted(ce.items(), key=lambda kv: (-kv[1]["hours_total"], kv[0]))[:10]
    assert [r["category"] for r in v["rows"][:10]] == [k for k, _ in top]
    assert v["rows"][-1]["category"] == delivery.OTHER
    assert v["top"]["ticket_share"] == pytest.approx(sum(c["tickets"] for _, c in top) / uci498_figures["resolved"])
    # a little below the published 69 % / 79 %, which leave out the categories with under 30 tickets
    assert 0.67 < v["top"]["ticket_share"] < 0.69 and 0.77 < v["top"]["hours_share"] < 0.79
    ra = v["reassignment"]
    assert ra["re"]["hours_share"] == pytest.approx(0.73, abs=0.0055)  # published: 73 % of elapsed hours
