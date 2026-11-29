"""Write made-up branding files and logos for the three demo clients (Step 12).

    python tools/make_demo_branding.py     -> data/demo/branding/<short>.toml and data/demo/branding/logos/*.png
                                              (never overwrites)

The logos are plain coloured shapes with initials drawn by Pillow: no real company's logo. The provider is a
made-up "Northbeam IT Services". Each client has its own two colours; Lindenquell uses the compact layout so both
layouts show in the demo reports. tools/build_demo_reports.py --branding uses these files.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from servicebrief.branding import read_branding  # noqa: E402
from tools.make_demo_sla import SHORT  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "data" / "demo" / "branding"
PROVIDER = ("Northbeam IT Services", "NB", "#2F5D50")
LOOKS = {  # short name: (display name, initials, main colour, second colour, template)
    "veltora": ("Veltora", "VM", "#1F4E79", "#C55A11", "standard"),
    "lindenquell": ("Lindenquell", "LV", "#2E6B3A", "#8C4A9E", "compact"),
    "brisenwerk": ("Brisenwerk", "BI", "#7A1F3D", "#2A6F97", "standard"),
}


def draw_logo(path: Path, initials: str, colour: str, shape: str) -> None:
    im = Image.new("RGBA", (320, 160), (255, 255, 255, 0))
    d = ImageDraw.Draw(im)
    if shape == "round":
        d.ellipse((10, 10, 150, 150), fill=colour)
    else:
        d.rounded_rectangle((10, 10, 150, 150), radius=24, fill=colour)
    d.rectangle((170, 60, 310, 100), fill=colour)
    font = ImageFont.load_default(size=56)
    d.text((80, 80), initials, fill="white", font=font, anchor="mm")
    im.save(path, "PNG")


def toml_text(client: str, short: str) -> str:
    display, _, main, second, layout = LOOKS[short]
    return (f"# Made-up branding for a demo client (tools/make_demo_branding.py).\n"
            f'client = "{client}"\n'
            f'display_name = "{display}"\n'
            f'provider_name = "{PROVIDER[0]}"\n'
            f'logo = "logos/{short}.png"\n'
            f'provider_logo = "logos/northbeam.png"\n'
            f'main_colour = "{main}"\n'
            f'second_colour = "{second}"\n'
            f'template = "{layout}"\n')


def main(argv=None) -> int:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    (OUT / "logos").mkdir(parents=True, exist_ok=True)
    made = []
    wanted = {OUT / "logos" / "northbeam.png": (PROVIDER[1], PROVIDER[2], "round")}
    for client, short in SHORT.items():
        wanted[OUT / "logos" / f"{short}.png"] = (LOOKS[short][1], LOOKS[short][2], "square")
    for path, (initials, colour, shape) in wanted.items():
        if path.exists():
            print(f"kept {path.name} (exists)")
            continue
        draw_logo(path, initials, colour, shape)
        made.append(path)
    for client, short in SHORT.items():
        path = OUT / f"{short}.toml"
        if path.exists():
            print(f"kept {path.name} (exists)")
            continue
        path.write_text(toml_text(client, short), encoding="utf-8")
        made.append(path)
    for client, short in SHORT.items():  # every file must pass the reader
        read_branding(OUT / f"{short}.toml", client, work_dir=OUT.parents[2] / "out" / "demo_branding_check")
    for p in made:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
