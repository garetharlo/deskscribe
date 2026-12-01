"""The page's boxes for the local model's address and name (made-up demo data only; no call leaves this computer)."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from servicebrief import commentary, page
from tests.test_page import (DEMO, MONTH, _common_csv, _make, demo_rows, location_run, post_check, request,  # noqa: F401
                             run_folders, server, sla_files)

REMOTE = "http://192.0.2.10:8890/v1"  # a documentation address: no real computer
WARNING = "address is not this computer"


def check(server, demo_rows, **fields):
    return post_check(server, {"tool": "common", "month": MONTH, "commentary": "local", **fields},
                      [("export", "t.csv", _common_csv(demo_rows)),
                       ("names_file", "n.txt", (DEMO / "staff_names.txt").read_bytes())] + sla_files())


def spy_on_run(monkeypatch):
    seen = {}

    def fake_run(*a, **kw):
        seen.update(kw)
        raise ValueError("stopped on purpose")

    monkeypatch.setattr(page.batch, "run", fake_run)
    return seen


def test_boxes_are_on_the_first_screen_and_shown_only_for_the_local_choice(server):
    s1 = request(server, "GET", "/")[2]
    assert 'name=local_url value=""' in s1 and 'name=local_model value=""' in s1
    assert commentary.DEFAULT_LOCAL_URL in s1 and commentary.DEFAULT_LOCAL_MODEL in s1
    assert ".lbox{display:none}.card:has(input[value=local]:checked) .lbox{display:block}" in s1


@pytest.mark.parametrize("fields,url,model", [
    ({"local_url": " http://127.0.0.1:11434/v1 ", "local_model": "llama3.1:8b"}, "http://127.0.0.1:11434/v1",
     "llama3.1:8b"),
    ({"local_url": "", "local_model": ""}, None, None),
    ({}, None, None),
])
def test_typed_values_reach_the_run(server, demo_rows, monkeypatch, fields, url, model):
    seen = spy_on_run(monkeypatch)
    _make(server, location_run(check(server, demo_rows, **fields)), [0])
    assert seen["commentary"] == "local" and seen["local_url"] == url and seen["model"] == model


@pytest.mark.parametrize("choice", ["rules", "none", "cloud"])
def test_boxes_are_ignored_for_the_other_choices(server, demo_rows, monkeypatch, choice):
    seen = spy_on_run(monkeypatch)
    run_id = location_run(check(server, demo_rows, commentary=choice, local_url="not an address",
                                local_model="llama3"))
    assert WARNING not in request(server, "GET", f"/run/{run_id}")[2]
    _make(server, run_id, [0])
    assert seen["local_url"] is None and seen["model"] is None


def test_typed_values_reach_the_model_server(server, demo_rows):
    calls = []

    class Stub(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            calls.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            answer = json.dumps({s: "" for s in commentary.SECTIONS})
            body = json.dumps({"choices": [{"message": {"content": answer}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    stub = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{stub.server_address[1]}/my/v1"
        run_id = location_run(check(server, demo_rows, local_url=url, local_model="made-up-model"))
        assert WARNING not in request(server, "GET", f"/run/{run_id}")[2]
        assert _make(server, run_id, [0])[0] == 303
    finally:
        stub.shutdown()
        stub.server_close()
    assert [(path, body["model"]) for path, body in calls] == [("/my/v1/chat/completions", "made-up-model")]
    assert "Nothing was sent anywhere" in request(server, "GET", f"/run/{run_id}")[2]


def test_another_computer_is_warned_before_anything_is_sent(server, demo_rows, monkeypatch):
    calls = []

    def fake_answer(prompt, url, model, opener=None, system=""):
        calls.append(url)
        raise commentary.DraftFailed("the local model's answer was not in the expected form")

    monkeypatch.setattr(commentary, "local_answer", fake_answer)
    run_id = location_run(check(server, demo_rows, local_url=REMOTE))
    s2 = request(server, "GET", f"/run/{run_id}")[2]
    assert WARNING in s2 and "sent to 192.0.2.10: the figures table only" in s2
    assert s2.index(WARNING) < s2.index("Make reports &rarr;")
    assert calls == []  # the warning stands there while nothing has been sent
    assert _make(server, run_id, [0])[0] == 303
    s3 = request(server, "GET", f"/run/{run_id}")[2]
    assert calls == [REMOTE]
    assert "sent to 192.0.2.10: the figures table only" in s3 and "Nothing was sent anywhere" not in s3


@pytest.mark.parametrize("url", ["http://127.0.0.1:8890/v1", "http://localhost:1234/v1", "http://[::1]:8890/v1", ""])
def test_this_computer_gets_no_warning(server, demo_rows, url):
    run_id = location_run(check(server, demo_rows, local_url=url))
    assert WARNING not in request(server, "GET", f"/run/{run_id}")[2]


@pytest.mark.parametrize("fields,words", [
    ({"local_url": "127.0.0.1:8890/v1"}, "must start with http:// or https://"),
    ({"local_url": "file:///c:/x"}, "must start with http:// or https://"),
    ({"local_url": "http://"}, "address cannot be used"),
    ({"local_url": "http://my host/v1"}, "address cannot be used"),
    ({"local_url": "http://user:secret@127.0.0.1/v1"}, "address cannot be used"),
    ({"local_url": "http://example.net%2F.localhost/v1"}, "address cannot be used"),
    ({"local_url": "http://example.net\\@127.0.0.1/v1"}, "address cannot be used"),
    ({"local_url": "http://127.0.0.1/v1?key=1"}, "address cannot be used"),
    ({"local_url": "http://127.0.0.1/v1#x"}, "address cannot be used"),
    ({"local_url": "http://[::1/v1"}, "address cannot be used"),
    ({"local_url": "http://127.0.0.1:port/v1"}, "address cannot be used"),
    ({"local_url": "http://127.0.0.1:70000/v1"}, "from 1 to 65535"),
    ({"local_url": "http://127.0.0.1:0/v1"}, "from 1 to 65535"),
    ({"local_model": "two\nlines"}, "one line of at most 200"),
    ({"local_model": "x" * 201}, "one line of at most 200"),
])
def test_bad_values_stop_in_plain_words(server, demo_rows, fields, words):
    resp = check(server, demo_rows, **fields)
    assert resp[0] == 200 and "Stopped:" in resp[2] and words in resp[2] and "Traceback" not in resp[2]
    assert 'value="local" checked' in resp[2]
    assert not server.work.exists() or run_folders(server) == []  # nothing was saved


def test_typed_values_are_kept_after_a_stop_and_escaped(server, demo_rows):
    resp = check(server, demo_rows, month="bad", local_url=REMOTE, local_model='a"><script>')
    assert f'value="{REMOTE}"' in resp[2]
    assert "<script>" not in resp[2] and "a&quot;&gt;&lt;script&gt;" in resp[2]


def test_the_boxes_do_not_get_round_the_token_or_host_check(server):
    fields = {"tool": "common", "month": MONTH, "commentary": "local", "local_url": REMOTE}
    assert post_check(server, dict(fields, token="wrong"), [])[0] == 403
    assert post_check(server, fields, [], host="evil.example.com")[0] == 403


BADGE = '<div class="lock">&#128274; Stays on this computer</div>'
NO_BADGE = '<div class="lock" hidden>'


def test_no_stays_here_badge_or_label_for_another_computer(server, demo_rows, monkeypatch):
    monkeypatch.setattr(commentary, "local_answer", lambda *a, **kw: (_ for _ in ()).throw(
        commentary.DraftFailed("the local model's answer was not in the expected form")))
    run_id = location_run(check(server, demo_rows, local_url=REMOTE))
    screens = [request(server, "GET", f"/run/{run_id}")[2]]
    assert _make(server, run_id, [0])[0] == 303
    screens.append(request(server, "GET", f"/run/{run_id}")[2])
    screens.append(check(server, demo_rows, local_url=REMOTE, month="bad")[2])  # screen 1 again after a stop
    for text in screens:
        assert NO_BADGE in text and BADGE not in text
    assert '<span id="local-name">Model on another computer</span>' in screens[-1]


@pytest.mark.parametrize("url", ["http://127.0.0.1:8890/v1", "http://localhost:1234/v1", ""])
def test_badge_stays_for_this_computer(server, demo_rows, url):
    run_id = location_run(check(server, demo_rows, local_url=url))
    for text in (request(server, "GET", f"/run/{run_id}")[2], check(server, demo_rows, local_url=url, month="x")[2],
                 request(server, "GET", "/")[2]):
        assert BADGE in text and NO_BADGE not in text and "Model on another computer</span>" not in text


def test_no_stays_here_badge_when_claude_cloud_is_chosen(server, demo_rows):
    run_id = location_run(check(server, demo_rows, commentary="cloud"))
    screens = [request(server, "GET", f"/run/{run_id}")[2],
               check(server, demo_rows, commentary="cloud", month="bad")[2]]  # screen 1 again after a stop
    for text in screens:
        assert NO_BADGE in text and BADGE not in text
    assert "this.commentary.value==='cloud'" in screens[-1]  # and it follows the choice as it is clicked
    assert BADGE in request(server, "GET", "/")[2]
