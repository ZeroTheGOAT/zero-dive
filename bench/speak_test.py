"""The natural voice for real, but silent: is every word said (Moonshine writes it down again), how soon does it start, and does it stop at once?

python bench/speak_test.py
"""
import re
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import natural  # noqa: E402
from zerodive.voice import RATE, Mouth, OnPC, plain  # noqa: E402

SAY = {"47 times 12 is 564.": "47|forty.seven 12|twelve 564|sixty.four",
       "It costs $5.20 at the shop.": "5|five 20|twenty shop",
       "I'm ZeroDive, and I'm already open.": "zero.dive already open",
       "I want to send this email to Venkatesh. Allow it?": "send email allow",
       "I closed VLC on this PC.": "closed l.?c p.?c",
       "The meeting is at 5:30 on the 21st of May.": "5|five 30|thirty 21st|twenty may"}


def main() -> int:
    good, checks = natural.Kokoro(), []

    def check(name, ok, extra=""):
        checks.append(bool(ok))
        print("pass" if ok else "FAIL", name, extra, flush=True)
    began = time.perf_counter()
    problem = good.prepare(lambda words: print("  ", words, flush=True))
    check("the voice is ready", not problem, problem or f"{time.perf_counter() - began:.1f} s")
    if problem:
        return 1
    ear = OnPC()                                     # a small model that mishears a word now and then, so two misses of 18 pass
    for voice in natural.VOICES:
        waits, missed = [], []
        for text, wanted in SAY.items():
            t = time.perf_counter()
            first = good._make(natural.sentences(text)[0], voice)
            waits.append(time.perf_counter() - t)
            sound = first if len(natural.sentences(text)) == 1 else good._make(text, voice)
            at = np.arange(0, len(sound), natural.RATE / RATE)
            heard = ear(np.interp(at, np.arange(len(sound)), sound).astype("float32")) or ""
            missed += [(w, heard) for w in wanted.split() if not re.search(w, plain(heard))]
        slowest = max(waits[1:])                     # the first one of a country also reads its word list
        check(f"{natural.VOICES[voice][0]} says every word", len(missed) <= 2, f"starts after {np.mean(waits[1:]):.2f} s, at most {slowest:.2f} s {missed or ''}")

    said = []
    mouth = Mouth(type("Ear", (), {"zerodive_says": lambda self, text: said.append((bool(text), time.perf_counter()))})())
    mouth.natural, play = good, Mouth._play
    mouth._play = lambda sound, stopped: play(sound * 0, stopped)        # through the speakers, but silent
    t = time.perf_counter()
    mouth.say("Calculator is closed. The answer is 564, and it is still on the screen.")
    while len(said) < 2 and time.perf_counter() - t < 15:
        time.sleep(0.01)
    check("it plays to the end", len(said) == 2 and said[1][1] - said[0][1] > 3, [f"{x - t:.2f} s" for _, x in said])
    said.clear()
    mouth.say("This is a long sentence that nobody wants to hear until the end, because it goes on and on. And another one.")
    while not said and time.perf_counter() - t < 30:
        time.sleep(0.01)
    time.sleep(1)
    t = time.perf_counter()
    mouth.hush()
    while len(said) < 2 and time.perf_counter() - t < 5:
        time.sleep(0.005)
    check("it stops at once", len(said) == 2 and said[1][1] - t < 0.4, f"{said[-1][1] - t:.2f} s")
    print(f"TOTAL {sum(checks)}/{len(checks)}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
