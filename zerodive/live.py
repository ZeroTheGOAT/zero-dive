"""Local foreground sampling and task-scoped visual checks."""
from __future__ import annotations

import base64
import io
import threading
import time
from typing import NamedTuple

import numpy as np

from .eyes import changed_fraction
from .system import desktop

INTERVAL = 1 / 3          # between two looks at the whole window while nothing is asked, and two comparisons
LOOK = INTERVAL / 3       # while a task watches, or waits for the model
SEND = 1 / 4              # between two pictures for the model
AFTER_INPUT = 0.100
RETRY_AFTER = 1.0


def sample(rgb):
    # Bound the comparison cost even on a 4K display. Copy so the thumbnail
    # never keeps a full desktop buffer alive.
    step = max(1, max(rgb.shape[:2]) // 240)
    return rgb[::step, ::step].astype(np.int16)


def different(before, now):
    """Keep small, localized changes such as a new target even on a large window."""
    if before.shape != now.shape:
        return True
    mask = np.abs(before - now).max(axis=2) > 24
    count = np.count_nonzero(mask)
    if count >= mask.size * 0.004:
        return True
    if count < 9:
        return False
    # Nine changed samples in any 8 by 8 tile. Include partial tiles at the edges.
    rows = np.add.reduceat(mask, np.arange(0, mask.shape[0], 8), axis=0)
    return bool((np.add.reduceat(rows, np.arange(0, mask.shape[1], 8), axis=1) >= 9).any())


def without(small, rect, places):
    """The thumbnail with these places of the screen blanked."""
    if not places:
        return small
    small = small.copy()
    across, down = small.shape[1] / (rect[2] - rect[0]), small.shape[0] / (rect[3] - rect[1])
    for l, t, r, b in places:
        small[max(int((t - rect[1]) * down) - 1, 0):max(int((b - rect[1]) * down) + 2, 0), max(int((l - rect[0]) * across) - 1, 0):max(int((r - rect[0]) * across) + 2, 0)] = 0
    return small


def moving(before, now, rect):
    """The place on the screen that changes between two looks right after each other, or None."""
    if before.shape != now.shape:
        return None
    ys, xs = np.nonzero(np.abs(before - now).max(axis=2) > 24)
    if len(xs) < 9:
        return None
    across, down = (rect[2] - rect[0]) / now.shape[1], (rect[3] - rect[1]) / now.shape[0]
    return rect[0] + xs.min() * across, rect[1] + ys.min() * down, rect[0] + (xs.max() + 1) * across, rect[1] + (ys.max() + 1) * down


class Still(NamedTuple):
    at: float
    small: np.ndarray
    picture: np.ndarray


class Film:
    """What moved between two pictures that the model gets: where a thing went, a message that came and was gone again.
    It costs no request. Looks that are like the one before are not kept, so of a window that stands still there is nothing to tell."""
    KEPT, EDGE = 12, 640

    def __init__(self):
        self.stills: list[Still] = []

    def add(self, at, rgb, small):
        stills = self.stills
        if stills and not different(stills[-1].small, small):
            return
        if len(stills) >= self.KEPT:
            stills = stills[::2]                 # the older ones get rarer, and the film still begins where it began
        step = max(1, -(-max(rgb.shape[:2]) // self.EDGE))
        self.stills = [*stills, Still(at, small, rgb[::step, ::step].copy())]        # a new list: another thread may be reading the old one

    def between(self, first, last, most=3):
        """At most this many pictures, oldest first, as (seconds ago, JPEG). How it was before and how it is now are sent anyway and do not count."""
        found = [s for s in self.stills if different(first, s.small) and different(last, s.small)]
        if len(found) > most:
            found = [found[round(i * (len(found) - 1) / (most - 1))] for i in range(most)]
        now, told = time.perf_counter(), []
        for s in found:
            from PIL import Image
            buf = io.BytesIO()
            Image.fromarray(s.picture).save(buf, "JPEG", quality=70)
            told.append((now - s.at, base64.b64encode(buf.getvalue()).decode()))
        return told


class LocalFrame(NamedTuple):
    hwnd: int
    rect: tuple
    captured: float
    pixels: np.ndarray
    changed: float


class ForegroundStream:
    """One app-owned capture clock. Only the latest thumbnail survives each tick."""

    def __init__(self, screen, enabled):
        self.screen, self.enabled = screen, enabled
        self.stop = threading.Event()
        self.frame = None
        self.count = 0
        self.times = ()
        self.watcher = None                  # of a running task: it gets every look, and while there is one the looks come faster
        self.worker = threading.Thread(target=self._run, daemon=True, name="ZeroDive foreground")
        self.worker.start()

    def _capture(self, capture):
        hwnd = desktop.foreground()
        if not hwnd or desktop.pid_of(hwnd) in desktop.OWN_PIDS:
            self.frame = None
            return
        l, t, r, b = desktop.frame_rect(hwnd)
        x, y, w, h = desktop.virtual_screen()
        rect = max(x, l), max(y, t), min(x + w, r), min(y + h, b)
        if rect[0] >= rect[2] or rect[1] >= rect[3]:
            self.frame = None
            return
        started = time.perf_counter()
        rgb = np.asarray(capture.grab(rect))[:, :, 2::-1]
        small = sample(self.screen._blank(rgb, rect))
        if self.stop.is_set() or not self.enabled() or desktop.foreground() != hwnd:
            self.frame = None
            return
        if watcher := self.watcher:
            watcher(hwnd, rect, started, rgb, small)
        prior = self.frame
        if prior and prior[:2] == (hwnd, rect) and started - prior.captured < 0.9 * INTERVAL:
            return                           # what is compared with this frame needs the longer step between two of them
        changed = started
        if prior and prior[:2] == (hwnd, rect) and not different(prior.pixels, small):
            changed = prior.changed
        self.frame = LocalFrame(hwnd, rect, started, small, changed)
        self.count += 1
        self.times = (*self.times[-9:], started)

    def _run(self):
        import mss
        while not self.stop.is_set():
            if not self.enabled():
                self.frame, self.times = None, ()
                self.stop.wait(INTERVAL)
                continue
            try:
                with (mss.MSS() if hasattr(mss, "MSS") else mss.mss()) as capture:
                    due = time.perf_counter()
                    while not self.stop.wait(max(0, due - time.perf_counter())) and self.enabled():
                        self._capture(capture)
                        step = LOOK if self.watcher else INTERVAL
                        due += step
                        now = time.perf_counter()
                        if due < now:
                            due += (int((now - due) / step) + 1) * step
            except (OSError, ValueError, mss.exception.ScreenShotError):
                self.frame, self.times = None, ()
                self.stop.wait(INTERVAL)

    def fps(self):
        times = self.times
        if len(times) < 2 or time.perf_counter() - times[-1] > 2 * INTERVAL:
            return 0
        return (len(times) - 1) / (times[-1] - times[0])

    def close(self):
        self.stop.set()
        self.worker.join(timeout=0.3)
        self.frame, self.times = None, ()


class LiveVision:
    def __init__(self):
        self.next_send = 0.0
        self.previous = self.window = None
        self.observer = None
        self.last_input = None
        self.last_command = ""
        self.input_number = 0
        self.pending_input = False
        self.observed = 0.0
        self.same = False

    def acted(self, when, command):
        """Track delivery separately from model calls, checks and waiting."""
        self.last_input = when
        self.last_command = command
        self.input_number += 1
        self.pending_input = True

    def defer_repeat(self, command):
        """An old observation cannot authorize a retry just because decoding took time."""
        if (self.last_input is None or not self.same or self.last_command != command
                or self.observed >= self.last_input + RETRY_AFTER):
            return False
        self.next_send = max(self.next_send, self.last_input + RETRY_AFTER)
        return True

    def timing(self):
        if self.last_input is None or self.observed < self.last_input:
            return ""
        age = self.observed - self.last_input
        return f"observed {age:.2f}s after input {self.input_number}" + (
            ", no visible change since the preceding image" if self.same else "")

    def observe(self, screen, window, view):
        """Keep sampling the same region across model calls and local actions."""
        p = self.observer
        if (p and p.window.hwnd == window.hwnd and p.window.rect == window.rect
                and p.rect == view.rect and p.worker.is_alive()):
            p.original = sample(view.image)
            p.latest = None
            p.since = time.perf_counter()
            p.film = Film()
            p.rest(False)
        else:
            self.close()
            self.observer = PendingFrame(screen, window, view)
        return self.observer

    def close(self):
        if self.observer:
            self.observer.close()
            self.observer = None

    def pace(self, sleep):
        due = self.next_send
        if self.pending_input:
            due = max(due, self.last_input + AFTER_INPUT)
        delay = due - time.perf_counter()
        if delay > 0:
            sleep(delay)

    def sent(self):
        self.next_send = time.perf_counter() + SEND

    def rest(self, resting=True):
        """While a step runs nobody needs the faster looks."""
        if self.observer and hasattr(self.observer, "rest"):
            self.observer.rest(resting)

    def moved(self, window):
        """Small pictures of what went on since the last picture that the model got, as (seconds ago, JPEG). It is called before the new one is observed."""
        p = self.observer
        if not p or not window or p.window.hwnd != window.hwnd or p.window.rect != window.rect or self.previous is None or self.previous.shape != p.original.shape:
            return []
        return p.film.between(p.original, self.previous)

    def again(self):
        """The last request was given up, so the next one may go out at once, with the same picture."""
        self.next_send, self.window = 0.0, None

    def changed(self, window, rgb, force=False):
        self.observed = time.perf_counter()
        small = sample(rgb)
        self.same = self.window == window and not different(self.previous, small)
        if self.same and not (force or self.pending_input):
            return False
        self.pending_input = False
        self.previous, self.window = small, window
        return True

    def wait_for_change(self, hands, seconds, clocks=(), same=lambda: True, tells=False):
        """Watch locally until the observed window changes or a short poll expires. `clocks`: places where only the time passes. `same`: whether the list of controls still says the same; one word in small print hardly shows in the picture.
        `tells`: the window has its words in that list. Then a video or an animation that goes on all the time is no event, but look again after 3 seconds, or a fifth of a longer watch."""
        frame = self.observer
        if not frame:
            hands.sleep(min(seconds, INTERVAL))
            return
        listed = float("-inf")               # when the list of controls was last read. That takes longer than a look at the picture
        end = time.perf_counter() + seconds
        checked = 0.0
        soon = end
        lively = []                          # a list of its own: `clocks` may grow while `same` looks
        while time.perf_counter() < end:
            hands.check()
            if getattr(hands, "meddled", False) or not frame.in_view():
                return
            rect = frame.rect
            now = frame.for_wait(checked) if hasattr(frame, "for_wait") else None
            if now is None:
                rgb, actual = frame.screen.crop(rect, fresh=True)
                if actual != rect:
                    return
                now = sample(rgb)
            checked = time.perf_counter()
            if checked - listed >= 0.9 * INTERVAL and not same():
                hands.sleep(0.1)                 # a page that is just being drawn anew lacks some of its words for an instant
                if not same():
                    return
            if checked - listed >= 0.9 * INTERVAL:
                listed = checked
            places = [*clocks, *lively]
            if different(without(frame.original, rect, places), without(now, rect, places)):
                if not tells:
                    return
                # A video moves in another part of its picture each time, and a slow one stands still between two looks.
                # What changed and then stays as it is, is an event.
                for _ in range(3):
                    hands.sleep(0.15)
                    rgb, rect = frame.screen.crop(frame.rect, fresh=True)
                    if rect != frame.rect or not same():
                        return
                    if area := moving(without(now, rect, places), without(sample(rgb), rect, places), rect):
                        break
                else:
                    return
                if not lively:
                    soon = min(end, time.perf_counter() + max(3, seconds / 5))
                lively.append(area)
                end = soon
            hands.sleep(min(LOOK, max(0, end - time.perf_counter())))


class PendingFrame:
    """Keep only the most recent local sample of the requested region."""

    def __init__(self, screen, window, view):
        self.screen, self.window, self.rect = screen, window, view.rect
        self.original = sample(view.image)
        self.latest = None
        self.latest_capture = None
        self.stream = getattr(screen, "foreground_stream", None)
        self.since = time.perf_counter()
        self.stop = threading.Event()
        self.film, self.resting = Film(), False
        if self.stream:
            self.stream.watcher = self._watch
            self.worker = self.stream.worker
            return
        self.worker = threading.Thread(target=self._observe, daemon=True, name="ZeroDive vision")
        self.worker.start()

    def _watch(self, hwnd, rect, at, rgb, small):
        if (hwnd, rect) == (self.window.hwnd, self.rect) and not self.stop.is_set():
            self.film.add(at, rgb, small)

    def rest(self, resting=True):
        self.resting = resting
        if self.stream and not self.stop.is_set():
            self.stream.watcher = None if resting else self._watch

    def _observe(self):
        # MSS capture handles belong to their creating thread. Never share the
        # runner's DXGI camera or overwrite its screenshot/cursor metadata.
        import mss
        try:
            with (mss.MSS() if hasattr(mss, "MSS") else mss.mss()) as capture:
                due = time.perf_counter() + LOOK
                while not self.stop.wait(max(0, due - time.perf_counter())):
                    if self.in_view():
                        started = time.perf_counter()
                        rgb = np.asarray(capture.grab(self.rect))[:, :, 2::-1]
                        rgb = self.screen._blank(rgb, self.rect)
                        small = sample(rgb)
                        if self.in_view():
                            if not self.resting:
                                self._watch(self.window.hwnd, self.rect, started, rgb, small)
                            before = self.latest_capture
                            if self.latest is None or not before or started - before.captured >= 0.9 * INTERVAL:
                                self.latest = small
                                self.latest_capture = LocalFrame(self.window.hwnd, self.rect, started, small, started)
                        else:
                            self.latest = self.latest_capture = None
                        del rgb
                    else:
                        self.latest = self.latest_capture = None
                    # Fixed deadlines avoid accumulating capture time as drift.
                    step = INTERVAL if self.resting else LOOK
                    due += step
                    now = time.perf_counter()
                    if due < now:
                        due += (int((now - due) / step) + 1) * step
        except (OSError, mss.exception.ScreenShotError):
            # The synchronous pre-action check still runs.
            return

    def close(self):
        if self.stop.is_set():
            return
        self.stop.set()
        if self.stream:
            if getattr(self.stream, "watcher", None) == self._watch:
                self.stream.watcher = None
        else:
            self.worker.join(timeout=0.25)

    def in_view(self):
        hwnd = self.window.hwnd
        return desktop.foreground() == hwnd and desktop.frame_rect(hwnd) == self.window.rect

    def for_wait(self, after=0.0):
        """Use a recent, unseen thumbnail only to wake a wait. Inputs still need a fresh crop."""
        frame = self.stream.frame if self.stream else self.latest_capture
        if (frame and frame[:2] == (self.window.hwnd, self.rect)
                and frame.captured > max(self.since, after)
                and 0 <= time.perf_counter() - frame.captured <= 0.1 and self.in_view()):
            return frame.pixels
        return None

    def wait_window(self, sleep, still=0.6, most=5.0):
        """An app that starts shows a splash, a login and then its own window. Let that finish before the next look."""
        end = time.perf_counter() + most
        seen, since = None, time.perf_counter()
        while time.perf_counter() < end:
            hwnd = desktop.foreground()
            now = hwnd, desktop.frame_rect(hwnd) if hwnd else None
            if now != seen:
                seen, since = now, time.perf_counter()
            elif hwnd and time.perf_counter() - since >= still:
                return
            sleep(0.05)

    def _part(self, pixels, box):
        """The part of a thumbnail that shows this box of the screen, with a little around it."""
        l, t, r, b = self.rect
        h, w = pixels.shape[:2]
        sx, sy = w / max(r - l, 1), h / max(b - t, 1)
        x1, y1 = max(int((box[0] - l) * sx) - 1, 0), max(int((box[1] - t) * sy) - 1, 0)
        x2, y2 = min(int((box[2] - l) * sx) + 2, w), min(int((box[3] - t) * sy) + 2, h)
        return pixels[y1:y2, x1:x2]

    def stale(self, verb, spots=None):
        """Why the reply may no longer fit the screen: "window", "content", or "" when it still does.

        `spots` are the places the action is about. Only those are compared, because a shop page or a game menu
        never stands still as a whole. None compares the whole window."""
        if verb in ("open", "focus"):            # they name an app or a window, whatever is in front
            return ""
        if not self.in_view():
            return "window"
        # A moving scene can still be described from the observed frame.
        if verb in ("say", "show", "answer", "close", "minimize", "maximize", "scroll", "undo") or spots is not None and not spots:
            return ""
        hwnd = self.window.hwnd
        rgb, rect = self.screen.crop(self.rect, fresh=True)
        if rect != self.rect or desktop.foreground() != hwnd:
            return "window"
        now = sample(rgb)
        if spots:
            for box in spots:
                then, there = self._part(self.original, box), self._part(now, box)
                if then.size and changed_fraction(then, there) >= 0.1:
                    return "content"
            return ""
        latest = self.latest
        if self.stream:
            frame = self.stream.frame
            if frame and frame[:2] == (hwnd, self.rect) and frame.captured > self.since:
                latest = frame.pixels
        delta = changed_fraction(self.original, now)
        if delta < 0.004:
            return ""
        # Small changes (e.g. a button appearing) must persist across samples.
        if delta < 0.01:
            return "content" if (latest is not None and changed_fraction(self.original, latest) >= 0.004
                                 and changed_fraction(latest, now) < 0.004) else ""
        # A settled page replacement warrants a replan. Continuously moving
        # scenes are handled by the runner's local tracking commands.
        moving = (latest is not None and changed_fraction(self.original, latest) >= 0.01
                  and changed_fraction(latest, now) >= 0.01)
        return "" if moving and verb in ("catch", "aim", "follow", "rhythm", "steer", "play") else "content"
