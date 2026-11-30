"""Step 11: the reports for every client of one MSP in one run, and a summary sheet.

    python -m servicebrief.batch --tickets T --month YYYY-MM --names N --out DIR
        [--hours H] [--sla-dir D] [--notes-dir D] [--branding-dir D] [--history D] [--client C ...] [--allow W ...]
        [--commentary none|rules|cloud|local] [--language en|de|es] [--model M] [--local-url U] [--pdf] [--pptx]

Which clients: every client with tickets opened or resolved in the month (the single report's rule); every
client named by an SLA settings file in --sla-dir that is not in the export at all (so a missing client shows up
as a problem); or only the ones named with --client. A client in the export with nothing opened or resolved in
the month gets a "not included" row: every client in the export is on the sheet.

Files are matched by what they say, not by their names: an SLA settings file belongs to the client on its
`client = "..."` line (a branding file too); a notes file to the client and month on its `Client:` and `Month:` lines (notes for other
months are ignored). Two files for one client is a problem for that client.

One client's problem never stops the others. It gets a row on the summary sheet with what went wrong and what to
do; its report is not written (a report with a problem is never left half-made). The run stops for everyone only
when something affects them all: the ticket or names file cannot be read, or the commentary setting is wrong
(no API key, local model not answering).

The summary sheet `<out>/summary_<month>.xlsx` (and the same table printed) has no names in it: its own text is
leak-checked before it is written; a detail that would name someone is replaced by a note.
"""
from __future__ import annotations

import argparse
import csv
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from servicebrief import commentary as commentary_mod
from servicebrief import facts as facts_mod
from servicebrief import branding as branding_mod
from servicebrief import pdf as pdf_mod
from servicebrief import slides as slides_mod
from servicebrief import figures, history, hours_figures, leakcheck, notes, report, sla_settings
from servicebrief.wording import check_language, tr

READY, WARN, PROBLEM, SKIPPED = "Ready", "Ready - see remarks", "Problem - not built", "Not included"

ADVICE = {
    "missing SLA settings": "Add an SLA settings file for this client to the SLA folder "
                            "(start one with python -m servicebrief.sla_settings --client \"<name>\" --out <file>).",
    "SLA settings problem": "Fix the client's SLA settings file as the details say, then run again.",
    "leak hit": "Remove the name or contact detail shown (masked) from the file the details name. If it is a "
                "company or team word, not a person, confirm it with --allow.",
    "figure mismatch": "Do not send a report for this client. The two ways of working out the figures disagree: "
                       "this is a fault in the tool, report it.",
    "missing data": "Check that the ticket export covers this client and month.",
    "notes problem": "Fix the client's notes file as the details say, then run again.",
    "history problem": "The month history for this client disagrees with this export; see the details "
                       "(--replace-month on the single report overwrites a stored month).",
    "branding problem": "Fix the client's branding file as the details say (or take it out of the branding folder "
                        "to use the default look), then run again.",
    "commentary": "The commentary setting failed (API key, model name or local model address); see the details.",
    "client name problem": "Two clients give the same file name, or the name has no letters or digits: rename the "
                           "client in the export, or run them one at a time with --client and a different --out.",
    "PDF problem": "The Word copies were fine but the PDF failed a check; see the details. Nothing was kept for "
                   "this client: run it again, or without --pdf.",
    "PowerPoint problem": "The Word copies were fine but the PowerPoint copy failed a check; see the details. Nothing "
                          "was kept for this client: run it again, or without --pptx.",
    "unexpected fault": "Something went wrong that the tool does not expect: report it with the details.",
}


@dataclass
class Row:
    client: str
    status: str = ""
    problem: str = ""
    details: str = ""
    client_copy: str = ""
    internal_copy: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def advice(self) -> str:
        return ADVICE.get(self.problem, "")


def _kind(e: Exception) -> str:
    if isinstance(e, (leakcheck.LeakFound, commentary_mod.PromptLeak)):
        return "leak hit"
    if isinstance(e, (figures.FigureMismatch, facts_mod.FactMismatch)):
        return "figure mismatch"
    if isinstance(e, (sla_settings.SettingsError, figures.MissingHolidays, figures.WaitingNotRead)):
        return "SLA settings problem"
    if isinstance(e, pdf_mod.PdfError):
        return "PDF problem"
    if isinstance(e, slides_mod.SlidesError):
        return "PowerPoint problem"
    if isinstance(e, branding_mod.BrandingError):
        return "branding problem"
    if isinstance(e, notes.NotesError):
        return "notes problem"
    if isinstance(e, history.HistoryError):
        return "history problem"
    return "unexpected fault"


def _month_activity(rows: list[dict[str, str]], month: str) -> dict[str, int]:
    """Tickets per client opened or resolved in the month (cancelled ones left out): the same rule as the single
    report, which has nothing to say for a client with neither."""
    out: dict[str, int] = {}
    for r in rows:
        c = r["client"]
        out.setdefault(c, 0)
        if r["status"] == "cancelled":
            continue
        if r["opened_at"][:7] == month or (r.get("resolved_at") or "")[:7] == month:
            out[c] += 1
    return out


def _sla_files(folders, what: str = "settings", lang: str = "en") -> tuple[dict[str, list[Path]], list[str]]:
    """{client: [files]} from the client line of each .toml file; unreadable files are listed as problems.
    folders: one folder, a list of folders (the page adds one per remembered file), or None."""
    found: dict[str, list[Path]] = {}
    bad: list[str] = []
    if not isinstance(folders, (list, tuple)):
        folders = [folders] if folders else []
    for p in (p for folder in folders for p in sorted(Path(folder).glob("*.toml"))):
        try:
            with open(p, "rb") as f:
                client = tomllib.load(f).get("client")
        except (tomllib.TOMLDecodeError, OSError) as e:
            bad.append(tr("{file}: not a readable settings file ({error})" if what == "settings" else
                          "{file}: not a readable branding file ({error})", lang).format(
                file=p.name, error=str(e).splitlines()[0]))
            continue
        if not isinstance(client, str) or not client.strip():
            bad.append(tr('{file}: has no client = "..." line', lang).format(file=p.name))
            continue
        found.setdefault(" ".join(client.split()), []).append(p)  # "Acme  Ltd" is "Acme Ltd", as when read
    return found, bad


def _notes_files(folder: Path | None, month: str, lang: str = "en") -> tuple[dict[str, list[Path]], list[str]]:
    """{client: [files]} for this month, from the Client: and Month: lines at the top of each .txt file."""
    found: dict[str, list[Path]] = {}
    bad: list[str] = []
    for p in sorted(folder.glob("*.txt")) if folder else []:
        try:
            lines = [ln.strip() for ln in p.read_text(encoding="utf-8-sig").splitlines()]
        except (UnicodeDecodeError, OSError):
            bad.append(tr("{file}: not UTF-8 text", lang).format(file=p.name))
            continue
        head = {}
        for ln in lines:  # read as notes.read_notes reads it: "# " comments, any case, spaces in the name
            if not ln or ln.startswith("# "):
                continue
            m = re.fullmatch(r"(client|month)\s*:\s*(.*)", ln, re.I)
            if not m:
                break
            head.setdefault(m.group(1).lower(), " ".join(m.group(2).split()))
        if "client" not in head or "month" not in head:
            bad.append(tr("{file}: does not start with 'Client: <name>' and 'Month: YYYY-MM'", lang).format(
                file=p.name))
            continue
        if head["month"] == month:
            found.setdefault(head["client"], []).append(p)
    return found, bad


def run(tickets, month: str, names_path, out_dir, hours=None, sla_dir=None, notes_dir=None, history_dir=None,
        clients=None, allow=(), commentary="rules", language="en", model=None, local_url=None,
        make_commentator=None, log=print, branding_dir=None, pdf=False, pptx=False) -> tuple[list[Row], Path]:
    """Build every client's reports; returns the rows and the summary sheet's path.
    make_commentator(client) -> Commentator, for tests (default: a new one per client with the given settings)."""
    history._check_month(month)
    lang = check_language(language)
    if pdf:
        pdf_mod.find_soffice()  # no LibreOffice stops the run before anything is built
    out_dir = Path(out_dir)
    names = leakcheck.read_names(names_path)
    _, rows = figures.load(tickets)  # a broken export stops everyone (raises)
    activity = _month_activity(rows, month)
    sla_found, sla_bad = _sla_files(sla_dir, lang=lang)
    brand_found, brand_bad = _sla_files(branding_dir, "branding", lang)
    notes_found, notes_bad = _notes_files(Path(notes_dir) if notes_dir else None, month, lang)
    hours_clients = None
    if hours:
        hours_figures.load(hours)  # a broken hours file stops everyone (raises), not one row per client
        with open(hours, newline="", encoding="utf-8") as f:
            hours_clients = {r["client"] for r in csv.DictReader(f) if (r.get("date") or "")[:7] == month}
    if make_commentator is None:
        def make_commentator(_client):
            return commentary_mod.Commentator(commentary, language, model=model,
                                              local_url=local_url or commentary_mod.DEFAULT_LOCAL_URL,
                                              log=lambda _: None)
        make_commentator(None)  # a wrong mode or language stops before anything is built

    if clients:
        wanted = list(dict.fromkeys(clients))
    else:
        wanted = sorted({c for c, n in activity.items() if n} | {c for c in sla_found if c not in activity})
    out_rows: list[Row] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    if commentary == "cloud":
        log(f"Cloud commentary: {len(wanted)} call(s) to Claude, one per client. {commentary_mod.CLOUD_PRIVACY}")
    stopped: str | None = None
    used: dict[str, str] = {}
    for client in wanted:
        row = Row(client)
        out_rows.append(row)
        if leakcheck.find_leaks([("client name", client)], names, list(allow)):
            row.client = leakcheck.mask(client)
            row.status, row.problem = PROBLEM, "leak hit"
            row.details = tr("the client name matches a name on the names list; if it is a company word, not a "
                             "person, confirm it with --allow", lang)
            continue
        try:
            slug = history.slug(client)
        except history.HistoryError as e:
            row.status, row.problem, row.details = PROBLEM, "client name problem", str(e)
            continue
        if slug in used:
            row.status, row.problem = PROBLEM, "client name problem"
            row.details = tr("gives the same file name ({slug}) as {other}; not built, so neither is overwritten",
                             lang).format(slug=slug, other=used[slug])
            continue
        used[slug] = client
        _remove_old(out_dir, slug, month)  # an earlier run's files must not stand beside a problem row
        if stopped:
            row.status, row.problem = PROBLEM, "commentary"
            row.details = tr("not built: the run stopped ({why})", lang).format(why=stopped)
            continue
        if not activity.get(client):
            row.status, row.problem = PROBLEM, "missing data"
            row.details = (tr("no tickets for this client in the export", lang) if client not in activity
                           else tr("no tickets opened, resolved or open in {month}", lang).format(month=month))
            continue
        sla = sla_found.get(" ".join(client.split()), [])
        if not sla:
            row.status, row.problem = PROBLEM, "missing SLA settings"
            row.details = tr("no SLA settings file in the SLA folder names this client" if sla_dir else
                             "no SLA folder given (--sla-dir)", lang)
            continue
        if len(sla) > 1:
            row.status, row.problem = PROBLEM, "SLA settings problem"
            row.details = tr("more than one SLA settings file names this client: {files}", lang).format(
                files=", ".join(p.name for p in sla))
            continue
        nts = notes_found.get(client, [])
        if len(nts) > 1:
            row.status, row.problem = PROBLEM, "notes problem"
            row.details = tr("more than one notes file for {month}: {files}", lang).format(
                month=month, files=", ".join(p.name for p in nts))
            continue
        brands = brand_found.get(" ".join(client.split()), [])
        if len(brands) > 1:
            row.status, row.problem = PROBLEM, "branding problem"
            row.details = tr("more than one branding file names this client: {files}", lang).format(
                files=", ".join(p.name for p in brands))
            continue
        if branding_dir and not brands:
            row.warnings.append(tr("no branding file for this client (the default look is used)", lang))
        if hours_clients is not None and client not in hours_clients:
            row.warnings.append(tr("no hours for this client in {month} in the hours file", lang).format(month=month))
        if notes_dir and not nts:
            row.warnings.append(tr("no service manager's notes for {month}", lang).format(month=month))
        stem = out_dir / f"{slug}_{month}.docx"
        com = make_commentator(client)
        try:
            try:
                done = report.build_copies(tickets, client, month, stem, names, hours_csv=hours,
                                           sla_settings=sla[0], allow=list(allow),
                                           notes_path=nts[0] if nts else None, history_dir=history_dir,
                                           commentator=com, branding=brands[0] if brands else None,
                                           **({"pdf": True} if pdf else {}),
                                           **({"pptx": True} if pptx else {}))
            except BaseException:
                _remove_old(out_dir, slug, month)  # nothing of a failed client is left (the charts folder too)
                raise
        except commentary_mod.PromptLeak as e:  # this client's data, not a setting
            row.status, row.problem, row.details = PROBLEM, "leak hit", _short(e)
            continue
        except commentary_mod.CommentaryError as e:  # a setting: every other client would fail the same way
            stopped = str(e).splitlines()[0]
            row.status, row.problem, row.details = PROBLEM, "commentary", stopped
            continue
        except Exception as e:  # noqa: BLE001 - one client's fault must not stop the rest; it is listed
            row.status, row.problem = PROBLEM, _kind(e)
            row.details = _short(e)
            continue
        row.client_copy, row.internal_copy = done["client"].name, done["internal"].name
        for kind, words in (("pdf", " + PDF"), ("pptx", " + PowerPoint")):
            if f"client_{kind}" in done:
                row.client_copy += words
                row.internal_copy += words
        r = com.result
        if r is not None:
            if r.fallback:
                row.warnings.append(tr("the model's commentary could not be used ({why}); fixed sentences used",
                                       lang).format(why=commentary_mod._reason(r.fallback, lang)))
            if r.removed_count():
                row.warnings.append(tr("{n} commentary sentence(s) removed by the number check (listed at the end "
                                       "of the internal copy)", lang).format(n=r.removed_count()))
        row.status = WARN if row.warnings else READY
    for c in sorted(set(activity) - set(wanted)):
        if clients:
            continue  # only the clients asked for
        out_rows.append(Row(c, SKIPPED, details=tr("no tickets opened, resolved or open in {month}", lang)
                            .format(month=month)))
    a_file = tr("(a file)", lang)
    out_rows += [Row(a_file, PROBLEM, "SLA settings problem", line) for line in sla_bad]
    out_rows += [Row(a_file, PROBLEM, "branding problem", line) for line in brand_bad]
    out_rows += [Row(a_file, PROBLEM, "notes problem", line) for line in notes_bad]
    _hide_names(out_rows, names, allow, lang)
    sheet = write_sheet(out_rows, out_dir / f"summary_{month}.xlsx", month, lang)
    if stopped:
        raise commentary_mod.CommentaryError(f"run stopped: {stopped} (summary written to {sheet})")
    return out_rows, sheet


_PATH = re.compile(r"(?:[A-Za-z]:)?[\\/]?(?:[^\s\\/:'\"()]+[\\/])+([^\s\\/'\"()]+)")


def _short(e: Exception) -> str:
    """The error on one line, with folder paths cut to the file name: a path under C:\\Users\\<name> would
    otherwise make the leak check hide the whole message."""
    text = " ".join(str(e).split())
    text = _PATH.sub(lambda m: m.group(1) if ("\\" in m.group(0) or m.group(0).count("/") > 1
                                             or m.group(0)[1:2] == ":") else m.group(0), text)
    return f"{type(e).__name__}: {text[:600]}"


def _remove_old(out_dir: Path, slug: str, month: str) -> None:
    """Delete this client's report files for this month from an earlier run (only these exact names)."""
    for copy in report.COPIES:
        (out_dir / f"{slug}_{month}_{copy}.docx").unlink(missing_ok=True)
        (out_dir / f"{slug}_{month}_{copy}.pdf").unlink(missing_ok=True)
        (out_dir / f"{slug}_{month}_{copy}.pptx").unlink(missing_ok=True)
    charts = out_dir / f"{slug}_{month}_charts"
    if charts.is_dir() and not charts.is_symlink():
        shutil.rmtree(charts)


def _hide_names(rows: list[Row], names, allow, lang: str = "en") -> None:
    """The sheet must not name anyone either: any text the leak check flags is replaced."""
    for r in rows:
        for attr in ("details",):
            text = getattr(r, attr)
            if text and leakcheck.find_leaks([("summary", text)], names, list(allow)):
                setattr(r, attr, tr("details hidden here because they contain a protected word; run this client's "
                                    "report on its own (python -m servicebrief.report) to see them masked", lang))
        r.warnings = [w if not leakcheck.find_leaks([("summary", w)], names, list(allow)) else
                      tr("a warning was hidden because it contains a protected word", lang) for w in r.warnings]
    for r in rows:
        if leakcheck.find_leaks([("summary", r.client)], names, list(allow)):
            r.client = leakcheck.mask(r.client)


def write_sheet(rows: list[Row], path: Path, month: str, lang: str = "en") -> Path:
    """The summary sheet. Statuses, problem kinds and advice are kept in English in the rows and put into the
    sheet's language here; details and remarks are already in it (error details from deeper down stay English)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = tr("Reports {month}", lang).format(month=month)
    head = [tr(h, lang) for h in ("Client", "Status", "Problem", "What to do", "Details", "Client copy",
                                  "Internal copy", "Remarks")]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    fills = {READY: "C6EFCE", WARN: "FFEB9C", PROBLEM: "FFC7CE", SKIPPED: "EDEDED"}
    for r in rows:
        ws.append([r.client, tr(r.status, lang) if r.status else r.status,
                   tr(r.problem, lang) if r.problem else r.problem, tr(r.advice, lang) if r.advice else r.advice,
                   r.details, r.client_copy, r.internal_copy, "; ".join(r.warnings)])
        ws.cell(ws.max_row, 2).fill = PatternFill("solid", fgColor=fills.get(r.status, "FFFFFF"))
    for col, width in zip("ABCDEFGH", (28, 22, 22, 50, 60, 34, 34, 50)):
        ws.column_dimensions[col].width = width
    for line in ws.iter_rows(min_row=2):
        for c in line:
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if isinstance(c.value, str) and c.value.startswith("="):
                c.data_type = "s"  # text from an export is never run as an Excel formula
    ws.freeze_panes = "A2"
    counts = {s: sum(1 for r in rows if r.status == s) for s in (READY, WARN, PROBLEM, SKIPPED)}
    ws2 = wb.create_sheet(tr("Totals", lang))
    for s, n in counts.items():
        ws2.append([tr(s, lang), n])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def print_rows(rows: list[Row], log=print) -> None:
    for r in rows:
        line = f"{r.status:<24} {r.client}"
        if r.problem:
            line += f": {r.problem}: {r.details}"
        log(line)
        for w in r.warnings:
            log(f"{'':<24}   remark: {w}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m servicebrief.batch",
                                 description="Both report copies for every client in one run, plus a summary sheet.")
    ap.add_argument("--tickets", required=True)
    ap.add_argument("--month", required=True, help="YYYY-MM")
    ap.add_argument("--names", required=True, help="names list file for the leak check")
    ap.add_argument("--out", required=True, help="folder for the reports and the summary sheet")
    ap.add_argument("--hours")
    ap.add_argument("--sla-dir", help="folder of SLA settings files (one per client, any file name)")
    ap.add_argument("--notes-dir", help="folder of notes files (matched by their Client: and Month: lines)")
    ap.add_argument("--pdf", action="store_true", help="also a PDF of each copy (LibreOffice, free)")
    ap.add_argument("--pptx", action="store_true", help="also a PowerPoint copy of each report")
    ap.add_argument("--branding-dir", help="folder of branding files (one per client, matched by their client line)")
    ap.add_argument("--history", help="month history folder (as for the single report)")
    ap.add_argument("--client", action="append", help="only this client (repeat for more)")
    ap.add_argument("--allow", action="append", default=[])
    ap.add_argument("--commentary", choices=commentary_mod.MODES, default="rules",
                    help="as for the single report; cloud makes one call to Claude per client. "
                         + commentary_mod.CLOUD_PRIVACY)
    ap.add_argument("--language", choices=commentary_mod.LANGUAGES, default="en",
                    help="report language: headings, tables, charts, commentary and the summary sheet (en, de or es)")
    ap.add_argument("--model")
    ap.add_argument("--local-url", default=commentary_mod.DEFAULT_LOCAL_URL)
    a = ap.parse_args(argv)
    try:
        rows, sheet = run(a.tickets, a.month, a.names, a.out, hours=a.hours, sla_dir=a.sla_dir,
                          notes_dir=a.notes_dir, history_dir=a.history, branding_dir=a.branding_dir, pdf=a.pdf,
                          pptx=a.pptx, clients=a.client, allow=a.allow,
                          commentary=a.commentary, language=a.language, model=a.model, local_url=a.local_url)
    except (ValueError, OSError, figures.InvalidTickets, leakcheck.LeakFound, pdf_mod.PdfError) as e:
        print(f"Stopped: {e}")
        return 2
    print_rows(rows)
    built = sum(1 for r in rows if r.client_copy)
    problems = sum(1 for r in rows if r.status == PROBLEM)
    print(f"{built} client(s) built, {problems} with a problem. Summary: {sheet}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
