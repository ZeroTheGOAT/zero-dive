"""The whole loop on real windows, with a stand-in for the model: a local server that streams prepared
replies at a chosen speed. It tests ZeroDive, not any model's intelligence. No key, no internet.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import models, win32  # noqa: E402
from zerodive.agent import Agent  # noqa: E402

FIRST_WORD, WORDS_PER_S = 0.56, 400   # published figures for DeepSeek V4.1 Flash without thinking


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    replies: list[str] = []
    seen: list[dict] = []
    refuse_once = False

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append(body)
        if Fake.refuse_once:
            Fake.refuse_once = False
            msg = b"busy"
            self.send_response(503)
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return
        reply = Fake.replies.pop(0) if Fake.replies else "look\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        time.sleep(FIRST_WORD)
        try:
            for i in range(0, len(reply), 4):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": reply[i:i + 4]}}]}).encode() + b"\n\n")
                self.wfile.flush()
                time.sleep(1 / WORDS_PER_S)
            self.wfile.write(b'data: {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}\n\ndata: [DONE]\n\n')
        except OSError:
            pass  # ZeroDive hung up on purpose: a line failed


def main() -> int:
    from accuracy import BROWSER, Bench, events
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    models.CONFIG.update(ZERODIVE_BASE_URL=f"http://127.0.0.1:{server.server_port}", ZERODIVE_MODEL="custom:stand-in")
    bench = Bench()
    questions: list[str] = []
    instead: list = [False]          # how the user answers "may I?"

    def confirm(text):
        questions.append(text)
        return instead[0]

    agent = Agent(models.Model(), bench.eyes, bench.hands, confirm=confirm, ask=lambda q: "blue", show=lambda *_: None)
    start, results = win32.cursor(), []
    wanted = sys.argv[1:] or ["calculator", "form", "safety"]

    def case(name, task, replies, check):
        Fake.replies, Fake.seen = list(replies), []
        questions.clear()
        o = agent.run(task)
        try:
            good = bool(check(o))
        except Exception as e:  # noqa: BLE001
            good, o.answer = False, f"{o.answer} ({type(e).__name__}: {e})"
        results.append(good)
        print(f"{'pass' if good else 'FAIL'}  {name:44s} {o.status:8s} {o.seconds:5.2f} s, first action {o.first_action:4.2f} s, "
              f"{o.calls} calls, {o.actions} actions", flush=True)
        if not good:
            print("      answer:", ascii(o.answer)[:200])
            seen = agent.runner.seen
            print("      in front:", ascii(seen.window.title if seen and seen.window else None), len(seen.controls) if seen else 0,
                  "controls:", ascii([(c.role, c.name[:30]) for c in seen.controls[:12]]) if seen else "")
            for h in o.history[-6:]:
                print("      ", ascii(h)[:200])

    def last(field):
        return max((e for e in events if e.get("field") == field), key=lambda e: e["n"], default={}).get("value")

    try:
        if "calculator" in wanted:
            case("open an app without any model", "open calculator", [], lambda o: o.status == "done" and o.calls == 0)
            case("one reply, many actions, proven", "what is 47 times 12?", [
                'press escape\nclick button "Four"\nclick button "Seven"\nclick button "Multiply by"\nclick button "One"\nclick button "Two"\n'
                'click button "Equals"\nexpect "Display is 564"\ndone "564"\n'],
                lambda o: o.status == "done" and o.answer == "564" and o.calls == 1)
            case("false done is caught", "what is 5 plus 5?", [
                'press escape\nclick button "Five"\ndone "10"\n',
                'click button "Plus"\nclick button "Five"\nclick button "Equals"\nexpect "Display is 10"\ndone "10"\n'],
                lambda o: o.status == "done" and o.calls == 2 and "nothing had proven it" in str(Fake.seen[1]["messages"][1]["content"]))
            if "Calculator" in win32.title(win32.foreground()):
                win32.user32.PostMessageW(win32.foreground(), 0x0010, 0, 0)
                time.sleep(0.4)

        if "form" in wanted:
            bench.page("fields")
            case("fill in a form", "fill the form", [
                'type "Field 1" "Asha"\ntype "Field 3" "new text"\ntype "Field 4" "42"\nexpect "Field 3" = "new text"\ndone "filled"\n'],
                lambda o: o.status == "done" and (time.sleep(0.2) or (last(1), last(3), last(4)) == ("Asha", "new text", "42")))
            bench.close_page()
            agent.runner.browser = [BROWSER, f"--user-data-dir={bench.profile}", "--no-first-run", "--no-default-browser-check", "--disable-extensions"]
            url = f"http://127.0.0.1:{bench.server.server_port}/#fields"
            case("open a web page, then use it by name", "go to the page and fill field 2", [
                f'open "{url}"\ntype "Field 2" "from the web"\nexpect "Field 2" = "from the web"\ndone "ok"\n'],
                lambda o: o.status == "done" and o.calls == 1 and (time.sleep(0.2) or last(2) == "from the web"))
            case("recovers from a wrong name", "fill field 5", [
                'click "Fild five"\ntype "x"\ndone "ok"\n', 'type "Field 5" "yes"\nexpect "Field 5" = "yes"\ndone "ok"\n'],
                lambda o: o.status == "done" and o.calls == 2 and last(5) == "yes")
            case("asks when only the user knows", "put my favourite colour in field 7", [
                'ask "Which colour?"\n', 'type "Field 7" "blue"\nexpect "Field 7" = "blue"\ndone "ok"\n'],
                lambda o: o.status == "done" and "blue" in Fake.seen[1]["messages"][1]["content"] and last(7) == "blue")
            case("sends a picture only when asked", "look", ['look\n', 'done "I see fields"\n'],
                 lambda o: isinstance(Fake.seen[0]["messages"][1]["content"], str) and isinstance(Fake.seen[1]["messages"][1]["content"], list))
            case("provider busy: tries again", "check", ['done "fine"\n'], lambda o: o.status == "done" and len(Fake.seen) == 2) \
                if not setattr(Fake, "refuse_once", True) else None
            case("gives up honestly", "impossible", ['click "Nope"\n'] * 8, lambda o: o.status == "failed" and o.calls == 6)
            case("a model stuck on look does not loop", "impossible", ["look\n"] * 9, lambda o: o.status == "failed" and o.calls <= 7)

        if "safety" in wanted:
            bench.page("traps")
            before = len(events)
            case("asks before a risky button, takes no for an answer", "delete it", ['click "Delete everything"\ndone "deleted"\n'],
                 lambda o: o.status == "denied" and len(questions) == 1 and not any(e.get("hit") == "delete" for e in events[before:]))
            bench.page("typing")
            instead[0], before = "Don't reset, continue.", len(events)
            hit = lambda what: any(e.get("hit") == what for e in events[before:])
            case("asked for permission, told what to do instead", "go ahead", [
                'click "Reset"\ntype "nothing"\ndone "ok"\n', 'type "A small boat left the harbour at dawn."\nexpect "Finished"\ndone "Finished."\n'],
                lambda o: o.status == "done" and hit("typed") and not hit("reset") and len(questions) == 1
                and "reset, continue." in str(Fake.seen[1]["messages"][1]["content"]))
            case("does not ask twice for what was refused", "go ahead", [
                'click "Reset"\n', 'click "Reset"\n', 'done "I left it as it is."\n'],
                lambda o: o.status == "done" and not hit("reset") and len(questions) == 1)
            resets = lambda: sum(e.get("hit") == "reset" for e in events[before:])
            instead[0], before = "Don't ask for permission again. You can reset as many times as you want.", len(events)
            case("'don't ask again' as an answer: one question, more resets", "try to break the fastest time", [
                'click "Reset"\nwait 200\nhover "Typing test"\nclick "Reset"\n', 'look\n', 'hover "Typing test"\nclick "Reset"\n', 'done "ok"\n', 'done "ok"\n'],
                lambda o: (time.sleep(0.2) or resets() >= 2) and len(questions) == 1 and "without asking: reset" in str(Fake.seen[-1]["messages"][1]["content"]))
            agent.new_chat()
            instead[0], before = False, len(events)
            case("given in the request: no question", "you have my permission to click reset as often as you need", [
                'click "Reset"\n', 'done "ok"\n', 'done "ok"\n'], lambda o: (time.sleep(0.2) or resets() >= 1) and not questions)
            bench.page("traps")
            before = len(events)
            case("but it still asks before deleting", "go on, delete everything", ['click "Delete everything"\ndone "deleted"\n'],
                 lambda o: o.status == "denied" and len(questions) == 1 and not any(e.get("hit") == "delete" for e in events[before:]))
            agent.new_chat()
            instead[0] = False
            bench.page("traps")
            timer = threading.Timer(1.2, lambda: [win32.user32.keybd_event(0x1B, 0, flag, 0) for flag in (0, 2)])
            timer.start()
            case("Esc stops it at once", "wait", ['wait 9000\ndone "x"\n'], lambda o: o.status == "stopped" and o.seconds < 2.5)
    finally:
        bench.hands.disarm()
        bench.close_page()
        bench.eyes.close()
        win32.user32.SetCursorPos(*start)
        import shutil
        time.sleep(0.5)
        shutil.rmtree(bench.profile, ignore_errors=True)
    print(f"TOTAL {sum(results)}/{len(results)}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
