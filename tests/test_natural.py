"""The natural voice: numbers and names as words and sounds, stopping, and what happens when it fails. No model is needed."""
import contextlib
import time

import numpy as np
import pytest

from zerodive import natural
from zerodive.natural import Words, in_words, readable, sentences

LISTED = {"zero": "zˈɪɹO", "dive": "dˈIv", "v": "vˈi", "l": "ˈɛl", "c": "sˈi", "u": "jˈu", "s": "ˈɛs", "us": "ˌʌs", "apple": "ˈæpəl", "button": "bˈʌtᵊn", "screen": "skɹˈin", "reader": "ɹˈidəɹ"}


@pytest.mark.parametrize("text, said", [
    ("47 times 12 is 564.", "forty seven times twelve is five hundred sixty four."),
    ("It costs $5.20, or $1.", "It costs five dollars and twenty cents, or one dollar."),
    ("$3.5 million", "three point five million dollars"),
    ("1,234,000 people", "one million two hundred thirty four thousand people"),
    ("18% of 2450 = 441", "eighteen percent of two thousand four hundred fifty equals four hundred forty one"),
    ("3.14", "three point one four"),
    ("At 5:30 pm, 9:05 and 12:00", "At five thirty pm, nine oh five and twelve o'clock"),
    ("on the 21st of May 2026", "on the twenty first of May twenty twenty six"),
    ("in 2005", "in two thousand five"),
    ("the 30th", "the thirtieth"),
    ("It is -5 degrees", "It is minus five degrees"),
    ("10 - 3", "ten minus three"),
    ("pages 3-5", "pages three to five"),
    ("Call 0401234567", "Call zero four zero one two three four five six seven"),
    ("Open https://github.com/", "Open github dot com"),
    ("I clicked \u201cSave\u201d (at the top)", "I clicked Save, at the top"),
])
def test_numbers_and_signs_become_words(text, said):
    assert in_words(text) == said


def test_no_word_is_left_out():
    words = Words(LISTED)
    assert words.one("ZeroDive") == "zˈɪɹO dˈIv"
    assert words.one("VLC") == "vˈi ˈɛl sˈi" and words.one("US") == "jˈu ˈɛs" and words.one("us") == "ˌʌs"
    assert words.one("screenreader") == "skɹˈinɹˌidəɹ"
    assert words.one("Venkatesh") == "vˈɛnkætɛʃ"
    assert words.one("Apple's") == "ˈæpəlz"
    assert words.sounds("The apple, the button.") == "ði ˈæpəl, ðə bˈʌtᵊn."
    assert words.sounds("the button. A button") == "ðə bˈʌtᵊn. ɐ bˈʌtᵊn"
    assert words.sounds("Café 7").count(" ") == 1 and words.sounds("...") == ""
    for odd in ("Xylo", "nginx", "qwfp", "Wright", "yt", "Çelik", "o'Neill", "x86", "Mp3", "''", "s'"):
        assert words.sounds(odd) or not any(x.isalnum() for x in odd), odd


def test_it_only_reads_what_it_can():
    assert readable("Café, 5 € \u2192 done \U0001f600") and not readable("नमस्ते") and not readable("Open Блокнот")


def test_a_long_answer_is_spoken_in_pieces():
    assert sentences("Done. Calculator is closed. What next?") == ["Done. Calculator is closed.", "What next?"]
    long = "word " * 100
    assert all(len(x) <= 220 for x in sentences(long)) and " ".join(sentences(long)) == long.strip()
    assert sentences("  ") == []


def test_a_failure_leaves_the_rest_for_the_built_in_voice():
    voice, heard, begun = natural.Kokoro(), [], []

    def make(text, _voice):
        if "second" in text:
            raise ValueError("broken")
        return np.ones(10, "float32")
    voice._make = make
    rest = voice.speak("This is the first sentence. This is the second one. And a third.", "af_heart", lambda: False, lambda: begun.append(1), lambda s, _stop: heard.append(len(s)))
    assert rest == "This is the second one. And a third." and heard == [10] and begun == [1]


def test_stop_ends_it_at_once():
    voice, stop, heard = natural.Kokoro(), [], []
    voice._make = lambda text, _voice: np.ones(10, "float32")
    rest = voice.speak("This is the first sentence. This is the second one.", "af_heart", lambda: bool(stop), lambda: None, lambda s, _stop: (heard.append(1), stop.append(1)))
    assert rest == "" and heard == [1]


def test_a_damaged_download_is_not_used(monkeypatch, tmp_path):
    class Answer:
        headers = {}
        raise_for_status = lambda self: None
        iter_bytes = lambda self: iter([b"not ", b"the voice"])
    monkeypatch.setattr("httpx.stream", lambda *a, **k: contextlib.nullcontext(Answer()))
    monkeypatch.setattr(natural.Kokoro, "FOLDER", tmp_path / "voice")
    voice = natural.Kokoro()
    assert "damaged" in voice.prepare() and not voice.ready and not list((tmp_path / "voice").iterdir())


def test_the_built_in_voice_speaks_until_the_natural_one_is_ready(monkeypatch):
    from zerodive import voice
    spoken = []
    for name in ("_windows", "_mac", "_linux"):
        monkeypatch.setattr(voice.Mouth, name, lambda self: lambda text: spoken.append(("built-in", text)))
    mouth = voice.Mouth()
    monkeypatch.setattr(mouth.natural, "speak", lambda text, name, stopped, started, play: spoken.append((name, text)) or "")

    def says(text):
        mouth.say(text)
        end = time.perf_counter() + 2
        while not (spoken and spoken[-1][1] == text) and time.perf_counter() < end:
            time.sleep(0.01)
        return spoken[-1][0]
    assert says("one") == "built-in"
    mouth.natural.ready = True
    assert says("two") == "af_heart" and says("नमस्ते") == "built-in"
    mouth.voice = natural.BUILT_IN
    assert says("three") == "built-in"
