"""What came of one action."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .eyes import Scene


@dataclass
class Result:
    status: str   # ok: proven | weak: something moved, unproven | fail: did not work | denied: user said no
    note: str = ""
    ms: float = 0.0
    proves: bool = False    # the runner saw the outcome itself, so no second look is needed
    taken: bool = False     # not done or not finished, because the user took the mouse or keyboard
    look: bool = False      # the model should see a picture of what is there now
    after: str = ""         # look before the next line: "picture" after a click by sight, "list" when the list of controls is enough
    tell: str = ""          # a longer text for the model, only for its next step
    scene: "Scene | None" = None   # the screen the runner itself saw when it proved this (fork: reused for the next turn)
    locked: str = ""        # the window that runs as administrator, so that no click or key reaches it

    @property
    def go_on(self) -> bool:
        return self.status in ("ok", "weak")


class Miss(Exception):
    """The target could not be used."""


class Locked(Miss):
    """This window runs as administrator. No click or key of ours reaches it, however often it is tried."""

    def __init__(self, title: str, system: str):
        super().__init__(f'"{title}" runs as administrator, so {system} blocks our input. The user has to handle it')
        self.title = title or "This window"


class Unseen(Miss):
    """It cannot be told from the last screenshot where that is. The next step brings a new one."""
