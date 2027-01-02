"""What was read or seen stays with the model for the whole chat, and a field out of sight is scrolled to."""
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from test_goal import control, make  # noqa: F401
from test_scroll import ROWS, shop  # noqa: F401
from zerodive import runner as runner_module
from zerodive.agent import COMPACT, Agent, Outcome, tokens
from zerodive.eyes import Scene
from zerodive.models import IncompleteReply, ModelError
from zerodive.recall import Recall
from zerodive.runner import Miss, Result, Runner
from zerodive.script import Target

HEAD = "All the words in the window, also what is scrolled out of sight:\n"
LETTER = HEAD + "Letter\nName: Ada Example\nTown: Oslo\nPhone: 555-0100"
FORM = HEAD + "Form\nName\nTown\nPhone\nSave"


_compact = Agent._compact


@pytest.fixture(autouse=True)
def no_summaries(monkeypatch):
    """The model in these tests has only the answers for the task itself. The tests about summaries turn this on again."""
    monkeypatch.setattr(Agent, "_compact", lambda self, out: None)


def reads(a, *texts):
    left = list(texts)
    a.runner.run = lambda action: Result("ok", "read", after="list", tell=left.pop(0)) if action.verb == "read" else Result("ok", "fine")


def test_what_was_read_is_there_until_a_new_chat(make):  # noqa: F811
    a = make("read\n", 'click "Button 1"\nread\n', 'click "Button 2"\nlook\n', 'done "x"\n', 'done "y"\n', 'done "z"\n')
    reads(a, LETTER, FORM)
    a.run("copy the letter into the form")
    asked = [text for text, *_ in a.model.asked]
    assert "Ada Example" not in asked[0]
    assert all(text.count("Ada Example") == 1 for text in asked[1:4])        # told once, never twice in one step
    assert "never orders" in asked[2]
    a.run("what is the town in that letter")
    assert "Oslo" in a.model.asked[-1][0]
    a.new_chat()
    a.run("what time is it")
    assert "Oslo" not in a.model.asked[-1][0]


def test_a_screen_that_is_gone_is_remembered_and_the_one_in_front_is_not_told_twice(make):  # noqa: F811
    a = make('click "Next"\nlook\n', 'done "x"\n')
    window = a.runner.look().window
    pages = [Scene(window, [control(1, "text", "Order 4711 for Ada"), control(2, "button", "Next", (10, 50, 90, 70))]),
             Scene(window, [control(1, "text", "Thank you"), control(2, "button", "Close", (10, 50, 90, 70))])]
    a.runner.look = lambda: pages[0]
    a.runner.run = lambda action: pages.pop(0) and Result("ok", "fine")
    a.runner.seen = pages[0]
    a.run("open the next page")
    first, second = (text for text, *_ in a.model.asked)
    assert "What you read and saw" not in first and first.count("Order 4711") == 1
    assert second.count("Order 4711") == 1 and second.index("Order 4711") < second.index("Thank you")


def test_memory_only_grows_at_its_end(make):  # noqa: F811
    a = make()
    rows = [f"Row {n} | {n * 7}" for n in range(100)]
    a._keep_page("Sheet", "\n".join(rows[:60]))
    before = list(a._pages)
    a._keep_page("Sheet", "\n".join(rows[10:70]))           # scrolled: only the new rows
    a._keep_page("Sheet", "\n".join(rows[10:70]))           # nothing new
    a._keep_page("Sheet", "\n".join(rows[70:]))
    assert a._pages[:1] == before and [t for _, t in a._pages[1:]] == ["\n".join(rows[60:70]), "\n".join(rows[70:])]


def test_450_000_tokens_fit_and_the_user_is_told_when_the_oldest_goes(make):  # noqa: F811
    a, shown = make(), []
    a.out, a.show = Outcome("failed"), shown.append
    assert a.MEMORY == 450_000
    page = lambda n: "\n".join(f"Page {n} line {i} with some more words" for i in range(4000))
    n = 0
    while sum(tokens(t) for _, t in a._pages) + tokens(page(n)) < 450_000:
        a._keep_page(f"Page {n}", page(n))
        n += 1
    assert n > 8 and len(a._pages) == n and not shown
    a._keep_page(f"Page {n}", page(n))
    assert a._pages[0][0] != "Page 0" and a._pages[-1][0] == f"Page {n}"
    assert "memory is full" in shown[0] and "Page 0" in shown[0] and "memory was full" in a.out.history[-1]
    a._keep_page("Page 0", page(0))                          # read again, it is new again
    assert a._pages[-1] == ("Page 0", page(0))


def test_a_model_that_takes_less_gets_less(make):  # noqa: F811
    a = make('done "x"\n')
    a.out = Outcome("failed")
    for n in range(4):
        a._keep_page(f"Page {n}", "\n".join(f"Page {n} line {i} with some more words" for i in range(1000)))
    real, sent = a.model.stream, []

    def stream(system, text, *args, **more):
        sent.append(len(text))
        if len(sent) == 1:
            raise ModelError("OpenRouter answered 400: maximum context length is 32768 tokens", 400)
        yield from real(system, text, *args, **more)
    a.model.stream = stream
    assert a.run("what was on the last page").status == "done"
    assert sent[1] < 0.6 * sent[0] and a._pages[-1][0] == "Page 3"


def test_other_mistakes_of_the_model_are_still_reported(make):  # noqa: F811
    a = make()
    a._keep_page("Page", "\n".join(f"line {i} with some more words" for i in range(3000)))

    def stream(*args, **more):
        raise ModelError("OpenRouter answered 401: no such key", 401)
    a.model.stream = stream
    out = a.run("what was on the page")
    assert out.status == "failed" and "no such key" in out.answer


@pytest.fixture
def screen(monkeypatch):
    monkeypatch.setattr(runner_module, "MAC", False)
    monkeypatch.setattr(runner_module.desktop, "virtual_screen", lambda: (0, 0, 1000, 600))      # the window goes on below it


def test_a_control_further_down_the_page_is_scrolled_to(shop, screen):  # noqa: F811
    r, page = shop(ROWS)
    r.seen = None
    control, _ = r._reach(Target(name="Refunds"))
    assert control.name == "Refunds" and r._on_screen(control) and len(page.wheel) == 1


def test_a_control_below_the_screen_is_scrolled_to(shop, screen):  # noqa: F811
    r, page = shop(ROWS)
    r.seen = None
    assert not r._on_screen(next(c for c in page.controls() if c.name == "Item 12"))
    control, _ = r._reach(Target(name="Item 12"))
    assert r._on_screen(control) and page.wheel


def test_nothing_is_scrolled_when_it_is_in_view_or_the_user_forbids_it(shop, screen):  # noqa: F811
    r, page = shop(ROWS)
    r.seen = None
    r._reach(Target(name="Item 3"))
    r.allowed = SimpleNamespace(barred={"down"})
    with pytest.raises(Miss, match="not to scroll down"):
        r._reach(Target(name="Refunds"))
    assert not page.wheel


@pytest.fixture
def fields(monkeypatch):
    """Two fields, and a list of earlier entries over the second one that takes the first `swallows` clicks."""
    def build(swallows, popup=True):
        r = Runner.__new__(Runner)
        boxes = [control(1, "edit", "Number", (0, 0, 200, 30), (1,)), control(2, "edit", "Phone", (0, 40, 200, 70), (2,))]
        state = SimpleNamespace(at=0, left=swallows, did=[])
        window = SimpleNamespace(hwnd=1, title="Form", exe="chrome.exe", rect=(0, 0, 800, 600), cls="Chrome")

        def click(x, y):
            state.did.append("click")
            if state.left:
                state.left -= 1
            else:
                state.at = 0 if y < 35 else 1

        def press(key):
            state.did.append(key)
            state.left = 0 if popup else state.left
        r.hands = SimpleNamespace(click=click, press=press, sleep=lambda s: None)
        r.eyes = SimpleNamespace(scene=lambda: Scene(window, [replace(c, focused=n == state.at) for n, c in enumerate(boxes)]))
        monkeypatch.setattr(runner_module.desktop, "popups", lambda w: [9])
        monkeypatch.setattr(runner_module.desktop, "root_at", lambda x, y: 9 if popup and state.left else 1)
        return r, boxes, state
    return build


def test_a_list_over_the_field_is_closed_first(fields):
    r, boxes, state = fields(1)
    assert r._put_cursor(boxes[1], 100, 55, r.eyes.scene()) is None
    assert state.at == 1 and state.did == ["esc", "click"]


def test_a_lost_click_is_repeated_and_nothing_is_typed_into_the_wrong_field(fields):
    r, boxes, state = fields(1, popup=False)
    assert r._put_cursor(boxes[1], 100, 55, r.eyes.scene()) is None and state.at == 1
    r, boxes, state = fields(5, popup=False)
    assert r._put_cursor(boxes[1], 100, 55, r.eyes.scene()).name == "Number" and state.did == ["click", "click"]


def archive(page, rows=1500):
    return [f"Note {page}-{n}: delivery {page * 100_000 + n * 7} was put in store {n % 90 + 10}" for n in range(rows)]


def test_facts_far_back_are_put_beside_the_form(make):  # noqa: F811
    a = make('done "x"\n')
    a.out = Outcome("failed")
    for page in range(1, 20):
        a._keep_page(f"Archive {page}", "\n".join(archive(page)))
    assert a._dropped and "Archive 1" not in [t for t, _ in a._pages]
    window = a.runner.look().window
    form = Scene(window, [control(1, "edit", "Store in note 1-42"), control(2, "edit", "Delivery in note 18-7"), control(3, "edit", "Store in note 3-9999"), control(4, "button", "Save")])
    a._keep_page("Form", "Store in note 1-42\nDelivery in note 18-7\nStore in note 3-9999\nSave")
    found = a._found("fill in the form", form, "")
    lines = found.split("\n")
    assert '"Store in note 1-42": Note 1-42: delivery 100294 ' in lines[0] and "Archive 1" in lines[0]        # no longer sent, still found
    assert '"Delivery in note 18-7": Note 18-7: ' in lines[1] and len(lines) == 3
    assert "Not found" in lines[2] and "3-9999" in lines[2] and "18-7" not in lines[2]
    assert a._puzzle                                         # it thinks once, not at every step
    a._found("fill in the form", form, "")
    assert not a._puzzle
    a.new_chat()
    assert a._found("fill in the form", form, "") == ""


def test_a_small_memory_is_not_looked_up(make):  # noqa: F811
    a = make()
    a._keep_page("Archive", "\n".join(archive(1, 50)))
    assert a._found("store in note 1-42", a.runner.look(), "") == ""


def test_recall_takes_words_together_and_the_newest_first():
    r = Recall()
    r.add("List", [f"{first} {last} | Oslo | {i}{j}00" for i, first in enumerate("Ada Ben Cleo Dev".split()) for j, last in enumerate("Holm Costa Brandt".split())])
    assert [x for _, x in r.find("Phone of Ben Costa")] == ["Ben Costa | Oslo | 1100"]
    assert r.find("Search") == [] and r.find("Oslo") == []           # could be anything
    r.add("New list", ["Ben Costa | Bergen | 7777"])
    assert [x for _, x in r.find("Phone of Ben Costa")][0].endswith("7777")
    r.MOST = 10
    r.add("More", ["the last line 4711"])
    assert r.find("line 4711")


def test_a_code_is_also_found_by_its_parts():
    r = Recall()
    for page in range(1, 6):
        r.add(f"Archive {page}", archive(page))
    assert [x.split(":")[0] for _, x in r.find("Archive 3, entry 972: which store?")][:1] == ["Note 3-972"]
    assert [x.split(":")[0] for _, x in r.find("Archive 4, entry 24: parcel number")] == ["Note 4-24"]
    assert r.find("Store in note 3-9999") == []


def test_the_form_itself_does_not_hide_the_answer():
    r = Recall()
    for page in range(1, 6):
        r.add(f"Archive {page}", archive(page))
    labels = ["Archive 3, entry 972: parcel number", "Archive 3, entry 973: parcel number", "Note"]
    r.add("Form", [labels[0] + " = 5", labels[1], "Note | Save"])
    found, nothing = r.beside(["Save"], labels)
    assert "Note 3-972: " in found.split("\n")[0] and "Note 3-973: " in found.split("\n")[1] and nothing == ["Note"]


def full(make, monkeypatch, answer):
    """An agent whose memory runs over, with a model that shortens."""
    monkeypatch.setattr(Agent, "_compact", _compact)
    monkeypatch.setattr(Agent, "AGAIN", 0.01)
    a, asked = make('done "x"\n'), []
    a.out = Outcome("failed")
    real = a.model.stream

    def stream(system, words, *args, **more):
        if system == COMPACT:
            asked.append(words)
            yield answer(len(asked))
        else:
            yield from real(system, words, *args, **more)
    a.model.stream = stream
    return a, asked


def wait_until(done):
    end = time.perf_counter() + 5
    while not done() and time.perf_counter() < end:
        time.sleep(0.01)
    assert done()


def test_the_oldest_text_is_compacted_when_memory_is_full(make, monkeypatch):  # noqa: F811
    a, asked = full(make, monkeypatch, lambda n: f"Summary {n}: deliveries, 1500 notes on each page")
    a._space = 100_000
    for page in range(1, 6):
        a._keep_page(f"Archive {page}", "\n".join(archive(page)))
    wait_until(lambda: a._summary and not a._compacting)
    assert "Note 1-0:" in asked[0]
    for page in range(6, 9):
        a._keep_page(f"Archive {page}", "\n".join(archive(page)))
    wait_until(lambda: not a._compacting and any("Note 4-0:" in x for x in asked))
    assert any("The summary so far:\nSummary 1" in x for x in asked)        # the new one goes on from the old one
    a.run("what were the oldest pages about")
    prompt = a.model.asked[-1][0]
    assert "Summary of older text" in prompt and a._summary in prompt and "Note 1-1000:" not in prompt
    assert a._recall.find("note 1-1000")                     # every line can still be looked up
    a.new_chat()
    assert not a._summary


def test_a_failed_summary_does_not_stop_the_task(make, monkeypatch):  # noqa: F811
    def fails(n):
        raise ModelError("no credit", 402)
    a, asked = full(make, monkeypatch, fails)
    a._space = 60_000
    for page in range(1, 5):
        a._keep_page(f"Archive {page}", "\n".join(archive(page)))
    wait_until(lambda: asked and not a._compacting)
    assert not a._summary and a.run("go on").status == "done" and a._recall.find("note 1-42")


def test_a_summary_of_an_earlier_chat_is_thrown_away(make, monkeypatch):  # noqa: F811
    go = threading.Event()
    a, asked = full(make, monkeypatch, lambda n: go.wait(5) and "of the old chat")
    a._space = 60_000
    for page in range(1, 5):
        a._keep_page(f"Archive {page}", "\n".join(archive(page)))
    wait_until(lambda: asked)
    a.new_chat()
    go.set()
    time.sleep(0.1)
    assert not a._summary and not a._compacting


def test_a_link_over_two_lines_is_clicked_where_it_is(monkeypatch):
    r = Runner.__new__(Runner)
    window = SimpleNamespace(hwnd=1, title="Page", exe="chrome.exe", rect=(0, 0, 1600, 900), cls="Chrome")
    monkeypatch.setattr(runner_module.desktop, "root_at", lambda x, y: 1)
    link = control(1, "link", "Archive 16", (114, 164, 1636, 207), (7,))
    r.eyes = SimpleNamespace(spot=lambda c: (1630, 172))
    assert r._clickable(link, Scene(window, [link])) == (1630, 172)
    r.eyes = SimpleNamespace(spot=lambda c: None)            # it could not be found out
    assert r._clickable(link, Scene(window, [link])) == link.center


@pytest.fixture
def browsers(monkeypatch):
    """Chrome in front with the task, and Brave as the browser that Windows opens links with."""
    chrome = SimpleNamespace(hwnd=1, title="Shop - Google Chrome", exe="chrome.exe", rect=(0, 0, 1000, 800), cls="Chrome")
    notes = SimpleNamespace(hwnd=2, title="Notes", exe="notes.exe", rect=(0, 0, 500, 500), cls="Notes")
    state = SimpleNamespace(front=1, title="Shop", tab=True, did=[], windows=[chrome, notes])
    r = Runner.__new__(Runner)
    r.browser, r._web = ["C:/brave.exe"], (0, 0.0)

    def press(key):
        state.did.append(key)
        state.title = "New Tab" if key in ("ctrl+t", "cmd+t") else "Page 5" if key == "enter" else state.title
    r.hands = SimpleNamespace(press=press, sleep=lambda s: time.sleep(0.01), insert=lambda t: state.did.append(t) or True)
    bar = replace(control(1, "edit", "Address and search bar", (100, 40, 800, 70)), focused=True)
    r.eyes = SimpleNamespace(scene=lambda: Scene(chrome, [bar] if state.tab else []))
    d = runner_module.desktop
    monkeypatch.setattr(d, "windows", lambda *a, **k: state.windows)
    monkeypatch.setattr(d, "foreground", lambda: state.front)
    monkeypatch.setattr(d, "activate", lambda hwnd, *a: setattr(state, "front", hwnd) or True)
    monkeypatch.setattr(d, "title", lambda hwnd: state.title)
    monkeypatch.setattr(d, "program_name", lambda path: "brave.exe")
    monkeypatch.setattr(d, "open_url", lambda program, url: state.did.append(("started", *program)) or state.windows.append(
        SimpleNamespace(hwnd=3, title="Page 5 - Brave", exe="brave.exe", rect=(0, 0, 900, 900), cls="Chrome")))
    return r, state


def test_a_page_opens_in_the_browser_in_front(browsers):
    r, state = browsers
    assert r._open_url("https://example.com/5").status == "ok"
    assert state.did[1:] == ["https://example.com/5", "delete", "enter"]


def test_a_page_opens_in_the_browser_of_a_moment_ago(browsers):
    r, state = browsers
    state.front, r._web = 2, (1, time.perf_counter())
    assert r._open_url("https://example.com/5").status == "ok" and state.front == 1
    assert ("started", "C:/brave.exe") not in state.did


@pytest.mark.skipif(runner_module.MAC or runner_module.LINUX, reason="a Mac and Linux start it by its name")
def test_without_a_browser_in_use_the_usual_one_is_opened_with_the_mouse(browsers):
    r, state = browsers
    state.front, opened = 2, []
    brave = SimpleNamespace(hwnd=1, title="New Tab - Brave", exe="brave.exe", rect=(0, 0, 1000, 800), cls="Chrome")
    r.apps = SimpleNamespace(exact=lambda name, wait=0: name)

    def do_open(a):
        opened.append(a.text)
        state.windows, state.front = [brave], 1
        return runner_module.Result("ok", "in front")
    r.do_open = do_open
    assert r._open_url("https://example.com/5").status == "ok" and opened == ["Brave"]
    assert "https://example.com/5" in state.did and ("started", "C:/brave.exe") not in state.did


def test_a_browser_window_without_tabs_is_left_alone(browsers):
    r, state = browsers
    state.tab = False
    assert r._open_url("https://example.com/5").status == "ok"
    assert ("started", "C:/brave.exe") in state.did and "enter" not in state.did


def test_a_summary_that_is_cut_off_is_kept(make, monkeypatch):  # noqa: F811
    a, asked = full(make, monkeypatch, lambda n: "")

    def stream(*args, **more):
        yield "Four pages of deliveries"
        raise IncompleteReply("the reply ended before the last command was complete")
    a.model.stream = stream
    a._compact([("Archive 1", "\n".join(archive(1)))])
    wait_until(lambda: not a._compacting)
    assert a._summary == "Four pages of deliveries"


def test_a_summary_is_tried_again_after_a_lost_connection(make, monkeypatch):  # noqa: F811
    def answer(n):
        if n < 3:
            raise ModelError("lost the connection")
        return "Four pages of deliveries"
    a, asked = full(make, monkeypatch, answer)
    a._compact([("Archive 1", "\n".join(archive(1)))])
    wait_until(lambda: not a._compacting)
    assert a._summary == "Four pages of deliveries" and len(asked) == 3
