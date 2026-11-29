"""Tests for the leak check (servicebrief/leakcheck.py) and the client/internal copies. Made-up names only."""
import csv

import pytest
from docx import Document

from servicebrief import leakcheck, report
from servicebrief.leakcheck import LeakFound, check_docx, find_leaks, mask
from tests.test_report import FakeCharts, acme_rows, plain_hours, sla_file, write_hours, write_tickets

NAMES = {"Anna Meier", "Jürg Müller", "Zora Quellmatt"}


def docx_with(tmp_path, build, name="t.docx"):
    d = Document()
    d.add_paragraph("Monthly service review")
    build(d)
    p = tmp_path / name
    d.save(str(p))
    return p


def hits(tmp_path, build, names=NAMES, allowed=()):
    return check_docx(docx_with(tmp_path, build), names, allowed)


def test_clean_document_passes(tmp_path):
    assert hits(tmp_path, lambda d: d.add_paragraph("Opened 1,416; resolved 1,732; SLA 69.2% (1,199 of 1,732).")) == []


# Where a name can hide in the file
def test_name_in_paragraph(tmp_path):
    assert hits(tmp_path, lambda d: d.add_paragraph("Thanks to Anna Meier for the cover."))


def test_name_split_across_runs(tmp_path):
    def b(d):
        p = d.add_paragraph()
        for part in ("An", "na Me", "ier"):
            p.add_run(part)
    assert hits(tmp_path, b)


def test_name_in_table_cell(tmp_path):
    def b(d):
        t = d.add_table(rows=1, cols=2)
        t.rows[0].cells[1].text = "Zora Quellmatt"
    assert hits(tmp_path, b)


def test_name_in_footer_and_header(tmp_path):
    assert hits(tmp_path, lambda d: setattr(d.sections[0].footer.paragraphs[0], "text", "by Anna Meier"))
    assert hits(tmp_path, lambda d: setattr(d.sections[0].header.paragraphs[0], "text", "Anna Meier"))


def test_name_in_document_properties(tmp_path):
    assert hits(tmp_path, lambda d: setattr(d.core_properties, "author", "Anna Meier"))
    assert hits(tmp_path, lambda d: setattr(d.core_properties, "comments", "checked by Zora Quellmatt"))


def test_name_in_picture_alt_text(tmp_path):
    from PIL import Image
    img = tmp_path / "i.png"
    Image.new("RGB", (4, 4)).save(img)

    def b(d):
        d.add_picture(str(img))
        d.inline_shapes[0]._inline.docPr.set("descr", "Chart prepared by Anna Meier")
    assert hits(tmp_path, b)


def test_name_in_comment(tmp_path):
    def b(d):
        p = d.add_paragraph("Backlog fell.")
        d.add_comment(p.runs, text="ask Zora Quellmatt", author="DeskScribe")
    assert hits(tmp_path, b)


# Spellings
@pytest.mark.parametrize("text", [
    "ANNA MEIER", "anna  meier", "Anna\nMeier", "Anna-Meier", "Meier, Anna", "Meier Anna", "A. Meier", "A Meier",
    "Meier was on call", "A n n a M e i e r", "annameier", "Juerg Mueller", "Jurg Muller", "JÜRG MÜLLER",
    "Müller", "Mueller", "Quellmatt team",
])
def test_name_spellings_caught(text):
    assert find_leaks([("t", text)], NAMES), text


def test_surname_inside_client_name_is_allowed():
    assert find_leaks([("t", "Quellmatt Logistik AG")], NAMES, allowed=["Quellmatt Logistik AG"]) == []
    # ...but the full name is still caught
    assert find_leaks([("t", "Zora Quellmatt")], NAMES, allowed=["Quellmatt Logistik AG"])


def test_words_containing_a_name_are_not_hits():
    # whole words only: "Meierhof" is not "Meier"
    assert find_leaks([("t", "Site Meierhofstrasse, Annahme")], NAMES) == []


def test_email_entry_on_the_names_list():
    assert find_leaks([("t", "sent by a.meier@example.ch")], {"a.meier@example.ch"})


# Patterns that need no names list
@pytest.mark.parametrize("text", [
    "write to anna.meier@example.ch", "anna.meier (at) example (dot) ch", "a.meier[at]example.ch",
    "call +41 79 123 45 67", "call 079 123 45 67", "call 0041 79 123 45 67", "Tel:+41791234567",
    "call 061/123.45.67", r"saved in C:\Users\ameier\Desktop", "/home/zquell/reports", "/Users/ameier/x",
])
def test_patterns_caught_without_names(text):
    assert find_leaks([("t", text)], set()), text


@pytest.mark.parametrize("text", [
    "01.11.2026", "1,416", "3,050.75", "+12.2 pts", "-316", "69.2% (1,199 of 1,732)", "2026-11-01T00:00:00Z",
    "Open at month start 498, at month end 182 (change -316).", "0.0 pts", "P1 6 45 -39",
])
def test_report_numbers_are_not_phone_numbers(text):
    assert find_leaks([("t", text)], set()) == [], text


def test_hits_are_masked():
    out = find_leaks([("t", "Anna Meier anna.meier@example.ch")], NAMES)
    assert out and not any("Anna" in h or "Meier" in h or "meier" in h for h in out)
    assert mask("Anna Meier") == "A********* (10 characters)"


def test_read_names_skips_comments_and_blanks(tmp_path):
    p = tmp_path / "n.txt"
    p.write_text("# list\n\nAnna Meier\n  Zora Quellmatt  \n", encoding="utf-8")
    assert leakcheck.read_names(p) == {"Anna Meier", "Zora Quellmatt"}


# ------------------------------------------------------------------------------------------- the report copies

def tickets_with(tmp_path, change=None):
    rows = acme_rows()
    if change:
        change(rows)
    return write_tickets(tmp_path, rows)


def copies(tmp_path, tickets, names=NAMES, hours=None):
    return report.build_copies(tickets, "Acme", "2026-03", tmp_path / "out" / "r.docx", names,
                               hours_csv=hours, sla_settings=sla_file(tmp_path), charts=FakeCharts())


def text_of(path):
    d = Document(str(path))
    parts = [p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells]
    return "\n".join(parts + [d.sections[0].footer.paragraphs[0].text])


def test_both_copies_from_one_run(tmp_path):
    out = copies(tmp_path, tickets_with(tmp_path), hours=write_hours(tmp_path, plain_hours(client="Acme")))
    assert set(out) == {"client", "internal"}
    client, internal = text_of(out["client"]), text_of(out["internal"])
    assert "INTERNAL" in internal and "INTERNAL" not in client
    assert "Risks and points to watch" in internal and "Risks and points to watch" not in client
    assert "Booked hours" in internal and "Hours" not in client.split("\n") and "Booked" not in client
    assert "overtime" not in client.lower()
    # the shared sections are the same in both
    assert client.split("\nBacklog")[0].split("Draft.")[1] == internal.split("\nBacklog")[0].split("Draft.")[1]
    assert not list((tmp_path / "out").glob("*.checking.docx"))


def test_client_copy_needs_names_list(tmp_path):
    with pytest.raises(ValueError, match="names list"):
        report.build_report(tickets_with(tmp_path), "Acme", "2026-03", tmp_path / "c.docx", copy="client",
                            charts=FakeCharts())


def test_name_in_the_client_name_blocks_export_and_leaves_no_file(tmp_path):
    # The client name is free text from the data that is printed; a staff member's full name in it is a hit.
    def change(rows):
        for r in rows:
            r["client"] = "Anna Meier Consulting"
    t = tickets_with(tmp_path, change)
    with pytest.raises(LeakFound, match="NOT exported") as e:
        report.build_copies(t, "Anna Meier Consulting", "2026-03", tmp_path / "out" / "r.docx", NAMES,
                            charts=FakeCharts())
    assert "Anna" not in str(e.value) and "Meier" not in str(e.value)
    assert not list((tmp_path / "out").glob("*.docx"))


def hours_with_team(tmp_path, team):
    h = tmp_path / "hours_team.csv"
    rows = list(csv.DictReader(open(write_hours(tmp_path, plain_hours(client="Acme")), encoding="utf-8")))
    for r in rows:
        r["team"] = team
    with open(h, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return h


def test_name_as_team_in_hours_blocks_export(tmp_path):
    h = hours_with_team(tmp_path, "Team Zora Quellmatt")
    with pytest.raises(LeakFound, match="internal copy NOT exported"):
        copies(tmp_path, tickets_with(tmp_path), hours=h)
    # the client copy was made first and passed, but must not be left behind on its own
    assert not list((tmp_path / "out").glob("*.docx"))


def test_internal_copy_without_names_still_checks_patterns(tmp_path):
    h = hours_with_team(tmp_path, "Desk zq@example.ch")
    with pytest.raises(LeakFound, match="e-mail address"):
        report.build_report(tickets_with(tmp_path), "Acme", "2026-03", tmp_path / "i.docx", hours_csv=h,
                            charts=FakeCharts())
