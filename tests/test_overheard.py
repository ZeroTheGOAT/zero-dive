"""Words that were not meant for ZeroDive change nothing."""
from test_goal import make  # noqa: F401 - make is a fixture
from zerodive.agent import NOT_MEANT


def test_overheard_words_do_nothing_and_are_forgotten(make):  # noqa: F811
    a, ignored = make("ignore\n"), []
    a.on_ignore = ignored.append
    a.goal, a.goal_state = "win", "not finished"
    out = a.run("you can delete as many as you want, he said", spoken=True)
    assert (out.answer, out.actions, out.calls) == (NOT_MEANT, 0, 1)
    assert not a.chat and ignored == [""] and a.goal_state == "not finished" and not str(a.runner.allowed)


def test_the_task_that_was_interrupted_goes_on(make):  # noqa: F811
    a = make("ignore\n", 'click "Button 1"\ndone "Finished."\n', 'done "Finished."\n')
    out = a.run("dinner is ready", during="fill in the form", spoken=True)
    assert out.status == "done" and a.chat[-1].task == "fill in the form"
    assert "Task: fill in the form" in a.model.asked[1][0] and "dinner" not in a.model.asked[1][0]


def test_typed_words_are_always_for_zerodive(make):  # noqa: F811
    a = make("ignore\n", 'done "Hello."\n')
    assert a.run("dinner is ready").status == "done" and "it is for you" in a.model.asked[1][0]


def test_a_draft_that_is_overheard(make):  # noqa: F811
    a = make("ignore\n")
    assert a.run("dinner is ready", exact=lambda: "Dinner is ready.").answer == NOT_MEANT and not a.chat


def test_its_name_is_never_ignored(make):  # noqa: F811
    a = make("ignore\n", 'done "About 800 dollars."\n')
    assert a.run("Zero Dive, how much is a laptop?", spoken=True).status == "done"
