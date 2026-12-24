"""Reports. What every verification found, newest first, and a page for each one that reads well on paper too.

A report is a file. It may come from an older or a later version of this program, or from
somebody's hands, so each field is brought into the kind a page needs before it is shown.
"""
from __future__ import annotations

import math

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse, Response

from oiv.home import HomeError
from oiv.library import PROOF, STANDARD
from oiv.reports import intact
from oiv.sessions import proofs
from oiv.studio import words
from oiv.studio.core import Studio, form

SHOWN = ("match", "differs", "unclear")  # the outcomes a report can have, in the order the page names them
LARGEST = 1e12  # no count and no distance is larger, so a number that is comes from a broken file
FINGERPRINT = 12  # how many letters of a fingerprint are enough to recognize it
SILENT = "This report does not say more."
BACK = ("/reports", "Reports")


# a field of the kind a page needs -------------------------------------------------------
def _text(value, other: str = "") -> str:
    """A stored text with its secrets masked, or `other` where there is none."""
    return (words.shown(value).strip() if isinstance(value, str) else "") or other


def _number(value) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) <= LARGEST else None


def _count(value) -> int | None:
    number = _number(value)
    return math.floor(number) if number is not None and number >= 0 else None


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _texts(value) -> list[str]:
    """The texts of a stored list, each with its secrets masked."""
    return [text for one in (value if isinstance(value, list) else []) if (text := _text(one))]


def _proof(detail: dict) -> dict:
    """What a report says of a proof and of what it was held against."""
    lines = [(_text(name).capitalize(), _text(line)) for name, line in _dict(detail.get("lines")).items()]
    return {**{name: _text(detail.get(name)) for name in ("made_with", "model", "note")}, "lines": [line for line in lines if all(line)],
            "pins": detail.get("pins") if detail.get("pins") in (proofs.BUYER, proofs.HOST) else "",
            "trusted": words.several(_texts(list(_dict(detail.get("trusted")))))}


def _dicts(value) -> list[dict]:
    """The entries of a list. One entry may also stand there without a list around it."""
    return [entry for entry in (value if isinstance(value, list) else [value]) if isinstance(entry, dict) and entry]


# one report ------------------------------------------------------------------------------
def _part(stored: dict) -> dict:
    """What one mechanism found, in the form words.finding and words.gauge read. A value nothing can be said about is left out."""
    method, outcome, detail = _text(stored.get("method")), stored.get("outcome"), _dict(stored.get("detail"))
    value, mark, compared = _number(stored.get("value")), _number(stored.get("mark")), _count(detail.get("compared"))
    if method == "token-count":
        value, mark = _count(value) if compared else None, _count(mark) or 0
    elif mark is None:
        value = None
    pairs = {name: pair for name, pair in _dict(detail.get("examples")).items() if isinstance(pair, list) and len(pair) == 2 and None not in map(_count, pair)}
    return {"name": _text(stored.get("name"), "Not named"), "method": method, "value": value, "mark": mark, "why": _text(stored.get("why"), SILENT),
            "outcome": outcome if isinstance(outcome, str) and outcome in words.OUTCOMES else "unclear",
            "detail": {"compared": compared or 0, "examples": pairs, "lacks": _texts(detail["lacks"]) if isinstance(detail.get("lacks"), list) else None,
                       "weak": _texts(detail.get("weak"))},
            "reference": _text(stored.get("reference")), "proof": _proof(detail) if method == PROOF else None}


def _beside(part: dict) -> tuple[str, str]:
    """What the real model does and what this host did, as the two sides of one line."""
    if part["proof"]:
        return "A proof holds against the fingerprints you trust, and its verifier names nothing weak.", part["why"]
    if words.gauge(part) is None:
        return "" if part["outcome"] in ("match", "differs") else "Not compared", part["why"]
    if part["method"] == "token-count":
        allowed = f" Up to {words.plural(part['mark'], 'question')} may be off." if part["mark"] else ""
        return f"The count for a question never changes.{allowed}", words.finding({**part, "mark": 0})
    return f"Answers stay under a distance of {words.distance(part['mark'])}.", f"Answers are at a distance of {words.distance(part['value'])}."


def _reference(stored: dict) -> dict:
    answers, digest = _count(stored.get("answers")), _text(stored.get("digest"))
    return {"id": _text(stored.get("id")), "label": _text(stored.get("label")), "by": _text(stored.get("by")), "digest": digest, "short": digest[:FINGERPRINT],
            "holds": words.plural(answers, "answer") if answers is not None else ""}


def _asked(stored) -> str:
    """How many questions were asked for a report and what they cost, or nothing when none were."""
    if not stored:
        return ""
    says = _dict(stored)
    count = next((found for name in ("questions", "requests", "answers", "done") if (found := _count(says.get(name))) is not None), None)
    cost = next((found for name in ("dollars", "cost") if (found := _number(says.get(name))) is not None), None)
    return f"{words.plural(count, 'question') if count is not None else 'Some questions'} for {words.dollars(cost)}"


def _session(stored: dict) -> dict | None:
    return {"id": _text(stored.get("id")), "source": _text(stored.get("source")), "at": words.when(_number(stored.get("started"))),
            "proven": stored.get("kind") == proofs.KIND} if stored else None


def read(report: dict) -> dict:
    """A kept report as the pages show it. What the file does not say, the page does not say either."""
    outcome = report.get("outcome")
    outcome = outcome if isinstance(outcome, str) and outcome in SHOWN else "unclear"
    parts, references = [_part(stored) for stored in _dicts(report.get("mechanisms"))], [_reference(stored) for stored in _dicts(report.get("reference"))]
    labels = {held["id"]: held["label"] for held in references} if len(references) > 1 else {}  # one reference needs no telling apart
    for part in parts:
        part["expected"], part["seen"] = _beside(part)
        part.update(said=words.finding(part), gauge=words.gauge(part), against=labels.get(part["reference"], ""),
                    what=STANDARD[part["method"]][1] if part["method"] in STANDARD else "")
    model = _text(report.get("model"))
    return {
        "id": report["id"], "outcome": outcome, "changed": not intact(report), "at": words.when(_number(report.get("at"))) or "Undated",
        "said": words.conclusion({"outcome": outcome, "reference": [held for held in references if held["label"]], "mechanisms": parts}),
        "host": _text(report.get("host"), "Unknown host"), "model": model or "Not named", "short": words.short_model(model) or "Not named",
        "parts": parts, "distances": any(part["gauge"] and part["method"] != "token-count" for part in parts),
        "references": references, "proofs": [part["proof"] for part in parts if part["proof"]], "session": _session(_dict(report.get("session"))), "asked": _asked(report.get("asked")),
        "trouble": _text(_dict(report.get("asked")).get("trouble")), "live": report.get("kind") == "live",
    }


def add(app: FastAPI, studio: Studio) -> None:
    @app.get("/reports")
    def every(request: Request, show: str = ""):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        found, show = [read(report) for report in studio.reports.all()], show if show in SHOWN else ""
        tiles = [("Reports", len(found), "")] + [(words.OUTCOMES[kind], sum(report["outcome"] == kind for report in found), kind) for kind in SHOWN]
        return studio.page(request, "reports.html", place="reports", title="Reports", tiles=tiles, kinds=SHOWN, show=show, total=len(found),
                           reports=[report for report in found if show in ("", report["outcome"])])

    @app.get("/reports/{report_id}.json")
    def download(request: Request, report_id: str):
        """The file as it is kept, byte for byte, so that its seal still holds wherever it goes."""
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        try:
            whole = studio.reports.path(report_id).read_bytes() if studio.reports.load(report_id) else None
        except OSError:
            whole = None
        if whole is None:
            return studio.not_found(request, "report", BACK)
        return Response(whole, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="report-{report_id}.json"'})

    @app.get("/reports/{report_id}")
    def one(request: Request, report_id: str):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        kept = studio.reports.load(report_id)
        if kept is None:
            return studio.not_found(request, "report", BACK)
        report, held = read(kept), {reference.id for reference in now.library.references()}
        for reference in report["references"]:
            reference["there"] = reference["id"] in held
        if report["session"]:
            report["session"]["there"] = now.workspace.session(report["session"]["id"]) is not None
        return studio.page(request, "report.html", place="reports", title=f"Report on {report['host']}", r=report, back=BACK)

    @app.post("/reports/{report_id}/forget")
    def forget(request: Request, report_id: str, sent=Depends(form)):
        show = sent.get("show", "")
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        try:
            studio.reports.forget(report_id)
        except HomeError:  # no file here could have such a name
            return studio.not_found(request, "report", BACK)
        except OSError as error:
            return studio.notice(request, "This report could not be removed", ["Its file is still there."], detail=error.strerror or str(error), back=BACK,
                                 place="reports", status=503)
        return RedirectResponse(f"/reports?show={show}" if show in SHOWN else "/reports", status_code=303)
