"""Files on this computer: what has just been downloaded, and where a file is. It only looks; nothing is read, moved or changed."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from .system import LINUX, MAC, desktop

LOADING = (".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp")       # what browsers call a file that is still coming
_SKIP = {"node_modules", "__pycache__", "site-packages", "venv"}
_KNOWN = {"Downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
          "Documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}", "Pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}"}


def folder(name: str) -> Path:
    """Where Windows really keeps it: Documents may be in OneDrive or on another drive."""
    if LINUX:
        return desktop.known_folder(name)
    if not MAC:
        import ctypes
        import uuid
        raw = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(_KNOWN[name]).bytes_le)
        found = ctypes.c_void_p()
        try:
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(raw), 0, None, ctypes.byref(found)) == 0:
                return Path(ctypes.wstring_at(found.value))
        finally:
            ctypes.windll.ole32.CoTaskMemFree(found)
    return Path.home() / name


def size(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB" if n >= 1000 else f"{n} bytes"


class Downloads:
    """What has arrived in the Downloads folder since the task began."""

    def __init__(self, place: Path | None = None):
        self.place, self.before = place or folder("Downloads"), {}
        self.told: set[tuple[str, int]] = set()          # the model has read of these
        self.begin()

    def _now(self) -> dict[str, tuple[int, int]]:
        try:
            with os.scandir(self.place) as all_:
                return {f.name: (s.st_mtime_ns, s.st_size) for f in all_ if not f.name.startswith(".") and f.name != "desktop.ini" for s in [f.stat()]}
        except OSError:                      # no such folder, or a file went away just now
            return {}

    def begin(self) -> None:
        self.before = self._now()
        self.told = set()

    def news(self) -> tuple[list[tuple[str, int]], list[str]]:
        """The finished files with their size, oldest first, and those that are still coming."""
        now = {n: s for n, s in self._now().items() if self.before.get(n) != s}
        coming = [n for n in now if n.lower().endswith(LOADING)]
        done = [n for n in now if n not in coming and (now[n][1] or not coming)]        # Firefox puts an empty file there first
        return [(n, now[n][1]) for n in sorted(done, key=lambda n: now[n][0])], coming

    def arrived(self) -> int:
        """Bytes of the files that are still coming."""
        now = self._now()
        return sum(now[n][1] for n in self.news()[1] if n in now)

    def fresh(self) -> list[tuple[str, int]]:
        """The finished files that the model has not read of yet."""
        return [f for f in self.news()[0] if f not in self.told]

    def tell(self, only_fresh: bool = False) -> str:
        done, coming = self.news()
        if only_fresh:
            done = [f for f in done if f not in self.told]
        self.told |= set(done)
        words = "; ".join(f"{self.place / n} ({size(s)})" for n, s in done[-8:])
        if len(done) > 8:
            words = f"{len(done)} files, the last ones: {words}"
        return words + ("; " if words and coming else "") + (f"still downloading: {', '.join(coming[:4])}" if coming else "")


def find(words: str, places: list[Path] | None = None, most: int = 15, seconds: float = 4.0) -> list[tuple[Path, int, float]]:
    """Files and folders whose name has all these words, the latest first. Without words, the latest files."""
    want, end = [w for w in re.split(r"[\s*_.,-]+", words.casefold()) if w], time.perf_counter() + seconds
    found: dict[Path, tuple[int, float]] = {}
    todo = list(places if places is not None else [folder(n) for n in _KNOWN])
    seen = set()
    while todo and time.perf_counter() < end:
        place = todo.pop(0)                  # what lies on top comes first
        if place in seen:
            continue
        seen.add(place)
        try:
            with os.scandir(place) as all_:
                for f in all_:
                    if f.name.startswith((".", "~$")) or f.name == "desktop.ini":
                        continue
                    deeper = f.is_dir(follow_symlinks=False)
                    if deeper and f.name not in _SKIP:
                        todo.append(Path(f.path))
                    if all(w in f.name.casefold() for w in want) and (want or not deeper):
                        s = f.stat(follow_symlinks=False)
                        found[Path(f.path)] = s.st_size if not deeper else -1, s.st_mtime
        except OSError:                      # not ours to look into
            continue
    return [(p, *found[p]) for p in sorted(found, key=lambda p: -found[p][1])[:most]]
