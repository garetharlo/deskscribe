import csv

from servicebrief.ticket_format import COLUMNS, check_file, check_row

GOOD = {
    "ticket_id": "INC1", "client": "Demo AG", "type": "incident", "priority": "P3", "category": "Email",
    "subcategory": "", "channel": "phone", "assignment_group": "Service Desk",
    "opened_at": "2026-10-01 08:00:00", "first_response_at": "2026-10-01 08:10:00",
    "resolved_at": "2026-10-01 09:00:00", "closed_at": "2026-10-04 09:00:00", "status": "closed",
    "reassignment_count": "0", "reopen_count": "0", "first_contact_resolution": "true",
    "sla_response_met": "true", "sla_resolution_met": "", "short_description": "Mailbox full",
}


def test_good_row_has_no_problems():
    assert check_row(GOOD, 2) == []


def test_blank_is_allowed_where_optional_but_not_required():
    row = dict(GOOD, sla_resolution_met="", reopen_count="")
    assert check_row(row, 2) == []
    assert any("required column 'priority'" in p for p in check_row(dict(GOOD, priority=""), 2))


def test_bad_values_are_reported():
    row = dict(GOOD, priority="High", reopen_count="-1", sla_response_met="yes", opened_at="01.10.2026")
    problems = check_row(row, 7)
    assert len(problems) == 4
    assert all(p.startswith("line 7") for p in problems)


def test_time_order_and_status_consistency():
    assert any("before 'opened_at'" in p for p in check_row(dict(GOOD, resolved_at="2026-09-30 09:00:00",
                                                                     closed_at="2026-09-30 10:00:00"), 2))
    assert any("'closed_at' is before" in p for p in check_row(dict(GOOD, closed_at="2026-10-01 08:30:00"), 2))
    assert any("'resolved_at' is blank" in p for p in check_row(dict(GOOD, resolved_at="", closed_at=""), 2))
    assert any("'resolved_at' is filled" in p for p in check_row(dict(GOOD, status="open"), 2))


def test_check_file_header_and_duplicates(tmp_path):
    path = tmp_path / "t.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerow(GOOD)
        w.writerow(GOOD)
    problems = check_file(path)
    assert problems == ["line 3: ticket_id 'INC1' appears twice for client 'Demo AG'"]

    bad = tmp_path / "bad.csv"
    bad.write_text("ticket_id,client\nINC1,Demo AG\n", encoding="utf-8")
    assert "header does not match" in check_file(bad)[0]
