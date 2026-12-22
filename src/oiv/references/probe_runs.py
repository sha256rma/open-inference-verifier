"""Builds a reference from probe-run files read in place, with no copy made."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from oiv.config import ReferenceConfig
from oiv.references.model import Answer, Reference, Run

# Which statistics score which test, as the audit's criterion note fixed them.
DEFAULT_STATISTICS = {
    "t1": ["one-word"],
    "t2": ["hamming-50"],
    "t3": ["hamming-50", "first-word"],
    "t4": ["hamming-full"],
}


def read_answers(path: Path) -> tuple[list[Answer], dict]:
    """The answered lines of a probe-run file, and facts counted from them."""
    answers, hosts, models = [], Counter(), Counter()
    stamps, reasoning, cost = [], 0, 0.0
    with Path(path).open(encoding="utf-8") as handle:
        for raw in handle:
            try:
                r = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(r, dict) or r.get("status") != 200:
                continue
            lp = r.get("lp") or []
            first = {token: value for token, value in lp[0][2]} if lp and len(lp[0]) > 2 else None
            answers.append(Answer(r.get("q"), r.get("a") or "", r.get("pt"), first))
            hosts[r.get("prov")] += 1
            models[r.get("model")] += 1
            reasoning += 1 if (r.get("rt") or 0) > 0 else 0
            cost += r.get("msat") or 0.0
            if r.get("ts") is not None:
                stamps.append(float(r["ts"]))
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
    answers, facts = read_answers(config.reference_run)
    asked = {a.question.split("-")[0] for a in answers if a.question}
    tests = {}
    if config.questions and Path(config.questions).exists():
        declared = json.loads(Path(config.questions).read_text(encoding="utf-8")).get("tests", {})
        for test, spec in declared.items():
            if test in asked:
                tests[test] = {
                    "temperature": spec.get("temperature"), "max_tokens": spec.get("max_tokens"),
                    "statistics": list(spec.get("statistics") or DEFAULT_STATISTICS.get(test, [])),
                }
    for test in sorted(asked - set(tests)):
        tests[test] = {"temperature": None, "max_tokens": None, "statistics": list(DEFAULT_STATISTICS.get(test, []))}
    honest = [Run(_name(Path(p)), read_answers(p)[0], Path(p)) for p in config.honest_runs if Path(p).exists()]
    return Reference(
        id=config.id, label=config.label, kind=config.kind, model=config.model, tests=tests,
        run=Run(_name(Path(config.reference_run)), answers, Path(config.reference_run)), honest=honest,
        same_service=list(config.same_service), seed=config.seed, reasoning=facts["reasoning_share"] > 0.5,
        source=facts, weights=config.weights, seeds=dict(config.seeds),
    )
