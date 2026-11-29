"""Adversarial pytest suite for servicebrief.numcheck (Step 10, written from docs/number-check.md)."""

from __future__ import annotations

import pytest

from servicebrief.numcheck import CheckResult, Fact, check_sentence, check_text


def _assert_outcome(reasons: list[str], should_pass: bool) -> None:
    assert isinstance(reasons, list)
    if should_pass:
        assert reasons == []
    else:
        assert len(reasons) >= 1
        assert all(isinstance(r, str) and r.strip() for r in reasons)


# ---------------------------------------------------------------------------
# 1. Wrong numbers and wrong units (Rules 1 & 2) - 16 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "should_pass"),
    [
        ("1,416 tickets were opened.", [Fact("opened", 1416, "count")], True),
        ("1,417 tickets were opened.", [Fact("opened", 1416, "count")], False),
        ("1,415 tickets were opened.", [Fact("opened", 1416, "count")], False),
        # Rule 1: whole counts must be exact unless an approximation word is used.
        ("1,400 tickets were opened.", [Fact("opened", 1416, "count")], False),
        ("0 breaches occurred.", [Fact("breaches", 1, "count")], False),
        ("Resolution SLA met was 85.4%.", [Fact("sla", 85.3125, "pct")], False),
        ("Resolution SLA met was 85.2%.", [Fact("sla", 85.3125, "pct")], False),
        (
            "There were 42 escalations.",
            [Fact("opened", 1416, "count"), Fact("sla", 85.3125, "pct")],
            False,
        ),
        ("There were 5 incidents.", [], False),
        # Rule 1: every number in the sentence must match a fact, not just the first.
        (
            "Of 1,416 tickets opened, 209 breached SLA.",
            [Fact("opened", 1416, "count"), Fact("breached", 208, "count")],
            False,
        ),
        # Rule 2: '%' matches pct or change_pct only, never count.
        ("1,416% of tickets were logged.", [Fact("opened", 1416, "count")], False),
        # Rule 2: '%' must fail even when a count has a plausible-looking 0-100 value.
        ("85% of tickets were logged.", [Fact("opened", 85, "count")], False),
        # Rule 2: 'days' matches days facts only, never hours.
        ("Median resolution took 12.5 days.", [Fact("med_res", 12.46, "hours")], False),
        # Rule 2: 'hours' matches hours facts only, never days.
        ("Team sickness totalled 3 hours.", [Fact("sick", 3, "days")], False),
        # Rule 2: 'percentage points' matches pts facts only, never pct.
        ("Resolution SLA stood at 85.3 percentage points.", [Fact("sla", 85.3, "pct")], False),
        # Rule 2: a number without '%'/percent/Prozent cannot match a pct fact.
        ("Resolution SLA reached 85.3 this month.", [Fact("sla", 85.3, "pct")], False),
    ],
)
def test_wrong_numbers_and_units(
    sentence: str, facts: list[Fact], should_pass: bool
) -> None:
    _assert_outcome(check_sentence(sentence, facts), should_pass)


# ---------------------------------------------------------------------------
# 2. Rounding and half-way ties (Rule 1) - 14 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "should_pass"),
    [
        ("Resolution SLA met was 85.3%.", [Fact("sla", 85.3125, "pct")], True),
        ("Resolution SLA met was 85%.", [Fact("sla", 85.3125, "pct")], True),
        ("Resolution SLA met was 85.31%.", [Fact("sla", 85.3125, "pct")], True),
        ("Median resolution was 12.5 hours.", [Fact("med_res", 12.46, "hours")], True),
        ("Median resolution was 12 hours.", [Fact("med_res", 12.46, "hours")], True),
        ("Resolution SLA met was 86%.", [Fact("sla", 85.6, "pct")], True),
        ("Resolution SLA met was 85%.", [Fact("sla", 85.6, "pct")], False),
        ("Median resolution was 12.4 hours.", [Fact("med_res", 12.46, "hours")], False),
        ("Resolution SLA met was 85.32%.", [Fact("sla", 85.3125, "pct")], False),
        # Rule 1: both round-half-up (85.3) and round-half-even (85.2) are accepted for 85.25.
        ("Resolution SLA met was 85.3%.", [Fact("sla", 85.25, "pct")], True),
        ("Resolution SLA met was 85.2%.", [Fact("sla", 85.25, "pct")], True),
        # Rule 1: for 84.5, round-half-up gives 85 and round-half-even gives 84.
        ("Resolution SLA met was 85%.", [Fact("sla", 84.5, "pct")], True),
        ("Resolution SLA met was 84%.", [Fact("sla", 84.5, "pct")], True),
        # Rule 1: for 85.5, BOTH round-half-up and round-half-even give 86, so 85% fails.
        ("Resolution SLA met was 85%.", [Fact("sla", 85.5, "pct")], False),
    ],
)
def test_rounding(sentence: str, facts: list[Fact], should_pass: bool) -> None:
    _assert_outcome(check_sentence(sentence, facts), should_pass)


# ---------------------------------------------------------------------------
# 3. Direction, unsigned 'by'/'um', and 'to'/'from'/'auf' levels (Rules 2 & 3) - 22 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "lang", "should_pass"),
    [
        ("Resolution SLA was down 2.4 points.", [Fact("sla_chg", 2.4, "pts")], "en", False),
        ("Resolution SLA was down 2.4 points.", [Fact("sla_chg", -2.4, "pts")], "en", True),
        ("Resolution SLA rose 2.4 points.", [Fact("sla_chg", -2.4, "pts")], "en", False),
        ("Ticket volume went up 7%.", [Fact("opened_chg", -7.36, "change_pct")], "en", False),
        ("Ticket volume went up 7%.", [Fact("opened_chg", 7.36, "change_pct")], "en", True),
        ("Ticket volume dropped 7.4%.", [Fact("opened_chg", 7.36, "change_pct")], "en", False),
        # Rule 3: 'more' after the number+unit marks a positive change.
        ("7% more tickets were opened.", [Fact("opened_chg", 7.36, "change_pct")], "en", True),
        ("There were 97 fewer tickets opened.", [Fact("opened_chg", 97, "count_change")], "en", False),
        ("There were 97 fewer tickets opened.", [Fact("opened_chg", -97, "count_change")], "en", True),
        ("There were 97 more tickets opened.", [Fact("opened_chg", -97, "count_change")], "en", False),
        ("SLA was 2.4 points higher than last month.", [Fact("sla_chg", -2.4, "pts")], "en", False),
        ("SLA was 2.4 points lower than last month.", [Fact("sla_chg", 2.4, "pts")], "en", False),
        # Rule 3: 'by' carries no sign, so both +2.4 and -2.4 pass.
        ("Resolution SLA changed by 2.4 points.", [Fact("sla_chg", 2.4, "pts")], "en", True),
        ("Resolution SLA changed by 2.4 points.", [Fact("sla_chg", -2.4, "pts")], "en", True),
        # Rule 3: German 'um' carries no sign.
        (
            "Die SLA-Quote veränderte sich um 2,4 Prozentpunkte.",
            [Fact("sla_chg", -2.4, "pts")],
            "de",
            True,
        ),
        # Rule 3: German 'niedriger' after the number+unit carries a minus sign.
        (
            "Die SLA-Quote lag 2,4 Prozentpunkte niedriger.",
            [Fact("sla_chg", 2.4, "pts")],
            "de",
            False,
        ),
        # Rule 3: 'to' makes 85.3% a level even after 'rose'.
        ("Resolution SLA rose to 85.3%.", [Fact("sla", 85.3125, "pct")], "en", True),
        # Rules 2 & 3: 'to 85.3%' is a level and must match pct, not change_pct.
        ("Resolution SLA rose to 85.3%.", [Fact("sla_chg", 85.3, "change_pct")], "en", False),
        # Rule 3: both 'from' and 'to' introduce levels.
        (
            "Resolution SLA fell from 87.7% to 85.3%.",
            [Fact("prev", 87.7, "pct"), Fact("curr", 85.3, "pct")],
            "en",
            True,
        ),
        # Rules 2 & 3: 'from'/'to' percentages cannot match change_pct facts.
        (
            "Resolution SLA fell from 87.7% to 85.3%.",
            [Fact("c1", -87.7, "change_pct"), Fact("c2", -85.3, "change_pct")],
            "en",
            False,
        ),
        # Rule 3: German 'auf' makes 85,3 % a level.
        ("Die SLA-Quote sank auf 85,3 %.", [Fact("sla", 85.3, "pct")], "de", True),
        # Rule 3: a change ('rose 1,416') matches only change facts, never a plain count.
        ("Ticket volume rose 1,416 this month.", [Fact("opened", 1416, "count")], "en", False),
    ],
)
def test_direction_and_levels(
    sentence: str, facts: list[Fact], lang: str, should_pass: bool
) -> None:
    _assert_outcome(check_sentence(sentence, facts, lang=lang), should_pass)


# ---------------------------------------------------------------------------
# 4. German and English number formats (Rule 7) - 16 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "lang", "should_pass"),
    [
        ("Im Oktober wurden 1.416 Tickets eröffnet.", [Fact("opened", 1416, "count")], "de", True),
        ("Im Oktober wurden 1'416 Tickets eröffnet.", [Fact("opened", 1416, "count")], "de", True),
        (
            "Im Oktober wurden 1\u2019416 Tickets eröffnet.",
            [Fact("opened", 1416, "count")],
            "de",
            True,
        ),
        ("Im Oktober wurden 1 416 Tickets eröffnet.", [Fact("opened", 1416, "count")], "de", True),
        (
            "Im Oktober wurden 1\u00a0416 Tickets eröffnet.",
            [Fact("opened", 1416, "count")],
            "de",
            True,
        ),
        (
            "Im Oktober wurden 1\u202f416 Tickets eröffnet.",
            [Fact("opened", 1416, "count")],
            "de",
            True,
        ),
        ("Die Lösungsquote betrug 85,3 %.", [Fact("sla", 85.3125, "pct")], "de", True),
        ("Die Lösungsquote betrug 85,3%.", [Fact("sla", 85.3125, "pct")], "de", True),
        (
            "Die Quote ist um 2,4 Prozentpunkte gesunken.",
            [Fact("sla_chg", -2.4, "pts")],
            "de",
            True,
        ),
        # Rule 7: in German, '1,416' is 1.416 (decimal comma), not the count 1416.
        ("Im Oktober wurden 1,416 Tickets eröffnet.", [Fact("opened", 1416, "count")], "de", False),
        # Rule 7: '1,416' in German does match an exact decimal fact of 1.416.
        ("Die mittlere Dauer lag bei 1,416 Stunden.", [Fact("med_h", 1.416, "hours")], "de", True),
        # Rule 7: '14.16' has only 2 digits after '.', so it cannot be read as 1416 in German.
        ("Im Oktober wurden 14.16 Tickets eröffnet.", [Fact("opened", 1416, "count")], "de", False),
        # Rule 7: in English, '1.416' is a decimal and must not be read as 1416.
        ("In October, 1.416 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        # Rule 7: '14,16' is not a valid 3-digit comma group for 1416 in English.
        ("In October, 14,16 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        # Rule 7: Swiss apostrophes (straight and curly) are accepted in both languages.
        (
            "In October, 1'416 tickets and 1\u2019416 calls were logged.",
            [Fact("opened", 1416, "count")],
            "en",
            True,
        ),
        # Rule 7: Unicode minus sign U+2212 ('−2.4') is accepted.
        ("SLA change was \u22122.4 points.", [Fact("sla_chg", -2.4, "pts")], "en", True),
    ],
)
def test_number_formats_de_and_en(
    sentence: str, facts: list[Fact], lang: str, should_pass: bool
) -> None:
    _assert_outcome(check_sentence(sentence, facts, lang=lang), should_pass)


# ---------------------------------------------------------------------------
# 5. Approximation words (Rule 4) - 22 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "lang", "should_pass"),
    [
        ("About 1,400 tickets were opened.", [Fact("opened", 1416, "count")], "en", True),
        ("Roughly 1,450 tickets were opened.", [Fact("opened", 1416, "count")], "en", True),
        ("About 1,300 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        ("Rund 1.400 Tickets wurden eröffnet.", [Fact("opened", 1416, "count")], "de", True),
        ("Etwa 1.300 Tickets wurden eröffnet.", [Fact("opened", 1416, "count")], "de", False),
        ("Over 1,400 tickets were opened.", [Fact("opened", 1416, "count")], "en", True),
        ("More than 1,350 tickets were opened.", [Fact("opened", 1416, "count")], "en", True),
        ("Over 1,500 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        # Rule 4: over-type requires the fact to be strictly above the written number.
        ("Over 1,416 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        # Rule 4: over-type still requires the fact to be within 10% (+41.6% fails).
        ("Over 1,000 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        ("Über 1.400 Tickets wurden eröffnet.", [Fact("opened", 1416, "count")], "de", True),
        ("Under 1,500 tickets were opened.", [Fact("opened", 1416, "count")], "en", True),
        ("Fewer than 1,500 tickets were opened.", [Fact("opened", 1416, "count")], "en", True),
        ("Under 1,400 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        # Rule 4: under-type requires the fact to be strictly below the written number.
        ("Under 1,416 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        # Rule 4: under-type requires the fact to be within 10%.
        ("Under 2,000 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        ("Almost 1,450 tickets were opened.", [Fact("opened", 1416, "count")], "en", True),
        # Rule 4: almost-type explicitly allows fact <= number ("below the number (or equal)").
        ("Nearly 1,416 tickets were opened.", [Fact("opened", 1416, "count")], "en", True),
        ("Almost 1,500 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        # Rule 4: almost-type requires fact <= number; 1416 is above 1400 so it fails.
        ("Almost 1,400 tickets were opened.", [Fact("opened", 1416, "count")], "en", False),
        ("Knapp 1.450 Tickets wurden eröffnet.", [Fact("opened", 1416, "count")], "de", True),
        ("Fast 1.500 Tickets wurden eröffnet.", [Fact("opened", 1416, "count")], "de", False),
    ],
)
def test_approximations(
    sentence: str, facts: list[Fact], lang: str, should_pass: bool
) -> None:
    _assert_outcome(check_sentence(sentence, facts, lang=lang), should_pass)


# ---------------------------------------------------------------------------
# 6. Multiples (Rule 5) - 13 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "lang", "should_pass"),
    [
        ("P1 incidents doubled this month.", [Fact("p1_chg", 100.0, "change_pct")], "en", True),
        # Rule 5: 'doubled' accepts change_pct between +90 and +110.
        ("P1 incidents doubled this month.", [Fact("p1_chg", 95.0, "change_pct")], "en", True),
        ("P1 incidents doubled this month.", [Fact("p1_chg", 40.0, "change_pct")], "en", False),
        ("P1 incidents doubled this month.", [Fact("p1_chg", -100.0, "change_pct")], "en", False),
        # Rule 5: multiples require a change_pct fact, not count_change.
        ("P1 incidents doubled this month.", [Fact("p1_chg", 100, "count_change")], "en", False),
        ("There were twice as many escalations.", [Fact("esc_chg", 103.0, "change_pct")], "en", True),
        ("Escalations tripled this month.", [Fact("esc_chg", 200.0, "change_pct")], "en", True),
        ("Escalations tripled this month.", [Fact("esc_chg", 150.0, "change_pct")], "en", False),
        ("Open backlog halved this month.", [Fact("bl_chg", -50.0, "change_pct")], "en", True),
        ("Open backlog halved this month.", [Fact("bl_chg", 50.0, "change_pct")], "en", False),
        ("Open backlog halved this month.", [Fact("bl_chg", -30.0, "change_pct")], "en", False),
        (
            "Die P1-Tickets haben sich verdoppelt.",
            [Fact("p1_chg", 100.0, "change_pct")],
            "de",
            True,
        ),
        (
            "Die P1-Tickets haben sich verdoppelt.",
            [Fact("p1_chg", 40.0, "change_pct")],
            "de",
            False,
        ),
    ],
)
def test_multiples(
    sentence: str, facts: list[Fact], lang: str, should_pass: bool
) -> None:
    _assert_outcome(check_sentence(sentence, facts, lang=lang), should_pass)


# ---------------------------------------------------------------------------
# 7. Number words and fractions (Rule 6) - 17 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "lang", "should_pass"),
    [
        (
            "Two of the four priorities missed target.",
            [Fact("missed", 2, "count"), Fact("prios", 4, "count")],
            "en",
            True,
        ),
        (
            "Two of the four priorities missed target.",
            [Fact("missed", 3, "count"), Fact("prios", 4, "count")],
            "en",
            False,
        ),
        ("Twelve tickets were reopened.", [Fact("reopened", 11, "count")], "en", False),
        ("Twelve tickets were reopened.", [Fact("reopened", 12, "count")], "en", True),
        ("Three days of sickness were recorded.", [Fact("sick", 3, "days")], "en", True),
        # Rules 2 & 6: number words are matched like plain numbers, respecting unit 'days'.
        ("Three days of sickness were recorded.", [Fact("sick", 3, "hours")], "en", False),
        # Rule 6: 'one', 'ein', 'eins' are not checked.
        ("One priority missed its target.", [], "en", True),
        ("Ein Ticket blieb offen.", [], "de", True),
        (
            "Drei der vier Ziele wurden erreicht.",
            [Fact("ok", 3, "count"), Fact("prios", 4, "count")],
            "de",
            True,
        ),
        ("Zwölf Tickets wurden neu eröffnet.", [Fact("reopened", 11, "count")], "de", False),
        ("Half of tickets were resolved on first contact.", [Fact("fcr", 50.2, "pct")], "en", True),
        ("Half of tickets were resolved on first contact.", [Fact("fcr", 44.0, "pct")], "en", False),
        # Rule 6: 'half' requires a pct fact within 3 points of 50, never a count of 50.
        ("Half of tickets were resolved on first contact.", [Fact("fcr", 50, "count")], "en", False),
        ("A third of tickets needed reassignment.", [Fact("r", 34.5, "pct")], "en", True),
        ("A quarter of incidents were P2.", [Fact("p2", 29.5, "pct")], "en", False),
        # Rules 6 & 8: 'Ein' and 'P3' are ignored; 'vier' inside 'Viertel' must not look for 4.
        ("Ein Viertel der Tickets war P3.", [Fact("p3", 24.0, "pct")], "de", True),
        # Rule 6: substrings ('two' in Network, 'ten' in maintenance/often/attention, 'eight' in heightened) are not numbers.
        ("Network maintenance often heightened team attention.", [], "en", True),
    ],
)
def test_number_words_and_fractions(
    sentence: str, facts: list[Fact], lang: str, should_pass: bool
) -> None:
    _assert_outcome(check_sentence(sentence, facts, lang=lang), should_pass)


# ---------------------------------------------------------------------------
# 8. Ignored tokens and allowed_phrases (Rule 8) - 14 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "lang", "allowed", "should_pass"),
    [
        ("P1, P2, P3 and P4 queues met their targets.", [], "en", (), True),
        ("See Figure 3 and Table 2 for the breakdown.", [], "en", (), True),
        ("Siehe Abbildung 3 und Tabelle 2 für Details.", [], "de", (), True),
        ("Volume in October 2026 matched 2026-10 and 10/2026.", [], "en", (), True),
        ("Die Zahlen im Oktober 2026 blieben ruhig.", [], "de", (), True),
        ("Trends across 2025 and 2026 stayed consistent.", [], "en", (), True),
        ("Critical systems have 24x7 and 24/7 cover.", [], "en", (), True),
        (
            "Tickets in over 30 days and 1-3 days are checked Mon-Fri 08:00-18:00.",
            [],
            "en",
            ("over 30 days", "1-3 days", "Mon-Fri 08:00-18:00"),
            True,
        ),
        # Rule 8: 'over 30 days' fails when not passed in allowed_phrases and no fact matches.
        ("Tickets in over 30 days were reviewed.", [], "en", (), False),
        # Rules 1 & 8: an allowed phrase must not mask an unrelated wrong number in the sentence.
        (
            "In the over 30 days bucket, 99 tickets remain.",
            [Fact("old", 12, "count")],
            "en",
            ("over 30 days",),
            False,
        ),
        # Rule 8: a 4-digit number WITH a thousands separator is NOT an ignored year.
        ("2,026 were opened.", [], "en", (), False),
        # Rule 8: a 4-digit number followed by a unit ('hours') is NOT an ignored year.
        ("2026 hours were booked.", [], "en", (), False),
        # Rule 8: a 4-digit number followed by '%' is NOT an ignored year.
        ("2026% of quota was reached.", [], "en", (), False),
        # Rule 8: 4-digit years are ignored only in 1990-2099; 1850 must be checked and fail.
        ("1850 requests were archived.", [], "en", (), False),
    ],
)
def test_ignored_items_and_allowed_phrases(
    sentence: str,
    facts: list[Fact],
    lang: str,
    allowed: tuple[str, ...],
    should_pass: bool,
) -> None:
    _assert_outcome(
        check_sentence(sentence, facts, lang=lang, allowed_phrases=allowed),
        should_pass,
    )


# ---------------------------------------------------------------------------
# 9. Day dates are flagged even if numbers match facts (Rule 9) - 8 cases
# ---------------------------------------------------------------------------

_DECOY_DATE_FACTS = [
    Fact("c15", 15, "count"),
    Fact("c10", 10, "count"),
    Fact("c1", 1, "count"),
]


@pytest.mark.parametrize(
    ("sentence", "lang"),
    [
        ("An outage occurred on 15 October.", "en"),
        ("Deployment on October 15 caused extra tickets.", "en"),
        ("Calls peaked on the 15th of the month.", "en"),
        ("Service degraded on 15.10.2026.", "en"),
        ("Am 15.10. kam es zu Verzögerungen.", "de"),
        ("Tickets spiked on 2026-10-15.", "en"),
        ("Maintenance ran on 15/10/2026.", "en"),
        ("Am 1. Oktober fiel ein Server aus.", "de"),
    ],
)
def test_dates_flagged(sentence: str, lang: str) -> None:
    # Rule 9: day dates fail even when 1, 10, 15 happen to exist as count facts.
    _assert_outcome(check_sentence(sentence, _DECOY_DATE_FACTS, lang=lang), False)


# ---------------------------------------------------------------------------
# 10. Measure and direction without numbers (Rule 10) - 8 cases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("sentence", "facts", "should_pass"),
    [
        (
            "Fewer tickets were opened than last month.",
            [Fact("opened.change", 97, "count_change")],
            False,
        ),
        (
            "Fewer tickets were opened than last month.",
            [Fact("opened.change", -97, "count_change")],
            True,
        ),
        (
            "More tickets were opened than last month.",
            [Fact("opened.change", -97, "count_change")],
            False,
        ),
        (
            "More tickets were opened than last month.",
            [Fact("opened.change", 97, "count_change")],
            True,
        ),
        (
            "Opened tickets rose compared with September.",
            [Fact("opened.change", -97, "count_change")],
            False,
        ),
        # Rule 10 (changed after the checker review, Step 10): each part of the sentence ("..., while ...") is
        # checked on its own, so "Opened tickets rose" is wrong when opened fell, even with a second measure named.
        # (AGY wrote this case as passing under the first version of the rule.)
        (
            "Opened tickets rose while resolved tickets fell.",
            [Fact("opened.change", -97, "count_change")],
            False,
        ),
        (
            "Opened tickets fell while resolved tickets rose.",
            [Fact("opened.change", -97, "count_change")],
            True,
        ),
        # Known limits: 'improved' and 'worsened' are not given a sign.
        (
            "Resolution SLA improved compared with September.",
            [Fact("opened.change", -97, "count_change")],
            True,
        ),
        # Spec: a sentence without numbers and without a checkable direction is kept.
        ("Ticket handling remained steady throughout the month.", [], True),
    ],
)
def test_measure_direction(
    sentence: str, facts: list[Fact], should_pass: bool
) -> None:
    _assert_outcome(check_sentence(sentence, facts), should_pass)


# ---------------------------------------------------------------------------
# 11. check_text splitting, filtering, and API contract - 8 tests
# ---------------------------------------------------------------------------

def test_check_text_middle_sentence_removed() -> None:
    s1 = "1,416 tickets were opened in October 2026."
    s2 = "Resolution SLA reached 99.9%."
    s3 = "Median resolution was 12.5 hours."
    facts = [
        Fact("opened", 1416, "count"),
        Fact("sla", 85.3125, "pct"),
        Fact("med_h", 12.46, "hours"),
    ]
    res = check_text(f"{s1} {s2} {s3}", facts)
    assert isinstance(res, CheckResult)
    assert res.kept == f"{s1} {s3}"
    assert len(res.removed) == 1
    removed_sentence, reasons = res.removed[0]
    assert removed_sentence == s2
    _assert_outcome(reasons, False)


def test_check_text_english_decimal_never_split() -> None:
    text = "Resolution SLA was 85.3% in October 2026. Median resolution took 12.5 hours."
    facts = [Fact("sla", 85.3125, "pct"), Fact("med_h", 12.46, "hours")]
    res = check_text(text, facts, lang="en")
    assert res.kept == text
    assert res.removed == []


def test_check_text_german_thousands_dot_never_split() -> None:
    s1 = "Im Oktober wurden 1.416 Tickets eröffnet."
    s2 = "Davon waren 1,416 Tickets kritisch."
    s3 = "Die Quote lag bei 85,3 %."
    facts = [Fact("opened", 1416, "count"), Fact("sla", 85.3125, "pct")]
    res = check_text(f"{s1} {s2} {s3}", facts, lang="de")
    assert res.kept == f"{s1} {s3}"
    assert len(res.removed) == 1
    assert res.removed[0][0] == s2
    _assert_outcome(res.removed[0][1], False)


def test_check_text_question_and_exclamation_boundaries() -> None:
    s1 = "Did P1 incidents double?"
    s2 = "Escalations jumped 999%!"
    s3 = "Median resolution was 12.5 hours."
    facts = [Fact("p1_chg", 100.0, "change_pct"), Fact("med_h", 12.46, "hours")]
    res = check_text(f"{s1} {s2} {s3}", facts)
    assert res.kept == f"{s1} {s3}"
    assert len(res.removed) == 1
    assert res.removed[0][0] == s2
    _assert_outcome(res.removed[0][1], False)


def test_check_text_all_sentences_removed() -> None:
    s1 = "There were 999 escalations."
    s2 = "An outage occurred on 15 October."
    res = check_text(f"{s1} {s2}", [Fact("opened", 1416, "count")])
    assert res.kept == ""
    assert [s for s, _ in res.removed] == [s1, s2]
    for _, reasons in res.removed:
        _assert_outcome(reasons, False)


def test_check_text_forwards_allowed_phrases() -> None:
    s1 = "Backlog in over 30 days is reviewed Mon-Fri 08:00-18:00."
    s2 = "There were 500 breaches."
    s3 = "1,416 tickets were opened."
    res = check_text(
        f"{s1} {s2} {s3}",
        [Fact("opened", 1416, "count")],
        allowed_phrases=["over 30 days", "Mon-Fri 08:00-18:00"],
    )
    assert res.kept == f"{s1} {s3}"
    assert len(res.removed) == 1
    assert res.removed[0][0] == s2


def test_check_text_empty_string() -> None:
    res = check_text("", [Fact("opened", 1416, "count")])
    assert res.kept == ""
    assert res.removed == []


def test_fact_optional_label() -> None:
    facts = [
        Fact("opened", 1416, "count", label="Opened tickets"),
        Fact("sla", 85.3125, "pct", "Resolution SLA"),
    ]
    assert check_sentence("1,416 tickets were opened and 85.3% met SLA.", facts) == []
