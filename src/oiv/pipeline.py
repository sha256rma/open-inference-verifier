"""Brings sessions, references, rules and readings together.

A workspace reads every past session a config names, for the studio and for the commands. The
replay command measures a session by replaying it through the rules, and each reading is
weighed against the other sessions scored on the same reference. Replays are cached, so
only new or changed sessions are replayed again.
"""
from __future__ import annotations

import json
import multiprocessing
import os
import signal
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from oiv.config import Config, ConfigError, ReferenceConfig, default_path, load_config
from oiv.mechanisms.base import NOT_ENOUGH
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.naming import titles
from oiv.redact import redact
from oiv.references import folder, probe_runs as reference_runs
from oiv.references.model import Reference
from oiv.rules.engine import replay
from oiv.rules.model import RuleSet, load_rules, parse_rules
from oiv.score.calibrate import Track, weigh_rule
from oiv.score.decibans import FEW, NOBODY
from oiv.score.result import running
from oiv.score.wording import Verdict, verdict
from oiv.sessions import opencode, probe_runs, proofs
from oiv.sessions.probe_runs import Session, load_turns
from oiv.store import Store

ENGINE = "3"
BUILDERS = {"token-count": TokenCount, "first-token": FirstToken, "text-audit": TextAudit}


def _stamp(path) -> str:
    try:
        status = Path(path).stat()
        return f"{status.st_size}:{status.st_mtime_ns}"
    except (OSError, TypeError):
        return "absent"


def unpicked(name: str) -> str:
    """A model's name without an ending that only says how the router picks a host. What is left names the same model."""
    return next((name.strip()[:-len(end)] for end in (":nitro", ":floor", ":exacto") if name.strip().lower().endswith(end)), name.strip())


def _model(name: str | None) -> str:
    return unpicked((name or "").split("/")[-1]).lower()


@dataclass(frozen=True)
class ReferenceInfo:
    """What the rest of the program needs to know about a reference without holding its answers."""
    id: str
    label: str
    kind: str
    model: str
    reasoning: bool
    same_service: tuple[str, ...]
    run_digest: str
    honest_digests: tuple[str, ...]
    facts: dict
    tests: dict
    weights: str | None
    fingerprint: str
    usable: dict  # by a mechanism's name, True when the reference holds something it can compare with
    questions: tuple[str, ...] = ()  # the ids of the questions it holds answers to
    honest_each: dict = field(default_factory=dict)  # by question, how many answers its honest runs hold together
    spread: dict = field(default_factory=dict)  # by question, how much its answers differ among themselves, from 0 to 1
    held_each: dict = field(default_factory=dict)  # by question, how many answers its own run holds


def _fits(reference: ReferenceInfo, session: Session) -> bool:
    """A reference is for sessions with its model in its reasoning mode."""
    return _model(reference.model) == _model(session.claimed_model) and reference.reasoning == session.reasoning


def usable(reference: Reference) -> dict[str, bool]:
    """Which mechanisms the reference holds something for."""
    return {name: builder.can_use(reference) for name, builder in BUILDERS.items()}


def load_reference(config: ReferenceConfig) -> Reference:
    """The reference a config entry describes.

    Whatever keeps it from being loaded is refused in one line that names the reference and
    the place its files were expected, and says what to do next where that is known. Every
    command and every worker process loads a reference through here, so they all say the same.
    """
    from oiv.sessions.probe_runs import reason

    try:
        if config.adapter == "probe-runs":
            return reference_runs.load(config)
        if config.adapter == "folder":
            if config.path is None or not Path(config.path).is_dir():
                raise reference_runs.Unloadable(f"reference {config.id!r}: the folder {config.path} does not exist. "
                                                "Fetch it again with oiv fetch, or fix the path in the config")
            return folder.load(config.path)
    except ConfigError:
        raise  # it already says which reference it is and what is wrong with it
    except Exception as error:
        where = config.path if config.adapter == "folder" else config.reference_run
        words = " ".join(str(error).split())
        if type(error) is ValueError and words:  # a loader's own refusal, which is worded for a reader and names the file inside the folder
            raise reference_runs.Unloadable(f"reference {config.id!r}, kept in {where}: {words}") from None
        raise reference_runs.Unloadable(f"reference {config.id!r} could not be loaded from {where} ({reason(error)})") from None
    raise ValueError(f"reference {config.id!r}: unknown adapter {config.adapter!r}. Adapters are folder and probe-runs")


def reference_fingerprint(config: ReferenceConfig) -> str:
    files = [config.reference_run, config.questions, *config.honest_runs]
    if config.path:
        files += sorted(Path(config.path).rglob("*.json*"))
    return json.dumps([ENGINE, config.id, config.label, config.kind, config.model, config.adapter, config.seed,
                       config.seeds, config.same_service, [[str(f), _stamp(f)] for f in files if f]], sort_keys=True)


def _held_to_its_folder(config: ReferenceConfig, folder_says: dict) -> tuple:
    """What a reference kept as a folder is, with the config entry held to the folder's own file.

    The folder says what the answers are: their kind, the weights they ran on and their
    model. A config entry that says otherwise is refused, because the words a result may
    use follow from the kind. The label and the list of provider names are the user's to
    set, and come from the folder when the entry leaves them out.
    """
    said = {"kind": config.kind, "weights": config.weights, "model": config.model}
    for setting in ("kind", "weights", "model"):
        ours, theirs = said[setting], folder_says[setting]
        same = _model(ours) == _model(theirs) if setting == "model" else ours == theirs
        if setting in config.stated and not same:
            raise ConfigError(
                f"reference {config.id!r}: the config gives {setting} as {ours!r} and the reference in "
                f"{config.path} gives it as {theirs!r}. The folder says what its responses are, so take "
                f"{setting} out of the config entry or make it match")
    label = config.label if "label" in config.stated else folder_says["label"]
    same_service = config.same_service if "same_service" in config.stated else folder_says["same_service"]
    return label, folder_says["kind"], folder_says["weights"], tuple(same_service)


def _info(config: ReferenceConfig, store: Store) -> ReferenceInfo:
    fingerprint = reference_fingerprint(config)
    kept = store.get("reference", config.id, fingerprint)
    if kept is None or not {"run_digest", "usable", "questions", "honest_each", "spread", "held_each"} <= set(kept):
        reference = load_reference(config)
        texts, honest = reference.run.texts(), Counter(answer.question for run in reference.honest for answer in run.answers)
        kept = {
            "reasoning": reference.reasoning, "facts": reference.source, "tests": reference.tests,
            "run_digest": reference.run.digest, "honest_digests": [run.digest for run in reference.honest],
            "honest_answers": [len(run.answers) for run in reference.honest],
            "label": reference.label, "kind": reference.kind, "model": reference.model,
            "weights": reference.weights, "same_service": list(reference.same_service), "usable": usable(reference),
            "questions": list(texts), "honest_each": {q: honest[q] for q in texts}, "held_each": {q: len(answers) for q, answers in texts.items()},
            "spread": {q: round(len({a[:50] for a in answers}) / len(answers), 3) for q, answers in texts.items()},
        }
        store.put("reference", config.id, fingerprint, kept)
    facts = dict(kept["facts"], honest_answers=kept.get("honest_answers", []))
    label, kind, weights, same_service = config.label, config.kind, config.weights, tuple(config.same_service)
    if config.adapter == "folder":
        label, kind, weights, same_service = _held_to_its_folder(config, kept)
    return ReferenceInfo(config.id, redact(label), kind, config.model, bool(kept["reasoning"]), same_service,
                         kept["run_digest"], tuple(kept["honest_digests"]), facts, kept["tests"], weights, fingerprint, kept["usable"],
                         tuple(kept["questions"]), kept["honest_each"], kept["spread"], kept["held_each"])


# replaying one session, in this process or a worker -------------------------------------
_BENCH: dict[tuple, dict] = {}


def _mechanism(config_path: str, reference_id: str, fingerprint: str, name: str):
    """Mechanisms hold a loaded reference, so each process builds them once."""
    bench = _BENCH.setdefault((config_path, reference_id, fingerprint), {})
    if "reference" not in bench:
        config = load_config(Path(config_path))
        bench["reference"] = load_reference(next(r for r in config.references if r.id == reference_id))
    if name not in bench:
        bench[name] = BUILDERS[name](bench["reference"])
    return bench[name]


def replay_session(config_path: str, session: Session, reference_id: str, fingerprint: str, rules_text: str) -> dict:
    started = time.perf_counter()
    rules = parse_rules(rules_text)
    mechanisms = {name: _mechanism(config_path, reference_id, fingerprint, name) for name in {r.mechanism for r in rules.rules}}
    result = replay(load_turns(session), rules, mechanisms, exclude=session.digest or None)
    firings = [
        {"rule": f.rule, "mechanism": f.mechanism, "turn_first": f.turn_first, "turn_last": f.turn_last,
         "count_first": f.count_first, "count_last": f.count_last, "ts_first": f.ts_first, "ts": f.ts, "times": f.times,
         "final": f.final,
         "outcome": f.reading.outcome, "value": f.reading.value, "unit": f.reading.unit, "mark": f.reading.mark,
         "answers": f.reading.answers, "detail": f.reading.detail}
        for f in result.firings
    ]
    return json.loads(json.dumps({"firings": firings, "skipped": result.skipped, "seconds": time.perf_counter() - started}))


def _worker() -> None:
    """Sets a worker process up to end when the work does, however that ends.

    A terminal sends Ctrl-C to every process of the command. A worker takes it the plain way
    and ends without a word. A program that is ended from outside cannot end its workers, so
    each one waits on it and goes when it is gone.
    """
    def follow() -> None:
        multiprocessing.parent_process().join()
        os._exit(1)

    signal.signal(signal.SIGINT, signal.SIG_DFL)
    threading.Thread(target=follow, name="oiv-follow", daemon=True).start()


# results --------------------------------------------------------------------------------
@dataclass
class Scored:
    """A reading with its weight in decibans and the counts the weight came from."""
    rule: str
    mechanism: str
    turn_first: int
    turn_last: int
    count_first: int
    count_last: int
    ts_first: float | None
    ts: float | None
    times: int
    final: bool
    outcome: str
    value: float | None
    unit: str
    mark: float | None
    answers: int
    detail: dict
    bucket: int = 0
    db: float = 0.0
    same: tuple[int, int] = (0, 0)
    other: tuple[int, int] = (0, 0)
    p_same: float | None = None
    p_other: float | None = None
    note: str = ""
    steps: list = field(default_factory=list)


@dataclass
class Outcome:
    """A session, the reference it is held against and what came of it.

    `role` is "scored" for a session that can be measured, "reference" for the reference's
    own run, "no-reference", and "unreadable" for a session whose file cannot be read.
    """
    session: Session
    reference: ReferenceInfo | None
    role: str
    same_service: bool = False
    replayed: bool = False
    fingerprint: str = ""
    firings: list[Scored] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    seconds: float | None = None
    db: float | None = None
    lead: Scored | None = None
    verdict: Verdict = Verdict("pending", "Not verified yet")
    trail: list[dict] = field(default_factory=list)


class Pool:
    """Sessions replayed through the same rules and weighed against each other."""

    def __init__(self, config_path: Path, store: Store, rules: RuleSet):
        self.config_path, self.store, self.rules = Path(config_path), store, rules
        self.outcomes: dict[str, Outcome] = {}
        self.progress = {"state": "idle", "done": 0, "total": 0, "seconds": None}

    def pair(self, session: Session, reference: ReferenceInfo | None) -> Outcome:
        """What a session is to the reference for its model, before anything is measured."""
        if session.error:
            # A file that could not be read is paired with nothing, so it is never replayed and weighs on no other session.
            return Outcome(session, None, "unreadable")
        if session.kind != "probe-run":  # it holds no answers to a reference's questions
            return Outcome(session, None, "no-reference")
        if reference is None:
            return Outcome(session, None, "no-reference")
        if session.ok and session.digest == reference.run_digest:  # the same answers in the same order, wherever the file sits
            return Outcome(session, reference, "reference")
        return Outcome(session, reference, "scored", same_service=session.provider in reference.same_service,
                       fingerprint=f"{ENGINE}:{_stamp(session.path)}:{self.rules.digest}:{reference.fingerprint}")

    def add(self, session: Session, reference: ReferenceInfo | None) -> None:
        """Takes a session in, with its replay when the cache holds one."""
        outcome = self.outcomes[session.id] = self.pair(session, reference)
        kept = self.store.get("replay", session.id, outcome.fingerprint) if outcome.role == "scored" else None
        if kept is not None:
            self._take(outcome, kept)

    @staticmethod
    def _take(outcome: Outcome, kept: dict) -> None:
        # Counts are pairs, and the cache gives a pair back as a list.
        outcome.firings = [Scored(**{name: tuple(value) if name in ("same", "other") else value for name, value in f.items()})
                           for f in kept["firings"]]
        outcome.skipped, outcome.seconds, outcome.replayed = kept["skipped"], kept["seconds"], True

    @property
    def pending(self) -> list[str]:
        return [i for i, o in self.outcomes.items() if o.role == "scored" and not o.replayed]

    # replaying --------------------------------------------------------------------------
    def run(self, workers: int | None = None, progress=None) -> float:
        """Replays every session that has no cached replay. Returns the seconds it took.

        A session whose replay fails is marked as a file that could not be read, with what
        went wrong, and the others finish. A failure that is not about one session ends the
        run: a reference that no longer loads, the cache, or worker processes that are gone.
        When the run ends early, by Ctrl-C or by such a failure, the workers are ended at once
        and every replay that was done by then stays in the cache.
        """
        from concurrent.futures.process import BrokenProcessPool

        from oiv.sessions.probe_runs import reason

        todo = sorted(self.pending, key=lambda i: -self.outcomes[i].session.turns)
        started = time.perf_counter()
        self.progress = {"state": "replaying", "done": 0, "total": len(todo), "seconds": None}
        jobs = {i: (str(self.config_path), self.outcomes[i].session, self.outcomes[i].reference.id,
                    self.outcomes[i].reference.fingerprint, self.rules.text) for i in todo}

        def counted() -> None:
            self.progress["done"] += 1
            if progress:
                progress(self.progress["done"], len(todo))

        def finished(session_id: str, kept: dict) -> None:
            outcome = self.outcomes[session_id]
            self.store.put("replay", session_id, outcome.fingerprint, kept)
            self._take(outcome, kept)
            counted()

        def failed(session_id: str, error: Exception) -> None:
            if isinstance(error, (ConfigError, BrokenProcessPool)):
                raise error  # not about this session
            outcome = self.outcomes[session_id]
            session = outcome.session
            where = f"{session.tag}/{session.path.name}" if session.tag else session.path.name
            # Nothing is kept for it, so the next start tries it again.
            session.error = redact(f"{where}: the replay stopped ({reason(error)})")
            outcome.role, outcome.reference = "unreadable", None
            counted()

        if workers == 0 or len(todo) <= 1:
            for session_id, job in jobs.items():
                try:
                    kept = replay_session(*job)
                except Exception as error:
                    failed(session_id, error)
                else:
                    finished(session_id, kept)
        else:
            count = workers or max(1, min(len(todo), (os.cpu_count() or 2) - 2, 10))
            pool = ProcessPoolExecutor(max_workers=count, initializer=_worker)
            try:
                futures = {pool.submit(replay_session, *job): session_id for session_id, job in jobs.items()}
                for future in as_completed(futures):
                    try:
                        kept = future.result()
                    except Exception as error:
                        failed(futures[future], error)
                    else:
                        finished(futures[future], kept)
            except BaseException:
                # The run ends early. Nothing waits for the sessions still queued, and no worker is left behind.
                left = list((getattr(pool, "_processes", None) or {}).values())
                pool.shutdown(wait=False, cancel_futures=True)
                for process in left:
                    process.terminate()
                raise
            pool.shutdown()
        self.weigh()
        seconds = time.perf_counter() - started
        self.progress = {"state": "done", "done": len(todo), "total": len(todo), "seconds": seconds}
        return seconds

    # weighing ---------------------------------------------------------------------------
    def weigh(self) -> None:
        """Gives every reading its decibans, then every session its result."""
        every = {rule.name: rule.every for rule in self.rules.rules}
        tracks: dict[tuple[str, str], list[Track]] = {}
        for outcome in self.outcomes.values():
            if outcome.role == "scored" and outcome.replayed:
                fired: dict[str, list[Scored]] = {}
                for f in outcome.firings:
                    fired.setdefault(f.rule, []).append(f)
                for rule, readings in fired.items():
                    tracks.setdefault((outcome.reference.id, rule), []).append(
                        Track(outcome.session.id, outcome.session.route, outcome.same_service, readings))
        for (_, rule), sessions in tracks.items():
            weigh_rule(sessions, every.get(rule, 1), self.rules.cap)
        for outcome in self.outcomes.values():
            self._conclude(outcome)

    def _conclude(self, outcome: Outcome) -> None:
        if outcome.role == "unreadable":
            outcome.verdict, outcome.db, outcome.lead, outcome.trail = Verdict("unreadable", "This file could not be read"), None, None, []
            return
        if outcome.role != "scored":
            outcome.verdict = verdict(outcome.reference, None, self.rules.label_at, is_reference=outcome.role == "reference")
            return
        if not outcome.replayed:
            return
        # The result is the leading one of the rules' latest readings, see spec/reading.md.
        outcome.trail, outcome.lead = running(sorted(outcome.firings, key=lambda f: f.turn_first), self.rules.label_at)
        outcome.db = outcome.lead.db if outcome.lead else None
        compared = [f for f in {f.rule: f for f in outcome.firings}.values() if f.outcome != NOT_ENOUGH]
        alone = bool(compared) and all(f.note in (NOBODY, FEW) for f in compared)
        outcome.verdict = verdict(outcome.reference, outcome.db, self.rules.label_at, alone=alone)


# What reads a source's sessions, by the adapter its entry in the config names.
READERS = {"probe-runs": probe_runs.discover, "opencode": opencode.discover, "proofs": proofs.discover}


class Workspace(Pool):
    """Every past session a config names, read and given a title.

    Reading pairs no session with a reference and measures nothing. A command that works on
    every session at once asks for that with `open` and `run`. The studio has one session
    verified at a time, which `verifying.py` does.
    """

    def __init__(self, config: Config, config_path: Path):
        super().__init__(config_path, Store(config.cache / "oiv.sqlite"), load_rules(config.rules))
        self.config = config
        found = [s for source in config.sources for s in READERS[source.adapter](source, self.store)]
        self.sessions = sorted(found, key=lambda s: (s.started is None, -(s.started or 0.0), s.id))
        self.titles = titles(self.sessions, config.display)
        self.references: list[ReferenceInfo] = []
        self._by_id = {session.id: session for session in self.sessions}

    @classmethod
    def open(cls, config_path: Path | None = None) -> "Workspace":
        """Reads the sessions, loads every reference, and pairs each session with the first reference that is for it."""
        path = Path(config_path) if config_path else default_path()
        workspace = cls(load_config(path), path)
        workspace.references = [_info(entry, workspace.store) for entry in workspace.config.references]
        for session in workspace.sessions:
            workspace.add(session, next((r for r in workspace.references if _fits(r, session)), None))
        workspace.weigh()
        return workspace

    def session(self, session_id: str) -> Session | None:
        return self._by_id.get(session_id)
