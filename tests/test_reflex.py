"""Looking right before and right after a click by sight, and the quick work that needs no model: on a pretend screen that moves in real time."""
import time
from types import SimpleNamespace

import numpy as np
import pytest

from test_goal import control, make  # noqa: F401 - make is a fixture
from zerodive import reflex
from zerodive.reflex import find_way, solve_tiles
from zerodive.eyes import Scene
from zerodive.result import Miss, Result, Unseen
from zerodive.runner import Runner, View
from zerodive.script import BadLine, parse
from zerodive.shapes import ink, moved_to, shapes
from zerodive.system import MAC

RED, BLUE, GREEN, DARK, PALE = (217, 32, 32), (28, 95, 212), (90, 143, 90), (11, 93, 30), (232, 238, 232)
RECT = (100, 50, 900, 650)


def blank(colour=(255, 255, 255)):
    return np.full((RECT[3] - RECT[1], RECT[2] - RECT[0], 3), colour, np.uint8)


def disc(img, x, y, r, colour):
    ys, xs = np.ogrid[:img.shape[0], :img.shape[1]]
    img[(xs - x) ** 2 + (ys - y) ** 2 <= r * r] = colour


class World:
    """The pixels in the window, painted anew each time they are asked for, and what a click or a key does."""

    def __init__(self, paint):
        self.paint, self.clicks, self.keys, self.shown = paint, [], [], None

    def crop(self, rect):
        l, t, r, b = max(rect[0], RECT[0]), max(rect[1], RECT[1]), min(rect[2], RECT[2]), min(rect[3], RECT[3])
        return self.paint()[t - RECT[1]:b - RECT[1], l - RECT[0]:r - RECT[0]], (l, t, r, b)

    def thumb(self, rect):
        return self.crop(rect)[0][::3, ::3].astype(np.int16)


@pytest.fixture
def play(monkeypatch):
    monkeypatch.setattr("zerodive.runner.Apps._load", lambda self: self._ready.set())
    monkeypatch.setattr(reflex.desktop, "foreground", lambda: 1)
    monkeypatch.setattr(reflex.desktop, "frame_rect", lambda hwnd: RECT)
    monkeypatch.setattr(Runner, "_ready", lambda self: None)
    monkeypatch.setattr(Runner, "_clickable", lambda self, c, scene: c.center)
    window = SimpleNamespace(hwnd=1, title="Game", exe="chrome.exe", pid=7, rect=RECT, cls="x")

    def build(paint, controls=(), click=None, key=None):
        world = World(paint)
        controls = list(controls)
        eyes = SimpleNamespace(scene=lambda *a, **k: Scene(window, list(controls)), screen=world)

        def press(k):
            world.keys.append(k)
            if key:
                key(k)

        def hit(x, y, *_):
            world.clicks.append((x, y))
            if click:
                click(x - RECT[0], y - RECT[1])
        hands = SimpleNamespace(sent=0, meddled=False, sleep=time.sleep, click=hit, press=press, glide=lambda *a: None, move=lambda *a: None, regain=lambda: None)
        r = Runner(eyes, hands)
        r.world, r.controls = world, controls
        return r
    return build


# --- things that are only painted ---------------------------------------------------------------

def test_moving_pointer_allows_observation_but_input_waits(play, monkeypatch):
    runner = play(lambda: np.zeros((600, 800, 3), np.uint8))
    waits = []
    runner.hands.give_way = lambda: waits.append(True)
    runner.hands.check = lambda: None
    runner.eyes.whole = lambda hwnd, *limits: [control(1, "button", "Hello")]
    monkeypatch.setattr(reflex.desktop, "pid_of", lambda hwnd: 7)
    runner.watch.start()
    assert runner.look().window.hwnd == 1
    assert runner.run(parse("read")).status == "ok"
    assert not waits
    runner.do_press = lambda action: Result("ok", "pressed")
    runner.run(parse("press enter"))
    assert waits == [True]


def test_question_observes_current_window_during_drag(play):
    runner = play(lambda: np.zeros((600, 800, 3), np.uint8))
    runner.watch.start()
    runner.answering = runner.hands.meddled = True
    runner.hands.regain = lambda: pytest.fail("observation waited for the user")
    runner.hands.give_way = lambda: pytest.fail("observation waited for the user")
    focus = []
    runner.hands.go_back_to = focus.append
    assert runner.look().window.hwnd == 1
    assert focus == [0]


def test_shapes_have_a_colour_and_a_form():
    img = blank()
    disc(img, 200, 100, 32, BLUE)
    img[300:360, 500:560] = RED
    img[500:503, 10:700] = RED               # a line is no thing
    found = shapes(img, (100, 50))
    assert [s.name for s in found] == ["blue circle", "red box"]
    assert abs(found[0].middle[0] - 300) < 4 and abs(found[0].middle[1] - 150) < 4
    assert [s.name for s in shapes(img, only="red")] == ["red box"]


def test_the_colour_of_letters():
    img = np.full((40, 100, 3), 255, np.uint8)
    img[10:30, 20:30] = BLUE
    assert ink(img) == "blue"
    img[10:30, 20:30] = (30, 30, 30)
    assert ink(img) == ""


def test_painted_things_are_on_the_list_with_their_letter(play):
    img = blank()
    disc(img, 200, 100, 32, BLUE)
    disc(img, 400, 100, 32, BLUE)
    r = play(lambda: img, [control(1, "text", "A", (290, 140, 310, 160))])
    scene = r.eyes.scene()
    r._add_painted(scene)
    assert [(c.id, c.role, c.name) for c in scene.controls[1:]] == [(2, "shape", "blue circle with A"), (3, "shape", "blue circle")]
    assert abs(r._shape_named("blue circle with A")[0].center[0] - 300) < 4
    with pytest.raises(Miss, match="2 things"):
        r._shape_named("blue circle")
    assert abs(r._shape_named("blue circle", near=(500, 150))[0].center[0] - 500) < 4


# --- before the click ---------------------------------------------------------------------------
def test_a_place_is_compared_with_the_picture_right_before_the_click(play):
    then = blank()
    disc(then, 200, 100, 14, BLUE)
    then[96:104, 190:196] = RED
    now = then.copy()
    r = play(lambda: now)
    r.view = View(RECT, (800, 600), "px", image=then)
    assert r._aim(300, 150) == (300, 150)            # still as it was
    now[:] = 255
    with pytest.raises(Unseen, match="nothing was clicked"):
        r._aim(300, 150)                             # gone
    if not MAC:
        now[150:250, 300:400] = then[50:150, 150:250]
        assert r._aim(300, 150) == (450, 250)        # it has moved: follow it


def test_a_screen_that_never_stands_still_does_not_block_clicks_for_ever(play):
    r = play(lambda: np.random.default_rng().integers(0, 255, blank().shape, np.uint8))
    r.view = View(RECT, (800, 600), "px", image=blank())
    for _ in range(2):
        with pytest.raises(Unseen):
            r._aim(300, 150)
    assert r._aim(300, 150) == (300, 150)


def test_the_check_costs_almost_nothing():
    img = np.random.default_rng(1).integers(0, 255, (1080, 1920, 3), np.uint8)
    start = time.perf_counter()
    for _ in range(20):
        assert moved_to(img, img, (900, 500)) == (900, 500)
    assert (time.perf_counter() - start) / 20 < 0.02


# --- after the click ----------------------------------------------------------------------------
def test_after_a_click_by_sight_the_model_looks_before_it_goes_on(make):  # noqa: F811
    a = make("look\n", "click 500,400\nclick \"Button 2\"\n", 'done "Clicked."\n', 'done "Clicked."\n')
    did = []
    a.runner.run = lambda action: did.append(action.raw) or Result("ok", "fine", after="picture" if action.target.point else "")
    a.run("click the cat")
    assert did == ["click 500,400"]
    assert a.model.asked[2][1] and "right after that" in a.model.asked[2][0]


def test_clicks_that_need_no_eyes_are_not_slowed_down(make):  # noqa: F811
    a = make('click "Button 1"\nclick "Button 2"\nclick "Button 3"\nexpect "x"\ndone "ok"\n')
    assert a.run("click three buttons").calls == 1


def test_a_clicked_place_asks_for_a_picture_and_a_named_button_does_not(play, monkeypatch):
    img = blank()
    disc(img, 200, 100, 32, BLUE)
    r = play(lambda: img, [control(1, "button", "Save", (600, 400, 700, 430))])
    monkeypatch.setattr(r, "_react", lambda *a, **k: (a[2](), Result("ok", "fine"))[1])
    r.view, r.seen = View(RECT, (800, 600), "px", image=img), r.eyes.scene()
    assert r.do_click(parse("click 200,100")).after == "picture"
    assert r.do_click(parse('click "Save"')).after == ""
    assert r.do_click(parse('click "blue circle"')).after == "list"
    assert r.world.clicks == [(300, 150), (650, 415), r.world.clicks[2]]
    monkeypatch.setattr(r, "_react", lambda *a, **k: (a[2](), Result("ok", "fine"))[1])
    many = r.do_click(parse("click 200,100 210,110 220,120"))        # in a hurry: no look in between
    assert many.after == "" and len(r.world.clicks) == 6


# --- quicker than a model -----------------------------------------------------------------------
def test_it_catches_a_ball_that_moves(play):
    ball = SimpleNamespace(x=100.0, y=100.0, vx=200.0, vy=150.0, t=time.perf_counter(), hits=0, missed=0)

    def where():
        now = time.perf_counter()
        x, y = ball.x + ball.vx * (now - ball.t), ball.y + ball.vy * (now - ball.t)
        return min(max(x, 30), 770), min(max(y, 30), 570)

    def paint():
        img = blank()
        disc(img, *where(), 29, BLUE)
        return img

    def click(x, y):
        bx, by = where()
        if (x - bx) ** 2 + (y - by) ** 2 <= 29 ** 2:
            ball.hits += 1
            ball.x, ball.y, ball.t = [(600, 100), (100, 450), (400, 300), (150, 120)][ball.hits % 4] + (time.perf_counter(),)
        else:
            ball.missed += 1
    r = play(paint, click=click)
    result = r.do_catch(parse("catch blue ball 5"))
    assert result.status == "ok" and ball.hits == 5 and ball.missed <= 1, (result, ball)


def test_it_catches_only_its_colour_and_ends_by_itself(play, monkeypatch):
    monkeypatch.setattr(Runner, "IDLE", 0.6)
    plan, start, hit = [(0.1, BLUE, 100), (0.5, RED, 300), (0.9, BLUE, 500), (1.3, RED, 200)], time.perf_counter(), set()

    def shown():
        now = time.perf_counter() - start
        return [(n, c, x) for n, (t, c, x) in enumerate(plan) if t <= now < t + 0.35 and n not in hit]

    def paint():
        img = blank()
        for _, colour, x in shown():
            disc(img, x, 200, 37, colour)
        return img
    r = play(paint, click=lambda x, y: hit.update(n for n, _, at in shown() if abs(at - x) < 37))
    result = r.do_catch(parse("catch blue"))
    assert hit == {0, 2} and len(r.world.clicks) == 2 and "caught 2" in result.note


def test_it_gives_up_on_a_thing_that_does_nothing(play, monkeypatch):
    monkeypatch.setattr(Runner, "IDLE", 0.3)
    img = blank()
    disc(img, 200, 200, 30, RED)
    r = play(lambda: img)
    assert r.do_catch(parse("catch red 5")).status == "fail" and len(r.world.clicks) == 1


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_it_steers_a_snake(play):
    wide, high, cell = 11, 8, 50
    s = SimpleNamespace(body=[(3, 3), (2, 3)], way=(1, 0), on=False, looks=0, eaten=0, dead=0, apple=(8, 6))
    apples = [(1, 1), (9, 2), (5, 5), (0, 7), (10, 0)]

    def step():
        """One cell further with every eighth look, so that a slow computer has as many looks for each as a quick one."""
        s.looks += 1
        if s.on and s.looks % 8 == 0:
            q = s.body[0][0] + s.way[0], s.body[0][1] + s.way[1]
            if not (0 <= q[0] < wide and 0 <= q[1] < high) or q in s.body:
                s.dead, s.on, s.body, s.way = s.dead + 1, False, [(3, 3), (2, 3)], (1, 0)
                return
            s.body.insert(0, q)
            if q == s.apple:
                s.eaten += 1
                s.apple = next(a for a in apples[s.eaten % 5:] + apples if a not in s.body)
            else:
                s.body.pop()

    def paint():
        step()
        img = blank()
        img[40:40 + high * cell, 60:60 + wide * cell] = PALE
        for n, (x, y) in enumerate(s.body):
            img[40 + y * cell:88 + y * cell, 60 + x * cell:108 + x * cell] = GREEN if n else DARK
        disc(img, 84 + s.apple[0] * cell, 64 + s.apple[1] * cell, 24, RED)
        return img

    def key(k):
        d = reflex.ARROWS[k]
        if d != (-s.way[0], -s.way[1]):
            if not s.on:
                s.looks = 0
            s.way, s.on = d, True
    r = play(paint, key=key)
    result = r.do_steer(parse("steer green -> red 5"))
    assert result.status == "ok" and s.eaten == 5 and s.dead == 0, (result, s)


def test_it_writes_down_what_lit_up(play):
    order, start = [RED, BLUE, RED, GREEN], time.perf_counter()

    def paint():
        img, now = blank(), time.perf_counter() - start - 0.3
        n = int(now / 0.4)
        if 0 <= now and n < 4 and now % 0.4 < 0.28:
            img[200:380, 300:480] = order[n]
        return img
    result = play(paint).do_watch(parse("watch 10"))
    said = [line.split(": ")[1].split(" ")[0] for line in result.tell.splitlines()[1:]]
    assert said == ["red", "blue", "red", "green"] and time.perf_counter() - start < 5


def test_it_puts_cards_in_order(play):
    order, rows = [94, 12, 55, 30], [100, 170, 240, 310]
    cards = {v: control(n, "text", str(v), (300, 0, 700, 58), key=(v,)) for n, v in enumerate(order, 1)}

    def draw():
        for i, v in enumerate(order):
            cards[v].rect = (300, rows[i], 700, rows[i] + 58)
    draw()
    r = play(blank, cards.values())

    def drag(x1, y1, x2, y2):
        v = next(v for v, c in cards.items() if c.rect[1] <= y1 < c.rect[3])
        to = min(range(4), key=lambda i: abs(rows[i] + 29 - y2))
        order.remove(v)
        order.insert(to, v)
        draw()
    r.hands.drag, r.seen = drag, r.eyes.scene()
    assert r.do_arrange(parse("arrange #2 #4 #3 #1")).status == "ok" and order == [12, 30, 55, 94]


def test_it_solves_a_sliding_puzzle(play):
    board = list("12345-786")
    names = lambda: [control(int(n), "button", n, (200 + i % 3 * 100, 100 + i // 3 * 100, 290 + i % 3 * 100, 190 + i // 3 * 100)) for i, n in enumerate(board) if n != "-"]
    r = play(blank, names())

    def click(x, y):
        i, gap = (y + RECT[1] - 100) // 100 * 3 + (x + RECT[0] - 200) // 100, board.index("-")
        assert abs(i - gap) in (1, 3)
        board[i], board[gap] = board[gap], board[i]
        r.controls[:] = names()
    r.hands.click = lambda x, y: click(x - RECT[0], y - RECT[1])
    result = r.do_slide(parse("slide 1 2 3 4 5 6 7 8 -"))
    assert result.status == "ok" and "".join(board) == "12345678-", result


def test_sliding_puzzles_that_have_no_solution_are_told():
    want = tuple("12345678-")
    assert solve_tiles(tuple("21345678-"), want, 3) is None
    start = tuple("8672543-1")
    moves, board = solve_tiles(start, want, 3), list(start)
    for name in moves:
        i, gap = board.index(name), board.index("-")
        board[i], board[gap] = "-", name
    assert tuple(board) == want


def test_what_a_card_showed_is_remembered(play):
    card = control(1, "button", "?", (200, 100, 300, 200))
    r = play(blank, [card])
    was = control(1, "button", "?", (200, 100, 300, 200))
    card.name = "falcon"
    r._turns(was)
    card.name = "?"
    scene = r.eyes.scene()
    r._add_showed(scene)
    assert scene.controls[0].state == 'showed "falcon"'


@pytest.mark.parametrize("painted, by_place, matched", [(False, False, False), (True, False, False), (False, True, False), (False, False, True)])
def test_it_plays_the_memory_game(play, painted, by_place, matched):
    faces = [0, 1, 2, 3, 2, 0, 3, 1]
    up, done, close = [], {1, 6 + 1} if matched else set(), [0.0]

    def tidy():
        if len(up) == 2 and time.perf_counter() > close[0]:
            up.clear()

    def name(i):
        return "?" if painted or i not in up and i not in done else "abcd"[faces[i]]

    def refresh():
        tidy()
        return [control(i + 1, "button", name(i), (200 + i % 4 * 100, 100 + i // 4 * 100, 290 + i % 4 * 100, 190 + i // 4 * 100)) for i in range(8)]

    def paint():
        tidy()
        img = blank()
        for i in range(8):
            x, y = 145 + i % 4 * 100, 95 + i // 4 * 100
            img[y - 45:y + 45, x - 45:x + 45] = PALE
            if painted and (i in up or i in done):
                disc(img, x, y, 12 + 5 * faces[i], (RED, BLUE, RED, GREEN)[faces[i]])
        return img
    turned = []

    def click(x, y):
        tidy()
        i = (y + RECT[1] - 100) // 100 * 4 + (x + RECT[0] - 200) // 100
        if len(up) == 2 or i in up or i in done:
            return
        turned.append(i)
        up.append(i)
        if len(up) == 2:
            if faces[up[0]] == faces[up[1]]:
                done.update(up)
                up.clear()
            else:
                close[0] = time.perf_counter() + 0.8
    r = play(paint, refresh(), click=click)
    window = r.eyes.scene().window
    r.eyes.scene = lambda *a, **k: Scene(window, refresh())
    r.seen = r.eyes.scene()
    if by_place:
        r.view = View(RECT, (800, 600), "px", image=paint())
    result = r.do_pairs(parse("pairs " + " ".join(f"{145 + n % 4 * 100},{95 + n // 4 * 100}" if by_place else f"#{n + 1}" for n in range(8))))
    assert result.status == "ok" and len(done) == 8 and len(turned) <= 14, (result, turned)


def test_it_finds_its_way_along_any_curve():
    for seed in range(6):
        rng = np.random.default_rng(seed)
        xs = np.linspace(40, 760, 200)
        ys = 300 + 130 * np.sin(xs / rng.uniform(50, 90) + rng.uniform(0, 6)) + 60 * np.sin(xs / 37 + rng.uniform(0, 6))
        img = blank((120, 120, 120))
        for x, y in zip(xs, ys):
            disc(img, x, y, 24, (250, 250, 250))
        disc(img, xs[0], ys[0], 11, BLUE)
        disc(img, xs[-1], ys[-1], 12, GREEN)
        way = find_way(img, (int(xs[0]), int(ys[0])), (int(xs[-1]), int(ys[-1])))
        assert way, seed
        for (x1, y1), (x2, y2) in zip(way, way[1:]):
            for part in np.linspace(0, 1, 30):
                x, y = x1 + (x2 - x1) * part, y1 + (y2 - y1) * part
                assert np.hypot(xs - x, ys - y).min() < 20, (seed, x, y)


def test_there_is_no_way_through_a_wall():
    img = blank()
    img[:, 398:401] = 0
    disc(img, 100, 300, 14, BLUE)
    disc(img, 700, 300, 14, GREEN)
    assert find_way(img, (100, 300), (700, 300)) is None
    img[500:560, 398:401] = 255
    assert max(y for _, y in find_way(img, (100, 300), (700, 300))) > 500


def test_it_says_which_cards_are_alike(play):
    cards = [control(n, "button", "?", (n * 100, 100, n * 100 + 90, 200)) for n in range(1, 5)]
    r = play(blank, cards)
    r._showed = {cards[0].rect: ("?", "falcon"), cards[1].rect: ("?", "river"), cards[2].rect: ("?", "falcon")}
    r._add_showed(r.eyes.scene())
    assert r.twins == '#1 and #3 both showed "falcon". Not turned over yet: #4'


def test_the_same_place_is_not_clicked_again_when_something_else_is_there(play, monkeypatch):
    here = [control(1, "text", "Q", (200, 100, 260, 160))]
    r = play(blank, here, click=lambda x, y: r.controls.__setitem__(slice(None), [control(9, "text", "O", (200, 100, 260, 160))]))
    r.seen = r.eyes.scene()
    result = r.do_click(parse("click #1 #1 #1"))
    assert len(r.world.clicks) == 1 and "something else" in result.note


# --- the words for it ---------------------------------------------------------------------------
def test_the_new_words():
    a = parse("catch the red circles 12")
    assert (a.verb, a.text, a.amount) == ("catch", "red", 12)
    assert parse("click red circle").target.name == "red circle"
    assert parse('hold "Record" 2.5').amount == 2500
    assert parse('set "Town" "Oslo"').text == "Oslo" and parse("set #5 37").text == "37" and parse("set #3 on").text == "on"
    a = parse("drag 10,20 -> 90,20 -> 90,80 -> #4")
    assert [t.point for t in a.more] == [(90, 20), (90, 80)] and a.target2.id == 4
    assert parse("click 10,20 30,40").more[0].point == (30, 40)
    for bad in ("catch something", "steer green", "hold", "set #4"):
        with pytest.raises(BadLine):
            parse(bad)


def test_an_orange_dot_is_still_a_place_on_a_map():
    assert parse("click orange dot 370,605").target.role == "dot"


@pytest.mark.parametrize("line", ["click #1", "click #1 #2", "click #2 #1"])
def test_it_does_not_close_the_window_it_works_in(play, line):
    l, t, r, _ = RECT
    r_ = play(blank, [control(1, "button", "Close", (r - 46, t, r, t + 32)), control(2, "button", "Next", (l + 200, t + 200, l + 280, t + 240))])
    r_.seen = r_.eyes.scene()
    r_.task = "Do what each page asks"
    with pytest.raises(Miss, match="closes the whole window"):
        r_.do_click(parse(line))
    assert not r_.world.clicks
    r_.task = "Close this window"
    r_.do_click(parse("click #1"))
    assert r_.world.clicks


# --- any other game ----------------------------------------------------------------------------------

@pytest.mark.skipif(MAC, reason="playing any game works on Windows only")
@pytest.mark.parametrize("source,amount,asks,rounds", [("saved", 0, False, 3), ("", 0, True, 3), ("saved", 5, True, 5), ("", 99, True, 8)])
def test_a_game_it_knows_is_played_without_asking_the_model(play, monkeypatch, source, amount, asks, rounds):
    from contextlib import nullcontext

    from zerodive import gamer, stage
    seen = {}

    class Learner:
        def __init__(self, book, stage, ask, tell):
            seen["ask"] = ask

        def learn(self, rounds, enough):
            seen["rounds"] = rounds
            return [SimpleNamespace(won=True, progress=100, problem="", seconds=9.0, why="")]

    monkeypatch.setattr(stage, "Stage", lambda *a: SimpleNamespace(game="Test Game", why=""))
    monkeypatch.setattr(gamer, "Book", lambda game: SimpleNamespace(source=source, size=None, sharp=False))
    monkeypatch.setattr(gamer, "Gamer", Learner)
    monkeypatch.setattr(reflex.desktop, "running_games", lambda: [])
    r = play(lambda: blank())
    r.hands.playing = lambda x, y: nullcontext()
    r.thinker = lambda: "the model"
    got = r.do_play(SimpleNamespace(amount=amount))
    assert got.status == ("ok" if asks else "weak") and "Test Game" in got.note
    assert seen == {"ask": "the model" if asks else None, "rounds": rounds}
