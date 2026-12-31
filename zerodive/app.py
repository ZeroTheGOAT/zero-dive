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

from . import codex_bridge, dictation, first_action as benchmark, generalist, ink, models, shortcuts, taskbubble
from .agent import (NEW_CHAT_ASKED, NEW_WORDS, NO_REQUEST, NOT_MEANT, STOPPED, Agent, Outcome, Turn, beside, complete, early_motion,
                    first_steps, opens_first, steering, system_prompt, wants_answer)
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
from .system import MAC, PC, SYSTEM, desktop
from .timer import spell
from .pointing import Pointing
from .voice import chat_wish, means_halt, means_stop, permission, plain, quit_wish, voice_wish

BG, CARD, INK, DIM, HOT, BLUE = "#585858", "#6a6a6a", "#ffffff", "#d2d2d2", "#ffb27a", "#92c7f9"
CLOSE_HOVER, CLOSE_PLATE = "#ffb4b4", "#6b6b6b"   # the X is a quiet grey icon; soft red on a grey plate when pointed at
SETTINGS = ROOT / "window.json"          # the speaker button, subtitles, the chosen model, and where the bar was left
BENCHMARK = ROOT / "logs" / "benchmark.json"   # the last finished first-action benchmark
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
    IDLE_SHRINK = 60.0                  # seconds without any use before the bar folds into its compact pill
    FOLD_SECONDS = 0.22                 # duration of a full fold or unfold of the bar (cubic ease-out)
    SHRINK_UNITS = 132                  # width of the compact pill, in Tk units (the full bar is 300)
    CLOSE_DX, CLOSE_DY = 19.0, 18.0     # centre of the close button inside the bar's right end (units from its right edge / top)
    CLOSE_SIZE = 24.0                   # the close button's rounded hover plate and hit window (units)
    CLOSE_RESERVE = 34                  # rightmost units kept for the close button so the other icons never move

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
        self.generalist_on, self.generalist_agent = generalist.setting(self.settings)   # opt-in bridge, off by default
        self.general = ""                          # "Hermes is answering" while the generalist bridge works
        saved_key = self.settings.get("hotkey")
        self.hotkey_spec = saved_key if isinstance(saved_key, str) and shortcuts.check(saved_key)[0] else shortcuts.DEFAULT_SUMMON
        # Second press of the summon shortcut while ZeroDive is already in front: stop listening (default) or
        # minimize to the compact pill. Toggled on the Shortcuts page.
        self.shortcut_again = shortcuts.again(self.settings.get("shortcut_again"))
        self.collapsed = False                     # folded by the shortcut's "minimize" choice until summoned again
        self.hotkey_ok, self.hotkey_problem = True, ""
        self._hotkey_stop, self._hotkey_thread = None, None
        self.bench = benchmark.load(BENCHMARK)     # last finished benchmark (shown on the page and the settings row)
        self.bench_running = False                # a benchmark run is in progress in its own thread
        self.bench_profile = "model"              # "model": built-in test screens; "desktop": read this PC's front window
        self._mic_watch = 0.0                     # when the plugged-in microphones were last checked
        self.task_since = time.perf_counter()      # when the ongoing task began (the bottom bubble's clock)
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
        if MAC:
            self._permissions(True)

    # --- window ---------------------------------------------------------------------------
    def _build(self) -> None:
        r = self.root = tk.Tk()
        r.title("ZeroDive")
        if not MAC:
            with contextlib.suppress(tk.TclError):
                r.iconbitmap(default=str(ROOT / "zerodive" / "zerodive.ico"))
        r.withdraw()
        if MAC:
            desktop.no_frame(r)
        else:
            r.overrideredirect(True)
        u = self.unit = 1.0 if MAC else r.winfo_fpixels("1i") / 96
        px = lambda n: round(n * u)
        self.wide, self.high, self.card_wide, self.card_high = px(300), px(36), px(330), 0
        self.full_wide, self.small_wide = self.wide, px(self.SHRINK_UNITS)   # the bar's width now, and as a compact pill
        self.shrink, self.last_used, self._compact_now = 0.0, time.perf_counter(), False
        self._shrink_anim = None                    # (from, to, started, seconds) while the bar is folding or unfolding
        self._mic_state = ""                        # "mic" or "bars": what the mic button canvas shows right now
        # The round shapes and their shadow are painted in a window of their own; the parts you use lie on top of it.
        self.margin = px(22)
        self.low = self.high                       # with a single line of text
        # Tall enough for the tallest page (a 660-unit view plus the card's padding and the shadow) and for the
        # typing bar at its tallest, so the rounded shape behind the card always reaches its bottom edge.
        self.back = ink.Canvas(0, 0, self.card_wide + 2 * self.margin, self.high + px(22 * MOST_LINES + 8 + 710) + 2 * self.margin)
        r.configure(bg=BG)
        r.attributes("-topmost", True)
        # The rightmost 34 units stay free for the close button, so the speaker and microphone never shift when it shows.
        self.close_slot = tk.Frame(r, bg=BG, width=px(self.CLOSE_RESERVE), height=1)
        self.close_slot.pack(side="right", fill="y")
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
        for key in ("<Command-comma>",) if MAC else ("<Shift-F10>", "<App>"):
            self.entry.bind(key, lambda _e: self.screen_reader and (self.panel.open(keys=True) or "break"))

        self.card = tk.Toplevel(r, bg=BG)          # the last answer, or the whole chat
        self.closer = tk.Toplevel(r, bg=BG)        # the close X inside the bar's right end, shown while the mouse is on the bar
        self.card.title("ZeroDive card")           # a Mac finds the windows by these names
        self.closer.title("ZeroDive close")
        x = self.close_label = tk.Label(self.closer, bg=BG, cursor="hand2", bd=0, padx=0, pady=0)
        self.close_plate = self._plate(px(self.CLOSE_SIZE), px(self.CLOSE_SIZE), px(self.CLOSE_SIZE / 2), CLOSE_PLATE)
        on_label(x, CLOSE, px(11.5), DIM)
        x.pack(fill="both", expand=True)
        x.hint = "Close ZeroDive"
        x.bind("<Enter>", lambda _e: self._close_hover(True))
        x.bind("<Leave>", lambda _e: self._close_hover(False))
        x.bind("<ButtonRelease-1>", lambda _e: self.quit())
        self.compact_label = tk.Label(r, text="ZeroDive", bg=BG, fg=DIM, font=font(px(12)), anchor="w", bd=0, padx=0, pady=0)
        self.compact_label.bind("<ButtonRelease-1>", lambda _e: self._expand_now())
        self.button_expand = tk.Canvas(r, bg=BG, width=px(10), height=px(26), highlightthickness=0, cursor="hand2")
        self.button_expand.create_line(px(2), px(10.5), px(5), px(13.5), px(8), px(10.5), fill=DIM, width=max(1.5, px(1.3)),
                                       capstyle="round", joinstyle="round")
        self.button_expand.bind("<ButtonRelease-1>", lambda _e: self._expand_now())
        for part in (self.card, self.closer):
            part.withdraw()
            part.protocol("WM_DELETE_WINDOW", self.quit)
            if MAC and part is self.card:          # the settings in it need the keyboard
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
        # A Mac paints nothing in a window that is on no screen, so there it is see-through instead.
        aside = "+0+40" if MAC else "+-9000+-9000"
        if MAC:
            for part in (r, self.card, self.closer):
                part.attributes("-alpha", 0.0)
        self.card.geometry(f"{self.card_wide - 2 * px(7)}x{px(100)}{aside}")
        self.card.deiconify()
        self.card.update()
        self.card.withdraw()
        if MAC:                                    # it numbers a window only when it is shown
            for part in (r, self.closer):
                part.geometry("60x30" + aside)
                part.deiconify()
                part.update()
            self.closer.withdraw()
        r.update_idletasks()
        self.parts = [desktop.handle(part) for part in (r, self.card, self.closer)]
        self.hwnd = self.parts[0]
        for part in self.parts:
            desktop.click_through(part, False)
        desktop.on_taskbar(self.hwnd)
        place = self.settings.get("place")
        self._go_home(tuple(place) if isinstance(place, list) and len(place) == 2 else None)
        if MAC:
            for part in (r, self.card, self.closer):
                part.attributes("-alpha", 1.0)
        self.back.visible(True)
        r.deiconify()
        r.update()
        self._stack()
        self._show_status()
        self.tasks = taskbubble.TaskBubble(self)   # the glass bubble at the bottom that shows the ongoing task
        self._animate()

    def _stack(self) -> None:
        """The painted shapes below, the parts you use on top of them."""
        desktop.stack([self.back.hwnd, *self.parts])

    def _close_at(self) -> tuple[int, int]:
        """Centre of the close button: inside the bar's right end, on the same vertical centre as the other icons."""
        px = lambda n: round(n * self.unit)
        return self.x + self.wide - px(self.CLOSE_DX), self.y + px(self.CLOSE_DY)

    def _close_look(self, hot: bool) -> None:
        """A quiet grey X while the bar is hovered; a soft red X on a rounded #6b6b6b plate when the pointer is on it."""
        x, px = self.close_label, lambda n: round(n * self.unit)
        if MAC:
            on_label(x, CLOSE, px(11.5), CLOSE_HOVER if hot else DIM)
            return
        x.configure(image=self.close_plate if hot else "", compound="center")
        on_label(x, CLOSE, px(11.5), CLOSE_HOVER if hot else DIM)

    def _close_hover(self, inside: bool) -> None:
        self._close_look(inside)
        self.hint = self.close_label.hint if inside else ""
        self._show_status()

    def _expand_now(self) -> None:
        """A click on a compact pill's label or chevron opens the bar and puts the typing field there."""
        self.collapsed = False
        self._type_here()
        self._show_status()

    def _hover(self) -> None:
        """The close, stop and fold controls are there only while the mouse is on the bar; the compact pill opens under it."""
        x, y = desktop.cursor()
        near = round(12 * self.unit) if self.over else 0
        over = self.x - near <= x < self.x + self.wide + near and self.y - near <= y < self.y + self.high + near
        if over:
            self.last_over = self.last_used = time.perf_counter()
            self.collapsed = False                     # the pointer opens a pill the shortcut folded
        elif self.busy and time.perf_counter() - self.last_over < 0.5:
            return                                 # the pointer may only be away for a click of our own
        if over != self.over:
            self.over = over
            self._place()
            if over:
                self._close_look(False)
                self.closer.deiconify()
                self._stack()
                self.button_stop.pack(side="right", fill="y", after=self.button_mic)
            else:
                self.closer.withdraw()
                self._close_look(False)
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
        """The top centre of the screen, or where the user dragged it. The home is always the full-width bar's place."""
        l, t, r, _ = desktop.monitor_rect(*desktop.cursor())
        edge, top_edge = round(8 * self.unit), round(24 * self.unit)      # screen edge margin and room above for the bar's shadow
        full = getattr(self, "full_wide", self.wide)
        place = place or ((l + r - full) // 2, t + top_edge)
        l, t, r, b = desktop.monitor_rect(place[0] + full // 2, place[1] + self.high // 2)
        hx, hy = min(max(place[0], l + edge), r - full - edge), min(max(place[1], t + top_edge), b - self.high - edge)
        self.home, self.away = (hx, hy), False
        self.x, self.y = hx + (full - self.wide) // 2, hy
        self._fit()

    def _grab(self, event) -> str:
        self.held, self.dragged = (event.x_root, event.y_root, self.x, self.y), False
        return "break"

    def _drag(self, event) -> str:
        dx, dy = event.x_root - self.held[0], event.y_root - self.held[1]
        if self.dragged or abs(dx) + abs(dy) > 6:
            self.dragged = True
            self.x, self.y = self.held[2] + dx, self.held[3] + dy
            self._place()
        return "break"

    def _dropped(self, _event) -> str:
        if self.dragged:
            self._go_home((self.x + (self.wide - self.full_wide) // 2, self.y))     # the full-width bar's corner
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
        cx, cy = self._close_at()                             # the close button sits inside the bar's right end
        side = px(self.CLOSE_SIZE)
        self.closer.geometry(f"{side}x{side}+{cx - side // 2}+{cy - side // 2}")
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
        c.show()

    # --- the bar shrinks after a quiet minute, and opens again under the mouse --------------------------------
    def _compact_layout(self, compact: bool) -> None:
        """The compact pill shows the name or Listening, the mic wave and a fold chevron; the full bar shows the
        typing field, its buttons and the close slot."""
        if getattr(self, "_compact_now", False) == compact:
            return
        self._compact_now = compact
        px = lambda n: round(n * self.unit)
        if compact:
            self.entry_box.pack_forget()
            self.button_sound.pack_forget()
            self.close_slot.pack_forget()
            self.button_stop.pack_forget()
            self.button_mic.pack_forget()
            self.button_expand.pack(side="right", padx=(0, px(8)))
            self.button_mic.pack(side="right", padx=(px(1), px(2)))
            self.compact_label.pack(side="left", fill="y", expand=True, padx=(px(13), 0))
        else:
            self.compact_label.pack_forget()
            self.button_expand.pack_forget()
            self.button_mic.pack_forget()
            self.button_sound.pack_forget()
            self.close_slot.pack(side="right", fill="y")
            self.button_sound.pack(side="right", padx=(0, px(4)))
            self.button_mic.pack(side="right", padx=(px(2), px(2)))
            self.entry_box.pack(side="left", fill="both", expand=True, padx=(px(11), 0))
            if self.over:
                self.button_stop.pack(side="right", fill="y", after=self.button_mic)

    def _shrink_wanted(self, now: float) -> float:
        """0.0 for the full bar, 1.0 for the compact pill: it folds after a quiet minute, or at once when the
        shortcut's minimize choice was used (until the pointer or the shortcut opens it again)."""
        over = getattr(self, "over", False)
        if getattr(self, "collapsed", False) and not over:
            return 1.0
        active = (over or getattr(self, "busy", False) or getattr(self, "waiting", "")
                  or getattr(getattr(self, "panel", None), "shown", False) or getattr(self, "typing", 0.0)
                  or getattr(self, "draft", False) or bool(getattr(self, "card_high", 0))
                  or bool(getattr(self, "hint", "")))
        if active:
            self.last_used = now
            return 0.0
        return 1.0 if now - self.last_used >= self.IDLE_SHRINK else 0.0

    def _shrink_tick(self, now: float | None = None) -> None:
        """Move the bar smoothly towards full or compact: time-based cubic ease-out, so the fold looks the same
        at any frame rate and reverses cleanly when the pointer arrives mid-fold."""
        now = time.perf_counter() if now is None else now
        target = self._shrink_wanted(now)
        anim = getattr(self, "_shrink_anim", None)
        if anim is None or anim[1] != target:
            shrink = getattr(self, "shrink", 0.0)
            if shrink == target:
                self._shrink_anim = None
                return
            # a full fold takes FOLD_SECONDS; a smaller correction or a mid-fold reversal takes proportionally less
            duration = max(0.08, self.FOLD_SECONDS * abs(target - shrink))
            anim = self._shrink_anim = (shrink, target, now, duration)
        start, goal, t0, duration = anim
        k = min(1.0, max(0.0, (now - t0) / duration)) if duration > 0 else 1.0
        if k >= 1.0:
            self.shrink, self._shrink_anim = goal, None
        else:
            self.shrink = start + (goal - start) * (1.0 - (1.0 - k) ** 3)     # cubic ease-out
        self._apply_shrink()

    def _apply_shrink(self) -> None:
        """Resize the bar around its centre for the current shrink progress, and switch its contents at the end."""
        p = max(0.0, min(1.0, getattr(self, "shrink", 0.0)))
        full, small = self.full_wide, self.small_wide
        wide = round(full + (small - full) * p)
        compact = p >= 1.0
        if wide != self.wide:
            if self.away or getattr(self, "dragged", False):
                centre = self.x + self.wide / 2
                self.x = round(centre - wide / 2)
            else:
                self.x = self.home[0] + (full - wide) // 2
            self.wide = wide
            self._compact_layout(compact)
            self._place()
        else:
            self._compact_layout(compact)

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

    # --- benchmark (the fixed first-action protocol, no desktop input) ---------------------------
    def start_benchmark(self, rounds: int = benchmark.ROUNDS, profile: str = "model") -> None:
        """Run the fixed first-action benchmark in the background with the current model.

        It sends real requests to the current provider, but no mouse or keyboard input and opens nothing
        on the desk; a task that is running now must finish first. Results show on the Benchmark page.
        `profile` is "model" (built-in test screens) or "desktop" (also read this PC's front window, no input)."""
        if self.bench_running:
            return
        if self.busy:
            self._add("step", "Finish or stop the current task before running the benchmark.")
            return
        model = self.agent.model if self.agent and self.agent.model else self.model
        if not model:
            self._add("bad", "Choose a model before running the benchmark.")
            return
        spec, effort = model.spec, model.effort or ""
        known = {"title": model.title, "levels": model.levels, "vision": model.vision, "most": model.most}
        blind = bool(self.screen_reader)
        rounds = max(1, int(rounds))
        profile = profile if profile in benchmark.PROFILES else "model"
        self.bench_running = True
        self.bench = {"protocol": benchmark.PROTOCOL, "profile": profile, "model": spec, "title": model.title, "effort": effort,
                      "rounds_requested": rounds, "warmup": None, "rounds": [], "summary": None, "error": "",
                      "when": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": 0.0, "done": 0,
                      "total": 1 + rounds * len(benchmark.CASES)}

        def on_event(ev: dict):
            def apply():
                if ev.get("event") == "done":
                    state = dict(ev.get("state") or {})
                    state.pop("done", None)
                    state.pop("total", None)
                    self.bench, self.bench_running = state, False
                    benchmark.save(BENCHMARK, state)
                    s = state.get("summary") or {}
                    if s.get("median_ms") is not None:
                        self._announce(f"Benchmark finished. Median first action {s['median_ms'] / 1000:.2f} seconds.")
                    elif state.get("error"):
                        self._announce("Benchmark stopped: " + str(state["error"])[:120])
                elif self.bench_running and isinstance(self.bench, dict):
                    b, kind = self.bench, ev.get("event")
                    if "done" in ev:
                        b["done"] = ev["done"]
                    if kind == "warmup":
                        b["warmup"] = ev.get("result")
                    elif kind == "case":
                        r = int(ev.get("round") or 1)
                        while len(b["rounds"]) < r:
                            b["rounds"].append({"round": len(b["rounds"]) + 1, "cases": [], "median_ms": None, "live": True})
                        b["rounds"][r - 1]["cases"].append(ev.get("result"))
                    elif kind == "round":
                        r = int(ev.get("round") or 1)
                        if 1 <= r <= len(b["rounds"]) and isinstance(ev.get("summary"), dict):
                            b["rounds"][r - 1].update({"median_ms": ev["summary"].get("median_ms"),
                                                       "cases": ev["summary"].get("cases") or b["rounds"][r - 1]["cases"], "live": False})
                if self.panel.shown and self.panel.page == "bench":
                    self.panel.bench_page()
                elif self.panel.shown and self.panel.page == "main":
                    self.panel.main()              # the Benchmark row shows live progress and the new result
            self.ui.put(apply)

        def work():
            m = None
            try:
                m = Model(spec, effort, known)
                benchmark.run(m, rounds=rounds, progress=on_event, blind=blind, should_stop=lambda: self.closing, profile=profile)
            except Exception as e:  # noqa: BLE001 - show the failure on the page instead of staying "running"
                state = {"protocol": benchmark.PROTOCOL, "profile": profile, "model": spec, "title": known["title"], "effort": effort,
                         "rounds_requested": rounds, "warmup": None, "rounds": [], "summary": None,
                         "error": f"{type(e).__name__}: {str(e)[:200]}", "when": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": 0.0}
                on_event({"event": "done", "state": state})
            finally:
                if m is not None:
                    try:
                        m.close()
                    except Exception:  # noqa: BLE001
                        pass
        threading.Thread(target=work, daemon=True).start()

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
        """A Mac lets ZeroDive see and click only once the user has allowed it. Say what is missing until nothing is."""
        if self.closing:
            return
        missing = tuple(desktop.missing_permissions(ask=first))
        if missing != before:
            if missing:
                name = "ZeroDive" if os.environ.get("ZERODIVE_APP") else "the app you started me from"
                self._add("bad", f"I need your permission first. In System Settings, Privacy & Security, open {missing[0]} and switch on {name}."
                          + (" If your Mac offers Quit & Reopen, choose it." if missing[0] == "Screen Recording" else ""))
                desktop.open_permission(missing[0])
            elif before:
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
                    self._prime_prompt(keep)       # start filling the new model's prompt cache right away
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

    def toggle_generalist(self) -> None:
        """Turn the opt-in generalist bridge on or off. Off by default: ZeroDive only controls this PC."""
        self.generalist_on = not self.generalist_on
        self._save(generalist=self.generalist_on, generalist_agent=self.generalist_agent)
        title = generalist.TITLES[self.generalist_agent]
        if not self.generalist_on:
            self._announce("The generalist bridge is off.")
        elif generalist.available(self.generalist_agent):
            self._announce(f"The generalist bridge is on. Writing, research and code go to {title}.")
        else:
            self._announce(f"The generalist bridge is on, but {title} was not found on this {PC}.")
        self._show_status()

    def set_generalist_agent(self, name: str) -> None:
        if name not in generalist.AGENTS:
            return
        self.generalist_agent = name
        self._save(generalist=self.generalist_on, generalist_agent=name)
        self._announce(f"Generalist agent: {generalist.TITLES[name]}.")

    def _type_here(self, _event=None) -> None:
        self.collapsed = False                       # typing in the bar counts as opening it, even after a shortcut fold
        if getattr(self, "shrink", 0.0) > 0.0:       # waking a compact pill: open it now so the typing field is there
            self.shrink, self._shrink_anim = 0.0, None
            self._apply_shrink()
        self.root.focus_force()
        if MAC or self.typing:
            desktop.take_keyboard(self.hwnd)
        self.entry.focus_set()

    def _show_status(self) -> None:
        """The line in the empty typing bar, and the icons."""
        on = bool(self.ear and self.ear.on)
        self.button_mic.hint = "Stop listening" if on else "Talk to ZeroDive"
        if hasattr(self, "compact_label"):
            # The compact pill says plainly whether ZeroDive is still listening: blue "Listening" (with the moving
            # blue wave in the mic) while the microphone is on, the quiet grey name and mic icon when it is off.
            self.compact_label.configure(text="Listening" if on else "ZeroDive", fg=BLUE if on else DIM)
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
        elif self.busy and getattr(self, "general", ""):
            room = max(20, round(self.entry_box.winfo_width() / self.unit / 7.4))
            label = f"{self.general}\u2026 Esc to stop"
            if len(label) > room:                      # the hint is the first thing to go; then trim from the left
                label = self.general if self.general.endswith("\u2026") else self.general + "\u2026"
            if len(label) > room:
                label = "\u2026" + label[-room:]
            words, colour = label, BLUE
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
        """The window's frame tick: microphone wave, hover, the bar fold and the task card's animations.

        When something is moving it asks for an 8 ms timer: Tk rounds timer waits up to the Windows tick (~15.6 ms),
        so 8 ms after a short frame still lands on the very next tick (~60 fps). Asking for 16 ms instead slips a
        whole tick after the frame's paint and halves the frame rate; asking for 1 ms spins the loop far faster than
        a screen can show. While everything is still it idles at a slower 45 ms tick."""
        if self.closing:
            return
        self._hover()
        self._shrink_tick()
        if getattr(self, "tasks", None):
            self.tasks.tick()                    # the completed-task card folds, holds, then fades away
        if self.notice and time.perf_counter() > self.notice_until and not (self.busy and self.halted):
            self.notice = ""
            self._show_status()
        pondering = bool(self.busy and self.model and self.model.thinking)
        if pondering != self.pondering:
            self.pondering = pondering
            self._show_status()
        c, u, now = self.button_mic, self.unit, time.perf_counter()
        listening = bool(self.ear and self.ear.on)
        if listening:
            c.delete("all")
            loud = min(1.0, (self.ear.level * 14) ** 0.6)
            for i in range(5):                     # five blue bars, never shorter than 3 units: visible even in silence
                h = max(0.15, min(1.0, 0.15 + loud * (0.45 + 0.4 * math.sin(now * 13 + i * 1.7)))) * 10 * u
                x = (4 + i * 4.5) * u
                c.create_line(x, 13 * u - h, x, 13 * u + h, width=round(2.4 * u), capstyle="round", fill=BLUE)
            self._mic_state = "bars"
        elif getattr(self, "_mic_state", "") != "mic":
            c.delete("all")
            on_canvas(c, 13 * u, 13 * u, MIC, round(17 * u), DIM)
            self._mic_state = "mic"
        if self.waiting == "confirm":
            left = max(0, math.ceil(self.permit_until - now))
            self.permit.itemconfigure("hint", text=(self.permit_heard or "Or say yes, no, or what to do instead") + f"  \u00b7  {left} s")
        moving = bool(listening or getattr(self, "_shrink_anim", None) is not None or getattr(self, "_compact_now", False)
                      or getattr(getattr(self, "tasks", None), "state", "") in ("done", "closing"))
        self.root.after(8 if moving else 45, self._animate)

    def _partial(self, text: str) -> None:
        self.words = text if self.subtitles else ""
        if text:
            self.last_used = time.perf_counter()       # words being heard are use; stale words do not block the fold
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
        if self.ear and self.ear.on and time.perf_counter() - self._mic_watch > 1.0:
            self._mic_watch = time.perf_counter()
            if getattr(self.ear, "unmuted", False):   # Windows had this microphone muted when it was opened
                self.ear.unmuted = False
                self._add("step", f"{self.ear.device} was muted in Windows; ZeroDive turned it back on.")
                self._show_status()
            try:
                changed = self.ear.watch()            # a headset plugged in or removed is picked up without toggling
            except Exception as e:  # noqa: BLE001 - the microphone stays off until the user turns it on again
                changed = ""
                self._add("bad", f"The microphone changed and did not open: {e}")
                self._show_status()
            if changed:
                self.ear.last_voice = time.perf_counter()
            if getattr(self.ear, "unmuted", False):   # it was muted while listening; watch() turned it back on
                self.ear.unmuted = False
                self._add("step", f"{self.ear.device} was muted in Windows; ZeroDive turned it back on.")
                self._show_status()
        if self._mic_is_idle():
            self.ear.close()
            self._add("step", f"The microphone turned itself off after {self.mic_minutes} quiet minutes.")
            self._show_status()
        self._update_tasks()
        self.root.after(30, self._poll)

    def _mic_is_idle(self) -> bool:
        ear = self.ear
        return bool(ear and ear.on and (not self.busy or self.typing_along) and self.mic_minutes) and time.perf_counter() - ear.last_voice > 60 * self.mic_minutes

    def _update_tasks(self) -> None:
        """Refresh the glass bubble at the bottom: the ongoing task, its status and subtasks (hidden when idle)."""
        tasks = getattr(self, "tasks", None)
        if tasks is not None:
            tasks.update(taskbubble.snapshot(self, time.perf_counter()))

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
        if self.ear.on and getattr(self.ear, "unmuted", False):
            self.ear.unmuted = False
            self._add("step", f"{self.ear.device} was muted in Windows; ZeroDive turned it back on.")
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
        """The bar, its card and the task bubble, with their shadows, for ZeroDive's own pictures of the screen to leave out."""
        edge = round(16 * self.unit)
        parts = [(self.x, self.y, self.x + self.wide, self.y + self.high)]
        if self.card_high:
            left = self.x + (self.wide - self.card_wide) // 2
            parts.append((left, self.card_top, left + self.card_wide, self.card_top + self.card_high))
        bubble = getattr(getattr(self, "tasks", None), "rect", None)
        if bubble:
            parts.append(bubble)
        return [(int(round(l - edge)), int(round(t - edge)), int(round(r + edge)), int(round(b + edge))) for l, t, r, b in parts]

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
                           show=lambda s: self.ui.put(lambda: self._add("step", s, None)), say=self._tell,
                           live=models.CONFIG.get("ZERODIVE_LIVE", "1") != "0")     # background screen observer (scene_stream.py)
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
        if self.model and self.model.provider == "codexbridge":
            try:
                codex_bridge.start()        # a saved Codex bridge model must keep working after a restart
            except Exception:  # noqa: BLE001 - the bridge page can still start it by hand
                pass
        if models.CONFIG.get("ZERODIVE_IDLE_FPS") == "1" and not self.closing:
            eyes.screen.foreground_stream = self.foreground_stream = ForegroundStream(
                eyes.screen, lambda: not self.closing and self.model and self.model.vision
                and models.CONFIG.get("ZERODIVE_VISION") != "never")
        if self.model:
            self.model.warm()
            threading.Thread(target=self._prime_prompt, args=(self.model,), daemon=True).start()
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
            self.task_since = time.perf_counter()
            if self.draft:                         # the user is still writing the next request: they keep the keyboard
                self.typing = self.last_key = time.perf_counter()
            self._reachable()
            self._show_status()
        self.ui.put(begin)
        self._go_behind()
        enabled = getattr(self, "generalist_on", False)
        agent = getattr(self, "generalist_agent", generalist.DEFAULT_AGENT)
        route = generalist.plan(task, enabled, agent)
        try:
            if route and route.kind == "off":
                # The user named a generalist while the bridge is off: say so, never call it silently.
                title = generalist.TITLES[route.agent]
                out = Outcome("failed", f"The generalist bridge is off. Turn it on in ZeroDive\u2019s settings (Generalist bridge) to send requests to {title}.")
            elif route and route.kind == "delegate":
                out = self._delegate(route, task, during, sentence, spoken)
            else:
                exact = (lambda: self._exact(sentence)) if sentence else None
                if exact:
                    exact.known = sentence.known       # the same words, without waiting for them or taking them
                try:
                    out = self.agent.run(task, during, exact, spoken)
                except Exception as e:  # noqa: BLE001 - keep the window alive, and say what went wrong
                    self.agent.hands.disarm()
                    out = Outcome("failed", f"Something broke inside ZeroDive: {type(e).__name__}: {e}")
        except Exception as e:  # noqa: BLE001 - the worker thread must never die
            self.agent.hands.disarm()
            out = Outcome("failed", f"Something broke inside ZeroDive: {type(e).__name__}: {e}")
        self.results.append(out)
        marks = [m.rect for m in self.agent.runner.marks if m.rect]
        # A generalist answer is text from a bigger agent: show it like an answer, and read a shortened version aloud.
        delegated = out.status == "done" and getattr(out, "delegated", False)
        self._finish(out, task, during, sentence, marks,
                     speech=generalist.speakable(out.answer) if delegated else None,
                     show_result=bool(self.subtitles) if delegated else None)

    def _finish(self, out, task: str, during: str, sentence, marks: list, speech: str | None = None, show_result: bool | None = None) -> None:
        """Put a finished task (computer use or generalist) on the bar, and say what became of it."""
        def end():
            self.busy, self.timer = False, ""
            self.general = ""
            self._partial("")
            self._reachable()
            replaced = out.answer in (NEW_WORDS, NEW_CHAT_ASKED, NO_REQUEST, NOT_MEANT)
            good = out.status == "done"
            if getattr(self, "tasks", None):
                # finish() lets the bottom bubble turn green and say "Task completed" only for a real success.
                self.tasks.finished("cancelled" if replaced else out.status)
            words = out.answer or ("Done." if good else out.status)
            if not good:
                words = {"stopped": "Stopped: ", "denied": "Not done: ", "failed": "I could not do it: "}[out.status] + words
            if not replaced:
                # A command that worked needs no words. One that did not must say so, unless the user stopped it on purpose.
                talk = self.subtitles and out.calls and not out.actions       # nothing was done, so these words are the whole answer
                if show_result is not None:
                    show = show_result
                else:
                    show = None if good and out.texts else talk or self._subtitled(self.doing if sentence else task, during) if good else out.status != "stopped" or "clicked" in out.answer
                self._add("zerodive" if good else "bad", words, show, aloud=False)
                if out.status != "stopped":
                    self._speak(speech if speech is not None else words)
                else:
                    self._announce("Stopped.")
            self._make_room(marks or [])
            self._show_status()
            leaving, self.leaving = self.leaving, False
            if leaving and good and not replaced:      # after a failure the user has something to read first
                self.quit()
        self.ui.put(end)

    def _stopped_reason(self) -> str:
        hands = self.agent.hands
        return (hands._reason or "stopped by the user") if hands.stopped else ""

    def _delegate(self, route, task: str, during: str = "", sentence=None, spoken: bool = False) -> Outcome:
        """Run a generalist request through Hermes or Codex on the worker thread, with the bar live.
        Voice drafts wait for their exact words first, and the exact words have the final say on routing."""
        title = generalist.TITLES[route.agent]
        text = route.task
        if sentence is not None:
            exact = self._exact(sentence)             # waits for the final transcription; shows the "you" line
            if not exact:
                return Outcome("stopped", NO_REQUEST)
            again = generalist.plan(exact, True, route.agent)
            if not (again and again.kind == "delegate"):
                # The draft looked like a generalist request, but the exact words are a desktop action: ZeroDive does it.
                return self.agent.run(exact, during, None, spoken)
            route, text = again, again.task
        self.doing = text

        def progress(label: str):
            def show():
                self.general = label
                self._show_status()
            self.ui.put(show)

        def on_status(status: str):
            status = str(status or "").strip()
            if status:
                progress(status.rstrip("\u2026. "))

        def on_text(partial: str):
            self.ui.put(lambda: self._partial(partial))

        progress(f"{title} is answering")
        hands = self.agent.hands
        hands.arm()
        try:
            reply = generalist.run(route.agent, route.task, on_text=on_text, on_status=on_status, should_stop=self._stopped_reason)
        finally:
            hands.disarm()
        if reply.status == "done" and reply.text.strip():
            outcome = Outcome("done", reply.text.strip(), seconds=reply.seconds, history=[f"answered by {title}"])
            outcome.delegated = True
            try:
                self.agent.chat.append(Turn(route.task, "done", outcome.answer, [f"answered by {title}"]))
                self.agent.chat = self.agent.chat[-400:]
            except Exception:  # noqa: BLE001 - the answer matters more than the memory
                pass
            return outcome
        if reply.status == "stopped":
            return Outcome("stopped", reply.error or "stopped by the user", seconds=reply.seconds)
        return Outcome("failed", reply.error or f"{title} could not answer that.", seconds=reply.seconds)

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

    def _prime_prompt(self, model=None) -> None:
        """Warm the model connection and the provider's prompt cache for the system prompt, in the background.
        Best effort: a failure only means the next request is not cached."""
        m = model or (self.agent.model if self.agent and self.agent.model else self.model)
        if m is None:
            return
        try:
            threading.Thread(target=m.prime, args=(system_prompt(m, self.screen_reader),), daemon=True).start()
        except Exception:  # noqa: BLE001 - never at the cost of the window
            pass

    pointing = None                                # where the user's mouse is while they speak

    def _warm(self) -> None:
        """The user starts to speak: open the connection to the model and keep its system-prompt cache warm,
        so that the request starts with a cached prefix when the sentence is finished."""
        self._speech_turn = self.stops
        if self.pointing:
            self.pointing.start()
        model = self.model if not self.agent else self.agent.model
        if model and not self.busy:
            self._prime_prompt(model)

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

    def _summoned_already(self) -> bool:
        """Is ZeroDive already in front, so the summon shortcut counts as pressed again?"""
        if self.closing or getattr(self, "collapsed", False):
            return False
        parts = getattr(self, "parts", None)
        if parts:
            try:
                return desktop.foreground() in (parts[0], parts[1])
            except Exception:  # noqa: BLE001 - without a foreground check fall back to the keyboard state
                pass
        return bool(getattr(self, "typing", 0.0))

    def _minimize(self) -> None:
        """The shortcut's 'minimize' choice on its second press: fold the bar into its compact pill right away.
        The microphone keeps its state (the pill shows Listening while it is on) and the keyboard goes back to the
        window the user was in. The next press of the shortcut opens the bar again."""
        if self.closing:
            return
        self.collapsed = True
        self.last_used = time.perf_counter()
        if self.typing:
            self._return_keyboard()
        if self.panel.shown:
            self.panel.close()
        self.hint = ""
        self._show_status()

    def _summon(self) -> None:
        """The summon shortcut: bring ZeroDive up, start listening, and put the keyboard in the bar.
        Pressed again while ZeroDive is already in front: stop listening (default), or minimize to the compact pill,
        depending on the Shortcuts page toggle. Pressing it once more opens the bar again."""
        if self.closing:
            return
        if self._summoned_already():
            if getattr(self, "shortcut_again", shortcuts.DEFAULT_AGAIN) == "minimize":
                if not getattr(self, "collapsed", False) and not getattr(self, "_compact_now", False) and getattr(self, "shrink", 0.0) < 1.0:
                    return self._minimize()        # the first press folds it; the next one opens it again
            elif self.ear and self.ear.on:
                return self.toggle_mic()           # stop listening; the next press starts it again
        self.collapsed = False                     # a fresh summon opens the bar again
        if self.panel.shown:
            self.panel.close()
        self._partial("")
        if (self.x, self.y) != self.home or self.away:
            self._go_home()
        self.typing = time.perf_counter()
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self._reachable()
        self._type_here()
        if self.ear and not self.ear.on and not self.busy and not self.waiting:
            self.toggle_mic()                      # start listening right away, unless it already is
        self._show_status()
        if self.screen_reader:
            self._announce("ZeroDive is ready." + (" Listening." if self.ear and self.ear.on else ""))

    def _hotkey(self) -> None:
        self._listen_hotkeys(self.hotkey_spec)

    def _listen_hotkeys(self, spec: str, report=None) -> None:
        """(Re)start the listener for the fixed shortcuts and `spec` as the summon shortcut."""
        self._stop_hotkeys()
        stop = threading.Event()

        def taken(shifted: bool):
            words = f"{TYPE_KEY} is taken by another program." if shifted else f"{HOTKEY} is taken by another program; use the mic button."
            self.ui.put(lambda: (self._add("step", words), self._announce(words)))

        def done(ok: bool, problem: str):
            if report is not None:
                report(ok, problem)
                return

            def show():
                self.hotkey_ok, self.hotkey_problem = bool(ok), ("" if ok else problem)
                if not ok:
                    words = f"{shortcuts.display(self.hotkey_spec)} did not register: {problem} Change it in the settings."
                    self._add("step", words)
                    self._announce(words)
            self.ui.put(show)

        thread = threading.Thread(
            target=desktop.hotkey,
            args=(lambda: self.ui.put(self.toggle_mic), lambda: self.ui.put(self._call_keyboard), taken),
            kwargs=dict(summon=lambda: self.ui.put(self._summon), spec=spec, report=done, stop=stop),
            daemon=True,
        )
        self._hotkey_stop, self._hotkey_thread = stop, thread
        thread.start()

    def _stop_hotkeys(self) -> None:
        stop, thread = self._hotkey_stop, self._hotkey_thread
        self._hotkey_stop = self._hotkey_thread = None
        if stop is not None:
            stop.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def pause_hotkeys(self) -> None:
        """Stop listening for the global shortcuts while the shortcut page waits for new keys."""
        self._stop_hotkeys()

    def resume_hotkeys(self) -> None:
        """Listen again for the fixed shortcuts and the current summon shortcut, unless already running."""
        if self._hotkey_thread is None:
            self._listen_hotkeys(self.hotkey_spec)

    def set_hotkey(self, spec: str, done) -> None:
        """Try another shortcut for opening ZeroDive. When it cannot be registered, the old one stays.
        `done(ok, message)` is always called, on the window's thread."""
        ok, problem = shortcuts.check(spec)
        if not ok:
            return done(False, problem)
        canon = shortcuts.normalize(spec)
        if canon == self.hotkey_spec and self.hotkey_ok:
            return done(True, f"{shortcuts.display(canon)} is already the shortcut.")
        old = self.hotkey_spec
        settled = {"value": False}

        def finish(ok2: bool, problem2: str):
            if settled["value"]:
                return
            settled["value"] = True
            if ok2:
                self.hotkey_spec, self.hotkey_ok, self.hotkey_problem = canon, True, ""
                self._save(hotkey=canon)
                done(True, f"Ready. {shortcuts.display(canon)} opens ZeroDive.")
                return
            # The new one did not register: listen for the old shortcut again and keep it.
            self.hotkey_spec = old

            def restored(ok3: bool, problem3: str):
                self.hotkey_ok, self.hotkey_problem = bool(ok3), ("" if ok3 else problem3)

            self._listen_hotkeys(old, report=lambda ok3, p3: self.ui.put(lambda: restored(ok3, p3)))
            done(False, problem2 or "That shortcut could not be registered. The old one is kept.")

        self._listen_hotkeys(canon, report=lambda ok2, p2: self.ui.put(lambda: finish(ok2, p2)))

    def set_shortcut_again(self, mode: str) -> None:
        """What a second press of the summon shortcut does while ZeroDive is already in front:
        "stop" (stop listening) or "minimize" (fold the bar into its compact pill, keeping the microphone as it is)."""
        mode = shortcuts.again(mode)
        self.shortcut_again = mode
        self._save(shortcut_again=mode)
        self._announce(f"Second press of the shortcut will {shortcuts.AGAIN[mode]}.")

    def toggle_shortcut_again(self) -> None:
        """The Shortcuts page toggle: Stop listening on second press (On) or Minimize (Off)."""
        self.set_shortcut_again("minimize" if getattr(self, "shortcut_again", shortcuts.DEFAULT_AGAIN) == "stop" else "stop")

    def quit(self) -> None:
        if self.closing:
            return
        self.closing = True
        self.shutdown.set()
        self.stops += 1
        self.asides += 1
        desktop.let_go()
        try:
            stopper = threading.Thread(target=codex_bridge.stop, daemon=True)   # only a bridge this process started
            stopper.start()
            stopper.join(0.8)
        except Exception:  # noqa: BLE001 - closing must never wait on the bridge
            pass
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
        if getattr(self, "tasks", None):
            self.tasks.close()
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
