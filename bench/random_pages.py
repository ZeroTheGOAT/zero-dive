"""SwoopDive's random test: 30 small web pages, drawn from a seed, done by ZeroDive with a real model, mouse and keyboard.

    python bench/random_pages.py                          all 30 pages, a new draw
    python bench/random_pages.py --seed abc               the same draw again
    python bench/random_pages.py --only snake,sliders     only these pages, each once
    python bench/random_pages.py --minutes 5 --log run.jsonl

The pages (MIT licence) come from github.com/faysaliteng/swoopdive at a fixed version, unchanged. They judge themselves: solved, out of
time, and every click on a wrong thing. ZeroDive gets the one sentence that the test gives to every program. When it stops before the
end it is started again with the same sentence, and that is counted.
Differences from the original: the pages open in a Chrome window with a throwaway profile, and ZeroDive is locked into that window.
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
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from accuracy import BROWSER, only, wait_for_idle  # noqa: E402
from skydive_tasks import Canvas, left_on_key  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, win32  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402
from zerodive.runner import Result  # noqa: E402

SOURCE = "https://raw.githubusercontent.com/faysaliteng/swoopdive/1fc1a7a537a51639374b17b6395e2862d08b1a38/bench/pages/"
FILES = ("start.html", "draw.html", "end.html", "common.js", "front.js")
TITLE = "Test row"
TASK = ('In the browser window "Test row", click Start and then do what each page asks, one page after the other, as fast as you can, '
        "until it says All finished. Use only that window.")
LEAST = 0.60                             # dollars that must stay on the key: some transcription services want that much


class Pages:
    def __init__(self):
        self.told: list[dict] = []
        self.over = threading.Event()
        files = {name: urllib.request.urlopen(SOURCE + name, timeout=20).read() for name in FILES}
        pages = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                body = files.get(urlsplit(self.path).path.lstrip("/"))
                self.send_response(200 if body else 204)
                if body:
                    self.send_header("Content-Type", "text/javascript" if ".js" in self.path else "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_POST(self):
                said = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                pages.told.extend(said)
                self.send_response(204)
                self.end_headers()
                if any(x["k"] == "all" for x in said):
                    pages.over.set()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    @property
    def now(self) -> str:
        return next((x["task"] for x in reversed(self.told) if x["k"] == "task"), "start")

    def results(self) -> list[dict]:
        return [dict(page=x["task"], level=x["level"], solved=x["how"] == "done", seconds=round(x["ms"] / 1000, 1), wrong=x["bad"])
                for x in list(self.told) if x["k"] == "over"]


def main() -> int:
    ask = argparse.ArgumentParser()
    ask.add_argument("--seed", default=uuid.uuid4().hex[:10])
    ask.add_argument("--only", default="")
    ask.add_argument("--count", type=int, default=0)
    ask.add_argument("--minutes", type=float, default=25)
    ask.add_argument("--log", default="")
    ask.add_argument("--model", default="")
    a = ask.parse_args()
    count = a.count or (len(a.only.split(",")) if a.only else 30)
    models.load_env()
    model = models.Model(a.model)
    paid = model.provider == "openrouter"
    before = left_on_key() if paid else 9e9
    if before < LEAST:
        raise SystemExit(f"NOT RUN: only ${before:.2f} left on the key")
    wait_for_idle()
    pages, profile, start = Pages(), tempfile.mkdtemp(prefix="zerodive-chrome-"), win32.cursor()
    eyes, hands = Eyes(), Hands()
    only(hands, TITLE)
    print(f"model: {model.spec} {model.effort} | draw {a.seed}, {count} pages | ${before:.2f} left on the key", flush=True)
    query = urlencode({"run": "bench", "seed": a.seed, "count": count, "level": "mix", **({"only": a.only} if a.only else {})})
    browser = subprocess.Popen([BROWSER, f"--user-data-dir={profile}", "--no-first-run", "--disable-sync", "--no-default-browser-check",
                                "--force-device-scale-factor=1", "--window-size=1000,800", "--window-position=60,40", f"--app={pages.url}start.html?{query}"])
    log = open(a.log, "w", encoding="utf-8") if a.log else None
    began, starts, calls, tokens, home, stopping = time.perf_counter(), 0, 0, [0, 0], None, ""

    def note(**what) -> None:
        if log:
            log.write(json.dumps({"s": round(time.perf_counter() - began, 2), "page": pages.now, **what}, ensure_ascii=False) + "\n")
            log.flush()

    try:
        end = time.perf_counter() + 30
        while not home and time.perf_counter() < end:
            time.sleep(0.2)
            home = next((x for x in win32.windows() if x.title == TITLE), None)
        if not home or not win32.activate(home.hwnd):
            raise SystemExit("the test did not open")
        agent = agent_module.Agent(model, eyes, hands, confirm=lambda q: True, overlay=Canvas(), ask=lambda q: "Decide yourself.", show=lambda s: None)
        agent._logs = lambda: False
        agent._write = lambda **what: note(**what)
        for verb in ("open", "focus", "close", "minimize", "maximize"):
            setattr(agent.runner, "do_" + verb, lambda _: Result("fail", "only this window can be used"))
        began = time.perf_counter()

        def finish() -> None:
            nonlocal stopping
            while time.perf_counter() - began < a.minutes * 60:
                if not win32.user32.IsWindow(home.hwnd):     # else it would go on with the windows of the person at the PC
                    stopping = "the test window was closed"
                    hands.stop(stopping)
                    return
                if pages.over.wait(0.5):
                    time.sleep(6)            # to say that it is done
                    hands.stop("the test is over")
                    return
            stopping = "the time was up"
            hands.stop(stopping)
        threading.Thread(target=finish, daemon=True).start()
        while not pages.over.is_set() and not stopping and starts < 30:
            starts += 1
            if starts > 1:
                if paid and left_on_key() < LEAST:
                    stopping = "the key is nearly used up"
                    break
                win32.activate(home.hwnd)
            out = agent.run(TASK)
            calls, tokens = calls + out.calls, [tokens[0] + out.tokens[0], tokens[1] + out.tokens[1]]
            note(ended=out.status, answer=out.answer)
            if "Esc" in out.answer:
                stopping = out.answer
    finally:
        hands.disarm()
        eyes.close()
        if home:
            win32.user32.PostMessageW(home.hwnd, 0x0010, 0, 0)
        try:
            browser.wait(5)
        except subprocess.TimeoutExpired:
            browser.terminate()
        pages.server.shutdown()
        win32.user32.SetCursorPos(*start)
        if log:
            log.close()
        time.sleep(0.5)
        shutil.rmtree(profile, ignore_errors=True)
    rows = pages.results()
    for n, x in enumerate(rows, 1):
        print(f"{n:3} level {x['level']}  {x['page']:18} {'yes' if x['solved'] else 'NO '} {x['seconds']:6.1f} s" + (f"  {x['wrong']} wrong" if x["wrong"] else ""))
    solved = sum(x["solved"] for x in rows)
    print(f"TOTAL {solved} of {count} solved, came to {len(rows)} | {sum(x['seconds'] for x in rows):.1f} s on the pages, {sum(x['wrong'] for x in rows)} wrong, "
          f"started {starts} times | {calls} calls, {tokens[0]} + {tokens[1]} tokens" + (f", ${before - left_on_key():.3f}" if paid else "") + (f" | {stopping}" if stopping else ""))
    return 0 if solved == count else 1


if __name__ == "__main__":
    raise SystemExit(main())
