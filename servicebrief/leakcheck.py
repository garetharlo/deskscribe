"""Leak check: a finished report must not contain any person's name, e-mail address, phone number or personal
folder path. It runs on the saved .docx and .pptx (every part of the file, not only the visible text) and on the labels
drawn into the charts (chart text is pixels, so we check what was passed in). Any hit stops the export.

What is caught, for every name on the names list (from the readers: shift plan, timesheets, ticket person columns):
  - the full name, in any case, with extra spaces, line breaks, hyphens or dots between the parts, and split across
    Word runs; "Last First", "Last, First", initial + last name ("A. Meier", "A Meier");
  - each surname part alone, 4 letters or more ("Meier"; "Garcia" and "Lopez" of "Garcia Lopez"), the first name
    with any surname part ("Maria Garcia"), and particles or apostrophes run together ("OBrien", "Vanderberg");
  - the full name, or initial + last name, with no spaces or a space between every letter ("annameier",
    "A n n a M e i e r", "poberhalder"), when 8 letters or more;
  - letters without their marks or in plain ASCII (Muller = Mueller = Müller, Soren = Søren, Lukasz = Łukasz),
    invisible characters inside a name (zero-width space, soft hyphen), Cyrillic or Greek look-alike letters, and
    full-width letters. Names written in another script are matched in that script.
A client or team name that contains a staff surname is a hit as well: nothing is exempt automatically. If a word
really is a company or team name, the person running the report passes it in `allowed` (command line --allow).

With or without a names list: e-mail addresses (also "(at)", "[at]", full-width @), phone numbers (9 to 15 digits
starting with +, 00 or 0) and personal folder paths (C:/Users/<name>, C:/Benutzer/<name>, //server/home/<name>,
/home/<name>, /Users/<name>, ~name/; with either kind of slash).

Not caught (documented limits): a first name on its own (too many first names are ordinary words: Mark, Will, Eva);
a surname of 3 letters or fewer on its own (Wu, Li); a phone number without +, 00 or 0 in front; text inside
pictures (the chart labels are checked instead); hand-edited, non-standard parts of a .docx file.

Hits are reported masked (first letter and length only), so the check's own message never spreads a real name.
"""
from __future__ import annotations

import html
import io
import re
import unicodedata
import zipfile
from pathlib import Path

from PIL import Image

MIN_SURNAME = 4
MIN_COLLAPSED = 8

GERMAN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})
# Letters that NFKD does not split into a base letter and a mark.
PLAIN = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ı": "i",
                       "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "œ": "oe", "Œ": "OE", "ß": "ss", "ħ": "h"})
# Cyrillic and Greek letters that look like Latin ones (applied to names and text alike, so matching stays fair).
LOOKALIKE = str.maketrans({"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i",
                           "ј": "j", "ѕ": "s", "ԁ": "d", "ӏ": "l", "А": "A", "В": "B", "Е": "E", "К": "K",
                           "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T", "Х": "X", "Ѕ": "S",
                           "І": "I", "Ј": "J", "α": "a", "ο": "o", "ν": "v", "ρ": "p", "Α": "A", "Β": "B",
                           "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O",
                           "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X"})

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+\s*(@|\(at\)|\[at\])\s*[A-Za-z0-9\-]+(\s*(\.|\(dot\)|\[dot\])\s*[A-Za-z0-9\-]+)+")
# Not inside a longer number: no digit, letter, slash or hyphen right before it, no "1." or "1," before it, and no
# letter or ".5"/",5" right after it. A full stop or comma that ends the sentence is fine ("call 079 123 45 67.").
PHONE = re.compile(r"(?<![\w/\-])(?<!\d[.,])(\+|00|0)\s?\(?\d[\d\s\-./()]{6,22}\d(?!\w|[.,]\d)")
DATE = re.compile(r"^\d{1,2}[./]\d{1,2}[./]\d{2,4}$")
_SL = r"[\\/]+"
USER_PATH = re.compile(
    r"(?i)([a-z]:" + _SL + r"(users|benutzer|dokumente und einstellungen|documents and settings)" + _SL + r"[^\\/\s]+"
    r"|(\\\\|//)[^\\/\s]+" + _SL + r"(home|homes|users|profiles?)" + _SL + r"[^\\/\s]+"
    r"|/(home|users)/[^/\s]+"
    r"|(?<![\w/~])~[a-z][\w.\-]*/)")


class LeakFound(Exception):
    """The report contains something that points to a person. It was not exported."""


def _clean(text: str) -> str:
    """Full-width and other compatibility forms made plain (NFKC); invisible format characters (zero-width space,
    soft hyphen, ...) removed, not turned into a space, so they cannot split a name."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text) if unicodedata.category(ch) != "Cf")


def _fold(text: str) -> list[str]:
    """Spellings to search: marks dropped (ü -> u) and German transliteration (ü -> ue); look-alike letters made
    Latin; lower case; every run of characters that are not letters or digits becomes one space."""
    text = _clean(text)
    out = []
    for variant in (text, text.translate(GERMAN)):
        t = unicodedata.normalize("NFKD", variant.translate(PLAIN).translate(LOOKALIKE))
        t = "".join(ch for ch in t if not unicodedata.combining(ch)).translate(PLAIN).casefold()
        t = "".join(ch if ch.isalnum() or ch == "@" else " " for ch in t)
        out.append(" " + " ".join(t.split()) + " ")
    return list(dict.fromkeys(out))


def _collapse(folded: str) -> str:
    return "".join(ch for ch in folded if ch.isalnum())


def mask(s: str) -> str:
    s = s.strip()
    return f"{s[:1]}{'*' * (len(s) - 1)} ({len(s)} characters)" if s else "(empty)"


# ----------------------------------------------------------------------------------------------------------------
# Getting every piece of text out of a .docx

_P = re.compile(r"<w:p[ >].*?</w:p>|<w:p/>", re.S)
_T = re.compile(r"<w:(?:t|delText|instrText)(?: [^>]*)?>(.*?)</w:(?:t|delText|instrText)>", re.S)
_ANY_TEXT = re.compile(r">([^<]+)<")
_ATTR = re.compile(r'="([^"]*)"')


def docx_texts(path: str | Path) -> list[tuple[str, str]]:
    """(where, text) for every paragraph in every Word part (runs joined, so split names are whole again), every
    text node and attribute value in all other parts (properties, relationships, alt text), and the part names."""
    out: list[tuple[str, str]] = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            out.append(("file name", name))
            if not name.endswith((".xml", ".rels")):
                continue
            xml = z.read(name).decode("utf-8", errors="replace")
            if name.startswith("word/"):
                for i, p in enumerate(_P.findall(xml)):
                    text = "".join(html.unescape(t) for t in _T.findall(p))
                    if text.strip():
                        out.append((f"{name} paragraph {i + 1}", text))
            for t in _ANY_TEXT.findall(xml):
                if t.strip():
                    out.append((f"{name} text", html.unescape(t)))
            for a in _ATTR.findall(xml):
                if a.strip() and not a.startswith(("http://schemas", "urn:schemas")):
                    out.append((f"{name} attribute", html.unescape(a)))
    return out


_AP = re.compile(r"<a:p>.*?</a:p>", re.S)
_AT = re.compile(r"<a:t(?: [^>]*)?>(.*?)</a:t>", re.S)
_PICTURES = (".png", ".jpg", ".jpeg")


def pptx_texts(path: str | Path) -> list[tuple[str, str]]:
    """(where, text) for everything in a .pptx: what docx_texts reads in any such file (part names, text nodes,
    attribute values: shape names, alt text, file properties), every paragraph of slides, notes, layouts and masters
    with its runs joined (so split names are whole again), and the text kept inside pictures."""
    out = docx_texts(path)
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name.endswith(".xml"):
                for i, p in enumerate(_AP.findall(z.read(name).decode("utf-8", errors="replace"))):
                    text = "".join(html.unescape(t) for t in _AT.findall(p))
                    if text.strip():
                        out.append((f"{name} paragraph {i + 1}", text))
            elif name.lower().endswith(_PICTURES):
                with Image.open(io.BytesIO(z.read(name))) as im:
                    out += [(f"{name} picture text", f"{k} {v}") for k, v in im.info.items() if isinstance(v, str)]
                    out += [(f"{name} picture tag", str(v)) for v in im.getexif().values()]
    return out


def check_pptx(path: str | Path, names, allowed=()) -> list[str]:
    """Leak hits in a .pptx. A part nothing here can read (a thumbnail, an embedded file, printer settings) is a hit
    too: what cannot be checked is not handed out."""
    with zipfile.ZipFile(path) as z:
        unread = [n for n in z.namelist() if not (n.endswith((".xml", ".rels")) or
                  (n.startswith("ppt/media/") and n.lower().endswith(_PICTURES)))]
    return [f"a part that cannot be checked: {n}" for n in unread] + find_leaks(pptx_texts(path), names, list(allowed))


# ----------------------------------------------------------------------------------------------------------------
# Searching

def _name_patterns(name: str, allowed_words: set[str]) -> tuple[list[str], list[str]]:
    """(phrases to find as whole words in folded text, strings to find in collapsed text)."""
    phrases, collapsed = [], []
    forms = _fold(name)
    if "," in name:  # "Meier, Anna" (Freshservice / AD exports) is "Last, First": read it only as "Anna Meier",
        last_part, _, first_part = name.partition(",")  # so the first name is never searched alone (e.g. "Will")
        phrases += [" ".join(f.split()) for f in forms if f.split()]  # the name as written stays a phrase
        forms = _fold(f"{first_part} {last_part}")
    for f in forms:
        parts = f.split()
        if not parts:
            continue
        phrases.append(" ".join(parts))
        if len(parts) >= 2:
            first, last, rest = parts[0], parts[-1], parts[1:]
            phrases += [f"{last} {first}", f"{first[0]} {last}", " ".join(rest + [first])]
            phrases += [f"{first} {p}" for p in rest]  # "Maria Garcia" of "Maria Garcia Lopez"
            singles = list(rest) + (["".join(rest)] if len(rest) > 1 else [])  # "OBrien", "Vanderberg"
            phrases += [p for p in singles if len(p) >= MIN_SURNAME and p not in allowed_words]
            if len(first[0] + last) >= MIN_COLLAPSED:
                collapsed.append(first[0] + last)
        c = _collapse(f)
        if len(c) >= MIN_COLLAPSED:
            collapsed.append(c)
    return list(dict.fromkeys(phrases)), list(dict.fromkeys(collapsed))


def find_leaks(texts: list[tuple[str, str]], names: list[str] | set[str], allowed: list[str] | tuple = ()
               ) -> list[str]:
    """Plain-word hits, each with where it was found. Names are masked in the messages.
    allowed: words the user confirmed are company or team names, not people (only lone surnames are exempted)."""
    allowed_words: set[str] = set()
    for a in allowed:
        for f in _fold(a):
            allowed_words.update(f.split())
    patterns = []
    for n in sorted({n.strip() for n in names if n and n.strip()}):
        if "@" in n:
            patterns.append((n, [_fold(n)[0].strip()], []))
        else:
            patterns.append((n, *_name_patterns(n, allowed_words)))

    hits: list[str] = []
    seen: set[tuple[str, str]] = set()

    def hit(kind: str, what: str, where: str) -> None:
        if (kind, what) not in seen:
            seen.add((kind, what))
            hits.append(f"{kind} {what} in {where}")

    for where, raw in texts:
        text = _clean(raw)
        folded = _fold(text)
        squeezed = [_collapse(f) for f in folded]
        for name, phrases, collapsed in patterns:
            if any(f" {p} " in f or (len(p) >= MIN_SURNAME and f" {p}s " in f) for p in phrases for f in folded) or any(c in s for c in collapsed for s in squeezed):
                hit("name from the names list", mask(name), where)
        for m in EMAIL.finditer(text):
            hit("e-mail address", mask(m.group(0)), where)
        for m in PHONE.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if 9 <= len(digits) <= 15 and not DATE.match(m.group(0).strip()):
                hit("phone number", mask(m.group(0)), where)
        for m in USER_PATH.finditer(text):
            hit("personal folder path", mask(m.group(0)), where)
    return hits


def check_docx(path: str | Path, names, allowed=(), extra_texts: list[str] = ()) -> list[str]:
    texts = docx_texts(path) + [("chart label", t) for t in extra_texts]
    return find_leaks(texts, names, allowed)


def read_names(path: str | Path) -> set[str]:
    """Names list file: one name (or e-mail address) per line; blank lines and lines starting with # are skipped."""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    return {ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")}
