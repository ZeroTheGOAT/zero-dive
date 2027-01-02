""""Play this game" means the game on the screen, however it was worded or misheard. No network or desktop access."""
from types import SimpleNamespace

import numpy as np
import pytest

from test_goal import control, make  # noqa: F401 - make is a fixture
from test_live import visual  # noqa: F401 - a fixture
from zerodive import benchmark
from zerodive import reflex as reflex_module
from zerodive.eyes import Scene
from zerodive.reflex import Reflex
from zerodive.result import Miss, Result
from zerodive.script import parse
from zerodive.system import MAC

WINDOW = SimpleNamespace(hwnd=1, title="Human Benchmark - Aim Trainer - Brave", exe="brave.exe", pid=7, rect=(0, 0, 900, 700), cls="x")


def scene(*controls):
    return Scene(WINDOW, [control(1, "document", "Human Benchmark - Aim Trainer", rect=(0, 0, 900, 700)), *controls])


@pytest.mark.parametrize("words", [
    "Uh, can you play this game?", "Play this game properly.", "Play fast.", "Play.", "Play this game again, fast.", "Aim trainer game. Play properly."])
def test_more_ways_to_ask(words):
    assert benchmark.requested(words, "aim")
    assert not benchmark.requested("Don't " + words, "aim")
    assert not benchmark.requested(words + " but wait for me", "aim")


@pytest.mark.parametrize("words", ["Laser game.", "Open Brave.", "Do fast.", "Play some music.", "Why did you play this game?", "Play the chimp test."])
def test_other_words_are_left_to_the_model(words):
    assert not benchmark.requested(words, "aim")


# --- the model has seen the game and writes play, or aim ---------------------------------------
@pytest.mark.parametrize("line", ["play", "aim"])
def test_the_player_is_chosen_by_what_is_on_the_screen(monkeypatch, line):
    monkeypatch.setattr(reflex_module, "MAC", False)
    monkeypatch.setattr(reflex_module.desktop, "running_games", lambda: [], raising=False)
    now, played = scene(), []
    r = object.__new__(Reflex)
    r._ready, r.eyes = lambda: None, SimpleNamespace(scene=lambda: now)
    r.do_benchmark = lambda a: played.append((a.text, r.seen is now)) or Result("ok", "played")
    assert getattr(r, "do_" + line)(parse(line)).note == "played"
    assert played == [("aim", True)]


def test_a_misheard_request_tells_the_model_which_game_it_sees(visual, monkeypatch):
    from zerodive import agent as module
    monkeypatch.setattr(module, "MAC", False)
    agent = visual("play\n", 'done "Played it."\n')
    monkeypatch.setattr(module.benchmark, "page", lambda s: "aim")
    did = []
    monkeypatch.setattr(agent.runner, "run", lambda a: did.append(a.raw) or Result("ok", "Score 400", proves=True))
    out = agent.run("Livid. Plays his game.")
    assert did == ["play"] and out.status == "done"
    assert "Aim Trainer of Human Benchmark" in agent.model.asked[0][0]
    assert all("Aim Trainer of Human Benchmark" not in asked[0] for asked in agent.model.asked[1:])      # it is not played twice


def test_the_answer_to_a_question_starts_the_game(visual, monkeypatch):
    from zerodive import agent as module
    monkeypatch.setattr(module, "MAC", False)
    agent = visual('ask "What do you mean by laser game?"\n')
    agent.ask = lambda question: "Play this game."
    monkeypatch.setattr(module.benchmark, "page", lambda s: "aim")
    did = []
    monkeypatch.setattr(agent.runner, "run", lambda a: did.append(a.raw) or Result("ok", "Score 400", proves=True))
    out = agent.run("Laser game.")
    assert did == ["play benchmark aim"] and out.status == "done" and out.calls == 1


# --- tests that have already begun -------------------------------------------------------------
class AimPage:
    """The page of the aim test: 30 targets after the first click. `deaf`: clicks that do not count. `ring`: the colour of its thin line."""

    def __init__(self, left=None, deaf=(), ring=(255, 255, 255)):
        self.left, self.deaf, self.clicks, self.ring = left, set(deaf), 0, ring

    def frame(self):
        import cv2
        img = np.full((400, 600, 3), (43, 135, 209), np.uint8)
        if self.left != 0:
            cv2.circle(img, (150 + 9 * (self.left or 0), 200), 50, (150, 195, 232), -1)
            cv2.circle(img, (150 + 9 * (self.left or 0), 200), 50, self.ring, 2)
        return img

    def read(self):
        if self.left is None:
            return [control(2, "text", "Aim Trainer")]
        if self.left == 0:
            return [control(2, "text", "Average time per target"), control(3, "text", "400ms"), control(4, "button", "Save score")]
        return [control(2, "text", "Remaining"), control(3, "text", str(self.left))]

    def click(self, point):
        self.clicks += 1
        if self.clicks not in self.deaf:
            self.left = 30 if self.left is None else self.left - 1


def aim(page, monkeypatch):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(benchmark.time, "monotonic", lambda: clock.now)
    run = object.__new__(benchmark.TestRun)
    run.sleep = lambda s: setattr(clock, "now", clock.now + s)
    run.region, run.frame, run.read, run.click = (0, 0, 600, 400), page.frame, page.read, page.click
    return run.aim()


@pytest.mark.parametrize("left, deaf, clicks", [(None, (), 31), (30, (), 30), (12, (), 12), (None, (1, 2, 9), 34)])
@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_aim_goes_on_from_where_the_test_is(monkeypatch, left, deaf, clicks):
    page = AimPage(left, deaf)
    assert "400ms" in aim(page, monkeypatch) and page.clicks == clicks


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_aim_sees_a_target_with_a_faint_ring(monkeypatch):
    page = AimPage(ring=(205, 225, 240))
    assert "400ms" in aim(page, monkeypatch) and page.clicks == 31


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_aim_stops_when_clicks_never_count(monkeypatch):
    page = AimPage(deaf=range(1, 100))
    with pytest.raises(Miss, match="target 1 registered"):
        aim(page, monkeypatch)
    assert page.clicks == 3


@pytest.mark.parametrize("continues", [False, True])
def test_chimp_goes_on_with_the_squares_that_are_there(monkeypatch, continues):
    monkeypatch.setitem(benchmark.LIMITS, "chimp", 4)       # up to seven squares
    state = SimpleNamespace(count=6, next=1, pause=continues)

    def read():
        if state.pause:
            return [control(2, "text", "NUMBERS"), control(3, "text", str(state.count)), control(4, "button", "Continue")]
        return [control(9 + n, "text", str(n), rect=(n * 50, 0, n * 50 + 40, 40)) for n in range(state.next, state.count + 1)] if state.next == 1 else []

    def click(point):
        if state.pause:
            state.pause = False
            return
        assert point[0] == state.next * 50 + 20
        state.next += 1
        if state.next > state.count:
            state.count, state.next, state.pause = state.count + 1, 1, True
    run = object.__new__(benchmark.TestRun)
    run.sleep, run.read, run.click = lambda s: None, read, click
    assert run.chimp(run.board()) == "Cleared 7 squares."


def test_a_running_memory_test_is_not_reset_without_being_asked(monkeypatch):
    run = object.__new__(benchmark.TestRun)
    run.kind, run.window = "memory", WINDOW
    run.runner = SimpleNamespace(_ready=lambda: None, watch=SimpleNamespace(), seen=scene(control(2, "text", "Lives")), task="Play this game.")
    run.hands = SimpleNamespace(press=lambda key: pytest.fail("reloaded the page"))
    with pytest.raises(Miss, match="already running"):
        run.play()
