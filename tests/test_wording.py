"""The report language (Step 13): servicebrief/wording.py and the German list in wording_de.py."""
from __future__ import annotations

import re

import pytest

from servicebrief import wording
from servicebrief.wording import english_texts, num, tr


def test_english_is_given_back_unchanged():
    for text in english_texts():
        assert tr(text, "en") == text
    assert tr("not in any list", "en") == "not in any list"


def test_every_english_text_has_its_german_and_nothing_else():
    from servicebrief.wording_de import DE
    texts = english_texts()
    assert len(texts) > 150
    missing = sorted(texts - set(DE))
    extra = sorted(set(DE) - texts)
    assert missing == [], f"no German for: {missing}"
    assert extra == [], f"German for texts the code does not use: {extra}"


def test_german_keeps_every_field_and_writes_ss():
    from servicebrief.wording_de import DE
    for en, de in DE.items():
        fields = lambda t: sorted(re.findall(r"\{(\w*)\}", t))  # noqa: E731
        assert fields(de) == fields(en), (en, de)
        assert "ß" not in de, de
        assert de.strip(), en
        assert de.startswith(" ") == en.startswith(" ") and de.endswith(" ") == en.endswith(" "), (en, de)
        assert not re.search(r"(?<![-\w])(du|dein|deine|dich|dir)\b", de), de  # formal: "Sie", never "du"


def test_unknown_text_stops_in_german():
    with pytest.raises(KeyError, match="no German wording"):
        tr("a text nobody translated", "de")


def test_unknown_language_stops():
    with pytest.raises(ValueError):
        tr("Summary", "fr")
    with pytest.raises(ValueError):
        num("1,416", "fr")


@pytest.mark.parametrize("en, de", [("1,416", "1.416"), ("85.3%", "85,3 %"), ("+2.5", "+2,5"),
                                    ("-1,204.25", "-1.204,25"), ("0", "0"), ("100.0%", "100,0 %")])
def test_numbers(en, de):
    assert num(en, "en") == en
    assert num(en, "de") == de


def test_month_and_day_names():
    assert wording.month_name(3, "de") == "März"
    assert wording.month_name(12, "en") == "December"
    assert wording.DAYS["de"][:5] == ("Mo", "Di", "Mi", "Do", "Fr")


def test_report_helpers_in_german():
    from servicebrief import report
    from servicebrief.figures import describe_rate
    assert report.month_in_words("2026-03", "de") == "März 2026"
    assert report.fmt_count(1416, "de") == "1.416"
    assert report.fmt_booked(1204.25, "de") == "1.204,25"
    assert report.change_count(10, 12, "de") == "-2"
    assert report.target_text(0.955, "de") == "95,5 %"
    assert report.duration_text(5400, "de") == "1,5 h"
    rate = {"num": 35, "den": 40, "blank": 0}
    assert describe_rate(rate, "en") == "87.5% (35 of 40)"
    assert describe_rate(rate, "de").startswith("87,5 % (35 ")
    assert report.fmt_count(None, "de") == tr("not provided", "de")


def test_number_check_reads_the_german_age_group():
    from servicebrief import commentary, numcheck
    from servicebrief.numcheck import Fact
    facts = [Fact("ageing.over 30 days", 4, "count", "Open tickets, age over 30 days"),
             Fact("backlog_end", 27, "count", "Open tickets at month end, this month")]
    allowed = commentary.allowed_phrases(None, "de")
    good = numcheck.check_text("4 offene Tickets sind in der ältesten Altersgruppe (über 30 Tage).", facts, "de", allowed)
    assert good.removed == []
    bad = numcheck.check_text("9 offene Tickets sind in der ältesten Altersgruppe (über 30 Tage).", facts, "de",
                              allowed)
    assert len(bad.removed) == 1
    # Known limit, the same in English: "27 open tickets ... (over 30 days)" passes, because 27 is the month-end
    # figure of the same measure group (open tickets). Not changed in Step 13.


def test_ticket_types_and_channels_in_german():
    from servicebrief import numcheck
    from servicebrief.numcheck import Fact
    from servicebrief.wording import data_name
    assert data_name("incident", "en") == "incident"
    assert data_name("walk-in", "de") == "Vor Ort"
    assert data_name("Some custom value", "de") == "Some custom value"  # data stays as it is
    facts = [Fact("opened.channel.walk-in", 12, "count", "Tickets opened, channel walk-in"),
             Fact("opened.channel.portal", 30, "count", "Tickets opened, channel portal")]
    ok = numcheck.check_text("Häufigster Kanal war Portal (30 Tickets).", facts, "de")
    assert ok.removed == []
    wrong = numcheck.check_text("Häufigster Kanal war Vor Ort (30 Tickets).", facts, "de")
    assert len(wrong.removed) == 1


def test_german_plural_of_a_type_names_it():
    """Checker's case: "Es gab 543 Anfragen." was removed although 543 is the request count."""
    from servicebrief import numcheck
    from servicebrief.numcheck import Fact
    facts = [Fact("opened.type.request", 543, "count", "Tickets opened, type request"),
             Fact("opened.channel.phone", 339, "count", "Tickets opened, channel phone")]
    assert numcheck.check_text("Es gab 543 Anfragen.", facts, "de").removed == []
    assert len(numcheck.check_text("Es gab 339 Anfragen.", facts, "de").removed) == 1
