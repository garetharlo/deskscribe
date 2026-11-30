"""Step 12: a PDF of each finished report, made by LibreOffice (free) without Microsoft Word.

The Word file stays the master; the PDF is LibreOffice's rendering of it. Each conversion:
- runs `soffice --headless --convert-to pdf` with a fresh, throw-away LibreOffice profile (a running LibreOffice
  or a first-start dialog can never block it) and a time limit; on time-out the whole process tree is stopped;
- checks the result is a real PDF with at least one page;
- checks that every number in the Word file is also in the PDF's text (nothing lost in the conversion);
- runs the leak check on the PDF's text and its document properties;
- saves under a temporary name and only then gives the file its real name.
Any failure raises PdfError and no PDF is left behind.

Where LibreOffice is: the DESKSCRIBE_SOFFICE environment variable, else `soffice` on the PATH, else the usual
install folders. Install it free from https://www.libreoffice.org (on Windows: winget install
TheDocumentFoundation.LibreOffice).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from servicebrief import leakcheck

TIMEOUT_S = 180
_PLACES = [
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LibreOffice" / "program" / "soffice.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "LibreOffice" / "program" / "soffice.exe",
    Path("/usr/bin/soffice"), Path("/usr/lib/libreoffice/program/soffice"),
    Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
]
_NUMBER = re.compile(r"\d[\d,.']*\d|\d")


class PdfError(Exception):
    """The PDF could not be made or failed a check. No PDF was left behind."""


def find_soffice() -> Path:
    name = "DESKSCRIBE_SOFFICE" if os.environ.get("DESKSCRIBE_SOFFICE") else "SERVICEBRIEF_SOFFICE"  # old name kept
    env = os.environ.get(name)
    if env:
        if not Path(env).is_file():
            raise PdfError(f"{name} points to {env}, which does not exist")
        return Path(env)
    on_path = shutil.which("soffice") or shutil.which("soffice.exe")
    if on_path:
        return Path(on_path)
    for p in _PLACES:
        if p.is_file():
            return p
    raise PdfError("LibreOffice was not found, so no PDF can be made. Install it free from https://www.libreoffice.org"
                   " (Windows: winget install TheDocumentFoundation.LibreOffice), or set DESKSCRIBE_SOFFICE to "
                   "its soffice program.")


def _kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _numbers(texts: list[str]) -> Counter:
    return Counter(m.group(0) for t in texts for m in _NUMBER.finditer(t))


def visible_texts(docx_path: Path) -> list[str]:
    """The text a reader sees in the Word file: body paragraphs, table cells, footers (not properties)."""
    from docx import Document
    d = Document(str(docx_path))
    out = [p.text for p in d.paragraphs]
    for t in d.tables:
        # a merged cell shows up once per row/column it spans: count it once. The element itself is kept, not its
        # id(): a freed element's id is given to the next one, which would then be skipped.
        seen = set()
        for row in t.rows:
            for c in row.cells:
                if c._tc not in seen:
                    seen.add(c._tc)
                    out.append(c.text)
    for sec in d.sections:
        out += [p.text for p in sec.footer.paragraphs]
    return [t for t in out if t.strip()]


def pdf_texts(path: Path) -> list[tuple[str, str]]:
    from pypdf import PdfReader
    r = PdfReader(str(path))
    out = [(f"page {i}", page.extract_text() or "") for i, page in enumerate(r.pages, start=1)]
    meta = r.metadata or {}
    out += [(f"document property {k}", str(v)) for k, v in meta.items() if v]
    return out


def to_pdf(docx_path, names=(), allow=(), soffice: Path | None = None, timeout: int = TIMEOUT_S) -> Path:
    """<name>.pdf next to <name>.docx; raises PdfError (and leaves no PDF) on any failure."""
    docx_path = Path(docx_path)
    final = docx_path.with_suffix(".pdf")
    try:
        final.unlink(missing_ok=True)
    except OSError:
        raise PdfError(f"{final.name} cannot be replaced: close it if it is open in a PDF viewer") from None
    soffice = soffice or find_soffice()
    # ignore_cleanup_errors: a LibreOffice stopped after a time-out may still hold its profile files for a moment;
    # that must not hide the real error (the folder is in the system's temporary folder).
    with tempfile.TemporaryDirectory(prefix="servicebrief_pdf_", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        src = tmp / "report.docx"  # a plain name: the output name is LibreOffice's, from the input's
        shutil.copyfile(docx_path, src)
        profile = (tmp / "profile").resolve().as_uri()
        cmd = [str(soffice), f"-env:UserInstallation={profile}", "--headless", "--norestore", "--nolockcheck",
               "--nodefault", "--nologo", "--convert-to", "pdf", "--outdir", str(tmp), str(src)]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            raise PdfError(f"LibreOffice did not finish within {timeout} s for {docx_path.name}; it was stopped")
        made = tmp / "report.pdf"
        if proc.returncode != 0 or not made.is_file():
            msg = (out or b"").decode(errors="replace").strip().splitlines()[-1:] or ["no message"]
            raise PdfError(f"LibreOffice could not convert {docx_path.name} (exit {proc.returncode}): {msg[0]}")
        if made.read_bytes()[:5] != b"%PDF-":
            raise PdfError(f"LibreOffice's output for {docx_path.name} is not a PDF")
        try:
            texts = pdf_texts(made)
        except Exception as e:  # noqa: BLE001 - an unreadable PDF is a failed conversion
            raise PdfError(f"the PDF for {docx_path.name} cannot be read back: {e}") from None
        if not any(name.startswith("page") for name, _ in texts):
            raise PdfError(f"the PDF for {docx_path.name} has no pages")
        word = visible_texts(docx_path)
        missing = _numbers(word) - _numbers([t for n, t in texts if n.startswith("page")])
        if missing:
            shown = ", ".join(f"{k} (x{v})" for k, v in list(missing.items())[:10])
            raise PdfError(f"the PDF for {docx_path.name} lacks numbers that are in the Word file: {shown}")
        hits = leakcheck.find_leaks(texts, set(names), list(allow))
        if hits:
            raise PdfError(f"the PDF for {docx_path.name} failed the leak check ({len(hits)} hit(s)):\n"
                           + "\n".join(hits[:20]))
        checking = final.with_name(final.stem + ".checking.pdf")
        shutil.copyfile(made, checking)
        try:
            checking.replace(final)
        except OSError:
            checking.unlink(missing_ok=True)
            raise PdfError(f"{final.name} cannot be written: close it if it is open in a PDF viewer") from None
    return final
