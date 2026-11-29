"""Tests for tools/make_demo_data.py against format rules, answer key, and realistic patterns."""
from __future__ import annotations

import csv
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import statistics

import pytest

from servicebrief.ticket_format import COLUMNS, check_file, parse_datetime
from tools.make_demo_data import (
    CLIENTS,
    EXPORT_TIME,
    SLA_TARGETS_SECONDS,
    main,
    swiss_holidays,
)


@pytest.fixture(scope="module")
def demo_run(tmp_path_factory):
    """Generate a fast 13-month dataset (--scale 0.2) once for pattern and consistency checks."""
    out_dir = tmp_path_factory.mktemp("demo_data")
    rc = main(["--out", str(out_dir), "--seed", "7", "--months", "13", "--scale", "0.2"])
    assert rc == 0

    tickets_path = out_dir / "tickets.csv"
    answer_key_path = out_dir / "answer_key.json"
    staff_names_path = out_dir / "staff_names.txt"
    readme_path = out_dir / "README.md"

    with open(tickets_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    answer_key = json.loads(answer_key_path.read_text(encoding="utf-8"))
    staff_names = [
        line.strip()
        for line in staff_names_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    readme_text = readme_path.read_text(encoding="utf-8")

    return {
        "out_dir": out_dir,
        "tickets_path": tickets_path,
        "rows": rows,
        "answer_key": answer_key,
        "staff_names": staff_names,
        "readme": readme_text,
    }


def _median(values: list[float]) -> float:
    assert values, "expected non-empty sample for median"
    return statistics.median(values)


def test_files_exist_and_check_file_has_zero_problems(demo_run):
    out_dir: Path = demo_run["out_dir"]
    for name in ("tickets.csv", "answer_key.json", "staff_names.txt", "README.md"):
        p = out_dir / name
        assert p.is_file(), f"missing output file {name}"
        assert p.stat().st_size > 0, f"empty output file {name}"

    assert check_file(demo_run["tickets_path"]) == []

    # 20 fictional staff names per client team = 60 unique names
    staff_names = demo_run["staff_names"]
    assert len(staff_names) == 60
    assert len(set(staff_names)) == 60
    assert "made-up" in demo_run["readme"].lower() or "fictional" in demo_run["readme"].lower()
    assert "7" in demo_run["readme"]


def test_same_seed_is_byte_identical_and_different_seed_differs(tmp_path):
    dir_a = tmp_path / "seed_11_a"
    dir_b = tmp_path / "seed_11_b"
    dir_c = tmp_path / "seed_12"

    assert main(["--out", str(dir_a), "--seed", "11", "--months", "3", "--scale", "0.1"]) == 0
    assert main(["--out", str(dir_b), "--seed", "11", "--months", "3", "--scale", "0.1"]) == 0
    assert main(["--out", str(dir_c), "--seed", "12", "--months", "3", "--scale", "0.1"]) == 0

    for fname in ("tickets.csv", "answer_key.json", "staff_names.txt", "README.md"):
        assert (dir_a / fname).read_bytes() == (dir_b / fname).read_bytes(), f"{fname} differed for same seed"

    assert (dir_a / "tickets.csv").read_bytes() != (dir_c / "tickets.csv").read_bytes()
    assert (dir_a / "answer_key.json").read_bytes() != (dir_c / "answer_key.json").read_bytes()
    assert check_file(dir_a / "tickets.csv") == []
    assert check_file(dir_c / "tickets.csv") == []


def test_answer_key_matches_simple_csv_recount(demo_run):
    rows = demo_run["rows"]
    answer_key = demo_run["answer_key"]
    months = answer_key["months"]
    assert months[0] == "2025-11"
    assert months[-1] == "2026-11"
    assert len(months) == 13

    recount = {
        c["name"]: {
            m: {
                "opened": 0,
                "cancelled": 0,
                "total_rows": 0,
                "by_priority": {"P1": 0, "P2": 0, "P3": 0, "P4": 0},
                "by_type": {"incident": 0, "request": 0, "change": 0, "problem": 0},
            }
            for m in months
        }
        for c in CLIENTS
    }

    for row in rows:
        month_key = row["opened_at"][:7]
        bucket = recount[row["client"]][month_key]
        bucket["total_rows"] += 1
        if row["status"] == "cancelled":
            bucket["cancelled"] += 1
        else:
            bucket["opened"] += 1
            bucket["by_priority"][row["priority"]] += 1
            bucket["by_type"][row["type"]] += 1

    assert answer_key["clients"] == recount


def test_client_volumes_ticket_ids_and_export_cutoff(demo_run):
    rows = demo_run["rows"]
    by_client: dict[str, int] = {}
    prefix_map = {"incident": "INC", "request": "REQ", "change": "CHG", "problem": "PRB"}

    for r in rows:
        by_client[r["client"]] = by_client.get(r["client"], 0) + 1
        tid = r["ticket_id"]
        assert tid.startswith(prefix_map[r["type"]])
        assert tid[3:].isdigit() and len(tid[3:]) == 7

        if r["status"] in {"open", "in_progress", "on_hold"}:
            assert r["resolved_at"] == ""
            assert r["closed_at"] == ""
            assert r["sla_resolution_met"] == ""
        elif r["status"] in {"resolved", "closed"}:
            assert parse_datetime(r["resolved_at"]) <= EXPORT_TIME
            if r["status"] == "closed":
                assert parse_datetime(r["closed_at"]) <= EXPORT_TIME

    # Three distinct client sizes (~250, ~600, ~1,400 per month before scale)
    c_small, c_med, c_large = [c["name"] for c in CLIENTS]
    assert by_client[c_small] < by_client[c_med] < by_client[c_large]
    assert 1.8 <= (by_client[c_med] / by_client[c_small]) <= 3.1
    assert 1.8 <= (by_client[c_large] / by_client[c_med]) <= 3.0


def test_weekday_intraday_holiday_and_seasonal_patterns(demo_run):
    rows = demo_run["rows"]
    holidays = swiss_holidays(2025) | swiss_holidays(2026)

    # Count every calendar date in the 13-month span
    day_counts: dict[date, int] = {}
    cur = date(2025, 11, 1)
    end = date(2026, 11, 30)
    while cur <= end:
        day_counts[cur] = 0
        cur += timedelta(days=1)

    weekday_office = 0
    weekday_total = 0
    night_total = 0
    night_monitoring = 0
    day_total = 0
    day_monitoring = 0

    for r in rows:
        dt = parse_datetime(r["opened_at"])
        d = dt.date()
        day_counts[d] += 1
        if d.weekday() < 5 and d not in holidays:
            weekday_total += 1
            if 8 <= dt.hour < 17:
                weekday_office += 1
        if dt.hour < 6 or dt.hour >= 22:
            night_total += 1
            if r["channel"] == "monitoring":
                night_monitoring += 1
        elif 8 <= dt.hour < 17:
            day_total += 1
            if r["channel"] == "monitoring":
                day_monitoring += 1

    # Office hours 08:00-17:00 peak on weekdays
    assert (weekday_office / weekday_total) > 0.70

    # Monitoring alerts arrive at night at a much higher share than during office hours
    assert night_monitoring > 0
    assert (night_monitoring / night_total) > (day_monitoring / day_total) * 3

    # Monday > Wednesday on average, and weekends much lower than weekdays
    mondays = [cnt for d, cnt in day_counts.items() if d.weekday() == 0 and d not in holidays]
    wednesdays = [cnt for d, cnt in day_counts.items() if d.weekday() == 2 and d not in holidays]
    weekends = [cnt for d, cnt in day_counts.items() if d.weekday() >= 5]
    weekday_holidays = [cnt for d, cnt in day_counts.items() if d.weekday() < 5 and d in holidays]
    normal_weekdays = [cnt for d, cnt in day_counts.items() if d.weekday() < 5 and d not in holidays]

    assert statistics.mean(mondays) > statistics.mean(wednesdays)
    assert statistics.mean(weekends) < statistics.mean(normal_weekdays) * 0.20
    assert statistics.mean(weekday_holidays) < statistics.mean(normal_weekdays) * 0.25

    # Summer (July-August) lower than baseline autumn/winter normal weekdays; January spike higher
    summer_wd = [cnt for d, cnt in day_counts.items() if d.month in (7, 8) and d.weekday() < 5 and d not in holidays]
    baseline_wd = [
        cnt for d, cnt in day_counts.items()
        if (d.year, d.month) in {(2025, 11), (2026, 2), (2026, 10), (2026, 11)}
        and d.weekday() < 5 and d not in holidays
    ]
    jan_wd = [
        cnt for d, cnt in day_counts.items()
        if (d.year, d.month) == (2026, 1) and d.weekday() < 5 and d not in holidays
    ]
    assert statistics.mean(summer_wd) < statistics.mean(baseline_wd) * 0.93
    assert statistics.mean(jan_wd) > statistics.mean(baseline_wd) * 1.07


def test_types_priorities_channels_and_groups(demo_run):
    rows = demo_run["rows"]
    n = len(rows)

    type_counts = {t: 0 for t in ("incident", "request", "change", "problem")}
    inc_prio = {"P1": 0, "P2": 0, "P3": 0, "P4": 0}
    req_prio = {"P1": 0, "P2": 0, "P3": 0, "P4": 0}
    channels_by_client: dict[str, dict[str, int]] = {c["name"]: {} for c in CLIENTS}
    groups_seen: set[str] = set()

    for r in rows:
        type_counts[r["type"]] += 1
        if r["type"] == "incident":
            inc_prio[r["priority"]] += 1
        elif r["type"] == "request":
            req_prio[r["priority"]] += 1
        ch_map = channels_by_client[r["client"]]
        ch_map[r["channel"]] = ch_map.get(r["channel"], 0) + 1
        groups_seen.add(r["assignment_group"])

    assert 0.48 <= (type_counts["incident"] / n) <= 0.62
    assert 0.33 <= (type_counts["request"] / n) <= 0.46
    assert 0.02 <= (type_counts["change"] / n) <= 0.07
    assert 0.004 <= (type_counts["problem"] / n) <= 0.025

    inc_total = type_counts["incident"]
    assert 0.004 <= (inc_prio["P1"] / inc_total) <= 0.035
    assert 0.04 <= (inc_prio["P2"] / inc_total) <= 0.13
    assert 0.43 <= (inc_prio["P3"] / inc_total) <= 0.60
    assert 0.32 <= (inc_prio["P4"] / inc_total) <= 0.47

    req_total = type_counts["request"]
    assert ((req_prio["P3"] + req_prio["P4"]) / req_total) > 0.95

    # Channel mix differs by client (Veltora phone-heavy vs Lindenquell portal-heavy)
    veltora_ch = channels_by_client["Veltora Metallbau AG"]
    linden_ch = channels_by_client["Lindenquell Versand GmbH"]
    assert (veltora_ch.get("phone", 0) / sum(veltora_ch.values())) > (
        linden_ch.get("phone", 0) / sum(linden_ch.values())
    )
    assert (linden_ch.get("portal", 0) / sum(linden_ch.values())) > (
        veltora_ch.get("portal", 0) / sum(veltora_ch.values())
    )

    allowed_groups = {
        "Service Desk", "2nd Level", "Network Team", "Workplace", "Security", "Application Support"
    }
    assert groups_seen <= allowed_groups
    assert len(groups_seen) == len(allowed_groups)


def test_categories_pareto_skew_and_midyear_new_category(demo_run):
    rows = demo_run["rows"]
    cat_counts: dict[str, int] = {}
    cat_hours: dict[str, float] = {}
    subcats_seen: set[str] = set()

    before_may_new = 0
    from_may_new = 0

    for r in rows:
        if r["category"] == "Warehouse App":
            assert r["client"] == "Lindenquell Versand GmbH"
            if r["opened_at"][:7] < "2026-05":
                before_may_new += 1
            else:
                from_may_new += 1

        if r["category"]:
            cat_counts[r["category"]] = cat_counts.get(r["category"], 0) + 1
            if r["subcategory"]:
                subcats_seen.add(r["subcategory"])
            if r["resolved_at"] and r["status"] != "cancelled":
                hrs = (parse_datetime(r["resolved_at"]) - parse_datetime(r["opened_at"])).total_seconds() / 3600.0
                cat_hours[r["category"]] = cat_hours.get(r["category"], 0.0) + hrs
        else:
            assert r["subcategory"] == ""

    assert len(cat_counts) >= 12
    assert len(subcats_seen) >= 25
    assert before_may_new == 0
    assert from_may_new >= 20

    # Volume concentration: top 4 categories hold > 50% of categorised tickets
    total_categorised = sum(cat_counts.values())
    top4_share = sum(sorted(cat_counts.values(), reverse=True)[:4]) / total_categorised
    assert top4_share > 0.50

    # Pareto effort skew: slow categories hold a much higher share of elapsed hours than ticket count
    slow_cats = {"Software install", "Hardware", "Onboarding", "Offboarding"}
    resolved_cat_counts: dict[str, int] = {}
    for r in rows:
        if r["category"] and r["resolved_at"] and r["status"] != "cancelled":
            resolved_cat_counts[r["category"]] = resolved_cat_counts.get(r["category"], 0) + 1

    slow_ticket_share = sum(resolved_cat_counts.get(c, 0) for c in slow_cats) / sum(resolved_cat_counts.values())
    slow_hour_share = sum(cat_hours.get(c, 0.0) for c in slow_cats) / sum(cat_hours.values())
    assert slow_hour_share > slow_ticket_share * 1.6


def test_resolution_skew_reassignment_fcr_and_reopens(demo_run):
    rows = demo_run["rows"]
    resolved_rows = [r for r in rows if r["status"] in {"resolved", "closed"}]
    assert len(resolved_rows) > 1000

    res_hours: list[float] = []
    inc_hours: list[float] = []
    req_hours: list[float] = []
    prio_hours: dict[str, list[float]] = {"P1": [], "P2": [], "P3": [], "P4": []}
    reassigned_hours: list[float] = []
    not_reassigned_hours: list[float] = []
    reassigned_sla: list[bool] = []
    not_reassigned_sla: list[bool] = []

    known_reassign = 0
    reassigned_count = 0
    reopen_positive = 0
    sd_direct_fcr_known: list[bool] = []

    for r in resolved_rows:
        hrs = (parse_datetime(r["resolved_at"]) - parse_datetime(r["opened_at"])).total_seconds() / 3600.0
        res_hours.append(hrs)
        prio_hours[r["priority"]].append(hrs)
        if r["type"] == "incident":
            inc_hours.append(hrs)
        elif r["type"] == "request":
            req_hours.append(hrs)

        if r["reassignment_count"] != "":
            known_reassign += 1
            hops = int(r["reassignment_count"])
            if hops >= 1:
                reassigned_count += 1
                reassigned_hours.append(hrs)
                reassigned_sla.append(r["sla_resolution_met"] == "true")
            else:
                not_reassigned_hours.append(hrs)
                not_reassigned_sla.append(r["sla_resolution_met"] == "true")

        if int(r["reopen_count"]) >= 1:
            reopen_positive += 1

        if r["first_contact_resolution"] == "true":
            assert r["assignment_group"] == "Service Desk"
            assert r["reassignment_count"] == "0"

        if (
            r["assignment_group"] == "Service Desk"
            and r["reassignment_count"] == "0"
            and r["first_contact_resolution"] in {"true", "false"}
        ):
            sd_direct_fcr_known.append(r["first_contact_resolution"] == "true")

    under_1h_share = sum(1 for h in res_hours if h < 1.0) / len(res_hours)
    over_72h_share = sum(1 for h in res_hours if h >= 72.0) / len(res_hours)
    assert 0.24 <= under_1h_share <= 0.43
    assert 0.24 <= over_72h_share <= 0.43

    # Requests slower than incidents; P1 fastest
    assert _median(req_hours) > _median(inc_hours)
    assert _median(prio_hours["P1"]) < _median(prio_hours["P2"]) < _median(prio_hours["P3"])

    # Reassignment rate ~40-50%, higher median resolution time and more SLA breaches
    reassign_rate = reassigned_count / known_reassign
    assert 0.36 <= reassign_rate <= 0.54
    assert _median(reassigned_hours) > _median(not_reassigned_hours) * 4
    assert (sum(reassigned_sla) / len(reassigned_sla)) < (sum(not_reassigned_sla) / len(not_reassigned_sla))

    # Most non-reassigned Service Desk resolutions are FCR
    assert (sum(sd_direct_fcr_known) / len(sd_direct_fcr_known)) > 0.65

    # Reopens ~3-5%
    reopen_rate = reopen_positive / len(resolved_rows)
    assert 0.02 <= reopen_rate <= 0.07


def test_sla_targets_bad_months_and_backlog_ageing(demo_run):
    rows = demo_run["rows"]
    profiles = demo_run["answer_key"]["client_profiles"]

    bad_months = {c: info["bad_month"] for c, info in profiles.items()}
    assert len(set(bad_months.values())) == 3  # Different bad month for each client

    normal_res_sla: list[bool] = []
    normal_resp_sla: list[bool] = []
    sla_by_client_month: dict[tuple[str, str], list[bool]] = {}

    for r in rows:
        if r["status"] == "cancelled":
            continue
        opened_dt = parse_datetime(r["opened_at"])
        resp_target_s, res_target_s = SLA_TARGETS_SECONDS[r["priority"]]

        if r["resolved_at"]:
            resolved_dt = parse_datetime(r["resolved_at"])
            expected_res = "true" if (resolved_dt - opened_dt).total_seconds() <= res_target_s else "false"
            assert r["sla_resolution_met"] == expected_res

            res_month = r["resolved_at"][:7]
            sla_by_client_month.setdefault((r["client"], res_month), []).append(expected_res == "true")
            if res_month != bad_months[r["client"]] and r["opened_at"][:7] != bad_months[r["client"]]:
                normal_res_sla.append(expected_res == "true")

        if r["first_response_at"] and r["sla_response_met"] != "":
            resp_dt = parse_datetime(r["first_response_at"])
            expected_resp = "true" if (resp_dt - opened_dt).total_seconds() <= resp_target_s else "false"
            assert r["sla_response_met"] == expected_resp
            if r["opened_at"][:7] != bad_months[r["client"]]:
                normal_resp_sla.append(expected_resp == "true")

    # Normal SLA attainment lands around 80-92%
    assert 0.80 <= (sum(normal_res_sla) / len(normal_res_sla)) <= 0.92
    assert 0.80 <= (sum(normal_resp_sla) / len(normal_resp_sla)) <= 0.92

    # Each client's bad month has a burst on incident_date, lower SLA rate, and higher month-end backlog
    month_ends = {
        "2026-02": datetime(2026, 2, 28, 23, 59, 59),
        "2026-03": datetime(2026, 3, 31, 23, 59, 59),
        "2026-05": datetime(2026, 5, 31, 23, 59, 59),
        "2026-06": datetime(2026, 6, 30, 23, 59, 59),
        "2026-08": datetime(2026, 8, 31, 23, 59, 59),
        "2026-09": datetime(2026, 9, 30, 23, 59, 59),
    }
    prev_month = {"2026-03": "2026-02", "2026-06": "2026-05", "2026-09": "2026-08"}

    def backlog_at(client_name: str, cutoff: datetime) -> int:
        count = 0
        for r in rows:
            if r["client"] != client_name or r["status"] == "cancelled":
                continue
            op = parse_datetime(r["opened_at"])
            if op <= cutoff:
                if not r["resolved_at"] or parse_datetime(r["resolved_at"]) > cutoff:
                    count += 1
        return count

    for client_name, bad_m in bad_months.items():
        bad_vals = sla_by_client_month[(client_name, bad_m)]
        other_vals = [
            v
            for (c, m), vals in sla_by_client_month.items()
            if c == client_name and m != bad_m
            for v in vals
        ]
        assert (sum(bad_vals) / len(bad_vals)) < (sum(other_vals) / len(other_vals)) - 0.10

        inc_day = profiles[client_name]["major_incident_date"]
        inc_cat = profiles[client_name]["major_incident_category"]
        burst_p1_p2 = [
            r for r in rows
            if r["client"] == client_name
            and r["opened_at"].startswith(inc_day)
            and r["category"] == inc_cat
            and r["priority"] in {"P1", "P2"}
        ]
        assert len(burst_p1_p2) >= 4

        assert backlog_at(client_name, month_ends[bad_m]) > backlog_at(client_name, month_ends[prev_month[bad_m]])

    # Backlog at export time exists and contains tickets aged over 30 days (>720 hours)
    open_at_export = [r for r in rows if r["status"] in {"open", "in_progress", "on_hold"}]
    assert len(open_at_export) >= 15
    aged_over_30d = [
        r for r in open_at_export
        if (EXPORT_TIME - parse_datetime(r["opened_at"])).total_seconds() > 30 * 86400
    ]
    assert len(aged_over_30d) >= 1


def test_blanks_cancelled_german_mix_and_seeded_name_leaks(demo_run):
    rows = demo_run["rows"]
    n = len(rows)
    staff_names = demo_run["staff_names"]
    leak_ids = set(demo_run["answer_key"]["seeded_name_leaks"])

    assert len(leak_ids) >= 5
    assert 0.0015 <= (len(leak_ids) / n) <= 0.012

    cat_blanks = sum(1 for r in rows if r["category"] == "")
    reassign_blanks = sum(1 for r in rows if r["reassignment_count"] == "")
    cancelled_count = sum(1 for r in rows if r["status"] == "cancelled")

    responded_rows = [r for r in rows if r["first_response_at"] != ""]
    resp_sla_blanks = sum(1 for r in responded_rows if r["sla_response_met"] == "")

    assert 0.008 <= (cat_blanks / n) <= 0.04
    assert 0.008 <= (reassign_blanks / n) <= 0.04
    assert 0.008 <= (resp_sla_blanks / len(responded_rows)) <= 0.04
    assert 0.004 <= (cancelled_count / n) <= 0.022

    # Lindenquell Versand GmbH never fills first_contact_resolution; other two clients have ~2% blanks on resolved
    linden_rows = [r for r in rows if r["client"] == "Lindenquell Versand GmbH"]
    assert all(r["first_contact_resolution"] == "" for r in linden_rows)

    other_resolved = [
        r for r in rows
        if r["client"] != "Lindenquell Versand GmbH" and r["status"] in {"resolved", "closed"}
    ]
    fcr_blanks = sum(1 for r in other_resolved if r["first_contact_resolution"] == "")
    assert 0.006 <= (fcr_blanks / len(other_resolved)) <= 0.045

    # Mixed German/English descriptions appear for Veltora Metallbau AG
    german_markers = ("Passwort", "Postfach", "Arbeitsplatz", "Drucker", "Konto", "Eintritt", "Zertifikat")
    veltora_descs = [r["short_description"] for r in rows if r["client"] == "Veltora Metallbau AG"]
    de_hits = sum(1 for d in veltora_descs if any(tok in d for tok in german_markers))
    en_hits = sum(1 for d in veltora_descs if not any(tok in d for tok in german_markers))
    assert de_hits > 30 and en_hits > 30

    # Every seeded leak ticket contains a staff name from staff_names.txt, and non-leak tickets do not
    found_leaks: set[str] = set()
    for r in rows:
        desc = r["short_description"]
        has_staff_name = any(name in desc for name in staff_names)
        if r["ticket_id"] in leak_ids:
            assert has_staff_name, f"seeded leak {r['ticket_id']} missing staff name in '{desc}'"
            found_leaks.add(r["ticket_id"])
        else:
            assert not has_staff_name, f"unexpected staff name leak in {r['ticket_id']}: '{desc}'"

    assert found_leaks == leak_ids
