"""Step 11: many clients in one run (made-up data). report.build_copies is replaced by a fake here so each kind of
problem can be produced on purpose; tools/check_batch.py runs the real thing on the problem demo set."""
import csv
from pathlib import Path

import pytest
from openpyxl import load_workbook

from servicebrief import batch, commentary, facts, figures, history, leakcheck, notes, sla_settings
from servicebrief.ticket_format import COLUMNS

A, B, C, D = "Alpha Werkstatt AG", "Birkenhof GmbH", "Corvin Systeme AG", "Dornbach Handel GmbH"


def ticket(i, client, opened, resolved=""):
    r = dict.fromkeys(COLUMNS, "")
    r.update(ticket_id=f"INC{i:07d}", client=client, type="incident", priority="P3", channel="email",
             opened_at=opened, resolved_at=resolved, closed_at=resolved, status="closed" if resolved else "open",
             reassignment_count="0", reopen_count="0")
    return r


def write_tickets(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return path


@pytest.fixture
def setup(tmp_path):
    rows = [ticket(1, A, "2026-10-02 09:00:00", "2026-10-03 09:00:00"),
            ticket(2, B, "2026-10-05 09:00:00"),
            ticket(3, C, "2026-09-01 09:00:00", "2026-10-02 10:00:00"),  # resolved in the month
            ticket(4, D, "2025-01-01 09:00:00", "2025-01-02 09:00:00")]  # nothing in the month
    t = write_tickets(tmp_path / "tickets.csv", rows)
    names = tmp_path / "names.txt"
    names.write_text("Hanna Quist\n", encoding="utf-8")
    sla = tmp_path / "sla"
    sla.mkdir()
    for client, fname in ((A, "one.toml"), (B, "two.toml"), (C, "x.toml")):
        (sla / fname).write_text(f'client = "{client}"\n', encoding="utf-8")
    nd = tmp_path / "notes"
    nd.mkdir()
    (nd / "a.txt").write_text(f"Client: {A}\nMonth: 2026-10\n\n## Other\n- fine\n", encoding="utf-8")
    (nd / "a_sep.txt").write_text(f"Client: {A}\nMonth: 2026-09\n\n## Other\n- last month\n", encoding="utf-8")
    return tmp_path, t, names, sla, nd


class FakeBuild:
    def __init__(self, fail=None):
        self.fail, self.calls = fail or {}, []

    def __call__(self, tickets, client, month, stem, names, **kw):
        self.calls.append((client, kw))
        if client in self.fail:
            raise self.fail[client]
        kw["commentator"].draft({"summary": []})
        stem = Path(stem)
        out = {c: stem.with_name(f"{stem.stem}_{c}.docx") for c in ("client", "internal")}
        for p in out.values():
            p.write_bytes(b"x")
        return out


def go(setup, monkeypatch, fake, **kw):
    tmp, t, names, sla, nd = setup
    monkeypatch.setattr(batch.report, "build_copies", fake)
    rows, sheet = batch.run(t, "2026-10", names, tmp / "out", sla_dir=sla, notes_dir=nd, log=lambda _: None, **kw)
    return {r.client: r for r in rows}, sheet


def test_every_client_gets_a_row(setup, monkeypatch):
    rows, sheet = go(setup, monkeypatch, FakeBuild())
    assert rows[A].status == batch.READY and rows[A].client_copy.endswith("_client.docx")
    assert rows[B].status == batch.WARN and "no service manager's notes" in rows[B].warnings[0]
    assert rows[C].status == batch.WARN  # resolved in the month counts as activity
    assert rows[D].status == batch.SKIPPED
    ws = load_workbook(sheet).active
    assert [c.value for c in ws[1]][:3] == ["Client", "Status", "Problem"]
    assert {ws.cell(r, 1).value for r in range(2, ws.max_row + 1)} == {A, B, C, D}


def test_notes_matched_by_header_and_month(setup, monkeypatch):
    fake = FakeBuild()
    go(setup, monkeypatch, fake)
    kw = dict(fake.calls)[A]
    assert Path(kw["notes_path"]).name == "a.txt"  # September's notes ignored
    assert dict(fake.calls)[B]["notes_path"] is None


@pytest.mark.parametrize("exc,kind", [
    (leakcheck.LeakFound("internal copy NOT exported: H**** Q**** (11 characters)"), "leak hit"),
    (figures.FigureMismatch("2 figure check(s) failed"), "figure mismatch"),
    (facts.FactMismatch("change worked out two ways differs"), "figure mismatch"),
    (sla_settings.SettingsError("x.toml: unknown key"), "SLA settings problem"),
    (figures.MissingHolidays("no holiday list for 2026"), "SLA settings problem"),
    (notes.NotesError("line 4: heading"), "notes problem"),
    (history.HistoryConflict("2026-09 stored with other figures"), "history problem"),
    (KeyError("boom"), "unexpected fault"),
])
def test_one_problem_does_not_stop_the_others(setup, monkeypatch, exc, kind):
    rows, _ = go(setup, monkeypatch, FakeBuild({B: exc}))
    assert rows[B].status == batch.PROBLEM and rows[B].problem == kind and rows[B].advice
    assert not rows[B].client_copy
    assert rows[A].status == batch.READY and rows[C].client_copy


def test_missing_and_double_sla_settings(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    (sla / "x.toml").unlink()
    (sla / "three.toml").write_text(f'client = "{A}"\n', encoding="utf-8")
    rows, _ = go(setup, monkeypatch, FakeBuild())
    assert rows[C].problem == "missing SLA settings"
    assert rows[A].problem == "SLA settings problem" and "one.toml" in rows[A].details


def test_client_with_settings_but_no_tickets(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    (sla / "e.toml").write_text('client = "Eschental Bau AG"\n', encoding="utf-8")
    rows, _ = go(setup, monkeypatch, FakeBuild())
    assert rows["Eschental Bau AG"].problem == "missing data"
    assert "no tickets for this client" in rows["Eschental Bau AG"].details


def test_broken_files_get_rows(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    (sla / "bad.toml").write_text("client = \n", encoding="utf-8")
    (nd / "bad.txt").write_text("hello\n", encoding="utf-8")
    monkeypatch.setattr(batch.report, "build_copies", FakeBuild())
    rows, _ = batch.run(t, "2026-10", names, tmp / "out", sla_dir=sla, notes_dir=nd, log=lambda _: None)
    files = {r.problem: r for r in rows if r.client == "(a file)"}
    assert files["SLA settings problem"].status == batch.PROBLEM and "bad.toml" in files["SLA settings problem"].details
    assert "bad.txt" in files["notes problem"].details
    assert {r.client: r.status for r in rows}[A] == batch.READY


def test_two_notes_for_one_month(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    (nd / "a2.txt").write_text(f"Client: {A}\nMonth: 2026-10\n\n## Other\n- again\n", encoding="utf-8")
    rows, _ = go(setup, monkeypatch, FakeBuild())
    assert rows[A].problem == "notes problem" and "a2.txt" in rows[A].details


def test_names_never_reach_the_sheet(setup, monkeypatch):
    rows, sheet = go(setup, monkeypatch, FakeBuild({B: notes.NotesError("line 5 mentions Hanna Quist")}))
    assert "Quist" not in rows[B].details and "hidden" in rows[B].details
    ws = load_workbook(sheet).active
    assert not any("Quist" in str(c.value or "") for line in ws.iter_rows() for c in line)


def test_only_named_clients(setup, monkeypatch):
    fake = FakeBuild()
    rows, _ = go(setup, monkeypatch, fake, clients=[C])
    assert list(rows) == [C] and [c for c, _ in fake.calls] == [C]


def test_commentary_setting_stops_the_run_but_writes_the_sheet(setup, monkeypatch):
    tmp = setup[0]
    with pytest.raises(commentary.CommentaryError) as e:
        go(setup, monkeypatch, FakeBuild({A: commentary.CommentaryError("no API key")}))
    assert "summary written" in str(e.value)
    ws = load_workbook(tmp / "out" / "summary_2026-10.xlsx").active
    statuses = {ws.cell(r, 1).value: ws.cell(r, 5).value for r in range(2, ws.max_row + 1)}
    assert "the run stopped" in statuses[B]


def test_removed_sentences_and_fallback_are_remarks(setup, monkeypatch):
    class Com:
        result = commentary.Commentary("cloud", "en", {}, removed={"summary": [("x", ["y"])]},
                                       fallback="refused")

        def draft(self, facts):
            pass

    rows, _ = go(setup, monkeypatch, FakeBuild(), make_commentator=lambda c: Com())
    assert rows[A].status == batch.WARN
    assert any("1 commentary sentence" in w for w in rows[A].warnings)
    assert any("refused" in w for w in rows[A].warnings)


def test_bad_month_and_bad_export_stop_everyone(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    with pytest.raises(ValueError):
        batch.run(t, "2026-13", names, tmp / "out")
    bad = write_tickets(tmp / "bad.csv", [ticket(1, A, "2026-10-02 09:00:00") | {"priority": "P9"}])
    with pytest.raises(figures.InvalidTickets):
        batch.run(bad, "2026-10", names, tmp / "out")


# ---- faults found in the checker's review -------------------------------------------------------------------

def test_client_name_on_the_names_list_is_one_row_not_a_stop(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    names.write_text("Hanna Quist\nBirkenhof\n", encoding="utf-8")
    fake = FakeBuild()
    rows, sheet = go(setup, monkeypatch, fake)
    masked = [r for r in rows.values() if r.problem == "leak hit"]
    assert len(masked) == 1 and "Birkenhof" not in masked[0].client
    assert B not in [c for c, _ in fake.calls] and rows[A].status == batch.READY
    ws = load_workbook(sheet).active
    assert not any("Birkenhof" in str(c.value or "") for line in ws.iter_rows() for c in line)


def test_prompt_leak_is_that_clients_problem_only(setup, monkeypatch):
    rows, _ = go(setup, monkeypatch, FakeBuild({B: commentary.PromptLeak("protected word in the prompt")}))
    assert rows[B].problem == "leak hit"
    assert rows[A].status == batch.READY and rows[C].client_copy


def test_same_file_name_and_unusable_name(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    write_tickets(t, [ticket(1, "Acme Ltd", "2026-10-02 09:00:00"), ticket(2, "Acme-Ltd", "2026-10-03 09:00:00"),
                      ticket(3, "日本", "2026-10-03 09:00:00")])
    for i, c in enumerate(("Acme Ltd", "Acme-Ltd", "日本")):
        (sla / f"s{i}.toml").write_text(f'client = "{c}"\n', encoding="utf-8")
    fake = FakeBuild()
    rows, _ = go(setup, monkeypatch, fake)
    assert rows["Acme Ltd"].client_copy and rows["Acme-Ltd"].problem == "client name problem"
    assert rows["日本"].problem == "client name problem"
    assert [c for c, _ in fake.calls] == ["Acme Ltd"]


def test_paths_are_cut_to_file_names_so_details_stay_readable(setup, monkeypatch):
    err = notes.NotesError(r"notes file C:\Users\Hanna\work\notes\a.txt cannot be used: line 7: start each point")
    rows, _ = go(setup, monkeypatch, FakeBuild({B: err}))
    assert rows[B].details == "NotesError: notes file a.txt cannot be used: line 7: start each point"


def test_open_but_quiet_client_and_quiet_client_with_settings_are_not_included(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    write_tickets(t, [ticket(1, A, "2026-10-02 09:00:00"), ticket(2, B, "2026-09-01 09:00:00"),  # open, quiet
                      ticket(3, C, "2026-11-02 09:00:00")])  # only next month; C has an SLA file
    rows, _ = go(setup, monkeypatch, FakeBuild())
    assert rows[B].status == batch.SKIPPED and rows[C].status == batch.SKIPPED


def test_old_files_of_a_problem_client_are_removed(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    go(setup, monkeypatch, FakeBuild())
    out = tmp / "out"
    assert (out / "birkenhof-gmbh_2026-10_client.docx").exists()
    (out / "birkenhof-gmbh_2026-10_charts").mkdir()
    (sla / "two.toml").unlink()
    rows, _ = go(setup, monkeypatch, FakeBuild())
    assert rows[B].problem == "missing SLA settings"
    assert not list(out.glob("birkenhof-gmbh_2026-10*"))
    assert (out / "alpha-werkstatt-ag_2026-10_client.docx").exists()


def test_failed_client_leaves_no_charts_folder(setup, monkeypatch):
    class Fails(FakeBuild):
        def __call__(self, tickets, client, month, stem, names, **kw):
            Path(stem).with_name(f"{Path(stem).stem}_charts").mkdir()
            return super().__call__(tickets, client, month, stem, names, **kw)
    tmp = setup[0]
    go(setup, monkeypatch, Fails({B: figures.FigureMismatch("x")}))
    assert not (tmp / "out" / "birkenhof-gmbh_2026-10_charts").exists()


def test_bad_hours_file_stops_everyone(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    h = tmp / "h.csv"
    h.write_text("who,when\nx,y\n", encoding="utf-8")
    monkeypatch.setattr(batch.report, "build_copies", FakeBuild())
    with pytest.raises(ValueError):
        batch.run(t, "2026-10", names, tmp / "out", hours=h, sla_dir=sla)


def test_notes_header_read_like_the_single_report(setup, monkeypatch):
    tmp, t, names, sla, nd = setup
    (nd / "a.txt").unlink()
    (nd / "b.txt").write_text("# my notes\nclient:  Birkenhof   GmbH\nmonth: 2026-10\n\n## Other\n- x\n",
                              encoding="utf-8")
    fake = FakeBuild()
    go(setup, monkeypatch, fake)
    assert Path(dict(fake.calls)[B]["notes_path"]).name == "b.txt"
