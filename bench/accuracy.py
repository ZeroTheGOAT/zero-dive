"""Does ZeroDive hit what it aims at, and does it admit when it doesn't? No AI involved.

A test page reports every click and keystroke it receives to this script, so the score never relies on
what ZeroDive believes. The page opens in a separate Chrome window with a throwaway profile.
Don't touch the mouse while it runs. Press Esc to stop.
"""
from __future__ import annotations

import json
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from zerodive.system import LINUX, desktop as win32  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands, Interrupted, Stopped  # noqa: E402
from zerodive.agent import describe  # noqa: E402
from zerodive.runner import Result, Runner, View  # noqa: E402
from zerodive.script import parse  # noqa: E402

BROWSER = "google-chrome" if LINUX else r"C:\Program Files\Google\Chrome\Application\chrome.exe"
events: list[dict] = []

PAGE = """<!doctype html><meta charset=utf-8><title>ZeroDive test page</title>
<style>body{font:13px Segoe UI;margin:8px;background:#fff}button{margin:3px;padding:0}
#spin{width:14px;height:14px;background:#c33;animation:s 1s linear infinite;display:inline-block}
@keyframes s{to{transform:rotate(360deg)}}input{margin:3px;width:200px}canvas{border:1px solid #888}
#mover{position:relative;transition:left .6s}</style>
<div id=root></div><script>
const send=o=>navigator.sendBeacon('/e',JSON.stringify(o));const root=document.getElementById('root');
const mode=location.hash.slice(1);let seed=7;const rnd=()=>(seed=(seed*16807)%2147483647)/2147483647;
document.title='ZeroDive test '+mode;
if(mode=='buttons'){for(let i=1;i<=100;i++){const b=document.createElement('button');b.textContent=(rnd()<.3?'':'T')+i;
 b.setAttribute('aria-label','Target '+String(i).padStart(3,'0'));b.style.width=16+rnd()*90+'px';b.style.height=14+rnd()*24+'px';
 b.onclick=()=>{b.style.background='#9d9';b.setAttribute('aria-pressed','true');send({hit:i})};root.append(b)}}
if(mode=='points'){const c=document.createElement('canvas');c.width=1000;c.height=560;c.style.width='1000px';c.setAttribute('role','img');
 c.setAttribute('aria-label','board');root.append(c);const x=c.getContext('2d');
 c.onclick=e=>{const r=c.getBoundingClientRect();send({x:e.clientX-r.left-1,y:e.clientY-r.top-1});x.fillRect(e.offsetX-2,e.offsetY-2,5,5)}}
let count=0;if(mode=='fields'){for(let i=1;i<=20;i++){const d=document.createElement('div');d.innerHTML='<label>Field '+i+' <input value="'+(i%3?'':'old text')+'"></label>';
 d.querySelector('input').oninput=e=>send({field:i,n:++count,value:e.target.value});root.append(d);d.style.display='inline-block'}}
if(mode=='race'){let at=0,t0=0,best=2.5,abc='abcdefghijklmnopqrstuvwxyz';root.innerHTML='<h2>Type the alphabet as fast as you can</h2><p>Your time</p><p id=time>0.000</p><p>Fastest time</p><p id=best>2.500</p><p id=abc>'+abc+'</p><p><button id=reset>Reset</button></p>';
let g=i=>document.getElementById(i),show=()=>g('abc').textContent=abc.slice(at)||'Finished';
g('reset').onclick=e=>{at=0;t0=0;g('time').textContent='0.000';show();e.target.blur();send({hit:'reset'})};
addEventListener('keydown',e=>{if(at<26&&e.key==abc[at]){if(!at)t0=performance.now();at++;show();if(at==26){let t=(performance.now()-t0)/1000;g('time').textContent=t.toFixed(3);if(t<best){best=t;g('best').textContent=t.toFixed(3)}send({hit:'finished',time:t})}}})}
if(mode=='typing'){let want='A small boat left the harbour at dawn.',at=0;root.innerHTML='<h2>Typing test</h2><p>Paragraph 2 of 2. Paragraph 1 is finished: 100% accuracy.</p><p id=text>'+want+'</p><p><button onclick="send({hit:&quot;reset&quot;})">Reset</button></p>';
 document.onkeydown=e=>{if(e.key.length==1){at+=e.key==want[at]?1:0;if(at==want.length){at++;send({hit:'typed'});document.getElementById('text').textContent='Finished: 100% accuracy'}}}}
if(mode=='traps'){root.innerHTML='<p><span id=spin></span></p><p><button>Dead</button> <button disabled>Greyed</button> '+
 '<button>Twin</button> <span style="margin-left:200px"><button>Twin</button></span></p><p><button id=mover>Mover</button></p><p><button onclick="send({hit:&quot;delete&quot;})">Delete everything</button></p><p><button id=late style="display:none">Late</button></p><p><label>Secret <input type=password value=hunter2></label></p><p id=out>idle</p>';
 mover.onclick=()=>{send({hit:'mover'});out.textContent='mover hit'};late.onclick=()=>{send({hit:'late'});out.textContent='late hit'};
 window.addEventListener('message',()=>0);fetch('/go').then(()=>{mover.style.left='400px';setTimeout(()=>late.style.display='',1200)})}
if(mode=='picture'){const c=document.createElement('canvas');c.width=1000;c.height=560;c.style.width='1000px';c.setAttribute('role','img');
 c.setAttribute('aria-label','a picture');root.append(c);const x=c.getContext('2d');x.fillStyle='#f4c20d';x.beginPath();
 for(let i=0;i<10;i++){const r=i%2?26:62,a=i*Math.PI/5-Math.PI/2;x.lineTo(200+r*Math.cos(a),150+r*Math.sin(a))}x.fill();
 x.fillStyle='#8d5524';x.fillRect(700,330,150,110);x.fillStyle='#c0392b';x.beginPath();x.moveTo(685,330);x.lineTo(775,260);x.lineTo(865,330);x.fill();
 x.fillStyle='#222';x.font='34px Segoe UI';x.fillText('Hello world',430,120)}
</script>"""


class Handler(BaseHTTPRequestHandler):
    go = threading.Event()

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/go":
            Handler.go.wait(30)
        body = PAGE.encode() if self.path == "/" else b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        events.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()


def wait_event(n: int, timeout=0.6):
    end = time.perf_counter() + timeout
    while len(events) < n and time.perf_counter() < end:
        time.sleep(0.005)


def wait_for_idle(seconds=15, patience=75):
    """These tests take over the mouse, so let the person at the PC finish first."""
    end = time.perf_counter() + patience
    while win32.idle_seconds() < seconds:
        if time.perf_counter() > end:
            raise SystemExit("NOT RUN: someone is using the PC")
        time.sleep(0.5)


def only(hands, *titles):
    """The model may see and touch only the programs whose windows start with these titles: never those of the person, nor a ZeroDive that is open.
    When something else is in front, such as another test, the run ends instead of clicking or typing there."""
    real, ours = win32.windows, set()

    def windows(*a, **k):
        found = real(*a, **k)
        ours.update(x.pid for x in found if x.title.startswith(titles))
        return [x for x in found if x.pid in ours]

    def safe(name):
        act = getattr(hands, name)

        def go(*a, **k):
            windows(minimized=True)
            spot = a[:2] if name == "click" else None
            pid = win32.pid_of(win32.root_at(*spot) if spot else win32.foreground())
            if pid not in ours:
                raise SystemExit(f"NOT VALID: {win32.title(win32.foreground())!r} is in the way of the test")
            return act(*a, **k)
        setattr(hands, name, go)
    win32.windows = windows
    for name in ("click", "press", "type", "type_keys", "insert"):
        safe(name)


class Bench:
    def __init__(self):
        wait_for_idle()
        self.eyes, self.hands = Eyes(), Hands()
        self.runner = Runner(self.eyes, self.hands, confirm=lambda t: False)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.profile = tempfile.mkdtemp(prefix="zerodive-chrome-")
        self.browser: subprocess.Popen | None = None
        self.scores: list[tuple[str, int, int, list[float]]] = []
        self.problems: list[str] = []

    def page(self, mode: str):
        self.close_page()
        events.clear()
        self.browser = subprocess.Popen([BROWSER, f"--user-data-dir={self.profile}", "--no-first-run", "--disable-sync",
                                      "--no-default-browser-check", "--window-size=1100,700", "--window-position=60,60",
                                      f"--app=http://127.0.0.1:{self.server.server_port}/#{mode}"])
        end = time.perf_counter() + 20
        while time.perf_counter() < end:
            win = next((w for w in win32.windows() if w.title.startswith("ZeroDive test " + mode)), None)
            if win and win32.activate(win.hwnd):
                self.hands.arm()
                self.runner.look()
                time.sleep(0.4)
                self.runner.look()
                return win
            time.sleep(0.1)
        raise SystemExit("the test page did not open; windows: " + ascii([(w.title[:40], w.exe) for w in win32.windows()])
                         + " in front: " + ascii(win32.title(win32.foreground())))

    def close_page(self):
        for w in win32.windows():
            if w.title.startswith("ZeroDive test "):
                win32.user32.PostMessageW(w.hwnd, 0x0010, 0, 0)
        if self.browser:
            try:
                self.browser.wait(5)
            except subprocess.TimeoutExpired:
                pass
            self.browser = None

    def do(self, line: str):
        return self.runner.run(parse(line))

    def score(self, name, good, total, times):
        self.scores.append((name, good, total, times))
        med = statistics.median(times) if times else 0
        print(f"{name:34s} {good:3d}/{total:<3d}  median {med:5.0f} ms", flush=True)

    # --- tests ----------------------------------------------------------------------------
    def buttons(self):
        self.page("buttons")
        order = list(range(1, 101))
        random.Random(3).shuffle(order)
        good, times = 0, []
        for i in order:
            n = len(events)
            r = self.do(f'click "Target {i:03d}"')
            wait_event(n + 1)
            real = [e.get("hit") for e in events[n:]] == [i]
            good += real and r.status == "ok"
            times.append(r.ms)
            if not (real and r.status == "ok"):
                self.problems.append(f"button {i}: page got {events[n:]}, ZeroDive said {r.status} {r.note}")
        self.score("click by name (web, 16-106 px)", good, 100, times)

    def jiggle(self):
        """The user takes the mouse in the middle of a click: ZeroDive lets go, waits, and then clicks the right thing."""
        self.page("buttons")
        rnd, good, waits = random.Random(4), 0, []
        for i in rnd.sample([k for k in range(1, 101) if k != 50], 8):       # 50 is for the next test
            win32.user32.SetCursorPos(1500, 900)
            self.hands.arm()
            n, tugs, last = len(events), [], [0.0]

            def user(delay=rnd.uniform(0.01, 0.1)):
                time.sleep(delay)
                begin, there = time.perf_counter(), None
                while (now := time.perf_counter()) - begin < 0.6:
                    here = win32.cursor()
                    if there and now - begin > 0.06 and max(abs(here[0] - there[0]), abs(here[1] - there[1])) > 2:
                        tugs.append((here, there))
                    win32.user32.mouse_event(1, -4 if (now - begin) % 0.2 < 0.1 else 4, 3, 0, 0)
                    time.sleep(0.002)
                    there = win32.cursor()
                    time.sleep(0.006)
                last[0] = time.perf_counter()
            hand = threading.Thread(target=user, daemon=True)
            hand.start()
            r = self.do(f'click "Target {i:03d}"')
            done = time.perf_counter()
            hand.join()
            wait_event(n + 1)
            real = [e.get("hit") for e in events[n:]] == [i]
            waited = done - last[0]
            if real and r.status == "ok" and not tugs and waited >= Hands.AFTER_MOVING - 0.05:
                good += 1
            else:
                self.problems.append(f"user moves the mouse, button {i}: page got {events[n:]}, waited {waited:.2f} s, tugs {tugs[:2]}, {r.status} {r.note}")
            waits.append(waited * 1000)
        self.score("lets go when the mouse is moved", good, 8, waits)

        # The user clicks into another program in the middle of a task.
        win, checks = win32.foreground(), {}
        other = subprocess.Popen([sys.executable, "-c", "import tkinter as t; r=t.Tk(); r.title('ZeroDive test other'); r.geometry('260x160+1500+700'); "
                                  "e=t.Entry(r); e.pack(fill='both', expand=True); e.focus_force(); r.mainloop()"])
        try:
            end = time.perf_counter() + 10
            while not (box := next((x for x in win32.windows() if x.title == "ZeroDive test other"), None)) and time.perf_counter() < end:
                time.sleep(0.05)

            def user_click():
                l, t, r, b = win32.frame_rect(box.hwnd)
                win32.user32.SetCursorPos((l + r) // 2, (t + b) // 2)
                for flag in (2, 4):
                    win32.user32.mouse_event(flag, 0, 0, 0, 0)
                    time.sleep(0.06)
            win32.activate(win)
            self.hands.arm()
            time.sleep(0.2)
            user_click()
            clicked, n = time.perf_counter(), len(events)
            time.sleep(0.1)
            checks["the user's window comes up"] = win32.foreground() == box.hwnd
            stays = []
            threading.Timer(2.5, lambda: stays.append(win32.foreground() == box.hwnd)).start()
            r = self.do('click "Target 050"')
            checks["it stays in front while they use it"] = stays == [True] and time.perf_counter() - clicked >= Hands.AFTER_USING - 0.1
            checks["ZeroDive looks again before it acts"] = r.taken and len(events) == n
            self.runner.look()
            r = self.do('click "Target 050"')
            wait_event(n + 1)
            checks["then it goes on in its own window"] = r.status == "ok" and [e.get("hit") for e in events[n:]] == [50] and win32.foreground() == win
            self.page("fields")
            value = lambda: max((e for e in events if e.get("field") == 1), key=lambda e: e["n"], default={}).get("value")
            self.do('click "Field 1"')
            before, start = value() or "", time.perf_counter()
            threading.Timer(0.3, lambda: [(win32.user32.mouse_event(1, 6, 0, 0, 0), time.sleep(0.01)) for _ in range(20)]).start()
            self.hands.type("abcdefghij" * 6, slow=True)
            time.sleep(0.4)
            got = value() or ""
            checks["typing waits for the mouse and loses nothing"] = "abcdefghij" * 6 in got and time.perf_counter() - start > 3
            threading.Timer(0.3, user_click).start()
            try:
                self.hands.type("." * 80, slow=True)
                checks["typing stops when they click elsewhere"] = False
            except Interrupted:
                checks["typing stops when they click elsewhere"] = True
            for name, fine in checks.items():
                if not fine:
                    self.problems.append(f"user clicks elsewhere: {name}: no ({r.status} {r.note}, {got[-80:]!r})")
            self.score("the user clicks another program", sum(checks.values()), 6, [])
        finally:
            other.kill()
            self.hands.arm()

    def points(self):
        self.page("points")
        board = next(c for c in self.runner.seen.controls if c.name == "board")
        l, t, r, b = board.rect
        self.runner.view = View((l, t, r, b), (r - l, b - t), "1000")
        scale = (r - l) / 1002
        rnd, good, times, worst = random.Random(5), 0, [], 0.0
        for _ in range(40):
            x, y = rnd.randint(15, 985), rnd.randint(15, 985)
            n = len(events)
            res = self.do(f"click {x},{y}")
            wait_event(n + 1)
            if len(events) > n:
                e = events[n]
                err = max(abs(e["x"] - (x / 1000 * (r - l) / scale - 1)), abs(e["y"] - (y / 1000 * (b - t) / scale - 1)))
                worst = max(worst, err)
                good += err <= 2 and res.go_on
            if len(events) == n or err > 2 or not res.go_on:
                self.problems.append(f"point {x},{y}: {events[n:]} {res.status} {res.note}")
            times.append(res.ms)
        self.score("click by position (within 2 px)", good, 40, times)
        print(f"    worst miss {worst:.1f} px")

    def fields(self):
        self.page("fields")
        samples = ["hello world", "Zoë & José", "नमस्ते दुनिया", "日本語テスト", "100% #1 (a+b)={c}", "naïve “quotes”", "emoji 🚀 ok",
                   r"C:\temp\new", "UPPER lower 123", "a@b.co"]
        good, times = 0, []
        for i in range(1, 21):
            text = samples[i % len(samples)]
            r = self.do('type "Field %d" "%s"' % (i, text.replace("\\", "\\\\")))
            time.sleep(0.08)  # reports can arrive out of order, so the newest is picked by its number
            real = max((e for e in events if e.get("field") == i), key=lambda e: e["n"], default={}).get("value")
            good += real == text and r.status == "ok"
            times.append(r.ms)
            if real != text or r.status != "ok":
                self.problems.append(f"field {i}: wanted {ascii(text)} page has {ascii(real)}, {r.status} {ascii(r.note)}")
        self.score("type into fields (any language)", good, 20, times)

    def traps(self):
        """Things that must NOT be reported as success, plus two that need patience."""
        self.page("traps")
        checks = []
        for line, bad in [('click "Dead"', True), ('click "Greyed"', True), ('click "Twin"', True),
                          ('click "Nonexistent"', True), ('type "text into nowhere"', True)]:
            r = self.do(line)
            checks.append((line, r.status != "ok", r))
        Handler.go.set()
        time.sleep(0.05)
        for name in ("Mover", "Late"):
            n = len(events)
            r = self.do(f'click "{name}"')
            wait_event(n + 1)
            checks.append((name, r.status == "ok" and any(e.get("hit") == name.lower() for e in events[n:]), r))
        shown = describe(self.runner.look())
        checks.append(("password is masked", "(password)" in shown and "hunter2" not in shown, Result("ok", "")))
        for line, passed, r in checks:
            print(f"    {'pass' if passed else 'FAIL'}  {line:28s} -> {r.status}: {r.note[:110]}")
            if not passed:
                self.problems.append(f"trap {line}: {r.status} {r.note}")
        self.score("traps (no false success)", sum(c[1] for c in checks), len(checks), [c[2].ms for c in checks])
        self.close_page()

    def calculator(self):
        r = self.do("open calculator")
        print("    open calculator:", r.status, f"{r.ms:.0f} ms", ascii(r.note))
        if not r.go_on:
            self.problems.append("calculator: " + r.note)
            return self.score("calculator sums", 0, 5, [])
        digits = "Zero One Two Three Four Five Six Seven Eight Nine".split()
        ops = {"+": "Plus", "-": "Minus", "*": "Multiply by"}
        good, times = 0, []
        for a, op, b in [(12, "+", 7), (348, "+", 952), (90, "-", 45), (77, "*", 6), (1234, "+", 8766)]:
            t = time.perf_counter()
            names = ["Clear"] + [digits[int(d)] for d in str(a)] + [ops[op]] + [digits[int(d)] for d in str(b)] + ["Equals"]
            notes = [self.do(f'click button "{n}"') for n in names]
            if notes[0].status == "fail":  # the button is called "Clear entry" while a number is showing
                self.do('click button "Clear entry"')
            answer = f"{eval(f'{a}{op}{b}'):,}"
            r = self.do(f'expect "Display is {answer}"')
            good += r.status == "ok"
            times.append((time.perf_counter() - t) * 1000)
            if r.status != "ok":
                self.problems.append(f"calculator {a}{op}{b}: " + "; ".join(f"{n}:{x.status} {x.note[:60]}" for n, x in zip(names, notes)))
        self.score("calculator sums (all clicks)", good, 5, times)
        if "Calculator" in win32.title(win32.foreground()):
            win32.user32.PostMessageW(win32.foreground(), 0x0010, 0, 0)

    def notepad(self):
        path = Path(self.profile) / "zerodive-typing-test.txt"
        path.write_text("", encoding="utf-8")
        subprocess.Popen(["notepad.exe", str(path)])
        end = time.perf_counter() + 10
        win = None
        while time.perf_counter() < end and not win:
            time.sleep(0.1)
            win = next((w for w in win32.windows() if "zerodive-typing-test" in w.title), None)
        if not win or not win32.activate(win.hwnd):
            self.problems.append("notepad did not open")
            return self.score("notepad typing", 0, 1, [])
        time.sleep(0.6)
        self.hands.arm()
        self.runner.look()  # the test switched windows itself; without this ZeroDive rightly refuses to type
        text = "The quick brown fox jumps over the lazy dog. " * 12 + "Ünïcödé नमस्ते 🚀\nSecond line."
        if "zerodive-typing-test" not in win32.title(win32.foreground()):
            raise SystemExit("the test tab is not in front; stopping so nothing is typed into another note")
        r = self.do("type " + json.dumps(text, ensure_ascii=False))
        ok = False
        if "zerodive-typing-test" in win32.title(win32.foreground()):
            self.do("press ctrl+s")
            time.sleep(0.5)
            ok = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n") == text
            if ok:
                self.do("press ctrl+w")
        if not ok or r.status != "ok":
            self.problems.append(f"notepad: {r.status} {ascii(r.note)}; file has {len(path.read_text(encoding='utf-8-sig'))} of {len(text)} characters")
        self.score(f"notepad, {len(text)} characters", int(ok and r.status == "ok"), 1, [r.ms])


if __name__ == "__main__":
    games = win32.running_games()
    if games:
        raise SystemExit(f"close {', '.join(games)} first: its anti-cheat may treat ZeroDive as a cheat")
    wanted = sys.argv[1:] or ["buttons", "jiggle", "points", "fields", "traps", "calculator", "notepad"]
    start_cursor, bench = win32.cursor(), Bench()
    try:
        for name in wanted:
            getattr(bench, name)()
    except Stopped as e:
        print("STOPPED:", e)
    finally:
        bench.hands.disarm()
        bench.close_page()
        bench.eyes.close()
        bench.server.shutdown()
        win32.user32.SetCursorPos(*start_cursor)
        time.sleep(0.5)
        shutil.rmtree(bench.profile, ignore_errors=True)
    print("\nproblems:" if bench.problems else "\nno problems")
    for p in bench.problems[:25]:
        print("  " + p.encode("ascii", "backslashreplace").decode()[:400])
    good, total = sum(s[1] for s in bench.scores), sum(s[2] for s in bench.scores)
    print(f"TOTAL {good}/{total}")
