"""Step 14: "Where the hours go", from the method of delivery-analytics.

Everything here is worked out from figures the engine has already checked two ways (figures.month_figures:
`category_effort`, `quick_long`, `reassignment_cost`); this file only ranks, divides and labels them, and checks
that the parts add up to the whole (raises FigureMismatch if not). The report only lays the result out.

Elapsed time is cycle time: from opened to resolved, calendar time including nights and waiting. It is how long
the client waited, NOT how many hours staff worked, and every text that shows it says so.

The automate-next list (internal copy only) is a written rule, never AI output (delivery-analytics phase 2):
a category with at least MIN_TICKETS resolved tickets is a *candidate for automation* when its median elapsed time
is under SLOW_HOURS and its resolution SLA breach rate is under HIGH_BREACH; otherwise it *needs a person*
(assisted). Categories with fewer tickets are *too few to judge*; fast ones with no known SLA value are
*fast, but SLA not known* (not a candidate). The savings range shows what automating
40 / 60 / 80 % of the candidates' tickets would take off, in tickets and in elapsed time (not staff hours): the
candidates are the fast categories, so the real win is usually contact volume, not hours.
"""
from __future__ import annotations

import math

from servicebrief.figures import FLOAT_TOLERANCE, FigureMismatch, rate_value

TOP_N = 10
MIN_TICKETS = 10
SLOW_HOURS = 15.0
HIGH_BREACH = 0.30
HIGH_BREACH_TENTHS = 3  # the same 30%, for the whole-number comparison
SAVINGS_SHARES = (0.4, 0.6, 0.8)
OTHER = "All other categories"

CANDIDATE, ASSISTED, TOO_FEW = "candidate for automation", "needs a person (assisted)", "too few to judge"
SLA_UNKNOWN = "fast, but SLA not known"


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=FLOAT_TOLERANCE, abs_tol=FLOAT_TOLERANCE)


def label(cat: dict) -> str:
    """The automate-next label of one category_effort entry (the written rule above)."""
    if cat["tickets"] < MIN_TICKETS:
        return TOO_FEW
    if cat["hours"]["median"] >= SLOW_HOURS:
        return ASSISTED
    num, den = cat["sla"]["num"], cat["sla"]["den"]
    if den == 0:
        return SLA_UNKNOWN  # fast, but unknown SLA is not low-breach (nor breached)
    # breach rate < 30%, in whole counts: (den - num) / den < 3 / 10
    return CANDIDATE if (den - num) * 10 < HIGH_BREACH_TENTHS * den else ASSISTED


def hours_view(figs: dict) -> dict | None:
    """The section's numbers for one month, or None when no ticket was resolved in it.

    rows: up to TOP_N categories with the most elapsed time (ties by name), then one OTHER row for the rest (if
    any); each {"category", "tickets", "ticket_share", "hours_total", "hours_share", "median", "sla", "is_other"}.
    OTHER has median None (a median of medians would be wrong) and the summed SLA counts."""
    ce = figs["category_effort"]
    n = figs["resolved"]
    total_h = figs["quick_long"]["all_hours_total"]
    if n == 0:
        return None
    ranked = sorted(ce.items(), key=lambda kv: (-kv[1]["hours_total"], kv[0]))

    def row(name, tickets, hours, median, sla, other=False):
        return {"category": name, "tickets": tickets, "ticket_share": tickets / n, "hours_total": hours,
                "hours_share": hours / total_h if total_h > 0 else None, "median": median, "sla": sla,
                "is_other": other}

    rows = [row(k, v["tickets"], v["hours_total"], v["hours"]["median"], v["sla"]) for k, v in ranked[:TOP_N]]
    rest = ranked[TOP_N:]
    if rest:
        sla = {k: sum(v["sla"][k] for _, v in rest) for k in ("num", "den", "blank")}
        rows.append(row(OTHER, sum(v["tickets"] for _, v in rest), math.fsum(v["hours_total"] for _, v in rest),
                        None, sla, other=True))
    top = [r for r in rows if not r["is_other"]]

    problems = []
    if sum(r["tickets"] for r in rows) != n:
        problems.append("tickets per category do not add up to the tickets resolved")
    if not _close(math.fsum(r["hours_total"] for r in rows), total_h):
        problems.append("elapsed hours per category do not add up to all elapsed hours")

    q = figs["quick_long"]
    rc = figs["reassignment_cost"]
    re_h, not_h = rc["reassigned_hours_total"], rc["not_reassigned_hours_total"]
    known = rc["reassigned_hours"]["n"] + rc["not_reassigned_hours"]["n"]
    if known != figs["reassigned"]["den"] or rc["reassigned_hours"]["n"] != figs["reassigned"]["num"]:
        problems.append("reassigned and not reassigned tickets do not match the reassigned rate")

    cands = [(k, v) for k, v in ranked if label(v) == CANDIDATE]
    cand_t = sum(v["tickets"] for _, v in cands)
    cand_h = math.fsum(v["hours_total"] for _, v in cands)
    if problems:
        raise FigureMismatch(f"where the hours go, {figs.get('client')} {figs.get('month')}: " + "; ".join(problems))
    share_h = (lambda h: h / total_h) if total_h > 0 else (lambda h: None)
    return {
        "resolved": n,
        "hours_total": total_h,
        "rows": rows,
        "top": {"count": len(top), "ticket_share": sum(r["tickets"] for r in top) / n,
                "hours_share": share_h(math.fsum(r["hours_total"] for r in top))},
        "quick": {"tickets": q["quick"], "ticket_share": q["quick"] / n, "hours_share": share_h(q["quick_hours_total"])},
        "long": {"tickets": q["long"], "ticket_share": q["long"] / n, "hours_share": share_h(q["long_hours_total"])},
        "reassignment": None if known == 0 else {
            "not": {"tickets": rc["not_reassigned_hours"]["n"], "median": rc["not_reassigned_hours"]["median"],
                    "hours_share": not_h / (re_h + not_h) if re_h + not_h > 0 else None,
                    "sla": rc["not_reassigned_sla"]},
            "re": {"tickets": rc["reassigned_hours"]["n"], "median": rc["reassigned_hours"]["median"],
                   "hours_share": re_h / (re_h + not_h) if re_h + not_h > 0 else None,
                   "sla": rc["reassigned_sla"]},
            "blank": figs["reassigned"]["blank"],
        },
        "automation": {
            "categories": [{"category": k, "tickets": v["tickets"], "median": v["hours"]["median"],
                            "breach": None if rate_value(v["sla"]) is None else 1 - rate_value(v["sla"]),
                            "sla": v["sla"], "label": label(v)} for k, v in ranked],
            "candidate_tickets": cand_t, "candidate_ticket_share": cand_t / n,
            "candidate_hours": cand_h, "candidate_hours_share": share_h(cand_h),
            "savings": [{"share": s, "tickets": cand_t * s, "hours": cand_h * s,
                         "hours_share": None if total_h <= 0 else cand_h * s / total_h} for s in SAVINGS_SHARES],
        },
    }
