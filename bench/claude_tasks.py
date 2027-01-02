"""The everyday jobs of live_tasks.py with Claude Code deciding and ZeroDive as its only tool. Linux only.

    .venv/bin/python bench/claude_tasks.py paint kitchen court
    .venv/bin/python bench/claude_tasks.py paint --model claude-opus-5-6 --effort medium

Every job runs in a hidden GNOME desktop of its own, all at the same time, so the desktop in use is not touched. With --visible they
run on the desktop in use, one after the other. Claude Code gets
no shell, files or web. The page decides whether the job was done.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import linux_test  # noqa: E402

ROLE = "You operate the desktop of a PC for its user, only through the tools of ZeroDive. Work without asking back. Finish with one short sentence on what was done."
DESKTOP = ("DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
           "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "GST_REGISTRY", "LIBGL_ALWAYS_SOFTWARE", "GALLIUM_DRIVER")      # which desktop ZeroDive works on
STARTS = 25      # seconds for Claude Code to start, on top of the time of the job


def tool(log: str) -> int:
    """ZeroDive for a job. The pages are made up, so every permission question gets a yes."""
    sys.path.insert(0, str(linux_test.ROOT))
    from zerodive import mcp
    return mcp.run(live_title(), log, confirm=lambda text: True)


def live_title() -> str:
    return "Live job"


def inside(name: str) -> int:
    place = Path(os.environ["ZERODIVE_TEST"])
    visible = bool(os.environ.get("JOB_VISIBLE"))
    helpers = [] if visible else [linux_test._shell(place)]
    sys.path.insert(0, str(linux_test.ROOT))
    try:
        if not visible and not linux_test._started(place):
            print("NOT RUN: the hidden desktop did not start")
            return 1
        import live_tasks as live
        task, live.page[0], wanted, most = live.JOBS[name]
        server = ThreadingHTTPServer(("127.0.0.1", 0), live.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log = place / "calls.jsonl"
        config = {"mcpServers": {"zerodive": {"command": sys.executable, "args": [__file__, "tool", str(log)], "env": {k: os.environ[k] for k in DESKTOP if k in os.environ}}}}
        (place / "mcp.json").write_text(json.dumps(config))
        (place / "mcp.json").chmod(0o600)
        work = Path(tempfile.mkdtemp(dir=place))
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")} | {"ENABLE_TOOL_SEARCH": "false"}
        began = time.perf_counter()
        claude = subprocess.Popen(["claude", "-p", "--model", os.environ["JOB_MODEL"], "--effort", os.environ["JOB_EFFORT"], "--tools", "",
                                   "--strict-mcp-config", "--mcp-config", str(place / "mcp.json"), "--allowedTools", "mcp__zerodive",
                                   "--setting-sources", "", "--system-prompt", ROLE, "--output-format", "json"],
                                  cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        helpers.append(claude)
        claude.stdin.write(task)
        claude.stdin.close()
        while not log.exists() and claude.poll() is None and time.perf_counter() - began < STARTS:      # the page's clock starts when ZeroDive is there
            time.sleep(0.05)
        helpers.append(subprocess.Popen([live.BROWSER, f"--user-data-dir={place / 'chrome'}", "--no-first-run", "--disable-sync", "--no-default-browser-check",
                                         "--disable-gpu", "--force-renderer-accessibility", "--ozone-platform=wayland", "--password-store=basic", "--new-window",
                                         "--window-size=1000,700", f"--app=http://127.0.0.1:{server.server_port}/"],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        said, late = [], False
        reading = threading.Thread(target=lambda: said.append(claude.stdout.read()), daemon=True)
        reading.start()
        while claude.poll() is None:
            if time.perf_counter() - began > most + STARTS or any("over" in e for e in live.events) and not any("did" in e for e in live.events):
                late = True
                claude.terminate()
                break
            time.sleep(0.1)
        seconds = time.perf_counter() - began
        reading.join(5)
        did = [e["did"] for e in live.events if "did" in e]
        good = did == wanted and not late and not any(e.get("state") == "cooking" for e in live.events)
        calls = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        try:
            out = json.loads(said[0])
        except (ValueError, IndexError):
            out = {"result": (said or [""])[0][-600:]}
        use = out.get("usage", {})
        print(f"{'pass' if good else 'FAIL'} {name}: the page says {did}, wanted {wanted}{' | out of time' if late else ''} | {seconds:.0f} s, {len(calls)} tool calls")
        print(f"     tokens: {use.get('input_tokens')} new, {use.get('cache_creation_input_tokens')} stored, {use.get('cache_read_input_tokens')} reused, "
              f"{use.get('output_tokens')} written | worth ${out.get('total_cost_usd')} at API prices | models {list(out.get('modelUsage', {}))}")
        print(f"     answer: {out.get('result')}")
        for c in calls:
            print(f"     {c['tool']} {c['ms']} ms, {c['characters']} characters, {c['pictures']} pictures: {json.dumps(c['given'], ensure_ascii=False)[:300]}")
        return 0 if good else 1
    finally:
        for p in reversed(helpers):
            p.terminate()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("jobs", nargs="+")
    p.add_argument("--model", default="claude-opus-5-6")
    p.add_argument("--effort", default="low")
    p.add_argument("--visible", action="store_true", help="on the desktop in use, one after the other. Leave the mouse alone meanwhile")
    args = p.parse_args()
    os.environ.update(JOB_MODEL=args.model, JOB_EFFORT=args.effort)
    if args.visible:
        good = []
        for name in args.jobs:
            with tempfile.TemporaryDirectory(prefix="zerodive-job-", ignore_cleanup_errors=True) as place:
                good.append(not subprocess.run([sys.executable, "-u", __file__, f"inside-{name}"], env={**os.environ, "JOB_VISIBLE": "1", "ZERODIVE_TEST": place}).returncode)
        print(f"TOTAL {sum(good)}/{len(good)}   {args.model} {args.effort}")
        return 0 if all(good) else 1
    done = {}
    threads = [threading.Thread(target=lambda x=x: done.update({x: linux_test.hidden(x, script=__file__, patience=180)})) for x in args.jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for name in args.jobs:
        print("\n".join(x for x in done[name][1].splitlines() if not x.startswith(("SpiRegistry", "GNOME_KEYRING"))), flush=True)
    print(f"TOTAL {sum(not failed for failed, _ in done.values())}/{len(done)}   {args.model} {args.effort}")
    return max(failed for failed, _ in done.values())


if __name__ == "__main__":
    first = sys.argv[1] if len(sys.argv) > 1 else ""
    if first == "tool":
        raise SystemExit(tool(sys.argv[2]))
    raise SystemExit(inside(first.removeprefix("inside-")) if first.startswith("inside-") else main())
