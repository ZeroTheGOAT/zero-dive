"""The opt-in generalist bridge and the OpenCode Go provider added by this fork.

No network and no desktop are touched here: the routing rules, the two agents' output parsers,
the app's hand-off to a delegate (with a fake runner) and the OpenCode Go model wiring are tested.
"""
import queue
from types import SimpleNamespace

import pytest

from zerodive import app as app_module
from zerodive import generalist, models
from zerodive.agent import Outcome
from zerodive.generalist import Reply, Route
from zerodive.models import Model, ModelError, levels_of, nearest


# ------------------------------------------------------------------ settings
def test_bridge_is_off_by_default():
    assert generalist.setting({}) == (False, "hermes")
    assert generalist.setting({"generalist": True}) == (True, "hermes")
    assert generalist.setting({"generalist": True, "generalist_agent": "codex"}) == (True, "codex")
    assert generalist.setting({"generalist": True, "generalist_agent": "nonsense"}) == (True, "hermes")


# ------------------------------------------------------------------ routing
@pytest.mark.parametrize("said,want", [
    ("ask Hermes to write a cover letter for a marketing job", ("hermes", "write a cover letter for a marketing job")),
    ("Ask Codex: explain event loops", ("codex", "explain event loops")),
    ("hey ZeroDive, ask hermes what a monad is", ("hermes", "what a monad is")),
    ("codex, compare SQLite and Postgres", ("codex", "compare SQLite and Postgres")),
    ("hermes please summarise this", ("hermes", "summarise this")),
])
def test_naming_an_agent_is_an_explicit_ask(said, want):
    assert generalist.explicit(said) == want


@pytest.mark.parametrize("said", ["hermes config", "open Notepad", "what is Hermes?", "write a poem", "ask about the weather"])
def test_ordinary_sentences_are_not_explicit_asks(said):
    assert generalist.explicit(said) is None


@pytest.mark.parametrize("said", [
    "write a cover letter for a marketing job",
    "Can you draft an email to my landlord about the broken heater?",
    "Explain quantum computing in two sentences",
    "hey ZeroDive, please summarise this article: the ocean is warming",
    "help me plan a trip to Rome for three days",
    "what is the capital of France?",
    "What is 47 times 12?",
    "I need a poem about the sea for my daughter",
    "fix this Python function: def add(a, b): return a - b",
    "write a python script that renames files",
    "teach me how DNS works",
    "compare Postgres and SQLite",
    "give me five ideas for a birthday present",
])
def test_bigger_requests_count_as_generalist(said):
    assert generalist.is_generalist(said)


@pytest.mark.parametrize("said", [
    "open Notepad",
    "Close every Notepad window.",
    "click the Save button",
    "Click the green Code button on the page",
    "type hello world",
    "write hello in notepad",
    "scroll down 3",
    "what's on my screen?",
    "What button gives me the square root?",
    "Which button do I press on this page?",
    "is Notepad open?",
    "what time is it?",
    "What's the date today?",
    "search the web for cats",
    "Can you open Brave?",
    "press it",
    "draw a circle around the dog",
    "undo that",
    "faster",
    "not there, further north",
    "minimize everything",
    "send an email to Bob",
    "take a screenshot",
])
def test_computer_use_requests_are_never_delegated(said):
    assert not generalist.is_generalist(said)


def test_plan_respects_the_opt_in_and_names():
    # Off: ZeroDive handles everything as before, even generalist-sounding requests.
    assert generalist.plan("write a poem about rain", False) is None
    assert generalist.plan("open Notepad", False) is None
    # Off, but the user named an agent: tell them the bridge is off; never call it silently.
    assert generalist.plan("ask Hermes to write a poem", False) == Route("off", "hermes", "write a poem", True)
    # On: desktop actions stay with ZeroDive, generalist requests go to the chosen agent.
    assert generalist.plan("open Notepad", True, "codex") is None
    assert generalist.plan("write a poem about rain", True, "codex") == Route("delegate", "codex", "write a poem about rain", False)
    assert generalist.plan("ask Hermes to compare two laptops", True, "codex") == Route("delegate", "hermes", "compare two laptops", True)
    assert generalist.plan("", True) is None


def test_an_unknown_saved_agent_falls_back_to_hermes():
    assert generalist.plan("explain gravity", True, "bogus").agent == "hermes"


# ------------------------------------------------------------------ reading the agents' output
def test_hermes_stream_lines():
    lines = [
        '{"type": "system", "subtype": "init", "model": ""}',
        '{"type": "text", "text": "The ball "}',
        '{"type": "tool_use", "name": "web_search", "input": {}}',
        '{"type": "tool_result", "content": "..."}',
        '{"type": "result", "session_id": "s1", "exit_code": 0, "text": "The ball costs 5 cents."}',
    ]
    events = [generalist.parse_hermes(line) for line in lines]
    assert events[0]["kind"] == "none"
    assert events[1] == {"kind": "text", "text": "The ball "}
    assert events[2] == {"kind": "status", "text": "Hermes is using web search\u2026"}
    assert events[3] == {"kind": "status", "text": "Hermes is reviewing the result\u2026"}
    assert events[4] == {"kind": "final", "text": "The ball costs 5 cents."}
    assert generalist.parse_hermes('{"type": "error", "message": "boom"}') == {"kind": "error", "text": "boom"}
    assert generalist.parse_hermes("not json") == {"kind": "none"}


def test_codex_json_lines():
    lines = [
        '{"type": "thread.started", "thread_id": "t1"}',
        '{"type": "turn.started"}',
        '{"type": "item.started", "item": {"id": "i0", "type": "command_execution", "command": "dir"}}',
        '{"type": "item.completed", "item": {"id": "i0", "type": "command_execution", "status": "completed"}}',
        '{"type": "item.completed", "item": {"id": "i1", "type": "agent_message", "text": "pong", "phase": "final_answer"}}',
        '{"type": "turn.completed", "usage": {}}',
    ]
    events = [generalist.parse_codex(line) for line in lines]
    assert events[0]["kind"] == "none" and events[1]["kind"] == "none"
    assert events[2] == {"kind": "status", "text": "Codex is running a command\u2026"}
    assert events[4] == {"kind": "final", "text": "pong"}
    assert events[5] == {"kind": "done"}
    failed = generalist.parse_codex('{"type": "turn.failed", "error": {"message": "rate limited"}}')
    assert failed == {"kind": "error", "text": "rate limited"}
    assert generalist.parse_codex("garbage") == {"kind": "none"}


def test_a_missing_agent_is_a_clear_failure(monkeypatch):
    monkeypatch.setattr(generalist, "available", lambda agent: None)
    reply = generalist.run("hermes", "write a poem")
    assert reply.status == "failed" and "Hermes was not found" in reply.error
    reply = generalist.run("nobody", "write a poem")
    assert reply.status == "failed" and "no generalist agent" in reply.error


def test_speakable_keeps_speech_short_and_readable():
    assert generalist.speakable("**Hello** there.\n\n- one\n- two") == "Hello there. one two"
    assert generalist.speakable("Use this:\n```py\nprint(1)\n```\nDone.") == "Use this: (code on the bar.) Done."
    long = "First sentence explains it. " + "More words here " * 80
    short = generalist.speakable(long)
    assert short.endswith("The full answer is on the bar.") and len(short) < 700 and short.startswith("First sentence explains it.")


def test_drive_stops_times_out_and_reports_bad_exits(monkeypatch):
    """A delegate process is really killed on stop and on timeout, and a silent failure carries its exit code."""
    import subprocess
    import sys
    import time
    code = "import time; print('{\"type\":\"text\",\"text\":\"partial\"}', flush=True); time.sleep(30)"
    proc = subprocess.Popen([sys.executable, "-u", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return "" if calls["n"] < 3 else "the user said something new"

    outcome, text, error, reason = generalist._drive(proc, generalist.parse_hermes, None, None, stop, time.perf_counter() + 10)
    assert outcome == "stopped" and reason == "the user said something new" and proc.poll() is not None

    proc = subprocess.Popen([sys.executable, "-u", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    outcome, text, error, reason = generalist._drive(proc, generalist.parse_hermes, None, None, None, time.perf_counter() + 0.5)
    assert outcome == "timeout" and proc.poll() is not None

    proc = subprocess.Popen([sys.executable, "-u", "-c", "import sys; print('not json at all', flush=True); sys.exit(3)"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    outcome, text, error, reason = generalist._drive(proc, generalist.parse_hermes, None, None, None, time.perf_counter() + 10)
    assert outcome == "failed" and "code 3" in error


# ------------------------------------------------------------------ the app's hand-off (no Tk)
class Hands:
    def __init__(self):
        self._reason, self._stop, self.armed, self.disarmed = "", False, 0, 0

    @property
    def stopped(self):
        return self._stop

    def stop(self, reason):
        self._reason, self._stop = reason, True

    def arm(self):
        self.armed += 1
        self._reason, self._stop = "", False

    def disarm(self):
        self.disarmed += 1


def fake_app(monkeypatch, reply=None):
    a = app_module.App.__new__(app_module.App)
    a.ui, a.general, a.doing = queue.Queue(), "", ""
    a.agent = SimpleNamespace(hands=Hands(), chat=[])
    a.status_calls, a.partials = [], []
    a._show_status = lambda: a.status_calls.append(a.general)
    a._partial = lambda t: a.partials.append(t)
    monkeypatch.setattr(generalist, "run", lambda *args, **kwargs: reply)
    return a


def drain(a):
    while not a.ui.empty():
        a.ui.get_nowait()()


def test_delegate_success_shows_answer_and_remembers_it(monkeypatch):
    a = fake_app(monkeypatch, reply=Reply("done", text="Roses are red.", seconds=1.2, agent="hermes"))
    out = app_module.App._delegate(a, Route("delegate", "hermes", "write a poem", False), "write a poem")
    assert out.status == "done" and out.answer == "Roses are red." and out.delegated is True
    assert a.agent.chat[-1].task == "write a poem" and a.agent.chat[-1].answer == "Roses are red."
    assert a.agent.hands.armed == 1 and a.agent.hands.disarmed == 1
    drain(a)
    assert "Hermes is answering" in a.status_calls


def test_delegate_failure_and_stop_are_plain_outcomes(monkeypatch):
    a = fake_app(monkeypatch, reply=Reply("failed", error="Hermes could not finish: boom"))
    out = app_module.App._delegate(a, Route("delegate", "hermes", "write code", False), "write code")
    assert out.status == "failed" and "boom" in out.answer

    a = fake_app(monkeypatch, reply=Reply("stopped", error="the user said something new"))
    out = app_module.App._delegate(a, Route("delegate", "codex", "explain X", False), "explain X")
    assert out.status == "stopped" and out.answer == "the user said something new"


def test_exact_voice_words_decide_the_route(monkeypatch):
    """A voice draft looked generalist, but the exact words are 'open Notepad': ZeroDive does it itself."""
    a = fake_app(monkeypatch, reply=Reply("done", text="should not be called"))
    a._exact = lambda sentence: "open Notepad"
    called = []
    a.agent.run = lambda task, during=None, exact=None, spoken=False: called.append((task, during, exact, spoken)) or Outcome("done", "opened")
    out = app_module.App._delegate(a, Route("delegate", "hermes", "write a poem", False), "write a poem", sentence=object(), spoken=True)
    assert out.answer == "opened" and called == [("open Notepad", "", None, True)]
    assert not a.agent.chat and a.agent.hands.armed == 0


def test_exact_voice_words_can_be_a_named_generalist(monkeypatch):
    a = fake_app(monkeypatch, reply=Reply("done", text="4", seconds=0.5, agent="codex"))
    a._exact = lambda sentence: "ask codex what is two plus two"
    seen = {}
    monkeypatch.setattr(generalist, "run", lambda agent, task, **kw: seen.update(agent=agent, task=task) or Reply("done", text="4", agent=agent))
    out = app_module.App._delegate(a, Route("delegate", "hermes", "some draft", False), "some draft", sentence=object())
    assert out.answer == "4" and seen == {"agent": "codex", "task": "what is two plus two"}


# ------------------------------------------------------------------ OpenCode Go provider
def test_opencodego_is_a_keyless_fast_provider():
    assert "opencodego" in models.PROVIDERS and models.TITLES["opencodego"] == "OpenCode Go"
    p = models.PROVIDERS["opencodego"]
    assert p.key == "" and p.model == "deepseek-v4.1-flash-fast"
    assert p.extra == {"reasoning_effort": "none"} and "opencodego" in models.KEYLESS


def test_opencodego_levels_and_model_switches(monkeypatch, tmp_path):
    assert levels_of("opencodego", "deepseek-v4.1-flash-fast") == ["none", "low", "high", "max"]
    assert levels_of("opencodego", "deepseek-v4.1-flash") == ["none", "low", "high", "max"]
    assert nearest("medium", levels_of("opencodego", "deepseek-v4.1-flash-fast")) == "low"
    monkeypatch.setattr(models, "CONFIG", {})
    monkeypatch.setattr(models, "CHOICE", {})
    monkeypatch.setattr(models, "SETTINGS", tmp_path / "none.json")
    m = Model("opencodego")
    try:
        assert m.spec == "opencodego:deepseek-v4.1-flash-fast"
        assert m.url == "http://127.0.0.1:8791/v1" and m.extra == {"reasoning_effort": "none"} and m.room == 0
        assert m.quick is None                         # nothing to switch off: it already does not think
        assert m.levels == ["none", "low", "high", "max"]
    finally:
        m.close()
    m = Model("opencodego:deepseek-v4.1-flash", "low")
    try:
        assert m.extra == {"reasoning_effort": "low"} and m.room == models.ROOM["low"]
        assert m.quick == {"reasoning_effort": "none"}   # quick steps never think
    finally:
        m.close()


def test_opencodego_url_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setattr(models, "CONFIG", {"ZERODIVE_OPENCODEGO_URL": "http://127.0.0.1:9999/v1/"})
    monkeypatch.setattr(models, "CHOICE", {})
    monkeypatch.setattr(models, "SETTINGS", tmp_path / "none.json")
    m = Model("opencodego")
    try:
        assert m.url == "http://127.0.0.1:9999/v1"
    finally:
        m.close()


def test_opencodego_model_list_merges_bridge_and_known_fast_models(monkeypatch):
    monkeypatch.setattr(models, "_rows", lambda provider, params=None: [{"id": "deepseek-v4.1-flash"}, {"id": "brand-new-model"}])
    offers = models.list_models("opencodego")
    ids = [o.id for o in offers]
    assert ids[0] == "deepseek-v4.1-flash-fast" and ids[1] == "deepseek-v4.1-flash"
    assert offers[0].title == "DeepSeek V4.1 Flash Fast" and offers[1].title == "DeepSeek V4.1 Flash"
    assert "brand-new-model" in ids and len(ids) == len(set(ids))


def test_no_key_falls_back_to_local_bridge(monkeypatch):
    monkeypatch.setattr(models, "CONFIG", {})
    monkeypatch.setattr(models, "CHOICE", {})
    monkeypatch.setattr(models, "bridge_up", lambda timeout=0.6: False)
    with pytest.raises(ModelError):
        models.pick("")
    monkeypatch.setattr(models, "bridge_up", lambda timeout=0.6: True)
    assert models.pick("") == ("opencodego", "deepseek-v4.1-flash-fast")
    # A keyed provider with a default model still wins over the bridge when one is configured.
    key = models.PROVIDERS["deepseek"].key
    monkeypatch.setattr(models, "CONFIG", {key: "k"})
    assert models.pick("") == ("deepseek", models.PROVIDERS["deepseek"].model)


def test_a_windows_cmd_shim_is_run_through_cmd_exe_with_quoted_arguments(monkeypatch):
    monkeypatch.setattr(generalist.sys, "platform", "win32")
    argv = generalist._argv(r"C:\Program Files\nodejs\codex.cmd", ["exec", "--json", "-C", r"C:\Temp\zerodive bridge", "-"])
    assert argv[0].lower().endswith("cmd.exe") and argv[1:4] == ["/d", "/s", "/c"]
    command = argv[4]
    assert '"C:\\Program Files\\nodejs\\codex.cmd"' in command and '"C:\\Temp\\zerodive bridge"' in command
    assert "exec --json -C" in command
    # A real executable is started directly, without a shell.
    monkeypatch.setattr(generalist.sys, "platform", "linux")
    assert generalist._argv("/usr/bin/hermes", ["chat"]) == ["/usr/bin/hermes", "chat"]
