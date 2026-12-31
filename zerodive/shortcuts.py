"""Keyboard shortcuts for the summon key ("Open ZeroDive"): parsing, formatting, and checks.

A shortcut is stored as a canonical string such as ``Ctrl+Alt+Space``: modifiers in the order
Ctrl, Alt, Shift, Win, then exactly one key. The fixed ZeroDive shortcuts (Ctrl+Alt+G for the
microphone and Ctrl+Alt+Shift+G for the keyboard bar) cannot be chosen for it.
"""
from __future__ import annotations

import re
import sys

DEFAULT_SUMMON = "Ctrl+Alt+Space"

# What a second press of the summon shortcut does while ZeroDive is already in front. The settings toggle
# "Stop listening on second press" is On for "stop" (default) and Off for "minimize" (fold into the compact pill).
AGAIN = {"stop": "stop listening", "minimize": "minimize to the compact pill"}
DEFAULT_AGAIN = "stop"


def again(value) -> str:
    """The second-press choice: 'stop' (default) or 'minimize'; anything else becomes the default."""
    return value if isinstance(value, str) and value in AGAIN else DEFAULT_AGAIN

# ZeroDive's own fixed shortcuts (see app.HOTKEY / app.TYPE_KEY).
FIXED = {
    "Ctrl+Alt+G": "the microphone",
    "Ctrl+Alt+Shift+G": "the keyboard bar",
}

# Combinations Windows itself owns. RegisterHotKey would fail for most of them anyway;
# saying why is friendlier than "already used by another program".
RESERVED = {
    "Win+L": "Windows lock",
    "Ctrl+Alt+Delete": "Windows security",
    "Alt+Tab": "task switching",
    "Alt+Shift+Tab": "task switching",
    "Ctrl+Shift+Escape": "Task Manager",
    "Ctrl+Escape": "the Start menu",
    "Win+D": "the desktop",
    "Win+Tab": "Task View",
    "Alt+F4": "closing windows",
}

MODS = ("Ctrl", "Alt", "Shift", "Win")
_MOD_ALIASES = {
    "ctrl": "Ctrl", "control": "Ctrl", "ctl": "Ctrl",
    "alt": "Alt", "option": "Alt", "opt": "Alt",
    "shift": "Shift",
    "win": "Win", "windows": "Win", "meta": "Win", "cmd": "Win", "command": "Win", "super": "Win",
}
_NAMED = {
    "space": "Space", "tab": "Tab", "enter": "Enter", "return": "Enter", "backspace": "Backspace",
    "insert": "Insert", "delete": "Delete", "del": "Delete", "home": "Home", "end": "End",
    "pageup": "PageUp", "pgup": "PageUp", "pagedown": "PageDown", "pgdn": "PageDown",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
}
_PUNCT = {",": ",", ".": ".", "/": "/", ";": ";", "'": "'", "[": "[", "]": "]", "\\": "\\", "-": "-", "=": "=", "`": "`"}

# Tk keysyms that are modifier keys on their own: pressing one only waits for the full combination.
MODIFIER_KEYSYMS = {
    "Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R", "Super_L", "Super_R",
    "Meta_L", "Meta_R", "Win_L", "Win_R", "Option_L", "Option_R", "Command", "Caps_Lock", "Num_Lock",
    "ISO_Level3_Shift", "Hyper_L", "Hyper_R",
}

_KEYSYM = {
    "space": "Space", "tab": "Tab", "return": "Enter", "kp_enter": "Enter", "backspace": "Backspace",
    "insert": "Insert", "delete": "Delete", "home": "Home", "end": "End", "prior": "PageUp", "page_up": "PageUp",
    "next": "PageDown", "page_down": "PageDown", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "comma": ",", "period": ".", "slash": "/", "semicolon": ";", "apostrophe": "'", "bracketleft": "[",
    "bracketright": "]", "backslash": "\\", "minus": "-", "equal": "=", "grave": "`",
}


def _key_token(raw: str) -> str | None:
    t = str(raw or "").strip()
    if not t:
        return None
    low = t.lower()
    if low in _NAMED:
        return _NAMED[low]
    if len(t) == 1 and t.isascii() and (t.isalpha() or t.isdigit()):
        return t.upper()
    if t in _PUNCT:
        return t
    m = re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", low)
    if m:
        return "F" + m.group(1)
    return None


def parse(spec: str) -> tuple[tuple[str, ...], str] | None:
    """'Ctrl+Alt+Space' -> (('Ctrl', 'Alt'), 'Space'). None when it is not a supported combination."""
    if not isinstance(spec, str) or not spec.strip():
        return None
    parts = [p.strip() for p in spec.split("+")]
    if any(not p for p in parts):          # no empty pieces like 'Ctrl++Space' or a trailing '+'
        return None
    mods: list[str] = []
    keys: list[str] = []
    for part in parts:
        mod = _MOD_ALIASES.get(part.lower())
        if mod:
            if mod not in mods:
                mods.append(mod)
            continue
        key = _key_token(part)
        if key is None:
            return None
        keys.append(key)
    if len(keys) != 1:
        return None
    return tuple(m for m in MODS if m in mods), keys[0]


def normalize(spec: str) -> str | None:
    parsed = parse(spec)
    if not parsed:
        return None
    mods, key = parsed
    return "+".join((*mods, key))


def display(spec: str) -> str:
    """'Ctrl+Alt+Space' -> 'Ctrl + Alt + Space' (Option and Cmd on a Mac)."""
    parsed = parse(spec)
    if not parsed:
        return str(spec or "")
    mods, key = parsed
    if sys.platform == "darwin":
        names = {"Ctrl": "Ctrl", "Alt": "Option", "Shift": "Shift", "Win": "Cmd"}
        return " + ".join((*(names[m] for m in mods), key))
    return " + ".join((*mods, key))


def check(spec: str) -> tuple[bool, str]:
    """Can this be the summon shortcut? Returns (ok, problem in plain words)."""
    parsed = parse(spec)
    if not parsed:
        return False, ("That shortcut is not supported. Use Ctrl, Alt, Win or Shift with a letter, number, "
                       "F1\u2013F24, Space, Tab, Enter, an arrow or punctuation.")
    mods, key = parsed
    canon = "+".join((*mods, key))
    if canon in FIXED:
        return False, f"{display(canon)} is already used for {FIXED[canon]}."
    if canon in RESERVED:
        return False, f"{display(canon)} is reserved by Windows for {RESERVED[canon]}."
    function_key = bool(re.fullmatch(r"F([1-9]|1[0-9]|2[0-4])", key))
    if not ({"Ctrl", "Alt", "Win"} & set(mods)) and not function_key:
        return False, "Hold Ctrl, Alt or Win with the key (or use F1\u2013F24 on its own)."
    return True, ""


def key_from_keysym(keysym: str) -> str | None:
    """Tk keysym ('space', 'Return', 'Prior', 'F5', 'a', 'comma') -> a key token."""
    k = str(keysym or "")
    if not k:
        return None
    low = k.lower()
    if low in _KEYSYM:                       # Tk writes 'Return', 'Prior', 'Up', 'Tab'…
        return _KEYSYM[low]
    if len(k) == 1 and k.isascii() and k.isalnum():
        return k.upper()
    m = re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", low)
    if m:
        return "F" + m.group(1)
    return None


def from_pressed(mods, keysym: str) -> tuple[str | None, str]:
    """Build a shortcut from the modifier names held and a Tk keysym. Returns (spec, problem)."""
    key = key_from_keysym(keysym)
    if key is None:
        return None, "That key cannot be used. Use a letter, number, F1\u2013F24, Space, Tab, Enter, arrows or punctuation."
    have = {str(m).capitalize() for m in (mods or [])}
    spec = normalize("+".join((*(m for m in MODS if m in have), key))) or ""
    ok, problem = check(spec)
    return (spec, "") if ok else (None, problem)


def modifiers_held(event) -> list[str]:
    """Which of Ctrl/Alt/Shift/Win are down at the moment of a Tk key event."""
    if sys.platform == "win32":
        import ctypes
        u = ctypes.windll.user32
        down = {
            "Ctrl": bool(u.GetAsyncKeyState(0x11) & 0x8000),
            "Alt": bool(u.GetAsyncKeyState(0x12) & 0x8000),
            "Shift": bool(u.GetAsyncKeyState(0x10) & 0x8000),
            "Win": bool((u.GetAsyncKeyState(0x5B) | u.GetAsyncKeyState(0x5C)) & 0x8000),
        }
        return [m for m in MODS if down[m]]
    if sys.platform == "darwin":
        try:
            import Quartz
            flags = Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateCombinedSessionState)
            bits = (("Ctrl", Quartz.kCGEventFlagMaskControl), ("Alt", Quartz.kCGEventFlagMaskAlternate),
                    ("Shift", Quartz.kCGEventFlagMaskShift), ("Win", Quartz.kCGEventFlagMaskCommand))
            return [m for m, bit in bits if flags & bit]
        except Exception:  # noqa: BLE001
            return []
    state = int(getattr(event, "state", 0) or 0)
    bits = (("Ctrl", 0x0004), ("Alt", 0x0008), ("Shift", 0x0001), ("Win", 0x0040))
    return [m for m, bit in bits if state & bit]
