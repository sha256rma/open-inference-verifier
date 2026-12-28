"""Authentications. A buyer sends chosen responses, and somebody else finds out what they show.

A request holds exact copies of the responses, in the order they count, and a record of every
step. The copies name no host. Whoever reads them picks the mechanisms, sees the pointer move
and can ask the buyer for more responses. The rule of evidence.py gives the result. A person
can hold it back as Can't tell and can never choose another one.

A program of the config can decide beside the text audit. Then each of them has a line of its own,
which is fixed when the buyer sends. together.py says how.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass, fields, replace
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Iterable

from oiv import guide, programs, together
from oiv.evidence import LINE, Rule, in_turn, readable
from oiv.home import Home, HomeError
from oiv.library import STANDARD, Choice, Library, Mechanism, Trusted
from oiv.pipeline import ReferenceInfo
from oiv.redact import redact
from oiv.references.probe_runs import DEFAULT_STATISTICS
from oiv.reports import Reports, part_of, plain
from oiv.sessions import opencode
from oiv.sessions.probe_runs import Session, Turn, question_tests
from oiv.verify import DIFFERS, MATCH, NOTES, SCALE, UNCLEAR, line_of
from oiv.verifying import Found, Subject, keep, read

FORMAT = "oiv-authentication/1"
LEAST, USUAL, MOST = 10, 100, 300  # responses a request needs, responses a pick holds at first, and the most that go out at once
AT_RANDOM, BY_HAND = "at random", "by hand"  # how a pick was made
OPEN, ASKED, DONE = "open", "asked", "done"  # a request waits for whoever reads it, or for the buyer, or it has ended
BUYERS = {"prompt", "request", "seed"}  # what the buyer sent for a response, by the words of the guide. The rest comes from the host
LATE = "It came after the buyer sent these responses, so it takes no part."
# What a response is. For one to a test's prompt it is the way its test compares responses, and for a message it is what the model did.
WAYS = ("one-word", "first-word", "hamming-full", "hamming-50")
TEXT, CODE, TOOLS, OTHER = "text", "code", "tools", "other"
_STEP = ("finish", "input", "cache_read", "cache_write", "output", "reasoning", "error", "helper")  # what a copy keeps of a call to a model
_PART = {"name", "method", "outcome", "value", "mark", "answers", "detail", "mechanism"}  # what every finding holds
_writing = threading.Lock()


class Refused(ValueError):
    """Something a request does not allow. The message is written for a reader."""


# the pick ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Offer:
    """One response of a session that a buyer can send."""
    index: int  # its place in the session
    key: str  # what a pick takes one of in turn, which is the prompt or the kind of a message
    kind: str
    known: bool  # True when a mechanism holds something to compare it with


def offers(session: Session, turns: list, known: set[str]) -> list[Offer]:
    """The responses of a session that came back. `known` names the prompts that a mechanism can read responses to."""
    if session.kind == opencode.KIND:
        return [Offer(turn.index, kind, kind, False) for turn in turns if (kind := _did(session, turn.steps))]
    tests = question_tests(session)
    return [Offer(turn.index, turn.question or "", way_of(tests, turn.test), turn.question in known) for turn in turns if turn.ok]


def _did(session: Session, steps: list[opencode.Step]) -> str:
    """What the model did for a message, or nothing while no whole response of the session's own model is there."""
    if not steps or not steps[-1].finish or steps[-1].error or any(step.model not in ("", session.claimed_model) for step in steps):
        return ""
    parts = [part for step in steps for part in step.parts]
    texts = [part.text for part in parts if part.kind == "text"]
    if any(part.kind == "tool" for part in parts):
        return TOOLS
    return "" if not texts else CODE if any("```" in text for text in texts) else TEXT


def way_of(tests: dict, test: str | None) -> str:
    """The kind of the responses to a test's prompts, by the way that test compares them."""
    ways = (tests.get(test) or {}).get("statistics") or DEFAULT_STATISTICS.get(test or "", [])
    return next((way for way in WAYS if way in ways), OTHER)


def draw(offered: list[Offer], count: int, seed: str) -> list[int]:
    """The places of so many responses, picked at random, in the order they count.

    One response to each prompt comes before a second to any, and those that a mechanism can read
    come first. No pick looks at what a response says. Under one seed a larger pick starts with
    the smaller one, so nobody can draw again until a pick suits them.
    """
    chance, picked = random.Random(f"pick/{seed}"), []
    for known in (True, False):
        rows: OrderedDict[str, list[int]] = OrderedDict()
        for offer in offered:
            if offer.known is known:
                rows.setdefault(offer.key, []).append(offer.index)
        order = list(rows)
        chance.shuffle(order)
        for key in order:
            chance.shuffle(rows[key])
        deepest = max(map(len, rows.values()), default=0)
        picked += [rows[key][depth] for depth in range(deepest) for key in order if depth < len(rows[key])]
    return picked[:max(0, count)]


def sending(session: Session, turns: list, known: set[str], chosen: Iterable[int], before: Iterable[int] = ()) -> tuple[list[dict], str, int]:
    """What goes out for the places a buyer chose: the copies, how they were picked, and out of how many.

    `before` holds the places that went out already. A pick counts as made at random when it is the one
    OIV would have made for as many responses, and it then keeps the order of that pick.
    """
    chosen, gone = list(chosen), set(before)
    left = [offer for offer in offers(session, turns, known) if offer.index not in gone]
    drawn = draw(left, len(chosen), session.id)
    if set(chosen) == set(drawn) and len(chosen) == len(drawn):
        return copies(session, turns, drawn), AT_RANDOM, len(left)
    if not set(chosen) - gone <= {offer.index for offer in left}:
        raise Refused("This session does not hold every response you chose.")
    return copies(session, turns, sorted(chosen)), BY_HAND, len(left)


# the copies ------------------------------------------------------------------------------------
def copies(session: Session, turns: list, places: Iterable[int]) -> list[dict]:
    """Exact copies of some responses of a session. They leave out what names the host, when it was asked and what it was paid."""
    by_place, tests = {turn.index: turn for turn in turns}, {} if session.kind == opencode.KIND else question_tests(session)
    return [_message(session, by_place[place]) if session.kind == opencode.KIND else _turn(by_place[place], tests) for place in places]


def _turn(turn: Turn, tests: dict) -> dict:
    return {"index": turn.index, "kind": way_of(tests, turn.test), "test": turn.test, "question": turn.question, "prompt": turn.prompt or "",
            "settings": dict(turn.settings or {}), "response": turn.answer, "reasoning": turn.reasoning, "finish": turn.finish,
            "prompt_tokens": turn.prompt_tokens, "completion_tokens": turn.completion_tokens, "reasoning_tokens": turn.reasoning_tokens,
            "first_token": turn.first_token}


def _message(session: Session, exchange: opencode.Exchange) -> dict:
    said = [part.text for step in exchange.steps for part in step.parts if part.kind == "text"]
    return {"index": exchange.index, "kind": _did(session, exchange.steps), "prompt": exchange.text, "response": "\n\n".join(said),
            "steps": [{**{name: getattr(step, name) for name in _STEP}, "parts": [asdict(part) for part in step.parts]} for step in exchange.steps]}


def turn(copy: dict) -> Turn:
    """A copy in the shape a session's responses have."""
    return Turn(index=copy["index"], ts=None, test=copy.get("test"), question=copy.get("question"), prompt=copy.get("prompt"),
                settings=copy.get("settings") or {}, status=200, ok=True, answer=copy.get("response"), reasoning=copy.get("reasoning"),
                finish=copy.get("finish"), prompt_tokens=copy.get("prompt_tokens"), completion_tokens=copy.get("completion_tokens"),
                reasoning_tokens=copy.get("reasoning_tokens"), first_token=copy.get("first_token"), logprob_tokens=1 if copy.get("first_token") else 0)


def steps(copy: dict) -> list[opencode.Step]:
    """What the model did for a copied message, in the shape a session has it."""
    return [opencode.Step(index=at, ts=None, seconds=None, model="", router="", cost=0.0, **{name: step[name] for name in _STEP},
                          parts=[opencode.Part(**part) for part in step["parts"]]) for at, step in enumerate(copy.get("steps") or [])]


def digest(sent: list[dict]) -> str:
    """A fingerprint of the responses that went out together, in their order."""
    return hashlib.sha256(json.dumps(sent, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


# a request ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Authentication:
    """One request, as its file holds it."""
    id: str
    at: float  # when the buyer sent the first responses
    model: str  # the model the responses claim to come from
    kind: str  # of the session they were picked from
    reasoning: bool
    sent: list  # the copies, one list for each time the buyer sent some
    lines: dict  # the line of each mechanism that decides, by "text-audit" or the id of a program. Empty where the text audit decides alone
    record: list  # every step, the oldest first
    parts: list  # what each mechanism found when it last ran, in the shape a report has it
    references: list  # what they were held against. The first run fixes it
    report: str | None
    buyer: dict  # whose responses they are, which no page for whoever reads them may show

    @property
    def responses(self) -> list[dict]:
        return [copy for sent in self.sent for copy in sent]

    @property
    def state(self) -> str:
        did = [step["did"] for step in self.record]
        waits = "asked" in did and max(at for at, one in enumerate(did) if one == "asked") > max(at for at, one in enumerate(did) if one == "sent")
        return DONE if "ended" in did else ASKED if waits else OPEN

    def decides(self, part: dict) -> bool:
        """True for a finding that can give the result of this request."""
        return (SCALE if part["method"] == SCALE else part["mechanism"]) in (self.lines or (SCALE,))

    @cached_property
    def leading(self) -> dict | None:
        """The finding that the pointer follows, or None before a mechanism that decides has run."""
        return together.leading(filter(self.decides, self.parts))

    @property
    def outcome(self) -> str:
        """What the rule says so far."""
        return self.leading["outcome"] if self.leading and self.leading["outcome"] in (MATCH, DIFFERS) else UNCLEAR

    @property
    def position(self) -> float | None:
        """Where the pointer stands, or None before a mechanism moved it."""
        return self.leading and self.leading["value"]

    @property
    def read(self) -> int:
        """How many responses the pointer took, or the longest run where the text audit decides alone or none moved it."""
        return self.leading["answers"] if self.lines and self.leading else max((step["read"] for step in self.record if step["did"] == "ran"), default=0)

    @property
    def audit(self) -> dict | None:
        """What the text audit found, or None before it has run. With several references it is the one that explains the responses best."""
        return together.leading(part for part in self.parts if part["method"] == SCALE)

    @property
    def more(self) -> int:
        """How many more responses to ask for. The pace of the text audit tells it, and nobody knows the pace of a program."""
        if self.lines and SCALE not in self.lines:
            return USUAL
        return worth(self.audit["value"], self.audit["mark"]) if self.audit else worth(0.0, self.lines.get(SCALE, LINE))

    @property
    def fresh(self) -> int:
        """How many responses no run has seen yet."""
        ran = max((at for at, step in enumerate(self.record) if step["did"] == "ran"), default=-1)
        return sum(step["count"] for step in self.record[ran + 1:] if step["did"] == "sent")

    def turns(self) -> list[Turn]:
        """The responses in the order they are read. Each sending follows the one before it, so a later run goes on where the last one stood."""
        return [one for sent in self.sent for one in in_turn([turn(copy) for copy in sent])]

    def ordered(self) -> list[dict]:
        """The copies themselves in that order."""
        by_place = {copy["index"]: copy for copy in self.responses}
        return [by_place[turn.index] for turn in self.turns()]


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _outcome(value) -> bool:
    return value in (MATCH, DIFFERS, UNCLEAR)


def _part(part: dict, responses: int) -> bool:
    """True for a finding that the pages can show. One of a program says where its pointer stood after each response it read."""
    sound = _PART <= part.keys() and isinstance(part["outcome"], str) and (part["value"] is None or _number(part["value"]))
    if sound and part["method"] in (SCALE, programs.METHOD) and part["value"] is not None:
        sound = _number(part["mark"]) and part["mark"] > 0  # the line that its pointer goes to
    if part["method"] == programs.METHOD:
        places, trail = part["detail"]["places"], part["detail"]["trail"]
        return sound and len(places) == len(trail) and set(places) <= set(range(responses)) and all(map(_number, trail))
    return sound


# What a step of a record holds besides when it was, each with what makes it sound.
_STEPS = {
    "sent": {"count": _count, "of": _count, "how": lambda how: how in (AT_RANDOM, BY_HAND), "digest": lambda text: isinstance(text, str)},
    "ran": {"mechanisms": lambda names: isinstance(names, list) and all(isinstance(name, str) for name in names), "read": lambda read: read == 0 or _count(read),
            "of": _count, "before": _number, "after": lambda after: after is None or _number(after), "outcome": _outcome},
    "asked": {"count": _count},
    "ended": {"outcome": _outcome},
}


@lru_cache(maxsize=64)
def _read(path: str, stamp: tuple) -> Authentication | None:
    """A request as its file holds it. None for a file that holds something else, since anybody can change one by hand."""
    try:
        held = {"lines": {}, **json.loads(Path(path).read_text(encoding="utf-8"))}  # an older file has no lines
        if held["format"] != FORMAT or held["id"] != Path(path).stem:
            return None
        kept = Authentication(**{field.name: held[field.name] for field in fields(Authentication)})
        sound = (_number(kept.at) and isinstance(kept.model, str) and isinstance(kept.buyer["session"], str) and isinstance(kept.buyer["host"], str)
                 and kept.sent and all(sent and all(isinstance(copy["index"], int) and isinstance(copy["kind"], str) for copy in sent) for sent in kept.sent)
                 and kept.record[0]["did"] == "sent"
                 and all(_number(step["at"]) and all(fits(step[name]) for name, fits in _STEPS[step["did"]].items()) for step in kept.record)
                 and sum(step["count"] for step in kept.record if step["did"] == "sent") == len(kept.responses)
                 and all(_part(part, len(kept.responses)) for part in kept.parts)
                 and isinstance(kept.references, list) and (kept.report is None or isinstance(kept.report, str))
                 and all(_number(line) and line > 0 for line in kept.lines.values()) and _outcome(kept.outcome))
        return kept if sound else None
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, RecursionError):
        return None


class Authentications:
    """The requests, one file for each, readable by their owner alone."""

    def __init__(self, home: Home):
        self._home = home

    def path(self, id: str) -> Path:
        return self._home.place("authentications", f"{id}.json")

    def load(self, id: str) -> Authentication | None:
        try:
            path = self.path(id)
            status = path.stat()
        except (OSError, HomeError):
            return None
        return _read(str(path), (status.st_mtime_ns, status.st_size, status.st_ino))

    def all(self) -> list[Authentication]:
        """Every request, the newest first. A file that is none is passed over."""
        found = [self.load(path.stem) for path in self._home.place("authentications").glob("*.json")]
        return sorted((one for one in found if one), key=lambda one: (one.at, one.id), reverse=True)

    def of(self, session: str) -> Authentication | None:
        """The newest request with responses of a session."""
        return next((one for one in self.all() if one.buyer["session"] == session), None)

    def forget(self, id: str) -> None:
        self._home.remove(self.path(id))

    def need(self, id: str) -> Authentication:
        """A request that is still going on."""
        kept = self.load(id)
        if kept is None:
            raise Refused("This authentication is gone.")
        if kept.state == DONE:
            raise Refused("This authentication has ended.")
        return kept

    def _save(self, kept: Authentication) -> None:
        self._home.write(self.path(kept.id), json.dumps(plain({"format": FORMAT, **asdict(kept)}), ensure_ascii=False) + "\n")

    # what a buyer does ------------------------------------------------------------------------
    def open(self, session: Session, host: str, sent: list[dict], how: str, of: int, lines: dict[str, float] | None = None) -> str:
        """Makes a request from the first responses and returns its id, which sorts by time. `own_lines` works out the lines."""
        if len(sent) < LEAST:
            raise Refused(f"An authentication needs at least {LEAST} responses.")
        sent, now = _fit(sent, []), time.time()
        made = f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}-{secrets.token_hex(3)}"
        self._save(Authentication(
            id=made, at=now, model=session.claimed_model or "", kind=session.kind, reasoning=session.reasoning, sent=[sent], lines=lines or {},
            record=[_sent(sent, how, of, now)], parts=[], references=[], report=None,
            buyer={"session": session.id, "source": session.source, "host": host, "started": session.started, "digest": session.digest}))
        return made

    def send(self, id: str, sent: list[dict], how: str, of: int) -> None:
        """Adds the responses that somebody asked the buyer for."""
        with _writing:
            kept = self.need(id)
            if kept.state != ASKED:
                raise Refused("Nobody asked for more responses.")
            sent = _fit(sent, kept.responses)
            self._save(replace(kept, sent=[*kept.sent, sent], record=[*kept.record, _sent(sent, how, of, time.time())]))

    # what whoever reads the responses does -----------------------------------------------------
    def ran(self, id: str, sendings: int, names: list[str], found: Found) -> Authentication:
        """Keeps what a run over the first so many sendings found, and gives back the request as it stands now."""
        with _writing:
            kept = self.need(id)
            if len(kept.sent) != sendings:
                raise Refused("More responses came in during the run. Run the mechanisms again.")
            again, held = {part["mechanism"] for part in found.parts}, {one["id"] for one in kept.references}
            now = replace(kept, parts=[*(part for part in kept.parts if part["mechanism"] not in again), *found.parts],
                          references=[*kept.references, *(one for one in found.references if one["id"] not in held)])
            moved = any(map(kept.decides, found.parts))
            now = replace(now, record=[*kept.record, {
                "did": "ran", "at": time.time(), "mechanisms": names, "read": found.read, "of": found.total,
                "before": kept.position or 0.0, "after": now.position if moved else None, "outcome": now.outcome}])
            self._save(now)
        return now

    def ask(self, id: str, count: int) -> None:
        """Asks the buyer for more responses of the same session."""
        with _writing:
            kept = self.need(id)
            if kept.outcome != UNCLEAR:
                raise Refused("The evidence is enough, so nobody needs more responses.")
            if kept.state == ASKED:
                raise Refused("The buyer has not sent the last ones yet.")
            if not 1 <= count <= MOST:
                raise Refused(f"Ask for 1 to {MOST} responses.")
            self._save(replace(kept, record=[*kept.record, {"did": "asked", "at": time.time(), "count": count}]))

    def end(self, id: str, outcome: str, reports: Reports, names: dict[str, str] | None = None) -> str:
        """Ends a request with the result of the rule, or with Can't tell, and returns the id of its report. `names` tells what
        the programs of the config are called."""
        with _writing:
            kept = self.need(id)
            if outcome not in (kept.outcome, UNCLEAR):
                raise Refused("The evidence does not say that. The rule gives the result, and you can only hold it back.")
            record = [*kept.record, {"did": "ended", "at": time.time(), "outcome": outcome}]
            subject = Subject(kept.buyer["session"], kept.buyer["host"], kept.model, kept.buyer.get("source") or "", kept.kind, kept.buyer.get("started"))
            called = {**(names or {}), **{part["mechanism"]: part["name"] for part in kept.parts}, SCALE: STANDARD[SCALE][0]}
            lines = {"lines": {called.get(one, one): line for one, line in kept.lines.items()}} if kept.lines else {}
            made = keep(reports, subject, Found(outcome, kept.parts, kept.references, kept.read, len(kept.responses)),
                        authentication={"id": id, "record": record, "held_back": kept.outcome if outcome != kept.outcome else None, **lines})
            self._save(replace(kept, record=record, report=made))
        return made


def _fit(sent: list[dict], before: list[dict]) -> list[dict]:
    """The copies as they are kept, once nothing speaks against sending them."""
    places, gone = [copy["index"] for copy in sent], {copy["index"] for copy in before}
    if not sent:
        raise Refused("Choose at least one response.")
    if len(sent) > MOST:
        raise Refused(f"At once you can send at most {MOST} responses.")
    if len(set(places)) != len(places):
        raise Refused("You chose a response twice.")
    if gone & set(places):
        raise Refused("You sent some of these responses already.")
    return plain(sent)


def _sent(sent: list[dict], how: str, of: int, at: float) -> dict:
    return {"did": "sent", "at": at, "count": len(sent), "of": of, "how": how, "digest": digest(sent)}


# what the mechanisms can do -----------------------------------------------------------------------
@dataclass(frozen=True)
class Offered:
    """One mechanism for a request, with how many of its responses it can read."""
    choice: Choice
    reads: int
    decides: bool = False  # True when its finding can give the result
    line: float | None = None  # its own line, where the buyer's sending fixed one


def known(library: Library, session: Session, turns: list) -> set[str]:
    """The prompts of a session that a mechanism can read responses to."""
    if session.kind == opencode.KIND:
        return set()
    asked = {turn.question for turn in turns if turn.ok and turn.question}
    return {question for choice in library.choices(session, asked) if choice.how == "saved" for question in choice.reference.questions}


def own_lines(library: Library, session: Session, turns: list, sent: list[dict]) -> dict[str, float]:
    """The line of each mechanism that can decide in a request with these copies. Empty where only the text audit can, which keeps the
    line that somebody set for it.

    They rest on the config and on what the buyer sent, never on what came back. So they are fixed before
    anybody has read a response, and a host moves none when it fails a prompt or leaves a number out.
    Whoever can read nothing of what the buyer sent drops out and leaves its share to the others.
    """
    asked = set() if session.kind == opencode.KIND else {turn.question for turn in turns if turn.question}
    # The host reports the tokens of thinking, by which a session gets its reference. So a reference of either kind counts here.
    audits = [choice for thinks in (False, True) for choice in library.choices(replace(session, reasoning=thinks), asked) if SCALE in choice.mechanism.methods]
    ready = [choice for choice in audits if choice.how == "saved"]
    named = [program for program in library.config.programs if program.share and programs.spelled(program, session.claimed_model)]
    shares = {SCALE: 1 - math.fsum(program.share for program in named)} if ready else {}
    shares |= {program.id: program.share for program in named if any(BUYERS.intersection(program.needs) <= guide.holds(copy) for copy in sent)}
    if not shares.keys() - {SCALE}:
        return {}
    return together.lines(shares, max((line_of(choice.mechanism.marks) for choice in ready or audits), default=LINE))


def mechanisms(library: Library, kept: Authentication) -> list[Offered]:
    """Every mechanism for the model of a request. None of them has read anything yet, so the counts look at no response."""
    turns, found = kept.turns(), []
    for choice in library.choices(_stand_in(kept, turns), {turn.question for turn in turns if turn.question}):
        decides, reads = SCALE in choice.mechanism.methods, _reads(choice, turns)
        if decides and reads and kept.lines and SCALE not in kept.lines:
            choice, reads = replace(choice, how="cannot", why=LATE), 0
        found.append(Offered(choice, reads, decides, kept.lines.get(SCALE) if decides else None))
    return found + [Offered(_named(program), len(programs.reads(program, kept.responses)), program.id in kept.lines, kept.lines.get(program.id))
                    for program in library.config.programs if programs.spelled(program, kept.model)]


def _named(program: programs.Program) -> Choice:
    """A program of the config in the shape the other mechanisms have."""
    config = Trusted("config", "Your config file", "config")
    return Choice(Mechanism(program.id, redact(program.name), redact(program.looks_for), "", (programs.METHOD,), config), None, programs.METHOD)


def _stand_in(kept: Authentication, turns: list[Turn]) -> Session:
    """What the library has to know of the session the responses came from, worked out from the copies alone."""
    return Session(id=kept.id, source="", path=Path(), tag=None, route="", route_info=None, claimed_model=kept.model, via=None, questions=None,
                   settings={}, turns=len(turns), ok=len(turns), prompt_tokens=sum(turn.prompt_tokens or 0 for turn in turns),
                   completion_tokens=sum(turn.completion_tokens or 0 for turn in turns), with_probabilities=sum(turn.first_token is not None for turn in turns),
                   reasoning=kept.reasoning, digest=kept.buyer.get("digest") or "", kind=kept.kind)


def _reads(choice: Choice, turns: list[Turn]) -> int:
    if choice.how != "saved":
        return 0
    reference: ReferenceInfo = choice.reference
    held = {question: reference.held_each.get(question, 1) for question in reference.questions}
    counts = {"token-count": lambda turn: turn.prompt_tokens is not None, "first-token": lambda turn: turn.first_token is not None}
    return max(readable(turns, held, reference.tests) if method == SCALE else sum(turn.question in held and counts[method](turn) for turn in turns)
               for method in choice.mechanism.methods if method == SCALE or method in NOTES)


def run(library: Library, book: Authentications, id: str, chosen: set[str], job) -> None:
    """Reads the responses of a request with the mechanisms that were chosen, from the first response on.

    The same responses are always read in the same order with the same draws. So a run over more of them
    repeats the last one and goes on, and a line that was reached stays reached.
    """
    kept = book.need(id)
    offered = [one for one in mechanisms(library, kept) if one.choice.mechanism.id in chosen and one.reads]
    if not offered:
        raise Refused("The mechanisms you chose can read none of these responses.")
    choices = [one.choice for one in offered if one.choice.how != programs.METHOD]
    fixed = {one["id"]: one["digest"] for one in kept.references}
    if any(fixed.get(choice.reference.id, choice.reference.run_digest) != choice.reference.run_digest for choice in choices):
        raise Refused("A mechanism compares with other responses now than in the first run, so OIV cannot go on with this reading.")
    lines = {part["mechanism"]: part["mark"] for part in kept.parts if part["method"] == SCALE and part["mark"] is not None}
    choices = [_at_line(choice, lines.get(choice.mechanism.id)) for choice in choices]
    found = read(library, choices, kept.turns(), job, f"authentication/{digest(kept.sent[0])[:16]}", exclude=kept.buyer.get("digest") or None, in_order=True,
                 own=kept.lines.get(SCALE)) if choices else Found(UNCLEAR, [], [], 0, len(kept.responses))
    parts, refused = _run_programs(library, kept, [one for one in offered if one.choice.how == programs.METHOD], found.parts, job)
    if parts or choices:  # what the others found stays, also when a program was refused
        now = book.ran(id, len(kept.sent), [*(choice.mechanism.name for choice in choices), *(part["name"] for part in parts)],
                       replace(found, parts=[*found.parts, *parts], read=max([found.read, *(part["answers"] for part in parts)])))
        job.tell("Done", stage="done", outcome=now.outcome, answers=now.read, total=len(now.responses))
    if refused:
        raise Refused(" ".join(refused))


def _run_programs(library: Library, kept: Authentication, offered: list[Offered], found: list[dict], job) -> tuple[list[dict], list[str]]:
    """What each program found, and why OIV refused the others. `found` is what the other mechanisms of this run found."""
    told, parts, refused, stop = {}, [], [], getattr(job, "stop", None)
    for part in found:
        told.setdefault(part["mechanism"], []).append(part)
    for one in offered:
        program = next(program for program in library.config.programs if program.id == one.choice.mechanism.id)
        job.tell(f"Running {one.choice.mechanism.name}", stage="judging", found=dict(told), answers=0, total=0)
        try:
            part = programs.judge(library.home, library.config.path, program, kept.model, kept.ordered(), one.line,
                                  lambda: stop is not None and stop.is_set(), next((part for part in kept.parts if part["mechanism"] == program.id), None))
        except programs.NotRun as error:
            refused.append(str(error))
            continue
        parts.append(part_of(part, one.choice.mechanism.name, mechanism=program.id))
        told[program.id] = [parts[-1]]
    job.tell(found=dict(told))
    return parts, refused


def _at_line(choice: Choice, line: float | None) -> Choice:
    """The mechanism with the line it had in its first run, whatever line somebody has set since."""
    return choice if line is None else replace(choice, mechanism=replace(choice.mechanism, marks={**choice.mechanism.marks, SCALE: line}))


def fewest(line: float = LINE) -> int:
    """The fewest responses with which the pointer can reach Matches."""
    return math.ceil(line / Rule().points(1.0))


def needed(position: float, line: float = LINE) -> int:
    """How many more responses Matches takes from here on average, for a host that serves the real model."""
    return max(1, math.ceil((line - position) / Rule().gain))


def worth(position: float, line: float = LINE) -> int:
    """How many more responses to ask for, in tens. With so many, more than 8 in 10 hosts that serve the real model reach Matches."""
    return math.ceil(1.5 * needed(position, line) / 10) * 10
