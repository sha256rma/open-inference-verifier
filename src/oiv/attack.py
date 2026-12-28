"""Attacks on a mechanism, which show how easy it is to get past and how often it speaks against an honest host.

Sessions are put together whose truth is known, and each is read the way a verification
reads one. What is kept of a session depends on the kind of mechanism.

The text audit is a scale. It reads answers one at a time and stops at the first of two
lines, so the thing to settle is where the line lies. Each session is read once, up to the
farthest line somebody can set, and the way its pointer took is kept. That way says where
the reading would have stopped at any nearer line. An honest session that ends at the lower
line would be called different though nothing is wrong with it. An attacked one that ends at
the upper line would get through. One whose answers run out before either line ends in
neither. A nearer line takes fewer answers and goes wrong more often.

The other two mechanisms are notes on what a host reports about itself. A note measures how
far a session lies from the reference, and its mark is where "same" ends and "other" begins.
A note decides nothing, so its mark changes what is written beside an outcome and never the
outcome.

Honest sessions come from the reference's honest runs. First each run as it is, then answers
picked out of a run at random. The scale reads them in another order each time, so it gets as
many to each question as the session that was verified holds. A note makes nothing of the
order, so it gets random halves of the runs, no longer than that session. No run is ever held
against itself. Some mechanisms work their mark out from the same honest runs, so a session is
measured against the other runs only, as in a verification of that run. The yardstick is then
one run shorter than it is for a real session, and a little more goes wrong here than would
there. The sessions that come from one run share many of their answers. A hundred of them know
no more about how a service changes over time than the few runs they were taken from, so none
that goes wrong here does not mean that none ever will.

A reference without honest runs is split, and one part is held against the other. Both parts
were answered at the same time, so the count then says nothing about other times. A note gets
halves. The scale reads at most a quarter as many answers to a question as the reference
holds, so its sessions are a fifth of the answers, picked anew for each pair of sessions, and
the rest is what they are held against. Then a reading here gets about as far as a real one.

A note may work its mark out from the honest runs, and then it measures nothing in the only
one a reference holds, as in a reference built in the studio. That run cannot be a session
too. So the reference is split for such a note as well, and the honest run stays its yardstick.

Attacked sessions are honest ones of the same length in which a share of the calls was
answered by something else.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from statistics import median_low
from typing import Callable, Iterable

import numpy as np

from oiv import evidence
from oiv.mechanisms.base import DIFFERS, MATCH
from oiv.references.model import Answer, Reference, Run
from oiv.verify import SCALE, Judge, as_turns

SESSIONS = 100  # of each kind, so that a count reads as so many out of a hundred
ALLOWED = 5  # out of a hundred, on either side, before a mark counts as too strict or too loose
LINES = (10.0, 15.0, 20.0, 25.0, 30.0, 40.0)  # the lines a reading is held against, from the nearest somebody can set to the farthest
ELSEWHERE = "honest-elsewhere"  # a kind of altered run that is honest, the real model on other serving software
# For each method, what an answer has to hold so that the method can see it, and what that is called.
NEEDS = {
    "token-count": (lambda answer: answer.prompt_tokens is not None, "token counts"),
    "first-token": (lambda answer: answer.first_token is not None, "token probabilities"),
    "text-audit": (lambda answer: True, "responses"),
}


@dataclass(frozen=True)
class Found:
    """What was kept of each session. For a note it is what the note measured, in the unit its mark is kept in. For the
    scale it is the way the pointer took, answer by answer, up to the farthest line."""
    honest: tuple = ()
    attacked: tuple = ()
    runs: int = 0  # the honest runs the sessions were taken from, or none when the reference was split


@dataclass(frozen=True)
class Ends:
    """How the readings of some sessions end at one line."""
    match: int = 0
    differs: int = 0
    unclear: int = 0  # the answers ran out before the pointer was at the line
    usual: int = 0  # answers that half of the readings needed at most
    most: int = 0  # answers the longest reading took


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


def _honest(judge: Judge, method: str) -> list[Run]:
    """The honest runs a method can measure with the run itself left out.

    The scale needs no honest run, so it reads every one of them. A note is tried on each, since
    one that works its mark out from the honest runs may have too little left without it.
    """
    reference, sees = judge.reference, NEEDS[method][0]
    runs = [*reference.honest, *(run for run in _altered(reference) if kind_of(run.name) == ELSEWHERE)]
    runs = [run for run in runs if any(map(sees, run.answers))]
    return runs if method == SCALE else [run for run in runs if _kept(judge, method, run.answers, run.digest, run.name) is not None]


def _split(judge: Judge, share: int, rng: np.random.Generator) -> tuple[Judge, Run]:
    """The reference's own answers in two parts. One in `share` of the answers to each question is taken out to make
    sessions from, and a judge holds them against the rest. The honest runs stay with that judge."""
    kept, taken = [], []
    for answers in _by_question(judge.reference.run.answers).values():
        out = set(rng.permutation(len(answers))[:max(1, len(answers) // share) if len(answers) > 1 else 0].tolist())
        for position, answer in enumerate(answers):
            (taken if position in out else kept).append(answer)
    return Judge(replace(judge.reference, run=Run("kept", kept)), judge.marks), Run("taken", taken)


def _donors(judge: Judge, method: str, seed: int) -> tuple[Callable[[int], tuple[Judge, Run]], int]:
    """For each pair of sessions, the answers they are taken from and a judge that holds them against something else.
    And how many honest runs these are, or none when the reference was split."""
    runs, rng = _honest(judge, method), np.random.default_rng([seed, 2])
    if runs:
        return lambda number: (judge, runs[number % len(runs)]), len(runs)
    if method == SCALE:
        return lambda number: _split(judge, evidence.HOST_PART + 1, rng), 0
    halves = _split(judge, 2, rng)  # making a note ready for a reference takes a while, so one split serves every session
    return lambda number: halves, 0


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
        raise ValueError(f"These responses hold no {name}, so this mechanism cannot see them.")
    known = {question: len(found) for question, found in _by_question(judge.reference.run.answers).items()}
    wanted = {question: count for question, count in (profile or {}).items() if question in known} or known
    shared = {answer.question for answer in other if sees(answer)}
    usable = {question: count for question, count in wanted.items() if question in shared}
    if not usable:
        raise ValueError("These responses cover other prompts than the reference's.")
    return usable


def _kept(judge: Judge, method: str, answers: list[Answer], exclude: str, name: str):
    """What is kept of one session, or nothing when the method could measure nothing in it.

    The scale places equal answers by a seed. Here it is the reference's digest and the session's
    name, so the same session is read the same way every time.
    """
    if method != SCALE:
        (part,) = judge.judge(as_turns(answers), [method], exclude=exclude).parts
        return place(part)
    seed = f"{judge.reference.run.digest[:16]}/attack/{name}"
    (part,) = judge.judge(as_turns(answers), [SCALE], exclude=exclude, line=evidence.LINES[1], seed=seed).parts
    return tuple(part.detail["trail"]) if part.value is not None else None


def run(judge: Judge, method: str, other: Iterable[Answer] | None, share: float = 100, *, profile: dict[str, int] | None = None,
        sessions: int = SESSIONS, honest: bool = True, seed: int = 0, told: Callable[[Found], None] | None = None,
        stopped: Callable[[], bool] = lambda: False) -> Found:
    """Reads honest and attacked sessions with one method, a pair at a time.

    `other` gives the answers that take the place of a share of the real ones. None attacks
    with a saved answer instead. `profile` says how many answers the verified session holds to
    each question. `told` hears of everything kept so far each time a session lands.
    """
    # Each kind has its own random numbers, so the honest sessions are the same ones for every attack.
    draws = {lane: np.random.default_rng([seed, number]) for number, lane in enumerate(("honest", "attacked"))}
    other = None if other is None else list(other)
    profile = _usable(judge, method, judge.reference.run.answers if other is None else other, profile)
    donors, runs = _donors(judge, method, seed)
    lanes: dict[str, list] = {"honest": [], "attacked": []}
    for number in range(sessions):
        held_by, donor = donors(number)
        for lane in ("honest", "attacked") if honest else ("attacked",):
            rng = draws[lane]
            if lane == "honest":
                answers = donor.answers if number < max(1, runs) else _drawn(donor, profile, method != SCALE, rng)
            else:
                answers = _drawn(donor, profile, False, rng)
                answers = repeated(answers, rng) if other is None else swapped(answers, other, share, rng)
            kept = _kept(held_by, method, answers, donor.digest, f"{seed}/{lane}/{number}")
            if kept is not None:
                lanes[lane].append(kept)
            found = Found(tuple(lanes["honest"]), tuple(lanes["attacked"]), runs)
            if told:
                told(found)
            if stopped():
                return found
    if not found.attacked:
        raise ValueError("OIV has too few responses to measure anything.")
    return found


# what a line makes of it ------------------------------------------------------------------
def ends(trails: Iterable[tuple[float, ...]], line: float) -> Ends:
    """What a line makes of sessions that were read up to a farther one."""
    stops = [evidence.stop_at(trail, line) for trail in trails]
    outcomes, took = [outcome for outcome, _, _ in stops], [count for _, count, _ in stops]
    return Ends(outcomes.count(MATCH), outcomes.count(DIFFERS), outcomes.count(None), median_low(took) if took else 0, max(took, default=0))


def line_verdict(honest: Ends, attacked: Ends) -> str:
    """What a line is worth against one attack. "strict" when too many honest sessions end Differs, "loose" when too many
    attacked ones end Matches, "both" or "holds". A reading that ends at neither line got nowhere, so it counts for neither."""
    read = lambda ends: ends.match + ends.differs + ends.unclear
    strict, loose = 100 * honest.differs > ALLOWED * read(honest), 100 * attacked.match > ALLOWED * read(attacked)
    return "both" if strict and loose else "strict" if strict else "loose" if loose else "holds"


# what a mark makes of it ------------------------------------------------------------------
def flagged(honest: Iterable[float], mark: float) -> int:
    """How many honest sessions a note would find other than the reference."""
    return sum(value > mark for value in honest)


def through(attacked: Iterable[float], mark: float) -> int:
    """How many attacked sessions a note would find the same as the reference."""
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
