"""Mouse and keyboard events on GNOME: the same functions as win_input.py and mac_input.py. hands.py decides when they are sent.

They go through the remote desktop interface of GNOME's window manager. Places on the screen are given to it as places in a
picture of the whole screen, so a screen stream belongs to every session; linux_screen.py takes its pictures from the same one.
An event is a small tuple until post() sends it.
"""
from __future__ import annotations

import contextlib
import os
import re
import threading
import time

from . import linux

# The numbers the kernel has for the keys, where they are on a US keyboard.
_ROWS = ((2, "1234567890-="), (16, "qwertyuiop[]"), (30, "asdfghjkl;'`"), (43, "\\zxcvbnm,./"))
KEYS = {
    "enter": 28, "return": 28, "tab": 15, "esc": 1, "escape": 1, "space": 57,
    "backspace": 14, "delete": 111, "del": 111, "insert": 110, "home": 102, "end": 107,
    "pageup": 104, "pagedown": 109, "up": 103, "down": 108, "left": 105, "right": 106,
    "ctrl": 29, "control": 29, "shift": 42, "alt": 56, "win": 125, "windows": 125, "super": 125, "meta": 125,
    "menu": 127, "capslock": 58, "printscreen": 99,
    "volumeup": 115, "volumedown": 114, "mute": 113, "playpause": 164, "nexttrack": 163, "prevtrack": 165,
    **{f"f{i}": 58 + i for i in range(1, 11)}, "f11": 87, "f12": 88, **{f"f{i}": 170 + i for i in range(13, 25)},
    **{c: first + n for first, row in _ROWS for n, c in enumerate(row)},
}
KEYS |= {"plus": KEYS["="], "minus": KEYS["-"]}
ESC, ENTER, TAB, SHIFT = 1, 28, 15, 42
SELECT_ALL = "ctrl+a"
BURST = 8, 0.008                 # characters sent at once, and the pause after them
_BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}
_RD, _SC = "org.gnome.Mutter.RemoteDesktop", "org.gnome.Mutter.ScreenCast"


class Session:
    """One for the whole process. GNOME shows its orange screen sign in the top bar while it is open."""

    def __init__(self):
        from gi.repository import GLib
        props = "org.freedesktop.DBus.Properties"
        self.path = linux.call(_RD, "/org/gnome/Mutter/RemoteDesktop", _RD, "CreateSession", patience=5000)[0]
        name = linux.call(_RD, self.path, props, "Get", "ss", _RD + ".Session", "SessionId")[0]
        cast = linux.call(_SC, "/org/gnome/Mutter/ScreenCast", _SC, "CreateSession", "a{sv}", {"remote-desktop-session-id": GLib.Variant("s", name)})[0]
        self.area = linux.virtual_screen()
        self.stream = linux.call(_SC, cast, _SC + ".Session", "RecordArea", "iiiia{sv}", *self.area, {"cursor-mode": GLib.Variant("u", 0)})[0]
        self.node, known = 0, threading.Event()

        def added(_bus, _sender, _path, _face, _signal, values):
            self.node = values.unpack()[0]
            known.set()

        # The answer comes on the main loop of the thread that asked, so that gets one of its own.
        context = GLib.MainContext.new()
        context.push_thread_default()
        try:
            watch = linux.bus().signal_subscribe(_SC, _SC + ".Stream", "PipeWireStreamAdded", self.stream, None, 0, added)
            linux.call(_RD, self.path, _RD + ".Session", "Start", patience=5000)
            end = time.perf_counter() + 5
            while not known.is_set() and time.perf_counter() < end:
                context.iteration(False)
                time.sleep(0.001)
            linux.bus().signal_unsubscribe(watch)
        finally:
            context.pop_thread_default()
        if not self.node:
            raise RuntimeError("GNOME did not open a screen stream")
        # GNOME makes the keyboard at the first key, and mixes up what comes in the next moment: letters are lost or come twice.
        for down in (True, False):
            self.send("NotifyKeyboardKeycode", "ub", SHIFT, down)
        self.keys_from = time.perf_counter() + 0.1

    def send(self, method: str, kinds: str, *values) -> None:
        linux.call(_RD, self.path, _RD + ".Session", method, kinds, *values)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            linux.call(_RD, self.path, _RD + ".Session", "Stop")


_session: Session | None = None
_opening = threading.RLock()


def session(fresh: bool = False) -> Session:
    """`fresh`: the old one is no longer good, because GNOME ended it or the screen changed."""
    global _session, _own_at
    with _opening:
        if fresh and _session:
            _session.close()
            _session = None
        if _session is None:
            _own_at = float("inf")       # new devices and the first key of the session are ours: GNOME counts them as input of the user
            try:
                _session = Session()
            finally:
                _own_at = time.monotonic() * 1000
        return _session


# --- events -------------------------------------------------------------------------------
def move(x: int, y: int) -> tuple:
    return "move", x, y


def swapped() -> bool:
    return False                 # GNOME does not swap the buttons of a virtual mouse


def turn(dx: int, dy: int) -> tuple:
    """So many counts of the mouse itself, for a game that turns the view with it."""
    return "turn", dx, dy


def button(name: str, down: bool, x: int, y: int, count: int = 1) -> tuple:
    """Pressed or let go where the pointer is. Programs count double clicks themselves."""
    return "button", _BUTTONS[name], down


def wheel(dx: int, dy: int) -> tuple:
    """One notch: right and up are positive."""
    return "wheel", dx, dy


def key(code: int, up: bool = False) -> tuple:
    return "key", code, not up


def _plain(ch: str) -> bool:
    return " " <= ch <= "~"


def text(chars: str) -> list[tuple]:
    """Real key presses for what every keyboard has. GNOME drops any other character without a word, so those are handed to the text field."""
    out: list[tuple] = []
    for part in re.split(r"([\n\t])", chars):
        if part in ("\n", "\t"):
            code = ENTER if part == "\n" else TAB
            out += [key(code), key(code, up=True)]
        elif all(map(_plain, part)):
            out += [("sign", ord(ch), down) for ch in part for down in (True, False)]
        else:
            out.append(("write", part))
    return out


def real_keys():
    """A function from a character to the key presses that write it. GNOME finds the key and Shift for a character by itself."""
    return lambda ch: text(ch) if ch in "\n\t" or _plain(ch) else None


_key_at = 0.0                    # when the last key was sent


def _send(on: Session, event: tuple) -> bool:
    """False: no text field has the keyboard, so there is nobody to hand the text to."""
    global _key_at
    kind, *rest = event
    if kind in ("key", "sign") and (early := on.keys_from - time.perf_counter()) > 0:
        time.sleep(early)
    if kind == "write":              # this way is shorter than that of the keys, and must not overtake them
        time.sleep(max(0.0, _key_at + 0.03 - time.perf_counter()))
        return bool(linux._shell("Write", "s", *rest))
    if kind == "move":
        x, y = rest
        on.send("NotifyPointerMotionAbsolute", "sdd", on.stream, float(x - on.area[0]), float(y - on.area[1]))
    elif kind == "turn":
        on.send("NotifyPointerMotionRelative", "dd", *map(float, rest))
    elif kind == "button":
        on.send("NotifyPointerButton", "ib", *rest)
    elif kind == "wheel":
        dx, dy = rest
        on.send("NotifyPointerAxisDiscrete", "ui", *((0, -dy) if dy else (1, dx)))
    elif kind == "sign":
        on.send("NotifyKeyboardKeysym", "ub", *rest)
    else:
        on.send("NotifyKeyboardKeycode", "ub", *rest)
    if kind in ("key", "sign"):
        _key_at = time.perf_counter()
    return True


def post(*events: tuple) -> bool:
    global _own_at
    try:
        on = session()
        _own_at = float("inf")           # whoever looks while they go out sees ours
        if on.area != linux.virtual_screen():
            on = session(fresh=True)
        if _watching and any(e[:2] == ("key", ESC) for e in events):
            _lend_esc()          # this Esc is for the program in front, not for us
        return all([_send(on, event) for event in events])
    except Exception:  # noqa: BLE001 - the session was ended, for example from the top bar. The next input opens a new one
        with contextlib.suppress(Exception):
            session(fresh=True)
        return False
    finally:
        _own_at = time.monotonic() * 1000
        linux._forget()


def warp(x: int, y: int) -> None:
    post(move(x, y))


def pin(x: int, y: int) -> None:
    """Not possible on Wayland. hands.py looks where the pointer is before it clicks."""


@contextlib.contextmanager
def pinned(x: int, y: int):
    yield


def insert(body: str) -> bool:
    return False


# --- what the user does -------------------------------------------------------------------
_watching = False
_escs = 0
_lent: threading.Timer | None = None
_esc_lock = threading.Lock()
_own_at = 0.0                    # when our own last input went out, in milliseconds
_before: tuple = ()              # the last input, the pointer and the modifier keys at the last look


def watch(on: bool) -> None:
    """While a task runs, Esc comes to us and not to the program in front."""
    global _watching, _escs, _lent
    with _esc_lock:
        if _lent:
            _lent.cancel()
            _lent = None
        _watching = bool(linux._shell("Watch", "bi", on, os.getpid())) and on
    linux._forget()
    _escs = linux.look()["escs"]
    typed_down()


def _lend_esc() -> None:
    """For a moment Esc goes to the program in front. GNOME delivers a key some time after it has taken it from us, so Esc is not
    taken back at once. Nothing is missed: hands.py does not count an Esc within 0.3 s of ZeroDive's own."""
    global _lent

    def back() -> None:
        with _esc_lock:
            if _lent is mine and _watching:
                linux._shell("Watch", "bi", True, os.getpid())
    with _esc_lock:
        if _lent:
            _lent.cancel()
        linux._shell("Watch", "bi", False, os.getpid())
        mine = _lent = threading.Timer(0.15, back)
        mine.daemon = True
        mine.start()


def esc_down() -> bool:
    """True once for every press."""
    global _escs
    now, before = linux.look(0.002)["escs"], _escs
    _escs = now
    return now != before


def left_down() -> bool:
    return bool(linux.held_buttons() & 1)


def buttons_down() -> bool:
    return bool(linux.held_buttons())


def typed_down() -> bool:
    """The user has pressed a key since the last look. Wayland tells nobody which keys are down, but GNOME tells when the last input came.
    It was a key if it was not ours, and neither the pointer nor a button nor a modifier key has changed. Turning the wheel counts too."""
    global _before
    now = linux.look(0.002)
    before, _before = _before, (now["last"], now["pointer"], now["held"])
    return bool(before) and now["last"] > max(before[0] + 15, _own_at + 80) and before[1:] == _before[1:] and not now["held"] & linux._BUTTONS
