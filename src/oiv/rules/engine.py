"""Replays a session in the order its answers arrived, firing rules as a live session would."""
from __future__ import annotations

from dataclasses import dataclass, field

from oiv.mechanisms.base import Reading
from oiv.rules.model import RuleSet


@dataclass
class Firing:
    """A reading a rule produced, and the stretch of the session it held over.

    When a rule gives the same reading several times in a row the firings are kept as one,
    with `times` counting them.
    """
    rule: str
    mechanism: str
    turn_first: int
    turn_last: int
    count_first: int
    count_last: int
    ts_first: float | None
    ts: float | None
    times: int
    final: bool
    reading: Reading


@dataclass
class Replay:
    firings: list[Firing] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)


def _same(a: Reading, b: Reading) -> bool:
    return (a.outcome, a.value, a.mark) == (b.outcome, b.value, b.mark)


def replay(turns, rules: RuleSet, mechanisms: dict, exclude=None) -> Replay:
    """Runs every rule over a session's turns.

    `mechanisms` maps a mechanism's name to the object that scores against this session's
    reference. `exclude` is the digest of the session's own answers, so that a session which
    is itself one of the reference's honest runs is left out of its own baseline.
    """
    out = Replay()
    active = []
    for rule in rules.rules:
        mechanism = mechanisms.get(rule.mechanism)
        if mechanism is None:
            out.skipped[rule.name] = f"no {rule.mechanism} mechanism for this reference"
        elif not mechanism.usable:
            out.skipped[rule.name] = f"the reference holds nothing {rule.mechanism} can compare"
        else:
            active.append((rule, mechanism.new_state(window=rule.window, exclude=exclude)))
    counts = {rule.name: 0 for rule, _ in active}
    unseen: dict[str, object] = {}
    latest: dict[str, Firing] = {}

    def fire(rule, state, turn, final: bool) -> None:
        reading = state.result()
        previous = latest.get(rule.name)
        if previous is not None and _same(previous.reading, reading):
            previous.turn_last, previous.count_last, previous.ts = turn.index, counts[rule.name], turn.ts
            previous.times += 1
            previous.final = final
            previous.reading = reading
            return
        firing = Firing(rule.name, rule.mechanism, turn.index, turn.index, counts[rule.name], counts[rule.name],
                        turn.ts, turn.ts, 1, final, reading)
        latest[rule.name] = firing
        out.firings.append(firing)

    session_turns = session_tokens = 0
    for turn in turns:
        session_turns += 1
        session_tokens += (turn.prompt_tokens or 0) + (turn.completion_tokens or 0)
        if not turn.ok:
            continue
        for rule, state in active:
            if not rule.when.holds(turn, session_turns, session_tokens):
                continue
            state.add(turn)
            counts[rule.name] += 1
            if counts[rule.name] % rule.every == 0:
                fire(rule, state, turn, False)
                unseen.pop(rule.name, None)
            else:
                unseen[rule.name] = turn
    for rule, state in active:
        if rule.name in unseen:
            fire(rule, state, unseen[rule.name], True)
    return out
