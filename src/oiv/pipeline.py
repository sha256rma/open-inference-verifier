"""Brings sessions, references, rules and readings together.

A workspace finds every past session, pairs it with the reference for its model, replays
it through the rules, and weighs each reading against the other sessions scored the same
way. Replays are cached, so only new or changed sessions are replayed again.
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from oiv.config import Config, ReferenceConfig, default_path, load_config
from oiv.mechanisms.base import NOT_ENOUGH
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.naming import Masker, titles
from oiv.references import folder, probe_runs as reference_runs
from oiv.references.model import Reference
from oiv.rules.engine import replay
from oiv.rules.model import RuleSet, load_rules, parse_rules
from oiv.score.calibrate import Seen, weigh
from oiv.score.decibans import combine
from oiv.score.wording import Verdict, verdict
from oiv.sessions.probe_runs import Session, discover, load_turns
from oiv.store import Store

ENGINE = "2"
EVIDENCE = "the session's answers"
BUILDERS = {"token-count": TokenCount, "first-token": FirstToken, "text-audit": TextAudit}


def _stamp(path) -> str:
    try:
        status = Path(path).stat()
        return f"{status.st_size}:{status.st_mtime_ns}"
    except (OSError, TypeError):
        return "absent"


def _model(name: str | None) -> str:
    return (name or "").split("/")[-1].strip().lower()


@dataclass(frozen=True)
class ReferenceInfo:
    """What the rest of the program needs to know about a reference without holding its answers."""
    id: str
    label: str
    kind: str
    model: str
    reasoning: bool
    same_service: tuple[str, ...]
    run_path: str | None
    honest_paths: tuple[str, ...]
    facts: dict
    tests: dict
    weights: str | None
    fingerprint: str


def load_reference(config: ReferenceConfig) -> Reference:
    if config.adapter == "probe-runs":
        return reference_runs.load(config)
    if config.adapter == "folder":
        return folder.load(config.path)
    raise ValueError(f"reference {config.id!r}: unknown adapter {config.adapter!r}. Adapters are folder and probe-runs")


def reference_fingerprint(config: ReferenceConfig) -> str:
    files = [config.reference_run, config.questions, *config.honest_runs]
    if config.path:
        files += sorted(Path(config.path).rglob("*.json*"))
    return json.dumps([ENGINE, config.id, config.label, config.kind, config.model, config.adapter, config.seed,
                       config.seeds, config.same_service, [[str(f), _stamp(f)] for f in files if f]], sort_keys=True)


def _info(config: ReferenceConfig, store: Store) -> ReferenceInfo:
    fingerprint = reference_fingerprint(config)
    kept = store.get("reference", config.id, fingerprint)
    if kept is None:
        reference = load_reference(config)
        kept = {
            "reasoning": reference.reasoning, "facts": reference.source, "tests": reference.tests,
            "run_path": str(reference.run.path) if reference.run.path else None,
            "honest_paths": [str(run.path) for run in reference.honest if run.path],
            "honest_answers": [len(run.answers) for run in reference.honest],
        }
        store.put("reference", config.id, fingerprint, kept)
    facts = dict(kept["facts"], honest_answers=kept.get("honest_answers", []))
    return ReferenceInfo(config.id, config.label, config.kind, config.model, bool(kept["reasoning"]),
                         tuple(config.same_service), kept["run_path"], tuple(kept["honest_paths"]), facts,
                         kept["tests"], config.weights, fingerprint)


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
    result = replay(load_turns(session), rules, mechanisms, exclude=session.path)
    firings = [
        {"rule": f.rule, "mechanism": f.mechanism, "turn_first": f.turn_first, "turn_last": f.turn_last,
         "count_first": f.count_first, "count_last": f.count_last, "ts_first": f.ts_first, "ts": f.ts, "times": f.times,
         "final": f.final,
         "outcome": f.reading.outcome, "value": f.reading.value, "unit": f.reading.unit, "mark": f.reading.mark,
         "answers": f.reading.answers, "detail": f.reading.detail}
        for f in result.firings
    ]
    return json.loads(json.dumps({"firings": firings, "skipped": result.skipped, "seconds": time.perf_counter() - started}))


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


@dataclass
class Outcome:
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
    strongest: Scored | None = None
    verdict: Verdict = Verdict("pending", "Not replayed yet")
    trail: list[dict] = field(default_factory=list)


class Workspace:
    def __init__(self, config: Config, config_path: Path):
        self.config, self.config_path = config, Path(config_path)
        self.store = Store(config.cache / "oiv.sqlite")
        self.rules: RuleSet = load_rules(config.rules)
        found = [s for source in config.sources for s in discover(source, self.store)]
        self.sessions = sorted(found, key=lambda s: (s.started is None, -(s.started or 0.0), s.id))
        self.references = [_info(r, self.store) for r in config.references]
        self.titles = titles(self.sessions, config.display)
        self.outcomes: dict[str, Outcome] = {}
        self.progress = {"state": "idle", "done": 0, "total": 0, "seconds": None}
        for session in self.sessions:
            self.outcomes[session.id] = self._pair(session)
        self.weigh()

    @classmethod
    def open(cls, config_path: Path | None = None) -> "Workspace":
        path = Path(config_path) if config_path else default_path()
        return cls(load_config(path), path)

    # pairing ----------------------------------------------------------------------------
    def _pair(self, session: Session) -> Outcome:
        reference = next((r for r in self.references
                          if _model(r.model) == _model(session.claimed_model) and r.reasoning == session.reasoning), None)
        if reference is None:
            return Outcome(session, None, "no-reference")
        if reference.run_path and Path(reference.run_path).resolve() == session.path.resolve():
            return Outcome(session, reference, "reference")
        outcome = Outcome(session, reference, "scored", same_service=session.provider in reference.same_service)
        outcome.fingerprint = f"{ENGINE}:{_stamp(session.path)}:{self.rules.digest}:{reference.fingerprint}"
        kept = self.store.get("replay", session.id, outcome.fingerprint)
        if kept is not None:
            self._take(outcome, kept)
        return outcome

    @staticmethod
    def _take(outcome: Outcome, kept: dict) -> None:
        outcome.firings = [Scored(**f) for f in kept["firings"]]
        outcome.skipped, outcome.seconds, outcome.replayed = kept["skipped"], kept["seconds"], True

    @property
    def pending(self) -> list[str]:
        return [i for i, o in self.outcomes.items() if o.role == "scored" and not o.replayed]

    # replaying --------------------------------------------------------------------------
    def run(self, workers: int | None = None, progress=None) -> float:
        """Replays every session that has no cached replay. Returns the seconds it took."""
        todo = sorted(self.pending, key=lambda i: -self.outcomes[i].session.turns)
        started = time.perf_counter()
        self.progress = {"state": "replaying", "done": 0, "total": len(todo), "seconds": None}
        jobs = {i: (str(self.config_path), self.outcomes[i].session, self.outcomes[i].reference.id,
                    self.outcomes[i].reference.fingerprint, self.rules.text) for i in todo}

        def finished(session_id: str, kept: dict) -> None:
            outcome = self.outcomes[session_id]
            self.store.put("replay", session_id, outcome.fingerprint, kept)
            self._take(outcome, kept)
            self.progress["done"] += 1
            if progress:
                progress(self.progress["done"], len(todo))

        if workers == 0 or len(todo) <= 1:
            for session_id, job in jobs.items():
                finished(session_id, replay_session(*job))
        else:
            count = workers or max(1, min(len(todo), (os.cpu_count() or 2) - 2, 10))
            with ProcessPoolExecutor(max_workers=count) as pool:
                futures = {pool.submit(replay_session, *job): session_id for session_id, job in jobs.items()}
                for future in as_completed(futures):
                    finished(futures[future], future.result())
        self.weigh()
        seconds = time.perf_counter() - started
        self.progress = {"state": "done", "done": len(todo), "total": len(todo), "seconds": seconds}
        return seconds

    # weighing ---------------------------------------------------------------------------
    def weigh(self) -> None:
        """Gives every reading its decibans, then every session its result."""
        every = {rule.name: rule.every for rule in self.rules.rules}
        groups: dict[str, list[Outcome]] = {}
        for outcome in self.outcomes.values():
            if outcome.role == "scored" and outcome.replayed:
                groups.setdefault(outcome.reference.id, []).append(outcome)
        for outcomes in groups.values():
            rows = {}
            for outcome in outcomes:
                for f in outcome.firings:
                    f.bucket = (f.count_last // every.get(f.rule, 1)) * every.get(f.rule, 1)
                    rows.setdefault(f.rule, {}).setdefault(outcome.session.id, []).append(f)
            by_id = {o.session.id: o for o in outcomes}
            pools: dict[tuple[str, int], list[Seen]] = {}

            def pool(rule: str, bucket: int) -> list[Seen]:
                if (rule, bucket) not in pools:
                    step, seen = every.get(rule, 1), []
                    for session_id, fired in rows[rule].items():
                        if fired[-1].bucket < bucket:
                            continue
                        in_force = [f for f in fired if (f.count_first // step) * step <= bucket]
                        if in_force:
                            o = by_id[session_id]
                            seen.append(Seen(session_id, o.session.route, o.same_service, in_force[-1].outcome))
                    pools[(rule, bucket)] = seen
                return pools[(rule, bucket)]

            for outcome in outcomes:
                for f in outcome.firings:
                    if f.outcome == NOT_ENOUGH:
                        f.db, f.same, f.other, f.p_same, f.p_other, f.note = 0.0, (0, 0), (0, 0), None, None, "nothing comparable yet"
                        continue
                    w = weigh(f.outcome, outcome.session.route, pool(f.rule, f.bucket), self.rules.cap)
                    f.db, f.same, f.other, f.p_same, f.p_other, f.note = w.db, w.same, w.other, w.p_same, w.p_other, w.note
        for outcome in self.outcomes.values():
            self._conclude(outcome)

    def _conclude(self, outcome: Outcome) -> None:
        if outcome.role != "scored":
            outcome.verdict = verdict(outcome.reference, None, self.rules.label_at, is_reference=outcome.role == "reference")
            return
        if not outcome.replayed:
            outcome.verdict, outcome.db, outcome.strongest, outcome.trail = Verdict("pending", "Not replayed yet"), None, None, []
            return
        latest: dict[str, Scored] = {}
        trail: list[dict] = []
        for f in sorted(outcome.firings, key=lambda f: f.turn_first):
            latest[f.rule] = f
            lead = max(latest.values(), key=lambda g: abs(g.db))
            step = {"turn": f.turn_first, "ts": f.ts_first, "db": lead.db, "rule": lead.rule,
                    "kind": verdict(outcome.reference, lead.db, self.rules.label_at).kind}
            if not trail or (trail[-1]["db"], trail[-1]["kind"]) != (step["db"], step["kind"]):
                trail.append(step)
        outcome.trail = trail
        if latest:
            outcome.db = combine((EVIDENCE, f.db) for f in latest.values())
            outcome.strongest = max(latest.values(), key=lambda g: abs(g.db))
        else:
            outcome.db, outcome.strongest = None, None
        outcome.verdict = verdict(outcome.reference, outcome.db, self.rules.label_at)

    # naming -----------------------------------------------------------------------------
    def masker(self) -> Masker:
        identifiers: dict[str, list[str]] = {}
        for s in self.sessions:
            known = [s.route, s.path.stem, *s.providers]
            known += [p.split(":", 1)[1] for p in s.providers if ":" in p]
            info = s.route_info or {}
            known += [str(info[k]) for k in ("key", "node", "upstream", "endpoint", "model_path") if info.get(k)]
            identifiers[s.id] = [k for k in known if k and len(k) > 2]
        return Masker([title for title, _ in self.titles.values()], identifiers)
