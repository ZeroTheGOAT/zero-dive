"""The first-action benchmark: a fixed protocol that sends the real first-turn prompt, times the first
acting line of the reply, and adds up rounds for the settings page."""
import time

import pytest

from zerodive import agent, first_action as benchmark
from zerodive.models import ModelError, Timing


class Fake:
    """A model that answers from a script. One reply (text, or an exception to raise) per request."""
    spec, title, effort, scale, swap, vision, thinking = "opencodego:demo", "Demo Model", "", "1000", False, True, False

    def __init__(self, replies=(), pause=0.0, usage=None):
        self.replies, self.pause, self.calls = list(replies), pause, []
        self.usage = usage or {"ttft": 120.0, "tokens_in": 5000, "cached": 3600, "tokens_out": 30}
        self.timing = Timing()

    def stream(self, system, text, image="", max_tokens=1200, tries=4, earlier=(), think=True):
        self.calls.append({"system": system, "text": text, "image": image, "max_tokens": max_tokens, "think": think})
        reply = self.replies.pop(0) if self.replies else 'click "Save"\ndone "ok"\n'
        self.timing = Timing(first=self.usage["ttft"], tokens_in=self.usage["tokens_in"],
                             tokens_cached=self.usage["cached"], tokens_out=self.usage["tokens_out"])
        if isinstance(reply, Exception):
            raise reply
        if self.pause:
            time.sleep(self.pause)
        for line in reply.splitlines(keepends=True):
            yield line


def case(i=0):
    return benchmark.CASES[i]


# --- one task -----------------------------------------------------------------------------
def test_the_first_acting_line_is_timed_not_the_notes_before_it():
    m = Fake(['say "Opening it now"\nlook\ngoal "open notepad"\nopen notepad\ndone "ok"\n'], pause=0.05)
    res = benchmark.run_case(m, "SYSTEM", case(0))
    assert res["valid"] is True and res["first_ms"] is not None and res["first_ms"] >= 50
    assert res["action"] == "open notepad"             # say, look, goal and done are not acting lines
    assert res["error"] == "" and res["ttft_ms"] == 120.0
    assert (res["tokens_in"], res["cached"], res["tokens_out"]) == (5000, 3600, 30)


def test_the_first_action_wins_even_if_a_quick_action_comes_first():
    m = Fake(['click 930,822\nopen notepad\n'])
    res = benchmark.run_case(m, "SYSTEM", case(0))
    assert res["valid"] is True and res["action"] == "click 930,822"
    # A press is a real action, so a needless "press escape" before the work counts, as it does in a real task.
    assert benchmark.run_case(Fake(['press escape\nlook\nopen notepad\n']), "SYSTEM", case(0))["action"] == "press escape"


def test_a_reply_without_an_action_is_not_counted():
    m = Fake(['say "I cannot do that"\nlook\ndone "nothing"\n'])
    res = benchmark.run_case(m, "SYSTEM", case(0))
    assert res["valid"] is False and res["first_ms"] is None and res["error"] == "no action in the reply"


def test_a_line_that_does_not_parse_is_reported_and_a_later_action_still_counts():
    bad = benchmark.run_case(Fake(['click "Save\n']), "SYSTEM", case(1))
    assert bad["valid"] is False and "not understood" in bad["error"]
    mixed = benchmark.run_case(Fake(['wibble wobble "unclosed\nclick "Save"\n']), "SYSTEM", case(1))
    assert mixed["valid"] is True and mixed["action"] == 'click "Save"' and mixed["error"] == ""


def test_a_model_error_is_recorded_not_raised():
    res = benchmark.run_case(Fake([ModelError("The AI model is busy", 429)]), "SYSTEM", case(0))
    assert res["valid"] is False and "busy" in res["error"] and res["first_ms"] is None


# --- the prompt is the real one -----------------------------------------------------------
def test_the_benchmark_sends_the_exact_first_turn_prompt_of_a_real_task(monkeypatch):
    def no_desktop(*a, **kw):
        raise AssertionError("the benchmark must not read the real desktop")
    monkeypatch.setattr(agent.desktop, "windows", no_desktop)
    m = Fake()
    res = benchmark.run_case(m, agent.system_prompt(m), case(0))
    assert res["valid"] is True
    sent = m.calls[0]
    assert sent["system"] == agent.system_prompt(m, False)
    assert sent["text"] == benchmark.build_text(m, case(0))
    assert sent["image"] == "" and sent["think"] is False and sent["max_tokens"] == 1200
    assert 'Window in front: "Documents - File Explorer" (explorer.exe)' in sent["text"]
    assert "Other windows:" not in sent["text"] and "Minimized windows:" not in sent["text"]
    assert "Open Notepad." in sent["text"] and 'button "Back"' in sent["text"]


def test_every_case_builds_a_sensible_screen_and_task():
    m = Fake()
    texts = {c["id"]: benchmark.build_text(m, c) for c in benchmark.CASES}
    assert len(texts) == 4
    assert 'button "Save"' in texts["click"] and "Click the Save button." in texts["click"]
    assert 'edit "Name" (focused)' in texts["type"] and 'Type "hello world" into the Name field.' in texts["type"]
    assert 'listitem "Today - Invoice from Acme"' in texts["scroll"] and 'listitem "Monday - Lunch on Friday?"' in texts["scroll"]
    assert "Scroll down in the message list" in texts["scroll"]
    assert all("Other windows:" not in t for t in texts.values())


def test_the_screen_reader_prompt_is_used_when_asked(monkeypatch):
    m = Fake()
    state = benchmark.run(m, rounds=1, cases=[case(0)], blind=True)
    assert state["rounds"][0]["cases"][0]["valid"] is True
    assert all(c["system"] == agent.system_prompt(m, True) for c in m.calls)
    assert agent.BLIND.strip()[:30] in m.calls[0]["system"]


# --- a whole run --------------------------------------------------------------------------
def test_a_run_has_one_uncounted_warmup_then_rounds_and_a_summary():
    m = Fake(pause=0.005)
    events = []
    state = benchmark.run(m, rounds=3, progress=events.append)
    assert len(m.calls) == 1 + 3 * len(benchmark.CASES) == 13
    assert [e["event"] for e in events] == ["start", "warmup"] + ["case", "case", "case", "case", "round"] * 3 + ["done"]
    assert events[-1]["state"] is state
    assert state["protocol"] == benchmark.PROTOCOL == "first-action-v1"
    assert state["error"] == "" and state["model"] == "opencodego:demo" and state["rounds_requested"] == 3
    assert state["warmup"]["valid"] is True and len(state["rounds"]) == 3
    assert [r["round"] for r in state["rounds"]] == [1, 2, 3]
    assert all(len(r["cases"]) == 4 and r["median_ms"] is not None for r in state["rounds"])
    s = state["summary"]
    assert (s["valid"], s["total"]) == (12, 12) and s["errors"] == []      # the warm-up is never counted
    assert s["median_ms"] >= 5 and s["p90_ms"] >= s["median_ms"] and s["ttft_median_ms"] == 120.0
    assert (s["tokens_in"], s["cached"], s["cached_pct"]) == (60000, 43200, 72.0)
    assert len(s["round_medians_ms"]) == 3 and all(x is not None for x in s["round_medians_ms"])


def test_failures_are_kept_in_their_round_but_left_out_of_the_timings():
    replies = ['open notepad\n']                                          # the warm-up
    for _ in range(3):                                                   # open, click, type, scroll
        replies += ['open notepad\n', 'click 930,822\n', ModelError("it sent an empty answer"), 'scroll 800,520 down 3\n']
    state = benchmark.run(Fake(replies), rounds=3)
    round1 = state["rounds"][0]["cases"]
    assert [c["valid"] for c in round1] == [True, True, False, True]
    assert "empty answer" in round1[2]["error"] and round1[2]["first_ms"] is None
    s = state["summary"]
    assert (s["valid"], s["total"]) == (9, 12) and s["errors"] == ["it sent an empty answer"]
    assert s["tokens_in"] == 9 * 5000                                    # only measured actions count toward the cache rate


def test_stopping_ends_the_run_early_and_keeps_what_was_measured():
    calls = {"n": 0}

    def stop_after_two_checks():
        calls["n"] += 1
        return calls["n"] > 2                                            # let the warm-up and one task run
    m = Fake()
    events = []
    state = benchmark.run(m, rounds=3, progress=events.append, should_stop=stop_after_two_checks)
    assert len(m.calls) == 2 and state["error"] == "Stopped."
    assert state["summary"]["total"] == 1 and state["summary"]["valid"] == 1
    assert len(state["rounds"]) == 1 and len(state["rounds"][0]["cases"]) == 1 and state["rounds"][0]["median_ms"] is not None
    assert [e["event"] for e in events] == ["start", "warmup", "case", "round", "done"]
    assert events[-1]["state"] is state

    stopped = benchmark.run(Fake(), should_stop=lambda: True)
    assert stopped["error"] == "Stopped." and stopped["summary"]["median_ms"] is None and stopped["rounds"] == []


# --- adding up ----------------------------------------------------------------------------
def test_p90_is_the_nearest_rank_value():
    assert benchmark.p90([]) is None and benchmark.p90([5]) == 5
    assert benchmark.p90([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) == 9
    assert benchmark.p90([500, 100, 400, 200, 300]) == 500


def test_round_medians_and_the_summary_are_plain_medians_and_p90():
    def c(ms, ok=True, tin=1000, cached=800):
        return {"id": "x", "first_ms": ms, "valid": ok, "ttft_ms": None if ms is None else ms / 2,
                "tokens_in": tin if ok else 0, "cached": cached if ok else 0, "error": "" if ok else "no action in the reply"}
    state = {"rounds": [
        {"round": 1, "cases": [c(100), c(200), c(300), c(400)]},
        {"round": 2, "cases": [c(150), c(250), c(None, False), c(350)]},
        {"round": 3, "cases": [c(None, False), c(None, False), c(None, False), c(None, False)]},
    ]}
    s = benchmark.summarize(state)
    assert state["summary"] is s
    assert s["valid"] == 7 and s["total"] == 12
    assert s["median_ms"] == 250.0 and s["p90_ms"] == 400.0 and s["ttft_median_ms"] == 125.0
    assert s["tokens_in"] == 7000 and s["cached"] == 5600 and s["cached_pct"] == 80.0
    assert s["errors"] == ["no action in the reply"]
    empty = benchmark.summarize({"rounds": [{"round": 1, "cases": [c(None, False)]}]})["median_ms"] is None
    assert empty and benchmark.summarize({"rounds": []})["total"] == 0


# --- the desktop profile --------------------------------------------------------------------
def _real_scene():
    from zerodive.eyes import Scene
    from zerodive.window import Window
    win = Window(**{f: {"hwnd": 7, "title": "Real window - Notes", "exe": "notepad.exe", "cls": "Notepad", "pid": 5, "rect": (0, 0, 1200, 800)}[f]
                     for f in Window.__dataclass_fields__})
    return Scene(win, [], truncated=False, readable=True, taken=0.0)


def test_the_desktop_profile_reads_the_real_scene_and_counts_that_time(monkeypatch):
    monkeypatch.setattr(agent.desktop, "windows", lambda minimized=False: [])
    scene, reads = _real_scene(), []

    def reader():
        reads.append(1)
        time.sleep(0.03)
        return scene
    m = Fake()
    state = benchmark.run(m, rounds=1, cases=[case(0)], profile="desktop", reader=reader)
    first = state["rounds"][0]["cases"][0]
    assert state["profile"] == "desktop" and len(reads) == 2          # warm-up + round 1
    assert first["scene_ms"] >= 30 and first["first_ms"] >= first["scene_ms"] and first["valid"] is True
    assert 'Window in front: "Real window - Notes"' in m.calls[0]["text"]
    assert "Other windows:" not in m.calls[0]["text"]
    s = state["summary"]
    assert s["scene_median_ms"] >= 30 and s["model_median_ms"] <= s["median_ms"] and s["total"] == 1
    assert state["warmup"]["scene_ms"] >= 30


def test_the_desktop_profile_uses_a_control_only_reader_and_closes_it(monkeypatch):
    monkeypatch.setattr(agent.desktop, "windows", lambda minimized=False: [])
    made = []

    class FakeEyes:
        def __init__(self, screen=True):
            self.screen, self.closed, self.calls = screen, False, 0
            made.append(self)

        def scene(self, *a, **kw):
            self.calls += 1
            return _real_scene()

        def close(self):
            self.closed = True
    monkeypatch.setattr(benchmark, "Eyes", FakeEyes)
    state = benchmark.run(Fake(), rounds=1, cases=[case(0), case(1)], profile="desktop")
    assert len(made) == 1 and made[0].screen is False and made[0].closed is True and made[0].calls == 3
    assert state["summary"]["valid"] == 2 and state["error"] == ""


def test_the_model_profile_does_not_read_a_screen_and_unknown_profiles_are_rejected():
    state = benchmark.run(Fake(), rounds=1, cases=[case(0)])
    assert state["profile"] == "model" and state["rounds"][0]["cases"][0]["scene_ms"] == 0.0
    assert state["summary"]["scene_median_ms"] == 0.0 and state["summary"]["model_median_ms"] == state["summary"]["median_ms"]
    with pytest.raises(ValueError):
        benchmark.run(Fake(), rounds=1, cases=[case(0)], profile="elsewhere")


# --- saved results ------------------------------------------------------------------------
def test_results_are_saved_and_loaded_and_other_files_are_ignored(tmp_path):
    state = benchmark.run(Fake(), rounds=1, cases=[case(0), case(1)])
    path = tmp_path / "logs" / "benchmark.json"
    benchmark.save(path, state)
    assert benchmark.load(path) == state
    assert benchmark.load(tmp_path / "missing.json") is None
    (tmp_path / "other.json").write_text('{"protocol": "something-else", "summary": {}}', encoding="utf-8")
    assert benchmark.load(tmp_path / "other.json") is None
    (tmp_path / "broken.json").write_text("not json", encoding="utf-8")
    assert benchmark.load(tmp_path / "broken.json") is None
    (tmp_path / "running.json").write_text('{"protocol": "first-action-v1", "summary": null}', encoding="utf-8")
    assert benchmark.load(tmp_path / "running.json") is None
    benchmark.save(tmp_path, state)                                      # a path that cannot be written must not raise
