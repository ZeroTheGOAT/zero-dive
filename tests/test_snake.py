"""Snake on boards that are drawn in many ways, with simulated time."""
import sys
import time
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("cv2", exc_type=ImportError)         # not on a Mac
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import snake_boards  # noqa: E402
from test_reflex import blank, play  # noqa: E402, F401 - play is a fixture
from zerodive import reflex  # noqa: E402
from zerodive.result import Result  # noqa: E402
from zerodive.script import parse  # noqa: E402
from zerodive.snake import find_board  # noqa: E402


@pytest.mark.parametrize("name", list(snake_boards.LOOKS))
def test_it_gets_the_food_on_every_kind_of_board(name):
    _, _, eaten, deaths, _, game = snake_boards.play(name, 2, seconds=32, much=3)
    assert eaten >= 3 and deaths == 0 and game.counted >= 2, game.log


@pytest.mark.parametrize("name", ["night", "chequers", "halls", "lines"])
def test_the_board_ends_where_it_is_drawn(name):
    look = snake_boards.LOOKS[name]
    (l, t, r, b), _, step = find_board(snake_boards.Game(look, 1).draw(), *look.names)
    assert np.abs(np.array([l, t, r, b]) - (80, 60, 80 + look.wide * look.cell, 60 + look.high * look.cell)).max() <= 3
    assert 0.8 * look.cell <= step <= 1.1 * look.cell


def test_a_wall_beside_the_food_is_not_taken_for_ground():
    look = snake_boards.LOOKS["posts"]
    for seed in range(1, 12):
        found = find_board(snake_boards.Game(look, seed).draw(), *look.names)
        assert found[1] == [look.ground], seed


def test_without_a_board_the_game_is_played_all_the_same(play, monkeypatch):
    monkeypatch.setattr(reflex, "MAC", False)
    r = play(blank)
    r.do_play = lambda a: Result("ok", "played " + a.verb)
    r.thinker = lambda: None
    assert r.do_steer(parse("steer green -> red 3")).status == "fail"
    r.thinker = lambda: "the model"
    assert r.do_steer(parse("steer green -> red 3")).note == "played play"


def test_reading_the_page_does_not_hold_the_snake_up(play, monkeypatch):
    """Reading the controls can take half a second. The snake would run into a wall meanwhile."""
    monkeypatch.setattr(reflex, "MAC", False)
    look = snake_boards.Look(cell=30, wide=20, high=14, ground=(0, 0, 0), page=(40, 40, 46), speed=5)
    game, began = snake_boards.Game(look, 3), time.perf_counter()

    def paint():
        game.until(time.perf_counter() - began)
        img = blank()
        part = game.draw()[:600, :800]
        img[:part.shape[0], :part.shape[1]] = part
        return img
    r = play(paint, key=lambda k: game.press(k, time.perf_counter() - began))
    r._same_page = lambda *a: time.sleep(0.5) or True
    result = r.do_steer(parse("steer green -> red 2"))
    assert result.status == "ok" and game.deaths == 0, (result, game.log)
