"""The report's language (Step 13): every fixed text of the report, the charts and the summary sheet goes
through tr(), and every number shown goes through num().

English is the source: tr(text, "en") gives the text back unchanged, so English reports stay exactly as they were.
German texts are in wording_de.py (DE: English text -> German text), Spanish in wording_es.py (ES). A text with no
entry stops the run (KeyError) instead of leaving English in a translated report; tests/test_wording.py finds every
tr("...") in the code and checks each has its German and its Spanish entry.

German style (for Swiss readers): "ss", never the sharp s; formal ("Sie"); numbers as the commentary writes them
and the number check reads them: 1.416 and 85,3 % (numcheck.py).
Spanish style (es-ES, not checked by a native speaker): formal ("usted"); 1.416 and 85,3 % (numcheck_es.py).
Texts that carry figures are templates with {named} fields, filled after translation: tr(...).format(...).
"""
from __future__ import annotations

LANGUAGES = ("en", "de", "es")
LANGUAGE_NAMES = {"en": "English", "de": "German", "es": "Spanish"}


def check_language(lang: str) -> str:
    if lang not in LANGUAGES:
        raise ValueError(f"language must be one of {', '.join(LANGUAGES)} (got {lang!r})")
    return lang


def tr(text: str, lang: str = "en") -> str:
    """The text in the report's language."""
    if lang == "en":
        return text
    words = table(lang)
    try:
        return words[text]
    except KeyError:
        raise KeyError(f"no {LANGUAGE_NAMES[lang]} wording for {text!r} (add it to servicebrief/wording_{lang}.py)"
                       ) from None


def table(lang: str) -> dict[str, str]:
    """The English text -> translated text list of a language other than English."""
    check_language(lang)
    if lang == "de":
        from servicebrief.wording_de import DE
        return DE
    from servicebrief.wording_es import ES
    return ES


def num(text: str, lang: str = "en") -> str:
    """A number already written the English way ('1,416', '85.3%', '+2.5', '-1,204.25') in the report's
    language: German and Spanish swap the separators and put a space before % ('1.416', '85,3 %')."""
    if lang == "en":
        return text
    check_language(lang)
    out = text.replace(",", "\0").replace(".", ",").replace("\0", ".")
    if out.endswith("%") and not out.endswith(" %"):
        out = out[:-1] + " %"
    return out


MONTHS = {"en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                 "November", "December"),
          "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
                 "November", "Dezember"),
          "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                 "noviembre", "diciembre")}
DAYS = {"en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
        "de": ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"),
        "es": ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")}


def month_name(month_number: int, lang: str = "en") -> str:
    return MONTHS[check_language(lang)][month_number - 1]


def data_name(value: str, lang: str = "en") -> str:
    """A ticket type or channel of the common format ("incident", "portal", ...) as the report shows it. These are
    the tool's own fixed words (every reader maps its export onto them), so a translated report translates them. Any
    other value is data and is shown as it is."""
    from servicebrief.ticket_format import CHANNELS, TYPES
    return tr(value, lang) if value in TYPES | CHANNELS | {"not provided"} else value


def english_texts() -> set[str]:
    """Every English text each translated list must have: each string written straight into a tr(...) call in
    servicebrief/ (also both sides of `a if x else b`, and `tr(h) for h in ("...", ...)`), plus the texts kept in
    tables and passed to tr() by name."""
    import ast
    from pathlib import Path

    texts: set[str] = set()

    def strings(node) -> list[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [node.value]
        if isinstance(node, ast.IfExp):
            return strings(node.body) + strings(node.orelse)
        return []

    for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
        if path.name.startswith("wording_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        loops: dict[str, list[str]] = {}  # loop variable -> the strings it runs over
        for node in ast.walk(tree):
            gens = node.generators if isinstance(node, (ast.ListComp, ast.GeneratorExp)) else \
                [node] if isinstance(node, ast.For) else []
            for g in gens:
                if not isinstance(g.iter, (ast.Tuple, ast.List)):
                    continue
                if isinstance(g.target, ast.Name):
                    loops.setdefault(g.target.id, []).extend(s for e in g.iter.elts for s in strings(e))
                elif isinstance(g.target, ast.Tuple):  # for template, key, target in (("...", ...), ...)
                    for i, name in enumerate(g.target.elts):
                        if isinstance(name, ast.Name):
                            loops.setdefault(name.id, []).extend(
                                s for e in g.iter.elts if isinstance(e, ast.Tuple) and len(e.elts) > i
                                for s in strings(e.elts[i]))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr" and node.args:
                arg = node.args[0]
                texts.update(strings(arg))
                if isinstance(arg, ast.Name) and arg.id in loops:
                    texts.update(loops[arg.id])

    from servicebrief import batch, commentary, delivery, facts, figures, notes, report, sla_settings, ticket_format
    texts.update(ticket_format.TYPES | ticket_format.CHANNELS)
    texts.update(label for label, _ in report._SUMMARY_RATES)
    texts.update(("Opened", "Resolved", "Open at month end"))
    texts.update(report.DRAFT_LINE.values())
    texts.update(report.SOURCE_WORDS.values())
    texts.update((report.NOT_PROVIDED, report.PLACEHOLDER, report.NO_NOTES, report.NONE_RECORDED))
    texts.update(sla_settings.CLOCKS.values())
    texts.update(b[0] for b in figures.AGEING_BUCKETS)
    texts.update(notes.CLIENT_SECTIONS)
    texts.update(facts.SECTION_TITLES.values())
    texts.update(commentary.MODE_WORDS.values())
    texts.update((commentary.CLOUD_PRIVACY, commentary.SENT_NOTHING, commentary.SENT_CLOUD))
    texts.update((batch.READY, batch.WARN, batch.PROBLEM, batch.SKIPPED))
    texts.update(batch.ADVICE)
    texts.update(batch.ADVICE.values())
    texts.update((delivery.OTHER, delivery.CANDIDATE, delivery.ASSISTED, delivery.TOO_FEW, delivery.SLA_UNKNOWN, report.ELAPSED_NOTE))
    texts.update(("Not reassigned", "Reassigned"))  # the groups in report._hours_go
    return texts
