"""UI polish: green "On" statuses in the settings, the bar's quiet-minute shrink, and the ongoing-task bubble."""
import queue
import time
from types import SimpleNamespace

import numpy as np
import pytest

from zerodive import taskbubble
from zerodive.app import App
from zerodive.panel import Panel


# --- settings: status colours and the removed Close row ---------------------------------------------
def test_an_on_setting_is_green_and_off_stays_gray():
    from zerodive import panel as panel_module
    assert Panel._value_colour("On") == panel_module.ON
    assert Panel._value_colour("On \u00b7 Codex") == panel_module.ON
    assert Panel._value_colour("On \u00b7 Hermes") == panel_module.ON
    for plain in ("Off", "3 min", "Never", "Built-in", "Not run", "On this PC", "Ready", ""):
        assert Panel._value_colour(plain) == panel_module.DIM, plain
    assert panel_module.ON != panel_module.DIM and panel_module.ON != panel_module.BLUE


# --- the bar's automatic shrink ---------------------------------------------------------------------
def shrink_app():
    app = App.__new__(App)
    app.unit = 2.0
    app.full_wide, app.small_wide = 600, 232
    app.wide, app.x, app.y = 600, 1000, 100
    app.home, app.away, app.dragged = (1000, 100), False, False
    app.shrink, app.last_used = 0.0, 1000.0
    app.over = app.busy = app.draft = app.collapsed = False
    app.waiting, app.typing, app.card_high, app.words, app.hint = "", 0.0, 0, "", ""
    app.panel = SimpleNamespace(shown=False)
    app.layouts, app.places = [], []
    app._compact_layout = lambda compact: (setattr(app, "_compact_now", compact), app.layouts.append(compact))
    app._place = lambda: app.places.append((app.x, app.wide))
    return app


def test_the_bar_stays_full_until_a_quiet_minute_has_passed():
    app = shrink_app()
    assert app._shrink_wanted(1000.0) == 0.0 and app.last_used == 1000.0
    assert app._shrink_wanted(1059.9) == 0.0
    assert app._shrink_wanted(1060.0) == 1.0


@pytest.mark.parametrize("flag,value", [("over", True), ("busy", True), ("waiting", "ask"), ("typing", 1000.0),
                                        ("draft", True), ("card_high", 120), ("hint", "Talk to ZeroDive")])
def test_any_use_keeps_the_bar_full_and_restarts_the_minute(flag, value):
    app = shrink_app()
    setattr(app, flag, value)
    app.last_used = 0.0
    assert app._shrink_wanted(5000.0) == 0.0
    assert app.last_used == 5000.0
    setattr(app, flag, False if flag not in ("waiting", "hint") else "")
    assert app._shrink_wanted(5059.0) == 0.0 and app._shrink_wanted(5060.0) == 1.0


def test_stale_partial_words_do_not_stop_the_fold_but_fresh_words_restart_the_minute():
    app = shrink_app()
    app.words = "leftover transcript"
    assert app._shrink_wanted(1061.0) == 1.0             # a partial word that never cleared does not hold the bar open
    app.subtitles, app.words = True, ""
    app._show_status = lambda: None
    before = time.perf_counter()
    App._partial(app, "half a sentence")
    assert app.words == "half a sentence" and before <= app.last_used <= time.perf_counter()
    fresh = app.last_used
    App._partial(app, "")
    assert app.words == "" and app.last_used == fresh    # clearing words is not new activity


def test_the_shortcuts_minimize_choice_folds_the_bar_even_during_a_task_until_the_pointer_opens_it():
    app = shrink_app()
    app.collapsed, app.busy, app.last_used = True, True, 1000.0
    assert app._shrink_wanted(1001.0) == 1.0             # folded at once, without waiting for the minute
    app.over = True                                      # pointing at the pill opens it again
    assert app._shrink_wanted(1001.0) == 0.0 and app.last_used == 1001.0


def test_open_settings_or_card_keep_the_bar_full():
    app = shrink_app()
    app.last_used = 0.0
    app.panel.shown = True
    assert app._shrink_wanted(5000.0) == 0.0 and app.last_used == 5000.0
    app.panel.shown, app.card_high, app.last_used = False, 100, 0.0
    assert app._shrink_wanted(5000.0) == 0.0 and app.last_used == 5000.0


def test_the_bar_folds_into_a_centred_pill_and_back_under_the_mouse():
    app = shrink_app()
    centre = app.x + app.wide / 2
    t0 = 1061.0
    app._shrink_tick(t0)                                # a fold starts: time-based cubic ease-out over FOLD_SECONDS
    assert app.shrink == 0.0 and app.wide == 600 and app._shrink_anim is not None
    app._shrink_tick(t0 + App.FOLD_SECONDS / 2)         # half-way in time is most of the way in distance (ease-out)
    assert 0.7 < app.shrink < 0.95 and 232 < app.wide < 600
    assert app.x + app.wide / 2 == pytest.approx(centre)
    app._shrink_tick(t0 + App.FOLD_SECONDS)
    assert app.shrink == 1.0 and app.wide == 232 and app.x == 1184
    assert app._compact_now is True and app.layouts[-1] is True and app._shrink_anim is None
    before = len(app.places)
    app._shrink_tick(t0 + App.FOLD_SECONDS + 0.02)      # nothing more to do while compact and idle
    assert len(app.places) == before and app._shrink_anim is None
    app.over = True                                     # the mouse reaches the pill: it opens again
    t1 = 1062.0
    app._shrink_tick(t1)
    app._shrink_tick(t1 + App.FOLD_SECONDS / 2)
    assert 0.05 < app.shrink < 0.3 and 232 < app.wide < 600
    assert app.x + app.wide / 2 == pytest.approx(centre)
    app._shrink_tick(t1 + App.FOLD_SECONDS)
    assert app.shrink == 0.0 and app.wide == 600 and app.x == 1000
    assert app._compact_now is False and app.layouts[-1] is False and app._shrink_anim is None
    assert app.last_used == t1 + App.FOLD_SECONDS       # hovering counts as use: a fresh minute starts on leaving


def test_a_fold_reverses_smoothly_when_the_pointer_arrives_mid_way():
    app = shrink_app()
    app._shrink_tick(1061.0)
    app._shrink_tick(1061.0 + App.FOLD_SECONDS / 2)
    mid = app.shrink
    assert 0.7 < mid < 0.95
    app.over = True                                     # target changes from compact back to full mid-fold
    app._shrink_tick(1061.0 + App.FOLD_SECONDS / 2 + 0.02)
    assert app._shrink_anim is not None and app._shrink_anim[1] == 0.0
    assert app.shrink == pytest.approx(mid)             # the new animation starts from where the fold was
    app._shrink_tick(1061.0 + App.FOLD_SECONDS + 0.2)
    assert app.shrink == 0.0 and app.wide == 600 and app._shrink_anim is None


def test_the_compact_pill_is_centred_on_the_full_bar_even_when_it_was_moved_aside():
    app = shrink_app()
    app.away, app.x = True, 2000                         # e.g. stepped aside for a drawing; keep its own centre
    app.shrink = 0.75
    app._apply_shrink()
    assert app.wide == 324 and app.x == 2000 + 300 - 162


def test_the_compact_layout_hides_every_full_bar_control_and_restores_the_close_slot():
    app = App.__new__(App)
    app.unit, app._compact_now, app.over = 2.0, False, False

    class W:
        def __init__(self, name):
            self.name, self.log = name, []

        def pack(self, **kw):
            self.log.append(("pack", kw.get("side"), kw.get("after")))

        def pack_forget(self):
            self.log.append(("forget",))

    (app.entry_box, app.button_sound, app.close_slot, app.button_stop, app.button_mic, app.button_expand,
     app.compact_label) = (W(n) for n in ("entry", "sound", "slot", "stop", "mic", "expand", "label"))
    widgets = (app.entry_box, app.button_sound, app.close_slot, app.button_stop, app.button_mic, app.button_expand, app.compact_label)
    App._compact_layout(app, True)
    assert app._compact_now is True
    assert ("forget",) in app.button_stop.log and ("forget",) in app.close_slot.log      # nothing from the full bar stays
    assert ("pack", "right", None) in app.button_expand.log and ("pack", "left", None) in app.compact_label.log
    before = sum(len(w.log) for w in widgets)
    App._compact_layout(app, True)                       # the same state again is a no-op
    assert sum(len(w.log) for w in widgets) == before
    App._compact_layout(app, False)
    assert ("pack", "right", None) in app.close_slot.log and ("pack", "left", None) in app.entry_box.log
    assert app.button_expand.log[-1] == ("forget",) and app.compact_label.log[-1] == ("forget",)


# --- the ongoing-task bubble ------------------------------------------------------------------------
def busy_app(**changes):
    app = SimpleNamespace(busy=True, general="", waiting="", doing="  Open   Notepad\tand type hello world ", task_since=100.0,
                          agent=SimpleNamespace(todo=[]), jobs=queue.Queue(), panel=SimpleNamespace(shown=False), typing=0.0,
                          paused=False, timer="", pondering=False)
    for name, value in changes.items():
        setattr(app, name, value)
    return app


def test_nothing_is_shown_when_no_task_is_ongoing():
    assert taskbubble.snapshot(busy_app(busy=False), 120.0) is None
    assert taskbubble.snapshot(busy_app(busy=False, waiting=""), 120.0) is None
    assert taskbubble.snapshot(busy_app(busy=False, general=""), 120.0) is None


def test_the_bubble_shows_the_task_status_time_and_subtasks():
    app = busy_app(agent=SimpleNamespace(todo=[("Open Notepad", True), ("Type hello world", False)]))
    snap = taskbubble.snapshot(app, 112.9)
    assert snap["task"] == "Open Notepad and type hello world"     # whitespace tidied
    assert snap["status"] == "Working\u2026"
    assert snap["todos"] == [("Open Notepad", True), ("Type hello world", False)]
    assert snap["queued"] == 0 and snap["elapsed"] == 12


def test_three_relevant_subtasks_are_shown_and_the_active_one_stays_in_view():
    assert taskbubble.visible_todos([]) == ([], 0)
    few = [("Open Notepad", True), ("Type hello world", False)]
    assert taskbubble.visible_todos(few) == (few, 0)
    todo = [("Step 1", True), ("Step 2", True), ("Step 3", True), ("Step 4", False), ("Step 5", False)]
    shown, hidden = taskbubble.visible_todos(todo)
    assert shown == [("Step 3", True), ("Step 4", False), ("Step 5", False)] and hidden == 2   # active Step 4 centred
    shown, hidden = taskbubble.visible_todos([(f"Step {n}", False) for n in range(1, 7)])
    assert shown == [("Step 1", False), ("Step 2", False), ("Step 3", False)] and hidden == 3  # active first stays
    done = [(f"Step {n}", True) for n in range(1, 7)]
    assert taskbubble.visible_todos(done) == (done[-3:], 3)       # all done: the last three
    snap = taskbubble.snapshot(busy_app(agent=SimpleNamespace(todo=todo)), 101.0)
    assert snap["todos"] == todo and snap["elapsed"] == 1         # the snapshot keeps the whole list for the window


def test_waiting_requests_behind_the_current_one_are_counted():
    app = busy_app()
    app.jobs.put(("do the next thing", "", None, False))
    app.jobs.put(("and another", "during", None, True))
    app.jobs.put(None)
    app.jobs.put(("", "new chat"))
    app.jobs.put("a plain string")
    assert taskbubble.snapshot(app, 101.0)["queued"] == 2


@pytest.mark.parametrize("changes,status", [
    ({"waiting": "confirm"}, "Waiting for your permission"),
    ({"waiting": "ask"}, "Waiting for your answer"),
    ({"panel": SimpleNamespace(shown=True)}, "Paused for the settings"),
    ({"typing": 100.0}, "Paused while you type"),
    ({"paused": True}, "Paused, the mouse is yours"),
    ({"timer": "Waiting, about 5 seconds left"}, "Waiting, about 5 seconds left"),
    ({"general": "Hermes is answering"}, "Hermes is answering"),
    ({"pondering": True}, "Thinking\u2026"),
])
def test_the_status_line_follows_the_task_state(changes, status):
    assert taskbubble.snapshot(busy_app(**changes), 101.0)["status"] == status


def test_a_task_without_words_gets_a_placeholder_and_the_clock_reads_minutes_and_seconds():
    snap = taskbubble.snapshot(busy_app(doing=""), 161.0)
    assert snap["task"] == "Working on your request\u2026" and snap["elapsed"] == 61
    assert [taskbubble.clock(n) for n in (0, 7, 61, 3599)] == ["0:00", "0:07", "1:01", "59:59"]
    assert taskbubble.clock(-5) == "0:00"


def test_the_bubble_hides_safely_before_it_was_ever_drawn():
    bubble = taskbubble.TaskBubble(SimpleNamespace(unit=1.0))
    bubble.update(None)
    assert bubble.visible is False and bubble.rect is None and bubble.canvas is None
    bubble.hide()
    assert bubble.visible is False and bubble.rect is None


def test_covered_rects_are_integers_and_float_rects_never_break_screenshot_blanking():
    """A task card mid-fade has a fractional top edge; screen captures slice with these rects and need whole pixels."""
    app = App.__new__(App)
    app.unit, app.x, app.y, app.wide, app.high = 2.25, 1000, 300, 676, 81
    app.card_high = 0
    app.tasks = SimpleNamespace(rect=(100.0, 200.5, 300.0, 250.25))
    rects = App._covered(app)
    assert rects and all(isinstance(v, int) for rect in rects for v in rect)
    from zerodive import eyes as eyes_module
    screen = eyes_module.Screen.__new__(eyes_module.Screen)
    screen.covered = lambda: [(10.5, 20.2, 30.7, 40.1), app.tasks.rect]      # float rects from any source
    img = np.zeros((60, 60, 3), dtype=np.uint8)
    out = screen._blank(img, (0, 0, 60, 60))
    assert out[25, 15].tolist() == [88, 88, 88] and out[5, 5].tolist() == [0, 0, 0]


# --- the completion transition ----------------------------------------------------------------------
class PaintBubble(taskbubble.TaskBubble):
    """A TaskBubble without a real ink canvas: records every frame it would paint as (fade, dy, morph)."""

    def __init__(self):
        super().__init__(SimpleNamespace(unit=1.0, x=0, y=0, wide=600, high=80))
        self.paints = []

    def _paint(self, snap, fade=1.0, dy=0.0, morph=None, now=None):
        self.paints.append((round(fade, 4), round(dy, 2), None if morph is None else round(morph, 4)))
        self.visible = True
        self.rect = (0, 100 - int(dy), 320, 100)


def task_snap(**changes):
    return taskbubble.snapshot(busy_app(**changes), 112.0)


def test_a_completed_task_folds_into_a_tick_card_holds_then_fades_and_slides_away():
    b = PaintBubble()
    b.update(task_snap(agent=SimpleNamespace(todo=[("Open Notepad", True), ("Save", False)])), 100.0)
    assert b.state == "task" and b.visible and b.paints == [(1.0, 0.0, None)]

    b.finished("done")
    b.update(None, 101.0)                            # the task ended successfully: the transition starts
    assert b.state == "done" and b.visible and b.paints[-1] == (1.0, 0.0, 0.0)

    b.tick(101.0 + b.MORPH / 2)                      # mid-fold: running card fades out, completed card appears
    fade, dy, morph = b.paints[-1]
    assert fade == 1.0 and dy == 0.0 and 0.4 < morph < 0.6

    b.tick(101.0 + b.MORPH + 0.05)                   # the compact "Task completed" card is fully there
    assert b.paints[-1] == (1.0, 0.0, 1.0) and b._settled is True
    painted = len(b.paints)
    b.tick(101.0 + b.MORPH + b.HOLD - 0.01)          # held: still visible, no repaint
    assert len(b.paints) == painted and b.visible

    b.tick(101.0 + b.MORPH + b.HOLD + b.FADE / 2)    # fading out and sliding down
    fade, dy, morph = b.paints[-1]
    assert abs(fade - 0.5) < 0.02 and dy > 0 and morph == 1.0 and b.visible

    b.tick(101.0 + b.MORPH + b.HOLD + b.FADE + 0.01)
    assert b.state == "hidden" and b.visible is False and b.rect is None and b.last is None


@pytest.mark.parametrize("outcome", ["stopped", "failed", "denied", "cancelled", ""])
def test_a_stopped_or_failed_task_just_fades_away_without_claiming_completion(outcome):
    b = PaintBubble()
    b.update(task_snap(), 200.0)
    b.finished(outcome)
    b.update(None, 201.0)
    assert b.state == "closing" and b.visible and b.paints[-1] == (1.0, 0.0, None)
    b.tick(201.0 + b.FADE / 2)
    fade, dy, morph = b.paints[-1]
    assert 0.4 < fade < 0.6 and dy > 0 and morph is None        # no "Task completed" card for these
    b.tick(201.0 + b.FADE + 0.01)
    assert b.state == "hidden" and not b.visible and b.rect is None


def test_a_new_task_during_the_completion_transition_takes_over_the_bubble_again():
    b = PaintBubble()
    b.update(task_snap(), 300.0)
    b.finished("done")
    b.update(None, 301.0)
    b.tick(301.0 + b.MORPH + 0.1)
    assert b.state == "done" and b.visible
    b.update(task_snap(doing="Another task", task_since=302.0), 302.0)
    assert b.state == "task" and b.visible and b.paints[-1] == (1.0, 0.0, None) and b.outcome == ""
    b.tick(305.0)                                    # no transition is left over from the old task
    assert b.state == "task" and b.visible


def test_an_old_finish_flag_does_not_leak_into_the_next_task():
    b = PaintBubble()
    b.update(task_snap(), 400.0)
    b.finished("done")
    b.update(task_snap(doing="Something else", task_since=401.0), 401.0)     # same task goes on: the flag is cleared
    assert b.outcome == ""
    b.update(None, 402.0)
    assert b.state == "closing" and b.visible                 # fades, but does not claim "Task completed"


def test_a_long_line_is_cut_with_an_ellipsis():
    bubble = taskbubble.TaskBubble.__new__(taskbubble.TaskBubble)
    bubble.canvas = SimpleNamespace(measure=lambda text, size, wide: (len(text) * size, size))
    shown = bubble._fit("a very long task description that cannot fit", 10, 120)
    assert shown.endswith("\u2026") and len(shown) <= 12
    assert bubble._fit("short", 10, 120) == "short"
    assert bubble._fit("   ", 10, 120) == ""
