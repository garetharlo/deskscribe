"""Tests for the export readers (servicebrief/readers/mapped.py) with the ServiceNow and Jira maps.

Part A: round trip. Demo data is exported in ServiceNow and Jira style and read back; the result is compared with
the common file the exports were made from. Part B: safety stops and the map features, on small made-up CSV files.
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta

import pytest

from servicebrief import figures
from servicebrief.readers import mapped
from servicebrief.readers.mapped import ReaderStop, load_map, read
from servicebrief.ticket_format import COLUMNS, DATETIME_FORMAT
from tools import make_demo_data


# ----------------------------------------------------------------------------------------------------------------
# Part A: round trip

def _read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    out = tmp_path_factory.mktemp("demo")
    make_demo_data.main(["--out", str(out), "--seed", "7", "--scale", "0.1",
                         "--styles", "common,servicenow,jira"])
    common = _read_csv(out / "tickets.csv")
    by_key = {(r["client"], r["ticket_id"]): r for r in common}
    assert len(by_key) == len(common)
    key_map = {r["Issue key"]: (r["client"], r["ticket_id"]) for r in _read_csv(out / "jira_key_map.csv")}
    answer = json.loads((out / "answer_key.json").read_text(encoding="utf-8"))

    sn_rows, sn_rejects, sn_names, sn_notes = read(out / "tickets_servicenow.csv", "servicenow")
    jira_rows, jira_rejects, jira_names, jira_notes = read(out / "tickets_jira.csv", "jira")
    return {
        "dir": out, "common": common, "by_key": by_key, "key_map": key_map, "leaks": set(answer["seeded_name_leaks"]),
        "sn": (sn_rows, sn_rejects, sn_names, sn_notes),
        "jira": (jira_rows, jira_rejects, jira_names, jira_notes),
    }


def test_servicenow_round_trip_rows_and_figures(demo, tmp_path):
    rows, rejects, _names, _notes = demo["sn"]
    assert rejects == []
    assert len(rows) == len(demo["common"])
    seen = set()
    for r in rows:
        key = (r["client"], r["ticket_id"])
        assert key not in seen
        seen.add(key)
        original = demo["by_key"][key]
        for col in COLUMNS:
            assert r[col] == original[col], f"{key} {col}: {r[col]!r} != {original[col]!r}"
    assert seen == set(demo["by_key"])

    # The figure engine must give identical figures from the read-back file and from the common file.
    back_path = tmp_path / "servicenow_back.csv"
    mapped.write(rows, back_path)
    df_back, rows_back = figures.load(back_path)
    df_common, rows_common = figures.load(demo["dir"] / "tickets.csv")
    clients = sorted({r["client"] for r in demo["common"]})
    months = sorted({r["opened_at"][:7] for r in demo["common"]})
    assert clients and months
    for client in clients:
        for month in months:
            assert (figures.month_figures(df_back, rows_back, client, month)
                    == figures.month_figures(df_common, rows_common, client, month)), (client, month)


def _minute(value: str) -> str:
    return value[:16] + ":00" if value else ""


def test_jira_round_trip_columns(demo):
    rows, rejects, _names, notes = demo["jira"]
    assert rejects == []
    assert len(rows) == len(demo["common"])
    for r in rows:
        key = demo["key_map"][r["ticket_id"]]
        assert r["client"] == key[0]
        o = demo["by_key"][key]
        for col in ("type", "priority", "status", "category", "subcategory", "short_description",
                    "sla_response_met", "sla_resolution_met"):
            assert r[col] == o[col], f"{key} {col}: {r[col]!r} != {o[col]!r}"
        assert r["opened_at"] == _minute(o["opened_at"]), key
        assert r["resolved_at"] == _minute(o["resolved_at"]), key
        for col in ("reassignment_count", "reopen_count", "first_response_at", "channel", "assignment_group"):
            assert r[col] == "", f"{key} {col} should be blank"
    text = "\n".join(notes)
    for col in ("reassignment_count", "reopen_count", "first_response_at", "channel", "assignment_group"):
        assert any(n.startswith(col) and "not in this export" in n for n in notes), col
    assert "not provided" in text
    assert "no seconds" in text


def test_jira_fcr_from_tag(demo):
    rows, _rejects, _names, notes = demo["jira"]
    common = demo["common"]
    clients = sorted({r["client"] for r in common})
    silent = [c for c in clients
              if all(r["first_contact_resolution"] == "" for r in common if r["client"] == c)]
    assert silent, "the demo data should have a client that never records first contact resolution"
    assert len(silent) < len(clients)
    for r in rows:
        key = demo["key_map"][r["ticket_id"]]
        o = demo["by_key"][key]
        if key[0] in silent:
            assert r["first_contact_resolution"] == "", key
        elif o["first_contact_resolution"] == "true":
            assert r["first_contact_resolution"] == "true", key
        else:  # "false" or blank in the common file: no tag counts as false (documented loss)
            assert r["first_contact_resolution"] == "false", key
    for c in silent:
        assert any("never appears" in n and c in n for n in notes), c
    assert any("tickets without the tag count as false" in n for n in notes)


def test_names_are_kept_out_of_rows(demo):
    for style, person_cols in (("sn", ("assigned_to", "caller_id")), ("jira", ("Assignee", "Reporter"))):
        rows, _rejects, names, _notes = demo[style]
        src_file = "tickets_servicenow.csv" if style == "sn" else "tickets_jira.csv"
        source = _read_csv(demo["dir"] / src_file)
        expected = {r[c] for r in source for c in person_cols if r[c]}
        assert expected, style
        for value in expected:
            assert value in names, f"{style}: {value!r} missing from the names set"
        for r in rows:
            if style == "sn":
                key = (r["client"], r["ticket_id"])
            else:
                key = demo["key_map"][r["ticket_id"]]
            for col in COLUMNS:
                if col == "short_description" and key[1] in demo["leaks"]:
                    continue  # the common file already had a seeded leak here
                for name in names:
                    assert name not in r[col], f"{style} {key} {col} contains the name {name!r}"


# ----------------------------------------------------------------------------------------------------------------
# Part B: safety stops

def _source_columns(m: dict) -> list[str]:
    """Every source column the map reads, plus its person columns and client column."""
    cols = list(m.get("columns", {}).values()) + list(m.get("dates", {}).values())
    for section in ("values", "counts", "flags", "yes_no_counts"):
        cols += [spec["column"] for spec in m.get(section, {}).values()]
    cols += list(m.get("minutes_after_open", {}).values())
    for spec in m.get("flag_from_target", {}).values():
        cols += [spec["done"], spec["target"]]
    if "client" in m:
        cols.append(m["client"]["column"])
    if "tags" in m:
        cols.append(m["tags"]["column"])
    cols += m.get("person_columns", []) + m.get("email_columns", [])
    return list(dict.fromkeys(cols))


def _sn_row(**over) -> dict[str, str]:
    row = {
        "number": "INC0000001", "category": "Network", "subcategory": "VPN", "assignment_group": "Service Desk",
        "short_description": "VPN broken", "sys_class_name": "incident", "priority": "3 - Moderate",
        "state": "Resolved", "contact_type": "phone", "opened_at": "2026-03-02 08:00:00",
        "first_response_at": "2026-03-02 08:10:00", "resolved_at": "2026-03-02 10:00:00", "closed_at": "",
        "reassignment_count": "0", "reopen_count": "0", "made_sla": "true", "u_response_sla_met": "true",
        "u_first_contact_resolution": "false", "company": "Demo AG", "assigned_to": "Test Person",
        "caller_id": "Other Person",
    }
    row.update(over)
    return row


def _write_sn(tmp_path, rows, drop=()):
    cols = [c for c in _source_columns(load_map("servicenow")) if c not in drop]
    path = tmp_path / "sn.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path


def test_good_row_reads_cleanly(tmp_path):
    rows, rejects, names, _notes = read(_write_sn(tmp_path, [_sn_row()]), "servicenow")
    assert rejects == []
    assert len(rows) == 1 and rows[0]["priority"] == "P3" and rows[0]["status"] == "resolved"
    assert names == {"Test Person", "Other Person"}


def test_missing_required_column_stops(tmp_path):
    path = _write_sn(tmp_path, [_sn_row()], drop=("priority",))
    with pytest.raises(ReaderStop) as e:
        read(path, "servicenow")
    assert "priority" in str(e.value) and "missing" in str(e.value)


def test_unknown_priority_and_state_stop_together(tmp_path):
    path = _write_sn(tmp_path, [_sn_row(priority="5 - Planning"), _sn_row(number="INC2", state="Parked")])
    with pytest.raises(ReaderStop) as e:
        read(path, "servicenow")
    msg = str(e.value)
    assert "5 - Planning" in msg and "Parked" in msg
    assert "priority" in msg and "state" in msg


def test_date_in_wrong_format_stops(tmp_path):
    path = _write_sn(tmp_path, [_sn_row(opened_at="02/03/2026 08:00")])
    with pytest.raises(ReaderStop) as e:
        read(path, "servicenow")
    msg = str(e.value)
    assert "date" in msg and "02/03/2026 08:00" in msg and "opened_at" in msg


def test_resolved_before_opened_stops_unless_rejects_allowed(tmp_path):
    bad = _sn_row(number="INC0000002", resolved_at="2026-03-02 07:00:00", first_response_at="")
    path = _write_sn(tmp_path, [_sn_row(), bad])
    # Default (changed after the 26 Nov review): a row that breaks the format stops the read, naming the ticket.
    with pytest.raises(ReaderStop) as e:
        read(path, "servicenow")
    assert "INC0000002" in str(e.value) and "before" in str(e.value)
    # With allow_rejects=True the caller gets the row back as a reject with its reason, never silently dropped.
    rows, rejects, _names, _notes = read(path, "servicenow", allow_rejects=True)
    assert [r["ticket_id"] for r in rows] == ["INC0000001"]
    assert len(rejects) == 1
    ticket, reason = rejects[0]
    assert ticket == "INC0000002"
    assert "resolved_at" in reason and "before" in reason


def test_unknown_tool_lists_known_tools():
    with pytest.raises(ReaderStop) as e:
        load_map("nosuchtool")
    msg = str(e.value)
    assert "nosuchtool" in msg and "servicenow" in msg and "jira" in msg


def test_no_client_column_needs_client(tmp_path):
    m = load_map("servicenow")
    del m["client"]
    path = _write_sn(tmp_path, [_sn_row()])
    with pytest.raises(ReaderStop) as e:
        read(path, "servicenow", client=None, mapping=m)
    assert "client" in str(e.value)
    rows, rejects, _names, _notes = read(path, "servicenow", client="Demo AG", mapping=m)
    assert rejects == [] and [r["client"] for r in rows] == ["Demo AG"]


# ----------------------------------------------------------------------------------------------------------------
# Part B: map features, with a tiny inline mapping

def _tiny_map(**extra) -> dict:
    m = {
        "tool": "Tiny",
        "date_format": DATETIME_FORMAT,
        "columns": {"ticket_id": "id"},
        "values": {
            "type": {"column": "kind", "map": {"inc": "incident"}},
            "priority": {"column": "prio", "map": {"hi": "P1"}},
            "status": {"column": "state", "map": {"open": "open", "closed": "closed"}},
        },
        "dates": {"opened_at": "opened", "resolved_at": "resolved"},
    }
    m.update(extra)
    return m


def _tiny_read(tmp_path, mapping, **fields):
    row = {"id": "T1", "kind": "inc", "prio": "hi", "state": "closed", "opened": "2026-03-02 08:00:00",
           "resolved": "2026-03-02 12:00:00"}
    row.update(fields)
    path = tmp_path / "tiny.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        w.writeheader()
        w.writerow(row)
    rows, rejects, _names, _notes = read(path, "tiny", client="Demo AG", mapping=mapping)
    assert rejects == []
    assert len(rows) == 1
    return rows[0]


@pytest.mark.parametrize("source, expected", [("3", "2"), ("0", "0"), ("1", "0"), ("", "")])
def test_counts_minus(tmp_path, source, expected):
    m = _tiny_map(counts={"reassignment_count": {"column": "moves", "minus": 1}})
    assert _tiny_read(tmp_path, m, moves=source)["reassignment_count"] == expected


@pytest.mark.parametrize("source, expected", [("Yes", "1"), ("No", "0"), ("", "")])
def test_yes_no_counts(tmp_path, source, expected):
    m = _tiny_map(yes_no_counts={"reopen_count": {"column": "again", "yes": "Yes", "no": "No"}})
    assert _tiny_read(tmp_path, m, again=source)["reopen_count"] == expected


def test_minutes_after_open(tmp_path):
    m = _tiny_map(minutes_after_open={"first_response_at": "resp_min"})
    row = _tiny_read(tmp_path, m, resp_min="90")
    expected = (datetime(2026, 3, 2, 8, 0, 0) + timedelta(minutes=90)).strftime(DATETIME_FORMAT)
    assert row["first_response_at"] == expected == "2026-03-02 09:30:00"
    assert _tiny_read(tmp_path, m, resp_min="")["first_response_at"] == ""


@pytest.mark.parametrize("done, target, expected", [
    ("2026-03-02 12:00:00", "2026-03-02 12:00:00", "true"),
    ("2026-03-02 11:00:00", "2026-03-02 12:00:00", "true"),
    ("2026-03-02 12:00:01", "2026-03-02 12:00:00", "false"),
    ("", "2026-03-02 12:00:00", ""),
    ("2026-03-02 12:00:00", "", ""),
    ("", "", ""),
])
def test_flag_from_target(tmp_path, done, target, expected):
    m = _tiny_map(flag_from_target={"sla_resolution_met": {"done": "done_at", "target": "due_at"}})
    row = _tiny_read(tmp_path, m, done_at=done, due_at=target)
    assert row["sla_resolution_met"] == expected


def test_drop_timezone_keeps_wall_clock(tmp_path):
    m = _tiny_map(date_format="%Y-%m-%d %H:%M:%S %z", drop_timezone=True)
    row = _tiny_read(tmp_path, m, state="open", opened="2026-03-29 10:00:00 +0200", resolved="")
    assert row["opened_at"] == "2026-03-29 10:00:00"
