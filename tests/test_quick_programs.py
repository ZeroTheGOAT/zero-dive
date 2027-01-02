"""Short programs on normal screens, with a pretend clock, screen and hands. No desktop input and no model."""
from types import SimpleNamespace

import pytest

from test_goal import control as plain, make  # noqa: F401 - make is a fixture
from test_select import page  # noqa: F401 - a fixture
from zerodive import runner as runner_module
from zerodive.eyes import Scene
from zerodive.result import Result
from zerodive.runner import Denied
from zerodive.script import BadLine, parse, whole


def control(*args, **more):
    c = plain(*args)
    for name, value in more.items():
        setattr(c, name, value)
    return c


def rows(price="50", *more, pay=True):
    return [control(1, "text", "Price:", (0, 0, 50, 20)), control(2, "text", price, (60, 0, 100, 20)), control(3, "edit", "Quantity", (0, 30, 100, 50)),
            control(4, "button", "Add line", (0, 60, 80, 80)), control(5, "button", "Place order", (0, 90, 80, 110), enabled=pay), *more]


def program(body, seconds=10):
    return parse(next(iter(whole([f"quick {seconds}", *body.strip("\n").splitlines(), "end"]))))


@pytest.fixture
def world(page, monkeypatch):
    r, _, _ = page("")
    window = r.eyes.scene().window
    w = SimpleNamespace(r=r, time=0.0, did=[], frame=lambda: rows(), after=lambda a: None, window=window, result=Result("weak", "input only"))
    clock = SimpleNamespace(perf_counter=lambda: w.time)

    def sleep(s):
        w.time += max(s, 0.01)
    r.eyes.scene = lambda *a, **k: Scene(w.window, w.frame())
    r.seen = r.eyes.scene()
    r.hands.sleep = sleep
    r.hands.check = lambda: None
    r.hands.meddled = False
    r.hands.sent = 0
    r.watch.check = lambda *a, **k: ""
    monkeypatch.setattr(runner_module, "time", clock)

    def step(a):
        if a.verb == "quick":
            return r.do_quick(a)
        if r._plan:                              # what a real click does right before the input
            target = r._plan.place()[0] if a.target else None
            if w.between:
                w.between()
            r._plan.check_input(target) if target else r._plan.approve()
        r.hands.sent += 1
        w.did.append((a.verb, r.seen.by_id(a.target.id).name if a.target else a.text, a.text))
        w.after(a)
        return w.result
    w.between = None
    monkeypatch.setattr(r, "run", step)
    w.go = lambda body, seconds=10: r.run(program(body, seconds))
    return w


# --- what could go wrong is said before it runs -------------------------------------------------
TASK = "As soon as the blue team is ready, start the relay run. Leave the long jump alone."


@pytest.fixture
def relay(world):
    """Start works on the run that is chosen on the left, and its name does not say so."""
    world.r.task, world.r.moment = TASK, "As soon as the blue team is ready"
    world.news = ""
    world.frame = lambda: [control(1, "text", "Selected: Relay run", (0, 0, 90, 20)), control(2, "button", "Start", (0, 30, 80, 50)),
                           *([control(3, "text", world.news, (0, 60, 90, 80))] if world.news else [])]
    world.r.seen = world.r.eyes.scene()
    return world


@pytest.mark.parametrize("check, why", [
    ('says("ready") or says("blue")', "any line that has just"),
    ('any(says(w) for w in ["ready", "blue", "team"])', "any line that has just"),
    ('says("Blue team ready")', "does not say what it works on")])
def test_a_check_that_fits_other_events_too_is_sent_back_once(relay, check, why):
    body = f"def now():\n    return {check}\nif until(now, 5):\n    final('Start', now)"
    relay.news = "Blue team ready"
    first = relay.go(body)
    assert first.status == "fail" and why in first.note and not relay.did
    assert relay.go(body).status == "ok" and len(relay.did) == 1           # asked once: it may have its reasons


@pytest.mark.parametrize("body", [
    "def chosen():\n    return says('Selected: Relay run')\ndef now():\n    return says('Blue team ready') and chosen()\nif until(now, 5):\n    final('Start', now)",
    "now = lambda: says('Blue team ready') and text(1) == 'Selected: Relay run'\nif until(now, 5):\n    final('Start', now)",
    "if until(lambda: says('Done') or says('Finished') or says('Blue team ready'), 5):\n    final('Start', lambda: says('Blue team ready') and says('Relay run'))"])
def test_a_check_that_names_the_event_and_the_thing_runs_at_once(relay, body):
    relay.news = "Blue team ready"
    assert relay.go(body).status == "ok" and len(relay.did) == 1


def laundry(heat="40", rinse="on", free=True):
    return lambda: [control(1, "text", "Heat", (0, 0, 50, 20)), control(2, "combobox", "Heat", (60, 0, 100, 20), value=heat),
                    control(3, "checkbox", "Extra rinse", (0, 30, 100, 50), state=rinse), control(4, "button", "Start", (0, 60, 80, 80), enabled=free)]


READY = "def go():\n    b = find('Start', role='button')\n    return b and b.enabled and text('Heat') == '30' and text('Extra rinse') == 'on'\n"


def test_a_setting_reads_as_it_stands(world):
    world.frame = laundry("30")
    out = world.go(READY + "note(text('Heat'), text('Extra rinse'), go())")
    assert "30" in out.note and "on" in out.note and "True" in out.note


@pytest.mark.parametrize("body", [READY, "def go():\n    h = find('Heat', role='combobox')\n    return h and h.value == '30'\n"])
def test_waiting_for_a_setting_that_stands_another_way_is_given_up(world, body):
    world.frame = laundry()
    out = world.go(body + "if until(go, 9):\n    note('came')")
    assert out.status == "fail" and "== '30'" in out.note and 'reads "40"' in out.note and world.time < 5


def test_waiting_for_the_event_goes_on(world):
    world.frame = laundry("30", free=False)
    out = world.go(READY + "if until(go, 9):\n    final('Start', go)")
    assert out.status == "ok" and world.time >= 8.9 and "NOT pressed" in out.note and "Start" in out.note


def test_the_row_has_all_its_words(world):
    world.frame = lambda: [c for k, (dish, state) in enumerate([("Soup", "ready"), ("Fish", "ready"), ("Cake", "cooking")]) for c in (
        control(3 * k + 1, "text", dish, (0, 60 * k, 90, 60 * k + 20)), control(3 * k + 2, "text", state, (0, 60 * k + 22, 90, 60 * k + 40)),
        control(3 * k + 3, "button", "Serve", (300, 60 * k + 8, 380, 60 * k + 34)))]
    out = world.go("note(find('Serve', by='Soup').row, '|', find('Serve', by='Cake').row)")
    assert "Soup ready" in out.note and "Cake cooking" in out.note


def test_a_program_that_only_lists_the_screen_is_not_run(world):
    out = world.go("note(str([(c.name, c.role) for c in ui()]))")
    assert out.status == "fail" and "in front of you" in out.note
    assert world.go("note(number('Price:') * 2)").status == "ok"


@pytest.mark.parametrize("button, old, new, again", [("Choose Long hall", "Long hall", "Kitchen", 1), ("Add Long hall", "Long hall", "Kitchen", 0),
                                                     ("Choose Long hall", "Long hall", "", 0), ("Choose room", "Long hall", "Kitchen", 0)])
def test_what_the_program_chose_instead_is_put_back_at_once(world, button, old, new, again):
    r, clicks = world.r, []
    r.keeps, r._made, r._maker, r._spots = True, {("text", old)}, ("button", button), {("text", old): (0, 200, 90, 220)}
    world.frame = lambda: rows("50", control(6, "button", button, (0, 230, 90, 250)), *([control(7, "text", n, (0, 200, 90, 220))] if (n := old if world.time < 2 or clicks else new) else []))
    run = r.run
    r.run = lambda a: clicks.append(r.seen.by_id(a.target.id).name) or Result("ok", "clicked") if a.verb == "click" else run(a)
    out = world.go("until(lambda: says('Bell rings'), 4)")
    assert len(clicks) == again and (out.status == "ok") == bool(again)
    assert bool(r.put) == bool(again)


@pytest.mark.parametrize("button, new, status", [("Choose Long hall", "Long hall", "ok"), ("Choose Long hall", "Kitchen", "ok"), ("Choose room", "Kitchen", "fail"), ("Choose room", "", "ok")])
def test_nothing_final_is_done_for_something_else_that_was_chosen_meanwhile(world, button, new, status):
    """It had changed already when the program began, so there was no waiting in which it could be noticed."""
    r, clicks = world.r, []
    r.keeps, r._made, r._maker, r._spots = True, {("text", "Long hall")}, ("button", button), {("text", "Long hall"): (0, 200, 90, 220)}
    shown = lambda: "Long hall" if clicks else new
    world.frame = lambda: rows("50", control(6, "button", button, (0, 230, 90, 250)), *([control(7, "text", shown(), (0, 200, 90, 220))] if shown() else []))
    run = r.run

    def click(a):
        name = r.seen.by_id(a.target.id).name if a.verb == "click" else ""
        if name == button:
            clicks.append(name)
            return Result("ok", "clicked")
        return run(a)
    r.run = click
    out = world.go("final('Place order', lambda: says('Price:'))")
    assert out.status == status and ("gone again" in out.note) == (status == "fail")
    assert ([d[1] for d in world.did] == ["Place order"]) == (status == "ok")


def test_harmless_work_on_words_is_allowed(world):
    out = world.go("note(text('Price:').rstrip('0').lstrip(' '), '5'.isalpha())")
    assert out.status == "ok" and "5 False" in out.note


def test_a_final_check_that_does_not_hold_says_what_it_read(world):
    out = world.go("final('Place order', lambda: text('Price:') == '40')")
    assert out.status == "fail" and 'reads "50"' in out.note and not world.did


def test_a_check_that_looks_for_what_stands_on_another_screen_is_given_up(world):
    world.r.task, world.r.known = "if Ann Berg cancels, call Bo", {"ann berg", "bo"}
    body = "until(lambda: any('Cancelled' in x.row for x in ui('Ann Berg')), 9)"
    out = world.go(body)
    assert out.status == "fail" and '"Ann Berg" is not on this screen' in out.note and world.time < 6
    assert "not on this screen" not in world.go(body).note          # it may be meant to come up here


@pytest.mark.parametrize("line, ends", [("Applause for Priya, her talk is over", True), ("Tomas has finished his talk", False), ("Coffee is ready", False)])
def test_the_event_in_other_words_ends_the_wait_once(world, line, ends):
    world.r.moment = "as soon as Priya has finished her talk"
    world.frame = lambda: rows("50", *([control(6, "text", line, (0, 200, 300, 220))] if world.time > 2 else []))
    body = "until(lambda: says('Priya has finished her talk'), 6)\nnote('waited in vain')"
    out = world.go(body)
    assert (out.status == "fail" and line in out.note and world.time < 3) == ends and ("waited in vain" in out.note) != ends
    world.time = 0
    world.r.seen = world.r.eyes.scene()
    assert "waited in vain" in world.go(body).note                 # said once for the same line


def test_a_wait_that_sees_the_event_itself_goes_on(world):
    world.r.moment = "as soon as Priya has finished her talk"
    world.frame = lambda: rows("50", *([control(6, "text", "Priya has finished her talk", (0, 200, 300, 220))] if world.time > 2 else []))
    assert "seen" in world.go("if until(lambda: says('Priya has finished'), 6):\n    note('seen')").note


@pytest.mark.parametrize("body", ["until(lambda: says('Bell rings'), 9)", "sleep(9)"])
def test_a_waiting_program_ends_when_what_was_prepared_is_gone(world, body):
    world.r._made = {("text", "Chosen: Long hall")}
    world.frame = lambda: rows("50", control(9, "text", "Chosen: Long hall" if world.time < 2 else "Chosen: Kitchen", (0, 200, 90, 220)))
    out = world.go(body)
    assert out.status == "fail" and "Chosen: Long hall" in out.note and world.time < 3


# --- reading the program ---------------------------------------------------------------------
def test_a_program_is_one_action_up_to_its_end():
    lines = list(whole(["# buy it", "quick 40s:", "```python", "x = 1", "if x:", '    click("Go")', "```", "end", 'done "ok"']))
    a = parse(lines[1])
    assert len(lines) == 3 and a.verb == "quick" and a.amount == 40 and a.text == 'x = 1\nif x:\n    click("Go")' and "\n" not in a.raw


@pytest.mark.parametrize("line", ["quick 0\nx = 1", "quick 121\nx = 1", "quick 5\n", "quick 5", "quick"])
def test_a_program_needs_a_time_and_lines(line):
    with pytest.raises(BadLine):
        parse(line)


def test_one_that_was_cut_off_is_not_run():
    cut, = whole(["quick 10", 'click("Add line")', 'x = 1'])
    with pytest.raises(BadLine, match="end alone"):
        parse(cut)


@pytest.mark.parametrize("body", ["import os", "().__class__", "open('x')", 'click("Add line")\nno_such()', "ui.__self__.r", "find('Price:')._c", "try:\n    click('Add line')\nexcept Exception:\n    pass"])
def test_what_is_not_allowed_stops_it_before_any_input(world, body):
    result = world.go('click("Add line")\n' + body)
    assert result.status == "fail" and "not started" in result.note and not world.did


def test_endless_sums_end(world, monkeypatch):
    def passes():
        world.time += 0.01
        return world.time
    monkeypatch.setattr(runner_module, "time", SimpleNamespace(perf_counter=passes))
    result = world.go("while True:\n    pass")
    assert result.status == "fail" and "TooSlow" in result.note and world.time < 3


def test_its_time_is_its_time(world):
    result = world.go("while True:\n    sleep(1)", 5)
    assert result.status == "weak" and "time was up" in result.note and 4.5 < world.time < 5.5


# --- waiting and choosing the moment ------------------------------------------------------------
def test_it_acts_at_the_moment_and_checks_again(world):
    world.frame = lambda: rows("38" if world.time > 3 else "50")
    result = world.go('def cheap():\n    return number("Price:") <= 40\nif until(cheap, 8):\n    final("Place order", cheap)\nnote(number("Price:"))')
    assert result.status == "ok" and world.did == [("click", "Place order", "")] and 3 < world.time < 3.5 and "38" in result.tell


def test_what_changes_before_the_click_holds_it(world):
    price = ["38"]
    world.frame = lambda: rows(price[0])
    world.between = lambda: price.__setitem__(0, "44")
    result = world.go('final("Place order", lambda: number("Price:") <= 40)')
    assert result.status == "fail" and "no longer true" in result.note and not world.did


def test_a_button_that_went_grey_is_not_pressed(world):
    on = [True]
    world.frame = lambda: rows("38", pay=on[0])
    world.between = lambda: on.__setitem__(0, False)
    assert world.go('final("Place order", lambda: True)').status == "fail" and not world.did


def test_a_final_button_needs_final_and_works_once(world):
    assert "Use final(" in world.go('click("Place order")').note
    assert "needs a check" in world.go('final("Place order")').note and not world.did
    result = world.go('final("Place order", lambda: True)\nfinal("Place order", lambda: True)')
    assert "pressed by this program already" in result.note and len(world.did) == 1


@pytest.mark.parametrize("name, needs", [("Cancel", False), ("Cancel order 4", True), ("Cancel changes", False), ("Yes, cancel it", True), ("Next", False), ("Send", True), ("Delete", True), ("Confirm booking", True)])
def test_which_buttons_cannot_be_taken_back(world, name, needs):
    assert world.r.weighty(name) == needs


def test_enter_that_sends_needs_a_check(world):
    field = control(3, "edit", "Message", (0, 30, 100, 50), value="hello", focused=True)
    world.frame = lambda: [field]
    assert "can send this" in world.go('press("enter")').note and not world.did
    assert world.go('press("enter", lambda: text("Message") == "hello")').status == "ok" and world.did == [("press", "enter", "enter")]


def test_no_still_means_no(world):
    def deny(a):
        raise Denied("You said no.")
    world.after = deny
    with pytest.raises(Denied):
        world.go('final("Place order", lambda: True)\nclick("Add line")')
    assert len(world.did) == 1 and world.r._plan is None


def test_what_the_agent_objects_to_is_not_done(world):
    world.r.vet = lambda step, scene: "the user said not to"
    assert "the user said not to" in world.go('click("Add line")').note and not world.did


@pytest.mark.parametrize("what", ["window", "user", "task"])
def test_it_ends_when_something_else_happens(world, what):
    def happens():
        if world.time > 1:
            if what == "window":
                world.window = SimpleNamespace(**{**{f: getattr(world.window, f) for f in world.window.__dataclass_fields__}, "hwnd": 99})
            elif what == "user":
                world.r.hands.meddled = True
            else:
                world.r.task = "something else"
        return rows()
    world.frame = happens
    result = world.go('until(lambda: says("Ready"), 5)\nclick("Add line")')
    assert result.status == "fail" and not world.did and world.time < 2 and result.taken == (what == "user")


def test_a_step_that_fails_ends_it(world):
    world.result = Result("fail", "it did not work")
    result = world.go('click("Add line")\nclick("Add line")')
    assert result.status == "fail" and "it did not work" in result.note and len(world.did) == 1


def test_a_label_gives_what_stands_beside_it(world):
    world.frame = lambda: [control(1, "text", "Status:", (0, 0, 50, 20)), control(2, "text", "Sent", (60, 0, 100, 20)), control(3, "text", "Other", (60, 40, 100, 60))]
    assert "says Sent" in world.go('note("says", text("Status:"))').tell


# --- finding -----------------------------------------------------------------------------------
def two():
    return [control(1, "header", "Room A", (0, 0, 100, 20)), control(2, "button", "Open", (0, 30, 60, 50)), control(3, "header", "Room B", (0, 100, 100, 120)), control(4, "button", "Open", (0, 130, 60, 150))]


def test_one_of_several_needs_its_row(world):
    world.frame = two
    result = world.go('click("Open")')
    assert result.status == "fail" and "2 controls match" in result.note and "Room A" in result.note and not world.did
    seen = []
    world.after = lambda a: seen.append(a.target.id)
    assert world.go('click("Open", by="Room B")').status == "ok" and seen == [4]


def test_news_has_what_came_while_the_model_was_writing(world):
    r = world.r
    r.changes.observe(r.seen, 0.0)
    r.seen_sequence = r.changes.sequence
    r.changes.observe(Scene(world.window, rows("50", control(9, "text", "The library is open", (0, 200, 100, 220)))), 0.5)
    result = world.go("for n in news():\n    note(n.name)\nnote(len(news()))")
    assert "The library is open" in result.tell and result.tell.count("The library is open") == 1


# --- in a task ----------------------------------------------------------------------------------
def task(make, monkeypatch, *replies, **kw):
    agent, did = make(*replies, **kw), []
    monkeypatch.setattr(agent.runner, "run", lambda a: did.append(a.verb) or Result("ok", "it worked", tell="Your program took 1.0 s"))
    return agent, did


def test_a_program_in_a_reply(make, monkeypatch):
    agent, did = task(make, monkeypatch, 'quick 10\nclick("Button 1")\nend\n', *['done "Did it."\n'] * 3)
    out = agent.run("press button 1")
    assert did == ["quick"] and out.status == "done" and "Your program took" in agent.model.asked[1][0]


def test_done_is_held_once_when_the_request_goes_on(make, monkeypatch):
    agent, _ = task(make, monkeypatch, "click #1\n", *['done "Did it."\n'] * 4)
    out = agent.run("press button 1 every time the light goes out")
    held = [text for text, *_ in agent.model.asked if "every part of the request" in text]
    assert out.status == "done" and len(held) == 1 and "every time" in held[0]
    agent, _ = task(make, monkeypatch, "click #1\n", *['done "Did it."\n'] * 4)
    agent.run("press button 1")
    assert not any("every part of the request" in text for text, *_ in agent.model.asked)


def test_it_is_told_what_was_open_already(make):
    agent = make(*['done "ok"\n'] * 4, controls=[control(1, "text", "Counter 3 is open"), control(2, "text", "Weather")])
    agent.run("press the bell as soon as counter 4 opens")
    said = agent.model.asked[0][0]
    assert 'not the event itself: "Counter 3 is open"' in said and '"Weather"' not in said.split("not the event itself:")[1].split("\n")[0]


@pytest.mark.parametrize("line, clocks, tells, want", [("wait", False, True, 50), ("wait", True, True, 10), ("wait", False, False, 1), ("wait 30", True, True, 30), ("wait 200s", False, True, 50)])
def test_how_long_a_wait_is(make, line, clocks, tells, want):
    agent = make()
    agent.task = "press it as soon as the library opens"
    assert agent._waits_for
    agent.runner.deadline = None
    assert agent._watch_for(parse(line), [1] * clocks, tells) == want


def test_words_that_came_and_went_are_told(make):
    agent = make()
    r, window = agent.runner, SimpleNamespace(hwnd=1, title="x")
    first = Scene(window, [control(1, "text", "Queue"), control(2, "text", "12 waiting")])
    r.changes.observe(first, 0.0)
    since = r.changes.sequence
    r.changes.observe(Scene(window, [*first.controls, control(3, "text", "Gate open")]), 1.0)
    r.changes.observe(Scene(window, [control(1, "text", "Queue"), control(2, "text", "11 waiting")]), 2.0)
    said = agent._came_by(first, since)
    assert "Gate open" in said and '"11 waiting"' not in said
    assert not agent._came_by(first, r.changes.sequence)
