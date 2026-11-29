"""Unit tests for tools/make_demo_pack.py (fast, no LibreOffice needed)."""
from __future__ import annotations

import csv
from pathlib import Path

from PIL import Image
import pytest

from servicebrief import batch
from tools import make_demo_pack


def _write_tiny_csv(path: Path) -> Path:
    fieldnames = [
        "number",
        "opened_at",
        "caller_id",
        "assigned_to",
        "opened_by",
        "priority",
        "state",
        "category",
        "contact_type",
        "assignment_group",
        "requester_email",
        "short_description",
    ]
    rows = [
        {
            "number": "INC0600001",
            "opened_at": "2026-10-01 08:15:00",
            "caller_id": "Anja Talwiesen",
            "assigned_to": "Lukas Meyer",
            "opened_by": "Benno Kieselbach",
            "priority": "3 - Moderate",
            "state": "Closed",
            "category": "Network",
            "contact_type": "email",
            "assignment_group": "Service Desk",
            "requester_email": "anja@brisenwerk.example",
            "short_description": "VPN reconnect issue",
        },
        {
            "number": "INC0600002",
            "opened_at": "2026-10-01 09:40:00",
            "caller_id": "Carla Felsenried",
            "assigned_to": "Nina Keller",
            "opened_by": "Dieter Hochmatten",
            "priority": "2 - High",
            "state": "Resolved",
            "category": "ERP",
            "contact_type": "phone",
            "assignment_group": "2nd Level",
            "requester_email": "carla@brisenwerk.example",
            "short_description": "Order screen slow",
        },
        {
            "number": "INC0600003",
            "opened_at": "2026-10-02 11:05:00",
            "caller_id": "Elke Sonnenbuehl",
            "assigned_to": "",
            "opened_by": "Elke Sonnenbuehl",
            "priority": "4 - Low",
            "state": "New",
            "category": "Workplace",
            "contact_type": "self-service",
            "assignment_group": "Service Desk",
            "requester_email": "elke@brisenwerk.example",
            "short_description": "Monitor stand request",
        },
    ]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_select_table_columns_excludes_person_columns():
    cols = [
        "number",
        "opened_at",
        "caller_id",
        "assigned_to",
        "opened_by",
        "Requester Name",
        "Requester Email",
        "Operator",
        "Operator group",
        "contact_type",
        "priority",
        "state",
    ]
    chosen = make_demo_pack.select_table_columns(cols, max_cols=8)
    for forbidden in ("caller_id", "assigned_to", "opened_by", "Requester Name", "Requester Email", "Operator"):
        assert forbidden not in chosen
    assert chosen == ["number", "opened_at", "priority", "state", "Operator group", "contact_type"]


def test_render_before_image_on_tiny_csv(tmp_path):
    csv_path = _write_tiny_csv(tmp_path / "tiny.csv")
    out_png = tmp_path / "before.png"

    result_path, rendered_cols = make_demo_pack.render_before_image(csv_path, out_png, max_rows=12, max_cols=8)

    assert result_path == out_png
    assert out_png.is_file()
    for person_col in ("caller_id", "assigned_to", "opened_by", "requester_email"):
        assert person_col not in rendered_cols
    assert len(rendered_cols) == 8
    assert "number" in rendered_cols and "priority" in rendered_cols

    with Image.open(out_png) as img:
        assert img.format == "PNG"
        width, height = img.size
        assert 400 <= width <= 3000
        assert 200 <= height <= 2000
        assert img.convert("RGB").getpixel((0, 0)) == (255, 255, 255)


def test_make_side_by_side(tmp_path):
    left_png = tmp_path / "before.png"
    right_png = tmp_path / "after.png"
    out_png = tmp_path / "before-after.png"

    Image.new("RGB", (320, 200), (240, 240, 240)).save(left_png, format="PNG")
    Image.new("RGB", (240, 340), (220, 235, 250)).save(right_png, format="PNG")

    result = make_demo_pack.make_side_by_side(left_png, right_png, out_png)

    assert result == out_png
    assert out_png.is_file()
    with Image.open(out_png) as img:
        assert img.format == "PNG"
        width, height = img.size
        assert width > 320 + 240
        assert height > 340
        assert img.convert("RGB").getpixel((0, 0)) == (255, 255, 255)


def test_select_client_row_accepts_ready_and_warn():
    rows = [
        batch.Row(client="Alpha AG", status=batch.READY, client_copy="alpha_2026-10_client.docx + PDF"),
        batch.Row(client="Beta GmbH", status=batch.WARN, client_copy="beta_2026-10_client.docx + PDF"),
    ]
    assert make_demo_pack.select_client_row(rows, "Alpha AG").status == batch.READY
    assert make_demo_pack.select_client_row(rows, "Beta GmbH").status == batch.WARN


@pytest.mark.parametrize(
    "rows,client,expected_fragment",
    [
        (
            [batch.Row(client="Brisenwerk Industrie AG", status=batch.PROBLEM, problem="leak hit", details="masked")],
            "Brisenwerk Industrie AG",
            "leak hit",
        ),
        (
            [batch.Row(client="Veltora Metallbau AG", status=batch.SKIPPED, details="no tickets")],
            "Veltora Metallbau AG",
            batch.SKIPPED,
        ),
        (
            [batch.Row(client="Other AG", status=batch.READY)],
            "Lindenquell Versand GmbH",
            "missing",
        ),
    ],
)
def test_select_client_row_stops_on_non_ready_status(rows, client, expected_fragment):
    with pytest.raises(RuntimeError) as exc_info:
        make_demo_pack.select_client_row(rows, client)
    msg = str(exc_info.value)
    assert client in msg
    assert expected_fragment in msg


def test_select_report_files_checks_both_docx_and_pdf(tmp_path):
    docx = tmp_path / "alpha_2026-10_client.docx"
    pdf_file = tmp_path / "alpha_2026-10_client.pdf"
    docx.write_bytes(b"docx")
    pdf_file.write_bytes(b"%PDF-1.4")

    rows = [batch.Row(client="Alpha AG", status=batch.READY, client_copy="alpha_2026-10_client.docx + PDF")]
    got_docx, got_pdf = make_demo_pack.select_report_files(rows, tmp_path, "Alpha AG", "client")
    assert got_docx == docx and got_pdf == pdf_file

    pdf_file.unlink()
    with pytest.raises(RuntimeError, match="Alpha AG"):
        make_demo_pack.select_report_files(rows, tmp_path, "Alpha AG", "client")


def test_check_inputs_refuses_out_inside_data(tmp_path):
    data_dir = tmp_path / "data"
    demo_dir = data_dir / "demo"
    demo_dir.mkdir(parents=True)
    (demo_dir / "tickets.csv").write_text("ticket_id\n1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="must not be inside"):
        make_demo_pack.check_inputs(demo_dir, data_dir / "demo_pack", data_root=data_dir)


def test_preferred_columns_come_first_and_people_stay_out():
    from tools.make_demo_pack import select_table_columns
    cols = ["sys_created_on", "assigned_to", "number", "caller_id", "priority", "opened_at", "impact"]
    got = select_table_columns(cols, max_cols=5)
    assert got == ["number", "opened_at", "priority", "sys_created_on", "impact"]
