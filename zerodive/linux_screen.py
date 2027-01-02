"""Pictures of the screen on GNOME, with the two things that eyes.Screen uses of mss: `monitors` and `grab`.

GNOME sends a new picture whenever something changes. The newest one is kept, so a grab only copies the part that is wanted.
"""
from __future__ import annotations

import threading
import time

import numpy as np

from . import linux, linux_input


class Stream:
    def __init__(self):
        self._pipe = self._sink = None
        self._node = 0
        self._last: np.ndarray | None = None
        self._lock = threading.Lock()

    @property
    def monitors(self) -> list[dict]:
        x, y, wide, high = linux.virtual_screen()
        whole = {"left": x, "top": y, "width": wide, "height": high}
        return [whole, *({"left": s["rect"][0], "top": s["rect"][1], "width": s["rect"][2] - s["rect"][0], "height": s["rect"][3] - s["rect"][1]} for s in linux._screens())]

    def _open(self) -> None:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        self.close()
        on = linux_input.session()
        if on.area != linux.virtual_screen():
            on = linux_input.session(fresh=True)
        self._pipe = Gst.parse_launch(f"pipewiresrc path={on.node} always-copy=true keepalive-time=0 ! videoconvert ! video/x-raw,format=BGRx "
                                      "! appsink name=out max-buffers=1 drop=true sync=false")
        self._sink, self._node, self._last = self._pipe.get_by_name("out"), on.node, None
        self._pipe.set_state(Gst.State.PLAYING)

    def close(self) -> None:
        if self._pipe is not None:
            from gi.repository import Gst
            self._pipe.set_state(Gst.State.NULL)
            self._pipe = self._sink = None

    def _newest(self) -> np.ndarray:
        if self._pipe is None or linux_input.session().node != self._node:
            self._open()
        end = time.perf_counter() + 3
        while True:
            # Nothing new on a still screen; the first picture takes a moment.
            sample = self._sink.emit("try-pull-sample", 0 if self._last is not None else 100_000_000)
            if sample is not None:
                shape, buffer = sample.get_caps().get_structure(0), sample.get_buffer()
                wide, high = shape.get_value("width"), shape.get_value("height")
                self._last = np.frombuffer(buffer.extract_dup(0, buffer.get_size()), np.uint8).reshape(high, -1, 4)[:, :wide]
            if self._last is not None:
                return self._last
            if time.perf_counter() > end:
                self.close()
                raise RuntimeError("GNOME sent no picture of the screen")

    def grab(self, area: dict) -> np.ndarray:
        """Blue, green, red and one more byte for every point of this part of the screen."""
        with self._lock:
            img = self._newest()
        x, y, wide, high = linux.virtual_screen()
        fine = img.shape[1] / wide          # more than one pixel in a point when GNOME makes things larger
        l, t = area["left"] - x, area["top"] - y
        r, b = l + area["width"], t + area["height"]
        if fine == 1:
            return img[t:b, l:r]
        rows = np.minimum(((np.arange(t, b) + 0.5) * fine).astype(int), img.shape[0] - 1)
        columns = np.minimum(((np.arange(l, r) + 0.5) * fine).astype(int), img.shape[1] - 1)
        return img[rows[:, None], columns]
