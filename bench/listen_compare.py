"""Which speech model hears commands best? Synthetic voices, made harder with room noise, echo and a weak microphone."""
from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from zerodive.voice import RATE, Transcriber, Whisper  # noqa: E402
from voice_test import LINES, speak, words  # noqa: E402

NAMES = ["ZeroDive", "Brave", "Claude", "Claude Code", "MiniMax Code", "Antigravity", "Notepad", "storytelling.txt", "OpenRouter",
         "Calculator", "Discord", "Steam", "Square root", "Address and search bar", "New Tab"]
MORE = ["Can you minimize Claude Code?", "Minimize all the screens.", "Where is MiniMax Code?", "Open Antigravity.", "Close it.",
        "Close Brave.", "Can you open Brave?", "Open Pinterest.", "Open typing test A to Z.", "Which button is Discord?",
        "Complete the test which you see on the screen."]


def harder(sound: np.ndarray, kind: str, rnd) -> np.ndarray:
    if kind == "echo":
        tail = rnd.normal(0, 1, RATE // 3) * np.exp(-np.arange(RATE // 3) / (RATE * 0.06))
        tail[0] = 6
        sound = np.convolve(sound, tail)
        sound = sound / np.abs(sound).max() * 0.3
    if kind == "noise":
        hum = np.convolve(rnd.normal(0, 1, len(sound) + 63), np.ones(64) / 64, "valid") + rnd.normal(0, 0.05, len(sound))
        sound = sound + hum * np.sqrt((sound ** 2).mean() / (hum ** 2).mean()) * 0.45  # 7 dB
    if kind == "quiet":
        sound = sound * 0.02 + rnd.normal(0, 0.0008, len(sound))
    return np.concatenate([np.zeros(4000), sound, np.zeros(6000)]).astype("float32")


if __name__ == "__main__":
    lines = LINES + MORE
    clips = [speak(line, i % 2, (i % 3) - 1) for i, line in enumerate(lines)]
    parakeet, whisper = Transcriber(), Whisper()
    ways = {"Parakeet": lambda s: parakeet(s), "Whisper": lambda s: whisper(s), "Whisper + names": lambda s: whisper(s, NAMES)}
    for name, listen in ways.items():
        score, took, missed = {}, [], []
        for kind in ("clear", "noise", "echo", "quiet"):
            rnd = np.random.default_rng(3)
            for line, clip in zip(lines, clips):
                sound = harder(clip, kind, rnd)
                t = time.perf_counter()
                heard = listen(sound)
                took.append(time.perf_counter() - t)
                good = words(heard).replace(" ", "") == words(line).replace(" ", "")
                score[kind] = score.get(kind, 0) + good
                if not good:
                    missed.append(f"{kind}: {line!r} -> {heard!r}")
        print(f"{name}: {score} of {len(lines)} each; median {statistics.median(took) * 1000:.0f} ms, slowest {max(took) * 1000:.0f} ms")
        print("   " + "\n   ".join(missed[:14]))
    rnd = np.random.default_rng(5)
    made_up = [whisper(rnd.normal(0, level, RATE * 2).astype("float32"), NAMES) for level in (0.0005, 0.004, 0.02, 0.05) for _ in range(3)]
    print("words invented from pure noise:", [x for x in made_up if x])
