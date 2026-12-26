"""What needs quicker eyes than a model has: hitting things that appear and move, holding, steering, remembering what lit up.

The model says once what to do. This PC then looks at the screen itself, up to 60 times a second, and nothing is sent anywhere meanwhile.
Here is also the check of a place in a picture right before it is clicked.
"""
from __future__ import annotations

import heapq
import re
import time
from collections import deque

import numpy as np

from .eyes import ACTIONABLE, Control, Scene, changed_fraction
from .result import Miss, Result, Unseen
from .script import THING, Action, Target, colour_of
from .shapes import CODES, Shape, colours, ink, moved_to, shapes
from .system import desktop

ROUND = ("circle", "disc", "disk", "ball", "dot")
SQUARE = ("box", "square", "rectangle")
ARROWS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
ON, OFF = ("on", "yes", "true", "checked", "ticked", "tick", "check"), ("off", "no", "false", "unchecked", "untick", "uncheck")


def _area(r) -> int:
    return max(0, r[2] - r[0]) * max(0, r[3] - r[1])


def _inside(x: int, y: int, r) -> bool:
    return r[0] <= x < r[2] and r[1] <= y < r[3]


def solve_tiles(start: tuple, want: tuple, wide: int, seconds: float = 8.0) -> list[str] | None:
    """The tiles to push, one after the other. None when there is no way, or none was found in time."""
    home = {name: divmod(n, wide) for n, name in enumerate(want)}
    if set(start) != set(want):
        return None
    place = [want.index(n) for n in start]
    swaps = sum(place[i] > place[j] for i in range(len(place)) for j in range(i + 1, len(place)))
    (r, q), (r1, q1) = divmod(start.index("-"), wide), home["-"]
    if (swaps + abs(r - r1) + abs(q - q1)) % 2:
        return None                          # half of all boards have no solution
    far = lambda n, at: abs(at // wide - home[n][0]) + abs(at % wide - home[n][1])
    weight, end = (1 if len(start) <= 9 else 3), time.perf_counter() + seconds
    first = sum(far(n, i) for i, n in enumerate(start) if n != "-")
    todo, came, cost, tick = [(weight * first, 0, first, start)], {start: None}, {start: 0}, 0
    while todo:
        _, _, left, now = heapq.heappop(todo)
        if now == want:
            path = []
            while came[now]:
                before, name = came[now]
                path.append(name)
                now = before
            return path[::-1]
        gap = now.index("-")
        for step in (-1, 1, -wide, wide):
            i = gap + step
            if not 0 <= i < len(now) or abs(step) == 1 and i // wide != gap // wide:
                continue
            name, state = now[i], list(now)
            state[gap], state[i] = name, "-"
            new = tuple(state)
            if new not in cost or cost[now] + 1 < cost[new]:
                cost[new], came[new], tick = cost[now] + 1, (now, name), tick + 1
                rest = left - far(name, i) + far(name, gap)
                heapq.heappush(todo, (cost[new] + weight * rest, tick, rest, new))
        if not tick % 512 and time.perf_counter() > end:
            return None
    return None


def find_way(img: np.ndarray, start: tuple[int, int], goal: tuple[int, int], cell: int = 3) -> list[tuple[int, int]] | None:
    """Corner points of a way over the ground that lies around `start`, as far from the walls as it can be."""
    high, wide = img.shape[0] // cell, img.shape[1] // cell
    part = img[:high * cell, :wide * cell].astype(np.int16)
    like = lambda colour, off=30: np.abs(part - colour).max(axis=2) <= off
    inside = lambda x, y: 0 <= x < part.shape[1] and 0 <= y < part.shape[0]
    if not inside(*start) or not inside(*goal):
        return None

    def body(at: tuple[int, int]) -> np.ndarray:
        """The thing itself, grown by the soft edge around it."""
        same, mask = like(part[at[1], at[0]]), np.zeros(part.shape[:2], bool)
        x, y = at
        reach = 1
        while reach < 60:                    # a square around it, for as long as its colour is still met on the edge
            edge = np.concatenate([same[max(y - reach, 0), max(x - reach, 0):x + reach + 1], same[min(y + reach, same.shape[0] - 1), max(x - reach, 0):x + reach + 1],
                                   same[max(y - reach, 0):y + reach + 1, max(x - reach, 0)], same[max(y - reach, 0):y + reach + 1, min(x + reach, same.shape[1] - 1)]])
            if not edge.any():
                break
            reach += 1
        reach += 2
        mask[max(y - reach, 0):y + reach + 1, max(x - reach, 0):x + reach + 1] = True
        return mask
    first, last = body(start), body(goal)
    ring = first.copy()                      # just outside of the thing: that is the ground
    for _ in range(3):
        ring[1:] |= ring[:-1].copy()
        ring[:-1] |= ring[1:].copy()
        ring[:, 1:] |= ring[:, :-1].copy()
        ring[:, :-1] |= ring[:, 1:].copy()
    around = part[ring & ~first]
    if not len(around):
        return None
    kinds, count = np.unique(around // 8, axis=0, return_counts=True)
    middle = (kinds * 8 + 4).astype(np.int16)
    for n in np.argsort(-count)[:3]:         # the most frequent colour around it, or else the next
        ground = like(middle[n], 26)
        thing = like(part[start[1], start[0]]) & first | like(part[goal[1], goal[0]]) & last
        for mask in (first, last):           # the soft edge between the thing and the ground is no wall
            ys, xs = np.nonzero(mask)
            box = slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1)
            grown, two = (thing[box]).copy(), None
            for _ in range(3):
                two = grown.copy()
                two[1:] |= grown[:-1]
                two[:-1] |= grown[1:]
                two[:, 1:] |= grown[:, :-1]
                two[:, :-1] |= grown[:, 1:]
                grown = two
            thing[box] |= grown
        free = (ground | thing).reshape(high, cell, wide, cell).all(axis=(1, 3))
        way = _through(free, (start[0] // cell, start[1] // cell), (goal[0] // cell, goal[1] // cell))
        if way:
            points = [(x * cell + cell // 2, y * cell + cell // 2) for x, y in way]
            return _corners([start, *points[1:-1], goal])
    return None


def _through(free: np.ndarray, start: tuple[int, int], goal: tuple[int, int]) -> list[tuple[int, int]] | None:
    """The cheapest way over the free cells, where a place near a wall costs more."""
    high, wide = free.shape
    room, now = np.zeros(free.shape, np.int32), np.pad(free, 1)
    for _ in range(14):
        room += now[1:-1, 1:-1]
        now[1:-1, 1:-1] &= now[:-2, 1:-1] & now[2:, 1:-1] & now[1:-1, :-2] & now[1:-1, 2:]
    price = (1 + 60 / np.maximum(room, 1) ** 2).tolist()
    ok = free.tolist()
    if not ok[start[1]][start[0]] or not ok[goal[1]][goal[0]]:
        return None
    best, came, todo = {start: 0.0}, {start: None}, [(0.0, start)]
    while todo:
        cost, at = heapq.heappop(todo)
        if at == goal:
            way = []
            while at:
                way.append(at)
                at = came[at]
            return way[::-1]
        if cost > best[at]:
            continue
        x, y = at
        for dx, dy, far in ((1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.42), (1, -1, 1.42), (-1, 1, 1.42), (-1, -1, 1.42)):
            q, p = x + dx, y + dy
            if 0 <= q < wide and 0 <= p < high and ok[p][q] and ok[y][q] and ok[p][x]:
                new = cost + far * price[p][q]
                if new < best.get((q, p), 1e18):
                    best[q, p], came[q, p] = new, at
                    heapq.heappush(todo, (new, (q, p)))
    return None


def _corners(points: list[tuple[int, int]], off: float = 2.0) -> list[tuple[int, int]]:
    """Only the points that are needed to stay within two pixels of the way."""
    keep, todo = {0, len(points) - 1}, [(0, len(points) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        (x1, y1), (x2, y2) = points[a], points[b]
        long = max(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5, 1e-6)
        far = [abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / long if (x1, y1) != (x2, y2) else ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5 for x, y in points[a + 1:b]]
        most = max(far)
        if most > off:
            n = a + 1 + far.index(most)
            keep.add(n)
            todo += [(a, n), (n, b)]
    return [points[n] for n in sorted(keep)]


class Reflex:
    """A part of the Runner."""
    MOST_SHAPES = 40
    LEAD = 0.045         # seconds from a frame on the screen to the click that it leads to
    IDLE = 4.0           # nothing to catch and nothing moving for so long: it is over

    # --- painted things ---------------------------------------------------------------------
    def _page(self, scene: Scene):
        """The part of the window that shows the page, without the bars of the program around it."""
        whole = scene.window.rect
        return max((c.rect for c in scene.controls if c.role == "document" and _area(c.rect) > 0.4 * _area(whole)), key=_area, default=whole)

    def _painted(self, scene: Scene, only: str = "") -> list[Shape]:
        """The plain coloured things on the page that are not controls."""
        if not scene.window:
            return []
        img, actual = self.eyes.screen.crop(self._page(scene))
        page = _area(actual)
        skip = [c.rect for c in scene.controls if c.role in ACTIONABLE and c.role != "document" and _area(c.rect) < 0.5 * page
                or c.role == "image" and c.name and _area(c.rect) < 0.05 * page]
        found = shapes(img, actual[:2], skip, only, most=0.45)
        words = [c.rect for c in scene.controls if c.role == "text"]
        found = [s for s in found if not any(_inside(*s.middle, w) and w[0] <= s.rect[0] and s.rect[2] <= w[2] and _area(s.rect) < 0.5 * _area(w) for w in words)]
        for c in scene.controls:             # a photo or a film is full of colours, and none of them is a thing
            if c.role == "image":
                within = [s for s in found if _inside(*s.middle, c.rect)]
                if len(within) > 12:
                    found = [s for s in found if s not in within]
        return found

    def _add_painted(self, scene: Scene) -> None:
        """Put them on the list that the model gets, with the letters that stand on them. Also say in which colour a word is painted."""
        if not scene.window or not scene.readable:
            return
        found = self._painted(scene)
        if len(found) <= self.MOST_SHAPES:
            for s in found:
                on = next((c for c in scene.controls if c.role == "text" and c.name and len(c.name) < 20 and _inside(*c.center, s.rect)), None)
                scene.controls.append(Control(len(scene.controls) + 1, "shape", s.name + (f" with {on.name}" if on else ""), s.rect, hwnd=scene.window.hwnd))
        for c in [c for c in scene.controls if c.role == "text" and c.name and not c.state and c.rect[3] - c.rect[1] >= 18][:60]:
            img, actual = self.eyes.screen.crop(c.rect)
            if actual == tuple(c.rect):
                colour = ink(img)
                c.state = f"painted {colour}" if colour else ""

    def _shape_named(self, name: str, near: tuple[int, int] | None = None) -> tuple[Control, Scene] | None:
        """Find "blue circle" in the picture as it is now. None when the name is not of that kind."""
        name, _, words = name.partition(" with ")
        m = THING.fullmatch(name.strip())
        if not m:
            return None
        scene = self.eyes.scene()
        noun, colour = (m[2] or "").lower(), colour_of(m[1])
        found = self._painted(scene, colour)
        kind = "circle" if noun in ROUND else "box" if noun in SQUARE else ""
        found = [s for s in found if s.kind == kind] or found
        if words:
            found = [s for s in found if any(c.name == words and _inside(*c.center, s.rect) for c in scene.controls)]
        if near and found:
            found = [min(found, key=lambda s: (s.middle[0] - near[0]) ** 2 + (s.middle[1] - near[1]) ** 2)] if len(found) > 1 else found
        if len(found) > 1:
            raise Miss(f"there are {len(found)} things like that ({name}). Use the #number of the one you mean")
        if not found:
            raise Unseen(f"there is no {name} on the screen now")
        s = found[0]
        x, y = s.middle
        half = max(s.size // 3, 3)
        rect = s.rect if s.kind != "shape" else (x - half, y - half, x + half, y + half)
        return Control(0, "shape", s.name, rect, hwnd=scene.window.hwnd), scene

    def _aim(self, x: int, y: int) -> tuple[int, int]:
        """Right before a click on a place in the picture: does it still look as the model saw it? Follow what has moved, and leave alone what is gone."""
        view = self.view
        if view is None or view.image is None:
            return x, y
        now, actual = self.eyes.screen.crop(view.rect)
        l, t = view.rect[:2]
        place = moved_to(view.image, now, (x - l, y - t)) if tuple(actual) == tuple(view.rect) else None
        if place:
            self._stale = 0
            return place[0] + l, place[1] + t
        self._stale += 1
        if self._stale > 2:                  # it never stands still, so a click on the place as it is now is the best there is
            self._stale = 0
            return x, y
        raise Unseen("nothing was clicked: that place looks different now than in the picture you were shown. Here is how it looks now")

    # --- pressing and setting -----------------------------------------------------------------
    def do_hold(self, a: Action) -> Result:
        """Press, keep it down for so many seconds, and let go."""
        self._ready()
        self._last_click = None
        x, y, control, scene = self._place(a.target)
        self._guard("click", control.name if control else a.target.name or "")
        self._flash(control, x, y)
        self.hands.glide(x, y)
        picture = self._picture(scene, (x, y))
        result = self._react(scene, picture, lambda: self.hands.keep_down(x, y, a.amount / 1000 + 0.05))
        if result.status == "fail":
            result = Result("weak", "nothing visible changed")
        result.note = f"held for {a.amount / 1000:g} seconds; {result.note}"
        return result

    def do_set(self, a: Action) -> Result:
        """Bring a slider, a list of choices, a checkbox or a field to this value."""
        self._ready()
        control, scene = self.find(a.target)
        value = a.text.strip()
        if control.role in ("checkbox", "radio", "button", "menuitem", "tab", "listitem") and value.lower() in ON + OFF:
            on, want = bool({"on", "selected"} & set(control.state.split())), value.lower() in ON
            if on == want:
                return Result("ok", f"it is already {'on' if on else 'off'}")
            return self._click(a)
        if control.role == "slider" and re.fullmatch(r"-?\d+(?:\.\d+)?", value):
            return self._slide(a.target, control, scene, float(value))
        if control.role == "combobox":
            return self._choose(a.target, control, value)
        if control.role in ("edit", "spinner", "document"):
            return self.do_type(Action("type", target=a.target, text=value, raw=a.raw))
        return Result("fail", f'{control.role} "{control.name[:40]}" cannot be set to a value')

    def _again(self, control: Control) -> Control | None:
        """The same control, as it is now."""
        return self._same_control(self.eyes.scene(), control)

    def _slide(self, target: Target, control: Control, scene: Scene, want: float) -> Result:
        def value(was: float | None = None, wait: float = 0.35) -> float | None:
            """Its value, as soon as it is another one than before."""
            end, v = time.perf_counter() + wait, None
            while True:
                c = self._again(control)
                m = re.search(r"-?\d+(?:\.\d+)?", c.value if c else "")
                v = float(m.group()) if m else v
                if v is not None and v != was or time.perf_counter() > end:
                    return v
                self.hands.sleep(0.02)

        now = value(wait=0)
        if now == want:
            return Result("ok", f"it is already at {want:g}")
        l, t, r, b = control.rect
        long = r - l >= b - t
        size, half = (r - l, 8) if long else (b - t, 8)
        spot = lambda part: (int(l + half + (size - 2 * half) * part), (t + b) // 2) if long else ((l + r) // 2, int(b - half - (size - 2 * half) * part))
        self._flash(control, *control.center)
        part = min(max(want / 100, 0), 1) if 0 <= want <= 100 else 0.5
        seen: list[tuple[float, float]] = []
        for _ in range(4):                   # first with the mouse, near enough for the arrow keys to do the rest
            self.hands.glide(*spot(part), 0.08)
            self.hands.click(*spot(part))
            was, now = now, value(now)
            if now is None:
                return Result("fail", "this slider does not tell its value; use drag and look")
            seen.append((part, now))
            if now == want or abs(now - want) <= 12:
                break
            if len(seen) > 1 and seen[-1][1] != seen[-2][1]:
                (p, v), (q, w) = seen[-2:]
                new = p + (want - v) * (q - p) / (w - v)
            else:
                new = part + 0.1 if want > now else part - 0.1
            new = min(max(new, 0), 1)
            if abs(new - part) < 0.004:
                break
            part = new
        for _ in range(8):
            if now is None or now == want:
                break
            self.hands.press("right" if want > now else "left")
            was, now = now, value(now)
            step = abs(now - was) if now is not None else 0
            if not step:
                break
            left = int(abs(want - now) / step + 0.01)
            if not left:
                break
            for _ in range(min(left, 150)):
                self.hands.press("right" if want > now else "left")
                self.hands.sleep(0.004)
            goal, end = now + step * left * (1 if want > now else -1), time.perf_counter() + 0.5
            while abs((now := value(wait=0) or 0.0) - goal) > step / 2 and time.perf_counter() < end:
                self.hands.sleep(0.02)
        if self._again(control) is None:
            return Result("weak", f"set to {want:g}; it is not on the screen any more")
        return Result("ok", f"it is at {want:g}") if now == want else Result("fail", f"it is at {now:g}, not at {want:g}")

    def _choose(self, target: Target, control: Control, value: str) -> Result:
        from .runner import norm
        if norm(control.value) == norm(value):
            return Result("ok", f'"{value}" is already chosen')
        x, y = self._clickable(control, self.eyes.scene())
        self._flash(control, x, y)
        self.hands.glide(x, y)
        self.hands.click(x, y)
        end, item, scene = time.perf_counter() + 0.9, None, None
        names: list[str] = []
        while item is None and time.perf_counter() < end:
            self.hands.sleep(0.04)
            scene = self.eyes.scene()
            items = [c for c in scene.controls if c.role in ("listitem", "menuitem", "treeitem") and c.name]
            names = [c.name[:30] for c in items]
            item = next((c for c in items if norm(c.name) == norm(value)), None)
        if item:
            x, y = item.center
            self.hands.sleep(0.05)
            self.hands.glide(x, y, 0.1)
            self.hands.click(x, y)
        elif names:
            self.hands.press("esc")
            return Result("fail", f'it has no "{value}". It has: ' + ", ".join(names[:30]))
        else:                                # the open list tells nothing, but it listens to the keys
            self.hands.type_keys(value)
            self.hands.press("enter")
        end = time.perf_counter() + 0.8
        while time.perf_counter() < end:
            now = self._again(control)
            if now is None:
                return Result("weak", f'chose "{value}"; the list is not on the screen any more')
            if norm(value) in norm(now.value):
                return Result("ok", f'"{value}" is chosen')
            self.hands.sleep(0.04)
        return Result("weak", f'picked "{value}", but the list says "{now.value[:40]}"')

    # --- catching -----------------------------------------------------------------------------
    @staticmethod
    def _marks_of(scene: Scene) -> set[str]:
        """The sentences by which a page can be told from the next one."""
        names = {c.name for c in scene.controls if c.role in ("text", "header", "group") and c.name}
        return {n for n in names if len(n.split()) >= 4} or names

    def _same_page(self, marks: set[str], hwnd: int) -> bool:
        if desktop.foreground() != hwnd:
            self._ready()                    # says which window came up
            return False
        if not marks:
            return True
        scene = self.eyes.scene()
        return not scene.readable or bool(marks & {c.name for c in scene.controls})

    def do_catch(self, a: Action) -> Result:
        """Click everything of this colour as soon as it is there, also when it moves."""
        self._ready()
        self._last_click = None
        scene = self.eyes.scene()
        if not scene.window:
            return Result("fail", "no window is in front")
        hwnd, marks, home = scene.window.hwnd, self._marks_of(scene), desktop.frame_rect(scene.window.hwnd)
        area = self._page(scene)
        skip = [c.rect for c in scene.controls if c.role in ACTIONABLE and c.role != "document" and _area(c.rect) < 0.5 * _area(area)]
        most, hits, misses = a.amount or 10 ** 6, 0, 0
        dead: list[tuple] = []               # things of that colour that do not react
        track: deque = deque(maxlen=5)
        start = quiet = checked = time.perf_counter()
        last = self.eyes.screen.thumb(area)
        ended = "it was all"
        while hits < most:
            self.hands.sleep(0.004)
            now = time.perf_counter()
            if now - start > 120:
                ended = "two minutes were over"
                break
            img, actual = self.eyes.screen.crop(area)
            found = [s for s in shapes(img, actual[:2], skip, a.text, least=12, most=0.45) if not any(_inside(*s.middle, d) for d in dead)]
            if not found:
                track.clear()
                thumb = self.eyes.screen.thumb(area)
                if changed_fraction(last, thumb) > 0.0005:
                    last, quiet = thumb, now
                if now - quiet > self.IDLE:
                    ended = f"nothing more came for {self.IDLE:g} seconds"
                    break
                if now - checked > 0.4:
                    checked = now
                    if not self._same_page(marks, hwnd):
                        ended = "the page has changed"
                        break
                continue
            quiet = now
            if now - checked > 0.4:          # not on the page that came after this one
                checked = now
                if not self._same_page(marks, hwnd) or desktop.frame_rect(hwnd) != home:
                    ended = "the page has changed"
                    break
                continue
            s = min(found, key=lambda s: abs(s.middle[0] - track[-1][1]) + abs(s.middle[1] - track[-1][2])) if track else max(found, key=lambda s: _area(s.rect))
            if track and max(abs(s.middle[0] - track[-1][1]), abs(s.middle[1] - track[-1][2])) > 90:
                track.clear()                # another one, or it has jumped
            if track and now - track[-1][0] < 0.012:
                continue
            track.append((now, *s.middle))
            if len(track) < 2:
                continue
            (t0, x0, y0), (t1, x1, y1) = track[0], track[-1]
            moves = max(abs(x1 - x0), abs(y1 - y0)) > 4
            if moves and len(track) < 4:
                continue
            vx, vy = ((x1 - x0) / (t1 - t0), (y1 - y0) / (t1 - t0)) if moves else (0.0, 0.0)
            half = s.size // 2
            l, t, r, b = actual
            x = int(min(max(x1 + vx * self.LEAD, l + min(half, 12)), r - min(half, 12)))
            y = int(min(max(y1 + vy * self.LEAD, t + min(half, 12)), b - min(half, 12)))
            if not any(_inside(x, y, k) for k in skip):
                self.hands.click(x, y)
            hit = self._reacted(area, skip, a.text, s, (vx, vy), t1)
            track.clear()
            if hit:
                hits, misses = hits + 1, 0
                continue
            misses += 1
            if not moves:
                dead.append(s.rect)
            if misses >= (12 if moves else 4):
                ended = "clicks on it do nothing"
                break
        end = time.perf_counter() + 0.7      # the last one often brings the next page, and that is what the model should be shown
        while hits >= most and time.perf_counter() < end and self._same_page(marks, hwnd):
            self.hands.sleep(0.04)
        words = f"caught {hits} {a.text} thing{'s' if hits != 1 else ''}" + (f" of {a.amount}" if a.amount else "")
        if hits < most and (a.amount or not hits):
            words += f"; stopped because {ended}"
        gone = ended == "the page has changed"
        return Result("ok" if hits and (hits >= a.amount or gone) else "weak" if hits else "fail", words, after="list", look=not hits)

    def _reacted(self, area, skip, colour: str, s: Shape, speed: tuple[float, float], since: float) -> bool:
        """Is it gone from there, or somewhere else than its way would have brought it?"""
        end, clear = time.perf_counter() + 0.3, 0
        while time.perf_counter() < end:
            self.hands.sleep(0.012)
            img, actual = self.eyes.screen.crop(area)
            gone = time.perf_counter() - since
            x, y = s.middle[0] + speed[0] * gone, s.middle[1] + speed[1] * gone
            reach = max(s.size * 0.6, 14) + (60 if any(speed) else 0)
            there = any(max(abs(n.middle[0] - x), abs(n.middle[1] - y)) < reach for n in shapes(img, actual[:2], skip, colour, least=12, most=0.45))
            clear = 0 if there else clear + 1
            if clear >= 2:
                return True
        return False

    # --- watching and reading -----------------------------------------------------------------
    def do_watch(self, a: Action) -> Result:
        """Write down what lights up, appears or changes, with the time, for a model that would only see single moments of it."""
        self._ready()
        scene = self.eyes.scene()
        if not scene.window:
            return Result("fail", "no window is in front")
        hwnd, area = scene.window.hwnd, self._page(scene)
        buttons = [c for c in scene.controls if c.role in ACTIONABLE and c.role != "document" and c.name and _area(c.rect) < 0.3 * _area(area)][:60]
        skip = [c.rect for c in buttons]
        look = lambda c: self.eyes.screen.crop(c.rect)[0][::4, ::4].reshape(-1, 3).mean(axis=0)
        plain, lit = {c.id: look(c) for c in buttons}, set()
        names = {c.name for c in scene.controls if c.name}
        events: list[tuple[float, str]] = []
        start = asked = time.perf_counter()
        here: dict[str, tuple] = {}
        first = True
        while (now := time.perf_counter()) - start < a.amount:
            img, actual = self.eyes.screen.crop(area)
            seen: dict[str, tuple] = {}
            for s in shapes(img, actual[:2], skip)[:30]:
                seen[f"{s.name} at {(s.middle[0] - actual[0]) // 30 * 30},{(s.middle[1] - actual[1]) // 30 * 30}"] = s.middle
            if not first:
                for name, (x, y) in seen.items():
                    if name not in here and not any(n.split(" at ")[0] == name.split(" at ")[0] and abs(x - p[0]) + abs(y - p[1]) < 40 for n, p in here.items()):
                        events.append((now - start, name))
            here, first = seen, False
            for c in buttons:
                change = float(np.abs(look(c) - plain[c.id]).max())
                if change > 22 and c.id not in lit:
                    lit.add(c.id)
                    events.append((now - start, f'{c.role} "{c.name[:40]}" lit up'))
                elif change < 10:
                    lit.discard(c.id)
            if now - asked > 0.15:
                asked = now
                if desktop.foreground() != hwnd:
                    break
                fresh = self.eyes.scene()
                new = [c.name for c in fresh.controls if c.name and c.name not in names and not re.fullmatch(r"[\d.:,\s]+", c.name)]
                names |= set(new)
                events += [(now - start, f'it says "{n[:120]}"') for n in dict.fromkeys(new[:4])]
            if len(events) > 200:
                break
            times = [t for t, _ in events]
            if len(times) > 1 and now - start - times[-1] > max(1.2, 1.9 * max((q - p for p, q in zip(times, times[1:])), default=0)):
                break                        # it had a rhythm, and that has ended
            self.hands.sleep(0.02)
        if not events:
            return Result("weak", f"nothing changed in {time.perf_counter() - start:.0f} seconds", after="list")
        return Result("ok", f"saw {len(events)} changes", after="list", tell="What came up while you watched, in this order:\n" + "\n".join(f"{t:.1f} s: {what}" for t, what in events))

    def do_read(self, a: Action) -> Result:
        """All words of the window, also those one would have to scroll to."""
        window = desktop.foreground()
        if window and desktop.pid_of(window) in desktop.OWN_PIDS:
            window = next((x.hwnd for x in desktop.windows()), 0)
        rows: list[tuple[int, int, list[str]]] = []
        for c in self.eyes.whole(window) if window else []:
            if not c.name or c.role in ("document", "group", "table", "grid", "tabs", "list") and len(c.name) > 60:
                continue
            words, top = re.sub(r"\s+", " ", c.name + (f" = {c.value}" if c.value and c.value != c.name and c.role != "link" else "")), (c.rect[1] + c.rect[3]) // 2
            if rows and abs(rows[-1][0] - top) < 6 and c.rect[3] > c.rect[1]:
                if words not in rows[-1][2] or c.rect[0] > rows[-1][1] + 3:
                    rows[-1][2].append(words)
                rows[-1] = (rows[-1][0], max(rows[-1][1], c.rect[0]), rows[-1][2])
            else:
                rows.append((top, c.rect[0], [words]))
        lines = [" | ".join(r[2]) for r in rows]
        text = "\n".join(x for n, x in enumerate(lines) if not n or x != lines[n - 1])
        if not text:
            return Result("fail", "this window does not tell its words; use look", look=True)
        more = len(text) > 16_000
        return Result("ok", f"read {len(lines)} lines", after="list", tell="All the words in the window, also what is scrolled out of sight:\n" + text[:16_000] + ("\n(there is more)" if more else ""))

    # --- putting in order -----------------------------------------------------------------------
    def do_arrange(self, a: Action) -> Result:
        """Drag things in a row or column until they stand in this order."""
        self._ready()
        self._last_click = None
        things = [self.find(t)[0] for t in a.more]
        if len({c.key or c.rect for c in things}) < len(things):
            return Result("fail", "two of these are the same thing")
        marks, hwnd = self._marks_of(self.eyes.scene()), desktop.foreground()

        def places() -> list[Control] | None:
            """Where they are, once they have stopped moving."""
            last, end = None, time.perf_counter() + 1.5
            while time.perf_counter() < end:
                scene = self.eyes.scene()
                now = [self._same_control(scene, c) for c in things]
                if all(now):
                    if last == [c.rect for c in now]:
                        return now
                    last = [c.rect for c in now]
                self.hands.sleep(0.03)
            return None

        for n in range(2 * len(things)):
            now = places()
            if now is None:
                if n and not self._same_page(marks, hwnd):
                    return Result("ok", "they are in order; then the page changed", after="list")
                return Result("fail", "not all of these are on the screen any more", look=True)
            xs, ys = [c.center[0] for c in now], [c.center[1] for c in now]
            along = xs if max(xs) - min(xs) > max(ys) - min(ys) else ys
            slots = sorted(now, key=lambda c: along[now.index(c)])
            wrong = next((i for i, c in enumerate(now) if slots[i] is not c), None)
            if wrong is None:
                return Result("ok", "they are in order", after="list")
            (x1, y1), (x2, y2) = now[wrong].center, slots[wrong].center
            self.hands.drag(x1, y1, x2, y2)
            self.hands.sleep(0.05)
        return Result("fail", "they do not stay where they are dropped", look=True)

    def do_pairs(self, a: Action) -> Result:
        """The memory game: turn over two at a time, remember every face, by its word or by its picture, and match them."""
        self._ready()
        self._last_click = None
        scene, spots, rects, plain = self.eyes.scene(), [], [], []
        for t in a.more:
            x, y, c, _ = self._place(t)
            if not c:                        # named by its place, but perhaps an ordinary button with a word on it
                under = [n for n in scene.controls if n.role in ("button", "listitem", "image") and n.rect[0] <= x < n.rect[2] and n.rect[1] <= y < n.rect[3]]
                c = min(under, key=lambda n: _area(n.rect), default=None)
            l, top, r, b = c.rect if c else (x - 30, y - 30, x + 30, y + 30)
            dx, dy = (r - l) // 6, (b - top) // 6
            spots.append((x, y))
            rects.append((l + dx, top + dy, r - dx, b - dy))
            plain.append(c)
        if len(set(spots)) < len(spots):
            return Result("fail", "two of these are the same card")
        if spots:                            # the pointer over a card may change how it looks
            self.hands.move(spots[0][0], max(self._page(scene)[1] + 3, 0))
            self.hands.sleep(0.2)
        view = lambda i: self.eyes.screen.crop(rects[i])[0].astype(np.int16)
        differ = lambda p, q: 1.0 if p.shape != q.shape else float((np.abs(p - q).max(axis=2) > 40).mean())
        backs = [view(i) for i in range(len(spots))]
        marks, hwnd = self._marks_of(scene), desktop.foreground()

        def word(i: int) -> str:
            c = plain[i]
            if not c:
                return ""
            now = next((n for n in self.eyes.scene().controls if n.role == c.role and n.rect == c.rect), None)
            return now.name if now and now.name != c.name else ""

        def turn(i: int):
            """Click it and return its face, once it is turned over completely."""
            for _ in range(3):
                self.hands.click(*spots[i])
                end, last = time.perf_counter() + 0.7, None
                while time.perf_counter() < end:
                    self.hands.sleep(0.03)
                    if name := word(i):
                        return name
                    now = view(i)
                    if differ(now, backs[i]) > 0.03 and last is not None and differ(now, last) < 0.005 and not (plain[i] and time.perf_counter() < end - 0.4):
                        return now
                    last = now
                self.hands.sleep(0.4)        # it does not listen yet
            return None

        def alike(p, q) -> bool:
            if isinstance(p, str) or isinstance(q, str):
                return isinstance(p, str) and isinstance(q, str) and p == q
            return differ(p, q) < 0.2 * min(differ(p, backs[0]), differ(q, backs[0]))       # measured by how much a face differs from a back

        def covered(i: int) -> bool:
            return not word(i) and differ(view(i), backs[i]) < 0.03

        faces: dict[int, object] = {}
        left, turns, start = list(range(len(spots))), 0, time.perf_counter()
        names = [c.name if c else "" for c in plain]
        back = max(set(names), key=names.count)
        if names.count(back) > 2:            # what shows its word already has been matched before
            left = [i for i in left if names[i] == back]
        stuck = 0
        open_before = len(spots) - len(left)
        while left and time.perf_counter() - start < 180:
            known = next(((i, j) for i in left for j in left if i < j and i in faces and j in faces and alike(faces[i], faces[j])), None)
            unknown = [i for i in left if i not in faces]
            if not known and not unknown:
                return Result("fail", f"found {(len(spots) - len(left)) // 2} pairs, but no two of the rest are alike", look=True)
            one = known[0] if known else unknown[0]
            face = turn(one)
            if face is None:
                if not self._same_page(marks, hwnd):
                    break
                left.remove(one)             # matched before, or no card at all
                stuck += 1
                if stuck > 2 and not turns:
                    return Result("fail", "these cards do not turn over", look=True)
                continue
            faces[one] = face
            two = known[1] if known else next((j for j in left if j != one and j in faces and alike(faces[j], face)), None)
            if two is None:
                two = next((j for j in unknown if j != one), None)
            if two is None:
                return Result("fail", "the last card has no partner", look=True)
            face = turn(two)
            turns += 1
            if face is None and self._same_page(marks, hwnd):
                if len(left) == 2 or known:  # matched cards may vanish at once
                    left = [i for i in left if i not in (one, two)]
                    continue
                return Result("fail", "a card did not turn over", look=True)
            if face is None:
                left = []
                break
            faces[two] = face
            if alike(faces[one], face):
                left = [i for i in left if i not in (one, two)]
                continue
            end = time.perf_counter() + 4    # until both lie face down again
            while time.perf_counter() < end and not (covered(one) and covered(two)):
                self.hands.sleep(0.03)
        end = time.perf_counter() + 0.6
        while time.perf_counter() < end and self._same_page(marks, hwnd):
            self.hands.sleep(0.04)
        return Result("ok", f"found all {(len(spots) - open_before - stuck) // 2} pairs in {turns} turns", after="list") if not left else Result("weak", "not all pairs were found in time", look=True)

    def do_follow(self, a: Action) -> Result:
        """Drag something along a painted way: a track, a tunnel or a maze."""
        self._ready()
        self._last_click = None
        x1, y1, _, scene = self._place(a.target)
        x2, y2, _, _ = self._place(a.target2)
        img, actual = self.eyes.screen.crop(self._page(scene))
        l, t = actual[:2]
        way = find_way(img, (x1 - l, y1 - t), (x2 - l, y2 - t))
        if not way:
            return Result("fail", "no way without a wall was found between these two; look, and drag through points of your own", look=True)
        way = [(x + l, y + t) for x, y in way]
        picture = self._picture(scene)
        result = self._react(scene, picture, lambda: self.hands.drag(x1, y1, x2, y2, *way[1:-1]))
        result.after = "picture" if result.status == "weak" and self.view else "list"
        return result

    def do_slide(self, a: Action) -> Result:
        """Solve a sliding puzzle by clicking the tiles beside the gap."""
        self._ready()
        self._last_click = None
        want, tiles = a.words, [n for n in a.words if n != "-"]

        def read() -> tuple[tuple, list[tuple[int, int]], int] | None:
            """What stands where now, the middle of every square, and how many there are in a row."""
            found = {}
            for c in self.eyes.scene().controls:
                if c.name in tiles and c.role in ("button", "text", "custom", "listitem", "cell", "group") and c.rect[2] - c.rect[0] > 20:
                    if c.name not in found or _area(c.rect) > _area(found[c.name].rect):
                        found[c.name] = c
            if len(found) < len(tiles):
                return None
            size = min(min(c.rect[2] - c.rect[0], c.rect[3] - c.rect[1]) for c in found.values())

            def lines(values: list[int]) -> list[int]:
                out: list[int] = []
                for v in sorted(values):
                    if not out or v - out[-1] > size * 0.6:
                        out.append(v)
                return out
            across, down = lines([c.center[0] for c in found.values()]), lines([c.center[1] for c in found.values()])
            if len(across) * len(down) != len(want):
                return None
            near = lambda v, all_: min(range(len(all_)), key=lambda i: abs(all_[i] - v))
            at = {(near(c.center[1], down), near(c.center[0], across)): name for name, c in found.items()}
            if len(at) != len(tiles):
                return None
            squares = [(r, q) for r in range(len(down)) for q in range(len(across))]
            return tuple(at.get(s, "-") for s in squares), [(across[q], down[r]) for r, q in squares], len(across)

        board = read()
        if not board:
            return Result("fail", "these tiles do not stand on the screen as a board with one gap", look=True)
        now, middle, wide = board
        if now == want:
            return Result("fail", "the tiles stand like that already. Write the order in which they should stand in the end, not how they stand now")
        moves = solve_tiles(now, want, wide)
        if moves is None:
            return Result("fail", "from here these tiles cannot be brought into that order")
        for n, name in enumerate(moves):
            state = list(now)
            i, gap = state.index(name), state.index("-")
            self.hands.click(*middle[i])
            state[i], state[gap] = "-", name
            now, end = tuple(state), time.perf_counter() + 1.0
            while time.perf_counter() < end:
                self.hands.sleep(0.02)
                fresh = read()
                if fresh and fresh[0] == now or not fresh and n == len(moves) - 1:
                    break
            else:
                return Result("fail", f'the tile "{name}" did not move', look=True)
        self.hands.sleep(0.5)
        return Result("ok", f"solved in {len(moves)} moves", after="list")

    # --- steering -----------------------------------------------------------------------------
    def do_steer(self, a: Action) -> Result:
        """Lead a snake over its board with the arrow keys, to one thing after the other, around its own tail."""
        self._ready()
        self._last_click = None
        scene = self.eyes.scene()
        if not scene.window:
            return Result("fail", "no window is in front")
        hwnd, marks, area = scene.window.hwnd, self._marks_of(scene), self._page(scene)
        board = self._board(area, a.words[1])
        if not board:
            return Result("fail", f"no board with a {a.words[1]} thing on it was found", look=True)
        left, top, cell, wide, high = board
        way = None                           # where the snake is going
        body: set = set()
        head = target = None
        eaten = 0
        start = moved = checked = time.perf_counter()
        while time.perf_counter() - start < 150:
            self.hands.sleep(0.008)
            now = time.perf_counter()
            if now - checked > 0.5:
                checked = now
                if not self._same_page(marks, hwnd):
                    return Result("ok", f"got {eaten + 1 if eaten < a.amount else eaten}; then the page changed", after="list")
            img, _ = self.eyes.screen.crop((left, top, left + int(cell * wide), top + int(cell * high)))
            codes = colours(img[int(cell / 2)::1][:, int(cell / 2)::1])
            grid = {}
            for cy in range(high):
                for cx in range(wide):
                    i, j = int(cy * cell), int(cx * cell)
                    if i < codes.shape[0] and j < codes.shape[1]:
                        grid[cx, cy] = int(codes[i, j])
            goal = next((p for p, c in grid.items() if c == CODES[a.words[1]]), None)
            snake = {p for p, c in grid.items() if c == CODES[a.words[0]]}
            if not goal or not snake:
                continue                     # between two pictures
            if target and goal != target and head and max(abs(head[0] - target[0]), abs(head[1] - target[1])) <= 1:
                eaten += 1
                if eaten >= a.amount:
                    return Result("ok", f"got {eaten}", after="list")
            changed = goal != target
            target = goal
            new = snake - body
            if len(new) == 1 and body and len(snake & body) >= len(body) - 2:
                spot = next(iter(new))
                if head and abs(spot[0] - head[0]) + abs(spot[1] - head[1]) == 1:
                    way = spot[0] - head[0], spot[1] - head[1]
                elif way is None or head is None:
                    back = [d for d in ARROWS.values() if (spot[0] - d[0], spot[1] - d[1]) in body]
                    way = back[0] if len(back) == 1 else way
                head, moved, changed = spot, now, True
            elif new or not body:
                if now - moved > 0.05 or not body:
                    head, way, moved, changed = None, None, now, False      # it began again
                    self._set_off(snake, goal, wide, high)
            elif now - moved > 1.6:          # it stands still
                moved = now
                self._set_off(snake, goal, wide, high)
            body = snake
            if head and changed:
                d = self._next_step(head, goal, snake, way, wide, high)
                if d and d != way:
                    self.hands.press(next(k for k, v in ARROWS.items() if v == d))
        return Result("weak" if eaten else "fail", f"got {eaten} in 150 seconds", after="list")

    def _set_off(self, snake: set, goal: tuple, wide: int, high: int) -> None:
        """Any first step across the body is allowed, whichever end is the head; and that step shows which one it is."""
        lying = len({y for _, y in snake}) == 1
        x = sum(p[0] for p in snake) / len(snake)
        y = sum(p[1] for p in snake) / len(snake)
        if lying:
            up = goal[1] < y or goal[1] == y and y > high / 2
            self.hands.press("up" if up else "down")
        else:
            self.hands.press("left" if goal[0] < x or goal[0] == x and x > wide / 2 else "right")

    @staticmethod
    def _next_step(head: tuple, goal: tuple, body: set, way: tuple | None, wide: int, high: int) -> tuple | None:
        """The first step of the shortest way that does not run into anything; when there is none, the one with the most room."""
        free = lambda p: 0 <= p[0] < wide and 0 <= p[1] < high and p not in body
        steps = [d for d in ARROWS.values() if way is None or d != (-way[0], -way[1])]
        best, most = None, -1
        shortest: dict = {}
        for d in steps:
            first = head[0] + d[0], head[1] + d[1]
            if not free(first):
                continue
            seen, todo, reach = {first: 1}, deque([first]), None
            while todo:
                p = todo.popleft()
                if p == goal and reach is None:
                    reach = seen[p]
                for k in ARROWS.values():
                    q = p[0] + k[0], p[1] + k[1]
                    if q not in seen and free(q):
                        seen[q] = seen[p] + 1
                        todo.append(q)
            if reach is not None:
                shortest[d] = reach
            if len(seen) > most:
                best, most = d, len(seen)
        if shortest:
            return min(shortest, key=lambda d: (shortest[d], d != way))
        return best

    def _board(self, area, colour: str) -> tuple[int, int, float, int, int] | None:
        """The squares of a board: left, top, size of a square, how many across and down. Told by the plain ground around the thing on it."""
        img, actual = self.eyes.screen.crop(area)
        found = shapes(img, actual[:2], (), colour, least=10, most=0.3)
        if not found:
            return None
        s = max(found, key=lambda s: _area(s.rect))
        x, y = s.rect[0] - actual[0] + 1, s.rect[1] - actual[1] + 1        # the corner beside a round thing
        ground = None
        for dx, dy in ((0, 0), (s.size - 3, 0), (0, s.size - 3), (s.size - 3, s.size - 3), (-6, s.size // 2)):
            px, py = min(max(x + dx, 0), img.shape[1] - 1), min(max(y + dy, 0), img.shape[0] - 1)
            if not colours(img[py:py + 1, px:px + 1])[0, 0]:
                ground = img[py, px].astype(np.int16)
                break
        if ground is None:
            return None
        same = np.abs(img.astype(np.int16) - ground).max(axis=2) <= 3
        across, down = same.sum(axis=0), same.sum(axis=1)
        xs, ys = np.nonzero(across > 0.25 * across.max())[0], np.nonzero(down > 0.25 * down.max())[0]
        l, r, t, b = int(xs[0]), int(xs[-1]) + 1, int(ys[0]), int(ys[-1]) + 1
        wide, high = round((r - l) / (s.size + 2)), round((b - t) / (s.size + 2))
        if wide < 4 or high < 4:
            return None
        return l + actual[0], t + actual[1], (r - l) / wide, wide, high
