"""Letters and signs of the bar: Windows has a font full of signs, a Mac and GNOME have pictures of them."""
from __future__ import annotations

import tkinter as tk

from .system import LINUX, MAC

FONT = ".AppleSystemUIFont" if MAC else "Ubuntu Sans" if LINUX else "Segoe UI"
SIGNS = "Segoe Fluent Icons"
MIC, SOUND, SOUND_OFF, CLOSE, SHIELD, STOP = "\ue720", "\ue767", "\ue74f", "\ue8bb", "\uea18", "\ue71a"
BACK, NEXT, TICK, KEY = "\ue76b", "\ue76c", "\ue73e", "\ue8d7"
_APPLE = {MIC: "mic", SOUND: "speaker.wave.2", SOUND_OFF: "speaker.slash", CLOSE: "xmark", SHIELD: "checkmark.shield", STOP: "stop",
          BACK: "chevron.left", NEXT: "chevron.right", TICK: "checkmark", KEY: "key"}
_GNOME = {MIC: "microphone-sensitivity-high", SOUND: "audio-volume-high", SOUND_OFF: "audio-volume-muted", CLOSE: "window-close", SHIELD: "security-high",
          STOP: "media-playback-stop", BACK: "go-previous", NEXT: "go-next", TICK: "object-select", KEY: "dialog-password"}
_drawn: dict = {}                    # Tk forgets a picture that nobody holds


def font(size: int, bold: bool = False) -> tuple:
    if MAC or LINUX:
        return (FONT, -size, "bold") if bold else (FONT, -size)
    return "Segoe UI Semibold" if bold else FONT, -size


def _picture(widget, sign: str, size: int, colour: str):
    look = sign, size, colour
    if look not in _drawn:
        from PIL import ImageTk

        if LINUX:
            from .linux_ink import symbol
        else:
            from .mac_ink import symbol
        _drawn[look] = ImageTk.PhotoImage(symbol((_GNOME if LINUX else _APPLE)[sign], size, colour), master=widget.winfo_toplevel())
    return _drawn[look]


def on_label(label: tk.Label, sign: str, size: int, colour: str) -> None:
    if MAC or LINUX:
        label.configure(image=_picture(label, sign, size, colour))
    else:
        label.configure(text=sign, fg=colour, font=(SIGNS, -size))


def on_canvas(c: tk.Canvas, x: float, y: float, sign: str, size: int, colour: str, **where) -> int:
    if MAC or LINUX:
        return c.create_image(x, y, image=_picture(c, sign, size, colour), **where)
    return c.create_text(x, y, text=sign, font=(SIGNS, -size), fill=colour, **where)
