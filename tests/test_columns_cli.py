"""Step 16: `python -m servicebrief.columns` - match my columns on the command line (made-up exports)."""
from __future__ import annotations

import csv
import json

import pytest

from servicebrief import columns
from servicebrief.ticket_format import COLUMNS, check_file

HEADER = ["number", "Kunde Firma", "category", "subcategory", "assignment_group", "short_description",
          "sys_class_name", "priority", "state", "contact_type", "opened_at", "first_response_at", "resolved_at",
          "closed_at", "reassignment_count", "reopen_count", "made_sla", "u_response_sla_met",
          "u_first_contact_resolution", "assigned_to", "caller_id"]


def _export(path, state="Closed"):
    rows = [
        ["INC1", "Demo AG", "Network", "", "Service Desk", "VPN", "incident", "2 - High", state, "Phone",
         "2026-10-01 08:00:00", "", "2026-10-01 09:00:00", "2026-10-02 09:00:00", "0", "0", "true", "", "",
         "Mia Muster", "Ueli Beispiel"],
        ["INC2", "Demo AG", "Network", "", "Service Desk", "Mail", "incident", "3 - Moderate", "In Progress",
         "email", "2026-10-03 08:00:00", "", "", "", "1", "0", "", "", "", "Mia Muster", "Hans Probe"],
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    return path


class Person:
    """Answers the questions like a person would: by reading the printed question and its numbered options."""

    def __init__(self, picks, texts=()):
        self.picks, self.texts, self.out, self.asked = picks, list(texts), [], []

    def say(self, s=""):
        self.out.append(s)

    def ask(self, prompt):
        if prompt.startswith("Type"):
            return self.texts.pop(0)
        i = max(k for k, line in enumerate(self.out) if line.startswith("Question"))
        title = self.out[i]
        self.asked.append(title)
        options = [line.strip() for line in self.out[i + 1:] if line.strip()[:1].isdigit()]
        for key, want in self.picks:
            if key in title:
                if want == "q":
                    return "q"
                for o in options:
                    if want in o:
                        return o.split(".")[0]
        raise AssertionError(f"no pick for: {title}")


PICKS = [("'company'", "'Kunde Firma'"), ("'Closed-ish'", "closed"), ("no column", "Not in this export")]


def _run(tmp_path, person, *extra, export=None):
    export = export or _export(tmp_path / "export.csv", state="Closed-ish")
    args = ["--export", str(export), "--tool", "servicenow", "--matches", str(tmp_path / "my_columns.json"),
            "--out", str(tmp_path / "tickets.csv"), *extra]
    return columns.main(args, ask=person.ask, say=person.say)


def test_first_run_asks_saves_and_writes_the_common_file(tmp_path):
    p = Person(PICKS)
    assert _run(tmp_path, p) == 0
    assert any("'company'" in a for a in p.asked) and any("'Closed-ish'" in a for a in p.asked)
    saved = json.loads((tmp_path / "my_columns.json").read_text(encoding="utf-8"))
    assert saved["map"] == "servicenow" and saved["columns"] == {"company": "Kunde Firma"}
    assert saved["values"] == {"status": {"Closed-ish": "closed"}}
    assert check_file(tmp_path / "tickets.csv") == []
    with open(tmp_path / "tickets.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == COLUMNS and rows[0]["client"] == "Demo AG" and rows[0]["status"] == "closed"
    names = (tmp_path / "tickets_names.txt").read_text(encoding="utf-8")
    assert "Mia Muster" in names and "Hans Probe" in names


def test_second_run_uses_the_saved_answers_and_asks_nothing(tmp_path):
    assert _run(tmp_path, Person(PICKS)) == 0
    p = Person([])
    assert _run(tmp_path, p) == 0
    assert p.asked == []
    assert any("Using your saved column matches" in line for line in p.out)
    assert any("'company' is read from the column 'Kunde Firma'" in line for line in p.out)


def test_no_questions_mode_lists_and_stops_without_writing(tmp_path):
    p = Person([])
    assert _run(tmp_path, p, "--no-questions") == 2
    assert any("could not be placed" in line for line in p.out)
    assert not (tmp_path / "tickets.csv").exists() and not (tmp_path / "my_columns.json").exists()


def test_q_stops_without_saving(tmp_path):
    p = Person([("'company'", "q")])
    assert _run(tmp_path, p) == 2
    assert not (tmp_path / "my_columns.json").exists() and not (tmp_path / "tickets.csv").exists()


def test_a_wrong_number_is_asked_again(tmp_path):
    p = Person(PICKS)
    answers = iter(["99", "abc"])
    real = p.ask
    p.ask = lambda prompt: next(answers, None) or real(prompt)
    assert _run(tmp_path, p) == 0
    assert sum("Please type a number" in line for line in p.out) == 2


def test_ask_again_keeps_the_old_answers_as_a_copy(tmp_path):
    assert _run(tmp_path, Person(PICKS)) == 0
    p = Person(PICKS)
    assert _run(tmp_path, p, "--ask-again") == 0
    assert p.asked  # asked again
    assert list(tmp_path.glob("my_columns.json.*.bak"))


def test_staff_names_join_the_names_found(tmp_path):
    staff = tmp_path / "staff.txt"
    staff.write_text("Zora Beispiel\n", encoding="utf-8")
    assert _run(tmp_path, Person(PICKS), "--names", str(staff)) == 0
    names = (tmp_path / "tickets_names.txt").read_text(encoding="utf-8")
    assert "Zora Beispiel" in names and "Mia Muster" in names


def test_matches_for_another_tool_stop(tmp_path):
    (tmp_path / "my_columns.json").write_text(json.dumps(
        {"servicebrief_column_matches": 1, "map": "jira", "columns": {}, "fixed": {}, "values": {}}),
        encoding="utf-8")
    p = Person([])
    assert _run(tmp_path, p) == 2
    assert any("are for 'jira'" in line for line in p.out)


def test_a_fitting_export_asks_nothing_and_saves_nothing(tmp_path):
    export = _export(tmp_path / "export.csv")
    with open(export, encoding="utf-8") as f:
        text = f.read().replace("Kunde Firma", "company", 1)
    export.write_text(text, encoding="utf-8")
    p = Person([("no column", "Not in this export")])
    assert _run(tmp_path, p, export=export) == 0
    assert p.asked == [] and not (tmp_path / "my_columns.json").exists()


def test_typing_nothing_at_the_end_stops_plainly(tmp_path):
    def ask(prompt):
        raise EOFError
    out = []
    export = _export(tmp_path / "export.csv", state="Closed-ish")
    rc = columns.main(["--export", str(export), "--tool", "servicenow", "--matches", str(tmp_path / "m.json"),
                       "--out", str(tmp_path / "t.csv")], ask=ask, say=out.append)
    assert rc == 2 and any("no answer typed" in line for line in out)


@pytest.mark.parametrize("bad", ["--tool", "--column-names"])
def test_wrong_choices_are_refused_by_the_command_line(tmp_path, bad):
    with pytest.raises(SystemExit):
        columns.main(["--export", "x", "--tool", "servicenow", "--matches", "m", "--out", "o", bad, "nope"])
