"""Turn the supplied lobby photo (already blurred) into the home page's background images.

    uv run --with pillow python ui/tools/make_lobby.py "path/to/Dreamy Teal Healthcare Lobby.png"

Writes web/lobby.webp (desktop, 1600 px wide) and web/lobby-sm.webp (phones, 800 px wide). The photo is
soft by design, so it compresses to a few tens of KB; the original PNG was 1.5 MB. The site only ships the
WebP files; Pillow is needed just to run this.
"""

import sys
from pathlib import Path

from PIL import Image

WEB = Path(__file__).resolve().parents[2] / "web"
SIZES = {"lobby.webp": (1600, 84), "lobby-sm.webp": (800, 82)}  # name: (width, quality)


def main(src: str) -> None:
    im = Image.open(src).convert("RGB")
    for name, (width, quality) in SIZES.items():
        out = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        path = WEB / name
        out.save(path, "WEBP", quality=quality, method=6)
        print(f"{path} {out.width}x{out.height}, {path.stat().st_size} bytes")


if __name__ == "__main__":
    main(sys.argv[1])
