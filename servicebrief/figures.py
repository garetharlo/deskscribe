"""The figure engine: every number in a report comes from here (rules in docs/figure-definitions.md).

Each figure is calculated twice, by two independent paths that share no code:
  - path A: pandas over a DataFrame,
  - path B: a plain Python loop over the CSV rows.
`period_figures()` runs both and raises FigureMismatch if any number differs. It never returns a figure it could not
confirm. Cancelled tickets are left out of everything except the `cancelled` count.

Figures are plain dicts of numbers (no rounding here; rounding happens only when a report shows them):
  count  -> int
  rate   -> {"num": int, "den": int, "blank": int}          (blank = tickets left out because the value was unknown)
  hours  -> {"n": int, "median": float|None, "mean": float|None, "blank": int}
Helpers `rate_value()`, `is_small()` and `describe_rate()` turn them into what a report shows.
"""
from __future__ import annotations

import csv
import io
import math
import statistics
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from servicebrief.sla_settings import SlaSettings
from servicebrief.ticket_format import DATETIME_FORMAT, check_file, read_text

SMALL_SAMPLE = 10
PRIORITIES = ("P1", "P2", "P3", "P4")
AGEING_BUCKETS = (("under 1 day", 0, 1), ("1-3 days", 1, 3), ("3-7 days", 3, 7), ("7-30 days", 7, 30),
                  ("over 30 days", 30, None))
QUICK_HOURS = 1.0
LONG_HOURS = 72.0
FLOAT_TOLERANCE = 1e-6


class FigureMismatch(Exception):
    """Path A and path B disagree: the run must stop."""


class InvalidTickets(Exception):
    """The ticket file does not follow the common format."""


class WaitingNotRead(ValueError):
    """The SLA settings take waiting time off, but the common ticket file was made without it."""


WAITING_NOT_READ = ("the SLA settings take waiting time off, but this ticket file has no waiting_seconds column: read "
                    "the export again with the SLA settings (on the page, or python -m servicebrief.columns "
                    "--sla-settings)")


class MissingHolidays(ValueError):
    """A business-hours SLA must be worked out over a year the settings list no public holidays for."""


def _holiday_stop(sla: SlaSettings, first_year: int, last_year: int) -> None:
    missing = sla.missing_holiday_years(first_year, last_year)
    if missing:
        raise MissingHolidays(f"the SLA settings list no public holidays for {', '.join(map(str, missing))}: add "
                              f"them under [holidays] (write {missing[0]} = [] for a year with none)")


# ----------------------------------------------------------------------------------------------------------------
# Periods

def month_bounds(month: str) -> tuple[datetime, datetime]:
    """'2026-03' -> (2026-03-01 00:00:00, 2026-04-01 00:00:00). The end is exclusive."""
    start = datetime.strptime(month + "-01", "%Y-%m-%d")
    end = datetime(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return start, end


def previous_month(month: str) -> str:
    start, _ = month_bounds(month)
    prev = start - timedelta(days=1)
    return prev.strftime("%Y-%m")


# ----------------------------------------------------------------------------------------------------------------
# Loading

def load(path: str | Path) -> tuple[pd.DataFrame, list[dict[str, str]]]:
    """Check the file strictly, then load it twice: as a DataFrame (path A) and as raw rows (path B)."""
    problems = check_file(path)
    if problems:
        shown = "\n".join(problems[:20])
        raise InvalidTickets(f"{len(problems)} problem(s) in {path}:\n{shown}")
    text, _ = read_text(path)  # CSV, or .xlsx turned into the same text in memory
    df = pd.read_csv(io.StringIO(text, newline=""), dtype=str, keep_default_na=False)
    for col in ("opened_at", "first_response_at", "resolved_at", "closed_at"):
        df[col] = pd.to_datetime(df[col].replace("", None), format=DATETIME_FORMAT)
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    return df, rows


# ----------------------------------------------------------------------------------------------------------------
# Path A: pandas

def _rate_a(flags: pd.Series) -> dict:
    """flags: strings 'true'/'false'/'' -> rate."""
    known = flags[flags != ""]
    return {"num": int((known == "true").sum()), "den": int(len(known)), "blank": int((flags == "").sum())}


def _hours_a(hours: pd.Series, blank: int = 0) -> dict:
    if len(hours) == 0:
        return {"n": 0, "median": None, "mean": None, "blank": blank}
    return {"n": int(len(hours)), "median": float(hours.median()), "mean": float(hours.mean()), "blank": blank}


def _count_rate_a(counts: pd.Series) -> dict:
    """counts: strings of whole numbers or '' -> rate of 'one or more'."""
    known = counts[counts != ""]
    return {"num": int((known.astype(int) >= 1).sum()), "den": int(len(known)), "blank": int((counts == "").sum())}


def _seconds_a(ts: pd.Series) -> np.ndarray:
    return ts.to_numpy(dtype="datetime64[s]").astype(np.int64)


def _business_seconds_a(t0: np.ndarray, t1: np.ndarray, sla: SlaSettings) -> np.ndarray:
    """Business seconds between t0 and t1 (whole seconds since 1970, local time), vectorised with numpy's
    business-day calendar: part of the first day + whole business days between + part of the last day."""
    weekmask = [1 if i in sla.workdays else 0 for i in range(7)]
    hol = np.array(sorted(sla.holidays), dtype="datetime64[D]")
    day0, day1 = t0 // 86400, t1 // 86400
    d0, d1 = day0.astype("datetime64[D]"), day1.astype("datetime64[D]")
    bus0 = np.is_busday(d0, weekmask=weekmask, holidays=hol)
    bus1 = np.is_busday(d1, weekmask=weekmask, holidays=hol)
    open0, close0 = day0 * 86400 + sla.day_start, day0 * 86400 + sla.day_end
    open1, close1 = day1 * 86400 + sla.day_start, day1 * 86400 + sla.day_end
    same_day = np.clip(np.minimum(t1, close0) - np.maximum(t0, open0), 0, None)
    first = np.clip(close0 - np.maximum(t0, open0), 0, None)
    last = np.clip(np.minimum(t1, close1) - open1, 0, None)
    one = np.timedelta64(1, "D")
    between = np.where(day1 - day0 >= 2,
                       np.busday_count(d0 + one, np.maximum(d1, d0 + one), weekmask=weekmask, holidays=hol), 0)
    multi = np.where(bus0, first, 0) + np.where(bus1, last, 0) + between * (sla.day_end - sla.day_start)
    return np.where(day0 == day1, np.where(bus0, same_day, 0), multi)


def _sla_source_a(live: pd.DataFrame, column: str, sla: SlaSettings | None) -> str:
    if (live[column] != "").any():
        return "tool"
    return "none" if sla is None else "calculated"


def _calculated_flags_a(frame: pd.DataFrame, done_col: str, kind: str, sla: SlaSettings,
                        counts: dict | None = None) -> pd.Series:
    """'true'/'false' from the times and settings; '' where the done time is blank.
    counts (resolution only, waiting time on): the waiting total is taken off where it applies, and each ticket is
    counted into used / no_value / not_usable / other_clock."""
    flags = pd.Series("", index=frame.index, dtype=object)
    has = frame[done_col].notna()
    if not has.any():
        return flags
    f = frame[has]
    t0, t1 = _seconds_a(f["opened_at"]), _seconds_a(f[done_col])
    clock = f["priority"].map({p: r.clock for p, r in sla.priorities.items()}).to_numpy()
    limit = f["priority"].map({p: (r.response_seconds if kind == "response" else r.resolution_seconds)
                               for p, r in sla.priorities.items()}).to_numpy(dtype=np.int64)
    business = clock == "business"
    if business.any():
        _holiday_stop(sla, int(f.loc[business, "opened_at"].dt.year.min()), int(f.loc[business, done_col].dt.year.max()))
    elapsed = np.where(business, _business_seconds_a(t0, t1, sla), t1 - t0)
    if counts is not None:
        raw = f["waiting_seconds"].fillna("")
        blank = (raw == "").to_numpy()
        wait = raw.where(raw != "", "0").astype(np.int64).to_numpy()
        fits = business if sla.waiting.measured_in == "business" else ~business  # the clock matches what it counts
        used = fits & ~blank & (wait <= elapsed)
        counts.update(used=int(used.sum()), no_value=int((fits & blank).sum()),
                      not_usable=int((fits & ~blank & (wait > elapsed)).sum()), other_clock=int((~fits).sum()))
        elapsed = elapsed - np.where(used, wait, 0)
    flags.loc[has] = np.where(elapsed <= limit, "true", "false")
    return flags


def _figures_a(df: pd.DataFrame, client: str, start: datetime, end: datetime, prev_start: datetime | None,
               sla: SlaSettings | None = None) -> dict:
    c = df[df["client"] == client]
    cancelled = c[c["status"] == "cancelled"]
    live = c[c["status"] != "cancelled"]
    opened = live[(live["opened_at"] >= start) & (live["opened_at"] < end)]
    resolved = live[(live["resolved_at"] >= start) & (live["resolved_at"] < end)]
    source = {"resolution": _sla_source_a(live, "sla_resolution_met", sla),
              "response": _sla_source_a(live, "sla_response_met", sla)}
    waiting = None
    if sla is not None and sla.waiting is not None:
        state = {"calculated": "applied", "tool": "tool_flags", "none": "no_source"}[source["resolution"]]
        waiting = {"state": state, "basis": sla.waiting.measured_in, "used": 0, "no_value": 0, "not_usable": 0,
                   "other_clock": 0}
        if state == "applied" and "waiting_seconds" not in df.columns:
            raise WaitingNotRead(WAITING_NOT_READ)
    if "calculated" in source.values():
        resolved = resolved.copy()
        if source["resolution"] == "calculated":
            resolved["sla_resolution_met"] = _calculated_flags_a(
                resolved, "resolved_at", "resolution", sla,
                counts=waiting if waiting and waiting["state"] == "applied" else None)
        if source["response"] == "calculated":
            resolved["sla_response_met"] = _calculated_flags_a(resolved, "first_response_at", "response", sla)

    def backlog_at(moment: datetime) -> pd.DataFrame:
        return live[(live["opened_at"] < moment) & (live["resolved_at"].isna() | (live["resolved_at"] >= moment))]

    backlog = backlog_at(end)
    out: dict = {
        "sla_source": source,
        "opened": int(len(opened)),
        "resolved": int(len(resolved)),
        "cancelled": int(((cancelled["opened_at"] >= start) & (cancelled["opened_at"] < end)).sum()),
        "backlog_end": int(len(backlog)),
    }
    if waiting:
        out["sla_waiting"] = waiting
    if prev_start is not None:
        out["backlog_start"] = int(len(backlog_at(start)))
    age_days = (end - backlog["opened_at"]).dt.total_seconds() / 86400
    out["backlog_ageing"] = {
        name: int(((age_days >= lo) & ((age_days < hi) if hi is not None else True)).sum())
        for name, lo, hi in AGEING_BUCKETS
    }
    for key, frame in (("opened", opened), ("resolved", resolved)):
        out[f"{key}_by_priority"] = {p: int((frame["priority"] == p).sum()) for p in PRIORITIES}
        out[f"{key}_by_type"] = {k: int(v) for k, v in frame["type"].value_counts().sort_index().items()}
        out[f"{key}_by_category"] = {k: int(v) for k, v in
                                     frame["category"].replace("", "uncategorised").value_counts().sort_index().items()}
        out[f"{key}_by_channel"] = {k: int(v) for k, v in
                                    frame["channel"].replace("", "not provided").value_counts().sort_index().items()}

    out["sla_resolution"] = _rate_a(resolved["sla_resolution_met"])
    out["sla_response"] = _rate_a(resolved["sla_response_met"])
    out["sla_resolution_by_priority"] = {p: _rate_a(resolved.loc[resolved["priority"] == p, "sla_resolution_met"])
                                         for p in PRIORITIES}
    out["sla_response_by_priority"] = {p: _rate_a(resolved.loc[resolved["priority"] == p, "sla_response_met"])
                                       for p in PRIORITIES}
    res_hours = (resolved["resolved_at"] - resolved["opened_at"]).dt.total_seconds() / 3600
    out["resolution_hours"] = _hours_a(res_hours)
    has_resp = resolved["first_response_at"].notna()
    resp_hours = (resolved.loc[has_resp, "first_response_at"] - resolved.loc[has_resp, "opened_at"]
                  ).dt.total_seconds() / 3600
    out["first_response_hours"] = _hours_a(resp_hours, blank=int((~has_resp).sum()))
    out["fcr"] = _rate_a(resolved["first_contact_resolution"])
    out["reopened"] = _count_rate_a(resolved["reopen_count"])
    out["reassigned"] = _count_rate_a(resolved["reassignment_count"])

    # Cost of reassignment and quick vs long tickets (resolved in the period)
    known = resolved["reassignment_count"] != ""
    re_flag = resolved.loc[known, "reassignment_count"].astype(int) >= 1
    kh = res_hours[known]
    out["reassignment_cost"] = {
        "reassigned_hours_total": float(kh[re_flag].sum()),
        "not_reassigned_hours_total": float(kh[~re_flag].sum()),
        "reassigned_hours": _hours_a(kh[re_flag]),
        "not_reassigned_hours": _hours_a(kh[~re_flag]),
        "reassigned_sla": _rate_a(resolved.loc[known, "sla_resolution_met"][re_flag]),
        "not_reassigned_sla": _rate_a(resolved.loc[known, "sla_resolution_met"][~re_flag]),
    }
    out["quick_long"] = {
        "quick": int((res_hours < QUICK_HOURS).sum()),
        "long": int((res_hours >= LONG_HOURS).sum()),
        "quick_hours_total": float(res_hours[res_hours < QUICK_HOURS].sum()),
        "long_hours_total": float(res_hours[res_hours >= LONG_HOURS].sum()),
        "all_hours_total": float(res_hours.sum()),
    }
    # Where the hours go (Step 14): per category, the resolved tickets, their elapsed hours and SLA
    cats = resolved["category"].replace("", "uncategorised")
    out["category_effort"] = {
        k: {"tickets": int(len(idx)), "hours_total": float(res_hours[idx].sum()), "hours": _hours_a(res_hours[idx]),
            "sla": _rate_a(resolved.loc[idx, "sla_resolution_met"])}
        for k, idx in sorted(cats.groupby(cats).groups.items())
    }
    return out


# ----------------------------------------------------------------------------------------------------------------
# Path B: plain Python, row by row (shares no code with path A)

def _dt(value: str) -> datetime | None:
    return datetime.strptime(value, DATETIME_FORMAT) if value else None


def _hours_b(values: list[float], blank: int = 0) -> dict:
    if not values:
        return {"n": 0, "median": None, "mean": None, "blank": blank}
    return {"n": len(values), "median": statistics.median(values), "mean": math.fsum(values) / len(values),
            "blank": blank}


def _business_seconds_b(t0: datetime, t1: datetime, sla: SlaSettings) -> int:
    """Business seconds between t0 and t1: walk day by day and add each business day's overlap."""
    total = 0
    day = t0.date()
    while day <= t1.date():
        if day.weekday() in sla.workdays and day not in sla.holidays:
            midnight = datetime(day.year, day.month, day.day)
            lo = max(t0, midnight + timedelta(seconds=sla.day_start))
            hi = min(t1, midnight + timedelta(seconds=sla.day_end))
            if hi > lo:
                total += int((hi - lo).total_seconds())
        day += timedelta(days=1)
    return total


def _flag_b(t0: datetime, t1: datetime | None, limit: int, clock: str, sla: SlaSettings) -> str:
    if t1 is None:
        return ""
    elapsed = _business_seconds_b(t0, t1, sla) if clock == "business" else int((t1 - t0).total_seconds())
    return "true" if elapsed <= limit else "false"


def _waiting_flag_b(t0: datetime, t1: datetime, value: str, rule, sla: SlaSettings) -> tuple[str, str]:
    """One ticket's resolution flag with its waiting total: (what happened to the value, 'true'/'false')."""
    if rule.clock == "business":
        elapsed = _business_seconds_b(t0, t1, sla)
        matches = sla.waiting.measured_in == "business"
    else:
        elapsed = int((t1 - t0).total_seconds())
        matches = sla.waiting.measured_in == "calendar"
    taken = 0
    if not matches:
        why = "other_clock"  # a total cannot be placed in this priority's hours: never converted or apportioned
    elif value == "":
        why = "no_value"
    elif int(value) > elapsed:
        why = "not_usable"  # longer than the ticket itself: judged on the full time, never cut to fit
    else:
        why, taken = "used", int(value)
    return why, "true" if elapsed - taken <= rule.resolution_seconds else "false"


def _figures_b(rows: list[dict[str, str]], client: str, start: datetime, end: datetime,
               prev_start: datetime | None, sla: SlaSettings | None = None) -> dict:
    tool_res = tool_resp = False
    for r in rows:
        if r["client"] == client and r["status"] != "cancelled":
            tool_res = tool_res or r["sla_resolution_met"] != ""
            tool_resp = tool_resp or r["sla_response_met"] != ""
    source = {"resolution": "tool" if tool_res else ("none" if sla is None else "calculated"),
              "response": "tool" if tool_resp else ("none" if sla is None else "calculated")}
    waiting = None
    if sla is not None and sla.waiting is not None:
        if source["resolution"] == "calculated":
            if any("waiting_seconds" not in r for r in rows):
                raise WaitingNotRead(WAITING_NOT_READ)
            state = "applied"
        else:
            state = "tool_flags" if source["resolution"] == "tool" else "no_source"
        waiting = {"state": state, "basis": sla.waiting.measured_in, "used": 0, "no_value": 0, "not_usable": 0,
                   "other_clock": 0}
    if "calculated" in source.values():
        first_year = last_year = None
        for r in rows:
            if (r["client"] != client or r["status"] == "cancelled" or not r["resolved_at"]
                    or not start <= _dt(r["resolved_at"]) < end
                    or sla.priorities[r["priority"]].clock != "business"):
                continue
            ends = [r["resolved_at"]] if source["resolution"] == "calculated" else []
            if source["response"] == "calculated" and r["first_response_at"]:
                ends.append(r["first_response_at"])
            if not ends:
                continue
            y0 = int(r["opened_at"][:4])
            y1 = max(int(e[:4]) for e in ends)
            first_year = y0 if first_year is None else min(first_year, y0)
            last_year = y1 if last_year is None else max(last_year, y1)
        if first_year is not None:
            _holiday_stop(sla, first_year, last_year)
    def new_rate() -> dict:
        return {"num": 0, "den": 0, "blank": 0}

    def add_flag(rate: dict, value: str) -> None:
        if value == "":
            rate["blank"] += 1
        else:
            rate["den"] += 1
            rate["num"] += value == "true"

    def add_count(rate: dict, value: str) -> None:
        if value == "":
            rate["blank"] += 1
        else:
            rate["den"] += 1
            rate["num"] += int(value) >= 1

    out: dict = {"sla_source": source, "opened": 0, "resolved": 0, "cancelled": 0, "backlog_end": 0}
    if waiting:
        out["sla_waiting"] = waiting
    if prev_start is not None:
        out["backlog_start"] = 0
    out["backlog_ageing"] = {name: 0 for name, _, _ in AGEING_BUCKETS}
    for key in ("opened", "resolved"):
        out[f"{key}_by_priority"] = {p: 0 for p in PRIORITIES}
        for dim in ("type", "category", "channel"):
            out[f"{key}_by_{dim}"] = {}
    for name in ("sla_resolution", "sla_response", "fcr", "reopened", "reassigned"):
        out[name] = new_rate()
    out["sla_resolution_by_priority"] = {p: new_rate() for p in PRIORITIES}
    out["sla_response_by_priority"] = {p: new_rate() for p in PRIORITIES}
    res_hours: list[float] = []
    resp_hours: list[float] = []
    resp_blank = 0
    re_hours: list[float] = []
    not_re_hours: list[float] = []
    re_sla, not_re_sla = new_rate(), new_rate()
    cat_effort: dict[str, dict] = {}

    def bump(table: dict, key: str) -> None:
        table[key] = table.get(key, 0) + 1

    for r in rows:
        if r["client"] != client:
            continue
        opened_at = _dt(r["opened_at"])
        if r["status"] == "cancelled":
            if start <= opened_at < end:
                out["cancelled"] += 1
            continue
        resolved_at = _dt(r["resolved_at"])
        if start <= opened_at < end:
            out["opened"] += 1
            out["opened_by_priority"][r["priority"]] += 1
            bump(out["opened_by_type"], r["type"])
            bump(out["opened_by_category"], r["category"] or "uncategorised")
            bump(out["opened_by_channel"], r["channel"] or "not provided")
        if opened_at < end and (resolved_at is None or resolved_at >= end):
            out["backlog_end"] += 1
            age = (end - opened_at).total_seconds() / 86400
            for name, lo, hi in AGEING_BUCKETS:
                if age >= lo and (hi is None or age < hi):
                    out["backlog_ageing"][name] += 1
                    break
        if prev_start is not None and opened_at < start and (resolved_at is None or resolved_at >= start):
            out["backlog_start"] += 1
        if resolved_at is not None and start <= resolved_at < end:
            if "calculated" in source.values():
                r = dict(r)
                rule = sla.priorities[r["priority"]]
                if source["resolution"] == "calculated":
                    if waiting and waiting["state"] == "applied":
                        why, met = _waiting_flag_b(opened_at, resolved_at, r["waiting_seconds"] or "", rule, sla)
                        waiting[why] += 1
                        r["sla_resolution_met"] = met
                    else:
                        r["sla_resolution_met"] = _flag_b(opened_at, resolved_at, rule.resolution_seconds, rule.clock,
                                                          sla)
                if source["response"] == "calculated":
                    r["sla_response_met"] = _flag_b(opened_at, _dt(r["first_response_at"]), rule.response_seconds,
                                                    rule.clock, sla)
            out["resolved"] += 1
            out["resolved_by_priority"][r["priority"]] += 1
            bump(out["resolved_by_type"], r["type"])
            bump(out["resolved_by_category"], r["category"] or "uncategorised")
            bump(out["resolved_by_channel"], r["channel"] or "not provided")
            add_flag(out["sla_resolution"], r["sla_resolution_met"])
            add_flag(out["sla_response"], r["sla_response_met"])
            add_flag(out["sla_resolution_by_priority"][r["priority"]], r["sla_resolution_met"])
            add_flag(out["sla_response_by_priority"][r["priority"]], r["sla_response_met"])
            add_flag(out["fcr"], r["first_contact_resolution"])
            add_count(out["reopened"], r["reopen_count"])
            add_count(out["reassigned"], r["reassignment_count"])
            hours = (resolved_at - opened_at).total_seconds() / 3600
            res_hours.append(hours)
            ce = cat_effort.setdefault(r["category"] or "uncategorised", {"hours": [], "sla": new_rate()})
            ce["hours"].append(hours)
            add_flag(ce["sla"], r["sla_resolution_met"])
            first = _dt(r["first_response_at"])
            if first is None:
                resp_blank += 1
            else:
                resp_hours.append((first - opened_at).total_seconds() / 3600)
            if r["reassignment_count"] != "":
                if int(r["reassignment_count"]) >= 1:
                    re_hours.append(hours)
                    add_flag(re_sla, r["sla_resolution_met"])
                else:
                    not_re_hours.append(hours)
                    add_flag(not_re_sla, r["sla_resolution_met"])

    for key in ("opened", "resolved"):
        for dim in ("type", "category", "channel"):
            out[f"{key}_by_{dim}"] = dict(sorted(out[f"{key}_by_{dim}"].items()))
    out["resolution_hours"] = _hours_b(res_hours)
    out["first_response_hours"] = _hours_b(resp_hours, blank=resp_blank)
    out["reassignment_cost"] = {
        "reassigned_hours_total": math.fsum(re_hours),
        "not_reassigned_hours_total": math.fsum(not_re_hours),
        "reassigned_hours": _hours_b(re_hours),
        "not_reassigned_hours": _hours_b(not_re_hours),
        "reassigned_sla": re_sla,
        "not_reassigned_sla": not_re_sla,
    }
    quick = [h for h in res_hours if h < QUICK_HOURS]
    long_ = [h for h in res_hours if h >= LONG_HOURS]
    out["quick_long"] = {
        "quick": len(quick), "long": len(long_),
        "quick_hours_total": math.fsum(quick), "long_hours_total": math.fsum(long_),
        "all_hours_total": math.fsum(res_hours),
    }
    out["category_effort"] = {
        k: {"tickets": len(v["hours"]), "hours_total": math.fsum(v["hours"]), "hours": _hours_b(v["hours"]),
            "sla": v["sla"]}
        for k, v in sorted(cat_effort.items())
    }
    return out


# ----------------------------------------------------------------------------------------------------------------
# Comparing the two paths

def _compare(a, b, path: str, problems: list[str]) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                problems.append(f"{path}.{key}: only in path {'A' if key in a else 'B'}")
            else:
                _compare(a[key], b[key], f"{path}.{key}", problems)
    elif a is None or b is None:
        if not (a is None and b is None):
            problems.append(f"{path}: A={a!r} B={b!r}")
    elif isinstance(a, float) or isinstance(b, float):
        if not math.isclose(a, b, rel_tol=FLOAT_TOLERANCE, abs_tol=FLOAT_TOLERANCE):
            problems.append(f"{path}: A={a!r} B={b!r}")
    elif a != b:
        problems.append(f"{path}: A={a!r} B={b!r}")


def _self_checks(f: dict, label: str) -> list[str]:
    """Checks that must hold inside one result (on top of A = B)."""
    problems = []
    if "backlog_start" in f:
        expected = f["backlog_start"] + f["opened"] - f["resolved"]
        if expected != f["backlog_end"]:
            problems.append(f"{label}: backlog start {f['backlog_start']} + opened {f['opened']} - resolved "
                            f"{f['resolved']} = {expected}, but backlog end is {f['backlog_end']}")
    if sum(f["backlog_ageing"].values()) != f["backlog_end"]:
        problems.append(f"{label}: ageing buckets do not add up to the backlog")
    for key in ("opened", "resolved"):
        for dim in ("priority", "type", "category", "channel"):
            if sum(f[f"{key}_by_{dim}"].values()) != f[key]:
                problems.append(f"{label}: {key} by {dim} does not add up to {key}")
    for name in ("sla_resolution", "sla_response", "fcr", "reopened", "reassigned"):
        r = f[name]
        if r["den"] + r["blank"] != f["resolved"]:
            problems.append(f"{label}: {name} known + blank != resolved")
    w = f.get("sla_waiting")
    if w:
        counted = w["used"] + w["no_value"] + w["not_usable"] + w["other_clock"]
        if counted != (f["resolved"] if w["state"] == "applied" else 0):
            problems.append(f"{label}: waiting time counts do not add up to resolved")
    ce = f.get("category_effort", {})
    if {k: v["tickets"] for k, v in ce.items()} != f["resolved_by_category"]:
        problems.append(f"{label}: tickets per category in 'where the hours go' do not match resolved by category")
    if ce and not math.isclose(math.fsum(v["hours_total"] for v in ce.values()), f["quick_long"]["all_hours_total"],
                               rel_tol=FLOAT_TOLERANCE, abs_tol=FLOAT_TOLERANCE):
        problems.append(f"{label}: elapsed hours per category do not add up to all elapsed hours")
    return problems


def period_figures(df: pd.DataFrame, rows: list[dict[str, str]], client: str, start: datetime, end: datetime,
                   with_backlog_start: bool = True, sla: SlaSettings | None = None) -> dict:
    """All figures for one client and the period [start, end), confirmed by both paths. Raises FigureMismatch.
    sla: the client's SLA settings; used to work out the SLA flags where the export has none for this client."""
    if sla is not None and sla.client != client:
        raise ValueError(f"the SLA settings are for {sla.client!r}, not {client!r}")
    prev = start if with_backlog_start else None
    try:
        a = _figures_a(df, client, start, end, prev, sla)
        b = _figures_b(rows, client, start, end, prev, sla)
    except MissingHolidays as e:
        raise MissingHolidays(f"{client}, tickets resolved {start:%Y-%m-%d} to {end - timedelta(days=1):%Y-%m-%d}: "
                              f"{e}") from None
    problems: list[str] = []
    _compare(a, b, "figures", problems)
    problems += _self_checks(a, f"{client} {start:%Y-%m-%d}..{end:%Y-%m-%d}")
    if problems:
        raise FigureMismatch(f"{len(problems)} figure check(s) failed for {client}:\n" + "\n".join(problems[:30]))
    return a


def month_figures(df: pd.DataFrame, rows: list[dict[str, str]], client: str, month: str,
                  sla: SlaSettings | None = None) -> dict:
    start, end = month_bounds(month)
    figs = period_figures(df, rows, client, start, end, sla=sla)
    figs["month"] = month
    figs["client"] = client
    figs["backlog_change"] = figs["backlog_end"] - figs["backlog_start"]
    return figs


# ----------------------------------------------------------------------------------------------------------------
# What a report shows

def rate_value(rate: dict) -> float | None:
    """Share as a fraction, or None ("not provided") when no ticket had a known value."""
    return rate["num"] / rate["den"] if rate["den"] else None


def is_small(rate: dict) -> bool:
    return 0 < rate["den"] < SMALL_SAMPLE


def describe_rate(rate: dict, lang: str = "en") -> str:
    """Plain words for a rate: '87.5% (35 of 40)', '3 of 4 (small sample)', 'not provided'; notes left-out blanks.
    lang "de": the same in German (wording.py)."""
    from servicebrief.wording import num, tr
    n, d = num(f"{rate['num']:,}", lang), num(f"{rate['den']:,}", lang)
    if rate["den"] == 0:
        text = tr("not provided", lang)
    elif is_small(rate):
        text = tr("{num} of {den} (small sample)", lang).format(num=n, den=d)
    else:
        text = tr("{pct} ({num} of {den})", lang).format(pct=num(f"{rate['num'] / rate['den'] * 100:.1f}%", lang),
                                                         num=n, den=d)
    if rate["blank"] and rate["den"]:
        text += tr("; {blank} without a value left out", lang).format(blank=num(f"{rate['blank']:,}", lang))
    return text
