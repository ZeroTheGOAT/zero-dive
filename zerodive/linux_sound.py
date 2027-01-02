"""The microphone without what the speakers play, on Linux.

PipeWire has an echo canceller. It compares what goes to the speakers with what the microphone picks up and takes it out, so ZeroDive
does not hear its own voice, and a video that plays does not talk to it either. It runs only while the microphone is on.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

import numpy as np

# monitor.mode: it listens to what the speakers play, so no program has to send its sound another way.
_MODULE = ("load-module libpipewire-module-echo-cancel {{ monitor.mode = true audio.rate = 48000 audio.channels = 1 audio.position = [ MONO ] "
           "library.name = aec/libspa-aec-webrtc aec.args = {{ webrtc.gain_control = false webrtc.noise_suppression = false }} "
           "capture.props = {{ node.name = {name}.capture node.passive = true }} "
           "source.props = {{ node.name = {name} node.description = \"ZeroDive\" priority.session = 0 }} "
           "sink.props = {{ node.name = {name}.sink node.passive = true }} }}\n")


def _sound(sample) -> np.ndarray:
    buffer = sample.get_buffer()
    return np.frombuffer(buffer.extract_dup(0, buffer.get_size()), "<f4")


class CleanMic:
    """Gives blocks of sound to `heard`, as soon as there are any, and the same as the microphone picked it up to `raw`. `ready` is called before the first one, `lost` when it ends by itself."""

    PATIENCE = 4.0               # seconds until the first sound has to be there

    def __init__(self, rate: int, block: int, heard, raw, ready, lost):
        self.rate, self.block, self.heard, self.raw, self.ready, self.lost = rate, block, heard, raw, ready, lost
        self.name = f"zerodive.mic.{os.getpid()}.{time.monotonic_ns()}"
        self._closed = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def close(self) -> None:
        self._closed.set()

    def _run(self) -> None:
        helper = pipe = None
        began = False
        try:
            if not shutil.which("pw-cli"):
                return
            import gi
            gi.require_version("Gst", "1.0")
            from gi.repository import Gst
            Gst.init(None)
            # The canceller lives in this small program, which ends as soon as its input is closed: also when ZeroDive was killed.
            helper = subprocess.Popen(["pw-cli"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            helper.stdin.write(_MODULE.format(name=self.name).encode())
            helper.stdin.flush()
            end = time.monotonic() + self.PATIENCE
            while not self._there():
                if time.monotonic() > end or helper.poll() is not None or self._closed.wait(0.05):
                    return
            form = f"! audioconvert ! audioresample ! audio/x-raw,format=F32LE,rate={self.rate},channels=1 ! appsink sync=false"
            # Both at once from here: sounddevice delivers about 0.2 s later.
            pipe = Gst.parse_launch(f"pipewiresrc target-object={self.name} {form} name=out  pipewiresrc {form} name=raw max-buffers=50 drop=true")
            sink, second, bus = pipe.get_by_name("out"), pipe.get_by_name("raw"), pipe.get_bus()
            pipe.set_state(Gst.State.PLAYING)
            rest = other = np.empty(0, "float32")
            last = time.monotonic()
            while not self._closed.is_set():
                sample = sink.emit("try-pull-sample", 200_000_000)
                if sample is None:
                    if (time.monotonic() - last > self.PATIENCE or helper.poll() is not None
                            or bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)):
                        return
                    continue
                last = time.monotonic()
                rest = np.concatenate([rest, _sound(sample)])
                while (sample := second.emit("try-pull-sample", 0)) is not None:
                    other = np.concatenate([other, _sound(sample)])
                if not began:
                    other = other[:0]
                while len(other) >= self.block:
                    self.raw(other[:self.block].copy())
                    other = other[self.block:]
                if not began and not rest.any() and len(rest) < self.rate // 2:
                    continue                 # it begins with pure silence; a microphone that is switched off stays like that
                if not began:
                    rest = rest[-self.block:]
                while len(rest) >= self.block and not self._closed.is_set():
                    if not began:
                        began = True
                        self.ready()
                    self.heard(rest[:self.block].copy())
                    rest = rest[self.block:]
        except Exception as e:  # noqa: BLE001 - the usual microphone goes on
            print("the echo canceller does not work:", type(e).__name__, e)
        finally:
            if pipe is not None:
                pipe.set_state(Gst.State.NULL)
            if helper is not None:
                try:
                    helper.stdin.write(b"quit\n")         # at the bare end of its input it ends too, but by crashing
                    helper.stdin.close()
                    helper.wait(2)
                except (OSError, subprocess.TimeoutExpired):
                    helper.kill()
                    helper.wait()
            if began and not self._closed.is_set():
                self.lost()

    def _there(self) -> bool:
        """Recording from a name that does not exist yet would give the usual microphone instead."""
        try:
            seen = subprocess.run(["pw-cli", "ls", "Node"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3).stdout
        except subprocess.TimeoutExpired:
            return False
        return f'"{self.name}"' in seen
