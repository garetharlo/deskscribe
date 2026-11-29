"""Tests for the SLA settings reader (Step 8). All data is made up."""
from __future__ import annotations

import copy
import tomllib
from datetime import date

import pytest

from servicebrief import sla_settings as sm
from servicebrief.sla_settings import SettingsError, parse_settings, read_settings

CLIENT = "Acme"


def good() -> dict:
    """A valid settings dict (the template, parsed), ready to be broken one thing at a time."""
    return tomllib.loads(sm.template(CLIENT))


def broken(mutate) -> dict:
    d = copy.deepcopy(good())
    mutate(d)
    return d


def stops(data: dict, *words: str, client: str = CLIENT) -> None:
    with pytest.raises(SettingsError) as e:
        parse_settings(data, client)
    msg = str(e.value).lower()
    for w in words:
        assert w.lower() in msg, f"{w!r} not in message: {e.value}"


# ----------------------------------------------------------------------------------------------------------------
# The good cases

def test_template_passes_the_reader(tmp_path):
    p = tmp_path / "t.toml"
    p.write_text(sm.template(CLIENT), encoding="utf-8")
    s = read_settings(p, CLIENT)
    assert s.client == CLIENT
    assert s.workdays == (0, 1, 2, 3, 4)
    assert (s.day_start, s.day_end) == (8 * 3600, 18 * 3600)
    assert s.holiday_years == frozenset({2026}) and s.holidays == frozenset()
    r = s.priorities["P1"]
    assert (r.response_seconds, r.resolution_seconds, r.clock) == (900, 14400, "24x7")  # 0.25 h = 900 s, 4 h = 14400 s
    assert (r.response_target, r.resolution_target) == (0.95, 0.95)
    assert s.priorities["P2"].clock == "business"
    assert s.priorities["P2"].response_seconds == 1800
    assert (s.resolution_target, s.response_target) == (0.90, 0.90)
    assert s.uses_business_clock()


def test_demo_file_passes():
    s = read_settings("data/demo/sla_brisenwerk_business.toml", "Brisenwerk Industrie AG")
    assert date(2026, 12, 25) in s.holidays and s.holiday_years == frozenset({2025, 2026})


def test_none_targets_become_none():
    s = parse_settings(good(), CLIENT)
    assert s.priorities["P4"].response_target is None and s.priorities["P4"].resolution_target is None

    def mutate(d):
        d["overall"]["resolution_target"] = "none"
        d["overall"]["response_target"] = "None"  # any case
    s = parse_settings(broken(mutate), CLIENT)
    assert s.resolution_target is None and s.response_target is None


def test_target_of_exactly_one_and_integer_one_allowed():
    def mutate(d):
        d["overall"]["resolution_target"] = 1
        d["overall"]["response_target"] = 1.0
    s = parse_settings(broken(mutate), CLIENT)
    assert s.resolution_target == 1.0 and s.response_target == 1.0


def test_end_24_00_allowed():
    s = parse_settings(broken(lambda d: d["business_hours"].update(start="00:00", end="24:00")), CLIENT)
    assert s.day_end == 86400 and s.day_start == 0
    assert s.hours_in_words() == "Mon-Fri 00:00-24:00"


def test_unquoted_toml_time_with_zero_seconds_is_accepted():
    data = tomllib.loads(sm.template(CLIENT).replace('start = "08:00"', "start = 09:30:00"))
    assert parse_settings(data, CLIENT).day_start == 9 * 3600 + 30 * 60


def test_days_are_case_insensitive_and_sorted():
    s = parse_settings(broken(lambda d: d["business_hours"].update(days=["fri", "MON", "Wed"])), CLIENT)
    assert s.workdays == (0, 2, 4)


def test_client_name_compared_after_trimming():
    assert parse_settings(good(), "  Acme ").client == CLIENT


def test_hours_can_be_fractions():
    def mutate(d):
        d["priority"]["P1"]["respond_within_hours"] = 0.5
        d["priority"]["P1"]["resolve_within_hours"] = 1.5
    r = parse_settings(broken(mutate), CLIENT).priorities["P1"]
    assert (r.response_seconds, r.resolution_seconds) == (1800, 5400)


def test_empty_holiday_year_counts_as_listed():
    data = broken(lambda d: d["holidays"].update({"2027": [], "2026": [date(2026, 12, 25)]}))
    s = parse_settings(data, CLIENT)
    assert s.holiday_years == frozenset({2026, 2027})
    assert s.holidays == frozenset({date(2026, 12, 25)})
    assert s.missing_holiday_years(2025, 2028) == [2025, 2028]


# ----------------------------------------------------------------------------------------------------------------
# hours_in_words

@pytest.mark.parametrize("days, start, end, expected", [
    (["Mon", "Tue", "Wed", "Thu", "Fri"], "08:00", "18:00", "Mon-Fri 08:00-18:00"),
    (["Tue", "Wed", "Thu", "Fri", "Sat"], "09:00", "12:30", "Tue-Sat 09:00-12:30"),
    (["Mon", "Wed", "Fri"], "08:00", "18:00", "Mon, Wed, Fri 08:00-18:00"),
    (["Mon", "Tue"], "08:00", "18:00", "Mon, Tue 08:00-18:00"),   # two days are listed, not a range
    (["Sat"], "10:00", "14:00", "Sat 10:00-14:00"),
    (["Mon", "Tue", "Wed"], "07:05", "24:00", "Mon-Wed 07:05-24:00"),
])
def test_hours_in_words(days, start, end, expected):
    s = parse_settings(broken(lambda d: d["business_hours"].update(days=days, start=start, end=end)), CLIENT)
    assert s.hours_in_words() == expected


# ----------------------------------------------------------------------------------------------------------------
# The stop cases

def test_unknown_top_level_key():
    stops(broken(lambda d: d.update(extra=1)), "unknown", "extra")


def test_typo_in_top_level_key_is_both_unknown_and_missing():
    def mutate(d):
        d["holidayz"] = d.pop("holidays")
    stops(broken(mutate), "holidayz")


def test_typo_in_business_hours():
    def mutate(d):
        d["business_hours"]["strat"] = d["business_hours"].pop("start")
    stops(broken(mutate), "[business_hours]", "strat")


def test_typo_in_overall():
    def mutate(d):
        d["overall"]["resolution_targett"] = d["overall"].pop("resolution_target")
    stops(broken(mutate), "[overall]", "resolution_targett")


def test_typo_in_priority_section():
    def mutate(d):
        d["priority"]["P2"]["respond_within_hour"] = d["priority"]["P2"].pop("respond_within_hours")
    stops(broken(mutate), "[priority.P2]", "respond_within_hour")


def test_unknown_priority_name():
    stops(broken(lambda d: d["priority"].update(P5=copy.deepcopy(d["priority"]["P4"]))), "unknown", "P5")


@pytest.mark.parametrize("path, key", [
    ((), "client"), ((), "business_hours"), ((), "overall"), ((), "priority"), ((), "holidays"),
    (("business_hours",), "days"), (("business_hours",), "start"), (("business_hours",), "end"),
    (("overall",), "resolution_target"), (("overall",), "response_target"),
    (("priority", "P3"), "clock"), (("priority", "P3"), "resolve_within_hours"),
    (("priority", "P3"), "respond_within_hours"), (("priority", "P3"), "response_target"),
    (("priority", "P3"), "resolution_target"),
])
def test_missing_key_anywhere(path, key):
    def mutate(d):
        t = d
        for part in path:
            t = t[part]
        del t[key]
    stops(broken(mutate), "missing", key)


def test_priority_section_missing():
    def mutate(d):
        del d["priority"]["P3"]
    stops(broken(mutate), "missing", "P3")


def test_priorities_not_a_section():
    stops(broken(lambda d: d.update(priority=5)), "priorit")


def test_client_mismatch():
    stops(good(), "Acme", "Other", client="Other Ltd")
    stops(broken(lambda d: d.update(client="Acme Two")), "another client")


@pytest.mark.parametrize("bad", [95, 95.0, 1.01, 0, 0.0, -0.5, 100])
def test_target_out_of_range(bad):
    # 95 instead of 0.95 is the classic slip; 0 would mean "never checked", which is what "none" is for
    stops(broken(lambda d: d["priority"]["P1"].update(resolution_target=bad)), "[priority.P1]", "0.95")
    stops(broken(lambda d: d["overall"].update(response_target=bad)), "[overall]", "0.95")


@pytest.mark.parametrize("bad", [True, False, "95%", "high", "", [0.9]])
def test_target_wrong_kind(bad):
    stops(broken(lambda d: d["priority"]["P2"].update(response_target=bad)), "[priority.P2]", "response_target")


@pytest.mark.parametrize("bad", [True, False, 0, -4, "4", "four"])
def test_hours_wrong(bad):
    stops(broken(lambda d: d["priority"]["P1"].update(resolve_within_hours=bad)), "[priority.P1]", "resolve_within_hours")


def test_hours_under_one_second():
    stops(broken(lambda d: d["priority"]["P1"].update(respond_within_hours=0.0001)), "second")


@pytest.mark.parametrize("bad", ["weekly", "24/7", "Business", "", 24, True])
def test_bad_clock(bad):
    stops(broken(lambda d: d["priority"]["P4"].update(clock=bad)), "[priority.P4]", "clock", "24x7")


@pytest.mark.parametrize("start, end", [("18:00", "08:00"), ("08:00", "08:00"), ("24:00", "24:00")])
def test_end_not_after_start(start, end):
    data = broken(lambda d: d["business_hours"].update(start=start, end=end))
    with pytest.raises(SettingsError):
        parse_settings(data, CLIENT)


def test_end_not_after_start_message():
    stops(broken(lambda d: d["business_hours"].update(start="18:00", end="08:00")), "end must be after start", "24x7")


def test_start_cannot_be_24_00():
    stops(broken(lambda d: d["business_hours"].update(start="24:00", end="24:00")), "start", "24:00")


@pytest.mark.parametrize("bad", ["8am", "8:00", "08.00", "25:00", "08:60", "24:01", "08:00:00", "", "noon", 800, True])
def test_bad_time_text(bad):
    stops(broken(lambda d: d["business_hours"].update(start=bad)), "[business_hours] start", "HH:MM")
    stops(broken(lambda d: d["business_hours"].update(end=bad)), "[business_hours] end", "HH:MM")


def test_time_with_seconds_unquoted_is_refused():
    data = tomllib.loads(sm.template(CLIENT).replace('end = "18:00"', "end = 18:00:30"))
    stops(data, "without seconds")


def test_weekday_twice():
    stops(broken(lambda d: d["business_hours"].update(days=["Mon", "Tue", "Mon"])), "twice")
    stops(broken(lambda d: d["business_hours"].update(days=["Mon", "mon"])), "twice")


@pytest.mark.parametrize("bad", ["Funday", "Monday", "", 1])
def test_weekday_unknown(bad):
    stops(broken(lambda d: d["business_hours"].update(days=["Mon", bad])), "[business_hours] days", "Mon")


def test_no_working_days():
    stops(broken(lambda d: d["business_hours"].update(days=[])), "days")
    stops(broken(lambda d: d["business_hours"].update(days="Mon")), "days")


def test_holiday_under_the_wrong_year():
    stops(broken(lambda d: d["holidays"].update({"2026": [date(2027, 1, 1)]})), "2026", "2027-01-01")
    stops(broken(lambda d: d["holidays"].update({"2026": [date(2026, 12, 25), date(2025, 12, 25)]})), "2025-12-25")


@pytest.mark.parametrize("bad", ["tomorrow", "2026-13-01", "2026-02-30", 5, True, 1.5, ["2026-01-01"]])
def test_holiday_not_a_date(bad):
    stops(broken(lambda d: d["holidays"].update({"2026": [bad]})), "[holidays] 2026", "YYYY-MM-DD")


def test_holiday_datetime_instead_of_date():
    data = tomllib.loads(sm.template(CLIENT, holiday_lines="2026 = [2026-12-25T10:00:00]"))
    stops(data, "[holidays] 2026", "YYYY-MM-DD")


def test_holiday_date_as_quoted_text_is_accepted():
    data = tomllib.loads(sm.template(CLIENT, holiday_lines='2026 = ["2026-12-25"]'))
    assert parse_settings(data, CLIENT).holidays == frozenset({date(2026, 12, 25)})


def test_holiday_year_key_not_a_year():
    stops(broken(lambda d: d["holidays"].update({"twenty": []})), "year")
    stops(broken(lambda d: d["holidays"].update({"26": []})), "year")


def test_holiday_list_not_a_list():
    stops(broken(lambda d: d["holidays"].update({"2026": date(2026, 12, 25)})), "list")


# ----------------------------------------------------------------------------------------------------------------
# read_settings (the file level)

def test_read_settings_error_names_the_file(tmp_path):
    p = tmp_path / "mine.toml"
    p.write_text(sm.template(CLIENT).replace("[overall]", "[overal]"), encoding="utf-8")
    with pytest.raises(SettingsError) as e:
        read_settings(p, CLIENT)
    assert "mine.toml" in str(e.value) and "overal" in str(e.value)


def test_read_settings_for_another_client_stops(tmp_path):
    p = tmp_path / "x.toml"
    p.write_text(sm.template(CLIENT), encoding="utf-8")
    with pytest.raises(SettingsError):
        read_settings(p, "Somebody Else")


def test_read_settings_invalid_toml(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text("client = [unclosed\n", encoding="utf-8")
    with pytest.raises(SettingsError) as e:
        read_settings(p, CLIENT)
    assert "bad.toml" in str(e.value)


def test_settings_error_is_a_value_error():
    assert issubclass(SettingsError, ValueError)


def test_template_refuses_awkward_client_names():
    for name in ('Ac"me', "Ac\\me", "Ac\nme"):
        with pytest.raises(SettingsError):
            sm.template(name)


# ----------------------------------------------------------------------------------------------------------------
# The command line

def test_cli_writes_a_file_that_reads_back(tmp_path, capsys):
    out = tmp_path / "new.toml"
    sm.main(["--client", CLIENT, "--out", str(out)])
    assert capsys.readouterr().out.strip() == str(out)
    assert read_settings(out, CLIENT).client == CLIENT


def test_cli_never_overwrites(tmp_path):
    out = tmp_path / "mine.toml"
    out.write_text("my careful edits\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        sm.main(["--client", CLIENT, "--out", str(out)])
    assert "already exists" in str(e.value)
    assert out.read_text(encoding="utf-8") == "my careful edits\n"


def test_cli_second_run_does_not_change_first_result(tmp_path):
    out = tmp_path / "s.toml"
    sm.main(["--client", CLIENT, "--out", str(out)])
    first = out.read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        sm.main(["--client", "Other", "--out", str(out)])
    assert out.read_text(encoding="utf-8") == first


def test_cli_awkward_client_name_writes_nothing(tmp_path):
    out = tmp_path / "q.toml"
    with pytest.raises(SystemExit):
        sm.main(["--client", 'Ac"me', "--out", str(out)])
    assert not out.exists()


# Checker review (Step 8): a target with more than one decimal as a percentage would print differently in the risk
# bullet (one decimal) and the targets table, so it is refused.
def test_target_with_two_decimals_as_percent_refused():
    d = tomllib.loads(sm.template("Acme"))
    d["overall"]["resolution_target"] = 0.9549
    with pytest.raises(SettingsError, match="more than one decimal"):
        sm.parse_settings(d, "Acme")
    d["overall"]["resolution_target"] = 0.955  # 95.5% is fine
    assert sm.parse_settings(d, "Acme").resolution_target == 0.955
