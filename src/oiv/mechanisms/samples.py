"""A few answers, held against samples of the same size.

A host that is asked now gives a few answers to each question, where a past session may hold
twenty. The usual yardsticks are made for many answers and are too narrow for a few, so they
would call honest hosts different. Here the yardstick is drawn for the size at hand.

Pretend sessions are drawn from the honest runs of the reference. Each has the same
questions as the session and as many answers to each. What they score shows how far an
honest session of this size lies from the reference by chance alone.

A question is judged on one answer for every six honest ones there are, and further answers
are left out. Past that the pretend sessions share too many answers with one another, and
the yardstick would be too narrow again.
"""
from __future__ import annotations

import math
from collections import OrderedDict

import numpy as np

from oiv.mechanisms.base import DIFFERS, MATCH, NOT_ENOUGH, Reading
from oiv.mechanisms.first_token import FACTOR, _listed, _values
from oiv.mechanisms.stats import codepoints
from oiv.mechanisms.text_audit import EXTRACTORS, LENGTHS, MARK, MIN_ANSWERS
from oiv.references.model import Reference

POOL = 6  # honest answers a question needs for each answer it is judged on
LEAST_QUESTIONS = 10  # each question is judged coarsely, so a few of them flag honest hosts too often
DRAWS = 400  # pretend sessions for the text audit
FIRST_DRAWS = 4000  # and for the first token, whose line is read off their far end
LEVEL = 0.01  # the share of pretend sessions that lie past the line of the first token
ROUNDING = 0.0015  # nats. Kept lists are rounded to three decimals and a host's are not, so what is nearer than this is a tie
KEPT = 4096


class _Words:
    """The first words of one question's reference answers."""

    def __init__(self, answers: list[str], pick):
        self._pick, self._known = pick, {}
        ids = [self._known.setdefault(pick(a), len(self._known)) for a in answers]
        self._share = np.bincount(ids) / len(ids)

    def distances(self, answers: list[str], rows: np.ndarray) -> np.ndarray:
        """Jensen-Shannon divergence in bits between the reference and each row of answer numbers."""
        known = dict(self._known)
        ids = np.array([known.setdefault(self._pick(a), len(known)) for a in answers])
        p = np.concatenate([self._share, np.zeros(len(known) - len(self._share))])
        q = (ids[rows][..., None] == np.arange(len(known))).mean(1)
        return _bits((p + q) / 2) - (_bits(p) + _bits(q)) / 2


def _bits(p: np.ndarray) -> np.ndarray:
    return -np.where(p > 0, p * np.log2(np.where(p > 0, p, 1.0)), 0.0).sum(-1)


class _Strings:
    """The characters of one question's reference answers."""

    def __init__(self, answers: list[str], length: int):
        texts = [a.lstrip() for a in answers]
        self._length, self._width = length, max(1, max(min(len(t), length) for t in texts))
        self._x = codepoints(texts, self._width)
        n = len(texts)
        self._within = (sum(int((self._x == row).sum()) for row in self._x) - n * self._width) / (n * (n - 1))

    def distances(self, answers: list[str], rows: np.ndarray) -> np.ndarray:
        """Unbiased squared MMD between the reference and each row of answer numbers. Padding matches padding, as in the text audit."""
        texts = [a.lstrip() for a in answers]
        width = max(self._width, max(min(len(t), self._length) for t in texts))
        x, y, k = np.pad(self._x, ((0, 0), (0, width - self._width))), codepoints(texts, width), rows.shape[1]
        cross = np.array([(x == row).sum() / len(x) for row in y])
        own = np.array([(y == row).sum(1) for row in y])
        pairs = own[rows[:, :, None], rows[:, None, :]].sum((1, 2)) - k * width
        return (self._within + (width - self._width) - 2 * cross[rows].mean(1) + pairs / (k * (k - 1))) / self._length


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


def _texts(answers) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for answer in answers:
        out.setdefault(answer.question, []).append(answer.text or "")
    return out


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


class SmallTextAudit:
    name = "text-audit"

    def __init__(self, reference: Reference):
        self._answers, self._pools = reference.run.texts(), _Pools(reference, _texts)
        self._order = {question: place for place, question in enumerate(self._answers)}
        self._seed = reference.seed_for(self.name)
        self._statistics: dict[str, list[tuple[str, str]]] = {}
        for key, test, statistic in reference.statistics():
            self._statistics.setdefault(test, []).append((key, statistic))
        self._tables, self._drawn = {}, _Kept()

    @staticmethod
    def can_use(reference: Reference) -> bool:
        """True when enough questions have honest answers for two answers each."""
        pools = _Pools(reference, _texts)
        return bool(reference.statistics()) and sum(len(pools.of(q, None)) >= POOL * MIN_ANSWERS for q in reference.run.texts()) >= LEAST_QUESTIONS

    def _table(self, question: str, statistic: str):
        if (question, statistic) not in self._tables:
            answers = self._answers[question]
            self._tables[question, statistic] = (_Words(answers, EXTRACTORS[statistic]) if statistic in EXTRACTORS else
                                                 _Strings(answers, LENGTHS[statistic]))
        return self._tables[question, statistic]

    def _pretend(self, question: str, statistic: str, count: int, exclude: str | None) -> np.ndarray:
        """What pretend sessions score on one question. All statistics of a question see the same draws."""
        def draw() -> np.ndarray:
            pool = self._pools.of(question, exclude)
            rng = np.random.default_rng([self._seed, self._order[question], count])
            rows = np.argsort(rng.random((DRAWS, len(pool))), axis=1)[:, :count]  # none of the answers twice in one of them
            return self._table(question, statistic).distances(pool, rows)
        return self._drawn.get((question, statistic, count, exclude), draw)

    def score(self, cand: dict[str, list[str]], exclude: str | None = None, answers: int = 0) -> Reading:
        exclude = self._pools.runs_without(exclude)
        found, drawn, compared = {}, {}, 0
        for question, texts in cand.items():
            count = min(len(texts), len(self._pools.of(question, exclude)) // POOL)
            if count < MIN_ANSWERS or len(self._answers.get(question, ())) < 2:
                continue
            compared += 1
            for key, statistic in self._statistics.get(question.split("-")[0], ()):
                own = self._table(question, statistic).distances(texts[:count], np.arange(count)[None])
                found.setdefault(key, []).append(float(own[0]))
                drawn.setdefault(key, []).append(self._pretend(question, statistic, count, exclude))
        detail, z = {"baseline": "samples", "questions": compared}, {}
        for key, values in found.items():
            row = np.mean(drawn[key], axis=0)  # one mean over the questions for each pretend session
            spread = float(row.std(ddof=1))
            if spread > 1e-12:
                z[key] = (float(np.mean(values)) - float(row.mean())) / spread
        if compared < LEAST_QUESTIONS or not z:
            return Reading(self.name, NOT_ENOUGH, None, "z", MARK, answers,
                           {**detail, "needs": f"It needs at least two answers to each of {LEAST_QUESTIONS} questions."})
        value = sum(z.values()) / math.sqrt(len(z))
        return Reading(self.name, DIFFERS if value > MARK else MATCH, value, "z", MARK, answers,
                       {**detail, "z": z, "statistics": {key: float(np.mean(values)) for key, values in found.items()}})

    def new_state(self, exclude: str | None = None) -> "_State":
        return _State(self, exclude, lambda turn: turn.answer or "")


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
