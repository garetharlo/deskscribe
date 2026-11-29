"""Month history (Step 9): each month's finished figures per client, kept on this machine between runs.

A customer usually exports one month at a time. The report saves the month it has just built here, so next
month's report can show the earlier months (trends, year view) from what was really reported, even when the new
export only covers one month. A store can also be filled once from a longer export:

    python -m servicebrief.history fill --tickets T --client C --until 2026-11 --history DIR [--hours H]
                                         [--sla-settings S] [--from 2025-12]
    python -m servicebrief.history show --client C --history DIR

One JSON file per client in the history folder (`<slug>.json`): team totals and counts only, the same figures the
report prints (no ticket rows, no descriptions, no names). Rules:
  - A stored month is never changed quietly. Saving a month that is already stored with different figures stops
    with the differences listed (HistoryConflict); `replace=True` (`--replace-month`) is needed to overwrite it.
    Saving the same figures again changes nothing.
  - The file names its client; a file for another client, or a month stored under the wrong key, stops the read.
  - `breaks()` lists what does not add up across months: a gap (a month missing between two stored months) and
    open tickets at one month's end that differ from the next month's start. Reports show these; nothing is hidden.
  - `year_totals()` works out the year view totals two independent ways (from the headline figures, and from the
    figures by priority) and stops on any difference (figures.FigureMismatch).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path

from servicebrief import figures, hours_figures, leakcheck
from servicebrief.figures import PRIORITIES, FigureMismatch, month_bounds, previous_month

FORMAT = 1
YEAR_MONTHS = 12
# What every stored month must have: the report, breaks() and year_totals() read these.
REQUIRED = ("month", "client", "opened", "resolved", "cancelled", "backlog_start", "backlog_end", "backlog_change",
            "backlog_ageing", "opened_by_priority", "resolved_by_priority", "sla_resolution", "sla_response",
            "sla_resolution_by_priority", "sla_response_by_priority", "resolution_hours", "first_response_hours",
            "fcr", "reopened", "reassigned", "sla_source")


NOT_STORED = ("category_effort",)  # Step 14: where the hours go, shown for the report's own month only


class HistoryError(ValueError):
    """The history file cannot be used safely."""


class HistoryConflict(HistoryError):
    """A month is already stored with different figures."""


def slug(client: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", client.lower()).strip("-")
    if not s:
        raise HistoryError(f"cannot make a file name from the client name {client!r}")
    return s


def path_for(folder: str | Path, client: str) -> Path:
    return Path(folder) / f"{slug(client)}.json"


def _check_month(month: str) -> None:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(month)):
        raise HistoryError(f"month must be YYYY-MM (got {month!r})")


def load(folder: str | Path, client: str) -> dict[str, dict]:
    """{month: {"figures": ..., "hours": ... or None}} in month order; {} when nothing is stored yet."""
    p = path_for(folder, client)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise HistoryError(f"{p.name} is not a readable history file: {e}") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("months"), dict):
        raise HistoryError(f"{p.name} is not a history file of format {FORMAT}")
    if data.get("client") != client:
        raise HistoryError(f"{p.name} holds the history of {data.get('client')!r}, not {client!r}")
    for month, entry in data["months"].items():
        _check_month(month)
        f = entry.get("figures") if isinstance(entry, dict) else None
        if not isinstance(f, dict) or f.get("month") != month or f.get("client") != client:
            raise HistoryError(f"{p.name}: the entry stored under {month} is not {client}'s figures for {month}")
        missing = [k for k in REQUIRED if k not in f]
        if missing or "hours" not in entry:
            raise HistoryError(f"{p.name}: the entry for {month} is damaged or was edited by hand (missing "
                               f"{', '.join(missing) or 'hours'}); restore it from a backup or store the month again "
                               "with --replace-month")
    return dict(sorted(data["months"].items()))


def _texts(value, where: str, out: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Every word stored as text (keys and string values), for the leak check."""
    if isinstance(value, dict):
        for k, v in value.items():
            out.append((f"{where} (name)", str(k)))
            _texts(v, f"{where}.{k}", out)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _texts(v, f"{where}[{i}]", out)
    elif isinstance(value, str):
        out.append((where, value))
    return out


def _differences(old: dict, new: dict) -> list[str]:
    problems: list[str] = []
    figures._compare(old, new, "", problems)
    return [p.replace(": A=", ": stored ").replace(" B=", ", now ").replace("only in path A", "only in the stored month")
            .replace("only in path B", "only in this run").lstrip(".") for p in problems]


def save_month(folder: str | Path, client: str, figs: dict, hours: dict | None = None,
               replace: bool = False, dry_run: bool = False, names=(), allow=()) -> str:
    """Store one month. Returns "saved", "unchanged" or "replaced". Raises HistoryConflict when the month is stored
    with different figures and replace is False. dry_run: only check (nothing is written).
    Every word in the entry (categories, channels, team names ...) passes the leak check first (names: the names
    list, allow: confirmed company/team words); on a hit nothing is written and leakcheck.LeakFound is raised."""
    month = figs.get("month")
    _check_month(month)
    if figs.get("client") != client:
        raise HistoryError(f"these figures are for {figs.get('client')!r}, not {client!r}")
    # Figures used only for the month itself (not the trends) are not stored, so months stored before they existed
    # still match a rerun.
    figs = {k: v for k, v in figs.items() if k not in NOT_STORED}
    entry = json.loads(json.dumps({"figures": figs, "hours": hours}))  # exactly what will be read back
    hits = leakcheck.find_leaks(_texts(entry, f"history {month}", []), set(names), list(allow))
    if hits:
        raise leakcheck.LeakFound(f"{client} {month} NOT stored in the history: {len(hits)} leak check hit(s):\n"
                                  + "\n".join(hits[:20]))
    months = load(folder, client)
    outcome = "saved"
    if month in months:
        diffs = _differences(months[month], entry)
        if not diffs:
            return "unchanged"
        if not replace:
            raise HistoryConflict(
                f"{client} {month} is already in the history with different figures ({len(diffs)} difference(s)):\n"
                + "\n".join(diffs[:15]) + (f"\n... and {len(diffs) - 15} more" if len(diffs) > 15 else "")
                + "\nThe stored figures are what was reported then. To overwrite them, run again with --replace-month.")
        outcome = "replaced"
    if dry_run:
        return outcome
    months[month] = entry
    p = path_for(folder, client)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"format": FORMAT, "client": client, "months": dict(sorted(months.items()))},
                              indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)
    return outcome


def fill(folder, tickets_csv, client: str, until: str, sla=None, hours_csv=None, first: str | None = None,
         replace: bool = False, names=(), allow=()) -> dict[str, str]:
    """Store every month from `first` (default: the client's first month with a ticket opened) to `until` (the last
    complete month in the export: the caller says which, the tool cannot know when the export was taken).
    Every month is checked (conflicts, leak check) before any is written: either all are stored or none."""
    _check_month(until)
    df, rows = figures.load(tickets_csv)
    opened = [r["opened_at"][:7] for r in rows if r["client"] == client and r["status"] != "cancelled"]
    if not opened:
        raise HistoryError(f"client {client!r} is not in the ticket file (or has no tickets)")
    start = first or min(opened)
    _check_month(start)
    if start > until:
        raise HistoryError(f"--from {start} is after --until {until}")
    hdf = hrows = None
    if hours_csv:
        hdf, hrows = hours_figures.load(hours_csv)
    todo = []
    month = start
    while month <= until:
        figs = figures.month_figures(df, rows, client, month, sla=sla)
        hours = hours_figures.hours_month(hdf, hrows, client, month) if hours_csv else None
        save_month(folder, client, figs, hours, replace=replace, dry_run=True, names=names, allow=allow)
        todo.append((month, figs, hours))
        month = month_bounds(month)[1].strftime("%Y-%m")
    return {m: save_month(folder, client, f, h, replace=replace, names=names, allow=allow) for m, f, h in todo}


# ----------------------------------------------------------------------------------------------------------------
# What does not add up across months

def breaks(months: dict[str, dict], lang: str = "en") -> list[str]:
    """Plain-language notes on gaps and on open tickets that do not carry over from one month to the next.
    `months`: {month: figures} or {month: {"figures": ...}}, any order. lang: the report's language."""
    from servicebrief.wording import num, tr
    figs = {m: (e["figures"] if "figures" in e else e) for m, e in months.items()}
    notes: list[str] = []
    ordered = sorted(figs)
    for before, after in zip(ordered, ordered[1:]):
        expected = month_bounds(before)[1].strftime("%Y-%m")
        if after != expected:
            missing = []
            m = expected
            while m < after:
                missing.append(m)
                m = month_bounds(m)[1].strftime("%Y-%m")
            notes.append(tr("No figures for {months} (between {before} and {after}).", lang).format(
                months=", ".join(missing), before=before, after=after))
            continue
        end, start = figs[before]["backlog_end"], figs[after]["backlog_start"]
        if end != start:
            notes.append(tr("Open tickets at the end of {before} were {end} in that month's figures, but {start} at "
                            "the start of {after} (the exports differ: tickets changed or missing between them).", lang)
                         .format(before=before, after=after, end=num(f"{end:,}", lang), start=num(f"{start:,}", lang)))
    return notes


# ----------------------------------------------------------------------------------------------------------------
# Year view totals, two independent ways

def year_months(month: str, available: list[str]) -> list[str]:
    """The 12 months ending at `month`, from the first available month on (earlier months are left out)."""
    if not available:
        return [month]
    first = min(available)
    out = [month]
    while len(out) < YEAR_MONTHS and previous_month(out[0]) >= first:
        out.insert(0, previous_month(out[0]))
    return out


def _add_rate(total: dict, rate: dict) -> None:
    for k in ("num", "den", "blank"):
        total[k] += rate[k]


def year_totals(series: dict[str, dict | None], hours: dict[str, dict | None] | None = None) -> dict:
    """Totals over the months that have figures (a month without figures is left out and counted, never read as 0).
    series: {month: figures or None}. Path A adds the headline figures; path B adds the figures by priority.
    hours (optional): {month: hours figures or None}. Booked hours are added over the months where they are known
    (a month without figures, or without booked hours, is left out): path A a plain sum of the month totals, path B
    math.fsum over the teams. Adds "booked_hours" (None when no month is known) and "booked_months"."""
    have = {m: f for m, f in series.items() if f is not None}
    a = {"months_with_figures": len(have), "months_without": sorted(m for m, f in series.items() if f is None),
         "opened": 0, "resolved": 0,
         "sla_resolution": {"num": 0, "den": 0, "blank": 0}, "sla_response": {"num": 0, "den": 0, "blank": 0}}
    for f in have.values():
        a["opened"] += f["opened"]
        a["resolved"] += f["resolved"]
        _add_rate(a["sla_resolution"], f["sla_resolution"])
        _add_rate(a["sla_response"], f["sla_response"])
    b = {"months_with_figures": sum(1 for f in series.values() if f is not None),
         "months_without": sorted(m for m in series if series[m] is None),
         "opened": sum(f["opened_by_priority"][p] for f in have.values() for p in PRIORITIES),
         "resolved": sum(f["resolved_by_priority"][p] for f in have.values() for p in PRIORITIES)}
    for key in ("sla_resolution", "sla_response"):
        b[key] = {k: sum(f[f"{key}_by_priority"][p][k] for f in have.values() for p in PRIORITIES)
                  for k in ("num", "den", "blank")}
    problems: list[str] = []
    figures._compare(a, b, "year", problems)
    if problems:
        raise FigureMismatch("year view totals do not add up two ways:\n" + "\n".join(problems[:20]))
    if hours is not None:
        known = {m: h for m, h in hours.items()
                 if series.get(m) is not None and h and h.get("booked_hours") is not None}
        total_a = sum(h["booked_hours"] for h in known.values()) if known else None
        total_b = math.fsum(t["booked_hours"] for h in known.values() for t in h["by_team"].values()) if known else None
        if (total_a is None) != (total_b is None) or (known and not math.isclose(total_a, total_b, abs_tol=1e-6)):
            raise FigureMismatch(
                f"year view booked hours do not add up two ways: months {total_a} against teams {total_b}")
        a["booked_hours"] = total_a
        a["booked_months"] = len(known)
    return a


# ----------------------------------------------------------------------------------------------------------------

def main(argv=None) -> None:
    from servicebrief import sla_settings as sla_mod
    ap = argparse.ArgumentParser(prog="python -m servicebrief.history")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fill", help="store every complete month of a longer export")
    f.add_argument("--tickets", required=True)
    f.add_argument("--client", required=True)
    f.add_argument("--until", required=True, help="last complete month in the export, YYYY-MM")
    f.add_argument("--from", dest="first", help="first month to store (default: the client's first month)")
    f.add_argument("--history", required=True, help="history folder")
    f.add_argument("--hours")
    f.add_argument("--sla-settings")
    f.add_argument("--replace-month", action="store_true", help="overwrite months stored with other figures")
    f.add_argument("--names", help="names list file for the leak check (one name or e-mail per line)")
    f.add_argument("--allow", action="append", default=[], help="a confirmed company or team word")
    s = sub.add_parser("show", help="list the stored months and anything that does not add up")
    s.add_argument("--client", required=True)
    s.add_argument("--history", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "fill":
            sla = sla_mod.read_settings(a.sla_settings, a.client) if a.sla_settings else None
            names = leakcheck.read_names(a.names) if a.names else set()
            for month, outcome in fill(a.history, a.tickets, a.client, a.until, sla=sla, hours_csv=a.hours,
                                       first=a.first, replace=a.replace_month, names=names,
                                       allow=a.allow).items():
                print(f"{month}: {outcome}")
        months = load(a.history, a.client)
        print(f"{a.client}: {len(months)} month(s) stored" + (f", {min(months)} to {max(months)}" if months else ""))
        for note in breaks(months):
            print("  " + note)
    except (ValueError, OSError, figures.InvalidTickets, FigureMismatch, leakcheck.LeakFound) as e:
        sys.exit(f"Stopped: {e}")


if __name__ == "__main__":
    main()
