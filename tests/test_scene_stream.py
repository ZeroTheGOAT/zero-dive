"""Live observation, proof-scene reuse and the speed tweaks: the loop reuses scenes it already has,
the background observer only hands out reads from after the last input, and a refused look stays refused."""
import threading
import time

import pytest
from test_goal import Hands, control, make  # noqa: F401 - make is a fixture

from zerodive import agent as agent_module
from zerodive.eyes import Scene
from zerodive.scene_stream import SceneStream, Snapshot
from zerodive.runner import Runner
from zerodive.script import parse
from zerodive.window import Window


def window(hwnd=1, title="Doc - Editor"):
    return Window(**{f: {"hwnd": hwnd, "title": title, "exe": "editor.exe", "cls": "Edit", "pid": 42, "rect": (0, 0, 1000, 700)}[f]
                     for f in Window.__dataclass_fields__})


def rich_scene(hwnd=1, name="Start", taken=None):
    """A readable scene with enough buttons that Watch does not need the screen pixels."""
    controls = [control(i, "button", f"{name} {i}", (10 + i * 60, 10, 60 + i * 60, 40)) for i in range(1, 10)]
    return Scene(window(hwnd), controls, truncated=False, readable=True, taken=time.perf_counter() if taken is None else taken)


class FakeHands(Hands):
    meddled = False
    sent = 0

    def give_way(self):
        return None

    def regain(self):
        return None


class FakeScreen:
    """No real pixels: painted shapes are not found, and text has no colour."""

    def thumb(self, rect):
        return None

    def crop(self, rect, fresh=False):
        import numpy as np
        return np.zeros((max(1, rect[3] - rect[1]), max(1, rect[2] - rect[0]), 3), dtype=np.uint8), tuple(rect)


class FakeEyes:
    def __init__(self, *scenes):
        self.queue, self.reads, self.read_times = list(scenes), 0, []
        self.screen = FakeScreen()

    def scene(self, timeout: float = 0.6, hwnd: int = 0):
        self.reads += 1
        self.read_times.append(timeout)
        item = self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]
        if isinstance(item, Exception):
            raise item
        return Scene(item.window, list(item.controls), item.truncated, item.readable, time.perf_counter()) if item.taken is None else item

    def close(self):
        pass


@pytest.fixture
def fake_desktop(monkeypatch):
    from zerodive.system import desktop
    monkeypatch.setattr(desktop, "windows", lambda minimized=False: [])
    monkeypatch.setattr(desktop, "foreground", lambda: 1)
    monkeypatch.setattr(desktop, "pid_of", lambda hwnd: 42 if hwnd == 1 else 0)
    monkeypatch.setattr(desktop, "OWN_PIDS", set())


def runner_with(*scenes):
    r = Runner(FakeEyes(*scenes), FakeHands())
    r._awake |= {1}
    return r, r.eyes


# --- the background observer ---------------------------------------------------------------
def wait_for(cond, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.005)
    return cond()


def test_the_stream_keeps_its_newest_scene_and_reports_reads():
    eyes = FakeEyes(rich_scene(name="A"), rich_scene(name="B"))
    stream = SceneStream(eyes=eyes, interval=0.005, max_age=1.0).start().resume()
    try:
        assert wait_for(lambda: stream.reads >= 3)
        snap = stream.latest()
        assert isinstance(snap, Snapshot) and snap.started <= snap.ended and snap.scene.window.hwnd == 1
        stats = stream.stats()
        assert stats["reads"] >= 3 and stats["reused_stream"] == 0 and stats["reused_proof"] == 0
        stream.use("stream")
        stream.use("proof")
        assert stream.stats()["reused_stream"] == 1 and stream.stats()["reused_proof"] == 1
    finally:
        stream.close()


def test_a_snapshot_read_before_an_input_is_never_handed_out():
    eyes = FakeEyes(rich_scene())
    stream = SceneStream(eyes=eyes, interval=0.02, max_age=1.0).start().resume()
    try:
        assert wait_for(lambda: stream.latest() is not None)
        stream.invalidate()                       # an action just touched the desktop
        readings = stream.reads
        assert stream.latest() is None            # the snapshot in hand is older than the input
        assert wait_for(lambda: stream.latest() is not None)
        assert stream.reads > readings
        assert stream.latest().started >= stream._not_before
    finally:
        stream.close()


def test_an_old_snapshot_is_not_handed_out():
    eyes = FakeEyes(rich_scene())
    stream = SceneStream(eyes=eyes, interval=0.5, max_age=0.05).start().resume()
    try:
        assert wait_for(lambda: stream.latest() is not None)
        time.sleep(0.08)
        assert stream.latest() is None            # too old to stand for the screen now
    finally:
        stream.close()


def test_pausing_stops_reading_and_resuming_starts_fresh():
    eyes = FakeEyes(rich_scene())
    stream = SceneStream(eyes=eyes, interval=0.005, max_age=5.0).start().resume()
    try:
        assert wait_for(lambda: stream.reads >= 2)
        stream.pause()
        time.sleep(0.05)                          # a read already in flight may still finish
        paused_at = stream.reads
        time.sleep(0.05)
        assert stream.reads == paused_at
        stream.resume()
        assert stream.latest() is None            # what was read before the pause is stale on resume
        assert wait_for(lambda: stream.latest() is not None)
        assert stream.reads > paused_at
    finally:
        stream.close()


def test_a_reader_error_does_not_end_the_stream():
    eyes = FakeEyes(RuntimeError("UI Automation is busy"), rich_scene())
    stream = SceneStream(eyes=eyes, interval=0.005, max_age=1.0).start().resume()
    try:
        assert wait_for(lambda: stream.latest() is not None)
        assert eyes.reads >= 2
    finally:
        stream.close()


def test_closing_stops_the_thread_and_an_own_reader(monkeypatch):
    closed, made = [], []

    class OwnEyes(FakeEyes):
        def __init__(self):
            super().__init__(rich_scene())
            made.append(self)

        def close(self):
            closed.append(self)

    monkeypatch.setattr("zerodive.scene_stream.Eyes", lambda screen=True: OwnEyes())
    with SceneStream(interval=0.005, max_age=1.0) as stream:
        assert wait_for(lambda: stream.latest() is not None)
    assert made and closed == made and not stream._thread


# --- reusing the scene the runner has already read ---------------------------------------------
def test_the_proof_scene_stands_in_for_a_second_identical_read(fake_desktop):
    r, eyes = runner_with(rich_scene(name="fresh"))
    proof = rich_scene(name="proven")
    r.proof = (proof, time.perf_counter())
    got = r.look()
    assert got is proof and r.used_prefetched == "proof" and eyes.reads == 0
    assert r.seen is proof


def test_a_prefetched_snapshot_is_preferred_to_the_proof_scene(fake_desktop):
    r, eyes = runner_with(rich_scene(name="fresh"))
    r.proof = (rich_scene(name="proven"), time.perf_counter())
    snap = rich_scene(name="streamed")
    got = r.look(prefetched=snap)
    assert got is snap and r.used_prefetched == "stream" and eyes.reads == 0


def test_an_old_or_other_window_proof_scene_is_not_reused(fake_desktop):
    r, eyes = runner_with(rich_scene(name="fresh"))
    r.proof = (rich_scene(name="stale", taken=time.perf_counter() - r.FRESH - 0.5), time.perf_counter())
    assert r.look() is not r.proof[0] and r.used_prefetched == "" and eyes.reads == 1
    r.proof = (rich_scene(hwnd=9, name="elsewhere"), time.perf_counter())
    got = r.look()
    assert got.window.hwnd == 1 and r.used_prefetched == "" and eyes.reads == 2


def test_when_the_user_took_the_mouse_the_screen_is_read_again(fake_desktop):
    r, eyes = runner_with(rich_scene(name="fresh"))
    r.proof = (rich_scene(name="proven"), time.perf_counter())
    r.hands.meddled = True
    got = r.look()
    assert got is not r.proof[0] and r.used_prefetched == "" and eyes.reads == 1 and r.hands.meddled is False


def test_a_browser_that_was_never_awake_still_gets_its_first_read(fake_desktop):
    r, eyes = runner_with(rich_scene(name="fresh"))
    r._awake.clear()
    win = Window(**{**window().__dict__, "cls": "Chrome_WidgetWin_1", "exe": "chrome.exe"})
    sparse = Scene(win, [control(i, "button", f"B{i}") for i in range(1, 4)], truncated=False, readable=True, taken=time.perf_counter())
    r.proof = (sparse, time.perf_counter())
    got = r.look()
    assert got is not sparse and r.used_prefetched == "" and eyes.reads >= 1


def test_an_uncertain_read_is_noted_and_a_successful_expectation_returns_its_scene(fake_desktop):
    seen = rich_scene(name="seen")
    good = rich_scene(name="good")
    r, _ = runner_with(seen, good)
    r.proof = None
    result = r._until(lambda s: s.controls[0].name == "good 1", 1.0, "confirmed", "not true")
    assert result.status == "ok" and result.scene is not None and result.scene.controls[0].name == "good 1"
    assert r.proof is not None and r.proof[0] is result.scene


def test_is_news_can_use_the_scene_that_proved_it():
    r = Runner.__new__(Runner)
    r.seen = Scene(window(), [control(1, "text", "3 guesses left")])
    r.closed = (0, "")
    r.eyes = type("E", (), {"scene": lambda self: (_ for _ in ()).throw(AssertionError("must not read again"))})()
    now = Scene(window(), [control(1, "text", "2 guesses left")])
    assert r.is_news(parse('expect "2 guesses left"'), now) is True
    assert r.is_news(parse('expect "3 guesses left"'), Scene(window(), [control(1, "text", "3 guesses left")])) is False


# --- the loop uses the observer ------------------------------------------------------------------
class FakeLive:
    def __init__(self, snapshot=None):
        self.snapshot, self.calls, self.used = snapshot, [], []

    def start(self):
        self.calls.append("start")
        return self

    def resume(self):
        self.calls.append("resume")

    def pause(self):
        self.calls.append("pause")

    def invalidate(self):
        self.calls.append("invalidate")

    def latest(self):
        return self.snapshot

    def use(self, kind):
        self.used.append(kind)

    def stats(self):
        return {"reads": 1, "reused_stream": len(self.used), "reused_proof": 0}


def test_the_agent_turns_the_observer_on_for_a_task_and_pauses_it_after(make):  # noqa: F811
    a = make('click "Button 1"\ndone "ok"\n')
    live = FakeLive()
    a.live_on = True
    import zerodive.agent as mod
    made = []
    original = mod.SceneStream
    mod.SceneStream = lambda: (made.append(1), live)[1]
    try:
        a.run("press button 1")
    finally:
        mod.SceneStream = original
    assert made == [1] and a.live_running is False
    assert live.calls[0] in ("start", "resume") and live.calls[-1] == "pause"
    assert live.calls.count("invalidate") >= 2       # before and after the input
    assert "resume" in live.calls


def test_a_scene_the_observer_already_read_goes_straight_to_the_model(make):  # noqa: F811
    a = make('done "ok"\n')
    snap = Snapshot(rich_scene(), time.perf_counter() - 0.2, time.perf_counter() - 0.05, 1)
    live = FakeLive(snap)
    a.live_on = True
    seen = []

    def look(prefetched=None):
        seen.append(prefetched)
        a.runner.seen = prefetched or rich_scene()
        a.runner.used_prefetched = "stream" if prefetched is not None else ""
        return a.runner.seen
    a.runner.look = look
    import zerodive.agent as mod
    original = mod.SceneStream
    mod.SceneStream = lambda: live
    try:
        a.run("what is this?")
    finally:
        mod.SceneStream = original
    assert seen and all(x is snap.scene for x in seen) and live.used == ["stream"] * len(seen)


def test_a_refused_look_does_not_settle_or_ask_for_a_picture_again_by_itself(make):  # noqa: F811
    a = make('look\n', 'done "ok"\n')
    a._must_see = True                            # the first call carries a screenshot
    a.run("press button 1")
    asked = [image for _, image, _ in a.model.asked]
    assert asked == [True, False]                 # "look brings nothing new" is not followed by another screenshot
    assert a.eyes.screen.taken == 1


def test_the_prompt_starts_with_the_first_action_and_plans_by_name():
    system = agent_module.SYSTEM
    assert "Do not open with press escape or look unless" in system
    assert "put every step you are sure of in the same reply" in system
    text = agent_module.prompt_for("", "t", "", "", "Screen now:\nx", False)
    assert text.startswith("Task: t") and text.endswith("Your actions:")


def test_a_cut_off_reply_runs_only_whole_lines_and_asks_for_the_rest(make):  # noqa: F811
    from zerodive.models import IncompleteReply
    a = make('done "ok"\n')
    calls = {"n": 0}
    real = a.model.stream

    def stream(*args, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            yield 'click "Button 1"\nclick 2'          # the second line never gets its newline
            raise IncompleteReply("the reply ended before the last command was complete")
        yield from real(*args, **kw)
    a.model.stream = stream
    res = a.run("press button 1")
    assert res.status == "done" and a.out.actions == 1 and len(a.out.history) == 1
    assert calls["n"] == 2 and len(a.model.asked) == 1          # the wrapper answered the cut-off first turn itself
    assert "the reply ended before the last command was complete" in a.model.asked[0][0]
    assert "Only the recorded steps ran. Recheck the current state and send the next complete line only." in a.model.asked[0][0]
