"""Step 18: the program's front door picks the right command and keeps runs out of the program folder."""
import sys
from pathlib import Path

import pytest

from servicebrief import app


def test_no_words_opens_page_with_runs_in_documents(monkeypatch):
    seen = {}
    from servicebrief import page
    monkeypatch.setattr(page, "main", lambda argv: seen.setdefault("argv", argv) and 0)
    app.main([])
    assert seen["argv"] == ["--work", str(Path.home() / "Documents" / "DeskScribe" / "runs")]


def test_page_command_keeps_its_own_work_folder(monkeypatch):
    seen = {}
    from servicebrief import page
    monkeypatch.setattr(page, "main", lambda argv: seen.setdefault("argv", argv) and 0)
    app.main(["page", "--work", "X", "--no-browser"])
    assert seen["argv"] == ["--work", "X", "--no-browser"]
    seen.clear()
    app.main(["page", "--port", "8532"])
    assert seen["argv"] == ["--work", str(app.default_work()), "--port", "8532"]


@pytest.mark.parametrize("word,module", list(app.COMMANDS.items()))
def test_each_command_runs_its_module(monkeypatch, word, module):
    import importlib
    mod = importlib.import_module(module)
    seen = {}
    monkeypatch.setattr(mod, "main", lambda argv: seen.setdefault("argv", argv) and 0)
    argv_before = sys.argv
    try:
        app.main([word, "--a", "b"])
    finally:
        sys.argv = argv_before
    got = seen["argv"]
    if word == "page":
        assert got[-2:] == ["--a", "b"]
    else:
        assert got == ["--a", "b"]


def test_unknown_word_stops_plainly(capsys):
    assert app.main(["mangle"]) == 2
    out = capsys.readouterr().out
    assert "not a DeskScribe command" in out and "batch" in out


def test_help(capsys):
    assert app.main(["--help"]) == 0
    assert "DeskScribe.exe" in capsys.readouterr().out


def test_real_batch_help_runs(capsys):
    with pytest.raises(SystemExit) as e:
        app.main(["batch", "--help"])
    assert e.value.code == 0
    assert "--tickets" in capsys.readouterr().out


def test_dropped_connection_prints_no_traceback(capsys):
    from servicebrief import page
    srv = page.make_server(0, "unused")
    try:
        try:
            raise ConnectionResetError(10054, "closed by the remote host")
        except ConnectionResetError:
            srv.handle_error(None, ("127.0.0.1", 1))
        assert "Traceback" not in capsys.readouterr().err
        try:
            raise ValueError("a real fault")
        except ValueError:
            srv.handle_error(None, ("127.0.0.1", 1))
        assert "a real fault" in capsys.readouterr().err
    finally:
        srv.server_close()
