"""Readings in decibans.

A reading is ten times the base-10 logarithm of a likelihood ratio: how much more often an
outcome is seen when the host serves the reference than when it serves something else.
Positive readings favor the reference. Twenty decibans is a factor of one hundred.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable

CAP = 20.0
LABEL_AT = 3.0
ALPHA = 0.05
FEW = "too few sessions to hold this reading up"
NOBODY = "too few sessions to compare with"
EVEN = "this outcome is as common on both sides"


def decibans(p_same: float, p_other: float, cap: float = CAP) -> float:
    """The reading for an outcome seen with probability p_same under the reference and p_other otherwise."""
    if p_same == p_other:
        return 0.0
    if p_other <= 0:
        return cap
    if p_same <= 0:
        return -cap
    return max(-cap, min(cap, 10 * math.log10(p_same / p_other)))


@dataclass(frozen=True)
class Weighed:
    db: float
    same: tuple[int, int]
    other: tuple[int, int]
    p_same: float | None = None
    p_other: float | None = None
    note: str = ""


def _tail(k: int, n: int, p: float) -> float:
    """The chance of k or fewer events in n at rate p."""
    log_p, log_q = math.log(p), math.log1p(-p)
    return sum(
        math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q)
        for i in range(k + 1)
    )


@lru_cache(maxsize=None)
def at_most(k: int, n: int) -> float:
    """The largest rate still believable after k events in n.

    For no events this is the rule of three, 3/n. For more it is the rate at which seeing
    so few would happen one time in twenty (the one-sided 95% Clopper-Pearson bound),
    and never less than the bound for no events. Weighing asks for the same few pairs
    of counts thousands of times, so each answer is kept.
    """
    none = min(1.0, 3 / n)
    if k <= 0:
        return none
    if k >= n:
        return 1.0
    low, high = k / n, 1.0
    for _ in range(60):
        middle = (low + high) / 2
        if _tail(k, n, middle) > ALPHA:
            low = middle
        else:
            high = middle
    return max(high, none)


def at_least(k: int, n: int) -> float:
    """The smallest rate still believable after k events in n."""
    return 1.0 - at_most(n - k, n)


def from_counts(same: tuple[int, int], other: tuple[int, int], cap: float = CAP) -> Weighed:
    """A reading from counts: the outcome was seen in k of n same-service and k of n other sessions.

    Each rate is taken at the end of its interval that moves the ratio toward one, so a
    reading never claims more than its counts can hold up, and one more miss never makes
    a reading stronger. A reading whose direction does not survive reads zero.
    """
    (k_same, n_same), (k_other, n_other) = same, other
    if n_same <= 0 or n_other <= 0:
        return Weighed(0.0, same, other, note=NOBODY)
    p_same, p_other = k_same / n_same, k_other / n_other
    if p_same == p_other:
        return Weighed(0.0, same, other, p_same, p_other, EVEN)
    if p_same > p_other:
        p_same, p_other = at_least(k_same, n_same), at_most(k_other, n_other)
        if p_same <= p_other:
            return Weighed(0.0, same, other, p_same, p_other, FEW)
    else:
        p_same, p_other = at_most(k_same, n_same), at_least(k_other, n_other)
        if p_same >= p_other:
            return Weighed(0.0, same, other, p_same, p_other, FEW)
    return Weighed(decibans(p_same, p_other, cap), same, other, p_same, p_other)


def leading(readings: Iterable, label_at: float = LABEL_AT, weight=float):
    """The one reading that stands for several drawn from the same answers, or None when there is none.

    It is the strongest of them, with one exception. A reading that points to a difference
    by `label_at` or more outranks every reading that points to a match, however strong,
    because each mechanism looks at another property of a host, and matching on one does
    not undo differing on another. `weight` gives the decibans of whatever is passed in.
    """
    readings = list(readings)
    against = [reading for reading in readings if weight(reading) < 0 and weight(reading) <= -label_at]
    if against:
        return min(against, key=weight)
    return max(readings, key=lambda reading: (abs(weight(reading)), weight(reading) < 0), default=None)


def combine(readings: Iterable[tuple[str, float]], label_at: float = LABEL_AT) -> float:
    """Adds readings without counting the same evidence twice.

    Each reading names the evidence it drew on. Readings that share evidence count once,
    as the leading one of them. Readings on separate evidence add.
    """
    shared: dict[str, list[float]] = {}
    for evidence, db in readings:
        shared.setdefault(evidence, []).append(db)
    return float(sum(leading(group, label_at) for group in shared.values()))
