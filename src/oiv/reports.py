"""Reports of what a verification found, one JSON file for each.

A report holds the outcome, what every mechanism found and the reference it was held
against, so that a reader can follow how the outcome came about. For a reading of the scale
it holds every position of the pointer, the rule and the seed. It holds no prompt and no
answer. Its seal is a digest of everything else in it, which shows when a file was changed.
"""
from __future__ import annotations

import hashlib
import json
import math
import secrets
import time
from pathlib import Path

from oiv.home import Home, HomeError
from oiv.references.model import whole
from oiv.verify import Result

FORMAT = "oiv-report/2"
# The formats that are read. In the first one every mechanism decided, and the text audit gave a distance where it now gives points.
FORMATS = ("oiv-report/1", FORMAT)


def plain(value):
    """The value in terms JSON knows. A number that is not finite becomes null, and half of a two-part character is replaced."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return whole(value)
    if isinstance(value, dict):
        return {whole(str(key)): plain(inner) for key, inner in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(inner) for inner in value]
    return value


def make(result: Result, *, at: float, host: str, model: str, session: dict | None, names: dict[str, str], reference: dict,
         kind: str = "session", asked: dict | None = None, mechanisms: list[dict] | None = None, authentication: dict | None = None) -> dict:
    """A report on one result. `names` gives each method the name a reader knows it by, and `mechanisms`
    replaces the list worked out from the result when more than one reference was used. `authentication`
    tells how somebody else came to the result, for a buyer who sent them responses."""
    return plain({
        "format": FORMAT, "at": at, "kind": kind, "outcome": result.outcome, "host": host, "model": model, "session": session,
        "answers": result.answers, "total": result.total, "reference": reference, "asked": asked,
        "mechanisms": mechanisms if mechanisms is not None else [part_of(part, names.get(part.method, part.method)) for part in result.parts],
        **({"authentication": authentication} if authentication else {}),
    })


def part_of(part, name: str, **extra) -> dict:
    """One mechanism's finding, as a report holds it."""
    return {"name": name, "method": part.method, "outcome": part.outcome, "value": part.value, "mark": part.mark, "unit": part.unit,
            "answers": part.answers, "detail": part.detail, "why": part.why, **extra}


def seal(report: dict) -> str:
    body = {key: value for key, value in report.items() if key != "seal"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def intact(report: dict) -> bool:
    return report.get("seal") == seal(report)


class Reports:
    def __init__(self, home: Home):
        self._home = home

    def path(self, report_id: str) -> Path:
        return self._home.place("reports", f"{report_id}.json")

    def save(self, report: dict) -> str:
        """Keeps a report and returns its id, which sorts by time."""
        made = f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(report['at']))}-{secrets.token_hex(3)}"
        whole = plain({**report, "id": made})
        whole["seal"] = seal(whole)
        self._home.write(self.path(made), json.dumps(whole, indent=1, ensure_ascii=False) + "\n")
        return made

    def load(self, report_id: str) -> dict | None:
        try:
            report = json.loads(self.path(report_id).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError, HomeError):
            return None
        return report if isinstance(report, dict) and report.get("format") in FORMATS and report.get("id") == report_id else None

    def all(self) -> list[dict]:
        """Every report, newest first. A file that is no report is passed over."""
        found = [self.load(path.stem) for path in self._home.place("reports").glob("*.json")]
        moment = lambda report: report["at"] if isinstance(report.get("at"), (int, float)) else 0  # an odd file may say anything
        return sorted((r for r in found if r), key=lambda r: (moment(r), r["id"]), reverse=True)

    def last_for(self, session_id: str) -> dict | None:
        return next((r for r in self.all() if isinstance(r.get("session"), dict) and r["session"].get("id") == session_id), None)

    def forget(self, report_id: str) -> None:
        self._home.remove(self.path(report_id))
