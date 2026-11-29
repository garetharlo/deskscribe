"""Step 15: the local page (made-up demo data only). The server runs in a thread on port 0 with a tmp work folder."""
from __future__ import annotations

import csv
import http.client
import re
import threading
import zipfile
from pathlib import Path
from urllib.parse import urlencode

import pytest

from servicebrief import batch, page
from tools import export_styles, make_demo_data

DEMO = Path(__file__).resolve().parent.parent / "data" / "demo"
LIN, VEL = "Lindenquell Versand GmbH", "Veltora Metallbau AG"
MONTH = "2026-10"


@pytest.fixture(scope="module")
def demo_rows():
    with open(DEMO / "tickets.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = []
    for client in (LIN, VEL):
        out += [r for r in rows if r["client"] == client and r["opened_at"][:7] == MONTH][:12]
    return out


@pytest.fixture
def server(tmp_path):
    srv = page.make_server(0, tmp_path / "work")
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def request(srv, method, path, body=None, headers=None, host=None):
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    h = {"Host": host or f"127.0.0.1:{port}"}
    h.update(headers or {})
    conn.request(method, path, body=body, headers=h)
    resp = conn.getresponse()
    data = resp.read()
    out = (resp.status, dict(resp.getheaders()), data.decode("utf-8", "replace") if "text" in resp.getheader(
        "Content-Type", "") else data)
    conn.close()
    return out


def multipart(fields, files):
    """fields {name: value}; files [(field, filename, bytes)]"""
    b = "----servicebrieftest"
    parts = []
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, fn, data in files:
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\n'
                     f'Content-Type: application/octet-stream\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={b}"}


def post_check(srv, fields, files, **kw):
    f = {"token": srv.token}
    f.update(fields)
    body, h = multipart(f, files)
    return request(srv, "POST", "/check", body, h, **kw)


def sla_files():
    return [("sla", f"{c}.toml", (DEMO / f"sla_{c}.toml").read_bytes()) for c in ("lindenquell", "veltora")]


def servicenow_export(tmp_path, rows):
    staff = {c: make_demo_data.STAFF_NAMES_BY_CLIENT[c] for c in (LIN, VEL)}
    path = export_styles.write_servicenow_export(rows, tmp_path / "sn", 5, staff)
    return path, path.parent / "caller_names.txt"


def run_folders(srv):
    return sorted(p for p in srv.work.iterdir() if p.is_dir())


def location_run(resp):
    return re.fullmatch(r"/run/(.+)", resp[1]["Location"]).group(1)


# ---------------------------------------------------------------------------------------------------------------

def test_full_run_servicenow(server, tmp_path, demo_rows):
    export, _callers = servicenow_export(tmp_path, demo_rows)
    resp = request(server, "GET", "/")
    assert resp[0] == 200 and "Check the files" in resp[2] and server.token in resp[2]
    assert "sent to Anthropic" in resp[2] or "Anthropic" in resp[2]  # the cloud privacy line is shown

    resp = post_check(server, {"tool": "servicenow", "export_lang": "en", "month": MONTH, "language": "en",
                               "commentary": "rules"},
                      [("export", "my export.csv", export.read_bytes())] + sla_files())
    assert resp[0] == 303, resp[2]
    run_id = location_run(resp)
    s2 = request(server, "GET", f"/run/{run_id}")
    assert s2[0] == 200
    counts = {}
    for r in demo_rows:
        if r["status"] != "cancelled" and (r["opened_at"][:7] == MONTH or r["resolved_at"][:7] == MONTH):
            counts[r["client"]] = counts.get(r["client"], 0) + 1
    for client, n in counts.items():
        assert client in s2[2] and f"{n} ticket(s) opened or resolved in {MONTH}" in s2[2]
    assert s2[2].count('type=checkbox name=client') == 2

    run = server.work / run_id
    names_file = (run / "inputs" / "names_for_leak_check.txt").read_text(encoding="utf-8")
    from servicebrief.readers import mapped
    _, _, reader_names, _ = mapped.read(export, "servicenow")
    assert reader_names and reader_names <= set(names_file.splitlines())

    form = urlencode({"token": server.token, "client": ["0", "1"]}, doseq=True)
    done = request(server, "POST", f"/make/{run_id}", form.encode(),
                   {"Content-Type": "application/x-www-form-urlencoded"})
    assert done[0] == 303, done[2]
    s3 = request(server, "GET", done[1]["Location"])
    assert s3[0] == 200 and "2 ready, 0 with a problem" in s3[2], s3[2]
    assert "Nothing was sent anywhere" in s3[2] and str(run.resolve()) in s3[2].replace("&#x27;", "'")

    # the same inputs straight through batch.run give the same statuses
    direct_rows, _ = batch.run(run / "inputs" / "tickets_common.csv", MONTH, run / "inputs" /
                               "names_for_leak_check.txt", tmp_path / "direct", sla_dir=run / "inputs" / "sla",
                               clients=sorted(counts), log=lambda _: None)
    state = page.read_state(run)
    mine = [(r["client"], r["status"], r["problem"], r["client_copy"], r["internal_copy"]) for r in state["rows"]]
    theirs = [(r.client, r.status, r.problem, r.client_copy, r.internal_copy) for r in direct_rows]
    assert mine == theirs

    z = request(server, "GET", f"/zip/{run_id}")
    assert z[0] == 200 and z[1]["Content-Type"] == "application/zip" and "attachment" in z[1]["Content-Disposition"]
    zpath = tmp_path / "got.zip"
    zpath.write_bytes(z[2])
    with zipfile.ZipFile(zpath) as zf:
        got = set(zf.namelist())
    assert f"summary_{MONTH}.xlsx" in got
    for row in state["rows"]:
        assert row["client_copy"] in got and row["internal_copy"] in got
    assert len(got) == 5

    xl = request(server, "GET", f"/download/{run_id}/summary_{MONTH}.xlsx")
    assert xl[0] == 200 and xl[1]["Content-Type"].endswith("spreadsheetml.sheet")
    docx = request(server, "GET", f"/download/{run_id}/{state['rows'][0]['client_copy']}")
    assert docx[0] == 200 and docx[1]["Content-Type"].endswith("wordprocessingml.document")

    again = request(server, "POST", f"/make/{run_id}", form.encode(),
                    {"Content-Type": "application/x-www-form-urlencoded"})
    assert again[0] == 409  # no second run over a finished one


def test_common_format_german_one_client(server):
    resp = post_check(server, {"tool": "common", "export_lang": "en", "month": "2026-10", "language": "de",
                               "commentary": "rules"},
                      [("export", "tickets.csv", (DEMO / "tickets.csv").read_bytes()),
                       ("names_file", "staff_names.txt", (DEMO / "staff_names.txt").read_bytes()),
                       ("sla", "sla_veltora.toml", (DEMO / "sla_veltora.toml").read_bytes())])
    assert resp[0] == 303, resp[2]
    run_id = location_run(resp)
    s2 = request(server, "GET", f"/run/{run_id}")
    assert VEL in s2[2]
    # pick only the first client that is Veltora
    state = page.read_state(server.work / run_id)
    pick = [i for i, c in enumerate(state["clients"]) if c["name"] == VEL]
    assert pick
    form = urlencode({"token": server.token, "client": [str(pick[0])]}, doseq=True)
    done = request(server, "POST", f"/make/{run_id}", form.encode(),
                   {"Content-Type": "application/x-www-form-urlencoded"})
    assert done[0] == 303, done[2]
    reports = server.work / run_id / "reports"
    assert (reports / "summary_2026-10.xlsx").exists()
    assert len(list(reports.glob("*.docx"))) == 2


def test_broken_export_stops_with_reader_message(server, tmp_path, demo_rows):
    export, _ = servicenow_export(tmp_path, demo_rows)
    with open(export, newline="", encoding="utf-8") as f:
        table = list(csv.reader(f))
    col = table[0].index("priority") if "priority" in table[0] else 1
    dropped = table[0][col]
    for row in table:
        del row[col]
    broken = tmp_path / "broken.csv"
    with open(broken, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(table)
    resp = post_check(server, {"tool": "servicenow", "month": MONTH}, [("export", "broken.csv", broken.read_bytes())])
    # Step 16: a missing column is no longer a dead end: the page asks which column holds it (match my columns)
    s = request(server, "GET", f"/run/{location_run(resp)}")[2] if resp[0] == 303 else resp[2]
    assert "match your columns" in s and "Traceback" not in s
    assert f"no column &#x27;{dropped}&#x27;" in s or f"no column '{dropped}'" in s
    for run in run_folders(server):
        assert not list((run / "reports").iterdir())  # nothing was made
        assert page.read_state(run)["stage"] == "match"


def test_refusals(server, tmp_path, demo_rows):
    port = server.server_address[1]
    assert request(server, "GET", "/", host="evil.example.com")[0] == 403
    assert request(server, "GET", "/", host=f"evil.example.com:{port}")[0] == 403
    assert request(server, "GET", "/", host=f"localhost:{port}")[0] == 200
    # a POST without the token
    body, h = multipart({"tool": "common", "month": MONTH}, [("export", "t.csv", b"x")])
    assert request(server, "POST", "/check", body, h)[0] == 403
    assert request(server, "POST", "/check", *multipart({"token": "wrong"}, []))[0] == 403
    assert request(server, "POST", "/make/20260101-000000", b"client=0",
                   {"Content-Type": "application/x-www-form-urlencoded"})[0] == 403
    assert not server.work.exists() or run_folders(server) == []  # the refused posts saved nothing

    # path traversal on download
    export, _ = servicenow_export(tmp_path, demo_rows)
    resp = post_check(server, {"tool": "servicenow", "month": MONTH, "commentary": "rules"},
                      [("export", "e.csv", export.read_bytes())] + sla_files())
    run_id = location_run(resp)
    run = server.work / run_id
    form = urlencode({"token": server.token, "client": ["0"]}, doseq=True)
    assert request(server, "POST", f"/make/{run_id}", form.encode(),
                   {"Content-Type": "application/x-www-form-urlencoded"})[0] == 303
    secret = run / "state.json"
    assert secret.exists()
    for path in (f"/download/{run_id}/../state.json", f"/download/{run_id}/%2e%2e/state.json",
                 f"/download/{run_id}/%2E%2E%2Fstate.json", f"/download/{run_id}/..%5Cstate.json",
                 f"/download/{run_id}/{str(secret).replace(chr(92), '/')}",
                 f"/download/{run_id}/%2F" + str(secret).replace("\\", "/").lstrip("/").replace(":", "%3A"),
                 f"/download/{run_id}/inputs/names_for_leak_check.txt",
                 "/download/..%2F..%2Fx/a", "/download/not-a-run/a", f"/zip/{run_id}x"):
        status = request(server, "GET", path)[0]
        assert status in (403, 404), (path, status)
    assert request(server, "GET", f"/download/{run_id}/summary_{MONTH}.xlsx")[0] == 200


def test_upload_over_limit(server, monkeypatch):
    monkeypatch.setattr(page, "MAX_UPLOAD", 2000)
    body, h = multipart({"token": server.token, "tool": "common", "month": MONTH},
                        [("export", "big.csv", b"a,b\n" * 1000)])
    resp = request(server, "POST", "/check", body, h)
    assert resp[0] == 413
    assert "too big" in resp[2] and "limit" in resp[2] and "Nothing was saved" in resp[2]
    assert not server.work.exists() or run_folders(server) == []


def test_no_names_stops_plainly(server, tmp_path):
    # a common-format export, no names list: the reader gives no names, so the leak check has none
    resp = post_check(server, {"tool": "common", "month": MONTH, "commentary": "rules"},
                      [("export", "t.csv", (DEMO / "tickets.csv").read_bytes())])
    assert resp[0] == 200 and "Stopped:" in resp[2] and "leak check needs names" in resp[2]
    assert "Traceback" not in resp[2]
    for run in run_folders(server):
        assert not list((run / "reports").iterdir())


def test_empty_names_list_stops_plainly(server):
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "t.csv", (DEMO / "tickets.csv").read_bytes()),
                       ("names_file", "names.txt", b"# nothing here\n\n")])
    assert "leak check needs names" in resp[2]


def test_upload_name_cleanup(server, tmp_path):
    inputs = tmp_path / "inputs"
    p = page.save_upload(inputs, "../../evil.csv", b"1")
    assert p.parent == inputs and p.name == "evil.csv"
    p2 = page.save_upload(inputs, "..\\..\\evil.csv", b"2")
    assert p2.parent == inputs and p2.name == "evil-2.csv" and p.read_bytes() == b"1"
    assert page.save_upload(inputs, "we<ird>:na?me.txt", b"x").name == "we_ird__na_me.txt"
    assert page.save_upload(inputs, "..", b"x").parent == inputs
    assert sorted(x.name for x in tmp_path.iterdir()) == ["inputs"]

    # through the page: the hostile name lands inside this run's inputs/
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "../../evil.csv", (DEMO / "tickets.csv").read_bytes()),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes())])
    run = server.work / location_run(resp)
    assert (run / "inputs" / "evil.csv").is_file()
    assert not (server.work.parent / "evil.csv").exists() and not (server.work / "evil.csv").exists()


def test_wrong_file_kind_is_refused(server):
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "t.csv", b"x"), ("sla", "settings.txt", b"x")])
    assert "Stopped:" in resp[2] and ".toml" in resp[2]


def test_runs_get_their_own_folders(tmp_path):
    work = tmp_path / "w"
    a, b = page.new_run(work), page.new_run(work)
    assert a != b and (a / "inputs").is_dir() and (b / "reports").is_dir()
    assert re.fullmatch(r"\d{8}-\d{6}(-\d+)?", b.name)


def test_main_starts_and_prints_address(tmp_path, capsys, monkeypatch):
    started = {}

    def fake_serve(self):
        started["port"] = self.server_address[1]
        raise KeyboardInterrupt

    monkeypatch.setattr(page.ThreadingHTTPServer, "serve_forever", fake_serve)
    assert page.main(["--port", "0", "--no-browser", "--work", str(tmp_path / "w")]) == 0
    out = capsys.readouterr().out
    assert f"http://127.0.0.1:{started['port']}/" in out


def test_server_listens_on_localhost_only(tmp_path):
    srv = page.make_server(0, tmp_path)
    try:
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.server_close()



# --- checker review fixes (Step 15) ---------------------------------------------------------------------------

def _common_csv(rows, client=None) -> bytes:
    import io
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow(dict(r, client=client) if client else r)
    return buf.getvalue().encode("utf-8")


def _make(server, run_id, picks):
    form = urlencode({"token": server.token, "client": [str(i) for i in picks]}, doseq=True)
    return request(server, "POST", f"/make/{run_id}", form.encode(),
                   {"Content-Type": "application/x-www-form-urlencoded"})


def test_second_make_inside_the_lock_never_runs_twice(server, demo_rows):
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "t.csv", _common_csv(demo_rows)),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes())] + sla_files())
    run = server.work / location_run(resp)
    with page._lock:
        page.make_reports(run, [0])
    made = {p.name: p.stat().st_mtime_ns for p in (run / "reports").iterdir()}
    # a second submit that passed the first stage test before the lock: make_reports itself refuses
    with pytest.raises(page.Stop, match="already made"):
        with page._lock:
            page.make_reports(run, [0, 1])
    assert {p.name: p.stat().st_mtime_ns for p in (run / "reports").iterdir()} == made


def test_client_names_are_escaped(server, demo_rows):
    evil = "<script>alert(1)</script> AG"
    rows = [r for r in demo_rows if r["client"] == VEL]
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "t.csv", _common_csv(rows, evil)),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes())])
    assert resp[0] == 303, resp[2]
    run_id = location_run(resp)
    s2 = request(server, "GET", f"/run/{run_id}")[2]
    assert "<script>" not in s2 and "&lt;script&gt;" in s2
    assert _make(server, run_id, [0])[0] == 303
    s3 = request(server, "GET", f"/run/{run_id}")[2]
    assert "<script>" not in s3 and "&lt;script&gt;" in s3


def test_german_interface_export_uses_the_german_map(server, tmp_path, demo_rows):
    from servicebrief.readers.mapped import load_map
    from tests.test_readers_german import germanise
    export, _ = servicenow_export(tmp_path, demo_rows)
    de = tmp_path / "de.csv"
    germanise(export, de, load_map("servicenow"), load_map("servicenow_de"))
    resp = post_check(server, {"tool": "servicenow", "export_lang": "de", "month": MONTH},
                      [("export", "de.csv", de.read_bytes())])
    assert resp[0] == 303, resp[2]
    en_run = post_check(server, {"tool": "servicenow", "export_lang": "en", "month": MONTH},
                        [("export", "en.csv", export.read_bytes())])
    a = (server.work / location_run(resp) / "inputs" / "tickets_common.csv").read_bytes()
    b = (server.work / location_run(en_run) / "inputs" / "tickets_common.csv").read_bytes()
    assert a == b
    # the German export read as English stops plainly
    wrong = post_check(server, {"tool": "servicenow", "export_lang": "en", "month": MONTH},
                       [("export", "de.csv", de.read_bytes())])
    assert "Stopped:" in wrong[2] and "missing column" in wrong[2]


def test_choices_reach_batch_run(server, demo_rows, monkeypatch):
    seen = {}

    def fake_run(tickets, month, names, out, **kw):
        seen.update(kw, month=month)
        raise ValueError("stopped on purpose")

    monkeypatch.setattr(page.batch, "run", fake_run)
    hours = b"client,date,team,hours\n"
    resp = post_check(server, {"tool": "common", "month": MONTH, "language": "de", "commentary": "none"},
                      [("export", "t.csv", _common_csv(demo_rows)),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes()),
                       ("notes", "n1.txt", b"x"), ("branding", "b.toml", b"x"), ("hours", "h.csv", hours)]
                      + sla_files())
    run_id = location_run(resp)
    r = _make(server, run_id, [1])
    assert r[0] == 200 and "stopped on purpose" in r[2]
    run = server.work / run_id
    assert seen["language"] == "de" and seen["commentary"] == "none" and seen["pdf"] is False
    assert seen["month"] == MONTH and seen["clients"] == [page.read_state(run)["clients"][1]["name"]]
    for k in ("sla_dir", "notes_dir", "branding_dir"):
        assert Path(seen[k]).parent == run / "inputs"
    assert Path(seen["hours"]).read_bytes() == hours


def test_bad_month_stops_plainly(server, demo_rows):
    for month in ("2026-13", "26-10", ""):
        resp = post_check(server, {"tool": "common", "month": month},
                          [("export", "t.csv", _common_csv(demo_rows))])
        assert resp[0] == 200 and "Stopped:" in resp[2] and "Pick the month" in resp[2]


def test_negative_length_and_nul_name(server, demo_rows):
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("POST", "/check", skip_host=True)
    conn.putheader("Host", f"127.0.0.1:{port}")
    conn.putheader("Content-Length", "-1")
    conn.endheaders()
    assert conn.getresponse().status == 400  # answered at once, no thread left waiting
    conn.close()
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "t.csv", _common_csv(demo_rows)),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes())] + sla_files())
    run_id = location_run(resp)
    assert _make(server, run_id, [0])[0] == 303
    assert request(server, "GET", f"/download/{run_id}/summary_{MONTH}.xlsx%00")[0] == 404


def test_windows_device_names_are_not_lost(tmp_path):
    for name in ("NUL", "nul.csv", "CON.txt", "com1.csv", "LPT9"):
        p = page.save_upload(tmp_path, name, b"data")
        assert p.parent == tmp_path and p.read_bytes() == b"data", name
        assert p.name.startswith("_")
    assert page.clean_name("console.csv") == "console.csv"


def test_two_names_lists_are_refused(server, demo_rows):
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "t.csv", _common_csv(demo_rows)), ("names_file", "a.txt", b"Anna Muster\n"),
                       ("names_file", "b.txt", b"Ben Muster\n")])
    assert "Stopped:" in resp[2] and "one staff names list" in resp[2]


def test_name_starting_with_hash_is_kept(server, tmp_path, demo_rows, monkeypatch):
    real = page.mapped.read

    def read_with_hash_name(*a, **kw):
        rows, rejects, names, notes = real(*a, **kw)
        return rows, rejects, set(names) | {"#Hash Person"}, notes

    monkeypatch.setattr(page.mapped, "read", read_with_hash_name)
    export, _ = servicenow_export(tmp_path, demo_rows)
    resp = post_check(server, {"tool": "servicenow", "month": MONTH}, [("export", "e.csv", export.read_bytes())])
    run = server.work / location_run(resp)
    from servicebrief import leakcheck
    # read back as the batch reads it: the name is still there (not swallowed as a comment line)
    assert "Hash Person" in leakcheck.read_names(run / "inputs" / "names_for_leak_check.txt")


def test_cloud_note_names_the_page_choice(server):
    s1 = request(server, "GET", "/")[2]
    assert "--commentary" not in s1 and "With Claude (cloud)" in s1


# --- try-out: English export with "German" picked --------------------------------------------

def test_wrong_column_language_says_which_choice_fits(server, tmp_path, demo_rows):
    export, _ = servicenow_export(tmp_path, demo_rows)
    resp = post_check(server, {"tool": "servicenow", "export_lang": "de", "month": MONTH, "language": "de",
                               "commentary": "none"},
                      [("export", "e.csv", export.read_bytes())])
    text = resp[2].replace("&quot;", '"')
    assert "Stopped:" in text and "could not be read as a ServiceNow with German column names" in text
    assert 'choose "ServiceNow" and "English"' in text
    assert "Details:" in text and "missing column" in text
    # the choices are kept (files cannot be): German column names, October, German report, empty commentary
    assert '<option value="de" selected>German</option>' in resp[2]
    assert f'value="{MONTH}"' in resp[2]
    assert 'value="none" checked' in resp[2]
    assert "please choose the files again" in resp[2]


def test_wrong_tool_says_which_tool_fits(server, tmp_path, demo_rows):
    export, _ = servicenow_export(tmp_path, demo_rows)
    resp = post_check(server, {"tool": "jira", "export_lang": "en", "month": MONTH},
                      [("export", "e.csv", export.read_bytes())])
    text = resp[2].replace("&quot;", '"')
    assert 'Its columns fit ServiceNow with English column names: choose "ServiceNow" and "English"' in text
    assert '<option value="jira" selected>' in resp[2]


def test_file_that_fits_no_tool_says_so(server):
    resp = post_check(server, {"tool": "servicenow", "month": MONTH}, [("export", "e.csv", b"a,b\n1,2\n")])
    assert "do not fit any of the five tools" in resp[2]


def test_column_language_label_is_clear(server):
    s1 = request(server, "GET", "/")[2]
    assert "Column names in the export" in s1 and "not the report language" in s1
    assert "Interface language" not in s1


# --- try-out: only one client's SLA file chosen ----------------------------------------------

def test_missing_sla_file_warned_before_and_explained_after(server, demo_rows):
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "t.csv", _common_csv(demo_rows)),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes()),
                       ("sla", "sla_lindenquell.toml", (DEMO / "sla_lindenquell.toml").read_bytes())])
    run_id = location_run(resp)
    s2 = request(server, "GET", f"/run/{run_id}")[2]
    # the warning stands next to Veltora only, before anything is made
    vel = s2[s2.index(VEL):]
    lin = s2[s2.index(LIN):s2.index(VEL)] if s2.index(LIN) < s2.index(VEL) else s2[s2.index(LIN):]
    assert "No SLA settings file chosen for this client" in vel.split("</label>")[0]
    assert "No SLA settings file chosen" not in lin.split("</label>")[0]
    assert _make(server, run_id, [0, 1])[0] == 303
    s3 = request(server, "GET", f"/run/{run_id}")[2].replace("&quot;", '"')
    assert "1 ready, 1 with a problem" in s3
    assert 'add this client\'s SLA settings file (.toml) under "SLA settings files"' in s3.replace("&#x27;", "'")
    assert "python -m" not in s3 and "--sla-dir" not in s3 and "--allow" not in s3


def test_no_sla_files_at_all_reads_plainly(server, demo_rows):
    resp = post_check(server, {"tool": "common", "month": MONTH},
                      [("export", "t.csv", _common_csv(demo_rows)),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes())])
    run_id = location_run(resp)
    assert _make(server, run_id, [0])[0] == 303
    s3 = request(server, "GET", f"/run/{run_id}")[2]
    assert "no SLA settings files were chosen" in s3 and "--sla-dir" not in s3


def test_words_that_are_not_people_reach_the_leak_check(server, demo_rows, monkeypatch):
    seen = {}

    def fake_run(*a, **kw):
        seen.update(kw)
        raise ValueError("stopped on purpose")

    monkeypatch.setattr(page.batch, "run", fake_run)
    resp = post_check(server, {"tool": "common", "month": MONTH, "allow": "Berger\r\n\r\n Team Nord \r\n"},
                      [("export", "t.csv", _common_csv(demo_rows)),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes())])
    _make(server, location_run(resp), [0])
    assert seen["allow"] == ["Berger", "Team Nord"]
    # kept after a stop too
    stop = post_check(server, {"tool": "common", "month": "bad", "allow": "Berger"},
                      [("export", "t.csv", _common_csv(demo_rows))])
    assert ">Berger</textarea>" in stop[2]


def test_every_page_advice_has_no_command_line():
    for text in page.PAGE_ADVICE.values():
        assert "python -m" not in text and "--" not in text
    assert set(page.PAGE_ADVICE) <= set(batch.ADVICE)
