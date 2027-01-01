"""Reads the sessions OpenCode keeps in its own database, and changes nothing there.

OpenCode 2 saves each conversation in one SQLite file: what the user wrote, and for every
call to a model what came back, the tokens it used and what it cost. It does not save
which host behind the router answered. The cost can tell that, see oiv.prices, as long as
it is the router's own charge. OpenCode saves that charge since its version 2.2. What
earlier ones saved is an estimate, so a session they began has no charges to go by.

The same file holds the keys OpenCode signs in with. Four tables are read here, and the
connection refuses every other one. Three hold the sessions. The fourth is `project`, of
which only the columns `id`, `name` and `worktree` are read, for the name of a session's
project. The file is opened read-only and read as it stands at one moment, so OpenCode can
go on writing. While OpenCode is closed, SQLite needs two
small files of its own beside the database to read it, and OpenCode clears them away.

A session is listed when it holds a call through the router to an open model.

A session that another one started, for a task it handed on, is part of that session and
not listed by itself. Its calls are put into the exchange that was under way when they
were made, going by the clock. One without a time is left out, since nobody can say where
it belongs.

A session forked from another one begins with copies of its messages. They are left out as
long as the other session still has them, so that no call is counted twice.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
import sqlite3
import time
from bisect import insort
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path, PureWindowsPath
from typing import Iterator

from oiv.config import Source
from oiv.prices import Charged
from oiv.redact import redact
from oiv.references.model import whole
from oiv.sessions.probe_runs import SUMMARY, Session, SourceError, masked, pack, spread, unpack

KIND = "opencode"  # what these sessions are called, and their rows in the cache
DATABASE = Path("~/.local/share/opencode/opencode.db")
ROUTER = "openrouter"  # what OpenCode calls the router
WAIT = 5.0  # Seconds to wait for a program that holds the whole file, which OpenCode does for moments at a time.
SETTLED = 10.0  # Seconds a session has to be left alone before its summary is kept, twice as long as OpenCode waits to write a change.
CHARGES = (2, 2)  # The first version of OpenCode that saves what the router charged.
PREVIEW = 240  # Letters of a session's first message that a card shows.

# How the router's names for closed models start. These are families offered without their weights, and the names under which the
# router picks a model itself.
CLOSED = ("anthropic/", "openai/", "google/gemini", "x-ai/", "amazon/nova", "perplexity/sonar", "openrouter/")
# The tools of OpenCode by what they do to a project. They tell a coding session from a talk.
CHANGES = ("write", "edit", "multiedit", "patch", "apply_patch")
RUNS = ("shell", "bash", "execute")
LOOKS = ("read", "grep", "glob", "list", "lsp")
OPEN = ("openai/gpt-oss",)  # open models whose names start like those of a closed family

# The tables that are read. Of the last one only these columns are, since it holds more than the name of a project.
_TABLES = {"session_v2": None, "session_message": None, "session_part": None, "project": ("id", "name", "worktree")}
_SESSIONS = ("SELECT s.id, s.parent_id, s.fork_session_id, s.title, s.version, s.time_updated, s.time_created, s.project_id, "
             "p.name AS project_name, p.worktree FROM session_v2 AS s LEFT JOIN project AS p ON p.id = s.project_id ORDER BY s.time_created, s.id")
_CHANGES = "SELECT session_id, COUNT(*), MAX(seq), MAX(time_updated) FROM session_message GROUP BY session_id"
_MESSAGES = "SELECT id, type, seq, time_created, data FROM session_message WHERE session_id = ? ORDER BY seq"
_PARTS = "SELECT message_id, data FROM session_part WHERE session_id = ? ORDER BY message_id, ordinal"
# What somebody wrote in a session, in order, without the messages it was copied with when it was forked.
_WRITTEN = ("SELECT data FROM session_message AS own WHERE session_id = ? AND type = 'user' AND NOT EXISTS (SELECT 1 FROM session_message AS copied "
            "WHERE copied.session_id = ? AND copied.seq = own.seq AND copied.time_created = own.time_created) ORDER BY seq")
_PREVIEWS: dict[str, dict[str, tuple[str, str]]] = {}  # How each session of a source begins, with the fingerprint it was read at. Only memory holds it.


@dataclass(frozen=True)
class Part:
    """One piece of what came back from a call, in the order it came."""
    kind: str  # "text", "reasoning" or "tool"
    text: str
    seconds: float | None = None  # how long the reasoning took, where its start and its end are noted
    name: str = ""  # of the tool, and the rest is about the tool too
    status: str = ""
    input: str = ""  # what it was given, as JSON text unless it was still being written
    output: str = ""
    error: str = ""  # why it failed
    metadata: str = ""  # what OpenCode noted about the run, as JSON text


@dataclass(frozen=True)
class Step:
    """One call to a model. `input` leaves out what was read from the host's cache or written to it, `output` leaves out the reasoning."""
    index: int
    ts: float | None
    seconds: float | None  # until the answer was complete. The time its tools took after that is not in it
    model: str
    router: str
    finish: str  # why it ended, as OpenCode words it, "compaction" for a summary of the session, and "" while it runs
    input: int
    cache_read: int
    cache_write: int
    output: int
    reasoning: int
    cost: float
    parts: list[Part] = field(default_factory=list)
    error: str = ""
    helper: str = ""  # the title of the session it ran in, when another session started that one


@dataclass(frozen=True)
class Exchange:
    """One message of the user and every call that followed until the next one."""
    index: int
    ts: float | None
    text: str
    steps: list[Step] = field(default_factory=list)


def is_open(model: str) -> bool:
    """True unless the router's name for a model starts like those of a closed family.

    A session is measured against a copy of its model that somebody runs and trusts, and
    nobody can run a copy of a closed one. The list is short and names families, so a closed
    model it does not know is listed like an open one, and no reference will be found for it.
    """
    name = model.lower().removeprefix("~")  # the router writes ~ in front of a name that stands for the latest of a family
    return name.startswith(OPEN) or not name.startswith(CLOSED)


# opening the database ----------------------------------------------------------------------
def _permitted(action: int, first: str | None, second: str | None, *_) -> int:
    """SQLite asks this about everything a query would do, before it runs. Reading the four tables is all that is let through."""
    if action == sqlite3.SQLITE_READ:
        fine = first in _TABLES and (_TABLES[first] is None or second in _TABLES[first])
    elif action == sqlite3.SQLITE_PRAGMA:
        fine = first == "table_info"
    else:
        fine = action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_TRANSACTION)
    return sqlite3.SQLITE_OK if fine else sqlite3.SQLITE_DENY


def _refusal(name: str, path: Path, error: sqlite3.Error) -> SourceError:
    """What kept the database from being read, in one sentence that follows "In <config>, "."""
    code = (getattr(error, "sqlite_errorcode", None) or 0) & 0xFF
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        why = "is in use by another program, so OIV cannot read it now. Try again in a moment"
    elif code == sqlite3.SQLITE_ERROR:  # a table or a column the queries name is not there
        why = "comes from a version of OpenCode that OIV cannot read. OIV reads version 2"
    else:
        why = f"is unreadable ({error})"
    return SourceError(f"source {name!r}: the OpenCode database {path} {why}")


@contextmanager
def _reading(name: str, path: Path) -> Iterator[sqlite3.Connection]:
    """The database as it stands at this moment, for the source of this name. What is written meanwhile is not seen."""
    try:
        db = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=WAIT, isolation_level=None)
        try:
            db.set_authorizer(_permitted)
            db.row_factory = sqlite3.Row
            db.text_factory = lambda raw: raw.decode("utf-8", "replace")
            db.execute("BEGIN")
            yield db
        finally:
            db.close()
    except sqlite3.Error as error:
        raise _refusal(name, path, error) from None


# values as they are found ------------------------------------------------------------------
def _in(value, *names):
    """What a value holds under a name, under a name within that, and so on. None where there is nothing."""
    for name in names:
        value = value.get(name) if isinstance(value, dict) else None
    return value


def _text(value) -> str:
    return whole(value) if isinstance(value, str) else ""


def _amount(value) -> float:
    """A number of tokens, dollars or milliseconds. Anything that is not a number above 0 reads as 0, and so does one beyond all reason."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 1e15 else 0


def _moment(value) -> float | None:
    """A time in seconds since 1970. OpenCode writes milliseconds. None for one no calendar would show."""
    return value / 1000 if 0 < _amount(value) < 10**13 else None


def _data(raw) -> dict | None:
    """What a row holds beside its columns, or None when it cannot be read."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


# steps -------------------------------------------------------------------------------------
def _part(data) -> Part | None:
    """One piece of an answer, or None for one that holds nothing to show."""
    kind = _in(data, "type")
    if kind in ("text", "reasoning"):
        began, ended = (_moment(_in(data, "time", name)) for name in ("created", "completed"))
        took = round(ended - began, 3) if began and ended and ended >= began else None
        return Part(kind, _text(data.get("text")), seconds=took) if _text(data.get("text")) else None
    if kind != "tool":
        return None
    given, results, error, noted = (_in(data, "state", name) for name in ("input", "content", "error", "metadata"))
    said = []
    for result in results if isinstance(results, list) else []:
        named = _text(_in(result, "name")) or _text(_in(result, "mime")) or "file"
        said.append(_text(_in(result, "text")) if _in(result, "type") == "text" else f"[{named}]")
    written = lambda value: whole(json.dumps(value, ensure_ascii=False))
    return Part(kind, "", name=_text(data.get("name")), status=_text(_in(data, "state", "status")),
                input=written(given) if isinstance(given, (dict, list)) else _text(given), output="\n".join(filter(None, said)),
                error=_text(_in(error, "message")) or _text(_in(error, "type")), metadata=written(noted) if isinstance(noted, dict) else "")


def _step(message: sqlite3.Row, data: dict, parts: list | None, helper: str) -> Step | None:
    """The call to a model a message tells of, or None for a message that tells of none. Without `parts` it is read for its numbers alone."""
    tokens, times, error = data.get("tokens"), data.get("time"), data.get("error")
    trouble = _text(_in(error, "message")) or _text(_in(error, "type")) or ("error" if error or data.get("finish") == "error" else "")
    if message["type"] == "assistant":
        began, answered, ended = (_moment(_in(times, name)) for name in ("created", "streamed", "completed"))
        finish = _text(data.get("finish")) or ("error" if trouble else "unknown" if ended else "")
        more = data.get("content")  # where a version before 2.3 kept the parts, and where an answer it saved still has them
    elif message["type"] == "compaction" and tokens:  # one that still runs has not noted what it used
        began, answered, ended, finish = None, None, None, "error" if trouble else "compaction"
        more = [{"type": "text", "text": data.get("summary")}]
    else:
        return None
    done = answered or ended  # between the two its tools run
    pieces = [] if parts is None else parts or (more if isinstance(more, list) else [])  # rows of its own come first, so nothing is told twice
    used = lambda *names: int(_amount(_in(tokens, *names)))
    return Step(index=0, ts=_moment(message["time_created"]), seconds=round(done - began, 3) if began and done and done >= began else None,
                model=_text(_in(data, "model", "id")), router=_text(_in(data, "model", "providerID")), finish=finish,
                input=used("input"), cache_read=used("cache", "read"), cache_write=used("cache", "write"), output=used("output"),
                reasoning=used("reasoning"), cost=float(_amount(data.get("cost"))), parts=[part for part in map(_part, pieces) if part],
                error=trouble, helper=helper)


# sessions ----------------------------------------------------------------------------------
def _families(db: sqlite3.Connection) -> list[list[sqlite3.Row]]:
    """Every session that no other one started, each followed by those it started and those they started."""
    rows = {row["id"]: row for row in db.execute(_SESSIONS)}
    families: dict[str, list[sqlite3.Row]] = {}
    for row in rows.values():
        top, seen = row, {row["id"]}
        while (parent := rows.get(top["parent_id"])) is not None and parent["id"] not in seen:
            top = parent
            seen.add(top["id"])
        family = families.setdefault(top["id"], [top])
        if row is not top:
            family.append(row)
    return list(families.values())


def _messages(db: sqlite3.Connection, session: sqlite3.Row, parts: bool) -> Iterator[tuple[sqlite3.Row, dict | None, list | None]]:
    """The messages of one session in order, each with what it holds and, when they are asked for, the
    parts of its answer. The ones it was copied with when it was forked are left out."""
    copied = {tuple(row) for row in db.execute("SELECT seq, time_created FROM session_message WHERE session_id = ?", (session["fork_session_id"],))}
    pieces: dict[str, list] = {}
    if parts and db.execute("PRAGMA table_info(session_part)").fetchone():  # a version before 2.3 has no such table
        for row in db.execute(_PARTS, (session["id"],)):
            pieces.setdefault(row["message_id"], []).append(_data(row["data"]))
    for message in db.execute(_MESSAGES, (session["id"],)).fetchall():
        if (message["seq"], message["time_created"]) not in copied:
            yield message, _data(message["data"]), pieces.get(message["id"], []) if parts else None


def _exchanges(db: sqlite3.Connection, family: list[sqlite3.Row], parts: bool) -> tuple[list[Exchange], int]:
    """The exchanges of a session, and the number of its messages that could not be read. The
    steps are not numbered yet, and they hold their parts only when these are asked for."""
    found: list[Exchange] = []
    unread = 0
    for session in family:
        own = session is family[0]
        for message, data, pieces in _messages(db, session, parts):
            ts = _moment(message["time_created"])
            if data is None:
                unread += 1
            elif message["type"] == "user":
                if own:
                    found.append(Exchange(len(found), ts, _text(data.get("text"))))
            elif (step := _step(message, data, pieces, "" if own else _text(session["title"]) or session["id"])) is not None:
                if not found:
                    found.append(Exchange(0, ts, ""))
                if own:
                    found[-1].steps.append(step)
                elif ts is not None:
                    during = next((exchange for exchange in reversed(found) if (exchange.ts or 0.0) <= ts), found[0])
                    insort(during.steps, step, key=lambda step: step.ts or 0.0)
    return found, unread


def is_coding(found: list[Exchange]) -> bool:
    """True for a session in which the model worked on a project or wrote code more than once. A talk about other things is none."""
    parts = [part for exchange in found for step in exchange.steps for part in step.parts]
    used = [part.name for part in parts if part.kind == "tool"]
    return (any(name in CHANGES + RUNS for name in used) or sum(name in LOOKS for name in used) >= 2
            or sum(part.kind == "text" and "```" in part.text for part in parts) >= 2)


def _project(row: sqlite3.Row) -> str | None:
    """The name of a session's project. Somebody gave it one, or the last part of its folder stands for it. A scratch
    folder has none. Neither has the root or the person's own folder, whose last part would name an account."""
    if _text(row["project_id"]).startswith("scratch-"):
        return None
    folder = PureWindowsPath(_text(row["worktree"]))  # this kind reads both ways of writing a path, and a root has no name in either
    own = folder == PureWindowsPath(os.path.expanduser("~"))
    return redact(" ".join(_text(row["project_name"]).split()) or ("" if own else folder.name)) or None


def _preview(db: sqlite3.Connection, row: sqlite3.Row) -> str:
    """How the first message somebody wrote in a session begins, with its secrets masked before it is cut. One letter
    more than a card shows is kept, so the card can tell that there was more."""
    for written in db.execute(_WRITTEN, (row["id"], row["fork_session_id"])):
        said = " ".join(redact(_text(_in(_data(written["data"]), "text"))).split())
        if said:
            return said[:PREVIEW + 1]
    return ""


def id_of(source: str, key: str) -> str:
    """The id a session has in the studio, from the name of its source and the id OpenCode gave it."""
    return hashlib.sha1(f"{source}/{key}".encode()).hexdigest()[:12]


def _summary(source: Source, path: Path, row: sqlite3.Row, found: list[Exchange], unread: int) -> Session | None:
    """A session in numbers, or None for one that holds no call through the router to an open model."""
    steps = [step for exchange in found for step in exchange.steps]
    asked = Counter(step.model for step in steps if step.router == ROUTER and step.model and is_open(step.model))
    if not asked:
        return None
    answered = [step for step in steps if step.finish and not step.error]
    failed = [step for step in steps if step.error]
    session = Session(
        id=id_of(source.name, row["id"]), source=source.name, path=path, tag=None, route=ROUTER, route_info=None,
        claimed_model=redact(asked.most_common(1)[0][0]), via=source.via or ROUTER, questions=None, settings={},
        turns=len(found), ok=len(answered), failed=len(failed), models=masked(Counter(step.model for step in answered)),
        cost=math.fsum(step.cost for step in steps), cost_unit="usd",
        prompt_tokens=sum(step.input + step.cache_read + step.cache_write for step in steps),
        completion_tokens=sum(step.output + step.reasoning for step in steps),
        reasoning=sum(step.reasoning > 0 for step in answered) > len(answered) / 2,
        kind=KIND, title=redact(_text(row["title"])) or None, key=row["id"], project=_project(row), coding=is_coding(found))
    if unread:
        session.error = f"{unread} message{'s' if unread > 1 else ''} of this session {'are' if unread > 1 else 'is'} unreadable"
    spread(session, [(step.ts, not step.error) for step in answered + failed if step.ts is not None])
    # OpenCode's own times for the session. Without them the first and the last call stand, as spread left them.
    session.created, session.updated = _moment(row["time_created"]) or session.created, _moment(row["time_updated"]) or session.updated
    return session


def _forget(source: Source, store, kept: set[str]) -> None:
    """Drops what the cache holds for sessions that were deleted in OpenCode."""
    for key in store.keys(KIND):
        if key.startswith(f"{source.name}/") and key not in kept:
            store.drop(KIND, key)
            for kind in ("replay", "verified"):
                store.drop(kind, id_of(source.name, key.removeprefix(f"{source.name}/")))


def _settled(marks: list[tuple | None], now: float) -> bool:
    """True when the last change to a session lies so far back that the next one is bound to bear a later time.

    OpenCode notes the time of a change in whole milliseconds, and at the end of a step it can
    change a message twice within one. A summary read between the two would pass for up to
    date from then on.
    """
    return all((_moment(changed) or now) < now - SETTLED for _, _, _, changed in filter(None, marks))


def discover(source: Source, store=None) -> list[Session]:
    """Every session in the source's database that holds a call through the router to an open model.

    A store can be passed to remember summaries until their session changes. One that has
    just changed is read again each time until it was left alone for SETTLED seconds. What
    the store kept for a session that was deleted is dropped. A database that is not there
    gives no sessions and drops nothing. One that cannot be read stops the source, with an
    error that names the file and says why.
    """
    path = Path(source.database or DATABASE).expanduser()
    if not os.path.exists(path):
        return []
    setup, now = (SUMMARY, str(path), source.via), time.time()
    sessions, known, previews = [], _PREVIEWS.get(source.name, {}), {}
    with _reading(source.name, path) as db:
        families = _families(db)
        changes = {row["session_id"]: tuple(row) for row in db.execute(_CHANGES)}
        if store:
            _forget(source, store, {f"{source.name}/{family[0]['id']}" for family in families})
        for family in families:
            key = f"{source.name}/{family[0]['id']}"
            marks = [changes.get(id) for row in family for id in (row["id"], row["fork_session_id"])]
            fingerprint = hashlib.sha256(repr((setup, [tuple(row) for row in family], marks)).encode("utf-8", "replace")).hexdigest()
            kept = store.get(KIND, key, fingerprint) if store else None
            if kept is None:
                session = _summary(source, path, family[0], *_exchanges(db, family, parts=True))  # its tools say if it is about code
                if store and _settled(marks, now) and not (session and session.error):
                    store.put(KIND, key, fingerprint, pack(session) if session else {})  # one that is not listed is remembered as well
            else:
                session = unpack(kept) if kept else None
            if session:
                # The cache holds nothing that was said, so the beginning is read here, once for each state of the session.
                begins = known[key][1] if key in known and known[key][0] == fingerprint else _preview(db, family[0])
                previews[key] = (fingerprint, begins)
                session.preview = begins
                sessions.append(session)
    _PREVIEWS[source.name] = previews
    return sessions


def _read(session: Session, parts: bool) -> tuple[list[sqlite3.Row], list[Exchange]]:
    """A session read once more from its database: its row with those of the sessions it started, and its
    exchanges. One that is gone has neither."""
    if not os.path.exists(session.path):
        return [], []
    with _reading(session.source, session.path) as db:
        family = next((family for family in _families(db) if family[0]["id"] == session.key), [])
        return family, _exchanges(db, family, parts)[0]


def exchanges(session: Session) -> list[Exchange]:
    """Everything a session holds, as it stands in the database now. Callers redact before showing."""
    _, found = _read(session, parts=True)
    number = count()
    return [dataclasses.replace(exchange, steps=[dataclasses.replace(step, index=next(number)) for step in exchange.steps]) for exchange in found]


def charged(session: Session) -> list[Charged]:
    """What each call of a session used and cost, for prices.who_charged.

    These are the calls through the router to the model the session is listed under, since
    a list of prices is for one model. A call that failed is left out, since the router may
    not have said what it cost, and OpenCode saves an estimate then. An estimate comes from
    a public table of prices and would name whichever host has its price in there.
    """
    family, found = _read(session, parts=False)
    if not family or tuple(map(int, re.findall(r"\d+", _text(family[0]["version"]))[:2])) < CHARGES:
        return []
    return [Charged(step.input, step.output, step.reasoning, step.cache_read, step.cache_write, step.cost, step.ts)
            for exchange in found for step in exchange.steps
            if step.router == ROUTER and step.model == session.claimed_model and not step.error]
