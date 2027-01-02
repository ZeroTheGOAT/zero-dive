import pytest

from zerodive import models
from zerodive.models import Model, levels_of, nearest


def test_nearest_effort():
    assert nearest("high", ["none", "low", "high", "max"]) == "high"
    assert nearest("medium", ["none", "low", "high", "max"]) == "low"      # never more than was asked for
    assert nearest("none", ["low", "medium", "high"]) == "low"
    assert nearest("", ["none", "low"]) == "none"
    assert nearest("high", []) == ""


def test_efforts_of_providers():
    assert levels_of("deepseek", "deepseek-flash") == ["none", "low", "high", "max"]
    assert "none" not in levels_of("moonshot", "kimi-k3.2-flash")
    assert "minimal" not in levels_of("gemini", "gemini-4-pro")
    assert levels_of("anthropic", "claude-haiku-5-5") == []


def test_each_provider_hears_the_effort_its_own_way(monkeypatch):
    monkeypatch.setattr(models, "CONFIG", {p.key: "k" for p in models.PROVIDERS.values() if p.key})
    monkeypatch.setattr(models, "CHOICE", {})
    assert Model("openrouter:a/b", "low").extra["reasoning"] == {"effort": "low"}
    assert Model("openrouter:a/b", "none").extra["reasoning"] == {"enabled": False}
    assert Model("deepseek", "none").extra == {"thinking": {"type": "disabled"}}
    assert Model("deepseek", "high").extra == {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    assert Model("groq:x", "medium").extra == {"reasoning_effort": "medium"}
    assert Model("anthropic", "high").extra == {}
    assert Model("deepseek", "high")._length(1200) == 13200                # thinking gets room of its own
    assert Model("deepseek", "high", {"most": 8000})._length(1200) == 8000


def test_a_key_is_saved_without_touching_the_rest(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("# note\nGROQ_API_KEY=old\nZERODIVE_VISION=never\n", encoding="utf-8")
    monkeypatch.setattr(models, "ENV", env)
    monkeypatch.setattr(models, "CONFIG", {})
    models.save_env("GROQ_API_KEY", " new \n")
    models.save_env("OPENAI_API_KEY", "x")
    assert env.read_text(encoding="utf-8").splitlines() == ["# note", "GROQ_API_KEY=new", "ZERODIVE_VISION=never", "OPENAI_API_KEY=x"]
    for wrong in ("", "two words", "a\nB=c"):
        try:
            models.save_env("GROQ_API_KEY", wrong)
            raise AssertionError(wrong)
        except ValueError:
            pass


@pytest.mark.parametrize("refused, levels", [
    ([], [{"enabled": False}]),
    ([{"enabled": False}], [{"enabled": False}, {"effort": "minimal"}]),
    ([{"enabled": False}, {"effort": "minimal"}], [{"enabled": False}, {"effort": "minimal"}, {"effort": "low"}])])
def test_a_quick_step_thinks_as_little_as_the_model_can(monkeypatch, refused, levels):
    import httpx
    import json
    monkeypatch.setitem(models.CONFIG, "OPENROUTER_API_KEY", "x")
    asked = []

    def handle(request):
        asked.append(json.loads(request.content)["reasoning"])
        if asked[-1] in refused:
            return httpx.Response(400, json={"error": {"message": "Reasoning is mandatory for this endpoint and cannot be disabled."}})
        return httpx.Response(200, text='data: {"choices": [{"delta": {"content": "look"}}]}\n\ndata: [DONE]\n')
    m = Model("openrouter:a/b", "low")
    m.http = httpx.Client(transport=httpx.MockTransport(handle))
    assert "".join(m.stream("s", "what now", think=False)) == "look" and asked == levels
    assert "".join(m.stream("s", "what now", think=False)) == "look" and asked[len(levels):] == levels[-1:]      # it remembers that
    assert "".join(m.stream("s", "what now")) == "look" and asked[-1] == {"effort": "low"}


def test_more_than_low_thinks_a_little_at_every_step_but_never_for_long(monkeypatch):
    import httpx
    import json
    import time
    monkeypatch.setitem(models.CONFIG, "OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(models, "LITTLE", 0.15)
    asked, slow = [], [False]

    def handle(request):
        asked.append(json.loads(request.content)["reasoning"])
        if slow[0] and asked[-1] != {"enabled": False}:
            time.sleep(0.5)
        return httpx.Response(200, text='data: {"choices": [{"delta": {"content": "look"}}]}\n\ndata: [DONE]\n')
    m = Model("openrouter:a/b", "high")
    m.http = httpx.Client(transport=httpx.MockTransport(handle))
    assert "".join(m.stream("s", "what now", think=False)) == "look" and asked == [{"effort": "low"}]
    slow[0] = True
    began = time.perf_counter()
    assert "".join(m.stream("s", "what now", think=False)) == "look" and asked[1:] == [{"effort": "low"}, {"enabled": False}]
    assert time.perf_counter() - began < 0.45
    assert "".join(m.stream("s", "what now", think=False)) == "look" and asked[3:] == [{"enabled": False}]      # it does not try that again at once
    assert "".join(m.stream("s", "what now")) == "look" and asked[-1] == {"effort": "high"}        # a hard step may take its time


def test_a_host_that_refuses_pictures_gets_the_words_alone(monkeypatch):
    import httpx
    import json
    monkeypatch.setitem(models.CONFIG, "OPENROUTER_API_KEY", "x")
    asked, broken = [], False

    def handle(request):
        content = json.loads(request.content)["messages"][1]["content"]
        asked.append(content)
        if broken or isinstance(content, list):
            return httpx.Response(400, json={"error": {"message": "The worker rejected the request. Check its input and parameters."}})
        return httpx.Response(200, text='data: {"choices": [{"delta": {"content": "look"}}]}\n\ndata: [DONE]\n')

    def fresh():
        m = Model("openrouter:deepseek/deepseek-v4.1-flash-1214")
        m.http = httpx.Client(transport=httpx.MockTransport(handle))
        m.vision = True
        return m
    m = fresh()
    assert "".join(m.stream("s", "what now", "abcd")) == "look"
    assert isinstance(asked[0], list) and asked[1:] == ["what now" + models.UNSENT] and not m.vision
    broken, m = True, fresh()                 # refused without the picture too: then that was not the reason
    with pytest.raises(models.ModelError):
        "".join(m.stream("s", "what now", "abcd"))
    assert m.vision
