"""How fast can ZeroDive see? Reads the front window only; touches nothing."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import win32  # noqa: E402
from zerodive.eyes import Eyes, changed_fraction  # noqa: E402


def timed(label, fn, n=15):
    times = []
    for _ in range(n):
        t = time.perf_counter()
        out = fn()
        times.append((time.perf_counter() - t) * 1000)
    times.sort()
    print(f"{label:24s} median {times[n // 2]:6.1f} ms   worst {times[-1]:6.1f} ms")
    return out


if __name__ == "__main__":
    eyes = Eyes()
    eyes.scene(5)
    scene = timed("read controls", eyes.scene)
    print(f"  window: {ascii(scene.window.title)[:50]} ({scene.window.exe}), {len(scene.controls)} controls, readable={scene.readable}")
    thumb = timed("grab screen", lambda: eyes.screen.thumb(scene.window.rect))
    timed("compare two frames", lambda: changed_fraction(thumb, thumb))
    _, size, _ = timed("make jpeg", lambda: eyes.screen.jpeg(scene.window.rect))
    print(f"  image sent to model: {size}")
    print("  windows that would ignore us:", [x.exe for x in win32.windows() if win32.blocks_input(x.hwnd)])
    print("  games that block ZeroDive:", win32.running_games())
    eyes.close()
