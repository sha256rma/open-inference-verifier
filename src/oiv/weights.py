"""The official weight files of a model, as its maker published them.

The router's public list of models says which files on the public hub each one is. They are looked up
when somebody asks for it and kept in the data folder. What is found says what a model is meant to be.
It does not show that a host ran these files.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass

from oiv import hub
from oiv.home import Home

MODELS = "https://openrouter.ai/api/v1/models"


@dataclass(frozen=True)
class Weights:
    repo: str
    revision: str  # the commit the hub served
    files: int
    size: int  # bytes of all of them
    fingerprint: str
    read_at: float


def repository(model: str, document) -> str:
    """The name of a model on the hub, from the router's list. A model can be named with its maker or without."""
    rows = document.get("data") if isinstance(document, dict) else None
    named = {str(row["id"]).lower(): row["hugging_face_id"] for row in (rows if isinstance(rows, list) else [])
             if isinstance(row, dict) and isinstance(row.get("hugging_face_id"), str) and row["hugging_face_id"] and "id" in row}
    asked = model.strip().lower()
    if asked in named:
        return named[asked]
    alike = {repo for name, repo in named.items() if "/" not in asked and name.split("/")[-1] == asked}
    if len(alike) > 1:
        raise hub.HubError(f"The router lists more than one model named {model}, so OIV cannot tell its files apart. Name its maker as well.")
    if not alike:
        raise hub.HubError(f"The router's public list names no public files for {model or 'this model'}.")
    return alike.pop()


def kept(home: Home, model: str) -> Weights | None:
    """What was found the last time, or None."""
    try:
        found = Weights(**json.loads(home.named("weights", model).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None
    kinds = {"repo": str, "revision": str, "files": int, "size": int, "fingerprint": str, "read_at": (int, float)}
    return found if all(isinstance(getattr(found, name), kind) for name, kind in kinds.items()) else None


def read(home: Home, model: str) -> Weights:
    """Looks the files up and keeps what was found. The requests name the model and nothing else.

    A model can also be given as its name on the hub, an @ and a version, which is how a reference says what ran.
    """
    from oiv import wire

    repo, _, revision = model.partition("@")
    official = hub.official(repo, revision) if revision else hub.official(repository(model, wire.get_json(MODELS)))
    files = [file for file in official.files if hub.is_weight(file["path"])]
    found = Weights(official.repo, official.revision, len(files), sum(file["size"] or 0 for file in files), hub.fingerprint(official), time.time())
    home.write(home.named("weights", model), json.dumps(asdict(found)) + "\n")
    return found
