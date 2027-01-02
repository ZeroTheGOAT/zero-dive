"""One button pressed until the screen says what was asked for, without asking the model in between."""
from types import SimpleNamespace

import pytest

from test_goal import make  # noqa: F401
from test_live import visual  # noqa: F401
from zerodive import repeat
from zerodive.eyes import Control, Scene
from zerodive.result import Miss, Result
from zerodive.runner import Runner, norm
from zerodive.script import BadLine, Target, parse
from zerodive.verification import matches_state

WINDOW = SimpleNamespace(hwnd=1, title="Album", exe="album.exe", rect=(0, 0, 800, 600), cls="x", pid=5)


def control(number, role, name, rect=(300, 60, 400, 90), **more):
    return Control(number, role, name, rect, **more)


class Pages:
    """A window with an arrow. `shows` makes the controls of a page from its number."""

    def __init__(self, shows, at=1, step=1, last=10 ** 6, name="Next", state="", lag=0):
        self.shows, self.at, self.step, self.last, self.name, self.state, self.lag = shows, at, step, last, name, state, lag
        self.presses, self.hwnd, self.told, self.reads = 0, 1, at, 0

    def scene(self, *a, **k):
        self.reads += 1
        if self.reads > self.lag:
            self.told = self.at
        window = SimpleNamespace(**{**vars(WINDOW), "hwnd": self.hwnd})
        return Scene(window, [control(1, "button", self.name, (700, 10, 740, 40), state=self.state, enabled=self.told < self.last), *self.shows(self.told)])

    def press(self, action):
        assert action.until is None
        self.presses, self.reads = self.presses + 1, 0
        self.at += self.step
        return Result("ok", "now shows something else")


def page(n):
    return [control(2, "text", f"Page {n}", (10, 10, 90, 30)), control(3, "listitem", f"Photo {n}a")]


def count(n):
    return [control(2, "text", str(n), (300, 10, 330, 30)), control(3, "text", "Guests", (200, 10, 290, 30))]


@pytest.fixture
def runner(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(repeat, "time", SimpleNamespace(perf_counter=lambda: now[0]))

    def build(pages, came_up=lambda: ""):
        r = Runner.__new__(Runner)
        r.eyes = SimpleNamespace(scene=pages.scene)
        r.hands = SimpleNamespace(sleep=lambda s: now.__setitem__(0, now[0] + s))
        r.watch = SimpleNamespace(check=lambda *a: came_up(), acts=lambda a: None)
        r.hurry, r.deadline, r.seen, r._last_click = False, None, pages.scene(), None
        r._place = lambda target: (0, 0, (s := pages.scene()).controls[0], s)
        r._click = pages.press
        return r
    return build


@pytest.mark.parametrize("line, target, check, most", [
    ('click #8 until "Page 12"', Target(id=8), ("text", None, "Page 12"), 0),
    ('click "Next" until "Page 50" 60', Target(name="Next"), ("text", None, "Page 50"), 60),
    ('click "Next" until "Page 50" at most 500 times', Target(name="Next"), ("text", None, "Page 50"), 60),
    ('click #8 until #7 = "5"', Target(id=8), ("value", Target(id=7), "5"), 0),
    ('click #8 until #7 = 5', Target(id=8), ("value", Target(id=7), "5"), 0),
    ('click button "+" until "3" by "Guests"', Target(name="+", role="button"), ("beside", Target(name="Guests"), "3"), 0)])
def test_how_it_is_written(line, target, check, most):
    a = parse(line)
    assert (a.verb, a.target, a.amount, a.raw) == ("click", target, most, line)
    assert (a.until.words[0], a.until.target, a.until.text) == check


@pytest.mark.parametrize("line", ['click 10,20 until "x"', 'click #3 #4 until "x"', 'click #3 until gone "x"', 'click #3 until window "x"', "click #3 until done", 'click seen "the arrow" until "x"', 'click #3 until ""'])
def test_what_cannot_be_checked_is_not_taken(line):
    with pytest.raises(BadLine):
        parse(line)


def test_a_name_with_the_word_until_is_still_a_name():
    a = parse('click "Valid until May"')
    assert a.until is None and a.target.name == "Valid until May"


@pytest.mark.parametrize("lag", [0, 3])
def test_it_stops_exactly_there(runner, lag):
    """Also when the list of controls is late: a press too many would leave the page again."""
    pages = Pages(page, lag=lag)
    result = repeat.press(runner(pages), parse('click #1 until "Page 12"'))
    assert result.status == "ok" and pages.presses == 11 and "pressed 11 times" in result.note


def test_only_the_whole_words_count(runner):
    pages = Pages(page, at=10, step=-1)
    assert repeat.press(runner(pages), parse('click #1 until "Page 1"')).status == "ok" and pages.at == 1
    assert not repeat.whole(Scene(WINDOW, [control(1, "text", "5.50 or 15")]), "5")


def test_a_value_is_counted_up(runner):
    for line in ('click #1 until #2 = "5"', 'click #1 until "5" by "Guests"'):
        pages = Pages(count)
        assert repeat.press(runner(pages), parse(line)).status == "ok" and pages.at == 5, line


def test_nothing_is_pressed_when_it_is_so_already(runner):
    for shows, line, status in ((count, 'click #1 until #2 = "1"', "ok"), (page, 'click #1 until "Page 1"', "fail")):
        pages = Pages(shows)
        result = repeat.press(runner(pages), parse(line))
        assert result.status == status and not pages.presses and "nothing was pressed" in result.note


def test_what_tells_when_to_stop_has_to_be_there(runner):
    pages = Pages(page)
    with pytest.raises(Miss, match="Nothing was pressed"):
        repeat.press(runner(pages), parse('click #1 until #99 = "5"'))
    assert not pages.presses


def grows(n):
    return page(n) + ([control(9, "edit", "Card number")] if n > 2 else [])


@pytest.mark.parametrize("pages, line, presses, why", [
    (Pages(page), 'click #1 until "Chapter 2"', 24, "24 times"),
    (Pages(page), 'click #1 until "Chapter 2" 5', 5, "5 times"),
    (Pages(page, last=4), 'click #1 until "Page 9"', 3, "this is the end"),
    (Pages(lambda n: page(n % 3)), 'click #1 until "Page 9"', 3, "goes round"),
    (Pages(lambda n: page(min(n, 3))), 'click #1 until "Page 9"', 3, "changed nothing"),
    (Pages(grows), 'click #1 until "Page 9"', 2, 'edit "Card number"'),
    (Pages(count, step=3), 'click #1 until #2 = "5"', 2, "went past"),
    (Pages(count, at=9), 'click #1 until #2 = "5"', 1, "other way")])
def test_anything_else_ends_it_and_the_model_looks(runner, pages, line, presses, why):
    result = repeat.press(runner(pages), parse(line))
    assert (result.status, result.look, pages.presses) == ("fail", True, presses) and why in result.note


def test_a_window_that_comes_up_ends_it(runner):
    pages = Pages(page)
    result = repeat.press(runner(pages, lambda: "A window came up" if pages.presses == 2 else ""), parse('click #1 until "Page 9"'))
    assert result.status == "fail" and pages.presses == 2 and "A window came up" in result.note
    pages = Pages(page)
    r = runner(pages)
    r._click = lambda a: (setattr(pages, "hwnd", 2), pages.press(a))[1]
    assert "another window" in repeat.press(r, parse('click #1 until "Page 2"')).note and pages.presses == 1


@pytest.mark.parametrize("name, state", [("Send", ""), ("Buy now", ""), ("Delete", ""), ("Add to cart", ""), ("Bold", "off")])
def test_what_cannot_be_taken_back_is_pressed_once_at_most(runner, name, state):
    pages = Pages(page, name=name, state=state)
    with pytest.raises(Miss):
        repeat.press(runner(pages), parse('click #1 until "Page 9"'))
    assert not pages.presses


def test_rows_with_a_box_to_tick_are_only_another_page(runner):
    pages = Pages(lambda n: page(n) + [control(9, "checkbox", f"Choose photo {n}")])
    assert repeat.press(runner(pages), parse('click #1 until "Page 4"')).status == "ok"


@pytest.mark.parametrize("line, text", [
    (r'show "12 files"\n# The folder has 12 files."', "12 files"),
    (r'done "It has 12 files."\n # counted them', "It has 12 files."),
    (r'show "Steps:\n# first\n# second"', "Steps:\n# first\n# second"),            # its own text may have such lines
    (r'show "He said "no"\nand left"', 'He said "no"\nand left')])
def test_its_own_words_are_not_shown_to_the_user(line, text):
    assert parse(line).text == text


def test_the_invisible_marks_in_dates_do_not_count():
    """Windows writes dates with marks for the writing direction between the words."""
    shown = "\u200eApril\u200e \u200e2031"
    assert norm(shown) == "april 2031" and matches_state("April 2031", shown, "", "")
    assert Runner._has_text(Scene(WINDOW, [control(1, "text", shown)]), "April 2031")
    assert repeat.whole(Scene(WINDOW, [control(1, "text", shown)]), "April 2031")


def test_the_click_step_hands_it_over(make, monkeypatch):  # noqa: F811
    r, got = make().runner, []
    monkeypatch.setattr(repeat, "press", lambda runner, a: got.append(a) or Result("ok", "there"))
    monkeypatch.setattr(r, "_in_training", lambda: False)
    assert r.do_click(parse('click #1 until "Page 9"')).status == "ok" and got[0].until


@pytest.mark.parametrize("second, done", [
    ('click "Photo 9a"', ['click #1 until "Page 9"', 'click "Photo 9a"']),        # by its name, on the page that has come
    ("click #2", ['click #1 until "Page 9"'])])                                     # a number is from the page before
def test_what_is_there_then_can_follow_in_the_same_reply(visual, second, done):  # noqa: F811
    agent, did = visual(f'click #1 until "Page 9"\n{second}\n', 'done "ok"\n'), []
    scene = agent.runner.look()
    agent.eyes.scene = lambda *a, **k: scene
    later = Scene(scene.window, [*scene.controls, control(60, "listitem", "Photo 9a", (300, 300, 400, 330))])

    def execute(action):
        did.append(action.raw)
        agent.eyes.scene = lambda *a, **k: later
        return Result("ok", "done")
    agent.runner.run = execute
    agent.run("open the photo on page nine")
    assert did == done
