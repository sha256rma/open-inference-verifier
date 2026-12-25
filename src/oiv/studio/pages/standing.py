"""What a program on this machine hears about Guardrails. It is no page, and a program reads it.

The plugin for OpenCode asks this address before it lets a call go, and while a call is on its
way. The answer speaks about the model whose call came last, in one sentence, and gives a stamp
that changes when there is something new to tell. It holds no prompt, no answer and no key.

Another program could take the studio's port while the studio is off and answer in its place.
So the plugin sends a number it made up, and a studio that connected OpenCode answers with a
proof that only their shared secret gives (`opencode_config.proof`). The plugin lets no call
go without it.
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from oiv import opencode_config
from oiv.config import ConfigError, load_config
from oiv.gate import Gate
from oiv.home import Home
from oiv.library import Library
from oiv.reports import Reports
from oiv.studio import words
from oiv.studio.core import Studio

ADDRESS = "/live/standing"
MARK = 1  # tells a program that this studio answers, and in this form
STARTING = {"state": "starting", "kind": "info", "stamp": "starting", "said": "The studio is still reading its files."}


def told(gate: Gate, library: Library, page: str) -> dict:
    """What Guardrails do with the next call of the last model: a state, the kind of notice it is worth, a stamp and one sentence."""
    if not gate.on:
        return {"state": "off", "kind": "info", "stamp": "off", "said": f"Guardrails are off, so every call goes on as it is. Open {page} to turn them on."}
    model = gate.last
    if not model:
        return {"state": "on", "kind": "info", "stamp": "on", "said": "Guardrails are on. The first call of a model starts its verification."}
    name = words.short_model(model)
    blocker = "" if gate.choices(model) else gate.blocker(model)
    if blocker and gate.of(model).allowed:
        return {"state": "allowed", "kind": "warning", "stamp": f"{model}|allowed", "said": f"You let the calls of {name} through without a verification."}
    if blocker:
        held = f"The verification of {name} cannot run. {words.shown(blocker)}"
        return {"state": "held", "kind": "error", "stamp": f"{model}|held|{held}", "said": f"{held} Its calls are held back. Open {page} to see why."}
    if not gate.choices(model):
        return {"state": "unverified", "kind": "warning", "stamp": f"{model}|unverified",
                "said": f"No verification exists for {name} yet, so its calls go on as they are. Open {page} to build one."}
    state, job, listing = gate.of(model), gate.verifying(model), gate.in_use(model)
    if job is not None:
        host = words.shown(job.view.get("host") or "a host")
        return {"state": "verifying", "kind": "info", "stamp": f"{model}|verifying|{host}",
                "said": f"Verifying {host} for {name}. A call that comes now waits for the result."}
    if state.allowed:
        return {"state": "allowed", "kind": "warning", "stamp": f"{model}|allowed", "said": f"You let the calls of {name} through without a verification."}
    if listing is not None:
        standing = state.hosts[listing.tag]
        return {"state": "verified", "kind": "success", "stamp": "|".join((model, "verified", listing.tag, standing.report, str(standing.at))),
                "said": f"{name} through {words.shown(listing.host)} is verified.{_seen(library, standing.report)}"}
    if state.held:
        held = words.shown(state.held)
        return {"state": "held", "kind": "error", "stamp": f"{model}|held|{held}", "said": f"{held} Its calls are held back. Open {page} to see why."}
    return {"state": "none", "kind": "info", "stamp": f"{model}|none", "said": f"The next call of {name} starts its verification and waits for the result."}


def _seen(library: Library, report_id: str) -> str:
    """What the report behind a result saw, in its own words, or nothing when the report is gone."""
    report = Reports(library.home).load(report_id) if report_id else None
    try:
        return f" {words.conclusion(report)}" if report else ""
    except (KeyError, TypeError, AttributeError):  # a report that somebody changed by hand
        return ""


def add(app: FastAPI, studio: Studio) -> None:
    def home() -> Home | None:
        """The data folder, which is known from the config while the studio still reads its files."""
        if studio.library is not None:
            return studio.library.home
        try:
            return Home(load_config(studio.config_path).data)
        except (ConfigError, OSError):
            return None

    def proved(request: Request, nonce: str) -> dict:
        """The proof for a number the plugin made up, for the port this studio really listens on. A request can name any port."""
        kept, listens = home(), request.scope.get("server")
        port = listens[1] if listens else None
        proof = opencode_config.proof(kept, nonce, port) if kept is not None and isinstance(port, int) else None
        return {"proof": proof} if proof else {}

    @app.get(ADDRESS)
    def standing(request: Request, nonce: str = "") -> JSONResponse:
        page = f"{request.base_url}live"
        library = studio.library
        found = told(request.app.state.gate, library, page) if library is not None else STARTING
        return JSONResponse({"oiv": MARK, "page": page, **found, **proved(request, nonce)})
