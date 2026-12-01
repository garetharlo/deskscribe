"""Tests for servicebrief.commentary and its wiring in report.py. Made-up data only; no network, no anthropic package
(the cloud and local models are fake objects)."""
from __future__ import annotations

import json
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document

from servicebrief import commentary as cm
from servicebrief import figures, history, report, sla_settings
from servicebrief.commentary import Commentator, CommentaryError
from servicebrief.facts import SECTIONS, build_facts
from servicebrief.numcheck import Fact
from tests.test_report import (NAMES, FakeCharts, acme_rows, doc_text, plain_hours, sla_file, write_hours,
                               write_tickets)
from tools.make_demo_sla import SHORT

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data" / "demo"
QUIET = lambda *a, **k: None  # noqa: E731


# ----------------------------------------------------------------------------------------------------------------
# Fakes

def answer_json(**texts) -> str:
    return json.dumps({s: texts.get(s, "") for s in SECTIONS})


class FakeAnthropic:
    """An object shaped like anthropic.Anthropic for the one call the code makes."""

    def __init__(self, text=None, stop_reason="end_turn", raises=None, content=None):
        self.calls: list[dict] = []
        self._resp = SimpleNamespace(stop_reason=stop_reason,
                                     content=content if content is not None
                                     else [SimpleNamespace(type="text", text=text if text is not None
                                                           else answer_json())])
        self._raises = raises
        outer = self

        class Messages:
            def create(self, **kw):
                outer.calls.append(kw)
                if outer._raises:
                    raise outer._raises
                return outer._resp

        self.beta = SimpleNamespace(messages=Messages())

    @property
    def prompt(self) -> str:
        return self.calls[0]["messages"][0]["content"]


class FakeReply:
    def __init__(self, data: bytes):
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._data


def openai_bytes(content: str) -> bytes:
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


class FakeOpener:
    def __init__(self, content=None, raises=None):
        self.calls: list[tuple] = []
        self._content, self._raises = content, raises

    def __call__(self, req, timeout=None):
        self.calls.append((req, timeout))
        if self._raises:
            raise self._raises
        return FakeReply(openai_bytes(self._content if self._content is not None else answer_json()))


# ----------------------------------------------------------------------------------------------------------------
# Inputs

@pytest.fixture()
def acme(tmp_path):
    path = write_tickets(tmp_path, acme_rows())
    df, rows = figures.load(path)
    cur = figures.month_figures(df, rows, "Acme", "2026-03")
    prev = figures.month_figures(df, rows, "Acme", "2026-02")
    return SimpleNamespace(tmp=tmp_path, csv=path, facts=build_facts(cur, prev))


def tiny_facts(type_name="incident"):
    f = {s: [] for s in SECTIONS}
    f["volumes"] = [Fact(f"opened.type.{type_name}", 5, "count", f"Tickets opened, type {type_name}")]
    return f


# ----------------------------------------------------------------------------------------------------------------
# Rules mode on the demo data

@pytest.fixture(scope="module")
def demo_figures():
    df, rows = figures.load(DEMO / "tickets.csv")
    out = {}
    months = [f"{y}-{m:02d}" for y, m in [(2025, 11), (2025, 12)] + [(2026, k) for k in range(1, 12)]]
    for name, short in SHORT.items():
        sla = sla_settings.read_settings(DEMO / f"sla_{short}.toml", name)
        figs = {}
        for m in months:
            f = figures.month_figures(df, rows, name, m, sla=sla)
            figs[m] = f if (f["opened"] or f["resolved"]) else None
        out[name] = (sla, months, figs)
    return out


@pytest.mark.parametrize("lang", ["en", "de", "es"])
@pytest.mark.parametrize("client", list(SHORT))
def test_rules_texts_pass_the_check_for_every_demo_month(demo_figures, client, lang):
    sla, months, figs = demo_figures[client]
    done = 0
    for i, m in enumerate(months):
        cur = figs[m]
        if cur is None:
            continue
        prev = figs[months[i - 1]] if i else None
        have = {k: v for k, v in figs.items() if k <= m and v is not None}
        year = {"months": have, "totals": history.year_totals(have)}
        facts = build_facts(cur, prev, sla, None, year)
        try:
            texts = cm.rules_texts(facts, lang, cm.allowed_phrases(sla, lang))  # age groups in the language
        except AssertionError as e:  # a rule sentence the check removes
            pytest.fail(f"{client} {m} {lang}: {e}")
        assert set(texts) == set(SECTIONS)
        assert texts["summary"]
        done += 1
    assert done >= 12


def test_rules_texts_empty_sections_stay_empty(acme):
    texts = cm.rules_texts(acme.facts, "en")
    assert texts["hours"] == "" and texts["year"] == ""
    assert texts["summary"].startswith("11 tickets were opened and 10 were resolved.")


# ----------------------------------------------------------------------------------------------------------------
# none mode

def test_none_mode_all_empty(acme):
    com = Commentator("none", log=QUIET).draft(acme.facts)
    assert com.mode == "none" and set(com.texts) == set(SECTIONS)
    assert all(t == "" for t in com.texts.values())


def test_none_mode_report_has_placeholders_and_draft_line(acme, tmp_path):
    out = report.build_copies(acme.csv, "Acme", "2026-03", tmp_path / "o.docx", NAMES,
                              hours_csv=write_hours(tmp_path, plain_hours(client="Acme")), charts=FakeCharts(),
                              commentator=Commentator("none", log=QUIET))
    internal = Document(str(out["internal"]))
    texts = [p.text for p in internal.paragraphs]
    assert texts.count(report.PLACEHOLDER) == 7  # Step 14: plus "Where the hours go"
    assert report.DRAFT_LINE["none"] in texts
    client_texts = [p.text for p in Document(str(out["client"])).paragraphs]
    assert client_texts.count(report.PLACEHOLDER) == 6  # no hours box in the client copy
    assert report.DRAFT_LINE["none"] in client_texts


# ----------------------------------------------------------------------------------------------------------------
# cloud mode

def test_cloud_call_arguments(acme):
    fake = FakeAnthropic()
    com = Commentator("cloud", client=fake, log=QUIET).draft(acme.facts)
    assert len(fake.calls) == 1
    kw = fake.calls[0]
    assert kw["model"] == "claude-opus-5-5" == cm.DEFAULT_MODEL
    fmt = kw["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert set(fmt["schema"]["properties"]) == set(SECTIONS) and len(SECTIONS) == 6
    assert fmt["schema"]["required"] == list(SECTIONS)
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["fallbacks"] == "default"
    assert kw["messages"][0]["role"] == "user"
    assert com.model == "claude-opus-5-5" and com.fallback is None
    assert "Anthropic" in com.sent


def test_cloud_haiku_has_no_betas_or_fallbacks(acme):
    fake = FakeAnthropic()
    Commentator("cloud", model="claude-haiku-4-5", client=fake, log=QUIET).draft(acme.facts)
    kw = fake.calls[0]
    assert kw["model"] == "claude-haiku-4-5"
    assert "betas" not in kw and "fallbacks" not in kw


def test_cloud_logs_the_privacy_text(acme):
    lines = []
    Commentator("cloud", client=FakeAnthropic(), log=lines.append).draft(acme.facts)
    assert any(cm.CLOUD_PRIVACY in line for line in lines)


def test_prompt_has_no_client_team_or_person_names(acme, tmp_path):
    fake = FakeAnthropic()
    hours = write_hours(tmp_path, plain_hours(client="Acme"))
    report.build_report(acme.csv, "Acme", "2026-03", tmp_path / "r.docx", hours_csv=hours, charts=FakeCharts(),
                        names=NAMES, commentator=Commentator("cloud", client=fake, log=QUIET))
    prompt = fake.prompt
    # Hours and absence are staff data: never sent to the cloud model (checker review, Step 10)
    assert "Booked hours" not in prompt and "Sick days" not in prompt and "Overtime" not in prompt
    for name in ["Acme", "Alpha", "Beta", *NAMES, "Mia", "Muster", "Ben", "Beispiel"]:
        assert name.lower() not in prompt.lower(), name
    assert "cannot log in" not in prompt  # ticket text


def test_wrong_number_sentence_is_removed_and_listed(acme):
    text = "11 tickets were opened. 999 tickets were opened."
    fake = FakeAnthropic(answer_json(summary=text))
    com = Commentator("cloud", client=fake, log=QUIET).draft(acme.facts)
    assert com.texts["summary"] == "11 tickets were opened."
    assert com.removed_count() == 1
    sentence, why = com.removed["summary"][0]
    assert sentence == "999 tickets were opened." and why
    assert com.fallback is None


def test_text_for_a_section_without_facts_is_dropped(acme):
    fake = FakeAnthropic(answer_json(hours="Overtime was 6.00 hours."))
    com = Commentator("cloud", client=fake, log=QUIET).draft(acme.facts)  # no hours facts
    assert com.texts["hours"] == ""


@pytest.mark.parametrize("kw", [
    dict(stop_reason="refusal"),
    dict(stop_reason="max_tokens"),
    dict(text="this is not json"),
    dict(text=json.dumps({s: "" for s in SECTIONS if s != "backlog"})),
    dict(text=json.dumps({**{s: "" for s in SECTIONS}, "summary": 5})),
    dict(text="[]"),
    dict(content=[]),
], ids=["refusal", "max_tokens", "bad_json", "missing_key", "wrong_type", "not_object", "no_text"])
def test_unusable_answer_falls_back_to_rules(acme, kw):
    lines = []
    com = Commentator("cloud", client=FakeAnthropic(**kw), log=lines.append).draft(acme.facts)
    assert com.texts == cm.rules_texts(acme.facts, "en")
    assert com.fallback
    assert any("rule sentences are used instead" in line for line in lines)
    assert com.removed_count() == 0


def test_json_in_a_code_fence_is_read(acme):
    fenced = "```json\n" + answer_json(summary="11 tickets were opened.") + "\n```"
    com = Commentator("cloud", client=FakeAnthropic(fenced), log=QUIET).draft(acme.facts)
    assert com.texts["summary"] == "11 tickets were opened." and com.fallback is None


def test_authentication_error_stops_the_run(acme):
    class AuthenticationError(Exception):
        pass

    with pytest.raises(CommentaryError):
        Commentator("cloud", client=FakeAnthropic(raises=AuthenticationError("bad key")), log=QUIET).draft(acme.facts)


def test_connection_error_falls_back(acme):
    class APIConnectionError(Exception):
        pass

    com = Commentator("cloud", client=FakeAnthropic(raises=APIConnectionError("down")), log=QUIET).draft(acme.facts)
    assert com.texts == cm.rules_texts(acme.facts, "en")
    assert com.fallback and "APIConnectionError" in com.fallback


@pytest.mark.parametrize("where", ["init", "draft"])
def test_never_send_word_in_the_prompt_stops_before_anything_is_sent(where):
    fake = FakeAnthropic()
    if where == "init":
        c, kw = Commentator("cloud", client=fake, never_send=["Zorblax"], log=QUIET), {}
    else:
        c, kw = Commentator("cloud", client=fake, log=QUIET), {"never_send": ["zorblax"]}  # not case sensitive
    with pytest.raises(CommentaryError):
        c.draft(tiny_facts("Zorblax"), **kw)
    assert fake.calls == []


def test_never_send_is_whole_word_only():
    fake = FakeAnthropic()
    Commentator("cloud", client=fake, log=QUIET).draft(tiny_facts("incident"), never_send=["cid"])
    assert len(fake.calls) == 1


def test_unknown_mode_and_language():
    with pytest.raises(CommentaryError):
        Commentator("bogus")
    with pytest.raises(CommentaryError):
        Commentator("rules", language="fr")


# ----------------------------------------------------------------------------------------------------------------
# local mode

def test_local_request_and_answer(acme):
    op = FakeOpener(answer_json(summary="11 tickets were opened."))
    com = Commentator("local", opener=op, log=QUIET).draft(acme.facts)
    assert len(op.calls) == 1
    req, _timeout = op.calls[0]
    assert req.full_url.endswith("/chat/completions")
    body = json.loads(req.data)
    assert body["model"] == "gpt-oss-120b"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert com.texts["summary"] == "11 tickets were opened."
    assert com.model == "gpt-oss-120b" and com.fallback is None


def test_local_url_error_stops_the_run(acme):
    op = FakeOpener(raises=urllib.error.URLError("connection refused"))
    with pytest.raises(CommentaryError):
        Commentator("local", opener=op, log=QUIET).draft(acme.facts)


def test_local_unexpected_reply_falls_back(acme):
    class Odd(FakeOpener):
        def __call__(self, req, timeout=None):
            return FakeReply(b'{"nothing": 1}')

    com = Commentator("local", opener=Odd(), log=QUIET).draft(acme.facts)
    assert com.fallback and com.texts == cm.rules_texts(acme.facts, "en")


@pytest.mark.parametrize("url", ["http://127.0.0.1:8890/v1", "http://localhost:8890/v1"])
def test_local_sent_nothing_left_this_computer(acme, url):
    com = Commentator("local", local_url=url, opener=FakeOpener(), log=QUIET).draft(acme.facts)
    assert com.sent == "nothing left this computer"


def test_local_sent_names_the_host_for_another_address(acme):
    com = Commentator("local", local_url="http://192.168.1.50:8890/v1", opener=FakeOpener(),
                      log=QUIET).draft(acme.facts)
    assert "192.168.1.50" in com.sent
    assert "nothing left this computer" not in com.sent


def test_local_never_send_stops_before_the_call():
    op = FakeOpener()
    with pytest.raises(CommentaryError):
        Commentator("local", opener=op, log=QUIET).draft(tiny_facts("Zorblax"), never_send=["Zorblax"])
    assert op.calls == []


# ----------------------------------------------------------------------------------------------------------------
# The Commentator cache

def test_cache_returns_the_same_draft_and_rejects_other_facts(acme):
    c = Commentator("rules", log=QUIET)
    first = c.draft(acme.facts)
    assert c.draft(acme.facts) is first
    other = {**acme.facts, "summary": acme.facts["summary"][:-1]}
    with pytest.raises(AssertionError):
        c.draft(other)


def test_cache_is_equal_not_identical(acme):
    c = Commentator("rules", log=QUIET)
    first = c.draft(acme.facts)
    assert c.draft({k: list(v) for k, v in acme.facts.items()}) is first


# ----------------------------------------------------------------------------------------------------------------
# Report wiring

def internal_and_client(out):
    return Document(str(out["internal"])), Document(str(out["client"]))


def test_build_copies_makes_one_model_call_and_both_copies_share_the_text(acme, tmp_path):
    model_hours = "Overtime was 6.00 hours."  # the model's hours text is never used: hours are not sent
    text = answer_json(summary="11 tickets were opened. 999 tickets were opened.", hours=model_hours)
    fake = FakeAnthropic(text)
    out = report.build_copies(acme.csv, "Acme", "2026-03", tmp_path / "o.docx", NAMES,
                              hours_csv=write_hours(tmp_path, plain_hours(client="Acme")), charts=FakeCharts(),
                              sla_settings=sla_file(tmp_path),
                              commentator=Commentator("cloud", client=fake, log=QUIET))
    assert len(fake.calls) == 1
    internal, client = internal_and_client(out)
    it, ct = doc_text(internal), doc_text(client)
    heading = "How the commentary was written"

    # client copy: shared commentary, but no hours commentary and no "how" section
    assert "11 tickets were opened." in ct and "11 tickets were opened." in it
    assert model_hours not in it and model_hours not in ct
    assert "hours were booked against" in it and "hours were booked against" not in ct  # the rule sentences
    assert "Not sent to the model, written by the fixed rules instead: Hours." in [p.text for p in internal.paragraphs]
    assert heading not in ct
    assert "999" not in ct
    assert report.DRAFT_LINE["cloud"] in ct and report.DRAFT_LINE["cloud"] in it

    # internal copy: the "how" section
    assert heading in [p.text for p in internal.paragraphs if p.style.name.startswith("Heading")]
    lines = [p.text for p in internal.paragraphs]
    assert "How: drafted by a cloud model (Claude) (claude-opus-5-5)." in lines
    assert any(x.startswith("What left this computer: sent to Anthropic's Claude API") for x in lines)
    assert ("Every number in the commentary was checked against the figures; 1 sentence(s) were removed because a "
            "number did not match.") in lines
    assert cm.CLOUD_PRIVACY in [p.text for p in internal.paragraphs]
    assert cm.CLOUD_PRIVACY not in ct
    bullets = [p.text for p in internal.paragraphs if p.style.name == "List Bullet" and " - removed: " in p.text]
    assert len(bullets) == 1 and '"999 tickets were opened."' in bullets[0] and bullets[0].startswith("Summary: ")


def test_rules_report_has_no_privacy_text_and_describes_itself(acme, tmp_path):
    out = report.build_copies(acme.csv, "Acme", "2026-03", tmp_path / "o.docx", NAMES, charts=FakeCharts())
    internal, client = internal_and_client(out)
    paragraphs = [p.text for p in internal.paragraphs]
    assert cm.CLOUD_PRIVACY not in paragraphs
    assert "How the commentary was written" in paragraphs
    assert any(line.startswith("How: fixed rules, no AI") for line in paragraphs)
    assert report.DRAFT_LINE["rules"] in paragraphs
    assert "How the commentary was written" not in doc_text(client)


def test_local_report_names_what_was_sent(acme, tmp_path):
    out = report.build_copies(acme.csv, "Acme", "2026-03", tmp_path / "o.docx", NAMES, charts=FakeCharts(),
                              commentator=Commentator("local", opener=FakeOpener(), log=QUIET))
    internal, _ = internal_and_client(out)
    assert any("nothing left this computer" in p.text for p in internal.paragraphs)
    assert cm.CLOUD_PRIVACY not in [p.text for p in internal.paragraphs]


def test_german_rules_report_builds(acme, tmp_path):
    out = report.build_copies(acme.csv, "Acme", "2026-03", tmp_path / "o.docx", NAMES, charts=FakeCharts(),
                              commentator=Commentator("rules", "de", log=QUIET))
    assert "Tickets eröffnet" in doc_text(Document(str(out["client"])))


# ----------------------------------------------------------------------------------------------------------------
# Command line

def test_cli_rejects_a_bogus_commentary_mode(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "servicebrief.charts", FakeCharts())
    names = tmp_path / "names.txt"
    names.write_text("Zora Quellmatt\n", encoding="utf-8")
    tickets = write_tickets(tmp_path, acme_rows())
    with pytest.raises(SystemExit) as e:
        report.main(["--tickets", str(tickets), "--client", "Acme", "--month", "2026-03", "--out",
                     str(tmp_path / "o.docx"), "--names", str(names), "--commentary", "bogus"])
    assert e.value.code == 2


def test_cli_commentary_none_end_to_end(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "servicebrief.charts", FakeCharts())
    names = tmp_path / "names.txt"
    names.write_text("Zora Quellmatt\n", encoding="utf-8")
    tickets = write_tickets(tmp_path, acme_rows())
    out = tmp_path / "out" / "x.docx"
    report.main(["--tickets", str(tickets), "--client", "Acme", "--month", "2026-03", "--out", str(out),
                 "--names", str(names), "--commentary", "none"])
    client, internal = out.with_name("x_client.docx"), out.with_name("x_internal.docx")
    assert capsys.readouterr().out.split() == [str(client), str(internal)]
    paragraphs = [p.text for p in Document(str(client)).paragraphs]
    assert report.DRAFT_LINE["none"] in paragraphs
    assert paragraphs.count(report.PLACEHOLDER) == 6  # Step 14: plus "Where the hours go"


def _targeted(**rates):
    """Service levels facts for P1 and P2 with targets: a number is a rate, None is too few tickets for one."""
    facts = [Fact("sla_resolution", 80.0, "pct", ""), Fact("target.resolution", 90.0, "pct", "")]
    for pr, rate in rates.items():
        facts.append(Fact(f"target.resolution.{pr}", 90.0, "pct", ""))
        if rate == "no tickets":
            continue
        facts.append(Fact(f"sla_resolution.{pr}.den", 3 if rate is None else 40, "count", ""))
        if rate is not None:
            facts.append(Fact(f"sla_resolution.{pr}", rate, "pct", ""))
    return facts


@pytest.mark.parametrize("lang", ["en", "de"])
def test_no_priority_is_said_to_have_met_its_target_when_all_are_too_small(lang):
    facts = _targeted(P1=None, P2=None)
    text = " ".join(cm._service_level_rules(facts, lang))
    assert "met their" not in text and "erreicht" not in text
    claim = {"en": "The other priorities with a target met their resolution target.",
             "de": "Die anderen Prioritäten mit Ziel haben ihr Lösungsziel erreicht."}[lang]
    assert cm.numcheck.check_sentence(claim, facts, lang)  # nor may a model say it


@pytest.mark.parametrize("lang, words", [("en", "P1 met its resolution target."),
                                         ("de", "P1 hat ihr Lösungsziel erreicht.")])
def test_a_priority_with_no_ticket_is_not_counted_as_met(lang, words):
    facts = _targeted(P1=95.0, P2="no tickets")
    out = cm._service_level_rules(facts, lang)
    assert out[-1] == words and cm.numcheck.check_sentence(words, facts, lang) == []
