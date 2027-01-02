"""Runs one action, then looks for proof that it worked. "I sent the click" is never reported as success."""
from __future__ import annotations

import os
import json
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, replace

import numpy as np

from .aim import TRAINERS
from .allow import EVERY_TIME, Allowed, kinds, foreign
from .files import Downloads, find, size
from .timer import Timer, spell
from . import ground, repeat
from .eyes import ACTIONABLE, Control, Eyes, Pane, Scene, changed_fraction, hides, labels, nearest_dot, row_of, tells_nothing, thumbnail
from .hands import Hands, InputBlocked, Interrupted
from .instructions import Instructions
from .local_plan import LocalPlan, Reaction
from .messages import wait_message
from .observation import Changes
from .overlay import Drawing, Overlay, edge_point
from .quick import Quick
from .reflex import Reflex
from .result import Locked, Miss, Result, Unseen
from .script import THING, Action, Target, number_in
from .selecting import Selecting, shown
from .system import LINUX, MAC, SYSTEM, desktop, keys
from .undo import BROWSERS, Field, Steps
from .verification import masked, matches_state, positive_phrase, same_entry, unmarked
from .watch import Surprise, Watch
from . import webosu


# What the Start menu calls the browser that Windows opens links with.
_BROWSER_NAMES = {"chrome.exe": "Google Chrome", "msedge.exe": "Microsoft Edge", "brave.exe": "Brave", "firefox.exe": "Firefox", "opera.exe": "Opera Browser", "vivaldi.exe": "Vivaldi"}
STEAM_PAGE = re.compile(r"^steam://(?:(?:open|nav)/[\w/-]+|store/\d+|openurl/https://store\.steampowered\.com/\S*)$", re.I)

# A corner button, and what it may be called.
_CORNER = {"minimize": ("minimize", "minimise"), "maximize": ("maximize", "maximise", "restore"), "close": ("close",)}


@dataclass
class View:
    """How the image the model saw maps onto the screen."""
    rect: desktop.Rect
    size: tuple[int, int]
    scale: str = "1000"  # "1000": 0-1000 across the image | "px": image pixels | "1": 0-1
    swap: bool = False   # True when the model writes y first
    image: np.ndarray | None = None      # the pixels it saw, to tell later whether a place still looks the same
    ring: tuple[int, int] | None = None  # annotation visible in the JPEG only

    @property
    def span(self) -> tuple[int, int]:
        return {"1000": (1000, 1000), "1": (1, 1), "px": self.size}[self.scale]

    def cursor(self, point: tuple[int, int]) -> str:
        """Report only a pointer inside this window, in the model's calibrated coordinates."""
        x, y = point
        l, t, r, b = self.rect
        if not (l <= x < r and t <= y < b):
            return ""
        width, height = self.span
        cx, cy = (x - l) * width / (r - l), (y - t) * height / (b - t)
        return f"{cy:.5g},{cx:.5g}" if self.swap else f"{cx:.5g},{cy:.5g}"

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        if self.swap:
            x, y = y, x
        span = self.span
        l, t, r, b = self.rect
        sx, sy = l + x / span[0] * (r - l), t + y / span[1] * (b - t)
        return int(min(max(sx, l), r - 1)), int(min(max(sy, t), b - 1))


def norm(s: str) -> str:
    return re.sub(r"(?<=\d),(?=\d{3})", "", re.sub(r"\s+", " ", unmarked(s).replace("&", "").replace("…", "").replace("...", "")).strip().casefold())  # 1,639 is 1639


def says(text: str, want: str) -> bool:
    """Is this in the text, from the beginning of a word or a number on? "Connected" is not in "Disconnected", nor 4.50 in 64.50. Both are as norm() gives them."""
    if not want or want not in text:
        return not want
    if want[0].isdigit():
        return bool(re.search(r"(?<!\d)(?<!\d[.,:])" + re.escape(want), text))
    if want[0].isalpha() and ord(want[0]) < 0x0E00:         # other scripts write their words without spaces
        return bool(re.search(r"(?<![^\W\d_])" + re.escape(want), text))
    return True


def _timeless(s: str) -> str:
    """The name of a button that counts down, such as "Next round 15s", without the time."""
    return re.sub(r"\b\d+\s?(?:s|secs?|seconds?)\b|(?:[-+\u2212]\s?)?\b\d{1,3}(?::\d{2}){1,2}(?:[.,]\d+)?(?:\s?[ap]\.?m\b\.?)?", "<time>", norm(s))


def _countless(s: str) -> str:
    """The name without its numbers: "39 seats left" and "38 seats left" are the same thing at two moments. B12 and INV-204 are names, not counts."""
    return re.sub(r"(?<![^\W_])(?<![^\W\d_]-)\d+(?:[.,:]\d+)*", "#", _timeless(s))


def _entry(s: str) -> str:
    """As _countless, but a long number is the name of an entry, as 4031877 in a list of invoices is, and no count."""
    if re.fullmatch(r"\s*#?\d{4,}\s*", s):
        return s.strip()
    return re.sub(r"(?<![^\W_])(?<![^\W\d_]-)(?!\d{5,}(?![\w.,:]))\d+(?:[.,:]\d+)*", "#", _timeless(s))


def _counts(before: str, now: str, seconds: float) -> bool:
    """Does it only count the time, as "39 Starting" or "2 min ago" does? A step no larger than the seconds that passed."""
    if _countless(before) != _countless(now):
        return False
    pairs = [(x, y) for x, y in zip(re.findall(r"\d+(?:[.,]\d+)*", _timeless(before)), re.findall(r"\d+(?:[.,]\d+)*", _timeless(now))) if x != y]
    return all(x.isdigit() and y.isdigit() and abs(int(x) - int(y)) <= seconds + 1 for x, y in pairs)


# "Close it, don't save": an order for the button of that name. "Don't save it in that folder" is not.
_NOT_SAVED = re.compile(r"(?:\b(?:don'?t|do not|never|no need to)\s+save|\bwithout\s+saving)(?:\s+(?:it|this|that|them|anything|any|the|my|changes?|files?|work|project))*"
                        r"\s*(?:$|[.,;!?\n]|\b(?:and|just|but|then|please|when|before|button)\b)|\bdiscard\b", re.I)


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\r", "\n")).strip()


RISKY = re.compile(
    r"\b(send|delete|remove|erase|discard|don.?t save|pay|buy|purchase|checkout|place order|order now|submit|publish|post|add to (?:cart|bag|basket)|subscribe|"
    r"tweet|transfer|uninstall|format|reset|sign out|log ?out|shut ?down|restart|empty (?:recycle )?bin|empty trash|move to trash|unsubscribe|"
    r"deactivate|confirm|install|accept|agree|share)\b", re.I)
COMMIT = re.compile(r"\b(?:send|submit|pay|buy|purchase|checkout|place order|order now|publish|post|transfer|"
                    r"book|reserve|register|sign up|confirm|notify|escalate|delete|cancel booking)\b", re.I)
# "Cancel" alone closes a dialog, "Cancel order 4" does not
_ENDS = re.compile(r"(?:yes,?\s+)?(?:cancel|void|refund|withdraw|decline|reject|terminate)\s+(?!changes|edit|and\s+(?:close|return))\w", re.I)
# Each click on these does more of the same
_ADDS = re.compile(r"(?:add|new|create|insert|plus|duplicate|copy|more|next|previous|increase|decrease|undo|redo)\b|[+\-]", re.I)
# This goes to a page where one pays, and pays nothing itself
_LEADS_TO = re.compile(r"(?:proceed|continue|go|return|back)\s+to\s+(?:the\s+|your\s+)?(?:secure\s+)?(?:checkout|cart|basket|payment)(?:\s+[—-]\s.*)?$", re.I)
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
# Numbers that tell one thing from another: 20417-3, #12, No. 12 and dates. Any other number can be a count or a price that moves
_IDENTITY = re.compile(r"(?<![\w-])\d{3,}-\d+\b|\b\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}\b|#\s?\d+\b|\bno\. ?\d+\b|"
                       rf"\b{_MONTH} \d{{1,2}}\b|\b\d{{1,2}}\.? {_MONTH}(?!\w)", re.I)
SEEKS = re.compile(r"\b(?:search|filter|find)\b", re.I)      # what is looked for is not what is submitted
PRESSED = ("button", "link", "menuitem", "custom")      # a file or a list entry can be called "Transfer" too
PROGRESS = re.compile(r"\b(?:processing|sending|submitting|saving|loading|please wait|pending|sent|submitted|received|recorded|"
                      r"success(?:ful(?:ly)?)?|thank(?:s| you)|confirmed|complete[d]?)\b", re.I)
# What a program says when it has not done what was asked. "Rejected" is left out: that is often the state of an entry.
REFUSES = re.compile(r"\bnot (?:be )?(?:saved|sent|recorded|added|created|found|allowed|permitted|possible|available|valid|completed)\b|\bcould(?: not|n['\u2019]t)\b|\bcan(?:not|['\u2019]t) be\b|"
                     r"\bunable to\b|\binvalid\b|\berror\b|\bfailed to\b|\b(?:is|are) required\b|\balready (?:been|exists?)\b|\bplease (?:enter|choose|select|try again)\b", re.I)
_INSTALLS = re.compile(r"(?:^|[\s;&|(])(?:apt|apt-get|aptitude|dnf|yum|zypper|snap|flatpak|brew|winget|choco|scoop|npm|pnpm|pip3?|pipx|uv|cargo|gem|go)\b[^;&|\n]*?\s(?:install|add|i)\s"
                       r"|(?:^|[\s;&|(])pacman\s+-S[yu]*\s")


def _may_run(command: str) -> str:
    """The question before a command, as a person would ask it. The card shows the command itself below."""
    return "Can I install this?" if _INSTALLS.search(command) else "Can I run this command?"


CONSOLES = {"windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "openconsole.exe",
            "terminal", "iterm", "iterm2", "warp", "ghostty", "kitty", "alacritty", "wezterm", "hyper",
            "ptyxis", "console", "konsole", "gnome terminal", "xfce terminal", "xterm", "uxterm", "tilix", "terminator", "foot", "guake", "black box"}


LOADS = re.compile(r"(?:(?:page |still )?loading|please wait|just a moment|正在加载|加载中|正在載入|載入中|読み込み中|로딩 ?중|불러오는 중|cargando|chargement(?: en cours)?|wird geladen|lädt|carregando|"
                   r"caricamento|загрузка)(?: (?:data|page))?[\s.…,，]*(?:please wait|请稍候|请稍等)?[\s.…]*", re.I)
ITSELF = re.compile(r"(?:the )?zero[\s-]?dr?ive(?: (?:app|bar|window|program))?", re.I)       # also as the speech service sometimes writes it
CHATS = re.compile(r"whatsapp|telegram|discord|slack|teams|signal|messenger|instagram|gmail|outlook|mail|messages|"
                   r"linkedin|\bx\b|twitter|reddit|snapchat", re.I)
REACTIVE = ("button", "link", "menuitem", "checkbox", "radio", "tab", "listitem", "treeitem", "combobox", "header")
TEXT_FIELDS = ("edit", "document", "combobox", "spinner")
NOT_TEXT = ("button", "link", "checkbox", "radio", "slider", "tab", "menuitem", "image", "header")


class Apps:
    """The installed apps, loaded in the background so the first "open" is instant."""

    def __init__(self):
        self._apps: dict[str, str] = {}
        self.shortcuts: list[str] = []   # on the desktop
        self._ready = threading.Event()
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            self._apps = desktop.installed_apps()
        except Exception:
            self._apps = {}
        try:
            for title, path in desktop.desktop_shortcuts().items():
                self.shortcuts.append(title)
                self._apps.setdefault(title, path)
        except OSError:
            pass
        finally:
            self._ready.set()

    def exact(self, name: str, wait: float = 0) -> str:
        """The title of the app with just this name, or "". "Chrome" is Google Chrome."""
        want = norm(name)
        if not want or not self._ready.wait(wait):
            return ""
        return next((title for full in (want, "google " + want, "microsoft " + want) for title in self._apps if norm(title) == full), "")

    COMMON = {"settings", "calendar", "mail", "photos", "camera", "clock", "maps", "store", "files", "weather", "notes", "terminal", "people",
              "phone", "word", "music", "videos", "news", "tips", "paint", "recorder"}

    def sure(self, name: str) -> str:
        """The same, when nothing that may still follow can make it another app: not "Chrome", with Chrome Remote Desktop installed,
        and not "settings", which may go on with "of Brave"."""
        want, title = norm(name), self.exact(name)
        return "" if want in self.COMMON or any(norm(x).startswith(want + " ") and x != title for x in self._apps) else title

    def find(self, name: str, wait: float = 15) -> tuple[str, str] | None:
        self._ready.wait(wait)
        if title := self.exact(name):            # not Chrome Remote Desktop
            return title, self._apps[title]
        want = norm(name)
        if not want:
            return None
        ranked = []
        for title, app_id in self._apps.items():
            have = norm(title)
            if have == want:
                rank = 0
            elif have.startswith(want + " "):
                rank = 1
            elif re.search(rf"\b{re.escape(want)}\b", have):
                rank = 2
            else:
                continue
            ranked.append((rank, len(have), title, app_id))
        if not ranked:
            short = re.sub(r" (?:code|app|application|desktop|browser)$", "", want)      # "Claude Code" lives in the app called Claude
            exact = next(((t, i) for t, i in self._apps.items() if norm(t) == short), None) if short != want else None
            return exact
        best = min(ranked)
        return best[2], best[3]


class Picture:
    """The window before an action: coarse all over, full detail around the spot being touched."""

    def __init__(self, screen, rect: desktop.Rect, spot: tuple[int, int] | None = None):
        self.screen, self.rect = screen, rect
        self.near = (spot[0] - 60, spot[1] - 40, spot[0] + 60, spot[1] + 40) if spot else None
        frame, self.actual = screen.crop(rect)
        self.full = frame.copy()
        self.wide, self.close = self._samples(self.full, self.actual)

    def detail(self, wait) -> tuple[int, int] | None:
        """Where something small changed for good, such as one word that is bold now. Not a blinking cursor, nor what moves by itself."""
        now = self.screen.crop(self.rect)[0].copy()
        wait(0.12)
        later = self.screen.crop(self.rect)[0]
        if not self.full.shape == now.shape == later.shape:
            return None
        ys, xs = np.nonzero(np.abs(self.full.astype("int16") - now).max(axis=2) > 24)
        if len(xs) and len(xs) < 200_000:
            my, mx = np.nonzero(np.abs(later.astype("int16") - now).max(axis=2) > 24)
            restless = set(zip((my // 24).tolist(), (mx // 24).tolist()))
            calm = np.array([k not in restless for k in zip((ys // 24).tolist(), (xs // 24).tolist())], bool)
            ys, xs = ys[calm], xs[calm]
        if len(xs) < 20 or xs.max() - xs.min() < 4:
            return None
        n = len(xs) // 2                     # a real spot in the middle of the change
        return int(xs[n]) + self.actual[0], int(ys[n]) + self.actual[1]

    def _samples(self, frame, actual):
        """The overview and click area should describe the same instant."""
        close = None
        if self.near:
            x, y, right, bottom = actual
            l, t, r, b = self.near
            if x <= l < r <= right and y <= t < b <= bottom:
                close = frame[t-y:b-y, l-x:r-x].astype(np.int16)
            else:
                close = self.screen.crop(self.near)[0].astype(np.int16)
        return thumbnail(frame), close

    def changed(self) -> bool:
        wide, close = self._samples(*self.screen.crop(self.rect))
        if close is not None and changed_fraction(self.close, close) * close.shape[0] * close.shape[1] >= 12:
            return True
        return changed_fraction(self.wide, wide) > 0.0004


@dataclass
class Mark:
    """Something drawn for the user. It follows its control or window, and hides while that is out of sight."""
    text: str
    hwnd: int
    control: Control | None
    rect: desktop.Rect | None              # where it is now; None while it is hidden
    home: tuple[int, int]                # the corner of the window when it was drawn, for drawings that are not on a control
    shape: str = "circle"
    colour: str = "orange"
    size: float = 1.0
    points: tuple = ()
    first: desktop.Rect | None = None      # where it was drawn
    id: int = 0
    aside: bool = False                    # written while a task went on


class Runner(Selecting, Reflex):
    instructions = Instructions()
    _plan: LocalPlan | Quick | None = None
    vet = staticmethod(lambda action, scene: "")      # the agent's own objection to a step inside a program
    deadline: float | None = None
    workflow = None
    previous_submissions = frozenset()
    STILL = 2.5      # a screen without any movement for this long is not loading any more
    REACT = 0.7      # how long an app gets to show a reaction
    FIND = 4.0       # how long to wait for a control to appear
    CALM = 0.15      # the picture stands still when nothing has moved for this long

    MARK_SECONDS = 120

    def __init__(self, eyes: Eyes, hands: Hands, confirm=None, log=None, overlay: Overlay | None = None):
        self.overlay = overlay
        if overlay:
            hands.on_move = overlay.trail
        self.locate = None               # asks the model where something is in the picture of the window
        self.task = ""                   # what the user asked, to catch mix-ups
        self.answering = False
        self.hurry = False               # a clock is running in a game, so long waits lose it
        self.closed = (0, "")            # the window that was just closed: handle, title
        self.refused: set[str] = set()   # what the user said no to during this task
        self._own_words: list[str] = []  # what was typed lately: in a field it is no sign that something has happened
        self._told_covered = ("", 0.0)   # the wait that was held back because a dialog is in front, and when
        self.allowed = Allowed()         # and what they said yes to for longer than once
        self.marks: list[Mark] = []
        self._marked_at = 0.0
        self._drawn = 0                  # how many drawings so far; each gets a number of its own
        self.eyes, self.hands = eyes, hands
        self.confirm = confirm or (lambda text: desktop.ask_user(text))
        self.log = log or (lambda *_: None)
        self.apps = Apps()
        self.downloads = Downloads()
        self.on_timer = lambda left, what: None      # tells the user what is waited for, and how long that will take
        self.on_rhythm = lambda **event: None
        self.on_quit = None              # closes ZeroDive itself, once the task is over
        self.on_play = lambda words: None    # how a game is going
        self.thinker = lambda: None      # makes ask(system, text, images, think), which works out a game
        self._waited = False             # for a download, and nothing was done since
        self._forever: set[str] = set()  # texts that say a page is loading, and never go away
        self.seen: Scene | None = None   # what the model was shown when it wrote its lines
        self.view: View | None = None
        self._last_click: tuple | None = None
        self.slow_apps: set[str] = set()
        self._awake: set[int] = set()    # browser windows that already build their control tree
        self.browser: list[str] = []     # program and options that open a web link
        self._web = 0, 0.0               # the browser window that was in front last, and when
        self._command_ok = False         # the user just approved the command that Enter would run
        self._front_pid = 0              # whose window was in front after the last action
        self.watch = Watch(eyes, hands.sleep)    # notices what comes up by itself
        hands.on_type = self.watch.typing
        self.steps = Steps(self)         # what was done, to take it back
        self._showed: dict[tuple, tuple[str, str]] = {}      # what the button at this place was called, and what it turned into when clicked
        self._stale = 0                  # clicks in a row that were held back because the place looked different
        self._lively = False             # something in this window moves all the time, so waiting for it to stand still is no use
        self._turned = 0
        self.twins = ""                  # which of the buttons that turn over have shown the same
        self.missed = ""                 # a question behind the window that the model is shown
        self.on_message = lambda **entry: None
        self.next_task()

    def next_task(self) -> None:
        """The same request may span multiple replies, reads and local actions."""
        self.checks: dict[tuple, str] = {}
        self._submitted: dict[tuple, tuple[set, dict]] = {}       # each final action, with the screen it was for
        self._fields: dict[tuple, tuple[str, str, str]] = {}
        self._reactions: dict[tuple, Reaction] = {}
        self._exact_checks: set[tuple] = set()
        self.changes = Changes()
        self.seen_sequence = self.message_calls = 0
        self.told_lines: set[str] = set()        # new lines that ended a wait, because they can be the event in other words
        self.moment = self.questioned = ""       # what the request waits for; the request for which a program was sent back once
        self.deadline = None

    @staticmethod
    def _field_key(scene: Scene, field: Control) -> tuple:
        return (scene.window.hwnd if scene.window else None, field.role, field.key or (field.name, field.rect))

    def check_key(self, check: Action, scene: Scene) -> tuple:
        """A fresh list can reuse an old number for a different item."""
        t = check.target
        c = scene.by_id(t.id) if t and t.id else None
        identity = (self._field_key(scene, c), t.near) if c else t
        window = scene.window.hwnd if scene.window and check.words[0] != "window" else None
        return window, check.words, identity, _flat(check.text).casefold()

    def _same_fields(self, scene: Scene, entry: tuple, held: tuple) -> list[Control]:
        (_, role, key), (name, near, _) = entry, held
        visible = [c for c in scene.controls if c.role == role and self._in_scope(scene, c, near)]
        return [c for c in visible if (c.key or (c.name, c.rect)) == key] or [c for c in visible if name and c.name == name]

    def _leave_fields(self, scene: Scene) -> None:
        """A field that went away with its page or its dialog is no part of the next form."""
        if not (self._fields and scene.window and scene.readable and not scene.truncated):
            return
        for entry, held in list(self._fields.items()):
            if entry[0] == scene.window.hwnd and not self._same_fields(scene, entry, held):
                del self._fields[entry]
                self.checks.pop(("typed", entry), None)

    def _check_fields(self, scene: Scene) -> None:
        self._leave_fields(scene)
        if not self._fields:
            return
        if not scene.readable or not scene.window:
            raise Miss("the form is unreadable. Check it before submitting")
        for entry, held in self._fields.items():
            name, _, wanted = held
            if entry[0] != scene.window.hwnd or SEEKS.search(name):
                continue
            found = self._same_fields(scene, entry, held)
            if len(found) != 1 or found[0].name != name or not self._shows(found[0], wanted):
                raise Miss(f'could not verify "{name[:60]}" again. Check the form before submitting')

    def record_check(self, action: Action, scene: Scene, success: bool) -> bool:
        key = self.check_key(action, scene)
        if not success:
            self.checks[key] = action.raw
            return False
        for rule in self._reactions.values():
            if rule.proof == key and rule.fired:
                rule.verified = True
        if action.words[0] == "value" and action.target:
            found = [scene.by_id(action.target.id)] if action.target.id else self._match_name(scene, action.target)
            if len(found) == 1 and found[0]:
                field_key = self._field_key(scene, found[0])
                if field_key in self._fields and same_entry(self._fields[field_key][2], _flat(action.text)):
                    self.checks.pop(("typed", field_key), None)
        met = self.checks.pop(key, None) is not None
        if action.words[0] == "text":
            # "Changes saved" also answers a failed "Saved" in the same place. "Not saved" does not.
            for old in [k for k in self.checks if k[0] != "typed" and k[:3] == key[:3] and positive_phrase(k[3], key[3])]:
                del self.checks[old]
                met = True
        return met

    def settle_wording(self) -> None:
        """After the model was told what is missing, it saw the result in other words. Fields and planned steps keep their own proof."""
        for key in [k for k in self.checks if k[0] != "typed" and k[1] == ("text",) and k not in self._exact_checks]:
            del self.checks[key]

    @staticmethod
    def _shows(field: Control, want: str) -> bool:
        return same_entry(want, _flat(field.value), address=bool(re.search(r"\baddress\b.*\bbar\b", field.name, re.I)))

    @staticmethod
    def _occasion(scene: Scene) -> tuple[set, dict]:
        """What a final action is about: the words on the screen and what the fields hold."""
        words = {Runner._news_key(c.role, c.name) for c in scene.controls if c.name and c.role not in TEXT_FIELDS}
        return words, {(c.role, c.name): _flat(c.value) for c in scene.controls if c.role in TEXT_FIELDS and c.value}

    @staticmethod
    def _another(kind: str, before: tuple[set, dict], now: tuple[set, dict]) -> bool:
        """Is the same button there for something else now? Its own progress or receipt does not count, nor a field it emptied."""
        if any(value != before[1].get(field) for field, value in now[1].items()):
            return True
        gone, came = before[0] - now[0], {w for w in now[0] - before[0] if not PROGRESS.search(w[1])}
        return bool(gone and (came or kind in ("delete", "confirm", "cancel booking")))

    def _commit(self, before: Scene, control: Control, *, near: str = "", keyboard: bool = False) -> None:
        """After permission and hover, right before a final input. Never infer a retry from a timeout."""
        now = self.eyes.scene()
        if not now.readable or not before.window or not now.window or now.window.hwnd != before.window.hwnd:
            raise Miss("the window changed before submission")
        label = labels(before.controls).get(control.id, "")
        current = self._same_control(now, control, label)
        if (not current or not current.enabled or current.name != control.name
                or control.key and current.key != control.key
                or not self._in_scope(now, current, near) or (keyboard and not current.focused)
                or (not keyboard and current.rect != control.rect)
                # The same control is the only one of its name now: then nothing stands beside it to compare
                or label and labels(now.controls).get(current.id, label if control.key else "") != label):
            raise Miss("the target changed before submission. Check the row again")
        self._check_fields(now)
        self._check_time()
        if (match := COMMIT.search(control.name)) and not _LEADS_TO.match(control.name.strip()):
            key = self._commit_key(now, current, label)
            about = self._occasion(now)
            if key in self._submitted and not self._another(match[0].casefold(), self._submitted[key], about):
                raise Miss("already attempted this action. Verify the existing result before continuing")
            if self.workflow:
                kind = match[0].casefold()
                if kind in self.previous_submissions:
                    raise Miss("this submission was attempted before interruption. Verify it without repeating it")
                self.workflow.submitted(kind)
                self._check_time()
            self._submitted[key] = about

    @staticmethod
    def _commit_key(scene: Scene, control: Control, label: str) -> tuple:
        x, y = control.center
        inside = any(d.role == "dialog" and d.rect[0] <= x < d.rect[2] and d.rect[1] <= y < d.rect[3] for d in scene.controls)
        return scene.window.hwnd, _timeless(control.name), label or control.auto_id or "", inside

    def _only_asked(self, before: Scene, control: Control) -> None:
        """A click that only brought the question "really?" has submitted nothing yet. The button in that dialog is the final one."""
        key = self._commit_key(before, control, labels(before.controls).get(control.id, ""))
        now = self.eyes.scene()
        if key[-1] or key not in self._submitted or not now.readable or any(c.role == "dialog" for c in before.controls):
            return
        box = next((c for c in now.controls if c.role == "dialog"), None)
        if not box:
            return
        old = {(c.role, c.name) for c in before.controls}
        l, t, r, b = box.rect
        within = [c for c in now.controls if l <= c.center[0] < r and t <= c.center[1] < b]
        if any(c.role in PRESSED and COMMIT.search(c.name) for c in within) and not any(PROGRESS.search(c.name) for c in now.controls if (c.role, c.name) not in old):
            del self._submitted[key]

    def _remember_field(self, scene: Scene, field: Control, near: str, want: str) -> tuple:
        key = self._field_key(scene, field)
        # A form may recreate its input with a new runtime ID. A correction
        # replaces the old requirement only for an unambiguous replacement.
        if field.name and sum(c.role == field.role and c.name == field.name and self._in_scope(scene, c, near)
                              for c in scene.controls) == 1:
            for old, (label, scope, _) in list(self._fields.items()):
                if old != key and old[:2] == key[:2] and (label, scope) == (field.name, near):
                    del self._fields[old]
                    self.checks.pop(("typed", old), None)
        self._fields[key] = field.name, near, want
        self.checks["typed", key] = f'check the entry in "{field.name[:60]}"'
        return "typed", key

    # --- entry ----------------------------------------------------------------------------
    def _check_time(self) -> None:
        if self.deadline is not None and time.perf_counter() >= self.deadline:
            raise Miss("the requested time limit passed. Check what was completed and report any unfinished work")

    def budget(self, seconds: float) -> float:
        if self.deadline is None:
            return seconds
        return min(seconds, max(0.0, self.deadline - time.perf_counter()))

    def run(self, action: Action) -> Result:
        start, first = time.perf_counter(), self.hands.sent
        shown, made = self.seen, self._made
        was = self.steps.before(action)
        if action.verb not in ("expect", "wait"):
            self.watch.acts(action)
        for again in (True, True, False):
            sent = self.hands.sent
            try:
                self.hands.check()
                if action.verb not in ("expect", "wait", "read", "files", "watch"):
                    self.hands.give_way()        # the user has the mouse now
                    self.hands.regain()
                if action.verb not in ("expect", "wait", "close"):
                    self.closed = (0, "")
                if self.hands.meddled and action.verb not in ("expect", "wait", "read", "watch", "files"):
                    raise Interrupted()
                if action.verb not in ("expect", "read", "files", "watch"):
                    self._check_time()
                result = getattr(self, "do_" + action.verb)(action)
            except Interrupted:
                if again and not self.hands.meddled and self.hands.sent == sent:
                    continue                     # they only moved the mouse, and nothing had been done yet: start over
                result = Result("fail", "the user took the mouse or keyboard, so this was not done or not finished", taken=True)
            except Surprise as e:
                result = Result("fail", str(e), look=True)
            except (Miss, InputBlocked) as e:
                result = Result("fail", str(e), look=isinstance(e, Unseen), locked=e.title if isinstance(e, Locked) else "")
            finally:
                self.watch.typing_in = 0
            break
        if action.verb == "wait":
            self.on_timer(None, "")
        if action.verb == "click" and action.target and result.status == "ok" and self._made and self._made != made:
            c = shown.by_id(action.target.id) if shown and action.target.id is not None else None
            maker = (c.role, c.name) if c else ("", action.target.name or "")
            self._redone = self._redone if maker == self._maker else 0
            self._maker, self._touched = maker, getattr(self.hands, "waited", 0.0)
        if was is not None:
            self.steps.after(action, was, result, self.hands.sent != first)
        if action.verb not in ("expect", "wait"):
            self.watch.when = self._ran = time.perf_counter()
        result.proves = result.proves or result.status == "ok" and action.verb in ("open", "close", "focus", "minimize", "maximize", "hover")
        front = desktop.pid_of(desktop.foreground()) if desktop.foreground() else 0
        self._front_pid = 0 if front in desktop.OWN_PIDS else front        # the user may have opened our settings meanwhile
        result.ms = (time.perf_counter() - start) * 1000
        return result

    def _note_new(self, scene: Scene) -> None:
        """When did the words come up that were not there at the last look? No earlier than that look."""
        old = {(c.role, c.name) for c in self.seen.controls} if self.seen else None
        self._came = {k: self._came.get(k, self._looked if old is not None and k not in old else -1e9) for k in ((c.role, c.name) for c in scene.controls)}
        self._looked = time.perf_counter()

    _came: dict = {}
    _looked = 0.0
    _ran = 0.0      # when the last step was over
    JUST = 8.0      # seconds: an event that came up while the model was still writing what to wait for

    def look(self) -> Scene:
        """Fresh scene for the model. Chromium builds its control tree on first request, so give it a moment."""
        # Questions follow the user's current window. Forget any pending
        # focus restoration so a later action cannot target the old one.
        if not self.answering:
            self.hands.regain()
        elif self.hands.meddled:
            self.hands.go_back_to(0)
        self.hands.meddled = False
        scene = self.eyes.scene(1.0)
        end = time.perf_counter() + 1.2
        while (scene.window and scene.window.hwnd not in self._awake
               and scene.window.cls.startswith(("Chrome_WidgetWin", "Mozilla"))
               and not webosu.active(scene)
               and sum(c.role in ACTIONABLE for c in scene.controls) < 12 and time.perf_counter() < end):
            self.hands.sleep(0.12)
            newer = self.eyes.scene(1.0)
            if len(newer.controls) == len(scene.controls) and len(newer.controls) > 25:
                break
            scene = newer
        if scene.window:
            self._awake.add(scene.window.hwnd)
        self._note_new(scene)
        self.changes.observe(scene, time.perf_counter())
        self.seen_sequence = self.changes.sequence
        self._leave_fields(scene)
        self.seen = scene
        if scene.window and (scene.window.exe or "").lower() in BROWSERS:
            self._web = scene.window.hwnd, time.perf_counter()
        self.missed = self.watch.begin(scene)
        if not (webosu.active(scene) and webosu.requested(self.task)):
            self._add_painted(scene)
        self._add_showed(scene)
        self._front_pid = scene.window.pid if scene.window else 0
        return scene

    # --- finding things -------------------------------------------------------------------
    @staticmethod
    def _in_scope(scene: Scene, c: Control, near: str) -> bool:
        """Explicit 'by' is a constraint even on the sole control left after a redraw."""
        if not near:
            return True
        want = norm(near)
        if not want:
            return False
        whole = re.compile(rf"(?<!\w){re.escape(want)}(?!\w)")
        if whole.search(norm(c.name)):
            return True
        # labels() describes repeated buttons only. A single button or text
        # reading also needs positive evidence in its own row or just above it.
        x, y = c.center
        neighbors = [t for t in scene.controls if t is not c and t.name and len(t.name) < 200
                     and t.role in ("text", "link", "header", "cell", "listitem", "image", "group")]
        for t in neighbors:
            if not whole.search(norm(t.name)):
                continue
            l, top, r, b = t.rect
            if top <= y <= b and (r <= c.rect[0] or l >= c.rect[2]):
                return True
            if any(t is w for w in row_of(scene, c)):        # a name above the middle of a row with two or three lines
                return True
            if l <= x <= r and 0 <= c.rect[1] - b <= max(32, b - top):
                if not any(u.rect[0] <= x <= u.rect[2] and b <= u.center[1] < c.rect[1] for u in neighbors):
                    return True
        # "Oat milk 1 litre" can be two lines of the row. Each has to be named whole, and nothing may be left over.
        left = want
        for name in sorted((norm(t.name) for t in row_of(scene, c)), key=len, reverse=True):
            left = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", left, count=1) if name else left
        return left != want and not re.search(r"\w", left)

    def _match_name(self, scene: Scene, target: Target) -> list[Control]:
        want = norm(target.name or "")
        if not want:
            return []
        pool = [c for c in scene.controls if not target.role or c.role == target.role
                or (target.role == "edit" and c.role in ("document", "combobox"))]
        tiers: list[list[Control]] = [[], [], [], []]
        for c in pool:
            have, act = norm(c.name), c.role in ACTIONABLE
            if have == want or (c.auto_id and c.auto_id.casefold() == want):
                tiers[0 if act else 1].append(c)
            elif have and re.search(rf"(?<!\w){re.escape(want)}(?!\w)", have):
                tiers[2 if act else 3].append(c)
        for tier in tiers:
            if tier:
                found = self._collapse(tier)
                buttons = [c for c in found if c.role != "header"]
                if not target.role and len(buttons) == 1:      # a dialog often has its button's words as its heading
                    found = buttons
                found = [c for c in found if self._in_scope(scene, c, target.near)]
                if found:
                    return found
        # "Next round 15s" says 14s by now. Only when there was, and is, just one such button.
        bare = _timeless(want)
        if bare != want and self.seen:
            alike = lambda controls: self._collapse([c for c in controls if c.role in ACTIONABLE and _timeless(c.name) == bare])
            now = alike(pool)
            if len(now) == 1 and len(alike(self.seen.controls)) == 1 and self._in_scope(scene, now[0], target.near):
                return now
        return []

    @staticmethod
    def _collapse(found: list[Control]) -> list[Control]:
        """A button and the wrapper or label drawn on top of it are one thing: keep the innermost."""
        keep: list[Control] = []
        for c in sorted(found, key=lambda c: (c.rect[2] - c.rect[0]) * (c.rect[3] - c.rect[1])):
            if not any(k.rect[0] >= c.rect[0] - 2 and k.rect[1] >= c.rect[1] - 2 and
                       k.rect[2] <= c.rect[2] + 2 and k.rect[3] <= c.rect[3] + 2 for k in keep):
                keep.append(c)
        return keep

    def _relocate(self, scene: Scene, cid: int) -> Control | None:
        """Where is the control the model saw as #cid right now?"""
        old = self.seen.by_id(cid) if self.seen else None
        if old is None:
            raise Miss(f"there is no #{cid} on the list")
        self._same_window(scene)
        if old.role == "shape":
            return self._shape_named(old.name, old.center)[0]
        return self._same_control(scene, old, labels(self.seen.controls).get(cid, ""))

    def _same_window(self, scene: Scene) -> None:
        """Old IDs and image coordinates are local to a particular window or page."""
        old = self.seen.window if self.seen else None
        win = scene.window
        if old and (not win or old.hwnd != win.hwnd or _timeless(old.title) != _timeless(win.title)):
            raise Unseen("the window or page changed. Use the new list and picture, not an earlier number or position")

    @staticmethod
    def _same_control(scene: Scene, old: Control, beside: str = "") -> Control | None:
        if old.key:
            for c in scene.controls:
                if c.key == old.key and c.role == old.role and (_timeless(c.name) == _timeless(old.name) or not old.name
                                                                or (c.auto_id and c.auto_id == old.auto_id)):
                    return c
        same = [c for c in scene.controls if (c.role, c.name, c.auto_id) == (old.role, old.name, old.auto_id)]
        if len(same) == 1 and (old.name or old.auto_id):
            return same[0]
        if not same and re.search(r"[^\W\d]{2}", _countless(old.name)):      # "Order for 64.47" is "Order for 64.61" by now: in the same place, and the only one
            moved = [c for c in scene.controls if c.role == old.role and _countless(c.name) == _countless(old.name)]
            if len(moved) == 1 and moved[0].rect[:2] == old.rect[:2]:
                return moved[0]
        if len(same) > 1 and beside:         # one of many that look the same, on a page that was drawn again
            now = labels(scene.controls)
            same = [c for c in same if now.get(c.id) == beside]
            if len(same) == 1:
                return same[0]
        return None

    @staticmethod
    def _same_place(scene: Scene, old: Control | None) -> Control | None:
        """A text that says something else now is often a new one for the program, but for the eye it is the same display. Only to read it, never to click."""
        there = [c for c in scene.controls if old and c.role == old.role and old.role in ("text", "header") and c.rect[:2] == old.rect[:2]]
        return there[0] if len(there) == 1 else None

    def find(self, target: Target, timeout: float | None = None) -> tuple[Control, Scene]:
        """Wait until the target exists, is enabled and has stopped moving."""
        end = time.perf_counter() + (self.FIND if timeout is None else timeout)
        previous, problem, first = None, "", True
        still_since, screen = time.perf_counter(), None
        if self.seen and self.seen.taken:            # the time that the model took to answer counts too, when nothing has been done since
            still_since, screen = max(self.seen.taken, self._ran, still_since - 1.7), self._still(self.seen)
        while True:
            scene = self.eyes.scene()
            if self._still(scene) != screen:         # a clock that ticks does not bring the control back
                still_since, screen = time.perf_counter(), self._still(scene)
            control = None
            if target.role == "shape":
                return self._shape_named(target.name) or self._no_shape(target.name)
            if target.id is not None:
                control = self._relocate(scene, target.id)
                if control and not self._in_scope(scene, control, target.near):
                    raise Miss(f'#{target.id} is not beside "{target.near}" any more')
                old = self.seen.by_id(target.id) if self.seen else None
                problem = f"#{target.id}" + (f' ({old.role} "{old.name[:50]}")' if old and old.name else "") + " is no longer on screen"
                if not control and first:        # it was there when the list was made, so it can only come back at once
                    end = min(end, time.perf_counter() + 0.8)
                meant = self._mixed_up(scene, target.id, control) if control else None
                if meant:
                    raise Miss(f'#{target.id} on the list is {control.role} "{control.name[:40]}", but the task says {target.id}, '
                               f'which fits "{meant.name[:40]}". Use the name')
            else:
                found = self._match_name(scene, target)
                if len(found) == 1:
                    control = found[0]
                elif len(found) > 1:
                    beside = labels(scene.controls)
                    problem = f"{len(found)} controls match {target}: " + "; ".join(
                        f"{c.role} \"{c.name[:40]}\"" + (f' by "{beside[c.id]}"' if beside.get(c.id) else f" at {c.center[0]},{c.center[1]}") for c in found[:9]) + \
                        ". Say which one: " + (f'{found[0].role} "{found[0].name[:40]}"' if len({c.role for c in found}) == len(found)
                                                        else f'"{found[0].name[:40]}" by "the words next to it", or a #number from a fresh list')
                    if time.perf_counter() > end - self.FIND + 0.8:
                        raise Miss(problem)
                else:
                    problem = f"nothing named {target} on screen" + self._similar(scene, target)
            if control and not control.enabled:
                problem, control = f"{target} is greyed out", None
            if control:
                if first or (previous and previous.rect == control.rect):
                    return control, scene
                previous = control
            first = False
            # A screen that has not changed for 2 s is not going to grow the control; ask the model sooner. A greyed-out button may wait for something.
            if time.perf_counter() > min(end, still_since + 2.0 if scene.readable and not problem.endswith("greyed out") else end):
                raise Miss(problem if scene.readable else "the app is not answering")
            self.hands.sleep(0.04)

    def _mixed_up(self, scene: Scene, number: int, control: Control) -> Control | None:
        """The model wrote #17 for the task's "item 17", but place 17 on the list is something else."""
        def has(text: str) -> bool:
            return number in [int(x) for x in re.findall(r"\d{1,6}", text or "")]
        # "item 17" or a bare "17" is a name. "9 to 3", "$17" and "17:00" are not
        said = [m for m in re.finditer(rf"(?:(\w+)\s+)?(?<![\d.,:$€£-])0*{number}\b(?![.,:]?\d|\s?[ap]\.?m\b|%)", norm(self.task)) if m[1] not in ("to", "till", "until", "than", "for", "at")]
        if not said or has(control.name):
            return None
        meant = [c for c in scene.controls if c.role in ACTIONABLE and has(c.name)]
        return meant[0] if len(meant) == 1 else None

    @staticmethod
    def _similar(scene: Scene, target: Target) -> str:
        words = set(re.findall(r"\w{3,}", norm(target.name or "")))
        close = [c.name[:40] for c in scene.controls
                 if c.role in ACTIONABLE and words & set(re.findall(r"\w{3,}", norm(c.name)))]
        return f' (similar: {", ".join(repr(x) for x in dict.fromkeys(close[:5]))})' if close else ""

    def _place(self, target: Target) -> tuple[int, int, Control | None, Scene]:
        """Exact screen point for a target."""
        if self._plan:
            control, scene = self._plan.place()
            return *self._clickable(control, scene), control, scene
        if target.near:
            control, scene = self._reach(target)
            return *self._clickable(control, scene), control, scene
        if target.name and target.role in (None, "seen") and THING.fullmatch(target.name):      # a blue circle, that this PC can find by itself
            scene = self.eyes.scene()
            found = None if target.role is None and self._match_name(scene, target) else self._shape_if_one(target.name)
            if found:
                return *found[0].center, *found
        if target.role == "seen":
            l, t, r, b = self._seen(target.name)
            return (l + r) // 2, (t + b) // 2, None, self.eyes.scene()
        if target.role == "place":
            return *self._screen_place(target.name), None, self.eyes.scene()
        if target.name and self.locate and target.role not in ("taskbar", "dot", *_CORNER):
            scene = self.eyes.scene()
            if hides(scene) and not self._match_name(scene, target):       # a button that the app only paints, such as "Don't Save" in Blender
                self.settle(0.8)
                l, t, r, b = self._seen(target.name)
                return (l + r) // 2, (t + b) // 2, None, self.eyes.scene()
        if target.role == "taskbar":
            bar = self._taskbar()
            scene = self.eyes.scene(1.0, hwnd=bar)
            found = self._match_name(scene, Target(name=target.name))
            if len(found) != 1:
                names = [c.name.split("\n")[0][:30] for c in scene.controls if c.role == "button"]
                raise Miss(f'{len(found) or "no"} buttons on the taskbar match "{target.name}". It has: ' + ", ".join(names[:20]))
            return *self._clickable(found[0], scene), found[0], self.eyes.scene()
        if target.role in _CORNER:
            win = self.window(target.name)
            spot = win and desktop.activate(win.hwnd) and self._corner(win.hwnd, target.role)
            if not spot:
                raise Miss(f'no {target.role} button found for "{target.name}"')
            return *spot, None, self.eyes.scene()
        if target.role == "dot":
            x, y = self._dot(target)
            return x, y, None, self.eyes.scene()
        if target.point:
            if not self.view:
                raise Unseen("no screenshot was shown, so x,y means nothing. Here is one")
            scene = self.eyes.scene()
            self._same_window(scene)
            point = target.point[::-1] if self.view.swap else target.point
            if any(not 0 <= p <= maximum for p, maximum in zip(point, self.view.span)):
                raise Unseen("the position is outside the picture. Use a visible name or the correct coordinate scale")
            x, y = self._aim(*self.view.to_screen(*target.point))
            under = [c for c in scene.controls if c.role in ACTIONABLE and c.role != "document"
                     and c.rect[0] <= x < c.rect[2] and c.rect[1] <= y < c.rect[3]]
            small = min(under, key=lambda c: (c.rect[2] - c.rect[0]) * (c.rect[3] - c.rect[1]), default=None)
            if small and small.rect[2] - small.rect[0] < 400 and small.rect[3] - small.rect[1] < 120:
                x, y = small.center  # snap to the real control
                return x, y, small, scene
            return x, y, None, scene
        control, scene = self._reach(target)
        x, y = self._clickable(control, scene)
        return x, y, control, scene

    def _reach(self, target: Target) -> tuple[Control, Scene]:
        """Find a control, and scroll to it when it is there but out of sight: further down the page, or in a part of the window below the screen."""
        if target.name and target.id is None and target.role != "shape":
            scene = self.eyes.scene()
            here = [c for c in self._match_name(scene, target) if c.role != "document" or norm(c.name) == norm(target.name)]     # not a page that has the word in its title
            if scene.window and scene.readable and not here:
                found = self._match_name(Scene(scene.window, self._out_of_sight(scene)), target)
                if len(found) == 1 and found[0].role in ACTIONABLE and found[0].role != "document":
                    self._wheel_to(found[0], scene)
        control, scene = self.find(target)
        for _ in range(3):
            if self._on_screen(control):
                break
            self._wheel_to(control, scene)
            control, scene = self.find(target)
        return control, scene

    @staticmethod
    def _on_screen(c: Control) -> bool:
        (x, y), (l, t, wide, high) = c.center, desktop.virtual_screen()
        return l <= x < l + wide and t <= y < t + high

    def _wheel_to(self, control: Control, scene: Scene) -> None:
        """Turn the wheel until this control is about in the middle of what can be seen."""
        if not scene.window:
            return
        x, y = control.center
        panes = [p for p in scene.panes if "v" in p.ways and p.rect[0] <= x < p.rect[2]]
        l, t, r, b = max(panes, key=lambda p: (p.rect[2] - p.rect[0]) * (p.rect[3] - p.rect[1])).rect if panes else scene.window.rect
        sl, st, wide, high = desktop.virtual_screen()
        l, t, r, b = max(l, sl), max(t, st), min(r, sl + wide), min(b, st + high)
        far = y - (t + b) // 2
        way = "down" if far > 0 else "up"
        if no := self._no_scroll(way):
            raise Miss(no.note)
        steps = max(1, min(round(abs(far) / (100 * desktop.scale())), 60))
        self._ready()
        self.hands.scroll((l + r) // 2, (t + b) // 2, 0, -steps if far > 0 else steps)
        self._come_to_rest((l, t, r, b))
        end = time.perf_counter() + self.LAG
        while time.perf_counter() < end:         # Chrome's list is behind its picture
            now = self._same_control(self.eyes.scene(), control)
            if now and now.rect != control.rect and self._on_screen(now):
                return
            self.hands.sleep(0.04)

    def _taskbar(self) -> int:
        """The taskbar, brought up first when it hides itself: that takes the pointer at the edge of the screen."""
        bar = desktop.taskbar()
        if not bar:
            raise Miss("there is no taskbar")
        wide, high = desktop.screen_size()

        def up() -> bool:
            l, t, r, b = desktop.frame_rect(bar)
            return l >= -1 and t >= -1 and r <= wide + 1 and b <= high + 1

        if not up():
            l, t, r, b = desktop.frame_rect(bar)
            edge = min(max((l + r) // 2, 0), wide - 1), min(max((t + b) // 2, 0), high - 1)
            for _ in range(4):
                self.hands.glide(*edge)
                if self._settle(up, 0.4):
                    break
                self.hands.move(edge[0] - 3, edge[1])      # it wants to see the pointer move there
            else:
                raise Miss("the taskbar is hidden and did not come up; a full-screen program may be keeping it away")
        return bar

    def _screen_place(self, name: str) -> tuple[int, int]:
        """The taskbar, or an edge, a corner or the middle of the screen."""
        if name == "taskbar":
            bar = self._taskbar()
            l, t, r, b = desktop.frame_rect(bar)
            x, y = (l + r) // 2, (t + b) // 2
            taken = [c.rect for c in self.eyes.scene(1.0, hwnd=bar).controls if c.role == "button"]
            free = [n for n in range(l + 20, r - 20, 10) if not any(c[0] - 8 <= n <= c[2] + 8 for c in taken)]
            return min(free, key=lambda n: abs(n - x), default=x), y      # not on a button, which would open its preview
        wide, high = desktop.screen_size()
        return (0 if "left" in name else wide - 1 if "right" in name else wide // 2,
                0 if "top" in name else high - 1 if "bottom" in name else high // 2)

    def _corner(self, hwnd: int, which: str) -> tuple[int, int] | None:
        """The middle of a window's own minimize, maximize or close button, if nothing covers it."""
        l, t, r, b = desktop.frame_rect(hwnd)
        names = _CORNER[which]
        spots = [] if MAC else [c.center for c in self.eyes.scene(hwnd=hwnd).controls
                 if c.role == "button" and c.enabled and norm(c.name).split(" ")[0] in names
                 and c.rect[1] < t + 45 and c.rect[0] > r - (90 if which == "close" else 260)]
        spots = sorted(spots, reverse=True)[:1]
        if not spots:                    # not on the list, so ask the window itself where they are
            spots = [spot for spot in [desktop.corner(hwnd, which)] if spot]
        for x, y in spots:
            root = desktop.root_at(x, y)
            if root == hwnd or desktop.pid_of(root) in desktop.OWN_PIDS:      # our own bar steps aside for the click
                return x, y
        return None

    def _press_corner(self, hwnd: int, which: str) -> bool:
        """Click it with the mouse, like a person."""
        if desktop.blocks_input(hwnd) or not desktop.activate(hwnd):
            return False
        spot = self._corner(hwnd, which)
        if not spot:
            return False
        self.hands.glide(*spot)
        if desktop.foreground() != hwnd or self._corner_moved(hwnd, spot):
            return False
        self.hands.click(*spot)
        return True

    @staticmethod
    def _corner_moved(hwnd: int, spot: tuple[int, int]) -> bool:
        root = desktop.root_at(*spot)
        return root != hwnd and desktop.pid_of(root) not in desktop.OWN_PIDS

    def _dot(self, target: Target) -> tuple[int, int]:
        x, y = self._spot(target.point)
        scene = self.eyes.scene()
        img, (l, t, r, b) = self.eyes.screen.crop(scene.window.rect if scene.window else self.view.rect)
        size = (r - l) * (b - t)
        skip = [(c.rect[0] - l, c.rect[1] - t, c.rect[2] - l, c.rect[3] - t) for c in scene.controls
                if (c.role in ACTIONABLE or c.role in ("text", "image")) and c.role != "document"
                and 24 ** 2 < (c.rect[2] - c.rect[0]) * (c.rect[3] - c.rect[1]) < 0.2 * size]
        found = nearest_dot(img, target.name, (x - l, y - t), skip)
        if not found:
            raise Miss(f"there is no {target.name} dot near {target.point[0]:g},{target.point[1]:g}. Turn or zoom until you see one")
        return found[0] + l, found[1] + t

    def settle(self, seconds: float = 1.5) -> None:
        """Wait until the picture stands still, such as a map that is flying to a place. Video never does, so not for long."""
        window = desktop.foreground()
        if not window:
            return
        if self._lively:
            seconds = min(seconds, 0.3)      # it did not stand still the last time either
        rect, end = desktop.frame_rect(window), time.perf_counter() + seconds
        # Compared with how it was when it came to rest, not with the look before, so that a slow movement adds up.
        rest, since, moving = self.eyes.screen.thumb(rect), time.perf_counter(), False
        while (now := time.perf_counter()) < end and now - since < self.CALM:
            self.hands.sleep(0.04)
            picture = self.eyes.screen.thumb(rect)
            moving = changed_fraction(rest, picture) >= 0.01
            if moving:
                rest, since = picture, time.perf_counter()
        self._lively = moving

    def _clickable(self, c: Control, scene: Scene) -> tuple[int, int]:
        """A point on the control that no other window covers."""
        ours = {scene.window.hwnd, c.hwnd} if scene.window else {c.hwnd}
        l, t, r, b = c.rect
        cx, cy = (c.role == "link" and hasattr(self.eyes, "spot") and self.eyes.spot(c)) or c.center
        for x, y in ((cx, cy), (l + (r - l) // 4, cy), (r - (r - l) // 4, cy), (cx, t + (b - t) // 4), (cx, b - (b - t) // 4)):
            root = desktop.root_at(x, y)
            if root in ours or (root and desktop.pid_of(root) == desktop.pid_of(c.hwnd)):
                return x, y
        if desktop.pid_of(desktop.root_at(cx, cy)) in desktop.OWN_PIDS:
            return cx, cy                # only our own bar, and that steps aside for the click
        raise Miss(f'"{c.name}" is covered by the window "{desktop.title(desktop.root_at(cx, cy))}"')

    def _ready(self) -> None:
        """The window we work in must be in front and able to receive input."""
        front = desktop.foreground()
        if self._front_pid and front and desktop.pid_of(front) != self._front_pid:
            raise Miss(f'another window came to the front: "{desktop.title(front)[:60]}"')
        if front and desktop.blocks_input(front):
            raise Locked(desktop.title(front), SYSTEM)

    # --- proof ----------------------------------------------------------------------------
    def _react(self, before: Scene, picture: Picture, act, timeout: float | None = None) -> Result:
        fresh = self.eyes.scene()        # what changes without us proves nothing: a counter, a banner
        restless = {(c.role, c.key or c.rect) for c in fresh.controls if c.role in ("text", "group", "custom", "image")} & self._unlike(before, fresh)
        self._check_time()
        act()
        start = time.perf_counter()
        old, still = before.signature(), self._still(before, restless)
        while True:
            self.hands.sleep(0.015)
            self.hands.regain()          # a click by the user must not pass for our own success
            scene = self.eyes.scene()
            if before.window and not desktop.shown(before.window.hwnd):
                self.closed = (before.window.hwnd, before.window.title)
                return Result("ok", f'that closed "{before.window.title[:60]}"; now in front: "{desktop.title(desktop.foreground())[:60]}"', proves=True)
            if scene.readable and scene.signature() != old and self._still(scene, restless) != still:
                self._brought(before, scene)
                return Result("ok", self._difference(before, scene))
            waited = time.perf_counter() - start
            # The controls normally change within 0.3 s. Past that, a changed picture is all we will get.
            if waited > (timeout or self.REACT) or (waited > 0.3 and picture.changed()):
                break
        if desktop.foreground() != (before.window.hwnd if before.window else 0):
            return Result("ok", f'now in front: "{desktop.title(desktop.foreground())}"')
        f, was = scene.focused, before.focused
        if f and (not was or f.key != was.key):
            if f.role in TEXT_FIELDS:
                return Result("ok", f'the cursor is in {f.role} "{f.name[:50]}"')
            return Result("weak", f'{f.role} "{f.name[:50]}" took focus, but nothing else changed')
        if picture.changed():
            return Result("weak", "the picture changed, but no control reported a change")
        return self._detail(scene, picture) or Result("fail", "nothing on screen changed. If it was already on or chosen, it is as it should be")

    def _detail(self, scene: Scene, picture: Picture) -> Result | None:
        spot = picture.detail(self.hands.sleep)
        if not spot:
            return None
        under = [c for c in scene.controls if c.name and c.role != "document" and c.rect[0] <= spot[0] < c.rect[2] and c.rect[1] <= spot[1] < c.rect[3]]
        small = min(under, key=lambda c: (c.rect[2] - c.rect[0]) * (c.rect[3] - c.rect[1]), default=None)
        if small and _timeless(small.name) == "<time>":
            return Result("weak", "clicked, but only a clock went on. Nothing shows that the click itself did anything")
        return Result("weak", "it did something: " + (f'{small.role} "{small.name[:40]}" looks different now' if small else "a small part of the picture looks different now"))

    def _brought(self, before: Scene, now: Scene) -> None:
        """Remember the words that a step made appear, to notice when the program takes them back."""
        old, new = ({(c.role, c.name) for c in s.controls if c.name and _timeless(c.name) != "<time>"} for s in (before, now))
        came = new - old
        self._made = {k for k in self._made if k in new} | (came if len(came) <= 3 else set())       # more is another page
        self._spots = {(c.role, c.name): c.rect for c in now.controls if (c.role, c.name) in self._made}

    keeps = False            # the request waits for something, so what was prepared has to stand until it comes
    known: set = set()       # what has been on the screen in this task
    put = ""                 # what was put back, for the model
    _maker: tuple = ("", "")
    _spots: dict = {}
    _redone, _touched = 0, 0.0

    def put_back(self, scene: Scene) -> bool:
        """The program chose something else while the request still waits for its moment. Then the click that had chosen the right one is made again
        at once, because the moment can be over before the model has seen it. Only where the button names what it chooses and something else
        stands in its place now: a message that only went away, or a line that was added, is nothing to click for again."""
        role, name = self._maker
        if not (self.keeps and name and self._made and self._redone < 3 and scene.readable and scene.controls) or self.hands.meddled \
                or getattr(self.hands, "waited", 0.0) != self._touched or self.weighty(name) or _ADDS.match(name.strip()):
            return False
        there = {(c.role, c.name) for c in scene.controls}
        lost = [k for k in self._made if k not in there]
        again = [c for c in scene.controls if c.name == name and c.enabled and c.role in ACTIONABLE and role in ("", c.role)]
        if not lost or len(again) != 1:
            return False
        for k in lost:
            spot = self._spots.get(k)
            if not spot or norm(k[1]) not in norm(name) or not any(
                    c.role == k[0] and c.name and abs(c.rect[0] - spot[0]) < 4 and abs(c.rect[1] - spot[1]) < 4 for c in scene.controls):
                return False
        self._redone += 1
        made, seen, self.seen = self._made, self.seen, scene
        try:
            result = self.run(Action("click", Target(id=again[0].id), raw=f'click "{name}"'))
        finally:
            self.seen = seen
        if result.status != "ok":
            return False
        self._made = made
        self.put = (f'The program had chosen something else instead of "{lost[0][1][:60]}", so "{name[:60]}" was clicked again at once, and it stands again as you had it. '
                    "Do not click it once more")
        return True

    def was_elsewhere(self, words: str) -> bool:
        """The user named it and it has been on the screen in this task, so it stands somewhere and need not come. Said once for each name."""
        want = norm(words)
        if len(want) < 4 or want in self._elsewhere or not says(norm(self.task), want) or not any(says(norm(k), want) for k in self.known):
            return False
        self._elsewhere = self._elsewhere | {want}
        return True

    _elsewhere: frozenset = frozenset()

    def _undone(self, scene: Scene) -> str:
        """What its own steps had brought and is gone again, told once."""
        there = {(c.role, c.name) for c in scene.controls}
        lost = [k for k in self._made if k not in there] if scene.readable and scene.controls else []
        self._made = {k for k in self._made if k not in lost}
        return (f'What your earlier step had brought is gone again: {", ".join(f"{role} {chr(34)}{name[:60]}{chr(34)}" for role, name in lost)}. The program changed it back, '
                "so what you prepared is no longer ready. If the request still needs it, write that step again and the when line right behind it, both in one reply") if lost else ""

    def replaced(self, scene: Scene) -> str:
        """Something else stands now where its own step had brought the right thing. Nothing final may be done then. What only went away does not count."""
        there = {(c.role, c.name) for c in scene.controls}
        for k in self._made - there if scene.readable else ():
            spot = self._spots.get(k)
            if spot and any(c.role == k[0] and c.name and abs(c.rect[0] - spot[0]) < 4 and abs(c.rect[1] - spot[1]) < 4 for c in scene.controls):
                return self._undone(scene)
        return ""

    def came_by(self, seen: Scene | None, after: int, up_to: int | None = None) -> str:
        """New words since the screen that the model was shown, also those that are gone again. A number that moves is none."""
        if not seen:
            return ""
        known = self._names(seen)
        new = [e for e in self.changes.events if e.seq > after and (up_to is None or e.seq <= up_to) and not known[self._news_key(e.role, e.text)]
               and re.search(r"[^\W\d_]{2}", _countless(e.text))]
        return ", ".join(json.dumps(e.text[:90], ensure_ascii=False) + (f" (near {e.context[:60]})" if e.context else "") for e in new[-8:])

    _made: set = set()
    doubts = None            # what a slower second look holds against a step that is still waiting, see Second.doubts

    @staticmethod
    def _difference(a: Scene, b: Scene) -> str:
        if a.window and b.window and a.window.hwnd != b.window.hwnd:
            return f'now in front: "{b.window.title}"'
        if a.window and b.window and a.window.title != b.window.title:
            return f'window title is now "{b.window.title[:80]}"'
        old = {(c.role, c.name, c.value, c.state) for c in a.controls}
        new = [c for c in b.controls if _timeless(c.name) != "<time>" and (c.role, c.name, c.value, c.state) not in old and (c.name or c.value)]
        if new:
            said = "now shows " + ", ".join(f'{c.role} "{(c.name or c.value)[:50]}"' + (f" ({c.state})" if c.state else "") for c in new[:3])
            no = next((c.name for c in new if c.role in ("text", "header", "group", "listitem") and len(c.name) < 200 and REFUSES.search(c.name)), "") if len(new) <= 10 else ""
            return said + (f'. The program seems to refuse it: "{no[:160]}". Then the step is not done yet: read the whole message and see to it before you go on. If it says that something is there already, look what that is for: it may be there for another reason, or the one you chose is not the one that is meant now. Who or what it is can have changed since you looked it up, so look it up once more' if no else "")
        now, before = (Counter((c.role, c.name) for c in s.controls) for s in (b, a))
        named = lambda keys: ", ".join(f'{role} "{name[:50]}"' for role, name in keys[:3])
        words = lambda x, y: [k for k in x if x[k] > y[k] and k[1] and _timeless(k[1]) != "<time>"]
        if more := words(now, before):
            return "now shows once more " + named(more)
        if less := words(before, now):
            return "no longer shows " + named(less)
        return "something changed, but no words came or went. Check on the screen that it did what you meant"

    @staticmethod
    def _unlike(a: Scene, b: Scene) -> set:
        """The controls that say something else in the second scene than in the first."""
        old = {(c.role, c.key or c.rect): (c.name, c.value) for c in a.controls}
        return {k for c in b.controls if (k := (c.role, c.key or c.rect)) in old and old[k] != (c.name, c.value)}

    @staticmethod
    def _still(scene: Scene, restless: set = frozenset()) -> tuple:
        """The scene without its clocks: a second that passes is not something a click did."""
        window = (scene.window.hwnd, _timeless(scene.window.title)) if scene.window else None
        return window, frozenset((c.role, _timeless(c.name), _timeless(c.value), c.state, c.enabled) for c in scene.controls
                                 if _timeless(c.name) != "<time>" and not (restless and (c.role, c.key or c.rect) in restless))

    def _picture(self, scene: Scene, spot: tuple[int, int] | None = None) -> Picture:
        return Picture(self.eyes.screen, scene.window.rect if scene.window else (0, 0, 10 ** 5, 10 ** 5), spot)

    # --- safety ---------------------------------------------------------------------------
    def _ask(self, question: str, refused: str, kinds: set[str] = frozenset(), place: str = "") -> None:
        """May I? Not again if the user has allowed this kind of thing, in this program, for the whole task."""
        front = desktop.foreground()
        place = place.lower() or (desktop.exe_of(desktop.pid_of(front)).lower() if front else "")
        if kinds & {"confirm", "accept"}:                # such a button can be about anything, so it is only for this window
            place += "|" + desktop.title(front)
        if self.allowed.covers(kinds, place):
            return
        if refused in self.refused:
            raise Miss("the user has already said no to this. Do what they said instead, without it")
        self.hands.disarm()  # the user clicks to answer
        allowed = self.confirm(question + ("\n\nAllow it, or for this task?" if kinds and not kinds & EVERY_TIME else "\n\nAllow it?"))
        if isinstance(allowed, str):
            allowed = self.allowed.answer(allowed, kinds, place) or allowed      # "yes, and don't ask again"
        elif allowed is True and self.allowed.lasting:
            self.allowed.keep(kinds, place, True)
        elif not allowed:
            self.allowed.refuse(kinds)
        if allowed is True and not kinds & EVERY_TIME:
            self.allowed.latest, self.allowed.latest_place = set(kinds), place       # "don't ask me that again" may follow
        if allowed is not True:          # other words are never a yes
            words = allowed if isinstance(allowed, str) else ""
            if words:
                self.refused.add(refused)
                if front:
                    desktop.activate(front)
            raise Denied(refused, words)
        if front:
            desktop.activate(front)
        self.hands.resume()
        self._check_time()

    def _guard(self, what: str, label: str) -> None:
        # The label under a coordinate, or the newly focused button, can be
        # different from the one in the model's original list.
        if reason := self.instructions.blocked_label(label):
            raise Miss(reason)
        if RISKY.search(label) or foreign(label):
            if re.search(r"don.?t save|discard", label, re.I) and _NOT_SAVED.search(self.task.replace("\u2019", "'")):
                return                       # the user has just said so
            front = desktop.foreground()
            self._ask(f'Can I {what} "{label[:80]}"?\nin "{desktop.title(front)[:80]}"',
                      f'the user refused: {what} "{label[:60]}"', kinds(label, desktop.exe_of(desktop.pid_of(front)) if front else ""))

    def _keep_open(self, scene: Scene, spots) -> None:
        """A wrong number or a wrong place must not close the window that the task is in."""
        win = scene.window
        if not win or ("close" not in self.instructions.limits and re.search(r"\b(clos|quit|exit|shut|dismiss)", self.task, re.I)):
            return
        l, t, r, _ = win.rect
        for c in scene.controls:
            a, b, d, e = c.rect
            if c.role == "button" and norm(c.name) == "close" and b < t + 24 and e < t + 64 and (d > r - 24 or a < l + 24) and any(a <= x < d and b <= y < e for x, y in spots):
                raise Miss(f'that is the X that closes the whole window "{win.title[:50]}", and nobody asked for that. If it was a mistake, name the right thing. '
                           f'If the window is really to be closed, write: close "{win.title[:50]}"')

    def _guard_enter(self, scene: Scene) -> None:
        """Enter can press a button, run a command or send a message, so it gets the same care as a click."""
        f, win = scene.focused, scene.window
        approved, self._command_ok = self._command_ok, False
        if not win:
            return
        if f and f.role in ("button", "link", "menuitem"):
            self._guard("press", f.name)
        elif self._is_command_line(scene):
            if not approved:
                self._ask(f'Can I run this command?\nin "{win.title[:80]}"\nI would press Enter there.', "the user refused Enter", {"run commands"})
        elif CHATS.search(win.title + " " + win.exe) and (not f or f.role in TEXT_FIELDS) and not (
                f and re.search(r"search|find|address|url", f.name, re.I)):
            if "send" in self.instructions.limits:
                raise Miss("the user said not to send. Leave the draft in place without pressing Enter")
            self._ask(f'Can I send this?\nin "{win.title[:80]}"\n{(f.value if f else "")[:300]}',
                      "the user refused to send this", {"send"})

    @staticmethod
    def _is_command_line(scene: Scene) -> bool:
        f, win = scene.focused, scene.window
        exe = win.exe.lower() if win else ""
        return exe in CONSOLES or (exe == "explorer.exe" and bool(f) and f.role in ("edit", "combobox")
                                   and (win.cls == "#32770" or "address" in f.name.lower()))

    # --- actions --------------------------------------------------------------------------
    def _busy(self, scene: Scene) -> set[str]:
        return {c.name for c in scene.controls if len(c.name) < 24 and LOADS.fullmatch(c.name.strip())} - self._forever

    def _loaded(self) -> None:
        """While a page says that it is loading, its buttons are often still the old ones, and a click on them is lost."""
        self._waited = False
        busy = self._busy
        end = time.perf_counter() + (2 if self.hurry else 10)
        there = busy(self.eyes.scene())
        while there:
            if time.perf_counter() > end:
                self._forever |= there
                return
            self.hands.sleep(0.08)
            there = busy(self.eyes.scene())

    def _click(self, action: Action, button: str = "left", count: int = 1, again: bool = True) -> Result:
        self._ready()
        if not self._plan:
            self._loaded()
        a = action.target
        x, y, control, scene = self._place(a)
        label = control.name if control else ""
        want = action.target.name or ""
        if control and control.role == "text" and action.target.id is None and not action.target.point and len(norm(label)) > 3 * len(norm(want)) + 8:
            raise Miss(f'"{want}" is not a button here, only a word in the text "{label[:80]}". Do what that text says')
        if button == "left":
            self._keep_open(scene, [(x, y)])
            self._guard("click", label or want)
        self.steps.clicked = (scene.window, control)
        spot = (x, y, button, scene.signature())
        if spot == self._last_click:
            return Result("fail", "already clicked this and nothing changed since. Either it is already as it should be, or it takes something else")
        self._flash(control, x, y)
        (self.hands.move if self.hurry else self.hands.glide)(x, y)
        self.hands.sleep(0.03)  # let the hover highlight settle so it does not count as proof
        if again and control and not self._plan and not self.hurry and self._busy(self.eyes.scene()):
            return self._click(action, button, count, False)       # the page began to load just now, and what was to be clicked is still the old one
        picture = None if self._plan else self._picture(scene, (x, y))
        had = None if self._plan else self._copies()
        def send_click():
            if button == "left" and control and control.role in PRESSED and (COMMIT.search(label) or re.match(r"(?:save|finish|apply)\b", label, re.I)):
                if count != 1:
                    raise Miss("use a single click for a final action")
                self._commit(scene, control, near=a.near)
            if self._plan:
                self._plan.check_input(control)
            self.hands.click(x, y, button, count)
        if self._plan:
            # The plan watches all receipts together. Waiting here for an
            # unrelated screen change could miss the next event.
            send_click()
            return Result("weak", "awaiting the requested confirmation")
        result = self._react(scene, picture, send_click)
        if self._submitted and result.status == "ok" and control and COMMIT.search(label):
            self._only_asked(scene, control)
        if re.search(r"\b(?:copy|cut|copied)\b", label, re.I) and (got := self._what_was_copied(had)):
            result = Result("ok", f"copied {shown(got)}", proves=True)
        if button == "left" and count == 1 and result.status in ("ok", "weak") and (now := self._unticked(control, scene)):
            if again and now.rect != control.rect:       # the page was still moving, so the click went somewhere else
                return self._click(action, button, count, False)
            return Result("fail", f'{now.role} "{now.name[:50]}" is still {"off" if now.role == "checkbox" and "on" not in now.state.split() else "as it was"}, though {result.note}')
        if result.status == "fail" and control and control.role in TEXT_FIELDS and control.focused:
            result = Result("ok", "it already had focus")
        self._last_click = spot if result.status == "fail" else None
        if control and result.status == "ok":
            self._turns(control)
        if result.status != "fail":      # clicked by sight: look again before anything else
            by_sight = a.point is not None or a.role == "seen" or not control
            result.after = "picture" if by_sight and self.view else "list" if control and control.role == "shape" else ""
        if action.target.point and action.target.role != "dot" and not control and result.status != "ok":
            result.note += ". If you meant a small dot or pin there, write its colour: click orange dot x,y"
        self.marks = [m for m in self.marks if not (m.control and m.rect and m.rect[0] - 8 <= x < m.rect[2] + 8 and m.rect[1] - 8 <= y < m.rect[3] + 8)]
        if result.status == "fail" and control and control.role not in REACTIVE:
            # Clicking a game board or a typing area often only gives it the cursor.
            result = Result("weak", "clicked; nothing visible changed, but it may have the cursor now")
        if result.status == "weak" and control and control.role == "cell" and count == 1 and button == "left":
            # A cell is only the space around a link or a button, and that can be below the edge of the list.
            l, t, r, b = control.rect
            if again and not self._plan and (found := self._brought_up(scene, control)):
                return self._click(replace(action, target=Target(name=found.name, role=found.role)), button, count, False)
            inside = [c for c in scene.controls if c.role in ("button", "link", "checkbox") and l <= c.center[0] < r and t <= c.center[1] < b]
            result.note += (f'. Click what is in the cell instead: {inside[0].role} "{inside[0].name[:60]}"' if inside else
                            ". The cell itself may do nothing. If the row is cut off at the edge of the list, scroll until all of it can be seen, then click the link or button in it")
        return result

    def _brought_up(self, scene: Scene, cell: Control) -> Control | None:
        """The link or button with the name of this cell, which a list shows only once all of its row is in view."""
        same = lambda s: [c for c in s.controls if c.role in ("button", "link") and c.enabled and c.name and norm(c.name) == norm(cell.name)]
        x, y = cell.center
        pane = self._pane(scene, "down", (x, y))
        area = pane.rect if pane else scene.window.rect if scene.window else None
        if not cell.name or not area or same(scene) or y < (area[1] + 2 * area[3]) // 3 or self._at_end(pane, "down") or self._no_scroll("down"):
            return None
        self.hands.scroll(x, y, 0, -3)
        self.hands.sleep(0.2)
        found = same(self.eyes.scene())
        return found[0] if len(found) == 1 else None

    def _unticked(self, control: Control | None, before: Scene) -> Control | None:
        """The checkbox or radio button, if it is still as it was before the click. That something else on the page changed proves nothing."""
        if not control or control.role not in ("checkbox", "radio") or not control.state or control.role == "radio" and "selected" in control.state:
            return None
        end = time.perf_counter() + self.REACT
        while True:
            scene = self.eyes.scene()
            now = self._same_control(scene, control)
            if not now or now.state != control.state or not scene.window or not before.window or scene.window.hwnd != before.window.hwnd:
                return None
            if time.perf_counter() > end:
                return now
            self.hands.sleep(0.03)

    def form(self, most: int = 120) -> str:
        """Every field of the window with what it holds now, also those scrolled out of sight."""
        window = desktop.foreground()
        controls = self.eyes.whole(window) if window else []
        beside, out = labels(controls), []
        for c in controls:
            if c.role not in ("edit", "combobox", "spinner", "checkbox", "radio") or not c.name or re.match(r"address\b", c.name, re.I):
                continue
            ticks = c.role in ("checkbox", "radio")
            holds = ("on" if {"on", "selected"} & set(c.state.split()) else "off") if ticks else f'"{_flat(c.value)[:160]}"' if c.value else "empty"
            out.append(f'{c.role} "{_flat(c.name)[:100]}"' + (f' by "{beside[c.id]}"' if beside.get(c.id) else "") + f": {holds}")
        return "\n".join(out[:most])

    # --- showing the user -----------------------------------------------------------------
    def do_mark(self, a: Action) -> Result:
        """Point at something without touching it."""
        return self.do_draw(a)

    def do_draw(self, a: Action) -> Result:
        """Draw on top of the screen. Nothing underneath is touched."""
        if not self.overlay:
            return Result("fail", "drawing on the screen is turned off")
        control, rect, points = None, None, ()
        if a.shape == "path":
            points, scene = tuple(self._spot(p) for p in a.points), self.eyes.scene()
        elif a.shape in ("arrow", "line"):
            one, two = self._area(a.target), self._area(a.target2)
            scene = one[2] or two[2] or self.eyes.scene()
            middle = lambda r: ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
            points = (edge_point(one[1], middle(two[1])), edge_point(two[1], middle(one[1])))
        elif a.shape == "text":
            if a.target:
                control, rect, scene = self._area(a.target)
                points, control = (((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2),), None
            else:
                scene = self.eyes.scene()
                l, t, r, b = desktop.monitor_rect(*(scene.window.rect[:2] if scene.window else desktop.cursor()))
                points = (((l + r) / 2, t + (b - t) * 0.4),)
            scene, rect = scene or self.eyes.scene(), None
        elif a.target2:                  # an area, from one corner to the other
            one, two = self._area(a.target)[1], self._area(a.target2)[1]
            rect, scene = (min(one[0], two[0]), min(one[1], two[1]), max(one[2], two[2]), max(one[3], two[3])), self.eyes.scene()
        elif a.target.point and a.shape == "circle":
            x, y, control, scene = self._place(a.target)
            rect = control.rect if control else (x - 26, y - 26, x + 26, y + 26)
        else:
            control, rect, scene = self._area(a.target)
            scene = scene or self.eyes.scene()
            if not control and rect[2] - rect[0] < 4:
                rect = (rect[0] - 26, rect[1] - 26, rect[2] + 26, rect[3] + 26)
        window = scene.window
        if points and a.shape != "text":
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            rect = (round(min(xs)), round(min(ys)), round(max(xs)) + 1, round(max(ys)) + 1)
        elif a.shape == "text":
            rect = (round(points[0][0]), round(points[0][1]), round(points[0][0]) + 1, round(points[0][1]) + 1)
        self._drawn += 1
        self.marks.append(Mark(a.text, window.hwnd if window else 0, control, rect, desktop.frame_rect(window.hwnd)[:2] if window else (0, 0),
                               a.shape or "circle", a.colour or "orange", a.size, points, rect, self._drawn))
        self._marked_at = time.perf_counter()
        keys.left_down(), keys.esc_down()        # forget clicks and Esc from before the mark
        self._draw_marks()
        if a.verb == "mark":
            return Result("ok", f'marked {control.role} "{control.name[:50]}"' if control else f"marked the spot {rect[0] + 26},{rect[1] + 26}")
        return Result("ok", f"drew {a.shape}" + (f' on {control.role} "{control.name[:50]}"' if control else ""))

    def note(self, text: str, colour: str = "", size: float = 1.0) -> None:
        """Words on the screen while a task goes on. It touches nothing that the task is using, so any thread may call it."""
        front = desktop.foreground()
        corner = desktop.frame_rect(front)[:2] if front else (0, 0)
        l, t, r, b = desktop.monitor_rect(*(corner if front else desktop.cursor()))
        x, y = (l + r) // 2, round(t + (b - t) * 0.3)
        spot = (x, y, x + 1, y + 1)
        self._drawn += 1
        # A new list, because the other thread may be going through the old one. Only the last note stays, so that they do not lie on each other.
        self.marks[:] = [m for m in self.marks if not m.aside] + [
            Mark(text, front, None, spot, corner, "text", colour or "orange", size, ((x, y),), spot, self._drawn, aside=True)]
        self._marked_at = time.perf_counter()
        self._draw_marks()

    def do_erase(self, a: Action) -> Result:
        self.clear_marks()
        return Result("ok", "took the drawings off the screen")

    def _seen(self, name: str) -> desktop.Rect:
        """Something that is only visible in a picture. A separate, short question gives a far better position."""
        found = self.locate(name) if self.locate else None
        if not found:
            raise Miss(f'"{name}" cannot be seen in this window')
        return found

    def _spot(self, point: tuple[float, float]) -> tuple[int, int]:
        if not self.view:
            raise Unseen("no screenshot was shown, so x,y means nothing. Here is one")
        return self.view.to_screen(*point)

    def _area(self, target: Target) -> tuple[Control | None, desktop.Rect, Scene | None]:
        """What a target covers. A position is just that position, without snapping to a control."""
        if target.role == "seen":
            return None, self._seen(target.name), None
        if target.name and target.role != "dot" and self.locate and not self._match_name(self.eyes.scene(), target):
            return None, self._seen(target.name), None       # not a control, but it may be part of a picture
        if target.role == "dot":
            x, y = self._dot(target)
            return None, (x - 8, y - 8, x + 8, y + 8), None
        if target.point:
            x, y = self._spot(target.point)
            return None, (x, y, x, y), None
        control, scene = self.find(target)
        self._clickable(control, scene)  # do not draw on something that another window covers
        return control, control.rect, scene

    def drawings(self) -> str:
        """What the user sees drawn right now, for the model."""
        return "; ".join(f"{m.colour} {m.shape}" + (f' on "{m.control.name[:40]}"' if m.control else "") + (f' with the words "{m.text[:60]}"' if m.text else "")
                         for m in self.marks)

    def _draw_marks(self) -> None:
        if self.overlay:
            self.overlay.marks([self._drawing(m) for m in self.marks if m.rect])

    @staticmethod
    def _drawing(m: Mark) -> Drawing:
        dx, dy = (m.rect[0] - m.first[0], m.rect[1] - m.first[1])
        return Drawing(m.shape, None if m.points else tuple(m.rect), [(x + dx, y + dy) for x, y in m.points], m.text, m.colour, m.size, m.id)

    def clear_marks(self) -> None:
        self.marks.clear()
        self._draw_marks()

    def follow_marks(self) -> bool:
        """Call a few times a second while marks are up. Reads the marked window on this PC only.

        False once there is nothing left to show: the user clicked it, its window closed, or time ran out.
        """
        if not self.marks:
            return False
        clicked = keys.left_down()
        x, y = desktop.cursor()
        if time.perf_counter() - self._marked_at > self.MARK_SECONDS or keys.esc_down():
            self.marks.clear()
        for m in list(self.marks):
            if clicked and m.control and m.rect and m.rect[0] - 8 <= x < m.rect[2] + 8 and m.rect[1] - 8 <= y < m.rect[3] + 8:
                self.marks.remove(m)
            elif m.hwnd and not desktop.exists(m.hwnd):
                self.marks.remove(m)
        scenes: dict[int, Scene] = {}
        front = desktop.foreground()
        front_pid = desktop.pid_of(front) if front else 0
        for m in self.marks:
            if front_pid not in desktop.OWN_PIDS and front_pid != desktop.pid_of(m.hwnd) or desktop.minimized(m.hwnd):
                m.rect = None  # another app is in front: do not draw over it
                continue
            if m.control is None:
                l, t = desktop.frame_rect(m.hwnd)[:2]
                dx, dy = l - m.home[0], t - m.home[1]
                m.rect = (m.first[0] + dx, m.first[1] + dy, m.first[2] + dx, m.first[3] + dy)
                continue
            scene = scenes.get(m.hwnd) or scenes.setdefault(m.hwnd, self.eyes.scene(hwnd=m.hwnd))
            if scene.readable:
                now = self._same_control(scene, m.control)
                m.rect = now.rect if now else None
        self._draw_marks()
        return bool(self.marks)

    def _flash(self, control: Control | None, x: int, y: int) -> None:
        """A small blue ripple where ZeroDive is about to click, so the user can follow along."""
        if self.overlay:
            self.overlay.flash(control.rect if control else (x - 18, y - 18, x + 18, y + 18))

    def _in_training(self) -> bool:
        """An aim trainer is in front and holds the pointer. Nothing can be clicked there: a click is a shot."""
        front = desktop.foreground()
        return bool(front) and desktop.exe_of(desktop.pid_of(front)).lower() in TRAINERS and desktop.pointer_hidden()

    def do_click(self, a: Action) -> Result:
        if self._in_training():
            if getattr(self, "_plan", None):
                raise Miss("leave the local plan before using game controls")
            if re.search(r"\b(?:exit|quit|leave|back|menu|settings|options|restart|retry|again|next|home|close)\b", a.target.name or "", re.I):
                return Result("fail", "a training is open and holds the pointer, so no button can be clicked. press Escape first: that brings its menu and the pointer back", look=True)
            return self.do_aim(Action("aim", words=("auto",), raw="aim"))
        if a.more:
            return self._click_each(a)
        return repeat.press(self, a) if a.until else self._click(a)

    def _shape_if_one(self, name: str) -> tuple[Control, Scene] | None:
        try:
            return self._shape_named(name)
        except Unseen:
            return None

    @staticmethod
    def _no_shape(name: str):
        raise Miss(f'"{name}" is not the name of a coloured shape, such as "blue circle"')

    def _click_each(self, a: Action) -> Result:
        """Several clicks in a row. Every place is taken down before the first click, because a game may hide the rest after it."""
        self._ready()
        self._last_click = None
        places = [self._place(t) if t.point else None for t in (a.target, *a.more)]
        found = [p[2:] if p else self.find(t) for p, t in zip(places, (a.target, *a.more))]
        things, scene = [c or Control(0, "place", f"{p[0]},{p[1]}", (p[0] - 18, p[1] - 18, p[0] + 18, p[1] + 18)) for (c, _), p in zip(found, places)], found[-1][1]
        for c in things:
            if c.role in PRESSED and COMMIT.search(c.name):
                raise Miss("a final action needs its own step and verification")
            self._guard("click", c.name)
        if not any(places):                      # finding one of them may have scrolled the page, and then the others are not where they were
            now = [self._same_control(scene, c) for c in things]
            if not all(now):
                for n, t in enumerate((a.target, *a.more)):
                    result = self._click(Action("click", target=t, raw=a.raw))
                    if not result.go_on:
                        result.note = f"clicked {n} of {len(things)}; then {result.note}"
                        return result
                result.note = f"clicked {len(things)} one after the other; {result.note}"
                return result
            things = now
        spots = [p[:2] if p else self._clickable(c, scene) for c, p in zip(things, places)]
        self._keep_open(scene, spots)
        self._turned = 0
        told, few = [], len(things) <= 4         # of a few it is worth telling what each one showed, such as two cards that turn over
        home = scene.window.rect if scene.window else None
        reacted, result = 0, Result("fail")
        clicked: dict[tuple, np.ndarray] = {}
        for n, (c, (x, y)) in enumerate(zip(things, spots)):
            near = (x - 24, y - 24, x + 24, y + 24)
            if (x, y) in clicked:            # the same once more: only while it is still there, for something else may have taken its place
                there = self._same_control(self.eyes.scene(), c) if c.role != "place" else None
                if there.rect != c.rect if there else c.role != "place" or changed_fraction(clicked[x, y], self.eyes.screen.crop(near)[0].astype("int16")) > 0.08:
                    return Result("weak", f"clicked {n} of {len(things)}; then something else was there, so the rest was not done", after="list")
            else:
                clicked[x, y] = self.eyes.screen.crop(near)[0].astype("int16")
            while True:                          # the user may only be moving the mouse: wait, then click this same one
                sent = self.hands.sent
                try:
                    self._ready()
                    if scene.window and desktop.frame_rect(scene.window.hwnd) != home:
                        raise Miss(f"the window moved after {n} of {len(things)} clicks")
                    self._flash(c, x, y)
                    self.hands.glide(x, y, 0.08)
                    self.hands.sleep(0.02)
                    if n == len(things) - 1:
                        now = self.eyes.scene()
                        result = self._react(now, self._picture(now, (x, y)), lambda: self.hands.click(x, y))
                        self._turns(c)
                        if few and self._turned:
                            result.after = "list"        # they may turn back in a moment, so the next line has to wait
                        break
                    was = self.eyes.screen.crop(near)[0].astype("int16")
                    old = self.eyes.scene() if few else None
                    self.hands.click(x, y)
                    end, changed = time.perf_counter() + 0.4, False
                    while not changed and time.perf_counter() < end:
                        self.hands.sleep(0.01)
                        changed = changed_fraction(was, self.eyes.screen.crop(near)[0].astype("int16")) > 0.02
                    if changed:
                        reacted += 1
                        if few:
                            told.append(self._news(old))
                            self._turns(c)
                    elif reacted == n and n > 1:
                        return Result("fail", f'"{c.name}" did not react, though the {n} before it did. Look at the screen before you go on')
                    break
                except Interrupted:
                    if self.hands.meddled or self.hands.sent != sent:
                        raise
        what = f"clicked {len(things)} one after the other"
        showed = [t for t in told if t]
        return Result("weak" if result.status == "fail" and reacted else result.status, f"{what}; " + ("; then ".join(showed) + "; then " if showed else "") + result.note,
                      after=result.after)

    def _turns(self, c: Control) -> None:
        """Did this button turn into another one? A card does, and lies face down again a moment later."""
        if c.role != "button" or not c.name:
            return
        now = next((n for n in self.eyes.scene().controls if n.role == c.role and n.rect == c.rect), None)
        if now and now.name and now.name != c.name:
            self._showed[c.rect] = c.name, now.name
            self._turned += 1

    def _add_showed(self, scene: Scene) -> None:
        for c in scene.controls:
            was = self._showed.get(c.rect)
            if was and c.role == "button" and c.name == was[0]:
                c.state = (c.state + f' showed "{was[1][:60]}"').strip()
        if self._showed and not any(c.rect in self._showed for c in scene.controls):
            self._showed.clear()         # another page
        self.twins = ""
        down = {self._showed[c.rect][0] for c in scene.controls if c.rect in self._showed}      # how such a card is called while it lies face down
        cards = [c for c in scene.controls if c.role == "button" and c.name in down]
        if len(cards) > 1 and any(c.rect in self._showed for c in cards):
            same: dict[str, list[Control]] = {}
            for c in cards:
                if c.rect in self._showed:
                    same.setdefault(self._showed[c.rect][1], []).append(c)
            alike = [f'{" and ".join(f"#{c.id}" for c in cs)} both showed "{name[:40]}"' for name, cs in same.items() if len(cs) == 2]
            fresh = [f"#{c.id}" for c in cards if c.rect not in self._showed]
            self.twins = ("; ".join(alike) or "No two of the cards seen so far are alike") + (". Not turned over yet: " + " ".join(fresh) if fresh else "")

    def _news(self, old: Scene) -> str:
        """What the last click brought, in words, as soon as the program tells."""
        end = time.perf_counter() + 0.25
        while time.perf_counter() < end:
            now = self.eyes.scene()
            if now.readable and self._still(now) != self._still(old):
                return self._difference(old, now)
            self.hands.sleep(0.015)
        return ""

    def do_hover(self, a: Action) -> Result:
        """Only move the mouse there."""
        if a.target.role == "by":
            x, y = desktop.cursor()
            dx, dy = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[a.target.name]
            l, t, wide, high = desktop.virtual_screen()
            x, y = min(max(x + dx * a.amount, l), l + wide - 1), min(max(y + dy * a.amount, t), t + high - 1)
            self.hands.glide(x, y)
            return Result("ok", f"the mouse is at {x},{y} on the screen")
        x, y, control, before = self._place(a.target)
        self.hands.glide(x, y, 2.5 if a.amount else 0.25)
        if a.target.role == "place":
            return Result("ok", f"the mouse is {'on the taskbar' if a.target.name == 'taskbar' else 'at the ' + a.target.name + ' of the screen'}")
        if a.target.role in _CORNER:
            return Result("ok", f'the mouse is on the {a.target.role} button of "{a.target.name}"')
        where = f'the mouse is on {control.role} "{control.name[:50]}"' if control else "the mouse is there"
        old, end = {c.name for c in before.controls}, time.perf_counter() + 0.8         # a tooltip takes about half a second
        while time.perf_counter() < end:
            self.hands.sleep(0.05)
            new = [c.name for c in self.eyes.scene().controls if c.name and c.name not in old and _timeless(c.name) != "<time>"]
            if new:
                where += "; now it shows " + ", ".join(f'"{n[:80]}"' for n in dict.fromkeys(new[:5]))
                break
        return Result("ok", where)

    def do_doubleclick(self, a: Action) -> Result:
        return self._click(a, count=2)

    def do_rightclick(self, a: Action) -> Result:
        return self._click(a, button="right")

    def _put_cursor(self, control: Control | None, x: int, y: int, scene: Scene) -> Control | None:
        """Click a field. Returns the other text field that kept the cursor, if the click did not arrive: the list of earlier entries that a
        browser opens under a field lies over the next one, and takes the click."""
        for _ in range(2):
            if control and scene.window:
                top = desktop.root_at(x, y)
                if top not in (scene.window.hwnd, control.hwnd) and top in desktop.popups(scene.window):
                    if self._plan:
                        raise Miss("the field is covered by a popup")
                    self.hands.press("esc")
                    self.hands.sleep(0.05)
            if self._plan:
                self._plan.check_input(control)
            self.hands.click(x, y)
            self.hands.sleep(0.05)
            if not (control and control.key and control.role in ("edit", "combobox", "spinner")):
                return None
            end = time.perf_counter() + 0.4
            while True:
                at = self.eyes.scene().focused
                # Some programs report a part of the field, or nothing. Only another field is a reason not to type.
                inside = at and control.rect[0] <= at.center[0] < control.rect[2] and control.rect[1] <= at.center[1] < control.rect[3]
                if not at or at.key == control.key or inside or at.role not in ("edit", "combobox", "spinner"):
                    return None
                if time.perf_counter() > end:
                    break
                self.hands.sleep(0.03)
        return at

    def do_type(self, a: Action) -> Result:
        self._ready()
        self._own_words = [*self._own_words[-9:], norm(a.text)] if len(norm(a.text)) > 2 else self._own_words
        self._last_click = None
        if a.target:
            x, y, control, scene = self._place(a.target)
            if control and (reason := self.instructions.blocked_label(control.name)):
                raise Miss(reason)
            self._flash(control, x, y)
            if not (control and control.focused) and (other := self._put_cursor(control, x, y, scene)):
                return Result("fail", f'nothing typed: the cursor stayed in "{other.name[:40]}" and did not go to "{control.name[:40]}"')
            if control and control.role in ("edit", "combobox", "spinner"):
                now = self.eyes.scene()
                field = next((c for c in now.controls if c.key == control.key and c.key), None)
                if field and field.value:
                    if not field.focused:
                        return Result("fail", f'could not put the cursor in "{control.name}"')
                    if self._plan:
                        self._plan.check_input(field, focused=True)
                    self.hands.press(keys.SELECT_ALL)  # a one-line field gets replaced, like retyping it by hand
        before = self.eyes.scene()
        if before.focused and (reason := self.instructions.blocked_label(before.focused.name)):
            raise Miss(reason)
        if not a.target and re.fullmatch(r"https?://\S+\n", a.text) and not (before.focused and before.focused.role in TEXT_FIELDS and before.focused.role != "document"):
            return self._open_url(a.text.strip())    # no address bar has the cursor, so the page would get the keys
        if before.focused and before.focused.role in NOT_TEXT:
            # Typing now could press that button (a space is a click).
            return Result("fail", f'nothing typed: the cursor is on {before.focused.role} "{before.focused.name[:40]}", not in a text field')
        if self._is_command_line(before):
            self._ask(f'{_may_run(a.text)}\nin "{before.window.title[:80] if before.window else "?"}"\n{a.text[:600]}',
                      "the user refused typing a command", {"run commands"})
            self._command_ok = True
        picture = self._picture(before)
        self.watch.typing_in = desktop.foreground()
        app = before.window.exe.lower() if before.window else ""
        body = a.text.rstrip("\n")
        want, got, f = _flat(body), "", None
        # A web page says its own address where a text field says its text.
        page = lambda c: c.role == "document" and bool(re.match(r"[a-z][a-z-]*:", c.value or "", re.I))
        unseen = not (before.focused and before.focused.role in TEXT_FIELDS and not page(before.focused))
        strict = not unseen and before.focused.role != "document"
        if a.target and control and control.role in TEXT_FIELDS:
            if (not before.focused or control.key and before.focused.key != control.key
                    or not self._in_scope(before, before.focused, a.target.near)):
                return Result("fail", "the selected field changed before typing")

        def accepted(value: str) -> bool:
            if not strict:
                return bool(want and want in _flat(value))
            if masked(value) or self._shows(replace(before.focused, value=value), want):
                return True
            # Untargeted typing can insert into existing text at the cursor.
            # Check that removing precisely the new text restores the old field.
            prior = before.focused.value
            if a.target or not prior or not body or len(value) != len(prior) + len(body):
                return False
            i = next((j for j, (p, q) in enumerate(zip(prior, value)) if p != q), len(prior))
            return value == prior[:i] + body + prior[i:]

        def same_field(scene: Scene, field: Control | None) -> bool:
            original = before.focused
            return bool(scene.readable and field and field.role == original.role
                        and (not before.window or scene.window and scene.window.hwnd == before.window.hwnd)
                        and (field.key == original.key if original.key else (field.name, field.rect) == (original.name, original.rect))
                        and (not a.target or self._in_scope(scene, field, a.target.near)))
        if not unseen and before.window:
            self.steps.field = Field(before.window, before.focused, before.focused.value)
        # A date or a time is several small fields, and the cursor goes from one to the next while typing.
        parts = [int(n) for n in re.findall(r"\d+", body)] if before.focused and before.focused.role == "spinner" and re.fullmatch(r"[\d\s/.:,-]+", body) else []
        field_check = None
        if body and strict and a.target and not parts and not masked(before.focused.value):
            field_check = self._remember_field(before, before.focused, a.target.near, want)
        for attempt in range(2):
            if not body:
                break
            if self._plan:
                self._plan.check_input(control, focused=True)
            if self.hands.insert(body):
                pass
            elif not unseen:
                self.hands.type(body, slow=app in self.slow_apps)
            else:
                self.hands.type_keys(body)  # not a text field that we can see
            end = time.perf_counter() + (0.3 if unseen else 1.0)
            while time.perf_counter() < end:
                self.hands.sleep(0.03)
                after = self.eyes.scene()
                f = after.focused
                # TextEdit may report the updated document before it reports
                # focus again. Verify only the original field in the same window.
                if (MAC and f is None and not unseen and before.focused.key and before.window
                        and after.window and after.window.hwnd == before.window.hwnd):
                    f = next((c for c in after.controls if c.key == before.focused.key and c.role == before.focused.role
                              and want and want in _flat(c.value)), None)
                if parts and (held := self._parts(before.focused, after)) and [n for _, n in held[:len(parts)]] == parts:
                    return Result("ok", "typed; it now reads " + ", ".join(f'{name} {n}' for name, n in held))
                if strict and not parts and f and not same_field(after, f):
                    return Result("fail", "the field changed while typing. Check the original field before continuing")
                got = f.value if f and not page(f) else ""
                if self.steps.field and f and f.key == before.focused.key:
                    self.steps.field.after = f.value
                if got and accepted(got) and not (parts and f.key != before.focused.key):
                    break
            if parts and f and f.key != before.focused.key:      # the cursor went on to the next part by itself, so its value says nothing
                held = self._parts(before.focused, self.eyes.scene())
                return Result("fail", "typed, but it now reads " + ", ".join(f"{name} {'empty' if n is None else n}" for name, n in held)
                              + ". Click its first part, then type all of it in the order of the parts")
            if not got or accepted(got) or app in self.slow_apps or self._part(_flat(got), want):
                break
            if self._plan or strict and (not a.target or not want.startswith(_flat(got))):
                break  # never erase an unexpected value or duplicate a submission
            self.slow_apps.add(app)  # this app loses fast keystrokes
            if f.role != "edit":
                break                # a whole document: do not wipe it to try again
            self.hands.press(keys.SELECT_ALL)
        if body and strict and not got:
            return Result("fail", "the field did not show the typed value. Check it before continuing")
        if body and got and not accepted(got) and not strict and self._part(_flat(got), want):
            return Result("weak", f'typed; the field shows only the last part of it now: "{_flat(got)[-60:]}". Do not type it again')
        if body and got and not accepted(got):
            return Result("fail", f'typed, but the field reads "{_flat(got)[-80:]}". If that is the same in another format, type it exactly as the field shows it')
        if body != a.text:           # the text is proven, now the Enter at the end
            if body and strict:
                current = self.eyes.scene()
                if not same_field(current, current.focused) or not accepted(current.focused.value):
                    return Result("fail", "the field changed before Enter, so nothing was submitted")
            else:
                current = self.eyes.scene()
            self._guard_enter(current)
            picture = self._picture(current)
            def enter():
                now = self.eyes.scene()
                if body and strict and (not same_field(now, now.focused) or not accepted(now.focused.value)):
                    raise Miss("the field changed before Enter")
                self._check_fields(now)
                self.hands.type(a.text[len(body):])
                if field_check:
                    self.checks.pop(field_check, None)
                    self._fields.pop(field_check[1], None)
            return self._react(current, picture, enter, 1.5)
        if masked(got) and _flat(got) != want:
            if field_check:                  # empty before, so only now is it known to hide its text
                self.checks.pop(field_check, None)
                self._fields.pop(field_check[1], None)
            return Result("weak", "typed; this field hides its text, so it could not be read back")
        if got:
            if field_check:
                self.checks.pop(field_check, None)
            return Result("ok", f'{f.role} "{f.name[:40]}" contains the text')
        if picture.changed():
            return Result("weak", "typed, but this app does not let me read the field back")
        if done := self._detail(self.eyes.scene(), picture):
            return done
        if unseen and not any(c.role in TEXT_FIELDS for c in before.controls):
            return Result("weak", "keys sent, but this window shows no text field and nothing visible changed; check before typing again")
        return Result("fail", "typed, but nothing appeared; no text field has the cursor")

    @staticmethod
    def _parts(first: Control, scene: Scene) -> list[tuple[str, int | None]]:
        """The parts of a date or time field from this one on, each with its number."""
        row = [c for c in scene.controls if c.role == "spinner"]
        at = next((n for n, c in enumerate(row) if c.key and c.key == first.key), None)
        if at is None:
            return []
        # They stand side by side, and their names end alike: "Month Start date", "Day Start date".
        ends = lambda name: name.split(" ", 1)[1:]
        same = [c for c in row[at:at + 7] if abs(c.center[1] - row[at].center[1]) < 8 and ends(c.name) == ends(row[at].name)]
        return [(c.name.split(" ", 1)[0], int(c.value) if re.fullmatch(r"\d+", c.value or "") and int(c.value) else None) for c in same]

    @staticmethod
    def _part(got: str, want: str) -> bool:
        """The field shows a later piece of the text: it empties itself after each word, or tells only its last line. Nothing was lost."""
        return bool(got) and got in want and not want.startswith(got)

    def do_press(self, a: Action) -> Result:
        way = {"pageup": "up", "pgup": "up", "ctrl+home": "up", "cmd+up": "up",
               "pagedown": "down", "pgdn": "down", "ctrl+end": "down", "cmd+down": "down"}.get(re.sub(r"[\s_]", "", a.text.lower()), "")
        if no := self._no_scroll(way):
            return no
        self._ready()
        self._last_click = None
        before = self.eyes.scene()
        combo = a.text.lower()
        f = before.focused
        if combo.split("+")[-1] in ("enter", "return"):
            self._guard_enter(before)
        elif combo == "space" and f and f.role in ("button", "link", "menuitem"):
            self._guard("press", f.name)
        if self._ends_something(combo, f, before.window):
            self._ask(f'Can I press {a.text}?\nin "{before.window.title[:80] if before.window else "?"}"',
                      f"the user refused {a.text}", {"delete"} if re.search("delete|backspace", combo) else set())
        picture = self._picture(before)

        def go():
            if combo.split("+")[-1] in ("enter", "return", "space") and f:
                if f.role in ("button", "link", "menuitem") and COMMIT.search(f.name):
                    if a.amount != 1:
                        raise Miss("use one press for a final action")
                    self._commit(before, f, keyboard=True)
                elif combo != "space" and self._fields:
                    self._check_fields(self.eyes.scene())
            for _ in range(a.amount):
                self.hands.press(a.text)
                self.hands.sleep(0.01)
        if self._plan:                       # a program looks for the result itself
            self._plan.approve()
            go()
            return Result("weak", "key sent")
        copies, had = combo.replace(" ", "") in ("ctrl+c", "ctrl+x", "cmd+c", "cmd+x", "ctrl+insert", "ctrl+shift+c"), self._copies()
        if copies:
            go()
            got = self._what_was_copied(had, 0.8)
            if got is not None:
                return Result("ok", f"copied {shown(got)}" if got else "copied, but no text: a file or a picture", proves=True)
            if not before.window or before.window.exe.lower() not in CONSOLES:
                return Result("fail", 'nothing was copied, because nothing is selected. Select it first, such as select "the words" or select #4')
            return Result("weak", "key sent; nothing was copied")
        result = self._react(before, picture, go)
        if result.status == "fail":  # Escape, Ctrl+C or End often change nothing; "done" still needs proof
            return Result("weak", "key sent, nothing visible changed")
        return result

    @staticmethod
    def _ends_something(combo: str, f: Control | None, win) -> bool:
        """Keys that close a program, lock the computer or delete a file."""
        if MAC:
            parts = {{"command": "cmd", "win": "cmd", "meta": "cmd", "del": "delete", "backspace": "delete"}.get(p.strip(), p.strip()) for p in combo.split("+")}
            return parts in ({"cmd", "q"}, {"ctrl", "cmd", "q"}, {"cmd", "shift", "q"}) or {"cmd", "delete"} <= parts and bool(win) and win.exe == "Finder"
        return combo in ("alt+f4", "win+l") or combo in ("delete", "shift+delete") and bool(f) and f.role in ("listitem", "treeitem", "cell")

    def _no_scroll(self, way: str) -> Result | None:
        if way in self.allowed.barred:
            return Result("fail", f"not done: the user told you not to scroll {way}. Do the task from what is on the screen, or tell them why it needs that")
        return None

    def do_scroll(self, a: Action) -> Result:
        if no := self._no_scroll(a.text):
            return no
        self._ready()
        self._last_click = None
        if a.target:
            x, y, _, scene = self._place(a.target)
            pane = self._pane(scene, a.text, (x, y))
        else:
            scene = self.eyes.scene()
            l, t, r, b = scene.window.rect if scene.window else (0, 0, 800, 600)
            x, y = (l + r) // 2, (t + b) // 2
            pane = self._pane(scene, a.text)
            if pane and not (pane.rect[0] <= x < pane.rect[2] and pane.rect[1] <= y < pane.rect[3]):
                l, t, r, b = pane.rect       # the wheel turns what is under the pointer, and the middle of the window does not scroll
                x, y = (l + r) // 2, (t + b) // 2
            elif not pane and a.words:
                x, y = self._column(scene, a.text) or (x, y)
        if a.words:
            return self._scroll_far(a, x, y, scene, pane)
        self.hands.move(x, y)
        self.hands.sleep(0.03)
        picture = self._picture(scene)
        n = a.amount
        dx, dy = {"up": (0, n), "down": (0, -n), "left": (-n, 0), "right": (n, 0)}[a.text]
        result = self._react(scene, picture, lambda: self.hands.scroll(x, y, dx, dy))
        if result.status == "fail" and not a.target and not pane and (spot := self._column(scene, a.text)):
            x, y = spot                  # nothing scrolls in the middle, but there is more of something at the side
            result = self._react(scene, picture, lambda: self.hands.scroll(x, y, dx, dy))
        if result.status == "weak":
            self._stuck = 0
            return Result("ok", "scrolled")
        if result.status == "fail":
            self._stuck += 1
            hint = (". Do not scroll here again: what you look for may only come up after another choice on this page, such as a box that has to be ticked first" if self._stuck > 1 else "")
            if self._at_end(pane, a.text):
                return Result("fail", f"nothing moved: it cannot go further {a.text}{hint}")
            return Result("fail", f"nothing moved; probably at the end, or not scrollable {a.text}{hint}")
        self._stuck = 0
        return result

    _stuck = 0               # scrolls in a row that moved nothing

    @staticmethod
    def _pane(scene: Scene, way: str, at: tuple[int, int] | None = None) -> Pane | None:
        """The largest part of the window that scrolls that way, or the smallest one around a point."""
        size = lambda p: (p.rect[2] - p.rect[0]) * (p.rect[3] - p.rect[1])
        panes = [p for p in scene.panes if ("h" if way in ("left", "right") else "v") in p.ways]
        if at:
            return min((p for p in panes if p.rect[0] <= at[0] < p.rect[2] and p.rect[1] <= at[1] < p.rect[3]), key=size, default=None)
        return max(panes, key=size, default=None)

    @staticmethod
    def _at_end(pane: Pane | None, way: str) -> bool | None:
        """None: the program does not tell."""
        far = None if not pane else pane.across if way in ("left", "right") else pane.down
        if far is None or far < 0:
            return None
        return far <= 0.1 if way in ("up", "left") else far >= 99.9

    @staticmethod
    def _says(controls, words: str) -> list[Control]:
        """The controls with these words, without the large ones around them."""
        want = re.compile(rf"(?<!\w){re.escape(norm(words))}(?!\w)")
        return [c for c in controls if c.role not in ("document", "group", "custom", "list", "table", "grid", "tree") and want.search(norm(c.name))]

    def _in_view(self, controls, words: str, area) -> list[Control]:
        """Those of which enough can be seen in the area, the smallest first."""
        out = [c for c in self._says(controls, words) if min(c.rect[2], area[2]) > max(c.rect[0], area[0])
               and min(c.rect[3], area[3]) - max(c.rect[1], area[1]) >= min(c.rect[3] - c.rect[1], 24)]
        return sorted(out, key=lambda c: (c.rect[2] - c.rect[0]) * (c.rect[3] - c.rect[1]))

    def _out_of_sight(self, scene: Scene) -> list[Control]:
        """Many programs, browsers too, also tell where the things are that one would have to scroll to. A Mac does not."""
        if MAC or not scene.window:
            return []
        return [c for c in self.eyes.whole(scene.window.hwnd) if c.name and c.rect[3] - c.rect[1] > 1 and c.rect[2] - c.rect[0] > 1]

    def _column(self, scene: Scene, way: str) -> tuple[int, int] | None:
        """Where the wheel has to turn when no part of the window says that it scrolls: over what goes on outside the window."""
        if way not in ("up", "down") or not scene.window:
            return None
        l, t, r, b = scene.window.rect
        beyond = sorted((c.rect[0] + c.rect[2]) // 2 for c in self._out_of_sight(scene) if (c.rect[3] < t if way == "up" else c.rect[1] > b))
        x = beyond[len(beyond) // 2] if beyond else l
        return (x, (t + b) // 2) if l < x < r else None

    def _far_off(self, words: str, scene: Scene, area, way: str) -> tuple[int, int] | None:
        """How many pixels further down the words are (up: less than 0), and in the middle of which column."""
        middle = (area[1] + area[3]) // 2
        found = [((c.rect[1] + c.rect[3]) // 2 - middle, (c.rect[0] + c.rect[2]) // 2) for c in self._says(self._out_of_sight(scene), words)]
        found = [(far, x) for far, x in found if area[0] <= x < area[2] and (not way or (far < 0) == (way == "up"))]
        return min(found, key=lambda f: abs(f[0]), default=None)

    FAR = 25                 # seconds: some pages never end

    def _scroll_far(self, a: Action, x: int, y: int, scene: Scene, pane: Pane | None) -> Result:
        """Scroll until some words are in view or to the end, and look after each step, without asking the model."""
        words = a.words[1] if a.words[0] == "to" else ""
        area = pane.rect if pane else scene.window.rect if scene.window else (0, 0, 800, 600)
        if words and (see := self._in_view(scene.controls, words, area)):
            return Result("ok", f'{see[0].role} "{see[0].name[:60]}" is already in view')
        if words and tells_nothing(scene):
            return Result("fail", "this window does not tell its words, so they cannot be looked for. Scroll some steps and look at the picture")
        flat = a.text in ("left", "right")
        notch = 100 * desktop.scale()
        off = self._far_off(words, scene, area, a.text) if words and not flat else None
        if off and not a.target:
            x = off[1]                       # what has to move is the column that the words are in
        page = max(1, min(round(0.7 * (area[2] - area[0] if flat else area[3] - area[1]) / notch), 12))     # a part of the last view stays in sight
        end, moved, still = time.perf_counter() + self.FAR, False, 0
        while time.perf_counter() < end:
            way = a.text or ("up" if off and off[0] < 0 else "down")
            if no := self._no_scroll(way):
                return no
            steps = max(1, min(round(abs(off[0]) / notch), 60)) if off else page if words else 4 * page
            dx, dy = {"up": (0, steps), "down": (0, -steps), "left": (-steps, 0), "right": (steps, 0)}[way]
            edge = {"up": "top", "down": "bottom"}.get(way, f"{way} end")
            self._ready()
            before, was = self.eyes.screen.thumb(area), pane
            self.hands.scroll(x, y, dx, dy)
            now = self._come_to_rest(area)
            scene, see = self._after_scroll(words, area)
            if see:
                return Result("ok", f'{see[0].role} "{see[0].name[:60]}" is in view now')
            pane = self._pane(scene, way, (x, y))
            went = changed_fraction(before, now) > 0.002 or bool(was and pane) and (was.down, was.across) != (pane.down, pane.across)
            moved, still = moved or went, 0 if went else still + 1
            if off:
                off = self._far_off(words, scene, area, a.text)
            if self._at_end(pane, way):
                self.hands.sleep(self.LAG)       # a page may load more when it gets there
                pane = self._pane(self.eyes.scene(), way, (x, y))
                if self._at_end(pane, way):
                    break
            elif still > 1:
                break
        else:
            return Result("fail", f"scrolled {way} for {self.FAR} seconds, and " + (f'"{words[:60]}" did not come' if words else "there is still more"))
        if words:
            return Result("fail", f'"{words[:60]}" did not come into view on the way {way}, and that is the {edge}')
        if not moved and not self._at_end(pane, way):
            return Result("fail", f"nothing moved; probably at the end, or not scrollable {way}")
        return Result("ok", f"at the {edge} now" if moved else f"it was at the {edge} already")

    LAG = 0.6                # seconds that Chrome's list of controls may be behind its picture after scrolling

    def _after_scroll(self, words: str, area) -> tuple[Scene, list[Control]]:
        """The scene, and the words if they are in view. Going on too early would scroll past them."""
        start = time.perf_counter()
        while True:
            scene = self.eyes.scene()
            see = self._in_view(scene.controls, words, area) if words else []
            slow = bool(scene.window) and scene.window.cls.startswith("Chrome")
            if see or not words or time.perf_counter() - start > (self.LAG if slow else 0.1):
                return scene, see
            self.hands.sleep(0.04)

    def _come_to_rest(self, area) -> np.ndarray:
        """Browsers scroll smoothly: wait until that is over, but not for a video."""
        end, last, calm = time.perf_counter() + 0.8, self.eyes.screen.thumb(area), 0
        while True:
            self.hands.sleep(0.04)
            now = self.eyes.screen.thumb(area)
            calm = calm + 1 if changed_fraction(last, now) < 0.002 else 0
            if calm > 2 or time.perf_counter() > end:
                return now
            last = now

    def do_drag(self, a: Action) -> Result:
        self._ready()
        self._last_click = None
        x1, y1, _, scene = self._place(a.target)
        place = lambda t: self._spot(t.point) if t.point and t.role != "dot" else self._place(t)[:2]
        through = [place(t) for t in a.more]
        x2, y2 = place(a.target2) if a.more else self._place(a.target2)[:2]
        picture = self._picture(scene)
        return self._react(scene, picture, lambda: self.hands.drag(x1, y1, x2, y2, *through))

    def do_turn(self, a: Action) -> Result:
        """Turn a globe or move a map, by dragging it through its middle. The model only says which way."""
        self._ready()
        self._last_click = None
        scene = self.eyes.scene()
        if not scene.window:
            return Result("fail", "no window is in front")
        area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
        pages = [c.rect for c in scene.controls if c.role == "document" and area(c.rect) > 0.4 * area(scene.window.rect)]
        l, t, r, b = max(pages, key=area, default=scene.window.rect)
        x, y, step = (l + r) // 2, (t + b) // 2, min(r - l, b - t) // 9
        dx, dy = {"east": (-step, 0), "west": (step, 0), "north": (0, step), "south": (0, -step)}[a.text]
        picture = self._picture(scene)

        def go():
            for _ in range(a.amount):
                self.hands.drag(x - dx, y - dy, x + dx, y + dy)
                self.hands.sleep(0.05)
        result = self._react(scene, picture, go)
        return Result("fail", "nothing moved; there is no map in the middle of this window") if result.status == "fail" else Result("ok", f"turned {a.text}")

    # --- waiting for something that takes its time ----------------------------------------
    def _mine(self) -> tuple[int, str, set[int]]:
        """The window ZeroDive works in, its title, and all that are open: the user may go elsewhere during a long wait."""
        own, now = desktop.foreground(), desktop.windows()
        if own and desktop.pid_of(own) in desktop.OWN_PIDS:
            own = next((x.hwnd for x in now), 0)
        return own, self._plain_title(own), {x.hwnd for x in now}

    @staticmethod
    def _plain_title(hwnd: int) -> str:
        return re.sub(r"[\d.,:%]+", "#", desktop.title(hwnd)) if hwnd else ""

    def _there(self, own: int) -> Scene:
        """What our window shows, also while the user is in another one."""
        return self.eyes.scene(hwnd=own if self.hands.meddled and own and desktop.exists(own) else 0)

    def _nap(self, seconds: float, a: Action) -> str:
        """Until it is time to look again. Returns what came up meanwhile; what the user opens themselves is no news."""
        end = time.perf_counter() + self.budget(seconds)
        while (left := end - time.perf_counter()) > 0:
            self.hands.sleep(min(left, 0.4))
            self._check_time()
            up = "" if self.hands.meddled else self.watch.check(a, not self.hurry)
            if up:
                return up
        self._check_time()
        return ""

    def _come_back(self, mine: tuple[int, str, set[int]]) -> str:
        """After a wait. The next step lets the user finish and then goes back to our window. Returns what the model should know."""
        self.on_timer(None, "")
        own, title, before = mine
        if not self.hands.meddled or not own:
            return ""
        front = desktop.foreground()
        if front != own and desktop.exists(own):
            self.hands.go_back_to(own, front in before)
        if not desktop.exists(own):
            return " The user has used the computer meanwhile, and the window you worked in is closed."
        if desktop.minimized(own):
            return f' The user has used the computer meanwhile and put your window away: focus "{desktop.title(own)[:60]}" brings it back.'
        return " The user has used the computer meanwhile, so look at what is there now and go on with the task."

    def _wait_finish(self, a: Action) -> Result:
        """Until a progress bar, a countdown or a "please wait" is over. It estimates how long that takes, looks again then, and goes on."""
        mine = self._mine()
        own, title, _ = mine
        timer, start = Timer(a.text), time.perf_counter()
        timer.moved, seen, quiet = start, "", 0

        def end(status: str, note: str) -> Result:
            left = self._come_back(mine)
            return Result(status, note + "." + left, look=status == "fail", after="picture" if hides(self._there(own)) else "list", tell=f"{note}.{left}" if status == "ok" else "")
        while True:
            scene, now = self._there(own), time.perf_counter()
            if own and not desktop.exists(own):
                return end("ok", f'the window "{title[:60]}" has closed' + (f', which showed "{seen}"' if seen else ""))
            waited = now - start
            on, left, what = False, None, ""
            if scene.readable:
                timer.see(scene.controls, now)
                on, left, what = timer.running(now)
            if on or not scene.readable:
                seen, quiet = what or seen, 0
            else:
                quiet += 1
            if not on and scene.readable:
                if self.hands.meddled and self._plain_title(own) != title:
                    return end("fail", f'the user opened something else in this window ("{desktop.title(own)[:60]}" now, "{title[:60]}" before), so it cannot be told whether it is finished')
                if seen and quiet >= 3:
                    return end("ok", f'finished after {spell(waited)}: "{seen}" is over')
                if not seen and waited > 4:
                    return end("fail", "nothing here shows a progress bar, a countdown or a word such as loading. If something is running all the same, "
                               'write wait "words that come at the end" 60, or wait 30s and then look')
            if waited > (a.amount or 1800):
                return end("fail", f'still not finished after {spell(waited)}: "{seen}"')
            if seen and now - timer.moved > (180 if left is not None or any(k[0] == "part" for k in timer.here) else 300):
                return end("fail", f'"{seen}" has not moved for {spell(now - timer.moved)}. Look whether it is stuck or asks something')
            self.on_timer(left, seen)
            nap = timer.next_look(left, waited) if on else 0.4
            up = self._nap(min(nap, max((a.amount or 1800) - waited, 0.1)), a)
            if up:
                return Result("fail", f"not finished yet. {up}", look=True)

    def _wait_download(self, a: Action) -> Result:
        """Until a file has arrived and nothing is on its way any more."""
        mine = self._mine()
        start = moved = time.perf_counter()
        page, size_before, busy = Timer(), None, start

        def fail(note: str, look: bool) -> Result:
            return Result("fail", note + self._come_back(mine), look=look)
        while True:
            done, coming = self.downloads.news()
            if self.downloads.fresh() and not coming:
                self._waited = False
                return Result("ok", f"downloaded: {self.downloads.tell(only_fresh=True)}" + self._come_back(mine), proves=True)
            now = time.perf_counter()
            if coming:                       # as long as it grows, it is worth waiting for
                arrived = self.downloads.arrived()
                if arrived != size_before:
                    size_before, moved = arrived, now
                if now - moved > 90 or a.amount and now - start > a.amount:
                    return fail(f"not finished yet: {self.downloads.tell()}" + (", and it has not grown for 90 seconds" if now - moved > 90 else "") + ". Wait again if it needs longer", True)
                self.on_timer(None, "downloading " + size(arrived))
            else:
                scene = self._there(mine[0])
                if scene.readable:
                    page.see(scene.controls, now)
                on, left, what = page.running(now)
                if on:                       # the page says that it still prepares the file
                    busy = now
                    self.on_timer(left, what)
                longest = a.amount or 600
                # The first time only briefly when the page is not busy: often it still asks something.
                if now - start > longest or now - busy > (min(longest, 60) if self._waited else 6):
                    again, self._waited = self._waited, True
                    return fail(f"no {'other ' if done else ''}new file has come into {self.downloads.place}. " + ("The browser may save elsewhere: its own list of downloads tells (ctrl+j)" if again else
                                "If the page still asks something, such as a format or OK, answer that. If it is preparing the file, write wait download again: then it waits longer"), again)
            up = self._nap(0.3 if now - start < 20 else 1, a)
            if up:
                return Result("fail", f"no file has come yet. {up}", look=True)

    def do_files(self, a: Action) -> Result:
        found = find(a.text)
        if not found:
            return Result("fail", f'no file or folder with "{a.text[:80]}" in its name in Desktop, Documents, Downloads or Pictures. Try fewer words')
        lines = [f'{path}   ({"folder" if n < 0 else size(n)}, changed {time.strftime("%Y-%m-%d %H:%M", time.localtime(t))})' for path, n, t in found]
        return Result("ok", f"found {len(found)}", after="list", tell="Files found, the latest first. Open one with open \"its full path\":\n" + "\n".join(lines))

    def do_wait(self, a: Action) -> Result:
        if a.words == ("message",):
            return wait_message(self, a)
        if a.words == ("download",):
            return self._wait_download(a)
        if a.words == ("finish",):
            return self._wait_finish(a)
        mine = self._mine()
        if not a.text and a.amount >= 5000:  # so long that the screen may be another one: look again before anything else is done
            duration = self.budget(a.amount / 1000)
            self.on_timer(duration, "")
            up = self._nap(duration, a)
            if up:
                return Result("fail", f"the wait was cut short. {up}", look=True)
            self._check_time()
            note = f"waited {a.amount // 1000} s." + self._come_back(mine)
            return Result("ok", note, after="picture" if hides(self.eyes.scene()) else "list", tell=note + " This is the screen now")
        if not a.text:
            self.hands.sleep(self.budget(a.amount / 1000))
            self._check_time()
            return Result("ok", f"waited {a.amount} ms")
        longest = min(a.amount or 8, 2 if self.hurry else 120)
        # On a screen that stands still, a word that is not there will hardly come. Better to look than to wait.
        before, began, other = self.eyes.scene(), time.perf_counter(), ""
        if self.watchful and longest >= 10 and (why := self._covered(before, a.text)):
            return Result("fail", why)
        old, names = {c.name for c in before.controls}, self._names(before)
        more = 0
        if self.watchful and self.seen and (known := next((c for c in self.seen.controls if says(norm(c.name), norm(a.text))), None)) and self._has_text(before, a.text):
            if self._insists(norm(a.text)):
                more = self._times(before, a.text)      # it wants to see these words come up once more
        if self.watchful and self.seen and known and not more and self._has_text(before, a.text):
            return Result("ok", f'"{a.text}" was on the screen already before this wait, as {known.role} "{known.name[:80]}", so nothing was waited for. '
                                "To wait for something to happen, name words that are not there yet, or watch one control with when #number changes. "
                                "To wait until these words come up once more, write the same line again")

        if self.watchful and (why := self._passes_by(a.text)) and not self._insists(norm(a.text)):
            return Result("fail", why)

        def there(s: Scene) -> bool:
            nonlocal other
            if s.window and not self.hands.meddled:
                self.changes.observe(s, time.perf_counter())
            if more:
                if s.readable and self._times(s, a.text) > more:
                    return True
            elif self._has_text(s, a.text) or self._says_so(s, a.text, old):
                return True
            if self.watchful and s.readable and time.perf_counter() - began > 1.5:
                other = self._what_is_new(s, names)
            return bool(other)
        result = self._until(there, longest, f'"{a.text}" appeared', f'"{a.text}" did not appear', self.STILL if longest < 60 else 0, a, mine)
        return Result("weak", f'"{a.text}" is not there yet, but something else is new: {other}. See whether that is what the request is about') if other else result

    @staticmethod
    def _says_so(scene: Scene, text: str, old: set[str]) -> bool:
        """The user's words are rarely those of the program: "the upload is finished" has come when a new "Upload finished" is there."""
        words = [w for w in re.findall(r"\w+", norm(text)) if len(w) > 3]
        return len(words) > 1 and any(c.name not in old and len(c.name) < 200 and not re.search(r"\b(?:not|never|until|when|before)\b|n['\u2019]t\b", c.name, re.I)
                                      and set(words) <= set(re.findall(r"\w+", norm(c.name))) for c in scene.controls)

    @staticmethod
    def _has_text(scene: Scene, text: str) -> bool:
        want = norm(text)
        return any(says(norm(c.name), want) or says(norm(c.value), want) for c in scene.controls) or \
            bool(scene.window and says(norm(scene.window.title), want))

    def _as_before(self, seen: Scene, now: Scene) -> tuple[bool, list]:
        """Does the screen still say the same, apart from what counts the time? And where that is."""
        # The list for the model also has colours and shapes found in the picture. A plain look does not have them.
        plain = lambda scene: replace(scene, controls=[replace(c, state=re.sub(r"\bpainted [\w ]+", "", c.state).strip(" ,")) for c in scene.controls if c.role != "shape"])
        seen, now = plain(seen), plain(now)
        old = {}
        for c in seen.controls:
            old.setdefault((c.role, _countless(c.name)), []).append(c)
        passed, keys, places = max(now.taken - seen.taken, 0), set(), []
        for c in now.controls:               # by its place, since a page may draw it anew at each tick
            was = [x for x in old.get((c.role, _countless(c.name)), []) if abs(x.center[0] - c.center[0]) < 12 and abs(x.center[1] - c.center[1]) < 12]
            if was and all(x.name != c.name for x in was) and any(_counts(x.name, c.name, passed) for x in was):
                keys.update((x.role, x.key or x.rect) for x in (c, *was))
                places.append(c.rect)
        return self._still(seen, keys) == self._still(now, keys), places

    @staticmethod
    def _news_key(role: str, name: str) -> tuple:
        """A count that moves is the same thing at two moments. Another number of an entry, or another date, is another thing."""
        return role, " ".join([_countless(name), *_IDENTITY.findall(_timeless(name))])

    @staticmethod
    def _names(scene: Scene) -> Counter:
        return Counter(Runner._news_key(c.role, c.name) for c in scene.controls)

    @staticmethod
    def _what_is_new(scene: Scene, old) -> str:
        """What is there now and was not before. A price or a count that moves is no news, but new words may be what the request is really about."""
        # What is said comes before the buttons around it
        old, new = Counter(old), []
        for c in sorted(scene.controls, key=lambda c: c.role in ACTIONABLE):
            key = Runner._news_key(c.role, c.name)
            old[key] -= 1
            if old[key] < 0 and c.name and not re.fullmatch(r"[\W\d]*", _timeless(c.name).replace("<time>", "")):
                new.append(c)
        return ", ".join(f'{c.role} "{c.name[:70]}"' for c in new[:16]) + (f" (+{len(new)-16} more)" if len(new) > 16 else "")

    @staticmethod
    def _times(scene: Scene, text: str) -> int:
        """How many controls say this."""
        want = norm(text)
        return sum(says(norm(c.name), want) or says(norm(c.value), want) for c in scene.controls)

    def _without_own(self, scene: Scene) -> Scene:
        """The scene without the words that were typed into its fields a moment ago."""
        own = lambda c: c.role in TEXT_FIELDS and len(v := norm(c.value)) > 2 and any(v in w or w in v for w in self._own_words)
        return replace(scene, controls=[replace(c, value="") if own(c) else c for c in scene.controls]) if self._own_words else scene

    def _covered(self, scene: Scene, words: str) -> str:
        """While a dialog is open, a program tells only about the dialog. What happens in the window behind it cannot be seen, however long one waits."""
        dialog = next((c for c in scene.controls if c.role == "dialog"), None)
        if not dialog:
            return ""
        key, now = f"{dialog.name}|{norm(words)}", time.perf_counter()
        before, self._told_covered = self._told_covered, (key, now)
        if before[0] == key and now - before[1] < 60:
            return ""                    # it was told, and means the dialog itself
        return (f'the dialog "{dialog.name[:60]}" is open, and while it is, only what is in it can be seen. If "{words[:60]}" will come up in the window behind it, it would be missed: '
                "close the dialog, wait there, and open it again when it has happened. If closing it would lose what you filled in, leave it open and write wait alone: "
                "it ends as soon as the picture changes, and then you see the window behind it too. If it will come up in the dialog itself, write the same line again")

    def _insists(self, what: str) -> bool:
        """It was told what speaks against this wait, and wants it all the same."""
        before, self._waited_for = self._waited_for, (what, time.perf_counter())
        return before[0] == what and self._waited_for[1] - before[1] < 60

    def _passes_by(self, text: str) -> str:
        """A price waited for as words can jump past them: 64.49 is 64.53 a moment later. The controls that have such a number, to watch those."""
        if not self.seen or not re.fullmatch(r"\s*[$\u20ac\u00a3]?\s?\d[\d,]*\.\d+\s*|\s*[$\u20ac\u00a3]\s?\d[\d,]*\s*", text):
            return ""
        aim = number_in(text)
        if aim is None:
            return ""
        close = [(abs(n - aim), c) for c in self.seen.controls if c.name and len(c.name) < 60 and _timeless(c.name) != "<time>"
                 and (n := number_in(c.value or c.name)) is not None and abs(n - aim) <= abs(aim) / 10]
        if not close:
            return ""
        beside = labels(self.seen.controls)
        told = "; ".join(f'#{c.id} "{(c.value or c.name)[:40]}"' + (f' by "{beside[c.id][:40]}"' if beside.get(c.id) else "") for _, c in sorted(close, key=lambda x: x[0])[:5])
        return (f'"{text.strip()}" would have to appear with exactly these digits, and a number that moves can jump past it, so nothing was waited for. Watch the number itself, '
                f"such as when #{min(close, key=lambda x: x[0])[1].id} > {text.strip().lstrip('$\u20ac\u00a3 ')} and the step (or <). Close to it now: {told}")

    _waited_for = ("", 0.0)
    watchful = False # adaptive vision: a wait for some words also ends when others come up
    WHEN = 120.0     # seconds to wait for a moment that the request is about

    @staticmethod
    def _value_matches(action: Action, c: Control) -> bool:
        return matches_state(action.text, "" if c.role in TEXT_FIELDS else c.name, c.value, c.state)

    @staticmethod
    def _condition(a: Action, c: Control | None, was: tuple | None) -> bool:
        if c is None:
            return False
        how = a.words[0]
        if how == "changes":
            return was is not None and (f"{c.name} {c.value}".strip(), c.state) != was
        if how == "contains":
            return norm(a.text) in norm(f"{c.name} {c.value}")
        if how == "=":
            return Runner._value_matches(a, c)
        number, limit = number_in(c.value or c.name), number_in(a.text)
        return number is not None and limit is not None and {
            "<": number < limit, ">": number > limit, "<=": number <= limit, ">=": number >= limit}[how]

    @staticmethod
    def weighty(name: str) -> bool:
        """Can a click on this perhaps not be taken back?"""
        name = name.strip()
        return bool(not _LEADS_TO.match(name) and (RISKY.search(name) or COMMIT.search(name) or _ENDS.match(name)))

    def do_quick(self, a: Action) -> Result:
        """A short program of the model, see quick.py."""
        return Quick(self, a, time.perf_counter).run()

    def do_when(self, a: Action) -> Result:
        """Wait for one moment and act in it. Asking the model takes seconds, and by then it may be over."""
        if a.cases:
            return LocalPlan(self, a, time.perf_counter).run()
        how, start = a.words[0], time.perf_counter()
        limit = min(a.amount or self.WHEN, self.WHEN)
        scene = self.eyes.scene()
        first, was = self._still(scene), None
        old = self._names(self.seen if self.seen and self.seen.controls else scene)     # what came while the model was thinking is new to it too
        old |= Counter(self._news_key(role, name) for role, name in self._made)
        numbered = self.seen.by_id(a.target.id) if self.seen and a.target.id is not None else None
        if a.target.id is not None and not self._relocate(scene, a.target.id) and not self._same_place(scene, numbered):
            return Result("fail", f"#{a.target.id} is no longer on screen")

        if how == "there" and not numbered and (why := self._covered(scene, a.target.name)):
            return Result("fail", why)
        already = -1                         # how often the words are there without being the event
        if how == "there" and not numbered and (why := self._passes_by(a.target.name)) and not self._insists(norm(a.target.name)):
            return Result("fail", why)
        if how in ("there", "gone") and not numbered and self.seen:
            # Words that were on the screen before are no event: a plan or a list often names what is still to come.
            there = [c for c in self._without_own(self.seen).controls if self._in_scope(self.seen, c, a.target.near)
                     and any(positive_phrase(norm(a.target.name), norm(s)) for s in (c.name, c.value))]
            if there and how == "there" and not a.target.near and self._insists(norm(a.target.name)):
                already = min(len(there), self._times(self._without_own(scene), a.target.name))      # so it means one more of them
            elif there and how == "there" and all(start - self._came.get((c.role, c.name), -1e9) < self.JUST for c in there):
                result = self.run(a.then)
                result.note = f"it had just happened, so this was done at once: {a.then.raw}: {result.note}"
                return result
            elif there and how == "there":
                return Result("fail", f'"{a.target.name[:60]}" was on the screen already, as {there[0].role} "{there[0].name[:80]}", so it does not tell when it happens, and nothing was done. '
                                      "If it means that the moment has come, do the step now. Else watch for what will be new or change then: the control itself with when #number changes, or the words that are there until then with when gone \"words\". "
                                      "To wait until these words come up once more, in another place, write the same line again")
            if not there and how == "gone":
                return Result("fail", f'"{a.target.name[:60]}" is not on the screen, so it cannot go away. Use words that are there now')

        watched = [f"#{t.id}" if t.id is not None else t.name for t in (a.target, a.then.target) if t and (t.id is not None or t.name)]

        def same(scene: Scene) -> Control | None:
            """That very control, whatever it says by now."""
            return next((c for c in scene.controls if numbered.key and c.key == numbered.key), None) or self._same_control(scene, numbered) or self._same_place(scene, numbered)
        while True:
            if self.put_back(scene):
                scene = self.eyes.scene()
            self.changes.observe(scene, time.perf_counter())
            if self.deadline is not None and time.perf_counter() >= self.deadline:
                return Result("fail", "the requested time limit passed before the action")
            c = same(scene) if numbered else None
            if c and not self._in_scope(scene, c, a.target.near):
                c = None
            if a.target.id is None and (how in ("changes", "<", ">", "<=", ">=", "=", "contains") or a.target.near):
                found = self._match_name(scene, a.target)
                c = found[0] if len(found) == 1 else None
            text = f"{c.name} {c.value}".strip() if c else ""
            now = (text, c.state) if c else None
            if was is None:
                was = now
            if already >= 0:
                times = self._times(self._without_own(scene), a.target.name)
                if scene.readable:
                    already = min(already, times)        # they went away, so the next ones count
            if already >= 0:
                happened = times > already
            elif how in ("there", "gone"):
                if numbered:
                    happened = bool(c)
                else:
                    want = norm(a.target.name)
                    happened = any(self._in_scope(scene, item, a.target.near)
                                   and any(positive_phrase(want, norm(s)) for s in (item.name, item.value))
                                   for item in self._without_own(scene).controls)
                    if not a.target.near and scene.window:
                        happened = happened or positive_phrase(want, norm(scene.window.title))
            else:
                happened = self._condition(a, c, was)
            if undone := self._undone(scene):
                self._looked = time.perf_counter()
                return Result("fail", undone + (". What you wait for has just happened, so be quick" if happened != (how == "gone") else ""))
            if scene.readable and happened != (how == "gone"):
                waited = time.perf_counter() - start
                result = self.run(a.then)
                result.note = f"it happened after {waited:.1f} s, and then at once: {a.then.raw}: {result.note}"
                return result
            waited = time.perf_counter() - start
            if waited > limit:
                return Result("fail", f"it has not happened within {limit:.0f} s, so nothing was done. Look at the screen again: is this what will be shown?")
            if self.doubts and (doubt := self.doubts(start, watched)):
                self._looked = time.perf_counter()
                return Result("weak", f"it has not happened yet, and nothing was done. A slower second look has a doubt about this line: {doubt[:300]}. "
                                      "If it is right, write the corrected when line now. If not, write the same line again")
            if waited > 1.5 and self._still(scene) != first and (new := self._what_is_new(scene, old)):
                self._looked = time.perf_counter()
                return Result("weak", f"it has not happened yet, and nothing was done. Meanwhile there is something new: {new}. "
                                      "Deal with that if it matters, else write the same when line again")
            self.hands.sleep(0.03)
            scene = self.eyes.scene()

    def _until(self, test, timeout: float, good: str, bad: str, still: float = 0, watched: Action | None = None, mine: tuple | None = None) -> Result:
        """`still`: give up early when nothing on the screen has moved for so many seconds. `watched`: also when something unexpected came up.
        `mine`: the window to look at, also while the user is in another one."""
        back = lambda: self._come_back(mine) if mine else ""
        looked = time.perf_counter()
        end = time.perf_counter() + self.budget(timeout)
        window = desktop.foreground() if still else 0
        rect = desktop.frame_rect(window) if window else None
        last, moved = self.eyes.screen.thumb(rect) if rect else None, time.perf_counter()
        while True:
            if rect:
                now = self.eyes.screen.thumb(rect)
                if desktop.foreground() != window or changed_fraction(last, now) > 0:
                    last, moved, window = now, time.perf_counter(), desktop.foreground()
                elif time.perf_counter() - moved > still:
                    return Result("fail", bad + f", and nothing has moved for {still:g} seconds")
            scene = self._there(mine[0]) if mine else self.eyes.scene()
            if scene.readable and test(scene):
                return Result("ok", good + back())
            if watched and time.perf_counter() - looked > 0.25 and not (mine and self.hands.meddled):
                up = self.watch.check(watched, not self.hurry)
                if up:
                    return Result("fail", f"{bad}. {up}", look=True)
                looked = time.perf_counter()
            if time.perf_counter() > end:
                return Result("fail", bad + back())
            self.hands.sleep(0.05)

    def checked(self, a: Action, scene: Scene) -> Control | None:
        """The one control whose value an expectation is about."""
        if a.target.id is None:
            found = self._match_name(scene, a.target)
            return found[0] if len(found) == 1 else None
        try:
            c = self._relocate(scene, a.target.id) or self._same_place(scene, self.seen.by_id(a.target.id))
        except Miss:
            return None
        return c if c and self._in_scope(scene, c, a.target.near) else None

    def holds(self, a: Action, scene: Scene) -> bool:
        """Is this expectation true of the given scene?"""
        kind = a.words[0]
        if kind == "window":
            return bool(scene.window and norm(a.text) in norm(scene.window.title))
        if kind == "gone" and self._was_closed(a.text):
            return True
        if kind == "gone":
            return scene.readable and not scene.truncated and not self._has_text(scene, a.text)
        if kind in ("value", "contains"):
            c = self.checked(a, scene)
            if kind == "contains":
                return c is not None and norm(a.text) in norm(c.value or c.name)
            return c is not None and self._value_matches(a, c)
        if self.check_key(a, scene) in getattr(self, "_exact_checks", ()):
            return self.receipt(a, scene)
        if kind == "beside":
            return self._beside(scene, a.text, a.target.name)
        return self._has_text(scene, a.text)

    def receipt(self, check: Action, scene: Scene) -> bool:
        scope = check.target.name if check.target else ""
        return any(c.role in ("text", "header", "cell", "listitem", "group")
                   and _flat(c.name).casefold() == _flat(check.text).casefold() and self._in_scope(scene, c, scope)
                   for c in scene.controls)

    @staticmethod
    def _beside(scene: Scene, text: str, label: str) -> bool:
        """Does the text stand in the row, in the column or inside of the thing with that label?"""
        a, b = norm(text), norm(label)
        whole = re.compile(rf"(?<!\w){re.escape(b)}(?!\w)")
        mine = [c for c in scene.controls if c.role != "document" and (a in norm(c.name) or a in norm(c.value))]
        # The words themselves, not a big area that is named after them or has them somewhere in it.
        its = [c for c in scene.controls if norm(c.name) == b] or [c for c in scene.controls if c.role != "document" and whole.search(norm(c.name))]
        for t in mine:
            if (whole.search(norm(t.name)) or whole.search(norm(t.value))) and a != b:
                return True                      # "Review, Thursday 14:00", or a field and what it holds
            x, y = t.center
            for c in its:
                l, top, r, bottom = c.rect
                if c is not t and (l <= x <= r and top <= y or top <= y <= bottom and x >= l):
                    return True
        return False

    def is_news(self, a: Action) -> bool:
        """Was this not yet so on the screen the model was shown? Only then does it prove that the actions since did something."""
        if a.words[0] == "gone" and self._was_closed(a.text):
            return True
        if not self.seen or not self.holds(a, self.seen):
            return True
        if a.words[0] != "text":
            return False
        # The word was there before, but perhaps not in this text: "2 guesses left" after "3 guesses left".
        want = norm(a.text)
        found = lambda scene: {_timeless(x) for c in scene.controls for x in (c.name, c.value) if want in norm(x)}
        return bool(found(self.eyes.scene()) - found(self.seen))

    def _was_closed(self, name: str) -> bool:
        """Right after closing Calculator, gone "Calculator" means its window, not that word in the window behind it."""
        hwnd, title = self.closed
        same = bool(norm(name)) and norm(name) in (norm(title), norm(title).rpartition("- ")[2], norm(title) + " window")
        return same and not desktop.shown(hwnd)

    def _in_picture(self, a: Action) -> Result | None:
        """An expectation about words in a window that keeps its controls to itself: the list knows nothing, so the picture has to tell."""
        kind = a.words[0]
        if kind not in ("text", "gone") or kind == "gone" and self._was_closed(a.text) or not hides(self.eyes.scene()):
            return None
        self.settle()
        scene = self.eyes.scene()
        if not hides(scene) or self._has_text(scene, a.text):
            return None
        if not self.locate:
            return Result("weak", "this app does not tell what it shows, so this proves nothing") if kind == "gone" else None
        if bool(self.locate(a.text)) == (kind == "text"):
            return Result("ok", "confirmed in the picture", proves=True)
        return Result("fail", f"not true: {a.raw}. " + ("It is still there in the picture" if kind == "gone" else "It is not in the picture"), look=True)

    def do_expect(self, a: Action) -> Result:
        strict = self.seen and self.check_key(a, self.seen) in self._exact_checks
        told = None if strict else self._in_picture(a)
        if told:
            return told
        # On macOS a single accessibility read can exceed the 1.2 s stillness
        # threshold even when the text is already visible. Allow another read.
        still = 0 if MAC and a.words[0] == "text" else 1.2
        return self._until(lambda s: self.holds(a, s), 3, "confirmed", f"not true: {a.raw}" + (
            ". Both are looked for: the first must stand in the row or the column of the second" if a.words[0] == "beside" else ""), still, a)

    @staticmethod
    def window(name: str) -> desktop.Window | None:
        """An open window by title, part of its title, or program name. Includes minimized ones."""
        want = norm(name)
        found = [x for x in desktop.windows(minimized=True) if x.cls != "Progman"]
        if not want:
            front = desktop.foreground()
            if front and desktop.pid_of(front) in desktop.OWN_PIDS:          # our own bar has the keyboard: the one behind it is meant
                return next((x for x in found if not desktop.minimized(x.hwnd)), None)
            # Never another one instead: "close" would then close something that nobody spoke of.
            return next((x for x in found if x.hwnd == front), None) or (desktop.describe(front) if front and desktop.shown(front) else None)
        whole = re.compile(rf"(?<!\w){re.escape(want)}(?!\w)")
        for match in (lambda x: norm(x.title) == want, lambda x: norm(x.title).endswith("- " + want),
                      lambda x: x.exe.lower().removesuffix(".exe").replace(" ", "") == want.replace(" ", ""), lambda x: whole.search(norm(x.title)),
                      lambda x: (MAC or LINUX) and whole.search(norm(x.exe))):
            for win in found:
                if match(win):
                    return win
        app = re.sub(r" (?:code|app|application|desktop|browser)$", "", want).replace(" ", "")      # "Claude Code" lives in the app called Claude
        return next((x for x in found if x.exe.lower().removesuffix(".exe").replace(" ", "") == app), None)

    def window_of(self, app: str) -> desktop.Window | None:
        """An open window of this app itself, not of another one with that word in its title."""
        win, want = self.window(app), norm(app)
        own = win and (norm(win.title) == want or norm(win.title).endswith("- " + want) or win.exe.lower().removesuffix(".exe").replace(" ", "") == want.replace(" ", ""))
        return win if own else None

    @staticmethod
    def _no_window() -> Result:
        names = [f'"{x.title[:40]}"' for x in desktop.windows(minimized=True) if x.cls != "Progman"]
        return Result("fail", "no such window. Open windows: " + ", ".join(names[:10]))

    def do_focus(self, a: Action) -> Result:
        win = self.window(a.text)
        if not win:
            return self._no_window()
        if desktop.activate(win.hwnd):
            return Result("ok", f'"{win.title[:60]}" is in front')
        return Result("fail", f'{SYSTEM} would not bring "{win.title[:60]}" to the front')

    def _settle(self, done, seconds: float) -> bool:
        end = time.perf_counter() + seconds
        while not done():
            if time.perf_counter() > end:
                return False
            self.hands.sleep(0.03)
        return True

    def do_minimize(self, a: Action) -> Result:
        if re.match(r"(all|every)", a.text.strip(), re.I):
            targets = [x for x in desktop.windows() if x.cls != "Progman"]
        else:
            win = self.window(a.text)
            if not win:
                return self._no_window()
            targets = [win]
        small = lambda x: desktop.minimized(x.hwnd)
        for x in targets:
            if not MAC and not small(x) and desktop.blocks_input(x.hwnd):
                self._minimize_on_taskbar(x)
            if not small(x) and not (self._press_corner(x.hwnd, "minimize") and self._settle(lambda: small(x), 1)):
                desktop.minimize(x.hwnd)          # it has no such button, or it did not listen
        if not self._settle(lambda: all(small(x) for x in targets), 1.5):
            left = [x.title[:40] for x in targets if not small(x)]
            if len(targets) == 1 and desktop.blocks_input(targets[0].hwnd):
                raise Locked(targets[0].title, SYSTEM)
            return Result("fail", f"would not minimize: {', '.join(left)}")
        return Result("ok", "minimized " + ("all windows" if len(targets) != 1 else f'"{targets[0].title[:60]}"'))

    def do_maximize(self, a: Action) -> Result:
        win = self.window(a.text)
        if not win:
            return self._no_window()
        big = lambda: desktop.maximized(win.hwnd)
        # The green button of a Mac hides everything else, which nobody means by "maximize".
        if not desktop.activate(win.hwnd) or not big() and (MAC or not (self._press_corner(win.hwnd, "maximize") and self._settle(big, 1))):
            desktop.maximize(win.hwnd)
        if not self._settle(big, 1.5):
            if desktop.blocks_input(win.hwnd):
                raise Locked(win.title, SYSTEM)
            return Result("fail", f'"{win.title[:60]}" would not maximize')
        desktop.activate(win.hwnd)
        return Result("ok", f'maximized "{win.title[:60]}"')

    def do_close(self, a: Action) -> Result:
        """Clicks the X in the corner, so an app with unsaved work still asks first."""
        if a.words == ("tab",):
            return self._close_tab(a.text)
        if self.on_quit and ITSELF.fullmatch(a.text.strip()) and re.search(rf"{ITSELF.pattern}|\byour ?self\b", self.task, re.I):
            self.on_quit()
            return Result("ok", "ZeroDive closes by itself as soon as this task is over. Do what else was asked, then write done", proves=True)
        win = self.window(a.text)
        if not win:
            none = self._no_window()
            return Result("weak", f'nothing to close: no window called "{a.text}" is open. ' + none.note.removeprefix("no such window. "), proves=True)
        return self._close(win)

    def _close(self, win: desktop.Window) -> Result:
        if not MAC and desktop.blocks_input(win.hwnd):
            self._close_on_taskbar(win)
            if not self._settle(lambda: not desktop.shown(win.hwnd), 3):
                raise Locked(win.title, SYSTEM)
            self.closed = (win.hwnd, win.title)
            return Result("ok", f'closed "{win.title[:60]}"')
        desktop.activate(win.hwnd)
        browser = win.exe.lower() in BROWSERS
        if browser:
            self._many_tabs(win)
        before, mine = self.eyes.screen.thumb(desktop.frame_rect(win.hwnd)), self._windows_of(win.pid)
        if not self._press_corner(win.hwnd, "close"):
            desktop.ask_close(win.hwnd)    # it has no X that can be clicked
        gone = lambda: not desktop.shown(win.hwnd)
        if self._settle(lambda: gone() or self._asks(win, before, mine), 3) and gone():
            self.closed = (win.hwnd, win.title)
            return Result("ok", f'closed "{win.title[:60]}"' + (f". If that was wrong, {'cmd' if MAC else 'ctrl'}+shift+t in this browser brings it back with all its tabs" if browser else ""))
        if desktop.blocks_input(win.hwnd):
            raise Locked(win.title, SYSTEM)
        if not self._windows_of(win.pid) - mine:
            desktop.activate(win.hwnd)
        return Result("fail", f'"{win.title[:60]}" is not closed yet. It probably asks something first, such as whether to save. Read the question on the new screen: '
                              "if the user has said what they want, click that button by its words; if not, ask the user", look=True)

    def _many_tabs(self, win: desktop.Window) -> None:
        """Nobody should lose twenty tabs to a sentence that was misunderstood. "Close Brave" and "close this window" are clear enough."""
        from .agent import simple_command
        said = simple_command(self.task)
        if said and said[0] == "close" and (said[1] == "this" or (named := self.window(said[1])) and named.hwnd == win.hwnd):
            return
        top = win.rect[1]
        tabs = sum(c.role == "tab" and c.rect[1] < top + 90 for c in self.eyes.scene(1.0).controls)
        if tabs >= 4:
            # "Close all of them except the one with 64 tabs, and don't ask me": a big window may be that one, so it is asked for whatever was allowed.
            spared = tabs >= 20 and re.search(r"\b(?:except|but not|other than|apart from|besides|keep|leave|(?:don.?t|do not|not) (?:close|touch))\b", self.task, re.I)
            self._ask(f'Can I close the whole window "{win.title[:60]}"?\nwith its {tabs} tabs', f'the user refused to close "{win.title[:60]}"',
                      frozenset() if spared else {"close"}, win.exe)

    def do_undo(self, _a: Action) -> Result:
        self._last_click = None
        self._front_pid = 0                  # it may go through several windows
        good, words = self.steps.undo()
        return Result("ok", words, proves=True) if good else Result("fail", words, look=True)

    @staticmethod
    def _windows_of(pid: int) -> set[int]:
        return {x.hwnd for x in desktop.windows() if x.pid == pid}

    def _asks(self, win: desktop.Window, before: np.ndarray, mine: set[int]) -> bool:
        """After a click on X: has a question come up, as a window of its own or painted inside of this one? It stands still, a closing window does not."""
        if self._windows_of(win.pid) - mine:
            self.hands.sleep(0.25)           # it may still be growing
            return True
        now = self.eyes.screen.thumb(desktop.frame_rect(win.hwnd))
        if changed_fraction(before, now) < 0.008:
            return False
        for _ in range(5):
            self.hands.sleep(0.1)
            if not desktop.shown(win.hwnd) or changed_fraction(now, self.eyes.screen.thumb(desktop.frame_rect(win.hwnd))) > 0.002:
                return False
        return True

    def _close_tab(self, name: str) -> Result:
        """Click the X on a tab of the window in front."""
        self._ready()
        scene = self.eyes.scene(1.0)
        if not scene.window:
            return self._no_window()
        top = scene.window.rect[1]
        tabs = [c for c in scene.controls if c.role == "tab" and c.rect[1] < top + 90]
        if MAC and not tabs:
            # Safari can show its start page before it exposes the tab strip.
            self.hands.sleep(0.15)
            fresh = self.eyes.scene(2.0)
            if not fresh.window or fresh.window.hwnd != scene.window.hwnd or desktop.foreground() != scene.window.hwnd:
                return Result("fail", "the window changed while waiting for its tabs")
            scene = fresh
            top = scene.window.rect[1]
            tabs = [c for c in scene.controls if c.role == "tab" and c.rect[1] < top + 90]
        if name:
            found = [c for c in self._match_name(scene, Target(name=name, role="tab")) if c in tabs]
        else:
            title = norm(scene.window.title)         # not every browser says which tab is chosen, but the window is called like it
            found = ([c for c in tabs if "selected" in c.state] or (tabs if len(tabs) == 1 else [])
                     or [c for c in tabs if c.name and (title + " - ").startswith(norm(c.name) + " - ")])
        if len(found) != 1:
            return Result("fail", f'{len(found) or "no"} tabs match. Tabs here: ' + ", ".join(f'"{c.name[:40]}"' for c in tabs[:15]))
        tab = found[0]
        x, y = self._clickable(tab, scene)
        self.hands.glide(x, y)
        self.hands.sleep(0.12)           # a narrow tab shows its X only under the pointer
        l, t, r, b = tab.rect
        cross = [c for c in self.eyes.scene().controls if c.role == "button" and norm(c.name).startswith("close")
                 and l <= c.center[0] <= r and t <= c.center[1] <= b]
        if cross:
            x, y = cross[0].center
            self.hands.glide(x, y, 0.1)
            self.hands.click(x, y)
        else:
            self.hands.click(x, y, "middle")

        def gone() -> bool:
            if desktop.foreground() != scene.window.hwnd:
                return not desktop.shown(scene.window.hwnd)
            now = self.eyes.scene()
            return now.readable and sum(c.role == "tab" and c.rect[1] < top + 90 for c in now.controls) < len(tabs)

        if self._settle(gone, 2.5):
            return Result("ok", f'closed the tab "{tab.name[:60]}"', proves=True)
        return Result("fail", f'the tab "{tab.name[:60]}" is still there; it may be asking something')

    def _in_use(self) -> desktop.Window | None:
        """The browser window that is in front, or was a moment ago in this task."""
        found = desktop.windows()
        front = next((x for x in found if x.hwnd == desktop.foreground()), None)
        if front and (front.exe or "").lower() in BROWSERS:
            return front
        hwnd, seen = self._web
        return next((x for x in found if x.hwnd == hwnd), None) if time.perf_counter() - seen < 600 else None

    def _open_here(self, window: desktop.Window, url: str) -> Result | None:
        """Open a page in a new tab of this very window: started by its name, a browser may take another window or profile. None if that is not possible."""
        if not desktop.activate(window.hwnd, 1.5):
            return None
        self.hands.press("cmd+t" if MAC else "ctrl+t")
        end = time.perf_counter() + 2
        while True:
            self.hands.sleep(0.05)
            scene = self.eyes.scene()
            f = scene.focused
            if scene.window and scene.window.hwnd == window.hwnd and f and f.role in ("edit", "combobox") and f.rect[1] < window.rect[1] + 200 and "://" not in f.value:
                break                                # the address bar of the new tab
            if time.perf_counter() > end:
                return None                          # a web app in a window without tabs
        old = desktop.title(window.hwnd)
        if not self.hands.insert(url):
            self.hands.type(url)
        self.hands.press("delete")                   # what the browser would add to it from an earlier visit
        self.hands.press("enter")
        title, still, end = old, time.perf_counter(), time.perf_counter() + 12
        while time.perf_counter() < end:
            self.hands.sleep(0.05)
            now = desktop.title(window.hwnd)
            if now != title:
                title, still = now, time.perf_counter()
            elif title != old and time.perf_counter() - still > 0.4:
                return Result("ok", f'opened in a new tab of the same browser: "{title[:80]}"')
        return Result("weak", "opened in a new tab, but the page has not shown its title yet", after="list")

    # --- opening an app with the mouse, as a person does ------------------------------------
    def _patiently(self, act) -> None:
        """Do it once the user's mouse rests. Only a click or a key of theirs ends it."""
        for left in range(5, -1, -1):
            try:
                return act()
            except Interrupted:
                if self.hands.meddled or not left:
                    raise

    def _taskbar_buttons(self) -> list[Control]:
        for part in desktop.taskbar_parts():
            got = self.eyes.reader.read([part], 1.5)
            if found := [Control(id=1, **c) for c in got[0] if c["role"] == "button"] if got else []:
                return found
        return []

    def _search_button(self) -> Control | None:
        """The search box on the taskbar, or else the Start button."""
        found = self._taskbar_buttons()
        return next((c for known in ("SearchButton", "StartButton", "") for c in found if c.auto_id == known), None)

    def _reach_taskbar(self, find) -> tuple[int, int] | None:
        """Bring the pointer to the button that find() returns. A taskbar that hides itself comes up when the pointer touches the edge of the screen."""
        if desktop.blocks_input(desktop.foreground()):
            desktop.activate(desktop.taskbar())  # while a window of an administrator is in front, Windows does not even let us move the pointer
        button, (sl, st, wide, high) = find(), desktop.virtual_screen()
        if not button:
            return None
        x, y = button.center
        edge = min(max(x, sl), sl + wide - 1), min(max(y, st), st + high - 1)
        self._patiently(lambda: self.hands.glide(*edge))
        rest, end = None, time.perf_counter() + 1.5
        while time.perf_counter() < end:
            self.hands.sleep(0.05)
            button = find()
            if not button:
                return None
            l, t, r, b = button.rect
            if button.rect == rest and l >= sl and t >= st and r <= sl + wide and b <= st + high:
                if desktop.root_at(*button.center) != desktop.taskbar():
                    return None                  # a full-screen window lies over it
                self._patiently(lambda: self.hands.glide(*button.center))
                return button.center
            rest = button.rect
        return None

    def _press_search(self) -> None:
        if spot := self._reach_taskbar(self._search_button):
            self._patiently(lambda: self.hands.click(*spot))
        else:
            self._patiently(lambda: self.hands.press("win"))      # no taskbar to click on

    def _on_taskbar(self, win: desktop.Window) -> Control | None:
        """The taskbar button of this very window. None when it could be the button of another one, or of several."""
        def label(c: Control) -> str:
            return norm(c.name.rpartition(" - ")[0]) if c.auto_id.startswith("Appid:") else ""
        everything = [x for x in desktop.windows(minimized=True) if x.cls not in ("Xaml_WindowedPopupClass", "#32768")]
        if sum(x.exe.lower() == win.exe.lower() for x in everything) != 1:
            return None
        others = [norm(x.title) for x in everything if x.hwnd != win.hwnd]
        found = [c for c in self._taskbar_buttons() if label(c) and (label(c) in norm(win.title) or norm(win.title) in label(c))
                 and not any(label(c) in x for x in others)]
        return found[0] if len(found) == 1 else None

    def _close_on_taskbar(self, win: desktop.Window) -> None:
        """Right-click its button and click "Close window". Windows allows this also for a window of an administrator, where our own clicks do not arrive."""
        spot = self._reach_taskbar(lambda: self._on_taskbar(win))
        if not spot:
            return
        self._patiently(lambda: self.hands.click(*spot, "right"))
        close = lambda: next((c for c in self.eyes.scene(1.0).controls if c.role == "listitem" and c.auto_id == "Close"), None)
        if not self._settle(lambda: bool(close()), 2):
            return self._patiently(lambda: self.hands.press("escape"))
        self.hands.sleep(0.2)                    # the menu slides up
        if item := close():
            self._patiently(lambda: self.hands.click(*item.center))

    def _minimize_on_taskbar(self, win: desktop.Window) -> None:
        """The first click on its button brings the window to the front, the second minimizes it. They go out together: once it is in front, Windows blocks our clicks."""
        if spot := self._reach_taskbar(lambda: self._on_taskbar(win)):
            self._patiently(lambda: self.hands.click_twice_at_once(*spot))
            self._settle(lambda: desktop.minimized(win.hwnd), 1)

    def _find_result(self, title: str) -> Control | None:
        """The app in the list of results. A document, a folder or a web search with the same name is not meant."""
        same = [c for c in self.eyes.scene(1.0).controls if c.role == "listitem" and c.name.casefold().startswith(title.casefold() + ",")]
        return next((c for c in same if re.search(r"\bapp\b", c.name[len(title):], re.I)), None) or next(iter(same), None)

    def _pick_in_search(self, title: str) -> str:
        """Click the search on the taskbar, type the name and click the app. Returns what went wrong, or ""."""
        front = lambda: desktop.exe_of(desktop.pid_of(desktop.foreground())).lower()
        searching = lambda: front() in desktop.SEARCHES
        if not searching():
            for _ in range(2):                   # a click while it was just closing only closes it
                self._press_search()
                if self._settle(lambda: searching() or front() == desktop.START, 2):
                    break
            else:
                return "the search of Windows did not open"
        field = next((c for c in self.eyes.scene(1.0).controls if c.role == "edit"), None)
        if field and field.value:
            self._patiently(lambda: self.hands.press("ctrl+a"))
        self._patiently(lambda: self.hands.type(title))
        rest, end = None, time.perf_counter() + 6
        while time.perf_counter() < end:
            self.hands.sleep(0.08)
            found = self._find_result(title) if searching() else None
            if found and rest == found.rect:     # the list no longer moves
                self._patiently(lambda: self.hands.glide(*found.center))
                now = self._find_result(title)
                if now and now.rect == found.rect:
                    self._patiently(lambda: self.hands.click(*found.center))
                    return ""
            rest = found.rect if found else None
        if searching() or front() == desktop.START:
            self._patiently(lambda: self.hands.press("escape"))
        return f'the search of Windows did not show the app "{title}"'

    def _browser_window(self) -> desktop.Window | None:
        """The usual browser: its open window, or else it is opened with the mouse."""
        exe = desktop.program_name(self.browser[0])
        if old := next((x for x in desktop.windows(minimized=True) if (x.exe or "").lower() == exe), None):
            return old
        name = self.apps.exact(_BROWSER_NAMES.get(exe, ""), 15)
        return self._in_use() if name and self.do_open(Action("open", text=name)).status == "ok" else None

    def _open_url(self, url: str) -> Result:
        window = self._in_use()
        if window and (done := self._open_here(window, url)):
            return done
        self.browser = self.browser or [desktop.browser()]
        if not self.browser[0]:
            return Result("fail", "no web browser is installed")
        if not window and not MAC and not LINUX and (window := self._browser_window()) and (done := self._open_here(window, url)):
            return done
        exe = desktop.program_name(self.browser[0])
        titles = {x.hwnd: x.title for x in desktop.windows()}
        desktop.open_url(self.browser, url)
        end = time.perf_counter() + 12
        while time.perf_counter() < end:
            self.hands.sleep(0.05)
            for x in desktop.windows():
                if x.exe.lower() == exe and titles.get(x.hwnd) != x.title:
                    if not desktop.activate(x.hwnd, 1.5):
                        return Result("fail", f"the page opened, but {SYSTEM} kept the browser in the background")
                    # The title settles on the page's own name once the page has loaded.
                    title, still = "", time.perf_counter()
                    while time.perf_counter() < min(end, still + 0.4):
                        self.hands.sleep(0.05)
                        now = desktop.title(x.hwnd)
                        if now != title:
                            title, still = now, time.perf_counter()
                    return Result("ok", f'browser in front: "{title[:80]}"')
        return Result("fail", "the browser did not show the page")

    def _open_steam(self, link: str) -> Result:
        """Steam's own pages. Links that start a game, or do anything else in it, are not opened."""
        if not STEAM_PAGE.match(link):
            return Result("fail", 'only Steam\'s own pages can be opened like this, such as steam://open/library or '
                                  'steam://openurl/https://store.steampowered.com/search/?term=name. For anything else use its window')
        def steam():
            return next((x for x in desktop.windows() if x.exe.lower().startswith("steam") and x.title), None)
        try:
            desktop.open_path(link)
        except OSError:
            return Result("fail", "Steam is not installed")
        end = time.perf_counter() + 20           # it may have to start first
        while time.perf_counter() < end:
            self.hands.sleep(0.1)
            window = steam()
            if window:
                self.hands.sleep(0.8)            # the page changes a moment after the window comes up
                window = steam() or window
                if desktop.activate(window.hwnd, 1.5):
                    return Result("ok", f'"{window.title[:60]}" is in front', look=True)
        return Result("fail", "Steam did not come to the front")

    def do_open(self, a: Action) -> Result:
        what = a.text.strip()
        before = {x.hwnd for x in desktop.windows()}
        front = desktop.foreground()
        path = os.path.expandvars(os.path.expanduser(what))
        wanted = ""
        if re.match(r"^https?://\S+$", what, re.I) or re.match(
                r"^[\w-]+(\.[\w-]+)*\.(com|org|net|io|dev|ai|in|co|gov|edu|app|uk|me|tv)(/\S*)?$", what, re.I):
            return self._open_url(what if "://" in what else "https://" + what)
        if re.match(r"^steam:", what, re.I):
            return self._open_steam(what)
        if desktop.is_settings_page(what):
            desktop.open_path(what)
        elif desktop.is_path(path):
            if not os.path.exists(path):
                return Result("fail", f"{path} does not exist")
            if desktop.runs(path):
                self._ask(f"Can I run this program?\n{path}", f"the user refused to run {path}")
            desktop.open_path(path)
        else:
            found = self.apps.find(what)
            if not found:
                close = ground.close_names(what, list(self.apps._apps))
                return Result("fail", f'no installed app is called "{what}"' + (
                    f'. Somewhat like it: {", ".join(close)}. Unless one of them is clearly meant, ask the user' if close else ""))
            wanted = norm(found[0])
            old = self.window_of(what) if not re.search(r"\b(?:new|another|second|fresh)\b", self.task, re.I) else None
            if old and old.exe.lower() in BROWSERS and desktop.activate(old.hwnd, 1.5):        # with the tabs they have; starting it again would only add an empty window
                return Result("ok", f'"{desktop.title(old.hwnd)[:60]}" is in front. It was already open')
            if MAC or LINUX:
                desktop.open_app(found[1])
            else:
                if problem := self._pick_in_search(found[0]):
                    return Result("fail", problem, look=True)
                before |= {x.hwnd for x in desktop.windows() if x.exe.lower() in desktop.SEARCHES}      # it takes a moment to go away

        end = time.perf_counter() + 10
        while time.perf_counter() < end:
            self.hands.sleep(0.05)
            now = desktop.windows()
            fresh = [x for x in now if x.hwnd not in before]
            named = [x for x in now if wanted and (wanted in norm(x.title) or (MAC or LINUX) and norm(x.exe) == wanted)]
            pick = next(iter(fresh or named), None)
            other = desktop.foreground()
            if MAC and not pick and other < 0 and other != front and (not wanted or norm(desktop.exe_of(-other)) == wanted):
                # The app comes to the front first and its window a moment later. A few have none.
                if time.perf_counter() > end - 4:
                    pick = desktop.describe(other)
            elif not pick and other != front and desktop.title(other):
                # An app that was already open may come forward under another name. Say so, instead of taking it for the right one.
                if wanted and time.perf_counter() > end - 7:
                    return Result("weak", f'started "{found[0]}", but the window in front now is "{desktop.title(other)[:60]}". Check whether that is it')
                pick = None if wanted else desktop.describe(other)
            if pick:
                if not desktop.activate(pick.hwnd, 1.5):
                    return Result("fail", f'"{pick.title[:60]}" opened, but {SYSTEM} kept it in the background')
                self._until(lambda s: bool(s.controls), 3, "", "")
                title = desktop.title(pick.hwnd)
                if not title and time.perf_counter() < end:      # only a splash, and it is gone: its real window comes next
                    before.add(pick.hwnd)
                    continue
                return Result("ok", f'"{title[:60]}" is in front' if title else f'started "{what}", but its window is still loading. Look before the next step')
        return Result("fail", f'started "{what}", but no window appeared')


class Denied(Exception):
    """The user said no. The task ends here rather than looking for a way around it, unless they said what to do instead."""

    def __init__(self, refused: str, words: str = ""):
        super().__init__(refused)
        self.words = words
