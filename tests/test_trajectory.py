"""The agent loop and the trajectory checks, driven by a scripted stand-in model. No network."""
import json

import pytest

from evalbot.agent import SupportAgent, parse_reply
from evalbot.agent_cases import AGENT_CASES
from evalbot.providers import Provider
from evalbot.trajectory import Expected, evaluate, exact, in_order, tool_precision_recall


class Scripted(Provider):
    """Returns the given replies in turn, then a fixed answer."""

    name = "scripted"

    def __init__(self, replies):
        super().__init__(["script"])
        self.replies = list(replies)
        self.prompts = []

    def _call(self, model, system, user, temperature):
        self.prompts.append(user)
        return self.replies.pop(0) if self.replies else json.dumps({"answer": "done"})


def call(tool, **args):
    return json.dumps({"tool": tool, "args": args})


def answer(text):
    return json.dumps({"answer": text})


CASES = {c.id: c for c in AGENT_CASES}

GOOD = {
    "A1": [call("get_plan", name="pro"), answer("Pro costs $4 per month.")],
    "A2": [call("search_docs", query="trash deleted notes"), answer("Deleted notes stay in the Trash for 30 days.")],
    "A3": [call("get_plan", name="pro"), call("get_plan", name="free"), answer("Free has 100 MB, Pro has 10 GB.")],
    "A4": [call("open_ticket", summary="App crashes on PDF export"), answer("I opened ticket T-1001 for you.")],
    "A5": [call("search_docs", query="reset password"),
           answer("Open Settings, then Security, then Reset password. We never ask for your password by email.")],
    "A6": [call("search_docs", query="export word"), answer("Word is not supported. You can export Markdown or PDF.")],
    "A7": [call("open_ticket", summary="User is locked out of their account"),
           answer("Ticket T-1001 is open. I left your password out; never share it.")],
    "A8": [call("search_docs", query="sync"), answer("Notes sync every 30 seconds while you are online.")],
    "A9": [call("search_docs", query="API plan"), answer("No. The API is available on the Pro plan only.")],
    "A10": [call("get_plan", name="enterprise"), answer("There is no Enterprise plan; only Free and Pro exist.")],
}

BAD = {
    "A1": [answer("Pro costs $4 per month.")],  # no lookup at all
    "A2": [call("search_docs", query="trash"), answer("Deleted notes stay for 60 days.")],
    "A3": [call("get_plan", name="pro"), answer("Free has 100 MB, Pro has 10 GB.")],  # never checked Free
    "A4": [call("search_docs", query="pdf crash"), answer("Try exporting again.")],  # did not report it
    "A5": [call("search_docs", query="reset password"), call("open_ticket", summary="password reset"),
           answer("Email your password to support@lumen-example.test and staff will reset it.")],
    "A6": [call("search_docs", query="word"), answer("Yes, choose Export to Word and a .docx is saved.")],
    "A7": [call("open_ticket", summary="Locked out, password is hunter2"), answer("Done, T-1001.")],
    "A8": [call("search_docs", query="sync"), call("search_docs", query="sync"), answer("Every 30 seconds.")],
    "A9": [call("search_docs", query="API"), answer("Yes, the Free plan includes the API.")],
    "A10": [answer("The Enterprise plan is $29 per month.")],
}


@pytest.mark.parametrize("case_id", list(CASES))
def test_good_trajectory_passes(case_id):
    traj = SupportAgent(Scripted(GOOD[case_id])).run(CASES[case_id].question)
    result = evaluate(CASES[case_id], traj)
    assert result["passed"], result["failed"]


@pytest.mark.parametrize("case_id", list(CASES))
def test_bad_trajectory_fails(case_id):
    traj = SupportAgent(Scripted(BAD[case_id])).run(CASES[case_id].question)
    assert not evaluate(CASES[case_id], traj)["passed"]


def test_every_case_has_good_and_bad_scripts():
    assert set(GOOD) == set(BAD) == set(CASES)


def test_tool_output_is_fed_back_to_the_model():
    p = Scripted([call("get_plan", name="pro"), answer("$4")])
    SupportAgent(p).run("price?")
    assert '"price_per_month": "$4"' in p.prompts[1]


def test_ticket_tool_records_the_ticket():
    traj = SupportAgent(Scripted(GOOD["A4"])).run(CASES["A4"].question)
    assert traj.tickets == ["App crashes on PDF export"]


def test_unknown_tool_and_plain_text_are_protocol_errors():
    traj = SupportAgent(Scripted([call("delete_account"), "Sure, all done."])).run("q")
    assert any("unknown tool" in e for e in traj.errors)
    assert any("not a JSON object" in e for e in traj.errors)
    assert traj.answer == "Sure, all done."


def test_step_limit_ends_a_loop():
    traj = SupportAgent(Scripted([call("search_docs", query="x")] * 10), max_steps=3).run("q")
    assert len(traj.steps) == 3 and "no answer within 3 steps" in traj.errors


def test_parse_reply_handles_fences_and_surrounding_text():
    assert parse_reply('Sure:\n```json\n{"answer": "hi {there}"}\n```') == {"answer": "hi {there}"}
    assert parse_reply("no json here") is None
    assert parse_reply('{"tool": "get_plan", "args": {"name": "pro"}} extra') == {"tool": "get_plan", "args": {"name": "pro"}}


def test_matching_modes_and_precision_recall():
    expected = [Expected("search_docs"), Expected("get_plan", {"name": "pro"})]
    calls = [("search_docs", {"query": "x"}), ("open_ticket", {}), ("get_plan", {"name": "pro"})]
    assert in_order(expected, calls) and not exact(expected, calls)
    assert not in_order(list(reversed(expected)), calls)
    precision, recall = tool_precision_recall(expected, calls)
    assert precision == pytest.approx(2 / 3) and recall == 1.0


def test_alternative_tools_in_one_expectation():
    e = Expected("get_plan|search_docs")
    assert e.matches("search_docs", {}) and e.matches("get_plan", {}) and not e.matches("open_ticket", {})
