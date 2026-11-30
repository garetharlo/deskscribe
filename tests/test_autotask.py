"""Datto Autotask PSA: made-up exports in the column layout of Autotask's public "Ticket Import" help page, which
its "In Import Template Format" export uses. No real export has been seen."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from urllib.parse import urlencode

import pytest
from openpyxl import Workbook

from servicebrief import columns, page
from servicebrief.readers import mapped, matching
from servicebrief.readers.mapped import ReaderStop, load_map
from servicebrief.ticket_format import COLUMNS, check_file
from tests.test_page import (MONTH, demo_rows, location_run, post_check, request,  # noqa: F401
                             server, sla_files)
from tests.test_page_columns import FORM, post_match, questions_in, run_of

# The system columns as the help page writes them, "*" and bracketed notes included.
HEADER = [
    "External (Legacy) Ticket ID", "Autotask Ticket Number (updates only)", "Title*", "Description",
    "Tags (separate with | )", "Organization*", "Location", "Contact", "Status*", "Priority*", "Source*",
    "Estimated Hours", "Primary Resource [required if no Queue]", "Role",
    "Queue [required if no Primary Resource]", "Ticket Type*", "Ticket Category", "Issue Type", "Sub-Issue Type",
    "Service Level Agreement", "Create Date/Time", "Created By Resource", "Created By Contact",
    "Complete Date/Time", "Due Date/Time*", "First Response Date/Time", "First Response Initiating Resource",
    "Resolution", "Completed By",
]
# The same without the markers: whether a real export carries them is not known.
BARE = [re.sub(r"\*$| \(updates only\)$| \[required if no [A-Za-z ]+\]$", "", h) for h in HEADER]
PERSONS = ["Contact", "Primary Resource [required if no Queue]", "Created By Resource", "Created By Contact",
           "First Response Initiating Resource", "Completed By"]
US = "%m/%d/%Y %I:%M %p"


def ticket(n, **kw):
    t = {
        "Autotask Ticket Number (updates only)": f"T20261001.{n:04d}", "Title*": "Printer offline",
        "Description": "Spoke to Nora Freitext about it", "Organization*": "Muster Handel GmbH",
        "Status*": "Complete", "Priority*": "High", "Source*": "Phone", "Ticket Type*": "Incident",
        "Issue Type": "Hardware", "Sub-Issue Type": "Printer",
        "Queue [required if no Primary Resource]": "Service Desk", "Service Level Agreement": "Gold",
        "Create Date/Time": "2026-10-05 08:00:00", "Complete Date/Time": "2026-10-05 09:30:00",
        "Due Date/Time*": "2026-10-06 08:00:00", "First Response Date/Time": "2026-10-05 08:15:00",
        "Contact": "Carla Kontakt", "Primary Resource [required if no Queue]": "Probe, Peter",
        "Created By Resource": "Rita Anlage", "Created By Contact": "Klaus Melder",
        "First Response Initiating Resource": "Frida Erst", "Completed By": "Emil Fertig",
        "Resolution": "Restarted, told Rudi Freitext", "Role": "Technician",
    }
    t.update(kw)
    return [t.get(h, "") for h in HEADER]


def write_csv(path, rows, header=HEADER):
    out = io.StringIO(newline="")
    w = csv.writer(out)
    w.writerow(header)
    w.writerows(rows)
    path.write_bytes(out.getvalue().encode("utf-8"))
    return path


def with_values(**extra):
    """The map with the site's own priority, status and source answered, as "match my columns" would."""
    m = matching.new_matches("autotask")
    m["values"] = {"priority": {"High": "P2", "Low": "P4"}, "status": {"Complete": "closed", "New": "open"},
                   "channel": {"Phone": "phone"}, **extra}
    return matching.effective(load_map("autotask"), m)


TWO = [ticket(1), ticket(2, **{"Status*": "New", "Priority*": "Low", "Complete Date/Time": "",
                               "Ticket Type*": "Service Request", "Source*": "", "Completed By": ""})]


def test_map_uses_only_documented_headers_and_values():
    m = load_map("autotask")
    used = {*m["columns"].values(), *m["dates"].values(), m["client"]["column"], *m["person_columns"],
            *(s["column"] for s in m["values"].values())}
    assert used <= set(HEADER) and m["person_columns"] == PERSONS
    assert set(m["header_also"]) <= used and all(BARE[HEADER.index(k)] == v for k, v in m["header_also"].items())
    assert set(m["values"]["type"]["map"]) == {"Service Request", "Incident", "Problem", "Change Request"}
    assert [m["values"][t]["map"] for t in ("priority", "status", "channel")] == [{}, {}, {}]
    assert not {"Description", "Resolution", "First Response Date/Time", "Service Level Agreement"} & used
    assert not mapped.has_map("autotask_de")


@pytest.mark.parametrize("header", [HEADER, BARE], ids=["with-markers", "without-markers"])
def test_both_header_forms_read(tmp_path, header):
    path = write_csv(tmp_path / "a.csv", TWO, header)
    rows, rejects, names, notes = mapped.read(path, "autotask", mapping=with_values())
    assert rejects == [] and len(rows) == 2
    first, second = rows
    assert first == {**{c: "" for c in COLUMNS}, "ticket_id": "T20261001.0001", "client": "Muster Handel GmbH",
                     "type": "incident", "priority": "P2", "status": "closed", "channel": "phone",
                     "category": "Hardware", "subcategory": "Printer", "assignment_group": "Service Desk",
                     "short_description": "Printer offline", "opened_at": "2026-10-05 08:00:00",
                     "resolved_at": "2026-10-05 09:30:00"}  # first response, closed time and SLA flags stay blank
    assert (second["type"], second["channel"], second["resolved_at"]) == ("request", "", "")
    assert names == {"Carla Kontakt", "Probe, Peter", "Rita Anlage", "Klaus Melder", "Frida Erst", "Emil Fertig"}
    assert any("untested with a real export" in n for n in notes)
    assert any(n.startswith("first_response_at: 'First Response Date/Time' is not used") for n in notes)
    for target in ("sla_response_met", "sla_resolution_met", "closed_at"):
        assert f"{target}: not in this export, shown as 'not provided'" in notes


@pytest.mark.parametrize("header", [HEADER, BARE], ids=["with-markers", "without-markers"])
@pytest.mark.parametrize("dates", ["text", "cells"])
def test_xlsx_gives_the_same_as_csv(tmp_path, header, dates):
    expected = mapped.read(write_csv(tmp_path / "a.csv", TWO), "autotask", mapping=with_values())
    book = Workbook()
    sheet = book.active
    sheet.append(header)
    for r in TWO:
        sheet.append([datetime.strptime(v, "%Y-%m-%d %H:%M:%S") if dates == "cells" and v and "Date/Time" in h
                      else (v or None) for h, v in zip(HEADER, r)])
    path = tmp_path / "a.xlsx"
    book.save(path)
    assert matching.questions(path, load_map("autotask"), _answers()) == []
    rows, rejects, names, _ = mapped.read(path, "autotask", mapping=with_values())
    assert (rows, rejects, names) == expected[:3]


def _answers():
    m = matching.new_matches("autotask")
    m["values"] = {"priority": {"High": "P2", "Low": "P4"}, "status": {"Complete": "closed", "New": "open"},
                   "channel": {"Phone": "phone"}}
    return m


def test_site_values_are_asked_never_guessed(tmp_path):
    path = write_csv(tmp_path / "a.csv", [ticket(1), ticket(2, **{"Ticket Type*": "Alert"})], BARE)
    with pytest.raises(ReaderStop) as stop:
        mapped.read(path, "autotask")
    for words in ("Priority* -> priority", "Status* -> status", "Source* -> channel", "Ticket Type* -> type"):
        assert words in str(stop.value)
    qs = {q.id: [c for c, _ in q.options] for q in matching.questions(path, load_map("autotask"))}
    assert set(qs) == {"val:type:Alert", "val:priority:High", "val:status:Complete", "val:channel:Phone"}
    assert qs["val:type:Alert"] == ["incident", "request", "change", "problem"]  # no meaning is preselected
    assert qs["val:priority:High"] == ["P1", "P2", "P3", "P4"]


@pytest.mark.parametrize("fmt", [US, "%d/%m/%Y %I:%M %p"], ids=["month-first", "day-first"])
def test_date_order_is_asked_when_both_fit(tmp_path, fmt):
    row = ticket(1, **{"Create Date/Time": datetime(2026, 10, 5, 8).strftime(fmt),
                       "Complete Date/Time": datetime(2026, 10, 5, 20).strftime(fmt)})
    path = write_csv(tmp_path / "a.csv", [row])
    qs = matching.questions(path, load_map("autotask"))
    assert [q.id for q in qs] == ["date"]
    assert {c for c, _ in qs[0].options} == {US, "%d/%m/%Y %I:%M %p"}
    m = _answers()
    m["date_format"] = fmt
    rows, _, _, _ = mapped.read(path, "autotask", mapping=matching.effective(load_map("autotask"), m))
    assert (rows[0]["opened_at"], rows[0]["resolved_at"]) == ("2026-10-05 08:00:00", "2026-10-05 20:00:00")


def test_a_column_under_the_documented_name_wins_over_the_other_spelling(tmp_path):
    # a user-defined field (after the system columns) may well be called "Priority"
    path = write_csv(tmp_path / "a.csv", [ticket(1) + ["site's own"]], HEADER + ["Priority"])
    rows, _, _, _ = mapped.read(path, "autotask", mapping=with_values())
    assert rows[0]["priority"] == "P2"
    twice = write_csv(tmp_path / "b.csv", [ticket(1) + ["site's own"]], BARE + ["Priority"])
    with pytest.raises(ReaderStop, match="more than once"):
        mapped.read(twice, "autotask", mapping=with_values())


def test_reopened_ticket_with_a_complete_time_stops(tmp_path):
    path = write_csv(tmp_path / "a.csv", [ticket(1, **{"Status*": "New"})])
    with pytest.raises(ReaderStop, match="'resolved_at' is filled"):
        mapped.read(path, "autotask", mapping=with_values())


class Person:
    PICKS = {"'High'": "P2", "'Low'": "P4", "'Complete'": "closed", "'New'": "open", "'Phone'": "phone"}

    def __init__(self):
        self.out = []

    def say(self, s=""):
        self.out.append(s)

    def ask(self, prompt):
        i = max(k for k, line in enumerate(self.out) if line.startswith("Question"))
        want = next(v for k, v in self.PICKS.items() if k in self.out[i])
        words = matching.VALUE_WORDS["priority" if want[0] == "P" else "channel" if want == "phone"
                                     else "status"][want]
        return next(o.split(".")[0].strip() for o in self.out[i + 1:] if o.strip().endswith(f". {words}"))


def test_command_line(tmp_path, capsys):
    path = write_csv(tmp_path / "a.csv", TWO)
    args = ["--export", str(path), "--tool", "autotask", "--matches", str(tmp_path / "m.json"), "--out",
            str(tmp_path / "t.csv")]
    p = Person()
    assert columns.main(args, ask=p.ask, say=p.say) == 0, p.out
    assert "Datto Autotask PSA (untested with a real export)" in p.out[0]
    assert check_file(tmp_path / "t.csv") == []
    assert "Carla Kontakt" in (tmp_path / "t_names.txt").read_text(encoding="utf-8")
    assert "Freitext" not in (tmp_path / "t_names.txt").read_text(encoding="utf-8")
    assert "Kontakt" not in (tmp_path / "t.csv").read_text(encoding="utf-8")
    assert json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))["values"]["priority"]["High"] == "P2"

    p = Person()
    assert columns.main(args + ["--column-names", "de"], ask=p.ask, say=p.say) == 2
    assert "only read with English column names" in p.out[-1]
    with pytest.raises(SystemExit):
        columns.main(["--help"])
    assert "untested with a real export" in " ".join(capsys.readouterr().out.split())


# ---------------------------------------------------------------------------------------------------------------
# The page

PRIORITY = {"P1": "Critical", "P2": "High", "P3": "Medium", "P4": "Low"}
STATUS = {"open": "New", "in_progress": "In Progress", "on_hold": "Waiting Customer", "resolved": "Complete",
          "closed": "Complete", "cancelled": "Cancelled"}
TYPE = {"incident": "Incident", "request": "Service Request", "change": "Change Request", "problem": "Problem"}
SOURCE = {"phone": "Phone", "email": "Email", "portal": "Client Portal", "chat": "Chat", "walk-in": "In Person",
          "monitoring": "Monitoring Alert", "other": "Other", "": ""}
MEANS = {**{v: k for k, v in PRIORITY.items()}, **{v: k for k, v in SOURCE.items()}, "New": "open",
         "In Progress": "in_progress", "Waiting Customer": "on_hold", "Complete": "closed", "Cancelled": "cancelled"}


def demo_export(tmp_path, rows):
    """The demo tickets in the Autotask layout, with month-first 12-hour times."""
    def when(v):
        return datetime.strptime(v, "%Y-%m-%d %H:%M:%S").strftime(US) if v else ""

    out = []
    for n, r in enumerate(rows):
        done = r["status"] in ("resolved", "closed")
        out.append(ticket(n, **{
            "Autotask Ticket Number (updates only)": r["ticket_id"], "Title*": r["short_description"],
            "Organization*": r["client"], "Status*": STATUS[r["status"]], "Priority*": PRIORITY[r["priority"]],
            "Source*": SOURCE[r["channel"]], "Ticket Type*": TYPE[r["type"]], "Issue Type": r["category"],
            "Sub-Issue Type": r["subcategory"], "Queue [required if no Primary Resource]": r["assignment_group"],
            "Create Date/Time": when(r["opened_at"]), "Complete Date/Time": when(r["resolved_at"]) if done else "",
            "First Response Date/Time": ""}))
    return write_csv(tmp_path / "autotask.csv", out).read_bytes()


def test_page_full_run(server, tmp_path, demo_rows):
    assert "Datto Autotask PSA (untested with a real export)" in request(server, "GET", "/")[2]
    fields = {"tool": "autotask", "export_lang": "en", "month": MONTH, "language": "de", "commentary": "rules"}
    resp = post_check(server, fields, [("export", "e.csv", demo_export(tmp_path, demo_rows))] + sla_files())
    for _ in range(4):
        if resp[0] != 200 or "match your columns" not in resp[2]:
            break
        run_id = run_of(resp[2])
        answers = []
        for legend, opts in questions_in(resp[2]):
            values = [v for v, _ in opts]
            answers.append(US if US in values else MEANS[re.search(r"What does '(.*?)' mean", legend).group(1)])
        resp = post_match(server, run_id, answers)
    assert resp[0] == 303, resp[2]
    run_id = location_run(resp)
    s2 = request(server, "GET", f"/run/{run_id}")
    assert "untested with a real export" in s2[2]
    run = server.work / run_id
    names = (run / "inputs" / "names_for_leak_check.txt").read_text(encoding="utf-8")
    assert "Carla Kontakt" in names and "Probe, Peter" in names and "Freitext" not in names
    done = request(server, "POST", f"/make/{run_id}",
                   urlencode({"token": server.token, "client": ["0", "1"]}, doseq=True).encode(), FORM)
    assert done[0] == 303, done[2]
    state = page.read_state(run)
    assert [r["problem"] for r in state["rows"]] == ["", ""], state["rows"]


def test_page_german_column_names_and_wrong_tool(server, tmp_path):
    data = write_csv(tmp_path / "a.csv", TWO).read_bytes()
    resp = post_check(server, {"tool": "autotask", "export_lang": "de", "month": MONTH}, [("export", "e.csv", data)])
    assert "only read with English column names" in resp[2] and "No map for" not in resp[2]
    resp = post_check(server, {"tool": "zendesk", "month": MONTH}, [("export", "e.csv", data)])
    text = resp[2].replace("&quot;", '"').replace("&#x27;", "'")
    assert 'choose "Datto Autotask PSA (untested with a real export)" and "English"' in text
    # a file that fits nothing is not said to fit the German Autotask map that does not exist
    assert not page._columns_fit(tmp_path / "a.csv", "autotask", "de")
    resp = post_check(server, {"tool": "autotask", "month": MONTH}, [("export", "e.csv", b"a,b\n1,2\n")])
    assert "do not fit any of the six tools" in resp[2]
