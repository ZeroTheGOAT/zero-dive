"""Finding a game on a page, starting a round, and seeing that it is over. Without a real screen."""
import re
from types import SimpleNamespace

import numpy as np
import pytest

from zerodive import stage as st
from zerodive.agent import _PLAYS
from zerodive.eyes import Control, Scene
from zerodive.script import parse
from zerodive.stage import _CLICK, _OVER, _PRESS, _PRESS_START, _START, Stage, name_of, play_area, words_near
from zerodive.system import MAC

pytestmark = pytest.mark.skipif(MAC, reason="needs OpenCV")


def page(game=(300, 140, 1068, 908), ground=(18, 21, 28), colour=(90, 160, 220)):
    img = np.full((1000, 1400, 3), ground, np.uint8)
    img[60:61] = 50                                      # a line under the menu
    img[20:40, 30:200] = 230                             # the name of the site
    img[game[1]:game[3], game[0]:game[2]] = colour
    return img


@pytest.mark.parametrize("colour", [(90, 160, 220), (8, 9, 12), (255, 255, 255)])
def test_the_game_is_found_to_the_pixel(colour):
    assert play_area(page(colour=colour)) == (300, 140, 1068, 908)


def test_a_page_without_a_game():
    assert play_area(page(game=(0, 0, 0, 0))) is None and play_area(page(game=(300, 300, 380, 380))) is None


def test_the_name_comes_from_the_title():
    assert name_of("Balloon Guard - Brave") == name_of("Balloon Guard - Google Chrome") == "Balloon Guard" and name_of("") == "game"


def test_what_starts_and_what_ends_a_round():
    assert _PRESS.search("Press Enter to start")[1] == "Enter" and _PRESS.search("press [Space] to play") and not _PRESS.search("Hold Space over a sheep")
    for words in ("Start", "Play", "▶ Play", "Play again", "Try again", "New game", "Restart"):
        assert _START.fullmatch(words)
    for words in ("How to play", "Playlist", "Start free trial", "Leaderboard"):
        assert not _START.fullmatch(words)
    assert _OVER.search("Game complete") and _OVER.search("Press Enter to play again") and not _OVER.search("Move with Up and Down")


@pytest.mark.parametrize("words", ["Play this game please.", "Okay, and I want you to play this game, please.", "play the balloon guard game", "I want you to play this game. You have to shoot the balloon", "play it again",
                                   "can you win this round"])
def test_a_request_to_play(words):
    assert _PLAYS.search(words)


@pytest.mark.parametrize("words", ["play some music", "play the game of thrones song", "how do I play this game?", "open the game", "Do you know how to play this game?", "stop the game"])
def test_no_request_to_play(words):
    assert not _PLAYS.search(words)


def test_the_key_that_starts_is_not_the_key_that_fires():
    words = "Shoot the targets. Press Space to fire. Jump with Up. Tap or press Enter to start"
    assert _PRESS_START.search(words)[1] == "Enter"
    assert not _PRESS_START.search("Press Space to fire. Click to start")
    for words in ("Click to start", "Tap anywhere to begin", "Click to play again"):
        assert _CLICK.search(words)
    assert not _CLICK.search("Click to shoot down the birds.") and _OVER.search("Click to play again")


def test_the_command():
    assert parse("play").verb == "play" and parse("play").amount == 0 and parse("play 3").amount == 3


class Desk:
    """A window with a start screen, then a game, then an end screen."""

    def __init__(self, monkeypatch):
        self.now, self.count, self.state, self.sent, self.at, self.front = 0.0, 0, "menu", [], (0, 0), 7
        window = SimpleNamespace(hwnd=7, title="Balloon Guard - Brave", rect=(0, 0, 1400, 1000), exe="brave.exe")
        words = {"menu": ["Balloon Guard", "Move with Up and Down.", "Press Enter to start"], "play": ["Balloon Guard"], "end": ["Game complete", "Press Enter to play again"]}
        self.scene = lambda *_: Scene(window, [Control(n + 1, "text", w, (600, 400 + 40 * n, 800, 430 + 40 * n)) for n, w in enumerate(words[self.state])])
        self.screen = self
        monkeypatch.setattr(st.desktop, "foreground", lambda: self.front)
        monkeypatch.setattr(st.desktop, "title", lambda hwnd: window.title)
        monkeypatch.setattr(st.desktop, "root_at", lambda x, y: 7)
        monkeypatch.setattr(st.desktop, "cursor", lambda: self.at)
        monkeypatch.setattr(st.keys, "post", lambda *events: self.sent.append("up") or True)
        monkeypatch.setattr(st.time, "perf_counter", lambda: self.now)
        self.hands = SimpleNamespace(check=lambda: None, sleep=self.sleep, _send=self.send, _own_key=0.0)
        self.quick = SimpleNamespace(move=self.move, press=lambda d: self.sent.append("press" if d else "release"))

    captured = 0.0

    def sleep(self, s): self.now += s

    def send(self, *events):
        self.sent.append("down")
        if self.state != "play":
            self.state = "play"

    def move(self, x, y):
        self.at = x, y
        return True

    def crop(self, rect, fresh=False):
        self.count += 1
        img = page(colour=(90, 160, 220) if self.state == "play" else (8, 9, 12))
        if self.state == "play":
            img[400:440, 400 + int(self.now * 60) % 500:][:, :40] = 250, 40, 40
        l, t, r, b = rect
        return img[t:b, l:r], rect


def test_a_round_on_the_screen(monkeypatch):
    desk = Desk(monkeypatch)
    s = Stage(desk, desk.hands, desk.quick, lambda scene: (0, 0, 1400, 1000))
    words = s.begin()
    assert desk.state == "play" and s.game == "Balloon Guard" and "Move with Up and Down." in words
    assert s.area == (300, 140, 1068, 908) and s.size == (768, 768)
    img, _, new = s.picture()
    assert img.shape == (768, 768, 3) and new
    s.move(0, 767)
    assert desk.at == (301, 906)                         # never outside of the game
    for _ in range(60):
        desk.sleep(0.05)
        s.picture()
        assert not s.over()
    desk.state = "end"
    for _ in range(60):
        desk.sleep(0.05)
        s.picture()
    assert s.over() and not s.why


def test_a_round_that_runs_already_is_not_started_again(monkeypatch):
    desk = Desk(monkeypatch)
    s = Stage(desk, desk.hands, desk.quick, lambda scene: (0, 0, 1400, 1000))
    s.begin()
    assert not s.running and desk.sent                   # "Press Enter to start"
    desk.state, desk.sent = "play", []
    s.begin()
    assert s.running and not desk.sent                   # nothing on the page starts one
    desk.state, s.going = "end", True
    s.begin()
    assert s.running and not desk.sent                   # the user said that it runs


def test_it_stops_when_another_window_comes(monkeypatch):
    desk = Desk(monkeypatch)
    s = Stage(desk, desk.hands, desk.quick, lambda scene: (0, 0, 1400, 1000))
    s.begin()
    desk.front = 9
    desk.sleep(1)
    before = list(desk.sent)
    s.down("space")
    s.press(True)
    assert s.over() and "another window" in s.why and desk.sent == before


def test_words_without_links():
    scene = Scene(None, [Control(1, "link", "Leaderboard", (0, 0, 10, 10)), Control(2, "text", "Dodge rocks", (0, 0, 10, 10)), Control(3, "text", "Dodge rocks", (0, 0, 10, 10))])
    assert words_near(scene) == "Dodge rocks"


# --- a game in a small window on a page with many games ---------------------------------------
FRAME = ("document", "Balloon Guard", (300, 140, 1068, 908))


def listed(*more, title="QuickGameBench - Brave"):
    window = SimpleNamespace(hwnd=7, title=title, rect=(0, 0, 1400, 1000), exe="brave.exe")
    return Scene(window, [Control(n + 1, *c) for n, c in enumerate([("document", "QuickGameBench", (0, 80, 1400, 1000)), *more])])


@pytest.fixture
def learned(monkeypatch, tmp_path):
    """Skills for two games."""
    for name in ("balloon-guard", "star-corridor"):
        (tmp_path / f"{name}.game.json").write_text("{}")
    monkeypatch.setattr(st, "FOLDER", tmp_path)


def test_the_game_is_known_by_its_own_page_and_not_by_the_list(learned):
    assert st.game_of(listed(FRAME)) == "Balloon Guard" and st.frame_of(listed(FRAME)).rect == FRAME[2]
    assert st.game_of(listed(("document", "Some New Game", FRAME[2]))) == "Some New Game"                   # learned under its own name
    assert st.game_of(listed(title="Balloon Guard - Brave")) == "Balloon Guard"
    assert st.game_of(listed(("header", "Balloon Guard", (1100, 150, 1300, 180)))) == "Balloon Guard"


def test_a_list_of_games_is_no_game(learned):
    names = [("text", n, (10, 200 + 40 * i, 200, 230 + 40 * i)) for i, n in enumerate(("Balloon Guard", "Star Corridor"))]
    assert st.game_of(listed(*names)) == "QuickGameBench"
    assert st.game_of(listed(("link", "Balloon Guard", (10, 200, 200, 230)))) == "QuickGameBench"
    assert st.frame_of(listed(("document", "Advertisement", (0, 80, 300, 200)))) is None


class Popup(Desk):
    """The same game in a frame. The keyboard is with the page around it until it is clicked."""

    def __init__(self, monkeypatch, focused):
        super().__init__(monkeypatch)
        inner, self.focused, self.closed = self.scene, focused, False
        self.scene = lambda *_: listed(*([] if self.closed else [FRAME, *((c.role, c.name, c.rect) for c in inner().controls)]))
        monkeypatch.setattr(st.desktop, "title", lambda hwnd: "QuickGameBench - Brave")
        self.quick.press = self.press

    def press(self, down):
        self.sent.append("press" if down else "release")
        self.focused = True

    def send(self, *events):
        self.sent.append("down")
        if self.focused:
            self.state = "play"


@pytest.mark.parametrize("focused, sent", [(True, ["down", "up"]), (False, ["down", "up", "press", "release", "down", "up"])])
def test_the_start_key_reaches_a_game_in_a_frame(monkeypatch, focused, sent):
    desk = Popup(monkeypatch, focused)
    s = Stage(desk, desk.hands, desk.quick, lambda scene: (0, 80, 1400, 1000))
    s.known_size = 768, 768
    s.begin()
    assert desk.state == "play" and desk.sent == sent and s.area == FRAME[2] and s.game == "Balloon Guard"
    s.picture()
    assert not s.over()                                  # the title of the page is not the name of the game


def test_a_closed_frame_ends_the_round(monkeypatch):
    desk = Popup(monkeypatch, True)
    s = Stage(desk, desk.hands, desk.quick, lambda scene: (0, 80, 1400, 1000))
    s.known_size = 768, 768
    s.begin()
    desk.closed, desk.state = True, "menu"
    for _ in range(60):
        desk.sleep(0.05)
        s.picture()
        if s.over():
            break
    assert s.over() and s.why == "the game was closed"
