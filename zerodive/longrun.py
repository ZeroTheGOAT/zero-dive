"""Long tasks: what stays of the steps that are not told in full any more, and what speaks against done.

All of it is worked out on this PC from what is there already. No model is asked, and no new look at the screen is needed for the short history.
"""
from __future__ import annotations

import re

from .eyes import Scene

ROOM = 6000              # characters for the older steps, about 1,500 tokens
_SKIP = re.compile(r"(?:look|wait|watch|scroll|hover|read|expect|think)\b", re.I)        # they left nothing behind that a later step builds on
_STEP = re.compile(r"(.*?)  -> (ok|weak|fail|denied) at \+[\d.]+s: ?(.*)", re.S)
_WRITES = re.compile(r"(?:type|set|select|quick)\b", re.I)
_FACT = re.compile(r"[\d\"\u201c@]")


def _cut(words: str, most: int) -> str:
    words = " ".join(words.split())
    return words if len(words) <= most else words[:most - 1] + "\u2026"


def _item(line: str) -> tuple[int, str] | None:
    """How much this line matters later, and the line in short. None: nothing to remember."""
    if line.startswith("# "):
        return (4 if _FACT.search(line) else 1), _cut(line, 220)
    step = _STEP.fullmatch(line)
    if not step:                             # the user's words, what they were told, and what was cut off
        return 5, _cut(line, 300)
    what, status, note = step.groups()
    if status == "ok" and _SKIP.match(what):
        return None
    if status in ("fail", "denied"):
        return 1, f"{_cut(what, 90)} (failed: {_cut(note, 70)})"
    return (3 if _WRITES.match(what) else 2), _cut(what, 110) + (" (unconfirmed)" if status == "weak" else "")


def digest(lines: list[str], room: int = ROOM) -> str:
    """These steps in short, oldest first: what was noted, typed and opened, and what failed. When that is too much, the least useful and oldest go first."""
    items: list[list] = []                   # weight, words, how often in a row
    for line in lines:
        if item := _item(line):
            if items and items[-1][1] == item[1]:
                items[-1][2] += 1
            else:
                items.append([*item, 1])
    size = sum(len(words) + 2 for _, words, _ in items)
    drop: set[int] = set()
    if size > room:
        for n in sorted(range(len(items)), key=lambda n: (items[n][0], n)):
            drop.add(n)
            size -= len(items[n][1]) + 2
            if size <= room:
                break
    out, row = [], []
    for n, (_, words, times) in enumerate(items):
        if n in drop:
            continue
        words += f" ({times} times)" if times > 1 else ""
        if words.startswith("# "):
            out += ["; ".join(row)] if row else []
            out.append(words)
            row = []
        else:
            row.append(words)
    return "\n".join(out + (["; ".join(row)] if row else []))


# --- done? ------------------------------------------------------------------------------------
_KEEP = re.compile(r"(?:don.?t save|discard(?: changes)?|save|save all|replace|overwrite|keep both|yes|no|yes to all|retry|try again|skip|merge)$", re.I)
_BACK = re.compile(r"(?:cancel|no|go back|keep editing|abort|don.?t save|skip)$", re.I)
_QUESTION = re.compile(r"\b(?:do you (?:really )?want|would you like|are you sure|unsaved|save (?:the |your )?changes|already exists|will be lost|replace (?:it|the)|overwrite)\b", re.I)


def open_question(scene: Scene) -> str:
    """The question that an app has put up and that waits for an answer, such as whether to save. It takes the words of a question and buttons for both answers,
    so that a page which only has a Save and a Cancel button is none."""
    names = [" ".join(c.name.replace("&", "").split()) for c in scene.controls if c.role == "button" and c.enabled and len(c.name) <= 24]
    go, back = {n.lower() for n in names if _KEEP.match(n)}, {n.lower() for n in names if _BACK.match(n)}
    if not go or not back or len(go | back) < 2:
        return ""
    said = [scene.window.title] if scene.window else []
    said += [c.name for c in scene.controls if c.role in ("text", "group", "custom", "header", "window", "pane") and len(c.name) <= 300]
    return next((_cut(words, 160) for words in said if _QUESTION.search(words)), "")
