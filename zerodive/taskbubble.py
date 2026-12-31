"""The ongoing-task bubble: a restrained grey companion card at the bottom of the screen.

It is painted on its own click-through ink canvas, so it never takes a click or the keyboard and is left out of
ZeroDive's own screen reads. It follows the bar's own material instead of simulated glass: the same near-opaque
grey surface, no sheen and no coloured body. While a task runs it shows a small blue dot with the live status, the
elapsed time, the request and up to three relevant subtasks (finished ones ticked in mint, the active one marked in
blue). When the task completes, the card folds in 0.28 s into a compact 158x36 grey pill with a mint tick and
"Task completed", holds for 1.35 s and then fades and slides away; a stopped or failed task just fades out.
"""
from __future__ import annotations

import time

from . import ink
from .system import desktop

SURFACE, WHITE, DIM, DONE_TEXT, NEXT_TEXT, BLUE, MINT = 0x585858, 0xFFFFFF, 0xD2D2D2, 0xAFAFAF, 0xBDBDBD, 0x92C7F9, 0x8EDBA5


def clock(seconds: float) -> str:
    """Elapsed time as m:ss."""
    total = max(0, int(seconds))
    return f"{total // 60}:{total % 60:02d}"


def visible_todos(todos, limit: int = 3) -> tuple[list[tuple[str, bool]], int]:
    """The subtasks worth showing (at most `limit`) and how many are hidden. The active (first open) step stays in view."""
    items = list(todos or [])
    if len(items) <= limit:
        return items, 0
    first_open = next((i for i, (_, done) in enumerate(items) if not done), len(items))
    start = max(0, min(first_open - limit // 2, len(items) - limit))
    return items[start:start + limit], len(items) - limit


def _status(app) -> str:
    panel = getattr(app, "panel", None)
    if getattr(app, "waiting", "") == "confirm":
        return "Waiting for your permission"
    if getattr(app, "waiting", "") == "ask":
        return "Waiting for your answer"
    if getattr(panel, "shown", False):
        return "Paused for the settings"
    if getattr(app, "typing", 0.0):
        return "Paused while you type"
    if getattr(app, "paused", False):
        return "Paused, the mouse is yours"
    if getattr(app, "timer", ""):
        return str(app.timer)
    if getattr(app, "general", ""):
        return str(app.general)
    if getattr(app, "pondering", False):
        return "Thinking\u2026"
    return "Working\u2026"


def _queued(app) -> int:
    """How many more requests are waiting in the line behind the running one."""
    jobs = getattr(app, "jobs", None)
    if jobs is None:
        return 0
    try:
        return sum(1 for job in list(jobs.queue) if isinstance(job, tuple) and len(job) > 2)
    except Exception:  # noqa: BLE001 - a status read must never break the bubble
        return 0


def snapshot(app, now: float | None = None) -> dict | None:
    """What the bubble should show right now, or None when no task is ongoing."""
    if not (getattr(app, "busy", False) or getattr(app, "general", "") or getattr(app, "waiting", "")):
        return None
    now = time.perf_counter() if now is None else now
    agent = getattr(app, "agent", None)
    todo = [(str(words), bool(done)) for words, done in (getattr(agent, "todo", None) or [])][:30]
    task = " ".join(str(getattr(app, "doing", "") or "").split())
    since = getattr(app, "task_since", None)
    elapsed = max(0, int(now - since)) if isinstance(since, (int, float)) else 0
    return {"task": task or "Working on your request\u2026", "status": _status(app), "todos": todo,
            "queued": _queued(app), "elapsed": elapsed}


def _out(k: float) -> float:
    """Cubic ease-out."""
    k = max(0.0, min(1.0, k))
    return 1 - (1 - k) ** 3


class TaskBubble:
    """The grey companion card, painted with GDI+ (ink.Canvas) and repositioned as the bar's monitor changes."""

    UNITS = 300          # width of the running card, the same as the idle bar
    DONE_UNITS = 158     # width of the "Task completed" pill
    HEIGHT_DONE = 36     # height of the completed pill, the same as the idle bar
    MAX_HEIGHT = 140     # room for the status row, the task line and three subtasks
    MARGIN = 10          # transparent room around the bubble for its shadow
    BOTTOM = 18          # distance from the bottom edge of the monitor area
    RADIUS = 16
    MAX_TODOS = 3        # subtasks shown at once (the active one always stays in view)
    MORPH = 0.28         # the running card folds into the "Task completed" pill
    HOLD = 1.35          # the completed pill stays this long
    FADE = 0.20          # then it fades and slides away
    SLIDE = 6            # units it slides down while fading

    def __init__(self, app):
        self.app = app
        self.unit = app.unit
        self.px = lambda n: round(n * app.unit)
        self.canvas = None
        self.visible = False
        self.rect: tuple[int, int, int, int] | None = None
        self.state = "hidden"            # "hidden", "task", "done" (folding into "Task completed") or "closing"
        self.last: dict | None = None    # the last snapshot, kept through the completion / fade transition
        self.outcome = ""                # the status of the task that just ended ("done", "stopped", "failed", ...)
        self._key = None
        self._t0 = 0.0                   # when the completion / closing transition began
        self._settled = False            # the completed pill has been painted at full size

    def _make(self) -> None:
        wide, high, m = self.px(self.UNITS), self.px(self.MAX_HEIGHT), self.px(self.MARGIN)
        self.canvas = ink.Canvas(0, 0, wide + 2 * m, high + 2 * m)

    def hide(self) -> None:
        if self.visible and self.canvas is not None:
            self.canvas.visible(False)
        self.visible, self.rect, self._key = False, None, None
        self.state, self.last = "hidden", None

    def close(self) -> None:
        self.hide()
        self.canvas = None

    def finished(self, status: str) -> None:
        """The running task ended with this outcome ("done", "stopped", "failed", "denied", "cancelled", ...)."""
        self.outcome = str(status or "")

    def update(self, snap: dict | None, now: float | None = None) -> None:
        """Show the running task, or, when it just ended, start the completion (done) or plain fade-out transition."""
        now = time.perf_counter() if now is None else now
        if snap is None:
            if self.state == "task" and self.last is not None:
                self._t0, self._settled = now, False
                self.state = "done" if self.outcome == "done" else "closing"
                self.outcome = ""
                self._frame(now)
            return
        self.outcome = ""
        key = (snap["task"], snap["status"], tuple(snap["todos"]), snap["queued"], snap["elapsed"])
        if self.state == "task" and self.visible and key == self._key:
            return
        self.state, self.last, self._key = "task", snap, key
        try:
            self._paint(snap, 1.0, 0.0, None, now)
        except Exception:  # noqa: BLE001 - the bubble is a convenience and must never break the bar
            self.hide()

    def tick(self, now: float | None = None) -> None:
        """Advance the completion / fade-out transition; called from the window's animation tick."""
        if self.state in ("done", "closing"):
            self._frame(time.perf_counter() if now is None else now)

    def _frame(self, now: float) -> None:
        snap = self.last
        if snap is None:
            self.hide()
            return
        t = max(0.0, now - self._t0)
        try:
            if self.state == "done":
                if t < self.MORPH:
                    self._paint(snap, 1.0, 0.0, t / self.MORPH, now)
                elif t < self.MORPH + self.HOLD:
                    if not self._settled:
                        self._settled = True
                        self._paint(snap, 1.0, 0.0, 1.0, now)
                else:
                    p = (t - self.MORPH - self.HOLD) / self.FADE
                    if p >= 1.0:
                        self.hide()
                        return
                    self._paint(snap, 1.0 - p, self.px(self.SLIDE) * p * p, 1.0, now)
            else:
                p = t / self.FADE
                if p >= 1.0:
                    self.hide()
                    return
                self._paint(snap, 1.0 - p, self.px(self.SLIDE) * p * p, None, now)
        except Exception:  # noqa: BLE001 - never let the transition throw into the animation loop
            self.hide()

    def _fit(self, text: str, size: int, wide: float) -> str:
        """One line of text, cut with an ellipsis when it is wider than `wide`."""
        text = " ".join(str(text or "").split())
        if not text:
            return ""
        c = self.canvas
        if c.measure(text, size, 100000)[0] <= wide:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if c.measure(text[:mid].rstrip() + "\u2026", size, 100000)[0] <= wide:
                lo = mid
            else:
                hi = mid - 1
        return (text[:lo].rstrip() or text[:1]) + "\u2026"

    def _paint(self, snap: dict, fade: float = 1.0, dy: float = 0.0, morph: float | None = None, now: float | None = None) -> None:
        """Paint the bubble: the running card (morph is None) or the fold into the completed pill (0..1)."""
        if self.canvas is None:
            self._make()
        c, px = self.canvas, self.px
        fade = max(0.0, min(1.0, float(fade)))
        w_task, hmax, m = px(self.UNITS), px(self.MAX_HEIGHT), px(self.MARGIN)
        w_done, h_done = px(self.DONE_UNITS), px(self.HEIGHT_DONE)
        mon = desktop.monitor_rect(self.app.x + self.app.wide // 2, self.app.y + self.app.high // 2)
        centre = (mon[0] + mon[2]) // 2
        bottom = mon[3] - px(self.BOTTOM)
        c.move(centre - w_task // 2 - m, bottom - m - hmax)   # the window never moves; the bubble inside it does
        c.clear()                                             # every frame starts with a transparent canvas
        pad_x, pad_y = px(14), px(9)
        size_meta, size_title, size_todo, size_done = px(11), px(13), px(11.5), px(13)
        _, meta_h = c.measure("Ag", size_meta, 100000)
        _, title_h = c.measure("Ag", size_title, 100000)
        _, todo_h = c.measure("Ag", size_todo, 100000)
        _, done_h = c.measure("Task completed", size_done, 100000)
        todos = list(snap.get("todos") or [])
        shown, hidden = visible_todos(todos, self.MAX_TODOS)
        n = len(shown)
        row_h = px(19)
        high_task = pad_y + meta_h + px(4) + title_h + ((px(6) + n * row_h) if n else 0) + pad_y

        def A(alpha: float) -> int:
            return int(round(max(0.0, min(255.0, alpha)) * fade))

        completed = morph is not None
        old_alpha, new_alpha, geo = 1.0, 0.0, 0.0
        if completed:
            k = max(0.0, min(1.0, float(morph)))
            old_alpha = max(0.0, 1.0 - k / 0.32)          # the running card fades out in the first ~90 ms
            geo = _out((k - 0.26) / 0.74)                 # then the card folds (width and height) with cubic ease-out
            new_alpha = max(0.0, min(1.0, (k - 0.5) / 0.5))   # the tick and "Task completed" arrive in the last ~140 ms
            w = round(w_task + (w_done - w_task) * geo)
            high = round(high_task + (h_done - high_task) * geo)
            radius = min(px(self.RADIUS + 2 * geo), high / 2)
        else:
            w, high, radius = w_task, high_task, px(self.RADIUS)
        left, top = centre - w // 2, bottom - high + dy

        # The bar's own restrained material: near-opaque neutral grey, no sheen, no coloured body, a soft two-step shadow.
        for grow, drop, strength in ((px(5), px(3), 9), (px(2), px(2), 18)):
            c.fill((left - grow, top - grow + drop, left + w + grow, bottom + grow + drop), 0x000000, A(strength), radius + grow)
        c.fill((left - px(1), top - px(1), left + w + px(1), bottom + px(1)), WHITE, A(18), radius + px(1))
        c.fill((left, top, left + w, bottom), SURFACE, A(250), radius)

        if old_alpha > 0.01:                              # the running card: status row, task, up to three subtasks
            ya = fade * old_alpha
            tx0, tinner = centre - w_task // 2 + pad_x, w_task - 2 * pad_x
            y = top + pad_y
            mid = y + meta_h / 2
            c.fill((tx0, mid - px(3), tx0 + px(6), mid + px(3)), BLUE, A(255 * old_alpha), px(3))
            status = snap["status"]
            if snap.get("queued"):
                status += f" \u00b7 {snap['queued']} waiting"
            right_bits = []
            if hidden:
                right_bits.append(f"+{hidden} more")
            right_bits.append(clock(snap["elapsed"]))
            right = "  \u00b7  ".join(right_bits)
            right_w = c.measure(right, size_meta, 100000)[0]
            c.words(right, centre + w_task // 2 - pad_x - right_w, y, size_meta, right_w + px(4), DIM, 0.92 * ya)
            status = self._fit(status, size_meta, max(10, tinner - px(11) - right_w - px(14)))
            c.words(status, tx0 + px(11), y, size_meta, tinner - px(11), DIM, 0.92 * ya)

            y += meta_h + px(4)
            c.words(self._fit(snap["task"], size_title, tinner), tx0, y, size_title, tinner + px(4), WHITE, 0.97 * ya)
            y += title_h
            if n:
                y += px(6)
                first_open = next((i for i, (_, done) in enumerate(shown) if not done), -1)
                for i, (words, done) in enumerate(shown):
                    row_mid = y + row_h / 2
                    if done:                               # mint tick, dim label
                        c.line([(tx0 + px(1), row_mid + px(0.3)), (tx0 + px(3.3), row_mid + px(2.6)),
                                (tx0 + px(9), row_mid - px(2.4))], MINT, max(1.8, px(1.7)), int(255 * ya))
                        label_col, label_alpha = DONE_TEXT, 0.82
                    elif i == first_open:                  # the active step: blue dot, white label
                        c.fill((tx0 + px(1.5), row_mid - px(2.75), tx0 + px(7), row_mid + px(2.75)), BLUE,
                               int(255 * ya), px(2.75))
                        label_col, label_alpha = WHITE, 0.96
                    else:                                  # upcoming: muted dot and text
                        c.fill((tx0 + px(2.5), row_mid - px(1.75), tx0 + px(6), row_mid + px(1.75)), DIM,
                               int(70 * ya), px(1.75))
                        label_col, label_alpha = NEXT_TEXT, 0.72
                    c.words(self._fit(words, size_todo, tinner - px(15)), tx0 + px(15), y + (row_h - todo_h) / 2,
                            size_todo, tinner - px(15) + px(4), label_col, label_alpha * ya)
                    y += row_h

        if completed and new_alpha > 0.01:                # the compact grey pill: mint tick and "Task completed"
            ya = fade * new_alpha
            cy = top + high / 2
            label = "Task completed"
            tw = c.measure(label, size_done, 100000)[0]
            tick = px(14) * (0.85 + 0.15 * new_alpha)
            gap = px(8)
            start = centre - (tick + gap + tw) / 2
            c.line([(start + tick * 0.06, cy + tick * 0.02), (start + tick * 0.36, cy + tick * 0.32),
                    (start + tick * 0.94, cy - tick * 0.34)], MINT, max(2.0, px(2.2)), int(255 * ya))
            c.words(label, start + tick + gap, cy - done_h / 2, size_done, tw + px(4), WHITE, 0.97 * ya)

        c.show()
        if not self.visible:
            c.visible(True)
            self.visible = True
        self.rect = (int(left), int(round(top)), int(left + w), int(bottom))
