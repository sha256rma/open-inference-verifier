"""Reports. What every verification found, newest first, and a page for each one that reads well on paper too.

A report is a file. It may come from an older or a later version of this program, or from
somebody's hands, so each field is brought into the kind a page needs before it is shown.
"""
from __future__ import annotations

import math
from typing import NamedTuple

from fastapi import Depends, FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response

from oiv import asking, behind, programs, together
from oiv.authentication import AT_RANDOM, BY_HAND, Authentications
from oiv.config import ConfigError
from oiv.evidence import LINE, LINES, SHARE, Rule, in_turn
from oiv.home import HomeError
from oiv.library import PROOF, STANDARD
from oiv.platforms import platform_of
from oiv.references.model import Reference
from oiv.reports import FORMAT, intact
from oiv.sessions import proofs
from oiv.studio import chart, words
from oiv.studio.core import Kept, Now, Studio, form, whole
from oiv.studio.pages.verification import Opened, made_here
from oiv.verify import RAN_OUT, SCALE

SHOWN = ("match", "differs", "unclear")  # the outcomes a report can have, in the order the page names them
LARGEST = 1e12  # no count and no distance is larger, so a number that is comes from a broken file
FARTHEST = 10 * LINES[1]  # points. No line lies farther out, however small a share of the decision a mechanism has
MOST_STEPS = 20_000  # steps of a pointer's way that a page draws and lists
FINGERPRINT = 12  # how many letters of a fingerprint are enough to recognize it
KEPT = 6  # readings that stay in memory once they were made again, so that somebody can go through one quickly
PROMPT, RESPONSE = 80, 110  # letters of a prompt and of a response in the table of all of them
SILENT = "This report does not say more."
GONE = "OIV can no longer show the responses. They changed or are gone, or what OIV compared them with did."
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


def _steps(way: list[float]) -> list[float]:
    """How far each response moved the pointer."""
    return [after - before for before, after in zip([0.0, *way], way)]


def _most(steps: list[float]) -> int:
    """Which response moved the pointer most, counted from 1. It may speak against the result, and it tells more than a usual one."""
    return max(range(len(steps)), key=lambda place: abs(steps[place])) + 1


def _reading(detail: dict, way: list[float], line: float) -> dict:
    """What a report says of one reading of the scale beside the way the pointer took."""
    questions, passed = _count(detail.get("questions")), {}
    for why, count in _dict(detail.get("passed")).items():
        if isinstance(why, str) and (count := _count(count)):
            passed[why] = count
    upper, lower = (words.points(side * line).removesuffix(".0") for side in (1, -1))
    steps, share = _steps(way), _number(_dict(detail.get("rule")).get("share"))
    return {"read": words.plural(len(way), "response") + (f" to {words.plural(questions, 'prompt')}" if questions else ""),
            "lines": f"{upper} and {lower} points", "passed": words.passed_over(passed), "seed": _text(detail.get("seed")),
            "moves": words.moves(steps), "most": _most(steps), "share": share if share is not None and 0 < share < 1 else SHARE,
            "rows": [{"count": count, "points": words.points(step), "pointer": words.points(position)} for count, (step, position) in enumerate(zip(steps, way), start=1)]}


def _lines(stored) -> dict[str, float]:
    """The line of each mechanism that could decide in an authentication, by its name. Empty where only the text audit could."""
    return {_text(name): line for name, value in _dict(stored).items() if (line := _number(value)) is not None and LINES[0] <= line <= FARTHEST}


def _part(stored: dict, older: bool, lines: dict[str, float]) -> dict:
    """What one mechanism found, in the form words.finding reads. A value nothing can be said about is left out.
    In a report of the format before this one the text audit gave a distance, so its number is not read as points.
    `lines` holds the lines of the mechanisms that could decide."""
    method, outcome, detail = _text(stored.get("method")), stored.get("outcome"), _dict(stored.get("detail"))
    value, mark, compared = _number(stored.get("value")), _number(stored.get("mark")), _count(detail.get("compared"))
    reads = method in (SCALE, programs.METHOD) and not older and stored.get("unit") == "points"
    way = _way(detail.get("trail")) if reads else []
    if method == "token-count":
        value, mark = _count(value) if compared else None, _count(mark) or 0
    elif reads:
        mark = mark if mark is not None and LINES[0] <= mark <= (FARTHEST if lines else LINES[1]) else LINE
        value = way[-1] if way else None  # where the pointer stood is the end of its way
    elif mark is None:
        value = None
    pairs = {name: pair for name, pair in _dict(detail.get("examples")).items() if isinstance(pair, list) and len(pair) == 2 and None not in map(_count, pair)}
    name = _text(stored.get("name"), "Not named")
    note = name not in lines if method == programs.METHOD else method not in words.DECIDES and not older
    return {"name": name, "method": method, "value": value, "mark": mark, "why": _text(stored.get("why"), SILENT),
            "outcome": outcome if isinstance(outcome, str) and outcome in words.OUTCOMES else "unclear", "unit": "points" if reads else "",
            "answers": len(way) if reads else _count(stored.get("answers")) or 0,
            "detail": {"compared": compared or 0, "examples": pairs, "lacks": _texts(detail["lacks"]) if isinstance(detail.get("lacks"), list) else None,
                       "weak": _texts(detail.get("weak")), "trail": way},
            "reading": _reading(detail, way, mark) if way and not (method == programs.METHOD and note) else None, "note": note,
            "reference": _text(stored.get("reference")), "proof": _proof(detail) if method == PROOF else None}


def _reference(stored: dict) -> dict:
    answers, digest = _count(stored.get("answers")), _text(stored.get("digest"))
    return {"id": _text(stored.get("id")), "label": _text(stored.get("label")), "by": _text(stored.get("by")), "digest": digest, "short": digest[:FINGERPRINT],
            "holds": words.plural(answers, "response") if answers is not None else ""}


def _asked(stored) -> str:
    """How many questions were asked for a report and what they cost, or nothing when none were."""
    if not stored:
        return ""
    says = _dict(stored)
    count = next((found for name in ("questions", "requests", "answers", "done") if (found := _count(says.get(name))) is not None), None)
    cost = next((found for name in ("dollars", "cost") if (found := _number(says.get(name))) is not None), None)
    return f"{words.plural(count, 'prompt') if count is not None else 'Some prompts'} for {words.dollars(cost)}"


def _session(stored: dict) -> dict | None:
    return {"id": _text(stored.get("id")), "source": _text(stored.get("source")), "platform": "", "at": words.when(_number(stored.get("started"))),
            "proven": stored.get("kind") == proofs.KIND} if stored else None


def _platform(workspace, name: str) -> str:
    """The platform of the source a report names, as today's config has it. Nothing when that source is gone or belongs to none."""
    home = next((platform_of(source) for source in workspace.config.sources if source.name == name), None)
    return home.name if home else ""


def _step(stored: dict) -> dict | None:
    """One step of an authentication in the form words.history reads, or None for one that makes no sense."""
    did, outcome = stored.get("did"), stored.get("outcome")
    step, names = {"did": did, "at": _number(stored.get("at"))}, _texts(stored.get("mechanisms"))
    count, of, read = (_count(stored.get(name)) for name in ("count", "of", "read"))
    before, after = (_number(stored.get(name)) for name in ("before", "after"))
    if did == "sent" and count and of and count <= of and stored.get("how") in (AT_RANDOM, BY_HAND):
        return {**step, "count": count, "of": of, "how": stored["how"]}
    if did == "asked" and count:
        return {**step, "count": count}
    # a run of notes alone moved no pointer, and its step says so with a null
    if did == "ran" and names and of and read is not None and read <= of and outcome in SHOWN and (None not in (before, after) or stored.get("after", 0) is None):
        return {**step, "mechanisms": names, "read": read, "of": of, "before": before, "after": after, "outcome": outcome}
    return {**step, "outcome": outcome} if did == "ended" and outcome in SHOWN else None


def _record(stored, said: str, outcome: str) -> list[dict]:
    """The steps of an authentication that make sense. `said` is what the evidence gave and `outcome` what the authenticator sent. An
    end that tells of something else is left out, so that no two sentences of a page disagree."""
    steps, last = [], "unclear"
    for step in filter(None, map(_step, _dicts(stored)[:MOST_STEPS])):
        if step["did"] == "ran":
            last = step["outcome"]
        if step["did"] != "ended" or (last, step["outcome"]) == (said, outcome):
            steps.append(step)
    return steps


def read(report: dict, admin: bool = True) -> dict:
    """A kept report as the pages show it. What the file does not say, the page does not say either.
    Only the admin's pages know of authentications, so without `admin` nothing here names one or who took part in it."""
    outcome = report.get("outcome")
    outcome = outcome if isinstance(outcome, str) and outcome in SHOWN else "unclear"
    older = report.get("format") != FORMAT
    sent = _dict(report.get("authentication"))  # empty unless a buyer sent the responses
    held_back = sent.get("held_back") if outcome == "unclear" and sent.get("held_back") in ("match", "differs") else None
    ways = [step.get("how") for step in _dicts(sent.get("record")) if step.get("did") == "sent"]
    fair = not sent or (bool(ways) and all(how == AT_RANDOM for how in ways))  # the chance behind a line holds for no other pick
    who, buyer = ("The authenticator", "The buyer") if admin else ("Somebody", "Somebody")
    lines = _lines(sent.get("lines"))
    parts = [dict(_part(stored, older, lines), place=place) for place, stored in enumerate(_dicts(report.get("mechanisms")))]
    references = [_reference(stored) for stored in _dicts(report.get("reference"))]
    scales = [part for part in parts if part["reading"]]
    leading = together.leading(scales) if lines else None  # it gave the result, or stood closest to it
    parts.sort(key=lambda part: (part is not leading, part["method"] not in words.DECIDES and (part["note"] or older)))  # the notes come last, in their order
    labels = {held["id"]: held["label"] for held in references} if len(references) > 1 else {}  # one reference needs no telling apart
    for part in parts:
        part["why"] = words.NOT_ENOUGH if sent and part["why"] == RAN_OUT else part["why"]
        part.update(said=words.finding(part, beside=len(lines) > 1 or part["note"]), scale=chart.scale(part, *chart.WIDE) if part["reading"] else None, against=labels.get(part["reference"], ""),
                    what=STANDARD[part["method"]][1] if part["method"] in STANDARD else "")
    model, answers, total = _text(report.get("model")), _count(report.get("answers")), _count(report.get("total"))
    if sent:  # a note can run on more responses than a scale took, and only a scale gives a result
        took = [leading] if leading else [part for part in scales if part["outcome"] == (held_back or outcome)] or scales
        answers = max((part["answers"] for part in took), default=None)
    counted = bool(answers) and total is not None and total >= answers and not any(part["proof"] for part in parts)
    line = together.joint(lines.values()) if lines else next((part["mark"] for part in scales), LINE)
    share = None if lines else next((part["reading"]["share"] for part in scales), None)
    return {
        "id": report["id"], "outcome": outcome, "changed": not intact(report), "at": words.when(_number(report.get("at"))) or "Undated",
        "said": words.conclusion({"outcome": outcome, "reference": [held for held in references if held["label"]], "mechanisms": parts,
                                  "authentication": sent and {**sent, "held_back": held_back}}, who),
        "took": words.took({"outcome": outcome, "answers": answers, "total": total, "mechanisms": parts}) if counted and not older else "",
        "read": f"{words.number(answers)} of {words.number(total)}" if counted else "", "older": older,
        "chance": words.chance(line) if fair else "", "reach": words.reach(outcome, line if fair else None, share) if scales else "",
        "by_hand": words.by_hand(any(how != BY_HAND for how in ways), buyer) if BY_HAND in ways else "",
        "who": who.lower() if sent else "", "record": words.history(_record(sent.get("record"), held_back or outcome, outcome)) if sent and admin else [],
        "host": _text(report.get("host"), "Unknown host"), "model": model or "Not named", "short": words.short_model(model) or "Not named",
        "parts": parts, "notes": any(part["note"] and part["method"] != programs.METHOD for part in parts),
        "ways": len({part["method"] if part["method"] == SCALE else part["name"] for part in scales}),
        "distances": any(part["method"] not in (SCALE, PROOF, programs.METHOD, "token-count") and part["value"] is not None and part["outcome"] not in ("cannot", "not-enough")
                         for part in parts),
        "references": references, "proofs": [part["proof"] for part in parts if part["proof"]], "session": _session(_dict(report.get("session"))), "asked": _asked(report.get("asked")),
        "trouble": _text(_dict(report.get("asked")).get("trouble")), "live": report.get("kind") == "live",
    }


# the responses behind a result ---------------------------------------------------------------
class Again(NamedTuple):
    """A reading made once more from the responses it read."""
    steps: list[behind.Step]
    reference: Reference
    leading: str  # the honest setup the pointer stands for
    even: float  # the place that moves the pointer nowhere


class Links(NamedTuple):
    """Where the responses of one scale open. A report with more than one scale names the scale in each address."""
    report: str
    scale: str = ""

    def page(self, count: int) -> str:
        return f"/reports/{self.report}?response={count}{self.scale and '&scale=' + self.scale}"

    def piece(self, count: int | None = None) -> str:
        return f"/reports/{self.report}/responses{'' if count is None else f'/{count}'}{self.scale and '?scale=' + self.scale}"


def response_view(again: Again | None, count: int, links: Links) -> dict:
    """One response beside what the real model says to the same prompt, with the points it brought and why."""
    if again is None:
        return {"gone": GONE}
    step, total = again.steps[count - 1], len(again.steps)
    prompt, said = getattr(step.turn, "prompt", None), step.turn.answer or ""
    held, sentences = behind.beside(again.reference, step.turn.question or "", said, again.leading), []
    if held:
        sentences.append(words.usual(held, again.even))
    if step.place is not None:
        sentences.append(words.by_lot(step.low, step.high, step.place, again.even))
    if step.points == 0:
        sentences.append("This prompt already moved the pointer as far as one prompt can.")
    return {
        "gone": "", "count": count, "total": total, "points": words.points(step.points), "side": "up" if step.points > 0 else "down" if step.points < 0 else "none",
        "prompt": words.shown(prompt or "").strip() or "This prompt has no saved text.", "text": words.shown(said).strip(),
        "words": [{**row, "word": words.shown(row["word"]), "share": round(100 * row["count"] / held["held"], 1)} for row in held["words"]] if held else [],
        "usual": words.shown(held["usual"]).strip() if held and held["usual"] is not None else None, "said": " ".join(filter(None, sentences)),
        "place": chart.place(step.low, step.high, step.place, again.even) if step.place is not None else None,
        "before": (count - 1, links.page(count - 1)) if count > 1 else None, "after": (count + 1, links.page(count + 1)) if count < total else None,
    }


def rows_view(rows: list[dict], again: Again | None, links: Links) -> list[dict]:
    """The table of every response. Without the responses it holds the numbers the report kept."""
    if again is None:
        return rows
    return [{**row, "address": links.page(row["count"]), "prompt": words.excerpt(words.shown(getattr(step.turn, "prompt", None) or ""), PROMPT),
             "text": words.excerpt(words.shown(step.turn.answer or ""), RESPONSE)} for row, step in zip(rows, again.steps)]


def add(app: FastAPI, studio: Studio) -> None:
    opened, readings = Opened(), Kept(KEPT)

    def responses_of(now: Now, kept: dict, stored: dict, seed: str) -> tuple | None:
        """The responses behind a reading. A stamp that changes with them, a way to get them in the order they were read, and the digest
        of the run that the reading left out. None when they are gone."""
        if "/authentication/" in seed:  # a buyer sent them, and the request holds copies of its own
            book, name = Authentications(studio.home), _text(_dict(kept.get("authentication")).get("id"))
            request = book.load(name)
            return (book.path(name).stat().st_mtime_ns, request.turns, request.buyer.get("digest") or None) if request else None
        if "/asked/" in seed:  # its host was asked for it, and what it said lies in a run of its own
            run = asking.run_of(studio.home, _text(stored.get("run")) or _text(_dict(kept.get("asked")).get("run")))
            return (Opened.stamp(run), lambda: made_here(run), None) if run else None
        session = now.workspace.session(_text(_dict(kept.get("session")).get("id")))
        return (Opened.stamp(session), lambda: in_turn(opened.turns(session)), session.digest or None) if session else None

    def read_again(now: Now, kept: dict, place: int) -> Again | None:
        """The reading behind one scale of a report, or None when the responses or what they were compared with no longer lead there."""
        stored = _dicts(kept.get("mechanisms"))[place]
        detail, name, seed = _dict(stored.get("detail")), stored.get("reference"), _dict(stored.get("detail")).get("seed")
        digest = next((held.get("digest") for held in _dicts(kept.get("reference")) if held.get("id") == name), None)
        if not isinstance(name, str) or not isinstance(seed, str) or not digest:
            return None
        try:
            info, found = now.library.info(name), responses_of(now, kept, stored, seed)
            if found is None or info.run_digest != digest:
                return None
            stamp, turns, left_out = found

            def work() -> Again | None:
                reference = now.library.judge(info, ()).reference
                steps = behind.steps(reference, detail, turns(), left_out)
                return Again(steps, reference, _text(detail.get("leading")), Rule(**detail["rule"]).even) if steps else None

            return readings.once((kept["id"], place, studio.reports.path(kept["id"]).stat().st_mtime_ns, info.fingerprint, stamp), work)
        except (ConfigError, OSError, ValueError, TypeError, AttributeError, OverflowError):  # copies changed by hand can hold anything
            return None

    def scale_of(report: dict, scale: str) -> tuple[dict | None, Links]:
        """One scale of the text audit in a report and where its responses open. The first one where an address names none."""
        scales = [part for part in report["parts"] if part["reading"] and part["method"] == SCALE]
        found = next((part for part in scales if not scale or scale == str(part["place"])), None)
        return found, Links(report["id"], str(found["place"]) if found and len(scales) > 1 else "")

    @app.get("/reports")
    def every(request: Request, show: str = ""):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        found, show = [read(report, studio.admin()) for report in studio.reports.all()], show if show in SHOWN else ""
        tiles = [("Reports", len(found), "")] + [(words.OUTCOMES[kind], sum(report["outcome"] == kind for report in found), kind) for kind in SHOWN]
        return studio.page(request, "reports.html", place="reports", title="Reports", tiles=tiles, kinds=SHOWN, show=show, total=len(found),
                           who=next((report["who"] for report in found if report["who"]), ""), reports=[report for report in found if show in ("", report["outcome"])])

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

    @app.get("/reports/{report_id}/responses")
    def responses(report_id: str, scale: str = ""):
        """Every response of one reading, for a report's page that is open."""
        now = studio.now()
        kept = studio.reports.load(report_id) if now.workspace else None
        part, links = scale_of(read(kept), scale) if kept else (None, None)
        if part is None:
            return PlainTextResponse("No such report.", status_code=404)
        again = read_again(now, kept, part["place"])
        return studio.part("responses.html", rows=rows_view(part["reading"]["rows"], again, links), texts=again is not None, gone="" if again else GONE)

    @app.get("/reports/{report_id}/responses/{count}")
    def response(report_id: str, count: str, scale: str = ""):
        """One response with what the real model says, for a report's page that is open."""
        now, chosen = studio.now(), whole(count)
        kept = studio.reports.load(report_id) if now.workspace else None
        part, links = scale_of(read(kept), scale) if kept else (None, None)
        if part is None or chosen is None or not 1 <= chosen <= len(part["reading"]["rows"]):
            return PlainTextResponse("No such response.", status_code=404)
        return studio.part("response.html", v=response_view(read_again(now, kept, part["place"]), chosen, links))

    @app.get("/reports/{report_id}")
    def one(request: Request, report_id: str, response: str = "", scale: str = ""):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        kept = studio.reports.load(report_id)
        if kept is None:
            return studio.not_found(request, "report", BACK)
        report, held = read(kept, studio.admin()), {reference.id for reference in now.library.references()}
        for reference in report["references"]:
            reference["there"] = reference["id"] in held
        if report["session"]:
            report["session"]["there"] = now.workspace.session(report["session"]["id"]) is not None
            report["session"]["platform"] = _platform(now.workspace, report["session"]["source"])
        asked, _ = scale_of(report, scale)
        for part in report["parts"]:
            if part["reading"] and part["method"] == SCALE:  # a program holds nothing that a response could stand beside
                _, links = scale_of(report, str(part["place"]))
                chosen = whole(response) if part is asked else None
                named = chosen is not None and 1 <= chosen <= len(part["reading"]["rows"])  # else the one that moved the pointer most stands ready
                chosen = chosen if named else part["reading"]["most"]
                part.update(links=links, chosen=chosen, mark=chart.spot(part["scale"], chosen),
                            shown=response_view(read_again(now, kept, part["place"]), chosen, links) if named else None)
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
