"""Stands between a program such as OpenCode and the router. With Guardrails on, a call goes to a host that passed.

The program sends its calls here with its own key. The model comes from the call. When a
verification exists for that model, its hosts form a ladder, cheapest first. The cheapest
host that is left gets verified, and a call goes to it once it Matches. A host that does not
pass moves the next verification one step up the ladder. The host in use gets verified again
after a few calls (`every`) and once its result is a day old. A call that finds no host that
passed gets refused here. It never reaches a host, so nothing is paid for it.

That is all a hold is. Calls that went through before a verification failed were paid.
Between two verifications that is at most `every` calls. Calls that are on their way at the
same moment or go out while the host is asked again come on top. The questions of a
verification are paid as well, to the host that gets verified. No money goes from here to a
host. The buyer pays the router, and the router pays the host.

Verifying costs money, so it has two limits. A host that could not be verified gets asked
again only after a wait, which grows each time that happens in a row (`WAITS`). And no
verification starts once those of the last hour cost what the person allows (`cap`). Every
run of questions counts toward that, however it ended. It counts as what the router reported
plus the most that calls can have cost whose bill never came. A run that left no figure
counts as the most it was planned to cost.

Only a mechanism that reads the answers themselves can let a host through. Token counts and
first-token probabilities run beside it, and alone they verify nothing.

Other requests, and every call while Guardrails are off, go on as they came. What the program
sends goes to the router and nowhere else. A receipt says for each call what the router
reported as its cost and which report allowed it. It holds no prompt and no answer.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Callable

from oiv import asking, hosts
from oiv.library import Choice, Library
from oiv.pipeline import unpicked
from oiv.prices import ROUTER, Listing
from oiv.reports import Reports
from oiv.sessions.probe_runs import Session
from oiv.verify import DIFFERS, MATCH, SCALE, UNCLEAR
from oiv.verifying import Subject, verify
from oiv.wire import WireError, open_upstream

KIND, SESSION = "live", "live"  # the kind of its jobs, and what its reports name in place of a session
REFUSED = 422  # a program that gets this shows the words and does not try again
# The headers with which programs name a session: OpenCode, Claude Code, Codex, goose, then the three names that pi uses.
SESSIONS = ("x-opencode-session-id", "x-claude-code-session-id", "session-id", "agent-session-id", "x-session-id", "session_id", "x-session-affinity")
EVERY = (5, 10, 25, 50)  # calls between two verifications, to choose from
PACE = 10
CAPS = (0.25, 1.0, 5.0, 25.0)  # dollars that verifying may cost in an hour, to choose from
CAP = 1.0
WAITS = (60, 120, 240, 480)  # seconds until a host that could not be verified is asked again, the first to the fourth time in a row and from then on
HOUR = 3600  # seconds over which the cost of verifying is added up, and the age at which the router's list is read again
DAY = 86400  # seconds for which a result counts
TRIES = 3  # hosts that one waiting call has verified at most
SETTINGS, KEPT, SPENT = "guardrails", "guarded", "live-paid"  # the settings that keep the switch, what was verified, and what verifying cost
CALLS = "/chat/completions"  # the one form of a call that OIV can verify
OTHERS = ("/responses", "/messages", "/completions")  # forms that it knows and cannot verify. Any other it knows by the model that its body names
COUNTS = ("/messages/count_tokens", "/responses/input_tokens")  # requests that count a prompt, so no model responds
# What makes the programs that speak a form stop asking, where that is not REFUSED. Claude Code sends a call to /messages again at 400 and 422,
# and Codex one to /responses at 403 and 422.
STOPS = {"/messages": 403, "/responses": 400}
LONGEST = 5_000_000  # bytes of an answer that is no stream, up to which its usage is read
PAID, HELD, PASSED, FAILED, STOPPED, ALLOWED = "paid", "held", "passed", "failed", "stopped", "allowed"
NONE = "No verification for this model yet"
RAISE = "You can raise the limit in Guardrails."
AWAY = ("models", "route", "preset")  # fields of a call with which the router could send it to another model or host
NAMELESS = "This call names no model, so Guardrails cannot verify it."
UNREAD = "OIV cannot read this call, so Guardrails cannot verify it."
TAIL = "OIV held this call back, so you paid nothing for it. Open Guardrails in Open Inference Verifier, then write continue here."
OFF = "OIV held this call back, so you paid nothing for it. Turn Guardrails off to send such calls without a verification."


class Refused(Exception):
    """A call that is not passed on. The message is what the program shows, and it goes out with the status."""

    def __init__(self, words: str, status: int = REFUSED):
        super().__init__(words)
        self.status = status


@dataclass(frozen=True)
class Standing:
    """What one host of a model showed."""
    outcome: str = ""  # "match", "differs" or "unclear"
    report: str = ""
    at: float | None = None
    since: int = 0  # calls that went to it after that
    trouble: str = ""  # why it could not be verified
    troubles: int = 0  # verifications in a row that ended without Matches or Differs
    fault: bool = False  # the last one stopped on a fault of this program


@dataclass(frozen=True)
class Guarded:
    """What is known about one model."""
    model: str
    tag: str = ""  # the host in use
    hosts: dict[str, Standing] = field(default_factory=dict)
    held: str = ""  # why the last walk up the ladder found no host
    allowed: bool = False  # somebody let its calls through until a host passes
    mechanisms: tuple[str, ...] = ()  # what verified it. Others start over


@dataclass
class Call:
    """One call on its way through."""
    path: str
    model: str
    session: str
    tag: str = ""
    host: str = ""
    body: bytes | None = None
    report: str = ""
    why: str = ""
    tools: bool = False
    let: bool = False  # it passes as it came, since somebody let the model's calls through
    at: float = field(default_factory=time.time)


def _number(value):
    """A count or an amount as it is, and None for anything else."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def _minute(at: float) -> str:
    """The first whole minute that is not before a moment, as a clock shows it."""
    return time.strftime("%H:%M", time.localtime(math.ceil(at / 60) * 60))


def _short(model: str) -> str:
    return model.split("/")[-1]


def _parted(model: str) -> tuple[str, str]:
    """A model's name, and what a call adds to it after a colon or an at sign. The router can then serve it in another way."""
    return re.match(r"([^:@]*)(.*)", model, re.DOTALL).groups()


def _listed(says: dict | None) -> list[str]:
    """The names in a call's list of models, which the router may try in turn."""
    found = says.get("models") if says else None
    return [name for name in (found if isinstance(found, list) else [found]) if isinstance(name, str) and name.strip()]


def keyed(model: str) -> str:
    """What the gate keeps a model's state and its jobs under. Two makers can give a model the same short name."""
    return model.strip().lower()


def blended(listing: Listing) -> float:
    """One price for a host. A call sends about three times as many tokens as it gets back."""
    return (3 * listing.prompt + listing.completion) / 4


def ladder(listed: list[Listing], tools: bool = False) -> list[Listing]:
    """The hosts that can serve a call, cheapest first. Hosts that are down, and for a call with tools those without them, stay off."""
    return sorted((one for one in listed if one.up and (one.tools or not tools)), key=lambda one: (blended(one), one.tag))


def _standing(kept) -> Standing | None:
    """What a host showed as it was kept, or None for a line that cannot be read."""
    try:
        one = Standing(**kept) if isinstance(kept, dict) else None
    except TypeError:
        return None
    good = one is not None and isinstance(one.outcome, str) and isinstance(one.report, str) and isinstance(one.trouble, str) and \
        (one.at is None or _number(one.at) is not None) and type(one.since) is int and one.since >= 0 and type(one.troubles) is int and type(one.fault) is bool
    return one if good else None


def _guarded(model: str, kept) -> Guarded:
    kept = kept if isinstance(kept, dict) else {}
    seen = kept.get("hosts") if isinstance(kept.get("hosts"), dict) else {}
    text = lambda name: kept[name] if isinstance(kept.get(name), str) else ""
    made = kept.get("mechanisms") if isinstance(kept.get("mechanisms"), list) else []
    return Guarded(model, text("tag"), {tag: one for tag, one in ((tag, _standing(one)) for tag, one in seen.items()) if one}, text("held"),
                   kept.get("allowed") is True, tuple(m for m in made if isinstance(m, str)))


def form_of(path: str) -> str:
    """The form of a call by its address, with whatever stands under it, a slash too many or the version named twice. An address of no known form is its own."""
    plain = re.sub(r"^(/v1)+(?=/)", "", re.sub(r"/+", "/", path)).rstrip("/")
    return plain if plain in COUNTS else next((form for form in OTHERS if plain.startswith(form + "/")), plain)


def refusal(words: str, status: int = REFUSED, again: bool = False) -> tuple[int, dict, bytes]:
    """An answer that a program shows in these words. It does not try again by itself, except where that may help."""
    headers = {"content-type": "application/json", **({} if again else {"x-should-retry": "false"})}
    return status, headers, json.dumps({"error": {"code": status, "message": words}}).encode()


class Reading:
    """Picks what a receipt needs out of an answer while it passes by. The answer itself is not kept."""

    def __init__(self, stream: bool):
        self.stream, self.found, self.trouble, self._rest = stream, {}, "", b""
        self.done = False  # the last line of a stream went by

    def add(self, piece: bytes) -> None:
        if not self.stream:
            self._rest = self._rest + piece if len(self._rest) <= LONGEST else self._rest
            return
        *lines, self._rest = (self._rest + piece).split(b"\n")
        for line in lines:
            self.done = self.done or line.strip() == b"data: [DONE]"
            if line.startswith(b"data:") and (b'"usage"' in line or b'"error"' in line or not self.found):
                self._take(line[5:])
        if len(self._rest) > LONGEST:
            self._rest = b""

    def end(self) -> None:
        if not self.stream and len(self._rest) <= LONGEST:
            self._take(self._rest)
        self._rest = b""

    def _take(self, text: bytes) -> None:
        try:
            says = json.loads(text)
        except (ValueError, RecursionError):
            return
        if not isinstance(says, dict):
            return
        inner = next((says[name] for name in ("response", "message") if isinstance(says.get(name), dict)), {})  # where the pieces of two other forms keep it
        says = {**says, **inner}
        for name in ("id", "provider", "model"):
            if isinstance(says.get(name), str):
                self.found[name] = says[name][:200]
        if isinstance(says.get("usage"), dict):
            self.found["usage"] = {**self.found.get("usage", {}), **says["usage"]}
        error = says.get("error") if isinstance(says.get("error"), dict) else says if says.get("type") == "error" else None
        if error is not None:
            self.trouble = str(error.get("message") or "The router reported an error.")[:300]

    def receipt(self) -> dict:
        usage = self.found.get("usage") or {}
        if _number(usage.get("input_tokens")) is not None:  # one form counts the part of a prompt that was kept from earlier calls by itself
            usage = {"prompt_tokens": sum(_number(usage.get(name)) or 0 for name in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
                     "completion_tokens": usage.get("output_tokens"), **usage}
        return {"generation": self.found.get("id"), "answered_by": self.found.get("provider"),
                "tokens_in": _number(usage.get("prompt_tokens")), "tokens_out": _number(usage.get("completion_tokens")), "dollars": _number(usage.get("cost"))}


class Gate:
    def __init__(self, library: Callable[[], Library], jobs, clock: Callable[[], float] = time.time):
        self._library, self.jobs, self.clock = library, jobs, clock
        self._lock, self._writing = threading.RLock(), threading.Lock()

    @property
    def home(self):
        return self._library().home

    # the switch and the two settings -----------------------------------------------------
    def _settings(self) -> dict:
        kept = self.home.settings().get(SETTINGS)
        return kept if isinstance(kept, dict) else {}

    def _set(self, **changes) -> None:
        with self._lock:
            self.home.set(SETTINGS, {**self._settings(), **changes})

    @property
    def on(self) -> bool:
        return self._settings().get("on") is True

    @property
    def every(self) -> int:
        every = self._settings().get("every")
        return every if type(every) is int and every > 0 else PACE

    @property
    def cap(self) -> float:
        cap = _number(self._settings().get("cap"))
        return cap if cap else CAP

    @property
    def last(self) -> str:
        """The model whose call came last."""
        last = self._settings().get("last")
        return last if isinstance(last, str) else ""

    def turn_on(self) -> None:
        self._set(on=True)

    def turn_off(self) -> None:
        self._set(on=False)

    def choose(self, every: int | None = None, cap: float | None = None) -> None:
        """Changes a setting. What was verified stays."""
        if type(every) is int and every > 0:
            self._set(every=every)
        if _number(cap):
            self._set(cap=cap)

    # what is known about a model ---------------------------------------------------------
    def of(self, model: str) -> Guarded:
        kept = self.home.settings().get(KEPT)
        found = kept.get(keyed(model)) if isinstance(kept, dict) else None
        return _guarded(model, found if isinstance(found, dict) and keyed(str(found.get("model"))) == keyed(model) else None)

    def _save(self, state: Guarded) -> Guarded:
        with self._lock:
            kept = self.home.settings().get(KEPT)
            self.home.set(KEPT, {**(kept if isinstance(kept, dict) else {}), keyed(state.model): asdict(state)})
        return state

    def _fresh(self, model: str, chosen: list[Choice]) -> Guarded:
        """What is known about a model. Another set of mechanisms starts over."""
        made = tuple(sorted(choice.mechanism.id for choice in chosen))
        with self._lock:
            state = self.of(model)
            return state if state.mechanisms == made else self._save(Guarded(model, mechanisms=made))

    def allow(self, model: str) -> None:
        """Lets the calls of a model through as they came, until a host passes."""
        with self._lock:
            self._save(replace(self.of(model), allowed=True, held=""))

    def choices(self, model: str) -> list[Choice]:
        """What a host of a model can be verified with when it is asked now. Notes alone verify nothing, so they give none."""
        nobody = Session(id=SESSION, source="", path=self.home.path, tag=None, route="", route_info=None, claimed_model=model, via=None,
                         questions=None, settings={}, kind="live")
        found = [c for c in self._library().choices(nobody, set(), can_ask=True) if c.how == "ask" and c.mechanism.on]
        return found if any(SCALE in choice.mechanism.methods for choice in found) else []

    def blocker(self, model: str) -> str:
        """Why a verification that exists for a model cannot run now, or nothing."""
        nobody = Session(id=SESSION, source="", path=self.home.path, tag=None, route="", route_info=None, claimed_model=model, via=None,
                         questions=None, settings={}, kind="live")
        library, found = self._library(), []
        for choice in library.choices(nobody, set(), can_ask=True):
            if not (choice.mechanism.on and SCALE in choice.mechanism.methods):
                continue
            if (choice.mechanism.reference is not None and choice.mechanism.model is not None) or choice.broken:  # one built for this model targets it, and so does a reference for it that failed to load
                found.append(choice.why)
            elif choice.reference is not None:  # one of the trusted source does when its reference holds questions to ask
                try:
                    if library.questions_read(choice.reference):
                        found.append(choice.why)
                except ValueError as error:
                    found.append(str(error))
        if not found or self.choices(model):
            return ""
        return next((why for why in found if why), "Its verification cannot ask a host now.")

    def ladder(self, model: str, tools: bool = False) -> list[Listing]:
        """The hosts of a model as the kept list has them, cheapest first. Nothing is read for it."""
        kept = hosts.kept(self.home, model)
        return ladder(kept.listings, tools) if kept else []

    def _listed(self, model: str) -> tuple[list[Listing] | None, str]:
        """The router's list for a verification that starts now. A list older than an hour is read again, and kept when that fails."""
        kept = hosts.kept(self.home, model)
        if kept is None or self.clock() - kept.read_at > HOUR:
            try:
                kept = hosts.read(self.home, model, self.clock())
            except (hosts.NoHosts, WireError) as error:
                if kept is None:
                    return None, str(error)
        return kept.listings, ""

    # which host gets a call -------------------------------------------------------------
    def _until(self, standing: Standing) -> float | None:
        """When a host that could not be verified may be asked again."""
        if not standing.troubles or _number(standing.at) is None:
            return None
        return standing.at + WAITS[min(standing.troubles, len(WAITS)) - 1]

    def _open(self, standing: Standing | None, by_hand: bool = False) -> bool:
        """True for a host that a walk up the ladder verifies. One that read Differs waits a day, and one that could not be verified its wait."""
        if standing is None:
            return True
        now = self.clock()
        if standing.outcome == DIFFERS and _number(standing.at) is not None and now - standing.at < DAY:
            return False
        until = self._until(standing)
        return by_hand or until is None or now >= until

    def _in_use(self, model: str, state: Guarded, tools: bool, counted: bool = True) -> Listing | None:
        """The host a call goes to without a verification, or None."""
        standing = state.hosts.get(state.tag)
        listing = next((one for one in self.ladder(model, tools) if one.tag == state.tag), None) if state.tag else None
        if listing is None or standing is None or standing.outcome != MATCH or _number(standing.at) is None or self.clock() - standing.at >= DAY:
            return None
        return listing if not counted or standing.since < self.every else None

    def in_use(self, model: str) -> Listing | None:
        """The host that gets the calls of a model now, while its Matches is younger than a day."""
        return self._in_use(model, self.of(model), False, counted=False)

    def _none_passed(self, model: str, state: Guarded, steps: list[Listing]) -> str:
        """Why no host gets the call: the last trouble, and when the next host may be asked."""
        troubled = sorted((state.hosts[one.tag] for one in steps if one.tag in state.hosts and state.hosts[one.tag].troubles),
                          key=lambda standing: standing.at or 0)
        untils = [until for until in map(self._until, troubled) if until is not None and until > self.clock()]
        wait = f"The next verification starts after {_minute(min(untils))}." if untils else ""
        return " ".join(part for part in (f"No host of {_short(model)} passed.", troubled[-1].trouble if troubled else "", wait) if part)

    def _blocked(self, model: str, state: Guarded, tools: bool) -> str:
        """Why no verification can start now, or nothing when one can."""
        limit = self.limit()
        if limit:
            return f"OIV has no verified host for {_short(model)}. {limit} {RAISE}"
        kept = hosts.kept(self.home, model)
        if kept is None or self.clock() - kept.read_at > HOUR:  # a walk reads the list again, and it may name another host
            return ""
        steps = ladder(kept.listings, tools)
        broke = any(state.hosts[one.tag].fault and self._open(state.hosts[one.tag]) is False for one in steps if one.tag in state.hosts)
        if broke or not any(self._open(state.hosts.get(one.tag)) for one in steps):
            return self._none_passed(model, state, steps)
        return ""

    # verifying --------------------------------------------------------------------------
    def verifying(self, model: str):
        """The verification of a model that goes on now, or None."""
        job = self.jobs.latest(KIND, keyed(model))
        return job if job is not None and job.busy else None

    def _spent(self) -> list[dict]:
        """What each run of questions cost that ended in the last hour, oldest first. A line that cannot be read is passed over."""
        kept, now = self.home.settings().get(SPENT), self.clock()
        return sorted((one for one in kept if isinstance(one, dict) and _number(one.get("dollars")) is not None and now - HOUR < (_number(one.get("at")) or 0) <= now),
                      key=lambda one: one["at"]) if isinstance(kept, list) else []

    def paid(self, model: str, tag: str, dollars) -> None:
        """Counts what one run of questions can have cost. `asking.asker` says how that is known."""
        cost = _number(dollars) or 0.0
        with self._lock:
            if cost > 0:  # a run that no host was paid for leaves no line
                self.home.set(SPENT, [*self._spent(), {"at": self.clock(), "model": model, "tag": tag, "dollars": cost}])

    def limit(self) -> str:
        """One sentence once verifying in the last hour cost the limit, and nothing before.

        The verification that reaches the limit is asked in full, so an hour can cost more by what one verification costs.
        A call whose bill never came counts as the most it can have cost, so the sentence says "up to".
        """
        spent, cap = self._spent(), self.cap
        cost = lambda some: sum(one["dollars"] for one in some)
        if not spent or cost(spent) < cap:
            return ""
        last = next((place for place in range(len(spent)) if cost(spent[place + 1:]) < cap), len(spent) - 1)  # the oldest ones leave the hour first
        return (f"Verifying cost up to ${cost(spent):,.2f} in the past hour. That reaches your limit of ${cap:,.2f}. "
                f"The next verification starts after {_minute(spent[last]['at'] + HOUR)}.")

    def verify(self, model: str, key: str, by_hand: bool = False):
        """Walks up the ladder of a model now. Somebody who starts it by hand skips the waits."""
        return self._walk(model, key, False, by_hand)

    def _ask(self, job, model: str, listing: Listing, chosen: list[Choice], key: str, before: Standing | None) -> tuple[Standing, Exception | None]:
        """Verifies one host. The key is held for as long as the questions go out and is used for nothing else."""
        report, outcome, trouble, fault = "", UNCLEAR, "", None
        try:
            library = self._library()
            subject = Subject(SESSION, listing.host, model, "live", "live", time.time())
            # each run counts, however it ends, and a report keeps the last one alone
            ask = asking.asker(library, key, listing, model, {"live": True}, job, asking.surprising, paid=lambda dollars: self.paid(model, listing.tag, dollars))
            report = verify(library, Reports(library.home), subject, chosen, [], job, ask=ask)
            outcome = Reports(library.home).load(report)["outcome"]
        except (asking.Stopped, WireError, ValueError) as error:
            trouble = str(error)
        except Exception as error:  # a fault of this program must not have hosts asked again with every call
            trouble, fault = f"The verification stopped on a fault in OIV ({type(error).__name__}).", error
        failed = outcome not in (MATCH, DIFFERS)
        return Standing(outcome, report, self.clock(), 0, trouble, (before.troubles if before else 0) + 1 if failed else 0, fault is not None), fault

    def _walk(self, model: str, key: str, tools: bool, by_hand: bool = False):
        """Verifies the hosts of a model from the cheapest up, until one passes. The job it returns ends with what was found."""
        def work(job) -> None:
            chosen = self.choices(model)
            if not chosen:
                return
            state = self._fresh(model, chosen)
            if not by_hand and self._in_use(model, state, tools):  # another walk found a host a moment ago
                return
            listed, why = self._listed(model)
            if listed is None:
                self._save(replace(state, held=f"OIV could not get the list of hosts for {_short(model)}. {why}"))
                return
            steps, tried, held, fault = ladder(listed, tools), 0, "", None
            current = self._in_use(model, state, tools, counted=False)
            # The list of this walk can lack the host in use, since another reader may keep a newer list between the two reads.
            place = next((i for i, one in enumerate(steps) if current is not None and one.tag == current.tag), None)
            if place is not None and not by_hand:  # a refresh keeps a try for the host in use
                cheaper = [one for one in steps[:place] if self._open(state.hosts.get(one.tag))][:TRIES - 1]
                steps = [*cheaper, *steps[place:]]
            if by_hand and not any(self._open(state.hosts.get(one.tag), True) for one in steps):
                self._save(replace(state, hosts={}))  # every host read Differs today, and somebody wants them asked again
            for listing in steps:
                before = self.of(model).hosts.get(listing.tag)
                if not self._open(before, by_hand):
                    continue
                if tried == TRIES:
                    held = f"OIV tried {TRIES} hosts of {_short(model)}, and none passed. The next call tries the next host."
                    break
                if self.limit():
                    held = f"OIV has no verified host for {_short(model)}. {self.limit()} {RAISE}"
                    break
                tried += 1
                job.tell(f"Verifying {listing.host}", host=listing.host, tag=listing.tag)
                standing, fault = self._ask(job, model, listing, chosen, key, before)
                with self._lock:
                    state = self.of(model)
                    if state.mechanisms != tuple(sorted(c.mechanism.id for c in chosen)):
                        return  # the mechanisms changed while it asked
                    passed = standing.outcome == MATCH
                    self._save(replace(state, hosts={**state.hosts, listing.tag: standing}, **({"tag": listing.tag, "held": "", "allowed": False} if passed else {})))
                if passed:
                    return
                if fault is not None:
                    break
            with self._lock:
                state = self.of(model)
                self._save(replace(state, held=held or self._none_passed(model, state, steps)))
            if fault is not None:
                raise fault

        return self.jobs.start(KIND, keyed(model), work)

    def _settle(self, model: str, tools: bool, key: str) -> str:
        """Waits for a walk up the ladder, and starts one where none goes on. Returns why no walk could start, or nothing."""
        for _ in range(2):  # a walk that somebody else started may have looked for another kind of call
            job, mine = self.verifying(model), False
            if job is None:
                state = self.of(model)
                blocked = self._blocked(model, state, tools)
                if blocked:
                    return blocked
                job, mine = self._walk(model, key, tools), True
            while job.busy:
                time.sleep(0.05)
            if mine or self._in_use(model, self.of(model), tools):
                break
        return ""

    # one call ---------------------------------------------------------------------------
    def admit(self, path: str, body: bytes, headers: dict[str, str]) -> Call:
        """Looks at a call before it goes out. Raises Refused for one that is held back."""
        named, form = {name.lower(): value for name, value in headers.items()}, form_of(path)
        session = next((named[name] for name in SESSIONS if named.get(name)), "")[:120]
        path = CALLS if form == CALLS else re.sub(r"^/+(?:v1/+)*", "/", path) if form in (*OTHERS, *COUNTS) else path
        try:
            says = json.loads(body) if body else None
        except (ValueError, RecursionError):
            says = None
        says = says if isinstance(says, dict) else None
        asked = says.get("model")[:200] if says and isinstance(says.get("model"), str) else ""
        model = unpicked(asked)
        base, more = _parted(model)

        def hold(why: str, tail: str = ""):
            self.keep(Call(path, model, session), HELD, dollars=0.0, why=why)
            raise Refused(f"{why} {tail}".strip(), STOPS.get(form, REFUSED))

        def as_it_came(**told) -> Call:
            backup = self._backup(says, model)
            if backup:
                hold(f"This call can fall back to {_short(backup)}. OIV can verify that model only when a call names it alone.", OFF)
            return Call(path, model, session, body=body, **told)

        if form in COUNTS:
            return Call(path, "", session, body=body)
        known = form == CALLS or form in OTHERS
        if not self.on or not body or (says == {} and form != CALLS) or not (known or model or _listed(says)):  # the last three are requests that are no calls
            return Call(path, model, session, body=body or None)
        if says is None:
            hold(UNREAD)
        if not base:
            hold(NAMELESS)
        if form == CALLS:
            with self._lock:
                if self.last != model:
                    self._set(last=model)
        chosen = self.choices(model)
        if not chosen:
            blocker = self.blocker(model)
            if not blocker and more and self._guards(base):
                if self.of(base).allowed:
                    return as_it_came(let=True)
                hold(f"This call adds {more} to the name of {_short(base)}, and OIV can verify {_short(base)} alone.", OFF)
            if not blocker:
                return as_it_came(why=NONE)
            if self.of(model).allowed:
                return as_it_came(let=True)
            hold(f"OIV cannot verify {_short(model)} now. {blocker}", TAIL)
        with self._lock:
            state = self._fresh(model, chosen)
        if form != CALLS:
            if state.allowed:
                return as_it_came(let=True)
            hold(f"This program sends its calls to {form}, and OIV can verify {_short(model)} for calls to {CALLS} alone.", OFF)
        tools, key = bool(says.get("tools")), key_of(headers)
        if state.allowed:
            call = as_it_came(tools=tools, let=True)
            if self.verifying(model) is None and not self._blocked(model, state, tools):
                self._walk(model, key, tools)  # the call goes on in the meantime
            return call
        listing, why = self._in_use(model, state, tools), ""
        if listing is None:
            due = self._in_use(model, state, tools, counted=False)
            if due is not None and self.limit():  # trust never stretches by itself
                why = f"{due.host} serves {_short(model)}, and OIV must verify it again. {self.limit()} {RAISE}"
            else:
                why = self._settle(model, tools, key)
                if not self.on:  # Guardrails went off while it waited
                    return Call(path, model, session, body=body)
                state = self.of(model)
                listing = self._in_use(model, state, tools)
        if listing is None:
            hold(why or state.held or self._none_passed(model, state, self.ladder(model, tools)), TAIL)
        call = Call(path, model, session, listing.tag, listing.host, report=state.hosts[listing.tag].report, tools=tools)
        already = says.get("provider") if isinstance(says.get("provider"), dict) else {}
        says = {**says, "model": model}
        call.body = json.dumps({**{name: value for name, value in says.items() if name not in AWAY}, "provider": {**already, "only": [listing.tag], "allow_fallbacks": False}, "usage": {"include": True}},
                               ensure_ascii=False).encode("utf-8", "surrogatepass")
        return call

    def _guards(self, model: str) -> bool:
        """True for a model with a verification, also when that cannot run now."""
        return bool(self.choices(model) or self.blocker(model))

    def _backup(self, says: dict, model: str) -> str:
        """Another model that the router may turn to for this call, where OIV holds unverified calls of that one. Or nothing."""
        names = dict.fromkeys(one for name in map(unpicked, _listed(says)) for one in (name, _parted(name)[0]) if one and keyed(one) != keyed(model))
        return next((name for name in names if self._guards(name) and not self.of(name).allowed), "")

    def open(self, call: Call, method: str, query: str, headers: dict[str, str]):
        """Sends a call to the router and gives back the answer as it comes. A router that cannot be reached is told as one."""
        try:
            return open_upstream(method, f"{ROUTER}{call.path}{'?' + query if query else ''}", headers, call.body)
        except WireError as error:
            self.keep(call, FAILED, why=str(error))
            raise

    def ended(self, call: Call, status: int, reading: Reading, whole: bool, key: str, trouble: str = "") -> None:
        """Writes the receipt of a call that is over, and starts the next verification when it is due.
        `whole` is False when the program hung up, which it may do once it read the last line. `trouble` says why an
        answer broke off."""
        reading.end()
        if call.path != CALLS and not call.model:
            return
        found, trouble = reading.receipt(), trouble or reading.trouble
        state = FAILED if status >= 400 or trouble else ALLOWED if call.let else PASSED if not call.tag else PAID if whole or reading.done else STOPPED
        why = trouble or f"The router responded with status {status}." if state == FAILED else call.why
        self.keep(call, state, **found, why=why)
        if state not in (PAID, STOPPED):
            return
        with self._lock:
            guarded = self.of(call.model)
            standing = guarded.hosts.get(call.tag)
            if standing is None:
                return
            guarded = self._save(replace(guarded, hosts={**guarded.hosts, call.tag: replace(standing, since=standing.since + 1)}))
            due = guarded.tag == call.tag and standing.since + 1 >= self.every and self.verifying(call.model) is None
        if due and key and self.on and not self._blocked(call.model, guarded, call.tools):
            self._walk(call.model, key, call.tools)

    # receipts ---------------------------------------------------------------------------
    def keep(self, call: Call, state: str, **found) -> None:
        line = {"at": call.at, "id": secrets.token_hex(4), "state": state, "session": call.session, "model": call.model, "host": call.host, "tag": call.tag,
                "report": call.report, **{name: value for name, value in found.items() if value not in (None, "")}}
        path = self.home.place("receipts", time.strftime("%Y-%m-%d.jsonl", time.localtime(call.at)))
        with self._writing:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
                file.write(json.dumps(line, ensure_ascii=False) + "\n")

    def receipts(self, most: int = 200) -> list[dict]:
        """The newest receipts, newest first. A line that cannot be read is passed over."""
        found: list[dict] = []
        for path in sorted(self.home.place("receipts").glob("*.jsonl"), reverse=True):
            lines = []
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    says = json.loads(line)
                except ValueError:
                    continue
                if isinstance(says, dict) and isinstance(says.get("at"), (int, float)) and says.get("state"):
                    lines.append(says)
            found += sorted(lines, key=lambda says: says["at"], reverse=True)
            if len(found) >= most:
                break
        return found[:most]


def key_of(headers: dict[str, str]) -> str:
    """The key a call came with. It is used for the questions that this call starts or makes due, to the same router, and is never kept."""
    given = next((value for name, value in headers.items() if name.lower() == "authorization"), "")
    return given.partition(" ")[2].strip() if given.lower().startswith("bearer ") else ""
