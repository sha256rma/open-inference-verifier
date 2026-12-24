"""The words a result is reported in. A result says only what its reference can support."""
from __future__ import annotations

from dataclasses import dataclass

NOT_ENOUGH = "Not enough answers yet"
TOO_FEW = "Not enough other sessions yet"


@dataclass(frozen=True)
class Verdict:
    kind: str
    text: str


def label(db: float | None, label_at: float) -> str:
    """The kind of result a weight earns: a match, a difference, or neither yet."""
    if db is not None and db >= label_at:
        return "match"
    if db is not None and db <= -label_at:
        return "differs"
    return "not-enough"


def verdict(reference, db: float | None, label_at: float, is_reference: bool = False, alone: bool = False) -> Verdict:
    """What a session's result is called. `alone` says that there were readings and too few other sessions to weigh them by."""
    if reference is None:
        return Verdict("no-reference", "No reference exists for this model yet")
    if is_reference:
        return Verdict("reference", "This session is the reference")
    kind = label(db, label_at)
    if kind == "match":
        return Verdict(kind, f"Matches {reference.label}")
    if kind == "differs":
        return Verdict(kind, f"Differs from {reference.label}")
    return Verdict(kind, TOO_FEW if alone else NOT_ENOUGH)


def distance(mechanism: str, value: float | None, mark: float | None, detail: dict) -> str:
    """The measured distance behind a reading, in the mechanism's own unit."""
    if value is None:
        return ""
    if mechanism == "text-audit":
        return f"{value:.2f} against a mark of {mark:.2f}"
    if mechanism == "first-token":
        return f"{value:.3f} nats against a mark of {mark:.3f}"
    if mechanism == "token-count":
        return f"{int(value)} of {detail.get('compared', '?')} questions"
    return f"{value:g}"
