"""Tests for tools/make_problem_demo.py using a tiny synthetic demo folder in tmp_path."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from servicebrief.leakcheck import find_leaks, read_names
from servicebrief.notes import NotesError, note_lines, read_notes
from servicebrief.sla_settings import read_settings
from servicebrief.ticket_format import COLUMNS, check_file, check_row
from tools import make_problem_demo

VELTORA = "Veltora Metallbau AG"
LINDENQUELL = "Lindenquell Versand GmbH"
BRISENWERK = "Brisenwerk Industrie AG"
ALTMOOR = "Altmoor Kliniken AG"
KORVENSTAL = "Korvenstal Logistik GmbH"


def _ticket_row(
    ticket_id: str,
    client: str,
    opened_date: str,
    ticket_type: str = "incident",
    priority: str = "P3",
    description: str = "Mailbox quota check",
) -> dict[str, str]:
    return {
        "ticket_id": ticket_id,
        "client": client,
        "type": ticket_type,
        "priority": priority,
        "category": "Email",
        "subcategory": "Mailbox quota",
        "channel": "portal",
        "assignment_group": "Service Desk",
        "opened_at": f"{opened_date} 09:00:00",
        "first_response_at": f"{opened_date} 09:10:00",
        "resolved_at": f"{opened_date} 10:00:00",
        "closed_at": f"{opened_date} 11:00:00",
        "status": "closed",
        "reassignment_count": "0",
        "reopen_count": "0",
        "first_contact_resolution": "true",
        "sla_response_met": "true",
        "sla_resolution_met": "true",
        "short_description": description,
    }


def _sla_toml(client: str) -> str:
    return (
        "# Made-up SLA settings for unit test.\n"
        f'client = "{client}"\n'
        "\n"
        "[business_hours]\n"
        'days = ["Mon", "Tue", "Wed", "Thu", "Fri"]\n'
        'start = "08:00"\n'
        'end = "18:00"\n'
        "\n"
        "[overall]\n"
        "resolution_target = 0.90\n"
        "response_target = 0.90\n"
        "\n"
        "[priority.P1]\n"
        "respond_within_hours = 0.25\n"
        "resolve_within_hours = 4\n"
        'clock = "24x7"\n'
        "response_target = 0.95\n"
        "resolution_target = 0.95\n"
        "\n"
        "[priority.P2]\n"
        "respond_within_hours = 0.5\n"
        "resolve_within_hours = 8\n"
        'clock = "24x7"\n'
        "response_target = 0.9\n"
        "resolution_target = 0.9\n"
        "\n"
        "[priority.P3]\n"
        "respond_within_hours = 4\n"
        "resolve_within_hours = 72\n"
        'clock = "24x7"\n'
        "response_target = 0.9\n"
        "resolution_target = 0.85\n"
        "\n"
        "[priority.P4]\n"
        "respond_within_hours = 8\n"
        "resolve_within_hours = 120\n"
        'clock = "24x7"\n'
        'response_target = "none"\n'
        "resolution_target = 0.8\n"
        "\n"
        "[holidays]\n"
        "2026 = [2026-01-01, 2026-08-01, 2026-12-25]\n"
    )


def _brisenwerk_notes(month: str = "2026-10") -> str:
    return (
        "# Made-up example notes for unit test.\n"
        f"Client: {BRISENWERK}\n"
        f"Month: {month}\n"
        "\n"
        "## Major incidents\n"
        "- 3 Oct: ERP slow for two hours after an update (P1).\n"
        "\n"
        "## Actions\n"
        "- Storage updates now go through a test system first.\n"
        "- Monthly backup line test added to the calendar.\n"
        "\n"
        "## Risks\n"
        "- Two 2nd Level staff are on leave in December.\n"
        "\n"
        "## Other\n"
        "- Office move planned for January.\n"
    )


def _write_utf8(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _build_tiny_demo(tmp_path: Path, rows: list[dict[str, str]] | None = None, month: str = "2026-10") -> Path:
    demo_dir = tmp_path / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)

    if rows is None:
        rows = [
            _ticket_row("INC0100001", VELTORA, "2026-09-20", "incident", "P2", "Older Veltora ticket"),
            _ticket_row("INC0100002", VELTORA, "2026-10-02", "incident", "P3", "Veltora Oct 1"),
            _ticket_row("REQ0300001", LINDENQUELL, "2026-10-03", "request", "P3", "Lindenquell Oct"),
            _ticket_row("REQ0100003", VELTORA, "2026-10-05", "request", "P4", "Veltora Oct 2"),
            _ticket_row("INC0600001", BRISENWERK, "2026-10-06", "incident", "P3", "Brisenwerk Oct"),
            _ticket_row("CHG0100004", VELTORA, "2026-10-10", "change", "P3", "Veltora Oct 3"),
        ]

    with open(demo_dir / "tickets.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    _write_utf8(
        demo_dir / "hours.csv",
        "client,team,date,measure,value,source\n"
        f"{VELTORA},Service Desk,2026-10-01,planned_hours,16,shift_plan\n",
    )
    _write_utf8(demo_dir / "staff_names.txt", "Zora Quellmatt\nBalthasar Lindner\n")
    _write_utf8(demo_dir / "sla_veltora.toml", _sla_toml(VELTORA))
    _write_utf8(demo_dir / "sla_brisenwerk.toml", _sla_toml(BRISENWERK))
    _write_utf8(demo_dir / f"notes_brisenwerk_{month}.txt", _brisenwerk_notes(month))
    return demo_dir


def _read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def test_tickets_keep_input_order_and_add_valid_altmoor_copies(tmp_path: Path) -> None:
    demo_dir = _build_tiny_demo(tmp_path)
    out_dir = tmp_path / "problems"

    make_problem_demo.make(demo_dir, out_dir)

    in_header, in_rows = _read_csv_rows(demo_dir / "tickets.csv")
    out_header, out_rows = _read_csv_rows(out_dir / "tickets.csv")

    assert out_header == in_header == COLUMNS
    assert out_rows[: len(in_rows)] == in_rows

    copies = out_rows[len(in_rows) :]
    assert len(copies) == 3
    assert [r["client"] for r in copies] == [ALTMOOR] * 3
    assert [r["ticket_id"] for r in copies] == ["ALT0100002", "ALT0100003", "ALT0100004"]

    source_veltora_oct = [r for r in in_rows if r["client"] == VELTORA and r["opened_at"].startswith("2026-10-")]
    for src, cpy in zip(source_veltora_oct, copies):
        for col in COLUMNS:
            if col not in ("ticket_id", "client"):
                assert cpy[col] == src[col]

    all_ids = [r["ticket_id"] for r in out_rows]
    assert len(all_ids) == len(set(all_ids))

    for offset, row in enumerate(copies, start=len(in_rows) + 2):
        assert check_row(row, offset) == []
    assert check_file(out_dir / "tickets.csv") == []


def test_altmoor_copy_caps_at_60_and_keeps_ids_unique_on_collisions(tmp_path: Path) -> None:
    rows: list[dict[str, str]] = [
        _ticket_row("INC0100001", VELTORA, "2026-10-01"),
        _ticket_row("REQ0100001", VELTORA, "2026-10-01", ticket_type="request"),
    ]
    for i in range(2, 65):
        day = f"2026-10-{(i % 28) + 1:02d}"
        rows.append(_ticket_row(f"INC010{i:04d}", VELTORA, day))

    demo_dir = _build_tiny_demo(tmp_path, rows=rows)
    out_dir = tmp_path / "problems"

    make_problem_demo.make(demo_dir, out_dir)
    _, out_rows = _read_csv_rows(out_dir / "tickets.csv")

    copies = out_rows[len(rows) :]
    assert len(copies) == 60
    assert all(r["client"] == ALTMOOR for r in copies)
    assert all(r["ticket_id"].startswith("ALT") for r in copies)
    assert copies[0]["ticket_id"] == "ALT0100001"
    assert copies[1]["ticket_id"] != copies[0]["ticket_id"]

    all_ids = [r["ticket_id"] for r in out_rows]
    assert len(all_ids) == len(set(all_ids))
    assert check_file(out_dir / "tickets.csv") == []


def test_output_files_sla_notes_expected_json_and_line_endings(tmp_path: Path) -> None:
    demo_dir = _build_tiny_demo(tmp_path)
    out_dir = tmp_path / "problems"

    returned = make_problem_demo.make(demo_dir, out_dir)

    expected_files = [
        out_dir / "tickets.csv",
        out_dir / "hours.csv",
        out_dir / "staff_names.txt",
        out_dir / "expected.json",
        out_dir / "README.md",
        out_dir / "sla" / "sla_veltora.toml",
        out_dir / "sla" / "sla_brisenwerk.toml",
        out_dir / "sla" / "sla_altmoor.toml",
        out_dir / "sla" / "sla_korvenstal.toml",
        out_dir / "notes" / "notes_brisenwerk.txt",
        out_dir / "notes" / "notes_altmoor.txt",
        out_dir / "notes" / "notes_veltora.txt",
    ]
    for path in expected_files:
        assert path.is_file(), f"missing expected file: {path}"
        assert b"\r\n" not in path.read_bytes(), f"expected LF line endings in {path}"

    sla_names = sorted(p.name for p in (out_dir / "sla").iterdir())
    assert sla_names == [
        "sla_altmoor.toml",
        "sla_brisenwerk.toml",
        "sla_korvenstal.toml",
        "sla_veltora.toml",
    ]
    assert not (out_dir / "sla" / "sla_lindenquell.toml").exists()

    assert (out_dir / "hours.csv").read_text(encoding="utf-8") == (demo_dir / "hours.csv").read_text(encoding="utf-8")
    assert (out_dir / "staff_names.txt").read_text(encoding="utf-8") == (demo_dir / "staff_names.txt").read_text(
        encoding="utf-8"
    )

    # Altmoor and Korvenstal SLA files differ from Veltora's only in the client line.
    veltora_sla_lines = (out_dir / "sla" / "sla_veltora.toml").read_text(encoding="utf-8").splitlines()
    altmoor_sla_lines = (out_dir / "sla" / "sla_altmoor.toml").read_text(encoding="utf-8").splitlines()
    korvenstal_sla_lines = (out_dir / "sla" / "sla_korvenstal.toml").read_text(encoding="utf-8").splitlines()

    altmoor_diffs = [(a, b) for a, b in zip(veltora_sla_lines, altmoor_sla_lines) if a != b]
    assert len(veltora_sla_lines) == len(altmoor_sla_lines)
    assert altmoor_diffs == [(f'client = "{VELTORA}"', f'client = "{ALTMOOR}"')]

    korvenstal_diffs = [(a, b) for a, b in zip(veltora_sla_lines, korvenstal_sla_lines) if a != b]
    assert len(veltora_sla_lines) == len(korvenstal_sla_lines)
    assert korvenstal_diffs == [(f'client = "{VELTORA}"', f'client = "{KORVENSTAL}"')]

    read_settings(out_dir / "sla" / "sla_veltora.toml", VELTORA)
    read_settings(out_dir / "sla" / "sla_brisenwerk.toml", BRISENWERK)
    read_settings(out_dir / "sla" / "sla_altmoor.toml", ALTMOOR)
    read_settings(out_dir / "sla" / "sla_korvenstal.toml", KORVENSTAL)

    # Brisenwerk notes: leak line added as last point under Actions and caught by leak check.
    brisenwerk_notes = read_notes(out_dir / "notes" / "notes_brisenwerk.txt", BRISENWERK, "2026-10")
    assert brisenwerk_notes["Actions"][-1] == "Follow-up call arranged with Zora Quellmatt"
    staff_names = read_names(out_dir / "staff_names.txt")
    assert find_leaks(note_lines(out_dir / "notes" / "notes_brisenwerk.txt"), staff_names)

    # Altmoor notes (changed by Claude): right month, but a badly written line that notes.py stops on.
    with pytest.raises(NotesError, match="start each point with"):
        read_notes(out_dir / "notes" / "notes_altmoor.txt", ALTMOOR, "2026-10")
    assert not find_leaks(note_lines(out_dir / "notes" / "notes_altmoor.txt"), staff_names)

    # Veltora notes: valid for 2026-10, one point under Other, no leaks.
    veltora_notes = read_notes(out_dir / "notes" / "notes_veltora.txt", VELTORA, "2026-10")
    assert veltora_notes["Other"] == ["Monthly review meeting moved to the second Tuesday."]
    assert not find_leaks(note_lines(out_dir / "notes" / "notes_veltora.txt"), staff_names)

    expected = {
        "month": "2026-10",
        "clients": {
            VELTORA: "ready",
            LINDENQUELL: "missing SLA settings",
            BRISENWERK: "leak hit",
            ALTMOOR: "notes problem",
            KORVENSTAL: "missing data",
        },
    }
    assert returned == expected
    assert json.loads((out_dir / "expected.json").read_text(encoding="utf-8")) == expected

    readme = (out_dir / "README.md").read_text(encoding="utf-8")
    assert "made-up" in readme.lower()
    assert "make_problem_demo.py" in readme


def test_second_run_over_own_folder_works(tmp_path: Path) -> None:
    demo_dir = _build_tiny_demo(tmp_path)
    out_dir = tmp_path / "problems"

    make_problem_demo.main(["--demo", str(demo_dir), "--out", str(out_dir)])
    stale = out_dir / "stale.txt"
    _write_utf8(stale, "old file\n")
    assert stale.exists()

    make_problem_demo.main(["--demo", str(demo_dir), "--out", str(out_dir)])
    assert not stale.exists()
    assert (out_dir / "expected.json").is_file()
    assert check_file(out_dir / "tickets.csv") == []


def test_folder_without_expected_json_is_never_deleted(tmp_path: Path) -> None:
    demo_dir = _build_tiny_demo(tmp_path)
    foreign_dir = tmp_path / "keep_me"
    foreign_dir.mkdir()
    sentinel = foreign_dir / "important.txt"
    _write_utf8(sentinel, "do not delete\n")

    with pytest.raises(SystemExit, match="expected.json"):
        make_problem_demo.main(["--demo", str(demo_dir), "--out", str(foreign_dir)])

    assert foreign_dir.is_dir()
    assert sentinel.read_text(encoding="utf-8") == "do not delete\n"

    with pytest.raises(FileExistsError, match="expected.json"):
        make_problem_demo.make(demo_dir, foreign_dir)

    assert foreign_dir.is_dir()
    assert sentinel.read_text(encoding="utf-8") == "do not delete\n"
