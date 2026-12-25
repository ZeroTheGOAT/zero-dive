"""Apps that paint their own buttons, and closing one that asks whether to save."""
from types import SimpleNamespace

import numpy as np
import pytest

from test_goal import control, make  # noqa: F401 - make is a fixture
from zerodive import runner as runner_module
from zerodive.agent import prompt_for
from zerodive.eyes import Scene
from zerodive.runner import Denied, Result, Runner, View, hides
from zerodive.script import parse

BARE = [control(1, "button", "Minimize"), control(4, "button", "Close")]
RICH = [control(i, "button", f"Button {i}") for i in range(1, 12)]


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.setattr("zerodive.runner.Apps._load", lambda self: self._ready.set())
    now = SimpleNamespace(controls=BARE)
    window = SimpleNamespace(hwnd=1, title="* (Unsaved) - Blender", exe="blender.exe", pid=7, rect=(0, 0, 1000, 800), cls="x")
    eyes = SimpleNamespace(scene=lambda *a, **k: Scene(window, now.controls))
    r = Runner(eyes, SimpleNamespace(sleep=lambda s: None, disarm=lambda: None, arm=lambda: None))
    r.settle, r.now, r.win = lambda s=0: None, now, window
    return r


def test_which_windows_hide_their_controls():
    assert hides(Scene(None, BARE)) and not hides(Scene(None, RICH))


def test_a_painted_button_is_found_by_its_words(runner):
    asked = []
    runner.locate = lambda words: asked.append(words) or (400, 300, 500, 340)
    assert runner._place(parse('click "Don\'t Save"').target)[:2] == (450, 320) and asked == ["Don't Save"]
    runner.now.controls = RICH
    assert runner._place(parse('click seen "a cat"').target)[:2] == (450, 320)


@pytest.mark.parametrize("said, asks", [
    ("Okay, close Blender, don't save this.", False), ("Click don\u2019t save.", False), ("close it without saving", False), ("Don't save it, just close it.", False),
    ("Close Blender.\nNo, discard it", False), ("Close Blender.", True), ("Close Blender and save it", True), ("Don't save it to the desktop, use my folder", True)])
def test_unsaved_work_is_only_thrown_away_when_the_user_said_so(runner, monkeypatch, said, asks):
    monkeypatch.setattr(runner_module.desktop, "foreground", lambda: 0)
    runner.confirm, runner.task = (lambda question: False), said
    if asks:
        with pytest.raises(Denied):
            runner._guard("click", "Don't Save")
    else:
        runner._guard("click", "Don't Save")


def test_gone_is_not_believed_when_the_app_tells_nothing(runner):
    gone = parse('expect gone "Save changes before closing?"')
    runner.locate = lambda words: (1, 1, 9, 9)
    assert (runner.do_expect(gone).status, runner.do_expect(gone).look) == ("fail", True)
    runner.locate = lambda words: None
    assert runner.do_expect(gone).status == "ok" and runner.do_expect(gone).proves
    runner.locate = None
    assert runner.do_expect(gone).status == "weak"


@pytest.fixture
def closing(runner, monkeypatch):
    """What the window does after a click on X: a list of pictures, and whether it is still there."""
    def build(pictures, shown=lambda: True, windows=lambda: [1]):
        left = list(pictures)
        runner.eyes.screen = SimpleNamespace(thumb=lambda rect: np.full((10, 10, 3), left.pop(0) if len(left) > 1 else left[0], np.int16))
        runner.window, runner._press_corner = (lambda name: runner.win), (lambda hwnd, which: True)
        for name, value in {"shown": lambda hwnd: shown(), "activate": lambda hwnd: True, "frame_rect": lambda hwnd: (0, 0, 9, 9),
                            "windows": lambda **k: [SimpleNamespace(hwnd=h, pid=7) for h in windows()]}.items():
            monkeypatch.setattr(runner_module.desktop, name, value)
        return runner.do_close(parse('close "Blender"'))
    return build


def test_a_question_painted_in_the_window_is_noticed(closing):
    got = closing([0, 0, 200])
    assert got.status == "fail" and got.look and "save" in got.note


def test_a_question_in_its_own_window_is_noticed(closing):
    count = iter(range(99))
    got = closing([0], windows=lambda: [1] if next(count) < 1 else [1, 2])
    assert got.status == "fail" and got.look


def test_a_window_that_fades_away_is_closed(closing):
    count = iter(range(99))
    assert closing([0, 200, 100, 50], shown=lambda: next(count) < 3).status == "ok"


def test_after_the_question_the_model_gets_a_picture(make):  # noqa: F811
    a = make('close "Blender"\ndone "Closed."\n', 'click "Don\'t Save"\ndone "Closed without saving."\n')
    a.runner.run = lambda action: Result("fail", "it asks something", look=True) if action.verb == "close" else Result("ok", "that closed it", proves=True)
    assert a.run("close the thing and do not save").status == "done"
    assert [seen for _, seen, _ in a.model.asked] == [False, True]


def test_blind_steps_are_held_back_for_a_look(make):  # noqa: F811
    steps = "".join(f'press s\ntype "{n}"\npress enter\n' for n in range(10))
    a = make(steps, 'done "Built."\n', 'done "Built."\n', controls=BARE)
    did = []
    a.runner.run = lambda action: did.append(action.raw) or Result("weak", "the picture changed")
    a.run("build a house")
    assert len(did) == 6 and "held back" in a.model.asked[1][0]


def test_the_model_is_told_the_size_when_it_counts_pixels(make):  # noqa: F811
    assert "1600 x 967 pixels" in prompt_for("", "x", "", "", "s", (1600, 967)) and "pixels" not in prompt_for("", "x", "", "", "s", True)
    a = make('done "ok"\n', controls=BARE)
    a.model.scale = "px"
    a.run("what is this?")
    assert "1600 x 900 pixels" in a.model.asked[0][0] and isinstance(a.runner.view, View)
