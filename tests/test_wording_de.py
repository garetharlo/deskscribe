"""Tests for servicebrief.wording_de (German wording, fact labels, reasons and system prompt)."""
from __future__ import annotations

import re
from string import Formatter

import pytest

from servicebrief import facts, wording
from servicebrief.sla_settings import PriorityRule, SlaSettings
from servicebrief.wording_de import DE, SYSTEM_DE, label_de, reason_de


def _fields(template: str) -> list[str]:
    return sorted(name for _lit, name, _spec, _conv in Formatter().parse(template) if name is not None)


def _full_figures(
    *,
    opened: int,
    resolved: int,
    backlog_start: int,
    backlog_end: int,
    median_hours: float,
) -> dict:
    return {
        "opened": opened,
        "resolved": resolved,
        "backlog_start": backlog_start,
        "backlog_end": backlog_end,
        "sla_resolution": {"num": 36, "den": 40, "blank": 0},
        "sla_response": {"num": 38, "den": 40, "blank": 0},
        "fcr": {"num": 28, "den": 40, "blank": 0},
        "reopened": {"num": 2, "den": 40, "blank": 0},
        "reassigned": {"num": 10, "den": 40, "blank": 0},
        "resolution_hours": {"n": 40, "median": median_hours, "mean": median_hours + 0.5, "blank": 0},
        "opened_by_priority": {"P1": 3, "P2": 10, "P3": 22, "P4": 10},
        "opened_by_type": {"Incident": 30, "Service Request": 15},
        "opened_by_channel": {"Email": 20, "Portal": 25},
        "sla_resolution_by_priority": {
            "P1": {"num": 3, "den": 3, "blank": 0},
            "P2": {"num": 9, "den": 10, "blank": 0},
            "P3": {"num": 18, "den": 20, "blank": 0},
            "P4": {"num": 6, "den": 7, "blank": 0},
        },
        "sla_response_by_priority": {
            "P1": {"num": 3, "den": 3, "blank": 0},
            "P2": {"num": 10, "den": 10, "blank": 0},
            "P3": {"num": 19, "den": 20, "blank": 0},
            "P4": {"num": 6, "den": 7, "blank": 0},
        },
        "backlog_ageing": {
            "under 1 day": 6,
            "1-3 days": 5,
            "3-7 days": 4,
            "7-30 days": 7,
            "over 30 days": 3,
        },
    }


def _full_facts():
    cur = _full_figures(opened=45, resolved=40, backlog_start=20, backlog_end=25, median_hours=3.5)
    prev = _full_figures(opened=40, resolved=38, backlog_start=18, backlog_end=20, median_hours=4.0)
    sla = SlaSettings(
        client="Musterfirma AG",
        workdays=(0, 1, 2, 3, 4),
        day_start=8 * 3600,
        day_end=18 * 3600,
        holidays=frozenset(),
        holiday_years=frozenset({2026}),
        priorities={
            "P1": PriorityRule(900, 14400, "24x7", 0.95, 0.95),
            "P2": PriorityRule(1800, 28800, "business", 0.90, 0.90),
            "P3": PriorityRule(14400, 86400, "business", 0.90, 0.85),
            "P4": PriorityRule(28800, 144000, "business", 0.85, 0.80),
        },
        resolution_target=0.90,
        response_target=0.92,
    )
    hours = {
        "by_team": {"Service Desk": {"booked_hours": 120.0}},
        "booked_hours": 120.0,
        "planned_hours": 115.0,
        "overtime_hours": 5.0,
        "vacation_days": 2.0,
        "sick_days": 1.0,
        "holiday_days": 1.0,
    }
    year = {
        "months": {"2026-01": None, "2026-02": prev, "2026-03": cur},
        "totals": {
            "months_with_figures": 2,
            "months_without": ["2026-01"],
            "opened": 85,
            "resolved": 78,
            "sla_resolution": {"num": 68, "den": 78, "blank": 0},
            "sla_response": {"num": 72, "den": 78, "blank": 0},
        },
    }
    return facts.build_facts(cur, prev, sla=sla, hours=hours, year=year)


# ----------------------------------------------------------------------------------------------------------------
# DE dictionary checks

def test_de_matches_english_texts_both_ways():
    expected = wording.english_texts()
    actual = set(DE)
    assert actual - expected == set(), f"extra keys in DE: {sorted(actual - expected)}"
    assert expected - actual == set(), f"missing keys in DE: {sorted(expected - actual)}"


def test_de_no_sharp_s_and_fields_match_and_spaces_preserved():
    for key, value in DE.items():
        assert isinstance(value, str) and value.strip(), f"empty translation for {key!r}"
        assert "ß" not in value, f"sharp s found in DE[{key!r}]: {value!r}"
        assert _fields(value) == _fields(key), f"placeholder mismatch for {key!r}: {_fields(key)} vs {_fields(value)}"
        assert value.startswith(" ") == key.startswith(" "), f"leading space mismatch for {key!r}"
        assert value.endswith(" ") == key.endswith(" "), f"trailing space mismatch for {key!r}"


# ----------------------------------------------------------------------------------------------------------------
# SYSTEM_DE checks

def test_system_de_style_and_formality():
    assert "ß" not in SYSTEM_DE
    assert "Sie" in SYSTEM_DE
    assert "du " not in SYSTEM_DE.lower()
    assert "1.416" in SYSTEM_DE
    assert "85,3 %" in SYSTEM_DE


# ----------------------------------------------------------------------------------------------------------------
# label_de checks

def test_label_de_examples_and_unknown():
    assert (
        label_de("Tickets opened, priority P1, change on last month")
        == "Eröffnete Tickets, Priorität P1, Veränderung zum Vormonat"
    )
    assert label_de("Tickets opened, type Incident") == "Eröffnete Tickets, Typ Incident"
    assert label_de("Tickets opened, channel Portal") == "Eröffnete Tickets, Kanal Portal"
    with pytest.raises(KeyError, match="Unknown custom label"):
        label_de("Unknown custom label")


def test_label_de_covers_full_build_facts_without_english_words_or_sharp_s():
    all_facts = _full_facts()
    seen = 0
    forbidden_ci = (
        "opened", "resolved", "month", "change", "last", "this", "percent",
        "points", "hours", "days", "priority", "type", "channel", "target", "open",
    )
    # "Tickets" and "Median" are standard German loanwords (capitalised nouns); lowercase forms must not appear.
    forbidden_lower = ("tickets", "median")

    for section_facts in all_facts.values():
        for fact in section_facts:
            seen += 1
            out = label_de(fact.label)
            assert "ß" not in out, f"sharp s in label_de({fact.label!r}): {out!r}"
            # Strip untouched data values (type/channel names) before checking for leftover English words.
            check_text = out
            for prefix in ("Eröffnete Tickets, Typ ", "Eröffnete Tickets, Kanal "):
                if check_text.startswith(prefix):
                    check_text = prefix
            low = check_text.lower()
            for word in forbidden_ci:
                assert not re.search(rf"\b{word}\b", low), f"English word {word!r} in {out!r} (from {fact.label!r})"
            for word in forbidden_lower:
                assert not re.search(rf"\b{word}\b", check_text), (
                    f"Lowercase English word {word!r} in {out!r} (from {fact.label!r})"
                )
    assert seen > 80


# ----------------------------------------------------------------------------------------------------------------
# reason_de checks

@pytest.mark.parametrize(
    ("english", "kept_quote"),
    [
        ("names a date ('14 Oct'); dates are not in the figures", "'14 Oct'"),
        ("'twenty': a number written in words (only two to twelve are read); write it as digits", "'twenty'"),
        ("'doubled' is not backed by the figures", "'doubled'"),
        ("'half' is not backed by the figures", "'half'"),
        ("'12,34.5': a number written in a form that cannot be read", "'12,34.5'"),
        ("'42' is in the figures, but not for what this sentence says", "'42'"),
        ("'999' is not in the figures", "'999'"),
        ("'+15': a change in the wrong direction", "'+15'"),
        ("says it went up, but it went from 498 to 182", None),
        ("says it went down, but it went from 182 to 498", None),
        ("says opened did not change, but it did", None),
        ("says backlog went up, but it did not", None),
        ("says sla resolution went down, but it did not", None),
        ("says the other priorities met their resolution target, but P2 did not", None),
        ("says every priority met its response target, but P1, P2 did not or had too few tickets to say", None),
        ("says P1 met its resolution target, but there are too few tickets to say", None),
        ("says P4 missed a response target, but no such target is set", None),
        ("says overall met its resolution target, but it missed it", None),
        ("the answer was not readable JSON (Expecting value)", None),
        ("the answer did not have one text per section", None),
        ("the Claude API call failed (APIConnectionError)", None),
        ("the model declined to answer", None),
        ("the answer was cut off", None),
        ("the answer had no text", None),
        ("the local model's answer was not in the expected form", None),
    ],
)
def test_reason_de_covers_every_reason_form(english: str, kept_quote: str | None):
    out = reason_de(english)
    assert out != english
    assert not out.endswith(" (englisch)"), f"reason was not matched: {english!r}"
    assert "ß" not in out, f"sharp s in reason_de({english!r}): {out!r}"
    if kept_quote is not None:
        assert kept_quote in out


def test_reason_de_unknown_gets_englisch_suffix():
    unknown = "some unexpected diagnostic reason"
    assert reason_de(unknown) == "some unexpected diagnostic reason (englisch)"
