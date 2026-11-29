"""Hand-worked tests for tools/make_monthly_exports.py."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from servicebrief.ticket_format import COLUMNS, check_file, check_row
from tools.make_monthly_exports import main, snapshot, write_monthly

BASE_ROW: dict[str, str] = {
    "ticket_id": "INC0001",
    "client": "Veltora Metallbau AG",
    "type": "incident",
    "priority": "P3",
    "category": "Email",
    "subcategory": "Mailbox quota",
    "channel": "portal",
    "assignment_group": "Service Desk",
    "opened_at": "2026-03-10 09:00:00",
    "first_response_at": "2026-03-10 09:20:00",
    "resolved_at": "2026-03-10 11:00:00",
    "closed_at": "2026-03-14 11:00:00",
    "status": "closed",
    "reassignment_count": "1",
    "reopen_count": "0",
    "first_contact_resolution": "false",
    "sla_response_met": "true",
    "sla_resolution_met": "true",
    "short_description": "Mailbox full, please expand",
}


def _row(**overrides: str) -> dict[str, str]:
    row = dict(BASE_ROW)
    row.update(overrides)
    assert list(row.keys()) == COLUMNS
    return row


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def test_opened_and_resolved_in_month_kept_unchanged():
    row = _row()
    original = dict(row)

    out = snapshot([row], "2026-03")

    assert out == [original]
    assert row == original
    assert list(out[0].keys()) == COLUMNS
    assert check_row(out[0], 2) == []


def test_opened_in_month_resolved_after_cutoff():
    row = _row(
        ticket_id="INC0002",
        opened_at="2026-03-28 14:00:00",
        first_response_at="2026-03-28 14:15:00",
        resolved_at="2026-04-02 10:00:00",
        closed_at="2026-04-06 10:00:00",
        status="closed",
        reassignment_count="2",
        reopen_count="1",
        first_contact_resolution="false",
        sla_response_met="true",
        sla_resolution_met="false",
    )
    expected = dict(
        row,
        resolved_at="",
        closed_at="",
        sla_resolution_met="",
        first_contact_resolution="",
        status="in_progress",
    )

    out = snapshot([row], "2026-03")

    assert out == [expected]
    assert check_row(out[0], 2) == []


def test_opened_before_month_resolved_in_month_vs_before_month():
    resolved_in_m = _row(
        ticket_id="INC0003",
        opened_at="2026-02-20 10:00:00",
        first_response_at="2026-02-20 10:30:00",
        resolved_at="2026-03-02 15:00:00",
        closed_at="2026-03-06 15:00:00",
        status="closed",
    )
    resolved_at_start = _row(
        ticket_id="INC0004",
        opened_at="2026-02-25 10:00:00",
        first_response_at="2026-02-25 10:10:00",
        resolved_at="2026-03-01 00:00:00",
        closed_at="2026-03-05 00:00:00",
        status="closed",
    )
    resolved_before_start = _row(
        ticket_id="INC0005",
        opened_at="2026-02-10 08:00:00",
        first_response_at="2026-02-10 08:20:00",
        resolved_at="2026-02-28 23:59:59",
        closed_at="2026-03-03 10:00:00",
        status="closed",
    )

    out = snapshot([resolved_in_m, resolved_at_start, resolved_before_start], "2026-03")

    assert out == [resolved_in_m, resolved_at_start]


def test_still_open_and_cutoff_boundaries():
    still_open_blank_resolved = _row(
        ticket_id="INC0006",
        opened_at="2026-01-15 08:00:00",
        first_response_at="2026-01-15 08:30:00",
        resolved_at="",
        closed_at="",
        status="on_hold",
        first_contact_resolution="",
        sla_response_met="true",
        sla_resolution_met="",
    )
    still_open_resolved_later = _row(
        ticket_id="INC0007",
        opened_at="2026-02-15 09:00:00",
        first_response_at="2026-02-15 09:30:00",
        resolved_at="2026-04-05 12:00:00",
        closed_at="2026-04-09 12:00:00",
        status="closed",
        first_contact_resolution="false",
        sla_response_met="true",
        sla_resolution_met="false",
    )
    opened_just_before_cutoff = _row(
        ticket_id="INC0008",
        opened_at="2026-04-01 05:59:59",
        first_response_at="2026-04-01 06:10:00",
        resolved_at="2026-04-01 08:00:00",
        closed_at="2026-04-05 08:00:00",
        status="closed",
    )
    opened_exactly_at_cutoff = _row(
        ticket_id="INC0009",
        opened_at="2026-04-01 06:00:00",
        first_response_at="2026-04-01 06:05:00",
        resolved_at="2026-04-01 07:00:00",
        closed_at="2026-04-05 07:00:00",
        status="closed",
    )
    opened_after_cutoff = _row(
        ticket_id="INC0010",
        opened_at="2026-04-01 06:00:01",
        first_response_at="2026-04-01 06:10:00",
        resolved_at="2026-04-01 07:00:00",
        closed_at="2026-04-05 07:00:00",
        status="closed",
    )
    resolved_exactly_at_cutoff = _row(
        ticket_id="INC0011",
        opened_at="2026-03-31 12:00:00",
        first_response_at="2026-03-31 12:10:00",
        resolved_at="2026-04-01 06:00:00",
        closed_at="2026-04-05 06:00:00",
        status="closed",
        first_contact_resolution="true",
        sla_response_met="true",
        sla_resolution_met="true",
    )

    out = snapshot(
        [
            still_open_blank_resolved,
            still_open_resolved_later,
            opened_just_before_cutoff,
            opened_exactly_at_cutoff,
            opened_after_cutoff,
            resolved_exactly_at_cutoff,
        ],
        "2026-03",
    )

    assert out == [
        still_open_blank_resolved,
        dict(
            still_open_resolved_later,
            resolved_at="",
            closed_at="",
            sla_resolution_met="",
            first_contact_resolution="",
            status="in_progress",
        ),
        dict(
            opened_just_before_cutoff,
            first_response_at="",
            sla_response_met="",
            resolved_at="",
            closed_at="",
            sla_resolution_met="",
            first_contact_resolution="",
            status="open",
        ),
        dict(
            resolved_exactly_at_cutoff,
            resolved_at="",
            closed_at="",
            sla_resolution_met="",
            first_contact_resolution="",
            status="in_progress",
        ),
    ]
    for r in out:
        assert check_row(r, 2) == []


def test_closed_after_cutoff_but_resolved_before_cutoff():
    closed_after_c = _row(
        ticket_id="INC0012",
        opened_at="2026-03-29 10:00:00",
        first_response_at="2026-03-29 10:10:00",
        resolved_at="2026-03-30 12:00:00",
        closed_at="2026-04-03 12:00:00",
        status="closed",
        first_contact_resolution="true",
        sla_response_met="true",
        sla_resolution_met="true",
    )
    closed_at_c = _row(
        ticket_id="INC0013",
        opened_at="2026-03-28 06:00:00",
        first_response_at="2026-03-28 06:10:00",
        resolved_at="2026-03-29 06:00:00",
        closed_at="2026-04-01 06:00:00",
        status="closed",
    )

    out = snapshot([closed_after_c, closed_at_c], "2026-03")

    assert out == [
        dict(closed_after_c, closed_at="", status="resolved"),
        dict(closed_at_c, closed_at="", status="resolved"),
    ]
    for r in out:
        assert check_row(r, 2) == []


def test_first_response_after_cutoff():
    responded_and_resolved_after_c = _row(
        ticket_id="INC0014",
        opened_at="2026-03-31 23:30:00",
        first_response_at="2026-04-01 08:00:00",
        resolved_at="2026-04-02 10:00:00",
        closed_at="2026-04-06 10:00:00",
        status="closed",
        first_contact_resolution="false",
        sla_response_met="true",
        sla_resolution_met="true",
    )
    responded_at_c_never_resolved = _row(
        ticket_id="INC0015",
        opened_at="2026-03-31 22:00:00",
        first_response_at="2026-04-01 06:00:00",
        resolved_at="",
        closed_at="",
        status="in_progress",
        first_contact_resolution="",
        sla_response_met="false",
        sla_resolution_met="",
    )

    out = snapshot([responded_and_resolved_after_c, responded_at_c_never_resolved], "2026-03")

    assert out == [
        dict(
            responded_and_resolved_after_c,
            first_response_at="",
            sla_response_met="",
            resolved_at="",
            closed_at="",
            sla_resolution_met="",
            first_contact_resolution="",
            status="open",
        ),
        dict(
            responded_at_c_never_resolved,
            first_response_at="",
            sla_response_met="",
            status="open",
        ),
    ]
    for r in out:
        assert check_row(r, 2) == []


def test_cancelled_tickets():
    cancelled_in_m = _row(
        ticket_id="INC0016",
        opened_at="2026-03-12 09:00:00",
        first_response_at="",
        resolved_at="",
        closed_at="2026-03-12 11:00:00",
        status="cancelled",
        first_contact_resolution="",
        sla_response_met="",
        sla_resolution_met="",
    )
    cancelled_in_m_closed_after_c = _row(
        ticket_id="INC0017",
        opened_at="2026-03-31 23:00:00",
        first_response_at="",
        resolved_at="",
        closed_at="2026-04-01 12:00:00",
        status="cancelled",
        first_contact_resolution="",
        sla_response_met="",
        sla_resolution_met="",
    )
    cancelled_before_start = _row(
        ticket_id="INC0018",
        opened_at="2026-02-28 23:59:59",
        first_response_at="",
        resolved_at="",
        closed_at="2026-03-01 10:00:00",
        status="cancelled",
        first_contact_resolution="",
        sla_response_met="",
        sla_resolution_met="",
    )
    cancelled_at_cutoff = _row(
        ticket_id="INC0019",
        opened_at="2026-04-01 06:00:00",
        first_response_at="",
        resolved_at="",
        closed_at="2026-04-01 08:00:00",
        status="cancelled",
        first_contact_resolution="",
        sla_response_met="",
        sla_resolution_met="",
    )

    out = snapshot(
        [cancelled_in_m, cancelled_in_m_closed_after_c, cancelled_before_start, cancelled_at_cutoff],
        "2026-03",
    )

    assert out == [
        cancelled_in_m,
        dict(cancelled_in_m_closed_after_c, closed_at=""),
    ]
    for r in out:
        assert check_row(r, 2) == []


def test_year_end_december_cutoff():
    resolved_before_jan1_06 = _row(
        ticket_id="INC0020",
        opened_at="2026-12-31 20:00:00",
        first_response_at="2026-12-31 20:30:00",
        resolved_at="2027-01-01 05:59:59",
        closed_at="2027-01-04 06:00:00",
        status="closed",
    )
    resolved_at_jan1_06 = _row(
        ticket_id="INC0021",
        opened_at="2026-12-31 21:00:00",
        first_response_at="2027-01-01 05:00:00",
        resolved_at="2027-01-01 06:00:00",
        closed_at="2027-01-05 06:00:00",
        status="closed",
    )
    opened_at_jan1_06 = _row(
        ticket_id="INC0022",
        opened_at="2027-01-01 06:00:00",
        first_response_at="2027-01-01 06:05:00",
        resolved_at="2027-01-01 07:00:00",
        closed_at="2027-01-05 07:00:00",
        status="closed",
    )

    out = snapshot([resolved_before_jan1_06, resolved_at_jan1_06, opened_at_jan1_06], "2026-12")

    assert out == [
        dict(resolved_before_jan1_06, closed_at="", status="resolved"),
        dict(
            resolved_at_jan1_06,
            resolved_at="",
            closed_at="",
            sla_resolution_met="",
            first_contact_resolution="",
            status="in_progress",
        ),
    ]
    for r in out:
        assert check_row(r, 2) == []


def test_write_monthly_check_file_order_columns_and_no_overwrite(tmp_path, capsys):
    rows = [
        _row(
            ticket_id="INC1001",
            client="Veltora Metallbau AG",
            priority="P2",
            category="Network",
            subcategory="LAN outage",
            channel="phone",
            assignment_group="Network Team",
            opened_at="2026-01-10 08:00:00",
            first_response_at="2026-01-10 08:10:00",
            resolved_at="2026-01-10 10:00:00",
            closed_at="2026-01-14 10:00:00",
            status="closed",
            reassignment_count="0",
            reopen_count="0",
            first_contact_resolution="true",
            sla_response_met="true",
            sla_resolution_met="true",
            short_description="Switch down, floor 2",
        ),
        _row(
            ticket_id="REQ2001",
            client="Brisenwerk Industrie AG",
            type="request",
            priority="P4",
            category="Account & access",
            subcategory="MFA token",
            channel="email",
            assignment_group="Service Desk",
            opened_at="2026-01-29 16:00:00",
            first_response_at="2026-01-29 17:00:00",
            resolved_at="2026-03-05 09:00:00",
            closed_at="2026-03-09 09:00:00",
            status="closed",
            reassignment_count="3",
            reopen_count="1",
            first_contact_resolution="false",
            sla_response_met="true",
            sla_resolution_met="false",
            short_description='Reset token for "shared" mailbox',
        ),
        _row(
            ticket_id="INC1002",
            client="Veltora Metallbau AG",
            opened_at="2026-03-15 11:00:00",
            first_response_at="",
            resolved_at="",
            closed_at="2026-03-15 12:00:00",
            status="cancelled",
            reassignment_count="0",
            reopen_count="0",
            first_contact_resolution="",
            sla_response_met="",
            sla_resolution_met="",
            short_description="Duplicate request",
        ),
    ]
    src = tmp_path / "tickets.csv"
    _write_csv(src, rows)
    assert check_file(src) == []

    out_dir = tmp_path / "monthly"
    written = write_monthly(src, out_dir)

    assert written == [
        out_dir / "tickets_2026-01.csv",
        out_dir / "tickets_2026-02.csv",
        out_dir / "tickets_2026-03.csv",
    ]

    printed_lines = capsys.readouterr().out.strip().splitlines()
    assert len(printed_lines) == 3
    assert "2 rows" in printed_lines[0]
    assert "1 rows" in printed_lines[1]
    assert "2 rows" in printed_lines[2]

    for path in written:
        assert check_file(path) == []
        raw_bytes = path.read_bytes()
        assert b"\r\n" not in raw_bytes
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            assert reader.fieldnames == COLUMNS

    # Verify exact contents, order, and preserved columns for each month
    with open(written[0], newline="", encoding="utf-8") as f:
        jan_rows = list(csv.DictReader(f))
    assert jan_rows == [
        rows[0],
        dict(
            rows[1],
            resolved_at="",
            closed_at="",
            sla_resolution_met="",
            first_contact_resolution="",
            status="in_progress",
        ),
    ]

    with open(written[1], newline="", encoding="utf-8") as f:
        feb_rows = list(csv.DictReader(f))
    assert feb_rows == [
        dict(
            rows[1],
            resolved_at="",
            closed_at="",
            sla_resolution_met="",
            first_contact_resolution="",
            status="in_progress",
        ),
    ]

    with open(written[2], newline="", encoding="utf-8") as f:
        mar_rows = list(csv.DictReader(f))
    assert mar_rows == [rows[1], rows[2]]

    # Second run into the same folder must stop and leave all files byte-identical
    before = {p: p.read_bytes() for p in written}
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        write_monthly(src, out_dir)
    for p, content in before.items():
        assert p.read_bytes() == content

    # Partial overlap must also stop before creating earlier files
    partial_dir = tmp_path / "partial"
    partial_dir.mkdir()
    existing_feb = partial_dir / "tickets_2026-02.csv"
    existing_feb.write_text("sentinel\n", encoding="utf-8")
    with pytest.raises(FileExistsError, match="tickets_2026-02.csv"):
        write_monthly(src, partial_dir, months=["2026-01", "2026-02"])
    assert not (partial_dir / "tickets_2026-01.csv").exists()
    assert existing_feb.read_text(encoding="utf-8") == "sentinel\n"


def test_main_cli_and_input_validation(tmp_path, capsys):
    rows = [
        _row(ticket_id="INC3001", opened_at="2026-01-12 09:00:00", first_response_at="2026-01-12 09:10:00",
             resolved_at="2026-01-12 10:00:00", closed_at="2026-01-16 10:00:00", status="closed"),
        _row(ticket_id="INC3002", opened_at="2026-02-12 09:00:00", first_response_at="2026-02-12 09:10:00",
             resolved_at="2026-02-12 10:00:00", closed_at="2026-02-16 10:00:00", status="closed"),
    ]
    src = tmp_path / "tickets.csv"
    _write_csv(src, rows)
    out_dir = tmp_path / "cli_out"

    rc = main(["--tickets", str(src), "--out-dir", str(out_dir), "--months", "2026-01,2026-02"])
    assert rc == 0
    assert (out_dir / "tickets_2026-01.csv").is_file()
    assert (out_dir / "tickets_2026-02.csv").is_file()
    assert check_file(out_dir / "tickets_2026-01.csv") == []
    assert check_file(out_dir / "tickets_2026-02.csv") == []
    assert len(capsys.readouterr().out.strip().splitlines()) == 2

    jan_bytes = (out_dir / "tickets_2026-01.csv").read_bytes()
    with pytest.raises(SystemExit):
        main(["--tickets", str(src), "--out-dir", str(out_dir), "--months", "2026-01"])
    assert (out_dir / "tickets_2026-01.csv").read_bytes() == jan_bytes

    with pytest.raises(ValueError, match="Invalid month"):
        snapshot(rows, "2026-13")

    bad_src = tmp_path / "bad.csv"
    bad_src.write_text("ticket_id,client\nINC1,Demo AG\n", encoding="utf-8")
    bad_out = tmp_path / "bad_out"
    with pytest.raises(ValueError, match="failed format check"):
        write_monthly(bad_src, bad_out)
    assert not bad_out.exists()
