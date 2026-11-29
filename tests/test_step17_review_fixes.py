"""Step 17 review fixes (made-up data only): number check per clause, surnames in "Last, First" order and with a
plural or possessive ending, and the hours section held back for any non-local model address."""
from __future__ import annotations

import json

import pytest

from servicebrief import commentary as cm
from servicebrief import leakcheck
from servicebrief.commentary import Commentator
from servicebrief.facts import SECTIONS
from servicebrief.numcheck import Fact, check_sentence
from tests.test_commentary import FakeOpener, answer_json
from tests.test_numcheck_review import F

QUIET = lambda *a, **k: None  # noqa: E731


# ---- 1. number check clause by clause

@pytest.mark.parametrize("s", [
    "Tickets opened were 296 and tickets resolved were 275.",
    "Tickets opened were 275 and tickets resolved were 275.",
    "Response SLA met was 86.9% and resolution SLA met was 81.0%.",
    "Email tickets: 91; phone tickets: 91.",
    "Tickets opened were 275; P2 tickets were 275.",
])
def test_each_number_must_match_a_measure_in_its_own_clause(s):
    assert check_sentence(s, F, "en") != [], s


@pytest.mark.parametrize("s", [
    "Tickets opened were 275 and tickets resolved were 296.",
    "Resolution SLA met was 86.9% and response SLA met was 81.0%.",
    "Email tickets: 91; phone tickets: 60.",
    "Tickets opened were 275; P2 tickets were 16.",
    "Tickets opened rose to 275, up from 236.",
    "Tickets opened were 275, which is 39 more than last month.",
    "Tickets opened were 275 and tickets resolved were 296.",
])
def test_correct_compound_sentences_still_pass(s):
    assert check_sentence(s, F, "en") == [], (s, check_sentence(s, F, "en"))


# ---- 2 and 3. leak check

@pytest.mark.parametrize("text", ["Handled by Meier", "Handled by Ms Meier", "Meier Anna", "meier, anna"])
def test_last_first_entry_finds_lone_surname(text):
    assert leakcheck.find_leaks([("x", text)], ["Meier, Anna"]) != [], text


@pytest.mark.parametrize("name,text", [
    ("Anna Meier", "Handled by Meiers"), ("Anna Meier", "Meiers team"), ("Anna Meier", "Meier's team"),
    ("Anna Meier", "Meier’s team"), ("Jonas Müller", "Müllers team"),
])
def test_plural_and_possessive_surname_is_found(name, text):
    assert leakcheck.find_leaks([("x", text)], [name]) != [], text


def test_ordinary_text_is_not_flagged():
    assert leakcheck.find_leaks([("x", "Tickets were handled by the team and the managers")], ["Anna Meier"]) == []


# ---- 4. hours held back whenever the model address is not this computer

def _facts():
    f = {s: [] for s in SECTIONS}
    f["volumes"] = [Fact("opened", 11, "count", "Tickets opened, this month")]
    f["hours"] = [Fact("booked_hours", 123.4, "hours", "Booked hours Zqxv")]
    return f


@pytest.mark.parametrize("url,held", [
    ("http://remote.example.net:8890/v1", True), ("http://192.168.1.50:8890/v1", True),
    ("http://127.0.0.1:8890/v1", False), ("http://localhost:8890/v1", False), ("http://[::1]:8890/v1", False),
    ("http://llm.localhost:8890/v1", False),
])
def test_local_mode_holds_hours_back_for_a_remote_host(url, held):
    op = FakeOpener(answer_json(volumes="11 tickets were opened."))
    com = Commentator("local", local_url=url, opener=op, log=QUIET).draft(_facts())
    prompt = json.loads(op.calls[0][0].data)["messages"][1]["content"]
    assert ("hours" in com.held_back) is held
    assert ("Zqxv" not in prompt) is held
    if held:
        host = url.split("//")[1].split(":8890")[0]
        assert host in com.sent and "nothing left" not in com.sent


def test_a_lone_first_name_that_is_an_everyday_word_is_not_a_leak():
    """'Will Fischer' must not flag 'will' in ordinary report text (Step 17 lead check of the leak-check fix)."""
    from servicebrief import leakcheck
    hits = leakcheck.find_leaks([("p1", "The backlog will fall if we mark the duplicates.")],
                                ["Will Fischer", "Mark Keller", "Fischer, Will"])
    assert hits == []
    assert leakcheck.find_leaks([("p1", "Handled by Fischer.")], ["Fischer, Will"])
