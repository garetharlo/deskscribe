"""Build the DeskScribe sales/pilot demo pack from made-up demo data.

    python tools/make_demo_pack.py [--out out/demo_pack] [--demo data/demo]

Produces in the output folder:
  - Three finished sample reports (PDF + DOCX) for October 2026 via servicebrief.batch.run:
      1. Brisenwerk Industrie AG — English, client copy, branded, with service manager's notes
      2. Lindenquell Versand GmbH — German, client copy
      3. Veltora Metallbau AG — English, internal copy
  - Summary sheet from variant 1 ('Summary sheet - October 2026.xlsx')
  - Before/after visuals: 'before.png', 'after.png', and 'before-after.png'

Made-up demo data only. Stops immediately if required inputs are missing, LibreOffice is not found,
--out is inside data/, or any chosen client is not Ready / 'Ready - see remarks'.
"""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import csv
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw, ImageFont

from servicebrief import batch, pdf  # noqa: E402
from tools import export_styles, make_demo_data  # noqa: E402

MONTH = "2026-10"
MONTH_LABEL = "October 2026"

BRISENWERK = "Brisenwerk Industrie AG"
LINDENQUELL = "Lindenquell Versand GmbH"
VELTORA = "Veltora Metallbau AG"

SLA_FILES = ("sla_brisenwerk.toml", "sla_lindenquell.toml", "sla_veltora.toml")
BRISENWERK_NOTES = f"notes_brisenwerk_{MONTH}.txt"

OK_STATUSES = (batch.READY, batch.WARN)

# Normalized column names (lowercase, underscores/hyphens collapsed to spaces) that hold person names or emails.
_PERSON_COL_EXACT = {
    "caller",
    "caller id",
    "caller name",
    "assigned to",
    "assignee",
    "agent",
    "operator",
    "owner",
    "technician",
    "opened by",
    "created by",
    "closed by",
    "resolved by",
    "updated by",
    "requested by",
    "requested for",
    "submitted by",
    "reported by",
    "reporter",
    "requester",
    "requester name",
    "requester email",
    "user",
    "user name",
    "username",
    "employee",
    "staff",
    "person",
    "contact",
    "contact name",
    "contact email",
    "email",
}

_PERSON_COL_RE = re.compile(
    r"(?:^|\s)(?:caller|assigned\s+to|assignee|opened\s+by|created\s+by|"
    r"closed\s+by|resolved\s+by|updated\s+by|requested\s+(?:by|for)|"
    r"submitted\s+by|reported\s+by|reporter|requester|person|employee|staff|"
    r"email|e\s+mail)(?:$|\s)",
    re.IGNORECASE,
)


def is_person_column(column_name: str) -> bool:
    """Return True if `column_name` looks like a column holding person names or personal email addresses."""
    normalized = " ".join(re.split(r"[\s_\-]+", column_name.strip().lower())).strip()
    if not normalized:
        return False
    if normalized in _PERSON_COL_EXACT:
        return True
    return bool(_PERSON_COL_RE.search(normalized))


# Columns that show what an export looks like at a glance (ServiceNow field names); others fill up after them.
PREFERRED_COLUMNS = ("number", "opened_at", "priority", "state", "category", "assignment_group", "made_sla",
                     "short_description")


def select_table_columns(fieldnames: Sequence[str], max_cols: int = 8) -> list[str]:
    """Return up to `max_cols` column names, leaving out any column that holds person names. The preferred columns
    come first (in their order), then the rest of the file's columns."""
    if max_cols < 1:
        raise ValueError(f"max_cols must be at least 1 (got {max_cols})")
    allowed = [col for col in fieldnames if not is_person_column(col)]
    first = [c for c in PREFERRED_COLUMNS if c in allowed]
    return (first + [c for c in allowed if c not in first])[:max_cols]


def select_client_row(rows: Sequence[batch.Row], client: str) -> batch.Row:
    """Return the batch Row for `client` if its status is Ready or 'Ready - see remarks'; else raise RuntimeError."""
    matches = [r for r in rows if r.client == client]
    if not matches:
        raise RuntimeError(f"{client}: missing from batch summary rows")
    row = matches[0]
    if row.status not in OK_STATUSES:
        parts = [f"{row.client}: status is {row.status!r}"]
        if row.problem:
            parts.append(f"problem: {row.problem}")
        if row.details:
            parts.append(f"details: {row.details}")
        raise RuntimeError("; ".join(parts))
    return row


def select_report_files(
    rows: Sequence[batch.Row],
    work_dir: Path,
    client: str,
    copy: str,
) -> tuple[Path, Path]:
    """Verify `client` succeeded and return (docx_path, pdf_path) for `copy` ('client' or 'internal')."""
    if copy not in ("client", "internal"):
        raise ValueError(f"copy must be 'client' or 'internal' (got {copy!r})")
    row = select_client_row(rows, client)
    raw = row.client_copy if copy == "client" else row.internal_copy
    if not raw:
        raise RuntimeError(f"{client}: no {copy} copy recorded in batch row")
    docx_name = raw.removesuffix(" + PDF").strip()
    docx_path = Path(work_dir) / docx_name
    pdf_path = docx_path.with_suffix(".pdf")
    if not docx_path.is_file():
        raise RuntimeError(f"{client}: expected Word file not found: {docx_path}")
    if not pdf_path.is_file():
        raise RuntimeError(f"{client}: expected PDF file not found: {pdf_path}")
    return docx_path, pdf_path


def _truncate(text: str, limit: int = 24) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1] + "…"


def render_before_image(
    csv_path: Path,
    out_path: Path,
    max_rows: int = 12,
    max_cols: int = 8,
    title: str | None = "Before: the ticket export",
) -> tuple[Path, list[str]]:
    """Render the first `max_rows` rows and `max_cols` non-person columns of `csv_path` as a spreadsheet PNG."""
    csv_path = Path(csv_path)
    out_path = Path(out_path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    with open(csv_path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames or []
        if not fieldnames:
            raise ValueError(f"{csv_path} has no header row")
        columns = select_table_columns(fieldnames, max_cols=max_cols)
        if not columns:
            raise ValueError(f"{csv_path} has no non-person columns to render")
        rows: list[dict[str, str]] = []
        for row in reader:
            rows.append(row)
            if len(rows) >= max_rows:
                break

    if not rows:
        raise ValueError(f"{csv_path} has no data rows to render")

    cell_text = [[_truncate(row.get(col) or "") for col in columns] for row in rows]
    char_widths = [
        max(len(col), max(len(r[i]) for r in cell_text), 6) + 2
        for i, col in enumerate(columns)
    ]
    total_chars = sum(char_widths)
    col_widths = [w / total_chars for w in char_widths]

    fig_w = max(6.5, min(11.5, total_chars * 0.085 + 0.8))
    fig_h = max(2.6, (len(cell_text) + 1) * 0.34 + 0.9)

    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=150)
    try:
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
        ax.axis("off")
        if title:
            ax.set_title(title, loc="left", fontsize=11, fontweight="bold", color="#222222", pad=10,
                         family="DejaVu Sans")
        table = ax.table(
            cellText=cell_text,
            colLabels=columns,
            colWidths=col_widths,
            cellLoc="left",
            colLoc="left",
            loc="center",
        )
        table.auto_set_font_size(False)
        table.set_fontsize(8)
        table.scale(1.0, 1.35)
        for (r, _c), cell in table.get_celld().items():
            cell.set_edgecolor("#CCCCCC")
            cell.set_linewidth(0.6)
            cell.PAD = 0.04
            if r == 0:
                cell.set_facecolor("#EAECEF")
                cell.set_text_props(family="DejaVu Sans Mono", fontsize=8, weight="bold", color="#111111")
            else:
                cell.set_facecolor("#FFFFFF" if r % 2 == 1 else "#F8F9FA")
                cell.set_text_props(family="DejaVu Sans Mono", fontsize=8, color="#222222")

        out_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_path, dpi=150, facecolor="white", bbox_inches="tight", pad_inches=0.25)
    finally:
        plt.close(fig)

    return out_path, columns


def render_pdf_page(pdf_path: Path, out_path: Path, target_height: int = 1400) -> Path:
    """Render page 1 of `pdf_path` to a PNG at about `target_height` pixels high using pypdfium2."""
    import pypdfium2 as pdfium

    pdf_path = Path(pdf_path)
    out_path = Path(out_path)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        if len(doc) < 1:
            raise ValueError(f"PDF has no pages: {pdf_path}")
        page = doc[0]
        try:
            _, height_pt = page.get_size()
            scale = target_height / height_pt if height_pt > 0 else 2.0
            bitmap = page.render(scale=scale)
            try:
                image = bitmap.to_pil()
                out_path.parent.mkdir(parents=True, exist_ok=True)
                image.save(out_path, format="PNG")
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        doc.close()

    return out_path


def _load_title_font(size: int = 28) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_side_by_side(
    before_path: Path,
    after_path: Path,
    out_path: Path,
    left_title: str = "Before",
    right_title: str = "After",
) -> Path:
    """Place `before_path` and `after_path` side by side on a white background with titles."""
    before_path = Path(before_path)
    after_path = Path(after_path)
    out_path = Path(out_path)

    with Image.open(before_path) as im_left, Image.open(after_path) as im_right:
        left = im_left.convert("RGB")
        right = im_right.convert("RGB")

    # Keep the left panel balanced relative to the right panel without distorting aspect ratio.
    max_left_w = int(right.width * 1.35)
    if left.width > max_left_w > 0:
        scale = max_left_w / left.width
        left = left.resize(
            (max(1, int(round(left.width * scale))), max(1, int(round(left.height * scale)))),
            Image.Resampling.LANCZOS,
        )

    pad = 36
    gap = 40
    title_h = 56
    panel_h = max(left.height, right.height)
    canvas_w = pad + left.width + gap + right.width + pad
    canvas_h = pad + title_h + panel_h + pad

    canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    font = _load_title_font(28)

    left_x = pad
    right_x = pad + left.width + gap
    panel_y = pad + title_h

    for title, x, w in ((left_title, left_x, left.width), (right_title, right_x, right.width)):
        bbox = draw.textbbox((0, 0), title, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        tx = x + max(0, (w - tw) // 2)
        ty = pad + max(0, (title_h - th) // 2 - 4)
        draw.text((tx, ty), title, fill=(34, 34, 34), font=font)

    canvas.paste(left, (left_x, panel_y))
    canvas.paste(right, (right_x, panel_y))
    draw.rectangle(
        [left_x, panel_y, left_x + left.width - 1, panel_y + left.height - 1],
        outline=(204, 204, 204),
        width=1,
    )
    draw.rectangle(
        [right_x, panel_y, right_x + right.width - 1, panel_y + right.height - 1],
        outline=(204, 204, 204),
        width=1,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG")
    return out_path


def check_inputs(demo_dir: Path, out_dir: Path, data_root: Path | None = None) -> None:
    """Run up-front checks before any work starts."""
    demo_dir = Path(demo_dir)
    out_dir = Path(out_dir)
    data_dir = Path(data_root) if data_root is not None else ROOT / "data"

    out_resolved = out_dir.resolve()
    data_resolved = data_dir.resolve()
    if out_resolved == data_resolved or data_resolved in out_resolved.parents:
        raise ValueError(f"--out ({out_dir}) must not be inside {data_dir}")

    tickets_csv = demo_dir / "tickets.csv"
    if not tickets_csv.is_file():
        raise FileNotFoundError(f"required demo file is missing: {tickets_csv}")

    required = [
        demo_dir / "hours.csv",
        demo_dir / "staff_names.txt",
        demo_dir / BRISENWERK_NOTES,
        demo_dir / "branding" / "brisenwerk.toml",
        *[demo_dir / name for name in SLA_FILES],
    ]
    missing = [str(p) for p in required if not p.is_file()]
    if missing:
        raise FileNotFoundError("required demo file(s) missing: " + ", ".join(missing))

    pdf.find_soffice()


def _stage_inputs(demo_dir: Path, work_root: Path) -> tuple[Path, Path]:
    """Copy only the clean SLA and notes files into work subfolders so batch.run sees no extra files."""
    sla_dir = work_root / "_inputs" / "sla"
    notes_dir = work_root / "_inputs" / "notes"
    sla_dir.mkdir(parents=True, exist_ok=True)
    notes_dir.mkdir(parents=True, exist_ok=True)
    for name in SLA_FILES:
        shutil.copyfile(demo_dir / name, sla_dir / name)
    shutil.copyfile(demo_dir / BRISENWERK_NOTES, notes_dir / BRISENWERK_NOTES)
    return sla_dir, notes_dir


def _brisenwerk_month_rows(tickets_csv: Path, month: str, limit: int = 20) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    with open(tickets_csv, "r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("client") == BRISENWERK and (row.get("opened_at") or "").startswith(f"{month}-"):
                rows.append(row)
                if len(rows) >= limit:
                    break
    if not rows:
        raise ValueError(f"no {BRISENWERK} rows found for {month} in {tickets_csv}")
    return rows


def build_demo_pack(demo_dir: Path, out_dir: Path, data_root: Path | None = None) -> list[Path]:
    """Build the complete demo pack in `out_dir` and return the list of written pack files."""
    demo_dir = Path(demo_dir)
    out_dir = Path(out_dir)
    check_inputs(demo_dir, out_dir, data_root=data_root)

    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = out_dir / "_work"
    sla_dir, notes_dir = _stage_inputs(demo_dir, work_root)

    tickets = demo_dir / "tickets.csv"
    hours = demo_dir / "hours.csv"
    names = demo_dir / "staff_names.txt"
    branding_dir = demo_dir / "branding"

    written: list[Path] = []

    def _copy_out(src: Path, dest_name: str) -> Path:
        dest = out_dir / dest_name
        shutil.copyfile(src, dest)
        written.append(dest)
        return dest

    # Variant (a): Brisenwerk Industrie AG, English, client copy, branded, with notes.
    # Run across all demo clients so the summary sheet reflects a full multi-client run.
    work_a = work_root / "a_brisenwerk_en_branded"
    rows_a, sheet_a = batch.run(
        tickets,
        MONTH,
        names,
        work_a,
        hours=hours,
        sla_dir=sla_dir,
        notes_dir=notes_dir,
        branding_dir=branding_dir,
        commentary="rules",
        language="en",
        pdf=True,
        log=lambda _: None,
    )
    a_docx, a_pdf = select_report_files(rows_a, work_a, BRISENWERK, "client")
    brisenwerk_pdf_out = _copy_out(a_pdf, f"1 - Brisenwerk {MONTH_LABEL} - client copy (English, branded).pdf")
    _copy_out(a_docx, f"1 - Brisenwerk {MONTH_LABEL} - client copy (English, branded).docx")

    # Variant (b): Lindenquell Versand GmbH, German, client copy.
    work_b = work_root / "b_lindenquell_de"
    rows_b, _ = batch.run(
        tickets,
        MONTH,
        names,
        work_b,
        hours=hours,
        sla_dir=sla_dir,
        clients=[LINDENQUELL],
        commentary="rules",
        language="de",
        pdf=True,
        log=lambda _: None,
    )
    b_docx, b_pdf = select_report_files(rows_b, work_b, LINDENQUELL, "client")
    _copy_out(b_pdf, f"2 - Lindenquell {MONTH_LABEL} - client copy (German).pdf")
    _copy_out(b_docx, f"2 - Lindenquell {MONTH_LABEL} - client copy (German).docx")

    # Variant (c): Veltora Metallbau AG, English, internal copy.
    work_c = work_root / "c_veltora_en_internal"
    rows_c, _ = batch.run(
        tickets,
        MONTH,
        names,
        work_c,
        hours=hours,
        sla_dir=sla_dir,
        clients=[VELTORA],
        commentary="rules",
        language="en",
        pdf=True,
        log=lambda _: None,
    )
    c_docx, c_pdf = select_report_files(rows_c, work_c, VELTORA, "internal")
    _copy_out(c_pdf, f"3 - Veltora {MONTH_LABEL} - internal copy (English).pdf")
    _copy_out(c_docx, f"3 - Veltora {MONTH_LABEL} - internal copy (English).docx")

    # Summary sheet from variant (a).
    _copy_out(sheet_a, f"Summary sheet - {MONTH_LABEL}.xlsx")

    # Before/after pictures.
    sn_rows = _brisenwerk_month_rows(tickets, MONTH, limit=20)
    staff = {BRISENWERK: make_demo_data.STAFF_NAMES_BY_CLIENT[BRISENWERK]}
    sn_csv = export_styles.write_servicenow_export(sn_rows, work_root / "servicenow", 5, staff)

    before_png, _ = render_before_image(sn_csv, out_dir / "before.png", max_rows=12, max_cols=8, title=None)
    written.append(before_png)

    after_png = render_pdf_page(brisenwerk_pdf_out, out_dir / "after.png", target_height=1400)
    written.append(after_png)

    both_png = make_side_by_side(before_png, after_png, out_dir / "before-after.png")
    written.append(both_png)

    return written


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the DeskScribe sales/pilot demo pack from made-up demo data.",
    )
    parser.add_argument("--out", default="out/demo_pack", help="output folder (default: out/demo_pack)")
    parser.add_argument("--demo", default="data/demo", help="demo data folder (default: data/demo)")
    args = parser.parse_args(argv)

    try:
        written = build_demo_pack(Path(args.demo), Path(args.out))
    except (FileNotFoundError, ValueError, RuntimeError, OSError, pdf.PdfError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1

    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
