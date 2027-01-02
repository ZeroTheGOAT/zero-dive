import json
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
    assert levels_of("anthropic", "claude-haiku-5-5") == ["low", "medium", "high", "xhigh", "max"]
    assert levels_of("anthropic", "claude-sonnet-4-6") == ["low", "medium", "high", "max"]
    assert levels_of("anthropic", "claude-opus-4-5") == ["low", "medium", "high"]
    assert levels_of("anthropic", "claude-haiku-4-5") == levels_of("anthropic", "claude-sonnet-4-5-20250929") == []


def test_each_provider_hears_the_effort_its_own_way(monkeypatch):
    monkeypatch.setattr(models, "CONFIG", {p.key: "k" for p in models.PROVIDERS.values() if p.key})
    monkeypatch.setattr(models, "CHOICE", {})
    assert Model("openrouter:a/b", "low").extra["reasoning"] == {"effort": "low"}
    assert Model("openrouter:a/b", "none").extra["reasoning"] == {"enabled": False}
    assert Model("deepseek", "none").extra == {"thinking": {"type": "disabled"}}
    assert Model("deepseek", "high").extra == {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    assert Model("groq:x", "medium").extra == {"reasoning_effort": "medium"}
    assert Model("anthropic", "high").extra == {"output_config": {"effort": "high"}}
    assert Model("anthropic", "none").extra == {"output_config": {"effort": "low"}}        # it cannot do without thinking
    assert Model("anthropic:claude-haiku-4-5", "high").extra == {}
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


def _claude(monkeypatch, *answers):
    """A Claude model whose requests end here. Each answer is a status and the events, or the words of a refusal."""
    import httpx
    asked, left = [], list(answers)

    def answer(request):
        asked.append((request, json.loads(request.content)))
        status, what = left.pop(0)
        return httpx.Response(status, text=what if isinstance(what, str) else "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in what))
    monkeypatch.setattr(models, "CONFIG", {"ANTHROPIC_API_KEY": "k"})
    monkeypatch.setattr(models, "CHOICE", {})
    model = Model("anthropic:claude-opus-5-6", "low")
    model.sleep = lambda s: None
    model.http = httpx.Client(transport=httpx.MockTransport(answer), headers=model.http.headers)
    return model, asked


def _events(*words, stop="end_turn", end=True):
    return [{"type": "message_start", "message": {"usage": {"input_tokens": 20, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 80, "output_tokens": 1}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "x"}},
            {"type": "ping"},
            *({"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": w}} for w in words),
            {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 33}},
            *([{"type": "message_stop"}] if end else [])]


def test_claude_is_asked_in_its_own_format_and_keeps_the_instructions(monkeypatch):
    model, asked = _claude(monkeypatch, (200, _events('click "Save"\n', 'done "Saved"')))
    assert "".join(model.stream("Rules", "The screen", "QUJD", 300)) == 'click "Save"\ndone "Saved"'
    request, body = asked[0]
    assert request.url.path == "/v1/messages" and request.headers["x-api-key"] == "k" and "authorization" not in request.headers
    assert body["system"] == [{"type": "text", "text": "Rules", "cache_control": {"type": "ephemeral"}}]
    assert body["messages"] == [{"role": "user", "content": [
        {"type": "text", "text": "The screen"}, {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}}]}]
    assert body["output_config"] == {"effort": "low"} and body["max_tokens"] == 300 + models.ROOM["low"] and "stream_options" not in body
    t = model.timing
    assert (t.tokens_in, t.tokens_cached, t.tokens_stored, t.tokens_out) == (1000, 900, 80, 33)


@pytest.mark.parametrize("events, problem", [
    (_events("click", stop="max_tokens"), models.IncompleteReply),
    (_events(stop="refusal"), models.ModelError),
    ([{"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}], models.ModelError),
    (_events("click", stop=None, end=False), models.IncompleteReply)])
def test_a_reply_of_claude_that_ends_badly_is_never_taken_for_a_whole_one(monkeypatch, events, problem):
    model, _ = _claude(monkeypatch, (200, events))
    with pytest.raises(problem):
        list(model.stream("Rules", "The screen", tries=1))


def test_a_claude_model_that_refuses_the_effort_is_asked_without(monkeypatch):
    model, asked = _claude(monkeypatch, (400, '{"error": {"message": "This model does not support the effort parameter."}}'), (200, _events("ok")))
    assert "".join(model.stream("Rules", "The screen")) == "ok"
    assert "output_config" in asked[0][1] and "output_config" not in asked[1][1] and model.refused


def test_what_the_next_request_begins_with_too_is_kept_by_the_service(monkeypatch):
    """Every page is a block of its own, and only the last one carries the mark. So the next request, with one more page, finds the one before."""
    model, asked = _claude(monkeypatch, *[(200, _events("ok"))] * 3)
    kept = {"cache_control": {"type": "ephemeral"}}
    one = models.Growing("Read before:\nPage A\n\nScreen 1", (19,))
    two = models.Growing("Read before:\nPage A\n\nPage B\n\nScreen 2", (19, 27)) + " and a question"
    list(model.stream("Rules", one, "QUJD"))
    list(model.stream("Rules", two))
    list(model.stream("Rules", "No pages"))
    said = [body["messages"][0]["content"] for _, body in asked]
    assert said[0][:2] == [{"type": "text", "text": "Read before:\nPage A", **kept}, {"type": "text", "text": "\n\nScreen 1"}] and said[0][2]["type"] == "image"
    assert said[1] == [{"type": "text", "text": "Read before:\nPage A"}, {"type": "text", "text": "\n\nPage B", **kept}, {"type": "text", "text": "\n\nScreen 2 and a question"}]
    assert said[2] == [{"type": "text", "text": "No pages"}]


@pytest.mark.parametrize("name, kept", [("anthropic/claude-opus-5.6", True), ("deepseek/deepseek-v4.1-flash-1214", False)])
def test_only_claude_is_told_what_to_keep_at_openrouter(monkeypatch, name, kept):
    import httpx
    asked = []

    def answer(request):
        asked.append(json.loads(request.content))
        last = {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}], "usage": {
            "prompt_tokens": 50, "completion_tokens": 2, "prompt_tokens_details": {"cached_tokens": 30, "cache_write_tokens": 9}}}
        return httpx.Response(200, text=f"data: {json.dumps(last)}\n\ndata: [DONE]\n\n")
    monkeypatch.setattr(models, "CONFIG", {"OPENROUTER_API_KEY": "k"})
    monkeypatch.setattr(models, "CHOICE", {})
    model = Model("openrouter:" + name, "low")
    model.http = httpx.Client(transport=httpx.MockTransport(answer))
    assert "".join(model.stream("Rules", models.Growing("Page A, screen", (6,)))) == "ok"
    assert json.dumps(asked[0]).count("cache_control") == (2 if kept else 0) and (model.timing.tokens_cached, model.timing.tokens_stored) == (30, 9)
