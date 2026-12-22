"""Reads and writes a reference kept as a folder. The format is described in spec/reference.md."""
from __future__ import annotations

import json
from pathlib import Path

from oiv.references.model import KINDS, Answer, Reference, Run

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


def _read_answers(path: Path) -> list[Answer]:
    out = []
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            if raw.strip():
                r = json.loads(raw)
                out.append(Answer(r["q"], r.get("a") or "", r.get("pt"), r.get("first")))
    return out


def save(reference: Reference, path: Path) -> None:
    path = Path(path)
    (path / "honest").mkdir(parents=True, exist_ok=True)
    manifest = {
        "format": FORMAT, "id": reference.id, "label": reference.label, "kind": reference.kind,
        "model": reference.model, "weights": reference.weights, "seed": reference.seed, "seeds": reference.seeds,
        "reasoning": reference.reasoning, "same_service": reference.same_service,
        "source": reference.source, "tests": reference.tests,
    }
    (path / "reference.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    _write_answers(path / "answers.jsonl", reference.run.answers)
    for run in reference.honest:
        name = run.name.replace("/", "_").replace("\\", "_")
        _write_answers(path / "honest" / f"{name}.jsonl", run.answers)


def load(path: Path) -> Reference:
    path = Path(path)
    manifest = json.loads((path / "reference.json").read_text(encoding="utf-8"))
    kind = manifest.get("kind")
    if kind not in KINDS:
        raise ValueError(f"reference kind must be one of {', '.join(KINDS)}, found {kind!r}")
    if kind == "own-gpu" and not manifest.get("weights"):
        raise ValueError("an own-gpu reference needs the hash of the weights it ran, as weights")
    honest = [Run(f.stem, _read_answers(f), f) for f in sorted((path / "honest").glob("*.jsonl"))]
    return Reference(
        id=manifest["id"], label=manifest.get("label", manifest["id"]), kind=kind, model=manifest["model"],
        tests=manifest["tests"], run=Run("reference", _read_answers(path / "answers.jsonl"), path / "answers.jsonl"),
        honest=honest, same_service=list(manifest.get("same_service", [])), seed=int(manifest.get("seed", 0)),
        reasoning=bool(manifest.get("reasoning", False)), source=dict(manifest.get("source", {})),
        weights=manifest.get("weights"), seeds=dict(manifest.get("seeds", {})),
    )
