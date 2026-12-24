"""First-token probabilities.

For a fixed prompt, the model's probabilities for the first answer token do not depend on
sampling. Two requests to the same model should report nearly the same numbers. This
mechanism compares the numbers a host reported with the reference's, in nats.

The distance and the decision rule were fixed before any host's numbers were compared:
a host is called different when its score exceeds three times the largest honest score.
"""
from __future__ import annotations

import math
from statistics import median

import numpy as np

from oiv.mechanisms.base import DIFFERS, MATCH, NOT_ENOUGH, Reading
from oiv.references.model import Reference

NAME = "first-token"
SPLITS = 20
MIN_REQUESTS = 2
MIN_PROBABILITY = 0.01
FACTOR = 3

Requests = list[dict[str, float]]


def _listed(first_token: dict) -> dict[str, float]:
    """One request's list, with only the tokens whose log-probability is a finite number.

    Any other value reads as a token the request did not list. That covers the -Infinity or
    the null some hosts write for a probability of zero.
    """
    return {token: value for token, value in first_token.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)}


def _values(requests: Requests) -> dict[str, float]:
    """Median log-probability per token, for tokens listed in at least half the requests with over 1%."""
    listed: dict[str, list[float]] = {}
    for d in requests:
        for token, value in d.items():
            listed.setdefault(token, []).append(value)
    out = {}
    for token, values in listed.items():
        if len(values) >= len(requests) / 2:
            middle = median(values)
            if math.exp(min(middle, 0.0)) > MIN_PROBABILITY:  # above 0 counts as 0 here, since exp of a huge number is an error
                out[token] = middle
    return out


def _distance(values: dict[str, float], requests: Requests) -> float:
    """Mean absolute gap in nats between a host's median log-probabilities and the reference's.

    A token the host lists in fewer than half its requests takes the host's lowest listed value.
    """
    if not values or not requests:
        return math.nan
    lows = [min(d.values()) for d in requests if d]
    if not lows:
        return math.nan
    floor = median(lows)
    total = 0.0
    for token, expected in values.items():
        seen = [d[token] for d in requests if token in d]
        total += abs((median(seen) if len(seen) >= len(requests) / 2 else floor) - expected)
    return total / len(values)


def _mean(values) -> float:
    kept = [v for v in values if not math.isnan(v)]
    return sum(kept) / len(kept) if kept else math.nan


def _by_question(answers) -> dict[str, Requests]:
    out: dict[str, Requests] = {}
    for a in answers:
        if a.first_token is not None:
            out.setdefault(a.question, []).append(_listed(a.first_token))
    return out


class FirstToken:
    name = NAME

    def __init__(self, reference: Reference):
        self.reference = reference
        self._requests = _by_question(reference.run.answers)
        self._expected = {q: _values(requests) for q, requests in self._requests.items()}
        self.usable = self.can_use(reference)
        rng = np.random.default_rng(reference.seed_for(NAME))
        self._splits: list[dict[str, tuple[dict[str, float], Requests]]] = []
        self.half_baseline: list[float] = []
        for _ in range(SPLITS):
            split = {}
            for q, requests in self._requests.items():
                order = rng.permutation(len(requests))
                half = len(requests) // 2
                split[q] = (_values([requests[i] for i in order[:half]]), [requests[i] for i in order[half:]])
            self._splits.append(split)
            self.half_baseline.append(_mean(
                _distance(values, rest) for values, rest in split.values() if len(rest) >= MIN_REQUESTS))
        self._honest = [(run.digest, _by_question(run.answers)) for run in reference.honest]
        self._cache: dict[tuple, float] = {}

    @staticmethod
    def can_use(reference: Reference) -> bool:
        """True when the reference holds something this mechanism can compare with."""
        return any(answer.first_token is not None for answer in reference.run.answers)

    def reference_values(self, question: str) -> dict[str, float]:
        return dict(self._expected.get(question, {}))

    def distance(self, question: str, requests: Requests) -> float:
        """One question's distance, or NaN when it cannot be compared yet."""
        if len(requests) < MIN_REQUESTS or question not in self._expected:
            return math.nan
        return _distance(self._expected[question], requests)

    def _honest_distance(self, run: int, question: str, count: int) -> float:
        token = ("run", run, question, count)
        if token not in self._cache:
            self._cache[token] = self.distance(question, self._honest[run][1].get(question, [])[:count])
        return self._cache[token]

    def _drawn_distance(self, split: int, question: str, count: int) -> float:
        token = ("split", split, question, count)
        if token not in self._cache:
            values, rest = self._splits[split][question]
            cut = rest[:count]
            self._cache[token] = _distance(values, cut) if len(cut) >= MIN_REQUESTS else math.nan
        return self._cache[token]

    def reading(self, distances: dict[str, float], profile: dict[str, int], exclude: str | None, total: int) -> Reading:
        found = {q: d for q, d in distances.items() if not math.isnan(d)}
        if not found:
            return Reading(NAME, NOT_ENOUGH, None, "nats", None, total, {"questions": 0})
        value = _mean(found.values())
        tests: dict[str, list[float]] = {}
        for q, d in found.items():
            tests.setdefault(q.split("-")[0], []).append(d)
        asked = [(q, k) for q, k in profile.items() if k >= MIN_REQUESTS and q in self._expected]
        runs = [i for i, (digest, _) in enumerate(self._honest) if digest != exclude]
        honest = [_mean(self._honest_distance(i, q, k) for q, k in asked) for i in runs]
        honest = [h for h in honest if not math.isnan(h)]
        drawn = []
        if not honest:  # no honest run can be compared at this size, because none is left or none holds these questions
            drawn = [_mean(self._drawn_distance(i, q, k) for q, k in asked) for i in range(SPLITS)]
            drawn = [d for d in drawn if not math.isnan(d)]
        largest = max([b for b in self.half_baseline if not math.isnan(b)] + honest + drawn, default=math.nan)
        if math.isnan(largest):
            return Reading(NAME, NOT_ENOUGH, None, "nats", None, total, {"questions": len(found)})
        mark = FACTOR * largest
        detail = {
            "questions": len(found), "tests": {t: _mean(v) for t, v in sorted(tests.items())},
            "baseline": "honest" if honest else "halves", "honest": honest, "drawn": drawn,
            "largest_baseline": largest, "times_baseline": value / largest if largest > 0 else None,
        }
        return Reading(NAME, DIFFERS if value > mark else MATCH, value, "nats", mark, total, detail)

    def score(self, cand: dict[str, Requests], exclude: str | None = None) -> Reading:
        """Scores a host's first-token lists, grouped by question."""
        cand = {q: [_listed(d) for d in requests] for q, requests in cand.items()}
        distances = {q: self.distance(q, requests) for q, requests in cand.items()}
        return self.reading(distances, {q: len(v) for q, v in cand.items()}, exclude, sum(len(v) for v in cand.values()))

    def new_state(self, exclude: str | None = None, window: int | None = None, **_) -> "FirstTokenState":
        return FirstTokenState(self, exclude, window)


class FirstTokenState:
    """Collects first-token lists as answers arrive. Only questions that changed are rescored."""

    def __init__(self, mechanism: FirstToken, exclude: str | None = None, window: int | None = None):
        self._mechanism, self._exclude, self._window = mechanism, exclude, window
        self._seen: list[tuple[str, dict[str, float]]] = []
        self._requests: dict[str, Requests] = {}
        self._distances: dict[str, float] = {}
        self._changed: set[str] = set()

    def add(self, turn) -> None:
        if not (turn.ok and turn.question and turn.first_token is not None):
            return
        listed = _listed(turn.first_token)
        self._seen.append((turn.question, listed))
        self._requests.setdefault(turn.question, []).append(listed)
        self._changed.add(turn.question)

    def result(self) -> Reading:
        if self._window:
            cand: dict[str, Requests] = {}
            for question, listed in self._seen[-self._window:]:
                cand.setdefault(question, []).append(listed)
            return self._mechanism.score(cand, self._exclude)
        for question in self._changed:
            self._distances[question] = self._mechanism.distance(question, self._requests[question])
        self._changed.clear()
        profile = {q: len(v) for q, v in self._requests.items()}
        return self._mechanism.reading(self._distances, profile, self._exclude, len(self._seen))
