"""Opt-in generalist bridge: hand non-desktop requests to Hermes or Codex.

ZeroDive stays a computer-use tool by default. When the bridge is switched on in the
settings, requests that are clearly not desktop actions (writing, explaining, research,
code, general questions) are sent to a bigger generalist agent instead of the
computer-use loop. Anything that looks like clicking, typing, opening or looking at
the screen always stays with ZeroDive.

The bridge is off unless the user turns it on (``generalist`` in window.json). An
explicit request such as "ask Hermes to ..." or "ask Codex to ..." is only honoured
while the bridge is on; with the bridge off ZeroDive says so instead of silently
calling another agent.
"""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .agent import simple_command
from .system import MAC, PC

AGENTS = ("hermes", "codex")
TITLES = {"hermes": "Hermes", "codex": "Codex"}
ABOUT = {"hermes": "Generalist agent with tools", "codex": "Codex agent, read-only"}
DEFAULT_AGENT = "hermes"
TIMEOUTS = {"hermes": 240, "codex": 300}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


# ------------------------------------------------------------------ settings
def setting(settings: dict) -> tuple[bool, str]:
    """(enabled, agent) from the saved window.json settings. Off and Hermes by default."""
    on = bool(settings.get("generalist", False))
    agent = str(settings.get("generalist_agent") or DEFAULT_AGENT).lower()
    if agent not in AGENTS:
        agent = DEFAULT_AGENT
    return on, agent


# ------------------------------------------------------------------ found on this PC
def _first_file(candidates) -> str | None:
    for c in candidates:
        if not c:
            continue
        p = Path(c).expanduser()
        if p.is_file():
            return str(p)
        found = shutil.which(str(c))
        if found:
            return found
    return None


def hermes_path() -> str | None:
    local = os.environ.get("LOCALAPPDATA", "")
    home = Path.home()
    return _first_file([
        os.environ.get("ZERODIVE_HERMES"),
        "hermes",
        os.path.join(local, "hermes", "bin", "hermes.exe") if local else None,
        str(home / ".local" / "bin" / "hermes"),
        "/opt/homebrew/bin/hermes",
        "/usr/local/bin/hermes",
    ])


def codex_path() -> str | None:
    appdata = os.environ.get("APPDATA", "")
    home = Path.home()
    return _first_file([
        os.environ.get("ZERODIVE_CODEX"),
        "codex",
        os.path.join(appdata, "npm", "codex.cmd") if appdata else None,
        os.path.join(appdata, "npm", "codex.exe") if appdata else None,
        str(home / ".local" / "bin" / "codex"),
        "/opt/homebrew/bin/codex",
        "/usr/local/bin/codex",
    ])


def available(agent: str) -> str | None:
    return hermes_path() if agent == "hermes" else codex_path() if agent == "codex" else None


# ------------------------------------------------------------------ routing
_COURTESY = re.compile(
    r"^(?:(?:hey|hi|okay|ok|so|um+|uh+|please|now|and|then|just|zero[\s-]?dive|jarvis|"
    r"can you|could you|would you|will you|i want you to|i need you to|i'd like you to|help me)\b[\s,.!:]*)+", re.I)
_TAIL = re.compile(r"(?:[\s,]+(?:please|for me|now|right now))+$", re.I)

_EXPLICIT = re.compile(r"^(?:ask|get|have|let)\s+(hermes|codex)\b(?:\s+to)?[\s,:]+(.+)$", re.I)
_NAMED = re.compile(r"^(hermes|codex)\s*(?:[,:]|please\b)\s*(.+)$", re.I)

# Actions that work the computer (or draw on it): always ZeroDive's.
_DESKTOP_START = re.compile(
    r"^(?:open|launch|start|reopen|focus|switch(?:\s+to)?|close|quit|exit|minimi[sz]e|maximi[sz]e|restore|resize|snap|"
    r"click|double[\s-]?click|right[\s-]?click|tap|press|type|dictate|send|reply|forward|post|tweet|scroll|drag|drop|"
    r"hover|move|turn|wait|undo|redo|draw|erase|mark|highlight|circle|underline|select|fill|paste|cut|copy|delete|remove|rename|"
    r"show|hide|go\s+to\b|navigate|browse|visit|play|pause|resume|skip|mute|unmute|volume|"
    r"take\s+(?:a\s+)?screenshot|capture|lock|sleep|shut\s?down|restart|reboot|log\s?out|sign\s?out|"
    r"new\s+tab|last\s+tab|next\s+tab|previous\s+tab|refresh|reload|zoom|find\s+on\s+page|address\s+bar|taskbar|"
    r"write\s+(?:in|into|on|down\s+in|to\s+the)\b|put\s+the\s+mouse|place\s+the\s+mouse|hover\s+the\s+mouse|"
    r"google|search|look\s+up|web\s+search|fill\s+in|submit|check|uncheck|enable|disable|install|uninstall|"
    r"maximi[sz]e\s+all|minimi[sz]e\s+all|expect|look\b|goal\b|ignore\b)\b", re.I)

# Mentions of things only visible on the screen, or of doing something inside an app.
_SCREEN = re.compile(
    r"\b(?:on\s+(?:my|the|this)\s+(?:screen|desktop|pc|computer|monitor|laptop)|on[- ]screen|"
    r"(?:this|the|that|a|an)\s+(?:window|screen|button|field|box|form|tab|page|dialog|menu|list|dropdown|checkbox|slider|"
    r"sidebar|toolbar|address\s+bar|search\s+bar|title\s+bar|taskbar|icon|link|option|option\s+box|text\s+box|input\s+box|"
    r"radio\s+button|scroll\s+bar|popup|prompt|browser|calculator|notepad|paint|spreadsheet|document|folder|file|photo|picture)\b|"
    r"\b(?:the\s+)?(?:current|open|active)\s+(?:window|app|tab|page|file|document)\b|"
    r"(?:in|inside|from|on|to)\s+(?:notepad|calculator|paint|excel|word|outlook|explorer|file\s+explorer|firefox|chrome|"
    r"edge|brave|the\s+browser|my\s+browser|the\s+terminal|powershell|cmd|gmail|youtube|spotify|discord|teams|slack|whatsapp|"
    r"this\s+chat|my\s+(?:files|folders|documents|downloads|desktop|computer|pc|email|inbox|drive))\b|"
    r"\b(?:cursor|mouse|taskbar|system\s+tray|clipboard|screenshot|open\s+windows?|running\s+apps?|monitor|display)\b)", re.I)

# Questions about the state of the desktop are answered by looking at it, not by a generalist.
_DESKTOP_Q = re.compile(
    r"^(?:is|are)\s+.+\b(?:open|closed|minimi[sz]ed|maximi[sz]ed|visible|running|on\s+(?:my|the)\s+screen|active|focused)\b|"
    r"^what(?:'s| is| are)?\s+(?:on\s+(?:my|the)\s+screen|open|running|in\s+front)\b|"
    r"^what\s+(?:app|application|program|window|tab|page)\b|"
    r"^(?:what|which|where(?:'s| is)?)\s+(?:button|key|icon|menu|option|field|tab|window|link|control|shortcut)s?\b", re.I)

# Requests that only need an answer or text back: a generalist agent is good at these.
_GENERAL_START = re.compile(
    r"^(?:write|draft|compose|rewrite|reword|rephrase|proofread|polish|edit\b|explain|describe|summari[sz]e|research|"
    r"investigate|compare|contrast|plan|brainstorm|outline|translate|define|calculate|solve|compute|work\s+out|figure\s+out|"
    r"understand|analy[sz]e|interpret|review|critique|evaluate|suggest|recommend|list\b|generate|"
    r"create\s+(?:a|an|the|some)?\s*(?:plan|poem|story|essay|letter|email|script|program|function|report|outline|summary|"
    r"code|website|poster|logo|name|names|list|itinerary|resume|cover\s+letter|speech|song|joke|quiz|schedule|dialogue|"
    r"caption|description|paragraph|article|blog|message|invitation|budget|proposal)\b|"
    r"design\s+(?:a|an|the|some)?\s*(?:plan|poster|logo|website|system|database|table|schema|api|algorithm|script|program|"
    r"function|app|architecture|survey|experiment|routine|workout|diet|schedule|itinerary|resume|cover\s+letter)\b|"
    r"make\s+(?:me\s+)?(?:a|an)\s+(?:plan|list|summary|poem|story|essay|letter|email|script|program|function|report|outline|"
    r"schedule|budget|resume|cover\s+letter|joke|quiz|speech|song|recipe|table|spreadsheet|poster|logo|name|names)\b|"
    r"come\s+up\s+with|think\s+of|think\s+about|teach\s+me|tell\s+me|give\s+me\s+(?:a|an|the|some|five|ten|\d+)?\s*"
    r"(?:idea|ideas|summary|definition|example|examples|plan|list|outline|poem|story|joke|code|script|recipe|advice|tips|"
    r"explanation|comparison|essay|letter|email|message|speech|function|program|suggestion|suggestions|recommendation|"
    r"recommendations|reason|reasons|step|steps|fact|facts)\b|"
    r"fix\s+(?:(?:this|the|my|a|an)\s+)?(?:[\w+#.-]+\s+){0,3}(?:code|bug|error|script|program|function|method|sentence|grammar|"
    r"wording|typo|paragraph|essay|letter|test|query|sql|regex|issue|problem)\b|"
    r"(?:debug|code|program|implement|refactor|develop|build|architect|optimi[sz]e)\s+(?:a|an|the|this|my|some)?\s*"
    r"(?:code|script|program|function|class|module|app|website|api|algorithm|query|sql|regex|feature|bug|error|component|tool|bot|game)\b|"
    r"debug\b|i\s+(?:need|want|would\s+like|'d\s+like)\b|do\s+my\s+(?:homework|essay|research)\b|"
    r"what|whats|why|how|who|who's|whom|whose|when|where|which|is\s+it\b|are\s+there\b|"
    r"can\s+you\s+(?:explain|tell\s+me\s+about|write|draft|summari[sz]e|translate|compare|recommend|suggest|help\s+me\s+"
    r"(?:write|understand|plan|draft|fix|debug|research|summari[sz]e|explain|translate|compare|choose|decide)))\b", re.I)

# Simple clock/date questions are answered locally; they need no generalist agent.
_LOCAL_ONLY = re.compile(
    r"^(?:what(?:'s| is)?\s+(?:the\s+)?time(?:\s+(?:is\s+it|now|right\s+now))?|what\s+time\s+is\s+it|"
    r"what(?:'s| is)?\s+(?:the\s+)?(?:today(?:'s)?\s+)?date(?:\s+today)?|what\s+day\s+is\s+it(?:\s+today)?|"
    r"tell\s+me\s+(?:the\s+time|(?:today(?:'s)?\s+)?date))\b", re.I)


def _bare(task: str) -> str:
    text = _TAIL.sub("", _COURTESY.sub("", str(task or "").strip().rstrip(".!? "))).strip()
    return re.sub(r"^(Open|Launch|Start|Close|Minimi[sz]e|Maximi[sz]e)(?=[A-Z])", r"\1 ", text)


def explicit(task: str) -> tuple[str, str] | None:
    """("hermes", "write ...") for requests that name the agent they want."""
    text = str(task or "").strip()
    bare = _TAIL.sub("", _COURTESY.sub("", text.rstrip(".!? "))).strip()
    for pattern in (_EXPLICIT, _NAMED):
        m = pattern.match(bare)
        if m:
            rest = m[2].strip().rstrip(".!? ").strip()
            if rest:
                return m[1].lower(), rest
    return None


def is_generalist(task: str) -> bool:
    """Could this request be answered by a generalist agent rather than by acting on the desktop?"""
    text = _bare(task)
    low = text.lower()
    if len(low) < 3:
        return False
    if _LOCAL_ONLY.match(low):
        return False
    try:
        if simple_command(text):
            return False
    except Exception:  # noqa: BLE001 - a classifier must never break a request
        pass
    if _DESKTOP_START.match(low) or _SCREEN.search(low) or _DESKTOP_Q.match(low):
        return False
    if _GENERAL_START.match(low):
        return True
    if low.endswith("?"):
        return True
    return False


@dataclass(frozen=True)
class Route:
    kind: str        # "delegate" (bridge on) or "off" (asked for an agent, bridge is off)
    agent: str       # "hermes" | "codex"
    task: str        # what the delegate should be asked
    explicit: bool   # the user named the agent


def plan(task: str, enabled: bool, agent: str = DEFAULT_AGENT) -> Route | None:
    """Decide whether a request goes over the bridge. None means: ZeroDive handles it as usual."""
    text = str(task or "").strip()
    if not text:
        return None
    ex = explicit(text)
    if ex:
        name, rest = ex
        return Route("delegate" if enabled else "off", name, rest, True)
    if not enabled:
        return None
    if is_generalist(text):
        chosen = agent if agent in AGENTS else DEFAULT_AGENT
        return Route("delegate", chosen, text, False)
    return None


# ------------------------------------------------------------------ reading what the agents print
def parse_hermes(line: str) -> dict:
    """One line of `hermes chat --format stream-json` -> a small event."""
    line = line.strip()
    if not line.startswith("{"):
        return {"kind": "none"}
    try:
        ev = json.loads(line)
    except ValueError:
        return {"kind": "none"}
    if not isinstance(ev, dict):
        return {"kind": "none"}
    kind = ev.get("type")
    if kind == "text":
        return {"kind": "text", "text": str(ev.get("text") or "")}
    if kind == "tool_use":
        name = str(ev.get("name") or "a tool").replace("_", " ")
        return {"kind": "status", "text": f"Hermes is using {name}\u2026"}
    if kind == "tool_result":
        return {"kind": "status", "text": "Hermes is reviewing the result\u2026"}
    if kind == "result":
        return {"kind": "final", "text": str(ev.get("text") or "")}
    if kind == "error":
        return {"kind": "error", "text": str(ev.get("message") or ev.get("error") or "Hermes reported an error.")}
    return {"kind": "none"}


def parse_codex(line: str) -> dict:
    """One line of `codex exec --json` -> a small event."""
    line = line.strip()
    if not line.startswith("{"):
        return {"kind": "none"}
    try:
        ev = json.loads(line)
    except ValueError:
        return {"kind": "none"}
    if not isinstance(ev, dict):
        return {"kind": "none"}
    kind = ev.get("type")
    if kind == "item.completed":
        item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
        what = item.get("type")
        if what == "agent_message":
            return {"kind": "final", "text": str(item.get("text") or "")}
        if what == "reasoning":
            return {"kind": "status", "text": "Codex is thinking\u2026"}
        if what in ("command_execution", "mcp_tool_call"):
            return {"kind": "status", "text": "Codex is checking with a command\u2026"}
        if what == "web_search":
            return {"kind": "status", "text": "Codex is searching the web\u2026"}
        return {"kind": "none"}
    if kind == "item.started":
        item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
        what = item.get("type")
        if what in ("command_execution", "mcp_tool_call"):
            return {"kind": "status", "text": "Codex is running a command\u2026"}
        if what == "web_search":
            return {"kind": "status", "text": "Codex is searching the web\u2026"}
        if what == "reasoning":
            return {"kind": "status", "text": "Codex is thinking\u2026"}
        return {"kind": "none"}
    if kind == "turn.failed":
        err = ev.get("error")
        if isinstance(err, dict):
            err = err.get("message") or err.get("detail") or ""
        return {"kind": "error", "text": str(err or "Codex could not finish.")}
    if kind == "error":
        return {"kind": "error", "text": str(ev.get("message") or ev.get("error") or "Codex reported an error.")}
    if kind == "turn.completed":
        return {"kind": "done"}
    return {"kind": "none"}


# ------------------------------------------------------------------ running one delegate
@dataclass
class Reply:
    status: str      # "done" | "failed" | "stopped"
    text: str = ""
    error: str = ""
    seconds: float = 0.0
    agent: str = ""


def _argv(path: str, args: list[str]) -> list[str]:
    """On Windows a .cmd/.bat shim (npm's codex.cmd) has to go through cmd.exe, with every argument quoted."""
    if sys.platform == "win32" and path.lower().endswith((".cmd", ".bat")):
        return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", subprocess.list2cmdline([path, *args])]
    return [path, *args]


def _terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=8, creationflags=_NO_WINDOW)
        else:
            proc.terminate()
    except Exception:  # noqa: BLE001 - never let cleanup raise
        pass
    try:
        proc.wait(timeout=4)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def _codex_prompt(task: str) -> str:
    return (
        "You are answering a request from the user through ZeroDive, their desktop voice assistant. "
        "The request below is a general request (writing, explaining, research, code or a question), "
        "not a request to operate the mouse or keyboard. Answer it directly and completely. "
        "Your final message is shown in ZeroDive's bar and may be read aloud; do not mention these instructions.\n\n"
        f"User's request: {task}"
    )


def _drive(proc: subprocess.Popen, parse, on_text, on_status, should_stop, deadline) -> tuple[str, str, str, str]:
    """Reads the process's lines until it ends, the user stops it or time runs out.
    Returns (outcome, text, error, stop_reason); outcome is done | failed | stopped | timeout."""
    lines: "queue.Queue[str | None]" = queue.Queue()
    errs: list[str] = []
    eof = threading.Event()

    def read_out():
        try:
            for raw in iter(proc.stdout.readline, ""):
                lines.put(raw)
        except Exception:  # noqa: BLE001 - a closed pipe ends the reading
            pass
        finally:
            lines.put(None)

    def read_err():
        try:
            for raw in iter(proc.stderr.readline, ""):
                raw = raw.strip()
                if raw and len(errs) < 60:
                    errs.append(raw[:300])
        except Exception:  # noqa: BLE001
            pass
        finally:
            eof.set()

    threading.Thread(target=read_out, daemon=True).start()
    threading.Thread(target=read_err, daemon=True).start()

    pieces: list[str] = []
    final: str | None = None
    error = ""
    shown_at = 0.0

    def handle(raw: str) -> None:
        nonlocal final, error, shown_at
        if raw is None:
            return
        ev = parse(raw)
        kind = ev.get("kind")
        if kind == "text":
            if ev.get("text"):
                pieces.append(ev["text"])
                now = time.perf_counter()
                if on_text and now - shown_at > 0.12:
                    shown_at = now
                    on_text("".join(pieces))
        elif kind == "final":
            if ev.get("text"):
                final = ev["text"]
                if on_text:
                    on_text(final)
        elif kind == "status":
            if on_status and ev.get("text"):
                on_status(ev["text"])
        elif kind == "error":
            if ev.get("text"):
                error = ev["text"]          # the last error wins

    outcome = "done"
    stop_reason = ""
    while True:
        if should_stop:
            reason = should_stop()
            if reason:
                outcome, stop_reason = "stopped", reason
                break
        if time.perf_counter() > deadline:
            outcome = "timeout"
            break
        try:
            raw = lines.get(timeout=0.08)
        except queue.Empty:
            continue
        if raw is None:
            break
        handle(raw)
    if outcome in ("stopped", "timeout"):
        _terminate(proc)
        return outcome, "", "", stop_reason
    try:
        code = proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        _terminate(proc)
        code = proc.poll()
    # Let the stderr reader catch the last lines of a just-ended process.
    eof.wait(0.3)
    text = (final if final is not None else "".join(pieces)).strip()
    if text:
        return "done", text, "", ""
    detail = error or (errs[-1] if errs else "") or f"it exited with code {code}."
    return "failed", "", detail, ""


def run(agent: str, task: str, *, on_text=None, on_status=None, should_stop=None, timeout: float | None = None,
        cwd: str | Path | None = None) -> Reply:
    """Run one request through Hermes or Codex and return its answer.

    on_text(text) gets the answer so far; on_status(text) gets short progress lines;
    should_stop() returns a non-empty reason when the user stopped or replaced the request.
    """
    started = time.perf_counter()
    agent = (agent or "").lower()
    if agent not in AGENTS:
        return Reply("failed", error=f"There is no generalist agent called \u201c{agent}\u201d.", agent=agent)
    path = available(agent)
    if not path:
        return Reply("failed", error=f"{TITLES[agent]} was not found on this {PC}. Install it, or pick the other agent in ZeroDive\u2019s settings.", agent=agent)
    task = str(task or "").strip()
    if not task:
        return Reply("failed", error="The request was empty.", agent=agent)

    scratch = Path(tempfile.mkdtemp(prefix="zerodive-bridge-"))
    env = {**os.environ, "NO_COLOR": "1"}
    if sys.platform == "win32":
        env.setdefault("PYTHONIOENCODING", "utf-8")
    limit = float(timeout or TIMEOUTS.get(agent, 240))
    deadline = time.perf_counter() + limit
    proc: subprocess.Popen | None = None
    try:
        if agent == "hermes":
            qf = scratch / "query.txt"
            qf.write_text(task, encoding="utf-8")
            argv = _argv(path, ["chat", "-Q", "--format", "stream-json", "--query-file", str(qf)])
            parse = parse_hermes
            stdin_text = None
        else:
            argv = _argv(path, ["exec", "--skip-git-repo-check", "--json", "--ephemeral", "--sandbox", "read-only",
                                "-C", str(scratch), "-"])
            parse = parse_codex
            stdin_text = _codex_prompt(task)
        kwargs = dict(cwd=str(cwd or scratch), env=env, stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1)
        if sys.platform == "win32":
            kwargs["creationflags"] = _NO_WINDOW
        proc = subprocess.Popen(argv, **kwargs)
        if stdin_text is not None and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_text)
                proc.stdin.close()
            except OSError:
                pass
        outcome, text, error, stop_reason = _drive(proc, parse, on_text, on_status, should_stop, deadline)
    except FileNotFoundError:
        outcome, text, error, stop_reason = "failed", "", f"{TITLES[agent]} could not be started: it was not found.", ""
    except Exception as exc:  # noqa: BLE001 - the bar needs a readable reason
        if proc is not None:
            _terminate(proc)
        outcome, text, error, stop_reason = "failed", "", f"{TITLES[agent]} could not be started: {type(exc).__name__}: {exc}", ""
    finally:
        shutil.rmtree(scratch, ignore_errors=True)

    seconds = time.perf_counter() - started
    if outcome == "done":
        return Reply("done", text=text, seconds=seconds, agent=agent)
    if outcome == "stopped":
        return Reply("stopped", error=stop_reason, seconds=seconds, agent=agent)
    if outcome == "timeout":
        return Reply("failed", error=f"{TITLES[agent]} took too long and was stopped.", seconds=seconds, agent=agent)
    if error.startswith(f"{TITLES[agent]} "):
        return Reply("failed", error=error, seconds=seconds, agent=agent)
    return Reply("failed", error=f"{TITLES[agent]} could not finish: {error}", seconds=seconds, agent=agent)


# ------------------------------------------------------------------ reading the answer aloud
def speakable(text: str, limit: int = 600) -> str:
    """A short, pronounceable version of an answer. The full text stays on the bar."""
    s = str(text or "")
    s = re.sub(r"```.*?```", " (code on the bar.) ", s, flags=re.S)
    s = re.sub(r"`([^`\n]+)`", r"\1", s)
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"https?://\S+", "the link", s)
    s = re.sub(r"^\s{0,3}(?:#{1,6}|[-*+]|\d+[.)])\s+", "", s, flags=re.M)
    s = re.sub(r"[*_~#>|]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) <= limit:
        return s
    cut = max(s.rfind(". ", 0, limit), s.rfind("! ", 0, limit), s.rfind("? ", 0, limit), s.rfind("; ", 0, limit))
    if cut < limit // 3:
        cut = s.rfind(" ", 0, limit)
    if cut <= 0:
        cut = limit
    return s[:cut + 1].strip() + " The full answer is on the bar."
