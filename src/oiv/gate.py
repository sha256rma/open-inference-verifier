"""Stands between a program such as OpenCode and the router, so that a host is paid only after it passed.

The program sends its calls here with its own key. A call for the guarded model goes to one
host. Before the first call, and again after every few calls, that host is asked questions
of a reference and its answers are judged. While they do not pass, the next call is refused
here. It never reaches the host, so nothing is paid for it.

Calls for other models and every other request are passed on as they came. What the program
sends goes to the router and nowhere else. A receipt says for each call what was paid and
which report allowed it. It holds no prompt and no answer.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Callable

from oiv import asking, hosts
from oiv.library import Choice, Library
from oiv.pipeline import _model
from oiv.prices import ROUTER, Listing
from oiv.reports import Reports
from oiv.sessions.probe_runs import Session
from oiv.verify import DIFFERS, MATCH, UNCLEAR
from oiv.verifying import Subject, verify
from oiv.wire import WireError, open_upstream

KIND, SESSION = "live", "live"  # the kind of its jobs, and what its reports name in place of a session
REFUSED = 422  # a program that gets this shows the words and does not try again
EVERY = (5, 10, 25, 50)
CALLS = "/chat/completions"
LONGEST = 5_000_000  # bytes of an answer that is no stream, up to which its usage is read
PAID, HELD, PASSED, FAILED, STOPPED = "paid", "held", "passed", "failed", "stopped"


class Refused(Exception):
    """A call that is not passed on. The message is what the program shows."""


@dataclass(frozen=True)
class Rule:
    """What is guarded, and how."""
    model: str
    tag: str  # the one host that may answer
    mechanisms: tuple[str, ...]
    every: int = 10  # calls between two verifications
    hold: bool = True  # False only tells, and lets every call through


@dataclass(frozen=True)
class Standing:
    """What is known about the guarded host."""
    outcome: str = ""  # nothing before the first verification, then "match", "differs" or "unclear"
    report: str = ""
    at: float | None = None
    since: int = 0  # calls that went through after it
    allowed: bool = False  # somebody let the host through all the same
    trouble: str = ""  # why it could not be verified


@dataclass
class Call:
    """One call on its way through."""
    path: str
    guarded: bool
    model: str
    session: str
    tag: str = ""
    host: str = ""
    body: bytes | None = None
    report: str = ""
    at: float = field(default_factory=time.time)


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
        for name in ("id", "provider", "model"):
            if isinstance(says.get(name), str):
                self.found[name] = says[name][:200]
        if isinstance(says.get("usage"), dict):
            self.found["usage"] = says["usage"]
        if isinstance(says.get("error"), dict):
            self.trouble = str(says["error"].get("message") or "The router reported an error.")[:300]

    def receipt(self) -> dict:
        usage = self.found.get("usage") or {}
        number = lambda value: value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None
        return {"generation": self.found.get("id"), "answered_by": self.found.get("provider"), "tokens_in": number(usage.get("prompt_tokens")),
                "tokens_out": number(usage.get("completion_tokens")), "dollars": number(usage.get("cost"))}


class Gate:
    def __init__(self, library: Callable[[], Library], jobs):
        self._library, self.jobs = library, jobs
        self.key = ""  # the one the newest call came with, for a verification that somebody starts by hand. It is kept nowhere else
        self._lock, self._writing = threading.RLock(), threading.Lock()

    @property
    def home(self):
        return self._library().home

    # what is guarded --------------------------------------------------------------------
    @property
    def rule(self) -> Rule | None:
        kept = self.home.settings().get("live")
        try:
            return Rule(**{**kept, "mechanisms": tuple(kept["mechanisms"])}) if kept else None
        except (TypeError, KeyError):
            return None

    @property
    def standing(self) -> Standing:
        kept = self.home.settings().get("standing")
        try:
            return Standing(**kept) if kept else Standing()
        except TypeError:
            return Standing()

    def _stand(self, standing: Standing | None) -> None:
        self.home.set("standing", asdict(standing) if standing else None)

    def turn_on(self, rule: Rule) -> None:
        """Guards a host from now on. Another host, model or set of mechanisms starts without a verdict."""
        with self._lock:
            before = self.rule
            if before is None or (before.model, before.tag, before.mechanisms) != (rule.model, rule.tag, rule.mechanisms):
                self._stand(None)
            self.home.set("live", asdict(rule))

    def turn_off(self) -> None:
        with self._lock:
            self.home.set("live", None)
            self._stand(None)

    def allow(self) -> None:
        """Lets the guarded host through until the next verification, whatever the last one found."""
        with self._lock:
            self._stand(replace(self.standing, allowed=True, since=0))

    def listing(self, rule: Rule | None = None) -> Listing | None:
        rule = rule or self.rule
        prices = hosts.kept(self.home, rule.model) if rule else None
        return prices.host(rule.tag) if prices else None

    def choices(self, model: str, mechanisms: tuple[str, ...] | None = None) -> list[Choice]:
        """What a host of a model can be verified with when it is asked now."""
        nobody = Session(id=SESSION, source="", path=self.home.path, tag=None, route="", route_info=None, claimed_model=model, via=None,
                         questions=None, settings={}, kind="live")
        return [c for c in self._library().choices(nobody, set(), can_ask=True) if mechanisms is None or c.mechanism.id in mechanisms]

    # verifying the host -----------------------------------------------------------------
    @property
    def verifying(self):
        """The verification that goes on now, or None."""
        job = self.jobs.latest(KIND, SESSION)
        return job if job is not None and job.busy else None

    def verify(self, key: str):
        """Starts asking the guarded host. The job it returns ends with a new standing, whatever happens."""
        rule = self.rule

        def work(job) -> str:
            report, outcome, trouble = "", UNCLEAR, ""
            try:
                listing = self.listing(rule)
                if listing is None:
                    raise asking.Stopped("The router's list does not name this host any more. Choose another one.")
                library, chosen = self._library(), self.choices(rule.model, rule.mechanisms)
                if not any(choice.how == "ask" for choice in chosen):
                    raise asking.Stopped(next((c.why for c in chosen if c.why), "None of the chosen mechanisms is there any more."))
                subject = Subject(SESSION, listing.host, rule.model, "live", "live", time.time())
                report = verify(library, Reports(library.home), subject, chosen, [], job,
                                ask=asking.asker(library, key, listing, rule.model, {"live": True}, job, asking.surprising))
                outcome = Reports(library.home).load(report)["outcome"]
            except (asking.Stopped, WireError, ValueError) as error:
                trouble = str(error)
            with self._lock:
                if self.rule is not None and (self.rule.model, self.rule.tag) == (rule.model, rule.tag):
                    self._stand(Standing(outcome, report, time.time(), 0, False, trouble))
            return report

        return self.jobs.start(KIND, SESSION, work)

    # one call ---------------------------------------------------------------------------
    def admit(self, path: str, body: bytes, headers: dict[str, str]) -> Call:
        """Looks at a call before it goes out. Raises Refused for one that is held back."""
        session = next((value for name, value in headers.items() if name.lower() == "x-opencode-session-id"), "")[:120]
        rule, says, self.key = self.rule, None, key_of(headers) or self.key
        if path == CALLS:
            try:
                says = json.loads(body)
            except (ValueError, RecursionError):
                says = None
        model = str(says.get("model") or "") if isinstance(says, dict) else ""
        if rule is None or _model(model) != _model(rule.model):
            return Call(path, False, model[:200], session, body=body or None)
        listing = self.listing(rule)
        call = Call(path, True, rule.model, session, rule.tag, listing.host if listing else rule.tag)
        self._passed(rule, call, headers)
        already = says.get("provider") if isinstance(says.get("provider"), dict) else {}
        call.body = json.dumps({**says, "provider": {**already, "only": [rule.tag], "allow_fallbacks": False}, "usage": {"include": True}},
                               ensure_ascii=False).encode("utf-8", "surrogatepass")
        return call

    def _passed(self, rule: Rule, call: Call, headers: dict[str, str]) -> None:
        """Comes back when the host may be paid, and raises Refused when it may not."""
        standing = self.standing
        if (not standing.outcome or standing.trouble) and not standing.allowed:  # nobody is paid before it was verified, and one that could not be asked is asked again
            job = self.verify(key_of(headers))
            while rule.hold and job.busy:
                time.sleep(0.05)
            standing = self.standing
        call.report = standing.report
        if not rule.hold or standing.allowed or standing.outcome == MATCH:
            return
        if self.rule is None:  # it was turned off while this call waited
            return
        why = f"{call.host} did not pass" if standing.outcome == DIFFERS else f"{call.host} could not be verified"
        more = f" {standing.trouble}" if standing.trouble else ""
        self.keep(call, HELD, dollars=0.0)
        raise Refused(f"{why}: this call was not sent and nothing was paid for it.{more} Open the Live calls page of Open Inference Verifier "
                      "to see why, to choose another host or to let it through. Then write continue here.")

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
        if call.path != CALLS:
            return
        found, trouble = reading.receipt(), trouble or reading.trouble
        state = FAILED if status >= 400 or trouble else PASSED if not call.guarded else PAID if whole or reading.done else STOPPED
        self.keep(call, state, **found, **({"why": trouble or f"The router answered with status {status}."} if state == FAILED else {}))
        if state not in (PAID, STOPPED):
            return
        with self._lock:
            rule, standing = self.rule, self.standing
            if rule is None or (rule.model, rule.tag) != (call.model, call.tag):
                return
            standing = replace(standing, since=standing.since + 1)
            self._stand(standing)
            due = standing.since >= rule.every and self.verifying is None
        if due and key:
            self.verify(key)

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
    """The key a call came with. It is used for the questions to the same router and is never kept."""
    given = next((value for name, value in headers.items() if name.lower() == "authorization"), "")
    return given.partition(" ")[2].strip() if given.lower().startswith("bearer ") else ""

