"""Drag a ball along a way that was never seen before: curves, spirals and mazes, drawn from a seed, with the real mouse.

    python bench/random_paths.py                 18 ways, a new draw, no AI model
    python bench/random_paths.py --seed abc      the same draw again

The page judges: the middle of the ball must stay on the way at every step of the mouse and end on the goal. One touch of a wall fails it.
Only the finding of the way and the drag are tested here; the names of the ball and the goal are given.
Don't touch the mouse while it runs. Press Esc to stop.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from accuracy import BROWSER, only, wait_for_idle  # noqa: E402
from zerodive import win32  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402
from zerodive.runner import Runner  # noqa: E402
from zerodive.script import parse  # noqa: E402

TITLE = "Random paths"
PAGE = r"""<!doctype html><meta charset="utf-8"><title>Random paths</title><body style="margin:0;overflow:hidden"><canvas id="c"></canvas><script>
let s = [...SEED].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0, 2166136261);
const R = () => { s = (s + 0x6D2B79F5) >>> 0; let t = s; t = Math.imul(t ^ t >>> 15, t | 1); t ^= t + Math.imul(t ^ t >>> 7, t | 61); return ((t ^ t >>> 14) >>> 0) / 4294967296; };
const U = (a, b) => a + R() * (b - a), W = 940, H = 680, c = document.getElementById('c'), g = c.getContext('2d'); c.width = W; c.height = H;
const looks = [['#888', '#fff'], ['#1d2433', '#e9e2c8'], ['#fff', '#cfd8e6'], ['#2f6b3a', '#f1e7d0'], ['#111', '#555']];
let way, wide, ball, goal, held = false, touched = 0, kind, look, n = -1;
const curve = () => { const a = U(60, 130), b = U(20, 60), f = U(90, 150), h = U(35, 60), p = U(0, 6), q = U(0, 6), o = []; wide = U(34, 56);
  for (let x = 50; x <= W - 50; x += 3) o.push([x, H / 2 + a * Math.sin(x / f + p) + b * Math.sin(x / h + q)]); return o; };
const spiral = () => { const o = [], turns = U(1.6, 2.4), p = U(0, 6), out = 300; wide = U(34, 46);
  for (let i = 0; i <= 500; i++) { const r = 50 + (out - 50) * i / 500, a = p + turns * 6.283 * i / 500; o.push([W / 2 + r * Math.cos(a), H / 2 + r * Math.sin(a)]); } return o; };
const maze = () => { const X = 9, Y = 6, S = 100, seen = new Set(['0,0']), all = [], from = {}, todo = [[0, 0]]; wide = U(44, 64);
  while (todo.length) { const [x, y] = todo[todo.length - 1], near = [[1, 0], [-1, 0], [0, 1], [0, -1]].map(([a, b]) => [x + a, y + b]).filter(([a, b]) => a >= 0 && b >= 0 && a < X && b < Y && !seen.has(a + ',' + b));
    if (!near.length) { todo.pop(); continue; } const q = near[Math.floor(R() * near.length)]; seen.add(q + ''); all.push([[x, y], q]); from[q + ''] = [x, y]; todo.push(q); }
  const P = ([x, y]) => [70 + x * S, 90 + y * S]; way = all.map(([a, b]) => [P(a), P(b)]); return [P([0, 0]), P([X - 1, Y - 1])]; };
const draw = () => { g.fillStyle = look[0]; g.fillRect(0, 0, W, H); g.strokeStyle = look[1]; g.lineWidth = wide; g.lineCap = g.lineJoin = 'round';
  for (const line of way) { g.beginPath(); line.forEach((q, i) => i ? g.lineTo(...q) : g.moveTo(...q)); g.stroke(); }
  g.fillStyle = '#12a150'; g.beginPath(); g.arc(...goal, 13, 0, 7); g.fill(); g.fillStyle = '#1f5fff'; g.beginPath(); g.arc(...ball, 11, 0, 7); g.fill(); };
const next = () => { n++; touched = 0; held = false; kind = ['curve', 'spiral', 'maze'][n % 3]; look = looks[Math.floor(R() * looks.length)];
  if (kind === 'maze') { const [a, b] = maze(); ball = a; goal = b; } else { const o = kind === 'curve' ? curve() : spiral(); way = [o]; ball = o[0]; goal = o[o.length - 1]; if (R() < .5) [ball, goal] = [goal, ball]; }
  ball = [...ball]; draw(); say({ k: 'new', n, kind, ball, goal, x: screenX + (outerWidth - innerWidth) / 2, y: screenY + outerHeight - innerHeight - (outerWidth - innerWidth) / 2 }); };
const say = (o) => fetch('/log', { method: 'POST', body: JSON.stringify(o) });
const far = ([x, y], [[a, b], [p, q]]) => { const l = (p - a) ** 2 + (q - b) ** 2, t = l ? Math.max(0, Math.min(1, ((x - a) * (p - a) + (y - b) * (q - b)) / l)) : 0; return Math.hypot(x - a - t * (p - a), y - b - t * (q - b)); };
const on = (q) => way.some((line) => line.slice(1).some((b, i) => far(q, [line[i], b]) <= wide / 2));
let last;
c.onpointerdown = (e) => { if (Math.hypot(e.offsetX - ball[0], e.offsetY - ball[1]) < 14) { held = true; last = [e.offsetX, e.offsetY]; c.setPointerCapture(e.pointerId); } };
c.onpointermove = (e) => { if (!held) return; for (const m of e.getCoalescedEvents()) { const q = [m.offsetX, m.offsetY]; for (let t = 0; t <= 1; t += .1) if (!on([last[0] + (q[0] - last[0]) * t, last[1] + (q[1] - last[1]) * t])) touched++; last = q; } ball = [e.offsetX, e.offsetY]; draw(); };
c.onpointerup = () => { if (!held) return; held = false; say({ k: 'end', n, kind, touched, home: Math.hypot(ball[0] - goal[0], ball[1] - goal[1]) < 16 }); };
onkeydown = (e) => { if (e.key === 'n') next(); }; setTimeout(next, 400);
</script>"""


def main() -> int:
    ask = argparse.ArgumentParser()
    ask.add_argument("--seed", default=uuid.uuid4().hex[:10])
    ask.add_argument("--count", type=int, default=18)
    a = ask.parse_args()
    told: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            body = PAGE.replace("SEED", json.dumps(a.seed), 1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            told.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

    def said(kind: str, n: int, seconds: float) -> dict | None:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            if found := next((x for x in list(told) if x["k"] == kind and x["n"] == n), None):
                return found
            time.sleep(0.03)
        return None

    wait_for_idle()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    profile, start = tempfile.mkdtemp(prefix="zerodive-chrome-"), win32.cursor()
    eyes, hands = Eyes(), Hands()
    only(hands, TITLE)
    browser = subprocess.Popen([BROWSER, f"--user-data-dir={profile}", "--no-first-run", "--disable-sync", "--no-default-browser-check",
                                "--force-device-scale-factor=1", "--window-size=1000,800", "--window-position=60,40", f"--app=http://127.0.0.1:{server.server_port}/"])
    good, home = {}, None
    try:
        end = time.perf_counter() + 20
        while not home and time.perf_counter() < end:
            time.sleep(0.2)
            home = next((x for x in win32.windows() if x.title == TITLE), None)
        if not home or not win32.activate(home.hwnd):
            raise SystemExit("the page did not open")
        runner = Runner(eyes, hands)
        for n in range(a.count):
            new = said("new", n, 5)
            if not new:
                raise SystemExit("the page did not answer")
            time.sleep(0.25)
            runner.look()
            ends = iter([new["ball"], new["goal"]])

            def place(_, scene=runner.eyes.scene()):
                q = next(ends)
                return round(new["x"] + q[0]), round(new["y"] + q[1]), None, scene
            runner._place = place            # what the model would name
            hands.arm()
            began = time.perf_counter()
            result = runner.do_follow(parse('follow "ball" -> "goal"'))
            took, out = time.perf_counter() - began, said("end", n, 1)
            ok = bool(out and out["home"] and not out["touched"])
            good.setdefault(new["kind"], []).append(ok)
            print(f"{n + 1:3} {new['kind']:7} {'yes' if ok else 'NO '} {took:5.1f} s" + ("" if ok else f"  {out or result.note}"), flush=True)
            hands.press("n")
    finally:
        hands.disarm()
        eyes.close()
        if home:
            win32.user32.PostMessageW(home.hwnd, 0x0010, 0, 0)
        try:
            browser.wait(5)
        except subprocess.TimeoutExpired:
            browser.terminate()
        server.shutdown()
        win32.user32.SetCursorPos(*start)
        time.sleep(0.5)
        shutil.rmtree(profile, ignore_errors=True)
    print(f"draw {a.seed}: {sum(map(sum, good.values()))} of {a.count} without touching a wall | " + ", ".join(f"{k} {sum(v)}/{len(v)}" for k, v in good.items()))
    return 0 if all(map(all, good.values())) else 1


if __name__ == "__main__":
    raise SystemExit(main())
