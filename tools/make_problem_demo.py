"""Build the Step 11 synthetic problem demo dataset from the base demo folder.

Uses Python standard library modules only. Made-up data only.

    python tools/make_problem_demo.py [--demo data/demo] [--out data/demo/problems] [--month 2026-10]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from pathlib import Path

VELTORA = "Veltora Metallbau AG"
LINDENQUELL = "Lindenquell Versand GmbH"
BRISENWERK = "Brisenwerk Industrie AG"
ALTMOOR = "Altmoor Kliniken AG"
KORVENSTAL = "Korvenstal Logistik GmbH"

ALTMOOR_COPY_LIMIT = 60
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
SLA_CLIENT_LINE_RE = re.compile(r'^(client\s*=\s*)"[^"]*"(\s*(?:#.*)?)$', re.MULTILINE)


def _previous_month(month: str) -> str:
    year = int(month[:4])
    mon = int(month[5:7])
    if mon == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{mon - 1:02d}"


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _write_text(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _first_staff_name(staff_text: str) -> str:
    for line in staff_text.splitlines():
        name = line.strip()
        if name and not name.startswith("#"):
            return name
    raise ValueError("staff_names.txt does not contain any staff names")


def _alt_ticket_id(original_id: str, used_ids: set[str]) -> str:
    match = re.search(r"(\d+)$", original_id)
    base = f"ALT{match.group(1)}" if match else f"ALT_{original_id}"
    candidate = base
    suffix = 2
    while candidate in used_ids:
        candidate = f"{base}_{suffix}"
        suffix += 1
    used_ids.add(candidate)
    return candidate


def _replace_sla_client(toml_text: str, new_client: str) -> str:
    matches = list(SLA_CLIENT_LINE_RE.finditer(toml_text))
    if len(matches) != 1:
        raise ValueError(
            f"expected exactly 1 'client = \"...\"' line in SLA settings, found {len(matches)}"
        )
    return SLA_CLIENT_LINE_RE.sub(
        lambda m: f'{m.group(1)}"{new_client}"{m.group(2)}',
        toml_text,
        count=1,
    )


def _add_action_point(notes_text: str, point_line: str) -> str:
    lines = notes_text.splitlines()
    actions_idx: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("##") and " ".join(stripped.lstrip("#").split()).lower() == "actions":
            actions_idx = idx
            break
    if actions_idx is None:
        raise ValueError("Brisenwerk notes file is missing a '## Actions' heading")

    end_idx = len(lines)
    for idx in range(actions_idx + 1, len(lines)):
        if lines[idx].strip().startswith("##"):
            end_idx = idx
            break

    insert_at = end_idx
    while insert_at > actions_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines.insert(insert_at, point_line)
    return "\n".join(lines) + "\n"


def _build_altmoor_notes(month: str) -> str:
    # Changed by Claude (Step 11): the many-clients run ignores notes for other months, so a wrong month is not a
    # problem there. The problem is now a badly written risk line (not a "- " point), which notes.py stops on.
    return (
        "# Made-up notes with a badly written line for the Step 11 problem demo.\n"
        f"Client: {ALTMOOR}\n"
        f"Month: {month}\n"
        "\n"
        "## Actions\n"
        "- Follow up on recurring mailbox quota requests with the client IT contact.\n"
        "Risks: the supplier may deliver the new laptops late.\n"
    )


def _build_veltora_notes(month: str) -> str:
    return (
        "# Made-up notes for the Step 11 problem demo.\n"
        f"Client: {VELTORA}\n"
        f"Month: {month}\n"
        "\n"
        "## Other\n"
        "- Monthly review meeting moved to the second Tuesday.\n"
    )


def _build_readme() -> str:
    return (
        "# DeskScribe Step 11 Problem Demo (Synthetic)\n"
        "\n"
        "**Made-up data only.** Every company name, staff name, ticket and note in this folder is fictional.\n"
        "This demo set tests multi-client runs where some clients are ready and others hit known problems (see `expected.json`).\n"
        "Generated from the base demo folder by `python tools/make_problem_demo.py`.\n"
    )


def _prepare_output_dir(demo_dir: Path, out_dir: Path) -> None:
    demo_resolved = demo_dir.resolve()
    out_resolved = out_dir.resolve()
    if out_resolved == demo_resolved or out_resolved in demo_resolved.parents:
        raise ValueError(f"refusing to write output to {out_dir}: it matches or contains the input folder {demo_dir}")

    if out_dir.exists() or out_dir.is_symlink():
        if out_dir.is_dir() and not out_dir.is_symlink() and (out_dir / "expected.json").is_file():
            shutil.rmtree(out_dir)
        else:
            raise FileExistsError(
                f"{out_dir} already exists and does not contain expected.json; refusing to delete it"
            )


def make(demo_dir: Path, out_dir: Path, month: str = "2026-10") -> dict:
    """Create the problem demo folder from `demo_dir` and return the expected-results dict."""
    demo_dir = Path(demo_dir)
    out_dir = Path(out_dir)

    if not MONTH_RE.fullmatch(month):
        raise ValueError(f"month must be YYYY-MM (got {month!r})")
    if not demo_dir.is_dir():
        raise FileNotFoundError(f"demo folder does not exist: {demo_dir}")

    tickets_in = demo_dir / "tickets.csv"
    hours_in = demo_dir / "hours.csv"
    staff_in = demo_dir / "staff_names.txt"
    sla_veltora_in = demo_dir / "sla_veltora.toml"
    sla_brisenwerk_in = demo_dir / "sla_brisenwerk.toml"
    notes_brisenwerk_in = demo_dir / f"notes_brisenwerk_{month}.txt"

    for required_file in (
        tickets_in,
        hours_in,
        staff_in,
        sla_veltora_in,
        sla_brisenwerk_in,
        notes_brisenwerk_in,
    ):
        if not required_file.is_file():
            raise FileNotFoundError(f"required input file is missing: {required_file}")

    with open(tickets_in, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        if not fieldnames:
            raise ValueError(f"{tickets_in} has no header row")
        for col in ("ticket_id", "client", "opened_at"):
            if col not in fieldnames:
                raise ValueError(f"{tickets_in} is missing required column '{col}'")
        original_rows = list(reader)

    used_ids: set[str] = {row["ticket_id"] for row in original_rows}
    month_prefix = f"{month}-"
    altmoor_rows: list[dict[str, str]] = []
    for row in original_rows:
        if row["client"] == VELTORA and row["opened_at"].startswith(month_prefix):
            copy_row = dict(row)
            copy_row["client"] = ALTMOOR
            copy_row["ticket_id"] = _alt_ticket_id(row["ticket_id"], used_ids)
            altmoor_rows.append(copy_row)
            if len(altmoor_rows) == ALTMOOR_COPY_LIMIT:
                break

    if not altmoor_rows:
        raise ValueError(f"no tickets for '{VELTORA}' with opened_at in {month} found in {tickets_in}")

    out_rows = original_rows + altmoor_rows

    hours_text = _read_text(hours_in)
    staff_text = _read_text(staff_in)
    first_staff = _first_staff_name(staff_text)

    sla_veltora_text = _read_text(sla_veltora_in)
    sla_brisenwerk_text = _read_text(sla_brisenwerk_in)
    sla_altmoor_text = _replace_sla_client(sla_veltora_text, ALTMOOR)
    sla_korvenstal_text = _replace_sla_client(sla_veltora_text, KORVENSTAL)

    notes_brisenwerk_text = _add_action_point(
        _read_text(notes_brisenwerk_in),
        f"- Follow-up call arranged with {first_staff}",
    )
    notes_altmoor_text = _build_altmoor_notes(month)
    notes_veltora_text = _build_veltora_notes(month)

    expected = {
        "month": month,
        "clients": {
            VELTORA: "ready",
            LINDENQUELL: "missing SLA settings",
            BRISENWERK: "leak hit",
            ALTMOOR: "notes problem",
            KORVENSTAL: "missing data",
        },
    }

    _prepare_output_dir(demo_dir, out_dir)

    sla_dir = out_dir / "sla"
    notes_dir = out_dir / "notes"
    sla_dir.mkdir(parents=True, exist_ok=True)
    notes_dir.mkdir(parents=True, exist_ok=True)

    with open(out_dir / "tickets.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(out_rows)

    _write_text(out_dir / "hours.csv", hours_text)
    _write_text(out_dir / "staff_names.txt", staff_text)

    _write_text(sla_dir / "sla_veltora.toml", sla_veltora_text)
    _write_text(sla_dir / "sla_brisenwerk.toml", sla_brisenwerk_text)
    _write_text(sla_dir / "sla_altmoor.toml", sla_altmoor_text)
    _write_text(sla_dir / "sla_korvenstal.toml", sla_korvenstal_text)

    _write_text(notes_dir / "notes_brisenwerk.txt", notes_brisenwerk_text)
    _write_text(notes_dir / "notes_altmoor.txt", notes_altmoor_text)
    _write_text(notes_dir / "notes_veltora.txt", notes_veltora_text)

    _write_text(out_dir / "expected.json", json.dumps(expected, indent=2, ensure_ascii=False) + "\n")
    _write_text(out_dir / "README.md", _build_readme())

    return expected


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        description="Build the Step 11 synthetic problem demo dataset from the base demo folder.",
    )
    parser.add_argument("--demo", default="data/demo", help="base demo folder (default: data/demo)")
    parser.add_argument("--out", default="data/demo/problems", help="output folder (default: data/demo/problems)")
    parser.add_argument("--month", default="2026-10", help="target month YYYY-MM (default: 2026-10)")
    args = parser.parse_args(argv)
    try:
        make(Path(args.demo), Path(args.out), month=args.month)
    except (FileExistsError, FileNotFoundError, ValueError, OSError) as exc:
        sys.exit(f"Stopped: {exc}")
    print(Path(args.out))


if __name__ == "__main__":
    main()
