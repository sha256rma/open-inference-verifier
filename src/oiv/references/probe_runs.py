"""Builds a reference from probe-run files read in place, with no copy made.

Every session is held against a reference, so nothing in one is guessed at. A file that is
missing, or a line that holds something the format does not allow, is refused in words that
name the reference, the file and the line.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from oiv.config import ConfigError, ReferenceConfig
from oiv.references.model import STATISTIC_KEYS, Answer, Reference, Run
from oiv.sessions.probe_runs import each_line, reason

# Which statistics score which test, as the audit's criterion note fixed them.
DEFAULT_STATISTICS = {
    "t1": ["one-word"],
    "t2": ["hamming-50"],
    "t3": ["hamming-50", "first-word"],
    "t4": ["hamming-full"],
}


class Unloadable(ConfigError):
    """A reference, or one of the files it is read from, that cannot be taken as it stands."""


def read_answers(path: Path) -> tuple[list[Answer], dict]:
    """The answered lines of a probe-run file, and facts counted from them.

    Each line is read the way a session's line is read, so a file gives the same answers
    here and there. A line that holds something the format does not allow is refused.
    """
    answers, hosts, models = [], Counter(), Counter()
    stamps, reasoning, cost = [], 0, 0.0
    try:
        for number, record, turn, problem in each_line(Path(path)):
            if problem is None and turn.ok and turn.question is None:
                problem = "the answer has no q, so nothing says which question it answers"
            if problem:
                raise Unloadable(f"{path}, line {number}: {problem}")
            if not turn.ok:
                continue
            answers.append(Answer(turn.question, turn.answer, turn.prompt_tokens, turn.first_token))
            hosts[turn.provider] += 1
            models[turn.model] += 1
            reasoning += 1 if (turn.reasoning_tokens or 0) > 0 else 0
            cost += (turn.cost or 0.0) if "msat" in record else 0.0
            if turn.ts is not None:
                stamps.append(float(turn.ts))
    except OSError as error:
        raise Unloadable(f"{path} could not be read ({reason(error)})") from None
    facts = {
        "answers": len(answers),
        "host": hosts.most_common(1)[0][0] if hosts else None,
        "model_reported": models.most_common(1)[0][0] if models else None,
        "first": min(stamps) if stamps else None, "last": max(stamps) if stamps else None,
        "msat": cost, "reasoning_share": reasoning / len(answers) if answers else 0.0,
    }
    return answers, facts


def _name(path: Path) -> str:
    return f"{path.parent.name}/{path.stem}"


def load(config: ReferenceConfig) -> Reference:
    """The reference a config entry describes. What keeps it from being read is refused in
    words that name the reference and the file."""
    try:
        return _load(config)
    except Unloadable as error:
        raise Unloadable(f"reference {config.id!r}: {error}") from None


def _declared(path: Path) -> dict:
    """The tests a question file declares."""
    try:
        declared = json.loads(Path(path).read_text(encoding="utf-8")).get("tests", {})
        return {test: dict(spec) for test, spec in declared.items()}
    except Exception as error:
        raise Unloadable(f"the question file {path} could not be read ({reason(error)})") from None


def _statistics(test: str, named, path: Path) -> list[str]:
    """The statistics a question file names for a test, or the usual ones where it names none."""
    if named and not (isinstance(named, list) and all(isinstance(one, str) and one in STATISTIC_KEYS for one in named)):
        raise Unloadable(f"the question file {path} names statistics for the test {test!r} that are not known. The known ones are {', '.join(STATISTIC_KEYS)}")
    return list(named or DEFAULT_STATISTICS.get(test, []))


def _load(config: ReferenceConfig) -> Reference:
    if not config.reference_run:
        raise Unloadable("the config entry names no reference_run, the file that holds its answers")
    if not Path(config.reference_run).exists():
        raise Unloadable(f"the reference run {config.reference_run} does not exist. Put the file back, or fix reference_run in the config")
    for path in config.honest_runs:
        if not Path(path).exists():
            # An honest run left out in silence would change what a session is held against.
            raise Unloadable(f"the honest run {path} does not exist. Put the file back, or take it out of honest_runs in the config")
    if config.questions and not Path(config.questions).exists():
        # The question file says which statistics each test is measured by, so one left out in silence would change the readings.
        raise Unloadable(f"the question file {config.questions} does not exist. Put the file back, or fix questions in the config")
    answers, facts = read_answers(config.reference_run)
    asked = {a.question.split("-")[0] for a in answers if a.question}
    tests = {}
    if config.questions:
        declared = _declared(config.questions)
        for test, spec in declared.items():
            if test in asked:
                tests[test] = {
                    "temperature": spec.get("temperature"), "max_tokens": spec.get("max_tokens"),
                    "statistics": _statistics(test, spec.get("statistics"), config.questions),
                }
    for test in sorted(asked - set(tests)):
        tests[test] = {"temperature": None, "max_tokens": None, "statistics": list(DEFAULT_STATISTICS.get(test, []))}
    honest = [Run(_name(Path(p)), read_answers(p)[0], Path(p)) for p in config.honest_runs]
    return Reference(
        id=config.id, label=config.label, kind=config.kind, model=config.model, tests=tests,
        run=Run(_name(Path(config.reference_run)), answers, Path(config.reference_run)), honest=honest,
        same_service=list(config.same_service), seed=config.seed, reasoning=facts["reasoning_share"] > 0.5,
        source=facts, weights=config.weights, seeds=dict(config.seeds),
    )
