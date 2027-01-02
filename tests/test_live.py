"""Adaptive vision with generated pixels and the real streaming agent loop."""
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from test_goal import control, make  # noqa: F401
from zerodive import live
from zerodive.eyes import Scene
from zerodive.hands import Stopped
from zerodive.models import CONFIG, ModelError
from zerodive.result import Result
from zerodive.script import parse


@pytest.fixture
def visual(make, monkeypatch):
    monkeypatch.setitem(CONFIG, "ZERODIVE_ADAPTIVE_FPS", "1")
    monkeypatch.setattr(live.desktop, "foreground", lambda: 1)
    monkeypatch.setattr(live.desktop, "frame_rect", lambda h: (0, 0, 1600, 900))
    monkeypatch.setattr(live.PendingFrame, "_observe", lambda self: self.stop.wait(2))

    def build(*answers):
        agent = make(*answers)
        screen = agent.eyes.screen
        screen.shown = np.zeros((90, 160, 3), np.uint8)
        screen.crop = lambda rect, fresh: (screen.shown, rect)
        return agent
    return build


@pytest.mark.parametrize("navigate", [False, True])
def test_voice_dispatches_to_local_game(visual, monkeypatch, navigate):
    from zerodive import agent as module
    monkeypatch.setattr(module, "MAC", False)
    agent = visual('click "Button 1"\nlook\n')
    monkeypatch.setattr(module.benchmark, "page", lambda scene: "memory" if not navigate or agent.model.asked else "")
    words = "Open dashboard and play the visual memory." if navigate else "Yeah please play this game."
    out = agent.run(words, spoken=True)
    assert out.calls == int(navigate)
    assert out.history[-1].startswith("play benchmark memory")


def test_late_click_is_discarded_and_new_picture_sent(visual):
    agent = visual('click "Button 1"\n', 'done "Ready"\n')
    screen = agent.eyes.screen
    def changed(rect, fresh):
        screen.shown[:] = 255
        return screen.shown, rect
    screen.crop = changed
    out = agent.run("inspect the form")
    assert out.status == "done" and out.actions == 0
    assert [image for _, image, _ in agent.model.asked] == [True, True]
    assert "screen changed" in agent.model.asked[-1][0]
    assert not agent.shots and screen.shown is None and agent.runner.view is None
    assert not any(t.name == "ZeroDive vision" for t in threading.enumerate())


def test_same_window_skips_duplicate_and_never_sends_history(visual):
    agent = visual('wait 100\n', 'done "Ready"\n')
    # A plan ending after a wait requests a new observation.
    agent.run("inspect the form")
    assert [(image, old) for _, image, old in agent.model.asked] == [(True, []), (False, [])]


def test_input_closes_the_old_plan_and_sends_a_new_frame_even_if_unchanged(visual):
    agent = visual()
    agent.UNSEEN = 0             # its turn for a picture
    agent.hands.sent = 0
    executed, requests, closed = [], [], []

    def execute(action):
        executed.append(action.raw)
        agent.hands.sent += 1
        return Result("ok", "accepted")

    def stream(system, text, image, **kwargs):
        requests.append((system, text, image))
        if len(requests) == 1:
            try:
                yield 'click #2\npress enter\ndone "guessed"\n'
                pytest.fail("read more of the reply after delivering input")
            finally:
                closed.append(True)
        else:
            yield 'done "Checked"\n'

    agent.model.stream = stream
    agent.runner.run = execute
    agent.runner.settle = lambda: pytest.fail("waited for the whole window to stop moving")
    out = agent.run("inspect the panel")
    assert executed == ["click #2"] and closed and out.answer == "Checked"
    assert len(requests) == 2 and all(image for _, _, image in requests)
    assert "all steps that you know already in one reply" in requests[0][0] and "Write consecutive steps" not in requests[0][0]
    assert "after input 1" in requests[1][1] and "no visible change" in requests[1][1]


def known_steps(visual, reply, after=None, task="work out 11 plus 2", results=()):
    """What was done of this reply in one go. `after` changes the list of controls once the first step is done."""
    agent, done, left = visual(reply, 'done "ok"\n', 'done "ok"\n'), [], list(results)
    scene = agent.runner.look()

    def execute(action):
        done.append((action.raw, len(agent.model.asked)))
        if after and len(done) == 1:
            agent.eyes.scene = lambda: Scene(scene.window, after(list(scene.controls)))
        return left.pop(0) if left else Result("ok", "now shows another number")
    agent.eyes.scene = lambda: scene
    agent.runner.run = execute
    out = agent.run(task)
    assert out.status == "done"
    return [line for line, calls in done if calls == 1]


KEYS = "click #1\nclick #1\nclick #5\nclick #2\n"


def test_the_keys_of_a_calculator_need_one_look(visual):
    assert known_steps(visual, KEYS) == ["click #1", "click #1", "click #5", "click #2"]
    assert known_steps(visual, 'type #3 "Asha"\ntype #4 "42"\nclick #9 "Button 9"\ndone "Filled in."\n', task="fill in the form") == ['type #3 "Asha"', 'type #4 "42"', 'click #9 "Button 9"']


@pytest.mark.parametrize("after", [
    lambda controls: controls + [control(50, "button", "Allow", (300, 300, 400, 330))],                  # something came up
    lambda controls: [replace(c, rect=(c.rect[0], c.rect[1] + 40, c.rect[2], c.rect[3] + 40)) for c in controls],      # it moved
    lambda controls: [replace(c, name="Other") for c in controls],
    lambda controls: [replace(c, enabled=False) for c in controls],
    lambda controls: [],
])
def test_anything_new_wants_a_look_first(visual, after):
    assert known_steps(visual, KEYS, after) == ["click #1"]


@pytest.mark.parametrize("reply, task", [
    ("click #1\npress enter\n", "fill it in"), ("click #1\nclick 300,300\n", "fill it in"), ("press tab\nclick #1\n", "fill it in"), ("click #1\nclick #2 #3\n", "fill it in"),
    ('type #3 "Asha\\n"\nclick #1\n', "look for Asha"), ('click #1\ntype #3 "Asha\\n"\n', "look for Asha"),
    (KEYS, "press the button until it says 5")])
def test_what_is_still_one_step_at_a_time(visual, reply, task):
    assert known_steps(visual, reply, task=task) == [reply.split("\n")[0]]


@pytest.mark.parametrize("name", ["Send", "Delete all", "Save changes", "Pay now"])
def test_a_button_with_consequences_waits_for_a_look(visual, monkeypatch, name):
    agent, done = visual('type #3 "Asha"\nclick #4\n', 'done "ok"\n'), []
    seen = agent.runner.look()
    seen.controls[3] = replace(seen.controls[3], name=name)
    agent.eyes.scene = lambda: seen
    agent.runner.run = lambda action: done.append(action.raw) or Result("ok", "contains the text")
    agent.run("put Asha in there")
    assert done == ['type #3 "Asha"']


WAY = 'click #1\nclick "View"\nset "Compact rows" on\n'


def menu(controls):
    """What the first step brings up."""
    return controls + [control(50, "menuitem", "View", (300, 300, 400, 330)), control(51, "checkbox", "Compact rows", (300, 340, 400, 370))]


def test_a_way_that_is_known_needs_one_look(visual):
    """A menu, an entry in it and a switch behind that: the model wrote all three before any of them was there."""
    assert known_steps(visual, WAY, menu, task="make the rows compact") == WAY.strip().split("\n")
    assert known_steps(visual, 'press ctrl+comma\nclick "View"\ntype "Name" "Asha"\n', lambda c: menu(c) + [control(52, "edit", "Name", (300, 380, 400, 410))]) == [
        "press ctrl+comma", 'click "View"', 'type "Name" "Asha"']


@pytest.mark.parametrize("after", [
    lambda controls: controls,                                                                       # it did not come up
    lambda controls: controls + [control(50, "menuitem", "View as list", (300, 300, 400, 330))],     # only part of the name
    lambda controls: menu(controls) + [control(52, "button", "View", (500, 300, 600, 330))],         # two of them
    lambda controls: controls + [replace(control(50, "menuitem", "View", (300, 300, 400, 330)), enabled=False)],
    lambda controls: controls + [replace(control(50, "treeitem", "View", (300, 300, 400, 330)), state="expanded")],       # a click would fold it up
    lambda controls: controls + [replace(control(50, "checkbox", "View", (300, 300, 400, 330)), state="on")],             # or turn it off
    lambda controls: controls + [control(50, "text", "View", (300, 300, 400, 330))],
])
def test_a_step_written_ahead_needs_the_one_control_with_that_name(visual, after):
    assert known_steps(visual, WAY, after, task="make the rows compact") == ["click #1"]


@pytest.mark.parametrize("name", ["Send", "Delete", "Save", "Pay now", "OK", "Yes", "Next", "Continue", "Don't save", "Close", "Cancel order 4"])
def test_what_answers_or_commits_is_never_done_ahead(visual, name):
    after = lambda controls: controls + [control(50, "button", name, (300, 300, 400, 330))]
    assert known_steps(visual, f'click #1\nclick "{name}"\n', after, task="go on with it") == ["click #1"]


@pytest.mark.parametrize("reply, task, left", [
    (WAY, "when the light turns green make the rows compact", ()),                       # the moment has to be seen first
    (WAY, "make the rows compact", [Result("weak", "nothing visible changed")]),         # the way in did not open
    (WAY, "make the rows compact", [Result("ok", "clicked by sight", after="picture")]),
    ('press ctrl+comma\nclick #2\n', "open it", ()),                                     # a number is from the screen before
    ('click #1\ntype "View" "Asha\\n"\n', "fill it in", ()),
    ('click #1\ndone "The rows are compact."\n', "make the rows compact", ())])
def test_what_is_not_written_ahead(visual, reply, task, left):
    assert known_steps(visual, reply, menu, task=task, results=left) == [reply.split("\n")[0]]


def browse(visual, reply, task="tell me what both notes say", close="Close details", top=300):
    """A list of two entries. Each opens with a close button of its own, and read tells what it says."""
    agent, done = visual(reply, 'done "ok"\n', 'done "ok"\n'), []
    scene = agent.runner.look()
    plainly = [*scene.controls, control(60, "link", "Order 17", (300, 200, 400, 230)), control(61, "link", "Order 18", (300, 240, 400, 270))]
    shown = Scene(scene.window, plainly)
    agent.eyes.scene = lambda: shown

    def execute(action):
        nonlocal shown
        done.append((action.raw, len(agent.model.asked)))
        if action.verb == "read":
            return Result("ok", "read 3 lines", tell=f"read:\nNote {len(done)}: leave it at the gate")
        opens = action.verb == "click" and action.target.name.startswith("Order")
        shown = Scene(scene.window, [*plainly, control(70, "button", close, (700, top, 760, top + 30))] if opens else plainly)
        return Result("ok", "now shows something else")
    agent.runner.run = execute
    agent.run(task)
    return agent, [line for line, calls in done if calls == 1]


BROWSE = 'click "Order 17"\nread\nclick "Close details"\nclick "Order 18"\nread\n'


@pytest.mark.parametrize("task", ["tell me what both notes say", "when the van is there tell me what both notes say"])
def test_entries_of_a_list_are_looked_through_in_one_reply(visual, task):
    """Before the moment that a request waits for, too: nothing is changed by it."""
    agent, done = browse(visual, BROWSE, task)
    assert done == BROWSE.strip().split("\n")
    assert "Note 2: leave it" in agent.model.asked[1][0] and "Note 5: leave it" in agent.model.asked[1][0]
    escape = BROWSE.replace('click "Close details"', "press Escape")
    assert browse(visual, escape, task)[1] == escape.strip().split("\n")


@pytest.mark.parametrize("close, top", [("Close account", 300), ("Close order 17", 300), ("Close", -150)])
def test_only_what_closes_the_entry_itself_follows_what_was_read(visual, close, top):
    """Not a button that ends something, and not the one in the title bar that closes the whole window."""
    window = visual().runner.look().window
    top = window.rect[1] + 5 if top < 0 else top
    assert browse(visual, BROWSE.replace("Close details", close), close=close, top=top)[1] == ['click "Order 17"', "read"]


def test_a_button_that_closed_one_entry_may_close_the_next_ones(visual):
    """By its name alone nobody knows what "Close card" does. Once it was pressed after a look, it is known."""
    agent, done = visual('click "Order 17"\nread\n', 'click "Close card"\nclick "Order 18"\nread\nclick "Close card"\nclick "Order 17"\n', 'done "ok"\n', 'done "ok"\n'), []
    scene = agent.runner.look()
    plainly = [*scene.controls, control(60, "link", "Order 17", (300, 200, 400, 230)), control(61, "link", "Order 18", (300, 240, 400, 270))]
    shown = Scene(scene.window, plainly)
    agent.eyes.scene = agent.runner.look = lambda: shown

    def execute(action):
        nonlocal shown
        done.append((action.raw, len(agent.model.asked)))
        if action.verb == "read":
            return Result("ok", "read 3 lines", tell=f"read:\nNote {len(done)}")
        shown = Scene(scene.window, [*plainly, control(70, "button", "Close card", (700, 300, 760, 330))] if action.target.name.startswith("Order") else plainly)
        return Result("ok", "now shows something else")
    agent.runner.run = execute
    agent.run("tell me what both notes say")
    assert [n for _, n in done] == [1, 1, 2, 2, 2, 2, 2]


@pytest.mark.parametrize("button, pictures", [("Send order", [True, True]), ("Show more", [True, False])])
def test_a_form_that_was_just_filled_comes_with_a_picture_when_it_can_be_sent(visual, button, pictures):
    """Without one the last click was held back for it, and that costs a whole reply."""
    agent = visual('type #1 "Ada"\n', 'done "ok"\n', 'done "ok"\n')
    scene = agent.runner.look()
    shown = Scene(scene.window, [*scene.controls[1:], control(1, "edit", "Name", (300, 40, 400, 70)), control(90, "button", button, (300, 300, 400, 330))])
    agent.eyes.scene = agent.runner.look = lambda: shown
    agent.hands.sent = 0

    def run(action):
        agent.hands.sent += 1
        return Result("ok", "it worked")
    agent.runner.run = run
    agent.run("write Ada into the list")
    assert [image for _, image, _ in agent.model.asked][:2] == pictures


def test_a_tick_box_whose_name_begins_like_an_answer_is_ticked_ahead(visual):
    after = lambda controls: [*controls, control(50, "checkbox", "Keep me posted", (300, 300, 400, 330)), control(51, "button", "Keep", (300, 340, 400, 370))]
    assert known_steps(visual, 'click #1\nset "Keep me posted" on\n', after, task="sign up") == ["click #1", 'set "Keep me posted" on']
    assert known_steps(visual, 'click #1\nclick "Keep"\n', after, task="sign up") == ["click #1"]


@pytest.mark.parametrize("changes, held", [(False, False), (True, True)])
def test_a_filled_form_is_shown_with_the_next_screen_and_not_checked_twice(visual, changes, held):
    """Only when a field holds something else by then is the last click held back."""
    agent = visual('type #1 "Ada"\ntype #2 "Oslo"\ntype #3 "7"\n', "click #4\n", *(["click #4\n"] if held else []), 'done "ok"\n', 'done "ok"\n')
    scene, did, looks = agent.runner.look(), [], []
    fields = [control(n, "edit", name, (300, 40 * n, 400, 40 * n + 30)) for n, name in ((1, "Name"), (2, "Town"), (3, "Number"))]
    shown = Scene(scene.window, [*fields, control(4, "button", "Save", (300, 300, 400, 330))])
    agent.eyes.scene = agent.runner.look = lambda: shown

    def form():
        looks.append(1)
        return 'edit "Name": "Ada"\nedit "Number": "7"\nedit "Town": ' + ('"Rome"' if changes and len(looks) > 1 else '"Oslo"')
    agent.runner.form = form
    agent.runner.run = lambda action: (did.append(action.raw), Result("ok", "it worked"))[1]
    agent.run("write Ada from Oslo into the list")
    assert did[-1] == "click #4" and len(did) == 4
    assert 'the whole form holds now:\nedit "Name": "Ada"' in agent.model.asked[1][0]
    assert ("Held back for one check" in agent.model.asked[2][0]) == held


def test_a_page_with_only_a_search_box_is_no_form_to_check(visual):
    """The fields were on the pages before this one."""
    agent = visual('type #1 "Ada"\ntype #2 "Oslo"\ntype #3 "7"\n', "click #4\n", 'done "ok"\n', 'done "ok"\n')
    scene, did = agent.runner.look(), []
    fields = [control(n, "edit", name, (300, 40 * n, 400, 40 * n + 30)) for n, name in ((1, "Name"), (2, "Town"), (3, "Number"))]
    agent.eyes.scene = agent.runner.look = lambda: Scene(scene.window, [*fields, control(4, "button", "Save", (300, 300, 400, 330))])
    agent.runner.form = lambda: 'edit "Search": "Oslo"'
    agent.runner.run = lambda action: (did.append((action.raw, len(agent.model.asked))), Result("ok", "it worked"))[1]
    agent.run("write Ada from Oslo into the list")
    assert did[-1] == ("click #4", 2) and "whole form" not in agent.model.asked[1][0]


def test_a_button_does_not_follow_before_the_moment_and_a_tab_does(visual):
    after = lambda controls: [*controls, control(50, "tab", "Times", (300, 300, 400, 330)), control(51, "button", "Ring", (300, 340, 400, 370))]
    task = "when the bus is there ring the bell"
    assert known_steps(visual, 'click #1\nclick "Times"\n', after, task=task) == ["click #1", 'click "Times"']
    assert known_steps(visual, 'click #1\nclick "Ring"\n', after, task=task) == ["click #1"]


def test_a_step_written_ahead_stays_in_the_program(visual, monkeypatch):
    """A click can open another program. What has the right name there is not what the model meant. After open that is where it has to be."""
    for first, count in (("click #1", 1), ('open "Notes"', 2)):
        agent, done = visual(f'{first}\nclick "View"\n', 'done "ok"\n'), []
        scene = agent.runner.look()
        agent.eyes.scene = lambda: scene
        other = Scene(replace(scene.window, hwnd=7, pid=70, title="Other"), menu([]))

        def execute(action):
            done.append(action.raw)
            agent.eyes.scene = lambda: other
            return Result("ok", "now in front")
        agent.runner.run = execute
        agent.run("show it")
        assert len(done) == count, first


def test_a_step_written_ahead_waits_for_its_control_to_rest(visual, monkeypatch):
    """A menu that is still sliding in. The click has to go where the entry ends up."""
    from zerodive import ahead
    monkeypatch.setattr(ahead, "time", SimpleNamespace(perf_counter=lambda c=iter(range(100)): next(c) / 50))
    places = iter([300, 320, 340, 340, 340])
    scene = visual().runner.look()
    look = lambda: Scene(scene.window, [control(50, "menuitem", "View", (next(places), 300, 400, 330))])
    from zerodive.runner import Runner
    agent = visual()
    found = ahead.find(parse('click "View"'), scene, look, agent.runner._match_name, lambda s: None, Runner.weighty)
    assert found.controls[0].rect[0] == 340 and next(places) == 340


@pytest.mark.parametrize("since, changed, least, most", [
    (3.0, False, 0.2, 0.7),          # the same screen all the time while the model wrote: the control is not on its way
    (3.0, True, 1.9, 2.4),           # something has moved, so it may still come
    (0.0, False, 1.9, 2.4)])         # a step has only just run
def test_a_name_that_is_not_there_is_told_soon(make, monkeypatch, since, changed, least, most):
    from zerodive import runner as module
    from zerodive.result import Miss
    now = [100.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    runner = make().runner
    runner.hands.sleep = lambda s: now.__setitem__(0, now[0] + s)
    runner.look()
    runner.seen.taken, runner._ran = 97.0, 100 - since
    shown = Scene(runner.seen.window, runner.seen.controls + [control(50, "text", "Loading the rest")]) if changed else runner.seen
    runner.eyes.scene = lambda *a: shown
    with pytest.raises(Miss):
        runner.find(parse('click "Report"').target)
    assert least <= now[0] - 100 <= most


def test_a_step_that_did_not_work_ends_the_row(visual):
    assert known_steps(visual, KEYS, results=[Result("weak", "nothing visible changed")]) == ["click #1"]


def test_delivery_clock_does_not_restart_on_observation_or_wait(monkeypatch):
    now = [20.0]
    monkeypatch.setattr(live, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    feed = live.LiveVision()
    rgb = np.zeros((145, 250, 3), np.uint8)
    assert feed.changed(1, rgb)
    feed.acted(now[0], "press tab")
    delays = []
    feed.pace(delays.append)
    assert delays == [pytest.approx(.1)]
    now[0] += .12
    assert feed.changed(1, rgb) and not feed.pending_input
    assert not feed.defer_repeat("press down")
    assert feed.defer_repeat("press tab")
    feed.pace(delays.append)
    assert delays[-1] == pytest.approx(.88)
    now[0] += 1
    assert not feed.changed(1, rgb)
    assert "1.12s after input 1" in feed.timing()
    assert not feed.defer_repeat("press tab")
    feed.acted(now[0], "press tab")
    rgb[20:60] = 255
    assert feed.changed(1, rgb) and not feed.defer_repeat("press tab")
    assert "after input 2" in feed.timing()


def test_multi_target_click_needs_a_new_decision(visual):
    agent = visual('click #1 #2\n', 'done "No input sent"\n')
    agent.runner.run = lambda a: pytest.fail("sent an input from an ambiguous sequence")
    agent.run("inspect the panel")
    assert "Select one target" in agent.model.asked[-1][0]


def test_a_failed_check_cannot_be_erased_by_an_unrelated_success(visual):
    agent = visual('expect "missing"\n', 'press tab\n', 'expect "Button 2"\ndone "guessed"\n', 'done "Unable to verify"\n')
    agent.eyes.scene = agent.runner.look
    agent.hands.sent = 0
    def execute(action):
        if action.verb == "press":
            agent.hands.sent += 1
        return Result("fail" if action.text == "missing" else "ok")
    agent.runner.run = execute
    out = agent.run("inspect the panel")
    assert out.answer == "Unable to verify" and len(agent.model.asked) == 4
    prompt, image, _ = agent.model.asked[-1]
    assert image and 'checks failed or were inconclusive: expect "missing"' in prompt


def test_watch_wakes_on_change_and_discards_following_input(visual, monkeypatch):
    agent = visual('wait 20s\npress tab\n', 'done "Checked"\n')
    now = [2.]
    monkeypatch.setattr(live, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    def sleep(delay):
        now[0] += delay
        agent.eyes.screen.shown[:] = 255
    agent.hands.sleep = sleep
    agent.eyes.scene = lambda: agent.runner.look()
    agent.runner.run = lambda a: pytest.fail("executed a blind delay or its following line")
    out = agent.run("observe the panel for changes")
    assert out.answer == "Checked" and now[0] == pytest.approx(2 + live.LOOK + 3 * 0.15)      # three more looks tell a change from a slow video
    assert [image for _, image, _ in agent.model.asked] == [True, True]


def test_stop_interrupts_the_local_watch():
    feed = live.LiveVision()
    feed.observer = SimpleNamespace(in_view=lambda: True)
    def stop():
        raise Stopped()
    with pytest.raises(Stopped):
        feed.wait_for_change(SimpleNamespace(check=stop), 1)


@pytest.mark.parametrize("words, ms", [("twenty seconds", 20000), ("1.5 seconds", 1500)])
def test_explicit_delay_stays_with_the_timer(visual, words, ms):
    agent = visual(f'wait {ms}ms\n', 'done "Checked"\n')
    actions = []
    agent.runner.run = lambda a: actions.append(a.amount) or Result("ok")
    agent.run(f"wait {words} before inspecting the panel")
    assert actions == [ms]


def test_nonadaptive_mode_keeps_streaming_known_steps(make, monkeypatch):
    monkeypatch.setitem(CONFIG, "ZERODIVE_ADAPTIVE_FPS", "0")
    agent = make('click #2\npress enter\ndone "Checked"\n')
    actions = []
    agent.runner.run = lambda a: actions.append(a.raw) or Result("ok", proves=True)
    assert agent.run("inspect the panel").answer == "Checked"
    assert actions == ["click #2", "press enter"] and len(agent.model.asked) == 1


def test_provider_failure_cleans_up(visual):
    agent = visual()
    def broken(*args, **kwargs):
        raise ModelError("offline")
        yield from ()
    agent.model.stream = broken
    assert agent.run("inspect the form").status == "failed"
    assert agent.live is None and agent.eyes.screen.shown is None
    assert not any(t.name == "ZeroDive vision" for t in threading.enumerate())


def test_vision_disabled_never_captures(visual):
    agent = visual('done "Ready"\n')
    agent.model.vision = False
    agent.run("inspect the form")
    assert agent.eyes.screen.taken == 0


def test_repeated_window_changes_stop_after_three_replies(visual, monkeypatch):
    agent = visual(*['click "Button 1"\n'] * 3)
    monkeypatch.setattr(live.desktop, "foreground", lambda: 2)
    out = agent.run("inspect the form")
    assert out.status == "failed" and out.actions == 0 and out.calls == 3
    assert "kept changing" in out.answer


def test_small_change_requires_two_observations(visual):
    agent = visual()
    screen = agent.eyes.screen
    pending = live.PendingFrame(screen, agent.runner.look().window,
                                SimpleNamespace(rect=(0, 0, 1600, 900), image=screen.shown))
    screen.shown[:9, :10] = 255
    assert not pending.stale("click")
    pending.latest = live.sample(screen.shown)
    assert pending.stale("click")
    pending.close()


def test_motion_does_not_discard_a_spoken_answer(visual):
    agent = visual('done "A blue circle."\n')
    screen = agent.eyes.screen
    def moving(rect, fresh):
        return np.full_like(screen.shown, 255), rect
    screen.crop = moving
    assert agent.run("What shape do you see?", spoken=True).answer == "A blue circle."


def test_input_during_a_question_does_not_restart_the_answer(visual):
    agent = visual()
    def respond(*args, **kwargs):
        agent.hands.meddled = True
        yield 'done "A blue circle."\n'
    agent.model.stream = respond
    outcome = agent.run("What shape do you see?", spoken=True)
    assert outcome.calls == 1 and outcome.answer == "A blue circle."


def test_idle_frames_remain_local_and_survive_task_cleanup(visual, monkeypatch):
    import mss
    from contextlib import nullcontext
    agent = visual('done "A blue circle."\n')
    screen = agent.eyes.screen
    screen._blank = lambda pixels, rect: pixels
    window = [1]
    monkeypatch.setattr(live.desktop, "foreground", lambda: window[0])
    monkeypatch.setattr(live.desktop, "pid_of", lambda hwnd: -1)
    monkeypatch.setattr(live.desktop, "virtual_screen", lambda: (0, 0, 1600, 900))
    monkeypatch.setattr(live, "INTERVAL", 0.03)
    pixels = np.zeros((90, 160, 4), np.uint8)
    monkeypatch.setattr(mss, "MSS", lambda: nullcontext(SimpleNamespace(grab=lambda rect: pixels)), raising=False)
    enabled = [True]
    stream = screen.foreground_stream = live.ForegroundStream(screen, lambda: enabled[0])
    def until(predicate):
        deadline = time.monotonic() + 2
        while not predicate():
            assert time.monotonic() < deadline
            time.sleep(0.005)
    try:
        until(lambda: stream.count >= 4)
        assert stream.frame.changed < stream.frame.captured and stream.fps() > 0
        assert not agent.model.asked and not screen.taken
        assert agent.run("What shape do you see?").status == "done"
        count = stream.count
        window[0] = 2
        until(lambda: stream.count >= count + 3)
        assert stream.frame.hwnd == 2
        assert len(agent.model.asked) == 1 and screen.taken == 1
        assert not agent.shots and agent.live is None
        enabled[0] = False
        until(lambda: stream.frame is None and not stream.fps())
    finally:
        stream.close()
    assert not stream.worker.is_alive() and stream.frame is None


def test_local_clock_continues_between_turns(monkeypatch):
    import mss
    from contextlib import nullcontext
    times = []
    ready = threading.Event()
    image = np.zeros((10, 10, 4), np.uint8)
    def grab(rect):
        times.append(time.perf_counter())
        if len(times) == 5:
            ready.set()
        time.sleep(0.05)
        return image
    monkeypatch.setattr(mss, "MSS", lambda: nullcontext(SimpleNamespace(grab=grab)), raising=False)
    monkeypatch.setattr(live.desktop, "foreground", lambda: 1)
    rect = (0, 0, 10, 10)
    monkeypatch.setattr(live.desktop, "frame_rect", lambda h: rect)
    feed = live.LiveVision()
    window = SimpleNamespace(hwnd=1, rect=rect)
    view = SimpleNamespace(rect=rect, image=image[:, :, :3])
    screen = SimpleNamespace(_blank=lambda img, rect: img)
    try:
        observer = feed.observe(screen, window, view)
        time.sleep(0.55)
        assert feed.observe(screen, window, view) is observer
        assert ready.wait(3)
    finally:
        feed.close()
    assert not observer.worker.is_alive()
    assert times[4] - times[0] == pytest.approx(4 * live.LOOK, abs=0.12)


def square(at, size=(90, 160)):
    rgb = np.zeros((*size, 3), np.uint8)
    if at is not None:
        rgb[20:50, at:at + 30] = 255
    return rgb


def filmed(*places):
    film = live.Film()
    for n, at in enumerate(places):
        film.add(n * live.LOOK, square(at), live.sample(square(at)))
    return film


def test_a_film_keeps_what_moved_and_nothing_else():
    first, last = live.sample(square(0)), live.sample(square(120))
    assert not filmed(0, 0, 0).between(first, first)                     # it stood still
    assert not filmed(0, 0, 120, 120).between(first, last)               # it changed once: before and after are both sent anyway
    assert len(filmed(0, 40, 80, 120).between(first, last)) == 2         # where it was on the way
    assert len(filmed(0, 40, 0).between(first, first)) == 1              # it came up and went again
    ago = [a for a, _ in filmed(*range(0, 120, 2)).between(first, last)]
    assert len(ago) == 3 and ago == sorted(ago, reverse=True)            # a long way in three pictures, oldest first


def test_a_film_stays_small():
    film = filmed(*[n * 7 % 120 for n in range(300)])
    assert len(film.stills) <= film.KEPT
    film.add(99, np.zeros((2160, 3840, 3), np.uint8), np.zeros((135, 240, 3), np.int16))
    assert max(film.stills[-1].picture.shape) <= film.EDGE


@pytest.mark.parametrize("first, shown", [("wait 20\n", 1), ("look\n", 0)])
def test_what_moved_during_a_wait_is_shown_to_the_model(visual, monkeypatch, first, shown):
    """A message that came and went again. After a wait the model gets a small picture of it, in front of the screen as it is now."""
    agent = visual(first, 'done "It said hello."\n')
    sent = agent.model.stream

    def stream(*args, **kwargs):
        if not agent.model.asked:
            for at in (None, 60, None):
                agent.live.observer.film.add(time.perf_counter(), square(at), live.sample(square(at)))
        yield from sent(*args, **kwargs)
    agent.model.stream = stream
    monkeypatch.setattr(live.LiveVision, "wait_for_change", lambda self, *a, **k: None)
    monkeypatch.setattr(live.PendingFrame, "stale", lambda self, *a: "")
    agent.runner.changes.observe = lambda *a: None
    agent.eyes.scene = lambda: agent.runner.look()
    agent.run("tell me what the message says")
    earlier = agent.model.asked[1][2]
    assert len(earlier) == shown and all("In between" in words for words, _ in earlier)
    assert ("came up and went again" in agent.model.asked[1][0]) == bool(shown)


def test_looks_come_faster_only_while_a_task_watches(monkeypatch):
    monkeypatch.setattr(live.desktop, "foreground", lambda: 1)
    monkeypatch.setattr(live.desktop, "frame_rect", lambda h: (0, 0, 160, 90))
    stream = SimpleNamespace(worker=threading.current_thread(), frame=None, watcher=None)
    window, view = SimpleNamespace(hwnd=1, rect=(0, 0, 160, 90)), SimpleNamespace(rect=(0, 0, 160, 90), image=square(0))
    feed = live.LiveVision()
    feed.observe(SimpleNamespace(foreground_stream=stream), window, view)
    assert stream.watcher
    stream.watcher(1, (0, 0, 160, 90), 1.0, square(40), live.sample(square(40)))
    stream.watcher(2, (0, 0, 160, 90), 1.1, square(80), live.sample(square(80)))      # another window is not part of it
    assert len(feed.observer.film.stills) == 1
    feed.rest()
    assert not stream.watcher                # a step runs
    feed.rest(False)
    assert stream.watcher
    feed.close()
    assert not stream.watcher


@pytest.mark.parametrize("front", [2, 1])
def test_a_request_about_a_window_that_is_gone_is_given_up_before_the_first_word(visual, monkeypatch, front):
    from zerodive import agent as module
    monkeypatch.setattr(module, "OBSERVE_INTERVAL", 0)
    monkeypatch.setattr(live.PendingFrame, "wait_window", lambda self, sleep: None)
    agent = visual('click #1\n', 'done "Ready"\n')
    agent.eyes.scene = lambda: agent.runner.look()
    answer, closed, now = agent.model.stream, [], [1]
    monkeypatch.setattr(module.desktop, "foreground", lambda: now[0])
    monkeypatch.setattr(module.desktop, "pid_of", lambda hwnd: 5)

    def slow(*args, **kwargs):
        reply = answer(*args, **kwargs)
        if not closed:
            try:
                now[0] = front
                for _ in range(4):           # silent for a while
                    agent.model.tick()
                yield next(reply)
            finally:
                closed.append(True)
                now[0] = 1
        else:
            yield from reply
    agent.model.stream, agent.model.tick = slow, lambda: None
    done = []
    agent.runner.run = lambda a: done.append(a.raw) or Result("ok", "fine")
    out = agent.run("press the first button")
    assert out.status == "done" and done == ["click #1"]
    assert out.calls == 2 + (front == 2) and ("Another window came to the front" in agent.model.asked[0][0]) == (front == 2)


def test_explicit_look_can_refresh_an_unchanged_image(visual):
    agent = visual("look\n", 'done "Ready"\n')
    agent.run("inspect the form")
    assert [(image, old) for _, image, old in agent.model.asked] == [(True, []), (True, [])]


def test_pacing_and_change_threshold(monkeypatch):
    clock = SimpleNamespace(perf_counter=lambda: 10)
    monkeypatch.setattr(live, "time", clock)
    feed = live.LiveVision()
    waits = []
    feed.pace(waits.append)
    feed.sent()
    feed.pace(waits.append)
    assert waits == [pytest.approx(live.SEND)]
    rgb = np.zeros((100, 100, 3), np.uint8)
    assert feed.changed(1, rgb)
    rgb[0, 0] = 255
    assert not feed.changed(1, rgb)
    rgb[:20] = 255
    assert feed.changed(1, rgb)
    assert feed.changed(2, rgb)


def test_local_change_survives_a_large_window_and_scattered_noise():
    feed = live.LiveVision()
    rgb = np.zeros((135, 240, 3), np.uint8)
    assert feed.changed(1, rgb)
    rgb[::20, ::20] = 255
    assert not feed.changed(1, rgb)
    rgb[:] = 0
    rgb[-3:, -3:] = 255
    assert feed.changed(1, rgb)
    assert not feed.changed(1, rgb)
    assert feed.changed(1, rgb, force=True)
    feed.again()
    assert feed.changed(1, rgb)


def test_unchanged_pixels_skip_jpeg_but_new_target_and_look_are_encoded(visual, monkeypatch):
    from PIL import Image
    from zerodive.eyes import Screen

    agent = visual("wait 100\n", "wait 100\n", "look\n", 'done "Ready"\n')
    screen = agent.eyes.screen
    screen.jpeg = Screen.jpeg.__get__(screen)
    rgb = np.zeros((900, 1600, 3), np.uint8)
    grabs, encoded = [], []

    def crop(rect, fresh):
        grabs.append(fresh)
        if len(grabs) == 3:
            rgb[480:504, 960:984] = 255
        return rgb.copy(), rect

    screen.crop = crop
    monkeypatch.setattr(live.desktop, "cursor", lambda: (0, 0))
    save = Image.Image.save
    def record(image, *args, **kwargs):
        encoded.append(len(grabs))
        return save(image, *args, **kwargs)
    monkeypatch.setattr(Image.Image, "save", record)
    assert agent.run("inspect the form").status == "done"
    assert grabs == [True] * 5  # four observations and the final stale-screen check
    assert encoded == [1, 3, 4]
    assert [image for _, image, _ in agent.model.asked] == [True, False, True, True]


def test_a_shop_page_that_never_stands_still_is_worked_in(visual):
    """Steam's front page: the banner moves all the time, the button that is meant does not."""
    agent = visual(*['click "Button 1"\n'] * 2, 'done "ok"\n')
    screen, done, n = agent.eyes.screen, [], [0]
    agent.runner.run = lambda action: done.append((action.raw, len(agent.model.asked))) or Result("ok", "fine", proves=True)
    def moving(rect, fresh):
        n[0] += 1
        img = np.zeros((90, 160, 3), np.uint8)
        img[20:] = 255 if n[0] % 2 else 120
        return img, rect
    screen.crop = moving
    agent.run("press button 1")
    assert done[0] == ('click "Button 1"', 1)


def test_a_target_that_itself_keeps_moving_costs_one_look_and_no_failure(visual):
    agent = visual(*['click "Button 1"\n'] * 2, 'done "ok"\n')
    screen, done = agent.eyes.screen, []
    agent.runner.run = lambda action: done.append(len(agent.model.asked)) or Result("ok", "fine", proves=True)
    screen.crop = lambda rect, fresh: (np.full((90, 160, 3), 255, np.uint8), rect)
    out = agent.run("press button 1")
    assert done[0] == 2 and "kept changing" not in out.answer


def test_opening_an_app_does_not_depend_on_the_window_in_front(visual, monkeypatch):
    agent, done = visual('open "Steam"\n', 'done "ok"\n'), []
    agent.runner.run = lambda action: done.append((action.raw, len(agent.model.asked))) or Result("ok", "fine", proves=True)
    monkeypatch.setattr(live.desktop, "foreground", lambda: 2)
    agent.run("inspect the form")
    assert done == [('open "Steam"', 1)]


@pytest.mark.parametrize("words, over", [
    ("Go to Steam and download Aim Labs, please.", True), ("Download AIM Labs.", True), ("Okay, stop. We do. Can't stop.", True),
    ("Then retry and play this game, please.", False), ("Don't stop. Keep playing.", False)])
def test_a_download_or_a_stop_ends_the_old_game(visual, words, over):
    agent = visual('done "ok"\n', 'done "ok"\n')
    agent.goal, agent.goal_state, agent.during, agent.exact, agent.spoken, agent._opened = "play the song", "not finished", "", None, True, None
    agent._set_task(words)
    assert agent._pursuing is not over


def test_a_windows_path_keeps_its_backslashes():
    for line in (r'open "C:\Program Files (x86)\Steam\new\steam.exe"', r'open "C:\\Program Files (x86)\\Steam\\new\\steam.exe"'):
        assert parse(line).text == r"C:\Program Files (x86)\Steam\new\steam.exe"


def test_only_steam_pages_open_from_a_link(monkeypatch):
    from zerodive import runner as module
    opened = []
    monkeypatch.setattr(module.desktop, "open_path", opened.append)
    monkeypatch.setattr(module.desktop, "activate", lambda hwnd, wait=0: True)
    monkeypatch.setattr(module.desktop, "windows", lambda: [SimpleNamespace(hwnd=5, title="Steam", exe="steamwebhelper.exe")])
    runner = SimpleNamespace(hands=SimpleNamespace(sleep=lambda s: None))
    go = lambda link: module.Runner._open_steam(runner, link).status
    good = ["steam://open/main", "steam://store/714010", "steam://openurl/https://store.steampowered.com/search/?term=aimlabs"]
    assert [go(x) for x in good] == ["ok"] * 3 and opened == good
    for bad in ("steam://run/714010//-exec", "steam://openurl/https://example.com", "steam://uninstall/1", "steam://openurl/https://store.steampowered.com.evil.io/"):
        assert go(bad) == "fail"
    assert opened == good


def written(agent, monkeypatch, *replies):
    """Replies that come piece by piece. -> the steps that ran"""
    did, replies = [], list(replies)
    monkeypatch.setattr(agent.runner, "run", lambda a: did.append(a.raw) or Result("ok", "now shows something"))

    def stream(system, text, image="", *a, **k):
        agent.model.asked.append((text, bool(image), []))
        yield from replies.pop(0)(did)
    monkeypatch.setattr(agent.model, "stream", stream)
    return did


def test_a_step_runs_while_the_line_about_it_is_still_being_written(visual, monkeypatch):
    agent, seen = visual(), []

    def first(did):
        yield "click #1\n"
        seen.append(list(did))
        yield "# The draft is saved, "
        yield "so button 1 closes it\n"
    did = written(agent, monkeypatch, first, lambda did: ['done "Pressed it."\n'], lambda did: ['done "Pressed it."\n'])
    agent.run("press button 1")
    assert did == ["click #1"] == seen[0]
    told = agent.model.asked[1][0]
    assert told.index("# The draft is saved, so button 1 closes it") < told.index("  -> ok at")       # what it saw stands before the step


def test_a_line_that_does_not_come_holds_nothing_up(visual, monkeypatch):
    agent = visual()
    agent.NOTE = 0.1
    tick = agent.model.tick = lambda: None

    def first(did):
        yield "click #1\n"
        end = time.perf_counter() + 5
        while time.perf_counter() < end:
            agent.model.tick()           # as the real one does while it waits for the next word
            time.sleep(0.01)
    did = written(agent, monkeypatch, first, lambda did: ['done "Pressed it."\n'], lambda did: ['done "Pressed it."\n'])
    monkeypatch.setattr(agent.runner, "run", lambda a: did.append(a.raw) or Result("ok", "now shows something", after="list"))
    start = time.perf_counter()
    out = agent.run("press button 1")
    assert out.status == "done" and did == ["click #1"] and time.perf_counter() - start < 3
    assert agent.model.tick is tick or agent.model.tick == agent.hands.check


def test_an_action_behind_the_step_is_not_run_with_its_line(visual, monkeypatch):
    agent = visual()
    did = written(agent, monkeypatch, lambda did: ["click #1\nclick #2\n# both at once\n"], lambda did: ['done "Pressed it."\n'], lambda did: ['done "Pressed it."\n'])
    monkeypatch.setattr(agent.runner, "run", lambda a: did.append(a.raw) or Result("ok", "now shows something", after="list"))
    agent.run("press button 1")
    assert did == ["click #1"]


def test_ordinary_steps_get_a_small_picture_and_look_a_sharp_one(visual, monkeypatch):
    agent, sizes = visual("look\n", 'done "Ready"\n'), []
    real = agent.eyes.screen.jpeg
    monkeypatch.setattr(agent.eyes.screen, "jpeg", lambda rect, edge=1280, **k: sizes.append(edge) or real(rect, edge, **k))
    agent.run("inspect the form")
    assert sizes == [agent.SMALL, 1600]
    assert "look brings a sharp one" in agent.model.asked[0][0] and "look brings nothing new" not in agent.model.asked[1][0]


def test_a_window_that_hides_its_controls_gets_a_sharp_picture_at_once(visual, monkeypatch):
    from zerodive import agent as module
    monkeypatch.setattr(module, "hides", lambda scene: True)
    agent, sizes = visual('done "Ready"\n', 'done "Ready"\n'), []
    real = agent.eyes.screen.jpeg
    monkeypatch.setattr(agent.eyes.screen, "jpeg", lambda rect, edge=1280, **k: sizes.append(edge) or real(rect, edge, **k))
    agent.run("inspect the form")
    assert sizes and set(sizes) == {1600}


@pytest.mark.parametrize("result, pictures", [
    (Result("ok", "now shows something"), [True, False, False, True]),          # a picture again after two steps by the list
    (Result("weak", "the picture changed, but no control reported a change"), [True, True, True, True]),
    (Result("ok", "clicked by sight", after="picture"), [True, True, True, True])])
def test_steps_that_work_go_by_the_list_for_a_while(visual, monkeypatch, result, pictures):
    agent = visual(*[f"press f{n}\n" for n in (1, 2, 3)], 'done "Ready"\n', 'done "Ready"\n')
    agent.hands.sent = 0

    def run(action):
        agent.hands.sent += 1
        return replace(result)
    monkeypatch.setattr(agent.runner, "run", run)
    agent.run("inspect the panel")
    assert [image for _, image, _ in agent.model.asked][:4] == pictures
    second = agent.model.asked[1][0]
    assert ("No picture this time" in second) != pictures[1] and "after input 1" in second


def test_what_cannot_be_taken_back_is_never_done_without_a_picture(visual, monkeypatch):
    agent = visual("press f1\n", "click #2\n", "click #2\n", 'done "Deleted it."\n', 'done "Deleted it."\n')
    scene = agent.runner.look()
    scene.controls[1] = replace(scene.controls[1], name="Delete account")
    did = []
    monkeypatch.setattr(agent.runner, "run", lambda a: did.append((a.raw, len(agent.model.asked))) or Result("ok", "now shows something"))
    agent.run("delete my account")
    assert did == [("press f1", 1), ("click #2", 3)]
    assert [image for _, image, _ in agent.model.asked][:3] == [True, False, True]
