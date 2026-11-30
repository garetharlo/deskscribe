"""SLA settings per client (Step 8): a small hand-written file kept from month to month.

It says, for one client: how fast each priority must be answered and resolved, whether that clock runs only in
business hours or around the clock, the business hours, the public holidays, and the target share of tickets that
must meet each SLA (used by the risk rules and the SLA charts). Start one with

    python -m servicebrief.sla_settings --client "Brisenwerk Industrie AG" --out sla_brisenwerk.toml

and edit it. The format is TOML (plain text, see the template below). The reader stops with a clear message on
anything it cannot use safely instead of guessing: a missing or unknown key (a typo must never be ignored), a client
that does not match the report, a target written as 95 instead of 0.95, a holiday listed under the wrong year.

When the ticket export has no "SLA met" column for a client (the column is blank on every ticket), the figure engine
works the flags out from the ticket times and these settings, two independent ways (figures.py). When the export does
have the flags, the tool's own flags are used and the time targets here only document the contract.

Waiting time ([waiting_time], off unless chosen): when the export has, for each ticket, the TOTAL time it waited (for
the customer, on hold) in a column you name, that total can be taken off the resolution time. Nothing is derived from
statuses or update counts, no column name is assumed, and the unit is declared, never detected. A total cannot be placed
inside or outside business hours, so it is only taken off priorities whose clock matches what the column counts.

Known limits: without that column, time a ticket spent on hold or waiting for the customer is not taken off; response
times never have it taken off; where a ticket tool pauses its SLA clock, its own flags are more exact than the
worked-out ones, and they are used as they are. DeskScribe cannot check that the export counts waiting time the way the
settings say. Ticket times are local wall-clock times, so an around-the-clock time over a summer-time change is one hour off (the same in
both paths, and the same as every other elapsed time in the engine).
"""
from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path

PRIORITIES = ("P1", "P2", "P3", "P4")
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
CLOCKS = {"business": "business hours", "24x7": "around the clock"}

_TOP_KEYS = {"client", "business_hours", "overall", "priority", "holidays"}
_HOURS_KEYS = {"days", "start", "end"}
_OVERALL_KEYS = {"resolution_target", "response_target"}
_PRIORITY_KEYS = {"respond_within_hours", "resolve_within_hours", "clock", "resolution_target", "response_target"}
WAITING_KEYS = {"take_off", "column", "unit", "measured_in"}
WAITING_UNITS = ("seconds", "minutes", "hours", "h:mm", "h:mm:ss")
WAITING_BASES = ("calendar", "business")  # what the export's waiting total counts


class SettingsError(ValueError):
    """The SLA settings file cannot be used safely."""


@dataclass(frozen=True)
class PriorityRule:
    response_seconds: int
    resolution_seconds: int
    clock: str                       # "business" or "24x7"
    response_target: float | None    # share that must meet the response SLA, or None (not checked)
    resolution_target: float | None


@dataclass(frozen=True)
class WaitingRule:
    column: str                      # the export's own column name, exactly as in its header
    unit: str                        # one of WAITING_UNITS
    measured_in: str                 # "calendar" or "business"


@dataclass(frozen=True)
class SlaSettings:
    client: str
    workdays: tuple[int, ...]        # 0 = Monday ... 6 = Sunday
    day_start: int                   # seconds after midnight
    day_end: int                     # seconds after midnight (86400 = 24:00)
    holidays: frozenset[date]
    holiday_years: frozenset[int]    # years for which the holiday list is given (an empty list counts as given)
    priorities: dict[str, PriorityRule]
    resolution_target: float | None  # overall targets (summary and the SLA trend chart)
    response_target: float | None
    waiting: WaitingRule | None = None  # take the export's waiting total off resolution times, or not (None)

    def uses_business_clock(self) -> bool:
        return any(r.clock == "business" for r in self.priorities.values())

    def hours_in_words(self, lang: str = "en") -> str:
        """'Mon-Fri 08:00-18:00' (or 'Mon, Wed, Fri 08:00-18:00'); German 'Mo-Fr 08:00-18:00', Spanish 'lun-vie 08:00-18:00'."""
        from servicebrief.wording import DAYS, check_language
        names = DAYS[check_language(lang)]
        days = list(self.workdays)
        if len(days) > 2 and days == list(range(days[0], days[-1] + 1)):
            span = f"{names[days[0]]}-{names[days[-1]]}"
        else:
            span = ", ".join(names[d] for d in days)
        return f"{span} {_clock_text(self.day_start)}-{_clock_text(self.day_end)}"

    def missing_holiday_years(self, first_year: int, last_year: int) -> list[int]:
        return [y for y in range(first_year, last_year + 1) if y not in self.holiday_years]


def _clock_text(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}"


# ----------------------------------------------------------------------------------------------------------------
# Reading

def _unknown(table: dict, allowed: set[str], where: str, optional: set[str] = frozenset()) -> None:
    extra = sorted(set(table) - allowed - optional)
    if extra:
        raise SettingsError(f"{where}: unknown setting(s) {', '.join(extra)} (allowed: "
                            f"{', '.join(sorted(allowed | optional))})")
    missing = sorted(allowed - set(table))
    if missing:
        raise SettingsError(f"{where}: missing setting(s) {', '.join(missing)}")


def _time_of_day(value, where: str, allow_24: bool) -> int:
    if isinstance(value, time):
        if value.second or value.microsecond:
            raise SettingsError(f"{where}: write the time as HH:MM, without seconds")
        return value.hour * 3600 + value.minute * 60
    if isinstance(value, str):
        m = re.fullmatch(r"(\d{2}):(\d{2})", value.strip())
        if m:
            h, mi = int(m.group(1)), int(m.group(2))
            if (h < 24 and mi < 60) or (allow_24 and h == 24 and mi == 0):
                return h * 3600 + mi * 60
    raise SettingsError(f"{where}: {value!r} is not a time of day written as HH:MM, for example \"08:00\"")


def _target(value, where: str) -> float | None:
    """A share 0 < t <= 1, or "none" (not checked)."""
    if isinstance(value, str) and value.strip().lower() == "none":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingsError(f"{where}: {value!r} is not a share; write 0.95 for 95%, or \"none\"")
    if not 0 < value <= 1:
        raise SettingsError(f"{where}: {value!r} is not between 0 and 1; write 0.95 for 95%, or \"none\"")
    if abs(value * 1000 - round(value * 1000)) > 1e-6:
        raise SettingsError(f"{where}: {value!r} has more than one decimal as a percentage; write for example 0.955 "
                            "for 95.5%")
    return float(value)


def _hours(value, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise SettingsError(f"{where}: {value!r} is not a number of hours above 0 (for example 4, or 0.5 for 30 min)")
    seconds = round(value * 3600)
    if seconds < 1:
        raise SettingsError(f"{where}: {value!r} hours is under one second")
    return seconds


def _waiting(data: dict) -> WaitingRule | None:
    if "waiting_time" not in data:
        return None
    w = data["waiting_time"]
    if not isinstance(w, dict):
        raise SettingsError("[waiting_time] must be a section")
    _unknown(w, WAITING_KEYS, "[waiting_time]")
    if not isinstance(w["take_off"], bool):
        raise SettingsError(f"[waiting_time] take_off: {w['take_off']!r} must be true or false (without quotes)")
    if not isinstance(w["column"], str) or not w["column"].strip():
        raise SettingsError("[waiting_time] column: write the export's column name, exactly as in its first line")
    if w["unit"] not in WAITING_UNITS:
        raise SettingsError(f"[waiting_time] unit: {w['unit']!r} must be one of {', '.join(WAITING_UNITS)}")
    if w["measured_in"] not in WAITING_BASES:
        raise SettingsError(f"[waiting_time] measured_in: {w['measured_in']!r} must be \"calendar\" or \"business\"")
    return WaitingRule(w["column"].strip(), w["unit"], w["measured_in"]) if w["take_off"] else None


def parse_settings(data: dict, client: str) -> SlaSettings:
    _unknown(data, _TOP_KEYS, "settings", optional={"waiting_time"})
    if not isinstance(data["client"], str) or data["client"].strip() != client.strip():
        raise SettingsError(f"the settings are for client {data['client']!r}, not {client!r}: "
                            "is this another client's file?")

    bh = data["business_hours"]
    if not isinstance(bh, dict):
        raise SettingsError("[business_hours] must be a section")
    _unknown(bh, _HOURS_KEYS, "[business_hours]")
    if not isinstance(bh["days"], list) or not bh["days"]:
        raise SettingsError("[business_hours] days: list the working days, for example [\"Mon\", \"Tue\", ...]")
    workdays = []
    for d in bh["days"]:
        if not isinstance(d, str) or d.strip().title() not in DAY_NAMES:
            raise SettingsError(f"[business_hours] days: {d!r} is not one of {', '.join(DAY_NAMES)}")
        idx = DAY_NAMES.index(d.strip().title())
        if idx in workdays:
            raise SettingsError(f"[business_hours] days: {d!r} is listed twice")
        workdays.append(idx)
    start = _time_of_day(bh["start"], "[business_hours] start", allow_24=False)
    end = _time_of_day(bh["end"], "[business_hours] end", allow_24=True)
    if end <= start:
        raise SettingsError("[business_hours] end must be after start on the same day "
                            "(for a desk that works around the clock, use clock = \"24x7\" for that priority)")

    ov = data["overall"]
    if not isinstance(ov, dict):
        raise SettingsError("[overall] must be a section")
    _unknown(ov, _OVERALL_KEYS, "[overall]")

    pr = data["priority"]
    if not isinstance(pr, dict):
        raise SettingsError("the priorities must be sections [priority.P1] ... [priority.P4]")
    _unknown(pr, set(PRIORITIES), "priorities")
    rules = {}
    for p in PRIORITIES:
        t = pr[p]
        where = f"[priority.{p}]"
        if not isinstance(t, dict):
            raise SettingsError(f"{where} must be a section")
        _unknown(t, _PRIORITY_KEYS, where)
        if t["clock"] not in CLOCKS:
            raise SettingsError(f"{where} clock: {t['clock']!r} must be \"business\" or \"24x7\"")
        rules[p] = PriorityRule(
            response_seconds=_hours(t["respond_within_hours"], f"{where} respond_within_hours"),
            resolution_seconds=_hours(t["resolve_within_hours"], f"{where} resolve_within_hours"),
            clock=t["clock"],
            response_target=_target(t["response_target"], f"{where} response_target"),
            resolution_target=_target(t["resolution_target"], f"{where} resolution_target"),
        )

    hol = data["holidays"]
    if not isinstance(hol, dict):
        raise SettingsError("[holidays] must be a section with one line per year, for example 2026 = [2026-01-01]")
    holidays: set[date] = set()
    years: set[int] = set()
    for key, days in hol.items():
        if not re.fullmatch(r"\d{4}", str(key)):
            raise SettingsError(f"[holidays] {key!r}: each line must start with a year, for example 2026 = [...]")
        year = int(key)
        if not isinstance(days, list):
            raise SettingsError(f"[holidays] {year}: write the dates as a list, for example [2026-01-01, 2026-12-25]")
        for d in days:
            if isinstance(d, str):
                try:
                    d = date.fromisoformat(d.strip())
                except ValueError:
                    raise SettingsError(f"[holidays] {year}: {d!r} is not a date written as YYYY-MM-DD") from None
            if not isinstance(d, date) or hasattr(d, "hour"):
                raise SettingsError(f"[holidays] {year}: {d!r} is not a date written as YYYY-MM-DD")
            if d.year != year:
                raise SettingsError(f"[holidays] {year}: {d.isoformat()} is not in {year}")
            holidays.add(d)
        years.add(year)

    return SlaSettings(
        client=data["client"].strip(),
        workdays=tuple(sorted(workdays)),
        day_start=start,
        day_end=end,
        holidays=frozenset(holidays),
        holiday_years=frozenset(years),
        priorities=rules,
        resolution_target=_target(ov["resolution_target"], "[overall] resolution_target"),
        response_target=_target(ov["response_target"], "[overall] response_target"),
        waiting=_waiting(data),
    )


def read_settings(path: str | Path, client: str) -> SlaSettings:
    """Read and check one client's SLA settings file. Raises SettingsError (a ValueError) on anything unsafe."""
    path = Path(path)
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise SettingsError(f"{path.name} is not a valid settings file: {e}") from None
    try:
        return parse_settings(data, client)
    except SettingsError as e:
        raise SettingsError(f"{path.name}: {e}") from None


def waiting_rules(paths) -> dict[str, WaitingRule]:
    """{client: waiting-time rule} from SLA settings files, for the export reader (mapped.read). Each file is read
    with the strict reader and speaks for the client it names. Clients with the setting off are not listed."""
    out: dict[str, WaitingRule] = {}
    seen: set[str] = set()
    for path in map(Path, paths):
        try:
            with open(path, "rb") as f:
                client = tomllib.load(f).get("client")
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            raise SettingsError(f"{path.name} is not a valid settings file: {e}") from None
        if not isinstance(client, str) or not client.strip():
            raise SettingsError(f'{path.name} has no client = "..." line')
        settings = read_settings(path, client)
        name = " ".join(client.split())
        if name in seen:
            raise SettingsError(f"two SLA settings files are for {name!r}: give one per client")
        seen.add(name)
        if settings.waiting is not None:
            out[name] = settings.waiting
    return out


# ----------------------------------------------------------------------------------------------------------------
# Template

TEMPLATE = '''# SLA settings for one client, kept from month to month (DeskScribe).
# Change the numbers to match the contract. Lines starting with # are comments.
client = "{client}"

[business_hours]
days = ["Mon", "Tue", "Wed", "Thu", "Fri"]
start = "08:00"
end = "18:00"

# Target share of tickets that must meet the SLA, for the summary and the trend chart: 0.90 = 90%, or "none".
[overall]
resolution_target = 0.90
response_target = 0.90

# Per priority: how fast to respond and resolve (hours; 0.25 = 15 minutes), whether that clock runs in
# business hours only ("business") or around the clock ("24x7"), and the target share for each ("none" = not checked).
[priority.P1]
respond_within_hours = 0.25
resolve_within_hours = 4
clock = "24x7"
response_target = 0.95
resolution_target = 0.95

[priority.P2]
respond_within_hours = 0.5
resolve_within_hours = 8
clock = "business"
response_target = 0.90
resolution_target = 0.90

[priority.P3]
respond_within_hours = 4
resolve_within_hours = 24
clock = "business"
response_target = 0.90
resolution_target = 0.85

[priority.P4]
respond_within_hours = 8
resolve_within_hours = 40
clock = "business"
response_target = "none"
resolution_target = "none"

# Waiting time (off unless chosen). Only if your export has, for each ticket, the TOTAL time it waited for the customer
# or was on hold. To switch it on, remove the # in front of the five lines below and fill them in.
#   column      the column's name, exactly as in the export's first line
#   unit        how it is written: "seconds", "minutes", "hours", "h:mm" or "h:mm:ss"
#   measured_in what it counts: "calendar" (all hours) or "business" (only the business hours and holidays here)
# It is taken off resolution times only (never response times), and only for priorities whose clock matches.
# [waiting_time]
# take_off = true
# column = "On hold minutes"
# unit = "minutes"
# measured_in = "calendar"

# Public holidays: one line per year. Business-hours clocks stop on these days. A year that is not listed stops
# the run (so a missing list is never read as "no holidays"); write 2027 = [] for a year with none.
[holidays]
{holiday_lines}
'''


def template(client: str, holiday_lines: str = "2026 = []") -> str:
    if '"' in client or "\\" in client or "\n" in client:
        raise SettingsError("the client name cannot contain quotes, backslashes or line breaks")
    return TEMPLATE.format(client=client, holiday_lines=holiday_lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m servicebrief.sla_settings",
                                 description="Write a starting SLA settings file for one client (never overwrites).")
    ap.add_argument("--client", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    try:
        text = template(a.client)
        with open(out, "x", encoding="utf-8") as f:
            f.write(text)
        read_settings(out, a.client)  # the template itself must pass the reader
    except FileExistsError:
        sys.exit(f"Stopped: {out} already exists (it is never overwritten)")
    except (SettingsError, OSError) as e:
        sys.exit(f"Stopped: {e}")
    print(out)


if __name__ == "__main__":
    main()
