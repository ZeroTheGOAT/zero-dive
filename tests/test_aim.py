"""Aim trainers: a pretend 3D game with a sensitivity and a delay that the code is not told, played without a model."""
from collections import deque
from math import atan2, cos, hypot, pi, radians, sin, tan
from types import SimpleNamespace

import numpy as np
import pytest

from test_goal import make  # noqa: F401 - make is a fixture
from test_reflex import RECT, play  # noqa: F401 - play is a fixture
from zerodive import aim, reflex
from zerodive.aim import Aimer, Blob, Lens, Look, Scenery, arrival, blobs, figures, fit, heads, lit, lit_balls, look_of, pick, playfield, recolour, see, roams, set_colour, stays, tiny, trainer
from zerodive.script import BadLine, parse
from zerodive.system import MAC

W, H = 1920, 1080


class Game:
    """Targets on a wall in front of the player, at 120 pictures a second."""

    def __init__(self, sens, spots, size=0.05, fov=103, late=0.035, kind="shoot", mover=None, tilt=0.0, seed=3):
        self.t, self.sens, self.size, self.late, self.kind, self.mover, self.opens = 100.0, sens, size, late, kind, mover, 0
        self.far = W / 2 / tan(radians(fov) / 2)
        self.yaw, self.pitch, self.down = 0.0, tilt, False
        self.views = deque([(0.0, 0.0, tilt)], maxlen=400)
        self.rng, self.dead = np.random.default_rng(seed), deque(maxlen=50)
        self.spots = [self.new() for _ in range(spots)]
        self.hits = self.shots = 0
        self.on = self.total = 0

    def new(self):
        return [float(self.rng.uniform(-0.45, 0.45)), float(self.rng.uniform(-0.25, 0.25)), self.t, None]

    def where(self, s, t):
        return self.mover(t, s) if self.mover else (s[0], s[1])

    def turn(self, dx, dy):
        self.yaw += dx * self.sens
        self.pitch -= dy * self.sens
        self.views.append((self.t, self.yaw, self.pitch))

    def aimed(self):
        return next((s for s in self.spots if hypot((self.where(s, self.t)[0] - self.yaw + pi) % (2 * pi) - pi, self.where(s, self.t)[1] - self.pitch) < self.size), None)

    def press(self, down):
        self.down = down
        if down and self.kind == "shoot" and self.t >= self.opens:
            self.shots += 1
            s = self.aimed()
            if s:
                self.hits += 1
                s[3] = self.t
                self.dead.append(s)
                self.spots.remove(s)
                self.spots.append(self.new())

    def sleep(self, seconds):
        self.t += seconds

    def look(self):
        """What the screen shows now: the world as it was a moment ago."""
        t = self.t - self.late
        _, yaw, pitch = next(v for v in reversed(self.views) if v[0] <= t)
        out = []
        for s in [*self.spots, *self.dead]:
            if s[2] > t or s[3] is not None and s[3] < t:
                continue
            a, b = self.where(s, t)
            x, y, z = sin(a - yaw) * cos(b), sin(b), cos(a - yaw) * cos(b)
            up, ahead = y * cos(pitch) - z * sin(pitch), z * cos(pitch) + y * sin(pitch)
            if ahead > 0.1 and abs(px := self.far * x / ahead) < W / 2 and abs(py := -self.far * up / ahead) < H / 2:
                r = self.size * self.far / ahead
                out.append(Blob(px, py, 2 * r, 2 * r))
        return out

    def run(self, seconds, mode="auto", lens=None, glass=()):
        aimer = Aimer((W, H), self, mode, lens, clock=lambda: self.t)
        end = self.t + seconds
        while self.t < end:
            self.t += 1 / 120
            aimer.frame(self.t, self.look() + list(glass))
            if self.kind == "track" and self.t > end - seconds + 3:
                self.total += 1
                self.on += self.down and self.aimed() is not None
        return aimer


@pytest.mark.parametrize("sens", (0.0003, 0.0012, 0.004))
@pytest.mark.parametrize("late", (0.02, 0.05))
def test_still_targets_at_any_sensitivity(sens, late):
    g = Game(sens, 3, late=late)
    a = g.run(20)
    assert g.hits > 100 and g.hits / g.shots > 0.93
    assert abs(a.lens.turn / sens - 1) < 0.05


@pytest.mark.parametrize("fov, tilt", ((80, 0.0), (103, -0.15), (103, 0.15), (120, 0.0)))
def test_other_fields_of_view_and_a_view_that_starts_tilted(fov, tilt):
    g = Game(0.001, 3, fov=fov, tilt=tilt)
    g.run(20)
    assert g.hits > 90 and g.hits / g.shots > 0.85


@pytest.mark.parametrize("spots", (1, 3))
def test_the_first_click_starts_a_countdown_in_which_no_shot_counts(spots):
    g = Game(0.001, spots)
    g.opens = g.t + 5
    a = g.run(25)
    assert not a.follows and g.hits > 80 and g.hits / g.shots > 0.85


def test_small_targets_one_at_a_time():
    g = Game(0.0008, 1, size=0.012)
    g.run(20)
    assert g.hits > 50 and g.hits / g.shots > 0.85


def test_moving_targets_are_led():
    g = Game(0.001, 4, size=0.035, mover=lambda t, s: (s[0] + 0.12 * sin(1.7 * t + 9 * s[0]), s[1] + 0.05 * sin(2.3 * t)))
    g.run(20)
    assert g.hits > 60 and g.hits / g.shots > 0.75


def test_a_target_that_never_dies_is_followed():
    strafe = lambda t, s: (0.35 * abs((t * 0.55) % 2 - 1) - 0.17, 0.02)
    g = Game(0.001, 1, size=0.04, kind="track", mover=strafe)
    a = g.run(20)
    assert a.follows and g.on / g.total > 0.8
    g = Game(0.001, 1, size=0.04, kind="track", mover=strafe)
    g.run(20, "track")
    assert g.on / g.total > 0.85


def test_what_is_painted_on_the_glass_is_left_alone():
    g = Game(0.001, 3)
    a = g.run(20, glass=[Blob(420, 380, 60, 60)])
    assert g.hits > 90 and g.hits / g.shots > 0.8 and a.fixed


def test_the_lens_turns_a_place_into_counts_and_back():
    lens = Lens(0.001, 760, 0.1)
    x, y = lens.counts(lens.place(300, -120, (50, 20)))
    assert lens.place(0, 0, (x, y)) == pytest.approx(lens.place(300, -120, (50, 20)))


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_solid_things_are_targets_and_the_logo_is_not():
    img = np.full((H, W, 3), (20, 24, 34), np.uint8)
    ys, xs = np.ogrid[:H, :W]
    far = lambda x, y: np.hypot(xs - x, ys - y)
    img[far(700, 500) < 30] = (0, 245, 250)
    img[far(700, 500) < 3] = (0, 0, 0)                                      # the crosshair on it
    img[(far(1200, 300) < 40) & (far(1200, 300) > 34)] = (0, 245, 250)      # a ring
    img[900:910, 300:700] = (0, 245, 250)                                   # a line
    found = blobs(img, "cyan")
    assert len(found) == 1 and abs(found[0].x + 260) < 1 and abs(found[0].y + 40) < 1
    assert not blobs(img, "red") and pick(img) == pick(img, "red") and pick(img)[:2] == ("cyan", 165)
    img[far(1000, 560) < 24] = (30, 40, 120)                                # a sphere in the shade
    img[far(700, 500) < 30] = (20, 24, 34)
    assert pick(img, "cyan")[:2] == ("blue", 90) and len(blobs(img, "blue", dark=90)) == 1


def test_the_line():
    a = parse("aim cyan 60")
    assert (a.verb, a.text, a.amount, a.words) == ("aim", "cyan", 60, ("auto",))
    assert parse("aim track the red target").words == ("track",)
    assert parse("aim shoot cyan").words == ("shoot",)
    assert parse("aim").text == "" and parse("aim track").words == ("track",)
    with pytest.raises(BadLine):
        parse("aim fast")


def test_only_aim_trainers_are_played(play, monkeypatch):  # noqa: F811
    assert trainer(SimpleNamespace(exe="AimLab_tb.exe")) and not trainer(SimpleNamespace(exe="cs2.exe")) and not trainer(None)
    r = play(lambda: np.zeros((RECT[3] - RECT[1], RECT[2] - RECT[0], 3), np.uint8))
    result = r.do_aim(parse("aim cyan"))
    assert result.status == "fail" and "aim trainer" in result.note and reflex.trainer is trainer


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_each_round_logs_its_setting_and_stops_aiming_when_the_pointer_returns(play, monkeypatch):
    import cv2
    from contextlib import nullcontext

    g = Game(0.0012, 1)
    frames, logs = [], []

    def paint():
        frames.append(g.t)
        img = np.full((600, 800, 3), 140, np.uint8)
        cv2.circle(img, (355, 250), 22, colour, -1)
        return img

    r = play(paint)
    r.eyes.scene().window.exe = "aimlab_tb.exe"
    r.hands.check, r.hands.sleep = lambda: None, g.sleep
    r.hands.playing = lambda *args: nullcontext(g)
    r._over, r.on_rhythm = lambda *args: [], lambda **entry: logs.append(entry)
    monkeypatch.setattr(reflex, "time", SimpleNamespace(perf_counter=lambda: g.t))
    monkeypatch.setattr(reflex, "set_colour", lambda window: look_of(colour))
    monkeypatch.setattr(reflex.desktop, "pointer_hidden", lambda: not frames)
    for colour in ((0, 0, 0), (255, 233, 0)):
        g.t += 5
        frames.clear()
        r.world.count, r.world.captured = 1, g.t
        r.do_aim(parse("aim"))
        assert len(frames) == 1
        assert logs[-1]["setting_rgb"] == colour
        assert logs[-1]["colour"].colour == look_of(colour).colour
        assert "pointer is back" in logs[-1]["ended"]


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_a_target_that_becomes_a_ring_of_another_colour_is_still_seen():
    import cv2
    img = np.zeros((1080, 1920, 3), np.uint8)
    cv2.circle(img, (1000, 560), 27, (0, 255, 0), 10)
    cv2.circle(img, (960, 540), 2, (255, 0, 0), -1)
    cv2.circle(img, (700, 500), 24, (0, 255, 255), 2)                       # what is left of a target that was hit
    assert not blobs(img, "red") and not blobs(img, "cyan")
    assert recolour(img, "red")[:2] == ("green", 165)
    (ring,) = blobs(img, "green")
    assert abs(ring.x - 40) < 1.5 and abs(ring.y - 20) < 1.5


def test_a_target_that_flickers_while_it_changes_its_colour_is_not_gone():
    g = Game(0.0006, 1, size=0.04, kind="track", mover=lambda t, s: (0.35 * abs((t * 0.55) % 2 - 1) - 0.17, 0.02))
    look = g.look

    def flicker():                               # hidden for 0.06 s, twice a second, as after every hit
        return [] if g.t % 0.5 < 0.06 else look()
    g.look = flicker
    a = g.run(20)
    assert a.follows and a.kills <= 1 and g.on / g.total > 0.75
    assert abs(a.lens.far / g.far - 1) < 0.2


def test_it_looks_behind_the_gun():
    g = Game(0.001, 1)
    look = g.look
    g.look = lambda: [b for b in look() if not (110 < b.x < 330 and b.y > 60)]
    g.run(30)
    assert g.hits > 60 and g.hits / g.shots > 0.8


def test_it_turns_around_for_what_is_behind_the_player():
    g = Game(0.001, 1)
    side = [0.0]

    def new():                                   # in front, then behind, and so on
        side[0] = 3.0 - side[0]
        return [side[0] + float(g.rng.uniform(-0.3, 0.3)), float(g.rng.uniform(-0.1, 0.1)), g.t, None]
    a = Aimer((W, H), g, "auto", None, clock=lambda: g.t)
    end = g.t + 40
    while g.t < end:
        g.t += 1 / 120
        a.frame(g.t, g.look())
        g.new = new
    assert g.hits > 12


def test_stars_beside_the_targets_are_left_alone():
    g = Game(0.00066, 1, size=0.06)
    side, stars = [True], [[1.6, 0.5, 0, None], [-1.7, 0.45, 0, None], [2.8, 0.4, 0, None]]

    def new():                                   # in the middle, then far to one side
        side[0] = not side[0]
        return [0.0 if side[0] else float(g.rng.choice([-1.4, 1.4])), 0.0, g.t, None]
    look, targets = g.look, None

    def sky():
        real, g.spots, size, g.size = look(), stars, g.size, 0.004
        real += look()
        g.spots, g.size = targets, size
        return real
    a = Aimer((W, H), g, "auto", None, clock=lambda: g.t)
    end = g.t + 30
    g.spots, g.new = [[0.0, 0.1, g.t, None]], new
    while g.t < end:
        g.t += 1 / 120
        targets = g.spots
        a.frame(g.t, sky())
    assert g.hits > 35 and g.hits / g.shots > 0.85


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_a_sign_of_nearly_the_same_colour_is_told_from_the_targets():
    import cv2
    img = np.full((1080, 1920, 3), 90, np.uint8)
    img[500:530, 900:930] = (10, 170, 240)                                  # a lamp on a house
    for x in (700, 1200):                                                   # figures: a body and a small head
        cv2.rectangle(img, (x - 18, 560), (x + 18, 640), (20, 255, 255), -1)
        cv2.circle(img, (x, 552), 11, (20, 255, 255), -1)
    figures = pick(img)
    assert figures.colour == "cyan" and len(see(img, figures)) == 2
    assert pick(img, skip=[figures]) is None
    img[100:200, 100:200] = (115, 225, 225)                                 # a speck of sky: the same hue, but pale
    assert len(see(img, figures)) == 2 and len(blobs(img, "cyan")) > 2
    assert Look("cyan", 165, 99).like(Look("blue", 90, 100)) and Look("red", 165, 179).like(Look("red", 165, 1))


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_two_figures_that_overlap_are_hit_in_a_body_and_not_between():
    import cv2
    img = np.zeros((1080, 1920, 3), np.uint8)
    cv2.circle(img, (900, 500), 30, (0, 255, 255), -1)
    cv2.circle(img, (940, 530), 30, (0, 255, 255), -1)
    (b,) = blobs(img, "cyan")
    x, y = b.x + 960, b.y + 540
    assert min(np.hypot(x - 900, y - 500), np.hypot(x - 940, y - 530)) < 15


def test_the_lens_is_measured_from_what_stands_still_when_a_few_run_about():
    lens, rng, pairs = Lens(0.00065, 800, 0.0), np.random.default_rng(1), []
    views = [(0, 0), (200, 0), (-150, 0), (0, 150), (0, -150), (180, 80)]
    for one, two in zip(views, views[1:]):
        for n in range(6):
            at = float(rng.uniform(-0.4, 0.4)), float(rng.uniform(-0.2, 0.2))
            then = (at[0] + (0.12 if n % 2 else -0.1), at[1]) if n > 3 else at

            def pixel(place, view):              # the other way round, by search
                x = y = 0.0
                for _ in range(40):
                    got = lens.place(x, y, view)
                    x, y = x + 700 * (place[0] - got[0]), y - 700 * (place[1] - got[1])
                return x, y
            pairs.append((one, pixel(at, one), two, pixel(then, two), 0.12))
    got, off = fit(pairs, 763.7)
    assert abs(got.turn / lens.turn - 1) < 0.03 and off < 2e-3


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_the_lens_is_measured_from_the_walls_when_the_only_target_runs_about():
    """Lightningtrack: one target that strafes and jumps. Measured by it, the sensitivity came out a third too low."""
    import cv2
    from zerodive.aim import Scenery
    rng = np.random.default_rng(5)
    wall = cv2.GaussianBlur(cv2.resize(rng.integers(20, 160, (90, 160, 3), np.uint8), (3200, 1800), interpolation=cv2.INTER_NEAREST), (0, 0), 2)

    class Walls(Game):
        def picture(self):
            _, yaw, pitch = next(v for v in reversed(self.views) if v[0] <= self.t - self.late)
            K, back = np.array([[self.far, 0, W / 2], [0, self.far, H / 2], [0, 0, 1.0]]), np.array([[1500.0, 0, 1600], [0, 1500.0, 900], [0, 0, 1]])
            a, b = cv2.Rodrigues(np.array([0, yaw, 0]))[0], cv2.Rodrigues(np.array([pitch, 0, 0]))[0]
            img = cv2.warpPerspective(wall, back @ a @ b @ np.linalg.inv(K), (W, H), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            img[600:, 1000:1400] = wall[:480, :400]          # the gun goes along with the view
            return img

    run = lambda t, s: (0.45 * sin(2.1 * t) + 0.1 * sin(5.3 * t), 0.05 + 0.12 * abs(sin(3 * t)))
    for walls in (True, False):
        g = Walls(0.00066, 1, size=0.03, kind="track", mover=run)
        a = Aimer((W, H), g, clock=lambda: g.t)
        for _ in range(600):
            if a.lens:
                break
            g.t += 1 / 60
            a.scene = Scenery(g.picture()) if walls else None
            a.frame(g.t, g.look())
        off = abs(a.lens.turn / 0.00066 - 1) if a.lens else 1
        assert off < 0.03 if walls else off > 0.05


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_a_target_near_the_edge_is_found_when_the_middle_is_empty():
    img = np.full((H, W, 3), (90, 90, 92), np.uint8)
    img[440:510, 1715:1745] = (30, 240, 250)
    assert pick(img).colour == "cyan"
    img[500:580, 940:975] = (250, 30, 30)
    assert pick(img).colour == "red"


def test_the_button_is_held_on_a_runner_and_tapped_when_one_hit_is_enough():
    def played(kind, mover):
        g = Game(0.00066, 1, size=0.03, kind=kind, mover=mover)
        a = Aimer((W, H), g, lens=Lens(0.00066, W / 2 / tan(radians(103) / 2)), clock=lambda: g.t)
        a.sure, down = True, []
        for n in range(1200):
            g.t += 1 / 60
            a.frame(g.t, g.look() if n < 1100 else [])
            down.append(g.down)
            if kind == "track" and 300 < n < 1100:
                g.total, g.on = g.total + 1, g.on + (g.down and g.aimed() is not None)
        return g, a, down
    g, a, down = played("track", lambda t, s: (0.45 * sin(2.1 * t) + 0.1 * sin(5.3 * t), 0.05 + 0.12 * abs(sin(3 * t))))
    assert a.follows and sum(down[300:1100]) > 700 and g.on / g.total > 0.6
    assert not any(down[1112:])                      # nothing is under the aim any more
    g, a, down = played("shoot", None)
    assert not a.follows and g.hits > 80 and g.hits / g.shots > 0.9 and not any(down)


def _shape(kind, r):
    if kind == "disc":
        return [(r * cos(a), r * sin(a)) for a in np.linspace(0, 2 * pi, 40)]
    if kind == "star":
        return [((1.25 if n % 2 == 0 else 0.55) * r * sin(n * pi / 5), -(1.25 if n % 2 == 0 else 0.55) * r * cos(n * pi / 5)) for n in range(10)]
    if kind == "cross":
        a = r / 3
        return [(-a, -r), (a, -r), (a, -a), (r, -a), (r, a), (a, a), (a, r), (-a, r), (-a, a), (-r, a), (-r, -a), (-a, -a)]
    return {"square": [(-r, -r), (r, -r), (r, r), (-r, r)], "triangle": [(0, -r), (r, r), (-r, r)]}[kind]


def _room(kind, colour, wall=(150, 152, 155)):
    """A room with a cyan sign, brown grass, a dark gun and a pattern on the wall, with three targets."""
    import cv2
    img = np.full((H, W, 3), wall, np.uint8)
    img[::60], img[:, ::60] = np.array(wall) - 12, np.array(wall) - 12
    img[90:130, 300:1500] = (20, 190, 195)
    img[700:760, 100:700] = (84, 66, 22)
    cv2.fillPoly(img, [np.int32([(1250, 620), (1500, 700), (1700, 1080), (1350, 1080)])], (28, 30, 36))
    spots = [(850, 480), (1050, 430), (700, 560)]
    for x, y in spots:
        cv2.fillPoly(img, [np.int32(np.array(_shape(kind, 26)) + (x, y))], colour, cv2.LINE_AA)
    return img, spots


@pytest.mark.skipif(MAC, reason="needs OpenCV")
@pytest.mark.parametrize("kind", ("disc", "square", "triangle", "star", "cross"))
@pytest.mark.parametrize("colour", ((0, 0, 0), (255, 255, 255), (90, 90, 90), (255, 180, 200), (255, 234, 0), (255, 0, 0), (0, 0, 90), (160, 0, 255), (0, 255, 255)))
def test_targets_of_any_colour_and_shape_are_found_with_and_without_the_settings(kind, colour):
    img, spots = _room(kind, colour)
    for look in (pick(img, want=look_of(colour), any_=2), pick(img, any_=1)):
        found = see(img, look)
        assert len(found) == 3
        for x, y in spots:
            assert min(hypot(b.x + W / 2 - x, b.y + H / 2 - y) for b in found) < 12      # in a triangle it aims below the middle


@pytest.mark.skipif(MAC, reason="needs OpenCV")
@pytest.mark.parametrize("wall, colour", (((120, 125, 130), (134, 139, 144)), ((20, 170, 180), (20, 190, 200)), ((26, 26, 28), (0, 0, 0))))
@pytest.mark.parametrize("kind", ("disc", "star"))
def test_targets_of_nearly_the_colour_of_the_wall_are_found(wall, colour, kind):
    img, spots = _room(kind, colour, wall)
    for look in (pick(img, want=look_of(colour), any_=2), pick(img, any_=2)):
        assert all(min(hypot(b.x + W / 2 - x, b.y + H / 2 - y) for b in see(img, look)) < 9 for x, y in spots)


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_what_is_new_or_moves_is_the_target_and_not_what_stands_there():
    import cv2
    before = np.full((H, W, 3), (150, 152, 155), np.uint8)
    for x in (800, 900, 1000):
        cv2.circle(before, (x, 500), 25, (60, 60, 60), -1, cv2.LINE_AA)
    img = before.copy()
    cv2.circle(img, (1100, 640), 25, (230, 230, 230), -1, cv2.LINE_AA)
    assert pick(img, any_=2).colour == "grey" and pick(img, any_=2, before=before).colour == "white"


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_the_colour_is_read_from_the_settings_of_the_game(tmp_path):
    aimlab, file = SimpleNamespace(exe="AimLab_tb.exe"), tmp_path / "1F" / "WindowsPlayer_PlayerSettingsData.json"
    assert set_colour(aimlab, tmp_path) is None
    file.parent.mkdir()
    for text, name in (('{"r":1.0,"g":0.9176470637321472,"b":0.0,"a":1.0}', "yellow"), ('{"r":0.0,"g":0.0,"b":0.0,"a":1.0}', "black"), ('{"r":255.0,"g":0.0,"b":0.0,"a":255.0}', "red")):
        file.write_text('{"x":1,"target":{"TargetColor":' + text + ',"TargetSkinType":10},"missTarget":{"TargetColor":{"r":0.0,"g":255.0,"b":0.0,"a":1.0}}}')
        assert set_colour(aimlab, tmp_path).colour == name
    assert set_colour(SimpleNamespace(exe="FPSAimTrainer.exe"), tmp_path) is None
    file.write_text('{"target":{"TargetColor":{"r":"?"}}}')
    assert set_colour(aimlab, tmp_path) is None


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_guest_and_account_colours_are_read_again_between_rounds(tmp_path):
    import os
    aimlab = SimpleNamespace(exe="aimlab_tb.exe")
    users = tmp_path / "Users"
    name = "WindowsPlayer_PlayerSettingsData.json"
    guest, account = tmp_path / "UserDefault" / name, users / "1F" / name
    guest.parent.mkdir()
    guest.write_text('{"target":{"TargetColor":{"r":255,"g":233,"b":0}}}')
    assert set_colour(aimlab, users).rgb == (255, 233, 0)
    account.parent.mkdir(parents=True)
    account.write_text('{"target":{"TargetColor":{"r":0,"g":0,"b":0}}}')
    os.utime(account, (100, 100))
    assert set_colour(aimlab, users).rgb == (255, 233, 0)
    os.utime(guest, (50, 50))
    assert set_colour(aimlab, users).rgb == (0, 0, 0)
    guest.write_text('{"target":{"TargetColor":{"r":0,"g":1,"b":1}}}')
    assert set_colour(aimlab, users).rgb == (0, 255, 255)


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_black_shaded_disc_and_no_target_beside_a_bobbing_gun():
    import cv2
    want = look_of((0, 0, 0))
    for shift in (-12, 12):
        img = np.full((H, W, 3), 115, np.uint8)
        cv2.circle(img, (840, 61), 18, (0, 0, 0), -1)
        cv2.rectangle(img, (1100 + shift, 660), (1210 + shift, 735), (26, 26, 26), -1)
        empty = playfield(img, True, [])
        assert pick(empty, want=want, any_=2) is None
        assert not see(empty, want._replace(form=2))
        assert img[700, 1150, 0] == 26
        for y in range(-40, 41):
            width = int((40 ** 2 - y ** 2) ** 0.5)
            img[405 + y, 920 - width:921 + width] = round(25 - 0.31 * y)
        field = playfield(img, True, [])
        look = pick(field, want=want, any_=2)
        assert look.form == 0
        ball, = see(field, look)
        assert abs(ball.x + 40) < 2 and abs(ball.y + 135) < 2 and ball.high > 76


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_cyan_sign_replaces_a_disc_in_the_hue_mask_without_changing_the_count():
    import cv2
    img = np.full((H, W, 3), 90, np.uint8)
    cyan = (0, 250, 250)
    img[200:270, 400:590] = (0, 190, 190)
    img[445:535, 1000:1580] = (0, 190, 190)
    for x in (750, 900, 1150):
        cv2.circle(img, (x, 490), 27, cyan, -1, cv2.LINE_AA)
    look = pick(img, want=look_of(cyan), any_=2)
    assert sorted(round(b.x + W / 2) for b in see(img, look)) == [750, 900, 1150]


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_low_contrast_star_wins_over_round_patches_on_the_wall():
    import cv2
    img = np.full((H, W, 3), (120, 125, 130), np.uint8)
    for x in (680, 810, 970):
        cv2.circle(img, (x, 420), 22, (122, 127, 132), -1)
    colour = (134, 139, 144)
    cv2.fillPoly(img, [np.int32(np.array(_shape("star", 28)) + (1050, 475))], colour, cv2.LINE_AA)
    look = pick(img, want=look_of(colour), any_=2)
    star, = see(img, look)
    assert hypot(star.x - 90, star.y + 65) < 5


def _rounds(gap, make, seconds=30, stay=False, specks=()):
    """One ball at a time, `gap` seconds after the last. Returns the game, the aimer and how much of the time it looked far from the start."""
    g = Game(0.001, 1)
    n, off, frames, look = [0], 0, 0, g.look

    def new():
        n[0] += 1
        x, y = make(n[0], g.rng)
        return [x, y, g.t + gap, None]

    def with_specks():
        real, spots, size, dead = look(), g.spots, g.size, g.dead
        g.spots, g.size, g.dead = [[x, y, 0, None] for x, y in specks], 0.004, []
        real += look()
        g.spots, g.size, g.dead = spots, size, dead
        return real
    a = Aimer((W, H), g, "auto", None, clock=lambda: g.t, stay=stay)
    end = g.t + seconds
    g.new = new
    while g.t < end:
        g.t += 1 / 120
        a.frame(g.t, with_specks())
        frames += 1
        off += abs((g.yaw + pi) % (2 * pi) - pi) > 0.45 or abs(g.pitch) > 0.35
    return g, a, off / frames


SQUARE = lambda n, rng: (float(rng.uniform(-0.14, 0.14)), float(rng.uniform(-0.12, 0.12)))


@pytest.mark.parametrize("gap", (0.35, 0.5, 0.9))
def test_it_waits_at_the_square_where_the_balls_come_up(gap):
    g, a, away = _rounds(gap, SQUARE)
    assert away == 0 and g.hits == g.shots and g.hits > 0.8 * 27 / (gap + 0.1)


def test_specks_in_the_sky_and_on_pillars_are_not_shot_between_two_balls():
    g, a, away = _rounds(0.5, SQUARE, specks=((0.08, -0.26), (-0.08, -0.26), (0.96, 0.4), (-0.6, 0.3)))
    assert away < 0.02 and g.hits > 35 and g.hits / g.shots > 0.95


def test_a_training_with_balls_behind_the_player_is_learnt():
    g, a, _ = _rounds(0, lambda n, rng: (3.0 * (n % 2) + float(rng.uniform(-0.3, 0.3)), float(rng.uniform(-0.1, 0.1))), 40)
    assert a.patience < 0.5 and g.hits > 45 and g.hits / g.shots > 0.95


def test_it_never_looks_around_when_it_was_told_not_to():
    g, a, away = _rounds(4.0, SQUARE, stay=True)
    assert away == 0 and g.hits >= 5
    g, a, away = _rounds(4.0, SQUARE)
    assert away > 0                              # otherwise it does after a while


@pytest.mark.parametrize("said, meant", [
    ("Only in the central. Don't look up. Don't look around anywhere. Just in the square, there will be balls. Hit them.", True),
    ("Stay in the middle and shoot", True), ("don't look at the sky", True), ("just hit the balls in the square", True),
    ("Here, shoot in this box. Don't turn anywhere else.", True), ("make sure it doesn't turn 360, don't turn around", True),
    ("Play this", False), ("shoot the balls", False), ("look around and shoot everything", False), ("play the next one", False),
])
def test_words_that_keep_the_view_in_place(said, meant):
    assert stays(said) is meant


@pytest.mark.parametrize("said, meant", [
    ("play Spidershot 180", True), ("the balls come up behind you too", True), ("look around and shoot everything", True), ("they are all around", True),
    ("Oh, play this one, please.", False), ("Don't turn 360", False), ("it's turning 360, 180 degree everywhere", False),
    ("Here, shoot in this box. Don't turn anywhere else.", False), ("Never look around.", False),
])
def test_only_words_open_the_view_all_around(said, meant):
    assert roams(said) is meant


def test_the_view_never_leaves_the_box_even_for_things_that_look_like_targets():
    g, a, _ = _rounds(4.0, SQUARE, stay=True, specks=((2.0, 0.0), (0.0, -0.9), (-1.4, 0.2)))
    a._turn(1e6, 1e6)
    assert abs(a.view[0]) * a.lens.turn <= 0.76 and abs(a.view[1]) * a.lens.turn <= 0.51
    a.lens = None
    a._turn(-1e6, -1e6)
    assert max(map(abs, a.view)) <= 600


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_the_place_beside_the_crosshair_is_hidden_only_for_targets_as_dark_as_a_weapon():
    import cv2
    img = np.full((H, W, 3), 60, np.uint8)
    cv2.circle(img, (W // 2 + 130, H // 2 + 110), 22, (230, 30, 31), -1)       # where Reflexflick shows balls, and no weapon is
    red = look_of((230, 30, 31))
    assert not red.plain and look_of((0, 0, 0)).plain
    assert len(see(playfield(img, True, [], gun=red.plain), red)) == 1
    assert not see(playfield(img, True, []), red)


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_what_has_just_come_up_is_the_target_and_not_the_rims_of_the_pillars():
    import cv2
    before = np.full((H, W, 3), 90, np.uint8)
    for x in (500, 800, 1300):
        cv2.rectangle(before, (x, 700), (x + 60, 730), (0, 190, 190), -1)
    assert arrival(before.copy(), before) is None
    for colour in ((230, 30, 31), (12, 12, 12), (0, 250, 250)):
        img = before.copy()
        cv2.circle(img, (900, 450), 22, colour, -1, cv2.LINE_AA)
        look = arrival(img, before)
        ball, = see(img, look)
        assert abs(ball.x + 60) < 2 and abs(ball.y + 90) < 2


def _wall_with_tiny_balls(at):
    """Pulseflick: white balls of 8 pixels, their lower half in the shade, on a chequered wall under a sky full of stars."""
    import cv2
    img = np.zeros((H, W, 3), np.uint8)
    rng = np.random.default_rng(5)
    for x, y, r in zip(rng.integers(0, W, 700), rng.integers(0, 500, 700), rng.integers(1, 6, 700)):
        cv2.circle(img, (int(x), int(y)), int(r), (230, 235, 255), -1)
    ys, xs = np.mgrid[270:800, 670:1250]
    img[270:800, 670:1250] = np.where(((xs // 7 + ys // 7) % 2)[..., None], (108, 123, 142), (100, 113, 131))
    for x, y in at:
        cv2.circle(img, (x, y), 4, (130, 145, 169), -1)
        img[y - 4:y, x - 3:x + 4] = 240
    return img


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_balls_of_a_few_pixels_are_found_on_the_wall_and_stars_are_not():
    at = [(790, 678), (903, 542), (971, 384), (1061, 745), (768, 565)]
    img = _wall_with_tiny_balls(at)
    look = tiny(img, look_of((255, 255, 255)))
    assert look and look.back and not look.plain
    found = sorted((round(b.x + W / 2), round(b.y + H / 2)) for b in see(img, look))
    assert len(found) == 5 and all(hypot(x - a, y - b) < 3 for (x, y), (a, b) in zip(found, sorted(at)))
    assert not tiny(_wall_with_tiny_balls([]), look_of((255, 255, 255)))


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_click_to_begin_and_the_countdown_are_hidden_until_the_round_runs():
    img = np.full((H, W, 3), 90, np.uint8)
    img[290:320, 900:1040] = 255
    assert (playfield(img, True, [], gun=False)[290:320, 900:1040] == 255).all()
    assert (playfield(img, True, [], gun=False, begins=True)[290:320, 900:1040] == 127).all()


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_a_view_that_has_turned_too_far_goes_back_and_does_not_end_in_the_sky():
    """The digits of the countdown stay where they are, and nothing on the wall is found again: that is no reason to push harder."""
    clock = [100.0]
    hand = SimpleNamespace(turn=lambda x, y: None, press=lambda d: None, sleep=lambda s: None)
    eye, most, rng = Aimer((W, H), hand, clock=lambda: clock[0]), 0.0, np.random.default_rng(1)
    pics = {}
    for _ in range(300):
        clock[0] += 0.012
        if abs(eye.view[0]) + abs(eye.view[1]) > 20 and eye.view not in pics or not pics:
            pics[eye.view] = np.repeat(np.repeat(rng.integers(0, 255, (54, 96, 3), np.uint8), 20, 0), 20, 1)
        eye.scene = Scenery(pics.get(eye.view, pics[(0.0, 0.0)]))
        eye.frame(clock[0], [Blob(0, -238, 27, 27)])
        most = max(most, *map(abs, eye.view))
    assert most < 200


def _with_health(img, at, share=1.0, ink=(50, 220, 60)):
    for x, y in at:
        img[y - 10:y - 8, x - 8:x - 8 + round(16 * share)] = ink
    return img


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_a_health_bar_tells_balls_that_take_many_hits_from_balls_of_one_shot():
    at = [(790, 678), (903, 542), (971, 384)]
    for img, many in ((_wall_with_tiny_balls(at), False), (_with_health(_wall_with_tiny_balls(at), at), True)):
        look = tiny(img, look_of((255, 255, 255)))
        found = see(img, look)
        assert len(found) == 3 and aim.bars(img, found) == [many] * 3
        eye = Aimer((W, H), SimpleNamespace(turn=lambda x, y: None))
        for _ in range(5):
            eye.takes_many(img, found)
        assert eye.many is eye.follows is many
        eye.lens = Lens(0.00122, 764)
        assert len(eye._gleams((0.0, 0.0), [*found, Blob(140, 160, 3, 3)])) == (3 if many else 4)
        told = Aimer((W, H), SimpleNamespace(turn=lambda x, y: None), "shoot")
        for _ in range(5):
            told.takes_many(img, found)
        assert not told.many                     # what the user asked for goes first


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_a_tiny_ball_under_the_crosshair_is_still_found():
    """The white cross runs into the white ball. It was lost each time that it was aimed at, and counted as shot."""
    others = [(790, 678), (903, 542), (1061, 745)]
    look = tiny(_wall_with_tiny_balls(others), look_of((255, 255, 255)))
    for dx, dy in ((0, 0), (3, 2), (-4, 1), (2, -3), (5, 0)):
        img = _wall_with_tiny_balls([*others, (W // 2 + dx, H // 2 + dy)])
        _cross(img)
        near = [b for b in see(img, look) if hypot(b.x, b.y) < 20]
        assert len(near) == 1 and hypot(near[0].x - dx, near[0].y - dy) < 3.5, (dx, dy, near)
    empty = _wall_with_tiny_balls(others)
    _cross(empty)
    assert not [b for b in see(empty, look) if hypot(b.x, b.y) < 20]


def _cross(img):
    x, y = W // 2, H // 2
    for a, b, c, d in ((-12, -2, -2, 2), (2, 12, -2, 2), (-2, 2, -12, -2), (-2, 2, 2, 12)):
        img[y + c:y + d, x + a:x + b] = 0
        img[y + c + 1:y + d - 1, x + a + 1:x + b - 1] = 255


def test_glints_on_the_gun_are_left_out_and_balls_are_not():
    """They come along with the view."""
    eye = Aimer((W, H), SimpleNamespace(turn=lambda x, y: None))
    eye.lens = Lens(0.00122, 764)
    for i in range(8):
        view = (60.0 * i, 0.0)
        glint, ball = Blob(140, 160, 5, 5), Blob(300 - 56 * i, -100, 11, 11)
        kept = eye._gleams(view, [glint, ball])
        assert ball in kept
    assert glint not in kept
    rng = np.random.default_rng(2)               # a minute of balls all over the wall, and each of them still counts
    for _ in range(600):
        view = tuple(rng.uniform(-250, 250, 2))
        balls = [Blob(float(x), float(y), 8, 8) for x, y in rng.uniform(-300, 300, (5, 2))]
        assert eye._gleams(view, balls) == balls


def _lit_wall(at, wide=26):
    """A blue wall with a pattern, and white balls lit from above: the lower half is hardly brighter than the wall."""
    ys, xs = np.mgrid[:H, :W]
    img = np.where((((xs // 9) + (ys // 9)) % 2 == 0)[..., None], (91, 102, 123), (98, 112, 133)).astype(np.uint8)
    for x, y in at:
        dx, dy = (xs + 0.5 - x) / (wide / 2), (ys + 0.5 - y) / (wide / 2)
        light = np.interp(dy, (-1, -0.3, -0.1, 1), (245, 175, 135, 120))
        img[np.hypot(dx, dy) <= 1] = np.stack([light] * 3, axis=2)[np.hypot(dx, dy) <= 1].astype(np.uint8)
    return img


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_a_ball_that_is_lit_from_above_is_seen_as_a_whole():
    img = _lit_wall([(700, 400), (1200, 640)])
    look = lit(img, look_of((255, 255, 255)))
    assert look and look.lit and look.exact
    found = sorted(see(img, look), key=lambda b: b.x)
    assert len(found) == 2
    for b, (x, y) in zip(found, ((700, 400), (1200, 640))):
        assert hypot(b.x - (x - W / 2), b.y - (y - H / 2)) < 3 and abs(b.wide - 26) < 5
    assert lit(_lit_wall([]), look_of((255, 255, 255))) is None


@pytest.mark.parametrize("dx, dy", [(0, 0), (8, 0), (-13, 2), (4, 11), (-6, -12), (15, -9)])
@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_the_crosshair_on_the_edge_of_a_lit_ball_does_not_hide_it(dx, dy):
    img = _lit_wall([(W // 2 + dx, H // 2 + dy)])
    _cross(img)
    for how in ({}, dict(close=True, size=26.0)):
        found = lit_balls(img, (255, 255, 255), **how)
        assert len(found) == 1 and hypot(found[0].x - dx, found[0].y - dy) < 7, (how, found)
    empty = _lit_wall([])
    _cross(empty)
    assert not lit_balls(empty, (255, 255, 255)) and not lit_balls(empty, (255, 255, 255), close=True, size=26.0)


def test_a_ball_that_runs_around_the_player_is_followed_past_a_full_turn_with_the_button_held():
    g = Game(0.0012, 1, size=0.03, kind="track", mover=lambda t, s: (0.9 * max(t - 104, 0), 0.05))
    presses, press, low = [], g.press, []

    def count(down):
        presses.append((g.t, down))
        press(down)
    g.press = count
    a = Aimer((W, H), g, "auto", Lens(0.0012, g.far), clock=lambda: g.t, stay=True)
    a.sure, a.late = True, g.late                # as they are once it has measured them
    end = g.t + 20
    on = total = 0
    while g.t < end:
        t = g.t
        a.frame(t, g.look())
        g.t = max(g.t, t + 1 / 120)
        if g.t > 106:
            total += 1
            on += bool(g.down and g.aimed())
            low.append(g.pitch)
    assert a.led and g.yaw > 2 * pi + 1          # it goes all the way round, more than once
    assert on / total > 0.85
    assert sum(down for t, down in presses if t > 106) <= 5      # held, not tapped
    assert max(abs(p) for p in low) < 0.3        # neither the floor nor the sky


def test_with_nothing_that_leads_it_the_view_stays_in_front():
    eye = Aimer((W, H), SimpleNamespace(turn=lambda x, y: None), stay=True)
    eye.lens = Lens(0.0012, 764)
    eye._turn(9000, 9000)
    assert abs(eye.view[0] * 0.0012) <= eye.FENCE[0] + 0.01 and abs(eye.view[1] * 0.0012) <= eye.FENCE[1] + 0.01
    eye.led = True                               # a ball that runs around it: to the sides anywhere, but no further up or down
    eye._turn(9000, 9000)
    assert eye.view[0] * 0.0012 > 2 * pi and abs(eye.view[1] * 0.0012) <= eye.FENCE[1] + 0.01


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_the_next_round_knows_how_late_the_picture_is_as_well(play, monkeypatch):  # noqa: F811
    """Only the sensitivity was remembered. From the second round on it took the picture for far later than it was, and missed nearly everything."""
    from contextlib import nullcontext

    g, begun, frames = Game(0.0012, 1), [], []

    class Round(Aimer):
        def __init__(self, *args, **more):
            super().__init__(*args, **more)
            begun.append(self)

        def frame(self, when, found):
            if len(begun) == 1:                  # as after measuring
                self.lens, self.late, self.sure, self.follows = Lens(0.0012, 764), 0.017, True, True
            else:
                seen.append((self.lens, self.late, self.sure))
            return True

    def paint():
        frames.append(g.t)
        return np.full((600, 800, 3), 140, np.uint8)

    seen = []
    r = play(paint)
    r.lenses = {}
    r.eyes.scene().window.exe = "aimlab_tb.exe"
    r.hands.check, r.hands.sleep = lambda: None, g.sleep
    r.hands.playing = lambda *args: nullcontext(g)
    r._over, r.on_rhythm = lambda *args: [], lambda **entry: None
    monkeypatch.setattr(reflex, "Aimer", Round)
    monkeypatch.setattr(reflex, "time", SimpleNamespace(perf_counter=lambda: g.t))
    monkeypatch.setattr(reflex, "set_colour", lambda window: look_of((255, 255, 255)))
    monkeypatch.setattr(reflex.desktop, "pointer_hidden", lambda: not frames)
    for _ in range(2):
        g.t += 5
        frames.clear()
        r.world.count, r.world.captured = 1, g.t
        r.do_aim(parse("aim"))
    assert seen and seen[0] == (Lens(0.0012, 764), 0.017, True)


TEAL, SHADE = (32, 255, 200), (13, 122, 112)


def _street(people, colour=TEAL, shade=SHADE):
    """Grey houses below a pale green sky, a dark teal tower far away, and figures: a head on a body, half of it in the shade."""
    import cv2
    img = np.full((H, W, 3), (70, 72, 76), np.uint8)
    img[:420] = (170, 240, 224)
    img[330:420, 1500:1640] = (62, 126, 134)
    for x, y, h in people:                       # the middle of the head, and how tall the whole figure is
        w, top = 0.32 * h, y - 0.09 * h
        for rgb, cut in ((colour, 0), (shade, 1)):
            part = img.copy()
            cv2.ellipse(part, (round(x), round(y)), (round(0.36 * w), round(0.09 * h)), 0, 0, 360, rgb, -1)
            r = round(w / 2)
            cv2.circle(part, (round(x), round(top + 0.2 * h + r)), r, rgb, -1)
            cv2.rectangle(part, (round(x) - r, round(top + 0.2 * h + r)), (round(x) + r, round(top + h - r)), rgb, -1)
            cv2.circle(part, (round(x), round(top + h - r)), r, rgb, -1)
            img[:, round(x) if cut else 0:] = part[:, round(x) if cut else 0:]
    return img


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_figures_are_told_from_houses_and_balls_and_their_heads_are_found():
    want = look_of((0, 255, 200))
    people = [(500, 600, 100), (900, 500, 60), (1300, 560, 180), (1362, 580, 190)]           # the last two walk side by side
    img = _street(people)
    look = figures(img, want)
    assert look and look.form == 3 and look.exact
    found = sorted(see(img, look), key=lambda b: b.x)
    assert len(found) == 4
    for b, (x, y, h) in zip(found, people):
        assert abs(b.x + W / 2 - x) < 0.12 * h and abs(b.y + H / 2 - y) < 0.08 * h, (b, x, y)
    assert not heads(_street([]), want.rgb) and figures(_street([]), want) is None
    import cv2
    balls = _street([])
    for x, y in ((600, 600), (610, 640), (1100, 500)):       # balls that touch are no figure
        cv2.circle(balls, (x, y), 22, TEAL, -1)
    assert figures(balls, want) is None
    assert figures(img, look_of((255, 255, 255))) is None


def test_the_nearest_figure_is_shot_first_and_each_only_with_single_shots():
    done = []
    hand = SimpleNamespace(turn=lambda x, y: None, press=done.append, sleep=lambda s: None)
    now = [10.0]
    eye = Aimer((W, H), hand, lens=Lens(0.0012, 764), clock=lambda: now[0], stay=True)
    eye.sure = True
    eye.walkers()
    eye.frame(10.0, [Blob(20, 0, 8, 8), Blob(500, 60, 50, 45)])
    assert eye.view[0] * 0.0012 > 0.5            # to the big one, although the small one is right there
    assert not eye.follows and eye.mode == "shoot"
    assert eye._within((1.6, -0.5)) and not eye._within((2.6, 0))        # they come from the sides, but not from behind
    eye.tracks = []
    seen = set()
    for n in range(12):                          # nobody there: look to all sides, and never up
        now[0] += 0.4
        eye.shots = 1
        eye.frame(now[0], [])
        seen.add(round(eye.view[0] * 0.0012, 1))
        assert abs(eye.view[1] * 0.0012) < 0.3
    assert len(seen) == 3

