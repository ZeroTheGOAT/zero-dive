"""Something like the event is not the event, a detail that is written somewhere has to be read, and what was ticked for a try that failed is ticked still."""
import time

import pytest

from test_goal import FakeModel, control, make  # noqa: F401 - make is a fixture
from zerodive import heed
from zerodive.eyes import Scene
from zerodive.result import Result
from zerodive.runner import Runner
from zerodive.script import parse
from zerodive.second import AUDIT, READ_UP, Second
from zerodive.window import Window

TALK = "As soon as Priya has finished her talk, press Start break"
PAINT = "Order the paint for the stairwell in the colour that Mr. Okoro gives in his message"
WINDOW = Window(**{f: {"hwnd": 1, "title": "Cam Guesser", "exe": "brave.exe", "cls": "x", "pid": 1, "rect": (0, 0, 1600, 900)}[f] for f in Window.__dataclass_fields__})


def screen(*items, hwnd=1):
    """Each item: role, name and perhaps its state."""
    controls = []
    for n, (role, name, *state) in enumerate(items, 1):
        c = control(n, role, name, (10, 40 * n, 300, 40 * n + 24))
        c.state = state[0] if state else ""
        controls.append(c)
    return Scene(WINDOW if hwnd == 1 else Window(**{**{f: getattr(WINDOW, f) for f in Window.__dataclass_fields__}, "hwnd": hwnd}), controls)


# --- something like the event -----------------------------------------------------------------
def test_a_line_about_someone_else_lacks_the_name():
    assert heed.missing("As soon as Priya has finished her talk", "Tomas has finished his talk") == ["Priya"]
    assert heed.missing("As soon as Priya has finished her talk", "Priya finishes the talk") == []


@pytest.mark.parametrize("line", ["Lunch is served", "Welcome", "The talk about bees has moved to room 4"])
def test_a_line_about_something_else_is_not_mentioned(line):
    assert heed.missing("When Priya from Leeds has finished her talk", line) == []


def test_numbers_count_as_names():
    assert heed.missing("when tram 7 arrives at platform", "Tram 9 arrives at the platform") == ["7"]


def test_what_stands_beside_it_counts_too():
    moment = "When Priya has finished"
    assert heed.only_alike(moment, [("finished", "Tomas 14:10")]) == [("finished", ["Priya"])]
    assert heed.only_alike(moment, [("finished", "Priya 14:40")]) == []
    assert heed.only_alike(moment, [("finished", "Tomas 14:10"), ("Priya has finished", "")]) == []


@pytest.mark.parametrize("line, beside, it", [
    ("Applause for Priya, her talk is over", "", True), ("finished", "Priya 14:40", True), ("Tomas has finished his talk", "", False), ("Lunch for Priya", "", False),
    ("14:40", "Priya has finished", False)])
def test_the_event_in_other_words(line, beside, it):
    assert heed.may_be_it("as soon as Priya has finished her talk", line, beside) == it


def test_the_model_hears_that_it_was_someone_else(make):  # noqa: F811
    a = make('wait\n', 'wait\n', 'done "Not yet."\n', 'done "Not yet."\n', 'done "Not yet."\n')
    scenes = [screen(("button", "Start break"), ("text", "Welcome")), *[screen(("button", "Start break"), ("text", "Tomas has finished his talk"))] * 9]

    def look():
        a.runner.seen = scenes.pop(0) if len(scenes) > 1 else scenes[0]
        return a.runner.seen
    a.runner.look = look
    a.run(TALK)
    first, second = a.model.asked[0][0], a.model.asked[1][0]
    assert "does not say" not in first and '"Tomas has finished his talk" does not say "Priya"' in second


def waits(a, task=TALK):
    a.task = task
    a._told_vague = a._told_works = a._told_moment = False
    return screen(("button", "Start break"), ("button", "Delete talk"), ("text", "Welcome"))


def test_words_that_fit_anyone_are_questioned_before_the_wait(make):  # noqa: F811
    a = make()
    scene = waits(a)
    a.runner.seen = scene
    step = parse('when "finished his talk" click "Delete talk"')
    assert '"Priya"' in a._any_of_them(step, scene)
    assert a._any_of_them(step, scene) == ""                 # it insists


@pytest.mark.parametrize("line", ['when "Priya has finished her talk" click "Delete talk"', 'when "finished" by "Priya" click "Delete talk"', 'when "talk finished" click "Notes"',
                                  'when "applause" click "Delete talk"'])
def test_a_wait_that_names_the_one_or_only_prepares_is_left_alone(make, line):  # noqa: F811
    a = make()
    scene = waits(a)
    scene.controls.append(control(4, "button", "Notes", (10, 200, 90, 220)))
    a.runner.seen = scene
    assert a._any_of_them(parse(line), scene) == ""


# --- a detail that is written somewhere -------------------------------------------------------
@pytest.mark.parametrize("task, words", [
    (PAINT, "gives in his message"),
    ("Book the room for the hours Ana wrote in the chat", "wrote in the chat"),
    ("Transfer what is due according to the invoice", "according to the invoice"),
    ("Order as many chairs as the list says", "list says"),
    ("Take the amount from the invoice and pay it", "from the invoice"),
    ("Please book the hall. I confirm the day in my email, so look there", "I confirm the day in my email"),
])
def test_the_request_says_where_it_is_written(task, words):
    assert words in heed.written(task)


@pytest.mark.parametrize("task", ["Open Notepad and write a note", "Delete the third message", "Send Ana a message that I am late", "Say hello in the chat", "Book the blue room for Monday at 9",
                                  "Save the file in my documents", "Put milk on the list"])
def test_that_says_nothing_of_the_kind(task):
    assert heed.written(task) == ""


def reader(a, *verdicts):
    """A second look that gives these verdicts."""
    a._second = Second(FakeModel(*verdicts))
    a._second.model.close = lambda: None
    a.model.twin = lambda: None
    return a._second


def order(a):
    scene = screen(("combobox", "Colour"), ("button", "Place order"), ("tab", "Messages"))

    def look():
        a.runner.seen = scene
        return scene
    a.runner.look = look
    a.ran = []

    def run(action):
        a.ran.append(action.raw)
        return Result("ok", "fine")
    a.runner.run = run


def test_it_does_not_order_by_a_guess(make):  # noqa: F811
    a = make('click "Place order"\n', 'click "Messages"\n', '# Okoro wants moss green, in his message "Stairwell"\nclick "Place order"\n', 'done "Ordered."\n', 'done "Ordered."\n', 'done "Ordered."\n')
    reader(a, "missing\nThe messages were not opened yet.", "read", "proven")
    order(a)
    out = a.run(PAINT)
    assert a.ran == ['click "Messages"', 'click "Place order"'] and out.status == "done"
    assert "find and read that before" in a.model.asked[0][0]
    assert "The messages were not opened yet." in a.model.asked[1][0]
    assert "find and read that before" not in a.model.asked[3][0]


def test_when_it_is_nowhere_the_user_decides(make):  # noqa: F811
    asked = []
    a = make('click "Place order"\n', 'click "Place order"\n', 'click "Place order"\n', ask=lambda q: asked.append(q) or "no")
    reader(a, "missing\nNo message of that kind.", "missing\nStill none.")
    order(a)
    out = a.run(PAINT)
    assert a.ran == [] and "Place order" in asked[0] and "message" in asked[0] and out.answer == "Okay, I left it alone."


def test_no_answer_in_time_holds_nothing_up(make):  # noqa: F811
    a = make()
    a.task, a.exact = PAINT, None
    a._written, a._read_it, a._guesses = heed.written(PAINT), False, 0
    a.out = type("Out", (), {"thoughts": [], "history": [], "actions": 1})()
    scene = screen(("button", "Place order"))
    a.runner.seen = scene
    second = reader(a)
    second.read_up = lambda *args, **kw: None
    assert a._unread(parse('click "Place order"'), scene, "", "") == "" and not a._read_it and not a._guesses


def test_a_step_that_ends_nothing_is_not_looked_over(make):  # noqa: F811
    a = make('click "Messages"\n', 'done "Opened."\n', 'done "Opened."\n', 'done "Opened."\n')
    reader(a)
    order(a)
    a.run(PAINT)
    assert a.ran == ['click "Messages"']


def test_the_two_verdicts():
    s = Second(FakeModel("missing\nThe letter was not opened", "read", "open\nwrong day", "open", "missing"))
    assert s.read_up("t", "", "x") == "The letter was not opened" and s.read_up("t", "", "x") == ""
    assert s.audit("t", "", "x") == "wrong day" and s.audit("t", "", "x") == ""
    assert s.read_up("t", "", "x") and READ_UP != AUDIT


def test_a_late_verdict_is_none():
    class Late(FakeModel):
        def stream(self, *args, **kw):
            while True:
                time.sleep(0.002)
                self.tick()
                yield ""
    assert Second(Late()).read_up("t", "", "x", limit=0.02) is None and Second(Late()).audit("t", "", "x", limit=0.02) == ""


def test_a_field_stands_by_what_it_holds():
    field = control(1, "combobox", "Colour", (10, 10, 200, 30))
    field.value = "Moss green"
    assert Runner._beside(Scene(WINDOW, [field]), "Colour", "moss green") and not Runner._beside(Scene(WINDOW, [field]), "Colour", "sand")


# --- what is ticked still ---------------------------------------------------------------------
def people(*ticked, names=("Jonas", "Marit"), dialog="Add people"):
    return screen(("dialog", dialog), *[("checkbox", n, "on" if n in ticked else "off") for n in names], ("button", "Add"))


def tick(t, before, name, after):
    t.clicked(next(c for c in before.controls if c.name == name))
    t.saw(after)


def after_a_refusal():
    t = heed.Ticks()
    tick(t, people(), "Jonas", people("Jonas"))
    t.refused()
    return t


def test_a_tick_from_a_refused_try_is_found_though_it_is_out_of_sight():
    t = after_a_refusal()
    assert t.failed() == ["Jonas"] and t.leftover("", people("Jonas")) == []           # the same try once more
    tick(t, people(names=("Marit",)), "Marit", people("Marit", names=("Marit",)))
    assert t.leftover("", people("Marit", names=("Marit",))) == ["Jonas"]


def test_taken_out_again():
    t = after_a_refusal()
    tick(t, people("Jonas"), "Jonas", people())
    assert not t.failed() and not t.chosen


def test_taken_out_and_out_of_sight_at_once():
    t = after_a_refusal()
    tick(t, people("Jonas"), "Jonas", people(names=("Marit",)))
    assert not t.chosen


def test_a_closed_form_forgets_it():
    t = after_a_refusal()
    t.saw(screen(("button", "Add people")))
    assert not t.chosen


def test_a_message_on_top_does_not():
    t = after_a_refusal()
    t.saw(screen(("dialog", "Not added"), *[(c.role, c.name, c.state) for c in people("Jonas").controls]))
    assert t.failed() == ["Jonas"]


def test_several_that_the_user_named_are_no_mistake():
    t = heed.Ticks()
    tick(t, people(), "Jonas", people("Jonas"))
    tick(t, people(names=("Marit",)), "Marit", people("Marit", names=("Marit",)))
    here = people("Marit", names=("Marit",))
    assert t.leftover("Add Jonas and Marit", here) == [] and t.leftover("Add Marit", here) == ["Jonas"]
    assert t.leftover("Add Marit", people("Jonas", "Marit")) == []                       # both are in sight


def test_a_button_that_was_only_pressed_is_not_ticked():
    t = heed.Ticks()
    tick(t, screen(("button", "More")), "More", screen(("button", "More")))
    assert not t.chosen


def test_add_is_held_once_with_the_old_tick(make):  # noqa: F811
    lines = ['click "Jonas"\n', 'click "Add"\n', 'click "Marit"\n', 'click "Add"\n', 'click "Jonas"\n', 'click "Add"\n', 'done "Marit is added."\n', 'done "Marit is added."\n', 'done "Marit is added."\n']
    a, ticked, added = make(*lines), set(), []

    def look():
        a.runner.seen = people(*ticked)
        return a.runner.seen

    def run(action):
        name = action.target.name
        if name != "Add":
            ticked.symmetric_difference_update({name})
            return Result("ok", "fine")
        if "Jonas" in ticked:
            return Result("ok", 'now shows text "Jonas cannot come". The program seems to refuse it: "Jonas cannot come"')
        added.append(set(ticked))
        return Result("ok", "fine")
    a.runner.look, a.runner.run = look, run
    a.run("Add Jonas to the trip, and if that is not possible, add Marit")
    asked = [text for text, *_ in a.model.asked]
    assert added == [{"Marit"}]
    assert 'Still chosen from the try that was refused: "Jonas"' in asked[2]
    assert '"Jonas" is still chosen from before' in asked[4]
