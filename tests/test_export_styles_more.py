"""Tests for TOPdesk, Freshservice and Zendesk export styles (tools/export_styles.py)."""
from __future__ import annotations

import csv
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re

import pytest

from servicebrief.ticket_format import parse_datetime
from tools.export_styles import (
    CALLER_NAMES_BY_CLIENT,
    write_freshservice_export,
    write_topdesk_export,
    write_zendesk_export,
)
from tools.make_demo_data import SLA_TARGETS_SECONDS, STAFF_NAMES_BY_CLIENT, main

EXPECTED_TOPDESK_HEADER = [
    "Incident number",
    "Call type",
    "Branch",
    "Caller",
    "Operator group",
    "Operator",
    "Category",
    "Subcategory",
    "Priority",
    "Impact",
    "Urgency",
    "Status",
    "Entry type",
    "Brief description",
    "Call date",
    "Target date",
    "Response date",
    "Completed date",
    "Closed date",
    "Number of reassignments",
    "Reopened",
]
EXPECTED_TOPDESK_MAP_HEADER = ["Incident number", "client", "ticket_id"]

EXPECTED_FRESHSERVICE_HEADER = [
    "Ticket Id",
    "Subject",
    "Type",
    "Status",
    "Priority",
    "Source",
    "Department",
    "Requester Name",
    "Requester Email",
    "Agent",
    "Group",
    "Category",
    "Sub-Category",
    "Created Date",
    "Due by Time",
    "First Responded Time",
    "Resolved Time",
    "Closed Time",
    "Resolution Status",
    "First Response Status",
    "Agent interactions",
    "Tags",
]
EXPECTED_FRESHSERVICE_MAP_HEADER = ["Ticket Id", "client", "ticket_id"]

EXPECTED_ZENDESK_HEADER = [
    "ID",
    "Requester",
    "Requester email",
    "Organization",
    "Subject",
    "Status",
    "Priority",
    "Ticket type",
    "Via",
    "Group",
    "Assignee",
    "Created at",
    "Updated at",
    "Solved at",
    "First reply time in minutes",
    "Full resolution time in minutes",
    "Reopens",
    "Group stations",
    "Tags",
]
EXPECTED_ZENDESK_MAP_HEADER = ["ID", "client", "ticket_id"]

TOPDESK_TYPE_TO_COMMON = {
    "Incident": "incident",
    "Request": "request",
    "Change": "change",
    "Problem": "problem",
}
TOPDESK_PRIORITY_TO_COMMON = {
    "P1 - Critical": "P1",
    "P2 - High": "P2",
    "P3 - Normal": "P3",
    "P4 - Low": "P4",
}
TOPDESK_LEVEL_NUM = {"High": 1, "Medium": 2, "Low": 3}
TOPDESK_STATUS_TO_COMMON = {
    "Registered": "open",
    "In progress": "in_progress",
    "Waiting for user": "on_hold",
    "Completed": "resolved",
    "Closed": "closed",
    "Cancelled": "cancelled",
}
TOPDESK_ENTRY_TO_CHANNEL = {
    "Telephone": "phone",
    "Email": "email",
    "Self-Service Portal": "portal",
    "Chat": "chat",
    "Walk-in": "walk-in",
    "Monitoring": "monitoring",
    "Other": "other",
}

FS_PREFIX_BY_TYPE = {"incident": "INC", "request": "SR", "change": "CHN", "problem": "PRB"}
FS_TYPE_TO_COMMON = {
    "Incident": "incident",
    "Service Request": "request",
    "Change": "change",
    "Problem": "problem",
}
FS_PRIORITY_TO_COMMON = {"Urgent": "P1", "High": "P2", "Medium": "P3", "Low": "P4"}
FS_SOURCE_TO_CHANNEL = {
    "Phone": "phone",
    "Email": "email",
    "Portal": "portal",
    "Chat": "chat",
    "Walkup": "walk-in",
    "Monitoring": "monitoring",
    "Other": "other",
}
FS_SLA_TO_BOOL = {"Within SLA": "true", "SLA Violated": "false", "": ""}

ZD_PRIORITY_TO_COMMON = {"urgent": "P1", "high": "P2", "normal": "P3", "low": "P4"}
ZD_TYPE_TO_COMMON = {
    "incident": "incident",
    "question": "request",
    "task": "change",
    "problem": "problem",
}
ZD_VIA_TO_CHANNEL = {
    "Phone call (incoming)": "phone",
    "Mail": "email",
    "Web form": "portal",
    "Chat": "chat",
    "Walk-in": "walk-in",
    "Api": "monitoring",
    "Other": "other",
}

TOPDESK_DT_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{4}) (\d{2}):(\d{2})$")
ZENDESK_DT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (\+0100|\+0200)$")
EXAMPLE_EMAIL_RE = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9]+)*@[a-z0-9-]+\.example$")


def _read_csv(path: Path, *, delimiter: str = ",", encoding: str = "utf-8") -> tuple[list[str], list[dict[str, str]]]:
    with open(path, newline="", encoding=encoding) as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        header = list(reader.fieldnames or [])
        rows = list(reader)
    return header, rows


def _parse_topdesk_dt(value: str) -> datetime:
    match = TOPDESK_DT_RE.match(value)
    assert match is not None, f"TOPdesk datetime {value!r} does not match 'dd-mm-yyyy HH:MM'"
    day_s, month_s, year_s, hour_s, minute_s = match.groups()
    return datetime(int(year_s), int(month_s), int(day_s), int(hour_s), int(minute_s), 0)


def _expected_zurich_offset(dt: datetime) -> str:
    """Independent check of Swiss/EU summer time: last Sunday of March 02:00 to last Sunday of October 03:00."""
    mar_31 = date(dt.year, 3, 31)
    mar_sun = mar_31 - timedelta(days=(mar_31.weekday() + 1) % 7)
    oct_31 = date(dt.year, 10, 31)
    oct_sun = oct_31 - timedelta(days=(oct_31.weekday() + 1) % 7)
    start = datetime(dt.year, 3, mar_sun.day, 2, 0, 0)
    end = datetime(dt.year, 10, oct_sun.day, 3, 0, 0)
    return "+0200" if start <= dt < end else "+0100"


def _parse_zendesk_dt(value: str) -> tuple[datetime, str]:
    match = ZENDESK_DT_RE.match(value)
    assert match is not None, f"Zendesk datetime {value!r} does not match 'yyyy-mm-dd HH:MM:SS +0100/+0200'"
    local_str, offset = match.groups()
    return parse_datetime(local_str), offset


@pytest.fixture(scope="module")
def all_six_styles_run(tmp_path_factory):
    """Generate common + all five tool styles once at --scale 0.1."""
    out_dir = tmp_path_factory.mktemp("export_styles_all_six")
    rc = main([
        "--out", str(out_dir),
        "--seed", "7",
        "--months", "13",
        "--scale", "0.1",
        "--styles", "common,servicenow,jira,topdesk,freshservice,zendesk",
    ])
    assert rc == 0

    common_header, common_rows = _read_csv(out_dir / "tickets.csv")
    sn_header, sn_rows = _read_csv(out_dir / "tickets_servicenow.csv")
    td_header, td_rows = _read_csv(out_dir / "tickets_topdesk.csv", delimiter=";", encoding="utf-8-sig")
    td_map_header, td_map_rows = _read_csv(out_dir / "topdesk_key_map.csv")
    fs_header, fs_rows = _read_csv(out_dir / "tickets_freshservice.csv")
    fs_map_header, fs_map_rows = _read_csv(out_dir / "freshservice_key_map.csv")
    zd_header, zd_rows = _read_csv(out_dir / "tickets_zendesk.csv")
    zd_map_header, zd_map_rows = _read_csv(out_dir / "zendesk_key_map.csv")

    answer_key = json.loads((out_dir / "answer_key.json").read_text(encoding="utf-8"))
    staff_names = [
        line.strip()
        for line in (out_dir / "staff_names.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    caller_names = [
        line.strip()
        for line in (out_dir / "caller_names.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    return {
        "out_dir": out_dir,
        "common_header": common_header,
        "common_rows": common_rows,
        "sn_header": sn_header,
        "sn_rows": sn_rows,
        "td_header": td_header,
        "td_rows": td_rows,
        "td_map_header": td_map_header,
        "td_map_rows": td_map_rows,
        "fs_header": fs_header,
        "fs_rows": fs_rows,
        "fs_map_header": fs_map_header,
        "fs_map_rows": fs_map_rows,
        "zd_header": zd_header,
        "zd_rows": zd_rows,
        "zd_map_header": zd_map_header,
        "zd_map_rows": zd_map_rows,
        "answer_key": answer_key,
        "staff_names": staff_names,
        "caller_names": caller_names,
        "readme": (out_dir / "README.md").read_text(encoding="utf-8"),
    }


def test_default_and_existing_styles_stay_byte_identical(tmp_path, all_six_styles_run):
    dir_default = tmp_path / "default_run"
    dir_common = tmp_path / "common_only"
    dir_day2 = tmp_path / "day2_styles"

    assert main(["--out", str(dir_default), "--seed", "7", "--months", "13", "--scale", "0.1"]) == 0
    assert main([
        "--out", str(dir_common), "--seed", "7", "--months", "13", "--scale", "0.1", "--styles", "common",
    ]) == 0
    assert main([
        "--out", str(dir_day2), "--seed", "7", "--months", "13", "--scale", "0.1",
        "--styles", "common,servicenow,jira",
    ]) == 0

    default_files = {"tickets.csv", "answer_key.json", "staff_names.txt", "README.md"}
    assert {p.name for p in dir_default.iterdir()} == default_files
    assert {p.name for p in dir_common.iterdir()} == default_files
    for fname in default_files:
        assert (dir_default / fname).read_bytes() == (dir_common / fname).read_bytes(), f"{fname} differed"

    # Common files and existing ServiceNow/Jira outputs must be byte-identical when new styles are enabled.
    all_dir: Path = all_six_styles_run["out_dir"]
    for fname in ("tickets.csv", "answer_key.json", "staff_names.txt"):
        assert (all_dir / fname).read_bytes() == (dir_default / fname).read_bytes(), f"{fname} changed"
    for fname in ("tickets_servicenow.csv", "tickets_jira.csv", "jira_key_map.csv", "caller_names.txt"):
        assert (all_dir / fname).read_bytes() == (dir_day2 / fname).read_bytes(), f"{fname} changed"

    # README keeps default prefix and documents the new styles when requested.
    default_readme = (dir_default / "README.md").read_text(encoding="utf-8")
    all_readme = all_six_styles_run["readme"]
    assert all_readme.startswith(default_readme)
    for expected_name in (
        "tickets_topdesk.csv",
        "topdesk_key_map.csv",
        "tickets_freshservice.csv",
        "freshservice_key_map.csv",
        "tickets_zendesk.csv",
        "zendesk_key_map.csv",
    ):
        assert expected_name in all_readme


def test_headers_bom_delimiter_row_counts_and_key_map_joins(all_six_styles_run):
    out_dir: Path = all_six_styles_run["out_dir"]
    common_rows = all_six_styles_run["common_rows"]
    assert len(common_rows) > 0

    # Exact headers for every new file and key map.
    assert all_six_styles_run["td_header"] == EXPECTED_TOPDESK_HEADER
    assert all_six_styles_run["td_map_header"] == EXPECTED_TOPDESK_MAP_HEADER
    assert all_six_styles_run["fs_header"] == EXPECTED_FRESHSERVICE_HEADER
    assert all_six_styles_run["fs_map_header"] == EXPECTED_FRESHSERVICE_MAP_HEADER
    assert all_six_styles_run["zd_header"] == EXPECTED_ZENDESK_HEADER
    assert all_six_styles_run["zd_map_header"] == EXPECTED_ZENDESK_MAP_HEADER

    # TOPdesk is UTF-8 with BOM and semicolon separated, with no SLA flag columns.
    td_raw = (out_dir / "tickets_topdesk.csv").read_bytes()
    assert td_raw.startswith(b"\xef\xbb\xbf"), "tickets_topdesk.csv must start with UTF-8 BOM"
    first_line = td_raw.decode("utf-8-sig").splitlines()[0]
    assert first_line == ";".join(EXPECTED_TOPDESK_HEADER)
    assert not any("sla" in col.lower() for col in EXPECTED_TOPDESK_HEADER)

    # Freshservice omits reassignment and reopen counts; Zendesk omits SLA columns.
    assert not any("reassign" in c.lower() or "reopen" in c.lower() for c in EXPECTED_FRESHSERVICE_HEADER)
    assert not any("sla" in c.lower() for c in EXPECTED_ZENDESK_HEADER)

    common_keys = {(r["client"], r["ticket_id"]) for r in common_rows}
    assert len(common_keys) == len(common_rows)

    # TOPdesk: 1 row per ticket, 1:1 join through topdesk_key_map.csv.
    td_rows = all_six_styles_run["td_rows"]
    td_map_rows = all_six_styles_run["td_map_rows"]
    assert len(td_rows) == len(common_rows)
    assert len(td_map_rows) == len(common_rows)
    td_map = {r["Incident number"]: (r["client"], r["ticket_id"]) for r in td_map_rows}
    assert len(td_map) == len(common_rows)
    assert set(td_map.values()) == common_keys
    td_ids = [r["Incident number"] for r in td_rows]
    assert len(set(td_ids)) == len(common_rows)
    assert set(td_ids) == set(td_map)
    for row in td_rows:
        assert re.match(r"^I \d{4} \d{4}$", row["Incident number"]), f"bad TOPdesk id {row['Incident number']!r}"
        assert td_map[row["Incident number"]][0] == row["Branch"]

    # Freshservice: 1 row per ticket, 1:1 join through freshservice_key_map.csv.
    fs_rows = all_six_styles_run["fs_rows"]
    fs_map_rows = all_six_styles_run["fs_map_rows"]
    assert len(fs_rows) == len(common_rows)
    assert len(fs_map_rows) == len(common_rows)
    fs_map = {r["Ticket Id"]: (r["client"], r["ticket_id"]) for r in fs_map_rows}
    assert len(fs_map) == len(common_rows)
    assert set(fs_map.values()) == common_keys
    fs_ids = [r["Ticket Id"] for r in fs_rows]
    assert len(set(fs_ids)) == len(common_rows)
    assert set(fs_ids) == set(fs_map)
    for row in fs_rows:
        assert re.match(r"^(INC|SR|CHN|PRB)-\d+$", row["Ticket Id"]), f"bad Freshservice id {row['Ticket Id']!r}"
        assert fs_map[row["Ticket Id"]][0] == row["Department"]

    # Zendesk: 1 row per ticket, plain unique integer Id, 1:1 join through zendesk_key_map.csv.
    zd_rows = all_six_styles_run["zd_rows"]
    zd_map_rows = all_six_styles_run["zd_map_rows"]
    assert len(zd_rows) == len(common_rows)
    assert len(zd_map_rows) == len(common_rows)
    zd_map = {r["ID"]: (r["client"], r["ticket_id"]) for r in zd_map_rows}
    assert len(zd_map) == len(common_rows)
    assert set(zd_map.values()) == common_keys
    zd_ids = [r["ID"] for r in zd_rows]
    assert len(set(zd_ids)) == len(common_rows)
    assert set(zd_ids) == set(zd_map)
    for row in zd_rows:
        assert row["ID"].isdigit(), f"Zendesk Id {row['ID']!r} must be a plain number"
        assert zd_map[row["ID"]][0] == row["Organization"]


def test_topdesk_value_mappings_and_worked_out_sla(all_six_styles_run):
    common_by_key = {(r["client"], r["ticket_id"]): r for r in all_six_styles_run["common_rows"]}
    sn_by_key = {(r["company"], r["number"]): r for r in all_six_styles_run["sn_rows"]}
    td_map = {r["Incident number"]: (r["client"], r["ticket_id"]) for r in all_six_styles_run["td_map_rows"]}

    seen_sla_states: set[str] = set()
    for td in all_six_styles_run["td_rows"]:
        join_key = td_map[td["Incident number"]]
        common = common_by_key[join_key]
        sn = sn_by_key[join_key]

        opened_dt = parse_datetime(common["opened_at"])
        expected_yymm = f"{opened_dt.year % 100:02d}{opened_dt.month:02d}"
        assert td["Incident number"].split(" ")[1] == expected_yymm

        assert TOPDESK_TYPE_TO_COMMON[td["Call type"]] == common["type"]
        assert td["Branch"] == common["client"]
        assert td["Operator group"] == common["assignment_group"]
        assert td["Category"] == common["category"]
        assert td["Subcategory"] == common["subcategory"]
        assert td["Brief description"] == common["short_description"]

        assert TOPDESK_PRIORITY_TO_COMMON[td["Priority"]] == common["priority"]
        level_sum = TOPDESK_LEVEL_NUM[td["Impact"]] + TOPDESK_LEVEL_NUM[td["Urgency"]]
        if common["priority"] == "P1":
            assert level_sum == 2
        elif common["priority"] == "P2":
            assert level_sum == 3
        elif common["priority"] == "P3":
            assert level_sum == 4
        else:
            assert level_sum in {5, 6}

        assert TOPDESK_STATUS_TO_COMMON[td["Status"]] == common["status"]
        if common["channel"] == "":
            assert td["Entry type"] == ""
        else:
            assert TOPDESK_ENTRY_TO_CHANNEL[td["Entry type"]] == common["channel"]

        # Dates round-trip to the exact minute; blanks stay blank.
        assert _parse_topdesk_dt(td["Call date"]) == opened_dt.replace(second=0)
        for td_col, common_col in (
            ("Response date", "first_response_at"),
            ("Completed date", "resolved_at"),
            ("Closed date", "closed_at"),
        ):
            if common[common_col] == "":
                assert td[td_col] == ""
            else:
                assert _parse_topdesk_dt(td[td_col]) == parse_datetime(common[common_col]).replace(second=0)

        # Worked-out SLA flag (Completed date <= Target date, both to the minute) equals sla_resolution_met.
        seen_sla_states.add(common["sla_resolution_met"])
        if common["sla_resolution_met"] == "":
            assert td["Target date"] == ""
        else:
            target_dt = _parse_topdesk_dt(td["Target date"])
            completed_dt = _parse_topdesk_dt(td["Completed date"])
            worked_out = "true" if completed_dt <= target_dt else "false"
            assert worked_out == common["sla_resolution_met"], (
                f"TOPdesk worked-out SLA mismatch on {common['ticket_id']}: "
                f"completed={td['Completed date']} target={td['Target date']} expected={common['sla_resolution_met']}"
            )

        assert td["Number of reassignments"] == common["reassignment_count"]
        if common["reopen_count"] == "":
            assert td["Reopened"] == ""
        else:
            expected_reopened = "Yes" if int(common["reopen_count"]) > 0 else "No"
            assert td["Reopened"] == expected_reopened

        # Same people as ServiceNow/Jira; open tickets stay unassigned.
        assert td["Operator"] == sn["assigned_to"]
        assert td["Caller"] == sn["caller_id"]
        if common["status"] == "open":
            assert td["Operator"] == ""
        else:
            assert td["Operator"] != ""
        assert td["Caller"] != ""

    assert seen_sla_states == {"true", "false", ""}


def test_freshservice_value_mappings(all_six_styles_run):
    common_by_key = {(r["client"], r["ticket_id"]): r for r in all_six_styles_run["common_rows"]}
    sn_by_key = {(r["company"], r["number"]): r for r in all_six_styles_run["sn_rows"]}
    fs_map = {r["Ticket Id"]: (r["client"], r["ticket_id"]) for r in all_six_styles_run["fs_map_rows"]}

    saw_cancelled = False
    saw_fcr = False
    for fs in all_six_styles_run["fs_rows"]:
        join_key = fs_map[fs["Ticket Id"]]
        common = common_by_key[join_key]
        sn = sn_by_key[join_key]

        assert fs["Ticket Id"].startswith(f"{FS_PREFIX_BY_TYPE[common['type']]}-")
        assert fs["Subject"] == common["short_description"]
        assert FS_TYPE_TO_COMMON[fs["Type"]] == common["type"]
        assert FS_PRIORITY_TO_COMMON[fs["Priority"]] == common["priority"]
        assert fs["Department"] == common["client"]
        assert fs["Group"] == common["assignment_group"]
        assert fs["Category"] == common["category"]
        assert fs["Sub-Category"] == common["subcategory"]

        if common["channel"] == "":
            assert fs["Source"] == ""
        else:
            assert FS_SOURCE_TO_CHANNEL[fs["Source"]] == common["channel"]

        tags = [t.strip() for t in fs["Tags"].split(",")] if fs["Tags"] else []
        if common["status"] in {"open", "in_progress"}:
            assert fs["Status"] == "Open"
            assert "cancelled" not in tags
        elif common["status"] == "on_hold":
            assert fs["Status"] == "Pending"
            assert "cancelled" not in tags
        elif common["status"] == "resolved":
            assert fs["Status"] == "Resolved"
            assert "cancelled" not in tags
        elif common["status"] == "closed":
            assert fs["Status"] == "Closed"
            assert "cancelled" not in tags
        elif common["status"] == "cancelled":
            assert fs["Status"] == "Closed"
            assert "cancelled" in tags
            saw_cancelled = True
        else:
            pytest.fail(f"Unexpected status {common['status']!r}")

        if common["first_contact_resolution"] == "true":
            assert "fcr" in tags
            saw_fcr = True
        else:
            assert "fcr" not in tags

        # Exact timestamps (yyyy-mm-dd HH:MM:SS), blanks stay blank.
        opened_dt = parse_datetime(common["opened_at"])
        assert parse_datetime(fs["Created Date"]) == opened_dt
        _, res_target_s = SLA_TARGETS_SECONDS[common["priority"]]
        assert parse_datetime(fs["Due by Time"]) == opened_dt + timedelta(seconds=res_target_s)
        for fs_col, common_col in (
            ("First Responded Time", "first_response_at"),
            ("Resolved Time", "resolved_at"),
            ("Closed Time", "closed_at"),
        ):
            if common[common_col] == "":
                assert fs[fs_col] == ""
            else:
                assert parse_datetime(fs[fs_col]) == parse_datetime(common[common_col])

        # SLA status text round-trips; blanks stay blank.
        assert FS_SLA_TO_BOOL[fs["Resolution Status"]] == common["sla_resolution_met"]
        assert FS_SLA_TO_BOOL[fs["First Response Status"]] == common["sla_response_met"]

        # Agent interactions is a whole non-negative number.
        assert fs["Agent interactions"].isdigit()

        # Same people as ServiceNow/Jira; email uses .example only.
        assert fs["Agent"] == sn["assigned_to"]
        assert fs["Requester Name"] == sn["caller_id"]
        assert EXAMPLE_EMAIL_RE.match(fs["Requester Email"]), f"bad email {fs['Requester Email']!r}"

    assert saw_cancelled
    assert saw_fcr


def test_zendesk_value_mappings_and_zurich_dst_offsets(all_six_styles_run):
    common_by_key = {(r["client"], r["ticket_id"]): r for r in all_six_styles_run["common_rows"]}
    sn_by_key = {(r["company"], r["number"]): r for r in all_six_styles_run["sn_rows"]}
    fs_map = {r["Ticket Id"]: (r["client"], r["ticket_id"]) for r in all_six_styles_run["fs_map_rows"]}
    fs_by_key = {fs_map[r["Ticket Id"]]: r for r in all_six_styles_run["fs_rows"]}
    zd_map = {r["ID"]: (r["client"], r["ticket_id"]) for r in all_six_styles_run["zd_map_rows"]}

    saw_winter_before_mar = False
    saw_summer = False
    saw_winter_after_oct = False
    saw_cancelled = False
    saw_fcr = False

    for zd in all_six_styles_run["zd_rows"]:
        join_key = zd_map[zd["ID"]]
        common = common_by_key[join_key]
        sn = sn_by_key[join_key]
        fs = fs_by_key[join_key]

        assert zd["Organization"] == common["client"]
        assert zd["Subject"] == common["short_description"]
        assert zd["Group"] == common["assignment_group"]
        assert ZD_PRIORITY_TO_COMMON[zd["Priority"]] == common["priority"]
        assert ZD_TYPE_TO_COMMON[zd["Ticket type"]] == common["type"]

        if common["channel"] == "":
            assert zd["Via"] == ""
        else:
            assert ZD_VIA_TO_CHANNEL[zd["Via"]] == common["channel"]

        tags = zd["Tags"].split(" ") if zd["Tags"] else []
        if common["status"] == "open":
            assert zd["Status"] == "new"
            assert "cancelled" not in tags
        elif common["status"] == "in_progress":
            assert zd["Status"] == "open"
            assert "cancelled" not in tags
        elif common["status"] == "on_hold":
            assert zd["Status"] in {"pending", "hold"}
            assert "cancelled" not in tags
        elif common["status"] == "resolved":
            assert zd["Status"] == "solved"
            assert "cancelled" not in tags
        elif common["status"] == "closed":
            assert zd["Status"] == "closed"
            assert "cancelled" not in tags
        elif common["status"] == "cancelled":
            assert zd["Status"] == "closed"
            assert "cancelled" in tags
            saw_cancelled = True
        else:
            pytest.fail(f"Unexpected status {common['status']!r}")

        if common["first_contact_resolution"] == "true":
            assert "fcr" in tags
            saw_fcr = True
        else:
            assert "fcr" not in tags

        # Dates match local time to the exact second and carry the exact Europe/Zurich offset.
        opened_dt = parse_datetime(common["opened_at"])
        created_dt, created_off = _parse_zendesk_dt(zd["Created at"])
        assert created_dt == opened_dt
        assert created_off == _expected_zurich_offset(opened_dt)
        if created_dt < datetime(2026, 3, 29, 2, 0, 0):
            assert created_off == "+0100"
            saw_winter_before_mar = True
        elif created_dt < datetime(2026, 10, 25, 3, 0, 0):
            assert created_off == "+0200"
            saw_summer = True
        else:
            assert created_off == "+0100"
            saw_winter_after_oct = True

        latest_ts = (
            common["closed_at"]
            or common["resolved_at"]
            or common["first_response_at"]
            or common["opened_at"]
        )
        latest_dt = parse_datetime(latest_ts)
        updated_dt, updated_off = _parse_zendesk_dt(zd["Updated at"])
        assert updated_dt == latest_dt
        assert updated_off == _expected_zurich_offset(latest_dt)

        if common["resolved_at"] == "":
            assert zd["Solved at"] == ""
            assert zd["Full resolution time in minutes"] == ""
        else:
            resolved_dt = parse_datetime(common["resolved_at"])
            solved_dt, solved_off = _parse_zendesk_dt(zd["Solved at"])
            assert solved_dt == resolved_dt
            assert solved_off == _expected_zurich_offset(resolved_dt)
            expected_res_min = str(int(round((resolved_dt - opened_dt).total_seconds() / 60.0)))
            assert zd["Full resolution time in minutes"] == expected_res_min

        if common["first_response_at"] == "":
            assert zd["First reply time in minutes"] == ""
        else:
            resp_dt = parse_datetime(common["first_response_at"])
            expected_resp_min = str(int(round((resp_dt - opened_dt).total_seconds() / 60.0)))
            assert zd["First reply time in minutes"] == expected_resp_min

        assert zd["Reopens"] == common["reopen_count"]
        if common["reassignment_count"] == "":
            assert zd["Group stations"] == ""
        else:
            assert zd["Group stations"] == str(int(common["reassignment_count"]) + 1)

        # Same people and requester email as the other styles.
        assert zd["Assignee"] == sn["assigned_to"]
        assert zd["Requester"] == sn["caller_id"]
        assert zd["Requester email"] == fs["Requester Email"]
        assert EXAMPLE_EMAIL_RE.match(zd["Requester email"])

    assert saw_winter_before_mar and saw_summer and saw_winter_after_oct
    assert saw_cancelled and saw_fcr


def test_emails_and_person_names_isolation_and_seeded_leaks(all_six_styles_run):
    staff_names = all_six_styles_run["staff_names"]
    caller_names = all_six_styles_run["caller_names"]
    staff_set = set(staff_names)
    caller_set = set(caller_names)
    leak_ids = set(all_six_styles_run["answer_key"]["seeded_name_leaks"])
    assert len(leak_ids) >= 1

    staff_re = re.compile("|".join(re.escape(n) for n in staff_names))
    caller_re = re.compile("|".join(re.escape(n) for n in caller_names))
    any_name_re = re.compile("|".join(re.escape(n) for n in staff_names + caller_names))

    # TOPdesk
    td_map = {r["Incident number"]: (r["client"], r["ticket_id"]) for r in all_six_styles_run["td_map_rows"]}
    td_non_person_cols = [c for c in EXPECTED_TOPDESK_HEADER if c not in {"Caller", "Operator", "Brief description"}]
    td_leaks: set[str] = set()
    for row in all_six_styles_run["td_rows"]:
        client, ticket_id = td_map[row["Incident number"]]
        if row["Operator"]:
            assert row["Operator"] in staff_set and row["Operator"] in STAFF_NAMES_BY_CLIENT[client]
        assert row["Caller"] in caller_set and row["Caller"] in CALLER_NAMES_BY_CLIENT[client]
        other_text = "\n".join(row[c] for c in td_non_person_cols)
        assert not any_name_re.search(other_text), f"unexpected name in TOPdesk non-person cols: {row['Incident number']}"
        desc = row["Brief description"]
        assert not caller_re.search(desc)
        has_staff = bool(staff_re.search(desc))
        if ticket_id in leak_ids:
            assert has_staff
            td_leaks.add(ticket_id)
        else:
            assert not has_staff
    assert td_leaks == leak_ids

    # Freshservice
    fs_map = {r["Ticket Id"]: (r["client"], r["ticket_id"]) for r in all_six_styles_run["fs_map_rows"]}
    fs_non_person_cols = [
        c for c in EXPECTED_FRESHSERVICE_HEADER
        if c not in {"Requester Name", "Requester Email", "Agent", "Subject"}
    ]
    fs_leaks: set[str] = set()
    for row in all_six_styles_run["fs_rows"]:
        client, ticket_id = fs_map[row["Ticket Id"]]
        if row["Agent"]:
            assert row["Agent"] in staff_set and row["Agent"] in STAFF_NAMES_BY_CLIENT[client]
        assert row["Requester Name"] in caller_set and row["Requester Name"] in CALLER_NAMES_BY_CLIENT[client]
        assert row["Requester Email"].endswith(".example")
        assert EXAMPLE_EMAIL_RE.match(row["Requester Email"])
        other_text = "\n".join(row[c] for c in fs_non_person_cols)
        assert not any_name_re.search(other_text), f"unexpected name in Freshservice non-person cols: {row['Ticket Id']}"
        desc = row["Subject"]
        assert not caller_re.search(desc)
        has_staff = bool(staff_re.search(desc))
        if ticket_id in leak_ids:
            assert has_staff
            fs_leaks.add(ticket_id)
        else:
            assert not has_staff
    assert fs_leaks == leak_ids

    # Zendesk
    zd_map = {r["ID"]: (r["client"], r["ticket_id"]) for r in all_six_styles_run["zd_map_rows"]}
    zd_non_person_cols = [
        c for c in EXPECTED_ZENDESK_HEADER
        if c not in {"Requester", "Requester email", "Assignee", "Subject"}
    ]
    zd_leaks: set[str] = set()
    for row in all_six_styles_run["zd_rows"]:
        client, ticket_id = zd_map[row["ID"]]
        if row["Assignee"]:
            assert row["Assignee"] in staff_set and row["Assignee"] in STAFF_NAMES_BY_CLIENT[client]
        assert row["Requester"] in caller_set and row["Requester"] in CALLER_NAMES_BY_CLIENT[client]
        assert row["Requester email"].endswith(".example")
        assert EXAMPLE_EMAIL_RE.match(row["Requester email"])
        other_text = "\n".join(row[c] for c in zd_non_person_cols)
        assert not any_name_re.search(other_text), f"unexpected name in Zendesk non-person cols: {row['ID']}"
        desc = row["Subject"]
        assert not caller_re.search(desc)
        has_staff = bool(staff_re.search(desc))
        if ticket_id in leak_ids:
            assert has_staff
            zd_leaks.add(ticket_id)
        else:
            assert not has_staff
    assert zd_leaks == leak_ids


def test_edge_cases_dst_boundaries_blanks_and_topdesk_subminute_breach(tmp_path):
    """Directly verify DST boundaries, blank preservation, multi-tag formatting, and sub-minute TOPdesk breach."""
    sample_rows = [
        {
            # Open ticket right before March 2026 DST transition (Sun 2026-03-29 02:00); optional fields blank.
            "ticket_id": "INC0100001",
            "client": "Veltora Metallbau AG",
            "type": "incident",
            "priority": "P1",
            "category": "",
            "subcategory": "",
            "channel": "",
            "assignment_group": "Service Desk",
            "opened_at": "2026-03-29 01:59:59",
            "first_response_at": "",
            "resolved_at": "",
            "closed_at": "",
            "status": "open",
            "reassignment_count": "",
            "reopen_count": "",
            "first_contact_resolution": "",
            "sla_response_met": "",
            "sla_resolution_met": "",
            "short_description": "Before spring DST change",
        },
        {
            # Resolved right after March 2026 DST transition; breaches P1 (4h) by only 40 seconds in the same minute.
            "ticket_id": "INC0100002",
            "client": "Veltora Metallbau AG",
            "type": "incident",
            "priority": "P1",
            "category": "Network",
            "subcategory": "LAN outage",
            "channel": "monitoring",
            "assignment_group": "Network Team",
            "opened_at": "2026-03-29 03:00:10",
            "first_response_at": "2026-03-29 03:05:10",
            "resolved_at": "2026-03-29 07:00:50",
            "closed_at": "2026-04-01 09:00:00",
            "status": "closed",
            "reassignment_count": "2",
            "reopen_count": "1",
            "first_contact_resolution": "false",
            "sla_response_met": "true",
            "sla_resolution_met": "false",
            "short_description": "Sub-minute SLA breach after spring DST",
        },
        {
            # Spans October 2026 DST transition (Sun 2026-10-25 03:00): opened in +0200, closed in +0100.
            "ticket_id": "REQ0300001",
            "client": "Lindenquell Versand GmbH",
            "type": "request",
            "priority": "P3",
            "category": "Email",
            "subcategory": "Shared mailbox",
            "channel": "walk-in",
            "assignment_group": "Service Desk",
            "opened_at": "2026-10-25 01:59:59",
            "first_response_at": "2026-10-25 03:00:00",
            "resolved_at": "",
            "closed_at": "2026-10-25 03:30:00",
            "status": "cancelled",
            "reassignment_count": "0",
            "reopen_count": "0",
            "first_contact_resolution": "true",
            "sla_response_met": "",
            "sla_resolution_met": "",
            "short_description": "Cancelled request spanning autumn DST",
        },
    ]

    td_path, _ = write_topdesk_export(
        sample_rows, tmp_path, seed=42, staff_names_by_client=STAFF_NAMES_BY_CLIENT,
        sla_targets_seconds=SLA_TARGETS_SECONDS,
    )
    fs_path, _ = write_freshservice_export(
        sample_rows, tmp_path, seed=42, staff_names_by_client=STAFF_NAMES_BY_CLIENT,
        sla_targets_seconds=SLA_TARGETS_SECONDS,
    )
    zd_path, _ = write_zendesk_export(
        sample_rows, tmp_path, seed=42, staff_names_by_client=STAFF_NAMES_BY_CLIENT,
    )

    _, td_rows = _read_csv(td_path, delimiter=";", encoding="utf-8-sig")
    _, fs_rows = _read_csv(fs_path)
    _, zd_rows = _read_csv(zd_path)

    # Row 0: blanks stay blank, winter offset +0100 before March DST, open unassigned.
    assert td_rows[0]["Status"] == "Registered"
    assert td_rows[0]["Operator"] == ""
    assert td_rows[0]["Entry type"] == ""
    assert td_rows[0]["Target date"] == ""
    assert td_rows[0]["Number of reassignments"] == ""
    assert td_rows[0]["Reopened"] == ""
    assert fs_rows[0]["Source"] == ""
    assert fs_rows[0]["Agent"] == ""
    assert fs_rows[0]["Resolution Status"] == ""
    assert zd_rows[0]["Status"] == "new"
    assert zd_rows[0]["Via"] == ""
    assert zd_rows[0]["Group stations"] == ""
    assert zd_rows[0]["Reopens"] == ""
    assert zd_rows[0]["Created at"] == "2026-03-29 01:59:59 +0100"

    # Row 1: summer offset +0200 right after March DST; TOPdesk worked-out SLA stays False despite sub-minute breach.
    assert zd_rows[1]["Created at"] == "2026-03-29 03:00:10 +0200"
    assert zd_rows[1]["Solved at"] == "2026-03-29 07:00:50 +0200"
    assert zd_rows[1]["Via"] == "Api"
    assert zd_rows[1]["Group stations"] == "3"
    assert td_rows[1]["Reopened"] == "Yes"
    assert _parse_topdesk_dt(td_rows[1]["Completed date"]) > _parse_topdesk_dt(td_rows[1]["Target date"])

    # Row 2: spans October DST (+0200 -> +0100), walk-in -> Walkup/Walk-in, multi-tag separator (,  vs space).
    assert zd_rows[2]["Created at"] == "2026-10-25 01:59:59 +0200"
    assert zd_rows[2]["Updated at"] == "2026-10-25 03:30:00 +0100"
    assert zd_rows[2]["Status"] == "closed"
    assert zd_rows[2]["Tags"] == "fcr cancelled"
    assert fs_rows[2]["Status"] == "Closed"
    assert fs_rows[2]["Source"] == "Walkup"
    assert fs_rows[2]["Tags"] == "fcr, cancelled"


def test_same_seed_identical_different_seed_differs_and_subsets(tmp_path):
    dir_a = tmp_path / "seed_19_a"
    dir_b = tmp_path / "seed_19_b"
    dir_c = tmp_path / "seed_20"

    for out_dir, seed in ((dir_a, "19"), (dir_b, "19"), (dir_c, "20")):
        rc = main([
            "--out", str(out_dir),
            "--seed", seed,
            "--months", "3",
            "--scale", "0.1",
            "--styles", "common,topdesk,freshservice,zendesk",
        ])
        assert rc == 0

    all_files = (
        "tickets.csv",
        "tickets_topdesk.csv",
        "topdesk_key_map.csv",
        "tickets_freshservice.csv",
        "freshservice_key_map.csv",
        "tickets_zendesk.csv",
        "zendesk_key_map.csv",
        "caller_names.txt",
        "staff_names.txt",
        "answer_key.json",
        "README.md",
    )
    for fname in all_files:
        assert (dir_a / fname).read_bytes() == (dir_b / fname).read_bytes(), f"{fname} differed for same seed"

    for fname in ("tickets_topdesk.csv", "tickets_freshservice.csv", "tickets_zendesk.csv"):
        assert (dir_a / fname).read_bytes() != (dir_c / fname).read_bytes(), f"{fname} did not change for new seed"

    # Single-style subset writes only its own files + caller_names.txt.
    td_only = tmp_path / "td_only"
    assert main([
        "--out", str(td_only), "--seed", "7", "--months", "2", "--scale", "0.1", "--styles", "topdesk",
    ]) == 0
    assert (td_only / "tickets_topdesk.csv").is_file()
    assert (td_only / "topdesk_key_map.csv").is_file()
    assert (td_only / "caller_names.txt").is_file()
    assert not (td_only / "tickets.csv").exists()
    assert not (td_only / "tickets_freshservice.csv").exists()
    assert not (td_only / "tickets_zendesk.csv").exists()

    with pytest.raises(ValueError):
        main(["--out", str(tmp_path / "bad_style"), "--scale", "0.1", "--styles", "unknown_tool"])
