"""Step 17: the reader's notes (e.g. "closed time used") reach the internal copy, never the client copy."""
from __future__ import annotations

from docx import Document

from servicebrief import report
from servicebrief.readers import mapped



def _text(path) -> str:
    return "\n".join(p.text for p in Document(path).paragraphs)


def test_notes_file_written_beside_and_old_one_removed(tmp_path):
    out = tmp_path / "t.csv"
    mapped.write([], out, ["resolved_at: 3 resolved or closed ticket(s) had no resolved time"])
    assert mapped.read_notes(out) == ["resolved_at: 3 resolved or closed ticket(s) had no resolved time"]
    mapped.write([], out, [])
    assert mapped.read_notes(out) == []
    mapped.write([], out)  # written without notes (by hand or old code): an older run's notes never stay
    assert mapped.read_notes(out) is None and not mapped.notes_file(out).exists()


def test_internal_copy_shows_the_notes_and_client_copy_does_not(tmp_path):
    from tests.test_report import NAMES, FakeCharts, acme_rows, doc_text, write_tickets
    tickets = write_tickets(tmp_path, acme_rows(), "t.csv")
    mapped.notes_file(tickets).write_text("# header\nresolved_at: 2 resolved or closed ticket(s) had no resolved "
                                          "time; their closed time is used instead (your choice)\n", encoding="utf-8")
    done = report.build_copies(tickets, "Acme", "2026-03", tmp_path / "o.docx", set(NAMES), charts=FakeCharts())
    internal, client = doc_text(Document(str(done["internal"]))), doc_text(Document(str(done["client"])))
    assert "How the ticket export was read" in internal and "closed time is used instead" in internal
    assert "How the ticket export was read" not in client and "closed time" not in client


def test_no_notes_file_no_section(tmp_path):
    from tests.test_report import NAMES, FakeCharts, acme_rows, doc_text, write_tickets
    tickets = write_tickets(tmp_path, acme_rows(), "t.csv")
    done = report.build_copies(tickets, "Acme", "2026-03", tmp_path / "o.docx", set(NAMES), charts=FakeCharts())
    assert "How the ticket export was read" not in doc_text(Document(str(done["internal"])))
