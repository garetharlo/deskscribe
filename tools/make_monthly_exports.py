"""Build month-by-month point-in-time ticket exports from a common-format CSV.

Uses Python standard library modules only (plus servicebrief.ticket_format).
Usage:
    python tools/make_monthly_exports.py [--tickets data/demo/tickets.csv]
                                         [--out-dir data/demo/monthly]
                                         [--months 2026-01,2026-02]
"""
from __future__ import annotations

import argparse
from collections.abc import Iterable, Sequence
import csv
from datetime import datetime
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from servicebrief.ticket_format import COLUMNS, check_file, parse_datetime  # noqa: E402

_MONTH_RE = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")


def _parse_month(month: str) -> tuple[int, int]:
    if not isinstance(month, str):
        raise ValueError(f"Invalid month {month!r}: expected YYYY-MM string")
    match = _MONTH_RE.fullmatch(month)
    if not match:
        raise ValueError(f"Invalid month {month!r}: expected YYYY-MM (01-12)")
    return int(match.group(1)), int(match.group(2))


def _month_window(month: str) -> tuple[datetime, datetime]:
    """Return (month_start, cutoff) where cutoff is the 1st of the next month at 06:00:00."""
    year, mon = _parse_month(month)
    start = datetime(year, mon, 1, 0, 0, 0)
    if mon == 12:
        cutoff = datetime(year + 1, 1, 1, 6, 0, 0)
    else:
        cutoff = datetime(year, mon + 1, 1, 6, 0, 0)
    return start, cutoff


def _parse_optional_dt(value: str | None) -> datetime | None:
    text = value or ""
    if not text:
        return None
    return parse_datetime(text)


def snapshot(rows: list[dict[str, str]], month: str) -> list[dict[str, str]]:
    """Return the ticket rows as they would have looked at the export cut-off for `month` (YYYY-MM)."""
    start, cutoff = _month_window(month)
    result: list[dict[str, str]] = []

    for row in rows:
        opened_str = row.get("opened_at") or ""
        if not opened_str:
            raise ValueError(f"Ticket {row.get('ticket_id', '<unknown>')!r} has blank opened_at")
        opened = parse_datetime(opened_str)
        if opened >= cutoff:
            continue

        status = row.get("status") or ""
        resolved = _parse_optional_dt(row.get("resolved_at"))

        if status == "cancelled":
            if opened < start:
                continue
        else:
            if opened < start and resolved is not None and resolved < start:
                continue

        closed = _parse_optional_dt(row.get("closed_at"))
        first_response = _parse_optional_dt(row.get("first_response_at"))

        out = dict(row)

        if resolved is not None and resolved >= cutoff:
            out["resolved_at"] = ""
            out["closed_at"] = ""
            out["sla_resolution_met"] = ""
            out["first_contact_resolution"] = ""
            if status != "cancelled":
                out["status"] = "in_progress"
        elif closed is not None and closed >= cutoff:
            out["closed_at"] = ""
            if resolved is not None:
                out["status"] = "resolved"

        if first_response is not None and first_response >= cutoff:
            out["first_response_at"] = ""
            out["sla_response_met"] = ""
            if not (out.get("resolved_at") or "") and out.get("status") != "cancelled":
                out["status"] = "open"

        result.append(out)

    return result


def _month_span(rows: Sequence[dict[str, str]]) -> list[str]:
    """Return every YYYY-MM from the first to the last month with a ticket opened."""
    if not rows:
        raise ValueError("Cannot infer months: input CSV has no ticket rows")
    opened_months: list[tuple[int, int]] = []
    for row in rows:
        dt = parse_datetime(row["opened_at"])
        opened_months.append((dt.year, dt.month))
    first_y, first_m = min(opened_months)
    last_y, last_m = max(opened_months)
    months: list[str] = []
    y, m = first_y, first_m
    while (y, m) <= (last_y, last_m):
        months.append(f"{y:04d}-{m:02d}")
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return months


def _normalize_months(months: str | Iterable[str] | None, rows: Sequence[dict[str, str]]) -> list[str]:
    if months is None:
        return _month_span(rows)
    if isinstance(months, str):
        raw = [part.strip() for part in months.split(",")]
    else:
        raw = list(months)
    if not raw:
        raise ValueError("months must not be empty")
    seen: set[str] = set()
    validated: list[str] = []
    for item in raw:
        _parse_month(item)
        if item in seen:
            raise ValueError(f"Duplicate month {item!r} in months list")
        seen.add(item)
        validated.append(item)
    return validated


def write_monthly(
    tickets_csv: str | Path,
    out_dir: str | Path,
    months: str | Iterable[str] | None = None,
) -> list[Path]:
    """Write one point-in-time CSV per month into `out_dir`, checking each with `check_file`."""
    src_path = Path(tickets_csv)
    out_path = Path(out_dir)

    if not src_path.is_file():
        raise FileNotFoundError(f"Input ticket file not found: {src_path}")

    src_problems = check_file(src_path)
    if src_problems:
        shown = "\n".join(src_problems[:20])
        raise ValueError(
            f"Input file {src_path} failed format check ({len(src_problems)} problem(s)):\n{shown}"
        )

    with open(src_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    target_months = _normalize_months(months, rows)
    targets = [(month, out_path / f"tickets_{month}.csv") for month in target_months]

    existing = [target for _, target in targets if target.exists()]
    if existing:
        listed = ", ".join(str(p) for p in existing)
        raise FileExistsError(f"Stopped: refusing to overwrite existing file(s): {listed}")

    out_path.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    for month, target in targets:
        month_rows = snapshot(rows, month)
        with open(target, "x", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n", extrasaction="raise")
            writer.writeheader()
            writer.writerows(month_rows)

        problems = check_file(target)
        if problems:
            target.unlink(missing_ok=True)
            shown = "\n".join(problems[:20])
            raise ValueError(
                f"Written file {target} failed format check ({len(problems)} problem(s)):\n{shown}"
            )

        print(f"{target}: {len(month_rows)} rows")
        written.append(target)

    return written


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build month-by-month point-in-time ticket exports from a common-format CSV.",
    )
    parser.add_argument(
        "--tickets",
        type=Path,
        default=Path("data/demo/tickets.csv"),
        help="Input common-format tickets CSV (default: data/demo/tickets.csv)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/demo/monthly"),
        help="Output folder for tickets_<YYYY-MM>.csv files (default: data/demo/monthly)",
    )
    parser.add_argument(
        "--months",
        type=str,
        default=None,
        help="Comma-separated YYYY-MM months to export (default: first to last opened month)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    months = None if args.months is None else [part.strip() for part in args.months.split(",")]
    try:
        write_monthly(args.tickets, args.out_dir, months=months)
    except (FileExistsError, FileNotFoundError, ValueError) as exc:
        sys.exit(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
