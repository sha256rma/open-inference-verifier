"""What stands behind a reading that a report kept.

A report keeps the way the pointer took. It holds no prompt and no response. The same
responses, reference, rule and seed always give the same way, so a reading can be made once
more wherever the session still lies. Each step then has the response that made it.

When the second way is not the kept one, a response or the reference changed since, and
nothing is told. So a page never shows a response beside points that another one brought.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, fields
from typing import Iterable

from oiv.evidence import Evidence, Rule, Texts, setups, wants_a_word
from oiv.mechanisms.stats import one_word
from oiv.redact import redact
from oiv.references.model import Reference

COMMON = 4  # words of the reference that stand beside a response of one word
NEAR = 1e-6  # points by which two ways can lie apart and still be the same one, since two machines round differently
LARGEST = 1e9  # no pointer goes farther, so a larger number is none of this scale


@dataclass(frozen=True)
class Step:
    """One step of the pointer and the turn that made it. The last three say where its response lies among the
    reference's, from the least usual at 0 to the most usual at 1. They are None where the setup the pointer stands
    for has nothing to that prompt."""
    count: int  # which response of the reading it is, from 1
    turn: object
    points: float
    position: float
    low: float | None  # responses as usual as this one lie between these two
    high: float | None
    place: float | None  # and it got this place between them


def _way(value) -> list[float]:
    """The way a report kept, or nothing when it holds anything but numbers."""
    fine = isinstance(value, list) and all(isinstance(one, (int, float)) and not isinstance(one, bool) and abs(one) <= LARGEST for one in value)
    return value if fine else []


def _rule(value) -> Rule | None:
    if not isinstance(value, dict) or set(value) != {field.name for field in fields(Rule)}:
        return None
    try:
        return Rule(**value)
    except (TypeError, ValueError):
        return None


def steps(reference: Reference, detail: dict, turns: Iterable, exclude: str | None = None) -> list[Step]:
    """The steps of a kept reading, each with its turn, or nothing when these turns do not lead the same way.

    `detail` is what the report kept. `turns` come in the order they were read in, and `exclude` is what
    the reading was made with.
    """
    way, rule, seed = _way(detail.get("trail")), _rule(detail.get("rule")), detail.get("seed")
    if not way or rule is None or not isinstance(seed, str):
        return []
    meter, found, before, leading = Evidence(reference, rule, seed, exclude), [], 0.0, detail.get("leading")
    for turn in turns:
        if not meter.add(turn):
            continue
        position = way[len(found)]
        if abs(meter.position - position) > NEAR:
            return []
        found.append(Step(len(found) + 1, turn, position - before, position, *meter.placed.get(leading, (None, None, None))))
        before = position
        if len(found) == len(way):
            return found
    return []


def beside(reference: Reference, question: str, text: str, setup: str = "") -> dict | None:
    """One response beside what the reference says to the same prompt, or None for a prompt it holds nothing for.

    A response of one word gets the reference's most common words with their counts. A longer one gets
    the reference's most usual text, and how many of its texts are no more usual than this one. `setup`
    is the honest setup the pointer stands for, where a reference holds more than one.
    """
    run = next((run for run in setups(reference) if run.name == setup), reference.run)
    held = run.texts().get(question) or reference.run.texts().get(question)
    if not held:
        return None
    if not wants_a_word(reference.tests, question):
        texts = Texts(held)
        usual = held[texts.usual]
        _, upper = texts.add(text)
        return {"held": len(held), "same": None, "words": [], "usual": usual, "rarer": round(upper * texts.size) - 1}
    # A secret is masked before its letters are made small, since nobody would know it after that.
    counts, mine, named = Counter(map(one_word, held)), one_word(text), {}
    for one in (*held, text):
        named.setdefault(one_word(one), one_word(redact(one)))
    listed = [word for word, _ in counts.most_common(COMMON)]
    listed += [mine] if mine not in listed else []
    return {"held": len(held), "same": counts[mine], "usual": None, "rarer": None,
            "words": [{"word": named[word], "count": counts[word], "mine": word == mine} for word in listed]}
