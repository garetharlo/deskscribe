"""The number check for Spanish commentary (rules in docs/number-check.md, "Spanish").

Spanish is checked more strictly than English and German. Only the sentence shapes listed here (SHAPES) are
accepted: the whole sentence must have one of them, and each shape says exactly which figures its numbers, names,
directions and claims must agree with. Everything else is removed, so good sentences with other wording are removed
too (each is listed in the internal copy). Dates and numbers written in words are named as the reason when present.

Number format: decimal comma; thousands with a full stop (1.416) or a space (1 416); "85,3 %". "1,416" is one point
four one six.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from servicebrief.numcheck import PRIORITY_NAMES, Fact, _approx_ok, _rounds_to

MONTHS_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre")
_MONTH = "(?:" + "|".join(MONTHS_ES + ("setiembre",)) + ")"

# Read in "Se abrieron dos tickets."; larger numbers in words are not read.
_NUMBER_WORDS = {"cero": 0, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
                 "nueve": 9, "diez": 10, "once": 11, "doce": 12}
_BIG_WORDS = (r"\b(?:trece|catorce|quince|dieci\w+|veint\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta"
              r"|noventa|cien|ciento(?!\s*(?:de los|de las)?\s*%)\w*|\w+cient[oa]s|quinient[oa]s|mil|miles|millón"
              r"|millones|docenas?|decenas?|centenar(?:es)?|millar(?:es)?|veintena|treintena|par)\b")
_FRACTIONS = (r"\b(?:mitad|medio|media|tercios?|tercera parte|cuartos?|cuarta parte|quintos?|doble|triple|cuádruple"
              r"|duplic\w+|triplic\w+|cuadruplic\w+|veces)\b")

_VAGUE = r"\b(?:al menos|por lo menos|más o menos|o más|o menos)\b"
_N = r"(?:\d{1,3}(?:[. ]\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"
_PCT = r"(?: ?%)"
_K = r"(resolución|respuesta)"
_P = r"(p[1-4])"
_KIND = {"resolución": "resolution", "respuesta": "response"}
_UP = ("más", "subieron", "aumentaron", "subió", "mejoró", "+")
_SHAPE = "a sentence shape the check does not know"

SHAPES: list[tuple[re.Pattern[str], object]] = []


def _shape(pattern: str):
    def add(check):
        SHAPES.append((re.compile(pattern.replace("N#", f"({_N})")), check))
        return check
    return add


class _Check:
    def __init__(self, facts: list[Fact]) -> None:
        self.facts = {f.key: f for f in facts}
        self.reasons: list[str] = []

    def value(self, key: str):
        f = self.facts.get(key)
        return None if f is None else f.value

    def number(self, key: str, written: str, approx: str | None = None, size: bool = False) -> bool:
        # The written number is the figure under `key` (size: of a change, whose sign the direction word gives).
        digits = str(_NUMBER_WORDS[written]) if written in _NUMBER_WORDS else re.sub(r"[. ]", "", written)
        digits = digits.replace(",", ".")
        value, dec = Decimal(digits), len(digits.split(".")[1]) if "." in digits else 0

        def fits(f: Fact) -> bool:
            if not size and f.value < 0:
                return False
            if approx:
                return _approx_ok(approx, f.value, value, dec, f.unit in ("pct", "pts", "change_pct"))
            return _rounds_to(f.value, value, dec)

        fact = self.facts.get(key)
        if fact is not None and fits(fact):
            return True
        if any(fits(f) for f in self.facts.values()):
            self.reasons.append(f"{written!r} is in the figures, but not for what this sentence says")
        else:
            self.reasons.append(f"{written!r} is not in the figures")
        return False

    def direction(self, key: str, word: str) -> None:
        change = self.value(key)
        if change is None or change == 0 or (change > 0) != (word in _UP):
            self.reasons.append("says which way something went, but it did not")

    def unchanged(self, key: str, name: str) -> None:
        change = self.value(key)
        if change is None:
            self.reasons.append("nothing in this sentence can be checked against the figures")
        elif abs(change) >= 0.05:
            self.reasons.append(f"says {name} did not change, but it did")

    def claim(self, kind: str, pr: str | None, claim: str) -> None:
        # claim: "above", "below", "met" or "notmet", about the rate against its target
        who, tail = pr or "overall", f".{pr}" if pr else ""
        word = "met" if claim in ("above", "met") else "missed"
        value, target = self.value(f"sla_{kind}{tail}"), self.value(f"target.{kind}{tail}")
        if target is None:
            self.reasons.append(f"says {who} {word} a {kind} target, but no such target is set")
        elif value is None:
            self.reasons.append(f"says {who} {word} its {kind} target, but there are too few tickets to say")
        elif not {"above": value > target, "met": value >= target, "below": value < target,
                  "notmet": value < target}[claim]:
            if claim == "above" and value == target:
                self.reasons.append(f"says {who} is above its {kind} target, but it is not")
            else:
                opposite = "missed" if word == "met" else "met"
                self.reasons.append(f"says {who} {word} its {kind} target, but it {opposite} it")


# -- counts ----------------------------------------------------------------------------------------------------------

_COUNT = r"(N#|" + "|".join(_NUMBER_WORDS) + r")".replace("N#", _N)
_APPROX = {"alrededor de": "about", "aproximadamente": "about", "casi": "almost", "algo más de": "over",
           "más de": "over"}


@_shape(r"se (abrieron|resolvieron) (?:(" + "|".join(_APPROX) + r") )?((?:" + _N + "|" + "|".join(_NUMBER_WORDS)
        + r")) tickets")
def _count(c, verb, approx, n):
    c.number("opened" if verb == "abrieron" else "resolved", n, _APPROX.get(approx))


@_shape(r"se (abrió|resolvió) (?:un|1) ticket")
def _one(c, verb):
    c.number("opened" if verb == "abrió" else "resolved", "1")


@_shape(r"se abrieron N# tickets y se resolvieron N#")
def _both(c, o, r):
    c.number("opened", o)
    c.number("resolved", r)


@_shape(r"tickets (abiertos|resueltos): N#")
def _listed(c, what, n):
    c.number("opened" if what == "abiertos" else "resolved", n)


@_shape(r"el mes anterior se (abrieron|resolvieron) N# tickets")
def _last_month(c, verb, n):
    c.number(("opened" if verb == "abrieron" else "resolved") + ".before", n)


@_shape(r"se abrieron N# (incidencias|solicitudes|cambios|problemas)")
def _of_type(c, n, noun):
    types = {"incidencias": "incident", "solicitudes": "request", "cambios": "change", "problemas": "problem"}
    c.number(f"opened.type.{types[noun]}", n)


@_shape(r"se reabrieron N#(?: de N#)? tickets")
def _reopened(c, n, of):
    c.number("reopened.num", n)
    if of:
        c.number("reopened.den", of)


@_shape(_P + r" tuvo N# tickets nuevos")
def _priority_count(c, pr, n):
    c.number(f"opened.{pr.upper()}", n)


# -- changes ---------------------------------------------------------------------------------------------------------

@_shape(r"se (abrió|abrieron|resolvió|resolvieron) N# tickets? (más|menos) que en el mes anterior"
        r"(?: \(([+-])N#" + _PCT + r"\))?")
def _more(c, verb, n, word, sign, pct):
    key = "opened" if verb.startswith("abri") else "resolved"
    if c.number(key + ".change", n, size=True):
        c.direction(key + ".change", word)
    if pct and c.number(key + ".change_pct", pct, size=True):
        c.direction(key + ".change", sign)
        c.direction(key + ".change", word)


@_shape(r"tickets abiertos: los mismos que el mes anterior")
def _same_opened(c):
    c.unchanged("opened.change", "opened")


_VERB = r"(subieron|aumentaron|bajaron|disminuyeron)"


@_shape(r"los tickets (abiertos|resueltos) " + _VERB + r" en N#")
def _rose_by(c, what, verb, n):
    key = ("opened" if what == "abiertos" else "resolved") + ".change"
    if c.number(key, n, size=True):
        c.direction(key, verb)


@_shape(r"los tickets (abiertos|resueltos) " + _VERB + r" un N#" + _PCT + r" respecto al mes anterior")
def _rose_pct(c, what, verb, n):
    key = "opened" if what == "abiertos" else "resolved"
    if c.number(key + ".change_pct", n, size=True):
        c.direction(key + ".change", verb)


@_shape(r"se abrieron N# tickets, (más|menos) que los N# del mes anterior")
def _against_last(c, n, word, before):
    c.number("opened", n)
    c.number("opened.before", before)
    c.direction("opened.change", word)


# -- backlog ---------------------------------------------------------------------------------------------------------

@_shape(r"tickets pendientes al (final|inicio) del mes: N#")
def _backlog(c, when, n):
    c.number("backlog_end" if when == "final" else "backlog_start", n)


@_shape(r"al final del mes había N# tickets pendientes")
def _backlog_end(c, n):
    c.number("backlog_end", n)


@_shape(r"los tickets pendientes (pasaron|subieron|aumentaron|bajaron|disminuyeron) de N# a N#")
def _backlog_went(c, verb, a, b):
    # the earlier figure is month start in the backlog section and last month's end in the summary
    start = "backlog_start" if "backlog_start" in c.facts else "backlog_end.before"
    if c.number(start, a) and c.number("backlog_end", b) and verb != "pasaron":
        went = c.value("backlog_end") - c.value(start)
        if went == 0 or (went > 0) != (verb in _UP):
            c.reasons.append("says which way something went, but it did not")


@_shape(r"tickets pendientes en el grupo de mayor antigüedad \(([^()]+)\): N#")
def _oldest(c, bucket, n):
    from servicebrief.figures import AGEING_BUCKETS
    from servicebrief.wording import tr
    oldest = AGEING_BUCKETS[-1][0]
    if bucket != tr(oldest, "es").lower():
        c.reasons.append("says something is the most common, but the figures do not show that")
    else:
        c.number(f"ageing.{oldest}", n)


# -- service levels --------------------------------------------------------------------------------------------------

@_shape(r"el (?:sla de " + _K + r"(?: cumplido)?|cumplimiento del sla de " + _K + r") fue del N#" + _PCT)
def _rate(c, kind, kind2, n):
    c.number(f"sla_{_KIND[kind or kind2]}", n)


@_shape(r"el sla de " + _K + r" se cumplió en el N#" + _PCT + r" de los casos")
def _rate_cases(c, kind, n):
    c.number(f"sla_{_KIND[kind]}", n)


@_shape(r"el sla de " + _K + r" del mes anterior fue del N#" + _PCT)
def _rate_before(c, kind, n):
    c.number(f"sla_{_KIND[kind]}.before", n)


@_shape(r"el sla de " + _K + r" cumplido fue del N#" + _PCT + r", sin cambios respecto al mes anterior")
def _rate_same(c, kind, n):
    key = f"sla_{_KIND[kind]}"
    c.number(key, n)
    c.unchanged(key + ".change_pts", key.replace("_", " "))


@_shape(r"el sla de " + _K + r"(?: cumplido)? fue del N#" + _PCT + r", N# puntos porcentuales (más|menos) que el mes "
        r"anterior")
def _rate_change(c, kind, n, pts, word):
    key = f"sla_{_KIND[kind]}"
    c.number(key, n)
    if c.number(key + ".change_pts", pts, size=True):
        c.direction(key + ".change_pts", word)


@_shape(r"el sla de " + _K + r" (subió|bajó|mejoró|empeoró) N# puntos(?: porcentuales)?")
def _rate_moved(c, kind, verb, pts):
    key = f"sla_{_KIND[kind]}.change_pts"
    if c.number(key, pts, size=True):
        c.direction(key, verb)


@_shape(r"el sla de " + _K + r" fue del N#" + _PCT + r", frente al N#" + _PCT + r" del mes anterior")
def _rate_against(c, kind, n, before):
    key = f"sla_{_KIND[kind]}"
    c.number(key, n)
    c.number(key + ".before", before)


@_shape(r"el sla de " + _K + r" cumplido en la vista anual fue del N#" + _PCT)
def _rate_year(c, kind, n):
    c.number(f"year.sla_{_KIND[kind]}", n)


@_shape(r"el tiempo mediano de resolución fue de N# horas(?:, N# horas (más|menos) que el mes anterior)?")
def _median(c, n, change, word):
    c.number("resolution_hours.median", n)
    if change and c.number("resolution_hours.median.change", change, size=True):
        c.direction("resolution_hours.median.change", word)


_SIDE = {"por debajo": "below", "por encima": "above"}


@_shape(r"el sla de " + _K + r"(?: general)? fue del N#" + _PCT + r", (por debajo|por encima) del objetivo del N#" + _PCT)
def _overall_target(c, kind, n, side, target):
    kind = _KIND[kind]
    c.claim(kind, None, _SIDE[side])
    if not c.reasons:
        c.number(f"sla_{kind}", n)
        c.number(f"target.{kind}", target)


@_shape(r"el sla de " + _K + r" de " + _P + r" fue del N#" + _PCT + r", (por debajo|por encima) de su objetivo del N#"
        + _PCT)
def _priority_target(c, kind, pr, n, side, target):
    kind, pr = _KIND[kind], pr.upper()
    c.claim(kind, pr, _SIDE[side])
    if not c.reasons:
        c.number(f"sla_{kind}.{pr}", n)
        c.number(f"target.{kind}.{pr}", target)


@_shape(_P + r" (no )?cumplió su objetivo de " + _K)
def _priority_met(c, pr, no, kind):
    c.claim(_KIND[kind], pr.upper(), "notmet" if no else "met")


@_shape(r"el sla de " + _K + r" cumplió su objetivo")
def _overall_met(c, kind):
    c.claim(_KIND[kind], None, "met")


@_shape(r"((?:p[1-4], )*p[1-4] y p[1-4]) cumplieron su objetivo de " + _K)
def _named_met(c, names, kind):
    named = re.findall(r"p[1-4]", names)
    if len(set(named)) != len(named):
        c.reasons.append(_SHAPE)
    for pr in named:
        c.claim(_KIND[kind], pr.upper(), "met")


@_shape(r"(todas las|las demás) prioridades con objetivo cumplieron su objetivo de " + _K)
def _all_met(c, which, kind):
    kind = _KIND[kind]
    targeted = [pr for pr in PRIORITY_NAMES if f"target.{kind}.{pr}" in c.facts]
    met = [pr for pr in targeted if c.value(f"sla_{kind}.{pr}") is not None
           and c.value(f"sla_{kind}.{pr}") >= c.value(f"target.{kind}.{pr}")]
    small = [pr for pr in targeted if f"sla_{kind}.{pr}" not in c.facts and f"sla_{kind}.{pr}.den" in c.facts]
    rest = ", ".join(pr for pr in targeted if pr not in met) or "-"
    if which == "todas las":
        if not met or len(met) != len(targeted):
            c.reasons.append(f"says every priority met its {kind} target, but {rest} did not or had too few tickets "
                             "to say")
    elif not met or not small or len(met) + len(small) != len(targeted):
        c.reasons.append(f"says the other priorities met their {kind} target, but {rest} did not")


@_shape(_P + r" tiene muy pocos tickets con dato de sla de " + _K + r" para compararlo con su objetivo \(N#\)")
def _too_few(c, pr, kind, n):
    kind, pr = _KIND[kind], pr.upper()
    if (f"target.{kind}.{pr}" not in c.facts or f"sla_{kind}.{pr}" in c.facts
            or f"sla_{kind}.{pr}.den" not in c.facts):
        c.reasons.append("says there are too few tickets, but the figures do not show that")
    else:
        c.number(f"sla_{kind}.{pr}.den", n)


@_shape(r"no se han indicado objetivos (?:de )?sla( de resolución)? para este cliente")
def _no_targets(c, resolution_only):
    kinds = ("target.resolution",) if resolution_only else ("target.resolution", "target.response")
    if any(k.startswith(kinds) for k in c.facts):
        c.reasons.append("says there are no targets, but targets are set")
    elif "priorities" not in c.facts or any(k.startswith("opened") for k in c.facts):
        # target facts exist only in the service levels section: elsewhere their absence proves nothing
        c.reasons.append("says there are no targets, which only the service levels figures can show")


# -- most ------------------------------------------------------------------------------------------------------------

def _most(c, items: dict[str, float], named: str | None, n: str, key: str) -> None:
    value = items.get(named)
    if value is None or value <= 0 or value != max(items.values()) or list(items.values()).count(value) != 1:
        c.reasons.append("says something is the most common, but the figures do not show that")
    else:
        c.number(key, n)


@_shape(_P + r" fue la prioridad con más tickets nuevos \(N#\)")
def _top_priority(c, pr, n):
    pr = pr.upper()
    items = {k.split(".")[1]: f.value for k, f in c.facts.items() if re.fullmatch(r"opened\.P[1-4]", k)}
    _most(c, items, pr, n, f"opened.{pr}")


@_shape(r"(el tipo de ticket más frecuente|el canal más utilizado) fue (.+) \(N# tickets?\)")
def _top_name(c, what, name, n):
    from servicebrief.wording import data_name
    group = "type" if "tipo" in what else "channel"
    prefix = f"opened.{group}."
    items = {k[len(prefix):]: f.value for k, f in c.facts.items() if k.startswith(prefix)}
    named = next((k for k in items if _normal(data_name(k, "es")) == name), None)
    _most(c, items, named, n, f"{prefix}{named}")


# -- year view and hours ---------------------------------------------------------------------------------------------

@_shape(r"en los N# meses de la vista anual se abrieron N# tickets y se resolvieron N#")
def _year(c, months, o, r):
    c.number("year.months", months)
    c.number("year.opened", o)
    c.number("year.resolved", r)


@_shape(r"este es por ahora el único mes con cifras")
def _only_month(c):
    if c.value("year.months") != 1:
        c.reasons.append("says this is the only month with figures, but it is not")


@_shape(r"meses sin cifras: N#; se muestran como huecos")
def _gaps(c, n):
    c.number("year.months_without", n)


@_shape(r"horas (imputadas|planificadas): N# horas")
def _hours(c, which, n):
    c.number("booked_hours" if which == "imputadas" else "planned_hours", n)


@_shape(r"horas extra: N# horas \(N#" + _PCT + r" de las horas imputadas\)")
def _overtime(c, n, share):
    c.number("overtime_hours", n)
    c.number("overtime_share", share)


@_shape(r"ausencia: N# días? de vacaciones, N# días? de enfermedad y N# días? festivos?")
def _absence(c, vacation, sick, holiday):
    c.number("vacation_days", vacation)
    c.number("sick_days", sick)
    c.number("holiday_days", holiday)


# --------------------------------------------------------------------------------------------------------------------

def _normal(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s+", " ", text.replace("−", "-"))  # \s covers no-break and narrow spaces
    return text.strip().lower()


def _why_unknown(text: str) -> str:
    # The most helpful reason for a sentence that has none of the shapes.
    for pat in (r"\b\d{4}-\d{2}-\d{2}\b", r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b", r"\b\d{1,2}/\d{1,2}\b",
                r"\b(?:\d{1,2}|primero) de " + _MONTH + r"\b"):
        m = re.search(pat, text)
        if m:
            return f"names a date ({m.group(0)!r}); dates are not in the figures"
    for pat, why in ((_BIG_WORDS, "a number written in words (only two to twelve are read); write it as digits"),
                     (_FRACTIONS, "a fraction or multiple; write the figure as digits")):
        m = re.search(pat, text)
        if m:
            return f"{m.group(0)!r}: {why}"
    # Only a better explanation: the sentence is removed either way.
    m = re.search(_VAGUE + r"|[^\w\s.,;:()%+\-'\"]", text)
    if m:
        return f"{m.group(0)!r}: a form the check cannot read"
    m = re.search(r"\d[.,]\d+[.,]\d{1,2}\b|\d\.\d{1,2}\b", text)
    if m:
        return f"{m.group(0)!r}: a number written in a form that cannot be read"
    m = re.search(r"\b(?:no|ni|nunca|ningún|ninguna|tampoco|sin)\b", text)
    if m:
        return f"{m.group(0)!r}: a negation the check cannot verify"
    m = re.search(r"\b(?:todos|todas|cada|demás|otras|otros)\b", text)
    if m:
        return f"{m.group(0)!r}: a claim about all or other items that cannot be verified"
    m = re.search(r"\b(?:cumpl\w*|incumpl\w*|alcanz\w*|super\w*|objetivo\w*|encima|debajo)", text)
    if m:
        return f"{m.group(0)!r}: a target or comparison claim the check cannot read"
    if len(set(re.findall(r"\bp[1-4]\b", text))) > 1:
        return "more than one priority, type or channel in one part, so the figures cannot be told apart"
    if re.search(r"\babiert", text) and re.search(r"\b(?:resuelt|resolvi|pendiente)", text):
        return "more than one measure in one part, so the figures cannot be told apart"
    if re.search(r"\b(?:más|menos|subi\w+|baj\w+|aument\w+|disminu\w+|mejor\w*|empeor\w+)\b", text):
        return "says which way something went, but the check cannot verify it"
    return _SHAPE


def check_sentence(sentence: str, facts: list[Fact], allowed_phrases=()) -> list[str]:
    # The reasons this Spanish sentence is not backed by the facts; [] only for a known shape that is true.
    # allowed_phrases is not needed: the shapes name the only phrase with digits that they accept (the age group).
    text = _normal(sentence)
    text = text[:-1] if text.endswith(".") else text
    for pattern, check in SHAPES:
        m = pattern.fullmatch(text)
        if m:
            c = _Check(facts)
            check(c, *m.groups())
            return list(dict.fromkeys(c.reasons))
    return [_why_unknown(text)]
