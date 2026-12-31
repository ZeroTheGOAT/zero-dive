"""A fixed, safe benchmark of "work to first action", runnable from the bar's settings.

Protocol (first-action-v1): four standard tasks on synthetic Windows screens, three rounds, plus one
uncounted warm-up request. Each task sends exactly the prompt the real agent sends on its first turn
(the same system message, the same control list text, the same user message) to the current model, with
thinking off, and stops the clock when the first acting line of the reply is complete and parses.
No mouse or keyboard input is sent and nothing on the desktop is opened, so it runs the same way on
every PC and can be repeated after a change to compare numbers.

What it reports: first action time (median and p90 of each round and of the whole run), time to the
model's first token, cached prompt tokens, and how many of the runs produced an action.
"""
from __future__ import annotations

import json
import math
import statistics
import time
from pathlib import Path

from . import agent
from .eyes import Control, Eyes, Scene
from .models import ModelError, lines
from .script import BadLine, parse
from .window import Window

PROTOCOL = "first-action-v1"
PROFILES = ("model", "desktop")      # built-in test screens, or this desktop's front window read live (no input sent)
ROUNDS = 3
# Lines that are not an action yet: instructions to the loop or notes to the user rather than acting.
META = {"ignore", "goal", "done", "look", "say", "ask"}

CASES = [
    {"id": "open", "label": "Open an app", "task": "Open Notepad."},
    {"id": "click", "label": "Click a button", "task": "Click the Save button."},
    {"id": "type", "label": "Type in a field", "task": 'Type "hello world" into the Name field.'},
    {"id": "scroll", "label": "Scroll a list", "task": "Scroll down in the message list to see older messages."},
]


def _ctl(n: int, role: str, name: str, rect: tuple[int, int, int, int], hwnd: int, **kw) -> Control:
    fields = {"value": "", "state": "", "enabled": True, "focused": False, "auto_id": "", "key": (n,), "hwnd": hwnd}
    fields.update(kw)
    return Control(id=n, role=role, name=name, rect=rect, **fields)


def _scene(case_id: str) -> Scene:
    """A believable little Windows screen for each task. Fixed text and geometry, no real desktop needed."""
    if case_id == "open":
        hwnd, win = 101, Window(101, "Documents - File Explorer", "CabinetWClass", 101, "explorer.exe", (0, 0, 1600, 900))
        controls = [
            _ctl(1, "button", "Back", (40, 70, 90, 105), hwnd),
            _ctl(2, "button", "Forward", (100, 70, 150, 105), hwnd),
            _ctl(3, "button", "Up", (160, 70, 210, 105), hwnd),
            _ctl(4, "edit", "Address", (240, 70, 1200, 105), hwnd, value="Documents"),
            _ctl(5, "edit", "Search", (1240, 70, 1560, 105), hwnd, value="Search Documents"),
            _ctl(6, "text", "This folder is empty.", (40, 180, 700, 210), hwnd),
        ]
    elif case_id == "click":
        hwnd, win = 102, Window(102, "Edit note - Notes", "HwndWrapper[Notes]", 102, "notes.exe", (160, 100, 1240, 900))
        controls = [
            _ctl(1, "document", "Note text", (200, 160, 1200, 680), hwnd, value="Groceries\nMilk\nBread"),
            _ctl(2, "checkbox", "Word wrap", (200, 720, 320, 750), hwnd, state="on"),
            _ctl(3, "button", "Cancel", (700, 800, 840, 845), hwnd),
            _ctl(4, "button", "Save", (860, 800, 1000, 845), hwnd),
            _ctl(5, "button", "Delete", (1020, 800, 1190, 845), hwnd),
        ]
    elif case_id == "type":
        hwnd, win = 103, Window(103, "New contact", "ContactsDialog", 103, "contacts.exe", (300, 180, 1100, 820))
        controls = [
            _ctl(1, "edit", "Name", (340, 250, 1060, 290), hwnd, focused=True),
            _ctl(2, "edit", "Email", (340, 320, 1060, 360), hwnd),
            _ctl(3, "edit", "Phone", (340, 390, 1060, 430), hwnd),
            _ctl(4, "button", "Create", (860, 740, 1040, 785), hwnd),
            _ctl(5, "button", "Cancel", (660, 740, 810, 785), hwnd),
        ]
    else:
        hwnd, win = 104, Window(104, "Inbox - Mail", "MailWindow", 104, "mail.exe", (100, 80, 1500, 900))
        controls = [
            _ctl(1, "button", "Compose", (140, 100, 280, 140), hwnd),
            _ctl(2, "edit", "Search mail", (320, 100, 900, 140), hwnd),
            _ctl(3, "button", "Refresh", (1340, 100, 1460, 140), hwnd),
            _ctl(4, "list", "Messages", (140, 180, 1460, 860), hwnd),
            _ctl(5, "listitem", "Today - Invoice from Acme", (160, 200, 1440, 240), hwnd),
            _ctl(6, "listitem", "Today - Welcome to the team", (160, 250, 1440, 290), hwnd),
            _ctl(7, "listitem", "Yesterday - Weekly report", (160, 300, 1440, 340), hwnd),
            _ctl(8, "listitem", "Monday - Lunch on Friday?", (160, 350, 1440, 390), hwnd),
        ]
    return Scene(win, controls, truncated=False, readable=True, taken=0.0)


def scene_for(case_id: str) -> Scene:
    return _scene(case_id)


def build_text(model, case: dict, scene: Scene | None = None) -> str:
    """The user message the agent would send on its first turn. Without `scene` it is the case's built-in
    test screen (no real desktop is read); with it, that scene exactly as the real agent describes it."""
    if scene is None:
        screen = agent.describe(scene_for(case["id"]), image=False, others=False)
    else:
        screen = agent.describe(scene, image=False)
    return agent.prompt_for("", case["task"], "", "", screen, False)


def _round1(v: float | None) -> float | None:
    return None if v is None else round(float(v), 1)


def p90(values: list[float]) -> float | None:
    """Nearest-rank 90th percentile."""
    v = sorted(values)
    if not v:
        return None
    return v[max(1, math.ceil(0.9 * len(v))) - 1]


def run_case(model, system: str, case: dict, reader=None) -> dict:
    """One task: measure when the first acting line is complete and parses. `reader`: optional function that
    returns the real scene for this case; the clock starts before it, so `scene_ms` is part of `first_ms`."""
    started = time.perf_counter()
    out = {"id": case["id"], "label": case["label"], "task": case["task"], "first_ms": None, "ttft_ms": None,
           "scene_ms": 0.0, "prompt_ms": 0.0, "action": "", "valid": False, "error": "", "tokens_in": 0, "cached": 0, "tokens_out": 0}
    scene = None
    if reader is not None:
        try:
            scene = reader()
        except Exception as e:  # noqa: BLE001 - a failed screen read is an error of this case, not of the run
            out["error"] = f"screen read failed: {type(e).__name__}: {str(e)[:120]}"
            scene = Scene(None, readable=False, taken=time.perf_counter())
        out["scene_ms"] = _round1((time.perf_counter() - started) * 1000)
    mark = time.perf_counter()
    text = build_text(model, case, scene)
    out["prompt_ms"] = _round1((time.perf_counter() - mark) * 1000)
    stream = None
    try:
        stream = model.stream(system, text, "", max_tokens=1200, tries=4, earlier=(), think=False)
        for line in lines(stream):
            if out["first_ms"] is not None:
                continue                      # already timed; keep reading to the end for the usage numbers
            try:
                action = parse(line)
            except BadLine as e:
                out["error"] = f"not understood: {line.strip()[:80]} ({e})"
                continue
            if action is None or action.verb in META:
                continue
            out["first_ms"] = _round1((time.perf_counter() - started) * 1000)
            out["action"] = action.raw[:120]
            out["valid"] = True
            out["error"] = ""
    except ModelError as e:
        out["error"] = str(e)[:220]
    except Exception as e:  # noqa: BLE001 - one bad case must not end the benchmark
        out["error"] = f"{type(e).__name__}: {str(e)[:160]}"
    finally:
        if stream is not None:
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass
    if stream is not None:
        t = getattr(model, "timing", None)
        if t is not None:
            out["ttft_ms"] = _round1(t.first) if t.first else None
            out["tokens_in"], out["cached"], out["tokens_out"] = int(t.tokens_in or 0), int(t.tokens_cached or 0), int(t.tokens_out or 0)
    if not out["valid"] and not out["error"]:
        out["error"] = "no action in the reply"
    return out


def summarize(state: dict) -> dict:
    """Adds state['summary'] from the measured rounds (warm-up is never counted)."""
    cases = [c for r in state.get("rounds", []) for c in r.get("cases", [])]
    good = [c["first_ms"] for c in cases if c.get("valid") and c.get("first_ms") is not None]
    reads = [c.get("scene_ms") or 0.0 for c in cases if c.get("valid") and c.get("first_ms") is not None]
    ttft = [c["ttft_ms"] for c in cases if c.get("valid") and c["ttft_ms"]]
    tin = sum(int(c.get("tokens_in") or 0) for c in cases if c.get("valid"))
    cached = sum(int(c.get("cached") or 0) for c in cases if c.get("valid"))
    errors = []                      # the same failure often repeats in every round: name each once
    for c in cases:
        if c.get("error") and not c.get("valid") and c["error"] not in errors:
            errors.append(c["error"])
    state["summary"] = {
        "median_ms": _round1(statistics.median(good)) if good else None,
        "p90_ms": _round1(p90(good)),
        "ttft_median_ms": _round1(statistics.median(ttft)) if ttft else None,
        "scene_median_ms": _round1(statistics.median(reads)) if reads else 0.0,
        "model_median_ms": _round1(statistics.median([c["first_ms"] - (c.get("scene_ms") or 0.0) for c in cases
                                                      if c.get("valid") and c.get("first_ms") is not None])) if good else None,
        "valid": len(good), "total": len(cases),
        "tokens_in": tin, "cached": cached,
        "cached_pct": round(100.0 * cached / tin, 1) if tin else None,
        "round_medians_ms": [r.get("median_ms") for r in state.get("rounds", [])],
        "errors": errors[:3],
    }
    return state["summary"]


def run(model, rounds: int = ROUNDS, progress=None, blind: bool = False, cases=None, should_stop=None,
        profile: str = "model", reader=None) -> dict:
    """Run the whole protocol: one warm-up request, then `rounds` rounds of every case.
    `progress(event: dict)` is called from this thread with:
      start, warmup, case, round, done.
    `profile`: "model" uses the built-in test screens (synthetic, no real desktop read). "desktop" reads
    this desktop's front window for every case, as the real agent does, and counts that read in `first_ms`;
    nothing is clicked or typed either way. `reader`: optional scene reader for tests."""
    profile = profile or "model"
    if profile not in PROFILES:
        raise ValueError(f"unknown benchmark profile: {profile!r} (use {' or '.join(PROFILES)})")
    cases = list(cases or CASES)
    rounds = max(1, int(rounds))
    system = agent.system_prompt(model, blind)
    started = time.perf_counter()
    total = 1 + rounds * len(cases)
    state = {"protocol": PROTOCOL, "profile": profile, "model": model.spec, "title": model.title, "effort": getattr(model, "effort", "") or "",
             "rounds_requested": rounds, "warmup": None, "rounds": [], "summary": None, "error": "",
             "when": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": 0.0}
    eyes = None
    if profile == "desktop" and reader is None:
        eyes = Eyes(screen=False)            # controls only: the benchmark never takes a screenshot
        reader = lambda: eyes.scene()        # noqa: E731

    def emit(event: str, **kw):
        if progress:
            try:
                progress({"event": event, **kw})
            except Exception:  # noqa: BLE001 - a listener must never break a run
                pass

    emit("start", rounds=rounds, cases=len(cases), total=total)
    done = 0
    try:
        if should_stop and should_stop():
            state["error"] = "Stopped."
            summarize(state)
            emit("done", state=state)
            return state
        # The warm-up is one uncounted request: it opens the connection and puts the system prompt into the
        # provider's cache, so round 1 measures a warm system prompt as it is in real use.
        res = run_case(model, system, cases[0], reader)
        state["warmup"] = res
        done = 1
        emit("warmup", result=res, done=done, total=total)
        for r in range(1, rounds + 1):
            round_cases, stopped = [], False
            for i, case in enumerate(cases):
                if should_stop and should_stop():
                    stopped = True
                    break
                res = run_case(model, system, case, reader)
                round_cases.append(res)
                done += 1
                emit("case", round=r, index=i, result=res, done=done, total=total)
            if round_cases:                      # a round stopped half way keeps what it measured
                good = [c["first_ms"] for c in round_cases if c["valid"] and c["first_ms"] is not None]
                round_summary = {"round": r, "cases": round_cases, "median_ms": _round1(statistics.median(good)) if good else None}
                state["rounds"].append(round_summary)
                emit("round", round=r, summary=round_summary, done=done, total=total)
            if stopped:
                state["error"] = "Stopped."
                break
        state["seconds"] = round(time.perf_counter() - started, 1)
        summarize(state)
        emit("done", state=state)
        return state
    finally:
        if eyes is not None:
            try:
                eyes.close()
            except Exception:  # noqa: BLE001
                pass


# ------------------------------------------------------------------ saved results
def save(path, state: dict) -> None:
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def load(path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("protocol") == PROTOCOL and data.get("summary") else None
