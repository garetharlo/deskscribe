"""Tests for the service manager's notes (servicebrief/notes.py) and how they appear in the two report copies.
Made-up names and events only."""
import pytest
from docx import Document

from servicebrief import notes, report
from servicebrief.leakcheck import LeakFound
from servicebrief.notes import NotesError, read_notes
from tests.test_leakcheck import tickets_with
from tests.test_report import FakeCharts

GOOD = """# my own reminder, not shown
Client: Acme
Month: 2026-03

## Major incidents
- 14 Mar: e-mail down for 2 hours after a firewall change (P1).
  Rolled back the same day.
## actions
- Change review now checks firewall rules.
## RISKS
- Two of five 2nd Level staff leave in May.
## Other
"""


def write(tmp_path, text, name="notes.txt"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_reads_points_continuations_and_case(tmp_path):
    n = read_notes(write(tmp_path, GOOD), "Acme", "2026-03")
    assert n == {
        "Major incidents": ["14 Mar: e-mail down for 2 hours after a firewall change (P1). Rolled back the same day."],
        "Actions": ["Change review now checks firewall rules."],
        "Risks": ["Two of five 2nd Level staff leave in May."],
        "Other": [],
    }


def test_missing_headings_mean_none_recorded(tmp_path):
    n = read_notes(write(tmp_path, "Client: Acme\nMonth: 2026-03\n## Actions\n- One action\n"), "Acme", "2026-03")
    assert n["Actions"] == ["One action"] and n["Major incidents"] == n["Risks"] == n["Other"] == []


@pytest.mark.parametrize("text,match", [
    ("Month: 2026-03\n## Actions\n- x\n", "must start with 'Client"),
    ("Client: Acme\n## Actions\n- x\n", "must start with 'Client"),
    ("Client: Other AG\nMonth: 2026-03\n", "notes are for client 'Other AG'"),
    ("Client: Acme\nMonth: 2026-02\n", "notes are for month '2026-02'"),
    ("Client: Acme\nMonth: 2026-03\n## Incidents\n- x\n", "line 3: heading '## Incidents' is not one of"),
    ("Client: Acme\nMonth: 2026-03\n## Actions\n- a\n## Actions\n- b\n", "line 5: heading '## Actions' appears twice"),
    ("Client: Acme\nMonth: 2026-03\nloose text\n## Actions\n", "line 3: text before the first heading"),
    ("Client: Acme\nMonth: 2026-03\n## Actions\nno dash here\n", "line 4: start each point with '- '"),
    ("Client: Acme\nClient: Acme\nMonth: 2026-03\n", "line 2: 'Client:' appears twice"),
])
def test_bad_notes_stop_with_the_line(tmp_path, text, match):
    with pytest.raises(NotesError, match=match):
        read_notes(write(tmp_path, text), "Acme", "2026-03")


@pytest.mark.parametrize("line", ["# Risks", "#Risks", "  Risks", "Risks:", "\tRISKS", "- Risks", "• Risks:",
                                  "  ## Risks", "Major Incidents"])
def test_badly_written_heading_stops_so_risks_never_slip_upwards(tmp_path, line):
    # Found by the Step 7 checker: '# Risks' and an indented 'Risks' put the risk points under Actions, which goes
    # into the client copy.
    text = f"Client: Acme\nMonth: 2026-03\n## Actions\n- fine\n{line}\n- staff leaving in May\n"
    with pytest.raises(NotesError, match="line 5: .* looks like a heading"):
        read_notes(write(tmp_path, text), "Acme", "2026-03")


def test_hash_ticket_number_is_text_not_a_silent_comment(tmp_path):
    with pytest.raises(NotesError, match="line 4: start each point with '- '"):
        read_notes(write(tmp_path, "Client: Acme\nMonth: 2026-03\n## Other\n#4711 caused the outage\n"),
                   "Acme", "2026-03")
    n = read_notes(write(tmp_path, "Client: Acme\nMonth: 2026-03\n## Other\n- #4711 caused the outage\n"),
                   "Acme", "2026-03")
    assert n["Other"] == ["#4711 caused the outage"]


def test_not_utf8_stops(tmp_path):
    p = tmp_path / "n.txt"
    p.write_bytes("Client: Acmé\nMonth: 2026-03\n".encode("cp1252"))
    with pytest.raises(NotesError, match="UTF-8"):
        read_notes(p, "Acme", "2026-03")


def test_template_reads_back_as_all_empty(tmp_path):
    n = read_notes(write(tmp_path, notes.template("Acme", "2026-03")), "Acme", "2026-03")
    assert all(v == [] for v in n.values()) and set(n) == {"Major incidents", "Actions", "Risks", "Other"}


def test_template_command_never_overwrites(tmp_path):
    out = tmp_path / "n.txt"
    notes.main(["--client", "Acme", "--month", "2026-03", "--out", str(out)])
    assert out.read_text(encoding="utf-8").startswith("# Service manager's notes")
    with pytest.raises(SystemExit, match="already exists"):
        notes.main(["--client", "Acme", "--month", "2026-03", "--out", str(out)])


# --------------------------------------------------------------------------------------------- in the report

NAMES = {"Zora Quellmatt"}


def build(tmp_path, notes_text=None):
    p = write(tmp_path, notes_text) if notes_text is not None else None
    return report.build_copies(tickets_with(tmp_path), "Acme", "2026-03", tmp_path / "out" / "r.docx", NAMES,
                               charts=FakeCharts(), notes_path=p)


def paras(path):
    return [(p.style.name, p.text) for p in Document(str(path)).paragraphs]


def section(ps, start, stop):
    texts = [t for _, t in ps]
    return texts[texts.index(start) + 1: texts.index(stop)]


def test_notes_in_both_copies_risks_only_internal(tmp_path):
    out = build(tmp_path, GOOD)
    client, internal = paras(out["client"]), paras(out["internal"])
    c = section(client, "From the service manager", "Volumes")
    assert c == ["Major incidents",
                 "14 Mar: e-mail down for 2 hours after a firewall change (P1). Rolled back the same day.",
                 "Actions", "Change review now checks firewall rules.", "Other", "None recorded."]
    assert section(internal, "From the service manager", "Volumes") == c
    assert not any("leave in May" in t for _, t in client)
    r = section(internal, "Risks and points to watch", "From the standard checks")
    assert r == ["From the service manager", "Two of five 2nd Level staff leave in May."]
    assert ("Heading 2", "Major incidents") in client and ("List Bullet", "Change review now checks firewall rules.") in client


def test_no_notes_file_gives_a_clear_line(tmp_path):
    out = build(tmp_path)
    for copy in ("client", "internal"):
        assert section(paras(out[copy]), "From the service manager", "Volumes") == [report.NO_NOTES]
    assert "From the standard checks" not in [t for _, t in paras(out["internal"])]


def test_empty_template_gives_none_recorded_everywhere(tmp_path):
    out = build(tmp_path, notes.template("Acme", "2026-03"))
    assert section(paras(out["client"]), "From the service manager", "Volumes") == \
        ["Major incidents", "None recorded.", "Actions", "None recorded.", "Other", "None recorded."]
    assert section(paras(out["internal"]), "Risks and points to watch", "From the standard checks") == \
        ["From the service manager", "None recorded."]


def test_name_in_notes_stops_and_names_the_line_not_the_person(tmp_path):
    text = GOOD.replace("Rolled back the same day.", "Rolled back by Zora Quellmatt.")
    with pytest.raises(LeakFound, match="notes file line 7") as e:
        build(tmp_path, text)
    assert "Zora" not in str(e.value) and "Quellmatt" not in str(e.value)
    assert not list((tmp_path / "out").glob("*.docx"))


def test_phone_in_notes_stops_even_in_the_risks_section(tmp_path):
    # Risks never reach the client copy, but the notes are checked as a whole first.
    with pytest.raises(LeakFound, match="phone number"):
        build(tmp_path, GOOD.replace("leave in May.", "leave in May, call 079 123 45 67."))


def test_wrong_month_notes_stop_before_any_file(tmp_path):
    with pytest.raises(NotesError, match="notes are for month"):
        build(tmp_path, GOOD.replace("Month: 2026-03", "Month: 2026-02"))
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").glob("*.docx"))


def test_cli_notes_option(tmp_path, monkeypatch, capsys):
    import sys
    monkeypatch.setitem(sys.modules, "servicebrief.charts", FakeCharts())
    names = write(tmp_path, "Zora Quellmatt\n", "names.txt")
    report.main(["--tickets", str(tickets_with(tmp_path)), "--client", "Acme", "--month", "2026-03",
                 "--out", str(tmp_path / "out" / "r.docx"), "--names", str(names),
                 "--notes", str(write(tmp_path, GOOD))])
    client = capsys.readouterr().out.split()[0]
    assert "Change review now checks firewall rules." in [t for _, t in paras(client)]


# Step 13: German headings
def test_german_headings_are_read_and_risks_stay_risks(tmp_path):
    from servicebrief.notes import read_notes, template
    text = template("Acme AG", "2026-10", "de").replace("## Risiken\n", "## Risiken\n- Ein Risiko.\n")
    text = text.replace("## Massnahmen\n", "## Massnahmen\n- Eine Massnahme.\n")
    p = tmp_path / "n.txt"
    p.write_text(text, encoding="utf-8")
    notes = read_notes(p, "Acme AG", "2026-10")
    assert notes["Risks"] == ["Ein Risiko."]
    assert notes["Actions"] == ["Eine Massnahme."]
    assert "ß" not in text


def test_german_risks_written_as_plain_text_stops(tmp_path):
    import pytest
    from servicebrief.notes import NotesError, read_notes
    p = tmp_path / "n.txt"
    p.write_text("Client: Acme AG\nMonth: 2026-10\n\n## Massnahmen\n- A\nRisiken:\n- B\n", encoding="utf-8")
    with pytest.raises(NotesError, match="looks like a heading"):
        read_notes(p, "Acme AG", "2026-10")
