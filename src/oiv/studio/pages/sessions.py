"""Sessions. Every session as a card, and the open one laid out as samples that a person can pick.

The page shows what a model did for each prompt, piece by piece. Somebody drags pieces into ten
frames, which say what kinds are needed, and sends them on to the Authenticate page. All of this
happens on this computer.
"""
from __future__ import annotations

import time
from collections import Counter, OrderedDict

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from oiv import samples
from oiv.sessions import opencode
from oiv.sessions.probe_runs import Session, SourceError
from oiv.studio import prose, tiles, transcript, words
from oiv.studio.core import Now, Studio, form, whole
from oiv.studio.pages.verification import CHOICE, SORTS, Opened, cards, choice, name_of, platforms_of

SHOWN = 240  # samples a page shows at first, and how many more each press adds
EACH = 6  # responses to one prompt of a run file that are shown
# What the frames say they need: the name, and a few words on what fits.
HINTS = {samples.TOOL: "A command or a search", samples.CODE: "A script, a file or a change", samples.AFTER_EDIT: "What it did next", samples.AFTER_ERROR: "How it went on",
         samples.LONG: f"{samples.WORDS} words or more", samples.SHORT: "A few sentences", samples.THINKING: "Its notes to itself"}
MISSING = {samples.TOOL: "tool calls", samples.CODE: "code", samples.AFTER_EDIT: "edits", samples.AFTER_ERROR: "errors", samples.LONG: "long responses", samples.SHORT: "short responses",
           samples.THINKING: "thinking"}
# Why each kind is there. spec/samples.md names the sources.
WHY = ((samples.TOOL, "Models differ in the tools they pick and in what they give them."), (samples.CODE, "Names, comments and layout differ from model to model."),
       (samples.AFTER_EDIT, "Some models test a change at once, and some move on."), (samples.AFTER_ERROR, "Each model has its own way out of trouble."),
       (samples.LONG, "Every word adds a little evidence, so long ones say most."), (samples.SHORT, "It costs little to ask the model's maker for one like it."),
       (samples.THINKING, "It runs long, and a host can cut it short to save money."))
ICONS = {samples.TOOL: "terminal", samples.CODE: "code", samples.AFTER_EDIT: "pencil", samples.AFTER_ERROR: "alert", samples.LONG: "page", samples.SHORT: "line",
         samples.THINKING: "thought", samples.ANY: "plus"}
SHORTER = {samples.TOOL: "Tool calls", samples.LONG: "Long", samples.SHORT: "Short"}  # names for the small buttons that narrow the page down
ASKED = 320  # letters of a prompt that stand above its samples


def ways(held: list[samples.Sample]) -> list[dict]:
    """The models of a session and the providers they came through, the one with the most samples first."""
    found = Counter((one.model, one.provider) for one in held)
    alone = len({provider for _, provider in found}) < 2
    return [{"model": model, "provider": provider, "name": ", ".join(filter(None, [words.short_model(model) or "Not named", "" if alone else words.shown(provider)])), "count": count}
            for (model, provider), count in found.most_common()]


def rows(session: Session, held: list[samples.Sample], most: int) -> tuple[list[dict], int]:
    """The samples under the prompt they answer, and how many of them the page leaves out for now."""
    groups: OrderedDict = OrderedDict()
    for one in held:
        groups.setdefault(one.place if session.kind == opencode.KIND else one.prompt, []).append(one)
    found, left, reached = [], most, 0
    for number, ones in enumerate(groups.values(), 1):
        if left <= 0:
            break
        kept = ones[:min(left, len(ones) if session.kind == opencode.KIND else EACH)]
        asked, left = words.shown(ones[0].prompt), left - len(kept)
        reached += len(kept if session.kind == opencode.KIND else ones)
        found.append({"number": number, "prompt": words.excerpt(asked, ASKED), "whole": asked if len(" ".join(asked.split())) > ASKED else "", "shots": [tiles.tile(one) for one in kept],
                      "more": len(ones) - len(kept) if session.kind != opencode.KIND else 0})
    return found, len(held) - reached


def frames_view(wanted: list[str]) -> list[dict]:
    """The ten frames as the page draws them. One that this session cannot fill says so and takes any sample."""
    return [{"kind": kind, "name": samples.NAMES[kind], "icon": ICONS[kind], "hint": HINTS[kind] if kind != samples.ANY else f"No {MISSING[meant]} here"}
            for kind, meant in zip(wanted, samples.FRAMES)]


def look(part: opencode.Part) -> list[dict]:
    """A part as the lines of a message, each opened."""
    line = transcript._tool(part) if part.kind == "tool" else transcript._thought(part) if part.kind == "reasoning" else {"kind": "text", "blocks": prose.blocks(words.shown(part.text))}
    return [line]


def closer(tile: dict, prompt: str, part: opencode.Part, before: opencode.Part | None) -> dict:
    """One sample as a person reads it in full."""
    return {"tile": tile, "prompt": words.shown(prompt), "flow": look(part), "before": look(before) if before else []}


def add(app: FastAPI, studio: Studio) -> None:
    opened, said = Opened(), {}

    def held_of(session: Session) -> list[samples.Sample]:
        return samples.of(session, opened.exchanges(session) if session.kind == opencode.KIND else opened.turns(session))

    def draw(request: Request, now: Now, session: Session | None = None) -> HTMLResponse:
        homes, query = platforms_of(now.workspace), request.query_params
        listed, platform, sort, coding = choice(request, homes)
        shown = [one for one in now.workspace.sessions if not coding or one.coding]
        context = {"days": cards(now.workspace, homes, platform, sort, time.time(), coding), "platforms": listed, "platform": platform, "sorts": SORTS, "sort": sort, "coding": coding,
                   "total": len(now.workspace.sessions), "shown": len(shown), "config": words.shown(str(now.workspace.config_path)), "opened": session.id if session else "", "session": None,
                   "from_opencode": any(source.adapter == opencode.KIND for source in now.workspace.config.sources)}
        title = "Sessions"
        if session is not None:
            held, trouble = [], said.pop(session.id, "")
            try:
                held = held_of(session)
            except SourceError as error:
                trouble = trouble or str(error)
            found = ways(held)
            at = whole(query.get("way", "")) or 0
            way = found[at] if at < len(found) else found[0] if found else None
            mine = [one for one in held if way and (one.model, one.provider) == (way["model"], way["provider"])]
            most = max(SHOWN, min(whole(query.get("show", "")) or 0, 20 * SHOWN))
            turns, left = rows(session, mine, most)
            name = name_of(now.workspace, session)[0]
            fits = Counter(kind for one in mine for kind in one.fits)
            context["session"] = {
                "id": session.id, "name": name, "project": words.shown(session.project or ""), "coding": session.coding, "error": words.shown(session.error or ""), "trouble": words.shown(trouble),
                "facts": [fact for fact in (words.short_model(way["model"]) if way and len(found) == 1 else "", words.when(session.updated or session.started)) if fact],
                "ways": found, "way": found.index(way) if way else 0, "turns": turns, "left": left, "next": most + SHOWN, "count": len(mine),
                "kinds": [{"kind": kind, "name": SHORTER.get(kind, samples.NAMES[kind]), "count": fits[kind]} for kind in dict.fromkeys(samples.FRAMES) if fits[kind]],
                "frames": frames_view(samples.frames(mine)), "least": samples.LEAST, "most": samples.MOST, "enough": len(mine) >= samples.LEAST}
            context["why"] = [{"name": samples.NAMES[kind], "icon": ICONS[kind], "text": text} for kind, text in WHY]
            title = name
        answer = studio.page(request, "sessions.html", place="sessions", title=title, **context)
        if "from" in query or "sort" in query:  # only what the program knows goes into the cookie, never the words of an address
            answer.set_cookie(CHOICE, f"{platform}.{sort}.{'' if coding else 'all'}", max_age=365 * 24 * 60 * 60, path="/", samesite="strict", httponly=True)
        return answer

    @app.get("/")
    def every(request: Request):
        now, waiting = studio.taken(request)
        return waiting or draw(request, now)

    @app.get("/sessions/{session_id}")
    def one(request: Request, session_id: str):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        session = now.workspace.session(session_id)
        return draw(request, now, session) if session else studio.not_found(request, "session")

    @app.get("/sessions/{session_id}/samples/{sample_id}")
    def sample(session_id: str, sample_id: str):
        """One sample in full, for the window that opens over the page."""
        now = studio.now()
        session = now.workspace.session(session_id) if now.workspace else None
        try:
            found = next((one for one in held_of(session) if one.id == sample_id), None) if session else None
        except SourceError as error:
            return PlainTextResponse(words.shown(str(error)), status_code=503)
        if found is None:
            return PlainTextResponse("This sample is gone. Reload the page.", status_code=404)
        return studio.part("closer.html", s=closer(tiles.tile(found), found.prompt, found.part, found.before), picks=True)

    @app.post("/sessions/{session_id}/authenticate")
    def authenticate(request: Request, session_id: str, sent=Depends(form)):
        """Keeps copies of the picked samples and opens them on the Authenticate page. Nothing leaves this computer."""
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        session = now.workspace.session(session_id)
        if session is None:
            return studio.not_found(request, "session")
        try:
            made = samples.Sets(studio.home).open(session, held_of(session), [one for one in sent.getlist("sample") if one], name_of(now.workspace, session)[0])
        except (samples.Refused, SourceError) as error:
            said[session_id] = str(error)
            return RedirectResponse(f"/sessions/{session_id}", status_code=303)
        return RedirectResponse(f"/authenticate/{made}", status_code=303)
