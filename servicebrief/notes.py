"""The service manager's own notes for one client and month: what no export holds (major incidents, actions, risks,
anything else). A plain text file, UTF-8, written by hand (or started from the template below):

    Client: Brisenwerk Industrie AG
    Month: 2026-10

    ## Major incidents
    - 14 Oct: e-mail down for 2 hours after a firewall change (P1). Rolled back.
    ## Actions
    - Change review now checks firewall rules before go-live.
    ## Risks
    - Two of five 2nd Level staff leave in December.
    ## Other
    - Office move planned for January.

Rules (the reader stops with the line number instead of guessing):
  - "Client:" and "Month:" must be there and match the report, so last month's notes are never attached by mistake.
  - Only the four headings above (any case). Lines starting with "- " are points; an indented line continues the
    point above it. Blank lines are ignored; a line starting with "# " (hash and space) is a comment for the writer.
  - Text outside a heading, a heading twice, a heading that is not one of the four, or a section name written any
    other way ("# Risks", "Risks:", an indented "Risks", "- Risks") stops the read, so no point ever slips into the
    section above it (a risk must never land in the client copy). "#4711 ..." is text, so it stops as a line
    without "- ", instead of vanishing as a comment.
  - A heading with no points means "none recorded". No notes file at all is shown as such in the report.
Where they go: major incidents, actions and other in both copies; risks only in the internal copy.
Notes pass through the leak check like everything else; the report checks them first so a hit names the line.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SECTIONS = {"major incidents": "Major incidents", "actions": "Actions", "risks": "Risks", "other": "Other"}
CLIENT_SECTIONS = ("Major incidents", "Actions", "Other")
# German headings (Step 13), the same four sections: a German "## Risiken" is risks, so it stays internal.
GERMAN_SECTIONS = {"schwerwiegende vorfälle": "Major incidents", "massnahmen": "Actions", "maßnahmen": "Actions",
                   "risiken": "Risks", "weiteres": "Other", "sonstiges": "Other"}
GERMAN_TITLES = {"Major incidents": "Schwerwiegende Vorfälle", "Actions": "Massnahmen", "Risks": "Risiken",
                 "Other": "Weiteres"}
# Spanish headings, the same four sections: "## Riesgos" is risks, so it stays internal.
SPANISH_SECTIONS = {"incidentes graves": "Major incidents", "incidencias graves": "Major incidents",
                    "acciones": "Actions", "medidas": "Actions", "riesgos": "Risks", "otros": "Other",
                    "otros asuntos": "Other"}
SPANISH_TITLES = {"Major incidents": "Incidentes graves", "Actions": "Acciones", "Risks": "Riesgos", "Other": "Otros"}


def _title(name: str) -> str | None:
    key = " ".join(name.split()).lower()
    return SECTIONS.get(key) or GERMAN_SECTIONS.get(key) or SPANISH_SECTIONS.get(key)


class NotesError(ValueError):
    """The notes file cannot be read safely."""


def read_notes(path: str | Path, client: str, month: str) -> dict[str, list[str]]:
    """{section title: [points]} for all four sections (empty list = none recorded)."""
    try:
        lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError as e:
        raise NotesError(f"notes file {path} is not UTF-8 text; save it as UTF-8") from e
    out: dict[str, list[str]] = {title: [] for title in SECTIONS.values()}
    seen: set[str] = set()
    header: dict[str, str] = {}
    current: str | None = None
    problems: list[str] = []
    for no, raw in enumerate(lines, start=1):
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        # Anything that looks like a section name but is not a proper "## Name" heading at the start of the line
        # stops: otherwise its points would silently land in the section above (e.g. risks in the client copy).
        looks_like = _section_name(stripped)
        if looks_like and not (stripped.startswith("##") and line[:1] == "#"):
            problems.append(f"line {no}: '{stripped}' looks like a heading; write it as '## {looks_like}' "
                            f"at the start of the line")
            current = "?"
            continue
        if stripped.startswith("# "):
            continue  # a comment for the writer ("# " with a space; "#4711" is text, not a comment)
        m = re.fullmatch(r"(client|month)\s*:\s*(.*)", stripped, re.I)
        if m and current is None:
            key = m.group(1).lower()
            if key in header:
                problems.append(f"line {no}: '{m.group(1)}:' appears twice")
            header[key] = " ".join(m.group(2).split())
            continue
        if stripped.startswith("##"):
            title = _title(stripped.lstrip("#"))
            if title is None:
                problems.append(f"line {no}: heading '{stripped}' is not one of: "
                                + ", ".join(f"## {t}" for t in SECTIONS.values()))
                current = "?"
            elif title in seen:
                problems.append(f"line {no}: heading '## {title}' appears twice")
                current = "?"
            else:
                seen.add(title)
                current = title
            continue
        if current is None:
            problems.append(f"line {no}: text before the first heading (start points with a '## ...' heading)")
            continue
        if current == "?":
            continue
        if stripped.startswith(("- ", "* ")) or stripped in ("-", "*"):
            point = stripped[1:].strip()
            if point:
                out[current].append(point)
        elif line[:1] in (" ", "\t") and out[current]:
            out[current][-1] += " " + stripped
        else:
            problems.append(f"line {no}: start each point with '- ' (or indent it to continue the point above)")
    if "client" not in header or "month" not in header:
        problems.insert(0, "the file must start with 'Client: <name>' and 'Month: YYYY-MM'")
    else:
        if header["client"] != " ".join(client.split()):
            problems.insert(0, f"notes are for client '{header['client']}', the report is for '{client}'")
        if header["month"] != month:
            problems.insert(0, f"notes are for month '{header['month']}', the report is for '{month}'")
    if problems:
        raise NotesError(f"notes file {path} cannot be used ({len(problems)} problem(s)):\n" + "\n".join(problems))
    return out


def _section_name(text: str) -> str | None:
    """The section title if the text is just a section name, however written ('# Risks', 'Risks:', '- RISKS')."""
    t = text.strip().lstrip("#-*•–").strip().rstrip(":").strip()
    return _title(t)


def note_lines(path: str | Path) -> list[tuple[str, str]]:
    """(where, text) per line, for the leak check, so a hit names the line of the notes file."""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    return [(f"notes file line {no}", ln) for no, ln in enumerate(lines, start=1) if ln.strip()]


def template(client: str, month: str, lang: str = "en") -> str:
    if lang == "de":
        return (f"# Notizen des Service Managers. Punkte unter die Überschriften schreiben, jeder beginnt mit '- '.\n"
                f"# Eine Überschrift leer lassen, wenn es nichts zu sagen gibt. Keine Namen von Personen schreiben.\n"
                f"# Risiken erscheinen nur in der internen Kopie. Die Zeilen Client: und Month: bitte so lassen.\n"
                f"Client: {client}\nMonth: {month}\n\n"
                + "\n".join(f"## {GERMAN_TITLES[t]}\n" for t in SECTIONS.values()))
    if lang == "es":
        return ("# Notas del responsable del servicio. Escriba los puntos bajo los títulos, cada uno con '- ' delante.\n"
                "# Deje un título vacío si no hay nada que decir. No escriba nombres de personas.\n"
                "# Los riesgos solo salen en la copia interna. Deje como están las líneas Client: y Month:.\n"
                f"Client: {client}\nMonth: {month}\n\n"
                + "\n".join(f"## {SPANISH_TITLES[t]}\n" for t in SECTIONS.values()))
    return (f"# Service manager's notes. Write points under the headings, each starting with '- '.\n"
            f"# Leave a heading empty if there is nothing to say. Do not write people's names.\n"
            f"Client: {client}\nMonth: {month}\n\n"
            + "\n".join(f"## {t}\n" for t in SECTIONS.values()))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m servicebrief.notes",
                                 description="Write an empty notes file for one client and month.")
    ap.add_argument("--client", required=True)
    ap.add_argument("--month", required=True, help="YYYY-MM")
    ap.add_argument("--out", required=True)
    ap.add_argument("--language", choices=("en", "de", "es"), default="en",
                    help="headings in English, German or Spanish")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", a.month):
        sys.exit(f"Stopped: month must be YYYY-MM (got {a.month!r})")
    out = Path(a.out)
    if out.exists():
        sys.exit(f"Stopped: {out} already exists; it is not overwritten")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(template(a.client, a.month, a.language), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
