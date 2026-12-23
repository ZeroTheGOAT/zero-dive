"""Closes the Notepad tab a stopped typing test left behind. Touches only a tab named zerodive-typing-test."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import win32  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402

MARK = "zerodive-typing-test"

if __name__ == "__main__":
    win = next((w for w in win32.windows() if MARK in w.title), None)
    if not win:
        raise SystemExit("no test tab open")
    eyes, hands = Eyes(), Hands()
    try:
        win32.activate(win.hwnd)
        time.sleep(0.4)
        for c in eyes.scene(3).controls:
            print(c.id, c.role, ascii(c.name)[:70], ascii(c.value)[:50], c.state, c.focused)
        assert MARK in win32.title(win32.foreground())
        hands.arm()
        hands.press("ctrl+w")
        time.sleep(0.8)
        for c in eyes.scene(3).controls:
            if c.role == "button":
                print("after ctrl+w:", ascii(c.name)[:60], c.rect)
            if c.role == "button" and c.name.replace("\u2019", "'").lower() == "don't save":
                hands.click(*c.center)
                break
        time.sleep(0.5)
        print("closed:", not any(MARK in w.title for w in win32.windows()))
    finally:
        hands.disarm()
        eyes.close()
