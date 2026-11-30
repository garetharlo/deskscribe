"""The PowerPoint copy (slides.py). All data is made up. The reports are built by the real report code with the real
charts; no LibreOffice or PowerPoint is needed."""
import zipfile
from pathlib import Path

import pytest
from docx import Document
from PIL import Image
from pptx import Presentation
from pptx.util import Pt

from servicebrief import batch, commentary, leakcheck, page, pdf, report, slides
from tests.test_report import NAMES, calm, plain_hours, resolved, sla_file, write_hours, write_tickets

NOTES = ("Client: Calm\nMonth: 2026-03\n\n## Major incidents\n- Mail was down for 2 hours.\n## Actions\n"
         "- Check the rules first.\n## Risks\n- Two licences end in April.\n## Other\n- Office move in May.\n")


def inputs(tmp_path):
    rows = calm("2026-02") + calm("2026-03") + [resolved("Calm", "2026-03", category="Printing")]
    notes = tmp_path / "notes.txt"
    notes.write_text(NOTES, encoding="utf-8")
    logo = tmp_path / "logo.png"
    Image.new("RGB", (200, 100), "#1F4E79").save(logo)
    brand = tmp_path / "brand.toml"
    brand.write_text('client = "Calm"\ndisplay_name = "Calm Group"\nprovider_name = "Northbeam"\nlogo = "logo.png"\n'
                     'main_colour = "#7A1F3D"\n', encoding="utf-8")
    return dict(tickets=write_tickets(tmp_path, rows), notes=notes, brand=brand,
                hours=write_hours(tmp_path, plain_hours()), sla=sla_file(tmp_path, client="Calm"))


def build(tmp_path, lang="en", branded=True, **kw):
    i = inputs(tmp_path)
    return report.build_copies(i["tickets"], "Calm", "2026-03", tmp_path / "out" / "calm.docx", set(NAMES),
                               hours_csv=i["hours"], sla_settings=i["sla"], notes_path=i["notes"],
                               branding=i["brand"] if branded else None,
                               commentator=commentary.Commentator("rules", lang, log=lambda _: None),
                               **{"pptx": True, **kw})


def words(texts):
    return [w for t in texts for w in t.split()]


def all_text(path):
    return "\n".join(slides.deck_texts(path))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return build(tmp_path_factory.mktemp("deck"))


def test_off_unless_asked(tmp_path):
    done = build(tmp_path, pptx=False)
    assert set(done) == {"client", "internal"} and not list((tmp_path / "out").glob("*.pptx"))


def test_each_deck_says_what_its_own_word_copy_says(built):
    for copy in report.COPIES:
        word = pdf.visible_texts(built[copy])
        deck = slides.deck_texts(built[f"{copy}_pptx"])
        assert not set(words(word)) - set(words(deck))
        extra = set(words(deck)) - set(words(word))
        assert extra <= {"(continued)"}
        slides.check_same(built[copy], built[f"{copy}_pptx"])


def test_client_deck_keeps_the_privacy_split(built):
    client, internal = all_text(built["client_pptx"]), all_text(built["internal_pptx"])
    for only_internal in ("INTERNAL", "Hours and absence by team", "Booked hours", "Two licences end in April",
                          "Risks and points to watch", "Automate next", "How the commentary was written"):
        assert only_internal in internal and only_internal not in client, only_internal
    for both in ("Mail was down for 2 hours.", "Office move in May.", "Calm Group", "Prepared by Northbeam"):
        assert both in client and both in internal
    pictures = [sum(1 for s in Presentation(str(built[k])).slides for x in s.shapes if x.shape_type == 13)
                for k in ("client_pptx", "internal_pptx")]
    assert pictures[0] < pictures[1]  # the hours chart is internal only


def test_branding_properties_and_no_template_leftovers(built):
    prs = Presentation(str(built["client_pptx"]))
    cp = prs.core_properties
    assert cp.author == cp.last_modified_by == "DeskScribe" and cp.title == "Monthly service review Calm 2026-03"
    assert not cp.comments and not cp.subject and cp.created.strftime("%Y-%m-%d") == "2026-04-01"
    title = prs.slides[1].shapes.title.text_frame.paragraphs[0].runs[0].font
    assert str(title.color.rgb) == "7A1F3D" and title.name == "Calibri" and title.size == Pt(28)
    table = next(x for s in prs.slides for x in s.shapes if x.has_table).table
    assert str(table.cell(0, 0).fill.fore_color.rgb) == "7A1F3D"
    descr = [x._element.nvPicPr.cNvPr.get("descr") for s in prs.slides for x in s.shapes if x.shape_type == 13]
    assert "Logo" in descr and any(d.startswith("Figure 1: ") for d in descr)
    with zipfile.ZipFile(built["client_pptx"]) as z:
        names = z.namelist()
        blob = b"".join(z.read(n) for n in names if n.endswith((".xml", ".rels")))
    assert not [n for n in names if "thumbnail" in n or "printerSettings" in n or n == "docProps/app.xml"]
    assert b"Steve" not in blob and b"python-pptx" not in blob
    assert not leakcheck.check_pptx(built["internal_pptx"], set(NAMES))


def test_german(tmp_path):
    done = build(tmp_path, lang="de", branded=False)
    text = all_text(done["internal_pptx"])
    assert "Monatlicher Servicebericht" in text and "(Fortsetzung)" in text and "(continued)" not in text
    assert "Monthly service review" not in text


def plain_docx(path, text="All is well."):
    d = report._Doc()
    d.doc.add_paragraph("Monthly service review", style="Title")
    d.heading("Summary")
    d.text(text)
    d.table("Rows", ["Name", "Count"], [["Printing", "12"]])
    d.doc.core_properties.author = "DeskScribe"
    d.doc.save(str(path))
    return path


def test_a_planted_name_stops_the_deck_and_leaves_nothing(tmp_path):
    src = plain_docx(tmp_path / "a.docx", "Call Hanna Quist about it.")
    (tmp_path / "a.pptx").write_bytes(b"old deck")  # an earlier run's deck must not survive either
    with pytest.raises(slides.SlidesError, match="leak check") as e:
        slides.to_pptx(src, names={"Hanna Quist"})
    assert "Quist" not in str(e.value) and not list(tmp_path.glob("*.pptx"))


@pytest.mark.parametrize("where", ["slide", "split runs", "table", "notes", "alt text", "shape name", "author",
                                   "title", "last modified by", "picture text", "unreadable part"])
def test_leak_check_reads_every_place_in_a_deck(tmp_path, where):
    from PIL import PngImagePlugin
    deck = slides.to_pptx(plain_docx(tmp_path / "a.docx"))
    assert leakcheck.check_pptx(deck, {"Hanna Quist"}) == []
    prs = Presentation(str(deck))
    slide = prs.slides[1]
    picture = tmp_path / "p.png"
    info = PngImagePlugin.PngInfo()
    if where == "picture text":
        info.add_text("Author", "Hanna Quist")
    Image.new("RGB", (8, 8), "white").save(picture, pnginfo=info)
    if where == "slide":
        slide.shapes.add_textbox(0, 0, 9, 9).text_frame.text = "Hanna Quist"
    elif where == "split runs":
        p = slide.shapes.add_textbox(0, 0, 9, 9).text_frame.paragraphs[0]
        for piece in ("Han", "na Qu", "ist"):
            p.add_run().text = piece
    elif where == "table":
        next(x for x in slide.shapes if x.has_table).table.cell(1, 0).text = "Hanna Quist"
    elif where == "notes":
        slide.notes_slide.notes_text_frame.text = "Hanna Quist"
    elif where in ("alt text", "shape name", "picture text"):
        shape = slide.shapes.add_picture(str(picture), 0, 0)
        shape.name = "Hanna Quist" if where == "shape name" else "Chart"
        shape._element.nvPicPr.cNvPr.set("descr", "Hanna Quist" if where == "alt text" else "chart")
    elif where == "author":
        prs.core_properties.author = "Hanna Quist"
    elif where == "title":
        prs.core_properties.title = "Hanna Quist"
    elif where == "last modified by":
        prs.core_properties.last_modified_by = "Hanna Quist"
    prs.save(str(deck))
    if where == "unreadable part":
        with zipfile.ZipFile(deck, "a") as z:
            z.writestr("ppt/printerSettings/printerSettings1.bin", b"x")
    assert leakcheck.check_pptx(deck, {"Hanna Quist"})


@pytest.mark.parametrize("change,message", [("drop", "lacks"), ("add", "not in the Word file"),
                                            ("notes", "speaker notes"), ("picture", "same pictures")])
def test_a_deck_that_differs_from_its_word_file_is_refused(tmp_path, change, message):
    src = plain_docx(tmp_path / "a.docx")
    deck = slides.to_pptx(src)
    prs = Presentation(str(deck))
    slide = prs.slides[1]
    if change == "drop":
        next(x for x in slide.shapes if x.has_table).table.cell(1, 1).text = ""
    elif change == "add":
        slide.shapes.add_textbox(0, 0, 9, 9).text_frame.text = "Overtime was 14 hours."
    elif change == "notes":
        slide.notes_slide.notes_text_frame.text = "All is well."
    else:
        Image.new("RGB", (8, 8), "red").save(tmp_path / "p.png")
        slide.shapes.add_picture(str(tmp_path / "p.png"), 0, 0)
    prs.save(str(deck))
    with pytest.raises(slides.SlidesError, match=message):
        slides.check_same(src, deck)


def test_a_failed_check_leaves_no_deck(tmp_path, monkeypatch):
    monkeypatch.setattr(slides, "check_same", lambda *a: (_ for _ in ()).throw(slides.SlidesError("differs")))
    with pytest.raises(slides.SlidesError, match="differs"):
        slides.to_pptx(plain_docx(tmp_path / "a.docx"))
    assert not list(tmp_path.glob("*.pptx"))


def test_something_the_deck_cannot_show_stops_it(tmp_path):
    from docx.oxml import OxmlElement
    src = plain_docx(tmp_path / "a.docx")
    d = Document(str(src))
    d.element.body.insert(0, OxmlElement("w:sdt"))
    d.save(str(src))
    with pytest.raises(slides.SlidesError, match="cannot show"):
        slides.to_pptx(src)
    assert not list(tmp_path.glob("*.pptx"))


def test_long_content_goes_over_slides_whole_and_inside_them(tmp_path):
    d = report._Doc()
    d.doc.add_paragraph("Monthly service review", style="Title")
    d.heading("Long note")
    d.text(" ".join(f"Sentence {i} says the backup job ran and was checked." for i in range(150)))
    d.bullet("x" * 900)
    d.heading("Long table")
    d.table("Many rows", ["Category", "Tickets"],
            [[f"Category {i} " + "with a long name " * (i % 5), str(i)] for i in range(80)])
    d.table("A tall row", ["Category", "Words"], [["Tall", "word " * 1500]])
    d.doc.save(str(tmp_path / "a.docx"))
    deck = slides.to_pptx(tmp_path / "a.docx")  # check_same inside: no word lost
    prs = Presentation(str(deck))
    titles = [s.shapes.title.text for s in prs.slides]
    assert titles.count("Long note (continued)") >= 2 and titles.count("Long table (continued)") >= 4
    for slide in prs.slides:
        boxes = [x for x in slide.shapes if x != slide.shapes.title]
        for x in [slide.shapes.title, *boxes]:
            assert x.left >= 0 and x.top >= 0
            assert x.left + x.width <= prs.slide_width and x.top + x.height <= prs.slide_height
        for x in boxes:
            if x.has_table:
                assert x.table.cell(0, 0).text == "Category"  # the header row is repeated
                for row in x.table.rows:
                    for cell in row.cells:
                        assert all(r.font.size == Pt(12) for r in cell.text_frame.paragraphs[0].runs)
            elif x.has_text_frame:
                assert all(r.font.size >= Pt(10) for p in x.text_frame.paragraphs for r in p.runs)  # never shrunk
    rows = [x.table.cell(r, 1).text for s in prs.slides for x in s.shapes if x.has_table
            for r in range(1, len(x.table.rows))]
    assert rows[:80] == [str(i) for i in range(80)]
    captions = [t for t in slides.deck_texts(deck) if t.startswith("Table 1: ")]
    assert captions[0] == "Table 1: Many rows" and set(captions[1:]) == {"Table 1: Many rows (continued)"}


def test_a_deck_that_fails_removes_everything_the_run_made(tmp_path, monkeypatch):
    calls = []
    real = slides.to_pptx

    def second_fails(path, **kw):
        calls.append(path)
        if len(calls) == 2:
            raise slides.SlidesError("no")
        return real(path, **kw)
    monkeypatch.setattr(slides, "to_pptx", second_fails)
    with pytest.raises(slides.SlidesError):
        build(tmp_path)
    assert not list((tmp_path / "out").glob("*.docx")) and not list((tmp_path / "out").glob("*.pptx"))


def test_a_run_without_the_option_removes_an_earlier_deck(tmp_path):
    (tmp_path / "out").mkdir()
    for copy in report.COPIES:
        (tmp_path / "out" / f"calm_{copy}.pptx").write_bytes(b"old figures")
    build(tmp_path, pptx=False)
    assert not list((tmp_path / "out").glob("*.pptx"))


def test_command_lines(tmp_path, capsys):
    i = inputs(tmp_path)
    names = tmp_path / "names.txt"
    names.write_text("\n".join(NAMES), encoding="utf-8")
    report.main(["--tickets", str(i["tickets"]), "--client", "Calm", "--month", "2026-03", "--names", str(names),
                 "--out", str(tmp_path / "one" / "r.docx"), "--pptx"])
    assert sorted(p.name for p in (tmp_path / "one").glob("*.pptx")) == ["r_client.pptx", "r_internal.pptx"]
    assert "r_client.pptx" in capsys.readouterr().out
    sla = tmp_path / "sla"
    sla.mkdir()
    (sla / "calm.toml").write_text(Path(i["sla"]).read_text(encoding="utf-8"), encoding="utf-8")
    assert batch.main(["--tickets", str(i["tickets"]), "--month", "2026-03", "--names", str(names), "--sla-dir",
                       str(sla), "--out", str(tmp_path / "all"), "--pptx"]) == 0
    assert len(list((tmp_path / "all").glob("*.pptx"))) == 2
    from openpyxl import load_workbook
    row = [c.value for c in load_workbook(tmp_path / "all" / "summary_2026-03.xlsx").worksheets[0][2]]
    assert "Calm_2026-03_client.docx + PowerPoint".lower() in [str(v).lower() for v in row]
    batch._remove_old(tmp_path / "all", next((tmp_path / "all").glob("*.pptx")).name.split("_2026-03")[0], "2026-03")
    assert not list((tmp_path / "all").glob("*.pptx"))


def test_batch_names_the_problem(tmp_path):
    e = slides.SlidesError("x")
    assert batch._kind(e) == "PowerPoint problem" and batch.ADVICE["PowerPoint problem"]
    assert "PowerPoint" in page.PAGE_ADVICE["PowerPoint problem"]


def test_page_tick_box_and_downloads(tmp_path):
    first = page.screen1("t", store=tmp_path).decode()
    assert "<input type=checkbox name=pptx value=1>Also make PowerPoint copies" in first  # off by default
    assert "name=pptx value=1 checked" in page.screen1("t", keep={"pptx": True}, store=tmp_path).decode()
    run = tmp_path / "20261101-120000"
    run.mkdir()
    row = dict(client="Calm", status=batch.READY, problem="", advice="", details="", warnings=[],
               client_copy="calm_client.docx + PDF + PowerPoint", internal_copy="calm_internal.docx + PowerPoint")
    html = page.screen3(run, {"rows": [row], "commentary": "rules", "month": "2026-10", "tool": "common", "log": [],
                              "sheet": "s.xlsx"}).decode()
    for name in ("calm_client.docx", "calm_client.pdf", "calm_client.pptx", "calm_internal.pptx"):
        assert f'/download/{run.name}/{name}"' in html
    assert "Client copy (PowerPoint)" in html and "Internal copy (Word)" in html
    assert "calm_internal.pdf" not in html and page.TYPES[".pptx"].endswith("presentationml.presentation")
