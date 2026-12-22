"""Rates for a reading, taken from the other sessions scored the same way.

Each session's host either is the reference's own service or is not. For one outcome of
one mechanism at one point in a session, the rates are how often sessions on each side
had that outcome at the same point. A session never helps set its own rates: every
session of its route is left out first.
"""
from __future__ import annotations

from dataclasses import dataclass

from oiv.score.decibans import CAP, Weighed, from_counts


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
