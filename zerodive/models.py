"""One streaming client for every provider that speaks the OpenAI chat format, hosted or local."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

import httpx

ROOT = Path(__file__).resolve().parents[1]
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
    "anthropic": Provider("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-haiku-5-5"),
    "gemini": Provider("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-3.5-flash-lite"),
    "moonshot": Provider("https://api.moonshot.ai/v1", "MOONSHOT_API_KEY", "kimi-k3.2-flash", {"reasoning_effort": "low"}),
    "fireworks": Provider("https://api.fireworks.ai/inference/v1", "FIREWORKS_API_KEY"),
    "groq": Provider("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "ollama": Provider("http://127.0.0.1:11434/v1", ""),
    "lmstudio": Provider("http://127.0.0.1:1234/v1", ""),
    "custom": Provider("", "ZERODIVE_API_KEY"),     # address in ZERODIVE_BASE_URL
}


FREE_BACKUPS = ["google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free"]


class ModelError(Exception):
    pass


CONFIG: dict[str, str] = {}  # only what is in ZeroDive's own .env


def load_env(path: Path = ROOT / ".env") -> None:
    """Keys set in Windows for other tools are left alone unless .env says ZERODIVE_USE_SYSTEM_KEYS=1."""
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, eq, value = line.strip().partition("=")
            if eq and not name.startswith("#") and value.strip():
                CONFIG[name.strip()] = value.strip().strip("\"'")
    if CONFIG.get("ZERODIVE_USE_SYSTEM_KEYS") == "1":
        for p in PROVIDERS.values():
            if p.key and os.environ.get(p.key):
                CONFIG.setdefault(p.key, os.environ[p.key])


def pick(spec: str = "") -> tuple[str, str]:
    """'deepseek', 'openrouter:qwen/qwen4-35b-a3b', or nothing: the first provider with a key."""
    spec = spec or CONFIG.get("ZERODIVE_MODEL", "")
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
    raise ModelError("no API key found. Put one in the .env file (see .env.example)")


@dataclass
class Timing:
    first: float = 0.0   # ms until the first word
    total: float = 0.0
    tokens_in: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0


class Model:
    def __init__(self, spec: str = ""):
        self.provider, self.name = pick(spec)
        p = PROVIDERS[self.provider]
        self.url = (CONFIG.get("ZERODIVE_BASE_URL", "") if self.provider == "custom" else p.url).rstrip("/")
        if not self.url:
            raise ModelError("set ZERODIVE_BASE_URL for the custom provider")
        key = CONFIG.get(p.key, "") if p.key else ""
        if p.key and not key and self.provider != "custom":
            raise ModelError(f"{p.key} is not set. Put it in the .env file")
        self.extra = dict(p.extra)
        if self.provider == "openrouter" and self.name == "deepseek/deepseek-v4.1-flash-1214":
            # The quickest hosts that got every trial command right; others step in if both are down.
            self.extra["provider"] = {"order": ["morph/fp8", "relace/prime"], "allow_fallbacks": True}
        if self.provider == "openrouter" and self.name.endswith(":free") and CONFIG.get("ZERODIVE_BACKUPS") == "1":
            # Free models are often busy. OpenRouter then moves on to the next one in this list.
            self.extra["models"] = [self.name] + [m for m in FREE_BACKUPS if m != self.name]
        self.vision = p.vision and CONFIG.get("ZERODIVE_VISION", "auto") != "never"
        self.timing = Timing()
        self.sleep = time.sleep          # the agent swaps in a sleep that Esc can interrupt
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.http = httpx.Client(http2=True, headers=headers, timeout=httpx.Timeout(60, connect=10),
                                 limits=httpx.Limits(keepalive_expiry=300))
        saved = {}
        if SETTINGS.exists():
            saved = json.loads(SETTINGS.read_text(encoding="utf-8")).get(f"{self.provider}:{self.name}", {})
        self.scale, self.swap = saved.get("scale", "1000"), saved.get("swap", False)
        self.calibrated = bool(saved)

    def close(self) -> None:
        self.http.close()

    def warm(self) -> None:
        """Open the connection early so the first request skips the handshake."""
        try:
            self.http.get(self.url + "/models", timeout=5)
        except httpx.HTTPError:
            pass

    def save_scale(self, scale: str, swap: bool) -> None:
        self.scale, self.swap, self.calibrated = scale, swap, True
        data = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
        data[f"{self.provider}:{self.name}"] = {"scale": scale, "swap": swap}
        SETTINGS.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def stream(self, system: str, text: str, image: str = "", max_tokens: int = 1200) -> Iterator[str]:
        """Yield the reply as it is written. Closing the generator stops the request."""
        content: object = text
        if image:
            content = [{"type": "text", "text": text},
                       {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image}}]
        body = {"model": self.name, "stream": True, "max_tokens": max_tokens, "stream_options": {"include_usage": True},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        self.timing = t = Timing()
        for attempt in range(4):
            started, got_text = time.perf_counter(), False
            try:
                with self.http.stream("POST", self.url + "/chat/completions", json={**body, **self.extra}) as r:
                    if r.status_code >= 400:
                        problem = r.read().decode("utf-8", "replace")[:400]
                        if r.status_code in (400, 422) and self._drop_unsupported(problem, body):
                            continue
                        if r.status_code in (429, 500, 502, 503, 529) and attempt < 3:
                            # Free models share a busy limit that takes seconds to clear; each try may count against the day.
                            wait = (3 if r.status_code == 429 else 0.5) * 2 ** attempt
                            asked = r.headers.get("retry-after", "")
                            self.sleep(min(float(asked) if asked.replace(".", "", 1).isdigit() else wait, 15))
                            continue
                        if r.status_code == 429:
                            raise ModelError("The AI model is busy or its free limit is used up. Try again in a minute.")
                        raise ModelError(f"{self.provider} answered {r.status_code}: {problem}")
                    for line in r.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        chunk = json.loads(data)
                        if chunk.get("error"):
                            raise ModelError(f"{self.provider}: {str(chunk['error'])[:300]}")
                        if use := chunk.get("usage"):
                            t.tokens_in, t.tokens_out = use.get("prompt_tokens", 0), use.get("completion_tokens", 0)
                            t.tokens_cached = (use.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
                        for choice in chunk.get("choices") or []:
                            piece = (choice.get("delta") or {}).get("content")
                            if piece:
                                if not got_text:
                                    got_text, t.first = True, (time.perf_counter() - started) * 1000
                                yield piece
                    t.total = (time.perf_counter() - started) * 1000
                    return
            except httpx.HTTPError as e:
                if got_text or attempt == 3:  # never replay a half-run script
                    raise ModelError(f"lost the connection to {self.provider}: {type(e).__name__}") from e
                self.sleep(0.3)
        raise ModelError(f"{self.provider} did not accept the request")

    def _drop_unsupported(self, problem: str, body: dict) -> bool:
        """Some models reject the thinking switch or an optional field. Drop what is named and try again."""
        low = problem.lower()
        for name in list(self.extra):
            if name in low or ("reasoning" in name and "reasoning" in low) or ("thinking" in name and "thinking" in low):
                del self.extra[name]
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
