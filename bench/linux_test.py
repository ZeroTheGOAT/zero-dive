"""Checks the Linux version with real windows, mouse and keyboard, in a GNOME desktop of its own that nobody sees.

    .venv/bin/python bench/linux_test.py             all parts at the same time
    .venv/bin/python bench/linux_test.py bar --shots shots

It starts a second GNOME Shell without a screen, with its own settings and its own message bus, so the desktop you work on is
not touched. The test window writes down what really arrived; ZeroDive's own word is never taken for it. No AI model is used.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UUID = "zerodive@zerothegoat.github.io"
TITLE = "ZeroDive test form"


def window(log: str) -> None:
    """The test window. Runs in a process of its own."""
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    def note(*what) -> None:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(what) + "\n")

    def build(app) -> None:
        win = Gtk.ApplicationWindow(application=app, title=TITLE, default_width=620, default_height=460)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_start=12, margin_end=12, margin_bottom=12)
        for name in ("Oat milk", "Rye bread"):
            button = Gtk.Button(label=name)
            button.connect("clicked", lambda _b, n=name: note("click", n))
            box.append(button)
        check = Gtk.CheckButton(label="Gift wrap")
        check.connect("toggled", lambda c: note("check", c.get_active()))
        entry = Gtk.Entry(placeholder_text="Your name")
        entry.connect("changed", lambda e: note("text", e.get_text()))
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for n in range(1, 61):
            rows.append(Gtk.Label(label=f"Delivery {n}"))
        scroll = Gtk.ScrolledWindow(vexpand=True, child=rows)
        scroll.get_vadjustment().connect("value-changed", lambda a: note("scroll", a.get_value()))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, key, _code, _state: note("key", key) or False)
        win.add_controller(keys)
        for part in (check, entry, scroll):
            box.append(part)
        win.set_child(box)
        win.present()

    app = Gtk.Application(application_id="io.github.zerothegoat.ZeroDiveTest")
    app.connect("activate", build)
    app.run([])


def control() -> int:
    """Windows, controls, mouse, keyboard and pictures, in the hidden desktop."""
    place = Path(os.environ["ZERODIVE_TEST"])
    log = place / "window.log"
    log.touch()
    helpers = [_shell(place)]
    sys.path.insert(0, str(ROOT))
    from zerodive import linux, linux_input
    from zerodive.eyes import Eyes
    from zerodive.hands import Hands
    bad = []

    def check(what: str, good, note="") -> None:
        print(("  ok    " if good else "  FAIL  ") + what + (f"   {note}" if note != "" else ""), flush=True)
        if not good:
            bad.append(what)

    def wait(done, seconds: float = 4.0):
        end = time.perf_counter() + seconds
        while not (got := done()) and time.perf_counter() < end:
            time.sleep(0.02)
        return got

    told = lambda kind: [x[1] for x in map(json.loads, log.read_text(encoding="utf-8").splitlines()) if x[0] == kind]
    eyes = None
    try:
        if not _started(place):
            check("the extension answers", False, f"see {place}/shell.log")
            return 1
        check("the extension answers", True)
        check("size of the screen", linux.screen_size() == (1280, 800), linux.screen_size())
        helpers.append(subprocess.Popen([sys.executable, __file__, "window", str(log)], stderr=subprocess.DEVNULL))
        mine = lambda: next((w for w in linux.windows(minimized=True) if w.title == TITLE), None)
        check("the window is on the list", wait(mine, 10))
        if not mine():
            return 1
        hwnd = mine().hwnd
        check("it comes to the front", linux.activate(hwnd, 3) and linux.foreground() == hwnd)
        time.sleep(0.6)                                  # it opens with an animation

        eyes, hands = Eyes(), Hands(watch_user=False)
        scene = wait(lambda: (s := eyes.scene(3)) and s.readable and len(s.controls) > 5 and s, 15)
        check("its controls are read", scene, len(scene.controls) if scene else "")
        if not scene:
            return 1
        find = lambda name, s=None: next((c for c in (s or eyes.scene(3)).controls if name in c.name), None)
        for name, role in (("Oat milk", "button"), ("Rye bread", "button"), ("Gift wrap", "checkbox"), ("Delivery 1", "text")):
            c = find(name, scene)
            check(f"{name} is a {role}", c and c.role == role, (c.role, c.rect) if c else "missing")
        check("what is out of sight is not on the list", not find("Delivery 60", scene))
        check("but it is when everything is asked for", any(c.name == "Delivery 60" for c in eyes.whole(hwnd)))

        took = []
        for n in range(20):
            c = find(("Oat milk", "Rye bread")[n % 2], scene)
            t = time.perf_counter()
            hands.click(*c.center)
            wait(lambda: len(told("click")) > n, 2)
            took.append(time.perf_counter() - t)
        check("20 clicks land on the right button", told("click") == ["Oat milk", "Rye bread"] * 10, f"{len(told('click'))} arrived, {statistics.median(took) * 1000:.0f} ms in the middle")
        check("the pointer is where it was sent", max(abs(a - b) for a, b in zip(linux.cursor(), c.center)) <= 1, (linux.cursor(), c.center))
        hands.click(*find("Gift wrap", scene).center)
        check("the box is ticked", wait(lambda: told("check") == [True]) and wait(lambda: "on" in find("Gift wrap").state))

        field = next((c for c in scene.controls if c.role == "edit"), None)
        check("the field is found", field)
        if field:
            for words in ("Ada Lovelace, 42 (ok)", "Zoë Müller €5", "नमस्ते 日本語 🙂"):
                hands.click(*field.center)
                hands.press("ctrl+a")
                hands.type(words)
                check("typed: " + ascii(words), wait(lambda: told("text")[-1:] == [words], 3), ascii(told("text")[-1:]))
            hands.click(*field.center)
            hands.press("ctrl+a")
            mixed = "abcdefgh" + "ß" * 8 + "ijklmnop" + "é" * 8
            hands.type(mixed * 4)
            check("keys and handed text stay in order", wait(lambda: told("text")[-1:] == [mixed * 4], 3), ascii(told("text")[-1:]))
            words = mixed * 4
            value = next((c.value for c in eyes.scene(3).controls if c.role == "edit"), None)
            check("the field is read back", value == words, ascii(value))

            good = 0
            for n in range(10):                          # GNOME makes a new keyboard each time
                linux_input.session(fresh=True)
                hands.press("ctrl+a")
                hands.type(f"Ada {n} Love")
                good += wait(lambda: told("text")[-1:] == [f"Ada {n} Love"], 1)
            check("the first keys of a new session arrive", good == 10, f"{good} of 10")

        l, t, r, b = scene.window.rect
        hands.scroll((l + r) // 2, b - 60, 0, -3)
        check("the wheel scrolls down", wait(lambda: told("scroll") and told("scroll")[-1] > 0), told("scroll")[-1:])

        img, rect = eyes.screen.crop(linux.frame_rect(hwnd), fresh=True)
        check("the picture has the size of the window", img.shape[:2] == (rect[3] - rect[1], rect[2] - rect[0]) and img.std() > 1, img.shape)
        took = []
        for _ in range(50):
            t = time.perf_counter()
            eyes.screen.crop(rect, fresh=True)
            took.append(time.perf_counter() - t)
        check("pictures are quick", statistics.median(took) < 0.02, f"{statistics.median(took) * 1000:.1f} ms")
        took = []
        for _ in range(50):
            t = time.perf_counter()
            linux.look()
            took.append(time.perf_counter() - t)
        check("asking for the windows is quick", statistics.median(took) < 0.01, f"{statistics.median(took) * 1000:.1f} ms")

        # While a task runs. What goes past post() stands for the user here: ZeroDive does not know that it was sent.
        escape, on = 0xFF1B, linux_input.session()

        def user(*names: str) -> None:
            for down in (True, False):
                for name in names:
                    linux_input._send(on, linux_input.key(linux_input.KEYS[name], up=not down))
                    time.sleep(0.03)
        hands.press("escape")
        check("without a task Esc reaches the window", wait(lambda: told("key").count(escape) == 1))
        linux_input.watch(True)
        user("escape")
        check("during a task the user's Esc is noticed", wait(linux_input.esc_down, 2))
        check("and only stops the task", not linux_input.esc_down() and told("key").count(escape) == 1)
        hands.press("escape")
        check("ZeroDive's own Esc reaches the window", wait(lambda: told("key").count(escape) == 2), told("key").count(escape))
        check("and is not taken for the user's", not linux_input.esc_down())
        time.sleep(0.4)
        user("escape")
        check("after that the user's Esc is noticed again", wait(linux_input.esc_down, 2) and told("key").count(escape) == 2)
        linux_input.typed_down()
        wrong = []
        for _ in range(10):
            hands.click(*field.center)
            hands.type("x")
            end = time.perf_counter() + 0.15
            while time.perf_counter() < end:
                wrong.append(linux_input.typed_down())
                time.sleep(0.01)
        check("ZeroDive's own keys are not taken for the user's", not any(wrong), f"{sum(wrong)} of {len(wrong)}")
        time.sleep(0.2)
        found = []
        for _ in range(10):
            linux_input.typed_down()
            user("x")
            found.append(bool(wait(linux_input.typed_down, 0.5)))
            time.sleep(0.05)
        check("the user's are", all(found), f"{sum(found)} of 10")
        linux_input.watch(False)

        linux.maximize(hwnd)
        check("maximize", wait(lambda: linux.maximized(hwnd)))
        linux.restore(hwnd, (100, 90, 760, 590))
        check("place and size", wait(lambda: linux.frame_rect(hwnd) == (100, 90, 760, 590)), linux.frame_rect(hwnd))
        c = find("Oat milk")
        before = len(told("click"))
        time.sleep(0.4)
        hands.click(*find("Oat milk").center)
        check("a click lands after the window has moved", wait(lambda: len(told("click")) == before + 1), c.rect if c else "")
        linux.minimize(hwnd)
        check("minimize", wait(lambda: linux.minimized(hwnd)) and hwnd not in [w.hwnd for w in linux.windows()])
        check("and back", linux.activate(hwnd, 3) and not linux.minimized(hwnd))
        linux.ask_close(hwnd)
        check("close", wait(lambda: not linux.shown(hwnd)))
        editor = "/usr/share/applications/org.gnome.TextEditor.desktop"
        if os.path.exists(editor):                               # one that is started through the bus
            linux.open_app(editor)
            made = lambda: next((w.hwnd for w in linux.windows() if w.title.endswith("Text Editor")), 0)
            check("a program of GNOME opens", wait(made, 8))
            linux.ask_close(made())
    finally:
        if eyes:
            eyes.close()
        if linux_input._session:
            linux_input._session.close()
        for p in reversed(helpers):
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
    print(f"\n{len(bad)} failed" if bad else "\nall good")
    return 1 if bad else 0


def _shell(place: Path) -> subprocess.Popen:
    os.environ["WAYLAND_DISPLAY"] = "zerodive-test"
    return subprocess.Popen(["gnome-shell", "--headless", "--wayland-display", "zerodive-test", "--virtual-monitor", "1280x800"],
                            stdout=open(place / "shell.log", "w"), stderr=subprocess.STDOUT)


def _started(place: Path) -> bool:
    """Wait for the Shell, and find its X11 display."""
    from zerodive import linux
    end = time.perf_counter() + 20
    while linux._shell("Look") is None:
        if time.perf_counter() > end:
            return False
        time.sleep(0.05)
    linux._gone_until = 0.0
    if found := re.search(r"public X11 display (:\d+)", (place / "shell.log").read_text()):
        os.environ["DISPLAY"] = found[1]
        os.environ["XAUTHORITY"] = next(iter(glob.glob(os.environ["XDG_RUNTIME_DIR"] + "/.mutter-Xwaylandauth*")), "")
    subprocess.run(["dbus-update-activation-environment", "WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY"], check=False)
    return True


EYE = "eye@zerodive.test"
# Streams are painted once more by themselves, without ZeroDive's windows. What a person gets to see is only in the Shell's own buffer.
EYE_JS = """import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Cogl from 'gi://Cogl';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
const FACE = '<node><interface name="zerodive.test.Eye"><method name="See"><arg type="s" direction="in"/><arg type="ai" direction="out"/></method><method name="Load"><arg type="s" direction="in"/></method></interface></node>';
export default class Eye extends Extension {
    enable() {
        this._out = Gio.DBusExportedObject.wrapJSObject(FACE, this);
        this._out.export(Gio.DBus.session, '/zerodive/test/Eye');
    }
    disable() {
        this._out.unexport();
    }
    Load(uuid) {
        const dir = Gio.File.new_for_path(GLib.build_filenamev([GLib.get_user_data_dir(), 'gnome-shell', 'extensions', uuid]));
        const made = Main.extensionManager.createExtensionObject(uuid, dir, 2);
        Main.extensionManager.loadExtension(made);
    }
    SeeAsync([path], call) {
        const id = global.stage.connect('after-paint', (_stage, view) => {
            global.stage.disconnect(id);
            const from = view.get_framebuffer();
            const [w, h] = [from.get_width(), from.get_height()];
            const copy = Cogl.Texture2D.new_with_size(from.get_context(), w, h);
            const to = Cogl.Offscreen.new_with_texture(copy);
            to.allocate();
            from.blit(to, 0, 0, 0, 0, w, h);
            to.flush();
            const out = Gio.File.new_for_path(path).replace(null, false, 0, null);
            Shell.Screenshot.composite_to_stream(copy, 0, 0, w, h, 1, null, 0, 0, 1, out).then(() => {
                out.close(null);
                call.return_value(new GLib.Variant('(ai)', [[w, h]]));
            }).catch(e => call.return_dbus_error('zerodive.test.Error', `${e}`));
        });
        global.stage.queue_redraw();
    }
}
"""


def as_seen():
    """The screen as a person sees it, with ZeroDive's own windows."""
    import numpy as np
    from PIL import Image
    from zerodive import linux
    path = Path(os.environ["ZERODIVE_TEST"]) / "seen.png"
    linux.call("org.gnome.Shell", "/zerodive/test/Eye", "zerodive.test.Eye", "See", "s", str(path), patience=5000)
    return np.array(Image.open(path).convert("RGB"))


def bar() -> int:
    """The bar, its settings, the shortcuts and the drawings, in the hidden desktop. No AI model and no microphone."""
    place = Path(os.environ["ZERODIVE_TEST"])
    log = place / "window.log"
    log.touch()
    shell = _shell(place)
    sys.path.insert(0, str(ROOT))
    import numpy as np
    from PIL import Image
    from zerodive import app as app_module, linux, linux_input as keys
    from zerodive.overlay import Drawing
    bad, form = [], None

    def check(what: str, good, note="") -> None:
        print(("  ok    " if good else "  FAIL  ") + what + (f"   {note}" if note != "" else ""), flush=True)
        if not good:
            bad.append(what)

    def wait(done, seconds: float = 4.0):
        end = time.perf_counter() + seconds
        while not (got := done()) and time.perf_counter() < end:
            time.sleep(0.02)
        return got

    def shot(name: str):
        img = as_seen()
        if folder := os.environ.get("ZERODIVE_SHOTS"):
            Image.fromarray(img).save(Path(folder) / f"{name}.png")
        return img

    told = lambda kind: [x[1] for x in map(json.loads, log.read_text(encoding="utf-8").splitlines()) if x[0] == kind]
    try:
        if not _started(place):
            check("the extension answers", False, f"see {place}/shell.log")
            return 1
        form = subprocess.Popen([sys.executable, __file__, "window", str(log)], stderr=subprocess.DEVNULL)
        mine = lambda: next((w for w in linux.windows() if w.title == TITLE), None)
        check("the other window is there", wait(mine, 10))
        other = mine().hwnd
        linux.activate(other, 3)
        linux.restore(other, (300, 60, 980, 600))
        app_module.SETTINGS = place / "window.json"
        app_module.SETTINGS.write_text('{"place": [490, 90]}')
        t = time.perf_counter()
        asked, called, closed = [], [], []
        app_module.App.toggle_mic = lambda self: called.append("mic")
        app_module.App.quit = lambda self: closed.append(1)
        app = app_module.App(None, voice=False)
        check("the bar opens", True, f"{time.perf_counter() - t:.1f} s")
        app.submit = lambda text, **_: asked.append(text)

        def click(x, y, name="left", hold=0.05):
            keys.post(keys.move(round(x), round(y)))
            time.sleep(0.15)
            keys.post(keys.button(name, True, 0, 0))
            time.sleep(hold)
            keys.post(keys.button(name, False, 0, 0))
            time.sleep(0.3)

        def press(*names):
            keys.post(*[keys.key(keys.KEYS[n]) for n in names], *[keys.key(keys.KEYS[n], up=True) for n in reversed(names)])
            time.sleep(0.3)

        middle = lambda w: (w.winfo_rootx() + w.winfo_width() / 2, w.winfo_rooty() + w.winfo_height() / 2)
        front = lambda: linux.foreground()

        def work() -> None:
            try:
                steps()
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc(file=sys.stdout)
                check("the test ran to its end", False, repr(e))
            finally:
                app.ui.put(app.root.quit)

        def steps() -> None:
            check("the agent is ready", app.ready.wait(20))
            keys.post(keys.move(640, 700))                   # there is no mouse at all before this, and XWayland needs a moment to find it
            time.sleep(1)
            check("it does not take the keyboard by itself", front() == other, (front(), other))
            l, t, r, b = linux.frame_rect(app.hwnd)
            check("it stands where it was left", app.x <= l <= r <= app.x + app.wide and app.y <= t <= b <= app.y + app.high, ((l, t, r, b), (app.x, app.y, app.wide, app.high)))
            check("it is no window to work on", app.hwnd not in [w.hwnd for w in linux.windows()])
            check("the bar is what lies under the pointer there", linux.root_at((l + r) // 2, (t + b) // 2) == app.hwnd)
            seen = shot("bar")
            area = seen[app.y + 6:app.y + app.high - 6, app.x + 20:app.x + app.wide - 20]
            check("a person sees it", abs(int(np.median(area)) - 0x58) < 12, int(np.median(area)))
            raw = app.eyes.screen._mss.grab({"left": app.x + 20, "top": app.y + 6, "width": app.wide - 40, "height": app.high - 12})[:, :, 2::-1]
            check("ZeroDive's own pictures show what lies under it", abs(int(np.median(raw)) - 0x58) > 30, int(np.median(raw)))

            click(*middle(app.entry_box))
            check("a click in it gives it the keyboard", front() == app.hwnd)
            keys.post(*keys.text("open the files"))
            check("typing arrives", wait(lambda: app.entry.get().strip() == "open the files", 2), repr(app.entry.get()))
            shot("typed")
            press("enter")
            check("Enter sends it", wait(lambda: asked == ["open the files"], 2), asked)
            linux.activate(other, 2)

            speaker = app.speaker
            click(*middle(app.button_sound))
            check("the speaker button works", app.speaker != speaker)
            check("without taking the keyboard", front() == other)
            click(*middle(app.button_mic))
            check("the microphone button works", called == ["mic"], called)
            called.clear()
            press("ctrl", "alt", "g")
            check("Ctrl+Alt+G is the microphone", wait(lambda: called == ["mic"], 2), called)
            app.screen_reader = True                         # without it, the shortcut offers to turn it on
            press("ctrl", "alt", "shift", "g")
            check("with Shift it is the typing bar", wait(lambda: front() == app.hwnd, 2))
            press("escape")
            check("and Esc gives the keyboard back", wait(lambda: front() == other, 2))
            app.screen_reader = False

            click(app.x + 120, app.y + app.high / 2, "right")
            check("a right click opens the settings", wait(lambda: app.panel.shown and linux.exists(app.parts[1]), 2))
            time.sleep(0.6)
            shot("settings")
            check("they have the keyboard", front() == app.parts[1], front())
            press("escape")
            check("Esc closes them", wait(lambda: not app.panel.shown, 2))
            check("and the keyboard goes back", wait(lambda: front() == other, 3), front())

            def glide(x, y, steps=15):
                """Like a hand: the pointer passes everything that lies on the way."""
                x0, y0 = linux.cursor()
                for n in range(1, steps + 1):
                    keys.post(keys.move(round(x0 + (x - x0) * n / steps), round(y0 + (y - y0) * n / steps)))
                    time.sleep(0.012)

            bar_at = app.x + 120, app.y + app.high // 2
            on_card = lambda: (app.x + 120, app.card_top + app.card_high // 2)
            stays = lambda: app.panel.shown and front() == app.parts[1]
            for rest in (0, 0.1, 0.3, 1):                    # how soon the hand moves on after the click
                glide(*bar_at)
                click(*bar_at, "right")
                time.sleep(0.2)
                press("escape")
                keys.post(keys.button("right", True, 0, 0))
                time.sleep(0.06)
                keys.post(keys.button("right", False, 0, 0))
                wait(lambda: app.panel.shown, 2)
                time.sleep(rest)
                glide(*on_card())
                time.sleep(0.6)
                check(f"the settings stay when the mouse goes down to them after {rest} s", stays(), (app.panel.shown, front(), app.parts[1]))
                if rest == 1 and app.panel.shown:
                    body = app.panel.body
                    l, t, r, b = body.bbox("provider")
                    click(body.winfo_rootx() + (l + r) / 2, body.winfo_rooty() + (t + b) / 2 - body.canvasy(0))
                    check("a click in them is a choice", wait(lambda: app.panel.page == "providers", 2), app.panel.page)
                    glide(*bar_at)
                    glide(*on_card())
                    time.sleep(0.4)
                    check("they stay when the mouse goes to the bar and back", stays())
                    glide(640, 760)
                    time.sleep(0.4)
                    check("and when it leaves them", stays())
                glide(340, 560)
                click(340, 560)
                check("a click elsewhere closes them", wait(lambda: not app.panel.shown and front() == other, 2), front())
            # Some desktops give the keyboard to another window when the pointer comes to ours. Nobody clicked, so nothing may close.
            glide(*bar_at)
            click(*bar_at, "right")
            wait(lambda: front() == app.parts[1], 2)
            time.sleep(0.5)
            glide(*on_card())
            linux.activate(other)
            check("the settings take back a keyboard that nobody took with a click", wait(stays, 1), (app.panel.shown, front()))
            time.sleep(0.8)
            linux.activate(other)
            check("another window that comes up later closes them", wait(lambda: not app.panel.shown, 1))
            check("and keeps the keyboard", front() == other)
            glide(*bar_at)
            click(*bar_at, "right")
            wait(lambda: front() == app.parts[1], 2)
            click(*bar_at)
            glide(*on_card())
            linux.activate(other)
            check("so does the bar while the settings are open", wait(lambda: app.panel.shown and front() == app.hwnd, 1), (app.panel.shown, front()))
            click(340, 560)
            check("a click elsewhere closes them then too", wait(lambda: not app.panel.shown, 2))
            glide(*bar_at)
            click(*bar_at)
            glide(640, 700)
            time.sleep(0.4)
            keys.post(*keys.text("still here"))
            check("typing goes on when the mouse leaves the bar", wait(lambda: app.entry.get().strip() == "still here", 2), (app.entry.get(), front()))
            app.ui.put(app.entry.clear)
            linux.activate(other, 2)

            app.ui.put(lambda: app._add("zerodive", "Here is an answer with a few words in it."))
            time.sleep(0.5)
            shot("answer")
            check("an answer does not take the keyboard", front() == other, front())
            scene = app.eyes.scene(3)
            c = next((c for c in scene.controls if c.name == "Oat milk"), None)
            check("what lies under the bar is read too", c, (scene.window and scene.window.title, [x.name for x in scene.controls][:8], front(), other))
            before = len(told("click"))
            on_bar = (app.x + 60, min(max(app.y + app.high // 2, c.rect[1] + 3), c.rect[3] - 3))
            check("a button lies under the bar", app.y < on_bar[1] < app.y + app.high, (c.rect, app.y))
            app.agent.hands.click(*on_bar)
            check("ZeroDive's click goes through the bar", wait(lambda: len(told("click")) == before + 1, 2))
            click(*on_bar)
            check("a person's click does not", len(told("click")) == before + 1)
            linux.activate(other, 2)

            x, y = app.x, app.y
            start = middle(app.entry_box)
            keys.post(keys.move(*map(round, start)))
            time.sleep(0.1)
            keys.post(keys.button("left", True, 0, 0))
            time.sleep(0.05)
            for n in range(1, 21):
                keys.post(keys.move(round(start[0] + 10 * n), round(start[1] + 20 * n)))
                time.sleep(0.015)
            time.sleep(0.05)
            keys.post(keys.button("left", False, 0, 0))
            time.sleep(0.4)
            check("it can be dragged", abs(app.x - x - 200) <= 3 and abs(app.y - y - 400) <= 3, (app.x - x, app.y - y))
            fits = lambda: linux.frame_rect(app.hwnd)[:2] == (app.x + 7, app.y + 4)
            check("and the window follows", wait(fits, 1), (linux.frame_rect(app.hwnd), app.x + 7, app.y + 4))
            off = []
            for spot in ((690, 482), (690, 474), (600, 474), (690, 490)):
                app.ui.put(lambda spot=spot: app._go_home(spot))
                time.sleep(0.4)
                if not fits() or (app.x, app.y) != spot:
                    off.append((spot, linux.frame_rect(app.hwnd)[:2]))
            check("also when it jumps once", not off, off)
            app.wanted = (690, 474)
            app.ui.put(app._dress)
            check("and when it is raised in the same moment", wait(lambda: app.y == 474 and fits(), 1.5), linux.frame_rect(app.hwnd))

            base = app.eyes.screen._mss.grab({"left": 300, "top": 60, "width": 680, "height": 540}).copy()
            app.overlay.marks([Drawing("circle", rect=(500, 300, 640, 340), text="This one", colour="orange", id=1)])
            time.sleep(1.8)
            seen = shot("marks")[60:600, 300:980].astype(int)
            orange = lambda i, r=0, b=2: int(((i[:, :, r] > 220) & (abs(i[:, :, 1] - 0x6A) < 40) & (i[:, :, b] < 60)).sum())
            check("a person sees the drawing", orange(seen) > 150, orange(seen))
            now = app.eyes.screen._mss.grab({"left": 300, "top": 60, "width": 680, "height": 540})
            check("ZeroDive's own pictures do not", orange(now.astype(int), 2, 0) == 0 and int((abs(now.astype(int) - base.astype(int)) > 24).sum()) < 200,
                  int((abs(now.astype(int) - base.astype(int)) > 24).sum()))
            before = len(told("click"))
            c = next(c for c in app.eyes.scene(3).controls if c.name == "Rye bread")
            click(*c.center)
            check("a click goes through the drawing", wait(lambda: len(told("click")) == before + 1, 2))
            app.overlay.marks([])
            time.sleep(0.4)
            check("nothing of it is left", orange(shot("clean")[60:600, 300:980].astype(int)) == 0)

            keys.post(keys.move(app.x + app.wide // 2, app.y + app.high // 2))
            time.sleep(0.5)
            shot("over")
            check("the X comes up under the pointer", linux.exists(app.parts[2]))
            for dx, dy in ((0, 0), (8, 0), (-8, 0), (0, 8), (0, -8), (5, 5), (-6, 6)):
                closed.clear()
                click(app.x + app.wide - 6 + dx, app.y + 3 + dy)
                check(f"and can be clicked {dx, dy} from its middle", closed)
        threading.Thread(target=work, daemon=True).start()
        app.root.mainloop()
        app.eyes.close()
        app.overlay.close()
    finally:
        if keys._session:
            keys._session.close()
        for p in (form, shell):
            if p:
                p.terminate()
    print(f"\n{len(bad)} failed" if bad else "\nall good", flush=True)
    sys.stdout.flush()
    os._exit(1 if bad else 0)                        # the app keeps threads that wait for ever


def app() -> int:
    """The installer, and ZeroDive started as its entry in the app overview does: before GNOME has the extension, and after."""
    place = Path(os.environ["ZERODIVE_TEST"])
    copy, home = place / "it's a $HOME 100% copy", place / "home"
    names = subprocess.run(["git", "-c", "safe.directory=*", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, capture_output=True, text=True).stdout
    for name in filter(None, names.split("\0")):              # without the keys and settings of the person who tests
        if (ROOT / name).is_file() and not name.startswith("docs/"):
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, copy / name)
    (copy / ".venv").symlink_to(ROOT / ".venv")
    home.mkdir()
    os.environ.update(HOME=str(home), ZERODIVE_NO_START="1")
    shell = _shell(place)
    sys.path.insert(0, str(ROOT))
    from PIL import Image
    from zerodive import linux, linux_input as keys
    bad, started = [], None

    def check(what: str, good, note="") -> None:
        print(("  ok    " if good else "  FAIL  ") + what + (f"   {note}" if note != "" else ""), flush=True)
        if not good:
            bad.append(what)

    def wait(done, seconds: float = 4.0):
        end = time.perf_counter() + seconds
        while not (got := done()) and time.perf_counter() < end:
            time.sleep(0.1)
        return got

    def shot(name: str):
        img = as_seen()
        if folder := os.environ.get("ZERODIVE_SHOTS"):
            Image.fromarray(img).save(Path(folder) / f"{name}.png")
        return img

    def there() -> bool:
        linux._gone_until = 0.0
        return linux._shell("Look") is not None
    gsettings = lambda *a: subprocess.run(["gsettings", *a], capture_output=True, text=True).stdout.strip()
    python = str(copy / ".venv/bin/python")
    doctor = lambda: subprocess.run([python, "-m", "zerodive", "doctor"], cwd=copy, capture_output=True, text=True, timeout=40)
    try:
        for _ in range(100):
            try:
                linux.call("org.gnome.Shell", "/zerodive/test/Eye", "org.freedesktop.DBus.Peer", "Ping")
                break
            except Exception:  # noqa: BLE001 - it is still starting
                time.sleep(0.1)
        check("at first GNOME does not have it", not there())
        for times in ("the installer runs", "and a second time"):
            done = subprocess.run(["bash", str(copy / "linux/install.sh")], capture_output=True, text=True, timeout=60)
            check(times, done.returncode == 0, "" if done.returncode == 0 else done.stdout[-600:] + done.stderr[-900:])
        check("it says to log out once", "log out and in again once" in done.stdout)
        check("the extension is switched on once", gsettings("get", "org.gnome.shell", "enabled-extensions").count(UUID) == 1)
        from gi.repository import Gio, GLib
        entry = Gio.DesktopAppInfo.new_from_filename(str(place / "data/applications/io.github.zerothegoat.ZeroDive.desktop"))
        check("the entry in the overview is right", entry and entry.get_name() == "ZeroDive")
        command = GLib.shell_parse_argv(entry.get_commandline().replace("%%", "%"))[1]
        check("and starts the right file", command == ["bash", str(copy / "linux/start.sh")], command)
        check("with its picture", (place / "data/icons/hicolor/256x256/apps/io.github.zerothegoat.ZeroDive.png").stat().st_size > 1000)
        check("doctor says what is missing", (said := doctor()).returncode == 1 and "log out and in" in said.stdout, said.stdout[-300:])

        found = re.search(r"public X11 display (:\d+)", (place / "shell.log").read_text())
        os.environ["DISPLAY"], os.environ["XAUTHORITY"] = found[1], next(iter(glob.glob(os.environ["XDG_RUNTIME_DIR"] + "/.mutter-Xwaylandauth*")), "")
        started = subprocess.Popen([*command, "--no-voice"], start_new_session=True)
        time.sleep(5)
        check("without the extension it runs on", started.poll() is None)
        shot("no-extension")
        # As after logging in again: GNOME looks for extensions only when it starts.
        linux.call("org.gnome.Shell", "/zerodive/test/Eye", "zerodive.test.Eye", "Load", "s", UUID, patience=5000)
        check("then GNOME has it", wait(there, 10))
        bar = wait(lambda: next((w for w in linux.look()["windows"] if w["title"] == "ZeroDive"), None))
        check("the bar is there", bar)
        if not bar:
            return 1
        time.sleep(2.5)
        shot("ready")
        others = [w for w in linux.look()["windows"] if w["title"].startswith("ZeroDive")]
        l, t, r, b = next(w["rect"] for w in others if w["title"] == "ZeroDive")
        check("it stands in the middle, below the panel", abs(l + r - 1280) < 8 and 32 < t < 70, (l, t, r, b))
        bar = {"rect": (l, t, r, b)}
        check("the overview does not list it", not any(w["plain"] for w in others), [(w["title"], w["app"]) for w in others])
        keys.post(keys.move(640, 700))
        time.sleep(1)
        l, t, r, b = bar["rect"]
        keys.post(keys.move((l + r) // 2 - 40, (t + b) // 2))
        time.sleep(0.4)
        keys.post(keys.button("right", True, 0, 0))
        time.sleep(0.05)
        keys.post(keys.button("right", False, 0, 0))
        check("its settings open", wait(lambda: any(w["title"] == "ZeroDive card" and w["rect"][3] - w["rect"][1] > 300 for w in linux.look()["windows"])))
        keys.post(keys.key(keys.KEYS["escape"]), keys.key(keys.KEYS["escape"], up=True))
        time.sleep(0.5)
        keys._session.close()
        again = subprocess.run([*command, "--no-voice"], timeout=20)
        check("it does not open twice", again.returncode == 0)
        said = doctor()
        check("doctor is content", "GNOME has the ZeroDive extension" in said.stdout and "FAIL" not in said.stdout.replace("FAIL  reading controls", ""), said.stdout[-500:])
        log = (copy / "logs/app.log").read_text()
        check("nothing went wrong in its log", "Traceback" not in log, log[-800:] if "Traceback" in log else "")
    finally:
        if started and started.poll() is None:
            os.killpg(started.pid, 15)
        shell.terminate()
    print(f"\n{len(bad)} failed" if bad else "\nall good", flush=True)
    os._exit(1 if bad else 0)


def mcp() -> int:
    """ZeroDive as the tool of another program: a plain client talks to it as an AI program would."""
    place = Path(os.environ["ZERODIVE_TEST"])
    log = place / "window.log"
    log.touch()
    helpers = [_shell(place)]
    sys.path.insert(0, str(ROOT))
    bad = []

    def check(what: str, good, note="") -> None:
        print(("  ok    " if good else "  FAIL  ") + what + (f"   {note}" if note != "" else ""), flush=True)
        if not good:
            bad.append(what)

    told = lambda kind: [x[1] for x in map(json.loads, log.read_text(encoding="utf-8").splitlines()) if x[0] == kind]
    try:
        if not _started(place):
            check("the extension answers", False, f"see {place}/shell.log")
            return 1
        helpers.append(subprocess.Popen([sys.executable, __file__, "window", str(log)], stderr=subprocess.DEVNULL))
        tool = subprocess.Popen([sys.executable, "-m", "zerodive.mcp", "--only", TITLE, "--log", str(place / "calls.jsonl")], cwd=ROOT,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        helpers.append(tool)
        number = 0

        def ask(method: str, **params):
            nonlocal number
            number += 1
            tool.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params}) + "\n")
            tool.stdin.flush()
            reply = json.loads(tool.stdout.readline())
            assert reply["id"] == number, reply
            return reply["result"]

        def use(name: str, **given) -> tuple[str, list]:
            content = ask("tools/call", name=name, arguments=given)["content"]
            return "\n".join(c["text"] for c in content if c["type"] == "text"), [c for c in content if c["type"] == "image"]

        check("it introduces itself", ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={})["serverInfo"]["name"] == "zerodive")
        check("it names its tools", [t["name"] for t in ask("tools/list")["tools"]] == ["screen", "steps", "guide"])
        words, _ = use("screen")
        check("the controls are told", all(x in words for x in (TITLE, 'button "Oat milk"', 'checkbox "Gift wrap"')), words[:200])
        words, _ = use("steps", lines='click "Rye bread"\nset "Gift wrap" on')
        check("two steps in one call", told("click") == ["Rye bread"] and told("check") == [True], words[:300])
        check("the new screen comes along", "The screen now:" in words and 'button "Oat milk"' in words)
        found = re.search(r"#(\d+) edit", words)
        words, _ = use("steps", lines=f'type #{found[1]} "Ines"' if found else "")
        check("typing into a field by its number", told("text")[-1:] == ["Ines"], words[:300])
        words, pictures = use("screen", picture=True)
        check("a picture on request", len(pictures) == 1 and len(pictures[0]["data"]) > 2000)
        words, _ = use("steps", lines='click "Nobody"\nclick "Oat milk"')
        check("nothing is done behind a step that failed", "-> fail" in words and told("click") == ["Rye bread"], words[:300])
        words, _ = use("steps", lines='open "Files"')
        check("other programs stay closed with --only", words.startswith("Nothing was done"), words[:200])
        tool.stdin.close()
        check("it ends with the other program", tool.wait(10) is not None)
        calls = [json.loads(x) for x in (place / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
        check("the calls are written down", len(calls) == 6, [(c["tool"], c["ms"], c["characters"]) for c in calls])
    finally:
        for p in reversed(helpers):
            p.terminate()
    print(f"\n{len(bad)} failed" if bad else "\nall good", flush=True)
    return 1 if bad else 0


def hidden(part: str, shots: str = "", script: str = __file__, patience: float = 100) -> tuple[int, str]:
    """Run one part in a desktop of its own."""
    place = Path(tempfile.mkdtemp(prefix=f"zerodive-{part}-"))
    if part != "app":                                        # there the installer does it
        shutil.copytree(ROOT / "linux" / UUID, place / "data" / "gnome-shell" / "extensions" / UUID)
    run = place / "run"
    run.mkdir(mode=0o700)
    for name in ("pipewire-0", "pipewire-0-manager"):        # the pictures of the screen come through PipeWire
        os.symlink(f"/run/user/{os.getuid()}/{name}", run / name)
    env = {**os.environ, "ZERODIVE_TEST": str(place), "XDG_DATA_HOME": str(place / "data"), "XDG_CONFIG_HOME": str(place / "config"),
           "XDG_CACHE_HOME": str(place / "cache"), "XDG_RUNTIME_DIR": str(run), "ZERODIVE_SHOTS": shots,
           "LIBGL_ALWAYS_SOFTWARE": "1", "GALLIUM_DRIVER": "llvmpipe",         # leave the graphics card to the desktop in use
           "GST_REGISTRY": str(Path.home() / ".cache" / "gstreamer-1.0" / "zerodive-test.bin")}
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "AT_SPI_BUS_ADDRESS", "GNOME_SETUP_DISPLAY"):
        env.pop(name, None)
    eye = place / "data" / "gnome-shell" / "extensions" / EYE
    eye.mkdir(parents=True)
    (eye / "extension.js").write_text(EYE_JS)
    (eye / "metadata.json").write_text(json.dumps({"uuid": EYE, "name": "Eye", "description": "For a test.", "shell-version": [str(n) for n in range(45, 60)]}))
    steps = (f"gsettings set org.gnome.shell enabled-extensions \"['{"', '".join([EYE] + [UUID] * (part != "app"))}']\" && gsettings set org.gnome.shell welcome-dialog-last-shown-version 99 && "
             f"gsettings set org.gnome.desktop.interface toolkit-accessibility true && exec '{sys.executable}' '{script}' inside-{part}")
    with open(place / "errors.log", "w") as errors:
        try:
            done = subprocess.run(["dbus-run-session", "--", "bash", "-c", steps], env=env, timeout=patience, stdout=subprocess.PIPE, stderr=errors, text=True)
            failed, out = done.returncode, done.stdout
        except subprocess.TimeoutExpired as e:
            failed, out = 1, (e.stdout or b"").decode() + "\nit did not come to an end"
    if failed:
        out += f"\nlogs: {place}"
    else:
        shutil.rmtree(place, ignore_errors=True)
    return failed, out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("part", nargs="*", default=[], help="control, bar, app, mcp; all without one")
    p.add_argument("--shots", default="", help="a folder for pictures of the bar")
    args = p.parse_args()
    shots = str(Path(args.shots).resolve()) if args.shots else ""
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
    parts, done = args.part or ["control", "bar", "app", "mcp"], {}
    threads = [threading.Thread(target=lambda x=x: done.update({x: hidden(x, shots)})) for x in parts]
    for t in threads:
        t.start()
    for t, name in zip(threads, parts):
        t.join()
        print(f"--- {name}\n" + "\n".join(x for x in done[name][1].splitlines() if not x.startswith(("SpiRegistry", "GNOME_KEYRING"))), flush=True)
    return max(failed for failed, _ in done.values())


if __name__ == "__main__":
    if sys.argv[1:2] == ["window"]:
        window(sys.argv[2])
    else:
        raise SystemExit({"inside-control": control, "inside-bar": bar, "inside-app": app, "inside-mcp": mcp}.get("".join(sys.argv[1:2]), main)())
