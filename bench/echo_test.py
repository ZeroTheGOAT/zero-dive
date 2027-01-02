"""Does ZeroDive hear itself on Linux? Its real voice plays into a sound system of its own, with a made-up room between the speakers
and the microphone, so nothing is heard and the real microphone stays off.

    .venv/bin/python bench/echo_test.py

ECHO=0.7 makes its voice louder in the microphone (0.35 otherwise, next to a user who is 1). PLAIN=1 leaves the echo canceller out.

Needs the natural voice (voice_model/), which ZeroDive downloads at its first start. No online service is used.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
CONF = """
context.properties = { core.daemon = true core.name = pipewire-0 }
context.spa-libs = { audio.convert.* = audioconvert/libspa-audioconvert support.* = support/libspa-support }
context.modules = [
  { name = libpipewire-module-protocol-native } { name = libpipewire-module-metadata } { name = libpipewire-module-spa-node-factory }
  { name = libpipewire-module-client-node } { name = libpipewire-module-access } { name = libpipewire-module-adapter }
  { name = libpipewire-module-link-factory } { name = libpipewire-module-session-manager }
]
context.objects = [
  { factory = spa-node-factory args = { factory.name = support.node.driver node.name = Dummy-Driver node.group = pipewire.dummy priority.driver = 20000 } }
  { factory = adapter args = { factory.name = support.null-audio-sink node.name = speakers media.class = Audio/Sink audio.position = [ FL FR ]
      monitor.channel-volumes = true priority.session = 1000 object.linger = true } }
  { factory = adapter args = { factory.name = support.null-audio-sink node.name = mouth media.class = Audio/Sink audio.position = [ MONO ]
      monitor.channel-volumes = true priority.session = 1 object.linger = true } }
  { factory = adapter args = { factory.name = support.null-audio-sink node.name = microphone media.class = Audio/Source/Virtual audio.position = [ MONO ]
      priority.session = 2000 object.linger = true } }
]
"""
ALONE = """
wireplumber.profiles = { main = { hardware.audio = disabled hardware.bluetooth = disabled hardware.video-capture = disabled } }
"""                                  # the real devices are none of its business
SAYS = ("ZeroDive has opened the calendar for you. The next meeting is on Thursday afternoon.",
        "Can I install this? It needs about two hundred megabytes, and your password.")
ECHO = float(os.environ.get("ECHO", 0.35))       # how loud its voice comes back, next to a user who is 1
USER = "Please open the shopping list."


def inside() -> int:
    sys.path.insert(0, str(ROOT))
    from zerodive import linux_sound, natural
    from zerodive.voice import Ear, Mouth, OnPC, plain
    place, helpers, checks = Path(os.environ["ZERODIVE_TEST"]), [], []

    def check(name, ok, extra=""):
        checks.append(bool(ok))
        print("pass" if ok else "FAIL", name, extra, flush=True)

    def start(*command):
        helpers.append(subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        return helpers[-1]

    (place / "pipewire.conf").write_text(CONF, "utf-8")
    alone = place / "config/wireplumber/wireplumber.conf.d/alone.conf"
    alone.parent.mkdir(parents=True)
    alone.write_text(ALONE, "utf-8")
    try:
        start("pipewire", "-c", str(place / "pipewire.conf"))
        time.sleep(1)
        start("wireplumber")
        start("pipewire-pulse")
        time.sleep(2)
        # The room: the speakers reach the microphone twice, directly and from a wall. The user speaks right into it.
        for name, sink, delay in (("direct", "speakers", 0.02), ("wall", "speakers", 0.065), ("user", "mouth", 0)):
            start("pw-loopback", "-n", name, "-m", "[ MONO ]", "-d", str(delay), "-i", f"stream.capture.sink=true target.object={sink}",
                  "-o", f"node.name={name}.out node.autoconnect=false")
        time.sleep(1)
        for name in ("direct", "wall", "user"):
            subprocess.run(["pw-link", f"{name}.out:output_MONO", "microphone:input_MONO"], check=True, timeout=5)
        got, sent = [], []
        ear = Ear(lambda text, over, sentence: threading.Thread(target=lambda: got.append(sentence.take())).start(), careful=OnPC())
        ear.careful = type("Counts", (OnPC,), {"__call__": lambda self, *a: (sent.append(1), OnPC.__call__(self, *a))[1]})()
        if os.environ.get("PLAIN"):                      # how it was without the canceller
            linux_sound.CleanMic = lambda *_: type("Nothing", (), {"close": lambda self: None})()
        mouth = Mouth(ear)
        ear.interrupted = mouth.hush
        if problem := mouth.natural.prepare():
            print("the voice is not there:", problem)
            return 1
        play = Mouth._play
        mouth._play = lambda sound, stopped: play(sound * ECHO, stopped)
        sound = np.asarray(mouth.natural._make(USER, list(natural.VOICES)[-1]), "float32")
        with wave.open(str(place / "user.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(natural.RATE)
            w.writeframes((np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes())

        def wait(what, seconds):
            end = time.monotonic() + seconds
            while not what() and time.monotonic() < end:
                time.sleep(0.02)
            return bool(what())

        def says(text):
            mouth.say(text)
            wait(lambda: ear.saying, 8)

        def settle():
            wait(lambda: not ear.saying, 20)
            time.sleep(2)
            words = [x for x in got if x]
            got.clear()
            return words

        user = lambda: start("pw-play", "--target", "mouth", str(place / "user.wav"))
        t = time.perf_counter()
        ear.open()
        check("the clean sound comes", wait(lambda: ear._cleaning, 5), f"after {time.perf_counter() - t:.2f} s")
        user()
        time.sleep(2)
        words = settle()
        check("the user alone is heard", len(words) == 1 and "shopping list" in plain(words[0]), words)
        sent.clear()
        for text in SAYS:                                # the usual order: a request, then its answer
            says(text)
            began = time.perf_counter()
            wait(lambda: not ear.saying, 20)
            took = time.perf_counter() - began
            words = settle()
            check("its answer is not cut off, and not heard", took > 3 and not words, f"{took:.1f} s, heard {words}, sent to be written down: {len(sent)}")
            sent.clear()
            user()
            time.sleep(2)
            settle()
            sent.clear()
        for n, text in enumerate(SAYS):
            says(text)
            time.sleep(1)
            user()
            t = time.perf_counter()
            wait(lambda: not ear.saying, 20)
            quiet = time.perf_counter() - t
            time.sleep(1)
            words = settle()
            check(f"the user talks over it, {n + 1}", len(words) == 1 and "shopping list" in plain(words[0]) and quiet < 2, f"quiet after {quiet:.2f} s, heard {words}")
        ear.close()
        time.sleep(1)
        left = subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True).stdout
        check("nothing stays behind", "zerodive.mic" not in left)
    finally:
        for x in reversed(helpers):
            x.terminate()
    print(f"TOTAL {sum(checks)}/{len(checks)}")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    if os.environ.get("ZERODIVE_TEST"):
        sys.exit(inside())
    with tempfile.TemporaryDirectory(prefix="zd-echo-") as folder:
        run = Path(folder, "run")
        run.mkdir(mode=0o700)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PIPEWIRE", "PULSE"))}
        env.update(ZERODIVE_TEST=folder, XDG_RUNTIME_DIR=str(run), PIPEWIRE_RUNTIME_DIR=str(run), XDG_STATE_HOME=f"{folder}/state",
                   XDG_CONFIG_HOME=f"{folder}/config")
        sys.exit(subprocess.run(["dbus-run-session", "--", sys.executable, "-X", "utf8", __file__], env=env, timeout=80).returncode)
