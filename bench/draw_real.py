"""Does a real model draw the right thing in the right place? On a made-up picture without any buttons to go by.

python bench/draw_real.py [picture.png]   saves what the user would see
"""
from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

os.environ["ZERODIVE_SHOW_IN_CAPTURE"] = "1" if len(sys.argv) > 1 else "0"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_model  # noqa: E402,F401  (leaves out the titles of other windows)
from accuracy import Bench, events  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, win32  # noqa: E402
from zerodive.overlay import Overlay  # noqa: E402


def main() -> int:
    models.load_env()
    model, overlay, results = models.Model(), Overlay(), []
    overlay.ready()
    model.warm()
    bench, start = Bench(), win32.cursor()
    agent = agent_module.Agent(model, bench.eyes, bench.hands, confirm=lambda t: False, ask=lambda q: "I don't know",
                               show=lambda s: print("   ", ascii(s)[:150]), overlay=overlay)
    marks = agent.runner.marks

    def case(task, check):
        overlay_was, n = [m.id for m in marks], len(events)
        o = agent.run(task)
        good = o.status == "done" and bool(check()) and len(events) == n
        results.append(good)
        print(f"{'pass' if good else 'FAIL'}  {task}\n      {o.status}: {ascii(o.answer)[:150]} | {o.seconds:.1f} s, {o.calls} calls | "
              + "; ".join(f"{m.colour} {m.shape} {m.rect}" for m in marks), flush=True)

    try:
        win = bench.page("picture")
        c = next(c for c in bench.eyes.scene().controls if c.name == "a picture").rect
        k = (c[2] - c[0]) / 1002
        at = lambda l, t, r, b: tuple(round(v) for v in (c[0] + (l + 1) * k, c[1] + (t + 1) * k, c[0] + (r + 1) * k, c[1] + (b + 1) * k))
        star, house, words = at(141, 88, 259, 200), at(685, 260, 865, 440), at(430, 92, 610, 128)

        def around(m, thing, slack=0.08, most=4.5):
            """The drawing covers the thing and is not much bigger."""
            l, t, r, b = m.rect
            sx, sy = (thing[2] - thing[0]) * slack, (thing[3] - thing[1]) * slack
            return (l <= thing[0] + sx and t <= thing[1] + sy and r >= thing[2] - sx and b >= thing[3] - sy
                    and (r - l) * (b - t) <= most * (thing[2] - thing[0]) * (thing[3] - thing[1]))

        def near(p, thing, far=60):
            return thing[0] - far <= p[0] <= thing[2] + far and thing[1] - far <= p[1] <= thing[3] + far

        shot = lambda: bench.eyes.screen.crop(win32.frame_rect(win.hwnd))[0]
        case("draw a circle around the yellow star", lambda: len(marks) == 1 and marks[0].shape in ("circle", "path") and around(marks[0], star))
        case("make it blue and thicker", lambda: len(marks) == 1 and marks[0].colour == "blue" and marks[0].size > 1 and around(marks[0], star))
        case("now draw an arrow from the star to the house", lambda: len(marks) == 2 and marks[-1].shape == "arrow"
             and near(marks[-1].points[0], star) and near(marks[-1].points[1], house))
        case("underline the words Hello world in red", lambda: marks[-1].colour == "red" and marks[-1].shape in ("underline", "line", "path")
             and near(marks[-1].rect[:2], words, 25) and near(marks[-1].rect[2:], words, 25))
        if len(sys.argv) > 1:
            from PIL import Image
            time.sleep(3)
            Image.fromarray(shot()).save(sys.argv[1])
        case("take all of that off the screen", lambda: not marks)
        case("draw a smiley face in the empty space at the bottom left", lambda: len(marks) >= 3)
        if len(sys.argv) > 1:
            time.sleep(4)
            Image.fromarray(shot()).save(sys.argv[1].replace(".", "2."))
        case("where is the house?", lambda: len(marks) == 1 and near(((marks[0].rect[0] + marks[0].rect[2]) / 2, (marks[0].rect[1] + marks[0].rect[3]) / 2), house, 0))
    finally:
        bench.hands.disarm()
        overlay.close()
        bench.close_page()
        bench.eyes.close()
        win32.user32.SetCursorPos(*start)
        time.sleep(0.4)
        shutil.rmtree(bench.profile, ignore_errors=True)
    print(f"TOTAL {sum(results)}/{len(results)}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
