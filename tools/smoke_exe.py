"""Smoke test of the built Windows program, on made-up data it makes itself (nothing from data/ is read).

    python tools/build_exe.py                                  # first
    out\\exe\\venv\\Scripts\\python.exe tools\\smoke_exe.py       # a Python with the libraries the program carries

What it does with the program:
  commands   every command answers --help (so every module is inside)
  excel      reads a made-up .xlsx export: the same ticket file as the Python tool
  reports    Word, PowerPoint and summary sheet in English, German and Spanish, with branding, logos, hours and
             notes: the same text, tables and pictures as the Python tool. English for every client, German
             and Spanish for the first one only (PowerPoint copies take a while)
  page       starts, serves the page, makes reports from an .xlsx upload, makes a second month's German and Spanish
             ones from the remembered files only, and opens and saves the settings forms
Everything goes into a new folder under out/exe_smoke (the program is never given your own folders).
Exit code 1 at the first thing that is wrong.
"""
from __future__ import annotations

import argparse
import csv
import html
import http.client
import io
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import docx  # noqa: E402
import openpyxl  # noqa: E402
import pptx  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from servicebrief import app  # noqa: E402
from servicebrief.readers import mapped  # noqa: E402
from tools import make_demo_data, make_demo_sla  # noqa: E402
from tools.compare_exe import DEFAULT_EXE, docx_parts  # noqa: E402

MONTH = "2026-10"
LANGUAGES = {"en": "October", "de": "Oktober", "es": "octubre"}  # the month as that report writes it
CLIENTS = [c["name"] for c in make_demo_data.CLIENTS]
SHORT = make_demo_sla.SHORT  # {client name: short file name}
# never a model key: nothing here may be able to reach a paid service
ENV = {k: v for k, v in os.environ.items() if not k.upper().startswith("ANTHROPIC_")}


class Failed(Exception):
    pass


def need(ok, what: str) -> None:
    if not ok:
        raise Failed(what)


def run(head: list[str], args: list[str], allowed=(0,)) -> str:
    r = subprocess.run(head + args, capture_output=True, text=True, errors="replace", cwd=ROOT, env=ENV, timeout=900)
    need(r.returncode in allowed, f"{Path(head[0]).name} {' '.join(args[:2])} ended with {r.returncode}:\n"
                                  f"{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r.stdout


# ---------------------------------------------------------------------------------------------------------------
# Made-up inputs

def make_inputs(data: Path) -> None:
    make_demo_data.main(["--out", str(data), "--scale", "0.1", "--styles", "common,servicenow"])
    make_demo_sla.write(data / "sla")
    (data / "branding" / "logos").mkdir(parents=True)
    for client in CLIENTS:
        short = SHORT[client]
        logo = Image.new("RGB", (320, 160), "white")
        ImageDraw.Draw(logo).rectangle((20, 20, 300, 140), fill="#1F4E79")
        logo.save(data / "branding" / "logos" / f"{short}.png")
        (data / "branding" / f"{short}.toml").write_text(
            f'client = "{client}"\ndisplay_name = "{short.title()}"\nlogo = "logos/{short}.png"\n'
            f'main_colour = "#1F4E79"\nsecond_colour = "#C55A11"\ntemplate = "standard"\n', encoding="utf-8")
    with open(data / "hours.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["client", "team", "date", "measure", "value", "source"])
        for client in CLIENTS:
            for month in ("2026-09", MONTH):
                for day in (1, 2, 5, 6):
                    w.writerow([client, "Service Desk", f"{month}-{day:02d}", "booked_hours", "31.5", "timesheets"])
                    w.writerow([client, "Service Desk", f"{month}-{day:02d}", "planned_hours", "34", "shift_plan"])
    (data / "notes").mkdir()
    (data / "notes" / "notes.txt").write_text(
        f"Client: {CLIENTS[0]}\nMonth: {MONTH}\n\n## Major incidents\n- A made-up mail outage on one morning\n\n"
        "## Actions\n- A made-up review of the printer queue\n", encoding="utf-8")


def make_xlsx(csv_path: Path, out: Path) -> None:
    """The ServiceNow export as Excel would hold it: dates as real date cells."""
    m = mapped.load_map("servicenow")
    dates = set(m.get("dates", {}).values())
    formats = m.get("date_formats") or [m["date_format"]]
    wb = openpyxl.Workbook()
    ws = wb.active
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        table = list(csv.reader(f))
    ws.append(table[0])
    real_dates = 0
    for cells in table[1:]:
        row = []
        for head, value in zip(table[0], cells):
            if head.strip() in dates and value:
                for fmt in formats:
                    try:
                        value = datetime.strptime(value, fmt).replace(tzinfo=None)
                        real_dates += 1
                        break
                    except ValueError:
                        pass
            row.append(None if value == "" else value)
        ws.append(row)
    need(real_dates, "the made-up .xlsx got no date cells")
    wb.save(out)


# ---------------------------------------------------------------------------------------------------------------
# What is inside a finished file

def pptx_parts(path: Path) -> list:
    out = []
    for slide in pptx.Presentation(str(path)).slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                out.append(("text", shape.text_frame.text))
            if shape.has_table:
                out.append(("table", [[c.text for c in r.cells] for r in shape.table.rows]))
            if shape.shape_type == pptx.enum.shapes.MSO_SHAPE_TYPE.PICTURE:
                out.append(("picture", shape.image.sha1))
    need(out, f"{path.name} is an empty presentation")
    return out


def sheet_parts(path: Path, out_dir: Path) -> list:
    """The summary sheet's cells; the run's own folder is the one thing allowed to differ."""
    wb = openpyxl.load_workbook(path, read_only=True)
    cells = [[str(v).replace(str(out_dir), "OUT") for v in row] for ws in wb for row in ws.iter_rows(values_only=True)]
    wb.close()
    return cells


def word_text(path: Path) -> str:
    d = docx.Document(str(path))
    return "\n".join([p.text for p in d.paragraphs]
                     + [c.text for t in d.tables for r in t.rows for c in r.cells])


# ---------------------------------------------------------------------------------------------------------------
# Command lines: the program against the Python tool

def check_commands(exe: str) -> None:
    for command in app.COMMANDS:
        out = run([exe], [command, "--help"])
        need("usage:" in out, f"'{command} --help' did not show its options")
    print(f"commands: {len(app.COMMANDS)} commands answer --help")


def check_excel(exe: str, python: list[str], data: Path, work: Path) -> tuple[Path, Path, Path]:
    export = work / "export.xlsx"
    make_xlsx(data / "tickets_servicenow.csv", export)
    made = {}
    for who, head in (("python", python), ("program", [exe])):
        folder = work / "columns" / who
        folder.mkdir(parents=True)
        run(head, ["columns", "--export", str(export), "--tool", "servicenow", "--matches", str(folder / "m.json"),
                   "--out", str(folder / "tickets.csv"), "--names", str(data / "staff_names.txt"), "--no-questions"])
        made[who] = folder
    for name in ("tickets.csv", "tickets_names.txt"):
        need((made["python"] / name).read_bytes() == (made["program"] / name).read_bytes(),
             f"excel: {name} differs between the Python tool and the program")
    rows = len((made["program"] / "tickets.csv").read_text(encoding="utf-8").splitlines()) - 1
    need(rows > 100, f"excel: only {rows} tickets read")
    print(f"excel: {rows} tickets read from .xlsx, same file as the Python tool")
    return export, made["program"] / "tickets.csv", made["program"] / "tickets_names.txt"


def check_reports(exe: str, python: list[str], data: Path, work: Path, tickets: Path, names: Path) -> None:
    texts = {}
    for lang, month_word in LANGUAGES.items():
        args = ["batch", "--tickets", str(tickets), "--month", MONTH, "--names", str(names),
                "--sla-dir", str(data / "sla"), "--branding-dir", str(data / "branding"),
                "--hours", str(data / "hours.csv"), "--notes-dir", str(data / "notes"), "--pptx",
                "--language", lang]
        clients = CLIENTS if lang == "en" else CLIENTS[:1]
        if lang != "en":
            args += ["--client", clients[0]]
        outs = {}
        for who, head in (("python", python), ("program", [exe])):
            outs[who] = work / "batch" / lang / who
            run(head, args + ["--out", str(outs[who])])
        files = {who: sorted(p.name for p in o.iterdir() if p.is_file()) for who, o in outs.items()}
        need(files["python"] == files["program"], f"{lang}: different files: {files}")
        count = {s: sum(f.endswith(s) for f in files["program"]) for s in (".docx", ".pptx", ".xlsx")}
        need(count == {".docx": 2 * len(clients), ".pptx": 2 * len(clients), ".xlsx": 1},
             f"{lang}: expected two copies per client in Word and PowerPoint and one sheet, got {files['program']}")
        for name in files["program"]:
            a, b = outs["python"] / name, outs["program"] / name
            if name.endswith(".docx"):
                x, y = docx_parts(a), docx_parts(b)
                need(y["pictures"], f"{lang}/{name}: no charts or logo")
            elif name.endswith(".pptx"):
                x, y = pptx_parts(a), pptx_parts(b)
            elif name.endswith(".xlsx"):
                x, y = sheet_parts(a, outs["python"]), sheet_parts(b, outs["program"])
            else:
                continue
            need(x == y, f"{lang}/{name}: differs between the Python tool and the program")
        first = next(f for f in files["program"] if f.endswith(".docx"))
        texts[lang] = word_text(outs["program"] / first)
        need(month_word in texts[lang], f"{lang}: the report does not say '{month_word}'")
        print(f"reports {lang}: {count['.docx']} Word, {count['.pptx']} PowerPoint, 1 sheet; "
              "same as the Python tool")
    need(len(set(texts.values())) == len(texts), "the three languages gave the same text")


# ---------------------------------------------------------------------------------------------------------------
# The page

def request(port: int, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=600)
    conn.request(method, path, body=body, headers=headers or {})
    r = conn.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    conn.close()
    return out


def multipart(pairs: list[tuple[str, str]], files: list[tuple[str, str, bytes]] = ()):
    b = "----deskscribesmoke"
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in pairs]
    parts += [f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\n'
              "Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n" for k, fn, data in files]
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={b}"}


def urlform(pairs: list[tuple[str, str]]):
    return urlencode(pairs).encode(), {"Content-Type": "application/x-www-form-urlencoded"}


def form_fields(text: str) -> list[tuple[str, str]]:
    """What a browser would send for the settings form as shown (files aside)."""
    form = text.split('action="/save-settings"', 1)[1].split("</form>", 1)[0]
    out = []
    for tag in re.findall(r"<input[^>]*>", form):
        kind = re.search(r"type=(\w+)", tag)[1]
        if kind == "file" or (kind == "checkbox" and not re.search(r" checked[ >]", tag)):
            continue
        value = re.search(r'value=(?:"([^"]*)"|([^\s>]*))', tag)
        out.append((re.search(r"name=(\w+)", tag)[1], html.unescape(value[1] if value[1] is not None else value[2])))
    for name, body in re.findall(r"<select name=(\w+)[^>]*>(.*?)</select>", form, re.S):
        chosen = re.search(r'<option value="([^"]*)" selected', body) or re.search(r'<option value="([^"]*)"', body)
        out.append((name, chosen[1]))
    out += [(n, html.unescape(v)) for n, v in re.findall(r"<textarea name=(\w+)[^>]*>(.*?)</textarea>", form, re.S)]
    return out


def one_month(port: int, token: str, work: Path, language: str, files: list) -> None:
    body, head = multipart([("token", token), ("tool", "servicenow"), ("export_lang", "en"), ("month", MONTH),
                            ("language", language), ("commentary", "rules"), ("pptx", "1"), ("remember", "1")], files)
    status, headers, page = request(port, "POST", "/check", body, head)
    need(status == 303, f"page {language}: the files were not accepted ({status}): "
                        f"{re.sub('<[^>]+>', ' ', page.decode('utf-8', 'replace').split('</style>')[-1])[:1500]}")
    run_id = headers["Location"].rsplit("/", 1)[1]
    status, _, page = request(port, "GET", f"/run/{run_id}")
    need(status == 200 and page.count(b"type=checkbox name=client") == len(CLIENTS),
         f"page {language}: the client list is not there")
    made = len(CLIENTS) if language == "en" else 1
    body, head = urlform([("token", token)] + [("client", str(i)) for i in range(made)])
    status, headers, page = request(port, "POST", f"/make/{run_id}", body, head)
    need(status == 303, f"page {language}: the reports were not made ({status}): {page[-1500:]!r}")
    status, _, page = request(port, "GET", f"/run/{run_id}")
    need(status == 200 and b"Download everything (zip)" in page, f"page {language}: no finished screen")
    status, _, data = request(port, "GET", f"/zip/{run_id}")
    need(status == 200, f"page {language}: no zip to download")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        need(sum(n.endswith(".docx") for n in names) == 2 * made
             and sum(n.endswith(".pptx") for n in names) == 2 * made,
             f"page {language}: the zip does not hold both copies for every client: {names}")
        folder = work / "downloaded" / language
        z.extractall(folder)
    for path in folder.rglob("*.pptx"):
        pptx_parts(path)
    text = word_text(sorted(folder.rglob("*.docx"))[0])
    need(LANGUAGES[language] in text, f"page {language}: the report does not say '{LANGUAGES[language]}'")


def settings_form(port: int, token: str, kind: str, client: str) -> None:
    body, head = urlform([("token", token), ("kind", kind), ("client", client), ("key", "")])
    status, _, page = request(port, "POST", "/edit", body, head)
    need(status == 200 and b"/save-settings" in page, f"page: the {kind} form did not open")
    body, head = multipart(form_fields(page.decode("utf-8")))
    status, headers, page = request(port, "POST", "/save-settings", body, head)
    need(status == 303, f"page: the {kind} form was not saved ({status}): {page[-1500:]!r}")
    status, _, page = request(port, "GET", headers["Location"])
    need(status == 200 and b"Saved: the " in page, f"page: no 'Saved' line after the {kind} form")


def check_page(exe: str, data: Path, work: Path, export: Path) -> None:
    log = work / "page.log"
    remembered = work / "remembered"
    with open(log, "w", encoding="utf-8") as out:
        proc = subprocess.Popen([exe, "page", "--port", "0", "--no-browser", "--work", str(work / "runs"),
                                 "--remember", str(remembered)], stdout=out, stderr=subprocess.STDOUT, env=ENV,
                                cwd=work)
        try:
            found = None
            end = time.monotonic() + 120
            while not found and time.monotonic() < end and proc.poll() is None:
                time.sleep(0.5)
                found = re.search(r"http://127\.0\.0\.1:(\d+)/", log.read_text(encoding="utf-8", errors="replace"))
            need(found, f"page: it did not start:\n{log.read_text(encoding='utf-8', errors='replace')}")
            port = int(found[1])
            status, _, page = request(port, "GET", "/")
            need(status == 200 and b"Check the files" in page, "page: the first screen is not served")
            token = re.search(rb'name=token value="([^"]+)"', page)[1].decode()

            files = [("export", "export.xlsx", export.read_bytes()),
                     ("names_file", "staff_names.txt", (data / "staff_names.txt").read_bytes())]
            files += [("sla", p.name, p.read_bytes()) for p in sorted((data / "sla").glob("*.toml"))]
            files += [("branding", p.name, p.read_bytes()) for p in sorted((data / "branding").rglob("*"))
                      if p.is_file()]
            one_month(port, token, work, "en", files)
            need(any(remembered.rglob("*.toml")), "page: nothing was remembered")
            for language in ("de", "es"):
                one_month(port, token, work, language, files[:1])  # only the export: the rest is remembered
            for kind in ("sla", "branding"):
                settings_form(port, token, kind, "Muster Beispiel AG")
            need(proc.poll() is None, "page: the program stopped by itself")
        finally:
            proc.terminate()
            proc.wait(timeout=30)
    said = log.read_text(encoding="utf-8", errors="replace")
    need("Traceback" not in said, f"page: the window shows an error:\n{said}")
    print("page: served; reports from .xlsx (en), then from remembered files (de, es); settings forms saved")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(DEFAULT_EXE))
    a = ap.parse_args(argv)
    exe = str(Path(a.exe).resolve())
    if not Path(exe).is_file():
        sys.exit(f"Stopped: no program at {exe}; run python tools/build_exe.py first")
    base = ROOT / "out" / "exe_smoke"
    base.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=base))
    data = work / "data"
    python = [sys.executable, "-m", "servicebrief.app"]
    try:
        make_inputs(data)
        check_commands(exe)
        export, tickets, names = check_excel(exe, python, data, work)
        check_reports(exe, python, data, work, tickets, names)
        check_page(exe, data, work, export)
    except Failed as e:
        print(f"FAILED: {e}")
        return 1
    print("Smoke test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
