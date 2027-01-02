"""Windows and the screen on Linux with GNOME: the same functions as win32.py and mac.py.

On Wayland no program may ask about the windows of others, so a small extension of the GNOME Shell tells us (folder linux/).
Without it every list of windows is empty and nothing can be brought to the front; missing_permissions() says so.
Coordinates are the points GNOME counts in, from the top left. The Shell itself (top bar, dock, overview) has no window:
it is known by minus its process id, like the Dock of a Mac.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .window import Rect, Window

OWN_PIDS: set[int] = {os.getpid()}   # ZeroDive's own windows are never something to work on
GHOSTS: set[int] = set()             # own windows that let every click through
OWN = 1 << 40                        # our own windows: this and their X11 number, which stays the same when they are hidden and shown again
INK = "ZeroDive ink"                 # the title of a canvas; every click goes through it
EXTENSION = "zerodive@zerothegoat.github.io"
SHELL = "io.github.zerothegoat.ZeroDive.Shell"
SEARCHES: set[str] = set()           # apps are started directly here, without a search window
START = ""
PATIENCE = 1000                      # milliseconds the Shell may take to answer
_BUTTONS = 1 << 8 | 1 << 9 | 1 << 10

_lock = threading.Lock()
_bus = None


# --- asking the Shell ---------------------------------------------------------------------------
def bus():
    """The session bus. Safe to use from every thread."""
    global _bus
    with _lock:
        if _bus is None:
            from gi.repository import Gio
            _bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return _bus


def call(name: str, path: str, face: str, method: str, kinds: str = "", *values, patience: int = PATIENCE) -> tuple:
    from gi.repository import Gio, GLib
    args = GLib.Variant(f"({kinds})", values) if kinds else None
    return bus().call_sync(name, path, face, method, args, None, Gio.DBusCallFlags.NO_AUTO_START, patience, None).unpack()


def _shell(method: str, kinds: str = "", *values):
    """What our extension answers, or None while it is not there or takes too long."""
    global _busy
    try:
        answer = call(SHELL, "/" + SHELL.replace(".", "/"), SHELL, method, kinds, *values)[0]
        _busy = False
        return answer
    except Exception as e:  # noqa: BLE001 - no session bus, no extension, or a Shell that is busy
        _busy = "Timeout" in str(e)
        return None


_NOTHING = {"windows": [], "screens": [], "pointer": [0, 0], "held": 0, "front": 0, "shell": False, "last": 0, "copies": 0, "escs": 0}
_seen: tuple[float, dict] = (float("-inf"), _NOTHING)
_known = _NOTHING                    # the last answer, for a Shell that is too busy to give a new one
_busy = False
_gone_until = 0.0                    # the extension did not answer: do not wait for it again at every look


def look(fresh: float = 0.0) -> dict:
    """Everything the Shell says at this moment, at most `fresh` seconds old."""
    global _seen, _known, _gone_until
    now = time.perf_counter()
    if now - _seen[0] <= fresh:
        return _seen[1]
    if now < _gone_until:
        return _NOTHING
    told = _shell("Look")
    if told is None and _busy:
        return _known                # nothing moves while it is stuck
    if told is None:
        _gone_until = now + 1.0
        return _NOTHING
    made = json.loads(told)
    for w in made["windows"]:
        w["shell"] = w["id"]
        if w["xid"] and w["pid"] in OWN_PIDS:
            w["id"] = OWN + w["xid"]
            if made["front"] == w["shell"]:
                made["front"] = w["id"]
    _known = made
    _seen = time.perf_counter(), made
    return made


def _forget() -> None:
    global _seen
    _seen = (float("-inf"), _NOTHING)


SOON = 0.008                         # several questions about one moment share an answer


def _one(hwnd: int) -> dict | None:
    return next((w for w in look(SOON)["windows"] if w["id"] == hwnd), None) if hwnd > 0 else None


def _do(hwnd: int, what: str, numbers: tuple = ()) -> bool:
    w = _one(hwnd)
    done = bool(_shell("Do", "tsai", w["shell"], what, list(numbers))) if w else False
    _forget()
    return done


# --- windows ------------------------------------------------------------------------------------
_shell_pid: list = [float("-inf"), 0]


def taskbar() -> int:
    """The Shell, which the dock and the top bar belong to."""
    if time.perf_counter() - _shell_pid[0] > 10:
        try:
            _shell_pid[1] = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", "org.gnome.Shell")[0]
        except Exception:  # noqa: BLE001 - another desktop, or none
            _shell_pid[1] = 0
        _shell_pid[0] = time.perf_counter()
    return -_shell_pid[1]


def taskbar_parts() -> list[int]:
    return []


def title(hwnd: int) -> str:
    if hwnd < 0:
        return exe_of(-hwnd)
    w = _one(hwnd)
    return (w["title"] or w["app"]) if w else ""


def pid_of(hwnd: int) -> int:
    if hwnd < 0:
        return -hwnd
    w = _one(hwnd)
    return w["pid"] if w else 0


_names: dict[int, str] = {}


def exe_of(pid: int) -> str:
    """The name of the app as its menu entry has it: "Google Chrome"."""
    for w in look(0.5)["windows"]:
        if w["app"]:
            _names[w["pid"]] = w["app"]
    if pid not in _names:
        try:
            _names[pid] = Path(f"/proc/{int(pid)}/comm").read_text().strip()
        except (OSError, ValueError):
            return ""
    return _names[pid]


_CHROME = re.compile(r"chrom|brave|edge|vivaldi|opera|electron|code|slack|discord", re.I)


def _kind(w: dict) -> str:
    """Browsers under the names they have on Windows, because their lists of controls behave alike. The desktop itself is "Progman" there."""
    if w["desk"]:
        return "Progman"
    if re.search(r"firefox|mozilla|thunderbird|librewolf", w["cls"], re.I):
        return "Mozilla"
    return "Chrome_WidgetWin" if _CHROME.search(w["cls"]) else w["cls"]


def class_name(hwnd: int) -> str:
    w = _one(hwnd)
    return _kind(w) if w else ""


def frame_rect(hwnd: int) -> Rect:
    if hwnd < 0:
        return _dock_rect() or (0, 0, *screen_size())
    w = _one(hwnd)
    return tuple(w["rect"]) if w else (0, 0, 0, 0)


def paper_rect(hwnd: int) -> Rect:
    """The window with its shadow. Programs count their own places from its corner."""
    w = _one(hwnd)
    return tuple(w["paper"]) if w else (0, 0, 0, 0)


def _window(w: dict) -> Window:
    return Window(w["id"], w["title"] or w["app"], _kind(w), w["pid"], w["app"] or exe_of(w["pid"]), tuple(w["rect"]))


def describe(hwnd: int) -> Window:
    if w := _one(hwnd):
        return _window(w)
    pid = pid_of(hwnd)
    return Window(hwnd, title(hwnd), "", pid, exe_of(pid), frame_rect(hwnd))


def _wide(w: dict) -> bool:
    l, t, r, b = w["rect"]
    return r - l >= 2 and b - t >= 2


def windows(titled_only: bool = True, minimized: bool = False) -> list[Window]:
    """The windows on this workspace, front to back. With minimized=True, also hidden ones and those on other workspaces."""
    return [_window(w) for w in look(SOON)["windows"]
            if not w["menu"] and not w["desk"] and _wide(w) and w["pid"] not in OWN_PIDS and (minimized or w["here"] and not w["small"])
            and (not titled_only or w["title"] or w["app"])]


def popups(win: Window) -> list[int]:
    """An open menu is a window of its own."""
    return [w["id"] for w in look(SOON)["windows"] if w["menu"] and w["pid"] == win.pid and _wide(w)][:3]


def foreground() -> int:
    now = look(SOON)
    if now["shell"]:
        return taskbar()             # the overview or a menu of the Shell has the keyboard
    front = now["front"]
    menu = next((w for w in now["windows"] if w["id"] == front and w["menu"] and w["pid"] not in OWN_PIDS), None)
    if menu:                         # the window that the menu belongs to
        return next((w["id"] for w in now["windows"] if w["pid"] == menu["pid"] and not w["menu"]), front)
    return front


def root_at(x: int, y: int) -> int:
    now = look(SOON)
    for w in now["windows"]:
        if w["id"] not in GHOSTS and w["title"] != INK and w["here"] and not w["small"] and not w["desk"] and _inside(w["rect"], x, y):
            return w["id"]
    for s in now["screens"]:
        if _inside(s["rect"], x, y) and not _inside(s["room"], x, y):
            return taskbar()         # the top bar or the dock
    return next((w["id"] for w in now["windows"] if w["desk"] and _inside(w["rect"], x, y)), 0)


def _inside(rect, x: int, y: int) -> bool:
    return rect[0] <= x < rect[2] and rect[1] <= y < rect[3]


def exists(hwnd: int) -> bool:
    return os.path.exists(f"/proc/{-hwnd}") if hwnd < 0 else _one(hwnd) is not None


shown = exists


def minimized(hwnd: int) -> bool:
    return bool((w := _one(hwnd)) and w["small"])


def maximized(hwnd: int) -> bool:
    return bool((w := _one(hwnd)) and w["big"])


def minimize(hwnd: int) -> None:
    _do(hwnd, "minimize")


def maximize(hwnd: int) -> None:
    _do(hwnd, "maximize")


def restore(hwnd: int, rect: Rect) -> None:
    """Give a window this place and size."""
    _do(hwnd, "place", rect)


def ask_close(hwnd: int) -> None:
    _do(hwnd, "close")


def corner(hwnd: int, which: str) -> tuple[int, int] | None:
    """Programs paint these buttons themselves here, so only their list of controls tells where they are."""
    return None


def activate(hwnd: int, timeout: float = 1.0) -> bool:
    """Bring a window to the front and confirm that it really came."""
    if not exists(hwnd):
        return False
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        if foreground() == hwnd and not minimized(hwnd):     # it keeps the keyboard for a moment while it goes away
            return True
        _do(hwnd, "activate")
        time.sleep(0.03)
    return foreground() == hwnd and not minimized(hwnd)


def _dock_rect() -> Rect | None:
    """The strip beside or below the windows. The top bar is not meant."""
    screen = next((s for s in look(SOON)["screens"] if s["main"]), None)
    if not screen:
        return None
    (l, t, r, b), (rl, rt, rr, rb) = screen["rect"], screen["room"]
    strips = [(l, rt, rl, b), (rr, rt, r, b), (l, rb, r, b)]
    best = max(strips, key=lambda s: min(s[2] - s[0], s[3] - s[1]))
    return best if min(best[2] - best[0], best[3] - best[1]) > 0 else None


# --- the screen ---------------------------------------------------------------------------------
def _screens() -> list[dict]:
    if known := look(1.0)["screens"]:
        return known
    wide, high = 1920, 1080          # without the extension: one screen with GNOME's panel at the top
    if os.environ.get("DISPLAY"):
        from . import linux_x11
        wide, high = linux_x11.size()
    return [{"rect": [0, 0, wide, high], "room": [0, 40, wide, high], "main": True}]


def screen_size() -> tuple[int, int]:
    l, t, r, b = next((s for s in _screens() if s["main"]), _screens()[0])["rect"]
    return r - l, b - t


def virtual_screen() -> Rect:
    all_ = [s["rect"] for s in _screens()]
    l, t = min(r[0] for r in all_), min(r[1] for r in all_)
    return l, t, max(r[2] for r in all_) - l, max(r[3] for r in all_) - t        # x, y, width, height


def monitor_rect(x: int, y: int) -> Rect:
    """The usable part of the display at this point, without the top bar and the dock."""
    far = lambda r: max(r[0] - x, x - r[2] + 1, 0) + max(r[1] - y, y - r[3] + 1, 0)
    return tuple(min(_screens(), key=lambda s: far(s["rect"]))["room"])


def scale() -> float:
    return 1.0                       # GNOME makes things larger by itself


def cursor() -> tuple[int, int]:
    x, y = look(0.002)["pointer"]
    return int(x), int(y)


def pointer_hidden() -> bool:
    return False                     # not known on Wayland


def held_buttons() -> int:
    """The mouse buttons that are down: 1 left, 2 middle, 4 right."""
    return (look(0.002)["held"] & _BUTTONS) >> 8


# --- the user and the system --------------------------------------------------------------------
def last_input() -> int:
    """When the last input came, from anyone: in milliseconds of time.monotonic."""
    return look(0.002)["last"]


def idle_seconds() -> float:
    return max(time.monotonic() - look()["last"] / 1000, 0.0)


def self_elevated() -> bool:
    return os.geteuid() == 0


def blocks_input(hwnd: int) -> bool:
    return False


def ask_user(text: str, heading: str = "ZeroDive") -> bool:
    """Yes/No box. ZeroDive sends no input while it is open. Without a program that can show one, the answer is no."""
    if not shutil.which("zenity"):
        return False
    return subprocess.run(["zenity", "--question", "--default-cancel", "--no-markup", f"--title={heading}", f"--text={text}", "--ok-label=Yes", "--cancel-label=No"],
                          capture_output=True).returncode == 0


ANTI_CHEAT = {"easyanticheat", "easyanticheat_eos", "beservice", "beservice_x64", "beservice.exe", "easyanticheat.exe", "easyanticheat_eos.exe"}


def running_games() -> list[str]:
    """Games whose anti-cheat may treat input tools as cheats."""
    names = set()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            names.add(Path("/proc", pid, "comm").read_text().strip().lower())
        except OSError:
            continue
    return sorted(n for n in names if n in {a[:15] for a in ANTI_CHEAT})     # Linux keeps 15 letters of a name


def missing_permissions(ask: bool = False) -> list[str]:
    """What has to be set up before ZeroDive can work here."""
    return [] if _shell("Look") is not None else ["the ZeroDive extension of GNOME"]


def open_permission(name: str) -> None:
    """There is no page for it: the user has to log out and in once."""


# --- ZeroDive's own windows ---------------------------------------------------------------------
def handle(widget) -> int:
    """The window that a Tk window lives in. It must have been shown once."""
    from . import linux_x11
    return OWN + linux_x11.top(widget.winfo_id())


def hide_from_capture(hwnd: int) -> None:
    """Leave it out of our own pictures of the screen."""
    _shell("Own", "tb", hwnd - OWN, hwnd in GHOSTS)


def click_through(hwnd: int, on: bool) -> None:
    """While on, the mouse and ZeroDive's own "what is under this point" both ignore the window."""
    (GHOSTS.add if on else GHOSTS.discard)(hwnd)
    _shell("Own", "tb", hwnd - OWN, on)


def never_active(hwnd: int, on: bool) -> None:
    """Not needed: a click never gives the keyboard to a window of this kind, see no_frame."""


def no_frame(widget) -> None:
    """A Tk window of the kind that docks are. GNOME leaves it exactly where it is put, above the others, and gives it the keyboard only when
    we ask. The usual way, overrideredirect, makes one that can never have the keyboard. Before it is shown for the first time."""
    widget.attributes("-type", "dock")


def make_round(hwnd: int, size: int) -> None:
    """Show only a disc of this window, and let it take the mouse only there."""
    from . import linux_x11
    linux_x11.make_round(hwnd - OWN, size)


def take_keyboard(hwnd: int) -> None:
    """The user wants to type into this window."""
    activate(hwnd)


def keeps_keyboard(hwnd: int) -> None:
    """Tk may believe that its window has the keyboard only because the pointer is on it. It then gives the keyboard away as soon as the pointer
    leaves, also when GNOME has given it to us meanwhile. Its own focus_force brings that about, so it is not used here, and this ends the belief."""
    from . import linux_x11
    linux_x11.tell_focus(hwnd - OWN)


def on_taskbar(hwnd: int) -> None:
    """A window of this kind has no place in the dock: ZeroDive is only its bar."""


def stack(hwnds: list[int]) -> None:
    """The last one on top."""
    from . import linux_x11
    for hwnd in hwnds:
        if not _do(hwnd, "raise"):
            linux_x11.lift(hwnd - OWN)


_only = None                         # held while ZeroDive is open


def already_open() -> bool:
    """Two bars would both listen and both act."""
    global _only
    place = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    _only = open(os.path.join(place, f"zerodive-{os.getuid()}.lock"), "w")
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
    """Not yet: the bar has no text that Orca could read."""


def hotkey(pressed, shifted, taken) -> None:
    """Calls pressed() at every Ctrl+Alt+G and shifted() with Shift as well, and does not return.
    taken(True) or taken(False): another program has the one with Shift, or the one without."""
    from gi.repository import GLib
    context = GLib.MainContext.new()
    context.push_thread_default()            # the signal comes on this thread
    bus().signal_subscribe(SHELL, SHELL, "Shortcut", None, None, 0, lambda *a: (shifted if a[5].unpack()[0] else pressed)())
    had = _shell("Shortcuts", "b", True)
    if had is None:
        return                       # no extension: the window tells about that
    for n, good in enumerate(had):
        if not good:
            taken(n == 1)
    if any(had):
        GLib.MainLoop.new(context, False).run()


# --- opening things -----------------------------------------------------------------------------
_RUNNABLE = (".sh", ".run", ".desktop", ".appimage", ".deb", ".rpm", ".flatpakref", ".snap", ".jar", ".py", ".exe", ".msi")


def is_path(text: str) -> bool:
    return text.startswith("/")


def is_settings_page(text: str) -> bool:
    return False


def runs(path: str) -> bool:
    """Opening this starts a program."""
    return path.lower().endswith(_RUNNABLE) or os.path.isfile(path) and os.access(path, os.X_OK)


def _start(words: list[str]) -> None:
    subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def open_path(path: str) -> None:
    _start(["xdg-open", path])


def _launch(entry: str, *urls: str) -> None:
    """Start the program of a menu entry. Some are started through the bus. "gio launch" is gone before these have got its message, and then
    no window comes, so they get it from us."""
    try:
        from gi.repository import Gio, GioUnix, GLib
        if GioUnix.DesktopAppInfo.new_from_filename(entry).get_boolean("DBusActivatable"):
            name = Path(entry).stem
            what = GLib.Variant("(asa{sv})", (urls, {})) if urls else GLib.Variant("(a{sv})", ({},))
            bus().call(name, "/" + name.replace(".", "/").replace("-", "_"), "org.freedesktop.Application", "Open" if urls else "Activate", what,
                       None, Gio.DBusCallFlags.NONE, -1, None, None)
            return bus().flush_sync(None)
    except Exception:  # noqa: BLE001 - not such an entry, or no bus
        pass
    _start(["gio", "launch", entry, *urls])


def open_app(app_id: str) -> None:
    """By the path of its menu entry."""
    _launch(app_id)


def _default_browser():
    from gi.repository import Gio
    return Gio.AppInfo.get_default_for_type("x-scheme-handler/https", False)


def browser() -> str:
    """The menu entry of the program that opens web links."""
    found = _default_browser()
    return (found.get_filename() or "") if found else ""


def open_url(program: list[str], url: str) -> None:
    _launch(program[0], url)


def program_name(path: str) -> str:
    """"Google Chrome" in small letters, as exe_of says it too."""
    try:
        from gi.repository import GioUnix
        found = GioUnix.DesktopAppInfo.new_from_filename(path)
    except Exception:  # noqa: BLE001 - not a menu entry
        found = None
    return (found.get_name() if found else Path(path).stem).lower()


def installed_apps() -> dict[str, str]:
    """What the app grid offers: {name: path of its menu entry}."""
    from gi.repository import Gio
    found: dict[str, str] = {}
    for app in Gio.AppInfo.get_all():
        if app.should_show() and (path := app.get_filename()):
            found.setdefault(app.get_display_name(), path)
    # What people who know Windows call them.
    for other, names in (("Notepad", ("Text Editor", "gedit")), ("File Explorer", ("Files",)), ("Task Manager", ("System Monitor", "Resources")),
                         ("Command Prompt", ("Terminal", "Console"))):
        for name in names:
            if name in found:
                found.setdefault(other, found[name])
    return found


def desktop_shortcuts() -> dict[str, str]:
    """Links that the user has put on the desktop."""
    folder = Path(desktop_folder())
    return {f.stem: str(f) for f in sorted(folder.glob("*.desktop"))} if folder.is_dir() else {}


def known_folder(name: str) -> Path:
    """Where the user really keeps Downloads, Desktop, Documents or Pictures: it has another name in another language."""
    from gi.repository import GLib
    kind = {"Downloads": "DOWNLOAD", "Desktop": "DESKTOP", "Documents": "DOCUMENTS", "Pictures": "PICTURES"}[name]
    found = GLib.get_user_special_dir(getattr(GLib.UserDirectory, "DIRECTORY_" + kind))
    return Path(found) if found else Path.home() / name


def desktop_folder() -> str:
    return str(known_folder("Desktop"))


def copies() -> int:
    """A number that grows each time something is copied."""
    return look(0.002)["copies"]


def copied() -> str:
    """The text that was copied last. Empty for a picture or a file, and for what a password manager has marked as secret."""
    return _shell("Copied") or ""
