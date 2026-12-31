"""The system prompt is the same bytes every time, providers that need a cache breakpoint get one, and the
client warms the prompt cache before the user's first request needs it."""
import copy
import json
import threading
import time

import pytest

from test_goal import make  # noqa: F401 - make is a fixture

from zerodive import models
from zerodive.agent import BLIND, COORDS, SYSTEM, system_prompt
from zerodive.models import Model


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setattr(models, "CONFIG", {p.key: "k" for p in models.PROVIDERS.values() if p.key})
    monkeypatch.setattr(models, "CHOICE", {})


def sse(*items):
    """Server-sent-event lines as an OpenAI-style stream sends them."""
    return ["data: " + (x if isinstance(x, str) else json.dumps(x)) for x in items] + ["data: [DONE]"]


def answer(text="done", usage=None):
    chunks = [{"choices": [{"delta": {"content": text}}]}]
    if usage:
        chunks.append({"choices": [], "usage": usage})
    return sse(*chunks)


class FakeHTTP:
    """Answers like an OpenAI-style server and keeps every request body. `replies`: (status, problem, lines)."""

    def __init__(self, replies=None):
        self.sent, self.posted = [], []
        self.replies = list(replies or [(200, "", answer())])

    def stream(self, method, url, json=None, headers=None):
        self.sent.append(copy.deepcopy(json))        # a real client serializes at once; retries cannot alter past requests
        status, problem, chunks = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]

        class Reply:
            status_code = status

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return problem.encode()

            def iter_lines(self):
                return iter(chunks)
        return Reply()

    def post(self, url, json=None, timeout=None):
        self.posted.append(copy.deepcopy(json))

    def close(self):
        pass


def wait_for(condition, seconds=3.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


# --- the system prompt ----------------------------------------------------------------
def test_the_system_prompt_is_the_same_bytes_every_time():
    m = Model("opencodego:deepseek-v4.1-flash-fast", "")
    first = system_prompt(m)
    assert first == system_prompt(m)
    assert first == SYSTEM.replace("{coords}", COORDS[m.scale])
    assert BLIND not in first
    assert system_prompt(m, True) == first + BLIND
    other = Model("opencodego:deepseek-v4.1-flash-fast", "")
    other.swap = True
    assert system_prompt(other) == SYSTEM.replace("{coords}", COORDS[other.scale] + ", y first")


def test_the_agent_sends_that_exact_system_prompt(make):  # noqa: F811 - make is a fixture
    a = make('done "ok"\n')
    real, seen = a.model.stream, []

    def stream(system, *args, **kw):
        seen.append(system)
        return real(system, *args, **kw)
    a.model.stream = stream
    a.run("press button 1")
    assert seen == [system_prompt(a.model, a.screen_reader)]


# --- cache breakpoints ------------------------------------------------------------------
def test_only_providers_that_need_a_cache_breakpoint_get_one(keys):
    marked = {"role": "system", "content": [{"type": "text", "text": "S", "cache_control": {"type": "ephemeral"}}]}
    for spec in ("openrouter:anthropic/claude-sonnet-4.5", "openrouter:google/gemini-3-pro", "openrouter:google/gemini-2.5-flash"):
        assert Model(spec, "none")._system_message("S") == marked
    for spec in ("openrouter:deepseek/deepseek-v4.1-flash", "openrouter:openai/gpt-5", "openrouter:qwen/qwen3-max",
                 "opencodego:deepseek-v4.1-flash", "deepseek:deepseek-flash", "groq:llama-3.3-70b"):
        assert Model(spec, "")._system_message("S") == {"role": "system", "content": "S"}


def test_the_request_keeps_the_system_prompt_as_it_is(keys):
    long = "Follow these rules. " * 400
    m = Model("openrouter:anthropic/claude-sonnet-4.5", "none")
    m.http = FakeHTTP()
    assert "".join(m.stream(long, "hello", think=True)) == "done"
    body = m.http.sent[0]
    assert body["messages"][0] == {"role": "system", "content": [{"type": "text", "text": long, "cache_control": {"type": "ephemeral"}}]}
    assert body["messages"][1] == {"role": "user", "content": "hello"}

    plain = Model("opencodego:deepseek-v4.1-flash-fast", "")
    plain.http = FakeHTTP()
    assert "".join(plain.stream(long, "hello", think=True)) == "done"
    assert plain.http.sent[0]["messages"][0] == {"role": "system", "content": long}
    assert plain.http.sent[0]["messages"][1] == {"role": "user", "content": "hello"}


def test_a_provider_that_refuses_the_breakpoint_gets_the_plain_prompt(keys):
    m = Model("openrouter:anthropic/claude-sonnet-4.5", "none")
    m.http = FakeHTTP([(400, '{"error": {"message": "cache_control is not supported for this model"}}', []), (200, "", answer())])
    assert "".join(m.stream("S" * 500, "hi", think=True)) == "done"
    assert len(m.http.sent) == 2
    assert isinstance(m.http.sent[0]["messages"][0]["content"], list)
    assert m.http.sent[1]["messages"][0] == {"role": "system", "content": "S" * 500}


# --- reading the cache hits back -----------------------------------------------------------
@pytest.mark.parametrize("usage, cached", [
    ({"prompt_tokens": 5000, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 3900}}, 3900),   # OpenRouter, OpenAI
    ({"prompt_tokens": 5000, "completion_tokens": 20, "prompt_cache_hit_tokens": 4000}, 4000),                   # DeepSeek
    ({"prompt_tokens": 5000, "completion_tokens": 20, "cache_read_input_tokens": 4100}, 4100),                   # Anthropic-style gateways
    ({"prompt_tokens": 5000, "completion_tokens": 20}, 0),
])
def test_cached_prompt_tokens_are_read_from_every_providers_usage(usage, cached):
    m = Model("opencodego:deepseek-v4.1-flash-fast", "")
    m.http = FakeHTTP([(200, "", answer("done", usage))])
    assert "".join(m.stream("S", "hi", think=False)) == "done"
    assert (m.timing.tokens_in, m.timing.tokens_cached, m.timing.tokens_out) == (5000, cached, 20)


# --- warming the prompt cache --------------------------------------------------------------
def test_prime_sends_the_same_system_prompt_once_per_cache_lifetime():
    m = Model("opencodego:deepseek-v4.1-flash-fast", "")
    fake = m.http = FakeHTTP()
    assert m.prime("SYSTEM PROMPT") is True
    assert wait_for(lambda: len(fake.posted) == 1)
    sent = fake.posted[0]
    assert sent["model"] == m.name and sent["stream"] is False and sent["max_tokens"] == 32
    assert sent["messages"] == [{"role": "system", "content": "SYSTEM PROMPT"}, {"role": "user", "content": "ok"}]
    assert sent.get("reasoning_effort") == m.extra.get("reasoning_effort")

    assert m.prime("SYSTEM PROMPT") is False                 # already warm: nothing sent
    time.sleep(0.05)
    assert len(fake.posted) == 1
    assert m.prime("A DIFFERENT PROMPT") is True             # a changed prompt is a different prefix
    assert wait_for(lambda: len(fake.posted) == 2)
    m._primed_at -= m.CACHE_TTL + 1                          # the cache is assumed cold after its lifetime
    assert m.prime("A DIFFERENT PROMPT") is True
    assert wait_for(lambda: len(fake.posted) == 3)
    assert m.prime("") is False


def test_prime_marks_its_prompt_where_the_provider_needs_it(keys):
    m = Model("openrouter:anthropic/claude-sonnet-4.5", "none")
    fake = m.http = FakeHTTP()
    assert m.prime("SYSTEM") is True
    assert wait_for(lambda: len(fake.posted) == 1)
    assert fake.posted[0]["messages"][0] == {"role": "system", "content": [{"type": "text", "text": "SYSTEM", "cache_control": {"type": "ephemeral"}}]}


def test_a_real_request_keeps_the_prompt_cache_warm_too():
    m = Model("opencodego:deepseek-v4.1-flash-fast", "")
    fake = m.http = FakeHTTP()
    assert "".join(m.stream("SYSTEM", "hi", think=True)) == "done"
    assert m._primed_system == "SYSTEM" and m._primed_at > 0
    assert m.prime("SYSTEM") is False and fake.posted == []


def test_prime_never_touches_the_agents_request_state_and_never_raises():
    m = Model("opencodego:deepseek-v4.1-flash-fast", "")
    fake = m.http = FakeHTTP()
    before = m.timing, m.thinking

    def boom(*a, **kw):
        fake.posted.append("tried")
        raise RuntimeError("the provider is down")
    fake.post = boom
    assert m.prime("SYSTEM") is True
    assert wait_for(lambda: fake.posted == ["tried"])
    assert (m.timing, m.thinking) == before


def test_parallel_primes_of_the_same_prompt_send_only_one_request():
    m = Model("opencodego:deepseek-v4.1-flash-fast", "")
    fake = m.http = FakeHTTP()
    results = []
    threads = [threading.Thread(target=lambda: results.append(m.prime("SYSTEM"))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [False] * 7 + [True]
    assert wait_for(lambda: len(fake.posted) == 1)
