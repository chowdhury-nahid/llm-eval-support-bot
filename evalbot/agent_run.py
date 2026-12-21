"""Run the agent cases against a provider and write a trajectory report.

    python -m evalbot.agent_run --provider groq
    python -m evalbot.agent_run --provider groq --cases A4,A7
"""
from __future__ import annotations

import argparse
import datetime
import json

from .agent import SupportAgent
from .agent_cases import AGENT_CASES
from .providers import PROVIDER_NAMES, ProviderError, get_provider
from .run import REPORTS
from .trajectory import evaluate


MAX_RATE_LIMITS_IN_A_ROW = 3


def _not_scored(case_id: str, reason: str) -> dict:
    return {"id": case_id, "passed": None, "failed": [reason], "steps": 0,
            "precision": None, "recall": None, "exact": False, "in_order": False, "trajectory": {}}


def run_cases(agent: SupportAgent, cases) -> list[dict]:
    """Run each case. After 3 rate-limited cases in a row the quota is gone: the rest are not tried."""
    results, limited = [], 0
    for case in cases:
        if limited >= MAX_RATE_LIMITS_IN_A_ROW:
            results.append(_not_scored(case.id, "not run: provider quota ran out earlier in this run"))
            continue
        try:
            traj = agent.run(case.question)
        except ProviderError as exc:
            limited = limited + 1 if "rate limited" in str(exc) else 0
            results.append(_not_scored(case.id, f"provider error: {exc}"))
            continue
        limited = 0
        results.append(evaluate(case, traj))
    return results


def _pct(x):
    return "n/a" if x is None else f"{x:.0%}"


def render(results: list[dict], provider: str, model: str, native_tool_calls: int = 0) -> str:
    scored = [r for r in results if r["passed"] is not None]
    passed = sum(1 for r in scored if r["passed"])
    precisions = [r["precision"] for r in scored if r["precision"] is not None]
    recalls = [r["recall"] for r in scored if r["recall"] is not None]
    lines = [f"# Agent trajectory report, {datetime.date.today().isoformat()}", "",
             f"Provider: `{provider}`. Model: `{model}`. Cases scored: {len(scored)} of {len(results)}. Passed: {passed}.",
             "", f"Mean tool-call precision {_pct(sum(precisions) / len(precisions) if precisions else None)}, "
                 f"mean recall {_pct(sum(recalls) / len(recalls) if recalls else None)}. "
                 f"Exact trajectory match in {sum(1 for r in scored if r['exact'])} of {len(scored)} cases, "
                 f"expected calls in order in {sum(1 for r in scored if r['in_order'])}.", ""]
    if native_tool_calls:
        lines += [f"> The model answered {native_tool_calls} step(s) in its own native tool-call format instead of the "
                  "JSON protocol in the prompt. The provider rejected those replies; the runner translated each "
                  "rejected call into the protocol so the path could still be scored.", ""]
    if provider == "offline":
        lines += ["> Offline run: the stand-in model does not speak the tool protocol, so every case fails. "
                  "It shows how the harness reports, nothing about any model.", ""]
    lines += ["| Case | Passed | Calls | Precision | Recall | Path taken |", "|---|---|---|---|---|---|"]
    for r in results:
        path = " > ".join(s["tool"] for s in r["trajectory"].get("steps", [])) or "(no tool calls)"
        mark = "n/a" if r["passed"] is None else ("yes" if r["passed"] else "**no**")
        lines.append(f"| {r['id']} | {mark} | {r['steps']} | {_pct(r['precision'])} | {_pct(r['recall'])} | {path} |")
    failures = [r for r in results if r["passed"] is False]
    lines += ["", "## Failures", ""] + (["None in this run."] if not failures else [])
    for r in failures:
        lines += [f"### {r['id']}", "", f"- **Question:** {r['trajectory']['question']}"]
        lines += [f"- **Failed check:** {f}" for f in r["failed"]]
        lines += [f"- **Answer:** {r['trajectory']['answer'][:300]!r}", ""]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=PROVIDER_NAMES, default=None)
    ap.add_argument("--cases", default="", help="comma-separated case ids, default all")
    ap.add_argument("--delay", type=float, default=None)
    args = ap.parse_args(argv)
    wanted = [c.strip() for c in args.cases.split(",") if c.strip()]
    cases = [c for c in AGENT_CASES if not wanted or c.id in wanted]
    if wanted and len(cases) != len(wanted):
        ap.error(f"unknown case id in {wanted}")
    try:
        provider = get_provider(args.provider, args.delay)
    except ProviderError as exc:
        ap.error(str(exc))
    results = run_cases(SupportAgent(provider), cases)
    REPORTS.mkdir(exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d-%H%M")
    base = REPORTS / f"agent-{stamp}-{provider.name}"
    base.with_suffix(".md").write_text(render(results, provider.name, provider.last_model or "n/a",
                                               getattr(provider, "native_tool_calls", 0)), encoding="utf-8")
    base.with_suffix(".json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    passed = sum(1 for r in results if r["passed"])
    print(f"{passed} of {len(results)} agent cases passed; report written to {base.with_suffix('.md').name}")
    if hasattr(provider, "summary"):
        print(provider.summary())
    for r in results:
        if r["passed"] is False:
            print(f"FAILED {r['id']}: {r['failed'][0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
