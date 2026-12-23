"""python -m zerodive  (voice and chat window)  |  python -m zerodive "task"  |  python -m zerodive doctor  |  python -m zerodive calibrate"""
from __future__ import annotations

import argparse
import base64
import io
import os
import random
import re
import statistics
import sys
import threading
import time

from . import win32
from .agent import COORDS, Agent
from .eyes import ACTIONABLE, Eyes
from .hands import Hands
from .overlay import Overlay
from .models import CONFIG, PROVIDERS, Model, ModelError, load_env


def doctor(spec: str) -> int:
    ok = True

    def line(good: bool | None, text: str) -> None:
        print(("  ok    " if good else "  note  " if good is None else "  FAIL  ") + text)

    eyes = Eyes()
    try:
        scene = eyes.scene(3)
        line(scene.readable, f"reading controls: {sum(c.role in ACTIONABLE for c in scene.controls)} usable in the window in front")
        ok &= scene.readable
        frame = eyes.screen.frame()
        line(frame.any(), f"seeing the screen: {frame.shape[1]}x{frame.shape[0]}")
        ok &= bool(frame.any())
    finally:
        eyes.close()
    games = win32.running_games()
    line(not games, "no anti-cheat game running" if not games else f"close {', '.join(games)} before using ZeroDive")
    line(not win32.self_elevated(), "running as a normal user")
    keys = [n for n, p in PROVIDERS.items() if p.key and CONFIG.get(p.key)]
    spare = [p.key for p in PROVIDERS.values() if p.key and os.environ.get(p.key) and not CONFIG.get(p.key)]
    if spare:
        line(None, f"{', '.join(spare)} set in Windows, not used. To allow it, put ZERODIVE_USE_SYSTEM_KEYS=1 in .env")
    line(bool(keys) or None, "keys found for: " + ", ".join(keys) if keys else "no API key yet: copy .env.example to .env and add one")
    if keys or spec:
        try:
            model = Model(spec)
            model.warm()
            first = []
            for _ in range(3):
                reply = "".join(model.stream("Reply with exactly: ok", "ok?", max_tokens=300))
                first.append(model.timing.first)
            line(bool(reply.strip()), f"{model.provider}:{model.name} answers; first word after {statistics.median(first):.0f} ms")
            line(model.calibrated or None, "screenshot positions calibrated" if model.calibrated else "run: python -m zerodive calibrate")
        except ModelError as e:
            line(False, str(e))
            ok = False
    return 0 if ok else 1


def calibrate(spec: str) -> int:
    """Models disagree on how to write a position. Show dots at known places and see which reading fits."""
    from PIL import Image, ImageDraw
    model, size, rnd = Model(spec), (1280, 720), random.Random(11)
    dots, answers = [], []
    for _ in range(6):
        x, y = rnd.randint(80, 1200), rnd.randint(60, 660)
        im = Image.new("RGB", size, "#e9edf2")
        ImageDraw.Draw(im).ellipse((x - 11, y - 11, x + 11, y + 11), fill="#d22")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        reply = "".join(model.stream(f"You find things in pictures. {COORDS['1000']}. Reply with only: x,y",
                                     "Where is the centre of the red dot?", base64.b64encode(buf.getvalue()).decode(), 300))
        m = re.search(r"(-?\d+(?:\.\d+)?)\D+?(-?\d+(?:\.\d+)?)", reply)
        if m:
            dots.append((x, y))
            answers.append((float(m[1]), float(m[2])))
    if len(dots) < 4:
        print("This model did not give usable positions. ZeroDive will still work from the list of controls.")
        return 1
    best = None
    for scale, (w, h) in {"1000": (1000, 1000), "px": size, "1": (1, 1)}.items():
        for swap in (False, True):
            errors = []
            for (x, y), (a, b) in zip(dots, answers):
                a, b = (b, a) if swap else (a, b)
                errors.append(max(abs(a / w * size[0] - x), abs(b / h * size[1] - y)))
            found = (statistics.median(errors), max(errors), scale, swap)
            best = min(best or found, found)
    median, worst, scale, swap = best
    print(f"{model.provider}:{model.name}: {COORDS[scale]}{', y first' if swap else ''}; off by {median:.0f} px typically, {worst:.0f} px at worst")
    if median > 25:
        print("Too inaccurate to click by position. Not saved; prefer another model for apps that hide their controls.")
        return 1
    model.save_scale(scale, swap)
    return 0


def main() -> int:
    for stream in filter(None, (sys.stdout, sys.stderr)):  # both are missing when started without a console
        stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="zerodive", description="Tell your PC what to do.")
    p.add_argument("task", nargs="*", help='what to do, or "doctor" / "calibrate"')
    p.add_argument("-m", "--model", default="", help="provider or provider:model, for example deepseek or openrouter:openai/gpt-6-luna")
    p.add_argument("--terminal", action="store_true", help="chat here instead of in the ZeroDive window")
    p.add_argument("--no-voice", action="store_true", help="window without microphone and speech")
    args = p.parse_args()
    load_env()
    task = " ".join(args.task)
    if not task and not args.terminal:
        from .app import start
        return start(args.model, not args.no_voice)
    try:
        if task == "doctor":
            return doctor(args.model)
        if task == "calibrate":
            return calibrate(args.model)
        try:
            model = Model(args.model)
        except ModelError as e:
            if args.model or not task:
                raise
            model = None  # "open notepad" works without one
            print(f"({e})")
    except ModelError as e:
        print(e)
        return 1
    if model:
        threading.Thread(target=model.warm, daemon=True).start()
    eyes, overlay = Eyes(), Overlay()
    overlay.ready()
    agent = Agent(model, eyes, Hands(), overlay=overlay)
    try:
        while True:
            job = task or input("\nWhat should I do? (empty to quit) ").strip()
            if not job:
                return 0
            print("Esc stops me.")
            o = agent.run(job)
            print(f"\n{o.status.upper()}: {o.answer}\n{o.seconds:.1f} s, {o.calls} model calls, {o.actions} actions")
            while task and agent.runner.follow_marks():
                time.sleep(0.2)
            if task:
                return 0 if o.status == "done" else 1
    except (KeyboardInterrupt, EOFError):
        return 1
    finally:
        eyes.close()
        overlay.close()


if __name__ == "__main__":
    raise SystemExit(main())
