"""Save model answers so a scheduled run spends no tokens on questions that have not changed.

Every chat call is keyed on what decides the answer: the provider, its model list, the system prompt,
the user message (which holds the retrieved docs) and the temperature. Change any of them and the key
changes, so only the affected calls go to the model again.

The same call made twice in one run (``--repeat``, or the judge scoring an item several times) is the
second, third ... occurrence, and each occurrence has its own entry. Repeats therefore stay independent
samples instead of all returning the first saved answer.

An answer from a fallback model (any model after the first in the list, used when the first is rate
limited) is returned but not saved, so the next run asks the first model again rather than keeping the
weaker answer for good.

Set by environment variables, so every runner (cases, agent, judge, calibration) gets it unchanged:

    EVAL_CACHE_DIR=.cache/answers   where answers are kept (unset: no cache)
    EVAL_CACHE_MODE=use             use: read the cache, call the model on a miss and save the answer
                                    replay: read the cache only; a miss is not scored and costs nothing
                                    refresh: call the model every time and overwrite (a deliberate live check)
    EVAL_MAX_LIVE_CALLS=40          stop calling the model after this many live calls in one run
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from .providers import Provider, ProviderError

MODES = ("use", "replay", "refresh")


class CachedProvider:
    """Wraps a provider. Behaves like it for every runner; only `chat` changes."""

    def __init__(self, inner: Provider, cache_dir: Path | None, mode: str = "use", max_live_calls: int | None = None):
        if mode not in MODES:
            raise ProviderError(f"EVAL_CACHE_MODE must be one of {MODES}, got {mode!r}")
        self.inner = inner
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.mode = mode
        self.max_live_calls = max_live_calls
        self.live_calls = self.hits = self.misses = 0
        self.cached_model = ""
        self.fallback_answers = 0
        self._seen: dict[str, int] = {}

    def __getattr__(self, name):  # name, models, min_interval ... come from the wrapped provider
        return getattr(self.inner, name)

    @property
    def last_model(self) -> str:
        return self.inner.last_model or self.cached_model

    def key(self, system: str, user: str, temperature: float, occurrence: int = 0) -> str:
        parts = [self.inner.name, list(self.inner.models), system, user, temperature]
        if occurrence:  # the first occurrence keeps the original key, so existing caches stay valid
            parts.append(occurrence)
        return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path | None:
        return self.cache_dir / key[:2] / f"{key}.json" if self.cache_dir else None

    def chat(self, system: str, user: str, temperature: float = 0.0) -> str:
        base = self.key(system, user, temperature)
        occurrence = self._seen.get(base, 0)
        self._seen[base] = occurrence + 1
        path = self._path(self.key(system, user, temperature, occurrence))
        saved = json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else None
        if saved and saved.get("text", "").strip() and self.mode != "refresh":  # an empty saved reply is a miss
            self.hits += 1
            self.cached_model = saved.get("model", "")
            return saved["text"]
        if self.mode == "replay":
            self.misses += 1
            raise ProviderError("not in the answer cache (replay mode makes no live calls)")
        if self.max_live_calls is not None and self.live_calls >= self.max_live_calls:
            raise ProviderError(f"live-call cap of {self.max_live_calls} reached for this run")
        self.live_calls += 1
        text = self.inner.chat(system, user, temperature)
        if self.inner.models and self.inner.last_model and self.inner.last_model != self.inner.models[0]:
            self.fallback_answers += 1  # not saved: the next run should try the first model again
        elif path and text.strip():  # an empty reply is never saved
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"model": self.inner.last_model, "text": text}), encoding="utf-8")
        return text

    def summary(self) -> str:
        return (f"answer cache: {self.hits} reused, {self.live_calls} live calls"
                + (f", {self.misses} not in cache" if self.misses else "")
                + (f", {self.fallback_answers} from a fallback model (not saved)" if self.fallback_answers else "")
                + (f" (cap {self.max_live_calls})" if self.max_live_calls is not None else ""))


def wrap_from_env(provider: Provider) -> Provider | CachedProvider:
    """Wrap a live provider when EVAL_CACHE_DIR or EVAL_MAX_LIVE_CALLS is set; otherwise return it unchanged."""
    cache_dir = os.environ.get("EVAL_CACHE_DIR") or None
    cap = os.environ.get("EVAL_MAX_LIVE_CALLS") or None
    if provider.name == "offline" or (not cache_dir and cap is None):
        return provider
    try:
        max_calls = int(cap) if cap is not None else None
    except ValueError:
        raise ProviderError(f"EVAL_MAX_LIVE_CALLS must be a whole number, got {cap!r}") from None
    return CachedProvider(provider, Path(cache_dir) if cache_dir else None,
                          os.environ.get("EVAL_CACHE_MODE", "use"), max_calls)
