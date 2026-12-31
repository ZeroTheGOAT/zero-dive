"""The card that a right-click on the bar opens: the model that thinks, the one that writes down speech, and the other settings."""
from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import font as tkfont

from . import codex_bridge, first_action as benchmark, generalist, models, natural, shortcuts
from .look import BACK, KEY, NEXT, REFRESH, TICK, font, on_canvas
from .models import CONFIG, EARS, KEYLESS, PC_EARS, PROVIDERS, SPEECH, TITLES, ModelError, Offer, provider_of
from .system import MAC, PC, desktop

BG, PLATE, OVER, INK, DIM, FAINT = "#585858", "#484848", "#6b6b6b", "#ffffff", "#d2d2d2", "#b0b0b0"
BLUE, DARK, BAD, ON = "#92c7f9", "#13202c", "#ffb4b4", "#8fe3a0"      # ON: status words such as "On" are green
NAMES = {"none": "Off", "minimal": "Minimal", "low": "Low", "medium": "Medium", "high": "High", "xhigh": "X-high", "max": "Max"}
SHORT = {**NAMES, "minimal": "Min", "medium": "Med"}
LOCAL = ("ollama", "lmstudio", "pc")


class Panel:
    def __init__(self, app):
        self.app, self.shown, self.page = app, False, ""
        self.high = 0                       # what the page needs, for the card around it
        self.note, self.bad = "", False     # the line under the thinking efforts
        self.trying = ""                    # the model that is being tried out
        self.ears_note, self.ears_bad = "", False      # the line under the transcription model
        self.voice_note, self.voice_bad = "", False    # the line under the voices
        self.listening = False              # the shortcut page is waiting for the new keys to be pressed
        self.hotkey_note, self.hotkey_bad = "", False   # the line under the shortcut
        self.hotkey_busy, self.hotkey_trying = False, ""  # the shortcut that is being registered
        self._keys_bottom = 0
        self.bridge_busy, self.bridge_report = False, None   # Codex subscription bridge check (codex_bridge page)
        self.bridge_note, self.bridge_bad = "", False
        self.ears = False                   # the pages are about the transcription model
        self.provider = ""                  # the one whose models are listed
        self.offers: dict[tuple, list[Offer]] = {}     # by what they are for and the provider
        self.focused = False                # the card has had the keyboard, so losing it means a click elsewhere
        self.turn = 0                       # answers for a page that is gone are ignored
        self.art: dict = {}
        self.keys = False                   # it was opened with the keyboard, and gives the keyboard back
        self.items: list[tuple] = []        # what can be chosen on this page: (canvas, tag, action, light, its words)
        self.at: dict[str, str] = {}        # which one the arrow keys are on, for each page
        self.fresh = False                  # a page that has not been read out yet
        self.heading = self.about = ""
        self.sought, self.counting = "", None
        px = self.px = lambda n: round(n * app.unit)
        self.wide = app.card_wide - 2 * px(7)
        self.frame = tk.Frame(app.card, bg=BG)
        look = dict(bg=BG, highlightthickness=0, bd=0, width=self.wide)
        self.head, self.body = tk.Canvas(self.frame, height=1, **look), tk.Canvas(self.frame, height=1, yscrollincrement=1, **look)
        self.head.pack(side="top", fill="x")
        self.body.pack(side="top", fill="both", expand=True)
        self.field = tk.Entry(self.head, bg=PLATE, fg=INK, insertbackground=INK, relief="flat", bd=0, highlightthickness=0, font=font(px(14)))
        self.field.bind("<KeyRelease>", self._typed)
        for key, step in (("<Down>", 1), ("<Up>", -1), ("<Tab>", 1), ("<Shift-Tab>", -1)):
            app.card.bind(key, lambda e, s=step: self._move(s, e))
        app.card.bind("<Return>", self._enter)
        app.card.bind("<space>", self._space)
        app.card.bind("<Escape>", self._escaped)
        app.card.bind("<KeyPress>", self._key_pressed)      # the shortcut page reads every other key itself
        app.card.bind("<MouseWheel>", self._wheel)
        if MAC and tk.TkVersion >= 8.7:     # two fingers on a trackpad are an event of their own there
            app.card.bind("<TouchpadScroll>", self._two_fingers)
        self.fonts = {name: tkfont.Font(root=app.root, font=font(px(size), bold)) for name, size, bold in
                      (("text", 14, False), ("bold", 14, True), ("small", 12, False), ("big", 17, True))}

    # --- open and close -------------------------------------------------------------------
    def toggle(self) -> None:
        self.close() if self.shown else self.open()

    def open(self, keys: bool = False) -> None:
        self.shown, self.focused, self.keys = True, False, keys       # from now on a running task waits
        self.at.clear()
        self.app._show_part()
        self.main()
        self.app._reachable()
        self.app._show_status()
        self.app.card.focus_force()
        if MAC or keys:
            desktop.take_keyboard(self.app.parts[1])
        model = self.app.model
        if model and model.levels is None and not self.trying:      # OpenRouter knows the efforts of each model
            self._load(model.provider, self._learned)

    def close(self) -> None:
        if not self.shown:
            return
        self.app._give_back()               # before the task goes on
        if self.keys:
            self.app._return_keyboard()     # while the card is still there; afterwards Windows picks a window itself
        was_listening = self.listening
        self.shown, self.page, self.listening = False, "", False
        if was_listening:
            self.app.resume_hotkeys()               # closed while waiting for keys: shortcuts work again
        self.turn += 1
        self.field.delete(0, "end")
        self.app._show_part()
        self.app._reachable()
        self.app._settings_closed()

    # --- with the keyboard ------------------------------------------------------------------
    def _choices(self) -> list[tuple]:
        return sorted(self.items, key=lambda i: i[0] is self.head)       # Back and the key come last

    def _here(self) -> tuple | None:
        tag = self.at.get(self.page)
        return next((i for i in self.items if i[1] == tag), None)

    def _move(self, step: int, event=None) -> str | None:
        """The arrow keys and Tab light up one choice after the other."""
        if self.listening:                         # arrows and Tab are keys the user may want in a shortcut
            return self._capture(event)
        if not (self.shown and self.app.screen_reader):
            return None
        found, here = self._choices(), self._here()
        if found:
            n = found.index(here) + step if here else 0 if step > 0 else -1
            if here:
                here[3](False)
            self.at[self.page] = found[n % len(found)][1]
            self._light()
            self.app._announce(f"{self._words()}, {n % len(found) + 1} of {len(found)}")
        return "break"

    def _light(self) -> None:
        """Show where the arrow keys are, and scroll there."""
        here = self._here()
        if not here:
            return
        here[3](True)
        if here[0] is self.body and self.length > self.view:
            _, top, _, end = self.body.bbox(here[1])
            seen = self.body.canvasy(0)
            if top < seen or end > seen + self.view:
                self.body.yview_moveto(max(0, top - self.view / 2) / self.length)
                self._thumb()

    def _words(self) -> str:
        here = self._here()
        return here[4] if here else ""

    def _enter(self, _event=None) -> str | None:
        """Enter or the space bar chooses what is lit up; otherwise Enter takes what was typed."""
        if not self.shown:
            return None
        if self.listening:
            return self._capture(_event)
        here, page = self._here(), self.page
        if here:
            here[2]()
            if self.shown and self.page == page:       # a switch: say what it is now
                self.app._announce(self._words())
        elif page in ("models", "key"):
            self._entered()
        return "break"

    def _escaped(self, _event) -> None:
        if self.shown:
            if self.app.agent:
                self.app.agent.hands.ignore_esc()      # it must not stop the task as well
            if self.listening:
                self._stop_listening()                 # first Escape only cancels the capture
                return
            self.back()

    def back(self) -> None:
        if self.page == "hotkey":
            if self.listening:
                self._stop_listening()
                return
            self.hotkey_note, self.hotkey_bad = "", False
            self.main()
        elif self.page == "main":
            self.close()
        elif self.page == "codexbridge":
            self.providers()
        elif self.page in ("providers", "voices", "mic", "bridge", "bench"):
            self.main()
        else:
            self.providers(self.ears)

    def _learned(self, offers: list[Offer]) -> None:
        model = self.app.model
        offer = next((o for o in offers if model and o.id == model.name), None)
        if offer:
            model.levels, model.title, model.most = offer.levels or [], offer.title, offer.most
        if self.page == "main":
            self.main()

    # --- drawing ----------------------------------------------------------------------------
    def _plate(self, c: tk.Canvas, x, y, w, h, radius, colour, tag="") -> int:
        return c.create_image(x, y, anchor="nw", image=self._on(w, h, radius, colour, BG), tags=tag)

    def _short(self, text: str, room: int, font: str = "text") -> str:
        measure = self.fonts[font].measure
        if measure(text) <= room:
            return text
        while text and measure(text + "\u2026") > room:
            text = text[:-1]
        return text.rstrip() + "\u2026"

    def _press(self, c: tk.Canvas, tag: str, action, normal=None, words: str = "") -> None:
        """Lights up under the mouse, and does something on a click. `normal` is what lights up: (item, its image, the bright one)."""
        def look(inside: bool):
            c.configure(cursor="hand2" if inside else "")
            if normal:
                c.itemconfigure(normal[0], image=normal[2 if inside else 1], state="normal")
        def light(on: bool):
            if normal:
                c.itemconfigure(normal[0], image=normal[2 if on else 1], state="normal")
        self.items.append((c, tag, action, light, words))
        c.tag_bind(tag, "<Enter>", lambda _e: look(True))
        c.tag_bind(tag, "<Leave>", lambda _e: look(False))
        c.tag_bind(tag, "<ButtonRelease-1>", lambda _e: (c.configure(cursor=""), action()))

    @staticmethod
    def _value_colour(value: str) -> str:
        """Status colour of a row's value: a setting that is on is green, everything else stays grey."""
        return ON if value == "On" or value.startswith("On \u00b7") else DIM

    def _row(self, c: tk.Canvas, y: int, tag: str, title: str, action, value: str = "", under: str = "", mark: str = "", on: str = BG) -> int:
        """A line to click: what it is on the left, its value or a sign on the right, and maybe a smaller line under it."""
        px, h = self.px, self.px(46 if under else 34)
        look = lambda colour: self._on(self.wide - px(8), h, px(9), colour, on)
        plate = c.create_image(px(4), y, anchor="nw", image=look(on), tags=tag)
        right = self.wide - px(14)
        if mark:
            on_canvas(c, right, y + h / 2, mark, px(12), BLUE if mark == TICK else FAINT, anchor="e", tags=tag)
            right -= px(20)
        room = right - px(14)
        if value:
            shown = self._short(value, room - self.fonts["text"].measure(title) - px(14))
            c.create_text(right, y + h / 2, anchor="e", text=shown, fill=self._value_colour(value), font=self.fonts["text"], tags=tag)
            room -= self.fonts["text"].measure(shown) + px(10)
        c.create_text(px(14), y + (px(15) if under else h / 2), anchor="w", text=self._short(title, room), fill=INK, font=self.fonts["text"], tags=tag)
        if under:
            c.create_text(px(14), y + px(32), anchor="w", text=self._short(under, room, "small"), fill=FAINT, font=self.fonts["small"], tags=tag)
        self._press(c, tag, action, (plate, look(on), look(OVER)), ", ".join(x for x in ("Transcription model" if tag == "ears-model" else title, value, under, "chosen" if mark == TICK else "") if x))
        return y + h

    def _on(self, w, h, radius, colour, ground):
        """A rounded shape on that background, drawn once and kept."""
        look = (w, h, radius, colour, ground)
        if look not in self.art:
            self.art[look] = self.app._plate(*look)
        return self.art[look]

    def _begin(self, page: str) -> None:
        if page != self.page or page in ("models", "key"):
            self.fresh, self.heading, self.about = True, "", ""
            if page in ("models", "key"):
                self.at.pop(page, None)
        if page != self.page:
            self.listening = False                 # leaving the shortcut page ends a capture
        self.page = page
        self.turn += 1
        self.items.clear()
        self.sought = ""
        if self.shown and self.app.root.focus_get() is self.field:
            self.app.card.focus_set()              # the arrow keys and Enter must not go to a field that is gone
        for c in (self.head, self.body):
            c.delete("all")
            c.configure(cursor="")
        self.field.delete(0, "end")
        self.field.configure(show="")

    def _end(self, head: int, body: int, most: int = 372) -> None:
        """Give both parts their height. A long list scrolls."""
        self.length, self.view = body, min(body, self.px(most) - head)
        self.head.configure(height=max(1, head))
        self.body.configure(height=self.view, scrollregion=(0, 0, self.wide, max(body, self.view)))
        self.body.yview_moveto(0)
        self._thumb()
        self.high = head + self.view
        self.app._fit()
        self._light()
        if self.fresh and self.shown:
            self.fresh = False
            self.app._announce(". ".join(x.rstrip(".") for x in (self.heading or "Settings. Arrow keys to move, Enter to choose, Escape to go back", self.about, self._words()) if x))

    def _thumb(self) -> None:
        self.body.delete("thumb")
        if self.length > self.view:
            top, high = self.body.canvasy(0), max(self.px(24), self.view * self.view / self.length)
            y = top + (self.view - high) * top / (self.length - self.view)
            self.body.create_line(self.wide - self.px(2), y + self.px(3), self.wide - self.px(2), y + high - self.px(3), width=self.px(3), capstyle="round", fill="#8a8a8a", tags="thumb")

    def _wheel(self, event) -> None:
        if self.shown and self.length > self.view:
            notch = 1 if MAC and abs(event.delta) < 30 else 120        # what the older Tk of a Mac counts
            self.body.yview_scroll(round(-event.delta / notch * self.px(20 if notch == 1 else 60)), "units")
            self._thumb()

    def _two_fingers(self, event) -> None:
        down = event.delta & 0xFFFF
        if self.shown and self.length > self.view:
            self.body.yview_scroll(-(down - 0x10000 if down & 0x8000 else down), "units")
            self._thumb()

    def _title(self, text: str, key: bool = False) -> int:
        """The top of a page: back, where we are, and maybe the key."""
        c, px = self.head, self.px
        self.heading = text
        look = [self._on(px(28), px(28), px(14), colour, BG) for colour in (BG, OVER)]
        plate = c.create_image(px(4), px(3), anchor="nw", image=look[0], tags="back")
        on_canvas(c, px(18), px(17), BACK, px(12), INK, tags="back")
        self._press(c, "back", self.back, (plate, *look), "Back")
        c.create_text(px(40), px(17), anchor="w", text=self._short(text, self.wide - px(90), "bold"), fill=INK, font=self.fonts["bold"])
        if key:
            x = self.wide - px(32)
            plate = c.create_image(x, px(3), anchor="nw", image=look[0], tags="key")
            on_canvas(c, x + px(14), px(17), KEY, px(15), DIM, tags="key")
            self._press(c, "key", lambda: self.key(self.provider), (plate, *look), "Change the key")
        return px(38)

    def _input(self, y: int, hint: str) -> int:
        px = self.px
        self._plate(self.head, px(4), y, self.wide - px(8), px(34), px(9), PLATE)
        self.head.create_window(px(14), y + px(17), anchor="w", window=self.field, width=self.wide - px(28), height=px(22))
        self.hint = hint
        self._hint()
        self.field.focus_force()
        return y + px(34)

    def _hint(self) -> None:
        """What to type, shown in the empty field."""
        if not hasattr(self, "hint_label"):
            self.hint_label = tk.Label(self.field, bg=PLATE, fg=FAINT, font=self.fonts["text"], bd=0, padx=0, pady=0, cursor="xterm")
            self.hint_label.bind("<Button-1>", lambda _e: self.field.focus_force())
        self.hint_label.configure(text=self.hint)
        self.hint_label.place_forget() if self.field.get() else self.hint_label.place(x=2, rely=0.5, anchor="w")

    # --- the pages --------------------------------------------------------------------------
    def main(self) -> None:
        self._begin("main")
        self.ears = False
        app, c, px, model = self.app, self.body, self.px, self.app.model
        levels = (model.levels or []) if model else []
        waiting = bool(model and model.levels is None)
        note = self.note
        if not note and levels:
            note = "Used for corrections, multi-step requests and retries."
        elif not note and waiting:
            note = "Looking up its thinking efforts\u2026"
        elif not note and model:
            note = "Claude sets this itself here. Through OpenRouter you can choose." if model.provider == "anthropic" else "This model has no thinking efforts to choose from."
        elif not note:
            note = "Choose a provider and add its key to begin."
        words = c.create_text(px(14), 0, anchor="nw", width=self.wide - px(28), text=note, font=self.fonts["small"], fill=BAD if self.bad else FAINT)
        tall = c.bbox(words)[3] - c.bbox(words)[1]
        group = px(4) + 2 * px(34) + px(30) + (px(34) if levels else 0) + tall + px(10)
        self._plate(c, 0, 0, self.wide, group, px(11), PLATE)
        y = px(4)
        y = self._row(c, y, "provider", "Provider", self.providers, TITLES[model.provider] if model else "Choose", mark=NEXT, on=PLATE)
        y = self._row(c, y, "model", "Model", lambda: self.models(model.provider) if model else self.providers(),
                      model.title if model else "None yet", mark=NEXT, on=PLATE)
        c.create_text(px(14), y + px(16), anchor="w", text="Thinking effort", fill=INK, font=self.fonts["text"])
        y += px(30)
        if levels:
            now = models.nearest(model.effort or "none", levels)
            names, w, h = NAMES if len(levels) <= 5 else SHORT, (self.wide - px(20)) // len(levels), px(28)
            for n, level in enumerate(levels):
                x, tag, chosen = px(10) + n * w, f"level-{level}", level == now and not model.refused
                usual, bright = (self._on(w - px(3), h, px(8), colour, PLATE) for colour in ((BLUE, BLUE) if chosen else ("#5f5f5f", "#777777")))
                plate = c.create_image(x + px(1.5), y, anchor="nw", image=usual, tags=tag)
                c.create_text(x + w / 2, y + h / 2, text=names[level], fill=DARK if chosen else INK, font=self.fonts["small"], tags=tag)
                self._press(c, tag, lambda e=level: self.effort(e), (plate, usual, bright), f"Thinking effort {NAMES[level]}" + (", chosen" if chosen else ""))
            y += px(34)
        c.coords(words, px(14), y)
        c.tag_raise(words)
        y = self._hearing(group + px(6)) + px(6)

        def after(action):
            return lambda: (self.close(), action())
        y = self._row(c, y, "hotkey", "Shortcuts", self.hotkey_page, shortcuts.display(app.hotkey_spec), mark=NEXT)
        bridge = ("On" if app.generalist_on else "Off") + " \u00b7 " + generalist.TITLES[app.generalist_agent]
        y = self._row(c, y, "bridge", "Generalist bridge", self.bridge, bridge, mark=NEXT)
        y = self._row(c, y, "bench", "Benchmark", self.bench_page, self._bench_value(), mark=NEXT)
        y = self._row(c, y, "voice", "Voice", self.voices, natural.VOICES.get(app.voice, ("Built-in",))[0], mark=NEXT)
        y = self._row(c, y, "mic", "Turn the mic off when quiet", self.mic, self._minutes(app.mic_minutes), mark=NEXT)
        y = self._row(c, y, "subtitles", "Subtitles when I ask something", lambda: (app.toggle_subtitles(), self.main()), "On" if app.subtitles else "Off")
        y = self._row(c, y, "reader", "Screen reader support", lambda: (app.toggle_screen_reader(), self.main()), "On" if app.screen_reader else "Off")
        if self.keys:                       # with the mouse, these are the buttons on the bar
            y = self._row(c, y, "listen", "Microphone", lambda: (app.toggle_mic(), self.main()), "On" if app.ear and app.ear.on else "Off")
            y = self._row(c, y, "speak", "Speak the answers", lambda: (app.toggle_speaker(), self.main()), "On" if app.speaker else "Off")
        y = self._row(c, y, "chat", "Hide the chat" if app.opened else "Show the chat", after(app.toggle_chat))
        y = self._row(c, y, "new", "New chat", after(app.new_chat))
        y = self._row(c, y, "home", "Move back to the top centre", after(app.move_home))
        self._end(0, y, 660)                # the whole main page fits without scrolling on a normal screen

    def _hearing(self, top: int) -> int:
        """The second plate: who writes down speech."""
        c, px, spec = self.body, self.px, self.app.hearing()
        provider = spec.partition(":")[0]
        note = self.ears_note or ("Words appear while you speak." if models.listens_live(spec) else f"Free, and your voice stays on this {PC}." if spec == PC_EARS else "Only this service hears you.")
        words = c.create_text(px(14), 0, anchor="nw", width=self.wide - px(28), text=note, font=self.fonts["small"], fill=BAD if self.ears_bad else FAINT)
        tall = c.bbox(words)[3] - c.bbox(words)[1]
        high = px(4) + 2 * px(34) + tall + px(10)
        self._plate(c, 0, top, self.wide, high, px(11), PLATE)
        y = self._row(c, top + px(4), "ears-provider", "Transcription", lambda: self.providers(True), TITLES.get(provider, "Choose"), mark=NEXT, on=PLATE)
        y = self._row(c, y, "ears-model", "Model", lambda: self.models(provider, True) if provider in SPEECH and self._has_key(provider) else self.providers(True),
                      (EARS.get("title") if EARS.get("model") == spec else "") or models.speech_title(spec) or "None yet", mark=NEXT, on=PLATE)
        c.coords(words, px(14), y)
        c.tag_raise(words)
        return top + high

    def bridge(self) -> None:
        """The opt-in generalist bridge: off by default. While on, writing, research and code go to Hermes or Codex."""
        self._begin("bridge")
        self.ears = False
        app, c, px = self.app, self.body, self.px
        head = self._title("Generalist bridge")
        on, name = app.generalist_on, app.generalist_agent
        title = generalist.TITLES[name]
        found = generalist.available(name)
        intro = ("Hand writing, research, code and general questions to a bigger agent. Clicking, typing and anything "
                 "on the screen always stay with ZeroDive.")
        words = c.create_text(px(14), px(2), anchor="nw", width=self.wide - px(28), text=intro, font=self.fonts["small"], fill=FAINT)
        y = c.bbox(words)[3] + px(8)
        y = self._row(c, y, "bridge-on", "Delegate bigger tasks", lambda: (app.toggle_generalist(), self.bridge()), "On" if on else "Off")
        for agent in generalist.AGENTS:
            here = "Installed" if generalist.available(agent) else "Not found"
            y = self._row(c, y, f"agent-{agent}", generalist.TITLES[agent], lambda n=agent: self._choose_agent(n), here,
                          under=generalist.ABOUT[agent], mark=TICK if agent == name else "")
        if not on:
            note, bad = (f"Off. ZeroDive only controls this {PC}." + (f" {title} is ready if you turn it on." if found else "")), False
        elif found:
            note, bad = f"On. Writing, research and code go to {title}. Desktop actions stay with ZeroDive.", False
        else:
            note, bad = f"{title} was not found on this {PC}. Pick the other agent or turn this off.", True
        item = c.create_text(px(14), y + px(6), anchor="nw", width=self.wide - px(28), text=note, font=self.fonts["small"], fill=BAD if bad else FAINT)
        self._end(head, c.bbox(item)[3] + px(8), 420)

    def _choose_agent(self, name: str) -> None:
        self.app.set_generalist_agent(name)
        self.bridge()

    # --- the first-action benchmark -----------------------------------------------------------
    @staticmethod
    def _seconds(ms: float | None) -> str:
        return "\u2014" if ms is None else f"{ms / 1000:.2f} s"

    def _bench_value(self) -> str:
        """What the main settings row says about the benchmark: progress, the last median, or nothing yet."""
        app, b = self.app, self.app.bench
        if app.bench_running and isinstance(b, dict):
            return f"Running\u2026 {b.get('done', 0)}/{b.get('total', 0)}"
        s = (b or {}).get("summary") if isinstance(b, dict) else None
        if s and s.get("median_ms") is not None:
            return f"{s['median_ms'] / 1000:.2f} s \u00b7 {len(b.get('rounds') or [])} rounds"
        if s and s.get("total"):
            return "No action"                     # the run finished but not one task produced an action
        return "Failed" if isinstance(b, dict) and b.get("error") else "Not run"

    def bench_page(self) -> None:
        """The fixed first-action benchmark: what it measured, round by round, and the button that runs it.
        A run in progress repaints this page after every task, keeping the reader's place in the list."""
        app, c, px = self.app, self.body, self.px
        running, busy = bool(app.bench_running), bool(app.busy)
        was = self.page == "bench" and self.shown
        follow = was and running and self.length > self.view and self.body.canvasy(0) + self.view >= self.length - px(2)
        keep = self.body.canvasy(0) if was else 0
        self._begin("bench")
        self.ears = False
        head = self._title("Benchmark")
        state = app.bench if isinstance(app.bench, dict) else {}
        model = app.agent.model if app.agent and app.agent.model else app.model
        rounds_n = int(state.get("rounds_requested") or benchmark.ROUNDS)
        cases_n = len(benchmark.CASES)
        rounds = [dict(r) for r in (state.get("rounds") or [])]
        s = benchmark.summarize({**state, "rounds": rounds}) if rounds else {}
        y, side = px(4), self.wide
        current_profile = getattr(app, "bench_profile", "model")
        shown_profile = state.get("profile") or "model"

        # What each case's prompt is built from: the built-in test screens, or this desktop's front window.
        label, tag = ("Screen: This desktop" if current_profile == "desktop" else "Screen: Built-in"), "bench-profile"
        pill_w, pill_h = self.fonts["small"].measure(label) + px(20), px(24)
        pill_x, pill_y = side - px(6) - pill_w, px(7)
        pill, pill_bright = self._on(pill_w, pill_h, pill_h // 2, PLATE, BG), self._on(pill_w, pill_h, pill_h // 2, OVER, BG)
        plate = self.head.create_image(pill_x, pill_y, anchor="nw", image=pill, tags=tag)
        self.head.create_text(pill_x + pill_w / 2, pill_y + pill_h / 2, text=label, fill=DIM, font=self.fonts["small"], tags=tag)
        self._press(self.head, tag, self._toggle_profile, (plate, pill, pill_bright),
                    f"Benchmark screen: {'this desktop' if current_profile == 'desktop' else 'built-in test screens'}. Activate to switch")

        # The summary plate: the median first action in large type, with the spread and the details around it.
        high = px(84)
        self._plate(c, 0, y, side, high, px(11), PLATE)
        c.create_text(px(14), y + px(16), anchor="w", text="Median first action", fill=FAINT, font=self.fonts["small"])
        if s.get("p90_ms") is not None:
            c.create_text(side - px(14), y + px(16), anchor="e", text=f"p90 {self._seconds(s['p90_ms'])}", fill=DIM, font=self.fonts["small"])
        c.create_text(px(14), y + px(42), anchor="w", text=self._seconds(s.get("median_ms")), fill=INK, font=self.fonts["big"])
        bits = []
        if shown_profile == "desktop" and s.get("scene_median_ms") is not None:
            bits.append(f"screen {self._seconds(s['scene_median_ms'])}")
        if s.get("ttft_median_ms") is not None:
            bits.append(f"TTFT {self._seconds(s['ttft_median_ms'])}")
        if s.get("cached_pct") is not None:
            bits.append(f"cached {s['cached_pct']:.0f}%")
        if s.get("total"):
            bits.append(f"{s.get('valid', 0)}/{s.get('total', 0)} actions")
        sub = " \u00b7 ".join(bits) if bits else "No run yet. Press Run to measure this model."
        if state.get("error") and not running and not s.get("median_ms") and s.get("total") is None:
            sub = str(state["error"])[:90] or sub
        c.create_text(px(14), y + px(67), anchor="w", text=self._short(sub, side - px(28), "small"), fill=FAINT, font=self.fonts["small"])
        y += high + px(8)

        # The one button: blue when it can run now, grey while it is running or a task is in the way.
        high, tag = px(38), "bench-run"
        if running:
            label, colour, text_colour, disabled = "Running\u2026", PLATE, DIM, True      # a run in progress: not clickable
        elif busy:
            label, colour, text_colour, disabled = "Finish the current task first", PLATE, DIM, True
        else:
            label, colour, text_colour, disabled = ("Run again" if state.get("rounds") else f"Run {rounds_n} rounds"), BLUE, DARK, False
        usual = self._on(side - px(8), high, px(10), colour, BG)
        bright = self._on(side - px(8), high, px(10), "#b6dbfc", BG)
        plate = c.create_image(px(4), y, anchor="nw", image=usual, tags=tag)
        c.create_text(side / 2, y + high / 2, text=label, fill=text_colour, font=self.fonts["bold"], tags=tag)
        if not disabled:
            self._press(c, tag, self._run_bench, (plate, usual, bright),
                        f"Run the benchmark: {cases_n} tasks, {rounds_n} rounds, no clicks or typing")
        y += high + px(10)

        # One line about the run: progress, the last run (its time on the right), or what pressing the button will do.
        bad, stamp = False, ""
        if running:
            done, total = int(state.get("done") or 0), int(state.get("total") or (1 + rounds_n * cases_n))
            if done < 2:
                msg = "Warming up the connection and the prompt cache\u2026"
            else:
                msg = f"Round {min(rounds_n, (done - 2) // cases_n + 1)} of {rounds_n} \u00b7 {done} of {total} requests done"
        elif state.get("summary") and state.get("summary", {}).get("total"):
            used = str(state.get("title") or state.get("model") or "Unknown model")
            when = str(state.get("when") or "")
            if state["summary"].get("median_ms") is not None:
                msg = f"Last run: {used}" + (f" \u00b7 stopped: {str(state['error'])[:60]}" if state.get("error") else "")
                bad = bool(state.get("error"))
            else:                                # it finished, but no task produced an action
                why = ((state["summary"].get("errors") or [""])[0]) or str(state.get("error") or "")
                msg = f"Last run: {used} \u00b7 no action taken" + (f" \u00b7 {why[:70]}" if why else "")
                bad = True
            if when:
                stamp = when[11:16] if when[:10] == time.strftime("%Y-%m-%d") else when[5:16]      # today: just the time
        elif state.get("error"):
            msg, bad = "Run ended early: " + str(state["error"]), True
        elif current_profile == "desktop":
            msg = f"Runs with {model.title if model else 'no model'} on this desktop's front window. Nothing is opened, clicked or typed."
        else:
            msg = f"Runs with {model.title if model else 'no model'}. Nothing is opened, clicked or typed."
        item = c.create_text(px(14), y, anchor="nw", width=side - px(28) - (px(42) if stamp else 0), text=msg, font=self.fonts["small"], fill=BAD if bad else FAINT)
        if stamp:
            c.create_text(side - px(14), y, anchor="ne", text=stamp, fill=FAINT, font=self.fonts["small"])
        y = c.bbox(item)[3] + px(6)
        if not running and state.get("summary") and (shown_profile != current_profile or model is not None and state.get("model") != model.spec):
            now_on = f"{model.title if model else 'this model'} on {'this desktop' if current_profile == 'desktop' else 'the built-in screens'}"
            item = c.create_text(px(14), y, anchor="nw", width=side - px(28), fill=DIM, font=self.fonts["small"],
                                 text=f"Now using {now_on}. Run again to compare.")
            y = c.bbox(item)[3] + px(6)
        y += px(4)

        # The rounds: each one a plate of its four tasks, with its median beside its name.
        for r in state.get("rounds") or []:
            cases = [x for x in (r.get("cases") or []) if isinstance(x, dict)]
            if not cases:
                continue
            c.create_text(px(14), y + px(11), anchor="w", text=f"Round {r.get('round')}", fill=INK, font=self.fonts["bold"])
            med = r.get("median_ms")
            if med is None:
                shown = f"{len(cases)} of {cases_n} done\u2026" if r.get("live") else "no action"
            else:
                shown = f"median {self._seconds(med)}"
            c.create_text(side - px(14), y + px(11), anchor="e", text=shown, fill=FAINT if med is None else DIM, font=self.fonts["small"])
            y += px(24)
            row = px(22)
            self._plate(c, px(4), y, side - px(8), px(4) + row * len(cases), px(8), PLATE)
            for res in cases:
                self._bench_row(c, y + px(2), row, res)
                y += row
            y += px(14)

        # The footer: what the protocol is and how long its uncounted warm-up took.
        warm = state.get("warmup") if isinstance(state.get("warmup"), dict) else None
        tail = f"{cases_n} tasks \u00d7 {rounds_n} rounds + 1 warm-up"
        if warm is not None:
            tail += f" ({self._seconds(warm.get('first_ms'))}, not counted)" if warm.get("valid") else " (failed, not counted)"
        item = c.create_text(px(14), y + px(2), anchor="nw", width=side - px(28), fill=FAINT, font=self.fonts["small"],
                             text=tail + ". Quick first turn, no clicks or typing.")
        self.about = ("Benchmark. " + (f"Median first action {self._seconds(s.get('median_ms'))}." if s.get("median_ms") is not None
                                       else "Running." if running else "Not run yet.")
                      + f" {rounds_n} rounds of {cases_n} tasks." + (" Run button available." if not disabled else ""))
        self._end(head, c.bbox(item)[3] + px(8), 660)
        if self.length > self.view:
            if follow and running:
                self.body.yview_moveto(1.0)
            elif keep:
                self.body.yview_moveto(min(keep, self.length - self.view) / self.length)
            self._thumb()

    def _bench_row(self, c: tk.Canvas, y: int, row: int, res: dict) -> None:
        """One task of a round: its name, the acting line it produced and how long until that line was complete."""
        px, small = self.px, self.fonts["small"]
        left, right, mid = px(14), self.wide - px(14), y + row / 2
        ok = bool(res.get("valid")) and res.get("first_ms") is not None
        label = str(res.get("label") or res.get("id") or "")
        when = self._seconds(res.get("first_ms")) if ok else "no action"
        c.create_text(left, mid, anchor="w", text=self._short(label, px(120), "small"), fill=DIM, font=small)
        c.create_text(right, mid, anchor="e", text=when, fill=INK if ok else BAD, font=small)
        start = left + small.measure(self._short(label, px(120), "small")) + px(10)
        room = right - small.measure(when) - px(10) - start
        said = res.get("action") if ok else (res.get("error") or "")
        if room > px(36) and said:
            c.create_text(start, mid, anchor="w", text=self._short(str(said), room, "small"), fill=FAINT if ok else BAD, font=small)

    def _run_bench(self) -> None:
        if self.app.bench_running or self.app.busy:
            return
        self.app.start_benchmark(benchmark.ROUNDS, getattr(self.app, "bench_profile", "model"))
        if self.page == "bench":
            self.bench_page()

    def _toggle_profile(self) -> None:
        """Switch between the built-in test screens and this desktop's real front window for the next run."""
        if self.app.bench_running:
            return
        self.app.bench_profile = "desktop" if getattr(self.app, "bench_profile", "model") == "model" else "model"
        if self.page == "bench":
            self.bench_page()
            self.app._announce("Benchmark screen: " + ("this desktop" if self.app.bench_profile == "desktop" else "built-in test screens"))

    # --- the summon shortcut ----------------------------------------------------------------
    def hotkey_page(self) -> None:
        """The shortcut that opens ZeroDive from anywhere. The shortcut box itself is clicked to change it;
        a small circular arrow beside it appears once the shortcut is not the default any more."""
        self._begin("hotkey")
        self.ears = False
        app, c, px = self.app, self.body, self.px
        head = self._title("Shortcuts")
        spec = app.hotkey_spec
        changed = shortcuts.normalize(spec) != shortcuts.DEFAULT_SUMMON
        x, y, h, full = px(4), px(4), px(56), self.wide - px(8)
        side = (px(42) + px(8)) if changed else 0
        if self.listening:
            self._keys_plate(x, y, full, "Press the keys\u2026", BLUE)
            hint = self.hotkey_note or ("Hold Ctrl, Alt or Win with a key (Shift is optional), or press F1\u2013F24 on its own. Escape cancels.")
            item = c.create_text(px(14), y + h + px(10), anchor="nw", width=self.wide - px(28), text=hint,
                                 font=self.fonts["small"], fill=BAD if self.hotkey_note else FAINT)
            self.about = "Press the shortcut you want for opening ZeroDive. Escape cancels."
            self._end(head, c.bbox(item)[3] + px(8), 420)
            app._announce(self.about)
            return
        note, bad = self.hotkey_note, self.hotkey_bad
        if self.hotkey_busy:
            note, bad = f"Trying {shortcuts.display(self.hotkey_trying)}\u2026", False
        elif not note and not app.hotkey_ok and app.hotkey_problem:
            note, bad = f"{shortcuts.display(spec)} is not available: {app.hotkey_problem}", True
        elif not note:
            note, bad = "Press it anywhere to bring ZeroDive up, start listening and put the keyboard in the bar. Click the box to change it.", False
        self._keys_plate(x, y, full - side, shortcuts.display(spec), INK,
                         action=None if self.hotkey_busy else self._listen,
                         words=f"Shortcut, {shortcuts.display(spec)}. Activate to change the shortcut")
        if changed:
            self._reset_button(x + full - side + px(8), y + (h - px(42)) // 2, px(42))
        words = c.create_text(px(14), y + h + px(10), anchor="nw", width=self.wide - px(28), text=note,
                              font=self.fonts["small"], fill=BAD if bad else FAINT)
        # Second press of the shortcut while ZeroDive is already in front: Stop listening (On) or Minimize (Off).
        stop_again = getattr(app, "shortcut_again", shortcuts.DEFAULT_AGAIN) == "stop"
        y2 = self._row(c, c.bbox(words)[3] + px(10), "again", "Stop listening on second press", self._toggle_again,
                       "On" if stop_again else "Off")
        consequence = ("Press again to stop listening." if stop_again
                       else "Press again to minimize to the compact pill. The mic stays on if you are listening.")
        line = c.create_text(px(14), y2 + px(5), anchor="nw", width=self.wide - px(28), text=consequence,
                             font=self.fonts["small"], fill=DIM)
        self.about = (f"Current shortcut: {shortcuts.display(spec)}." + (" Activate it to change it; the reset arrow puts the default back." if changed else " Activate it to change it.")
                      + f" Second press: {shortcuts.AGAIN['stop' if stop_again else 'minimize']}.")
        self._end(head, c.bbox(line)[3] + px(8), 420)

    def _toggle_again(self) -> None:
        """The Shortcuts page toggle: second press stops listening (On) or minimizes to the compact pill (Off)."""
        self.app.toggle_shortcut_again()
        if self.page == "hotkey":
            self.hotkey_page()

    def _keys_plate(self, x: int, y: int, w: int, text: str, colour: str, action=None, words: str = "") -> None:
        """The shortcut written large in a wide box. With `action` the whole box is a button (hand cursor, hover, click)."""
        c, px = self.body, self.px
        h, tag = px(56), "hotkey-box"
        usual, bright = self._on(w, h, px(12), PLATE, BG), self._on(w, h, px(12), OVER, BG)
        plate = c.create_image(x, y, anchor="nw", image=usual, tags=tag)
        c.create_text(x + w / 2, y + h / 2, text=self._short(text, w - px(36), "big"), fill=colour, font=self.fonts["big"], tags=tag)
        if action is not None:
            self._press(c, tag, action, (plate, usual, bright), words)

    def _reset_button(self, x: int, y: int, d: int) -> None:
        """A small round button with a circular arrow: puts the default shortcut back."""
        c, px = self.body, self.px
        tag = "hotkey-reset"
        usual, bright = self._on(d, d, d // 2, PLATE, BG), self._on(d, d, d // 2, OVER, BG)
        plate = c.create_image(x, y, anchor="nw", image=usual, tags=tag)
        on_canvas(c, x + d / 2, y + d / 2, REFRESH, px(15), DIM, tags=tag)
        self._press(c, tag, self._reset_hotkey, (plate, usual, bright), "Reset shortcut to default")

    def _space(self, event) -> str | None:
        if self.listening:
            return self._capture(event)
        if event.widget is not self.field:
            return self._enter(event)
        return None

    def _key_pressed(self, event) -> str | None:
        if self.listening:
            return self._capture(event)
        return None

    def _listen(self) -> None:
        """Wait for the user to press the new shortcut."""
        if self.hotkey_busy:
            return
        self.listening = True
        self.hotkey_note, self.hotkey_bad = "", False
        self.app.pause_hotkeys()                    # pressed keys belong to the capture, not to other shortcuts
        self.app.card.focus_force()
        desktop.take_keyboard(self.app.parts[1])    # make sure Windows sends the keys to the card
        self.hotkey_page()

    def _stop_listening(self, announce: bool = True) -> None:
        if not self.listening:
            return
        self.listening = False
        self.app.resume_hotkeys()
        self.hotkey_page()
        if announce:
            self.app._announce("Cancelled.")

    def _capture(self, event) -> str:
        """A key was pressed while waiting for the new shortcut."""
        if event is None:
            return "break"
        keysym = str(getattr(event, "keysym", "") or "")
        if keysym in shortcuts.MODIFIER_KEYSYMS or keysym in ("??", ""):
            return "break"                         # a modifier on its own: wait for the rest of the combination
        spec, problem = shortcuts.from_pressed(shortcuts.modifiers_held(event), keysym)
        if not spec:
            self.hotkey_note, self.hotkey_bad = problem, True
            self.hotkey_page()
            self.app._announce(problem)
            return "break"
        self.listening = False
        self._try_hotkey(spec)
        return "break"

    def _reset_hotkey(self) -> None:
        if not self.hotkey_busy:
            self._try_hotkey(shortcuts.DEFAULT_SUMMON)

    def _try_hotkey(self, spec: str) -> None:
        """Ask the app to register this shortcut; it keeps the old one when the system refuses."""
        self.hotkey_busy, self.hotkey_trying = True, spec
        self.hotkey_note, self.hotkey_bad = "", False
        self.hotkey_page()
        self.app._announce(f"Trying {shortcuts.display(spec)}.")
        self.app.set_hotkey(spec, self._hotkey_tried)

    def _hotkey_tried(self, ok: bool, message: str) -> None:
        self.hotkey_busy = False
        self.hotkey_note, self.hotkey_bad = message, not ok
        if self.page == "hotkey":
            self.hotkey_page()
            self.app._announce(message)
        elif not ok:
            self.app._add("bad", message)

    @staticmethod
    def _minutes(n: int) -> str:
        return f"{n} min" if n else "Never"

    def mic(self) -> None:
        """After how many quiet minutes the microphone turns itself off."""
        self._begin("mic")
        self.ears = False
        head, c, px, y = self._title("Turn the mic off when quiet"), self.body, self.px, 0
        for n in self.app.MIC_MINUTES:
            y = self._row(c, y, f"mic-{n}", f"After {n} minutes" if n else "Never", lambda n=n: (self.app.set_mic_minutes(n), self.main()),
                          mark=TICK if n == self.app.mic_minutes else "")
        item = c.create_text(px(14), y + px(6), anchor="nw", width=self.wide - px(28), font=self.fonts["small"], fill=FAINT,
                             text="With Never it listens until you turn it off, and everything it hears is written down by the transcription you chose.")
        self._end(head, c.bbox(item)[3] + px(8), 420)

    def voices(self) -> None:
        """Who speaks the answers. A click chooses one and lets it speak."""
        self._begin("voices")
        self.ears = False
        head, c, px, y = self._title("Voice"), self.body, self.px, 0
        for name, (title, kind) in {**natural.VOICES, natural.BUILT_IN: ("Built-in", "macOS" if MAC else "Windows")}.items():
            y = self._row(c, y, f"v-{name}", title, lambda n=name: self._try_voice(n), kind, mark=TICK if name == self.app.voice else "")
        item = c.create_text(px(14), y + px(6), anchor="nw", width=self.wide - px(28), font=self.fonts["small"], fill=BAD if self.voice_bad else FAINT,
                             text=self.voice_note or f"Free. The words are spoken on this {PC} and go nowhere.")
        self._end(head, c.bbox(item)[3] + px(8), 420)

    def _try_voice(self, name: str) -> None:
        if self.trying:
            return
        self.trying = name

        def say(words: str, bad: bool = False):
            self.voice_note, self.voice_bad = words, bad
            if self.page == "voices":
                self.voices()

        def done(words: str, bad: bool):
            self.trying = ""
            say(words, bad)
            if self.page == "voices":
                self.app._announce(words)
            if bad and self.page != "voices":
                self.app._add("bad", words)
            self.voice_note, self.voice_bad = "", False
        say("One moment\u2026")
        self.app.try_voice(name, say, done)

    def _has_key(self, name: str) -> bool:
        return name not in LOCAL and (name in KEYLESS or bool(CONFIG.get(provider_of(name).key)))

    def _spec(self) -> str:
        """What is in use now, as provider:model."""
        return self.app.hearing() if self.ears else self.app.model.spec if self.app.model else ""

    def providers(self, ears: bool = False) -> None:
        self._begin("providers")
        self.ears = ears
        head, y = self._title("Transcription provider" if ears else "Provider"), 0
        current, ready = self._spec().partition(":")[0], self._has_key
        for name in sorted(SPEECH if ears else PROVIDERS, key=lambda n: (n != current, not ready(n), n in LOCAL, n == "custom")):
            state = ("No key needed" if name == "pc" else f"On this {PC}" if name in LOCAL else
                     "Subscription" if name == "codex" else "Local bridge" if name in ("opencodego", "codexbridge") else
                     "Key saved" if ready(name) else "Add an address" if name == "custom" else "Add a key")
            if name == "custom" and CONFIG.get("ZERODIVE_BASE_URL"):
                state = "Address saved"
            has = name in LOCAL or name in KEYLESS or state.endswith("saved")
            y = self._row(self.body, y, f"p-{name}", TITLES[name], lambda n=name, h=has: self._pick_provider(n, h), state,
                          mark=TICK if name == current else NEXT)
        self._end(head, y)

    def _pick_provider(self, name: str, has: bool) -> None:
        """A provider row: the Codex bridge opens its bridge check; the others the models, or the key page."""
        if not self.ears and name == "codexbridge":
            return self.codex_bridge_page()
        if name == "pc":
            return self._try_ears(PC_EARS, models.speech_title(PC_EARS))
        return self.models(name) if has else self.key(name)

    # --- Codex subscription through a local bridge ----------------------------------------------
    def codex_bridge_page(self) -> None:
        """Codex subscription as ZeroDive's brain through a local bridge (127.0.0.1:8792). One Quick bridge
        button checks the Codex CLI login, starts the bridge and lists the models, so a first install is one click."""
        self._begin("codexbridge")
        self.ears = False
        app, c, px = self.app, self.body, self.px
        head = self._title(models.TITLES["codexbridge"])
        busy = self.bridge_busy
        report = dict(self.bridge_report) if isinstance(self.bridge_report, dict) else None
        if not busy and report is None:
            try:
                found = codex_bridge.health(timeout=0.3)
            except Exception:  # noqa: BLE001 - a health check must never break the page
                found = None
            if found:
                report = {"ok": True, "code": "ready", "message": "Codex bridge is already running.",
                          "models": list(found.get("models") or []), "base_url": codex_bridge.base_url()}
        title, note, bad = "Not connected yet", "Press Quick bridge to check Codex and start the bridge.", False
        ready = False
        if busy:
            title, note = "Checking Codex\u2026", self.bridge_note or "Looking for Codex and starting the bridge\u2026"
        elif report is not None:
            ready, bad = bool(report.get("ok")), not report.get("ok")
            note = self.bridge_note or str(report.get("message") or "")
            title = "Ready" if ready else {"no-codex": "Codex CLI not found", "not-logged-in": "Codex is not signed in",
                                           "bridge-down": "Bridge did not start"}.get(str(report.get("code")), "Bridge not ready")
        shown_models = len(report.get("models") or []) if report is not None else 0

        y = px(4)
        words = c.create_text(px(14), y, anchor="nw", width=self.wide - px(28), font=self.fonts["small"], fill=FAINT,
                              text="Use your signed-in Codex subscription (the ChatGPT login of the Codex CLI) as ZeroDive's brain. "
                                   "A small bridge on this PC talks to Codex; no API key is needed. The Generalist bridge stays separate.")
        y = c.bbox(words)[3] + px(8)
        high = px(66)
        self._plate(c, 0, y, self.wide, high, px(11), PLATE)
        c.create_text(px(14), y + px(15), anchor="w", text="Codex bridge", fill=FAINT, font=self.fonts["small"])
        c.create_text(px(14), y + px(35), anchor="w", text=title, fill=BAD if bad else BLUE if ready else INK, font=self.fonts["bold"])
        where = codex_bridge.base_url() + (f" \u00b7 {shown_models} model{'' if shown_models == 1 else 's'}" if ready and shown_models else "")
        c.create_text(px(14), y + px(53), anchor="w", text=self._short(where, self.wide - px(28), "small"), fill=FAINT, font=self.fonts["small"])
        y += high + px(10)

        tag, high = "codex-go", px(38)
        if busy:
            label, colour, text_colour, disabled = "Checking\u2026", PLATE, DIM, True
        elif ready:
            label, colour, text_colour, disabled = "Choose a Codex model", BLUE, DARK, False
        else:
            label, colour, text_colour, disabled = "Quick bridge", BLUE, DARK, False
        usual, bright = self._on(self.wide - px(8), high, px(10), colour, BG), self._on(self.wide - px(8), high, px(10), "#b6dbfc", BG)
        plate = c.create_image(px(4), y, anchor="nw", image=usual, tags=tag)
        c.create_text(self.wide / 2, y + high / 2, text=label, fill=text_colour, font=self.fonts["bold"], tags=tag)
        if not disabled:
            self._press(c, tag, (lambda: self.models("codexbridge")) if ready else self._bridge_check, (plate, usual, bright),
                        "Choose a Codex model" if ready else "Quick bridge: check Codex and start the local bridge")
        y += high + px(10)
        if note:
            item = c.create_text(px(14), y, anchor="nw", width=self.wide - px(28), text=note, font=self.fonts["small"], fill=BAD if bad else FAINT)
            y = c.bbox(item)[3] + px(8)
        if ready and not busy:
            y = self._row(c, y, "codex-check", "Check the bridge again", self._bridge_check)
        codex = codex_bridge.codex_path()
        need = ("Codex CLI: found" if codex else "Codex CLI: not found (install: npm install -g @openai/codex)") + " \u00b7 sign in with: codex login"
        item = c.create_text(px(14), y + px(2), anchor="nw", width=self.wide - px(28), text=need, font=self.fonts["small"], fill=FAINT)
        self.about = f"Codex subscription bridge. {title}." + (f" {note}" if note else "") + " Quick bridge checks Codex and starts the bridge."
        self._end(head, c.bbox(item)[3] + px(8), 420)

    def _bridge_check(self) -> None:
        """Quick bridge: check Codex and its login, start the local bridge (if it is not already running) and load the models."""
        if self.bridge_busy:
            return
        self.bridge_busy, self.bridge_report = True, None
        self.bridge_note, self.bridge_bad = "Checking Codex and starting the bridge\u2026", False
        if self.page == "codexbridge":
            self.codex_bridge_page()
        self.app._announce("Checking the Codex bridge.")

        def work():
            try:
                report = codex_bridge.quick_bridge()
            except Exception as e:  # noqa: BLE001 - show what went wrong instead of staying busy
                report = {"ok": False, "code": "error", "message": f"{type(e).__name__}: {str(e)[:160]}",
                          "base_url": codex_bridge.base_url(), "models": []}

            def show():
                self.bridge_busy, self.bridge_report = False, report
                self.bridge_note, self.bridge_bad = str(report.get("message") or ""), not report.get("ok")
                if report.get("ok"):
                    count = len(report.get("models") or [])
                    self.bridge_note = f"{self.bridge_note} {count} model{'' if count == 1 else 's'} ready."
                if self.page == "codexbridge":
                    self.codex_bridge_page()
                    self.app._announce(self.bridge_note)
            self.app.ui.put(show)
        threading.Thread(target=work, daemon=True).start()

    def key(self, provider: str, problem: str = "") -> None:
        """The user pastes a key here. It is hidden, kept in .env on this PC, and sent to that provider only."""
        self.provider = provider
        custom = provider == "custom"
        self.wants = "ZERODIVE_BASE_URL" if custom else provider_of(provider).key
        self._begin("key")
        y = self._title(TITLES[provider])
        self.field.configure(show="" if custom else "\u2022")
        self.about = words = problem or ("The address of any service that speaks the OpenAI format. If it needs a key, put ZERODIVE_API_KEY in the .env file."
                                         if custom else f"Make one on your {TITLES[provider]} account page. It is saved in ZeroDive\u2019s .env file on this {PC} and sent only to {TITLES[provider]}.")
        self.heading += ". Type the address, then press Enter" if custom else ". Paste your API key, then press Enter"
        y = self._input(y, "https://\u2026/v1" if custom else "Paste your API key")
        item = self.body.create_text(self.px(14), self.px(8), anchor="nw", width=self.wide - self.px(28), text=words, font=self.fonts["small"], fill=BAD if problem else FAINT)
        y2 = self.body.bbox(item)[3] + self.px(10)
        w, h = self.wide - self.px(8), self.px(34)
        usual, bright = self._on(w, h, h // 2, BLUE, BG), self._on(w, h, h // 2, "#b4d9fb", BG)
        plate = self.body.create_image(self.px(4), y2, anchor="nw", image=usual, tags="save")
        self.body.create_text(self.wide / 2, y2 + h / 2, text="Save", fill=DARK, font=self.fonts["bold"], tags="save")
        self._press(self.body, "save", self._entered, (plate, usual, bright), "Save")
        self._end(y, y2 + h + self.px(4))

    def models(self, provider: str, ears: bool | None = None) -> None:
        self.provider = provider
        self.ears = self.ears if ears is None else ears
        self._begin("models")
        head = self._title(TITLES[provider], key=provider not in LOCAL and provider not in KEYLESS)
        self.head_high = self._input(head, "Search models") + self.px(6)
        if len(self.offers.get((self.ears, provider), [])) > 1:      # a single one may be a limit of the key, lifted meanwhile
            self._list()
            return
        self._say("Getting the list of models\u2026")
        self._load(provider, lambda _offers: (self._list(), self.app._announce(self.about)))

    def _say(self, words: str, bad: bool = False) -> None:
        self.body.delete("all")
        self.items = [i for i in self.items if i[0] is not self.body]
        self.about = words
        if not self.fresh:
            self.app._announce(words)
        item = self.body.create_text(self.px(14), self.px(8), anchor="nw", width=self.wide - self.px(28), text=words, font=self.fonts["small"], fill=BAD if bad else FAINT)
        self._end(self.head_high, self.body.bbox(item)[3] + self.px(8))

    def _load(self, provider: str, then) -> None:
        turn, ears = self.turn, self.ears

        def work():
            try:
                found, problem = (models.list_transcribers if ears else models.list_models)(provider), None
            except ModelError as e:
                found, problem = [], e

            def show():
                if found:
                    self.offers[ears, provider] = found
                if turn != self.turn or not self.shown:
                    return
                if not problem:
                    then(found)
                elif self.page == "models" and provider in ("codex", "codexbridge"):
                    self._say(str(problem), True)
                elif self.page == "models":
                    self.key(provider, f"{problem}.") if problem.status == 401 and provider not in KEYLESS else self._say(f"{problem}. You can still type a model\u2019s exact name above and press Enter.", True)
                elif self.page == "main":
                    self.note, self.bad = f"{problem}.", True
                    self.main()
                    self.note, self.bad = "", False
            self.app.ui.put(show)
        threading.Thread(target=work, daemon=True).start()

    def _list(self) -> None:
        words = self.field.get().lower().split()
        found = [o for o in self.offers.get((self.ears, self.provider), []) if all(x in f"{o.id} {o.title}".lower() for x in words)]
        c, y = self.body, 0
        c.delete("all")
        self.items = [i for i in self.items if i[0] is not c]
        self.about = f"{len(found) or 'No'} model{'' if len(found) == 1 else 's'}. Type to search, down arrow for the list"
        c.configure(cursor="")
        now = self._spec()
        found.sort(key=lambda o: f"{self.provider}:{o.id}" != now)
        for n, o in enumerate(found):
            under = o.price if self.ears else " \u00b7 ".join(x for x in (o.price and (o.price if o.price == "Free" else o.price + " per million tokens"), "" if o.vision else "no pictures") if x)
            y = self._row(c, y, f"m-{n}", o.title, lambda o=o: self.choose(o), under=under or (o.id if o.id != o.title else ""),
                          mark=TICK if f"{self.provider}:{o.id}" == now else "")
        if self.provider == "openrouter" and len(self.offers.get((self.ears, self.provider), [])) == 1:
            item = c.create_text(self.px(14), y + self.px(6), anchor="nw", width=self.wide - self.px(28), font=self.fonts["small"], fill=FAINT,
                                 text="Your OpenRouter key allows only this one. To see more, change what the key may use on openrouter.ai, or add another key at the top right.")
            y = c.bbox(item)[3] + self.px(8)
        exact = self.field.get().strip()
        if exact and not found:
            y = self._row(c, y, "typed", f"Use \u201c{exact}\u201d", lambda: self.choose(Offer(exact, exact.rpartition("/")[2])), under="Not in the list. It must be the exact name.")
        self._end(self.head_high, y, 420)

    # --- what the user does -------------------------------------------------------------------
    def _typed(self, event) -> None:
        self._hint()
        if self.field.get() == self.sought:        # an arrow key, Tab or Shift
            return
        self.sought = self.field.get()
        self.at.pop(self.page, None)
        if self.page == "models" and event.keysym not in ("Return", "Escape") and ((self.ears, self.provider) in self.offers or self.field.get().strip()):
            self._list()
            if self.counting:
                self.app.root.after_cancel(self.counting)
            self.counting = self.app.root.after(700, lambda: self.page == "models" and self.app._announce(self.about.partition(".")[0]))

    def _entered(self, _event=None) -> None:
        words = self.field.get().strip()
        if self.page == "models":
            known = self.offers.get((self.ears, self.provider), [])
            first = next((o for o in known if words.lower() in (o.id.lower(), o.title.lower())), None)
            if words and (first or not known):
                self.choose(first or Offer(words, words.rpartition("/")[2]))
        elif self.page == "key" and words:
            if self.wants == "ZERODIVE_BASE_URL" and not words.startswith(("http://", "https://")):
                return self.key(self.provider, f"The address has to start with https:// (or http:// on this {PC}).")
            try:
                models.save_env(self.wants, words)
            except (ValueError, OSError) as e:
                return self.key(self.provider, f"That could not be saved: {e}.")
            self.offers.pop((False, self.provider), None)
            self.offers.pop((True, self.provider), None)
            self.models(self.provider)

    def choose(self, offer: Offer) -> None:
        old = self.app.model
        spec = f"{self.provider}:{offer.id}"
        if self.ears:
            return self._try_ears(spec, offer.title)
        levels = offer.levels if offer.levels is not None else models.levels_of(self.provider, offer.id)
        self._try(spec, models.nearest(old.effort if old else "none", levels),
                  {"title": offer.title, "levels": levels, "vision": offer.vision, "most": offer.most})

    def effort(self, level: str) -> None:
        m = self.app.model
        if m and not self.trying and (level != models.nearest(m.effort or "none", m.levels or []) or m.refused):
            self._try(m.spec, level, {"title": m.title, "levels": m.levels, "vision": m.vision, "most": m.most})

    def _try(self, spec: str, effort: str, known: dict) -> None:
        if self.trying:
            return
        self.trying = spec
        self.note, self.bad = f"Trying {known['title']}\u2026", False
        self.main()
        self.app._announce(self.note)
        self.app.try_model(spec, effort, known, self._tried)

    def _try_ears(self, spec: str, title: str) -> None:
        if self.trying:
            return
        self.trying = spec
        self.ears_note, self.ears_bad = f"Trying {title}\u2026", False
        self.main()
        self.app._announce(self.ears_note)
        self.app.try_ears(spec, title, self._tried_ears)

    def _tried_ears(self, words: str, bad: bool) -> None:
        self.trying, self.ears_note, self.ears_bad = "", words, bad
        if self.page == "main":
            self.main()
            self.app._announce(words)
        elif bad:
            self.app._add("bad", words)
        self.ears_note, self.ears_bad = "", False

    def progress(self, words: str) -> None:
        self.note = words
        if self.page == "main":
            self.main()
            self.app._announce(words)

    def _tried(self, words: str, bad: bool) -> None:
        self.trying, self.note, self.bad = "", words, bad
        if self.page == "main":
            self.main()
            self.app._announce(words)
        elif bad:
            self.app._add("bad", words)
        self.note, self.bad = "", False
