"""Step 16: faults AGY found while writing tests/test_matching_agy.py, each fixed (made-up data)."""
from __future__ import annotations

import csv
import json

import pytest

from servicebrief.readers import mapped, matching


def _sn_export(path, header_change=None, rows=1, status=lambda i: "Closed", delimiter=","):
    base = mapped.load_map("servicenow")
    header = list(dict.fromkeys(c for c, _ in matching._slots(base)))
    data = []
    for i in range(rows):
        r = {h: "" for h in header}
        r.update({"number": f"INC{i}", "company": "Demo AG", "sys_class_name": "incident",
                  "priority": "3 - Moderate", "state": status(i), "opened_at": "2026-10-01 08:00:00",
                  "resolved_at": "2026-10-01 09:00:00", "contact_type": "Phone", "category": f"cat{i}"})
        data.append(r)
    if header_change:
        header_change(header, data)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header, delimiter=delimiter)
        w.writeheader()
        w.writerows(data)
    return path


def test_examples_line_up_with_their_columns_when_a_column_is_asked_again(tmp_path):
    """Too many unknown values -> a column question; each option shows its own column's example."""
    p = _sn_export(tmp_path / "e.csv", rows=20, status=lambda i: f"Status {i}")
    q = next(q for q in matching.questions(p, mapped.load_map("servicenow")) if q.id == "col:state")
    words = dict(q.options)
    assert "col:state" not in words  # the bad column itself is not offered
    assert "'category' (for example 'cat0')" in words["col:category"]
    assert "'priority' (for example '3 - Moderate')" in words["col:priority"].split(" - already")[0]


def test_empty_client_name_keeps_the_earlier_answer():
    q = matching.Question("col:company", "?", [("fixed_client", "one client")], needs_text=["fixed_client"],
                          purpose="client")
    m = matching.new_matches("servicenow")
    m["fixed"]["client"] = "Demo AG"
    with pytest.raises(matching.CannotMatch):
        matching.answer(m, q, "fixed_client", "  ")
    assert m["fixed"]["client"] == "Demo AG"


def test_a_column_needed_for_a_required_purpose_never_offers_none(tmp_path):
    """TOPdesk reads 'Completed date' for resolved_at (required) and for the SLA flag (optional)."""
    base = mapped.load_map("topdesk")
    header = list(dict.fromkeys(c for c, _ in matching._slots(base) if c != "Completed date"))
    p = tmp_path / "t.csv"
    with open(p, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f, delimiter=";").writerows([header, ["x"] * len(header)])
    q = next(q for q in matching.questions(p, base) if q.id == "col:Completed date")
    assert q.purpose == "resolved_at" and "none" not in [c for c, _ in q.options]


def test_version_true_is_not_version_1(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"servicebrief_column_matches": True, "map": "servicenow"}), encoding="utf-8")
    with pytest.raises(matching.CannotMatch):
        matching.load_matches(p, "servicenow")


def test_semicolons_found_even_when_a_header_name_holds_a_comma(tmp_path):
    def rename(header, data):
        header[header.index("category")] = "City, Country"
        for r in data:
            r["City, Country"] = r.pop("category")
    p = _sn_export(tmp_path / "e.csv", header_change=rename, delimiter=";")
    qs = matching.questions(p, mapped.load_map("servicenow"))
    assert [q.id for q in qs] == ["delimiter"] and qs[0].options[0][0] == ";"


def test_a_chosen_time_zone_form_reads_only_confirmed_zones(tmp_path):
    """After picking a date form with a time zone, a read before the zone is confirmed stops (never drops it)."""
    def tz(header, data):
        for r in data:
            r["opened_at"], r["resolved_at"] = "2026-10-01T08:00:00+0000", "2026-10-01T09:00:00+0000"
    p = _sn_export(tmp_path / "e.csv", header_change=tz)
    base, m = mapped.load_map("servicenow"), matching.new_matches("servicenow")
    m["date_format"] = "%Y-%m-%dT%H:%M:%S%z"
    with pytest.raises(mapped.ReaderStop, match="time zone"):
        mapped.read(p, "servicenow", mapping=matching.effective(base, m))
    assert [q.id for q in matching.questions(p, base, m)] == ["offset:+0000"]


def test_leaving_a_column_out_forgets_its_value_answers():
    q = matching.Question("val:channel:IVR", "?", [("phone", "phone"), ("drop_column", "leave out")],
                          purpose="contact_type")
    m = matching.new_matches("servicenow")
    m["values"]["channel"] = {"Direct opening": "walk-in"}
    matching.answer(m, q, "drop_column")
    assert m["columns"]["contact_type"] is None and "channel" not in m["values"]


# --- the checker's review (Step 16) -------------------------------------------------------------------------------

def test_utf8_file_with_one_broken_byte_is_never_read_as_windows_text(tmp_path):
    """'Müller' must not become 'MÃ¼ller' (a name that would slip past the leak check)."""
    p = _sn_export(tmp_path / "e.csv")
    data = p.read_bytes().replace(b"Demo AG", "Müller AG".encode("utf-8") + b"\xff", 1)
    p.write_bytes(data)
    with pytest.raises(mapped.ReaderStop, match="broken byte"):
        mapped.read(p, "servicenow")
    with pytest.raises(matching.CannotMatch, match="broken byte"):
        matching.questions(p, mapped.load_map("servicenow"))


def test_real_windows_text_still_reads(tmp_path):
    p = _sn_export(tmp_path / "e.csv")
    p.write_bytes(p.read_bytes().replace(b"Demo AG", "Müller Störung AG".encode("cp1252"), 1))
    rows, _, _, _ = mapped.read(p, "servicenow")
    assert rows[0]["client"] == "Müller Störung AG"


def test_saved_rename_is_asked_again_when_the_maps_own_column_is_back(tmp_path):
    p = _sn_export(tmp_path / "e.csv")
    m = matching.new_matches("servicenow")
    m["columns"]["priority"] = "category"
    qs = matching.questions(p, mapped.load_map("servicenow"), m)
    assert [q.id for q in qs] == ["col:priority"] and "now has the column 'priority'" in qs[0].title
    matching.answer(m, qs[0], "col:priority")
    assert matching.questions(p, mapped.load_map("servicenow"), m) == []


@pytest.mark.parametrize("fixed,col", [({"client": "Acme"}, "company"), ({"type": "request"}, "sys_class_name")])
def test_saved_fixed_answer_is_asked_again_when_the_column_is_back(tmp_path, fixed, col):
    p = _sn_export(tmp_path / "e.csv")
    m = matching.new_matches("servicenow")
    m["fixed"] = dict(fixed)
    qs = matching.questions(p, mapped.load_map("servicenow"), m)
    assert [q.id for q in qs] == [f"col:{col}"]
    matching.answer(m, qs[0], f"col:{col}")
    assert m["fixed"] == {} and matching.questions(p, mapped.load_map("servicenow"), m) == []


def test_saved_not_in_export_is_asked_again_when_the_column_appears(tmp_path):
    p = _sn_export(tmp_path / "e.csv")
    m = matching.new_matches("servicenow")
    m["columns"]["category"] = None
    assert [q.id for q in matching.questions(p, mapped.load_map("servicenow"), m)] == ["col:category"]


def test_not_known_has_a_code_a_web_form_can_send():
    p_opts = [c for c, _ in matching._value_options("channel", False)] + \
        [c for c, _ in matching._value_options("x", True)]
    assert "" not in p_opts and matching.EMPTY in p_opts
    q = matching.Question("val:channel:Voice", "?", matching._value_options("channel", False), purpose="contact_type")
    m = matching.new_matches("servicenow")
    matching.answer(m, q, matching.EMPTY)
    assert m["values"]["channel"]["Voice"] == ""


@pytest.mark.parametrize("bad", [{"columns": {"number": None}}, {"columns": {"priority": None}},
                                 {"fixed": {"priority": "P1"}}, {"fixed": {"type": "banana"}}])
def test_a_saved_file_can_never_leave_out_what_the_report_needs(tmp_path, bad):
    m = matching.new_matches("servicenow")
    m.update(bad)
    with pytest.raises(matching.CannotMatch, match="Ask the column questions again"):
        matching.effective(mapped.load_map("servicenow"), m)


# --- closed tickets with no resolved time -----------------------------------------------

def test_closed_without_resolved_is_asked_once_and_remembered(tmp_path):
    def gap(header, data):
        data[0]["resolved_at"] = ""
        data[0]["closed_at"] = "2026-10-02 10:00:00"
    p = _sn_export(tmp_path / "e.csv", header_change=gap)
    base, m = mapped.load_map("servicenow"), matching.new_matches("servicenow")
    qs = matching.questions(p, base, m)
    assert [q.id for q in qs] == ["closed_no_resolved"] and "1 ticket(s)" in qs[0].title
    matching.answer(m, qs[0], "stop")
    assert m["resolved_from_closed"] is False and matching.questions(p, base, m) == []
    with pytest.raises(mapped.ReaderStop, match="resolved_at' is blank"):
        mapped.read(p, "servicenow", mapping=matching.effective(base, m))
    saved = tmp_path / "m.json"
    matching.save_matches(saved, m)
    assert matching.load_matches(saved, "servicenow")["resolved_from_closed"] is False


def test_closed_without_resolved_not_asked_when_nothing_to_use(tmp_path):
    """No closed time either: the choice could not help, so it is not asked; the read stops and names the ticket."""
    def gap(header, data):
        data[0]["resolved_at"] = ""
    p = _sn_export(tmp_path / "e.csv", header_change=gap)
    assert matching.questions(p, mapped.load_map("servicenow")) == []


def test_resolved_from_closed_must_be_true_or_false(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"servicebrief_column_matches": 1, "map": "servicenow", "resolved_from_closed": "yes"}),
                 encoding="utf-8")
    with pytest.raises(matching.CannotMatch):
        matching.load_matches(p, "servicenow")


def test_open_tickets_never_get_a_resolved_time_from_the_choice(tmp_path):
    def gap(header, data):
        data[0]["state"] = "In Progress"
        data[0]["resolved_at"] = ""
        data[0]["closed_at"] = ""
    p = _sn_export(tmp_path / "e.csv", header_change=gap)
    m = matching.new_matches("servicenow")
    m["resolved_from_closed"] = True
    rows, _, _, notes = mapped.read(p, "servicenow", mapping=matching.effective(mapped.load_map("servicenow"), m))
    assert rows[0]["resolved_at"] == "" and not any("closed time is used" in n for n in notes)
