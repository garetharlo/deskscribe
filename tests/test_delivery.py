"""Step 14: "Where the hours go" (delivery.py and the report section). Made-up data only."""
import pytest
from docx import Document

from servicebrief import delivery, leakcheck, report
from servicebrief.figures import FigureMismatch
from tests.test_figures import figs, row
from tests.test_report import NAMES, FakeCharts, acme_rows, doc_text, write_tickets


def resolved_in(cat, hours, n=1, sla="true", reassign="0", day=10):
    """n tickets in March 2026, category `cat`, open `hours` hours."""
    from datetime import datetime, timedelta
    t0 = datetime(2026, 3, day, 8)
    return [row(category=cat, opened_at=f"{t0:%Y-%m-%d %H:%M:%S}",
                resolved_at=f"{t0 + timedelta(hours=hours):%Y-%m-%d %H:%M:%S}", sla_resolution_met=sla,
                reassignment_count=reassign) for _ in range(n)]


# ---- the figure and the view -------------------------------------------------------------------------------

def test_category_effort_is_in_the_checked_figures(tmp_path):
    f = figs(tmp_path, resolved_in("Network", 10, 3) + resolved_in("", 2, 1) + resolved_in("Email", 0.5, 2))
    ce = f["category_effort"]
    assert set(ce) == {"Network", "uncategorised", "Email"}
    assert ce["Network"]["tickets"] == 3 and ce["Network"]["hours_total"] == pytest.approx(30)
    assert ce["Email"]["hours"]["median"] == pytest.approx(0.5) and ce["Email"]["sla"] == {"num": 2, "den": 2,
                                                                                          "blank": 0}


def test_top_ten_then_all_others_and_the_parts_add_up(tmp_path):
    rows = []
    for i in range(12):  # category Ci has i+1 hours per ticket, 2 tickets each
        rows += resolved_in(f"C{i:02d}", i + 1, 2)
    v = delivery.hours_view(figs(tmp_path, rows))
    names = [r["category"] for r in v["rows"]]
    assert names == [f"C{i:02d}" for i in range(11, 1, -1)] + [delivery.OTHER]
    other = v["rows"][-1]
    assert other["is_other"] and other["tickets"] == 4 and other["hours_total"] == pytest.approx(2 * 1 + 2 * 2)
    assert other["median"] is None and other["sla"]["den"] == 4
    total = sum(2 * (i + 1) for i in range(12))
    assert sum(r["hours_share"] for r in v["rows"]) == pytest.approx(1)
    assert v["top"]["count"] == 10 and v["top"]["ticket_share"] == pytest.approx(20 / 24)
    assert v["top"]["hours_share"] == pytest.approx((total - 6) / total)


def test_quick_long_and_reassignment_shares(tmp_path):
    rows = resolved_in("A", 0.5, 2) + resolved_in("A", 100, 1, reassign="2") + resolved_in("B", 10, 1)
    v = delivery.hours_view(figs(tmp_path, rows))
    assert v["quick"]["tickets"] == 2 and v["quick"]["ticket_share"] == pytest.approx(0.5)
    assert v["long"]["hours_share"] == pytest.approx(100 / 111)
    ra = v["reassignment"]
    assert ra["re"]["tickets"] == 1 and ra["not"]["tickets"] == 3 and ra["re"]["median"] == pytest.approx(100)
    assert ra["re"]["hours_share"] == pytest.approx(100 / 111) and ra["blank"] == 0


def test_no_reassignment_counts_means_no_reassignment_view(tmp_path):
    v = delivery.hours_view(figs(tmp_path, resolved_in("A", 3, 2, reassign="")))
    assert v["reassignment"] is None


def test_nothing_resolved_gives_no_view(tmp_path):
    f = figs(tmp_path, [row(opened_at="2026-03-02 08:00:00")])
    assert delivery.hours_view(f) is None


def test_parts_that_do_not_add_up_stop_the_report(tmp_path):
    f = figs(tmp_path, resolved_in("A", 3, 2))
    f["category_effort"]["A"]["tickets"] = 1
    with pytest.raises(FigureMismatch, match="do not add up"):
        delivery.hours_view(f)


@pytest.mark.parametrize("median,sla_met,n,expected", [
    (14.9, 8, 10, delivery.CANDIDATE),          # fast, 20% breached
    (15.0, 10, 10, delivery.ASSISTED),          # 15 h is slow (the rule says "15 hours or more")
    (2.0, 7, 10, delivery.ASSISTED),            # exactly 30% breached is high
    (2.0, 9, 9, delivery.TOO_FEW),              # fewer than 10 tickets
    (2.0, None, 12, delivery.SLA_UNKNOWN),      # SLA not known: not low-breach, not breached either
    (20.0, None, 12, delivery.ASSISTED),        # slow decides it, SLA or not
    (2.0, 71, 100, delivery.CANDIDATE),         # 29% breached
    (2.0, 69, 100, delivery.ASSISTED),          # 31% breached
    (2.0, 70, 100, delivery.ASSISTED),          # exactly 30% (whole counts, no float rounding)
])
def test_automate_next_rule(median, sla_met, n, expected):
    sla = {"num": 0, "den": 0, "blank": n} if sla_met is None else {"num": sla_met, "den": n, "blank": 0}
    cat = {"tickets": n, "hours": {"median": median}, "sla": sla}
    assert delivery.label(cat) == expected


def test_savings_range_is_a_share_of_the_candidates(tmp_path):
    rows = resolved_in("Passwords", 0.5, 10) + resolved_in("Servers", 50, 10, sla="false")
    a = delivery.hours_view(figs(tmp_path, rows))["automation"]
    assert [c["label"] for c in a["categories"]] == [delivery.ASSISTED, delivery.CANDIDATE]
    assert a["candidate_tickets"] == 10 and a["candidate_hours"] == pytest.approx(5)
    assert [s["tickets"] for s in a["savings"]] == pytest.approx([4, 6, 8])
    assert a["savings"][2]["hours_share"] == pytest.approx(0.8 * 5 / 505)


# ---- the report section ------------------------------------------------------------------------------------

def build(tmp_path, rows, copy="internal", lang="en", name="r.docx"):
    from servicebrief import commentary
    charts = FakeCharts()
    path = report.build_report(write_tickets(tmp_path, rows), "Acme", "2026-03", tmp_path / name, charts=charts,
                               copy=copy, names=set(NAMES), commentator=commentary.Commentator("rules", lang))
    return Document(str(path)), charts


def section(doc, title="Where the hours go"):
    """The paragraph texts from the section's heading up to the next top-level heading."""
    out, inside = [], False
    for p in doc.paragraphs:
        if p.style.name == "Heading 1":
            inside = p.text == title
            continue
        if inside:
            out.append(p.text)
    return out


def test_section_in_both_copies_automation_only_internal(tmp_path):
    rows = acme_rows()
    internal, charts = build(tmp_path, rows)
    client, _ = build(tmp_path, rows, copy="client", name="c.docx")
    si, sc = section(internal), section(client)
    assert report.ELAPSED_NOTE in si and report.ELAPSED_NOTE in sc
    assert "Automate next (internal)" in si and "Automate next (internal)" not in sc
    assert "The cost of reassignment" in si and "The cost of reassignment" in sc
    assert "Automate next" not in doc_text(client)
    # the charts get exactly the view's numbers (acme March: 10 tickets, all uncategorised, 4 h each, 4 reassigned)
    names, hours_shares, ticket_shares = charts.calls["effort_pareto"]
    assert names == ["uncategorised"] and hours_shares == [pytest.approx(1)] and ticket_shares == [pytest.approx(1)]
    medians, sla, small = charts.calls["reassignment_cost"]
    assert medians == [pytest.approx(4), pytest.approx(4)] and small == [True, True]


def test_section_says_when_reassignment_is_not_provided(tmp_path):
    doc, charts = build(tmp_path, resolved_in("A", 3, 4, reassign=""))
    assert "Reassignment counts are not provided in the export, so this cannot be shown." in section(doc)
    assert "reassignment_cost" not in charts.calls


def test_section_when_nothing_was_resolved(tmp_path):
    rows = [row(opened_at="2026-03-02 08:00:00")]
    doc, charts = build(tmp_path, rows)
    assert section(doc) == ["No tickets were resolved in March 2026, so there is no elapsed time to show.",
                            report.PLACEHOLDER]
    assert "effort_pareto" not in charts.calls


def test_section_in_german(tmp_path):
    doc, charts = build(tmp_path, acme_rows(), lang="de")
    heads = [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
    assert "Wohin die Zeit geht" in heads
    s = section(doc, "Wohin die Zeit geht")
    assert "Als Nächstes automatisieren (intern)" in s and charts.lang == "de"
    assert not any("ß" in t for t in s)


def test_a_name_used_as_a_category_is_caught_by_the_leak_check(tmp_path):
    rows = resolved_in("Mia Muster", 2, 3) + resolved_in("Network", 2, 3)
    with pytest.raises(leakcheck.LeakFound):
        build(tmp_path, rows, copy="client")
    assert not (tmp_path / "r.docx").exists()


def test_share_text():
    assert report.share_text(0.6867) == "68.7%" and report.share_text(0.6867, "de") == "68,7 %"
    assert report.share_text(0.0001) == "under 0.1%" and report.share_text(0) == "0.0%"
    assert report.share_text(None) == "not provided"
