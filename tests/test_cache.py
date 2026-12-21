"""The answer cache: unchanged calls cost nothing, changed ones go live, and the live-call cap holds."""
import pytest

from evalbot import providers
from evalbot.cache import CachedProvider, wrap_from_env
from evalbot.providers import Provider, ProviderError


class Counting(Provider):
    name = "counting"

    def __init__(self):
        super().__init__(["model-a"])
        self.calls = 0

    def _call(self, model, system, user, temperature):
        self.calls += 1
        return f"answer {self.calls} to {user}"


def test_same_call_is_answered_from_the_cache(tmp_path):
    inner = Counting()
    p = CachedProvider(inner, tmp_path)
    first = p.chat("sys", "q1")
    again = CachedProvider(Counting(), tmp_path).chat("sys", "q1")  # a later run, fresh provider
    assert again == first and p.live_calls == 1


def test_any_change_in_the_inputs_misses_the_cache(tmp_path):
    inner = Counting()
    p = CachedProvider(inner, tmp_path)
    p.chat("sys", "q1")
    p.chat("sys v2", "q1")          # prompt changed
    p.chat("sys", "q1 with new docs")  # docs are part of the user message
    p.chat("sys", "q1", temperature=0.7)
    assert inner.calls == 4 and p.hits == 0


def test_a_different_model_list_misses_the_cache(tmp_path):
    CachedProvider(Counting(), tmp_path).chat("sys", "q1")
    other = Counting()
    other.models = ["model-b"]
    p = CachedProvider(other, tmp_path)
    p.chat("sys", "q1")
    assert other.calls == 1


def test_replay_mode_never_calls_the_model(tmp_path):
    inner = Counting()
    p = CachedProvider(inner, tmp_path, mode="replay")
    with pytest.raises(ProviderError, match="not in the answer cache"):
        p.chat("sys", "q1")
    assert inner.calls == 0 and p.misses == 1


def test_refresh_mode_calls_live_and_overwrites(tmp_path):
    CachedProvider(Counting(), tmp_path).chat("sys", "q1")
    inner = Counting()
    p = CachedProvider(inner, tmp_path, mode="refresh")
    p.chat("sys", "q1")
    assert inner.calls == 1
    assert CachedProvider(Counting(), tmp_path, mode="replay").chat("sys", "q1") == "answer 1 to q1"


def test_live_call_cap_stops_cleanly(tmp_path):
    CachedProvider(Counting(), tmp_path).chat("s", "a")  # saved by an earlier run
    inner = Counting()
    p = CachedProvider(inner, tmp_path, max_live_calls=2)
    p.chat("s", "a")  # cached, does not count
    p.chat("s", "b")
    p.chat("s", "d")
    with pytest.raises(ProviderError, match="cap of 2"):
        p.chat("s", "c")
    assert inner.calls == 2
    assert "2 live calls" in p.summary() and "1 reused" in p.summary()


def test_wrap_from_env_leaves_offline_and_unset_alone(monkeypatch, tmp_path):
    monkeypatch.delenv("EVAL_CACHE_DIR", raising=False)
    monkeypatch.delenv("EVAL_MAX_LIVE_CALLS", raising=False)
    inner = Counting()
    assert wrap_from_env(inner) is inner
    monkeypatch.setenv("EVAL_CACHE_DIR", str(tmp_path))
    assert isinstance(wrap_from_env(inner), CachedProvider)
    assert not isinstance(providers.get_provider("offline"), CachedProvider)


def test_bad_mode_and_cap_are_reported(monkeypatch, tmp_path):
    with pytest.raises(ProviderError):
        CachedProvider(Counting(), tmp_path, mode="sometimes")
    monkeypatch.setenv("EVAL_MAX_LIVE_CALLS", "lots")
    with pytest.raises(ProviderError):
        wrap_from_env(Counting())


def test_repeated_calls_in_one_run_are_separate_samples(tmp_path):
    inner = Counting()
    p = CachedProvider(inner, tmp_path)
    answers = [p.chat("sys", "q1") for _ in range(3)]
    assert len(set(answers)) == 3 and inner.calls == 3
    # a later run reuses all three, occurrence by occurrence
    later_inner = Counting()
    later = CachedProvider(later_inner, tmp_path)
    assert [later.chat("sys", "q1") for _ in range(3)] == answers and later_inner.calls == 0


class FallsBack(Counting):
    def __init__(self):
        super().__init__()
        self.models = ["big", "small"]

    def chat(self, system, user, temperature=0.0):
        self.calls += 1
        self.last_model = "small"
        return f"fallback answer {self.calls}"


def test_fallback_model_answers_are_not_saved(tmp_path):
    p = CachedProvider(FallsBack(), tmp_path)
    p.chat("sys", "q1")
    assert p.fallback_answers == 1 and "fallback" in p.summary()
    again = FallsBack()
    CachedProvider(again, tmp_path).chat("sys", "q1")
    assert again.calls == 1  # asked live again, not served the weaker answer


class Empty(Counting):
    def _call(self, model, system, user, temperature):
        self.calls += 1
        return ""


def test_empty_replies_are_not_saved(tmp_path):
    CachedProvider(Empty(), tmp_path).chat("sys", "q1")
    again = Empty()
    CachedProvider(again, tmp_path).chat("sys", "q1")
    assert again.calls == 1


def test_an_empty_reply_saved_by_an_older_version_is_a_miss(tmp_path):
    p = CachedProvider(Counting(), tmp_path)
    path = p._path(p.key("sys", "q1", 0.0))
    path.parent.mkdir(parents=True)
    path.write_text('{"model": "m", "text": ""}', encoding="utf-8")
    p.chat("sys", "q1")
    assert p.inner.calls == 1 and p.hits == 0
