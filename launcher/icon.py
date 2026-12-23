"""Draws the ZeroDive logo: heavy geometric letters with slanted cuts, black on white.

Makes zerodive/zerodive.ico (both words, or only the Z where that would be too small to read) and launcher/logo.png.
"""
from pathlib import Path

from PIL import Image, ImageDraw

INK, PAPER = (26, 24, 25), (255, 255, 255)
K = 8                      # drawn this much larger, then scaled down for smooth edges
GAP = 7                    # between letters; a letter is 100 high


class Pen:
    def __init__(self, wide: float):
        self.wide = wide
        self.mask = Image.new("L", (round(wide * K), 100 * K), 0)
        self.d = ImageDraw.Draw(self.mask)

    def shape(self, *points, on=True):
        self.d.polygon([(x * K, y * K) for x, y in points], fill=255 if on else 0)

    def bar(self, l, t, r, b, radius, on=True):
        """A bar whose right end is round."""
        fill, q = 255 if on else 0, r - radius
        self.d.rectangle((l * K, t * K, q * K, b * K - 1), fill=fill)
        if b - t > 2 * radius:
            self.d.rectangle((q * K, (t + radius) * K, r * K - 1, (b - radius) * K), fill=fill)
        for top in (t, b - 2 * radius):
            self.d.ellipse(((r - 2 * radius) * K, top * K, r * K - 1, (top + 2 * radius) * K - 1), fill=fill)

    def ring(self, l, t, r, b, on=True):
        self.d.ellipse((l * K, t * K, r * K - 1, b * K - 1), fill=255 if on else 0)


def z():
    p = Pen(86)
    p.shape((0, 0), (86, 0), (86, 21), (39, 76), (86, 76), (86, 100), (0, 100), (0, 79), (47, 24), (0, 24))
    return p.mask


def e():
    p = Pen(72)
    p.shape((0, 0), (72, 0), (72, 24), (25, 24), (25, 38), (66, 38), (46, 62), (25, 62), (25, 76), (72, 76), (72, 100), (0, 100))
    return p.mask


def r():
    p = Pen(84)
    p.bar(0, 0, 81, 66, 33)
    p.bar(25, 24, 56, 42, 9, on=False)
    p.shape((25, 66), (25, 100), (0, 100), (0, 60), (25, 60))
    p.shape((29, 60), (60, 60), (84, 100), (53, 100))
    return p.mask


def o():
    p = Pen(100)
    p.ring(0, 0, 100, 100)
    p.ring(26, 26, 74, 74, on=False)
    return p.mask


def d():
    p = Pen(88)
    p.bar(0, 0, 88, 100, 50)
    p.bar(25, 24, 62, 76, 26, on=False)
    p.shape((0, 0), (25, 0), (25, 100), (0, 100))         # a straight stem beside the round hole
    return p.mask


def i():
    p = Pen(26)
    p.shape((0, 0), (26, 0), (26, 70), (0, 100))          # the slanted foot is the dive
    return p.mask


def v():
    p = Pen(96)
    p.shape((0, 0), (29, 0), (48, 58), (67, 0), (96, 0), (63, 100), (33, 100))
    return p.mask


def word(*letters) -> Image.Image:
    wide = sum(x.width for x in letters) + GAP * K * (len(letters) - 1)
    out, x = Image.new("L", (wide, 100 * K), 0), 0
    for letter in letters:
        out.paste(letter, (x, 0))
        x += letter.width + GAP * K
    return out


def fit(mask: Image.Image, wide: int) -> Image.Image:
    return mask.resize((wide, round(mask.height * wide / mask.width)), Image.Resampling.LANCZOS)


def tile(size: int) -> Image.Image:
    """The app icon."""
    n = 1024
    shape = Image.new("L", (n, n), 0)
    ImageDraw.Draw(shape).rounded_rectangle((16, 16, n - 17, n - 17), 215, fill=255)
    out = Image.new("RGBA", (n, n), (*PAPER, 0))
    out.paste((*PAPER, 255), mask=shape)
    if size >= 64:
        top, bottom, gap = fit(word(z(), e(), r(), o()), 780), fit(word(d(), i(), v(), e()), 780), 44
        y = (n - top.height - gap - bottom.height) // 2
        out.paste((*INK, 255), ((n - 780) // 2, y), top)
        out.paste((*INK, 255), ((n - 780) // 2, y + top.height + gap), bottom)
    else:
        mark = fit(z(), 560)
        out.paste((*INK, 255), ((n - mark.width) // 2, (n - mark.height) // 2), mark)
    return out.resize((size, size), Image.Resampling.LANCZOS)


def banner(wide: int = 1200) -> Image.Image:
    mask = fit(word(z(), e(), r(), o(), d(), i(), v(), e()), wide - 160)
    out = Image.new("RGB", (wide, mask.height + 160), PAPER)
    out.paste(INK, (80, 80), mask)
    return out


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    frames = [tile(s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    frames[-1].save(here.parent / "zerodive" / "zerodive.ico", append_images=frames[:-1], sizes=[f.size for f in frames])
    banner().save(here / "logo.png", optimize=True)
