"""Selecting text with the mouse and copying it, acting in the right moment, and not going on blindly: on a pretend screen."""
from types import SimpleNamespace

import numpy as np
import pytest

from test_goal import FakeModel, control, make  # noqa: F401 - make is a fixture
from zerodive import agent as agent_module, live, selecting
from zerodive.eyes import Control, Scene
from zerodive.passage import spans
from zerodive.result import Result
from zerodive.runner import Runner, _timeless
from zerodive.script import BadLine, parse

ID = "7f3e9a10-4bd2-4c55-9f0e-2b6c81d7a4e9"
PAGE = f"Details\nSession: {ID}, started today.\nThe harbour opens at six. Boats with a red flag\xa0leave first (at 6.15), and the “others” wait! After noon nobody leaves\nThe harbour is closed."


@pytest.mark.parametrize("ask, want", [
    ((ID,), ID),
    (("7f3e9a10", "", "word"), ID),
    (("4c55", "", "word"), ID),
    (("harbour OPENS",), "harbour opens"),
    (("red flag leave",), "red flag\xa0leave"),
    (('the "others"',), "the “others”"),
    (("Boats with", "", "sentence"), "Boats with a red flag\xa0leave first (at 6.15), and the “others” wait!"),
    (("nobody", "", "sentence"), "After noon nobody leaves"),
    (("started", "", "line"), f"Session: {ID}, started today."),
    (("Session:", "opens at six."), f"Session: {ID}, started today.\nThe harbour opens at six."),
    (("The harbour", "is closed"), "The harbour is closed"),
    (("Boats with a...",), "Boats with a"),
    (("no such thing",), None), (("Details", "no such thing"), None), (("...",), None),
])
def test_which_letters_are_meant(ask, want):
    found = spans(PAGE, *ask)
    assert (PAGE[slice(*found[0])] if found else None) == want


def test_every_place_with_these_words():
    assert [PAGE[i:j] for i, j in spans(PAGE, "the harbour")] == ["The harbour"] * 2


def test_the_ways_to_say_it():
    a = parse(f'select "{ID}"')
    assert (a.verb, a.text, a.words, a.target) == ("select", ID, ("", "", ""), None)
    assert parse('select word "7f3e"').words[0] == "word"
    assert parse('select "The harbour" -> "at six."').words == ("", "at six.", "")
    assert parse('select sentence "opens" by "Rules"').words == ("sentence", "", "Rules")
    a = parse("select #12")
    assert a.verb == "select" and a.target.id == 12 and not a.text
    assert parse("select all").words == ("all",)
    for line in ('select "Town" "Oslo"', 'select #5 "Oslo"', "select #3 on", 'choose "Town" "Oslo"'):      # a list or a checkbox, as before
        assert parse(line).verb == "set", line
    with pytest.raises(BadLine):
        parse("select")


RECT = (0, 0, 800, 600)


@pytest.fixture
def page(monkeypatch):
    """A window that tells where its letters are: every letter is 10 wide, and the mouse selects from one to the other."""
    monkeypatch.setattr("zerodive.runner.Apps._load", lambda self: self._ready.set())
    monkeypatch.setattr(Runner, "_ready", lambda self: None)
    monkeypatch.setattr(selecting.desktop, "popups", lambda window: [])
    window = SimpleNamespace(hwnd=1, title="Page", exe="app.exe", pid=7, rect=RECT, cls="x")
    clip = SimpleNamespace(count=0, text="")
    monkeypatch.setattr(selecting.desktop, "copies", lambda: clip.count, raising=False)
    monkeypatch.setattr(selecting.desktop, "copied", lambda: clip.text, raising=False)

    def build(text, controls=(), tells=True, selectable=True, slip=0):
        did, state = [], SimpleNamespace(selected="")

        def passage(windows, what="", first="", last="", unit="", key=None, near=None, **_):
            if not tells:
                return None
            there = spans(text, first, last, unit) if first else [(0, len(text))]
            if not there:
                return dict(text="", lines=[], count=0)
            i, j = there[0]
            box = lambda n: (100 + 10 * n, 50, 110 + 10 * n, 70)
            return dict(text=text[i:j], lines=[1], count=len(there), selected=state.selected, start=box(i), end=box(j - 1))

        def drag(x1, y1, x2, y2):
            did.append((x1, y1, x2, y2))
            if selectable:
                a, b = sorted((round((x1 - 100) / 10), round((x2 - 100) / 10) + slip * (len(did) == 1)))
                state.selected = text[a:b]

        def press(combo):
            did.append(combo)
            if combo == "ctrl+c" and state.selected:
                clip.count, clip.text = clip.count + 1, state.selected
        eyes = SimpleNamespace(scene=lambda *a, **k: Scene(window, list(controls)), passage=passage, selected=lambda: state.selected,
                               screen=SimpleNamespace(thumb=lambda r: np.zeros((4, 4, 3), np.int16), crop=lambda r: (np.zeros((4, 4, 3), np.uint8), r)))
        hands = SimpleNamespace(sleep=lambda s: None, drag=drag, press=press, sent=0, meddled=False, check=lambda: None, give_way=lambda: None, regain=lambda: None,
                                click=lambda x, y, *a: did.append(("click", x, y, *a)))
        return Runner(eyes, hands), did, clip
    return build


def test_the_mouse_goes_from_the_first_letter_to_the_last(page):
    runner, did, clip = page(f"Session: {ID} open")
    result = runner.run(parse('select word "7f3e9a10"'))
    assert result.status == "ok" and ID in result.note and did == [(191, 60, 549, 60)]
    result = runner.run(parse("press ctrl+c"))
    assert result.status == "ok" and result.note == f'copied "{ID}"' and clip.text == ID


def test_a_selection_that_is_too_short_is_put_right(page):
    runner, did, _ = page(f"Session: {ID} open", slip=-1)
    assert runner.run(parse(f'select "{ID}"')).status == "ok"
    assert len([d for d in did if len(d) == 4]) == 2


def test_nothing_selected_is_told(page):
    runner, _, clip = page("These words refuse", selectable=False)
    result = runner.run(parse('select "words refuse"'))
    assert result.status == "fail" and "cannot be selected" in result.note
    result = runner.run(parse("press ctrl+c"))
    assert result.status == "fail" and "nothing was copied" in result.note and not clip.count
    assert "not in this window" in runner.run(parse('select "other words"')).note


def test_a_program_that_does_not_tell_its_letters(page):
    runner, did, _ = page("x", [control(1, "text", ID, (100, 50, 500, 70)), control(2, "edit", "Notes", (100, 100, 500, 300))], tells=False)
    runner.look = None
    runner.seen = runner.eyes.scene()
    runner._reach = lambda target: (runner.seen.by_id(target.id), runner.seen)
    assert runner.run(parse("select #1")).status == "weak" and did == [(101, 60, 499, 60)]
    assert runner.run(parse("select #2")).status == "weak" and did[-1] == ("click", 300, 200, "left", 3)
    assert "Drag from the first letter" in runner.run(parse('select "some of it"')).note


def test_a_choice_is_clicked(page, monkeypatch):
    runner, did, _ = page("Inbox", [control(1, "listitem", "Inbox", (10, 10, 90, 30))])
    clicked = []
    monkeypatch.setattr(runner, "_click", lambda a, *k: clicked.append(a.target.name) or Result("ok"))
    assert runner.run(parse('select "Inbox"')).status == "ok" and clicked == ["Inbox"] and not did


# --- the right moment -------------------------------------------------------------------------
def test_when_is_understood():
    a = parse('when "Ready" click #4')
    assert (a.verb, a.target.name, a.words, a.then.verb, a.then.target.id) == ("when", "Ready", ("there",), "click", 4)
    assert parse('when gone "Loading" -> press enter').words == ("gone",)
    a = parse("when #7 < 40.5 click #9")
    assert (a.target.id, a.words, a.text, a.then.target.id) == (7, ("<",), "40.5", 9)
    assert parse('when #7 goes click #9'.replace("goes", "changes")).words == ("changes",)
    a = parse('when "Status" by "Gate 4" = "Open" type #2 "go\\n"')
    assert (a.target.near, a.words, a.text, a.then.text) == ("Gate 4", ("=",), "Open", "go\n")
    for line in ('when "Ready"', "when ready click #4", 'when #7 < click #9', 'when "x" done "y"', 'when "x" when "y" click #1'):
        with pytest.raises(BadLine):
            parse(line)


@pytest.fixture
def moment(page, monkeypatch):
    """A window that changes with every look."""
    def build(line, *scenes):
        runner, did, _ = page("")
        frames = [list(controls) for controls in scenes]
        window = runner.eyes.scene().window
        now = [0.0]
        monkeypatch.setattr("zerodive.runner.time", SimpleNamespace(perf_counter=lambda: now[0], monotonic=lambda: now[0]))
        runner.seen = Scene(window, frames[0])

        def scene(*a, **k):
            now[0] += 0.5
            return Scene(window, frames.pop(0) if len(frames) > 1 else frames[0])
        runner.eyes.scene = scene
        clicked = []
        monkeypatch.setattr(runner, "do_click", lambda a: clicked.append(str(a.target)) or Result("ok", "clicked"))
        return runner.run(parse(line)), clicked
    return build


def price(value, *more):
    return [control(1, "text", value, (0, 0, 50, 20)), control(2, "button", "Order", (0, 40, 50, 60)), *more]


@pytest.mark.parametrize("line, values", [
    ("when #1 < 40 click #2", ("$41.20", "$40.00", "$39.90")),
    ("when #1 changes click #2", ("Closed", "Closed", "Open")),
    ('when #1 = "Open" click #2', ("Closed", "Closing", "Open now")),
    ('when "Open" click #2', ("Closed", "Closed", "Open")),
    ('when gone "Loading" click #2', ("Loading 1", "Loading 2", "Here")),
])
def test_it_acts_in_the_moment(moment, line, values):
    result, clicked = moment(line, *map(price, values))
    assert result.status == "ok" and clicked == ["#2"] and "it happened" in result.note


def test_it_never_acts_before_and_tells_what_else_is_new(moment):
    result, clicked = moment("when #1 < 40 click #2", *[price("$41.20")] * 5, price("$41.30", control(3, "text", "Trading is halted", (0, 80, 90, 99))))
    assert result.status == "weak" and "Trading is halted" in result.note and not clicked
    result, clicked = moment("when #1 < 40 click #2", price("$41.20"), price("$42.00"))
    assert result.status == "fail" and "has not happened" in result.note and not clicked


def test_a_wait_for_words_also_ends_with_other_news(moment, monkeypatch):
    monkeypatch.setattr(Runner, "_until", lambda self, test, *a: next(Result("ok", "there") for _ in range(20) if test(self.eyes.scene())))
    monkeypatch.setattr(Runner, "_mine", lambda self: None)
    for watchful, note in ((True, "A page is missing"), (False, "there")):
        monkeypatch.setattr(Runner, "watchful", property(lambda self: watchful, lambda self, value: None), raising=False)
        result, _ = moment('wait "Finished" 60', *[price("1:00:01")] * 6, *[price("1:00:09", control(3, "text", "A page is missing", (0, 80, 90, 99)))] * 6, price("Finished"))
        assert note in result.note


@pytest.mark.parametrize("before, now, seconds, only_time", [
    ("39 Backup starting", "36 Backup starting", 3, True), ("2 min ago", "3 min ago", 5, True),
    ("39 Backup starting", "Backup started", 3, False), ("$41.20", "$39.90", 3, False), ("410 left", "250 left", 3, False),
])
def test_a_countdown_is_no_event(page, before, now, seconds, only_time):
    runner, _, _ = page("")
    window = runner.eyes.scene().window
    alike, places = runner._as_before(Scene(window, price(before), taken=10), Scene(window, price(now), taken=10 + seconds))
    assert alike == only_time and bool(places) == only_time


def test_colours_and_shapes_of_the_list_are_no_change(page):
    runner, _, _ = page("")
    window = runner.eyes.scene().window
    shown = [Control(1, "text", "High", (0, 0, 9, 9), state="painted light blue"), Control(2, "shape", "blue circle", (20, 0, 29, 9))]
    assert runner._as_before(Scene(window, shown), Scene(window, [Control(1, "text", "High", (0, 0, 9, 9))]))[0]


def test_a_button_with_a_new_price_is_still_that_button():
    old = control(3, "button", "Order for 64.47", (0, 40, 50, 60))
    scene = lambda *more: Scene(None, [control(8, "button", "Order for 64.61", (0, 40, 50, 60)), *more])
    assert Runner._same_control(scene(), old).id == 8
    assert Runner._same_control(scene(control(9, "button", "Order for 31", (0, 80, 50, 99))), old) is None


def test_the_news_tells_what_is_said_before_its_buttons():
    said = [control(n, "button", f"Ban {n}x", (0, 0, 9, 9)) for n in range(5)] + [control(9, "text", "The key is under the mat", (0, 9, 9, 19))]
    assert Runner._what_is_new(Scene(None, said), set()).startswith('text "The key')


def test_a_wait_for_words_that_are_there_says_so(moment, monkeypatch):
    monkeypatch.setattr(Runner, "watchful", property(lambda self: True, lambda self, value: None), raising=False)
    result, _ = moment('wait "Closed" 60', price("Closed"), price("Closed"))
    assert "already" in result.note


def test_a_bare_number_means_seconds():
    assert [parse(x).amount for x in ("wait 30", "wait 5", "wait 500", "wait 80ms", "wait 55")] == [30000, 5000, 500, 80, 50000]


def test_words_that_are_there_already_are_no_event(moment):
    result, clicked = moment('when "Library opens" click #2', price("12 Library opens, all floors"))
    assert result.status == "fail" and "on the screen already" in result.note and not clicked
    result, clicked = moment('when gone "Loading" click #2', price("Here"))
    assert result.status == "fail" and not clicked


@pytest.mark.parametrize("line, how, value", [
    ('when text "Delivered" click #4', "there", ""), ('when "Delivered" appears click #4', "there", ""), ('when "Delivered" shows up, click #4', "there", ""),
    ('when "Loading" disappears click #4', "gone", ""), ('when #5 changes to "Open" click #4', "=", "Open"), ('when #5 becomes "Open" then click #4', "=", "Open"),
    ('when #5 says "Open" click #4', "=", "Open"), ("when #5 goes above 64.50 click #4", ">", "64.50"), ("when #5 at least 7 click #4", ">=", "7"),
    ("when #5 changes click #4", "changes", ""), ('when #5 is "Open" click #4', "=", "Open"),
])
def test_when_understands_other_wordings(line, how, value):
    a = parse(line)
    assert (a.words, a.text, a.then.target.id) == ((how,), value, 4)


def test_a_limit_is_watched_as_a_number(moment):
    result, clicked = moment('when "64.5" click #2', price("$64.47"), price("$64.53"))
    assert result.status == "fail" and "when #1 > 64.5" in result.note and not clicked
    result, clicked = moment("when #1 > 64.5 click #2", price("$64.47"), price("$64.53"))
    assert result.status == "ok" and clicked == ["#2"]


def test_no_number_like_it_is_no_reason_to_object(moment):
    result, clicked = moment('when "64.5" click #2', price("Closed"), price("Closed"), price("64.5"))
    assert result.status == "ok" and clicked == ["#2"]


def test_words_that_come_up_once_more(moment, monkeypatch):
    twice = price("Disconnected", control(3, "text", "Disconnected", (0, 80, 90, 99)))
    line = 'when "Disconnected" click #2'
    monkeypatch.setattr(Runner, "_waited_for", ("disconnected", 0.0))        # it was told that they are there, and writes the same again
    result, clicked = moment(line, *[price("Disconnected")] * 4, twice)
    assert result.status == "ok" and clicked == ["#2"] and "after" in result.note
    result, clicked = moment(line, price("Disconnected"), price("Connecting"), price("Disconnected"))
    assert result.status == "ok" and clicked == ["#2"]


def test_a_word_that_is_there_twice_now_is_news():
    one = [control(1, "text", "Disconnected", (0, 0, 9, 9))]
    two = one + [control(2, "text", "Disconnected", (0, 20, 9, 29))]
    assert "Disconnected" in Runner._what_is_new(Scene(None, two), Runner._names(Scene(None, one)))
    assert not Runner._what_is_new(Scene(None, one), Runner._names(Scene(None, two)))


def test_the_button_and_not_the_heading_with_its_words(page):
    runner, _, _ = page("")
    heading, button = control(1, "header", "Add To Cart", (0, 0, 90, 20)), control(2, "button", "Add To Cart", (0, 40, 90, 60))
    found = lambda line, *cs: [c.id for c in runner._match_name(Scene(None, list(cs)), parse(line).target)]
    assert found('click "Add To Cart"', heading, button) == [2]
    assert found('click header "Add To Cart"', heading, button) == [1]
    assert found('click "Add To Cart"', heading) == [1]
    assert len(found('click "Add To Cart"', heading, button, control(3, "button", "Add To Cart", (0, 80, 90, 99)))) == 3


def test_what_a_card_showed_is_still_told(page, monkeypatch):
    """A newer method had taken the name of this one."""
    runner, _, _ = page("")
    old, now = Scene(None, [control(1, "button", "?", (0, 0, 9, 9))]), Scene(None, [control(1, "button", "falcon", (0, 0, 9, 9))])
    runner.eyes.scene = lambda *a, **k: now
    assert "falcon" in runner._news(old)


@pytest.mark.parametrize("words", ["15s", "2:30", "00:18.02", "−04:26.98", "1:55:53 AM", "11:07 pm"])
def test_clocks_only_tell_the_time(words):
    assert _timeless(words) == "<time>"
    assert _timeless("Room 12") == "room 12" and _timeless("$4.50") == "$4.50"


def test_a_clock_does_not_end_the_watch(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(live, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    pixels = np.zeros((240, 240, 3), np.uint8)

    def sleep(seconds):
        now[0] += seconds
        pixels[10:30, 10:60] = int(now[0] * 60) % 250         # the clock
        if now[0] > 2:
            pixels[100:140, 100:140] = 255
    rect = (0, 0, 240, 240)
    feed = live.LiveVision()
    hands = SimpleNamespace(check=lambda: None, sleep=sleep)
    screen = SimpleNamespace(crop=lambda r, fresh: (pixels, rect))
    feed.observer = SimpleNamespace(in_view=lambda: True, screen=screen, rect=rect, original=live.sample(pixels))
    feed.wait_for_change(hands, 10, [(10, 10, 60, 30)])
    assert 2 < now[0] < 3


def test_a_video_does_not_end_the_watch_but_new_words_do(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(live, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    pixels, rect = np.zeros((240, 240, 3), np.uint8), (0, 0, 240, 240)

    def sleep(seconds):
        now[0] += seconds
        pixels[10:100, 10:160] = int(now[0] * 700) % 250
    feed = live.LiveVision()
    hands = SimpleNamespace(check=lambda: None, sleep=sleep)
    feed.observer = SimpleNamespace(in_view=lambda: True, screen=SimpleNamespace(crop=lambda r, fresh: (pixels.copy(), rect)), rect=rect, original=live.sample(pixels.copy()))
    feed.wait_for_change(hands, 20, tells=True)
    assert 4 < now[0] < 5
    now[0] = 0.0
    feed.wait_for_change(hands, 20, same=lambda: now[0] < 1, tells=True)
    assert 1 <= now[0] < 1.5


# --- in a task --------------------------------------------------------------------------------
def steps(agent, monkeypatch, result=lambda a: Result("ok", "now shows something")):
    did = []
    monkeypatch.setattr(agent.runner, "run", lambda a: did.append(a.raw) or result(a))
    return did


def test_a_step_before_the_moment_is_questioned_once(make, monkeypatch):
    agent = make("click #1\n", "click #1\n", 'done "Started it."\n')
    did = steps(agent, monkeypatch)
    agent.run("start the timer as soon as the library opens")
    assert did == ["click #1"] and "as soon as the library opens" in agent.model.asked[1][0] and len(agent.model.asked) >= 3


def test_selected_is_not_copied(make, monkeypatch):
    agent = make('select "the boats"\n', 'done "Copied the sentence."\n', "press ctrl+c\n", 'done "Copied the sentence."\n')
    did = steps(agent, monkeypatch, lambda a: Result("ok", 'copied "the boats"' if a.verb == "press" else 'selected "the boats"', proves=True))
    out = agent.run("copy the sentence about the boats")
    assert did == ['select "the boats"', "press ctrl+c"] and out.status == "done" and "only selected" in agent.model.asked[2][0]
    agent = make('select "the boats"\n', *['done "Copied the sentence."\n'] * 3)
    steps(agent, monkeypatch, lambda a: Result("ok", 'selected "the boats"', proves=True))
    out = agent.run("copy the sentence about the boats")
    assert out.status == "failed" and "didn't copy" in out.answer


def test_a_step_after_watching_is_not_held_up(make, monkeypatch):
    agent = make('wait "Open" 5\n', "click #1\n", 'done "Started it."\n')
    did = steps(agent, monkeypatch)
    agent.run("start the timer as soon as the library opens")
    assert did == ['wait "Open" 5', "click #1"] and not any("tied to a moment" in x[0] for x in agent.model.asked)


@pytest.mark.parametrize("task, moment", [
    ("book the small room at ten. If that is gone, take the next free one", False), ("order the blue one, if it is sold out use the green one", False),
    ("reserve seat 4. If not, choose seat 5", False), ("ask Ben along. If he can't come, invite Kim", False), ("if Ben can't come, tell Kim", True), ("watch the seat and if it is gone, press refresh", True), ("if the light turns red, press stop", True),
    ("book it. If that is taken, take the next, but only after the bell rings", True)])
def test_a_fallback_is_no_moment(make, task, moment):
    agent = make()
    agent.task = task
    assert bool(agent._waits_for) == agent._conditional == moment


@pytest.mark.parametrize("task", ["click the first button once more", "press the button until it says 5", "close that if you can"])
def test_no_moment(make, task):
    agent = make()
    agent.task = task
    assert not agent._waits_for


def test_payment_data_is_never_made_up(make, monkeypatch):
    fields = [control(1, "edit", "Card number", (0, 0, 200, 20)), control(2, "edit", "Quantity", (0, 30, 200, 50))]
    agent = make()
    scene = Scene(SimpleNamespace(hwnd=1, title="Shop", rect=RECT, exe="chrome.exe", cls="x"), fields)
    agent.runner.seen = scene
    agent.during = ""
    agent.task = "buy the blue lamp, 3 of them"
    assert "never be made up" in agent._made_up(parse('type #1 "4242 4242 4242 4242"'), scene)
    assert not agent._made_up(parse('type #2 "3"'), scene)
    agent.task += ". My card is 4000-0000 0000 0002"
    assert not agent._made_up(parse('type #1 "4000 0000 0000 0002"'), scene)


def test_a_question_that_nobody_answers_is_not_the_end(make, monkeypatch):
    agent = make('ask "Which hours?"\n', 'click #1\n', 'done "Booked from the note."\n')
    did = steps(agent, monkeypatch)
    agent.ask = lambda question: "(no answer)"
    out = agent.run("book the room for the hours in the note")
    assert did == ["click #1"] and out.status == "done" and "Nobody answered" in agent.model.asked[1][0]
    agent = make('ask "Which hours?"\n', 'ask "Which hours?"\n')
    agent.ask = lambda question: "(no answer)"
    assert "didn't receive" in agent.run("book the room for the hours in the note").answer


def test_the_same_words_from_other_screens_are_not_sent_a_third_time(make):
    agent = make()
    agent.during, agent._told_moment, agent.task = "", True, "send the boat north"
    agent.runner.look()
    agent.out = SimpleNamespace(history=['type #1 "go north"  -> ok', 'type #2 "go north"  -> ok'], actions=2)
    assert "exactly this 2 times" in agent._doubt(parse('type #3 "go north"'), agent.runner.seen)
    assert not agent._doubt(parse('type #3 "go south"'), agent.runner.seen)


def test_refused_words_are_not_sent_again_and_again(make, monkeypatch):
    agent = make(*['type #1 "go north"\n'] * 3, 'done "It did not work."\n')
    did = steps(agent, monkeypatch, lambda a: Result("ok", 'now shows text "Say again"'))
    agent.run("send the boat north with the command line")
    assert len(did) == 2 and "exactly this 2 times" in agent.model.asked[3][0]


def test_a_sentence_before_the_command_does_no_harm(make, monkeypatch):
    agent = make('The page is open now, so I press it.\nclick #1\n', 'done "Pressed it."\n', 'done "Pressed it."\n')
    did = steps(agent, monkeypatch)
    agent.run("press button 1")
    assert did == ["click #1"]


def test_only_a_sentence_is_told(make, monkeypatch):
    agent = make("The page is open now, so I press it.\n", "click #1\n", 'done "Pressed it."\n', 'done "Pressed it."\n')
    did = steps(agent, monkeypatch)
    agent.run("press button 1")
    assert did == ["click #1"] and "a thought and not a command" in agent.model.asked[1][0]


def test_a_page_drawn_anew_does_not_end_the_watch(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(live, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    pixels, rect = np.zeros((240, 240, 3), np.uint8), (0, 0, 240, 240)
    feed = live.LiveVision()
    hands = SimpleNamespace(check=lambda: None, sleep=lambda s: now.__setitem__(0, now[0] + s))
    feed.observer = SimpleNamespace(in_view=lambda: True, screen=SimpleNamespace(crop=lambda r, fresh: (pixels, rect)), rect=rect, original=live.sample(pixels))
    looks = iter([True, False, True, True, False, False])
    feed.wait_for_change(hands, 20, same=lambda: next(looks))
    assert next(looks, None) is None and now[0] < 3


def test_choosing_an_entry_is_not_held_back(make, monkeypatch):
    agent = make("click #2\n", 'when "opens" click #1\n', 'done "Started it."\n', 'done "Started it."\n', controls=[control(1, "button", "Go", (0, 0, 50, 40)), control(2, "button", "Select the timer", (60, 100, 90, 120))])
    did = steps(agent, monkeypatch)
    agent.run("start the timer as soon as the library opens")
    assert did[0] == "click #2"


def test_when_seen():
    assert parse('when seen "lid open" click "Go"').target.name == "lid open"


def test_what_a_waiting_button_works_on_is_asked_once(make, monkeypatch):
    line = 'when "opens" click #1\n'
    agent = make(line, line, 'done "Started it."\n', 'done "Started it."\n', controls=[control(1, "button", "Submit", (0, 0, 50, 40))])
    did = steps(agent, monkeypatch)
    agent.run("start the timer when the library opens")
    assert "does not say what it works on" in agent.model.asked[1][0] and did == [line.strip()]
    for name in ("Start timer", "Go"):          # what can be taken back is not worth a whole reply
        agent = make(line, 'done "Started it."\n', 'done "Started it."\n', controls=[control(1, "button", name, (0, 0, 50, 40))])
        did = steps(agent, monkeypatch)
        agent.run("start the timer when the library opens")
        assert did == [line.strip()] and "does not say what it works on" not in agent.model.asked[1][0]


def test_a_thought_is_given_back_whole(make, monkeypatch):
    thought = "The button works on the item in the header, and that is still another one than the user asked for, so the first thing to do is to change it, and for that I press #7"
    agent = make(thought + "\n", "click #7\n", 'done "Did it."\n', 'done "Did it."\n')
    did = steps(agent, monkeypatch)
    agent.run("press button 1")
    assert thought in agent.model.asked[1][0] and did == ["click #7"]


def test_a_click_tells_what_went_away():
    a, b = control(1, "text", "Milk", (0, 0, 9, 9)), control(2, "text", "Milk", (0, 20, 9, 29))
    other = control(3, "text", "Bread", (0, 40, 9, 49))
    tell = lambda x, y: Runner._difference(Scene(None, x), Scene(None, y))
    assert tell([a, other], [a]) == 'no longer shows text "Bread"'
    assert tell([a], [a, b]) == 'now shows once more text "Milk"'
    assert "Check on the screen" in tell([a], [control(1, "text", "Milk", (0, 50, 9, 59))])


def test_another_item_is_news_and_a_counter_is_not():
    new = lambda x, y: Runner._what_is_new(Scene(None, [control(1, "text", y, (0, 0, 9, 9))]), Runner._names(Scene(None, [control(1, "text", x, (0, 0, 9, 9))])))
    assert new("Gate B12 next", "Gate B14 next") and new("INV-204", "INV-205")
    assert not new("39 seats left", "38 seats left") and not new("Order for $64.47", "Order for $64.61")


@pytest.mark.parametrize("before, now, another", [
    ("Invoice #12", "Invoice #13", True), ("Chapter No. 4", "Chapter No. 5", True), ("Due 14 March", "Due 15 March", True), ("Part 20417-3", "Part 20417-5", True),
    ("Score 120", "Score 135", False), ("Page views 88", "Page views 91", False), ("5 marks", "6 marks", False), ("Marks 5", "Marks 6", False), ("Volume 40", "Volume 45", False)])
def test_only_a_number_that_names_something_makes_another_thing(before, now, another):
    assert (Runner._news_key("text", before) != Runner._news_key("text", now)) == another


def test_the_first_wait_is_not_questioned(make, monkeypatch):
    agent = make("wait 20\n", 'done "It opened."\n', 'done "It opened."\n')
    did = steps(agent, monkeypatch)
    agent.run("start the timer as soon as the library opens")
    assert did == ["wait 20"] and "Before the moment comes, find out" in agent_module.LIVE_SYSTEM
    agent = make("wait 2\n", 'done "Waited."\n', 'done "Waited."\n')
    did = steps(agent, monkeypatch)
    agent.run("wait two seconds")
    assert did == ["wait 2"]


def test_an_earlier_step_is_told_with_the_name_of_its_control(make, monkeypatch):
    agent = make("click #2\n", 'click "Button 3"\n', 'done "Did it."\n', 'done "Did it."\n')
    steps(agent, monkeypatch)
    agent.run("press button 2 and 3")
    assert 'click #2 (#2 was button "Button 2")  -> ok' in agent.model.asked[1][0] and 'click "Button 3"  -> ok' in agent.model.asked[2][0]


def test_what_came_up_while_the_model_was_writing(page, monkeypatch):
    runner, _, _ = page("")
    now, window = [100.0], runner.eyes.scene().window
    monkeypatch.setattr("zerodive.runner.time", SimpleNamespace(perf_counter=lambda: now[0], monotonic=lambda: now[0]))
    closed, opened = Scene(window, price("Closed")), Scene(window, price("Open"))
    clicked = []
    monkeypatch.setattr(runner, "do_click", lambda a: clicked.append(str(a.target)) or Result("ok", "clicked"))
    runner.seen, runner._looked = closed, 99.0
    runner._note_new(opened)
    runner.seen, runner.eyes.scene = opened, lambda *a, **k: opened
    now[0] = 102.0
    assert runner.run(parse('when "Open" click #2')).status == "ok" and clicked == ["#2"]
    now[0] = 190.0                                       # and this long after, it is no event any more
    assert runner.run(parse('when "Open" click #2')).status == "fail" and clicked == ["#2"]


def test_a_preparation_that_the_program_takes_back(moment, monkeypatch):
    size = lambda s: price("Closed", control(3, "text", s, (0, 80, 90, 99)))
    monkeypatch.setattr(Runner, "_made", {("text", "Large")})
    result, clicked = moment('when "Open" click #2', size("Large"), size("Large"), size("Small"), size("Small"))
    assert result.status == "fail" and 'gone again: text "Large"' in result.note and not clicked
    result, clicked = moment('when "Open" click #2', size("Large"), size("Large"), price("Open", control(3, "text", "Large", (0, 80, 90, 99))))
    assert result.status == "ok" and clicked == ["#2"]


def test_what_a_step_brought_is_kept_until_the_next_page(page):
    runner, _, _ = page("")
    scene = lambda *names: Scene(None, [control(i + 1, "text", n, (0, 20 * i, 9, 20 * i + 9)) for i, n in enumerate(names)])
    runner._brought(scene("Small"), scene("Large"))
    assert runner._made == {("text", "Large")}
    runner._brought(scene("Large"), scene("a", "b", "c", "d"))
    assert not runner._made


def test_what_its_own_step_brought_is_no_news(page, monkeypatch):
    runner, _, _ = page("")
    now, window, size = [0.0], runner.eyes.scene().window, control(3, "text", "Large", (0, 80, 90, 99))
    monkeypatch.setattr("zerodive.runner.time", SimpleNamespace(perf_counter=lambda: now[0], monotonic=lambda: now[0]))
    monkeypatch.setattr(runner, "do_click", lambda a: Result("ok", "clicked"))

    def scene(*a, **k):
        now[0] += 0.5
        return Scene(window, price("Open" if now[0] > 5 else "Closed", size))
    runner.eyes.scene, runner.seen, runner._made = scene, Scene(window, price("Closed")), {("text", "Large")}
    assert runner.run(parse('when "Open" click #2')).status == "ok"


@pytest.mark.parametrize("second, did", [('when "opens" click #1', ["click #2", 'when "opens" click #1']), ("click #1", ["click #2"]),
    ('expect "Timer"\nwhen "opens" click #1', ["click #2", 'expect "Timer"', 'when "opens" click #1']), ('expect "Timer"\nclick #1', ["click #2", 'expect "Timer"'])])
def test_only_the_watching_may_follow_in_one_reply(make, monkeypatch, second, did):
    rows = [control(1, "button", "Go", (0, 0, 50, 40)), control(2, "button", "Select timer", (0, 60, 90, 80))]
    agent = make(f"click #2\n{second}\n", 'done "Did it."\n', 'done "Did it."\n', controls=rows)
    monkeypatch.setattr(agent, "live", live.LiveVision())
    monkeypatch.setattr(agent, "_image", lambda *a, **k: "")
    agent.model.vision = True
    monkeypatch.setattr(agent.runner, "_made", {("text", "Timer")})
    agent.eyes.scene = lambda *a, **k: agent.runner.look()
    done = steps(agent, monkeypatch)
    agent.run("start the timer as soon as the library opens")
    assert done == did


def test_a_when_line_right_behind_a_preparation(make):
    agent = make(controls=[control(1, "button", "Go", (0, 0, 50, 40))])
    scene = agent.runner.look()
    agent.eyes.scene = lambda *a, **k: scene
    assert agent._still_there(parse('when "opens" click #1'), scene)
    agent.eyes.scene = lambda *a, **k: Scene(scene.window, [control(1, "button", "Stop", (0, 0, 50, 40))])
    assert not agent._still_there(parse('when "opens" click #1'), scene)


def test_a_display_that_is_drawn_anew_is_still_that_display(page):
    runner, _, _ = page("")
    window = runner.eyes.scene().window
    shows = lambda name, role="text": Scene(window, [control(1, role, name, (60, 0, 200, 20)), control(2, "text", "Notes", (60, 40, 200, 60))])
    runner.seen = shows("Gate B12")
    assert runner.holds(parse('expect #1 = "Gate B14"'), shows("Gate B14")) and not runner.holds(parse('expect #1 = "Gate B14"'), shows("Gate B12"))
    assert runner._same_control(shows("Gate B14"), runner.seen.by_id(1)) is None         # a click would still look again
    runner.seen = shows("Buy B12", "button")
    assert not runner.holds(parse('expect #1 = "Buy B14"'), shows("Buy B14", "button"))


LONG = "please move my dentist visit of today to the later time that the reception wrote in the message, cancel the old one, and keep every other visit as it is"


@pytest.mark.parametrize("task, name, asked", [(LONG, "Cancel visit", True), (LONG, "Cancel", False), (LONG, "Cancel changes", False), (LONG, "Open visit", False), ("cancel my visit", "Cancel visit", False)])
def test_a_step_for_good_is_looked_over_once(make, monkeypatch, task, name, asked):
    agent = make("click #1\n", *(["click #1\n"] if asked else []), 'done "Did it."\n', 'done "Did it."\n', controls=[control(1, "button", name, (0, 0, 50, 40))])
    did = steps(agent, monkeypatch)
    agent.run(task)
    assert did == ["click #1"] and ("can perhaps not be taken back" in agent.model.asked[1][0]) == asked


def test_it_goes_on_looking_when_nobody_answers(make, monkeypatch):
    agent = make('ask "Which time?"\n', 'ask "Which time is it?"\n', "click #1\n", 'done "Found it."\n', 'done "Found it."\n', ask=lambda q: "(no answer)")
    did = steps(agent, monkeypatch)
    out = agent.run("take the time that is written in the message")
    assert did == ["click #1"] and out.status == "done" and "have not opened yet" in agent.model.asked[1][0]


def test_a_step_for_good_is_looked_over_for_each_entry_and_not_while_it_is_grey(make):
    from dataclasses import replace
    agent = make()
    agent.task, agent._told_for_good, agent._early, agent.out = LONG, set(), None, SimpleNamespace(history=[])
    button = control(1, "button", "Cancel visit", (0, 0, 50, 40))
    monday, friday = (control(n, "checkbox", name, (0, 50 * n, 20, 50 * n + 20)) for n, name in ((2, "Monday"), (3, "Friday")))
    on = lambda c: replace(c, state="on")
    scene = lambda *controls: replace(agent.runner.look(), controls=list(controls))
    click = parse("click #1")
    assert not agent._for_good(click, scene(replace(button, enabled=False), monday, friday))
    assert agent._for_good(click, scene(button, on(monday), friday)) and not agent._for_good(click, scene(button, on(monday), friday))
    assert agent._for_good(click, scene(button, monday, on(friday)))
    agent.out.history.append('click #7 (#7 was button "Actions for Friday")  -> ok | now shows a menu')
    assert agent._for_good(click, scene(button, monday, on(friday)))


def test_a_wait_inside_a_dialog_for_what_comes_behind_it(moment):
    dialog = control(5, "dialog", "Add a note", (0, 0, 400, 300))
    save = control(6, "button", "Save", (10, 200, 60, 220))
    result, clicked = moment('when "Delivered" click #6', *[[dialog, save]] * 5)
    assert result.status == "fail" and "close the dialog" in result.note and not clicked


def test_what_it_typed_itself_is_no_event():
    runner = Runner.__new__(Runner)
    runner._own_words = ["please order more, the tray is empty"]
    page = Scene(None, [Control(1, "edit", "Message", (0, 0, 9, 9), value="Please order more, the tray is empty"), control(2, "text", "Pending")])
    assert not Runner._has_text(runner._without_own(page), "Empty") and Runner._has_text(page, "Empty")
    page.controls.append(control(3, "text", "Empty"))
    assert Runner._has_text(runner._without_own(page), "Empty")


@pytest.mark.parametrize("words, refuses", [("Change not recorded", True), ("Please select a date", True), ("Rejected", False), ("Saved", False)])
def test_a_refusal_is_told_as_one(words, refuses):
    before = Scene(None, [control(1, "button", "Save")])
    assert ("seems to refuse" in Runner._difference(before, Scene(None, [*before.controls, control(2, "text", words)]))) == refuses


def test_before_the_moment_a_form_can_be_filled_in_one_reply_but_not_sent(make, monkeypatch):
    fields = [control(1, "edit", "Name", (0, 0, 50, 20)), control(2, "edit", "Reason", (0, 30, 50, 50)), control(3, "button", "Next", (0, 60, 50, 80))]
    agent = make('type #1 "Ada"\ntype #2 "late"\nclick #3\n', *['done "Did it."\n'] * 3, controls=fields)
    monkeypatch.setattr(agent, "live", live.LiveVision())
    monkeypatch.setattr(agent, "_image", lambda *a, **k: "")
    agent.model.vision = True
    agent.eyes.scene = lambda *a, **k: agent.runner.look()
    done = steps(agent, monkeypatch)
    agent.run("fill in Ada and late, and go on as soon as the library opens")
    assert done == ['type #1 "Ada"', 'type #2 "late"']


@pytest.mark.parametrize("came, did", [(True, ['wait "opens" 20', 'type #1 "Ada"', "click #2"]), (False, ['wait "opens" 20', 'type #1 "Ada"'])])
def test_once_the_words_waited_for_are_there_the_steps_follow_each_other(make, monkeypatch, came, did):
    fields = [control(1, "edit", "Name", (0, 0, 50, 20)), control(2, "button", "Next", (0, 60, 50, 80))]
    agent = make('wait "opens" 20\n', *['type #1 "Ada"\nclick #2\n'], 'done "Did it."\n', 'done "Did it."\n', controls=fields)
    monkeypatch.setattr(agent, "live", live.LiveVision())
    monkeypatch.setattr(agent, "_image", lambda *a, **k: "")
    monkeypatch.setattr(agent, "_not_yet", lambda *a, **k: None)
    monkeypatch.setattr(agent, "_works_on_what", lambda *a, **k: "")
    agent.model.vision = True
    agent.eyes.scene = lambda *a, **k: agent.runner.look()
    done = []

    def run(action, *a, **k):
        done.append(action.raw)
        return Result("ok", '"opens" appeared' if came and action.verb == "wait" else "it worked")
    monkeypatch.setattr(agent.runner, "run", run)
    agent.run("fill in Ada and go on as soon as the library opens")
    assert done == did


def test_its_own_words_stay_in_front_of_it(make, monkeypatch):
    agent = make("# The draft is saved, button 1 closes it\nclick #1\n", 'done "Pressed it."\n', 'done "Pressed it."\n')
    did = steps(agent, monkeypatch)
    monkeypatch.setattr(type(agent), "live", property(lambda self: SimpleNamespace(**{n: lambda *a, **k: "" for n in ("timing", "observe", "sent", "again", "close", "rest")}, observer=None),
                                                      lambda self, value: None), raising=False)
    agent.model.vision = False
    agent.run("press button 1")
    assert did == ["click #1"] and "# The draft is saved, button 1 closes it" in agent.model.asked[1][0]


def test_its_words_do_not_count_as_steps(make):
    agent = make()
    agent.out = SimpleNamespace(history=["click #1  -> ok", "click #2  -> ok"], thoughts=[(0, "first"), (1, "second"), (2, "third")])
    assert agent._done_so_far() == ["# first", "click #1  -> ok", "# second", "click #2  -> ok", "# third"]
    assert len(agent.out.history) == 2


@pytest.mark.parametrize("text, want, there", [
    ("Disconnected", "Connected", False), ("Connected twice", "Connected", True), ("64.50", "4.50", False), ("$64.50", "64.50", True), ("Delivered at 9:41", "deliver", True),
    ("(Connected)", "Connected", True), ("\u5df2\u5b8c\u6210", "\u5b8c\u6210", True), ("12:41", "41", False), ("anything", "", True)])
def test_words_count_from_their_beginning(text, want, there):
    from zerodive.runner import norm, says
    assert says(norm(text), norm(want)) is there


def test_enter_belongs_to_the_text_before_it(make, monkeypatch):
    agent = make()
    agent.runner.look()
    scene = agent.runner.seen
    field = SimpleNamespace(role="edit")
    monkeypatch.setattr(agent.eyes, "scene", raising=False, value=lambda *a, **k: SimpleNamespace(focused=field, window=scene.window, controls=scene.controls))
    agent.out = SimpleNamespace(history=['type #1 "Oslo"  -> ok at +1.00s: edit contains the text'])
    assert agent._still_there(parse("press enter"), scene)
    field.role = "button"
    assert not agent._still_there(parse("press enter"), scene)
    field.role, agent.out.history = "edit", ["click #1  -> ok"]
    assert not agent._still_there(parse("press enter"), scene)
    assert not agent._still_there(parse('type "Oslo"'), scene)
    agent.out.history = ['click #1  -> ok at +1.00s: the cursor is in edit "City"']
    assert agent._still_there(parse('type "Oslo"'), scene) and not agent._still_there(parse('type "Oslo\\n"'), scene)


def test_a_form_that_was_opened_anew_is_filled_in_again(make):
    agent = make()
    agent.during, agent._told_moment, agent.task = "", True, "ask for help when it is empty"
    agent.runner.look()
    typed = 'type #1 "please help"  -> ok'
    agent.out = SimpleNamespace(history=[typed, typed, 'click #2  -> ok at +9.10s: now shows dialog "Request"'], actions=3)
    assert not agent._doubt(parse('type #3 "please help"'), agent.runner.seen)
    agent.out.history += [typed, typed]
    assert "exactly this 2 times" in agent._doubt(parse('type #3 "please help"'), agent.runner.seen)


def test_a_step_with_a_remark_behind_it():
    for line in ('click #4 (#4 was button "Save")', 'click #4 (#4 was button "Save")  -> ok: now shows text "Saved"', 'click #4 -> "Save" stores it', 'click #4 ("Save")'):
        a = parse(line)
        assert (a.verb, a.target.id) == ("click", 4), line
    a = parse('when #49 changes click "Send" (#49 was text "Pending")')
    assert a.verb == "when" and a.then.target.name == "Send" and a.target.id == 49
    assert parse('click "Report (final)"').target.name == "Report (final)"
    assert parse('when "Status" changes -> click #9').then.target.id == 9
    with pytest.raises(BadLine):
        parse("click #4 and then #5 as well")


def test_a_remark_must_name_the_control_it_is_about(make):
    a = make('click #2 (#2 was button "Delete")\n', 'click #2 (#2 was button "Button 2")\n', 'done "ok"\n')
    ran = []
    a.runner.run = lambda action: (ran.append(action.target.id), Result("ok", "fine"))[1]
    a.run("press the second button")
    assert ran == [2] and '#2 is "Button 2" now, not "Delete"' in a.model.asked[1][0]


def test_what_was_just_compared_is_not_asked_again(make):
    a = make()
    a.task = "Reserve table 12 at Cafe Verano for March 14 on my account"
    a.out = SimpleNamespace(history=["click #1  -> ok"], thoughts=[(1, "The review shows table 12 at Cafe Verano for March 14, as asked.")])
    assert a._looked_over()
    a.out.thoughts = [(1, "Now I place the order.")]
    assert not a._looked_over()
    a.out.thoughts = [(0, "The review shows table 12 at Cafe Verano for March 14, as asked.")]       # before an earlier step
    assert not a._looked_over()


def test_what_was_compared_with_a_page_that_it_read_is_not_asked_again_either(make):
    a = make()
    a.task, a._pages = "order the chairs that the hall keeper wants", [("Mail", "Mrs. Lund: eleven Birch chairs for the Garden room, please")]
    shown = Scene(None, [control(1, "combobox", "Birch chairs", (0, 0, 9, 9)), control(2, "text", "For the Garden room of Mrs. Lund", (0, 20, 9, 29)), control(3, "button", "Place order", (0, 40, 9, 49))])
    a.out = SimpleNamespace(history=["click #1  -> ok"], thoughts=[(1, "Form shows Birch chairs for the Garden room, as Lund's message says; ordering.")])
    assert a._looked_over(shown)
    assert not a._looked_over(Scene(None, shown.controls[2:]))                  # named, but not on the screen
    a._pages = []
    assert not a._looked_over(shown)                                            # on the screen, but nothing says that it was asked for
    a.out.thoughts = [(1, "Everything is filled in, so I place the order.")]
    assert not a._looked_over(shown)


def test_a_named_control_that_only_moved_is_still_the_same(make):
    a = make()
    window = SimpleNamespace(hwnd=1)
    scene = lambda *names: SimpleNamespace(window=window, by_id=lambda n: made[n - 1] if n <= len(made) else None, controls=(made := [control(i, "button", n) for i, n in enumerate(names, 1)]))
    then = scene("Delete message 17", "Send", "Reply")
    a._meant = lambda action, s: s.by_id(action.target.id)
    a.eyes.scene = lambda: scene("Delete message 16", "Delete message 17", "Send", "Reply")
    assert a._same_one(parse("click #1"), then) and a._same_one(parse("click #3"), then)
    assert not a._same_one(parse("click #2"), then)          # what it would send could be another thing now
    a.eyes.scene = lambda: scene("Reply", "Reply", "Send")
    assert not a._same_one(parse("click #1"), then) and not a._same_one(parse("click #3"), then)
