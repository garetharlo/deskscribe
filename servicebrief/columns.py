"""Step 16: read a ticket tool's export into the common format, matching your columns on the way.

    python -m servicebrief.columns --export EXPORT.csv|EXPORT.xlsx --tool servicenow [--column-names de]
        --matches my_columns_servicenow.json --out tickets_common.csv [--names staff.txt] [--ask-again]
        [--no-questions] [--sla-settings sla_client.toml ...]

When the export does not fit the tool's map (renamed or custom columns, another date form, other values), it asks
plain questions, one at a time, and saves the answers in the --matches file: next month the same file is used and
nothing is asked again unless the export changed. It never guesses: an unanswered question stops the read.

It writes the common ticket file (--out) and a names list for the leak check next to it (`<out>_names.txt`: the
people's names found in the export, plus the --names list if given).

--sla-settings (once per client): a client whose settings have [waiting_time] gets its waiting time read from the
export into the common file. Without it no waiting time is read. Then make the reports with
`python -m servicebrief.batch --tickets <out> --names <out>_names.txt ...`.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from servicebrief import leakcheck, sla_settings
from servicebrief.readers import mapped, matching
from servicebrief.readers.mapped import ReaderStop

TOOLS = ("servicenow", "jira", "topdesk", "freshservice", "zendesk", "autotask")
UNTESTED = {"autotask": "Datto Autotask PSA (untested with a real export)"}
MAX_ROUNDS = 6  # columns, then dates, then time zones and values; a few rounds at most


def ask_all(qs: list[matching.Question], matches: dict, ask=input, say=print) -> bool:
    """Ask each question; record the answers. False = the person chose to stop."""
    for n, q in enumerate(qs, start=1):
        say("")
        say(f"Question {n} of {len(qs)}: {q.title}")
        if q.detail:
            say(f"  {q.detail}")
        for i, (_, words) in enumerate(q.options, start=1):
            say(f"  {i}. {words}")
        while True:
            got = ask(f"Your choice (1-{len(q.options)}, or q to stop without saving): ").strip()
            if got.lower() == "q":
                return False
            if got.isdigit() and 1 <= int(got) <= len(q.options):
                code = q.options[int(got) - 1][0]
                text = ""
                if code in q.needs_text:
                    text = ask("Type it: ").strip()
                    if not text:
                        say("  Nothing typed: choose again.")
                        continue
                matching.answer(matches, q, code, text)
                break
            say(f"  Please type a number from 1 to {len(q.options)}, or q.")
    return True


def run(export: str | Path, tool: str, matches_path: str | Path, out: str | Path, column_names: str = "en",
        names: str | Path | None = None, ask_again: bool = False, interactive: bool = True,
        ask=input, say=print, sla_files=()) -> int:
    waiting = sla_settings.waiting_rules(sla_files)  # a broken settings file stops before any question
    map_name = tool + ("_de" if column_names == "de" else "")
    if tool in UNTESTED:
        if not mapped.has_map(map_name):
            raise ReaderStop(f"{UNTESTED[tool]} is only read with English column names: leave out --column-names de.")
        say(f"{UNTESTED[tool]}: check the figures against the ticket tool.")
    base = mapped.load_map(map_name)
    mp = Path(matches_path)
    if mp.exists() and not ask_again:
        matches = matching.load_matches(mp, map_name)
        say(f"Using your saved column matches from {mp} (saved {matches['saved'] or 'earlier'}):")
        for line in matching.describe(matches) or ["(nothing saved yet)"]:
            say(f"  - {line}")
    else:
        matches = matching.new_matches(map_name)
        if mp.exists():
            say(f"Asking the column questions again: your answers replace {mp} (the old file is kept as a copy).")
    answered = False
    for _ in range(MAX_ROUNDS):
        qs = matching.questions(export, base, matches)
        if not qs:
            break
        if not interactive:
            say(f"Stopped: {len(qs)} thing(s) in the export could not be placed. Nothing was written.")
            for q in qs:
                say(f"  - {q.title}")
            say("Run the same command again without --no-questions to answer them; the answers are saved for "
                "next month.")
            return 2
        if not answered:
            say(f"\nThe export does not fully fit the {base.get('tool', tool)} map. A few questions, then your "
                f"answers are saved in {mp} for next month.")
        if not ask_all(qs, matches, ask, say):
            say("Stopped: nothing was saved and nothing was written.")
            return 2
        answered = True
    else:
        say("Stopped: the questions keep coming back. Check that the file is the ticket export.")
        return 2
    if answered:
        backup = matching.save_matches(mp, matches)
        say(f"\nSaved your answers in {mp}" + (f" (the earlier file is kept as {backup.name})" if backup else "")
            + ". Next month the same file is used again.")
    rows, _, found, notes = mapped.read(export, map_name, mapping=matching.effective(base, matches),
                                        waiting=waiting)
    out = Path(out)
    mapped.write(rows, out, notes)
    all_names = set(found)
    if names:
        all_names |= leakcheck.read_names(names)
    names_file = out.with_name(out.stem + "_names.txt")
    names_file.write_text("# names for the leak check (found in the export"
                          + (" plus your list" if names else "") + ")\n"
                          + "\n".join(sorted(n for n in all_names if n.strip())) + "\n", encoding="utf-8")
    say(f"Read {len(rows)} ticket(s) into {out}; {len(all_names)} name(s) for the leak check in {names_file}.")
    for n in notes:
        say(f"  note: {n}")
    if not all_names:
        say("  Warning: no names at all. The leak check needs names: add your staff names list with --names.")
    return 0


def main(argv=None, ask=input, say=print) -> int:
    ap = argparse.ArgumentParser(prog="python -m servicebrief.columns",
                                 description="Read a ticket tool's export, matching your columns (answers saved).")
    ap.add_argument("--export", required=True, help="the ticket tool's export (CSV or .xlsx)")
    ap.add_argument("--tool", required=True, choices=TOOLS,
                    help="the ticket tool; autotask = Datto Autotask PSA (untested with a real export), export it "
                         "'In Import Template Format'")
    ap.add_argument("--column-names", choices=("en", "de"), default="en",
                    help="language of the export's column names (look at its first line), not the report language")
    ap.add_argument("--matches", required=True, help="your saved column matches (made on the first run)")
    ap.add_argument("--out", required=True, help="the common ticket file to write")
    ap.add_argument("--names", help="your staff names list, added to the names found in the export")
    ap.add_argument("--ask-again", action="store_true", help="ignore the saved matches and ask everything again")
    ap.add_argument("--no-questions", action="store_true", help="never ask: stop and list what does not fit")
    ap.add_argument("--sla-settings", action="append", default=[],
                    help="a client's SLA settings file; needed when it takes waiting time off (repeat per client)")
    a = ap.parse_args(argv)
    try:
        return run(a.export, a.tool, a.matches, a.out, a.column_names, a.names, a.ask_again,
                   interactive=not a.no_questions, ask=ask, say=say, sla_files=a.sla_settings)
    except (ReaderStop, sla_settings.SettingsError, OSError) as e:
        say(f"Stopped: {e}")
        return 2
    except EOFError:
        say("Stopped: no answer typed. Nothing was saved and nothing was written.")
        return 2


if __name__ == "__main__":
    sys.exit(main())
