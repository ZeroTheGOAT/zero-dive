"""Steps that the model writes ahead by name, for controls that come up only after the step before.

Most of the time of an ordinary task goes into asking the model again, and often it knows the way already: a menu, then an entry in it.
It can write both at once. Before the second one this PC looks for the control on the new screen, and the step runs only if there can be no
mistake about it. Otherwise it is dropped and the model looks for itself, so a wrong guess costs a moment and does nothing."""
from __future__ import annotations

import re
import time
from collections.abc import Callable, Container

from .eyes import ACTIONABLE, Control, Scene
from .runner import norm
from .script import Action

STEPS = {"click", "type", "set"}         # what may be written ahead
LEADS = {"press", "doubleclick", "rightclick", "open", "focus"}      # after these everything is new, so only names can follow, no numbers
WAYS = {"tab", "link", "treeitem"}       # these lead to another view and change nothing
MOST = 1.0              # seconds for the control to come up. Asking the model takes longer
CALM = 0.3              # with nothing new for this long it will not come

# These answer a question or leave a page. Their names do not say which question or page it is, so it has to be seen first.
_ANSWERS = re.compile(r"(?:ok(?:ay)?|yes|no|allow|deny|block|agree|accept|retry|try again|ignore|abort|replace|overwrite|keep|undo|got it|not now|next|continue|proceed|skip|finish|done|"
                      r"apply|close|exit|quit|leave|start|stop|run)\b", re.I)


_BACK = re.compile(r"(?:close|back|hide)\b(?! (?:account|case|ticket|issue|order|position|deal|request)\b)", re.I)
_LEAVES = re.compile(r"(?:close|back)$|back to\b|close\b.*\b(?:dialog|details?|panel|view|drawer|preview|pop-?up|window|message|notes?|sheet)$", re.I)     # not "Close account"
BACK = re.compile(r"esc(?:ape)?|alt\+left|browserback", re.I)        # keys that leave a view


def leaves(c: Control, scene: Scene, used: Container[str] = ()) -> bool:
    """Does it only close the entry that was just opened and read? `used`: names of buttons that did just that before in this task.
    The button that closes the whole window has the same name and sits in its title bar."""
    name = c.name.strip()
    return bool(c.role in ("button", "link") and (_LEAVES.match(name) or norm(name) in used) and scene.window and c.rect[1] - scene.window.rect[1] > 48)


def closes(c: Control) -> bool:
    """A button by whose name one leaves an entry, once it is known what it does."""
    return c.role in ("button", "link") and bool(_BACK.match(c.name.strip()))


def sure(action: Action, c: Control, shown: bool) -> bool:
    """May this be done to a control that the model has perhaps never seen? `shown`: it was on the model's own list."""
    if not c.enabled or c.role not in ACTIONABLE:
        return False
    if action.verb != "click":
        return True                      # a field or a tick box answers nothing, also when its name begins like an answer
    if _ANSWERS.match(c.name.strip()):
        return False
    if shown:
        return True
    # A click turns a switch over and folds an open branch up. Which way it stands has to be known; set does not need that.
    return not (c.role == "checkbox" or re.search(r"\b(?:on|off|mixed|expanded)\b", c.state))


def find(action: Action, scene: Scene, look: Callable[[], Scene], match: Callable, sleep: Callable[[float], None], weighty: Callable[[str], bool],
         anywhere: bool = False, read: bool = False, used: Container[str] = ()) -> Scene | None:
    """The screen on which this step can run now, or None. `scene` is what the model saw. `anywhere`: the step before opened an app or a window,
    so the control may be in any window; else it has to be in the same program. `read`: the step before only read, so what it read may be closed, see `leaves`."""
    t = action.target
    if (action.verb not in STEPS or not t or not t.name or t.id is not None or t.point or t.role and t.role not in ACTIONABLE
            or action.more or action.cases or "\n" in action.text or weighty(t.name) or not scene.window):
        return None
    want, start = norm(t.name), time.perf_counter()
    calm, last, place = start, None, None
    known = {(c.role, c.name): c.rect for c in scene.controls}
    while True:
        now = look()
        same = now.window and (anywhere or now.window.hwnd == scene.window.hwnd or now.window.pid == scene.window.pid)
        # Only the whole name counts here. "Export" is not "Export all", and nobody is there to tell them apart.
        found = [c for c in match(now, t) if norm(c.name) == want] if same and now.readable else []
        if len(found) == 1 and not weighty(found[0].name) and (
                sure(action, found[0], (found[0].role, found[0].name) in known) or read and action.verb == "click" and found[0].enabled and leaves(found[0], now, used)):
            if found[0].rect in (place, known.get((found[0].role, found[0].name))):
                return now               # it has come to rest, or is where it always was
            place = found[0].rect
        else:
            place = None
        drawn = now.signature()
        if drawn != last:
            last, calm = drawn, time.perf_counter()
        if time.perf_counter() - start > MOST or not place and time.perf_counter() - calm > CALM:
            return None
        sleep(0.04)
