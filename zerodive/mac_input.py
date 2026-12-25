"""Mouse and keyboard events on a Mac: the same functions as win_input.py. hands.py decides when they are sent.

An event is a small tuple until post() sends it. Every event carries its own place and modifier keys, so what the user
holds down or moves at that moment does not change what it means.
"""
from __future__ import annotations

import contextlib
import ctypes

import AppKit
import Quartz as Q

_US = {"a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
       "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33,
       "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, " ": 49, "`": 50}
_US_SHIFT = dict(zip('~!@#$%^&*()_+{}|:"<>?', "`1234567890-=[]\\;',./"))
MEDIA = 1000                     # these keys have no code of their own; 1000 + their number in Apple's list


def _layout() -> dict[str, tuple[int, bool]]:
    """{character: (key, with shift)} for the keyboard in use. On the main thread only, so once, when ZeroDive starts."""
    out = {c: (k, False) for c, k in _US.items()} | {c.upper(): (k, True) for c, k in _US.items() if c.isalpha()}
    out |= {c: (_US[k], True) for c, k in _US_SHIFT.items()}
    try:
        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        carbon.TISCopyCurrentKeyboardLayoutInputSource.restype = ctypes.c_void_p
        carbon.TISGetInputSourceProperty.argtypes, carbon.TISGetInputSourceProperty.restype = [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_void_p
        core.CFDataGetBytePtr.argtypes, core.CFDataGetBytePtr.restype = [ctypes.c_void_p], ctypes.c_void_p
        carbon.UCKeyTranslate.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                          ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
        source = carbon.TISCopyCurrentKeyboardLayoutInputSource()
        data = carbon.TISGetInputSourceProperty(source, ctypes.c_void_p.in_dll(carbon, "kTISPropertyUnicodeKeyLayoutData"))
        if not data:
            return out
        table, kind, found = core.CFDataGetBytePtr(data), carbon.LMGetKbdType(), {}
        for shift in (False, True):
            for code in range(51):
                if code in (36, 48):
                    continue
                dead, length, chars = ctypes.c_uint32(), ctypes.c_ulong(), (ctypes.c_uint16 * 4)()
                error = carbon.UCKeyTranslate(table, code, 0, 2 if shift else 0, kind, 1, ctypes.byref(dead), 4, ctypes.byref(length), chars)
                if not error and length.value == 1 and chars[0] >= 32:
                    found.setdefault(chr(chars[0]), (code, shift))
        return found if len(found) > 40 else out
    except (OSError, AttributeError, ValueError):
        return out


LAYOUT = _layout()
_letter = lambda c: LAYOUT.get(c, (_US.get(c, 0), False))[0]

KEYS = {
    "enter": 36, "return": 36, "tab": 48, "esc": 53, "escape": 53, "space": 49,
    "backspace": 51, "delete": 51, "del": 51, "forwarddelete": 117, "home": 115, "end": 119,
    "pageup": 116, "pagedown": 121, "up": 126, "down": 125, "left": 123, "right": 124,
    "cmd": 55, "command": 55, "win": 55, "windows": 55, "meta": 55, "super": 55,
    "shift": 56, "alt": 58, "option": 58, "opt": 58, "ctrl": 59, "control": 59, "fn": 63, "capslock": 57,
    "volumeup": MEDIA, "volumedown": MEDIA + 1, "mute": MEDIA + 7, "playpause": MEDIA + 16, "nexttrack": MEDIA + 17, "prevtrack": MEDIA + 18,
    "plus": _letter("="), "minus": _letter("-"),
    **dict(zip([f"f{i}" for i in range(1, 21)], (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111, 105, 107, 113, 106, 64, 79, 80, 90))),
    **{c: _letter(c) for c in _US if c != " "},
}
ESC, ENTER, TAB, SHIFT = 53, 36, 48, 56
SELECT_ALL = "cmd+a"
BURST = 4, 0.008                 # characters sent at once, and the pause after them
_FLAGS = {55: Q.kCGEventFlagMaskCommand, 56: Q.kCGEventFlagMaskShift, 58: Q.kCGEventFlagMaskAlternate, 59: Q.kCGEventFlagMaskControl,
          63: Q.kCGEventFlagMaskSecondaryFn}
_NUMBER = {"left": Q.kCGMouseButtonLeft, "right": Q.kCGMouseButtonRight, "middle": Q.kCGMouseButtonCenter}
_PRESS = {"left": (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, Q.kCGEventLeftMouseDragged),
          "right": (Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, Q.kCGEventRightMouseDragged),
          "middle": (Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp, Q.kCGEventOtherMouseDragged)}
# Every key but Esc (it stops the task) and the modifiers.
_TYPED = [k for k in range(127) if k not in (53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63)]
_SYSTEM = Q.kCGEventSourceStateCombinedSessionState

_held = ""                       # the mouse button that ZeroDive holds down
_flags = 0                       # the modifier keys that ZeroDive holds down


# --- events -------------------------------------------------------------------------------
def move(x: int, y: int) -> tuple:
    return "move", x, y


def button(name: str, down: bool, x: int, y: int, count: int = 1) -> tuple:
    return "button", name, down, x, y, count


def wheel(dx: int, dy: int) -> tuple:
    """One notch: right and up are positive."""
    return "wheel", dx, dy


def key(code: int, up: bool = False) -> tuple:
    return "key", code, up


def text(chars: str) -> list[tuple]:
    out: list[tuple] = []
    for ch in chars:
        if ch in "\n\t":
            code = ENTER if ch == "\n" else TAB
            out += [key(code), key(code, up=True)]
        else:
            out.append(("text", ch))
    return out


def real_keys():
    """A function from a character to the key presses that write it on this keyboard, or None when it is not on it."""
    def presses(ch: str) -> list[tuple] | None:
        if ch in "\n\t":
            return text(ch)
        if ch not in LAYOUT:
            return None
        code, shift = LAYOUT[ch]
        return ([key(SHIFT)] if shift else []) + [key(code), key(code, up=True)] + ([key(SHIFT, up=True)] if shift else [])
    return presses


def _make(event: tuple) -> list:
    """The system's own events for one of ours."""
    global _held, _flags
    kind, *rest = event
    if kind == "move":
        what = _PRESS[_held][2] if _held else Q.kCGEventMouseMoved
        out = [Q.CGEventCreateMouseEvent(None, what, tuple(rest), _NUMBER[_held or "left"])]
    elif kind == "button":
        name, down, x, y, count = rest
        out = [Q.CGEventCreateMouseEvent(None, _PRESS[name][0 if down else 1], (x, y), _NUMBER[name])]
        Q.CGEventSetIntegerValueField(out[0], Q.kCGMouseEventClickState, count)
        _held = name if down else ""
    elif kind == "wheel":
        dx, dy = rest
        out = [Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 2, 3 * dy, -3 * dx)]
    elif kind == "text":
        out = [Q.CGEventCreateKeyboardEvent(None, 0, down) for down in (True, False)]
        for e in out:
            Q.CGEventKeyboardSetUnicodeString(e, len(rest[0].encode("utf-16-le")) // 2, rest[0])
    elif rest[0] >= MEDIA:
        code, up = rest
        data = (code - MEDIA) << 16 | (0xB if up else 0xA) << 8
        e = AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            AppKit.NSEventTypeSystemDefined, (0, 0), 0xB00 if up else 0xA00, 0, 0, None, 8, data, -1)
        return [e.CGEvent()]
    else:
        code, up = rest
        if code in _FLAGS:
            _flags = _flags & ~_FLAGS[code] if up else _flags | _FLAGS[code]
        out = [Q.CGEventCreateKeyboardEvent(None, code, not up)]
        # The arrows and the keys around them say of themselves that they are special; some shortcuts need that.
        extra = Q.kCGEventFlagMaskSecondaryFn | (Q.kCGEventFlagMaskNumericPad if 123 <= code <= 126 else 0) if code >= 96 else 0
        Q.CGEventSetFlags(out[0], _flags | extra)
        return out
    for e in out:
        Q.CGEventSetFlags(e, _flags)
    return out


def post(*events: tuple) -> bool:
    for event in events:
        for e in _make(event):
            if e is None:
                return False
            Q.CGEventPost(Q.kCGHIDEventTap, e)
    return True


def warp(x: int, y: int) -> None:
    Q.CGWarpMouseCursorPosition((x, y))
    Q.CGAssociateMouseAndMouseCursorPosition(True)       # or the mouse would stand still for a moment


def pin(x: int, y: int) -> None:
    """Not needed: on a Mac every click says itself where it is."""


@contextlib.contextmanager
def pinned(x: int, y: int):
    yield


def insert(body: str) -> bool:
    return False                 # Mac text fields keep up with the keys


# --- what the user does -------------------------------------------------------------------
def esc_down() -> bool:
    return bool(Q.CGEventSourceKeyState(_SYSTEM, ESC))


def left_down() -> bool:
    return bool(Q.CGEventSourceButtonState(_SYSTEM, Q.kCGMouseButtonLeft))


def buttons_down() -> bool:
    return any(Q.CGEventSourceButtonState(_SYSTEM, b) for b in _NUMBER.values())


def typed_down() -> bool:
    return any(Q.CGEventSourceKeyState(_SYSTEM, k) for k in _TYPED)
