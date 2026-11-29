"""Step 12: per-client branding (made-up data only). Logos are small pictures made here with Pillow.
The charts are a fake that records the colours it is given. If servicebrief/charts.py does not have
check_colours yet, a small stand-in with the same job is used for these tests only (see the fixture)."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from PIL import Image, PngImagePlugin

from servicebrief import batch, branding, leakcheck, report
from tests.test_batch import A, B, FakeBuild, setup  # noqa: F401  (setup is a fixture)
from tests.test_report import NAMES, FakeCharts, acme_rows, doc_text, write_tickets

CLIENT = "Acme"


def near(a, b) -> bool:
    """Word stores lengths in twips, so Cm(2) comes back a few EMU off."""
    return abs(a - b) < 500
NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.fixture(autouse=True)
def colour_check(monkeypatch):
    """Use charts.check_colours when it exists; until then a stand-in (a hex colour that is not too light)."""
    from servicebrief import charts
    if hasattr(charts, "check_colours"):
        return

    def stand_in(main, second):
        for c in (main, second):
            if c is None:
                continue
            if not (isinstance(c, str) and len(c) == 7 and c[0] == "#"):
                raise ValueError(f"{c!r} is not a colour written as #RRGGBB")
            try:
                int(c[1:], 16)
            except ValueError:
                raise ValueError(f"{c!r} is not a colour written as #RRGGBB") from None
            if branding._luminance(c[1:].upper()) > 0.8:
                raise ValueError(f"{c!r} is too light to read on white")
        return main, second

    monkeypatch.setattr(charts, "check_colours", stand_in, raising=False)


class ColourCharts(FakeCharts):
    """FakeCharts that also takes (and records) the colour arguments."""

    def __init__(self):
        super().__init__()
        self.colours: list[tuple] = []

    def _wrap(self, fn, a, main_colour=None, second_colour=None, **kw):
        self.colours.append((main_colour, second_colour))
        return fn(*a, **kw)

    def volume_trend(self, *a, **kw):
        return self._wrap(super().volume_trend, a, **kw)

    def backlog_trend(self, *a, **kw):
        return self._wrap(super().backlog_trend, a, **kw)

    def sla_trend(self, *a, **kw):
        return self._wrap(super().sla_trend, a, **kw)

    def sla_by_priority(self, *a, **kw):
        return self._wrap(super().sla_by_priority, a, **kw)

    def backlog_ageing(self, *a, **kw):
        return self._wrap(super().backlog_ageing, a, **kw)

    def hours_by_team(self, *a, **kw):
        return self._wrap(super().hours_by_team, a, **kw)

    def effort_pareto(self, *a, **kw):
        return self._wrap(super().effort_pareto, a, **kw)

    def reassignment_cost(self, *a, **kw):
        return self._wrap(super().reassignment_cost, a, **kw)


# ----------------------------------------------------------------------------------------------------------------
# Files

def png(path: Path, size=(40, 20), colour="red", text: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    info = PngImagePlugin.PngInfo()
    if text:
        info.add_text("Author", text)
    Image.new("RGB", size, colour).save(path, "PNG", pnginfo=info if text else None)
    return path


def jpeg(path: Path, size=(40, 20), artist: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, "blue")
    if artist:
        exif = Image.Exif()
        exif[0x013B] = artist  # Artist
        im.save(path, "JPEG", exif=exif)
    else:
        im.save(path, "JPEG")
    return path


def brand_file(tmp_path, body: str = "", name="brand.toml", client=CLIENT) -> Path:
    p = tmp_path / name
    p.write_text(f'client = "{client}"\n{body}', encoding="utf-8")
    return p


def read(tmp_path, body="", client=CLIENT, **kw):
    return branding.read_branding(brand_file(tmp_path, body), client, work_dir=tmp_path / "work", **kw)


def full_body(tmp_path):
    png(tmp_path / "logos" / "client.png", (80, 40))
    jpeg(tmp_path / "logos" / "prov.jpg", (30, 60))
    return ('display_name = "Acme Short"\nprovider_name = "Northbeam IT"\nlogo = "logos/client.png"\n'
            'provider_logo = "logos/prov.jpg"\nmain_colour = "#1F4E79"\nsecond_colour = "#C55A11"\n'
            'template = "compact"\n')


# ----------------------------------------------------------------------------------------------------------------
# Reading: every stop

def test_good_file_is_read(tmp_path):
    b = read(tmp_path, full_body(tmp_path))
    assert (b.client, b.display_name, b.provider_name) == (CLIENT, "Acme Short", "Northbeam IT")
    assert (b.main_colour, b.second_colour, b.template) == ("#1F4E79", "#C55A11", "compact")
    assert b.logo.is_file() and b.provider_logo.is_file()


def test_only_client_gives_defaults(tmp_path):
    b = read(tmp_path)
    assert (b.display_name, b.provider_name, b.logo, b.provider_logo, b.main_colour, b.template) == \
        (CLIENT, None, None, None, None, "standard")


def test_unknown_key_is_named_with_a_suggestion(tmp_path):
    with pytest.raises(branding.BrandingError, match=r"main_color.*did you mean main_colour"):
        read(tmp_path, 'main_color = "#1F4E79"\n')


def test_unknown_key_without_a_near_match(tmp_path):
    with pytest.raises(branding.BrandingError, match="zzzz") as e:
        read(tmp_path, 'zzzz = 1\n')
    assert "did you mean" not in str(e.value)


@pytest.mark.parametrize("body", ['display_name = 5\n', 'provider_name = true\n', 'logo = 3\n',
                                  'main_colour = 255\n', 'template = 1\n'])
def test_wrong_type(tmp_path, body):
    with pytest.raises(branding.BrandingError):
        read(tmp_path, body)


def test_missing_client_line(tmp_path):
    p = tmp_path / "b.toml"
    p.write_text('display_name = "X"\n', encoding="utf-8")
    with pytest.raises(branding.BrandingError, match="client"):
        branding.read_branding(p, CLIENT, work_dir=tmp_path / "w")


def test_client_mismatch(tmp_path):
    with pytest.raises(branding.BrandingError, match="another client"):
        branding.read_branding(brand_file(tmp_path, client="Other AG"), CLIENT, work_dir=tmp_path / "w")


@pytest.mark.parametrize("body", ['display_name = ""\n', 'provider_name = "   "\n'])
def test_empty_names(tmp_path, body):
    with pytest.raises(branding.BrandingError, match="empty"):
        read(tmp_path, body)


def test_name_with_a_line_break(tmp_path):
    with pytest.raises(branding.BrandingError, match="line breaks"):
        read(tmp_path, 'display_name = "A\\nB"\n')


@pytest.mark.parametrize("colour", ["red", "#12", "#GGGGGG", "#FFFFFF"])
def test_bad_or_too_light_colour(tmp_path, colour):
    with pytest.raises(branding.BrandingError, match="colour"):
        read(tmp_path, f'main_colour = "{colour}"\n')


def test_bad_second_colour(tmp_path):
    with pytest.raises(branding.BrandingError, match="colour"):
        read(tmp_path, 'second_colour = "#FFFFFF"\n')


def test_template_not_in_the_list(tmp_path):
    with pytest.raises(branding.BrandingError, match="template"):
        read(tmp_path, 'template = "fancy"\n')


def test_missing_logo(tmp_path):
    with pytest.raises(branding.BrandingError, match="does not exist"):
        read(tmp_path, 'logo = "logos/none.png"\n')


def test_absolute_logo_path(tmp_path):
    with pytest.raises(branding.BrandingError, match="relative"):
        read(tmp_path, f'logo = {str((tmp_path / "x.png").resolve())!r}\n'.replace("'", '"'))


def test_logo_path_outside_the_branding_folder(tmp_path):
    folder = tmp_path / "branding"
    folder.mkdir()
    png(tmp_path / "outside.png")  # a real picture, so only the path is wrong
    with pytest.raises(branding.BrandingError, match="inside"):
        read(folder, 'logo = "../outside.png"\n')


def test_logo_that_is_not_a_picture_even_with_a_png_name(tmp_path):
    (tmp_path / "fake.png").write_text("not a picture at all", encoding="utf-8")
    with pytest.raises(branding.BrandingError, match="not a PNG or JPEG"):
        read(tmp_path, 'logo = "fake.png"\n')


def test_gif_with_a_png_name_is_refused(tmp_path):
    Image.new("RGB", (5, 5)).save(tmp_path / "g.png", "GIF")
    with pytest.raises(branding.BrandingError, match="not a PNG or JPEG"):
        read(tmp_path, 'logo = "g.png"\n')


def test_png_that_is_really_a_jpeg_is_accepted_by_its_contents(tmp_path):
    jpeg(tmp_path / "j.png")
    assert read(tmp_path, 'logo = "j.png"\n').logo.is_file()


def test_logo_over_2_mb(tmp_path):
    p = png(tmp_path / "big.png")
    with open(p, "ab") as f:
        f.write(b"\0" * (2 * 1024 * 1024 + 1))
    with pytest.raises(branding.BrandingError, match="at most 2 MB"):
        read(tmp_path, 'logo = "big.png"\n')


def test_logo_over_4000_pixels(tmp_path):
    png(tmp_path / "wide.png", (4001, 2))
    with pytest.raises(branding.BrandingError, match="4000"):
        read(tmp_path, 'logo = "wide.png"\n')


def test_logo_exactly_4000_pixels_is_fine(tmp_path):
    png(tmp_path / "ok.png", (4000, 2))
    assert read(tmp_path, 'logo = "ok.png"\n').logo.is_file()


def test_damaged_logo_stops(tmp_path):
    p = png(tmp_path / "d.png", (50, 50))
    data = p.read_bytes()
    p.write_bytes(data[:60])  # header kept, the rest cut off
    with pytest.raises(branding.BrandingError, match="could not be opened"):
        read(tmp_path, 'logo = "d.png"\n')


def test_unreadable_toml(tmp_path):
    p = tmp_path / "b.toml"
    p.write_text("client = \n", encoding="utf-8")
    with pytest.raises(branding.BrandingError, match="not a readable"):
        branding.read_branding(p, CLIENT, work_dir=tmp_path / "w")


# ----------------------------------------------------------------------------------------------------------------
# Logos are re-encoded without metadata

def test_png_text_chunk_is_gone(tmp_path):
    png(tmp_path / "a.png", text="Hanna Quist")
    assert b"Hanna Quist" in (tmp_path / "a.png").read_bytes()  # the original does carry it
    b = read(tmp_path, 'logo = "a.png"\n')
    data = b.logo.read_bytes()
    assert b"Hanna Quist" not in data and b"tEXt" not in data and b"Author" not in data
    with Image.open(b.logo) as im:
        assert im.format == "PNG" and im.size == (40, 20) and not im.info.get("Author")


def test_jpeg_exif_is_gone(tmp_path):
    jpeg(tmp_path / "a.jpg", artist="Hanna Quist")
    assert b"Hanna Quist" in (tmp_path / "a.jpg").read_bytes()
    b = read(tmp_path, 'logo = "a.jpg"\n')
    assert b"Hanna Quist" not in b.logo.read_bytes()
    with Image.open(b.logo) as im:
        assert im.format == "PNG" and not im.getexif()


def test_copy_is_a_new_file_in_the_work_folder(tmp_path):
    png(tmp_path / "a.png")
    b = read(tmp_path, 'logo = "a.png"\n')
    assert b.logo != tmp_path / "a.png" and (tmp_path / "work") in b.logo.parents


def test_transparent_logo_keeps_its_transparency(tmp_path):
    Image.new("RGBA", (10, 10), (255, 0, 0, 0)).save(tmp_path / "t.png", "PNG")
    b = read(tmp_path, 'logo = "t.png"\n')
    with Image.open(b.logo) as im:
        assert im.mode == "RGBA" and im.getpixel((0, 0))[3] == 0


# ----------------------------------------------------------------------------------------------------------------
# Template and command line

def test_template_passes_the_reader_and_is_never_overwritten(tmp_path, capsys):
    out = tmp_path / "t.toml"
    branding.main(["--client", CLIENT, "--out", str(out)])
    assert branding.read_branding(out, CLIENT, work_dir=tmp_path / "w").template == "standard"
    with pytest.raises(SystemExit, match="never overwritten"):
        branding.main(["--client", CLIENT, "--out", str(out)])


def test_template_refuses_a_quote_in_the_name():
    with pytest.raises(branding.BrandingError):
        branding.template('A "B"')


# ----------------------------------------------------------------------------------------------------------------
# The report

def build(tmp_path, brand=None, name="r.docx", charts=None, copy="internal", names=None, **kw):
    charts = charts or ColourCharts()
    path = report.build_report(write_tickets(tmp_path, acme_rows(), f"t_{name}.csv"), CLIENT, "2026-03",
                               tmp_path / name, charts=charts, branding=brand, copy=copy,
                               names=names if names is not None else set(NAMES), **kw)
    return Document(str(path)), charts, path


def shd_fills(doc):
    t = doc.tables[0]
    return [tc.find(f"{NS}tcPr/{NS}shd").get(f"{NS}fill") for tc in
            (c._tc for c in t.rows[0].cells)]


def images(path):
    with zipfile.ZipFile(path) as z:
        return [n for n in z.namelist() if n.startswith("word/media/")]


def test_branded_report_looks_branded(tmp_path):
    brand = read(tmp_path, full_body(tmp_path).replace('"compact"', '"standard"'))
    doc, charts, path = build(tmp_path, tmp_path / "brand.toml")
    for style in ("Title", "Heading 1", "Heading 2"):
        assert doc.styles[style].font.color.rgb == RGBColor.from_string("1F4E79")
    assert set(shd_fills(doc)) == {"1F4E79"}
    first = doc.tables[0].rows[0].cells[0].paragraphs[0].runs[0]
    assert first.font.color.rgb == RGBColor(255, 255, 255) and first.bold
    text = doc_text(doc)
    assert "Prepared by Northbeam IT" in text and "Acme Short" in text
    footer = doc.sections[0].footer.paragraphs[0].text
    assert footer == "Northbeam IT - INTERNAL - DeskScribe draft - Acme Short - 2026-03"
    cover = [p.text for p in doc.paragraphs[:6]]
    assert cover.index("Monthly service review") < cover.index("Acme Short") < cover.index("March 2026")
    assert cover.index("March 2026") < cover.index("Prepared by Northbeam IT")
    # the fake charts are all the same picture (one image part); the two logos are two more
    _, _, plain_path = build(tmp_path, None, name="plain.docx", charts=FakeCharts())
    assert len(images(path)) == len(images(plain_path)) + 2 and brand.logo.is_file()
    # seven charts (no hours file, so no hours chart), each given both colours
    assert len(charts.colours) == 7 and all(c == ("#1F4E79", "#C55A11") for c in charts.colours)


def test_logo_size_limits_on_the_cover(tmp_path):
    read(tmp_path, full_body(tmp_path))
    doc, _, _ = build(tmp_path, tmp_path / "brand.toml")
    logos = [s for s in doc.inline_shapes][:2]
    assert len(logos) == 2
    for s in logos:
        assert s.width <= Cm(4) + 1 and s.height <= Cm(2) + 1
    # 80x40 client logo: 4 cm x 2 cm; 30x60 provider logo: tall, so 1 cm x 2 cm
    assert (logos[1].width, logos[1].height) == (Cm(4), Cm(2))
    assert abs(logos[0].width - Cm(1)) < 100 and abs(logos[0].height - Cm(2)) < 100


def test_client_copy_has_the_branding_too(tmp_path):
    read(tmp_path, full_body(tmp_path))
    doc, _, _ = build(tmp_path, tmp_path / "brand.toml", copy="client", name="c.docx")
    assert doc.sections[0].footer.paragraphs[0].text == "Northbeam IT - DeskScribe draft - Acme Short - 2026-03"
    assert "INTERNAL" not in doc_text(doc)


def test_light_main_colour_gets_black_header_text(tmp_path):
    brand_file(tmp_path, 'main_colour = "#2E8B57"\n')
    doc, _, _ = build(tmp_path, tmp_path / "brand.toml")
    assert set(shd_fills(doc)) == {"2E8B57"}
    assert doc.tables[0].rows[0].cells[0].paragraphs[0].runs[0].font.color.rgb == RGBColor(0, 0, 0)


def test_contrast_rule():
    assert branding.header_text_colour("#1F4E79") == "FFFFFF"
    assert branding.header_text_colour("#2E8B57") == "000000"  # 4.25 to 1 on white
    assert branding.contrast_with_white("000000") == pytest.approx(21.0)


def test_compact_template(tmp_path):
    brand_file(tmp_path, 'template = "compact"\n')
    doc, _, _ = build(tmp_path, tmp_path / "brand.toml")
    sec = doc.sections[0]
    assert all(near(m, Cm(1.5)) for m in (sec.left_margin, sec.right_margin, sec.top_margin, sec.bottom_margin))
    assert doc.styles["Normal"].font.size == Pt(9.5)
    assert {s.width for s in doc.inline_shapes} == {Cm(13)}


def test_standard_template_is_todays_layout(tmp_path):
    brand_file(tmp_path, 'template = "standard"\n')
    doc, _, _ = build(tmp_path, tmp_path / "brand.toml")
    sec = doc.sections[0]
    assert near(sec.left_margin, Cm(2)) and doc.styles["Normal"].font.size != Pt(9.5)
    assert {s.width for s in doc.inline_shapes} == {Cm(16)}


def test_no_branding_same_text_and_structure(tmp_path):
    """branding=None and a branding file that changes nothing give the same words, order, styles and tables."""
    plain, plain_charts, _ = build(tmp_path, None, name="plain.docx", charts=FakeCharts())
    brand_file(tmp_path, "")
    same, _, _ = build(tmp_path, tmp_path / "brand.toml", name="same.docx")
    assert [(p.style.name, p.text) for p in plain.paragraphs] == [(p.style.name, p.text) for p in same.paragraphs]
    assert [[c.text for c in r.cells] for t in plain.tables for r in t.rows] == \
        [[c.text for c in r.cells] for t in same.tables for r in t.rows]
    assert [t.style.name for t in plain.tables] == [t.style.name for t in same.tables]
    assert doc_text(plain) == doc_text(same)
    assert len(plain.inline_shapes) == len(same.inline_shapes)
    for doc in (plain, same):
        assert near(doc.sections[0].left_margin, Cm(2)) and doc.styles["Title"].font.color.rgb == RGBColor.from_string("17365D")
    assert not any(tc.find(f"{NS}tcPr/{NS}shd") is not None for tc in (c._tc for c in plain.tables[0].rows[0].cells))


def test_no_branding_charts_get_no_colour_arguments(tmp_path):
    """The old chart fake takes no colour arguments: an unbranded run must not pass any."""
    build(tmp_path, None, charts=FakeCharts())  # would raise TypeError if colours were passed


def test_branding_for_another_client_stops(tmp_path):
    brand_file(tmp_path, client="Other AG")
    with pytest.raises(branding.BrandingError, match="another client"):
        build(tmp_path, tmp_path / "brand.toml")


def test_provider_name_on_the_names_list_stops_the_report(tmp_path):
    brand_file(tmp_path, 'provider_name = "Hanna Quist Consulting"\n')
    with pytest.raises(leakcheck.LeakFound):
        build(tmp_path, tmp_path / "brand.toml", names={"Hanna Quist"})
    assert not (tmp_path / "r.docx").exists()


def test_display_name_on_the_names_list_stops_the_report(tmp_path):
    brand_file(tmp_path, 'display_name = "Hanna Quist GmbH"\n')
    with pytest.raises(leakcheck.LeakFound):
        build(tmp_path, tmp_path / "brand.toml", names={"Hanna Quist"})


def test_names_are_never_sent_to_a_model(tmp_path):
    """Both names go to the commentary prompt's list of organisation names."""
    seen = {}

    class Spy:
        mode, fallback = "rules", None

        def draft(self, facts, allowed=(), never_send=(), allow=(), orgs=()):
            seen["orgs"] = list(orgs)
            from servicebrief import commentary
            return commentary.Commentator("rules").draft(facts, allowed, never_send, allow, orgs)

    brand_file(tmp_path, 'display_name = "Acme Short"\nprovider_name = "Northbeam IT"\n')
    build(tmp_path, tmp_path / "brand.toml", commentator=Spy())
    assert {CLIENT, "Acme Short", "Northbeam IT"} <= set(seen["orgs"])


def test_build_copies_gives_both_copies_the_same_branding(tmp_path):
    read(tmp_path, full_body(tmp_path))
    done = report.build_copies(write_tickets(tmp_path, acme_rows(), "t.csv"), CLIENT, "2026-03", tmp_path / "o.docx",
                               set(NAMES), charts=ColourCharts(), branding=tmp_path / "brand.toml")
    for copy, path in done.items():
        doc = Document(str(path))
        assert "Northbeam IT - " in doc.sections[0].footer.paragraphs[0].text
        assert doc.styles["Heading 1"].font.color.rgb == RGBColor.from_string("1F4E79")
        assert len(images(path)) >= 3  # the chart picture(s) and both logos


def test_cli_takes_a_branding_file(tmp_path, monkeypatch):
    seen = {}

    def fake_copies(*a, **kw):
        seen.update(kw)
        return {}

    monkeypatch.setattr(report, "build_copies", fake_copies)
    names = tmp_path / "n.txt"
    names.write_text("Hanna Quist\n", encoding="utf-8")
    report.main(["--tickets", "t.csv", "--client", CLIENT, "--month", "2026-03", "--out", "o.docx", "--names",
                 str(names), "--branding", "b.toml"])
    assert seen["branding"] == "b.toml"


def test_cli_stops_on_a_bad_branding_file(tmp_path):
    p = write_tickets(tmp_path, acme_rows(), "t.csv")
    names = tmp_path / "n.txt"
    names.write_text("Hanna Quist\n", encoding="utf-8")
    brand_file(tmp_path, 'template = "fancy"\n')
    with pytest.raises(SystemExit, match="Stopped: .*template"):
        report.main(["--tickets", str(p), "--client", CLIENT, "--month", "2026-03", "--out",
                     str(tmp_path / "o.docx"), "--names", str(names), "--branding", str(tmp_path / "brand.toml")])


# ----------------------------------------------------------------------------------------------------------------
# Many clients

def brand_dir(tmp_path, files: dict[str, str]):
    d = tmp_path / "brand"
    d.mkdir(exist_ok=True)
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8")
    return d


def run_batch(setup, monkeypatch, fake, files, **kw):  # noqa: F811
    tmp, t, names, sla, nd = setup
    monkeypatch.setattr(batch.report, "build_copies", fake)
    d = brand_dir(tmp, files) if files is not None else None
    rows, _ = batch.run(t, "2026-10", names, tmp / "out", sla_dir=sla, notes_dir=nd, branding_dir=d,
                        log=lambda _: None, **kw)
    return {r.client: r for r in rows}, rows


def test_branding_matched_by_contents_not_file_name(setup, monkeypatch):  # noqa: F811
    fake = FakeBuild()
    rows, _ = run_batch(setup, monkeypatch, fake, {"zzz.toml": f'client = "{A}"\n', "aaa.toml": f'client = "{B}"\n'})
    kw = dict(fake.calls)
    assert kw[A]["branding"].name == "zzz.toml" and kw[B]["branding"].name == "aaa.toml"
    assert kw[A]["branding"] != kw[B]["branding"]
    assert rows[A].status == batch.READY
    assert not any("no branding file" in w for w in rows[B].warnings)


def test_missing_branding_gives_a_remark_and_the_default_look(setup, monkeypatch):  # noqa: F811
    fake = FakeBuild()
    rows, _ = run_batch(setup, monkeypatch, fake, {"a.toml": f'client = "{A}"\n'})
    kw = dict(fake.calls)
    assert kw[B]["branding"] is None
    assert any("no branding file" in w for w in rows[B].warnings) and rows[B].status == batch.WARN


def test_no_branding_dir_means_no_remark(setup, monkeypatch):  # noqa: F811
    fake = FakeBuild()
    rows, _ = run_batch(setup, monkeypatch, fake, None)
    assert all(kw["branding"] is None for _, kw in fake.calls)
    assert not any("branding" in w for r in rows.values() for w in r.warnings)


def test_two_branding_files_for_one_client(setup, monkeypatch):  # noqa: F811
    fake = FakeBuild()
    rows, _ = run_batch(setup, monkeypatch, fake, {"a.toml": f'client = "{A}"\n', "b.toml": f'client = "{A}"\n'})
    assert rows[A].status == batch.PROBLEM and rows[A].problem == "branding problem"
    assert "a.toml" in rows[A].details and "b.toml" in rows[A].details
    assert rows[A].advice and A not in [c for c, _ in fake.calls]
    assert rows[B].client_copy  # the others carry on


def test_broken_branding_file_gets_a_row(setup, monkeypatch):  # noqa: F811
    fake = FakeBuild()
    _, rows = run_batch(setup, monkeypatch, fake, {"bad.toml": "client = \n", "noclient.toml": 'template = "x"\n'})
    bad = [r for r in rows if r.client == "(a file)"]
    assert len(bad) == 2 and all(r.problem == "branding problem" for r in bad)
    assert any("bad.toml" in r.details for r in bad) and any("noclient.toml" in r.details for r in bad)


def test_branding_error_in_a_build_is_a_branding_problem(setup, monkeypatch):  # noqa: F811
    fake = FakeBuild({B: branding.BrandingError("logo.png: not a PNG or JPEG picture")})
    rows, _ = run_batch(setup, monkeypatch, fake, {"a.toml": f'client = "{B}"\n'})
    assert rows[B].problem == "branding problem" and rows[B].status == batch.PROBLEM
    assert rows[A].status in (batch.READY, batch.WARN)
    assert "branding problem" in batch.ADVICE


def test_batch_cli_takes_branding_dir(setup, monkeypatch, tmp_path):  # noqa: F811
    seen = {}
    monkeypatch.setattr(batch, "run", lambda *a, **kw: (seen.update(kw), ([], tmp_path / "s.xlsx"))[1])
    batch.main(["--tickets", "t.csv", "--month", "2026-10", "--names", "n.txt", "--out", "o", "--branding-dir", "bd"])
    assert seen["branding_dir"] == "bd"


# ---- review points (Step 12 checker) -------------------------------------------------------------------------
def test_overlong_and_invisible_characters_in_names_stop(tmp_path):
    with pytest.raises(branding.BrandingError, match="80 at most"):
        read(tmp_path, f'provider_name = "{"x" * 81}"\n')
    with pytest.raises(branding.BrandingError, match="invisible"):
        read(tmp_path, 'display_name = "Acme \u202e Ltd"\n')


def test_batch_branding_file_with_extra_spaces_in_the_client_name(tmp_path):
    from servicebrief import batch
    d = tmp_path / "b"
    d.mkdir()
    (d / "x.toml").write_text('client = "Alpha   Werk AG"\n', encoding="utf-8")
    found, bad = batch._sla_files(d, "branding")
    assert list(found) == ["Alpha Werk AG"] and not bad
