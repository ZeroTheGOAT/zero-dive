"""Snake on made-up boards that are drawn in many ways, with simulated time: no window, no model, no cost.

    python bench/snake_boards.py            every board with several seeds, and how many times the food was reached and the snake ran into something
    python bench/snake_boards.py dots 3     one board and one seed, with its last picture in snake_board.png

The game goes on by itself, the picture comes late and a key takes a moment, as on a real PC.
"""
from __future__ import annotations

import multiprocessing
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive.snake import ARROWS, Snake, find_board  # noqa: E402

cv2.setNumThreads(1)                     # many boards at a time
RED, GREEN, BLUE, YELLOW = (205, 20, 24), (30, 200, 60), (40, 90, 225), (235, 210, 40)


@dataclass
class Look:
    cell: int = 20
    wide: int = 24
    high: int = 16
    ground: tuple = (232, 236, 230)
    second: tuple | None = None          # the other squares of a chequered board
    lines: tuple | None = None           # between the squares
    page: tuple = (255, 255, 255)
    snake: tuple = GREEN
    food: tuple = RED
    names: tuple = ("green", "red")
    body: str = "squares"                # squares, dots, band
    bite: float = 0.9                    # the size of the food in squares
    walls: str = ""                      # "", "posts", "halls"
    wall: tuple = (120, 120, 126)
    thin: bool = False                   # walls drawn as outlines
    frame: tuple | None = None
    speed: float = 7.0                   # steps a second
    waits: bool = False                  # it starts with the first key
    delay: float = 0.045                 # seconds that a picture is old, and that a key takes


LOOKS = {
    "plain": Look(waits=True),
    "night": Look(ground=(0, 0, 0), page=(28, 28, 32), frame=(110, 110, 110)),
    "chequers": Look(cell=28, wide=17, high=13, ground=(170, 215, 81), second=(162, 209, 73), snake=BLUE, names=("blue", "red"), page=(87, 138, 52), body="band", waits=True),
    "lines": Look(cell=25, ground=(20, 26, 44), lines=(44, 52, 74), snake=YELLOW, names=("yellow", "red"), page=(12, 14, 20)),
    "dots": Look(cell=12, wide=50, high=34, ground=(12, 14, 30), page=(40, 42, 50), snake=YELLOW, food=BLUE, names=("yellow", "blue"), body="dots", bite=1.8, frame=(150, 150, 150), speed=10),
    "posts": Look(ground=(250, 246, 232), page=(210, 200, 180), snake=BLUE, names=("blue", "red"), walls="posts", wall=(90, 70, 50)),
    "halls": Look(cell=14, wide=40, high=28, ground=(0, 0, 0), page=(60, 62, 70), snake=BLUE, food=YELLOW, names=("blue", "yellow"), body="dots", walls="halls", thin=True, frame=(140, 140, 140), bite=1.5, speed=8),
    "small food": Look(cell=22, ground=(18, 18, 18), page=(230, 230, 230), bite=0.5, body="band", walls="posts", wall=(170, 170, 170)),
    "quick": Look(cell=16, wide=36, high=24, ground=(0, 0, 0), page=(0, 0, 0), frame=(200, 200, 200), speed=14, body="squares"),
    "slow keys": Look(ground=(34, 40, 52), page=(20, 22, 28), delay=0.13, speed=9),
}


class Game:
    def __init__(self, look: Look, seed: int = 1):
        self.look, self.dice = look, random.Random(seed)
        w, h = look.wide, look.high
        self.walls: set = set()
        if look.walls == "posts":
            for _ in range(7):
                x, y = self.dice.randrange(3, w - 4), self.dice.randrange(2, h - 3)
                self.walls |= {(x + i, y + j) for i in range(self.dice.choice((1, 3))) for j in range(self.dice.choice((1, 3)))}
        elif look.walls == "halls":
            for n, x in enumerate(range(6, w - 4, 7)):
                gap = range(h - 6, h) if n % 2 == 0 else range(0, 6)
                self.walls |= {(x, y) for y in range(h) if y not in gap}
        self.deaths, self.eaten, self.now, self.log = 0, 0, 0.0, []
        self._place()
        self._feed()

    def _place(self):
        while True:
            x, y = self.dice.randrange(5, self.look.wide - 6), self.dice.randrange(3, self.look.high - 3)
            self.body = [(x - i, y) for i in range(4)]
            if not self.walls & {(x + i, y) for i in range(-4, 5)}:
                break
        self.way, self.keys, self.runs, self.went = (1, 0), [], not self.look.waits, self.now

    def _feed(self):
        size = 2 if self.look.bite > 1.2 else 1
        while True:
            x, y = self.dice.randrange(1, self.look.wide - size), self.dice.randrange(1, self.look.high - size)
            self.food = {(x + i, y + j) for i in range(size) for j in range(size)}
            if not self.food & (self.walls | set(self.body)) and not (self.look.walls == "halls" and any((x + i, y + j) in self.walls for i in (-1, 2) for j in (0, 1))):
                return

    def press(self, key: str, at: float) -> None:
        self.keys.append((at, ARROWS[key]))

    def until(self, now: float) -> None:
        while self.now < now:
            self.now += 0.004
            while self.keys and self.keys[0][0] <= self.now:
                way = self.keys.pop(0)[1]
                if way != (-self.way[0], -self.way[1]):
                    self.way = way
                if not self.runs:
                    self.runs, self.went = True, self.now
            if self.runs and self.now - self.went >= 1 / self.look.speed:
                self.went += 1 / self.look.speed
                q = self.body[0][0] + self.way[0], self.body[0][1] + self.way[1]
                if not (0 <= q[0] < self.look.wide and 0 <= q[1] < self.look.high) or q in self.walls or q in self.body[:-1]:
                    self.deaths += 1
                    self.log.append((round(self.now, 2), "ran into something", self.body[0], self.way))
                    self._place()
                    continue
                self.body.insert(0, q)
                if q in self.food:
                    self.eaten += 1
                    self._feed()
                else:
                    self.body.pop()

    def draw(self) -> np.ndarray:
        """The same picture again, and not a new one, as long as nothing has changed."""
        state = tuple(self.body), min(self.food)
        if state != self.state:
            self.state, self.img = state, self._draw()
        return self.img

    state = None

    def _draw(self) -> np.ndarray:
        k, c = self.look, self.look.cell
        img = np.full((k.high * c + 120, k.wide * c + 160, 3), k.page, np.uint8)
        part = img[60:60 + k.high * c, 80:80 + k.wide * c]
        part[:] = k.ground
        if k.second:
            for y in range(k.high):
                for x in range(y % 2, k.wide, 2):
                    part[y * c:y * c + c, x * c:x * c + c] = k.second
        if k.lines:
            part[::c], part[:, ::c] = k.lines, k.lines
        for x, y in self.walls:
            part[y * c:y * c + c, x * c:x * c + c] = k.wall
        if k.thin:
            for x, y in self.walls:
                part[y * c if (x, y - 1) in self.walls else y * c + 2:(y + 1) * c - (0 if (x, y + 1) in self.walls else 2), x * c + 2:x * c + c - 2] = k.ground
        if k.frame:
            cv2.rectangle(img, (78, 58), (80 + k.wide * c, 60 + k.high * c), k.frame, 2)
        x, y = min(self.food)
        size = 2 if k.bite > 1.2 else 1
        cv2.circle(part, (round((x + size / 2) * c), round((y + size / 2) * c)), round(k.bite * c / 2), k.food, -1, cv2.LINE_AA)
        middle = lambda p: (round((p[0] + 0.5) * c), round((p[1] + 0.5) * c))
        for n, (x, y) in enumerate(self.body):
            if k.body == "dots":
                cv2.circle(part, middle((x, y)), c // 2 - 1, k.snake, -1, cv2.LINE_AA)
            elif k.body == "band":
                cv2.line(part, middle((x, y)), middle(self.body[max(n - 1, 0)]), k.snake, round(c * 0.75), cv2.LINE_AA)
            else:
                part[y * c + 1:y * c + c - 1, x * c + 1:x * c + c - 1] = k.snake
        cv2.putText(img, f"Score {self.eaten}   Lives", (80, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.7, k.snake, 2, cv2.LINE_AA)
        return img


def play(name: str, seed: int, seconds: float = 40.0, much: int = 10) -> tuple[str, int, int, int, float, Game]:
    """Plays until the food was reached so many times. Returns what really happened, and what the player counted."""
    look = LOOKS[name]
    game, at, pictures = Game(look, seed), 0.0, []
    found = find_board(game.draw(), *look.names)
    if not found:
        return name, seed, -1, 0, 0.0, game
    (l, t, r, b), grounds, step = found
    snake, last, looked = Snake(*look.names, grounds, step), None, 0.0
    while at < seconds and game.eaten < much:
        game.until(at)
        pictures.append((at, game.draw()))
        while len(pictures) > 1 and pictures[1][0] <= at - look.delay:
            pictures.pop(0)
        img = pictures[0][1]
        if (img is not last or at - looked > 0.2) and (key := snake.see(img[t:b, l:r], at)):
            game.press(key, at + look.delay / 2)
        last, looked = img, looked if img is last and at - looked <= 0.2 else at
        at += 0.016
    game.counted, game.step = snake.eaten, step
    return name, seed, game.eaten, game.deaths, at, game


def _one(job):
    name, seed, eaten, deaths, took, game = play(*job)
    return name, seed, eaten, deaths, took, getattr(game, "counted", 0), getattr(game, "step", 0), game.log


def main() -> None:
    if len(sys.argv) > 2:
        name, seed, eaten, deaths, took, game = play(" ".join(sys.argv[1:-1]), int(sys.argv[-1]))
        cv2.imwrite("snake_board.png", game.draw()[..., ::-1])
        print(name, seed, "reached", eaten, "ran into something", deaths, f"{took:.0f} s", "step", getattr(game, "step", 0), game.log)
        return
    with ProcessPoolExecutor(14, mp_context=multiprocessing.get_context("spawn")) as pool:
        rows = list(pool.map(_one, [(name, seed) for name in LOOKS for seed in range(1, 5)]))
    for name, look in LOOKS.items():
        mine = [r for r in rows if r[0] == name]
        print(f"{name:11} reached {[r[2] for r in mine]}  ran into something {[r[3] for r in mine]}  seconds {[round(r[4]) for r in mine]}  counted {[r[5] for r in mine]}  step {mine[0][6]:.1f} of {look.cell}")
    print("reached", sum(max(r[2], 0) for r in rows), "of", 10 * len(rows), " ran into something", sum(r[3] for r in rows))


if __name__ == "__main__":
    main()
