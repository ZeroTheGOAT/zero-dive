"""Apps are opened with the mouse: a click on the search of the taskbar, the name, a click on the app."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from test_goal import control
from zerodive import runner as module
from zerodive.eyes import Scene
from zerodive.runner import Runner

pytestmark = pytest.mark.skipif(module.MAC, reason="the search of Windows")


@pytest.fixture
def pc(monkeypatch):
    state = SimpleNamespace(front="notes.exe", did=[], results=[])
    r = Runner.__new__(Runner)
    r.hands = SimpleNamespace(meddled=False, sleep=lambda s: None, glide=lambda x, y: None, press=lambda k: state.did.append(k),
                              click=lambda x, y: state.did.append((x, y)), type=lambda t: state.did.append(t))
    r.eyes = SimpleNamespace(scene=lambda wait=0: Scene(None, state.results))
    r._press_search = lambda: state.did.append("search") or setattr(state, "front", "SearchHost.exe")
    r._settle = lambda done, seconds: done()
    clock = iter(range(10 ** 6))
    monkeypatch.setattr(module.time, "perf_counter", lambda: next(clock) / 10)
    monkeypatch.setattr(module.desktop, "foreground", lambda: 1)
    monkeypatch.setattr(module.desktop, "pid_of", lambda h: 1)
    monkeypatch.setattr(module.desktop, "exe_of", lambda p: state.front)
    return r, state


@pytest.mark.skipif(module.LINUX, reason="apps start by their menu entry there")
def test_the_app_is_clicked_and_not_a_folder_or_a_web_search(pc):
    r, state = pc
    state.results = [control(1, "listitem", "Brave - See web results", (0, 0, 100, 20)), control(2, "listitem", "Brave, File folder, Press right", (0, 20, 100, 40)),
                     control(3, "listitem", "Brave, App, Press right to view options", (0, 40, 100, 60))]
    assert r._pick_in_search("Brave") == ""
    assert state.did == ["search", "Brave", (50, 50)]


@pytest.mark.skipif(module.LINUX, reason="apps start by their menu entry there")
def test_an_app_that_is_not_found_is_said_and_the_search_closed(pc):
    r, state = pc
    state.results = [control(1, "listitem", "Braveheart, App", (0, 0, 100, 20))]
    assert "did not show" in r._pick_in_search("Brave")
    assert state.did == ["search", "Brave", "escape"]


def test_a_search_that_stays_shut_is_no_reason_to_type(pc):
    r, state = pc
    r._press_search = lambda: state.did.append("search")
    assert "did not open" in r._pick_in_search("Brave")
    assert state.did == ["search", "search"]


# --- windows that run as administrator ----------------------------------------------------------
TASKS = module.desktop.Window(5, "Task Manager", "TaskManagerWindow", 50, "Taskmgr.exe", (0, 0, 800, 600))


def button(name, x=0):
    return replace(control(1, "button", name, (x, 0, x + 40, 40)), auto_id="Appid: x")


def window(hwnd, title, exe):
    return module.desktop.Window(hwnd, title, "Window", hwnd * 10, exe, (0, 0, 800, 600))


@pytest.fixture
def admin(monkeypatch):
    r = Runner.__new__(Runner)
    state = SimpleNamespace(windows=[TASKS], buttons=[button("Brave pinned"), button("Task Manager - 1 running window", 50)], open=True, did=[])
    r._taskbar_buttons = lambda: state.buttons
    monkeypatch.setattr(module.desktop, "windows", lambda *a, **k: state.windows)
    monkeypatch.setattr(module.desktop, "blocks_input", lambda h: h == 5)
    monkeypatch.setattr(module.desktop, "shown", lambda h: state.open)
    r._settle = lambda done, seconds: done()
    return r, state


def test_the_button_of_an_administrator_window_is_found(admin):
    r, state = admin
    assert r._on_taskbar(TASKS).center == (70, 20)


@pytest.mark.parametrize("other", [window(6, "Task Manager - notes", "notepad.exe"), window(6, "Second", "taskmgr.exe")])
def test_a_button_that_may_be_another_window_is_left_alone(admin, other):
    r, state = admin
    state.windows = [TASKS, other]
    assert r._on_taskbar(TASKS) is None


def test_an_administrator_window_is_closed_on_the_taskbar_without_a_question(admin):
    r, state = admin
    r._ask = lambda *a: pytest.fail("closing needs no permission")
    r._close_on_taskbar = lambda win: setattr(state, "open", False)
    assert r._close(TASKS).status == "ok" and r.closed == (5, "Task Manager")


def test_one_that_stays_open_is_left_to_the_user(admin):
    r, state = admin
    r._close_on_taskbar = lambda win: None
    with pytest.raises(module.Locked):
        r._close(TASKS)
