"""The Codex subscription as a ZeroDive provider: its rows in the provider list, a model list from the
local bridge, reasoning effort without a "none" level, and the Quick bridge check on the settings page."""
import time

import pytest

from zerodive import models
from zerodive.models import Model, Offer, Provider


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(models, "CONFIG", {})
    monkeypatch.setattr(models, "CHOICE", {})


# --- provider table --------------------------------------------------------------------------
def test_codex_is_a_keyless_provider_with_its_own_bridge_address():
    assert isinstance(models.PROVIDERS["codexbridge"], Provider)
    assert "codexbridge" in models.KEYLESS and "codexbridge" in models.TITLES and models.TITLES["codexbridge"] == "Codex bridge"
    assert models.address("codexbridge") == ("http://127.0.0.1:8792/v1", {})


def test_the_bridge_address_can_be_changed(clean, monkeypatch):
    monkeypatch.setitem(models.CONFIG, "ZERODIVE_CODEX_URL", "http://127.0.0.1:9999/v1/")
    assert models.address("codexbridge") == ("http://127.0.0.1:9999/v1", {})


def test_a_saved_codex_model_is_chosen_when_it_is_the_only_bridge_up(clean, monkeypatch):
    monkeypatch.setattr(models, "bridge_up", lambda timeout=0.6: False)
    monkeypatch.setattr(models.codex_bridge, "health", lambda port=None, timeout=0.6: None)
    with pytest.raises(models.ModelError):
        models.pick("")
    monkeypatch.setattr(models.codex_bridge, "health", lambda port=None, timeout=0.6: {"ok": True, "service": "codex-bridge"})
    assert models.pick("") == ("codexbridge", "gpt-6.1-terra")
    assert models.pick("codexbridge:gpt-6.2-sol") == ("codexbridge", "gpt-6.2-sol")


# --- model list ---------------------------------------------------------------------------------
def test_the_model_list_comes_from_the_bridge_with_its_levels_and_vision(clean, monkeypatch):
    rows = [
        {"id": "gpt-6.2-sol", "title": "GPT-6.2 Sol", "levels": ["low", "medium", "high", "xhigh", "max", "ultra"], "vision": True},
        {"id": "gpt-6.1-terra", "levels": ["low", "medium", "high", "xhigh", "max"], "vision": True},
        {"id": "gpt-7-preview", "title": "GPT-7 Preview", "levels": ["minimal", "low", "bogus"], "vision": False},
    ]
    monkeypatch.setattr(models, "_rows", lambda provider, params=None: rows if provider == "codexbridge" else [])
    offers = models.list_models("codexbridge")
    assert [o.id for o in offers] == ["gpt-6.1-terra", "gpt-6.2-sol", "gpt-7-preview"]
    assert [o.title for o in offers] == ["GPT-6.1 Terra", "GPT-6.2 Sol", "GPT-7 Preview"]
    terra, sol, preview = offers
    assert terra.levels == ["low", "medium", "high", "xhigh", "max"] and terra.vision is True and terra.most == 0
    assert sol.levels == ["low", "medium", "high", "xhigh", "max"] and preview.levels == ["minimal", "low"] and preview.vision is False
    assert "none" not in terra.levels


def test_a_bridge_that_answers_with_an_error_gets_a_clear_message(clean, monkeypatch):
    import json

    import httpx

    class Reply:
        def __init__(self, status, body):
            self.status_code, self.body = status, body

        def json(self):
            return json.loads(self.body)
    monkeypatch.setattr(models.httpx, "get", lambda *a, **k: Reply(503, '{"error": {"message": "Codex app-server exited."}}'))
    with pytest.raises(models.ModelError) as e:
        models.list_models("codexbridge")
    assert "Codex bridge: Codex app-server exited." in str(e.value)

    def down(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(models.httpx, "get", down)
    with pytest.raises(models.ModelError) as e:
        models.list_models("codexbridge")
    assert "Codex bridge is not running" in str(e.value) and "Quick bridge" in str(e.value)


# --- how a Codex model thinks ---------------------------------------------------------------------
def test_codex_efforts_have_no_none_and_the_effort_is_passed_through(clean):
    assert models.levels_of("codexbridge", "gpt-6.1-terra") == ["low", "medium", "high", "xhigh", "max"]
    assert models.nearest("none", models.levels_of("codexbridge", "gpt-6.1-terra")) == "low"
    low = Model("codexbridge:gpt-6.1-terra", "low")
    assert low.extra == {"reasoning_effort": "low"} and low.quick is None and low.room == models.ROOM["low"]
    assert Model("codexbridge:gpt-6.1-terra", "high").extra == {"reasoning_effort": "high"}
    assert Model("codexbridge:gpt-6.1-terra", "").extra == {"reasoning_effort": "low"}
    assert low.title == "GPT-6.1 Terra" and low.provider == "codexbridge"


# --- Quick bridge on the settings page -------------------------------------------------------------
class _UI:
    def __init__(self):
        self.items = []

    def put(self, fn):
        self.items.append(fn)


class _App:
    def __init__(self):
        self.ui, self.notes = _UI(), []
        self.bench_running = False
        self.busy = False

    def _announce(self, text):
        self.notes.append(text)


def _panel():
    from zerodive import panel as panel_mod
    p = panel_mod.Panel.__new__(panel_mod.Panel)
    p.app, p.page, p.ears, p.shown, p.bridge_busy, p.bridge_report = _App(), "codexbridge", False, True, False, None
    p.bridge_note, p.bridge_bad = "", False
    p.rendered = []
    p.codex_bridge_page = lambda: p.rendered.append("codexbridge")
    p.providers = lambda: p.rendered.append("providers")
    p.models = lambda name: p.rendered.append(("models", name))
    p.key = lambda name: p.rendered.append(("key", name))
    return p, panel_mod


def test_quick_bridge_checks_in_the_background_and_reports_the_models(monkeypatch):
    p, panel_mod = _panel()
    report = {"ok": True, "code": "ready", "message": "Codex bridge is running.", "models": ["gpt-6.1-terra", "gpt-6.2-sol"],
              "base_url": "http://127.0.0.1:8792/v1"}
    monkeypatch.setattr(panel_mod.codex_bridge, "quick_bridge", lambda port=None: report)
    p._bridge_check()
    assert p.bridge_busy is True and p.bridge_report is None and p.rendered
    deadline = time.monotonic() + 2
    while not p.app.ui.items and time.monotonic() < deadline:
        time.sleep(0.01)
    assert p.app.ui.items, "the background check never reported back"
    p.app.ui.items.pop()()
    assert p.bridge_busy is False and p.bridge_report == report and p.bridge_bad is False
    assert "2 models ready" in p.bridge_note
    assert "Checking the Codex bridge." in p.app.notes and "2 models ready" in p.app.notes[-1]


def test_a_failed_quick_bridge_explains_what_to_do(monkeypatch):
    p, panel_mod = _panel()
    report = {"ok": False, "code": "not-logged-in", "message": "Sign in with ChatGPT by running: codex login",
              "base_url": "http://127.0.0.1:8792/v1", "models": []}
    monkeypatch.setattr(panel_mod.codex_bridge, "quick_bridge", lambda port=None: report)
    p._bridge_check()
    deadline = time.monotonic() + 2
    while not p.app.ui.items and time.monotonic() < deadline:
        time.sleep(0.01)
    p.app.ui.items.pop()()
    assert p.bridge_report == report and p.bridge_bad is True and "codex login" in p.bridge_note


def test_the_bridge_button_cannot_be_pressed_twice_at_once():
    p, panel_mod = _panel()
    called = []
    panel_mod.codex_bridge.quick_bridge = lambda port=None: called.append(1)
    p.bridge_busy = True
    p._bridge_check()
    assert called == [] and p.bridge_report is None


def test_provider_rows_send_codex_to_its_bridge_page_and_others_to_models_or_key():
    p, _ = _panel()
    p._pick_provider("codexbridge", True)
    p._pick_provider("openrouter", True)
    p._pick_provider("groq", False)
    assert p.rendered == ["codexbridge", ("models", "openrouter"), ("key", "groq")]
