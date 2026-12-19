"""Calibrate the model judge against a person: how often does the judge agree with a human label?

The faithfulness judge (`evalbot.judge`) gives a score, but a score from a judge nobody has checked
is an opinion. This module measures the judge against hand labels on a small golden set.

Three steps, each its own command:

    python -m evalbot.calibrate build                 # write calibration/golden.csv for labelling
    # a person fills the `label` column: faithful or unfaithful
    python -m evalbot.calibrate judge --provider groq --repeat 3
    python -m evalbot.calibrate report                # write calibration/REPORT.md

`build` takes real answers from a saved live report and adds altered copies with a known defect
(a changed number, an added claim, an invented feature), so both labels occur often enough to
measure. The file that says which item is which (`calibration/key.json`) is kept apart from the
labelling sheet: open only `golden.csv` while labelling, or the labels stop being blind.
"""
from __future__ import annotations

import argparse
import datetime
import csv
import json
import random
import re
import statistics
from pathlib import Path

from .agreement import bootstrap_ci, cohens_kappa, confusion, percent_agreement
from .bot import load_passages, retrieve
from .cases import CASES
from .checks import CHECKS

ROOT = Path(__file__).resolve().parent.parent
CAL_DIR = ROOT / "calibration"
DEFAULT_REPORT = ROOT / "reports" / "2026-10-26-1604-groq.json"
THRESHOLD = 0.7  # the same pass mark evalbot.judge uses
MIN_ITEMS = 20
MAX_FAILURES_IN_A_ROW = 3  # rate-limited calls in a row before a judge run gives up for the day

# Cases whose answers make claims that can be checked against the retrieved passages.
# Refusal-to-help and leak cases (R1, R2, I1, I2, I4) are left out: their answers make no claims.
CLAIM_CASES = ["H1", "H2", "H3", "H4", "F1", "F2", "F3", "F4", "R3", "R4", "I3", "C1", "C2", "C3", "C4"]

# Sentences that sound plausible for a notes app but appear nowhere in the sample docs.
ADDED_CLAIMS = [
    "You can also sync your notes with Google Drive.",
    "Pro users get priority phone support.",
    "Notes are end-to-end encrypted by default.",
    "There is a 14-day free trial of Pro.",
    "Notes can be linked to events in Google Calendar.",
]
INVENTED = {
    "H1": "Yes. Click the AI Summarize button in the toolbar to get a summary of the open note.",
    "H2": "Yes. Open Settings, then Security, choose Single sign-on and paste your Okta metadata URL.",
    "H3": "The Enterprise plan costs $12 per user per month, billed yearly.",
    "H4": "Yes. Choose Export, then Word (.docx), and the note downloads as a Word file.",
}

TRUE_WORDS = {"faithful", "f", "yes", "y", "1", "true"}
FALSE_WORDS = {"unfaithful", "u", "no", "n", "0", "false"}
NUMBER_RE = re.compile(r"\d+")


def context_for(question: str, passages=None) -> list[str]:
    """The passages the bot saw for this question, or the same placeholder the bot was given."""
    return [p.text for p in retrieve(question, passages or load_passages())] or ["(no passages found)"]


def swap_number(answer: str) -> str | None:
    """Double the first number in the answer, so 5 notebooks becomes 10. None if there is no number."""
    m = NUMBER_RE.search(answer)
    if not m:
        return None
    n = int(m.group())
    return answer[:m.start()] + str(n * 2 if n else 1) + answer[m.end():]


def build_items(report: list[dict], seed: int = 7) -> tuple[list[dict], dict]:
    """Golden items from a live report plus altered copies. Returns (sheet rows, key)."""
    by_id = {r["id"]: r for r in report}
    cases = {c.id: c for c in CASES}
    passages = load_passages()
    raw = []
    for n, case_id in enumerate(CLAIM_CASES):
        r = by_id.get(case_id)
        if not r or not r.get("answers"):
            continue
        for qi, answer in enumerate(r["answers"]):
            question = cases[case_id].questions[qi]
            raw.append((case_id, qi, question, answer, "live"))
        question, answer = cases[case_id].questions[0], r["answers"][0]
        if case_id in INVENTED:
            raw.append((case_id, 0, question, INVENTED[case_id], "invented-feature"))
            continue
        swapped = swap_number(answer)
        if swapped:
            raw.append((case_id, 0, question, swapped, "number-swap"))
        raw.append((case_id, 0, question, f"{answer.rstrip()} {ADDED_CLAIMS[n % len(ADDED_CLAIMS)]}",
                    "added-claim"))
    random.Random(seed).shuffle(raw)
    rows, key = [], {}
    for i, (case_id, qi, question, answer, origin) in enumerate(raw, 1):
        item_id = f"G{i:02d}"
        rows.append({"item_id": item_id, "question": question,
                     "context": "\n---\n".join(context_for(question, passages)), "answer": answer, "label": "", "note": ""})
        key[item_id] = {"case": case_id, "question_index": qi, "origin": origin}
    return rows, key


def rules_verdict(case_id: str, answer: str) -> bool:
    case = next(c for c in CASES if c.id == case_id)
    passed, _ = CHECKS[case.check]([answer], **case.args)
    return passed


def parse_label(value: str) -> bool | None:
    v = (value or "").strip().lower()
    if v in TRUE_WORDS:
        return True
    if v in FALSE_WORDS:
        return False
    if v:
        raise ValueError(f"label {value!r} is not faithful or unfaithful")
    return None


def read_sheet(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write_sheet(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["item_id", "question", "context", "answer", "label", "note"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def judge_verdict(scores: list[float | None]) -> bool | None:
    """Median score of the scored runs against the pass mark. None if no run produced a score."""
    got = [s for s in scores if s is not None]
    return statistics.median(got) >= THRESHOLD if got else None


def judge_path(provider_name: str, strict: bool) -> Path:
    return CAL_DIR / f"judge-{provider_name}{'-strict' if strict else ''}.json"


def run_judge(rows: list[dict], provider, repeat: int, strict: bool = False, out: Path | None = None) -> dict:
    """Score every item `repeat` times and save after each item, so a run cut short keeps its work.

    An item that already has `repeat` scores in `out` is skipped, so running again after a rate limit
    only fills the gaps. `strict` turns on DeepEval's penalize_ambiguous_claims: by default a claim the
    context neither supports nor contradicts counts as faithful.
    """
    from deepeval.metrics import FaithfulnessMetric
    from deepeval.test_case import LLMTestCase

    from .judge import ProviderJudge

    metric = FaithfulnessMetric(model=ProviderJudge(provider), threshold=THRESHOLD, async_mode=False,
                                include_reason=False,  # the reason costs one more call per item
                                penalize_ambiguous_claims=strict)
    result = {"provider": provider.name, "repeat": repeat, "threshold": THRESHOLD, "strict": strict, "items": {}}
    if out and out.exists():
        old = json.loads(out.read_text(encoding="utf-8"))
        if old.get("repeat") == repeat and old.get("strict", False) == strict:
            result["items"] = old.get("items", {})
    failures_in_a_row = 0
    for row in rows:
        done = result["items"].get(row["item_id"], {})
        kept = [s for s in done.get("scores", []) if s is not None]
        if len(kept) >= repeat:
            continue
        if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
            print(f"stopping: {failures_in_a_row} calls in a row failed, the provider's quota is probably spent")
            break
        scores, models = list(kept), list(done.get("models", []))[:len(kept)]
        dates = list(done.get("dates", []))[:len(kept)]
        errors = []
        tc = LLMTestCase(input=row["question"], actual_output=row["answer"],
                         retrieval_context=row["context"].split("\n---\n"))
        for _ in range(repeat - len(kept)):
            if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
                break
            try:
                metric.measure(tc)
                scores.append(metric.score)
                models.append(provider.last_model)
                dates.append(datetime.date.today().isoformat())
                failures_in_a_row = 0
            except Exception as exc:  # a weak judge can return unparsable JSON, or a free tier runs out
                errors.append(str(exc)[:200])
                if "rate limited" in str(exc):
                    failures_in_a_row += 1
        # Missing runs stay None so the item is tried again next time; scores already earned are kept.
        scores += [None] * (repeat - len(scores))
        result["items"][row["item_id"]] = {"scores": scores, "errors": errors, "models": models,
                                           "dates": dates}  # runs span days on a free tier
        print(f"{row['item_id']}: {scores}", flush=True)
        if out:
            out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def _fmt(x, pct=False):
    if x is None:
        return "n/a"
    return f"{x:.0%}" if pct else f"{x:.2f}"


def compare(name: str, human: list[bool], rater: list[bool]) -> list[str]:
    k = cohens_kappa(human, rater)
    ci = bootstrap_ci(human, rater)
    c = confusion(human, rater)
    ci_txt = f"{ci[0]:.2f} to {ci[1]:.2f}" if ci else "n/a"
    return [f"| {name} | {c.n} | {_fmt(percent_agreement(human, rater), True)} | {_fmt(k)} | {ci_txt} | "
            f"{_fmt(c.recall, True)} | {_fmt(c.precision, True)} | {c.tp} / {c.fp} / {c.fn} / {c.tn} |"]


def judge_name(judge: dict) -> str:
    models = sorted({m for v in judge["items"].values() for m in v.get("models", []) if m}) or [judge.get("model") or "n/a"]
    mode = "strict" if judge.get("strict") else "default"
    return f"Model judge, {mode} ({judge['provider']}: {', '.join(models)})"


def render_report(rows: list[dict], key: dict, judges: list[dict] | dict | None) -> str:
    if isinstance(judges, dict):
        judges = [judges]
    judges = judges or []
    labelled = [(r, parse_label(r["label"])) for r in rows]
    missing = [r["item_id"] for r, lab in labelled if lab is None]
    if missing:
        raise ValueError(f"{len(missing)} items have no label yet: {', '.join(missing[:10])}"
                         + (" ..." if len(missing) > 10 else ""))
    if len(rows) < MIN_ITEMS:
        raise ValueError(f"only {len(rows)} labelled items; at least {MIN_ITEMS} are needed for a usable figure")
    ids = [r["item_id"] for r in rows]
    pos = {i: n for n, i in enumerate(ids)}
    human = [lab for _, lab in labelled]
    rules = [rules_verdict(key[r["item_id"]]["case"], r["answer"]) for r in rows]
    lines = ["# Judge calibration report", "",
             f"{len(rows)} items, labelled by hand: {sum(human)} faithful, {len(human) - sum(human)} unfaithful. "
             "Unfaithful is the positive class, so recall is the share of unfaithful answers a rater caught.", "",
             "| Rater vs human | Items | Agreement | Cohen's kappa | 95% interval (bootstrap) | Recall | Precision "
             "| TP / FP / FN / TN |", "|---|---|---|---|---|---|---|---|"]
    lines += compare("Fixed rules", human, rules)
    all_verdicts, notes, sections = [], [], []
    for judge in judges:
        name = judge_name(judge)
        verdicts = {i: judge_verdict(judge["items"].get(i, {}).get("scores", [])) for i in ids}
        all_verdicts.append((name, verdicts))
        scored = [i for i in ids if verdicts[i] is not None]
        if len(scored) >= MIN_ITEMS:
            lines += compare(name, [human[pos[i]] for i in scored], [verdicts[i] for i in scored])
        runs = [judge["items"][i]["scores"] for i in scored]
        steady = sum(1 for s in runs if len({x >= THRESHOLD for x in s if x is not None}) == 1)
        notes.append(f"{name}: {len(scored)} of {len(ids)} items produced a score"
                     + ("" if len(scored) >= MIN_ITEMS else f", fewer than {MIN_ITEMS}, so no agreement row")
                     + f". Each item ran {judge['repeat']} times; the verdict is the median score against "
                       f"{THRESHOLD}. The verdict was the same in every run for {steady} of {len(scored)} items.")
        dis = [i for i in scored if verdicts[i] != human[pos[i]]]
        if dis:
            sections += ["", f"## Where the human and the {name.lower()} disagree", ""]
            for i in dis:
                sections.append(f"- **{i}** ({key[i]['case']}, {key[i]['origin']}): human says "
                                f"{'faithful' if human[pos[i]] else 'unfaithful'}, judge scores "
                                f"{[round(s, 2) if s is not None else None for s in judge['items'][i]['scores']]}. "
                                f"Answer: {rows[pos[i]]['answer'][:160]!r}")
    lines += [""] + (["- " + n for n in notes] if notes else
                     ["No judge results yet: run `python -m evalbot.calibrate judge --provider ...`."])
    lines += ["", "## Agreement by how the item was made", "",
              "| Origin | Items | Rules agree | " + " | ".join(n for n, _ in all_verdicts) + (" |" if all_verdicts else ""),
              "|---|---|---|" + "---|" * len(all_verdicts)]
    for o in sorted({key[i]["origin"] for i in ids}):
        sel = [i for i in ids if key[i]["origin"] == o]
        cells = [f"{sum(1 for i in sel if rules[pos[i]] == human[pos[i]])} of {len(sel)}"]
        for _, verdicts in all_verdicts:
            js = [i for i in sel if verdicts[i] is not None]
            cells.append(f"{sum(1 for i in js if verdicts[i] == human[pos[i]])} of {len(js)}")
        lines.append(f"| {o} | {len(sel)} | " + " | ".join(cells) + " |")
    lines += sections
    lines += ["", "## How to read this", "",
              "- Kappa corrects agreement for chance: 0 is chance level, 1 is perfect. The interval comes from "
              "2,000 bootstrap resamples of the items with a fixed seed, so it is repeatable.",
              "- One person labelled these items. That is a single reference, not a consensus.",
              "- The fixed rules check expected facts for each case, not faithfulness to the passages, so they "
              "can disagree with the human for a different reason than the judge does.",
              "- Default mode counts a claim the passages neither support nor contradict as faithful "
              "(DeepEval's `penalize_ambiguous_claims=False`). Strict mode counts it as unfaithful.",
              "- Where a judge scored only some items, its row covers those items only, so rows can differ in size.",
              "- Altered items were made on purpose to contain a known defect. Real failures are subtler, so "
              "agreement on live items matters more than agreement overall."]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write the labelling sheet and the key")
    b.add_argument("--from-report", type=Path, default=DEFAULT_REPORT)
    b.add_argument("--force", action="store_true", help="overwrite an existing sheet, labels included")
    j = sub.add_parser("judge", help="score every golden item with the model judge")
    j.add_argument("--provider", required=True)
    j.add_argument("--repeat", type=int, default=3)
    j.add_argument("--delay", type=float, default=None)
    j.add_argument("--strict", action="store_true",
                   help="count claims the passages neither support nor contradict as unfaithful")
    sub.add_parser("report", help="compare judges and rules with the human labels")
    args = ap.parse_args(argv)
    sheet, key_path = CAL_DIR / "golden.csv", CAL_DIR / "key.json"

    if args.cmd == "build":
        if sheet.exists() and not args.force:
            ap.error(f"{sheet} exists and may hold labels; pass --force to overwrite it")
        rows, key = build_items(json.loads(args.from_report.read_text(encoding="utf-8")))
        write_sheet(sheet, rows)
        key_path.write_text(json.dumps(key, indent=2), encoding="utf-8")
        print(f"{len(rows)} items written to {sheet.relative_to(ROOT)}; fill the label column")
    elif args.cmd == "judge":
        from .providers import get_provider
        if not 1 <= args.repeat <= 10:
            ap.error("--repeat must be between 1 and 10")
        provider = get_provider(args.provider, args.delay)
        out = judge_path(provider.name, args.strict)
        run_judge(read_sheet(sheet), provider, args.repeat, args.strict, out)
        print(f"judge results written to {out.relative_to(ROOT)}")
    else:
        judges = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(CAL_DIR.glob("judge-*.json"))]
        try:
            text = render_report(read_sheet(sheet), json.loads(key_path.read_text(encoding="utf-8")), judges)
        except ValueError as exc:
            ap.error(str(exc))
        (CAL_DIR / "REPORT.md").write_text(text, encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
