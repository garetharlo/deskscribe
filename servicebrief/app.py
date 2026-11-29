"""The one Windows program (Step 18): DeskScribe.exe.

Double-clicked (no words after it), it opens the local page, the same as `python -m servicebrief.page`, with the
runs kept in Documents\\DeskScribe\\runs so they never land inside the program folder.

With a word after it, it runs that command line instead, with the same options as the Python one:

    DeskScribe.exe batch   ...   = python -m servicebrief.batch ...
    DeskScribe.exe columns ...   = python -m servicebrief.columns ...
    DeskScribe.exe report  ...   = python -m servicebrief.report ...
    DeskScribe.exe history | notes | sla-settings | branding ...
    DeskScribe.exe page    ...   = the page, with its own options (--port, --no-browser, --work)

Built with PyInstaller (free): `python tools/build_exe.py`. Nothing here calculates anything; it only picks which
module's main() to run.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

COMMANDS = {
    "page": "servicebrief.page",
    "batch": "servicebrief.batch",
    "columns": "servicebrief.columns",
    "report": "servicebrief.report",
    "history": "servicebrief.history",
    "notes": "servicebrief.notes",
    "sla-settings": "servicebrief.sla_settings",
    "branding": "servicebrief.branding",
}

USAGE = (
    "DeskScribe\n"
    "  DeskScribe.exe                 open the page in the browser (this computer only)\n"
    "  DeskScribe.exe <command> ...   run a command line: " + ", ".join(COMMANDS) + "\n"
    "  DeskScribe.exe <command> --help   the options of one command\n"
)


def default_work() -> Path:
    """Where the page keeps its runs when started from the program: Documents\\DeskScribe\\runs."""
    return Path.home() / "Documents" / "DeskScribe" / "runs"


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        from servicebrief import page
        return page.main(["--work", str(default_work())])
    first = args[0]
    if first in ("-h", "--help", "help", "/?"):
        print(USAGE)
        return 0
    if first not in COMMANDS:
        print(f"Stopped: '{first}' is not a DeskScribe command.\n\n{USAGE}")
        return 2
    rest = args[1:]
    if first == "page" and "--work" not in rest:
        rest = ["--work", str(default_work())] + rest
    module = importlib.import_module(COMMANDS[first])
    # the modules' own help should show the program's name, not "python -m ..."
    sys.argv = [f"DeskScribe.exe {first}"] + rest
    result = module.main(rest)
    return result if isinstance(result, int) else 0


def run() -> None:
    """Entry for the built program: keep the window open after a double-click so a stop message can be read."""
    double_clicked = len(sys.argv) <= 1  # main() changes sys.argv, so decide this first
    try:
        code = main()
    except SystemExit as e:  # argparse --help / errors
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 2)
    except Exception as e:  # never a bare traceback flashing away
        print(f"Stopped: {type(e).__name__}: {e}")
        code = 1
    if double_clicked and code != 0:
        try:
            input("Press Enter to close this window.")
        except EOFError:
            pass
    sys.exit(code)


if __name__ == "__main__":
    run()
