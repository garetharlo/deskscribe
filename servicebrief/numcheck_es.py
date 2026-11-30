"""The number check for Spanish commentary (rules in docs/number-check.md, "Spanish").

Spanish is checked more strictly than English and German: a sentence is kept only when the check understands ALL of
it. In short:
  - every word must be on the list below (so an unknown number word, direction, quantifier or opinion cannot slip
    through);
  - every number must match a figure of the measure, priority / type / channel / age group and month it is said of;
    when a part of a sentence could be read two ways it is removed;
  - every direction ("subió", "menos"), "sin cambios", target claim and "most frequent" claim must be proved by a
    figure, and a change must say which way it went;
  - a sentence with nothing that can be checked is removed.
The price is that good sentences with unusual wording are removed too (each is listed in the internal copy).

Number format: decimal comma; thousands with a full stop (1.416) or a space (1 416); "85,3 %". "1,416" is one point
four one six.
"""
from __future__ import annotations

import re
import unicodedata

from servicebrief.numcheck import PRIORITY_NAMES, Fact, _approx_ok, _rounds_to, _topic

MONTHS_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre")
_MONTH_NUMBER = {**{m: i + 1 for i, m in enumerate(MONTHS_ES)}, "setiembre": 9}
_MONTH = "(?:" + "|".join(sorted(_MONTH_NUMBER, key=len, reverse=True)) + ")"

# "uno/un/una" is an article too: read as 1 only before a counted noun (below).
_NUMBER_WORDS = {"cero": 0, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
                 "nueve": 9, "diez": 10, "once": 11, "doce": 12}
_BIG_WORDS = (r"\b(?:trece|catorce|quince|dieci\w+|veint\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta"
              r"|noventa|cien|ciento(?!\s*(?:de los|de las)?\s*%)\w*|\w+cient[oa]s|quinient[oa]s|mil|miles|millón"
              r"|millones|docenas?|decenas?|centenar(?:es)?|millar(?:es)?|veintena|treintena|par)\b")
_FRACTIONS = (r"\b(?:mitad|medio|media|tercios?|tercera parte|cuartos?|cuarta parte|quintos?|doble|triple|cuádruple"
              r"|duplic\w+|triplic\w+|cuadruplic\w+|veces)\b")
_VAGUE = r"\b(?:al menos|por lo menos|más o menos|o más|o menos)\b"
_COUNTED = r"(?=(?:tickets?|incidencias?|solicitud|solicitudes|problemas?|cambios?|horas?|días?|puntos?|mes)\b)"

_PLUS = set("subió subieron sube suben subido subida subidas aumentó aumentaron aumenta aumentan aumentado aumento "
            "aumentos creció crecieron crece crecen crecido crecimiento incrementó incrementaron incrementa "
            "incrementan incrementado incremento incrementos repuntó repunte más mayor mayores superior superiores "
            "alza".split())
_MINUS = set("bajó bajaron baja bajan bajado bajada disminuyó disminuyeron disminuye disminuyen disminuido "
             "disminución descendió descendieron desciende descienden descendido descenso cayó cayeron cae caen caído "
             "caída redujo redujeron reduce reducen reducido reducción retrocedió retroceso menos menor menores "
             "inferior inferiores".split())
_GOOD = set("mejoró mejoraron mejora mejoran mejorado mejoría mejor mejores".split())
_BAD = set("empeoró empeoraron empeora empeoran empeorado empeoramiento peor peores".split())
_DIRECTIONS = _PLUS | _MINUS | _GOOD | _BAD
_DIRECTION_NOUNS = set("aumento incremento descenso disminución reducción caída subida bajada repunte retroceso "
                       "mejora empeoramiento crecimiento mejoría".split())

_PLAIN_WORDS = """el la los las lo un una unos unas uno de del a al en con por para sobre que se su sus le les y e
pero mientras aunque este esta estos estas
fue fueron era eran es son está están estaba estaban ha han había habían hubo hay quedó quedaron quedaban queda
quedan siguen seguían permanecen permanecían situó situaron registró registraron registra tuvo tuvieron tiene tienen
pasó pasaron supone supuso representa representan representó muestran
ticket tickets tipo canal prioridad prioridades grupo antigüedad edad
abrió abrieron abierto abiertos abierta abiertas nuevo nuevos entrantes creados cerrado cerrados resolvió resolvieron
resuelto resueltos solucionados reabrió reabrieron reabierto reabiertos reapertura reaperturas reasignó reasignaron
reasignado reasignados reasignación reasignaciones imputó imputaron imputada imputadas planificadas previstas extra
horas hora h días día vacaciones enfermedad festivo festivos ausencia ausencias
sla objetivo objetivos resolución respuesta tiempo mediano mediana primer contacto pendiente pendientes resolver
mes meses anterior pasado final cierre inicio principio comienzo vista anual año cifras cifra dato número total
general global conjunto casos
ahora aún todavía hasta desde respecto comparación comparado frente porcentaje porcentual porcentuales puntos punto
ciento pp p aproximadamente alrededor cerca torno casi algo poco ya
no ni sin nunca ningún ninguna ninguno tampoco nada nadie jamás todos todas cada demás otras otros""".split()
_VOCABULARY = frozenset(_PLAIN_WORDS) | frozenset(_DIRECTIONS)

_NUM = re.compile(r"(?<![\w.,'’])([+\-]?)(\d{1,3}(?:[. ]\d{3})+(?!\d)(?:,\d+)?|\d+(?:,\d+)?)")
_UNIT = re.compile(r"\s*(%|por ciento\b|puntos? porcentual(?:es)?\b|puntos?\b|p\. ?p\.|pp\b|horas?\b|h\b|días?\b)")
_NOUN = re.compile(r"\s*(tickets?|meses|mes|prioridades)\b")
_APPROX = ((r"(?:aproximadamente|alrededor del?|alrededor|cerca del?|en torno al?|unos|unas)(?: el)?\s*$", "about"),
           (r"(?:algo |poco )?más del?\s*$", "over"), (r"(?:algo |poco )?menos del?\s*$", "under"),
           (r"casi(?: el| un)?\s*$", "almost"))
_APPROX_LEFT = r"\b(?:aproximadamente|alrededor|torno|casi)\b"
# Words that are only understood in one place: anywhere else they say something the check cannot prove.
_ONLY_AS = (r"\bprimer\b(?! contacto)", r"\b(?:algo|poco)\b(?! (?:más|menos) del? (?:el )?\d)")
# A comparison is only understood with last month (or with last month's figure): not "más que P1", "frente a ...".
_THAN = (r"\b(?:más|menos|mayor|menor|mejor|peor|superior|inferior)\b(?: \w+){0,3}? que\b(?! (?:en )?(?:el mes (?:anterior|"
         r"pasado)|(?:los |las )?\d[\d.,]*(?: ?%)? (?:del|el|en el) mes (?:anterior|pasado)))")
_AGAINST = (r"\b(?:respecto (?:a|al|del)|(?:en )?comparación con|comparado con|frente (?:a|al))\b(?! (?:el )?(?:mes (?:anterior|"
            r"pasado)\b|(?:los |las )?\d))")

_SAME = (r"sin cambios(?: (?:respecto (?:al|del)|en comparación con el|frente al) mes (?:anterior|pasado))?",
         r"(?:los|las) mism[oa]s que (?:en )?el mes (?:anterior|pasado)",
         r"(?:igual|lo mismo) que (?:en )?el mes (?:anterior|pasado)",
         r"no (?:cambió|cambiaron|varió|variaron|ha variado|ha cambiado)(?: respecto al mes (?:anterior|pasado))?",
         r"se (?:mantuvo|ha mantenido) (?:estable|igual)", r"se (?:mantuvieron|han mantenido) (?:estables|iguales)")
_THE_TARGET = r"(?:su |el )(?=objetivo)"
_CLAIMS = (
    ("below", r"(?:por debajo|inferior(?:es)?) (?:del |al |(?:de|a) " + _THE_TARGET + r")(?=objetivo)"),
    ("above", r"(?:por encima|superior(?:es)?) (?:del |al |(?:de|a) " + _THE_TARGET + r")(?=objetivo)"),
    ("notmet", r"(?:no (?:se )?(?:ha |han )?(?:cumpli(?:ó|eron|do)|alcanz(?:ó|aron|ado))|incumpli(?:ó|eron)|"
               r"(?:ha|han) incumplido) (?:con )?" + _THE_TARGET),
    ("above", r"(?:super(?:ó|aron)|(?:ha|han) superado) " + _THE_TARGET),
    ("met", r"(?:se )?(?:ha |han )?(?:cumpli(?:ó|eron|do)|alcanz(?:ó|aron|ado)) (?:con )?" + _THE_TARGET),
)
# "SLA de resolución cumplido", "... se cumplió en el 86,9 %": the rate's own name, not a claim about a target.
# Only right after "SLA" ("el objetivo se ha cumplido" stays a claim, which the check then cannot read).
_NEUTRAL_MET = (r"\b(sla(?: de (?:resolución|respuesta))?(?: (?:de|para) zq[a-j]+qz)?) (?:se (?:ha )?)?"
                r"(?:cumpli(?:ó|do) en(?= (?:el|un) \d)|cumplid[oa]\b)")
_SUPERLATIVES = (
    ("type", r"(?<=tipo de ticket )más (?:frecuente|habitual|común)"),
    ("channel", r"(?<=canal )más (?:utilizado|usado|frecuente|habitual)"),
    ("priority", r"(?<=prioridad )con (?:más|el mayor número de)(?= tickets (?:nuevos|abiertos))"),
    ("age", r"(?<=grupo )(?:de (?:mayor|más) antigüedad|(?:de edad )?más antiguo)"),
)

_SPLIT = re.compile(r";|:\s|,\s|\(|\)|\s(?:y|e|pero|aunque|mientras que|mientras|frente al|frente a)\s")
_LAST_MONTH_AFTER = re.compile(r"^\s*(?:tickets?\s+)?(?:pendientes\s+)?(?:(?:el|en el|del|durante el)\s+)"
                               r"mes (?:anterior|pasado)\b")
# "el mes anterior" as the time spoken of, not as what is compared with ("que el mes anterior", "respecto del ...")
_LAST_MONTH_BEFORE = re.compile(r"(?<!\bque )(?<!\bcon )(?<!\bal )(?<!\ba )(?<!\bque en )(?<!\brespecto )"
                                r"\b(?:el|en el|durante el|del) mes (?:anterior|pasado)\b")
_COMPARED = r"\bque (?:en )?(?:los |las )?\d[\d.,]*(?: ?%)?(?: tickets)? (?:del|el|en el) mes (?:anterior|pasado)"


def _of_last_month(text: str) -> bool:
    """True when the text speaks of last month's own doings ("el mes anterior subió"), not of a comparison with it."""
    return bool(_LAST_MONTH_BEFORE.search(re.sub(_COMPARED, " ", text)))


_START = r"\b(?:inicio|principio|comienzo)\b"
_BACKLOG_CONTEXT = (r"\b(?:final|cierre|inicio|principio|comienzo|había|habían|queda\w*|quedó|siguen|seguían"
                    r"|permanec\w*|estaban|están|aún|todavía)\b")

_ROOTS = {"opened": {"opened"}, "resolved": {"resolved"}, "backlog": {"backlog_end", "backlog_start", "ageing"},
          "sla_resolution": {"sla_resolution"}, "sla_response": {"sla_response"}, "fcr": {"fcr"},
          "reopened": {"reopened"}, "reassigned": {"reassigned"}, "resolution_time": {"resolution_hours"},
          "booked": {"booked_hours"}, "planned": {"planned_hours"}, "overtime": {"overtime_hours", "overtime_share"},
          "vacation": {"vacation_days"}, "sick": {"sick_days"}, "holiday": {"holiday_days"}, "absence": set(),
          "months_without": set()}
_CHANGE_KEYS = {"opened": "opened.change", "resolved": "resolved.change", "backlog": "backlog_end.change",
                "sla_resolution": "sla_resolution.change_pts", "sla_response": "sla_response.change_pts",
                "resolution_time": "resolution_hours.median.change", "fcr": "fcr.change_pts",
                "reopened": "reopened.change_pts", "reassigned": "reassigned.change_pts"}
_HIGHER_BETTER = {"sla_resolution", "sla_response", "fcr", "resolved"}
_LOWER_BETTER = {"backlog", "resolution_time", "reopened", "reassigned"}


def _normal(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s+", " ", text.replace("−", "-"))  # \s covers no-break and narrow spaces
    return text.strip().lower()


def _parse(raw: str):
    from decimal import Decimal
    s = re.sub(r"[. ]", "", raw).replace(",", ".")
    return Decimal(s), len(s.split(".")[1]) if "." in s else 0


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", text)


class _Marks:
    """Letters-only stand-ins for names and phrases, so their words and digits are not read again."""

    def __init__(self) -> None:
        self.items: dict[str, tuple[str, object]] = {}

    def new(self, kind: str, value=None) -> str:
        n, letters = len(self.items), ""
        while True:
            letters += "abcdefghij"[n % 10]
            n //= 10
            if not n:
                break
        tag = f"zq{letters}qz"
        self.items[tag] = (kind, value)
        return tag

    def sub(self, text: str, pattern: str, kind: str, value=None) -> str:
        return re.sub(pattern, lambda _m: f" {self.new(kind, value)} ", text)

    def found(self, text: str, kind: str) -> list:
        return [self.items[t][1] for t in re.findall(r"zq[a-j]+qz", text)
                if t in self.items and self.items[t][0] == kind]


def _template(low: str, facts: list[Fact]) -> list[str] | None:
    """The fixed sentences without a number to match: checked as a whole. None: not one of them."""
    keys = {f.key: f for f in facts}
    s = low.rstrip(" .")
    m = re.fullmatch(r"no se han indicado objetivos (?:de )?sla( de resolución)? para este cliente", s)
    if m:
        kinds = ("target.resolution",) if m.group(1) else ("target.resolution", "target.response")
        return ["says there are no targets, but targets are set"] if any(k.startswith(kinds) for k in keys) else []
    if s == "este es por ahora el único mes con cifras":
        f = keys.get("year.months")
        return [] if f is not None and f.value == 1 else ["says this is the only month with figures, but it is not"]
    m = re.fullmatch(r"(p[1-4]) tiene muy pocos tickets con dato de sla de (resolución|respuesta) para compararlo con "
                     r"su objetivo \((\d+)\)", s)
    if m:
        pr, kind = m.group(1).upper(), "resolution" if m.group(2) == "resolución" else "response"
        den = keys.get(f"sla_{kind}.{pr}.den")
        ok = (f"target.{kind}.{pr}" in keys and f"sla_{kind}.{pr}" not in keys and den is not None
              and den.value == int(m.group(3)))
        return [] if ok else ["says there are too few tickets, but the figures do not show that"]
    return None


def _name_forms(facts: list[Fact]) -> dict[str, str]:
    """Spanish (lower case) name of every ticket type and channel -> the key used in the facts."""
    from servicebrief.ticket_format import CHANNELS, TYPES
    from servicebrief.wording import tr
    out = {tr(w, "es").lower(): w for w in sorted(TYPES | CHANNELS) + ["not provided"]}
    for f in facts:
        m = re.match(r"opened\.(?:type|channel)\.(.+)$", f.key)
        if m and m.group(1) not in TYPES | CHANNELS | {"not provided"}:
            out[m.group(1).lower()] = m.group(1).lower()  # the export's own value, shown as it is
    return out


def _measures(text: str, marks: _Marks) -> set[str]:
    found: set[str] = set()

    def take(name: str, pattern: str) -> None:
        nonlocal text
        if re.search(pattern, text):
            found.add(name)
            text = re.sub(pattern, " ", text)

    if marks.found(text, "months_without"):
        found.add("months_without")
    take("resolution_time", r"tiempo (?:mediano )?de resolución(?: mediano)?|mediana (?:del tiempo )?de resolución")
    take("fcr", r"(?:(?:resueltos?|resolución) )?(?:en el )?primer contacto")
    take("reopened", r"\b(?:reabiert\w*|reabri\w*|reapertura\w*)")
    take("reassigned", r"\breasign\w*")
    take("overtime", r"horas extra|de las horas imputadas")
    take("booked", r"\bimput\w*")
    take("planned", r"\b(?:planificad\w*|previstas)")
    take("sla_response", r"\brespuesta\b")
    take("sla_resolution", r"\bresolución\b")
    if re.search(r"\bsla\b", text) and not found & {"sla_resolution", "sla_response"}:
        found |= {"sla_resolution", "sla_response"}
    take("vacation", r"\bvacaciones\b")
    take("sick", r"\benfermedad\b")
    take("holiday", r"\bfestiv\w*")
    if re.search(r"\bausencias?\b", text) and not found & {"vacation", "sick", "holiday"}:
        found.add("absence")
    take("backlog", r"\bpendientes?\b|\bsin resolver\b")
    if re.search(r"\babiert\w*", text) and re.search(_BACKLOG_CONTEXT, text):
        take("backlog", r"\babiert\w*")
    take("resolved", r"\b(?:resolvi\w*|resuelt\w*|cerrad\w*|solucionad\w*)")
    if "backlog" in found:
        text = re.sub(r"\babiert\w*", " ", text)
    take("opened", r"\b(?:abri(?:ó|eron)|abiert\w*|nuev[oa]s?\b|entrantes\b|creados\b)")
    return found


def _parts(text: str, marks: _Marks) -> list[dict]:
    """The sentence cut at commas, brackets and joining words. A piece with nothing to check joins the next one."""
    cuts, pos = [], 0
    for m in _SPLIT.finditer(text):
        cuts.append((pos, m.start()))
        pos = m.end()
    cuts.append((pos, len(text)))

    def checkable(chunk: str) -> bool:
        return bool(re.search(r"\d", chunk) or marks.found(chunk, "claim") or marks.found(chunk, "sup")
                    or "same" in [marks.items[t][0] for t in re.findall(r"zq[a-j]+qz", chunk)]
                    or set(_words(chunk)) & _DIRECTIONS)

    spans, start = [], 0
    for a, b in cuts:
        if checkable(text[a:b]):
            spans.append((start, b))
            start = b
    if not spans:
        spans = [(0, len(text))]
    else:
        spans[-1] = (spans[-1][0], len(text))

    out: list[dict] = []
    months: set[str] = set()
    year = False
    for a, b in spans:
        chunk = text[a:b]
        measures = _measures(chunk, marks)
        quals: list[str] = []
        for tag in re.findall(r"zq[a-j]+qz", chunk):
            kind, value = marks.items[tag]
            if kind in ("name", "prio", "age") and value not in quals:
                quals.append(value)
            if kind == "month":
                months.add(f"month:{value}")
        year = year or bool(re.search(r"\bvista anual\b|\baño\b", chunk))
        if out:
            prev = out[-1]
            if not measures:
                measures = set(prev["measures"])
                if not quals:
                    quals = list(prev["quals"])
            elif not quals and not re.search(r"\b(?:general|global|en total|en conjunto)\b", chunk):
                priorities = [q for q in prev["quals"] if q in PRIORITY_NAMES]
                quals = priorities
        out.append({"start": a, "end": b, "text": chunk, "measures": measures, "quals": quals, "year": year,
                    "months": months, "verified": False, "pairs": []})
    out[-1]["end"] = len(text) + 1
    return out


def _word_signs(words: list[str], measures: set[str]) -> tuple[set[int], bool]:
    """(the directions the words give, True when a better/worse word has no direction for these measures)."""
    good = 1 if measures and measures <= _HIGHER_BETTER else -1 if measures and measures <= _LOWER_BETTER else 0
    signs, unknown = set(), False
    for w in words:
        if w in _PLUS:
            signs.add(1)
        elif w in _MINUS:
            signs.add(-1)
        elif w in _GOOD or w in _BAD:
            if good:
                signs.add(good if w in _GOOD else -good)
            else:
                unknown = True
    return signs, unknown


def _candidates(facts: list[Fact], part: dict, qual: str | None, noun: str | None, near_target: bool) -> list[Fact]:
    """The facts a number in this part may be: right measure, right priority / type / channel / age / month."""
    measures = part["measures"]
    months = part["months"]
    if noun == "meses" or noun == "mes":
        key = "year.months_without" if "months_without" in measures else "year.months"
        return [f for f in facts if f.key == key and not qual and not months]
    if noun == "prioridades":
        return [f for f in facts if f.key == "priorities" and not qual]
    if "months_without" in measures:
        return [f for f in facts if f.key == "year.months_without"]
    out = []
    for f in facts:
        root, quals, _when = _topic(f)
        if root == "target":
            if not near_target:
                continue
            kind = f.key.split(".")[1]
            named = [k for k in ("resolution", "response") if f"sla_{k}" in measures]
            if named and kind.replace("respond_hours", "response").replace("resolve_hours", "resolution") not in named:
                continue
        elif near_target:
            continue
        wanted = ({qual.lower() if qual not in PRIORITY_NAMES else qual} if qual else set()) | months
        if quals != wanted:
            continue
        if root == "target":
            out.append(f)
            continue
        if part["year"]:
            bits = f.key.split(".")
            if root != "year" or not set(bits[1:]) & measures:
                continue
        elif root == "year":
            continue
        elif measures:
            if not any(root in _ROOTS[m] for m in measures):
                continue
        elif not (qual and root in ("opened", "ageing")):
            continue
        out.append(f)
    return out


def check_sentence(sentence: str, facts: list[Fact], allowed_phrases=()) -> list[str]:
    """The reasons this Spanish sentence is not backed by the facts; [] only when all of it could be verified."""
    low = _normal(sentence)
    template = _template(low, facts)
    if template is not None:
        return template
    marks = _Marks()
    text = low

    # business hours, age groups: names with digits, not figures
    from servicebrief.figures import AGEING_BUCKETS
    from servicebrief.wording import tr
    ages = {tr(b[0], "es").lower(): b[0] for b in AGEING_BUCKETS}
    for phrase in sorted({p.lower() for p in allowed_phrases} | set(ages), key=len, reverse=True):
        kind, value = ("age", ages[phrase]) if phrase in ages else ("phrase", None)
        text = marks.sub(text, r"(?<![\w.,])" + re.escape(phrase) + r"(?!\w)", kind, value)

    # dates
    text = re.sub(r"\b24\s*x\s*7\b|\b24/7\b|\b(?:figura|tabla)\s+\d+\b", " ", text)
    reasons: list[str] = []
    for pat in (r"\b\d{4}-\d{2}-\d{2}\b", r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b", r"\b\d{1,2}/\d{1,2}\b",
                r"(?<![\d.,])\d{1,2}\.(?:0[1-9]|1[0-2])\.(?!\d)", r"\b\d{1,2}\.?\s*[º°ª]", r"\bdía \d{1,2}\b",
                r"\b(?:\d{1,2}|primero) de " + _MONTH + r"\b", r"\b" + _MONTH + r" \d{1,2}\b(?![.,]\d)"):
        for m in re.finditer(pat, text):
            reasons.append(f"names a date ({m.group(0).strip()!r}); dates are not in the figures")
        text = re.sub(pat, " ", text)
    if reasons:
        return reasons
    text = re.sub(r"\b(" + _MONTH + r")(?: del?)? (?:19|20)\d\d\b", r"\1", text)
    text = re.sub(r"\baño (?:19|20)\d\d\b", "año", text)
    text = re.sub(r"\b(?:19|20)\d\d-(0[1-9]|1[0-2])\b(?!-\d)|\b(0?[1-9]|1[0-2])/(?:19|20)\d\d\b",
                  lambda m: f" {marks.new('month', int(m.group(1) or m.group(2)))} ", text)

    # fixed phrases and names
    text = text.replace("; se muestran como huecos", " ")
    text = marks.sub(text, r"\bmeses sin cifras\b", "months_without")
    for pat in _SAME:
        text = marks.sub(text, r"\b" + pat + r"\b", "same")
    for name, key in sorted(_name_forms(facts).items(), key=lambda kv: -len(kv[0])):
        plural = "(?:s|es)?" if not name.endswith("ud") else "(?:es)?"
        if name == "solicitud":
            plural = "(?:es)?"
        text = marks.sub(text, r"(?<!\w)" + re.escape(name) + plural + r"(?!\w)", "name", key.lower())
    text = re.sub(r"\bp([1-4])\b", lambda m: f" {marks.new('prio', 'P' + m.group(1))} ", text)
    for name, number in _MONTH_NUMBER.items():
        text = marks.sub(text, r"\b" + name + r"\b", "month", number)
    text = re.sub(r"\s+", " ", text).strip()

    # target claims, comparisons with last month, "most frequent"
    for claim, pat in _CLAIMS:
        text = re.sub(r"\b" + pat, lambda _m: f"{marks.new('claim', claim)} ", text)
    text = re.sub(r"\b(?:por encima|superior(?:es)?) (?:del|al) (?=mes (?:anterior|pasado))", "más que el ", text)
    text = re.sub(r"\b(?:por debajo|inferior(?:es)?) (?:del|al) (?=mes (?:anterior|pasado))", "menos que el ", text)
    text = re.sub(_NEUTRAL_MET, lambda m: m.group(1) + (" en" if m.group(0).endswith(" en") else ""), text)
    text = re.sub(r"\bcumplimiento(?= del sla\b)", " ", text)
    for group, pat in _SUPERLATIVES:
        text = re.sub(pat, lambda _m, g=group: marks.new("sup", g), text)

    # "con menos tickets", "el de más ...", "la mayor ...": a most/least claim other than the ones just above
    most = re.search(r"\b(?:el|la|los|las|con|que|de) (?:más|menos|mayor|menor|mejor|peor)\b(?! del? )", text)
    if most:
        return [f"{most.group(0)!r}: a target or comparison claim the check cannot read"]

    # numbers in words
    for pat, why in ((_BIG_WORDS, "a number written in words (only two to twelve are read); write it as digits"),
                     (_FRACTIONS, "a fraction or multiple; write the figure as digits"),
                     (_VAGUE, "a form the check cannot read")):
        m = re.search(pat, text)
        if m:
            reasons.append(f"{m.group(0)!r}: {why}")
    if reasons:
        return reasons
    text = re.sub(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", lambda m: str(_NUMBER_WORDS[m.group(1)]), text)
    text = re.sub(r"\b(?:un|una|uno) " + _COUNTED, "1 ", text)
    text = re.sub(r"\b(?:ningún|ninguna|ninguno) " + _COUNTED, "0 ", text)

    # anything the check cannot read
    odd = re.search(r"[^\w\s.,;:()%+\-–—'\"«»’“”!]|_", text)
    if odd:
        return [f"{odd.group(0)!r}: a form the check cannot read"]
    form = re.search(r"\d\s*[-–—:/x]\s*\d", text)
    if form:
        return [f"{form.group(0)!r}: a form the check cannot read"]
    unknown = list(dict.fromkeys(w for w in _words(text) if w not in marks.items and w not in _VOCABULARY))
    if unknown:
        return [f"{w!r}: a word the check cannot verify" for w in unknown[:3]]
    for pat in _ONLY_AS:
        m = re.search(pat, text)
        if m:
            return [f"{m.group(0)!r}: a word the check cannot verify"]
    for pat in (_THAN, _AGAINST):
        m = re.search(pat, text)
        if m:
            return [f"{m.group(0)!r}: a target or comparison claim the check cannot read"]
    leftover = re.search(r"\b(?:no|ni|nunca|ningún|ninguna|ninguno|tampoco|nada|nadie|jamás)\b|\bsin\b(?! resolver)",
                         text)
    if leftover:
        return [f"{leftover.group(0)!r}: a negation the check cannot verify"]
    claims = marks.found(text, "claim")
    every = re.search(r"\b(?:todos|todas|cada)\b", text)
    others = re.search(r"\b(?:demás|otras|otros)\b", text)
    if (every or others) and not claims:
        return [f"{(every or others).group(0)!r}: a claim about all or other items that cannot be verified"]

    parts = _parts(text, marks)
    by_key = {f.key: f for f in facts}
    for part in parts:
        checkable = (re.search(r"\d", part["text"]) or set(_words(part["text"])) & _DIRECTIONS
                     or marks.found(part["text"], "claim"))
        if len(part["measures"]) > 1 and checkable:
            return ["more than one measure in one part, so the figures cannot be told apart"]

    # "de 32 a 25": the first figure is the earlier one
    roles: dict[int, str] = {}
    n = r"[+\-]?\d[\d.]*(?:,\d+)?"
    pair = re.compile(r"\b(?:de|desde|del) (?:el )?(" + n + r")(?: ?%| horas| tickets?(?: pendientes)?)? (?:a|al|hasta) "
                      r"(?:el )?(" + n + r")")
    for m in pair.finditer(text):
        roles[m.start(1)], roles[m.start(2)] = "from", "to"

    numbers = list(_NUM.finditer(text))
    covered = {i for m in numbers for i in range(m.start(), m.end())}
    if any(c.isdigit() and i not in covered for i, c in enumerate(text)):
        return [f"{re.search(r'[^ ]*[0-9][^ ]*', text).group(0)!r}: a number written in a form that cannot be read"]

    checked = 0
    approx_used: set[int] = set()
    pair_values: dict[int, list] = {}
    for index, m in enumerate(numbers):
        part_index, part = next((i, p) for i, p in enumerate(parts) if p["start"] <= m.start() < p["end"])
        sign_written, raw = m.group(1), m.group(2)
        rest = text[m.end():]
        if re.match(r"[.,'’]\d|\d", rest):
            reasons.append(f"{raw + rest[:2]!r}: a number written in a form that cannot be read")
            continue
        value, dec = _parse(raw)
        um = _UNIT.match(rest)
        unit = um.group(1) if um else None
        unit = ("%" if unit in ("%", "por ciento") else "pts" if unit and ("punto" in unit or unit.startswith("p"))
                else "hours" if unit and unit.startswith("h") else "days" if unit else None)
        unit_end = m.end() + (um.end() if um else 0)
        nm = _NOUN.match(text[unit_end:]) if unit is None else None
        noun = nm.group(1) if nm else None
        previous_end = numbers[index - 1].end() if index else 0
        next_start = numbers[index + 1].start() if index + 1 < len(numbers) else len(text)
        before = text[max(part["start"], previous_end):m.start()]
        clause_before = text[part["start"]:m.start()]
        after = text[unit_end:max(unit_end, min(part["end"], next_start))]
        shown = (sign_written + raw + (um.group(0) if um else "")).strip()
        role = roles.get(m.start())

        approx = None
        for pat, kind in _APPROX:
            am = re.search(r"\b" + pat, before)
            if am:
                approx = kind
                approx_used.add(m.start() - len(before) + am.start())
                before = before[:am.start()]
                break
        before_words = _words(before)
        last = before_words[-1] if before_words else ""
        after_words = _words(after)[:4]
        after_signs = [w for w in after_words if w in _DIRECTIONS]

        is_change = False
        if role:
            pass
        elif sign_written or after_signs:
            is_change = True
        elif last in ("a", "al", "hasta") or before_words[-2:] == ["a", "el"]:
            is_change = False
        elif last in ("de", "del", "desde") and len(before_words) > 1 and before_words[-2] in _DIRECTIONS:
            if before_words[-2] not in _DIRECTION_NOUNS:
                reasons.append(f"{shown!r}: a form the check cannot read")  # "bajó de 25" with no "a ..."
                continue
            is_change = True
        elif set(before_words) & _DIRECTIONS and (last in _DIRECTIONS or last in ("en", "un", "una", "unos", "el")):
            is_change = True
        if unit == "pts":
            is_change = True
        if is_change and _of_last_month(part["text"]):
            reasons.append(f"{shown!r} is in the figures, but not for what this sentence says")
            continue

        sign = 0
        if is_change:
            signs, unknown_good = _word_signs([w for w in before_words if w in _DIRECTIONS] + after_signs,
                                              part["measures"])
            if sign_written:
                signs.add(1 if sign_written == "+" else -1)
            if len(signs) > 1:
                reasons.append("points both up and down in one part")
                continue
            if unknown_good and not signs:
                reasons.append("says which way something went, but the check cannot verify it")
                continue
            sign = signs.pop() if signs else 0

        # after "objetivo" in the same part a number can only be the target
        near_target = bool(re.search(r"\bobjetivos?\b", clause_before) or re.match(r"\s*(?:de|como) objetivo\b", after))
        in_part = [x for x in numbers if part["start"] <= x.start() < part["end"]]
        quals = part["quals"]
        qual = quals[0] if quals else None
        if len(quals) > 1:
            if len(in_part) != len(quals):
                reasons.append("more than one priority, type or channel in one part, so the figures cannot be told "
                               "apart")
                continue
            qual = quals[[x.start() for x in in_part].index(m.start())]
        pool = _candidates(facts, part, qual, noun, near_target)

        if unit == "%":
            pool = [f for f in pool if f.unit == ("change_pct" if is_change else "pct")]
        elif unit == "pts":
            pool = [f for f in pool if f.unit == "pts"]
        elif unit in ("hours", "days"):
            pool = [f for f in pool if f.unit == unit and (f.key.endswith(".change") == is_change
                                                           or _topic(f)[0] == "target")]
        else:
            pool = [f for f in pool if f.unit == ("count_change" if is_change else "count")]
        if not re.search(r"\d(?: tickets)? de (?:los )?$", clause_before):
            pool = [f for f in pool if not f.key.endswith(".den")]  # "13 de 280": the 280 only after "13 de"

        if not is_change:
            def when(f: Fact) -> str:
                return _topic(f)[2]
            starts = bool(re.search(_START, part["text"]))
            if role == "from":
                pool = [f for f in pool if when(f) in ("before", "start") or _topic(f)[0] in ("year", "target")]
            elif role == "to":
                pool = [f for f in pool if when(f) == "now"]
            elif _LAST_MONTH_AFTER.match(after) or _LAST_MONTH_BEFORE.search(clause_before):
                pool = [f for f in pool if when(f) == "before"]
            elif starts:
                # "20 al inicio del mes y 25 al final": each number takes the word next to it
                near = re.match(r"[^\d]{0,30}?\b(inicio|principio|comienzo|final|cierre)\b", after)
                word = near.group(1) if near else "inicio"
                pool = [f for f in pool if when(f) == ("now" if word in ("final", "cierre") else "start")]
            else:
                pool = [f for f in pool if when(f) == "now"]
        elif "backlog" in part["measures"]:
            # the backlog's change is against month start in one section and against last month in another
            has_before = "backlog_end.before" in by_key
            if (has_before and re.search(_START, text)) or (not has_before
                                                            and re.search(r"mes (?:anterior|pasado)", text)):
                pool = []
        elif re.search(_START, text):
            pool = []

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
        if sign_written == "-" and not is_change and not any(f.value < 0 for f in sized):
            reasons.append(f"{shown!r}: a change in the wrong direction")
            continue
        if is_change:
            if not sign and any(f.value != 0 for f in sized):
                reasons.append(f"{shown!r}: a change without saying which way it went")
                continue
            if sign and not any((f.value > 0) == (sign > 0) and f.value != 0 for f in sized):
                reasons.append(f"{shown!r}: a change in the wrong direction")
                continue
            part["verified"] = True
        if role:
            pair_values.setdefault(part_index, []).append((role, value))
        checked += 1

    for am in re.finditer(_APPROX_LEFT, text):
        if not any(start <= am.start() <= start + 25 for start in approx_used):
            reasons.append(f"{am.group(0)!r}: a form the check cannot read")
    if reasons:
        return reasons

    # directions and "unchanged": proved by the measure's change, a from/to pair or a checked change figure
    for index, part in enumerate(parts):
        chunk = re.sub(r"\b(?:algo |poco )?(?:más|menos) del?(?= (?:el )?\d)", " ", part["text"])
        words = [w for w in _words(chunk) if w in _DIRECTIONS]
        same = any(marks.items[t][0] == "same" for t in re.findall(r"zq[a-j]+qz", chunk))
        if not words and not same:
            continue
        measures, quals = part["measures"], part["quals"]
        if re.search(r"(?<!qz )\bobjetivos?\b", chunk):  # "the target rose": targets have no change figure
            return ["says which way something went, but the check cannot verify it"]
        if measures != {"backlog"} and re.search(_START, text) and (same or not part["verified"]):
            return ["says which way something went, but the check cannot verify it"]  # only the backlog has a start
        if _of_last_month(chunk):  # "el mes anterior subió": the changes are this month's
            return ["says which way something went, but the check cannot verify it"]
        signs, unknown_good = _word_signs(words, measures)
        if unknown_good:
            return ["says which way something went, but the check cannot verify it"]
        if len(signs) > 1 or (signs and same):
            return ["points both up and down in one part"]
        measure = next(iter(measures)) if len(measures) == 1 else None
        key = _CHANGE_KEYS.get(measure)
        if part["year"] or part["months"]:
            key = None
        elif quals:
            key = f"opened.{quals[0]}.change" if measure == "opened" and len(quals) == 1 \
                and quals[0] in PRIORITY_NAMES else None
        if measure == "backlog":
            has_before = "backlog_end.before" in by_key
            if (has_before and re.search(_START, text) and not part["verified"] and pair_values.get(index) is None) \
                    or (not has_before and re.search(r"mes (?:anterior|pasado)", text)):
                key = None
        fact = by_key.get(key) if key else None
        name = (measure or "").replace("_", " ")
        pairs = pair_values.get(index, [])
        pair_ok = False
        if len(pairs) == 2 and signs:
            values = dict(pairs)
            if "from" in values and "to" in values:
                start, end, sign = values["from"], values["to"], next(iter(signs))
                if (sign > 0 and end <= start) or (sign < 0 and end >= start):
                    word = "up" if sign > 0 else "down"
                    return [f"says it went {word}, but it went from {start} to {end}"]
                pair_ok = True
        zero = fact is not None and abs(fact.value) < (0.05 if fact.unit in ("pts", "hours") else 1e-9)
        if same:
            if fact is None:
                return ["says which way something went, but the check cannot verify it"]
            if not zero:
                return [f"says {name} did not change, but it did"]
            checked += 1
        elif signs:
            sign = next(iter(signs))
            if fact is not None and not pair_ok:
                if zero or (fact.value > 0) != (sign > 0):
                    return [f"says {name} went {'up' if sign > 0 else 'down'}, but it did not"]
            elif not (pair_ok or part["verified"]):
                return ["says which way something went, but the check cannot verify it"]
            checked += 1

    # target claims
    sentence_kinds = [kind for kind, pattern in (("resolution", r"\bresolución\b"), ("response", r"\brespuesta\b"))
                      if re.search(pattern, text)]
    for part in parts:
        for claim in marks.found(part["text"], "claim"):
            kinds = [k for k in ("resolution", "response") if f"sla_{k}" in part["measures"]]
            if len(kinds) != 1:
                kinds = sentence_kinds
            if len(kinds) != 1:
                return ["a claim about a target without saying which one (resolution or response)"]
            if part["months"] or any(q not in PRIORITY_NAMES for q in part["quals"]):
                return ["'objetivo': a target or comparison claim the check cannot read"]
            why = _target_claim(claim, kinds[0], part, by_key, bool(every), bool(others))
            if why:
                return [why]
            checked += 1

    # "most frequent type", "priority with most new tickets", "oldest age group"
    elsewhen = (marks.found(text, "month") or _LAST_MONTH_BEFORE.search(text)
                or re.search(r"\bvista anual\b|\baño\b|" + _START, text)
                or any(p["measures"] - {"opened"} for p in parts))  # the claim is about this month's new tickets
    for group in marks.found(text, "sup"):
        if group != "age" and elsewhen or not _superlative_ok(group, marks.found(text, "name"), marks.found(text, "prio"), marks.found(text, "age"),
                               facts):
            return ["says something is the most common, but the figures do not show that"]
        checked += 1

    leftover = re.search(r"\b(?:cumpl\w*|incumpl\w*|alcanz\w*|super\w*|encima|debajo|inferior\w*)", text)
    if leftover:
        return [f"{leftover.group(0)!r}: a target or comparison claim the check cannot read"]
    if not checked:
        return ["nothing in this sentence can be checked against the figures"]
    return []


def _target_claim(claim: str, kind: str, part: dict, by_key: dict, every: bool, others: bool) -> str | None:
    """None when the claim about the target is true; otherwise the reason."""
    holds = {"above": lambda v, t: v > t, "met": lambda v, t: v >= t,
             "below": lambda v, t: v < t, "notmet": lambda v, t: v < t}[claim]
    word, opposite = ("met", "missed") if claim in ("above", "met") else ("missed", "met")

    def judge(pr: str | None):
        """(value, target), or "none" (no target), "small" (too few tickets) or "unknown" (no figure)."""
        tkey = f"target.{kind}.{pr}" if pr else f"target.{kind}"
        vkey = f"sla_{kind}.{pr}" if pr else f"year.sla_{kind}" if part["year"] else f"sla_{kind}"
        if tkey not in by_key:
            return "none"
        if vkey not in by_key:
            return "small" if vkey + ".den" in by_key else "unknown"
        return by_key[vkey].value, by_key[tkey].value

    priorities = [q for q in part["quals"] if q in PRIORITY_NAMES]
    if every or others:
        targets = [pr for pr in PRIORITY_NAMES if f"target.{kind}.{pr}" in by_key]
        cannot = "'todas': a claim about all or other items that cannot be verified"
        if priorities or not targets or word != "met" or part["year"]:
            return cannot
        results = {pr: judge(pr) for pr in targets}
        if others and not every:
            missed = [pr for pr, r in results.items()
                      if r == "unknown" or isinstance(r, tuple) and not holds(*r)]
            # a priority with too few tickets cannot be one of "the others" that met it, but one must have a figure
            if not any(isinstance(r, tuple) for r in results.values()):
                return cannot
            return (f"says the other priorities met their {kind} target, but {', '.join(missed)} did not"
                    if missed else None)
        bad = [pr for pr, r in results.items() if not (isinstance(r, tuple) and holds(*r))]
        return (f"says every priority met its {kind} target, but {', '.join(bad)} did not or had too few tickets to "
                "say") if bad else None
    for pr in priorities or [None]:
        who = pr or "overall"
        result = judge(pr)
        if result == "small":
            return f"says {who} {word} its {kind} target, but there are too few tickets to say"
        if result == "none":
            return f"says {who} {word} a {kind} target, but no such target is set"
        if result == "unknown":
            return "nothing in this sentence can be checked against the figures"
        if not holds(*result):
            if claim == "above" and result[0] == result[1]:
                return f"says {who} is above its {kind} target, but it is not"
            return f"says {who} {word} its {kind} target, but it {opposite} it"
    return None


def _superlative_ok(group: str, names: list, priorities: list, ages: list, facts: list[Fact]) -> bool:
    from servicebrief.figures import AGEING_BUCKETS
    if group == "age":
        return set(ages) == {AGEING_BUCKETS[-1][0]}
    if group == "priority":
        items = {f.key.split(".")[1]: f.value for f in facts if re.fullmatch(r"opened\.P[1-4]", f.key)}
        named = set(priorities)
    else:
        items = {f.key.split(".", 2)[2].lower(): f.value for f in facts if f.key.startswith(f"opened.{group}.")}
        named = set(names)
    if len(named) != 1 or not items:
        return False
    value = items.get(next(iter(named)))
    return value is not None and value > 0 and value == max(items.values())
