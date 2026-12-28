"""Evidence that gathers answer by answer on one scale, and stops when it is enough.

Two things can be true of a host. It serves what the reference's source serves, or it gives
an unusual answer a fixed share of the time. Each answer is placed among the reference's own
answers to the same question, and its place moves a pointer. The pointer is measured in
points. Ten points are odds of ten to one, twenty are odds of a hundred to one, and points
add. The reading stops at the first of two lines, which were fixed before any answer was
read.

Only what a host wrote moves the pointer. What a host reports about itself, such as token
counts and token probabilities, is told beside it and never moves it.

spec/evidence.md says how a place becomes points, why an honest host seldom reaches the
lower line, and what each outcome may be taken to say.
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from statistics import median
from typing import Iterable

import numpy as np

from oiv.mechanisms.base import DIFFERS, MATCH
from oiv.mechanisms.stats import one_word
from oiv.references.model import Reference, Run

LINE = 20.0  # points to either line
LINES = (10.0, 40.0)  # the nearest and the farthest line somebody can set
SHARE = 0.3  # of the answers of a host that differs, how many are unusual. The scale is held against such a host
SHAPE = 0.35  # how low the unusual ones lie. Their place p among the reference's answers has the density SHAPE * p ** (SHAPE - 1)
QUESTION_CAP = 6.0  # points that one question can add toward "differs"
HOST_PART = 4  # a question is read while the reference holds this many times the answers the host gave to it
SETUP_LEAST = 30  # answers to a question, in the median, that an honest run needs to get a scale of its own
WIDTH = 50  # characters of a longer answer that are compared
ELSEWHERE = "honest-elsewhere"  # the kind of a known change that is honest, the real model on other serving software
FAILED, UNKNOWN, OTHER_SETTINGS, ENOUGH, AFTER = ("failed", "a question the reference does not hold", "asked with other settings",
                                                 "enough of this question", "after the stop")
COMPARED = ("temperature", "max_tokens")  # the settings an answer has to share with the reference's answers


@dataclass(frozen=True)
class Rule:
    """What is fixed before the first answer is read."""
    line: float = LINE
    share: float = SHARE
    shape: float = SHAPE
    question_cap: float = QUESTION_CAP

    def __post_init__(self):
        if not (self.line > 0 and 0 < self.share < 1 and 0 < self.shape < 1 and self.question_cap > 0):
            raise ValueError("The line and the cap must exceed 0. The share and the shape must fall between 0 and 1.")

    def points(self, place: float) -> float:
        """What an answer at this place adds. A place is above 0 and at most 1, and the least usual answers have the lowest.
        Positive points are toward "matches"."""
        place = min(1.0, max(place, 1e-12))
        return -10 * math.log10((1 - self.share) + self.share * self.shape * place ** (self.shape - 1))

    @property
    def even(self) -> float:
        """The place that adds nothing. An answer under it moves the pointer down, and one over it moves the pointer up."""
        return self.shape ** (1 / (1 - self.shape))

    @property
    def gain(self) -> float:
        """What an answer adds on average while places spread evenly, as they do for a host that serves what the reference holds."""
        return _gain(self.share, self.shape)


@lru_cache(maxsize=16)
def _gain(share: float, shape: float) -> float:
    rule = Rule(share=share, shape=shape)
    return math.fsum(rule.points((n + 0.5) / 20_000) for n in range(20_000)) / 20_000


def room(held: int) -> int:
    """How many answers of one host to a question can be read, by how many a reference holds to it."""
    return max(1, held // HOST_PART) if held else 0


def otherwise(turn, tests: dict) -> bool:
    """True when an answer was asked for with a setting that changes what comes back and that the reference's test has otherwise."""
    asked, held = getattr(turn, "settings", None) or {}, tests.get((turn.question or "").split("-")[0]) or {}
    return any(asked.get(name) is not None and held.get(name) is not None and asked[name] != held[name] for name in COMPARED)


def readable(turns: Iterable, held: dict[str, int], tests: dict) -> int:
    """How many of these answers a reading could take, by how many a reference holds to each question. It looks at no answer.
    An honest run that holds more answers to a question than the reference's own run could take a few more."""
    given = Counter(turn.question for turn in turns if turn.ok and turn.answer is not None and turn.question in held and not otherwise(turn, tests))
    return sum(min(count, room(held[question])) for question, count in given.items())


def drawn(seed: str, question: str, number: int) -> float:
    """A number above 0 and at most 1 that the seed fixes for one answer. It places an answer among its equals."""
    digest = hashlib.sha256(f"{seed}\n{question}\n{number}".encode("utf-8", "surrogatepass")).digest()
    return (int.from_bytes(digest[:8], "big") + 1) / 2 ** 64


def in_turn(turns: Iterable) -> list:
    """The first answer to each question, then the second to each, and so on. The order is fixed before anything is read."""
    by_question: dict[str, list] = {}
    for turn in turns:
        by_question.setdefault(turn.question or "", []).append(turn)
    deepest = max(map(len, by_question.values()), default=0)
    return [mine[depth] for depth in range(deepest) for mine in by_question.values() if depth < len(mine)]


def stop_at(trail: list[float], line: float) -> tuple[str | None, int, float]:
    """Where a reading would have stopped at a nearer line. The outcome, how many answers it took and where the pointer stood."""
    for count, position in enumerate(trail, start=1):
        if abs(position) >= line:
            return (MATCH if position > 0 else DIFFERS), count, position
    return None, len(trail), trail[-1] if trail else 0.0


def wants_a_word(tests: dict, question: str) -> bool:
    """True for a question whose answers are compared by their first word."""
    return "one-word" in (tests.get(question.split("-")[0]) or {}).get("statistics", [])


class Words:
    """The answers to a question that wants one word. An answer is as usual as its word is common among them."""

    def __init__(self, held: list[str]):
        self._counts, self.size = Counter(map(one_word, held)), len(held)

    def add(self, text: str) -> tuple[float, float]:
        """Takes one more answer. Says between which two shares of all answers it lies, counted from the least usual."""
        word = one_word(text)
        self._counts[word] += 1
        self.size += 1
        mine = self._counts[word]
        below = sum(count for count in self._counts.values() if count < mine)
        equal = sum(count for count in self._counts.values() if count == mine)
        return below / self.size, (below + equal) / self.size


class Texts:
    """The answers to a question that wants more than a word. An answer is as usual as it is alike to the others, place by place."""

    def __init__(self, held: list[str]):
        self._rows = np.zeros((0, WIDTH), dtype=np.int32)
        self._alike = np.zeros(0)  # for each answer, at how many places it holds what another one holds, over all others
        for text in held:
            self._put(text)

    @property
    def size(self) -> int:
        return len(self._alike)

    @property
    def usual(self) -> int:
        """Which of the answers is the most alike to the others, counted from 0 in the order they came."""
        return int(np.argmax(self._alike))

    def _put(self, text: str) -> float:
        row = np.zeros(WIDTH, dtype=np.int32)
        cut = text.lstrip()[:WIDTH]
        if cut:
            row[:len(cut)] = np.frombuffer(cut.encode("utf-32-le", "surrogatepass"), dtype=np.int32)
        same = (self._rows == row).sum(1).astype(float)
        self._alike = np.append(self._alike + same, same.sum())
        self._rows = np.vstack([self._rows, row])
        return float(same.sum())

    def add(self, text: str) -> tuple[float, float]:
        mine = self._put(text)
        below = int((self._alike < mine - 1e-9).sum())
        equal = int((np.abs(self._alike - mine) <= 1e-9).sum())
        return below / self.size, (below + equal) / self.size


class Scale:
    """The pointer against one honest setup."""

    def __init__(self, name: str, run: Run, tests: dict, rule: Rule):
        self.name, self._tests, self._rule = name, tests, rule
        self._held: dict[str, list[str]] = run.texts()
        self._bags: dict[str, Words | Texts] = {}
        self._given: Counter = Counter()
        self.by_question: dict[str, float] = {}  # what each question gathered, before its cap

    def holds(self, question: str) -> int:
        return len(self._held.get(question, ()))

    def room(self, question: str) -> bool:
        """True while one more answer of the host to this question can be read."""
        return self._given[question] < room(self.holds(question))

    def add(self, question: str, text: str, draw: float) -> tuple[float, float, float]:
        """Takes one answer. Says between which two shares of the answers it lies, and the place it got between them."""
        if question not in self._bags:
            self._bags[question] = (Words if wants_a_word(self._tests, question) else Texts)(self._held[question])
        low, high = self._bags[question].add(text)
        self._given[question] += 1
        place = low + draw * (high - low)
        self.by_question[question] = self.by_question.get(question, 0.0) + self._rule.points(place)
        return low, high, place

    @property
    def position(self) -> float:
        return sum(max(points, -self._rule.question_cap) for points in self.by_question.values())


def setups(reference: Reference, exclude: str | None = None) -> list[Run]:
    """The honest runs of a reference that hold enough answers to be a scale of their own. A run with the digest `exclude` is left out."""
    elsewhere = [run for run in reference.altered if run.name.partition("--")[0] == ELSEWHERE]
    enough = lambda run: bool(run.answers) and median(Counter(a.question for a in run.answers).values()) >= SETUP_LEAST
    return [run for run in (*reference.honest, *elsewhere) if enough(run) and run.digest != exclude]


class Evidence:
    """One reading. It takes answers one at a time until the pointer is at a line.

    A reference can hold honest runs on other setups. Each of them that holds enough answers is a
    scale of its own, and the pointer is the scale that explains the answers best. So a host
    differs only when it differs from every honest setup the reference holds.
    """

    def __init__(self, reference: Reference, rule: Rule | None = None, seed: str = "", exclude: str | None = None):
        self.rule, self.seed, self._tests = rule or Rule(), seed, reference.tests
        self.scales = [Scale("reference", reference.run, reference.tests, self.rule)]
        self.scales += [Scale(run.name, run, reference.tests, self.rule) for run in setups(reference, exclude)]
        self.trail: list[float] = []
        self.placed: dict[str, tuple[float, float, float]] = {}  # where the last answer lies on each scale that had room for it
        self.passed: Counter = Counter()
        self.outcome: str | None = None
        self.questions: set[str] = set()
        self._given: Counter = Counter()

    @property
    def read(self) -> int:
        return len(self.trail)

    @property
    def position(self) -> float:
        return self.trail[-1] if self.trail else 0.0

    @property
    def leading(self) -> str:
        """The setup the pointer stands for."""
        return max(self.scales, key=lambda scale: scale.position).name

    @property
    def by_question(self) -> dict[str, float]:
        return next(scale for scale in self.scales if scale.name == self.leading).by_question

    def _why_not(self, turn) -> str:
        """Why an answer is passed over, or nothing when it is read."""
        if self.outcome is not None:
            return AFTER
        if not turn.ok or turn.answer is None:
            return FAILED
        question = turn.question or ""
        if not any(scale.holds(question) for scale in self.scales):
            return UNKNOWN
        if otherwise(turn, self._tests):
            return OTHER_SETTINGS
        return "" if any(scale.room(question) for scale in self.scales) else ENOUGH

    def add(self, turn) -> bool:
        """Takes one answer. True when it was read, False when it was passed over, and `passed` counts why."""
        why = self._why_not(turn)
        if why:
            self.passed[why] += 1
            return False
        question = turn.question or ""
        draw = drawn(self.seed, question, self._given[question])
        self._given[question] += 1
        self.questions.add(question)
        self.placed = {scale.name: scale.add(question, turn.answer, draw) for scale in self.scales if scale.room(question)}
        position = max(scale.position for scale in self.scales)
        self.trail.append(position)
        if abs(position) >= self.rule.line:
            self.outcome = MATCH if position > 0 else DIFFERS
        return True

    def summary(self) -> dict:
        """What a report keeps of a reading. It holds no question and no answer."""
        return {"rule": asdict(self.rule), "seed": self.seed, "outcome": self.outcome, "position": round(self.position, 2), "read": self.read,
                "questions": len(self.questions), "trail": list(self.trail), "leading": self.leading,
                "setups": [scale.name for scale in self.scales], "passed": dict(self.passed)}
