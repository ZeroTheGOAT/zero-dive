"""The little of X11 that ZeroDive's own windows need. Tk has no Wayland version, so the bar and the drawings run through XWayland."""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p

lock = threading.RLock()


class _Visual(ctypes.Structure):
    _fields_ = [("visual", c_void_p), ("id", c_ulong), ("screen", c_int), ("depth", c_int), ("kind", c_int), ("red", c_ulong), ("green", c_ulong), ("blue", c_ulong),
                ("size", c_int), ("bits", c_int)]


class _Look(ctypes.Structure):
    _fields_ = [("pixmap", c_ulong), ("back", c_ulong), ("border_pixmap", c_ulong), ("border", c_ulong), ("bit_gravity", c_int), ("win_gravity", c_int), ("store", c_int),
                ("planes", c_ulong), ("pixel", c_ulong), ("under", c_int), ("events", c_long), ("not_on", c_long), ("override", c_int), ("colours", c_ulong), ("cursor", c_ulong)]


class _Size(ctypes.Structure):
    _fields_ = [("flags", c_long), ("x", c_int), ("y", c_int), ("w", c_int), ("h", c_int), ("rest", c_int * 9), ("gravity", c_int)]


class _Focus(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("sent", c_int), ("display", c_void_p), ("window", c_ulong), ("mode", c_int), ("detail", c_int),
                ("rest", c_long * 24)]


_x = _ext = None
_screen = None
_keep: list = []                     # callbacks that C still holds


def display():
    """One connection of our own, beside that of Tk."""
    global _x, _ext, _screen
    with lock:
        if _screen:
            return _screen
        _x, _ext = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXext.so.6")
        _x.XInitThreads()
        for name, gives, takes in (
                ("XOpenDisplay", c_void_p, [c_char_p]), ("XDefaultRootWindow", c_ulong, [c_void_p]),
                ("XDisplayWidth", c_int, [c_void_p, c_int]), ("XDisplayHeight", c_int, [c_void_p, c_int]), ("XInternAtom", c_ulong, [c_void_p, c_char_p, c_int]),
                ("XQueryTree", c_int, [c_void_p, c_ulong, POINTER(c_ulong), POINTER(c_ulong), POINTER(c_void_p), POINTER(c_uint)]), ("XFree", c_int, [c_void_p]),
                ("XMatchVisualInfo", c_int, [c_void_p, c_int, c_int, c_int, POINTER(_Visual)]), ("XCreateColormap", c_ulong, [c_void_p, c_ulong, c_void_p, c_int]),
                ("XCreateWindow", c_ulong, [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint, c_uint, c_int, c_uint, c_void_p, c_ulong, POINTER(_Look)]),
                ("XStoreName", c_int, [c_void_p, c_ulong, c_char_p]), ("XSetWMNormalHints", None, [c_void_p, c_ulong, POINTER(_Size)]),
                ("XChangeProperty", c_int, [c_void_p, c_ulong, c_ulong, c_ulong, c_int, c_int, c_void_p, c_int]),
                ("XCreateGC", c_void_p, [c_void_p, c_ulong, c_ulong, c_void_p]), ("XMapRaised", c_int, [c_void_p, c_ulong]), ("XUnmapWindow", c_int, [c_void_p, c_ulong]),
                ("XMoveWindow", c_int, [c_void_p, c_ulong, c_int, c_int]), ("XRaiseWindow", c_int, [c_void_p, c_ulong]),
                ("XCreateImage", c_void_p, [c_void_p, c_void_p, c_uint, c_int, c_int, c_void_p, c_uint, c_uint, c_int, c_int]),
                ("XPutImage", c_int, [c_void_p, c_ulong, c_void_p, c_void_p, c_int, c_int, c_int, c_int, c_uint, c_uint]),
                ("XSendEvent", c_int, [c_void_p, c_ulong, c_int, c_long, c_void_p]), ("XSync", c_int, [c_void_p, c_int]), ("XFlush", c_int, [c_void_p]), ("XSetErrorHandler", c_void_p, [c_void_p]),
                ("XCheckTypedWindowEvent", c_int, [c_void_p, c_ulong, c_int, c_void_p]), ("XPending", c_int, [c_void_p]), ("XNextEvent", c_int, [c_void_p, c_void_p])):
            f = getattr(_x, name)
            f.restype, f.argtypes = gives, takes
        _ext.XShapeCombineRectangles.argtypes = [c_void_p, c_ulong, c_int, c_int, c_int, c_void_p, c_int, c_int, c_int]
        found = _x.XOpenDisplay(None)
        if not found:
            raise RuntimeError("no X11 display: XWayland is not running")
        kind = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)
        before = []

        def wrong(on, event):
            """Xlib ends the whole program at an error, such as a window that has just gone. Those of Tk stay with Tk."""
            return before[0](on, event) if on != found and before else 0
        ours = kind(wrong)
        old = _x.XSetErrorHandler(ctypes.cast(ours, c_void_p))
        if old:
            before.append(kind(old))
        _keep.extend([ours, *before])
        _screen = found
        return found


def size() -> tuple[int, int]:
    """Of all screens together."""
    with lock:
        on = display()
        return _x.XDisplayWidth(on, 0), _x.XDisplayHeight(on, 0)


def lift(window: int) -> None:
    """Above the others, as far as GNOME lets a program decide that itself."""
    with lock:
        on = display()
        _x.XRaiseWindow(on, window)
        _x.XSync(on, 0)


def tell_focus(window: int) -> None:
    """Tell the program of this window once more that it has the keyboard."""
    with lock:
        on = display()
        event = _Focus(type=9, window=window, mode=0, detail=3)         # FocusIn, NotifyNormal, NotifyNonlinear
        _x.XSendEvent(on, window, 0, 0, byref(event))
        _x.XSync(on, 0)


def make_round(window: int, size: int) -> None:
    """Cut a square window to the disc in it."""
    rows, r = (ctypes.c_short * (4 * size))(), size / 2
    for y in range(size):
        half = (r * r - (y + 0.5 - r) ** 2) ** 0.5
        l = round(r - half)
        rows[4 * y:4 * y + 4] = [l, y, size - 2 * l, 1]
    with lock:
        on = display()
        _ext.XShapeCombineRectangles(on, window, 0, 0, 0, rows, size, 0, 0)
        _x.XSync(on, 0)


def top(window: int) -> int:
    """The outer window that a Tk window lives in."""
    with lock:
        on = display()
        root = _x.XDefaultRootWindow(on)
        while True:
            r, parent, kids, n = c_ulong(), c_ulong(), c_void_p(), c_uint()
            if not _x.XQueryTree(on, window, byref(r), byref(parent), byref(kids), byref(n)):
                return window
            if kids:
                _x.XFree(kids)
            if parent.value in (0, root):
                return window
            window = parent.value


class Sheet:
    """A window that shows a picture with see-through parts. `data`: 4 bytes for each point, as Cairo keeps them."""

    def __init__(self, title: str, x: int, y: int, width: int, height: int, data, above_all: bool):
        with lock:
            d = self.d = display()
            self.w, self.h, self.above_all = width, height, above_all
            root, found = _x.XDefaultRootWindow(d), _Visual()
            if not _x.XMatchVisualInfo(d, 0, 32, 4, byref(found)):
                raise RuntimeError("XWayland offers no see-through windows")
            look = _Look(back=0, border=0, events=1 << 15 | 1 << 17, override=int(above_all), colours=_x.XCreateColormap(d, root, found.visual, 0))
            # back pixel, border pixel, override, events, colours
            self.id = _x.XCreateWindow(d, root, x, y, width, height, 0, 32, 1, found.visual, 1 << 1 | 1 << 3 | 1 << 9 | 1 << 11 | 1 << 13, byref(look))
            _x.XStoreName(d, self.id, title.encode())
            _x.XSetWMNormalHints(d, self.id, byref(_Size(flags=1 | 4, x=x, y=y, w=width, h=height)))         # the place is meant as it is
            self._number(b"_NET_WM_WINDOW_TYPE", b"ATOM", _x.XInternAtom(d, b"_NET_WM_WINDOW_TYPE_DOCK", 0))
            _ext.XShapeCombineRectangles(d, self.id, 2, 0, 0, None, 0, 0, 0)          # no part of it takes the mouse
            self.gc = _x.XCreateGC(d, self.id, 0, None)
            self._data = (ctypes.c_char * (width * height * 4)).from_buffer(data)
            self.image = _x.XCreateImage(d, found.visual, 32, 2, 0, ctypes.addressof(self._data), width, height, 32, width * 4)
            _x.XSync(d, 0)

    def _number(self, name: bytes, kind: bytes, value: int) -> None:
        d = self.d
        _x.XChangeProperty(d, self.id, _x.XInternAtom(d, name, 0), _x.XInternAtom(d, kind, 0), 32, 0, byref(c_ulong(value)), 1)

    def move(self, x: int, y: int) -> None:
        with lock:
            _x.XMoveWindow(self.d, self.id, x, y)

    def put(self, l: int, t: int, r: int, b: int) -> None:
        """Show this part of the picture."""
        l, t, r, b = max(l, 0), max(t, 0), min(r, self.w), min(b, self.h)
        with lock:
            if r > l and b > t:
                _x.XPutImage(self.d, self.id, self.gc, self.image, l, t, l, t, r - l, b - t)
            _x.XFlush(self.d)

    def show(self, yes: bool) -> None:
        with lock:
            if not yes:
                _x.XUnmapWindow(self.d, self.id)
                _x.XSync(self.d, 0)
                return
            _x.XMapRaised(self.d, self.id)
            _x.XSync(self.d, 0)
            event, end = (c_long * 24)(), time.perf_counter() + 0.5
            while not _x.XCheckTypedWindowEvent(self.d, self.id, 19, event) and time.perf_counter() < end:       # what is painted before it is there is lost
                time.sleep(0.002)

    def pump(self) -> None:
        with lock:
            event = (c_long * 24)()
            while _x.XPending(self.d):
                _x.XNextEvent(self.d, event)
