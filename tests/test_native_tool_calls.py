"""Groq's gpt-oss models sometimes answer with a native tool call; it is translated, and the model is not dropped."""
import json

import pytest

from evalbot import agent_run
from evalbot.agent_cases import AGENT_CASES
from evalbot.providers import NativeToolCall, OpenAICompatible, ProviderError, translate_native_call


@pytest.mark.parametrize("generation", [
    '{"name": "search_docs", "arguments": {"query": "reset link"}}',
    '[{"name": "functions.search_docs", "arguments": "{\\"query\\": \\"reset link\\"}"}]',
    '<function=search_docs{"query": "reset link"}</function>',
])
def test_native_call_shapes_become_the_json_protocol(generation):
    assert json.loads(translate_native_call(generation)) == {"tool": "search_docs", "args": {"query": "reset link"}}


def test_unreadable_generation_is_not_guessed():
    assert translate_native_call("I will search the docs now") is None


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.text = json.dumps(body)

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


def test_tool_use_failed_is_translated_and_the_model_is_kept(monkeypatch):
    body = {"error": {"code": "tool_use_failed", "message": "Tool choice is none, but model called a tool",
                      "failed_generation": '{"name": "get_plan", "arguments": {"plan": "pro"}}'}}
    monkeypatch.setattr("evalbot.providers.requests.post", lambda *a, **k: FakeResponse(400, body))
    p = OpenAICompatible("groq", ["m1", "m2"], "http://x", "k")
    assert json.loads(p.chat("sys", "q")) == {"tool": "get_plan", "args": {"plan": "pro"}}
    assert p.native_tool_calls == 1 and p.last_model == "m1" and "m1" not in p._skip


def test_untranslatable_tool_use_failed_falls_through_without_skipping(monkeypatch):
    body = {"error": {"code": "tool_use_failed", "failed_generation": "garbled"}}
    monkeypatch.setattr("evalbot.providers.requests.post", lambda *a, **k: FakeResponse(400, body))
    p = OpenAICompatible("groq", ["m1"], "http://x", "k")
    with pytest.raises(ProviderError):
        p.chat("sys", "q")
    assert not p._skip


def test_other_400s_still_skip_the_model(monkeypatch):
    monkeypatch.setattr("evalbot.providers.requests.post",
                        lambda *a, **k: FakeResponse(400, {"error": {"code": "model_not_found"}}))
    p = OpenAICompatible("groq", ["m1"], "http://x", "k")
    with pytest.raises(ProviderError):
        p.chat("sys", "q")
    assert "m1" in p._skip


class QuotaGone:
    def __init__(self):
        self.runs = 0

    def run(self, question):
        self.runs += 1
        raise ProviderError("openai/gpt-oss-120b: rate limited or unavailable after retries")


def test_runner_stops_after_three_rate_limited_cases():
    agent = QuotaGone()
    results = agent_run.run_cases(agent, AGENT_CASES)
    assert agent.runs == 3 and len(results) == len(AGENT_CASES)
    assert all(r["passed"] is None for r in results)
    assert "quota ran out" in results[-1]["failed"][0]


def test_report_says_when_native_calls_were_translated():
    assert "native tool-call format" in agent_run.render([], "groq", "m", native_tool_calls=2)
    assert "native" not in agent_run.render([], "groq", "m")


def _ok(message, finish="stop"):
    return FakeResponse(200, {"choices": [{"message": message, "finish_reason": finish}]})


def test_tool_calls_field_is_translated(monkeypatch):
    message = {"content": None, "tool_calls": [
        {"function": {"name": "search_docs", "arguments": '{"query": "trash"}'}}]}
    monkeypatch.setattr("evalbot.providers.requests.post", lambda *a, **k: _ok(message, "tool_calls"))
    p = OpenAICompatible("groq", ["m1"], "http://x", "k")
    assert json.loads(p.chat("sys", "q")) == {"tool": "search_docs", "args": {"query": "trash"}}
    assert p.native_tool_calls == 1


def test_empty_reply_is_an_error_that_says_why(monkeypatch):
    message = {"content": "", "reasoning": "thinking..."}
    monkeypatch.setattr("evalbot.providers.requests.post", lambda *a, **k: _ok(message, "length"))
    p = OpenAICompatible("groq", ["m1"], "http://x", "k")
    with pytest.raises(ProviderError, match="empty reply.*length.*reasoning 11 chars"):
        p.chat("sys", "q")
