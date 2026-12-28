"""Judges one set of answers against one reference.

The answers are read one at a time by the scale of evidence.py, which stops as soon as the
evidence is enough. The scale alone says that answers match or differ.

Two more methods compare what a host reports about itself, its token counts and its token
probabilities, with what the reference holds. They are notes beside the scale. A host can
report any number it likes, so a note never counts toward a match, and what a note finds
takes no part in the outcome.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field, replace
from statistics import median
from typing import Callable, Iterable

from oiv.evidence import LINE, LINES, Evidence, Rule, in_turn, stop_at
from oiv.mechanisms.base import DIFFERS, MATCH, NOT_ENOUGH, Reading
from oiv.mechanisms.first_token import FACTOR, FirstToken
from oiv.mechanisms.samples import SmallFirstToken
from oiv.mechanisms.stats import one_word
from oiv.mechanisms.token_count import TokenCount
from oiv.redact import redact
from oiv.references.model import Answer, Reference

CANNOT, UNCLEAR = "cannot", "unclear"
SAME, OTHER = "same", "other"  # what a note found. Neither is an outcome
SCALE = "text-audit"  # the method that reads the answers themselves, and the only one that moves the pointer
BUILDERS = {"token-count": TokenCount, "first-token": FirstToken}  # the notes
NOTES = tuple(BUILDERS)
METHODS = (*NOTES, SCALE)
DECIDES = (SCALE, "proof")  # the methods whose finding is an outcome
# For a few answers, or a reference that holds few, this takes the place of the method of the same name.
SMALL = {"first-token": SmallFirstToken}
MANY_ANSWERS, MANY_HELD = 10, 30  # to one question, in a session and in a reference
# The line for each method. Questions that may differ, times the largest honest distance, and the points to either line of the scale.
DEFAULT_MARKS = {"token-count": 0, "first-token": float(FACTOR), SCALE: LINE}
WORDS = 8  # words shown side by side for one question
TOKENS = 5
SAMPLES = 3

REFERENCE_LACKS = {"token-count": "The reference holds no token counts.", "first-token": "The reference holds no token probabilities.",
                    SCALE: "The reference holds no responses this can compare."}
_ANSWERS_LACK = {"token-count": "The host reported no token counts.", "first-token": "The host reported no token probabilities.",
                 SCALE: "OIV has no responses to compare."}
_NEEDS_MORE = {"token-count": "It needs one response with a token count.",
               "first-token": "It needs two responses to the same prompt, both with token probabilities."}
NO_QUESTION = "The reference holds none of these prompts."
RAN_OUT = "The responses ran out before the evidence was enough."
NONE_READ = "OIV could compare none of these responses."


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


def came(turns: Iterable) -> int:
    """How many answers there are. A prompt that failed brought none."""
    return sum(1 for turn in turns if getattr(turn, "ok", True))


def outcome_of(parts: Iterable[Part]) -> str:
    """What several findings say together. Notes are passed over.

    Each scale is held against one honest source of the model. Answers that match one of them match,
    and they differ only when they differ from every one that could be read.
    """
    found = [part.outcome for part in parts if part.method in DECIDES and part.outcome != CANNOT]
    return MATCH if MATCH in found else DIFFERS if found and set(found) == {DIFFERS} else UNCLEAR


def line_of(marks: dict | None) -> float:
    """The line somebody set for the scale, or the usual one. A number that is no line of this scale is passed over."""
    line = (marks or {}).get(SCALE)
    usable = isinstance(line, (int, float)) and not isinstance(line, bool) and LINES[0] <= line <= LINES[1]
    return float(line) if usable else LINE


def held(part: Part, marks: dict[str, float], line: float | None = None) -> Part:
    """The same measurement held against other marks. One that measured nothing stays as it is.

    A reading of the scale can be held against a nearer line than the one it was read up to, since it
    keeps the way the pointer took. Against a farther one it stays as it was read. `line` takes the
    place of a line that somebody set, and can lie farther than anybody can set one.
    """
    if part.value is None:
        return part
    if part.method == SCALE:
        line = min(line or line_of(marks), float(part.mark))
        outcome, read, position = stop_at(part.detail["trail"], line)
        return replace(part, outcome=outcome or NOT_ENOUGH, value=position, mark=line, answers=read, why="" if outcome else part.why or RAN_OUT)
    mark = marks.get(part.method, DEFAULT_MARKS[part.method])
    if part.method == "first-token":
        mark = mark * part.detail["largest_baseline"]
    return replace(part, mark=mark, outcome=OTHER if part.value > mark else SAME)


def _known(methods: Iterable[str]) -> list[str]:
    methods = list(methods)
    for method in methods:
        if method not in METHODS:
            raise ValueError(f"there is no method named {method!r}. Methods are {', '.join(METHODS)}")
    return [method for method in METHODS if method in methods]


class Reader:
    """One reading of one set of answers. It takes them one at a time and says when it needs no more."""

    def __init__(self, judge: "Judge", methods: list[str], exclude: str | None, line: float, seed: str):
        self._judge, self._methods, self._exclude = judge, methods, exclude
        self._seen: list = []  # every answer that was looked at before the reading was over
        self.total = 0
        self.meter = None
        if SCALE in methods and not judge.usable()[SCALE]:
            self.meter = Evidence(judge.reference, Rule(line=line), seed, exclude)

    @property
    def over(self) -> bool:
        """True once the pointer is at a line. Answers that come after it are not read."""
        return self.meter is not None and self.meter.outcome is not None

    def add(self, turn) -> None:
        self.total += 1 if getattr(turn, "ok", True) else 0  # a prompt that failed brought no answer
        if self.over:
            return
        self._seen.append(turn)
        if self.meter is not None:
            self.meter.add(turn)

    def _scale(self) -> Part:
        meter, why = self.meter, self._judge.cannot(SCALE, self._seen)
        if meter is None or (why and not meter.read):
            return Part(SCALE, CANNOT, why=why or REFERENCE_LACKS[SCALE])
        detail = meter.summary()
        if not meter.read:
            return Part(SCALE, NOT_ENOUGH, None, meter.rule.line, "points", 0, detail, NONE_READ)
        return Part(SCALE, meter.outcome or NOT_ENOUGH, meter.position, meter.rule.line, "points", meter.read, detail, "" if meter.outcome else RAN_OUT)

    def _note(self, method: str) -> Part:
        """What a host reported about itself in the answers that were looked at, beside what the reference holds."""
        why = self._judge.cannot(method, self._seen)
        if why:
            return Part(method, CANNOT, why=why)
        state = self._judge.method(method, self._judge.few(self._seen)).new_state(exclude=self._exclude)
        for turn in self._seen:
            state.add(turn)
        reading: Reading = state.result()
        if reading.outcome == NOT_ENOUGH or reading.value is None:
            return Part(method, NOT_ENOUGH, None, None, reading.unit, reading.answers, reading.detail, reading.detail.get("needs", _NEEDS_MORE[method]))
        return held(Part(method, SAME, reading.value, None, reading.unit, reading.answers, reading.detail), self._judge.marks)

    def result(self, done: bool = True) -> Result:
        """What was found so far. The notes are worked out once the reading is over, since they read the same answers."""
        parts = []
        for method in self._methods:
            if method == SCALE:
                parts.append(self._scale())
            elif done or self.over:
                parts.append(self._note(method))
            else:
                parts.append(Part(method, NOT_ENOUGH, why="OIV tells it once the reading ends."))
        read = self.meter.read if self.meter is not None else len(self._seen)
        return Result(outcome_of(parts), tuple(parts), read, self.total, done or self.over)


class Judge:
    """One reference with its methods made ready, which takes a moment for a large one, so it is worth keeping."""

    def __init__(self, reference: Reference, marks: dict[str, float] | None = None):
        _known(marks or {})
        self.reference = reference
        self.marks = {**DEFAULT_MARKS, **(marks or {})}
        self._built: dict[tuple, object] = {}
        held = reference.run.texts()
        self._questions, self._holds = set(held), median(map(len, held.values())) if held else 0

    def method(self, name: str, small: bool = False):
        small = small and name in SMALL and SMALL[name].can_use(self.reference)
        if (name, small) not in self._built:
            self._built[name, small] = (SMALL if small else BUILDERS)[name](self.reference)
        return self._built[name, small]

    def few(self, turns: list) -> bool:
        """True when a session or the reference holds too few answers to a question for the yardsticks that need many."""
        counts = Counter(turn.question for turn in turns if turn.ok and turn.question in self._questions)
        return self._holds < MANY_HELD or (bool(counts) and median(counts.values()) < MANY_ANSWERS)

    def make_ready(self, methods: Iterable[str] = METHODS) -> None:
        for name in _known(methods):
            if name in BUILDERS and not self.usable()[name]:
                self.method(name)

    def usable(self) -> dict[str, str]:
        """For each method, why this reference cannot be used for it, or nothing when it can."""
        found = {name: "" if builder.can_use(self.reference) else REFERENCE_LACKS[name] for name, builder in BUILDERS.items()}
        return {**found, SCALE: "" if self.reference.run.answers else REFERENCE_LACKS[SCALE]}

    def cannot(self, method: str, turns: list) -> str:
        """Why a method could never run on these answers, or nothing when it could."""
        if self.usable()[method]:
            return self.usable()[method]
        answered = [turn for turn in turns if turn.ok and turn.question]
        if answered and not any(turn.question in self._questions for turn in answered):
            return NO_QUESTION
        has = {"token-count": lambda t: t.prompt_tokens is not None, "first-token": lambda t: t.first_token is not None,
               SCALE: lambda t: True}[method]
        return "" if any(has(turn) for turn in answered) else _ANSWERS_LACK[method]

    def reader(self, methods: Iterable[str] = METHODS, exclude: str | None = None, line: float = LINE, seed: str = "") -> Reader:
        """A reading that takes answers as they come. `exclude` is the digest of the answers themselves, so that an honest
        run of the reference is never held against itself. `seed` fixes how equal answers are placed."""
        return Reader(self, _known(methods), exclude, line, seed)

    def judge(self, turns: Iterable, methods: Iterable[str] = METHODS, exclude: str | None = None,
              told: Callable[[Result], None] | None = None, line: float = LINE, seed: str = "", in_order: bool = False) -> Result:
        """Judges answers that are all there already. They are read one to each question in turn, or in the order they
        stand in with `in_order`, and no further than the evidence needs. `told` hears what was found after every answer
        that was read, the last time with the result that is returned."""
        turns = list(turns)
        reader, there = self.reader(methods, exclude, line, seed), came(turns)
        reader.total = there
        for turn in in_turn(turns) if reader.meter is not None and not in_order else turns:
            if reader.over:
                break
            before = reader.meter.read if reader.meter is not None else 0
            reader.add(turn)
            reader.total = there
            if told and reader.meter is not None and reader.meter.read > before and not reader.over:
                told(reader.result(done=False))
        result = reader.result()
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
