"""The transparent canvas of ink.py on a Mac, painted with Core Graphics."""
from __future__ import annotations

import ctypes
import math

import AppKit
import Quartz as Q

from . import ink, mac
from .ink import Point, Rect


class Canvas(ink.Shapes):
    """A transparent picture the size of the screen, shown through a window that lets every click through."""

    def __init__(self, x: int, y: int, width: int, height: int):
        self.x, self.y, self.w, self.h = x, y, width, height
        app = AppKit.NSApplication.sharedApplication()
        if app.activationPolicy() == AppKit.NSApplicationActivationPolicyProhibited:
            app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
        self.fine = 2 if any(s.backingScaleFactor() > 1 for s in AppKit.NSScreen.screens()) else 1       # pixels in a point
        self.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (width, height)), AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False)
        self.window.setReleasedWhenClosed_(False)
        self.window.setOpaque_(False)
        self.window.setBackgroundColor_(AppKit.NSColor.clearColor())
        self.window.setIgnoresMouseEvents_(True)
        self.window.setTitle_("ZeroDive ink")
        mac.float_above(self.window, AppKit.NSStatusWindowLevel)
        view = self.window.contentView()
        view.setWantsLayer_(True)
        self.layer = view.layer()
        self.layer.setContentsGravity_("topLeft")
        self.layer.setContentsScale_(self.fine)
        self.hwnd = self.window.windowNumber()
        mac.GHOSTS.add(self.hwnd)

        self.space = Q.CGColorSpaceCreateDeviceRGB()
        self.on = Q.CGBitmapContextCreate(None, width * self.fine, height * self.fine, 8, 0, self.space,
                                          Q.kCGImageAlphaPremultipliedFirst | Q.kCGBitmapByteOrder32Little)
        Q.CGContextScaleCTM(self.on, self.fine, self.fine)
        Q.CGContextTranslateCTM(self.on, 0, height)              # from the top left, as everywhere in ZeroDive
        Q.CGContextScaleCTM(self.on, 1, -1)
        Q.CGContextSetLineCap(self.on, Q.kCGLineCapRound)
        Q.CGContextSetLineJoin(self.on, Q.kCGLineJoinRound)
        self.paper = AppKit.NSGraphicsContext.graphicsContextWithCGContext_flipped_(self.on, True)

    def clear(self) -> None:
        Q.CGContextClearRect(self.on, ((0, 0), (self.w, self.h)))

    def _place(self) -> None:
        high = AppKit.NSScreen.screens()[0].frame().size.height
        self.window.setFrame_display_(((self.x, high - self.y - self.h), (self.w, self.h)), False)

    def move(self, x: int, y: int) -> None:
        """Put the picture somewhere else. show() places the window at self.x, self.y."""
        self.x, self.y = int(x), int(y)

    def show(self) -> None:
        Q.CATransaction.begin()
        Q.CATransaction.setDisableActions_(True)
        self._place()
        self.layer.setContents_(Q.CGBitmapContextCreateImage(self.on))
        Q.CATransaction.commit()
        Q.CATransaction.flush()

    def visible(self, yes: bool) -> None:
        if yes:
            self._place()
            self.window.orderFrontRegardless()
        else:
            self.window.orderOut_(None)

    def pump(self) -> None:
        app = AppKit.NSApplication.sharedApplication()
        while event := app.nextEventMatchingMask_untilDate_inMode_dequeue_(AppKit.NSEventMaskAny, None, AppKit.NSDefaultRunLoopMode, True):
            app.sendEvent_(event)

    def _colour(self, colour: int, alpha: int):
        return colour >> 16 & 255, colour >> 8 & 255, colour & 255, alpha

    def line(self, points: list[Point], colour: int, width: float, alpha: int = 255) -> None:
        if len(points) < 2:
            return
        r, g, b, a = (v / 255 for v in self._colour(colour, alpha))
        Q.CGContextSetRGBStrokeColor(self.on, r, g, b, a)
        Q.CGContextSetLineWidth(self.on, width)
        Q.CGContextBeginPath(self.on)
        for n, (x, y) in enumerate(points):
            (Q.CGContextAddLineToPoint if n else Q.CGContextMoveToPoint)(self.on, x - self.x, y - self.y)
        Q.CGContextStrokePath(self.on)

    def fill(self, rect: Rect, colour: int, alpha: int, radius: float = 0) -> None:
        r, g, b, a = (v / 255 for v in self._colour(colour, alpha))
        wide, high = rect[2] - rect[0], rect[3] - rect[1]
        if wide <= 0 or high <= 0:
            return
        radius = min(max(radius, 0), wide / 2, high / 2)
        Q.CGContextSetRGBFillColor(self.on, r, g, b, a)
        Q.CGContextBeginPath(self.on)
        Q.CGContextAddPath(self.on, Q.CGPathCreateWithRoundedRect(((rect[0] - self.x, rect[1] - self.y), (wide, high)), radius, radius, None))
        Q.CGContextFillPath(self.on)

    def _text(self, text: str, size: int, colour: int = 0xFFFFFF, alpha: float = 1.0, edge: float = 0):
        r, g, b, a = (v / 255 for v in self._colour(colour, 255 * alpha))
        paint = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, a)
        look = {AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_weight_(size, AppKit.NSFontWeightSemibold), AppKit.NSForegroundColorAttributeName: paint}
        if edge:                         # in percent of the size of the letters: only their outline
            look |= {AppKit.NSStrokeWidthAttributeName: edge, AppKit.NSStrokeColorAttributeName: paint}
        return AppKit.NSAttributedString.alloc().initWithString_attributes_(text, look)

    def measure(self, text: str, size: int, wide: float) -> tuple[int, int]:
        box = self._text(text, size).boundingRectWithSize_options_((wide, 4000), AppKit.NSStringDrawingUsesLineFragmentOrigin)
        return math.ceil(box.size.width) + 2, math.ceil(box.size.height)

    def _write(self, words, x: float, y: float, wide: float) -> None:
        before = AppKit.NSGraphicsContext.currentContext()
        AppKit.NSGraphicsContext.setCurrentContext_(self.paper)
        try:
            words.drawWithRect_options_(((x - self.x, y - self.y), (wide, 4000)), AppKit.NSStringDrawingUsesLineFragmentOrigin)
        finally:
            AppKit.NSGraphicsContext.setCurrentContext_(before)

    def words(self, text: str, x: float, y: float, size: int, wide: float, colour: int, alpha: float = 1.0) -> None:
        self._write(self._text(text, size, colour, alpha), x, y, wide)

    def outlined(self, text: str, x: float, y: float, size: int, wide: float, colour: int, alpha: float = 1.0) -> None:
        """Words written straight on the screen, with a dark edge instead of a plate behind them."""
        edge = 0xFFFFFF if colour == ink.COLOURS["black"] else 0x101114
        self._write(self._text(text, size, edge, alpha * 200 / 255, 16), x, y, wide)
        self._write(self._text(text, size, colour, alpha), x, y, wide)


def symbol(name: str, size: int, colour: str):
    """One of Apple's own signs, such as "mic", as a picture for Tk."""
    from PIL import Image
    big = 4
    image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    image = image.imageWithSymbolConfiguration_(AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size * big, AppKit.NSFontWeightMedium))
    wide, high = math.ceil(image.size().width), math.ceil(image.size().height)
    space = Q.CGColorSpaceCreateDeviceRGB()
    data = ctypes.create_string_buffer(wide * high * 4)
    on = Q.CGBitmapContextCreate(data, wide, high, 8, wide * 4, space, Q.kCGImageAlphaPremultipliedLast)
    before = AppKit.NSGraphicsContext.currentContext()
    AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithCGContext_flipped_(on, False))
    try:
        image.drawInRect_(((0, 0), (wide, high)))
    finally:
        AppKit.NSGraphicsContext.setCurrentContext_(before)
    shape = Image.frombytes("RGBA", (wide, high), data.raw).getchannel("A")
    out = Image.new("RGBA", (wide, high), colour)
    out.putalpha(shape)
    return out.resize((max(1, round(wide / big)), max(1, round(high / big))), Image.Resampling.LANCZOS)
