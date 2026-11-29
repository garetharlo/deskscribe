"""The files the page remembers from month to month (made-up demo data only). tests/conftest.py points the folder of
remembered files away from the user's own for every test."""
from __future__ import annotations

import io
import os
import re
import zipfile
from pathlib import Path
from urllib.parse import urlencode

import pytest
from PIL import Image

from servicebrief import batch, commentary, leakcheck, page, remember
from tests.test_page import (DEMO, LIN, MONTH, VEL, _common_csv, _make, demo_rows, location_run, post_check,  # noqa: F401
                             request, run_folders, server)

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
STAFF = (DEMO / "staff_names.txt").read_bytes()
SLA_LIN = (DEMO / "sla_lindenquell.toml").read_bytes()
SLA_VEL = (DEMO / "sla_veltora.toml").read_bytes()
SLA_VEL_NEW = SLA_VEL.replace(b"resolution_target = 0.90", b"resolution_target = 0.80", 1)
BRAND_VEL = f'client = "{VEL}"\nprovider_name = "Northbeam IT Services"\nlogo = "logos/vel.png"\n'.encode()


def png(colour="navy") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 30), colour).save(buf, "PNG")
    return buf.getvalue()


def all_files():
    return [("names_file", "staff.txt", STAFF), ("sla", "lin.toml", SLA_LIN), ("sla", "vel.toml", SLA_VEL),
            ("branding", "vel_brand.toml", BRAND_VEL), ("branding", "vel.png", png())]


def check(server, rows, files=(), tick=True, **fields):
    f = {"tool": "common", "month": MONTH, "commentary": "rules", **fields}
    if tick:
        f["remember"] = "1"
    return post_check(server, f, [("export", "t.csv", _common_csv(rows))] + list(files))


def screen2(server, resp):
    assert resp[0] == 303, resp[2]
    run_id = location_run(resp)
    return run_id, request(server, "GET", f"/run/{run_id}")[2]


def make(server, run_id, **choices):
    form = urlencode({"token": server.token, "client": ["0", "1"], **choices}, doseq=True)
    return request(server, "POST", f"/make/{run_id}", form.encode(), FORM)


def month_one(server, rows):
    run_id, text = screen2(server, check(server, rows, all_files()))
    return run_id, text


def snapshot(server):
    root = server.remember
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def stored(server, kind, client=None) -> Path:
    return remember.path_of(server.remember, kind, client)


def forget(server, kind, key="", token=None, **kw):
    body = urlencode({"token": server.token if token is None else token, "kind": kind, "key": key}).encode()
    return request(server, "POST", "/forget", body, FORM, **kw)


# ---------------------------------------------------------------------------------------------------------------

def test_second_month_needs_only_the_export(server, demo_rows):
    run_id, s2 = month_one(server, demo_rows)
    for words in ("Now remembered: the staff names list.", f"Now remembered: the SLA settings file for {VEL}.",
                  f"Now remembered: the branding file for {VEL}."):
        assert words in s2
    assert stored(server, "sla", LIN).read_bytes() == SLA_LIN
    assert (stored(server, "branding", VEL).parent / "logos" / "vel.png").read_bytes() == png()
    assert stored(server, "names").read_bytes() == STAFF

    run_id, s2 = screen2(server, check(server, demo_rows))
    assert "Used the remembered staff names list." in s2 and f"Used the remembered branding file for {VEL}." in s2
    assert "No SLA settings file chosen" not in s2 and "A different" not in s2
    assert make(server, run_id)[0] == 303
    run = server.work / run_id
    state = page.read_state(run)
    rows = {r["client"]: r for r in state["rows"]}
    assert [r["problem"] for r in rows.values()] == ["", ""]
    assert not any("branding" in w for w in rows[VEL]["warnings"])  # the remembered branding was used
    with zipfile.ZipFile(run / "reports" / rows[VEL]["client_copy"]) as z:
        assert "Northbeam IT Services" in z.read("word/document.xml").decode("utf-8")
    names = leakcheck.read_names(run / "inputs" / "names_for_leak_check.txt")
    assert leakcheck.read_names(stored(server, "names")) <= names


def test_nothing_is_stored_without_the_tick(server, demo_rows):
    screen2(server, check(server, demo_rows, all_files(), tick=False))
    assert not server.remember.exists()
    s1 = request(server, "GET", "/")[2]
    assert "Files remembered on this computer" not in s1
    assert "name=remember value=1 checked" in s1 and str(server.remember.resolve()) in s1


def test_same_files_again_ask_nothing(server, demo_rows):
    month_one(server, demo_rows)
    before = snapshot(server)
    files = [(f, n, d if f == "branding" and n.endswith(".png") else d.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
             for f, n, d in all_files()]
    _, s2 = screen2(server, check(server, demo_rows, files))
    assert "A different" not in s2 and snapshot(server) == before


@pytest.mark.parametrize("answer", ["once", "replace"])
def test_a_different_file_needs_an_explicit_choice(server, demo_rows, answer):
    month_one(server, demo_rows)
    before = snapshot(server)
    run_id, s2 = screen2(server, check(server, demo_rows, [("sla", "vel.toml", SLA_VEL_NEW)]))
    assert f"A different SLA settings file for {VEL} is already remembered" in s2
    assert "name=keep0 value=once required" in s2 and "name=keep0 value=replace" in s2
    assert " checked> Keep" not in s2 and " checked> Replace" not in s2  # nothing is chosen for the person
    assert snapshot(server) == before
    for missing in ({}, {"keep0": "yes"}):
        resp = make(server, run_id, **missing)
        assert resp[0] == 200 and "choose what to remember" in resp[2]
        assert snapshot(server) == before and not list((server.work / run_id / "reports").iterdir())
    assert make(server, run_id, keep0=answer)[0] == 303
    kept = SLA_VEL_NEW if answer == "replace" else SLA_VEL
    assert stored(server, "sla", VEL).read_bytes() == kept
    assert stored(server, "sla", LIN).read_bytes() == SLA_LIN
    # the reports used the new file either way, and the remembered one for the other client
    state = page.read_state(server.work / run_id)
    assert [r["problem"] for r in state["rows"]] == ["", ""]
    found, _ = batch._sla_files(page._folders_for_run(state["dirs"], state["remembered_dirs"], "sla"))
    assert found[VEL][0].read_bytes() == SLA_VEL_NEW and found[LIN][0].read_bytes() == SLA_LIN
    s3 = request(server, "GET", f"/run/{run_id}")[2]
    assert ("is now remembered instead" if answer == "replace" else "the old one is still remembered") in s3


def test_a_different_names_list_and_logo_are_asked_about(server, demo_rows):
    month_one(server, demo_rows)
    before = snapshot(server)
    new_names = STAFF + b"\nExtra Person\n"
    run_id, s2 = screen2(server, check(server, demo_rows, [
        ("names_file", "n.txt", new_names), ("branding", "vel_brand.toml", BRAND_VEL),
        ("branding", "vel.png", png("red"))]))
    assert "A different staff names list is already remembered" in s2
    assert f"A different branding file for {VEL} is already remembered" in s2  # only the logo changed
    assert snapshot(server) == before
    assert make(server, run_id, keep0="replace", keep1="replace")[0] == 303
    assert stored(server, "names").read_bytes() == new_names
    assert (stored(server, "branding", VEL).parent / "logos" / "vel.png").read_bytes() == png("red")


def test_a_failed_run_replaces_nothing_and_asks_again(server, demo_rows, monkeypatch):
    month_one(server, demo_rows)
    before = snapshot(server)
    run_id, _ = screen2(server, check(server, demo_rows, [("sla", "vel.toml", SLA_VEL_NEW)]))

    def fail(*a, **kw):
        raise ValueError("stopped on purpose")

    monkeypatch.setattr(page.batch, "run", fail)
    resp = make(server, run_id, keep0="replace")
    assert "stopped on purpose" in resp[2] and f"A different SLA settings file for {VEL}" in resp[2]
    assert snapshot(server) == before


def test_remembered_names_never_reach_a_model_on_another_computer(server, demo_rows, monkeypatch):
    month_one(server, demo_rows)
    names = leakcheck.read_names(stored(server, "names"))
    sent = []

    def fake_answer(prompt, url, model, opener=None, system=""):
        sent.append(system + prompt)
        raise commentary.DraftFailed("the local model's answer was not in the expected form")

    monkeypatch.setattr(commentary, "local_answer", fake_answer)
    run_id, s2 = screen2(server, check(server, demo_rows, commentary="local",
                                       local_url="http://192.0.2.10:8890/v1"))
    assert "Used the remembered staff names list." in s2 and '<div class="lock" hidden>' in s2 and not sent
    assert make(server, run_id)[0] == 303 and len(sent) == 2
    assert names and not [n for n in names for text in sent if n in text]
    assert not [n for n in names if n in s2]


def test_unticked_different_file_leaves_the_remembered_one(server, demo_rows):
    month_one(server, demo_rows)
    before = snapshot(server)
    run_id, s2 = screen2(server, check(server, demo_rows, [("sla", "vel.toml", SLA_VEL_NEW)], tick=False))
    assert "is used this time only" in s2 and "A different" not in s2
    assert make(server, run_id)[0] == 303 and snapshot(server) == before


def test_listed_and_removed_in_the_page(server, demo_rows):
    month_one(server, demo_rows)
    s1 = request(server, "GET", "/")[2]
    assert "Files remembered on this computer" in s1 and "Remembered from before:" in s1
    assert str(server.remember.resolve()) in s1 and "personal data" in s1
    count = len(leakcheck.read_names(stored(server, "names")))
    assert f"All clients ({count} names)" in s1
    assert not [n for n in leakcheck.read_names(stored(server, "names")) if n in s1]  # how many, never which

    before = snapshot(server)
    key = remember.client_key(VEL)
    assert forget(server, "sla", key, token="wrong")[0] == 403
    assert forget(server, "sla", key, host="evil.example.com")[0] == 403
    for kind, bad in (("sla", ".."), ("sla", "../.."), ("..", key), ("clients", key), ("sla", "")):
        assert forget(server, kind, bad)[0] == 303
    assert snapshot(server) == before

    done = forget(server, "sla", key)
    assert done[0] == 303 and done[1]["Location"] == "/?remembered"
    assert "<details class=\"more\" open>" in request(server, "GET", "/?remembered")[2]
    assert not stored(server, "sla", VEL).exists() and stored(server, "branding", VEL).exists()
    forget(server, "branding", key)
    assert not (server.remember / "clients" / key).exists()  # nothing of this client is left
    forget(server, "sla", remember.client_key(LIN))
    forget(server, "names")
    assert snapshot(server) == {}
    assert "Files remembered on this computer" not in request(server, "GET", "/")[2]


@pytest.mark.parametrize("kind,client,words", [
    ("sla", VEL, "SLA settings file for " + VEL), ("branding", VEL, "branding file for " + VEL),
    ("names", None, "staff names list")])
@pytest.mark.parametrize("damage", [b"\xff\xfe not text", b"", None])
def test_a_broken_remembered_file_stops_plainly(server, demo_rows, kind, client, words, damage):
    month_one(server, demo_rows)
    if damage is None:
        stored(server, kind, client).unlink()
        if kind == "names":
            return  # removed is not broken: it is simply no longer remembered
    else:
        stored(server, kind, client).write_bytes(damage)
    runs = run_folders(server)
    resp = check(server, demo_rows)
    assert resp[0] == 200 and f"The remembered {words} is broken, so nothing was made." in resp[2], resp[2]
    assert "Traceback" not in resp[2] and "<details class=\"more\" open>" in resp[2]
    for run in set(run_folders(server)) - set(runs):
        assert not list((run / "reports").iterdir())


def test_a_missing_remembered_logo_stops_plainly(server, demo_rows):
    month_one(server, demo_rows)
    (stored(server, "branding", VEL).parent / "logos" / "vel.png").unlink()
    resp = check(server, demo_rows)
    assert "is broken" in resp[2] and "does not exist" in resp[2]


def test_a_new_file_can_take_the_place_of_a_broken_one(server, demo_rows):
    month_one(server, demo_rows)
    stored(server, "sla", VEL).write_bytes(b"not = [toml")
    run_id, s2 = screen2(server, check(server, demo_rows, [("sla", "vel.toml", SLA_VEL)]))
    assert f"A different SLA settings file for {VEL}" in s2
    assert make(server, run_id, keep0="replace")[0] == 303
    assert stored(server, "sla", VEL).read_bytes() == SLA_VEL


def test_a_broken_upload_is_not_remembered(server, demo_rows):
    bad = SLA_VEL.replace(b"[overall]", b"[overal]")
    _, s2 = screen2(server, check(server, demo_rows, [
        ("names_file", "n.txt", STAFF), ("sla", "vel.toml", bad), ("sla", "lin.toml", SLA_LIN),
        ("sla", "lin2.toml", SLA_LIN)]))
    assert "Not remembered, because it cannot be used" in s2 and "Not remembered: more than one" in s2
    assert not stored(server, "sla", VEL).exists() and not stored(server, "sla", LIN).exists()


def test_an_unreadable_upload_never_lets_the_old_file_stand_in(server, demo_rows):
    month_one(server, demo_rows)
    resp = check(server, demo_rows, [("sla", "vel.toml", b"client = [broken")])
    assert resp[0] == 200 and "cannot be read, so nothing was made" in resp[2]


def test_an_empty_names_list_does_not_replace_the_remembered_one(server, demo_rows):
    month_one(server, demo_rows)
    resp = check(server, demo_rows, [("names_file", "n.txt", b"# nobody\n")])
    assert "has no names in it" in resp[2] and stored(server, "names").read_bytes() == STAFF


def test_a_client_missing_from_the_export_is_named_not_built(server, demo_rows):
    month_one(server, demo_rows)
    only_vel = [r for r in demo_rows if r["client"] == VEL]
    run_id, s2 = screen2(server, check(server, only_vel))
    assert f"does not have this client: the remembered SLA settings file for {LIN}." in s2
    assert [c["name"] for c in page.read_state(server.work / run_id)["clients"]] == [VEL]


def test_a_stop_remembers_nothing(server, demo_rows):
    resp = check(server, demo_rows, [("sla", "vel.toml", SLA_VEL)])  # no names anywhere: the check stops
    assert "leak check needs names" in resp[2] and not server.remember.exists()


def test_the_folder_is_the_users_own_and_can_be_changed(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parent.parent
    assert not Path(os.environ[remember.ENV]).is_relative_to(repo)  # conftest.py: never the real one in tests
    monkeypatch.delenv(remember.ENV)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert remember.default_folder() == tmp_path / "local" / "DeskScribe" / "remembered"
    srv = page.make_server(0, tmp_path / "w", tmp_path / "chosen")
    srv.server_close()
    assert srv.remember == tmp_path / "chosen"
    seen = {}

    def fake_serve(self):
        seen["remember"] = self.remember
        raise KeyboardInterrupt

    monkeypatch.setattr(page.ThreadingHTTPServer, "serve_forever", fake_serve)
    page.main(["--port", "0", "--no-browser", "--work", str(tmp_path / "w"), "--remember", str(tmp_path / "mine")])
    assert seen["remember"] == tmp_path / "mine"


def test_client_folders_differ_and_stay_inside(tmp_path):
    keys = [remember.client_key(c) for c in ("Acme Ltd", "Acme-Ltd", "ACME Ltd", "../..", "Ümlaut " * 30)]
    assert len(set(keys)) == len(keys) and all(remember.KEY.fullmatch(k) for k in keys)
    assert remember.client_key("Acme  Ltd") == remember.client_key("Acme Ltd")


def test_words_in_client_names_are_escaped(server, demo_rows):
    evil = "<b onmouseover=x()>' AG"
    rows = [r for r in demo_rows if r["client"] == VEL]
    sla = SLA_VEL.replace(VEL.encode(), evil.encode())
    post_check(server, {"tool": "common", "month": MONTH, "remember": "1"},
               [("export", "t.csv", _common_csv(rows, evil)), ("names_file", "n.txt", STAFF),
                ("sla", "s.toml", sla)])
    assert stored(server, "sla", evil).exists()
    s1 = request(server, "GET", "/")[2]
    assert "<b onmouseover" not in s1 and "&lt;b onmouseover" in s1
    assert not re.search(r"confirm\([^\"]*<", s1)
