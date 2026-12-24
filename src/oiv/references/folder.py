"""Reads and writes a reference kept as a folder. The format is described in spec/reference.md."""
from __future__ import annotations

import json
import math
from pathlib import Path

from oiv.references.model import KINDS, STATISTIC_KEYS, Answer, Reference, Run, change

FORMAT = "oiv-reference/1"


def _write_answers(path: Path, answers: list[Answer]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for a in answers:
            record = {"q": a.question, "a": a.text}
            if a.prompt_tokens is not None:
                record["pt"] = a.prompt_tokens
            if a.first_token is not None:
                record["first"] = a.first_token
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _found(value) -> str:
    """A value from a file, short and plain enough for one line of a refusal."""
    text = json.dumps(value, ensure_ascii=True)
    return text if len(text) <= 60 else text[:60] + "..."


def _whole(value) -> bool:
    return type(value) is int or (type(value) is float and value.is_integer())


def _number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _read_answers(path: Path, name: str) -> list[Answer]:
    """The answers of one file, each line held to the shapes spec/reference.md states."""
    out = []
    try:
        with path.open(encoding="utf-8") as handle:
            for number, raw in enumerate(handle, 1):
                if not raw.strip():
                    continue
                where = f"{name} line {number}"
                try:
                    r = json.loads(raw)
                except (ValueError, RecursionError):
                    raise ValueError(f"{where} is not JSON") from None
                if not isinstance(r, dict):
                    raise ValueError(f"{where} has to be a JSON object, found {_found(r)}")
                q, a, pt, first = r.get("q"), r.get("a"), r.get("pt"), r.get("first")
                if not isinstance(q, str):
                    raise ValueError(f"in {where}, q has to be text, " + (f"found {_found(q)}" if "q" in r else "and the line has none"))
                if a is not None and not isinstance(a, str):
                    raise ValueError(f"in {where}, a has to be text, found {_found(a)}")
                if pt is not None and not _whole(pt):
                    raise ValueError(f"in {where}, pt has to be a whole number, found {_found(pt)}")
                if first is not None and not isinstance(first, dict):
                    raise ValueError(f"in {where}, first has to be a table with a number for each token, found {_found(first)}")
                for token, value in (first or {}).items():
                    if not _number(value):
                        raise ValueError(f"in {where}, first.{_found(token)} has to be a number that is not NaN or Infinity, "
                                         f"found {_found(value)}")
                out.append(Answer(q, a or "", None if pt is None else int(pt), first))
    except UnicodeDecodeError:
        raise ValueError(f"{name} is not text in UTF-8") from None
    return out


def _manifest(path: Path) -> dict:
    """reference.json, held to the shapes spec/reference.md states. A refusal names the field."""
    def wrong(field: str, needs: str, value) -> ValueError:
        return ValueError(f"in reference.json, {field} has to be {needs}, found {_found(value)}")

    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("reference.json is not JSON in UTF-8") from None
    if not isinstance(manifest, dict):
        raise ValueError(f"reference.json has to hold a JSON object, found {_found(manifest)}")
    kind = manifest.get("kind")
    if kind not in KINDS:
        raise ValueError(f"reference kind must be one of {', '.join(KINDS)}, found {kind!r}")
    if kind == "own-gpu" and not manifest.get("weights"):
        raise ValueError("an own-gpu reference needs the hash of the weights it ran, as weights")
    for field in ("id", "model", "tests"):
        if field not in manifest:
            raise ValueError(f"reference.json has no {field}")
    for field in ("id", "model"):
        if not isinstance(manifest[field], str) or not manifest[field]:
            raise wrong(field, "text", manifest[field])
    if "label" in manifest and not isinstance(manifest["label"], str):
        raise wrong("label", "text", manifest["label"])
    if manifest.get("weights") is not None and not isinstance(manifest["weights"], str):
        raise wrong("weights", "text", manifest["weights"])
    if not _whole(manifest.get("seed", 0)):
        raise wrong("seed", "a whole number", manifest["seed"])
    seeds = manifest.get("seeds", {})
    if not isinstance(seeds, dict):
        raise wrong("seeds", "a table with a whole number for each mechanism", seeds)
    for mechanism, seed in seeds.items():
        if not _whole(seed):
            raise wrong(f"seeds.{mechanism}", "a whole number", seed)
    if type(manifest.get("reasoning", False)) is not bool:
        raise wrong("reasoning", "true or false", manifest["reasoning"])
    services = manifest.get("same_service", [])
    if not isinstance(services, list) or not all(isinstance(service, str) for service in services):
        raise wrong("same_service", "a list of text", services)
    if not isinstance(manifest.get("source", {}), dict):
        raise wrong("source", "a table", manifest["source"])
    tests = manifest["tests"]
    if not isinstance(tests, dict):
        raise wrong("tests", "a table with one table of settings for each test", tests)
    for test, settings in tests.items():
        if not isinstance(settings, dict):
            raise wrong(f"tests.{test}", "a table of settings", settings)
        for setting, value in settings.items():
            if setting == "statistics":
                if not isinstance(value, list):
                    raise wrong(f"tests.{test}.statistics", "a list of statistics", value)
                for statistic in value:
                    if not isinstance(statistic, str) or statistic not in STATISTIC_KEYS:
                        raise ValueError(f"in reference.json, tests.{test}.statistics names {_found(statistic)}, and the statistics "
                                         f"are {', '.join(STATISTIC_KEYS)}")
            elif value is not None and not _number(value):
                raise wrong(f"tests.{test}.{setting}", "a number", value)
    return manifest


def _write_runs(path: Path, runs: list[Run]) -> None:
    for run in runs:
        name = run.name.replace("/", "_").replace("\\", "_")
        _write_answers(path / f"{name}.jsonl", run.answers)


def _read_runs(path: Path) -> list[Run]:
    return [Run(f.stem, _read_answers(f, f"{path.name}/{f.name}"), f) for f in sorted(path.glob("*.jsonl"))]


def save(reference: Reference, path: Path) -> None:
    path = Path(path)
    for run in reference.altered:
        change(run)     # refused here, before anything is written, when its name says no kind
    (path / "honest").mkdir(parents=True, exist_ok=True)
    manifest = {
        "format": FORMAT, "id": reference.id, "label": reference.label, "kind": reference.kind,
        "model": reference.model, "weights": reference.weights, "seed": reference.seed, "seeds": reference.seeds,
        "reasoning": reference.reasoning, "same_service": reference.same_service,
        "source": reference.source, "tests": reference.tests,
    }
    (path / "reference.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    _write_answers(path / "answers.jsonl", reference.run.answers)
    _write_runs(path / "honest", reference.honest)
    if reference.altered:
        (path / "altered").mkdir(exist_ok=True)
        _write_runs(path / "altered", reference.altered)


def load(path: Path) -> Reference:
    """A reference from its folder. A file of another shape than spec/reference.md states is refused with a
    ValueError that names the file, the line and the field, so that it cannot break a replay later."""
    path = Path(path)
    manifest = _manifest(path / "reference.json")
    honest, altered = _read_runs(path / "honest"), _read_runs(path / "altered")
    for run in altered:
        change(run)
    return Reference(
        id=manifest["id"], label=manifest.get("label", manifest["id"]), kind=manifest["kind"], model=manifest["model"],
        tests=manifest["tests"], run=Run("reference", _read_answers(path / "answers.jsonl", "answers.jsonl"), path / "answers.jsonl"),
        honest=honest, same_service=list(manifest.get("same_service", [])), seed=int(manifest.get("seed", 0)),
        reasoning=manifest.get("reasoning", False), source=dict(manifest.get("source", {})),
        weights=manifest.get("weights"), seeds={mechanism: int(seed) for mechanism, seed in manifest.get("seeds", {}).items()},
        altered=altered,
    )
