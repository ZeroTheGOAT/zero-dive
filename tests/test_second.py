"""The second look thinks beside the steps: they never wait for it, and its notes are only for the request they are about."""
import threading
import time

from test_goal import FakeModel, control, make  # noqa: F401 - make is a fixture
from zerodive.models import ModelError
from zerodive.result import Result
from zerodive.second import AUDIT, Second

LONG = "Open the shop page, find the blue lamp that costs less than twenty euros, put two of them into the basket and tell me what the total is"


class Slow(FakeModel):
    """Answers when it is told to."""

    def __init__(self, *replies):
        super().__init__(*replies)
        self.go, self.closed = threading.Event(), 0
        self.systems = []

    def stream(self, system, text, image="", **kw):
        self.systems.append(system)
        while not self.go.wait(0.005):
            self.tick()
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        yield reply

    def close(self):
        self.closed += 1


def until(what):
    for _ in range(400):
        if what():
            return True
        time.sleep(0.005)
    return False


def test_notes_come_later_and_only_for_their_request():
    model = Slow("- the lamp is still open\n")
    s = Second(model)
    assert s.look("a", "text", "", 0) and not s.look("a", "text", "", 20) and s.tell("a", 1) == ""
    model.go.set()
    assert until(lambda: not s.busy)
    assert "the lamp is still open" in s.tell("a", 3) and "3 steps ago" in s.tell("a", 3)
    assert s.tell("b", 3) == ""


def test_it_looks_again_after_some_steps_or_when_something_is_wrong():
    model = Slow("one", "two", "three")
    model.go.set()
    s = Second(model)
    assert s.look("a", "", "", 0) and until(lambda: not s.busy)
    assert not s.look("a", "", "", 1) and s.look("a", "", "", 1, urgent=True) and until(lambda: not s.busy)
    assert not s.look("a", "", "", 2) and s.look("a", "", "", 1 + Second.EVERY) and until(lambda: not s.busy)


def test_a_failure_changes_nothing():
    said = []
    model = Slow(ModelError("busy"))
    model.go.set()
    s = Second(model, lambda **e: said.append(e))
    s.look("a", "", "", 0)
    assert until(lambda: not s.busy) and s.tell("a", 1) == "" and said[0]["second"] == "failed"


def test_the_end_of_the_task_ends_it():
    model = Slow("late")
    s = Second(model)
    s.look("a", "", "", 0)
    s.close()
    assert until(lambda: model.closed == 1) and s.tell("a", 1) == ""


def test_the_steps_do_not_wait_and_get_the_notes(make):  # noqa: F811
    a = make('click "Button 1"\nlook\n', 'click "Button 2"\nlook\n', 'done "It is 30 euros."\n')
    beside = Slow("- two lamps, not one\n")
    a.model.twin = lambda: beside
    second = a.model.stream

    def stream(*args, **kw):
        if len(a.model.asked) == 1:            # the first step is done, and only now the notes come
            assert "two lamps, not one" not in args[1]
            beside.go.set()
            assert until(lambda: a._second.notes)
        yield from second(*args, **kw)
    a.model.stream = stream
    out = a.run(LONG)
    assert out.answer == "It is 30 euros." and until(lambda: beside.closed)
    assert "two lamps, not one" not in a.model.asked[1][0] and "two lamps, not one" in a.model.asked[2][0]
    assert a._second is None


def audited(make, verdict, *replies, task="Send the offer to Ines"):  # noqa: F811
    a = make(*replies, controls=[control(1, "button", "Send offer"), control(2, "button", "Show details")])
    beside = Slow(*verdict)
    beside.go.set()
    a.model.twin = lambda: beside
    return a, beside, a.run(task)


def test_before_it_says_done_someone_looks_over_what_cannot_be_taken_back(make):  # noqa: F811
    a, beside, out = audited(make, ["open\nIt went to Ines Roth, not to Ines Dahl.\n"], 'click "Send offer"\nlook\n', 'done "Sent."\n', 'done "Sent, but to the wrong Ines."\n')
    assert out.answer == "Sent, but to the wrong Ines." and "not to Ines Dahl" in a.model.asked[2][0] and beside.systems == [AUDIT]


def test_what_is_proven_is_said_at_once(make):  # noqa: F811
    a, beside, out = audited(make, ["proven\n"], 'click "Send offer"\nlook\n', 'done "Sent."\n')
    assert out.answer == "Sent." and out.calls == 2 and beside.systems == [AUDIT]


def test_a_failing_look_over_does_not_hold_it_up(make):  # noqa: F811
    assert audited(make, [ModelError("busy")], 'click "Send offer"\nlook\n', 'done "Sent."\n')[2].answer == "Sent."


def test_what_can_be_taken_back_needs_no_look_over(make):  # noqa: F811
    a, beside, out = audited(make, [], 'click "Show details"\nlook\n', 'done "Here they are."\n', task="Show the details of it")
    assert out.answer == "Here they are." and beside.systems == []


def test_what_had_to_wait_for_its_moment_is_looked_over_too(make):  # noqa: F811
    a, beside, out = audited(make, ["proven\n"], 'click "Show details"\nlook\n', *['done "Shown."\n'] * 3, task="When the blue lamp is on, show the details")
    assert out.answer == "Shown." and beside.systems == [AUDIT]


def test_the_last_look_over_runs_while_the_last_words_are_written(make):  # noqa: F811
    """It takes seconds, and so does the reply that says done."""
    order = []
    a = make('click "Send offer"\nlook\n', 'done "Sent."\n', controls=[control(1, "button", "Send offer", (0, 0, 50, 20))])
    beside = Slow("proven\n")
    stream, say = beside.stream, a.model.stream

    def looked(*args, **more):
        order.append("looked over")
        yield from stream(*args, **more)

    def said(*args, **more):
        for piece in say(*args, **more):
            if "done" in piece:
                assert until(lambda: order)          # it has begun before the word is there
                order.append("said")
            yield piece
    beside.stream, a.model.stream, a.model.twin = looked, said, lambda: beside
    a.runner.run = lambda action: Result("ok", "now shows Sent")
    beside.go.set()
    assert a.run("Send the offer to Ines").answer == "Sent." and order == ["looked over", "said"]


def test_a_verdict_that_was_begun_counts_only_for_its_screen_and_for_what_stands_there():
    model = FakeModel("open\nThe date is wrong.\n", "proven\n", "open\nNobody wrote 14:30.\n", "open\nNot so.\n")
    second = Second(model)
    second.begin_audit("Booked for 9:15", "")
    assert second.audit("Booked for 9:15", "", "Booked for 9:15.") == "The date is wrong." and len(model.asked) == 1
    second.begin_audit("Booked for 9:15", "")
    assert second.audit("Booked for 9:15", "", "Booked for 14:30.") == "Nobody wrote 14:30." and len(model.asked) == 3
    assert second.audit("Another screen", "", "Booked.") == "Not so."


def test_a_look_over_that_takes_too_long_is_given_up():
    model = Slow("open\nlate")
    began = time.perf_counter()
    assert Second(model).audit("", "", "Done.", limit=0.1) == "" and time.perf_counter() - began < 1


def test_a_short_request_gets_none(make):  # noqa: F811
    a = make('done "ok"\n')
    a.model.twin = lambda: (_ for _ in ()).throw(AssertionError("no second look is needed"))
    assert a.run("press the button").answer == "ok"
