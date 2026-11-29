"""More cases for servicebrief.numcheck, written from docs/number-check.md (tests/test_numcheck_agy.py has the rest).
All figures are made up."""
from __future__ import annotations

import pytest

from servicebrief.numcheck import Fact, check_sentence, split_sentences


def ok(sentence, facts, lang="en"):
    assert check_sentence(sentence, facts, lang) == [], sentence


def bad(sentence, facts, lang="en"):
    assert check_sentence(sentence, facts, lang) != [], sentence


COUNTS = [Fact("a", 498, "count"), Fact("b", 182, "count")]


# Rule 11: from / to direction
def test_rose_from_big_to_small_fails():
    bad("Open tickets rose from 498 to 182.", COUNTS)


def test_fell_from_big_to_small_passes():
    ok("Open tickets fell from 498 to 182.", COUNTS)


def test_no_direction_word_passes():
    ok("Open tickets went from 498 to 182.", COUNTS)


def test_fell_from_small_to_big_fails():
    bad("Open tickets fell from 182 to 498.", COUNTS)


def test_german_von_auf_direction():
    bad("Die offenen Tickets sind von 498 auf 182 gestiegen.", COUNTS, "de")
    ok("Die offenen Tickets sind von 498 auf 182 gesunken.", COUNTS, "de")


# Rule 1: float printing
@pytest.mark.parametrize("text", ["85.3%", "85.4%"])
def test_85_35_prints_either_way(text):
    ok(f"The SLA was {text}.", [Fact("s", 85.35, "pct")])


def test_85_rounds_up_for_85_6():
    bad("The SLA was 85%.", [Fact("s", 85.6, "pct")])


# Rule 3: written signs
def test_written_plus_count():
    ok("Opened was +97 on last month.", [Fact("c", 97, "count_change")])
    bad("Opened was +97 on last month.", [Fact("c", -97, "count_change")])


def test_written_minus_percent():
    ok("Opened was -7.4% on last month.", [Fact("c", -7.4, "change_pct")])
    bad("Opened was -7.4% on last month.", [Fact("c", 7.4, "change_pct")])


def test_unicode_minus_points():
    ok("The SLA was −2.4 points on last month.", [Fact("p", -2.4, "pts")])
    bad("The SLA was −2.4 points on last month.", [Fact("p", 2.4, "pts")])


@pytest.mark.parametrize("sentence", ["Tickets were up 0 on last month.", "Tickets were down 0 on last month.",
                                      "Tickets rose by 0 on last month."])
def test_signed_word_for_zero_change_fails(sentence):
    bad(sentence, [Fact("c", 0, "count_change")])


# German change after the number
def test_german_um_gesunken():
    s = "Die Quote ist um 2,4 Prozentpunkte gesunken."
    bad(s, [Fact("p", 2.4, "pts")], "de")
    ok(s, [Fact("p", -2.4, "pts")], "de")


def test_fell_by_points():
    s = "The SLA fell by 2.4 points."
    ok(s, [Fact("p", -2.4, "pts")])
    bad(s, [Fact("p", 2.4, "pts")])


# Rule 4 with direction
@pytest.mark.parametrize("value,passes", [(-100, True), (-98, True), (-90, False), (98, False)])
def test_down_about_100(value, passes):
    s = "Open tickets were down about 100."
    (ok if passes else bad)(s, [Fact("c", value, "count_change")])


# Rule 7: unreadable numbers
def test_english_1_41_unreadable():
    bad("A total of 1,41 tickets was opened.", [Fact("c", 1416, "count"), Fact("d", 141, "count")])


def test_german_3_7_unreadable():
    bad("Es gab 3.7 Tickets.", [Fact("c", 37, "count"), Fact("d", 3, "count")], "de")


# split_sentences
def test_no_split_after_abbreviations():
    assert split_sentences("It took ca. 5 hours. Then it closed.") == ["It took ca. 5 hours.", "Then it closed."]
    assert split_sentences("Es dauerte 5 Std. Danach war es fertig. Das war gut.", "de") == [
        "Es dauerte 5 Std. Danach war es fertig.", "Das war gut."]
    assert split_sentences("Probleme z.B. Login traten auf. Es blieb ruhig.", "de") == [
        "Probleme z.B. Login traten auf.", "Es blieb ruhig."]


def test_no_split_after_german_dates():
    assert split_sentences("Am 1. Oktober war es ruhig. Danach nicht.", "de") == ["Am 1. Oktober war es ruhig.",
                                                                                "Danach nicht."]
    assert split_sentences("Am 15.10. Danach war es ruhig. Gut.", "de") == ["Am 15.10. Danach war es ruhig.", "Gut."]


def test_split_at_newlines():
    assert split_sentences("First one.\nSecond one.") == ["First one.", "Second one."]


def test_no_split_inside_numbers():
    assert split_sentences("It was 85.3% and 1.416 tickets.") == ["It was 85.3% and 1.416 tickets."]


# Rule 5: inflected multiples
def test_doubles():
    bad("The volume doubles.", [Fact("c", 50, "change_pct")])
    ok("The volume doubles.", [Fact("c", 100, "change_pct")])


def test_verdoppelte():
    bad("Das Volumen verdoppelte sich.", [Fact("c", 50, "change_pct")], "de")
    ok("Das Volumen verdoppelte sich.", [Fact("c", 100, "change_pct")], "de")


# Rule 6: fractions
def test_one_third():
    ok("One third of the tickets were late.", [Fact("p", 33.3, "pct")])
    bad("One third of the tickets were late.", [Fact("p", 60.0, "pct")])


# Errors
def test_bad_language_raises():
    with pytest.raises(ValueError):
        check_sentence("Hello.", [], "fr")


def test_unknown_fact_unit_raises():
    with pytest.raises(ValueError):
        check_sentence("Hello.", [Fact("x", 1, "bogus")])


# Rule 8: years
def test_2026_tickets_is_a_number():
    ok("2026 tickets were opened.", [Fact("c", 2026, "count")])
    bad("2026 tickets were opened.", [Fact("c", 1416, "count")])


def test_in_2026_is_ignored():
    ok("In 2026 the team was busy.", [])
