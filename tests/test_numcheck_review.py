"""Regression tests for the faults the checker found in the first Step 10 number check (made-up figures).

Facts use the keys the report really makes (servicebrief/facts.py), because the check now ties each number to the
measure, priority, type, channel and month the sentence names.
"""
import pytest

from servicebrief import commentary as cm
from servicebrief.numcheck import Fact, check_sentence

F = [
    Fact("opened", 275, "count"), Fact("opened.before", 236, "count"), Fact("opened.change", 39, "count_change"),
    Fact("opened.change_pct", 16.525, "change_pct"),
    Fact("resolved", 296, "count"), Fact("resolved.before", 236, "count"), Fact("resolved.change", 60, "count_change"),
    Fact("resolved.change_pct", 25.42, "change_pct"),
    Fact("backlog_end", 25, "count"), Fact("backlog_end.before", 32, "count"),
    Fact("backlog_end.change", -7, "count_change"),
    Fact("sla_resolution", 86.9, "pct"), Fact("sla_resolution.before", 85.1, "pct"),
    Fact("sla_resolution.change_pts", 1.8, "pts"),
    Fact("sla_response", 81.0, "pct"), Fact("sla_response.before", 86.6, "pct"),
    Fact("sla_response.change_pts", -5.6, "pts"),
    Fact("reopened", 4.6, "pct"), Fact("reopened.num", 13, "count"),
    Fact("resolution_hours.median", 21.29, "hours"), Fact("resolution_hours.median.before", 22.97, "hours"),
    Fact("resolution_hours.median.change", -1.68, "hours"),
    Fact("opened.P1", 1, "count"), Fact("opened.P2", 16, "count"),
    Fact("opened.channel.email", 91, "count"), Fact("opened.channel.phone", 60, "count"),
]


def bad(sentence, facts=F, lang="en"):
    assert check_sentence(sentence, facts, lang) != [], sentence


def ok(sentence, facts=F, lang="en"):
    assert check_sentence(sentence, facts, lang) == [], (sentence, check_sentence(sentence, facts, lang))


@pytest.mark.parametrize("s", [
    "Tickets resolved rose by 39 on last month.",          # 39 is the opened change
    "Tickets resolved rose by 16.5%.",                     # 16.5% is opened
    "P1 had 16 tickets.",                                  # 16 is P2
    "Phone was the most used channel with 91 tickets.",    # 91 is email
    "Resolution SLA met was 85.1%, compared with 86.9% last month.",  # months swapped
    "Response SLA was 81.0%, up from 86.6%.",              # reversed
    "The backlog rose from 25 to 32.",                     # it went from 32 to 25
    "Open tickets at month end rose to 25 from 32.",       # "rose" against 32 -> 25
    "The backlog grew to 25 tickets.",
    "The median resolution time was 22.97 hours.",         # that is last month's
])
def test_right_number_wrong_measure_or_month(s):
    bad(s)


@pytest.mark.parametrize("s", [
    "Tickets resolved rose by 60 on last month.",
    "P2 had 16 tickets.",
    "Email was the most used channel with 91 tickets.",
    "Resolution SLA met was 86.9%, compared with 85.1% last month.",
    "Response SLA was 81.0%, down from 86.6%.",
    "The backlog fell from 32 to 25.",
    "Tickets opened rose by 39 (16.5%).",                  # used to be removed by mistake
    "Tickets opened rose by 39, a 16.5% increase.",
])
def test_right_measure_passes(s):
    ok(s)


@pytest.mark.parametrize("s,lang", [
    ("Die Zahl der eröffneten Tickets sank um 39.", "de"),
    ("Der Rückstand stieg um 7 Tickets.", "de"),
    ("Der Rückstand wuchs um 7.", "de"),
    ("Der Rückstand hat sich um 7 erhöht.", "de"),
    ("Die eröffneten Tickets nahmen um 39 ab.", "de"),
    ("Die Lösungs-SLA verschlechterte sich um 1,8 Prozentpunkte.", "de"),
    ("Die Lösungs-SLA lag 1,8 Prozentpunkte schlechter als im Vormonat.", "de"),
    ("Es wurden 39 Tickets weniger eröffnet.", "de"),
    ("Der Rückstand stieg von 32 auf 25.", "de"),
    ("Opened tickets shrank by 39.", "en"),
    ("Opened tickets dipped by 39.", "en"),
    ("The backlog climbed by 7.", "en"),
    ("Response SLA was 5.6 points better than last month.", "en"),
    ("The median resolution time was 1.7 hours longer.", "en"),
    ("275 tickets were opened, which is 39 under last month.", "en"),
    ("The resolution SLA fell 1.8pp.", "en"),
])
def test_direction_words_en_de(s, lang):
    bad(s, lang=lang)


@pytest.mark.parametrize("s,lang", [
    ("Die Zahl der eröffneten Tickets stieg um 39.", "de"),
    ("Der Rückstand sank um 7 Tickets.", "de"),
    ("Die eröffneten Tickets nahmen um 39 zu.", "de"),
    ("Die Lösungs-SLA verbesserte sich um 1,8 Prozentpunkte.", "de"),
    ("Response SLA was 5.6 points worse than last month.", "en"),
    ("The median resolution time improved by 1.7 hours.", "en"),
])
def test_direction_words_right_way_pass(s, lang):
    ok(s, lang=lang)


@pytest.mark.parametrize("s", [
    "Fewer tickets were opened and the backlog rose.",
    "The backlog has grown.",
    "The backlog expanded.",
    "The response SLA improved.",
    "The backlog did not change.",
    "Tickets opened were 275, unchanged from last month.",
    "No tickets were reopened.",
    "Zero tickets were reopened.",
    "Twenty tickets were reopened.",
    "Zwanzig Tickets wurden wiedereröffnet.",
    "About 90% of tickets met the resolution SLA.",        # 86.9%: "about" is within 1 point for percentages
    "Roughly 4% were reopened.",                           # 4.6%
])
def test_claims_without_matching_figures(s):
    bad(s, lang="de" if s.startswith("Zwanzig") else "en")


def test_roughly_5_percent_now_passes():
    ok("Roughly 5% were reopened.")


TARGETS = [Fact("sla_resolution", 86.9, "pct"), Fact("target.resolution", 90.0, "pct"),
           Fact("sla_resolution.P2", 75.0, "pct"), Fact("target.resolution.P2", 90.0, "pct"),
           Fact("sla_resolution.P1.num", 0, "count"), Fact("sla_resolution.P1.den", 2, "count"),
           Fact("target.resolution.P1", 95.0, "pct"),
           Fact("sla_resolution.P3", 90.5, "pct"), Fact("target.resolution.P3", 85.0, "pct")]


@pytest.mark.parametrize("s", [
    "Resolution SLA was 86.9%, above the 90% target.",
    "The P2 resolution SLA met its target.",
    "Every priority with a target met its resolution target.",   # P2 missed, P1 too few to say
    "P1 met its resolution target.",                              # 0 of 2: too few to say
    "P3 resolution SLA was 85%, above target.",                   # 85% is P3's target, not its figure
    "P4 met its resolution target.",                              # no P4 target is set
])
def test_target_claims(s):
    bad(s, TARGETS)


@pytest.mark.parametrize("s", [
    "Resolution SLA was 86.9%, below the 90% target.",
    "P2 resolution SLA met was 75.0%, below its target of 90%.",
    "P3 resolution SLA was 90.5%, above its target of 85%.",
    "Die Lösungs-SLA lag insgesamt bei 86,9 % und damit unter dem Ziel von 90 %.",
])
def test_true_target_claims_pass(s):
    ok(s, TARGETS, "de" if s.startswith("Die") else "en")


def test_every_priority_rule_sentence_is_true():
    """The rule sentences no longer say every priority met its target when one had too few tickets, and they
    compare the overall SLA with the overall target."""
    facts = {"service_levels": TARGETS}
    text = cm.rules_texts(facts, "en")["service_levels"]
    assert "Overall resolution SLA met was 86.9%, below the target of 90%." in text
    assert "P2 resolution SLA met was 75.0%, below its target of 90%." in text
    assert "P1 had too few tickets with a resolution SLA figure to compare with its target (2)." in text
    assert "Every priority" not in text
    ok_only = [Fact("sla_resolution.P2", 95.0, "pct"), Fact("target.resolution.P2", 90.0, "pct"),
               Fact("sla_resolution.P1.num", 0, "count"), Fact("sla_resolution.P1.den", 2, "count"),
               Fact("target.resolution.P1", 95.0, "pct")]
    text = cm.rules_texts({"service_levels": ok_only}, "en")["service_levels"]
    assert "The other priorities with a target met their resolution target." in text
    assert "Every priority" not in text
    for lang in ("en", "de"):
        cm.rules_texts({"service_levels": TARGETS}, lang)  # passes the check (raises otherwise)


def test_rate_printed_onto_the_target_gets_two_decimals():
    facts = [Fact("sla_resolution.P2", 89.96, "pct"), Fact("target.resolution.P2", 90.0, "pct")]
    text = cm.rules_texts({"service_levels": facts}, "en")["service_levels"]
    assert "P2 resolution SLA met was 89.96%, below its target of 90%." in text


@pytest.mark.parametrize("data,never,orgs", [
    ("Meier-Desk", ["Anna Meier"], []),
    ("anna.meier", ["Anna Meier"], []),
    ("Anna  Meier", ["Anna Meier"], []),
    ("A. Meier", ["Anna Meier"], []),
    ("Mueller support", ["Jonas Müller"], []),
    ("Acme_GmbH", [], ["ACME GmbH"]),
    ("Acme VPN", [], ["Acme GmbH"]),
    ("Acme GmbH", [], ["Acme GmbH"]),
    ("AcmeVPN", [], ["Acme"]),
    ("acme_vpn", [], ["Acme"]),
    ("brisenwerk2", [], ["Brisenwerk Industrie AG"]),
    ("Cafe", [], ["Café Lindenquell"]),
])
def test_prompt_leaks_catches_spellings(data, never, orgs):
    prompt = f"- Tickets opened, type {data}: 5"
    assert cm.prompt_leaks(prompt, never, orgs=orgs, data_texts=[data]), data


def test_prompt_leaks_ignores_fixed_prompt_words():
    """Names whose parts sit inside the fixed prompt words ("Level" in "levels", "section", "month" in "Monthington")
    must not stop every run: only the words that come from the data are searched inside longer words."""
    prompt = cm.build_prompt({"summary": [Fact("opened", 5, "count", "Tickets opened, this month")]}, "en")
    assert cm.prompt_leaks(prompt, ["Anna Levelt", "Jo Sectionson"], orgs=["Monthington AG"],
                           data_texts=["incident"]) == []
