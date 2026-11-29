"""Step 17: broken and messy exports must stop clearly (never give a wrong report quietly).

35 independent cases across all five ticket tools (ServiceNow, Jira SM, TOPdesk, Freshservice, Zendesk,
including German interface maps), using made-up data only.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from servicebrief import figures
from servicebrief.readers import mapped, matching
from servicebrief.readers.mapped import ReaderStop
from servicebrief.readers.matching import CannotMatch


def _first_key_for(value_map: dict[str, str], wanted: str) -> str:
    for key, val in value_map.items():
        if val == wanted:
            return key
    return next(iter(value_map))


def _row_from_map(base: dict, index: int = 1) -> dict[str, str]:
    """Build one clean, valid export row from a tool map's own column names (made-up data only)."""
    row: dict[str, str] = {}
    if "column" in base.get("client", {}):
        row[base["client"]["column"]] = "Demo AG"

    col_samples = {
        "ticket_id": f"T-{index:04d}",
        "category": "Workplace",
        "subcategory": "Laptop",
        "assignment_group": "Service Desk",
        "short_description": f"Printer check {index}",
    }
    for target, col in base.get("columns", {}).items():
        row[col] = col_samples.get(target, "Demo")

    wanted_values = {
        "type": "incident",
        "priority": "P2",
        "status": "resolved",
        "channel": "email",
    }
    for target, spec in base.get("values", {}).items():
        if "fixed" not in spec:
            row[spec["column"]] = _first_key_for(spec["map"], wanted_values.get(target, ""))

    fmt = (base.get("date_formats") or [base.get("date_format", "%Y-%m-%d %H:%M:%S")])[0]
    tz = None
    if "%z" in fmt:
        off = (base.get("allowed_offsets") or ["+0100"])[0]
        sign = 1 if off[0] == "+" else -1
        tz = timezone(timedelta(hours=sign * int(off[1:3]), minutes=sign * int(off[3:5])))
    opened = datetime(2026, 10, 5, 9, 0, 0, tzinfo=tz)
    date_samples = {
        "opened_at": opened,
        "first_response_at": opened + timedelta(minutes=15),
        "resolved_at": opened + timedelta(hours=2),
        "closed_at": opened + timedelta(hours=3),
    }
    for target, col in base.get("dates", {}).items():
        row[col] = date_samples.get(target, opened).strftime(fmt)

    for col in base.get("minutes_after_open", {}).values():
        row[col] = "15"

    for spec in base.get("counts", {}).values():
        row[spec["column"]] = str(1 + spec.get("minus", 0))

    for spec in base.get("flags", {}).values():
        row[spec["column"]] = _first_key_for(spec["map"], "true")

    for spec in base.get("yes_no_counts", {}).values():
        row[spec["column"]] = spec["no"]

    for spec in base.get("flag_from_target", {}).values():
        row.setdefault(spec["done"], (opened + timedelta(hours=2)).strftime(fmt))
        row.setdefault(spec["target"], (opened + timedelta(hours=4)).strftime(fmt))

    if "tags" in base:
        first_tag = next(iter(base["tags"].get("true_flags", {})), "")
        row[base["tags"]["column"]] = first_tag

    people = ["Mia Muster", "Luca Beispiel", "Nora Test"]
    for i, col in enumerate(base.get("person_columns", [])):
        row[col] = people[i % len(people)]

    for col in base.get("email_columns", []):
        row[col] = "luca.beispiel@demo.example"

    return row


def _default_encoding(base: dict) -> str:
    enc = base.get("encoding", "utf-8")
    return enc[0] if isinstance(enc, list) else enc


def _write_export(
    path: Path,
    base: dict,
    rows: list[dict[str, str]],
    *,
    fieldnames: list[str] | None = None,
    delimiter: str | None = None,
    encoding: str | None = None,
) -> Path:
    cols = fieldnames if fieldnames is not None else list(rows[0].keys())
    delim = base.get("delimiter", ",") if delimiter is None else delimiter
    enc = _default_encoding(base) if encoding is None else encoding
    with path.open("w", newline="", encoding=enc) as handle:
        writer = csv.DictWriter(handle, fieldnames=cols, delimiter=delim)
        writer.writeheader()
        for r in rows:
            writer.writerow({c: r.get(c, "") for c in cols})
    return path


# ===========================================================================
# 1. Dates
# ===========================================================================


def test_dates_mix_of_two_date_forms_in_one_column_stops(tmp_path: Path) -> None:
    """Case 1 (ServiceNow): ISO and dot dates mixed in opened_at stop both mapped.read and matching.questions."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r2["opened_at"] = "06.10.2026 09:00:00"
    p = _write_export(tmp_path / "mixed_dates.csv", base, [r1, r2])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "servicenow")
    assert "not in the expected format" in str(exc.value)
    assert "06.10.2026 09:00:00" in str(exc.value)

    with pytest.raises(CannotMatch) as m_exc:
        matching.questions(p, base, matching.new_matches("servicenow"))
    assert "dates in this export" in str(m_exc.value)


def test_dates_impossible_calendar_day_31_feb_stops(tmp_path: Path) -> None:
    """Case 2 (TOPdesk DE): '31.02.2026 10:00' matches punctuation/digits but stops as an impossible date."""
    base = mapped.load_map("topdesk_de")
    r1 = _row_from_map(base, 1)
    r1["Meldungsdatum"] = "31.02.2026 10:00"
    p = _write_export(tmp_path / "feb31.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "topdesk_de")
    assert "not in the expected format" in str(exc.value)
    assert "31.02.2026 10:00" in str(exc.value)

    with pytest.raises(CannotMatch) as m_exc:
        matching.questions(p, base, matching.new_matches("topdesk_de"))
    assert "31.02.2026 10:00" in str(m_exc.value)


def test_dates_hour_24_00_stops(tmp_path: Path) -> None:
    """Case 3 (Freshservice): '24:00:00' midnight notation is rejected rather than rolled silently."""
    base = mapped.load_map("freshservice")
    r1 = _row_from_map(base, 1)
    r1["Created Date"] = "2026-10-05 24:00:00"
    r1["First Responded Time"] = "2026-10-06 00:15:00"
    r1["Resolved Time"] = "2026-10-06 01:00:00"
    r1["Closed Time"] = "2026-10-06 02:00:00"
    p = _write_export(tmp_path / "hour24.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "freshservice")
    assert "not in the expected format" in str(exc.value)
    assert "24:00:00" in str(exc.value)

    with pytest.raises(CannotMatch) as m_exc:
        matching.questions(p, base, matching.new_matches("freshservice"))
    assert "24:00:00" in str(m_exc.value)


def test_dates_empty_opened_date_on_one_row_stops(tmp_path: Path) -> None:
    """Case 4 (Jira): one row with an empty Created date stops mapped.read naming the ticket and reason."""
    base = mapped.load_map("jira")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r2["Issue key"] = "SD-0002"
    r2["Created"] = ""
    p = _write_export(tmp_path / "blank_opened.csv", base, [r1, r2])

    assert matching.questions(p, base, matching.new_matches("jira")) == []
    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "jira")
    msg = str(exc.value)
    assert "do not fit the common format" in msg
    assert "SD-0002" in msg
    assert "required column 'opened_at' is blank" in msg


def test_dates_resolved_before_opened_stops(tmp_path: Path) -> None:
    """Case 5 (Zendesk): a ticket whose Solved at is earlier than Created at stops mapped.read."""
    base = mapped.load_map("zendesk")
    r1 = _row_from_map(base, 1)
    r1["ID"] = "1001"
    r1["Created at"] = "2026-10-05 10:00:00 +0200"
    r1["Solved at"] = "2026-10-05 09:00:00 +0200"
    p = _write_export(tmp_path / "neg_duration.csv", base, [r1])

    assert matching.questions(p, base, matching.new_matches("zendesk")) == []
    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "zendesk")
    msg = str(exc.value)
    assert "do not fit the common format" in msg
    assert "'resolved_at' is before 'opened_at'" in msg


def test_dates_two_digit_year_in_four_digit_hyphen_map_stops(tmp_path: Path) -> None:
    """Case 6 (TOPdesk): two-digit years ('05-10-26 09:00') in a '%d-%m-%Y %H:%M' map stop cleanly."""
    base = mapped.load_map("topdesk")
    r1 = _row_from_map(base, 1)
    r1["Call date"] = "05-10-26 09:00"
    r1["Response date"] = "05-10-26 09:15"
    r1["Completed date"] = "05-10-26 11:00"
    r1["Closed date"] = "05-10-26 12:00"
    r1["Target date"] = "05-10-26 13:00"
    p = _write_export(tmp_path / "yy_hyphen.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "topdesk")
    assert "not in the expected format" in str(exc.value)

    with pytest.raises(CannotMatch) as m_exc:
        matching.questions(p, base, matching.new_matches("topdesk"))
    assert "dates in this export" in str(m_exc.value)


def test_dates_two_digit_year_in_four_digit_dot_map_asks_date_question(tmp_path: Path) -> None:
    """Case 7 (TOPdesk DE): '25.10.26 09:00' stops mapped.read alone, and matching.questions asks id='date'."""
    base = mapped.load_map("topdesk_de")
    r1 = _row_from_map(base, 1)
    r1["Meldungsdatum"] = "25.10.26 09:00"
    r1["Reaktionsdatum"] = "25.10.26 09:15"
    r1["Erledigt am"] = "25.10.26 11:00"
    r1["Abgeschlossen am"] = "25.10.26 12:00"
    r1["Zieldatum"] = "25.10.26 13:00"
    p = _write_export(tmp_path / "yy_dot.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "topdesk_de")
    assert "not in the expected format" in str(exc.value)

    matches = matching.new_matches("topdesk_de")
    qs = matching.questions(p, base, matches)
    assert [q.id for q in qs] == ["date"]
    assert [code for code, _ in qs[0].options] == ["%d.%m.%y %H:%M"]

    matching.answer(matches, qs[0], "%d.%m.%y %H:%M")
    rows, rejects, _, _ = mapped.read(p, "topdesk_de", mapping=matching.effective(base, matches))
    assert rejects == []
    assert rows[0]["opened_at"] == "2026-10-25 09:00:00"


# ===========================================================================
# 2. Excel trouble saved to CSV
# ===========================================================================


def test_excel_xlsx_binary_renamed_to_csv_stops_in_both_reader_and_matching(tmp_path: Path) -> None:
    """Case 8 (ServiceNow): an .xlsx workbook saved/renamed as .csv stops with 'Excel file' advice."""
    base = mapped.load_map("servicenow")
    p = tmp_path / "incident_export.csv"
    p.write_bytes(b"PK\x03\x04\x14\x00\x06\x00fake-xlsx-zip-payload")

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "servicenow")
    assert "Excel file" in str(exc.value)

    with pytest.raises(CannotMatch) as m_exc:
        matching.questions(p, base, matching.new_matches("servicenow"))
    assert "Excel file" in str(m_exc.value)


def test_excel_float_1_0_in_count_column_stops(tmp_path: Path) -> None:
    """Case 9 (ServiceNow): '1.0' written by Excel in reassignment_count stops mapped.read."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r1["reassignment_count"] = "1.0"
    p = _write_export(tmp_path / "float_count.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "servicenow")
    msg = str(exc.value)
    assert "unknown value(s)" in msg
    assert "whole number" in msg
    assert "1.0" in msg


def test_excel_ticket_number_without_leading_zeros_reads_but_comma_decimal_count_stops(tmp_path: Path) -> None:
    """Case 10 (Zendesk & ServiceNow DE): stripped leading zeros in ticket_id read fine, but count '1,5' stops."""
    zd_base = mapped.load_map("zendesk")
    zd_row = _row_from_map(zd_base, 1)
    zd_row["ID"] = "105"  # was 000105 before Excel stripped leading zeros
    zd_row["Group stations"] = "2"
    zd_row["Reopens"] = "0"
    zd_path = _write_export(tmp_path / "zd_no_zeros.csv", zd_base, [zd_row])

    assert matching.questions(zd_path, zd_base, matching.new_matches("zendesk")) == []
    rows, rejects, _, _ = mapped.read(zd_path, "zendesk")
    assert rejects == []
    assert rows[0]["ticket_id"] == "105"
    assert rows[0]["reassignment_count"] == "1"
    assert rows[0]["reopen_count"] == "0"

    sn_de = mapped.load_map("servicenow_de")
    de_row = _row_from_map(sn_de, 1)
    de_row["Nummer"] = "42"
    de_row["Anzahl Neuzuweisungen"] = "1,5"
    de_path = _write_export(tmp_path / "sn_de_comma_count.csv", sn_de, [de_row])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(de_path, "servicenow_de")
    msg = str(exc.value)
    assert "unknown value(s)" in msg
    assert "whole number" in msg
    assert "1,5" in msg


def test_excel_formula_text_in_count_column_stops(tmp_path: Path) -> None:
    """Case 11 (TOPdesk): '=SUM(A1:A3)' in a count column stops mapped.read as a non-whole number."""
    base = mapped.load_map("topdesk")
    r1 = _row_from_map(base, 1)
    r1["Number of reassignments"] = "=SUM(A1:A3)"
    p = _write_export(tmp_path / "formula_count.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "topdesk")
    msg = str(exc.value)
    assert "unknown value(s)" in msg
    assert "whole number" in msg
    assert "=SUM(A1:A3)" in msg


def test_excel_formula_text_in_client_or_category_cell_stops(tmp_path: Path) -> None:
    """Case 12 (ServiceNow): '=SUM(A1:A3)' exported in company/category cells must stop, not become a client/formula."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r1["company"] = "=SUM(A1:A3)"
    r1["category"] = "=SUM(A1:A3)"
    p = _write_export(tmp_path / "formula_text_cols.csv", base, [r1])

    with pytest.raises(ReaderStop):
        mapped.read(p, "servicenow")


def test_excel_uppercase_booleans_in_flag_columns_ask_and_stop_unmatched(tmp_path: Path) -> None:
    """Case 13 (ServiceNow): Excel converting 'true'/'false' to 'TRUE'/'FALSE' asks value questions or stops."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r1["made_sla"] = "TRUE"
    r1["u_response_sla_met"] = "TRUE"
    r1["u_first_contact_resolution"] = "FALSE"
    p = _write_export(tmp_path / "upper_bools.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "servicenow")
    assert "unknown value(s)" in str(exc.value)
    assert "TRUE" in str(exc.value)

    matches = matching.new_matches("servicenow")
    qs = matching.questions(p, base, matches)
    assert {q.id for q in qs} == {
        "val:sla_resolution_met:TRUE",
        "val:sla_response_met:TRUE",
        "val:first_contact_resolution:FALSE",
    }
    for q in qs:
        matching.answer(matches, q, "true" if q.id.endswith(":TRUE") else "false")

    rows, rejects, _, _ = mapped.read(p, "servicenow", mapping=matching.effective(base, matches))
    assert rejects == []
    assert rows[0]["sla_resolution_met"] == "true"
    assert rows[0]["first_contact_resolution"] == "false"


def test_excel_merged_cell_gap_empty_client_on_following_rows_stops(tmp_path: Path) -> None:
    """Case 14 (Freshservice): vertical merged client cells leaving blank Department on rows 2-3 stop mapped.read."""
    base = mapped.load_map("freshservice")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r3 = _row_from_map(base, 3)
    r2["Department"] = ""
    r3["Department"] = ""
    p = _write_export(tmp_path / "merged_client.csv", base, [r1, r2, r3])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "freshservice")
    msg = str(exc.value)
    assert "2 row(s) do not fit the common format" in msg
    assert "required column 'client' is blank" in msg


def test_excel_trailing_short_totals_row_stops(tmp_path: Path) -> None:
    """Case 15 (TOPdesk): a trailing short summary line 'Total;;;;42' stops with wrong number of cells."""
    base = mapped.load_map("topdesk")
    p = _write_export(tmp_path / "totals_short.csv", base, [_row_from_map(base, 1)])
    with p.open("a", newline="", encoding="utf-8") as handle:
        handle.write("Total;;;;42\r\n")

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "topdesk")
    assert "wrong number of cells" in str(exc.value)


def test_excel_trailing_full_width_totals_row_stops(tmp_path: Path) -> None:
    """Case 16 (TOPdesk): a full-width Excel totals row ('Total' + '42', rest blank) stops mapped.read."""
    base = mapped.load_map("topdesk")
    r1 = _row_from_map(base, 1)
    totals = {col: "" for col in r1}
    totals["Incident number"] = "Total"
    totals["Number of reassignments"] = "42"
    p = _write_export(tmp_path / "totals_full.csv", base, [r1, totals])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "topdesk")
    msg = str(exc.value)
    assert "do not fit the common format" in msg
    assert "unknown value(s)" in msg


# ===========================================================================
# 3. Structure
# ===========================================================================


def test_structure_header_row_repeated_in_middle_stops(tmp_path: Path) -> None:
    """Case 17 (ServiceNow): concatenating two exports with the header repeated in the middle stops cleanly."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    mid_header = {col: col for col in r1}
    p = _write_export(tmp_path / "repeated_header.csv", base, [r1, mid_header, r2])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "servicenow")
    msg = str(exc.value)
    assert "not in the expected format" in msg
    assert "unknown value(s)" in msg

    with pytest.raises(CannotMatch) as m_exc:
        matching.questions(p, base, matching.new_matches("servicenow"))
    assert "dates in this export" in str(m_exc.value)


def test_structure_export_title_line_above_header_stops(tmp_path: Path) -> None:
    """Case 18 (Freshservice): an export title row above the real column header stops as missing columns."""
    base = mapped.load_map("freshservice")
    r1 = _row_from_map(base, 1)
    cols = list(r1.keys())
    p = tmp_path / "title_above_header.csv"
    with p.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Freshservice Monthly Ticket Report - October 2026"])
        writer.writerow(cols)
        writer.writerow([r1[c] for c in cols])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "freshservice")
    assert "missing column(s)" in str(exc.value)

    with pytest.raises(CannotMatch) as m_exc:
        matching.questions(p, base, matching.new_matches("freshservice"))
    assert "missing column(s)" in str(m_exc.value)


def test_structure_utf8_bom_plus_semicolons_reads_or_asks_delimiter(tmp_path: Path) -> None:
    """Case 19 (TOPdesk & Freshservice): UTF-8 BOM + ';' reads directly on TOPdesk and asks delimiter on Freshservice."""
    td_base = mapped.load_map("topdesk")
    td_path = _write_export(
        tmp_path / "td_bom_semi.csv",
        td_base,
        [_row_from_map(td_base, 1)],
        delimiter=";",
        encoding="utf-8-sig",
    )
    assert td_path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert matching.questions(td_path, td_base, matching.new_matches("topdesk")) == []
    td_rows, td_rejects, _, _ = mapped.read(td_path, "topdesk")
    assert td_rejects == []
    assert td_rows[0]["ticket_id"] == "T-0001"

    fs_base = mapped.load_map("freshservice")
    fs_path = _write_export(
        tmp_path / "fs_bom_semi.csv",
        fs_base,
        [_row_from_map(fs_base, 1)],
        delimiter=";",
        encoding="utf-8-sig",
    )
    assert fs_path.read_bytes().startswith(b"\xef\xbb\xbf")
    with pytest.raises(ReaderStop) as exc:
        mapped.read(fs_path, "freshservice")
    assert "missing column(s)" in str(exc.value)

    matches = matching.new_matches("freshservice")
    qs = matching.questions(fs_path, fs_base, matches)
    assert [q.id for q in qs] == ["delimiter"]
    matching.answer(matches, qs[0], ";")
    fs_rows, fs_rejects, _, _ = mapped.read(fs_path, "freshservice", mapping=matching.effective(fs_base, matches))
    assert fs_rejects == []
    assert fs_rows[0]["ticket_id"] == "T-0001"


def test_structure_windows_crlf_inside_quoted_cell_reads_cleanly(tmp_path: Path) -> None:
    """Case 20 (Jira): Windows CRLF line breaks inside a quoted Summary cell stay one row end-to-end."""
    base = mapped.load_map("jira")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r1["Summary"] = "VPN drops every hour\r\nUser rebooted router\r\nStill failing"
    p = _write_export(tmp_path / "quoted_crlf.csv", base, [r1, r2])

    assert matching.questions(p, base, matching.new_matches("jira")) == []
    rows, rejects, _, _ = mapped.read(p, "jira")
    assert len(rows) == 2
    assert rejects == []
    assert rows[0]["short_description"] == "VPN drops every hour\r\nUser rebooted router\r\nStill failing"

    common = tmp_path / "common.csv"
    mapped.write(rows, common)
    df, loaded_rows = figures.load(common)
    assert len(df) == 2
    assert len(loaded_rows) == 2


def test_structure_cutoff_last_line_with_fewer_cells_stops(tmp_path: Path) -> None:
    """Case 21 (Zendesk): a truncated final line with fewer cells stops with 'wrong number of cells'."""
    base = mapped.load_map("zendesk")
    p = _write_export(tmp_path / "cutoff.csv", base, [_row_from_map(base, 1)])
    with p.open("a", newline="", encoding="utf-8") as handle:
        handle.write("Demo AG,T-0002,Service Desk")

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "zendesk")
    msg = str(exc.value)
    assert "wrong number of cells" in msg
    assert "cut-off line" in msg


def test_structure_unclosed_quote_on_last_column_does_not_swallow_next_ticket(tmp_path: Path) -> None:
    """Case 22 (ServiceNow): an unclosed quote on row 1's last column must stop, never swallow row 2 quietly."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r2["priority"] = "1 - Critical"
    r2["made_sla"] = "false"
    r2["assigned_to"] = "Reto Keller"
    r2["caller_id"] = "Eva Meier"
    r2["short_description"] = "Core switch down"

    cols = [c for c in r1 if c != "short_description"] + ["short_description"]
    raw = (
        ",".join(cols) + "\r\n"
        + ",".join(r1[c] for c in cols[:-1]) + ',"Printer jammed on floor 2\r\n'
        + ",".join(r2[c] for c in cols) + "\r\n"
    )
    p = tmp_path / "unclosed_quote.csv"
    p.write_text(raw, encoding="utf-8", newline="")

    with pytest.raises(ReaderStop):
        mapped.read(p, "servicenow")


def test_structure_extra_empty_column_at_end_of_every_row(tmp_path: Path) -> None:
    """Case 23 (Freshservice): an extra empty column across header+rows reads cleanly; on data rows only, stops."""
    base = mapped.load_map("freshservice")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    cols = list(r1.keys())

    with_header_empty = tmp_path / "trailing_col_all.csv"
    with with_header_empty.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(cols + [""])
        writer.writerow([r1[c] for c in cols] + [""])
        writer.writerow([r2[c] for c in cols] + [""])

    assert matching.questions(with_header_empty, base, matching.new_matches("freshservice")) == []
    rows, rejects, _, _ = mapped.read(with_header_empty, "freshservice")
    assert len(rows) == 2
    assert rejects == []
    assert [r["ticket_id"] for r in rows] == ["T-0001", "T-0002"]

    data_only_empty = tmp_path / "trailing_col_data_only.csv"
    with data_only_empty.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(cols)
        writer.writerow([r1[c] for c in cols] + [""])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(data_only_empty, "freshservice")
    assert "wrong number of cells" in str(exc.value)


def test_structure_duplicated_mapped_column_name_stops(tmp_path: Path) -> None:
    """Case 24 (Jira): two 'Priority' columns in the header stop mapped.read as ambiguous."""
    base = mapped.load_map("jira")
    r1 = _row_from_map(base, 1)
    cols = list(r1.keys())
    p = tmp_path / "dup_priority.csv"
    with p.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(cols + ["Priority"])
        writer.writerow([r1[c] for c in cols] + ["Low"])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "jira")
    msg = str(exc.value)
    assert "Priority" in msg
    assert "appear more than once" in msg


# ===========================================================================
# 4. Values
# ===========================================================================


def test_values_priority_with_extra_spaces_reads_cleanly(tmp_path: Path) -> None:
    """Case 25 (Zendesk): surrounding spaces on a known priority ('  high ') are stripped and mapped to P2."""
    base = mapped.load_map("zendesk")
    r1 = _row_from_map(base, 1)
    r1["Priority"] = "  high "
    p = _write_export(tmp_path / "spaced_priority.csv", base, [r1])

    assert matching.questions(p, base, matching.new_matches("zendesk")) == []
    rows, rejects, _, _ = mapped.read(p, "zendesk")
    assert rejects == []
    assert rows[0]["priority"] == "P2"


def test_values_priority_different_case_high_asks_or_stops(tmp_path: Path) -> None:
    """Case 26 (Zendesk): 'HIGH' in all caps is not guessed; mapped.read stops and matching.questions asks."""
    base = mapped.load_map("zendesk")
    r1 = _row_from_map(base, 1)
    r1["Priority"] = "HIGH"
    p = _write_export(tmp_path / "caps_priority.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "zendesk")
    assert "unknown value(s)" in str(exc.value)
    assert "HIGH" in str(exc.value)

    matches = matching.new_matches("zendesk")
    qs = matching.questions(p, base, matches)
    assert [q.id for q in qs] == ["val:priority:HIGH"]
    matching.answer(matches, qs[0], "P2")
    rows, rejects, _, _ = mapped.read(p, "zendesk", mapping=matching.effective(base, matches))
    assert rejects == []
    assert rows[0]["priority"] == "P2"


def test_values_status_missing_from_map_asks_or_stops(tmp_path: Path) -> None:
    """Case 27 (Freshservice): 'Waiting on Customer' stops mapped.read alone and asks val:status in matching."""
    base = mapped.load_map("freshservice")
    r1 = _row_from_map(base, 1)
    r1["Status"] = "Waiting on Customer"
    r1["Resolved Time"] = ""
    r1["Closed Time"] = ""
    p = _write_export(tmp_path / "custom_status.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "freshservice")
    assert "unknown value(s)" in str(exc.value)
    assert "Waiting on Customer" in str(exc.value)

    matches = matching.new_matches("freshservice")
    qs = matching.questions(p, base, matches)
    assert [q.id for q in qs] == ["val:status:Waiting on Customer"]
    matching.answer(matches, qs[0], "on_hold")
    rows, rejects, _, _ = mapped.read(p, "freshservice", mapping=matching.effective(base, matches))
    assert rejects == []
    assert rows[0]["status"] == "on_hold"


def test_values_same_ticket_number_twice_for_one_client_stops_in_mapped_read(tmp_path: Path) -> None:
    """Case 28 (Jira): two rows with the same ticket_id for one client should stop in mapped.read itself."""
    base = mapped.load_map("jira")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r1["Issue key"] = "SD-0100"
    r2["Issue key"] = "SD-0100"
    p = _write_export(tmp_path / "dup_ticket.csv", base, [r1, r2])

    with pytest.raises(ReaderStop):
        mapped.read(p, "jira")


def test_values_same_ticket_number_caught_by_figures_load_and_allowed_across_clients(tmp_path: Path) -> None:
    """Case 29 (Jira): figures.load stops duplicate (client, ticket_id), while two different clients may share an ID."""
    base = mapped.load_map("jira")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r1["Issue key"] = "SD-0100"
    r2["Issue key"] = "SD-0100"
    dup_export = _write_export(tmp_path / "dup_same_client.csv", base, [r1, r2])

    # Step 17: the reader itself now stops (fixed after case 28); figures.load still guards a hand-made file.
    with pytest.raises(ReaderStop, match="appear more than once for the same client"):
        mapped.read(dup_export, "jira")
    good, _, _, _ = mapped.read(_write_export(tmp_path / "one.csv", base, [r1]), "jira")
    dup_common = tmp_path / "dup_common.csv"
    mapped.write(good + good, dup_common)
    with pytest.raises(figures.InvalidTickets) as exc:
        figures.load(dup_common)
    assert "appears twice for client 'Demo AG'" in str(exc.value)

    r2_other = dict(r2)
    r2_other["Custom field (Organizations)"] = "Muster GmbH"
    two_clients_export = _write_export(tmp_path / "same_id_two_clients.csv", base, [r1, r2_other])
    ok_rows, ok_rejects, _, _ = mapped.read(two_clients_export, "jira")
    assert ok_rejects == []
    ok_common = tmp_path / "ok_common.csv"
    mapped.write(ok_rows, ok_common)
    df, loaded = figures.load(ok_common)
    assert len(df) == 2 and len(loaded) == 2


def test_values_empty_ticket_number_stops(tmp_path: Path) -> None:
    """Case 30 (TOPdesk): a row with a blank/whitespace Incident number stops mapped.read."""
    base = mapped.load_map("topdesk")
    r1 = _row_from_map(base, 1)
    r1["Incident number"] = "   "
    p = _write_export(tmp_path / "blank_id.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "topdesk")
    msg = str(exc.value)
    assert "do not fit the common format" in msg
    assert "required column 'ticket_id' is blank" in msg


def test_values_client_name_with_extra_internal_space_is_not_split_quietly(tmp_path: Path) -> None:
    """Case 31 (Freshservice): 'Demo  AG' on a hand-edited row must not split one client into two half-reports."""
    base = mapped.load_map("freshservice")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r1["Department"] = "Demo AG"
    r2["Department"] = "Demo  AG"
    p = _write_export(tmp_path / "double_space_client.csv", base, [r1, r2])

    rows, rejects, _, _ = mapped.read(p, "freshservice")
    assert rejects == []
    assert [r["client"] for r in rows] == ["Demo AG", "Demo AG"]


# ===========================================================================
# 5. Time zones
# ===========================================================================


def test_timezones_zendesk_utc_plus_0000_stops_and_asks_offset(tmp_path: Path) -> None:
    """Case 32 (Zendesk): '+0000' stops mapped.read and produces offset:+0000 in matching.questions."""
    base = mapped.load_map("zendesk")
    r1 = _row_from_map(base, 1)
    r1["Created at"] = "2026-10-05 09:00:00 +0000"
    r1["Solved at"] = "2026-10-05 11:00:00 +0000"
    p = _write_export(tmp_path / "zd_utc.csv", base, [r1])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "zendesk")
    assert "time zone" in str(exc.value)
    assert "+0000" in str(exc.value)

    matches = matching.new_matches("zendesk")
    qs = matching.questions(p, base, matches)
    assert [q.id for q in qs] == ["offset:+0000"]
    with pytest.raises(CannotMatch) as m_exc:
        matching.answer(matches, qs[0], "no")
    assert "time zone" in str(m_exc.value)


def test_timezones_zendesk_two_unallowed_zones_in_one_file_stop_and_ask_both(tmp_path: Path) -> None:
    """Case 33 (Zendesk): '+0000' and '-0500' in one file stop mapped.read and ask both offset questions."""
    base = mapped.load_map("zendesk")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r1["Created at"] = "2026-10-05 09:00:00 +0000"
    r1["Solved at"] = "2026-10-05 11:00:00 +0000"
    r2["Created at"] = "2026-10-06 09:00:00 -0500"
    r2["Solved at"] = "2026-10-06 11:00:00 -0500"
    p = _write_export(tmp_path / "zd_two_zones.csv", base, [r1, r2])

    with pytest.raises(ReaderStop) as exc:
        mapped.read(p, "zendesk")
    msg = str(exc.value)
    assert "time zone" in msg
    assert "+0000" in msg and "-0500" in msg

    matches = matching.new_matches("zendesk")
    qs = matching.questions(p, base, matches)
    assert {q.id for q in qs} == {"offset:+0000", "offset:-0500"}
    with pytest.raises(CannotMatch) as m_exc:
        matching.answer(matches, next(q for q in qs if q.id == "offset:-0500"), "no")
    assert "time zone" in str(m_exc.value)


def test_timezones_zendesk_de_summer_and_winter_zones_read_but_backward_dst_clock_stops(tmp_path: Path) -> None:
    """Case 34 (Zendesk DE): '+0200' and '+0100' in one file read cleanly, and a backward DST clock time stops."""
    base = mapped.load_map("zendesk_de")
    summer = _row_from_map(base, 1)
    summer["Erstellt am"] = "05.10.2026 09:00:00 +0200"
    summer["Gelöst am"] = "05.10.2026 11:00:00 +0200"
    winter = _row_from_map(base, 2)
    winter["Erstellt am"] = "30.10.2026 09:00:00 +0100"
    winter["Gelöst am"] = "30.10.2026 10:00:00 +0100"
    ok_path = _write_export(tmp_path / "zd_de_dst_ok.csv", base, [summer, winter])

    assert matching.questions(ok_path, base, matching.new_matches("zendesk_de")) == []
    rows, rejects, _, _ = mapped.read(ok_path, "zendesk_de")
    assert rejects == []
    assert [r["opened_at"] for r in rows] == ["2026-10-05 09:00:00", "2026-10-30 09:00:00"]

    fallback = _row_from_map(base, 3)
    fallback["Erstellt am"] = "25.10.2026 02:30:00 +0200"
    fallback["Gelöst am"] = "25.10.2026 02:15:00 +0100"
    bad_path = _write_export(tmp_path / "zd_de_dst_backwards.csv", base, [fallback])
    with pytest.raises(ReaderStop) as exc:
        mapped.read(bad_path, "zendesk_de")
    assert "do not fit the common format" in str(exc.value)
    assert "'resolved_at' is before 'opened_at'" in str(exc.value)


# ===========================================================================
# 6. People / leak-check name list
# ===========================================================================


def test_people_name_in_category_or_description_reaches_names_only_when_in_person_column(tmp_path: Path) -> None:
    """Case 35 (ServiceNow, Freshservice, Jira): only person/email columns (including repeated ones) feed `names`."""
    sn_base = mapped.load_map("servicenow")
    sn_row = _row_from_map(sn_base, 1)
    sn_row["assigned_to"] = "Mia Muster"
    sn_row["caller_id"] = "Luca Beispiel"
    sn_row["category"] = "Queue Reto Keller"
    sn_row["short_description"] = "Laptop handover for Eva Meier"
    sn_path = _write_export(tmp_path / "sn_free_text_names.csv", sn_base, [sn_row])

    sn_rows, _, sn_names, _ = mapped.read(sn_path, "servicenow")
    assert sn_rows[0]["category"] == "Queue Reto Keller"
    assert sn_names == {"Mia Muster", "Luca Beispiel"}
    assert "Reto Keller" not in sn_names and "Eva Meier" not in sn_names

    fs_base = mapped.load_map("freshservice")
    fs_r1 = _row_from_map(fs_base, 1)
    fs_r2 = _row_from_map(fs_base, 2)
    fs_r1["Category"] = "Reto Keller"
    fs_r1["Subject"] = "Escalated to Reto Keller"
    fs_r2["Agent"] = "Reto Keller"
    fs_r2["Requester Email"] = "reto.keller@demo.example"
    fs_path = _write_export(tmp_path / "fs_person_col_name.csv", fs_base, [fs_r1, fs_r2])

    _, _, fs_names, _ = mapped.read(fs_path, "freshservice")
    assert "Reto Keller" in fs_names
    assert "reto.keller@demo.example" in fs_names

    jira_base = mapped.load_map("jira")
    jira_row = _row_from_map(jira_base, 1)
    cols = list(jira_row.keys())
    jira_path = tmp_path / "jira_repeated_assignee.csv"
    with jira_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(cols + ["Assignee"])
        writer.writerow([jira_row[c] for c in cols] + ["Eva Meier"])

    assert matching.questions(jira_path, jira_base, matching.new_matches("jira")) == []
    _, _, jira_names, _ = mapped.read(jira_path, "jira")
    assert {"Mia Muster", "Luca Beispiel", "Eva Meier"} <= jira_names
