"""One streaming client for every provider that speaks the OpenAI chat format, hosted or local."""
from __future__ import annotations

import base64
import copy
import io
import json
import os
import queue
import random
import re
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

import httpx

from . import codex_bridge

if TYPE_CHECKING:
    from .codex import Client as CodexClient

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"
WINDOW = ROOT / "window.json"       # holds what was chosen in the window, under "brain"
SETTINGS = ROOT / ".zerodive.json"  # what `calibrate` learned about each model; no secrets


@dataclass(frozen=True)
class Provider:
    url: str
    key: str                                     # name of the environment variable that holds the key
    model: str = ""                              # default model
    extra: dict = field(default_factory=dict)    # how this provider switches thinking off
    vision: bool = True


PROVIDERS = {
    "deepseek": Provider("https://api.deepseek.com", "DEEPSEEK_API_KEY", "deepseek-flash", {"thinking": {"type": "disabled"}}),
    "openrouter": Provider("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "deepseek/deepseek-v4.1-flash-1214",
                           {"reasoning": {"enabled": False}, "provider": {"sort": "latency"}}),
    "openai": Provider("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-6-luna", {"reasoning_effort": "none"}),
    "codex": Provider("", "", "default"),
    "anthropic": Provider("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-haiku-5-5"),
    "gemini": Provider("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-3.5-flash-lite"),
    "moonshot": Provider("https://api.moonshot.ai/v1", "MOONSHOT_API_KEY", "kimi-k3.2-flash", {"reasoning_effort": "low"}),
    "fireworks": Provider("https://api.fireworks.ai/inference/v1", "FIREWORKS_API_KEY"),
    "groq": Provider("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "ollama": Provider("http://127.0.0.1:11434/v1", ""),
    "lmstudio": Provider("http://127.0.0.1:1234/v1", ""),
    # OpenCode Go through the local OpenCode Go bridge (no API key: the bridge holds the OpenCode login).
    # The fast, non-thinking Flash variant is the default computer-use brain.
    "opencodego": Provider("http://127.0.0.1:8791/v1", "", "deepseek-v4.1-flash-fast", {"reasoning_effort": "none"}),
    # Codex subscription (the ChatGPT login of the Codex CLI) through the bundled local OpenAI-compatible
    # bridge on 127.0.0.1:8792 (no API key). The native "codex" provider above talks to the Codex CLI itself;
    # keep this one too so the bridge can also serve other clients and give a model list with its own levels.
    "codexbridge": Provider("http://127.0.0.1:8792/v1", "", "gpt-6.1-terra", {"reasoning_effort": "low"}),
    "custom": Provider("", "ZERODIVE_API_KEY"),     # address in ZERODIVE_BASE_URL
}

# Friendly names and the order Codex models are listed in (the bridge's list is merged in, so newer ones show up too).
CODEX_MODELS = [
    ("gpt-6.1-terra", "GPT-6.1 Terra"),
    ("gpt-6.2-sol", "GPT-6.2 Sol"),
    ("gpt-6.3-astra", "GPT-6.3 Astra"),
    ("gpt-6.2-astra", "GPT-6.2 Astra"),
    ("gpt-6.1-sol", "GPT-6.1 Sol"),
    ("gpt-6-astra", "GPT-6 Astra"),
    ("gpt-6-sol", "GPT-6 Sol"),
    ("gpt-6-luna", "GPT-6 Luna"),
    ("gpt-5.6-luna", "GPT-5.6 Luna"),
]

# OpenCode Go models known to work through the bridge. The bridge's own /models list is merged in;
# this keeps the fast Flash variant and friends visible even though /models only lists a subset.
OPENCODEGO_MODEL = "deepseek-v4.1-flash-fast"
OPENCODEGO_MODELS = [
    ("deepseek-v4.1-flash-fast", "DeepSeek V4.1 Flash Fast"),
    ("deepseek-v4.1-flash", "DeepSeek V4.1 Flash"),
    ("gpt-6-luna", "GPT-6 Luna"),
    ("glm-5.4", "GLM-5.4"),
    ("glm-5.3-fast", "GLM-5.3 Fast"),
    ("kimi-k3.1-pro-fast", "Kimi K3.1 Pro Fast"),
    ("kimi-k3.2-flash", "Kimi K3.2 Flash"),
    ("minimax-m4", "MiniMax M4"),
]
KEYLESS = {"opencodego", "codex", "codexbridge"}         # need no API key; nothing to paste on their key page


SPEECH_ONLY = {"mistral": Provider("https://api.mistral.ai/v1", "MISTRAL_API_KEY"), "pc": Provider("", "")}
SPEECH = ["openrouter", "mistral", "openai", "groq", "pc"]     # those that can write down speech
PC_EARS = "pc:TinyASR"               # writes down speech on this PC, without a key: used when no other is set up


FREE_BACKUPS = ["google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free"]


TITLES = {"deepseek": "DeepSeek", "openrouter": "OpenRouter", "openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Google Gemini",
          "codex": "ChatGPT (via Codex)",
          "moonshot": "Moonshot (Kimi)", "fireworks": "Fireworks", "groq": "Groq", "ollama": "Ollama", "lmstudio": "LM Studio",
          "opencodego": "OpenCode Go", "codexbridge": "Codex bridge", "custom": "Other address", "mistral": "Mistral",
          "pc": "This Mac" if sys.platform == "darwin" else "This PC"}
LEVELS = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]
# Thinking counts against the length of the reply, so it gets room of its own.
ROOM = {"none": 0, "minimal": 2000, "low": 4000, "medium": 8000, "high": 12000, "xhigh": 24000, "max": 24000}
_NOT_CHAT = re.compile(r"embed|tts|whisper|audio|image|moderation|realtime|transcri|dall-e|sora|veo|imagen|live|rerank|guard|aqa|deep-research|antigravity|computer-use|robotics|lyria|nano-banana|morph-v3|relace-|:batch$")


def levels_of(provider: str, model: str) -> list[str]:
    """Thinking efforts a provider's own documentation lists. OpenRouter says it per model instead, see `list_models`."""
    if provider == "codex":
        return []                    # the signed-in account's model list supplies the choices
    if provider == "deepseek":
        return ["none", "low", "high", "max"]
    if provider == "opencodego":
        # The OpenCode Go bridge passes reasoning_effort through. DeepSeek V4.1 Flash takes none/low/high/max.
        return ["none", "low", "high", "max"] if "deepseek-v4.1-flash" in model.lower() else ["none", "low", "medium", "high"]
    if provider == "codexbridge":
        # Codex models always think at some effort; the bridge's model list says which levels each one offers.
        return ["low", "medium", "high", "xhigh", "max"]
    if provider == "openai":
        return ["none", "low", "medium", "high", "xhigh"]
    if provider == "gemini":
        if "2.5" in model:
            return ["none", "low", "medium", "high"]
        return ["low", "medium", "high"] if re.search(r"gemini-4", model) else ["minimal", "low", "medium", "high"]
    if provider == "moonshot":
        return ["low", "high", "max"]
    if provider == "anthropic":
        return []                    # its OpenAI-style address ignores the effort
    return ["none", "low", "medium", "high"]


def nearest(effort: str, levels: list[str]) -> str:
    """The same effort if the model has it, else the next lower one, else its lowest."""
    if not levels:
        return ""
    at = LEVELS.index(effort) if effort in LEVELS else 0
    return max((x for x in levels if LEVELS.index(x) <= at), key=LEVELS.index, default=min(levels, key=LEVELS.index))


class ModelError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class IncompleteReply(ModelError):
    """The stream stopped mid-plan. Discard any buffered line and observe again."""


CONFIG: dict[str, str] = {}  # only what is in ZeroDive's own .env
EARS: dict = {}              # who writes down speech, when that was chosen in the window: model, title
CHOICE: dict = {}            # what was chosen in the window: model, effort, title, levels, vision, most


def load_choice(path: Path = WINDOW) -> None:
    try:
        saved = json.loads(path.read_text("utf-8"))
        brain, ears = saved.get("brain"), saved.get("ears")
    except (OSError, ValueError, AttributeError):
        brain = ears = None
    if isinstance(ears, dict) and ears.get("model"):
        EARS.clear()
        EARS.update(ears)
        if str(EARS["model"]).startswith("pc:"):         # chosen when this PC still had another model
            EARS.update(model=PC_EARS, title=speech_title(PC_EARS))
    if isinstance(brain, dict) and brain.get("model"):
        CHOICE.clear()
        CHOICE.update(brain)


def save_env(name: str, value: str) -> None:
    """Write one setting to .env and leave every other line as it is."""
    value = value.strip()
    if not value or re.search(r"\s", value):
        raise ValueError("no spaces, please")
    rows = ENV.read_text(encoding="utf-8-sig").splitlines() if ENV.exists() else []
    at = [i for i, row in enumerate(rows) if row.strip().partition("=")[0].strip() == name]
    if at:
        rows[at[-1]] = f"{name}={value}"
    else:
        rows.append(f"{name}={value}")
    ENV.write_text("\n".join(rows) + "\n", encoding="utf-8")
    CONFIG[name] = value


def load_env(path: Path = ENV) -> None:
    """Keys set in Windows for other tools are left alone unless .env says ZERODIVE_USE_SYSTEM_KEYS=1."""
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, eq, value = line.strip().partition("=")
            if eq and not name.startswith("#") and value.strip():
                CONFIG[name.strip()] = value.strip().strip("\"'")
    if CONFIG.get("ZERODIVE_USE_SYSTEM_KEYS") == "1":
        for p in (*PROVIDERS.values(), *SPEECH_ONLY.values()):
            if p.key and os.environ.get(p.key):
                CONFIG.setdefault(p.key, os.environ[p.key])
    load_choice()


def bridge_up(timeout: float = 0.6) -> bool:
    """Is the local OpenCode Go bridge answering? It needs no API key (the bridge holds the OpenCode login)."""
    url = (CONFIG.get("ZERODIVE_OPENCODEGO_URL") or PROVIDERS["opencodego"].url).rstrip("/")
    try:
        return httpx.get(url + "/models", timeout=timeout).status_code == 200
    except Exception:  # noqa: BLE001 - unreachable simply means it cannot be used
        return False


def pick(spec: str = "") -> tuple[str, str]:
    """'deepseek', 'openrouter:qwen/qwen4-35b-a3b', or nothing: the first provider with a key, else the local OpenCode Go bridge."""
    spec = spec or CHOICE.get("model", "") or CONFIG.get("ZERODIVE_MODEL", "")
    if spec:
        name, _, model = spec.partition(":")
        if name not in PROVIDERS:
            raise ModelError(f'unknown provider "{name}". Use one of: {", ".join(PROVIDERS)}')
        model = model or PROVIDERS[name].model
        if not model:
            raise ModelError(f"say which model, for example {name}:model-name")
        return name, model
    for name, p in PROVIDERS.items():
        if p.key and p.model and CONFIG.get(p.key):
            return name, p.model
    # No key anywhere: the local OpenCode Go bridge needs none. Use its fast default when it is running.
    if bridge_up():
        return "opencodego", PROVIDERS["opencodego"].model
    if codex_bridge.health():
        return "codexbridge", PROVIDERS["codexbridge"].model
    raise ModelError("no API key found. Put one in the .env file (see .env.example), or run the OpenCode Go bridge")


@dataclass
class Timing:
    first: float = 0.0   # ms until the first word
    total: float = 0.0
    tokens_in: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0


def provider_of(name: str) -> Provider:
    return PROVIDERS.get(name) or SPEECH_ONLY[name]


def address(provider: str) -> tuple[str, dict]:
    """Where a provider is, and the headers it wants."""
    p = provider_of(provider)
    if provider == "custom":
        url = CONFIG.get("ZERODIVE_BASE_URL", "")
    elif provider == "opencodego":
        url = CONFIG.get("ZERODIVE_OPENCODEGO_URL") or p.url
    elif provider == "codexbridge":
        url = CONFIG.get("ZERODIVE_CODEX_URL") or codex_bridge.base_url()
    else:
        url = p.url
    url = url.rstrip("/")
    if not url:
        raise ModelError("the address (ZERODIVE_BASE_URL) is not set")
    key = CONFIG.get(p.key, "") if p.key else ""
    if p.key and not key and provider != "custom":
        raise ModelError(f"{p.key} is not set. Right-click the bar to add it, or put it in the .env file")
    return url, {"Authorization": f"Bearer {key}"} if key else {}


@dataclass
class Offer:
    """One model in a provider's list."""
    id: str
    title: str
    price: str = ""
    vision: bool = True
    levels: list[str] | None = None
    most: int = 0            # the longest reply it can write, thinking included
    created: float = 0


def _rows(provider: str, params: dict | None = None) -> list[dict]:
    """What the provider answers when it is asked for its models."""
    url, headers = address(provider)
    if provider == "anthropic":
        headers = {"x-api-key": CONFIG.get("ANTHROPIC_API_KEY", ""), "anthropic-version": "2023-06-01"}
    title = TITLES[provider]
    try:
        r = httpx.get(url + "/models", headers=headers, params={"limit": 1000} if provider == "anthropic" else params, timeout=20)
    except httpx.HTTPError as e:
        if provider == "codexbridge":
            raise ModelError("The Codex bridge is not running. Open Provider, choose Codex bridge and press Quick bridge.") from e
        raise ModelError(f"{title} is not running on this computer" if provider in ("ollama", "lmstudio") else f"could not reach {title}") from e
    if provider == "codexbridge" and r.status_code != 200:
        try:
            why = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            why = f"status {r.status_code}"
        raise ModelError(f"Codex bridge: {why}", r.status_code)
    if r.status_code in (400, 401, 403):
        raise ModelError(f"{title} did not accept the key", 401)
    try:
        rows = r.json()["data"]
        assert r.status_code == 200
    except (ValueError, KeyError, TypeError, AssertionError) as e:
        raise ModelError(f"{title} did not send its list of models ({r.status_code})", r.status_code) from e
    return rows


def can_hear(spec: str) -> bool:
    """Is it a transcription model that needs no key, or whose key is there?"""
    provider, _, model = spec.partition(":")
    return spec == PC_EARS or bool(model and provider in SPEECH and CONFIG.get(provider_of(provider).key))


def ears() -> str:
    """Who writes down speech, as provider:model: the one chosen in the window, else what .env says. This PC only when it is chosen or nothing is."""
    env = [CONFIG.get(name, "") for name in ("ZERODIVE_STT_FINAL", "ZERODIVE_STT", "ZERODIVE_STT_BACKUP")]
    chosen = [x for x in ([EARS["model"]] if EARS.get("model") else env) if x]
    return next((x for x in chosen if can_hear(x)), chosen[0] if chosen else PC_EARS)


def listens_live(spec: str) -> bool:
    """Does it write the words down while they are spoken? The others get the finished sentence."""
    return spec.startswith("openrouter:inworld/") and "realtime" in spec


def model_title(provider: str, name: str) -> str:
    """A friendly name for a model, where this fork knows one."""
    if provider == "opencodego":
        return dict(OPENCODEGO_MODELS).get(name, name)
    if provider == "codexbridge":
        return dict(CODEX_MODELS).get(name, name)
    return name.rpartition("/")[2]


def speech_title(spec: str) -> str:
    """'openrouter:mistralai/voxtral-small-transcribe-3-1' -> 'Voxtral Small Transcribe 3.1'"""
    name = re.sub(r"(?<=\b\d)-(?=\d\b)", ".", re.split(r"[/:]", spec.partition(":")[2].removesuffix(":free"))[-1])
    return " ".join(x[:1].upper() + x[1:] for x in name.split("-"))


REALTIME = ("inworld/inworld-stt-1.5-realtime", "inworld/inworld-stt-1.5-realtime:free")


def _unlisted(found: dict[str, Offer]) -> None:
    """OpenRouter files its realtime models under text, so they are missing from its list of transcribers. Ask for them by name."""
    def ask(name: str) -> dict:
        try:
            url, headers = address("openrouter")
            r = httpx.get(f"{url}/models/{name}/endpoints", headers=headers, timeout=8)
            data = r.json()["data"] if r.status_code == 200 else {}
            return data if data.get("endpoints") else {}
        except (ModelError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return {}
    names = [x for x in REALTIME if x not in found]
    with ThreadPoolExecutor(len(REALTIME)) as pool:
        for name, data in zip(names, pool.map(ask, names)):
            if data:
                free = name.endswith(":free")
                title = str(data.get("name") or name).split(": ", 1)[-1].removesuffix(" (free)") + (" (free)" if free else "")
                found[name] = Offer(name, title, ("Free \u00b7 " if free else "") + "words appear while you speak", created=data.get("created") or 0)


def list_transcribers(provider: str) -> list[Offer]:
    """The models of a provider that write down speech, and that ZeroDive can use."""
    found = {}
    for m in _rows(provider, {"output_modalities": "transcription"} if provider == "openrouter" else None):
        name = str(m.get("id", ""))
        live = listens_live(f"{provider}:{name}")
        if provider == "openrouter":
            if "transcription" not in ((m.get("architecture") or {}).get("output_modalities") or []) or "realtime" in name and not live:
                continue
        elif not re.search(r"transcribe|whisper", name) or re.search(r"realtime|diarize", name):
            continue
        offer = found[name] = Offer(name, str(m.get("name") or name).split(": ", 1)[-1] if provider == "openrouter" else name, created=m.get("created") or 0)
        try:
            each, more = float(m["pricing"]["prompt"]), float(m["pricing"]["completion"])
            if each == more == 0:
                offer.price = "Free"
            elif more == 0 and 1e-5 < each < 1e-3:             # by the second; others are paid by the token
                offer.price = f"${each * 3600:.2f} per hour of speech"
        except (KeyError, TypeError, ValueError):
            pass
        offer.price = " \u00b7 ".join(x for x in (offer.price, "words appear while you speak" if live else "") if x)
    if provider == "openrouter":
        _unlisted(found)
    if not found:
        raise ModelError(f"{TITLES[provider]} offers no transcription model that your key may use")
    return sorted(found.values(), key=lambda o: (-float(o.created) if isinstance(o.created, (int, float)) else 0, o.title.lower()))


def _opencodego_models() -> list[Offer]:
    """Models offered through the OpenCode Go bridge: its /models list plus the fast ones known to work."""
    by_id: dict[str, Offer] = {}
    for m in _rows("opencodego"):
        name = str(m.get("id") or "").removeprefix("models/")
        if name:
            by_id[name] = Offer(name, name)
    for name, title in OPENCODEGO_MODELS:
        offer = by_id.get(name) or Offer(name, title)
        if offer.title == offer.id:
            offer.title = title
        by_id[name] = offer
    order = {name: i for i, (name, _) in enumerate(OPENCODEGO_MODELS)}
    return sorted(by_id.values(), key=lambda o: (order.get(o.id, len(order)), o.title.lower()))


def _codex_models() -> list[Offer]:
    """Models the signed-in Codex subscription offers, through the local bridge. Levels and vision come from
    the bridge's own model list; nothing has an effort 'none', so quick mode is not used with them."""
    by_id: dict[str, Offer] = {}
    for m in _rows("codexbridge"):
        name = str(m.get("id") or "").strip()
        if not name:
            continue
        levels = [str(x) for x in (m.get("levels") or []) if str(x) in LEVELS] or ["low", "medium", "high"]
        by_id[name] = Offer(name, dict(CODEX_MODELS).get(name) or str(m.get("title") or name),
                            vision=bool(m.get("vision", True)), levels=levels, most=0)
    if not by_id:
        raise ModelError("The Codex bridge listed no models. Check that Codex is signed in: run codex login.")
    order = {name: i for i, (name, _) in enumerate(CODEX_MODELS)}
    return sorted(by_id.values(), key=lambda o: (order.get(o.id, len(order)), o.title.lower()))


def list_models(provider: str) -> list[Offer]:
    if provider == "opencodego":
        return _opencodego_models()
    if provider == "codex":
        from .codex import offers
        return offers()
    if provider == "codexbridge":
        return _codex_models()
    found = []
    for m in _rows(provider):
        name = str(m.get("id", "")).removeprefix("models/")
        if not name or _NOT_CHAT.search(name.lower()) and provider != "custom":
            continue
        offer = Offer(name, str(m.get("display_name") or m.get("name") or name).split(": ", 1)[-1], created=m.get("created") or 0)
        if provider == "openrouter":
            kinds, price, think = m.get("architecture") or {}, m.get("pricing") or {}, m.get("reasoning") or {}
            if "text" not in (kinds.get("output_modalities") or ["text"]):
                continue
            offer.vision = "image" in (kinds.get("input_modalities") or [])
            offer.most = (m.get("top_provider") or {}).get("max_completion_tokens") or 0
            can = [x for x in LEVELS if x in (think.get("supported_efforts") or [])]
            if not can and think and "supported_efforts" in think:
                can = LEVELS[:]                                    # null: every effort is accepted
            offer.levels = [x for x in can if x != "none" or not think.get("mandatory")]
            try:
                a, b = float(price["prompt"]) * 1e6, float(price["completion"]) * 1e6
                offer.price = "Free" if a == b == 0 else "" if a < 0 else f"${a:.2f} in \u00b7 ${b:.2f} out"
            except (KeyError, TypeError, ValueError):
                pass
        found.append(offer)
    best = PROVIDERS[provider].model
    return sorted(found, key=lambda o: (o.id != best, -float(o.created) if isinstance(o.created, (int, float)) else 0, o.title.lower()))


def _reason(problem: str) -> str:
    """The sentence inside a provider's error message."""
    try:
        found = json.loads(problem)
        found = found[0] if isinstance(found, list) else found
        found = found.get("error", found)
        return str(found.get("message") or found) if isinstance(found, dict) else str(found)
    except (ValueError, AttributeError, IndexError):
        return problem


UNSENT = "\n(The screenshot could not be sent, so you see only these words. Do not guess what a picture would show)"


class Model:
    def __init__(self, spec: str = "", effort: str = "", known: dict | None = None):
        """`known` is what the provider's list says about this model: title, levels, vision, most."""
        self.provider, self.name = pick(spec)
        self.spec = f"{self.provider}:{self.name}"
        if known is None and self.spec == CHOICE.get("model"):
            known, effort = CHOICE, effort or CHOICE.get("effort", "")
        known = known or {}
        p = PROVIDERS[self.provider]
        self.url, headers = ("", {}) if self.provider == "codex" else address(self.provider)
        self.title = known.get("title") or model_title(self.provider, self.name)
        self.levels = known["levels"] if known.get("levels") is not None else None if self.provider == "openrouter" else levels_of(self.provider, self.name)
        self.most = known.get("most") or 0
        self.effort, self.refused = effort, False
        self.thinking = False            # it is thinking right now
        self.tick = lambda: None         # the agent puts its "was I stopped?" here
        self.extra = self._switches(p, effort)
        self.room = ROOM[effort] if effort else 0 if p.extra else 4000
        if self.provider == "openrouter" and self.name == "deepseek/deepseek-v4.1-flash-1214":
            # The quickest hosts that got every trial command right; others step in if both are down.
            self.extra["provider"] = {"order": ["inworld/us", "relace/prime", "relace"], "allow_fallbacks": True}
        if self.provider == "openrouter" and self.name.endswith(":free") and CONFIG.get("ZERODIVE_BACKUPS") == "1":
            # Free models are often busy. OpenRouter then moves on to the next one in this list.
            self.extra["models"] = [self.name] + [m for m in FREE_BACKUPS if m != self.name]
        if self.provider in ("ollama", "lmstudio"):
            self.extra["temperature"] = 0        # small models: always the likeliest command, never a lucky draw
        # The same without thinking, for the quick steps. None when it always thinks, or never does.
        self.quick: dict | None = None
        if effort and effort != "none" and (self.levels is None or "none" in self.levels):
            self.quick = {**self._switches(p, "none"), **{k: v for k, v in self.extra.items() if k not in ("reasoning", "reasoning_effort", "thinking")}}
        self.vision = p.vision and known.get("vision", True) and CONFIG.get("ZERODIVE_VISION", "auto") != "never"
        self.timing = Timing()
        self.sleep = time.sleep          # the agent swaps in a sleep that Esc can interrupt
        if self.provider == "codex":
            from .codex import Client
            self.codex = Client()
        else:
            self.http = httpx.Client(http2=True, headers=headers, timeout=httpx.Timeout(180 if self.room else 60, connect=10),
                                     limits=httpx.Limits(keepalive_expiry=300))
        self._prime_lock, self._primed_at, self._primed_system = threading.Lock(), 0.0, ""   # see prime()
        saved = {}
        if SETTINGS.exists():
            saved = json.loads(SETTINGS.read_text(encoding="utf-8")).get(f"{self.provider}:{self.name}", {})
        self.scale, self.swap = saved.get("scale", "1000"), saved.get("swap", False)
        self.calibrated = saved.get("checked") == 2      # an older check used other instructions than a real task

    def apart(self) -> httpx.Client | CodexClient:
        """Give this copy a connection of its own, for long work beside a task: what ends the task's connection then does not end it too."""
        if self.provider == "codex":
            self.codex = type(self.codex)()
            return self.codex
        self.http = httpx.Client(http2=True, headers=self.http.headers, timeout=httpx.Timeout(180, connect=10))
        return self.http

    def twin(self) -> Model:
        """The same model once more, for thinking beside a task: a connection, a clock and a stop of its own."""
        other = copy.copy(self)
        other.timing, other.thinking = Timing(), False
        other.tick, other.sleep = (lambda: None), time.sleep
        other.apart()
        return other

    def _switches(self, p: Provider, effort: str) -> dict:
        """How this provider wants to hear the thinking effort. Without one: thinking off, where that is possible."""
        if not effort:
            return dict(p.extra)
        if self.provider == "openrouter":
            return {**p.extra, "reasoning": {"enabled": False} if effort == "none" else {"effort": effort}}
        if self.provider == "deepseek":
            return dict(p.extra) if effort == "none" else {"thinking": {"type": "enabled"}, "reasoning_effort": effort}
        return {} if self.provider == "anthropic" else {"reasoning_effort": effort}

    def check(self) -> float:
        """One tiny request, to know that the model answers before it is used. Returns the seconds it took."""
        started = time.perf_counter()
        if not "".join(self.stream("You are being tested.", "Reply with the one word: ready", max_tokens=200, tries=1)).strip():
            raise ModelError("it sent an empty answer")
        return time.perf_counter() - started

    def close(self) -> None:
        if self.provider == "codex":
            return self.codex.close()
        self.http.close()

    def warm(self) -> None:
        """Open the connection early so the first request skips the handshake."""
        if self.provider == "codex":
            return
        try:
            self.http.head(self.url + "/models", timeout=5)
        except httpx.HTTPError:
            pass

    # How long a provider is assumed to keep a prompt cache warm without a request to that prompt.
    CACHE_TTL = 240.0

    def _system_message(self, system: str) -> dict:
        """The system prompt as a message. The text is never altered, so it stays a stable cacheable prefix.
        OpenRouter's Anthropic and Gemini models need an explicit cache breakpoint; every other provider
        (OpenAI, DeepSeek, OpenCode Go, Groq, local servers, ...) caches a repeated prefix by itself."""
        if self.provider == "openrouter" and re.match(r"^(anthropic/|google/gemini)", self.name.lower()):
            return {"role": "system", "content": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]}
        return {"role": "system", "content": system}

    def prime(self, system: str, ttl: float | None = None) -> bool:
        """Warm the connection and the provider's prompt cache for `system` in the background.

        It sends one tiny request whose first message is the exact system prompt of a real task, so the
        provider writes that prefix into its cache before the user's first request needs it. It does not
        touch the agent's timing or request state. Skipped when this model already used the same system
        prompt within the cache lifetime. Returns True when a priming request was started."""
        ttl = self.CACHE_TTL if ttl is None else ttl
        if not system or self.provider == "codex":
            return False
        now = time.monotonic()
        with self._prime_lock:
            if self._primed_system == system and now - self._primed_at < ttl:
                return False
            self._primed_system, self._primed_at = system, now
        body = {"model": self.name, "stream": False, "max_tokens": 32,
                "messages": [self._system_message(system), {"role": "user", "content": "ok"}]}

        def work():
            try:
                self.http.post(self.url + "/chat/completions", json={**body, **(self.quick or self.extra)}, timeout=30)
            except Exception:  # noqa: BLE001 - warming is best effort and must never raise
                pass
        threading.Thread(target=work, daemon=True).start()
        return True

    def save_scale(self, scale: str, swap: bool) -> None:
        self.scale, self.swap, self.calibrated = scale, swap, True
        data = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
        data[f"{self.provider}:{self.name}"] = {"scale": scale, "swap": swap, "checked": 2}
        SETTINGS.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def stream(self, system: str, text: str, image: str = "", max_tokens: int = 1200, tries: int = 4,
               earlier: list[tuple[str, str]] = (), think: bool = True, deep: bool | float = False) -> Iterator[str]:
        """Yield the reply as it is written. Closing the generator stops the request. `earlier`: older pictures, each with a few words.
        Without `think` it answers at once, where the model can do that, whatever effort was chosen. `deep`: this once it thinks, also when
        thinking is off. A number is how many seconds that may take: without a word by then, it is asked again and answers at once."""
        longest = None if deep is True or not deep else time.perf_counter() + deep
        quick, room, extra = bool(self.quick) and not think and not deep, 0, {}
        if deep and self.effort in ("", "none") and "low" in (["low"] if self.levels is None else self.levels):
            extra, room = {k: v for k, v in self._switches(PROVIDERS[self.provider], "low").items() if k in ("reasoning", "reasoning_effort", "thinking")}, 2 * ROOM["low"]
        if self.provider == "codex":
            effort = "none" if quick else extra.get("reasoning_effort", self.effort)
            yield from self.codex.stream(self, system, text, image, earlier, effort, max_tokens)      # it listens for a stop itself
            return
        over, got = threading.Event(), queue.Queue()

        def read() -> None:
            try:
                for piece in self._read(over, text, image, earlier, system, max_tokens, tries, quick, room, extra):
                    got.put((piece, None))
                got.put((None, None))
            except BaseException as e:  # noqa: BLE001 - it is raised where the reply is read
                got.put((None, e))
        # On a thread of its own: a provider can be silent for minutes, and a stop must not wait for its next word.
        threading.Thread(target=read, daemon=True, name="ZeroDive reply").start()
        try:
            while True:
                try:
                    piece, problem = got.get(timeout=0.02)
                except queue.Empty:
                    self.tick()
                    if longest and time.perf_counter() > longest:
                        break
                    continue
                longest = None
                if problem:
                    raise problem
                if piece is None:
                    return
                yield piece
        finally:
            over.set()
            self.thinking = False
        yield from self.stream(system, text, image, max_tokens, tries, earlier, think=False)

    def _read(self, over, text, image, earlier, system, max_tokens, tries, quick, room, extra) -> Iterator[str]:
        """The request itself. Once `over` is set nobody wants the reply any more: it is dropped, and not asked for again."""
        def go_on() -> None:
            if over.is_set():
                raise GeneratorExit
            self.tick()
        content: object = text
        if image:
            content = [{"type": "text", "text": text}]
            for words, picture in [*earlier, ("The screen now:" if earlier else "", image)]:
                content += [{"type": "text", "text": words}] if words else []
                content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + picture}})
        body = {"model": self.name, "stream": True, "max_tokens": max_tokens if quick else self._length(max_tokens + room), "stream_options": {"include_usage": True},
                "messages": [self._system_message(system), {"role": "user", "content": content}]}
        self.timing, unseen = Timing(), False
        t = self.timing
        self._primed_system, self._primed_at = system, time.monotonic()      # a real request keeps the prompt cache warm too
        for attempt in range(4):
            go_on()
            started, got_text, ended, complete = time.perf_counter(), False, "", False
            last = attempt >= tries - 1
            try:
                with self.http.stream("POST", self.url + "/chat/completions", json={**body, **(self.quick if quick else self.extra), **extra}) as r:
                    if r.status_code >= 400:
                        problem = r.read().decode("utf-8", "replace")[:400]
                        if r.status_code in (400, 422) and extra and attempt < 3:
                            extra, tries = {}, max(tries, attempt + 2)       # it cannot think, so it answers as always
                            continue
                        if r.status_code in (400, 422) and quick and attempt < 3 and re.search("reason|thinking", problem, re.I):
                            self.quick, quick = None, False          # it cannot answer without thinking
                            body["max_tokens"] = self._length(max_tokens)
                            tries = max(tries, attempt + 2)
                            continue
                        if r.status_code in (400, 422) and attempt < 3 and self._drop_unsupported(problem, body, max_tokens):
                            tries = max(tries, attempt + 2)
                            continue
                        if r.status_code in (400, 422) and attempt < 3 and isinstance(body["messages"][1]["content"], list):
                            # Some hosts refuse every picture without naming it as the reason. The words alone may still do.
                            body["messages"][1]["content"], unseen, tries = text + UNSENT, True, max(tries, attempt + 2)
                            continue
                        if r.status_code == 402 and "in-flight" in problem and not last:
                            self.sleep(0.5)          # little credit is left, and the speech is still being written down
                            continue
                        if r.status_code in (429, 500, 502, 503, 529) and not last:
                            # Free models share a busy limit that takes seconds to clear; each try may count against the day.
                            wait = (3 if r.status_code == 429 else 0.5) * 2 ** attempt
                            asked = r.headers.get("retry-after", "")
                            self.sleep(min(float(asked) if asked.replace(".", "", 1).isdigit() else wait, 15))
                            continue
                        if r.status_code == 429:
                            raise ModelError("The AI model is busy or its free limit is used up. Try again in a minute.", 429)
                        raise ModelError(f"{TITLES[self.provider]} answered {r.status_code}: {_reason(problem)}", r.status_code)
                    if unseen:
                        self.vision = False      # it was the picture, so no more of them
                    for line in r.iter_lines():
                        go_on()
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            complete = True
                            break
                        chunk = json.loads(data)
                        if chunk.get("error"):
                            raise ModelError(f"{self.provider}: {str(chunk['error'])[:300]}")
                        if use := chunk.get("usage"):
                            t.tokens_in, t.tokens_out = use.get("prompt_tokens", 0), use.get("completion_tokens", 0)
                            # Every provider names cached prompt tokens differently: OpenRouter and OpenAI
                            # under prompt_tokens_details, DeepSeek as prompt_cache_hit_tokens, Anthropic-style
                            # gateways as cache_read_input_tokens. Read all of them so cache hits show up everywhere.
                            details = use.get("prompt_tokens_details") or {}
                            t.tokens_cached = int(details.get("cached_tokens") or use.get("prompt_cache_hit_tokens")
                                                  or use.get("cache_read_input_tokens") or 0)
                        for choice in chunk.get("choices") or []:
                            delta = choice.get("delta") or {}
                            piece = delta.get("content")
                            ended = str(choice.get("finish_reason") or ended).lower()
                            if ended == "max_tokens":
                                ended = "length"
                            if not piece and (delta.get("reasoning") or delta.get("reasoning_content")):
                                self.thinking = True
                            if piece:
                                self.thinking = False
                                if not got_text:
                                    got_text, t.first = True, (time.perf_counter() - started) * 1000
                                yield piece
                    t.total = (time.perf_counter() - started) * 1000
                    if ended == "length" and not got_text and self.quick and not quick and attempt < 3:
                        quick, body["max_tokens"] = True, max_tokens     # it thought until its reply was full: once more, without
                        tries = max(tries, attempt + 2)
                        continue
                    if ended == "length" and not got_text and extra and attempt < 3:
                        extra, tries = {}, max(tries, attempt + 2)
                        continue
                    if ended == "length" and not got_text:
                        raise ModelError("the model used up its whole reply on thinking. Choose a lower thinking effort")
                    if got_text and (ended == "length" or not (complete or ended)):
                        # Raising here prevents lines() from flushing a fragment as an action.
                        raise IncompleteReply("the reply ended before the last command was complete")
                    if ended in ("error", "content_filter", "safety", "tool_calls", "function_call", "refusal"):
                        raise ModelError(f"the provider stopped the reply ({ended})")
                    return
            except httpx.HTTPError as e:
                if got_text or last:  # never replay a half-run script
                    raise ModelError(f"lost the connection to {self.provider}: {type(e).__name__}") from e
                self.sleep(0.3)
            finally:
                if not over.is_set():            # it may be the next request that is thinking now
                    self.thinking = False
        raise ModelError(f"{self.provider} did not accept the request")

    def _length(self, words: int) -> int:
        return min(words + self.room, self.most) if self.most else words + self.room

    def _drop_unsupported(self, problem: str, body: dict, words: int = 1200) -> bool:
        """Some models reject the thinking switch or an optional field. Drop what is named and try again."""
        low = problem.lower()
        if isinstance(body["messages"][0].get("content"), list) and any(w in low for w in ("cache", "content", "system", "text")):
            body["messages"][0]["content"] = body["messages"][0]["content"][0].get("text", "")   # no cache breakpoint; try plain
            return True
        for name in list(self.extra):
            if name in low or ("reasoning" in name and "reasoning" in low) or ("thinking" in name and "thinking" in low):
                del self.extra[name]
                if name in ("reasoning", "reasoning_effort", "thinking"):
                    # Now the model thinks as much as it likes, so leave it room.
                    self.refused, self.room = bool(self.effort), max(self.room, ROOM["high"])
                    body["max_completion_tokens" if "max_completion_tokens" in body else "max_tokens"] = self._length(words)
                return True
        content = body["messages"][1]["content"]
        if isinstance(content, list) and len(content) > 2 and "image" in low:
            body["messages"][1]["content"] = [content[0], content[-1]]        # perhaps it takes only one picture
            return True
        if isinstance(content, list) and "image" in low:
            body["messages"][1]["content"], self.vision = content[0]["text"] + UNSENT, False      # it cannot see pictures
            return True
        if "max_completion_tokens" in low and "max_tokens" in body:
            body["max_completion_tokens"] = body.pop("max_tokens")
            return True
        if "stream_options" in low and "stream_options" in body:
            del body["stream_options"]
            return True
        return False


def lines(pieces: Iterator[str]) -> Iterator[str]:
    """Whole lines, handed over the moment each one is finished."""
    buffer = ""
    for piece in pieces:
        buffer += piece
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            yield line
    if buffer.strip():
        yield buffer


COORDS = {"1000": "x and y each run from 0 to 1000 across the picture", "px": "x and y are pixels of the picture",
          "1": "x and y each run from 0 to 1 across the picture"}


def calibrate(model: Model) -> tuple[bool, str]:
    """Models disagree on how to write a position. Show dots at known places, with the same instructions as in a real task, because with a
    short question some models answer well and then mix up pixels and thousandths at work. Take the way that fits best."""
    from PIL import Image, ImageDraw

    from .agent import SYSTEM, prompt_for
    size, rnd = (1600, 900), random.Random(11)
    places = [(rnd.randint(100, 1500), rnd.randint(80, 820)) for _ in range(6)]
    window = 'Window in front: "Picture" (viewer.exe)\n#1 button "Minimize"\n#2 button "Close"'

    def ask(job):
        way, (x, y) = job
        im = Image.new("RGB", size, "#e9edf2")
        ImageDraw.Draw(im).ellipse((x - 14, y - 14, x + 14, y + 14), fill="#d22")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=92)
        try:
            reply = "".join(model.stream(SYSTEM.replace("{coords}", COORDS[way]),
                                         prompt_for("", "Click the red ball at its x,y", "", "", window, size if way == "px" else True),
                                         base64.b64encode(buf.getvalue()).decode(), 300, tries=2))
        except ModelError:
            return None
        m = re.search(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", reply)
        return m and (way, (x, y), (float(m[1]), float(m[2])))
    with ThreadPoolExecutor(4) as pool:
        got = [x for x in pool.map(ask, [(way, place) for way in ("px", "1000") for place in places]) if x]
    best = None
    for way, scale, (w, h) in (("px", "px", size), ("1000", "1000", (1000, 1000)), ("1000", "1", (1, 1))):
        mine = [(place, said) for asked, place, said in got if asked == way]
        if len(mine) < 4:
            continue
        for swap in (False, True):
            errors = []
            for (x, y), (a, b) in mine:
                a, b = (b, a) if swap else (a, b)
                errors.append(max(abs(a / w * size[0] - x), abs(b / h * size[1] - y)))
            found = (statistics.mean(min(e, 200) for e in errors), statistics.median(errors), max(errors), scale, swap)
            best = min(best or found, found)
    if not best:
        return False, "this model did not give usable positions"
    _, median, worst, scale, swap = best
    if median > 25:
        return False, f"positions are off by {median:.0f} px"
    model.save_scale(scale, swap)
    return True, f"{COORDS[scale]}{', y first' if swap else ''}; off by {median:.0f} px typically, {worst:.0f} px at worst"
