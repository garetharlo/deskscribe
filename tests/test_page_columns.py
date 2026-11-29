"""Step 16: "match my columns" on the local page (made-up demo data only)."""
from __future__ import annotations

import csv
import html as htmllib
import io
import re
from urllib.parse import urlencode

from servicebrief.readers import mapped, matching
from tests.test_page import (MONTH, demo_rows, location_run, post_check, request,  # noqa: F401
                             server, servicenow_export, sla_files)

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
BASE = {"tool": "servicenow", "export_lang": "en", "month": MONTH, "language": "en", "commentary": "rules"}


def odd_export(tmp_path, rows, name="sn"):
    """A ServiceNow export with the client column renamed to 'Kunde' and one unknown status value."""
    export, _ = servicenow_export(tmp_path / name, rows)
    with open(export, newline="", encoding="utf-8-sig") as f:
        table = list(csv.reader(f))
    head = table[0]
    head[head.index("company")] = "Kunde"
    si = head.index("state")
    for r in table[1:]:
        if r[si] == "Closed":
            r[si] = "Pending Karma"
            break
    else:
        raise AssertionError("no Closed row in the demo data")
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator="\n").writerows(table)
    return out.getvalue().encode("utf-8")


def questions_in(page_html):
    """[(legend, [(value, label)])] from the match screen."""
    out = []
    for fs in re.findall(r"<fieldset>(.*?)</fieldset>", page_html, re.S):
        legend = re.search(r"<legend>(.*?)</legend>", fs, re.S).group(1)
        opts = [(htmllib.unescape(v), htmllib.unescape(t)) for v, t in
                re.findall(r'<input type=radio name=q\d+ value="([^"]*)"(?: checked)?> (.*?)</label>', fs, re.S)]
        opts += [(htmllib.unescape(v), htmllib.unescape(t)) for v, t in  # long lists are a drop-down
                 re.findall(r'<option value="([^"]+)"(?: selected)?>(.*?)</option>', fs, re.S)]
        out.append((htmllib.unescape(legend), opts))
    return out


def run_of(page_html):
    return re.search(r'action="/match/([^"]+)"', page_html).group(1)


def post_match(srv, run_id, answers, texts=None, token=None):
    f = {"token": srv.token if token is None else token}
    f.update({f"q{i}": a for i, a in enumerate(answers) if a is not None})
    f.update({f"t{i}": t for i, t in (texts or {}).items()})
    return request(srv, "POST", f"/match/{run_id}", urlencode(f).encode(), FORM)


def start(srv, data, extra=None):
    return post_check(srv, dict(BASE, **(extra or {})), [("export", "export.csv", data)] + sla_files())


def answer_round(srv, resp):
    """Answer the questions on a match screen with the sensible choices."""
    run_id = run_of(resp[2])
    ans = []
    for legend, opts in questions_in(resp[2]):
        values = [v for v, _ in opts]
        if "col:Kunde" in values:
            ans.append("col:Kunde")
        elif "closed" in values:
            ans.append("closed")
        else:
            raise AssertionError(legend)
    return post_match(srv, run_id, ans), run_id


def expected_counts(demo_rows):
    counts = {}
    for r in demo_rows:
        if r["status"] != "cancelled" and (r["opened_at"][:7] == MONTH or r["resolved_at"][:7] == MONTH):
            counts[r["client"]] = counts.get(r["client"], 0) + 1
    return counts


def go_through(srv, data, demo_rows, extra=None):
    resp = start(srv, data, extra)
    assert resp[0] == 200 and "match your columns" in resp[2], resp[2][:600]
    q1 = questions_in(resp[2])
    assert len(q1) == 1 and "company" in q1[0][0]
    resp2, _ = answer_round(srv, resp)
    assert resp2[0] == 200 and "match your columns" in resp2[2]
    q2 = questions_in(resp2[2])
    assert len(q2) == 1 and "Pending Karma" in q2[0][0]
    done, run_id = answer_round(srv, resp2)
    assert done[0] == 303 and done[1]["Location"] == f"/run/{run_id}", done[2]
    s2 = request(srv, "GET", f"/run/{run_id}")
    for client, n in expected_counts(demo_rows).items():
        assert client in s2[2] and f"{n} ticket(s) opened or resolved in {MONTH}" in s2[2]
    return s2, run_id


def test_two_rounds_then_screen2_and_saved_file(server, tmp_path, demo_rows):
    s2, run_id = go_through(server, odd_export(tmp_path, demo_rows), demo_rows)
    mfile = server.work / "column_matches" / "servicenow.json"
    assert mfile.is_file()
    saved = matching.load_matches(mfile, "servicenow")
    assert saved["columns"] == {"company": "Kunde"}
    assert saved["values"] == {"status": {"Pending Karma": "closed"}}
    assert "Your saved column matches" in s2[2] and "column_matches" in s2[2]
    assert "&#x27;company&#x27; is read from the column &#x27;Kunde&#x27;" in s2[2]
    form = urlencode({"token": server.token, "client": ["0", "1"]}, doseq=True)
    done = request(server, "POST", f"/make/{run_id}", form.encode(), FORM)
    assert done[0] == 303, done[2]


def test_second_run_asks_nothing_and_lists_saved(server, tmp_path, demo_rows):
    go_through(server, odd_export(tmp_path, demo_rows, "a"), demo_rows)
    resp = start(server, odd_export(tmp_path, demo_rows, "b"))
    assert resp[0] == 303, resp[2][:600]
    s2 = request(server, "GET", resp[1]["Location"])
    assert "Your saved column matches" in s2[2] and "Kunde" in s2[2] and "Pending Karma" in s2[2]


def test_ask_again_keeps_a_backup(server, tmp_path, demo_rows):
    go_through(server, odd_export(tmp_path, demo_rows, "a"), demo_rows)
    resp = start(server, odd_export(tmp_path, demo_rows, "b"), {"ask_again": "1"})
    assert resp[0] == 200 and "match your columns" in resp[2]
    r2, _ = answer_round(server, resp)
    done, _ = answer_round(server, r2)
    assert done[0] == 303
    folder = server.work / "column_matches"
    assert (folder / "servicenow.json").is_file()
    assert len(list(folder.glob("servicenow.json.*.bak"))) == 1


def test_unanswered_question_shows_same_screen_and_saves_nothing(server, tmp_path, demo_rows):
    resp = start(server, odd_export(tmp_path, demo_rows))
    again = post_match(server, run_of(resp[2]), [None])
    assert again[0] == 200 and "match your columns" in again[2] and 'class="stop"' in again[2]
    assert "Please answer every question" in again[2] and "company" in again[2]
    assert not (server.work / "column_matches").exists()


def test_bad_option_code_in_round_two(server, tmp_path, demo_rows):
    resp = start(server, odd_export(tmp_path, demo_rows))
    r2, run_id = answer_round(server, resp)
    bad = post_match(server, run_id, ["nonsense"])
    assert bad[0] == 200 and 'class="stop"' in bad[2] and "not one of the choices" in bad[2]
    assert "Pending Karma" in bad[2]
    assert not (server.work / "column_matches").exists()


def test_bad_option_code_shows_stop_box(server, tmp_path, demo_rows):
    resp = start(server, odd_export(tmp_path, demo_rows))
    bad = post_match(server, run_of(resp[2]), ["col:nothing_like_it"])
    assert bad[0] == 200 and 'class="stop"' in bad[2] and "match your columns" in bad[2]
    assert not (server.work / "column_matches").exists()


def test_fixed_client_without_text_is_a_stop(server, tmp_path, demo_rows):
    resp = start(server, odd_export(tmp_path, demo_rows))
    run_id = run_of(resp[2])
    assert "fixed_client" in resp[2]
    bad = post_match(server, run_id, ["fixed_client"])
    assert bad[0] == 200 and 'class="stop"' in bad[2] and "Type the client" in bad[2]
    assert not (server.work / "column_matches").exists()


def test_match_needs_token_and_right_stage(server, tmp_path, demo_rows):
    resp = start(server, odd_export(tmp_path, demo_rows))
    run_id = run_of(resp[2])
    assert post_match(server, run_id, ["col:Kunde"], token="wrong")[0] == 403
    assert not (server.work / "column_matches").exists()
    export, _ = servicenow_export(tmp_path / "ok", demo_rows)
    fine = post_check(server, BASE, [("export", "e.csv", export.read_bytes())] + sla_files())
    assert fine[0] == 303
    assert post_match(server, location_run(fine), ["col:Kunde"])[0] == 409
    assert post_match(server, "20200101-000000", ["x"])[0] == 404


def test_excel_file_is_a_plain_stop_on_screen_1(server):
    resp = start(server, b"PK\x03\x04 pretend workbook")
    assert resp[0] == 200 and 'class="stop"' in resp[2] and "Excel file" in resp[2]
    assert "Check the files" in resp[2] and "match your columns" not in resp[2]
    assert 'value="servicenow" selected' in resp[2]  # choices kept


def test_wrong_tool_gives_todays_hint_without_questions(server, tmp_path, demo_rows):
    export, _ = servicenow_export(tmp_path / "w", demo_rows)
    resp = post_check(server, dict(BASE, tool="jira"), [("export", "e.csv", export.read_bytes())] + sla_files())
    assert resp[0] == 200 and "Its columns fit ServiceNow with English column names" in resp[2]
    assert "match your columns" not in resp[2]


def test_fitting_export_needs_no_questions_and_same_result(server, tmp_path, demo_rows):
    export, _ = servicenow_export(tmp_path / "f", demo_rows)
    resp = post_check(server, BASE, [("export", "e.csv", export.read_bytes())] + sla_files())
    assert resp[0] == 303
    run = server.work / location_run(resp)
    assert not (server.work / "column_matches").exists()
    s2 = request(server, "GET", f"/run/{run.name}")
    assert "Your saved column matches" not in s2[2]
    plain, _, _, _ = mapped.read(export, "servicenow")
    ref = tmp_path / "ref.csv"
    mapped.write(plain, ref)
    got = (run / "inputs" / "tickets_common.csv").read_text(encoding="utf-8")
    assert got == ref.read_text(encoding="utf-8")


def test_unreadable_saved_matches_stop_on_screen_1(server, tmp_path, demo_rows):
    folder = server.work / "column_matches"
    folder.mkdir(parents=True)
    (folder / "servicenow.json").write_text("{ not json", encoding="utf-8")
    export, _ = servicenow_export(tmp_path / "s", demo_rows)
    resp = post_check(server, BASE, [("export", "e.csv", export.read_bytes())] + sla_files())
    assert resp[0] == 200 and 'class="stop"' in resp[2] and "cannot be read" in resp[2]


def test_not_known_can_be_chosen_on_the_page(server, tmp_path, demo_rows):
    """The checker's review: the page used to refuse "not known (leave it empty)" as no answer at all."""
    export, _ = servicenow_export(tmp_path / "nk", demo_rows)
    with open(export, newline="", encoding="utf-8-sig") as f:
        table = list(csv.reader(f))
    ci = table[0].index("contact_type")
    table[1][ci] = "Voice"
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator="\n").writerows(table)
    resp = start(server, out.getvalue().encode("utf-8"))
    qs = questions_in(resp[2])
    assert len(qs) == 1 and "Voice" in qs[0][0] and matching.EMPTY in [v for v, _ in qs[0][1]]
    done = post_match(server, run_of(resp[2]), [matching.EMPTY])
    assert done[0] == 303, done[2][:600]
    saved = matching.load_matches(server.work / "column_matches" / "servicenow.json", "servicenow")
    assert saved["values"] == {"channel": {"Voice": ""}}


def test_rows_that_break_a_rule_are_not_called_a_wrong_file():
    from servicebrief import page
    words = page._reader_stop_words(None, "servicenow", "en", "ServiceNow export x cannot be read safely:\n"
                                    "1 row(s) do not fit the common format: INC1: status is 'closed' but ...")
    assert "The columns were read" in words and "could not be read as" not in words
    assert "INC1" in words  # the tickets are still named


def test_closed_without_resolved_choice_on_the_page(server, tmp_path, demo_rows):
    """the page asks once; "use the closed time" reads every ticket and says so."""
    export, _ = servicenow_export(tmp_path / "cl", demo_rows)
    with open(export, newline="", encoding="utf-8-sig") as f:
        table = list(csv.reader(f))
    h = table[0]
    si, ri, ci = h.index("state"), h.index("resolved_at"), h.index("closed_at")
    row = next(r for r in table[1:] if r[si] == "Closed" and r[ci])
    row[ri] = ""
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator="\n").writerows(table)
    resp = start(server, out.getvalue().encode("utf-8"))
    qs = questions_in(resp[2])
    assert len(qs) == 1 and "no resolved time" in qs[0][0]
    assert [v for v, _ in qs[0][1]] == ["stop", "use_closed"]
    done = post_match(server, run_of(resp[2]), ["use_closed"])
    assert done[0] == 303, done[2][:600]
    s2 = request(server, "GET", done[1]["Location"])[2]
    assert "their closed time is used instead (your choice)" in s2
    assert "closed time is used as the resolved time" in s2  # listed under the saved matches
