"""The files the page remembers from month to month: each client's SLA settings and branding (with its logos), and
the staff names list. Plain copies in a folder of this user on this computer; nothing here sends anything.

    <folder>/staff_names.txt
    <folder>/clients/<key>/client.txt                    the client's name
    <folder>/clients/<key>/sla/sla.toml
    <folder>/clients/<key>/branding/branding.toml        and its logos, at the paths the file gives

The folder is `DeskScribe\\remembered` under %LOCALAPPDATA% (not synced or roamed), or under ~/.local/share elsewhere;
DESKSCRIBE_REMEMBER or the page's --remember option give another one. Only files that pass the same readers as an
uploaded file are saved. save() replaces what is there: asking first is the caller's job.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
import tomllib
from datetime import datetime
from pathlib import Path

from servicebrief import branding, leakcheck, sla_settings

ENV = "DESKSCRIBE_REMEMBER"
LABELS = {"sla": "SLA settings file", "branding": "branding file", "names": "staff names list"}
MAIN = {"sla": "sla.toml", "branding": "branding.toml", "names": "staff_names.txt"}
KEY = re.compile(r"[A-Za-z0-9_]{0,40}-[0-9a-f]{12}")


class Broken(ValueError):
    """A file the strict reader cannot use."""


def default_folder() -> Path:
    if os.environ.get(ENV):
        return Path(os.environ[ENV])
    if os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "DeskScribe" / "remembered"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "deskscribe" / "remembered"


def client_key(client: str) -> str:
    """A folder name for a client: readable, and different for any two different names."""
    name = " ".join(client.split())
    return f'{re.sub(r"[^A-Za-z0-9]+", "_", name)[:40]}-{hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]}'


def path_of(store: Path, kind: str, client: str | None = None) -> Path:
    """The main file of one remembered thing (it may not exist)."""
    if kind == "names":
        return store / MAIN[kind]
    return store / "clients" / client_key(client) / kind / MAIN[kind]


def has(store: Path, kind: str, client: str | None = None) -> bool:
    # a client's folder without its main file still counts: it is broken, and must not be passed over quietly
    p = path_of(store, kind, client)
    return p.exists() if kind == "names" else p.parent.is_dir()


def entries(store: Path) -> list[dict]:
    """Everything remembered: [{kind, client, key, saved}], the names list first (client None)."""
    out = []

    def add(kind, client, key, p):
        saved = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
        out.append({"kind": kind, "client": client, "key": key, "saved": saved})

    if has(store, "names"):
        add("names", None, "", path_of(store, "names"))
    clients = []
    for folder in (store / "clients").glob("*"):
        if not KEY.fullmatch(folder.name):
            continue
        try:
            client = (folder / "client.txt").read_text(encoding="utf-8").strip() or folder.name
        except (OSError, UnicodeDecodeError):
            client = folder.name  # still listed, so it can be removed
        clients.append((client.casefold(), client, folder))
    for _, client, folder in sorted(clients):
        for kind in ("sla", "branding"):
            if (folder / kind).is_dir():
                add(kind, client, folder.name, folder / kind)
    return out


def check(kind: str, path: Path, client: str | None = None) -> None:
    """The same strict reader as for an uploaded file; raises Broken with the reason."""
    try:
        if kind == "sla":
            sla_settings.read_settings(path, client)
        elif kind == "branding":
            with tempfile.TemporaryDirectory(prefix="servicebrief_branding_") as tmp:  # logo copies: thrown away
                branding.read_branding(path, client, tmp)
        elif not leakcheck.read_names(path):
            raise Broken("it has no names in it")
    except Broken:
        raise
    except UnicodeDecodeError:
        raise Broken(f"{path.name} is not UTF-8 text") from None
    except OSError as e:
        raise Broken(f"{path.name} cannot be read ({e.strerror or type(e).__name__})") from None
    except ValueError as e:
        raise Broken(str(e)) from None


def files(kind: str, main: Path) -> dict[str, bytes]:
    """{path relative to the main file's folder, as saved: content}: the file itself and, for branding, its logos.
    Call check() first (it makes sure the logos are inside the folder)."""
    data = main.read_bytes()
    out = {MAIN[kind]: data}
    if kind == "branding":
        settings = tomllib.loads(data.decode("utf-8"))
        base = main.resolve().parent
        for key in ("logo", "provider_logo"):
            if key in settings:
                src = (base / settings[key].strip()).resolve()
                out[src.relative_to(base).as_posix()] = src.read_bytes()
    return out


def same(store: Path, kind: str, new: Path, client: str | None = None) -> bool:
    """True when the new file (checked) says what the remembered one says (line endings aside)."""
    old = path_of(store, kind, client)
    try:
        if kind == "names":
            return leakcheck.read_names(old) == leakcheck.read_names(new)
        a, b = ({n: d.replace(b"\r\n", b"\n") if n == MAIN[kind] else d for n, d in files(kind, p).items()}
                for p in (old, new))
        return a == b
    except (OSError, ValueError, AttributeError):  # the remembered one is broken: not the same
        return False


def copy_into(kind: str, main: Path, folder: Path, name: str) -> Path:
    """Copy a checked file (with its logos) into a folder, the main file under `name`."""
    for rel, data in files(kind, main).items():
        _write(folder / (name if rel == MAIN[kind] else rel), data)
    return folder / name


def save(store: Path, kind: str, new: Path, client: str | None = None) -> None:
    """Check the file and remember it, in place of any remembered one."""
    check(kind, new, client)
    content = files(kind, new)
    target = path_of(store, kind, client)
    if kind == "names":
        _write(target, content[MAIN[kind]])
        return
    _write(target.parent.parent / "client.txt", " ".join(client.split()).encode("utf-8"))
    _clear(target.parent)
    for rel in sorted(content, key=lambda r: r == MAIN[kind]):  # logos first, the file naming them last
        _write(target.parent / rel, content[rel])


def forget(store: Path, kind: str, key: str = "") -> None:
    """Remove one remembered thing. `key` is the client's folder name, as entries() gives it."""
    if kind == "names":
        path_of(store, kind).unlink(missing_ok=True)
        return
    if kind not in ("sla", "branding") or not KEY.fullmatch(key):
        return
    folder = store / "clients" / key
    _clear(folder / kind)
    if folder.is_dir() and not any((folder / k).exists() for k in ("sla", "branding")):
        _clear(folder)


def _write(path: Path, data: bytes) -> None:
    """Written beside and moved into place, so a half-written file is never read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _clear(folder: Path) -> None:
    """Remove one of the store's own folders, file by file."""
    if not folder.is_dir():
        return
    for p in sorted(folder.rglob("*"), reverse=True):  # what is inside a folder comes before the folder
        if p.is_dir() and not p.is_symlink():
            p.rmdir()
        else:
            p.unlink()
    folder.rmdir()
