"""The ZeroDive bar at the top of the screen: talk or type, with the answer in a small card under it."""
from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as w
import json
import math
import multiprocessing
import os
import queue
import re
import threading
import time
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

from . import ink, models, win32
from .agent import NEW_CHAT_ASKED, NEW_WORDS, NO_REQUEST, NOT_MEANT, Agent, simple_command, wants_answer
from .allow import ALWAYS
from .eyes import Eyes
from .hands import Hands
from .models import CHOICE, EARS, ROOT, TITLES, Model, ModelError, calibrate
from .overlay import Overlay, click_through, hide_from_capture, never_active
from .panel import Panel
from .voice import STOP_WORDS, permission, plain

BG, CARD, INK, DIM, HOT, BLUE = "#585858", "#6a6a6a", "#ffffff", "#d2d2d2", "#ffb27a", "#92c7f9"
ICONS = "Segoe Fluent Icons"
MIC, SOUND, SOUND_OFF, CLOSE, SHIELD = "\ue720", "\ue767", "\ue74f", "\ue8bb", "\uea18"
SETTINGS = ROOT / "window.json"          # the speaker button, subtitles, the chosen model, and where the bar was left
NEW_CHAT = {"new chat", "start a new chat", "clear the chat", "clear chat"}
HOTKEY = "Ctrl+Alt+G"
QUIT, FORGET = ("", "quit"), ("", "new chat")
_only = None                     # held while ZeroDive is open, see already_open()
MIC_TIMEOUT = 180                # seconds without speech before the microphone turns itself off


class App:
    def __init__(self, model: Model | None, problem: str = "", voice: bool = True, listen: bool = True):
        self.model, self.want_voice, self.want_listen = model, voice, listen
        self.ui: queue.Queue = queue.Queue()       # work for the window's own thread
        self.jobs: queue.Queue = queue.Queue()     # tasks for the agent
        self.answers: queue.Queue = queue.Queue()
        self.waiting = ""                          # "ask" or "confirm" while the agent waits for the user
        self.busy = False
        self.closing = False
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
        self.said: list[tuple[str, str]] = []      # the chat as shown: (kind, text)
        self.opened = False                        # the whole chat is shown, not just the last answer
        self.show_until = 0.0                      # when the card under the bar folds away
        self.words = self.hint = ""                # what is being said right now; what a button does
        self.over = False                          # the mouse is on the bar
        self.last_over = 0.0
        self.pondering = False                     # the model is thinking before it writes
        self.permit_lasts = False                  # this may be allowed for the whole task
        self.paused = False                        # the user has the mouse, so ZeroDive waits
        self.missed = False                        # an answer that the open settings cover
        self.away = False                          # the bar moved aside for a drawing
        self._build()
        if problem:
            self._add("zerodive", problem)
        threading.Thread(target=self._work, daemon=True).start()
        if voice:
            threading.Thread(target=self._load_voice, daemon=True).start()
        threading.Thread(target=self._hotkey, daemon=True).start()
        self._poll()
        self._watch_front()

    # --- window ---------------------------------------------------------------------------
    def _build(self) -> None:
        r = self.root = tk.Tk()
        r.title("ZeroDive")
        try:
            r.iconbitmap(default=str(ROOT / "zerodive" / "zerodive.ico"))
        except tk.TclError:
            pass
        r.withdraw()
        r.overrideredirect(True)
        u = self.unit = r.winfo_fpixels("1i") / 96
        px = lambda n: round(n * u)
        self.wide, self.high, self.card_wide, self.card_high = px(300), px(36), px(330), 0
        # The round shapes and their shadow are painted in a window of their own; the parts you use lie on top of it.
        self.margin = px(22)
        self.back = ink.Canvas(0, 0, self.card_wide + 2 * self.margin, self.high + px(8 + 560) + 2 * self.margin)
        font = ("Segoe UI", -px(15))
        r.configure(bg=BG)
        r.attributes("-topmost", True)
        self.button_sound = self._icon(r, SOUND, self.toggle_speaker)
        self.button_sound.pack_configure(padx=(0, px(4)))
        self.button_mic = tk.Canvas(r, bg=BG, width=px(26), height=px(26), highlightthickness=0, cursor="hand2")
        self.button_mic.pack(side="right", padx=(px(2), px(2)))
        self._hints(self.button_mic, self.toggle_mic)
        box = self.entry_box = tk.Frame(r, bg=BG)
        box.pack(side="left", fill="both", expand=True, padx=(px(11), 0))
        self.entry = tk.Entry(box, bg=BG, fg=INK, insertbackground=INK, relief="flat", font=font, bd=0, highlightthickness=0)
        self.entry.pack(fill="both", expand=True)
        self.status = tk.Label(box, bg=BG, fg=DIM, font=font, anchor="w", cursor="xterm", padx=0, bd=0)   # over the empty typing bar
        self.entry.bind("<Return>", self._typed)
        self.entry.bind("<Escape>", lambda _e: self.entry.delete(0, "end"))
        self.entry.bind("<KeyRelease>", lambda _e: self._show_status())

        self.card = tk.Toplevel(r, bg=BG)          # the last answer, or the whole chat
        self.closer = tk.Toplevel(r, bg=BG)
        x = tk.Label(self.closer, text=CLOSE, bg=BG, fg=INK, font=(ICONS, -px(9)), cursor="hand2", bd=0, padx=0, pady=0)
        x.pack(fill="both", expand=True)
        x.hint = "Close ZeroDive"
        self._hints(x, self.quit)
        for part in (self.card, self.closer):
            part.withdraw()
            part.protocol("WM_DELETE_WINDOW", self.quit)
            part.overrideredirect(True)
            part.attributes("-topmost", True)
        self.permit = tk.Canvas(self.card, bg=BG, highlightthickness=0, bd=0)       # Allow / Don't allow
        self.permit_high, self.permit_until, self.permit_heard = 0, 0.0, ""
        self.permit_question = ""
        self.text = tk.Text(self.card, bg=BG, fg=INK, relief="flat", font=("Segoe UI", -px(14)), wrap="word", state="disabled",
                            highlightthickness=0, bd=0, padx=px(8), pady=px(3), spacing3=px(4), cursor="hand2", height=1, takefocus=0)
        self.text.pack(side="top", fill="both", expand=True)
        self.text.tag_configure("you", foreground="#bdbdbd")
        self.text.tag_configure("zerodive", foreground=INK)
        self.text.tag_configure("step", foreground="#bdbdbd", font=("Segoe UI", -px(12)), spacing3=0)
        self.text.tag_configure("bad", foreground="#ffb4b4")
        self.text.bind("<ButtonRelease-1>", lambda _e: self.toggle_chat())
        self.panel = Panel(self)                   # what a right-click opens
        for part in (self.entry, self.status):     # a click types, a drag moves the bar
            part.bind("<Button-1>", self._grab)
            part.bind("<B1-Motion>", self._drag)
            part.bind("<ButtonRelease-1>", self._dropped)
        r.bind("<Button-3>", self._menu)           # anywhere on the bar, also between its buttons
        self.card.bind("<Button-3>", lambda _e: self.panel.shown or self._menu())

        r.protocol("WM_DELETE_WINDOW", self.quit)
        # Shown once out of sight, so that it knows its width before the first text has to be measured.
        self.card.geometry(f"{self.card_wide - 2 * px(7)}x{px(100)}+-9000+-9000")
        self.card.deiconify()
        self.card.update()
        self.card.withdraw()
        r.update_idletasks()
        handle = lambda win: win32.user32.GetAncestor(win.winfo_id(), 2) or win.winfo_id()
        self.hwnd, self.parts = handle(r), [handle(r), handle(self.card), handle(self.closer)]
        for part in self.parts:
            click_through(part, False)
        get, put = win32.user32.GetWindowLongPtrW, win32.user32.SetWindowLongPtrW
        put(self.hwnd, -20, get(self.hwnd, -20) & ~0x80 | 0x40000)      # a button on the taskbar, although it has no title bar
        place = self.settings.get("place")
        self._go_home(tuple(place) if isinstance(place, list) and len(place) == 2 else None)
        self.back.visible(True)
        r.deiconify()
        r.update()
        self._stack()
        for part in (*self.parts, self.back.hwnd):
            hide_from_capture(part)
        self._show_status()
        self._animate()

    def _stack(self) -> None:
        """The painted shapes below, the parts you use on top of them."""
        for part in (self.back.hwnd, *self.parts):
            self.back.user.SetWindowPos(part, -1, 0, 0, 0, 0, 0x13)

    def _hover(self) -> None:
        """The close button is there only while the mouse is on the bar."""
        x, y = win32.cursor()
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
            else:
                self.closer.withdraw()

    def _hints(self, b, action) -> None:
        def over(inside: bool):
            self.hint = b.hint if inside else ""
            self._show_status()
        b.bind("<Enter>", lambda _e: over(True))
        b.bind("<Leave>", lambda _e: over(False))
        b.bind("<ButtonRelease-1>", lambda _e: action())

    def _icon(self, parent, icon: str, action) -> tk.Label:
        b = tk.Label(parent, text=icon, bg=BG, fg=DIM, font=(ICONS, -round(16 * self.unit)), cursor="hand2", bd=0, padx=round(4 * self.unit))
        b.hint = ""
        self._hints(b, action)
        b.pack(side="right", fill="y")
        return b

    # --- where the bar is -------------------------------------------------------------------
    def _go_home(self, place: tuple[int, int] | None = None) -> None:
        """The top centre of the screen, or where the user dragged it."""
        l, t, r, _ = win32.monitor_rect(*win32.cursor())
        place = place or ((l + r - self.wide) // 2, t + round(14 * self.unit))
        l, t, r, b = win32.monitor_rect(place[0] + self.wide // 2, place[1] + self.high // 2)
        edge = round(8 * self.unit)
        self.x, self.y = min(max(place[0], l + edge), r - self.wide - edge), min(max(place[1], t + edge), b - self.high - edge)
        self.home, self.away = (self.x, self.y), False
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
            self._go_home((self.x, self.y))
            self._save(place=list(self.home))
        elif not self.busy or self.waiting:        # typing here would take the keyboard from the running task
            self._type_here()
        return "break"

    def _place(self) -> None:
        """Put the parts where the bar is, and paint the shapes behind them."""
        u, c, m = self.unit, self.back, self.margin
        px = lambda n: round(n * u)
        x, y, w, h = self.x, self.y, self.wide, self.high
        self.root.geometry(f"{w - 2 * px(7)}x{h - 2 * px(4)}+{x + px(7)}+{y + px(4)}")
        hole = (x + w - px(6), y + px(3))                     # the middle of the round close button
        self.closer.geometry(f"{px(11)}x{px(11)}+{hole[0] - px(5.5)}+{hole[1] - px(5.5)}")
        left, top = x + (w - self.card_wide) // 2, y + h + px(8)
        screen = win32.monitor_rect(x + w // 2, y + h // 2)
        if self.card_high and top + self.card_high > screen[3] and y - px(8) - self.card_high >= screen[1]:
            top = y - px(8) - self.card_high                  # the bar is low on the screen, so the card goes above it
        self.card_top = top
        shapes = [((x, y, x + w, y + h), h / 2)]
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
        front = win32.foreground()
        if self.busy and not self.waiting and win32.pid_of(front) in win32.OWN_PIDS and win32.user32.IsWindow(self.behind):
            win32.activate(self.behind)

    def _settings_closed(self) -> None:
        if self.missed:                            # an answer came while the settings covered it
            self.missed = False
            self.show_until = time.perf_counter() + 10
        self._fill()
        self._show_status()

    def move_home(self) -> None:
        self._go_home()
        self._save(place=None)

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
                            words, bad = "It works, but it points badly at things in pictures. Buttons that Windows can name are fine.", True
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
                words = "Ready. " + ("Words appear while you speak." if found["live"] else "Words appear when you finish speaking.")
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
        c.create_text(left + px(17), y + px(17), text=SHIELD, font=(ICONS, -px(17)), fill=HOT)
        x = left + px(44)
        title = c.create_text(x, y - px(1), anchor="nw", width=right - x, text=f"{what[:1].upper()}{what[1:]}?", fill=INK, font=("Segoe UI Semibold", -px(15)))
        bottom = c.bbox(title)[3]
        if where:
            where = where if len(where) <= 38 else where[:37] + "\u2026"
            bottom = c.bbox(c.create_text(x, bottom, anchor="nw", text=f"in {where}", fill=DIM, font=("Segoe UI", -px(13))))[3]
        y = max(bottom, y + px(34)) + px(10)
        detail = "\n".join(rest).strip()
        if detail:                                           # the message or command itself
            words = c.create_text(left + px(10), y + px(7), anchor="nw", width=right - left - px(20), text=detail, fill=INK, font=("Segoe UI", -px(13)))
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
            c.create_text(bx + w / 2, y + h / 2, text=text, fill=ink_, font=("Segoe UI Semibold", -px(14)), tags=tag)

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
            button(2, "Allow for this task, don\u2019t ask again", ALWAYS, left, right - left, "#6e6e6e", "#7e7e7e", INK)
            y += h + px(8)
        c.create_text(wide / 2, y, anchor="n", text="", fill="#c4c4c4", font=("Segoe UI", -px(12)), tags="hint")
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
            self.card_high = min(tall, round((420 if self.opened else 190) * u))
        else:
            self.card_high = 0
        self._place()
        if bool(self.card_high) != shown:
            if self.card_high:
                self.card.deiconify()
                self._stack()
            else:
                self.card.withdraw()

    def _fill(self) -> None:
        """The last request and its answer; everything when the chat is opened."""
        shown = self.said
        if not self.opened:
            last = max((i for i, (kind, _) in enumerate(shown) if kind == "you"), default=0)
            shown = [x for x in shown[last:] if x[0] != "step" or x is shown[-1]]
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for n, (kind, text) in enumerate(shown):
            self.text.insert("end", text + ("\n" if n < len(shown) - 1 else ""), kind)
        self.text.configure(state="disabled")
        self._fit()
        self.text.see("end")

    def _add(self, kind: str, text: str, show: bool | None = True) -> None:
        """`show`: False only keeps it in the chat and folds the card away; None leaves the card as it is."""
        self.said = self.said[-400:] + [(kind, text.strip())]
        if show is not None:
            self.missed = bool(show and self.panel.shown)
            self.show_until = time.perf_counter() + max(7, min(25, 4 + len(text) / 14)) if show else 0    # time to read it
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

    def toggle_chat(self) -> None:
        self.opened = not self.opened
        if not self.opened:
            self.show_until = 0
        self._fill()
        self._show_status()

    def toggle_speaker(self) -> None:
        self.speaker = not self.speaker
        if self.mouth:
            self.mouth.enabled = self.speaker
            if not self.speaker:
                self.mouth.hush()
        self._save(speaker=self.speaker)
        self._show_status()
        if self.hint:
            self.hint = self.button_sound.hint
            self._show_status()

    def _type_here(self, _event=None) -> None:
        self.root.focus_force()
        self.entry.focus_set()

    def _show_status(self) -> None:
        """The line in the empty typing bar, and the icons."""
        on = bool(self.ear and self.ear.on)
        self.button_mic.hint = "Stop listening" if on else "Talk to ZeroDive"
        self.button_sound.configure(text=SOUND if self.speaker else SOUND_OFF, fg=DIM if self.speaker else HOT)
        self.button_sound.hint = "Turn my voice off" if self.speaker else "Turn my voice on"
        words, colour = self.words, INK
        if self.hint:
            words, colour = self.hint, DIM
        elif words:
            room = max(20, round(self.entry_box.winfo_width() / self.unit / 7.4))
            words = "\u2026" + words[-room:] if len(words) > room else words      # the newest words matter
        elif self.waiting:
            words, colour = "Say yes or no" if self.waiting == "confirm" else "Say or type your answer", BLUE
        elif self.busy and self.panel.shown:
            words, colour = "Paused for the settings", HOT
        elif self.paused:
            words, colour = "Paused, the mouse is yours", HOT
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
            c.create_text(13 * u, 13 * u, text=MIC, font=(ICONS, -round(17 * u)), fill=DIM)
        if self.waiting == "confirm":
            left = max(0, math.ceil(self.permit_until - now))
            self.permit.itemconfigure("hint", text=(self.permit_heard or "Or say yes, no, or what to do instead") + f"  \u00b7  {left} s")
        self.root.after(45, self._animate)

    def _partial(self, text: str) -> None:
        self.words = text if self.subtitles else ""
        self._show_status()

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
            front = win32.foreground()
            if front == self.parts[1]:
                self.panel.focused = True
            elif self.panel.focused and front and front != self.parts[0]:
                self.panel.close()                     # the user clicked somewhere else
        elif not self.opened and not self.waiting and self.card_high and time.perf_counter() > self.show_until:
            x, y = win32.cursor()
            l, t = self.x - round(15 * self.unit), min(self.y, self.card_top)
            if self.busy or l <= x < l + self.card_wide and t <= y < t + self.high + self.card_high + 10:
                self.show_until = time.perf_counter() + 1      # still in use
            else:
                self._fit()
        if self.away and not self.panel.shown and self.agent and not self.agent.runner.marks:
            self._go_home(self.home)
        ear = self.ear
        if ear and ear.on and not self.busy and time.perf_counter() - ear.last_voice > MIC_TIMEOUT:
            ear.close()
            self._add("step", "The microphone turned itself off after 3 quiet minutes.")
            self._show_status()
        self.root.after(30, self._poll)

    def _watch_front(self) -> None:
        """Remember which window the user was in, by handle only. Nothing is read from it."""
        if not self.closing:
            front = win32.foreground()
            if front and win32.pid_of(front) not in win32.OWN_PIDS and win32.title(front):
                self.behind = front
            self.root.after(150, self._watch_front)

    # --- what the user says or types --------------------------------------------------------
    def _typed(self, _event=None) -> None:
        text = self.entry.get().strip()
        self.entry.delete(0, "end")
        if text:
            self.submit(text)

    def heard(self, text: str, over: bool = False, sentence=None) -> None:            # from the ear's thread
        self.ui.put(lambda: self._heard(text, over, sentence) if sentence else self.submit(text, spoken=True, over=over))

    def _heard(self, text: str, over: bool, sentence) -> None:
        """`text` is a first draft. The exact words follow within about a second, and may still grow when the user talks on."""
        words = plain(text)
        if words in STOP_WORDS:                    # stopping cannot wait, and a needless stop does no harm
            sentence.taken = True
            return self.submit(text, spoken=True, over=over)
        if len(words.split()) > 1 and not (over or self.busy or self.waiting) and self.jobs.empty() and words not in NEW_CHAT:
            self.busy = True
            self.jobs.put((text, "", sentence))    # get ready with the draft; nothing is done before the exact words are there
            return

        def wait():
            exact = sentence.take(quiet=1.5 if self.busy else 0)      # a pause for breath must not cut a request in two
            self.ui.put(lambda: self.submit(exact, spoken=True, over=over))
        threading.Thread(target=wait, daemon=True).start()

    def _exact(self, sentence) -> str:
        """For the agent: the exact words of the request it is getting ready for, or "" when they are no request."""
        text = sentence.take()
        words = plain(text)
        if not words or words in STOP_WORDS or words in NEW_CHAT:
            self.ui.put(lambda: self.submit(text, spoken=True))
            return ""
        self.doing = text
        self.ui.put(lambda: (self._partial(""), self._add("you", text, self._subtitled(text, ""))))
        return text

    def submit(self, text: str, spoken: bool = False, over: bool = False) -> None:
        """`over`: it was said while ZeroDive itself was talking, so it could be ZeroDive's own voice."""
        self._partial("")
        words = plain(text)
        if not words:
            return
        if words in NEW_CHAT:                      # also in the middle of a task or a question
            return self.new_chat()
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
        if self.mouth:
            self.mouth.hush()
        if words in STOP_WORDS:
            waiting = []
            while not self.jobs.empty():           # also what was still to come
                waiting.append(self.jobs.get_nowait())
            for job in waiting:
                if isinstance(job, Model) or job == FORGET:      # but a newly chosen model stays chosen
                    self.jobs.put(job)
            if self.busy and self.agent:
                self.agent.hands.stop("you said stop")
            elif self.agent:
                self.jobs.put(None)                # take the drawings off the screen
            return
        if spoken and (self.busy or over) and len(words.split()) < 2:
            self._add("step", f'Heard "{text}".', None)  # a stray word must not interrupt the work
            return
        correction = bool(self.busy and self.agent and not simple_command(text))
        self._add("you", text, self._subtitled(text, self.doing if correction else ""))
        if correction:
            # A correction, or the rest of the wish: the running task ends, and the new one knows about it.
            self.agent.hands.stop(NEW_WORDS)
            self.jobs.put((text, self.doing, None, spoken))
        else:
            self.jobs.put((text, "", None, spoken))              # "open Notepad" can wait until the running task is done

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
        waiting = []
        while not self.jobs.empty():
            waiting.append(self.jobs.get_nowait())
        for job in waiting:
            if isinstance(job, Model):
                self.jobs.put(job)
        if self.agent and (self.busy or self.waiting):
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
            return
        try:
            self.ear.close() if self.ear.on else self.ear.open()
        except Exception as e:  # noqa: BLE001 - no microphone, or Windows privacy settings block it
            self._add("bad", f"The microphone did not open: {e}")
        self.words = ""
        self._show_status()
        if self.hint:
            self.hint = self.button_mic.hint
            self._show_status()

    # --- questions from the agent (called on its thread) ------------------------------------
    def _ask(self, question: str) -> str:
        return self._wait("ask", question, 180) or "(no answer)"

    def _tell(self, words: str) -> None:
        """An answer in the middle of a task that goes on."""
        self.ui.put(lambda: self._add("zerodive", words, True if self.subtitles else None))
        if self.mouth:
            self.mouth.say(words)

    def _confirm(self, question: str) -> bool | str:
        """True, False, or what the user wants instead."""
        question, _, choices = question.partition("\n\nAllow it")
        self.permit_lasts = "for this task" in choices       # money, for example, is asked for every time
        answer = self._wait("confirm", question, 60)
        return answer if isinstance(answer, str) else answer is True

    def _wait(self, kind: str, question: str, seconds: float):
        while not self.answers.empty():
            self.answers.get_nowait()
        while self.panel.shown:                    # a question must be seen
            self.agent.hands.sleep(0.05)

        def show():
            self.waiting = kind
            if kind == "confirm":
                self.permit_question = question
                self._draw_permit(question, time.perf_counter() + seconds)
            self._show_part()
            self._reachable()
            self._add("zerodive", question)
            self._show_status()
        self.ui.put(show)
        if self.mouth:
            self.mouth.say(question.split("\n")[0] + (" Allow it?" if kind == "confirm" else ""))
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
        yes = bool(not self.busy or self.waiting or self.panel.shown)
        bar, card, closer = self.parts
        click_through(card, not yes)
        for part in (bar, closer):
            never_active(part, not yes)

    def _pause(self, paused: bool) -> None:
        def show():
            self.paused = paused
            self._show_status()
        self.ui.put(show)

    def _on_bar(self, x: int, y: int) -> bool:
        edge = round(12 * self.unit)
        return self.x - edge <= x < self.x + self.wide + edge and self.y - edge <= y < self.y + self.high + edge

    @contextlib.contextmanager
    def _aside(self, *points):
        """Let a click of our own reach what lies under the bar."""
        bar = [self.parts[0], self.parts[2]] if any(self._on_bar(*p) for p in points) else []
        for part in bar:
            click_through(part, True)
        try:
            yield
        finally:
            if bar:
                time.sleep(0.05)     # Windows delivers the click a moment later
            for part in bar:
                click_through(part, False)

    def _work(self) -> None:
        overlay = Overlay()
        overlay.ready()
        eyes = Eyes()
        self.agent = Agent(self.model, eyes, Hands(), confirm=self._confirm, ask=self._ask, overlay=overlay,
                           show=lambda s: self.ui.put(lambda: self._add("step", s, None)), say=self._tell)
        self.agent.hands.aside, self.agent.hands.on_bar = self._aside, self._on_bar
        self.agent.hands.on_pause, self.agent.hands.hold = self._pause, lambda: self.panel.shown
        self.agent.on_ignore = self._ignored
        self.overlay, self.eyes = overlay, eyes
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
            if task is None:
                self.agent.runner.clear_marks()
                continue
            if isinstance(task, Model):
                old = self.agent.model
                self.agent.use(task)
                if old and old is not task:
                    old.close()
                continue
            if task == FORGET:
                self.agent.new_chat()
                self.agent.runner.clear_marks()
                continue
            if task == QUIT:
                overlay.close()
                eyes.close()
                self.ui.put(self.root.destroy)
                return
            self._run(*task)

    def _run(self, task: str, during: str = "", sentence=None, spoken: bool = False) -> None:
        self.doing = f"{during} ... {task}"[-600:] if during else task
        def begin():
            self.busy = True
            self._reachable()
            self._show_status()
        self.ui.put(begin)
        front = win32.foreground()
        if not self.panel.shown and (not front or win32.pid_of(front) in win32.OWN_PIDS):
            behind = self.behind if win32.user32.IsWindow(self.behind) else next((x.hwnd for x in win32.windows()), 0)
            if behind:
                win32.activate(behind)
        try:
            out = self.agent.run(task, during, (lambda: self._exact(sentence)) if sentence else None, spoken)
        except Exception as e:  # noqa: BLE001 - keep the window alive, and say what went wrong
            from .agent import Outcome
            self.agent.hands.disarm()
            out = Outcome("failed", f"Something broke inside ZeroDive: {type(e).__name__}: {e}")
        self.results.append(out)
        marks = [m.rect for m in self.agent.runner.marks if m.rect]

        def end():
            self.busy = False
            self._reachable()
            replaced = out.answer in (NEW_WORDS, NEW_CHAT_ASKED, NO_REQUEST, NOT_MEANT)
            good = out.status == "done"
            words = out.answer or ("Done." if good else out.status)
            if not good:
                words = {"stopped": "Stopped: ", "denied": "Not done: ", "failed": "I could not do it: "}[out.status] + words
            if not replaced:
                # A command that worked needs no words. One that did not must say so, unless the user stopped it on purpose.
                show = self._subtitled(self.doing if sentence else task, during) if good else out.status != "stopped" or "clicked" in out.answer
                self._add("zerodive" if good else "bad", words, show)
                if self.mouth and out.status != "stopped":
                    self.mouth.say(words)
            self._make_room(marks or [])
            self._show_status()
        self.ui.put(end)

    def _make_room(self, marks: list) -> None:
        """Never sit on top of the thing we are pointing at."""
        if self.panel.shown:                       # not away from under the user's mouse
            return self._fit()
        l, t, r, b = win32.monitor_rect(self.x + self.wide // 2, self.y)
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

    def _warm(self) -> None:
        """The user starts to speak: open the connection to the model now, so that it is ready when they finish."""
        model = self.model if not self.agent else self.agent.model
        if model and not self.busy:
            threading.Thread(target=model.warm, daemon=True).start()

    def _app_names(self) -> list[str]:
        """Names the user is likely to say, for the speech services: names of apps only, never titles of documents or pages."""
        found = ["ZeroDive", "Zero Dive"]
        if self.agent:
            apps = self.agent.runner.apps
            for x in win32.windows(minimized=True)[:15]:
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
            own = found["careful"]
            if isinstance(own, OnPC):              # have it ready before the first word
                if not own.here():
                    self.ui.put(lambda: self._add("step", "Downloading the speech model for this PC, only this once (32 MB)\u2026"))
                if problem := own.check():
                    raise RuntimeError(f"the speech model could not be made ready ({problem})")
            ear = self._new_ear(found)
        except Exception as e:  # noqa: BLE001 - typing still works
            message = f"Voice is not available: {type(e).__name__}: {str(e)[:200]}"
            self.want_voice = False
            self.ui.put(lambda: (self._add("bad", message), self._show_status()))
            return

        self.ui.put(lambda: self._use_ear(ear, self.want_listen))

    def _new_ear(self, found: dict):
        from .voice import Ear
        ear = Ear(self.heard, lambda text: self.ui.put(lambda: self._partial(text)), public=self._app_names, **found)
        ear.started, ear.wrote, ear.trouble = self._warm, self._log_speech, self._not_heard
        return ear

    def _use_ear(self, ear, on: bool) -> None:            # on the window's thread
        from .voice import Mouth
        if self.mouth:
            self.mouth.ear = ear
        else:
            self.mouth = Mouth(ear)
            self.mouth.enabled = self.speaker
        ear.interrupted = self.mouth.hush
        self.ear = ear
        if on:
            self.toggle_mic()
        self._show_status()

    def _hotkey(self) -> None:
        if not win32.user32.RegisterHotKey(None, 1, 0x0001 | 0x0002 | 0x4000, ord("G")):
            self.ui.put(lambda: self._add("step", f"{HOTKEY} is taken by another program; use the mic button."))
            return
        msg = w.MSG()
        while win32.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:
                self.ui.put(self.toggle_mic)

    def quit(self) -> None:
        if self.closing:
            return
        self.closing = True
        if _only:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(_only))     # it may be opened again right away
        if self.agent:
            self.agent.hands.stop("ZeroDive was closed")
        self.answers.put(None)
        if self.ear:
            self.ear.close()
        if self.mouth:
            self.mouth.hush()
        self.jobs.put(QUIT)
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


def already_open() -> bool:
    """Two bars would both listen and both act, so a second start only shows the first one."""
    global _only
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    _only = kernel.CreateMutexW(None, False, "ZeroDive is open")
    if ctypes.get_last_error() != 183:
        return False
    find = ctypes.WinDLL("user32").FindWindowW
    find.restype = ctypes.c_void_p
    window = find("TkTopLevel", "ZeroDive")
    if window:
        win32.user32.SetForegroundWindow(ctypes.c_void_p(window))
    return True


def _leave(app: App) -> None:
    """Closed in the middle of a task, the agent may still be waiting for the model's reply. Do not wait with it."""
    while not app.closing:
        time.sleep(0.2)
    time.sleep(3)
    for child in multiprocessing.active_children():
        child.terminate()
    os._exit(0)


def start(spec: str = "", voice: bool = True) -> int:
    if already_open():
        return 0
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ZeroDive")     # its own icon on the taskbar
    try:
        model, problem = Model(spec), ""
    except ModelError as e:
        model, problem = None, f"No AI model yet: {e}"
    app = App(model, problem, voice)
    threading.Thread(target=_leave, args=(app,), daemon=True).start()
    app.root.mainloop()
    os._exit(0)              # everything is closed by now; waiting for the network threads would take seconds
