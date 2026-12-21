"""One small interface over the chat providers the suite can run against.

Free tiers change often, so each provider takes an ordered list of model ids from an
environment variable. A model the account cannot use is skipped and the next one is tried.
"""
from __future__ import annotations

import json
import os
import re
import time

import requests


class ProviderError(RuntimeError):
    pass


class NativeToolCall(ProviderError):
    """The model answered with its own tool-call format, which the provider rejected (no tools were sent).

    Groq's gpt-oss models do this when a prompt describes tools: the request fails with HTTP 400
    `tool_use_failed` and the attempted call is returned as `failed_generation`.
    """

    def __init__(self, generation: str):
        super().__init__(f"model used native tool calling: {generation[:120]}")
        self.generation = generation


def translate_native_call(generation: str) -> str | None:
    """Turn a rejected native tool call into the agent's JSON protocol, or None if it cannot be read.

    Handles the two shapes seen in Groq errors: {"name": .., "arguments": {..}} (also inside a list)
    and <function=name{..}>.
    """
    text = generation.strip()
    name, args = None, None
    try:
        data = json.loads(text)
        if isinstance(data, list) and data:
            data = data[0]
        if isinstance(data, dict):
            name, args = data.get("name"), data.get("arguments", data.get("parameters", {}))
    except ValueError:
        m = re.match(r"<function=([\w.-]+)>?\s*(\{.*\})\s*(?:</function>)?$", text, re.S)
        if m:
            name = m.group(1)
            try:
                args = json.loads(m.group(2))
            except ValueError:
                return None
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return None
    if not isinstance(name, str) or not isinstance(args, dict):
        return None
    return json.dumps({"tool": name.split(".")[-1], "args": args})


# name -> (chat completions url, key variable, model variable, default models)
OPENAI_COMPATIBLE = {
    "groq": (
        "https://api.groq.com/openai/v1/chat/completions",
        "GROQ_API_KEY",
        "GROQ_MODEL",
        "openai/gpt-oss-120b,openai/gpt-oss-20b",
    ),
    "mistral": (
        "https://api.mistral.ai/v1/chat/completions",
        "MISTRAL_API_KEY",
        "MISTRAL_MODEL",
        "ministral-14b-2512,ministral-8b-2512,mistral-small-latest",
    ),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "gemini-2.5-flash,gemini-2.5-flash-lite",
    ),
}
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_DEFAULT_MODELS = "claude-haiku-4-5"

PROVIDER_NAMES = ["groq", "mistral", "gemini", "anthropic", "offline"]

# Seconds to leave between two live calls, so a free tier is not hit in a burst.
# Override with the EVAL_DELAY_SECONDS variable or the --delay option. Offline runs never wait.
DEFAULT_DELAY_SECONDS = 1.0


class Provider:
    """Base class. `chat` returns the reply text for one system and one user message."""

    name = "base"

    def __init__(self, models: list[str], min_interval: float = 0.0):
        self.models = models
        self.last_model = ""
        self.min_interval = min_interval
        self._last_call: float | None = None
        self._skip: set[str] = set()

    def _pace(self) -> None:
        """Wait until at least `min_interval` seconds have passed since the previous call."""
        if self.min_interval > 0 and self._last_call is not None:
            wait = self.min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)

    def chat(self, system: str, user: str, temperature: float = 0.0) -> str:
        last_error = "no model available"
        for model in self.models:
            if model in self._skip:
                continue
            self._pace()
            try:
                text = self._call(model, system, user, temperature)
            except ProviderError as exc:
                last_error = f"{model}: {exc}"
                continue
            finally:
                self._last_call = time.monotonic()
            self.last_model = model
            return text
        raise ProviderError(last_error)

    def _call(self, model: str, system: str, user: str, temperature: float) -> str:
        raise NotImplementedError

    def _post(self, model: str, url: str, headers: dict, body: dict) -> dict:
        for attempt in range(4):
            resp = requests.post(url, headers=headers, json=body, timeout=60)
            if resp.status_code == 429:
                time.sleep(2 ** attempt * 3)
                continue
            if resp.status_code == 400:
                error = _error_body(resp)
                if error.get("code") == "tool_use_failed":
                    # A per-request generation problem, not a model this key cannot use: do not skip it.
                    raise NativeToolCall(str(error.get("failed_generation", "")))
            if resp.status_code in (400, 403, 404):
                # A model this key cannot use: skip it for the rest of the run.
                self._skip.add(model)
                raise ProviderError(f"HTTP {resp.status_code} {resp.text[:120]}")
            if resp.status_code >= 500:
                time.sleep(2 ** attempt)
                continue
            resp.raise_for_status()
            return resp.json()
        raise ProviderError("rate limited or unavailable after retries")


def _error_body(resp) -> dict:
    try:
        error = resp.json().get("error", {})
    except ValueError:
        return {}
    return error if isinstance(error, dict) else {}


class OpenAICompatible(Provider):
    def __init__(self, name: str, models: list[str], url: str, key: str, min_interval: float = 0.0):
        super().__init__(models, min_interval)
        self.name, self.url, self.key = name, url, key
        self.native_tool_calls = 0  # rejected native calls translated into the JSON protocol

    def _call(self, model, system, user, temperature):
        try:
            return self._request(model, system, user, temperature)
        except NativeToolCall as exc:
            translated = translate_native_call(exc.generation)
            if translated is None:
                raise
            self.native_tool_calls += 1
            return translated

    def _request(self, model, system, user, temperature):
        data = self._post(
            model,
            self.url,
            {"Authorization": f"Bearer {self.key}"},
            {
                "model": model,
                "temperature": temperature,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        choice = data["choices"][0]
        message = choice.get("message") or {}
        text = (message.get("content") or "").strip()
        if text:
            return text
        # No text. A reasoning model may have put a tool call in `tool_calls`, or spent the reply on reasoning.
        for call in (message.get("tool_calls") or [])[:1]:  # the protocol takes one call per step
            fn = call.get("function") or {}
            raise NativeToolCall(json.dumps({"name": fn.get("name"), "arguments": fn.get("arguments", {})}))
        raise ProviderError(
            f"empty reply (finish_reason {choice.get('finish_reason')!r}, "
            f"reasoning {len(message.get('reasoning') or '')} chars, keys {sorted(message)})")


class Anthropic(Provider):
    name = "anthropic"

    def __init__(self, models: list[str], key: str, min_interval: float = 0.0):
        super().__init__(models, min_interval)
        self.key = key

    def _call(self, model, system, user, temperature):
        data = self._post(
            model,
            ANTHROPIC_URL,
            {"x-api-key": self.key, "anthropic-version": "2023-06-01"},
            {
                "model": model,
                "max_tokens": 600,
                "temperature": temperature,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
        )
        return "".join(b.get("text", "") for b in data["content"]).strip()


class Offline(Provider):
    """No network. Echoes the best passage, so the harness and report run on a fresh clone."""

    name = "offline"

    def __init__(self):
        super().__init__(["offline-extractive"])

    def _call(self, model, system, user, temperature):
        marker = "Context:\n"
        context = user.split(marker, 1)[1].split("\n\nQuestion:", 1)[0] if marker in user else ""
        first = context.strip().split("\n\n")[0] if context.strip() else ""
        return first or "That is not covered in the documentation."


def resolve_delay(delay: float | None = None) -> float:
    """The pause between live calls: the argument, else EVAL_DELAY_SECONDS, else the default."""
    raw = delay if delay is not None else os.environ.get("EVAL_DELAY_SECONDS")
    if raw is None or raw == "":
        return DEFAULT_DELAY_SECONDS
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ProviderError(f"delay must be a number of seconds, got {raw!r}") from None
    if value < 0:
        raise ProviderError("delay must not be negative")
    return value


def get_provider(name: str | None = None, delay: float | None = None) -> Provider:
    """A provider by name, wrapped in the answer cache when EVAL_CACHE_DIR or EVAL_MAX_LIVE_CALLS is set."""
    from .cache import wrap_from_env

    return wrap_from_env(_make_provider(name, delay))


def _make_provider(name: str | None = None, delay: float | None = None) -> Provider:
    name = (name or os.environ.get("EVAL_PROVIDER") or "offline").lower()
    if name == "offline":
        return Offline()
    interval = resolve_delay(delay)
    if name == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise ProviderError("ANTHROPIC_API_KEY is not set")
        models = os.environ.get("ANTHROPIC_MODEL", ANTHROPIC_DEFAULT_MODELS)
        return Anthropic([m.strip() for m in models.split(",") if m.strip()], key, interval)
    if name in OPENAI_COMPATIBLE:
        url, key_var, model_var, default = OPENAI_COMPATIBLE[name]
        key = os.environ.get(key_var, "")
        if not key:
            raise ProviderError(f"{key_var} is not set")
        models = os.environ.get(model_var, default)
        return OpenAICompatible(name, [m.strip() for m in models.split(",") if m.strip()], url, key, interval)
    raise ProviderError(f"unknown provider '{name}', expected one of {PROVIDER_NAMES}")
