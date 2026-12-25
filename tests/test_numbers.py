"""Several clicks in one line. The model picks the things and their order; the runner only remembers the places."""
import pytest

from test_goal import control
from zerodive.eyes import Scene
from zerodive.runner import Miss, Runner
from zerodive.script import BadLine, Target, parse


def test_the_lines():
    a = parse("click #7 #4, #9")
    assert a.target == Target(id=7) and a.more == (Target(id=4), Target(id=9))
    assert not parse("click #7").more and not parse('click "Save"').more


def test_the_model_has_to_read_the_numbers_itself():
    with pytest.raises(BadLine):
        parse("click numbers")


def test_every_place_is_found_before_the_first_click(monkeypatch):
    r, clicked = object.__new__(Runner), []
    monkeypatch.setattr(r, "_ready", lambda: None, raising=False)

    def find(target):
        if target.id == 9:
            raise Miss("#9 is no longer on screen")
        return control(target.id, "text", "1"), Scene(None)
    r.find, r.hands = find, type("Hands", (), {"click": lambda self, x, y: clicked.append((x, y))})()
    with pytest.raises(Miss):
        r.do_click(parse("click #7 #9"))
    assert not clicked
