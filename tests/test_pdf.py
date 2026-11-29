"""Step 12: the PDF copy (made-up data). The failure paths use a fake LibreOffice; the real conversion tests run
only where LibreOffice is installed (they are skipped, and say so, elsewhere)."""
import subprocess
from pathlib import Path

import pytest
from docx import Document

from servicebrief import pdf


def word(path, lines, footer="DeskScribe draft - Alpha - 2026-10"):
    d = Document()
    for ln in lines:
        d.add_paragraph(ln)
    t = d.add_table(rows=2, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Opened", "1,416"
    t.rows[1].cells[0].text, t.rows[1].cells[1].text = "SLA met", "85.3%"
    d.sections[0].footer.paragraphs[0].text = footer
    d.core_properties.author = "DeskScribe"
    d.save(str(path))
    return path


class FakePopen:
    """Stands in for soffice: writes `content` as report.pdf (or nothing), with `code`, or never finishes."""
    content, code, hang = b"%PDF-1.4 fake", 0, False

    def __init__(self, cmd, **kw):
        self.cmd, self.pid, self.returncode = cmd, 99999, None
        self.outdir = Path(cmd[cmd.index("--outdir") + 1])

    def communicate(self, timeout=None):
        if self.hang:
            raise subprocess.TimeoutExpired(self.cmd, timeout)
        if self.content is not None:
            (self.outdir / "report.pdf").write_bytes(self.content)
        self.returncode = self.code
        return b"done", None

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf.subprocess, "Popen", FakePopen)
    killed = []
    monkeypatch.setattr(pdf, "_kill_tree", lambda p: killed.append(p.pid))
    exe = tmp_path / "soffice.exe"
    exe.write_bytes(b"")
    return exe, killed


def test_time_out_stops_the_process_tree_and_leaves_nothing(fake, tmp_path, monkeypatch):
    exe, killed = fake
    monkeypatch.setattr(FakePopen, "hang", True)
    src = word(tmp_path / "a.docx", ["hello"])
    with pytest.raises(pdf.PdfError, match="did not finish"):
        pdf.to_pdf(src, soffice=exe, timeout=1)
    assert killed == [99999] and not (tmp_path / "a.pdf").exists()


@pytest.mark.parametrize("content,code,msg", [(None, 0, "could not convert"), (b"%PDF-1.4", 1, "could not convert"),
                                              (b"<html>", 0, "not a PDF"), (b"%PDF-1.4 broken", 0, "cannot be read")])
def test_bad_output_is_refused(fake, tmp_path, monkeypatch, content, code, msg):
    exe, _ = fake
    monkeypatch.setattr(FakePopen, "content", content)
    monkeypatch.setattr(FakePopen, "code", code)
    src = word(tmp_path / "a.docx", ["hello"])
    (tmp_path / "a.pdf").write_bytes(b"old")  # an earlier run's PDF must not survive a failure
    with pytest.raises(pdf.PdfError, match=msg):
        pdf.to_pdf(src, soffice=exe)
    assert not (tmp_path / "a.pdf").exists()


def test_command_uses_a_fresh_profile_and_headless(fake, tmp_path, monkeypatch):
    exe, _ = fake
    seen = []
    orig = FakePopen.__init__

    def spy(self, cmd, **kw):
        seen.append(cmd)
        orig(self, cmd, **kw)
    monkeypatch.setattr(FakePopen, "__init__", spy)
    monkeypatch.setattr(FakePopen, "content", None)
    with pytest.raises(pdf.PdfError):
        pdf.to_pdf(word(tmp_path / "a.docx", ["x"]), soffice=exe)
    cmd = seen[0]
    assert "--headless" in cmd and "--norestore" in cmd
    assert any(a.startswith("-env:UserInstallation=file:") for a in cmd)


def test_no_libreoffice_is_a_clear_stop(monkeypatch, tmp_path):
    monkeypatch.delenv("DESKSCRIBE_SOFFICE", raising=False)
    monkeypatch.delenv("SERVICEBRIEF_SOFFICE", raising=False)
    monkeypatch.setattr(pdf.shutil, "which", lambda _: None)
    monkeypatch.setattr(pdf, "_PLACES", [tmp_path / "nope.exe"])
    with pytest.raises(pdf.PdfError, match="libreoffice.org"):
        pdf.find_soffice()
    monkeypatch.setenv("SERVICEBRIEF_SOFFICE", str(tmp_path / "old.exe"))  # the old setting name still works
    with pytest.raises(pdf.PdfError, match="SERVICEBRIEF_SOFFICE points to .* does not exist"):
        pdf.find_soffice()
    monkeypatch.setenv("DESKSCRIBE_SOFFICE", str(tmp_path / "missing.exe"))  # the new name wins
    with pytest.raises(pdf.PdfError, match="DESKSCRIBE_SOFFICE points to .* does not exist"):
        pdf.find_soffice()


def test_visible_texts_count_a_merged_cell_once(tmp_path):
    d = Document()
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).merge(t.cell(0, 1)).text = "275"
    d.save(str(tmp_path / "m.docx"))
    assert pdf.visible_texts(tmp_path / "m.docx").count("275") == 1


# ---- with the real LibreOffice -----------------------------------------------------------------------------
try:
    SOFFICE = pdf.find_soffice()
except pdf.PdfError:
    SOFFICE = None
real = pytest.mark.skipif(SOFFICE is None, reason="LibreOffice is not installed here")


@real
def test_real_conversion_keeps_every_number(tmp_path):
    src = word(tmp_path / "r.docx", ["Monthly service review", "1,416 tickets were opened; 85.3% met the SLA."])
    out = pdf.to_pdf(src)
    assert out == tmp_path / "r.pdf" and out.read_bytes()[:5] == b"%PDF-"
    text = " ".join(t for _, t in pdf.pdf_texts(out))
    assert "1,416" in text and "85.3%" in text and "DeskScribe draft" in text


@real
def test_real_conversion_leak_checks_the_pdf(tmp_path):
    src = word(tmp_path / "r.docx", ["Call arranged with Hanna Quist."])
    with pytest.raises(pdf.PdfError, match="leak check"):
        pdf.to_pdf(src, names={"Hanna Quist"})
    assert not (tmp_path / "r.pdf").exists()


@real
def test_number_lost_in_conversion_is_caught(tmp_path, monkeypatch):
    src = word(tmp_path / "r.docx", ["1,416 tickets"])
    real_texts = pdf.pdf_texts
    monkeypatch.setattr(pdf, "pdf_texts",
                        lambda p: [(n, t.replace("1,416", "")) for n, t in real_texts(p)])
    with pytest.raises(pdf.PdfError, match="lacks numbers"):
        pdf.to_pdf(src)


def test_pdf_open_in_a_viewer_is_a_clear_stop(fake, tmp_path, monkeypatch):
    exe, _ = fake
    src = word(tmp_path / "a.docx", ["hello"])
    (tmp_path / "a.pdf").write_bytes(b"old")
    real_unlink = Path.unlink

    def locked(self, missing_ok=False):
        if self.name == "a.pdf":
            raise PermissionError(32, "in use")
        return real_unlink(self, missing_ok=missing_ok)
    monkeypatch.setattr(Path, "unlink", locked)
    with pytest.raises(pdf.PdfError, match="PDF viewer"):
        pdf.to_pdf(src, soffice=exe)


def test_build_copies_removes_an_earlier_runs_pdfs(tmp_path, monkeypatch):
    from servicebrief import report
    stem = tmp_path / "x.docx"
    for c in report.COPIES:
        (tmp_path / f"x_{c}.pdf").write_bytes(b"old figures")

    def boom(*a, **k):
        raise ValueError("stop after the clean-up")
    monkeypatch.setattr(report, "build_report", boom)
    with pytest.raises(ValueError):
        report.build_copies(tmp_path / "t.csv", "Alpha", "2026-10", stem, set())
    assert not list(tmp_path.glob("*.pdf"))
