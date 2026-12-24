"""What a reference is: answers from a trusted source, plus honest runs of the same source."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Iterable

KINDS = ("maker-api", "trusted-host", "own-gpu")
STATISTIC_KEYS = {"one-word": "{test}", "hamming-full": "{test}", "hamming-50": "{test}.p50", "first-word": "{test}.fw"}


def whole(text):
    """Text with any half of a two-part character replaced by the replacement character.

    A half on its own can be neither written to a file nor measured, and a host that cuts
    an answer short can leave one. Sessions are read the same way, so a run and a copy of
    it always hold the same text.
    """
    if not isinstance(text, str):
        return text
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return text


@dataclass(frozen=True)
class Answer:
    question: str
    text: str
    prompt_tokens: int | None = None
    first_token: dict[str, float] | None = None

    def __post_init__(self):
        object.__setattr__(self, "question", whole(self.question))
        object.__setattr__(self, "text", whole(self.text))


def answers_digest(pairs: Iterable[tuple]) -> str:
    """A fingerprint of a run, taken over its questions and answers in the order they arrived.

    Two files with the same digest hold the same run, wherever they sit and whatever else
    each line carries.
    """
    digest = hashlib.sha256()
    for question, text in pairs:
        digest.update(json.dumps([question, text]).encode("ascii") + b"\n")
    return digest.hexdigest()


@dataclass
class Run:
    """Answers in the order they arrived."""
    name: str
    answers: list[Answer]
    path: Path | None = None

    @cached_property
    def digest(self) -> str:
        """The run's fingerprint. A session with the same one is this run."""
        return answers_digest((answer.question, answer.text) for answer in self.answers)

    def texts(self, limit: int | None = None) -> dict[str, list[str]]:
        """Answer texts by question, questions in first-seen order, from the first `limit` answers."""
        out: dict[str, list[str]] = {}
        for answer in self.answers[:limit]:
            out.setdefault(answer.question, []).append(answer.text)
        return out


def change(run: Run) -> tuple[str, str]:
    """The kind of the known change an altered run was made with, and its name.

    Both come from the name of the run, so "4-bit--model-x" gives "4-bit" and "model-x".
    """
    kind, hyphens, name = run.name.partition("--")
    if not (kind and hyphens and name):
        raise ValueError(f"altered/{run.name}.jsonl has to be named by the kind of its change, two hyphens and a name, "
                         "as in 4-bit--model-x.jsonl")
    return kind, name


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
    altered: list[Run] = field(default_factory=list)  # runs of known changes of the model, which no mechanism reads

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
