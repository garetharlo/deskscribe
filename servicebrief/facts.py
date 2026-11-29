"""The facts table: what commentary may say, per report section (Step 10).

Every fact comes from the figure engine (figures.month_figures, hours_figures.hours_month, history.year_totals),
which checks each figure two ways. The only figures made here are changes between two months, the same ones the
report's tables show: a difference, a percent change (worked out two ways and compared) and a change in points.
"Blank is not zero": a figure that is not provided gives no fact, so commentary cannot mention it.

What is NOT in the facts, ever: the client's name, team names, people, ticket text. Category names (ticket types
and channels) and priority names are in, because the report's tables show them.
"""
from __future__ import annotations

from fractions import Fraction

from servicebrief.figures import AGEING_BUCKETS, PRIORITIES, is_small, rate_value
from servicebrief.numcheck import Fact

SECTIONS = ("summary", "volumes", "service_levels", "backlog", "year", "hours")
SECTION_TITLES = {"summary": "Summary", "volumes": "Volumes", "service_levels": "Service levels",
                  "backlog": "Backlog", "year": "Year view", "hours": "Hours"}
INTERNAL_ONLY = ("hours",)
_RATES = (("sla_resolution", "Resolution SLA met"), ("sla_response", "Response SLA met"),
          ("fcr", "First contact resolution"), ("reopened", "Reopened"), ("reassigned", "Reassigned"))


class FactMismatch(AssertionError):
    pass


def pct_change(now: int, before: int) -> float | None:
    """Percent change, worked out two ways (exact fraction, plain float) that must agree."""
    if before == 0:
        return None
    a = float(Fraction(now - before, before) * 100)
    b = (now / before - 1.0) * 100.0
    if abs(a - b) > 1e-9:
        raise FactMismatch(f"percent change {now} on {before}: {a} vs {b}")
    return a


def _count(out: list[Fact], key: str, label: str, now: int | None, before: int | None) -> None:
    if now is None:
        return
    out.append(Fact(key, now, "count", f"{label}, this month"))
    if before is None:
        return
    out.append(Fact(key + ".before", before, "count", f"{label}, last month"))
    out.append(Fact(key + ".change", now - before, "count_change", f"{label}, change on last month"))
    pc = pct_change(now, before)
    if pc is not None:
        out.append(Fact(key + ".change_pct", pc, "change_pct", f"{label}, percent change on last month"))


def _rate_pct(rate: dict | None) -> float | None:
    if rate is None or rate_value(rate) is None or is_small(rate):
        return None
    return rate["num"] / rate["den"] * 100


def _rate(out: list[Fact], key: str, label: str, now: dict | None, before: dict | None) -> None:
    """A rate: the percent (not for small samples), its count and base, and the change in points."""
    if now is None or now["den"] == 0:
        return
    p = _rate_pct(now)
    if p is not None:
        out.append(Fact(key, p, "pct", f"{label}, this month (percent)"))
    out.append(Fact(key + ".num", now["num"], "count", f"{label}, this month: tickets that count"))
    out.append(Fact(key + ".den", now["den"], "count", f"{label}, this month: tickets it is worked out from"))
    pb = _rate_pct(before)
    if pb is not None:
        out.append(Fact(key + ".before", pb, "pct", f"{label}, last month (percent)"))
        if p is not None:
            out.append(Fact(key + ".change_pts", round((rate_value(now) - rate_value(before)) * 100, 10), "pts",
                            f"{label}, change on last month (percentage points)"))


def _hours(out: list[Fact], key: str, label: str, now: float | None, before: float | None) -> None:
    if now is None:
        return
    out.append(Fact(key, now, "hours", f"{label}, this month (hours)"))
    if before is not None:
        out.append(Fact(key + ".before", before, "hours", f"{label}, last month (hours)"))
        out.append(Fact(key + ".change", now - before, "hours", f"{label}, change on last month (hours)"))


def build_facts(cur: dict, prev: dict | None, sla=None, hours: dict | None = None,
                year: dict | None = None) -> dict[str, list[Fact]]:
    """Facts per section. cur/prev: month_figures for this and last month (prev None when there is none).
    sla: SlaSettings or None. hours: hours_month or None. year: {"months": {month: figs or None},
    "totals": history.year_totals(...)} or None."""
    pv = (lambda k: prev[k]) if prev else (lambda k: None)
    s: dict[str, list[Fact]] = {k: [] for k in SECTIONS}

    summ = s["summary"]
    _count(summ, "opened", "Tickets opened", cur["opened"], pv("opened"))
    _count(summ, "resolved", "Tickets resolved", cur["resolved"], pv("resolved"))
    _count(summ, "backlog_end", "Open tickets at month end", cur["backlog_end"], pv("backlog_end"))
    for key, label in _RATES:
        _rate(summ, key, label, cur[key], pv(key))
    _hours(summ, "resolution_hours.median", "Median resolution time", cur["resolution_hours"]["median"],
           prev["resolution_hours"]["median"] if prev else None)

    vol = s["volumes"]
    _count(vol, "opened", "Tickets opened", cur["opened"], pv("opened"))
    _count(vol, "resolved", "Tickets resolved", cur["resolved"], pv("resolved"))
    for pr in PRIORITIES:
        _count(vol, f"opened.{pr}", f"Tickets opened, priority {pr}", cur["opened_by_priority"][pr],
               prev["opened_by_priority"][pr] if prev else None)
    for k, v in cur["opened_by_type"].items():
        vol.append(Fact(f"opened.type.{k}", v, "count", f"Tickets opened, type {k}"))
    for k, v in cur["opened_by_channel"].items():
        vol.append(Fact(f"opened.channel.{k}", v, "count", f"Tickets opened, channel {k}"))
    vol.append(Fact("priorities", len(PRIORITIES), "count", "Number of priorities"))

    sl = s["service_levels"]
    for key, label in _RATES[:2]:
        _rate(sl, key, label, cur[key], pv(key))
    for pr in PRIORITIES:
        _rate(sl, f"sla_resolution.{pr}", f"Resolution SLA met, priority {pr}", cur["sla_resolution_by_priority"][pr],
              None)
        _rate(sl, f"sla_response.{pr}", f"Response SLA met, priority {pr}", cur["sla_response_by_priority"][pr], None)
    if sla is not None:
        for key, label, t in (("target.resolution", "Resolution SLA target, all priorities", sla.resolution_target),
                              ("target.response", "Response SLA target, all priorities", sla.response_target)):
            if t is not None:
                sl.append(Fact(key, t * 100, "pct", label + " (percent)"))
        for pr, rule in sla.priorities.items():
            for kind, t in (("resolution", rule.resolution_target), ("response", rule.response_target)):
                if t is not None:
                    sl.append(Fact(f"target.{kind}.{pr}", t * 100, "pct", f"{kind.capitalize()} SLA target, "
                                                                           f"priority {pr} (percent)"))
            sl.append(Fact(f"target.respond_hours.{pr}", rule.response_seconds / 3600, "hours",
                           f"Respond within, priority {pr} (hours)"))
            sl.append(Fact(f"target.resolve_hours.{pr}", rule.resolution_seconds / 3600, "hours",
                           f"Resolve within, priority {pr} (hours)"))
    sl.append(Fact("priorities", len(PRIORITIES), "count", "Number of priorities"))

    bl = s["backlog"]
    _count(bl, "backlog_start", "Open tickets at month start", cur["backlog_start"], None)
    bl.append(Fact("backlog_end", cur["backlog_end"], "count", "Open tickets at month end"))
    bl.append(Fact("backlog_end.change", cur["backlog_end"] - cur["backlog_start"], "count_change",
                   "Open tickets, month end compared with month start"))
    pc = pct_change(cur["backlog_end"], cur["backlog_start"])
    if pc is not None:
        bl.append(Fact("backlog_end.change_pct", pc, "change_pct",
                       "Open tickets, percent change from month start to month end"))
    for name, _lo, _hi in AGEING_BUCKETS:
        bl.append(Fact(f"ageing.{name}", cur["backlog_ageing"][name], "count", f"Open tickets aged {name}"))

    if year is not None:
        yr = s["year"]
        tot = year["totals"]
        yr.append(Fact("year.months", tot["months_with_figures"], "count", "Months with figures in the year view"))
        if tot["months_without"]:
            yr.append(Fact("year.months_without", len(tot["months_without"]), "count", "Months without figures"))
        yr.append(Fact("year.opened", tot["opened"], "count", "Tickets opened, year view total"))
        yr.append(Fact("year.resolved", tot["resolved"], "count", "Tickets resolved, year view total"))
        for key, label in _RATES[:2]:
            p = _rate_pct(tot[key])
            if p is not None:
                yr.append(Fact(f"year.{key}", p, "pct", f"{label}, year view total (percent)"))
        for m, f in year["months"].items():
            if f is None:
                continue
            yr.append(Fact(f"year.{m}.opened", f["opened"], "count", f"Tickets opened in {m}"))
            yr.append(Fact(f"year.{m}.resolved", f["resolved"], "count", f"Tickets resolved in {m}"))
            p = _rate_pct(f["sla_resolution"])
            if p is not None:
                yr.append(Fact(f"year.{m}.sla_resolution", p, "pct", f"Resolution SLA met in {m} (percent)"))

    if hours is not None and hours.get("by_team"):
        hr = s["hours"]
        for key, label in (("booked_hours", "Booked hours"), ("planned_hours", "Planned hours"),
                           ("overtime_hours", "Overtime hours")):
            if hours[key] is not None:
                hr.append(Fact(key, hours[key], "hours", f"{label}, all teams"))
        for key, label in (("vacation_days", "Vacation days"), ("sick_days", "Sick days"),
                           ("holiday_days", "Public holiday days")):
            if hours[key] is not None:
                hr.append(Fact(key, hours[key], "days", f"{label}, all teams"))
        if hours["booked_hours"] and hours["overtime_hours"] is not None:
            hr.append(Fact("overtime_share", hours["overtime_hours"] / hours["booked_hours"] * 100, "pct",
                           "Overtime as a share of booked hours (percent)"))
    return s
