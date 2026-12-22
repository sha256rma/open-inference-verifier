"""What every mechanism returns."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

MATCH, DIFFERS, NOT_ENOUGH = "match", "differs", "not-enough"


@dataclass(frozen=True)
class Reading:
    """One measurement of a session against a reference.

    `value` is the measured number in `unit`, and `mark` is the line it is compared with.
    The outcome says which side of the line it fell on, or that too little was comparable.
    """
    mechanism: str
    outcome: str
    value: float | None
    unit: str
    mark: float | None
    answers: int
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)
