"""The programs that ZeroDive writes for a game: nothing but looking, sums, harmless keys and the mouse gets through, and they are stopped in time."""
import threading
import time

import numpy as np
import pytest

from zerodive.gamer import Book, Gamer, Pad, Played, Shot, controls, is_running, log_of, named_keys, parts_of, play, uses_mouse
from zerodive.program import Program, Refused, TooSlow, Wish
from zerodive.system import MAC

pytestmark = pytest.mark.skipif(MAC, reason="needs OpenCV")
STEP = "def step(t):\n    "


@pytest.mark.parametrize("source", [
    "import os\ndef step(t):\n    pass", STEP + "open('x')\n    import os", STEP + "().__class__", STEP + "img.tofile('x')", STEP + "np.load('x')", STEP + "np.array([1]).dump('x')",
    STEP + "'{0.x}'.format(img)", STEP + "find.__globals__", STEP + "_tick()", "class A:\n    pass\ndef step(t):\n    pass", STEP + "try:\n        pass\n    except Exception:\n        pass",
    STEP + "with x:\n        pass", STEP + "x = 1 << 99999", STEP + "f'{t:99999d}'", "@note\ndef step(t):\n    pass", "x = 1", "", "def step(:", "def step(a, b):\n    pass", STEP + "yield 1",
    STEP + "x = lambda: (yield)", "def step(t, _tick=1):\n    pass", STEP + "global _power", STEP + "img.ctypes", STEP + "np.lib"])
def test_everything_else_is_refused(source):
    with pytest.raises(Refused):
        Program(source)


@pytest.mark.parametrize("body", ["eval('1')", "exec('1')", "open('x')", "getattr(img, 'x')", "vars()", "type(img)", "globals()", "print(1)", "breakpoint()", "input()"])
def test_the_dangerous_names_do_not_exist(body):
    with pytest.raises(Refused, match="do not exist"):
        Program(STEP + body)


@pytest.mark.parametrize("body", ["while True:\n        pass", "x = sum(1 for a in range(4000000) for b in range(4000000))", "f = lambda g: g(g) + g(g)\n    f(f)"])
def test_a_step_that_does_not_end_is_stopped(body):
    with pytest.raises((TooSlow, RecursionError)):
        Program(STEP + body).see(np.zeros((768, 768, 3), np.uint8), 0.0)


@pytest.mark.parametrize("body", ["x = 10 ** 10 ** 10", "x = [0] * 10 ** 10", "x = np.zeros((100000, 100000))", "x = 'a' * 10 ** 9", "x = list(range(10 ** 10))"])
def test_sums_and_lists_cannot_grow_without_end(body):
    with pytest.raises(ValueError):
        Program(STEP + body).see(np.zeros((768, 768, 3), np.uint8), 0.0)


@pytest.mark.parametrize("key", ["esc", "alt", "win", "ctrl", "ctrl+w", "f4", "tab"])
def test_only_harmless_keys(key):
    for verb in ("hold", "tap"):
        with pytest.raises(ValueError):
            Program(STEP + f"{verb}({key!r})").see(np.zeros((768, 768, 3), np.uint8), 0.0)


def test_things_are_found_and_followed():
    p = Program("seen = []\ndef step(t):\n    for b in find((200, 30, 30), name='ball'):\n        seen.append((b.id, b.x, b.vx, b.vy))\n        point(b.x, b.y)")
    for n in range(12):
        img = np.zeros((768, 768, 3), np.uint8)
        img[300:320, 100 + 10 * n:120 + 10 * n] = 200, 30, 30
        wish = p.see(img, n / 24)
    seen = p.space["seen"]
    assert len({s[0] for s in seen}) == 1 and seen[-1][1] == pytest.approx(219.5, abs=1)
    assert seen[-1][2] == pytest.approx(240, rel=0.05) and abs(seen[-1][3]) < 1
    assert wish.mouse[0][0] == "point"


def test_the_mouse_stays_inside():
    w = Program(STEP + "click(-500, 9999)").see(np.zeros((768, 768, 3), np.uint8), 0.0)
    assert w.mouse == [("click", 1, 766)]
    with pytest.raises(ValueError):
        Program(STEP + "point(np.nan, 1)").see(np.zeros((768, 768, 3), np.uint8), 0.0)


class Desk:
    """A place that writes down what is done to it."""

    def __init__(self, pictures=10):
        self.n, self.left, self.did = 0, pictures, []

    def picture(self):
        self.n += 1
        return np.zeros((768, 768, 3), np.uint8), self.n / 24, True

    def over(self): return self.n >= self.left
    def clock(self): return self.n / 24
    def sleep(self, s): pass
    def down(self, k): self.did.append("+" + k)
    def up(self, k): self.did.append("-" + k)
    def move(self, x, y): self.did.append((x, y))
    def press(self, d): self.did.append("press" if d else "release")


def test_keys_are_held_and_let_go():
    d = Desk()
    pad = Pad(d)
    pad.do(Wish(hold=("left",)), 0.0)
    pad.do(Wish(hold=("left", "space")), 0.1)
    pad.do(Wish(taps=[("up", 0.06)]), 0.2)
    pad.release(0.3)
    pad.do(Wish(mouse=[("grab", 5, 5)]), 0.4)
    pad.let_go()
    assert [x for x in d.did if isinstance(x, str)] == ["+left", "+space", *[k for k in d.did if k in ("-left", "-space")], "+up", "-up", "press", "release"]


@pytest.mark.parametrize("source", [STEP + "hold('left')\n    grab(5, 5)\n    if t > 0.2:\n        x = 1 / 0", STEP + "hold('left')\n    grab(5, 5)"])
def test_nothing_stays_down_after_a_round(source):
    d = Desk()
    played = play(Program(source), d)
    assert d.did.count("+left") == d.did.count("-left") == 1 and d.did.count("press") == d.did.count("release") == 1
    assert ("line 5" in played.facts) == ("1 / 0" in source)


def test_the_words_of_a_game_name_its_keys():
    assert named_keys("Move with Up and Down. Fire with Space.") == ["up", "down", "space"]
    assert named_keys("[◀] [▶] [▲] [▼] or WASD fly the UFO.\nHold [Space] over a sheep") == ["up", "down", "left", "right", "space"]
    assert named_keys("Dodge with [A]/[D] or the arrow keys.") == ["up", "down", "left", "right"]
    assert named_keys("Click the piece") == [] and uses_mouse("Click the piece") and not uses_mouse("Hold [Up] for gas")


@pytest.mark.parametrize("words, keys", [
    ("Time left: 1:30", []), ("3 lives left, press Space", ["space"]), ("Moves left: 12\nLevel up!", []), ("Play the one on the left right now", []), ("Count down: 3", []),
    ("Controls: ArrowLeft, ArrowRight, Space, q", ["left", "right", "space", "q"]), ("Press up to jump", ["up"]), ("W, A, S and D steer it", ["w", "a", "s", "d"]),
    ("A boat is yours. Turn it with Q and E", ["q", "e"]), ("The right arrow key moves it, but never press Enter", ["right"]), ("Left/Right: move", ["left", "right"]),
])
def test_words_that_are_no_keys(words, keys):
    assert named_keys(words) == keys


def test_what_the_user_says_about_the_keys_counts_first():
    assert controls("Steer with the left and right arrow keys. The mouse is disabled.", "Time left: 20\nClick to fire, press Space") == (["left", "right"], False)
    assert controls("Play this game", "Jump with Space") == (["space"], False)
    assert controls("Play this, it goes with the mouse", "Time left: 20") == ([], True)


@pytest.mark.parametrize("said, runs", [("The boat game is already running. Win it", True), ("It has already started", True), ("Play this game", False), ("Go running with the fox", False), ("Play on, but don't restart it", True)])
def test_the_user_says_that_it_runs(said, runs):
    assert is_running(said) == runs


class Clock:
    now = 0.0

    def __call__(self):
        self.now += 1e-5
        return self.now

    def sleep(self, seconds):
        self.now += max(seconds, 0.004)
        time.sleep(0.0005)


RIDE = """
def step(t):
    apples = [a for a in find((220, 60, 50), near=40, least=60, name="apple") if a.y < H - 60]
    basket = find((214, 160, 70), near=30, least=300, name="basket")
    if apples and basket:
        goal = max(apples, key=lambda a: a.y)
        if abs(goal.x - basket[0].x) > 14:
            hold("right" if goal.x > basket[0].x else "left")
"""


def running(tmp_path, ask, goal=3, said=None):
    from bench.running_game import Orchard
    clock, told = Clock(), []
    place = Orchard(2, clock, clock.sleep)
    place.GOAL = goal
    g = Gamer(Book("orchard", tmp_path), place, ask, told.append)
    g.hint = place.SAID if said is None else said
    return place, g, told


def test_a_running_round_is_played_soon_and_without_a_rest_to_watch(tmp_path):
    asked = []

    def ask(system, text, images, think, check=None):
        asked.append((think, check is not None, "RUNNING ALREADY" in system))
        return '{"won": true, "progress": 100, "why": "ok"}' if check is None else f"RULES: catch\nPLAN: go there\n```python{RIDE}```"
    place, g, told = running(tmp_path, ask)
    rounds = g.learn(3)
    assert len(rounds) == 1 and rounds[0].won and place.score == 3      # the user asked for this round and no other
    assert asked[0] == (False, True, True)                              # quickly, and beside the game
    assert {k for _, k in place.pressed} == {"left", "right"} and place.pressed[0][0] < 1.5 and not place.keys
    assert g.book.source and (tmp_path / "orchard.game.json").exists()


def test_a_better_program_takes_over_while_the_round_goes_on(tmp_path):
    answers = ["def step(t):\n    note('waits')", RIDE]

    def ask(system, text, images, think, check=None):
        if check is None:
            return '{"won": true, "progress": 100, "why": "ok"}'
        return f"CHANGE: now it moves\n```python\n{answers.pop(0) if len(answers) > 1 else answers[0]}\n```"
    place, g, told = running(tmp_path, ask, goal=12)
    rounds = g.learn(1)
    assert place.score == 12 and g.book.source.strip() == RIDE.strip()
    assert any("waits" in w for _, w in rounds[0].log) and sum("now it moves" in w for w in told) >= 2


def test_a_round_that_ends_before_there_is_a_program(tmp_path):
    left = threading.Event()

    def ask(system, text, images, think, check=None):
        try:
            while True:
                check()
                time.sleep(0.002)
        except Exception:
            left.set()
            raise
    place, g, _ = running(tmp_path, ask)
    place.SECONDS = 20.0
    rounds = g.learn(3)
    assert len(rounds) == 1 and not g.book.source and not place.keys
    assert left.wait(3)                                                 # and nobody goes on asking


def test_a_broken_program_gives_way_to_the_next_one(tmp_path):
    answers = ["n = 0\ndef step(t):\n    global n\n    n += 1\n    if n > 40:\n        x = [][1]", RIDE]

    def ask(system, text, images, think, check=None):
        if check is None:
            return '{"won": true, "progress": 100, "why": "ok"}'
        return f"PLAN: go\n```python\n{answers.pop(0) if len(answers) > 1 else answers[0]}\n```"
    place, g, _ = running(tmp_path, ask, goal=12)
    assert g.learn(1)[0].won and place.score == 12


def test_a_reply_is_taken_apart():
    said, code = parts_of("RULES: jump over it\nand win\nPLAN: jump\n```python\ndef step(t):\n    pass\n```\nThat is all.")
    assert said == {"rules": "jump over it and win", "plan": "jump"} and code == "def step(t):\n    pass"


def test_a_long_log_is_shortened():
    p = Played(log=[(n / 10, f"n{n}") for n in range(1000)])
    lines = log_of(p, 60).splitlines()
    assert len(lines) == 60 and lines[0].endswith("n0") and lines[-1].endswith("n999")


def _film():
    from zerodive.gamer import Shot
    out = []
    for n in range(8):
        img = np.zeros((200, 200, 3), np.uint8)
        img[50:70, 20 + 10 * n:40 + 10 * n] = (255, 0, 0)
        out.append(Shot(n * 0.1, img))
    return out


SEES = "def step(t):\n    for o in find((255, 0, 0), name='ball')[:1]:\n        click(o.x, o.y)\n        note('ball', o.x)\n"


def test_a_rehearsal_shows_what_was_found():
    from zerodive.gamer import rehearse, sheet
    shots, log = rehearse(SEES, (200, 200), _film())
    assert len(shots) == 8 and log
    assert shots[2].marks[0] == ("ball", 40, 50, 60, 70) and shots[2].marks[1][0] == "mouse"
    assert "click" in shots[2].doing
    assert (sheet(shots, marked=True) != sheet(shots)).any()


def test_the_check_takes_a_better_program_and_keeps_the_old_one_otherwise(tmp_path):
    from zerodive.gamer import Book, Gamer
    asked = []

    def gamer(reply):
        def ask(system, text, images, think):
            asked.append(images)
            return reply
        g = Gamer(Book("ball", tmp_path), None, ask, lambda *_: None)
        g.size, g.first = (200, 200), _film()
        return g
    better = SEES.replace("[:1]", "[:2]")
    assert gamer(f"RULES: click it\n```python\n{better}```").check(SEES, "")[1] == better.rstrip()
    assert asked[0][0][1]                                  # it was shown the pictures
    assert gamer("```python\nimport os\n```").check(SEES, "") == ({}, SEES)


def test_the_first_use_of_an_array_function_works_in_a_new_process():
    import subprocess
    import sys
    code = ("import numpy as np\nfrom zerodive.program import Program\n"
            "p = Program('def step(t):\\n    m = mask((0, 0, 0))\\n    note(m.any(axis=0).sum(), m.mean())')\n"
            "p.see(np.zeros((20, 20, 3), np.uint8), 0.0)\nprint(p.log)")
    assert "20" in subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout


class _Keys:
    def __init__(self):
        self.done = []

    def down(self, key):
        self.done.append(("down", key))

    def up(self, key):
        self.done.append(("up", key))


def test_a_key_is_not_let_go_and_held_again_within_one_picture():
    place = _Keys()
    pad = Pad(place)
    pad.do(Wish(hold=("up",)), 0.0)
    pad.do(Wish(), 0.10)
    pad.do(Wish(hold=("up",)), 0.12)                       # too soon: the game would miss it
    assert place.done == [("down", "up"), ("up", "up")]
    pad.do(Wish(hold=("up",)), 0.16)
    assert place.done[-1] == ("down", "up") and pad.held == {"up"}


def test_a_tap_that_turns_into_a_hold_keeps_the_key_down():
    place = _Keys()
    pad = Pad(place)
    pad.do(Wish(taps=[("up", 0.05)]), 0.0)
    pad.do(Wish(hold=("up",)), 0.06)
    assert place.done == [("down", "up")] and pad.held == {"up"}
    pad.do(Wish(), 0.20)
    assert place.done == [("down", "up"), ("up", "up")]


class _Film(_Keys):
    """A place with a picture every 0.04 s, that never waits."""

    def __init__(self, many):
        super().__init__()
        self.n, self.many = -1, many

    def over(self):
        return self.n + 1 >= self.many

    def picture(self):
        self.n += 1
        return np.zeros((20, 20, 3), np.uint8), self.n * 0.04, True


def _slow_at(monkeypatch, steps):
    calls = []

    def see(self, img, t):
        calls.append(t)
        if len(calls) in steps:
            raise TooSlow("a step took too long")
        return Wish(hold=("up",))
    monkeypatch.setattr(Program, "see", see)
    return calls


def test_one_slow_step_does_not_end_the_round(monkeypatch):
    calls, place = _slow_at(monkeypatch, {10}), _Film(40)
    played = play(Program("def step(t):\n    pass", (20, 20)), place)
    assert not played.problem and len(calls) == 40 and "too long" in played.facts
    assert place.done == [("down", "up"), ("up", "up")]      # the key stayed down meanwhile


def test_a_program_that_is_always_slow_is_stopped(monkeypatch):
    calls = _slow_at(monkeypatch, set(range(1, 99)))
    assert "too long" in play(Program("def step(t):\n    pass", (20, 20)), _Film(60)).problem and len(calls) == 9


def test_a_stop_ends_a_running_game_at_the_next_picture_and_lets_go_of_the_keys():
    import threading
    import time

    from zerodive.hands import Hands, Stopped
    hands = Hands(watch_user=False)
    held, begun, ended = set(), threading.Event(), []

    class Place:
        over = staticmethod(lambda: False)
        down, up = staticmethod(lambda key: (held.add(key), begun.set())), staticmethod(held.discard)
        move = press = staticmethod(lambda *a: None)
        sleep, clock = staticmethod(hands.sleep), staticmethod(time.perf_counter)

        def picture(self):
            hands.check()
            time.sleep(0.01)
            return np.zeros((768, 768, 3), np.uint8), time.perf_counter(), True

    def run():
        try:
            play(Program(STEP + "hold('right')"), Place())
        except Stopped:
            ended.append(time.perf_counter())

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert begun.wait(5) and held == {"right"}
    asked = time.perf_counter()
    hands.stop("you said stop")
    thread.join(5)
    assert ended and ended[0] - asked < 0.5 and not held
