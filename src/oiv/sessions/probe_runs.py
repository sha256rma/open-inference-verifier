"""Reads probe-run files, one JSON object per line and one file per session.

The line format is described in spec/probe-runs.md. Files are read where they are and
never copied.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from oiv.config import Source
from oiv.redact import redact

BUCKETS = 96
SAMPLES = 6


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
    """One run file, summarised. Turns are loaded on demand with load_turns."""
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
    samples: list[dict] = field(default_factory=list)

    @property
    def provider(self) -> str | None:
        """The provider most answers reported."""
        return max(self.providers, key=self.providers.get) if self.providers else None


@lru_cache(maxsize=16)
def _questions(path: Path | None) -> dict[str, tuple[str, dict]]:
    """Question id to (text, request settings), from a question file."""
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for spec in data.get("tests", {}).values():
        settings = {k: spec[k] for k in ("temperature", "max_tokens") if k in spec}
        for q in spec.get("questions", []):
            out[q["id"]] = (q.get("text"), settings)
    return out


@lru_cache(maxsize=16)
def _routes(path: Path | None) -> dict[str, dict]:
    """File stem to route details. A stem is the route key with ':' as '_' and '/' as '-'."""
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {key.replace(":", "_").replace("/", "-"): {"key": key, **value} for key, value in data.items()}


def _records(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            try:
                record = json.loads(raw)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def _summarise(session: Session) -> None:
    lookup = _questions(session.questions)
    stamps: list[tuple[float, bool]] = []
    providers, models, tests, statuses = Counter(), Counter(), Counter(), Counter()
    reasoning = 0
    answered: list[tuple[str, str]] = []
    for record in _records(session.path):
        session.turns += 1
        ok = record.get("status") == 200
        statuses[str(record.get("status"))] += 1
        if record.get("ts") is not None:
            stamps.append((float(record["ts"]), ok))
        if not ok:
            session.failed += 1
            continue
        session.ok += 1
        providers[record.get("prov")] += 1
        models[record.get("model")] += 1
        tests[record.get("t")] += 1
        session.prompt_tokens += record.get("pt") or 0
        session.completion_tokens += record.get("ct") or 0
        reasoning += 1 if (record.get("rt") or 0) > 0 else 0
        if record.get("lp"):
            session.with_probabilities += 1
        if "msat" in record:
            session.cost += record.get("msat") or 0.0
            session.cost_unit = "msat"
        elif "cost" in record:
            session.cost += record.get("cost") or 0.0
            session.cost_unit = session.cost_unit or "usd"
        if (record.get("a") or "").strip():
            answered.append((record.get("q"), record["a"]))
    session.providers = {k: v for k, v in providers.items() if k}
    session.models = {k: v for k, v in models.items() if k}
    session.tests = {k: v for k, v in tests.items() if k}
    session.statuses = dict(statuses)
    session.reasoning = session.ok > 0 and reasoning > session.ok / 2
    if not session.claimed_model and session.models:
        session.claimed_model = max(session.models, key=session.models.get)
    session.activity, session.failures = [0] * BUCKETS, [0] * BUCKETS
    if stamps:
        session.started, session.ended = min(t for t, _ in stamps), max(t for t, _ in stamps)
        span = (session.ended - session.started) or 1.0
        for t, ok in stamps:
            bucket = min(BUCKETS - 1, int((t - session.started) / span * BUCKETS))
            (session.activity if ok else session.failures)[bucket] += 1
    step = max(1, len(answered) // SAMPLES)
    for q, answer in answered[::step][:SAMPLES]:
        # A summary is kept in the cache, so its samples are masked here and no secret is written there.
        session.samples.append(redact({"question": q, "prompt": lookup.get(q, (None, {}))[0], "answer": answer}))


SUMMARY = "2"


def _stamp(path: Path | None) -> str:
    try:
        status = Path(path).stat()
        return f"{status.st_size}:{status.st_mtime_ns}"
    except (OSError, TypeError):
        return "absent"


def _pack(session: Session) -> dict:
    data = dataclasses.asdict(session)
    data["path"], data["questions"] = str(session.path), str(session.questions) if session.questions else None
    return data


def _unpack(data: dict) -> Session:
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
            store.drop("replay", _id(source, path.relative_to(source.runs)))


def discover(source: Source, store=None) -> list[Session]:
    """Every run file under the source's folder, nested one level by tag or flat.

    Reading a file to summarise it takes time, so a store can be passed to remember
    summaries until the file or the source's settings change. What the store kept for a
    file that has since been removed is dropped. A folder that is away as a whole, such as
    an unplugged disk, drops nothing.
    """
    routes = _routes(source.routes)
    sessions = []
    if not source.runs.is_dir():
        return sessions
    setup = json.dumps([SUMMARY, str(source.questions), _stamp(source.questions), _stamp(source.routes), source.model,
                        source.via, source.settings], sort_keys=True)
    paths = sorted(list(source.runs.glob("*/*.jsonl")) + list(source.runs.glob("*.jsonl")))
    if store:
        _forget(source, store, {str(path) for path in paths})
    for path in paths:
        relative = path.relative_to(source.runs)
        fingerprint = f"{_stamp(path)}:{setup}"
        kept = store.get("summary", str(path), fingerprint) if store else None
        if kept:
            sessions.append(_unpack(kept))
            continue
        tag = relative.parts[0] if len(relative.parts) > 1 else None
        session = Session(
            id=_id(source, relative),
            source=source.name, path=path, tag=tag, route=path.stem, route_info=routes.get(path.stem),
            claimed_model=source.model, via=source.via, questions=source.questions, settings=dict(source.settings),
        )
        _summarise(session)
        sessions.append(session)
        if store:
            store.put("summary", str(path), fingerprint, _pack(session))
    return sessions


def _turn(index: int, record: dict, lookup: dict, overrides: dict) -> Turn:
    q, test = record.get("q"), record.get("t")
    text, settings = lookup.get(q, (None, {}))
    settings = dict(overrides.get(test) or settings)
    status = record.get("status") or 0
    if status != 200:
        return Turn(index=index, ts=record.get("ts"), test=test, question=q, prompt=text, settings=settings,
                    status=status, ok=False, seconds=record.get("s"), error=record.get("err"))
    lp = record.get("lp") or []
    first = {token: value for token, value in lp[0][2]} if lp and len(lp[0]) > 2 else None
    return Turn(
        index=index, ts=record.get("ts"), test=test, question=q, prompt=text, settings=settings, status=200, ok=True,
        answer=record.get("a") or "", reasoning=record.get("r"), finish=record.get("fin"),
        prompt_tokens=record.get("pt"), completion_tokens=record.get("ct"), reasoning_tokens=record.get("rt"),
        cost=record.get("msat", record.get("cost")), seconds=record.get("s"), model=record.get("model"),
        provider=record.get("prov"), fingerprint=record.get("fp"), response_id=record.get("id"),
        first_token=first, logprob_tokens=len(lp),
    )


def load_turns(session: Session) -> list[Turn]:
    """Every line of the session's file, in file order, which is the order answers arrived."""
    lookup = _questions(session.questions)
    return [_turn(i, record, lookup, session.settings) for i, record in enumerate(_records(session.path))]


@lru_cache(maxsize=64)
def _offsets(path: Path, stamp: str) -> tuple[int, ...]:
    """Where each turn's line starts in the file. Lines that hold no record are left out,
    so positions here number turns the way load_turns does."""
    out, position = [], 0
    with path.open("rb") as handle:
        for raw in handle:
            try:
                if isinstance(json.loads(raw), dict):
                    out.append(position)
            except ValueError:
                pass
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
            record = json.loads(handle.readline())
            out.append((_turn(index, record, lookup, session.settings), record))
    return out


def read_raw(session: Session, start: int, count: int) -> list[dict]:
    """The untouched lines for turns start to start + count. Callers redact before showing."""
    return [record for _, record in read_page(session, start, count)]
