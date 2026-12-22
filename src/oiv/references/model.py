"""What a reference is: answers from a trusted source, plus honest runs of the same source."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

KINDS = ("maker-api", "own-gpu")
STATISTIC_KEYS = {"one-word": "{test}", "hamming-full": "{test}", "hamming-50": "{test}.p50", "first-word": "{test}.fw"}


@dataclass(frozen=True)
class Answer:
    question: str
    text: str
    prompt_tokens: int | None = None
    first_token: dict[str, float] | None = None


@dataclass
class Run:
    """Answers in the order they arrived."""
    name: str
    answers: list[Answer]
    path: Path | None = None

    def texts(self, limit: int | None = None) -> dict[str, list[str]]:
        """Answer texts by question, questions in first-seen order, from the first `limit` answers."""
        out: dict[str, list[str]] = {}
        for answer in self.answers[:limit]:
            out.setdefault(answer.question, []).append(answer.text)
        return out


@dataclass
class Reference:
    id: str
    label: str
    kind: str
    model: str
    tests: dict[str, dict]
    run: Run
    honest: list[Run] = field(default_factory=list)
    same_service: list[str] = field(default_factory=list)
    seed: int = 0
    reasoning: bool = False
    source: dict = field(default_factory=dict)
    weights: str | None = None
    seeds: dict = field(default_factory=dict)

    def seed_for(self, mechanism: str) -> int:
        """The seed a mechanism splits the reference with. One can be set per mechanism."""
        return int(self.seeds.get(mechanism, self.seed))

    def statistics(self) -> list[tuple[str, str, str]]:
        """(key, test, statistic) for every statistic, tests in their declared order."""
        return [
            (STATISTIC_KEYS[statistic].format(test=test), test, statistic)
            for test, spec in self.tests.items() for statistic in spec.get("statistics", [])
        ]

    def prompt_tokens(self) -> dict[str, int]:
        """The prompt token count the reference reported most often, per question."""
        counts: dict[str, Counter] = {}
        for answer in self.run.answers:
            if answer.prompt_tokens is not None:
                counts.setdefault(answer.question, Counter())[answer.prompt_tokens] += 1
        return {q: c.most_common(1)[0][0] for q, c in counts.items()}
