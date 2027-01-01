"""Verification of one session. What was asked in it, and what the responses saved in it can be verified with.

Opening a session measures nothing and tells no earlier result. The reading starts when
somebody presses the button. The page shows the pointer move while it goes on, and it stops
as soon as the evidence is enough.
"""
from __future__ import annotations

import dataclasses
import hashlib
import os
import re
import sqlite3
import threading
import time
from collections import Counter, OrderedDict
from typing import Iterable, NamedTuple

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from oiv import asking, authentication, hosts
from oiv.config import ConfigError
from oiv.library import Choice, Library
from oiv.naming import host_label, route_numbers
from oiv.pipeline import Workspace
from oiv.platforms import PLATFORMS, Platform, platform_of
from oiv.references.probe_runs import DEFAULT_STATISTICS
from oiv.sessions import opencode, proofs
from oiv.sessions.probe_runs import Session, SourceError, load_turns, question_tests, read_page, reason
from oiv.studio import chart, records, transcript, words
from oiv.studio.core import Kept, Now, Studio, failure, form, whole
from oiv.verify import DECIDES, NO_QUESTION
from oiv.verifying import Subject, prove, verify
from oiv.wire import WireError

ANSWERS = 3  # how many answers to a question are shown before somebody asks for all
LINE, WHOLE = 150, 70  # letters of a question on its line, and how many are sure to fit on it
KEPT = 6  # sessions whose lines stay in memory
RECENT = 30 * 60  # seconds after its last change in which a card says that its session was active
SORTS = (("updated", "Last updated"), ("created", "Created"), ("name", "Name"))  # the orders of the list, with the usual one first
CHOICE = "oiv-cards"  # the cookie that keeps what the list shows: a platform, an order, and "all" once it shows more than coding, with dots between them
RANGES = re.compile(r"[0-9]{1,9}(-[0-9]{1,9})?(,[0-9]{1,9}(-[0-9]{1,9})?)*")
UNREADABLE = "OIV could not read your choice. Choose again."
STOPPED = {
    "config": "OIV could not read the settings file. Fix it and press the button again.",
    "reference": "OIV could not load what it compares with.",
    "cache": "OIV could not use its saved data.",
}


class Opened:
    """What the last few open sessions hold, so that a page that asks again does not read their files again."""

    def __init__(self):
        self._kept = Kept(KEPT * 3)
        self.said: dict[str, str] = {}  # what a press led to and the next page has to tell, by session

    @staticmethod
    def stamp(session: Session) -> tuple:
        """Another one for every change to the files a session is read from."""
        files = [session.path, session.path.with_name(session.path.name + "-wal"), *([session.questions] if session.questions else [])]
        return tuple((status.st_size, status.st_mtime_ns) for file in files if file.exists() for status in [file.stat()])

    def _held(self, session: Session, what: str, read):
        """What a session holds, read once. What keeps its file from being opened is said in words for a reader."""
        try:
            return self._kept.once((what, session.id, self.stamp(session)), lambda: read(session))
        except OSError as error:
            raise SourceError(f"OIV could not read this session. {reason(error)}.") from None

    def turns(self, session: Session) -> list:
        """The answers of a session that holds some to questions of a reference, and none for one of another kind."""
        return self._held(session, "turns", load_turns) if session.kind == "probe-run" else []

    def exchanges(self, session: Session) -> list[opencode.Exchange]:
        return self._held(session, "exchanges", opencode.exchanges)

    def responses(self, session: Session) -> list:
        """What a session holds, in the shape that `oiv.authentication` takes."""
        return self.exchanges(session) if session.kind == opencode.KIND else self.turns(session)

    def host(self, session: Session, library: Library) -> hosts.Found:
        prices = hosts.path(library.home, asked_model(session))
        stamp = prices.stat().st_mtime_ns if prices.exists() else 0
        try:
            return self._kept.once(("host", session.id, self.stamp(session), str(prices), stamp), lambda: hosts.of(session, library.home))
        except (OSError, SourceError):
            return hosts.Found()  # nothing can be known of it until its file opens again


def made_here(run: Session) -> list:
    """The answers of a run made for a verification. It grows while its host is asked, so nothing of it is kept in memory."""
    try:
        return load_turns(run)
    except OSError as error:
        raise SourceError(f"OIV could not read what it asked for this verification. {reason(error)}.") from None


def asked_model(session: Session) -> str:
    """The name the router knows the session's model by."""
    return str((session.route_info or {}).get("model") or session.claimed_model or "")


# the cards ------------------------------------------------------------------------------
def name_of(workspace: Workspace, session: Session) -> tuple[str, str]:
    """What a session is called, and the router it went through."""
    if session.title:
        return words.shown(session.title), ""
    if session.kind == opencode.KIND:  # OpenCode gives a session its title a while after the first message
        return "Untitled session", ""
    route = session.route_info or {}  # whoever made the session can have named the host and which of its services was asked
    host, _, router = host_label(session.provider or route.get("host"), session.via, workspace.config.display).partition(" via ")
    service = str(route.get("tag") or "").partition("/")[2]
    return words.shown(f"{host}, {service}" if service else host), words.shown(router)


def platforms_of(workspace: Workspace) -> dict[str, Platform | None]:
    """The platform of each session, by the session's id. Its source in the config tells it."""
    by_source = {source.name: platform_of(source) for source in workspace.config.sources}
    return {s.id: by_source.get(s.source) for s in workspace.sessions}


def choice(request: Request, homes: dict) -> tuple[list[Platform], str, str, bool]:
    """The platforms that have a session, in the program's order, and what the list shows: one of them, its order, and if it is
    coding sessions alone. The address says it. Where it is silent, the cookie of an earlier choice does."""
    listed, query = [one for one in PLATFORMS if one in homes.values()], request.query_params
    kept = (request.cookies.get(CHOICE, "").split(".") + ["", "", ""])[:3]
    chosen = "from" in query or "sort" in query  # a form that was sent names its box only when it is ticked
    return (listed, next((one.id for one in listed if one.id == query.get("from", kept[0])), ""),
            next((id for id, _ in SORTS if id == query.get("sort", kept[1])), SORTS[0][0]), "coding" in query if chosen else kept[2] != "all")


def cards(workspace: Workspace, homes: dict, platform: str = "", sort: str = "updated", now: float = 0.0, coding: bool = False) -> list[dict]:
    """The sessions of one platform, or of all, as cards. With `coding` they are coding sessions alone. They stand under the day they last changed or were made, newest
    first. Sorted by name they make one list from A to Z. A card is tagged when its session changed shortly before `now`."""
    titles = {s.id: name_of(workspace, s)[0] for s in workspace.sessions}
    routes = route_numbers(workspace.sessions, titles)
    at = {s.id: s.created if sort == "created" else s.updated for s in workspace.sessions}
    reads = {s.id: (titles[s.id], s.claimed_model, words.when(at[s.id])) for s in workspace.sessions}
    alike, groups = Counter(reads.values()), OrderedDict()
    if sort == "name":
        order = sorted(workspace.sessions, key=lambda s: titles[s.id].casefold())
    else:
        order = sorted(workspace.sessions, key=lambda s: (at[s.id] is None, -(at[s.id] or 0.0), s.id))
    for s in order:
        home = homes[s.id]
        if platform and (home is None or home.id != platform) or coding and not s.coding:
            continue
        model, day = words.short_model(s.claimed_model), "" if sort == "name" else words.day(at[s.id])
        card = {"id": s.id, "name": titles[s.id], "project": words.shown(s.project or ""), "unreadable": bool(s.error),
                "preview": words.excerpt(words.shown(s.preview), opencode.PREVIEW),
                # A card under a day gives the time alone. Cards that would read the same also name their routes.
                "line": ", ".join(filter(None, [model, words.clock(at[s.id]) if day else words.minute(at[s.id]), routes[s.id] if alike[reads[s.id]] > 1 else ""])),
                "recent": s.updated is not None and 0 <= now - s.updated <= RECENT, "coding": s.coding}
        card["words"] = " ".join([card["name"], card["project"], card["preview"], model, words.shown(s.source), home.name if home else "",
                                  words.day(at[s.id])]).lower()
        groups.setdefault(day, []).append(card)
    return [{"day": day, "cards": found} for day, found in groups.items()]


# one session ----------------------------------------------------------------------------
def address(question: str) -> str:
    """What stands for a question in an address. It is the question's id where that is plain. An id can also hold a slash, a
    secret or nothing at all, and then a few digits of its hash stand for it."""
    plain = re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_. -]*", question) and words.shown(question) == question
    return question if plain else "~" + hashlib.sha256(question.encode("utf-8", "replace")).hexdigest()[:12]


def told_apart(texts: list[str]) -> list[str]:
    """Questions as they go on their lines. Long ones that all open with the same words are shown from where they differ."""
    flat = [" ".join(text.split()) for text in texts]
    opening = os.path.commonprefix(flat)
    same = opening.rfind(" ") + 1 if len(flat) > 1 and min(map(len, flat)) > WHOLE else 0
    return [words.excerpt(f"\u2026 {text[same:]}" if same > WHOLE // 2 else text, LINE) or "A prompt without a name" for text in flat]


def groups(tests: dict, turns: list) -> list[dict]:
    """The questions that were asked, by kind, with how many answers each got."""
    found = OrderedDict()
    for turn in turns:
        name, questions = turn.question or "", found.setdefault(turn.test or "", OrderedDict())
        if name not in questions:
            questions[name] = {"id": address(name), "text": words.shown(turn.prompt or name), "answers": 0, "failed": 0, "places": []}
        questions[name]["answers" if turn.ok else "failed"] += 1
        questions[name]["places"].append(turn.index)
    order = {test: place for place, test in enumerate(tests)}
    out = []
    for test, questions in sorted(found.items(), key=lambda item: order.get(item[0], len(order))):
        for row, text in zip(questions.values(), told_apart([row["text"] for row in questions.values()])):
            row["text"] = text
        out.append({"key": words.shown(test or "none"), "name": words.KINDS[authentication.way_of(tests, test)],
                    "questions": list(questions.values())})
    return out


def host_view(session: Session, found: hosts.Found) -> dict:
    """What is known about the host of a session that did not write it down."""
    if len(found.shares) > 1:
        return {"name": ", ".join(f"{words.shown(host)} ({words.plural(calls, 'call')})" for host, calls in Counter(found.shares).most_common()), "find": False}
    if found.listing:
        return {"name": words.shown(found.name), "find": False}
    if found.alike:
        return {"name": f"{' or '.join(words.shown(host) for host in found.alike)}, which ask the same price", "find": False}
    return {"name": "No host asks the price it paid" if found.read_at else "", "find": True}


def session_view(workspace: Workspace, session: Session, turns: list, exchanges: list, found: hosts.Found) -> dict:
    name, router = name_of(workspace, session)
    view = {"id": session.id, "name": name, "kind": session.kind, "groups": [], "messages": [], "host": None, "proven": None, "error": words.shown(session.error or "")}
    if session.kind == opencode.KIND:
        view["messages"] = [{"at": exchange.index, "text": words.excerpt(words.shown(exchange.text), LINE) or "Before the first message",
                             "calls": words.plural(len(exchange.steps), "call"), "places": [exchange.index]} for exchange in exchanges]
        view["host"] = host_view(session, found)
        router, said = workspace.config.display.router(session.via or ""), f"{words.plural(session.turns, 'message')}, {words.plural(session.ok, 'model call')}"
    elif session.kind == proofs.KIND:
        said = "" if session.error else "1 response with its proof"
    else:
        view["groups"] = groups(question_tests(session), turns)
        count = sum(len(group["questions"]) for group in view["groups"])
        said = f"{words.plural(count, 'prompt')}, {words.plural(session.ok, 'response')}"
    said += f", {words.number(session.failed)} failed" if session.failed else ""
    facts = [("Model", words.shown(session.claimed_model or "Not named")), ("Router", router), ("Started", words.when(session.started)),
             ("Holds", said), ("Cost", words.money(session.cost, session.cost_unit))]
    return dict(view, facts=[(key, words.shown(value)) for key, value in facts if value])


def proof_view(proven: proofs.Proven) -> dict:
    """The question, the answer and what is known about the proof that came with it."""
    facts = [("Made with", words.shown(proven.made_with)), ("Size", words.size(proven.bytes)), ("Time to make it", words.duration(proven.seconds))]
    return {"question": words.shown(proven.question).strip(), "answer": words.shown(proven.answer).strip(), "note": words.shown(proven.note),
            "facts": [(name, value) for name, value in facts if value]}


def message_view(exchange: opencode.Exchange) -> dict:
    """One message of the user with everything the model did until the next one."""
    text = words.shown(exchange.text)
    return {"text": text if words.excerpt(text, WHOLE) != text else "", "flow": transcript.flow(exchange.steps), "totals": transcript.totals(exchange.steps)}


def named_references(report: dict | None, session_id: str) -> list[dict]:
    """The references a report on this session names. A file somebody changed by hand can hold anything in their place."""
    about, named = (report or {}).get("session"), (report or {}).get("reference")
    if not isinstance(about, dict) or about.get("id") != session_id:
        return []
    return [one for one in (named if isinstance(named, list) else [named]) if isinstance(one, dict) and isinstance(one.get("id"), str)]


def question_view(session_id: str, tests: dict, turns: list, question: str, beside: dict | None, details: bool = True, can: Sendable | None = None) -> dict | None:
    """One question with every answer to it, and the reference's answers beside them once the session was verified. While somebody
    chooses what goes out, `can` tells which answers get a box."""
    mine = [turn for turn in turns if (turn.question or "") == question]
    if not mine:
        return None
    ways = (tests.get(mine[0].test) or {}).get("statistics") or DEFAULT_STATISTICS.get(mine[0].test or "", [])
    answered, left = [turn for turn in mine if turn.ok], {offer.index for offer in can.left} if can else set()
    rows, lists = [], []
    if beside:
        rows = [{"word": words.shown(row["word"]) or "no response", "host": round(100 * row["host"], 1), "reference": round(100 * row["reference"], 1)}
                for row in beside["words"]]
        if rows and max(beside["rest"].values()) > 0:
            rows.append({"word": "other words", "host": round(100 * beside["rest"]["host"], 1), "reference": round(100 * beside["rest"]["reference"], 1)})
        lists = [words.shown(text) for text in beside["texts"]["reference"]]
    elif "one-word" in ways and answered:
        tally = Counter(words.shown(turn.answer or "").strip() for turn in answered)
        rows = [{"word": word or "no response", "host": round(100 * count / len(answered), 1), "reference": None} for word, count in tally.most_common(8)]
    text = words.shown(mine[0].prompt or "This prompt has no saved text.")
    first = ANSWERS + 1 if len(mine) == ANSWERS + 1 else ANSWERS  # one more takes no more room than the line that would hide it
    return {
        "text": text if words.excerpt(text, WHOLE) != text else "", "rows": rows, "reference_texts": lists,
        "tokens": beside["tokens"] if beside and None not in beside["tokens"].values() else None,
        "answers": [{"index": turn.index, "text": words.shown(turn.answer or "") if turn.ok else f"Failed with status {turn.status}", "ok": turn.ok,
                     "box": turn.index in left, "sent": can is not None and turn.index in can.gone} for turn in mine],
        "first": first, "session": session_id if details else "", "compared": beside is not None, "choosing": can is not None,
    }


# what goes out for an authentication ----------------------------------------------------
def ranges(chosen: Iterable[int]) -> str:
    """Places of responses in few letters, such as 3,17,20-25. The script of the page writes them the same way."""
    runs: list[list[int]] = []
    for place in sorted(chosen):
        if runs and place == runs[-1][1] + 1:
            runs[-1][1] = place
        else:
            runs.append([place, place])
    return ",".join(f"{first}-{last}" if last > first else str(first) for first, last in runs)


def places(ranged: str) -> list[int]:
    """The places behind such ranges. A form can send anything, so they are counted before a list of them is made."""
    if ranged and not RANGES.fullmatch(ranged):
        raise authentication.Refused(UNREADABLE)
    ends = [(int(first), int(last or first)) for first, _, last in (part.partition("-") for part in ranged.split(",") if part)]
    if any(last < first for first, last in ends):
        raise authentication.Refused(UNREADABLE)
    if sum(last - first + 1 for first, last in ends) > authentication.MOST:
        raise authentication.Refused(f"At once you can send at most {authentication.MOST} responses.")
    return [place for first, last in ends for place in range(first, last + 1)]


class Sendable(NamedTuple):
    """What a session can send for an authentication."""
    newest: authentication.Authentication | None  # its newest request, which may have ended
    known: set[str]  # the prompts that a mechanism can read
    left: list[authentication.Offer]  # the responses that did not go out for a request that still goes on
    gone: set[int]  # the places of those that did

    @property
    def going(self) -> authentication.Authentication | None:
        return self.newest if self.newest and self.newest.state != authentication.DONE else None

    @property
    def least(self) -> int:
        """The fewest responses the next sending takes."""
        return 1 if self.going else authentication.LEAST

    @property
    def now(self) -> bool:
        """False while somebody reads what went out, and where too few are left."""
        return (self.going is None or self.going.state == authentication.ASKED) and len(self.left) >= self.least


def sendable(library: Library, session: Session, held: list) -> Sendable:
    newest, known = authentication.Authentications(library.home).of(session.id), authentication.known(library, session, held)
    gone = {copy["index"] for copy in newest.responses} if newest and newest.state != authentication.DONE else set()
    return Sendable(newest, known, [offer for offer in authentication.offers(session, held, known) if offer.index not in gone], gone)


def asked_for(kept: authentication.Authentication) -> int:
    """How many responses somebody asked the buyer for last."""
    return next((step["count"] for step in reversed(kept.record) if step["did"] == "asked"), authentication.USUAL)


def pick(session: Session, can: Sendable, number: str) -> list[int]:
    """The responses that stand chosen, as many as an address names. Where it names no number, that is the usual one or the one somebody asked for."""
    named, usual = whole(number), asked_for(can.going) if can.going else authentication.USUAL
    return authentication.draw(can.left, usual if named is None else named, session.id)


def boxes(view: dict, can: Sendable, picked: list[int]) -> None:
    """Tells each row of a session which responses its box stands for, how many of them the pick holds and how many went out."""
    left, picked = {offer.index for offer in can.left}, set(picked)
    for row in [*(question for group in view["groups"] for question in group["questions"]), *view["messages"]]:
        mine = [place for place in row["places"] if place in left]
        row.update(box=ranges(mine), can=len(mine), picked=len(picked.intersection(mine)), sent=len(can.gone.intersection(row["places"])))


# what it can be verified with -----------------------------------------------------------
def choice_view(choice: Choice, on: bool, found: list[dict] | None) -> dict:
    """One mechanism in the pane. One that decides shows the scale, and a note says in a line what a host reported about itself."""
    mechanism = choice.mechanism
    parts = [{"name": part["name"], "method": part["method"], "outcome": part["outcome"], "said": words.finding(part), "note": part["method"] not in DECIDES,
              "scale": chart.scale(part)} for part in found or []]
    return {"id": mechanism.id, "name": mechanism.name, "what": mechanism.what, "how": choice.how, "why": choice.why,
            "on": on and choice.how != "cannot", "parts": parts, "decides": any(method in DECIDES for method in mechanism.methods)}


def add(app: FastAPI, studio: Studio) -> None:
    opened, sending = Opened(), threading.Lock()  # the lock keeps two presses at the same moment from making two requests

    def host_of(now: Now, session: Session) -> str:
        """The host of a session under the name its page has for it."""
        if session.kind == "probe-run":
            return " via ".join(part for part in name_of(now.workspace, session) if part)
        return session.provider or "" if session.kind == proofs.KIND else opened.host(session, now.library).name

    def choices_for(library: Library, session: Session, turns: list) -> tuple[list[Choice], list[asking.Plan]]:
        """What a session can be verified with, and what its host would be asked for it."""
        listing = opened.host(session, library).listing if session.kind != proofs.KIND else None
        choices = library.choices(session, {turn.question for turn in turns if turn.ok and turn.question}, can_ask=listing is not None)
        read: dict[str, tuple] = {}
        for choice in choices:
            if choice.how == "ask":
                read.setdefault(choice.reference.id, (choice.reference, set()))[1].update(choice.mechanism.methods)
        return choices, [asking.plan(library, reference, listing, asked_model(session), methods) for reference, methods in read.values()]

    def nothing(library: Library, session: Session, choices: list[Choice], shown: dict) -> dict:
        """Why no mechanism can run on a session, and what would help."""
        if session.kind == proofs.KIND:
            shown["why"] = "OIV could not read this response, so it has nothing to verify." if session.error else "The settings file names no verifier for this proof."
            return shown
        if session.kind == opencode.KIND and any(c.reference is not None for c in choices):
            found = opened.host(session, library)
            shown["why"] = ("These hosts ask the same price, so nobody can say which of them responded." if found.alike else
                            "No host that serves this model now asks the price this session paid." if found.read_at else
                            "OpenCode does not save which host responded. The price it paid can tell. Press Find the host.")
            return shown
        whys = [c.why for c in choices]  # one mechanism can have a reason of its own, and what stands in the way of most is told
        shown["why"] = "No mechanism fits this session." if not whys else whys[0] if choices[0].reference is None else max(whys, key=whys.count)
        shown["build"] = not choices or any(c.reference is None or c.why == NO_QUESTION for c in choices)
        # Somebody who is no admin reads one plain sentence, unless a reference that is there could not be loaded.
        shown["broken"] = any(c.why.lower().startswith("reference '") for c in choices)
        return shown

    def panel(now: Now, session: Session, turns: list, run: str) -> dict:
        """The verification pane, before, while and after the scoring goes on."""
        library, job = now.library, studio.jobs.get(run) if run else None
        if job is not None and (job.kind, job.about) != ("verify", session.id):
            job = None
        choices, plans = choices_for(library, session, turns)
        key = library.home.has_key(asking.KEY) if plans else True
        if not key:
            choices = [c if c.how != "ask" else dataclasses.replace(c, how="cannot", why="It asks the host, which needs a key you have not added yet.") for c in choices]
        state = job.state if job else ""  # taken before the view, since work that ends in between is told in full on the next page
        view = job.view if job else {}
        chosen, found = view.get("chosen", set()), view.get("found", {})
        can = [c for c in choices if c.how != "cannot"] if session.kind != proofs.KIND or not session.error else []
        last = studio.reports.last_for(session.id)
        shown = {
            # what the answers get compared with, by the reference's own label and never by the service it came from
            "compared": next((c.reference.label for c in [*can, *choices] if c.reference is not None and session.kind != proofs.KIND), ""),
            "state": "ready" if can else "none" if key else "key", "run": run if job else "",
            # A proof counts for a model only against fingerprints the config names, so the pane says when it names none.
            "pinned": session.kind == proofs.KIND and any(library.terms(c.mechanism)["trusted"] for c in choices),
            # The mechanisms that decide come first, since the scale is what the pane is about.
            "cards": sorted((choice_view(c, c.mechanism.id in chosen if job else c.mechanism.on, found.get(c.mechanism.id)) for c in choices),
                            key=lambda card: not card["decides"]),
            "why": "", "build": False, "broken": False, "said": "", "answers": view.get("answers", 0), "total": view.get("total", 0), "result": None, "trouble": "",
            "detail": "", "asked": view.get("asked", ""), "last": {"id": last["id"], "at": words.when(last.get("at"))} if last and not job else None,
            "ask": {"host": words.shown(plans[0].listing.host), "requests": sum(len(plan.jobs) for plan in plans),
                    "dollars": f"${sum(plan.most for plan in plans):,.2f}"} if plans else None,
        }
        if not can and key and job is None:
            return nothing(library, session, choices, shown)
        if job is None:
            return shown
        if state == "running":
            return dict(shown, state="running", said=job.said)
        if state == "failed":
            if isinstance(job.error, (asking.Stopped, WireError, proofs.NotVerified)):
                return dict(shown, state="failed", trouble=words.shown(str(job.error)))
            where, said = failure(job.error)
            return dict(shown, state="failed", trouble=STOPPED.get(where, "The verification stopped."), detail=words.shown(said))
        report = studio.reports.load(job.result)
        if report is None:
            return dict(shown, run="")
        return dict(shown, state="done", result={"outcome": report["outcome"], "said": words.conclusion(report), "took": words.took(report),
                                                 "report": report["id"]})

    def asked_view(run: str, report: str) -> dict | None:
        """The questions a host was asked for a verification."""
        made = asking.run_of(studio.home, run) if run else None
        if made is None:
            return None
        return {"groups": groups(question_tests(made), made_here(made)), "query": f"asked={run}" + (f"&report={report}" if report else "")}

    def sent_view(can: Sendable, readable: bool) -> dict:
        """What became of the newest request of a session. Before it ends the buyer hears no outcome and sees no pointer."""
        from oiv.studio.pages import reports  # imported here, since that page needs this one

        kept, last = can.newest, {step["did"]: step for step in can.newest.record}  # the last step of each kind
        view = {"state": kept.state, "count": len(kept.responses), "at": words.when(last["sent"]["at"]), "needs": asked_for(kept), "left": len(can.left) if readable else None,
                "outcome": "", "said": "", "report": ""}
        if kept.state == authentication.DONE:
            report = studio.reports.load(kept.report or "")
            view.update(outcome=last["ended"]["outcome"], **({"said": reports.read(report)["said"], "report": report["id"]} if report else {}))
        return view

    def draw(request: Request, now: Now, session: Session | None = None, run: str = "", status: int = 200, choose: str | None = None) -> HTMLResponse:
        homes, query = platforms_of(now.workspace), request.query_params
        listed, platform, sort, coding = choice(request, homes)
        context = {"days": cards(now.workspace, homes, platform, sort, time.time()), "platforms": listed, "platform": platform, "sorts": SORTS, "sort": sort, "coding": coding, "run": run,
                   "total": len(now.workspace.sessions), "config": words.shown(str(now.workspace.config_path)), "session": None, "panel": None, "opened": "",
                   "from_opencode": any(source.adapter == opencode.KIND for source in now.workspace.config.sources), "asked": None, "trouble": "",
                   "choosing": None, "sent": None, "sends": 0, "short": 0, "least": authentication.LEAST}
        title = "Sessions"
        if session is not None:
            turns, exchanges, trouble, unread = [], [], opened.said.pop(session.id, ""), ""
            try:
                turns = opened.turns(session)
                exchanges = opened.exchanges(session) if session.kind == opencode.KIND else []
            except SourceError as error:
                unread = str(error)
                trouble = trouble if session.error else unread  # the page says already what was wrong when the sessions were read
            shown, view, asked = session_view(now.workspace, session, turns, exchanges, opened.host(session, now.library)), None, None
            can = sendable(now.library, session, exchanges or turns) if studio.admin() else None
            if can and can.now and choose is not None:
                picked = pick(session, can, choose)
                boxes(shown, can, picked)
                context["choosing"] = {"count": len(picked), "picked": ranges(picked), "least": can.least, "most": authentication.MOST, "left": len(can.left),
                                       "gone": len(can.gone), "request": can.going.id if can.going else ""}
            else:
                view = panel(now, session, turns, run)
                if unread and view["state"] == "none":
                    view.update(why="OIV cannot compare anything while it cannot read the session.", build=False)
                try:
                    asked = asked_view(view["asked"], view["result"]["report"] if view["result"] else "")
                except SourceError as error:
                    trouble = trouble or str(error)
                if can:
                    context["sent"] = sent_view(can, not unread) if can.newest else None
                    if not can.going and view["state"] != "running":
                        context["sends" if can.now else "short"] = authentication.USUAL if can.now else len(can.left)
            context.update(session=shown, panel=view, opened=session.id, trouble=words.shown(trouble), asked=asked)
            title = shown["name"]
            if session.kind == proofs.KIND and not session.error:
                try:
                    context["session"]["proven"] = proof_view(proofs.load(session))
                except (OSError, ValueError) as error:  # a file went away since the list was read
                    context["session"]["error"] = words.shown(str(error))
        answer = studio.page(request, "verification.html", place="sessions", title=title, status=status, **context)
        if "from" in query or "sort" in query:  # only what the program knows goes into the cookie, never the words of an address
            answer.set_cookie(CHOICE, f"{platform}.{sort}.{'' if coding else 'all'}", max_age=365 * 24 * 60 * 60, path="/", samesite="strict", httponly=True)
        return answer

    @app.get("/sessions/{session_id}/verify")
    def one(request: Request, session_id: str, run: str = "", choose: str | None = None):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        session = now.workspace.session(session_id)
        return draw(request, now, session, run, choose=choose) if session else studio.not_found(request, "session")

    @app.post("/sessions/{session_id}/verify")
    def press(request: Request, session_id: str, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        session = now.workspace.session(session_id)
        if session is None:
            return studio.not_found(request, "session")
        library = now.library
        try:
            turns = opened.turns(session)
        except SourceError:  # its page says why
            return RedirectResponse(f"/sessions/{session_id}/verify", status_code=303)
        choices, plans = choices_for(library, session, turns)
        # Only the admin picks mechanisms. Everybody else gets every one that is on, as the pane promised.
        chosen = set(sent.getlist("mechanism")) if studio.admin() else {c.mechanism.id for c in choices if c.mechanism.on}
        choices, key = [c for c in choices if c.mechanism.id in chosen], library.home.key(asking.KEY)
        if not any(c.how in ("saved", "proof") or c.how == "ask" and key for c in choices):
            return RedirectResponse(f"/sessions/{session_id}/verify", status_code=303)
        subject = Subject(session.id, host_of(now, session), session.claimed_model or "", session.source, session.kind, session.started)

        def work(job) -> str:
            if session.kind == proofs.KIND:
                return prove(library, studio.reports, subject, choices, proofs.load(session), job)
            ask = asking.asker(library, key, plans[0].listing, asked_model(session), {"session": session.id}, job) if plans else None
            return verify(library, studio.reports, subject, choices, turns, job, exclude=session.digest or None, ask=ask)

        job = studio.jobs.start("verify", session.id, work, chosen=chosen)
        return RedirectResponse(f"/sessions/{session_id}/verify?run={job.id}", status_code=303)

    @app.post("/sessions/{session_id}/send")
    def send(request: Request, session_id: str, sent=Depends(form)):
        """Sends chosen responses of a session for an authentication, or more of them once somebody asked."""
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        session = now.workspace.session(session_id)
        if session is None or not studio.admin():
            return studio.not_found(request, "session" if studio.admin() else "page")
        requests = authentication.Authentications(now.library.home)
        try:
            held, chosen = opened.responses(session), places(sent.get("picked", ""))
            with sending:
                can = sendable(now.library, session, held)
                if sent.get("request", "") not in ("", can.going.id if can.going else ""):  # somebody ended it while the buyer chose
                    raise authentication.Refused("This authentication has ended.")
                if can.going and can.going.state == authentication.OPEN:
                    raise authentication.Refused("You sent responses of this session already. Wait for the result.")
                if sent.get("picked") == sent.get("drawn"):  # nobody changed the pick, and a session that grew since then has another one
                    chosen = authentication.draw(can.left, len(chosen), session.id)
                out = authentication.sending(session, held, can.known, chosen, can.gone)
                if can.going:
                    requests.send(can.going.id, *out)
                else:
                    requests.open(session, host_of(now, session), *out, authentication.own_lines(now.library, session, held, out[0]))
        except (authentication.Refused, SourceError) as error:
            opened.said[session.id] = str(error)
        return RedirectResponse(f"/sessions/{session_id}/verify", status_code=303)

    @app.post("/sessions/{session_id}/host")
    def find_host(request: Request, session_id: str):
        """Reads the router's public list of hosts for the session's model. The request names the model and nothing else."""
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        session = now.workspace.session(session_id)
        if session is None:
            return studio.not_found(request, "session")
        try:
            hosts.read(now.library.home, asked_model(session))
        except (WireError, hosts.NoHosts) as error:
            opened.said[session.id] = str(error)
        return RedirectResponse(f"/sessions/{session_id}/verify", status_code=303)

    @app.get("/sessions/{session_id}/messages/{index}")
    def message(session_id: str, index: str):
        now = studio.now()
        session, place = now.workspace.session(session_id) if now.workspace else None, whole(index)
        try:
            exchanges = opened.exchanges(session) if session and session.kind == opencode.KIND else []
        except SourceError as error:
            return PlainTextResponse(words.shown(str(error)), status_code=503)
        if place is None or place >= len(exchanges):
            return PlainTextResponse("This session holds no such message.", status_code=404)
        return studio.part("message.html", m=message_view(exchanges[place]))

    @app.get("/sessions/{session_id}/questions/{question}")
    def question(session_id: str, question: str, report: str = "", asked: str = "", choose: str = ""):
        """One question with its answers. With `choose` each answer that can go out gets a box. What stands in it says how many went
        out before, so that a row which was filled earlier is filled anew after a sending."""
        now = studio.now()
        session = now.workspace.session(session_id) if now.workspace else None
        if session is None:
            return PlainTextResponse("This session is gone.", status_code=404)
        made = asking.run_of(studio.home, asked) if asked else session
        try:
            turns, beside = (made_here(made) if asked else opened.turns(session)) if made else [], None
        except SourceError as error:
            return PlainTextResponse(words.shown(str(error)), status_code=503)
        question = next((name for name in dict.fromkeys(turn.question or "" for turn in turns) if address(name) == question), question)
        verified = studio.reports.load(report) if report else None
        for reference in named_references(verified, session_id):
            try:
                held = now.library.info(reference["id"])
                if held.run_digest == reference.get("digest"):  # else it holds other answers now than the ones the session was compared with
                    beside = beside or now.library.judge(held).beside(question, turns)
            except (ConfigError, ValueError):
                continue  # the reference is gone, and the session's own answers can still be shown
        can = sendable(now.library, session, turns) if choose and not asked and studio.admin() else None
        view = question_view(session_id, question_tests(made) if made else {}, turns, question, beside, details=not asked, can=can)
        if view is None:
            return PlainTextResponse("This session holds no such prompt.", status_code=404)
        return studio.part("question.html", q=view)

    @app.get("/sessions/{session_id}/turns/{index}")
    def turn(request: Request, session_id: str, index: str):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        session, position = now.workspace.session(session_id), whole(index)
        back = (f"/sessions/{session_id}", "Back to the session") if session else ("/", "Sessions")
        if session is None or position is None:
            return studio.not_found(request, "session" if session is None else "response", back)
        try:
            found = read_page(session, position, 1)
        except OSError:
            return studio.not_found(request, "session file", back)
        if not found:
            return studio.not_found(request, "response", back)
        asked, record = found[0]
        proxy, lifecycle, trouble = None, None, ""
        try:
            proxy = studio.proxy(now.workspace, session.source)
            if proxy and asked.response_id:
                lifecycle = proxy.lifecycle([asked.response_id]).get(asked.response_id)
        except sqlite3.Error as error:  # not a database, or held just now by the program that writes it
            trouble = str(error) or type(error).__name__
        view = dict(records.turn_view(asked, record, lifecycle, proxy is not None), proxy_trouble=words.shown(trouble))
        return studio.page(request, "turn.html", place="sessions", title=f"Response {view['number']}", t=view, back=back, name=name_of(now.workspace, session)[0])
