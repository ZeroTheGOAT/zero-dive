"""Screen reader support: the real window, used with keys only, while another program listens the way Narrator does.

python bench/reader_test.py        It sends keys only to ZeroDive's own window, plays no sound and needs no key and no model.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LISTEN = """
import sys
sys.coinit_flags = 0       # the words arrive on threads of their own
import comtypes, comtypes.client
comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as uia
class Heard(comtypes.COMObject):
    _com_interfaces_ = [uia.IUIAutomationEventHandler]
    def HandleAutomationEvent(self, sender, event):
        if sender.CurrentProcessId == int(sys.argv[1]):
            live = sender.QueryInterface(uia.IUIAutomationElement4).CurrentLiveSetting
            print(ascii(sender.CurrentName if live == 2 else "not live"), flush=True)
me = comtypes.client.CreateObject(uia.CUIAutomation8, interface=uia.IUIAutomation5)
heard = Heard()
me.AddAutomationEventHandler(uia.UIA_LiveRegionChangedEventId, me.GetRootElement(), uia.TreeScope_Subtree, None, heard)
print("'listening'", flush=True)
sys.stdin.read()
"""


def main() -> int:
    from zerodive import app as app_module
    from zerodive import models, win32
    folder = Path(tempfile.mkdtemp(prefix="zerodive-reader-"))
    models.CONFIG.clear()
    models.ENV, models.SETTINGS, app_module.SETTINGS = folder / ".env", folder / "scale.json", folder / "window.json"
    app_module.SETTINGS.write_text('{"place": [420, 420], "speaker": false}')
    win32.hotkey = lambda *_a: None                # a ZeroDive that is open keeps its keys
    checks, heard = [], []
    app = app_module.App(None, "I need an AI model first. Right-click this bar, choose a provider and paste its key.", voice=False)
    panel = app.panel
    listener = subprocess.Popen([sys.executable, "-c", LISTEN, str(os.getpid())], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    threading.Thread(target=lambda: [heard.append(eval(x)) for x in listener.stdout], daemon=True).start()

    def check(name, good, extra=""):
        checks.append(bool(good))
        print("pass" if good else "FAIL", name, extra if not good else "", flush=True)

    def wait(test, seconds=4):
        end = time.perf_counter() + seconds
        while not test() and time.perf_counter() < end:
            time.sleep(0.03)
        return bool(test())

    def on_ui(action):
        done, got = threading.Event(), []
        app.ui.put(lambda: (got.append(action()), done.set()))
        done.wait(5)
        return got and got[0]

    def key(name, widget=None):
        """What was read out after this key."""
        n = len(heard)
        on_ui(lambda: (widget or app.root.focus_get() or app.card).event_generate(name))
        time.sleep(0.35)
        return " ".join(heard[n:])

    close = panel.close

    def closing():
        front = win32.foreground()
        if panel.shown and win32.pid_of(front) not in win32.OWN_PIDS:
            print(f"note  the settings closed because {win32.exe_of(win32.pid_of(front)) or 'no window'} came to the front; run the test again", flush=True)
        close()
    panel.close = closing

    def drive():
        try:
            app.ready.wait(15)
            check("another program can listen", wait(lambda: heard == ["listening"], 15), heard)
            on_ui(lambda: app._add("bad", "Something went wrong."))
            on_ui(app.panel.open)
            time.sleep(0.3)
            check("switched off, nothing is read and the arrow keys do nothing", not key("<Down>", app.card) and not panel.at and len(heard) == 1, heard)
            on_ui(app.panel.close)
            on_ui(app._call_keyboard)
            check("the key turns it on, and says so", wait(lambda: "Screen reader support is on" in heard[-1]) and app.agent.screen_reader, heard)
            check("that is remembered", json.loads(app_module.SETTINGS.read_text())["screen_reader"] is True)
            on_ui(app._call_keyboard)
            check("the key again goes to the typing bar", wait(lambda: "Type what you want" in heard[-1]) and win32.foreground() == app.hwnd, heard[-1])
            check("the arrow up reads the chat", "Something went wrong" in key("<Up>", app.entry))
            check("and what came before", "I need an AI model" in key("<Up>", app.entry))
            words = key("<Shift-F10>", app.entry)
            check("Shift+F10 opens the settings", panel.shown and words.startswith("Settings"), words)
            words = key("<Down>")
            check("the arrow keys read the settings", words.startswith("Provider, Choose, 1 of"), words)
            seen = [key("<Down>") for _ in range(len(panel.items) - 1)]
            check("each of them has words", all(" of " in x and not x.startswith(",") for x in seen), seen)
            check("the microphone and the voice are there", any(x.startswith("Microphone, Off") for x in seen) and any(x.startswith("Speak the answers, Off") for x in seen), seen)
            check("the last one is in view", panel.body.canvasy(0) + panel.view >= panel.body.bbox("quit")[3])
            panel.at["main"] = "subtitles"
            words = key("<Return>")
            check("Enter changes one, and says what it is now", not app.subtitles and "Subtitles when I ask something, Off" in words, words)
            panel.at["main"] = "provider"
            words = key("<Return>")
            check("Enter opens a page, and it is read out", panel.page == "providers" and words.startswith("Provider"), words)
            panel.at["providers"] = "p-groq"
            words = key("<Return>")
            check("a key can be pasted", panel.page == "key" and "Paste your API key" in words and "Groq" in words, words)
            words = key("<Down>")
            check("the page of the key has its buttons", words.startswith("Save, 1 of 2"), words)
            words = key("<Escape>")
            check("Escape goes back to where it was", panel.page == "providers" and "Groq, Add a key" in words, words)
            key("<Escape>")
            key("<Escape>")
            check("and out of the settings, back to the other program", not panel.shown and not app.typing and wait(lambda: win32.pid_of(win32.foreground()) not in win32.OWN_PIDS), win32.foreground())
            n, got = len(heard), []
            asking = threading.Thread(target=lambda: got.append(app._confirm('Can I install this?\nin "Terminal"\nwinget install vlc\n\nAllow it?')))
            asking.start()
            check("a question is read with all of the command", wait(lambda: any("winget install vlc" in x and "Yes or no" in x for x in heard[n:])), heard[n:])
            on_ui(app._call_keyboard)
            time.sleep(0.3)
            on_ui(lambda: app.entry.insert("end", "yes"))
            key("<Return>", app.entry)
            asking.join(4)
            check("and can be answered by typing", got == [True], got)
            on_ui(app.toggle_screen_reader)
            n = len(heard)
            on_ui(lambda: app._add("bad", "Another problem."))
            time.sleep(0.4)
            check("switched off again, it is quiet", len(heard) == n, heard[n:])
        except Exception as e:  # noqa: BLE001
            check(f"no error ({type(e).__name__}: {e})", False)
        finally:
            listener.stdin.close()
            app.ui.put(app.quit)

    threading.Thread(target=drive, daemon=True).start()
    app.root.mainloop()
    print(f"TOTAL {sum(checks)}/{len(checks)}")
    return 0 if len(checks) == 21 and all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
