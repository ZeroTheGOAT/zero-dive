"""Whether the settings of this task still stand as they were made.

A program can take a choice back a moment later: a list loads anew, another switch turns this one off, or a change only counts once it is saved.
The model made it, saw it work and does not look again. This PC does, each time the screen is read, and says so. It costs no extra question."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .eyes import Control, Scene, labels
from .script import Action
from .verification import matches_state

_CHOICES = {"combobox", "spinner", "slider"}
_TURNED = {"on": "off", "off": "on"}
# Words of a program that say that a change does not count yet
_PENDING = re.compile(r"\b(?:unsaved|not (?:yet )?(?:saved|applied|active|in effect)|pending|applying|saving|activating|takes? effect|restart (?:required|needed))\b", re.I)


@dataclass
class Made:
    role: str
    name: str
    row: str
    want: str
    key: tuple = ()


def _plain(text: str) -> str:
    return " ".join(text.casefold().split())


def _turned(c: Control) -> str:
    return next((word for word in c.state.casefold().replace(",", " ").split() if word in _TURNED), "")


class Kept:
    def __init__(self):
        self.made: dict[tuple[str, str, str], Made] = {}

    def note(self, action: Action, c: Control | None, scene: Scene) -> None:
        """This step worked. Remember what it set, if it set anything."""
        if not c or not c.name or action.more:
            return
        if c.role in _CHOICES and action.verb == "set":
            want = action.text
        elif c.role == "checkbox" and action.verb == "set" and _plain(action.text) in _TURNED:
            want = _plain(action.text)
        elif c.role == "checkbox" and action.verb == "click":
            want = _TURNED.get(_turned(c), "")
        else:
            return
        row = labels(scene.controls).get(c.id, "")
        if want:
            self.made[c.role, c.name, row] = Made(c.role, c.name, row, want, c.key)
        else:
            self.made.pop((c.role, c.name, row), None)

    def undone(self, scene: Scene) -> list[str]:
        """What is on the screen and stands another way now. What cannot be found or read for certain is left out."""
        if not self.made:
            return []
        rows, out = labels(scene.controls), []
        for m in self.made.values():
            same = [c for c in scene.controls if c.role == m.role and c.name == m.name and rows.get(c.id, "") == m.row]
            if len(same) != 1:
                continue
            c = same[0]
            now = _turned(c) if m.role == "checkbox" else c.value
            if now and not matches_state(m.want, "", now, c.state) and _plain(m.want) not in _plain(now):
                out.append(f'#{c.id} "{c.name[:60]}"' + (f' by "{m.row[:60]}"' if m.row else "") + f' was set to "{m.want[:40]}" and is "{now[:40]}" now')
        return out

    def pending(self, scene: Scene) -> str:
        """The program's own words that a change does not count yet."""
        if not self.made:
            return ""
        return next((c.name for c in scene.controls if c.role in ("text", "group", "header") and len(c.name) < 120 and _PENDING.search(c.name)), "")
