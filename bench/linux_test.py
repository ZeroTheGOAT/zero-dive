"""Checks the Linux version with real windows, mouse and keyboard, in a GNOME desktop of its own that nobody sees.

    .venv/bin/python bench/linux_test.py

It starts a second GNOME Shell without a screen, with its own settings and its own message bus, so the desktop you work on is
not touched. The test window writes down what really arrived; ZeroDive's own word is never taken for it. No AI model is used.
"""
from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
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


def inside() -> int:
    """In the hidden desktop."""
    place = Path(os.environ["ZERODIVE_TEST"])
    log = place / "window.log"
    log.touch()
    helpers = [subprocess.Popen(["gnome-shell", "--headless", "--no-x11", "--wayland-display", "zerodive-test", "--virtual-monitor", "1280x800"],
                                stdout=open(place / "shell.log", "w"), stderr=subprocess.STDOUT)]
    os.environ["WAYLAND_DISPLAY"] = "zerodive-test"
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
        if not wait(lambda: linux._shell("Look"), 20):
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

        # Esc belongs to ZeroDive only while a task runs.
        escape = 0xFF1B
        hands.press("escape")
        check("without a task Esc reaches the window", wait(lambda: told("key").count(escape) == 1))
        linux_input.watch_esc(True)
        linux_input._send(linux_input.session(), linux_input.key(linux_input.ESC))               # as if the user did it
        linux_input._send(linux_input.session(), linux_input.key(linux_input.ESC, up=True))
        check("during a task Esc is noticed", wait(lambda: linux_input.esc_down(), 2))
        check("and does not reach the window", told("key").count(escape) == 1)
        hands.press("escape")
        check("ZeroDive's own Esc does reach it", wait(lambda: told("key").count(escape) == 2), told("key").count(escape))
        check("and is not taken for the user's", not linux_input.esc_down())
        time.sleep(0.4)
        linux_input._send(linux_input.session(), linux_input.key(linux_input.ESC))
        linux_input._send(linux_input.session(), linux_input.key(linux_input.ESC, up=True))
        check("after that the user's Esc is noticed again", wait(lambda: linux_input.esc_down(), 2) and told("key").count(escape) == 2)
        linux_input.watch_esc(False)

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


def main() -> int:
    place = Path(tempfile.mkdtemp(prefix="zerodive-linux-"))
    home = place / "data" / "gnome-shell" / "extensions" / UUID
    shutil.copytree(ROOT / "linux" / UUID, home)
    run = place / "run"
    run.mkdir(mode=0o700)
    env = {**os.environ, "ZERODIVE_TEST": str(place), "XDG_DATA_HOME": str(place / "data"), "XDG_CONFIG_HOME": str(place / "config"),
           "XDG_CACHE_HOME": str(place / "cache")}
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "AT_SPI_BUS_ADDRESS", "GNOME_SETUP_DISPLAY"):
        env.pop(name, None)
    steps = (f"gsettings set org.gnome.shell enabled-extensions \"['{UUID}']\" && gsettings set org.gnome.shell welcome-dialog-last-shown-version 99 && "
             f"gsettings set org.gnome.desktop.interface toolkit-accessibility true && exec '{sys.executable}' '{__file__}' inside")
    with open(place / "errors.log", "w") as errors:
        failed = subprocess.run(["dbus-run-session", "--", "bash", "-c", steps], env=env, timeout=150, stderr=errors).returncode
    if failed:
        print("logs:", place)
    else:
        shutil.rmtree(place, ignore_errors=True)
    return failed


if __name__ == "__main__":
    if sys.argv[1:2] == ["window"]:
        window(sys.argv[2])
    else:
        raise SystemExit(inside() if sys.argv[1:] == ["inside"] else main())
