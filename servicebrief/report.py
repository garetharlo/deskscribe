"""The first Word report: a monthly service review for one client (rules in docs/report-rules.md).

THE RULE THAT MATTERS: this file never computes a figure. Every number comes from figures.month_figures and
hours_figures.hours_month (each checked two independent ways). The report only picks, formats and lays out.
The only arithmetic is a change between two months (this month minus last month, both from the engine) and the
threshold comparisons of the risk rules. "Blank is not zero": None, or a rate with den == 0, is printed as
"not provided". No person's name can appear: the engine only knows client and team names.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image

from servicebrief import branding as branding_mod
from servicebrief import commentary as commentary_mod
from servicebrief import delivery
from servicebrief import facts as facts_mod
from servicebrief import figures, hours_figures, leakcheck
from servicebrief import history as history_mod
from servicebrief import notes as notes_mod
from servicebrief.readers import mapped
from servicebrief import pdf as pdf_mod
from servicebrief import sla_settings as sla_mod
from servicebrief import slides as slides_mod
from servicebrief import wording_es
from servicebrief.figures import AGEING_BUCKETS, PRIORITIES, describe_rate, is_small, previous_month, rate_value
from servicebrief.wording import data_name, month_name, num, tr

NOT_PROVIDED = "not provided"
TABLE_STYLE = "Light Grid Accent 1"
PLACEHOLDER = "Commentary: for the service manager to write."
DRAFT_LINE = {"none": "Draft. Figures checked two ways; commentary to be written by the service manager.",
              "rules": "Draft. Figures checked two ways; commentary written from fixed rules, every number in it "
                       "checked against the figures.",
              "cloud": "Draft. Figures checked two ways; commentary drafted automatically, every number in it "
                       "checked against the figures. Read it before sending.",
              "local": "Draft. Figures checked two ways; commentary drafted automatically, every number in it "
                       "checked against the figures. Read it before sending."}
MAX_TREND_MONTHS = 13

_SUMMARY_RATES = [("Resolution SLA met", "sla_resolution"), ("Response SLA met", "sla_response"),
                  ("First contact resolution", "fcr"), ("Reopened", "reopened"), ("Reassigned", "reassigned")]


def month_in_words(month: str, lang: str = "en") -> str:
    year, mm = month.split("-")
    return f"{month_name(int(mm), lang)}{' de' if lang == 'es' else ''} {year}"


def next_month_start(month: str) -> datetime:
    return figures.month_bounds(month)[1]


# ----------------------------------------------------------------------------------------------------------------
# Formatting (no figure is made here, only text)

def fmt_count(v: int | None, lang: str = "en") -> str:
    return tr(NOT_PROVIDED, lang) if v is None else num(f"{v:,}", lang)


def fmt_hours(v: float | None, lang: str = "en") -> str:
    return tr(NOT_PROVIDED, lang) if v is None else num(f"{v:,.1f}", lang)


def fmt_booked(v: float | None, lang: str = "en") -> str:
    """Booked/planned hours come in quarter hours: 2 decimals are exact, so team rows add up to the total on paper."""
    return tr(NOT_PROVIDED, lang) if v is None else num(f"{v:,.2f}", lang)


def fmt_days(v: float | None, lang: str = "en") -> str:
    if v is None:
        return tr(NOT_PROVIDED, lang)
    return num(f"{v:,.0f}" if abs(v - round(v)) < 1e-9 else f"{v:,.1f}", lang)


def change_count(now: int | None, before: int | None, lang: str = "en") -> str:
    if now is None or before is None:
        return "-"
    d = now - before
    return "0" if d == 0 else num(f"{d:+,d}", lang)


def change_hours(now: float | None, before: float | None, lang: str = "en") -> str:
    if now is None or before is None:
        return "-"
    d = round(now - before, 1)
    return num("0.0" if d == 0 else f"{d:+,.1f}", lang)


def change_rate(now: dict | None, before: dict | None, lang: str = "en") -> str:
    """Percentage points, only when both months have a known rate that is not a small sample."""
    if now is None or before is None:
        return "-"
    if rate_value(now) is None or rate_value(before) is None or is_small(now) or is_small(before):
        return "-"
    d = round((rate_value(now) - rate_value(before)) * 100, 1)
    return num("0.0" if d == 0 else f"{d:+.1f}", lang) + tr(" pts", lang)


def rate_short(rate: dict | None, lang: str = "en") -> str:
    """Short form for the year view: '87.5%', '3 of 4' (fewer than 10 known), 'not provided' (none known)."""
    if rate is None or rate["den"] == 0:
        return tr(NOT_PROVIDED, lang)
    if is_small(rate):
        return tr("{num} of {den}", lang).format(num=num(f"{rate['num']:,}", lang), den=num(f"{rate['den']:,}", lang))
    return num(f"{rate['num'] / rate['den'] * 100:.1f}%", lang)


def rate_text(rate: dict | None, lang: str = "en") -> str:
    return "-" if rate is None else describe_rate(rate, lang)


# ----------------------------------------------------------------------------------------------------------------
# Document helpers

class _Doc:
    def __init__(self, branding: branding_mod.Branding | None = None, lang: str = "en") -> None:
        self.lang = lang
        self.doc = Document()
        self.tables = 0
        self.figures = 0
        self.branding = branding
        compact = branding is not None and branding.template == "compact"
        self.chart_width = Cm(13 if compact else 16)
        sec = self.doc.sections[0]
        sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
        sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Cm(1.5 if compact else 2)
        if compact:
            self.doc.styles["Normal"].font.size = Pt(9.5)
        if branding is not None and branding.main_colour:
            rgb = RGBColor.from_string(branding_mod.hex_colour(branding.main_colour))
            for style in ("Title", "Heading 1", "Heading 2", "Caption"):
                self.doc.styles[style].font.color.rgb = rgb
            # the line under the title is the theme's blue: draw it in the main colour too
            for bdr in self.doc.styles["Title"].element.iter(qn("w:bottom")):
                bdr.set(qn("w:color"), branding_mod.hex_colour(branding.main_colour))

    def logos(self) -> None:
        """The cover's logos (provider's, then the client's), each at most 4 cm wide and 2 cm high."""
        b = self.branding
        paths = [p for p in (b.provider_logo, b.logo) if p] if b else []
        if not paths:
            return
        para = self.doc.add_paragraph(style="Normal")
        for i, path in enumerate(paths):
            with Image.open(path) as im:
                w_px, h_px = im.size
            width, height = Cm(4), Cm(4) * h_px / w_px
            if height > Cm(2):
                width, height = Cm(2) * w_px / h_px, Cm(2)
            run = para.add_run("\t" if i else "")
            run.add_picture(str(path), width=int(width), height=int(height))

    def heading(self, text: str, level: int = 1) -> None:
        self.doc.add_heading(text, level=level)

    def text(self, text: str) -> None:
        self.doc.add_paragraph(text, style="Normal")

    def placeholder(self) -> None:
        self.doc.add_paragraph(style="Normal").add_run(tr(PLACEHOLDER, self.lang)).italic = True

    def commentary(self, text: str) -> None:
        """The section's commentary (already through the number check), or the empty box."""
        if not text:
            self.placeholder()
            return
        p = self.doc.add_paragraph(style="Normal")
        p.add_run(tr("Commentary: ", self.lang)).bold = True
        p.add_run(text)

    def bullet(self, text: str) -> None:
        self.doc.add_paragraph(text, style="List Bullet")

    def picture(self, path: Path, caption: str) -> None:
        self.doc.add_picture(str(path), width=self.chart_width)
        self.figures += 1
        self.doc.add_paragraph(tr("Figure {n}: ", self.lang).format(n=self.figures) + caption, style="Caption")

    def table(self, caption: str, header: list[str], rows: list[list[str]]) -> None:
        self.tables += 1
        self.doc.add_paragraph(tr("Table {n}: ", self.lang).format(n=self.tables) + caption, style="Caption")
        t = self.doc.add_table(rows=1, cols=len(header))
        # Branded: plain grid lines, so no theme-blue borders or stripes clash with the client's colour.
        t.style = "Table Grid" if self.branding is not None and self.branding.main_colour else TABLE_STYLE
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, h in enumerate(header):
            t.rows[0].cells[i].text = h
        if self.branding is not None and self.branding.main_colour:
            fill = branding_mod.hex_colour(self.branding.main_colour)
            ink = RGBColor.from_string(branding_mod.header_text_colour(self.branding.main_colour))
            for cell in t.rows[0].cells:
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), fill)
                cell._tc.get_or_add_tcPr().append(shd)
                for run in cell.paragraphs[0].runs:
                    run.bold = True
                    run.font.color.rgb = ink
        for r in rows:
            cells = t.add_row().cells
            for i, v in enumerate(r):
                cells[i].text = v
        for row in t.rows:
            for i, cell in enumerate(row.cells):
                if i > 0:
                    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT


# ----------------------------------------------------------------------------------------------------------------
# Choosing the months

def _first_month(rows: list[dict[str, str]], client: str) -> str | None:
    """First month in which the client has a (non-cancelled) ticket opened."""
    opened = [r["opened_at"][:7] for r in rows
              if r["client"] == client and r["status"] != "cancelled" and r["opened_at"]]
    return min(opened) if opened else None


def trend_months(month: str, first: str) -> list[str]:
    """Up to 13 months ending at `month`, never before `first` (months before the data starts are left out)."""
    months = [month]
    while len(months) < MAX_TREND_MONTHS and previous_month(months[0]) >= first:
        months.insert(0, previous_month(months[0]))
    return months


# ----------------------------------------------------------------------------------------------------------------
# Risk rules (documented in docs/report-rules.md)

def _pct(rate: dict, compare_to: float | None = None, lang: str = "en") -> str:
    """Percentage for a risk bullet: 2 decimals if 1 decimal would round onto the threshold (89.95% is not "90.0%,
    below 90.0%"), and "(small sample)" when fewer than 10 tickets are behind it."""
    v = rate_value(rate) * 100
    text = f"{v:.1f}%"
    if compare_to is not None and f"{v:.1f}" == f"{compare_to * 100:.1f}" and abs(v - compare_to * 100) > 1e-9:
        text = f"{v:.2f}%"
    text = num(text, lang)
    if is_small(rate):
        text += tr(" ({num} of {den}, small sample)", lang).format(num=num(f"{rate['num']:,}", lang),
                                                                   den=num(f"{rate['den']:,}", lang))
    return text


def target_text(t: float | None, lang: str = "en") -> str:
    """0.95 -> '95%', 0.955 -> '95.5%', None -> '-'."""
    if t is None:
        return "-"
    text = f"{t * 100:.2f}".rstrip("0").rstrip(".")
    return num(text + "%", lang)


def risk_points(cur: dict, sla: sla_mod.SlaSettings | None, hours: dict | None, hours_given: bool,
                first_month: bool = False, lang: str = "en") -> list[str]:
    points: list[str] = []
    n = lambda text: num(text, lang)  # noqa: E731
    # 1. SLA met below the client's targets: overall, then per priority (only where a target is set and the rate
    #    is known). Without a settings file nothing can be checked, and the list says so.
    if sla is None:
        points.append(tr("No SLA settings were given for this client, so SLA targets were not checked.", lang))
    else:
        for template, key, target in (
                ("Resolution SLA met is {rate}, below the target of {target}.", "sla_resolution", sla.resolution_target),
                ("Response SLA met is {rate}, below the target of {target}.", "sla_response", sla.response_target)):
            v = rate_value(cur[key])
            if target is not None and v is not None and v < target:
                points.append(tr(template, lang).format(rate=_pct(cur[key], target, lang),
                                                        target=n(f"{target * 100:.1f}%")))
        for pr in PRIORITIES:
            rule = sla.priorities[pr]
            for template, key, target in (
                    ("{pr} resolution SLA met is {rate}, below the {pr} target of {target}.", "sla_resolution",
                     rule.resolution_target),
                    ("{pr} response SLA met is {rate}, below the {pr} target of {target}.", "sla_response",
                     rule.response_target)):
                rate = cur[f"{key}_by_priority"][pr]
                v = rate_value(rate)
                if target is not None and v is not None and v < target:
                    points.append(tr(template, lang).format(pr=pr, rate=_pct(rate, target, lang),
                                                            target=n(f"{target * 100:.1f}%")))
    # 2. Open tickets at month end up more than 10% on month start. Not in the client's first data month: the start
    #    is 0 only because the data starts there, so any open ticket would look like growth.
    start, end = cur["backlog_start"], cur["backlog_end"]
    if not first_month and end * 10 > start * 11:
        points.append(tr("Open tickets grew from {start} to {end}, more than 10% up on month start.", lang)
                      .format(start=n(f"{start:,}"), end=n(f"{end:,}")))
    # 3. Any open ticket in the oldest ageing bucket.
    oldest = AGEING_BUCKETS[-1][0]
    if cur["backlog_ageing"][oldest] > 0:
        points.append(tr("{n} open ticket(s) are in the oldest age bucket ({bucket}).", lang)
                      .format(n=n(f"{cur['backlog_ageing'][oldest]:,}"), bucket=tr(oldest, lang)))
    # 4. Reassigned share at or above 40%.
    share = rate_value(cur["reassigned"])
    if share is not None and share >= 0.40:
        points.append(tr("{rate} of resolved tickets were reassigned (40% or more).", lang)
                      .format(rate=_pct(cur["reassigned"], 0.40, lang)))
    # 5. Overtime above 5% of booked hours.
    if (hours and hours["booked_hours"] is not None and hours["overtime_hours"] is not None
            and hours["booked_hours"] > 0 and hours["overtime_hours"] > 0.05 * hours["booked_hours"]):
        points.append(tr("Overtime is {overtime} of {booked} booked hours, more than 5%.", lang)
                      .format(overtime=n(f"{hours['overtime_hours']:,.1f}"), booked=n(f"{hours['booked_hours']:,.1f}")))
    # 6. Hours, or any shown summary figure, not provided.
    if not hours_given or hours is None or not hours["by_team"]:
        points.append(tr("Hours were not provided for this month.", lang))
    else:
        if hours["booked_hours"] is None:
            points.append(tr("Booked hours are not provided for this month.", lang))
        if hours["planned_hours"] is None:
            points.append(tr("Planned hours are not provided for this month.", lang))
    missing = [tr(label, lang) for label, key in _SUMMARY_RATES if rate_value(cur[key]) is None]
    if cur["resolution_hours"]["median"] is None:
        missing.append(tr("Median resolution time", lang))
    if missing:
        points.append(tr("Not provided in the summary: {items}.", lang).format(items=", ".join(missing)))
    # 7. Any small sample in the SLA by priority table (resolution or response).
    small = [p for p in PRIORITIES
             if is_small(cur["sla_resolution_by_priority"][p]) or is_small(cur["sla_response_by_priority"][p])]
    if small:
        points.append(tr("Small samples in the SLA by priority table: {items}.", lang).format(items=", ".join(small)))
    return points


# ----------------------------------------------------------------------------------------------------------------

COPIES = ("client", "internal")


def build_report(tickets_csv, client, month, out_path, hours_csv=None, sla_settings=None, charts=None,
                 work_dir=None, copy="internal", names=None, allow=(), notes_path=None, history=None,
                 commentator=None, branding=None) -> Path:
    """One copy of the report. copy="internal" has everything; copy="client" leaves out hours, overtime and the
    risks list. The saved file passes the leak check (leakcheck.py) or is deleted and LeakFound is raised.
    names: the names list from the readers; required for the client copy (without it names cannot be checked).
    notes_path: the service manager's notes for this client and month (notes.py); checked before anything else.
    sla_settings: the client's SLA settings file (sla_settings.py): targets per priority, business hours, holidays.
    history: the client's stored months (history.load), or None. With a history, earlier months come ONLY from it
    (an export taken at a month's end does not hold the full picture of earlier months); months not stored are
    gaps. Without one, earlier months are worked out from the export, as before.
    commentator: a commentary.Commentator (written once per run, so both copies get the same text); None means the
    fixed rules (no AI).
    branding: a branding file (branding.py) or an already read branding.Branding; None means the usual look."""
    if copy not in COPIES:
        raise ValueError(f"copy must be one of {COPIES}")
    if copy == "client" and names is None:
        raise ValueError("the client copy needs the names list (names=...), so the leak check can look for names")
    if charts is None:
        from servicebrief import charts  # imported late so tests can pass a fake
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(month)):
        raise ValueError(f"month must be YYYY-MM, for example 2026-08 (got {month!r})")
    sla = sla_mod.read_settings(sla_settings, client) if sla_settings is not None else None
    out_path = Path(out_path)
    work = Path(work_dir) if work_dir else out_path.parent / f"{out_path.stem}_charts"
    if branding is not None and not isinstance(branding, branding_mod.Branding):
        branding = branding_mod.read_branding(branding, client, work / "branding")
    elif branding is not None and branding.client != " ".join(client.split()):
        raise branding_mod.BrandingError(f"the branding is for client {branding.client!r}, not {client!r}")
    ckw = {}  # chart colours: only when the branding sets them, so the default charts stay as they are
    if branding is not None and branding.main_colour:
        ckw["main_colour"] = branding.main_colour
    if branding is not None and branding.second_colour:
        ckw["second_colour"] = branding.second_colour

    # The manager's notes are typed by hand: read and leak-check them first, so a problem names the line.
    notes = None
    if notes_path is not None:
        notes = notes_mod.read_notes(notes_path, client, month)
        hits = leakcheck.find_leaks(notes_mod.note_lines(notes_path), names or set(), list(allow))
        if hits:
            raise leakcheck.LeakFound(f"{copy} copy NOT exported: the notes file has {len(hits)} leak check hit(s):\n"
                                      + "\n".join(hits[:20]) + "\nRemove names and contact details from the notes.")

    df, rows = figures.load(tickets_csv)
    first = _first_month(rows, client)
    if first is None:
        raise ValueError(f"client {client!r} is not in the ticket file (or has no tickets)")
    cur = figures.month_figures(df, rows, client, month, sla=sla)
    if cur["opened"] == 0 and cur["resolved"] == 0:
        raise ValueError(f"client {client!r} has no tickets opened or resolved in {month}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)

    if history is not None:
        stored = {m: e["figures"] for m, e in history.items() if m < month}
        first = min([month, *stored])

        def month_figs(m):
            return cur if m == month else stored.get(m)
    else:
        def month_figs(m):
            return cur if m == month else figures.month_figures(df, rows, client, m, sla=sla)
    prev_month = previous_month(month)
    prev = month_figs(prev_month) if prev_month >= first else None
    months = trend_months(month, first)
    series = [month_figs(m) for m in months]

    hours = None
    hdf = hrows = None
    if hours_csv:
        hdf, hrows = hours_figures.load(hours_csv)
        hours = hours_figures.hours_month(hdf, hrows, client, month)

    year = history_mod.year_months(month, [m for m, s in zip(months, series) if s is not None])
    year_figs = {m: series[months.index(m)] for m in year}
    # The commentary: one draft per run from the facts table, every sentence through the number check.
    if commentator is None:
        commentator = commentary_mod.Commentator("rules")
    fac = facts_mod.build_facts(cur, prev, sla, hours,
                                {"months": year_figs, "totals": history_mod.year_totals(year_figs)})
    lang = getattr(commentator, "language", "en")  # a stand-in commentator (tests) writes English
    history_notes = history_mod.breaks({m: s for m, s in zip(months, series) if s is not None}, lang)
    com = commentator.draft(fac, commentary_mod.allowed_phrases(sla, lang),
                            never_send=list(names or ()), allow=allow,
                            orgs=[client, *((branding.display_name, branding.provider_name) if branding else ()),
                                  *((hours or {}).get("by_team") or {})])
    if lang != "en":
        ckw["lang"] = lang  # only when not English, so English chart calls stay exactly as they were

    d = _Doc(branding, lang)
    words = month_in_words(month, lang)
    shown = branding.display_name if branding else client
    d.logos()
    d.doc.add_paragraph(tr("Monthly service review", lang), style="Title")
    d.doc.add_paragraph(shown, style="Heading 2")
    d.doc.add_paragraph(words, style="Heading 2")
    if branding and branding.provider_name:
        d.text(tr("Prepared by {provider}", lang).format(provider=branding.provider_name))
    if copy == "internal":
        d.text(tr("INTERNAL - not for the client. Includes hours and points to watch.", lang))
    d.text(tr(DRAFT_LINE["rules" if com.fallback else com.mode], lang))
    bucket_names = [tr(b[0], lang) for b in AGEING_BUCKETS]
    chart_labels: list[str] = [*months, *PRIORITIES, *bucket_names]
    nc = lambda v: fmt_count(v, lang)  # noqa: E731

    # 1. Summary
    d.heading(tr("Summary", lang))
    rows_s: list[list[str]] = []

    def count_row(label, now, before):
        rows_s.append([tr(label, lang), nc(now), nc(before) if prev else "-", change_count(now, before, lang)])

    def rate_row(label, key):
        rows_s.append([tr(label, lang), rate_text(cur[key], lang), rate_text(prev[key], lang) if prev else "-",
                       change_rate(cur[key], prev[key] if prev else None, lang)])

    pv = (lambda k: prev[k]) if prev else (lambda k: None)
    count_row("Opened", cur["opened"], pv("opened"))
    count_row("Resolved", cur["resolved"], pv("resolved"))
    count_row("Open at month end", cur["backlog_end"], pv("backlog_end"))
    for label, key in _SUMMARY_RATES[:3]:
        rate_row(label, key)
    med = cur["resolution_hours"]["median"]
    pmed = prev["resolution_hours"]["median"] if prev else None
    rows_s.append([tr("Median resolution time (hours)", lang), fmt_hours(med, lang),
                   fmt_hours(pmed, lang) if prev else "-", change_hours(med, pmed, lang)])
    for label, key in _SUMMARY_RATES[3:]:
        rate_row(label, key)
    head4 = [tr("Measure", lang), tr("This month", lang), tr("Last month", lang), tr("Change", lang)]
    d.table(tr("Summary for {month}", lang).format(month=words), head4, rows_s)
    d.commentary(com.texts["summary"])

    # 1b. The service manager's notes (risks only in the internal copy, under Risks)
    d.heading(tr("From the service manager", lang))
    if notes is None:
        d.text(tr(NO_NOTES, lang))
    else:
        for title in notes_mod.CLIENT_SECTIONS:
            d.heading(tr(title, lang), level=2)
            _points(d, notes[title])

    # 2. Volumes
    d.heading(tr("Volumes", lang))
    p = charts.volume_trend(months, [s["opened"] if s else None for s in series],
                            [s["resolved"] if s else None for s in series],
                            work / "volume_trend.png", **ckw)
    d.picture(Path(p), tr("Tickets opened and resolved per month", lang))
    d.table(tr("Tickets opened by priority", lang), [tr("Priority", lang), *head4[1:]],
            [[pr, nc(cur["opened_by_priority"][pr]),
              nc(prev["opened_by_priority"][pr]) if prev else "-",
              change_count(cur["opened_by_priority"][pr], prev["opened_by_priority"][pr] if prev else None, lang)]
             for pr in PRIORITIES])
    d.table(tr("Tickets opened by type", lang), [tr("Type", lang), tr("Opened", lang)],
            [[data_name(k, lang), nc(v)] for k, v in cur["opened_by_type"].items()])
    d.table(tr("Tickets opened by channel", lang), [tr("Channel", lang), tr("Opened", lang)],
            [[data_name(k, lang), nc(v)] for k, v in cur["opened_by_channel"].items()])
    d.commentary(com.texts["volumes"])

    # 3. Service levels
    d.heading(tr("Service levels", lang))
    d.text(sla_source_text(cur["sla_source"], sla, lang, cur.get("sla_waiting")))
    # a month with no SLA figure at all says nothing about the method
    if len({waiting_method(s) for s in series if s and s["sla_source"]["resolution"] != "none"}) > 1:
        d.text(tr("Not all months shown were worked out with the same waiting-time method; compare them with care.",
                  lang))
    p = charts.sla_trend(months, [rate_value(s["sla_resolution"]) if s else None for s in series],
                         sla.resolution_target if sla else None, work / "sla_trend.png", **ckw)
    d.picture(Path(p), tr("Resolution SLA met per month", lang))
    p = charts.sla_by_priority(list(PRIORITIES),
                               [rate_value(cur["sla_resolution_by_priority"][pr]) for pr in PRIORITIES],
                               [is_small(cur["sla_resolution_by_priority"][pr]) for pr in PRIORITIES],
                               work / "sla_by_priority.png",
                               targets=[sla.priorities[pr].resolution_target for pr in PRIORITIES] if sla else None,
                               **ckw)
    d.picture(Path(p), tr("Resolution SLA met by priority, {month}", lang).format(month=words))
    if sla is not None:
        chart_labels += [tr("Target", lang), tr("Below target", lang), tr("below", lang)]
        d.table(tr("SLA targets (from the client's SLA settings)", lang),
                [tr(h, lang) for h in ("Priority", "Respond within", "Resolve within", "Clock", "Response target",
                                       "Resolution target")],
                [[pr, duration_text(r.response_seconds, lang), duration_text(r.resolution_seconds, lang),
                  tr(sla_mod.CLOCKS[r.clock], lang), target_text(r.response_target, lang),
                  target_text(r.resolution_target, lang)]
                 for pr, r in sla.priorities.items()]
                + [[tr("All priorities", lang), "-", "-", "-", target_text(sla.response_target, lang),
                    target_text(sla.resolution_target, lang)]])
        if "tool" in cur["sla_source"].values():
            d.text(tr("Where the ticket tool's own SLA flags are used, the times above are the contract as set in the "
                      "SLA settings; they were not used to work out those figures.", lang))
    d.table(tr("SLA by priority", lang), [tr("Priority", lang), tr("Resolution SLA met", lang),
                                          tr("Response SLA met", lang)],
            [[pr, describe_rate(cur["sla_resolution_by_priority"][pr], lang),
              describe_rate(cur["sla_response_by_priority"][pr], lang)] for pr in PRIORITIES])
    d.commentary(com.texts["service_levels"])

    # 4. Backlog
    d.heading(tr("Backlog", lang))
    p = charts.backlog_trend(months, [s["backlog_end"] if s else None for s in series],
                             work / "backlog_trend.png", **ckw)
    d.picture(Path(p), tr("Open tickets at each month end", lang))
    buckets = [b[0] for b in AGEING_BUCKETS]
    p = charts.backlog_ageing(bucket_names, [cur["backlog_ageing"][n] for n in buckets], work / "backlog_ageing.png",
                              **ckw)
    d.picture(Path(p), tr("Open tickets by age at the end of {month}", lang).format(month=words))
    d.text(tr("Open at month start {start}, at month end {end} (change {change}).", lang).format(
        start=nc(cur["backlog_start"]), end=nc(cur["backlog_end"]),
        change=change_count(cur["backlog_end"], cur["backlog_start"], lang)))
    d.commentary(com.texts["backlog"])

    # 4a. Where the hours go (Step 14; the automate-next list only in the internal copy)
    _hours_go(d, cur, words, charts, work, ckw, copy == "internal", chart_labels)
    d.commentary("")  # no drafted commentary for this section (yet): the empty box for the service manager

    # 4b. Year view (both copies; booked hours only in the internal copy)
    def month_hours(m):
        if m == month:
            return hours
        if history is not None:
            return history[m]["hours"] if m in history else None
        return hours_figures.hours_month(hdf, hrows, client, m) if hours_csv else None

    year_hours = {m: month_hours(m) for m in year} if copy == "internal" else None
    _year_view(d, year, year_figs, year_hours, copy == "internal", com.texts["year"])

    if copy == "client":
        return _finish(d, client, month, out_path, copy, names, chart_labels, allow, branding)

    # 5. Hours
    d.heading(tr("Hours", lang))
    if hours is None or not hours["by_team"]:
        d.text(tr("Hours not provided for this month.", lang))
    else:
        teams = list(hours["by_team"])
        chart_labels += teams
        p = charts.hours_by_team(teams, [hours["by_team"][t]["booked_hours"] for t in teams],
                                 [hours["by_team"][t]["planned_hours"] for t in teams], work / "hours_by_team.png",
                                 **ckw)
        d.picture(Path(p), tr("Booked and planned hours per team, {month}", lang).format(month=words))
        keys = ("booked_hours", "overtime_hours", "planned_hours", "vacation_days", "sick_days", "holiday_days")

        def hrow(label, src):
            return [label] + [fmt_booked(src[k], lang) if k.endswith("hours") else fmt_days(src[k], lang)
                              for k in keys]

        d.table(tr("Hours and absence by team", lang),
                [tr(h, lang) for h in ("Team", "Booked hours", "Overtime hours", "Planned hours", "Vacation days",
                                       "Sick days", "Holiday days")],
                [hrow(t, hours["by_team"][t]) for t in teams] + [hrow(tr("Total", lang), hours)])
    d.commentary(com.texts["hours"])

    # 6. Risks
    d.heading(tr("Risks and points to watch", lang))
    if notes is not None:
        d.heading(tr("From the service manager", lang), level=2)
        _points(d, notes["Risks"])
        d.heading(tr("From the standard checks", lang), level=2)
    points = risk_points(cur, sla, hours, hours_csv is not None, first_month=(month == first), lang=lang)
    points += [tr("Month history: {note}", lang).format(note=n) for n in history_notes]
    if points:
        for pt in points:
            d.bullet(pt)
    else:
        d.text(tr("No points from the standard checks.", lang))

    # 6b. How the ticket export was read (internal only; Step 17): the reader's notes, e.g. "closed time used"
    reader_notes = mapped.read_notes(tickets_csv)
    if reader_notes is not None:
        d.heading(tr("How the ticket export was read", lang))
        if reader_notes:
            d.text(tr("What the reader worked out or did not find in the export (technical wording):", lang))
            for line in reader_notes:
                d.bullet(line)
        else:
            d.text(tr("The export was read with nothing to note.", lang))

    # 7. How the commentary was written (internal only)
    d.heading(tr("How the commentary was written", lang))
    if lang == "es":
        d.text(wording_es.NOT_CHECKED)
    for line in commentary_mod.describe(com):
        d.text(line)
    if com.mode == "cloud":
        d.text(tr(commentary_mod.CLOUD_PRIVACY, lang))
    for line in commentary_mod.removed_lines(com):
        d.bullet(line)
    return _finish(d, client, month, out_path, copy, names, chart_labels, allow, branding)


def share_text(v: float | None, lang: str = "en") -> str:
    """A share of the month's tickets or elapsed time: 0.6867 -> '68.7%'; above 0 but under 0.05% -> 'under 0.1%'."""
    if v is None:
        return tr(NOT_PROVIDED, lang)
    if 0 < v < 0.0005:
        return tr("under {pct}", lang).format(pct=num("0.1%", lang))
    return num(f"{v * 100:.1f}%", lang)


ELAPSED_NOTE = ("Elapsed time is how long tickets stayed open, from opened to resolved, in calendar time including "
                "nights and waiting. It shows how long requesters waited, not how many hours staff worked.")
MAX_AUTOMATION_ROWS = 15


def _hours_go(d: _Doc, cur: dict, words: str, charts, work: Path, ckw: dict, internal: bool,
              chart_labels: list[str]) -> None:
    """Section 4a, "Where the hours go" (delivery.py works out every share; nothing is computed here)."""
    lang = d.lang
    nc = lambda v: fmt_count(v, lang)  # noqa: E731
    sh = lambda v: share_text(v, lang)  # noqa: E731
    cat = lambda r: tr(delivery.OTHER, lang) if r["is_other"] else r["category"]  # noqa: E731
    d.heading(tr("Where the hours go", lang))
    v = delivery.hours_view(cur)
    if v is None:
        d.text(tr("No tickets were resolved in {month}, so there is no elapsed time to show.", lang).format(
            month=words))
        return
    d.text(tr(ELAPSED_NOTE, lang))
    names = [cat(r) for r in v["rows"]]
    if v["hours_total"] > 0:
        chart_labels += names
        p = charts.effort_pareto(names, [r["hours_share"] for r in v["rows"]], [r["ticket_share"] for r in v["rows"]],
                                 work / "effort_pareto.png", **ckw)
        d.picture(Path(p), tr("Share of elapsed time and of tickets by category, {month}", lang).format(month=words))
    t = v["top"]
    d.text(tr("The {n} categories with the most elapsed time held {tickets} of the tickets resolved in {month} and "
              "{hours} of their elapsed time.", lang).format(n=nc(t["count"]), tickets=sh(t["ticket_share"]),
                                                             month=words, hours=sh(t["hours_share"])))
    d.table(tr("Elapsed time by category (tickets resolved in {month})", lang).format(month=words),
            [tr(h, lang) for h in ("Category", "Tickets", "Share of tickets", "Elapsed hours",
                                   "Share of elapsed time", "Median (hours)", "Resolution SLA met")],
            [[cat(r), nc(r["tickets"]), sh(r["ticket_share"]), fmt_hours(r["hours_total"], lang),
              sh(r["hours_share"]), "-" if r["is_other"] else fmt_hours(r["median"], lang),
              describe_rate(r["sla"], lang)] for r in v["rows"]]
            + [[tr("Total", lang), nc(v["resolved"]), sh(1.0), fmt_hours(v["hours_total"], lang),
                sh(1.0 if v["hours_total"] > 0 else None), fmt_hours(cur["resolution_hours"]["median"], lang),
                describe_rate(cur["sla_resolution"], lang)]])

    d.table(tr("Quick and long tickets", lang),
            [tr(h, lang) for h in ("Tickets", "Count", "Share of tickets", "Share of elapsed time")],
            [[tr("Resolved in under 1 hour", lang), nc(v["quick"]["tickets"]), sh(v["quick"]["ticket_share"]),
              sh(v["quick"]["hours_share"])],
             [tr("Open 72 hours or more", lang), nc(v["long"]["tickets"]), sh(v["long"]["ticket_share"]),
              sh(v["long"]["hours_share"])]])

    d.heading(tr("The cost of reassignment", lang), level=2)
    ra = v["reassignment"]
    if ra is None:
        d.text(tr("Reassignment counts are not provided in the export, so this cannot be shown.", lang))
    else:
        groups = (("Not reassigned", ra["not"]), ("Reassigned", ra["re"]))
        chart_labels += [tr(g, lang) for g, _ in groups]
        p = charts.reassignment_cost([g["median"] for _, g in groups], [rate_value(g["sla"]) for _, g in groups],
                                     [is_small(g["sla"]) for _, g in groups], work / "reassignment_cost.png", **ckw)
        d.picture(Path(p), tr("Median elapsed time and resolution SLA, reassigned or not, {month}", lang).format(
            month=words))
        d.table(tr("Reassigned and not reassigned tickets", lang),
                [tr(h, lang) for h in ("Tickets", "Count", "Median (hours)", "Share of elapsed time",
                                       "Resolution SLA met")],
                [[tr(name, lang), nc(g["tickets"]), fmt_hours(g["median"], lang), sh(g["hours_share"]),
                  describe_rate(g["sla"], lang)] for name, g in groups])
        if ra["blank"]:
            d.text(tr("{n} resolved tickets without a reassignment count are left out here.", lang).format(
                n=nc(ra["blank"])))
    if not internal:
        return

    d.heading(tr("Automate next (internal)", lang), level=2)
    a = v["automation"]
    d.text(tr("A fixed rule, not AI: a category with at least {min} resolved tickets is a candidate for automation "
              "when its median elapsed time is under {slow} hours and fewer than {breach} of its tickets breached "
              "the resolution SLA. Otherwise it needs a person. Check each candidate before offering it.", lang
              ).format(min=nc(delivery.MIN_TICKETS), slow=num(f"{delivery.SLOW_HOURS:g}", lang),
                       breach=num(f"{delivery.HIGH_BREACH * 100:g}%", lang)))
    shown = a["categories"][:MAX_AUTOMATION_ROWS]
    d.table(tr("Automation candidates by category (most elapsed time first)", lang),
            [tr(h, lang) for h in ("Category", "Tickets", "Median (hours)", "Resolution SLA breached", "Label")],
            [[c["category"], nc(c["tickets"]), fmt_hours(c["median"], lang),
              sh(c["breach"]) if c["sla"]["den"] else tr(NOT_PROVIDED, lang), tr(c["label"], lang)]
             for c in shown])
    if len(a["categories"]) > len(shown):
        d.text(tr("{n} smaller categories are not listed; the totals below include them.", lang).format(
            n=nc(len(a["categories"]) - len(shown))))
    if a["candidate_tickets"] == 0:
        d.text(tr("No category is a candidate for automation this month.", lang))
        return
    d.text(tr("Candidates: {tickets} tickets ({tshare} of the month's resolved tickets) and {hshare} of the elapsed "
              "time.", lang).format(tickets=nc(a["candidate_tickets"]), tshare=sh(a["candidate_ticket_share"]),
                                    hshare=sh(a["candidate_hours_share"])))
    d.table(tr("If part of the candidates' tickets were automated", lang),
            [tr(h, lang) for h in ("Share automated", "Tickets fewer", "Elapsed hours fewer",
                                   "Share of all elapsed time")],
            [[num(f"{s['share'] * 100:.0f}%", lang), num(f"{s['tickets']:,.0f}", lang), fmt_hours(s["hours"], lang),
              sh(s["hours_share"])] for s in a["savings"]])
    d.text(tr("Elapsed time, not staff hours: the saving in staff time is smaller and has to be checked with the "
              "team.", lang))


def _year_view(d: _Doc, year: list[str], figs: dict, hours: dict | None, internal: bool, text: str = "") -> None:
    lang = d.lang
    d.heading(tr("Year view", lang))
    tot = history_mod.year_totals(figs, hours)
    header = [tr(h, lang) for h in ("Month", "Opened", "Resolved", "Open at month end", "Resolution SLA met",
                                    "Response SLA met", "Median resolution time (hours)")]
    header += [tr("Booked hours", lang)] if internal else []
    n = tot["months_with_figures"]
    none = tr("no figures", lang)
    rows: list[list[str]] = []
    for m in year:
        f = figs[m]
        if f is None:
            r = [none] * 6
        else:
            r = [fmt_count(f["opened"], lang), fmt_count(f["resolved"], lang), fmt_count(f["backlog_end"], lang),
                 rate_short(f["sla_resolution"], lang), rate_short(f["sla_response"], lang),
                 fmt_hours(f["resolution_hours"]["median"], lang)]
        if internal:
            h = hours[m]
            r.append(none if f is None else fmt_booked(h["booked_hours"] if h else None, lang))
        rows.append([month_in_words(m, lang)] + r)
    total = [tr("Total ({n} months)", lang).format(n=n) if n != 1 else tr("Total (1 month)", lang),
             fmt_count(tot["opened"], lang), fmt_count(tot["resolved"], lang), "-",
             rate_short(tot["sla_resolution"], lang), rate_short(tot["sla_response"], lang), "-"]
    if internal:
        total.append(fmt_booked(tot["booked_hours"], lang))
    rows.append(total)
    d.table(tr("Month by month", lang), header, rows)
    if internal and tot["booked_months"] < n:
        d.text(tr("Booked hours total covers {booked} of {n} months.", lang).format(booked=tot["booked_months"], n=n))
    if tot["months_without"]:
        d.text(tr("No figures for: {months} (shown as gaps, not as 0).", lang).format(
            months=", ".join(month_in_words(m, lang) for m in tot["months_without"])))
    d.commentary(text)


NO_NOTES = "No service manager's notes were given for this month."
SOURCE_WORDS = {"tool": "as recorded by the ticket tool",
                "calculated": "worked out from the ticket times and this client's SLA settings",
                "none": "not provided (the export has no SLA flags and no SLA settings were given to work them out)"}


def duration_text(seconds: int, lang: str = "en") -> str:
    """Always exact: 900 -> '15 min', 14400 -> '4 h', 5400 -> '1.5 h', 3660 -> '1 h 1 min', 45 -> '45 s'."""
    if seconds % 60:
        return num(f"{seconds:,}", lang) + " s"
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds % 360 == 0:
        return num(f"{seconds / 3600:g}", lang) + " h"
    return f"{seconds // 3600} h {seconds % 3600 // 60} min"


def waiting_method(figs: dict) -> str | None:
    """How a month treated waiting time: the basis it was taken off on, or None (nothing taken off)."""
    w = figs.get("sla_waiting")
    return w["basis"] if w and w["state"] == "applied" else None


def waiting_text(waiting: dict, source: dict, sla, lang: str = "en") -> list[str]:
    """The sentences on waiting time (only when the client's SLA settings switch it on). The export's column name is
    never printed."""
    never = []
    if source["response"] == "calculated":
        never.append(tr("Waiting time is never taken off response times.", lang))
    if waiting["state"] == "tool_flags":
        return never + [tr("Resolution SLA results come from the ticket tool; DeskScribe took no waiting time off "
                           "them.", lang)]
    if waiting["state"] != "applied":
        return never
    clock = "business" if waiting["basis"] == "business" else "24x7"
    taken = ", ".join(p for p, r in sla.priorities.items() if r.clock == clock)
    others = ", ".join(p for p, r in sla.priorities.items() if r.clock != clock)
    out = []
    if not taken:
        out.append(tr("Waiting time was not taken off: its time basis does not match the clock of any priority.", lang))
    elif waiting["basis"] == "calendar":
        out.append(tr("Waiting time recorded in the ticket export was taken off the resolution time for {priorities} "
                      "(around the clock).", lang).format(priorities=taken))
        if others:
            out.append(tr("It was not taken off for {others}: a total waiting time cannot be placed inside or outside "
                          "business hours.", lang).format(others=others))
    else:
        out.append(tr("Waiting time in business hours, as recorded in the ticket export, was taken off the resolution "
                      "time for {priorities}. This assumes the export counts the same business hours and public "
                      "holidays as above.", lang).format(priorities=taken))
        if others:
            out.append(tr("It was not taken off for {others}, which run around the clock.", lang).format(others=others))
    out += never
    n = lambda v: num(f"{v:,}", lang)  # noqa: E731
    total = sum(waiting[k] for k in ("used", "no_value", "not_usable", "other_clock"))  # = resolved (self-checked)
    out.append(tr("Resolved tickets: {total}. Waiting value used: {used}. No value, judged on the full time: {blank}. "
                  "Value longer than the ticket's own time, judged on the full time: {bad}. Priority not adjusted: "
                  "{other}.", lang).format(total=n(total), used=n(waiting["used"]), blank=n(waiting["no_value"]),
                                           bad=n(waiting["not_usable"]), other=n(waiting["other_clock"])))
    return out


def sla_source_text(source: dict, sla, lang: str = "en", waiting: dict | None = None) -> str:
    """Where the SLA figures come from, in plain words (and, when worked out, which clock was used)."""
    if source["resolution"] == source["response"]:
        text = tr("Resolution and response SLA met: {source}.", lang).format(
            source=tr(SOURCE_WORDS[source["resolution"]], lang))
    else:
        text = tr("Resolution SLA met: {resolution}. Response SLA met: {response}.", lang).format(
            resolution=tr(SOURCE_WORDS[source["resolution"]], lang),
            response=tr(SOURCE_WORDS[source["response"]], lang))
    if "calculated" in source.values():
        business = [p for p, r in sla.priorities.items() if r.clock == "business"]
        allday = [p for p, r in sla.priorities.items() if r.clock == "24x7"]
        parts = []
        if business:
            parts.append(tr("in business hours ({hours}, public holidays excluded) for {priorities}", lang).format(
                hours=sla.hours_in_words(lang), priorities=", ".join(business)))
        if allday:
            parts.append(tr("around the clock for {priorities}", lang).format(priorities=", ".join(allday)))
        clock_words = (tr(" The SLA clock runs {parts}.", lang) if waiting else
                       tr(" The SLA clock runs {parts}. Time on hold is not taken off.", lang))
        text += clock_words.format(parts=tr(" and ", lang).join(parts))
    if waiting:
        text = " ".join([text, *waiting_text(waiting, source, sla, lang)])
    return text


NONE_RECORDED = "None recorded."


def _points(d: _Doc, points: list[str]) -> None:
    if points:
        for pt in points:
            d.bullet(pt)
    else:
        d.text(tr(NONE_RECORDED, d.lang))


def _finish(d: _Doc, client: str, month: str, out_path: Path, copy: str, names, chart_labels: list[str],
            allow, branding=None) -> Path:
    lang = d.lang
    label = tr("INTERNAL - ", lang) if copy == "internal" else ""
    shown = branding.display_name if branding else client
    lead = f"{branding.provider_name} - " if branding and branding.provider_name else ""
    draft = tr("DeskScribe draft", lang)
    d.doc.sections[0].footer.paragraphs[0].text = f"{lead}{label}{draft} - {shown} - {month}"
    cp = d.doc.core_properties
    cp.author, cp.title = "DeskScribe", f"{tr('Monthly service review', lang)} {client} {month}"
    cp.last_modified_by = "DeskScribe"
    cp.created = cp.modified = next_month_start(month)
    # Save under a temporary name, check every part of the file, and only then give it its real name.
    checking = out_path.with_name(out_path.stem + ".checking.docx")
    d.doc.save(str(checking))
    hits = leakcheck.check_docx(checking, names or set(), allowed=list(allow), extra_texts=chart_labels)
    if hits:
        checking.unlink()
        raise leakcheck.LeakFound(f"{copy} copy NOT exported: the leak check found {len(hits)} hit(s):\n"
                                  + "\n".join(hits[:20])
                                  + "\nIf a hit is a company or team name and not a person, pass that word with --allow.")
    checking.replace(out_path)
    return out_path


def build_copies(tickets_csv, client, month, out_path, names, hours_csv=None, sla_settings=None, charts=None,
                 work_dir=None, allow=(), notes_path=None, history_dir=None, replace_month=False,
                 commentator=None, branding=None, pdf=False, pptx=False) -> dict[str, Path]:
    """Both copies from one run: <stem>_client.docx and <stem>_internal.docx. If either fails the leak check,
    neither is left behind.
    history_dir: the month history folder (history.py). Earlier months come from it, and this month is saved to it
    once both copies have passed the leak check. A month already stored with other figures stops the run before
    anything is built, unless replace_month=True.
    commentator: commentary.Commentator; the commentary is written once and both copies get the same text.
    branding: a branding file or branding.Branding, read once; both copies get the same branding.
    pdf: also a PDF of each copy (pdf.py, LibreOffice), added as "client_pdf" and "internal_pdf"; a PDF that
    fails a check removes everything this call made.
    pptx: also a PowerPoint copy of each (slides.py, made from the Word copy), added as "client_pptx" and
    "internal_pptx"; likewise, a deck that fails a check removes everything this call made."""
    if commentator is None:
        commentator = commentary_mod.Commentator("rules")
    out_path = Path(out_path)
    work = Path(work_dir) if work_dir else out_path.parent / f"{out_path.stem}_charts"
    if branding is not None and not isinstance(branding, branding_mod.Branding):
        branding = branding_mod.read_branding(branding, client, work / "branding")
    history = None
    if history_dir is not None:
        history = history_mod.load(history_dir, client)
        figs, hours = _month_to_store(tickets_csv, client, month, hours_csv, sla_settings)
        history_mod.save_month(history_dir, client, figs, hours, replace=replace_month, dry_run=True,
                               names=names or (), allow=allow)
    soffice = pdf_mod.find_soffice() if pdf else None  # no LibreOffice = stop before anything is built
    for copy in COPIES:  # an earlier run's PDF or deck must never stand beside new Word copies
        for ext, error, app in (("pdf", pdf_mod.PdfError, "a PDF viewer"),
                                ("pptx", slides_mod.SlidesError, "PowerPoint")):
            old = out_path.with_name(f"{out_path.stem}_{copy}.{ext}")
            try:
                old.unlink(missing_ok=True)
            except OSError:
                raise error(f"{old.name} from an earlier run cannot be removed: close it if it is open in "
                            f"{app}") from None
    done: dict[str, Path] = {}
    try:
        for copy in COPIES:
            done[copy] = build_report(tickets_csv, client, month, out_path.with_name(f"{out_path.stem}_{copy}.docx"),
                                      hours_csv=hours_csv, sla_settings=sla_settings, charts=charts, work_dir=work,
                                      copy=copy, names=names, allow=allow, notes_path=notes_path, history=history,
                                      commentator=commentator, branding=branding)
        if pdf:
            for copy in COPIES:
                done[f"{copy}_pdf"] = out_path.with_name(f"{out_path.stem}_{copy}.pdf")
                pdf_mod.to_pdf(done[copy], names=names or (), allow=allow, soffice=soffice)
        if pptx:
            for copy in COPIES:
                done[f"{copy}_pptx"] = out_path.with_name(f"{out_path.stem}_{copy}.pptx")
                slides_mod.to_pptx(done[copy], names=names or (), allow=allow,
                                   lang=getattr(commentator, "language", "en"))
        if history_dir is not None:
            history_mod.save_month(history_dir, client, figs, hours, replace=replace_month,
                                   names=names or (), allow=allow)
    except Exception:
        for p in done.values():
            p.unlink(missing_ok=True)
        raise
    return done


def _month_to_store(tickets_csv, client, month, hours_csv, sla_settings) -> tuple[dict, dict | None]:
    """The month's figures exactly as build_report computes them (same engine calls), for the history."""
    sla = sla_mod.read_settings(sla_settings, client) if sla_settings is not None else None
    df, rows = figures.load(tickets_csv)
    figs = figures.month_figures(df, rows, client, month, sla=sla)
    hours = None
    if hours_csv:
        hdf, hrows = hours_figures.load(hours_csv)
        hours = hours_figures.hours_month(hdf, hrows, client, month)
    return figs, hours


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m servicebrief.report")
    ap.add_argument("--tickets", required=True)
    ap.add_argument("--client", required=True)
    ap.add_argument("--month", required=True, help="YYYY-MM")
    ap.add_argument("--out", required=True)
    ap.add_argument("--hours")
    ap.add_argument("--sla-settings", help="the client's SLA settings file (start one with "
                                           "python -m servicebrief.sla_settings)")
    ap.add_argument("--branding", help="the client's branding file: names, logos, colours, layout (start one with "
                                       "python -m servicebrief.branding)")
    ap.add_argument("--names", required=True,
                    help="names list file (one name or e-mail per line) for the leak check")
    ap.add_argument("--allow", action="append", default=[],
                    help="a word that is a company or team name, not a person, even though it matches a surname "
                         "on the names list (repeat for more words)")
    ap.add_argument("--notes", help="the service manager's notes file for this client and month "
                                    "(start one with python -m servicebrief.notes)")
    ap.add_argument("--history", help="month history folder: earlier months come from it, and this month is "
                                      "saved to it (python -m servicebrief.history fills it from a longer export)")
    ap.add_argument("--replace-month", action="store_true",
                    help="overwrite this month in the history when it is stored with other figures")
    ap.add_argument("--commentary", choices=commentary_mod.MODES, default="rules",
                    help="none: empty boxes for the service manager; rules: fixed sentences, no AI (default); "
                         "cloud: Claude drafts it - " + commentary_mod.CLOUD_PRIVACY + " local: the model on this "
                         "computer drafts it (nothing leaves the computer)")
    ap.add_argument("--language", choices=commentary_mod.LANGUAGES, default="en",
                    help="report language: headings, tables, charts and commentary (en, de or es)")
    ap.add_argument("--model", help=f"model name (cloud default {commentary_mod.DEFAULT_MODEL}, local default "
                                    f"{commentary_mod.DEFAULT_LOCAL_MODEL})")
    ap.add_argument("--pdf", action="store_true",
                    help="also a PDF of each copy, made by LibreOffice (free; Word is not needed)")
    ap.add_argument("--pptx", action="store_true",
                    help="also a PowerPoint copy of each, made from the Word copy")
    ap.add_argument("--local-url", default=commentary_mod.DEFAULT_LOCAL_URL,
                    help="the local model's OpenAI-compatible address")
    a = ap.parse_args(argv)
    try:
        names = leakcheck.read_names(a.names)
        commentator = commentary_mod.Commentator(a.commentary, a.language, model=a.model, local_url=a.local_url)
        for p in build_copies(a.tickets, a.client, a.month, a.out, names, hours_csv=a.hours,
                              sla_settings=a.sla_settings, allow=a.allow, notes_path=a.notes,
                              history_dir=a.history, replace_month=a.replace_month,
                              commentator=commentator, branding=a.branding, pdf=a.pdf, pptx=a.pptx).values():
            print(p)
    except (ValueError, OSError, figures.InvalidTickets, figures.FigureMismatch, leakcheck.LeakFound,
            pdf_mod.PdfError, slides_mod.SlidesError) as e:
        sys.exit(f"Stopped: {e}")


if __name__ == "__main__":
    main()
