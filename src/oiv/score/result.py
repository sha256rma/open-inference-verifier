"""A session's result, from the readings of its rules as the session went."""
from __future__ import annotations

from oiv.score.decibans import leading
from oiv.score.wording import label


def _place(firing, count: int) -> tuple[int, float | None, bool]:
    """Where in a session a reading's weight took hold: the prompt, its time, and if the prompt is exact.

    A reading held over a stretch records the prompts at its two ends. A weight that took
    hold inside the stretch is placed at the latest prompt its count of answers could have
    been reached at. That is the exact prompt when every prompt of the stretch gave the
    rule an answer, and the time is read off the stretch in proportion.
    """
    if count <= firing.count_first:
        return firing.turn_first, firing.ts_first, True
    answers, prompts = firing.count_last - firing.count_first, firing.turn_last - firing.turn_first
    turn = max(firing.turn_first, firing.turn_last - (firing.count_last - count))
    ts = None
    if firing.ts_first is not None and firing.ts is not None:
        ts = firing.ts_first + (firing.ts - firing.ts_first) * (count - firing.count_first) / answers
    return turn, ts, prompts == answers


def running(firings: list, label_at: float) -> tuple[list[dict], object | None]:
    """The result after each change of weight, in the order the changes came, and the reading the result ends on.

    Each rule counts with its latest reading, at the weight that reading had at that moment.
    """
    events = []
    for order, firing in enumerate(firings):
        for step in firing.steps:
            turn, ts, exact = _place(firing, step["count"])
            events.append((turn, order, ts, exact, firing, step["db"]))
    events.sort(key=lambda event: event[:2])
    latest: dict[str, tuple] = {}
    trail: list[dict] = []
    for turn, _, ts, exact, firing, db in events:
        latest[firing.rule] = (firing, db)
        ahead, weight = leading(latest.values(), label_at, weight=lambda held: held[1])
        step = {"turn": turn, "ts": ts, "exact": exact, "db": weight, "rule": ahead.rule, "kind": label(weight, label_at)}
        if not trail or (trail[-1]["db"], trail[-1]["kind"]) != (step["db"], step["kind"]):
            trail.append(step)
    lead = leading(latest.values(), label_at, weight=lambda held: held[1])
    return trail, lead[0] if lead else None
