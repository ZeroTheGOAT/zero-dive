"""Short-lived observations for an active task. No background desktop access."""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
import re

from .eyes import Scene


_DEADLINE = re.compile(r"\b(?:within|in the next|no later than)\s+(\d+(?:\.\d+)?)\s*"
                       r"(s(?:ec(?:ond)?s?)?|m(?:in(?:ute)?s?)?)\b", re.I)


def deadline_for(task: str, start: float) -> float | None:
    """Conservative elapsed-time hints. A budget relative to a future cue has no known start."""
    task = re.sub(r'"[^"]*"|“[^”]*”', "", task)
    if re.search(r"\b(?:once|whenever|when|after|unless|if|from the moment)\b", task, re.I):
        return None
    matches = list(_DEADLINE.finditer(task))
    if len(matches) != 1:
        return None
    m = matches[0]
    tail = task[m.end():].strip().lower()
    if tail and tail[0] not in ".!?" and not re.fullmatch(r"from now[.!?]?", tail):
        return None
    seconds = float(m[1]) * (60 if m[2].lower().startswith("m") else 1)
    return start + seconds if 0 < seconds <= 3600 else None


@dataclass(frozen=True)
class Change:
    seq: int
    at: float
    role: str
    text: str
    key: tuple
    context: str


def _visible(scene: Scene):
    # Leave input values, passwords and page titles out of the history.
    for c in scene.controls:
        if c.role in ("edit", "document", "combobox", "spinner") or not c.name:
            continue
        name = " ".join(c.name.split())[:400]
        if name:
            yield c, name, (c.role, re.sub(r"\b\d{1,2}:\d\d(?::\d\d)?(?:\.\d+)?\b", "<time>", name), c.state)


class Changes:
    """Compare occurrence counts, not screen positions. Preserve arrivals in reading order."""
    def __init__(self):
        self.events: deque[Change] = deque(maxlen=64)
        self.dropped = False
        self._before = self.window = None
        self.revision = self.sequence = 0
        self.place, self._hwnd = 0, None          # goes up only when another window is in front

    def observe(self, scene: Scene, now: float) -> None:
        window = (scene.window.hwnd, scene.window.title) if scene.window else None
        if window and window[0] != self._hwnd:
            self._hwnd = window[0]
            self.place += 1
        if self.window != window:
            self.events.clear()
            self.dropped = False
            self._before, self.window = None, window
            self.revision += 1
        if not scene.readable or scene.truncated or not window:
            if self._before is not None:
                self._before = None
                self.revision += 1
            return
        lines = list(_visible(scene))
        counts = Counter(k for _, _, k in lines)
        if self._before is None:
            self._before = counts
            self.revision += 1
            return
        if self._before == counts:
            return
        self.revision += 1
        old, self._before = self._before, counts
        for i, (control, text, k) in enumerate(lines):
            old[k] -= 1
            if old[k] >= 0:
                continue
            self.sequence += 1
            self.dropped |= len(self.events) == self.events.maxlen
            around = " / ".join(lines[j][1][:80] for j in range(max(i-1, 0), min(i+2, len(lines))) if j != i)
            self.events.append(Change(self.sequence, now, control.role, text, control.key, around))

    def recent(self, now: float) -> str:
        items = [f"{now - e.at:.1f}s ago {e.role} {e.text[:95]!r}" for e in self.events if 0 <= now - e.at <= 10]
        if not items:
            return ""
        prefix = "Some older changes omitted. " if self.dropped or len(items) > 12 else ""
        return prefix + " / ".join(items[-12:])
