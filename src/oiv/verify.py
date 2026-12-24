"""Judges one set of answers against one reference.

Each method measures the answers against what the reference holds and has a mark of its
own, the line its value is held against. The marks come from the reference's own honest
answers, so nothing but the reference and the answers is needed.

The answers differ when any method that could run says so. They match when at least one
could run and none of them differs. Otherwise nothing can be told.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field, replace
from statistics import median
from typing import Callable, Iterable

from oiv.mechanisms.base import DIFFERS, MATCH, NOT_ENOUGH, Reading
from oiv.mechanisms.first_token import FACTOR, FirstToken
from oiv.mechanisms.samples import SmallFirstToken, SmallTextAudit
from oiv.mechanisms.stats import one_word
from oiv.mechanisms.text_audit import MARK, TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.redact import redact
from oiv.references.model import Answer, Reference

CANNOT, UNCLEAR = "cannot", "unclear"
BUILDERS = {"token-count": TokenCount, "first-token": FirstToken, "text-audit": TextAudit}
METHODS = tuple(BUILDERS)
# For a few answers, or a reference that holds few, these take the place of the methods of the same name.
SMALL = {"first-token": SmallFirstToken, "text-audit": SmallTextAudit}
MANY_ANSWERS, MANY_HELD = 10, 30  # to one question, in a session and in a reference
# The line for each method. Questions that may differ, times the largest honest distance, and the combined z-score.
DEFAULT_MARKS = {"token-count": 0, "first-token": float(FACTOR), "text-audit": MARK}
STEPS = 40
WORDS = 8  # words shown side by side for one question
TOKENS = 5
SAMPLES = 3

REFERENCE_LACKS = {"token-count": "The reference holds no token counts.", "first-token": "The reference holds no token probabilities.",
                    "text-audit": "The reference holds no answers this can compare."}
_ANSWERS_LACK = {"token-count": "The host reported no token counts.", "first-token": "The host reported no token probabilities.",
                 "text-audit": "There are no answers to compare."}
_NEEDS_MORE = {"token-count": "It needs one answer with a token count.",
               "first-token": "It needs two answers to the same question, both with token probabilities.",
               "text-audit": "It needs at least two answers to the same question."}
NO_QUESTION = "The reference holds none of these questions."


@dataclass(frozen=True)
class Part:
    """What one method found. `value` is held against `mark`, both in `unit`."""
    method: str
    outcome: str  # "match", "differs", "not-enough" while too little can be compared, "cannot" when it never could
    value: float | None = None
    mark: float | None = None
    unit: str = ""
    answers: int = 0
    detail: dict = field(default_factory=dict)
    why: str = ""  # what is missing, when nothing could be measured


@dataclass(frozen=True)
class Result:
    outcome: str  # "match", "differs" or "unclear"
    parts: tuple[Part, ...]
    answers: int  # how many of the answers were read so far
    total: int
    done: bool = True


@dataclass
class Turn:
    """An answer of a reference run in the shape a session's answers have."""
    question: str
    answer: str
    prompt_tokens: int | None
    first_token: dict[str, float] | None
    ok: bool = True


def as_turns(answers: Iterable[Answer]) -> list[Turn]:
    return [Turn(a.question, a.text, a.prompt_tokens, a.first_token) for a in answers]


def outcome_of(parts: Iterable[Part]) -> str:
    found = {part.outcome for part in parts}
    return DIFFERS if DIFFERS in found else MATCH if MATCH in found else UNCLEAR


def held(part: Part, marks: dict[str, float]) -> Part:
    """The same measurement held against other marks. One that measured nothing stays as it is."""
    if part.value is None:
        return part
    mark = marks.get(part.method, DEFAULT_MARKS[part.method])
    if part.method == "first-token":
        mark = mark * part.detail["largest_baseline"]
    return replace(part, mark=mark, outcome=DIFFERS if part.value > mark else MATCH)


def _known(methods: Iterable[str]) -> list[str]:
    methods = list(methods)
    for method in methods:
        if method not in BUILDERS:
            raise ValueError(f"there is no method named {method!r}. Methods are {', '.join(METHODS)}")
    return [method for method in METHODS if method in methods]


class Judge:
    """One reference with its methods made ready, which takes a moment for a large one, so it is worth keeping."""

    def __init__(self, reference: Reference, marks: dict[str, float] | None = None):
        _known(marks or {})
        self.reference = reference
        self.marks = {**DEFAULT_MARKS, **(marks or {})}
        self._built: dict[tuple, object] = {}
        held = reference.run.texts()
        self._questions, self._holds = set(held), median(map(len, held.values())) if held else 0

    def _method(self, name: str, small: bool = False):
        small = small and name in SMALL and SMALL[name].can_use(self.reference)
        if (name, small) not in self._built:
            self._built[name, small] = (SMALL if small else BUILDERS)[name](self.reference)
        return self._built[name, small]

    def _few(self, turns: list) -> bool:
        """True when a session or the reference holds too few answers to a question for the yardsticks that need many."""
        counts = Counter(turn.question for turn in turns if turn.ok and turn.question in self._questions)
        return self._holds < MANY_HELD or (bool(counts) and median(counts.values()) < MANY_ANSWERS)

    def make_ready(self, methods: Iterable[str] = METHODS) -> None:
        for name in _known(methods):
            if not self.usable()[name]:
                self._method(name)

    def usable(self) -> dict[str, str]:
        """For each method, why this reference cannot be used for it, or nothing when it can."""
        return {name: "" if builder.can_use(self.reference) else REFERENCE_LACKS[name] for name, builder in BUILDERS.items()}

    def _cannot(self, method: str, turns: list) -> str:
        """Why a method could never run on these answers, or nothing when it could."""
        if self.usable()[method]:
            return self.usable()[method]
        answered = [turn for turn in turns if turn.ok and turn.question]
        if answered and not any(turn.question in self._questions for turn in answered):
            return NO_QUESTION
        has = {"token-count": lambda t: t.prompt_tokens is not None, "first-token": lambda t: t.first_token is not None,
               "text-audit": lambda t: True}[method]
        return "" if any(has(turn) for turn in answered) else _ANSWERS_LACK[method]

    def _part(self, reading: Reading) -> Part:
        """A method's reading, held against the mark that was chosen for it."""
        method = reading.mechanism
        if reading.outcome == NOT_ENOUGH or reading.value is None:
            return Part(method, NOT_ENOUGH, None, None, reading.unit, reading.answers, reading.detail, reading.detail.get("needs", _NEEDS_MORE[method]))
        return held(Part(method, MATCH, reading.value, None, reading.unit, reading.answers, reading.detail), self.marks)

    def judge(self, turns: Iterable, methods: Iterable[str] = METHODS, exclude: str | None = None,
              told: Callable[[Result], None] | None = None, steps: int = STEPS) -> Result:
        """Judges answers in the order they arrived.

        `exclude` is the digest of the answers themselves, so that an honest run of the
        reference is never held against itself. `told` hears what was found so far, at most
        `steps` times, the last time with the result that is returned.
        """
        turns, chosen = list(turns), _known(methods)
        cannot, few = {method: self._cannot(method, turns) for method in chosen}, self._few(turns)
        states = {method: self._method(method, few).new_state(exclude=exclude) for method in chosen if not cannot[method]}

        def found(count: int, done: bool) -> Result:
            parts = tuple(self._part(states[method].result()) if method in states else Part(method, CANNOT, why=cannot[method])
                          for method in chosen)
            return Result(outcome_of(parts), parts, count, len(turns), done)

        stops = {math.ceil(len(turns) * step / steps) for step in range(1, steps + 1)} if told else set()
        result = None
        for count, turn in enumerate(turns, start=1):
            for state in states.values():
                state.add(turn)
            if count in stops or count == len(turns):
                result = found(count, count == len(turns))
                if told:
                    told(result)
        if result is None:
            result = found(0, True)
            if told:
                told(result)
        return result

    # one question, for a reader who wants to see for themselves ------------------------------
    def beside(self, question: str, turns: Iterable) -> dict | None:
        """What the reference holds for one question beside what a host gave, or None for a question it does not hold."""
        if question not in self._questions:
            return None
        ours = [a for a in self.reference.run.answers if a.question == question]
        theirs = [t for t in turns if t.ok and t.question == question]
        said = [redact(a.text) for a in ours], [redact(t.answer or "") for t in theirs]  # masked here, since words are changed to small letters
        spec = self.reference.tests.get(question.split("-")[0], {})
        side = {
            "tokens": {"reference": _usual(a.prompt_tokens for a in ours), "host": _usual(t.prompt_tokens for t in theirs)},
            "answers": {"reference": len(ours), "host": len(theirs)},
            "first": _first_tokens([a.first_token for a in ours if a.first_token], [t.first_token for t in theirs if t.first_token]),
            "words": [], "rest": {"reference": 0.0, "host": 0.0}, "texts": {"reference": [], "host": []},
        }
        if "one-word" in spec.get("statistics", []):
            side["words"], side["rest"] = _words(*said)
        else:
            side["texts"] = {"reference": _samples(said[0]), "host": _samples(said[1])}
        return side


def _usual(counts) -> int | None:
    counts = [c for c in counts if c is not None]
    return Counter(counts).most_common(1)[0][0] if counts else None


def _samples(texts: list[str]) -> list[str]:
    """A few different answers, the first ones that came."""
    return list(dict.fromkeys(texts))[:SAMPLES]


def _words(ours: list[str], theirs: list[str]) -> tuple[list[dict], dict]:
    """The share of the answers each word got, words the reference uses most first."""
    mine, other = Counter(map(one_word, ours)), Counter(map(one_word, theirs))
    share = lambda tally, word: tally[word] / sum(tally.values()) if tally else 0.0
    order = sorted(set(mine) | set(other), key=lambda w: (-max(share(mine, w), share(other, w)), w))
    rows = [{"word": w, "reference": share(mine, w), "host": share(other, w)} for w in order]
    rest = {side: sum(row[side] for row in rows[WORDS:]) for side in ("reference", "host")}
    return sorted(rows[:WORDS], key=lambda row: (-row["reference"], -row["host"])), rest


def _first_tokens(ours: list[dict], theirs: list[dict]) -> list[dict]:
    """The probability each side gives a first token, as the median over its requests."""
    def middle(requests: list[dict], token: str) -> float | None:
        listed = [r[token] for r in requests if isinstance(r.get(token), (int, float)) and math.isfinite(r[token])]
        return math.exp(min(median(listed), 0.0)) if len(listed) >= max(1, len(requests) / 2) else None

    if not ours or not theirs:
        return []
    tokens = {token for request in [*ours, *theirs] for token in request}
    rows = [{"token": t, "reference": middle(ours, t), "host": middle(theirs, t)} for t in tokens]
    rows = [row for row in rows if row["reference"] is not None or row["host"] is not None]
    rows.sort(key=lambda row: (-max(row["reference"] or 0, row["host"] or 0), row["token"]))
    return sorted(rows[:TOKENS], key=lambda row: (-(row["reference"] or 0), -(row["host"] or 0)))
