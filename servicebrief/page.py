"""Step 15: a small local web page for the monthly run (standard library only).

    python -m servicebrief.page [--port N] [--no-browser] [--work DIR] [--remember DIR]

The service manager drops in the ticket export, picks the tool, month and clients, presses "Make reports" and
downloads the results. Under the hood it calls `batch.run(...)` and nothing else: no figure, report or leak-check
logic lives here.

Local only: it listens on 127.0.0.1, refuses a Host header that is not this address (DNS rebinding), and every POST
must carry the token made when the server started. No run is ever deleted: each run gets its own new folder
`<work>/<YYYYMMDD-HHMMSS>[-n]/` with `inputs/`, `reports/` and a small `state.json`.

SLA settings, branding and the staff names list can be remembered for next month (remember.py), in a folder of this
user. A remembered file is replaced only when the person chooses that, and removed only with its Remove button.
A client's SLA settings and branding can also be made and edited in forms here (settings_edit.py).
"""
from __future__ import annotations

import argparse
import copy
import html
import json
import re
import secrets
import sys
import threading
import traceback
import webbrowser
import zipfile
from datetime import datetime
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from servicebrief import batch, commentary as commentary_mod, figures, leakcheck
from servicebrief import pdf as pdf_mod
from servicebrief import slides as slides_mod
from servicebrief import remember as remember_mod
from servicebrief import branding as branding_mod, settings_edit, sla_settings
from servicebrief.readers import mapped, matching
from servicebrief.readers.mapped import ReaderStop

DEFAULT_PORT = 8531
DEFAULT_WORK = Path("out") / "page_runs"
MAX_UPLOAD = 300 * 1024 * 1024  # bytes for the whole upload; tests lower it
MAX_FORM = 1024 * 1024  # the clients form has no files
MAX_SETTINGS = 20 * 1024 * 1024  # the settings form with its two logos (the reader's own limit is 2 MB each)
MAX_ROUNDS = 6  # question rounds: columns, dates, time zones and values; a few at most

TOOLS = (("servicenow", "ServiceNow"), ("jira", "Jira Service Management"), ("topdesk", "TOPdesk"),
         ("freshservice", "Freshservice"), ("zendesk", "Zendesk"),
         ("autotask", "Datto Autotask PSA (untested with a real export)"),
         ("common","Already in DeskScribe's common format"))
COMMENTARY = (("rules", "Written by fixed rules (no AI)"), ("none", "Leave empty"),
              ("local", "Local model"), ("cloud", "Claude (cloud)"))
IMAGES = (".png", ".jpg", ".jpeg")
TYPES = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         ".pdf": "application/pdf",
         ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         ".zip": "application/zip"}
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{d}{i}" for d in ("COM", "LPT") for i in range(1, 10)}
RUN_ID = re.compile(r"\d{8}-\d{6}(?:-\d+)?")
STOP_ERRORS = (ReaderStop, ValueError, OSError, figures.InvalidTickets, leakcheck.LeakFound, pdf_mod.PdfError,
               slides_mod.SlidesError)
CLOUD_NOTE = commentary_mod.CLOUD_PRIVACY.replace("With --commentary cloud,", "With Claude (cloud),")
_lock = threading.Lock()  # one run is made at a time


class Stop(Exception):
    """A plain-words reason the page stops; shown as 'Stopped: ...'."""


# ---------------------------------------------------------------------------------------------------------------
# Files and folders

def clean_name(name: str) -> str:
    """Only the base name, nothing outside [A-Za-z0-9._ -], never starting with a dot."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(". ")[:100].strip(". ")
    if base.split(".")[0].strip().upper() in RESERVED:
        base = "_" + base  # "NUL.csv" would be written to the Windows null device and lost
    return base or "file"


def save_upload(folder: Path, name: str, data: bytes) -> Path:
    """Write the file under a cleaned name; a second file of the same name gets -2, -3, ... (never overwrites)."""
    folder.mkdir(parents=True, exist_ok=True)
    base = clean_name(name)
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""
    n = 1
    while True:
        cand = folder / (base if n == 1 else f"{stem}-{n}{'.' + ext if ext else ''}")
        try:
            with open(cand, "xb") as f:
                f.write(data)
            return cand
        except FileExistsError:
            n += 1


def new_run(work: Path) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    base = datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 1
    while True:
        run = work / (base if n == 1 else f"{base}-{n}")
        try:
            run.mkdir()
            break
        except FileExistsError:
            n += 1
    (run / "inputs").mkdir()
    (run / "reports").mkdir()
    return run


def run_folder(work: Path, run_id: str) -> Path | None:
    if not RUN_ID.fullmatch(run_id or ""):
        return None
    run = work / run_id
    return run if (run / "state.json").is_file() else None


def read_state(run: Path) -> dict:
    return json.loads((run / "state.json").read_text(encoding="utf-8"))


def write_state(run: Path, state: dict) -> None:
    (run / "state.json").write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def parse_multipart(content_type: str, body: bytes) -> dict[str, list[tuple[str | None, bytes]]]:
    """{field: [(file name or None, bytes), ...]} with the standard library's email parser."""
    raw = b"Content-Type: " + content_type.encode("latin-1", "replace") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body
    msg = BytesParser(policy=policy.HTTP).parsebytes(raw)
    if not msg.is_multipart():
        raise Stop("The form could not be read. Reload the page and try again.")
    fields: dict[str, list[tuple[str | None, bytes]]] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        fields.setdefault(str(name), []).append((part.get_filename(), data))
    return fields


def _text(fields, name: str, default: str = "") -> str:
    vals = fields.get(name)
    return vals[0][1].decode("utf-8", "replace").strip() if vals else default


def _files(fields, name: str) -> list[tuple[str, bytes]]:
    return [(fn, data) for fn, data in fields.get(name, []) if fn]


# ---------------------------------------------------------------------------------------------------------------
# Screen 1 -> 2: read and check the files

def check_files(work: Path, store: Path, fields) -> str:
    """Save the uploads, read the export, write state.json; returns the run id. Raises Stop / reader errors."""
    tool = _text(fields, "tool")
    if tool not in dict(TOOLS):
        raise Stop("Pick the ticket tool.")
    export_lang = _text(fields, "export_lang", "en")
    if export_lang not in ("en", "de"):
        raise Stop("Pick the interface language of the export: English or German.")
    if tool != "common" and not mapped.has_map(_map_name(tool, export_lang)):
        raise Stop(f"{dict(TOOLS)[tool]} is only read with English column names. Set \"Column names in the export\" "
                   "to English and check the files again.")
    month = _text(fields, "month")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise Stop("Pick the month (year and month, like 2026-10).")
    language = _text(fields, "language", "en")
    if language not in commentary_mod.LANGUAGES:
        raise Stop("Pick the report language: English, German or Spanish.")
    com = _text(fields, "commentary", "rules")
    if com not in commentary_mod.MODES:
        raise Stop("Pick how the commentary is written.")
    local_url = local_model = ""
    if com == "local":  # the two boxes count only for this choice
        local_url, local_model = _text(fields, "local_url"), _text(fields, "local_model")
        commentary_mod.check_local_settings(local_url, local_model)
    pdf = _text(fields, "pdf") == "1"
    pptx = _text(fields, "pptx") == "1"
    ask_again = _text(fields, "ask_again") == "1"
    allow = [w.strip() for w in _text(fields, "allow").splitlines() if w.strip()]
    export = _files(fields, "export")
    if not export:
        raise Stop("Choose the ticket export file.")
    if len(export) > 1:
        raise Stop("Choose one ticket export file (not several).")
    for fn, _ in _files(fields, "sla"):
        if not fn.lower().endswith(".toml"):
            raise Stop(f"SLA settings file {clean_name(fn)!r} must be a .toml file.")
    for fn, _ in _files(fields, "notes"):
        if not fn.lower().endswith(".txt"):
            raise Stop(f"Notes file {clean_name(fn)!r} must be a .txt file.")
    for fn, _ in _files(fields, "branding"):
        if not fn.lower().endswith((".toml",) + IMAGES):
            raise Stop(f"Branding file {clean_name(fn)!r} must be a .toml file or a logo picture "
                       f"({', '.join(IMAGES)}).")
    if len(_files(fields, "hours")) > 1:
        raise Stop("Choose one hours file (not several).")
    if pdf:
        pdf_mod.find_soffice()  # PDF copies need LibreOffice: say so now, not after the wait

    run = new_run(work)
    inputs = run / "inputs"
    state: dict = {"stage": "new", "tool": tool, "export_lang": export_lang, "month": month,
                   "language": language, "commentary": com, "pdf": pdf, "pptx": pptx, "allow": allow, "dirs": {},
                   "log": [], "local_url": local_url, "local_model": local_model,
                   "store": str(store), "remember": _text(fields, "remember") == "1"}
    write_state(run, state)
    export_path = save_upload(inputs, export[0][0], export[0][1])
    uploaded_names = None
    names_up = _files(fields, "names_file")
    if len(names_up) > 1:
        raise Stop("Choose one staff names list (not several).")
    if names_up:
        p = save_upload(inputs, names_up[0][0], names_up[0][1])
        uploaded_names = leakcheck.read_names(p)
    for field, folder in (("sla", "sla"), ("notes", "notes"), ("branding", "branding")):
        for fn, data in _files(fields, field):
            save_upload(inputs / folder, fn, data)
            state["dirs"][field] = str(inputs / folder)
            if field == "branding" and fn.lower().endswith(IMAGES):
                # a logo is found relative to the branding file: "logo.png" or "logos/logo.png" both work
                save_upload(inputs / folder / "logos", fn, data)
    hours = _files(fields, "hours")
    if hours:
        state["hours"] = str(save_upload(inputs / "hours", hours[0][0], hours[0][1]))

    state["export"] = str(export_path)
    if uploaded_names is not None:
        state["names_upload"] = str(p)
    if tool == "common":
        write_state(run, state)
        _finish_check(run)
        return run.name
    map_name = _map_name(tool, export_lang)
    mpath = _matches_path(work, map_name)
    if mpath.exists() and not ask_again:
        matches = matching.load_matches(mpath, map_name)  # CannotMatch (a ReaderStop) stops on screen 1
    else:
        matches = matching.new_matches(map_name)
    state.update(map_name=map_name, matches_path=str(mpath), ask_again=ask_again, matches=matches, rounds=0)
    write_state(run, state)
    hint = _wrong_choice_words(export_path, tool, export_lang)
    if hint:
        raise Stop(hint)
    try:
        qs = matching.questions(export_path, mapped.load_map(map_name), matches)
    except matching.NotThisTool as e:
        raise Stop(_reader_stop_words(export_path, tool, export_lang, str(e))) from e
    if qs:
        state.update(stage="match", questions=[q.to_dict() for q in qs], rounds=1)
        write_state(run, state)
        return run.name
    _finish_check(run)
    return run.name


def _map_name(tool: str, lang: str) -> str:
    return tool + ("_de" if lang == "de" else "")


def _matches_path(work: Path, map_name: str) -> Path:
    return work / "column_matches" / f"{map_name}.json"


def _finish_check(run: Path) -> None:
    """Part 2: read the export with the saved matches, build the names list and the clients, stage "checked"."""
    state = read_state(run)
    inputs = run / "inputs"
    tool, export_lang = state["tool"], state["export_lang"]
    export_path = Path(state["export"])
    reader_names: set[str] = set()
    reader_notes: list[str] = []
    if tool == "common":
        common = export_path
    else:
        map_name = state["map_name"]
        matches = state["matches"]
        waiting = _waiting_rules(state)  # before the read: a client's settings may name a column to read
        try:
            rows, rejects, reader_names, reader_notes = mapped.read(
                export_path, map_name, waiting=waiting,
                mapping=matching.effective(mapped.load_map(map_name), matches))  # never allow_rejects
        except ReaderStop as e:
            raise Stop(_reader_stop_words(export_path, tool, export_lang, str(e))) from e
        common = inputs / "tickets_common.csv"
        mapped.write(rows, common, reader_notes)
        state["matches_used"] = matching.describe(matches)
    uploaded_names, to_save, conflicts, said = _names_for_run(run, state)
    _, raw_rows = figures.load(common)
    names = sorted({n.lstrip("# ").strip() for n in (uploaded_names or set()) | set(reader_names)} - {""})
    if not names:
        raise Stop("The leak check needs names: upload a staff names list, or use an export that carries the "
                   "people's names. Without names it cannot check anything, so nothing was made.")
    names_file = inputs / "names_for_leak_check.txt"
    names_file.write_text("# names for the leak check (the list you gave plus the names found in the export)\n"
                          + "\n".join(names) + "\n", encoding="utf-8")

    month = state["month"]
    activity = batch._month_activity(raw_rows, month)
    remembered_dirs = _client_files_for_run(run, state, activity, to_save, conflicts, said)
    sla_found, _ = batch._sla_files(_folders_for_run(state["dirs"], remembered_dirs, "sla"))
    clients = [{"name": c, "count": n, "kind": "export"} for c, n in sorted(activity.items()) if n]
    clients += [{"name": c, "count": 0, "kind": "sla_only"} for c in sorted(sla_found) if c not in activity]
    idle = [c for c, n in sorted(activity.items()) if not n]
    state.update(stage="checked", sla_clients=sorted(sla_found), common=str(common), names_file=str(names_file),
                 rows_read=len(raw_rows), notes=reader_notes, clients=clients, idle=idle, names_count=len(names),
                 remembered_dirs=remembered_dirs, conflicts=conflicts)
    # only now, when nothing can stop the check any more, are new files remembered
    for kind, path, client in to_save:
        try:
            remember_mod.save(Path(state["store"]), kind, Path(path), client)
            said.append(f"Now remembered: the {_what(kind, client)}.")
        except (remember_mod.Broken, OSError) as e:
            said.append(f"Could not remember the {_what(kind, client)}: {e}")
    state["remember_said"] = said
    state.pop("questions", None)
    write_state(run, state)


def _waiting_rules(state: dict) -> dict[str, sla_settings.WaitingRule]:
    """{client: waiting-time rule} of this run's SLA settings: the uploaded files, else the remembered ones. A file
    that cannot be used gives no rule here; it stops, or shows as that client's problem, where it always did."""
    store = Path(state["store"])
    uploaded, bad = batch._sla_files(state["dirs"].get("sla"))
    found = {client: paths[0] for client, paths in uploaded.items() if len(paths) == 1}
    if not bad:  # an unreadable upload may be meant to replace a remembered file: never use the old one instead
        for x in remember_mod.entries(store):
            name = " ".join((x["client"] or "").split())
            if x["kind"] == "sla" and name not in uploaded:
                found[name] = remember_mod.path_of(store, "sla", x["client"])
    out: dict[str, sla_settings.WaitingRule] = {}
    for path in found.values():
        try:
            out.update(sla_settings.waiting_rules([path]))
        except (sla_settings.SettingsError, OSError):
            continue
    return out


def _what(kind: str, client: str | None) -> str:
    return remember_mod.LABELS[kind] + (f" for {client}" if client else "")


def _remembered(kind: str, client: str | None, store: Path) -> Path:
    """The remembered file, checked; a broken one stops in plain words."""
    path = remember_mod.path_of(store, kind, client)
    try:
        remember_mod.check(kind, path, client)
    except remember_mod.Broken as e:
        raise Stop(f"The remembered {_what(kind, client)} is broken, so nothing was made. Remove it under \"Files "
                   f"remembered on this computer\" below, or choose a new file, then check the files again.\n\n"
                   f"Details: {e}") from None
    return path


def _offer(state: dict, kind: str, new: Path, client: str | None, to_save: list, conflicts: list,
           said: list) -> None:
    """What happens to one uploaded file as far as remembering goes: save it, ask first, or leave the store alone."""
    store, tick = Path(state["store"]), state["remember"]
    try:
        remember_mod.check(kind, new, client)
    except remember_mod.Broken as e:
        if tick:
            said.append(f"Not remembered, because it cannot be used: the {_what(kind, client)} ({e}).")
        return
    if not remember_mod.has(store, kind, client):
        if tick:
            to_save.append((kind, str(new), client))
    elif not remember_mod.same(store, kind, new, client):
        if tick:
            conflicts.append({"kind": kind, "client": client, "path": str(new)})
        else:
            said.append(f"The new {_what(kind, client)} is used this time only; the remembered one is kept.")


def _names_for_run(run: Path, state: dict) -> tuple[set[str] | None, list, list, list]:
    """The staff names list of this run (uploaded, else remembered), and what to remember, ask and say about it."""
    store = Path(state["store"])
    to_save: list = []
    conflicts: list = []
    said: list[str] = []
    if state.get("names_upload"):
        new = Path(state["names_upload"])
        names = leakcheck.read_names(new)
        if not names and remember_mod.has(store, "names"):
            raise Stop("The staff names list you chose has no names in it. Choose another list, or leave that box "
                       "empty to use the remembered one.")
        _offer(state, "names", new, None, to_save, conflicts, said)
        return names, to_save, conflicts, said
    if not remember_mod.has(store, "names"):
        return None, to_save, conflicts, said
    brought = remember_mod.copy_into("names", _remembered("names", None, store), run / "inputs" / "remembered",
                                  "staff_names.txt")
    said.append("Used the remembered staff names list.")
    return leakcheck.read_names(brought), to_save, conflicts, said


def _client_files_for_run(run: Path, state: dict, activity: dict[str, int], to_save: list, conflicts: list,
                          said: list) -> dict[str, list[str]]:
    """For SLA settings and branding: look at the uploaded files, and bring the remembered ones of the other clients
    with tickets this month into the run. Returns {kind: [folders brought in]}."""
    store = Path(state["store"])
    remembered = remember_mod.entries(store)
    in_export = {" ".join(c.split()) for c in activity}
    wanted = {" ".join(c.split()) for c, n in activity.items() if n}
    out: dict[str, list[str]] = {"sla": [], "branding": []}
    for kind in out:
        kept = {x["client"] for x in remembered if x["kind"] == kind}
        found, bad = batch._sla_files(state["dirs"].get(kind), "settings" if kind == "sla" else "branding")
        if bad and kept:  # whose file it is cannot be told: a remembered one must not stand in for it quietly
            raise Stop(f"A {remember_mod.LABELS[kind]} you chose cannot be read, so nothing was made. Correct it, or "
                       f"leave it out to use the remembered one.\n\nDetails: {bad[0]}")
        for client, paths in found.items():
            if len(paths) == 1:
                _offer(state, kind, paths[0], client, to_save, conflicts, said)
            elif state["remember"]:
                said.append(f"Not remembered: more than one {_what(kind, client)} was chosen.")
        for client in sorted(wanted - set(found)):
            if not remember_mod.has(store, kind, client):
                continue
            key = remember_mod.client_key(client)
            to = run / "inputs" / "remembered" / f"{kind}_{key}"
            remember_mod.copy_into(kind, _remembered(kind, client, store), to,
                                   "branding.toml" if kind == "branding" else f"sla_{key}.toml")
            out[kind].append(str(to))
            said.append(f"Used the remembered {_what(kind, client)}.")
        for client in sorted(kept - set(found) - in_export):
            said.append(f"Not used, because the export does not have this client: the remembered "
                        f"{_what(kind, client)}.")
    return out


def _folders_for_run(dirs: dict, remembered_dirs: dict, kind: str):
    """What batch is given: the uploaded folder as before, or a list when remembered files were brought in."""
    extra = remembered_dirs.get(kind) or []
    return [f for f in [dirs.get(kind), *extra] if f] if extra else dirs.get(kind)


def _wrong_choice_words(path: Path, tool: str, lang: str) -> str:
    """When the columns fit another tool or column language and not the chosen one: today's hint, else ''."""
    try:
        mapped.read(path, _map_name(tool, lang))
        return ""
    except ReaderStop as e:
        detail = str(e)
    except Exception:  # noqa: BLE001 - only a hint
        return ""
    if "missing column" not in detail:
        return ""
    if any((t, ln) != (tool, lang) and _columns_fit(path, t, ln)
           for t, _ in TOOLS if t != "common" for ln, _ in COLUMN_LANGS):
        return _reader_stop_words(path, tool, lang, detail)
    return ""


def apply_answers(run: Path, form: dict) -> tuple[str, list[dict]]:
    """Call with _lock held, stage "match". Returns ("", []) when all is done and part 2 has run, or
    (message, answers_given) to show the same screen again; the next round replaces the questions in state.json."""
    state = read_state(run)
    qs = [matching.Question.from_dict(d) for d in state["questions"]]
    given = [{"code": (form.get(f"q{i}") or [""])[0], "text": (form.get(f"t{i}") or [""])[0].strip()}
             for i in range(len(qs))]
    missing = [q.title for q, g in zip(qs, given) if not g["code"]]
    if missing:
        return "Please answer every question. Not answered yet: " + " | ".join(missing), given
    matches = copy.deepcopy(state["matches"])
    try:
        for q, g in zip(qs, given):
            matching.answer(matches, q, g["code"], g["text"])
    except matching.CannotMatch as e:
        return str(e), given
    state["matches"] = matches
    export_path, base = Path(state["export"]), mapped.load_map(state["map_name"])
    try:
        if state["rounds"] >= MAX_ROUNDS:
            raise Stop("The questions keep coming back. Check that the file is the ticket export.")
        nxt = matching.questions(export_path, base, matches)
    except Exception:
        state["stage"] = "stopped"
        write_state(run, state)
        raise
    if nxt:
        state.update(questions=[q.to_dict() for q in nxt], rounds=state["rounds"] + 1)
        write_state(run, state)
        return "", []
    write_state(run, state)
    try:
        matching.save_matches(state["matches_path"], matches)
        _finish_check(run)
    except Exception:
        state = read_state(run)
        state["stage"] = "stopped"
        write_state(run, state)
        raise
    return "", []


COLUMN_LANGS = (("en", "English"), ("de", "German"))
REPORT_LANGS = (("en", "English"), ("de", "German"), ("es", "Spanish"))

# "What to do" in the page's own words; problems not listed keep the batch's advice (no command line in it)
PAGE_ADVICE = {
    "missing SLA settings": "Start again and add this client's SLA settings file (.toml) under \"SLA settings "
                            "files\", next to the other clients' files.",
    "SLA settings problem": "Fix the client's SLA settings file as the details say, then start again with it.",
    "leak hit": "Remove the name or contact detail shown (masked) from the file the details name, then start again. "
                "If it is a company or team word, not a person, start again and add it under \"Words that are not "
                "people\".",
    "notes problem": "Fix the client's notes file as the details say, then start again with it.",
    "branding problem": "Fix the client's branding file as the details say (or leave it out to use the default "
                        "look), then start again.",
    "client name problem": "Two clients give the same file name, or the name has no letters or digits: rename the "
                           "client in the export, or make the two clients in separate runs (untick one).",
    "PDF problem": "The Word copies were fine but the PDF failed a check; see the details. Nothing was kept for "
                   "this client: start again, or without PDF copies.",
    "PowerPoint problem": "The Word copies were fine but the PowerPoint copy failed a check; see the details. Nothing "
                          "was kept for this client: start again, or without PowerPoint copies.",
}
PAGE_DETAILS = {"no SLA folder given (--sla-dir)": "no SLA settings files were chosen",
                "no SLA settings file in the SLA folder names this client":
                    "none of the SLA settings files chosen is for this client"}


def _columns_fit(path: Path, tool: str, lang: str) -> bool:
    """True when the export has every column this map needs (it may still stop later for another reason)."""
    if not mapped.has_map(_map_name(tool, lang)):
        return False  # not every tool has a German map
    try:
        mapped.read(path, _map_name(tool, lang))
    except ReaderStop as e:
        return "missing column" not in str(e)
    except Exception:  # noqa: BLE001 - only a hint; a file that breaks the reader in another way does not fit
        return False
    return True


def _reader_stop_words(path: Path, tool: str, lang: str, detail: str) -> str:
    """The reader's reason in plain words first. When the columns are wrong, say which choice would fit, if one
    does: a hint for the person to act on, never a silent switch."""
    tools, langs = dict(TOOLS), dict(COLUMN_LANGS)
    chosen = f"{tools[tool]} with {langs[lang]} column names"
    head = f"The file could not be read as a {chosen}."
    if "do not fit the common format" in detail:  # the columns are fine; some tickets break a basic rule
        head = ("The columns were read, but some tickets break a basic rule (for example closed with no resolved "
                "time). Nothing is guessed and no ticket is left out quietly: correct these tickets in the ticket "
                "tool and export again. They are listed below.")
    if "missing column" in detail:
        fits = [(t, ln) for t, _ in TOOLS if t != "common" for ln, _ in COLUMN_LANGS
                if (t, ln) != (tool, lang) and _columns_fit(path, t, ln)]
        if fits:
            t, ln = fits[0]
            head += (f" Its columns fit {tools[t]} with {langs[ln]} column names: choose \"{tools[t]}\" and "
                     f"\"{langs[ln]}\" above and check the files again.")
        else:
            head += " Its columns do not fit any of the six tools. Check that it is the ticket export."
    return f"{head}\n\nDetails: {detail}"


# ---------------------------------------------------------------------------------------------------------------
# Screen 2 -> 3: make the reports

def make_reports(run: Path, picked: list[int], choices: dict[int, str] | None = None) -> None:
    """Call with _lock held. Checks the stage again, so a second submit never runs the reports twice."""
    state = read_state(run)
    if state["stage"] != "checked":
        raise Stop("Reports for this run were already made. Start again for a new run.")
    clients = state["clients"]
    chosen = [clients[i]["name"] for i in picked if 0 <= i < len(clients)]
    if not chosen:
        raise Stop("Tick at least one client.")
    conflicts = state.get("conflicts", [])
    choices = choices or {}
    if any(choices.get(i) not in ("replace", "once") for i in range(len(conflicts))):
        raise Stop("A file you chose differs from the remembered one. For each such file, choose what to remember.")
    lines: list[str] = []
    reports = run / "reports"
    d, extra = state["dirs"], state.get("remembered_dirs", {})
    rows, sheet = batch.run(state["common"], state["month"], state["names_file"], reports,
                            hours=state.get("hours"), sla_dir=_folders_for_run(d, extra, "sla"),
                            notes_dir=d.get("notes"), branding_dir=_folders_for_run(d, extra, "branding"),
                            pdf=state["pdf"], pptx=state.get("pptx", False), clients=chosen,
                            allow=state.get("allow", []),
                            commentary=state["commentary"], language=state["language"], log=lines.append,
                            model=state.get("local_model") or None, local_url=state.get("local_url") or None)
    zip_path = run / f"everything_{state['month']}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(reports.iterdir()):
            if p.is_file() and p.suffix.lower() in (".docx", ".pdf", ".pptx", ".xlsx"):
                z.write(p, p.name)
    # only now, with the reports made, is a remembered file replaced: a failed run asks again and changes nothing
    said = list(state.get("remember_said", []))
    for i, c in enumerate(conflicts):
        what = _what(c["kind"], c["client"])
        if choices[i] == "once":
            said.append(f"The new {what} was used this time only; the old one is still remembered.")
            continue
        try:
            remember_mod.save(Path(state["store"]), c["kind"], Path(c["path"]), c["client"])
            said.append(f"The new {what} is now remembered instead of the old one.")
        except (remember_mod.Broken, OSError) as e:
            said.append(f"The new {what} could NOT be remembered: {e}")
    state.update(stage="done", log=lines, sheet=sheet.name, zip=zip_path.name, remember_said=said, conflicts=[],
                 rows=[{"client": r.client, "status": r.status, "problem": r.problem, "advice": r.advice,
                        "details": r.details, "client_copy": r.client_copy, "internal_copy": r.internal_copy,
                        "warnings": r.warnings} for r in rows])
    write_state(run, state)


# ---------------------------------------------------------------------------------------------------------------
# Pages

# Look C: ink and violet, colours that belong to none of the five ticket tools.
CSS = """*{box-sizing:border-box}body{margin:0;background:#f4f3f8;color:#221f2e;font:15px/1.5 'Segoe UI',Arial,sans-serif}
a{color:#5a3db5}.bar{background:#2b2346;color:#fff;padding:14px 0}
.wrap{max-width:880px;margin:0 auto;padding:0 24px}.bar .wrap{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.mark{font:700 24px/1 'Segoe UI Semibold','Segoe UI',Arial,sans-serif;letter-spacing:-.3px}.mark span{color:#b9a6ff}
.tag{font-size:13px;opacity:.8}.lock{font-size:12.5px;padding:4px 10px;border-radius:99px;border:1px solid currentColor;opacity:.85;white-space:nowrap}
.steps{display:flex;gap:8px;margin:26px 0 8px;padding:0;list-style:none}
.steps li{flex:1;padding:9px 12px;border-radius:8px;background:#fff;border:1px solid #e0dde9;color:#605b70;font-size:13.5px}
.steps li b{display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;background:#e0dde9;color:#221f2e;margin-right:6px;font-size:12px}
.steps li.on{border-color:#6a4bc4;color:#221f2e;font-weight:600}.steps li.on b{background:#6a4bc4;color:#fff}
.steps li.done b{background:#2b2346;color:#fff}
h1{font:600 26px/1.25 'Segoe UI Semibold','Segoe UI',Arial,sans-serif;margin:18px 0 4px;color:#2b2346}
h2{font:600 17px/1.3 'Segoe UI Semibold','Segoe UI',Arial,sans-serif;color:#2b2346}
.lead{color:#605b70;margin:0 0 18px}
.card,fieldset{background:#fff;border:1px solid #e0dde9;border-radius:10px;padding:20px 22px;margin:14px 0}
.card h2{margin:0 0 12px;display:flex;align-items:center;gap:10px}
legend{float:left;width:100%;padding:0;margin:0 0 10px;font:600 16px/1.3 'Segoe UI Semibold','Segoe UI',Arial,sans-serif;color:#2b2346}
legend+*{clear:both}
.num{display:inline-grid;place-items:center;width:26px;height:26px;border-radius:50%;background:#6a4bc4;color:#fff;font:700 13px 'Segoe UI',Arial,sans-serif}
.row{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px 18px}.field{margin-top:14px}.row .field{margin-top:0}
.field>label,.lab{display:block;font-weight:600;font-size:13.5px;margin-bottom:5px}
.field>label select,.field>label input,.field>label textarea{margin-top:5px;font-weight:400}
label{display:block;margin:.35rem 0}.hint,.note{font-size:12.5px;color:#605b70;margin-top:4px}
select,input[type=month],input[type=text],textarea{border:1px solid #e0dde9;background:#fff;border-radius:7px;padding:8px 10px;font:14px 'Segoe UI',Arial,sans-serif;color:#221f2e;width:100%}
input[type=file]{font:13.5px 'Segoe UI',Arial,sans-serif;width:100%;border:1px solid #e0dde9;border-radius:7px;padding:6px;background:#fff}
input[type=file]::file-selector-button{border:1px solid #e0dde9;background:#efebfa;color:#2b2346;border-radius:6px;padding:5px 12px;margin-right:10px;font-weight:600;cursor:pointer}
.drop{display:block;border:2px dashed #cfc6ee;border-radius:10px;padding:18px;text-align:center;color:#605b70;background:#efebfa;margin:0}
.drop b{color:#6a4bc4}.drop input[type=file]{max-width:420px;margin:10px auto 0;display:block}
.choices{display:flex;gap:10px;flex-wrap:wrap}
.choices label{position:relative;margin:0;border:1px solid #e0dde9;border-radius:8px;padding:8px 12px;font-size:13.5px;background:#fff;cursor:pointer}
.choices label:has(input:checked){border-color:#6a4bc4;background:#efebfa;font-weight:600}
.choices input{accent-color:#6a4bc4;margin:0 6px 0 0}.choices input[type=radio]{position:absolute;opacity:0;width:1px;height:1px;margin:0}
.choices label:has(input[type=radio]:focus-visible),a:focus-visible,button:focus-visible,summary:focus-visible,select:focus-visible,input:focus-visible,textarea:focus-visible{outline:2px solid #6a4bc4;outline-offset:2px}
@media (forced-colors:active){.choices label:has(input:checked){border:2px solid Highlight;outline:1px solid Highlight}}
details.more{border:1px solid #e0dde9;border-radius:10px;background:#fff;padding:14px 22px;margin:14px 0;color:#605b70}
details.more summary{cursor:pointer}details.more summary b{color:#221f2e}details.more[open] summary{margin-bottom:6px}
details.more .field{color:#221f2e}
.go{display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin:22px 0 40px}
button,.btn{display:inline-block;background:#6a4bc4;color:#fff;border:0;border-radius:9px;padding:12px 26px;font:600 15px 'Segoe UI',Arial,sans-serif;text-decoration:none;cursor:pointer}
button:disabled{opacity:.7;cursor:wait}.btn.ghost{background:#fff;color:#2b2346;border:1px solid #e0dde9}
.small{font-size:13px;color:#605b70}.cnote{display:none}.card:has(input[value=cloud]:checked) .cnote{display:block}
.lbox{display:none}.card:has(input[value=local]:checked) .lbox{display:block}
.stop{background:#fbe1de;border:1px solid #e3a49c;color:#5e1a12;padding:.8rem 1rem;border-radius:10px;white-space:pre-wrap;margin:14px 0}
.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:6px 0 4px}
.tile{background:#fff;border:1px solid #e0dde9;border-radius:10px;padding:16px 18px;border-left:6px solid}
.tile .n{font:700 30px/1 'Segoe UI Semibold','Segoe UI',Arial,sans-serif}.tile .w{color:#605b70;font-size:13.5px;margin-top:4px}
.t-ok{border-left-color:#2e8b57}.t-look{border-left-color:#d49b00}.t-bad{border-left-color:#c0392b}
table{width:100%;border-collapse:separate;border-spacing:0;background:#fff;border:1px solid #e0dde9;border-radius:10px;overflow:hidden}
th{text-align:left;font-size:12.5px;text-transform:uppercase;letter-spacing:.4px;color:#605b70;background:#f4f3f8;padding:10px 14px}
td{padding:12px 14px;border-top:1px solid #e0dde9;vertical-align:top;font-size:14px}
.pill{display:inline-block;padding:3px 10px;border-radius:99px;font-size:12.5px;font-weight:600;white-space:nowrap}
.ready{background:#e1f3e8;color:#1f6b40}.warn{background:#fbf0cf;color:#7a5800}.problem{background:#fbe1de;color:#9b2a1f}
.skipped{background:#ececec;color:#555}span.warn{display:inline;padding:2px 8px;border-radius:6px;font-size:13px}
.files a{display:inline-block;margin:0 6px 4px 0;padding:3px 9px;border:1px solid #e0dde9;border-radius:6px;color:#2b2346;text-decoration:none;font-size:12.5px;background:#fff;white-space:nowrap}
.dl{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}.clients label{padding:8px 0;border-top:1px solid #f0eef5;margin:0}
.clients legend+label{border-top:0}.clients input{accent-color:#6a4bc4;margin-right:8px}
/* control edges at 3:1 or more (AGY review); card edges stay soft */
select,input[type=month],input[type=text],textarea,input[type=file],input[type=file]::file-selector-button,.choices label,.btn.ghost,.files a{border-color:#857f99}
.twrap{overflow-x:auto}td{overflow-wrap:break-word}.small,.note,.hint{overflow-wrap:anywhere}
.acts{display:flex;gap:8px}.acts button{padding:8px 16px}
.prio{min-width:680px}.prio th,.prio td{padding:8px;text-transform:none;letter-spacing:0}.prio td{vertical-align:middle}.prio select{min-width:164px}.prio input{min-width:60px}
.ok{background:#e1f3e8;border:1px solid #a9d8bd;color:#1f6b40;padding:.8rem 1rem;border-radius:10px;margin:14px 0}
@media (max-width:640px){.row,.tiles{grid-template-columns:1fr}}"""

STEPS = ("Your files", "Clients", "Reports ready")


def page(title: str, body: str, step: int | None = None, heading: str = "", lead: str = "",
         away: bool = False) -> bytes:
    """One screen: the DeskScribe bar, the step bar (when step is given), a heading, a lead line and the body.
    `lead` is HTML the caller has already escaped. `away`: figures leave this computer (Claude, or a local model
    elsewhere), so the "Stays on this computer" badge is not shown."""
    e = html.escape
    steps = ""
    if step is not None:
        steps = '<ol class="steps">' + "".join(
            f'<li class="{"on" if i == step else "done" if i < step else ""}"><b>{"&#10003;" if i < step else i + 1}'
            f'</b>{n}</li>' for i, n in enumerate(STEPS)) + "</ol>"
    lead_html = f'<p class="lead">{lead}</p>' if lead else ""
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8><title>{e(title)}</title>"
            f"<style>{CSS}</style></head><body>"
            '<div class="bar"><div class="wrap"><div><div class="mark">Desk<span>Scribe</span></div>'
            '<div class="tag">Monthly service reports, made on this computer</div></div>'
            f'<div class="lock"{" hidden" if away else ""}>&#128274; Stays on this computer</div></div></div>'
            f'<div class="wrap">{steps}<h1>{e(heading or title)}</h1>{lead_html}'
            f"{body}</div></body></html>").encode("utf-8")


def stop_box(message: str) -> str:
    return f'<div class="stop"><b>Stopped:</b> {html.escape(message)}</div>'


def _options(pairs, chosen: str) -> str:
    return "".join(f'<option value="{html.escape(v)}"{" selected" if v == chosen else ""}>{html.escape(n)}</option>'
                   for v, n in pairs)


def kept_choices(fields) -> dict:
    """The screen-1 choices to show again after a stop (files cannot be kept: browsers never refill them)."""
    k = {"tool": _text(fields, "tool"), "export_lang": _text(fields, "export_lang", "en"),
         "month": _text(fields, "month"), "language": _text(fields, "language", "en"),
         "commentary": _text(fields, "commentary", "rules"), "pdf": _text(fields, "pdf") == "1",
         "pptx": _text(fields, "pptx") == "1", "allow": _text(fields, "allow"), "ask_again": _text(fields, "ask_again") == "1",
         "local_url": _text(fields, "local_url"), "local_model": _text(fields, "local_model"),
         "remember": _text(fields, "remember") == "1"}
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", k["month"]):
        k["month"] = ""
    return k


def keep_from_state(state: dict) -> dict:
    return {"tool": state["tool"], "export_lang": state["export_lang"], "month": state["month"],
            "language": state["language"], "commentary": state["commentary"], "pdf": state["pdf"],
            "pptx": state.get("pptx", False),
            "allow": "\n".join(state.get("allow", [])), "ask_again": state.get("ask_again", False),
            "local_url": state.get("local_url", ""), "local_model": state.get("local_model", ""),
            "remember": state.get("remember", True)}


COMMENTARY_SHORT = {"rules": "Fixed rules (no AI)", "none": "Leave empty", "cloud": "Claude (cloud)",
                    "local": "Model on this laptop"}


def _model_away(choices: dict) -> bool:
    """True when the local model is chosen and its address is not this computer (screen-1 choices or run state)."""
    url = choices.get("local_url", "")
    if choices.get("commentary") != "local" or not url:
        return False
    try:
        return not commentary_mod._is_this_computer(url)
    except ValueError:  # an address that cannot be read: do not claim it is this computer
        return True


def _sends_out(choices: dict) -> bool:
    """True when this choice sends figures off this computer: Claude (cloud), or a local model that is elsewhere."""
    return choices.get("commentary") == "cloud" or _model_away(choices)


# Screen 1 only (the form's oninput): the badge and the choice's name follow what is picked and typed, as
# _sends_out and _model_away do
AWAY_JS = (r"var u=this.local_url.value.trim(),m=u.match(/^https?:\/\/(\[[^\]]*\]|[^\/:]*)/i),"
           r"h=m?m[1].toLowerCase().replace(/^\[|\]$/g,'').replace(/\.+$/,''):'',"
           r"away=this.commentary.value==='local'&&u!==''&&!(h==='127.0.0.1'||h==='localhost'||h==='::1'||"
           r"h.endsWith('.localhost'));document.querySelector('.lock').hidden=away||this.commentary.value==='cloud';"
           r"document.getElementById('local-name').textContent=away?'Model on another computer':'Model on this laptop'")


def _remembered_parts(token: str, store: Path, work: Path, opened: bool) -> tuple[str, str]:
    """For screen 1: a line saying what is remembered, and the list with its Remove buttons."""
    e = html.escape
    try:
        found = remember_mod.entries(store)
    except OSError as err:
        return f'<p class="note"><b>The remembered files cannot be listed:</b> {e(str(err))}</p>', ""
    if not found:
        return "", ""
    for_whom = {kind: ", ".join(x["client"] for x in found if x["kind"] == kind) for kind in ("sla", "branding")}
    words = [f"SLA settings for {for_whom['sla']}" if for_whom["sla"] else "",
             f"branding for {for_whom['branding']}" if for_whom["branding"] else "",
             "the staff names list" if any(x["kind"] == "names" for x in found) else ""]
    line = (f'<p class="note"><b>Remembered from before:</b> {e("; ".join(w for w in words if w))}. '
            "Choose no file for these to use them again.</p>")
    trs = ""
    for x in found:
        label = remember_mod.LABELS[x["kind"]]
        who = x["client"] or "All clients"
        if x["kind"] == "names":
            try:  # how many, never which: the page does not show the names
                who += f" ({len(leakcheck.read_names(remember_mod.path_of(store, 'names')))} names)"
            except (OSError, UnicodeDecodeError):
                who += " (cannot be read)"
        what = _what(x["kind"], x["client"])
        edit = "" if x["kind"] == "names" else (
            f'<form method=post action="/edit"><input type=hidden name=token value="{e(token)}">'
            f'<input type=hidden name=kind value="{x["kind"]}"><input type=hidden name=key value="{e(x["key"])}">'
            f'<button class="btn ghost" type=submit aria-label="{e(f"Edit the {what}")}">Edit</button></form>')
        trs += (f'<tr><td>{e(label[:1].upper() + label[1:])}</td><td>{e(who)}</td><td>{x["saved"]}</td><td>'
                f'<div class="acts">{edit}'
                f'<form method=post action="/forget" onsubmit="return confirm({e(json.dumps(f"Remove the remembered {what}?"))})">'
                f'<input type=hidden name=token value="{e(token)}"><input type=hidden name=kind value="{x["kind"]}">'
                f'<input type=hidden name=key value="{e(x["key"])}">'
                f'<button class="btn ghost" type=submit aria-label="{e(f"Remove the {what}")}">Remove</button>'
                '</form></div></td></tr>')
    listing = (f'<details class="more"{" open" if opened else ""}><summary><b>Files remembered on this computer</b> '
               f'&nbsp;&middot;&nbsp; see, edit or remove them</summary><div class="twrap"><table><tr><th>What</th>'
               f'<th>For</th><th>Saved</th><th></th></tr>{trs}</table></div>'
               f'<p class="note">Kept in: {e(str(store.resolve()))}<br>To replace one, choose the new file above: the '
               'next screen asks before the old one is replaced. Removing one here does not remove the copies in '
               f'earlier run folders, in: {e(str(work.resolve()))}</p></details>')
    return line, listing


def screen1(token: str, message: str = "", keep: dict | None = None, store: Path | None = None,
            work: Path = DEFAULT_WORK, show_remembered: bool = False, saved: str = "") -> bytes:
    e = html.escape
    store = store or remember_mod.default_folder()
    line, listing = _remembered_parts(token, store, work, show_remembered or "remembered" in message)
    k = keep or {}
    tools = _options(TOOLS, k.get("tool", ""))
    com_now = k.get("commentary") or "rules"
    away = _model_away(k)
    short = {v: e(COMMENTARY_SHORT.get(v, n)) for v, n in COMMENTARY}
    short["local"] = f'<span id="local-name">{"Model on another computer" if away else short["local"]}</span>'
    coms = "".join(f'<label title="{e(n)}"><input type=radio name=commentary value="{v}"'
                   f'{" checked" if v == com_now else ""}>{short[v]}</label>' for v, n in COMMENTARY)
    lang_now = k.get("language", "en")
    langs = "".join(f'<label><input type=radio name=language value="{v}"{" checked" if v == lang_now else ""}>'
                    f'{e(n)}</label>' for v, n in REPORT_LANGS)
    month = k.get("month") or datetime.now().strftime("%Y-%m")
    again = ('<p class="note"><b>Your choices are kept below, but the browser cannot keep files: please choose the '
             'files again.</b></p>') if message else ""
    more_open = " open" if (k.get("allow") or k.get("ask_again")) else ""
    done = f'<div class="ok" role="status">{e(saved)}</div>' if saved else ""
    body = f"""{done}{stop_box(message) if message else ""}{again}
<form method=post action="/check" enctype="multipart/form-data" oninput="{AWAY_JS}" onsubmit="var b=this.querySelector('button');b.disabled=true;b.textContent='Checking...';">
<input type=hidden name=token value="{e(token)}">
<div class="card"><h2><span class="num">1</span>The ticket export</h2>
<label class="drop"><b>Choose the export file</b> (required)<br><span class="small">The CSV or Excel (.xlsx) export from your ticket tool. You can also drag it onto the box below.</span>
<input type=file name=export required></label>
<div class="row" style="margin-top:16px">
<div class="field"><label>Ticket tool <select name=tool>{tools}</select></label></div>
<div class="field"><label>Month <input type=month name=month value="{month}" required></label></div>
<div class="field"><label>Column names in the export <select name=export_lang>{_options(COLUMN_LANGS, k.get("export_lang", "en"))}</select></label>
<div class="hint">Look at the first line: "Priority" is English, "Priorität" is German. This is not the report language.</div></div></div></div>
<div class="card"><h2><span class="num">2</span>Settings for each client</h2>
<div class="row">
<div class="field"><label>SLA settings files (.toml) <input type=file name=sla multiple accept=".toml"></label>
<div class="hint">One per client. A client without one is not built. Several files are fine. No file yet? Make one at the bottom of this page.</div></div>
<div class="field"><label>Service manager's notes (.txt, optional) <input type=file name=notes multiple accept=".txt"></label>
<div class="hint">Major incidents, actions and risks for the month.</div></div></div>
<div class="field"><div class="choices"><label><input type=checkbox name=remember value=1{" checked" if k.get("remember", True) else ""}>Remember the SLA settings, branding and staff names files for next month</label></div>
<div class="hint">Kept only on this computer, in {e(str(store.resolve()))}. The staff names list is personal data. A different file never replaces a remembered one without asking you.</div></div>{line}</div>
<div class="card"><h2><span class="num">3</span>The reports</h2>
<div class="field" style="margin-top:0" role="radiogroup" aria-labelledby="lab-lang"><span class="lab" id="lab-lang">Report language</span><div class="choices">{langs}</div></div>
<div class="field" role="radiogroup" aria-labelledby="lab-com"><span class="lab" id="lab-com">Who writes the commentary</span><div class="choices">{coms}</div>
<div class="hint cnote">{e(CLOUD_NOTE)}</div>
<div class="lbox"><div class="row" style="margin-top:14px">
<div class="field"><label>Local model's address <input type=text name=local_url value="{e(k.get("local_url", ""))}" placeholder="{e(commentary_mod.DEFAULT_LOCAL_URL)}"></label></div>
<div class="field"><label>Local model's name <input type=text name=local_model value="{e(k.get("local_model", ""))}" placeholder="{e(commentary_mod.DEFAULT_LOCAL_MODEL)}"></label></div></div>
<div class="hint">Leave a box empty to use what it shows in grey. An address that is not this computer (127.0.0.1 or localhost) means the figures table is sent to that computer; the next screen says so before anything is sent.</div></div></div>
<div class="field"><div class="choices"><label><input type=checkbox name=pdf value=1{" checked" if k.get("pdf") else ""}>Also make PDF copies (needs LibreOffice)</label><label><input type=checkbox name=pptx value=1{" checked" if k.get("pptx") else ""}>Also make PowerPoint copies</label></div></div></div>
<details class="more"{more_open}><summary><b>More options</b> &nbsp;&middot;&nbsp; staff names list, words that are not people, branding, hours file, ask the column questions again</summary>
<div class="field"><label>Staff names list for the leak check (.txt, one name per line) <input type=file name=names_file></label>
<div class="hint">The names found in the export are always added. If there are no names at all, nothing is made. With "Remember ... for next month" ticked above, this list is stored on this computer in {e(str(store.resolve()))}.</div></div>
<div class="field"><label>Words that are not people (one per line) <textarea name=allow rows=2>{e(k.get("allow", ""))}</textarea></label>
<div class="hint">Only if the leak check stopped on a company or team word that is also on the names list (for example a
team called "Berger"). Each word you add here is not treated as a name.</div></div>
<div class="row" style="margin-top:14px">
<div class="field"><label>Branding files (.toml) and their logo pictures <input type=file name=branding multiple></label></div>
<div class="field"><label>Hours file (common hours CSV) <input type=file name=hours></label></div></div>
<div class="field"><div class="choices"><label><input type=checkbox name=ask_again value=1{" checked" if k.get("ask_again") else ""}>Ask the column questions again (ignore my saved answers for this tool)</label></div></div>
</details>
<div class="go"><button type=submit>Check the files &rarr;</button><span class="small">Takes a few seconds. Nothing is made yet.</span></div>
</form>{_new_settings(token)}{listing}"""
    return page("DeskScribe: your files", body, step=0, heading="Your files", away=_sends_out(k),
                lead="Drop in this month's ticket export. Everything stays on this computer unless you choose Claude below "
                     "or give the local model an address on another computer.")


# ---------------------------------------------------------------------------------------------------------------
# SLA settings and branding forms

KIND_TITLES = {"sla": "SLA settings", "branding": "Branding"}
CLOCK_WORDS = (("business", "Business hours"), ("24x7", "Around the clock"))
UNIT_WORDS = (("seconds", "Seconds (a whole number)"), ("minutes", "Minutes (for example 90 or 90.5)"),
              ("hours", "Hours (for example 1.5)"), ("h:mm", "Hours:minutes (for example 30:15)"),
              ("h:mm:ss", "Hours:minutes:seconds"))
BASIS_WORDS = (("calendar", "All hours, nights and weekends too"), ("business", "Business hours only"))
TEMPLATE_WORDS = (("standard", "Standard"), ("compact", "Compact (narrow margins, small text)"))


def _new_settings(token: str, name: str = "", opened: bool = False) -> str:
    e = html.escape
    buttons = "".join(f'<button class="btn ghost" type=submit name=kind value="{k}">{KIND_TITLES[k]}</button>'
                      for k in settings_edit.KINDS)
    return (f'<details class="more"{" open" if opened else ""}><summary><b>SLA settings and branding for a client</b> '
            '&nbsp;&middot;&nbsp; make or edit them here, without writing a file</summary>'
            f'<form method=post action="/edit"><input type=hidden name=token value="{e(token)}">'
            '<div class="field"><label>Client&#x27;s name <input type=text name=client required maxlength=200 '
            f'value="{e(name)}"></label><div class="hint">Exactly as it is in the ticket export. What is already '
            'remembered for this client is opened for editing.</div></div><div class="go" style="margin:14px 0 4px">'
            f'{buttons}</div></form></details>')


def _box(name: str, v: dict, label: str, extra: str = "") -> str:
    return (f'<div class="field"><label>{label} <input type=text name={name} value="{html.escape(v[name])}"{extra}>'
            '</label></div>')


def _cell(name: str, v: dict, label: str) -> str:
    return f'<td><input type=text name={name} value="{html.escape(v[name])}" aria-label="{label}"></td>'


def _sla_form(v: dict) -> str:
    e = html.escape
    days = "".join(f'<label><input type=checkbox name=days value={d}{" checked" if d in v["days"] else ""}>{d}</label>'
                   for d in sla_settings.DAY_NAMES)
    rows = ""
    for p in sla_settings.PRIORITIES:
        clocks = CLOCK_WORDS if v[f"{p}_clock"] in sla_settings.CLOCKS else (("", "(choose)"),) + CLOCK_WORDS
        rows += (f'<tr><td><b>{p}</b></td>{_cell(f"{p}_respond", v, f"{p}: answer within, hours")}'
                 f'{_cell(f"{p}_resolve", v, f"{p}: resolve within, hours")}'
                 f'<td><select name={p}_clock aria-label="{p}: clock">{_options(clocks, v[f"{p}_clock"])}</select></td>'
                 f'{_cell(f"{p}_response_target", v, f"{p}: target answered in time, percent")}'
                 f'{_cell(f"{p}_resolution_target", v, f"{p}: target resolved in time, percent")}</tr>')
    def chosen(name: str, pairs) -> str:
        if v[name] not in dict(pairs):
            pairs = (("", "(choose)"),) + pairs
        return _options(pairs, v[name])

    waiting = f"""<div class="card"><h2><span class="num">5</span>Waiting time</h2>
<p class="note" style="margin-top:0">Off unless ticked. Only if the ticket export has, for each ticket, the total time it waited for the customer or was on hold.</p>
<div class="choices"><label><input type=checkbox name=waiting_take_off value=1{" checked" if v["waiting_take_off"] else ""}>Take waiting time off resolution times</label></div>
{_box("waiting_column", v, "Column name, exactly as in the first line of the export")}
<div class="row" style="margin-top:14px">
<div class="field"><label>How the column is written <select name=waiting_unit>{chosen("waiting_unit", UNIT_WORDS)}</select></label></div>
<div class="field"><label>What the column counts <select name=waiting_measured_in>{chosen("waiting_measured_in", BASIS_WORDS)}</select></label></div></div>
<p class="note">Never taken off response times. The ticket tool's own met or not met results are used as they are. A total in all hours is taken off around-the-clock priorities only. A total in business hours is taken off business-hours priorities only: choose it only if the ticket tool counts the same hours and holidays as above.</p></div>"""
    return f"""<div class="card"><h2><span class="num">1</span>Business hours</h2>
<div class="field" style="margin-top:0" role="group" aria-labelledby="lab-days"><span class="lab" id="lab-days">Working days</span><div class="choices">{days}</div></div>
<div class="row" style="margin-top:14px">{_box("start", v, "Day starts (for example 08:00)")}{_box("end", v, "Day ends (for example 18:00)")}</div></div>
<div class="card"><h2><span class="num">2</span>Times and targets for each priority</h2>
<div class="twrap"><table class="prio"><tr><th>Priority</th><th>Answer within (hours)</th><th>Resolve within (hours)</th><th>Clock</th><th>Target: answered in time (%)</th><th>Target: resolved in time (%)</th></tr>{rows}</table></div>
<p class="note">Hours: 0.25 is 15 minutes. An empty target box means that target is not checked.</p></div>
<div class="card"><h2><span class="num">3</span>Overall targets</h2>
<div class="row">{_box("overall_response", v, "Answered in time (%)")}{_box("overall_resolution", v, "Resolved in time (%)")}</div>
<p class="note">Used for the summary and the trend chart. An empty box means not checked.</p></div>
<div class="card"><h2><span class="num">4</span>Public holidays</h2>
<div class="field" style="margin-top:0"><label>One line for each year <textarea name=holidays rows=4 placeholder="2026: 2026-01-01, 2026-12-25">{e(v["holidays"])}</textarea></label>
<div class="hint">Dates as year-month-day. Business-hours clocks stop on these days. Every year you report on needs its line, or the report stops: for a year with no holidays, write the year and a colon.</div></div></div>
{waiting}"""


def _branding_form(v: dict, old: dict) -> str:
    e = html.escape
    templates = TEMPLATE_WORDS
    if v["template"] not in branding_mod.TEMPLATES:
        templates = (("", "(choose)"),) + templates
    logos = ""
    for key, label in settings_edit.LOGOS:
        now = ""
        if key in old:
            checked = " checked" if v.get(f"remove_{key}") else ""
            now = (f'<div class="hint">Kept now: {e(str(old[key]))}. Choose nothing to keep it.</div>'
                   f'<label><input type=checkbox name=remove_{key} value=1{checked}> Remove it</label>')
        logos += (f'<div class="field"><label>{e(label)} (PNG or JPEG, at most 2 MB) <input type=file name={key} '
                  f'accept=".png,.jpg,.jpeg"></label>{now}</div>')
    return f"""<div class="card"><h2><span class="num">1</span>Names</h2><div class="row">
{_box("display_name", v, "Short name for the client (optional)")}
{_box("provider_name", v, "Your company, the service provider (optional)")}</div>
<p class="note">The client's name is used when the short name is empty.</p></div>
<div class="card"><h2><span class="num">2</span>Colours and layout</h2><div class="row">
{_box("main_colour", v, "Main colour (optional)", ' placeholder="#1F4E79"')}
{_box("second_colour", v, "Second colour (optional)", ' placeholder="#C55A11"')}
<div class="field"><label>Layout <select name=template>{_options(templates, v["template"])}</select></label></div></div>
<p class="note">Colours are written as # and six characters. Very light colours are refused: they cannot be read on white.</p></div>
<div class="card"><h2><span class="num">3</span>Logos</h2><div class="row">{logos}</div></div>"""


def screen_edit(token: str, store: Path, kind: str, client: str, values: dict, old: dict | None,
                message: str = "",
                typed: bool = False) -> bytes:
    e = html.escape
    exists = old is not None
    form = _sla_form(values) if kind == "sla" else _branding_form(values, old or {})
    if exists:
        note = ("You are changing what is remembered for this client. Nothing changes until you press the button. "
                "Saving rewrites the file: of the lines you wrote into it by hand starting with #, only those at its "
                "top are kept.")
    elif kind == "sla":
        note = "Nothing is remembered yet. The numbers filled in are examples: change them to match the contract."
    else:
        note = "Nothing is remembered yet. Every box is optional."
    again = ('<p class="note"><b>What you typed is kept below, but the browser cannot keep files: if you chose a logo, '
             'choose it again.</b></p>') if typed and kind == "branding" else ""
    button = "Save and replace the remembered one" if exists else "Save and remember"
    body = f"""{stop_box(message) if message else ""}{again}<p class="note">{note}</p>
<form method=post action="/save-settings" enctype="multipart/form-data">
<input type=hidden name=token value="{e(token)}"><input type=hidden name=kind value="{kind}">
<input type=hidden name=client value="{e(client)}">
<input type=hidden name=basis value="{settings_edit.fingerprint(store, kind, client)}">
{form}
<div class="go"><button type=submit>{button}</button><a class="btn ghost" href="/?remembered">Cancel</a>
<span class="small">Kept only on this computer, in {e(str(store.resolve()))}</span></div></form>"""
    title = f"{KIND_TITLES[kind]} for {client}"
    return page(f"DeskScribe: {title}", body, heading=title)


def _typed_values(kind: str, fields) -> dict:
    """The settings form as it was sent, to save or to show again."""
    if kind == "sla":
        v = {n: _text(fields, n) for n in settings_edit.new_sla_values() if n != "days"}
        v["days"] = [d.decode("utf-8", "replace") for _, d in fields.get("days", [])]
        return v
    v = {n: _text(fields, n) for n in settings_edit.TEXTS + ("template",)}
    v.update({f"remove_{key}": _text(fields, f"remove_{key}") for key, _ in settings_edit.LOGOS})
    return v


def _remote_model_host(state: dict) -> str | None:
    """The other computer this run's local model address points to, if it does (the commentary's own test)."""
    if state["commentary"] != "local":
        return None
    return commentary_mod.remote_host(state.get("local_url") or commentary_mod.DEFAULT_LOCAL_URL)


def screen2(token: str, run: Path, state: dict, message: str = "") -> bytes:
    e = html.escape
    notes = "".join(f"<li>{e(n)}</li>" for n in state["notes"]) or "<li>none</li>"
    boxes = ""
    for i, c in enumerate(state["clients"]):
        what = (f'{c["count"]} ticket(s) opened or resolved in {e(state["month"])}' if c["kind"] == "export"
                else "only named in an SLA settings file, not in the export: it will show as a problem")
        warn = ""
        if c["kind"] == "export" and c["name"] not in state.get("sla_clients", [c["name"]]):
            warn = (' <span class="warn">No SLA settings file chosen for this client: it will not be built. '
                    'Start again and add it, or untick it.</span>')
        boxes += (f'<label><input type=checkbox name=client value="{i}" checked> <b>{e(c["name"])}</b> '
                  f'<span class="note">({what})</span>{warn}</label>')
    saved = ""
    if state.get("matches_used"):
        saved = (f'<details class="more"><summary><b>Your saved column matches</b></summary><ul>'
                 + "".join(f"<li>{e(x)}</li>" for x in state["matches_used"])
                 + f'</ul><p class="note">Saved in: {e(state.get("matches_path", ""))}</p></details>')
    idle = (f'<p class="note">In the export but with nothing in {e(state["month"])} (not included): '
            f'{e(", ".join(state["idle"]))}</p>') if state["idle"] else ""
    asks = ""
    for i, c in enumerate(state.get("conflicts", [])):
        what = _what(c["kind"], c["client"])
        asks += (f'<fieldset><legend>A different {e(what)} is already remembered</legend>'
                 '<div class="note">These reports use the new file you chose. What should be remembered for next '
                 'month?</div>'
                 f'<label><input type=radio name=keep{i} value=once required> Keep the old one (use the new one this '
                 'time only)</label>'
                 f'<label><input type=radio name=keep{i} value=replace> Replace the old one with the new one</label>'
                 '</fieldset>')
    kept = _remember_card(state)
    host = _remote_model_host(state)
    away = (f'<div class="card"><span class="warn"><b>The local model&#x27;s address is not this computer.</b> When '
            f'you press Make reports, data is sent to {e(host)}: the figures table only.</span>'
            f'<p class="note">That is the figures with their labels, and the ticket type, channel and priority names. '
            f'Hours and absence are not sent. If you did not mean this, start again.</p></div>') if host else ""
    body = f"""{stop_box(message) if message else ""}{away}
<form method=post action="/make/{e(run.name)}" onsubmit="var b=this.querySelector('button');b.disabled=true;b.textContent='Making reports... (about 15 seconds per client)';">
<input type=hidden name=token value="{e(token)}">
<fieldset class="clients"><legend>Clients</legend>{boxes or "<p>No client has tickets in this month.</p>"}</fieldset>{idle}{asks}{kept}
<div class="card"><h2>What the reader reported</h2><ul>{notes}</ul></div>{saved}
<div class="go"><button type=submit>Make reports &rarr;</button><a class="btn ghost" href="/">Start again</a></div></form>"""
    lead = (f'Read <b>{state["rows_read"]}</b> ticket row(s). {state["names_count"]} name(s) go into the leak check. '
            "Untick any client you do not want a report for.")
    return page("DeskScribe: clients", body, step=1, heading="Clients", lead=lead, away=_sends_out(state))


def _remember_card(state: dict) -> str:
    said = state.get("remember_said", [])
    if not said:
        return ""
    return ('<div class="card"><h2>Remembered files</h2><ul>' + "".join(f"<li>{html.escape(x)}</li>" for x in said)
            + '</ul><p class="note">Remembered files, the staff names list too, are kept only on this computer, in '
              f'{html.escape(str(Path(state["store"]).resolve()))}</p></div>')


def screen_match(token: str, run: Path, state: dict, message: str = "", given: list[dict] | None = None) -> bytes:
    e = html.escape
    tool = dict(TOOLS).get(state["tool"], state["tool"])
    given = given or []
    boxes = ""
    for i, d in enumerate(state["questions"]):
        q = matching.Question.from_dict(d)
        g = given[i] if i < len(given) else {"code": "", "text": ""}
        opts = ""
        if len(q.options) > 8:  # a long list of columns: one drop-down, nothing chosen until the person chooses
            def _opt(code, words):
                return f'<option value="{e(code)}"{" selected" if g["code"] == code else ""}>{e(words)}</option>'
            cols = "".join(_opt(c, w) for c, w in q.options if c.startswith("col:"))
            other = "".join(_opt(c, w) for c, w in q.options if not c.startswith("col:"))
            inner = (f'<optgroup label="Columns in the export">{cols}</optgroup>'
                     + (f'<optgroup label="Or">{other}</optgroup>' if other else "")) if cols else other
            opts += (f'<label><select name=q{i} aria-label="{e(q.title)}"><option value="">(choose)</option>'
                     f'{inner}</select></label>')

            if q.needs_text:
                opts += (f'<label>&nbsp;&nbsp;If the whole file is for one client, type its name: '
                         f'<input type=text name=t{i} value="{e(g["text"])}"></label>')
        else:
            for code, words in q.options:
                opts += (f'<label><input type=radio name=q{i} value="{e(code)}"'
                         f'{" checked" if g["code"] == code else ""}> {e(words)}</label>')
                if code in q.needs_text:
                    opts += f'<label>&nbsp;&nbsp;Type it: <input type=text name=t{i} value="{e(g["text"])}"></label>'
        boxes += (f'<fieldset><legend>{e(q.title)}</legend>'
                  + (f'<div class="note">{e(q.detail)}</div>' if q.detail else "") + f'{opts}</fieldset>')
    body = f"""{stop_box(message) if message else ""}
<form method=post action="/match/{e(run.name)}">
<input type=hidden name=token value="{e(token)}">{boxes}
<div class="go"><button type=submit>Save my answers and continue &rarr;</button><a class="btn ghost" href="/">Start again</a></div></form>"""
    lead = (f"The export does not fully fit the {e(tool)} map. Answer these and the answers are saved for next "
            "month. Nothing is guessed.")
    return page("DeskScribe: match your columns", body, step=0, heading="Match your columns", lead=lead,
                away=_sends_out(state))


def _file_label(name: str) -> str:
    kind = "Internal copy" if "_internal." in name else "Client copy" if "_client." in name else ""
    if not kind:
        return name
    words = {".pdf": "PDF", ".pptx": "PowerPoint"}.get(Path(name).suffix.lower(), "Word")
    return f"{kind} ({words})"


def _links(run_id: str, names: list[str]) -> str:
    return "".join(f'<a href="/download/{run_id}/{quote(n)}" title="{html.escape(n)}">{html.escape(_file_label(n))}</a>'
                   for n in names)


def _month_words(month: str) -> str:
    """2026-10 -> October 2026 (the page is in English)."""
    try:
        return datetime.strptime(month, "%Y-%m").strftime("%B %Y")
    except ValueError:
        return month


def screen3(run: Path, state: dict) -> bytes:
    e = html.escape
    rows = state["rows"]
    plain = sum(1 for r in rows if r["status"] == batch.READY)
    look = sum(1 for r in rows if r["status"] == batch.WARN)
    ready = plain + look
    problems = sum(1 for r in rows if r["status"] == batch.PROBLEM)
    cls = {batch.READY: "ready", batch.WARN: "warn", batch.PROBLEM: "problem", batch.SKIPPED: "skipped"}
    trs = ""
    for r in rows:
        files = []
        for key in ("client_copy", "internal_copy"):
            if r[key]:
                docx, *others = r[key].split(" + ")
                files.append(docx)
                files += [docx[:-5] + {"PDF": ".pdf", "PowerPoint": ".pptx"}[o] for o in others]
        what = PAGE_ADVICE.get(r["problem"], r["advice"] or "")
        warn = "; ".join(r["warnings"])
        details = PAGE_DETAILS.get(r["details"], r["details"])
        problem = r["problem"][:1].upper() + r["problem"][1:] if r["problem"] else ""
        remarks = ": ".join(x for x in (f"<b>{e(problem)}</b>" if problem else "", e(details) if details else "") if x)
        if what:
            remarks += f"<br><b>What to do:</b> {e(what)}"
        if warn:
            remarks += f"<br><i>{e(warn)}</i>"
        trs += (f'<tr><td><b>{e(r["client"])}</b></td><td><span class="pill {cls.get(r["status"], "")}">'
                f'{e(r["status"])}</span></td><td>{remarks}</td><td class="files">{_links(run.name, files)}</td></tr>')
    if state["commentary"] == "cloud":
        sent = ("Because you chose Claude (cloud), only the figures tables went to Claude, one call per client: "
                + e(commentary_mod.SENT_CLOUD) + ". Nothing else was sent.")
    elif _remote_model_host(state):
        sent = ("Because the local model's address is not this computer, data was sent to "
                f"{e(_remote_model_host(state))}: the figures table only, one call per client. Nothing else was sent.")
    else:
        sent = "Nothing was sent anywhere: everything stayed on this computer."
    log = "<br>".join(e(x) for x in state["log"])
    tool = dict(TOOLS).get(state.get("tool", ""), state.get("tool", ""))
    lead = f'{e(_month_words(state["month"]))} &middot; {e(tool)} export &middot; <b>{ready} ready, {problems} with a problem.</b>'
    logged = (f'<details class="more"><summary><b>What the run logged</b></summary><p class="note">{log}</p></details>'
              if log else "")
    body = f"""<div class="tiles"><div class="tile t-ok"><div class="n">{plain}</div><div class="w">ready to send</div></div>
<div class="tile t-look"><div class="n">{look}</div><div class="w">ready, worth a look</div></div>
<div class="tile t-bad"><div class="n">{problems}</div><div class="w">problem, not built</div></div></div>
<div class="dl"><a class="btn" href="/zip/{e(run.name)}">&#8595; Download everything (zip)</a>
<a class="btn ghost" href="/download/{e(run.name)}/{quote(state["sheet"])}">Summary sheet</a></div>
<div class="twrap"><table><tr><th>Client</th><th>Status</th><th>Remarks</th><th>Files</th></tr>{trs}</table></div>
<p class="small" style="margin-top:14px">The files are on this computer in: {e(str(run.resolve()))}<br>{sent}</p>
{_remember_card(state)}{logged}
<div class="go"><a class="btn ghost" href="/">Start again</a></div>"""
    return page("DeskScribe: done", body, step=2, heading="Reports ready", lead=lead, away=_sends_out(state))


# ---------------------------------------------------------------------------------------------------------------
# The server

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet: the console is for faults
        pass

    # -- helpers
    def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8", extra=()) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        if code >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _plain(self, code: int, message: str) -> None:
        self._send(code, page("DeskScribe", stop_box(message) + '<p><a href="/">Start again</a></p>'))

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        host = (self.headers.get("Host") or "").strip().lower()
        if host in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self._plain(403, "Refused: this page only answers on 127.0.0.1 or localhost.")
        return False

    def _token_ok(self, token: str) -> bool:
        if token and secrets.compare_digest(token, self.server.token):
            return True
        self._plain(403, "Refused: the form did not carry this page's token. Reload the page and try again.")
        return False

    def _guard(self, fn) -> None:
        try:
            if self._host_ok():
                fn()
        except Exception:  # noqa: BLE001 - never a traceback in the browser; it goes to the console
            traceback.print_exc()
            self.close_connection = True
            self._plain(500, "Something went wrong inside the tool. The details are in the console window.")

    def _screen1(self, message: str = "", keep: dict | None = None, show_remembered: bool = False,
                 saved: str = "") -> None:
        self._send(200, screen1(self.server.token, message, keep, self.server.remember, self.server.work,
                                show_remembered, saved))

    # -- the settings forms
    def _saved_words(self, query: dict) -> str:
        """The line after a save, made only from what is remembered: the address's own words are never shown."""
        kind, key = (query.get("saved") or [""])[0], (query.get("key") or [""])[0]
        if kind not in settings_edit.KINDS:
            return ""
        try:
            found = remember_mod.entries(self.server.remember)
        except OSError:
            return ""
        for x in found:
            if x["kind"] == kind and x["key"] == key:
                what = _what(kind, x["client"])
                if "same" in query:
                    return f"Nothing was different in the {what}, so it was left as it is."
                return f"Saved: the {what} is remembered. Choose no file for it to use it."
        return ""

    def _name_stop(self, message: str, name: str = "") -> None:
        self._send(200, page("DeskScribe", stop_box(message) + _new_settings(self.server.token, name, opened=True)
                             + '<div class="go"><a class="btn ghost" href="/?remembered">Back</a></div>',
                             heading="SLA settings and branding"))

    def _edit(self, form: dict) -> None:
        """Open the form for one client: by the name typed, or by the key of a line in the remembered list."""
        store: Path = self.server.remember
        kind, key, name = ((form.get(k) or [""])[0] for k in ("kind", "key", "client"))
        if kind not in settings_edit.KINDS:
            return self._plain(404, "Not found.")
        try:
            if key:
                found = [x for x in remember_mod.entries(store) if x["kind"] == kind and x["key"] == key]
                if not found or remember_mod.client_key(found[0]["client"]) != key:
                    raise settings_edit.Problem("This remembered file cannot be opened here. Remove it on the first "
                                                "page, then make a new one.")
                name = found[0]["client"]
            client = settings_edit.client_name(name)
            old, _ = settings_edit.load(store, kind, client)
            read = settings_edit.sla_values if kind == "sla" else settings_edit.branding_values
            values = settings_edit.new_sla_values() if old is None and kind == "sla" else read(old or {})
            message = ""
            if old is not None:
                try:
                    remember_mod.check(kind, remember_mod.path_of(store, kind, client), client)
                except remember_mod.Broken as e:
                    message = f"The remembered file cannot be used as it is: {e}"
            return self._send(200, screen_edit(self.server.token, store, kind, client, values, old, message))
        except settings_edit.Problem as e:
            return self._name_stop(str(e), name)
        except OSError as e:
            return self._name_stop(f"The remembered file could not be opened: {e}", name)

    def _save_settings(self, fields) -> None:
        store: Path = self.server.remember
        kind = _text(fields, "kind")
        if kind not in settings_edit.KINDS:
            return self._plain(404, "Not found.")
        try:
            client = settings_edit.client_name(_text(fields, "client"))
        except settings_edit.Problem as e:
            return self._name_stop(str(e))
        values = _typed_values(kind, fields)
        uploads, remove = {}, ()
        if kind == "branding":
            for key, _ in settings_edit.LOGOS:
                chosen = _files(fields, key)
                if chosen:
                    uploads[key] = chosen[0][1]
            remove = tuple(key for key, _ in settings_edit.LOGOS if values[f"remove_{key}"])
        try:
            with _lock:
                if settings_edit.fingerprint(store, kind, client) != _text(fields, "basis"):
                    raise settings_edit.Problem(
                        "What is remembered changed after this form was opened, so nothing was saved. Press the button "
                        "again only if what is shown here should replace it.")
                changed = settings_edit.save(store, kind, client, values, uploads, remove)
        except (settings_edit.Problem, OSError) as e:
            try:
                old, _ = settings_edit.load(store, kind, client)
                return self._send(200, screen_edit(self.server.token, store, kind, client, values, old, str(e), typed=True))
            except (settings_edit.Problem, OSError) as e2:
                return self._name_stop(str(e2), client)
        same = "" if changed else "&same"
        return self._redirect(f"/?remembered&saved={kind}&key={remember_mod.client_key(client)}{same}")

    # -- GET
    def do_GET(self):
        self._guard(self._get)

    def _get(self):
        path = urlsplit(self.path).path
        work: Path = self.server.work
        if path == "/":
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            return self._screen1(show_remembered="remembered" in query, saved=self._saved_words(query))
        parts = path.split("/", 3)  # "", kind, run id, rest
        kind = parts[1] if len(parts) > 1 else ""
        run = run_folder(work, parts[2]) if len(parts) > 2 else None
        if kind == "run" and run:
            state = read_state(run)
            if state["stage"] == "done":
                return self._send(200, screen3(run, state))
            if state["stage"] == "checked":
                return self._send(200, screen2(self.server.token, run, state))
            if state["stage"] == "match":
                return self._send(200, screen_match(self.server.token, run, state))
        if kind == "zip" and run:
            state = read_state(run)
            if state["stage"] == "done":
                return self._file(run / state["zip"], run)
        if kind == "download" and run and len(parts) > 3 and "\x00" not in unquote(parts[3]):
            reports = (run / "reports").resolve()
            target = (reports / unquote(parts[3])).resolve()
            if target.is_file() and target.is_relative_to(reports):
                return self._file(target, reports)
        self._plain(404, "Not found.")

    def _file(self, target: Path, root: Path) -> None:
        target = target.resolve()
        if not target.is_file() or not target.is_relative_to(root.resolve()):
            return self._plain(404, "Not found.")
        name = target.name
        ctype = TYPES.get(target.suffix.lower(), "application/octet-stream")
        ascii_name = re.sub(r'[^A-Za-z0-9._ -]', "_", name)
        self._send(200, target.read_bytes(), ctype,
                   [("Content-Disposition", f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}")])

    # -- POST
    def do_POST(self):
        self._guard(self._post)

    def _post(self):
        path = urlsplit(self.path).path
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            return self._plain(411, "The request has no length.")
        if length < 0:
            return self._plain(400, "The request has a wrong length.")
        limit = {"/check": MAX_UPLOAD, "/save-settings": MAX_SETTINGS}.get(path, MAX_FORM)
        if length > limit:
            what = f"{limit // (1024 * 1024)} MB" if limit >= 1024 * 1024 else f"{limit} bytes"
            return self._plain(413, f"The files are too big: {length / 1024 / 1024:.1f} MB in all, and the limit "
                                    f"is {what} for everything together. Nothing was saved.")
        body = self.rfile.read(length)
        work: Path = self.server.work
        if path == "/check":
            try:
                fields = parse_multipart(self.headers.get("Content-Type", ""), body)
            except Stop as e:
                return self._plain(400, str(e))
            if not self._token_ok(_text(fields, "token")):
                return
            try:
                with _lock:
                    run_id = check_files(work, self.server.remember, fields)
            except Stop as e:
                return self._screen1(str(e), kept_choices(fields))
            except STOP_ERRORS as e:
                return self._screen1(str(e), kept_choices(fields))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                return self._screen1(f"something unexpected went wrong ({type(e).__name__}); the details are in "
                                     f"the console window", kept_choices(fields))
            run = work / run_id
            state = read_state(run)
            if state["stage"] == "match":
                return self._send(200, screen_match(self.server.token, run, state))
            return self._redirect(f"/run/{run_id}")
        mm = re.fullmatch(r"/match/([^/]+)", path)
        if mm:
            form = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
            if not self._token_ok((form.get("token") or [""])[0]):
                return
            run = run_folder(work, mm.group(1))
            if not run:
                return self._plain(404, "Not found.")
            if read_state(run)["stage"] != "match":
                return self._plain(409, "This run is not waiting for column answers. Start again for a new run.")
            try:
                with _lock:
                    if read_state(run)["stage"] != "match":
                        return self._plain(409, "This run is not waiting for column answers. Start again.")
                    message, given = apply_answers(run, form)
            except (Stop,) + STOP_ERRORS as e:
                return self._screen1(str(e), keep_from_state(read_state(run)))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                return self._screen1(f"something unexpected went wrong ({type(e).__name__}); the details are in "
                                     f"the console window", keep_from_state(read_state(run)))
            state = read_state(run)
            if message or state["stage"] == "match":
                return self._send(200, screen_match(self.server.token, run, state, message, given))
            return self._redirect(f"/run/{run.name}")
        if path == "/edit":
            form = parse_qs(body.decode("utf-8", "replace"))
            if not self._token_ok((form.get("token") or [""])[0]):
                return
            return self._edit(form)
        if path == "/save-settings":
            try:
                fields = parse_multipart(self.headers.get("Content-Type", ""), body)
            except Stop as e:
                return self._plain(400, str(e))
            if not self._token_ok(_text(fields, "token")):
                return
            return self._save_settings(fields)
        if path == "/forget":
            form = parse_qs(body.decode("utf-8", "replace"))
            if not self._token_ok((form.get("token") or [""])[0]):
                return
            try:
                with _lock:
                    remember_mod.forget(self.server.remember, (form.get("kind") or [""])[0],
                                        (form.get("key") or [""])[0])
            except OSError as e:
                return self._screen1(f"The remembered file could not be removed: {e}")
            return self._redirect("/?remembered")
        m = re.fullmatch(r"/make/([^/]+)", path)
        if m:
            form = parse_qs(body.decode("utf-8", "replace"))
            if not self._token_ok((form.get("token") or [""])[0]):
                return
            run = run_folder(work, m.group(1))
            if not run:
                return self._plain(404, "Not found.")
            state = read_state(run)
            if state["stage"] != "checked":
                return self._plain(409, "Reports for this run were already made. Start again for a new run.")
            picked = [int(x) for x in form.get("client", []) if x.isdigit()]
            choices = {int(k[4:]): v[0] for k, v in form.items() if re.fullmatch(r"keep[0-9]{1,4}", k)}
            try:
                with _lock:
                    make_reports(run, picked, choices)
            except (Stop,) + STOP_ERRORS as e:
                return self._send(200, screen2(self.server.token, run, state, str(e)))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                return self._send(200, screen2(self.server.token, run, state,
                                               f"something unexpected went wrong ({type(e).__name__}); the details "
                                               f"are in the console window"))
            return self._redirect(f"/run/{run.name}")
        self._plain(404, "Not found.")

    def _redirect(self, where: str) -> None:
        self.send_response(303)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.end_headers()


class PageServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """A browser that drops a connection (closed tab, reload) is normal: no traceback in the window, which a
        service manager would read as a crash (Step 18). Every other error is still printed in full."""
        if isinstance(sys.exc_info()[1], (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def make_server(port: int = DEFAULT_PORT, work: str | Path = DEFAULT_WORK,
                remember: str | Path | None = None) -> ThreadingHTTPServer:
    server = PageServer(("127.0.0.1", port), Handler)  # never 0.0.0.0
    server.daemon_threads = True
    server.token = secrets.token_urlsafe(32)
    server.work = Path(work)
    server.remember = Path(remember) if remember else remember_mod.default_folder()
    return server


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m servicebrief.page",
                                 description="A local web page for the monthly run (this computer only).")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--work", default=str(DEFAULT_WORK), help="folder for the runs (a new folder per run)")
    ap.add_argument("--remember", help="folder for the files remembered from month to month (default: a DeskScribe "
                                       "folder of your own user account)")
    a = ap.parse_args(argv)
    try:
        server = make_server(a.port, a.work, a.remember)
    except OSError as e:
        print(f"Stopped: cannot listen on 127.0.0.1:{a.port} ({e})")
        return 2
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"DeskScribe page: {url}  (this computer only; runs go to {Path(a.work).resolve()}; Ctrl+C to stop)", flush=True)
    print(f"Remembered files are kept in {server.remember.resolve()}", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
