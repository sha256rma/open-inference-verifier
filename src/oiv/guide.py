"""The mechanisms that an authenticator knows and OIV cannot run yet.

Somebody who works on them keeps the list in a file, with one JSON object on each line. OIV shows
it beside its own mechanisms and says which responses of a request hold what each one needs. It
runs none of them.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DECIDES, NOTE = "decides", "note"
TEXTS = ("id", "name", "looks_for", "runs_on", "cost")  # what every line holds as text
MORE = ("measured", "source")  # what a line can hold as text too
# What a response can hold, by the word a line uses, and how a page names it.
HOLDS = {
    "text": "the text", "prompt": "the prompt", "request": "the full request", "prompt_count": "the count of prompt tokens",
    "response_count": "the count of response tokens", "probabilities": "the likely words at every place", "seed": "a seed",
    "times": "the times", "signature": "a signature",
}
PROMPTS = {"maths": "maths prompts", "long_context": "prompts with a long context"}  # what a prompt has to be, which OIV does not sort out
COPIED = ("text", "prompt", "request", "prompt_count", "response_count", "seed")  # what the copy of a response can hold of all these


class GuideError(ValueError):
    """A list OIV cannot use, in words for the person who keeps it."""


@dataclass(frozen=True)
class Listed:
    """One mechanism of the list."""
    id: str
    name: str
    looks_for: str
    runs_on: str
    cost: str
    gives: str  # DECIDES or NOTE
    needs: tuple[str, ...]  # words of HOLDS and PROMPTS
    measured: str = ""
    source: str = ""


def load(path: Path) -> list[Listed]:
    """The mechanisms in the order of the file. Raises GuideError for a file that is missing or broken."""
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, ValueError) as error:
        raise GuideError(f"OIV cannot read {path.name}. {type(error).__name__}.") from None
    found = [_line(f"{path.name}, line {at}.", line) for at, line in enumerate(lines, start=1) if line.strip()]
    ids = [one.id for one in found]
    if twice := next((id for id in ids if ids.count(id) > 1), None):
        raise GuideError(f"{path.name} lists {twice!r} twice.")
    return found


def _line(where: str, line: str) -> Listed:
    try:
        held = json.loads(line)
    except (ValueError, RecursionError):
        raise GuideError(f"{where} This is no JSON.") from None
    if not isinstance(held, dict):
        raise GuideError(f"{where} This is no JSON object.")
    wrong = next((name for name in TEXTS if not isinstance(held.get(name), str) or name in TEXTS[:2] and not held[name].strip()), None)
    wrong = wrong or next((name for name in MORE if not isinstance(held.get(name, ""), str)), None)
    if wrong:
        raise GuideError(f"{where} {wrong!r} has to be a text.")
    if held.get("gives") not in (DECIDES, NOTE):
        raise GuideError(f"{where} 'gives' has to be {DECIDES!r} or {NOTE!r}.")
    needs = held.get("needs")
    if not isinstance(needs, list):
        raise GuideError(f"{where} 'needs' has to be a list.")
    unknown = [need for need in needs if not isinstance(need, str) or need not in HOLDS and need not in PROMPTS]
    if unknown:
        raise GuideError(f"{where} 'needs' does not know {unknown[0]!r}. It takes {', '.join([*HOLDS, *PROMPTS])}.")
    return Listed(**{name: held.get(name, "") for name in (*TEXTS, *MORE)}, gives=held["gives"], needs=tuple(needs))


def holds(copy: dict) -> set[str]:
    """What the copy of a response holds, by the words of HOLDS.

    A copy leaves out the times and every signature, and of the probabilities it keeps those of the
    first word alone. A coding session does not save the full request.
    """
    calls, settings = copy.get("steps") or [], copy.get("settings") or {}
    there = {
        "text": bool(copy.get("response")), "prompt": bool(copy.get("prompt")), "request": bool(settings), "seed": settings.get("seed") is not None,
        "prompt_count": copy.get("prompt_tokens") is not None or any(call.get("input") or call.get("cache_read") or call.get("cache_write") for call in calls),
        "response_count": copy.get("completion_tokens") is not None or any(call.get("output") for call in calls),
    }
    return {name for name, held in there.items() if held}


def reads(one: Listed, held: list[set[str]]) -> tuple[int, list[str]]:
    """How many responses hold everything a mechanism needs of them, and what none of them holds."""
    needs = [need for need in one.needs if need in HOLDS]
    return sum(set(needs) <= there for there in held), [need for need in needs if not any(need in there for there in held)]
