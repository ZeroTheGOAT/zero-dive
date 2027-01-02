"""Learning a game by playing it: the blocks refuse everything else, a skill plays, and only what scores better is kept."""
import copy
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("cv2", reason="needs OpenCV", exc_type=ImportError)          # a Mac has none, and the games below are drawn with it
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
from pretend_games import Catch, Jump, Pop
from zerodive.blocks import Bad, check, find, palette, shrink
from zerodive.learn import IMPROVE, SCORE, STUDY, Book, Learner, Refused, as_json, play
from zerodive.system import MAC

pytestmark = pytest.mark.skipif(MAC, reason="needs OpenCV")

RED, BLUE = {"colour": [220, 50, 40], "least": [15, 30]}, {"colour": [40, 90, 220], "least": [15, 30]}
JUMP = {"kind": "rules", "goal": "jump over the blocks", "length": 14, "things": {"block": RED, "me": BLUE},
        "rules": [{"name": "jump", "when": [{"arrives": "block", "x": 150, "within": 0.1}], "do": {"tap": "space"}, "rest": 0.2}],
        "start": [{"tap": "space"}], "over": {"still": 1}}
CATCH = {"kind": "rules", "length": 60, "things": {"lemon": {"colour": [250, 220, 40], "least": [15, 30]}, "stone": {"colour": [150, 150, 160], "near": 20, "least": [15, 30]},
                                                  "basket": {"colour": [60, 210, 90], "least": [60, 10]}},
         "rules": [{"name": "to the lemon", "when": [{"see": "lemon"}], "do": {"steer": "basket", "to": "lemon", "keys": ["left", "right"], "slack": 25}}],
         "start": [{"tap": "space"}], "over": {"still": 1}}
POP = {"kind": "rules", "length": 60, "things": {"good": {"colour": [250, 140, 30], "least": [30, 50]}},
       "rules": [{"name": "pop", "when": [{"see": "good"}], "do": {"click": "good", "lead": 0.0}, "rest": 0.05}], "start": [{"tap": "space"}], "over": {"still": 1}}


@pytest.mark.parametrize("change", [
    lambda s: s["rules"][0].update(do={"tap": "esc"}), lambda s: s["rules"][0].update(do={"tap": "alt+f4"}), lambda s: s["rules"][0].update(do={"tap": "win"}),
    lambda s: s["rules"][0].update(do={"run": "format c:"}), lambda s: s.update(code="import os"), lambda s: s["rules"][0].update(when=[{"see": "ghost"}]),
    lambda s: s.update(rules=[]), lambda s: s.update(length=99999), lambda s: s["things"]["block"].update(area=[0, 0, 4000, 10]), lambda s: s.update(start=[{"open": "notepad"}]),
    lambda s: s["rules"][0].update(do={"tap": "space", "click": "block"}), lambda s: s.update(kind="python")])
def test_only_the_blocks_are_allowed(change):
    bad = copy.deepcopy(JUMP)
    check(bad)
    change(bad)
    with pytest.raises(Bad):
        check(bad)


def test_aim_trainers_use_the_skill_that_is_there():
    assert check({"kind": "aim", "colour": "cyan", "mode": "track"})["mode"] == "track"
    for wrong in ({"mode": "spray"}, {"colour": "cyan; open notepad"}):
        with pytest.raises(Bad):
            check({"kind": "aim", **wrong})


def test_the_real_colours_and_places_are_measured():
    g = Jump()
    g.begin()
    g.sleep(1.3)
    img = g.draw()
    red = next(p for p in palette(img) if p["colour"][0] > 200 and p["colour"][1] < 80)
    assert red["colour"] == [220, 50, 40]
    spot = find(shrink(img), check(JUMP)["things"]["block"])[0]
    assert red["box"][0] <= spot.x <= red["box"][2] and red["box"][1] <= spot.y <= red["box"][3]


@pytest.mark.parametrize("game, skill, least", [(Jump, JUMP, 7), (Catch, CATCH, 20), (Pop, POP, 30)])
def test_a_skill_plays_and_lets_go_of_every_key(game, skill, least):
    g = game()
    r = play(check(skill), g)
    assert g.points >= least and not g.keys and g.starts == 1
    assert g.state == "over" or r.seconds > 13
    assert len(r.film) >= 4 and "Rules acted" in r.facts


class ShortJump(Jump):
    """It is won after 10 seconds."""
    def go(self):
        super().go()
        if self.state == "play" and self.t - self.since > 10:
            self.end()


class Teacher:
    """Stands in for the AI model: it reads the true score, and has these skills in store."""

    def __init__(self, game, *skills, study=None):
        self.game, self.skills, self.study, self.asked = game, list(skills), study or {}, []

    def __call__(self, system, text, image):
        assert image and len(image) > 1000
        self.asked.append((system, text))
        if system == SCORE:
            return json.dumps({"score": self.game.points})
        skill = self.skills.pop(0) if len(self.skills) > 1 else self.skills[0]
        if isinstance(skill, str):
            return skill
        more = {"rules": "jump", "score": "top left", "better": "higher", **self.study} if system == STUDY else {"lost": "too late", "change": "earlier"}
        return "Here it is:\n" + json.dumps({**more, "skill": skill}) + "\nDone."


def late(within):
    s = copy.deepcopy(JUMP)
    s["rules"][0]["when"][0]["within"] = within
    return s


def test_it_keeps_what_is_better_goes_back_from_what_is_worse_and_remembers(tmp_path):
    g = ShortJump()
    t = Teacher(g, late(0.0), late(0.1), late(0.9))      # hopeless, good, far too early
    book = Book("Cube run", tmp_path)
    Learner(book, g, t, lambda w: None).learn(9)
    assert [h["result"].split(": ")[-1] for h in book.history][:2] == ["kept", "dropped"]
    assert {**book.skill, "length": 14} == late(0.1) and book.skill["length"] >= 14 and book.best > 5 and book.rounds == 9
    assert "too early" not in t.asked[-1][1] and "dropped" in next(x for s, x in reversed(t.asked) if s == IMPROVE)      # it is told what did not help
    again = Book("cube RUN", tmp_path)                   # the next day
    assert again.skill == book.skill and again.best == book.best
    t2 = Teacher(g, late(0.9))
    Learner(again, g, t2, lambda w: None).learn(1)
    assert not any(s == STUDY for s, _ in t2.asked) and again.rounds == 10        # it starts from what it knows
    assert (tmp_path / ".gitignore").read_text() == "*\n"


def test_a_broken_answer_is_sent_back_and_nothing_online_is_played(tmp_path):
    g = Jump()
    t = Teacher(g, "sorry", {"kind": "python"}, late(0.1))
    Learner(Book("a", tmp_path), g, t, lambda w: None).learn(1)
    assert g.starts == 1 and "could not be used" in t.asked[2][1]
    g = Jump()
    with pytest.raises(Refused):
        Learner(Book("b", tmp_path), g, Teacher(g, JUMP, study={"online": True}), lambda w: None).learn(3)
    assert g.starts == 0
    with pytest.raises(Bad):
        Learner(Book("c", tmp_path), g, Teacher(g, "no"), lambda w: None).learn(3)


def test_a_saved_skill_that_was_tampered_with_is_not_played(tmp_path):
    g = Jump()
    Learner(Book("a", tmp_path), g, Teacher(g, late(0.1)), lambda w: None).learn(1)
    f = tmp_path / "a.json"
    f.write_text(f.read_text().replace('"tap": "space"', '"tap": "alt+f4"'))
    with pytest.raises(Bad):
        Book("a", tmp_path)


def test_keys_are_let_go_when_it_is_stopped():
    class Stop(Exception):
        pass
    g = Catch()
    real = g.picture

    def picture():
        if g.t > 3 and g.keys:
            raise Stop
        return real()
    g.picture = picture
    with pytest.raises(Stop):
        play(check(CATCH), g)
    assert not g.keys


def test_a_lucky_round_is_no_progress_and_a_busy_model_no_end(tmp_path):
    from zerodive.models import ModelError
    book = Book("x", tmp_path)
    book.about, book.scores = {"better": "higher"}, [30.0, 42.0]
    learner = Learner(book, None, None, lambda w: None)
    assert not learner.beats([41.0, 33.0, 40.0], 10)     # 38 against 36, while each varies by 6
    assert not learner.beats([60.0], 10)                 # one round says too little
    assert learner.beats([52.0, 55.0, 50.0], 10) and not learner.beats([10.0, 12.0], 10)
    book.about["better"] = "lower"
    assert learner.beats([10.0, 12.0], 10)
    answers = [ModelError("timed out", 504), "fine"]

    def ask(*_):
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got
    learner.ask = ask
    assert learner._asked("", "", "") == "fine"
    answers[:] = [ModelError("no credit", 402), "fine"]
    with pytest.raises(ModelError):
        learner._asked("", "", "")


def test_nothing_is_pressed_or_clicked_outside_the_game(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from zerodive.hands import Stopped
    from zerodive.learn import Window
    from zerodive.system import keys
    did, front, on_top = [], [5], [5]
    quick = SimpleNamespace(move=lambda x, y: did.append((x, y)) or True, press=lambda down: did.append(down))

    @contextmanager
    def playing(x, y):
        yield quick
    w = Window.__new__(Window)
    w.desktop = SimpleNamespace(foreground=lambda: front[0], root_at=lambda x, y: on_top[0], cursor=lambda: (150, 260))
    w.hands = SimpleNamespace(check=lambda: None, playing=playing, _send=did.append, _own_key=0)
    w.hwnd, w.rect, w.codes, w.Stopped = 5, (100, 200, 1100, 700), {}, Stopped
    monkeypatch.setattr(keys, "key", lambda code, up=False: ("key", code, up))
    monkeypatch.setattr(keys, "post", lambda *e: did.extend(e))
    w.click(500, 500)
    assert did == [(600, 450), True, False]
    did.clear()
    w.move(1000, None)                                   # only sideways, and not over the edge
    assert did == [(1099, 260)]
    did.clear()
    w.down("space"), w.up("space")
    assert [e[2] for e in did] == [False, True]
    did.clear()
    on_top[0] = 9                                        # another window lies there
    w.click(500, 500)
    front[0] = 9                                         # the user went to another program
    for act in (lambda: w.click(500, 500), lambda: w.down("space"), lambda: w.move(1, 1)):
        with pytest.raises(Stopped):
            act()
    assert not did


def test_a_round_that_was_cut_off_is_not_counted_twice(tmp_path):
    g = Catch()                                          # 40 s, and the skill says 12
    said, short = [], {**CATCH, "length": 12}
    Learner(Book("x", tmp_path), g, Teacher(g, short), said.append).learn(2)
    assert g.starts == 2 and g.state == "over"           # each round was a game of its own, played to its end
    book = Book("x", tmp_path)
    assert "still alive" in "".join(said) and book.skill["length"] >= 24 and not book.scores


def test_a_better_version_that_outlives_the_time_plays_on_and_is_kept(tmp_path):
    g, short = ShortJump(), lambda s: {**s, "length": 6}
    book = Book("x", tmp_path)
    Learner(book, g, Teacher(g, short(late(0.0)), short(late(0.1))), lambda w: None).learn(6)
    assert book.history[0]["result"].endswith("kept") and book.skill["length"] >= 12 and book.best > 5


def test_no_key_is_pressed_once_the_round_is_over():
    g = ShortJump()
    for skill in (late(0.3), late(0.1), {**late(0.3), "over": {"still": 1, "when": [{"see": "block", "in": [100, 700, 110, 900]}]}}):
        g.state, starts = "menu", g.starts
        play(check(skill), g)
        assert g.starts == starts + 1 and g.state == "over"


def test_json_is_found_in_a_talkative_reply():
    assert as_json('Sure!\n```json\n{"score": 12}\n``` {"x": 1}') == {"score": 12}
    with pytest.raises(Bad):
        as_json("no idea")
