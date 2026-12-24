"""The first-token note for a few answers.

The scale reads one answer to each question in turn, and it often stops before a question
came twice. The usual first-token measure wants several answers to a question, so here one
is enough.

The token probabilities of each first answer are held against the reference's, and that
distance is placed among the distances of the honest answers to the same question. So the
honest runs of a reference show how much the numbers of the same model vary. A question
counts once they hold six answers to it.

Pretend sessions are drawn from the same honest answers. Each has the questions of the
session and one answer to each. What they score shows how far an honest session of this
size lies from the reference by chance alone, and the line is read off their far end.
"""
from __future__ import annotations

import math
from collections import OrderedDict

import numpy as np

from oiv.mechanisms.base import DIFFERS, MATCH, NOT_ENOUGH, Reading
from oiv.mechanisms.first_token import FACTOR, _listed, _values
from oiv.references.model import Reference

POOL = 6  # honest answers a question needs before an answer to it is judged
LEAST_QUESTIONS = 10  # each question is judged coarsely, so a few of them flag honest hosts too often
FIRST_DRAWS = 4000  # pretend sessions, whose far end the line is read off
LEVEL = 0.01  # the share of pretend sessions that lie past the line
ROUNDING = 0.0015  # nats. Kept lists are rounded to three decimals and a host's are not, so what is nearer than this is a tie
KEPT = 4096


class _Pools:
    """The honest answers to each question, all runs together, without the run a session is itself."""

    def __init__(self, reference: Reference, of):
        self._runs = [(run.digest, of(run.answers)) for run in reference.honest]
        self._kept: dict = {}

    def runs_without(self, exclude: str | None) -> str | None:
        """What the pools are told apart by. Only a digest that belongs to an honest run makes a difference."""
        return exclude if any(digest == exclude for digest, _ in self._runs) else None

    def of(self, question: str, exclude: str | None) -> list:
        token = (question, exclude)
        if token not in self._kept:
            self._kept[token] = [item for digest, held in self._runs if digest != exclude for item in held.get(question, ())]
        return self._kept[token]


def _lists(answers) -> dict[str, list[dict[str, float]]]:
    out: dict[str, list[dict[str, float]]] = {}
    for answer in answers:
        listed = _listed(answer.first_token) if answer.first_token else None
        if listed:
            out.setdefault(answer.question, []).append(listed)
    return out


class _Kept:
    """What was drawn before, since the same draws are used again and again while answers arrive."""

    def __init__(self):
        self._held: OrderedDict = OrderedDict()

    def get(self, token, make):
        if token not in self._held:
            self._held[token] = make()
            if len(self._held) > KEPT:
                self._held.popitem(last=False)
        self._held.move_to_end(token)
        return self._held[token]


class SmallFirstToken:
    """Judges the first answer to each question. Several answers to one question move together, so more questions say more."""
    name = "first-token"

    def __init__(self, reference: Reference):
        self._expected = {q: values for q, lists in _lists(reference.run.answers).items() if (values := _values(lists))}
        self._pools = _Pools(reference, _lists)
        self._order = {question: place for place, question in enumerate(self._expected)}
        self._seed, self._drawn, self._distances = reference.seed_for(self.name), _Kept(), {}

    @staticmethod
    def can_use(reference: Reference) -> bool:
        pools = _Pools(reference, _lists)
        return sum(len(pools.of(q, None)) >= POOL for q in _lists(reference.run.answers)) >= LEAST_QUESTIONS

    def _nats(self, question: str, listed: dict[str, float]) -> float:
        """One answer's mean gap to the reference. A token it does not list takes its lowest listed value."""
        low, values = min(listed.values()), self._expected[question]
        return sum(abs(listed.get(token, low) - value) for token, value in values.items()) / len(values)

    def _honest(self, question: str, exclude: str | None) -> np.ndarray:
        """How far each honest answer to a question lies from the reference, nearest first."""
        if (question, exclude) not in self._distances:
            self._distances[question, exclude] = np.sort([self._nats(question, listed) for listed in self._pools.of(question, exclude)])
        return self._distances[question, exclude]

    def _pretend(self, question: str, exclude: str | None) -> np.ndarray:
        def draw() -> np.ndarray:
            honest = self._honest(question, exclude)
            farther = len(honest) - np.searchsorted(honest, honest - ROUNDING)  # honest answers at least as far as each one, itself counted
            rng = np.random.default_rng([self._seed, self._order[question]])
            return -np.log(farther[rng.integers(0, len(honest), FIRST_DRAWS)] / len(honest))
        return self._drawn.get((question, exclude), draw)

    def score(self, cand: dict[str, list], exclude: str | None = None, answers: int = 0) -> Reading:
        """How rare each answer's distance is among honest ones, as the mean over the questions of its negative logarithm."""
        exclude, found, drawn = self._pools.runs_without(exclude), [], np.zeros(FIRST_DRAWS)
        for question, lists in cand.items():
            listed = next(filter(None, map(_listed, filter(None, lists))), None)
            if listed is None or question not in self._expected or len(self._pools.of(question, exclude)) < POOL:
                continue
            honest = self._honest(question, exclude)
            farther = len(honest) - int(np.searchsorted(honest, self._nats(question, listed) - ROUNDING))
            found.append(-math.log((1 + farther) / (1 + len(honest))))
            drawn += self._pretend(question, exclude)
        detail = {"baseline": "samples", "questions": len(found)}
        if len(found) < LEAST_QUESTIONS:
            return Reading(self.name, NOT_ENOUGH, None, "nats", None, answers,
                           {**detail, "needs": f"It needs answers with token probabilities to {LEAST_QUESTIONS} questions."})
        value, line = sum(found) / len(found), float(np.quantile(drawn / len(found), 1 - LEVEL)) + 1e-9
        return Reading(self.name, DIFFERS if value > line else MATCH, value, "nats", line, answers, {**detail, "largest_baseline": line / FACTOR})

    def new_state(self, exclude: str | None = None) -> "_State":
        return _State(self, exclude, lambda turn: turn.first_token)


class _State:
    """Collects a session's answers as they arrive."""

    def __init__(self, method, exclude: str | None, of):
        self._method, self._exclude, self._of, self._held, self._count = method, exclude, of, {}, 0

    def add(self, turn) -> None:
        if turn.ok and turn.question:
            self._held.setdefault(turn.question, []).append(self._of(turn))
            self._count += 1

    def result(self) -> Reading:
        return self._method.score(self._held, self._exclude, self._count)
