"""Edge-case tests for Step 16 ("match my columns") in servicebrief.readers.matching."""
from __future__ import annotations

import copy
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from servicebrief.readers import mapped
from servicebrief.readers.matching import (
    EMPTY,
    MAX_VALUES,
    REQUIRED,
    VALUE_WORDS,
    CannotMatch,
    Question,
    answer,
    describe,
    effective,
    load_matches,
    new_matches,
    questions,
    save_matches,
)


def _first_key_for(value_map: dict[str, str], wanted: str) -> str:
    for key, val in value_map.items():
        if val == wanted:
            return key
    return next(iter(value_map))


def _row_from_map(base: dict, index: int = 1) -> dict[str, str]:
    """Build one valid export row directly from a base map's own column names."""
    row: dict[str, str] = {}
    if "column" in base.get("client", {}):
        row[base["client"]["column"]] = "Demo AG"

    col_samples = {
        "ticket_id": f"T-{index:04d}",
        "category": "Workplace",
        "subcategory": "Laptop",
        "assignment_group": "Service Desk",
        "short_description": f"VPN login issue {index}",
    }
    for target, col in base.get("columns", {}).items():
        row[col] = col_samples.get(target, "Demo")

    wanted_values = {
        "type": "incident",
        "priority": "P2",
        "status": "resolved",
        "channel": "email",
    }
    for target, spec in base.get("values", {}).items():
        if "fixed" not in spec:
            row[spec["column"]] = _first_key_for(spec["map"], wanted_values.get(target, ""))

    fmt = (base.get("date_formats") or [base.get("date_format", "%Y-%m-%d %H:%M:%S")])[0]
    tz = None
    if "%z" in fmt:
        off = (base.get("allowed_offsets") or ["+0100"])[0]
        sign = 1 if off[0] == "+" else -1
        tz = timezone(timedelta(hours=sign * int(off[1:3]), minutes=sign * int(off[3:5])))
    opened = datetime(2026, 10, 5, 9, 0, 0, tzinfo=tz)
    date_samples = {
        "opened_at": opened,
        "first_response_at": opened + timedelta(minutes=15),
        "resolved_at": opened + timedelta(hours=2),
        "closed_at": opened + timedelta(hours=3),
    }
    for target, col in base.get("dates", {}).items():
        row[col] = date_samples.get(target, opened).strftime(fmt)

    for col in base.get("minutes_after_open", {}).values():
        row[col] = "15"

    for spec in base.get("counts", {}).values():
        row[spec["column"]] = str(1 + spec.get("minus", 0))

    for spec in base.get("flags", {}).values():
        row[spec["column"]] = _first_key_for(spec["map"], "true")

    for spec in base.get("yes_no_counts", {}).values():
        row[spec["column"]] = spec["no"]

    for spec in base.get("flag_from_target", {}).values():
        row.setdefault(spec["done"], (opened + timedelta(hours=2)).strftime(fmt))
        row.setdefault(spec["target"], (opened + timedelta(hours=4)).strftime(fmt))

    if "tags" in base:
        first_tag = next(iter(base["tags"].get("true_flags", {})), "")
        row[base["tags"]["column"]] = first_tag

    names = ["Mia Muster", "Luca Beispiel", "Nora Test"]
    for i, col in enumerate(base.get("person_columns", [])):
        row[col] = names[i % len(names)]

    for col in base.get("email_columns", []):
        row[col] = "luca.beispiel@demo.example"

    return row


def _write_csv(
    path: Path,
    rows: list[dict[str, str]],
    *,
    fieldnames: list[str] | None = None,
    delimiter: str = ",",
    encoding: str = "utf-8",
) -> Path:
    cols = fieldnames if fieldnames is not None else list(rows[0].keys())
    with path.open("w", newline="", encoding=encoding) as handle:
        writer = csv.DictWriter(handle, fieldnames=cols, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _rename_col(rows: list[dict[str, str]], old: str, new: str) -> list[dict[str, str]]:
    return [{(new if k == old else k): v for k, v in r.items()} for r in rows]


def _drop_cols(rows: list[dict[str, str]], *cols: str) -> list[dict[str, str]]:
    drop = set(cols)
    return [{k: v for k, v in r.items() if k not in drop} for r in rows]


# ---------------------------------------------------------------------------
# 1. Exact fit
# ---------------------------------------------------------------------------


def test_exact_fit_servicenow_gives_no_questions(tmp_path: Path) -> None:
    """An export built from the ServiceNow map's own column names produces no questions and reads cleanly."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "sn.csv", [_row_from_map(base, 1), _row_from_map(base, 2)])
    matches = new_matches("servicenow")

    assert questions(csv_path, base, matches) == []
    rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert len(rows) == 2
    assert rejects == []


def test_exact_fit_zendesk_gives_no_questions(tmp_path: Path) -> None:
    """An export built from the Zendesk map's own column names produces no questions and reads cleanly."""
    base = mapped.load_map("zendesk")
    csv_path = _write_csv(tmp_path / "zd.csv", [_row_from_map(base, 1)])
    matches = new_matches("zendesk")

    assert questions(csv_path, base, matches) == []
    rows, rejects, _, _ = mapped.read(csv_path, "zendesk", mapping=effective(base, matches))
    assert len(rows) == 1
    assert rejects == []


def test_exact_fit_jira_gives_no_questions(tmp_path: Path) -> None:
    """An export built from the Jira map's own column names produces no questions and reads cleanly."""
    base = mapped.load_map("jira")
    csv_path = _write_csv(tmp_path / "jira.csv", [_row_from_map(base, 1)])
    matches = new_matches("jira")

    assert questions(csv_path, base, matches) == []
    rows, rejects, _, _ = mapped.read(csv_path, "jira", mapping=effective(base, matches))
    assert len(rows) == 1
    assert rejects == []


# ---------------------------------------------------------------------------
# 2. Missing columns: required vs optional
# ---------------------------------------------------------------------------


def test_each_missing_column_gives_one_col_question(tmp_path: Path) -> None:
    """Each missing mapped column yields exactly one col: question keyed by the map's column name."""
    base = mapped.load_map("servicenow")
    rows = _drop_cols([_row_from_map(base)], "category", "state", "assignment_group")
    csv_path = _write_csv(tmp_path / "missing3.csv", rows)

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert {q.id for q in qs} == {"col:category", "col:state", "col:assignment_group"}


def test_required_purposes_have_no_none_option(tmp_path: Path) -> None:
    """Every required purpose (ticket_id, client, type, priority, status, opened_at, resolved_at) omits 'none'."""
    base = mapped.load_map("servicenow")
    required_cols = ("number", "company", "sys_class_name", "priority", "state", "opened_at", "resolved_at")
    rows = _drop_cols([_row_from_map(base)], *required_cols)
    csv_path = _write_csv(tmp_path / "missing_req.csv", rows)

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert {q.purpose for q in qs} == REQUIRED
    for q in qs:
        assert q.id.startswith("col:")
        assert "none" not in {code for code, _ in q.options}


def test_optional_columns_offer_none_and_drop_cleanly(tmp_path: Path) -> None:
    """Optional columns offer 'none', and answering 'none' drops them from the effective map and read."""
    base = mapped.load_map("servicenow")
    optional_cols = ("category", "contact_type", "closed_at", "assigned_to")
    rows = _drop_cols([_row_from_map(base)], *optional_cols)
    csv_path = _write_csv(tmp_path / "missing_opt.csv", rows)
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    assert len(qs) == len(optional_cols)
    for q in qs:
        assert q.purpose not in REQUIRED
        assert "none" in {code for code, _ in q.options}
        answer(matches, q, "none")

    assert questions(csv_path, base, matches) == []
    read_rows, rejects, names, notes = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert len(read_rows) == 1
    assert rejects == []
    assert read_rows[0]["category"] == ""
    assert read_rows[0]["channel"] == ""
    assert read_rows[0]["closed_at"] == ""
    assert "Mia Muster" not in names
    assert "Luca Beispiel" in names
    for target in ("category", "channel", "closed_at"):
        assert any(target in note and "not in this export" in note for note in notes)


def test_close_column_name_appears_first_with_hint(tmp_path: Path) -> None:
    """A column whose name closely matches the missing map column is sorted first with a close-name hint."""
    base = mapped.load_map("servicenow")
    rows = _rename_col([_row_from_map(base)], "assignment_group", "assignment_grp")
    csv_path = _write_csv(tmp_path / "close.csv", rows)

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert len(qs) == 1
    first_code, first_label = qs[0].options[0]
    assert first_code == "col:assignment_grp"
    assert "name looks close" in first_label
    assert "Service Desk" in first_label


# ---------------------------------------------------------------------------
# 3. Fixed type and fixed client
# ---------------------------------------------------------------------------


def test_type_question_offers_four_fixed_options(tmp_path: Path) -> None:
    """A missing type column offers all four fixed: ticket types and no 'none' option."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "no_type.csv", _drop_cols([_row_from_map(base)], "sys_class_name"))

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert len(qs) == 1
    codes = {code for code, _ in qs[0].options}
    assert {"fixed:incident", "fixed:request", "fixed:change", "fixed:problem"}.issubset(codes)
    assert "none" not in codes


def test_fixed_type_reads_every_row_with_chosen_type(tmp_path: Path) -> None:
    """Answering a type question with fixed:request makes effective() read every row as a request."""
    base = mapped.load_map("servicenow")
    rows = _drop_cols([_row_from_map(base, 1), _row_from_map(base, 2)], "sys_class_name")
    csv_path = _write_csv(tmp_path / "fixed_type.csv", rows)
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    answer(matches, qs[0], "fixed:request")

    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert [r["type"] for r in read_rows] == ["request", "request"]


def test_client_question_offers_fixed_client_with_needs_text(tmp_path: Path) -> None:
    """A missing client column offers fixed_client and marks it in needs_text."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "no_client.csv", _drop_cols([_row_from_map(base)], "company"))

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert len(qs) == 1
    assert "fixed_client" in {code for code, _ in qs[0].options}
    assert "fixed_client" in qs[0].needs_text


def test_fixed_client_empty_text_raises_cannot_match(tmp_path: Path) -> None:
    """Answering fixed_client with empty or whitespace-only text raises CannotMatch."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "no_client.csv", _drop_cols([_row_from_map(base)], "company"))
    matches = new_matches("servicenow")
    q = questions(csv_path, base, matches)[0]

    with pytest.raises(CannotMatch):
        answer(matches, q, "fixed_client", "")
    with pytest.raises(CannotMatch):
        answer(matches, q, "fixed_client", "   ")


def test_fixed_client_with_text_reads_every_row_with_that_client(tmp_path: Path) -> None:
    """Answering fixed_client with a name makes effective() read every row under that client."""
    base = mapped.load_map("servicenow")
    rows = _drop_cols([_row_from_map(base, 1), _row_from_map(base, 2)], "company")
    csv_path = _write_csv(tmp_path / "fixed_client.csv", rows)
    matches = new_matches("servicenow")

    q = questions(csv_path, base, matches)[0]
    answer(matches, q, "fixed_client", "  Muster GmbH  ")

    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert [r["client"] for r in read_rows] == ["Muster GmbH", "Muster GmbH"]


# ---------------------------------------------------------------------------
# 4, 5, 6, 17. Deduplication, rounds, "Last time you chose", re-answering type
# ---------------------------------------------------------------------------


def test_column_used_twice_in_map_is_asked_once(tmp_path: Path) -> None:
    """A missing column referenced by two map slots is asked only once in a question round."""
    base = copy.deepcopy(mapped.load_map("servicenow"))
    base["flags"].pop("sla_resolution_met", None)
    base["flag_from_target"] = {"sla_resolution_met": {"done": "resolved_at", "target": "sla_due"}}
    rows = _rename_col([_row_from_map(base)], "resolved_at", "SolvedTime")
    csv_path = _write_csv(tmp_path / "shared_col.csv", rows)
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    assert [q.id for q in qs] == ["col:resolved_at"]

    answer(matches, qs[0], "col:SolvedTime")
    assert questions(csv_path, base, matches) == []
    eff = effective(base, matches)
    assert eff["dates"]["resolved_at"] == "SolvedTime"
    assert eff["flag_from_target"]["sla_resolution_met"]["done"] == "SolvedTime"
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=eff)
    assert rejects == []
    assert read_rows[0]["sla_resolution_met"] == "true"


def test_after_column_round_next_call_asks_dates_not_columns(tmp_path: Path) -> None:
    """After answering a column round, the next questions() call moves on to dates and does not repeat the column."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["opened_at"] = "25/11/2026 09:00:00"
    row["first_response_at"] = "25/11/2026 09:15:00"
    row["resolved_at"] = "25/11/2026 11:00:00"
    row["closed_at"] = "25/11/2026 12:00:00"
    csv_path = _write_csv(tmp_path / "col_then_date.csv", _rename_col([row], "state", "TicketStatus"))
    matches = new_matches("servicenow")

    round1 = questions(csv_path, base, matches)
    assert [q.id for q in round1] == ["col:state"]
    answer(matches, round1[0], "col:TicketStatus")

    round2 = questions(csv_path, base, matches)
    assert [q.id for q in round2] == ["date"]
    answer(matches, round2[0], "%d/%m/%Y %H:%M:%S")

    assert questions(csv_path, base, matches) == []


def test_after_column_round_next_call_asks_values_not_columns(tmp_path: Path) -> None:
    """After answering a column round, the next questions() call asks unknown values and never repeats the column."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["state"] = "Done and dusted"
    csv_path = _write_csv(tmp_path / "col_then_val.csv", _rename_col([row], "state", "TicketStatus"))
    matches = new_matches("servicenow")

    round1 = questions(csv_path, base, matches)
    assert [q.id for q in round1] == ["col:state"]
    answer(matches, round1[0], "col:TicketStatus")

    round2 = questions(csv_path, base, matches)
    assert [q.id for q in round2] == ["val:status:Done and dusted"]
    answer(matches, round2[0], "resolved")

    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert read_rows[0]["status"] == "resolved"


def test_last_time_you_chose_when_saved_column_missing(tmp_path: Path) -> None:
    """When saved matches point to a column the new export lacks, the question title says 'Last time you chose'."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "renamed_again.csv", _rename_col([_row_from_map(base)], "state", "CurrentState"))
    matches = new_matches("servicenow")
    matches["columns"]["state"] = "OldStatusCol"

    qs = questions(csv_path, base, matches)
    assert len(qs) == 1
    assert qs[0].id == "col:state"
    assert "Last time you chose" in qs[0].title
    assert "OldStatusCol" in qs[0].title

    answer(matches, qs[0], "col:CurrentState")
    assert matches["columns"]["state"] == "CurrentState"
    assert questions(csv_path, base, matches) == []


def test_reanswering_type_with_real_column_removes_fixed_type(tmp_path: Path) -> None:
    """Re-answering a type question with a real column after a fixed: choice removes fixed['type']."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r2["sys_class_name"] = "sc_request"
    csv_path = _write_csv(tmp_path / "reanswer_type.csv", _rename_col([r1, r2], "sys_class_name", "WorkType"))
    matches = new_matches("servicenow")

    q = questions(csv_path, base, matches)[0]
    answer(matches, q, "fixed:problem")
    assert matches["fixed"]["type"] == "problem"

    answer(matches, q, "col:WorkType")
    assert "type" not in matches["fixed"]
    assert matches["columns"]["sys_class_name"] == "WorkType"
    assert questions(csv_path, base, matches) == []

    eff = effective(base, matches)
    assert "fixed" not in eff["values"]["type"]
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=eff)
    assert rejects == []
    assert [r["type"] for r in read_rows] == ["incident", "request"]


# ---------------------------------------------------------------------------
# 7. Dates
# ---------------------------------------------------------------------------


def test_day_first_dates_with_day_above_12_offer_only_day_first(tmp_path: Path) -> None:
    """Slash dates with a day greater than 12 offer only the day-first format and read cleanly after answering."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["opened_at"] = "25/11/2026 09:00:00"
    row["first_response_at"] = "25/11/2026 09:15:00"
    row["resolved_at"] = "25/11/2026 11:00:00"
    row["closed_at"] = "25/11/2026 12:00:00"
    csv_path = _write_csv(tmp_path / "day_first.csv", [row])
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    assert len(qs) == 1
    assert qs[0].id == "date"
    assert [code for code, _ in qs[0].options] == ["%d/%m/%Y %H:%M:%S"]

    answer(matches, qs[0], "%d/%m/%Y %H:%M:%S")
    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert read_rows[0]["opened_at"] == "2026-11-25 09:00:00"


def test_ambiguous_dates_offer_both_day_first_and_month_first(tmp_path: Path) -> None:
    """Slash dates with all days and months <= 12 offer both day-first and month-first with distinct readings."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["opened_at"] = "03/11/2026 09:00:00"
    row["first_response_at"] = "03/11/2026 09:15:00"
    row["resolved_at"] = "03/11/2026 11:00:00"
    row["closed_at"] = "03/11/2026 12:00:00"
    csv_path = _write_csv(tmp_path / "ambig_dates.csv", [row])
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    assert len(qs) == 1
    assert qs[0].id == "date"
    opts = dict(qs[0].options)
    assert set(opts) == {"%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S"}
    assert "3 November" in opts["%d/%m/%Y %H:%M:%S"]
    assert "11 March" in opts["%m/%d/%Y %H:%M:%S"]
    assert opts["%d/%m/%Y %H:%M:%S"] != opts["%m/%d/%Y %H:%M:%S"]

    answer(matches, qs[0], "%m/%d/%Y %H:%M:%S")
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert read_rows[0]["opened_at"] == "2026-03-11 09:00:00"


def test_date_question_prefers_example_where_day_and_month_differ(tmp_path: Path) -> None:
    """When an earlier date has day == month, the date question picks a later date that separates day-first from month-first."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r1["opened_at"] = "05/05/2026 09:00:00"
    r1["first_response_at"] = ""
    r1["resolved_at"] = "05/05/2026 11:00:00"
    r1["closed_at"] = ""
    r2 = _row_from_map(base, 2)
    r2["opened_at"] = "03/11/2026 09:00:00"
    r2["first_response_at"] = ""
    r2["resolved_at"] = "03/11/2026 11:00:00"
    r2["closed_at"] = ""
    csv_path = _write_csv(tmp_path / "pick_ex.csv", [r1, r2])

    qs = questions(csv_path, base, new_matches("servicenow"))
    opts = dict(qs[0].options)
    assert "3 November" in opts["%d/%m/%Y %H:%M:%S"]
    assert "11 March" in opts["%m/%d/%Y %H:%M:%S"]


def test_unknown_date_text_raises_cannot_match(tmp_path: Path) -> None:
    """Dates written in an unknown form such as 'next Tuesday' raise CannotMatch."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["opened_at"] = "next Tuesday"
    csv_path = _write_csv(tmp_path / "bad_date.csv", [row])

    with pytest.raises(CannotMatch):
        questions(csv_path, base, new_matches("servicenow"))


# ---------------------------------------------------------------------------
# 8. Time zones
# ---------------------------------------------------------------------------


def test_zendesk_utc_offset_gives_offset_question(tmp_path: Path) -> None:
    """Zendesk dates with '+0000' produce an offset:+0000 question offering yes and no."""
    base = mapped.load_map("zendesk")
    row = _row_from_map(base)
    row["Created at"] = "2026-10-05 09:00:00 +0000"
    row["Solved at"] = "2026-10-05 11:00:00 +0000"
    csv_path = _write_csv(tmp_path / "zd_utc.csv", [row])

    qs = questions(csv_path, base, new_matches("zendesk"))
    assert [q.id for q in qs] == ["offset:+0000"]
    assert [code for code, _ in qs[0].options] == ["yes", "no"]


def test_offset_answer_no_raises_cannot_match(tmp_path: Path) -> None:
    """Answering 'no' to a time-zone offset question raises CannotMatch."""
    base = mapped.load_map("zendesk")
    row = _row_from_map(base)
    row["Created at"] = "2026-10-05 09:00:00 +0000"
    row["Solved at"] = "2026-10-05 11:00:00 +0000"
    csv_path = _write_csv(tmp_path / "zd_utc_no.csv", [row])
    matches = new_matches("zendesk")

    q = questions(csv_path, base, matches)[0]
    with pytest.raises(CannotMatch):
        answer(matches, q, "no")


def test_offset_answer_yes_stores_offset_and_read_passes(tmp_path: Path) -> None:
    """Answering 'yes' to offset:+0000 records it in matches and lets the Zendesk read pass."""
    base = mapped.load_map("zendesk")
    row = _row_from_map(base)
    row["Created at"] = "2026-10-05 09:00:00 +0000"
    row["Solved at"] = "2026-10-05 11:00:00 +0000"
    csv_path = _write_csv(tmp_path / "zd_utc_yes.csv", [row])
    matches = new_matches("zendesk")

    q = questions(csv_path, base, matches)[0]
    answer(matches, q, "yes")

    assert matches["offsets"] == ["+0000"]
    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "zendesk", mapping=effective(base, matches))
    assert rejects == []
    assert read_rows[0]["opened_at"] == "2026-10-05 09:00:00"


# ---------------------------------------------------------------------------
# 9. Unknown values and drop_column
# ---------------------------------------------------------------------------


def test_unknown_status_asks_six_statuses_with_no_empty_or_drop(tmp_path: Path) -> None:
    """An unknown status asks val:status:<value> with all six statuses and neither an empty nor a drop_column option."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["state"] = "Escalated"
    csv_path = _write_csv(tmp_path / "unk_status.csv", [row])

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert [q.id for q in qs] == ["val:status:Escalated"]
    codes = [code for code, _ in qs[0].options]
    assert set(codes) == {"open", "in_progress", "on_hold", "resolved", "closed", "cancelled"}
    assert "" not in codes
    assert "drop_column" not in codes


def test_unknown_status_answered_reads_cleanly(tmp_path: Path) -> None:
    """Mapping an unknown status value records it and lets mapped.read succeed."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["state"] = "Escalated"
    csv_path = _write_csv(tmp_path / "unk_status_ok.csv", [row])
    matches = new_matches("servicenow")

    q = questions(csv_path, base, matches)[0]
    answer(matches, q, "resolved")

    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert read_rows[0]["status"] == "resolved"


def test_unknown_channel_offers_empty_and_drop_column(tmp_path: Path) -> None:
    """An unknown optional channel value offers both the empty ('') option and drop_column."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["contact_type"] = "Fax"
    csv_path = _write_csv(tmp_path / "unk_chan.csv", [row])

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert [q.id for q in qs] == ["val:channel:Fax"]
    codes = {code for code, _ in qs[0].options}
    assert EMPTY in codes  # Step 16 review: "not known" has a code a web form can send
    assert "drop_column" in codes
    assert set(VALUE_WORDS["channel"]).issubset(codes)


def test_channel_drop_column_stops_asking_and_notes_not_in_export(tmp_path: Path) -> None:
    """Answering drop_column on an unknown channel stops further questions and reports channel 'not in this export'."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r1["contact_type"] = "Fax"
    r2["contact_type"] = "Letter"
    csv_path = _write_csv(tmp_path / "drop_chan.csv", [r1, r2])
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    assert len(qs) == 2
    answer(matches, qs[0], "drop_column")

    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, notes = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert [r["channel"] for r in read_rows] == ["", ""]
    assert any("channel" in note and "not in this export" in note for note in notes)


def test_unknown_channel_mapped_to_empty_reads_blank_without_dropping(tmp_path: Path) -> None:
    """Mapping an unknown channel value to '' leaves that row's channel blank without dropping the column."""
    base = mapped.load_map("servicenow")
    r1 = _row_from_map(base, 1)
    r2 = _row_from_map(base, 2)
    r1["contact_type"] = "Fax"
    r2["contact_type"] = "phone"
    csv_path = _write_csv(tmp_path / "blank_chan.csv", [r1, r2])
    matches = new_matches("servicenow")

    q = questions(csv_path, base, matches)[0]
    answer(matches, q, EMPTY)

    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, notes = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert [r["channel"] for r in read_rows] == ["", "phone"]
    assert not any("channel" in note and "not in this export" in note for note in notes)


def test_unknown_flag_offers_true_false_empty_and_drop_column(tmp_path: Path) -> None:
    """An unknown value in a flag column offers true, false, empty, and drop_column, and reads after answering."""
    base = mapped.load_map("servicenow")
    row = _row_from_map(base)
    row["made_sla"] = "Ja"
    csv_path = _write_csv(tmp_path / "unk_flag.csv", [row])
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    assert [q.id for q in qs] == ["val:sla_resolution_met:Ja"]
    assert {code for code, _ in qs[0].options} == {"true", "false", EMPTY, "drop_column"}

    answer(matches, qs[0], "true")
    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert read_rows[0]["sla_resolution_met"] == "true"


# ---------------------------------------------------------------------------
# 10. More than 15 unknown values
# ---------------------------------------------------------------------------


def test_more_than_15_unknown_values_turns_into_column_question(tmp_path: Path) -> None:
    """More than 15 unknown values in one column becomes a col: question whose title mentions 'different values'."""
    base = mapped.load_map("servicenow")
    rows = []
    for i in range(1, MAX_VALUES + 2):
        r = _row_from_map(base, i)
        r["state"] = f"WeirdState{i:02d}"
        rows.append(r)
    csv_path = _write_csv(tmp_path / "too_many_vals.csv", rows)

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert len(qs) == 1
    assert qs[0].id == "col:state"
    assert "different values" in qs[0].title
    assert "col:state" not in {code for code, _ in qs[0].options}


def test_exactly_15_unknown_values_remains_value_questions(tmp_path: Path) -> None:
    """Exactly 15 unknown values in one column still produces value questions rather than a column question."""
    base = mapped.load_map("servicenow")
    rows = []
    for i in range(1, MAX_VALUES + 1):
        r = _row_from_map(base, i)
        r["state"] = f"WeirdState{i:02d}"
        rows.append(r)
    csv_path = _write_csv(tmp_path / "fifteen_vals.csv", rows)

    qs = questions(csv_path, base, new_matches("servicenow"))
    assert len(qs) == MAX_VALUES
    assert all(q.id.startswith("val:status:") for q in qs)


# ---------------------------------------------------------------------------
# 11. Encoding and Excel detection
# ---------------------------------------------------------------------------


def test_cp1252_file_on_utf8_only_map_asks_encoding_then_reads(tmp_path: Path) -> None:
    """A cp1252 file with 'Priorität' bytes on a UTF-8-only map asks encoding, and reads cleanly once answered."""
    base = mapped.load_map("jira")  # Jira map has no fallback encoding -> UTF-8-only
    row = {"Priorität": "extra", **_row_from_map(base)}
    row["Summary"] = "Priorität hoch"
    csv_path = _write_csv(tmp_path / "win1252.csv", [row], encoding="cp1252")
    matches = new_matches("jira")

    qs = questions(csv_path, base, matches)
    assert [q.id for q in qs] == ["encoding"]
    assert qs[0].options[0][0] == "cp1252"
    assert "Priorität" in qs[0].options[0][1]

    answer(matches, qs[0], "cp1252")
    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "jira", mapping=effective(base, matches))
    assert rejects == []
    assert read_rows[0]["short_description"] == "Priorität hoch"


def test_excel_zip_header_raises_cannot_match_mentioning_excel(tmp_path: Path) -> None:
    """A file beginning with Excel's PK\\x03\\x04 header raises CannotMatch mentioning Excel."""
    base = mapped.load_map("servicenow")
    xlsx_path = tmp_path / "tickets.xlsx"
    xlsx_path.write_bytes(b"PK\x03\x04\x14\x00\x00\x00fake-excel-content")

    with pytest.raises(CannotMatch, match="Excel"):
        questions(xlsx_path, base, new_matches("servicenow"))


def test_unreadable_bytes_even_after_cp1252_raises_cannot_match(tmp_path: Path) -> None:
    """Bytes invalid in both UTF-8 and cp1252 raise CannotMatch once cp1252 has already been chosen."""
    base = mapped.load_map("jira")
    bad_path = tmp_path / "binary.csv"
    bad_path.write_bytes(b"\x81\x8d\x8f\x90\x9d")
    matches = new_matches("jira")
    matches["encoding"] = "cp1252"

    with pytest.raises(CannotMatch):
        questions(bad_path, base, matches)


def test_empty_file_raises_cannot_match(tmp_path: Path) -> None:
    """An empty CSV file raises CannotMatch."""
    base = mapped.load_map("servicenow")
    empty_path = tmp_path / "empty.csv"
    empty_path.write_text("", encoding="utf-8")

    with pytest.raises(CannotMatch):
        questions(empty_path, base, new_matches("servicenow"))


# ---------------------------------------------------------------------------
# 12. Delimiter detection
# ---------------------------------------------------------------------------


def test_semicolon_file_on_comma_map_asks_delimiter_then_reads(tmp_path: Path) -> None:
    """A semicolon-separated file on a comma map asks delimiter offering ';', and reads cleanly once answered."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "semi.csv", [_row_from_map(base)], delimiter=";")
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    assert [q.id for q in qs] == ["delimiter"]
    assert ";" in {code for code, _ in qs[0].options}

    answer(matches, qs[0], ";")
    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert read_rows[0]["ticket_id"] == "T-0001"


def test_tab_file_on_comma_map_asks_delimiter_offering_tab(tmp_path: Path) -> None:
    """A tab-separated file on a comma map asks delimiter offering '\\t', and reads cleanly once answered."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "tabs.tsv", [_row_from_map(base)], delimiter="\t")
    matches = new_matches("servicenow")

    qs = questions(csv_path, base, matches)
    assert [q.id for q in qs] == ["delimiter"]
    assert "\t" in {code for code, _ in qs[0].options}

    answer(matches, qs[0], "\t")
    assert questions(csv_path, base, matches) == []
    read_rows, rejects, _, _ = mapped.read(csv_path, "servicenow", mapping=effective(base, matches))
    assert rejects == []
    assert len(read_rows) == 1


# ---------------------------------------------------------------------------
# 13. load_matches and save_matches
# ---------------------------------------------------------------------------


def test_load_matches_rejects_wrong_map_name(tmp_path: Path) -> None:
    """load_matches raises CannotMatch when the saved file is for a different map name."""
    p = tmp_path / "matches.json"
    save_matches(p, new_matches("zendesk"))

    with pytest.raises(CannotMatch):
        load_matches(p, "servicenow")


def test_load_matches_rejects_wrong_version(tmp_path: Path) -> None:
    """load_matches raises CannotMatch when servicebrief_column_matches has an unknown version."""
    p = tmp_path / "bad_ver.json"
    bad = new_matches("servicenow")
    bad["servicebrief_column_matches"] = 99
    p.write_text(json.dumps(bad), encoding="utf-8")

    with pytest.raises(CannotMatch):
        load_matches(p, "servicenow")


def test_load_matches_rejects_bad_json_and_missing_file(tmp_path: Path) -> None:
    """load_matches raises CannotMatch on invalid JSON and on a non-existent file."""
    bad = tmp_path / "broken.json"
    bad.write_text("{not valid json", encoding="utf-8")

    with pytest.raises(CannotMatch):
        load_matches(bad, "servicenow")
    with pytest.raises(CannotMatch):
        load_matches(tmp_path / "does_not_exist.json", "servicenow")


def test_load_matches_rejects_number_in_columns(tmp_path: Path) -> None:
    """load_matches raises CannotMatch when 'columns' contains a number value instead of text or null."""
    p = tmp_path / "num_col.json"
    bad = new_matches("servicenow")
    bad["columns"] = {"state": 123}
    p.write_text(json.dumps(bad), encoding="utf-8")

    with pytest.raises(CannotMatch):
        load_matches(p, "servicenow")


def test_load_matches_rejects_bad_types_in_optional_sections(tmp_path: Path) -> None:
    """load_matches raises CannotMatch when fixed, values, date_format, or offsets have invalid types."""
    cases = [
        {"fixed": {"client": 42}},
        {"values": {"status": {"Escalated": 7}}},
        {"date_format": 2026},
        {"offsets": "+0000"},
    ]
    for i, patch in enumerate(cases):
        p = tmp_path / f"bad_field_{i}.json"
        doc = new_matches("servicenow")
        doc.update(patch)
        p.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(CannotMatch):
            load_matches(p, "servicenow")


def test_save_and_load_matches_round_trip(tmp_path: Path) -> None:
    """A full matches dict round-trips cleanly through save_matches and load_matches."""
    p = tmp_path / "sub" / "matches.json"
    original = new_matches("servicenow")
    original["columns"] = {"state": "TicketStatus", "contact_type": None}
    original["fixed"] = {"client": "Demo AG"}
    original["values"] = {"status": {"Escalated": "in_progress"}}
    original["date_format"] = "%d.%m.%Y %H:%M"
    original["encoding"] = "cp1252"
    original["delimiter"] = ";"
    original["offsets"] = ["+0000"]

    backup = save_matches(p, original)
    assert backup is None

    loaded = load_matches(p, "servicenow")
    assert loaded["map"] == "servicenow"
    assert loaded["saved"] != ""
    for key in ("columns", "fixed", "values", "date_format", "encoding", "delimiter", "offsets"):
        assert loaded[key] == original[key]


def test_save_matches_twice_keeps_valid_bak_copy(tmp_path: Path) -> None:
    """Saving twice to the same path keeps the earlier version as a .bak file and both files are valid JSON."""
    p = tmp_path / "matches.json"
    first = new_matches("servicenow")
    first["columns"]["state"] = "FirstStatus"
    second = new_matches("servicenow")
    second["columns"]["state"] = "SecondStatus"

    assert save_matches(p, first) is None
    backup = save_matches(p, second)

    assert backup is not None
    assert backup.exists()
    assert backup.suffix == ".bak"
    assert isinstance(json.loads(backup.read_text(encoding="utf-8")), dict)
    assert isinstance(json.loads(p.read_text(encoding="utf-8")), dict)
    assert load_matches(backup, "servicenow")["columns"]["state"] == "FirstStatus"
    assert load_matches(p, "servicenow")["columns"]["state"] == "SecondStatus"


# ---------------------------------------------------------------------------
# 14, 15, 16. effective immutability, invalid answer code, describe, Question
# ---------------------------------------------------------------------------


def test_effective_never_mutates_base_map() -> None:
    """effective() leaves the base map completely untouched even with all match sections populated."""
    base = mapped.load_map("servicenow")
    snapshot = copy.deepcopy(base)
    matches = new_matches("servicenow")
    matches["columns"] = {
        "number": "TicketNo",
        "category": None,
        "contact_type": None,
        "assigned_to": "Agent",
        "caller_id": None,
    }
    matches["fixed"] = {"client": "Demo AG", "type": "incident"}
    matches["values"] = {"status": {"Escalated": "in_progress"}, "sla_resolution_met": {"Ja": "true"}}
    matches["date_format"] = "%Y-%m-%d %H:%M:%S %z"
    matches["offsets"] = ["+0100"]
    matches["encoding"] = "cp1252"
    matches["delimiter"] = ";"

    eff = effective(base, matches)
    assert base == snapshot

    eff["columns"]["ticket_id"] = "MUTATED"
    eff["values"]["status"]["map"]["Extra"] = "open"
    assert base == snapshot
    assert effective(base, None) == snapshot


def test_answer_with_unoffered_code_raises_cannot_match(tmp_path: Path) -> None:
    """Calling answer() with a code not present in q.options raises CannotMatch and does not mutate matches."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "bad_code.csv", _drop_cols([_row_from_map(base)], "state"))
    matches = new_matches("servicenow")
    q = questions(csv_path, base, matches)[0]
    before = copy.deepcopy(matches)

    with pytest.raises(CannotMatch):
        answer(matches, q, "col:NonExistentChoice")
    assert matches == before


def test_describe_gives_one_plain_line_per_saved_answer() -> None:
    """describe() returns one plain-language line per saved answer across all match sections."""
    assert describe(new_matches("servicenow")) == []

    matches = new_matches("servicenow")
    matches["columns"] = {"state": "TicketStatus", "contact_type": None}
    matches["fixed"] = {"client": "Demo AG"}
    matches["values"] = {"status": {"Escalated": "in_progress"}, "channel": {"Fax": ""}}
    matches["date_format"] = "%d.%m.%Y %H:%M"
    matches["encoding"] = "cp1252"
    matches["delimiter"] = ";"
    matches["offsets"] = ["+0000"]

    lines = describe(matches)
    assert len(lines) == 9
    assert "'state' is read from the column 'TicketStatus'" in lines
    assert "'contact_type': not in this export" in lines
    assert "every ticket's client is 'Demo AG'" in lines
    assert "status 'Escalated' means 'in_progress'" in lines
    assert "channel 'Fax' means 'not known'" in lines
    assert "dates are read as %d.%m.%Y %H:%M" in lines
    assert "the file is read as cp1252" in lines
    assert "columns are separated by semicolons (;)" in lines
    assert "time zone(s) ['+0000'] are the service's local time" in lines


def test_question_to_dict_and_from_dict_round_trip(tmp_path: Path) -> None:
    """Question.to_dict() and Question.from_dict() preserve all question fields."""
    base = mapped.load_map("servicenow")
    csv_path = _write_csv(tmp_path / "q_roundtrip.csv", _drop_cols([_row_from_map(base)], "company"))
    q = questions(csv_path, base, new_matches("servicenow"))[0]

    restored = Question.from_dict(q.to_dict())
    assert restored == q
