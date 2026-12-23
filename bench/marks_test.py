"""Are the marks drawn on the right thing, and do they stay out of the way? Photographs only the test page."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ["ZERODIVE_SHOW_IN_CAPTURE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402
from accuracy import Bench, events, wait_event  # noqa: E402
from zerodive import win32  # noqa: E402
from zerodive.overlay import Overlay  # noqa: E402

ORANGE = np.array([255, 106, 0])


def main() -> int:
    bench, overlay, checks = Bench(), Overlay(), []
    print("overlay ready:", overlay.ready())
    run = bench.runner
    run.overlay = overlay

    def check(name, good):
        checks.append(bool(good))
        print("pass" if good else "FAIL", name, flush=True)

    def orange(rect):
        img, _ = bench.eyes.screen.crop(rect)
        return float((np.abs(img[..., :3].astype(int) - ORANGE).max(axis=2) < 12).mean())

    def ring(rect):
        """How much of each side of the control has the pen line next to it. 0 when ink covers the control itself."""
        l, t, r, b = rect
        p, w, h = 34, (r - l) // 5, (b - t) // 5
        if orange((l, t, r, b)) > 0.002:
            return 0
        sides = []
        for box, axis in (((l + w, t - p, r - w, t), 0), ((l + w, b, r - w, b + p), 0), ((l - 2 * p, t + h, l, b - h), 1), ((r, t + h, r + 2 * p, b - h), 1)):
            img, _ = bench.eyes.screen.crop(box)
            hit = np.abs(img[..., :3].astype(int) - ORANGE).max(axis=2) < 12
            sides.append(float(hit.any(axis=axis).mean()))
        return min(sides)

    try:
        win = bench.page("buttons")
        front = win32.foreground()
        boxes = []
        for name, words in [("Target 005", "Click here first"), ("Target 040", "then this one, to save your work"), ("Target 088", "")]:
            r = bench.do(f'mark "{name}" "{words}"')
            boxes.append(run.marks[-1].rect)
            check(f"mark {name}: {r.status}, {r.ms:.0f} ms", r.status == "ok")
        time.sleep(3.0)                  # the pen needs a moment
        for box in boxes:
            check(f"the circle goes all around {box}, without covering it: {ring(box):.2f}", ring(box) > 0.9)
        check("the app keeps the focus", win32.foreground() == front)
        check("the marks touched nothing", not events)
        from PIL import Image
        img, _ = bench.eyes.screen.crop(win32.frame_rect(win.hwnd))
        if len(sys.argv) > 1:  # python bench/marks_test.py picture.png
            Image.fromarray(img).save(sys.argv[1])
        win32.user32.SetWindowPos(win.hwnd, None, 160, 140, 0, 0, 0x0001 | 0x0004 | 0x0010)
        time.sleep(0.4)
        run.follow_marks()
        time.sleep(0.25)
        check("circles follow a moved window", run.marks[0].rect[0] != boxes[0][0] and all(ring(m.rect) > 0.9 for m in run.marks))
        n = len(events)
        r = bench.do('click "Target 005"')
        wait_event(n + 1)
        check(f"clicks go through the mark ({r.status})", [e.get("hit") for e in events[n:]] == [5])
        run.follow_marks()
        check("a clicked mark goes away", len(run.marks) == 2)
        run.clear_marks()
        time.sleep(0.6)
        check("nothing is left on screen", orange(win32.frame_rect(win.hwnd)) == 0)
        for line in ('draw underline "Target 010" red', 'draw highlight "Target 020"', 'draw arrow "Target 030" -> "Target 050" "from here to there" blue',
                     'draw box "Target 071" -> "Target 092" purple "these"', 'write "Ready" green big'):
            r = bench.do(line)
            check(f"{line}: {r.status} {r.note}", r.status == "ok")
        time.sleep(2.5)
        img, _ = bench.eyes.screen.crop(win32.frame_rect(win.hwnd))
        if len(sys.argv) > 1:
            Image.fromarray(img).save(sys.argv[1].replace(".", "2."))
        check("five drawings touched nothing", len(events) == n + 1 and len(run.marks) == 5)
        run.do_erase(None)
        r = bench.do('mark "Not there" "x"')
        check("does not mark what is not there", r.status == "fail" and not run.marks)
    finally:
        bench.hands.disarm()
        overlay.close()
        bench.close_page()
        bench.eyes.close()
        time.sleep(0.4)
        import shutil
        shutil.rmtree(bench.profile, ignore_errors=True)
    print(f"TOTAL {sum(checks)}/{len(checks)}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
