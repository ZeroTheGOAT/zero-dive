"""The settings card, used with a real mouse and keyboard. A stand-in on this PC plays the providers; no key and no real model is used.

python bench/panel_test.py [folder for pictures of each page]
"""
import ctypes
import dataclasses
import json
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import app as app_module  # noqa: E402
from zerodive import models, win32  # noqa: E402
from zerodive.agent import Outcome  # noqa: E402
from zerodive.hands import Hands  # noqa: E402

asked: list[dict] = []
heard: list[bytes] = []
ROUTER = [
    {"id": "deepseek/deepseek-v4.1-flash-1214", "name": "DeepSeek: DeepSeek V4.1 Flash 1214", "created": 9, "pricing": {"prompt": "0.00000005", "completion": "0.00000018"},
     "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}, "reasoning": {"mandatory": False, "supported_efforts": ["max", "high", "low", "none"]}},
    {"id": "acme/always-thinks", "name": "Acme: Always Thinks", "created": 8, "pricing": {"prompt": "0", "completion": "0"},
     "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}, "reasoning": {"mandatory": True, "supported_efforts": ["high", "medium", "low", "none"]}},
    {"id": "acme/broken", "name": "Acme: Broken", "created": 7, "pricing": {"prompt": "0.000001", "completion": "0.000002"},
     "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}},
] + [{"id": f"acme/filler-{n}", "name": f"Acme: Filler {n}", "created": 0, "pricing": {"prompt": "0.000001", "completion": "0.000002"},
      "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}} for n in range(30)]


HEARERS = [{"id": f"acme/{name}", "name": f"Acme: {title}", "pricing": {"prompt": price, "completion": "0"}, "architecture": {"output_modalities": ["transcription"]}}
           for name, title, price in (("ear", "Good Ear", "0.0000666667"), ("poor", "Poor Ear", "0.0001"), ("deaf", "Deaf Ear", "0.0001"))]


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if "groq" in self.path and self.headers.get("Authorization") != "Bearer test-good-key":
            return self._send(401, b"{}")
        if "transcription" in self.path:
            return self._send(200, json.dumps({"data": HEARERS}).encode())
        self._send(200, json.dumps({"data": ROUTER if "openrouter" in self.path else [{"id": "quick-1"}, {"id": "whisper-9"}]}).encode())

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if "audio" in self.path:
            heard.append(raw)
            if b"poor" in raw:
                return self._send(402, b'{"error": {"message": "This request requires at least $0.50 in balance for audio."}}')
            return self._send(404, b'{"error": {"message": "No such ear"}}') if b"deaf" in raw else self._send(200, b'{"text": ""}')
        body = json.loads(raw)
        asked.append(body)
        if "broken" in body["model"]:
            return self._send(404, b'{"error": "no such model"}')
        if body.get("reasoning_effort") == "high":
            return self._send(400, b'{"error": "reasoning_effort is not supported"}')
        time.sleep(0.2)
        self._send(200, b'data: {"choices": [{"delta": {"content": "ready"}}]}\n\ndata: [DONE]\n\n', "text/event-stream")


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = Path(tempfile.mkdtemp(prefix="zerodive-panel-"))
    pictures = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    for name in models.PROVIDERS:
        if name != "custom":
            models.PROVIDERS[name] = dataclasses.replace(models.PROVIDERS[name], url=f"http://127.0.0.1:{server.server_port}/{name}")
    models.CONFIG.clear()
    models.CONFIG["OPENROUTER_API_KEY"] = "test-key"
    models.CONFIG["ZERODIVE_STT"] = "openrouter:acme/first-ear-2-5"
    models.ENV, models.SETTINGS, app_module.SETTINGS = folder / ".env", folder / "scale.json", folder / "window.json"
    models.ENV.write_text("# mine\nOPENROUTER_API_KEY=test-key\n")
    if pictures:
        app_module.hide_from_capture = lambda _h: None
    user, start, checks = win32.user32, win32.cursor(), []
    app_module.SETTINGS.write_text('{"place": [420, 420], "speaker": false}')      # not on top of a ZeroDive that the person has open
    app = app_module.App(models.Model("openrouter:deepseek/deepseek-v4.1-flash-1214"), voice=False)
    panel, user_hands = app.panel, Hands(watch_user=False)      # the user, not ZeroDive, uses the card

    def check(name, good, extra=""):
        checks.append(bool(good))
        print("pass" if good else "FAIL", name, extra if not good else "", flush=True)

    def press(x, y, right=False):
        user.SetCursorPos(round(x), round(y))
        time.sleep(0.12)
        user.mouse_event(8 if right else 2, 0, 0, 0, 0)
        time.sleep(0.04)
        user.mouse_event(16 if right else 4, 0, 0, 0, 0)
        time.sleep(0.3)

    def right_click():
        press(app.x + app.wide / 3, app.y + app.high / 2, right=True)

    def spot(tag, canvas=None):
        c = canvas or panel.body
        box = c.bbox(tag)
        return box and (c.winfo_rootx() + (box[0] + box[2]) / 2, c.winfo_rooty() + (box[1] + box[3]) / 2 - c.canvasy(0))

    def click(tag, canvas=None):
        press(*spot(tag, canvas))

    def words(canvas=None):
        c = canvas or panel.body
        return [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"]

    def wait(test, seconds=6):
        end = time.perf_counter() + seconds
        while not test() and time.perf_counter() < end:
            time.sleep(0.03)
        time.sleep(0.15)
        return bool(test())

    def picture(name):
        if pictures:
            from PIL import ImageGrab
            time.sleep(0.2)
            u = app.unit
            ImageGrab.grab((app.x - round(30 * u), app.y - round(10 * u), app.x + app.wide + round(30 * u), app.y + round(500 * u)), all_screens=True).save(pictures / f"{name}.png")

    def typing(text):
        user_hands._stop.clear()
        user_hands.type(text, slow=True)
        time.sleep(0.25)
    saved = lambda: json.loads(app_module.SETTINGS.read_text())["brain"]

    other = []

    def drive():
        try:
            app.ready.wait(15)
            right_click()
            check("a right-click opens the card", panel.shown and panel.page == "main")
            check("it shows provider, model and the efforts of this model",
                  wait(lambda: "High" in words()) and {"OpenRouter", "DeepSeek V4.1 Flash 1214", "Off", "Low", "High", "Max"} <= set(words()) and "Medium" not in words(), words())
            picture("1-main")
            asked.clear()
            click("level-low")
            check("an effort can be chosen", wait(lambda: app.model.effort == "low" and not panel.trying) and saved()["effort"] == "low")
            check("and is what the model is told", asked and asked[0]["reasoning"] == {"effort": "low"} and asked[0]["max_tokens"] > 4000, asked[:1])
            check("the agent uses it", wait(lambda: app.agent.model is app.model))
            picture("2-low")
            click("model")
            check("the list of models", panel.page == "models" and wait(lambda: spot("m-0")) and any("$0.05 in" in x for x in words()), words()[:6])
            picture("3-models")
            top = panel.body.canvasy(0)
            user.mouse_event(0x0800, 0, 0, ctypes.c_uint(-360).value, 0)
            time.sleep(0.3)
            check("the wheel scrolls it", panel.body.canvasy(0) > top)
            typing("always")
            check("typing searches it", [x for x in words() if x.startswith("A")] == ["Always Thinks"], words())
            picture("4-search")
            click("m-0")
            check("a model can be chosen", wait(lambda: app.model.name == "acme/always-thinks" and not panel.trying) and saved()["model"] == "openrouter:acme/always-thinks")
            check("one that always thinks has no Off", not panel.body.find_withtag("level-none") and "Medium" in words() and not app.model.vision, words())
            click("model")
            typing("broken")
            click("m-0")
            check("a model that fails is not used", wait(lambda: any("did not work" in x for x in words())) and app.model.name == "acme/always-thinks", words())
            picture("5-failed")
            click("provider")
            check("the providers", panel.page == "providers" and {"DeepSeek", "Groq", "Ollama", "Key saved", "Add a key"} <= set(words()), words())
            picture("6-providers")
            click("p-groq")
            check("one without a key asks for it, hidden", panel.page == "key" and panel.field.cget("show") == "\u2022")
            typing("test-bad-key")
            picture("7-key")
            click("save")
            check("a wrong key is refused", wait(lambda: any("did not accept the key" in x for x in words())) and panel.page == "key", words())
            typing("test-good-key\n")
            check("a good one opens the list, without speech models", wait(lambda: panel.page == "models" and "quick-1" in words()) and "whisper-9" not in words(), words())
            env = models.ENV.read_text().splitlines()
            check("the key is in .env, and the rest of the file is untouched", env == ["# mine", "OPENROUTER_API_KEY=test-key", "GROQ_API_KEY=test-good-key"], len(env))
            check("the key is not in the window's settings", "test-good-key" not in app_module.SETTINGS.read_text())
            click("m-0")
            check("the provider can be changed", wait(lambda: app.model.provider == "groq" and not panel.trying, 10))
            click("level-high")
            check("an effort the model refuses changes nothing, and is said", wait(lambda: any("does not accept" in x for x in words()), 10)
                  and app.model.effort != "high" and "High" not in words(), words())
            check("who writes down speech is shown", {"Transcription", "First Ear 2.5"} <= set(words()), words())
            click("ears-model")
            check("the list of transcription models", panel.page == "models" and wait(lambda: spot("m-0")) and {"Good Ear", "$0.24 per hour of speech"} <= set(words()), words())
            picture("8-ears")
            typing("good")
            click("m-0")
            check("one can be chosen, and is asked first", wait(lambda: app.hearing() == "openrouter:acme/ear" and not panel.trying) and app.ear.careful.model == "acme/ear" and len(heard) == 1, words())
            check("the choice is saved, and the microphone stays off", json.loads(app_module.SETTINGS.read_text())["ears"]["title"] == "Good Ear" and not app.ear.on)
            picture("9-ear-chosen")
            click("ears-model")
            typing("deaf")
            click("m-0")
            check("one that fails is not used", wait(lambda: any("No such ear" in x for x in words())) and app.hearing() == "openrouter:acme/ear", words())
            click("ears-model")
            typing("poor")
            click("m-0")
            check("too little credit is said", wait(lambda: any("at least $0.50" in x for x in words())) and app.hearing() == "openrouter:acme/poor", words())
            picture("10-credit")
            click("ears-provider")
            check("only providers that write down speech", {"OpenRouter", "Mistral", "OpenAI", "Groq"} <= set(words()) and "DeepSeek" not in words(), words())
            picture("11-ear-providers")
            click("p-mistral")
            check("Mistral asks for a key", panel.page == "key" and "Mistral" in words(panel.head))
            user_hands.press("esc")
            time.sleep(0.3)
            check("back leads to those providers", panel.page == "providers" and "DeepSeek" not in words())
            check("this PC can do it without a key", {"This PC", "No key needed"} <= set(words()), words())
            click("p-pc")          # downloads the model when it is not here yet
            check("and is used once it is ready", wait(lambda: app.hearing() == models.PC_EARS and not panel.trying, 60)
                  and app.ear.careful.provider == "pc" and {"This PC", "Moonshine Tiny"} <= set(words()), words())
            picture("12-this-pc")
            time.sleep(0.3)
            check("Heart is the voice", "Heart" in words(), words())
            click("voice")
            check("the voices", panel.page == "voices" and {"Heart", "Emma", "Built-in"} <= set(words()), words())
            picture("13-voices")
            click("v-bf_emma")     # downloads the voices when they are not here yet
            check("another voice can be chosen", wait(lambda: app.voice == "bf_emma" and not panel.trying, 150) and json.loads(app_module.SETTINGS.read_text())["voice"] == "bf_emma", words())
            click("v-system")
            check("and the built-in one", wait(lambda: app.voice == "system" and app.mouth.voice == "system" and not panel.trying))
            click("back", panel.head)
            check("back leads to the settings", panel.page == "main" and "Built-in" in words(), words())
            click("mic")
            check("the microphone's time", panel.page == "mic" and {"After 3 minutes", "After 5 minutes", "Never"} <= set(words()), words())
            picture("14-mic")
            click("mic-0")
            check("Never can be chosen, and is remembered", panel.page == "main" and app.mic_minutes == 0 and "Never" in words()
                  and json.loads(app_module.SETTINGS.read_text())["mic_minutes"] == 0, words())
            picture("15-main")
            click("subtitles")
            check("the old settings are there", not app.subtitles and "New chat" in words())
            click("chat")
            check("Show the chat closes the card and opens the chat", app.opened and not panel.shown)
            app.ui.put(app.toggle_chat)
            right_click()
            typing("")
            user_hands.press("esc")
            time.sleep(0.3)
            check("Esc closes it", not panel.shown)
            l, t, r, b = win32.monitor_rect(app.x, app.y)
            app.ui.put(lambda: app._go_home((app.x, b - 120)))
            time.sleep(0.3)
            right_click()
            check("with the bar at the bottom, the card opens above it", panel.shown and app.card_top + app.card_high <= app.y and app.card_top >= t)
            check("and works there", (click("model"), panel.page == "models")[1])
            app.ui.put(app._go_home)
            time.sleep(0.3)
            code = f"import tkinter as t; r=t.Tk(); r.title('ZeroDive test other'); r.geometry('700x640+{max(0, app.x - 150)}+{app.y}'); r.after(200, r.focus_force); r.mainloop()"
            other.append(subprocess.Popen([sys.executable, "-c", "import ctypes; ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)); " + code]))
            wait(lambda: any(w.title == "ZeroDive test other" for w in win32.windows()), 10)
            win32.activate(next(w.hwnd for w in win32.windows() if w.title == "ZeroDive test other"))
            app.ui.put(app._stack)
            time.sleep(0.5)
            if not panel.shown:
                right_click()
            hands, worked = app.agent.hands, []

            def task(*_a, **_k):
                """Like the agent: it only acts when the user has let go."""
                hands.arm()
                try:
                    for n in range(40):
                        hands.give_way()
                        worked.append(time.perf_counter())
                        hands.sleep(0.05)
                    return Outcome("done", "It is 564.")
                except Exception as e:  # noqa: BLE001
                    return Outcome("stopped", str(e))
                finally:
                    hands.disarm()
            app.ui.put(app.toggle_subtitles)         # on again, so that the answer shows
            app.agent.run, n = task, len(app.results)
            app.ui.put(lambda: app.submit("What is 47 times 12?"))
            time.sleep(0.8)
            check("a new task does not close it, and waits", panel.shown and app.busy and not worked)
            press(app.x - 60, app.y + 300)       # a click in the other window
            check("a click elsewhere closes it, and the task goes on", not panel.shown and wait(lambda: worked, 8))
            right_click()
            seen = len(worked)
            check("a right-click opens it during a task", app.busy and panel.shown and "Transcription" in words(), words())
            picture("13-during-a-task")
            click("ears-provider")
            check("and it can be used", panel.page == "providers" and "This PC" in words(), words())
            time.sleep(1.2)
            check("the task stands still meanwhile", len(worked) == seen and app.busy, f"{seen} -> {len(worked)}")
            for _ in range(2):           # Esc from the user: back, then close
                user.keybd_event(0x1B, 0, 0, 0)
                time.sleep(0.4)
                user.keybd_event(0x1B, 0, 2, 0)
                time.sleep(0.3)
            check("Esc closes it without stopping the task", not panel.shown and app.busy and not hands.stopped)
            check("the program in front has the keyboard again", win32.pid_of(win32.foreground()) not in win32.OWN_PIDS)
            check("and the task is finished", wait(lambda: len(app.results) > n, 12) and app.results[-1].status == "done", app.results[-1:])
            check("the answer is shown", wait(lambda: app.card_high > 0))
            right_click()
            check("a right-click opens it over an answer", panel.shown and "Transcription" in words())
            right_click()
            x, y = app.card.winfo_rootx() + 60, app.card.winfo_rooty() + 14
            check("the answer comes back after it", not panel.shown and app.card_high > 0)
            press(x, y, right=True)
            check("a right-click on the answer opens it too", panel.shown)
            right_click()
            got = []
            asking = threading.Thread(target=lambda: got.append(app._confirm('ZeroDive wants to click "Send"\nin "Mail"\n\nAllow it?')))
            asking.start()
            time.sleep(0.5)
            right_click()
            left = app.permit_until - time.perf_counter()
            time.sleep(1)
            check("it opens over a question, whose time stands still", panel.shown and app.waiting == "confirm" and abs(app.permit_until - time.perf_counter() - left) < 0.3)
            right_click()
            check("the question comes back", not panel.shown and app.permit.winfo_ismapped() and not got)
            click("button1", app.permit)
            asking.join(3)
            check("and can be answered", got == [True], got)
            models.CHOICE.clear()
            models.load_choice(app_module.SETTINGS)
            again = models.Model()
            check("the choice is still there after a restart", (again.spec, again.effort) == (app.model.spec, app.model.effort) and again.provider == "groq")
        finally:
            user.mouse_event(4, 0, 0, 0, 0)
            for x in other:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(x.pid)], capture_output=True)
            app.ui.put(app.quit)

    driver = threading.Thread(target=drive, daemon=True)
    driver.start()
    app.root.mainloop()
    driver.join(5)
    user.SetCursorPos(*start)
    print(f"TOTAL {sum(checks)}/{len(checks)}")
    return 0 if len(checks) == 58 and all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
