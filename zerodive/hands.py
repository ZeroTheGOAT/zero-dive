"""Mouse and keyboard. Checks that input landed, works on while the user moves the mouse, and stops at Esc."""
from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as w
import threading
import time

from . import win32

ULONG_PTR = ctypes.c_size_t


class _MOUSE(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", ULONG_PTR)]


class _KEY(ctypes.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ULONG_PTR)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSE), ("ki", _KEY)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", w.DWORD), ("u", _UNION)]


win32.user32.SendInput.argtypes = [w.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]

KEYS = {
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "menu": 0x5D, "capslock": 0x14, "printscreen": 0x2C,
    "volumeup": 0xAF, "volumedown": 0xAE, "mute": 0xAD, "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1,
    ";": 0xBA, "=": 0xBB, "plus": 0xBB, ",": 0xBC, "-": 0xBD, "minus": 0xBD, ".": 0xBE, "/": 0xBF,
    "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
}
_EXTENDED = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x26, 0x28, 0x25, 0x27, 0x5B, 0x5D}
_BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}


class Stopped(Exception):
    """The user asked to stop."""


class InputBlocked(Exception):
    """Windows did not accept the input."""


def parse_combo(combo: str) -> list[int]:
    text = combo.strip().lower()
    parts = [p.strip() for p in text.split("+")] if text != "+" else ["plus"]
    if len(parts) > 1 and parts[-1] == "":  # "ctrl++"
        parts = [p for p in parts if p] + ["plus"]
    unknown = [p for p in parts if p not in KEYS]
    if unknown or not parts:
        raise ValueError(f"unknown key {', '.join(unknown) or combo!r}")
    return [KEYS[p] for p in parts]


class Hands:
    def __init__(self, watch_user: bool = True):
        self._stop = threading.Event()
        self._reason = ""
        self._own_esc = 0.0
        self._armed = False
        self._lock = threading.RLock()   # held while ZeroDive itself uses the mouse buttons
        self._front = 0                  # the window in front before the user clicked
        self._lost = 0                   # the window to bring back after that click
        self._clicked = False            # the user clicked since this action began
        self._held, self._click_time = False, 0.0
        self.aside = lambda *points: contextlib.nullcontext()   # moves our own bar out of the way of a click
        self.on_bar = lambda x, y: False
        self._resting: tuple[int, int] | None = None            # where the user's pointer was on our bar
        if watch_user:
            threading.Thread(target=self._watch, daemon=True).start()

    # --- stopping -------------------------------------------------------------------------
    def arm(self) -> None:
        self._stop.clear()
        self._reason = ""
        self._front, self._lost, self._clicked = win32.foreground(), 0, False
        self._forget_buttons()
        win32.user32.GetAsyncKeyState(0x1B)  # forget an Esc pressed before the task
        self._armed = True

    def disarm(self) -> None:
        self._armed = False

    def stop(self, reason: str) -> None:
        self._reason = reason
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def check(self) -> None:
        if self._stop.is_set():
            raise Stopped(self._reason)

    def _watch(self) -> None:
        # Polling instead of a global hook: no lag on the user's mouse, nothing injected anywhere.
        while True:
            time.sleep(0.01)
            if not self._armed or self._stop.is_set():
                continue
            # 0x8000: held now. 0x0001: tapped since the last look, however briefly.
            if win32.user32.GetAsyncKeyState(0x1B) & 0x8001 and time.perf_counter() - self._own_esc > 0.3:
                self.stop("you pressed Esc")
                continue
            if not self._lock.acquire(blocking=False):
                continue  # we are using the mouse right now
            try:
                front, held = win32.foreground(), self._forget_buttons()
                if held:
                    # The user may press our own buttons while we work.
                    if not self._held and win32.pid_of(win32.root_at(*win32.cursor())) not in win32.OWN_PIDS:
                        self._clicked, self._lost = True, self._lost or self._front
                    self._click_time = time.perf_counter()
                elif not self._lost:
                    self._front = front
                self._held = held
            finally:
                self._lock.release()

    @staticmethod
    def _forget_buttons() -> bool:
        """True if a mouse button is down, or was since the last look."""
        return any([win32.user32.GetAsyncKeyState(b) & 0x8001 for b in (1, 2, 4)])

    def regain(self) -> None:
        """If the user clicked into another program meanwhile, go back to the window ZeroDive was working in."""
        self._clicked, self._resting = False, None
        lost = self._lost
        if not lost:
            return
        end = time.perf_counter() + 3
        while (self._held or time.perf_counter() - self._click_time < 0.15) and time.perf_counter() < end:
            self.sleep(0.02)
        user, front = win32.user32, win32.foreground()
        if front != lost and user.IsWindow(lost) and user.IsWindowVisible(lost) and not user.IsIconic(lost) \
                and (not front or win32.pid_of(front) != win32.pid_of(lost)):
            win32.activate(lost)
        self._lost, self._clicked = 0, False

    def _still_typing(self) -> None:
        if self._clicked:                # the cursor may be somewhere else now
            self.stop("you clicked while I was typing")
        self.check()

    def sleep(self, seconds: float) -> None:
        if self._stop.wait(seconds):
            raise Stopped(self._reason)

    # --- raw input ------------------------------------------------------------------------
    def _send(self, *inputs: _INPUT) -> None:
        self.check()
        arr = (_INPUT * len(inputs))(*inputs)
        if win32.user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT)) != len(inputs):
            raise InputBlocked("Windows refused the input")

    @staticmethod
    def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> _INPUT:
        return _INPUT(0, _UNION(mi=_MOUSE(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)))

    @staticmethod
    def _key(vk: int, up: bool = False) -> _INPUT:
        flags = (0x0002 if up else 0) | (0x0001 if vk in _EXTENDED else 0)
        return _INPUT(1, _UNION(ki=_KEY(vk, win32.user32.MapVirtualKeyW(vk, 0), flags, 0, 0)))

    def _at(self, x: int, y: int) -> _INPUT:
        vx, vy, vw, vh = win32.virtual_screen()
        if not (vx <= x < vx + vw and vy <= y < vy + vh):
            raise InputBlocked(f"{x},{y} is off the screen")
        # Ceiling division: Windows floors when it maps 0..65535 back to pixels.
        return self._mouse(0x0001 | 0x8000 | 0x4000, -(-(x - vx) * 65536 // vw), -(-(y - vy) * 65536 // vh))

    def _finish(self, *inputs: _INPUT) -> None:
        """Input that must happen even if the user stops us now, such as letting a button go."""
        win32.user32.SendInput(len(inputs), (_INPUT * len(inputs))(*inputs), ctypes.sizeof(_INPUT))

    def move(self, x: int, y: int) -> None:
        there = self._at(x, y)
        far = lambda: max(abs(a - b) for a, b in zip(win32.cursor(), (x, y)))
        for _ in range(5):               # the user may be moving the mouse at the same moment
            self._send(there)
            for _ in range(4):
                if far() <= 1:
                    return
                time.sleep(0.002)
        win32.user32.SetCursorPos(x, y)
        if far() > 60:
            raise InputBlocked("the pointer did not move (an administrator window may be in front)")

    @contextlib.contextmanager
    def _held_at(self, x: int, y: int):
        before = w.RECT()
        win32.user32.GetClipCursor(ctypes.byref(before))
        self._pin(x, y)
        try:
            yield
        finally:
            win32.user32.ClipCursor(ctypes.byref(before))

    @staticmethod
    def _pin(x: int, y: int) -> None:
        win32.user32.ClipCursor(ctypes.byref(w.RECT(x, y, x + 1, y + 1)))

    @contextlib.contextmanager
    def _working_at(self, *points):
        """Use the mouse there, then give the pointer back if the user was about to press a button on our bar."""
        with self.aside(*points), self._lock:
            now = win32.cursor()         # before the pointer is held somewhere else
            self._resting = now if self.on_bar(*now) else None
            try:
                with self._held_at(*points[0]):
                    yield
            finally:
                if self._resting:
                    time.sleep(0.05)     # the program must have received the click first
                    win32.user32.SetCursorPos(*self._resting)
                    self._resting = None

    # --- actions --------------------------------------------------------------------------
    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        """The pointer is held on the spot for these few milliseconds, so the user moving the mouse cannot spoil it."""
        down, up = _BUTTONS[button]
        with self._working_at((x, y)):
            self.move(x, y)
            self.sleep(0.012)
            there = self._at(x, y)
            for i in range(count):
                if i:
                    time.sleep(0.04)
                self._send(there, self._mouse(down))
                time.sleep(0.015)
                self._finish(there, self._mouse(up))
            self._forget_buttons()       # these presses were ours

    def drag(self, x1: int, y1: int, x2: int, y2: int) -> None:
        with self._working_at((x1, y1), (x2, y2)):
            self.move(x1, y1)
            self.sleep(0.03)
            self._send(self._at(x1, y1), self._mouse(0x0002))
            end = self._at(x1, y1)
            try:
                steps = max(8, int(max(abs(x2 - x1), abs(y2 - y1)) / 40))
                for i in range(1, steps + 1):
                    x, y = x1 + (x2 - x1) * i // steps, y1 + (y2 - y1) * i // steps
                    self._pin(x, y)
                    self._send(self._at(x, y))
                    self.sleep(0.01)
                self.sleep(0.04)
                end = self._at(x2, y2)
            finally:
                self._finish(end, self._mouse(0x0004))
                self._forget_buttons()

    def scroll(self, x: int, y: int, dx: int = 0, dy: int = 0) -> None:
        with self._working_at((x, y)):
            self.move(x, y)
            there = self._at(x, y)
            for _ in range(abs(dy)):
                self._send(there, self._mouse(0x0800, data=120 if dy > 0 else -120))
                self.sleep(0.01)
            for _ in range(abs(dx)):
                self._send(there, self._mouse(0x1000, data=120 if dx > 0 else -120))
                self.sleep(0.01)

    def press(self, combo: str) -> None:
        vks = parse_combo(combo)
        if 0x1B in vks:
            self._own_esc = time.perf_counter()
        self.check()
        try:
            for vk in vks:
                self._send(self._key(vk))
        finally:
            ups = [self._key(vk, up=True) for vk in reversed(vks)]
            arr = (_INPUT * len(ups))(*ups)
            win32.user32.SendInput(len(ups), arr, ctypes.sizeof(_INPUT))

    def insert(self, text: str) -> bool:
        """Hand the whole text to a native Windows text box in one step. False if the cursor is not in one.

        Notepad loses keystrokes that arrive faster than about 60 a second; this has no such limit.
        """
        self.check()
        box = win32.focused_box()
        if not box or not win32.class_name(box).lower().startswith(("edit", "richedit")):
            return False
        done = ctypes.c_size_t()
        body = ctypes.create_unicode_buffer(text.replace("\r\n", "\n").replace("\n", "\r\n"))
        return bool(win32.user32.SendMessageTimeoutW(w.HWND(box), 0x00C2, ctypes.c_size_t(1), body, 0x0002, 3000,
                                                     ctypes.byref(done)))

    def type_keys(self, text: str) -> None:
        """Press the real keys one by one, for games, typing tests and pages that watch the keyboard itself."""
        layout = win32.user32.GetKeyboardLayout(win32.user32.GetWindowThreadProcessId(win32.foreground(), None))
        caps = win32.user32.GetKeyState(0x14) & 1
        for ch in text.replace("\r\n", "\n"):
            self._still_typing()
            code = 0x0D if ch == "\n" else 0x09 if ch == "\t" else \
                win32.user32.VkKeyScanExW(ctypes.c_wchar(ch), ctypes.c_void_p(layout)) if len(ch.encode("utf-16-le")) == 2 else -1
            vk, state = code & 0xFF, (code >> 8) & 0xFF
            if code < 0 or state & ~1:
                self.type(ch, slow=True)  # not on this keyboard
                continue
            shift = bool(state & 1) != bool(caps and ch.isalpha())
            keys = ([self._key(0x10)] if shift else []) + [self._key(vk), self._key(vk, up=True)] + \
                ([self._key(0x10, up=True)] if shift else [])
            self._send(*keys)
            self.sleep(0.016)

    def type(self, text: str, slow: bool = False) -> None:
        """Unicode input, so the result does not depend on the keyboard layout."""
        text = text.replace("\r\n", "\n")
        size, pause = (1, 0.018) if slow else (16, 0.004)
        for start in range(0, len(text), size):
            self._still_typing()
            batch: list[_INPUT] = []
            for ch in text[start:start + size]:
                if ch in "\n\t":
                    vk = 0x0D if ch == "\n" else 0x09
                    batch += [self._key(vk), self._key(vk, up=True)]
                    continue
                units = ch.encode("utf-16-le")
                for i in range(0, len(units), 2):
                    code = int.from_bytes(units[i:i + 2], "little")
                    batch += [_INPUT(1, _UNION(ki=_KEY(0, code, 0x0004, 0, 0))),
                              _INPUT(1, _UNION(ki=_KEY(0, code, 0x0004 | 0x0002, 0, 0)))]
            self._send(*batch)
            self.sleep(pause)
