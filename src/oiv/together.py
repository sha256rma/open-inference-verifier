"""How several mechanisms decide together about one request.

Each mechanism multiplies what the responses say into a number for Differs, which starts at 1.
With an honest host that number averages 1 at most, however long somebody reads. So it ever
reaches 100, which is 20 points, with a chance of at most 1 in 100.

Several mechanisms split that 1 in 100. Each has a share of it, and the shares add up to 1. One
with a share of a half has to reach 200 instead of 100, and the chance of that is at most 1 in
200. So each mechanism has a line of its own, fixed before anybody reads a response, and the
first one at its line gives the result. The chances of all of them add up to at most 1 in 100
again. That holds in any order, for any moment to stop, and however much the mechanisms have in
common.

Nothing adds up their points. Two mechanisms can see the same thing in the same responses, and a
sum would count it twice.
"""
from __future__ import annotations

import math
from typing import Iterable

from oiv.verify import DIFFERS, SCALE


def lines(shares: dict[str, float], line: float) -> dict[str, float]:
    """The line of each mechanism, from its share and from the line that one alone would have. Whoever dropped out leaves its share to the others."""
    whole = math.fsum(shares.values())
    return {name: line - 10 * math.log10(share / whole) for name, share in shares.items()}


def joint(lines: Iterable[float]) -> float:
    """The line that one mechanism alone would have for the chance that all of these add up to."""
    return -10 * math.log10(math.fsum(10 ** (-line / 10) for line in lines))


def leading(parts: Iterable[dict]) -> dict | None:
    """The finding that the pointer follows, which stands closest to its own line. One that says Differs goes first. `parts` holds
    what the mechanisms that decide found, as a report has it. The references of the text audit count as one, which stands where the
    highest of them does for its line."""
    read = [part for part in parts if part["value"] is not None]
    audits = sorted((part for part in read if part["method"] == SCALE), key=lambda part: part["value"] / part["mark"])[-1:]
    return min([*audits, *(part for part in read if part["method"] != SCALE)], key=lambda part: (part["outcome"] != DIFFERS, part["mark"] - abs(part["value"])),
               default=None)
