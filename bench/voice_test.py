"""How well and how fast does ZeroDive hear? Windows' own voices read commands into it at real speed. No microphone.

Synthetic US voices are easier to understand than people, so treat the score as an upper limit.
"""
from __future__ import annotations

import statistics
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import models  # noqa: E402
from zerodive.voice import RATE, Ear, plain, services  # noqa: E402

LINES = ["Open calculator.", "Which button should I click to save this file?", "What is forty seven times twelve?",
         "Click the second one.", "Scroll down a little.", "Show me where the settings are.", "Stop.",
         "Search for flights from Hyderabad to Delhi.", "Type hello world into the search box.", "No, the other one.",
         "Rename this file to budget report.", "Go back to the previous page.", "Yes.", "Make the text bold."]
SAME = {"47": "forty seven", "12": "twelve", "x": "times", "×": "times", "2nd": "second"}


def speak(text: str, voice: int = 0, rate: int = 0) -> np.ndarray:
    import comtypes.client
    v, stream = comtypes.client.CreateObject("SAPI.SpVoice"), comtypes.client.CreateObject("SAPI.SpMemoryStream")
    stream.Format.Type = 18  # 16 kHz, 16 bit, mono
    v.AudioOutputStream = stream
    v.Voice = v.GetVoices().Item(voice)
    v.Rate = rate
    v.Speak(text)
    sound = np.frombuffer(bytes(stream.GetData()), "<i2").astype("float32") / 32768
    loud = np.flatnonzero(np.abs(sound) > 0.01)
    return sound[loud[0]:loud[-1] + 1]


def words(text: str) -> str:
    return " ".join(SAME.get(x, x) for x in plain(text).split())


if __name__ == "__main__":
    got: list[tuple[float, str]] = []
    t = time.perf_counter()
    models.load_env()
    found = services(models.PC_EARS if "--pc" in sys.argv else "")      # --pc: the model on this PC, instead of the one in use
    live, careful = found["live"], found["careful"]
    LINES += ["Can you minimize Claude Code?", "Where is MiniMax Code?", "Close Brave.", "Minimize all the screens."]

    def heard(text, over, sentence=None):       # like the app: the exact words, as soon as they are there
        def wait():
            exact = sentence.take() if sentence else text
            if exact:
                got.append((time.perf_counter(), exact))
        threading.Thread(target=wait).start()
    if careful and (problem := careful.check()):
        raise SystemExit(f"{careful.model} does not answer, so there is nothing to test: {problem}")
    ear = Ear(heard, public=lambda: ["ZeroDive", "Claude Code", "MiniMax Code", "Brave", "Notepad"], **found)
    if live:
        live.want(True)
        print("connected:", live.ready(20), live.model, live.problem)
        if not live.ready():
            raise SystemExit("the live service does not answer, so there is nothing to test")
    print(f"voice loaded in {time.perf_counter() - t:.1f} s")
    rnd, right, waits, wrong = np.random.default_rng(1), 0, [], []
    hiss = lambda n: rnd.normal(0, 0.004, n).astype("float32")  # a quiet room is never silent
    ear.feed(hiss(RATE // 2))
    waits.append(0) if "--talk" in sys.argv else None
    for i, line in enumerate([] if "--talk" in sys.argv else LINES):   # --talk: only the conversation tests
        sound = speak(line, i % 2, (i % 3) - 1)
        before = len(got)
        ear.feed(sound * 0.5 + hiss(len(sound)))
        end = time.perf_counter()
        ear.feed(hiss(int(RATE * 1.3)))
        while careful and len(got) == before and time.perf_counter() - end < 6:
            time.sleep(0.05)
        heard = " / ".join(s for _, s in got[before:])
        if len(got) > before:
            waits.append(got[before][0] - end)
        if words(heard) == words(line):
            right += 1
        else:
            wrong.append((line, heard))
    if live:
        ear.feed(hiss(RATE))
        before = len(got)
        ear.feed(np.concatenate([speak("Can you open the", 1) * 0.5, hiss(int(RATE * 0.9)), speak("calculator", 1) * 0.5, hiss(RATE)]))
        time.sleep(0.6)
        print("a pause in the middle:", [s for _, s in got[before:]])
        for gap in (0.65, 1.1):          # talking on while the last sentence is still being written down
            before = len(got)
            for k, line in enumerate(["Open calculator.", "What is forty seven times twelve?", "Click the second one.", "Close Brave."]):
                ear.feed(speak(line, 1) * 0.5)
                ear.feed(hiss(int(RATE * gap)))
            ear.feed(hiss(int(RATE * 1.5)))
            print(f"four sentences, {gap} s apart:", [s for _, s in got[before:]])
        before, own = len(got), "It is the square root button, next to the square button."
        sound = speak(own, 0) * 0.3
        sound = np.concatenate([sound, np.zeros(RATE * 2, "float32")])
        mine = speak("Close Brave.", 1) * 0.5
        ear.zerodive_says(own)
        ear.feed(sound)
        ear.zerodive_says("")
        ear.feed(hiss(RATE * 2))
        print("ZeroDive hears only itself:", [s for _, s in got[before:]])
        import zerodive.voice as voice_module
        keep, raw = voice_module.without_echo, []
        voice_module.without_echo = lambda heard, saying: (raw.append(heard), keep(heard, saying))[1]
        before, at = len(got), int(RATE * 1.2)
        hushed = []
        ear.interrupted = lambda: hushed.append(1)
        ear.zerodive_says(own)
        ear.feed(sound[:at])
        k = 0
        while k < len(mine):             # ZeroDive's voice goes on until the ear asks for quiet
            piece = mine[k:k + 512] + (sound[at + k:at + k + 512][:len(mine[k:k + 512])] if not hushed else 0)
            ear.feed(np.pad(piece, (0, 512 - len(piece))))
            k += 512
        print("ZeroDive goes quiet:", bool(hushed))
        ear.zerodive_says("")
        ear.feed(hiss(RATE * 2))
        print("the user talks over ZeroDive:", [s for _, s in got[before:]], "| before the filter:", raw)
        log = []
        ear.wrote, ear.trouble = lambda **e: log.append(e), lambda problem: log.append({"told the user": problem})
        for ws in list(live._born):
            ws.close()                 # as if the connection broke just before speaking
        before, t = len(got), time.perf_counter()
        ear.feed(np.concatenate([speak("Close Brave.", 1) * 0.5, hiss(RATE * 2)]))
        while len(got) == before and time.perf_counter() - t < 25:
            time.sleep(0.05)
        print("after a broken connection:", [s for _, s in got[before:]], f"{time.perf_counter() - t:.1f} s; {log}")
    print(f"exact sentences {right}/{len(LINES)}; from the end of speech to text: median {statistics.median(waits) * 1000:.0f} ms, "
          f"slowest {max(waits) * 1000:.0f} ms")
    for a, b in wrong:
        print(f"   said {a!r}, heard {b!r}")
    before = len(got)
    ear.feed(hiss(RATE * 3))
    knock = hiss(RATE)
    knock[4000:4200] += 0.8
    ear.feed(knock)
    time.sleep(1)
    print("noise and a knock ignored:", len(got) == before, [s for _, s in got[before:]])
