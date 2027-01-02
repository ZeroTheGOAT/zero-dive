"""Three things that are easily taken for settled: something like the awaited event is not the event, a detail that the user said is written
somewhere was perhaps never read, and what was ticked for a try that failed is ticked still.

All of it is worked out from the request and the list of controls, so it costs no question of its own."""
from __future__ import annotations

import re

from .eyes import Control, Scene
from .verification import unmarked

_SMALL = set("""the and for with that this these those then than when whenever once soon until unless after before from into onto has have had are was were will its not you your all any one
    can could please his her him hers she they them their there here who whom whose which what our out but also been being does did done is be as at by in of on or to if it he we me my
    comes come came gets get got says say said shows show shown screen page window""".split())

_PLACE = (r"(?:notes?|messages?|e-?mails?|chat|letters?|comments?|instructions|descriptions?|memos?|documents?|files?|sheets?|invoices?|receipts?|threads?|repl(?:y|ies)|"
          r"posts?|remarks?|labels?|notices?|calendar|contract|list|schedule|plan)\b")
_TOLD = (r"\b(?:(?:i|we|they|you)\s+(?:confirm|give|write|say|ask|want|name|mention|agree|state)|confirms|confirmed|says|said|wrote|writes|written|gives|gave|given|asks|asked|"
         r"agrees|agreed|names|named|noted|states|stated|mentions|mentioned|specifies|specified|wants|wanted)\b")
_WRITTEN = re.compile(
    rf"{_TOLD}(?:\s+[\w'\u2019]+){{0,3}}?\s+(?:in|on|by|under|per|from)\s+(?:[\w'\u2019]+\s+){{0,3}}?{_PLACE}"
    rf"|\b{_PLACE}\s+(?:\w+\s+){{0,2}}?(?:says?|states?|gives?|names?|mentions?|specif(?:y|ies)|tells?|asks?)\b"
    rf"|\b(?:according to|as per|based on|going by)\s+(?:[\w'\u2019]+\s+){{0,3}}?{_PLACE}"
    rf"|\b(?:use|take|look up|check|read|go by)\b[^.;!?\n]{{0,40}}?\b(?:from|in)\s+(?:the|my|his|her|their|our|your|this|that)\s+(?:[\w'\u2019]+\s+){{0,2}}?{_PLACE}", re.I)

# A button that takes along what is ticked
TAKES = re.compile(r"(?:save|submit|send|apply|finish|confirm|add|invite|assign|share|book|ok|done|next|continue)\b", re.I)
_TICKED = {"on", "selected"}
_CAN_BE_TICKED = {"checkbox", "listitem", "cell", "button", "menuitem"}


def _stems(text: str) -> dict[str, str]:
    """The words that say what it is about, by their first letters, so that "opens" and "opened" are the same."""
    out: dict[str, str] = {}
    for word in re.findall(r"[^\W\d_]{3,}|\d+", unmarked(text)):
        if word.casefold() not in _SMALL:
            out.setdefault(word.casefold()[:5], word)
    return out


def missing(moment: str, line: str) -> list[str]:
    """What the request says of the event and this line does not, when it says at least half of it. Else nothing: then it is about something else."""
    want, has = _stems(moment), _stems(line)
    both = want.keys() & has.keys()
    return [word for stem, word in want.items() if stem not in both] if both and 2 * len(both) >= len(want) else []


def only_alike(moment: str, lines: list[tuple[str, str]]) -> list[tuple[str, list[str]]]:
    """The new lines that tell of something like the event. `lines`: each with what stands beside it. Nothing when one of them tells all of it."""
    want, out = _stems(moment), []
    for line, beside in lines:
        whole = f"{line} {beside}"
        if want and not want.keys() - _stems(whole).keys():
            return []
        if missing(moment, line) and (left := missing(moment, whole)):
            out.append((line, left))
    return out


def may_be_it(moment: str, line: str, beside: str = "") -> bool:
    """Could this new line be the event, told in other words? It has at least half of what the request says of it, and every name and number."""
    want, has = _stems(moment), _stems(f"{line} {beside}")
    both = want.keys() & has.keys()
    return bool(both & _stems(line).keys()) and 2 * len(both) >= len(want) and not any(
        word[0].isupper() or word.isdigit() for stem, word in want.items() if stem not in both)


def written(task: str) -> str:
    """The words of the request that say that a detail of it is written somewhere, such as "the time she gives in her message"."""
    m = _WRITTEN.search(task)
    if not m:
        return ""
    start = max((b.end() for b in re.finditer(r"[,;:.!?\n]\s+", task[:m.start()])), default=0)
    before = task[start:m.start()].split()
    return " ".join([*before[-6:], m[0]]).strip()[:160]


def _on(c: Control) -> bool:
    return bool(_TICKED & set(c.state.casefold().replace(",", " ").split()))


def _dialogs(scene: Scene) -> set[str]:
    return {c.name for c in scene.controls if c.role == "dialog"}


class Ticks:
    """What was ticked in the steps of this task and was not taken out again. A search field can have put it out of sight."""

    def __init__(self):
        self.clear()

    def clear(self) -> None:
        self.chosen: dict[tuple[str, str], bool] = {}      # and whether it was part of a try that the program refused
        self._just: list[tuple[str, str, bool]] = []
        self._place: tuple = (0, "")

    def clicked(self, c: Control | None) -> None:
        if c and c.name and c.role in _CAN_BE_TICKED:
            self._just.append((c.role, c.name, _on(c)))

    def saw(self, scene: Scene) -> None:
        if not scene.readable or not scene.window:
            return
        hwnd, dialog = self._place
        if self.chosen and (hwnd != scene.window.hwnd or dialog and dialog not in _dialogs(scene)):
            self.clear()                         # that form is closed
        now: dict[tuple[str, str], bool] = {}
        for c in scene.controls:
            if c.name and c.role in _CAN_BE_TICKED:
                now[c.role, c.name] = now.get((c.role, c.name), False) or _on(c)
        just, self._just = self._just, []
        for role, name, was in just:
            if not was and now.get((role, name), role == "checkbox"):
                self.chosen.setdefault((role, name), False)
                self._place = scene.window.hwnd, next(iter(sorted(_dialogs(scene))), "")
            elif was and (role, name) not in now:
                self.chosen.pop((role, name), None)
        for key in [k for k in self.chosen if now.get(k) is False]:
            del self.chosen[key]

    def refused(self) -> None:
        self.chosen = dict.fromkeys(self.chosen, True)

    def failed(self) -> list[str]:
        """Still ticked from a try that was refused."""
        return [name for (_, name), old in self.chosen.items() if old]

    def leftover(self, task: str, scene: Scene) -> list[str]:
        """What a button such as Save would take along though it was perhaps meant for an earlier try."""
        old = self.failed()
        if old:
            return old if len(old) < len(self.chosen) else []
        here = {(c.role, c.name) for c in scene.controls}
        hidden = [name for (role, name) in self.chosen if (role, name) not in here and name.casefold() not in task.casefold()]
        return hidden if len(hidden) < len(self.chosen) else []
