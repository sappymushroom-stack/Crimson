"""Draws Crimson's app icon (a red reactor ring on black, like the dashboard) and saves a macOS .icns.

    .venv/bin/python scripts/make_icon.py OUT.icns
"""
import math
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024
RED, HOT, DEEP = (224, 22, 43), (255, 70, 85), (90, 8, 18)


def ring(d, r, width, color, start=0, end=360):
    c = S / 2
    d.arc([c - r, c - r, c + r, c + r], start, end, fill=color, width=width)


def draw():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # rounded-square tile, as macOS icons are, with a dark red-black gradient
    tile = Image.new("RGBA", (S, S))
    td = ImageDraw.Draw(tile)
    for y in range(S):
        t = y / S
        td.line([(0, y), (S, y)], fill=(int(26 - 16 * t), int(6 - 4 * t), int(10 - 6 * t), 255))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([90, 90, S - 90, S - 90], radius=190, fill=255)
    img.paste(tile, (0, 0), mask)

    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    c = S / 2
    g.ellipse([c - 150, c - 150, c + 150, c + 150], fill=RED + (150,))
    ring(g, 300, 22, RED + (200,))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(45)))

    d = ImageDraw.Draw(img)
    for i in range(0, 360, 12):                          # outer dashed ring
        ring(d, 360, 6, RED + (150,), i, i + 6)
    for a, b in ((-60, 40), (70, 150), (180, 260), (285, 300)):   # broken middle ring
        ring(d, 300, 22, HOT, a, b)
    for i in range(60):                                  # tick marks
        a = math.radians(i * 6)
        r1, r2 = 228, 246 if i % 5 else 262
        d.line([(c + r1 * math.cos(a), c + r1 * math.sin(a)), (c + r2 * math.cos(a), c + r2 * math.sin(a))],
               fill=RED + (170,), width=5)
    d.ellipse([c - 150, c - 150, c + 150, c + 150], fill=DEEP + (255,), outline=HOT, width=14)   # core
    d.ellipse([c - 70, c - 70, c + 70, c + 70], fill=(255, 120, 130, 255))
    return img


def main(out):
    big = draw()
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "crimson.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            big.resize((size, size), Image.LANCZOS).save(iconset / f"icon_{size}x{size}.png")
            big.resize((size * 2, size * 2), Image.LANCZOS).save(iconset / f"icon_{size}x{size}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", out], check=True)
    big.resize((256, 256), Image.LANCZOS).save(Path(out).with_suffix(".png"))


if __name__ == "__main__":
    main(sys.argv[1])
