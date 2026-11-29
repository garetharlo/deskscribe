"""Excel (.xlsx) ticket exports: the same result as the CSV of the same made-up data, and a plain stop (row and column,
never the cell's content) for anything that could only be guessed."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import datetime, timedelta
from urllib.parse import urlencode

import pytest
from openpyxl import Workbook

from servicebrief import batch, columns, figures
from servicebrief.readers import mapped, matching, xlsx
from servicebrief.readers.mapped import ReaderStop, load_map
from servicebrief.ticket_format import COLUMNS, check_file
from tests.test_page import (MONTH, demo_rows, location_run, post_check, request,  # noqa: F401
                             server, servicenow_export, sla_files)
from tests.test_page_columns import BASE, FORM, answer_round, odd_export
from tests.test_readers_german import germanise
from tools import make_demo_data

TOOLS = ("servicenow", "jira", "topdesk", "freshservice", "zendesk")


@pytest.fixture(scope="module")
def exports(tmp_path_factory):
    out = tmp_path_factory.mktemp("xlsx_exports")
    make_demo_data.main(["--out", str(out), "--seed", "7", "--scale", "0.05",
                         "--styles", "common," + ",".join(TOOLS)])
    return out


def save(path, rows, formats=None):
    """A one-sheet workbook; formats: {"B2": "0000"}."""
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    for ref, fmt in (formats or {}).items():
        ws[ref].number_format = fmt
    wb.save(path)
    return path


def as_excel(table, m, path, header_rows_above=0):
    """The CSV table as Excel would hold it: real date cells (oddly displayed), numbers (some as 5.0), true/false."""
    dates = set(m.get("dates", {}).values()) | {s[p] for s in m.get("flag_from_target", {}).values()
                                                 for p in ("done", "target")}
    numbers = {s["column"] for s in m.get("counts", {}).values()} | set(m.get("minutes_after_open", {}).values())
    flags = {s["column"] for s in m.get("flags", {}).values()}
    formats = m.get("date_formats") or [m["date_format"]]
    wb = Workbook()
    ws = wb.active
    for _ in range(header_rows_above):
        ws.append([])
    ws.append(table[0])
    for n, cells in enumerate(table[1:]):
        out = []
        for h, v in zip(table[0], cells):
            h = h.strip()
            if v == "":
                out.append(None)
            elif h in dates:
                for fmt in formats:
                    try:
                        out.append(datetime.strptime(v, fmt).replace(tzinfo=None))
                        break
                    except ValueError:
                        pass
                else:
                    raise AssertionError(v)
            elif h in numbers or (h == m["columns"]["ticket_id"] and v.isdigit()):
                out.append(float(v) if n % 2 else int(v))
            elif h in flags and v in ("true", "false"):
                out.append(v == "true")
            else:
                out.append(v)
        ws.append(out)
        for i, value in enumerate(out):
            if isinstance(value, datetime):  # the display must not matter
                ws.cell(ws.max_row, i + 1).number_format = ("yyyy", "dd.mm.yy", "mmm yy", "m/d/yy h:mm")[n % 4]
    wb.save(path)
    return path


def table_of(path, m):
    enc = m.get("encoding", "utf-8-sig")
    with open(path, newline="", encoding=enc if isinstance(enc, str) else enc[0]) as f:
        return list(csv.reader(f, delimiter=m.get("delimiter", ",")))


def result(path, map_name):
    return mapped.read(path, map_name, client="One Client" if "client" not in load_map(map_name) else None)


@pytest.mark.parametrize("typed", [True, False], ids=["typed cells", "text cells"])
@pytest.mark.parametrize("lang", ["", "_de"], ids=["english", "german"])
@pytest.mark.parametrize("tool", TOOLS)
def test_xlsx_reads_like_the_csv(exports, tmp_path, tool, lang, typed):
    source = exports / f"tickets_{tool}.csv"
    if lang:
        german = tmp_path / "de.csv"
        germanise(source, german, load_map(tool), load_map(tool + lang))
        source = german
    m = load_map(tool + lang)
    table = table_of(source, m)
    book = as_excel(table, m, tmp_path / "e.xlsx") if typed else save(tmp_path / "e.xlsx", table)
    from_csv, from_excel = result(source, tool + lang), result(book, tool + lang)
    assert from_csv[0], "the demo export has tickets"
    assert from_excel == from_csv
    assert matching.questions(book, m) == matching.questions(source, m)


def test_figures_are_identical(exports, tmp_path):
    m = load_map("servicenow")
    source = exports / "tickets_servicenow.csv"
    book = as_excel(table_of(source, m), m, tmp_path / "e.xlsx")
    found = []
    for name, path in (("a", source), ("b", book)):
        common = tmp_path / f"{name}.csv"
        mapped.write(result(path, "servicenow")[0], common)
        df, rows = figures.load(common)
        found.append([figures.month_figures(df, rows, c, "2026-11") for c in sorted({r["client"] for r in rows})])
    assert found[0] == found[1]


def test_common_format_xlsx_gives_the_same_rows_and_figures(exports, tmp_path):
    with open(exports / "tickets.csv", newline="", encoding="utf-8") as f:
        table = list(csv.reader(f))
    m = {"columns": {"ticket_id": "ticket_id"}, "date_format": "%Y-%m-%d %H:%M:%S",
         "dates": {c: c for c in ("opened_at", "first_response_at", "resolved_at", "closed_at")},
         "counts": {c: {"column": c} for c in ("reassignment_count", "reopen_count")},
         "flags": {c: {"column": c} for c in ("first_contact_resolution", "sla_response_met", "sla_resolution_met")}}
    book = as_excel(table, m, tmp_path / "common.xlsx")
    assert check_file(book) == []
    df_a, rows_a = figures.load(exports / "tickets.csv")
    df_b, rows_b = figures.load(book)
    assert rows_a == rows_b
    assert df_a.equals(df_b)
    for client in sorted({r["client"] for r in rows_a}):
        assert figures.month_figures(df_a, rows_a, client, "2026-11") == \
            figures.month_figures(df_b, rows_b, client, "2026-11")


def common_row(**changes):
    row = dict.fromkeys(COLUMNS, "") | {"ticket_id": "T1", "client": "Acme", "type": "incident", "priority": "P1",
                                        "status": "open", "opened_at": "2026-11-01 08:00:00"}
    return [(row | changes)[c] or None for c in COLUMNS]


def test_common_format_problems_name_the_excel_row(tmp_path):
    book = save(tmp_path / "c.xlsx", [[], COLUMNS, common_row(), [], common_row(ticket_id="T2", priority="P9")])
    assert check_file(book) == ["line 5: 'priority' has 'P9', expected one of ['P1', 'P2', 'P3', 'P4']"]
    book = save(tmp_path / "f.xlsx", [COLUMNS, common_row(category="=1+1")])
    [problem] = check_file(book)
    assert "row 2, column 'category' (cell E2): a formula with no saved result" in problem
    with pytest.raises(figures.InvalidTickets, match="no saved result"):
        figures.load(book)
    extra = save(tmp_path / "x.xlsx", [COLUMNS + ["caller"], common_row() + ["Pat Person"]])
    assert "header does not match" in check_file(extra)[0] and "Pat Person" not in check_file(extra)[0]


HEAD = ["number", "opened_at", "priority", "state", "company", "resolved_at", "closed_at", "reassignment_count",
        "assigned_to", "caller_id", "spare", "kind"]
SN = {"tool": "ServiceNow", "client": {"column": "company"}, "columns": {"ticket_id": "number"},
      "date_format": "%Y-%m-%d %H:%M:%S",
      "values": {"priority": {"column": "priority", "map": {"1": "P1"}},
                 "status": {"column": "state", "map": {"New": "open"}},
                 "type": {"column": "kind", "map": {"incident": "incident"}}},
      "dates": {"opened_at": "opened_at", "resolved_at": "resolved_at", "closed_at": "closed_at"},
      "counts": {"reassignment_count": {"column": "reassignment_count"}},
      "person_columns": ["assigned_to", "caller_id"]}


def line(**changes):
    row = {"number": "INC1", "opened_at": datetime(2026, 11, 2, 9, 30), "priority": 1, "state": "New",
           "company": "Acme", "reassignment_count": 5.0, "assigned_to": "Pat Person", "caller_id": "Sam Sample", "kind": "incident"}
    return [(row | changes).get(h) for h in HEAD]


def read_sn(path):
    return mapped.read(path, "servicenow", mapping=SN)


def test_numbers_dates_and_text_cells(tmp_path):
    book = save(tmp_path / "a.xlsx", [HEAD, line(), line(number=42), line(number="007"),
                                      line(number=43, opened_at=datetime(2026, 11, 2, 9, 29, 59, 999600))],
                {"A3": "000000", "H2": "0.00", "B2": "yyyy"})
    rows, _, names, _ = read_sn(book)
    assert [r["ticket_id"] for r in rows] == ["INC1", "000042", "007", "43"]
    assert rows[0]["reassignment_count"] == "5" and rows[0]["priority"] == "P1"
    assert [r["opened_at"] for r in rows] == ["2026-11-02 09:30:00"] * 4
    assert names == {"Pat Person", "Sam Sample"}


@pytest.mark.parametrize("changes, fmt, column, why", [
    ({"caller_id": "=A1"}, None, "caller_id", "formula with no saved result"),
    ({"assigned_to": "#N/A"}, None, "assigned_to", "Excel error"),
    ({"state": timedelta(hours=36)}, None, "state", "time or duration"),
    ({"company": datetime(2026, 1, 2)}, None, "company", "a date where text is expected"),
    ({"reassignment_count": datetime(2026, 1, 2)}, None, "reassignment_count", "a date where a number is expected"),
    ({"opened_at": 46328.5}, None, "opened_at", "a plain number, not a date"),
    ({"number": 12}, '"INC"0000', "number", "may not be what Excel shows"),
    ({"number": 12.5}, None, "number", "may not be what Excel shows"),
    ({"number": 10 ** 16}, None, "number", "may not be what Excel shows"),
])
def test_stops_name_the_row_and_column(tmp_path, changes, fmt, column, why):
    ref = f"{'ABCDEFGHIJKL'[HEAD.index(column)]}3"
    book = save(tmp_path / "a.xlsx", [HEAD, line(number="INC0"), line(**changes)], {ref: fmt} if fmt else None)
    for call in (read_sn, lambda p: matching.questions(p, SN)):
        with pytest.raises(ReaderStop) as stop:
            call(book)
        message = str(stop.value)
        assert f"row 3, column '{column}' (cell {ref}):" in message and why in message
        assert "Pat Person" not in message and "Sam Sample" not in message


def test_a_bad_cell_in_an_unused_column_does_not_matter(tmp_path):
    book = save(tmp_path / "a.xlsx", [HEAD, line(spare="=A1"), line(number="INC2", spare=timedelta(1))])
    assert len(read_sn(book)[0]) == 2


def test_real_and_text_dates_in_one_column_stop(tmp_path):
    book = save(tmp_path / "a.xlsx", [HEAD, line(), line(number="INC2", opened_at="2026-11-13 08:00:00")])
    with pytest.raises(ReaderStop, match=r"row 3, column 'opened_at' .*day and month may be swapped"):
        read_sn(book)


def with_saved_result(path, ref, result_text):
    """Give the formula in one cell a saved result, as Excel does (openpyxl writes none)."""
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    name = "xl/worksheets/sheet1.xml"
    xml, count = re.subn(rf'<c r="{ref}"([^>]*)><f>(.*?)</f><v\s*/?>(</v>)?</c>',
                         rf'<c r="{ref}"\1 t="str"><f>\2</f><v>{result_text}</v></c>', parts[name].decode())
    assert count == 1
    parts[name] = xml.encode()
    with zipfile.ZipFile(path, "w") as z:
        for n, data in parts.items():
            z.writestr(n, data)


def test_a_formula_with_a_saved_result_is_read(tmp_path):
    book = save(tmp_path / "a.xlsx", [HEAD, line(company='="Ac"&"me"')])
    with_saved_result(book, "E2", "Acme")
    assert read_sn(book)[0][0]["client"] == "Acme"


def test_leading_empty_rows_and_a_wrong_claimed_size(tmp_path):
    book = save(tmp_path / "a.xlsx", [[], [], HEAD, line(), [], line(number="INC2", caller_id="=A1")])
    with pytest.raises(ReaderStop, match=r"row 6, column 'caller_id' \(cell J6\)"):
        read_sn(book)
    book = save(tmp_path / "b.xlsx", [[], HEAD, line()])
    with zipfile.ZipFile(book) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    name = "xl/worksheets/sheet1.xml"
    parts[name] = re.sub(rb'<dimension ref="[^"]*"\s*/>', b'<dimension ref="A1:XFD1048576"/>', parts[name])
    with zipfile.ZipFile(book, "w") as z:
        for n, data in parts.items():
            z.writestr(n, data)
    assert len(read_sn(book)[0]) == 1


def test_excel_line_break_codes_are_not_left_in_a_name(tmp_path):
    book = save(tmp_path / "a.xlsx", [HEAD, line(assigned_to="Pat Person_x000D_")])
    assert "Pat Person" in read_sn(book)[2]


def sheets(path, *spec):
    """spec: (title, rows, hidden)."""
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows, hidden in spec:
        ws = wb.create_sheet(title)
        for row in rows:
            ws.append(row)
        if hidden:
            ws.sheet_state = "hidden"
    wb.save(path)
    return path


def test_sheets(tmp_path):
    data, other = [HEAD, line()], [["x"], ["y"]]
    book = sheets(tmp_path / "a.xlsx", ("Tickets", data, False), ("Empty", [], False))
    assert len(read_sn(book)[0]) == 1
    book = sheets(tmp_path / "b.xlsx", ("Tickets", data, False), ("More", other, False))
    with pytest.raises(ReaderStop, match="more than one sheet: 'Tickets', 'More'"):
        read_sn(book)
    book = sheets(tmp_path / "c.xlsx", ("Tickets", data, False), ("Lists", other, True))
    with pytest.raises(ReaderStop, match=r"'Lists' \(hidden\)"):
        read_sn(book)
    book = sheets(tmp_path / "d.xlsx", ("Front", [], False), ("Tickets", data, True))
    with pytest.raises(ReaderStop, match="only data is on the hidden sheet 'Tickets'"):
        read_sn(book)
    with pytest.raises(ReaderStop, match="is empty"):
        read_sn(save(tmp_path / "e.xlsx", []))


def test_old_damaged_and_oversized_files_stop(tmp_path, monkeypatch):
    old = tmp_path / "tickets.xls"
    old.write_bytes(xlsx.OLD_EXCEL + b"\0" * 100)
    text = tmp_path / "other.xls"
    text.write_text("number\topened_at\n", encoding="utf-8")
    for path in (old, text):
        with pytest.raises(ReaderStop, match=r"old \.xls format.*save it as \.xlsx .* or CSV"):
            read_sn(path)
        with pytest.raises(matching.CannotMatch, match=r"old \.xls"):
            matching.questions(path, SN)
        assert "old .xls" in check_file(path)[0]
    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"not a workbook")
    with pytest.raises(ReaderStop, match="cannot be opened"):
        read_sn(broken)
    good = save(tmp_path / "good.xlsx", [HEAD, line()])
    for limit, words in (("MAX_FILE", "too large"), ("MAX_UNPACKED", "unpacks to far more"),
                         ("MAX_CELLS", "too many rows or cells")):
        with monkeypatch.context() as patch:
            patch.setattr(xlsx, limit, 10)
            with pytest.raises(ReaderStop, match=words):
                read_sn(good)
    bomb = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", b" " * (5 * 1024 * 1024))
    monkeypatch.setattr(xlsx, "MAX_UNPACKED", 4 * 1024 * 1024)
    assert bomb.stat().st_size < 100_000
    with pytest.raises(ReaderStop, match="unpacks to far more"):
        read_sn(bomb)


def odd_workbook(tmp_path, rows, name="sn"):
    table = list(csv.reader(io.StringIO(odd_export(tmp_path, rows, name).decode("utf-8"))))
    return save(tmp_path / f"{name}.xlsx", table), table


def test_column_questions_work_like_the_csv(tmp_path, demo_rows):
    book, _ = odd_workbook(tmp_path, demo_rows)
    source = tmp_path / "odd.csv"
    source.write_bytes(odd_export(tmp_path, demo_rows, "again"))
    base = load_map("servicenow")
    first = matching.questions(book, base)
    assert first == matching.questions(source, base) and first
    matches = matching.new_matches("servicenow")
    matching.answer(matches, first[0], "col:Kunde")
    assert matching.questions(book, base, matches) == matching.questions(source, base, matches)


def test_command_line_columns_then_batch(exports, tmp_path):
    m = load_map("servicenow")
    book = as_excel(table_of(exports / "tickets_servicenow.csv", m), m, tmp_path / "e.xlsx")
    said = []
    for name, source in (("a", exports / "tickets_servicenow.csv"), ("b", book)):
        assert columns.main(["--export", str(source), "--tool", "servicenow", "--matches", str(tmp_path / "m.json"),
                             "--out", str(tmp_path / f"{name}.csv"), "--no-questions"], say=said.append) == 0
    for suffix in (".csv", "_names.txt", "_reader_notes.txt"):
        assert (tmp_path / f"a{suffix}").read_bytes() == (tmp_path / f"b{suffix}").read_bytes()
    with open(tmp_path / "a.csv", newline="", encoding="utf-8") as f:
        common = save(tmp_path / "common.xlsx", list(csv.reader(f)))
    rows, _ = batch.run(common, "2026-11", tmp_path / "a_names.txt", tmp_path / "out", log=lambda _: None)
    assert rows and all(r.problem == "missing SLA settings" for r in rows)  # the .xlsx was read


def test_page_upload_asks_and_checks(server, tmp_path, demo_rows):
    book, _ = odd_workbook(tmp_path, demo_rows)
    resp = post_check(server, BASE, [("export", "e.xlsx", book.read_bytes())] + sla_files())
    assert resp[0] == 200 and "match your columns" in resp[2], resp[2][:600]
    second, _ = answer_round(server, resp)
    done, run_id = answer_round(server, second)
    assert done[0] == 303, done[2][:600]
    screen = request(server, "GET", done[1]["Location"])
    assert "ticket(s) opened or resolved" in screen[2]
    form = urlencode({"token": server.token, "client": ["0", "1"]}, doseq=True)
    assert request(server, "POST", f"/make/{run_id}", form.encode(), FORM)[0] == 303


def test_page_takes_the_common_format_as_xlsx(server, tmp_path, demo_rows):
    export, names = servicenow_export(tmp_path / "sn", demo_rows)
    rows = mapped.read(export, "servicenow")[0]
    book = save(tmp_path / "common.xlsx", [COLUMNS] + [[r[c] or None for c in COLUMNS] for r in rows])
    resp = post_check(server, BASE | {"tool": "common"},
                      [("export", "common.xlsx", book.read_bytes()), ("names_file", "n.txt", b"Pat Person\n")]
                      + sla_files())
    assert resp[0] == 303, resp[2][:600]
    assert location_run(resp)
