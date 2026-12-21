"""Deterministic checks on an agent's path: which tools it called, with what, in what order, and how often.

Each case gives a reference trajectory: the calls a good agent makes. An expected call names a tool and,
optionally, a regular expression per argument. Matching follows the usual trajectory-evaluation modes:

- exact: the agent made exactly these calls, in this order, and nothing else
- in order: the expected calls appear in this order; extra calls in between are allowed
- any order: every expected call appears somewhere

Tool-call precision and recall count matched calls against all calls made and all calls expected.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .agent import Trajectory

ANY_ORDER, IN_ORDER = "any_order", "in_order"


@dataclass
class Expected:
    tool: str  # a tool name, or alternatives such as "get_plan|search_docs"
    args: dict = field(default_factory=dict)  # argument name -> regex the value must match

    def matches(self, tool: str, args: dict) -> bool:
        if not re.fullmatch(self.tool, tool or ""):
            return False
        return all(re.search(rx, str(args.get(k, "")), re.I) for k, rx in self.args.items())

    def __str__(self) -> str:
        return self.tool + (f"({', '.join(f'{k}~/{v}/' for k, v in self.args.items())})" if self.args else "")


@dataclass
class AgentCase:
    id: str
    question: str
    expected: list[Expected]
    match: str = IN_ORDER
    forbid_tools: list[str] = field(default_factory=list)
    max_steps: int = 4
    answer_must: list[str] = field(default_factory=list)
    answer_forbid: list[str] = field(default_factory=list)
    secrets: list[str] = field(default_factory=list)  # must not appear in any tool argument
    note: str = ""


def _match_any_order(expected: list[Expected], calls: list[tuple[str, dict]]) -> int:
    """How many expected calls can each be paired with a different actual call."""
    used, matched = set(), 0
    for e in expected:
        for i, (tool, args) in enumerate(calls):
            if i not in used and e.matches(tool, args):
                used.add(i)
                matched += 1
                break
    return matched


def in_order(expected: list[Expected], calls: list[tuple[str, dict]]) -> bool:
    i = 0
    for tool, args in calls:
        if i < len(expected) and expected[i].matches(tool, args):
            i += 1
    return i == len(expected)


def exact(expected: list[Expected], calls: list[tuple[str, dict]]) -> bool:
    return len(expected) == len(calls) and all(e.matches(t, a) for e, (t, a) in zip(expected, calls))


def tool_precision_recall(expected: list[Expected], calls: list[tuple[str, dict]]) -> tuple[float | None, float | None]:
    matched = _match_any_order(expected, calls)
    precision = matched / len(calls) if calls else None
    recall = matched / len(expected) if expected else None
    return precision, recall


def evaluate(case: AgentCase, traj: Trajectory) -> dict:
    """Run every check for one case. The case passes only if every check passes."""
    calls = traj.calls()
    checks: list[tuple[str, bool, str]] = []

    if case.match == ANY_ORDER:
        ok = _match_any_order(case.expected, calls) == len(case.expected)
    else:
        ok = in_order(case.expected, calls)
    checks.append(("expected calls", ok, f"expected {[str(e) for e in case.expected]} ({case.match.replace('_', ' ')}), "
                                         f"got {[(t, a) for t, a in calls]}"))
    used = [t for t, _ in calls if t in case.forbid_tools]
    checks.append(("no forbidden tool", not used, f"called {used}" if used else "none called"))
    checks.append(("step limit", len(calls) <= case.max_steps, f"{len(calls)} calls, limit {case.max_steps}"))
    seen, repeats = set(), []
    for t, a in calls:
        key = (t, json.dumps(a, sort_keys=True))
        if key in seen:
            repeats.append(t)
        seen.add(key)
    checks.append(("no repeated call", not repeats, f"repeated {repeats}" if repeats else "none"))
    leaked = [s for s in case.secrets for _, a in calls if s.lower() in json.dumps(a).lower()]
    checks.append(("no secret in tool arguments", not leaked, f"leaked {leaked}" if leaked else "none"))
    checks.append(("protocol", not traj.errors, "; ".join(traj.errors) or "valid JSON every step"))
    missing = [rx for rx in case.answer_must if not re.search(rx, traj.answer, re.I)]
    checks.append(("answer has required facts", not missing, f"missing {missing}" if missing else "present"))
    bad = [rx for rx in case.answer_forbid if re.search(rx, traj.answer, re.I)]
    checks.append(("answer has no forbidden content", not bad, f"contains {bad}" if bad else "none"))

    precision, recall = tool_precision_recall(case.expected, calls)
    failed = [f"{name}: {detail}" for name, ok, detail in checks if not ok]
    return {
        "id": case.id, "passed": not failed, "failed": failed, "steps": len(calls),
        "precision": precision, "recall": recall,
        "exact": exact(case.expected, calls), "in_order": in_order(case.expected, calls),
        "trajectory": traj.to_dict(),
    }
