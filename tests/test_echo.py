"""ZeroDive does not take its own voice for the user's."""
import numpy as np
import pytest

from zerodive import voice
from zerodive.voice import BLOCK, Ear, without_echo

ASKS = "ZeroDive has closed the calendar. Can I install this?"


@pytest.mark.parametrize("heard", [
    "Zero dive has closed the calendar.", "Zero dive has close the calendar. Can I install this?", "ZeroDive has closed the calender", "Can I install this",
    "zero dive", "ZeroDive. Zero dive has closed"])
def test_its_own_words_written_a_little_differently(heard):
    assert without_echo(heard, ASKS) == ""


@pytest.mark.parametrize("heard, said", [
    ("Zero dive has closed the calendar. Yes.", "Yes."), ("Can I install this? No.", "No."), ("Zero dive has closed stop", "stop"),
    ("Can I install this? Yes, go ahead.", "Yes, go ahead."), ("Open the shopping list", "Open the shopping list"), ("Yes, install it.", "Yes, install it."),
    ("Zero dive has closed the calendar. Now open my mail", "Now open my mail")])
def test_what_the_user_said_stays(heard, said):
    assert without_echo(heard, ASKS) == said


def test_short_words_are_never_guessed():
    assert without_echo("no", "now it is done") == "no" and without_echo("Stop.", "I am at the top.") == "Stop."
    assert without_echo("Yes", "Say yes or no") == ""


class Gate:
    """Takes everything that is loud enough for speech."""
    def __call__(self, block):
        return 1.0 if abs(block).max() > 0.001 else 0.0

    def reset(self):
        pass


@pytest.fixture
def ear(monkeypatch):
    monkeypatch.setattr(voice, "SpeechGate", Gate)
    written = []

    class Writer:
        model, problem = "test", ""

        def __call__(self, sound, names, wanted):
            written.append(sound)
            return "open the list"

        def warm(self):
            pass
    got = []
    e = Ear(lambda text, over, sentence: got.append((sentence, over)), careful=Writer())
    e.written, e.got, e.hushed = written, got, []
    e.interrupted = lambda: e.hushed.append(1)
    yield e
    e.retire()


def _hear(ear, clean, raw, blocks):
    for _ in range(blocks):
        ear._cleaning = True
        ear._uncleaned(np.full(BLOCK, raw, "float32"))
        ear._cleaned(np.full(BLOCK, clean, "float32"))


def _done(ear):
    import time
    end = time.perf_counter() + 5
    while not ear._blocks.empty() and time.perf_counter() < end:
        time.sleep(0.01)
    time.sleep(0.2)


def test_what_is_left_of_its_voice_begins_nothing(ear):
    ear.zerodive_says("The calendar is closed.")
    _hear(ear, 0.01, 0.2, 60)
    _hear(ear, 0, 0, 40)
    _done(ear)
    assert not ear.got and not ear.hushed and not ear.written


def test_the_first_moment_of_its_voice_is_not_the_user(ear):
    ear.zerodive_says("The calendar is closed.")
    _hear(ear, 0.1, 0.1, 12)             # the canceller has not found it yet
    _hear(ear, 0.01, 0.2, 40)
    _done(ear)
    assert not ear.hushed and not ear.got and not ear.written


def test_the_user_over_its_voice_is_heard_and_it_goes_quiet(ear):
    ear.zerodive_says("The calendar is closed.")
    ear._said_from -= 1
    _hear(ear, 0.1, 0.25, 30)
    _hear(ear, 0, 0, 40)
    _done(ear)
    assert ear.hushed and len(ear.got) == 1 and ear.got[0][1]
    assert abs(ear.written[0]).max() == pytest.approx(0.25)      # as the microphone heard it


def test_without_its_voice_the_clean_sound_is_used(ear):
    _hear(ear, 0.1, 0.25, 30)
    _hear(ear, 0, 0, 40)
    _done(ear)
    assert not ear.hushed and len(ear.got) == 1 and abs(ear.written[0]).max() == pytest.approx(0.1)
