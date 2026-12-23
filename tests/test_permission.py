import pytest

from zerodive.voice import permission

RESET = 'ZeroDive wants to click "Reset"\nin "Typing Test - Brave"'
SEND = 'ZeroDive wants to click "Send"\nin "Mail"'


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
    for words in ("Click send.", "Allow it?", "Okay", "wants to click send", "the weather is nice today"):
        assert permission(words, SEND, over=True) is None
    assert permission("Yes, send it", SEND, over=True) is True
    assert permission("Don't send, continue", SEND, over=True) == "Don't send, continue"
    assert permission("No", SEND, over=True) is False


def test_window_titles_do_not_count_as_consent():
    assert permission("okay typing test", RESET) == "okay typing test"
