"""Per-client branding (Step 12): a small hand-written file for one client that sets how its report looks.

It can give: the name the client goes by on the cover and footer, the service provider's name, a logo for each, two
colours, and a layout ("standard" or "compact"). Start one with

    python -m servicebrief.branding --client "Brisenwerk Industrie AG" --out branding_brisenwerk.toml

All keys except `client` are optional. Like the SLA settings the reader stops on anything it cannot use safely: an
unknown key (a typo is never ignored), a client that does not match the report, a bad colour, a logo that is missing,
too big, or not really a PNG or JPEG.

Logos: only a fresh copy is ever used. Each logo is re-encoded with Pillow into a new PNG in the run's work folder,
with no metadata at all (a photo's EXIF, a PNG text chunk or a colour profile name can carry a person's name or a user
folder path). The original file is never put into a report.
"""
from __future__ import annotations

import argparse
import difflib
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
import unicodedata

from PIL import Image, ImageOps

KEYS = ("client", "display_name", "provider_name", "logo", "provider_logo", "main_colour", "second_colour",
        "template")
TEMPLATES = ("standard", "compact")
MAX_LOGO_BYTES = 2 * 1024 * 1024
MAX_LOGO_SIDE = 4000
MIN_CONTRAST_WHITE = 4.5  # white header text on the main colour needs at least this, else the text is black
_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8\xff"


class BrandingError(ValueError):
    pass


@dataclass(frozen=True)
class Branding:
    client: str
    display_name: str
    provider_name: str | None = None
    logo: Path | None = None  # the re-encoded copy, never the original
    provider_logo: Path | None = None
    main_colour: str | None = None  # as written in the file (checked by charts.check_colours)
    second_colour: str | None = None
    template: str = "standard"


# ----------------------------------------------------------------------------------------------------------------
# Colours

def hex_colour(colour: str) -> str:
    """'RRGGBB' (no #) for a colour the chart code accepted (#RRGGBB, or a name matplotlib knows)."""
    from matplotlib.colors import to_hex
    return to_hex(colour).lstrip("#").upper()


def _luminance(rrggbb: str) -> float:
    def lin(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(rrggbb[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_with_white(rrggbb: str) -> float:
    return 1.05 / (_luminance(rrggbb) + 0.05)


def header_text_colour(main_colour: str) -> str:
    """White on the main colour when that reads well (at least 4.5 to 1), else black."""
    return "FFFFFF" if contrast_with_white(hex_colour(main_colour)) >= MIN_CONTRAST_WHITE else "000000"


# ----------------------------------------------------------------------------------------------------------------
# Logos

def _logo_copy(value, key: str, base: Path, work_dir: Path) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise BrandingError(f"{key}: write the logo's file name as text, for example \"logos/client.png\"")
    rel = Path(value.strip())
    if rel.is_absolute():
        raise BrandingError(f"{key}: write the logo's path relative to the branding file, not {value!r}")
    src = (base / rel).resolve()
    if not src.is_relative_to(base.resolve()):
        raise BrandingError(f"{key}: the logo must be inside the branding file's folder, not {value!r}")
    if not src.is_file():
        raise BrandingError(f"{key}: the logo file {rel.name!r} does not exist (looked next to the branding file, "
                            f"as {value!r})")
    size = src.stat().st_size
    if size > MAX_LOGO_BYTES:
        raise BrandingError(f"{key}: the logo {rel.name!r} is {size / 1024 / 1024:.1f} MB; at most 2 MB")
    with open(src, "rb") as f:
        head = f.read(8)
    if not (head.startswith(_PNG) or head.startswith(_JPEG)):
        raise BrandingError(f"{key}: {rel.name!r} is not a PNG or JPEG picture (checked by its contents, not its "
                            "file name)")
    try:
        with Image.open(src) as im:
            if im.format not in ("PNG", "JPEG"):
                raise BrandingError(f"{key}: {rel.name!r} is not a PNG or JPEG picture")
            if max(im.size) > MAX_LOGO_SIDE:
                raise BrandingError(f"{key}: the logo {rel.name!r} is {im.size[0]} x {im.size[1]} pixels; at most "
                                    f"{MAX_LOGO_SIDE} on a side")
            im = ImageOps.exif_transpose(im)  # a rotated phone photo: turn it before the tags are dropped
            has_alpha = "A" in im.getbands() or "transparency" in im.info
            im = im.convert("RGBA" if has_alpha else "RGB")
            fresh = Image.frombytes(im.mode, im.size, im.tobytes())  # a new image: carries no info at all
    except BrandingError:
        raise
    except Exception as e:  # noqa: BLE001 - Pillow raises many kinds for a damaged file
        raise BrandingError(f"{key}: the logo {rel.name!r} could not be opened as a picture "
                            f"({type(e).__name__})") from None
    work_dir.mkdir(parents=True, exist_ok=True)
    out = work_dir / f"{key}.png"
    fresh.save(out, "PNG")
    return out


# ----------------------------------------------------------------------------------------------------------------
# Reading

def _text(data: dict, key: str, required: bool = False) -> str | None:
    if key not in data:
        if required:
            raise BrandingError(f"missing setting {key}")
        return None
    v = data[key]
    if not isinstance(v, str):
        raise BrandingError(f"{key}: {v!r} is not text; write it in quotes, for example {key} = \"...\"")
    if not v.strip():
        raise BrandingError(f"{key}: is empty")
    if any(ord(c) < 32 or unicodedata.category(c) == "Cf" for c in v):
        raise BrandingError(f"{key}: cannot contain line breaks, control or invisible formatting characters")
    v = " ".join(v.split())
    if key != "client" and len(v) > 80:
        raise BrandingError(f"{key}: is {len(v)} characters long; keep it to 80 at most")
    return v


def parse_branding(data: dict, client: str, base: Path, work_dir: Path) -> Branding:
    unknown = [k for k in data if k not in KEYS]
    if unknown:
        parts = []
        for k in sorted(unknown):
            near = difflib.get_close_matches(str(k), KEYS, n=1, cutoff=0.6)
            parts.append(f"{k}" + (f" (did you mean {near[0]}?)" if near else ""))
        raise BrandingError(f"unknown setting(s): {', '.join(parts)} (allowed: {', '.join(KEYS)})")
    file_client = _text(data, "client", required=True)
    if file_client != " ".join(client.split()):
        raise BrandingError(f"the branding is for client {file_client!r}, not {client!r}: is this another client's "
                            "file?")
    display = _text(data, "display_name") or " ".join(client.split())
    provider = _text(data, "provider_name")
    template = _text(data, "template") or "standard"
    if template not in TEMPLATES:
        raise BrandingError(f"template: {template!r} is not one of {', '.join(TEMPLATES)}")
    main, second = _text(data, "main_colour"), _text(data, "second_colour")
    if main is not None or second is not None:
        from servicebrief import charts
        try:
            charts.check_colours(main, second)
        except ValueError as e:
            raise BrandingError(f"colour: {e}") from None
        for key, c in (("main_colour", main), ("second_colour", second)):
            if c is not None:
                try:
                    hex_colour(c)
                except ValueError:
                    raise BrandingError(f"{key}: {c!r} is not a colour; write it as #RRGGBB") from None
    logo = _logo_copy(data["logo"], "logo", base, work_dir) if "logo" in data else None
    provider_logo = (_logo_copy(data["provider_logo"], "provider_logo", base, work_dir)
                     if "provider_logo" in data else None)
    return Branding(file_client, display, provider, logo, provider_logo, main, second, template)


def read_branding(path, client: str, work_dir=None) -> Branding:
    """Read and check one client's branding file. work_dir: where the re-encoded logos are written (a new temporary
    folder when not given)."""
    path = Path(path)
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise BrandingError(f"{path.name}: not a readable branding file ({e})") from None
    except OSError as e:
        raise BrandingError(f"{path.name}: cannot be read ({e.strerror or type(e).__name__})") from None
    work = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="servicebrief_branding_"))
    try:
        return parse_branding(data, client, path.resolve().parent, work)
    except BrandingError as e:
        raise BrandingError(f"{path.name}: {e}") from None


# ----------------------------------------------------------------------------------------------------------------
# Template and command line

TEMPLATE = """# Branding for one client's report (python -m servicebrief.branding). Every line except client is optional;
# remove the # in front of a line to use it. Colours are #RRGGBB. Logos are PNG or JPEG, at most 2 MB and 4000
# pixels a side, and their paths are relative to this file.
client = "{client}"                      # must equal the report's client name

# display_name = "Short name"           # how the client is named on the cover and footer (default: client)
# provider_name = "Your company"        # the service provider: "Prepared by ..." on the cover and in the footer
# logo = "logos/client.png"             # the client's logo
# provider_logo = "logos/provider.png"  # the provider's logo
# main_colour = "#1F4E79"               # headings, table header row, main chart series
# second_colour = "#C55A11"             # second chart series
template = "standard"                   # "standard" (the usual layout) or "compact" (narrow margins, small text)
"""


def template(client: str) -> str:
    if '"' in client or "\\" in client or "\n" in client:
        raise BrandingError("the client name cannot contain quotes, backslashes or line breaks")
    return TEMPLATE.format(client=client)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m servicebrief.branding",
                                 description="Write a starting branding file for one client (never overwrites).")
    ap.add_argument("--client", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    try:
        text = template(a.client)
        with open(out, "x", encoding="utf-8") as f:
            f.write(text)
        read_branding(out, a.client)  # the template itself must pass the reader
    except FileExistsError:
        sys.exit(f"Stopped: {out} already exists (it is never overwritten)")
    except (BrandingError, OSError) as e:
        sys.exit(f"Stopped: {e}")
    print(out)


if __name__ == "__main__":
    main()
