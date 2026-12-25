"""The parts of the Mac version that can be checked on any computer. The rest is in bench/mac_test.py."""
from zerodive import runner as runner_module
from zerodive.eyes import Control
from zerodive.mac_reader import control
from zerodive.runner import CONSOLES, RISKY, Runner
from zerodive.window import Window


def read(parent="", focused=False, **got):
    return control({"AX" + k: v for k, v in got.items()}.get, parent, focused, titled=lambda element: element)


def test_buttons_and_names():
    assert read(Role="AXButton", Title="Save")["role"] == "button"
    assert read(Role="AXButton", Title="", Description="Share\n menu")["name"] == "Share menu"
    assert read(Role="AXPopUpButton", Title="", TitleUIElement="Font size", Value="12") | {"auto_id": ""} == dict(
        role="combobox", name="Font size", value="12", state="", enabled=True, focused=False, auto_id="")
    assert read(Role="AXButton", Title="Undo", Enabled=False)["enabled"] is False
    assert read(Role="AXScrollBar", Title="x") is None


def test_text():
    assert read(Role="AXStaticText", Value="Total\n12 €")["name"] == "Total 12 €"
    area = read(Role="AXTextArea", Value="one\ntwo", Title="")
    assert area["role"] == "document" and area["value"] == "one\ntwo"
    assert read(Role="AXWebArea", Title="News", URL="https://example.com/")["value"] == "https://example.com/"


def test_a_password_is_never_read():
    field = read(Role="AXTextField", Subrole="AXSecureTextField", Title="Password", Value="hunter2")
    assert field["value"] == "(password)" and "hunter2" not in str(field)


def test_states():
    assert read(Role="AXCheckBox", Title="Fresh", Value=1)["state"] == "on"
    assert read(Role="AXCheckBox", Title="Fresh", Value=0)["state"] == "off"
    tab = read(Role="AXRadioButton", Subrole="AXTabButton", Title="News", Value=1)
    assert (tab["role"], tab["state"], tab["value"]) == ("tab", "selected", "")
    assert read(Role="AXRadioButton", Subrole="AXTabButton", Title="News", Value=True)["state"] == "selected"
    assert read(Role="AXRadioButton", Subrole="AXTabButton", Title="News", Value=False)["state"] == ""
    assert read("AXTabGroup", Role="AXRadioButton", Title="General", Value=0)["role"] == "tab"
    assert read(Role="AXPopUpButton", Title="Size", Expanded=False)["state"] == "collapsed"
    assert read(Role="AXRow", Subrole="AXOutlineRow", Selected=True)["role"] == "treeitem"


def test_keys_that_need_a_question_on_a_mac(monkeypatch):
    monkeypatch.setattr(runner_module, "MAC", True)
    window = lambda exe: Window(1, "x", "", 1, exe, (0, 0, 9, 9))
    asks = Runner._ends_something
    assert asks("cmd+q", None, window("Safari")) and asks("command+Q".lower(), None, None)
    assert asks("cmd+backspace", None, window("Finder")) and asks("cmd+shift+delete", None, window("Finder"))
    assert not asks("cmd+backspace", None, window("TextEdit"))       # only deletes a line of text
    assert not asks("cmd+w", None, window("Safari")) and not asks("delete", None, window("Finder"))


def test_keys_that_need_a_question_on_windows(monkeypatch):
    monkeypatch.setattr(runner_module, "MAC", False)
    item = Control(1, "listitem", "photo.png", (0, 0, 9, 9))
    asks = Runner._ends_something
    assert asks("alt+f4", None, None) and asks("delete", item, None)
    assert not asks("delete", None, None) and not asks("cmd+q", None, None)


def test_mac_words_are_known():
    assert RISKY.search("Move to Trash") and RISKY.search("Empty Bin") and "terminal" in CONSOLES
    from zerodive.script import parse, place_named
    assert place_named("the dock") == "taskbar" and parse("hover dock").target.name == "taskbar"
