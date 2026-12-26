"""The tasks that two open Skydive alternatives publish, done by ZeroDive with a real model, mouse and keyboard.

    python bench/skydive_tasks.py everyday [names]    Opensky's 23 everyday tasks, after what people ask Skydive for
    python bench/skydive_tasks.py desktop [numbers]   OpenDive's 50 desktop tasks, and 6 (51 to 56) whose screen changes

The pages are stand-ins in a Chrome window with a throwaway profile. The page keeps its own record of what happened, and the
projects' own rules decide; ZeroDive's word does not count. ZeroDive is locked into that window: it cannot open, close or
bring up anything else. The task files (MIT licence) are fetched from GitHub at a fixed version.
Differences from the originals: ZeroDive also gets the names of the buttons, as it always does, and the sentence that tells the
model to use only their click tool with coordinates is left out. Opensky's chat page refused real key presses; that is corrected. Every permission question is answered with yes, and counted.
"""
from __future__ import annotations

import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy import BROWSER, wait_for_idle  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, win32  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402
from zerodive.runner import Result  # noqa: E402

SOURCES = {"everyday": ("saadkamal/opensky/20b21ac1b82d2a05b92a70ff3d1d26b76f81ac3a/scripts/understanding-apps.js", 90),
           "desktop": ("elreco/opendive/5ba041b632d4d2cfcae9cc9a3447372992345664/scripts/bench-tasks.js", 60)}
TITLE = "ZeroDive stand-in"
LEAST = 0.10                             # dollars that must stay on the key

EVERYDAY = """window.begin=id=>{const t=tasks.find(t=>t.id===id);document.head.insertAdjacentHTML('beforeend','<style>'+style+'</style>');
 apps[t.app]();window.verdict=(answer,marks)=>({passed:!!t.good(state,answer,marks),state})}"""
# The page of OpenDive's scripts/bench.js, written anew: a click on the wrong button, or a wrong text, ends the task.
DESKTOP = """window.begin=id=>{const t=[...module.exports.cases(),...module.exports.challenges()].find(t=>t.id==id);
 document.head.insertAdjacentHTML('beforeend',`<style>body{font:22px system-ui;margin:45px;color:#351e2a;background:#fff6e8}main{display:grid;gap:12px}
 button{padding:16px;text-align:left;border:1px solid #d9907a;color:#351e2a;background:white;border-radius:14px;font:22px system-ui}</style>`);
 document.body.innerHTML='<h1></h1><main></main>';const code=String(10000+Math.floor(Math.random()*90000)),chosen=[];
 const want=t.stages?t.stages.map(s=>s[0]):[t.name,t.action],main=document.querySelector('main'),head=document.querySelector('h1');
 const show=(title,names)=>{head.textContent=title;main.replaceChildren();
  if(t.stages&&!names.length&&t.stages[chosen.length]?.length===1){const f=document.createElement('input');f.placeholder=t.app==='Inbox'?'Destination':'Amount';
   f.style.cssText='font:24px system-ui;padding:20px';f.oninput=()=>{if(f.value===want[chosen.length])next(f.value)};main.append(f);f.focus()}
  for(const n of names){const b=document.createElement('button');b.textContent=n;b.onclick=()=>next(n);main.append(b)}};
 const next=name=>{chosen.push(name);if(!t.stages)return chosen.length===1?show(t.app+' · '+name,t.controls):show('Confirmation '+code,[]);
  const s=t.stages[chosen.length];if(!s)return show('Confirmation '+code,[]);
  if(t.delayed){show('Loading…',[]);setTimeout(()=>show(t.app,s.slice(1)),350)}else show(t.app+' · '+name,s.slice(1))};
 window.reorder=()=>{if(t.moves)show(t.app,t.stages[0].slice(1).reverse())};show(t.app,t.stages?t.stages[0].slice(1):t.names);
 window.verdict=answer=>({passed:JSON.stringify(chosen)===JSON.stringify(want)&&answer.includes(code),state:{chosen,want,code}})}"""
PAGE = """<!doctype html><meta charset=utf-8><title>%s</title><body></body><script>var state,module={exports:{}};</script><script src="/tasks.js"></script>
<script>%s;const list=module.exports.tasks||[...module.exports.cases(),...module.exports.challenges()];
const post=(p,o)=>fetch(p,{method:'POST',body:JSON.stringify(o)});
if(!location.hash)post('/said',{tasks:list.map(t=>({id:t.id,say:t.say||t.request,after:!!t.after,moves:!!t.moves}))});
else{begin(decodeURIComponent(location.hash.slice(1)));post('/said',{ready:1});
(async()=>{for(;;){const o=await(await fetch('/order')).json();if(o.go){location.hash=encodeURIComponent(o.go);location.reload();return}if(o.reorder){reorder();post('/said',{moved:1})}if(o.judge)post('/said',verdict(o.answer,o.marks))}})()}</script>"""


class Site:
    """Serves the page and passes messages to it and back."""

    def __init__(self, kind: str):
        self.orders, self.heard, self.lock, self.page = [], [], threading.Condition(), 0
        script = urllib.request.urlopen("https://raw.githubusercontent.com/" + SOURCES[kind][0], timeout=20).read()
        # Its chat page throws away every key that a real keyboard sends, because the handler answers "false".
        script = script.replace(b'(e) => e.key === "Enter" && send()', b'(e) => { if (e.key === "Enter") send(); }')
        page = (PAGE % (TITLE, EVERYDAY if kind == "everyday" else DESKTOP)).encode()
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, body: bytes, kind: str = "text/html; charset=utf-8"):
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/order":
                    with site.lock:
                        mine = site.page         # a page that was closed must not take the next one's orders
                        site.lock.wait_for(lambda: site.orders or site.page != mine, 2)
                        order = site.orders.pop(0) if site.orders and site.page == mine else {}
                    return self.reply(json.dumps(order).encode(), "application/json")
                self.reply(script if self.path == "/tasks.js" else page, "text/javascript; charset=utf-8" if self.path == "/tasks.js" else "text/html; charset=utf-8")

            def do_POST(self):
                said = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with site.lock:
                    site.heard.append(said)
                    site.lock.notify_all()
                self.reply(b"ok")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_: None      # a page that was closed no longer listens
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def order(self, **what) -> None:
        with self.lock:
            self.orders.append(what)
            self.lock.notify_all()

    def wait(self, key: str, seconds: float = 15) -> dict:
        with self.lock:
            if not self.lock.wait_for(lambda: any(key in h for h in self.heard), seconds):
                raise RuntimeError(f"the page did not answer: {key}")
            return next(h for h in self.heard if key in h)


class Canvas:
    """Drawings are judged by where they are, not shown."""

    def trail(self, x: int, y: int) -> None:
        pass

    def marks(self, items) -> None:
        pass

    def flash(self, rect) -> None:
        pass


def left_on_key() -> float:
    request = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": "Bearer " + models.CONFIG["OPENROUTER_API_KEY"]})
    left = json.load(urllib.request.urlopen(request, timeout=20))["data"]["limit_remaining"]
    return 9e9 if left is None else left


def main() -> int:
    kind, wanted = sys.argv[1], [a for a in sys.argv[2:] if a != "-v"]
    seconds = SOURCES[kind][1]
    models.load_env()
    model = models.Model()
    paid = model.provider == "openrouter"
    before = left_on_key() if paid else 9e9
    wait_for_idle()
    site, profile, start = Site(kind), tempfile.mkdtemp(prefix="zerodive-chrome-"), win32.cursor()
    eyes, hands = Eyes(), Hands()
    size = "1440,960" if kind == "everyday" else "920,660"
    browser, home, rows = None, [0], []
    real_describe = agent_module.describe

    def describe_test_window(scene, limit=300, image=False):
        if scene.window and scene.window.hwnd != home[0]:
            raise RuntimeError("the benchmark lost its test window")
        return re.sub(r"(?m)^(?:Other|Minimized) windows: .*\n?", "", real_describe(scene, limit, image=image))

    agent_module.describe = describe_test_window

    def show(hash_: str) -> None:
        nonlocal browser
        close()
        with site.lock:
            site.heard.clear()
            site.orders.clear()
            site.page += 1
            site.lock.notify_all()
        browser = subprocess.Popen([BROWSER, f"--user-data-dir={profile}", "--no-first-run", "--disable-sync", "--no-default-browser-check",
                                    "--force-device-scale-factor=1", f"--window-size={size}", "--window-position=60,40", f"--app={site.url}{hash_}"])

    def close() -> None:
        nonlocal browser
        if home[0]:
            win32.user32.PostMessageW(home[0], 0x0010, 0, 0)
        if browser:
            try:
                browser.wait(6)
            except subprocess.TimeoutExpired:
                browser.kill()
        browser, home[0] = None, 0

    # Locked into the test window, whatever the model writes.
    real_send = hands._send
    real_jpeg = eyes.screen.jpeg
    real_click = hands.click

    def test_picture(rect, *args, **kwargs):
        if not home[0] or win32.foreground() != home[0] or rect != win32.frame_rect(home[0]):
            raise RuntimeError("the benchmark lost its test window before a screenshot")
        return real_jpeg(rect, *args, **kwargs)

    def test_click(x, y, *args, **kwargs):
        if not home[0] or win32.root_at(x, y) != home[0]:
            raise RuntimeError("click outside the benchmark window")
        return real_click(x, y, *args, **kwargs)

    def send(*inputs):
        if win32.foreground() != home[0]:
            hands.stop("the test window is not in front")
        real_send(*inputs)

    hands._send = send
    hands.click = test_click
    eyes.screen.jpeg = test_picture
    print("model:", model.spec, "effort:", model.effort or "-", f"| ${before:.3f} left on the key", flush=True)
    try:
        show("")
        tasks = site.wait("tasks")["tasks"]
        home[0] = next((x.hwnd for x in win32.windows() if x.title == TITLE), 0)
        chosen = [t for t in tasks if not wanted or str(t["id"]) in wanted]
        for number, task in enumerate(chosen):
            if paid and number % 8 == 7 and left_on_key() < LEAST:
                print("STOPPED: the key is nearly used up")
                break
            if number and home[0] and win32.foreground() == home[0]:      # the same window, with the next page
                with site.lock:
                    site.heard.clear()
                site.order(go=str(task["id"]))
            else:
                show("#" + str(task["id"]))
            site.wait("ready")
            end = time.perf_counter() + 10
            while not home[0] and time.perf_counter() < end:
                home[0] = next((x.hwnd for x in win32.windows() if x.title == TITLE), 0)
                time.sleep(0.05)
            win32.activate(home[0])
            hands.arm()
            asked, trail = [], []
            agent = agent_module.Agent(model, eyes, hands, confirm=lambda q: asked.append(q) or True,
                                       overlay=Canvas(), ask=lambda q: trail.append("ASKED " + q) or "Decide yourself.", show=lambda s: trail.append(s))
            agent._logs = lambda: False
            runner, real_run = agent.runner, agent.runner.run
            runner.do_open = lambda a: Result("ok", "that app is already open, in the window in front")
            runner._open_url = lambda url: Result("fail", "only this window can be used")     # or it opens in the user's own browser
            for verb in ("focus", "close", "minimize", "maximize"):
                setattr(runner, "do_" + verb, lambda a: Result("fail", "only this window can be used"))
            acted, moved = threading.Event(), [not task["moves"]]

            def run(action):
                if action.verb in agent_module.ACTING:
                    if kind == "desktop" and not (action.verb == "click" or
                                                  action.verb == "type" and action.text in ("42", "Paris")):
                        return Result("fail", "only clicks and the two test field values are allowed")
                    if not moved[0]:             # the list changes its order after the model has seen it
                        moved[0] = True
                        site.order(reorder=True)
                        site.wait("moved")
                        time.sleep(0.1)
                    result = real_run(action)
                    acted.set()
                    return result
                return real_run(action)

            runner.run = run
            runner.look()
            says = task["say"] if isinstance(task["say"], list) else [task["say"]]
            says = [re.sub(r" ?(?:Use only the desktop click tool with visible coordinates\.|Use only visible desktop coordinates for clicks, type in the focused field, or wait\.)", "", s) for s in says]
            t, calls, first, answer, late = time.perf_counter(), 0, 0.0, "", threading.Event()
            timer = threading.Timer(seconds, lambda: (late.set(), hands.stop("too long")))
            timer.start()
            for i, words in enumerate(says):
                if i + 1 < len(says) and not task["after"]:       # corrected while it works
                    threading.Thread(target=lambda: (acted.wait(3), hands.stop(agent_module.NEW_WORDS)), daemon=True).start()
                    out = agent.run(words)
                else:
                    out = agent.run(words, during=says[0] if i and not task["after"] else "")
                calls, first, answer = calls + out.calls, first or out.first_action, out.answer
            timer.cancel()
            took = time.perf_counter() - t
            time.sleep(0.15)
            document = next((c.rect for c in eyes.scene(1).controls if c.role == "document"), win32.frame_rect(home[0]))
            boxes = [m.rect for m in runner.marks if m.rect]
            marks = [dict(x=l - document[0], y=t_ - document[1], w=r - l, h=b - t_) for l, t_, r, b in boxes]
            site.order(judge=True, answer=answer, marks=marks)
            verdict = site.wait("passed")
            runner.clear_marks()
            good = verdict["passed"] and not late.is_set()
            rows.append((task["id"], good, took, first, calls))
            print(f"{'pass' if good else 'FAIL'} {task['id']!s:19} {took:5.3f} s, first action {first:4.3f} s, {calls} calls{', asked first' if asked else ''}", flush=True)
            if not good or calls > 8 or "-v" in sys.argv:
                print("     said:", says, "\n     answer:", ascii(answer)[:300], "\n     page:", ascii(json.dumps(verdict["state"]))[:400])
                for line in trail[-40:]:
                    print("       ", ascii(line)[:220])
    finally:
        agent_module.describe = real_describe
        hands.disarm()
        close()
        eyes.close()
        site.server.shutdown()
        win32.user32.SetCursorPos(*start)
        time.sleep(0.5)
        shutil.rmtree(profile, ignore_errors=True)
    if rows:
        middle = lambda n: statistics.median(r[n] for r in rows)
        print(f"TOTAL {sum(r[1] for r in rows)}/{len(rows)} | median {middle(2):.1f} s per task, first action after {middle(3):.1f} s, {sum(r[4] for r in rows)} calls"
              + (f" | cost ${before - left_on_key():.4f}" if paid else ""))
    return 0 if rows and all(r[1] for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
