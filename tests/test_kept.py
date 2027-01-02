"""Settings that a program takes back after they were made."""
from dataclasses import replace

import pytest

from test_goal import control, make  # noqa: F401 - make is a fixture
from zerodive.eyes import Scene
from zerodive.kept import Kept
from zerodive.runner import Result
from zerodive.script import parse


def form(size="A4", sides="off", extra=()):
    size = replace(control(1, "combobox", "Paper", (100, 100, 300, 130)), value=size)
    sides = replace(control(2, "checkbox", "Both sides", (100, 200, 300, 230)), state=sides)
    return Scene(None, [size, sides, *extra])


def test_what_was_taken_back_is_told():
    kept, before = Kept(), form("A5")
    kept.note(parse('set #1 "A4"'), before.controls[0], before)
    kept.note(parse("click #2"), before.controls[1], before)
    assert kept.undone(form("A4", "on")) == []
    assert kept.undone(form("A5", "on")) == ['#1 "Paper" was set to "A4" and is "A5" now']
    assert kept.undone(form("A4", "off")) == ['#2 "Both sides" was set to "on" and is "off" now']


def test_the_last_choice_counts():
    kept, before = Kept(), form("A5", "on")
    kept.note(parse('set #1 "A4"'), before.controls[0], before)
    kept.note(parse('set #1 "A3"'), before.controls[0], before)
    kept.note(parse("click #2"), before.controls[1], before)
    assert kept.undone(form("A3", "off")) == []


def test_what_cannot_be_read_is_left_out():
    kept, before = Kept(), form("A5")
    kept.note(parse('set #1 "A4"'), before.controls[0], before)
    assert kept.undone(form("")) == [] and kept.undone(Scene(None, [])) == []
    twice = form("A5", extra=[replace(control(3, "combobox", "Paper", (100, 300, 300, 330)), value="A5")])
    assert kept.undone(twice) == []


def test_other_steps_set_nothing():
    kept, scene = Kept(), Scene(None, [control(1, "button", "Print")])
    kept.note(parse("click #1"), scene.controls[0], scene)
    assert not kept.made


@pytest.mark.parametrize("words, told", [("You have unsaved changes", True), ("Takes effect after a restart", True), ("All saved", False)])
def test_a_change_that_does_not_count_yet(words, told):
    kept, before = Kept(), form("A5")
    after = form("A4", extra=[control(3, "text", words, (100, 300, 300, 330))])
    assert kept.pending(after) == ""             # nothing was changed by this task
    kept.note(parse('set #1 "A4"'), before.controls[0], before)
    assert bool(kept.pending(after)) == told


def test_the_model_hears_of_it_and_done_is_held_once(make):  # noqa: F811
    a = make('set #1 "A4"\nlook\n', 'done "Set."\n', 'done "Set."\n', 'done "Set."\n', controls=form("A5").controls)
    a.runner.run = lambda action: Result("ok", '"A4" is chosen')
    out = a.run("set the paper to A4")
    assert 'No longer as you set it: #1 "Paper" was set to "A4" and is "A5" now' in a.model.asked[1][0]
    assert out.status == "done" and len(a.model.asked) >= 3
