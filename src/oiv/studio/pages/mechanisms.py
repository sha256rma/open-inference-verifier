"""Verification mechanisms. Who is trusted for the real model's answers, what a session can be verified with, and the references behind it."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from oiv import guide, weights
from oiv.config import ConfigError
from oiv.evidence import LINE
from oiv.fetch import FetchError, fetch, usable
from oiv.home import HomeError
from oiv.hub import HubError
from oiv.library import OWN, PROOF, STANDARD, Held, Library, Mechanism, Trusted, proof_id
from oiv.studio import words
from oiv.studio.core import Now, Studio, form
from oiv.verify import NOTES, SCALE, line_of
from oiv.wire import WireError

KINDS = {"maker-api": "The maker's own service", "trusted-host": "A host somebody trusts", "own-gpu": "Official weights on a GPU"}
MODELS = 3  # how many models are named in a row before the rest are counted
FETCH = "fetch"  # the kind of work that brings the references of a source here
_VERSION = re.compile(r"[^/@\s]+/[^/@\s]+@[0-9a-f]{40,64}")  # how a reference names the exact files that ran


def _read(library: Library, held: list[Held]) -> dict:
    """What each reference holds, by its id. One that cannot be read is left out, and its card says why."""
    found = {}
    for one in held:
        try:
            found[one.id] = library.info(one.id)
        except ConfigError:
            continue
    return found


def _models(now: Now, mechanism: Mechanism, held: list[Held], read: dict) -> dict:
    """The models a mechanism can be used for, the first few by name. A proof can be about any model, so those that have one are named."""
    if mechanism.methods == (PROOF,):
        names = list(dict.fromkeys(words.short_model(s.claimed_model) for s in now.workspace.sessions if proof_id(s.source) == mechanism.id and s.claimed_model))
    elif mechanism.reference is not None:
        names = [words.short_model(mechanism.model)] if mechanism.model else []
    else:
        names = list(dict.fromkeys(words.short_model(h.model) for h in held if h.id not in read or read[h.id].usable.get(mechanism.methods[0])))
    return {"first": names[:MODELS], "rest": names[MODELS:]}


def _set(mechanism: Mechanism) -> dict:
    """What somebody set in place of the usual. The line of the text audit in points, and if a note has a mark of its own."""
    line = line_of(mechanism.marks) if SCALE in mechanism.methods else LINE
    return {"line": f"{line:g}" if line != LINE else "", "marked": any(method in mechanism.marks for method in mechanism.methods if method in NOTES)}


def _programs(library: Library) -> list[dict]:
    """The programs of the config. Nothing here changes them, so their rows hold nothing to press."""
    found = []
    for program in library.config.programs:
        needs, models = words.several([guide.HOLDS[need] for need in program.needs]), [words.short_model(model) for model in program.models]
        gives = "This mechanism decides." if program.gives == guide.DECIDES else "It gives a note and decides nothing."
        found.append({"id": program.id, "name": words.shown(program.name), "what": f"{words.sentence(words.shown(program.looks_for))} {gives}",
                      "needs": f"{needs[:1].upper()}{needs[1:]}", "source": "Named in your config", "models": {"first": models[:MODELS], "rest": models[MODELS:]},
                      "line": "", "marked": False, "fixed": True})
    return found


def _rows(now: Now, trusted: Trusted) -> list[dict]:
    library = now.library
    held = library.references(trusted)
    read = _read(library, held)
    return [{"id": m.id, "name": m.name, "what": m.what, "needs": m.needs, "source": m.source.name, "on": m.on, "own": m.reference is not None,
             **_set(m), "reference": m.reference, "models": _models(now, m, held, read), "fixed": False} for m in library.mechanisms()] + _programs(library)


def _sources(studio: Studio, library: Library, trusted: Trusted) -> list[dict]:
    found = []
    for source in library.sources():
        count, job = len(library.references(source)), studio.jobs.latest(FETCH, source.id)
        text = words.plural(count, "reference") if count or source.kind != "own" else "References you build here"
        found.append({"id": source.id, "name": source.name, "text": text, "kind": source.kind, "chosen": source.id == trusted.id,
                      "busy": bool(job and job.busy), "trouble": _in_a_page(job.error) if job and job.error else ""})
    return found


def _in_a_page(error: Exception) -> str:
    """Why nothing could be fetched. The command line has the same words, and there they tell to run a command again."""
    said = words.shown(str(error)) if isinstance(error, (FetchError, HomeError)) else words.shown(f"{type(error).__name__}: {error}")
    return said.replace("Run the command again", "Fetch again").replace("run the command again", "fetch again")


def _added(sent) -> tuple[dict, str]:
    """The source a form names, and what is missing in it."""
    name, address, token = (sent.get(field, "").strip() for field in ("name", "address", "token"))
    if not address:
        return {"name": name, "address": address}, "Type the address of the source."
    try:
        usable(address)
    except FetchError as error:
        return {"name": name, "address": address}, str(error)
    return {"name": name or urlsplit(address).hostname, "address": address, "token": token}, "" if token else "Type the token the source gave you."


def _guide(path: Path | None, here: set[str]) -> dict | None:
    """The mechanisms that OIV cannot run yet. None without a list of them, or when programs of the config, whose ids are `here`, run them all."""
    if path is None:
        return None
    try:
        listed = guide.load(path)
    except guide.GuideError as error:
        return {"rows": [], "trouble": words.shown(str(error))}
    left = [words.listed(one) for one in listed if one.id not in here]
    return {"rows": left, "trouble": ""} if left or not listed else None


def _references(library: Library) -> list[dict]:
    held = library.references()
    read = _read(library, held)
    return [{"id": h.id, "model": words.short_model(h.model), "label": h.label[:1].upper() + h.label[1:], "kind": KINDS.get(h.kind) or words.shown(h.kind),
             "source": h.source.name, "reasoning": h.id in read and read[h.id].reasoning} for h in held]


def _card(library: Library, held: Held) -> dict:
    """What identifies a reference, and what it can be used for."""
    info = library.info(held.id)
    honest = info.facts.get("honest_answers") or []
    return {
        "id": held.id, "model": words.shown(info.model), "label": info.label, "kind": KINDS.get(info.kind) or words.shown(info.kind), "source": held.source.name,
        "own": held.source.kind == OWN, "holds": f"{words.plural(info.facts.get('answers') or 0, 'response')} to {words.plural(len(info.questions), 'prompt')}",
        "honest": f"{words.plural(len(info.honest_digests), 'honest run')} with {words.plural(sum(honest), 'response')}" if info.honest_digests else "",
        "reasoning": "On" if info.reasoning else "Off", "fingerprint": info.run_digest, "weights": words.shown(info.weights or ""),
        "methods": [{"name": STANDARD[method][0], "usable": bool(info.usable.get(method))} for method in STANDARD],
        "used": [m.name for m in library.mechanisms() if m.reference == held.id], "official": _official(library, info),
    }


def _named(info) -> str:
    """What the official files of a reference's model are looked up by. A reference made on a GPU says which version ran."""
    return info.weights if info.weights and _VERSION.fullmatch(info.weights) else info.model


def _official(library: Library, info) -> dict | None:
    found = weights.kept(library.home, _named(info))
    return found and {"text": f"{found.repo}, {words.plural(found.files, 'file')}, {words.size(found.size)}", "version": found.revision,
                      "fingerprint": found.fingerprint, "at": words.when(found.read_at)}


def add(app: FastAPI, studio: Studio) -> None:
    def show(request: Request, adding: dict | None = None, trouble: str = "", status: int = 200) -> HTMLResponse:
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        library, tab, asked = now.library, "mechanisms", request.query_params.get("tab")
        listed = _guide(studio.guide, {program.id for program in library.config.programs})
        if asked == "references" or asked == "guide" and listed:
            tab = asked
        trusted = library.trusted()
        return studio.page(request, "mechanisms.html", place="mechanisms", title="Verification mechanisms", status=status, tab=tab, trouble=trouble,
                           adding=adding, sources=_sources(studio, library, trusted), rows=_rows(now, trusted), references=_references(library),
                           usual=f"{LINE:g}", guide=listed)

    def bring(library: Library, source: Trusted) -> None:
        """Fetches the references of a source that was added here, and trusts it once they are there."""
        def work(job):
            job.tell(f"Fetching the references of {source.name}")
            fetch(source.address, library.home.place("keys", source.id), library.home.place("sources", source.id))
            _read(library, library.references(source))  # it takes a moment the first time, and the page would wait for it
            library.trust(source.id)
        studio.jobs.start(FETCH, source.id, work)

    @app.get("/mechanisms")
    def every(request: Request, add: str = ""):
        return show(request, {"name": "", "address": ""} if add == "source" else None)

    @app.post("/mechanisms/trust")
    def trust(request: Request, sent=Depends(form)):
        chosen = sent.get("source", "")
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        if chosen in {source.id for source in now.library.sources()}:
            now.library.trust(chosen)
        return RedirectResponse("/mechanisms", status_code=303)

    @app.post("/mechanisms/sources")
    def add_source(request: Request, sent=Depends(form)):
        """Adds somebody else who gives references, and fetches them. The token stays in a file only the owner can read."""
        given, trouble = _added(sent)
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        if trouble:
            return show(request, given, trouble, 400)
        source = now.library.add_source(given["name"], given["address"])
        try:
            now.library.home.save_key(source.id, given["token"])
        except HomeError:
            now.library.remove_source(source.id)
            return show(request, given, "That does not look like a token. Type one word with no spaces.", 400)
        bring(now.library, source)
        return RedirectResponse("/mechanisms", status_code=303)

    @app.post("/mechanisms/sources/{source_id}/{act}")
    def change_source(request: Request, source_id: str, act: str):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        back = ("/mechanisms", "Verification mechanisms")
        source = next((s for s in now.library.sources() if s.id == source_id and s.kind == "other"), None)
        if source is None or act not in ("fetch", "remove"):
            return studio.not_found(request, "source added here", back)
        if act == "fetch":
            bring(now.library, source)
            return RedirectResponse("/mechanisms", status_code=303)
        used = [m.name for m in now.library.mechanisms() if (m.reference or "").startswith(f"{source.id}/")]
        if used:
            return studio.notice(request, "You still use this source", [f"{' and '.join(used)} rests on a reference of it. Remove that first."], back=back,
                                 status=409, place="mechanisms")
        now.library.remove_source(source.id)
        return RedirectResponse("/mechanisms", status_code=303)

    # the references -----------------------------------------------------------------------
    @app.get("/mechanisms/references/{reference_id:path}")
    def reference(request: Request, reference_id: str):
        return open_card(request, reference_id)

    @app.post("/mechanisms/references/{reference_id:path}/weights")
    def look_up(request: Request, reference_id: str):
        """Looks up the files the maker published for a reference's model."""
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        if reference_id in {h.id for h in now.library.references()}:
            try:
                weights.read(now.library.home, _named(now.library.info(reference_id)))
                return RedirectResponse(f"/mechanisms/references/{quote(reference_id)}", status_code=303)
            except (WireError, HubError) as error:
                return open_card(request, reference_id, words.shown(str(error)))
            except ConfigError:
                pass  # its card says why it could not be loaded
        return open_card(request, reference_id)

    def open_card(request: Request, reference_id: str, trouble: str = "") -> HTMLResponse:
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        back = ("/mechanisms?tab=references", "References")
        held = next((h for h in now.library.references() if h.id == reference_id), None)
        if held is None:
            return studio.not_found(request, "reference", back)
        try:
            card = _card(now.library, held)
        except ConfigError as error:
            return studio.notice(request, "OIV could not load this reference", ["Mend it and reload this page."], detail=str(error), back=back,
                                 place="mechanisms", status=503)
        return studio.page(request, "reference.html", place="mechanisms", title=card["model"], status=502 if trouble else 200, card=card, back=back, trouble=trouble)

    @app.post("/mechanisms/references/{reference_id:path}/remove")
    def remove_reference(request: Request, reference_id: str):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        back = ("/mechanisms?tab=references", "References")
        if reference_id not in {h.id for h in now.library.references() if h.source.kind == OWN}:
            return studio.not_found(request, "reference made here", back)
        used = [m.name for m in now.library.mechanisms() if m.reference == reference_id]
        if used:
            return studio.notice(request, "You still use this reference", [f"{' and '.join(used)} rests on it. Remove that first."], back=back, status=409,
                                 place="mechanisms")
        now.library.remove_reference(reference_id)
        return RedirectResponse("/mechanisms?tab=references", status_code=303)

    # one mechanism ------------------------------------------------------------------------
    @app.post("/mechanisms/{mechanism_id}/{act}")
    def change(request: Request, mechanism_id: str, act: str, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        library = now.library
        mechanism = next((m for m in library.mechanisms() if m.id == mechanism_id), None)
        if mechanism is None or act not in ("switch", "remove", "usual") or act == "remove" and mechanism.reference is None:
            return studio.not_found(request, "mechanism", ("/mechanisms", "Verification mechanisms"))
        if act == "switch":
            library.switch(mechanism_id, bool(sent.get("on")))
        elif act == "remove":
            library.remove(mechanism_id)
        else:
            for method in mechanism.methods:
                library.set_mark(mechanism_id, method, None)
        return RedirectResponse("/mechanisms", status_code=303)
