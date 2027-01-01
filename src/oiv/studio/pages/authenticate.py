"""Authenticate. The samples somebody picked, as pictures on a sheet, and the mechanisms that can read them.

A picture shows the shape of a sample and none of its words. Nothing runs here yet, and nothing
leaves this computer.
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

from oiv import catalog, samples
from oiv.studio import tiles, words
from oiv.studio.core import Studio, whole
from oiv.studio.pages.sessions import closer
from oiv.studio.pages.settings import KEYS

ICONS = {catalog.HERE: "laptop", catalog.KEY: "key", catalog.EXPERT: "chip"}
STRIP = 4  # pictures on a card


def sample_of(kept: samples.Set, copy: dict) -> samples.Sample:
    """A copy in the shape a session's own samples have."""
    return samples.Sample(copy["id"], 0, copy["kind"], copy["after"], kept.model, kept.provider, copy["prompt"], samples.part(copy), samples.part(copy, "before"))


def card(kept: samples.Set) -> dict:
    """A card of the list, with a picture of each kind until the strip is full."""
    held = [sample_of(kept, copy) for copy in kept.samples]
    first = list({one.fits[0]: one for one in reversed(held)}.values())[::-1]
    return {"id": kept.id, "name": words.shown(kept.title) or "No name", "coding": kept.coding, "pictures": [tiles.tile(one)["picture"] for one in (first + held)[:STRIP]],
            "line": ", ".join((words.short_model(kept.model) or "Not named", words.plural(len(held), "sample"), words.minute(kept.at)))}


def groups(held: list[samples.Sample]) -> list[dict]:
    """The mechanisms under who can run them, each with how many of the samples it reads."""
    return [{"where": where, "name": name, "said": said, "icon": ICONS[where], "mechanisms": [
        {"id": one.id, "name": one.name, "what": one.what, "reads": " ".join(one.reads), "count": f"Reads {sum(bool(set(one.reads) & set(s.fits)) for s in held)} of {len(held)}"}
        for one in catalog.CATALOG if one.where == where]} for where, name, said in catalog.GROUPS]


def add(app: FastAPI, studio: Studio) -> None:
    def sets() -> samples.Sets:
        return samples.Sets(studio.home)

    def draw(request: Request, kept: samples.Set | None):
        held, view = [], None
        if kept is not None:
            held = [sample_of(kept, copy) for copy in kept.samples]
            view = {"id": kept.id, "name": words.shown(kept.title) or "No name", "model": words.short_model(words.shown(kept.model)) or "no model", "coding": kept.coding, "key": any(studio.home.has_key(name) for name in KEYS),
                    "samples": [{**tiles.tile(one), "label": samples.NAMES[one.kind]} for one in held]}
        return studio.page(request, "authenticate.html", place="authenticate", title=view["name"] if view else "Authenticate",
                           cards=[card(one) for one in sets().all()], a=view, groups=groups(held) if view else [])

    @app.get("/authenticate")
    def every(request: Request):
        now, waiting = studio.taken(request)
        newest = None if waiting else next(iter(sets().all()), None)
        return waiting or (RedirectResponse(f"/authenticate/{newest.id}", status_code=303) if newest else draw(request, None))

    @app.get("/authenticate/{id}")
    def one(request: Request, id: str):
        now, waiting = studio.taken(request)
        kept = sets().load(id)
        return waiting or (draw(request, kept) if kept else studio.not_found(request, "authentication", ("/authenticate", "Authenticate")))

    @app.get("/authenticate/{id}/samples/{place}")
    def sample(id: str, place: str):
        """One sample in full, from its copy, for whoever wants to look closer."""
        kept, at = sets().load(id), whole(place)
        if kept is None or at is None or at >= len(kept.samples):
            return PlainTextResponse("This sample is gone. Reload the page.", status_code=404)
        found = sample_of(kept, kept.samples[at])
        return studio.part("closer.html", s=closer(tiles.tile(found), found.prompt, found.part, found.before), picks=False)

    @app.post("/authenticate/{id}/forget")
    def forget(request: Request, id: str):
        sets().forget(id)
        return RedirectResponse("/authenticate", status_code=303)
