"""A PowerPoint copy of each finished report.

The deck is made from the finished Word file and from nothing else: this module never sees the tickets, hours,
notes or settings. So the client deck can hold only what the client Word copy holds, and the two cannot drift.
Every paragraph, table, picture and the footer go onto slides, in the Word file's order, in its fonts and colours.
A section starts a new slide; what does not fit goes on to the next slide (a table repeats its header row). Text is
never made smaller to make it fit, and nothing is left out.

Before a deck gets its real name it is read back and checked:
- every word of the Word file (body, tables, footer) is on a slide;
- every piece of text on a slide is a piece of the Word file's text (plus "(continued)" on a carried-over title);
- its pictures are exactly the Word file's pictures, and it has no speaker notes;
- the leak check passes on every part of the file (slides, alt text, names, file properties).
Any failure raises SlidesError and no deck is left behind.

Where things go is worked out from text measured in DejaVu Sans (it comes with matplotlib), which is wider than
the report's own fonts, so a slide has room to spare rather than too little.
"""
from __future__ import annotations

import hashlib
import io
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import matplotlib
from docx import Document
from docx.oxml.ns import qn as wqn
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from servicebrief import leakcheck
from servicebrief.wording import tr

# Inches. The slide is 16:9.
SLIDE_W, SLIDE_H = 13.333, 7.5
LEFT = 0.6
WIDTH = SLIDE_W - 2 * LEFT
TITLE_TOP = 0.3
BOTTOM = 6.8  # nothing but the footer goes below this
FOOTER_TOP = 6.95
GAP = 0.14
# Points. Fixed: text is never shrunk to fit.
COVER_PT, COVER_SUB_PT, TITLE_PT, SUB_PT, BODY_PT, CAPTION_PT, TABLE_PT, FOOTER_PT = 40, 24, 28, 20, 16, 13, 12, 10
LINE = 1.22  # line height, as a share of the font size
CELL_X, CELL_Y = 0.07, 0.04  # table cell margins
INDENT = 0.28  # a bullet's hanging indent
PICTURE_W, PICTURE_MIN_H = 11.0, 3.6  # a chart is never drawn lower than this
LOGO_SCALE = 1.4
NO_STYLE_TABLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # PowerPoint's "No Style, No Grid"
_SENTENCE_END = (".", "!", "?")


class SlidesError(Exception):
    """The PowerPoint file could not be made or failed a check. No deck was left behind."""


# ----------------------------------------------------------------------------------------------------------------
# Reading the Word file

@dataclass
class Word:
    """One word of a paragraph; glue: no space before it."""
    text: str
    bold: bool = False
    italic: bool = False
    glue: bool = False


@dataclass
class Para:
    words: list[Word]
    kind: str = "body"  # body, bullet, sub (Heading 2), caption


@dataclass
class Picture:
    blob: bytes
    width: float  # inches in the Word file
    height: float


@dataclass
class TableBlock:
    caption: Para | None
    rows: list[list[str]]  # the first row is the header
    header_fill: str | None = None  # set by the client's branding
    header_ink: str | None = None


@dataclass
class FigureBlock:
    picture: Picture
    caption: Para | None


@dataclass
class Section:
    title: str
    blocks: list = field(default_factory=list)


@dataclass
class Report:
    cover: list  # (kind, Para | list[Picture])
    sections: list[Section]
    footer: str
    heading_font: str
    body_font: str
    colours: dict[str, str]
    title: str  # document property


def _words(runs) -> list[Word]:
    """Words of [(text, bold, italic)], keeping where two runs touch without a space."""
    out: list[Word] = []
    space = True
    for text, bold, italic in runs:
        for piece in re.split(r"(\s+)", text):
            if not piece:
                continue
            if piece.isspace():
                space = True
                continue
            out.append(Word(piece, bold, italic, glue=not space and bool(out)))
            space = False
    return out


def _para(p: Paragraph, kind: str) -> Para:
    return Para(_words((r.text, bool(r.bold), bool(r.italic)) for r in p.runs), kind)


def _pictures(doc, element) -> list[Picture]:
    out = []
    for drawing in element.iter(wqn("w:drawing")):
        extent = next(drawing.iter(wqn("wp:extent")))
        blip = next(drawing.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}blip"))
        part = doc.part.related_parts[blip.get(wqn("r:embed"))]
        out.append(Picture(part.blob, int(extent.get("cx")) / 914400, int(extent.get("cy")) / 914400))
    return out


def _theme_fonts(doc) -> tuple[str, str]:
    """(heading font, body font) of the Word file's theme."""
    for rel in doc.part.rels.values():
        if rel.reltype.endswith("/theme"):
            xml = rel.target_part.blob.decode("utf-8", "replace")
            found = [re.search(rf'<a:{kind}>\s*<a:latin typeface="([^"]+)"', xml) for kind in ("majorFont",
                                                                                                "minorFont")]
            if all(found):
                return found[0].group(1), found[1].group(1)
    return "Calibri", "Cambria"


def _colour(doc, style: str) -> str:
    rgb = doc.styles[style].font.color.rgb
    return "000000" if rgb is None else str(rgb)


def _table(t: Table, caption: Para | None) -> TableBlock:
    block = TableBlock(caption, [[c.text for c in row.cells] for row in t.rows])
    first = t.rows[0].cells[0]
    shd = first._tc.find(f"{wqn('w:tcPr')}/{wqn('w:shd')}")
    if shd is not None:
        block.header_fill = shd.get(wqn("w:fill"))
        run = first.paragraphs[0].runs[:1]
        block.header_ink = str(run[0].font.color.rgb) if run and run[0].font.color.rgb is not None else None
    return block


def read_docx(path) -> Report:
    """The Word file as cover and sections, in its own order. Anything this does not know stops the run: nothing
    is skipped quietly."""
    doc = Document(str(path))
    cover: list = []
    sections: list[Section] = []
    caption: Para | None = None  # a table's caption, waiting for its table
    for element in doc.element.body:
        if element.tag == wqn("w:sectPr"):
            continue
        if element.tag == wqn("w:tbl"):
            if not sections:
                raise SlidesError("the Word file has a table before its first heading")
            sections[-1].blocks.append(_table(Table(element, doc._body), caption))
            caption = None
            continue
        if element.tag != wqn("w:p"):
            raise SlidesError(f"the Word file holds something the PowerPoint copy cannot show ({element.tag})")
        p = Paragraph(element, doc._body)
        style = p.style.name
        pictures = _pictures(doc, element)
        text = p.text.strip()
        if caption is not None:  # no table followed it
            sections[-1].blocks.append(caption)
            caption = None
        if style == "Heading 1":
            sections.append(Section(" ".join(text.split())))
        elif not sections:
            if pictures:
                cover.append(("logos", pictures))
            if text:
                kind = "title" if style == "Title" else "head" if style == "Heading 2" else "body"
                cover.append((kind, _para(p, kind)))
        elif pictures:
            if text:
                raise SlidesError("the Word file has text and a picture in one paragraph")
            sections[-1].blocks += [FigureBlock(pic, None) for pic in pictures]
        elif not text:
            continue
        elif style == "Caption":
            blocks = sections[-1].blocks
            # a figure's caption stands under its picture, a table's above its table
            if blocks and isinstance(blocks[-1], FigureBlock) and blocks[-1].caption is None:
                blocks[-1].caption = _para(p, "caption")
            else:
                caption = _para(p, "caption")
        else:
            kind = "sub" if style == "Heading 2" else "bullet" if style.startswith("List Bullet") else "body"
            sections[-1].blocks.append(_para(p, kind))
    if caption is not None:
        sections[-1].blocks.append(caption)
    footer = " ".join(" ".join(p.text.split()) for p in doc.sections[0].footer.paragraphs if p.text.strip())
    heading_font, body_font = _theme_fonts(doc)
    colours = {s: _colour(doc, s) for s in ("Title", "Heading 1", "Heading 2", "Caption")}
    return Report(cover, sections, footer, heading_font, body_font, colours, doc.core_properties.title or "")


# ----------------------------------------------------------------------------------------------------------------
# Measuring (inches)

@lru_cache(maxsize=None)
def _font(pt: int, bold: bool):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(str(Path(matplotlib.get_data_path()) / "fonts" / "ttf" / name), pt)


def _width(text: str, pt: int, bold: bool = False) -> float:
    wide = sum(1 for ch in text if unicodedata.east_asian_width(ch) in "WF")  # DejaVu lacks these: one em each
    rest = "".join(ch for ch in text if unicodedata.east_asian_width(ch) not in "WF")
    return (_font(pt, bold).getlength(rest) + wide * pt) / 72


def _line_height(pt: int) -> float:
    return pt * LINE / 72


def _fit_words(words: list[Word], width: float, pt: int, bold: bool) -> list[Word]:
    """A word wider than the line is cut into glued pieces, so that it can be measured and carried over."""
    out: list[Word] = []
    for w in words:
        b = bold or w.bold
        if _width(w.text, pt, b) <= width:
            out.append(w)
            continue
        piece, glue = "", w.glue
        for ch in w.text:
            if piece and _width(piece + ch, pt, b) > width:
                out.append(Word(piece, w.bold, w.italic, glue))
                piece, glue = "", True
            piece += ch
        out.append(Word(piece, w.bold, w.italic, glue))
    return out


def _lines(words: list[Word], width: float, pt: int, bold: bool = False) -> list[int]:
    """The index of the first word of each line."""
    starts, used = [0], 0.0
    space = _width(" ", pt, bold)
    for i, w in enumerate(words):
        size = _width(w.text, pt, bold or w.bold)
        add = size if w.glue or used == 0 else space + size
        if used and used + add > width:
            starts.append(i)
            used = size
        else:
            used += add
    return starts


def _text_height(text: str, width: float, pt: int, bold: bool = False) -> float:
    words = _fit_words(_words([(text, bold, False)]), width, pt, bold)
    return len(_lines(words, width, pt, bold)) * _line_height(pt)


def _joined(words: list[Word]) -> str:
    return "".join(("" if w.glue or not i else " ") + w.text for i, w in enumerate(words))


# ----------------------------------------------------------------------------------------------------------------
# Drawing

def _rgb(value: str) -> RGBColor:
    return RGBColor.from_string(value)


class _Deck:
    def __init__(self, report: Report, lang: str) -> None:
        self.r = report
        self.lang = lang
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Emu(int(SLIDE_W * 914400)), Emu(int(SLIDE_H * 914400))
        layouts = self.prs.slide_layouts
        self.layout = layouts.get_by_name("Title Only")
        for layout in [x for x in layouts if x.name != "Title Only"]:
            layouts.remove(layout)
        self.slide = None
        self.top = self.y = 0.0
        self.box = None  # the text box that paragraphs are being added to
        self.pictures = 0

    # -- slides
    def new_slide(self, title: str, pt: int = TITLE_PT, colour: str = "Heading 1", top: float = TITLE_TOP) -> None:
        self.slide = self.prs.slides.add_slide(self.layout)
        shape = self.slide.shapes.title
        height = _text_height(title, WIDTH, pt, True) + 0.05
        self._place(shape, LEFT, top, WIDTH, height)
        self._frame(shape.text_frame)
        self._write(shape.text_frame.paragraphs[0], _words([(title, True, False)]), pt, self.r.colours[colour],
                    self.r.heading_font)
        shape.text_frame.paragraphs[0].alignment = PP_ALIGN.LEFT
        self.top = self.y = top + height + GAP
        self.box = None
        if self.r.footer:
            height = _text_height(self.r.footer, WIDTH, FOOTER_PT) + 0.02
            box = self.slide.shapes.add_textbox(Emu(0), Emu(0), Emu(1), Emu(1))
            self._place(box, LEFT, min(FOOTER_TOP, SLIDE_H - height - 0.05), WIDTH, height)
            self._frame(box.text_frame)
            self._write(box.text_frame.paragraphs[0], _words([(self.r.footer, False, False)]), FOOTER_PT, "595959",
                        self.r.body_font)

    @staticmethod
    def _place(shape, left: float, top: float, width: float, height: float) -> None:
        shape.left, shape.top = Emu(int(left * 914400)), Emu(int(top * 914400))
        shape.width, shape.height = Emu(int(width * 914400)), Emu(int(height * 914400))

    @staticmethod
    def _frame(tf) -> None:
        tf.word_wrap = True
        tf.auto_size = MSO_AUTO_SIZE.NONE
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.TOP

    @staticmethod
    def _write(paragraph, words: list[Word], pt: int, colour: str, font: str, bold: bool = False) -> None:
        runs: list[list] = []  # [text, bold, italic]
        for i, w in enumerate(words):
            piece = ("" if w.glue or not i else " ") + w.text
            style = (bold or w.bold, w.italic)
            if runs and (runs[-1][1], runs[-1][2]) == style:
                runs[-1][0] += piece
            else:
                runs.append([piece, *style])
        for text, b, i in runs:
            run = paragraph.add_run()
            run.text = text
            f = run.font
            f.size, f.bold, f.italic, f.name = Pt(pt), b, i, font
            f.color.rgb = _rgb(colour)

    def room(self) -> float:
        return BOTTOM - self.y

    def fresh(self) -> bool:
        return self.y <= self.top + 1e-6

    def carry_on(self, title: str) -> None:
        self.new_slide(tr("{title} (continued)", self.lang).format(title=title))

    # -- paragraphs
    def _style(self, kind: str) -> tuple[int, str, str, bool]:
        c = self.r.colours
        return {"body": (BODY_PT, "000000", self.r.body_font, False),
                "bullet": (BODY_PT, "000000", self.r.body_font, False),
                "sub": (SUB_PT, c["Heading 2"], self.r.heading_font, True),
                "head": (COVER_SUB_PT, c["Heading 2"], self.r.heading_font, True),
                "caption": (CAPTION_PT, c["Caption"], self.r.body_font, True)}[kind]

    def para_height(self, p: Para) -> float:
        pt, _, _, bold = self._style(p.kind)
        width = WIDTH - (INDENT if p.kind == "bullet" else 0)
        return len(_lines(_fit_words(p.words, width, pt, bold), width, pt, bold)) * _line_height(pt)

    def _put_lines(self, words: list[Word], kind: str, lines: int, bullet: bool) -> None:
        """One paragraph (or the part of it that is on this slide) at the cursor, in the current text box."""
        pt, colour, font, bold = self._style(kind)
        height = lines * _line_height(pt)
        if self.box is None:
            self.box = self.slide.shapes.add_textbox(Emu(0), Emu(0), Emu(1), Emu(1))
            self._place(self.box, LEFT, self.y, WIDTH, height)
            self._frame(self.box.text_frame)
            p = self.box.text_frame.paragraphs[0]
        else:
            p = self.box.text_frame.add_paragraph()
            p.space_before = Pt(GAP * 72)
        if kind == "bullet":
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", str(int(INDENT * 914400)))
            pPr.set("indent", str(-int(INDENT * 914400)) if bullet else "0")
            if bullet:
                pPr.insert_element_before(pPr.makeelement(qn("a:buChar"), {"char": "•"}), "a:tabLst", "a:defRPr",
                                          "a:extLst")
        self._write(p, words, pt, colour, font, bold)
        self.y += height
        self.box.height = Emu(int(self.y * 914400) - self.box.top)
        self.y += GAP

    def paragraph(self, p: Para, title: str) -> None:
        """A paragraph at the cursor, carried over to further slides when it is longer than the room left."""
        pt, _, _, bold = self._style(p.kind)
        width = WIDTH - (INDENT if p.kind == "bullet" else 0)
        words = _fit_words(p.words, width, pt, bold)
        first = True
        while words:
            starts = _lines(words, width, pt, bold)
            fit = int((self.room() + 1e-6) / _line_height(pt))
            if len(starts) <= fit:
                self._put_lines(words, p.kind, len(starts), first)
                return
            if not self.fresh() and (len(starts) <= 6 or fit < 3):  # a short paragraph is not cut in two
                self.carry_on(title)
                continue
            fit = max(1, fit)
            end = starts[fit]
            for i in range(end, starts[max(1, fit // 2)], -1):  # rather break after a sentence
                if words[i - 1].text.endswith(_SENTENCE_END):
                    end = i
                    break
            whole = end
            while whole and words[whole].glue:  # never carry half a very long word over to the next slide
                whole -= 1
            if whole:
                end = whole
            elif not self.fresh():
                self.carry_on(title)
                continue
            head = words[:end]
            self._put_lines(head, p.kind, len(_lines(head, width, pt, bold)), first)
            words = words[end:]
            words[0] = Word(words[0].text, words[0].bold, words[0].italic)
            first = False
            self.carry_on(title)

    def _text_block(self, p: Para, top: float, left: float, width: float) -> float:
        """A paragraph in its own text box (a caption); returns its height."""
        pt, colour, font, bold = self._style(p.kind)
        words = _fit_words(p.words, width, pt, bold)
        height = len(_lines(words, width, pt, bold)) * _line_height(pt)
        box = self.slide.shapes.add_textbox(Emu(0), Emu(0), Emu(1), Emu(1))
        self._place(box, left, top, width, height)
        self._frame(box.text_frame)
        self._write(box.text_frame.paragraphs[0], words, pt, colour, font, bold)
        return height

    # -- pictures
    def picture(self, pic: Picture, left: float, top: float, width: float, height: float, alt: str,
                name: str) -> None:
        self.pictures += 1
        shape = self.slide.shapes.add_picture(io.BytesIO(pic.blob), Emu(int(left * 914400)), Emu(int(top * 914400)),
                                              Emu(int(width * 914400)), Emu(int(height * 914400)))
        shape.name = f"{name} {self.pictures}"
        shape._element.nvPicPr.cNvPr.set("descr", alt)

    def figure(self, block: FigureBlock, title: str) -> None:
        pic, cap = block.picture, block.caption
        ratio = pic.width / pic.height
        cap_h = self.para_height(cap) + 0.06 if cap else 0.0
        smallest = min(PICTURE_MIN_H, PICTURE_W / ratio)
        if self.room() < smallest + cap_h and not self.fresh():
            self.carry_on(title)
        height = min(PICTURE_W / ratio, self.room() - cap_h)
        width = height * ratio
        alt = _joined(cap.words) if cap else ""
        self.picture(pic, LEFT + (WIDTH - width) / 2, self.y, width, height, alt, "Chart")
        self.y += height + 0.06
        if cap:
            self.y += self._text_block(cap, self.y, LEFT + (WIDTH - width) / 2, width)
        self.y += GAP
        self.box = None

    # -- tables
    @staticmethod
    def _column_widths(rows: list[list[str]]) -> list[float]:
        pad = 2 * CELL_X + 0.02
        columns = list(zip(*rows))
        least = [min(3.0, max((_width(w, TABLE_PT, True) for cell in col for w in cell.split()), default=0.2)) + pad
                 for col in columns]
        most = [max(least[i], max(_width(" ".join(cell.split()), TABLE_PT, True) for cell in col) + pad)
                for i, col in enumerate(columns)]
        if sum(most) <= WIDTH:
            wanted = max(sum(most), min(WIDTH, 2.2 * len(columns)))  # a narrow table is not squeezed
            return [m * wanted / sum(most) for m in most]
        if sum(least) >= WIDTH:
            return [m * WIDTH / sum(least) for m in least]
        share = (WIDTH - sum(least)) / (sum(most) - sum(least))
        return [a + (b - a) * share for a, b in zip(least, most)]

    @staticmethod
    def _row_height(row: list[str], widths: list[float], header: bool) -> float:
        return max(_text_height(cell, w - 2 * CELL_X, TABLE_PT, header or i == 0)
                   for i, (cell, w) in enumerate(zip(row, widths))) + 2 * CELL_Y

    def _split_tall_rows(self, rows: list[list[str]], widths: list[float], limit: float) -> list[list[str]]:
        """A row taller than a whole slide becomes several rows."""
        most = max(1, int((limit - 2 * CELL_Y) / _line_height(TABLE_PT)))
        out = []
        for row in rows:
            if self._row_height(row, widths, False) <= limit:
                out.append(row)
                continue
            cells = []
            for i, (cell, width) in enumerate(zip(row, widths)):
                words = _fit_words(_words([(cell, i == 0, False)]), width - 2 * CELL_X, TABLE_PT, i == 0)
                starts = _lines(words, width - 2 * CELL_X, TABLE_PT, i == 0) + [len(words)]
                cells.append([_joined(words[starts[k]:starts[min(k + most, len(starts) - 1)]])
                              for k in range(0, len(starts) - 1, most)])
            for k in range(max(map(len, cells))):
                out.append([c[k] if k < len(c) else "" for c in cells])
        return out

    def table(self, block: TableBlock, title: str) -> None:
        widths = self._column_widths(block.rows)
        header, body = block.rows[0], block.rows[1:]
        head_h = self._row_height(header, widths, True)
        caption = block.caption
        cap_h = self.para_height(caption) + 0.08 if caption else 0.0
        continued = None
        if caption:
            text = tr("{title} (continued)", self.lang).format(title=_joined(caption.words))
            continued = Para(_words([(text, False, False)]), "caption")
            cap_h = max(cap_h, self.para_height(continued) + 0.08)
        full = BOTTOM - (TITLE_TOP + _line_height(TITLE_PT) * 2 + 0.05 + GAP)  # the room on a further slide
        body = self._split_tall_rows(body, widths, full - cap_h - head_h)
        heights = [self._row_height(r, widths, False) for r in body]
        total = cap_h + head_h + sum(heights)
        # a table that fits on a slide of its own is not cut in two; a longer one starts with at least 3 rows
        if not self.fresh() and total > self.room() and (
                total <= full or cap_h + head_h + sum(heights[:3]) > self.room()):
            self.carry_on(title)
        i = 0
        part = caption
        while True:
            used = cap_h + head_h
            n = 0
            while i + n < len(body) and used + heights[i + n] <= self.room() + 1e-6:
                used += heights[i + n]
                n += 1
            if i < len(body):
                n = max(1, n)
            if len(body) - i - n == 1 and n > 2:  # never one row alone on the next slide
                n -= 1
            if part:
                self._text_block(part, self.y, LEFT, WIDTH)
                self.y += cap_h
            self._grid(block, [header, *body[i:i + n]], widths, [head_h, *heights[i:i + n]])
            self.y += head_h + sum(heights[i:i + n]) + GAP
            self.box = None
            i += n
            if i >= len(body):
                return
            self.carry_on(title)
            part = continued

    def _grid(self, block: TableBlock, rows: list[list[str]], widths: list[float], heights: list[float]) -> None:
        branded = block.header_fill is not None
        line = "000000" if branded else self.r.colours["Caption"]
        frame = self.slide.shapes.add_table(len(rows), len(widths), Emu(0), Emu(0), Emu(1), Emu(1))
        self._place(frame, LEFT + (WIDTH - sum(widths)) / 2, self.y, sum(widths), sum(heights))
        table = frame.table
        table.first_row, table.horz_banding, table.first_col = True, False, False
        table._tbl.tblPr.find(qn("a:tableStyleId")).text = NO_STYLE_TABLE
        for i, w in enumerate(widths):
            table.columns[i].width = Emu(int(w * 914400))
        for r, row in enumerate(rows):
            # one line high: PowerPoint makes a row taller by itself when its text wraps
            table.rows[r].height = Emu(int((_line_height(TABLE_PT) + 2 * CELL_Y) * 914400))
            for c, value in enumerate(row):
                cell = table.cell(r, c)
                cell.margin_left = cell.margin_right = Emu(int(CELL_X * 914400))
                cell.margin_top = cell.margin_bottom = Emu(int(CELL_Y * 914400))
                _borders(cell, line)
                ink = "000000"
                if r == 0 and branded:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = _rgb(block.header_fill)
                    ink = block.header_ink or "000000"
                elif r % 2 == 1 and not branded:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = _rgb("D3DFEE")  # the Word table style's band
                else:
                    cell.fill.background()
                tf = cell.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.RIGHT if c > 0 else PP_ALIGN.LEFT
                self._write(p, _words([(value, False, False)]), TABLE_PT, ink, self.r.body_font,
                            bold=r == 0 or (c == 0 and not branded))

    # -- the whole deck
    def cover(self) -> None:
        title = next((_joined(p.words) for kind, p in self.r.cover if kind == "title"), "")
        logos = [pic for kind, pics in self.r.cover if kind == "logos" for pic in pics]
        logo_h = max((p.height * LOGO_SCALE for p in logos), default=0.0)
        self.new_slide(title, COVER_PT, "Title", top=0.6 + (logo_h + 0.35 if logos else 0.6))
        x = LEFT
        for pic in logos:
            self.picture(pic, x, 0.6, pic.width * LOGO_SCALE, pic.height * LOGO_SCALE, "Logo", "Logo")
            x += pic.width * LOGO_SCALE + 0.4
        self.y += GAP
        for kind, p in self.r.cover:
            if kind in ("head", "body"):
                self.paragraph(p, title)

    def section(self, section: Section) -> None:
        self.new_slide(section.title)
        blocks = section.blocks
        for i, b in enumerate(blocks):
            if isinstance(b, TableBlock):
                self.table(b, section.title)
            elif isinstance(b, FigureBlock):
                self.figure(b, section.title)
            else:
                if b.kind == "sub" and not self.fresh():  # a subheading is never left alone at the bottom
                    if self.room() < self.para_height(b) + GAP + self._start_height(blocks[i + 1:]):
                        self.carry_on(section.title)
                self.paragraph(b, section.title)

    def _start_height(self, rest: list) -> float:
        """The room the next block needs to begin."""
        if not rest:
            return 0.0
        b = rest[0]
        cap = self.para_height(b.caption) + 0.08 if getattr(b, "caption", None) else 0.0
        if isinstance(b, TableBlock):
            widths = self._column_widths(b.rows)
            rows = [self._row_height(r, widths, n == 0) for n, r in enumerate(b.rows)]
            return cap + (sum(rows) if sum(rows) <= 3.0 else sum(rows[:4]))
        if isinstance(b, FigureBlock):
            return cap + PICTURE_MIN_H
        if b.kind == "sub":
            return self.para_height(b) + GAP + self._start_height(rest[1:])
        return min(self.para_height(b), 3 * _line_height(BODY_PT))

    def save(self, path: Path, made: datetime) -> None:
        # The library's template carries its author's name, a thumbnail and printer settings: none of it stays.
        for part, kinds in ((self.prs.part.package, ("thumbnail", "extended-properties")),
                            (self.prs.part, ("printerSettings",))):
            rels = part._rels
            for rid in [rid for rid, rel in rels.items() if rel.reltype.rsplit("/", 1)[-1] in kinds]:
                rels.pop(rid)
        cp = self.prs.core_properties
        cp.author = cp.last_modified_by = "DeskScribe"
        cp.title = self.r.title
        cp.subject = cp.keywords = cp.comments = cp.category = ""
        cp.revision = 1
        cp.created = cp.modified = made
        self.prs.save(str(path))


def _borders(cell, colour: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for i, side in enumerate(("a:lnL", "a:lnR", "a:lnT", "a:lnB")):
        ln = tcPr.makeelement(qn(side), {"w": str(Pt(0.75))})
        fill = ln.makeelement(qn("a:solidFill"), {})
        fill.append(fill.makeelement(qn("a:srgbClr"), {"val": colour}))
        ln.append(fill)
        tcPr.insert(i, ln)  # the lines come first in a cell's properties


# ----------------------------------------------------------------------------------------------------------------
# Checks

def _norm(text: str) -> str:
    return " ".join(text.split())


def deck_texts(path) -> list[str]:
    """Every paragraph a reader sees on the slides: titles, text boxes and table cells."""
    out = []
    for slide in Presentation(str(path)).slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                out += [p.text for p in shape.text_frame.paragraphs]
            elif shape.has_table:
                out += [c.text for row in shape.table.rows for c in row.cells]
    return [_norm(t) for t in out if t.strip()]


def check_same(docx_path, pptx_path, lang: str = "en") -> None:
    """The deck says what the Word file says: nothing dropped, nothing added, the same pictures, no notes."""
    from servicebrief import pdf as pdf_mod  # its reading of the Word file, not the one the deck was built from

    word = [_norm(t) for t in pdf_mod.visible_texts(Path(docx_path))]
    slides = deck_texts(pptx_path)
    missing = Counter(w for t in word for w in t.split()) - Counter(w for t in slides for w in t.split())
    if missing:
        raise SlidesError(f"the PowerPoint copy lacks {sum(missing.values())} word(s) or number(s) of the Word file")
    suffix = tr("{title} (continued)", lang).format(title="")
    whole = "\n".join(word)
    added = [t for t in slides if t not in whole and t.removesuffix(suffix.rstrip()).rstrip() not in whole]
    if added:
        raise SlidesError(f"the PowerPoint copy has {len(added)} text(s) that are not in the Word file")

    prs = Presentation(str(pptx_path))
    if any(s.has_notes_slide for s in prs.slides):
        raise SlidesError("the PowerPoint copy has speaker notes")
    digest = lambda blob: hashlib.sha256(blob).hexdigest()  # noqa: E731
    doc = Document(str(docx_path))
    in_word = {digest(p.blob) for p in _pictures(doc, doc.element.body)}
    in_deck = {digest(shape.image.blob) for s in prs.slides for shape in s.shapes if shape.shape_type == 13}
    if in_word != in_deck:
        raise SlidesError("the PowerPoint copy does not hold the same pictures as the Word file")


# ----------------------------------------------------------------------------------------------------------------

def build_deck(docx_path, out_path, lang: str = "en") -> None:
    """Write the deck for one Word report. No checks: use to_pptx."""
    report = read_docx(docx_path)
    deck = _Deck(report, lang)
    deck.cover()
    for section in report.sections:
        deck.section(section)
    made = Document(str(docx_path)).core_properties.created or datetime(2000, 1, 1)
    deck.save(Path(out_path), made.replace(tzinfo=None))


def to_pptx(docx_path, names=(), allow=(), lang: str = "en") -> Path:
    """<name>.pptx next to <name>.docx; raises SlidesError (and leaves no deck) on any failure."""
    docx_path = Path(docx_path)
    final = docx_path.with_suffix(".pptx")
    try:
        final.unlink(missing_ok=True)
    except OSError:
        raise SlidesError(f"{final.name} cannot be replaced: close it if it is open in PowerPoint") from None
    checking = final.with_name(final.stem + ".checking.pptx")
    try:
        try:
            build_deck(docx_path, checking, lang)
            check_same(docx_path, checking, lang)
            hits = leakcheck.check_pptx(checking, set(names), list(allow))
        except SlidesError:
            raise
        except Exception as e:  # noqa: BLE001 - whatever went wrong, no deck is left and the reason is given
            raise SlidesError(f"the PowerPoint copy of {docx_path.name} could not be made: "
                              f"{type(e).__name__}: {e}") from e
        if hits:
            raise SlidesError(f"the PowerPoint copy of {docx_path.name} failed the leak check ({len(hits)} hit(s)):\n"
                              + "\n".join(hits[:20]))
        try:
            checking.replace(final)
        except OSError:
            raise SlidesError(f"{final.name} cannot be written: close it if it is open in PowerPoint") from None
    finally:
        checking.unlink(missing_ok=True)
    return final
