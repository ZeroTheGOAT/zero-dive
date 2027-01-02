"""The same button again and again, until the screen says what was asked for: a pager, a plus or minus, the arrow of a calendar.

Asking the model before every press takes two seconds each time, and it can only say "once more". This PC presses, waits until the
screen stands still, and reads it, so it never goes past the place. Anything else than the next page ends it, and the model looks."""
from __future__ import annotations

import re
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from .eyes import Control, Scene
from .result import Miss, Result
from .script import Action
from .verification import number_in

if TYPE_CHECKING:
    from .runner import Runner

PRESSES = 24            # when the step does not say how often at most
LONGEST = 25.0          # seconds
LAG = 0.7               # the list of controls can be so many seconds behind the picture
CALM = 0.04
FIELDS = ("edit", "radio", "combobox", "checkbox")


def whole(scene: Scene, words: str) -> bool:
    """Are exactly these words on the screen? "Page 1" is not in "Page 12", and 5 is neither in 15 nor in 5.50."""
    from .runner import norm
    want = norm(words)
    found = re.compile(r"(?<!\w)(?<!\d[.,:])" + re.escape(want) + r"(?!\w)(?![.,:]\d)")
    return any(found.search(norm(x)) for c in scene.controls for x in (c.name, c.value) if x)


class _Press:
    def __init__(self, runner: Runner, action: Action):
        self.r, self.a, self.check = runner, action, action.until
        self.once = replace(action, until=None, amount=0)
        self.on_control = self.check.words[0] in ("value", "contains")
        self.want = self.check.raw.partition(" ")[2]

    def there(self, scene: Scene) -> bool:
        if not scene.readable:
            return False
        return whole(scene, self.check.text) if self.check.words[0] == "text" else self.r.holds(self.check, scene)

    def far(self, scene: Scene) -> float | None:
        """How far the number still is from the one that is wanted. None: this is not about a number."""
        c = self.r.checked(self.check, scene) if self.check.words[0] == "value" else None
        now, goal = number_in(c.value or c.name) if c else None, number_in(self.check.text)
        return None if now is None or goal is None else goal - now

    def settled(self, was) -> tuple[Scene, bool]:
        """The screen once it stands still again after a press, and whether it says something else than before."""
        end, last = time.perf_counter() + LAG, None
        while True:
            scene = self.r.eyes.scene()
            now = self.r._still(scene)
            if scene.readable and now != was and now == last or time.perf_counter() > end:
                return scene, now != was
            last = now
            self.r.hands.sleep(CALM)

    def unfit(self, c: Control) -> str:
        """Why this must not be pressed more than once without a look."""
        if c.role in ("checkbox", "radio") or re.match(r"(?:on|off)\b", c.state):
            return f'{c.role} "{c.name[:60]}" turns over with every press. Use set for it'
        if self.r.weighty(c.name):
            return f'"{c.name[:60]}" may not be taken back, so press it once and look'
        return ""

    def strange(self, first: Scene, scene: Scene, button: Control) -> str:
        """What is different from just another page of the same thing."""
        had, kinds = {(c.role, c.name) for c in first.controls}, {c.role for c in first.controls}
        # A list often has a box to tick in every row, so new boxes say something only where there were none.
        new = next((c for c in scene.controls if c.role in FIELDS and (c.role, c.name) not in had and not (c.role == "checkbox" and "checkbox" in kinds)), None)
        if new:
            return f'there is something new to fill in: {new.role} "{new.name[:60]}"'
        now = self.r._same_control(scene, button)
        if not now or now.name != button.name:
            return f'"{button.name[:60]}" is not there any more'
        return "" if now.enabled else f'"{button.name[:60]}" cannot be pressed any more, so this is the end'

    def run(self) -> Result:
        r = self.r
        _, _, button, first = r._place(self.a.target)
        if not button:
            raise Miss("until needs a control from the list, not one that is only painted. Click it once and look")
        if reason := self.unfit(button):
            raise Miss(reason)
        if self.on_control and not r.checked(self.check, first):
            raise Miss(f"what {self.want} is about is not on the screen, so nobody could tell when to stop. Nothing was pressed")
        if self.there(first):
            if self.on_control:
                return Result("ok", f"{self.want} is so already, so nothing was pressed")
            return Result("fail", f"{self.want} is on the screen already, so nothing was pressed. If that is another place than the one you mean, "
                                  'name the control that has to say it, such as until #7 = "5"')
        most, end = self.a.amount or PRESSES, time.perf_counter() + r.budget(LONGEST)
        seen, scene, pressed, left = {r._still(first)}, first, 0, self.far(first)
        why = ""
        while not why:
            if pressed >= most:
                why = f"{most} times is the most for this step"
                break
            if time.perf_counter() > end:
                why = "it took too long"
                break
            if pressed and (why := r.watch.check(self.once, not r.hurry)):
                break
            r.watch.acts(self.once)
            was, r._last_click = r._still(scene), None
            try:
                last = r._click(self.once)
            except Miss as e:
                if not pressed:
                    raise
                why = str(e)
                break
            if last.status == "fail":
                why = last.note
                break
            pressed += 1
            scene, moved = self.settled(was)
            if not scene.window or not first.window or scene.window.hwnd != first.window.hwnd:
                why = "another window is in front now"
            elif self.there(scene):
                return Result("ok", f"pressed {pressed} times, and {self.want} is there now")
            elif why := self.strange(first, scene, button):
                break
            elif not moved:
                why = "the last press changed nothing that the list of controls tells"
            elif "seems to refuse" in last.note:
                why = last.note
            elif (now := r._still(scene)) in seen:
                why = "the screen is as it was before, so this only goes round"
            else:
                seen.add(now)
                now = self.far(scene)
                if left is not None and now is not None and (now * left < 0 or abs(now) > abs(left)):
                    why = "it went past that" if now * left < 0 else "it goes the other way"
                left = now if now is not None else left
        return Result("fail", f"pressed {pressed} times and stopped, and {self.want} did not come: {why}. See where it stands now", look=True)


def press(runner: Runner, action: Action) -> Result:
    return _Press(runner, action).run()
