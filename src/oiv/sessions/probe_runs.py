"""Reads probe-run files, one JSON object per line and one file per session.

The line format is described in spec/probe-runs.md. Files are read where they are and
never copied.

Each file is read on its own. A line the parser cannot read is passed over like any line
that is not a JSON object, which covers the half-written last line of a session still
being saved. A field that holds the wrong kind of value reads as absent, so every line can
be shown, and its file is marked with what was found and where. A marked file is not
scored until it is mended.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from oiv.config import ConfigError, Source
from oiv.redact import redact
from oiv.references.model import answers_digest, whole

BUCKETS = 96


class SourceError(ConfigError):
    """A routes file or a question file that a source names and that cannot be read."""


def reason(error: BaseException) -> str:
    """What went wrong, on one line. For a file the system would not hand over, its own
    words for it, which leave the path out."""
    if isinstance(error, OSError) and error.strerror:
        return error.strerror
    return " ".join(f"{type(error).__name__}: {error}".split())


@dataclass(frozen=True)
class Turn:
    """One prompt and what came back for it."""
    index: int
    ts: float | None
    test: str | None
    question: str | None
    prompt: str | None
    settings: dict
    status: int
    ok: bool
    answer: str | None = None
    reasoning: str | None = None
    finish: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    cost: float | None = None
    seconds: float | None = None
    model: str | None = None
    provider: str | None = None
    fingerprint: str | None = None
    response_id: str | None = None
    first_token: dict[str, float] | None = None
    logprob_tokens: int = 0
    error: str | None = None


@dataclass
class Session:
    """One run file, or one session of another kind of store, summarised. Turns are loaded on demand with load_turns."""
    id: str
    source: str
    path: Path
    tag: str | None
    route: str
    route_info: dict | None
    claimed_model: str | None
    via: str | None
    questions: Path | None
    settings: dict
    turns: int = 0
    ok: int = 0
    failed: int = 0
    providers: dict[str, int] = field(default_factory=dict)
    models: dict[str, int] = field(default_factory=dict)
    tests: dict[str, int] = field(default_factory=dict)
    statuses: dict[str, int] = field(default_factory=dict)
    started: float | None = None
    ended: float | None = None
    cost: float = 0.0
    cost_unit: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    with_probabilities: int = 0
    reasoning: bool = False
    activity: list[int] = field(default_factory=list)
    failures: list[int] = field(default_factory=list)
    digest: str = ""  # of its questions and answers in file order, as references.model.answers_digest takes it
    error: str | None = None  # what kept the file from being read or replayed, in words that are safe to keep
    kind: str = "probe-run"  # what keeps it: a run file, or "opencode" for OpenCode's database
    title: str | None = None  # the name the program that kept it gave it
    key: str = ""  # what a store of many sessions knows it by
    project: str | None = None  # the name of the project it belongs to, where the program that kept it knows of projects
    created: float | None = None  # when it was made. For a run file this is the time of its first answer
    updated: float | None = None  # when it last changed. For a run file this is the time of its last answer
    coding: bool = False  # True when the model worked on a project in it. A run file holds test prompts, so it is none
    preview: str = ""  # how the first message somebody wrote in it begins. It is read each time and never kept in the cache

    @property
    def provider(self) -> str | None:
        """The provider most answers reported."""
        return max(self.providers, key=self.providers.get) if self.providers else None


def _questions(path: Path | None) -> dict[str, tuple[str, dict]]:
    """Question id to (text, request settings), from a question file. A file that changed is read again."""
    return _read_questions(path, _stamp(path))


@lru_cache(maxsize=16)
def _read_questions(path: Path | None, stamp: str) -> dict[str, tuple[str, dict]]:
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for spec in data.get("tests", {}).values():
        settings = {k: spec[k] for k in ("temperature", "max_tokens") if k in spec}
        for q in spec.get("questions", []):
            out[q["id"]] = (q.get("text"), settings)
    return out


def question_tests(session: Session) -> dict[str, dict]:
    """The tests of a session's question file, each with its settings and without its questions."""
    return _read_tests(session.questions, _stamp(session.questions))


@lru_cache(maxsize=16)
def _read_tests(path: Path | None, stamp: str) -> dict[str, dict]:
    try:
        tests = json.loads(path.read_text(encoding="utf-8")).get("tests", {})
        fits = lambda key, value: isinstance(value, list) if key == "statistics" else key != "questions"
        return {name: {key: value for key, value in spec.items() if fits(key, value)} for name, spec in tests.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def question_counts(session: Session) -> dict[str, int]:
    """How many questions each test of a session's question file holds."""
    return _read_counts(session.questions, _stamp(session.questions))


@lru_cache(maxsize=16)
def _read_counts(path: Path | None, stamp: str) -> dict[str, int]:
    try:
        tests = json.loads(path.read_text(encoding="utf-8")).get("tests", {})
        return {name: len(spec["questions"]) for name, spec in tests.items() if isinstance(spec.get("questions"), list)}
    except (OSError, ValueError, AttributeError):
        return {}


def _routes(path: Path | None) -> dict[str, dict]:
    """File stem to route details. A stem is the route key with ':' as '_' and '/' as '-'.
    A file that changed is read again."""
    return _read_routes(path, _stamp(path))


@lru_cache(maxsize=16)
def _read_routes(path: Path | None, stamp: str) -> dict[str, dict]:
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {key.replace(":", "_").replace("/", "-"): {"key": key, **value} for key, value in data.items()}


def _record(raw: bytes) -> dict | None:
    """A line as a record, or None for a line that holds none: it is not JSON, it is not an
    object, or it is more than the parser can read."""
    try:
        record = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return record if isinstance(record, dict) else None


def _lines(path: Path) -> Iterator[tuple[int, dict]]:
    """Every record of a file with the number of its line, counted from 1."""
    with path.open("rb") as handle:
        for number, raw in enumerate(handle, 1):
            record = _record(raw)
            if record is not None:
                yield number, record


# what a field may hold --------------------------------------------------------------------
def _real(value) -> bool:
    """True for a finite number. JSON's true and false are not numbers here."""
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:  # JSON has whole numbers of any length, and a float has not
        return False


def _moment(value) -> bool:
    """True for seconds since 1970 that a calendar can show. Milliseconds are not."""
    if not _real(value):
        return False
    try:
        datetime.fromtimestamp(value)
    except (OverflowError, OSError, ValueError):
        return False
    return True


def _text(value) -> str | None:
    """Text as it is, with half of a two-part character replaced the way references.model.whole does it."""
    return whole(value) if isinstance(value, str) else None


def _shown(value) -> str | None:
    """A field that is only ever shown, as text. One that holds a list or a group of fields is written out."""
    return _text(value) if value is None or isinstance(value, str) else whole(json.dumps(value))


def _number(value):
    return value if _real(value) else None


def _kind(value) -> str:
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN or an infinity"
    if isinstance(value, int) and not isinstance(value, bool) and not _real(value):
        return "a number with hundreds of digits"
    kinds = ((bool, "true or false"), (str, "text"), ((int, float), "a number"), (list, "a list"), (dict, "a group of fields"))
    return next((words for kind, words in kinds if isinstance(value, kind)), "an unknown kind of value")


def _problem(record: dict) -> str | None:
    """What a line holds that the format does not allow, or None. The words quote nothing that
    was stored, so they are safe to keep and to show."""
    status, ts = record.get("status"), record.get("ts")
    if status is not None and not (_real(status) and status == int(status)):
        return f"status holds {_kind(status)} where a whole number is meant"
    if ts is not None and not _moment(ts):
        return f"ts holds {'a number no date goes with' if _real(ts) else _kind(ts)} where seconds since 1970 are meant"
    answered = status == 200
    for key in ("t", "q", "a", "model", "prov") if answered else ("t", "q"):
        if record.get(key) is not None and not isinstance(record[key], str):
            return f"{key} holds {_kind(record[key])} where text is meant"
    for key in ("pt", "ct", "rt", "msat", "cost") if answered else ():
        if record.get(key) is not None and not _real(record[key]):
            return f"{key} holds {_kind(record[key])} where a number is meant"
    if answered and record.get("lp") is not None and not isinstance(record["lp"], list):
        return f"lp holds {_kind(record['lp'])} where a list is meant"
    return None


def _pairs(listed: list) -> dict[str, float]:
    """The tokens one place in an answer lists, each with its log-probability. An entry that
    is not a token and a finite number is passed over, as a token that was not listed."""
    return {pair[0]: pair[1] for pair in listed
            if isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str) and _real(pair[1])}


def places(lp) -> list[tuple[str, float | None, dict[str, float]]]:
    """The places in an answer that `lp` describes: the token the host chose, its
    log-probability when it is a number, and what the host listed there. An entry in any
    other shape is passed over."""
    out = []
    for entry in lp if isinstance(lp, list) else []:
        if isinstance(entry, list) and entry and isinstance(entry[0], str):
            listed = _pairs(entry[2]) if len(entry) > 2 and isinstance(entry[2], list) else {}
            out.append((entry[0], _number(entry[1]) if len(entry) > 1 else None, listed))
    return out


def _first_token(lp) -> dict[str, float] | None:
    """What the host listed for the first answer token, or None when it returned no list there."""
    first = lp[0] if isinstance(lp, list) and lp else None
    if not isinstance(first, list) or len(first) < 3 or not isinstance(first[2], list):
        return None
    return _pairs(first[2])


def each_line(path: Path) -> Iterator[tuple[int, dict, Turn, str | None]]:
    """Every record of a run file: the number of its line, the record, the turn it reads as,
    and what the line holds that the format does not allow, when it holds such a thing.
    No question file is consulted, so the turns carry no prompt text and no settings."""
    for index, (number, record) in enumerate(_lines(path)):
        yield number, record, _turn(index, record, {}, {}), _problem(record)


def masked(counts: Counter) -> dict[str, int]:
    """Counts by name, with any secret in a name masked before the summary is kept. Names
    that read the same once masked are counted together."""
    out: dict[str, int] = {}
    for name, count in counts.items():
        if name:
            out[redact(name)] = out.get(redact(name), 0) + count
    return out


def spread(session: Session, stamps: list[tuple[float, bool]]) -> None:
    """Notes when a session began and ended, and how its answers and its failures are spread over that time.
    Each stamp is the time of one prompt, with True for one that was answered. The two times also
    say when it was made and when it last changed, until a reader knows better."""
    session.activity, session.failures = [0] * BUCKETS, [0] * BUCKETS
    if stamps:
        session.started, session.ended = min(t for t, _ in stamps), max(t for t, _ in stamps)
        session.created, session.updated = session.started, session.ended
        span = (session.ended - session.started) or 1.0
        for t, ok in stamps:
            bucket = min(BUCKETS - 1, int((t - session.started) / span * BUCKETS))
            (session.activity if ok else session.failures)[bucket] += 1


def _summarise(session: Session) -> None:
    stamps: list[tuple[float, bool]] = []
    providers, models, tests, statuses = Counter(), Counter(), Counter(), Counter()
    reasoning, odd = 0, 0
    pairs: list[tuple[str | None, str]] = []
    for number, record, turn, problem in each_line(session.path):
        session.turns += 1
        if problem:
            odd += 1
            session.error = session.error or f"line {number}: {problem}"
        statuses[str(turn.status)] += 1
        if turn.ts is not None:
            stamps.append((float(turn.ts), turn.ok))
        if not turn.ok:
            session.failed += 1
            continue
        session.ok += 1
        providers[turn.provider] += 1
        models[turn.model] += 1
        tests[turn.test] += 1
        session.prompt_tokens += turn.prompt_tokens or 0
        session.completion_tokens += turn.completion_tokens or 0
        reasoning += 1 if (turn.reasoning_tokens or 0) > 0 else 0
        if turn.logprob_tokens:
            session.with_probabilities += 1
        if "msat" in record:
            session.cost += turn.cost or 0.0
            session.cost_unit = "msat"
        elif "cost" in record:
            session.cost += turn.cost or 0.0
            session.cost_unit = session.cost_unit or "usd"
        pairs.append((turn.question, turn.answer))
    # A summary is kept in the cache. It holds no prompt and no answer, and names a host reported are masked here, so no
    # secret is written there.
    session.providers, session.models, session.tests = masked(providers), masked(models), masked(tests)
    session.statuses = dict(statuses)
    session.reasoning = session.ok > 0 and reasoning > session.ok / 2
    if not session.claimed_model and session.models:
        session.claimed_model = max(session.models, key=session.models.get)
    spread(session, stamps)
    if session.error is None:
        session.digest = answers_digest(pairs)
    elif odd > 1:
        session.error += f" ({odd - 1} more line{'s' if odd > 2 else ''} with something unexpected)"


SUMMARY = "7"  # Another one makes every reader work its summaries out again. It changes with their fields and with how they are filled.


def _stamp(path: Path | None) -> str:
    try:
        status = Path(path).stat()
        return f"{status.st_size}:{status.st_mtime_ns}"
    except (OSError, TypeError):
        return "absent"


def pack(session: Session) -> dict:
    """A summary in the form the cache keeps it, which holds nothing that was said in the session."""
    data = dataclasses.asdict(session)
    del data["preview"]
    data["path"], data["questions"] = str(session.path), str(session.questions) if session.questions else None
    return data


def unpack(data: dict) -> Session:
    """The summary that was packed."""
    data = dict(data)
    data["path"] = Path(data["path"])
    data["questions"] = Path(data["questions"]) if data.get("questions") else None
    return Session(**data)


def _id(source: Source, relative: Path) -> str:
    return hashlib.sha1(f"{source.name}/{relative.as_posix()}".encode()).hexdigest()[:12]


def _forget(source: Source, store, found: set[str]) -> None:
    """Drops what the cache kept for run files that are gone from the source's folder."""
    for key in store.keys("summary"):
        path = Path(key)
        if key not in found and path.is_relative_to(source.runs) and not path.exists():
            store.drop("summary", key)
            for kind in ("replay", "verified"):
                store.drop(kind, _id(source, path.relative_to(source.runs)))


def _aside(source: Source, what: str, path: Path | None, read):
    """Reads one of a source's side files, and refuses the source in words that name the file when it cannot be read."""
    try:
        return read(path)
    except Exception as error:
        raise SourceError(f"source {source.name!r}: the {what} file {path} is unreadable ({reason(error)})") from None


def discover(source: Source, store=None) -> list[Session]:
    """Every run file under the source's folder, nested one level by tag or flat.

    Reading a file to summarise it takes time, so a store can be passed to remember
    summaries until the file or the source's settings change. What the store kept for a
    file that has since been removed is dropped. A folder that is away as a whole, such as
    an unplugged disk, drops nothing.

    A run file that cannot be read stays in the list, with what went wrong as its `error`,
    and its summary is not remembered. A routes file or a question file that cannot be
    read stops the whole source, with an error that names the file.
    """
    routes = _aside(source, "routes", source.routes, _routes)
    _aside(source, "prompt", source.questions, _questions)
    sessions = []
    if not source.runs.is_dir():
        return sessions
    setup = json.dumps([SUMMARY, source.name, str(source.runs), str(source.questions), str(source.routes), _stamp(source.routes),
                        source.model, source.via, source.settings], sort_keys=True)
    paths = sorted(list(source.runs.glob("*/*.jsonl")) + list(source.runs.glob("*.jsonl")))
    if store:
        _forget(source, store, {str(path) for path in paths})
    for path in paths:
        relative = path.relative_to(source.runs)
        fingerprint = f"{_stamp(path)}:{setup}"
        kept = store.get("summary", str(path), fingerprint) if store else None
        if kept:
            sessions.append(unpack(kept))
            continue
        tag = relative.parts[0] if len(relative.parts) > 1 else None

        def blank() -> Session:
            # Route details are free in form and are kept in the cache, so a value under a secret's name is masked here.
            return Session(
                id=_id(source, relative),
                source=source.name, path=path, tag=tag, route=path.stem, route_info=redact(routes.get(path.stem)),
                claimed_model=source.model, via=source.via, questions=source.questions, settings=dict(source.settings),
            )

        session = blank()
        try:
            _summarise(session)
            if session.error:
                session.error = redact(f"{relative.as_posix()}, {session.error}")
        except Exception as error:  # one file that cannot be read must not take the other sessions with it
            session = blank()
            session.activity, session.failures = [0] * BUCKETS, [0] * BUCKETS
            session.error = redact(f"{relative.as_posix()}: {reason(error)}")
        sessions.append(session)
        if store and not session.error:
            store.put("summary", str(path), fingerprint, pack(session))
    return sessions


def turn_of(index: int, record: dict) -> Turn:
    """One line of a run file as a turn, without the text of its question."""
    return _turn(index, record, {}, {})


def _turn(index: int, record: dict, lookup: dict, overrides: dict) -> Turn:
    """One line as a turn. A field that holds the wrong kind of value reads as absent, so
    this never fails and any line can be shown. `_problem` says what was wrong with it."""
    q, test = _text(record.get("q")), _text(record.get("t"))
    text, settings = lookup.get(q, (None, {}))
    settings = dict(overrides.get(test) or settings)
    status, ts = record.get("status"), record.get("ts")
    status = int(status) if _real(status) and status == int(status) else 0
    ts = ts if _moment(ts) else None
    if status != 200:
        return Turn(index=index, ts=ts, test=test, question=q, prompt=text, settings=settings,
                    status=status, ok=False, seconds=_number(record.get("s")), error=_shown(record.get("err")))
    lp = record.get("lp")
    return Turn(
        index=index, ts=ts, test=test, question=q, prompt=text, settings=settings, status=200, ok=True,
        answer=_text(record.get("a")) or "", reasoning=_shown(record.get("r")), finish=_shown(record.get("fin")),
        prompt_tokens=_number(record.get("pt")), completion_tokens=_number(record.get("ct")),
        reasoning_tokens=_number(record.get("rt")), cost=_number(record.get("msat", record.get("cost"))),
        seconds=_number(record.get("s")), model=_text(record.get("model")), provider=_text(record.get("prov")),
        fingerprint=_shown(record.get("fp")), response_id=_text(record.get("id")),
        first_token=_first_token(lp), logprob_tokens=len(lp) if isinstance(lp, list) else 0,
    )


def load_turns(session: Session) -> list[Turn]:
    """Every line of the session's file, in file order, which is the order answers arrived."""
    lookup = _questions(session.questions)
    return [_turn(i, record, lookup, session.settings) for i, (_, record) in enumerate(_lines(session.path))]


@lru_cache(maxsize=64)
def _offsets(path: Path, stamp: str) -> tuple[int, ...]:
    """Where each turn's line starts in the file. Lines that hold no record are left out,
    so positions here number turns the way load_turns does."""
    out, position = [], 0
    with path.open("rb") as handle:
        for raw in handle:
            if _record(raw) is not None:
                out.append(position)
            position += len(raw)
    return tuple(out)


def read_page(session: Session, start: int, count: int) -> list[tuple[Turn, dict]]:
    """Turns start to start + count, each with its untouched line. Callers redact before showing.

    The file is indexed once, so a page late in a long session costs the same as the first.
    """
    offsets = _offsets(session.path, _stamp(session.path))
    lookup = _questions(session.questions)
    out, start = [], max(0, start)
    with session.path.open("rb") as handle:
        for index in range(start, min(len(offsets), start + count)):
            handle.seek(offsets[index])
            record = _record(handle.readline())
            if record is not None:
                out.append((_turn(index, record, lookup, session.settings), record))
    return out


def read_raw(session: Session, start: int, count: int) -> list[dict]:
    """The untouched lines for turns start to start + count. Callers redact before showing."""
    return [record for _, record in read_page(session, start, count)]
