"""Tests for ServiceNow and Jira Service Management export styles (tools/export_styles.py)."""
from __future__ import annotations

import csv
from datetime import datetime
import json
from pathlib import Path
import re

import pytest

from servicebrief.ticket_format import parse_datetime
from tools.export_styles import (
    CALLER_NAMES_BY_CLIENT,
    write_jira_export,
    write_servicenow_export,
)
from tools.make_demo_data import STAFF_NAMES_BY_CLIENT, main

EXPECTED_SERVICENOW_HEADER = [
    "number",
    "opened_at",
    "sys_created_on",
    "priority",
    "urgency",
    "impact",
    "state",
    "category",
    "subcategory",
    "contact_type",
    "assignment_group",
    "assigned_to",
    "caller_id",
    "short_description",
    "company",
    "resolved_at",
    "closed_at",
    "reassignment_count",
    "reopen_count",
    "made_sla",
    "u_response_sla_met",
    "u_first_contact_resolution",
    "first_response_at",
    "sys_class_name",
]

EXPECTED_JIRA_HEADER = [
    "Summary",
    "Issue key",
    "Issue id",
    "Issue Type",
    "Status",
    "Priority",
    "Assignee",
    "Reporter",
    "Created",
    "Updated",
    "Resolved",
    "Resolution",
    "Component/s",
    "Custom field (Request Type)",
    "Custom field (Organizations)",
    "Custom field (Time to first response)",
    "Custom field (Time to resolution)",
    "Custom field (Satisfaction rating)",
    "Labels",
]

EXPECTED_JIRA_MAP_HEADER = ["Issue key", "client", "ticket_id"]

SN_CLASS_TO_TYPE = {
    "incident": "incident",
    "sc_request": "request",
    "change_request": "change",
    "problem": "problem",
}
SN_PRIORITY_TO_COMMON = {
    "1 - Critical": "P1",
    "2 - High": "P2",
    "3 - Moderate": "P3",
    "4 - Low": "P4",
}
SN_LEVEL_NUM = {"1 - High": 1, "2 - Medium": 2, "3 - Low": 3}
SN_STATE_TO_STATUS = {
    "New": "open",
    "In Progress": "in_progress",
    "On Hold": "on_hold",
    "Resolved": "resolved",
    "Closed": "closed",
    "Canceled": "cancelled",
}
SN_CONTACT_TO_CHANNEL = {
    "phone": "phone",
    "email": "email",
    "self-service": "portal",
    "chat": "chat",
    "walk-in": "walk-in",
    "monitoring": "monitoring",
    "other": "other",
}

JIRA_TYPE_TO_COMMON = {
    "Incident": "incident",
    "Service Request": "request",
    "Change": "change",
    "Problem": "problem",
}
JIRA_STATUS_TO_COMMON = {
    "Open": "open",
    "In Progress": "in_progress",
    "Pending": "on_hold",
    "Resolved": "resolved",
    "Closed": "closed",
    "Canceled": "cancelled",
}
JIRA_PRIORITY_TO_COMMON = {
    "Highest": "P1",
    "High": "P2",
    "Medium": "P3",
    "Low": "P4",
}
JIRA_SLA_TO_BOOL = {"Met": "true", "Breached": "false", "": ""}

ENGLISH_MONTH_NUM = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}
JIRA_DT_RE = re.compile(
    r"^(\d{2})/(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)/(\d{2}) ([1-9]|1[0-2]):(\d{2}) (AM|PM)$"
)


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = list(reader.fieldnames or [])
        rows = list(reader)
    return header, rows


def _parse_jira_datetime(value: str) -> datetime:
    match = JIRA_DT_RE.match(value)
    assert match is not None, f"Jira datetime {value!r} does not match 'dd/MMM/yy h:mm AM/PM'"
    day_s, month_s, year_s, hour_s, minute_s, meridiem = match.groups()
    hour_12 = int(hour_s)
    if meridiem == "AM":
        hour_24 = 0 if hour_12 == 12 else hour_12
    else:
        hour_24 = 12 if hour_12 == 12 else hour_12 + 12
    return datetime(2000 + int(year_s), ENGLISH_MONTH_NUM[month_s], int(day_s), hour_24, int(minute_s), 0)


@pytest.fixture(scope="module")
def all_styles_run(tmp_path_factory):
    """Generate common + ServiceNow + Jira outputs once at --scale 0.1."""
    out_dir = tmp_path_factory.mktemp("export_styles_all")
    rc = main([
        "--out", str(out_dir),
        "--seed", "7",
        "--months", "13",
        "--scale", "0.1",
        "--styles", "common,servicenow,jira",
    ])
    assert rc == 0

    common_header, common_rows = _read_csv(out_dir / "tickets.csv")
    sn_header, sn_rows = _read_csv(out_dir / "tickets_servicenow.csv")
    jira_header, jira_rows = _read_csv(out_dir / "tickets_jira.csv")
    map_header, map_rows = _read_csv(out_dir / "jira_key_map.csv")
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
    readme_text = (out_dir / "README.md").read_text(encoding="utf-8")

    return {
        "out_dir": out_dir,
        "common_header": common_header,
        "common_rows": common_rows,
        "sn_header": sn_header,
        "sn_rows": sn_rows,
        "jira_header": jira_header,
        "jira_rows": jira_rows,
        "map_header": map_header,
        "map_rows": map_rows,
        "answer_key": answer_key,
        "staff_names": staff_names,
        "caller_names": caller_names,
        "readme": readme_text,
    }


def test_default_run_is_byte_identical_to_styles_common(tmp_path, all_styles_run):
    dir_default = tmp_path / "default_run"
    dir_common = tmp_path / "explicit_common"

    assert main(["--out", str(dir_default), "--seed", "7", "--months", "13", "--scale", "0.1"]) == 0
    assert main([
        "--out", str(dir_common), "--seed", "7", "--months", "13", "--scale", "0.1", "--styles", "common",
    ]) == 0

    expected_files = {"tickets.csv", "answer_key.json", "staff_names.txt", "README.md"}
    assert {p.name for p in dir_default.iterdir()} == expected_files
    assert {p.name for p in dir_common.iterdir()} == expected_files

    for fname in expected_files:
        assert (dir_default / fname).read_bytes() == (dir_common / fname).read_bytes(), f"{fname} differed"

    # Generating extra styles must not perturb the common output files at all.
    all_dir: Path = all_styles_run["out_dir"]
    for fname in ("tickets.csv", "answer_key.json", "staff_names.txt"):
        assert (all_dir / fname).read_bytes() == (dir_default / fname).read_bytes(), (
            f"{fname} changed when extra styles were enabled"
        )

    # README only gains an extra section when extra styles are enabled, and notes Jira drops seconds.
    default_readme = (dir_default / "README.md").read_text(encoding="utf-8")
    all_readme = all_styles_run["readme"]
    assert all_readme != default_readme
    assert all_readme.startswith(default_readme)
    assert "tickets_servicenow.csv" in all_readme
    assert "tickets_jira.csv" in all_readme
    assert "jira_key_map.csv" in all_readme
    assert "caller_names.txt" in all_readme
    assert "seconds" in all_readme.lower()


def test_headers_row_counts_and_one_to_one_joins(all_styles_run):
    common_rows = all_styles_run["common_rows"]
    sn_rows = all_styles_run["sn_rows"]
    jira_rows = all_styles_run["jira_rows"]
    map_rows = all_styles_run["map_rows"]

    assert all_styles_run["sn_header"] == EXPECTED_SERVICENOW_HEADER
    assert all_styles_run["jira_header"] == EXPECTED_JIRA_HEADER
    assert all_styles_run["map_header"] == EXPECTED_JIRA_MAP_HEADER

    # Jira export intentionally omits reassignment and reopen counts.
    jira_cols_lower = {c.lower() for c in all_styles_run["jira_header"]}
    assert not any("reassign" in c or "reopen" in c for c in jira_cols_lower)

    assert len(common_rows) > 0
    assert len(sn_rows) == len(common_rows)
    assert len(jira_rows) == len(common_rows)
    assert len(map_rows) == len(common_rows)

    common_by_key = {(r["client"], r["ticket_id"]): r for r in common_rows}
    assert len(common_by_key) == len(common_rows)

    # ServiceNow joins back 1:1 via (company, number) -> (client, ticket_id).
    sn_keys = [(r["company"], r["number"]) for r in sn_rows]
    assert len(set(sn_keys)) == len(common_rows)
    assert set(sn_keys) == set(common_by_key)

    # Jira joins back 1:1 via jira_key_map.csv (Issue key -> client, ticket_id).
    key_map = {r["Issue key"]: (r["client"], r["ticket_id"]) for r in map_rows}
    assert len(key_map) == len(common_rows)
    assert set(key_map.values()) == set(common_by_key)

    jira_issue_keys = [r["Issue key"] for r in jira_rows]
    assert len(set(jira_issue_keys)) == len(common_rows)
    assert set(jira_issue_keys) == set(key_map)

    project_key_by_client: dict[str, set[str]] = {}
    issue_ids: set[str] = set()
    for jr in jira_rows:
        issue_key = jr["Issue key"]
        assert re.match(r"^[A-Z]{3}-\d+$", issue_key), f"unexpected Jira Issue key {issue_key!r}"
        prefix = issue_key.split("-")[0]
        client, _ = key_map[issue_key]
        assert jr["Custom field (Organizations)"] == client
        project_key_by_client.setdefault(client, set()).add(prefix)

        issue_id = jr["Issue id"]
        assert issue_id.isdigit(), f"Jira Issue id {issue_id!r} is not numeric"
        issue_ids.add(issue_id)

    # One unique project key per client.
    assert len(issue_ids) == len(common_rows)
    all_prefixes = [next(iter(p)) for p in project_key_by_client.values()]
    assert all(len(p) == 1 for p in project_key_by_client.values())
    assert len(set(all_prefixes)) == len(project_key_by_client)


def test_servicenow_value_mappings(all_styles_run):
    common_by_key = {(r["client"], r["ticket_id"]): r for r in all_styles_run["common_rows"]}

    for sn in all_styles_run["sn_rows"]:
        common = common_by_key[(sn["company"], sn["number"])]

        assert SN_CLASS_TO_TYPE[sn["sys_class_name"]] == common["type"]
        assert SN_PRIORITY_TO_COMMON[sn["priority"]] == common["priority"]
        assert SN_STATE_TO_STATUS[sn["state"]] == common["status"]

        # Urgency and impact must be valid and consistent with the priority matrix.
        imp_num = SN_LEVEL_NUM[sn["impact"]]
        urg_num = SN_LEVEL_NUM[sn["urgency"]]
        level_sum = imp_num + urg_num
        if common["priority"] == "P1":
            assert level_sum == 2
        elif common["priority"] == "P2":
            assert level_sum == 3
        elif common["priority"] == "P3":
            assert level_sum == 4
        else:
            assert level_sum in {5, 6}

        if common["channel"] == "":
            assert sn["contact_type"] == ""
        else:
            assert SN_CONTACT_TO_CHANNEL[sn["contact_type"]] == common["channel"]

        assert sn["category"] == common["category"]
        assert sn["subcategory"] == common["subcategory"]
        assert sn["assignment_group"] == common["assignment_group"]
        assert sn["short_description"] == common["short_description"]
        assert sn["reassignment_count"] == common["reassignment_count"]
        assert sn["reopen_count"] == common["reopen_count"]

        # SLA and FCR booleans round-trip; blanks stay blank.
        assert sn["made_sla"] == common["sla_resolution_met"]
        assert sn["u_response_sla_met"] == common["sla_response_met"]
        assert sn["u_first_contact_resolution"] == common["first_contact_resolution"]

        # Dates match to the exact second (and therefore exact minute), blanks stay blank.
        assert parse_datetime(sn["opened_at"]) == parse_datetime(common["opened_at"])
        assert parse_datetime(sn["sys_created_on"]) == parse_datetime(common["opened_at"])
        for col in ("first_response_at", "resolved_at", "closed_at"):
            if common[col] == "":
                assert sn[col] == ""
            else:
                assert parse_datetime(sn[col]) == parse_datetime(common[col])

        # Open / New tickets are unassigned; all others have an assignee. Caller is always filled.
        if common["status"] == "open":
            assert sn["assigned_to"] == ""
        else:
            assert sn["assigned_to"] != ""
        assert sn["caller_id"] != ""


def test_jira_value_mappings(all_styles_run):
    common_by_key = {(r["client"], r["ticket_id"]): r for r in all_styles_run["common_rows"]}
    sn_by_key = {(r["company"], r["number"]): r for r in all_styles_run["sn_rows"]}
    key_map = {r["Issue key"]: (r["client"], r["ticket_id"]) for r in all_styles_run["map_rows"]}

    for jr in all_styles_run["jira_rows"]:
        join_key = key_map[jr["Issue key"]]
        common = common_by_key[join_key]
        sn = sn_by_key[join_key]

        assert JIRA_TYPE_TO_COMMON[jr["Issue Type"]] == common["type"]
        assert JIRA_STATUS_TO_COMMON[jr["Status"]] == common["status"]
        assert JIRA_PRIORITY_TO_COMMON[jr["Priority"]] == common["priority"]

        # Resolution matches status rules.
        if common["status"] in {"resolved", "closed"}:
            assert jr["Resolution"] == "Done"
        elif common["status"] == "cancelled":
            assert jr["Resolution"] == "Won't Do"
        else:
            assert jr["Resolution"] == ""

        # Text and optional fields match; blanks stay blank.
        assert jr["Summary"] == common["short_description"]
        assert jr["Component/s"] == common["category"]
        assert jr["Custom field (Request Type)"] == common["subcategory"]
        assert jr["Custom field (Organizations)"] == common["client"]

        # Dates use English dd/MMM/yy h:mm AM/PM and round-trip to the exact same minute.
        opened_min = parse_datetime(common["opened_at"]).replace(second=0)
        created_dt = _parse_jira_datetime(jr["Created"])
        assert created_dt == opened_min

        if common["resolved_at"] == "":
            assert jr["Resolved"] == ""
        else:
            resolved_min = parse_datetime(common["resolved_at"]).replace(second=0)
            assert _parse_jira_datetime(jr["Resolved"]) == resolved_min

        latest_ts = (
            common["closed_at"]
            or common["resolved_at"]
            or common["first_response_at"]
            or common["opened_at"]
        )
        updated_dt = _parse_jira_datetime(jr["Updated"])
        assert updated_dt == parse_datetime(latest_ts).replace(second=0)
        assert updated_dt >= created_dt

        # SLA flags round-trip; blanks stay blank.
        assert JIRA_SLA_TO_BOOL[jr["Custom field (Time to first response)"]] == common["sla_response_met"]
        assert JIRA_SLA_TO_BOOL[jr["Custom field (Time to resolution)"]] == common["sla_resolution_met"]

        # Labels has 'fcr' iff first_contact_resolution is 'true'.
        expected_labels = "fcr" if common["first_contact_resolution"] == "true" else ""
        assert jr["Labels"] == expected_labels

        # Satisfaction rating is blank on open/cancelled tickets, and blank or 1-5 on resolved/closed.
        csat = jr["Custom field (Satisfaction rating)"]
        if common["status"] in {"resolved", "closed"}:
            assert csat in {"", "1", "2", "3", "4", "5"}
        else:
            assert csat == ""

        # Same person assignments as ServiceNow; unassigned when open.
        assert jr["Assignee"] == sn["assigned_to"]
        assert jr["Reporter"] == sn["caller_id"]
        if common["status"] == "open":
            assert jr["Assignee"] == ""
        else:
            assert jr["Assignee"] != ""
        assert jr["Reporter"] != ""


def test_names_only_in_person_columns_and_seeded_leaks(all_styles_run):
    staff_names = all_styles_run["staff_names"]
    caller_names = all_styles_run["caller_names"]
    staff_set = set(staff_names)
    caller_set = set(caller_names)

    # 50 unique caller names per client (150 total), completely disjoint from staff_names.txt.
    assert len(caller_names) == 150
    assert len(caller_set) == 150
    assert staff_set.isdisjoint(caller_set)
    for client, client_callers in CALLER_NAMES_BY_CLIENT.items():
        assert len(client_callers) == 50, f"expected 50 callers for {client}"
        assert len(set(client_callers)) == 50

    leak_ids = set(all_styles_run["answer_key"]["seeded_name_leaks"])
    assert len(leak_ids) >= 1

    staff_re = re.compile("|".join(re.escape(n) for n in staff_names))
    caller_re = re.compile("|".join(re.escape(n) for n in caller_names))
    any_name_re = re.compile("|".join(re.escape(n) for n in staff_names + caller_names))

    # Check ServiceNow rows.
    sn_non_person_cols = [
        c for c in EXPECTED_SERVICENOW_HEADER
        if c not in {"assigned_to", "caller_id", "short_description"}
    ]
    sn_leaks_found: set[str] = set()
    for sn in all_styles_run["sn_rows"]:
        client = sn["company"]
        if sn["assigned_to"]:
            assert sn["assigned_to"] in staff_set
            assert sn["assigned_to"] in STAFF_NAMES_BY_CLIENT[client]
        assert sn["caller_id"] in caller_set
        assert sn["caller_id"] in CALLER_NAMES_BY_CLIENT[client]

        other_text = "\n".join(sn[c] for c in sn_non_person_cols)
        assert not any_name_re.search(other_text), f"unexpected name in non-person ServiceNow cols: {sn['number']}"

        desc = sn["short_description"]
        assert not caller_re.search(desc), f"unexpected caller name in ServiceNow short_description: {sn['number']}"
        has_staff = bool(staff_re.search(desc))
        if sn["number"] in leak_ids:
            assert has_staff, f"seeded leak {sn['number']} missing staff name in ServiceNow short_description"
            sn_leaks_found.add(sn["number"])
        else:
            assert not has_staff, f"unexpected staff name in ServiceNow short_description: {sn['number']}"
    assert sn_leaks_found == leak_ids

    # Check Jira rows.
    key_map = {r["Issue key"]: (r["client"], r["ticket_id"]) for r in all_styles_run["map_rows"]}
    jira_non_person_cols = [
        c for c in EXPECTED_JIRA_HEADER
        if c not in {"Assignee", "Reporter", "Summary"}
    ]
    jira_leaks_found: set[str] = set()
    for jr in all_styles_run["jira_rows"]:
        client, ticket_id = key_map[jr["Issue key"]]
        if jr["Assignee"]:
            assert jr["Assignee"] in staff_set
            assert jr["Assignee"] in STAFF_NAMES_BY_CLIENT[client]
        assert jr["Reporter"] in caller_set
        assert jr["Reporter"] in CALLER_NAMES_BY_CLIENT[client]

        other_text = "\n".join(jr[c] for c in jira_non_person_cols)
        assert not any_name_re.search(other_text), f"unexpected name in non-person Jira cols: {jr['Issue key']}"

        summary = jr["Summary"]
        assert not caller_re.search(summary), f"unexpected caller name in Jira Summary: {jr['Issue key']}"
        has_staff = bool(staff_re.search(summary))
        if ticket_id in leak_ids:
            assert has_staff, f"seeded leak {ticket_id} missing staff name in Jira Summary"
            jira_leaks_found.add(ticket_id)
        else:
            assert not has_staff, f"unexpected staff name in Jira Summary: {jr['Issue key']}"
    assert jira_leaks_found == leak_ids


def test_open_unassigned_and_all_status_date_edge_cases(tmp_path):
    """Directly verify open/unassigned tickets, AM/PM midnight/noon formatting, and blank fields."""
    sample_rows = [
        {
            "ticket_id": "INC0100001",
            "client": "Veltora Metallbau AG",
            "type": "incident",
            "priority": "P1",
            "category": "",
            "subcategory": "",
            "channel": "portal",
            "assignment_group": "Service Desk",
            "opened_at": "2026-03-05 09:07:42",
            "first_response_at": "",
            "resolved_at": "",
            "closed_at": "",
            "status": "open",
            "reassignment_count": "",
            "reopen_count": "0",
            "first_contact_resolution": "",
            "sla_response_met": "",
            "sla_resolution_met": "",
            "short_description": "Portal outage check",
        },
        {
            "ticket_id": "REQ0300001",
            "client": "Lindenquell Versand GmbH",
            "type": "request",
            "priority": "P4",
            "category": "Software install",
            "subcategory": "Standard app",
            "channel": "email",
            "assignment_group": "Service Desk",
            "opened_at": "2026-06-01 00:05:19",
            "first_response_at": "2026-06-01 12:30:55",
            "resolved_at": "2026-06-01 15:04:01",
            "closed_at": "2026-06-05 23:59:59",
            "status": "closed",
            "reassignment_count": "0",
            "reopen_count": "0",
            "first_contact_resolution": "true",
            "sla_response_met": "true",
            "sla_resolution_met": "false",
            "short_description": "Install PDF editor",
        },
        {
            "ticket_id": "CHG0600001",
            "client": "Brisenwerk Industrie AG",
            "type": "change",
            "priority": "P2",
            "category": "Network",
            "subcategory": "Switch port",
            "channel": "phone",
            "assignment_group": "Network Team",
            "opened_at": "2026-09-10 10:00:00",
            "first_response_at": "",
            "resolved_at": "",
            "closed_at": "2026-09-10 14:15:30",
            "status": "cancelled",
            "reassignment_count": "0",
            "reopen_count": "0",
            "first_contact_resolution": "",
            "sla_response_met": "",
            "sla_resolution_met": "",
            "short_description": "Duplicate switch request",
        },
    ]

    sn_path = write_servicenow_export(sample_rows, tmp_path, seed=42, staff_names_by_client=STAFF_NAMES_BY_CLIENT)
    jira_path, _ = write_jira_export(sample_rows, tmp_path, seed=42, staff_names_by_client=STAFF_NAMES_BY_CLIENT)

    _, sn_rows = _read_csv(sn_path)
    _, jira_rows = _read_csv(jira_path)

    # Row 0: open/New ticket is unassigned, portal -> self-service, Jira date exact format.
    assert sn_rows[0]["state"] == "New"
    assert sn_rows[0]["assigned_to"] == ""
    assert sn_rows[0]["caller_id"] in CALLER_NAMES_BY_CLIENT["Veltora Metallbau AG"]
    assert sn_rows[0]["contact_type"] == "self-service"
    assert sn_rows[0]["priority"] == "1 - Critical"
    assert sn_rows[0]["impact"] == "1 - High" and sn_rows[0]["urgency"] == "1 - High"

    assert jira_rows[0]["Status"] == "Open"
    assert jira_rows[0]["Assignee"] == ""
    assert jira_rows[0]["Reporter"] == sn_rows[0]["caller_id"]
    assert jira_rows[0]["Created"] == "05/Mar/26 9:07 AM"
    assert jira_rows[0]["Updated"] == "05/Mar/26 9:07 AM"
    assert jira_rows[0]["Resolved"] == ""
    assert jira_rows[0]["Resolution"] == ""

    # Row 1: midnight (12:05 AM), afternoon (3:04 PM), late evening (11:59 PM), FCR label, SLA Met/Breached.
    assert jira_rows[1]["Issue Type"] == "Service Request"
    assert jira_rows[1]["Created"] == "01/Jun/26 12:05 AM"
    assert jira_rows[1]["Resolved"] == "01/Jun/26 3:04 PM"
    assert jira_rows[1]["Updated"] == "05/Jun/26 11:59 PM"
    assert jira_rows[1]["Resolution"] == "Done"
    assert jira_rows[1]["Custom field (Time to first response)"] == "Met"
    assert jira_rows[1]["Custom field (Time to resolution)"] == "Breached"
    assert jira_rows[1]["Labels"] == "fcr"

    # Row 2: cancelled -> Canceled / Won't Do.
    assert sn_rows[2]["state"] == "Canceled"
    assert sn_rows[2]["sys_class_name"] == "change_request"
    assert jira_rows[2]["Status"] == "Canceled"
    assert jira_rows[2]["Resolution"] == "Won't Do"


def test_same_seed_produces_identical_style_files_and_different_seed_differs(tmp_path):
    dir_a = tmp_path / "seed_19_a"
    dir_b = tmp_path / "seed_19_b"
    dir_c = tmp_path / "seed_20"

    for out_dir, seed in ((dir_a, "19"), (dir_b, "19"), (dir_c, "20")):
        rc = main([
            "--out", str(out_dir),
            "--seed", seed,
            "--months", "3",
            "--scale", "0.1",
            "--styles", "common,servicenow,jira",
        ])
        assert rc == 0

    all_files = (
        "tickets.csv",
        "tickets_servicenow.csv",
        "tickets_jira.csv",
        "jira_key_map.csv",
        "caller_names.txt",
        "staff_names.txt",
        "answer_key.json",
        "README.md",
    )
    for fname in all_files:
        assert (dir_a / fname).read_bytes() == (dir_b / fname).read_bytes(), f"{fname} differed for same seed"

    assert (dir_a / "tickets_servicenow.csv").read_bytes() != (dir_c / "tickets_servicenow.csv").read_bytes()
    assert (dir_a / "tickets_jira.csv").read_bytes() != (dir_c / "tickets_jira.csv").read_bytes()


def test_style_subset_and_invalid_styles(tmp_path):
    sn_only = tmp_path / "sn_only"
    assert main([
        "--out", str(sn_only), "--seed", "7", "--months", "2", "--scale", "0.1", "--styles", "servicenow",
    ]) == 0
    assert (sn_only / "tickets_servicenow.csv").is_file()
    assert (sn_only / "caller_names.txt").is_file()
    assert not (sn_only / "tickets.csv").exists()
    assert not (sn_only / "tickets_jira.csv").exists()
    assert not (sn_only / "jira_key_map.csv").exists()

    with pytest.raises(ValueError):
        main(["--out", str(tmp_path / "bad1"), "--scale", "0.1", "--styles", "nosuchtool"])  # was "zendesk", which became a real style on Day 3
    with pytest.raises(ValueError):
        main(["--out", str(tmp_path / "bad2"), "--scale", "0.1", "--styles", ""])
