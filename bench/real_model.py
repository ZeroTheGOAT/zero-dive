"""A few easy tasks with a real model. Success is judged by Calculator or the test page, not by the model.

Only Calculator and the test page are shown to the model; titles of other windows are left out.
"""
from __future__ import annotations

import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy import Bench, events  # noqa: E402
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models, win32  # noqa: E402

full = agent_module.describe
agent_module.describe = lambda scene, limit=300, **more: re.sub(r"(?m)^(?:Other|Minimized) windows: .*\n?", "", full(scene, limit, **more))


def main() -> int:
    models.load_env()
    model = models.Model(sys.argv[1] if len(sys.argv) > 1 else "")
    print("model:", model.provider, model.name)
    model.warm()
    bench, start, results = Bench(), win32.cursor(), []
    agent = agent_module.Agent(model, bench.eyes, bench.hands, confirm=lambda t: False, ask=lambda q: "I don't know",
                               show=lambda s: print("   ", ascii(s)[:170]))

    def case(task, check):
        o = agent.run(task)
        time.sleep(0.2)
        good = o.status == "done" and bool(check(o))
        results.append(good)
        print(f"{'pass' if good else 'FAIL'}  {task}\n      {o.status}: {ascii(o.answer)[:200]} | {o.seconds:.1f} s, first action "
              f"{o.first_action:.1f} s, first word {model.timing.first:.0f} ms, {o.calls} calls, tokens {o.tokens}", flush=True)
        return o

    def shows(text):
        return any(text in c.name for c in bench.eyes.scene(1).controls)

    def field(n):
        return max((e for e in events if e.get("field") == n), key=lambda e: e["n"], default={}).get("value")

    try:
        if agent.run("open calculator").status == "done":
            case("what is 47 times 12? use the calculator", lambda o: shows("Display is 564") and "564" in o.answer)
            case("add 1250 and 389 in the calculator, then subtract 40", lambda o: shows("Display is 1,599"))
            if "Calculator" in win32.title(win32.foreground()):
                win32.user32.PostMessageW(win32.foreground(), 0x0010, 0, 0)
                time.sleep(0.4)
        bench.page("fields")
        case("put Asha in field 1, change field 3 to 'new text' and put 42 in field 4",
             lambda o: (field(1), field(3), field(4)) == ("Asha", "new text", "42"))
        bench.page("buttons")
        n = len(events)
        case("click target 17, then target 58", lambda o: [e.get("hit") for e in events[n:]] == [17, 58])
    finally:
        bench.hands.disarm()
        bench.close_page()
        bench.eyes.close()
        win32.user32.SetCursorPos(*start)
        time.sleep(0.5)
        shutil.rmtree(bench.profile, ignore_errors=True)
    print(f"TOTAL {sum(results)}/{len(results)}")
    return 0 if results and all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
