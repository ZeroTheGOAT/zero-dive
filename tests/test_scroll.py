"""Scrolling to words or to an end, in the part of the window that scrolls, and what the mouse does on the way."""
from types import SimpleNamespace

import numpy as np
import pytest

from zerodive import hands as hands_module
from zerodive import runner as runner_module
from zerodive.eyes import Control, Pane, Scene
from zerodive.hands import Hands
from zerodive.runner import Runner
from zerodive.script import BadLine, Target, parse
from zerodive.system import LINUX, MAC

WINDOW = (0, 0, 1000, 800)
LIST = (0, 100, 300, 700)            # a list at the left; the middle of the window does not scroll


class Page:
    """A list of rows, 100 pixels for each notch of the wheel. `tells`: the program says how far it is."""

    def __init__(self, rows, at=0, tells=True):
        self.rows, self.at, self.tells, self.wheel = rows, at, tells, []
        self.most = max(0, len(rows) * 50 - 600)
        self.window = SimpleNamespace(hwnd=1, title="Shop", exe="shop.exe", rect=WINDOW, cls="x")

    def controls(self, whole=False):
        out = [Control(1, "document", "Shop with Refunds", WINDOW), Control(2, "button", "Menu", (400, 10, 460, 40))]
        for n, name in enumerate(self.rows):
            top = 100 + n * 50 - self.at
            if whole or top < 700 and top + 40 > 100:
                out.append(Control(len(out) + 1, "listitem", name, (0, top, 300, top + 40)))
        return out

    def scene(self, *a, **k):
        far = 100 * self.at / self.most if self.most and self.tells else None
        return Scene(self.window, self.controls(), panes=[Pane(LIST, far, None, "v")])

    def thumb(self, rect):
        return np.full((20, 20, 3), self.at // 50 * 37 % 256, np.int16)

    def scroll(self, x, y, dx=0, dy=0):
        self.wheel.append((x, y, dy))
        if LIST[0] <= x < LIST[2] and LIST[1] <= y < LIST[3]:
            self.at = min(max(self.at - 100 * dy, 0), self.most)


@pytest.fixture
def shop(monkeypatch):
    monkeypatch.setattr(runner_module.desktop, "scale", lambda: 1.0)
    monkeypatch.setattr(Runner, "_ready", lambda self: None)
    monkeypatch.setattr(Runner, "_come_to_rest", lambda self, area: self.eyes.screen.thumb(area))

    def build(*args, **kw):
        page, r = Page(*args, **kw), Runner.__new__(Runner)
        r.eyes = SimpleNamespace(scene=page.scene, screen=page, whole=lambda hwnd: page.controls(whole=True))
        r.hands = SimpleNamespace(scroll=page.scroll, sleep=lambda s: None, move=lambda x, y: None)
        r.allowed = SimpleNamespace(barred=set())
        return r, page
    return build


ROWS = [f"Item {n}" for n in range(1, 101)] + ["Refunds"] + [f"More {n}" for n in range(100)]


@pytest.mark.parametrize("line,way,words,target", [
    ('scroll to "Refunds"', "", ("to", "Refunds"), None),
    ('scroll down to "Refunds"', "down", ("to", "Refunds"), None),
    ('scroll up until link "Refunds"', "up", ("to", "Refunds"), None),
    ('scroll to "Refunds" #9', "", ("to", "Refunds"), Target(id=9)),
    ("scroll bottom", "down", ("end",), None),
    ("scroll to the top", "up", ("end",), None),
    ("scroll down to the end #4", "down", ("end",), Target(id=4)),
    ("scroll right to the end", "right", ("end",), None),
    ('scroll down 5 "Results"', "down", (), Target(name="Results")),
])
def test_the_line(line, way, words, target):
    a = parse(line)
    assert (a.text, a.words, a.target) == (way, words, target)


def test_empty_words_are_no_place():
    with pytest.raises(BadLine):
        parse('scroll to " "')


def test_scrolls_to_the_words_in_the_part_that_scrolls(shop):
    r, page = shop(ROWS)
    result = r.do_scroll(parse('scroll to "refunds"'))
    assert result.status == "ok" and "Refunds" in result.note
    assert any(c.name == "Refunds" for c in page.controls())
    assert all(LIST[0] <= x < LIST[2] for x, _, _ in page.wheel)          # not the middle of the window


@pytest.mark.skipif(MAC, reason="a Mac tells only about what is in sight")
def test_finds_out_that_the_words_are_further_up(shop):
    r, page = shop(ROWS, at=8000)
    assert r.do_scroll(parse('scroll to "Refunds"')).status == "ok"
    assert all(dy > 0 for _, _, dy in page.wheel)


def test_does_not_scroll_when_the_words_are_there(shop):
    r, page = shop(ROWS)
    assert "already" in r.do_scroll(parse('scroll to "Item 3"')).note and not page.wheel


@pytest.mark.parametrize("tells", [True, False])
def test_words_that_never_come(shop, tells):
    r, page = shop(ROWS, tells=tells)
    result = r.do_scroll(parse('scroll to "Item 777"'))
    assert result.status == "fail" and "bottom" in result.note and page.at == page.most


@pytest.mark.parametrize("tells", [True, False])
def test_to_the_ends(shop, tells):
    r, page = shop(ROWS, tells=tells)
    assert r.do_scroll(parse("scroll bottom")).note == "at the bottom now" and page.at == page.most
    assert r.do_scroll(parse("scroll top")).note == "at the top now" and page.at == 0
    assert r.do_scroll(parse("scroll top")).status == ("ok" if tells else "fail")


def test_a_page_that_loads_more(shop):
    r, page = shop(ROWS[:40])
    rest = [ROWS[40:120]]

    def sleep(seconds):
        if page.at == page.most and rest:
            page.rows = page.rows + rest.pop()
            page.most = len(page.rows) * 50 - 600
    r.hands.sleep = sleep
    assert r.do_scroll(parse('scroll down to "Refunds"')).status == "ok"


@pytest.mark.parametrize("line", ['scroll to "Refunds"', "scroll bottom"])
def test_not_the_way_the_user_forbade(shop, line):
    r, page = shop(ROWS)
    r.allowed.barred = {"down"}
    assert r.do_scroll(parse(line)).status == "fail" and not page.wheel


def test_the_pane():
    outer, inner, wide = Pane((0, 0, 1000, 800), 10, None, "v"), Pane((100, 100, 300, 300), 20, None, "v"), Pane((0, 0, 1000, 900), None, 5, "h")
    scene = Scene(None, panes=[inner, outer, wide])
    assert Runner._pane(scene, "down") is outer and Runner._pane(scene, "left") is wide
    assert Runner._pane(scene, "down", (200, 200)) is inner and Runner._pane(scene, "down", (1500, 200)) is None


def test_a_short_way_takes_less_time(monkeypatch):
    monkeypatch.setattr(hands_module.desktop, "cursor", lambda: (100, 100))
    monkeypatch.setattr(hands_module.desktop, "virtual_screen", lambda: (0, 0, 4000, 2000))
    h, clock, steps = Hands(watch_user=False), [0.0], []
    monkeypatch.setattr(hands_module, "time", SimpleNamespace(perf_counter=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    h._yield = lambda: None
    h._step = lambda x, y: steps.append((x, y))
    h.move = lambda x, y: None

    def took(*a):
        start = clock[0]
        h.glide(*a)
        return clock[0] - start
    assert 0.03 < took(200, 100) < 0.06 and steps[-1] == (200, 100)
    assert 0.08 < took(3000, 1000) < 0.11
    assert 0.28 < took(200, 100, 0.3) < 0.32


@pytest.mark.skipif(MAC or LINUX, reason="Windows only")
def test_a_mouse_for_the_left_hand(monkeypatch):
    from zerodive import win_input
    flags = lambda name: [win_input.button(name, down, 0, 0).mi.flags for down in (True, False)]
    left, right, middle = flags("left"), flags("right"), flags("middle")
    monkeypatch.setattr(win_input, "swapped", lambda: not win_input.win32.user32.GetSystemMetrics(23))
    assert (flags("left"), flags("right"), flags("middle")) == (right, left, middle)


@pytest.mark.skipif(MAC or LINUX, reason="Windows only")
def test_our_own_text_is_not_the_user_typing():
    from zerodive import win_input
    assert 0xE7 not in win_input._TYPED and ord("A") in win_input._TYPED
