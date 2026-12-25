"""The chimp test on humanbenchmark.com, in a throwaway browser profile, with the real mouse.

The model in use gets the task in plain words, reads the numbers and chooses every click itself.
Add a name such as end.png to save a picture of the end.

Don't touch the mouse while it runs. Press Esc to stop.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_model  # noqa: E402,F401  (leaves out the titles of other windows)
from accuracy import BROWSER, Bench  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, win32  # noqa: E402


def main() -> int:
    picture = next((x for x in sys.argv[1:] if x.endswith(".png")), "")
    bench, start = Bench(), win32.cursor()
    browser = subprocess.Popen([BROWSER, f"--user-data-dir={bench.profile}", "--no-first-run", "--disable-sync", "--no-default-browser-check",
                                "--window-size=1280,900", "--app=https://humanbenchmark.com/tests/chimp"])
    win = None
    try:
        end = time.perf_counter() + 30
        while not win and time.perf_counter() < end:
            time.sleep(0.2)
            win = next((w for w in win32.windows() if "Chimp" in w.title and w.exe == "chrome.exe"), None)
        if not win or not win32.activate(win.hwnd):
            raise SystemExit("the test did not open")
        bench.hands.arm()
        end = time.perf_counter() + 30
        while not any(c.name == "Start Test" for c in bench.runner.look().controls):
            if time.perf_counter() > end:
                raise SystemExit("the test did not load")
            time.sleep(0.5)
        words = lambda: [c.name for c in bench.eyes.scene(1).controls if c.role in ("text", "button")]
        models.load_env()
        model = models.Model()
        agent = agent_module.Agent(model, bench.eyes, bench.hands, confirm=lambda t: False, ask=lambda q: "Decide yourself",
                                   show=lambda s: print("   ", ascii(s)[:170], flush=True))
        o = agent.run("Play this chimp test properly until it is over. Click the numbers in order.")
        print(f"{model.spec}: {o.status}: {ascii(o.answer)[:200]} | {o.seconds:.0f} s, {o.calls} calls, tokens {o.tokens}")
        shown = words()
        if picture:
            from PIL import Image
            Image.fromarray(bench.eyes.screen.crop(win32.frame_rect(win.hwnd))[0]).save(picture)
        print("on the screen at the end:", ascii(shown[:14]))
        strikes = next((x for x in shown if re.fullmatch(r"\d of 3", x)), "none shown")
        print("strikes:", strikes)
        return 1 if strikes[0] in "123" or not any(re.search("score|NUMBERS", x, re.I) for x in shown) else 0
    finally:
        bench.hands.disarm()
        bench.eyes.close()
        if win:
            win32.user32.PostMessageW(win.hwnd, 0x0010, 0, 0)
        win32.user32.SetCursorPos(*start)
        try:
            browser.wait(5)
        except subprocess.TimeoutExpired:
            browser.terminate()
        time.sleep(0.5)
        shutil.rmtree(bench.profile, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
