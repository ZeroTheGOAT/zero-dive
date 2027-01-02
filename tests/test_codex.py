import copy
import json
import queue
from unittest.mock import Mock

import pytest

from zerodive import codex, models


@pytest.fixture
def server(monkeypatch):
    """Exercise the protocol without starting Codex or using a subscription."""
    monkeypatch.setattr(models, "CONFIG", {"OPENAI_API_KEY": "unused"})
    monkeypatch.setattr(models, "CHOICE", {})
    fake = object.__new__(codex._Server)
    fake.number, fake.inbox, fake.early, fake.ready, fake.patience = 0, queue.Queue(), {}, None, 30
    fake.bases, fake.kept, fake.old = {}, [], False
    fake.proc, fake.close = Mock(), Mock()
    fake.proc.poll.return_value = None
    fake.requests = []
    fake.account = {"type": "chatgpt"}
    fake.events = []

    def send(method, params=None, id=None):
        fake.requests.append((method, params))
        if id is None:
            return
        results = {
            "initialize": {}, "account/read": {"account": fake.account},
            "model/list": {"data": [{"model": "test", "displayName": "Test", "inputModalities": ["text", "image"],
                                     "supportedReasoningEfforts": [{"reasoningEffort": "low"}]}]},
            "thread/start": {"thread": {"id": "t" if (params or {}).get("ephemeral") else "base"}}, "thread/inject_items": {}, "thread/fork": {"thread": {"id": "t"}}, "turn/start": {"turn": {"id": "r"}},
            "thread/unsubscribe": {}, "turn/interrupt": {},
        }
        if fake.old and method in ("thread/inject_items", "thread/fork"):
            fake.inbox.put(json.dumps({"id": id, "error": {"message": "unknown method"}}))
            return
        fake.inbox.put(json.dumps({"id": id, "result": results[method]}))
        if method == "turn/start":
            for event, data in fake.events:
                fake.inbox.put(json.dumps({"method": event, "params": {"threadId": "t", "turnId": "r", **data}}))

    fake.send = send
    monkeypatch.setattr(codex, "_Server", lambda: fake)
    return fake


def test_codex_is_opt_in_and_lists_account_models(server):
    assert models.pick()[0] == "openai"
    assert "codex" not in models.SPEECH
    assert models.list_models("codex") == [models.Offer("test", "Test", vision=True, levels=["low"])]
    server.close.assert_called_once()


@pytest.mark.parametrize("account", [None, {"type": "apiKey"}])
def test_codex_requires_chatgpt_before_sending_any_input(server, account):
    server.account = account
    with pytest.raises(models.ModelError, match="codex login"):
        list(models.Model("codex").stream("system", "private", "screen"))
    assert [name for name, _ in server.requests] == ["initialize", "initialized", "account/read"]
    server.close.assert_called_once()


def answer(text):
    return [("item/started", {"item": {"type": "agentMessage", "id": "a", "phase": "final_answer"}}),
            ("item/agentMessage/delta", {"itemId": "a", "delta": text})]


def test_codex_streams_only_the_answer_and_keeps_pictures_in_order(server):
    server.events = [
        ("item/started", {"item": {"type": "agentMessage", "id": "c", "phase": "commentary"}}),
        ("item/agentMessage/delta", {"itemId": "c", "delta": "ignore\n"}),
        *answer("click #"),
        ("item/agentMessage/delta", {"itemId": "a", "turnId": "other", "delta": "9"}),
        ("item/agentMessage/delta", {"itemId": "a", "delta": "2"}),
        ("thread/tokenUsage/updated", {"tokenUsage": {"last": {"inputTokens": 5, "outputTokens": 2, "cachedInputTokens": 1}}}),
        ("turn/completed", {"turn": {"id": "r", "status": "completed"}}),
    ]
    model = models.Model("codex:test", "low")
    model.warm()
    assert list(model.stream("system", "task", "new", earlier=[("before", "old")])) == ["click #", "2"]
    calls = dict(server.requests)
    thread = calls["thread/start"]
    assert calls["thread/fork"]["ephemeral"] and calls["thread/fork"]["threadId"] == "base"
    assert "task" not in json.dumps([p for n, p in server.requests if n in ("thread/start", "thread/inject_items")])      # only the instructions are ever stored
    assert thread["model"] == "test" and "system" in thread["baseInstructions"]
    assert thread["environments"] == [] and thread["sandbox"] == "read-only"
    turn = calls["turn/start"]
    assert turn["effort"] == "low"
    assert [item.get("text") or item.get("url") for item in turn["input"]] == [
        "task", "before", "data:image/jpeg;base64,old", "The screen now:", "data:image/jpeg;base64,new"]
    assert (model.timing.tokens_in, model.timing.tokens_out, model.timing.tokens_cached) == (5, 2, 1)
    assert calls["thread/unsubscribe"] == {"threadId": "t"}
    copy.copy(model).apart().close()
    server.close.assert_not_called()
    model.close()
    server.close.assert_called_once()


def test_codex_never_flushes_a_truncated_command(server):
    server.events = [*answer("click #1\nclick #"), ("turn/completed", {"turn": {"id": "r", "status": "failed"}})]
    lines = models.lines(models.Model("codex").stream("system", "task"))
    assert next(lines) == "click #1"
    with pytest.raises(models.IncompleteReply):
        next(lines)
    server.close.assert_called_once()


def test_a_reply_that_is_given_up_does_not_cost_the_next_one_a_new_server(server):
    """Nearly every step ends its reply early. Starting Codex again took more than a second each time."""
    server.events = [*answer("click #1\n"), ("item/agentMessage/delta", {"itemId": "a", "delta": "# pressed it\n"})]
    model = models.Model("codex:test")
    for _ in range(3):
        reply = model.stream("system", "task")
        assert next(reply) == "click #1\n"
        reply.close()
    server.close.assert_not_called()
    names = [name for name, _ in server.requests]
    assert names.count("initialize") == 1 and names.count("turn/start") == names.count("turn/interrupt") == 3
    assert names.count("thread/start") == 1 and names.count("thread/fork") == 4      # the next one is asked for ahead
    assert dict(server.requests)["turn/interrupt"] == {"threadId": "t", "turnId": "r"}


def test_a_thread_of_another_kind_is_not_used(server):
    server.events = [*answer("ok"), ("turn/completed", {"turn": {"id": "r", "status": "completed"}})]
    model = models.Model("codex:test")
    list(model.stream("first", "task"))
    list(model.stream("second", "task"))
    threads = [params["baseInstructions"] for name, params in server.requests if name == "thread/start"]
    assert [x.endswith("second") for x in threads] == [False, True]
    assert [name for name, _ in server.requests].count("thread/fork") == 4


def test_a_codex_without_copies_gets_a_new_thread_for_every_request(server):
    server.old = True
    server.events = [*answer("ok"), ("turn/completed", {"turn": {"id": "r", "status": "completed"}})]
    model = models.Model("codex:test")
    assert [list(model.stream("system", "task")) for _ in range(2)] == [["ok"], ["ok"]]
    assert [p["ephemeral"] for n, p in server.requests if n == "thread/start"] == [False, True, True, True]


def test_the_stored_instructions_are_deleted_at_the_end():
    process = Mock()
    inbox = queue.Queue()
    inbox.put(json.dumps({"id": "delete 0", "result": {}}))
    process.stdin.close.side_effect = lambda: inbox.empty() or pytest.fail("closed before it was done")
    codex._stop(process, ["base"], inbox)
    sent = json.loads(process.stdin.write.call_args[0][0])
    assert sent["method"] == "thread/delete" and sent["params"] == {"threadId": "base"}


def test_a_server_that_has_died_is_replaced(server, monkeypatch):
    server.events = [*answer("ok"), ("turn/completed", {"turn": {"id": "r", "status": "completed"}})]
    model = models.Model("codex:test")
    assert list(model.stream("system", "task")) == ["ok"]
    monkeypatch.setattr(server, "connect", Mock(side_effect=[models.ModelError("Codex took too long to respond."), None]))
    assert list(model.stream("system", "task")) == ["ok"]
    server.close.assert_called_once()


def test_stop_during_silent_reasoning_ends_the_turn(server):
    model = models.Model("codex")
    server.events = [("item/started", {"item": {"type": "reasoning"}})]

    def stop():
        if model.thinking:
            raise InterruptedError

    model.tick = stop
    with pytest.raises(InterruptedError):
        next(model.stream("system", "task"))
    assert "turn/interrupt" in dict(server.requests) and not model.thinking
    model.close()
    server.close.assert_called_once()
