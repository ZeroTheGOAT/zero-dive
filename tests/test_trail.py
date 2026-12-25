"""The dark trail behind the pointer. Nothing here moves the real mouse."""
import time
from types import SimpleNamespace

from zerodive.overlay import _Painter


def painter():
    p = object.__new__(_Painter)
    p.canvas = SimpleNamespace(lines=[], clear=lambda: p.canvas.lines.clear(), show=lambda: None, visible=lambda yes: None,
                               line=lambda points, colour, width, alpha=255: p.canvas.lines.append((points, width)))
    p.unit, p.items, p.born, p.ripple, p.trail, p.shown, p.moving = 1, [], {}, None, [], False, False
    return p


def test_it_shows_and_then_goes_away_completely():
    p, now = painter(), time.perf_counter()
    p.trail = [(n * 20, 100, now - 0.1 + n * 0.01) for n in range(10)]
    p.draw()
    assert p.canvas.lines and p.shown and p.moving
    p.trail = [(x, y, t - 1) for x, y, t in p.trail]
    p.draw()
    assert not p.canvas.lines and not p.trail and not p.shown
    p.draw()
    assert not p.moving                  # and nothing is painted while the mouse rests


def test_two_moves_are_not_joined():
    p, now = painter(), time.perf_counter()
    p.trail = [(0, 0, now - 0.155), (10, 0, now - 0.153), (20, 0, now - 0.15), (900, 0, now - 0.02), (910, 0, now - 0.01), (920, 0, now)]
    p.draw()
    assert p.canvas.lines and all(x > 800 for points, _ in p.canvas.lines for x, _ in points)


def test_it_stays_short_however_fast_the_pointer_goes():
    p, now = painter(), time.perf_counter()
    p.trail = [(n * 90, 100, now - 0.05 + n * 0.005) for n in range(11)]
    p.draw()
    assert min(x for points, _ in p.canvas.lines for x, _ in points) >= 900 - p.WISP - 1
