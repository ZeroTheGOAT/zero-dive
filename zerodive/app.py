"""The ZeroDive bar at the top of the screen: talk or type, with the answer in a small card under it."""
from __future__ import annotations

import contextlib
import json
import math
import multiprocessing
import os
import queue
import re
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk
from .workflows import Workflows

from . import dictation, ink, models
from .agent import NEW_CHAT_ASKED, NEW_WORDS, NO_REQUEST, NOT_MEANT, STOPPED, Agent, beside, complete, early_motion, first_steps, opens_first, steering, wants_answer
from .allow import ALWAYS
from .eyes import Eyes
from .hands import Hands, Stopped
from .live import ForegroundStream
from .instructions import Instructions
from .look import CLOSE, MIC, SHIELD, SOUND, SOUND_OFF, STOP, font, on_canvas, on_label
from . import natural
from .models import CHOICE, EARS, ROOT, TITLES, Model, ModelError, calibrate
from .overlay import Overlay
from .panel import Panel
from .system import LINUX, MAC, PC, SYSTEM, desktop
from .timer import spell
from .pointing import Pointing
from .voice import chat_wish, means_halt, means_stop, permission, plain, quit_wish, voice_wish

BG, CARD, INK, DIM, HOT, BLUE = "#585858", "#6a6a6a", "#ffffff", "#d2d2d2", "#ffb27a", "#92c7f9"
SETTINGS = ROOT / "window.json"          # the speaker button, subtitles, the chosen model, and where the bar was left
NEW_CHAT = {"new chat", "start a new chat", "clear the chat", "clear chat"}
HOTKEY = "Control+Option+G" if MAC else "Ctrl+Alt+G"
MOST_LINES = 6           # so high the typing bar grows
TYPE_KEY = "Control+Option+Shift+G" if MAC else "Ctrl+Alt+Shift+G"      # the typing bar, from anywhere
MENU_KEY = "Command+comma" if MAC else "Shift+F10"                       # the settings, from the typing bar
QUIT, FORGET = ("", "quit"), ("", "new chat")
MIC_QUESTION = re.compile(r"(?:(?:hey|hello|yo|i asked|zero ?dive) )*(?:are you (?:still |even |fucking )?listening|can you hear me)")


@dataclass
class Early:
    """A locally recognized first step while the user is still speaking."""
    title: str
    at: float
    motion: str = ""
    generation: int = 0


@dataclass
class Sofar(Early):
    """The steps that were said so far, while the user goes on speaking. `words` grows until the sentence is over."""
    words: str = ""
    sentence: object = None
    over: object = lambda: True          # the rest was said and changes them, or the user stopped it
    ended: bool = False


class Field(tk.Text):
    """The typing bar: like a tk.Entry, but long text goes on in the next line."""

    def get(self, *at) -> str:
        return super().get(*at) if at else super().get("1.0", "end-1c")

    def clear(self) -> None:
        self.delete("1.0", "end")

    def lines(self) -> int:
        found = self.count("1.0", "end-1c", "update", "displaylines") or 0       # the line breaks between them
        return (found[0] if isinstance(found, tuple) else found) + 1


class App:
    foreground_stream = None
    subtitles = False                              # until the display settings have been loaded
    words = ""                                     # what is being said right now
    notice, notice_until = "", 0.0               # what a press of the stop button did, shown for a moment
    stops = 0                                      # invalidates pending speech on stop, new chat or typed input
    interrupted = ""                               # task stopped by a partial correction, awaiting its final words
    opening = False                                # an app is being opened while the user still speaks
    running = False                                # the agent works on a request. `busy` is what the window shows, and can be ahead or behind
    halted = ""                                    # why the user stopped what the agent is at
    asides = 0                                     # counts up when what is being answered on the side is no longer wanted

    MIC_MINUTES = (3, 5, 10, 30, 0)     # quiet minutes before the microphone turns itself off; 0 is never

    def __init__(self, model: Model | None, problem: str = "", voice: bool = True, listen: bool = True):
        self.model, self.want_voice, self.want_listen = model, voice, listen
        self.ui: queue.Queue = queue.Queue()       # work for the window's own thread
        self.jobs: queue.Queue = queue.Queue()     # tasks for the agent
        self.answers: queue.Queue = queue.Queue()
        self.waiting = ""                          # "ask" or "confirm" while the agent waits for the user
        self.busy = False
        self.closing = False
        self.leaving = False         # the task closes ZeroDive too, once the rest of it is done
        self.shutdown = threading.Event()
        self.behind = 0                            # the user's window, the one ZeroDive works in
        self.ear = self.mouth = None
        self.agent: Agent | None = None
        self.ready = threading.Event()
        self.results: list = []
        try:
            self.settings = json.loads(SETTINGS.read_text("utf-8"))
        except (OSError, ValueError):
            self.settings = {}
        self.speaker = bool(self.settings.get("speaker", True))
        self.subtitles = bool(self.settings.get("subtitles", True))     # answers to questions; commands never get any
        self.voice = self.settings.get("voice") or natural.DEFAULT      # who speaks the answers
        self.mic_minutes = self.settings.get("mic_minutes")
        if self.mic_minutes not in self.MIC_MINUTES:
            self.mic_minutes = self.MIC_MINUTES[0]
        self.said: list[tuple[str, str]] = []      # the chat as shown: (kind, text)
        self.opened = False                        # the whole chat is shown, not just the last answer
        self.show_until = 0.0                      # when the card under the bar folds away
        self.words = self.hint = ""                # what is being said right now; what a button does
        self.over = False                          # the mouse is on the bar
        self.last_over = 0.0
        self.pondering = False                     # the model is thinking before it writes
        self.permit_lasts = False                  # this may be allowed for the whole task
        self.paused = False                        # the user has the mouse, so ZeroDive waits
        self.timer = ""                            # it waits for something that takes its time
        self.draft, self.last_key = False, 0.0     # is there something in the typing bar, and when it last changed
        self.missed = False                        # an answer that the open settings cover
        self.away = False                          # the bar moved aside for a drawing
        self.gave_back = 0.0                       # when the keyboard last went back to the user's window
        self.typing = 0.0                          # when the keyboard was called to the bar with TYPE_KEY; 0 when it was not
        self.unsaid: list[str] = []                # for the ears of the user, once there is a voice
        self.aloud: list[str] = []                 # for the screen reader, in a moment
        self.greeted = False
        self.screen_reader = bool(self.settings.get("screen_reader", False))       # tells everything in words, and works without a mouse
        self.reading = 0                           # which line of the chat was read last
        self._build()
        if problem:
            self._add("zerodive", problem)
            self._announce(problem.replace("Right-click this bar", f"Press {TYPE_KEY}, then {MENU_KEY}"))
        threading.Thread(target=self._work, daemon=True).start()
        if voice:
            threading.Thread(target=self._load_voice, daemon=True).start()
        threading.Thread(target=self._hotkey, daemon=True).start()
        self._poll()
        self._watch_front()
        if MAC or LINUX:
            self._permissions(True)

    # --- window ---------------------------------------------------------------------------
    def _build(self) -> None:
        self.pointer_on, self.crossed, self.had_keyboard = (False, False), 0.0, 0      # see _keep_keyboard
        r = self.root = tk.Tk(className="ZeroDive")
        r.title("ZeroDive")
        if not MAC:
            with contextlib.suppress(tk.TclError):
                r.iconbitmap(default=str(ROOT / "zerodive" / "zerodive.ico"))
        r.withdraw()
        if MAC or LINUX:
            desktop.no_frame(r)
        else:
            r.overrideredirect(True)
        u = self.unit = 1.0 if MAC else r.winfo_fpixels("1i") / 96
        px = lambda n: round(n * u)
        self.wide, self.high, self.card_wide, self.card_high = px(300), px(36), px(330), 0
        # The round shapes and their shadow are painted in a window of their own; the parts you use lie on top of it.
        self.margin = px(22)
        self.low = self.high                       # with a single line of text
        self.back = ink.Canvas(0, 0, self.card_wide + 2 * self.margin, self.high + px(8 + 560 + 22 * MOST_LINES) + 2 * self.margin)
        r.configure(bg=BG)
        r.attributes("-topmost", True)
        self.button_sound = self._icon(r, SOUND, self.toggle_speaker)
        self.button_sound.pack_configure(padx=(0, px(4)))
        self.button_mic = tk.Canvas(r, bg=BG, width=px(26), height=px(26), highlightthickness=0, cursor="hand2")
        self.button_mic.pack(side="right", padx=(px(2), px(2)))
        self._hints(self.button_mic, self.toggle_mic)
        self.button_stop = self._icon(r, STOP, self.stop)          # left of the others, so that none of them moves when it appears
        self.button_stop.hint = "Stop, and stop listening"
        self.button_stop.bind("<Button-1>", lambda _e: self.stop())           # as soon as it is pressed, not when it is let go
        self.button_stop.unbind("<ButtonRelease-1>")
        self.button_stop.pack_forget()
        box = self.entry_box = tk.Frame(r, bg=BG)
        box.pack(side="left", fill="both", expand=True, padx=(px(11), 0))
        self.line = tkfont.Font(font=font(px(15))).metrics("linespace")
        self.entry = Field(box, bg=BG, fg=INK, insertbackground=INK, relief="flat", font=font(px(15)), bd=0, highlightthickness=0, wrap="word", width=1, height=1,
                           padx=0, pady=max((self.high - 2 * px(4) - self.line) // 2, 0))
        self.entry.pack(fill="both", expand=True)
        self.status = tk.Label(box, bg=BG, fg=DIM, font=font(px(15)), anchor="w", cursor="xterm", padx=0, bd=0)   # over the empty typing bar
        self.entry.bind("<Return>", self._typed)
        self.entry.bind("<Escape>", self._escaped)
        self.entry.bind("<KeyRelease>", self._key_up)
        self.entry.bind("<<Modified>>", self._changed)
        self.entry.bind("<Tab>", lambda _e: self.entry.tk_focusNext().focus() or "break")
        self.entry.bind("<Up>", lambda _e: self._read_chat(-1))
        self.entry.bind("<Down>", lambda _e: self._read_chat(1))
        for key in ("<Command-comma>",) if MAC else ("<Shift-F10>", "<Menu>" if LINUX else "<App>"):
            self.entry.bind(key, lambda _e: self.screen_reader and (self.panel.open(keys=True) or "break"))

        self.card = tk.Toplevel(r, bg=BG)          # the last answer, or the whole chat
        self.closer = tk.Toplevel(r, bg=BG)
        self.card.title("ZeroDive card")           # a Mac finds the windows by these names
        self.closer.title("ZeroDive close")
        x = tk.Label(self.closer, bg=BG, cursor="hand2", bd=0, padx=0, pady=0)
        on_label(x, CLOSE, px(9), INK)
        x.pack(fill="both", expand=True)
        x.hint = "Close ZeroDive"
        self._hints(x, self.quit)
        for part in (self.card, self.closer):
            part.withdraw()
            part.protocol("WM_DELETE_WINDOW", self.quit)
            if LINUX or MAC and part is self.card:          # the settings in it need the keyboard
                desktop.no_frame(part)
            else:
                part.overrideredirect(True)
            part.attributes("-topmost", True)
        self.permit = tk.Canvas(self.card, bg=BG, highlightthickness=0, bd=0)       # Allow / Don't allow
        self.permit_high, self.permit_until, self.permit_heard = 0, 0.0, ""
        self.permit_question = ""
        self.text = tk.Text(self.card, bg=BG, fg=INK, relief="flat", font=font(px(14)), wrap="word", state="disabled",
                            highlightthickness=0, bd=0, padx=px(8), pady=px(3), spacing3=px(4), cursor="hand2", height=1, takefocus=0)
        self.text.pack(side="top", fill="both", expand=True)
        self.text.tag_configure("you", foreground="#bdbdbd")
        self.text.tag_configure("zerodive", foreground=INK)
        self.text.tag_configure("step", foreground="#bdbdbd", font=font(px(12)), spacing3=0)
        self.text.tag_configure("text", foreground=INK)
        self.text.tag_configure("bad", foreground="#ffb4b4")
        self.text.bind("<ButtonRelease-1>", lambda _e: self.toggle_chat())
        self.panel = Panel(self)                   # what a right-click opens
        for part in (self.entry, self.status):     # a click types, a drag moves the bar
            part.bind("<Button-1>", self._grab)
            part.bind("<B1-Motion>", self._drag)
            part.bind("<ButtonRelease-1>", self._dropped)
        # Anywhere on the bar, also between its buttons. The right button of a Mac is number 2 or 3, and Control with a click does the same.
        for press in ("<Button-2>", "<Button-3>", "<Control-Button-1>") if MAC else ("<Button-3>",):
            r.bind(press, self._menu)
            self.card.bind(press, lambda _e: self.panel.shown or self._menu())
            if press == "<Control-Button-1>":      # these have a click of their own, which comes first
                for part in (self.entry, self.status):
                    part.bind(press, lambda _e: self._menu() or "break")

        r.protocol("WM_DELETE_WINDOW", self.quit)
        # Shown once out of sight, so that it knows its width before the first text has to be measured.
        # A Mac paints nothing in a window that is on no screen, so there it is see-through instead. On Linux too.
        aside = "+0+40" if MAC or LINUX else "+-9000+-9000"
        if MAC or LINUX:
            for part in (r, self.card, self.closer):
                part.attributes("-alpha", 0.0)
        self.card.geometry(f"{self.card_wide - 2 * px(7)}x{px(100)}{aside}")
        self.card.deiconify()
        self.card.update()
        self.card.withdraw()
        if MAC or LINUX:                           # they number a window only when it is shown
            for part in (r, self.closer):
                part.geometry("60x30" + aside)
                part.deiconify()
                part.update()
            self.closer.withdraw()
        r.update_idletasks()
        self.parts = [desktop.handle(part) for part in (r, self.card, self.closer)]
        self.hwnd = self.parts[0]
        if LINUX:
            desktop.make_round(self.parts[2], 2 * px(9.5) + 1)
        for part in self.parts:
            desktop.click_through(part, False)
        desktop.on_taskbar(self.hwnd)
        place = self.settings.get("place")
        self.wanted = tuple(place) if isinstance(place, list) and len(place) == 2 else None
        self._go_home(self.wanted)
        if MAC or LINUX:
            for part in (r, self.card, self.closer):
                part.attributes("-alpha", 1.0)
        self.back.visible(True)
        r.deiconify()
        r.update()
        self._stack()
        self._show_status()
        self._animate()

    def _dress(self) -> None:
        """GNOME's extension came after us."""
        self._go_home(self.wanted)
        desktop.hide_from_capture(self.back.hwnd)
        if self.ready.is_set():
            desktop.click_through(self.overlay.hwnd, True)
        self._reachable()
        self._stack()
        threading.Thread(target=self._hotkey, daemon=True).start()

    def _stack(self) -> None:
        """The painted shapes below, the parts you use on top of them."""
        if LINUX:
            self.root.update_idletasks()           # Tk forgets a move that is still to come when GNOME tells it about the raising
        desktop.stack([self.back.hwnd, *self.parts])

    def _hover(self) -> None:
        """The close and stop buttons are there only while the mouse is on the bar."""
        x, y = desktop.cursor()
        near = round(12 * self.unit) if self.over else 0
        over = self.x - near <= x < self.x + self.wide + near and self.y - near <= y < self.y + self.high + near
        if over:
            self.last_over = time.perf_counter()
        elif self.busy and time.perf_counter() - self.last_over < 0.5:
            return                                 # the pointer may only be away for a click of our own
        if over != self.over:
            self.over = over
            self._place()
            if over:
                self.closer.deiconify()
                self._stack()
                self.button_stop.pack(side="right", fill="y", after=self.button_mic)
            else:
                self.closer.withdraw()
                self.button_stop.pack_forget()
                self.hint = ""
            self.root.update_idletasks()           # the words in the bar have less room, or more
            self._show_status()

    def _hints(self, b, action) -> None:
        def over(inside: bool):
            self.hint = b.hint if inside else ""
            self._show_status()
        b.bind("<Enter>", lambda _e: over(True))
        b.bind("<Leave>", lambda _e: over(False))
        b.bind("<ButtonRelease-1>", lambda _e: action())

    def _icon(self, parent, icon: str, action) -> tk.Label:
        b = tk.Label(parent, bg=BG, cursor="hand2", bd=0, padx=round(4 * self.unit))
        on_label(b, icon, round(16 * self.unit), DIM)
        b.hint = ""
        self._hints(b, action)
        b.pack(side="right", fill="y")
        return b

    # --- where the bar is -------------------------------------------------------------------
    def _go_home(self, place: tuple[int, int] | None = None) -> None:
        """The top centre of the screen, or where the user dragged it."""
        l, t, r, _ = desktop.monitor_rect(*desktop.cursor())
        place = place or ((l + r - self.wide) // 2, t + round(14 * self.unit))
        l, t, r, b = desktop.monitor_rect(place[0] + self.wide // 2, place[1] + self.high // 2)
        edge = round(8 * self.unit)
        self.x, self.y = min(max(place[0], l + edge), r - self.wide - edge), min(max(place[1], t + edge), b - self.high - edge)
        self.home, self.away = (self.x, self.y), False
        self._fit()

    def _pointer(self, event) -> tuple[int, int]:
        """On Linux the place in the event is reckoned from our window, which moves while it is dragged."""
        return desktop.cursor() if LINUX else (event.x_root, event.y_root)

    def _grab(self, event) -> str:
        self.held, self.dragged = (*self._pointer(event), self.x, self.y), False
        return "break"

    def _drag(self, event) -> str:
        x, y = self._pointer(event)
        dx, dy = x - self.held[0], y - self.held[1]
        if self.dragged or abs(dx) + abs(dy) > 6:
            self.dragged = True
            self.x, self.y = self.held[2] + dx, self.held[3] + dy
            self._place()
        return "break"

    def _dropped(self, event) -> str:
        if self.dragged and LINUX:
            self._drag(event)                      # the last movement is not always told, because the bar moves with it
        if self.dragged:
            self._go_home((self.x, self.y))
            self._save(place=list(self.home))
        elif not self.busy or self.waiting:
            self._type_here()
        else:
            self._type_meanwhile()
        return "break"

    def _type_meanwhile(self) -> None:
        """A click in the bar during a task. ZeroDive lets go of the keyboard first, and waits until the words are sent or the user leaves the bar:
        otherwise both would type into the same window."""
        self.typing = self.last_key = time.perf_counter()
        self._reachable()
        self._show_status()
        self.root.after(60, lambda: self.typing and self._type_here())       # a letter of its own may still be on its way

    def _changed(self, _event=None) -> None:
        """The bar grows with what is typed."""
        if not self.entry.edit_modified():
            return
        self.entry.edit_modified(False)
        self.last_key, self.draft = time.perf_counter(), bool(self.entry.get().strip())
        high = self.low + (min(self.entry.lines(), MOST_LINES) - 1) * self.line
        if high != self.high:
            self.high = high
            self._place()
        self._show_status()
        self.entry.see("insert")

    def _place(self) -> None:
        """Put the parts where the bar is, and paint the shapes behind them."""
        u, c, m = self.unit, self.back, self.margin
        px = lambda n: round(n * u)
        x, y, w, h = self.x, self.y, self.wide, self.high
        self.root.geometry(f"{w - 2 * px(7)}x{h - 2 * px(4)}+{x + px(7)}+{y + px(4)}")
        hole = (x + w - px(6), y + px(3))                     # the middle of the round close button
        half = px(9.5) if LINUX else px(5.5)                  # there the window is round, so that the whole button can be clicked
        size = 2 * half + 1 if LINUX else px(11)
        self.closer.geometry(f"{size}x{size}+{hole[0] - half}+{hole[1] - half}")
        left, top = x + (w - self.card_wide) // 2, y + h + px(8)
        screen = desktop.monitor_rect(x + w // 2, y + h // 2)
        if self.card_high and top + self.card_high > screen[3] and y - px(8) - self.card_high >= screen[1]:
            top = y - px(8) - self.card_high                  # the bar is low on the screen, so the card goes above it
        self.card_top = top
        shapes = [((x, y, x + w, y + h), min(h, self.low) / 2)]
        if self.card_high:
            self.card.geometry(f"{self.card_wide - 2 * px(7)}x{self.card_high - 2 * px(7)}+{left + px(7)}+{top + px(7)}")
            shapes.append(((left, top, left + self.card_wide, top + self.card_high), 17 * u))
        c.x, c.y = left - m, min(y, top) - m
        c.clear()
        for (l, t, r, b), radius in shapes:
            for n in range(9):                                # a soft shadow
                k = px(n * 1.5)
                c.fill((l - k, t - k + px(4), r + k, b + k + px(4)), 0, 7, radius + k)
        for (l, t, r, b), radius in shapes:
            c.fill((l - 1, t - 1, r + 1, b + 1), 0x3E3E3E, 255, radius + 1)
            c.fill((l, t, r, b), 0x585858, 255, radius)
        for grow, colour in () if not self.over else ((px(9.5) + 1, 0x3A3A3A), (px(9.5), 0x585858)):
            c.fill((hole[0] - grow, hole[1] - grow, hole[0] + grow, hole[1] + grow), colour, 255, grow)
        c.show()

    def _save(self, **changes) -> None:
        self.settings.update(changes)
        try:
            SETTINGS.write_text(json.dumps(self.settings), "utf-8")
        except OSError:
            pass                                   # only a convenience

    def _menu(self, _event=None) -> None:
        """Always there, also during a task or a question. Those wait until the settings are closed."""
        self.panel.toggle()

    def _show_part(self) -> None:
        """What the card holds: the settings, a request for permission, or the chat."""
        for part in (self.panel.frame, self.permit, self.text):
            part.pack_forget()
        part = self.panel.frame if self.panel.shown else self.permit if self.waiting == "confirm" else self.text
        part.pack(side="top", fill="both", expand=True)

    def _give_back(self) -> None:
        """The settings close during a task: the keyboard goes back to the program it works in."""
        front = desktop.foreground()
        if self.busy and not self.waiting and not self.typing and desktop.pid_of(front) in desktop.OWN_PIDS and desktop.exists(self.behind):
            desktop.activate(self.behind)

    def _settings_closed(self) -> None:
        if self.missed:                            # an answer came while the settings covered it
            self.missed = False
            self.show_until = time.perf_counter() + 10
        self._fill()
        self._show_status()

    def move_home(self) -> None:
        self._go_home()
        self._save(place=None)

    # --- for people who do not see the bar ----------------------------------------------------
    def _announce(self, text: str, whole: bool = True) -> None:
        """Something that is only shown otherwise. The screen reader reads it while the keyboard is in our own window; elsewhere
        it may not listen to us, so ZeroDive says it itself. Does nothing while screen reader support is off. On the window's thread."""
        if not text or not self.screen_reader:
            return
        if not (self.typing or self.panel.shown):
            if self.mouth and self.speaker:
                self.mouth.more = f"For the rest, press {TYPE_KEY}, then the up arrow."
                return self.mouth.say(text, whole)
            if self.want_voice and not self.mouth:
                return self.unsaid.append(text)
        if not self.aloud:
            self.root.after(60, self._read_out)    # what belongs together is read together
        self.aloud.append(text)

    def _read_out(self) -> None:
        words, self.aloud = " ".join(x if x[-1:] in ".!?\u2026" else x + "." for x in self.aloud), []
        try:
            desktop.announce(self.hwnd, words)
        except Exception as e:  # noqa: BLE001 - never at the cost of the window
            print("the screen reader could not be told:", type(e).__name__, e)

    def _speak(self, words: str, whole: bool = False) -> None:
        """An answer or a question. Without ZeroDive's own voice, the screen reader reads it."""
        if self.screen_reader:
            self._announce(words, whole)
        elif self.mouth:
            self.mouth.say(words)

    def toggle_screen_reader(self) -> None:
        self.screen_reader = not self.screen_reader
        self._save(screen_reader=self.screen_reader)
        if self.agent:
            self.agent.screen_reader = self.screen_reader
        if not self.screen_reader:
            self.typing, self.aloud, self.unsaid = 0.0, [], []
            self._reachable()
            if self.mouth:
                self.mouth.more = self.mouth.MORE
                self.mouth.say("Screen reader support is off.")
            return
        self.greeted = True
        if self.ear and self.ear.on:               # it would hear the screen reader and take that for requests
            self.ear.close()
            self._show_status()
        self._announce(f"Screen reader support is on. The microphone is off, {HOTKEY} turns it on. "
                       f"{TYPE_KEY} lets you type, and has the settings.")

    def _greet(self) -> None:
        """Once, when the voice is there."""
        if self.screen_reader and (self.unsaid or not self.greeted):
            waiting, self.unsaid = self.unsaid, []
            on = bool(self.ear and self.ear.on)
            if not self.greeted:
                waiting.append(f"ZeroDive is ready. The microphone is {'on' if on else 'off'}. {HOTKEY} turns it {'off' if on else 'on'}. "
                               f"{TYPE_KEY} lets you type instead, and has the settings.")
            self.greeted = True
            self._announce(" ".join(waiting))

    def _call_keyboard(self) -> None:
        """TYPE_KEY: the keyboard goes to the bar, from any program. A running task waits meanwhile."""
        if self.closing or self.panel.shown:
            return
        if not self.screen_reader:                 # the way to it for somebody who cannot find the settings
            return self.toggle_screen_reader()
        self.typing = time.perf_counter()
        self.reading = len(self.said)
        self._reachable()
        self._type_here()
        if self.waiting:
            self._announce(self.question)
        else:
            self._announce(("The task waits. " if self.busy else "") + "Type what you want and press Enter. "
                           f"The up arrow reads the chat, {MENU_KEY} opens the settings, Escape goes back.")

    def _return_keyboard(self) -> None:
        """Back to the program the user was in."""
        self.had_keyboard = 0
        if self.typing:
            self.typing = 0.0
            self._reachable()
            front = desktop.foreground()
            if not front or desktop.pid_of(front) in desktop.OWN_PIDS:
                behind = self.behind if desktop.exists(self.behind) else next((x.hwnd for x in desktop.windows()), 0)
                if behind:
                    desktop.activate(behind)

    def _escaped(self, _event=None) -> None:
        if self.typing and self.busy and self.agent:
            self.agent.hands.ignore_esc()          # it is for the bar; the next one stops the task
        if self.entry.get():
            self.entry.clear()
            self._announce("Cleared.")
        else:
            self._return_keyboard()

    def _key_up(self, event) -> None:
        self._show_status()
        if event.keysym in ("Left", "Right", "Home", "End"):       # a screen reader cannot look into the typing bar
            at, text = self.entry.index("insert"), self.entry.get()
            self._announce({" ": "space"}.get(text[at], text[at]) if at < len(text) else "end")

    def _read_chat(self, step: int) -> str | None:
        """The arrow keys go through what was said, one line at a time."""
        if not self.screen_reader:
            return None
        self.reading = max(0, min(len(self.said) - 1, self.reading + step))
        if self.said:
            kind, text = self.said[self.reading]
            self._announce(("You: " if kind == "you" else "") + text)
        else:
            self._announce("The chat is empty.")
        return "break"

    def _permissions(self, first: bool = False, before: tuple = ()) -> None:
        """A Mac lets ZeroDive see and click only once the user has allowed it, GNOME once it has our extension. Say what is missing until nothing is."""
        if self.closing:
            return
        missing = tuple(desktop.missing_permissions(ask=first))
        if missing != before:
            if missing and LINUX:
                self._add("bad", "GNOME has not loaded my extension yet, so I cannot see or click anything. Please log out and in again once. "
                                 "If you have not run linux/install.sh yet, do that first.")
            elif missing:
                name = "ZeroDive" if os.environ.get("ZERODIVE_APP") else "the app you started me from"
                self._add("bad", f"I need your permission first. In System Settings, Privacy & Security, open {missing[0]} and switch on {name}."
                          + (" If your Mac offers Quit & Reopen, choose it." if missing[0] == "Screen Recording" else ""))
                desktop.open_permission(missing[0])
            elif before:
                if LINUX:                          # what needed the extension before it was there
                    self._dress()
                self._add("zerodive", "Thank you, I am ready.")
        if missing:
            self.show_until = time.perf_counter() + 5
            self.root.after(1500, lambda: self._permissions(False, missing))

    # --- another model ----------------------------------------------------------------------
    def try_model(self, spec: str, effort: str, known: dict, done) -> None:
        """Ask the model one small thing first. Only one that answers replaces the model in use."""
        def work():
            keep, words, bad, refused = None, "", False, False
            same = bool(self.model and self.model.spec == spec)          # only the effort changes
            try:
                new = Model(spec, effort, known)
                try:
                    took = new.check()
                    words = f"Ready. It answered in {took:.1f} s."
                    refused = new.refused
                    if refused and same:
                        new.close()
                        raise ModelError(f"it does not accept the thinking effort \u201c{effort}\u201d")
                    if new.vision and not new.calibrated and not same:
                        self.ui.put(lambda: self.panel.progress(f"It answered. Checking how {new.title} points at things\u2026"))
                        good, _ = calibrate(new)
                        if not good and new.vision:
                            words, bad = f"It works, but it points badly at things in pictures. Buttons that {SYSTEM} can name are fine.", True
                    if refused:                # it thinks as much as it likes, and there is nothing to choose
                        known["levels"], new.levels, new.effort = [], [], ""
                    keep = new
                except ModelError as e:
                    if e.status != 429:
                        new.close()
                        raise
                    keep, words, bad = new, "Chosen, but it is busy right now or its free limit is used up.", True
            except ModelError as e:
                still = f" Still using {self.model.title}." if self.model else ""
                words, bad = f"{known['title']} did not work: {str(e)[:150].rstrip('.')}.{still}", True
                if refused:
                    words = f"{known['title']} does not accept this thinking effort. Nothing was changed."
            except Exception as e:  # noqa: BLE001 - never leave the card saying "Trying"
                words, bad = f"That did not work: {type(e).__name__}: {str(e)[:120]}", True

            def show():
                if refused and same and self.model and self.model.levels:
                    self.model.levels = [x for x in self.model.levels if x != effort]
                if keep:
                    self.model = keep
                    brain = {**known, "model": spec, "effort": keep.effort, "vision": keep.vision}
                    CHOICE.clear()
                    CHOICE.update(brain)
                    self._save(brain=brain)
                    self.jobs.put(keep)            # the agent changes over between two tasks
                done(words, bad)
            self.ui.put(show)
        threading.Thread(target=work, daemon=True).start()

    # --- another transcriber ----------------------------------------------------------------
    def hearing(self) -> str:
        """Who writes down speech, as provider:model."""
        return models.ears()

    def try_voice(self, voice: str, progress, done) -> None:
        """Speak with this voice from now on, and let the user hear it. One that does not work changes nothing."""
        def work():
            from .voice import Mouth
            title, _ = natural.VOICES.get(voice, ("The built-in voice", ""))
            mouth = self.mouth or Mouth(None, self.voice)
            problem = "" if voice == natural.BUILT_IN else mouth.natural.prepare(lambda words: self.ui.put(lambda: progress(words)))

            def show():
                if problem:
                    return done(f"{title} did not work: {problem.rstrip('.')}. Nothing was changed.", True)
                if not self.mouth:
                    self.mouth = mouth
                    mouth.enabled = self.speaker
                self.voice = mouth.voice = voice
                self._save(voice=voice)
                mouth.hush()
                mouth.say(f"Hi, I'm {title}. This is how I sound." if voice != natural.BUILT_IN else "This is how I sound.")
                done("" if self.speaker else "Chosen. The speaker is off, so you do not hear it.", False)
            self.ui.put(show)
        threading.Thread(target=work, daemon=True).start()

    def try_ears(self, spec: str, title: str, done) -> None:
        """Let it hear one second of nothing. Only one that answers replaces the one in use."""
        def work():
            ear, bad = None, False
            try:
                from .voice import services
                found = services(spec)
                part = found["live"] or found["careful"]
                if not part:
                    raise ModelError("its key is missing")
                problem = part.check()
                if problem and problem[:3] not in ("402", "429"):
                    if found["live"]:
                        part.retire()
                    raise ModelError(self._why(problem, spec))
                ear = self._new_ear(found)
                words = "Ready."
                if problem:
                    words, bad = f"Chosen, but it cannot hear you yet: {self._why(problem, spec)}.", True
            except Exception as e:  # noqa: BLE001 - never leave the card saying "Trying"
                words, bad = f"{title} did not work: {str(e)[:220].rstrip('.')}. Nothing was changed.", True

            def show():
                if ear:
                    old, on = self.ear, self.ear.on if self.ear else self.want_voice and self.want_listen
                    if old:
                        old.retire()
                    EARS.clear()
                    EARS.update(model=spec, title=title)
                    self._save(ears=dict(EARS))
                    self._use_ear(ear, on)
                done(words, bad)
            self.ui.put(show)
        threading.Thread(target=work, daemon=True).start()

    # --- asking for permission --------------------------------------------------------------
    def _plate(self, wide: int, high: int, radius: float, colour: str, ground: str = BG) -> ImageTk.PhotoImage:
        """A smooth rounded shape; Tk's own have jagged edges."""
        image = Image.new("RGB", (wide * 4, high * 4), ground)
        ImageDraw.Draw(image).rounded_rectangle((0, 0, wide * 4 - 1, high * 4 - 1), radius * 4, fill=colour)
        return ImageTk.PhotoImage(image.resize((wide, high), Image.Resampling.LANCZOS), master=self.root)

    def _draw_permit(self, question: str, until: float) -> None:
        """What ZeroDive wants to do, where, and two big buttons."""
        px = lambda n: round(n * self.unit)
        c, wide = self.permit, self.card_wide - 2 * px(7)
        self.permit_until, self.permit_heard, self.permit_art = until, "", []
        what, *rest = question.strip().split("\n")
        what = re.sub(r"^ZeroDive wants to ", "", what).strip().rstrip(".")
        where = rest.pop(0)[3:].strip('"') if rest and rest[0].startswith("in ") else ""
        what = re.sub(r'"(.*)"', "\u201c\\1\u201d", what)
        c.delete("all")

        def plate(x, y, w, h, radius, colour, tag=""):
            self.permit_art.append(self._plate(w, h, radius, colour))
            return c.create_image(x, y, anchor="nw", image=self.permit_art[-1], tags=tag)

        left, right, y = px(9), wide - px(9), px(9)
        plate(left, y, px(34), px(34), px(17), "#7a5a3c")
        on_canvas(c, left + px(17), y + px(17), SHIELD, px(17), HOT)
        x = left + px(44)
        title = c.create_text(x, y - px(1), anchor="nw", width=right - x, text=f"{what[:1].upper()}{what[1:]}?", fill=INK, font=font(px(15), True))
        bottom = c.bbox(title)[3]
        if where:
            where = where if len(where) <= 38 else where[:37] + "\u2026"
            bottom = c.bbox(c.create_text(x, bottom, anchor="nw", text=f"in {where}", fill=DIM, font=font(px(13))))[3]
        y = max(bottom, y + px(34)) + px(10)
        detail = "\n".join(rest).strip()
        if detail:                                           # the message or command itself
            words = c.create_text(left + px(10), y + px(7), anchor="nw", width=right - left - px(20), text=detail, fill=INK, font=font(px(13)))
            while c.bbox(words)[3] - y > px(150) and len(detail) > 20:
                detail = detail[:-20]
                c.itemconfigure(words, text=detail + "\u2026")
            high = c.bbox(words)[3] - y + px(8)
            plate(left, y, right - left, high, px(9), "#474747")
            c.tag_raise(words)
            y += high + px(10)
        w, h = (right - left - px(8)) // 2, px(36)

        def button(n, text, allowed, bx, w, colour, bright, ink_):
            tag = f"button{n}"
            back = plate(bx, y, w, h, px(18), colour, tag)
            usual = self.permit_art[-1]
            self.permit_art.append(self._plate(w, h, px(18), bright))
            c.create_text(bx + w / 2, y + h / 2, text=text, fill=ink_, font=font(px(14), True), tags=tag)

            def look(image, hand, item=back):
                c.itemconfigure(item, image=image)
                c.configure(cursor=hand)
            c.tag_bind(tag, "<Enter>", lambda _e, i=self.permit_art[-1], f=look: f(i, "hand2"))
            c.tag_bind(tag, "<Leave>", lambda _e, i=usual, f=look: f(i, ""))
            c.tag_bind(tag, "<ButtonRelease-1>", lambda _e, a=allowed: self._decide(a))
        button(0, "Don\u2019t allow", False, left, w, "#727272", "#828282", INK)
        button(1, "Allow", True, left + w + px(8), w, BLUE, "#b4d9fb", "#13202c")
        y += h + px(8)
        if self.permit_lasts:
            button(2, "Allow, and don\u2019t ask again in this chat", ALWAYS, left, right - left, "#6e6e6e", "#7e7e7e", INK)
            y += h + px(8)
        c.create_text(wide / 2, y, anchor="n", text="", fill="#c4c4c4", font=font(px(12)), tags="hint")
        self.permit_high = y + px(21)
        c.configure(cursor="", width=wide, height=self.permit_high)

    # --- the card under the bar -------------------------------------------------------------
    def _fit(self) -> None:
        """Make the card as high as what it shows, or fold it away."""
        shown = self.card_high > 0
        if self.panel.shown:
            self.card_high = self.panel.high + 2 * round(7 * self.unit)
        elif self.waiting == "confirm":
            self.card_high = self.permit_high + 2 * round(7 * self.unit)
        elif self.said and (self.opened or self.waiting or time.perf_counter() < self.show_until):
            u = self.unit
            if not shown:
                self.card.geometry(f"{self.card_wide - 2 * round(7 * u)}x{round(100 * u)}")
                self.card.update_idletasks()
            tall = self.text.count("1.0", "end", "update", "ypixels") or 0
            tall = (tall[0] if isinstance(tall, tuple) else tall) + round(22 * u)
            self.card_high = min(tall, round((420 if self.opened or any(kind == "text" for kind, _ in self._shown()) else 190) * u))
        else:
            self.card_high = 0
        self._place()
        if bool(self.card_high) != shown:
            if self.card_high:
                self.card.deiconify()
                self._stack()
            else:
                self.card.withdraw()

    def _shown(self) -> list[tuple[str, str]]:
        """The last request and its answer; everything when the chat is opened."""
        shown = self.said
        if not self.opened:
            last = max((i for i, (kind, _) in enumerate(shown) if kind == "you"), default=0)
            shown = [x for x in shown[last:] if x[0] != "step" or x is shown[-1]]
        return shown

    def _fill(self) -> None:
        shown = self._shown()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for n, (kind, text) in enumerate(shown):
            self.text.insert("end", text + ("\n" if n < len(shown) - 1 else ""), kind)
        self.text.configure(state="disabled")
        self._fit()
        self.text.see("end" if self.opened or not any(kind == "text" for kind, _ in shown) else "1.0")       # a long answer is read from its start

    def _add(self, kind: str, text: str, show: bool | None = True, aloud: bool = True) -> None:
        """`show`: False only keeps it in the chat and folds the card away; None leaves the card as it is.
        `aloud`: a problem is also told to people who do not see the card."""
        if kind == "bad" and aloud:
            self._announce(text)
        self.said = self.said[-400:] + [(kind, text.strip())]
        if show is not None:
            self.missed = bool(show and self.panel.shown)
            self.show_until = time.perf_counter() + max(7, min(180 if kind == "text" else 25, 4 + len(text) / (10 if kind == "text" else 14))) if show else 0    # time to read it
        self._fill()

    def _subtitled(self, task: str, during: str = "") -> bool:
        return self.subtitles and (wants_answer(task) or bool(during) and wants_answer(during))

    def toggle_subtitles(self) -> None:
        self.subtitles = not self.subtitles
        self._save(subtitles=self.subtitles)
        if not self.subtitles:
            self.words, self.show_until = "", 0
            self._fit()
        self._show_status()

    def set_mic_minutes(self, minutes: int) -> None:
        self.mic_minutes = minutes
        self._save(mic_minutes=minutes)
        if self.ear:
            self.ear.last_voice = time.perf_counter()        # the new time starts now

    def toggle_chat(self) -> None:
        self.opened = not self.opened
        if not self.opened:
            self.show_until = 0
        self._fill()
        self._show_status()

    def show_chat(self, on: bool) -> None:
        """Said by the user. Hidden, no words appear below the bar any more; what they ask to have in writing still does."""
        self.opened = on
        if self.subtitles != on:
            self.toggle_subtitles()
        if not on:
            self.show_until = 0
        self._fill()
        self._fit()
        self._show_status()

    def toggle_speaker(self) -> None:
        self.set_speaker(not self.speaker)
        self._announce(f"My voice is {'on' if self.speaker else 'off'}.")

    def set_speaker(self, on: bool) -> None:
        self.speaker = on
        if self.mouth:
            self.mouth.enabled = self.speaker
            if not self.speaker:
                self.mouth.hush()
            self.mouth.prepare()
        self._save(speaker=self.speaker)
        self._show_status()
        if self.hint:
            self.hint = self.button_sound.hint
            self._show_status()

    def _type_here(self, _event=None) -> None:
        self.keyboard_to(self.root, self.hwnd, self.typing)
        self.entry.focus_set()

    def keyboard_to(self, part, hwnd: int, surely=False) -> None:
        """One of our windows gets the keyboard, because the user wants to type there."""
        if not LINUX:
            part.focus_force()
        if MAC or LINUX or surely:
            desktop.take_keyboard(hwnd)
        if LINUX:
            desktop.keeps_keyboard(hwnd)

    def _show_status(self) -> None:
        """The line in the empty typing bar, and the icons."""
        on = bool(self.ear and self.ear.on)
        self.button_mic.hint = "Stop listening" if on else "Talk to ZeroDive"
        on_label(self.button_sound, SOUND if self.speaker else SOUND_OFF, round(16 * self.unit), DIM if self.speaker else HOT)
        self.button_sound.hint = "Turn my voice off" if self.speaker else "Turn my voice on"
        words, colour = self.words, INK
        if self.busy and self.halted:              # before the hint: the mouse is still on the button that was pressed
            words, colour = "Stopping\u2026", HOT
        elif self.notice:
            words, colour = self.notice, HOT
        elif self.hint:
            words, colour = self.hint, DIM
        elif words:
            room = max(20, round(self.entry_box.winfo_width() / self.unit / 7.4))
            words = "\u2026" + words[-room:] if len(words) > room else words      # the newest words matter
        elif self.waiting:
            words, colour = "Say yes or no" if self.waiting == "confirm" else "Say or type your answer", BLUE
        elif self.busy and self.panel.shown:
            words, colour = "Paused for the settings", HOT
        elif self.busy and self.typing:
            words, colour = "Paused while you type\u2026", HOT
        elif self.busy and self.paused:
            words, colour = "Waiting for your input to finish", HOT
        elif self.busy and self.timer:
            words, colour = self.timer, BLUE
        elif self.busy:
            words, colour = 'Thinking\u2026 Esc to stop' if self.pondering else 'Working\u2026 Esc to stop', BLUE
        elif self.want_voice and not self.ear:
            words, colour = "Starting voice\u2026", DIM
        else:
            words, colour = "Listening\u2026" if on else "Control computer", DIM
        if self.entry.get():
            self.status.place_forget()
        else:
            self.status.configure(text=words, fg=colour)
            self.status.place(x=2, y=0, relheight=1, relwidth=1)

    def _animate(self) -> None:
        """While ZeroDive listens, the microphone becomes a wave that moves with your voice."""
        if self.closing:
            return
        self._hover()
        if self.notice and time.perf_counter() > self.notice_until and not (self.busy and self.halted):
            self.notice = ""
            self._show_status()
        pondering = bool(self.busy and self.model and self.model.thinking)
        if pondering != self.pondering:
            self.pondering = pondering
            self._show_status()
        c, u, now = self.button_mic, self.unit, time.perf_counter()
        c.delete("all")
        if self.ear and self.ear.on:
            loud = min(1.0, (self.ear.level * 14) ** 0.6)
            for i in range(5):
                h = max(0.14, min(1, 0.14 + loud * (0.5 + 0.4 * math.sin(now * 13 + i * 1.7)))) * 10 * u
                x = (4 + i * 4.5) * u
                c.create_line(x, 13 * u - h, x, 13 * u + h, width=round(2.4 * u), capstyle="round", fill=BLUE)
        else:
            on_canvas(c, 13 * u, 13 * u, MIC, round(17 * u), DIM)
        if self.waiting == "confirm":
            left = max(0, math.ceil(self.permit_until - now))
            self.permit.itemconfigure("hint", text=(self.permit_heard or "Or say yes, no, or what to do instead") + f"  \u00b7  {left} s")
        self.root.after(45, self._animate)

    def _partial(self, text: str) -> None:
        self.words = text if self.subtitles else ""
        self._show_status()

    def _transcript(self, text: str) -> None:
        if not self.subtitles or self.waiting:
            return
        self._partial(text)
        self.root.after(2400, lambda: self.words == text and self._partial(""))

    def _poll(self) -> None:
        for _ in range(50):
            try:
                action = self.ui.get_nowait()
            except queue.Empty:
                break
            action()
        if self.closing:
            return
        if LINUX:
            self._keep_keyboard()
        if self.panel.shown:
            front = desktop.foreground()
            if front == self.parts[1]:
                self.panel.focused = True
            elif self.panel.focused and front and front != self.parts[0]:
                self.panel.close()                     # the user clicked somewhere else
        elif not self.opened and not self.waiting and self.card_high and time.perf_counter() > self.show_until:
            x, y = desktop.cursor()
            l, t = self.x - round(15 * self.unit), min(self.y, self.card_top)
            if self.busy or l <= x < l + self.card_wide and t <= y < t + self.high + self.card_high + 10:
                self.show_until = time.perf_counter() + 1      # still in use
            else:
                self._fit()
        if self.typing and time.perf_counter() - self.typing > 1 and not self.panel.shown and desktop.pid_of(desktop.foreground()) not in desktop.OWN_PIDS:
            self.typing = 0.0                      # the user went to another window
            self._reachable()
            self._show_status()
        if self.typing and self.busy and not (self.draft or self.waiting or self.screen_reader or self.panel.shown) and time.perf_counter() - self.last_key > 30:
            self._return_keyboard()                # a click in the bar, and then nothing: the task must not wait for ever
            self._show_status()
        if self.away and not self.panel.shown and self.agent and not self.agent.runner.marks:
            self._go_home(self.home)
        if MAC and self.busy and time.perf_counter() - self.gave_back > 0.5:
            self.gave_back = time.perf_counter()   # a click on our own buttons takes the keyboard there
            self._give_back()
        if self._mic_is_idle():
            self.ear.close()
            self._add("step", f"The microphone turned itself off after {self.mic_minutes} quiet minutes.")
            self._show_status()
        self.root.after(30, self._poll)

    def _keep_keyboard(self) -> None:
        """GNOME may give the keyboard to another window only because the pointer comes to one of ours or leaves it. Nobody has clicked there,
        so we take it back: the settings stay open, and what is being typed still arrives in the bar."""
        now, (x, y), front = time.perf_counter(), desktop.cursor(), desktop.foreground()
        bar = self.x <= x < self.x + self.wide and self.y <= y < self.y + self.high
        left = self.x + (self.wide - self.card_wide) // 2
        card = bool(self.card_high) and left <= x < left + self.card_wide and self.card_top <= y < self.card_top + self.card_high
        if (bar, card) != self.pointer_on:
            self.pointer_on, self.crossed = (bar, card), now
        if desktop.held_buttons():
            self.crossed = 0.0                     # a click may give the keyboard away
        had, self.had_keyboard = self.had_keyboard, front if front in self.parts[:2] else 0
        if had and not self.had_keyboard and now - self.crossed < 0.4:
            if had == self.parts[1] and self.panel.shown:
                self.keyboard_to(self.card, had)
            elif had == self.parts[0] and (self.panel.shown or not self.busy):
                self.keyboard_to(self.root, had)
            else:
                return
            self.had_keyboard = had

    def _mic_is_idle(self) -> bool:
        ear = self.ear
        return bool(ear and ear.on and (not self.busy or self.typing_along) and self.mic_minutes) and time.perf_counter() - ear.last_voice > 60 * self.mic_minutes

    def _watch_front(self) -> None:
        """Remember which window the user was in, by handle only. Nothing is read from it."""
        if not self.closing:
            front = desktop.foreground()
            if front and desktop.pid_of(front) not in desktop.OWN_PIDS and desktop.title(front):
                self.behind = front
            self.root.after(150, self._watch_front)

    # --- what the user says or types --------------------------------------------------------
    def _typed(self, _event=None) -> str:
        text = self.entry.get().strip()             # spaces inside a quotation belong to the user
        self.entry.clear()
        self.draft = False
        if text:
            self.submit(text)
            self._return_keyboard()
        return "break"                             # no new line

    def heard(self, text: str, over: bool = False, sentence=None) -> None:            # from the ear's thread
        stops = self.stops
        def deliver():
            if stops == self.stops:
                if sentence:
                    self._heard(text, over, sentence)
                else:
                    self.submit(text, spoken=True, over=over)
        self.ui.put(deliver)

    def _heard(self, text: str, over: bool, sentence) -> None:
        """`text` is a first draft. The exact words follow within about a second, and may still grow when the user talks on."""
        now = self.typing_along
        if now and (not now.ended or any(s.sentence is sentence for s in now.said)):
            now.expect(sentence)                   # in the order in which they were said
            threading.Thread(target=lambda: now.hear(sentence.take(), sentence, done=True), daemon=True).start()
            return
        if getattr(sentence, "planning", False):
            return  # the existing turn is waiting on this same sentence
        words = plain(text)
        if means_stop(words) or self._halts(words):      # stopping cannot wait, and a needless stop does no harm
            sentence.taken = True
            return self.submit(text, spoken=True, over=over)
        if len(words.split()) > 1 and not (over or self.busy or self.waiting or self.interrupted or MIC_QUESTION.fullmatch(words)) and all(isinstance(x, Early) for x in list(self.jobs.queue)) and words not in NEW_CHAT and not quit_wish(text):
            self.busy, self.timer = True, ""
            self.jobs.put((text, "", sentence))    # get ready with the draft; nothing is done before the exact words are there
            return

        stops = self.stops

        def wait():
            exact = sentence.take(quiet=1.5 if self.busy and not self.interrupted else 0, complete=complete)
            def finish():
                if stops == self.stops:
                    self.submit(exact, spoken=True, over=over)
                elif not self.interrupted:
                    self.submit("", spoken=True, over=over)  # clear the old transcript, preserve any newer correction
            self.ui.put(finish)
        threading.Thread(target=wait, daemon=True).start()

    def _exact(self, sentence) -> str:
        """For the agent: the exact words of the request it is getting ready for, or "" when they are no request."""
        stops = self.stops
        if sentence.planning:
            text = sentence.take(seconds=55, cancelled=lambda: stops != self.stops or self.agent.hands.stopped or self.typing_along)
        else:
            text = sentence.take(cancelled=lambda: stops != self.stops or self.typing_along, complete=complete)
        if stops != self.stops:
            return ""
        words = plain(text)
        if not words or dictation.begins(text, True) is not None or means_stop(words) or words in NEW_CHAT or MIC_QUESTION.fullmatch(words) or voice_wish(text)[0] is not None or chat_wish(text) is not None or quit_wish(text):
            self.ui.put(lambda: stops == self.stops and self.submit(text, spoken=True))
            return ""
        self.doing = text
        self.ui.put(lambda: (self._transcript(text), self._add("you", text, self._subtitled(text, ""))))
        return text

    def submit(self, text: str, spoken: bool = False, over: bool = False) -> None:
        """`over`: it was said while ZeroDive itself was talking, so it could be ZeroDive's own voice."""
        self._partial("")
        words = plain(text)
        if not words:
            self.interrupted = ""
            return
        if words in NEW_CHAT:                      # also in the middle of a task or a question
            return self.new_chat()
        if quit_wish(text):                        # "close ZeroDive": also in the middle of a task or a question
            return self.quit()
        wish, rest = voice_wish(text)
        if wish is not None:                       # done right here and without a word: a task that runs goes on
            self._add("you", text, None)
            self.set_speaker(wish)
            self._add("step", "My voice is on." if wish else "My voice is off. Say \u201cunmute yourself\u201d or click the speaker to turn it on.")
            if not rest:
                return
            text, words = rest, plain(rest)
        chat = chat_wish(text)
        if chat is not None:
            return self.show_chat(chat)
        if means_stop(words) or self._halts(words):
            self.stops += 1
            asked, self.waiting = self.waiting, ""
            self._halt("you said stop")
            if asked:
                self.answers.put(None)
            return
        if not spoken:
            self.stops += 1                        # a late transcript must not override this request or answer
        if self.waiting == "confirm":
            answer = permission(text, self.permit_question, over)
            if answer is None:
                self.permit_heard = f'I heard \u201c{text[:24]}\u201d. Say yes or no'
                return
            if isinstance(answer, str):            # neither yes nor no: it is not done, and the task goes on with these words
                self._add("you", text, None)
            self._decide(answer)
            return
        if self.waiting == "ask":
            self._add("you", text, None)
            self.waiting = ""
            self.answers.put(text)
            return
        if (self.busy or self.interrupted) and words in {"no", "nope", "don't", "dont"}:
            self.stops += 1
            return self._halt("you said no")
        if self.mouth:
            self.mouth.hush()
        if dictation.begins(text, True) is not None and self.agent and self.ear and self.ear.on:
            self._add("you", text, None)
            whole = object()                       # this request, which is over
            return self._type_along(whole).hear(text, whole, done=True)
        if MIC_QUESTION.fullmatch(words):
            self._add("you", text, self._subtitled(text))
            self._tell("Yes, I'm listening." if self.ear and self.ear.on else "The microphone is off.")
            return
        if spoken and (self.busy or over) and len(words.split()) < 2 and (over or not steering(text)):
            self._add("step", f'Heard "{text}".', None)  # a stray word must not interrupt the work
            return
        if not self.agent:                         # still starting
            self._add("you", text, self._subtitled(text))
            return self.jobs.put((text, "", None, spoken))
        delay = self.agent.rhythm_delay
        if self.busy and delay is not None and re.fullmatch(
                r"(?:(?:i mean|please|keep playing|don'?t stop playing|do not stop playing|and) )*"
                r"(?:(?:why did you|why do you|when did you) (?:start|stop) playing(?: so)?(?: late)?"
                r"(?: i mean)? ?)+", words):
            self._add("you", text, self._subtitled(text))
            self._tell(f"I started the rhythm player {delay:.1f} seconds into your request. "
                       "It waits for a closing ring before pressing. I'm still watching the game.")
            return
        if self.busy and not self.interrupted and self.doing and self.agent.model and self.jobs.empty() and beside(text):
            self._add("you", text, self._subtitled(text))
            return self._aside_of(text, spoken)
        self._add("you", text, self._subtitled(text, self._interrupt(text, spoken)))
        if spoken:
            self._transcript(text)

    def stop(self) -> None:
        """The stop button: end the task, a question, the talking and what is being said right now, and turn the microphone off.
        ZeroDive hears nothing until the microphone button is clicked. The bar stays."""
        self.stops += 1
        listening, self.want_listen = bool(self.ear and self.ear.on), False    # also when the voice is still being loaded
        active = bool(listening or self.busy or self.running or self.opening or self.waiting or self.words or not self.jobs.empty()
                      or getattr(self.mouth, "saying", False) or self.agent and (self.agent.runner.marks or self.agent._pursuing))
        self.notice, self.notice_until = "Stopped. Mic is off" if active else "Nothing to stop", time.perf_counter() + 1.5
        if self.ear:
            self.ear.close() if listening else self.ear.forget()
        self._partial("")
        asked, self.waiting = self.waiting, ""
        self._halt("you pressed stop")
        if asked:
            self.answers.put(None)                 # after the stop, so that this is no answer
        self._show_status()

    def _halts(self, words: str) -> bool:
        """"Wait" and "don't do it" end what runs. As the answer to a question they mean something else."""
        return bool((self.busy or self.interrupted) and not self.waiting and means_halt(words))

    def _halt(self, reason: str) -> None:
        self.interrupted, self.typing_along = "", None
        if self.mouth:
            self.mouth.hush()
        self.asides += 1                           # what is being answered on the side is over too
        waiting = []
        while not self.jobs.empty():               # also what was still to come
            waiting.append(self.jobs.get_nowait())
        for job in waiting:
            if isinstance(job, Model) or job == FORGET:      # but a newly chosen model stays chosen
                self.jobs.put(job)
            elif self._is_request(job) and job[2] and not self.running:
                self.busy = False                  # it was only getting ready for this one
                self._show_status()
        if (self.busy or self.opening or self.running) and self.agent:
            self.halted = reason
            self.agent.hands.stop(reason)
        if not (self.busy or self.running) and self.agent:
            self.jobs.put(None)                    # take the drawings off the screen, and let go of the goal

    def _peeked(self, text: str, paused: bool) -> bool:            # from the ear's threads
        """A partial correction can stop input. Its replacement action always waits for the final transcript."""
        if not self.agent or self.waiting or self.interrupted or getattr(self, "_speech_turn", self.stops) != self.stops:
            return False
        if self.busy:
            words = plain(text)
            if not (paused and means_halt(words) or re.match(
                    r"^(?:(?:please|okay|ok|now|hey|zero dive|zerodive) )*(?:stop (?:now|it|that|playing)|"
                    r"(?:no )?not (?:this|that|there)|wrong (?:one|button|window|level)|go back|quit (?:this|the)|"
                    r"(?:don't|do not) (?:click|press|type|send|search|scroll|open|close|play|restart|reset))\b", words)):
                return False
            doing, turn = self.doing, self.asides
            self.ui.put(lambda: self._cut_off(doing, turn))
            return True
        if re.search(r"\b(?:no|not|don't|never|instead|wait|stop|cancel|actually|unless|until|if)\b", plain(text)):
            return False
        name = opens_first(text, paused) or opens_first(plain(text), paused)
        apps = self.agent.runner.apps
        title = apps.exact(name) if name else ""
        if not title and not paused and (name := opens_first(plain(text), True)):     # "open Brave", and more is still to come
            title = apps.sure(name)
        motion = "" if title else early_motion(text, paused)
        generation = self.stops
        if title or motion:
            self.ui.put(lambda: generation == self.stops and self._open_early(title, motion))
        return bool(title or motion)

    typing_along = None                            # the dictation that is going on

    def _dictate(self, text: str, paused: bool, sentence) -> bool:         # from the ear's threads
        """"Keep typing as I speak": from there on, what is said is text for the program in front. True when this sentence is that."""
        now = self.typing_along
        if now and (not now.ended or any(s.sentence is sentence for s in now.said)):
            sentence.taken = True                  # what is said after a pause is a sentence of its own
            now.hear(text, sentence, sure=paused)
            return True
        if (not self.agent or self.waiting or self.closing or self.typing or self.draft or self.panel.shown
                or getattr(self, "_speech_turn", self.stops) != self.stops):
            return False
        if dictation.begins(text) is None:
            return not self.busy and dictation.might_begin(text)
        sentence.taken = True
        self._type_along(sentence).hear(text, sentence, sure=paused)
        return True

    def _type_along(self, sentence):
        now = self.typing_along = dictation.Dictation(sentence, lambda: now is self.typing_along and bool(self.ear and self.ear.on))
        generation = self.stops

        def begin():
            if generation != self.stops or self.closing or self.typing_along is not now:
                return
            self.asides += 1
            if self.busy:                          # it only got ready for the first words of this, or it is something older
                self.agent.hands.stop(NEW_WORDS)
            self._unfinished()                     # nor does anything wait in a line
            self.jobs.put(now)
            self._add("step", "I type what you say. To end it, say \u201cstop typing\u201d or press Esc.")
        self.ui.put(begin)
        return now

    def _run_dictation(self, now) -> None:         # on the agent's thread
        def begin():
            self.busy, self.timer = True, "Typing what you say\u2026"
            self._reachable()
            self._show_status()
        self.ui.put(begin)
        self._go_behind()
        start = time.perf_counter()
        try:
            problem = now.run(self.agent) if now is self.typing_along else ""
        except Stopped as e:
            problem = "" if str(e) in (NEW_WORDS, "you pressed stop", "you pressed Esc", "you said stop") else str(e)
        except Exception as e:  # noqa: BLE001 - keep the window alive, and say what went wrong
            problem = f"{type(e).__name__}: {e}"
        if now is self.typing_along:
            self.typing_along = None
        self._log_speech(by="dictation", pieces=now.count, seconds=round(time.perf_counter() - start, 1), **({"problem": problem} if problem else {}))

        def end():
            self.busy, self.timer = False, ""
            self._reachable()
            self._add("bad" if problem else "step", f"I could not type along: {problem}." if problem else "I stopped typing along.", True if problem else False)
            self._show_status()
        self.ui.put(end)

    sofar = None                                   # the steps of the present sentence that are being done already

    def _progress(self, text: str, paused: bool, sentence) -> bool:       # from the ear's threads
        """Do every step as soon as it has been said. True when this sentence is done that way."""
        mine = self.sofar and self.sofar.sentence is sentence
        if (not self.agent or not self.agent.model or self.waiting or self.interrupted or not mine and (self.busy or self.agent._pursuing)
                or getattr(self, "_speech_turn", self.stops) != self.stops):
            return False
        words, begins = first_steps(text, paused)
        generation = self.stops

        def go():
            now = self.sofar
            if generation != self.stops or self.closing or self.waiting or sentence.taken:
                return
            if now and now.sentence is sentence:
                if len(words) <= len(now.words):
                    return
                if now.ended and self.busy:
                    return                         # the request itself is being done by now
                now.words = words
                if not now.ended:
                    return                         # the one that runs goes on with it
            elif self.busy or self.typing or self.draft or self.panel.shown or not all(isinstance(x, Early) for x in list(self.jobs.queue)):
                return
            now = self.sofar = Sofar("", time.perf_counter(), generation=generation, words=words, sentence=sentence)
            now.over = lambda: self._is_over(now)
            self.jobs.put(now)
        if words:
            self.ui.put(go)
        return bool(begins or mine)

    def _is_over(self, so_far) -> bool:
        """Must the early steps make way? Not when the whole sentence turns out to be just these steps."""
        if so_far.generation != self.stops or self.closing or self.interrupted:
            return True
        for job in list(self.jobs.queue):
            if self._is_request(job):
                whole = job[2].known() if job[2] and job[2] is so_far.sentence else None
                if whole is None or whole and plain(first_steps(whole, True)[0]) != plain(so_far.words):
                    return True
        return False

    def _do_early(self, task) -> None:
        self.opening = True
        try:
            while not task.over():
                words = task.words
                self.agent.begin(task)
                self._log_speech(by="early steps", action=words, confirmed=bool(self.agent._finished), seconds=round(time.perf_counter() - task.at, 2))
                if task.words == words or not self.agent._finished:
                    break
        except Exception as e:  # noqa: BLE001 - the whole request still comes
            print("could not begin early:", type(e).__name__, e)
        finally:
            task.ended, self.opening = True, False

    def _may_ask(self) -> bool:
        """Is it worth asking the online service in the middle of a sentence? During a task it may be a correction."""
        return not (self.waiting or self.interrupted or self.typing or self.draft or self.panel.shown or self.closing or not self.agent)

    def _preview(self, text, sentence):
        """Use the regular model for any stable request. No model output runs on a draft."""
        generation = self.stops
        def begin():
            if (generation != self.stops or generation != getattr(self, "_speech_turn", generation)
                    or sentence.taken or sentence.text is not None or self.closing or self.busy
                    or self.waiting or self.interrupted or self.typing or self.draft or self.panel.shown
                    or not self.agent or not self.agent.model or not all(isinstance(x, Early) for x in list(self.jobs.queue))
                    or means_stop(text) or plain(text) in NEW_CHAT or MIC_QUESTION.fullmatch(plain(text))
                    or voice_wish(text)[0] is not None or chat_wish(text) is not None or quit_wish(text)):
                return
            sentence.planning = True
            self.busy, self.timer = True, ""
            self.jobs.put((text, "", sentence))
        self.ui.put(begin)

    def _cut_off(self, doing: str, turn: int) -> None:
        """From the UI thread. The original task may have ended since the partial was heard."""
        if self.busy and self.doing == doing and self.asides == turn and not self.waiting and self.jobs.empty():
            self.interrupted = doing
            self.asides += 1
            self.agent.hands.stop(NEW_WORDS)

    def _open_early(self, title: str, motion: str = "") -> None:
        if self.closing or self.busy or self.waiting or self.typing or self.draft or self.panel.shown or not self.jobs.empty():
            return
        self._partial(motion or f"Opening {title}\u2026")
        self.jobs.put(Early(title, time.perf_counter(), motion, self.stops))

    def _aside_of(self, text: str, spoken: bool) -> None:
        """"Keep playing, and write on the screen how you do it": the task goes on while that is done."""
        turn, doing = self.asides, self.doing

        def answer():
            try:
                done = self.agent.aside(text, doing, lambda: turn == self.asides, spoken)
            except Exception:  # noqa: BLE001 - then it is done the usual way
                done = False
            if not done:
                self.ui.put(lambda: turn == self.asides and self._interrupt(text, spoken))
        threading.Thread(target=answer, daemon=True).start()

    def _interrupt(self, text: str, spoken: bool) -> str:
        """Nothing waits in a line: the running task ends at once, and the new one knows about it and finishes both if they belong together."""
        self.asides += 1                           # newer words replace what is still being thought about on the side
        with self.agent.turning:
            during = self._unfinished()
            if self.busy:
                self.agent.hands.stop(NEW_WORDS)
            self.jobs.put((text, during, None, spoken))
        return during

    def _unfinished(self) -> str:
        """What is running, and what was said but has not begun yet. The latter is taken out of the line."""
        waiting = []
        while not self.jobs.empty():
            waiting.append(self.jobs.get_nowait())
        active, self.interrupted = self.interrupted or (self.doing if self.busy else ""), ""
        words = [active] if active else []
        for job in waiting:
            if isinstance(job, Early) and job.generation != self.stops:
                continue
            if self._is_request(job):
                if Instructions.read(job[0]).replace:
                    words = [job[0]]
                    continue
                words += [w for w in (job[1], job[0]) if w and w not in words]
            else:
                self.jobs.put(job)
        return " ... ".join(words)[-6000:]

    @staticmethod
    def _is_request(job) -> bool:
        return isinstance(job, tuple) and len(job) > 2       # not a new model, a new chat or the end

    def _ignored(self, going_on: str) -> None:            # from the agent's thread
        """The last words were not meant for ZeroDive: take them off the card as well."""
        if going_on:
            self.doing = going_on

        def forget():
            last = max((i for i, (kind, _) in enumerate(self.said) if kind == "you"), default=None)
            if last is not None:
                del self.said[last]
            if not self.opened:
                self.show_until = 0
            self._fill()
        self.ui.put(forget)

    def new_chat(self) -> None:
        """Stop what is running, and forget the chat, the goal and the screenshots."""
        self.interrupted = ""
        self.stops += 1
        waiting = []
        while not self.jobs.empty():
            waiting.append(self.jobs.get_nowait())
        for job in waiting:
            if isinstance(job, Model):
                self.jobs.put(job)
        self.asides += 1
        if self.agent and (self.busy or self.waiting or self.opening or self.running):
            self.halted = NEW_CHAT_ASKED
            self.agent.hands.stop(NEW_CHAT_ASKED)
            if self.waiting:
                self.waiting = ""
                self.answers.put(None)
        if self.mouth:
            self.mouth.hush()
        self.jobs.put(FORGET)                      # on the agent's own thread, once the task has ended
        self.said.clear()
        self._add("step", "New chat.", False)

    def toggle_mic(self) -> None:
        if not self.ear:
            self.want_listen = self.want_voice       # it begins once the voice is loaded
            return
        try:
            self.ear.close() if self.ear.on else self.ear.open()
        except Exception as e:  # noqa: BLE001 - no microphone, or the privacy settings block it
            self._add("bad", f"The microphone did not open: {e}")
        self.words = ""
        self._announce("Listening." if self.ear.on else "The microphone is off.")
        self._show_status()
        if self.hint:
            self.hint = self.button_mic.hint
            self._show_status()

    # --- questions from the agent (called on its thread) ------------------------------------
    def _ask(self, question: str) -> str:
        return self._wait("ask", question, 180) or "(no answer)"

    def _write_out(self, text: str) -> None:
        """Text that the user asked for. It is always shown, also when subtitles are off, and not read aloud."""
        self.ui.put(lambda: (self._add("text", text, True), self.screen_reader and self._announce(text)))

    def _tell(self, words: str) -> None:
        """An answer in the middle of a task that goes on."""
        self.ui.put(lambda: self._add("zerodive", words, True if self.subtitles else None))
        self.ui.put(lambda: self._speak(words))

    def _confirm(self, question: str) -> bool | str:
        """True, False, or what the user wants instead."""
        question, _, choices = question.partition("\n\nAllow it")
        self.permit_lasts = "for this task" in choices       # money, for example, is asked for every time
        answer = self._wait("confirm", question, 180 if self.screen_reader else 60)       # listening to it takes longer
        return answer if isinstance(answer, str) else answer is True

    def _wait(self, kind: str, question: str, seconds: float):
        while not self.answers.empty():
            self.answers.get_nowait()
        while self.panel.shown:                    # a question must be seen
            self.agent.hands.sleep(0.05)

        def show():
            self.waiting = kind
            self.question = question if kind == "ask" else f"{question} Allow it? Yes or no?"     # with the whole command or message in it
            if self.screen_reader:
                self._announce(self.question if self.ear and self.ear.on or self.typing else f"{self.question} {TYPE_KEY} lets you type the answer.")
            elif self.mouth:
                self.mouth.say(question.split("\n")[0] + (" Allow it?" if kind == "confirm" else ""))
            if kind == "confirm":
                self.permit_question = question
                self._draw_permit(question, time.perf_counter() + seconds)
            self._show_part()
            self._reachable()
            self._add("zerodive", question)
            self._show_status()
        self.ui.put(show)
        try:
            end = time.perf_counter() + seconds
            while True:
                before = time.perf_counter()
                try:
                    answer = self.answers.get(timeout=0.1)
                    break
                except queue.Empty:
                    now = time.perf_counter()
                    if self.panel.shown:           # the time stands still while the settings cover the question
                        end += now - before
                        self.permit_until += now - before
                    elif now > end:
                        return None
            self.agent.hands.check()               # a new chat, or closing, ends the task instead of answering
            return answer
        finally:
            def hide():
                self.waiting = ""
                self.show_until = 0                # the question has been answered
                self._show_part()
                self._fit()
                self._reachable()
                self._show_status()
            self.ui.put(hide)

    def _decide(self, allowed: bool | str) -> None:
        if self.waiting == "confirm":
            self.waiting = ""
            self.answers.put(allowed)

    # --- the agent's thread -----------------------------------------------------------------
    def _reachable(self) -> None:
        """While ZeroDive works, the card lets clicks through, unless it asks something or shows the settings.
        The bar's buttons still work, without taking the keyboard."""
        yes = bool(not self.busy or self.waiting or self.panel.shown or self.typing)
        bar, card, closer = self.parts
        desktop.click_through(card, not yes)
        for part in (bar, closer):
            desktop.never_active(part, not yes)

    def _pause(self, paused: bool) -> None:
        def show():
            self.paused = paused
            self._show_status()
        self.ui.put(show)

    def _timer(self, left: float | None, what: str) -> None:
        words = f"Waiting, about {spell(left)} left" if left is not None else "Waiting for it to finish" if what else ""

        def show():
            if words != self.timer:
                self.timer = words
                self._show_status()
        self.ui.put(show)

    def _on_bar(self, x: int, y: int) -> bool:
        edge = round(12 * self.unit)
        return self.x - edge <= x < self.x + self.wide + edge and self.y - edge <= y < self.y + self.high + edge

    def _covered(self) -> list[tuple[int, int, int, int]]:
        """The bar and its card, with their shadows, for ZeroDive's own pictures of the screen to leave out."""
        edge = round(16 * self.unit)
        parts = [(self.x, self.y, self.x + self.wide, self.y + self.high)]
        if self.card_high:
            left = self.x + (self.wide - self.card_wide) // 2
            parts.append((left, self.card_top, left + self.card_wide, self.card_top + self.card_high))
        return [(l - edge, t - edge, r + edge, b + edge) for l, t, r, b in parts]

    @contextlib.contextmanager
    def _aside(self, *points):
        """Let a click of our own reach what lies under the bar."""
        bar = [self.parts[0], self.parts[2]] if any(self._on_bar(*p) for p in points) else []
        self._through(bar, True)
        try:
            yield
        finally:
            if bar:
                time.sleep(0.05)     # the click is delivered a moment later
            self._through(bar, False)

    def _through(self, bar: list[int], on: bool) -> None:
        def change():
            for part in bar:
                desktop.click_through(part, on)
        if not (MAC and bar):
            return change()
        done = threading.Event()                   # a Mac allows this only on the window's own thread
        self.ui.put(lambda: (change(), done.set()))
        done.wait(0.5)

    def _work(self) -> None:
        overlay = Overlay()
        overlay.ready()
        eyes = Eyes()
        eyes.screen.covered = self._covered
        self.agent = Agent(self.model, eyes, Hands(), confirm=self._confirm, ask=self._ask, overlay=overlay,
                           show=lambda s: self.ui.put(lambda: self._add("step", s, None)), say=self._tell)
        self.agent.workflows = Workflows(Path.home() / ".zerodive-workflows.sqlite3")
        self.agent.hands.aside, self.agent.hands.on_bar = self._aside, self._on_bar
        self.pointing = Pointing(lambda: self.agent.hands.sent, lambda: getattr(self.ear, "last_voice", 0.0))
        self.agent.pointing = self.pointing.spot
        self.agent.hands.on_pause, self.agent.hands.hold = self._pause, lambda: self.panel.shown or bool(self.typing)
        self.agent.runner.on_timer = self._timer
        self.agent.runner.on_quit = lambda: setattr(self, "leaving", True)
        self.agent.write_out = self._write_out
        self.agent.on_ignore, self.agent.screen_reader = self._ignored, self.screen_reader
        self.agent.newer = lambda: self.closing or bool(self.interrupted) or any(self._is_request(job) for job in list(self.jobs.queue))
        self.agent.halted = lambda: self.halted
        self.overlay, self.eyes = overlay, eyes
        if models.CONFIG.get("ZERODIVE_IDLE_FPS") == "1" and not self.closing:
            eyes.screen.foreground_stream = self.foreground_stream = ForegroundStream(
                eyes.screen, lambda: not self.closing and self.model and self.model.vision
                and models.CONFIG.get("ZERODIVE_VISION") != "never")
        if self.model:
            self.model.warm()
        self.ready.set()
        self.ui.put(self._show_status)
        while True:
            try:
                task = self.jobs.get(timeout=0.2)
            except queue.Empty:
                self.agent.runner.follow_marks()
                continue
            self.halted = ""                       # that was about the one before
            if self.closing or task == QUIT:
                try:
                    overlay.close()
                finally:
                    eyes.close()
                self.ui.put(self.root.destroy)
                return
            if task is None:
                self.agent.runner.clear_marks()
                self.agent.end_goal(STOPPED)
                self.agent._begun, self.agent._finished = (), None
                continue
            if isinstance(task, Model):
                old = self.agent.model
                self.agent.use(task)
                if old and old is not task:
                    old.close()
                continue
            if isinstance(task, dictation.Dictation):
                self.running = True
                try:
                    self._run_dictation(task)
                finally:
                    self.running = False
                continue
            if isinstance(task, Sofar):
                if task.generation == self.stops:
                    self._do_early(task)
                continue
            if isinstance(task, Early):
                if task.generation == self.stops and time.perf_counter() - task.at < 3:
                    self.opening = True
                    try:
                        self.agent.open_early(task.title, task.motion)
                        self._log_speech(by="early action", action=task.motion or f"open {task.title}",
                                         confirmed=bool(self.agent._opened), seconds=round(time.perf_counter() - task.at, 2))
                    except Exception as e:  # noqa: BLE001 - the whole request still comes
                        print("could not open it early:", type(e).__name__, e)
                    self.opening = False
                continue
            if task == FORGET:
                self.agent.new_chat()
                self.agent.runner.clear_marks()
                continue
            self.running = True
            try:
                self._run(*task)
            finally:
                self.running = False

    def _go_behind(self) -> None:
        """The user clicked on the bar: bring back the window they were in."""
        front = desktop.foreground()
        if not self.panel.shown and not self.draft and (not front or desktop.pid_of(front) in desktop.OWN_PIDS):
            behind = self.behind if desktop.exists(self.behind) else next((x.hwnd for x in desktop.windows()), 0)
            if behind:
                desktop.activate(behind)

    def _run(self, task: str, during: str = "", sentence=None, spoken: bool = False) -> None:
        self.doing = f"{during} ... {task}"[-6000:] if during and not Instructions.read(task).replace else task
        def begin():
            self.busy, self.timer = True, ""
            if self.draft:                         # the user is still writing the next request: they keep the keyboard
                self.typing = self.last_key = time.perf_counter()
            self._reachable()
            self._show_status()
        self.ui.put(begin)
        self._go_behind()
        try:
            exact = (lambda: self._exact(sentence)) if sentence else None
            if exact:
                exact.known = sentence.known       # the same words, without waiting for them or taking them
            out = self.agent.run(task, during, exact, spoken)
        except Exception as e:  # noqa: BLE001 - keep the window alive, and say what went wrong
            from .agent import Outcome
            self.agent.hands.disarm()
            out = Outcome("failed", f"Something broke inside ZeroDive: {type(e).__name__}: {e}")
        self.results.append(out)
        marks = [m.rect for m in self.agent.runner.marks if m.rect]

        def end():
            self.busy, self.timer = False, ""
            self._reachable()
            replaced = out.answer in (NEW_WORDS, NEW_CHAT_ASKED, NO_REQUEST, NOT_MEANT)
            good = out.status == "done"
            words = out.answer or ("Done." if good else out.status)
            if not good:
                words = {"stopped": "Stopped: ", "denied": "Not done: ", "failed": "I could not do it: "}[out.status] + words
            if not replaced:
                # A command that worked needs no words. One that did not must say so, unless the user stopped it on purpose.
                talk = self.subtitles and out.calls and not out.actions       # nothing was done, so these words are the whole answer
                show = None if good and out.texts else talk or self._subtitled(self.doing if sentence else task, during) if good else out.status != "stopped" or "clicked" in out.answer
                self._add("zerodive" if good else "bad", words, show, aloud=False)
                if out.status != "stopped":
                    self._speak(words)
                else:
                    self._announce("Stopped.")
            self._make_room(marks or [])
            self._show_status()
            leaving, self.leaving = self.leaving, False
            if leaving and good and not replaced:      # after a failure the user has something to read first
                self.quit()
        self.ui.put(end)

    def _make_room(self, marks: list) -> None:
        """Never sit on top of the thing we are pointing at."""
        if self.panel.shown:                       # not away from under the user's mouse
            return self._fit()
        l, t, r, b = desktop.monitor_rect(self.x + self.wide // 2, self.y)
        high, gap = self.high + round(8 * self.unit) + self.card_high, round(24 * self.unit)
        places = [self.home, (r - self.wide - gap, t + gap), (l + gap, t + gap), ((l + r - self.wide) // 2, b - high - gap)]
        covers = lambda p: sum(p[0] < m[2] + 20 and m[0] - 20 < p[0] + self.wide and p[1] < m[3] + 20 and m[1] - 20 < p[1] + high for m in marks)
        self.x, self.y = min(places, key=covers)   # the first of the best ones
        self.away = (self.x, self.y) != self.home
        self._fit()

    def _why(self, problem: str, spec: str) -> str:
        """A transcription service's error in plain words."""
        if not problem.startswith("402"):
            return problem.rstrip(".") or "the speech service did not answer"
        least = re.search(r"at least (\$[\d.]*\d)", problem)
        return f"your {TITLES.get(spec.partition(':')[0], 'provider')} key has too little credit left" + (f", and this needs at least {least[1]}" if least else "")

    def _not_heard(self, problem: str) -> None:           # from the ear's thread
        why = self._why(problem, self.hearing())
        self.ui.put(lambda: (self._partial(""), self._add("bad", f"I could not write down what you said: {why}.")))

    def _log_speech(self, **entry) -> None:               # from the ear's thread
        """Which service wrote down what, so that mistakes can be traced. Text only, never sound."""
        (ROOT / "logs").mkdir(exist_ok=True)
        with (ROOT / "logs" / "speech.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}, ensure_ascii=False) + "\n")

    pointing = None                                # where the user's mouse is while they speak

    def _warm(self) -> None:
        """The user starts to speak: open the connection to the model now, so that it is ready when they finish."""
        self._speech_turn = self.stops
        if self.pointing:
            self.pointing.start()
        model = self.model if not self.agent else self.agent.model
        if model and not self.busy:
            threading.Thread(target=model.warm, daemon=True).start()

    def _app_names(self) -> list[str]:
        """Names the user is likely to say, for the speech services: names of apps only, never titles of documents or pages."""
        found = ["ZeroDive", "Zero Dive"]
        if self.agent:
            apps = self.agent.runner.apps
            for x in desktop.windows(minimized=True)[:15]:
                last = re.split(r"\s[-|\u2013\u2014]\s", x.title)[-1].strip()
                if apps.find(last, wait=5):
                    found.append(last)
            found += apps.shortcuts
        return list(dict.fromkeys(n for n in found if 2 < len(n) <= 32))[:80]

    # --- voice and hotkey -------------------------------------------------------------------
    def _load_voice(self) -> None:
        try:
            from .voice import OnPC, services
            found = services()
            if not any(found.values()):
                raise RuntimeError(f"{models.speech_title(models.ears())} is chosen, but its key is missing. Right-click the bar to add it or to choose another")
            own = found["careful"]
            if isinstance(own, OnPC):              # have it ready before the first word
                if not own.here():
                    self.ui.put(lambda: self._add("step", f"Downloading the speech model for this {PC}, only this once (36 MB)\u2026"))
                if problem := own.check():
                    raise RuntimeError(f"the speech model could not be made ready ({problem})")
            ear = self._new_ear(found)
        except Exception as e:  # noqa: BLE001 - typing still works
            message = f"Voice is not available: {type(e).__name__}: {str(e)[:200]}"
            self.want_voice = False
            self.ui.put(lambda: (self._add("bad", message), self._greet(), self._show_status()))
            return

        # With a screen reader, the microphone waits for its key: it would hear the screen reader and take that for requests.
        self.ui.put(lambda: (self._use_ear(ear, self.want_listen and not self.screen_reader), self._greet()))

    def _new_ear(self, found: dict):
        from .voice import Careful, Ear
        def partial(text):
            # The first words of an online model may still change. They are for planning only.
            if text and not ear.live:
                text = "Listening…"
            self.ui.put(lambda: self._partial(text))
        ear = Ear(self.heard, partial, public=self._app_names, **found)
        ear.started, ear.wrote, ear.trouble, ear.peeked = self._warm, self._log_speech, self._not_heard, self._peeked
        ear.preview, ear.progress, ear.dictate = self._preview, self._progress, self._dictate
        if type(ear.careful) is Careful:
            ear.scout, ear.scouting = Careful(ear.careful.model, ear.careful.provider), self._may_ask
        return ear

    def _use_ear(self, ear, on: bool) -> None:            # on the window's thread
        from .voice import Mouth
        if self.mouth:
            self.mouth.ear = ear
        else:
            self.mouth = Mouth(ear, self.voice)
            self.mouth.enabled = self.speaker
            self.mouth.prepare()
        ear.interrupted = self.mouth.hush
        self.ear = ear
        if on:
            self.toggle_mic()
        self._show_status()

    def _hotkey(self) -> None:
        def taken(shifted: bool):
            words = f"{TYPE_KEY} is taken by another program." if shifted else f"{HOTKEY} is taken by another program; use the mic button."
            self.ui.put(lambda: (self._add("step", words), self._announce(words)))

        def dispatch(action):
            if not MAC:
                self.ui.put(action)
            elif not self.closing:  # macOS already delivers shortcuts on the UI thread
                action()

        desktop.hotkey(lambda: dispatch(self.toggle_mic), lambda: dispatch(self._call_keyboard), taken)

    def quit(self) -> None:
        if self.closing:
            return
        self.closing = True
        self.shutdown.set()
        self.stops += 1
        self.asides += 1
        if self.agent:
            self.agent.hands.stop("ZeroDive was closed")
        self.answers.put(None)
        self.jobs.put(QUIT)
        if self.foreground_stream:
            self.foreground_stream.close()
        if self.mouth:
            self.mouth.hush()
        if self.ear:
            with contextlib.suppress(Exception):
                self.ear.close()
        self.back.visible(False)
        for part in (self.root, self.card, self.closer):
            part.withdraw()
        self.root.after(20, self._last_poll)

    def _last_poll(self) -> None:
        while not self.ui.empty():
            action = self.ui.get_nowait()
            if action == self.root.destroy:
                action()
                return
        self.root.after(20, self._last_poll)


def _exit_app() -> None:
    """Reap only our own helpers. The OS releases the instance lock at exit."""
    try:
        children = multiprocessing.active_children()
        for child in children:
            with contextlib.suppress(OSError, ValueError):
                child.terminate()
        deadline = time.monotonic() + 0.2
        for child in children:
            with contextlib.suppress(OSError, ValueError):
                child.join(max(0, deadline - time.monotonic()))
                if child.is_alive():
                    child.kill()
    finally:
        os._exit(0)


def _leave(app: App) -> None:
    """Allow input cleanup, but never wait on a network reply or audio driver."""
    app.shutdown.wait()
    time.sleep(0.6)
    _exit_app()


def start(spec: str = "", voice: bool = True) -> int:
    if desktop.already_open():
        return 0
    desktop.own_app()
    try:
        model, problem = Model(spec), ""
    except ModelError as e:
        model, problem = None, "I need an AI model first. Right-click this bar, choose a provider and paste its key." if "no API key" in str(e) else f"No AI model yet: {e}"
    app = App(model, problem, voice)
    threading.Thread(target=_leave, args=(app,), daemon=True).start()
    app.root.mainloop()
    _exit_app()
