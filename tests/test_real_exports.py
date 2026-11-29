"""Step 16: the maps against real or realistic exports, found in public sources.

- ServiceNow: a 52-incident sample of the real UCI 498 log (tests/data/real/servicenow_uci498_sample.csv, CC BY 4.0;
  one row per incident = its last event; '?' written as empty). Column names are ServiceNow field names, as its CSV
  export writes them.
- Zendesk: the column names of Zendesk's own help article on CSV export (4408886165402), with made-up rows.
- Jira: SLA columns as Jira's CSV export writes them (time left like "-671:36", not "Met"/"Breached"), and the
  instance date form with a four-digit year ("12/Aug/2016 3:06 AM"), made-up rows.
- ServiceNow CSV is Windows-1252 by default (ServiceNow docs): a made-up export in that encoding.
- Freshservice: the ticket sources its API lists.

"""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from servicebrief.readers import mapped, matching
from servicebrief.readers.mapped import ReaderStop

UCI = Path(__file__).parent / "data" / "real" / "servicenow_uci498_sample.csv"


def _write(path: Path, header: list[str], rows: list[dict], encoding: str = "utf-8", delimiter: str = ",") -> Path:
    with open(path, "w", newline="", encoding=encoding) as f:
        w = csv.DictWriter(f, fieldnames=header, delimiter=delimiter)
        w.writeheader()
        for r in rows:
            w.writerow({h: r.get(h, "") for h in header})
    return path


def _answer_all(path, base, matches, choose) -> list[str]:
    """Answer rounds with choose(question) -> (code, text); returns the question ids asked."""
    asked = []
    for _ in range(6):
        qs = matching.questions(path, base, matches)
        if not qs:
            return asked
        for q in qs:
            asked.append(q.id)
            matching.answer(matches, q, *choose(q))
    raise AssertionError("questions never ended")


# --------------------------------------------------------------------------------------------- ServiceNow (UCI 498)

def _uci_choice(q, closed="stop"):
    codes = [c for c, _ in q.options]
    if q.id == "closed_no_resolved":
        return closed, ""
    if q.id == "col:company":
        return "fixed_client", "UCI 498"
    if q.id == "col:sys_class_name":
        return "fixed:incident", ""
    if q.id == "col:state":
        return "col:incident_state", ""
    if q.id.startswith("col:"):
        return "none", ""
    if q.id == "date":
        return codes[0], ""
    if q.id == "val:channel:IVR":
        return "phone", ""
    if q.id == "val:channel:Direct opening":
        return "walk-in", ""
    raise AssertionError(f"unexpected question {q.id}: {q.title}")


def test_uci498_sample_asks_what_a_real_servicenow_export_lacks():
    """The real export has no client, type or our custom SLA/FCR columns, and calls the status incident_state."""
    base = mapped.load_map("servicenow")
    qs = matching.questions(UCI, base, matching.new_matches("servicenow"))
    assert {q.id for q in qs} == {"col:company", "col:short_description", "col:first_response_at",
                                  "col:sys_class_name", "col:state", "col:u_response_sla_met",
                                  "col:u_first_contact_resolution"}
    state = next(q for q in qs if q.id == "col:state")
    assert state.options[0][0] == "col:incident_state"  # the close name is offered first, not chosen
    assert "looks close" in state.options[0][1]


def test_uci498_sample_dates_are_day_first_and_only_that_is_offered():
    base = mapped.load_map("servicenow")
    matches = matching.new_matches("servicenow")
    for q in matching.questions(UCI, base, matches):
        matching.answer(matches, q, *_uci_choice(q))
    qs = matching.questions(UCI, base, matches)
    assert [q.id for q in qs] == ["date"]
    assert [c for c, _ in qs[0].options] == ["%d/%m/%Y %H:%M"]  # 29/2/2016: day first, no other reading fits


def test_uci498_sample_values_only_the_unknown_channels_are_asked():
    """Phone, Email and Self service (real ServiceNow spellings) are now in the map; IVR and Direct opening are asked."""
    base = mapped.load_map("servicenow")
    matches = matching.new_matches("servicenow")
    asked = _answer_all(UCI, base, matches, _uci_choice)
    assert [a for a in asked if a.startswith("val:")] == ["val:channel:Direct opening", "val:channel:IVR"]
    assert asked[-1] == "closed_no_resolved"  # asked once the values are in place


def test_uci498_sample_closed_without_resolved_time_used_when_chosen():
    """The person may choose to use the closed time: all 52 read, with a note counting the 5."""
    base = mapped.load_map("servicenow")
    matches = matching.new_matches("servicenow")
    _answer_all(UCI, base, matches, lambda q: _uci_choice(q, "use_closed"))
    assert matches["resolved_from_closed"] is True
    rows, rejects, _, notes = mapped.read(UCI, "servicenow", mapping=matching.effective(base, matches))
    assert len(rows) == 52 and rejects == []
    assert any("5 resolved or closed ticket(s) had no resolved time" in n for n in notes)
    fixed = [r for r in rows if r["ticket_id"] == "INC0011894"][0]
    assert fixed["resolved_at"] == fixed["closed_at"] != ""
    assert any("closed time is used" in line for line in matching.describe(matches))


def test_uci498_sample_stops_on_closed_tickets_without_a_resolved_time():
    """Real data: 5 of the 52 closed incidents have no resolved time. Chosen "stop": the reader names them."""
    base = mapped.load_map("servicenow")
    matches = matching.new_matches("servicenow")
    _answer_all(UCI, base, matches, _uci_choice)
    m = matching.effective(base, matches)
    with pytest.raises(ReaderStop) as e:
        mapped.read(UCI, "servicenow", mapping=m)
    assert "5 row(s) do not fit" in str(e.value) and "'resolved_at' is blank" in str(e.value)
    rows, rejects, names, notes = mapped.read(UCI, "servicenow", mapping=m, allow_rejects=True)
    assert len(rows) == 47 and len(rejects) == 5
    assert {r["client"] for r in rows} == {"UCI 498"} and {r["type"] for r in rows} == {"incident"}
    assert {r["channel"] for r in rows} <= {"phone", "email", "portal", "walk-in"}
    assert {r["priority"] for r in rows} <= {"P1", "P2", "P3", "P4"}
    assert any(n.startswith("Caller ") for n in names)  # person columns still go to the leak check
    assert any("sla_response_met: not in this export" in n for n in notes)


def test_servicenow_csv_in_windows_encoding_reads(tmp_path):
    """ServiceNow writes CSV as Windows-1252 by default: the map tries UTF-8 first, then Windows-1252."""
    base = mapped.load_map("servicenow")
    header = [c for c, _ in matching._slots(base)]
    row = {"number": "INC0010001", "company": "Zürich Demo AG", "category": "Störung", "subcategory": "",
           "assignment_group": "Service Desk", "short_description": "Drucker geht nicht",
           "sys_class_name": "incident", "priority": "3 - Moderate", "state": "Closed", "contact_type": "Phone",
           "opened_at": "2026-10-01 08:00:00", "first_response_at": "2026-10-01 08:10:00",
           "resolved_at": "2026-10-01 09:00:00", "closed_at": "2026-10-02 09:00:00", "reassignment_count": "0",
           "reopen_count": "0", "made_sla": "true", "u_response_sla_met": "true",
           "u_first_contact_resolution": "false", "assigned_to": "Mia Muster", "caller_id": "Ueli Beispiel"}
    p = _write(tmp_path / "incident.csv", list(dict.fromkeys(header)), [row], encoding="cp1252")
    assert matching.questions(p, base) == []
    rows, _, names, _ = mapped.read(p, "servicenow")
    assert rows[0]["client"] == "Zürich Demo AG" and rows[0]["category"] == "Störung"
    assert names == {"Mia Muster", "Ueli Beispiel"}


# --------------------------------------------------------------------------------------------- Zendesk

ZENDESK_HELP_COLUMNS = [  # Zendesk help article 4408886165402, in its order
    "ID", "Requester", "Requester ID", "Requester external id", "Requester email", "Requester domain", "Submitter",
    "Assignee", "Group", "Subject", "Tags", "Status", "Priority", "Via", "Ticket type", "Created at", "Updated at",
    "Assigned at", "Organization", "Due date", "Initially assigned at", "Solved at", "Resolution time",
    "Satisfaction Score", "Group stations", "Assignee stations", "Reopens", "Replies", "First reply time in minutes",
    "First reply time in minutes within business hours", "First resolution time in minutes",
    "First resolution time in minutes within business hours", "Full resolution time in minutes",
    "Full resolution time in minutes within business hours", "Agent wait time in minutes",
    "Agent wait time in minutes within business hours", "Requester wait time in minutes",
    "Requester wait time in minutes within business hours", "On hold time in minutes",
    "On hold time in minutes within business hours"]


def _zendesk_rows(case):
    def c(v):
        return v.capitalize() if case == "title" else v
    return [
        {"ID": "101", "Requester": "Mia Muster", "Requester email": "mia@demo.example", "Assignee": "Ueli Beispiel",
         "Group": "Service Desk", "Subject": "VPN", "Tags": "fcr", "Status": c("solved"), "Priority": c("normal"),
         "Via": "Email", "Ticket type": c("incident"), "Created at": "2026-10-01 08:00:00 +0200",
         "Organization": "Demo AG", "Solved at": "2026-10-01 09:00:00 +0200", "Group stations": "1",
         "Reopens": "0", "First reply time in minutes": "12"},
        {"ID": "102", "Requester": "Hans Probe", "Requester email": "hans@demo.example", "Group": "Service Desk",
         "Subject": "Laptop", "Status": c("open"), "Priority": c("high"), "Via": "Web form",
         "Ticket type": c("question"), "Created at": "2026-10-30 08:00:00 +0100", "Organization": "Demo AG",
         "Group stations": "2", "Reopens": "0"},
    ]


@pytest.mark.parametrize("case", ["lower", "title"])
def test_zendesk_help_article_columns_read_without_questions(tmp_path, case):
    """The corrected map ('ID', 'Ticket type') fits the documented header; both spellings of the values read."""
    p = _write(tmp_path / "zd.csv", ZENDESK_HELP_COLUMNS, _zendesk_rows(case))
    base = mapped.load_map("zendesk")
    assert matching.questions(p, base) == []
    rows, rejects, names, _ = mapped.read(p, "zendesk")
    assert [r["status"] for r in rows] == ["resolved", "in_progress"]
    assert [r["type"] for r in rows] == ["incident", "request"]
    assert rows[0]["channel"] == "email" and rows[1]["reassignment_count"] == "1"
    assert {"Mia Muster", "Ueli Beispiel", "mia@demo.example"} <= names


def test_zendesk_times_in_utc_are_asked_about(tmp_path):
    """Zendesk exports times in the account's time zone; an account set to UTC is asked about, never accepted."""
    rows = _zendesk_rows("lower")
    for r in rows:
        r["Created at"] = r["Created at"][:19] + " +0000"
        r["Solved at"] = r["Solved at"][:19] + " +0000" if r.get("Solved at") else ""
    p = _write(tmp_path / "zd.csv", ZENDESK_HELP_COLUMNS, rows)
    qs = matching.questions(p, mapped.load_map("zendesk"))
    assert [q.id for q in qs] == ["offset:+0000"] and "UTC" in qs[0].title


# --------------------------------------------------------------------------------------------- Jira

JIRA_HEADER = ["Summary", "Issue key", "Issue id", "Issue Type", "Status", "Priority", "Assignee", "Reporter",
               "Created", "Updated", "Resolved", "Component/s", "Custom field (Request Type)",
               "Custom field (Organizations)", "Custom field (Time to resolution)",
               "Custom field (Time to first response)", "Labels", "Labels"]


def _jira_rows(n, sla):
    out = []
    for i in range(n):
        out.append(["Printer", f"SD-{i + 1}", str(1000 + i), "Incident", "Resolved", "Medium", "Mia Muster",
                    "Ueli Beispiel", f"{i % 28 + 1:02d}/Oct/2026 9:0{i % 10} AM", "", f"{i % 28 + 1:02d}/Oct/2026 "
                    f"11:0{i % 10} AM", "Hardware", "Get IT help", "Demo AG", sla(i), sla(i + 7), "fcr", ""])
    return out


def _jira_file(tmp_path, n, sla):
    p = tmp_path / "jira.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(JIRA_HEADER)
        w.writerows(_jira_rows(n, sla))
    return p


def test_jira_four_digit_year_dates_read(tmp_path):
    """Jira follows the instance's date form; '01/Oct/2026 9:00 AM' (four-digit year) now reads."""
    p = _jira_file(tmp_path, 3, lambda i: "Met")
    rows, _, _, _ = mapped.read(p, "jira")
    assert rows[0]["opened_at"] == "2026-10-01 09:00:00"


def test_jira_sla_time_left_values_are_asked_not_guessed(tmp_path):
    """A few SLA cells like '-671:36': each is asked, with a way to leave the column out."""
    p = _jira_file(tmp_path, 4, lambda i: f"{'-' if i % 2 else ''}{i * 7}:3{i % 10}")
    base = mapped.load_map("jira")
    matches = matching.new_matches("jira")
    qs = matching.questions(p, base, matches)
    vals = [q for q in qs if q.id.startswith("val:sla_resolution_met:")]
    assert vals and all("drop_column" in [c for c, _ in q.options] for q in vals)
    for q in qs:
        matching.answer(matches, q, "drop_column")
    assert matching.questions(p, base, matches) == []
    rows, _, _, notes = mapped.read(p, "jira", mapping=matching.effective(base, matches))
    assert {r["sla_resolution_met"] for r in rows} == {""}
    assert any("sla_resolution_met: not in this export" in n for n in notes)


def test_jira_sla_column_with_many_time_values_asks_for_another_column(tmp_path):
    """Many different time-left values: the column is plainly not 'met / not met', so the column itself is asked."""
    p = _jira_file(tmp_path, 30, lambda i: f"-{i * 13}:{i % 60:02d}")
    qs = matching.questions(p, mapped.load_map("jira"))
    col_qs = [q for q in qs if q.id.startswith("col:Custom field (Time to")]
    assert len(col_qs) == 2 and all("different values" in q.title for q in col_qs)
    assert all("none" in [c for c, _ in q.options] for q in col_qs)


# --------------------------------------------------------------------------------------------- Freshservice

@pytest.mark.parametrize("source,channel", [("Feedback widget", "portal"), ("MS Teams", "chat"),
                                            ("AWS Cloudwatch", "monitoring"), ("Employee Onboarding", "other")])
def test_freshservice_api_sources_are_in_the_map(source, channel):
    assert mapped.load_map("freshservice")["values"]["channel"]["map"][source] == channel


# --------------------------------------------------------------------------------------------- Jira Cloud trial (Step 17)
# tests/data/real/jira_cloud_trial_sample.csv: a real "CSV - all fields" export from a free Jira Service Management
# trial (26 Nov 2026), 9 made-up tickets; the only change is the account owner's name and id replaced.

JIRA_TRIAL = Path(__file__).parent / "data" / "real" / "jira_cloud_trial_sample.csv"


def _trial_choice(q):
    codes = [c for c, _ in q.options]
    if q.id == "val:priority:Lowest":
        return "P4", ""  # asked, never guessed: the person says what their lowest priority means
    for pick in ("none", "drop_column", "use_closed"):
        if pick in codes:
            return pick, ""
    raise AssertionError(f"unexpected question {q.id}")


def test_jira_trial_export_asks_only_what_it_lacks():
    """Real Jira Cloud: no Component/s or Labels column when none are used; SLA columns hold clock times; a new site
    has no resolutions, so finished tickets have no Resolved date. Types and statuses need no question;
    'Lowest' priority is asked (our scale stops at P4)."""
    base, m = mapped.load_map("jira"), matching.new_matches("jira")
    asked = _answer_all(JIRA_TRIAL, base, m, _trial_choice)
    assert asked == ["col:Component/s", "col:Labels", "val:priority:Lowest", "val:sla_resolution_met:12:00",
                     "val:sla_response_met:12:00", "closed_no_resolved"]
    rows, rejects, names, notes = mapped.read(JIRA_TRIAL, "jira", mapping=matching.effective(base, m))
    got = {r["ticket_id"]: (r["client"], r["type"], r["priority"], r["status"], r["resolved_at"]) for r in rows}
    assert got == {
        "IT-1": ("Demo AG", "request", "P2", "resolved", "2026-11-26 18:58:00"),
        "IT-2": ("Demo AG", "incident", "P1", "resolved", "2026-11-26 18:58:00"),
        "IT-3": ("Muster GmbH", "incident", "P3", "in_progress", ""),
        "IT-4": ("Demo AG", "request", "P3", "cancelled", ""),
        "IT-5": ("Muster GmbH", "incident", "P2", "on_hold", ""),
        "IT-6": ("Demo AG", "request", "P4", "on_hold", ""),
        "IT-7": ("Muster GmbH", "request", "P3", "resolved", "2026-11-26 18:58:00"),
        "IT-8": ("Demo AG", "incident", "P4", "open", ""),
        "IT-9": ("Muster GmbH", "incident", "P3", "open", ""),
    }
    assert rejects == [] and names == {"Demo Agent"}
    assert any("3 resolved or closed ticket(s) had no resolved time" in n for n in notes)


def test_jira_trial_sla_clock_times_get_one_plain_question():
    qs = matching.questions(JIRA_TRIAL, mapped.load_map("jira"), _past_columns())
    sla = [q for q in qs if q.id.startswith("val:sla_")]
    assert len(sla) == 2
    assert all([c for c, _ in q.options] == ["drop_column"] and "not 'met' or 'breached'" in q.title for q in sla)


def test_jira_trial_stops_on_finished_tickets_without_resolved_date_unless_chosen():
    base, m = mapped.load_map("jira"), _past_columns()
    for q in matching.questions(JIRA_TRIAL, base, m):
        matching.answer(m, q, "P4" if q.id == "val:priority:Lowest" else "drop_column")
    q = matching.questions(JIRA_TRIAL, base, m)[0]
    assert q.id == "closed_no_resolved" and "'Status category changed'" in q.title and "3 ticket(s)" in q.title
    matching.answer(m, q, "stop")
    with pytest.raises(ReaderStop, match="IT-1: status is 'resolved' but 'resolved_at' is blank"):
        mapped.read(JIRA_TRIAL, "jira", mapping=matching.effective(base, m))


def test_jira_done_time_never_used_for_open_tickets(tmp_path):
    rows = list(csv.reader(open(JIRA_TRIAL, encoding="utf-8")))
    p = tmp_path / "j.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    base, m = mapped.load_map("jira"), _past_columns()
    for q in matching.questions(p, base, m):
        matching.answer(m, q, "P4" if q.id == "val:priority:Lowest" else "drop_column")
    m["resolved_from_closed"] = True
    got, _, _, _ = mapped.read(p, "jira", mapping=matching.effective(base, m))
    assert all(r["resolved_at"] == "" for r in got if r["status"] not in ("resolved", "closed"))
    assert all(r["closed_at"] == "" for r in got)  # the done time is never written as a closed time


def test_jira_more_person_columns_are_optional():
    m = mapped.load_map("jira")
    assert "Creator" in m["more_person_columns"] and "Creator" not in m["person_columns"]


def _past_columns():
    """The first round answered: no category column, no labels column."""
    base, m = mapped.load_map("jira"), matching.new_matches("jira")
    for q in matching.questions(JIRA_TRIAL, base, m):
        assert q.id.startswith("col:")
        matching.answer(m, q, "none")
    return m


# --------------------------------------------------------------------------------------------- ServiceNow PDI (Step 17)
# A free ServiceNow developer instance (26 Nov 2026), list export of its 67 demo incidents (ServiceNow's own made-up
# data): the values below are written exactly as that export wrote them. The file itself was not kept.

SN_PDI_HEADER = ["company", "number", "category", "subcategory", "assignment_group", "short_description", "opened_at",
                 "resolved_at", "closed_at", "sys_class_name", "priority", "state", "contact_type",
                 "reassignment_count", "reopen_count", "made_sla", "assigned_to", "caller_id"]


def _pdi_row(**over):
    r = {"company": "ACME North America", "number": "INC0000035", "category": "Inquiry", "subcategory": "",
         "assignment_group": "Service Desk", "short_description": "Reset my password",
         "opened_at": "2026-08-13 17:32:47", "resolved_at": "2026-08-14 11:56:13", "closed_at": "2026-08-16 17:33:33",
         "sys_class_name": "Incident", "priority": "4 - Low", "state": "Closed", "contact_type": "Phone",
         "reassignment_count": "2", "reopen_count": "", "made_sla": "false", "assigned_to": "Luke Wilson",
         "caller_id": "Natasha Ingram"}
    r.update(over)
    return r


def _pdi_file(tmp_path, rows):
    p = tmp_path / "incident.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SN_PDI_HEADER, quoting=csv.QUOTE_ALL)
        w.writeheader()
        w.writerows(rows)
    return p


def test_servicenow_instance_display_values_read():
    """'Incident' (the label, not 'incident'), 'Self-service' and 'Walk-in' are in the map; '5 - Planning' is not
    (asked once, never guessed)."""
    m = mapped.load_map("servicenow")["values"]
    assert m["type"]["map"]["Incident"] == "incident"
    assert "5 - Planning" not in m["priority"]["map"]
    assert m["channel"]["map"]["Self-service"] == "portal" and m["channel"]["map"]["Walk-in"] == "walk-in"


def test_servicenow_instance_rows_read(tmp_path):
    p = _pdi_file(tmp_path, [
        _pdi_row(),
        _pdi_row(number="INC0000003", state="In Progress", resolved_at="", closed_at="", priority="1 - Critical",
                 contact_type="Self-service"),
        _pdi_row(number="INC0000040", priority="5 - Planning", contact_type="Walk-in"),
        _pdi_row(number="INC0000037", state="In Progress", resolved_at="", contact_type="", priority="3 - Moderate"),
    ])
    base, m = mapped.load_map("servicenow"), matching.new_matches("servicenow")
    asked = _answer_all(p, base, m, lambda q: ("P4", "") if q.id == "val:priority:5 - Planning" else
                        ("none" if "none" in [c for c, _ in q.options] else "drop_column", ""))
    assert "val:priority:5 - Planning" in asked
    rows, rejects, names, _ = mapped.read(p, "servicenow", mapping=matching.effective(base, m))
    got = {r["ticket_id"]: (r["type"], r["priority"], r["status"], r["channel"]) for r in rows}
    assert got == {"INC0000035": ("incident", "P4", "closed", "phone"),
                   "INC0000003": ("incident", "P1", "in_progress", "portal"),
                   "INC0000040": ("incident", "P4", "closed", "walk-in"),
                   "INC0000037": ("incident", "P3", "in_progress", "")}
    assert rejects == [] and {"Luke Wilson", "Natasha Ingram"} <= names


def test_servicenow_instance_resolved_after_closed_stops(tmp_path):
    """20 of the 67 demo incidents were 'resolved' months after they were closed: never a quiet long fix time."""
    p = _pdi_file(tmp_path, [_pdi_row(resolved_at="2026-11-03 11:56:13")])
    base, m = mapped.load_map("servicenow"), matching.new_matches("servicenow")
    _answer_all(p, base, m, lambda q: ("none" if "none" in [c for c, _ in q.options] else "drop_column", ""))
    with pytest.raises(ReaderStop, match="'closed_at' is before 'resolved_at'"):
        mapped.read(p, "servicenow", mapping=matching.effective(base, m))


def test_servicenow_instance_rows_without_company_stop(tmp_path):
    p = _pdi_file(tmp_path, [_pdi_row(), _pdi_row(number="INC0000001", company="")])
    base, m = mapped.load_map("servicenow"), matching.new_matches("servicenow")
    _answer_all(p, base, m, lambda q: ("none" if "none" in [c for c, _ in q.options] else "drop_column", ""))
    with pytest.raises(ReaderStop, match="INC0000001"):
        mapped.read(p, "servicenow", mapping=matching.effective(base, m))
