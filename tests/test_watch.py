"""Noticing what comes up by itself, taking things back, and the microphone's time."""
import re
import time
from types import SimpleNamespace

import numpy as np
import pytest

from test_goal import control, make  # noqa: F401 - make is a fixture
from zerodive import undo as undo_module
from zerodive import watch as watch_module
from zerodive.agent import STOPPED, simple_command
from zerodive.eyes import Scene
from zerodive.runner import Result, Runner
from zerodive.script import parse
from zerodive.watch import Surprise, Watch, alarming, asks
from zerodive.window import Window


def window(hwnd, title="Form", pid=7, cls="x", exe="form.exe"):
    values = {"hwnd": hwnd, "title": title, "exe": exe, "cls": cls, "pid": pid, "rect": (0, 0, 900, 700)}
    return Window(**{f: values[f] for f in Window.__dataclass_fields__})


FORM = [control(i, "button", f"Button {i}") for i in range(1, 12)] + [control(12, "edit", "Name")]
BOX = [control(1, "text", "The disk is full."), control(2, "button", "OK"), control(3, "button", "Close")]


@pytest.fixture
def pc(monkeypatch):
    """A pretend desktop: the windows front to back, and what each of them holds."""
    pc = SimpleNamespace(open=[window(1)], inside={1: FORM}, picture=0)
    pc.eyes = SimpleNamespace(scene=lambda *a, hwnd=0, **k: Scene(next((w for w in pc.open if w.hwnd == (hwnd or pc.open[0].hwnd)), None), pc.inside[hwnd or pc.open[0].hwnd]),
                              screen=SimpleNamespace(thumb=lambda r: np.full((9, 9, 3), pc.picture, np.int16)))
    find = lambda h: next((w for w in pc.open if w.hwnd == h), None)
    for name, value in {"windows": lambda *a, **k: list(pc.open), "foreground": lambda: pc.open[0].hwnd, "pid_of": lambda h: find(h).pid if find(h) else 0,
                        "title": lambda h: find(h).title if find(h) else "", "class_name": lambda h: find(h).cls if find(h) else "",
                        "shown": lambda h: bool(find(h)), "exists": lambda h: bool(find(h)), "describe": find, "OWN_PIDS": set()}.items():
        monkeypatch.setattr(watch_module.desktop, name, value)
    pc.watch = Watch(pc.eyes, lambda s: None)
    pc.watch.start()
    pc.watch.begin(pc.eyes.scene())

    def pop(w, controls):
        pc.open.insert(0, w)
        pc.inside[w.hwnd] = controls
    pc.pop = pop
    return pc


def test_nothing_new_is_nothing_said(pc):
    assert pc.watch.check(parse('click "Button 1"')) == ""


def test_an_error_box_holds_back_the_plan_once(pc):
    pc.watch.acts(parse('click "Button 1"'))
    pc.pop(window(2, "Error"), BOX)
    said = pc.watch.check(parse('done "Saved."'))
    assert "The disk is full." in said and '"OK"' in said
    assert pc.watch.check(parse('done "Saved."')) == ""


def test_a_window_that_was_asked_for_is_no_surprise(pc):
    pc.watch.acts(parse('click "Save as"'))
    pc.pop(window(2, "Save As"), [control(1, "edit", "File name"), control(2, "button", "Save"), control(3, "button", "Cancel")])
    assert pc.watch.check(parse('type "report\\n"')) == ""


def test_the_plan_may_know_the_question(pc):
    pc.watch.acts(parse("close"))
    pc.pop(window(2, "Form"), [control(1, "text", "Save changes?"), control(2, "button", "Save"), control(3, "button", "Don\u2019t Save")])
    assert pc.watch.check(parse('click "Don\'t Save"')) == ""


def test_a_window_that_comes_by_itself(pc):
    pc.watch.acts(parse('type "hello"'))
    pc.pop(window(2, "Welcome tour", pid=9), [control(1, "edit", "Email"), control(2, "button", "Join")])
    assert "Welcome tour" in pc.watch.check(parse('click "Button 2"'))


@pytest.mark.parametrize("w, behind", [(window(2, "New notification", 9, "Windows.UI.Core.CoreWindow"), False), (window(2, "Other app", 9), True)])
def test_what_is_not_in_the_way(pc, w, behind):
    pc.pop(w, BOX)
    if behind:
        pc.open.reverse()
    assert pc.watch.check(parse('click "Button 2"')) == ""


def test_a_question_behind_the_window_is_told_with_the_next_picture(pc):
    pc.open.append(window(2, "Form - question"))
    pc.inside[2] = BOX
    said = pc.watch.begin(pc.eyes.scene())
    assert "not in front" in said and "The disk is full." in said


def test_a_message_inside_the_window(pc):
    pc.watch.acts(parse('click "Send form"'))
    pc.inside[1] = FORM + [control(13, "text", "Email address is required")]
    assert "is required" in pc.watch.check(parse('done "Sent."'))
    pc.inside[1] = pc.inside[1] + [control(14, "text", "Wrong answer, try again")]
    assert pc.watch.check(parse('click "Button 2"'), inside=False) == ""


def test_another_page_is_not_a_message(pc):
    pc.open[0] = window(1, "News")
    pc.inside[1] = FORM + [control(13, "text", "Rocket launch failed")]
    assert pc.watch.check(parse('done "Open."')) == ""


def test_a_painted_message_is_seen_in_the_picture(pc):
    pc.inside[1] = []
    pc.watch.begin(pc.eyes.scene())
    pc.picture = 200
    assert "picture" in pc.watch.check(parse("click 5,5"))
    pc.watch.begin(pc.eyes.scene())
    pc.watch.acts(parse("click 5,5"))
    pc.picture = 90                                  # that was the click itself
    assert pc.watch.check(parse("click 6,6")) == ""


def test_letters_do_not_go_into_a_window_that_comes_up(pc):
    pc.watch.typing_in = 1
    pc.watch.typing()
    pc.pop(window(2, "Update"), BOX)
    pc.watch._looked = 0
    with pytest.raises(Surprise):
        pc.watch.typing()


def test_words():
    assert alarming("Couldn\u2019t save the file") and alarming("2 errors") and not alarming("0 errors, 0 warnings") and not alarming("Saved")
    assert asks(Scene(None, BOX)) and not asks(Scene(None, FORM)) and not asks(Scene(None, BOX[2:]))


def test_the_agent_stops_its_plan_and_looks(make):  # noqa: F811
    a = make('click "Save"\nclick "Next"\ndone "Saved."\n', 'done "It says the disk is full."\n')
    did, ups = [], ["", "A window came up: Error", ""]
    a.runner.run = lambda action: did.append(action.raw) or Result("ok", "fine", proves=True)
    a.runner.watch.check = lambda action, inside=True: ups.pop(0) if ups else ""
    out = a.run("save it and go on")
    assert did == ['click "Save"'] and out.answer == "It says the disk is full."
    assert "A window came up: Error" in a.model.asked[1][0] and not a.model.asked[1][1]      # its words are on the list, so no screenshot


@pytest.mark.parametrize("name, yes", [("Upload finished", True), ("Upload not finished", False), ("Upload started", False)])
def test_waiting_for_the_users_words(name, yes):
    assert Runner._says_so(Scene(None, [control(1, "text", name)]), "the upload is finished", set()) is yes
    assert not Runner._says_so(Scene(None, [control(1, "text", name)]), "the upload is finished", {name})


def test_close_never_takes_another_window(pc, runner, monkeypatch):
    pc.open.insert(0, window(5, ""))                 # in front, and without a title
    pc.inside[5] = []
    assert runner.window("").hwnd == 5
    undo_module.desktop.OWN_PIDS.add(8)              # our own bar has the keyboard, and is never on the list: the window behind it is meant
    monkeypatch.setattr(undo_module.desktop, "foreground", lambda: 6)
    monkeypatch.setattr(undo_module.desktop, "pid_of", lambda h: 8 if h == 6 else 7)
    assert runner.window("").hwnd == 5


# --- undo -------------------------------------------------------------------------------------
@pytest.mark.parametrize("said, yes", [("Undo that.", True), ("okay, undo it please", True), ("undo", True), ("Take that back.", True), ("put it back the way it was", True),
                                       ("undo the last step", True), ("undo the bold in the title", False), ("put it back in the folder", False), ("take it", False)])
def test_what_means_undo(said, yes):
    assert (simple_command(said) == ("undo", "")) is yes


@pytest.fixture
def runner(pc, monkeypatch):
    monkeypatch.setattr("zerodive.runner.Apps._load", lambda self: self._ready.set())
    pc.small, pc.keys = set(), []
    monkeypatch.setattr(undo_module.desktop, "minimized", lambda h: h in pc.small)
    monkeypatch.setattr(undo_module.desktop, "maximized", lambda h: False)
    monkeypatch.setattr(undo_module.desktop, "blocks_input", lambda h: False)

    def activate(h, *_):
        pc.small.discard(h)
        pc.open.sort(key=lambda w: w.hwnd != h)
        return True
    monkeypatch.setattr(undo_module.desktop, "activate", activate)
    hands = SimpleNamespace(sleep=lambda s: None, disarm=lambda: None, arm=lambda: None, check=lambda: None, give_way=lambda: None, regain=lambda: None,
                            meddled=False, sent=0, press=pc.keys.append, click=lambda *a: None, glide=lambda *a: None)
    r = Runner(pc.eyes, hands)
    r.do_minimize = lambda a: (pc.small.add(1), Result("ok", "minimized"))[1]
    r.steps.next_request()
    return r


def test_minimize_is_taken_back(pc, runner):
    runner.run(parse('minimize "Form"'))
    assert pc.small == {1}
    runner.steps.next_request()
    got = runner.run(parse("undo"))
    assert got.status == "ok" and got.proves and not pc.small and "minimized" in got.note
    assert runner.run(parse("undo")).status == "fail" and not runner.steps.list


def test_only_the_last_request_is_taken_back_newest_step_first(runner):
    order = []
    for request, words in ((1, "a"), (2, "b"), (2, "c")):
        runner.steps.list.append(undo_module.Step(request, words, lambda words=words: order.append(words)))
    runner.steps.request = 3
    assert runner.steps.undo()[0] and order == ["c", "b"]
    assert runner.steps.undo()[0] and order == ["c", "b", "a"]


def test_what_only_the_program_can_undo_is_left_to_the_model(runner):
    order = []
    runner.steps.list += [undo_module.Step(1, "typed", lambda: order.append(1)), undo_module.Step(1, "x", None, 'click "Bold"'), undo_module.Step(1, "y", lambda: order.append(2))]
    good, words = runner.steps.undo()
    assert not good and order == [2] and 'click "Bold"' in words and "1 earlier step of" in words
    assert runner.steps.undo()[0] and order == [2, 1]


def test_text_is_put_back_only_when_nobody_changed_it(pc, runner):
    field = control(12, "edit", "Name")
    f = undo_module.Field(pc.open[0], field, "Ann", "Sam")
    now = SimpleNamespace(value="Sam")

    def show():
        import dataclasses
        pc.inside[1] = FORM[:-1] + [dataclasses.replace(field, value=now.value, focused=True)]
    show()
    runner.hands.insert = lambda text: (setattr(now, "value", text), show(), True)[2]
    runner.steps._restore(f)
    assert now.value == "Ann"
    now.value = "Sam and Bob"
    show()
    with pytest.raises(undo_module.CannotUndo):
        runner.steps._restore(f)
    assert now.value == "Sam and Bob"


def test_keys_that_only_move_are_not_steps(runner):
    assert runner.steps.before(parse("press down 3")) is None and runner.steps.before(parse("press ctrl+c")) is None
    assert runner.steps.before(parse("press ctrl+b")) is not None and runner.steps.before(parse('expect "x"')) is None


def test_undo_needs_no_model_and_ends_the_running_task(make):  # noqa: F811
    a = make('done "x"\n')
    a.runner.run = lambda action: Result("ok", "I took back what I did: minimized Form", proves=True)
    a.runner.steps.list.append(undo_module.Step(0, "minimized Form", lambda: None))
    a.goal, a.goal_state = "win", "not finished"
    out = a.run("Undo that.", during="play the game")
    assert out.status == "done" and not a.model.asked and a.goal_state == STOPPED
    a.new_chat()
    assert not a.runner.steps.list


# --- the microphone ---------------------------------------------------------------------------
@pytest.mark.parametrize("minutes, quiet, off", [(3, 200, True), (3, 100, False), (5, 200, False), (5, 400, True), (0, 10 ** 5, False)])
def test_the_microphone_turns_off_when_chosen(minutes, quiet, off):
    from zerodive.app import App
    ear = SimpleNamespace(on=True, last_voice=time.perf_counter() - quiet)
    app = SimpleNamespace(ear=ear, busy=False, mic_minutes=minutes)
    assert App._mic_is_idle(app) is off


def test_the_choices():
    from zerodive.app import App
    from zerodive.panel import Panel
    assert {3, 5, 0} <= set(App.MIC_MINUTES)
    assert [Panel._minutes(n) for n in (3, 0)] == ["3 min", "Never"] and re.match("3", str(App.MIC_MINUTES[0]))
