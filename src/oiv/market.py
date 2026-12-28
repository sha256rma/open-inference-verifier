"""The daily list of open models, for whoever decides which ones to cover next.

Another program reads public sources once a day and writes one finished file for each day. OIV reads
these files and nothing else. It opens no connection for them, works out no score and fills no gap.
The folder holds `days/<day>.json` and, once somebody has run tests, `redteam.json`.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

FORMAT = "oiv-hot-models/1"
PARTS = ("demand", "incentive", "feasibility")  # each counts from 1 to 5, and the score is their product
_NAME = re.compile(r"\d{4}-\d{2}-\d{2}")


class MarketError(ValueError):
    """A file of the list that OIV cannot use, in words for the person who keeps it."""


@dataclass(frozen=True)
class Day:
    """One finished day. `rows` are the models in the order of their score, `cut` those left out, each with its reason."""
    day: str
    at: str  # when the last source was read
    method: dict
    rows: list[dict]
    cut: list[dict]
    read: int  # sources that were read
    failed: int


def _is_day(name: str) -> bool:
    try:
        return bool(_NAME.fullmatch(name)) and bool(date.fromisoformat(name))
    except ValueError:
        return False


def days(folder: Path) -> list[str]:
    """The days there is a file for, the newest first."""
    return sorted((path.stem for path in (folder / "days").glob("*.json") if _is_day(path.stem)), reverse=True)


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise MarketError(f"OIV cannot read {path.name}. {type(error).__name__}.") from None


def _model(one) -> bool:
    return (isinstance(one, dict) and isinstance(one.get("id"), str) and isinstance(one.get("name"), str) and isinstance(one.get("context"), dict)
            and all(isinstance(one.get(part), dict) and isinstance(one[part].get("parts"), dict) for part in PARTS))


def load(folder: Path, day: str) -> Day:
    """The file of one day. Raises MarketError for one that is missing, broken or of another shape."""
    if not _is_day(day):
        raise MarketError("There is no such day.")
    found = _json(folder / "days" / f"{day}.json")
    lists = ("rows", "cut", "raw")
    if not (isinstance(found, dict) and found.get("format") == FORMAT and found.get("day") == day and isinstance(found.get("method"), dict)
            and isinstance(found.get("read_at"), dict) and all(isinstance(found.get(name), list) for name in lists)
            and all(map(_model, found["rows"] + found["cut"])) and all(isinstance(raw, dict) for raw in found["raw"])):
        raise MarketError(f"{day}.json does not have the shape {FORMAT}.")
    failed = sum(bool(raw.get("error")) for raw in found["raw"])
    return Day(day, str(found["read_at"].get("last") or ""), found["method"], found["rows"], found["cut"], len(found["raw"]) - failed, failed)


def moves(folder: Path, day: str) -> dict[str, int | None]:
    """How many ranks each model climbed since the file before this one. None for a model that is new, and nothing at all without such a file."""
    before = next((name for name in days(folder) if name < day), None)
    try:
        old = {one["id"]: one.get("rank") for one in load(folder, before).rows} if before else {}
        return {one["id"]: old[one["id"]] - one["rank"] if old.get(one["id"]) and one.get("rank") else None for one in load(folder, day).rows} if old else {}
    except MarketError:
        return {}


def tested(folder: Path) -> dict[str, dict]:
    """What our own tests found for each model, by its id. Somebody writes this file by hand after a run, and there is none before the first."""
    path = folder / "redteam.json"
    if not path.exists():
        return {}
    found = _json(path)
    if not isinstance(found, dict) or not all(isinstance(one, dict) for one in found.values()):
        raise MarketError("redteam.json does not hold one entry for each model.")
    return found
