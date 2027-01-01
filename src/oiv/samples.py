"""Samples. Small pieces of what a model did in a session, picked by a person to have the model authenticated.

One thing a model did is one sample: a tool call, a piece of code, a response or its thinking. An
authentication takes ten of them or more, and each of the first ten fills a frame that says which
kind is needed. spec/samples.md says why these kinds.

Nothing here opens a connection. A pick is kept as exact copies in one file on this computer.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import time
from dataclasses import asdict, dataclass, fields
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from oiv.home import Home, HomeError
from oiv.reports import plain
from oiv.sessions import opencode
from oiv.sessions.opencode import CHANGES, RUNS, Part

FORMAT = "oiv-samples/1"
# What a sample is. The last two say when it came, which a tool call, code and a response can each have beside their kind.
TOOL, CODE, LONG, SHORT, THINKING, AFTER_EDIT, AFTER_ERROR = "tool", "code", "long", "short", "thinking", "after-edit", "after-error"
ANY = "any"  # a frame that the session holds no fitting sample for
FRAMES = (TOOL, TOOL, CODE, CODE, AFTER_EDIT, AFTER_ERROR, LONG, LONG, SHORT, THINKING)
LEAST, MOST = len(FRAMES), 40
SCARCE = (AFTER_ERROR, AFTER_EDIT, THINKING, LONG, SHORT, CODE, TOOL)  # the order in which frames get a sample, the hardest to fill first
WORDS = 150  # words from which a response counts as long
SCRIPT = 5  # lines from which a command counts as code
_FENCE = re.compile(r"^\s*(```|~~~)")


class Refused(ValueError):
    """A pick that makes no authentication. The message is written for a reader."""


@dataclass(frozen=True)
class Sample:
    """One thing a model did in a session."""
    id: str  # its place, and the first letters of a fingerprint, so a session that changed gives another one
    place: int  # the message or the response of the session it belongs to
    kind: str
    after: str  # "edit" or "error" when it is the next thing the model did after one
    model: str
    provider: str
    prompt: str
    part: Part
    before: Part | None = None  # the edit or the error it came after

    @property
    def fits(self) -> tuple[str, ...]:
        """The kinds of frames it can fill, the hardest to fill first."""
        came = {"edit": (AFTER_EDIT,), "error": (AFTER_ERROR,)}.get(self.after, ())
        return (*came, self.kind, *((TOOL,) if self.part.kind == "tool" and self.kind != TOOL else ()))


# what a part of a session is ----------------------------------------------------------------------
def _held(written: str) -> dict:
    """What a part holds as JSON, by name. Nothing for anything else."""
    try:
        held = json.loads(written) if written else {}
    except (ValueError, RecursionError):
        return {}
    return held if isinstance(held, dict) else {}


def _mostly_code(text: str) -> bool:
    """True for a text in which more lines stand inside fences than outside them."""
    inside, code, other = False, 0, 0
    for line in text.splitlines():
        if _FENCE.match(line):
            inside = not inside
        elif line.strip():
            code, other = code + inside, other + (not inside)
    return code > other


def _kind(part: Part) -> str:
    if part.kind == "reasoning":
        return THINKING
    if part.kind != "tool":
        return CODE if _mostly_code(part.text) else LONG if len(part.text.split()) >= WORDS else SHORT
    given = _held(part.input)
    script = next((given[name] for name in ("command", "code") if isinstance(given.get(name), str)), "") if part.name in RUNS else ""
    return CODE if part.name in CHANGES or len(script.strip().splitlines()) >= SCRIPT else TOOL


def failed(part: Part) -> bool:
    """True for a tool call that went wrong, or for a command that said so when it ended."""
    return part.kind == "tool" and (part.status == "error" or _held(part.metadata).get("exit") not in (None, 0))


def _whole(part: Part) -> bool:
    return bool(part.name or _held(part.input)) and part.status not in ("pending", "streaming", "running") if part.kind == "tool" else bool(part.text.strip())


def _sample(place: str, message: int, part: Part, model: str, provider: str, prompt: str, before: Part | None) -> Sample:
    mark = hashlib.sha256(json.dumps([asdict(part), prompt], sort_keys=True).encode("ascii")).hexdigest()[:6]
    after = "" if before is None else "error" if failed(before) else "edit"
    return Sample(f"{place}-{mark}", message, _kind(part), after, model, provider, prompt, part, before)


def of(session, held: list) -> list[Sample]:
    """Every sample of a session, in the order they came. `held` is its messages from OpenCode or the responses of a run file."""
    if session.kind != opencode.KIND:
        return [_sample(str(turn.index), turn.index, Part("text", turn.answer), turn.model or session.claimed_model or "",
                        turn.provider or session.provider or session.via or "", turn.prompt or "", None)
                for turn in held if turn.ok and (turn.answer or "").strip()]
    found = []
    for exchange in held:
        before = None  # a new message starts over, since what comes next follows its words
        for step in exchange.steps:
            for at, part in enumerate(step.parts):
                if not _whole(part):
                    continue
                thinks = part.kind == "reasoning"
                found.append(_sample(f"{exchange.index}.{step.index}.{at}", exchange.index, part, step.model, step.router, exchange.text, None if thinks else before))
                if not thinks:  # thinking is passed over, because the next thing the model does is what tells
                    before = part if failed(part) or part.kind == "tool" and part.name in CHANGES else None
    return found


# the frames ------------------------------------------------------------------------------------------
def _match(held: list[Sample], frames: list[str]) -> list[int | None]:
    """For each frame that names a kind the place of a sample in it. As many frames as can be are filled at once, the scarce kinds first."""
    filled: list[int | None] = [None] * len(frames)

    def find(frame: int, tried: set[int]) -> bool:
        for at, sample in enumerate(held):
            if at in tried or frames[frame] not in sample.fits:
                continue
            tried.add(at)
            other = next((other for other, one in enumerate(filled) if one == at), None)
            if other is None or find(other, tried):  # the sample moves over when the frame it stood in finds another one
                filled[frame] = at
                return True
        return False

    for frame in sorted((at for at, kind in enumerate(frames) if kind in SCARCE), key=lambda at: SCARCE.index(frames[at])):
        find(frame, set())
    return filled


def frames(held: list[Sample]) -> list[str]:
    """The ten frames of a session. One that none of its samples can fill beside the others takes any sample."""
    return [kind if at is not None else ANY for kind, at in zip(FRAMES, _match(held, list(FRAMES)))]


def place(held: list[Sample], wanted: list[str]) -> list[int | None]:
    """Which of some samples stands in which frame. None for a frame that stays empty."""
    filled = _match(held, wanted)
    left = iter([at for at in range(len(held)) if at not in filled])
    return [next(left, None) if kind == ANY else at for kind, at in zip(wanted, filled)]


# what is kept ------------------------------------------------------------------------------------------
NAMES = {TOOL: "Tool call", CODE: "Code", AFTER_EDIT: "After an edit", AFTER_ERROR: "After an error", LONG: "Long response", SHORT: "Short response",
         THINKING: "Thinking", ANY: "Any sample"}


@dataclass(frozen=True)
class Set:
    """The samples somebody picked, as their file holds them."""
    id: str
    at: float
    session: str
    title: str
    model: str
    provider: str
    coding: bool
    samples: list


def part(copy: dict, name: str = "part") -> Part | None:
    """A part of a copied sample, in the shape a session has it."""
    return Part(**copy[name]) if copy.get(name) else None


def _sound(copy) -> bool:
    return (isinstance(copy["id"], str) and copy["kind"] in NAMES and copy["after"] in ("", "edit", "error") and isinstance(copy["prompt"], str)
            and isinstance(part(copy).text, str) and (copy["before"] is None or isinstance(part(copy, "before").text, str)))


@lru_cache(maxsize=64)
def _read(path: str, stamp: tuple) -> Set | None:
    """A file as a set of samples. None for one that holds something else, since anybody can change it by hand."""
    try:
        held = json.loads(Path(path).read_text(encoding="utf-8"))
        if held["format"] != FORMAT or held["id"] != Path(path).stem:
            return None
        kept = Set(**{field.name: held[field.name] for field in fields(Set)})
        sound = (isinstance(kept.at, (int, float)) and math.isfinite(kept.at) and all(isinstance(text, str) for text in (kept.session, kept.title, kept.model, kept.provider))
                 and isinstance(kept.coding, bool) and isinstance(kept.samples, list) and kept.samples and all(map(_sound, kept.samples)))
        return kept if sound else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


class Sets:
    """The picks, one file for each, readable by their owner alone."""

    def __init__(self, home: Home):
        self._home = home

    def path(self, id: str) -> Path:
        return self._home.place("samples", f"{id}.json")

    def load(self, id: str) -> Set | None:
        try:
            path = self.path(id)
            status = path.stat()
        except (OSError, HomeError):
            return None
        return _read(str(path), (status.st_mtime_ns, status.st_size, status.st_ino))

    def all(self) -> list[Set]:
        """Every pick, the newest first."""
        found = [self.load(path.stem) for path in self._home.place("samples").glob("*.json")]
        return sorted((one for one in found if one), key=lambda one: (one.at, one.id), reverse=True)

    def open(self, session, held: list[Sample], chosen: Iterable[str], title: str = "") -> str:
        """Keeps copies of the chosen samples and returns the id of the authentication, which sorts by time. `title` is what the session is called."""
        chosen, by_id = list(chosen), {one.id: one for one in held}
        if len(set(chosen)) != len(chosen):
            raise Refused("You picked a sample twice.")
        if len(chosen) < LEAST:
            raise Refused(f"Pick at least {LEAST} samples.")
        if len(chosen) > MOST:
            raise Refused(f"Pick at most {MOST} samples.")
        if not set(chosen) <= by_id.keys():
            raise Refused("This session changed. Pick its samples again.")
        picked = [one for one in held if one.id in set(chosen)]
        ways = {(one.model, one.provider) for one in picked}
        if len(ways) > 1:
            raise Refused("Pick samples of one model from one provider.")
        wanted = frames([one for one in held if (one.model, one.provider) in ways])
        empty = next((kind for kind, at in zip(wanted, place(picked, wanted)) if at is None), None)
        if empty:
            raise Refused(f'The frame "{NAMES[empty]}" is still empty.')
        now = time.time()
        made = f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}-{secrets.token_hex(3)}"
        ((model, provider),) = ways
        kept = Set(id=made, at=now, session=session.id, title=title or session.title or "", model=model, provider=provider, coding=bool(session.coding),
                   samples=[{"id": one.id, "kind": one.kind, "after": one.after, "prompt": one.prompt, "part": asdict(one.part),
                             "before": asdict(one.before) if one.before else None} for one in picked])
        self._home.write(self.path(made), json.dumps(plain({"format": FORMAT, **asdict(kept)}), ensure_ascii=False) + "\n")
        return made

    def forget(self, id: str) -> None:
        self._home.remove(self.path(id))
