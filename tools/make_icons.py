"""Builds every app icon from assets/logo-source.jpg:  python tools/make_icons.py  (needs Pillow + numpy)."""
import os

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "assets")
SRC = Image.open(os.path.join(OUT, "logo-source.jpg")).convert("RGB")


def square(size):
    return SRC.resize((size, size), Image.LANCZOS)


def rounded(size, radius=0.225):
    big = square(size * 2).convert("RGBA")
    mask = Image.new("L", big.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, big.width - 1, big.height - 1],
                                           radius=int(big.width * radius), fill=255)
    big.putalpha(mask)
    return big.resize((size, size), Image.LANCZOS)


def maskable(size, scale=0.72):
    """Artwork shrunk into the safe zone; the background is extended from the image's own edges."""
    inner = int(size * scale)
    pad = (size - inner) // 2
    arr = np.asarray(square(inner))
    arr = np.pad(arr, ((pad, size - inner - pad), (pad, size - inner - pad), (0, 0)), mode="edge")
    return Image.fromarray(arr)


square(180).save(os.path.join(OUT, "icon-180.png"))
rounded(192).save(os.path.join(OUT, "icon-192.png"))
rounded(512).save(os.path.join(OUT, "icon-512.png"))
maskable(512).save(os.path.join(OUT, "icon-maskable-512.png"))
square(1024).save(os.path.join(OUT, "icon-1024-square.png"))
print("icons written to", os.path.abspath(OUT))
