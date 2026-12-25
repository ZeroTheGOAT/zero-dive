"""The card that a right-click on the bar opens: the model that thinks, the one that writes down speech, and the other settings."""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import font as tkfont

from . import models
from .models import CONFIG, EARS, PC_EARS, PROVIDERS, SPEECH, TITLES, ModelError, Offer, provider_of

BG, PLATE, OVER, INK, DIM, FAINT = "#585858", "#484848", "#6b6b6b", "#ffffff", "#d2d2d2", "#b0b0b0"
BLUE, DARK, BAD = "#92c7f9", "#13202c", "#ffb4b4"
ICONS = "Segoe Fluent Icons"
BACK, NEXT, TICK, KEY = "\ue76b", "\ue76c", "\ue73e", "\ue8d7"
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
        self.ears = False                   # the pages are about the transcription model
        self.provider = ""                  # the one whose models are listed
        self.offers: dict[tuple, list[Offer]] = {}     # by what they are for and the provider
        self.focused = False                # the card has had the keyboard, so losing it means a click elsewhere
        self.turn = 0                       # answers for a page that is gone are ignored
        self.art: dict = {}
        px = self.px = lambda n: round(n * app.unit)
        self.wide = app.card_wide - 2 * px(7)
        self.frame = tk.Frame(app.card, bg=BG)
        look = dict(bg=BG, highlightthickness=0, bd=0, width=self.wide)
        self.head, self.body = tk.Canvas(self.frame, height=1, **look), tk.Canvas(self.frame, height=1, yscrollincrement=1, **look)
        self.head.pack(side="top", fill="x")
        self.body.pack(side="top", fill="both", expand=True)
        self.field = tk.Entry(self.head, bg=PLATE, fg=INK, insertbackground=INK, relief="flat", bd=0, highlightthickness=0, font=("Segoe UI", -px(14)))
        self.field.bind("<KeyRelease>", self._typed)
        self.field.bind("<Return>", self._entered)
        app.card.bind("<Escape>", self._escaped)
        app.card.bind("<MouseWheel>", self._wheel)
        self.fonts = {name: tkfont.Font(root=app.root, family=family, size=-px(size)) for name, family, size in
                      (("text", "Segoe UI", 14), ("bold", "Segoe UI Semibold", 14), ("small", "Segoe UI", 12), ("icon", ICONS, 12))}

    # --- open and close -------------------------------------------------------------------
    def toggle(self) -> None:
        self.close() if self.shown else self.open()

    def open(self) -> None:
        self.shown, self.focused = True, False       # from now on a running task waits
        self.app._show_part()
        self.main()
        self.app._reachable()
        self.app._show_status()
        self.app.card.focus_force()
        model = self.app.model
        if model and model.levels is None and not self.trying:      # OpenRouter knows the efforts of each model
            self._load(model.provider, self._learned)

    def close(self) -> None:
        if not self.shown:
            return
        self.app._give_back()               # before the task goes on
        self.shown, self.page = False, ""
        self.turn += 1
        self.field.delete(0, "end")
        self.app._show_part()
        self.app._reachable()
        self.app._settings_closed()

    def _escaped(self, _event) -> None:
        if self.shown:
            if self.app.agent:
                self.app.agent.hands.ignore_esc()      # it must not stop the task as well
            self.back()

    def back(self) -> None:
        if self.page == "main":
            self.close()
        elif self.page == "providers":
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

    def _press(self, c: tk.Canvas, tag: str, action, normal=None) -> None:
        """Lights up under the mouse, and does something on a click. `normal` is what lights up: (item, its image, the bright one)."""
        def look(inside: bool):
            c.configure(cursor="hand2" if inside else "")
            if normal:
                c.itemconfigure(normal[0], image=normal[2 if inside else 1], state="normal")
        c.tag_bind(tag, "<Enter>", lambda _e: look(True))
        c.tag_bind(tag, "<Leave>", lambda _e: look(False))
        c.tag_bind(tag, "<ButtonRelease-1>", lambda _e: (c.configure(cursor=""), action()))

    def _row(self, c: tk.Canvas, y: int, tag: str, title: str, action, value: str = "", under: str = "", mark: str = "", on: str = BG) -> int:
        """A line to click: what it is on the left, its value or a sign on the right, and maybe a smaller line under it."""
        px, h = self.px, self.px(46 if under else 34)
        look = lambda colour: self._on(self.wide - px(8), h, px(9), colour, on)
        plate = c.create_image(px(4), y, anchor="nw", image=look(on), tags=tag)
        right = self.wide - px(14)
        if mark:
            c.create_text(right, y + h / 2, anchor="e", text=mark, fill=BLUE if mark == TICK else FAINT, font=self.fonts["icon"], tags=tag)
            right -= px(20)
        room = right - px(14)
        if value:
            shown = self._short(value, room - self.fonts["text"].measure(title) - px(14))
            c.create_text(right, y + h / 2, anchor="e", text=shown, fill=DIM, font=self.fonts["text"], tags=tag)
            room -= self.fonts["text"].measure(shown) + px(10)
        c.create_text(px(14), y + (px(15) if under else h / 2), anchor="w", text=self._short(title, room), fill=INK, font=self.fonts["text"], tags=tag)
        if under:
            c.create_text(px(14), y + px(32), anchor="w", text=self._short(under, room, "small"), fill=FAINT, font=self.fonts["small"], tags=tag)
        self._press(c, tag, action, (plate, look(on), look(OVER)))
        return y + h

    def _on(self, w, h, radius, colour, ground):
        """A rounded shape on that background, drawn once and kept."""
        look = (w, h, radius, colour, ground)
        if look not in self.art:
            self.art[look] = self.app._plate(*look)
        return self.art[look]

    def _begin(self, page: str) -> None:
        self.page = page
        self.turn += 1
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

    def _thumb(self) -> None:
        self.body.delete("thumb")
        if self.length > self.view:
            top, high = self.body.canvasy(0), max(self.px(24), self.view * self.view / self.length)
            y = top + (self.view - high) * top / (self.length - self.view)
            self.body.create_line(self.wide - self.px(2), y + self.px(3), self.wide - self.px(2), y + high - self.px(3), width=self.px(3), capstyle="round", fill="#8a8a8a", tags="thumb")

    def _wheel(self, event) -> None:
        if self.shown and self.length > self.view:
            self.body.yview_scroll(round(-event.delta / 120 * self.px(60)), "units")
            self._thumb()

    def _title(self, text: str, key: bool = False) -> int:
        """The top of a page: back, where we are, and maybe the key."""
        c, px = self.head, self.px
        look = [self._on(px(28), px(28), px(14), colour, BG) for colour in (BG, OVER)]
        plate = c.create_image(px(4), px(3), anchor="nw", image=look[0], tags="back")
        c.create_text(px(18), px(17), text=BACK, fill=INK, font=self.fonts["icon"], tags="back")
        self._press(c, "back", self.back, (plate, *look))
        c.create_text(px(40), px(17), anchor="w", text=self._short(text, self.wide - px(90), "bold"), fill=INK, font=self.fonts["bold"])
        if key:
            x = self.wide - px(32)
            plate = c.create_image(x, px(3), anchor="nw", image=look[0], tags="key")
            c.create_text(x + px(14), px(17), text=KEY, fill=DIM, font=(ICONS, -px(15)), tags="key")
            self._press(c, "key", lambda: self.key(self.provider), (plate, *look))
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
            note = "ZeroDive acts at once, and thinks this hard only when it is stuck."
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
                self._press(c, tag, lambda e=level: self.effort(e), (plate, usual, bright))
            y += px(34)
        c.coords(words, px(14), y)
        c.tag_raise(words)
        y = self._hearing(group + px(6)) + px(6)

        def after(action):
            return lambda: (self.close(), action())
        y = self._row(c, y, "subtitles", "Subtitles when I ask something", lambda: (app.toggle_subtitles(), self.main()), "On" if app.subtitles else "Off")
        y = self._row(c, y, "chat", "Hide the chat" if app.opened else "Show the chat", after(app.toggle_chat))
        y = self._row(c, y, "new", "New chat", after(app.new_chat))
        y = self._row(c, y, "home", "Move back to the top centre", after(app.move_home))
        y = self._row(c, y, "quit", "Close ZeroDive", app.quit)
        self._end(0, y, 540)

    def _hearing(self, top: int) -> int:
        """The second plate: who writes down speech."""
        c, px, spec = self.body, self.px, self.app.hearing()
        provider = spec.partition(":")[0]
        note = self.ears_note or ("Words appear while you speak." if models.listens_live(spec) else "Free, and your voice stays on this PC." if spec == PC_EARS else "Words appear when you finish speaking.")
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

    def _has_key(self, name: str) -> bool:
        return name not in LOCAL and bool(CONFIG.get(provider_of(name).key))

    def _spec(self) -> str:
        """What is in use now, as provider:model."""
        return self.app.hearing() if self.ears else self.app.model.spec if self.app.model else ""

    def providers(self, ears: bool = False) -> None:
        self._begin("providers")
        self.ears = ears
        head, y = self._title("Transcription provider" if ears else "Provider"), 0
        current, ready = self._spec().partition(":")[0], self._has_key
        for name in sorted(SPEECH if ears else PROVIDERS, key=lambda n: (n != current, not ready(n), n in LOCAL, n == "custom")):
            state = "No key needed" if name == "pc" else "On this PC" if name in LOCAL else "Key saved" if ready(name) else "Add an address" if name == "custom" else "Add a key"
            if name == "custom" and CONFIG.get("ZERODIVE_BASE_URL"):
                state = "Address saved"
            has = name in LOCAL or state.endswith("saved")
            y = self._row(self.body, y, f"p-{name}", TITLES[name], lambda n=name, h=has: self._try_ears(PC_EARS, models.speech_title(PC_EARS)) if n == "pc" else self.models(n) if h else self.key(n), state,
                          mark=TICK if name == current else NEXT)
        self._end(head, y)

    def key(self, provider: str, problem: str = "") -> None:
        """The user pastes a key here. It is hidden, kept in .env on this PC, and sent to that provider only."""
        self.provider = provider
        custom = provider == "custom"
        self.wants = "ZERODIVE_BASE_URL" if custom else provider_of(provider).key
        self._begin("key")
        y = self._title(TITLES[provider])
        self.field.configure(show="" if custom else "\u2022")
        y = self._input(y, "https://\u2026/v1" if custom else "Paste your API key")
        words = problem or ("The address of any service that speaks the OpenAI format. If it needs a key, put ZERODIVE_API_KEY in the .env file."
                            if custom else f"Make one on your {TITLES[provider]} account page. It is saved in ZeroDive\u2019s .env file on this PC and sent only to {TITLES[provider]}.")
        item = self.body.create_text(self.px(14), self.px(8), anchor="nw", width=self.wide - self.px(28), text=words, font=self.fonts["small"], fill=BAD if problem else FAINT)
        y2 = self.body.bbox(item)[3] + self.px(10)
        w, h = self.wide - self.px(8), self.px(34)
        usual, bright = self._on(w, h, h // 2, BLUE, BG), self._on(w, h, h // 2, "#b4d9fb", BG)
        plate = self.body.create_image(self.px(4), y2, anchor="nw", image=usual, tags="save")
        self.body.create_text(self.wide / 2, y2 + h / 2, text="Save", fill=DARK, font=self.fonts["bold"], tags="save")
        self._press(self.body, "save", self._entered, (plate, usual, bright))
        self._end(y, y2 + h + self.px(4))

    def models(self, provider: str, ears: bool | None = None) -> None:
        self.provider = provider
        self.ears = self.ears if ears is None else ears
        self._begin("models")
        head = self._title(TITLES[provider], key=provider not in LOCAL)
        self.head_high = self._input(head, "Search models") + self.px(6)
        if len(self.offers.get((self.ears, provider), [])) > 1:      # a single one may be a limit of the key, lifted meanwhile
            self._list()
            return
        self._say("Getting the list of models\u2026")
        self._load(provider, lambda _offers: self._list())

    def _say(self, words: str, bad: bool = False) -> None:
        self.body.delete("all")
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
                elif self.page == "models":
                    self.key(provider, f"{problem}.") if problem.status == 401 else self._say(f"{problem}. You can still type a model\u2019s exact name above and press Enter.", True)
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
        if self.page == "models" and event.keysym not in ("Return", "Escape") and ((self.ears, self.provider) in self.offers or self.field.get().strip()):
            self._list()

    def _entered(self, _event=None) -> None:
        words = self.field.get().strip()
        if self.page == "models":
            known = self.offers.get((self.ears, self.provider), [])
            first = next((o for o in known if words.lower() in (o.id.lower(), o.title.lower())), None)
            if words and (first or not known):
                self.choose(first or Offer(words, words.rpartition("/")[2]))
        elif self.page == "key" and words:
            if self.wants == "ZERODIVE_BASE_URL" and not words.startswith(("http://", "https://")):
                return self.key(self.provider, "The address has to start with https:// (or http:// on this PC).")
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
        self.app.try_model(spec, effort, known, self._tried)

    def _try_ears(self, spec: str, title: str) -> None:
        if self.trying:
            return
        self.trying = spec
        self.ears_note, self.ears_bad = f"Trying {title}\u2026", False
        self.main()
        self.app.try_ears(spec, title, self._tried_ears)

    def _tried_ears(self, words: str, bad: bool) -> None:
        self.trying, self.ears_note, self.ears_bad = "", words, bad
        if self.page == "main":
            self.main()
        elif bad:
            self.app._add("bad", words)
        self.ears_note, self.ears_bad = "", False

    def progress(self, words: str) -> None:
        self.note = words
        if self.page == "main":
            self.main()

    def _tried(self, words: str, bad: bool) -> None:
        self.trying, self.note, self.bad = "", words, bad
        if self.page == "main":
            self.main()
        elif bad:
            self.app._add("bad", words)
        self.note, self.bad = "", False
