"""The bar under a real mouse and keyboard: speaker, typing, dragging, and the X and stop buttons that appear on hover. No microphone, no model."""
from __future__ import annotations

import ctypes
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import app as app_module  # noqa: E402
from zerodive import win32  # noqa: E402
from zerodive.agent import Outcome  # noqa: E402
from zerodive.allow import ALWAYS  # noqa: E402
from zerodive.hands import Interrupted  # noqa: E402


def main() -> int:
    app_module.SETTINGS = Path(tempfile.mkdtemp(prefix="zerodive-bar-")) / "window.json"
    start, checks, asked, forced = win32.cursor(), [], [], []
    while win32.idle_seconds() < 5:      # let the person at the PC finish first
        time.sleep(0.5)
    # Not on top of a ZeroDive that the person has open: these clicks and keys must not reach it.
    app_module.SETTINGS.write_text('{"place": [420, 420]}')
    if any(w.title == "ZeroDive" and w.rect[0] < 1100 and w.rect[2] > 200 and w.rect[1] < 900 and w.rect[3] > 300 for w in win32.windows()):
        raise SystemExit("NOT RUN: ZeroDive is open where this test needs the room")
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

    def keys(text):
        for ch in text:
            user.keybd_event(ord(ch), 0, 0, 0)
            user.keybd_event(ord(ch), 0, 2, 0)
            time.sleep(0.02)

    def middle(widget):
        return widget.winfo_rootx() + widget.winfo_width() / 2, widget.winfo_rooty() + widget.winfo_height() / 2

    shown = lambda: bool(user.IsWindowVisible(ctypes.c_void_p(app.parts[2])))

    def busy_checks():
        """The buttons during a task: ZeroDive types into another program, and clicks a button that lies under the bar."""
        folder = Path(tempfile.mkdtemp(prefix="zerodive-other-"))
        code = ("import ctypes; ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))\n"
                "import tkinter as t, pathlib as p; r=t.Tk(); r.title('ZeroDive test other'); "
                f"r.geometry('{app.wide + 60}x220+{app.x - 30}+{app.y - 34}'); d=p.Path(r'{folder}'); n=[0]\n"
                "def hit(): n[0]+=1; (d/'hits').write_text(str(n[0]))\n"
                "t.Button(r, text='Under the bar', command=hit).place(x=0, y=0, relwidth=1, height=100)\n"
                "e=t.Entry(r); e.place(x=5, y=150, relwidth=.9); e.bind('<KeyRelease>', lambda _: (d/'text').write_text(e.get()))\n"
                "r.after(200, e.focus_force); r.mainloop()")
        other = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        read = lambda name: (folder / name).read_text() if (folder / name).exists() else ""
        try:
            end = time.perf_counter() + 10
            while not (box := next((x for x in win32.windows() if x.title == "ZeroDive test other"), None)) and time.perf_counter() < end:
                time.sleep(0.05)
            time.sleep(0.5)
            win32.activate(box.hwnd)
            app.ui.put(app._stack)

            class Ear:
                on, level, last_voice, live = True, 0.0, time.perf_counter() + 999, None

                def open(self):
                    self.on = True

                def close(self):
                    self.on = False

                def forget(self):
                    pass
            app.ear, hands = Ear(), app.agent.hands
            under = (app.x + 60, app.y + app.high // 2)
            stopped = []

            def task(_task, _during="", _exact=None, _spoken=False):
                hands.arm()
                try:
                    hands.type("ab" * 100, slow=True)        # about 4 seconds
                    for _ in range(3):
                        while True:                          # as the runner does: wait for the user, then start over
                            try:
                                hands.give_way()
                                hands.regain()
                                hands.click(*under)
                                break
                            except Interrupted:
                                pass
                        time.sleep(0.3)
                    app.task_time = time.perf_counter()
                    hands.sleep(20)
                except Exception as e:  # noqa: BLE001
                    stopped.append(str(e))
                finally:
                    hands.disarm()
                return Outcome("stopped", "closed")
            app.agent.run, app.task_time = task, 0.0
            before = app.speaker
            app.ui.put(lambda: submit("Do something long."))
            time.sleep(0.6)
            click(*middle(app.button_sound))
            check("busy: the speaker button works", app.busy and app.speaker != before)
            click(*middle(app.button_sound))
            check("busy: and back", app.busy and app.speaker == before)
            click(*middle(app.button_mic))
            check("busy: the mic button works", app.busy and not app.ear.on)
            click(*middle(app.button_mic))
            check("busy: and back", app.busy and app.ear.on)
            check("busy: the program in front keeps the keyboard", win32.foreground() == box.hwnd)
            click(app.x + 90 * u, app.y + app.high / 2)       # the user types in the bar while ZeroDive types elsewhere
            written = read("text")
            check("busy: a click in the bar brings the keyboard there", win32.foreground() == app.hwnd and app.typing > 0)
            keys("ZZZZ ZZZZ")
            time.sleep(1.5)
            check("busy: what the user types is in the bar and not in the program", app.entry.get().lower() == "zzzz zzzz" and "z" not in read("text").lower(), f"{app.entry.get()!r}")
            check("busy: ZeroDive waits meanwhile", len(read("text")) - len(written) < 6, f"{len(written)} -> {len(read('text'))}")
            keys("\x1b")
            time.sleep(0.3)
            keys("\x1b")
            time.sleep(0.4)
            check("busy: Esc clears the bar, then gives the keyboard back", not app.entry.get() and not app.typing and win32.foreground() == box.hwnd and not stopped, str(stopped))
            rest = middle(app.button_sound)
            move(*rest)                                       # the user waits with the pointer on the bar
            end = time.perf_counter() + 25
            while not app.task_time and not stopped and time.perf_counter() < end:
                time.sleep(0.05)
            time.sleep(0.2)
            check("busy: nothing typed was lost", read("text") == "ab" * 100, f"{len(read('text'))} of 200 {stopped}")
            check("busy: ZeroDive can click what is under the bar", read("hits") == "3", f"{read('hits')} of 3")
            x, y = win32.cursor()
            check("busy: the pointer comes back to the bar", abs(x - rest[0]) < 3 and abs(y - rest[1]) < 3, f"{rest} -> {(x, y)}, {stopped}")
            move(app.x + app.wide / 2, app.y + app.high / 2)
            check("busy: the X is there", app.busy and shown())
            t = time.perf_counter()
            click(app.x + app.wide - round(6 * u), app.y + round(3 * u))
            check("busy: the X stops the task and closes", app.closing and bool(stopped), f"{time.perf_counter() - t:.1f} s {stopped}")
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(other.pid)], capture_output=True)

    def drive():
        try:
            app.ready.wait(15)
            move(app.x + app.wide / 2, app.y + app.high + 250 * u)
            check("no X while the mouse is elsewhere", not shown())
            check("and no stop button", not app.button_stop.winfo_ismapped())
            click(*middle(app.button_sound))
            check("the speaker button turns the voice off", not app.speaker and '"speaker": false' in app_module.SETTINGS.read_text())
            check("the X appears on hover", shown())
            check("and the stop button", app.button_stop.winfo_ismapped())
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
            low = app.high
            click(app.x + 90 * u, app.y + app.high / 2)
            keys("THIS IS A MUCH LONGER REQUEST THAT DOES NOT FIT INTO ONE LINE OF THE BAR AT ALL")
            time.sleep(0.2)
            check("the bar grows with a long text", app.high >= low + 2 * app.line, f"{low} -> {app.high}")
            keys("\r")
            time.sleep(0.3)
            check("and shrinks when it is sent", app.high == low and asked[-1].lower().endswith("bar at all") and "\n" not in asked[-1], asked[-1])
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
                app.agent.run = lambda task, _during="", _exact=None, _spoken=False: (app.agent.show("a step"), time.sleep(0.3), during.append(app.card_high > 0),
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

            def permission(answer, choices="\n\nAllow it?"):
                """Ask like the agent does, answer like a user does."""
                got = []
                asking = threading.Thread(target=lambda: got.append(app._confirm('Can I click "Send"?\nin "Mail"' + choices)))
                asking.start()
                time.sleep(0.4)
                answer()
                asking.join(3)
                time.sleep(0.2)
                return got

            say = lambda text, over=False: lambda: app.ui.put(lambda: submit(text, spoken=True, over=over))

            def press(tag):
                l, t, r, b = app.permit.bbox(tag)
                click(app.permit.winfo_rootx() + (l + r) / 2, app.permit.winfo_rooty() + (t + b) / 2)
            check("money has no button for the whole task", not app.permit_lasts)
            check("Allow allows", permission(lambda: press("button1")) == [True])
            check("Don't allow refuses", permission(lambda: press("button0")) == [False])
            check("Allow for this task", permission(lambda: press("button2"), "\n\nAllow it, or for this task?") == [ALWAYS] and app.permit_lasts)
            check("a spoken 'don't ask again' is passed on", permission(say("Yes, don't ask me again.")) == ["Yes, don't ask me again."])
            check("a spoken no refuses", permission(lambda: app.ui.put(lambda: submit("No.", spoken=True))) == [False])
            check("a spoken yes allows", permission(say("Yes, send it.")) == [True])
            check("other words are passed on, not lost", permission(say("Don't send, continue.")) == ["Don't send, continue."])
            check("also when said over the question", permission(say("Don't send, continue.", True)) == ["Don't send, continue."])
            check("a stray word changes nothing", permission(lambda: (say("Scrawny.")(), time.sleep(0.4), check("and is shown", "Scrawny" in app.permit_heard), press("button0"))) == [False])
            check("the question goes away", not app.card_high and not app.waiting)
            ended = []

            def long_task(_task, _during="", _exact=None, _spoken=False):
                app.agent.hands.arm()
                try:
                    app.agent.hands.sleep(20)
                except Exception as e:  # noqa: BLE001
                    ended.append(str(e))
                finally:
                    app.agent.hands.disarm()
                return Outcome("stopped", ended[-1] if ended else "nobody stopped it")
            app.agent.run = long_task
            app.ui.put(lambda: submit("Do something long."))
            time.sleep(0.5)
            move(app.x + 90 * u, app.y + app.high / 2)
            click(*middle(app.button_stop))
            time.sleep(0.3)
            check("the stop button ends the task, and the bar stays", ended == ["you pressed stop"] and not app.busy and not app.closing and bool(user.IsWindowVisible(ctypes.c_void_p(app.hwnd))), str(ended))
            busy_checks()
            time.sleep(1.5)              # the X ends the main loop before this is over
        finally:
            user.mouse_event(4, 0, 0, 0, 0)
            if not app.closing:
                forced.append(1)
                app.ui.put(app.quit)

    driver = threading.Thread(target=drive, daemon=True)
    driver.start()
    app.root.mainloop()
    driver.join(5)
    check("the X closes ZeroDive", not forced and app.closing)
    user.SetCursorPos(*start)
    print(f"TOTAL {sum(checks)}/{len(checks)}")
    return 0 if len(checks) == 44 and all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
