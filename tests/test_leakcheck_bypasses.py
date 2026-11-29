"""Tests for the bypasses the Day 6 checker found when trying to sneak names past the leak check. Made-up names."""
import pytest

from servicebrief import report
from servicebrief.leakcheck import LeakFound, find_leaks
from tests.test_leakcheck import hours_with_team, tickets_with
from tests.test_report import FakeCharts

NAMES = {"Søren Ørsted", "Sean O'Brien", "Jan van der Berg", "Maria Garcia Lopez", "Pirmin Oberhalder",
         "Anna Meier", "Иван Петров", "Łukasz Wójcik"}


@pytest.mark.parametrize("text", [
    # 1. plain-ASCII spellings of letters NFKD does not split
    "Soren Orsted", "Orsted", "Lukasz Wojcik", "Wojcik",
    # 2. names written in another script
    "Петров", "Иван Петров",
    # 3. invisible characters inside a lone surname
    "Mei\u200ber", "Mei\u00ader", "Ober\u00adhalder", "Ober\u200dhalder",
    # 4. particles and apostrophes run together, double surnames
    "OBrien", "Obrien", "Vanderberg", "Maria Garcia", "Garcia", "Lopez",
    # 5. initial and surname joined
    "poberhalder",
    # 6. Cyrillic look-alike letters inside a Latin name
    "Anna \u041c\u0435ier",
])
def test_bypass_now_caught(text):
    assert find_leaks([("t", text)], NAMES), repr(text)


@pytest.mark.parametrize("text", [
    "anna\uff20firma.ch",           # full-width @
    "anna.meier\u200b@firma.ch",     # zero-width space before @
    r"\\fileserver\home\jdoe\report.docx", "//fileserver/home/jdoe", r"C:\Benutzer\jdoe", "C:/Users/jdoe",
    "~jdoe/reports", "C:\\Users\u200b\\jdoe",
    # a phone number ending a sentence or followed by a comma (found in Step 7)
    "call 079 123 45 67.", "call +41 79 123 45 67, or mail", "(079 123 45 67)",
])
def test_pattern_bypass_now_caught(text):
    assert find_leaks([("t", text)], set()), repr(text)


@pytest.mark.parametrize("text", [
    "Service Desk", "2nd Level", "Brisenwerk Industrie AG", "Open tickets by age at the end of October 2026",
    "Resolution SLA met is 69.2%, below the target of 90.0%.", "~ 5 tickets", "1,416 / 1,662",
])
def test_ordinary_report_text_still_passes(text):
    assert find_leaks([("t", text)], NAMES) == [], text


# A team or client named after a staff member is no longer exempt automatically
def test_team_named_after_staff_surname_blocks(tmp_path):
    h = hours_with_team(tmp_path, "Team Oberhalder")
    with pytest.raises(LeakFound, match="--allow"):
        report.build_copies(tickets_with(tmp_path), "Acme", "2026-03", tmp_path / "out" / "r.docx", NAMES,
                            hours_csv=h, charts=FakeCharts())
    assert not list((tmp_path / "out").glob("*.docx"))


def test_allow_exempts_a_confirmed_company_word_but_not_the_full_name(tmp_path):
    h = hours_with_team(tmp_path, "Team Oberhalder")
    out = report.build_copies(tickets_with(tmp_path), "Acme", "2026-03", tmp_path / "out" / "r.docx", NAMES,
                              hours_csv=h, charts=FakeCharts(), allow=["Oberhalder"])
    assert set(out) == {"client", "internal"}
    h2 = hours_with_team(tmp_path, "Team Pirmin Oberhalder")
    with pytest.raises(LeakFound):
        report.build_copies(tickets_with(tmp_path), "Acme", "2026-03", tmp_path / "out2" / "r.docx", NAMES,
                            hours_csv=h2, charts=FakeCharts(), allow=["Oberhalder"])


def test_cli_allow_option(tmp_path, monkeypatch, capsys):
    import sys
    monkeypatch.setitem(sys.modules, "servicebrief.charts", FakeCharts())
    names = tmp_path / "names.txt"
    names.write_text("Pirmin Oberhalder\n", encoding="utf-8")
    h = hours_with_team(tmp_path, "Team Oberhalder")
    args = ["--tickets", str(tickets_with(tmp_path)), "--client", "Acme", "--month", "2026-03",
            "--out", str(tmp_path / "out" / "r.docx"), "--hours", str(h), "--names", str(names)]
    with pytest.raises(SystemExit) as e:
        report.main(args)
    assert "NOT exported" in str(e.value) and "Oberhalder" not in str(e.value)
    report.main(args + ["--allow", "Oberhalder"])
    assert len(capsys.readouterr().out.split()) == 2
