"""Tests for the faults found in the 26 Nov review of servicebrief/readers/mapped.py. Made-up data only."""
from __future__ import annotations

import csv

import pytest

from servicebrief.readers.mapped import ReaderStop, load_map, read


def _write(path, header, rows, delimiter=",", encoding="utf-8"):
    with open(path, "w", newline="", encoding=encoding) as f:
        w = csv.writer(f, delimiter=delimiter)
        w.writerow(header)
        w.writerows(rows)
    return path


ZD_HEADER = ["ID", "Requester", "Requester email", "Organization", "Subject", "Status", "Priority", "Ticket type", "Via",
             "Group", "Assignee", "Created at", "Updated at", "Solved at", "First reply time in minutes",
             "Full resolution time in minutes", "Reopens", "Group stations", "Tags"]


def _zd(**over):
    row = {"ID": "1", "Requester": "Mia Muster", "Requester email": "mia.muster@demo.example",
           "Organization": "Demo AG", "Subject": "Printer jam", "Status": "solved", "Priority": "normal",
           "Ticket type": "incident", "Via": "Mail", "Group": "Service Desk", "Assignee": "Ueli Beispiel",
           "Created at": "2026-03-02 09:00:00 +0100", "Updated at": "2026-03-02 10:00:00 +0100",
           "Solved at": "2026-03-02 10:00:00 +0100", "First reply time in minutes": "5",
           "Full resolution time in minutes": "60", "Reopens": "0", "Group stations": "1", "Tags": "fcr"}
    row.update(over)
    return [row[h] for h in ZD_HEADER]


def test_jira_repeated_labels_columns_are_all_read(tmp_path):
    m = load_map("jira")
    base = ["Summary", "Issue key", "Issue id", "Issue Type", "Status", "Priority", "Assignee", "Reporter",
            "Created", "Updated", "Resolved", "Resolution", "Component/s", "Custom field (Request Type)",
            "Custom field (Organizations)", "Custom field (Time to first response)",
            "Custom field (Time to resolution)"]
    header = base + ["Labels", "Labels"]
    common = ["Mail", "SD-{}", "{}", "Incident", "Closed", "Medium", "Ueli Beispiel", "Mia Muster",
              "02/Mar/26 9:00 AM", "02/Mar/26 10:00 AM", "02/Mar/26 10:00 AM", "Done", "Email", "Mailbox",
              "Demo AG", "Met", "Met"]
    rows = []
    for i, labels in enumerate((["fcr", "vip"], ["vip", "fcr"], ["vip", ""])):
        r = [c.format(i) if "{}" in c else c for c in common]
        rows.append(r + labels)
    out, _, _, _ = read(_write(tmp_path / "j.csv", header, rows), "jira", mapping=m)
    # 'fcr' in either Labels column counts; the ticket with only 'vip' is false.
    assert [r["first_contact_resolution"] for r in out] == ["true", "true", "false"]


def test_repeated_column_that_is_not_tags_stops(tmp_path):
    header = list(ZD_HEADER) + ["Subject"]
    with pytest.raises(ReaderStop) as e:
        read(_write(tmp_path / "z.csv", header, [_zd() + ["again"]]), "zendesk")
    assert "Subject" in str(e.value) and "more than once" in str(e.value)


def test_person_and_email_columns_are_required(tmp_path):
    header = [h if h != "Requester email" else "Email of requester" for h in ZD_HEADER]
    with pytest.raises(ReaderStop) as e:
        read(_write(tmp_path / "z.csv", header, [_zd()]), "zendesk")
    assert "Requester email" in str(e.value)


def test_names_from_person_and_email_columns(tmp_path):
    _, _, names, _ = read(_write(tmp_path / "z.csv", ZD_HEADER, [_zd()]), "zendesk")
    assert names == {"Mia Muster", "Ueli Beispiel", "mia.muster@demo.example"}


def test_unexpected_time_zone_stops(tmp_path):
    rows = [_zd(**{"Created at": "2026-03-02 09:00:00 +0000", "Solved at": "2026-03-02 10:00:00 +0000"})]
    with pytest.raises(ReaderStop) as e:
        read(_write(tmp_path / "z.csv", ZD_HEADER, rows), "zendesk")
    assert "+0000" in str(e.value)


def test_summer_and_winter_offsets_are_fine(tmp_path):
    rows = [_zd(), _zd(ID="2", **{"Created at": "2026-07-01 09:00:00 +0200", "Solved at": "2026-07-01 10:00:00 +0200"})]
    out, _, _, _ = read(_write(tmp_path / "z.csv", ZD_HEADER, rows), "zendesk")
    assert [r["opened_at"] for r in out] == ["2026-03-02 09:00:00", "2026-07-01 09:00:00"]


def test_tags_ignore_case(tmp_path):
    rows = [_zd(Tags="FCR"), _zd(ID="2", Tags="fcr"), _zd(ID="3", Tags="Cancelled", Status="closed")]
    out, _, _, _ = read(_write(tmp_path / "z.csv", ZD_HEADER, rows), "zendesk")
    assert [r["first_contact_resolution"] for r in out] == ["true", "true", "false"]
    assert out[2]["status"] == "cancelled"


def test_reopened_zendesk_ticket_is_open_not_rejected(tmp_path):
    rows = [_zd(), _zd(ID="2", Status="open", Reopens="1", Tags="")]
    out, rejects, _, notes = read(_write(tmp_path / "z.csv", ZD_HEADER, rows), "zendesk")
    assert rejects == []
    assert out[1]["status"] == "in_progress" and out[1]["resolved_at"] == "" and out[1]["reopen_count"] == "1"
    assert any("1 reopened ticket" in n for n in notes)


def test_ragged_rows_stop(tmp_path):
    short = _zd()[:-3]
    long_ = _zd() + ["x", "y"]
    with pytest.raises(ReaderStop) as e:
        read(_write(tmp_path / "z.csv", ZD_HEADER, [_zd(), short, long_]), "zendesk")
    assert "2 row(s) with the wrong number of cells" in str(e.value)


def test_wrong_encoding_gives_clear_stop(tmp_path):
    m = load_map("topdesk")
    header = ["Incident number"]  # the encoding check comes before the column check
    path = _write(tmp_path / "t.csv", header, [["I 2603 0001 Zürich"]], delimiter=";", encoding="cp1252")
    with pytest.raises(ReaderStop) as e:
        read(path, "topdesk", mapping=m)
    assert "encoding" in str(e.value) and "cp1252" in str(e.value)


def test_superscript_digit_is_unknown_not_a_crash(tmp_path):
    with pytest.raises(ReaderStop) as e:
        read(_write(tmp_path / "z.csv", ZD_HEADER, [_zd(Reopens="²")]), "zendesk")
    assert "whole number" in str(e.value)
