"""What a program on this machine is told about the guarded host. It is no page, and a program reads it.

The plugin for OpenCode asks this address before it lets a call go, and while a call is on its
way. The answer says how the guarded host stands in one sentence, and gives a stamp that
changes when there is something new to tell. It holds no prompt, no answer and no key.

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
from oiv.gate import Gate, Rule, Standing
from oiv.home import Home
from oiv.library import Library
from oiv.reports import Reports
from oiv.studio import words
from oiv.studio.core import Studio
from oiv.verify import DIFFERS, MATCH

ADDRESS = "/live/standing"
MARK = 1  # tells a program that this studio answers, and in this form
STARTING = {"state": "starting", "kind": "info", "stamp": "starting", "said": "The studio is still reading its files."}


def told(gate: Gate, library: Library, page: str) -> dict:
    """How the guarded host stands: a state, the kind of notice it is worth, a stamp and one sentence."""
    rule = gate.rule
    if rule is None:
        return {"state": "off", "kind": "info", "stamp": "off", "said": f"No host is guarded, so every call passes through. Open {page} to choose one."}
    standing, listing, asked = gate.standing, gate.listing(rule), gate.verifying is not None
    host = words.shown(listing.host if listing else rule.tag)
    state, kind, said = _now(rule, standing, asked, "" if asked else _wait(gate, rule, standing), host, page, library)
    # a call that went through changes the count and is no news, so the count is no part of the stamp
    return {"state": state, "kind": kind, "stamp": "|".join((rule.model, rule.tag, state, standing.report, str(standing.at or ""))), "said": said}


def _wait(gate: Gate, rule: Rule, standing: Standing) -> str:
    """The gate's own sentence on when the host can be asked again, where the next call would have it asked and it may not be
    yet. A host that could not be verified waits a while, and so does every host once verifying cost what the rule allows."""
    passes = standing.allowed or standing.outcome == MATCH
    due = standing.since >= rule.every if passes else not standing.outcome or bool(standing.trouble)
    return gate.not_before(rule, standing) if due else ""


def _now(rule: Rule, standing: Standing, asked: bool, wait: str, host: str, page: str, library: Library) -> tuple[str, str, str]:
    """The state, the kind of notice and the sentence. They follow what the gate does with the next call."""
    passes = standing.allowed or standing.outcome == MATCH
    failed = bool(standing.outcome) and not passes
    why = f"{host} did not pass" if standing.outcome == DIFFERS else f"{host} could not be verified{' again' if passes and wait else ''}"
    if asked:
        waits = rule.hold and (not standing.outcome or standing.trouble) and not standing.allowed
        again = " again" if standing.outcome else ""
        return "verifying", "info", (f"{host} is being asked. A call that comes now waits for the result." if waits else
                                     f"{host} is being asked again. Its calls stay held back until it passes." if failed and rule.hold else
                                     f"{host} is being asked{again}. Calls go on in the meantime.")
    if not (wait and rule.hold):  # with a wait, nothing says any more that the host passes, and nobody is asked with the next call
        if standing.allowed:
            return "allowed", "warning", f"You let {host} through until its next verification."
        if not standing.outcome:
            return "none", "info", (f"{host} is asked before it is paid. The first call waits for the result." if rule.hold else
                                    f"{host} is asked with the first call. Calls go on in the meantime.")
        if standing.outcome == MATCH:
            return "passed", "success", f"{host} passes.{_seen(library, standing.report)}"
        if not rule.hold:
            return "told", "warning", f"{why}. Its calls still go through, since you chose to be told only."
    more = "".join(f" {words.shown(one)}" for one in (standing.trouble, wait) if one)
    return "held", "error", f"{why}, so its calls are held back.{more} Open {page} to see why."


def _seen(library: Library, report_id: str) -> str:
    """What the report behind a result saw, in its own words, or nothing when the report is gone."""
    report = Reports(library.home).load(report_id) if report_id else None
    try:
        return f" {words.conclusion(report)}" if report else ""
    except (KeyError, TypeError, AttributeError):  # a report that somebody changed by hand
        return ""


def add(app: FastAPI, studio: Studio) -> None:
    opencode_config.in_studio(lambda: studio.home)  # a press of Connect OpenCode keeps this studio's side of the secret there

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
