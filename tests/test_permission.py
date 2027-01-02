import pytest

from zerodive.runner import _may_run
from zerodive.voice import permission

RESET = 'Can I click "Reset"?\nin "Typing Test - Brave"'
SEND = 'Can I click "Send"?\nin "Mail"'


@pytest.mark.parametrize("words", ["Yes.", "Yeah", "Okay.", "Go ahead.", "Yes, reset it.", "Yes please go ahead", "Click reset.", "Sure, do it."])
def test_yes(words):
    assert permission(words, RESET) is True


@pytest.mark.parametrize("words", ["No.", "Don't", "No, no, no.", "No, please don't.", "Stop.", "Never mind", "do not do that"])
def test_no(words):
    assert permission(words, RESET) is False


@pytest.mark.parametrize("words", ["Don't reset, continue.", "No, continue with the second paragraph.", "Continue.", "Okay, continue the typing.",
                                   "Yes but don't reset", "Just keep typing", "Don't reset.", "Okay, don't click it.", "Yes, continue.",
                                   "type the next paragraph instead", "Okay wait"])
def test_anything_else_is_passed_on_and_is_never_a_yes(words):
    assert permission(words, RESET) == words


@pytest.mark.parametrize("words", ["Scrawny.", "um", "please", ""])
def test_a_stray_word_is_nothing(words):
    assert permission(words, RESET) is None


def test_zerodives_own_voice_cannot_say_yes():
    for words in ("Click send.", "Allow it?", "Okay", "Can I click send?", "the weather is nice today"):
        assert permission(words, SEND, over=True) is None
    assert permission("Yes, send it", SEND, over=True) is True
    assert permission("Don't send, continue", SEND, over=True) == "Don't send, continue"
    assert permission("No", SEND, over=True) is False


def test_window_titles_do_not_count_as_consent():
    assert permission("okay typing test", RESET) == "okay typing test"


RUN = 'Can I run this command?\nin "Terminal"\nls'
INSTALL = 'Can I install this?\nin "Terminal"\nsudo apt install vlc'


@pytest.mark.parametrize("words, question", [("Yes, you can.", RUN), ("You can", INSTALL), ("Yes, run it.", RUN), ("Run it.", RUN), ("Yes, install it.", INSTALL),
                                             ("Install it.", INSTALL), ("Yes, run the command.", RUN), ("Of course.", RUN), ("Yes you can click it", SEND)])
def test_answers_to_can_i(words, question):
    assert permission(words, question) is True


@pytest.mark.parametrize("words", ["You can't.", "No, you can not", "Can you run the other one?", "Run the tests instead", "You can wait", "can"])
def test_these_are_no_yes(words):
    assert permission(words, RUN) is not True


def test_its_own_question_is_no_answer():
    for question in (RUN, INSTALL, SEND):
        assert permission(question.split("\n")[0], question, over=True) is None


@pytest.mark.parametrize("command, asked", [
    ("sudo apt install -y vlc", "Can I install this?"), ("npm install -g prettier\n", "Can I install this?"), ("pip install rich", "Can I install this?"),
    ("cd app && npm i left-pad", "Can I install this?"), ("sudo pacman -S vlc", "Can I install this?"),
    ("apt list --installed", "Can I run this command?"), ("rm -r old", "Can I run this command?"), ("echo install it", "Can I run this command?"),
    ("go build ./...; ls add", "Can I run this command?")])
def test_it_asks_like_a_person(command, asked):
    assert _may_run(command) == asked
