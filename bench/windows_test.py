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
from skydive_tasks import BROWSER  # noqa: E402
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
    clicks, real_click = [], hands.click
    hands.click = lambda *a, **k: (clicks.append(a[:2]), real_click(*a, **k))[1]

    def clicked(times=1):                # with the mouse, not with a command
        good = len(clicks) == times
        clicks.clear()
        return good

    wide, high = win32.user32.GetSystemMetrics(0), win32.user32.GetSystemMetrics(1)
    near = lambda x, y: max(abs(a - b) for a, b in zip(win32.cursor(), (x, y))) <= 2
    try:
        front = lambda n: win32.foreground() == find(n).hwnd
        r = do('focus "ZeroDive test Alpha"'); check("bring to front", r.status == "ok" and front("Alpha"), r.note)
        r = do('minimize "ZeroDive test Alpha"'); check("minimize", r.status == "ok" and small("Alpha") and not small("Beta") and clicked(), r.note)
        r = do('focus "ZeroDive test Alpha"'); check("bring back a minimized window", r.status == "ok" and front("Alpha") and not small("Alpha"), r.note)
        r = do('maximize "ZeroDive test Beta"'); check("maximize", r.status == "ok" and win32.user32.IsZoomed(find("Beta").hwnd) and clicked(), r.note)
        real = win32.windows              # "all" is tried on the test windows only
        win32.windows = lambda *a, **k: [x for x in real(*a, **k) if x.title.startswith("ZeroDive test")]
        r = do("minimize all"); win32.windows = real
        check("minimize all", r.status == "ok" and small("Alpha") and small("Beta") and clicked(2), r.note)
        for place, x, y in (("bottom", wide // 2, high - 1), ("top left", 0, 0), ("middle", wide // 2, high // 2)):
            r = do(f"hover {place}"); check(f"mouse to the {place}", r.status == "ok" and near(x, y), r.note)
        r = do("hover left 200"); check("mouse 200 to the left", r.status == "ok" and near(wide // 2 - 200, high // 2), r.note)
        on_bar = lambda: win32.class_name(win32.root_at(*win32.cursor())) == "Shell_TrayWnd"
        r = do("hover taskbar"); time.sleep(1); check("mouse on the taskbar, which stays up", r.status == "ok" and on_bar(), r.note)
        do("hover middle"); time.sleep(1.5)
        r = do('hover taskbar "Start"'); check("mouse on a taskbar button", r.status == "ok" and on_bar() and "Start" in r.note, r.note)
        r = do('hover taskbar "Nothing like this"'); check("a missing taskbar button is not made up", r.status == "fail", r.note[:120])
        do('focus "ZeroDive test Alpha"')
        r = do('hover minimize "ZeroDive test Alpha"')
        check("mouse on a minimize button, without a click", r.status == "ok" and win32.root_at(*win32.cursor()) == find("Alpha").hwnd and clicked(0) and not small("Alpha"), r.note)
        do('focus "ZeroDive test Alpha"')
        l, t, rr, b = win32.frame_rect(find("Alpha").hwnd)
        hands.click((l + rr) // 2, (t + b) // 2)
        clicks.clear()
        text = "abcdefghijklmnopqrstuvwxyz Hello World! 123"
        r = do(f'type "{text}"'); time.sleep(.3)
        clicks.clear()
        got = (folder / "Alpha").read_text(encoding="utf-8")
        check("type into something that is not a text field", got == text and r.status != "fail", f"{r.status} {r.ms if hasattr(r, 'ms') else ''} {got!r}")
        r = do('close "ZeroDive test Beta"'); check("close by name", r.status == "ok" and not find("Beta") and clicked(), r.note)
        runner._has_text = lambda *_: True         # as if the window behind it showed the same words
        r = do('expect gone "ZeroDive test Beta"'); check("closed means its window, not the same words elsewhere", r.status == "ok", r.note)
        r = do('expect gone "ZeroDive test Alpha"'); check("but only for the window that was closed", r.status == "fail", r.note)
        del runner._has_text
        do('focus "ZeroDive test Alpha"')
        r = do("close"); check("close the front window", r.status == "ok" and not find("Alpha") and clicked(), r.note)
        r = do('close "ZeroDive test Beta"'); check("closing a missing window says that it is not there", r.status == "weak" and "nothing to close" in r.note, r.note)

        # Tabs, in a browser window of its own with an empty profile.
        pages = []
        for name in ("Apples", "Bananas", "Cherries"):
            pages.append(folder / f"{name}.html")
            pages[-1].write_text(f"<title>ZeroDive {name}</title><h1>{name}</h1>", "utf-8")
        chrome = subprocess.Popen([BROWSER, f"--user-data-dir={folder / 'profile'}", "--no-first-run", "--disable-sync", "--no-default-browser-check",
                                   "--window-size=1000,600", "--window-position=80,60", *(x.as_uri() for x in pages)])
        kids.append(chrome)
        mine = lambda: next((x for x in win32.windows() if x.title.startswith("ZeroDive ") and win32.pid_of(x.hwnd) == chrome.pid), None)
        end = time.time() + 15
        while not mine() and time.time() < end:
            time.sleep(0.1)
        if check("the test browser opened", mine()) is None and mine():
            do(f'focus "{mine().title}"')
            time.sleep(1.5)
            names = lambda: sorted(n for n in ("Apples", "Bananas", "Cherries") if any(c.role == "tab" and n in c.name for c in eyes.scene(1).controls))
            clicks.clear()
            r = do('close tab "Bananas"'); check("close a tab by name, with the mouse", r.status == "ok" and names() == ["Apples", "Cherries"] and clicked(), f"{r.note} {names()}")
            r = do("close tab"); check("close the tab in front", r.status == "ok" and len(names()) == 1 and clicked(), f"{r.note} {names()}")
            r = do('close tab "Bananas"'); check("a tab that is not there closes nothing", r.status == "fail" and len(names()) == 1 and not clicks, r.note)
            win32.user32.PostMessageW(mine().hwnd, 0x0010, 0, 0)
            chrome.wait(6)
    finally:
        hands.disarm()
        eyes.close()
        for k in kids:
            k.kill()
    print(f"TOTAL {sum(results)}/{len(results)}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
