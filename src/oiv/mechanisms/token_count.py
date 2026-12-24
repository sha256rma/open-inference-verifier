"""Prompt token count.

A host reports how many tokens it counted in each prompt. The same model with the same
chat template counts the same number for the same prompt, so a different count on a
known prompt shows the prompt was tokenized or wrapped differently.
"""
from __future__ import annotations

from collections import Counter

from oiv.mechanisms.base import DIFFERS, MATCH, NOT_ENOUGH, Reading
from oiv.references.model import Reference

NAME = "token-count"
EXAMPLES = 3


class TokenCount:
    name = NAME

    def __init__(self, reference: Reference):
        self.reference = reference
        self._expected = reference.prompt_tokens()
        self.usable = self.can_use(reference)

    @staticmethod
    def can_use(reference: Reference) -> bool:
        """True when the reference holds something this mechanism can compare with."""
        return any(answer.prompt_tokens is not None for answer in reference.run.answers)

    def score(self, counts: dict[str, list[int]], latest: tuple[str, int] | None = None) -> Reading:
        """Compares the count a host reported most often for each question with the reference's."""
        compared, differing, variants, total = 0, {}, 0, 0
        offsets: Counter = Counter()
        for question, reported in counts.items():
            expected = self._expected.get(question)
            reported = [c for c in reported if c is not None]
            if expected is None or not reported:
                continue
            compared += 1
            total += len(reported)
            tally = Counter(reported)
            variants += 1 if len(tally) > 1 else 0
            usual = tally.most_common(1)[0][0]
            if usual != expected:
                differing[question] = [expected, usual]
                offsets[str(usual - expected)] += 1
        if not compared:
            return Reading(NAME, NOT_ENOUGH, None, "questions", 0, 0, {"compared": 0})
        detail = {
            "compared": compared, "examples": dict(list(differing.items())[:EXAMPLES]),
            "offsets": dict(offsets), "variants": variants,
        }
        if latest and latest[0] in self._expected:
            detail["latest"] = {"question": latest[0], "expected": self._expected[latest[0]], "reported": latest[1]}
        return Reading(NAME, DIFFERS if differing else MATCH, len(differing), "questions", 0, total, detail)

    def new_state(self, window: int | None = None, **_) -> "TokenCountState":
        return TokenCountState(self, window)


class TokenCountState:
    def __init__(self, mechanism: TokenCount, window: int | None = None):
        self._mechanism, self._window = mechanism, window
        self._seen: list[tuple[str, int]] = []

    def add(self, turn) -> None:
        if turn.ok and turn.question and turn.prompt_tokens is not None:
            self._seen.append((turn.question, turn.prompt_tokens))

    def result(self) -> Reading:
        kept = self._seen[-self._window:] if self._window else self._seen
        counts: dict[str, list[int]] = {}
        for question, count in kept:
            counts.setdefault(question, []).append(count)
        return self._mechanism.score(counts, kept[-1] if kept else None)
