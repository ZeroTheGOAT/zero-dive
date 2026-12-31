import json
import queue
import socket
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest
from zerodive import codex_bridge as b


class FakeSession:
    def __init__(self):
        self.lock = threading.Lock()
        self.threads = {}
        self.models = [{"id": "test-model", "object": "model", "created": 0, "owned_by": "openai", "title": "Test", "levels": ["low", "high"], "vision": True}]
        self.counter = 0
        self.closed = False

    def alive(self):
        return not self.closed

    def ensure(self):
        pass

    def close(self):
        self.closed = True

    def rpc(self, method, params, timeout=30):
        if method == "thread/start":
            with self.lock:
                self.counter += 1
                ident = str(self.counter)
            return {"thread": {"id": ident}}
        if method == "turn/start":
            ident = params["threadId"]
            target = self.threads[ident]
            events = [
                ("item/agentMessage/delta", {"threadId": ident, "turnId": ident, "delta": "hello " + ident}),
                ("thread/tokenUsage/updated", {"threadId": ident, "tokenUsage": {"last": {"inputTokens": 5, "outputTokens": 2, "cachedInputTokens": 1}}}),
                ("turn/completed", {"threadId": ident, "turn": {"status": "completed"}}),
            ]
            if getattr(self, "retry_error", False):
                events.insert(0, ("error", {"threadId": ident, "turnId": ident, "willRetry": True,
                                            "error": {"message": "Reconnecting... 1/5", "type": "bridge_error"}}))
            if getattr(self, "fatal_error", ""):
                events = [("error", {"threadId": ident, "turnId": ident, "willRetry": False,
                                     "error": {"message": self.fatal_error, "type": "bridge_error"}}),
                          ("turn/completed", {"threadId": ident, "turn": {"status": "failed", "error": {"message": self.fatal_error}}})]
            for method, params in events:
                target.put({"method": method, "params": params})
            return {"turn": {"id": ident}}
        return {}


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(b, 'Session', FakeSession)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        p = sock.getsockname()[1]
    assert b.start(p)
    yield p
    b.stop(p)


def post(p, obj):
    req = urllib.request.Request(b._url(p) + '/chat/completions', data=json.dumps(obj).encode(), headers={'Content-Type': 'application/json'})
    return urllib.request.urlopen(req, timeout=5)


def test_translate():
    instructions, items = b.translate([{'role': 'system', 'content': 'sys'}, {'role': 'developer', 'content': 'dev'}, {'role': 'assistant', 'content': 'old'}, {'role': 'user', 'content': [{'type': 'text', 'text': 'see'}, {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,abc'}}]}])
    assert instructions == 'sys\n\ndev'
    assert items == [{'type': 'text', 'text': 'Assistant: old'}, {'type': 'text', 'text': 'see'}, {'type': 'image', 'url': 'data:image/png;base64,abc'}]


@pytest.mark.parametrize('messages', [None, [{'role': 'tool', 'content': 'x'}], [{'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'https://example.com/a.png'}}]}]])
def test_translate_rejects_bad_inputs(messages):
    with pytest.raises(b.BridgeError) as exc:
        b.translate(messages)
    assert exc.value.status == 400


def test_usage_and_chunk():
    assert b.usage_map({'last': {'inputTokens': 5, 'outputTokens': 2, 'cachedInputTokens': 1}}) == {'prompt_tokens': 5, 'completion_tokens': 2, 'total_tokens': 7, 'prompt_tokens_details': {'cached_tokens': 1}}
    assert b.chunk('id', 123, 'model', {'content': 'a'})['choices'] == [{'index': 0, 'delta': {'content': 'a'}, 'finish_reason': None}]


def test_models_and_lifecycle(server):
    assert b.health(server)['service'] == 'codex-bridge'
    assert b.start(server)
    assert b._get(b._url(server) + '/models')['data'][0]['id'] == 'test-model'
    b.stop(server)
    b.stop(server)
    assert b.health(server) is None
    assert b.start(server)


def test_stream_and_nonstream(server):
    payload = {'messages': [{'role': 'user', 'content': 'hi'}], 'stream': True, 'reasoning_effort': 'none'}
    with post(server, payload) as response:
        frames = response.read().decode().split('\n\n')
    assert frames[-2] == 'data: [DONE]'
    chunks = [json.loads(frame[6:]) for frame in frames[:-2]]
    assert chunks[0]['choices'][0]['delta']['content'] == 'hello 1'
    assert chunks[1]['choices'][0]['finish_reason'] == 'stop'
    assert chunks[2]['usage']['total_tokens'] == 7
    payload['stream'] = False
    with post(server, payload) as response:
        answer = json.load(response)
    assert answer['choices'][0]['message']['content'] == 'hello 2'
    assert answer['usage']['prompt_tokens_details']['cached_tokens'] == 1


@pytest.mark.parametrize('payload,expected', [({'messages': [], 'model': 'bad'}, 'At least'), ({'messages': [{'role': 'user', 'content': 'x'}], 'model': 'bad'}, 'Unknown model'), ({'messages': [{'role': 'user', 'content': 'x'}], 'effort': 'huge'}, 'Invalid effort')])
def test_http_errors(server, payload, expected):
    with pytest.raises(urllib.error.HTTPError) as exc:
        post(server, payload)
    assert exc.value.code == 400
    assert expected in json.load(exc.value)['error']['message']


def test_a_reconnecting_notice_from_codex_does_not_fail_the_turn(server, monkeypatch):
    monkeypatch.setattr(FakeSession, "retry_error", True, raising=False)
    with post(server, {"messages": [{"role": "user", "content": "hi"}]}) as response:
        answer = json.load(response)
    assert answer["choices"][0]["message"]["content"].startswith("hello ")
    assert answer["usage"]["total_tokens"] == 7


def test_a_real_codex_error_is_reported_with_its_message(server, monkeypatch):
    monkeypatch.setattr(FakeSession, "fatal_error", "Codex said no", raising=False)
    with pytest.raises(urllib.error.HTTPError) as exc:
        post(server, {"messages": [{"role": "user", "content": "hi"}]})
    assert exc.value.code == 502 and "Codex said no" in json.load(exc.value)["error"]["message"]


def test_quick_bridge_codes(monkeypatch):
    monkeypatch.setattr(b, 'health', lambda *args: None)
    monkeypatch.setattr(b, 'codex_path', lambda: None)
    assert b.quick_bridge(123)['code'] == 'no-codex'
    monkeypatch.setattr(b, 'codex_path', lambda: 'codex')
    monkeypatch.setattr(b, 'login_status', lambda: (False, 'no'))
    assert b.quick_bridge(123)['code'] == 'not-logged-in'
    monkeypatch.setattr(b, 'login_status', lambda: (True, 'yes'))
    monkeypatch.setattr(b, 'start', lambda p: False)
    assert b.quick_bridge(123)['code'] == 'bridge-down'
    monkeypatch.setattr(b, 'health', lambda *args: {'ok': True})
    monkeypatch.setattr(b, '_get', lambda *args, **kwargs: {'data': [{'id': 'test'}]})
    assert b.quick_bridge(123) == {'ok': True, 'code': 'ready', 'message': 'Codex bridge is running.', 'base_url': 'http://127.0.0.1:123/v1', 'models': ['test']}


def test_concurrent_requests(server):
    def request(_):
        with post(server, {'messages': [{'role': 'user', 'content': 'hi'}]}) as response:
            return json.load(response)['choices'][0]['message']['content']
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(request, range(12)))
    assert len(set(results)) == 12


def test_an_invalid_bridge_port_setting_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv("ZERODIVE_CODEX_BRIDGE_PORT", "not-a-port")
    assert b.port() == b.DEFAULT_PORT
    monkeypatch.setenv("ZERODIVE_CODEX_BRIDGE_PORT", "70000")
    assert b.port() == b.DEFAULT_PORT
    monkeypatch.setenv("ZERODIVE_CODEX_BRIDGE_PORT", "9001")
    assert b.port() == 9001


def test_closing_a_session_wakes_rpc_callers_and_thread_readers_at_once():
    s = b.Session()
    pending, events = queue.Queue(), queue.Queue()
    s.pending[1], s.threads["t1"] = pending, events
    s.close()
    assert pending.get_nowait() == {"_closed": True} and events.get_nowait() == {"_closed": True}
    assert s.pending == {} and s.threads == {}
