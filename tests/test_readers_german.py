"""German-interface export maps (Step 13): servicenow_de, jira_de, topdesk_de, freshservice_de, zendesk_de.

Each German map must have the same shape as its English map (same common columns, same features), only with the
column names, values and date format a German interface writes. The test makes a German export from each
English demo export (rename every column the map uses, put every mapped value and every date in its German form)
and reads both: rows, rejects, names and notes must be the same.

The German names are our best knowledge of each tool's German interface, not checked against a real export yet
(Step 16, real exports, will). A real export that differs stops with a clear "missing column" or "unknown value".
"""
from __future__ import annotations

import csv
from datetime import datetime

import pytest

from servicebrief.readers.mapped import ReaderStop, load_map, read
from tools import make_demo_data

TOOLS = {"servicenow": "tickets_servicenow.csv", "jira": "tickets_jira.csv", "topdesk": "tickets_topdesk.csv",
         "freshservice": "tickets_freshservice.csv", "zendesk": "tickets_zendesk.csv"}


@pytest.fixture(scope="module")
def exports(tmp_path_factory):
    out = tmp_path_factory.mktemp("german_maps")
    make_demo_data.main(["--out", str(out), "--seed", "7", "--scale", "0.05",
                         "--styles", "common," + ",".join(TOOLS)])
    return out


def _shape(m: dict) -> dict:
    """What a map does, without the tool's own words."""
    return {
        "columns": sorted(m.get("columns", {})), "dates": sorted(m.get("dates", {})),
        "values": {k: (sorted(set(v["map"].values())), v.get("blank")) for k, v in m.get("values", {}).items()},
        "counts": {k: v.get("minus", 0) for k, v in m.get("counts", {}).items()},
        "flags": {k: sorted(set(v["map"].values())) for k, v in m.get("flags", {}).items()},
        "yes_no_counts": sorted(m.get("yes_no_counts", {})), "minutes": sorted(m.get("minutes_after_open", {})),
        "from_target": sorted(m.get("flag_from_target", {})),
        "tags": {k: v for k, v in m.get("tags", {}).items() if k != "column"},
        "persons": len(m.get("person_columns", [])), "emails": len(m.get("email_columns", [])),
        "client": "client" in m, "not_in_export": sorted(m.get("not_in_export", [])),
        "drop_timezone": m.get("drop_timezone", False), "offsets": m.get("allowed_offsets"),
        "resolved_only": m.get("resolved_only_when_status"), "delimiter": m.get("delimiter", ","),
        "seconds": "%S" in (m.get("date_format") or m.get("date_formats", [""])[0]),
    }


def _column_pairs(en: dict, de: dict) -> dict[str, str]:
    """English column name -> German column name, for every column the map uses."""
    pairs: dict[str, str] = {}

    def add(a, b):
        assert pairs.get(a, b) == b, f"{a} maps to two German columns"
        pairs[a] = b
    for k in en.get("columns", {}):
        add(en["columns"][k], de["columns"][k])
    for k in en.get("dates", {}):
        add(en["dates"][k], de["dates"][k])
    for sec in ("values", "counts", "flags", "yes_no_counts"):
        for k in en.get(sec, {}):
            add(en[sec][k]["column"], de[sec][k]["column"])
    for k in en.get("minutes_after_open", {}):
        add(en["minutes_after_open"][k], de["minutes_after_open"][k])
    for k in en.get("flag_from_target", {}):
        for part in ("done", "target"):
            add(en["flag_from_target"][k][part], de["flag_from_target"][k][part])
    if "client" in en:
        add(en["client"]["column"], de["client"]["column"])
    if "tags" in en:
        add(en["tags"]["column"], de["tags"]["column"])
    for sec in ("person_columns", "email_columns"):
        for a, b in zip(en.get(sec, []), de.get(sec, [])):
            add(a, b)
    return pairs


def _value_pairs(en: dict, de: dict) -> dict[str, dict[str, str]]:
    """English column -> {English value: German value} for mapped values, flags and yes/no columns."""
    out: dict[str, dict[str, str]] = {}
    for sec in ("values", "flags"):
        for k, spec in en.get(sec, {}).items():
            german_for = {}
            for gv, common in de[sec][k]["map"].items():
                german_for.setdefault(common, gv)  # first German spelling of each common value
            out[spec["column"]] = {ev: german_for[common] for ev, common in spec["map"].items()}
    for k, spec in en.get("yes_no_counts", {}).items():
        g = de["yes_no_counts"][k]
        out[spec["column"]] = {spec["yes"]: g["yes"], spec["no"]: g["no"]}
    return out


def germanise(src, dst, en: dict, de: dict) -> None:
    """The English export as a German interface would write it."""
    enc = en.get("encoding", "utf-8-sig")
    enc = enc if isinstance(enc, str) else enc[0]  # a list is tried in order; the demo writes the first
    with open(src, newline="", encoding=enc) as f:
        table = list(csv.reader(f, delimiter=en.get("delimiter", ",")))
    cols, vals = _column_pairs(en, de), _value_pairs(en, de)
    date_cols = set(en.get("dates", {}).values()) | {s[p] for s in en.get("flag_from_target", {}).values()
                                                     for p in ("done", "target")}
    header = table[0]
    out = [[cols.get(h.strip(), h) for h in header]]
    for cells in table[1:]:
        row = []
        for h, v in zip(header, cells):
            h = h.strip()
            if h in date_cols and v.strip():
                en_fmt = en.get("date_format") or en["date_formats"][0]  # the demo writes the first form
                v = datetime.strptime(v.strip(), en_fmt).strftime(de["date_format"])
            elif h in vals and v.strip() in vals[h]:
                v = vals[h][v.strip()]
            row.append(v)
        out.append(row)
    out_enc = de.get("encoding", "utf-8-sig")
    with open(dst, "w", newline="", encoding=out_enc if isinstance(out_enc, str) else out_enc[0]) as f:
        csv.writer(f, delimiter=de.get("delimiter", ",")).writerows(out)


@pytest.mark.parametrize("tool", list(TOOLS))
def test_german_map_has_the_english_shape(tool):
    en, de = load_map(tool), load_map(tool + "_de")
    assert _shape(de) == _shape(en)
    assert "German" in de["tool"]


@pytest.mark.parametrize("tool", list(TOOLS))
def test_german_map_uses_german_names(tool):
    """Every column name and every value differs from English unless it is the same word in German."""
    en, de = load_map(tool), load_map(tool + "_de")
    same_ok = {"Status", "Kategorie", "Tags", "Chat", "Problem", "Incident", "Change", "Portal", "Agent", "Gruppe",
               "Monitoring", "true", "false", "ID", "Typ", "P3 - Normal", "Normal"}
    same_cols = [a for a, b in _column_pairs(en, de).items() if a == b and a not in same_ok]
    assert same_cols == []
    for col, pairs in _value_pairs(en, de).items():
        same = [a for a, b in pairs.items() if a == b and a not in same_ok]
        assert same == [], f"{tool} {col}: {same}"
    assert "ß" not in str(de)  # none of these vendor words needs the sharp s


@pytest.mark.parametrize("tool", list(TOOLS))
def test_german_export_reads_the_same_as_english(tool, exports, tmp_path):
    en, de = load_map(tool), load_map(tool + "_de")
    src = exports / TOOLS[tool]
    dst = tmp_path / f"de_{TOOLS[tool]}"
    germanise(src, dst, en, de)
    header = next(csv.reader(open(dst, encoding="utf-8-sig"), delimiter=de.get("delimiter", ",")))
    assert set(_column_pairs(en, de).values()) <= set(header)
    english = read(src, tool, allow_rejects=True)
    german = read(dst, tool + "_de", allow_rejects=True)
    assert len(english[0]) > 50
    assert german[0] == english[0]  # rows
    assert german[1] == english[1]  # rejects
    assert german[2] == english[2]  # names for the leak check
    assert german[3] == english[3]  # notes


@pytest.mark.parametrize("tool", list(TOOLS))
def test_english_export_with_the_german_map_stops(tool, exports):
    with pytest.raises(ReaderStop, match="missing column"):
        read(exports / TOOLS[tool], tool + "_de")


def test_german_value_not_in_the_map_stops(exports, tmp_path):
    en, de = load_map("servicenow"), load_map("servicenow_de")
    dst = tmp_path / "sn_de.csv"
    germanise(exports / TOOLS["servicenow"], dst, en, de)
    text = dst.read_text(encoding="utf-8-sig").replace("2 - Hoch", "2 - Dringend", 1)
    dst.write_text(text, encoding="utf-8-sig")
    with pytest.raises(ReaderStop, match="unknown value"):
        read(dst, "servicenow_de")
