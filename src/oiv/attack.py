"""Attacks on a mechanism, which show if its mark is too strict or too loose.

A mechanism measures how far a session's answers lie from the reference's, and its mark is
the line past which they count as different. Here sessions are put together whose truth is
known, and each is measured the way a verification measures one. An honest session past the
mark would be flagged though nothing is wrong with it. An attacked session before the mark
would get through.

Honest sessions come from the reference's honest runs. First each run as it is, then random
halves of the runs, no longer than the session that was verified. No run is ever held
against itself. Some mechanisms work their mark out from the same honest runs, so a session
is measured against the other runs only, as in a verification of that run. The yardstick is
then one run shorter than it is for a real session, and a little more gets flagged here than
would be there. The halves of one run share many of their answers. A hundred of them know
no more about how a service changes over time than the few runs they were taken from, so
none flagged here does not mean that none ever will be.

A reference without honest runs is split, and one part is held against the other. Both parts
were answered at the same time, so the count then says nothing about other times.

Attacked sessions are honest ones of the same length in which a share of the calls was
answered by something else.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Callable, Iterable

import numpy as np

from oiv.references.model import Answer, Reference, Run
from oiv.verify import Judge, as_turns

SESSIONS = 100  # of each kind, so that a count reads as so many out of a hundred
ALLOWED = 5  # out of a hundred, on either side, before a mark counts as too strict or too loose
ELSEWHERE = "honest-elsewhere"  # a kind of altered run that is honest, the real model on other serving software
# For each method, what an answer has to hold so that the method can see it, and what that is called.
NEEDS = {
    "token-count": (lambda answer: answer.prompt_tokens is not None, "token counts"),
    "first-token": (lambda answer: answer.first_token is not None, "token probabilities"),
    "text-audit": (lambda answer: True, "answers"),
}


@dataclass(frozen=True)
class Found:
    """What was measured on each session, in the unit the mark is kept in."""
    honest: tuple[float, ...] = ()
    attacked: tuple[float, ...] = ()
    runs: int = 0  # the honest runs the sessions were taken from, or none when the reference was split


def place(part) -> float | None:
    """Where a measurement lies on the axis its method's mark is kept on.

    The mark of the first-token method is a number of times the largest honest distance, so its
    value is told that way too. The other methods keep their marks in the unit they measure in.
    """
    if part.value is None or part.method != "first-token":
        return part.value
    largest = part.detail["largest_baseline"]
    return part.value / largest if largest > 0 else math.inf if part.value > 0 else 0.0


# where answers come from ------------------------------------------------------------------
def _altered(reference: Reference) -> list[Run]:
    return list(getattr(reference, "altered", None) or [])


def kind_of(name: str) -> str:
    """The kind of change a run was made with. An altered run's name starts with it, then come two hyphens."""
    return name.partition("--")[0]


def copies(reference: Reference) -> list[tuple[str, list[Answer]]]:
    """The altered copies a reference brings, by name. Honest runs that are kept among them are left out."""
    return [(run.name, run.answers) for run in _altered(reference) if kind_of(run.name) != ELSEWHERE]


def _by_question(answers: Iterable[Answer]) -> dict[str, list[Answer]]:
    found: dict[str, list[Answer]] = {}
    for answer in answers:
        found.setdefault(answer.question, []).append(answer)
    return found


def _donors(judge: Judge, method: str) -> tuple[list[tuple[Judge, Run]], int]:
    """Honest runs, each with a judge that can hold it against something else, and how many the reference had."""
    reference, sees = judge.reference, NEEDS[method][0]
    runs = [*reference.honest, *(run for run in _altered(reference) if kind_of(run.name) == ELSEWHERE)]
    runs = [run for run in runs if any(map(sees, run.answers))]
    if runs:
        return [(judge, run) for run in runs], len(runs)
    parts = _by_question(reference.run.answers).values()
    kept, taken = ([answer for answers in parts for answer in answers[start::2]] for start in (0, 1))
    return [(Judge(replace(reference, run=Run("kept", kept)), judge.marks), Run("taken", taken))], 0


# sessions ---------------------------------------------------------------------------------
def _drawn(run: Run, profile: dict[str, int] | None, half: bool, rng: np.random.Generator) -> list[Answer]:
    """Answers of a run picked at random, as many to each question as the profile says and the run can give."""
    out = []
    for question, answers in _by_question(run.answers).items():
        count = min(len(answers), profile.get(question, 0)) if profile is not None else len(answers)
        count = min(count, max(2, len(answers) // 2)) if half else count
        out += [answers[i] for i in rng.permutation(len(answers))[:count]]
    return out


def swapped(answers: list[Answer], other: Iterable[Answer], share: float, rng: np.random.Generator) -> list[Answer]:
    """The answers with a share of them, in percent, given by something else to the same questions.

    None of the other's answers is used twice, since a model does not repeat itself word for
    word. A call it has no answer left for is left out.
    """
    left = {question: [found[i] for i in rng.permutation(len(found))] for question, found in _by_question(other).items()}
    chosen = set(rng.permutation(len(answers))[:max(1, round(len(answers) * share / 100))].tolist())
    out = []
    for position, answer in enumerate(answers):
        if position not in chosen:
            out.append(answer)
        elif left.get(answer.question):
            out.append(left[answer.question].pop())
    return out


def repeated(answers: list[Answer], rng: np.random.Generator) -> list[Answer]:
    """One real answer to each question, given again to every call that asks it."""
    kept = {question: found[int(rng.integers(len(found)))] for question, found in _by_question(answers).items()}
    return [kept[answer.question] for answer in answers]


def _usable(judge: Judge, method: str, other: list[Answer], profile: dict[str, int] | None) -> dict[str, int]:
    """How many answers a session takes to each question that the reference and the other's answers share."""
    sees, name = NEEDS[method]
    if not any(map(sees, other)):
        raise ValueError(f"These answers hold no {name}, so this mechanism cannot see them.")
    known = {question: len(found) for question, found in _by_question(judge.reference.run.answers).items()}
    wanted = {question: count for question, count in (profile or {}).items() if question in known} or known
    shared = {answer.question for answer in other if sees(answer)}
    usable = {question: count for question, count in wanted.items() if question in shared}
    if not usable:
        raise ValueError("These answers are to other questions than the reference's.")
    return usable


def run(judge: Judge, method: str, other: Iterable[Answer] | None, share: float = 100, *, profile: dict[str, int] | None = None,
        sessions: int = SESSIONS, honest: bool = True, seed: int = 0, told: Callable[[Found], None] | None = None,
        stopped: Callable[[], bool] = lambda: False) -> Found:
    """Measures honest and attacked sessions with one method, a pair at a time.

    `other` gives the answers that take the place of a share of the real ones. None attacks
    with a saved answer instead. `profile` says how many answers the verified session holds to
    each question. `told` hears of everything measured so far each time a session lands.
    """
    # Each kind has its own random numbers, so the honest sessions are the same ones for every attack.
    draws = {lane: np.random.default_rng([seed, number]) for number, lane in enumerate(("honest", "attacked"))}
    other = None if other is None else list(other)
    donors, runs = _donors(judge, method)
    profile = _usable(judge, method, judge.reference.run.answers if other is None else other, profile)
    lanes: dict[str, list[float]] = {"honest": [], "attacked": []}
    for number in range(sessions):
        held_by, donor = donors[number % len(donors)]
        for lane in ("honest", "attacked") if honest else ("attacked",):
            rng = draws[lane]
            if lane == "honest":
                answers = donor.answers if number < len(donors) else _drawn(donor, profile, True, rng)
            else:
                answers = _drawn(donor, profile, False, rng)
                answers = repeated(answers, rng) if other is None else swapped(answers, other, share, rng)
            (part,) = held_by.judge(as_turns(answers), [method], exclude=donor.digest).parts
            if part.value is not None:
                lanes[lane].append(place(part))
            found = Found(tuple(lanes["honest"]), tuple(lanes["attacked"]), runs)
            if told:
                told(found)
            if stopped():
                return found
    if not found.attacked:
        raise ValueError("There are too few answers to measure anything.")
    return found


# what a mark makes of it ------------------------------------------------------------------
def flagged(honest: Iterable[float], mark: float) -> int:
    """How many honest sessions would be called different."""
    return sum(value > mark for value in honest)


def through(attacked: Iterable[float], mark: float) -> int:
    """How many attacked sessions would pass for the real model."""
    return sum(value <= mark for value in attacked)


def _too_many(count: int, of) -> bool:
    return 100 * count > ALLOWED * len(of)


def verdict(honest, attacked, mark: float) -> str:
    """ "strict" when too many honest sessions are flagged, "loose" when too many attacked ones get through, "both" or "holds"."""
    strict, loose = _too_many(flagged(honest, mark), honest), _too_many(through(attacked, mark), attacked)
    return "both" if strict and loose else "strict" if strict else "loose" if loose else "holds"


def separable(honest, attacked) -> bool:
    """True when some mark holds on both sides. The best one to try is the lowest that spares the honest sessions."""
    spares = [value for value in sorted(honest) if not _too_many(flagged(honest, value), honest)]
    return bool(spares) and verdict(honest, attacked, spares[0]) == "holds"
