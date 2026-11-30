"""Spanish as a report language: wording_es.py, commentary_es.py and the Spanish report end to end. Made-up data.

test_wording.py checks the texts of every translated language against the code; here are the rest."""
from __future__ import annotations

import ast
import random
import re
import zipfile
from pathlib import Path
from string import Formatter

import pytest
from docx import Document

from servicebrief import charts, commentary, leakcheck, numcheck, pdf, report, slides, wording
from servicebrief.facts import build_facts
from servicebrief.notes import NotesError, read_notes, template
from servicebrief.numcheck import Fact
from servicebrief.wording import month_name, num, tr
from servicebrief.wording_de import DE
from servicebrief.wording_es import ES, NOT_CHECKED, SYSTEM_ES, label_es, reason_es
from tests.test_report import NAMES, calm, plain_hours, resolved, sla_file, write_hours, write_tickets
from tests.test_wording_de import _full_facts

ROOT = Path(__file__).resolve().parents[1]


def _fields(text: str) -> list[str]:
    return sorted(name for _lit, name, _spec, _conv in Formatter().parse(text) if name is not None)


def test_spanish_has_exactly_the_german_keys_and_keeps_fields_and_spaces():
    assert set(ES) == set(DE)
    for en, es in ES.items():
        assert es.strip(), en
        assert _fields(es) == _fields(en), (en, es)
        assert es.startswith(" ") == en.startswith(" ") and es.endswith(" ") == en.endswith(" "), (en, es)
        assert "ß" not in es and not re.search(r"\b(tú|tus?|vosotros|vuestr\w+)\b", es), es  # formal: "usted"


def test_a_text_without_spanish_stops_the_run():
    with pytest.raises(KeyError, match="no Spanish wording"):
        tr("a text nobody translated", "es")


def test_numbers_months_and_hours():
    assert [num(x, "es") for x in ("1,416", "85.3%", "-1,204.25", "+2.5")] == ["1.416", "85,3 %", "-1.204,25", "+2,5"]
    assert month_name(3, "es") == "marzo" and report.month_in_words("2026-03", "es") == "marzo de 2026"
    assert charts.month_label("2026-01", "es") == "ene 26" and charts.month_label("2026-09", "es") == "sep 26"
    assert commentary.fmt_int(1416, "es") == "1.416" and commentary.fmt_pct(85.3, "es") == "85,3 %"
    assert report.duration_text(5400, "es") == "1,5 h"
    from servicebrief.sla_settings import SlaSettings
    sla = SlaSettings("X", (0, 1, 2, 3, 4), 8 * 3600, 18 * 3600, frozenset(), frozenset(), {}, None, None)
    assert sla.hours_in_words("es") == "lun-vie 08:00-18:00"


def test_fact_labels_are_all_spanish():
    english = r"\b(opened|resolved|month|change|last|this|percent|points|hours|days|priority|type|channel|target|open)\b"
    seen = 0
    for facts in _full_facts().values():
        for f in facts:
            out = label_es(f.label)
            if not f.key.startswith(("opened.type.", "opened.channel.")):
                assert not re.search(english, out.lower()), (f.label, out)
            seen += 1
    assert seen > 80
    assert label_es("Tickets opened, channel walk-in") == "Tickets abiertos, canal En persona"
    with pytest.raises(KeyError):
        label_es("Unknown custom label")


def test_prompt_asks_for_spanish():
    prompt = commentary.build_prompt(_full_facts(), "es")
    assert "español de España" in prompt and "1.416 y 85,3 %" in prompt and "Tickets abiertos, este mes" in prompt
    assert commentary.system_prompt("es") == SYSTEM_ES and "español" in SYSTEM_ES and "1.416" in SYSTEM_ES
    assert not re.search(r"\b(the|and|with|tickets opened|und|nicht)\b", prompt.split("## ", 1)[1])


class _Fake:
    def __init__(self, answer):
        self.answer, self.sent = answer, None

    def __call__(self, req, timeout=0):
        import io
        import json
        self.sent = json.loads(req.data)
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps(self.answer)}}]}).encode())


def test_a_models_spanish_answer_is_checked(tmp_path):
    facts = _full_facts()
    answer = {s: "" for s in facts}
    answer["summary"] = "Se abrieron 45 tickets. Se abrieron 46 tickets. Fue un mes excelente."
    fake = _Fake(answer)
    com = commentary.Commentator("local", "es", opener=fake, log=lambda _: None).draft(facts)
    assert fake.sent["messages"][0]["content"] == SYSTEM_ES
    assert com.texts["summary"] == "Se abrieron 45 tickets." and com.removed_count() == 2
    lines = " ".join(commentary.describe(com) + commentary.removed_lines(com))
    assert "eliminada" in lines and "(en inglés)" not in lines and "removed" not in lines


def test_every_reason_the_spanish_check_can_give_is_in_spanish():
    """Every f-string or plain reason written in numcheck_es.py has its Spanish form."""
    tree = ast.parse((ROOT / "servicebrief" / "numcheck_es.py").read_text(encoding="utf-8"))

    def sample(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            fill = {"kind": "resolution", "word": "met", "opposite": "missed", "who": "P1"}
            out = ""
            for part in node.values:
                if isinstance(part, ast.Constant):
                    out += part.value
                else:
                    src = ast.unparse(part.value)
                    out += "up" if "'up'" in src or (src == "word" and "went" in out) else fill.get(src, "'x'")
            return out
        return None

    starts = ("says ", "names a date", "points both", "more than one", "nothing in", "a claim", "'objetivo'")
    found = set()
    pieces = {id(p) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for p in n.values}
    for node in ast.walk(tree):
        text = None if id(node) in pieces else sample(node)
        if text and text.startswith(("a number written in words", "a fraction or")):
            text = "'x': " + text  # the reasons put together as f"{word!r}: {why}"
        if text and text != "'x': 'x'" and (text.startswith(starts) or text.startswith("'x'") and ":" in text):
            found.add(text)
    assert len(found) > 20
    assert not [t for t in found if reason_es(t).endswith("(en inglés)")]


def _random_figures(r):
    rate = lambda: {"num": 0, "den": r.choice([0, 3, 40]), "blank": 0}  # noqa: E731

    def some_rate():
        out = rate()
        out["num"] = r.randint(0, out["den"])
        return out

    count = lambda: r.choice([0, 1, 2, 5, r.randint(0, 3000)])  # noqa: E731
    pr = ("P1", "P2", "P3", "P4")
    return {"opened": count(), "resolved": count(), "backlog_start": count(), "backlog_end": count(),
            "sla_resolution": some_rate(), "sla_response": some_rate(), "fcr": some_rate(), "reopened": some_rate(),
            "reassigned": some_rate(), "resolution_hours": {"median": r.choice([None, 0.0, 1.0, r.random() * 900])},
            "opened_by_priority": {p: count() for p in pr},
            "opened_by_type": {t: count() for t in r.sample(["incident", "request", "change", "problem"], 2)},
            "opened_by_channel": {t: count() for t in r.sample(["phone", "email", "portal", "chat", "walk-in",
                                                                "monitoring", "other", "not provided"], 3)},
            "sla_resolution_by_priority": {p: some_rate() for p in pr},
            "sla_response_by_priority": {p: some_rate() for p in pr},
            "backlog_ageing": {b: count() for b in ("under 1 day", "1-3 days", "3-7 days", "7-30 days",
                                                    "over 30 days")}}


def test_rule_sentences_pass_the_check_for_many_made_up_months():
    """A rule sentence the check removes stops the run (rules_texts raises), so try many shapes of month."""
    from servicebrief.sla_settings import PriorityRule, SlaSettings
    for seed in range(1500):
        r = random.Random(seed)
        cur = _random_figures(r)
        prev = _random_figures(r) if r.random() < 0.8 else None
        target = lambda: r.choice([None, 0.5, 0.9, 0.955, 1.0])  # noqa: E731
        sla = SlaSettings("X", (0, 1, 2, 3, 4), 8 * 3600, 18 * 3600, frozenset(), frozenset(),
                          {p: PriorityRule(900, 14400, "business", target(), target()) for p in ("P1", "P2", "P3", "P4")},
                          target(), target()) if r.random() < 0.85 else None
        hours = {"by_team": {"T": {}}, **{k: r.choice([0.0, 1.0, 0.5, 1416.25]) for k in (
            "booked_hours", "planned_hours", "overtime_hours", "vacation_days", "sick_days", "holiday_days")}}
        year = {"months": {"2026-01": cur}, "totals": {
            "months_with_figures": r.choice([1, 2, 12]), "months_without": ["2025-01"] * r.choice([0, 1, 2]),
            "opened": r.randint(0, 9000), "resolved": r.randint(0, 9000), "sla_resolution": cur["sla_resolution"],
            "sla_response": cur["sla_response"]}}
        facts = build_facts(cur, prev, sla, hours, year)
        commentary.rules_texts(facts, "es", commentary.allowed_phrases(sla, "es"))


# ----------------------------------------------------------------------------------------------------------------
# Notes

def test_spanish_headings_are_read_and_risks_stay_risks(tmp_path):
    text = template("Acme AG", "2026-10", "es").replace("## Riesgos\n", "## Riesgos\n- Un riesgo.\n")
    text = text.replace("## Acciones\n", "## Acciones\n- Una acción.\n")
    p = tmp_path / "n.txt"
    p.write_text(text, encoding="utf-8")
    notes = read_notes(p, "Acme AG", "2026-10")
    assert notes["Risks"] == ["Un riesgo."] and notes["Actions"] == ["Una acción."]
    assert notes["Major incidents"] == [] and notes["Other"] == []


def test_spanish_risks_written_as_plain_text_stops(tmp_path):
    p = tmp_path / "n.txt"
    p.write_text("Client: Acme AG\nMonth: 2026-10\n\n## Acciones\n- A\nRiesgos:\n- B\n", encoding="utf-8")
    with pytest.raises(NotesError, match="looks like a heading"):
        read_notes(p, "Acme AG", "2026-10")


# ----------------------------------------------------------------------------------------------------------------
# The whole report

NOTES = ("Client: Calm\nMonth: 2026-03\n\n## Incidentes graves\n- El correo estuvo caído 2 horas.\n## Acciones\n"
         "- Revisar las reglas antes.\n## Riesgos\n- Dos licencias vencen en abril.\n## Otros\n"
         "- Mudanza en mayo.\n")


def build(folder, lang="es", names=NAMES, notes_text=NOTES, history=False, **kw):
    rows = calm("2026-02") + calm("2026-03") + [resolved("Calm", "2026-03", category="Printing")]
    notes = folder / "notes.txt"
    notes.write_text(notes_text, encoding="utf-8")
    brand = folder / "brand.toml"
    brand.write_text('client = "Calm"\ndisplay_name = "Grupo Calma"\nprovider_name = "Northbeam"\n'
                     'main_colour = "#7A1F3D"\n', encoding="utf-8")
    return report.build_copies(write_tickets(folder, rows), "Calm", "2026-03", folder / "out" / "calm.docx",
                               set(names), hours_csv=write_hours(folder, plain_hours()),
                               sla_settings=sla_file(folder, client="Calm"), notes_path=notes, branding=brand,
                               commentator=commentary.Commentator("rules", lang, log=lambda _: None),
                               **{"pptx": True, **kw})


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return build(tmp_path_factory.mktemp("es"))


def doc_text(path) -> str:
    return "\n".join(pdf.visible_texts(path))


# English words that are not also Spanish (nor made-up data: category and team names are shown as the export has them)
ENGLISH = (r"\b(the|and|of|for|with|not|was|were|opened|resolved|month|months|hours|days|priority|summary|service|"
           r"review|table|figure|commentary|draft|backlog|volumes|share|elapsed|prepared|by|team|total hours|last|"
           r"this|change|target|met|below|under|over|median|sick|vacation|holiday|overtime|booked|planned)\b")


def test_both_copies_and_decks_are_spanish_throughout(built):
    texts = {k: (doc_text(v) if k in ("client", "internal") else "\n".join(slides.deck_texts(v)))
             for k, v in built.items()}
    for kind, text in texts.items():
        assert "Informe mensual del servicio" in text and "marzo de 2026" in text, kind
        assert "Elaborado por Northbeam" in text and "Grupo Calma" in text
        left = [m.group(0) for m in re.finditer(ENGLISH, text, re.I)]
        assert not left, (kind, left, [ln for ln in text.splitlines() if re.search(ENGLISH, ln, re.I)])
        german = [v for k, v in DE.items() if len(v.split()) >= 2 and v != ES[k] and "{" not in v and v in text]
        assert not german, (kind, german)
        for word in ("Monatlich", "Lösung", "Zusammenfassung", "Abbildung", "Tabelle", "Entwurf", "(continued)",
                     "Fortsetzung"):
            assert word not in text, (kind, word)
    for kind in ("client", "client_pptx"):
        assert "Incidentes graves" in texts[kind] and "El correo estuvo caído 2 horas." in texts[kind]
        for only_internal in ("INTERNO", "Dos licencias vencen", "Horas imputadas", "Riesgos y puntos", "hablante"):
            assert only_internal not in texts[kind], only_internal
    for kind in ("internal", "internal_pptx"):
        assert "INTERNO - no es para el cliente" in texts[kind] and "Dos licencias vencen en abril." in texts[kind]
        assert "Cómo se redactó el comentario" in texts[kind]
        assert NOT_CHECKED.split()[-1] in texts[kind] and "revisado" in texts[kind]
    assert NOT_CHECKED in doc_text(built["internal"])
    assert "(continuación)" in texts["internal_pptx"]


def test_footer_and_properties(built):
    d = Document(str(built["internal"]))
    assert d.sections[0].footer.paragraphs[0].text == \
        "Northbeam - INTERNO - Borrador de DeskScribe - Grupo Calma - 2026-03"
    assert d.core_properties.title == "Informe mensual del servicio Calm 2026-03"


def test_german_report_has_no_spanish_note(tmp_path):
    done = build(tmp_path, lang="de", pptx=False)
    assert NOT_CHECKED not in doc_text(done["internal"]) and "hablante" not in doc_text(done["internal"])


def test_charts_get_spanish(tmp_path, monkeypatch):
    drawn = []
    real = charts.tr
    monkeypatch.setattr(charts, "tr", lambda text, lang="en": drawn.append((real(text, lang), lang)) or drawn[-1][0])
    build(tmp_path, pptx=False)
    assert drawn and {lang for _t, lang in drawn} == {"es"}
    assert "Tickets pendientes" in {t for t, _ in drawn}


def test_accented_names_stop_the_spanish_report(tmp_path):
    for i, written in enumerate(("José Muñoz Peña", "Jose Munoz", "MUÑOZ", "J. Muñoz")):
        folder = tmp_path / str(i)
        folder.mkdir()
        with pytest.raises(leakcheck.LeakFound) as e:
            build(folder, names={"José Muñoz Peña"},
                  notes_text=NOTES.replace("Mudanza en mayo.", f"Llamar a {written} en mayo."))
        assert "Mu" not in str(e.value) and not list((folder / "out").glob("*.docx"))


def test_accented_name_is_found_in_a_spanish_deck(tmp_path, built):
    deck = built["internal_pptx"]
    assert leakcheck.check_pptx(deck, {"José Muñoz Peña"}) == []
    # a staff surname that is also a word of the report is a hit, as in the other languages
    assert leakcheck.check_pptx(deck, {"Ana Resumen"})
    with zipfile.ZipFile(deck) as z:
        assert any("continuación" in z.read(n).decode("utf-8", "ignore") for n in z.namelist() if n.endswith(".xml"))


def test_waiting_and_history_sentences_are_spanish():
    from tests.test_waiting import applied, mix, sla, source
    for waiting in (applied("calendar"), applied("business"), dict(applied("calendar"), state="tool_flags"),
                    applied("calendar", 0, 0, 0, 10)):
        text = report.sla_source_text(source(), sla(), "es", waiting)
        assert not re.search(ENGLISH, text, re.I), text
    assert mix() and report.sla_source_text(source("tool", "none"), None, "es").startswith("SLA de resolución")


def test_command_line_and_page_accept_spanish():
    from servicebrief import page
    assert "es" in commentary.LANGUAGES and commentary.LANGUAGES == wording.LANGUAGES
    assert ("es", "Spanish") in page.REPORT_LANGS
    assert [v for v, _ in page.COLUMN_LANGS] == ["en", "de"]  # export column languages are not part of this
    assert numcheck.check_sentence("Se abrieron 5 tickets.", [Fact("opened", 5, "count")], "es") == []
