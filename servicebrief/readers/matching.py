"""Step 16: "match my columns".

Real exports differ from our maps: renamed or custom columns, other date formats, other values. When an export does
not fit, the tool asks plain questions instead of stopping with a technical message, and it never guesses:

    qs = questions(export, base_map, matches)      # what could not be placed (empty list = it fits)
    answer(matches, qs[0], code, text)              # the person's choice, one question at a time
    save_matches(path, matches)                     # kept for next month
    rows, ... = mapped.read(export, tool, mapping=effective(base_map, matches))

`matches` is a small dict saved as JSON (see `new_matches`). Answers are keyed by the base map's own column names,
so they stay valid month after month; a column that disappears from a later export is simply asked about again.
Questions about columns come first; dates and values are asked once the columns are in place.
"""
from __future__ import annotations

import copy
import csv
import difflib
import io
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from servicebrief.readers import xlsx
from servicebrief.readers.mapped import (UTF8_LETTER, ReaderStop, _parse_date, excel_problems, read_excel, read_text,
                                         usual_headers)

VERSION = 1
MAX_VALUES = 15  # more unknown values than this in one column = probably the wrong column
DELIMITERS = {",": "commas (,)", ";": "semicolons (;)", "\t": "tabs", "|": "bars (|)"}

PURPOSE = {
    "ticket_id": "the ticket number",
    "client": "the client (customer company) each ticket belongs to",
    "type": "the ticket type: incident, request, change or problem",
    "priority": "the priority",
    "status": "the status",
    "category": "the category",
    "subcategory": "the subcategory",
    "channel": "how the ticket came in: phone, e-mail, portal and so on",
    "assignment_group": "the team the ticket is assigned to",
    "short_description": "the short description (title) of the ticket",
    "opened_at": "the date and time the ticket was opened",
    "first_response_at": "the date and time of the first response",
    "resolved_at": "the date and time the ticket was resolved",
    "closed_at": "the date and time the ticket was closed",
    "reassignment_count": "how many times the ticket was passed to another team",
    "reopen_count": "how many times the ticket was reopened",
    "first_contact_resolution": "whether the ticket was solved at the first contact",
    "sla_response_met": "whether the response SLA was met",
    "sla_resolution_met": "whether the resolution SLA was met",
    "persons": "people's names (used only for the leak check, never in the report)",
    "tags": "the tags or labels",
    "done": "the date the ticket was done (to work out whether the SLA was met)",
    "target": "the SLA target date",
}
# A report cannot be made without these.
REQUIRED = {"ticket_id", "client", "type", "priority", "status", "opened_at", "resolved_at"}

EMPTY = "empty"  # the option code for "not known": a form cannot send an empty choice

VALUE_WORDS = {
    "type": {"incident": "an incident (something is broken)", "request": "a service request",
             "change": "a change", "problem": "a problem (the cause behind incidents)"},
    "priority": {"P1": "P1 (most urgent)", "P2": "P2", "P3": "P3", "P4": "P4 (least urgent)"},
    "status": {"open": "open (new, nobody working on it yet)", "in_progress": "being worked on",
               "on_hold": "waiting (on hold, waiting for the user or a supplier)", "resolved": "resolved (solved)",
               "closed": "closed", "cancelled": "cancelled"},
    "channel": {"phone": "phone", "email": "e-mail", "portal": "self-service portal or web form", "chat": "chat",
                "walk-in": "walk-in (in person)", "monitoring": "monitoring or an automatic alert",
                "other": "other", EMPTY: "not known (leave it empty)"},
}
FLAG_WORDS = {"true": "yes / met", "false": "no / not met", EMPTY: "not known (leave it empty)"}
FIXED_TYPES = ("incident", "request", "change", "problem")

# Date forms we can offer. Each one must parse every date in the export to be offered.
DATE_FORMATS = [
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M %z",
    "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%y %H:%M",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y %I:%M %p",
    "%m/%d/%y %I:%M %p", "%d/%m/%Y %I:%M %p", "%d/%m/%y %I:%M %p",  # both orders, so neither is assumed
    "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M",
    "%d/%b/%y %I:%M %p", "%d/%b/%Y %I:%M %p", "%d/%b/%y %H:%M", "%d %b %Y %H:%M", "%d %b %Y %H:%M:%S",
]


class CannotMatch(ReaderStop):
    """The export cannot be fitted by answering questions; the message says why in plain words."""


class NotThisTool(CannotMatch):
    """Hardly any of the map's columns are in the file: it is not this tool's export (or not an export at all)."""


@dataclass
class Question:
    id: str                 # "col:<map column>", "val:<common column>:<value>", "date", "offset:<+hhmm>", ...
    title: str              # the question in plain words
    options: list[tuple[str, str]]  # (code, plain words)
    detail: str = ""        # a line of help under the question
    needs_text: list[str] = field(default_factory=list)  # option codes that need a typed answer
    purpose: str = ""       # for a column question: what the column is for (a key of PURPOSE)

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "options": [list(o) for o in self.options],
                "detail": self.detail, "needs_text": self.needs_text, "purpose": self.purpose}

    @classmethod
    def from_dict(cls, d: dict) -> "Question":
        return cls(d["id"], d["title"], [tuple(o) for o in d["options"]], d.get("detail", ""),
                   list(d.get("needs_text", [])), d.get("purpose", ""))


# ---------------------------------------------------------------------------------------------------------------
# The saved answers

def new_matches(map_name: str) -> dict:
    return {"servicebrief_column_matches": VERSION, "map": map_name, "saved": "", "columns": {}, "fixed": {},
            "values": {}}


def load_matches(path: str | Path, map_name: str) -> dict:
    """The saved answers for this map, checked strictly. A file for another tool or language stops."""
    p = Path(path)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CannotMatch(f"The saved column matches {p} cannot be read ({e}).") from e
    version = d.get("servicebrief_column_matches") if isinstance(d, dict) else None
    if type(version) is not int or version != VERSION:
        raise CannotMatch(f"{p} is not a DeskScribe column matches file.")
    if d.get("map") != map_name:
        raise CannotMatch(f"The saved column matches {p} are for '{d.get('map')}', but this export is read as "
                          f"'{map_name}'. Choose the right tool and column language, or another matches file.")
    out = new_matches(map_name)
    out["saved"] = str(d.get("saved", ""))
    for key, kind in (("columns", dict), ("fixed", dict), ("values", dict)):
        v = d.get(key, {})
        if not isinstance(v, kind):
            raise CannotMatch(f"{p}: '{key}' must be a {kind.__name__}.")
        out[key] = v
    if not all(isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in out["columns"].items()):
        raise CannotMatch(f"{p}: 'columns' must map column names to a column name or null.")
    if not all(isinstance(v, str) for v in out["fixed"].values()):
        raise CannotMatch(f"{p}: 'fixed' values must be text.")
    for t, vm in out["values"].items():
        if not isinstance(vm, dict) or not all(isinstance(a, str) and isinstance(b, str) for a, b in vm.items()):
            raise CannotMatch(f"{p}: 'values' for '{t}' must map text to text.")
    for key in ("date_format", "encoding", "delimiter"):
        if key in d:
            if not isinstance(d[key], str):
                raise CannotMatch(f"{p}: '{key}' must be text.")
            out[key] = d[key]
    if "ignored" in d:
        if not isinstance(d["ignored"], list) or not all(isinstance(x, str) for x in d["ignored"]):
            raise CannotMatch(f"{p}: 'ignored' must be a list of column names.")
        out["ignored"] = d["ignored"]
    if "resolved_from_closed" in d:
        if not isinstance(d["resolved_from_closed"], bool):
            raise CannotMatch(f"{p}: 'resolved_from_closed' must be true or false.")
        out["resolved_from_closed"] = d["resolved_from_closed"]
    if "offsets" in d:
        if not isinstance(d["offsets"], list) or not all(isinstance(x, str) for x in d["offsets"]):
            raise CannotMatch(f"{p}: 'offsets' must be a list of text.")
        out["offsets"] = d["offsets"]
    return out


def save_matches(path: str | Path, matches: dict) -> Path | None:
    """Write the answers. An older file of the same name is kept as <name>.<time>.bak, never deleted.
    Returns the backup path, if one was made."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if p.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = p.with_name(f"{p.name}.{stamp}.bak")
        n = 2
        while backup.exists():
            backup = p.with_name(f"{p.name}.{stamp}-{n}.bak")
            n += 1
        os.replace(p, backup)
    d = dict(matches, saved=date.today().isoformat())
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return backup


def describe(matches: dict) -> list[str]:
    """The saved answers in plain words, for the person to check."""
    out = []
    for col, to in sorted(matches.get("columns", {}).items()):
        out.append(f"'{col}' is read from the column '{to}'" if to else f"'{col}': not in this export")
    for t, v in sorted(matches.get("fixed", {}).items()):
        out.append(f"every ticket's {t} is '{v}'")
    for t, vm in sorted(matches.get("values", {}).items()):
        for a, b in sorted(vm.items()):
            out.append(f"{t} '{a}' means '{b or 'not known'}'")
    if matches.get("date_format"):
        out.append(f"dates are read as {matches['date_format']}")
    for key, words in (("encoding", "the file is read as"), ("delimiter", "columns are separated by")):
        if matches.get(key):
            out.append(f"{words} {DELIMITERS.get(matches[key], matches[key])}")
    if matches.get("offsets"):
        out.append(f"time zone(s) {matches['offsets']} are the service's local time")
    if "resolved_from_closed" in matches:
        out.append("closed tickets with no resolved time: " + ("their closed time is used as the resolved time"
                                                              if matches["resolved_from_closed"] else
                                                              "the read stops and lists them"))
    return out


# ---------------------------------------------------------------------------------------------------------------
# The map with the answers applied

def effective(base: dict, matches: dict | None) -> dict:
    """The base map with the saved answers applied (the base map itself is never changed)."""
    m = copy.deepcopy(base)
    if not matches:
        return m
    cols = matches.get("columns", {})
    fixed = matches.get("fixed", {})
    gone = list(m.get("not_in_export", []))

    def ren(c):
        return cols.get(c, c)

    def drop(target):
        if target not in gone:
            gone.append(target)

    if "client" in fixed:
        m["client"] = {"fixed": fixed["client"]}
    elif "client" in m and "column" in m["client"] and ren(m["client"]["column"]):
        m["client"]["column"] = ren(m["client"]["column"])
    for section in ("columns", "dates", "minutes_after_open"):
        for t, c in list(m.get(section, {}).items()):
            if ren(c) is None:
                del m[section][t]
                drop(t)
            else:
                m[section][t] = ren(c)
    for section in ("values", "counts", "flags", "yes_no_counts"):
        for t, spec in list(m.get(section, {}).items()):
            if section == "values" and t in fixed:
                m[section][t] = {"fixed": fixed[t]}
                continue
            if ren(spec["column"]) is None:
                del m[section][t]
                drop(t)
                continue
            spec["column"] = ren(spec["column"])
            if section in ("values", "flags") and t in matches.get("values", {}):
                spec["map"] = {**spec["map"], **matches["values"][t]}
    for t, spec in list(m.get("flag_from_target", {}).items()):
        if ren(spec["done"]) is None or ren(spec["target"]) is None:
            del m["flag_from_target"][t]
            drop(t)
        else:
            spec["done"], spec["target"] = ren(spec["done"]), ren(spec["target"])
    if "tags" in m:
        if ren(m["tags"]["column"]) is None:
            for t in m["tags"].get("true_flags", {}).values():
                drop(t)
            del m["tags"]
        else:
            m["tags"]["column"] = ren(m["tags"]["column"])
    for section in ("person_columns", "email_columns"):
        if section in m:
            m[section] = [ren(c) for c in m[section] if ren(c) is not None]
    if gone:
        m["not_in_export"] = gone
    lost = sorted(set(gone) & REQUIRED)
    bad_fixed = sorted(set(fixed) - {"client", "type"})
    if lost or bad_fixed or ("type" in fixed and fixed["type"] not in FIXED_TYPES):
        raise CannotMatch(f"The saved column matches leave out what the report needs ({', '.join(lost or bad_fixed) or 'type'}). "
                          f"Ask the column questions again (the old file is kept).")
    if matches.get("date_format"):
        m.pop("date_format", None)
        m["date_formats"] = [matches["date_format"]]
        if "%z" in matches["date_format"]:
            m["drop_timezone"] = True
            m.setdefault("allowed_offsets", [])  # only the zones the person confirmed (none yet = none)
    if matches.get("offsets"):
        m["allowed_offsets"] = sorted(set(m.get("allowed_offsets", [])) | set(matches["offsets"]))
    if matches.get("resolved_from_closed"):
        m["resolved_from_closed"] = True
    for key in ("encoding", "delimiter"):
        if matches.get(key):
            m[key] = matches[key]
    return m


def _slots(m: dict) -> list[tuple[str, str]]:
    """Every (export column, purpose) the map reads."""
    out: list[tuple[str, str]] = []
    if "column" in m.get("client", {}):
        out.append((m["client"]["column"], "client"))
    for section in ("columns", "dates", "minutes_after_open"):
        out += [(c, t) for t, c in m.get(section, {}).items()]
    for section in ("values", "counts", "flags", "yes_no_counts"):
        out += [(s["column"], t) for t, s in m.get(section, {}).items() if "fixed" not in s]
    for t, s in m.get("flag_from_target", {}).items():
        out += [(s["done"], "done"), (s["target"], "target")]
    if "tags" in m:
        out.append((m["tags"]["column"], "tags"))
    out += [(c, "persons") for c in m.get("person_columns", []) + m.get("email_columns", [])]
    return out


# ---------------------------------------------------------------------------------------------------------------
# The questions

def _example(rows: list[list[str]], i: int) -> str:
    for r in rows:
        if i < len(r) and r[i].strip():
            v = r[i].strip()
            return v if len(v) <= 40 else v[:37] + "..."
    return ""


def _column_question(key: str, col: str, purpose: str, header: list[str], rows: list[list[str]],
                     why: str = "", used: dict[str, str] | None = None, exclude: str | None = None) -> Question:
    required = purpose in REQUIRED
    low = col.lower()
    close = difflib.get_close_matches(low, [h.lower() for h in header], n=3, cutoff=0.6)
    close += [h.lower() for h in header if len(low) >= 4 and (low in h.lower() or h.lower() in low)
              and len(h) >= 4 and h.lower() not in close][:3]
    used = used or {}
    order = sorted((i for i in range(len(header)) if header[i] != exclude),
                   key=lambda i: (header[i].lower() not in close, header[i] in used, i))
    opts = []
    for i in order:
        ex = _example(rows, i)
        hint = " - the name looks close" if header[i].lower() in close else ""
        if header[i] in used:
            hint += f" - already read for {PURPOSE.get(used[header[i]], used[header[i]])}"
        opts.append((f"col:{header[i]}", f"'{header[i]}'" + (f" (for example '{ex}')" if ex else " (empty)") + hint))
    needs_text = []
    if purpose == "type":
        opts += [(f"fixed:{t}", f"No such column: every ticket in this export is {VALUE_WORDS['type'][t]}")
                 for t in FIXED_TYPES]
    if purpose == "client":
        opts.append(("fixed_client", "No such column: the whole file is for one client (type its name)"))
        needs_text = ["fixed_client"]
    if not required:
        opts.append(("none", "Not in this export: show it as 'not provided' in the report"))
    words = PURPOSE.get(purpose, purpose)
    title = why or f"The export has no column '{col}' for {words}. Which column holds it?"
    detail = ("This is needed to make the report." if required else
              "If the export does not have it, choose 'Not in this export'.")
    return Question(f"col:{key}", title, opts, detail, needs_text, purpose)


def _value_options(target: str, flag: bool) -> list[tuple[str, str]]:
    words = FLAG_WORDS if flag else VALUE_WORDS[target]
    return [(code, w) for code, w in words.items()]


def _date_words(fmt: str, example: str) -> str:
    dt = datetime.strptime(example, fmt)
    tz = " (its time zone is dropped; the clock time is kept)" if "%z" in fmt else ""
    return f"'{example}' means {dt.day} {dt:%B %Y}, {dt:%H:%M}{tz}"


def _csv_table(p: Path, m: dict, matches: dict) -> "list[list[str]] | Question":
    """The CSV export's lines, or the one question (encoding, separator) to answer before they can be read."""
    data = p.read_bytes()
    try:
        text, _ = read_text(p, m)
    except ReaderStop as e:
        if matches.get("encoding") == "cp1252" or "broken byte" in str(e):
            raise CannotMatch(str(e)) from e
        if UTF8_LETTER.search(data):
            raise CannotMatch(f"{p.name} is UTF-8 text with a broken byte. Save it again as 'CSV UTF-8' (or open "
                              f"and save it in Excel), then use the new file.") from e
        first = data.splitlines()[0][:150].decode("cp1252", "replace") if data else ""
        return Question("encoding", "The file is not saved as UTF-8 text. Is the first line shown right here?",
                        [("cp1252", f"Yes, read it as Windows text: {first}")],
                        "Exports from ServiceNow and from Excel on Windows are often saved this way. If the "
                        "line looks wrong, save the export as 'CSV UTF-8' instead and start again.")
    delim = m.get("delimiter", ",")
    try:
        table = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delim, strict=True)]
    except csv.Error as e:
        raise CannotMatch(f"The export has a broken quote mark ({e}); a text cell is not closed, so tickets after "
                          f"it cannot be told apart. Export again, or fix the quote in the file.") from e
    if not table:
        raise CannotMatch(f"{p.name} is empty.")
    if len(table[0]) <= 2:  # 2: a header name with the usual separator inside, e.g. "City, Country;Status;..."
        others = []
        for d in DELIMITERS:
            if d != delim:
                head = next(csv.reader(io.StringIO(text.split("\n", 1)[0]), delimiter=d), [])
                if len(head) >= 3 and len(head) > 2 * len(table[0]):
                    others.append((d, f"{DELIMITERS[d]}: {len(head)} columns, starting "
                                      + ", ".join(f"'{h.strip()}'" for h in head[:4])))
        if others:
            return Question("delimiter", "The columns are not separated the way this tool usually does it. "
                                         "How are they separated?", others)
    return table


def questions(path: str | Path, base: dict, matches: dict | None = None) -> list[Question]:
    """What cannot be placed in this export with the map and the saved answers. Empty = it fits.

    Raises CannotMatch when no answer could fix it (an unreadable Excel file or cell, dates in an unknown form,
    ...)."""
    matches = matches or new_matches("")
    m = effective(base, matches)
    p = Path(path)
    excel = xlsx.is_excel(p)
    if excel:  # no encoding or separator to ask about
        try:
            header, numbered = read_excel(p, m.get("tool", ""))
        except ReaderStop as e:
            raise CannotMatch(str(e)) from e
        rows = [r for _, r in numbered if any(c.strip() for c in r)]
    else:
        table = _csv_table(p, m, matches)
        if isinstance(table, Question):
            return [table]
        header = [h.strip() for h in table[0]]
        rows = [r for r in table[1:] if len(r) == len(header) and any(c.strip() for c in r)]
    header = usual_headers(header, m)  # as the reader will see them
    col_of = {h: i for i, h in reversed(list(enumerate(header)))}
    reverse = {to: k for k, to in matches.get("columns", {}).items() if to}

    asked: set[str] = set()
    out: list[Question] = []
    used = {c: p for c, p in _slots(m) if c in col_of}
    if len(used) < 2:  # questions about every column would only hide that this is the wrong file or tool
        wanted = [c for c, _ in _slots(m)][:4]
        raise NotThisTool(f"missing column(s): almost none of the usual {m.get('tool', '')} columns "
                          f"({', '.join(repr(c) for c in wanted)} ...) are in {p.name}. Check that it is the ticket "
                          f"export, and that the tool and the column language are right.")
    purposes: dict[str, list[str]] = {}
    for col, purpose in _slots(m):
        purposes.setdefault(col, []).append(purpose)
    # A saved answer is only for a column the export lacked. When the map's own column is back, ask again.
    base_purpose = {}
    for col, purpose in _slots(base):
        base_purpose.setdefault(col, purpose if purpose in REQUIRED else base_purpose.get(col, purpose))
    stale = {k: f"to read it from '{to}'" if to else "that the export does not have it"
             for k, to in matches.get("columns", {}).items()
             if k in col_of and to != k and k not in matches.get("ignored", [])}
    fixed = matches.get("fixed", {})
    if "client" in fixed and base.get("client", {}).get("column") in col_of:
        stale[base["client"]["column"]] = f"that the whole file is for '{fixed['client']}'"
    type_col = base.get("values", {}).get("type", {}).get("column")
    if "type" in fixed and type_col in col_of:
        stale[type_col] = f"that every ticket is {fixed['type']}"
    for k, was in stale.items():
        purpose = base_purpose.get(k, "")
        q = _column_question(k, k, purpose, header, rows, used=used)
        q.title = (f"Your saved answer for {PURPOSE.get(purpose, purpose)} says {was}, but this export now has "
                   f"the column '{k}'. Which column holds it?")
        out.append(q)
        asked.add(k)
    for col, purpose in _slots(m):
        if col in col_of or col in asked:
            continue
        asked.add(col)
        purpose = next((x for x in purposes[col] if x in REQUIRED), purpose)  # a required use is never "none"
        key = reverse.get(col, col)
        q = _column_question(key, col, purpose, header, rows, used=used)
        if key != col:
            q.title = (f"Last time you chose the column '{col}' for {PURPOSE.get(purpose, purpose)}, but this "
                       f"export has no such column. Which column holds it now?")
        out.append(q)
    if out:
        return out  # dates and values are asked once every column is in place
    if excel:
        why = excel_problems(header, numbered, m)
        if why:
            raise CannotMatch(f"{p.name} cannot be read safely:\n{why}")

    # Dates: every date in the columns the map reads must fit one form.
    formats = m.get("date_formats") or [m.get("date_format", "%Y-%m-%d %H:%M:%S")]
    date_cols = list(m.get("dates", {}).values())
    for s in m.get("flag_from_target", {}).values():
        date_cols += [s["done"], s["target"]]
    values = [r[col_of[c]].strip() for c in dict.fromkeys(date_cols) for r in rows if r[col_of[c]].strip()]
    values = [v for v in values if not isinstance(v, xlsx.DateCell)]  # Excel date cells need no question
    drop_tz = m.get("drop_timezone", False)

    def fits(fmts):
        for v in values:
            try:
                _parse_date(v, fmts, drop_tz)
            except ValueError:
                return False
        return True
    if values and not fits(formats):
        cands = [f for f in DATE_FORMATS if fits([f])]
        if not cands:
            shown = ", ".join(f"'{v}'" for v in list(dict.fromkeys(values))[:3])
            raise CannotMatch(f"The dates in this export ({shown}) are in a form the tool does not know yet. "
                              f"Export the dates as day.month.year hours:minutes or year-month-day hours:minutes "
                              f"if the ticket tool lets you; otherwise send us one example line without names.")
        # pick an example that tells day-first from month-first, if there is one
        ex = next((v for v in values if len({datetime.strptime(v, f).strftime("%d%m") for f in cands}) > 1),
                  values[0])
        out.append(Question("date", "The dates are not in the form this tool usually writes. Which reading is "
                                    "right?", [(f, _date_words(f, ex)) for f in cands],
                            "Look at the example: pick the line where day and month are right."))
        return out

    # Time zones: a date with a time zone is kept as the clock time shown, so the zone must be the service's own.
    if (drop_tz or any("%z" in f for f in formats)) and values:
        seen = set()
        for v in values:
            try:
                dt = datetime.strptime(v, next(f for f in formats if _try(v, f)))
            except (StopIteration, ValueError):
                continue
            if dt.tzinfo is not None:
                seen.add(dt.strftime("%z"))
        allowed = set(m.get("allowed_offsets", []))
        for off in sorted(seen - allowed):
            words = "UTC (world time)" if off == "+0000" else f"UTC{off[:3]}:{off[3:]}"
            out.append(Question(f"offset:{off}", f"Some times in this export are in time zone {words}. Is that the "
                                                 f"service desk's own local time?",
                                [("yes", "Yes, that is our local time (for example winter or summer time)"),
                                 ("no", "No: the export is in another time zone")],
                                "The report uses the clock time as the service's local time (business hours, "
                                "SLA). If it is another zone, export in local time instead."))

    # Values: every value in a mapped column must have a meaning.
    for section, flag in (("values", False), ("flags", True)):
        for target, spec in m.get(section, {}).items():
            if "fixed" in spec:
                continue
            i = col_of[spec["column"]]
            seen_v = {r[i].strip() for r in rows}
            unknown = sorted(v for v in seen_v if v not in spec["map"]
                             and not (v == "" and ("blank" in spec or flag)))
            if not unknown:
                continue
            key = reverse.get(spec["column"], spec["column"])
            if len(unknown) > MAX_VALUES:
                shown = ", ".join(f"'{v}'" for v in unknown[:4])
                out.append(_column_question(
                    key, spec["column"], target, header, rows, exclude=spec["column"],
                    why=f"The column '{spec['column']}' has {len(unknown)} different values ({shown} ...), which do "
                        f"not look like {PURPOSE.get(target, target)}. Which column holds it?", used=used))
                continue
            if target not in VALUE_WORDS and not flag:
                continue  # no plain words for this column: the reader stops with its own reason
            if flag and target not in REQUIRED and all(CLOCK.match(v) for v in unknown if v):
                # Jira Cloud's CSV shows the time left on an SLA clock ('36:00'), not met/breached (Step 17,
                # real trial export). Asking 'what does 36:00 mean' value by value would invite a guess.
                shown = ", ".join(f"'{v}'" for v in unknown[:4])
                out.append(Question(
                    f"val:{target}:{unknown[0]}",
                    f"The column '{spec['column']}' holds times ({shown}{' ...' if len(unknown) > 4 else ''}), "
                    f"not 'met' or 'breached'. Leave it out of the report?",
                    [("drop_column", f"Yes, leave it out: {PURPOSE.get(target, target)} is shown as 'not provided'")],
                    "These look like the time left on the SLA clock. They cannot tell met from breached, so the "
                    "tool will not guess. If you need this figure, export a column that says met or breached.",
                    purpose=key))
                continue
            for v in unknown:
                opts = _value_options(target, flag)
                if target in REQUIRED:
                    opts = [o for o in opts if o[0] != EMPTY]
                else:
                    opts.append(("drop_column", f"None of these: the column '{spec['column']}' does not hold "
                                                f"{PURPOSE.get(target, target)}; leave it out of the report"))
                shown = f"'{v}'" if v else "an empty cell"
                out.append(Question(f"val:{target}:{v}", f"What does {shown} mean in the column "
                                                         f"'{spec['column']}'?", opts,
                                    f"This column holds {PURPOSE.get(target, target)}.", purpose=key))
    if out or "resolved_from_closed" in matches:
        return out

    # Real exports have closed tickets with no resolved time (5 of 52 in the UCI 498 sample). Ask once what to do.
    status, dates = m.get("values", {}).get("status", {}), m.get("dates", {})
    closed_col = dates.get("closed_at") if dates.get("closed_at") in col_of else m.get("done_at", {}).get("column")
    if "column" in status and dates.get("resolved_at") in col_of and closed_col in col_of:
        si, ri, ci = col_of[status["column"]], col_of[dates["resolved_at"]], col_of[closed_col]
        done = [r for r in rows if status["map"].get(r[si].strip()) in ("resolved", "closed") and not r[ri].strip()]
        with_closed = sum(1 for r in done if r[ci].strip())
        if with_closed:
            out.append(Question(
                "closed_no_resolved",
                f"{len(done)} ticket(s) are resolved or closed but have no resolved time; {with_closed} of them "
                f"have a closed time"
                + ("" if closed_col == dates.get("closed_at") else
                   f" (here: the column '{closed_col}', the time the ticket moved to done)")
                + ". What should the tool do?",
                [("stop", "Stop and list these tickets: I will correct them in the ticket tool and export again"),
                 ("use_closed", "Use each ticket's closed time as its resolved time (its resolution time can look "
                                "a little longer than it was)")],
                "Your choice is saved for next month. Tickets with no closed time either always stop the read."))
    return out


CLOCK = re.compile(r"^-?\d{1,4}:\d{2}$")  # '36:00', '-2:15': hours and minutes on an SLA clock


def _try(v: str, fmt: str) -> bool:
    try:
        datetime.strptime(v, fmt)
        return True
    except ValueError:
        return False


def answer(matches: dict, q: Question, code: str, text: str = "") -> None:
    """Record one answer. Raises CannotMatch for a choice that is not offered, or an answer that means 'stop'."""
    if code not in {c for c, _ in q.options}:
        raise CannotMatch(f"'{code}' is not one of the choices for: {q.title}")
    kind, _, rest = q.id.partition(":")
    if kind == "col":
        matches.setdefault("columns", {})
        if code == "fixed_client" and not (text or "").strip():
            raise CannotMatch("Type the client's name for the whole file.")
        fixed = matches.setdefault("fixed", {})
        if q.purpose in ("type", "client"):
            fixed.pop(q.purpose, None)  # a new answer replaces an earlier "every ticket is ..."
        if rest in matches.get("ignored", []):
            matches["ignored"].remove(rest)
        if code.startswith("col:"):
            matches["columns"][rest] = code[4:]
        elif code == "none":
            matches["columns"][rest] = None
        elif code.startswith("fixed:"):
            fixed["type"] = code[6:]
            matches["columns"].pop(rest, None)
        elif code == "fixed_client":
            name = (text or "").strip()
            if not name:
                raise CannotMatch("Type the client's name for the whole file.")
            fixed["client"] = name
            matches["columns"].pop(rest, None)
    elif kind == "val":
        target, _, value = rest.partition(":")
        if code == "drop_column":  # for a value question, `purpose` holds the map's column name
            matches.setdefault("columns", {})[q.purpose] = None
            matches.get("values", {}).pop(target, None)
            ignored = matches.setdefault("ignored", [])  # in the export, but not what the map means: never re-asked
            if q.purpose not in ignored:
                ignored.append(q.purpose)
            return
        matches.setdefault("values", {}).setdefault(target, {})[value] = "" if code == EMPTY else code
    elif kind == "date":
        matches["date_format"] = code
    elif kind == "offset":
        if code == "no":
            raise CannotMatch(f"The export's times are in another time zone ({rest}). Export them in the service "
                              f"desk's local time (a setting in the ticket tool or your user profile), then start "
                              f"again.")
        matches["offsets"] = sorted(set(matches.get("offsets", [])) | {rest})
    elif kind == "closed_no_resolved":
        matches["resolved_from_closed"] = code == "use_closed"
    elif kind in ("encoding", "delimiter"):
        matches[kind] = code
    else:
        raise CannotMatch(f"Unknown question {q.id}")
