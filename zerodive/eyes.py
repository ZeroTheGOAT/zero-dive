"""What is on screen: pixels, plus the real controls Windows knows about.

Control reading runs in its own process. One frozen app can block a UI Automation call for seconds;
isolating it means ZeroDive can give up on time and restart the reader.
"""
from __future__ import annotations

import base64
import io
import multiprocessing as mp
import time
from dataclasses import dataclass, field

import numpy as np

from . import win32

ROLES = {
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
    rect: win32.Rect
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
class Scene:
    window: win32.Window | None
    controls: list[Control] = field(default_factory=list)
    truncated: bool = False
    readable: bool = True    # False when the app did not answer in time
    taken: float = 0.0

    def by_id(self, cid: int) -> Control | None:
        return self.controls[cid - 1] if 0 < cid <= len(self.controls) else None

    @property
    def focused(self) -> Control | None:
        return next((c for c in self.controls if c.focused), None)

    def signature(self) -> tuple:
        win = (self.window.hwnd, self.window.title) if self.window else None
        return win, frozenset(c.signature() for c in self.controls)


# --- reader process ---------------------------------------------------------------------------
_PROPS = (30000, 30001, 30003, 30005, 30008, 30010, 30011, 30019, 30022, 30045, 30070, 30079, 30086)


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

    def walk(hwnd: int, limit: int, out: list) -> bool:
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
            if r.right - r.left < 2 or r.bottom - r.top < 2 or el.CachedIsOffscreen:
                continue
            role = ROLES.get(el.CachedControlType, "")
            if not role:
                continue
            toggle, sel, exp = get(el, 30086), get(el, 30079), get(el, 30070)
            state = {0: "off", 1: "on", 2: "mixed"}.get(toggle, "") if toggle is not None else ""
            if sel is True:
                state = (state + " selected").strip()
            if exp in (0, 1) and role in ("combobox", "menuitem", "treeitem", "button"):
                state = (state + (" expanded" if exp else " collapsed")).strip()
            out.append(dict(role=role, name=(el.CachedName or "").strip(), rect=(r.left, r.top, r.right, r.bottom),
                            value="(password)" if get(el, 30019) else str(get(el, 30045, "") or ""), state=state, enabled=bool(el.CachedIsEnabled),
                            focused=bool(el.CachedHasKeyboardFocus), auto_id=el.CachedAutomationId or "",
                            key=tuple(get(el, 30000, ()) or ()), hwnd=hwnd))
        return False

    while True:
        try:
            token, hwnds, limit = conn.recv()
        except (EOFError, OSError):
            return
        out: list = []
        truncated, ok = False, True
        for i, hwnd in enumerate(hwnds):
            try:
                truncated |= walk(hwnd, limit, out)
            except Exception:
                ok = ok and i > 0  # only the main window failing makes the scene unreadable
        conn.send((token, out, truncated, ok))


class ControlReader:
    def __init__(self):
        self._token = 0
        self._start()

    def _start(self) -> None:
        ctx = mp.get_context("spawn")
        self._conn, child = ctx.Pipe()
        self._proc = ctx.Process(target=_reader, args=(child,), daemon=True)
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
        self._conn.send((self._token, hwnds, limit))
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
        self._origin = (0, 0)
        import mss
        self._mss = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        if len(self._mss.monitors) == 2:  # one real monitor: the fast path covers everything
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
                if self._last is not None:
                    return self._last
            except Exception:
                self._cam = None  # display mode changed or the desktop was locked
        area = self._mss.monitors[0]
        self._origin = (area["left"], area["top"])
        shot = self._mss.grab(area)
        self._last = np.asarray(shot)[:, :, 2::-1].copy()
        return self._last

    def crop(self, rect: win32.Rect) -> tuple[np.ndarray, win32.Rect]:
        img = self.frame()
        ox, oy = self._origin
        h, wd = img.shape[:2]
        l, t = max(rect[0] - ox, 0), max(rect[1] - oy, 0)
        r, b = min(rect[2] - ox, wd), min(rect[3] - oy, h)
        if r - l < 2 or b - t < 2:
            l, t, r, b = 0, 0, wd, h
        return img[t:b, l:r], (l + ox, t + oy, r + ox, b + oy)

    def thumb(self, rect: win32.Rect) -> np.ndarray:
        return self.crop(rect)[0][::3, ::3].astype(np.int16)

    def jpeg(self, rect: win32.Rect, max_edge: int = 1280, quality: int = 80) -> tuple[str, tuple[int, int], win32.Rect]:
        from PIL import Image
        img, actual = self.crop(rect)
        im = Image.fromarray(img)
        if max(im.size) > max_edge:
            im.thumbnail((max_edge, max_edge), Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        return base64.b64encode(buf.getvalue()).decode(), im.size, actual


def changed_fraction(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        return 1.0
    return float((np.abs(a - b).max(axis=2) > 24).mean())


class Eyes:
    def __init__(self):
        self.screen = Screen()
        self.reader = ControlReader()

    def close(self) -> None:
        self.reader.close()

    def scene(self, timeout: float = 0.6, hwnd: int = 0) -> Scene:
        """The window in front, or the given one."""
        hwnd = hwnd or win32.foreground()
        if hwnd and win32.pid_of(hwnd) in win32.OWN_PIDS:  # ZeroDive's chat window: look at what is behind it
            hwnd = next((x.hwnd for x in win32.windows()), 0)
        if not hwnd:
            return Scene(None, readable=False, taken=time.perf_counter())
        win = win32.describe(hwnd)
        hwnds = [hwnd] + self._popups(win)
        got = self.reader.read(hwnds, timeout)
        now = time.perf_counter()
        if got is None:
            return Scene(win, readable=False, taken=now)
        raw, truncated, ok = got
        l, t, r, b = win.rect
        controls: list[Control] = []
        for c in raw:
            cl, ct, cr, cb = c["rect"]
            if c["hwnd"] == hwnd:  # clip to the window; drop what is scrolled out of sight
                cl, ct, cr, cb = max(cl, l), max(ct, t), min(cr, r), min(cb, b)
                if cr - cl < 3 or cb - ct < 3:
                    continue
                c["rect"] = (cl, ct, cr, cb)
            controls.append(Control(id=len(controls) + 1, **c))
        return Scene(win, controls, truncated, ok, now)

    @staticmethod
    def _popups(win: win32.Window) -> list[int]:
        """Menus and dropdowns are separate windows that sit above their app."""
        out = []
        for hwnd in win32.above(win.hwnd):
            if win32.pid_of(hwnd) == win.pid or win32.class_name(hwnd) in ("#32768", "Xaml_WindowedPopupClass"):
                out.append(hwnd)
        return out[:3]
