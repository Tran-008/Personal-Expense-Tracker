"""Draws the app icons (run once: python tools/make_icons.py). Needs Pillow."""
import os
from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
INDIGO, WHITE = (79, 70, 229), (255, 255, 255)


def draw(size, rounded=True):
    s = size * 4  # draw big, then shrink for smooth edges
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22) if rounded else 0, fill=INDIGO)
    # three rising bars + a coin: simple "spending chart" mark
    bw, gap, base = s * 0.15, s * 0.07, s * 0.74
    x0 = s * 0.5 - (3 * bw + 2 * gap) / 2
    for i, h in enumerate((0.20, 0.34, 0.48)):
        x = x0 + i * (bw + gap)
        d.rounded_rectangle([x, base - s * h, x + bw, base], radius=int(bw * 0.3), fill=WHITE)
    r = s * 0.075
    cx, cy = s * 0.5 + (3 * bw + 2 * gap) / 2 - r * 0.2, s * 0.2
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(253, 224, 71))
    return img.resize((size, size), Image.LANCZOS)


os.makedirs(OUT, exist_ok=True)
for size in (180, 192, 512):
    draw(size).save(os.path.join(OUT, f"icon-{size}.png"))
draw(512, rounded=False).save(os.path.join(OUT, "icon-maskable-512.png"))
draw(1024, rounded=False).convert("RGB").save(os.path.join(OUT, "..", "ios", "icon.png"))  # iPhone: square, no transparency
print("icons written to", os.path.abspath(OUT))
