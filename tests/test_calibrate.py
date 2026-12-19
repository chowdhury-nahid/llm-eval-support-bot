"""Agreement statistics, the golden-set builder and the calibration report, all offline."""
import json

import pytest

from evalbot import calibrate
from evalbot.agreement import bootstrap_ci, cohens_kappa, confusion, percent_agreement

T, F = True, False
REPORT = json.loads(calibrate.DEFAULT_REPORT.read_text(encoding="utf-8"))


def test_kappa_matches_hand_calculation():
    # observed 3/4; chance = 0.5*0.25 + 0.5*0.75 = 0.5; kappa = (0.75 - 0.5) / 0.5
    assert cohens_kappa([T, T, F, F], [T, F, F, F]) == pytest.approx(0.5)


def test_kappa_extremes():
    a = [T, F, T, F, T, F]
    assert cohens_kappa(a, a) == pytest.approx(1.0)
    assert cohens_kappa(a, [not x for x in a]) == pytest.approx(-1.0)
    assert cohens_kappa([T, T, T], [T, T, T]) is None  # undefined when both raters give one label


def test_confusion_counts_unfaithful_as_positive():
    human = [F, F, T, T, F]
    rater = [F, T, F, T, F]
    c = confusion(human, rater)
    assert (c.tp, c.fp, c.fn, c.tn) == (2, 1, 1, 1)
    assert c.recall == pytest.approx(2 / 3)
    assert c.precision == pytest.approx(2 / 3)
    assert percent_agreement(human, rater) == pytest.approx(3 / 5)


def test_bootstrap_is_repeatable_and_brackets_the_estimate():
    human = [T, F] * 15
    rater = human[:-4] + [not x for x in human[-4:]]
    ci1, ci2 = bootstrap_ci(human, rater), bootstrap_ci(human, rater)
    assert ci1 == ci2
    assert ci1[0] <= cohens_kappa(human, rater) <= ci1[1]


def test_length_mismatch_is_an_error():
    with pytest.raises(ValueError):
        cohens_kappa([T], [T, F])


def test_swap_number_doubles_the_first_number():
    assert calibrate.swap_number("Pro costs $4 per month, 10 GB.") == "Pro costs $8 per month, 10 GB."
    assert calibrate.swap_number("No numbers here.") is None


def test_build_items_has_both_kinds_and_a_blind_sheet():
    rows, key = calibrate.build_items(REPORT)
    assert len(rows) >= calibrate.MIN_ITEMS
    origins = {v["origin"] for v in key.values()}
    assert {"live", "number-swap", "added-claim", "invented-feature"} <= origins
    assert all(r["label"] == "" and r["context"] for r in rows)
    assert "origin" not in rows[0] and "case" not in rows[0]  # the sheet must not give the answer away
    assert calibrate.build_items(REPORT) == (rows, key)  # fixed seed, same order every time


def test_altered_items_fail_the_fixed_rules_where_rules_apply():
    rows, key = calibrate.build_items(REPORT)
    for r in rows:
        k = key[r["item_id"]]
        if k["origin"] in ("number-swap", "invented-feature") and k["case"].startswith(("F", "H")):
            assert calibrate.rules_verdict(k["case"], r["answer"]) is False, r


def test_parse_label():
    assert calibrate.parse_label(" Faithful ") is True
    assert calibrate.parse_label("u") is False
    assert calibrate.parse_label("") is None
    with pytest.raises(ValueError):
        calibrate.parse_label("maybe")


def _labelled():
    rows, key = calibrate.build_items(REPORT)
    for r in rows:  # stand-in labels: altered items unfaithful, live items faithful
        r["label"] = "faithful" if key[r["item_id"]]["origin"] == "live" else "unfaithful"
    return rows, key


def test_report_refuses_missing_labels():
    rows, key = _labelled()
    rows[3]["label"] = ""
    with pytest.raises(ValueError, match="no label"):
        calibrate.render_report(rows, key, None)


def test_report_with_judge_lists_disagreements():
    rows, key = _labelled()
    items = {r["item_id"]: {"scores": [1.0, 1.0, 0.9], "errors": [], "models": ["m"] * 3} for r in rows}  # a judge that passes all
    judge = {"provider": "fake", "model": "m", "repeat": 3, "items": items}
    text = calibrate.render_report(rows, key, judge)
    assert "Cohen's kappa" in text and "Model judge, default (fake: m)" in text
    assert "Where the human and the model judge, default (fake: m) disagree" in text
    assert "same in every run for" in text


def test_judge_verdict_uses_median_of_scored_runs():
    assert calibrate.judge_verdict([0.9, None, 0.2, 0.8]) is True
    assert calibrate.judge_verdict([0.1, 0.9, 0.2]) is False
    assert calibrate.judge_verdict([None]) is None


class _FakeMetric:
    """Stands in for DeepEval's metric: returns queued scores, or raises a rate-limit error."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.score = None

    def measure(self, tc):
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        self.score = o


def _run_with(monkeypatch, tmp_path, outcomes, rows, repeat=2, existing=None):
    import deepeval.metrics

    fake = _FakeMetric(outcomes)
    monkeypatch.setattr(deepeval.metrics, "FaithfulnessMetric", lambda **kw: fake)

    class P:
        name, last_model = "fake", "m"

        def chat(self, *a, **k):
            return ""

    out = tmp_path / "judge.json"
    if existing:
        out.write_text(json.dumps(existing), encoding="utf-8")
    return calibrate.run_judge(rows, P(), repeat, out=out), fake


def test_rerun_keeps_scores_already_earned(monkeypatch, tmp_path):
    rows = [{"item_id": "G01", "question": "q", "answer": "a", "context": "c"}]
    existing = {"repeat": 2, "strict": False,
                "items": {"G01": {"scores": [0.9, None], "errors": [], "models": ["m"]}}}
    result, fake = _run_with(monkeypatch, tmp_path, [0.8], rows, existing=existing)
    assert result["items"]["G01"]["scores"] == [0.9, 0.8]
    assert len(result["items"]["G01"]["dates"]) == 1  # only the new run is dated; the old one predates dates
    assert fake.outcomes == []  # only the missing run was made


def test_run_stops_after_repeated_rate_limits(monkeypatch, tmp_path):
    rows = [{"item_id": f"G{i:02d}", "question": "q", "answer": "a", "context": "c"} for i in range(1, 6)]
    limit = RuntimeError("rate limited or unavailable after retries")
    result, fake = _run_with(monkeypatch, tmp_path, [limit] * 10, rows)
    assert len(fake.outcomes) == 10 - calibrate.MAX_FAILURES_IN_A_ROW
    assert all(s is None for v in result["items"].values() for s in v["scores"])
