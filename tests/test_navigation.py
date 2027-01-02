"""Voice Inbox findWay semantics and local control on synthetic moving boards."""
import pytest

from test_reflex import blank, disc, play, GREEN, RED, PALE, DARK  # noqa: F401
from zerodive.navigation import find_way, steer
from zerodive.reflex import ARROWS
from zerodive.script import parse
from zerodive.system import MAC


def keys(*args):
    moves = find_way(*args)
    return None if moves is None else [step.key for step in moves]


def test_named_cell_can_be_entered_even_when_it_is_not_a_ground_tile():
    board = [".#X", ".#.", "..."]
    assert keys(board, (0, 0), (2, 0), ".") == ["down", "down", "right", "right", "up", "up"]
    assert keys(board, (2, 0), (2, 0), ".") == []
    assert keys([".#X"], (0, 0), (2, 0), ".") is None


def test_predicates_and_clockwise_ties_and_farthest():
    board = [".X.", "...", ".X."]
    assert keys(board, (1, 1), lambda x,y,k: k == "X", lambda k,x,y: k == ".") == ["up"]
    # The reference picks the last cell dequeued on a tie for farthest.
    assert keys(board, (1, 1), None, [".", "X"]) == ["down", "left"]
    assert keys(["###", "#.#", "###"], (1, 1), None, ".") is None
    assert keys(["..", ".."], (0, 0), (1, 1), ".") == ["right", "down"]


def test_obstacle_detour_and_never_reverse():
    direction = steer((2, 2), (4, 2), {(2, 2), (1, 2)}, (1, 0), 5, 4, {(3, 2), (2, 3)})
    assert direction == (0, -1)
    assert steer((1, 1), (0, 1), {(1, 1)}, (1, 0), 3, 3, {(1, 0), (2, 1), (1, 2)}) is None


def test_avoid_food_that_would_leave_no_exit_and_use_open_space_instead():
    # Eating to the right leaves a growing body across the only exit.
    assert steer((1, 1), (2, 1), {(1, 1), (0, 1)}, (1, 0), 3, 4, {(2, 0), (2, 2)}) == (0, 1)


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_steering_around_walls_with_delayed_motion(play):
    size, wide, high = 32, 10, 8
    walls = {(4, y) for y in range(6)}
    snake = [(2, 2), (1, 2)]
    goal = (7, 3)
    direction, frame, eaten, dead = None, 0, 0, False

    def paint():
        nonlocal frame, goal, eaten, dead
        frame += 1
        if direction and frame % 4 == 0:
            q = snake[0][0] + direction[0], snake[0][1] + direction[1]
            if not (0 <= q[0] < wide and 0 <= q[1] < high) or q in walls or q in snake:
                dead = True
                pytest.fail("steered into an obstacle")
            snake.insert(0, q)
            if q == goal:
                eaten += 1
                goal = (0, 0)
            else:
                snake.pop()
        img = blank()
        img[40:40+size*high, 60:60+size*wide] = PALE
        for x, y in walls | set(snake):
            i, j = 40 + y * size, 60 + x * size
            img[i:i+size-2, j:j+size-2] = (35,35,35) if (x,y) in walls else DARK if (x,y) == snake[0] else GREEN
        disc(img, 75+goal[0]*size, 55+goal[1]*size, 15, RED)
        assert frame < 220
        return img

    def key(k):
        nonlocal direction
        direction = ARROWS[k]

    r = play(paint, key=key)
    assert r.do_steer(parse("steer green -> red 1")).status == "ok"
    assert eaten == 1 and not dead
