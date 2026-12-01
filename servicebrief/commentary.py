"""Commentary for the report (Step 10): the facts table goes in, a few sentences per section come out, and every
sentence passes the number check (numcheck.py) or is removed and listed.

Modes:
  none   - no commentary: each section gets an empty box for the service manager to fill.
  rules  - plain sentences from fixed rules (no AI at all). The default. Every rule sentence must pass the check.
  cloud  - Claude, through the official anthropic SDK. ONLY the facts table leaves the machine: figures with their
           labels, ticket type, channel and priority names. Never the client's name, team names, people or ticket
           text (the prompt is checked for the client and team names before it is sent).
  local  - a model on this computer (or the address given) with an OpenAI-compatible /chat/completions endpoint.

When a model's answer cannot be used (unreadable, refused, cut off, connection lost) the report gets the rule
sentences instead and the internal copy says so; nothing is hidden. A missing SDK, a missing API key or an unknown
model stops the run: that is a setting to fix, not something to work around.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlparse

from servicebrief import leakcheck, numcheck
from servicebrief.facts import INTERNAL_ONLY, SECTION_TITLES, SECTIONS
from servicebrief.figures import AGEING_BUCKETS, PRIORITIES
from servicebrief.numcheck import Fact
from servicebrief.wording import data_name, tr

MODES = ("none", "rules", "cloud", "local")
LANGUAGES = ("en", "de", "es")
_COMMA = ("de", "es")  # decimal comma, full stop between thousands, space before %
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_LOCAL_URL = "http://127.0.0.1:8890/v1"
DEFAULT_LOCAL_MODEL = "gpt-oss-120b"
CLOUD_PRIVACY = ("With --commentary cloud, the figures table (figures with their labels, and the ticket type, "
                 "channel and priority names) is sent to Anthropic's Claude API. The client's name, team names, "
                 "people and ticket text are never sent, and neither are hours or absence (staff data): that "
                 "section's commentary is written by the fixed rules on this computer.")
SENT_NOTHING = "nothing left this computer"
SENT_CLOUD = ("sent to Anthropic's Claude API: the figures table (figures with their labels, ticket type, channel and "
              "priority names); no client name, team names, people or ticket text")
# Sections never sent to a cloud model: hours, overtime and absence are about the service team's staff.
CLOUD_HELD_BACK = ("hours",)


class CommentaryError(ValueError):
    """A setting that stops the run (no SDK, no API key, unknown model, the prompt would leak a name)."""


class PromptLeak(CommentaryError):
    """The prompt would contain a protected word: about this client's data, not a setting. Nothing was sent."""


class DraftFailed(Exception):
    """The model's answer cannot be used; the rules are used instead and the internal copy says why."""


@dataclass
class Commentary:
    mode: str
    language: str
    texts: dict[str, str]
    removed: dict[str, list[tuple[str, list[str]]]] = field(default_factory=dict)
    model: str | None = None
    fallback: str | None = None  # why the rule sentences were used instead of the model's
    empty: list[str] = field(default_factory=list)  # sections the model wrote nothing usable for
    held_back: list[str] = field(default_factory=list)  # sections not sent to the model (rule sentences used)
    sent: str = "nothing left this computer"  # SENT_NOTHING

    def removed_count(self) -> int:
        return sum(len(v) for v in self.removed.values())


# ----------------------------------------------------------------------------------------------------------------
# Number formats (the rule sentences and the model's table use the same ones the check reads)

def fmt_int(v: int, lang: str) -> str:
    s = f"{abs(int(v)):,}"
    return s.replace(",", ".") if lang in _COMMA else s


def fmt_dec(v: float, dec: int, lang: str) -> str:
    s = f"{abs(v):,.{dec}f}"
    if lang in _COMMA:
        s = s.replace(",", "\0").replace(".", ",").replace("\0", ".")
    return s


def fmt_pct(v: float, lang: str, dec: int = 1) -> str:
    return fmt_dec(v, dec, lang) + (" %" if lang in _COMMA else "%")


def fmt_target(v: float, lang: str) -> str:
    """90.0 -> '90%', 95.5 -> '95.5%' (as in the SLA targets table)."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    if lang in _COMMA:
        s = s.replace(".", ",")
    return s + (" %" if lang in _COMMA else "%")


def fmt_value(f: Fact, lang: str) -> str:
    """How a fact is shown to the model."""
    v = f.value
    if f.unit in ("count", "count_change"):
        sign = "+" if v > 0 and f.unit == "count_change" else "-" if v < 0 else ""
        return sign + fmt_int(v, lang)
    if f.unit in ("pct", "change_pct", "pts"):
        sign = "+" if v > 0 and f.unit != "pct" else "-" if v < 0 else ""
        unit = " points" if f.unit == "pts" else "%"
        if lang == "de":
            unit = " Prozentpunkte" if f.unit == "pts" else " %"
        elif lang == "es":
            unit = " puntos porcentuales" if f.unit == "pts" else " %"
        return sign + fmt_dec(v, 1, lang) + unit
    if f.unit == "hours":
        sign = "-" if v < 0 else ""
        return sign + fmt_dec(v, 2 if f.key in ("booked_hours", "planned_hours", "overtime_hours") else 1, lang) \
            + {"en": " hours", "de": " Stunden", "es": " horas"}[lang]
    return fmt_dec(v, 0 if float(v).is_integer() else 1, lang) + {"en": " days", "de": " Tage", "es": " días"}[lang]


def allowed_phrases(sla=None, lang: str = "en") -> list[str]:
    """Phrases with digits that are names, not figures: the ageing buckets and the business hours."""
    out = [tr(b[0], lang) for b in AGEING_BUCKETS]
    if sla is not None:
        out.append(sla.hours_in_words(lang))
    return out


# ----------------------------------------------------------------------------------------------------------------
# The rules (no AI)

def _get(facts: list[Fact], key: str) -> Fact | None:
    return next((f for f in facts if f.key == key), None)


def _dir(v: float, lang: str) -> str:
    if lang == "de":
        return "mehr" if v > 0 else "weniger"
    return "up" if v > 0 else "down"


def _rules_section(section: str, facts: list[Fact], lang: str) -> str:
    if lang == "es":
        from servicebrief import commentary_es  # imported late: it uses this module's number formats
        return commentary_es.rules_section(section, facts)
    g = lambda k: _get(facts, k)  # noqa: E731
    de = lang == "de"
    out: list[str] = []
    if section in ("summary", "volumes"):
        o, r = g("opened"), g("resolved")
        if section == "summary" and o and r:
            out.append(f"Es wurden {fmt_int(o.value, lang)} Tickets eröffnet und {fmt_int(r.value, lang)} gelöst."
                       if de else f"{fmt_int(o.value, lang)} tickets were opened and {fmt_int(r.value, lang)} were "
                                  "resolved.")
        ch, pc = g("opened.change"), g("opened.change_pct")
        if ch and section == "summary":
            if ch.value == 0:
                out.append("Es wurden gleich viele Tickets eröffnet wie im Vormonat (unverändert)." if de else
                           "Tickets opened were the same as last month.")
            else:
                pct = f" ({'+' if ch.value > 0 else '-'}{fmt_pct(pc.value, lang)})" if pc else ""
                out.append(f"Das sind {fmt_int(ch.value, lang)} {_dir(ch.value, lang)} als im Vormonat{pct}." if de
                           else f"Tickets opened were {_dir(ch.value, lang)} {fmt_int(ch.value, lang)} on last "
                                f"month{pct}.")
    if section == "summary":
        for key, en, ger in (("sla_resolution", "Resolution SLA met", "Die Lösungs-SLA wurde zu"),
                             ("sla_response", "Response SLA met", "Die Reaktions-SLA wurde zu")):
            p, pts = g(key), g(key + ".change_pts")
            if not p:
                continue
            tail = ""
            if pts:
                if round(pts.value, 1) == 0:
                    tail = ", unverändert zum Vormonat" if de else ", the same as last month"
                else:
                    word = ("höher" if pts.value > 0 else "niedriger") if de else ("up" if pts.value > 0 else "down")
                    tail = (f", {fmt_dec(pts.value, 1, lang)} Prozentpunkte {word} als im Vormonat" if de
                            else f", {word} {fmt_dec(pts.value, 1, lang)} points on last month")
            out.append(f"{ger} {fmt_pct(p.value, lang)} eingehalten{tail}." if de
                       else f"{en} was {fmt_pct(p.value, lang)}{tail}.")
        m = g("resolution_hours.median")
        if m:
            out.append(f"Die mittlere Lösungszeit (Median) lag bei {fmt_dec(m.value, 1, lang)} Stunden." if de
                       else f"The median resolution time was {fmt_dec(m.value, 1, lang)} hours.")
        e = g("backlog_end")
        if e:
            out.append(f"Am Monatsende waren {fmt_int(e.value, lang)} Tickets offen." if de
                       else f"{fmt_int(e.value, lang)} tickets were open at month end.")
    elif section == "volumes":
        pri = [f for f in facts if re.fullmatch(r"opened\.P[1-4]", f.key)]
        if pri and max(f.value for f in pri) > 0:
            top = max(pri, key=lambda f: f.value)
            pr = top.key.split(".")[1]
            out.append(f"Die meisten neuen Tickets hatte {pr} ({fmt_int(top.value, lang)})." if de
                       else f"{pr} had the most new tickets ({fmt_int(top.value, lang)}).")
        for kind, en, ger in (("type", "The most common ticket type was", "Häufigster Tickettyp war"),
                              ("channel", "The most used channel was", "Häufigster Kanal war")):
            items = [f for f in facts if f.key.startswith(f"opened.{kind}.")]
            if items and max(f.value for f in items) > 0:
                top = max(items, key=lambda f: f.value)
                name = data_name(top.key.split(".", 2)[2], lang)
                out.append(f"{ger} {name} ({fmt_int(top.value, lang)} Tickets)." if de
                           else f"{en} {name} ({fmt_int(top.value, lang)} tickets).")
    elif section == "service_levels":
        out += _service_level_rules(facts, lang)
    elif section == "backlog":
        s, e = g("backlog_start"), g("backlog_end")
        if s and e:
            out.append(f"Am Monatsanfang waren {fmt_int(s.value, lang)} Tickets offen, am Monatsende "
                       f"{fmt_int(e.value, lang)}." if de
                       else f"Open tickets went from {fmt_int(s.value, lang)} at month start to "
                            f"{fmt_int(e.value, lang)} at month end.")
        oldest = AGEING_BUCKETS[-1][0]
        old = g(f"ageing.{oldest}")
        if old and old.value > 0:
            out.append(f"{fmt_int(old.value, lang)} offene Tickets sind in der ältesten Altersgruppe "
                       f"({tr(oldest, lang)})."
                       if de else f"{fmt_int(old.value, lang)} open tickets are in the oldest age group ({oldest}).")
    elif section == "year":
        n, o, r = g("year.months"), g("year.opened"), g("year.resolved")
        if n and o and r:
            if n.value == 1:
                out.append("Dies ist bisher der einzige Monat mit Zahlen." if de
                           else "This is the only month with figures so far.")
            else:
                out.append(f"In den {fmt_int(n.value, lang)} Monaten der Jahresansicht wurden {fmt_int(o.value, lang)}"
                           f" Tickets eröffnet und {fmt_int(r.value, lang)} gelöst." if de
                           else f"In the {fmt_int(n.value, lang)} months of the year view, {fmt_int(o.value, lang)} "
                                f"tickets were opened and {fmt_int(r.value, lang)} resolved.")
        p = g("year.sla_resolution")
        if p:
            out.append(f"Die Lösungs-SLA lag in der Jahresansicht bei {fmt_pct(p.value, lang)}." if de
                       else f"Resolution SLA met for the year view was {fmt_pct(p.value, lang)}.")
        w = g("year.months_without")
        if w:
            out.append(f"Für {fmt_int(w.value, lang)} Monat(e) fehlen Zahlen; sie sind als Lücken gezeigt." if de
                       else f"{fmt_int(w.value, lang)} month(s) have no figures and are shown as gaps.")
    elif section == "hours":
        b, p = g("booked_hours"), g("planned_hours")
        if b and p:
            out.append(f"Gebucht wurden {fmt_dec(b.value, 2, lang)} Stunden, geplant waren {fmt_dec(p.value, 2, lang)}"
                       " Stunden." if de else f"{fmt_dec(b.value, 2, lang)} hours were booked against "
                                              f"{fmt_dec(p.value, 2, lang)} planned hours.")
        ot, share = g("overtime_hours"), g("overtime_share")
        if ot and share:
            out.append(f"Überstunden: {fmt_dec(ot.value, 2, lang)} Stunden ({fmt_pct(share.value, lang)} der gebuchten"
                       " Stunden)." if de else f"Overtime was {fmt_dec(ot.value, 2, lang)} hours "
                                               f"({fmt_pct(share.value, lang)} of booked hours).")
        days = [g("vacation_days"), g("sick_days"), g("holiday_days")]
        if all(days):
            v, s, h = (fmt_dec(f.value, 0 if float(f.value).is_integer() else 1, lang) for f in days)
            out.append(f"Abwesenheit: {v} Ferientage, {s} Krankheitstage und {h} Feiertage." if de
                       else f"Absence: {v} vacation days, {s} sick days and {h} public holiday days.")
    return " ".join(out)


def _pct_against(p: float, t: float, lang: str) -> str:
    """The rate as printed next to its target: 2 decimals when 1 would round onto the target (89.96% is not
    "90.0%, below its target of 90%")."""
    return fmt_pct(p, lang, 2 if f"{p:.1f}" == f"{t:.1f}" and p != t else 1)


def _service_level_rules(facts: list[Fact], lang: str) -> list[str]:
    """Resolution SLA against its targets: overall, then each priority. A priority with too few tickets for a
    percent is named, never counted as having met its target."""
    g = lambda k: _get(facts, k)  # noqa: E731
    de = lang == "de"
    per = [pr for pr in PRIORITIES if g(f"target.resolution.{pr}")]
    overall_t = g("target.resolution")
    if not per and not overall_t:
        return ["Für diesen Kunden wurden keine SLA-Ziele angegeben." if de
                else "No SLA targets were given, so the figures are not compared with a target."]
    out = []
    p = g("sla_resolution")
    if overall_t and p and p.value < overall_t.value:
        out.append(f"Die Lösungs-SLA lag insgesamt bei {_pct_against(p.value, overall_t.value, lang)} und damit "
                   f"unter dem Ziel von {fmt_target(overall_t.value, lang)}." if de
                   else f"Overall resolution SLA met was {_pct_against(p.value, overall_t.value, lang)}, below the "
                        f"target of {fmt_target(overall_t.value, lang)}.")
    below, small = [], []
    for pr in per:
        t, v, den = g(f"target.resolution.{pr}"), g(f"sla_resolution.{pr}"), g(f"sla_resolution.{pr}.den")
        if v is None:
            if den is not None:
                small.append((pr, den))
            continue
        if v.value < t.value:
            below.append(f"Die Lösungs-SLA für {pr} lag bei {_pct_against(v.value, t.value, lang)} und damit unter "
                         f"dem Ziel von {fmt_target(t.value, lang)}." if de
                         else f"{pr} resolution SLA met was {_pct_against(v.value, t.value, lang)}, below its target "
                              f"of {fmt_target(t.value, lang)}.")
    out += below
    for pr, den in small:
        out.append(f"Für {pr} gibt es zu wenige Tickets mit Lösungs-SLA-Wert für einen Vergleich mit dem Ziel "
                   f"({fmt_int(den.value, lang)})." if de
                   else f"{pr} had too few tickets with a resolution SLA figure to compare with its target "
                        f"({fmt_int(den.value, lang)}).")
    met = [pr for pr in per if g(f"sla_resolution.{pr}")]  # only a priority with a figure can have met anything
    if met and not below:
        if len(met) == len(per):
            out.append("Alle Prioritäten mit Ziel haben ihr Lösungsziel erreicht." if de
                       else "Every priority with a target met its resolution target.")
        elif len(met) + len(small) == len(per):
            out.append("Die anderen Prioritäten mit Ziel haben ihr Lösungsziel erreicht." if de
                       else "The other priorities with a target met their resolution target.")
        elif len(met) == 1:  # a priority with no ticket at all: only those with a figure are named
            out.append(f"{met[0]} hat ihr Lösungsziel erreicht." if de
                       else f"{met[0]} met its resolution target.")
        else:
            names = ", ".join(met[:-1])
            out.append(f"{names} und {met[-1]} haben ihr Lösungsziel erreicht." if de
                       else f"{names} and {met[-1]} met their resolution target.")
    return out


def rules_texts(facts: dict[str, list[Fact]], lang: str, allowed=()) -> dict[str, str]:
    """The rule sentences. Each must pass the number check; one that does not is a fault in this file, so it
    stops the run instead of being dropped quietly."""
    texts = {}
    for sec in SECTIONS:
        text = _rules_section(sec, facts.get(sec, []), lang) if facts.get(sec) else ""
        res = numcheck.check_text(text, facts.get(sec, []), lang, allowed)
        if res.removed:
            raise AssertionError(f"rule sentence fails the number check ({sec}): {res.removed}")
        texts[sec] = text
    return texts


# ----------------------------------------------------------------------------------------------------------------
# The models

SYSTEM = """You write short commentary for a monthly IT service review that a service manager will check and send.
You get a table of figures per report section. For each section write one to three plain sentences that say what
the figures show. Rules:
- Use only numbers from the table, written exactly as shown there or rounded to fewer decimals. Never work out a
  new number (no sums, no differences, no shares) - every change you may mention is already in the table.
- When you mention a change, say its direction in words (up, down, more, fewer) and make it agree with the sign.
- No dates, no names of people, teams or the client, no guesses about causes, no advice.
- Priority names (P1 to P4), ticket types and channels may be named.
- If a section has no figures, return an empty string for it."""


def build_prompt(facts: dict[str, list[Fact]], lang: str, leave_out=()) -> str:
    """The text sent to the model: the facts table per section, nothing else. Sections in leave_out are not sent.
    German and Spanish: the whole prompt is in that language, the labels from label_de / label_es."""
    label = (lambda text: text) if lang == "en" else _label_in(lang)
    lines = [tr("Write the commentary in English (number format 1,416 and 85.3%). Write every number in digits, as "
                "the table shows it.", lang), ""]
    for sec in SECTIONS:
        lines.append(f"## {sec} ({tr(SECTION_TITLES[sec], lang)})")
        if sec in leave_out:
            lines.append(tr("(not sent; return an empty string)", lang))
            lines.append("")
            continue
        if not facts.get(sec):
            lines.append(tr("(no figures)", lang))
        for f in facts.get(sec, []):
            lines.append(f"- {label(f.label)}: {fmt_value(f, lang)}")
        lines.append("")
    lines.append(tr("Answer with a JSON object with one string per section key: ", lang) + ", ".join(SECTIONS) + ".")
    return "\n".join(lines)


def _label_in(lang: str):
    if lang == "de":
        from servicebrief.wording_de import label_de
        return label_de
    from servicebrief.wording_es import label_es
    return label_es


def system_prompt(lang: str) -> str:
    """The model's instructions in the commentary's language."""
    if lang == "de":
        from servicebrief.wording_de import SYSTEM_DE
        return SYSTEM_DE
    if lang == "es":
        from servicebrief.wording_es import SYSTEM_ES
        return SYSTEM_ES
    return SYSTEM


SCHEMA = {"type": "object", "properties": {s: {"type": "string"} for s in SECTIONS},
          "required": list(SECTIONS), "additionalProperties": False}


def _read_answer(text: str) -> dict[str, str]:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        data = json.loads(t)
    except json.JSONDecodeError as e:
        raise DraftFailed(f"the answer was not readable JSON ({e.msg})") from None
    if not isinstance(data, dict) or not all(isinstance(data.get(s), str) for s in SECTIONS):
        raise DraftFailed("the answer did not have one text per section")
    return {s: data[s].strip() for s in SECTIONS}


def cloud_answer(prompt: str, model: str, client=None, system: str = SYSTEM) -> dict[str, str]:
    """One call to Claude through the official SDK. client: an anthropic.Anthropic (tests pass a fake)."""
    if client is None:
        try:
            import anthropic
        except ImportError:
            raise CommentaryError("the cloud option needs the anthropic package: pip install anthropic") from None
        try:
            client = anthropic.Anthropic()
        except Exception as e:  # no credentials found
            raise CommentaryError(f"no Claude API key found (set ANTHROPIC_API_KEY): {e}") from None
    kwargs = dict(model=model, max_tokens=8000, system=system, messages=[{"role": "user", "content": prompt}],
                  output_config={"format": {"type": "json_schema", "schema": SCHEMA}})
    if "haiku" not in model:  # server-side fallback on a refusal (not offered for Haiku)
        kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    try:
        resp = client.beta.messages.create(**kwargs)
    except Exception as e:
        name = type(e).__name__
        if isinstance(e, TypeError) and "authentication" in str(e).lower():  # the SDK found no API key
            raise CommentaryError("no Claude API key found (set ANTHROPIC_API_KEY); nothing was sent") from None
        if name in ("AuthenticationError", "PermissionDeniedError", "NotFoundError", "BadRequestError"):
            raise CommentaryError(f"Claude API: {name}: {getattr(e, 'message', e)}") from None
        raise DraftFailed(f"the Claude API call failed ({name})") from None
    if resp.stop_reason == "refusal":
        raise DraftFailed("the model declined to answer")
    if resp.stop_reason == "max_tokens":
        raise DraftFailed("the answer was cut off")
    text = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), None)
    if text is None:
        raise DraftFailed("the answer had no text")
    return _read_answer(text)


def local_answer(prompt: str, url: str, model: str, opener=None, system: str = SYSTEM) -> dict[str, str]:
    """One call to an OpenAI-compatible endpoint (the laptop's local model). opener: tests pass a fake."""
    body = json.dumps({"model": model, "messages": [{"role": "system", "content": system},
                                                    {"role": "user", "content": prompt}],
                       "response_format": {"type": "json_object"}}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=900) as r:
            data = json.loads(r.read().decode("utf-8"))
        text = data["choices"][0]["message"]["content"]
    except (urllib.error.URLError, OSError) as e:
        raise CommentaryError(f"the local model at {url} did not answer ({e}); start it first") from None
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        raise DraftFailed("the local model's answer was not in the expected form") from None
    return _read_answer(text or "")


_LEGAL = {"ag", "gmbh", "sa", "sarl", "kg", "ltd", "llc", "inc", "plc", "co", "and", "und", "the", "der", "die",
          "das", "group", "gruppe", "holding", "services", "service", "it", "of"}


def prompt_leaks(prompt: str, never_send, allow=(), orgs=(), data_texts=None) -> list[str]:
    """Protected words in the prompt, masked. Every name (never_send: the names list; orgs: client and teams) goes
    through the leak check's spellings (umlauts, accents, look-alike letters, "Last First", initials, run-together
    words). For the client and team names each distinctive word (4 letters or more, not "AG" or "GmbH") is also
    looked for inside longer words ("AcmeVPN", "acme_vpn") in data_texts: the words in the prompt that come from
    the data (ticket type and channel names; the rest of the prompt is fixed text). None: the whole prompt."""
    names = [w for w in [*never_send, *orgs] if w and w.strip()]
    hits = leakcheck.find_leaks([("the prompt", prompt)], names, list(allow))
    squeezed = [leakcheck._collapse(f) for t in (data_texts if data_texts is not None else [prompt])
                for f in leakcheck._fold(t)]
    allowed_words = {w for a in allow for f in leakcheck._fold(a) for w in f.split()}
    for name in [o for o in orgs if o and o.strip()]:
        for f in leakcheck._fold(name):
            for word in f.split():
                if (len(word) >= 4 and word not in _LEGAL and word not in allowed_words
                        and any(word in s for s in squeezed)):
                    hits.append(f"part of a protected name {leakcheck.mask(word)} in the prompt")
    return list(dict.fromkeys(hits))


def _is_this_computer(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    return host in ("127.0.0.1", "localhost", "::1") or host.endswith(".localhost")


def remote_host(url: str) -> str | None:
    """The host the figures table is sent to when the local model's address is not this computer; None when it is."""
    return None if _is_this_computer(url) else urlparse(url).hostname


def check_local_settings(url: str, model: str) -> None:
    """Stop in plain words on a local model address or name that cannot be used; empty means the default. The
    address is kept strict so that the host _is_this_computer reads is the host the request really goes to."""
    if model and (len(model) > 200 or not model.isprintable()):
        raise CommentaryError("The local model's name must be one line of at most 200 characters.")
    if not url:
        return
    unusable = CommentaryError(f"The local model's address cannot be used. Type it like {DEFAULT_LOCAL_URL} "
                               "(no spaces, user name, password, ? or #).")
    if len(url) > 500 or not url.isascii() or not url.isprintable() or any(c in url for c in " \\?#"):
        raise unusable
    if not url.lower().startswith(("http://", "https://")):
        raise CommentaryError(f"The local model's address must start with http:// or https://, like "
                              f"{DEFAULT_LOCAL_URL}.")
    try:
        netloc = urlparse(url).netloc
    except ValueError:  # broken [ ] around an IPv6 address
        raise unusable from None
    m = re.fullmatch(r"(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(?::([0-9]+))?", netloc)
    if not m:
        raise unusable
    if m.group(1) is not None and not 1 <= int(m.group(1)) <= 65535:
        raise CommentaryError("The local model's port (the number after the colon) must be from 1 to 65535.")


# ----------------------------------------------------------------------------------------------------------------

class Commentator:
    """Writes the commentary once per run; both copies of the report get the same text."""

    def __init__(self, mode: str = "rules", language: str = "en", model: str | None = None,
                 local_url: str = DEFAULT_LOCAL_URL, never_send=(), client=None, opener=None, log=print):
        if mode not in MODES:
            raise CommentaryError(f"commentary must be one of {', '.join(MODES)} (got {mode!r})")
        if language not in LANGUAGES:
            raise CommentaryError(f"language must be one of {', '.join(LANGUAGES)} (got {language!r})")
        self.mode, self.language, self.local_url = mode, language, local_url
        self.model = model or (DEFAULT_MODEL if mode == "cloud" else DEFAULT_LOCAL_MODEL if mode == "local" else None)
        self.never_send = [w for w in never_send if w]  # more are added per run by draft()
        self.client, self.opener, self.log = client, opener, log
        self._done: tuple[dict, Commentary] | None = None

    @property
    def result(self) -> Commentary | None:
        """The commentary written in this run (None before draft())."""
        return self._done[1] if self._done else None

    def draft(self, facts: dict[str, list[Fact]], allowed=(), never_send=(), allow=(), orgs=()) -> Commentary:
        """never_send: names that must not be in what is sent to a model (the names list); orgs: the client and
        team names (also searched inside longer words). One found stops the run before anything is sent.
        allow: words confirmed as company or team names, not people (as for the report's leak check)."""
        if self._done is not None:
            if self._done[0] != facts:
                raise AssertionError("the two copies of the report were given different facts")
            return self._done[1]
        com = self._draft(facts, list(allowed), [*self.never_send, *never_send], list(allow), list(orgs))
        self._done = (facts, com)
        return com

    def _draft(self, facts, allowed, never_send, allow, orgs) -> Commentary:
        lang = self.language
        if self.mode == "none":
            return Commentary("none", lang, {s: "" for s in SECTIONS})
        rules = rules_texts(facts, lang, allowed)
        if self.mode == "rules":
            return Commentary("rules", lang, rules)
        leaves_machine = self.mode == "cloud" or not _is_this_computer(self.local_url)
        held = [s for s in CLOUD_HELD_BACK if facts.get(s)] if leaves_machine else []
        prompt = build_prompt(facts, lang, leave_out=held)
        data_texts = sorted({f.key.split(".", 2)[2] for sec in SECTIONS if sec not in held for f in facts.get(sec, [])
                             if re.match(r"opened\.(?:type|channel)\.", f.key)})
        hits = prompt_leaks(prompt, never_send, allow, orgs, data_texts)
        if hits:
            raise PromptLeak("the prompt would contain a protected word, so nothing was sent: " + "; ".join(hits))
        if self.mode == "cloud":
            sent = SENT_CLOUD
            self.log("Commentary: " + CLOUD_PRIVACY)
        else:
            sent = (SENT_NOTHING if _is_this_computer(self.local_url) else
                    tr("sent to {host}: the figures table only", lang).format(host=urlparse(self.local_url).hostname))
        try:
            system = system_prompt(lang)
            answer = (cloud_answer(prompt, self.model, self.client, system=system) if self.mode == "cloud"
                      else local_answer(prompt, self.local_url, self.model, self.opener, system=system))
        except DraftFailed as e:
            self.log(f"Commentary: the model's answer could not be used ({e}); the rule sentences are used instead")
            return Commentary(self.mode, lang, rules, model=self.model, fallback=str(e), sent=sent, held_back=held)
        texts, removed, empty = {}, {}, []
        for sec in SECTIONS:
            if sec in held:
                texts[sec] = rules[sec]
                continue
            res = numcheck.check_text(answer[sec], facts.get(sec, []), lang, allowed)
            texts[sec] = res.kept if facts.get(sec) else ""
            if res.removed:
                removed[sec] = res.removed
            if facts.get(sec) and not texts[sec]:
                empty.append(sec)
        return Commentary(self.mode, lang, texts, removed, model=self.model, sent=sent, empty=empty, held_back=held)


MODE_WORDS = {"none": "none: the boxes are left for the service manager to fill",
              "rules": "fixed rules, no AI",
              "cloud": "drafted by a cloud model (Claude)",
              "local": "drafted by a local model"}


def describe(com: Commentary) -> list[str]:
    """Lines for the internal copy: how the commentary was written, what left the machine, what was removed."""
    lang = com.language
    titles = lambda secs: ", ".join(tr(SECTION_TITLES[x], lang) for x in secs)  # noqa: E731
    lines = [tr("How: {how}", lang).format(how=tr(MODE_WORDS[com.mode], lang))
             + (f" ({com.model})" if com.model else "") + "."]
    if com.mode in ("cloud", "local"):
        sent = tr(com.sent, lang) if com.sent in (SENT_NOTHING, SENT_CLOUD) else com.sent  # else already translated
        lines.append(tr("What left this computer: {sent}.", lang).format(sent=sent))
        if com.fallback:
            lines.append(tr("The model's answer could not be used ({why}), so the rule sentences are shown.", lang)
                         .format(why=_reason(com.fallback, lang)))
        if com.held_back:
            lines.append(tr("Not sent to the model, written by the fixed rules instead: {sections}.", lang)
                         .format(sections=titles(com.held_back)))
        if com.empty:
            lines.append(tr("The model wrote nothing usable for: {sections} (the box is left for the service "
                            "manager).", lang).format(sections=titles(com.empty)))
    if com.mode != "none":
        lines.append(tr("Every number in the commentary was checked against the figures; {n} sentence(s) were "
                        "removed because a number did not match.", lang).format(n=com.removed_count()))
    return lines


def _reason(text: str, lang: str) -> str:
    """A reason (a removed sentence's, or why a model's answer was not used) in the report's language."""
    if lang == "en":
        return text
    if lang == "es":
        from servicebrief.wording_es import reason_es
        return reason_es(text)
    from servicebrief.wording_de import reason_de
    return reason_de(text)


def removed_lines(com: Commentary) -> list[str]:
    lang = com.language
    out = []
    for sec in SECTIONS:
        for sentence, why in com.removed.get(sec, []):
            out.append(tr('{section}: "{sentence}" - removed: {reasons}', lang).format(
                section=tr(SECTION_TITLES[sec], lang), sentence=sentence,
                reasons="; ".join(_reason(w, lang) for w in why)))
    return out


__all__ = ["Commentator", "Commentary", "CommentaryError", "DraftFailed", "MODES", "LANGUAGES", "INTERNAL_ONLY",
           "describe", "removed_lines", "allowed_phrases", "build_prompt", "rules_texts", "CLOUD_PRIVACY"]
