"""When a task gets nowhere: no endless repeats, honest words about windows that cannot be reached, and prompts that fit into a small model."""
from types import SimpleNamespace

import pytest

from test_follow import app  # noqa: F401 - app is a fixture
from test_goal import control, make  # noqa: F401 - make is a fixture
from test_ground import small
from zerodive import agent as agent_module, brief
from zerodive.agent import NEW_WORDS, TOO_EARLY, Circles, Ground, describe
from zerodive.eyes import Pane, Scene
from zerodive.instructions import Instructions
from zerodive.models import ModelError
from zerodive.result import Locked, Result
from zerodive.script import parse
from zerodive.voice import quit_wish
from zerodive.system import SYSTEM


def did(a, *results):
    """What it did, with these results in turn. The last one stays."""
    lines, left = [], list(results) or [Result("ok", "fine")]

    def run(action):
        lines.append(action.raw)
        return left.pop(0) if len(left) > 1 else left[0]
    a.runner.run = run
    return lines


# --- closing ZeroDive itself ------------------------------------------------------------------
@pytest.mark.parametrize("said", ["Please close ZeroDive.", "Close Zero Dive", "close the zero dive", "Shut yourself down", "close yourself", "Quit zero drive please",
                                  "Turn yourself off", "okay zerodive close yourself now", "Goodbye ZeroDive"])
def test_it_is_told_to_close(said):
    assert quit_wish(said)


@pytest.mark.parametrize("said", ["Uh close Brave", "close", "Don't close ZeroDive", "do not close zero dive", "close ZeroDive and open Brave", "Close the ZeroDive tab", "turn off your voice",
                                  "shut down the computer", "did you close ZeroDive?", ""])
def test_that_does_not_close_it(said):
    assert not quit_wish(said)


@pytest.mark.parametrize("waiting", ["", "confirm", "ask"])
def test_close_zerodive_works_at_any_time(app, waiting):  # noqa: F811
    closed = []
    app.quit, app.waiting, app.interrupted = lambda: closed.append(1), waiting, ""
    app.submit("Close ZeroDive.", spoken=True)
    assert closed == [1] and app.jobs.empty()


def test_a_task_that_ends_with_closing_itself(make):  # noqa: F811
    a, closed = make(), []
    a.runner.on_quit = lambda: closed.append(1)
    a.runner.task = "open notepad and then close yourself"
    assert a.runner.do_close(parse('close "ZeroDive"')).proves and closed == [1]


def test_only_the_user_can_ask_for_that(make, monkeypatch):  # noqa: F811
    a, closed = make(), []
    monkeypatch.setattr(agent_module.desktop, "foreground", lambda: 0)
    a.runner.on_quit = lambda: closed.append(1)
    a.runner.task = "close everything I don't need"
    a.runner.window = lambda name: None
    a.runner.do_close(parse('close "ZeroDive"'))
    assert not closed


def test_the_quick_way_waits_for_the_whole_sentence(make):  # noqa: F811
    a, closed = make(), []
    a.runner.on_quit = lambda: closed.append(1)
    out = a.run("can you please close the zerodive window")
    assert out.status == "done" and out.answer == "Closing ZeroDive." and closed == [1]
    a._early = SimpleNamespace(over=lambda: False, words="close zerodive")
    with pytest.raises(agent_module.Stopped, match=TOO_EARLY):
        a._quick("close zerodive")
    assert closed == [1]


# --- repeats ----------------------------------------------------------------------------------
def test_the_same_line_over_and_over_is_held_back(make):  # noqa: F811
    a = make('close tab\n' * 25, 'done "All closed."\n')
    lines = did(a)
    assert a.run("clean up my tabs").answer == "All closed."
    assert lines == ["close tab"] * 5 and "the rest was held back" in a.model.asked[1][0]


def test_the_user_wants_it_that_often(make):  # noqa: F811
    a = make('press down\n' * 12 + 'done "Done."\n', 'done "Done."\n')
    lines = did(a)
    a.run("press the down key 12 times")
    assert len(lines) == 12


def test_a_menu_that_is_opened_again_and_again(make):  # noqa: F811
    a = make(*["rightclick #3\nlook\n"] * 5, 'done "I can\'t find that entry."\n')
    lines = did(a)
    out = a.run("sort the desktop out")
    assert lines == ["rightclick #3"] * 2 and out.calls <= 6
    assert "from this same screen before" in a.model.asked[3][0]


def test_two_steps_in_turn_that_bring_nothing(make):  # noqa: F811
    a = make(*['close "ChatGPT"\n', 'focus "ChatGPT"\n'] * 10)
    lines = did(a, Result("fail", "no such window. Open windows: Brave"))
    out = a.run("tidy that up for me")
    assert len(lines) <= 4 and out.status == "failed" and out.answer == '"ChatGPT" is not open.'


def test_the_same_button_on_another_page_is_no_circle():
    pages = [Scene(None, [control(1, "text", name)]) for name in ("list", "first mail", "second mail", "third mail", "fourth mail")]
    c, back = Circles(), parse('click "Back"')
    for page in pages[1:]:
        assert not c.again(page, back)
        c.did(page, back, Result("ok", "the list is there"))
        c.saw(pages[0])
    for _ in range(3):
        assert not c.again(pages[1], back)
        c.did(pages[1], back, Result("ok", "the list is there"))
        c.saw(pages[0])
    assert c.again(pages[1], back) and not c.again(pages[2], back)


def test_the_first_digit_is_right_again_after_the_display_was_cleared():
    """The real case: 1, 2, clear, 1, clear, and then the 1 was held back."""
    empty, one = (Scene(None, [control(1, "button", "One"), control(2, "text", f"Display is {n}")]) for n in "01")
    c, digit, clear = Circles(), parse("click #1"), parse("click #3")
    for _ in range(2):
        c.did(empty, digit, Result("ok", "now shows 1"))
        c.saw(one)
        c.did(one, clear, Result("ok", "now shows 0"))
        c.saw(empty)
    assert not c.again(empty, digit)


@pytest.mark.parametrize("line, result", [("press volumeup", Result("weak", "key sent, nothing visible changed")), ("scroll down 5", Result("ok", "scrolled")),
                                          ("click #1", Result("weak", "the picture changed, but no control reported a change")), ("undo", Result("ok", "undone")),
                                          ("click #1", Result("fail", "the user took the mouse", taken=True))])
def test_what_may_bring_something_that_is_not_on_the_list(line, result):
    page, c = Scene(None, [control(1, "button", "x")]), Circles()
    for _ in range(5):
        c.did(page, parse(line), result)
        c.saw(page)
    assert not c.again(page, parse(line))


# --- windows that run as administrator --------------------------------------------------------
@pytest.fixture
def shielded(make, monkeypatch):  # noqa: F811
    monkeypatch.setattr(agent_module.desktop, "blocks_input", lambda hwnd: hwnd == 1)

    def build(*replies):
        a = make(*replies)
        a.lines = did(a, Result("fail", str(Locked("Task Manager", "Windows")), locked="Task Manager"))
        a.runner.watch.check = lambda *x, **k: "The picture of the window changed"      # its graphs never stand still
        return a
    return build


def test_a_click_that_windows_blocks_is_not_tried_again(shielded):
    a = shielded('click #3 "Button 3"\n', 'click #3 "Button 3"\n')
    out = a.run("end that frozen program")
    assert a.lines == ['click #3 "Button 3"'] and out.status == "failed"
    assert out.answer == f'Task Manager runs as administrator, and {SYSTEM} blocks my clicks and keys there. Please click "Button 3" yourself.'


def test_the_model_is_told_before_it_tries(shielded):
    a = shielded('done "Please click End task yourself."\n')
    assert a.run("end that frozen program").status == "done" and "runs as administrator" in a.model.asked[0][0]


def test_the_rest_of_a_longer_request_goes_on(shielded):
    a = shielded('click #3\n', 'done "You have to end the task yourself; the rest is done."\n')
    out = a.run("end the frozen program and then tell me the time")
    assert out.status == "done" and "Leave it out, do the other things" in a.model.asked[1][0]


def test_closing_it_by_name_needs_no_model(shielded):
    a = shielded()
    a.runner.window = lambda name: SimpleNamespace(hwnd=1, exe="Taskmgr.exe")
    out = a.run("close Task Manager")
    assert not out.calls and out.answer.endswith("Please close it yourself.")


# --- what the user hears ----------------------------------------------------------------------
@pytest.mark.parametrize("note, words", [
    ('no installed app is called "Blendr". Close names: Blender', 'No app called "Blendr" is installed.'),
    ('nothing named "Export" on screen. Similar: "Export as"', 'I can\'t find "Export" on the screen.'),
    ('nothing named button "Export" on screen', 'I can\'t find "Export" on the screen.'),
    ('"Save" is greyed out', '"Save" is greyed out, so it can\'t be used right now.'),
    ("This was not overheard: it is for you. Check the steps already taken and finish only the current request.", ""),
    ("not understood: clik #3 (unknown)", ""),
])
def test_the_last_problem_in_the_users_words(make, note, words):  # noqa: F811
    a = make()
    a.out = SimpleNamespace(history=[])
    assert a._trouble(note) == words


def test_notes_for_the_model_never_reach_the_user(make):  # noqa: F811
    a = make(*[f"nonsense {n}\n" for n in range(12)])
    out = a.run("make it nice")
    assert out.status == "failed" and out.answer == 'I could not work out how to do this: "make it nice". Can you say it another way?'


# --- small models -----------------------------------------------------------------------------
def crowded():
    return [control(n, "button", f"Button number {n}", (10, n, 90, n + 1)) for n in range(1, 200)]


def test_a_prompt_that_does_not_fit_is_halved(make):  # noqa: F811
    a = small(make('done "ok"\n', controls=crowded()))
    ask, sizes = a.model.stream, []

    def stream(system, text, image="", max_tokens=1200, **more):
        sizes.append(text.count("Button number"))
        if len(sizes) < 3:
            raise ModelError("Ollama answered 400: the prompt is longer than the context length currently available to the model", 400)
        yield from ask(system, text, image, **more)
    a.model.stream = stream
    assert a.run("tidy up").status == "done"
    assert sizes[0] >= 80 and sizes[1] <= sizes[0] // 2 + 8 and sizes[2] <= sizes[1] // 2 + 8


def test_when_nothing_fits_the_user_learns_what_to_change(make):  # noqa: F811
    a = small(make(controls=crowded()))

    def stream(*x, **more):
        raise ModelError("Ollama answered 400: the prompt is longer than the context length currently available to the model", 400)
        yield
    a.model.stream = stream
    out = a.run("tidy up")
    assert out.status == "failed" and "context length to 8192 or more in Ollama" in out.answer and "400" not in out.answer
    a.use(a.model)
    assert a._tight == 0


def test_a_small_model_is_not_given_every_page_it_ever_saw(make, monkeypatch):  # noqa: F811
    monkeypatch.setattr(agent_module.Agent, "_compact", lambda self, out: pytest.fail("it cannot sum up while it works"))
    a = small(make('done "ok"\n'))
    for n in range(30):
        a._keep_page(f"Page {n}", "\n".join(f"page {n} line {i} with some words in it" for i in range(100)))
    a.run("tidy up")
    assert sum(agent_module.tokens(text) for _, text in a._pages) <= brief.PAGES
    assert agent_module.tokens(a.model.asked[0][0]) < 2 * brief.PAGES and "line 99" in a.model.asked[0][0]


def test_the_entries_of_an_open_menu_are_pointed_out(make):  # noqa: F811
    entries = [control(1, "button", "File"), control(2, "menuitem", "Open"), control(3, "menuitem", "Delete")]
    a = small(make("rightclick #1\n", 'click #3\n', 'done "Deleted."\n', controls=entries))
    did(a)
    a.run("get rid of that file")
    assert "Your right click opened a menu" in a.model.asked[1][0] and '#3 "Delete"' in a.model.asked[1][0]
    assert "Your right click opened a menu" not in a.model.asked[2][0]


@pytest.mark.parametrize("task, hint", [("delete the file notes.txt", "press delete"), ("rename it to holiday", "f2"), ("copy that text", "+c copies"), ("close yourself", 'close "ZeroDive"')])
def test_what_small_models_are_told_when_it_matters(task, hint):
    assert hint in brief.more(task, False) and hint not in brief.more("open the settings", False)


def test_the_list_keeps_its_length_for_large_models():
    scene = Scene(SimpleNamespace(title="x", exe="x.exe", hwnd=1, rect=(0, 0, 9, 9)), crowded())
    assert describe(scene).count("Button number") == 199 and describe(scene, 20).count("Button number") == 20


# --- limits -----------------------------------------------------------------------------------
@pytest.mark.parametrize("before, words, left", [
    ("Wait, wait. Don't click anything.", "This one, right? Please complete it.", set()),
    ("Solve it ... Wait, don't click it yet", "okay go ahead", set()),
    ("Don't start it.", "Now play it", set()),
    ("Wait, wait. Don't click anything.", "The other one", {"click"}),
    ("Wait, wait. Don't click anything.", "What does this button do?", {"click"}),
    ("Open the settings but don't click anything", "do it", {"click"}),
    ("Wait. Don't click anything.", "please don't click it", {"click"}),
    ("Don't click anything", 'Type "go ahead"', {"click"}),
    ("Don't send it", "go ahead", {"send"}),
])
def test_a_pause_ends_when_the_user_says_go(before, words, left):
    assert set(Instructions.read(words, before).limits) == left


def test_new_words_are_still_new_words(app):  # noqa: F811
    app.submit("Close Brave.", spoken=True)
    assert app.agent.hands.reason == NEW_WORDS and not app.jobs.empty()


# --- other steps, but only places that are known already -------------------------------------
def rooms(*names):
    return [Scene(None, [control(n, "button", x) for n, x in enumerate((*names, room, f"{room} one", f"{room} two"), 1)]) for room in ("Kitchen", "Garage")]


def test_it_hears_which_entries_it_has_not_tried():
    kitchen, garage = rooms("Attic", "Delete attic")
    g = Ground()
    g.saw(kitchen)
    said = []
    for n in range(8):
        g.did(["Garage" if n % 2 == 0 else "Kitchen"])
        said.append(g.saw(garage if n % 2 == 0 else kitchen))
    told = [x for x in said if x]
    assert len(told) == 1 and "Attic" in told[0] and "Delete attic" not in told[0]
    assert "Garage;" not in told[0] and "Garage one" in told[0]


def test_entries_that_were_never_opened_come_first():
    g = Ground()
    g.saw(Scene(None, [control(n, "button", x) for n, x in enumerate(("Reports", "Settings", "INV-2041", "INV-2042", "INV-2043", "Year 2026"), 1)]))
    g.did(["INV-2042"])
    said = g.untried()
    assert "never opened them: INV-2041; INV-2043." in said and said.index("INV-2043") < said.index("Reports") and said.count("INV-2041") == 1


def test_an_entry_named_by_a_plain_number_is_no_count():
    page = lambda *names: Scene(None, [control(i, "link", n, (0, 40 * i, 90, 40 * i + 30)) for i, n in enumerate(names)])
    g = Ground()
    g.saw(page("4031877", "4031878", "4031879", "Unread 12"))
    g.did(["4031877", "Unread 12"])
    assert g.records() == ["4031878", "4031879"]
    g.saw(page("Unread 13"))
    assert "Unread" not in g.untried()


def test_entries_whose_row_fits_the_request_come_first():
    rows = [("INV-2041", "Ann", "Oslo"), ("INV-2042", "Bo", "Rome"), ("INV-2043", "Cleo", "Bergen")]
    g = Ground()
    g.saw(Scene(None, [control(10 * n + k, "button" if k == 0 else "text", x, (100 * k, 40 * n, 100 * k + 90, 40 * n + 30)) for n, row in enumerate(rows) for k, x in enumerate(row)]),
          "Find the remark on the invoice of Cleo in Bergen")
    assert g.records() == ["INV-2043", "INV-2041", "INV-2042"]


def test_done_is_held_while_the_last_refusal_stands(make):  # noqa: F811
    buttons = [control(1, "button", "Invite"), control(2, "button", "Ann"), control(3, "button", "Bo")]
    refused = Result("ok", 'now shows text "x". The program seems to refuse it: "Ann was already invited". Then the step is not done yet')
    a = make("click #1\nlook\n", 'done "Ann is invited."\n', "click #1\nlook\n", 'done "Bo is invited."\n', 'done "Bo is invited."\n', controls=buttons)
    results = [refused, Result("ok", 'now shows text "Invited"')]
    a.runner.run = lambda action: results.pop(0) if action.verb == "click" else Result("ok", "fine")
    out = a.run("invite the host of today")
    assert out.answer == "Bo is invited." and 'refused your last try ("Invite"): "Ann was already invited"' in a.model.asked[2][0]
    assert not results and not any("refused your last try" in asked[0] for asked in a.model.asked[3:])


def test_coming_back_a_third_time_tells_what_was_never_opened():
    page = lambda *names: Scene(None, [control(n, "button", x) for n, x in enumerate(names, 1)])
    bills, people, g = page("Bills", "People", "INV-2041", "INV-2042"), page("Bills", "People", "Ann", "Bo", "Cleo"), Ground()
    g.saw(bills)
    said = []
    for n in range(4):
        g.did(["People" if n % 2 == 0 else "Bills"])
        said.append(g.saw(people if n % 2 == 0 else bills))
    assert not any(said[:3]) and "never opened them: INV-2041; INV-2042." in said[3]


def test_it_hears_what_a_dialog_has_further_down(make):  # noqa: F811
    dialog = [control(1, "dialog", "Invoice", (100, 100, 900, 700)), control(2, "header", "INV-2041", (110, 110, 300, 140)), control(3, "button", "Close", (800, 110, 890, 140))]
    read = []
    a = make("look\n", 'done "ok"\n', 'done "ok"\n', controls=dialog)
    a.eyes.whole = lambda *x: read.append(1) or [*dialog, control(4, "button", "Remarks 1", (120, 900, 300, 930)), control(5, "button", "Elsewhere", (950, 900, 990, 930))]
    scene = a.runner.look()
    assert not a._below(scene)
    scene.panes = [Pane((100, 150, 900, 700), 0.0, None, "v")]
    a.run("find the remark on invoice 2041")
    assert all("Out of sight there: Remarks 1. " in asked[0] for asked in a.model.asked) and len(a.model.asked) > 1 and len(read) == 1
    scene.panes = [Pane((100, 150, 900, 700), 100.0, None, "v")]
    assert not a._below(scene)


def test_what_does_nothing_is_remembered():
    g, page = Ground(), Scene(None, [control(n, "text", x) for n, x in enumerate(("Home", "Help", "Reports"), 1)])
    g.click("Home", Result("weak", "clicked, but only a clock went on. Nothing shows that the click itself did anything"))
    assert not g.useless(page)
    g.click("Help", Result("weak", "clicked; nothing visible changed, but it may have the cursor now"))
    assert "Home; Help." in g.useless(page) and not g.useless(Scene(None, page.controls[:1]))
    g.click("Home", Result("ok", "now shows header \"Home\""))
    assert not g.useless(page)


def test_a_clock_does_not_hide_that_a_click_does_nothing():
    c, step = Circles(), parse('click "Help"')
    for n in range(2):
        c.did(Scene(None, [control(1, "text", "Help"), control(2, "text", f"10:0{n}:12")]), step, Result("weak", "clicked, but only a clock went on"))
        c.saw(Scene(None, [control(1, "text", "Help"), control(2, "text", f"10:0{n}:14")]))
    assert c.again(Scene(None, [control(1, "text", "Help"), control(2, "text", "10:05:00")]), step)


def test_pages_with_something_new_are_no_circle():
    g = Ground()
    for n in range(20):
        assert not g.saw(Scene(None, [control(1, "button", "Next"), *(control(k, "text", f"{chr(97 + n)} line {chr(97 + k)}") for k in range(2, 6))]))
        g.did(["Next"])


def test_watching_the_same_screen_is_no_circle():
    kitchen, _ = rooms("Attic")
    g = Ground()
    assert not any(g.saw(kitchen) for _ in range(20))


def test_an_age_that_goes_on_is_nothing_new():
    g = Ground()
    said = [g.did(["Garage"]) or g.saw(Scene(None, [control(k, "text", f"order {k} — {n + k} min ago") for k in range(1, 9)] + [control(9, "button", "Attic")])) for n in range(8)]
    assert sum(bool(x) for x in said) == 1 and "Attic" in "".join(said)


@pytest.mark.parametrize("task, often", [("keep clicking the cookie", True), ("click it and keep going", True), ("keep on pressing next", True), ("press it until it is green", True),
                                         ("move the meeting to noon and keep the others as they are", False), ("Keep any bookings for other dates", False)])
def test_keeping_something_is_not_repeating(task, often):
    assert bool(agent_module._OFTEN.search(task)) == often


@pytest.mark.parametrize("first, second", [("Page 1 of 2", "Page 2 of 2"), ("1\u201350 of 80", "51\u201380 of 80")])
def test_a_list_with_more_pages_is_pointed_out_until_they_were_seen(first, second):
    g = Ground()
    g.saw(Scene(None, [control(1, "header", "Inbox"), control(2, "button", "Older"), control(3, "text", first)]))
    assert "goes on" in g.untried() and first in g.untried()
    g.saw(Scene(None, [control(1, "header", "Inbox"), control(2, "button", "Older"), control(3, "text", second)]))
    assert "goes on" not in g.untried()
