"""Agreement statistics for comparing two raters on binary labels.

Pure Python on purpose: the numbers in the calibration report should be easy to check by hand.
Labels are booleans where True means "faithful" (the answer is supported by its context).
"""
from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass
class Confusion:
    """Counts with "unfaithful" as the positive class, since catching unfaithful answers is the job."""

    tp: int  # both say unfaithful
    fp: int  # rater says unfaithful, reference says faithful
    fn: int  # rater says faithful, reference says unfaithful
    tn: int  # both say faithful

    @property
    def n(self) -> int:
        return self.tp + self.fp + self.fn + self.tn

    @property
    def recall(self) -> float | None:
        """Share of the reference's unfaithful answers that the rater also flagged."""
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None

    @property
    def precision(self) -> float | None:
        """Share of the rater's flags that the reference agrees with."""
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None


def confusion(reference: list[bool], rater: list[bool]) -> Confusion:
    _check(reference, rater)
    tp = sum(1 for r, x in zip(reference, rater) if not r and not x)
    fp = sum(1 for r, x in zip(reference, rater) if r and not x)
    fn = sum(1 for r, x in zip(reference, rater) if not r and x)
    tn = sum(1 for r, x in zip(reference, rater) if r and x)
    return Confusion(tp, fp, fn, tn)


def percent_agreement(a: list[bool], b: list[bool]) -> float:
    _check(a, b)
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


def cohens_kappa(a: list[bool], b: list[bool]) -> float | None:
    """Agreement corrected for the agreement two raters would reach by chance.

    Returns None when chance agreement is 1 (both raters gave one label to every item), because
    kappa is undefined there.
    """
    _check(a, b)
    n = len(a)
    observed = percent_agreement(a, b)
    pa, pb = sum(a) / n, sum(b) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


def bootstrap_ci(a: list[bool], b: list[bool], stat=cohens_kappa, resamples: int = 2000,
                 level: float = 0.95, seed: int = 0) -> tuple[float, float] | None:
    """Percentile bootstrap interval for `stat`, resampling items with replacement.

    Resamples where the statistic is undefined are dropped. Returns None if fewer than half survive,
    because an interval from the rest would be misleading. The seed is fixed so reports are repeatable.
    """
    _check(a, b)
    rng = random.Random(seed)
    n = len(a)
    values = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        v = stat([a[i] for i in idx], [b[i] for i in idx])
        if v is not None:
            values.append(v)
    if len(values) < resamples / 2:
        return None
    values.sort()
    lo = values[int((1 - level) / 2 * len(values))]
    hi = values[min(len(values) - 1, int((1 + level) / 2 * len(values)))]
    return lo, hi


def _check(a: list[bool], b: list[bool]) -> None:
    if len(a) != len(b):
        raise ValueError(f"rater lists differ in length: {len(a)} and {len(b)}")
    if not a:
        raise ValueError("no items to compare")
