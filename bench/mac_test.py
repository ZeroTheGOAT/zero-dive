"""ZeroDive on a real Mac: real apps, mouse, keyboard and screen. No model and no microphone.

    .venv/bin/python bench/mac_test.py control      reading and working other apps
    .venv/bin/python bench/mac_test.py bar          ZeroDive's own bar and settings
    .venv/bin/python bench/mac_test.py app          the app that mac/install.sh made

It uses the mouse and keyboard for about a minute each, so leave them alone meanwhile.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SHOTS = Path("shots")
checks: list[bool] = []


def check(name: str, good, extra: object = "") -> bool:
    checks.append(bool(good))
    print("pass" if good else "FAIL", name, extra, flush=True)
    return bool(good)


def part(function):
    """One group of checks. What breaks inside of it does not stop the others."""
    @functools.wraps(function)
    def run(*args):
        start = time.perf_counter()
        try:
            function(*args)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            check(function.__name__, False, "broke")
        photo(function.__name__)
        print(f"     ({function.__name__}: {time.perf_counter() - start:.1f} s)", flush=True)
    return run


def photo(name: str) -> None:
    SHOTS.mkdir(exist_ok=True)
    subprocess.run(["screencapture", "-x", str(SHOTS / f"{name}.png")], timeout=20)


def until(test, seconds: float = 5) -> bool:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        if test():
            return True
        time.sleep(0.05)
    return bool(test())


# --- other apps ---------------------------------------------------------------------------------
PAGE = """<!doctype html><title>ZeroDive page</title><body style="font:18px sans-serif">
<h1>Fruit shop</h1><label>Name <input id=n></label> <label><input type=checkbox> Fresh only</label>
<p><button onclick="document.getElementById('o').textContent='You chose apples'">Apples</button>
<button onclick="document.getElementById('o').textContent='You chose pears'">Pears</button><p id=o>Nothing chosen</p>
<a href="#x">More fruit</a><div style="height:3000px"></div><button>At the very end</button>"""


def control() -> None:
    from zerodive.eyes import Eyes
    from zerodive.hands import Hands
    from zerodive.overlay import Overlay
    from zerodive.runner import Runner
    from zerodive.script import parse
    from zerodive.system import desktop, keys

    check("macOS allows seeing and clicking", not desktop.missing_permissions(), desktop.missing_permissions())
    eyes, overlay = Eyes(), Overlay()
    check("the drawing window is there", overlay.ready())
    hands = Hands(watch_user=False)
    runner = Runner(eyes, hands, confirm=lambda text: print("     asked:", text.replace("\n", " | ")) or True, overlay=overlay)
    hands.arm()

    def do(line: str, wanted: tuple = ("ok",)):
        result = runner.run(parse(line))
        check(line.replace("\n", "\\n"), result.status in wanted, f"-> {result.status} [{result.ms:.0f} ms] {result.note[:160]}")
        return result

    def names(scene) -> str:
        return ", ".join(f'{c.role} "{c.name[:20]}"' for c in scene.controls[:60])

    @part
    def mouse():
        wide, high = desktop.screen_size()
        hands.move(wide // 2, high // 2)
        check("the pointer goes where it should", desktop.cursor() == (wide // 2, high // 2), desktop.cursor())
        frame = eyes.screen.frame()
        check("a picture has one pixel for each point", frame.shape[:2] == (high, wide) and frame.any(), (frame.shape, wide, high))
        l, t, r, b = desktop.monitor_rect(5, 5)
        check("room without the menu bar", t >= 20 and r <= wide and b <= high, (l, t, r, b))

    @part
    def textedit():
        note = Path(tempfile.mkdtemp(prefix="zerodive-")) / "zerodive note.txt"
        note.write_text("first\n")
        do(f'open "{note}"')
        win = desktop.describe(desktop.foreground())
        check("its window is in front", win.exe == "TextEdit" and "zerodive note" in win.title, win)
        scene = runner.look()
        check("the text can be read", any(c.role == "document" and "first" in c.value for c in scene.controls), names(scene))
        check("the menu bar is on the list", any(c.role == "menuitem" and c.name == "Format" for c in scene.controls), names(scene))
        do("press cmd+a", ("ok", "weak"))        # no control tells of a selection; the next checks show whether it was there
        do(r'type "Hello Mac, 5 < 6 & \"quotes\" नमस्ते 日本 🙂"')
        value = next((c.value for c in eyes.scene(2).controls if c.role == "document"), "")
        check("exactly this was typed", value.strip() == 'Hello Mac, 5 < 6 & "quotes" नमस्ते 日本 🙂', repr(value))
        hands.press("cmd+a")
        hands.type_keys("Real Keys: a-Z, (1+2)?")
        until(lambda: any("(1+2)?" in c.value for c in eyes.scene(2).controls), 3)
        value = next((c.value for c in eyes.scene(2).controls if c.role == "document"), "")
        check("real keys write the same", value.strip() == "Real Keys: a-Z, (1+2)?", repr(value))
        do('click "Format"')
        scene = eyes.scene(2)
        photo("open menu")
        check("an open menu can be read", any(c.role == "menuitem" and c.name.startswith("Make Rich Text") for c in scene.controls), names(scene))
        do("press esc", ("ok", "weak"))
        do('drag "Format" -> "Format"', ("ok", "weak", "fail"))
        do("press esc", ("ok", "weak"))
        do("press cmd+s", ("ok", "weak"))
        check("saved with cmd+s", until(lambda: "Real Keys" in note.read_text(), 4), note.read_text()[:60])

    @part
    def asks_first():
        """The agent with a pretend model: macOS is asked what is there, and a screenshot is only the fallback."""
        from zerodive.agent import Agent
        from zerodive.eyes import tells_nothing
        from zerodive.models import Timing

        class Pretend:
            vision, scale, swap, thinking, timing = True, "1000", False, False, Timing()

            def __init__(self):
                self.replies, self.seen, self.texts = [], [], []

            def stream(self, system, text, image="", *_, **__):
                self.seen.append(bool(image))
                self.texts.append(text)
                yield self.replies.pop(0)

        model, taken, real = Pretend(), [], eyes.screen.jpeg
        eyes.screen.jpeg = lambda *a, **k: taken.append(1) or real(*a, **k)
        agent = Agent(model, eyes, hands, confirm=lambda text: True, show=lambda text: print("    ", text), overlay=overlay)

        def say(words, *replies):
            model.replies, model.seen, model.texts = list(replies), [], []
            taken.clear()
            out = agent.run(words)
            return out, list(model.seen), len(taken)

        try:
            for app in ("TextEdit", "Calculator"):
                do(f'open "{app}"')
                scene = runner.look()
                check(f"macOS tells what is in {app}", not tells_nothing(scene), names(scene))
            eight = next((c.name for c in scene.controls if c.role == "button" and c.name.lower() in ("8", "eight")), "8")
            press = f'click button "{eight}"\ndone "Pressed."\n'
            out, seen, count = say("press the eight", press)
            check("a command needs no screenshot", out.status == "done" and seen == [False] and not count, (out, seen, count))
            check("the model gets the buttons as text", f'button "{eight}"' in model.texts[0], model.texts[0][:300])
            out, seen, count = say("press the eight", press)
            check("the same words again bring one", out.status == "done" and seen == [True] and count == 1, (out, seen, count))
            out, seen, count = say("what is on the display?", 'done "Eighty-eight."\n')
            check("the next command needs none again", seen == [False] and not count, (out, seen, count))
            out, seen, count = say("that's wrong", 'done "Sorry."\n')
            check("a complaint brings one", seen == [True] and count == 1, (out, seen, count))
            out, seen, count = say("what do you see?", "look\n", 'done "A calculator."\n')
            check("so does a look by the model", seen == [False, True] and count == 1, (out, seen, count))
        finally:
            eyes.screen.jpeg = real
            hands.arm()
            do('close "Calculator"')
            do('close "TextEdit"', ("ok", "weak", "fail"))

    @part
    def windows():
        win = runner.window("textedit")
        if not check("the window is found by the name of its app", win):
            return
        do('maximize "zerodive note"')
        photo("maximized")
        do('minimize "zerodive note"')
        photo("minimized")
        check("it is on the list of minimized windows", any(x.hwnd == win.hwnd for x in desktop.windows(minimized=True)))
        do('focus "zerodive note"')
        do('hover close "zerodive note"')
        do('close "zerodive note"')
        check("it is really closed", not desktop.shown(win.hwnd))

    @part
    def calculator():
        do('open "Calculator"')
        scene = runner.look()
        print("    ", names(scene))
        for key in "12+30=":
            hands.type_keys(key)
            time.sleep(0.05)
        check("Calculator says 42", until(lambda: any("42" in c.name + c.value for c in eyes.scene(2).controls), 3), names(eyes.scene(2)))
        seven = next((c for c in eyes.scene(2).controls if c.role == "button" and c.name in ("7", "Seven", "seven")), None)
        if check("the button 7 is on the list", seven):
            do(f'click "{seven.name}"', ("ok", "weak"))
        do('mark "' + (seven.name if seven else "7") + '" "Press here"')
        time.sleep(1.2)
        frame = eyes.screen.crop(seven.rect if seven else (0, 0, 300, 300))[0]
        orange = ((frame[..., 0] > 230) & (frame[..., 1] > 80) & (frame[..., 1] < 130) & (frame[..., 2] < 40)).mean()
        print(f"     orange in our own picture: {orange:.3f}")
        do("erase")
        do('close "Calculator"')

    @part
    def dock():
        do("hover taskbar")
        do('hover taskbar "Finder"')
        photo("dock")
        do('click taskbar "Finder"', ("ok", "weak"))
        check("the Finder is in front", until(lambda: desktop.exe_of(desktop.pid_of(desktop.foreground())) == "Finder", 3), desktop.describe(desktop.foreground()))
        scene = runner.look()
        check("the Finder can be read", scene.readable and any(c.name == "File" for c in scene.controls), names(scene))
        result = runner.run(parse("press cmd+shift+n"))
        print("    ", result.status, result.note)

    @part
    def browser():
        folder = Path(tempfile.mkdtemp(prefix="zerodive-web-"))
        (folder / "index.html").write_text(PAGE)

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}/"
        for app in ("Safari", "Google Chrome"):
            path = f"/Applications/{app}.app"
            if not os.path.exists(path):
                print("     no", app)
                continue
            runner.browser, runner.closed = [path], (0, "")
            # Don't leave the pointer over a tab after closing the previous
            # browser. Chrome's hover card can become the front window.
            wide, high = desktop.screen_size()
            hands.move(wide // 2, high // 2)
            do(f'open "{address}"')
            photo(f"{app} opened")
            until(lambda: runner._has_text(runner.look(), "Apples"), 20)
            scene = runner.look()
            check(f"{app}: the page can be read", runner._has_text(scene, "Fruit shop") and any(c.role == "button" and c.name == "Pears" for c in scene.controls), names(scene))
            do('click "Pears"')
            do('expect "You chose pears"')
            do('type "Name" "Zero"')
            do('click checkbox "Fresh only"')
            do("scroll down 5")
            do("press cmd+t", ("ok", "weak"))
            do("close tab", ("ok",))
            print("     tabs:", [(c.name, c.state) for c in eyes.scene(2).controls if c.role == "tab"])
            photo(f"{app} done")
            do(f'close "{app}"')
        server.shutdown()

    @part
    def drawing():
        desktop.activate(next((w.hwnd for w in desktop.windows()), 0))
        runner.run(parse('write "Hello from ZeroDive" blue big'))
        time.sleep(1.2)
        wide, high = desktop.screen_size()
        frame = eyes.screen.frame().astype(int)
        blue = (abs(frame - [0x2F, 0x8C, 0xFF]).max(axis=2) < 40)[high // 5:high * 4 // 5].sum()
        print(f"     blue pixels in our own picture: {blue}")
        check("our own pictures leave the drawings out", blue < 300, blue)
        runner.clear_marks()

    @part
    def stopping():
        keys.post(keys.key(keys.ESC))
        time.sleep(0.03)
        check("Esc is noticed", keys.esc_down())
        keys.post(keys.key(keys.ESC, up=True))
        time.sleep(0.03)
        check("and that it is up again", not keys.esc_down())
        before = desktop.last_input()
        hands.press("shift")
        hands.press("esc")
        check("a key press is counted", until(lambda: desktop.last_input() != before, 1), (before, desktop.last_input()))

    try:
        for test in (mouse, textedit, windows, calculator, asks_first, dock, browser, drawing, stopping):
            test()
    finally:
        overlay.close()
        eyes.close()


# --- the bar ------------------------------------------------------------------------------------
def bar() -> None:
    os.environ["ZERODIVE_SHOW_IN_CAPTURE"] = "1"      # so that it can be photographed
    from zerodive import app as app_module
    from zerodive.system import desktop, keys

    app_module.SETTINGS = Path(tempfile.mkdtemp(prefix="zerodive-bar-")) / "window.json"
    subprocess.run(["open", "-a", "TextEdit", str(ROOT / "requirements.txt")])
    time.sleep(3)
    app = app_module.App(None, voice=False)
    print("     Tk", app.root.tk.call("info", "patchlevel"))
    asked: list[str] = []

    def on_ui(action):
        out, done = [], threading.Event()
        app.ui.put(lambda: (out.append(action()), done.set()))
        assert done.wait(5), "the window does not answer"
        return out[0]

    def middle(widget):
        return on_ui(lambda: (widget.winfo_rootx() + widget.winfo_width() // 2, widget.winfo_rooty() + widget.winfo_height() // 2))

    def click(x, y, name="left"):
        keys.post(keys.move(x, y))
        time.sleep(0.25)
        keys.post(keys.button(name, True, x, y))
        time.sleep(0.06)
        keys.post(keys.button(name, False, x, y))
        time.sleep(0.5)

    def write(text):
        for ch in text:
            keys.post(*keys.text(ch))
            time.sleep(0.02)
        time.sleep(0.3)

    def inside():
        return app.x + 20, app.y + 6, app.x + app.wide - 20, app.y + app.high - 6

    def as_others_see_it():
        """The bar itself, which ZeroDive leaves out of its own pictures."""
        screen = app.eyes.screen
        covered, screen.covered = screen.covered, lambda: []
        try:
            return screen.crop(inside())[0]
        finally:
            screen.covered = covered

    @part
    def bar_window():
        check("all windows are known", all(p > 0 for p in app.parts) and len(set(app.parts)) == 3 and app.back.hwnd > 0, (app.parts, app.back.hwnd))
        check("the bar is at the top centre", app.y < 80 and abs(app.x + app.wide / 2 - desktop.screen_size()[0] / 2) < 3, (app.x, app.y))
        check("the bar is what the mouse would hit", desktop.root_at(app.x + 60, app.y + app.high // 2) == app.parts[0],
              (desktop.root_at(app.x + 60, app.y + app.high // 2), app.parts))
        x, y = app.x + 7, app.y + 4
        check("it has no title bar", desktop.frame_rect(app.parts[0]) == (x, y, x + app.wide - 14, y + app.high - 8), desktop.frame_rect(app.parts[0]))
        app.ready.wait(60)
        shot = as_others_see_it()
        grey = (abs(shot.astype(int) - 0x58).max(axis=2) < 12).mean()
        check("the bar is painted", grey > 0.5, f"{grey:.2f} of it is grey")
        front = desktop.exe_of(desktop.pid_of(desktop.foreground()))
        print("     in front:", front)

    @part
    def bar_typing():
        submit, app.submit = app.submit, lambda text, **_: asked.append(text)
        click(*middle(app.entry))
        check("a click gives the bar the keyboard", on_ui(desktop.foreground) == app.parts[0], (on_ui(desktop.foreground), app.parts))
        write("open calculator")
        photo("bar with words")
        check("the words are in the bar", on_ui(app.entry.get) == "open calculator", on_ui(app.entry.get))
        write("\n")
        check("Enter sends them", until(lambda: asked == ["open calculator"], 2), asked)
        app.submit = submit

    @part
    def bar_buttons():
        was = app.speaker
        click(*middle(app.button_sound))
        check("the speaker button works", app.speaker != was)
        click(*middle(app.button_sound))
        on_ui(lambda: app._add("zerodive", "This is what an answer looks like. It has a second sentence, so that it needs two lines."))
        time.sleep(0.4)
        photo("bar with card")
        l, t, r, b = desktop.frame_rect(app.parts[1])
        check("the card is shown", app.card_high > 0 and (r - l, b - t) == (app.card_wide - 14, app.card_high - 14), ((l, t, r, b), app.card_high))

    @part
    def bar_settings():
        x, y = middle(app.entry)
        click(x, y, "right")
        photo("settings")
        check("a right-click opens the settings", app.panel.shown)
        if app.panel.shown:
            on_ui(lambda: app.panel.key("deepseek"))
            time.sleep(0.4)
            write("abc")
            check("a key can be typed", on_ui(app.panel.field.get) == "abc", on_ui(app.panel.field.get))
            photo("settings key")
            on_ui(app.panel.providers)
            time.sleep(0.3)
            photo("settings providers")
            keys.post(keys.key(keys.ESC), keys.key(keys.ESC, up=True))
            time.sleep(0.4)
            check("Esc goes back", app.panel.page == "main", app.panel.page)
            on_ui(app.panel.close)
        keys.post(keys.key(keys.KEYS["ctrl"]))
        click(x, y)
        keys.post(keys.key(keys.KEYS["ctrl"], up=True))
        check("Control and a click open them too", app.panel.shown)
        on_ui(app.panel.close)

    @part
    def bar_task():
        app.ready.wait(60)
        on_ui(lambda: app.submit("open calculator"))
        check("a task runs", until(lambda: app.results, 20) and app.results[-1].status == "done", app.results[-1:] and (app.results[-1].status, app.results[-1].answer))
        check("Calculator is in front", until(lambda: desktop.exe_of(desktop.pid_of(desktop.foreground())) == "Calculator", 3), desktop.describe(desktop.foreground()))
        photo("bar after task")
        on_ui(lambda: app.submit("close calculator"))
        check("and it is closed again", until(lambda: len(app.results) > 1, 20) and app.results[-1].status == "done", app.results[-1].answer)

    @part
    def bar_question():
        got = []
        threading.Thread(target=lambda: got.append(app._confirm('Can I send this?\nin "Mail"\nHello\n\nAllow it, or for this task?')), daemon=True).start()
        until(lambda: app.waiting == "confirm", 3)
        time.sleep(0.5)
        photo("bar question")
        left, top = on_ui(lambda: (app.permit.winfo_rootx(), app.permit.winfo_rooty()))
        box = on_ui(lambda: app.permit.bbox("button1"))
        click(left + (box[0] + box[2]) // 2, top + (box[1] + box[3]) // 2)
        check("Allow is a yes", until(lambda: got == [True], 2), got)

    @part
    def bar_hidden():
        """Others see the bar in screen recordings. In ZeroDive's own pictures its place is plain grey, without its words and buttons."""
        own, plain = app.eyes.screen.crop(inside())[0], as_others_see_it()
        check("the bar shows in other pictures", plain.std() > 1, f"{plain.std():.1f}")
        check("our own pictures leave the bar out", (own == 88).all(), f"{(own == 88).mean():.2f} of it is blank")

    @part
    def bar_shortcut():
        presses = []
        mic, typing = app.toggle_mic, app._call_keyboard

        def record(name):
            presses.append((name, threading.current_thread() is threading.main_thread()))

        def chord(*names):
            held = []
            try:
                for name in names:
                    code = keys.KEYS[name]
                    assert keys.post(keys.key(code))
                    held.append(code)
                    time.sleep(0.1)
            finally:
                for code in reversed(held):
                    keys.post(keys.key(code, up=True))
                    time.sleep(0.1)

        app.toggle_mic = lambda: record("mic")
        app._call_keyboard = lambda: record("typing")
        try:
            chord("ctrl", "option", "g")
            # Allow the same five seconds as on_ui for main-thread delivery.
            # The key itself is still held for just 100 ms.
            check("Control+Option+G switches the microphone", until(lambda: len(presses) >= 1)
                  and presses == [("mic", True)], presses)
            chord("ctrl", "option", "shift", "g")
            check("adding Shift opens typing once without toggling the mic", until(lambda: len(presses) >= 2)
                  and presses == [("mic", True), ("typing", True)], presses)
        finally:
            app.toggle_mic, app._call_keyboard = mic, typing

    @part
    def voice():
        from zerodive.voice import Mouth, SpeechGate
        import numpy as np
        gate = SpeechGate()
        check("speech detection runs", gate(np.zeros(512, "float32")) < 0.5)
        said = []

        class Ear:
            def zerodive_says(self, text):
                said.append((text, time.perf_counter()))
        Mouth(Ear()).say("Hello from ZeroDive.")
        check("the voice speaks and ends", until(lambda: len(said) == 2, 15) and said[1][1] - said[0][1] > 0.5, said)

    def everything():
        try:
            for test in (bar_window, bar_typing, bar_buttons, bar_settings, bar_task, bar_question, bar_hidden, bar_shortcut, voice):
                test()
        finally:
            app.ui.put(app.quit)
            time.sleep(6)
            print("FAIL it did not close", flush=True)
            os._exit(1)
    threading.Thread(target=everything, daemon=True).start()
    app.root.mainloop()
    check("it closes", True)


# --- the installed app ----------------------------------------------------------------------------
def app() -> None:
    place = next(p for p in (Path("/Applications/ZeroDive.app"), Path.home() / "Applications/ZeroDive.app") if p.exists())
    mine = lambda: [int(x) for x in subprocess.run(["pgrep", "-f", "python.* -m zerodive$"], capture_output=True, text=True).stdout.split()]
    shell = lambda *words: subprocess.run(words, capture_output=True, text=True).stdout.strip()

    @part
    def app_start():
        subprocess.run(["open", str(place)], check=True)
        check("the app starts ZeroDive", until(mine, 15), mine())
        time.sleep(8)
        photo("app")
        check("and it stays open", mine(), mine())
        whose = shell("sudo", "-n", "launchctl", "procinfo", str(mine()[0])) if mine() else ""
        line = next((x.strip() for x in whose.splitlines() if "responsible path" in x), "unknown")
        check("macOS counts its permissions for the app", "ZeroDive.app" in line, line)
        print("    ", "\n     ".join((ROOT / "logs" / "app.log").read_text().splitlines()[-15:]))

    @part
    def app_end():
        subprocess.run(["osascript", "-e", 'tell application "ZeroDive" to quit'], capture_output=True, timeout=20)
        check("Quit ends it", until(lambda: not mine(), 8), mine())
        check("its signature is still good", subprocess.run(["codesign", "--verify", "--strict", str(place)]).returncode == 0)
    app_start()
    app_end()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["control", "bar", "app"])
    p.add_argument("--shots", type=Path, default=Path(tempfile.gettempdir()) / "zerodive-shots")
    a = p.parse_args()
    SHOTS = a.shots
    {"control": control, "bar": bar, "app": app}[a.what]()
    print(f"\n{sum(checks)}/{len(checks)} passed")
    sys.exit(0 if all(checks) else 1)
