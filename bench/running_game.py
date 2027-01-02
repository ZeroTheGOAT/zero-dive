"""Games that are running already when ZeroDive is asked to play them, and that cannot be started again. Made up for this test, drawn here, with no window.

    python bench/running_game.py orchard --model custom:deeprelay/deepseek-v4.1-flash-1214      one round with a real model, and the true score

orchard: a basket catches apples and must let stones fall.    harbour: a boat picks up barrels and must keep away from buoys.
ZeroDive gets the picture and the words that a person gets. The score is printed for us only.
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import models  # noqa: E402
from zerodive.gamer import Book, Gamer, asker  # noqa: E402

W, H = 768, 512


class Running:
    """`place` for gamer.py. The time goes on from the moment it is made, whether anybody plays or not."""
    running = True
    going = False
    SAID, WORDS, GOAL, SECONDS = "", "", 1, 90.0

    def __init__(self, seed: int = 1, clock=time.perf_counter, sleep=time.sleep):
        self.clock, self.sleep, self.dice = clock, sleep, random.Random(seed)
        self.keys: set[str] = set()
        self.began = self.at = clock()
        self.score, self.lives, self.seen, self.pressed, self.scored = 0, 3, -1, [], []
        self.things: list[list] = []
        self.x, self.y = W / 2, H / 2

    def begin(self) -> str:
        return self.WORDS

    def over(self) -> bool:
        self._go_on()
        return self.score >= self.GOAL or self.lives <= 0 or self.at - self.began >= self.SECONDS

    def _go_on(self) -> None:
        now = self.clock()
        while self.at + 1 / 60 <= now and self.score < self.GOAL and self.lives > 0:
            self.at += 1 / 60
            before = self.score
            self.step(1 / 60)
            if self.score > before:
                self.scored.append(round(self.at - self.began, 1))

    def picture(self):
        self._go_on()
        n = int((self.at - self.began) * 30)
        new, self.seen = n != self.seen, n
        if new:
            self.img = self.draw()
        return self.img, self.clock(), new

    def down(self, key):
        self._go_on()
        self.pressed.append((round(self.at - self.began, 2), key))
        self.keys.add(key)

    def up(self, key):
        self._go_on()
        self.keys.discard(key)

    def move(self, x, y): pass
    def press(self, down): pass

    def _bar(self, img):
        cv2.putText(img, f"{self.score} of {self.GOAL}   lives {self.lives}   {max(0, self.SECONDS - self.at + self.began):.0f} s", (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (240, 240, 240), 1, cv2.LINE_AA)
        return img


class Orchard(Running):
    WORDS = "Orchard\nApples: 0\nTime left: 1:30"
    SAID = "Orchard is already running. Catch 12 apples with the basket before the time is over. The left and right arrow keys move it. Stones cost one of your three lives."
    GOAL = 12

    def step(self, dt):
        self.x = min(max(self.x + 420 * dt * (("right" in self.keys) - ("left" in self.keys)), 45), W - 45)
        if self.dice.random() < dt / 1.1:
            self.things.append([self.dice.uniform(40, W - 40), 40.0, self.dice.random() < 0.3])
        for thing in list(self.things):
            thing[1] += 170 * dt
            if H - 50 < thing[1] < H - 25 and abs(thing[0] - self.x) < 48:
                self.things.remove(thing)
                self.score, self.lives = self.score + (not thing[2]), self.lives - thing[2]
            elif thing[1] > H:
                self.things.remove(thing)

    def draw(self):
        img = np.full((H, W, 3), (24, 44, 66), np.uint8)
        for x, y, stone in self.things:
            cv2.circle(img, (round(x), round(y)), 14, (150, 150, 158) if stone else (220, 60, 50), -1, cv2.LINE_AA)
        cv2.rectangle(img, (round(self.x) - 42, H - 44), (round(self.x) + 42, H - 22), (214, 160, 70), -1)
        return self._bar(img)


class Harbour(Running):
    WORDS = "Harbour\nBarrels: 0\nTime left: 1:30"
    SAID = "The boat game is already running. Bring the white boat to 8 barrels, they are brown. W, A, S and D steer it. Keep away from the red buoys: each costs a life."
    GOAL = 8

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.buoys = [[self.dice.uniform(60, W - 60), self.dice.uniform(80, H - 40), self.dice.choice((-70, 70)), self.dice.choice((-50, 50))] for _ in range(4)]
        self.safe = 2.0
        self._barrel()

    def _barrel(self):
        self.things = [[self.dice.uniform(50, W - 50), self.dice.uniform(80, H - 40)]]

    def step(self, dt):
        k, self.safe = self.keys, self.safe - dt
        self.x = min(max(self.x + 200 * dt * (("d" in k) - ("a" in k)), 20), W - 20)
        self.y = min(max(self.y + 200 * dt * (("s" in k) - ("w" in k)), 60), H - 20)
        for b in self.buoys:
            b[0], b[1] = b[0] + b[2] * dt, b[1] + b[3] * dt
            b[2] *= -1 if not 30 < b[0] < W - 30 and (b[0] < 30) == (b[2] < 0) else 1
            b[3] *= -1 if not 70 < b[1] < H - 30 and (b[1] < 70) == (b[3] < 0) else 1
            if self.safe <= 0 and np.hypot(b[0] - self.x, b[1] - self.y) < 30:
                self.lives, self.safe = self.lives - 1, 2.0
        if np.hypot(self.things[0][0] - self.x, self.things[0][1] - self.y) < 30:
            self.score += 1
            self._barrel()

    def draw(self):
        img = np.full((H, W, 3), (20, 92, 130), np.uint8)
        x, y = map(round, self.things[0])
        cv2.rectangle(img, (x - 12, y - 14), (x + 12, y + 14), (140, 84, 40), -1)
        for bx, by, *_ in self.buoys:
            cv2.circle(img, (round(bx), round(by)), 15, (226, 40, 44), -1, cv2.LINE_AA)
        cv2.circle(img, (round(self.x), round(self.y)), 15, (246, 246, 246), -1, cv2.LINE_AA)
        return self._bar(img)


GAMES = {"orchard": Orchard, "harbour": Harbour}


def main() -> None:
    import tempfile
    parser = argparse.ArgumentParser()
    parser.add_argument("game", choices=GAMES)
    parser.add_argument("--model", default="")
    parser.add_argument("--effort", default="")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    models.load_env()
    model = models.Model(args.model, args.effort)
    model.check()
    with tempfile.TemporaryDirectory() as folder:
        place = GAMES[args.game](args.seed)
        gamer = Gamer(Book(args.game, Path(folder)), place, asker(model), lambda w: print(f"[{place.clock() - place.began:5.1f}] {w}", flush=True))
        gamer.hint = place.SAID
        rounds = gamer.learn(3)
        place.over()
        print(f"{args.game}: {place.score} of {place.GOAL}, lives {place.lives}, after {place.at - place.began:.0f} s. Scored at {place.scored}. First keys {place.pressed[:6]}")
        print(rounds[0].facts, rounds[0].problem)


if __name__ == "__main__":
    main()
