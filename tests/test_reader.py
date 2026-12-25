"""Screen reader support: who says what, and that nothing happens while it is off. The real window is in bench/reader_test.py."""
from types import SimpleNamespace

import pytest

from zerodive import app as app_module
from zerodive.agent import BLIND, Agent


@pytest.fixture
def app(monkeypatch):
    a = app_module.App.__new__(app_module.App)
    a.read, a.spoken = [], []
    a.screen_reader, a.speaker, a.want_voice, a.typing = True, True, True, 0.0
    a.aloud, a.unsaid, a.greeted, a.hwnd = [], [], False, 1
    a.panel = SimpleNamespace(shown=False)
    a.ear = SimpleNamespace(on=False)
    a.mouth = SimpleNamespace(say=lambda text, whole=False: a.spoken.append(text), more="")
    a.root = SimpleNamespace(after=lambda _ms, f: a.later.append(f))
    a.later = []
    monkeypatch.setattr(app_module.desktop, "announce", lambda _h, text: a.read.append(text))
    return a


def run_later(a):
    while a.later:
        a.later.pop(0)()


def test_off_means_nothing_new(app):
    app.screen_reader = False
    app._announce("Something went wrong.")
    app._greet()
    run_later(app)
    assert not app.read and not app.spoken and not app.unsaid
    assert app._read_chat(-1) is None
    app._speak("It is 564.")                    # answers are spoken as before
    assert app.spoken == ["It is 564."]
    assert Agent.screen_reader is False and "screen reader" in BLIND


def test_in_another_program_zerodive_speaks_itself(app):
    app._announce("The microphone is off.")
    run_later(app)
    assert app.spoken == ["The microphone is off."] and not app.read


def test_in_our_own_window_the_screen_reader_reads(app):
    app.typing = 1.0
    app._announce("Settings")
    app._announce("Provider, DeepSeek, 1 of 14")
    run_later(app)
    assert app.read == ["Settings. Provider, DeepSeek, 1 of 14."] and not app.spoken


def test_without_our_voice_the_screen_reader_gets_everything(app):
    app.speaker = False
    app._speak("It is 564.")
    run_later(app)
    assert app.read == ["It is 564."]


def test_what_comes_before_the_voice_is_kept(app):
    mouth, app.mouth = app.mouth, None
    app._announce("I need an AI model first.")
    assert app.unsaid == ["I need an AI model first."] and not app.read
    app.mouth = mouth
    app._greet()
    assert len(app.spoken) == 1 and app.spoken[0].startswith("I need an AI model first. ZeroDive is ready. The microphone is off.")
    app._greet()
    assert len(app.spoken) == 1


def test_a_screen_reader_that_cannot_be_told_does_no_harm(app, monkeypatch):
    def broken(*_a):
        raise OSError("no")
    monkeypatch.setattr(app_module.desktop, "announce", broken)
    app.typing = 1.0
    app._announce("Settings")
    run_later(app)
    assert not app.aloud
