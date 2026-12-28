"""Authenticate. What somebody sees who finds out what a buyer's responses show.

They get copies of the responses and the model these claim to come from, and never the host. They
tick mechanisms, watch the pointer move, and then send the result, ask the buyer for more
responses, or hold the result back as Can't tell. On this page the pointer counts in decibans.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

from oiv import authentication as au
from oiv import behind, guide, programs
from oiv.config import ConfigError
from oiv.evidence import Rule
from oiv.library import Library
from oiv.sessions import opencode
from oiv.studio import chart, records, words
from oiv.studio.core import Kept, Now, Studio, form, whole
from oiv.studio.pages.reports import Again, Links, response_view
from oiv.studio.pages.sessions import message_view
from oiv.verify import DIFFERS, MATCH, SCALE, UNCLEAR

UNIT = "decibans"
BACK = ("/authenticate", "Requests")
GROUPS = ((au.OPEN, "Waits for you"), (au.ASKED, "Waits for the buyer"), (au.DONE, "Done"))
KINDS = tuple(words.KINDS)  # the order in which the kinds of responses stand on the page
PROMPT, RESPONSE = 110, 130  # letters of a prompt and of a response on a row
LISTED = 5  # words that the host gave a probability for and that are shown
KEPT = 6  # readings that stay in memory
NOTHING = "Tick at least one mechanism."


def _sent(kept: au.Authentication) -> dict:
    return next(step for step in reversed(kept.record) if step["did"] == "sent")


def cards(requests: list[au.Authentication]) -> list[dict]:
    """The requests, under who has to act next. Nothing on a card says whose responses they are."""
    found = {state: [] for state, _ in GROUPS}
    for kept in requests:
        found[kept.state].append({
            "id": kept.id, "model": words.short_model(kept.model) or "Not named", "count": words.plural(len(kept.responses), "response"), "at": words.minute(kept.at),
            "outcome": kept.record[-1]["outcome"] if kept.state == au.DONE else ""})
    return [{"name": name, "cards": found[state]} for state, name in GROUPS if found[state]]


# the responses ------------------------------------------------------------------------------
def _again(library: Library, kept: au.Authentication) -> Again | None:
    """The reading of the text audit, made once more. None before the first one, and once what it was held against changed."""
    part = kept.audit
    if part is None:
        return None
    digest = next((one["digest"] for one in kept.references if one["id"] == part.get("reference")), None)
    try:
        info = library.info(part["reference"])
        if info.run_digest != digest:
            return None
        reference = library.judge(info, ()).reference
        steps = behind.steps(reference, part["detail"], kept.turns(), kept.buyer.get("digest") or None)
        return Again(steps, reference, part["detail"].get("leading") or "", Rule(**part["detail"]["rule"]).even) if steps else None
    except (ConfigError, OSError, ValueError, KeyError, TypeError):
        return None


def moves(kept: au.Authentication, again: Again | None) -> dict[int, float]:
    """How far each response moved the pointer, by its place in the session."""
    if not kept.leading or kept.leading["method"] != programs.METHOD:
        return {step.turn.index: step.points for step in again.steps} if again else {}
    turns, detail = kept.turns(), kept.leading["detail"]
    return {turns[place].index: after - before for place, before, after in zip(detail["places"], [0.0, *detail["trail"]], detail["trail"])}


def groups(kept: au.Authentication, moved: dict[int, float]) -> list[dict]:
    """The responses by kind, each on a row with how far it moved the pointer. The numbers are the places they count in."""
    runs, found = sum(step["did"] == "ran" for step in kept.record), {}
    for place, copy in enumerate(kept.responses, start=1):
        kind = found.setdefault(copy["kind"], {"rows": [], "moved": []})
        if copy["index"] in moved:
            kind["moved"].append(moved[copy["index"]])
        kind["rows"].append({
            "place": place, "prompt": words.excerpt(words.shown(copy.get("prompt") or ""), PROMPT) or "This prompt has no saved text.",
            "text": words.excerpt(words.shown(copy.get("response") or ""), RESPONSE), "moved": _moved(moved.get(copy["index"])),
            "address": f"/authenticate/{kept.id}/responses/{place}?run={runs}"})  # another address after each run, so an open row is filled again
    return [{"key": kind, "name": words.KINDS.get(kind, words.KINDS[au.OTHER]), "rows": found[kind]["rows"],
             "moved": _moved(sum(found[kind]["moved"]) if found[kind]["moved"] else None)}
            for kind in sorted(found, key=lambda kind: KINDS.index(kind) if kind in KINDS else len(KINDS))]


def _moved(points: float | None) -> dict | None:
    """How far one response or all of a kind moved the pointer, and to which side. None for what no mechanism has read."""
    return None if points is None else {"points": words.points(points), "side": "up" if points > 0 else "down" if points < 0 else ""}


def opened(copy: dict, again: Again | None, moved: float | None) -> dict:
    """One response in full, with how it was asked for and, once it was read, what the real model says to the same prompt."""
    count = next((step.count for step in again.steps if step.turn.index == copy["index"]), None) if again else None
    settings = ", ".join(f"{words.shown(key).replace('_', ' ')} {words.shown(value, key)}" for key, value in (copy.get("settings") or {}).items())
    counts = [(copy.get("prompt_tokens"), "in the prompt"), (copy.get("completion_tokens"), "in the response"), (copy.get("reasoning_tokens"), "of thinking")]
    counted = words.several([f"{words.number(count)} tokens {where}" if not place else f"{words.number(count)} {where}"
                             for place, (count, where) in enumerate((count, where) for count, where in counts if count is not None)])
    listed = records.probability_bars([["", None, [[word, value] for word, value in (copy.get("first_token") or {}).items()]]])
    likely = sorted(listed[0]["options"], key=lambda one: -one["percent"])[:LISTED] if listed else []
    return {
        "prompt": words.shown(copy.get("prompt") or "").strip() or "This prompt has no saved text.", "text": words.shown(copy.get("response") or "").strip(),
        "thinking": words.shown(copy.get("reasoning") or "").strip(),
        "facts": [(name, value) for name, value in (("Sent with", settings), ("The host counted", counted), ("It ended with", words.shown(copy.get("finish") or ""))) if value],
        "likely": [{"word": words.shown(one["token"]), "share": round(one["percent"], 1)} for one in likely],
        "beside": response_view(again, count, Links("")) if count else None, "moved": _moved(moved),
    }


# the mechanisms -------------------------------------------------------------------------------
def _beside(one: au.Offered, offered: list[au.Offered]) -> str:
    """The other text audits that this one decides together with. They share a line, and the one that stands highest speaks for all of them."""
    audit = lambda other: other.line and other.reads and SCALE in other.choice.mechanism.methods
    return words.several([other.choice.mechanism.name for other in offered if audit(one) and audit(other) and other is not one])


def rows(kept: au.Authentication, offered: list[au.Offered], costs: dict[str, str]) -> list[dict]:
    """Every mechanism with what it can read, where it runs, what it costs and what it found. One that has read every response is done.
    `costs` says it for each program of the config."""
    last = max(at for at, step in enumerate(kept.record) if step["did"] == "sent")
    done = {name for step in kept.record[last:] if step["did"] == "ran" for name in step["mechanisms"]}
    parts, total, found, several = {}, len(kept.responses), [], len(kept.lines) > 1
    alone = not any(one.reads and SCALE in one.choice.mechanism.methods for one in offered)  # nothing but a program can decide
    for part in kept.parts:
        parts.setdefault(part["mechanism"], []).append(part)
    for one in offered:
        mechanism, mine = one.choice.mechanism, parts.get(one.choice.mechanism.id, [])
        over = bool(one.reads) and mechanism.name in done  # it stops where the pointer reaches a line, so it may have read fewer than it can
        read = f"Read {words.number(max(part['answers'] or 0 for part in mine))}" if over and mine else f"Reads {words.number(one.reads)}"
        found.append({
            "id": mechanism.id, "name": mechanism.name, "what": mechanism.what,
            "decides": one.decides, "tag": f"Decides at {words.far(one.line)} {UNIT}" if several and one.line else "Decides" if one.decides else "Note",
            "cost": words.shown(costs.get(mechanism.id, "free")), "beside": _beside(one, offered) if several else "",
            "reads": f"{read} of {words.number(total)}" if one.reads else "",
            "why": "" if one.reads else one.choice.why or "It can read none of these responses.",
            # A program can take long, so it waits for a tick where a text audit can decide without it.
            "done": over, "on": bool(one.reads) and (bool(mine) if kept.parts else mechanism.on and (alone or one.choice.how != programs.METHOD)),
            "said": [words.finding(part, UNIT, beside=several or not one.decides) for part in mine]})
    return sorted(found, key=lambda row: (not row["reads"], not row["decides"]))


def beyond(path: Path | None, responses: list[dict], here: set[str]) -> dict | None:
    """What the guide lists beside the mechanisms of OIV, with what these responses hold for each. None without a guide.
    `here` holds the ids of the programs that OIV can run now."""
    if path is None:
        return None
    try:
        listed = guide.load(path)
    except guide.GuideError as error:
        return {"trouble": words.shown(str(error)), "rows": []}
    left = [one for one in listed if one.id not in here]
    if listed and not left:
        return None
    held, found = [guide.holds(copy) for copy in responses], []
    for one in left:
        count, lacks = guide.reads(one, held)
        prompts = [guide.PROMPTS[need] for need in one.needs if need in guide.PROMPTS]
        found.append({**words.listed(one), "key": (bool(lacks), bool(prompts), -count, one.gives != guide.DECIDES), "why": (
            f"These responses lack {words.several([guide.HOLDS[need] for need in lacks])}." if lacks else f"It reads only responses to {words.several(prompts)}." if prompts
            else "Every response holds what it needs." if count == len(held) else "No response holds all it needs." if not count
            else f"{words.number(count)} of {words.number(len(held))} responses hold what it needs.")})
    return {"trouble": "", "rows": sorted(found, key=lambda row: row["key"])}


def pointer(kept: au.Authentication, found: dict[str, list[dict]]) -> dict | None:
    """The finding that the scale on top draws. While a run goes on, `found` holds what it has found so far."""
    live = [part for parts in found.values() for part in parts]
    return replace(kept, parts=[*(part for part in kept.parts if part["mechanism"] not in found), *live]).leading


def request_view(kept: au.Authentication, library: Library, job, trouble: str, listed: Path | None = None) -> dict:
    """Everything the pane beside the responses shows."""
    running, costs = job is not None and job.busy, {program.id: program.cost for program in library.config.programs}
    offered = [] if kept.state == au.DONE else rows(kept, au.mechanisms(library, kept), costs)
    sent, outcome, shown = _sent(kept), kept.outcome, pointer(kept, job.view.get("found", {}) if running else {})
    follows = f"{words.shown(shown['name'])}, which {'reached' if shown['outcome'] in (MATCH, DIFFERS) else 'stands closest to'} its line" if shown and len(kept.lines) > 1 else ""
    left = min(sent["of"] - sent["count"], au.MOST)
    asks = kept.state == au.OPEN and outcome == UNCLEAR and left > 0
    waiting = [row for row in offered if row["reads"] and not row["done"]]
    return {
        "id": kept.id, "model": words.shown(kept.model) or "Not named", "state": kept.state, "running": running, "trouble": trouble,
        "said": job.said if running else "", "answers": job.view.get("answers", 0) if running else 0, "total": job.view.get("total", 0) if running else 0,
        "scale": chart.scale(shown, unit=UNIT), "follows": follows, "sent": f"{words.number(len(kept.responses))}, {words.several(list(dict.fromkeys('picked ' + step['how'] for step in kept.record if step['did'] == 'sent')))}",
        "trusted": library.trusted().name, "against": words.several([words.shown(one["label"]) for one in kept.references]),
        "rows": offered, "beyond": beyond(listed, kept.responses, set(costs)) if kept.state != au.DONE else None, "can_run": bool(waiting), "ready": any(row["on"] for row in waiting), "outcome": outcome, "decided": outcome != UNCLEAR,
        "result": kept.record[-1]["outcome"] if kept.state == au.DONE else "", "report": kept.report,
        "ask": {"count": min(kept.more, left), "most": left} if asks else None,
        "waits": words.plural(kept.record[-1]["count"], "more response") if kept.state == au.ASKED else "",
        "history": words.history(kept.record, UNIT),
    }


def add(app: FastAPI, studio: Studio) -> None:
    readings, said = Kept(KEPT), {}  # `said` holds what a press led to and the next page has to tell, by request

    def book() -> au.Authentications:
        return au.Authentications(studio.home)

    def again_of(library: Library, kept: au.Authentication) -> Again | None:
        return readings.once((kept.id, len(kept.record)), lambda: _again(library, kept))

    def draw(request: Request, now: Now, kept: au.Authentication | None = None, run: str = ""):
        context = {"groups": cards(book().all()), "opened": kept.id if kept else "", "a": None, "kinds": []}
        if kept is not None:
            job = studio.jobs.get(run) if run else None
            job = job if job is not None and (job.kind, job.about) == ("authenticate", kept.id) else None
            trouble = said.pop(kept.id, "")
            if job is not None and job.state == "failed":
                trouble = trouble or (str(job.error) if isinstance(job.error, au.Refused) else f"The run stopped. {words.sentence(words.shown(str(job.error)))}")
            context.update(a=request_view(kept, now.library, job, trouble, studio.guide), kinds=groups(kept, moves(kept, again_of(now.library, kept))))
        return studio.page(request, "authenticate.html", place="authenticate", title=context["a"]["model"] if kept else "Authenticate", **context)

    @app.get("/authenticate")
    def every(request: Request):
        now, waiting = studio.taken(request)
        return waiting or draw(request, now)

    @app.get("/authenticate/{id}")
    def one(request: Request, id: str, run: str = ""):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        kept = book().load(id)
        return draw(request, now, kept, run) if kept else studio.not_found(request, "request", BACK)

    @app.get("/authenticate/{id}/responses/{place}")
    def response(id: str, place: str):
        now, at = studio.now(), whole(place)
        kept = book().load(id) if now.workspace else None
        if kept is None or at is None or not 1 <= at <= len(kept.responses):
            return PlainTextResponse("No such response.", status_code=404)
        copy = kept.responses[at - 1]
        if kept.kind == opencode.KIND:
            message = message_view(opencode.Exchange(copy["index"], None, copy["prompt"], au.steps(copy)))
            return studio.part("message.html", m={**message, "text": words.shown(copy["prompt"])})
        again = again_of(now.library, kept)
        return studio.part("submitted.html", s=opened(copy, again, moves(kept, again).get(copy["index"])), unit=UNIT)

    def press(request: Request, id: str, act) -> RedirectResponse:
        """Does what a button is for and goes back to the request. What the request does not allow is told on its page."""
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        if book().load(id) is None:
            return studio.not_found(request, "request", BACK)
        try:
            address = act(now)
        except au.Refused as refused:
            address, said[id] = None, str(refused)
        return RedirectResponse(address or f"/authenticate/{id}", status_code=303)

    @app.post("/authenticate/{id}/run")
    def run(request: Request, id: str, sent=Depends(form)):
        def act(now: Now) -> str:
            chosen = set(sent.getlist("mechanism"))
            if not chosen:
                raise au.Refused(NOTHING)
            book().need(id)
            job = studio.jobs.start("authenticate", id, lambda job: au.run(now.library, book(), id, chosen, job), chosen=chosen)
            return f"/authenticate/{id}?run={job.id}"
        return press(request, id, act)

    @app.post("/authenticate/{id}/ask")
    def ask(request: Request, id: str, sent=Depends(form)):
        def act(now: Now) -> None:
            last, count = _sent(book().need(id)), whole(sent.get("count", ""))
            left = last["of"] - last["count"]
            if count is not None and left < count <= au.MOST:
                raise au.Refused(f"The session holds {words.number(left)} more.")
            book().ask(id, count or 0)
        return press(request, id, act)

    @app.post("/authenticate/{id}/end")
    def end(request: Request, id: str, sent=Depends(form)):
        def act(now: Now) -> None:
            book().end(id, sent.get("outcome", ""), studio.reports, {program.id: words.shown(program.name) for program in now.library.config.programs})
        return press(request, id, act)

    @app.post("/authenticate/{id}/forget")
    def forget(request: Request, id: str):
        return press(request, id, lambda now: book().forget(id) or "/authenticate")
