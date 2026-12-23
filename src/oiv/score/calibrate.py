"""Rates for a reading, taken from the other sessions scored the same way.

Each session's host either is the reference's own service or is not. For one outcome of
one mechanism at one point in a session, the rates are how often sessions on each side
had that outcome at the same point, or at their end when they ended before it. A session
never helps set its own rates: every session of its route is left out first.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from oiv.mechanisms.base import NOT_ENOUGH
from oiv.score.decibans import CAP, Weighed, from_counts

NOTHING_YET = "nothing comparable yet"


@dataclass(frozen=True)
class Seen:
    """One session's reading in force at one point of one rule."""
    session: str
    route: str
    same: bool
    outcome: str


def weigh(outcome: str, route: str, pool: list[Seen], cap: float = CAP) -> Weighed:
    others = [s for s in pool if s.route != route]
    same = [s for s in others if s.same]
    other = [s for s in others if not s.same]
    return from_counts(
        (sum(1 for s in same if s.outcome == outcome), len(same)),
        (sum(1 for s in other if s.outcome == outcome), len(other)),
        cap,
    )


@dataclass
class Track:
    """One session's readings of one rule, in the order they were taken."""
    session: str
    route: str
    same: bool
    firings: list


def weigh_rule(tracks: list[Track], every: int = 1, cap: float = CAP) -> None:
    """Weighs every reading of one rule against the other sessions scored on the same reference.

    A point is a count of answers, rounded down to a multiple of `every`. A reading is
    weighed at the point it was taken at, and again at each later point of the stretch it
    held over where some session took a reading, so a weight never draws on what the
    others did later. Each change of weight is kept as a step, and the reading's own weight
    is its last step. A session that ended before a point counts there with its last reading.
    """
    def point(count: int) -> int:
        return (count // every) * every

    for track in tracks:
        for f in track.firings:
            f.bucket, f.steps = point(f.count_last), [{"count": f.count_first, "db": 0.0}]
            f.db, f.same, f.other, f.p_same, f.p_other, f.note = 0.0, (0, 0), (0, 0), None, None, NOTHING_YET
    held, held_by_route = Counter(), Counter()      # sessions by (side, outcome) and by (side, route, outcome)
    size, size_by_route = Counter(), Counter()      # sessions by side and by (side, route)
    at, open_from = [-1] * len(tracks), [0] * len(tracks)
    for here in sorted({point(f.count_first) for track in tracks for f in track.firings}):
        # every session moves to the reading it has in force here, and the counts follow
        for i, track in enumerate(tracks):
            before = track.firings[at[i]].outcome if at[i] >= 0 else None
            while at[i] + 1 < len(track.firings) and point(track.firings[at[i] + 1].count_first) <= here:
                at[i] += 1
            now = track.firings[at[i]].outcome if at[i] >= 0 else None
            if now == before:
                continue
            if before is None:
                size[track.same] += 1
                size_by_route[(track.same, track.route)] += 1
            else:
                held[(track.same, before)] -= 1
                held_by_route[(track.same, track.route, before)] -= 1
            held[(track.same, now)] += 1
            held_by_route[(track.same, track.route, now)] += 1
        # every reading whose stretch holds this point is weighed against the other routes
        for i, track in enumerate(tracks):
            while open_from[i] < len(track.firings) and track.firings[open_from[i]].bucket < here:
                open_from[i] += 1
            for f in track.firings[open_from[i]:at[i] + 1]:
                if f.outcome == NOT_ENOUGH:
                    continue
                same, other = (
                    (held[(side, f.outcome)] - held_by_route[(side, track.route, f.outcome)],
                     size[side] - size_by_route[(side, track.route)])
                    for side in (True, False))
                w = from_counts(same, other, cap)
                if here <= point(f.count_first):
                    f.steps = [{"count": f.count_first, "db": w.db}]
                elif w.db != f.steps[-1]["db"]:
                    f.steps.append({"count": here, "db": w.db})
                f.db, f.same, f.other, f.p_same, f.p_other, f.note = w.db, w.same, w.other, w.p_same, w.p_other, w.note
