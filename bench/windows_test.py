"""Closing, minimizing and bringing back windows, and typing into a page that has no text field. Uses its own test windows."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from accuracy import wait_for_idle  # noqa: E402
from zerodive import win32  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402
from zerodive.runner import Runner  # noqa: E402
from zerodive.script import parse  # noqa: E402

WINDOW = """
import sys, tkinter as tk
r = tk.Tk(); r.title(sys.argv[1]); r.geometry("500x300+" + sys.argv[2] + "+200")
out = open(sys.argv[3], "a", encoding="utf-8")
def key(e):
    out.write(e.char if e.char else ""); out.flush()
c = tk.Canvas(r, bg="white"); c.pack(fill="both", expand=True); c.bind("<Button-1>", lambda e: c.focus_set()); c.bind("<Key>", key)
r.mainloop()
"""


def main() -> int:
    wait_for_idle()
    folder = Path(tempfile.mkdtemp(prefix="zerodive-windows-"))
    kids = [subprocess.Popen([sys.executable, "-c", WINDOW, f"ZeroDive test {n}", str(x), str(folder / n)])
            for n, x in (("Alpha", 150), ("Beta", 750))]
    results = []

    def check(name, good, extra=""):
        results.append(bool(good))
        print("pass" if good else "FAIL", name, extra)

    find = lambda n: next((x for x in win32.windows(minimized=True) if x.title == f"ZeroDive test {n}"), None)
    end = time.time() + 10
    while not (find("Alpha") and find("Beta")) and time.time() < end:
        time.sleep(.05)
    eyes, hands = Eyes(), Hands()
    runner = Runner(eyes, hands)
    hands.arm()
    do = lambda line: runner.run(parse(line))
    small = lambda n: bool(win32.user32.IsIconic(find(n).hwnd))
    try:
        front = lambda n: win32.foreground() == find(n).hwnd
        r = do('focus "ZeroDive test Alpha"'); check("bring to front", r.status == "ok" and front("Alpha"), r.note)
        r = do('minimize "ZeroDive test Alpha"'); check("minimize", r.status == "ok" and small("Alpha") and not small("Beta"), r.note)
        r = do('focus "ZeroDive test Alpha"'); check("bring back a minimized window", r.status == "ok" and front("Alpha") and not small("Alpha"), r.note)
        r = do('maximize "ZeroDive test Beta"'); check("maximize", r.status == "ok" and win32.user32.IsZoomed(find("Beta").hwnd), r.note)
        real = win32.windows              # "all" is tried on the test windows only
        win32.windows = lambda *a, **k: [x for x in real(*a, **k) if x.title.startswith("ZeroDive test")]
        r = do("minimize all"); win32.windows = real
        check("minimize all", r.status == "ok" and small("Alpha") and small("Beta"), r.note)
        do('focus "ZeroDive test Alpha"')
        l, t, rr, b = win32.frame_rect(find("Alpha").hwnd)
        hands.click((l + rr) // 2, (t + b) // 2)
        text = "abcdefghijklmnopqrstuvwxyz Hello World! 123"
        r = do(f'type "{text}"'); time.sleep(.3)
        got = (folder / "Alpha").read_text(encoding="utf-8")
        check("type into something that is not a text field", got == text and r.status != "fail", f"{r.status} {r.ms if hasattr(r, 'ms') else ''} {got!r}")
        r = do('close "ZeroDive test Beta"'); check("close by name", r.status == "ok" and not find("Beta"), r.note)
        runner._has_text = lambda *_: True         # as if the window behind it showed the same words
        r = do('expect gone "ZeroDive test Beta"'); check("closed means its window, not the same words elsewhere", r.status == "ok", r.note)
        r = do('expect gone "ZeroDive test Alpha"'); check("but only for the window that was closed", r.status == "fail", r.note)
        del runner._has_text
        do('focus "ZeroDive test Alpha"')
        r = do("close"); check("close the front window", r.status == "ok" and not find("Alpha"), r.note)
        r = do('close "ZeroDive test Beta"'); check("closing a missing window is refused", r.status == "fail")
    finally:
        hands.disarm()
        eyes.close()
        for k in kids:
            k.kill()
    print(f"TOTAL {sum(results)}/{len(results)}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
