"""Coloured things that are only painted: a disc in a game, a square on a board. The system does not list them, so they are found in the picture.

All of this runs on this PC in a few milliseconds. No model is asked.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

NAMES = ("", "red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "brown", "black", "gray")
CODES = {name: n for n, name in enumerate(NAMES) if name} | {"grey": NAMES.index("gray"), "violet": NAMES.index("purple"), "magenta": NAMES.index("pink")}
STEP = 3                         # every third pixel is enough for things that a mouse can hit


@dataclass
class Shape:
    colour: str
    kind: str                    # circle, box or shape
    rect: tuple[int, int, int, int]
    middle: tuple[int, int]

    @property
    def name(self) -> str:
        return f"{self.colour} {self.kind}"

    @property
    def size(self) -> int:
        return min(self.rect[2] - self.rect[0], self.rect[3] - self.rect[1])


def colours(img: np.ndarray) -> np.ndarray:
    """The name of the colour of every pixel, as a number in NAMES. 0 for white, pale and other backgrounds."""
    part = img.astype(np.int16)
    r, g, b = part[..., 0], part[..., 1], part[..., 2]
    high, low = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    spread = high - low
    safe = np.maximum(spread, 1).astype(np.float32)
    hue = np.where(high == r, ((g - b) / safe) % 6, np.where(high == g, (b - r) / safe + 2, (r - g) / safe + 4)) * 60
    out = np.zeros(high.shape, np.uint8)
    vivid = (spread > 0.35 * high) & (high > 70)
    for name, start, end in (("red", 0, 15), ("orange", 15, 44), ("yellow", 44, 70), ("green", 70, 165), ("cyan", 165, 198), ("blue", 198, 255),
                             ("purple", 255, 295), ("pink", 295, 345), ("red", 345, 361)):
        out[vivid & (hue >= start) & (hue < end)] = CODES[name]
    out[(out == CODES["orange"]) & (high < 175)] = CODES["brown"]
    out[(out == CODES["red"]) & (spread < 0.62 * high) & (high > 200)] = CODES["pink"]
    grey = (spread <= 0.15 * np.maximum(high, 1)) | (high <= 45)
    out[grey & (high < 60)] = CODES["black"]
    out[grey & (high >= 100) & (high < 190)] = CODES["gray"]
    return out


def spots(codes: np.ndarray) -> list[tuple[int, int, int, int, int, int, int, int]]:
    """Connected areas of one colour: code, left, top, right, bottom, pixels, sum of x, sum of y."""
    rows, wide = codes.shape
    flat = np.zeros((rows, wide + 1), np.uint8)
    flat[:, :wide] = codes
    line = flat.ravel()
    starts = np.concatenate(([0], np.nonzero(np.diff(line))[0] + 1))
    ends = np.concatenate((starts[1:], [len(line)]))
    kinds = line[starts]
    keep = (kinds > 0) & (ends - starts >= 2)
    starts, ends, kinds = starts[keep], ends[keep], kinds[keep]
    if len(starts) > 20_000:             # a photo or a video, not a few plain things
        return []
    row = starts // (wide + 1)
    left, right = (starts - row * (wide + 1)).tolist(), (ends - row * (wide + 1)).tolist()
    row, kinds = row.tolist(), kinds.tolist()
    parent = list(range(len(row)))

    def root(n: int) -> int:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    above, at, first = [], 0, 0
    while at < len(row):
        y, first = row[at], at
        while at < len(row) and row[at] == y:
            at += 1
        now = range(first, at)
        if above and row[above[0]] == y - 1:
            i = 0
            for n in now:
                while i < len(above) and right[above[i]] <= left[n]:
                    i += 1
                k = i
                while k < len(above) and left[above[k]] < right[n]:
                    if kinds[above[k]] == kinds[n]:
                        parent[root(n)] = root(above[k])
                    k += 1
        above = list(now)
    found: dict[int, list] = {}
    for n in range(len(row)):
        size, box = right[n] - left[n], found.setdefault(root(n), [kinds[n], left[n], row[n], right[n], row[n] + 1, 0, 0, 0])
        box[1], box[3], box[4] = min(box[1], left[n]), max(box[3], right[n]), row[n] + 1
        box[5] += size
        box[6] += size * (left[n] + right[n] - 1) // 2
        box[7] += size * row[n]
    return [tuple(x) for x in found.values()]


def shapes(img: np.ndarray, origin: tuple[int, int] = (0, 0), skip: list = (), only: str = "", least: int = 14, most: float = 0.5) -> list[Shape]:
    """The plain coloured things in this picture, in screen pixels, from the top down. `skip`: places that belong to real controls."""
    codes = colours(img[::STEP, ::STEP])
    if only:
        codes[codes != CODES[only]] = 0
    high, wide = codes.shape
    out = []
    for l, t, r, b in skip:
        codes[max((t - origin[1]) // STEP, 0):max(-(-(b - origin[1]) // STEP), 0), max((l - origin[0]) // STEP, 0):max(-(-(r - origin[0]) // STEP), 0)] = 0
    for code, l, t, r, b, pixels, xs, ys in spots(codes):
        w, h = r - l, b - t
        if min(w, h) * STEP < least or w > most * wide or h > most * high:
            continue
        full = pixels / (w * h)
        if full < 0.45:                  # letters, lines and frames
            continue
        alike = 0.8 < w / h < 1.25
        kind = "circle" if alike and 0.66 < full < 0.88 else "box" if full >= 0.88 else "shape"
        x, y = (l + r) * STEP // 2, (t + b) * STEP // 2
        if kind == "shape":              # its middle may lie beside it
            x, y = xs * STEP // pixels, ys * STEP // pixels
        out.append(Shape(NAMES[code], kind, (l * STEP + origin[0], t * STEP + origin[1], r * STEP + origin[0], b * STEP + origin[1]), (x + origin[0], y + origin[1])))
    return sorted(out, key=lambda s: (s.rect[1], s.rect[0]))


def ink(img: np.ndarray) -> str:
    """The colour in which a word is painted, when it is a strong one. Empty for black, gray and white letters."""
    codes = colours(img)
    letters = codes[codes > 0]
    if len(letters) < 12:
        return ""
    count = np.bincount(letters, minlength=len(NAMES))
    best = int(count.argmax())
    return NAMES[best] if count[best] > 0.7 * len(letters) and NAMES[best] not in ("black", "gray") else ""


def moved_to(old: np.ndarray, now: np.ndarray, at: tuple[int, int], half: int = 20) -> tuple[int, int] | None:
    """Where is the small piece of the old picture around `at` in the picture now? The same place when nothing changed there, another one when it
    has moved, None when it is gone or cannot be told from the rest."""
    if old.shape != now.shape:
        return None
    x, y = at
    l, t, r, b = max(x - half, 0), max(y - half, 0), min(x + half, old.shape[1]), min(y + half, old.shape[0])
    piece = old[t:b, l:r]
    if piece.shape[0] < 8 or piece.shape[1] < 8:
        return at
    differs = np.abs(piece.astype(np.int16) - now[t:b, l:r]).max(axis=2) > 40
    if differs.mean() < 0.08:
        return at
    if piece.reshape(-1, 3).std(axis=0).max() < 6:
        return None                      # one plain colour: it could be anywhere
    try:
        import cv2
    except ImportError:                  # not on a Mac: then the model gets a new picture instead
        return None
    l0, t0 = max(x - 400, 0), max(y - 400, 0)
    area = np.ascontiguousarray(now[t0:y + 400, l0:x + 400])
    match = cv2.matchTemplate(area, np.ascontiguousarray(piece), cv2.TM_CCOEFF_NORMED)
    _, best, _, (mx, my) = cv2.minMaxLoc(match)
    if best < 0.9:
        return None
    match[max(my - half, 0):my + half, max(mx - half, 0):mx + half] = -1
    if match.max() > best - 0.03:        # two that look the same
        return None
    return mx + l0 + (x - l), my + t0 + (y - t)
