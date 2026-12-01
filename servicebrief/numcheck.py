"""The number check (rules in docs/number-check.md).

Every sentence of commentary passes through here before it goes into a report. A sentence is kept only when every
number in it is backed by a fact from the figures table, and by a fact about what the sentence talks about: the
measure it names (opened, backlog, resolution SLA ...), the priority, type, channel or month it names, and this month
or last month. Rounding, approximation words, the direction of a change, claims about targets, and German and Swiss
number formats are all understood. Spanish has its own, stricter check (numcheck_es.py). The check never edits a sentence: it keeps it or removes it, and says why.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal


@dataclass(frozen=True)
class Fact:
    key: str
    value: float | int
    unit: str  # count, count_change, pct, pts, change_pct, hours, days
    label: str = ""


@dataclass
class CheckResult:
    kept: str
    removed: list[tuple[str, list[str]]] = field(default_factory=list)


UNITS = ("count", "count_change", "pct", "pts", "change_pct", "hours", "days")
CHANGE_UNITS = ("count_change", "pts", "change_pct")
PRIORITY_NAMES = ("P1", "P2", "P3", "P4")

MONTHS_EN = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
             "november", "december")
MONTHS_DE = ("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september", "oktober",
             "november", "dezember")
_MONTH_NUMBER = {**{m: i + 1 for i, m in enumerate(MONTHS_EN)}, **{m: i + 1 for i, m in enumerate(MONTHS_DE)},
                 "maerz": 3}
_MONTH = "(?:" + "|".join(sorted(_MONTH_NUMBER, key=len, reverse=True)) + ")"

_WORDS_EN = {"zero": 0, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "eleven": 11, "twelve": 12}
_WORDS_DE = {"null": 0, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9,
             "zehn": 10, "elf": 11, "zwölf": 12}
# Larger numbers in words are not read; a sentence with one is removed (write it as digits).
_BIG_WORDS = {"en": r"\b(?:thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty"
                    r"|sixty|seventy|eighty|ninety|hundreds?|thousands?|dozens?)\b",
              "de": r"\b\w*(?:zwanzig|dreißig|dreissig|vierzig|fünfzig|sechzig|siebzig|achtzig|neunzig|hundert"
                    r"|tausend)\w*\b|\b(?:drei|vier|fünf|sech|sieb|acht|neun)zehn\b"}
_NONE_TICKETS = {"en": r"\bno\s+(?:\w+\s+)?tickets?\b", "de": r"\bkein\w*\s+(?:\w+\s+)?tickets?\b"}
_FRACTIONS = [(r"\bhalf\b|\bhälfte\b", 50.0, "half"),
              (r"\b(?:a|one) third\b|\bdrittel\b", 100 / 3, "a third"),
              (r"\b(?:a|one) quarter\b|\bviertel\b", 25.0, "a quarter")]
_MULTIPLES = [(r"\bdoubl(?:ed|es|ing)\b|\btwice as (?:many|high|much|large|long)\b|\bverdoppel\w*|\bdoppelt so\b",
               90, 110, "doubled"),
              (r"\btripl(?:ed|es|ing)\b|\bverdreifach\w*", 190, 210, "tripled"),
              (r"\bhalv(?:ed|es|ing)\b|\bhalbier\w*", -55, -45, "halved")]

# Direction words. +1 / -1: the sign they give a change; 0: a change with no sign.
_PLUS = ("up rose risen rising rises rise increased increases increasing increase grew grown grows growing growth "
         "gain gained gains climbed climbs climbing jumped jumps surged higher more bigger larger longer slower plus "
         "gestiegen stieg stiegen steigt steigen angestiegen anstieg zugenommen zunahme gewachsen wuchs wächst "
         "angewachsen erhöht erhöhte erhöhten erhöhung gesteigert steigerung mehr höher größer länger langsamer expanded "
         "expands expanding vergrößert vergrössert ausgeweitet").split()
_MINUS = ("down fell fallen falls falling fall decreased decreases decreasing decrease dropped drops drop dropping "
          "declined declines declining decline shrank shrunk shrinks reduced reduces reduction dipped dips slipped "
          "slips eased lower fewer less smaller shorter faster quicker minus gesunken sank sanken sinkt sinken gefallen "
          "fiel fielen fällt zurückgegangen rückgang abgenommen abnahme verringert verringerte verringerung reduziert "
          "reduzierte weniger niedriger kleiner kürzer schneller verkleinert contracted").split()
_GOOD = "improved improvement improves improving better verbessert verbesserte verbesserung besser".split()
_BAD = ("worsened worsens worse deteriorated deteriorates deteriorating verschlechtert verschlechterte "
        "verschlechterung schlechter").split()
_UNSIGNED = ["by", "um", *_GOOD, *_BAD]  # good/bad get a sign from the measure named (see _signs_for)
SIGN = {**{w: 1 for w in _PLUS}, **{w: -1 for w in _MINUS}, **{w: 0 for w in _UNSIGNED}}
_LEVEL = {"to", "from", "at", "auf", "von", "bei"}  # a level follows: no change words are looked for
_LEVEL_WEAK = {"is", "was", "were", "are", "war", "waren", "lag", "liegt"}  # only words after the number count
_SAME = r"\b(?:unchanged|the same|flat|stable|steady|remained level|did not change|unverändert|gleich geblieben|stabil|konstant)\b"

# Approximation words (longest first): kind is about / over / under / almost.
_APPROX = [("just over", "over"), ("just under", "almost"), ("close to", "about"), ("more than", "over"),
           ("less than", "under"), ("fewer than", "under"), ("mehr als", "over"), ("weniger als", "under"),
           ("about", "about"), ("around", "about"), ("roughly", "about"), ("approximately", "about"),
           ("some", "about"), ("etwa", "about"), ("rund", "about"), ("ungefähr", "about"), ("ca.", "about"),
           ("nearly", "almost"), ("almost", "almost"), ("fast", "almost"), ("knapp", "almost"),
           ("beinahe", "almost"), ("over", "over"), ("above", "over"), ("über", "over"), ("under", "under"),
           ("below", "under"), ("unter", "under")]
_APPROX_PHRASES = r"\b(?:more than|less than|fewer than|mehr als|weniger als)\b"

_UNIT_RE = re.compile(r"\s*(%|percentage points?|percentage pts|pct points?|per ?cent|percent|prozentpunkte?n?|prozent"
                      r"|points?|pts\b|pp\b|punkte?n?|hours?\b|h\b|stunden\b|std\.|days?\b|tage?n?\b)", re.I)


def _unit_of(word: str | None) -> str | None:
    if word is None:
        return None
    w = word.lower()
    if "point" in w or "pts" in w or w.startswith("prozentpunkt") or w == "pp" or w.startswith("punkt"):
        return "pts"
    if w == "%" or w.replace(" ", "") in ("percent", "prozent"):
        return "%"
    if w.startswith("hour") or w == "h" or w == "stunden" or w == "std.":
        return "hours"
    if w.startswith("day") or w.startswith("tag"):
        return "days"
    return None


# What a sentence talks about: measure words -> fact roots (the part of a fact key before the first dot).
MEASURE_GROUPS = {
    "opened": (r"\bopened\b|\bopening\b|\bnew tickets?\b|\bincoming\b|\beröffnet\w*|\bneue\w* tickets?\b"
               r"|\beingegangen\w*|\beingang\w*", ("opened",)),
    "resolved": (r"\bresolved\b|\bclosed\b|\bgelöst\w*|\berledigt\w*|\babgeschlossen\w*", ("resolved",)),
    "backlog": (r"\bbacklog\b|\bopen tickets?\b|\bopen at\b|\bstill open\b|\b(?:were|are|is|was) open\b|\brückstand\w*"
                r"|\boffene\w*|\boffen\b", ("backlog_end", "backlog_start", "ageing")),
    "sla_resolution": (r"\bresolution sla\b|\bresolution targets?\b|\blösungs-?sla\b|\blösungsziel\w*",
                       ("sla_resolution",)),
    "sla_response": (r"\bresponse sla\b|\bresponse targets?\b|\breaktions-?sla\b|\breaktionsziel\w*",
                     ("sla_response",)),
    "fcr": (r"\bfirst[- ]contact\b|\berstlösung\w*|\bfcr\b", ("fcr",)),
    "reopened": (r"\breopen\w*|\bwieder\s?(?:ge)?öffnet\w*|\bwiedereröffnet\w*", ("reopened",)),
    "reassigned": (r"\breassign\w*|\bweitergeleitet\w*|\bneu zugewiesen\w*|\bumgeleitet\w*", ("reassigned",)),
    "resolution_time": (r"\bresolution times?\b|\bmedian\b|\blösungszeit\w*|\btime to resolve\b",
                        ("resolution_hours",)),
    "booked": (r"\bbooked\b|\bgebucht\w*", ("booked_hours",)),
    "planned": (r"\bplanned\b|\bgeplant\w*", ("planned_hours",)),
    "overtime": (r"\bovertime\b|\büberstunden\w*", ("overtime_hours", "overtime_share")),
    "absence": (r"\babsence\b|\babwesenheit\w*", ("vacation_days", "sick_days", "holiday_days")),
    "vacation": (r"\bvacation\b|\bferien\w*|\burlaub\w*", ("vacation_days",)),
    "sick": (r"\bsick\b|\bkrank\w*", ("sick_days",)),
    "holiday": (r"\bpublic holidays?\b|\bholiday days?\b|\bfeiertag\w*", ("holiday_days",)),
    "year": (r"\byear view\b|\bjahresansicht\w*|\bover the year\b|\bmonths\b|\bmonate\w*", ("year",)),
}
_GENERIC_SLA = r"\bsla\b"
KNOWN_ROOTS = {r for _p, roots in MEASURE_GROUPS.values() for r in roots} | {"target", "year", "priorities"}
_TARGET_WORD = r"\btargets?\b|\bziel\w*"
_ALWAYS = ("priorities",)
# Measures whose change (this month against last) a direction word can be checked against.
DIRECTION_KEYS = {"opened": "opened.change", "resolved": "resolved.change", "backlog": "backlog_end.change",
                  "sla_resolution": "sla_resolution.change_pts", "sla_response": "sla_response.change_pts",
                  "resolution_time": "resolution_hours.median.change"}
MEASURES = DIRECTION_KEYS  # the name used in docs/number-check.md

_LAST_MONTH_AFTER = re.compile(r"^\s*(?:in |of |from |for |on )?(?:the )?(?:last|previous|prior) month\b"
                               r"|^\s*(?:a|one) month (?:earlier|before)\b|^\s*(?:im|des|vom|aus dem) vormonat", re.I)
_LAST_MONTH_ANY = re.compile(r"\b(?:last|previous|prior) month|\bvormonat", re.I)

_DATE_PATTERNS = [
    r"\b\d{4}-\d{2}-\d{2}\b",
    r"\b\d{1,2}\.\d{1,2}\.(?:\d{4}|\d{2})\b",
    r"\b\d{1,2}/\d{1,2}/\d{2,4}\b",
    r"\b\d{1,2}(?:st|nd|rd|th)\b",
    r"\b(?:0?[1-9]|[12]\d|3[01])\.?\s+" + _MONTH + r"\b",
    r"\b" + _MONTH + r"\s+(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?\b(?![\d.,'’])",
]
_DATE_DE = [r"(?<![\d.,])\d{1,2}\.(?:0[1-9]|1[0-2])\.(?!\d)"]  # "am 15.10." (German only: "85.10." is a number)
_IGNORE_PATTERNS = [
    r"\bP[1-4]\b",
    r"\b(?:figure|fig\.|table|abbildung|abb\.|tabelle)\s+\d+\b",
    r"\b24\s*x\s*7\b", r"\b24/7\b",
    _MONTH + r"\s+(?:19|20)\d\d\b",
    r"\b(?:19|20)\d\d-(?:0[1-9]|1[0-2])\b(?!-\d)",
    r"\b(?:0?[1-9]|1[0-2])/(?:19|20)\d\d\b",
]
# A year: 1990-2099 written with no separator and with no unit or "tickets" after it ("2026 tickets" is checked as a
# number). The table writes counts with separators (2,026 / 2.026), so a bare 2026 is a year.
_YEAR = re.compile(r"(?<![\d.,'’])(?:199\d|20\d\d)(?![\d.,'’])(?!" + _UNIT_RE.pattern + r"|\s*tickets?\b)", re.I)

_NUM = {
    "en": re.compile(r"(?<![\w.,'’])([+\-−]?)(\d{1,3}(?:[,'’]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"),
    "de": re.compile(r"(?<![\w.,'’])([+\-−]?)(\d{1,3}(?:[.'’   ]\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"),
}


def _parse(raw: str, lang: str) -> tuple[Decimal, int]:
    if lang == "de":
        s = re.sub(r"[.'’   ]", "", raw).replace(",", ".")
    else:
        s = re.sub(r"[,'’]", "", raw)
    dec = len(s.split(".")[1]) if "." in s else 0
    return Decimal(s), dec


def _rounds_to(fact_value: float, written: Decimal, dec: int) -> bool:
    """Round-half-up and round-half-even on the decimal value, and also the way the report's own tables print it
    (Python's float formatting: 85.35 is stored as 85.3499... and printed "85.3")."""
    f = abs(Decimal(repr(float(fact_value))))
    q = Decimal(1).scaleb(-dec)
    printed = Decimal(f"{abs(float(fact_value)):.{dec}f}")
    return written in (f.quantize(q, ROUND_HALF_UP), f.quantize(q, ROUND_HALF_EVEN), printed)


def _approx_ok(kind: str, fact_value: float, written: Decimal, dec: int, percent: bool = False) -> bool:
    """Counts and hours: about = within 5%, over/under = within 10%, almost = within 5% below. Percentages and
    points: about = within 1 point, over/under = within 2 points, almost = within 2 points below."""
    f, v = abs(float(fact_value)), float(written)
    near, wide = (min(1.0, max(0.5, 0.05 * v)), 2.0) if percent else (0.05 * v, 0.10 * v)
    if kind == "about":
        return abs(f - v) <= near or _rounds_to(fact_value, written, dec)
    if kind == "over":
        return v < f <= v + wide
    if kind == "under":
        return v - wide <= f < v
    return v - (wide if percent else near) <= f <= v  # almost


def _words(text: str) -> list[str]:
    """Lower-case words; a full stop is kept only on the abbreviation "ca." (an approximation word)."""
    out = []
    for t in re.findall(r"[a-zäöüß.']+", text.lower()):
        t = t if t == "ca." else t.strip(".'")
        if t:
            out.append(t)
    return out


def _clause_before(text: str) -> str:
    return re.split(r"[;:()—–]|,\s", text)[-1]


def _clause_after(text: str) -> str:
    return re.split(r"[;:()—–.,!?]|\d", text)[0]


def _blank(text: str, pattern: str, flags=re.I) -> str:
    return re.sub(pattern, lambda m: " " * len(m.group(0)), text, flags=flags)


# ----------------------------------------------------------------------------------------------------------------
# What the facts are about

def _topic(f: Fact) -> tuple[str, frozenset[str], str]:
    """(root, qualifiers, when): root is the key's first part; qualifiers are the priority, ticket type, channel,
    age group or month the fact is for; when is "before" (last month), "start" (month start) or "now"."""
    parts = f.key.split(".")
    quals = {p for p in parts if p in PRIORITY_NAMES}
    for i, p in enumerate(parts[:-1]):
        if p in ("type", "channel"):
            quals.add(parts[i + 1].lower())
    if parts[0] == "ageing" and len(parts) > 1:
        quals.add(".".join(parts[1:]).lower())
    if parts[0] == "year" and len(parts) > 1 and re.fullmatch(r"\d{4}-\d{2}", parts[1]):
        quals.add(f"month:{int(parts[1][5:])}")
    when = "before" if "before" in parts else "start" if parts[0] == "backlog_start" else "now"
    return parts[0], frozenset(quals), when


def _named_roots(low: str) -> tuple[set[str], set[str]]:
    """(fact roots the sentence names, measure groups it names)."""
    groups = {g for g, (pat, _r) in MEASURE_GROUPS.items() if re.search(pat, low)}
    if re.search(_GENERIC_SLA, low) and not groups & {"sla_resolution", "sla_response"}:
        groups |= {"sla_resolution", "sla_response"}
    roots = {r for g in groups for r in MEASURE_GROUPS.get(g, ("",))[1]} if groups else set()
    if "sla_resolution" in groups:
        roots.add("sla_resolution")
    if "sla_response" in groups:
        roots.add("sla_response")
    return roots, groups


_HIGHER_BETTER = {"sla_resolution", "sla_response", "fcr", "resolved"}
_LOWER_BETTER = {"backlog", "resolution_time", "reopened", "reassigned"}


def _signs_for(groups: set[str]) -> dict[str, int]:
    """The sign words, with "better"/"worse" ("improved", "verschlechtert" ...) given the sign that fits the measure
    named: up for SLA met, down for the backlog or a resolution time. Unknown when no measure, or both kinds."""
    signs = dict(SIGN)
    good = 1 if groups and groups <= _HIGHER_BETTER else -1 if groups and groups <= _LOWER_BETTER else 0
    for w in _GOOD:
        signs[w] = good
    for w in _BAD:
        signs[w] = -good
    return signs


def _german_names() -> dict[str, str]:
    """English age group, ticket type or channel (lower case) -> its German name in the report (lower case), from
    wording_de.py: a German sentence names them in German."""
    from servicebrief.figures import AGEING_BUCKETS
    from servicebrief.ticket_format import CHANNELS, TYPES
    from servicebrief.wording import tr
    words = [b[0] for b in AGEING_BUCKETS] + sorted(TYPES | CHANNELS) + ["not provided"]
    return {w.lower(): tr(w, "de").lower() for w in words if tr(w, "de").lower() != w.lower()}


def _named_quals(original: str, facts: list[Fact]) -> set[str]:
    named = set(re.findall(r"\bP[1-4]\b", original))
    low = original.lower()
    german = _german_names()
    for f in facts:
        for q in _topic(f)[1]:
            if q in PRIORITY_NAMES or q.startswith("month:"):
                continue
            if re.search(r"(?<!\w)" + re.escape(q) + r"(?:s|es)?(?!\w)", low) or (
                    q in german and re.search(r"(?<!\w)" + re.escape(german[q]) + r"(?:s|es|n|en)?(?!\w)", low)):
                named.add(q)  # German name too: "über 30 Tage", "Anfrage(n)", "Telefon"
    for name, number in _MONTH_NUMBER.items():
        if re.search(r"\b" + name + r"\b", low):
            named.add(f"month:{number}")
    return named


# ----------------------------------------------------------------------------------------------------------------

_CLAUSE_SPLIT = re.compile(r"[;,]\s|\s(?:and|but|while|whereas|und|aber|während|wobei|sowie)\s")


def _clauses(text: str, facts: list[Fact], marked: dict[str, str]) -> list[dict]:
    """The sentence cut into clauses; each says which measures, priorities/types/channels/months and target it names.
    A clause that names no measure takes the measures of the nearest clause before it ("rose to 296, up from 275");
    a clause with no number is joined to the next one ("P1 and P2 tickets were 1 and 16")."""
    low = text.lower()
    cuts, pos = [], 0
    for m in _CLAUSE_SPLIT.finditer(low):
        cuts.append((pos, m.start()))
        pos = m.end()
    cuts.append((pos, len(low)))
    spans, start = [], 0
    for a, b in cuts:  # a part without a number belongs to the next one
        if re.search(r"\d", low[a:b]):
            spans.append((start, b))
            start = b
    if not spans:
        spans = [(0, len(low))]
    else:
        spans[-1] = (spans[-1][0], len(low))
    months = {q for q in _named_quals(low, facts) if q.startswith("month:")}
    out: list[dict] = []
    for a, b in spans:
        part = text[a:b]
        own_roots, own_groups = _named_roots(part.lower())
        part_p = re.sub(r"prio([a-d])", lambda m: "P" + str("abcd".index(m.group(1)) + 1), part)
        part_p = re.sub(r"zph([a-j]+)", lambda m: marked.get(m.group(0), m.group(0)), part_p)
        own_quals = _named_quals(part_p, facts)
        inherited = not own_roots
        roots, quals = set(own_roots), own_quals
        if own_roots and any("year" in c["roots"] for c in out):
            roots.add("year")  # "In the 3 months of the year view, 22 tickets were opened and 21 resolved"
        if inherited:
            prev = next((c for c in reversed(out) if c["roots"]), None)
            if prev:
                roots = set(prev["roots"])
                if not own_quals:
                    quals = set(prev["quals"])
        own_nonmonth = {q for q in own_quals if not q.startswith("month:")}
        out.append({"start": a, "end": b, "roots": roots, "groups": own_groups, "quals": quals | months,
                    "target": bool(re.search(_TARGET_WORD, part.lower())),
                    "only_qualified": inherited and bool(roots) and bool(own_nonmonth)})
    out[0]["start"], out[-1]["end"] = 0, len(low) + 1
    return out


def check_sentence(sentence: str, facts: list[Fact], lang: str = "en", allowed_phrases=()) -> list[str]:
    """The reasons this sentence is not backed by the facts; [] when it passes."""
    if lang not in _NUM and lang != "es":
        raise ValueError(f"lang must be 'en', 'de' or 'es' (got {lang!r})")
    bad = [f for f in facts if f.unit not in UNITS]
    if bad:
        raise ValueError(f"unknown fact unit {bad[0].unit!r} for {bad[0].key}")
    if lang == "es":
        from servicebrief import numcheck_es  # imported late: it uses this module's helpers
        return numcheck_es.check_sentence(sentence, facts, allowed_phrases)
    reasons: list[str] = []
    original = sentence
    quals_named = _named_quals(original, facts)
    roots_named, groups_named = _named_roots(original.lower())
    target_named = bool(re.search(_TARGET_WORD, original.lower()))
    signs = _signs_for(groups_named)

    text = sentence
    marked: dict[str, str] = {}  # an allowed phrase becomes a letters-only marker; its words still name a type or age
    for phrase in sorted(allowed_phrases, key=len, reverse=True):
        def mark(m):
            tag = "zph" + "".join("abcdefghij"[int(d)] for d in str(len(marked)))
            marked[tag] = m.group(0)
            return " " + tag + " "
        text = re.sub(re.escape(phrase), mark, text, flags=re.I)
    for pat in _DATE_PATTERNS + (_DATE_DE if lang == "de" else []):
        for m in re.finditer(pat, text, re.I):
            reasons.append(f"names a date ({m.group(0).strip()!r}); dates are not in the figures")
        text = _blank(text, pat)
    text = re.sub(r"\bP([1-4])\b", lambda m: " prio" + "abcd"[int(m.group(1)) - 1] + " ", text, flags=re.I)
    for pat in _IGNORE_PATTERNS:
        text = _blank(text, pat)
    text = _YEAR.sub(lambda m: " " * len(m.group(0)), text)
    if lang == "de":  # "nahm um 39 ab", "ging um 3 zurück": the sign word is split in two
        text = re.sub(r"\b(nahm|nimmt|nahmen|nehmen)\b([^.;,]*?)\b(ab|zu)\b",
                      lambda m: ("sank " if m.group(3).lower() == "ab" else "stieg ") + m.group(2), text, flags=re.I)
        text = re.sub(r"\b(ging|geht|gingen)\b([^.;,]*?)\bzurück\b", lambda m: "sank " + m.group(2), text,
                      flags=re.I)

    low = text.lower()
    m = re.search(_BIG_WORDS[lang], low)
    if m:
        reasons.append(f"{m.group(0)!r}: a number written in words (only two to twelve are read); "
                       "write it as digits")
    for pat, lo, hi, word in _MULTIPLES:
        if re.search(pat, low):
            if not any(f.unit == "change_pct" and lo <= f.value <= hi for f in facts):
                reasons.append(f"{word!r} is not backed by the figures")
            text = _blank(text, pat)
    low = text.lower()
    for pat, target, word in _FRACTIONS:
        if re.search(pat, low):
            if not any(f.unit == "pct" and abs(f.value - target) <= 3 for f in facts):
                reasons.append(f"{word!r} is not backed by the figures")
            text = _blank(text, pat)
    words = _WORDS_DE if lang == "de" else _WORDS_EN
    text = re.sub(r"\b(" + "|".join(words) + r")\b",
                  lambda m: str(words[m.group(1).lower()]).ljust(len(m.group(0))), text, flags=re.I)
    # "no tickets were reopened" says 0
    text = re.sub(_NONE_TICKETS[lang], lambda m: "0" + m.group(0)[len(m.group(0).split()[0]):], text, flags=re.I)

    clauses = _clauses(text, facts, marked)

    def about(f: Fact, cl: dict) -> bool:
        roots_named, quals_named, target_named = cl["roots"], cl["quals"], cl["target"]
        root, quals, _when = _topic(f)
        if root in _ALWAYS:
            return True
        if root not in KNOWN_ROOTS:  # a fact the report does not make: not restricted by topic
            return not quals or bool(quals & quals_named)
        if roots_named and root not in roots_named and not (root == "target" and target_named) \
                and not (root == "year" and "year" in roots_named):
            return False
        if root == "target" and not target_named:
            return False
        if quals:
            return bool(quals & quals_named)
        return not cl["only_qualified"]

    from_to: list[tuple[str, Decimal]] = []
    prev: tuple[int, bool, int] | None = None  # (end of the last number and its unit, was it a change, its sign)
    for m in _NUM[lang].finditer(text):
        sign_written, raw = m.group(1), m.group(2)
        rest = text[m.end():]
        if re.match(r"[.,'’]\d", rest):
            reasons.append(f"{raw + rest[:2]!r}: a number written in a form that cannot be read")
            continue
        value, dec = _parse(raw, lang)
        um = _UNIT_RE.match(rest)
        unit = _unit_of(um.group(1)) if um else None
        after_text = rest[um.end():] if um else rest
        before_clause = _clause_before(text[:m.start()])
        before_words = _words(before_clause)[-4:]
        after_words = _words(_clause_after(after_text))[:3]
        cl = next((c for c in clauses if c["start"] <= m.start() < c["end"]), clauses[-1])
        topical = [f for f in facts if about(f, cl)]
        shown = (sign_written + raw + (um.group(0) if um else "")).strip()
        last = before_words[-1] if before_words else ""
        if last in ("from", "to", "von", "auf"):
            from_to.append(("from" if last in ("from", "von") else "to", value))

        # Approximation word just before the number (one or two words).
        approx = None
        tail = " ".join(before_words[-2:])
        for phrase, kind in _APPROX:
            if tail == phrase or tail.endswith(" " + phrase) or last == phrase:
                approx = kind
                before_words = before_words[:len(before_words) - len(phrase.split())]  # "more than" is no change
                break
        # Change or level, and the sign of a change.
        is_change, sign = False, 0
        if sign_written:
            is_change, sign = True, (1 if sign_written == "+" else -1)
        if last not in _LEVEL:
            for w in reversed(before_words if last not in _LEVEL_WEAK else []):
                if w in signs:
                    is_change = True
                    sign = sign or signs[w]
            for i, w in enumerate(after_words):
                nxt = after_words[i + 1] if i + 1 < len(after_words) else ""
                if w in signs and nxt in ("from", "von"):
                    break  # "25 is down from 32": 25 is a level
                if w in signs and not (approx and w in ("more", "less", "fewer", "mehr", "weniger")
                                       and re.match(r"\s*\w+\s+(?:than|als)\b", after_text)):
                    is_change = True
                    sign = sign or signs[w]
                    break
                if w in ("above", "below", "under", "over", "über", "unter") and _LAST_MONTH_AFTER.match(
                        " " + " ".join(after_words[i + 1:]) + " " + after_text.split(w, 1)[-1]):
                    is_change, sign = True, (1 if w in ("above", "over", "über") else -1)  # "39 below last month"
                    break
            if prev and not is_change and re.fullmatch(r"\s*(?:\(|,?\s*or|,?\s*oder)\s*", text[prev[0]:m.start()]):
                is_change, sign = prev[1], prev[2]  # "rose by 39 (16.5%)"
        if unit == "pts":
            is_change = True
        prev = (m.end() + (um.end() if um else 0), is_change, sign)

        if unit == "%":
            pool = [f for f in topical if f.unit == ("change_pct" if is_change else "pct")]
        elif unit == "pts":
            pool = [f for f in topical if f.unit == "pts"]
        elif unit in ("hours", "days"):
            pool = [f for f in topical if f.unit == unit and (not is_change or f.key.endswith(".change"))]
        elif is_change:
            pool = [f for f in topical if f.unit == "count_change"
                    or f.unit in ("hours", "days") and f.key.endswith(".change")]
        else:
            pool = [f for f in topical if f.unit in ("count", "count_change", "hours", "days")]
        # A target figure only for a number written next to the word ("target of 90%", "90% target", "Ziel von
        # 90 %"): "P3 SLA met was 85%, above target" must not pass on P3's target of 85%.
        near_target = re.search(_TARGET_WORD, " ".join(before_words[-3:] + after_words[:2]))
        if not near_target:
            pool = [f for f in pool if _topic(f)[0] != "target"]
        if not is_change:  # a level: this month, unless the sentence says last month (or "from")
            def when(f: Fact) -> str:
                root, _q, w = _topic(f)
                return w if root in KNOWN_ROOTS else "any"  # facts the report does not make carry no month
            # "from 498 to 182" / "von 498 auf 182": the first is the earlier figure. A lone "von" is "of"
            # ("Ziel von 90 %"), not "from".
            paired = re.search(r"\b(?:to|auf)\s+[+\-−]?\d", after_text, re.I)
            if last in ("from", "von") and (last == "from" or paired):
                pool = [f for f in pool if when(f) in ("before", "start", "any") or _topic(f)[0] == "year"]
            elif _LAST_MONTH_AFTER.match(after_text):
                pool = [f for f in pool if when(f) in ("before", "any")]
            elif not _LAST_MONTH_ANY.search(before_clause):
                pool = [f for f in pool if when(f) != "before"]

        def size_ok(f: Fact) -> bool:
            return (_approx_ok(approx, f.value, value, dec, f.unit in ("pct", "pts", "change_pct")) if approx
                    else _rounds_to(f.value, value, dec))

        sized = [f for f in pool if size_ok(f)]
        if not sized:
            if any(size_ok(f) for f in facts):
                reasons.append(f"{shown!r} is in the figures, but not for what this sentence says")
            else:
                reasons.append(f"{shown!r} is not in the figures")
            continue
        if sign and is_change:
            if not any((f.value > 0) == (sign > 0) and f.value != 0 for f in sized):
                reasons.append(f"{shown!r}: a change in the wrong direction")

    low = text.lower()
    reasons += _measure_direction(low, facts, quals_named)
    reasons += _from_to_direction(low, from_to)
    reasons += _target_claims(original.lower(), facts, quals_named)
    return reasons


def _signs_in(low: str, groups: set[str] | None = None) -> tuple[bool, bool]:
    low = re.sub(_APPROX_PHRASES, " ", low)
    ws = _words(low)
    signs = _signs_for(groups if groups is not None else _named_roots(low)[1])
    return any(signs.get(w) == 1 for w in ws), any(signs.get(w) == -1 for w in ws)


def _from_to_direction(low: str, from_to: list[tuple[str, Decimal]]) -> list[str]:
    """'rose from 498 to 182': the direction words must agree with the two numbers (only when the sentence has one
    from/to pair and its direction words all point one way)."""
    pairs = [(a[1], b[1]) for a, b in zip(from_to, from_to[1:]) if a[0] == "from" and b[0] == "to"]
    pairs += [(b[1], a[1]) for a, b in zip(from_to, from_to[1:]) if a[0] == "to" and b[0] == "from"]
    if len(pairs) != 1 or pairs[0][0] == pairs[0][1]:
        return []
    start, end = pairs[0]
    plus, minus = _signs_in(low)
    if plus == minus:
        return []
    if plus and end < start:
        return [f"says it went up, but it went from {start} to {end}"]
    if minus and end > start:
        return [f"says it went down, but it went from {start} to {end}"]
    return []


def _measure_direction(low: str, facts: list[Fact], quals_named: set[str]) -> list[str]:
    """Each part of the sentence ("..., and the backlog rose") that names exactly one measure and says which way it
    went must agree with that measure's change on last month. Not for a part that names a priority, type or channel
    (the change facts are for all tickets)."""
    # Ticket types that are everyday words ("did not change", "the other ...") do not count as naming the type.
    if {q for q in quals_named if not q.startswith("month:") and q not in ("change", "other", "problem", "request")}:
        return []
    out = []
    before: list[str] = []
    for part in re.split(r"[;,]\s|\s(?:and|but|while|whereas|und|aber|während|wobei|sowie)\s", low):
        groups = [g for g in _named_roots(part)[1] if g in DIRECTION_KEYS]
        if not groups and len(before) == 1:
            groups = before  # "Tickets opened were 275, unchanged from last month": the measure carries over
        before = groups
        if "sla_resolution" in groups and "sla_response" in groups and not re.search(r"resolution|response|lösung|"
                                                                                     r"reaktion", part):
            continue  # "SLA" alone: which one is meant is not clear
        if len(groups) != 1:
            continue
        fact = next((f for f in facts if f.key == DIRECTION_KEYS[groups[0]]), None)
        if fact is None:
            continue
        plus, minus = _signs_in(part, set(groups))
        same = bool(re.search(_SAME, part))
        name = groups[0].replace("_", " ")
        zero = abs(fact.value) < (0.05 if fact.unit in ("pts", "hours") else 1e-9)
        if same and not plus and not minus and not zero:
            out.append(f"says {name} did not change, but it did")
        elif plus and not minus and (fact.value <= 0 or zero):
            out.append(f"says {name} went up, but it did not")
        elif minus and not plus and (fact.value >= 0 or zero):
            out.append(f"says {name} went down, but it did not")
    return out


_MISSED = (r"\b(?:below|under|short of|missed|misses|miss|not met|did not meet|does not meet|failed|fell short"
           r"|unter\w*|verfehlt\w*|nicht erreicht|nicht eingehalten)\b")
_MET = r"\b(?:met|meets|meet|achieved|reached|above|exceeded|exceeds|over|beat|erreicht\w*|übertroffen|über|oberhalb)\b"
_ALL = r"\b(?:every|all|each|alle\w*|jede\w*)\b"


def _target_claims(low: str, facts: list[Fact], quals_named: set[str]) -> list[str]:
    """'... below the 90% target', 'P2 met its target', 'every priority met its target' must be true."""
    if not re.search(_TARGET_WORD, low):
        return []
    claim = "missed" if re.search(_MISSED, low) else "met" if re.search(_MET, low) else None
    if claim is None:
        return []
    kind = "response" if re.search(r"\bresponse\b|reaktion", low) else "resolution"
    by_key = {f.key: f for f in facts}

    def judge(pr: str | None) -> str | None:
        """'met', 'missed', 'small' (too few tickets to say) or None (no target or no figure)."""
        tkey = f"target.{kind}.{pr}" if pr else f"target.{kind}"
        vkey = f"sla_{kind}.{pr}" if pr else f"sla_{kind}"
        if tkey not in by_key:
            some_set = bool(pr) and any(k.startswith(f"target.{kind}.") for k in by_key)  # "P4 met its target"
            return "none" if vkey in by_key or vkey + ".den" in by_key or some_set else None
        if vkey not in by_key:
            return "small" if vkey + ".den" in by_key else None
        return "met" if by_key[vkey].value >= by_key[tkey].value else "missed"

    prs = sorted(q for q in quals_named if q in PRIORITY_NAMES)
    if re.search(r"\b(?:other|anderen)\b", low) and claim == "met" and not prs:
        bad = [pr for pr in PRIORITY_NAMES if judge(pr) == "missed"]  # "the other priorities met their target"
        if bad:
            return [f"says the other priorities met their {kind} target, but {', '.join(bad)} did not"]
        verdicts = [judge(pr) for pr in PRIORITY_NAMES]
        if "small" in verdicts and "met" not in verdicts:
            return [f"says the other priorities met their {kind} target, but none had enough tickets to say"]
        return []
    if re.search(_ALL, low) and claim == "met" and not prs:
        bad = [pr for pr in PRIORITY_NAMES if judge(pr) in ("missed", "small")]
        if bad:
            return [f"says every priority met its {kind} target, but {', '.join(bad)} did not or had too few "
                    "tickets to say"]
        return []
    if len(prs) > 1:
        return []
    verdict = judge(prs[0] if prs else None)
    who = prs[0] if prs else "overall"
    if verdict == "small":
        return [f"says {who} {claim} its {kind} target, but there are too few tickets to say"]
    if verdict == "none":
        return [f"says {who} {claim} a {kind} target, but no such target is set"]
    if verdict is not None and verdict != claim:
        return [f"says {who} {claim} its {kind} target, but it {verdict} it"]
    return []


_NO_SPLIT_AFTER = ("ca", "z.b", "std", "vs", "approx", "e.g", "i.e", "nr", "abb", "fig", "etc", "bzw", "u.a")


def split_sentences(text: str, lang: str = "en") -> list[str]:
    out, start = [], 0
    capitals = "A-ZÁÉÍÓÚÜÑ¿¡«“" if lang == "es" else "A-ZÄÖÜ"
    for m in re.finditer(r"[.!?](?=\s+[" + capitals + r"0-9„\"'(])", text):
        word = re.findall(r"[\w.]+$", text[start:m.start()])
        last = word[0].lower() if word else ""
        if last.rstrip(".") in _NO_SPLIT_AFTER or lang == "es" and last.rstrip(".") in ("aprox", "p", "p.p"):
            continue
        if lang == "de" and m.group(0) == "." and re.fullmatch(r"[\d.]+", last or "x"):
            continue  # "am 1. Oktober", "am 15.10. war ..."
        out.append(text[start:m.end()].strip())
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def check_text(text: str, facts: list[Fact], lang: str = "en", allowed_phrases=()) -> CheckResult:
    kept, removed = [], []
    for s in split_sentences(text, lang):
        why = check_sentence(s, facts, lang, allowed_phrases)
        if why:
            removed.append((s, why))
        else:
            kept.append(s)
    return CheckResult(" ".join(kept), removed)
