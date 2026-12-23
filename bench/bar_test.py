"""The bar under a real mouse and keyboard: speaker, typing, dragging, and the X that appears on hover. No microphone, no model."""
from __future__ import annotations

import ctypes
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import app as app_module  # noqa: E402
from zerodive import win32  # noqa: E402
from zerodive.agent import Outcome  # noqa: E402


def main() -> int:
    app_module.SETTINGS = Path(tempfile.mkdtemp(prefix="zerodive-bar-")) / "window.json"
    start, checks, asked, forced = win32.cursor(), [], [], []
    while win32.idle_seconds() < 5:      # let the person at the PC finish first
        time.sleep(0.5)
    app = app_module.App(None, voice=False)
    submit = app.submit
    app.submit = lambda text, **_: asked.append(text)
    u = app.unit
    user = win32.user32

    def check(name, good, extra=""):
        checks.append(bool(good))
        print("pass" if good else "FAIL", name, extra, flush=True)

    def move(x, y):
        user.SetCursorPos(round(x), round(y))
        time.sleep(0.25)

    def button(down):
        user.mouse_event(2 if down else 4, 0, 0, 0, 0)
        time.sleep(0.06)

    def click(x, y):
        move(x, y)
        button(True)
        button(False)
        time.sleep(0.25)

    def middle(widget):
        return widget.winfo_rootx() + widget.winfo_width() / 2, widget.winfo_rooty() + widget.winfo_height() / 2

    shown = lambda: bool(user.IsWindowVisible(ctypes.c_void_p(app.parts[2])))

    def drive():
        try:
            app.ready.wait(15)
            move(app.x + app.wide / 2, app.y + app.high + 250 * u)
            check("no X while the mouse is elsewhere", not shown())
            click(*middle(app.button_sound))
            check("the speaker button turns the voice off", not app.speaker and '"speaker": false' in app_module.SETTINGS.read_text())
            check("the X appears on hover", shown())
            click(*middle(app.button_sound))
            check("and on again", app.speaker)
            click(app.x + 90 * u, app.y + app.high / 2)
            for key in "HELLO":
                user.keybd_event(ord(key), 0, 0, 0)
                user.keybd_event(ord(key), 0, 2, 0)
                time.sleep(0.03)
            user.keybd_event(13, 0, 0, 0)
            user.keybd_event(13, 0, 2, 0)
            time.sleep(0.3)
            check("a click in the bar lets you type", [a.lower() for a in asked] == ["hello"], str(asked))
            before = (app.x, app.y)
            move(app.x + 90 * u, app.y + app.high / 2)
            button(True)
            for i in range(1, 9):
                user.SetCursorPos(round(before[0] + 90 * u - 20 * i), round(before[1] + app.high / 2 + 15 * i))
                time.sleep(0.03)
            button(False)
            time.sleep(0.3)
            check("dragging moves it", (app.x, app.y) == (before[0] - 160, before[1] + 120), f"{before} -> {(app.x, app.y)}")
            move(app.x + app.wide / 2, app.y + app.high + 250 * u)
            check("the X goes away again", not shown())

            def subtitle(text, status="done", answer="It is 564."):
                """What the card shows while the request runs, and after it."""
                n, during = len(app.results), []
                app.agent.run = lambda task, _during="": (app.agent.show("a step"), time.sleep(0.3), during.append(app.card_high > 0),
                                                         Outcome(status, answer))[-1]
                app.ui.put(lambda: submit(text))
                end = time.perf_counter() + 5
                while len(app.results) == n and time.perf_counter() < end:
                    time.sleep(0.02)
                time.sleep(0.25)
                if app.opened:
                    print('      (the chat is open)')
                return during[0], app.card_high > 0

            check("a question gets a subtitle", subtitle("What is 47 times 12?") == (True, True))
            check("a command does not, and folds the last one away", subtitle("Click the second one.") == (False, False))
            check("a command that failed says so", subtitle("Click the third one.", "failed", "no such button") == (False, True))
            app.ui.put(app.toggle_subtitles)
            time.sleep(0.2)
            check("switched off: no subtitle for a question", subtitle("What is 47 times 12?") == (False, False)
                  and '"subtitles": false' in app_module.SETTINGS.read_text())
            check("the chat still has everything", len(app.said) >= 8)

            def permission(answer):
                """Ask like the agent does, answer like a user does."""
                got = []
                asking = threading.Thread(target=lambda: got.append(app._confirm('ZeroDive wants to click "Send"\nin "Mail"\n\nAllow it?')))
                asking.start()
                time.sleep(0.4)
                answer()
                asking.join(3)
                time.sleep(0.2)
                return got

            def press(tag):
                l, t, r, b = app.permit.bbox(tag)
                click(app.permit.winfo_rootx() + (l + r) / 2, app.permit.winfo_rooty() + (t + b) / 2)
            check("Allow allows", permission(lambda: press("button1")) == [True])
            check("Don't allow refuses", permission(lambda: press("button0")) == [False])
            check("a spoken no refuses", permission(lambda: app.ui.put(lambda: submit("No.", spoken=True))) == [False])
            check("the question goes away", not app.card_high and not app.waiting)
            move(app.x + app.wide / 2, app.y + app.high / 2)
            click(app.x + app.wide - round(6 * u), app.y + round(3 * u))
            time.sleep(1.5)              # the X ends the main loop before this is over
        finally:
            user.mouse_event(4, 0, 0, 0, 0)
            if not app.closing:
                forced.append(1)
                app.ui.put(app.quit)

    threading.Thread(target=drive, daemon=True).start()
    app.root.mainloop()
    check("the X closes ZeroDive", not forced and app.closing)
    user.SetCursorPos(*start)
    print(f"TOTAL {sum(checks)}/{len(checks)}")
    return 0 if len(checks) == 17 and all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
