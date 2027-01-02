"""The board is identified from pixels, with a confirmed request and document."""
from dataclasses import replace

import numpy as np
import pytest

from test_goal import control, make  # noqa: F401
from zerodive import agent as module, benchmark, visual_memory as memory
from zerodive.eyes import Scene
from zerodive.result import Result
from zerodive.system import MAC


@pytest.mark.skipif(MAC, reason="needs OpenCV")
def test_flash_needs_exact_count_then_dark_faces():
    pytest.importorskip("cv2")
    rgb = np.full((180, 300, 3), [43, 135, 209], dtype=np.uint8)
    points = ((50, 110), (110, 50), (170, 110))
    for x, y in points:
        rgb[y-25:y+25, x-25:x+25] = 255
    assert memory.flash(rgb, 3) == points
    assert memory.flash(rgb, 4) == ()
    assert not memory.hidden(rgb, points)
    rgb[:] = [37, 115, 193]
    assert memory.hidden(rgb, points)
    assert not memory.flash(rgb, 3)


@pytest.mark.parametrize("words", [
    "Play the game, please.",
    "Yo, I wanna test it out. So play this game, please, as fast as possible.",
    "Play Visual Memory",
    "Yo, can you please play this game?",
    "Please play the game restarted.",
])
@pytest.mark.parametrize("success", [True, False])
def test_confirmed_voice_stays_on_the_requested_test(make, monkeypatch, words, success):
    monkeypatch.setitem(module.CONFIG, "ZERODIVE_ADAPTIVE_FPS", "1")
    monkeypatch.setattr(module, "MAC", False)
    agent = make()
    window = replace(agent.runner.look().window, title=memory.TITLE + " - Brave")
    scene = Scene(window, [control(1, "document", memory.TITLE), control(2, "button", "Start")])
    agent.runner.look = lambda: scene
    actions = []
    def run(action):
        actions.append((action.verb, action.text))
        return Result("ok", "level advanced") if success else Result("fail", "missed flash")
    agent.runner.run = run
    out = agent.run("partial transcript", exact=lambda: words)
    assert actions == [("benchmark", "memory")]
    assert out.status == ("done" if success else "failed") and out.calls == 0


def test_unrelated_requests_and_other_tests_do_not_trigger():
    for words in ["do not play this game", "play sequence memory", "play this game only one round",
                  "tell me how to play this game", "play this game and open a tab"]:
        assert not benchmark.requested(words, "memory")
