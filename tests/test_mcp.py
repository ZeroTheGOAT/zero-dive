"""ZeroDive as the tool of another program, with a pretend screen. No desktop input and no model."""
import io
import json
import time
from types import SimpleNamespace

import pytest

from test_goal import control
from test_select import page  # noqa: F401 - a fixture
from zerodive import mcp
from zerodive.eyes import Scene


@pytest.fixture
def desk(page):  # noqa: F811
    r, _, _ = page("")
    d = mcp.Desk.__new__(mcp.Desk)
    d.runner, d.eyes, d.hands, d.only = r, r.eyes, r.hands, ""
    window = r.eyes.scene().window
    d.lines = ["Oven 2 is cold"]
    began = time.perf_counter()
    r.eyes.scene = lambda *a, **k: Scene(window, [control(n, "text", x, (0, 30 * n, 200, 30 * n + 20)) for n, x in enumerate(
        [f"00:{time.perf_counter() - began:05.2f}", *d.lines], 1)], taken=time.perf_counter())
    r.hands.sleep = lambda s: d.pause(s)
    r.hands.check = lambda: None
    d.pause = lambda s: time.sleep(min(s, 0.01))
    r.look()
    return d


def test_watching_ends_with_the_new_line_and_not_with_the_clock(desk):
    began = time.perf_counter()

    def pause(s):
        time.sleep(0.01)
        if time.perf_counter() - began > 0.3 and len(desk.lines) == 1:
            desk.lines.append("Oven 2 is hot")
    desk.pause = pause
    out = desk._watch(5)
    assert "Oven 2 is hot" in out.note and "00:" not in out.note.split("(near")[0] and 0.25 < time.perf_counter() - began < 2


def test_what_came_while_the_other_program_was_thinking_ends_it_at_once(desk):
    desk.lines.append("Oven 2 is hot")
    began = time.perf_counter()
    assert "Oven 2 is hot" in desk._watch(5).note and time.perf_counter() - began < 1


def test_a_clock_alone_is_nothing_new(desk):
    assert "nothing new" in desk._watch(0.4).note


def test_messages_are_answered_and_others_left_alone():
    asked = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}, {"method": "notifications/initialized"}, {"id": 2, "method": "ping"},
             {"id": 3, "method": "nothing/known"}, {"id": 4, "method": "tools/call", "params": {"name": "steps", "arguments": {"lines": "click #1"}}}]
    told = []

    def call(name, given):
        raise RuntimeError("private words")
    mcp.serve(SimpleNamespace(call=call, hands=SimpleNamespace(stop=lambda why: None)), io.StringIO("not json\n" + "".join(json.dumps(x) + "\n" for x in asked)), lambda line: told.append(json.loads(line)))
    assert [x["id"] for x in told] == [1, 2, 3, 4]
    assert told[0]["result"]["protocolVersion"] == "2025-03-26" and told[2]["error"]["code"] == -32601
    assert told[3]["result"]["isError"] and "private words" not in json.dumps(told[3])


@pytest.mark.parametrize("taken_back", [True, False])
def test_a_setting_that_the_program_took_back_is_told_and_nothing_final_is_done(desk, monkeypatch, taken_back):
    r, state, done = desk.runner, {"now": "off"}, []
    window = r.eyes.scene().window
    r.eyes.scene = lambda *a, **k: Scene(window, [control(1, "checkbox", "Extra rinse", (0, 0, 90, 20)), control(2, "button", "Start", (0, 40, 90, 60)), control(3, "text", "Free", (0, 80, 90, 99))],
                                         taken=time.perf_counter())
    plain = r.eyes.scene

    def scene(*a, **k):
        s = plain()
        s.controls[0].state = state["now"]
        return s
    r.eyes.scene = scene

    def run(a):
        done.append(a.verb)
        if a.verb == "set":
            state["now"] = "on"
        return mcp.Result("ok")
    monkeypatch.setattr(mcp, "hides", lambda s: False)
    monkeypatch.setattr(r, "run", run)
    monkeypatch.setattr(r, "settle", lambda s: state.update(now="off") if taken_back else None)
    r.look()
    first = desk.steps('set "Extra rinse" on')[0]["text"]
    assert ('was set to "on" and is "off" now' in first) == taken_back
    second = desk.steps('when "Free" click "Start"')[0]["text"]
    assert ("when" in done) != taken_back and ("not done" in second) == taken_back
