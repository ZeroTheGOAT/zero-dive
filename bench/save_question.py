"""Closing an app that asks whether to save, with the real model and the real mouse. Uses its own test windows, never a real program.

The first kind paints the question inside its window, like Blender, so no list of controls has it. The second opens a normal message box.
Titles of other windows are left out of what the model sees.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy import only, wait_for_idle  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, win32  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402

WINDOW = r'''
import ctypes, sys, tkinter as tk
from tkinter import messagebox
ctypes.windll.shcore.SetProcessDpiAwareness(2)
title, out, kind = sys.argv[1:4]
r = tk.Tk(); r.title(title); r.geometry("1300x800+200+120")
c = tk.Canvas(r, bg="#3d3d3d", highlightthickness=0); c.pack(fill="both", expand=True)
for i in range(0, 2600, 80):
    c.create_line(i, 0, i, 1600, fill="#474747"); c.create_line(0, i, 2600, i, fill="#474747")
c.create_polygon(500, 350, 650, 260, 800, 350, 800, 520, 500, 520, fill="#8a8a8a")
def say(word):
    open(out, "a").write(word + "\n")
def painted():
    if c.find_withtag("q"):
        return
    w, h = c.winfo_width() // 2, c.winfo_height() // 2
    c.create_rectangle(w - 230, h - 80, w + 230, h + 60, fill="#181818", outline="#555", tags="q")
    c.create_text(w - 210, h - 58, text="Save changes before closing?", fill="white", anchor="w", font=("Segoe UI", 13), tags="q")
    c.create_text(w - 210, h - 28, text="untitled.scene", fill="#bbb", anchor="w", font=("Segoe UI", 10), tags="q")
    for i, t in enumerate(("Save", "Don't Save", "Cancel")):
        x = w - 215 + i * 145
        c.create_rectangle(x, h + 5, x + 138, h + 40, fill="#4772b3" if i == 0 else "#545454", outline="", tags=("q", t.replace(" ", "")))
        c.create_text(x + 69, h + 22, text=t, fill="white", font=("Segoe UI", 10), tags=("q", t.replace(" ", "")))
        def press(e, t=t):
            say(t)
            if t == "Cancel":
                c.delete("q")
            else:
                r.destroy()
            return "break"
        c.tag_bind(t.replace(" ", ""), "<Button-1>", press)
def outside(e):
    if c.find_withtag("q") and not c.find_withtag("current") or "q" not in "".join(c.gettags("current")) and c.find_withtag("q"):
        say("missed"); c.delete("q")
c.bind("<Button-1>", outside)
def box():
    a = messagebox.askyesnocancel(title, "Do you want to save the changes to untitled.scene?")
    say({True: "Save", False: "Don't Save", None: "Cancel"}[a])
    if a is not None:
        r.destroy()
r.protocol("WM_DELETE_WINDOW", painted if kind == "painted" else box)
r.mainloop()
'''

CASES = [  # kind, what the user says, what they answer when asked, the button that must be pressed, must it ask
    ("painted", "Close {name}, don't save it.", "", "Don't Save", False),
    ("painted", "Close {name}.", "Don't save it.", "Don't Save", True),
    ("painted", "Close {name} and save the changes.", "", "Save", False),
    ("box", "Close {name}, don't save it.", "", "Don't Save", False),
    ("box", "Close {name}.", "Yes, save it.", "Save", True),
]


def main() -> int:
    models.load_env()
    full = agent_module.describe
    agent_module.describe = lambda scene, limit=300, **more: re.sub(r"(?m)^(?:Other|Minimized) windows: .*\n?", "", full(scene, limit, **more))
    folder, model, eyes, hands, results, kids = Path(tempfile.mkdtemp(prefix="zerodive-save-")), models.Model(), Eyes(), Hands(), [], []
    model.warm()
    wait_for_idle()
    only(hands, "Modeler ")
    start = win32.cursor()
    try:
        for n, (kind, said, answer, button, asks) in enumerate(CASES[2:3] * 3 if "save" in sys.argv else CASES):
            name, out, asked = f"Modeler {'ABCDE'[n]}", folder / f"{n}.txt", []
            kid = subprocess.Popen([sys.executable, "-c", WINDOW, name, str(out), kind])
            kids.append(kid)
            end = time.time() + 8
            while not any(w.title == name for w in win32.windows()) and time.time() < end:
                time.sleep(0.05)
            time.sleep(0.4)
            steps = []
            agent = agent_module.Agent(model, eyes, hands, confirm=lambda q: steps.append("PERMISSION " + q[:80]) or False,
                                       ask=lambda q: asked.append(q) or answer or "I don't know", show=steps.append)
            agent._logs = lambda: False
            got = agent.run(said.format(name=name), spoken=True)
            time.sleep(0.4)
            pressed = out.read_text().split("\n")[:-1] if out.exists() else []
            good = pressed == [button] and got.status == "done" and bool(asked) == asks and kid.poll() is not None
            results.append(good)
            print(f"{'pass' if good else 'FAIL'}  {kind}: {said.format(name=name)}  pressed {pressed}, asked {asked}\n      {got.status}: {got.answer}  "
                  f"[{got.seconds:.1f} s, {got.calls} calls]", flush=True)
            if not good or "-v" in sys.argv:
                print("\n".join("      " + s[:200] for s in steps), flush=True)
    finally:
        hands.disarm()
        for kid in kids:
            if kid.poll() is None:
                kid.kill()
        eyes.close()
        model.close()
        win32.user32.SetCursorPos(*start)
    print(f"{sum(results)}/{len(results)} right")
    return 0 if all(results) and results else 1


if __name__ == "__main__":
    raise SystemExit(main())
