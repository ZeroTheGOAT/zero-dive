"""What is on screen: pixels, plus the real controls the system knows about.

Control reading runs in its own process. One frozen app can block such a call for seconds;
isolating it means ZeroDive can give up on time and restart the reader.
"""
from __future__ import annotations

import base64
import io
import multiprocessing as mp
import re
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .system import MAC, desktop

ROLES = {
    50012: "progress",
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link", 50006: "image",
    50007: "listitem", 50008: "list", 50009: "menu", 50011: "menuitem", 50013: "radio", 50015: "slider",
    50016: "spinner", 50018: "tabs", 50019: "tab", 50020: "text", 50023: "tree", 50024: "treeitem",
    50025: "custom", 50026: "group", 50028: "grid", 50029: "cell", 50030: "document", 50031: "button",
    50035: "header", 50036: "table",
}
ACTIONABLE = {"button", "checkbox", "combobox", "edit", "link", "listitem", "menuitem", "radio", "slider",
              "spinner", "tab", "treeitem", "cell", "document", "header"}


@dataclass
class Control:
    id: int
    role: str
    name: str
    rect: desktop.Rect
    value: str = ""
    state: str = ""          # "on", "off", "selected", "expanded", ...
    enabled: bool = True
    focused: bool = False
    auto_id: str = ""
    key: tuple = ()          # UI Automation runtime id: stays the same while the control exists
    hwnd: int = 0

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2

    def signature(self) -> tuple:
        # Focus is left out on purpose: a dead button still takes focus when clicked.
        return self.role, self.name, self.value, self.state, self.enabled


@dataclass
class Pane:
    """A part of the window that scrolls. How far it is, in percent; None: not that way, or not known."""
    rect: desktop.Rect
    down: float | None = None
    across: float | None = None
    ways: str = "vh"         # v: up and down, h: left and right


@dataclass
class Scene:
    window: desktop.Window | None
    controls: list[Control] = field(default_factory=list)
    truncated: bool = False
    readable: bool = True    # False when the app did not answer in time
    taken: float = 0.0
    panes: list[Pane] = field(default_factory=list)

    def by_id(self, cid: int) -> Control | None:
        return self.controls[cid - 1] if 0 < cid <= len(self.controls) else None

    @property
    def focused(self) -> Control | None:
        return next((c for c in self.controls if c.focused), None)

    def signature(self) -> tuple:
        win = (self.window.hwnd, self.window.title) if self.window else None
        return win, frozenset(c.signature() for c in self.controls)


# The buttons of the window itself. A Mac calls them "close button" and "full screen button".
_FRAME = re.compile(r"(?:(?:minimi[sz]e|maximi[sz]e|restore|close|zoom|(?:enter |exit )?full ?screen)(?: button)?|system|help|context help)", re.I)
_ADDRESS = re.compile(r"(?:[a-z][a-z0-9+.-]*:/|about:)", re.I)


def tells_nothing(scene: Scene) -> bool:
    """The system reports nothing inside this window: no button, no field, no words. Only a screenshot shows what is in it.
    A small dialog with two buttons does tell enough. The window's own buttons and title and the menu bar of a Mac do not count."""
    if not scene.readable:
        return True
    title = scene.window.title.strip() if scene.window else ""
    for c in scene.controls:
        if c.hwnd < 0 or _FRAME.fullmatch(c.name.strip()) or c.role == "document" and _ADDRESS.match(c.value):
            continue                         # the last one is a web page: the page itself, not something on it
        if c.role in ("edit", "document") or c.name and (c.role in ACTIONABLE or c.role == "text" and c.name.strip() != title):
            return False
    return True


def hides(scene: Scene) -> bool:
    """Does the window keep most of its controls to itself, as Blender and games do? Then a name that is not on the list may still be in the picture."""
    return tells_nothing(scene) or sum(c.role in ACTIONABLE and bool(c.name) for c in scene.controls) < 8


def labels(controls: list[Control]) -> dict[int, str]:
    """What stands next to each of several buttons that look the same: {id: "Oat milk"} for one of nine "Add to cart"."""
    groups: dict[tuple, list[Control]] = {}
    for c in controls:
        if c.role in ACTIONABLE and c.name and c.role not in ("document", "cell"):
            groups.setdefault((c.role, c.name), []).append(c)
    texts = [c for c in controls if c.name and len(c.name) < 200 and c.role in ("text", "link", "header", "listitem", "cell", "image", "group")][:400]
    out: dict[int, str] = {}
    for (_, name), same in groups.items():
        if not 1 < len(same) <= 80:
            continue
        near: dict[int, list] = {}
        for order, t in enumerate(texts):
            if t.name == name or any(c.rect[0] >= t.rect[0] and c.rect[1] >= t.rect[1] and c.rect[2] <= t.rect[2] and c.rect[3] <= t.rect[3] for c in same):
                continue                     # its own caption, or something around it
            gap = lambda c: max(t.rect[0] - c.rect[2], c.rect[0] - t.rect[2], 0) ** 2 + max(t.rect[1] - c.rect[3], c.rect[1] - t.rect[3], 0) ** 2
            closest = min(same, key=gap)
            near.setdefault(closest.id, []).append((gap(closest), order, t.name))
        for id_, found in near.items():
            words = [w for _, w in sorted((order, w) for _, order, w in sorted(found)[:2])]
            out[id_] = " ".join(dict.fromkeys(" ".join(words).split("\n")))[:80]
    return out


# --- reader process ---------------------------------------------------------------------------
_PROPS = (30000, 30001, 30003, 30005, 30008, 30010, 30011, 30019, 30022, 30045, 30047, 30050, 30053, 30055, 30057, 30058, 30070, 30079, 30086)


def _reader(conn) -> None:
    import comtypes.client
    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen import UIAutomationClient as U

    uia = comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation2)
    uia.ConnectionTimeout = uia.TransactionTimeout = 1500
    cache = uia.CreateCacheRequest()
    for prop in _PROPS:
        cache.AddProperty(prop)
    cache.TreeScope = 7
    cache.TreeFilter = uia.ControlViewCondition
    conn.send("ready")

    def get(el, prop, default=None):
        try:
            v = el.GetCachedPropertyValueEx(prop, True)
        except Exception:
            return default
        return default if v is None or not isinstance(v, (str, int, float, bool, tuple)) else v

    def walk(hwnd: int, limit: int, out: list, whole: bool = False) -> bool:
        """`whole`: also what is scrolled out of sight."""
        root = uia.ElementFromHandleBuildCache(hwnd, cache)
        stack, seen = [root], 0
        while stack:
            el = stack.pop()
            seen += 1
            if seen > limit:
                return True
            kids = el.GetCachedChildren()
            if kids:
                stack.extend(kids.GetElement(i) for i in range(kids.Length - 1, -1, -1))
            r = el.CachedBoundingRectangle
            if not whole and (r.right - r.left < 2 or r.bottom - r.top < 2 or el.CachedIsOffscreen):
                continue
            ways = ("v" if get(el, 30058) is True else "") + ("h" if get(el, 30057) is True else "")
            if ways and not whole:
                out.append(dict(role="pane", rect=(r.left, r.top, r.right, r.bottom), hwnd=hwnd, ways=ways,
                                down=get(el, 30055) if "v" in ways else None, across=get(el, 30053) if "h" in ways else None))
            role = ROLES.get(el.CachedControlType, "")
            if not role:
                continue
            toggle, sel, exp = get(el, 30086), get(el, 30079), get(el, 30070)
            state = {0: "off", 1: "on", 2: "mixed"}.get(toggle, "") if toggle is not None else ""
            if sel is True:
                state = (state + " selected").strip()
            if exp in (0, 1) and role in ("combobox", "menuitem", "treeitem", "button"):
                state = (state + (" expanded" if exp else " collapsed")).strip()
            value = "(password)" if get(el, 30019) else str(get(el, 30045, "") or "")
            if role == "progress" and "%" not in value and get(el, 30050):       # a bar, and how far it is
                value = f"{100 * (get(el, 30047) or 0) / get(el, 30050):.0f}%"
            out.append(dict(role=role, name=(el.CachedName or "").strip(), rect=(r.left, r.top, r.right, r.bottom),
                            value=value, state=state, enabled=bool(el.CachedIsEnabled),
                            focused=bool(el.CachedHasKeyboardFocus), auto_id=el.CachedAutomationId or "",
                            key=tuple(get(el, 30000, ()) or ()), hwnd=hwnd))
        return False

    def inside(key: tuple, spots: list) -> tuple | None:
        """The first of these points where this very control lies, or something in it."""
        up = uia.ControlViewWalker
        for x, y in spots:
            try:
                uia.ElementFromPoint(U.tagPOINT(x, y))      # Chrome first guesses by the boxes, and has looked it up a moment later
                time.sleep(0.03)
                el = uia.ElementFromPoint(U.tagPOINT(x, y))
                for _ in range(6):
                    if not el:
                        break
                    if tuple(el.GetRuntimeId() or ()) == key:
                        return x, y
                    el = up.GetParentElement(el)
            except Exception:
                continue
        return None

    from .passage import Finder
    finder = Finder(uia, U)
    while True:
        try:
            token, hwnds, limit, _ = conn.recv()
        except (EOFError, OSError):
            return
        if isinstance(limit, tuple) and limit[0] == "text":      # where some words stand, or what is selected
            try:
                conn.send((token, finder(hwnds, limit[1]), False, True))
            except Exception:
                conn.send((token, None, False, False))
            continue
        if isinstance(limit, tuple):             # not a list of controls, but where one of them can be clicked
            conn.send((token, inside(*limit), False, True))
            continue
        out: list = []
        truncated, ok = False, True
        for i, hwnd in enumerate(hwnds):
            try:
                truncated |= walk(hwnd, abs(limit), out, limit < 0)
            except Exception:
                ok = ok and i > 0  # only the main window failing makes the scene unreadable
        conn.send((token, out, truncated, ok))


class ControlReader:
    def __init__(self):
        self._token = 0
        self._start()

    def _start(self) -> None:
        if MAC:
            from .mac_reader import reader
        else:
            reader = _reader
        ctx = mp.get_context("spawn")
        self._conn, child = ctx.Pipe()
        self._proc = ctx.Process(target=reader, args=(child,), daemon=True)
        self._proc.start()
        child.close()
        self._ready = False
        self._busy_since = 0.0

    def close(self) -> None:
        self._proc.terminate()

    def _wait_ready(self) -> None:
        if not self._ready:
            if not self._conn.poll(20):
                raise RuntimeError("the control reader did not start")
            self._conn.recv()
            self._ready = True

    def read(self, hwnds: list[int], timeout: float = 0.6, limit: int = 1500):
        self._wait_ready()
        if MAC:
            timeout = max(timeout, 1.5)      # a Mac tells about its controls more slowly
        if self._busy_since:
            if time.perf_counter() - self._busy_since > 3:
                self._proc.terminate()
                self._start()
                self._wait_ready()
            else:
                while self._conn.poll(0):  # drain answers that arrived too late
                    if self._conn.recv()[0] == self._token:
                        self._busy_since = 0.0
                if self._busy_since:
                    return None
        self._token += 1
        self._conn.send((self._token, hwnds, limit, timeout))
        end = time.perf_counter() + timeout
        while (left := end - time.perf_counter()) > 0:
            if self._conn.poll(left):
                token, controls, truncated, ok = self._conn.recv()
                if token == self._token:
                    return controls, truncated, ok
        self._busy_since = time.perf_counter()
        return None


# --- pixels -----------------------------------------------------------------------------------
class Screen:
    """Keeps the newest frame. On a still screen a grab costs well under a millisecond."""

    def __init__(self):
        self._cam = None
        self._last: np.ndarray | None = None
        self.count = 0                           # new frames so far
        self.captured = 0.0                      # monotonic time of the pixels, unchanged on a cached grab
        self.pointer = None
        self._origin = (0, 0)
        self.shown: np.ndarray | None = None     # the pixels of the last screenshot for the model
        self.covered = lambda: []                # where our own bar is, in screen pixels
        import mss
        self._mss = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        if not MAC and len(self._mss.monitors) == 2:  # one real monitor: the fast path covers everything
            try:
                import dxcam
                self._cam = dxcam.create(output_color="RGB")
            except Exception:
                self._cam = None

    def frame(self) -> np.ndarray:
        if self._cam is not None:
            try:
                new = self._cam.grab()
                if new is not None:
                    self._last = new
                    self.count += 1
                    self.captured = time.perf_counter()
                if self._last is not None:
                    return self._last
            except Exception:
                self._cam = None  # display mode changed or the desktop was locked
        return self._capture()

    def _capture(self) -> np.ndarray:
        area = self._mss.monitors[0]
        self._origin = (area["left"], area["top"])
        shot = self._mss.grab(area)
        self._last = np.asarray(shot)[:, :, 2::-1].copy()
        self.count += 1
        self.captured = time.perf_counter()
        return self._last

    def crop(self, rect: desktop.Rect, fresh: bool = False) -> tuple[np.ndarray, desktop.Rect]:
        rect = (int(round(rect[0])), int(round(rect[1])), int(round(rect[2])), int(round(rect[3])))
        if MAC or self._cam is None:
            return self._part(rect)
        before = self.count
        img = self.frame()
        if fresh and before == self.count:
            # DXGI returns no frame on an idle desktop, but it can also stall
            # during a window switch. Verify with a direct grab for the model.
            self._last = None
            return self._part(rect)
        ox, oy = self._origin
        h, wd = img.shape[:2]
        l, t = max(rect[0] - ox, 0), max(rect[1] - oy, 0)
        r, b = min(rect[2] - ox, wd), min(rect[3] - oy, h)
        if r - l < 2 or b - t < 2:
            l, t, r, b = 0, 0, wd, h
        actual = (l + ox, t + oy, r + ox, b + oy)
        return self._blank(img[t:b, l:r], actual), actual

    def _blank(self, img: np.ndarray, rect: desktop.Rect) -> np.ndarray:
        """Grey out our own bar. Screen recorders see it, but ZeroDive must not read it or take its animation for a change."""
        copied = False
        for l, t, r, b in self.covered():
            l, t, r, b = int(round(l)), int(round(t)), int(round(r)), int(round(b))
            l, t = max(l - rect[0], 0), max(t - rect[1], 0)
            r, b = min(r - rect[0], img.shape[1]), min(b - rect[1], img.shape[0])
            if r > l and b > t:
                if not copied:
                    img, copied = img.copy(), True   # the kept frame stays as it was grabbed
                img[t:b, l:r] = 88
        return img

    def _part(self, rect: desktop.Rect) -> tuple[np.ndarray, desktop.Rect]:
        """Copy just the requested region when capturing directly with MSS."""
        x, y, wd, h = desktop.virtual_screen()
        l, t, r, b = max(rect[0], x), max(rect[1], y), min(rect[2], x + wd), min(rect[3], y + h)
        if r - l < 2 or b - t < 2:
            l, t, r, b = x, y, x + wd, y + h
        shot = self._mss.grab({"left": l, "top": t, "width": r - l, "height": b - t})
        self.count += 1
        self.captured = time.perf_counter()
        return self._blank(np.asarray(shot)[:, :, 2::-1].copy(), (l, t, r, b)), (l, t, r, b)

    def thumb(self, rect: desktop.Rect) -> np.ndarray:
        return thumbnail(self.crop(rect)[0])

    def jpeg(self, rect: desktop.Rect, max_edge: int = 1280, quality: int = 80, ring: tuple[int, int] | None = None,
             *, include: Callable[[desktop.Rect, np.ndarray], bool] | None = None) -> tuple[str, tuple[int, int], desktop.Rect]:
        """Check fresh, masked pixels before resizing. A rejected frame has no JPEG or model coordinates."""
        img, actual = self.crop(rect, fresh=True)
        if include is not None and not include(actual, img):
            self.pointer = self.shown = None
            return "", (0, 0), actual
        from PIL import Image
        self.pointer = desktop.cursor()
        self.shown = img
        im = Image.fromarray(img)
        if max(im.size) > max_edge:
            im.thumbnail((max_edge, max_edge), Image.Resampling.BILINEAR)
        if ring:
            from .pointing import mark
            im = mark(im, ((ring[0] - actual[0]) * im.width / (actual[2] - actual[0]), (ring[1] - actual[1]) * im.height / (actual[3] - actual[1])))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        return base64.b64encode(buf.getvalue()).decode(), im.size, actual


_HUES = {"red": ((0, 14), (345, 360)), "orange": ((14, 50),), "yellow": ((44, 70),), "green": ((75, 165),), "cyan": ((165, 200),),
         "blue": ((200, 260),), "purple": ((260, 300),), "pink": ((300, 345),)}


def nearest_dot(img: np.ndarray, colour: str, at: tuple[int, int], skip: list = (), reach: int = 300) -> tuple[int, int] | None:
    """The middle of the nearest small spot of a strong colour, in pixels of the picture. A model points tens of pixels beside it."""
    x0, y0 = max(at[0] - reach, 0), max(at[1] - reach, 0)
    part = img[y0:at[1] + reach, x0:at[0] + reach].astype(np.float32)
    if not part.size:
        return None
    high, low = part.max(axis=2), part.min(axis=2)
    spread = np.maximum(high - low, 1e-3)
    r, g, b = part[..., 0], part[..., 1], part[..., 2]
    if colour == "white":
        mask = low > 235
    elif colour == "black":
        mask = high < 40
    else:
        hue = np.where(high == r, (g - b) / spread % 6, np.where(high == g, (b - r) / spread + 2, (r - g) / spread + 4)) * 60
        mask = np.any([(hue >= a) & (hue <= z) for a, z in _HUES[colour]], axis=0) & (high > 140) & (spread > 0.6 * high)
    for l, t, r_, b_ in skip:                # buttons and small pictures may have the same colour
        mask[max(t - y0, 0):max(b_ - y0, 0), max(l - x0, 0):max(r_ - x0, 0)] = False
    ys, xs = np.nonzero(mask)
    order = np.argsort((xs + x0 - at[0]) ** 2 + (ys + y0 - at[1]) ** 2)
    done = np.zeros_like(mask)
    tries = 0
    for i in order:
        x, y = int(xs[i]), int(ys[i])
        if done[y, x]:
            continue
        tries += 1
        if tries > 60:
            break
        spot, todo = [], [(x, y)]
        done[y, x] = True
        while todo and len(spot) < 4000:
            cx, cy = todo.pop()
            spot.append((cx, cy))
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx] and not done[ny, nx]:
                    done[ny, nx] = True
                    todo.append((nx, ny))
        if len(spot) < 12:
            continue                         # a speck, or the edge of a letter
        wide, tall = (max(p[k] for p in spot) - min(p[k] for p in spot) + 1 for k in (0, 1))
        if max(wide, tall) <= 45:
            x, y = round(sum(p[0] for p in spot) / len(spot)), round(sum(p[1] for p in spot) / len(spot))
        elif len(spot) >= 4000 or len(spot) > 0.9 * wide * tall:
            continue                         # a plain area, not dots that touch
        return x + x0, y + y0
    return None


def shrink(jpeg: str, max_edge: int = 768) -> str:
    """Make a history image from the exact JPEG sent, including any pointer ring."""
    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(jpeg)))
    im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=75)
    return base64.b64encode(buf.getvalue()).decode()


def thumbnail(rgb: np.ndarray) -> np.ndarray:
    return rgb[::3, ::3].astype(np.int16)


def changed_fraction(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        return 1.0
    return float((np.abs(a - b).max(axis=2) > 24).mean())


def words_of(controls: list[Control]) -> str:
    """The words of a window, a line for each row."""
    rows: list[tuple[int, int, list[str]]] = []
    for c in controls:
        if not c.name or c.role in ("document", "group", "table", "grid", "tabs", "list") and len(c.name) > 60:
            continue
        words, top = re.sub(r"\s+", " ", c.name + (f" = {c.value}" if c.value and c.value != c.name and c.role != "link" else "")), (c.rect[1] + c.rect[3]) // 2
        if rows and abs(rows[-1][0] - top) < 6 and c.rect[3] > c.rect[1]:
            if words not in rows[-1][2] or c.rect[0] > rows[-1][1] + 3:
                rows[-1][2].append(words)
            rows[-1] = (rows[-1][0], max(rows[-1][1], c.rect[0]), rows[-1][2])
        else:
            rows.append((top, c.rect[0], [words]))
    lines = [" | ".join(r[2]) for r in rows]
    return "\n".join(x for n, x in enumerate(lines) if not n or x != lines[n - 1])


class Eyes:
    def __init__(self, screen: bool = True):
        # `screen=False`: only the control reader, for a background observer that never takes pictures.
        self.screen = Screen() if screen else None
        self.reader = ControlReader()

    def close(self) -> None:
        self.reader.close()

    def spot(self, c: Control) -> tuple[int, int] | None:
        """Where a link can be clicked. One that goes on in the next line has a box around both lines, and in the middle of that lies something else."""
        l, t, r, b = c.rect
        if MAC or not c.key or b - t < 24:
            return None
        ends = [c.center, (r - 6, t + 8), (l + 6, b - 8)]       # the end of its first line, the beginning of its last
        grid = [(l + (r - l) * x // 8, t + (b - t) * y // 6) for y in (1, 3, 5) for x in (1, 3, 5, 7)]
        got = self.reader.read([], 1.5, (c.key, ends + grid))
        return got[0] if got else None

    def passage(self, hwnds: list[int], timeout: float = 5.0, **ask) -> dict | None:
        """Where these words stand, letter by letter, see passage.Finder. None: this program does not tell."""
        got = None if MAC else self.reader.read(hwnds, timeout, ("text", ask))
        return got[0] if got else None

    def selected(self) -> str | None:
        """What is selected in the text that `passage` found last."""
        got = None if MAC else self.reader.read([], 1.5, ("text", {"what": "selected"}))
        return got[0] if got else None

    def whole(self, hwnd: int, most: int = 6000, patience: float = 4.0) -> list[Control]:
        """Everything in the window with a name, also what is scrolled out of sight. A Mac tells only about what is in sight."""
        got = self.reader.read([hwnd], patience, most if MAC else -most)
        self.cut = bool(got and got[1])      # there is more than `most`
        return [Control(id=n, **c) for n, c in enumerate((c for c in got[0] if c["role"] != "pane"), 1)] if got else []

    def scene(self, timeout: float = 0.6, hwnd: int = 0) -> Scene:
        """The window in front, or the given one."""
        hwnd = hwnd or desktop.foreground()
        if hwnd and desktop.pid_of(hwnd) in desktop.OWN_PIDS:  # ZeroDive's chat window: look at what is behind it
            hwnd = next((x.hwnd for x in desktop.windows()), 0)
        if not hwnd:
            return Scene(None, readable=False, taken=time.perf_counter())
        win = desktop.describe(hwnd)
        hwnds = [hwnd] + desktop.popups(win)
        got = self.reader.read(hwnds, timeout)
        now = time.perf_counter()
        if got is None:
            return Scene(win, readable=False, taken=now)
        raw, truncated, ok = got
        l, t, r, b = win.rect
        controls: list[Control] = []
        panes: list[Pane] = []
        for c in raw:
            cl, ct, cr, cb = c["rect"]
            if c["hwnd"] == hwnd:  # clip to the window; drop what is scrolled out of sight
                cl, ct, cr, cb = max(cl, l), max(ct, t), min(cr, r), min(cb, b)
                if cr - cl < 3 or cb - ct < 3:
                    continue
                c["rect"] = (cl, ct, cr, cb)
            if c["role"] == "pane":      # not for the model's list
                if c["hwnd"] == hwnd:
                    panes.append(Pane(c["rect"], c["down"], c["across"], c["ways"]))
                continue
            controls.append(Control(id=len(controls) + 1, **c))
        return Scene(win, controls, truncated, ok, now, panes)
