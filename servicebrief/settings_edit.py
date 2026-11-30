"""Make and edit one client's SLA settings and branding from the page's forms (no HTML here, that is page.py).

What is edited is the remembered file (remember.py). A save reads the remembered file, changes only what the form
shows, writes the whole thing to a temporary folder, checks it with the same strict readers as an uploaded file, and
only then remembers it. So a setting the form does not know is never dropped: the reader stops the save instead.
Comment lines are not kept, apart from those at the top of the file.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import tempfile
import tomllib
import unicodedata
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

from servicebrief import branding, remember, sla_settings

KINDS = ("sla", "branding")
LOGOS = (("logo", "The client's logo"), ("provider_logo", "The provider's logo"))
TEXTS = ("display_name", "provider_name", "main_colour", "second_colour")
HEADERS = {"sla": "# SLA settings for one client (DeskScribe).\n",
           "branding": "# Branding for one client's report (DeskScribe). Logo paths are relative to this file.\n"}


class Problem(ValueError):
    """A plain-words reason nothing was saved."""


def client_name(text: str) -> str:
    name = " ".join((text or "").split())
    if not name:
        raise Problem("Type the client's name, exactly as it is in the ticket export.")
    if len(name) > 200 or any(unicodedata.category(c).startswith("C") for c in name):
        raise Problem("The client's name is too long, or has invisible characters in it. Type it again.")
    return name


# ---------------------------------------------------------------------------------------------------------------
# TOML

def _toml_string(text: str) -> str:
    # JSON's escapes are all valid in a TOML basic string; TOML also wants DEL escaped
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def _toml_key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else _toml_string(key)


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return _toml_string(v)
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):  # only inside a list: elsewhere a table gets its own section
        return "{" + ", ".join(f"{_toml_key(k)} = {_toml_value(x)}" for k, x in v.items()) + "}"
    raise Problem(f"The file holds a value that cannot be written back ({type(v).__name__}).")


def toml_text(data: dict) -> str:
    """Everything in `data` as TOML."""
    out: list[str] = []

    def table(t: dict, path: list[str]) -> None:
        plain = [(k, v) for k, v in t.items() if not isinstance(v, dict)]
        subs = [(k, v) for k, v in t.items() if isinstance(v, dict)]
        if path and (plain or not subs):
            out.append("\n[" + ".".join(_toml_key(p) for p in path) + "]")
        out.extend(f"{_toml_key(k)} = {_toml_value(v)}" for k, v in plain)
        for k, v in subs:
            table(v, path + [k])

    table(data, [])
    return "\n".join(out).lstrip("\n") + "\n"


def _top_comments(text: str) -> str:
    """The comment lines before the first setting."""
    top = []
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            break
        top.append(line)
    kept = "\n".join(top).strip()
    return kept + "\n" if kept else ""


# ---------------------------------------------------------------------------------------------------------------
# The remembered file

def load(store: Path, kind: str, client: str) -> tuple[dict | None, str]:
    """(the remembered file's settings, its top comments), or (None, "") when nothing is remembered."""
    if not remember.has(store, kind, client):
        return None, ""
    try:
        text = remember.path_of(store, kind, client).read_bytes().decode("utf-8-sig")
        return tomllib.loads(text), _top_comments(text)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise Problem(f"The remembered {remember.LABELS[kind]} for {client} cannot be read, so it cannot be edited "
                      "here. It was left as it is. Remove it on the first page, then make a new one.") from None


def fingerprint(store: Path, kind: str, client: str) -> str:
    """Changes whenever the remembered thing does; "" when there is none. A form carries it, so a save never
    replaces something the person has not seen."""
    if not remember.has(store, kind, client):
        return ""
    folder = remember.path_of(store, kind, client).parent
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(folder).as_posix().encode("utf-8", "replace") + b"\0")
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


# ---------------------------------------------------------------------------------------------------------------
# Settings -> form values (also for a file with a bad value in it: it is shown, to be corrected)

def _table(data, key: str) -> dict:
    v = data.get(key)
    return v if isinstance(v, dict) else {}


def _number(v) -> str:
    if isinstance(v, float) and math.isfinite(v):
        return format(Decimal(repr(v)), "f")
    return "" if v is None else str(v)


def _percent(v) -> str:
    if isinstance(v, str) and v.strip().lower() == "none":
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 1:
        return f"{v * 100:.1f}".removesuffix(".0")
    return "" if v is None else str(v)


def _clock_time(v) -> str:
    return v.strftime("%H:%M") if isinstance(v, time) else "" if v is None else str(v)


def sla_values(data: dict) -> dict:
    hours, overall, priority = _table(data, "business_hours"), _table(data, "overall"), _table(data, "priority")
    days = hours.get("days")
    v = {"days": [str(d).strip().title() for d in days] if isinstance(days, list) else [],
         "start": _clock_time(hours.get("start")), "end": _clock_time(hours.get("end")),
         "overall_response": _percent(overall.get("response_target")),
         "overall_resolution": _percent(overall.get("resolution_target"))}
    for p in sla_settings.PRIORITIES:
        t = _table(priority, p)
        v.update({f"{p}_respond": _number(t.get("respond_within_hours")),
                  f"{p}_resolve": _number(t.get("resolve_within_hours")), f"{p}_clock": str(t.get("clock", "")),
                  f"{p}_response_target": _percent(t.get("response_target")),
                  f"{p}_resolution_target": _percent(t.get("resolution_target"))})
    waiting = _table(data, "waiting_time")
    v["waiting_take_off"] = "1" if waiting.get("take_off") is True else ""
    v.update({f"waiting_{k}": str(waiting.get(k, "")) for k in ("column", "unit", "measured_in")})
    v["holidays"] = "\n".join(
        f"{year}: " + ", ".join(str(d) for d in (days if isinstance(days, list) else [days]))
        for year, days in _table(data, "holidays").items())
    return v


def new_sla_values() -> dict:
    """The example numbers of the command line's starting file; no holiday year (a list is never assumed)."""
    data = tomllib.loads(sla_settings.template("example"))
    data["holidays"] = {}
    return sla_values(data)


def branding_values(data: dict) -> dict:
    v = {k: str(data.get(k, "")) for k in TEXTS}
    v["template"] = str(data.get("template", "standard"))
    return v


# ---------------------------------------------------------------------------------------------------------------
# Form values -> settings

def _time_typed(text: str, label: str) -> str:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not m or not (int(m[1]) < 24 and int(m[2]) < 60 or (int(m[1]), int(m[2])) == (24, 0)):
        raise Problem(f"{label}: type a time like 08:00 or 17:30.")
    return f"{int(m[1]):02d}:{m[2]}"


def _hours_typed(text: str, label: str):
    t = text.replace(",", ".")
    if not re.fullmatch(r"\d{1,6}(\.\d{1,6})?", t) or float(t) * 3600 < 1:
        raise Problem(f"{label}: type a number of hours above 0, for example 4, or 0.5 for 30 minutes.")
    return float(t) if "." in t else int(t)


def _share_typed(text: str, label: str):
    t = text.removesuffix("%").strip().replace(",", ".")
    if not t:
        return "none"
    if not re.fullmatch(r"\d{1,3}(\.\d)?", t) or not 0 < float(t) <= 100:
        raise Problem(f"{label}: type a percentage above 0 and up to 100, for example 95 or 95.5, or leave the box "
                      "empty so it is not checked.")
    return float(Decimal(t) / 100)


def _holidays_typed(text: str) -> dict:
    out: dict[str, list[date]] = {}
    for line in filter(None, (x.strip() for x in text.splitlines())):
        m = re.fullmatch(r"(\d{4})\s*:(.*)", line)
        if not m:
            raise Problem(f"Public holidays: the line {line!r} must start with a year and a colon, for example "
                          "2026: 2026-01-01, 2026-12-25")
        year = m[1]
        if year in out:
            raise Problem(f"Public holidays: {year} has two lines. Put all its dates on one line.")
        out[year] = []
        for word in filter(None, re.split(r"[,;\s]+", m[2])):
            try:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", word):
                    raise ValueError
                day = date.fromisoformat(word)
            except ValueError:
                raise Problem(f"Public holidays: {word!r} is not a date written as year-month-day, for example "
                              f"{year}-12-25.") from None
            if str(day.year) != year:
                raise Problem(f"Public holidays: {word} is not in {year}. Put it on the line for its own year.")
            out[year].append(day)
    return out


def sla_data(values: dict, old: dict | None, client: str) -> dict:
    data = copy.deepcopy(old) if old else {}

    def section(parent: dict, key: str) -> dict:
        if not isinstance(parent.get(key), dict):
            parent[key] = {}
        return parent[key]

    data["client"] = client
    days = [d for d in sla_settings.DAY_NAMES if d in values["days"]]
    if not days:
        raise Problem("Working days: tick at least one day.")
    start, end = _time_typed(values["start"], "Day starts"), _time_typed(values["end"], "Day ends")
    if start == "24:00" or end <= start:
        raise Problem("Business hours: the day must end after it starts (24:00 is allowed only as the end).")
    section(data, "business_hours").update(days=days, start=start, end=end)
    overall = section(data, "overall")
    overall["resolution_target"] = _share_typed(values["overall_resolution"], "Overall target, resolved in time")
    overall["response_target"] = _share_typed(values["overall_response"], "Overall target, answered in time")
    priority = section(data, "priority")
    for p in sla_settings.PRIORITIES:
        if values[f"{p}_clock"] not in sla_settings.CLOCKS:
            raise Problem(f"{p}: choose which clock runs.")
        section(priority, p).update(
            respond_within_hours=_hours_typed(values[f"{p}_respond"], f"{p}, answer within"),
            resolve_within_hours=_hours_typed(values[f"{p}_resolve"], f"{p}, resolve within"),
            clock=values[f"{p}_clock"],
            response_target=_share_typed(values[f"{p}_response_target"], f"{p}, target answered in time"),
            resolution_target=_share_typed(values[f"{p}_resolution_target"], f"{p}, target resolved in time"))
    data["holidays"] = _holidays_typed(values["holidays"])
    _waiting_typed(values, data)
    return data


def _waiting_typed(values: dict, data: dict) -> None:
    """The [waiting_time] section. Unticked with the three boxes filled: kept, switched off. Unticked and all of them
    empty: no section."""
    on = bool(values["waiting_take_off"])
    column, unit, basis = (values[f"waiting_{k}"] for k in ("column", "unit", "measured_in"))
    old = data.get("waiting_time")
    if not (on or column or unit or basis):
        # a setting the form does not know stays, so the strict reader stops the save instead of dropping it
        if isinstance(old, dict) and set(old) <= sla_settings.WAITING_KEYS:
            del data["waiting_time"]
        return
    if not column:
        raise Problem("Waiting time: type the column's name, as in the export, or leave all of this part empty.")
    if unit not in sla_settings.WAITING_UNITS:
        raise Problem("Waiting time: choose how the column is written.")
    if basis not in sla_settings.WAITING_BASES:
        raise Problem("Waiting time: choose what the column counts.")
    if not isinstance(old, dict):
        data["waiting_time"] = old = {}
    old.update(take_off=on, column=column, unit=unit, measured_in=basis)


def branding_data(values: dict, old: dict | None, client: str) -> dict:
    data = copy.deepcopy(old) if old else {}
    data["client"] = client
    for key in TEXTS:
        if values[key]:
            data[key] = values[key]
        else:
            data.pop(key, None)
    if values["template"] != "standard" or "template" in data or not old:
        data["template"] = values["template"]
    return data


# ---------------------------------------------------------------------------------------------------------------
# Saving

def _picture_ending(content: bytes) -> str | None:
    if content.startswith(branding._PNG):
        return ".png"
    return ".jpg" if content.startswith(branding._JPEG) else None


def _add_logo(folder: Path, key: str, content: bytes) -> str:
    """Write an uploaded logo under a name made here (never the browser's); never over another logo."""
    ending = _picture_ending(content)
    (folder / "logos").mkdir(exist_ok=True)
    n = 1
    while True:
        rel = f"logos/{key}{'' if n == 1 else f'-{n}'}{ending}"
        try:
            with open(folder / rel, "xb") as f:
                f.write(content)
            return rel
        except FileExistsError:
            n += 1


def save(store: Path, kind: str, client: str, values: dict, uploads: dict[str, bytes] | None = None,
         remove: tuple[str, ...] = ()) -> bool:
    """Remember the form's values as this client's file. False: nothing differs, so nothing was written.
    uploads: {"logo" or "provider_logo": picture}. remove: logos the person ticked to take away."""
    uploads = uploads or {}
    old, comments = load(store, kind, client)
    data = (sla_data if kind == "sla" else branding_data)(values, old, client)
    if kind == "branding":
        for key, label in LOGOS:
            if key in uploads and key in remove:
                raise Problem(f"{label}: choose a new picture or tick \"Remove it\", not both.")
            if key in uploads and not _picture_ending(uploads[key]):
                raise Problem(f"{label}: the file chosen is not a PNG or JPEG picture.")
            if key in remove:
                data.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="servicebrief_settings_") as tmp:
        folder = Path(tmp)
        main = folder / remember.MAIN[kind]
        if kind == "branding":
            base = remember.path_of(store, kind, client).parent.resolve()
            for key, _ in LOGOS:  # the logos that stay; a missing one is left for the reader to report
                if key in uploads or not isinstance(data.get(key), str):
                    continue
                src = (base / data[key].strip()).resolve()
                if src.is_relative_to(base) and src.is_file():
                    to = folder / src.relative_to(base)
                    to.parent.mkdir(parents=True, exist_ok=True)
                    to.write_bytes(src.read_bytes())
            for key, _ in LOGOS:
                if key in uploads:
                    data[key] = _add_logo(folder, key, uploads[key])
        if old is not None and data == old and not uploads:
            try:
                remember.check(kind, remember.path_of(store, kind, client), client)
                return False
            except remember.Broken:
                pass  # written again below, where the check says what is wrong
        main.write_bytes(((comments or HEADERS[kind]) + toml_text(data)).encode("utf-8"))
        try:
            remember.save(store, kind, main, client)  # the strict reader first; nothing changes if it stops
        except remember.Broken as e:
            raise Problem(str(e).removeprefix(f"{main.name}: ")) from None
    return True
