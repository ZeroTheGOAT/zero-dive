"""Things that come up by themselves, and undo, with the real mouse on an own test window. With "model", also with the real model.

Titles of other windows are left out of what the model sees.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy import only, wait_for_idle  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, win32  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402
from zerodive.runner import CONSOLES, Runner  # noqa: E402
from zerodive.script import parse  # noqa: E402

FORM = r"""
param($title, $kind)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$f = New-Object System.Windows.Forms.Form
$f.Text = $title; $f.StartPosition = 'Manual'; $f.Location = '260,160'; $f.Size = '760,620'
function Add($type, $text, $x, $y, $w, $h) {
  $c = New-Object "System.Windows.Forms.$type"; $c.Text = $text; if ($type -ne 'Label') { $c.AccessibleName = $text }
  $c.SetBounds($x, $y, $w, $h); $f.Controls.Add($c); $c
}
$null = Add Label 'Name' 20 24 80 24
$name = Add TextBox 'Name' 110 20 300 28; $name.Text = 'Ann'
$notes = Add TextBox 'Notes' 110 70 560 200; $notes.Multiline = $true; $notes.Text = 'First line.'
$news = Add CheckBox 'Newsletter' 110 290 200 28
$note = Add Label 'Ready' 110 480 560 28
$n = 0
foreach ($t in 'Red','Green','Blue','Small','Large') { $null = Add Button $t (110 + 100 * $n) 340 90 32; $n++ }
$save = Add Button 'Save order' 110 400 140 36
$check = Add Button 'Check order' 270 400 140 36
$slow = Add Button 'Start upload' 430 400 140 36
$save.Add_Click({
  if ($kind -eq 'error' -and $name.Text -notmatch '\d') {
    [void][System.Windows.Forms.MessageBox]::Show('This name is already taken. Put a number after it, such as Name 2.', 'Could not save', 'OK', 'Error')
  } else { $note.Text = 'Order saved for ' + $name.Text }
})
$check.Add_Click({ $note.Text = 'Email address is required' })
$timer = New-Object System.Windows.Forms.Timer
$timer.Add_Tick({ $timer.Stop(); [void][System.Windows.Forms.MessageBox]::Show('A new version is available. Update now?', 'Update', 'YesNo'); $done.Start() })
$done = New-Object System.Windows.Forms.Timer; $done.Interval = 2500; $done.Add_Tick({ $done.Stop(); $note.Text = 'Upload finished' })
$slow.Add_Click({ $timer.Interval = 1500; $timer.Start() })
if ($kind -eq 'typing') { $notes.Add_TextChanged({ if ($notes.Text.Length -gt 40 -and -not $script:told) { $script:told = $true; $timer.Interval = 10; $timer.Start() } }) }
$f.Add_Shown({ $f.Activate() })
[void]$f.ShowDialog()
"""


def main() -> int:
    CONSOLES.discard("powershell.exe")       # it only shows our test window here; typing into it runs nothing
    folder = Path(tempfile.mkdtemp(prefix="zerodive-watch-"))
    script = folder / "form.ps1"
    script.write_text(FORM, "utf-8")
    kids, results = [], []
    wait_for_idle()
    start, eyes, hands = win32.cursor(), Eyes(), Hands()
    only(hands, "Test form ")

    def form(title, kind="plain"):
        kids.append(subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), title, kind], creationflags=0x08000000))
        end = time.time() + 15
        while not (win := next((w for w in win32.windows() if w.title == title), None)) and time.time() < end:
            time.sleep(0.05)
        win32.activate(win.hwnd)
        time.sleep(0.4)
        return win

    def check(name, good, extra=""):
        results.append(bool(good))
        print("pass" if good else "FAIL", name, "" if good and "-v" not in sys.argv else extra, flush=True)

    def close(kid):
        if kid.poll() is None:
            kid.kill()
            kid.wait(5)

    control = lambda name, role: next((c for c in eyes.scene(1.0).controls if c.name == name and c.role == role), None)
    try:
        if "model" not in sys.argv:
            runner = Runner(eyes, hands, confirm=lambda q: False)
            hands.arm()

            def do(line, new=True):
                if new:
                    runner.steps.next_request()
                    runner.watch.start()
                    runner.look()
                return runner.run(parse(line))
            win = form("Test form A")
            r = do('type edit "Name" "Sam"'); u = do("undo")
            check("a field gets its old text back", r.status == "ok" and u.status == "ok" and control("Name", "edit").value == "Ann", (r.note, u.note))
            do('click edit "Notes"'); do("press ctrl+end", False)
            r = do('type " Second line."'); mid = control("Notes", "edit").value; u = do("undo")
            check("text in a larger field is taken back", "Second" in mid and u.status == "ok" and control("Notes", "edit").value == "First line.", (r.note, mid, u.note))
            r = do('click "Newsletter"'); on = control("Newsletter", "checkbox").state; u = do("undo")
            check("a tick is taken back", on == "on" and u.status == "ok" and control("Newsletter", "checkbox").state == "off", (r.note, on, u.note))
            r = do('minimize "Test form A"'); small = win32.minimized(win.hwnd); u = do("undo")
            check("minimize is taken back", small and u.status == "ok" and win32.foreground() == win.hwnd, (r.note, u.note))
            r = do('maximize "Test form A"'); big = win32.maximized(win.hwnd); u = do("undo"); time.sleep(0.4)
            check("maximize is taken back", big and u.status == "ok" and win32.frame_rect(win.hwnd) == win.rect, (r.note, u.note))
            r = do('click "Red"'); u = do("undo")
            check("a click on some button is left to the model", u.status == "fail" and u.look and 'click "Red"' in u.note, (r.note, u.note))
            do('click "Check order"'); up = runner.watch.check(parse('done "Checked."'))
            check("a message inside the window is noticed", "Email address is required" in up, up)
            do('click "Start upload"'); began = time.perf_counter()
            r = do('wait "Upload finished" 60', False); took = time.perf_counter() - began
            check("a long wait ends when a question comes up", r.status == "fail" and "Update now?" in r.note and took < 4, (took, r.note))
            do('click "No"')
            times = []
            for _ in range(10):
                began = time.perf_counter()
                runner.watch.check(parse('click "Red"'))
                times.append(1000 * (time.perf_counter() - began))
            check("looking costs little time", sorted(times)[5] < 60, times)
            print(f"      {sorted(times)[5]:.0f} ms for one look")
            close(kids[-1])
            form("Test form B", "typing")
            do('click edit "Notes"')
            real, hands.insert = hands.insert, lambda text: False        # as in an app that takes only keys
            runner.slow_apps.add("powershell.exe")
            text = "The quick brown fox jumps over the lazy dog and runs on through the whole wide wood until night."
            r = do(f'type "{text}"', False)
            hands.insert = real
            check("typing stops when another window comes up", r.status == "fail" and r.look and "came up while typing" in r.note, r.note)
            hands.disarm()
        else:
            models.load_env()
            full = agent_module.describe
            agent_module.describe = lambda scene, limit=300, **more: re.sub(r"(?m)^(?:Other|Minimized) windows: .*\n?", "", full(scene, limit, **more))
            model = models.Model()
            model.warm()
            steps, asked = [], []
            agent = agent_module.Agent(model, eyes, hands, confirm=lambda q: steps.append("PERMISSION " + q[:90]) or True,
                                       ask=lambda q: asked.append(q) or "No, not now.", show=steps.append)
            agent._logs = lambda: False

            def tell(words):
                steps.clear(), asked.clear()
                got = agent.run(words, spoken=True)
                print(f"      {words}  -> {got.status}: {got.answer}  [{got.seconds:.1f} s, {got.calls} calls]" + (f" asked {asked}" if asked else ""), flush=True)
                return got

            def verdict(name, good):
                check(name, good)
                if not good or "-v" in sys.argv:
                    print("\n".join("        " + s[:230] for s in steps), flush=True)
            form("Test form C", "error")
            got = tell("Put Sam Lee in the name field and save the order.")
            value, note = control("Name", "edit"), next((c.name for c in eyes.scene(1.0).controls if c.name.startswith("Order saved")), "")
            verdict("an error is read and dealt with, or told", note.startswith("Order saved for Sam Lee ") or asked or re.search("taken|number", got.answer))
            close(kids[-1])
            agent.new_chat()
            form("Test form D")
            tell("Change the name to Maria, tick the newsletter and add the words 'call me' at the end of the notes.")
            verdict("the form is filled in", control("Name", "edit").value == "Maria" and control("Newsletter", "checkbox").state == "on" and "call me" in control("Notes", "edit").value)
            tell("Undo that.")
            verdict("all of it is taken back", (control("Name", "edit").value, control("Newsletter", "checkbox").state, control("Notes", "edit").value) == ("Ann", "off", "First line."))
            tell("Click start upload and wait until it says that the upload is finished.")
            verdict("a question that comes up is seen", bool(asked) or any("Update" in s or '"No"' in s for s in steps) or "pdate" in agent.out.answer)
            verdict("and the wait goes on to its end", agent.out.status == "done" and agent.out.seconds < 40)
            close(kids[-1])
            model.close()
    finally:
        hands.disarm()
        for kid in kids:
            close(kid)
        eyes.close()
        win32.user32.SetCursorPos(*start)
    print(f"{sum(results)}/{len(results)} right")
    return 0 if results and all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
