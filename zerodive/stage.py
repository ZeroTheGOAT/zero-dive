"""A game in the window in front, as gamer.py wants it: where it is on the screen, how a round starts, and when it is over."""
from __future__ import annotations

import re
import time

import numpy as np

from .blocks import slug
from .eyes import Scene
from .hands import Hands, Quick, parse_combo
from .learn import FOLDER
from .sharp import Sharp
from .system import desktop, keys

EDGE = 768                       # the longer side of the picture that a program gets, whatever the size on the screen
_PRESS = re.compile(r"\bpress\s+\[?(enter|return|space(?:\s?bar)?)\]?", re.I)
_CLICK = re.compile(r"\b(?:click|tap)(?:\s+(?:anywhere|here|the (?:screen|game)))?\s+to\s+(?:start|play|begin|continue|try again)\b", re.I)
_PRESS_START = re.compile(_PRESS.pattern + r"\s+to\s+(?:start|play|begin|continue|try again)\b", re.I)      # and not "press Space to fire"
_START = re.compile(r"(?:▶\s*)?(?:start|play|begin|new|try|re-?try|re-?start|re-?play)(?:\s+(?:the\s+)?(?:game|again|now|round))?[!.]?", re.I)
_OVER = re.compile(r"\b(?:game (?:over|complete)|play again|try again|(?:press \[?(?:enter|space)\]?|click|tap) to (?:start|play|try)|you (?:win|won|lost|lose))\b", re.I)
_BROWSER = re.compile(r"\s+[-–—]\s+(?:Google Chrome|Brave|Mozilla Firefox|Microsoft\W* Edge|Opera|Vivaldi|Chromium|Safari)\s*$", re.I)


class NoGame(Exception):
    """There is nothing here that can be played. The words say why."""


def name_of(title: str) -> str:
    """What the game is called, from the title of its window."""
    title = _BROWSER.sub("", title).strip()
    return re.sub(r"\s+-\s+Profile \d+$", "", title)[:80] or "game"


def frame_of(scene: Scene):
    """The game's own page, when it is shown inside another one, as in a list of games that opens each in a small window. None when there is none."""
    pages = [c for c in scene.controls if c.role == "document"]
    if len(pages) < 2:
        return None
    area = lambda c: (c.rect[2] - c.rect[0]) * (c.rect[3] - c.rect[1])
    whole = max(pages, key=area)
    inside = [c for c in pages if c is not whole and c.name and 0.12 * area(whole) <= area(c) < 0.98 * area(whole)]
    return max(inside, key=area, default=None)


def known(name: str) -> bool:
    return bool(name) and (FOLDER / f"{slug(name)}.game.json").exists()


def game_of(scene: Scene) -> str:
    """What the game in this window is called. On a page with many games the title of the window names the page, not the game."""
    title, frame = name_of(scene.window.title), frame_of(scene)
    if known(title):
        return title
    if frame:
        return name_of(frame.name)
    named = {slug(c.name): c.name for c in scene.controls if c.role in ("text", "header") and len(c.name) < 60 and known(c.name)}
    return next(iter(named.values())) if len(named) == 1 else title         # several are a list to choose from


def words_near(scene: Scene, area=None) -> str:
    """What the page says about the game, without its links and menus."""
    out = []
    for c in scene.controls:
        if c.role not in ("text", "header", "group", "button") or not c.name or len(c.name) > 400:
            continue
        x, y = c.center
        if area and not (area[0] - 40 <= x <= area[2] + 40 and area[1] - 120 <= y <= area[3] + 120):
            continue
        out.append(c.name.strip())
    return "\n".join(dict.fromkeys(w for w in out if w))[:1500]


def play_area(img: np.ndarray, least: float = 0.12) -> tuple[int, int, int, int] | None:
    """The biggest part of a page that is not its background: there the game is drawn. None when nothing stands out."""
    import cv2
    img = np.ascontiguousarray(img)
    high, wide = img.shape[:2]
    rim = np.concatenate([img[:, 2], img[:, -3], img[-3, :]])
    kinds, counts = np.unique(rim, axis=0, return_counts=True)
    ground = kinds[counts.argmax()].astype(np.int16)
    other = (np.abs(img.astype(np.int16) - ground).max(axis=2) > 3).astype(np.uint8)
    other = cv2.morphologyEx(other, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))       # thin lines and letters do not join it to the rest
    many, _, stats, _ = cv2.connectedComponentsWithStats(other, connectivity=4)
    if many < 2:
        return None
    x, y, w, h, size = (int(v) for v in stats[1 + stats[1:, 4].argmax()])
    if w * h < least * wide * high or size < 0.35 * w * h or min(w, h) < 120:
        return None
    return x, y, x + w, y + h


class Stage:
    """The place where a round is played. Nothing is pressed or clicked unless the window of the game is in front, and never outside of the game."""
    STILL = 1.2                  # the picture stands still for so long: is it over?

    def __init__(self, eyes, hands: Hands, quick: Quick, page, say=lambda words: None):
        self.eyes, self.hands, self.quick, self.page, self.say = eyes, hands, quick, page, say
        scene = eyes.scene()
        if not scene.window:
            raise NoGame("no window is in front")
        self.hwnd, self.title, self.game = scene.window.hwnd, name_of(scene.window.title), game_of(scene)
        self.framed = bool(frame_of(scene))
        self.area = None
        self.words, self.why = "", ""
        self.codes: dict[str, int] = {}
        self.known_size: tuple[int, int] | None = None
        self.exact = False       # undo the blur of the browser
        self.going = False       # the user said that the round runs already, so nothing that starts one is pressed
        self.running = False     # nothing had to be started
        self.ended, self.seen, self.small, self.moved, self.asked, self.checked = False, -1, None, 0.0, 0.0, 0.0

    # --- a round begins ---
    def begin(self) -> str:
        self._mine()
        scene = self.eyes.scene()
        text = words_near(scene)
        self.running = self.going or not self._start(scene, text)
        self.hands.sleep(0.12)
        if self.area is None:
            frame = frame_of(scene)
            img, actual = self.eyes.screen.crop(frame.rect if frame else self.page(scene), fresh=True)
            all_of_it = 0, 0, img.shape[1], img.shape[0]
            found = all_of_it if frame and self._fits(img.shape[1], img.shape[0]) else play_area(img) or all_of_it
            self.area = found[0] + actual[0], found[1] + actual[1], found[2] + actual[0], found[3] + actual[1]
            self.words = words_near(scene, self.area) or text
            self.sharp = Sharp(self.size, self.exact)
            self.sharp.ready(self.area[2] - self.area[0], self.area[3] - self.area[1])
        self.ended, self.seen, self.small, self.moved = False, -1, None, self.clock()
        return self.words

    def _fits(self, wide: int, high: int) -> bool:
        """Has this the shape of the game as it was learned?"""
        return bool(self.known_size) and abs(wide * self.known_size[1] / (high * self.known_size[0]) - 1) < 0.02

    def _start(self, scene: Scene, text: str) -> bool:
        """Press or click what starts a round. When nothing says so, it already runs: False."""
        text = " ".join(text.split())
        if key := _PRESS_START.search(text) or (not _CLICK.search(text) and _PRESS.search(text)):
            name = "enter" if key[1].lower() in ("enter", "return") else "space"
            frame = frame_of(scene)
            before = self._glance(frame.rect) if frame else None
            self._tap(name)
            if frame and not self._reacts(frame.rect, before):       # the keyboard is with the page around the game
                x, y = (frame.rect[0] + frame.rect[2]) // 2, (frame.rect[1] + frame.rect[3]) // 2
                if not self.ended and desktop.root_at(x, y) == self.hwnd and self.quick.move(x, y):
                    self._click()
                    if not self._reacts(frame.rect, before, 0.2):    # some games begin with the click
                        self._tap(name)
                        self._reacts(frame.rect, before, 1.5)        # a page that still loads takes a moment
            return True
        button = next((c for c in scene.controls if c.role in ("button", "link", "text") and _START.fullmatch(c.name.strip())), None) \
            or min((c for c in scene.controls if _CLICK.search(c.name)), key=lambda c: len(c.name), default=None)
        if button:
            x, y = button.center
            if desktop.root_at(x, y) == self.hwnd and self.quick.move(x, y):
                self._click()
                return True
        return False

    def _tap(self, key: str) -> None:
        self.down(key)
        self.hands.sleep(0.05)
        self.up(key)

    def _click(self) -> None:
        self.quick.press(True)
        self.hands.sleep(0.03)
        self.quick.press(False)

    def _glance(self, rect) -> np.ndarray:
        return self.eyes.screen.crop(rect, fresh=True)[0][::8, ::8].astype(np.int16)

    def _reacts(self, rect, before, seconds: float = 0.4) -> bool:
        """Does the picture there change within this time? The words of a start screen go away when the round begins."""
        end = self.clock() + seconds
        while self.clock() < end:
            now = self._glance(rect)
            if now.shape != before.shape or int((np.abs(now - before).max(axis=2) > 14).sum()) >= 40:
                return True
            self.hands.sleep(0.03)
        return False

    # --- seeing ---
    @property
    def size(self) -> tuple[int, int]:
        """How big the picture is that a program gets."""
        if self.known_size:
            return self.known_size
        w, h = self.area[2] - self.area[0], self.area[3] - self.area[1]
        k = EDGE / max(w, h)
        return round(w * k), round(h * k)

    def picture(self):
        self.hands.check()
        img, _ = self.eyes.screen.crop(self.area)
        count, when = self.eyes.screen.count, getattr(self.eyes.screen, "captured", 0.0) or self.clock()
        new, self.seen = count != self.seen, count
        if new:
            img = self.sharp.draw(np.ascontiguousarray(img))
            self.last = img if img.flags.owndata else img.copy()
            small = self.last[::12, ::12].astype(np.int16)
            if self.small is None or int((np.abs(small - self.small).max(axis=2) > 14).sum()) >= 2:
                self.small, self.moved = small, self.clock()
        return self.last, when, new

    def over(self) -> bool:
        """The round has ended, or cannot go on."""
        if self.ended:
            return True
        now = self.clock()
        if now - self.checked > 0.05:
            self.checked = now
            if desktop.foreground() != self.hwnd:
                self.why, self.ended = "another window came to the front", True
                return True
            if self.area and name_of(desktop.title(self.hwnd)) != self.title:
                self.why, self.ended = "the page changed", True
                return True
        if now - self.moved > self.STILL and now - self.asked > self.STILL:      # reading the page takes a while, so only when nothing moves
            self.asked = now
            scene = self.eyes.scene()
            if self.framed and scene.readable and scene.controls and not frame_of(scene):
                self.why, self.ended = "the game was closed", True
                return True
            self.ended = bool(_OVER.search(" ".join(words_near(scene, self.area).split())))
        return self.ended

    # --- acting ---
    def _mine(self) -> None:
        self.hands.check()
        if desktop.foreground() != self.hwnd:
            self.why, self.ended = "another window came to the front", True

    def _code(self, key: str) -> int:
        return self.codes.setdefault(key, parse_combo(key)[-1])

    def down(self, key: str) -> None:
        self._mine()
        if not self.ended:
            self.hands._own_key = time.perf_counter()
            self.hands._send(keys.key(self._code(key)))

    def up(self, key: str) -> None:
        self.hands._own_key = time.perf_counter()
        keys.post(keys.key(self._code(key), up=True))

    def _spot(self, x: float, y: float) -> tuple[int, int]:
        l, t, r, b = self.area
        w, h = self.size
        return min(max(round(l + (x + 0.5) * (r - l) / w), l + 1), r - 2), min(max(round(t + (y + 0.5) * (b - t) / h), t + 1), b - 2)

    def move(self, x: float, y: float) -> None:
        self._mine()
        if not self.ended:
            self.quick.move(*self._spot(x, y))

    def press(self, down: bool) -> None:
        self._mine()
        if down and (self.ended or desktop.root_at(*desktop.cursor()) != self.hwnd):
            return                                       # something lies on top of the game there
        self.quick.press(down)

    def sleep(self, seconds: float) -> None:
        self.hands.sleep(seconds)

    def clock(self) -> float:
        return time.perf_counter()
