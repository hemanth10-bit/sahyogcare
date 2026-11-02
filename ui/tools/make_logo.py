"""Turn the supplied logo (a flat one-colour mark on a white background) into the header asset web/logo.png.

    uv run --with pillow python ui/tools/make_logo.py "path/to/Sahyog Healthcare Logo.png"

- Crops the empty margin, scales to a 3x header height (the header shows it 36 px tall), keeps file size small.
- Replaces the white background with transparency, keeping the exact brand colour, so it sits on the light
  and the dark theme without a white box. Edges stay smooth because each pixel's transparency is recovered
  from how far it is from white (p = 255 - a * (255 - brand)).
Pillow is only needed to run this; the site itself ships just the PNG.
"""

import sys
from collections import Counter
from pathlib import Path

from PIL import Image

OUT = Path(__file__).resolve().parents[2] / "web" / "logo.png"
HEIGHT = 108  # 3x the 36 px header height


def main(src: str) -> None:
    im = Image.open(src).convert("RGB")
    pixels = im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()  # Pillow 13+ renamed it
    counts = Counter(pixels)
    brand = next(c for c, _ in counts.most_common(60) if sum(c) < 450)  # the most common clearly-not-white colour
    px = im.load()
    w, h = im.size
    rgba = Image.new("RGBA", (w, h))
    out = rgba.load()
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            # three estimates of "how much brand colour is here"; use the ones that can tell (brand channel < 255)
            est = [(255 - p) / (255 - c) for p, c in zip((r, g, b), brand, strict=True) if 255 - c > 40]
            a = sum(est) / len(est)
            a = 0.0 if a < 0.06 else 1.0 if a > 0.94 else a  # clean up scanner noise near white and near solid
            out[x, y] = (*brand, round(a * 255))
    box = rgba.getchannel("A").point(lambda v: 255 if v > 26 else 0).getbbox()
    pad = round((box[3] - box[1]) * 0.03)
    rgba = rgba.crop((box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad))
    width = round(rgba.width * HEIGHT / rgba.height)
    rgba = rgba.resize((width, HEIGHT), Image.LANCZOS)
    rgba.save(OUT, optimize=True)
    print(f"brand colour #%02x%02x%02x -> {OUT} {width}x{HEIGHT}, {OUT.stat().st_size} bytes" % brand)


if __name__ == "__main__":
    main(sys.argv[1])
