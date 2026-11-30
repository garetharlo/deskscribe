"""One reader for every ticket tool, driven by a small map file per tool (servicebrief/readers/maps/<tool>.json).

A new ticket tool = a new map, not new code. The reader:
  - stops with a clear list when a required column is missing or a value is not in the map (it never guesses);
  - keeps person names and emails out of the common format, returning them only as the leak-check name list;
  - returns rows that break the common format as rejects with the reason (the caller must report them);
  - returns notes for the report on anything worked out or not provided (e.g. "SLA flag worked out from target date");
  - for a client whose SLA settings ask for it (waiting=), reads the ticket's total waiting time from the column they
    name, in the unit they declare, into the common format's optional waiting_seconds column.

The export is a CSV file or an Excel .xlsx workbook (xlsx.py): both give the same table of text cells.

Map keys (all optional except `columns.ticket_id`, `dates.opened_at`, `values.priority`, `values.status`,
`values.type` and a client source):
  tool, delimiter, encoding (one name, or a list tried in order: "utf-8-sig" first, then e.g. "cp1252"),
  date_format (or date_formats), drop_timezone,
  client:   {"column": "..."}                        client per row (MSP exports), or pass client= to read();
            {"fixed": "<name>"}                      the whole file is for one client (a "match my columns" answer)
  columns:  {common_column: source_column}           copied as they are (ticket_id, category, ...)
  values:   {common_column: {"column": ..., "map": {source_value: common_value}, "blank": "<common value>"}}
            {common_column: {"fixed": "<common value>"}}   every row has this value (a "match my columns" answer)
  dates:    {common_column: source_column}
  counts:   {common_column: {"column": ..., "minus": 0}}      whole numbers; "minus": 1 for Zendesk group stations
  flags:    {common_column: {"column": ..., "map": {source_value: "true"/"false"}}}
  yes_no_counts: {common_column: {"column": ..., "yes": "Yes", "no": "No"}}   Yes -> 1, No -> 0
  minutes_after_open: {common_column: "source column with whole minutes after opened_at"}
  flag_from_target: {common_column: {"done": "<date column>", "target": "<date column>"}}
  tags:     {"column": ..., "separator": " ", "true_flags": {"fcr": "first_contact_resolution"},
             "status_if": {"cancelled": "cancelled"}, "absent_is_false": true}
  person_columns: [...], email_columns: [...]   (more_person_columns: [...] the same, used only when present)
  not_in_export: [common columns]    reported as "not provided"
  header_also: {column name the map uses: one other spelling of it}   (Autotask 'Title*' or 'Title'). The other
           spelling is read only when the export does not have the map's own name.
  notes: [fixed reader notes]
  done_at:  {"column": ...}   optional: when the ticket moved to done (Jira "Status category changed"); used only
            for a finished ticket with no resolved time, and only if the person chose "use the closed time"
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from servicebrief.readers import xlsx
from servicebrief.sla_settings import WaitingRule
from servicebrief.ticket_format import COLUMNS, DATETIME_FORMAT, WAITING_COLUMN, check_row

MAPS = Path(__file__).resolve().parent / "maps"
FORMULA = re.compile(r"^=[A-Za-z][A-Za-z0-9.]*\(")  # '=SUM(A1:A3)': Excel formula text, not a value


class ReaderStop(Exception):
    """The export cannot be read safely; the message lists every reason."""


def has_map(tool: str) -> bool:
    return (MAPS / f"{tool}.json").is_file()


def usual_headers(header: list[str], m: dict) -> list[str]:
    """The export's header with the map's "header_also" spellings written the map's way. A column the export already
    has under the map's own name wins: the other spelling is then left as it is (and not read)."""
    back = {other: name for name, other in m.get("header_also", {}).items() if name not in header}
    return [back.get(h, h) for h in header]


def load_map(tool: str) -> dict:
    path = MAPS / f"{tool}.json"
    if not path.exists():
        known = sorted(p.stem for p in MAPS.glob("*.json"))
        raise ReaderStop(f"No map for '{tool}'. Known tools: {known}")
    return json.loads(path.read_text(encoding="utf-8"))


UTF8_LETTER = re.compile(rb"[\xc2-\xdf][\x80-\xbf]")  # a two-byte UTF-8 letter such as "\xc3\xbc" (ü)


def read_text(path: str | Path, m: dict) -> tuple[str, str]:
    """The file's text and the encoding that read it. A list of encodings is tried in order; UTF-8 comes first
    because it fails loudly on the wrong bytes, while cp1252 reads almost anything."""
    name = m.get("tool", "")
    encodings = m.get("encoding", "utf-8-sig")
    encodings = [encodings] if isinstance(encodings, str) else list(encodings)
    data = Path(path).read_bytes()
    error = None
    for enc in encodings:
        try:
            text = data.decode(enc)
        except UnicodeDecodeError as e:
            error = e
            continue
        if enc.replace("-", "").lower() in ("cp1252", "windows1252", "latin1", "iso88591") and \
                UTF8_LETTER.search(data):
            # UTF-8 letters like "ü" (bytes C3 BC) next to a broken byte: reading it as Windows text would turn
            # "Müller" into "MÃ¼ller" and let the real name slip past the leak check.
            raise ReaderStop(f"{name} export {Path(path).name} is UTF-8 text with a broken byte. Save it again as "
                             f"'CSV UTF-8' (or open and save it in Excel), then use the new file.")
        return text, enc
    raise ReaderStop(f"{name} export {path} is not in the expected encoding {encodings} ({error.reason} at byte "
                     f"{error.start}). Save it as UTF-8, or set \"encoding\" in the map (e.g. \"cp1252\").")


def _parse_date(value: str, formats: list[str], drop_tz: bool, offsets: set[str] | None = None) -> datetime:
    if isinstance(value, xlsx.DateCell):
        return value.when  # an Excel date cell needs no format
    last_error = None
    for fmt in formats:
        try:
            dt = datetime.strptime(value.strip(), fmt)
        except ValueError as e:
            last_error = e
            continue
        if drop_tz and dt.tzinfo is not None:
            if offsets is not None:
                offsets.add(dt.strftime("%z"))
            return dt.replace(tzinfo=None)  # keep the local wall-clock time the tool showed
        return dt
    raise ValueError(str(last_error))


def _is_whole(v: str) -> bool:
    return v.isascii() and v.isdigit()


# The declared unit of a waiting-time column: how a text value must look, and the seconds in one of it.
_WAITING_TEXT = {"seconds": r"[0-9]{1,9}", "minutes": r"[0-9]{1,9}(\.[0-9]+)?", "hours": r"[0-9]{1,9}(\.[0-9]+)?",
                 "h:mm": r"([0-9]{1,9}):([0-5][0-9])", "h:mm:ss": r"([0-9]{1,9}):([0-5][0-9]):([0-5][0-9])"}
_UNIT_SECONDS = {"seconds": 1, "minutes": 60, "hours": 3600}
_WAITING_LOOKS = {"seconds": "a whole number of seconds, like 5400", "minutes": "minutes, like 90 or 90.5",
                  "hours": "hours, like 2 or 1.5", "h:mm": "hours:minutes, like 30:15",
                  "h:mm:ss": "hours:minutes:seconds, like 30:15:00"}


def _whole_seconds(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def waiting_seconds(value: str, unit: str) -> int | None:
    """One waiting-time cell in the declared unit, as whole seconds. None = blank (not known); 0 is a real value.
    The unit is never detected. Raises ValueError (why, without the cell's content) for anything else."""
    kind = getattr(value, "kind", "text")  # an Excel cell says more than its text (xlsx.Cell)
    clock = unit in ("h:mm", "h:mm:ss")
    if kind == "bad":
        if value.duration is None:
            raise ValueError(value.why)
        if not clock:
            raise ValueError(f"an Excel duration, but the unit is {unit}: make the cell a plain number of {unit}")
        d = value.duration
        if d < timedelta(0):
            raise ValueError("a negative duration")
        return _whole_seconds(d.days * 86400 + d.seconds + Decimal(d.microseconds) / 1_000_000)
    if kind == "date":
        raise ValueError("a date, not a waiting time")
    if kind == "number":
        if clock:
            raise ValueError(f"a plain number, but the unit is {unit}: format the cell as a duration ([h]:mm) or text")
        if value.styled:
            raise ValueError("a number in a special format (%, a currency or words): make it a plain number")
        number = Decimal(repr(value.number))
        if number < 0:
            raise ValueError("a negative number")
        if number >= 10 ** 9 or (unit == "seconds" and number != int(number)):
            raise ValueError(f"not {_WAITING_LOOKS[unit]}")
        return _whole_seconds(number * _UNIT_SECONDS[unit])
    text = value.strip()
    if not text:
        return None
    m = re.fullmatch(_WAITING_TEXT[unit], text)
    if not m:
        raise ValueError(f"not {_WAITING_LOOKS[unit]}")
    if clock:
        return sum(int(part) * factor for part, factor in zip(m.groups(), (3600, 60, 1)))
    return _whole_seconds(Decimal(text) * _UNIT_SECONDS[unit])


def _waiting_stop(column: str, unit: str, found: list[tuple[int, str]], excel: bool, header: list[str]) -> str:
    """found: [(line or Excel row number, why)]. The line numbers are listed; the cells' content never is."""
    numbers = ", ".join(str(n) for n, _ in found[:50]) + (f" and {len(found) - 50} more" if len(found) > 50 else "")
    text = (f"{len(found)} waiting time(s) in column '{column}' cannot be read as {_WAITING_LOOKS[unit]} (the unit "
            f"set under [waiting_time] in the SLA settings): {'row(s)' if excel else 'line(s)'} {numbers}. Nothing "
            f"is guessed.")
    if excel:
        i = header.index(column)
        text += "".join(f"\nrow {n}, column '{column}' (cell {xlsx.cell_ref(i, n)}): {why}" for n, why in found[:5])
    return text


def read_excel(path: str | Path, name: str) -> tuple[list[str], list]:
    """The header and [(row number, cells)] of an .xlsx export; a ReaderStop in plain words otherwise."""
    try:
        header, rows = xlsx.read_table(path)
    except xlsx.Unreadable as e:
        raise ReaderStop(f"{name} export: {e}") from e
    if not header:
        raise ReaderStop(f"{name} export {Path(path).name} is empty")
    return [h.strip() for h in header], rows


def excel_problems(header: list[str], rows: list, m: dict, with_client: bool = True) -> str:
    """Why the map's columns of an .xlsx export cannot be read ('' = they can)."""
    dates = set(m.get("dates", {}).values())
    for spec in m.get("flag_from_target", {}).values():
        dates |= {spec["done"], spec["target"]}
    if m.get("resolved_from_closed") and "done_at" in m:
        dates.add(m["done_at"]["column"])
    text = set(m.get("columns", {}).values())
    if with_client and "column" in m.get("client", {}):
        text.add(m["client"]["column"])
    numbers = {s["column"] for s in m.get("counts", {}).values()} | set(m.get("minutes_after_open", {}).values())
    used = dates | text | numbers
    for key in ("person_columns", "email_columns", "more_person_columns"):
        used |= set(m.get(key, []))
    for section in ("values", "flags", "yes_no_counts"):
        used |= {s["column"] for s in m.get(section, {}).values() if "fixed" not in s}
    if "tags" in m:
        used.add(m["tags"]["column"])
    found = xlsx.cell_problems(header, rows, used, dates, text, numbers)
    return xlsx.cell_stop(found) if found else ""


def read(path: str | Path, tool: str, client: str | None = None, mapping: dict | None = None,
         allow_rejects: bool = False, waiting: dict[str, WaitingRule] | None = None):
    """Read one export. Returns (rows, rejects, names, notes).

    Raises ReaderStop on a missing column, an unknown value, a bad date, an unexpected time zone, a row with the
    wrong number of cells, a repeated column that is not a tag column, a file in the wrong encoding, or an Excel
    file or cell that cannot be read without guessing.
    waiting: {client: its SLA settings' waiting-time rule} (sla_settings.waiting_rules). Each rule applies to that
    client's rows only; then every row gets waiting_seconds (blank = not known). Stops when the named column is
    missing or repeated for a client in the export, or a value is not in the declared unit.
    Rows that break the common format also stop the read unless allow_rejects=True; then they come back in
    `rejects` with the reason, and the caller must report every one of them.
    """
    m = mapping or load_map(tool)
    name = m.get("tool", tool)
    excel = xlsx.is_excel(path)
    if excel:
        header, numbered = read_excel(path, name)
    else:
        text, _ = read_text(path, m)
        try:  # strict: an unclosed quote must stop, never swallow the following tickets into one cell
            table = list(csv.reader(io.StringIO(text, newline=""), delimiter=m.get("delimiter", ","), strict=True))
        except csv.Error as e:
            raise ReaderStop(f"{name} export {path} has a broken quote mark ({e}); a text cell is not closed, so "
                             f"tickets after it cannot be told apart. Export again, or fix the quote in the "
                             f"file.") from e
        if not table:
            raise ReaderStop(f"{name} export {path} is empty")
        header = [h.strip() for h in table[0]]
        numbered = list(enumerate(table[1:], start=2))
    header = usual_headers(header, m)
    formats =m.get("date_formats") or [m.get("date_format", DATETIME_FORMAT)]
    drop_tz = m.get("drop_timezone", False)
    allowed_offsets = set(m.get("allowed_offsets", []))
    seen_offsets: set[str] = set()
    tag_column = m["tags"]["column"] if "tags" in m else None
    tag_sep = m["tags"].get("separator", " ") if "tags" in m else " "

    needed = set(m.get("columns", {}).values()) | set(m.get("dates", {}).values())
    needed |= set(m.get("person_columns", [])) | set(m.get("email_columns", []))
    for section in ("values", "counts", "flags", "yes_no_counts"):
        needed |= {spec["column"] for spec in m.get(section, {}).values() if "fixed" not in spec}
    needed |= set(m.get("minutes_after_open", {}).values())
    for spec in m.get("flag_from_target", {}).values():
        needed |= {spec["done"], spec["target"]}
    if client is None and "fixed" in m.get("client", {}):
        client = m["client"]["fixed"]
    if "client" in m and client is None:
        needed.add(m["client"]["column"])
    if "tags" in m:
        needed.add(m["tags"]["column"])
    missing = sorted(c for c in needed if c not in header)
    if missing:
        raise ReaderStop(f"{m.get('tool', tool)} export {path}: missing column(s) {missing}")
    if "client" not in m and client is None:
        raise ReaderStop(f"{m.get('tool', tool)} exports carry no client column: say which client this file is for")
    # A column may repeat only if it is the tag column (Jira writes one 'Labels' column per label) or a person
    # column (all its values go to the leak-check list). Any other repeated column we use would be ambiguous.
    repeated = sorted({h for h in header if header.count(h) > 1})
    person_like = set(m.get("person_columns", [])) | set(m.get("email_columns", []))
    ambiguous = [h for h in repeated if h in needed and h != tag_column and h not in person_like]
    if ambiguous:
        raise ReaderStop(f"{name} export {path}: column(s) {ambiguous} appear more than once; cannot tell which to use")
    if excel:
        why = excel_problems(header, numbered, m, with_client=client is None)
        if why:
            raise ReaderStop(f"{name} export {path} cannot be read safely:\n{why}")

    unknown: dict[str, set[str]] = {}
    bad_dates: list[str] = []
    ragged: list[str] = []
    rows: list[dict[str, str]] = []
    rejects: list[tuple[str, str]] = []
    names: set[str] = set()
    cleared_resolved = 0
    from_closed = 0
    keep_resolved_for = set(m.get("resolved_only_when_status", []))
    formulas: list[str] = []
    duplicates: list[str] = []
    seen_keys: dict[tuple[str, str], int] = {}
    rules = {" ".join(c.split()): r for c, r in (waiting or {}).items()}
    ruled = False  # a client in the export has a rule: the common file then gets the waiting_seconds column
    no_column: dict[str, str] = {}  # client -> its column that is missing or repeated
    bad_waiting: dict[tuple[str, str], list[tuple[int, str]]] = {}  # (column, unit) -> [(line, why)]

    for line, cells in numbered:
        if not any(c.strip() for c in cells):
            continue  # a fully empty line (often the last line of an Excel export)
        if len(cells) != len(header):
            ragged.append(f"line {line}: {len(cells)} cells, header has {len(header)}")
            continue
        src: dict[str, str] = {}
        multi: dict[str, list[str]] = {}
        for h, v in zip(header, cells):
            v = v.strip()
            multi.setdefault(h, []).append(v)
            if v or h not in src:
                src[h] = v
        if tag_column:
            src[tag_column] = tag_sep.join(v for v in multi.get(tag_column, []) if v)
        row = {c: "" for c in COLUMNS}
        row["client"] = " ".join((client if client is not None else src[m["client"]["column"]]).split())
        rule = rules.get(row["client"])
        if rule:
            ruled = True
            times = header.count(rule.column)
            if times != 1:
                no_column[row["client"]] = (f"'{rule.column}', which this export does not have" if not times else
                                            f"'{rule.column}', which appears more than once in this export")
            else:
                try:  # the cell as read, before any tidying: an Excel cell keeps what it is
                    seconds = waiting_seconds(cells[header.index(rule.column)], rule.unit)
                    row[WAITING_COLUMN] = "" if seconds is None else str(seconds)
                except ValueError as e:
                    bad_waiting.setdefault((rule.column, rule.unit), []).append((line, str(e)))
        for target, col in m.get("columns", {}).items():
            row[target] = src[col]
        for target, spec in m.get("values", {}).items():
            if "fixed" in spec:
                row[target] = spec["fixed"]
                continue
            v = src[spec["column"]]
            if v == "" and "blank" in spec:
                row[target] = spec["blank"]
            elif v in spec["map"]:
                row[target] = spec["map"][v]
            else:
                unknown.setdefault(f"{spec['column']} -> {target}", set()).add(v)
        parsed: dict[str, datetime | None] = {}
        for target, col in m.get("dates", {}).items():
            v = src[col]
            if v:
                try:
                    parsed[target] = _parse_date(v, formats, drop_tz, seen_offsets)
                    row[target] = parsed[target].strftime(DATETIME_FORMAT)
                except ValueError:
                    bad_dates.append(f"line {line}: '{col}' = '{v}'")
        for target, spec in m.get("counts", {}).items():
            v = src[spec["column"]]
            if v:
                if not _is_whole(v):
                    unknown.setdefault(f"{spec['column']} -> {target} (whole number)", set()).add(v)
                else:
                    row[target] = str(max(0, int(v) - spec.get("minus", 0)))
        for target, spec in m.get("yes_no_counts", {}).items():
            v = src[spec["column"]]
            if v == spec["yes"]:
                row[target] = "1"
            elif v == spec["no"]:
                row[target] = "0"
            elif v:
                unknown.setdefault(f"{spec['column']} -> {target}", set()).add(v)
        for target, spec in m.get("flags", {}).items():
            v = src[spec["column"]]
            if v in spec["map"]:
                row[target] = spec["map"][v]
            elif v:
                unknown.setdefault(f"{spec['column']} -> {target}", set()).add(v)
        for target, col in m.get("minutes_after_open", {}).items():
            v = src[col]
            if v and "opened_at" in parsed:
                if not _is_whole(v):
                    unknown.setdefault(f"{col} -> {target} (minutes)", set()).add(v)
                else:
                    row[target] = (parsed["opened_at"] + timedelta(minutes=int(v))).strftime(DATETIME_FORMAT)
        for target, spec in m.get("flag_from_target", {}).items():
            done, due = src[spec["done"]], src[spec["target"]]
            if done and due:
                try:
                    row[target] = "true" if (_parse_date(done, formats, drop_tz, seen_offsets)
                                             <= _parse_date(due, formats, drop_tz, seen_offsets)) else "false"
                except ValueError:
                    bad_dates.append(f"line {line}: '{spec['done']}'/'{spec['target']}' = '{done}'/'{due}'")
        if "tags" in m:
            t = m["tags"]
            # Tags are compared without case: 'FCR' and 'fcr' are the same tag.
            tags = {x.strip().lower() for x in src[t["column"]].split(t.get("separator", " ")) if x.strip()}
            for tag, target in t.get("true_flags", {}).items():
                if tag.lower() in tags:
                    row[target] = "true"
                elif t.get("absent_is_false"):
                    row[target] = "false"
            for tag, status in t.get("status_if", {}).items():
                if tag.lower() in tags:
                    row["status"] = status
        # Some tools keep the old solved time when a ticket is reopened (Zendesk). For those, a ticket that is not
        # resolved/closed/cancelled now is not resolved: its earlier solved time is ignored and counted in a note.
        if m.get("resolved_from_closed") and row["status"] in ("resolved", "closed") and not row["resolved_at"]:
            # The person chose this ("match my columns"); counted in a note. Jira has no closed time: its
            # "Status category changed" (when the ticket moved to done) stands in, only for finished tickets.
            done_col = m.get("done_at", {}).get("column")
            if row["closed_at"]:
                row["resolved_at"] = row["closed_at"]
                from_closed += 1
            elif done_col and src.get(done_col):
                try:
                    row["resolved_at"] = _parse_date(src[done_col], formats, drop_tz, seen_offsets).strftime(
                        DATETIME_FORMAT)
                    from_closed += 1
                except ValueError:
                    bad_dates.append(f"line {line}: '{done_col}' = '{src[done_col]}'")
        if keep_resolved_for and row["status"] not in keep_resolved_for and row["resolved_at"]:
            row["resolved_at"] = ""
            cleared_resolved += 1
        for col in m.get("person_columns", []) + m.get("email_columns", []) + m.get("more_person_columns", []):
            for v in multi.get(col, []):  # more_person_columns: names too, but not in every export
                if v:
                    names.add(v)
        for target in ("client", "category", "subcategory", "assignment_group"):
            if FORMULA.match(row[target]):
                formulas.append(f"line {line}: {target} = '{row[target]}'")
        key = (row["client"], row["ticket_id"])
        if row["ticket_id"] and key in seen_keys:
            duplicates.append(f"{row['ticket_id']} (lines {seen_keys[key]} and {line})")
        seen_keys.setdefault(key, line)
        problems = check_row(row, line)
        if problems:
            rejects.append((row.get("ticket_id") or f"line {line}", "; ".join(p.split(": ", 1)[1] for p in problems)))
        else:
            rows.append(row)

    stops = []
    for where, values in sorted(unknown.items()):
        shown = sorted(values)[:10]
        stops.append(f"unknown value(s) in {where}: {shown}" + (" ..." if len(values) > 10 else ""))
    if bad_dates:
        stops.append(f"{len(bad_dates)} date(s) not in the expected format {formats}: {bad_dates[:5]}")
    if ragged:
        stops.append(f"{len(ragged)} row(s) with the wrong number of cells (a cut-off line, or an unquoted "
                     f"'{m.get('delimiter', ',')}' inside a text): {ragged[:5]}")
    if "allowed_offsets" in m and seen_offsets - allowed_offsets:
        stops.append(f"time zone(s) {sorted(seen_offsets - allowed_offsets)} found; this map expects "
                     f"{sorted(allowed_offsets)} (the service's local time). Export in local time, or change the map.")
    if formulas:
        stops.append(f"{len(formulas)} cell(s) hold Excel formula text instead of a value (the file was saved from "
                     f"Excel with formulas): {formulas[:5]}. Export again straight from the ticket tool.")
    if duplicates:
        stops.append(f"{len(duplicates)} ticket number(s) appear more than once for the same client: "
                     f"{duplicates[:5]}. Export again without the repeated rows.")
    for who, why in sorted(no_column.items()):
        stops.append(f"the SLA settings for {who} take waiting time from the column {why}. Correct the column name "
                     f"under [waiting_time] in the SLA settings, switch it off there, or export again with the column.")
    for (column, unit), found in bad_waiting.items():
        stops.append(_waiting_stop(column, unit, found, excel, header))
    if rejects and not allow_rejects:
        shown = "; ".join(f"{t}: {r}" for t, r in rejects[:5])
        stops.append(f"{len(rejects)} row(s) do not fit the common format: {shown}")
    if stops:
        raise ReaderStop(f"{name} export {path} cannot be read safely:\n" + "\n".join(stops))

    notes = []
    if ruled:
        for r in rows:
            r.setdefault(WAITING_COLUMN, "")
        notes.append(f"{WAITING_COLUMN}: waiting time read from the column the client's SLA settings name, in the unit "
                     f"set there; only for clients with that setting")
    if from_closed:
        used = "closed time" if not m.get("done_at") else "closed time (or the time they moved to done)"
        notes.append(f"resolved_at: {from_closed} resolved or closed ticket(s) had no resolved time; their {used} "
                     f"is used instead (your choice)")
    if cleared_resolved:
        notes.append(f"resolved_at: {cleared_resolved} reopened ticket(s) are open again; their earlier solved time "
                     f"is ignored")
    # Blank is not zero: "no tag means false" only holds for a client that uses the tag at all. A client whose
    # tickets never carry it simply does not record it, so its flag is "not provided", not 0%.
    if "tags" in m and m["tags"].get("absent_is_false"):
        for tag, target in m["tags"].get("true_flags", {}).items():
            users = {r["client"] for r in rows if r[target] == "true"}
            for r in rows:
                if r["client"] not in users:
                    r[target] = ""
            silent = sorted({r["client"] for r in rows} - users)
            if silent:
                notes.append(f"{target}: the '{tag}' tag never appears for {silent}, so it is 'not provided' there "
                             f"(a tag-only export cannot tell 'never' from 'not recorded')")
    for target in m.get("flag_from_target", {}):
        notes.append(f"{target}: worked out from the export's target date (done on or before target = met)")
    for target in m.get("minutes_after_open", {}):
        notes.append(f"{target}: worked out from minutes after opening (to the minute)")
    if "tags" in m and m["tags"].get("absent_is_false"):
        for tag, target in m["tags"].get("true_flags", {}).items():
            notes.append(f"{target}: from the '{tag}' tag; tickets without the tag count as false")
    for target in m.get("not_in_export", []):
        notes.append(f"{target}: not in this export, shown as 'not provided'")
    notes += m.get("notes", [])
    has_seconds = excel and any(isinstance(c, xlsx.DateCell) and c.when.second for _, cells in numbered for c in cells)
    if any("%S" not in f for f in formats) and not has_seconds:
        notes.append("times in this export have no seconds; resolution times are to the minute")
    return rows, rejects, names, notes


def write(rows: list[dict[str, str]], out_path: str | Path, notes: list[str] | None = None) -> None:
    """The common ticket file; with the waiting_seconds column only when the rows carry it. With notes: also <stem>_reader_notes.txt beside it, which the internal copy of the
    report shows (Step 17: what the reader worked out, e.g. "closed time used", must reach the report)."""
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        columns = [*COLUMNS, WAITING_COLUMN] if any(WAITING_COLUMN in r for r in rows) else COLUMNS
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)
    side = notes_file(out_path)
    if notes is not None:
        side.write_text("# How the ticket export was read (shown in the internal copy of the report)\n"
                        + "".join(f"{n}\n" for n in notes), encoding="utf-8")
    elif side.exists():
        side.unlink()  # never let an older run's notes describe this file


def notes_file(tickets_csv: str | Path) -> Path:
    p = Path(tickets_csv)
    return p.with_name(p.stem + "_reader_notes.txt")


def read_notes(tickets_csv: str | Path) -> list[str] | None:
    """The reader's notes saved beside a common ticket file, or None when there are none (a file made by hand)."""
    side = notes_file(tickets_csv)
    if not side.is_file():
        return None
    return [ln for ln in side.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
