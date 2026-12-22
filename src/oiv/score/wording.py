"""The words a result is reported in. A result says only what its reference can support."""
from __future__ import annotations

from dataclasses import dataclass

NOT_MEASURED = "Not measured"
NOT_ENOUGH = "Not enough answers yet"


@dataclass(frozen=True)
class Verdict:
    kind: str
    text: str


def verdict(reference, db: float | None, label_at: float, is_reference: bool = False) -> Verdict:
    if reference is None:
        return Verdict("no-reference", "No reference loaded for this model")
    if is_reference:
        return Verdict("reference", "This session is the reference")
    if db is not None and db >= label_at:
        return Verdict("match", f"Matches {reference.label}")
    if db is not None and db <= -label_at:
        return Verdict("differs", f"Differs from {reference.label}")
    return Verdict("not-enough", NOT_ENOUGH)


def limits(reference) -> list[str]:
    """What this kind of reference can and cannot say."""
    if reference.kind == "maker-api":
        return [
            "This reference is a set of answers from the maker's own service. It shows how close a host's answers are to that service.",
            "It cannot show which weights a host runs. A host can differ because of the software around the same weights.",
            "It cannot test a host against a lower-precision copy of the model, because no such copy was measured.",
        ]
    return [
        "This reference is a set of answers from weights run on a machine its builder controls, named by their hash.",
        "It cannot speak for weights other than the ones named, or for prompts unlike the ones it holds.",
    ]


def ledgers(reference, db: float | None) -> list[tuple[str, str]]:
    """One row per question a session could be asked. Only the first has a reading."""
    question = "Same service as" if reference.kind == "maker-api" else "Same weights as"
    reading = "No reading yet" if db is None else f"{db:+.1f} dB"
    return [
        (f"{question} {reference.label}", reading),
        ("Against a 4-bit copy", NOT_MEASURED),
        ("Against an 8-bit copy", NOT_MEASURED),
        ("Against another model", NOT_MEASURED),
    ]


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
