import pytest

from zerodive.agent import simple_command, wants_answer
from zerodive.script import BadLine, Target, parse


def T(**k):
    return Target(**k)


@pytest.mark.parametrize("line,verb,target,text", [
    ("click #14", "click", T(id=14), ""),
    ('click "Save As"', "click", T(name="Save As"), ""),
    ('- click button "OK"', "click", T(name="OK", role="button"), ""),
    ('2. click the "OK"', "click", T(name="OK"), ""),
    ("click 640, 360", "click", T(point=(640.0, 360.0)), ""),
    (r'type #3 "a \"b\"\nc"', "type", T(id=3), 'a "b"\nc'),
    ('type "hi" into #3', "type", T(id=3), "hi"),
    ('type "Name" "Bob"', "type", T(name="Name"), "Bob"),
    ('type "Bob" into "Name"', "type", T(name="Name"), "Bob"),
    ('type "x"', "type", None, "x"),
    ("press ctrl + s", "press", None, "ctrl+s"),
    ("press ctrl++", "press", None, "ctrl++"),
    ('expect #3="x"', "expect", T(id=3), "x"),
    ('expect "Display" = "42"', "expect", T(name="Display"), "42"),
    ('expect window "Save"', "expect", None, "Save"),
    ('expect gone "Load"', "expect", None, "Load"),
    ('wait "Loaded"', "wait", None, "Loaded"),
    ('done "The answer is 5"', "done", None, "The answer is 5"),
    ("open notepad", "open", None, "notepad"),
    ("launch notepad", "open", None, "notepad"),
])
def test_lines(line, verb, target, text):
    a = parse(line)
    assert (a.verb, a.target, a.text) == (verb, target, text)


def test_amounts():
    assert parse("press down 3").amount == 3
    assert parse("scroll down 5 #4").amount == 5
    assert parse("scroll down 5 #4").target == T(id=4)
    assert parse("wait 500").amount == 500
    assert parse("wait 2 seconds").amount == 2000


def test_drag():
    a = parse("drag #1 -> #2")
    assert (a.target, a.target2) == (T(id=1), T(id=2))


@pytest.mark.parametrize("line", ["", "```", "```text", "// note"])
def test_ignored(line):
    assert parse(line) is None


@pytest.mark.parametrize("line", ["fly away", "click Save", "press foo", "type hello", "scroll sideways", "expect"])
def test_bad(line):
    with pytest.raises(BadLine):
        parse(line)


def test_mark():
    a = parse('mark #12 "Click this to save"')
    assert (a.verb, a.target, a.text) == ("mark", T(id=12), "Click this to save")
    a = parse('highlight button "Save" "Click this"')
    assert (a.verb, a.shape, a.target, a.text) == ("draw", "highlight", T(name="Save", role="button"), "Click this")
    assert parse('mark "Save"').text == ""


@pytest.mark.parametrize("said,expected", [
    ("Can you open Brave?", ("open", "Brave")), ("Uh can you minimize Claude Code?", ("minimize", "Claude Code")),
    ("Open calculator.", ("open", "calculator")), ("Okay, close Brave please.", ("close", "Brave")),
    ("minimize all the screens", ("minimize", "all")), ("Minimise everything.", ("minimize", "all")),
    ("show me the desktop", ("minimize", "all")), ("Hey ZeroDive, could you open the calculator app for me?", ("open", "calculator")),
    ("Close it.", None), ("open the file", None), ("Which button closes this?", None), ("close the tab", None),
    ("What is 47 times 12?", None),
])
def test_simple_commands(said, expected):
    from zerodive.agent import simple_command
    assert simple_command(said) == expected


def test_window_actions():
    assert (parse('close "Brave"').verb, parse('close "Brave"').text) == ("close", "Brave")
    assert parse("close it").text == "" and parse("close").text == ""
    assert parse("minimize all").text == "all"
    with pytest.raises(BadLine):
        parse('expect "0.0" != "0.0"')


def test_numbers_are_not_read_aloud():
    from zerodive.agent import spoken
    assert spoken("The Square root button (#26) gives you the square root.") == "The Square root button gives you the square root."
    assert spoken("MiniMax Code is this desktop shortcut, number 36 in the list.") == "MiniMax Code is this desktop shortcut."


def test_press_the_marked_button():
    from zerodive.agent import means_the_mark
    for said in ("Okay, press it for me.", "Okay Press it for me.", "Click on that button please"):
        assert means_the_mark(said)
    for said in ("Press it twice", "Open it in Brave", "Press enter"):
        assert not means_the_mark(said)


def test_pause_in_a_sentence():
    from zerodive.voice import joined, unfinished
    assert joined(["Can you open the.", "Calculator."]) == "Can you open the Calculator."
    assert unfinished("Can you open the") and unfinished("Open")
    assert not unfinished("Close it.") and not unfinished("Turn it on.")


def test_list_numbers_are_not_item_numbers():
    from types import SimpleNamespace as N
    from zerodive.runner import Runner
    wrong, right = N(role="button", name="Target 011"), N(role="button", name="Target 017")
    scene = N(controls=[wrong, right])
    check = lambda task, control: Runner._mixed_up(N(task=task), scene, 17, control)
    assert check("from 9 to 17", wrong) is None and check("under $17", wrong) is None and check("at 17:30", wrong) is None
    assert check("click target 17", wrong) is right
    assert check("click target 17", right) is None and check("click the first one", wrong) is None


@pytest.mark.parametrize("line,shape,places,text,colour", [
    ('draw circle #4 "This one" red big', "circle", 1, "This one", "red"), ("circle #4", "circle", 1, "", ""),
    ('draw a circle around "Save"', "circle", 1, "", ""), ('draw circle button "Save" "Click me"', "circle", 1, "Click me", ""),
    ("draw circle 200,150 -> 600,480 blue", "circle", 2, "", "blue"), ("draw box 200,150->600,480", "box", 2, "", ""),
    ('draw arrow 100,200 -> #5 "here"', "arrow", 2, "here", ""), ('highlight "Total"', "highlight", 1, "", ""),
    ('draw arrow "A" -> "B" "from A to B" red', "arrow", 2, "from A to B", "red"),
    ("draw path 1,2 3,4 5,6 green", "path", 3, "", "green"), ('write 500,300 "Hello" blue big', "text", 1, "Hello", "blue"),
    ('write "Ready"', "text", 0, "Ready", "")])
def test_drawing(line, shape, places, text, colour):
    a = parse(line)
    assert (a.shape, a.text, a.colour) == (shape, text, colour)
    assert (len(a.points) if shape == "path" else sum(t is not None for t in (a.target, a.target2))) == places


@pytest.mark.parametrize("line", ["draw path 1,2", "draw arrow #3", "draw circle", "write 5,5", "mark"])
def test_unusable_drawing(line):
    with pytest.raises(BadLine):
        parse(line)


def test_loop_stays_outside_the_thing():
    from zerodive.ink import loop, part
    for rect in ((100, 100, 140, 130), (100, 100, 500, 130), (50, 50, 60, 300)):
        for seed in range(12):
            inside = [p for p in loop(rect, 9, seed) if rect[0] < p[0] < rect[2] and rect[1] < p[1] < rect[3]]
            assert not inside
    assert part([(0, 0), (10, 0), (20, 0)], 0.25) == [(0, 0), (5.0, 0.0)]


def test_own_voice_is_not_a_command():
    from zerodive.voice import without_echo
    own = "It's the button I marked, at the top."
    assert without_echo("It's the button I marked at the top.", own) == ""
    assert without_echo("It's the button I marked no the other one", own) == "no the other one"
    assert without_echo("It's the button stop", own) == "stop"
    assert without_echo("press the button", own) == "press the button"


@pytest.mark.parametrize("task", [
    "What is 47 times 12?", "what's on my screen", "Which button should I click?", "Okay, so where is the export button?", "Is this safe?",
    "Can you tell me what this error means?", "Open calculator and tell me what 47 times 12 is.", "Explain this page.", "How do I crop this?",
    "Open calculator. What is 47 times 12?", "Read this out for me.", "Do I have any unread mail?", "And the second one?", "Can I close this?",
    "When is the soup ready?", "When does it open, and where?", "When the soup is ready, tell me how much is left.", "When it opens?"])
def test_questions_get_subtitles(task):
    assert wants_answer(task)


@pytest.mark.parametrize("task", [
    "Open calculator.", "Can you open the calculator?", "Could you please close Brave?", "Click the second one.", "Okay, press it for me.",
    "Minimize Claude Code?", "Type hello, how are you?", "Search for what is the capital of France.", "Do it again.", "Scroll down.",
    "Would you click Save and then close the window?", "Draw a circle around the star.", "Go back and open the first video.",
    "When the soup is ready, serve it.", "When Anna joins, mute her and go on.", "In the front window: when it says Open, click Start."])
def test_commands_get_none(task):
    assert not wants_answer(task)


def test_glued_words_are_still_a_command():
    assert simple_command("OpenCalculator") == ("open", "Calculator")
    assert simple_command("Openly") is None


@pytest.mark.parametrize("name", ["ZeroDive", "zero dive", "Zero-Dive", "Hey Zero Dive"])
def test_its_own_name_is_only_politeness(name):
    assert simple_command(f"{name}, open Brave.") == ("open", "Brave")
