"""Windows and the screen on a Mac: the same functions as win32.py.

Coordinates are the points macOS counts in, from the top left of the main display. A window is known by its window number.
An app that is in front without any window, such as the Finder, still has a menu bar: it is known by minus its process id,
and so is the Dock.
"""
from __future__ import annotations

import ctypes
import fcntl
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import AppKit
import ApplicationServices as AS
from ApplicationServices import AXUIElementPerformAction, AXUIElementSetAttributeValue
from Foundation import NSOperationQueue
import objc
import Quartz

from .window import Rect, Window

OWN_PIDS: set[int] = {os.getpid()}   # ZeroDive's own windows are never something to work on
GHOSTS: set[int] = set()             # own windows that let every click through
MENU_LEVEL = Quartz.CGWindowLevelForKey(Quartz.kCGPopUpMenuWindowLevelKey)      # 101
DOCK_LEVEL = Quartz.CGWindowLevelForKey(Quartz.kCGDockWindowLevelKey)           # 20
PATIENCE = 0.4                       # seconds a frozen app may take to answer one question

_hi = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")


class _PSN(ctypes.Structure):
    _fields_ = [("high", ctypes.c_uint32), ("low", ctypes.c_uint32)]


# The number of the window behind an accessibility element. Apple does not document it, but every window manager uses it.
_found: dict = {}
objc.loadBundleFunctions(objc.loadBundle("ApplicationServices", {}, bundle_path="/System/Library/Frameworks/ApplicationServices.framework"),
                         _found, [("_AXUIElementGetWindow", b"i^{__AXUIElement=}o^I")])
_window_of = _found.get("_AXUIElementGetWindow")


# --- accessibility ------------------------------------------------------------------------------
def attribute(element, name: str, default=None):
    error, value = AS.AXUIElementCopyAttributeValue(element, name, None)
    return default if error or value is None else value


def app_element(pid: int):
    app = AS.AXUIElementCreateApplication(pid)
    AS.AXUIElementSetMessagingTimeout(app, PATIENCE)
    return app


def box(element) -> Rect | None:
    """Where an element is."""
    frame = attribute(element, "AXFrame")
    if frame is not None:
        ok, r = AS.AXValueGetValue(frame, AS.kAXValueCGRectType, None)
        if ok:
            return _rect(r.origin.x, r.origin.y, r.size.width, r.size.height)
    place, size = attribute(element, "AXPosition"), attribute(element, "AXSize")
    if place is None or size is None:
        return None
    (_, p), (_, s) = AS.AXValueGetValue(place, AS.kAXValueCGPointType, None), AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
    return _rect(p.x, p.y, s.width, s.height)


def _rect(x: float, y: float, wide: float, high: float) -> Rect:
    return round(x), round(y), round(x + wide), round(y + high)


def number_of(element) -> int:
    if not _window_of:
        return 0
    error, number = _window_of(element, None)
    return 0 if error else number


_ax: dict[int, tuple[float, dict]] = {}


def ax_windows(pid: int, fresh: float = 0.5) -> dict[int, object]:
    """The real windows of an app, minimized ones and those on other desktops too: {number: element}."""
    known = _ax.get(pid)
    if known and time.perf_counter() - known[0] < fresh:
        return known[1]
    found = {}
    for element in attribute(app_element(pid), "AXWindows", ()):
        number = number_of(element)
        if number:
            AS.AXUIElementSetMessagingTimeout(element, PATIENCE)
            found[number] = element
    _ax[pid] = time.perf_counter(), found
    return found


def element(hwnd: int):
    """The accessibility element of a window, or of an app for a negative number."""
    if hwnd < 0:
        return app_element(-hwnd)
    pid = pid_of(hwnd)
    if not pid:
        return None
    return ax_windows(pid).get(hwnd) or ax_windows(pid, 0).get(hwnd)


# --- the list of windows ------------------------------------------------------------------------
@dataclass(frozen=True)
class _Shown:
    number: int
    pid: int
    name: str
    layer: int
    rect: Rect
    visible: bool


def _info(option: int, number: int = 0) -> list[_Shown]:
    out = []
    for w in Quartz.CGWindowListCopyWindowInfo(option, number) or ():
        b = w.get("kCGWindowBounds") or {}
        out.append(_Shown(int(w["kCGWindowNumber"]), int(w["kCGWindowOwnerPID"]), str(w.get("kCGWindowName") or ""), int(w.get("kCGWindowLayer", 0)),
                          _rect(b.get("X", 0), b.get("Y", 0), b.get("Width", 0), b.get("Height", 0)), float(w.get("kCGWindowAlpha", 1)) > 0.02))
    return out


_seen: tuple[float, list[_Shown]] = (0.0, [])


def _on_screen(fresh: float = 0.015) -> list[_Shown]:
    """What is on this desktop, front to back."""
    global _seen
    if time.perf_counter() - _seen[0] > fresh:
        found = _info(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements)
        _seen = time.perf_counter(), found
    return _seen[1]


def _one(hwnd: int) -> _Shown | None:
    if hwnd <= 0:
        return None
    # Asked for one window alone, macOS says nothing about it while it is minimized, so look through all of them.
    return (next((w for w in _on_screen() if w.number == hwnd), None)
            or next((w for w in _info(Quartz.kCGWindowListOptionAll) if w.number == hwnd), None))


def _big(w: _Shown) -> bool:
    return w.visible and w.rect[2] - w.rect[0] >= 60 and w.rect[3] - w.rect[1] >= 30


def title(hwnd: int) -> str:
    if hwnd < 0:
        return exe_of(-hwnd)
    w = _one(hwnd)
    if not w:
        return ""
    name = w.name
    if not name:                     # macOS hides the names until ZeroDive may record the screen
        found = element(hwnd)
        name = str(attribute(found, "AXTitle", "")) if found is not None else ""
    return name or exe_of(w.pid)


def class_name(hwnd: int) -> str:
    return _kind(pid_of(hwnd))


def pid_of(hwnd: int) -> int:
    if hwnd < 0:
        return -hwnd
    w = _one(hwnd)
    return w.pid if w else 0


_names: dict[int, str] = {}
_kinds: dict[int, str] = {}


def _app(pid: int):
    return AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)


def exe_of(pid: int) -> str:
    """The name of the app: "Google Chrome"."""
    if pid not in _names:
        app = _app(pid)
        if not app:
            return ""
        bundle = app.bundleURL()
        _names[pid] = Path(str(bundle.path())).stem if bundle else str(app.localizedName() or "")
    return _names[pid]


def _kind(pid: int) -> str:
    """Apps built on a web browser make their list of controls only once somebody asks, just as on Windows."""
    if pid not in _kinds:
        app, kind = _app(pid), ""
        bundle = app.bundleURL() if app else None
        if bundle:
            if "firefox" in str(app.bundleIdentifier() or "").lower():
                kind = "Mozilla"
            else:
                try:
                    parts = os.listdir(os.path.join(str(bundle.path()), "Contents", "Frameworks"))
                except OSError:
                    parts = []
                if any(re.match(r"(?:Electron|Chromium|Google Chrome|Microsoft Edge|Brave Browser|Vivaldi|Opera|Arc\w*|.*Browser.*) .*Framework\.framework$|Electron Framework", p)
                       for p in parts):
                    kind = "Chrome_WidgetWin"
        _kinds[pid] = kind
    return _kinds[pid]


def frame_rect(hwnd: int) -> Rect:
    if hwnd < 0:
        if hwnd == _dock[1]:
            return _dock_rect() or (0, 0, 0, 0)
        return (0, 0, *screen_size())
    w = _one(hwnd)
    return w.rect if w else (0, 0, 0, 0)


def describe(hwnd: int) -> Window:
    pid = pid_of(hwnd)
    return Window(hwnd, title(hwnd), _kind(pid), pid, exe_of(pid), frame_rect(hwnd))


def windows(titled_only: bool = True, minimized: bool = False) -> list[Window]:
    """The windows on this desktop, front to back. With minimized=True, also those in the Dock and on other desktops."""
    out, done = [], set()
    for w in _on_screen():
        if w.layer == 0 and _big(w) and w.pid not in OWN_PIDS:
            real = ax_windows(w.pid)
            if w.number in real or not real and w.name:
                done.add(w.number)
                out.append(describe(w.number))
    if minimized:
        pids = {w.pid: None for w in _info(Quartz.kCGWindowListOptionAll) if w.layer == 0 and _big(w) and w.pid not in OWN_PIDS}
        for pid in pids:
            out += [describe(n) for n in ax_windows(pid) if n not in done]
    return out


def popups(win: Window) -> list[int]:
    """An open menu is a window of its own."""
    return [w.number for w in _on_screen() if w.pid == win.pid and w.layer == MENU_LEVEL and _big(w)][:3]


def front_pid() -> int:
    psn, pid = _PSN(), ctypes.c_int32()
    if not _hi.GetFrontProcess(ctypes.byref(psn)) and not _hi.GetProcessPID(ctypes.byref(psn), ctypes.byref(pid)):
        return pid.value
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()       # this one can be late
    return app.processIdentifier() if app else 0


_own_front = 0


def foreground() -> int:
    global _own_front
    pid = front_pid()
    if not pid:
        return 0
    if pid == os.getpid():
        if threading.current_thread() is threading.main_thread():       # AppKit answers only there
            key = AppKit.NSApplication.sharedApplication().keyWindow()
            _own_front = key.windowNumber() if key and key.windowNumber() > 0 else 0
        return _own_front or -pid
    mine = [w.number for w in _on_screen() if w.pid == pid and 0 <= w.layer < DOCK_LEVEL and _big(w)]
    if mine:
        real = ax_windows(pid)
        if mine[0] not in real:
            real = ax_windows(pid, 0.1)
        return next((n for n in mine if n in real), 0 if real else mine[0]) or -pid
    return -pid


def last_input() -> int:
    """A number that is another one after every key press, by anyone."""
    return Quartz.CGEventSourceCounterForEventType(Quartz.kCGEventSourceStateCombinedSessionState, Quartz.kCGEventKeyDown)


def idle_seconds() -> float:
    return Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateCombinedSessionState, 0xFFFFFFFF)


def root_at(x: int, y: int) -> int:
    dock_asked = False
    if not _dock[1]:
        taskbar()
    for w in _on_screen():
        if w.number in GHOSTS or not w.visible:
            continue
        if w.layer < DOCK_LEVEL and not dock_asked:
            dock_asked = True
            if _inside(_dock_rect(10), x, y):
                return _dock[1]
        ours = w.pid in OWN_PIDS
        if (ours or 0 <= w.layer < DOCK_LEVEL or w.layer == MENU_LEVEL) and _inside(w.rect, x, y):
            return w.number
    if _inside(_dock_rect(10), x, y):
        return _dock[1]
    pid = front_pid()
    return -pid if pid else 0        # the menu bar, or the empty desktop


def _inside(rect: Rect | None, x: int, y: int) -> bool:
    return bool(rect) and rect[0] <= x < rect[2] and rect[1] <= y < rect[3]


def exists(hwnd: int) -> bool:
    if hwnd < 0:
        try:
            os.kill(-hwnd, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        return True
    # The system keeps some closed windows on its list of all windows; their app does not know them any more.
    return any(w.number == hwnd for w in _on_screen()) or element(hwnd) is not None


def shown(hwnd: int) -> bool:
    """Still open. A closed window can stay on the system's list, but not on that of its app."""
    if hwnd < 0:
        return exists(hwnd)
    w = _one(hwnd)
    return bool(w) and (hwnd in ax_windows(w.pid, 0) or not _ax[w.pid][1] and any(x.number == hwnd for x in _on_screen(0)))


def minimized(hwnd: int) -> bool:
    if hwnd <= 0 or any(w.number == hwnd for w in _on_screen()):
        return False
    found = element(hwnd)
    return found is not None and bool(attribute(found, "AXMinimized", False))


def maximized(hwnd: int) -> bool:
    if hwnd <= 0:
        return False
    if attribute(element(hwnd), "AXFullScreen", False):
        return True
    l, t, r, b = frame_rect(hwnd)
    sl, st, sr, sb = monitor_rect((l + r) // 2, (t + b) // 2)
    return r - l >= sr - sl - 30 and b - t >= sb - st - 30


def _set(target, name: str, value) -> bool:
    # Resolve both write operations at import time. The UI and worker can race
    # on PyObjC's first lazy lookup when they activate a window together.
    return target is not None and AXUIElementSetAttributeValue(target, name, value) == 0


def minimize(hwnd: int) -> None:
    if hwnd > 0:
        _set(element(hwnd), "AXMinimized", True)


def maximize(hwnd: int) -> None:
    """Fill the screen between the menu bar and the Dock."""
    target = element(hwnd) if hwnd > 0 else None
    if target is None:
        return
    l, t, r, b = frame_rect(hwnd)
    restore(hwnd, monitor_rect((l + r) // 2, (t + b) // 2))


def restore(hwnd: int, rect: Rect) -> None:
    """Give a window this place and size."""
    target = element(hwnd) if hwnd > 0 else None
    if target is None:
        return
    l, t, r, b = rect
    place = AS.AXValueCreate(AS.kAXValueCGPointType, Quartz.CGPointMake(l, t))
    size = AS.AXValueCreate(AS.kAXValueCGSizeType, Quartz.CGSizeMake(r - l, b - t))
    for name, value in (("AXPosition", place), ("AXSize", size), ("AXPosition", place)):    # a big window may be moved only afterwards
        _set(target, name, value)


def ask_close(hwnd: int) -> None:
    target = element(hwnd) if hwnd > 0 else None
    cross = attribute(target, "AXCloseButton") if target is not None else None
    if cross is not None:
        AXUIElementPerformAction(cross, "AXPress")


def corner(hwnd: int, which: str) -> tuple[int, int] | None:
    """The middle of the red, yellow or green button."""
    target = element(hwnd) if hwnd > 0 else None
    found = attribute(target, {"close": "AXCloseButton", "minimize": "AXMinimizeButton", "maximize": "AXZoomButton"}[which]) if target is not None else None
    rect = box(found) if found is not None and attribute(found, "AXEnabled", True) else None
    return ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2) if rect else None


def activate(hwnd: int, timeout: float = 1.0) -> bool:
    """Bring a window to the front and confirm that it really came."""
    if not exists(hwnd):
        return False
    pid, target = pid_of(hwnd), element(hwnd) if hwnd > 0 else None
    if minimized(hwnd):
        _set(target, "AXMinimized", False)
        timeout = max(timeout, 2.0)          # it flies out of the Dock
    end, attempt = time.perf_counter() + timeout, 0
    while time.perf_counter() < end:
        if foreground() == hwnd or hwnd < 0 and front_pid() == pid:
            return True
        if target is not None:
            _set(target, "AXMain", True)
            AXUIElementPerformAction(target, "AXRaise")
        _set(app_element(pid), "AXFrontmost", True)
        if attempt % 3 == 2 and (app := _app(pid)):
            app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
        attempt += 1
        time.sleep(0.06)
    return foreground() == hwnd


# --- the Dock -----------------------------------------------------------------------------------
_dock: list = [0.0, 0, None]         # when it was asked, its number, where it is


def taskbar() -> int:
    found = AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.dock")
    _dock[1] = -found[0].processIdentifier() if found else 0
    _dock[0] = 0.0
    return _dock[1]


def _dock_rect(fresh: float = 0.03) -> Rect | None:
    if not _dock[1]:
        return None                  # nobody has asked for the Dock yet
    if time.perf_counter() - _dock[0] > fresh:
        items = next(iter(attribute(app_element(-_dock[1]), "AXChildren", ())), None)
        _dock[0], _dock[2] = time.perf_counter(), box(items) if items is not None else None
    return _dock[2]


# --- the screen ---------------------------------------------------------------------------------
def _displays() -> list[Rect]:
    error, ids, count = Quartz.CGGetActiveDisplayList(32, None, None)
    out = []
    for display in (ids or ())[:count]:
        b = Quartz.CGDisplayBounds(display)
        out.append(_rect(b.origin.x, b.origin.y, b.size.width, b.size.height))
    return out or [(0, 0, 1, 1)]


def screen_size() -> tuple[int, int]:
    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    return round(b.size.width), round(b.size.height)


def virtual_screen() -> Rect:
    all_ = _displays()
    l, t = min(r[0] for r in all_), min(r[1] for r in all_)
    return l, t, max(r[2] for r in all_) - l, max(r[3] for r in all_) - t        # x, y, width, height


def monitor_rect(x: int, y: int) -> Rect:
    """The usable part of the display at this point, without the menu bar and the Dock."""
    screens = AppKit.NSScreen.screens()
    high = screens[0].frame().size.height            # Cocoa counts upwards from the bottom of the main display
    best = None
    for s in screens:
        f, v = s.frame(), s.visibleFrame()
        whole = _rect(f.origin.x, high - f.origin.y - f.size.height, f.size.width, f.size.height)
        usable = _rect(v.origin.x, high - v.origin.y - v.size.height, v.size.width, v.size.height)
        if _inside(whole, x, y):
            return usable
        far = max(whole[0] - x, x - whole[2], 0) + max(whole[1] - y, y - whole[3], 0)
        if best is None or far < best[0]:
            best = far, usable
    return best[1]


def scale() -> float:
    return 1.0                       # points are the same size on every Mac


def cursor() -> tuple[int, int]:
    p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return int(p.x), int(p.y)


# --- the user and the system --------------------------------------------------------------------
def self_elevated() -> bool:
    return os.geteuid() == 0


def blocks_input(hwnd: int) -> bool:
    return False


def ask_user(text: str, heading: str = "ZeroDive") -> bool:
    """Yes/No box above every window. ZeroDive sends no input while it is open."""
    script = ('on run argv\nactivate\ndisplay dialog (item 1 of argv) with title (item 2 of argv) '
              'buttons {"No", "Yes"} default button "No" with icon caution\nreturn button returned of result\nend run')
    return subprocess.run(["osascript", "-e", script, "--", text, heading], capture_output=True, text=True).stdout.strip() == "Yes"


def running_games() -> list[str]:
    """Games whose anti-cheat may treat input tools as cheats."""
    names = {exe_of(w.pid) for w in _on_screen()}
    return sorted(n for n in names if n.lower() in ("league of legends", "leagueclient", "leagueclientux", "riot client"))


PANES = {"Accessibility": "Privacy_Accessibility", "Screen Recording": "Privacy_ScreenCapture"}


def missing_permissions(ask: bool = False) -> list[str]:
    """What the user still has to allow in System Settings. With `ask`, macOS shows its own question for it."""
    missing = []
    if not (AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: True}) if ask else AS.AXIsProcessTrusted()):
        missing.append("Accessibility")
    if not Quartz.CGPreflightScreenCaptureAccess():
        missing.append("Screen Recording")
        if ask:
            Quartz.CGRequestScreenCaptureAccess()
    return missing


def open_permission(name: str) -> None:
    subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security?" + PANES[name]])


# --- ZeroDive's own windows. All of this on the main thread. --------------------------------------
def _own(hwnd: int):
    return AppKit.NSApplication.sharedApplication().windowWithWindowNumber_(hwnd) if hwnd > 0 else None


def handle(widget) -> int:
    """The window that a Tk window lives in, found by its title. It must have been shown once."""
    name = widget.title()
    return next((w.windowNumber() for w in AppKit.NSApplication.sharedApplication().windows() if str(w.title()) == name and w.windowNumber() > 0), 0)


def hide_from_capture(hwnd: int) -> None:
    if window := _own(hwnd):
        window.setSharingType_(AppKit.NSWindowSharingNone)


def click_through(hwnd: int, on: bool) -> None:
    """While on, the mouse and ZeroDive's own "what is under this point" both ignore the window."""
    if window := _own(hwnd):
        window.setIgnoresMouseEvents_(on)
    (GHOSTS.add if on else GHOSTS.discard)(hwnd)


def never_active(hwnd: int, on: bool) -> None:
    """Not possible for the windows of Tk: the bar gives the keyboard back by itself, see App._poll."""


def no_frame(widget) -> None:
    """A Tk window without a title bar. The usual way, overrideredirect, makes one that can never have the keyboard on a Mac."""
    widget.tk.call("wm", "attributes", widget, "-stylemask", "")


def _repaint(window) -> None:
    """Tk paints a window that changed while it was on no screen with zero pixels to the point, so it stays blank."""
    view, screen = window.contentView(), window.screen()
    if view and view.layer() and screen and view.layer().contentsScale() != screen.backingScaleFactor():
        view.viewDidChangeBackingProperties()
        view.setNeedsDisplay_(True)


def take_keyboard(hwnd: int) -> None:
    """The user wants to type into this window."""
    if window := _own(hwnd):
        AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        window.makeKeyAndOrderFront_(None)


def on_taskbar(hwnd: int) -> None:
    """No place in the Dock and no menu bar: ZeroDive is only its bar."""
    AppKit.NSApplication.sharedApplication().setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)


def stack(hwnds: list[int]) -> None:
    """Above every other window, the last one on top, on every desktop and next to full-screen apps."""
    for n, hwnd in enumerate(hwnds):
        if window := _own(hwnd):
            float_above(window, AppKit.NSStatusWindowLevel + (1 if n else 0))
            if window.isVisible():
                window.orderFrontRegardless()
                _repaint(window)


def float_above(window, level: int) -> None:
    window.setLevel_(level)
    window.setHasShadow_(False)
    window.setHidesOnDeactivate_(False)
    window.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                  | AppKit.NSWindowCollectionBehaviorStationary | AppKit.NSWindowCollectionBehaviorIgnoresCycle)


_only = None                         # held while ZeroDive is open


def already_open() -> bool:
    """Two bars would both listen and both act."""
    global _only
    _only = open(os.path.join(tempfile.gettempdir(), f"zerodive-{os.getuid()}.lock"), "w")
    try:
        fcntl.flock(_only, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    return False


def let_go() -> None:
    """ZeroDive may be opened again right away."""
    if _only:
        _only.close()


def own_app() -> None:
    pass


def announce(hwnd: int, text: str) -> None:
    """Let VoiceOver read this."""
    AppKit.NSAccessibilityPostNotificationWithUserInfo(
        _own(hwnd) or AppKit.NSApplication.sharedApplication(), AppKit.NSAccessibilityAnnouncementRequestedNotification,
        {AppKit.NSAccessibilityAnnouncementKey: text, AppKit.NSAccessibilityPriorityKey: AppKit.NSAccessibilityPriorityHigh})


# Hardware key codes of an ANSI Mac keyboard, for the configurable summon shortcut.
_MAC_KEYS = {
    "Space": 49, "Tab": 48, "Enter": 36, "Backspace": 51, "Insert": 114, "Delete": 117, "Home": 115, "End": 119,
    "PageUp": 116, "PageDown": 121, "Up": 126, "Down": 125, "Left": 123, "Right": 124,
    "A": 0, "S": 1, "D": 2, "F": 3, "H": 4, "G": 5, "Z": 6, "X": 7, "C": 8, "V": 9, "B": 11, "Q": 12, "W": 13,
    "E": 14, "R": 15, "Y": 16, "T": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25,
    "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "O": 31, "U": 32, "[": 33, "I": 34, "P": 35, "L": 37, "J": 38,
    "'": 39, "K": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "N": 45, "M": 46, ".": 47, "`": 50,
    "F1": 122, "F2": 120, "F3": 99, "F4": 118, "F5": 96, "F6": 97, "F7": 98, "F8": 100, "F9": 101, "F10": 109,
    "F11": 103, "F12": 111, "F13": 105, "F14": 107, "F15": 113, "F16": 106, "F17": 64, "F18": 79, "F19": 80, "F20": 90,
}


def hotkey(pressed, shifted, taken, summon=None, spec="", report=None, stop=None) -> None:
    """Poll global shortcuts until stop is set (see win32.hotkey for the callbacks).

    Control+Option+G calls pressed(), with Shift as well it calls shifted(); `spec` (e.g.
    "Ctrl+Alt+Space", Option and Cmd on a Mac) calls summon(). report(ok, problem) says whether
    the summon shortcut can be watched here. Another program's hold on a shortcut cannot be
    told apart by polling, so taken() is never called on a Mac. Callbacks go to the Mac main
    thread, even when Tk timers are delayed."""
    from . import shortcuts
    from .mac_input import KEYS
    main = NSOperationQueue.mainQueue()
    state = Quartz.kCGEventSourceStateCombinedSessionState      # as for Esc; on some Macs the other state misses keys
    cmd = Quartz.kCGEventFlagMaskCommand
    base = Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskAlternate
    shift = Quartz.kCGEventFlagMaskShift
    mask = base | shift | cmd
    special, was_special = None, False
    if summon is not None:
        canon = shortcuts.normalize(spec or shortcuts.DEFAULT_SUMMON)
        parsed = shortcuts.parse(canon) if canon else None
        ok, problem = False, "That shortcut is not supported."
        if parsed:
            mods, key = parsed
            code = _MAC_KEYS.get(key)
            if code is None:
                problem = "That key cannot be used in a global shortcut on this Mac."
            else:
                flags = {"Ctrl": Quartz.kCGEventFlagMaskControl, "Alt": Quartz.kCGEventFlagMaskAlternate,
                         "Shift": Quartz.kCGEventFlagMaskShift, "Win": Quartz.kCGEventFlagMaskCommand}
                special, ok, problem = (sum(flags[m] for m in mods), code), True, ""
        if report is not None:
            report(ok, problem)
    was = False
    while not (stop is not None and stop.is_set()):
        time.sleep(0.015)                # a quick press is down for only 50 ms
        now = Quartz.kCGEventSourceKeyState(state, KEYS["g"])
        if now and not was:
            flags = Quartz.CGEventSourceFlagsState(state) & mask
            if flags in (base, base | shift):
                main.addOperationWithBlock_(shifted if flags & shift else pressed)
        was = now
        if special is not None:
            want, code = special
            held = Quartz.CGEventSourceFlagsState(state) & mask
            now = bool(held == want and Quartz.CGEventSourceKeyState(state, code))
            if now and not was_special:
                main.addOperationWithBlock_(summon)
            was_special = now


# --- opening things -----------------------------------------------------------------------------
_RUNNABLE = (".command", ".tool", ".sh", ".pkg", ".mpkg", ".scpt", ".applescript", ".workflow", ".jar", ".terminal", ".app")


def is_path(text: str) -> bool:
    return text.startswith("/")


def is_settings_page(text: str) -> bool:
    return bool(re.match(r"^x-apple\.systempreferences:\S*$", text, re.I))


def runs(path: str) -> bool:
    """Opening this starts a program."""
    path = path.rstrip("/")
    if path.lower().endswith(".app") and path.startswith(("/Applications/", "/System/")):
        return False                 # installed, like any app that is opened by its name
    return path.lower().endswith(_RUNNABLE) or os.path.isfile(path) and os.access(path, os.X_OK)


def open_path(path: str) -> None:
    subprocess.Popen(["open", path])


open_app = open_path


def browser() -> str:
    """The app that opens web links."""
    url = AppKit.NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(AppKit.NSURL.URLWithString_("https://example.com"))
    return str(url.path()) if url else ""


def open_url(program: list[str], url: str) -> None:
    subprocess.Popen(["open", "-a", program[0], url])


def program_name(path: str) -> str:
    return Path(path).stem.lower()


def installed_apps() -> dict[str, str]:
    """{name: path} of everything in the Applications folders."""
    found = {"Finder": "/System/Library/CoreServices/Finder.app"}
    for folder in ("/Applications", os.path.expanduser("~/Applications"), "/System/Applications", "/System/Applications/Utilities", "/System/Cryptexes/App/System/Applications"):
        for place in (Path(folder), *(p for p in _inside_of(folder) if p.is_dir() and p.suffix != ".app")):
            for app in _inside_of(place):
                if app.suffix == ".app":
                    found.setdefault(app.stem, str(app))
    # What people who know Windows call them.
    for other, name in (("Notepad", "TextEdit"), ("File Explorer", "Finder"), ("Settings", "System Settings"), ("Task Manager", "Activity Monitor"),
                        ("Command Prompt", "Terminal")):
        if name in found:
            found.setdefault(other, found[name])
    return found


def _inside_of(folder) -> list[Path]:
    try:
        return sorted(Path(folder).iterdir())
    except OSError:
        return []


def desktop_shortcuts() -> dict[str, str]:
    return {}


def desktop_folder() -> str:
    return os.path.expanduser("~/Desktop")


def copies() -> int:
    """A number that grows each time something is copied."""
    return AppKit.NSPasteboard.generalPasteboard().changeCount()


def copied() -> str:
    """The text that was copied last. Empty for a picture or a file, and for what a password manager has marked as secret."""
    board = AppKit.NSPasteboard.generalPasteboard()
    if "org.nspasteboard.ConcealedType" in (board.types() or ()):
        return ""
    return str(board.stringForType_(AppKit.NSPasteboardTypeString) or "")
