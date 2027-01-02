"""Permission that lasts for a task. The first sentences are what the user really said."""
import pytest

from zerodive.allow import ALWAYS, KINDS, Allowed, Heard, kinds
from zerodive.runner import RISKY, Runner
from zerodive.script import parse
from zerodive.voice import permission

BRAVE = "brave.exe"
RESET = 'Can I click "Reset"?\nin "Typing Test - Brave"'


@pytest.mark.parametrize("words", [
    "Don't ask for permission again. You can reset as many times as you want.",
    "I have given you permission to click reset, right? Click reset and try to break the faster time.",
    "When I give you blanket permission for a task, like resetting a timer in this typing test as often as you need to break the fastest time, "
    "don't stop to ask me for approval again each time.",
    "You have my permission to reset the timer.",
    "Reset it whenever you need to and don't ask me again.",
    "You\u2019re allowed to reset it.",
    "You don't have to ask me again before you reset.",
])
def test_the_user_names_what_is_allowed(words):
    allowed = Allowed()
    allowed.hear(words)
    assert allowed.covers({"reset"}, BRAVE) and allowed.covers({"reset"}, BRAVE)
    assert not allowed.covers({"delete"}, BRAVE) and not allowed.covers({"send"}, BRAVE) and not allowed.covers({"reset", "delete"}, BRAVE)


@pytest.mark.parametrize("words", [
    "Reset the timer.", "Try to break the fastest time.", "Delete the file.", "Send hi to Mom.", "Can you reset it?",
    "Now type over there saying that, you know, it asks for permission each time, even though I gave it permission to reset. "
    "I have given you permission to reset, you don't have to ask me again.",
    "Write to John: you have my permission to delete it.",
    "Did I give you permission to delete that?", "You don't have my permission to delete it.", "I never gave you permission to send that.",
    "If I give you permission to delete it, do it.", "Don't ask me what to type.", "Don't delete anything.",
    "Ask me before you delete anything.", "Always ask for permission.",
])
def test_no_permission_in_these(words):
    allowed = Allowed()
    allowed.hear(words)
    assert not allowed.where and not allowed.lasting, vars(Heard(words))


def test_what_was_not_named_is_still_asked():
    allowed = Allowed()
    allowed.hear("You can reset as often as you like, but don't delete anything.")
    assert allowed.where == {"reset": ""}
    allowed.hear("You have my permission to send it, but ask me before you delete something.")
    assert set(allowed.where) == {"reset", "send"}


@pytest.mark.parametrize("words", ["Yes, don't ask again.", "Yes, and you don't have to ask me again.", "You have my permission, go on.", ALWAYS,
                                   "Yes, you can delete them as often as you want."])
def test_a_yes_that_lasts(words):
    allowed = Allowed()
    assert allowed.answer(words, {"delete"}, BRAVE) is True
    assert allowed.covers({"delete"}, BRAVE) and not allowed.covers({"delete"}, "explorer.exe")


@pytest.mark.parametrize("words", ["Don't ask me again.", "Don't ask me again, just skip it.", "No, and don't ask again.", "Don't delete, continue.",
                                   "You can reset as many times as you want."])
def test_not_a_yes_to_deleting(words):
    allowed = Allowed()
    assert allowed.answer(words, {"delete"}, BRAVE) is False
    assert not allowed.covers({"delete"}, BRAVE)


def test_the_answer_the_user_gave_counts_as_yes():
    assert Allowed().answer("Don't ask for permission again. You can reset as many times as you want.", {"reset"}, BRAVE) is True


def test_dont_ask_again_makes_the_next_yes_last():
    allowed = Allowed()
    allowed.hear("I give you full permission, don't ask me again.")
    assert allowed.lasting and allowed.covers({"reset"}, BRAVE) and not allowed.covers({"send"}, BRAVE)


def test_money_and_wiping_are_asked_every_time():
    allowed = Allowed()
    allowed.hear("You have my permission to pay, to format the disk and to reset the PC. Don't ask again.")
    for kind in ("pay", "format", "wipe", "other"):
        assert not allowed.covers({kind}, BRAVE)
        allowed.answer(ALWAYS, {kind}, BRAVE)
        assert not allowed.covers({kind}, BRAVE)
    assert kinds("Reset password") == {"wipe"} == kinds("Reset this PC") == kinds("Restart", "StartMenuExperienceHost.exe")
    assert kinds("Reset") == {"reset"} and kinds("Delete and send") == {"delete", "send"}


def test_how_long_it_lasts():
    allowed = Allowed()
    allowed.hear("You have my permission to reset and to delete rows.")
    allowed.next_task()                      # given ahead of the task it is for
    assert allowed.covers({"reset"}, BRAVE) and allowed.covers({"delete"}, BRAVE)
    allowed.next_task()
    assert not allowed.covers({"delete"}, BRAVE) and allowed.covers({"reset"}, BRAVE)
    allowed.refuse({"reset"})
    assert not allowed.covers({"reset"}, BRAVE)
    allowed.hear("You can always reset.")
    allowed.hear("Ask me first again.")
    assert not allowed.covers({"reset"}, BRAVE)


def test_every_risky_word_has_a_kind():
    words = ("send|delete|remove|erase|discard|don't save|pay|buy|purchase|checkout|place order|order now|submit|publish|post|add to cart|subscribe|tweet|"
             "transfer|uninstall|format|reset|sign out|log out|logout|shut down|restart|empty recycle bin|unsubscribe|deactivate|confirm|install|accept|agree|share")
    for word in words.split("|"):
        assert RISKY.search(word) and kinds(word) != {"other"} and kinds(word) <= set(KINDS), word


def test_the_bar_passes_it_on():
    words = "Yes. Don't ask for permission again."
    assert permission(words, RESET) == words
    assert permission("Yes.", RESET) is True and permission("No.", RESET) is False


@pytest.mark.parametrize("words, ways", [
    ("Why are you scrolling up again and again? Don't do it.", {"up"}),      # these three were really said
    ("Why the fuck did you scroll up again?", {"up"}),
    ("Why are you scrolling up?", {"up"}),
    ("Why is it crawling up again?", {"up"}),
    ("Don't scroll.", {"up", "down", "left", "right"}),
    ("I don't want you to scroll up.", {"up"}),
    ("Stop scrolling down and finish the test.", {"down"}),
    ("You keep scrolling up.", {"up"}),
    ("Don't scroll up, scroll down.", {"up"}),
])
def test_no_more_scrolling(words, ways):
    allowed = Allowed()
    allowed.hear(words)
    assert allowed.barred == ways
    allowed.hear("Complete the test as fast as possible.")
    allowed.next_task()
    assert allowed.barred == ways
    allowed.hear("Ask me before you delete anything.")
    assert allowed.barred == ways
    allowed.hear("Now scroll up and scroll down.")
    assert not allowed.barred & {"up", "down"}


@pytest.mark.parametrize("words", [
    "Scroll up.", "Why don't you scroll up?", "Why did you stop scrolling?", "Don't stop scrolling.", "Can you scroll up again?",
    "Go back up.", "Scroll to the top.", "Type don't scroll up.", "Close it, don't save.",
])
def test_these_do_not_forbid_scrolling(words):
    allowed = Allowed()
    allowed.hear(words)
    assert not allowed.barred


def test_going_to_the_top_lifts_it():
    allowed = Allowed()
    allowed.hear("Don't scroll up.")
    allowed.hear("Go to the top.")
    assert not allowed.barred


def test_the_runner_refuses_to_scroll():
    r = Runner.__new__(Runner)
    r.allowed = Allowed()
    r.allowed.hear("Stop scrolling up!")
    assert r.do_scroll(parse("scroll up 10")).status == "fail"
    assert r.do_press(parse("press pageup")).status == "fail"
    assert r._no_scroll("down") is None and r._no_scroll("") is None


# --- "don't ask again" lasts for the chat ------------------------------------------------------
def test_dont_ask_again_lasts_until_a_new_chat():
    for words in ("Yes, don't ask again.", ALWAYS, "Yes, and don't ask me for permission again for this task."):
        allowed = Allowed()
        assert allowed.answer(words, {"close"}, BRAVE) is True
        for _ in range(3):
            allowed.next_task()
            assert allowed.covers({"close"}, BRAVE) and not allowed.covers({"close"}, "chrome.exe") and not allowed.covers({"delete"}, BRAVE)
        allowed.clear()
        assert not allowed.covers({"close"}, BRAVE)


@pytest.mark.parametrize("words", ["Don't ask me. Close them.", "Don't ask me for permission, just close it. I'm so frustrated now.",
                                   "Yeah, I want you to don't ask me for permission. I want you to close all the tabs."])
def test_what_was_said_when_it_kept_asking(words):
    allowed = Allowed()
    allowed.hear(words)
    allowed.next_task()
    assert allowed.covers({"close"}, BRAVE) and not allowed.covers({"send"}, BRAVE) and not allowed.covers({"delete"}, BRAVE)


def test_it_can_be_said_after_the_yes_and_taken_back():
    allowed = Allowed()
    allowed.latest, allowed.latest_place = {"send"}, "whatsapp.exe"
    allowed.hear("Don't ask me for permission again for this task.")
    allowed.next_task()
    assert allowed.covers({"send"}, "whatsapp.exe") and not allowed.covers({"send"}, "outlook.exe") and not allowed.covers({"delete"}, "whatsapp.exe")
    allowed.hear("Ask me before you send anything.")
    assert not allowed.covers({"send"}, "whatsapp.exe")
    allowed.answer(ALWAYS, {"send"}, BRAVE)
    allowed.refuse({"send"})
    assert not allowed.covers({"send"}, BRAVE)


def test_not_asking_never_covers_money():
    allowed = Allowed()
    allowed.latest, allowed.latest_place = {"pay"}, BRAVE
    allowed.hear("Don't ask me again. Pay it.")
    assert not allowed.covers({"pay"}, BRAVE) and not allowed.session


@pytest.mark.parametrize("task, tabs, asked", [("Close the others", 8, 0), ("Close all except the one with 64 tabs", 8, 0), ("Close all except the one with 64 tabs", 64, 1)])
def test_a_big_window_that_may_be_the_spared_one_is_still_asked_for(monkeypatch, task, tabs, asked):
    from types import SimpleNamespace as N
    from zerodive import runner as module
    r, questions = Runner.__new__(Runner), []
    r.allowed, r.refused, r.task = Allowed(), set(), task
    r.allowed.answer(ALWAYS, {"close"}, BRAVE)
    r.window = lambda name: None
    r.eyes = N(scene=lambda *_: N(controls=[N(role="tab", rect=(0, 5, 9, 30))] * tabs))
    r.hands = N(arm=lambda: None, resume=lambda: None, disarm=lambda: None)
    r.confirm = lambda q: questions.append(q) or True
    monkeypatch.setattr(module.desktop, "foreground", lambda: 0)
    r._many_tabs(N(title="x - Brave", exe="brave.exe", hwnd=5, rect=(0, 0, 900, 900)))
    assert len(questions) == asked
