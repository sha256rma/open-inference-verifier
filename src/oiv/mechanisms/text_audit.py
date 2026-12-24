"""Text audit: do a session's answers look like more draws from the reference's source?

Each question was asked many times. For every question the session's answers are compared
with the reference's answers, as distributions. The distances are averaged per test, turned
into z-scores against what honest samples of the same size score, and combined into one number.

The reference is split in half 20 times with a seeded generator. A session is scored against
each of the 20 halves, and the result is the median, with the smallest and largest as its band.
"""
from __future__ import annotations

import copy
import math
import warnings
from collections import OrderedDict
from typing import Sequence

import numpy as np

from oiv.mechanisms.base import DIFFERS, MATCH, NOT_ENOUGH, Reading
from oiv.mechanisms.stats import codepoints, first_word, one_word
from oiv.references.model import Reference

NAME = "text-audit"
MARK = 2.772
STRICT = 3.937
REPS = 20
PSEUDO_AUDITS = 60
MIN_ANSWERS = 2
MIN_HALF = 4
LENGTHS = {"hamming-50": 50, "hamming-full": 1000}
EXTRACTORS = {"one-word": one_word, "first-word": first_word}


class _Words:
    """Word counts of one question's reference answers, for every half at once."""

    def __init__(self, answers: Sequence[str], membership: np.ndarray, extract):
        self._extract = extract
        self._columns: dict[str, int] = {}
        ids = np.array([self._columns.setdefault(extract(a), len(self._columns)) for a in answers])
        onehot = np.zeros((len(answers), len(self._columns)))
        onehot[np.arange(len(answers)), ids] = 1.0
        self._share = (membership @ onehot) / membership.sum(1)[:, None]

    def compare(self, cand: Sequence[str], reps: np.ndarray) -> np.ndarray:
        """Jensen-Shannon divergence in bits between each half and the candidate answers."""
        known, new, ids = len(self._columns), {}, []
        for a in cand:
            word = self._extract(a)
            column = self._columns.get(word)
            ids.append(known + new.setdefault(word, len(new)) if column is None else column)
        q = np.bincount(ids, minlength=known + len(new)) / len(cand)
        p = np.zeros((len(reps), known + len(new)))
        p[:, :known] = self._share[reps]
        m = (p + q) / 2
        with np.errstate(divide="ignore", invalid="ignore"):
            left = np.where(p > 0, p * np.log2(p / m), 0.0).sum(1)
            right = np.where(q > 0, q * np.log2(q / m), 0.0).sum(1)
        return (left + right) / 2


class _Strings:
    """One question's reference answers as character tables, for the Hamming kernel."""

    def __init__(self, answers: Sequence[str], membership: np.ndarray, length: int):
        texts = [a.lstrip() for a in answers]
        self._length = length
        self._width = max(1, max(min(len(t), length) for t in texts))
        self._x = codepoints(texts, self._width)
        same = np.zeros((len(texts), len(texts)))
        for start in range(0, len(texts), 64):
            same[start:start + 64] = (self._x[start:start + 64, None, :] == self._x[None, :, :]).sum(-1)
        self._membership = membership
        self._size = membership.sum(1)
        pairs = np.einsum("ri,ij,rj->r", membership, same, membership) - membership @ np.diag(same)
        self._within = pairs / (self._size * (self._size - 1))

    def compare(self, cand: Sequence[str], reps: np.ndarray) -> np.ndarray:
        """Unbiased squared MMD between each half and the candidate answers.

        Counted in matching positions. Padding matches padding, which adds the same amount
        to all three terms and so leaves the result as it would be at any wider table.
        """
        texts = [c.lstrip() for c in cand]
        width = max(self._width, max(min(len(t), self._length) for t in texts))
        y = codepoints(texts, width)
        x = self._x if width == self._width else np.pad(self._x, ((0, 0), (0, width - self._width)))
        cross = (x[:, None, :] == y[None, :, :]).sum(-1).sum(1).astype(float)
        own = (y[:, None, :] == y[None, :, :]).sum(-1)
        n = len(texts)
        between = (own.sum() - np.trace(own)) / (n * (n - 1))
        mixed = (self._membership[reps] @ cross) / (self._size[reps] * n)
        return (self._within[reps] + (width - self._width) - 2 * mixed + between) / self._length


class _Question:
    def __init__(self, name: str, answers: list[str]):
        self.name = name
        self.answers = answers
        self.first: list[np.ndarray] = []
        self.second: list[np.ndarray] = []
        self._tables: dict[str, object] = {}
        self._membership: np.ndarray | None = None

    @property
    def half(self) -> int:
        return len(self.answers) // 2

    def table(self, statistic: str):
        if statistic not in self._tables:
            if self._membership is None:
                self._membership = np.zeros((REPS, len(self.answers)))
                for rep, index in enumerate(self.first):
                    self._membership[rep, index] = 1.0
            if statistic in EXTRACTORS:
                self._tables[statistic] = _Words(self.answers, self._membership, EXTRACTORS[statistic])
            else:
                self._tables[statistic] = _Strings(self.answers, self._membership, LENGTHS[statistic])
        return self._tables[statistic]


class TextAudit:
    name = NAME

    def __init__(self, reference: Reference):
        self.reference = reference
        self._statistics = reference.statistics()
        self._keys = [key for key, _, _ in self._statistics]
        self._questions = [_Question(q, answers) for q, answers in reference.run.texts().items()]
        self._index = {q.name: q for q in self._questions}
        rng = np.random.default_rng(reference.seed_for(NAME))
        for _ in range(REPS):
            for q in self._questions:
                order = rng.permutation(len(q.answers))
                q.first.append(order[:q.half])
                q.second.append(order[q.half:])
        self._after_halves = copy.deepcopy(rng.bit_generator.state)
        self._honest_texts = {id(run): run.texts() for run in reference.honest}
        self.usable = self.can_use(reference)
        self._moments: OrderedDict = OrderedDict()

    @staticmethod
    def can_use(reference: Reference) -> bool:
        """True when the reference holds something this mechanism can compare with."""
        return bool(reference.statistics()) and bool(reference.run.answers)

    # the halves ---------------------------------------------------------------------------
    def half(self, rep: int, question: str) -> list[str]:
        q = self._index[question]
        return [q.answers[i] for i in q.first[rep]]

    # statistics ---------------------------------------------------------------------------
    def statistics(self, cand: dict[str, list[str]], reps: Sequence[int] | None = None) -> dict[str, np.ndarray]:
        """Every statistic against every half asked for. NaN where no question could be compared."""
        reps = np.arange(REPS) if reps is None else np.asarray(reps)
        out = {}
        for key, test, statistic in self._statistics:
            values = [
                q.table(statistic).compare(cand[q.name], reps)
                for q in self._questions
                if q.name.startswith(test + "-") and len(cand.get(q.name, ())) >= MIN_ANSWERS and q.half >= MIN_HALF
            ]
            out[key] = np.mean(values, axis=0) if values else np.full(len(reps), np.nan)
        return out

    # baselines ----------------------------------------------------------------------------
    def honest_left(self, exclude: str | None = None) -> int:
        return sum(1 for run in self.reference.honest if run.digest != exclude)

    def _honest_rows(self, profile: dict[str, int], exclude: str | None) -> tuple[dict[str, np.ndarray], int]:
        """Each honest run, cut to the same answers per question, against every half."""
        rows: dict[str, list] = {key: [] for key in self._keys}
        runs = [run for run in self.reference.honest if run.digest != exclude]
        for run in runs:
            mine = self._honest_texts[id(run)]
            cut = {q: mine[q][:k] for q, k in profile.items() if q in mine}
            for key, values in self.statistics(cut).items():
                rows[key].append(values)
        return {key: np.concatenate(v) if v else np.array([]) for key, v in rows.items()}, len(runs)

    def _halves_rows(self, profile: dict[str, int]) -> tuple[dict[str, np.ndarray], int]:
        """Pseudo-audits drawn from the second half of each split, scored against the first."""
        rng = np.random.default_rng()
        rng.bit_generator.state = copy.deepcopy(self._after_halves)
        rows: dict[str, list] = {key: [] for key in self._keys}
        for i in range(PSEUDO_AUDITS):
            rep = i % REPS
            drawn = {}
            for q in self._questions:
                k = profile.get(q.name, 0)
                if k <= 0:
                    continue
                pool = q.second[rep]
                drawn[q.name] = [q.answers[pool[j]] for j in rng.choice(len(pool), min(k, len(pool)), replace=False)]
            for key, values in self.statistics(drawn, reps=[rep]).items():
                rows[key].append(values[0])
        return {key: np.array(v) for key, v in rows.items()}, PSEUDO_AUDITS

    def moments(self, kind: str, profile: dict[str, int], exclude: str | None = None):
        """Mean and spread of each statistic over honest samples with the given answers per question."""
        token = (kind, exclude if kind == "honest" else None, tuple(profile.get(q.name, 0) for q in self._questions))
        if token in self._moments:
            self._moments.move_to_end(token)
            return self._moments[token]
        rows, count = self._honest_rows(profile, exclude) if kind == "honest" else self._halves_rows(profile)
        mean, spread = {}, {}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            for key, values in rows.items():
                finite = values[np.isfinite(values)]
                mean[key] = float(finite.mean()) if finite.size else math.nan
                spread[key] = float(finite.std(ddof=1)) if finite.size > 1 else math.nan
        self._moments[token] = (mean, spread, count)
        if len(self._moments) > 512:
            self._moments.popitem(last=False)
        return self._moments[token]

    # scoring ------------------------------------------------------------------------------
    def score(self, cand: dict[str, list[str]], baseline: str | None = None, exclude: str | None = None,
              answers: int | None = None, profile: dict[str, int] | None = None) -> Reading:
        """Scores answers grouped by question.

        baseline "honest" uses the reference's honest runs, "halves" uses pseudo-audits drawn
        from the reference itself, and None picks honest when two or more honest runs remain.
        `exclude` is the digest of a session's own answers. An honest run with that digest
        is the session itself, so it is left out of the baseline. `profile` fixes the answers per question the baseline
        draws, and defaults to what the session has.
        """
        cand = {q: list(v) for q, v in cand.items() if q in self._index}
        total = answers if answers is not None else sum(len(v) for v in cand.values())
        kind = baseline or ("honest" if self.honest_left(exclude) >= 2 else "halves")
        found = self.statistics(cand)
        compared = sum(1 for q, v in cand.items() if len(v) >= MIN_ANSWERS and self._index[q].half >= MIN_HALF)
        detail = {"baseline": kind, "questions": compared}
        if not any(np.isfinite(v).all() for v in found.values()):
            return Reading(NAME, NOT_ENOUGH, None, "z", MARK, total, detail)
        mean, spread, count = self.moments(kind, profile or {q: len(v) for q, v in cand.items()}, exclude)
        detail["baseline_runs"] = count
        z = {
            key: (found[key] - mean[key]) / spread[key]
            for key in self._keys
            if np.isfinite(found[key]).all() and math.isfinite(mean[key]) and math.isfinite(spread[key]) and spread[key] > 0
        }
        if not z:
            return Reading(NAME, NOT_ENOUGH, None, "z", MARK, total, detail)
        combined = sum(z.values()) / math.sqrt(len(z))
        value = float(np.median(combined))
        detail.update({
            "z": {key: float(np.median(v)) for key, v in z.items()},
            "band": (float(combined.min()), float(combined.max())),
            "statistics": {key: float(np.median(found[key])) for key in z},
            "strict": value > STRICT,
        })
        return Reading(NAME, DIFFERS if value > MARK else MATCH, value, "z", MARK, total, detail)

    def new_state(self, exclude: str | None = None, baseline: str | None = None, window: int | None = None) -> "TextAuditState":
        return TextAuditState(self, exclude, baseline, window)


class TextAuditState:
    """Collects a session's answers as they arrive and scores them on demand."""

    def __init__(self, audit: TextAudit, exclude: str | None = None, baseline: str | None = None, window: int | None = None):
        self._audit, self._exclude, self._baseline, self._window = audit, exclude, baseline, window
        self._answers: list[tuple[str, str]] = []

    def add(self, turn) -> None:
        if turn.ok and turn.question:
            self._answers.append((turn.question, turn.answer or ""))

    def result(self) -> Reading:
        kept = self._answers[-self._window:] if self._window else self._answers
        cand: dict[str, list[str]] = {}
        for question, text in kept:
            cand.setdefault(question, []).append(text)
        return self._audit.score(cand, baseline=self._baseline, exclude=self._exclude, answers=len(kept))
