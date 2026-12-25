"""The system is asked what is on the screen. A screenshot is only the fallback, and only for the request that needs it."""
from types import SimpleNamespace

import pytest

from test_goal import control, make  # noqa: F401 - make is a fixture
from zerodive import agent as agent_module
from zerodive.agent import REPEAT_WITHIN, doubts
from zerodive.eyes import Scene, hides, tells_nothing
from zerodive.runner import Result, Runner, Unseen
from zerodive.script import parse


def seen(a):
    return [image for _, image, _ in a.model.asked]


def test_only_the_repeated_or_corrected_request_gets_a_screenshot(make):  # noqa: F811
    a = make(*['click "Button 1"\ndone "ok"\n'] * 6)
    for words in ("press button 1", "Press the button 1, please.", "press button 2", "No, the other one", "press button 3", "what is this?"):
        a.run(words)
    assert seen(a) == [False, True, False, True, False, False]
    assert "repeated the last request" in a.model.asked[1][0] and "repeated the last request" not in a.model.asked[2][0]
    assert a.eyes.screen.taken == 2


def test_the_whole_repeated_request_keeps_its_eyes(make):  # noqa: F811
    a = make('done "a"\n', 'click "Button 1"\nexpect "x"\n', 'done "b"\n', 'done "c"\n')
    a.run("press it all")
    a.runner.run = lambda action: Result("fail", "no")
    a.run("press it all")
    a.run("something else")
    assert seen(a) == [False, True, True, False]


def test_drawing_goals_and_photos_ask_the_system_first_too(make):  # noqa: F811
    a = make('mark #1 "x"\ndone "a"\n', controls=[control(1, "image", "photo", (0, 0, 1200, 800)), control(2, "button", "Save")])
    a.run("circle the save button")
    assert seen(a) == [False]


def test_two_failures_bring_a_screenshot(make):  # noqa: F811
    a = make('click "x"\n', 'click "y"\n', 'done "a"\n')
    a.runner.run = lambda action: Result("fail", "not there")
    a.run("press x")
    assert seen(a) == [False, False, True]


def test_an_app_that_reports_nothing_gets_one_at_once(make):  # noqa: F811
    a = make('done "a"\n', controls=[control(1, "button", "Close")])
    a.run("render it")
    assert seen(a) == [True]


def test_a_model_without_eyes_gets_none(make):  # noqa: F811
    a = make('done "a"\n', 'done "b"\n')
    a.model.vision = False
    a.run("press x")
    a.run("press x")
    assert seen(a) == [False, False]


def test_a_repeated_quick_command_goes_to_the_model(make, monkeypatch):  # noqa: F811
    monkeypatch.setattr(agent_module.desktop, "foreground", lambda: 0)
    a = make('done "a"\n')
    a.runner.apps = SimpleNamespace(find=lambda name: ("Brave", "id"))
    a.run("open Brave")
    assert not a.model.asked
    a.run("Open Brave!")
    assert seen(a) == [True]


@pytest.mark.parametrize("words", [
    "That's wrong.", "that\u2019s not what I asked", "You clicked the wrong button", "You made a mistake", "It didn't work", "Nothing happened",
    "No, the left one", "Not that one", "Try again", "do it again", "I said close the tab", "You didn't click it", "wrong", "Okay, you missed it"])
def test_these_say_it_went_wrong(words):
    assert doubts(words, "click save") and not doubts(words, "")


@pytest.mark.parametrize("words", [
    "Open the calculator", "type that is wrong", "What is 47 times 12?", "No thanks", "Click next", "Write you made a mistake", "Open notes"])
def test_these_do_not(words):
    assert not doubts(words, "click save")


def test_the_same_words_much_later_are_a_new_request():
    assert doubts("Close the notes, please", "close notes", 10) and not doubts("close notes", "close notes", REPEAT_WITHIN + 1)
    assert doubts("\u0938\u0947\u0935 \u0915\u0930\u094b", "\u0938\u0947\u0935 \u0915\u0930\u094b")


def scene(*controls, title="Game"):
    return Scene(SimpleNamespace(title=title), list(controls))


def test_what_counts_as_telling_nothing():
    menu = [control(n, "menuitem", name) for n, name in enumerate(("Apple", "File", "Edit", "View", "Go", "Window", "Help", "Tools", "More"), 5)]
    for c in menu:
        c.hwnd = -7                          # the menu bar of a Mac belongs to the app, not to the window
    frame = [control(1, "button", "close button"), control(2, "button", "full screen button"), control(3, "text", "Game"), control(4, "button", "Minimize")]
    page = control(20, "document", "Game")
    page.value = "https://example.com/"
    assert tells_nothing(scene(*frame, page, *menu)) and hides(scene(*frame, *menu))
    for one in (control(30, "button", "Don't Save"), control(30, "document", ""), control(30, "edit", ""), control(30, "text", "Saved"), control(30, "menuitem", "File")):
        assert not tells_nothing(scene(*frame, one))
    assert tells_nothing(Scene(None, [control(1, "button", "OK")], readable=False))


def test_a_position_without_a_screenshot_brings_one():
    r = Runner.__new__(Runner)
    r.view = None
    with pytest.raises(Unseen):
        r._spot((1, 2))
    with pytest.raises(Unseen):
        r._place(parse("click 100,200").target)
