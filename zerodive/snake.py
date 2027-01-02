"""Snake, seen in pictures: where the board is, how big a step is, where the head is and where it goes, and which arrow key comes next.

Nothing is taken for granted about how the game is drawn: the ground may have any colour, black too, or two in turn, with or without lines between the squares;
the snake may be dots, squares or a band; the food may be smaller or bigger than a step. The squares are counted from the head, so that a small error in
their size does not add up over a wide board.
"""
from __future__ import annotations

from collections import Counter, deque

import numpy as np

from .navigation import steer
from .shapes import CODES, colours

ARROWS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def _pieces(mask: np.ndarray, least: int = 6) -> list[tuple[int, int, int, int, int, int]]:
    """The connected patches: number, left, top, right, bottom, pixels."""
    import cv2
    many, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    return [(n, int(x), int(y), int(x + w), int(y + h), int(size)) for n, (x, y, w, h, size) in enumerate(stats) if n and size >= least]


def _sides(img: np.ndarray, box, reach: int) -> list[np.ndarray]:
    """The pixels on the four sides of a thing, not those at its soft edge."""
    l, t, r, b = box
    l, t, r, b = l - 2, t - 2, r + 2, b + 2
    strips = img[max(t - reach, 0):max(t, 0), max(l, 0):r], img[b:b + reach, max(l, 0):r], img[max(t, 0):b, max(l - reach, 0):max(l, 0)], img[max(t, 0):b, r:r + reach]
    return [s.reshape(-1, 3) for s in strips]


def _grounds(img: np.ndarray, box, reach: int) -> list[tuple[int, int, int]]:
    """The colours of the ground around a thing: those that are on three of its sides. Two in a board of chequers, one more with lines between the squares."""
    sides, seen = [s for s in _sides(img, box, reach) if len(s)], Counter()
    for side in sides:
        kinds, counts = np.unique(side, axis=0, return_counts=True)
        for kind, count in zip(kinds.tolist(), counts.tolist()):
            if count >= 0.06 * len(side):
                seen[tuple(kind)] += 1
    return [kind for kind, many in seen.most_common(6) if many >= min(3, len(sides))]


def _like(img: np.ndarray, kinds, near: int = 4) -> np.ndarray:
    import cv2
    out = np.zeros(img.shape[:2], bool)
    for kind in kinds:
        out |= cv2.inRange(img, tuple(max(c - near, 0) for c in kind), tuple(min(c + near, 255) for c in kind)) > 0
    return out


def _open(img, snake, grounds, food):
    """From the food over the ground as far as it goes, through the snake too: the patches, and the one with the food."""
    import cv2
    l, t, r, b = food
    free = _like(img, grounds) | snake
    free[max(t - 2, 0):b + 2, max(l - 2, 0):r + 2] = True
    free = cv2.morphologyEx(free.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(free, connectivity=4)
    return labels, tuple(int(v) for v in stats[labels[(t + b) // 2, (l + r) // 2]])


def find_board(img: np.ndarray, snake: str, food: str):
    """(left, top, right, bottom), the colours of its ground and the size of a step. None when no board with both on it is seen."""
    codes = colours(img)
    high, wide = codes.shape
    small = lambda p: p[3] - p[1] < 0.3 * wide and p[4] - p[2] < 0.3 * high
    foods = sorted((p for p in _pieces(codes == CODES[food], 20) if small(p) and p[5] >= 0.4 * (p[3] - p[1]) * (p[4] - p[2])), key=lambda p: -p[5])[:12]
    long = codes == CODES[snake]
    best = None
    for _, l, t, r, b, size in foods:
        grounds = _grounds(img, (l, t, r, b), max(r - l, b - t, 10))
        if not grounds:
            continue
        labels, (x, y, w, h, area) = _open(img, long, grounds, (l, t, r, b))
        if len(grounds) > 1:                             # a wall beside the food is no ground: that is found all over the board
            part = img[y:y + h, x:x + w]
            kept = [g for g in grounds if sum(tile.any() for row in np.array_split(_like(part, [g], 0), 4) for tile in np.array_split(row, 4, axis=1)) >= 14]
            if kept and kept != grounds:
                grounds = kept
                labels, (x, y, w, h, area) = _open(img, long, grounds, (l, t, r, b))
        inside = long[y:y + h, x:x + w] & (labels[y:y + h, x:x + w] == labels[(t + b) // 2, (l + r) // 2])
        pixels = int(inside.sum())
        if pixels < 20 or min(w, h) < 4 * min(r - l, b - t) or w * h < 0.02 * wide * high:
            continue
        step = _step(inside, (l, t, r, b))
        if step and min(w, h) >= 4 * step and (best is None or area > best[0]):
            best = area, (x, y, x + w, y + h), grounds, step
    return best and best[1:]


def _step(snake: np.ndarray, food) -> float:
    """How far the snake goes in one step, from how it is drawn. 0 when that is not a snake."""
    import cv2
    parts = _pieces(snake)
    if not parts:
        return 0.0
    most = max(p[5] for p in parts)
    parts = [p for p in parts if p[5] > 0.5 * most]
    thick = 2 * float(cv2.distanceTransform(np.pad(snake, 1).astype(np.uint8), cv2.DIST_L2, 5).max()) - 1
    middles = np.array([((p[1] + p[3]) / 2, (p[2] + p[4]) / 2) for p in parts])
    if len(parts) > 1:                                   # drawn square by square, with something in between
        gaps = [np.sort(np.abs(middles - m).sum(axis=1))[1] for m in middles]
        apart = float(np.median(gaps))
        if thick <= apart < 1.6 * thick:
            return apart
    size = min(food[2] - food[0], food[3] - food[1])
    return max(thick, size) if thick < size <= 1.3 * thick else thick


class Snake:
    """see() takes one picture of the board and returns the key to press now, or nothing."""

    def __init__(self, snake: str, food: str, grounds, step: float):
        self.snake, self.food, self.grounds, self.step = CODES[snake], CODES[food], grounds, max(step, 3.0)
        self.body = None                                 # as it was when the head was last found
        self.head = self.way = None                      # where the head is, and the step it takes
        self.goal, self.size, self.eaten, self.touched = None, 0, 0, False
        self.moved = 0.0                                 # when it last went on
        self.period, self.lag = 0.1, 0                   # seconds for a step; steps that it still goes on as before after a key was pressed
        self.asked = None                                # the way that was asked for last: way, when, steps since
        self.pressed = 0.0
        self.jumps: deque = deque(maxlen=7)              # how far the head went from picture to picture

    # --- what is where ---
    def _colours(self, img) -> np.ndarray:
        """colours(), only of what is not plain ground: that is most of the board."""
        import cv2
        other = np.ones(img.shape[:2], bool)
        for kind in self.grounds:
            other &= cv2.inRange(img, kind, kind) == 0
        codes = np.zeros(img.shape[:2], np.uint8)
        if other.any():
            codes[other] = colours(img[other][None])[0]
        return codes

    def _foods(self, mask) -> tuple[float, float] | None:
        found = [p for p in _pieces(mask, 6) if not self.size or p[5] > 0.35 * self.size]
        if not found:
            return None
        big = max(p[5] for p in found)
        spots = [((p[1] + p[3]) / 2, (p[2] + p[4]) / 2, p[5]) for p in found if p[5] > 0.4 * big]
        here = self.goal or self.head or spots[0]
        x, y, size = min(spots, key=lambda s: abs(s[0] - here[0]) + abs(s[1] - here[1]))
        self.size = self.size or size
        return x, y

    def _forward(self, body: np.ndarray, now: float) -> bool:
        """Finds the head by what is new of the snake. True when it has gone on."""
        import cv2
        p = self.step
        if self.body is None:
            self.body, self.moved = body, now
            return False
        new = cv2.morphologyEx((body & ~self.body).astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        size = int(new.sum())
        if size < 0.4 * p * p:
            return False
        away = cv2.distanceTransform(np.pad((~self.body).astype(np.uint8), 1, constant_values=1), cv2.DIST_L2, 5)[1:-1, 1:-1]
        far = float(away[new > 0].max())
        ys, xs = np.nonzero((new > 0) & (away > far - 0.95 * p))
        spot = float(xs.min() + xs.max()) / 2, float(ys.min() + ys.max()) / 2
        overlap = int((body & self.body).sum())
        before, self.body = self.head, body
        steps = max(round((now - self.moved) / max(self.period, 0.02)), 1)
        if far > 4.5 * p or overlap < 0.3 * min(int(body.sum()), 12 * p * p) or max(xs.max() - xs.min(), ys.max() - ys.min()) > 1.8 * p:
            self.head = self.way = self.asked = None     # it began again somewhere else
            self.moved = now
            return False
        way = None
        if before:
            dx, dy = spot[0] - before[0], spot[1] - before[1]
            if max(abs(dx), abs(dy)) < 0.5 * p:
                return False
            if min(abs(dx), abs(dy)) < 0.5 * p:
                way = (int(np.sign(dx)), 0) if abs(dx) > abs(dy) else (0, int(np.sign(dy)))
                steps = max(round(max(abs(dx), abs(dy)) / p), 1)
                self._measure(max(abs(dx), abs(dy)))
        if way is None:                                  # from the part of the body that is right behind it
            behind = []
            for d in ARROWS.values():
                x, y = round(spot[0] - d[0] * p), round(spot[1] - d[1] * p)
                r = max(round(p / 4), 1)
                part = body[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1]
                behind.append((float(part.mean()) if part.size else 0.0, d))
            behind.sort(key=lambda b: -b[0])
            if behind[0][0] > 0.4 and behind[1][0] < 0.4:
                way = behind[0][1]
        if self.moved and before and self.way:
            self.period = 0.7 * self.period + 0.3 * min((now - self.moved) / steps, 1.0)
        if self.asked and way:
            wanted, count = self.asked
            if way == wanted:
                self.lag = min(max(count, self.lag - 1), 4)
                self.asked = None
            else:
                count += steps
                self.asked = (wanted, count) if count <= self.lag + 3 else None      # the key did not arrive
        self.head, self.way, self.moved = spot, way or self.way, now
        return True

    def _measure(self, jump: float) -> None:
        """A snake that is drawn thinner than its squares looks as if its steps were smaller than they are. Its jumps tell, when they are all alike."""
        self.jumps.append(jump)
        usual = float(np.median(self.jumps))
        if len(self.jumps) >= 3 and self.step < usual < 1.45 * self.step and sum(abs(j - usual) <= 1 for j in self.jumps) >= 0.6 * len(self.jumps):
            self.step = usual

    # --- what to do ---
    def see(self, img: np.ndarray, now: float) -> str:
        codes = self._colours(img)
        body, food = codes == self.snake, codes == self.food
        goal = self._foods(food)
        if not body.any():
            return ""
        if goal and self.goal and max(abs(goal[0] - self.goal[0]), abs(goal[1] - self.goal[1])) > 0.6 * self.step:
            self.eaten += self.touched
            self.touched = False
        self.goal = goal or self.goal
        went = self._forward(body, now)
        if self.head and self.goal and max(abs(self.head[0] - self.goal[0]), abs(self.head[1] - self.goal[1])) < 2.6 * self.step:
            self.touched = True
        if self.head and self.way:
            if went and not self.asked:
                return self._turn(img, codes, body, food, goal)
            if now - self.moved < max(1.6, 4 * self.period):
                return ""
        if now - self.moved > (1.6 if self.pressed else 0.35) and now - self.pressed > 0.8:      # it stands still and waits for a key
            self.pressed = now
            return self._set_off(img, body, food)
        return ""

    def _walls(self, img, body, food) -> np.ndarray:
        """What is neither ground nor snake nor food, and what lies behind it: a wall may be drawn as an outline. Soft edges count as nothing."""
        import cv2
        ground = _like(img, self.grounds, 12)
        things = (body | food).astype(np.uint8)
        free = (ground | (cv2.dilate(things, np.ones((3, 3), np.uint8)) > 0)).astype(np.uint8)       # no wider, or a snake beside a thin wall would open it
        _, labels, _, _ = cv2.connectedComponentsWithStats(free, connectivity=4)
        mine = np.bincount(labels[body], minlength=2)
        mine[0] = 0
        return (labels != mine.argmax()) & (cv2.dilate(things, np.ones((5, 5), np.uint8)) == 0)

    def _cells(self, mask, at, shape) -> tuple[np.ndarray, int, int]:
        """The share of every square that the mask fills, counted from the square with the head in its middle, and that square's column and row."""
        import cv2
        p, (high, wide) = self.step, shape
        left, up = int(at[0] / p + 0.15), int(at[1] / p + 0.15)
        right, down = int((wide - at[0]) / p + 0.15), int((high - at[1]) / p + 0.15)
        xs = np.clip(np.round(at[0] + p * (np.arange(-left, right + 2) - 0.5)).astype(int), 0, wide)
        ys = np.clip(np.round(at[1] + p * (np.arange(-up, down + 2) - 0.5)).astype(int), 0, high)
        total = cv2.integral(mask.astype(np.uint8))
        sums = total[np.ix_(ys[1:], xs[1:])] - total[np.ix_(ys[:-1], xs[1:])] - total[np.ix_(ys[1:], xs[:-1])] + total[np.ix_(ys[:-1], xs[:-1])]
        return sums / (p * p), left, up

    def _turn(self, img, codes, body, food, goal) -> str:
        shape = codes.shape
        walls, cx, cy = self._cells(self._walls(img, body, food), self.head, shape)
        full, _, _ = self._cells(body, self.head, shape)
        high, wide = walls.shape
        ys, xs = np.ogrid[:high, :wide]                  # far away the squares are not met exactly, so a wall may reach a little into the next one
        closed = {(x, y) for y, x in np.argwhere(walls > np.clip(0.02 * (abs(xs - cx) + abs(ys - cy)), 0.1, 0.3)).tolist()}
        taken = {(x, y) for y, x in np.argwhere(full > 0.3).tolist()} - closed | {(cx, cy)}
        edge = self._rim(shape, cx, cy, wide, high)
        closed |= edge
        target = self._aim(food, goal, closed, cx, cy, wide, high)
        # While a key is on its way the snake goes on as before. So the turn is chosen for the square where it will be by then.
        head = cx, cy
        for _ in range(self.lag):
            on = head[0] + self.way[0], head[1] + self.way[1]
            if not (0 <= on[0] < wide and 0 <= on[1] < high) or on in closed or on in taken:
                break
            head = on
            taken.add(on)
        if target == head:
            return ""
        way = steer(head, target, taken - {target}, self.way, wide, high, closed - {target})
        if not way or way == self.way:
            return ""
        self.asked = way, 0
        return next(k for k, d in ARROWS.items() if d == way)

    def _rim(self, shape, cx, cy, wide, high) -> set:
        """Squares of which the board shows less than half."""
        p, out = self.step, set()
        xs = [x for x in range(wide) if not 0.1 * p <= self.head[0] + (x - cx) * p <= shape[1] - 0.1 * p]
        ys = [y for y in range(high) if not 0.1 * p <= self.head[1] + (y - cy) * p <= shape[0] - 0.1 * p]
        out |= {(x, y) for x in xs for y in range(high)} | {(x, y) for y in ys for x in range(wide)}
        return out

    def _aim(self, food, goal, closed, cx, cy, wide, high) -> tuple[int, int]:
        """The square to go for: one that the food fills well, and of those the nearest."""
        if not goal:
            return -1, -1
        share, _, _ = self._cells(food, self.head, food.shape)
        gx, gy = cx + (goal[0] - self.head[0]) / self.step, cy + (goal[1] - self.head[1]) / self.step
        near = [(x, y) for y, x in np.argwhere(share > 0.2).tolist() if abs(x - gx) < 2 and abs(y - gy) < 2]
        if not near:
            return min(max(round(gx), 0), wide - 1), min(max(round(gy), 0), high - 1)
        most = max(share[y, x] for x, y in near)
        return min((c for c in near if share[c[1], c[0]] > 0.6 * most), key=lambda c: abs(c[0] - cx) + abs(c[1] - cy))

    def _set_off(self, img, body, food) -> str:
        """A key for a snake that waits. Nobody knows yet which end is its head, so it goes across, where either end is free."""
        ys, xs = np.nonzero(body)
        p, l, t, r, b = self.step, xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        lying = r - l >= b - t
        ends = [(l + p / 2, (t + b) / 2), (r - p / 2, (t + b) / 2)] if lying else [((l + r) / 2, t + p / 2), ((l + r) / 2, b - p / 2)]
        walls, goal = self._walls(img, body, food), self.goal or (img.shape[1] / 2, img.shape[0] / 2)

        def room(x, y, d) -> float:
            n = 0
            while n < 12:
                x, y = x + d[0] * p, y + d[1] * p
                part = walls[max(round(y - p / 3), 0):round(y + p / 3) + 1, max(round(x - p / 3), 0):round(x + p / 3) + 1]
                if not (0 <= x < img.shape[1] and 0 <= y < img.shape[0]) or part.mean() > 0.1:
                    break
                n += 1
            return n
        keys = ("up", "down") if lying else ("left", "right")
        toward = lambda d: (goal[0] - ends[0][0]) * d[0] + (goal[1] - ends[0][1]) * d[1] > 0
        best = max(keys, key=lambda k: (min(min(room(*e, ARROWS[k]) for e in ends), 2), toward(ARROWS[k]), min(room(*e, ARROWS[k]) for e in ends)))
        return best
