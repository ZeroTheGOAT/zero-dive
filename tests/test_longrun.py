"""Long tasks: they go on while they get somewhere, remember their first steps, notice circles, and do not end over an open question."""
import pytest

from test_goal import control, make  # noqa: F401 - make is a fixture
from zerodive.agent import Circles
from zerodive.eyes import Scene
from zerodive.longrun import digest, open_question
from zerodive.result import Result
from zerodive.script import parse


def page(n):
    return [control(1, "header", f"Folder {n}"), control(2, "text", f"Owner {n * 7919 % 9973} has {n * 31} files")] + [
        control(i, "button", f"Open {n}-{i}") for i in range(3, 13)]


def pretend(a, show, result=Result("ok", "the page changed")):
    """show(n): the controls after n steps."""
    window, did = a.runner.look().window, []

    def look():
        a.runner.seen = Scene(window, show(len(did)))
        return a.runner.seen

    def run(action):
        did.append(action.raw)
        return result
    a.runner.look, a.runner.run = look, run
    return did


def opens(pages):
    return [f'click "Open {n}-4"\nlook\n' for n in pages]


# --- how long it goes on ----------------------------------------------------------------------
def test_a_task_that_gets_somewhere_is_not_cut_off(make):  # noqa: F811
    a = make(*opens(range(70)), 'done "All are open."\n')
    did = pretend(a, page)
    out = a.run("open the first entry in each of the folders")
    assert out.status == "done" and len(did) == 70


def test_it_ends_soon_after_nothing_new_comes(make):  # noqa: F811
    a = make(*opens(range(200)))
    did = pretend(a, lambda n: page(min(n, 45)))
    out = a.run("open the first entry in each of the folders")
    assert out.status == "failed" and "without finishing" in out.answer and 45 < len(did) <= 45 + a.IDLE + 1


def test_without_anything_new_the_limit_is_as_before(make):  # noqa: F811
    a = make(*opens(range(200)))
    did = pretend(a, lambda n: page(0))
    a.run("open the first entry in each of the folders")
    assert len(did) == a.MAX_TURNS


def test_there_is_an_end_even_then(make):  # noqa: F811
    a = make(*opens(range(200)))
    a.MAX_TURNS_GOAL = 60
    did = pretend(a, page)
    a.run("open the first entry in each of the folders")
    assert len(did) == 60


# --- what it still knows ----------------------------------------------------------------------
def test_the_first_steps_stay_in_short(make):  # noqa: F811
    a = make('goal "go through all folders"\ntype "Lisbon 4471"\nlook\n', *opens(range(1, 100)), 'done "x"\n', 'done "x"\n')
    pretend(a, page)
    a.run("go through all folders")
    last = a.model.asked[99][0]
    assert "Lisbon 4471" in last and "Open 3-4" in last and "in short" in last
    assert last.count("the page changed") < 62          # only the latest ones in full


def line(raw, status="ok", note="fine"):
    return f"{raw}  -> {status} at +12.34s: {note}"


def test_what_matters_later_is_kept():
    short = digest([line("look"), line("scroll down 5"), "# the total is 482.10", line('click "Next"'), line('click "Next"'), line('type "Ann"'),
                    line('click "Export"', "fail", "nothing named Export on screen"), 'asked "Which one?", the user answered "the blue one"'])
    assert short == ('# the total is 482.10\nclick "Next" (2 times); type "Ann"; click "Export" (failed: nothing named Export on screen); '
                     'asked "Which one?", the user answered "the blue one"')


def test_too_much_loses_the_least_useful_first():
    lines = ["# the code is 7731"] + [line(f'click "Entry {n}"') for n in range(400)] + ["# now the next one"]
    short = digest(lines, 1000)
    assert len(short) <= 1000 and "7731" in short and "Entry 399" in short and "Entry 1\"" not in short and "next one" not in short


# --- circles over several screens -------------------------------------------------------------
@pytest.mark.parametrize("size", [2, 3, 4])
def test_a_circle_is_told_after_the_second_round(make, size):  # noqa: F811
    a = make(*opens(n % size for n in range(size * 2)), 'done "I can\'t find it."\n')
    did = pretend(a, lambda n: page(n % size))
    a.run("find the unpaid invoice")
    told = ["gone round in a circle" in text for text, *_ in a.model.asked]
    assert len(did) == size * 2 and told.index(True) == size * 2 and told.count(True) == 1


def walk(circles, steps, pages):
    for raw, at, to in steps:
        circles.did(pages[at], parse(raw), Result("ok", "changed"))
        circles.saw(pages[to])


def test_the_fourth_round_is_held_back_also_with_other_positions():
    pages = [Scene(None, page(n)) for n in range(2)]
    c = Circles()
    for n in range(3):
        assert not c.again(pages[0], parse(f"click {300 + n},{200 - n}"))
        walk(c, [(f"click {300 + n},{200 - n}", 0, 1), ('click "Back"', 1, 0)], pages)
    assert c.again(pages[0], parse("click 305,203")) and not c.again(pages[0], parse("click 400,200"))


def test_the_same_button_over_new_pages_is_no_circle():
    pages = [Scene(None, page(n)) for n in range(12)]
    c = Circles()
    for n in range(11):
        walk(c, [('click "Next"', n, n + 1)], pages)
        assert not c.turning(pages[n + 1]) and not c.again(pages[n + 1], parse('click "Next"'))


# --- done -------------------------------------------------------------------------------------
ASKS = [control(1, "text", "Do you want to save changes to Report?"), control(2, "button", "Save"), control(3, "button", "Don't Save"), control(4, "button", "Cancel")]
EDITOR = [control(1, "button", "Close")] + [control(i, "button", f"Tool {i}") for i in range(2, 14)]


def test_done_waits_for_an_open_question(make):  # noqa: F811
    a = make('click "Close"\nlook\n', 'done "The report is closed."\n', 'click "Don\'t Save"\nlook\n', 'done "The report is closed."\n')
    did = pretend(a, lambda n: ASKS if n == 1 else EDITOR)
    out = a.run("close the report without saving")
    assert out.status == "done" and len(did) == 2 and "The app still asks" in a.model.asked[2][0]


def test_it_may_stay_open(make):  # noqa: F811
    a = make('click "Close"\nlook\n', 'done "The report is closed."\n', 'done "The report is closed."\n')
    pretend(a, lambda n: ASKS if n else EDITOR)
    assert a.run("close the report").status == "done" and len(a.model.asked) == 3


def test_an_answer_that_tells_of_the_question_goes_through(make):  # noqa: F811
    a = make('click "Close"\nlook\n', 'done "It asks whether to save the changes."\n')
    pretend(a, lambda n: ASKS if n else EDITOR)
    assert a.run("close the report").status == "done" and len(a.model.asked) == 2


@pytest.mark.parametrize("controls", [
    EDITOR, [control(1, "button", "Save"), control(2, "button", "Cancel"), control(3, "text", "Profile")],
    [control(1, "text", "Are you sure this works? A blog"), control(2, "link", "Yes")], [control(1, "text", "Setup is complete"), control(2, "button", "OK")]])
def test_that_is_no_open_question(controls):
    assert not open_question(Scene(None, controls))


def test_done_after_a_click_that_changed_nothing(make):  # noqa: F811
    a = make('click "Open 0-4"\nlook\n', 'done "It is open."\n', 'done "It is open."\n')
    pretend(a, lambda n: page(0), Result("weak", "clicked, nothing visible changed"))
    assert a.run("open the first entry").status == "done" and "changed nothing" in a.model.asked[2][0] and len(a.model.asked) == 3


@pytest.mark.parametrize("line, show", [('click "Save"', lambda n: page(0)), ("press ctrl+s", lambda n: page(0)), ('click "Open 0-4"', page)])
def test_no_extra_round_for_what_works_quietly_or_shows(make, line, show):  # noqa: F811
    a = make(f"{line}\nlook\n", 'done "Done."\n')
    pretend(a, show, Result("weak", "clicked, nothing visible changed"))
    assert a.run("do that for me").status == "done" and len(a.model.asked) == 2
