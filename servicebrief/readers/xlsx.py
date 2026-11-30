"""An Excel (.xlsx) ticket export read into the same table of text cells that a CSV export gives.

Nothing is written anywhere: the workbook is read in memory, read-only, saved values only (no formula is ever run).
What a CSV cannot hold is kept on the cell, so the readers can use it or stop, and never guess:
  - a date cell carries its stored date and time (how the cell displays it does not matter);
  - a whole number is written without ".0"; a zero-padded number format ("000000") keeps its zeros;
  - a formula with no saved result, an Excel error, a time or duration is marked and stops the read when it is in a
    column that is used. Messages give the row and column, never the cell's content.
"""
from __future__ import annotations

import io
import math
import re
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

MAX_FILE = 100 * 1024 * 1024  # the .xlsx file itself
MAX_UNPACKED = 300 * 1024 * 1024  # everything inside it, unpacked (a "zip bomb" is far bigger than its file)
MAX_PARTS = 5000
MAX_ROWS = 1_048_576  # Excel's own limit
MAX_COLUMNS = 16_384
MAX_CELLS = 5_000_000
OLD_EXCEL = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # .xls, and also a password-protected .xlsx
ZIP = b"PK\x03\x04"
PLAIN_NUMBER = re.compile(r"[0#?,. ]*")  # number formats that show nothing but the number itself
FORMULA_TAG = re.compile(rb"<(?:\w+:)?f[\s/>]")  # <f> in a sheet: some cell is a formula
CONTROL_ESCAPE = re.compile(r"_x(000D|000A|0009)_")  # how Excel stores a line break or tab inside a text


class Unreadable(Exception):
    """The workbook cannot be read safely; the message says why in plain words."""


class Cell(str):
    """A cell's text, with what a CSV could not say: kind "text", "number" or "bad"."""
    kind = "text"
    why = ""          # for "bad": what is wrong with the cell
    unsure = False    # a number whose shown text may differ from what is stored
    number = None     # for "number": the stored value
    styled = False    # a number with a format that shows more than the number (%, a currency, words)
    duration = None   # for a "bad" cell Excel holds as a duration ([h]:mm and the like): its timedelta


class DateCell(Cell):
    """A date cell: `when` is the stored date and time. strip() keeps it, so the readers' tidying does not."""
    kind = "date"
    when: datetime

    def strip(self, *args):
        return self


def _cell(text: str, kind: str = "text", why: str = "", unsure: bool = False) -> Cell:
    c = Cell(text)
    c.kind, c.why, c.unsure = kind, why, unsure
    return c


EMPTY = _cell("")  # one object for every empty cell; never changed


def _date(when: datetime) -> DateCell:
    when = (when + timedelta(microseconds=500_000)).replace(microsecond=0)  # Excel stores times a hair off
    c = DateCell(when.strftime("%Y-%m-%d %H:%M:%S"))
    c.when = when
    return c


def _number(value, number_format: str) -> Cell:
    if not math.isfinite(value):
        return _cell("<unreadable number>", "bad", "a number that cannot be read")
    whole = float(value).is_integer()
    text = str(int(value)) if whole else repr(float(value))
    fmt = (number_format or "General").split(";")[0]
    fmt = re.sub(r"\[[^\]]*\]|_.|\*.", "", fmt)  # colours, locale tags and padding change nothing in the text
    unsure = not whole or abs(value) >= 10 ** 15  # Excel keeps 15 digits only
    styled = False
    if fmt not in ("General", "@"):
        if whole and value >= 0 and re.fullmatch(r"00+", fmt):
            text = text.zfill(len(fmt))
        elif not PLAIN_NUMBER.fullmatch(fmt):
            unsure = styled = True
    c = _cell(text, "number", unsure=unsure)
    c.number, c.styled = value, styled
    return c


def _convert(data_cell, formula_cell) -> Cell:
    value = data_cell.value
    if value is None:
        if formula_cell is not None and formula_cell.data_type == "f":
            return _cell("<formula without a result>", "bad", "a formula with no saved result")
        return EMPTY
    if data_cell.data_type == "e":
        return _cell("<Excel error>", "bad", "an Excel error value")
    if isinstance(value, bool):
        return _cell("true" if value else "false")
    if isinstance(value, datetime):
        return _date(value)
    if isinstance(value, date):
        return _date(datetime(value.year, value.month, value.day))
    if isinstance(value, (time, timedelta)):
        c = _cell("<time or duration>", "bad", "a time or duration (not text, and not a full date)")
        # openpyxl gives a timedelta only for a duration format; a clock-time format gives a time (not a duration)
        c.duration = value if isinstance(value, timedelta) else None
        return c
    if isinstance(value, (int, float)):
        return _number(value, data_cell.number_format)
    return _cell(CONTROL_ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), str(value)))


def is_excel(path: str | Path) -> bool:
    """True when the file is to be read (or refused) here: by its first bytes, or by an Excel file name."""
    p = Path(path)
    with open(p, "rb") as f:
        head = f.read(8)
    return head.startswith(ZIP) or head == OLD_EXCEL or p.suffix.lower() in (".xls", ".xlsx", ".xlsm")


def _guard(p: Path) -> tuple[bytes, bool]:
    """The file's bytes, after the size checks, and whether any part of it holds a formula."""
    if p.stat().st_size > MAX_FILE:
        raise Unreadable(f"{p.name} is too large for an Excel file ({p.stat().st_size // (1024 * 1024)} MB; the "
                         f"limit is {MAX_FILE // (1024 * 1024)} MB). Export fewer months, or save it as CSV.")
    data = p.read_bytes()
    if data.startswith(OLD_EXCEL) or (p.suffix.lower() == ".xls" and not data.startswith(ZIP)):
        raise Unreadable(f"{p.name} is an Excel file in the old .xls format, or protected with a password. Open it in "
                         f"Excel and save it as .xlsx (without a password) or CSV, then use that file.")
    broken = (f"{p.name} is an Excel file that cannot be opened (damaged, or not a real .xlsx workbook). Open it in "
              f"Excel and save it again as .xlsx or CSV.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as e:
        raise Unreadable(broken) from e
    if len(parts) > MAX_PARTS or sum(i.file_size for i in parts) > MAX_UNPACKED:
        raise Unreadable(f"{p.name} unpacks to far more than a ticket export should (over "
                         f"{MAX_UNPACKED // (1024 * 1024)} MB), so it is not opened. Save it as CSV, or export fewer "
                         f"months.")
    if "xl/workbook.xml" not in {i.filename for i in parts}:
        raise Unreadable(broken)
    try:  # the sizes are checked above, and zipfile never unpacks more than the size a part states
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            formulas = any(FORMULA_TAG.search(z.read(i)) for i in parts)
    except Exception as e:  # noqa: BLE001 - a wrong checksum, a password, an unknown packing method
        raise Unreadable(broken) from e
    return data, formulas


def _sheet_rows(data_sheet, formula_sheet, p: Path) -> list[tuple[int, list[Cell]]]:
    """[(Excel row number, cells)] for every row that holds anything."""
    data_sheet.reset_dimensions()  # the size a file claims is not trusted
    if formula_sheet is not data_sheet:
        formula_sheet.reset_dimensions()
    out: list[tuple[int, list[Cell]]] = []
    seen = 0
    too_big = Unreadable(f"{p.name} has too many rows or cells for a ticket export. Delete the empty or formatted "
                         f"rows and columns, or export fewer months.")
    both = ((r, r) for r in data_sheet.iter_rows()) if formula_sheet is data_sheet else         zip(data_sheet.iter_rows(), formula_sheet.iter_rows())
    for number, (values, formulas) in enumerate(both, start=1):
        seen += len(values)
        if number > MAX_ROWS or len(values) > MAX_COLUMNS or seen > MAX_CELLS:
            raise too_big
        cells = [_convert(v, formulas[i] if i < len(formulas) else None) for i, v in enumerate(values)]
        if any(c.strip() for c in cells):
            out.append((number, cells))
    return out


def read_table(path: str | Path) -> tuple[list[str], list[tuple[int, list[Cell]]]]:
    """(header, [(row number, cells)]) of the one sheet that holds data. The header is the first row with anything in
    it; every row has as many cells as the header. Raises Unreadable."""
    from openpyxl import load_workbook

    p = Path(path)
    data, has_formulas = _guard(p)
    books = []
    try:
        for data_only in (True, False) if has_formulas else (True,):
            # the second look only tells which empty-looking cells are formulas
            books.append(load_workbook(io.BytesIO(data), read_only=True, data_only=data_only, keep_links=False))
        filled = []
        for values, formulas in zip(books[0].worksheets, books[-1].worksheets):
            rows = _sheet_rows(values, formulas, p)
            if rows:
                filled.append((values.title, values.sheet_state != "visible", rows))
    except Unreadable:
        raise
    except Exception as e:  # noqa: BLE001 - a damaged file can fail in many ways inside the library
        raise Unreadable(f"{p.name} is an Excel file that cannot be opened (damaged, or not a real .xlsx workbook; "
                         f"{type(e).__name__}). Open it in Excel and save it again as .xlsx or CSV.") from e
    finally:
        for wb in books:
            wb.close()
    if not filled:
        return [], []
    if len(filled) > 1:
        shown = ", ".join(f"'{title}'" + (" (hidden)" if hidden else "") for title, hidden, _ in filled)
        raise Unreadable(f"{p.name} has data on more than one sheet: {shown}. The tool will not guess which holds the "
                         f"tickets: keep only the ticket sheet (delete the others in a copy), then use that file.")
    title, hidden, rows = filled[0]
    if hidden:
        raise Unreadable(f"{p.name}: the only data is on the hidden sheet '{title}'. Unhide it in Excel (or export "
                         f"again), then use that file.")
    width = max(i + 1 for _, cells in rows for i, c in enumerate(cells) if c.strip())
    rows = [(n, (cells + [EMPTY] * width)[:width]) for n, cells in rows]
    first, header = rows[0]
    for i, c in enumerate(header):
        if c.kind == "bad":
            raise Unreadable(f"{p.name}: the column name in cell {cell_ref(i, first)} is {c.why}. Type the column's name "
                             f"there, or export again.")
    return [str(c) for c in header], rows[1:]


def cell_ref(i: int, row: int) -> str:
    from openpyxl.utils import get_column_letter

    return f"{get_column_letter(i + 1)}{row}"


def cell_problems(header: list[str], rows, used: set[str], dates: set[str], text: set[str], numbers: set[str],
                  mixed: bool = True) -> list[str]:
    """Cells in the used columns that cannot be read without guessing: "row 5, column 'x' (cell B5): why".
    `header` is the stripped header. mixed=True also stops a date column that holds both date cells and text."""
    found: list[str] = []
    kinds: dict[int, dict[str, int]] = {}  # date column -> {"date"/"text": first row}
    for n, cells in rows:
        for i, (name, c) in enumerate(zip(header, cells)):
            if name not in used or not c.strip():
                continue
            why = ""
            if c.kind == "bad":
                why = c.why
            elif name in dates:
                if c.kind == "number":
                    why = "a plain number, not a date (format the cell as a date, or export again)"
                else:
                    kinds.setdefault(i, {}).setdefault(c.kind, n)
            elif c.kind == "date":
                why = "a date where " + ("a number" if name in numbers else "text") + " is expected"
            elif c.kind == "number" and c.unsure and name in text:
                why = ("a number that may not be what Excel shows (a special number format, decimals, or more than "
                       "15 digits); make the column text")
            if why:
                found.append(f"row {n}, column '{name}' (cell {cell_ref(i, n)}): {why}")
    if mixed:
        for i, seen in sorted(kinds.items()):
            if len(seen) > 1:
                found.append(f"row {seen['text']}, column '{header[i]}' (cell {cell_ref(i, seen['text'])}): text, while "
                             f"other cells of this column are real Excel dates, so day and month may be swapped; "
                             f"export again straight from the ticket tool")
    return found


def cell_stop(found: list[str]) -> str:
    return (f"{len(found)} cell(s) cannot be read without guessing:\n" + "\n".join(found[:5])
            + ("\n..." if len(found) > 5 else ""))
