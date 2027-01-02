"""The transparent canvas of ink.py on Linux, painted with Cairo and Pango."""
from __future__ import annotations

import math
from pathlib import Path

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

from . import ink, linux, linux_x11  # noqa: E402
from .ink import Point, Rect  # noqa: E402

FONT = "Ubuntu Sans, Adwaita Sans, Cantarell, sans-serif"


class Canvas(ink.Shapes):
    """A transparent picture, shown through a window that lets every click through."""

    def __init__(self, x: int, y: int, width: int, height: int):
        self.x, self.y, self.w, self.h = x, y, width, height
        self._data = bytearray(width * height * 4)
        self.surface = cairo.ImageSurface.create_for_data(self._data, cairo.FORMAT_ARGB32, width, height, width * 4)
        self.on = cairo.Context(self.surface)
        self.on.set_line_cap(cairo.LINE_CAP_ROUND)
        self.on.set_line_join(cairo.LINE_JOIN_ROUND)
        # Drawings for the whole screen lie above everything. The bar's own shape does not, because its parts lie on top of it.
        whole = width >= linux.screen_size()[0]
        # One line short of the whole screen: GNOME hides its panel for a window that fills it.
        self.sheet = linux_x11.Sheet(linux.INK, x, y, width, height - whole, self._data, above_all=whole)
        self.hwnd = linux.OWN + self.sheet.id
        linux.GHOSTS.add(self.hwnd)
        linux.hide_from_capture(self.hwnd)
        self._new = self._old = None         # what is painted now, and what the window still shows
        self._at = x, y

    def _touch(self, l: float, t: float, r: float, b: float) -> None:
        l, t, r, b = math.floor(l) - 2, math.floor(t) - 2, math.ceil(r) + 2, math.ceil(b) + 2
        n = self._new
        self._new = (min(n[0], l), min(n[1], t), max(n[2], r), max(n[3], b)) if n else (l, t, r, b)

    def clear(self) -> None:
        if self._new:
            l, t, r, b = self._new
            self.on.save()
            self.on.set_operator(cairo.OPERATOR_CLEAR)
            self.on.rectangle(l, t, r - l, b - t)
            self.on.fill()
            self.on.restore()
            o = self._old
            self._old = (min(o[0], l), min(o[1], t), max(o[2], r), max(o[3], b)) if o else self._new
        self._new = None

    def show(self) -> None:
        self.surface.flush()
        if (self.x, self.y) != self._at:
            self._at = self.x, self.y
            self.sheet.move(self.x, self.y)
        both = [a for a in (self._old, self._new) if a]
        if both:
            self.sheet.put(min(a[0] for a in both), min(a[1] for a in both), max(a[2] for a in both), max(a[3] for a in both))
        self._old = None

    def visible(self, yes: bool) -> None:
        self.sheet.show(yes)
        if yes:
            self.surface.flush()
            self.sheet.put(0, 0, self.sheet.w, self.sheet.h)

    def pump(self) -> None:
        self.sheet.pump()

    def _colour(self, colour: int, alpha: float) -> None:
        self.on.set_source_rgba((colour >> 16 & 255) / 255, (colour >> 8 & 255) / 255, (colour & 255) / 255, alpha / 255)

    def line(self, points: list[Point], colour: int, width: float, alpha: int = 255) -> None:
        if len(points) < 2:
            return
        self._colour(colour, alpha)
        self.on.set_line_width(width)
        self.on.new_path()
        for x, y in points:
            self.on.line_to(x - self.x, y - self.y)
        self.on.stroke()
        xs, ys, half = [p[0] - self.x for p in points], [p[1] - self.y for p in points], width / 2
        self._touch(min(xs) - half, min(ys) - half, max(xs) + half, max(ys) + half)

    def fill(self, rect: Rect, colour: int, alpha: int, radius: float = 0) -> None:
        l, t, r, b = rect[0] - self.x, rect[1] - self.y, rect[2] - self.x, rect[3] - self.y
        if r <= l or b <= t:
            return
        k = min(max(radius, 0), (r - l) / 2, (b - t) / 2)
        self._colour(colour, alpha)
        self.on.new_path()
        for x, y, begin in ((r - k, t + k, -0.5), (r - k, b - k, 0), (l + k, b - k, 0.5), (l + k, t + k, 1)):
            self.on.arc(x, y, k, begin * math.pi, (begin + 0.5) * math.pi)
        self.on.close_path()
        self.on.fill()
        self._touch(l, t, r, b)

    def _text(self, text: str, size: int, wide: float):
        made = PangoCairo.create_layout(self.on)
        font = Pango.FontDescription(FONT)
        font.set_weight(Pango.Weight.SEMIBOLD)
        font.set_absolute_size(size * Pango.SCALE)
        made.set_font_description(font)
        made.set_width(round(wide * Pango.SCALE))
        made.set_wrap(Pango.WrapMode.WORD_CHAR)
        made.set_text(text, -1)
        return made

    def measure(self, text: str, size: int, wide: float) -> tuple[int, int]:
        box = self._text(text, size, wide).get_pixel_extents()[1]
        return box.width + 2, box.height

    def words(self, text: str, x: float, y: float, size: int, wide: float, colour: int, alpha: float = 1.0) -> None:
        made = self._text(text, size, wide)
        x, y = x - self.x, y - self.y
        self._colour(colour, 255 * alpha)
        self.on.move_to(x, y)
        PangoCairo.show_layout(self.on, made)
        box = made.get_pixel_extents()[1]
        self._touch(x - size / 4, y - size / 4, x + box.width + size / 4, y + box.height + size / 4)

    def outlined(self, text: str, x: float, y: float, size: int, wide: float, colour: int, alpha: float = 1.0) -> None:
        """Words written straight on the screen, with a dark edge instead of a plate behind them."""
        made = self._text(text, size, wide)
        self._colour(0xFFFFFF if colour == ink.COLOURS["black"] else 0x101114, 200 * alpha)
        self.on.set_line_width(size * 0.16)
        self.on.move_to(x - self.x, y - self.y)
        PangoCairo.layout_path(self.on, made)
        self.on.stroke()
        self.words(text, x, y, size, wide, colour, alpha)


def symbol(name: str, size: int, colour: str):
    """One of GNOME's own signs, such as "window-close", as a picture for Tk."""
    from PIL import Image
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    big = 4
    found = next(iter(Path("/usr/share/icons/Adwaita/symbolic").rglob(name + "-symbolic.svg")), None)
    shape = None
    if found:
        made = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(found), size * big, size * big, True)
        if made.get_has_alpha():
            shape = Image.frombytes("RGBA", (made.get_width(), made.get_height()), bytes(made.get_pixels()), "raw", "RGBA", made.get_rowstride()).getchannel("A")
    if shape is None:                # another desktop without these pictures
        shape = Image.new("L", (size * big, size * big), 0)
        shape.paste(255, (size, size, size * 3, size * 3))
    out = Image.new("RGBA", shape.size, colour)
    out.putalpha(shape)
    return out.resize((max(1, shape.width // big), max(1, shape.height // big)), Image.Resampling.LANCZOS)
