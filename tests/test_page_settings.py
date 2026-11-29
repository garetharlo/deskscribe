"""Making and editing SLA settings and branding in the page (made-up demo data only)."""
from __future__ import annotations

import html
import re
import tomllib
from datetime import date, time
from urllib.parse import urlencode

import pytest

from servicebrief import branding, page, remember, settings_edit, sla_settings
from tests.test_page import LIN, VEL, demo_rows, multipart, request, server  # noqa: F401
from tests.test_page_remember import FORM, SLA_VEL, check, make, month_one, png, screen2, snapshot, stored

NEW = "Muster Beispiel AG"


def open_form(server, kind, client="", key="", token=None, **kw):
    body = urlencode({"token": server.token if token is None else token, "kind": kind, "client": client,
                      "key": key}).encode()
    return request(server, "POST", "/edit", body, FORM, **kw)


def fields_of(text: str) -> list[tuple[str, str]]:
    """What the browser would send for the settings form as shown (files aside)."""
    form = text.split('action="/save-settings"', 1)[1].split("</form>", 1)[0]
    out = []
    for tag in re.findall(r"<input[^>]*>", form):
        kind = re.search(r"type=(\w+)", tag)[1]
        if kind == "file" or (kind == "checkbox" and not re.search(r" checked[ >]", tag)):
            continue
        value = re.search(r'value=(?:"([^"]*)"|([^\s>]*))', tag)
        out.append((re.search(r"name=(\w+)", tag)[1], html.unescape(value[1] if value[1] is not None else value[2])))
    for name, body in re.findall(r"<select name=(\w+)[^>]*>(.*?)</select>", form, re.S):
        chosen = re.search(r'<option value="([^"]*)" selected', body) or re.search(r'<option value="([^"]*)"', body)
        out.append((name, chosen[1]))
    out += [(n, html.unescape(v)) for n, v in re.findall(r"<textarea name=(\w+)[^>]*>(.*?)</textarea>", form, re.S)]
    return out


def save(server, text, change=None, files=(), **kw):
    pairs = fields_of(text)
    for name, value in (change or {}).items():
        pairs = [p for p in pairs if p[0] != name]
        pairs += [(name, v) for v in (value if isinstance(value, list) else [value])]
    boundary_body, headers = multipart({}, list(files))
    boundary = headers["Content-Type"].split("boundary=")[1].encode()
    parts = b"".join(b"--" + boundary + b'\r\nContent-Disposition: form-data; name="' + n.encode()
                     + b'"\r\n\r\n' + v.encode("utf-8") + b"\r\n" for n, v in pairs)
    return request(server, "POST", "/save-settings", parts + boundary_body, headers, **kw)


def saved_line(server, resp):
    assert resp[0] == 303, resp[2]
    return request(server, "GET", resp[1]["Location"])[2]


def settings(server, client=NEW):
    return sla_settings.read_settings(stored(server, "sla", client), client)


# ---------------------------------------------------------------------------------------------------------------

def test_new_sla_settings_pass_the_strict_reader(server):
    s1 = request(server, "GET", "/")[2]
    assert 'action="/edit"' in s1 and "SLA settings and branding for a client" in s1
    status, _, text = open_form(server, "sla", f"  {NEW} ")
    assert status == 200 and "numbers filled in are examples" in text and "Save and remember<" in text
    assert not server.remember.exists()  # opening a form writes nothing
    resp = save(server, text, {"holidays": "2026: 2026-01-01, 2026-12-25\n2027:", "P1_respond": "0,5",
                               "P4_response_target": "", "overall_resolution": "95,5 %"})
    assert f"Saved: the SLA settings file for {NEW} is remembered." in saved_line(server, resp)
    got = settings(server)
    assert got.holidays == {date(2026, 1, 1), date(2026, 12, 25)} and got.holiday_years == {2026, 2027}
    assert got.priorities["P1"].response_seconds == 1800 and got.priorities["P4"].response_target is None
    assert got.resolution_target == 0.955 and got.workdays == (0, 1, 2, 3, 4)


def test_edit_a_remembered_file_and_use_it(server, demo_rows):
    month_one(server, demo_rows)
    lin = stored(server, "sla", LIN).read_bytes()
    s1 = request(server, "GET", "/")[2]
    assert f'aria-label="Edit the SLA settings file for {VEL}"' in s1
    assert 'aria-label="Edit the staff names list"' not in s1
    text = open_form(server, "sla", key=remember.client_key(VEL))[2]
    assert "Save and replace the remembered one" in text
    before = sla_settings.read_settings(stored(server, "sla", VEL), VEL)
    assert save(server, text)[0] == 303 and stored(server, "sla", VEL).read_bytes() == SLA_VEL  # nothing changed
    assert "Nothing was different" in saved_line(server, save(server, text))
    assert save(server, text, {"P3_resolve": "48"})[0] == 303
    after = sla_settings.read_settings(stored(server, "sla", VEL), VEL)
    assert after.priorities["P3"].resolution_seconds == 48 * 3600
    assert after.holidays == before.holidays and after.priorities["P1"] == before.priorities["P1"]
    assert stored(server, "sla", VEL).read_text(encoding="utf-8").startswith("# Made-up SLA settings")
    assert stored(server, "sla", LIN).read_bytes() == lin
    run_id, s2 = screen2(server, check(server, demo_rows))
    assert f"Used the remembered SLA settings file for {VEL}." in s2 and make(server, run_id)[0] == 303
    assert [r["problem"] for r in page.read_state(server.work / run_id)["rows"]] == ["", ""]


def test_typing_the_name_of_a_remembered_client_opens_what_is_there(server, demo_rows):
    month_one(server, demo_rows)
    text = open_form(server, "sla", VEL)[2]
    assert "Save and replace the remembered one" in text and ("P3_resolve", "72") in fields_of(text)


@pytest.mark.parametrize("name,value,words", [
    ("start", "8 o'clock", "type a time like 08:00"), ("end", "07:00", "the day must end after it starts"),
    ("days", [], "tick at least one day"), ("P2_respond", "-1", "P2, answer within: type a number of hours"),
    ("P2_resolve", "inf", "P2, resolve within"), ("P3_resolve", "0", "P3, resolve within"),
    ("P1_response_target", "950", "type a percentage"), ("overall_response", "95.55", "type a percentage"),
    ("P4_clock", "weekends", "P4: choose which clock runs"), ("holidays", "2026: 25.12.2026", "year-month-day"),
    ("holidays", "2026: 2027-01-01", "is not in 2026"), ("holidays", "2026-01-01", "start with a year"),
    ("holidays", "2026:\n2026:", "has two lines")])
def test_a_bad_sla_value_stops_and_keeps_what_was_typed(server, demo_rows, name, value, words):
    month_one(server, demo_rows)
    before = snapshot(server)
    text = open_form(server, "sla", VEL)[2]
    resp = save(server, text, {name: value, "P1_resolve": "6"})
    assert resp[0] == 200 and "Stopped:" in resp[2] and words in html.unescape(resp[2]), resp[2]
    again = fields_of(resp[2])
    assert ("P1_resolve", "6") in again
    if name not in ("days", "P4_clock"):  # the clock is a list: a made-up value cannot be shown in it
        assert (name, value) in again
    assert snapshot(server) == before


def test_branding_with_a_logo_is_made_kept_and_removed(server):
    text = open_form(server, "branding", NEW)[2]
    assert "Every box is optional" in text
    resp = save(server, text, {"display_name": 'Muster "AG" \\ <b>', "main_colour": "#1F4E79"},
                [("logo", "../../evil name.exe", png()), ("provider_logo", "p.png", png("red"))])
    assert resp[0] == 303, resp[2]
    folder = stored(server, "branding", NEW).parent
    got = branding.read_branding(stored(server, "branding", NEW), NEW)
    assert got.display_name == 'Muster "AG" \\ <b>' and got.logo and got.provider_logo and got.template == "standard"
    assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()) == [
        "branding.toml", "logos/logo.png", "logos/provider_logo.png"]
    # nothing anywhere in what is remembered, or beside it, carries the name the browser gave
    assert not list(server.remember.rglob("*evil*")) and not list(server.remember.parent.glob("*evil*"))

    text = open_form(server, "branding", NEW)[2]
    assert "<b>" not in text and "Kept now: logos/logo.png" in text
    assert save(server, text, {"provider_name": "Northbeam IT Services"})[0] == 303  # no file chosen: logos stay
    assert (folder / "logos" / "logo.png").read_bytes() == png()
    assert (folder / "logos" / "provider_logo.png").read_bytes() == png("red")

    text = open_form(server, "branding", NEW)[2]
    resp = save(server, text, {"remove_provider_logo": "1"}, [("logo", "new.png", png("green"))])
    assert resp[0] == 303, resp[2]
    data = tomllib.loads(stored(server, "branding", NEW).read_text(encoding="utf-8"))
    assert data["logo"] == "logos/logo.png" and "provider_logo" not in data
    assert sorted(p.name for p in folder.rglob("*.png")) == ["logo.png"]
    assert (folder / "logos" / "logo.png").read_bytes() == png("green")


def test_an_upload_never_lands_on_the_other_logo(server, demo_rows, tmp_path):
    src = tmp_path / "branding.toml"
    (tmp_path / "logos").mkdir()
    (tmp_path / "logos" / "logo.png").write_bytes(png("red"))
    src.write_text(f'client = "{NEW}"\nprovider_logo = "logos/logo.png"\n', encoding="utf-8")
    remember.save(server.remember, "branding", src, NEW)
    text = open_form(server, "branding", NEW)[2]
    assert save(server, text, files=[("logo", "c.png", png())])[0] == 303
    folder = stored(server, "branding", NEW).parent
    data = tomllib.loads(stored(server, "branding", NEW).read_text(encoding="utf-8"))
    assert (folder / data["logo"]).read_bytes() == png()
    assert (folder / data["provider_logo"]).read_bytes() == png("red")


@pytest.mark.parametrize("change,files,words", [
    ({"main_colour": "#FFFF00"}, [], "too light"), ({"second_colour": "blue-ish"}, [], "colour"),
    ({"display_name": "x" * 81}, [], "80 at most"), ({"template": "fancy"}, [], "template"),
    ({}, [("logo", "a.png", b"not a picture")], "not a PNG or JPEG"),
    ({}, [("logo", "a.png", b"\x89PNG\r\n\x1a\n broken")], "could not be opened"),
    ({"remove_logo": "1"}, [("logo", "a.png", png())], "not both")])
def test_a_bad_branding_value_stops_and_keeps_what_was_typed(server, change, files, words):
    assert save(server, open_form(server, "branding", NEW)[2], {"display_name": "Muster"},
                [("logo", "l.png", png())])[0] == 303
    before = snapshot(server)
    text = open_form(server, "branding", NEW)[2]
    resp = save(server, text, {"provider_name": "Kept words", **change}, files)
    assert resp[0] == 200 and words in html.unescape(resp[2]), resp[2]
    assert ("provider_name", "Kept words") in fields_of(resp[2]) and "choose it again" in resp[2]
    assert "Traceback" not in resp[2] and snapshot(server) == before


def test_a_setting_the_form_does_not_know_is_never_dropped(server, demo_rows):
    month_one(server, demo_rows)
    path = stored(server, "sla", VEL)
    path.write_bytes(SLA_VEL.replace(b"[overall]", b"[overall]\nfuture_thing = 3"))
    before = snapshot(server)
    text = open_form(server, "sla", VEL)[2]
    assert "cannot be used as it is" in text and "future_thing" in text
    resp = save(server, text, {"P3_resolve": "48"})
    assert resp[0] == 200 and "unknown setting(s) future_thing" in resp[2] and snapshot(server) == before


def test_sections_the_form_does_not_show_are_written_back():
    old = tomllib.loads('client = "A"\nextra = [1, {x = "y"}]\n[business_hours]\nzone = "CET"\n'
                        '[later."odd key".deeper]\nat = 07:30:00\nday = 2026-01-02\nok = true\nn = 1.5\n[empty]\n')
    data = settings_edit.sla_data(settings_edit.new_sla_values(), old, "A")
    back = tomllib.loads(settings_edit.toml_text(data))
    assert back == data and back["extra"] == [1, {"x": "y"}] and back["empty"] == {}
    assert back["business_hours"]["zone"] == "CET" and back["later"]["odd key"]["deeper"]["at"] == time(7, 30)
    assert back["holidays"] == {}


def test_typed_text_is_escaped_in_toml_and_html(server):
    evil = 'A "B" \\ <script>x()</script>\' = [x] # AG'
    text = open_form(server, "sla", evil)[2]
    assert "<script>x()" not in text
    resp = save(server, text, {"holidays": "2026:"})
    assert "<script>x()" not in saved_line(server, resp)
    assert settings(server, evil).client == evil
    again = open_form(server, "sla", key=remember.client_key(evil))[2]
    assert "<script>x()" not in again and ("client", evil) in fields_of(again)
    bad = save(server, again, {"start": '"><script>y()</script>', "holidays": "</textarea><script>z()</script>"})
    assert "<script>y()" not in bad[2] and "<script>z()" not in bad[2]
    assert all("<i>" not in t for t in (open_form(server, "branding", "<i>")[2], open_form(server, "sla", "\x07<i>")[2]))


def test_the_new_routes_keep_the_local_protections(server, demo_rows, tmp_path):
    month_one(server, demo_rows)
    before = snapshot(server)
    text = open_form(server, "sla", VEL)[2]
    for kw in ({"token": "wrong"}, {"token": ""}, {"host": "evil.example.com"}):
        assert open_form(server, "sla", VEL, **kw)[0] == 403
    assert save(server, text, {"token": "wrong", "P3_resolve": "1000"})[0] == 403
    assert save(server, text, {"P3_resolve": "1000"}, host="evil.example.com")[0] == 403
    assert open_form(server, "names", VEL)[0] == 404 and save(server, text, {"kind": ".."})[0] == 404
    for key in ("..", "../..", "x-000000000000"):
        assert "cannot be opened here" in open_form(server, "sla", key=key)[2]
    assert snapshot(server) == before
    # a path typed as a client name is only a name: it ends up in a folder named from a hash of it
    outside = str(tmp_path / "outside")
    assert save(server, open_form(server, "sla", outside)[2])[0] == 303
    assert not (tmp_path / "outside").exists() and stored(server, "sla", outside).is_relative_to(server.remember)
    assert request(server, "GET", "/?remembered&saved=sla&key=<script>")[2].count('class="ok"') == 0


def test_a_form_never_replaces_what_it_has_not_seen(server):
    first = open_form(server, "sla", NEW)[2]
    second = open_form(server, "sla", NEW)[2]
    assert save(server, first, {"P1_resolve": "5"})[0] == 303
    before = snapshot(server)
    resp = save(server, second, {"P1_resolve": "9"})
    assert resp[0] == 200 and "changed after this form was opened" in resp[2]
    assert ("P1_resolve", "9") in fields_of(resp[2]) and snapshot(server) == before
    assert save(server, resp[2])[0] == 303  # pressing again, having been told, replaces it
    assert settings(server).priorities["P1"].resolution_seconds == 9 * 3600


def test_an_unreadable_remembered_file_is_left_alone(server, demo_rows):
    month_one(server, demo_rows)
    stored(server, "sla", VEL).write_bytes(b"not = [toml")
    before = snapshot(server)
    resp = open_form(server, "sla", key=remember.client_key(VEL))
    assert resp[0] == 200 and "cannot be read, so it cannot be edited here" in resp[2]
    assert snapshot(server) == before
