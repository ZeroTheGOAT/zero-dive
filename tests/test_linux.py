"""The parts of the Linux version that can be checked without a desktop. The rest is in bench/linux_test.py."""
import pytest

from zerodive.system import LINUX

if not LINUX:
    pytest.skip("Linux only", allow_module_level=True)

from zerodive import linux, linux_input as keys
from zerodive.linux_reader import control
from zerodive.runner import CONSOLES

SHELL = 900


def win(id_, title, rect=(0, 30, 400, 300), **more):
    return dict(id=id_, shell=id_, xid=0, title=title, cls="app", app="App", pid=id_ * 10, rect=list(rect), paper=list(rect), small=False, big=False, here=True, menu=False, plain=True, desk=False) | more


@pytest.fixture
def shell(monkeypatch):
    state = dict(windows=[], screens=[dict(rect=[0, 0, 1280, 800], room=[70, 30, 1280, 800], main=True)], pointer=[0, 0], held=0, front=0, shell=False, last=0, copies=0, escs=0)
    asked = []
    monkeypatch.setattr(linux, "look", lambda fresh=0.0: state)
    monkeypatch.setattr(linux, "taskbar", lambda: -SHELL)
    monkeypatch.setattr(linux, "_shell", lambda method, kinds="", *values: asked.append((method, *values)) or True)
    state["asked"] = asked
    return state


def test_windows_are_listed_front_to_back(shell):
    shell["windows"] = [win(1, "Menu", menu=True), win(2, "Letter"), win(3, "Hidden", small=True), win(4, "Elsewhere", here=False), win(5, "Files", desk=True)]
    assert [w.title for w in linux.windows()] == ["Letter"]
    assert [w.title for w in linux.windows(minimized=True)] == ["Letter", "Hidden", "Elsewhere"]
    assert linux.describe(5).cls == "Progman"                # the desktop itself, as the shared code calls it


def test_what_is_under_a_point(shell):
    shell["windows"] = [win(1, "Top", (100, 100, 300, 300)), win(2, "Below", (70, 30, 600, 500)), win(3, "Desktop", (0, 0, 1280, 800), desk=True)]
    assert linux.root_at(150, 150) == 1 and linux.root_at(500, 400) == 2 and linux.root_at(900, 700) == 3
    assert linux.root_at(20, 400) == -SHELL and linux.root_at(600, 10) == -SHELL       # the dock and the top bar
    assert linux.frame_rect(-SHELL) == (0, 30, 70, 800)


def test_an_open_menu_belongs_to_its_window(shell):
    shell["windows"], shell["front"] = [win(1, "", menu=True, pid=20), win(2, "Letter")], 1
    assert linux.foreground() == 2 and linux.popups(linux.describe(2)) == [1]
    shell["shell"] = True
    assert linux.foreground() == -SHELL                      # the overview is open


def test_a_window_that_is_being_hidden_is_not_in_front(shell):
    shell["windows"], shell["front"] = [win(1, "Letter", small=True)], 1
    assert not linux.activate(1, 0.05) and ("Do", 1, "activate", []) in shell["asked"]


def test_without_the_extension_nothing_is_made_up(monkeypatch):
    monkeypatch.setattr(linux, "_shell", lambda *a: None)
    monkeypatch.setattr(linux, "_gone_until", 0.0)
    linux._forget()
    assert linux.windows() == [] and linux.foreground() == 0 and not linux.activate(1, 0.01)
    assert linux.missing_permissions()


def test_text_is_pressed_or_handed_over():
    assert keys.text("a\n") == [("sign", 97, True), ("sign", 97, False), ("key", keys.ENTER, True), ("key", keys.ENTER, False)]
    assert keys.text("Zoë\tx") == [("write", "Zoë"), ("key", keys.TAB, True), ("key", keys.TAB, False), ("sign", 120, True), ("sign", 120, False)]
    assert keys.real_keys()("é") is None and keys.text("") == []


def test_text_that_nobody_takes_is_refused(shell, monkeypatch):
    class Session:
        area, keys_from = linux.virtual_screen(), 0.0
        send = staticmethod(lambda *a: None)
    monkeypatch.setattr(keys, "session", lambda fresh=False: Session)
    assert keys.post(*keys.text("abc")) and keys.post(*keys.text("é"))
    monkeypatch.setattr(linux, "_shell", lambda *a: False)
    assert not keys.post(*keys.text("é"))


def test_a_busy_shell_is_not_a_missing_one(monkeypatch):
    answers = ['{"windows": [], "front": 7}', RuntimeError("Timeout was reached"), RuntimeError("no such name")]

    def call(*_a, **_k):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return (answer,)
    monkeypatch.setattr(linux, "call", call)
    monkeypatch.setattr(linux, "_gone_until", 0.0)
    monkeypatch.setattr(linux, "_busy", False)
    monkeypatch.setattr(linux, "_known", linux._NOTHING)
    linux._forget()
    assert [linux.look()["front"] for _ in range(3)] == [7, 7, 0]
    assert linux.look()["front"] == 0 and not answers        # a missing one is not asked again at once
    linux._forget()


def test_the_users_typing_is_told_from_the_rest(shell, monkeypatch):
    monkeypatch.setattr(keys, "_own_at", 1000.0)
    monkeypatch.setattr(keys, "_before", ())
    shell["last"] = 1000
    assert not keys.typed_down()
    shell["last"] = 1040                                     # our own key, which GNOME counts a little later
    assert not keys.typed_down()
    shell["last"] = 2000
    assert keys.typed_down() and not keys.typed_down()
    shell["last"], shell["pointer"] = 3000, [5, 5]           # the mouse was moved
    assert not keys.typed_down()
    shell["last"], shell["held"] = 4000, 1                   # Shift went down
    assert not keys.typed_down()
    shell["last"] = 5000                                     # a letter while it is down
    assert keys.typed_down()
    shell["last"], shell["held"] = 6000, 1 << 8              # a mouse button
    assert not keys.typed_down() and keys.buttons_down() and keys.left_down()


@pytest.mark.parametrize("fails", [False, True])
def test_what_zerodive_sends_while_it_opens_its_session_is_not_the_user(shell, monkeypatch, fails):
    """GNOME counts the new keyboard and its first key as input, and that came at the start of every task."""
    seen = []

    class Opening:
        def __init__(self):
            shell["last"] = 9000
            seen.append(keys.typed_down())
            if fails:
                raise RuntimeError("GNOME did not open a screen stream")
    monkeypatch.setattr(keys, "Session", Opening)
    monkeypatch.setattr(keys, "_session", None)
    monkeypatch.setattr(keys, "_own_at", 1000.0)
    monkeypatch.setattr(keys, "_before", (1000, [0, 0], 0))
    monkeypatch.setattr(keys.time, "monotonic", lambda: 9.02)
    if fails:
        with pytest.raises(RuntimeError):
            keys.session()
    else:
        keys.session()
    assert seen == [False] and keys._own_at == pytest.approx(9020)
    shell["last"] = 9060                                     # counted a little later
    assert not keys.typed_down()
    shell["last"] = 9500
    assert keys.typed_down()


def test_keys_are_where_the_kernel_has_them():
    assert [keys.KEYS[k] for k in ("1", "0", "q", "p", "a", "l", "z", "m", "/", "`", "f1", "f10", "f12")] == [2, 11, 16, 25, 30, 38, 44, 50, 53, 41, 59, 68, 88]


def read(kind, name="", text="", *states, **more):
    return control(kind, name, "", text, {"enabled", "sensitive", *states}, **more)


def test_controls():
    assert read("button", "Save\n all") | {"auto_id": ""} == dict(role="button", name="Save all", value="", state="", enabled=True, auto_id="")
    assert control("button", "Save", "", "", set())["enabled"] is False
    assert read("check box", "Fresh", "", "checked")["state"] == "on" and read("check box", "Fresh")["state"] == "off"
    assert read("page tab", "News", "", "selected")["state"] == "selected"
    assert read("combo box", "Size", "", "expandable")["state"] == "collapsed"
    assert read("text", "", "one\ntwo", "editable", "multi-line")["role"] == "document"
    assert read("label", "", "Total\n12 €")["name"] == "Total 12 €"
    assert read("progress bar", "Copy", number=(5, 0, 20))["value"] == "25%"
    assert read("scroll bar", "x") is None


def test_a_password_is_never_read():
    field = read("password text", "Password", "hunter2", "editable")
    assert field["value"] == "(password)" and "hunter2" not in str(field)


def test_terminals_are_known():
    assert {"terminal", "ptyxis", "konsole"} <= CONSOLES
