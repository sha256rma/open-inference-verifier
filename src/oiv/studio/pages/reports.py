"""Reports. What every verification found, newest first, and a page for each one that reads well on paper too.

A report is a file. It may come from an older or a later version of this program, or from
somebody's hands, so each field is brought into the kind a page needs before it is shown.
"""
from __future__ import annotations

import math

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse, Response

from oiv.evidence import LINE, LINES
from oiv.home import HomeError
from oiv.library import PROOF, STANDARD
from oiv.platforms import platform_of
from oiv.reports import FORMAT, intact
from oiv.sessions import proofs
from oiv.studio import chart, words
from oiv.studio.core import Studio, form
from oiv.verify import SCALE

SHOWN = ("match", "differs", "unclear")  # the outcomes a report can have, in the order the page names them
LARGEST = 1e12  # no count and no distance is larger, so a number that is comes from a broken file
MOST_STEPS = 20_000  # steps of a pointer's way that a page draws and lists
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
def _way(value) -> list[float]:
    """The way a pointer took, as far as a file holds numbers for it."""
    way = []
    for position in (value if isinstance(value, list) else [])[:MOST_STEPS]:
        if _number(position) is None:
            break
        way.append(float(position))
    return way


def _reading(detail: dict, way: list[float], line: float) -> dict:
    """What a report says of one reading of the scale beside the way the pointer took."""
    questions, passed = _count(detail.get("questions")), {}
    for why, count in _dict(detail.get("passed")).items():
        if isinstance(why, str) and (count := _count(count)):
            passed[why] = count
    upper, lower = (words.points(side * line).removesuffix(".0") for side in (1, -1))
    before = [0.0, *way]
    return {"read": words.plural(len(way), "answer") + (f" to {words.plural(questions, 'question')}" if questions else ""),
            "lines": f"{upper} and {lower} points", "passed": words.passed_over(passed), "seed": _text(detail.get("seed")),
            "steps": [(words.number(count), words.points(position - before[count - 1]), words.points(position)) for count, position in enumerate(way, start=1)]}


def _part(stored: dict, older: bool) -> dict:
    """What one mechanism found, in the form words.finding reads. A value nothing can be said about is left out.
    In a report of the format before this one the text audit gave a distance, so its number is not read as points."""
    method, outcome, detail = _text(stored.get("method")), stored.get("outcome"), _dict(stored.get("detail"))
    value, mark, compared = _number(stored.get("value")), _number(stored.get("mark")), _count(detail.get("compared"))
    reads = method == SCALE and not older and stored.get("unit") == "points"
    way = _way(detail.get("trail")) if reads else []
    if method == "token-count":
        value, mark = _count(value) if compared else None, _count(mark) or 0
    elif reads:
        mark = mark if mark is not None and LINES[0] <= mark <= LINES[1] else LINE
        value = way[-1] if way else None  # where the pointer stood is the end of its way
    elif mark is None:
        value = None
    pairs = {name: pair for name, pair in _dict(detail.get("examples")).items() if isinstance(pair, list) and len(pair) == 2 and None not in map(_count, pair)}
    return {"name": _text(stored.get("name"), "Not named"), "method": method, "value": value, "mark": mark, "why": _text(stored.get("why"), SILENT),
            "outcome": outcome if isinstance(outcome, str) and outcome in words.OUTCOMES else "unclear", "unit": "points" if reads else "",
            "answers": len(way) if reads else _count(stored.get("answers")) or 0,
            "detail": {"compared": compared or 0, "examples": pairs, "lacks": _texts(detail["lacks"]) if isinstance(detail.get("lacks"), list) else None,
                       "weak": _texts(detail.get("weak")), "trail": way},
            "reading": _reading(detail, way, mark) if way else None, "note": method not in words.DECIDES and not older,
            "reference": _text(stored.get("reference")), "proof": _proof(detail) if method == PROOF else None}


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
    return {"id": _text(stored.get("id")), "source": _text(stored.get("source")), "platform": "", "at": words.when(_number(stored.get("started"))),
            "proven": stored.get("kind") == proofs.KIND} if stored else None


def _platform(workspace, name: str) -> str:
    """The platform of the source a report names, as today's config has it. Nothing when that source is gone or belongs to none."""
    home = next((platform_of(source) for source in workspace.config.sources if source.name == name), None)
    return home.name if home else ""


def read(report: dict) -> dict:
    """A kept report as the pages show it. What the file does not say, the page does not say either."""
    outcome = report.get("outcome")
    outcome = outcome if isinstance(outcome, str) and outcome in SHOWN else "unclear"
    older = report.get("format") != FORMAT
    parts, references = [_part(stored, older) for stored in _dicts(report.get("mechanisms"))], [_reference(stored) for stored in _dicts(report.get("reference"))]
    parts.sort(key=lambda part: part["method"] not in words.DECIDES)  # what decides comes first, and the notes keep their order after it
    labels = {held["id"]: held["label"] for held in references} if len(references) > 1 else {}  # one reference needs no telling apart
    for part in parts:
        part.update(said=words.finding(part), scale=chart.scale(part, *chart.WIDE) if part["reading"] else None, against=labels.get(part["reference"], ""),
                    what=STANDARD[part["method"]][1] if part["method"] in STANDARD else "")
    model, answers, total = _text(report.get("model")), _count(report.get("answers")), _count(report.get("total"))
    counted = bool(answers) and total is not None and total >= answers and not any(part["proof"] for part in parts)
    line = next((part["mark"] for part in parts if part["reading"]), LINE)
    return {
        "id": report["id"], "outcome": outcome, "changed": not intact(report), "at": words.when(_number(report.get("at"))) or "Undated",
        "said": words.conclusion({"outcome": outcome, "reference": [held for held in references if held["label"]], "mechanisms": parts}),
        "took": words.took({"outcome": outcome, "answers": answers, "total": total, "mechanisms": parts}) if counted and not older else "",
        "read": f"{words.number(answers)} of {words.number(total)}" if counted else "", "older": older, "chance": words.chance(line),
        "host": _text(report.get("host"), "Unknown host"), "model": model or "Not named", "short": words.short_model(model) or "Not named",
        "parts": parts, "notes": any(part["note"] for part in parts),
        "distances": any(part["method"] not in (SCALE, PROOF, "token-count") and part["value"] is not None and part["outcome"] not in ("cannot", "not-enough")
                         for part in parts),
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
            report["session"]["platform"] = _platform(now.workspace, report["session"]["source"])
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
            return studio.notice(request, "OIV could not remove this report", ["Its file still exists."], detail=error.strerror or str(error), back=BACK,
                                 place="reports", status=503)
        return RedirectResponse(f"/reports?show={show}" if show in SHOWN else "/reports", status_code=303)
