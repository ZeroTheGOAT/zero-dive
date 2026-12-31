"""Live observation: one background reader keeps the newest screen scene at hand while a task runs.

A task's turns are slow for two local reasons: reading the window's controls through UI Automation
can take a few hundred milliseconds on a browser, and the fresh read only starts after the previous
action is done. This observer reads the front window at a few hertz on its own control reader, so
by the time the loop needs the screen again a scene read *after* the last input is often already
there. It is only an observation cache:

- every snapshot records when its read started and ended, and `invalidate()` notes when an action
  or settling touched the desktop; a snapshot that began before that is never handed out;
- the loop still runs the runner's own checks (hands, watch, proof) and falls back to a fresh read
  whenever no valid snapshot is ready, so the observer can only save time, never change what is done;
- nothing here sends input or decides anything, and while no task runs the reader is paused.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from .eyes import Eyes, Scene


@dataclass(frozen=True)
class Snapshot:
    scene: Scene
    started: float      # time.perf_counter() when the read began
    ended: float        # ... and when it came back
    seq: int


class SceneStream:
    INTERVAL = 0.10     # pause between reads; a slow read stretches the cycle instead of piling up
    MAX_AGE = 0.9       # a snapshot whose read ended longer ago than this is not reused
    TIMEOUT = 0.6       # per-read UI Automation timeout; a hung app must not hold the observer

    def __init__(self, eyes=None, interval: float | None = None, max_age: float | None = None):
        self.interval = self.INTERVAL if interval is None else interval
        self.max_age = self.MAX_AGE if max_age is None else max_age
        self._own = eyes is None
        self._eyes = eyes if eyes is not None else Eyes(screen=False)   # controls only: no screen capture
        self._stop, self._run = threading.Event(), threading.Event()
        self._lock = threading.Lock()
        self._latest: Snapshot | None = None
        self._not_before = 0.0
        self._seq = 0
        self._thread: threading.Thread | None = None
        self.reads = 0
        self.reused_stream = 0
        self.reused_proof = 0

    # --- lifecycle ---------------------------------------------------------------------------
    def start(self) -> SceneStream:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._work, name="zerodive-live-reader", daemon=True)
            self._thread.start()
        return self

    def resume(self) -> SceneStream:
        """A task begins: read again, and only trust snapshots read from now on."""
        self.invalidate()
        self._run.set()
        return self

    def pause(self) -> SceneStream:
        """No task is running: stop reading the user's screen."""
        self._run.clear()
        return self

    def close(self, wait: float = 2.0) -> None:
        self._stop.set()
        self._run.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(wait)
        self._thread = None
        if self._own:
            try:
                self._eyes.close()
            except Exception:  # noqa: BLE001 - cleanup must never raise
                pass

    def _work(self) -> None:
        while not self._stop.is_set():
            if not self._run.is_set():
                if self._stop.wait(0.05):
                    break
                continue
            began = time.perf_counter()
            try:
                scene = self._eyes.scene(timeout=self.TIMEOUT)
            except Exception:  # noqa: BLE001 - an observer must never break a task
                if self._stop.wait(self.interval):
                    break
                continue
            ended = time.perf_counter()
            with self._lock:
                self._seq += 1
                self.reads += 1
                self._latest = Snapshot(scene, began, ended, self._seq)
            self._stop.wait(max(0.0, self.interval - (time.perf_counter() - began)))

    # --- what the loop asks --------------------------------------------------------------------
    def invalidate(self) -> None:
        """An action, settling or new input touched the desktop: snapshots begun before now are stale."""
        with self._lock:
            self._not_before = time.perf_counter()

    def latest(self, max_age: float | None = None) -> Snapshot | None:
        """The newest snapshot whose read began after the last invalidation and ended recently, if any."""
        limit = self.max_age if max_age is None else max_age
        now = time.perf_counter()
        with self._lock:
            snap, after = self._latest, self._not_before
        if snap is None or snap.started < after or now - snap.ended > limit:
            return None
        return snap

    def use(self, kind: str = "stream") -> None:
        """Count a snapshot the loop really used instead of reading the screen itself."""
        with self._lock:
            if kind == "proof":
                self.reused_proof += 1
            else:
                self.reused_stream += 1

    def stats(self) -> dict:
        with self._lock:
            return {"reads": self.reads, "reused_stream": self.reused_stream, "reused_proof": self.reused_proof}

    def __enter__(self) -> SceneStream:
        return self.start().resume()

    def __exit__(self, *exc) -> bool:
        self.close()
        return False
