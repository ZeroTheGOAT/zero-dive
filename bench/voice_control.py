"""Spoken commands, through the ZeroDive window, to real clicks and marks. The speech is synthetic and the
model is a stand-in with prepared replies (or a real one with --real). The microphone stays off.
"""
from __future__ import annotations

import re
import sys
import threading
import time
import traceback
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy import Bench, events  # noqa: E402
from end_to_end import Fake  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, win32  # noqa: E402
from zerodive.app import App  # noqa: E402
from zerodive.voice import RATE  # noqa: E402
from voice_test import speak  # noqa: E402

REAL = "--real" in sys.argv


def main() -> int:
    if REAL:
        full = agent_module.describe  # titles of the user's other windows are not sent in a test
        agent_module.describe = lambda scene, limit=300, **more: re.sub(r"(?m)^(?:Other|Minimized) windows: .*\n?", "", full(scene, limit, **more))
        models.load_env()
    else:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        models.CONFIG.update(ZERODIVE_BASE_URL=f"http://127.0.0.1:{server.server_port}", ZERODIVE_MODEL="custom:stand-in")
    bench = Bench()                      # waits until nobody is using the PC
    app = App(models.Model(), listen=False)
    checks, start = [], win32.cursor()

    def say(line, voice=1, wait=True, timeout=45):
        n, t = len(app.results), time.perf_counter()
        sound = speak(line, voice) * 0.5
        app.ear.feed(np.concatenate([np.zeros(4800, "float32"), sound]))
        done = time.perf_counter()
        app.ear.feed(np.zeros(int(RATE * 0.8), "float32"))
        while wait and len(app.results) == n and time.perf_counter() - t < timeout:
            time.sleep(0.02)
        time.sleep(0.1)
        return (app.results[-1] if len(app.results) > n else None), time.perf_counter() - done

    def check(name, good, extra=""):
        checks.append(bool(good))
        print(f"{'pass' if good else 'FAIL'}  {name}  {extra}", flush=True)

    def prompt(i=-1):
        content = Fake.seen[i]["messages"][1]["content"]
        return content if isinstance(content, str) else content[0]["text"]

    def shows(text):
        return any(text in c.name for c in bench.eyes.scene(1).controls)

    def drive():
        try:
            import comtypes
            comtypes.CoInitialize()
            end = time.perf_counter() + 30
            while not (app.ready.is_set() and app.ear) and time.perf_counter() < end:
                time.sleep(0.05)
            check("window, voice and agent are up", app.ear is not None)
            if app.ear.live:
                app.ear.live.want(True)
                print("      speech service connected:", app.ear.live.ready(20))
            app.mouth.enabled = False    # quiet during the test
            run = app.agent.runner
            o, s = say("Open calculator.")
            check('"open calculator"', o and o.status == "done" and "Calculator" in win32.title(win32.foreground()), f"{s:.1f} s after speaking")
            Fake.replies[:] = ['press escape\nclick button "Four"\nclick button "Seven"\nclick button "Multiply by"\nclick button "One"\n'
                               'click button "Two"\nclick button "Equals"\nexpect "Display is 564"\ndone "It is 564."\n',
                               'mark button "Square root" "This is the square root"\ndone "It is marked."\n',
                               'click button "Square root"\nexpect "Display is 23"\ndone "Done."\n']
            o, s = say("What is forty seven times twelve?")
            check('"what is 47 times 12"', o and "564" in o.answer and shows("Display is 564"), f"{s:.1f} s after speaking: {ascii(o and o.answer)}")
            o, s = say("Which button gives me the square root?")
            time.sleep(0.3)
            marked = [m.control.name for m in run.marks if m.control]
            check('"which button ..." marks it, without pressing', o and o.status == "done" and marked == ["Square root"]
                  and shows("Display is 564"), f"{s:.1f} s after speaking: {marked} {ascii(o and o.answer)}")
            panel, box = win32.frame_rect(app.hwnd), run.marks[0].rect if run.marks else (0, 0, 0, 0)
            check("the ZeroDive window does not cover the mark", panel[2] <= box[0] or panel[0] >= box[2] or panel[3] <= box[1] or panel[1] >= box[3])
            o, s = say("Okay, press it for me.")
            check('"press it for me" uses the memory', o and o.status == "done" and shows("Display is 23."), f"{s:.1f} s after speaking: {ascii(o and o.answer)}")
            check("old marks are gone", not run.marks)
            if not REAL:
                told = agent_module.remember(app.agent.chat)
                check("the whole chat is remembered for the model", all(x in told for x in ("square root", "564", "marked button", "Pressed"))
                      and ("forty" in told.lower() or "47" in told))
            if REAL:
                calc = win32.foreground()
                o, s = say("Uh, can you minimize the calculator?")
                check("minimize it", o and o.status == "done" and win32.user32.IsIconic(calc), f"{s:.1f} s after speaking")
                o, s = say("Open calculator.")
                o, s = say("Okay, close it.")
                time.sleep(0.3)
                check('"close it"', o and o.status == "done" and "Calculator" not in win32.title(win32.foreground()),
                      f"{s:.1f} s after speaking: {ascii(o and o.answer)}")
                print("      speech service:", app.ear.live and (app.ear.live.model, app.ear.live.problem), "| PC model used:", bool(app.ear.write.net))
            if "Calculator" in win32.title(win32.foreground()):
                win32.user32.PostMessageW(win32.foreground(), 0x0010, 0, 0)
                time.sleep(0.4)
            if REAL:
                return
            bench.page("traps")
            bench.hands.disarm()
            app.behind = win32.foreground()
            hits = lambda: [e.get("hit") for e in events]
            for word, expected in (("No.", "denied"), ("Yes.", "done")):
                Fake.replies[:] = ['click button "Delete everything"\n', 'done "Deleted."\n']
                n = len(app.results)
                say("Delete everything on the page.", wait=False)
                end = time.perf_counter() + 8
                while app.waiting != "confirm" and time.perf_counter() < end:
                    time.sleep(0.02)
                asked, before = app.waiting == "confirm", hits()
                say(word)
                o = app.results[-1] if len(app.results) > n else None
                check(f'asks first, then hears "{word}"', asked and "delete" not in before[len(before):] and o and o.status == expected
                      and ("delete" in hits()) == (expected == "done"), f"{o and o.status}: {ascii(o and o.answer)}")
            Fake.replies[:] = ['wait 9000\ndone "x"\n']
            n = len(app.results)
            say("Wait for a while.", wait=False)
            time.sleep(1.0)
            o, s = say("Stop.")
            check('"stop" stops it', o and o.status == "stopped", f"{s:.1f} s after speaking")
            Fake.replies[:] = ['wait 9000\ndone "x"\n', 'done "Understood."\n']
            say("Wait for a while.", wait=False)
            time.sleep(1.0)
            say("No, I meant the other one.")
            end = time.perf_counter() + 6
            while app.results[-1].answer != "Understood." and time.perf_counter() < end:
                time.sleep(0.05)
            check("a correction replaces the running task", app.results[-1].answer == "Understood." and "Wait for a while" in prompt())
            Fake.replies[:] = ['wait 3500\ndone "First."\n']
            n = len(app.results)
            say("Wait for a while.", wait=False)
            time.sleep(1.0)
            say("Open calculator.", wait=False)
            end = time.perf_counter() + 12
            while len(app.results) < n + 2 and time.perf_counter() < end:
                time.sleep(0.05)
            check("a second request waits for the first", [o.status for o in app.results[n:]] == ["done", "done"]
                  and "Calculator" in win32.title(win32.foreground()), ascii([o.answer for o in app.results[n:]]))
            if "Calculator" in win32.title(win32.foreground()):
                win32.user32.PostMessageW(win32.foreground(), 0x0010, 0, 0)
        except Exception:  # noqa: BLE001
            checks.append(False)
            traceback.print_exc()
        finally:
            app.ui.put(app.quit)

    threading.Thread(target=drive, daemon=True).start()
    app.root.mainloop()
    bench.hands.disarm()
    bench.close_page()
    bench.eyes.close()
    win32.user32.SetCursorPos(*start)
    time.sleep(0.4)
    import shutil
    shutil.rmtree(bench.profile, ignore_errors=True)
    print(f"TOTAL {sum(checks)}/{len(checks)}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
