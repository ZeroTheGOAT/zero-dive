"""Hearing in two steps (draft, then exact words), sentences with a pause in them, and thinking only when stuck."""
import threading
import time

import numpy as np
import pytest

from test_goal import Eyes, Hands, control, make  # noqa: F401 - make is a fixture
from zerodive import models
from zerodive.agent import NO_REQUEST
from zerodive.eyes import Control, Scene
from zerodive.models import Model
from zerodive.runner import Result, Runner
from zerodive.script import parse
from zerodive.voice import RATE, Ear, Sentence, plain


# --- the draft and the exact words -----------------------------------------------------------
def test_nothing_is_done_before_the_exact_words_are_there(make):  # noqa: F811
    a, order = make('click "Hole"\n', 'click "Home"\ndone "ok"\n'), []
    a.runner.run = lambda action: order.append(action.raw) or Result("ok", "")
    out = a.run("now draw a hole", exact=lambda: order.append("exact") or "Now draw a home.")
    assert order == ["exact", 'click "Home"'] and out.status == "done"
    assert "now draw a hole" not in a.model.asked[1][0] and a.chat[-1].task == "Now draw a home."


def test_a_right_draft_costs_no_second_request(make):  # noqa: F811
    a = make('done "ok"\n')
    assert a.run("Press it, now", exact=lambda: "press it now").calls == 1 and len(a.model.asked) == 1


def test_words_that_turn_out_to_be_nothing(make):  # noqa: F811
    a = make('click "x"\n')
    a.runner.run = lambda action: pytest.fail("acted")
    assert a.run("you know what", exact=lambda: "").answer == NO_REQUEST and not a.chat


def test_the_user_can_talk_on_until_the_words_are_used():
    s = Sentence(np.zeros(10), "leave this")
    s.write(0, "Leave this.")
    assert s.go_on()
    got = []
    t = threading.Thread(target=lambda: got.append(s.take(5)))
    t.start()
    time.sleep(0.05)
    assert not got                       # still talking
    v = s.more(np.zeros(20), "leave this close brave")
    s.write(0, "late answer to the first half")
    s.write(v, "Leave this. Close Brave.")
    t.join(2)
    assert got == ["Leave this. Close Brave."] and not s.go_on()
    cough = Sentence(np.zeros(10), "")
    cough.write(0, "Stop.")
    assert cough.go_on()
    cough.settle()
    assert cough.take(0.1) == "Stop."


class Gate:
    """Hears speech wherever the sound is loud."""
    reset = staticmethod(lambda: None)

    def __call__(self, block):
        return float(np.abs(block).max() > 0.1)


LOUD, QUIET = (lambda t: np.full(int(RATE * t), 0.5, "float32")), (lambda t: np.zeros(int(RATE * t), "float32"))


def ear_with(service, monkeypatch, **more):
    monkeypatch.setattr("zerodive.voice.SpeechGate", Gate)
    got, log, trouble = [], [], []
    ear = Ear(lambda text, over, sentence: got.append(sentence), careful=service, **more)
    ear.wrote, ear.trouble = lambda **e: log.append(e), trouble.append
    return ear, got, log, trouble


def test_one_sentence_with_a_pause_is_written_down_in_one_piece(monkeypatch):
    from zerodive.voice import Careful

    class Slow(Careful):
        """Refuses a second request beside the first, as OpenRouter does when little credit is left."""
        busy = refused = 0

        def __init__(self):
            self.model, self.provider, self.problem, self._one = "slow", "openrouter", "", threading.Lock()

        def warm(self):
            pass

        def _ask(self, sound, names):
            self.refused += self.busy
            self.busy += 1
            time.sleep(0.6)
            self.busy -= 1
            return f"{int((np.abs(sound) > 0.1).sum() / RATE * 10 + 0.5)} tenths"

    slow = Slow()
    ear, got, log, trouble = ear_with(slow, monkeypatch)
    ear.feed(np.concatenate([QUIET(0.3), LOUD(0.5), QUIET(0.6), LOUD(0.5), QUIET(0.95), LOUD(0.5), QUIET(0.95)]))
    assert len(got) == 1 and got[0].take(4) == "15 tenths"      # all three parts, once
    ear.feed(np.concatenate([LOUD(0.3), QUIET(0.95)]))
    assert len(got) == 2 and got[1].take(3) == "3 tenths"       # the first was already in use
    assert not slow.refused and not trouble and {e["by"] for e in log} == {"slow"}


def test_when_no_service_answers_the_user_is_told(monkeypatch):
    dead = type("Dead", (), {"model": "dead", "problem": "402 credit", "warm": lambda self: None, "__call__": lambda self, sound, names=(), wanted=None: None})()
    ear, got, log, trouble = ear_with(dead, monkeypatch)
    ear.feed(np.concatenate([LOUD(0.5), QUIET(1)]))
    assert got[0].take(3) == "" and trouble == ["402 credit"] and log[0]["problem"] == "402 credit"
    sentence, done = Sentence(np.zeros(10), "open notepad"), __import__("concurrent.futures").futures.Future()
    done.set_result(None)
    ear._exactly(sentence, 0, done, "", "open notepad")
    assert sentence.take(1) == "open notepad" and len(trouble) == 1 and log[1]["by"] == "live draft"     # what was shown live


def test_without_the_live_service_the_careful_one_is_not_held_up(monkeypatch):
    from zerodive.voice import Live
    monkeypatch.setattr(Live, "_connect", lambda self: (_ for _ in ()).throw(OSError("403")))
    fine = type("Fine", (), {"model": "fine", "problem": "", "warm": lambda self: None, "__call__": lambda self, sound, names=(), wanted=None: "close brave"})()
    ear, got, log, trouble = ear_with(fine, monkeypatch, live=Live("x", "k"))
    ear.live.want(True)
    ear.feed(np.concatenate([LOUD(0.5), QUIET(1.0)]))
    assert got and got[0].take(0.1) == "close brave" and not trouble
    ear.zerodive_says("It is the square root button")
    ear.feed(LOUD(0.3))
    ear._split = lambda: pytest.fail("half of it would be lost")
    ear._louder = lambda loud: True
    ear.feed(LOUD(0.3))
    ear.zerodive_says("")
    ear.feed(QUIET(1.0))
    assert len(got) == 2


def test_no_large_speech_model_is_needed(monkeypatch):
    import sys
    from pathlib import Path

    import zerodive.voice
    code = Path(zerodive.voice.__file__).read_text(encoding="utf-8").lower()
    assert not [x for x in ("whisper", "parakeet", "onnx_asr") if x in code]
    zerodive.voice.SpeechGate()(np.zeros(512, "float32"))        # the detector comes with ZeroDive
    assert "faster_whisper" not in sys.modules and "ctranslate2" not in sys.modules
    with pytest.raises(ValueError):
        Ear(lambda *a: None)


def test_a_pause_for_breath():
    for text, quiet, least in (("Do it.", 0.3, 0.3), ("Open the", 0.0, 2.0), ("Do it.", 0.0, 0.0)):
        s = Sentence(np.zeros(10), "")
        s.write(0, text)
        t = time.perf_counter()
        assert s.take(5, quiet) == text and least - 0.05 <= time.perf_counter() - t < least + 0.4


# --- thinking --------------------------------------------------------------------------------
def test_it_thinks_only_when_stuck(make):  # noqa: F811
    a = make('click "a"\n', 'click "b"\n', 'done "x"\n')
    results = iter([Result("fail", "no"), Result("fail", "no")])
    a.runner.run = lambda action: next(results)
    a.run("do something odd")
    assert a.model.thought == [False, False, True]


def test_the_quick_way_keeps_everything_but_the_thinking(monkeypatch):
    monkeypatch.setattr(models, "CONFIG", {p.key: "k" for p in models.PROVIDERS.values() if p.key})
    monkeypatch.setattr(models, "CHOICE", {})
    m = Model("openrouter:deepseek/deepseek-v4.1-flash-1214", "low")
    assert m.quick["reasoning"] == {"enabled": False} and m.quick["provider"] == m.extra["provider"] and m.extra["reasoning"] == {"effort": "low"}
    assert Model("openrouter:a/b", "none").quick is None
    assert Model("openrouter:a/b", "low", {"levels": ["low", "high"]}).quick is None        # it always thinks
    assert Model("deepseek", "low").quick == {"thinking": {"type": "disabled"}}
    assert Model("deepseek", "high").quick == {"thinking": {"type": "enabled"}, "reasoning_effort": "low"}     # more than low: a little on every step


# --- fewer needless steps ----------------------------------------------------------------------
def test_one_click_that_worked_needs_no_second_look(make):  # noqa: F811
    assert make('click "Button 2"\ndone "Clicked."\n').run("click the second button").calls == 1
    a = make('click "Button 2"\ndone "Clicked."\n', 'done "No."\n')
    a.runner.run = lambda action: Result("weak", "")
    assert a.run("click the second button").calls == 2
    assert make('click "a"\nclick "b"\ndone "ok"\n', 'done "ok"\n').run("click both").calls == 2


def test_closing_what_is_not_open(make, monkeypatch):  # noqa: F811
    a = make()
    a.runner.apps._apps = {"WhatsApp": "x", "Claude": "y", "Google Cloud SDK Shell": "z"}
    out = a.run("Close WhatsApp.")
    assert (out.status, out.answer, out.calls) == ("done", "WhatsApp is not open.", 0)
    assert a.runner.apps.find("Claude Code") == ("Claude", "y") and a.runner.apps.find("Paint Code") is None
    result = Runner.run(a.runner, parse('close "Gimp"')) if hasattr(a.hands, "regain") else a.runner.do_close(parse('close "Gimp"'))
    assert result.status == "weak" and result.proves


def test_waiting_ends_when_the_screen_stands_still(monkeypatch):
    from zerodive import runner as module
    r = Runner.__new__(Runner)
    r.watch = type("W", (), {"check": lambda self, action, inside=True: ""})()
    r.hurry, clock = False, [0.0]
    monkeypatch.setattr(module.time, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(module.desktop, "foreground", lambda: 1)
    monkeypatch.setattr(module.desktop, "frame_rect", lambda h: (0, 0, 10, 10))
    moving = [False]
    thumb = lambda self, rect: np.full((4, 4, 3), int(clock[0] * 100) * 30 % 250 if moving[0] else 0, "int16")
    r.eyes = type("E", (), {"scene": lambda self, hwnd=0: Scene(None, []), "screen": type("S", (), {"thumb": thumb})()})()
    r.on_timer = lambda left, what: None
    r.hands = type("H", (), {"meddled": False, "sleep": lambda self, s: clock.__setitem__(0, clock[0] + s)})()
    result = r.do_wait(parse('wait "LOCATE" 10'))
    assert result.status == "fail" and clock[0] < 3
    clock[0] = 0
    assert r.do_wait(parse('wait "Finished" 60')).status == "fail" and clock[0] >= 60
    clock[0], moving[0] = 0, True
    assert r.do_wait(parse('wait "Credits" 10')).status == "fail" and clock[0] >= 10


def test_moving_the_mouse():
    assert parse('hover "taskbar"').target.name == "taskbar" == parse("move the mouse to the task bar").target.name
    assert parse("move 700,900").verb == "hover" and parse("hover #4").target.id == 4
    for line, name, role in (("hover bottom left", "bottom left", "place"), ("hover the lowest point", "bottom", "place"), ('hover "Left"', "left", "place"),
                             ('hover taskbar "Brave"', "Brave", "taskbar"), ('click taskbar "Brave"', "Brave", "taskbar"),
                             ('hover close "Brave"', "Brave", "close"), ('hover "Bottom line"', "Bottom line", None), ('hover "Close"', "Close", None)):
        assert (parse(line).target.name, parse(line).target.role) == (name, role), line
    assert (parse("hover left 200").target.name, parse("hover left 200").target.role, parse("hover left 200").amount) == ("left", "by", 200)
    assert parse("hover taskbar slowly").amount and not parse("hover taskbar").amount


@pytest.mark.parametrize("said, expected", [
    ("Place the mouse cursor on the taskbar.", ("hover", "taskbar")), ("Move the mouse to the top right corner", ("hover", "top right")),
    ("Drag the mouse cursor all the way to down to the taskbar place.", ("hover", "taskbar")),
    ("Take the mouse cursor to the lowest point on the desktop.", ("hover", "bottom")),
    ("Place the mouse cursor on the minimize button of Claude code.", None), ("move the mouse a bit to the left", None),
    ("I said. Place the mouse cursor.", None), ("Minimize this.", ("minimize", "this")), ("Close this tab", ("close", "this tab")),
    ("close this window", ("close", "this")), ("Close this.", None)])
def test_mouse_places_need_no_model(said, expected):
    from zerodive.agent import simple_command
    assert simple_command(said) == expected


def shop():
    """Three products, each with the same button below its name; the page is drawn again after every click."""
    from zerodive.eyes import Control
    out = []
    for n, name in enumerate(("Whole milk", "Oat milk", "Apples")):
        x = 100 + 300 * n
        out += [Control(len(out) + 1, "text", name, (x, 100, x + 80, 120)), Control(len(out) + 2, "text", "$4.00", (x + 90, 100, x + 130, 120)),
                Control(len(out) + 3, "button", "Add to cart", (x, 140, x + 100, 170))]
    return Scene(None, out)


def people(place, lines=("{}", "Weekly plan", "since May"), pitch=90, tall=30, names=("Runa Lind", "Runa Lindqvist", "Omar Haddad")):
    """A list with several lines in every row and the same button at the end. `place`: where the button begins, from the top of its row."""
    out = [Control(1, "header", "Customers", (30, 10, 200, 40))]
    for n, name in enumerate(names):
        top = 80 + n * pitch
        for k, words in enumerate(lines):
            out.append(Control(len(out) + 1, "text", words.format(name), (30, top + 20 * k, 160, top + 20 * k + 18)))
        out.append(Control(len(out) + 1, "button", "More actions", (800, top + place, 830, top + place + tall)))
    return Scene(None, out)


@pytest.mark.parametrize("scene", [
    people(14), people(14, pitch=75), people(21, tall=16), people(0), people(28),                      # beside the middle, the top or the end of its row
    people(14, ("Weekly plan", "since May", "{}")), people(64, pitch=120),                              # the name is the last line; a card with the button at its end
    people(5, ("{}", "Weekly plan"), pitch=60), people(0, ("{}",), pitch=40)])
def test_the_button_of_a_row_with_several_lines_is_found_by_any_of_its_words(scene):
    from zerodive.eyes import labels
    r, buttons = Runner.__new__(Runner), [c for c in scene.controls if c.role == "button"]
    r.seen = scene
    for c, name in zip(buttons, ("Runa Lind", "Runa Lindqvist", "Omar Haddad")):
        assert [x.id for x in r._match_name(scene, parse(f'click "More actions" by "{name}"').target)] == [c.id]
        assert name in labels(scene.controls)[c.id] and "Customers" not in labels(scene.controls)[c.id]


@pytest.mark.parametrize("by, found", [("Runa Lind Weekly plan", True), ("Weekly plan Runa Lind", True), ("Runa Lind Monthly plan", False), ("Runa", True)])
def test_a_row_is_found_by_two_of_its_lines_together(by, found):
    from zerodive.runner import Runner
    scene = people(14)
    first = next(c for c in scene.controls if c.role == "button")
    assert Runner._in_scope(scene, first, by) is found
    other = [c for c in scene.controls if c.role == "button"][2]
    assert not Runner._in_scope(scene, other, by)
    since = [c for c in scene.controls if c.name == "since May"]             # the last line of a row belongs to its first
    assert Runner._in_scope(scene, since[0], by) is found and not Runner._in_scope(scene, since[2], by)


def test_a_list_beside_others_does_not_lend_its_words():
    from zerodive.eyes import labels
    scene = people(14)
    scene.controls += [Control(len(scene.controls) + 1 + k, "link", f"Folder {k}", (1000, 60 + 26 * k, 1100, 80 + 26 * k)) for k in range(14)]
    buttons = [c for c in scene.controls if c.role == "button"]
    assert [labels(scene.controls)[c.id].startswith(name) for c, name in zip(buttons, ("Runa Lind ", "Runa Lindqvist", "Omar Haddad"))] == [True] * 3


def test_one_of_many_buttons_with_the_same_name():
    from zerodive.agent import describe
    from zerodive.eyes import labels
    scene, r = shop(), Runner.__new__(Runner)
    assert labels(scene.controls) == {3: "Whole milk $4.00", 6: "Oat milk $4.00", 9: "Apples $4.00"}
    r.seen = scene
    target = parse('click "Add to cart" by "Oat milk"').target
    assert (target.name, target.near) == ("Add to cart", "Oat milk")
    assert [c.id for c in r._match_name(scene, target)] == [6]
    assert len(r._match_name(scene, parse('click "Add to cart"').target)) == 3
    r.seen = shop()
    assert r._relocate(shop(), 6).id == 6        # found again, although nothing but its neighbour tells it apart
    gone = shop()
    gone.controls = gone.controls[:3] + gone.controls[6:]
    assert r._relocate(gone, 6) is None          # never the next one that took its place


def test_a_moved_thing_is_checked_where_it_should_be():
    """It once said "moved to Thursday" because both words were somewhere on the screen."""
    from zerodive.eyes import Control
    r = Runner.__new__(Runner)
    r.closed = (0, "")
    days = [Control(n + 1, "text", day, (100 + 200 * n, 50, 290 + 200 * n, 70)) for n, day in enumerate(("Tuesday", "Wednesday", "Thursday"))]
    r.seen = scene = Scene(None, days + [Control(9, "button", "Creative review 10:00", (110, 200, 280, 240)), Control(10, "text", "Week with Thursday", (100, 10, 690, 40))])
    holds = lambda line: r.holds(parse(line), scene)
    assert holds('expect "Creative review" by "Tuesday"') and not r.is_news(parse('expect "Creative review" by "Tuesday"'))
    assert not holds('expect "Creative review" in "Thursday"') and not holds('expect "Creative review" by "Sunday"')
    assert holds('expect "Creative review" by "10:00"') and holds('expect "Creative review"')


def test_a_small_change_is_seen(monkeypatch):
    from zerodive.runner import Picture
    frame = np.zeros((300, 400, 3), "uint8")
    screen = type("S", (), {"crop": lambda self, rect: (frame, rect), "thumb": lambda self, rect: frame[::3, ::3].astype("int16")})()
    def change(area, restless=False):
        frame[:] = 0
        picture = Picture(screen, (0, 0, 400, 300))
        frame[area] = 255
        return picture.detail((lambda s: frame.__setitem__(area, 90)) if restless else (lambda s: None))
    x, y = change((slice(50, 58), slice(60, 68)))
    assert 60 <= x < 68 and 50 <= y < 58                             # a letter that is bold now
    assert change((slice(50, 70), slice(60, 61))) is None            # a blinking cursor
    assert change((slice(50, 64), slice(60, 74)), True) is None      # something that moves all the time
    assert change((slice(0, 1), slice(0, 1))) is None


def test_a_field_that_empties_itself():
    assert Runner._part("between", "the space between") and not Runner._part("the spa", "the space between") and not Runner._part("", "a")


def test_closing_a_tab_is_not_closing_a_window():
    assert (parse('close tab "YouTube"').text, parse('close tab "YouTube"').words) == ("YouTube", ("tab",))
    assert (parse("close this tab").text, parse("close this tab").words) == ("", ("tab",))
    assert parse('close "Tab one"').words == () and parse("minimize this").text == ""


def test_corner_buttons_are_clicked(monkeypatch):
    from zerodive import runner as module
    from zerodive.eyes import Control
    r = Runner.__new__(Runner)
    named = lambda name, l, rr: Control(id=1, role="button", name=name, rect=(l, 0, rr, 30))
    controls = [named("Close", 300, 320), named("Minimize", 850, 900), named("Restore", 900, 950), named("Close", 950, 1000)]
    r.eyes = type("E", (), {"scene": lambda self, *a, **k: Scene(None, controls)})()
    monkeypatch.setattr(module, "MAC", False)        # a Mac asks the window itself, see mac.corner
    monkeypatch.setattr(module.desktop, "corner", lambda h, which: None)
    monkeypatch.setattr(module.desktop, "frame_rect", lambda h: (0, 0, 1000, 800))
    monkeypatch.setattr(module.desktop, "root_at", lambda x, y: 7)
    monkeypatch.setattr(module.desktop, "pid_of", lambda h: -1)
    assert [r._corner(7, which) for which in ("minimize", "maximize", "close")] == [(875, 15), (925, 15), (975, 15)]
    assert r._corner(8, "close") is None         # another window covers it


def test_the_service_must_not_end_sentences_itself():
    """Two pieces for one sentence: the second one got lost."""
    from pathlib import Path

    import zerodive.voice
    assert '"vadThreshold": 0' in Path(zerodive.voice.__file__).read_text(encoding="utf-8")
    assert plain("Now, draw!") == "now draw"


# --- from the ear to the agent -----------------------------------------------------------------
def heard_by(draft, exact, busy=False):
    """What the app does with a sentence: (jobs, submitted, sentence)."""
    import queue

    from zerodive.app import App
    app, done = App.__new__(App), []
    app.ui, app.jobs, app.busy, app.waiting = queue.Queue(), queue.Queue(), busy, ""
    app.submit = lambda text, spoken=False, over=False: done.append(text)
    sentence = Sentence(np.zeros(10), draft)
    app.heard(draft, False, sentence)
    app.ui.get(timeout=1)()
    early = list(done)
    sentence.write(0, exact)
    if app.jobs.empty() and not sentence.taken:
        app.ui.get(timeout=2)()
    return app, early, done, sentence


def draft_run(a, draft, arrives, words, seconds=0.0):
    """Run a draft whose exact words are there after `arrives` seconds. The model's first answer takes `seconds`."""
    start, plain_stream, first = time.perf_counter(), a.model.stream, [True]

    def slow(*args, **kwargs):
        if first.pop() if first else False:
            time.sleep(seconds)
        yield from plain_stream(*args, **kwargs)

    def exact():
        time.sleep(max(0, start + arrives - time.perf_counter()))
        return words
    exact.known = lambda: words if time.perf_counter() - start >= arrives else ""
    a.model.stream = slow
    return a.run(draft, exact=exact), time.perf_counter() - start


def test_a_wrong_draft_is_given_up_as_soon_as_the_words_are_there(make):
    a = make('done "Home."\n', 'done "Late."\n')
    out, seconds = draft_run(a, "now draw a hole", 0.1, "Now draw a home.", seconds=1.5)
    assert out.answer == "Home." and seconds < 1.2
    assert "Now draw a home." in a.model.asked[0][0] and "hole" not in a.model.asked[0][0]


def test_a_right_draft_is_kept(make):
    a = make('done "Home."\n')
    out, _ = draft_run(a, "now draw a home", 0.05, "Now draw a home.", seconds=0.3)
    assert out.answer == "Home." and out.calls == 1 and len(a.model.asked) == 1


def test_nothing_runs_before_the_exact_words(make):
    a, ran = make('click "Button 1"\n', 'done "ok"\n', 'done "ok"\n'), []
    a.runner.run = lambda action: ran.append(action.raw) or Result("ok", "fine")
    draft_run(a, "now press the first button here", 0.3, "Now what is this?")
    assert not ran


def test_the_words_can_be_seen_without_taking_them():
    s = Sentence(np.zeros(10), "open")
    assert s.known() == ""
    s.write(0, "Open the")
    assert s.known() == "Open the" and not s.taken and s.go_on() and s.known() == ""


def test_a_request_starts_on_the_draft():
    app, early, done, sentence = heard_by("now draw a hole", "Now draw a home.")
    assert app.jobs.get_nowait() == ("now draw a hole", "", sentence) and app.busy and not done
    app.doing, app._partial, app._add, app._subtitled = "", lambda t: None, lambda *a: done.append(a[1]), lambda *a: False
    assert app._exact(sentence) == "Now draw a home." == app.doing
    app.ui.get(timeout=1)()
    assert done == ["Now draw a home."]


@pytest.mark.parametrize("exact", ["", "Stop.", "New chat."])
def test_a_draft_that_was_no_request(exact):
    app, _, done, sentence = heard_by("you know what", exact)
    assert app._exact(sentence) == ""
    app.ui.get(timeout=1)()
    assert done == [exact]


def test_stop_does_not_wait_and_a_running_task_waits_for_the_exact_words():
    app, early, done, _ = heard_by("Stop.", "Stop.", busy=True)
    assert early == ["Stop."] == done
    app, early, done, _ = heard_by("use the guesses", "Use the guesses from the camp.", busy=True)
    assert not early and done == ["Use the guesses from the camp."] and app.jobs.empty()


# --- the live service alone, with a backup --------------------------------------------------------
class FakeLive:
    """Gives the next prepared text for each piece of speech; None: no answer."""
    model, problem, up = "live", "gone", True

    def __init__(self, *texts):
        self.texts = list(texts)

    begin = lambda self: object()
    result = lambda self, line, seconds=0: self.texts.pop(0) if self.texts else None
    ready = lambda self, seconds=0: self.up
    feed = pause = forget = want = retire = lambda self, *a: None


def test_live_words_are_used_at_once_and_a_pause_does_not_cut(monkeypatch):
    ear, got, log, trouble = ear_with(None, monkeypatch, live=FakeLive("Okay, leave this.", "Close Brave.", "Stop."))
    ear.feed(np.concatenate([LOUD(0.5), QUIET(0.95), LOUD(0.5), QUIET(0.95)]))
    assert len(got) == 1 and got[0].take(0.1) == "Okay, leave this. Close Brave."
    ear.feed(np.concatenate([LOUD(0.5), QUIET(0.95)]))
    assert len(got) == 2 and got[1].take(0.1) == "Stop." and {e["by"] for e in log} == {"live"} and not trouble


def test_the_backup_gets_the_whole_sentence_when_live_fails(monkeypatch):
    lengths = []
    backup = type("B", (), {"model": "backup", "problem": "", "warm": lambda self: None,
                            "__call__": lambda self, sound, names=(), wanted=None: lengths.append(len(sound) / RATE) or "all of it"})()
    ear, got, log, trouble = ear_with(None, monkeypatch, live=FakeLive("Okay,", None), backup=backup)
    ear.feed(np.concatenate([LOUD(0.5), QUIET(0.95), LOUD(0.5), QUIET(0.95)]))
    assert len(got) == 1 and got[0].take(1) == "all of it" and lengths[0] > 1.5 and log[-1]["by"] == "backup" and not trouble
    ear, got, log, trouble = ear_with(None, monkeypatch, live=FakeLive(None))
    ear.feed(np.concatenate([LOUD(0.5), QUIET(0.95)]))
    assert got[0].take(1) == "" and trouble == ["gone"]


def test_a_broken_connection_does_not_lose_the_sentence(monkeypatch):
    ear, got, log, trouble = ear_with(None, monkeypatch, live=FakeLive(None, "Close Brave."))
    ear.feed(np.concatenate([LOUD(0.5), QUIET(0.95)]))
    assert got[0].take(1) == "Close Brave." and log[-1]["by"] == "live" and not trouble


# --- choosing who writes down speech ----------------------------------------------------------------
def answer_with(monkeypatch, *replies):
    """A transcription service that gives these replies: (status, JSON). Returns what it was asked."""
    import httpx
    from zerodive import voice
    asked, left = [], list(replies)

    def handle(request):
        asked.append((str(request.url), request.headers["content-type"].split(";")[0], request.read()))
        code, body = left.pop(0)
        return httpx.Response(code, json=body)
    monkeypatch.setitem(models.CONFIG, "OPENROUTER_API_KEY", "k")
    monkeypatch.setitem(models.CONFIG, "MISTRAL_API_KEY", "m")

    def make_service(spec):
        s = voice.service(spec)
        s.http = httpx.Client(transport=httpx.MockTransport(handle))
        return s
    return make_service, asked


def test_openrouter_gets_json_and_the_others_a_file(monkeypatch):
    make_service, asked = answer_with(monkeypatch, (200, {"text": " Close Brave. "}), (422, {"detail": "language"}), (200, {"text": "Yes."}))
    assert make_service("openrouter:mistralai/voxtral-small-transcribe-3-1")(LOUD(0.3), ["Brave"]) == "Close Brave."
    assert asked[0][0].endswith("openrouter.ai/api/v1/audio/transcriptions") and asked[0][1] == "application/json" and b'"Brave"' in asked[0][2]
    assert make_service("mistral:voxtral-small-transcribe-3-1")(LOUD(0.3), ["Brave"]) == "Yes."     # again, without the language
    assert asked[2][0].startswith("https://api.mistral.ai/v1/audio") and asked[2][1] == "multipart/form-data" and b"RIFF" in asked[2][2]
    assert b"language" in asked[1][2] and b"language" not in asked[2][2]


def test_too_little_credit_is_said_in_plain_words(monkeypatch):
    from zerodive.app import App
    make_service, _ = answer_with(monkeypatch, (402, {"error": {"message": "This request requires at least $0.50 in balance for audio. To increase, visit https://x"}}))
    problem = make_service("openrouter:a/b").check()
    assert App._why(None, problem, "openrouter:a/b") == "your OpenRouter key has too little credit left, and this needs at least $0.50"


def test_a_transcriber_chosen_in_the_window_is_the_only_one_that_hears(monkeypatch):
    from zerodive import voice
    monkeypatch.setattr(voice.Live, "_keep", lambda self: None)
    monkeypatch.setattr(models, "EARS", {})
    monkeypatch.setattr(voice, "EARS", models.EARS)
    for name, value in (("OPENROUTER_API_KEY", "k"), ("MISTRAL_API_KEY", ""), ("ZERODIVE_STT", "openrouter:inworld/x-realtime"),
                        ("ZERODIVE_STT_BACKUP", "openrouter:inworld/x"), ("ZERODIVE_STT_FINAL", "")):
        monkeypatch.setitem(models.CONFIG, name, value)
    found = voice.services()
    assert found["live"].model == "inworld/x-realtime" and found["backup"].model == "inworld/x" and not found["careful"]
    models.EARS["model"] = "openrouter:mistralai/voxtral-small-transcribe-3-1"
    found = voice.services()
    assert found["careful"].model == "mistralai/voxtral-small-transcribe-3-1" and not found["live"] and not found["backup"]
    assert voice.service("mistral:x") is None                      # no key
    assert models.speech_title(models.EARS["model"]) == "Voxtral Small Transcribe 3.1"


def test_without_a_key_this_pc_writes_down_speech(monkeypatch):
    from zerodive import voice
    monkeypatch.setattr(models, "EARS", {})
    monkeypatch.setattr(voice, "EARS", models.EARS)
    for name in ("OPENROUTER_API_KEY", "MISTRAL_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY", "ZERODIVE_STT", "ZERODIVE_STT_BACKUP", "ZERODIVE_STT_FINAL"):
        monkeypatch.setitem(models.CONFIG, name, "")
    assert isinstance(voice.services()["careful"], voice.OnPC) and models.ears() == models.PC_EARS
    monkeypatch.setitem(models.CONFIG, "ZERODIVE_STT", "openrouter:a/b")            # chosen, but its key is missing
    assert not any(voice.services().values()) and models.ears() == "openrouter:a/b"        # this PC never takes over by itself
    assert not any(voice.services("openrouter:a/b").values())                      # trying that one must say so instead
    monkeypatch.setitem(models.CONFIG, "OPENROUTER_API_KEY", "k")
    assert isinstance(voice.services()["careful"], voice.Careful) and models.ears() == "openrouter:a/b"
    models.EARS["model"] = models.PC_EARS                                          # chosen in the window, although there is a key
    found = voice.services()
    assert isinstance(found["careful"], voice.OnPC) and found["live"].pc is found["careful"] and not found["backup"]
    assert models.speech_title(models.ears()) == "TinyASR"


def test_a_saved_choice_of_this_pc_gets_the_new_model(monkeypatch, tmp_path):
    monkeypatch.setattr(models, "EARS", {})
    monkeypatch.setattr(models, "CHOICE", {})
    saved = tmp_path / "window.json"
    saved.write_text('{"ears": {"model": "pc:moonshine-tiny", "title": "Moonshine Tiny"}}')
    models.load_choice(saved)
    assert models.EARS == {"model": models.PC_EARS, "title": "TinyASR"} and models.can_hear(models.ears())


def test_this_pc_starts_afresh_after_a_crash(monkeypatch):
    from zerodive import voice
    ear, loads = voice.OnPC(), []

    def load():
        if not ear._net:
            loads.append(1)
            ear._net = 1
    answers = iter([RuntimeError("trap"), "Go back."])

    def read(sound):
        if isinstance(x := next(answers), Exception):
            raise x
        return x
    monkeypatch.setattr(ear, "_load", load)
    monkeypatch.setattr(ear, "_read", read)
    assert ear(np.zeros(1600, "float32")) is None and "trap" in ear.problem
    assert ear(np.zeros(1600, "float32")) == "Go back." and not ear.problem and len(loads) == 2


class StreamPC:
    """Stands in for the model: every push hears the next prepared events."""
    model, problem, _net = "pc", "", 1

    def __init__(self, *pushes, end=()):
        self.pushes, self.end, self._one, self.freed, self.sessions = list(pushes), list(end), threading.Lock(), 0, 0
        self._do = self.do

    def do(self, name, *_):
        self.freed += name == "session_free"

    def _load(self):
        self._net = 1

    def session(self):
        self.sessions += 1
        return self.sessions

    def push(self, session, sound):
        x = self.pushes.pop(0) if self.pushes else []
        if isinstance(x, Exception):
            raise x
        return x

    def finish(self, session):
        return self.end.pop(0) if self.end else []


def said(kind, *words):
    return {"type": kind, "words" if kind == "commit" else "open": [{"text": w} for w in words]}


def test_words_from_this_pc_grow_while_they_are_spoken():
    from zerodive.voice import LiveOnPC
    pc = StreamPC([said("partial", "Open")], [], [said("commit", "Open"), said("partial", "brave"), {"type": "eou", "p": 0.1}],
                  end=[[said("commit", "Brave", "and...")], [said("commit", "scroll", "down.")]])
    live, seen = LiveOnPC(pc), []
    live.changed = lambda line, text, final: seen.append((text, final))
    line = live.begin()
    for _ in range(3):
        live.feed(line, [LOUD(0.32)])
    live.pause(line)
    live.feed(line, [LOUD(0.1)])              # speaking on after the pause
    live.pause(line)
    assert live.result(line) == "Open Brave and scroll down."
    assert seen == [("Open", False), ("Open brave", False), ("Open Brave and", True), ("Open Brave and scroll down.", True)]
    live.pause(live.begin())
    time.sleep(0.05)
    assert pc.sessions == pc.freed == 2
    live.retire()


def test_a_crash_while_listening_loses_no_sentence():
    from zerodive.voice import LiveOnPC
    pc = StreamPC(RuntimeError("trap"), [said("partial", "Stop")])
    live = LiveOnPC(pc)
    line = live.begin()
    live.feed(line, [LOUD(0.3)])
    live.pause(line)
    assert live.result(line, 1) is None and "trap" in pc.problem and not pc._net        # the exact words come from the whole sound
    line = live.begin()
    live.feed(line, [LOUD(0.3)])
    live.pause(line)
    assert live.result(line, 1) == "Stop"
    live.retire()


def test_a_damaged_speech_model_is_not_used(monkeypatch, tmp_path):
    import contextlib
    from zerodive import voice

    class Answer:
        raise_for_status = lambda self: None
        iter_bytes = lambda self: iter([b"not ", b"the model"])
    monkeypatch.setattr("httpx.stream", lambda *a, **k: contextlib.nullcontext(Answer()))
    monkeypatch.setattr(voice.OnPC, "FOLDER", tmp_path / "speech")
    ear = voice.OnPC()
    assert "damaged" in ear.check() and not ear.here() and not list((tmp_path / "speech").iterdir())


def test_only_models_that_write_down_speech_are_offered(monkeypatch):
    def speech(name, price):
        return {"id": name, "name": "Maker: " + name, "pricing": {"prompt": price, "completion": "0"}, "architecture": {"output_modalities": ["transcription"]}}
    rows = [speech("m/voxtral", "0.0000666667"), speech("inworld/a-realtime", "0"), speech("other/b-realtime", "0"), {"id": "x/chat", "architecture": {"output_modalities": ["text"]}}]
    monkeypatch.setattr(models, "_rows", lambda provider, params=None: rows)
    assert {o.id: o.price for o in models.list_transcribers("openrouter")} == {
        "m/voxtral": "$0.24 per hour of speech", "inworld/a-realtime": "Free \u00b7 words appear while you speak"}
    rows = [{"id": n} for n in ("whisper-1", "gpt-9", "gpt-9-transcribe", "gpt-9-transcribe-diarize", "gpt-realtime-whisper")]
    assert {o.id for o in models.list_transcribers("openai")} == {"whisper-1", "gpt-9-transcribe"}
    rows = [{"id": "gpt-9"}]
    with pytest.raises(models.ModelError):
        models.list_transcribers("openai")


def test_a_retired_ear_still_writes_down_the_last_sentence(monkeypatch):
    slow = type("S", (), {"model": "s", "problem": "", "warm": lambda self: None,
                          "__call__": lambda self, sound, names=(), wanted=None: time.sleep(0.4) or "close brave"})()
    ear, got, log, trouble = ear_with(slow, monkeypatch)
    ear.feed(np.concatenate([LOUD(0.5), QUIET(0.95)]))
    ear.retire()
    assert got[0].take(2) == "close brave" and not trouble


def test_the_realtime_transcribers_are_listed_although_openrouter_files_them_under_text(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setitem(models.CONFIG, "OPENROUTER_API_KEY", "k")
    listed = [{"id": "m/voxtral", "created": 1, "architecture": {"output_modalities": ["transcription"]}}]

    def get(url, **_):
        if url.endswith("/models"):
            return SimpleNamespace(status_code=200, json=lambda: {"data": listed})
        if url.endswith("realtime/endpoints"):
            return SimpleNamespace(status_code=200, json=lambda: {"data": {"name": "Inworld: Realtime STT-1.5", "created": 2, "endpoints": [{}]}})
        return SimpleNamespace(status_code=404, json=lambda: {"error": "gone"})
    monkeypatch.setattr(models.httpx, "get", get)
    assert [(o.id, o.title, o.price) for o in models.list_transcribers("openrouter")] == [
        ("inworld/inworld-stt-1.5-realtime", "Realtime STT-1.5", "words appear while you speak"), ("m/voxtral", "m/voxtral", "")]
