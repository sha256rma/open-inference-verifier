"""Guardrails. One switch, two settings, and one panel for each model in play.

The page says for each model which host gets its calls and what its answers match. It
connects OpenCode and shows a receipt for each call. The calls themselves take the way of
`passage.py`, and `gate.py` decides about each of them. No page view reads the router's list,
asks a host or opens any connection.
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from oiv import asking, hosts, opencode_config
from oiv.gate import ALLOWED, CAPS, DAY, EVERY, FAILED, HELD, HOUR, KIND, PAID, PASSED, STOPPED, Gate, blended
from oiv.gate import keyed
from oiv.pipeline import _model
from oiv.reports import Reports
from oiv.sessions import opencode
from oiv.studio import words
from oiv.studio.core import Now, Studio, form
from oiv.studio.pages.sessions import name_of
from oiv.studio.passage import AT, Passage
from oiv.verify import DIFFERS, MATCH, METHODS, UNCLEAR
from oiv.verifying import rounds

ADDRESS = "/live"
SHOWN = 60  # receipts in the table
COUNTED = 5000  # receipts behind the numbers over it
PACE = 1500  # milliseconds between two looks at the calls
MOST = 3  # panels on the page
LISTED = 5  # sessions a panel names
CHANGED = 30 * 60  # seconds since a session changed, for its model to be in play
NOW = 30  # seconds since a session changed, for it to be live now
STATES = {PAID: ("Paid", "good"), HELD: ("Held back", "bad"), PASSED: ("Not verified", ""), ALLOWED: ("Let through", ""), FAILED: ("Failed", ""),
          STOPPED: ("Stopped", "")}
SHOWS = {MATCH: "Matches", DIFFERS: "Differs", UNCLEAR: "Can't tell"}


def changed(session) -> float | None:
    """When a session last changed. Its program's own time comes first, since a long answer can still be on its way."""
    return session.updated if session.updated is not None else session.ended


def ago(seconds: float) -> str:
    minutes = int(max(0, seconds) // 60)
    return "just now" if minutes < 1 else f"{words.plural(minutes, 'minute')} ago" if minutes < 120 else f"{words.plural(minutes // 60, 'hour')} ago"


def in_play(sessions, receipts: list[dict], now: float) -> list[str]:
    """The models in play, newest first, by the name the router knows them by as far as it is known."""
    seen: dict[str, tuple[float, str]] = {}  # by the full name, since two makers can give a model the same short name
    for session in sessions:
        at = changed(session)
        if session.claimed_model and isinstance(at, (int, float)) and now - CHANGED <= at <= now + NOW:
            seen[keyed(session.claimed_model)] = max(seen.get(keyed(session.claimed_model), (0.0, "")), (at, session.claimed_model))
    for one in receipts:
        if isinstance(one.get("model"), str) and one["model"].strip() and now - HOUR <= one["at"]:
            seen[keyed(one["model"])] = max(seen.get(keyed(one["model"]), (0.0, "")), (one["at"], one["model"]))
    return [name for _, name in sorted(seen.values(), reverse=True)]


def sessions_of(sessions, model: str, now: float, name=lambda session: words.shown(session.title or "Untitled session")) -> list[dict]:
    """The sessions of a model that changed in the past 30 minutes, newest first. One that changed in the past 30 seconds is live now.

    A clock can run half a minute ahead of this one. A session dated further ahead than that did not change just now."""
    mine = sorted((s for s in sessions if _model(s.claimed_model) == _model(model) and isinstance(changed(s), (int, float))
                   and now - CHANGED <= changed(s) <= now + NOW), key=changed, reverse=True)
    return [{"id": s.id, "title": name(s), "live": now - changed(s) < NOW} for s in mine]


def cost_of(gate: Gate, library, model: str) -> float | None:
    """The most one verification of the cheapest host of a model costs, or None when that cannot be said."""
    ladder = gate.ladder(model)
    chosen = gate.choices(model)
    if not ladder or not chosen:
        return None
    plans = [asking.dearest(library, reference, ladder[0], model, [m for m in METHODS if any(m in c.mechanism.methods for c in mine)])
             for reference, mine in rounds(chosen)]
    return sum(plan.most for plan in plans)


def panel(gate: Gate, now: Now, model: str, at: float) -> dict:
    """What the page shows about one model in play."""
    name, library = words.short_model(model), now.library
    sessions = sessions_of(now.workspace.sessions, model, at, lambda session: name_of(now.workspace, session)[0])  # by the name on its card
    found = {"id": keyed(model), "name": model, "model": name, "sessions": sessions[:LISTED], "more": max(0, len(sessions) - LISTED), "build": "", "allow": False, "verify": False,
             "host": "", "said": "", "quiet": "", "hosts": [], "report": ""}
    blocker = "" if gate.choices(model) else gate.blocker(model)
    if blocker:
        allowed = gate.of(model).allowed
        return {**found, "state": "Not verified" if allowed else "Held", "kind": "", "allow": not allowed,
                "said": "You let its calls through without a verification." if allowed else f"The verification of {name} cannot run. {words.shown(blocker)}"}
    if not gate.choices(model):
        return {**found, "state": "Not verified", "kind": "", "said": f"No verification exists for {name} yet.", "build": f"/mechanisms/new?model={quote(model, safe='/')}"}
    state, job, listing = gate.of(model), gate.verifying(model), gate.in_use(model)
    standing = state.hosts.get(listing.tag) if listing else None
    kept = hosts.kept(library.home, model)
    rows = []
    for one in sorted(kept.listings if kept else [], key=lambda one: (blended(one), one.tag)):
        seen = state.hosts.get(one.tag)
        shows = "Cannot serve this call" if not one.up else "In use" if listing and one.tag == listing.tag else SHOWS.get(seen.outcome, "Not tried") if seen else "Not tried"
        rows.append({"host": words.shown(one.host), "prices": f"${one.prompt * 1e6:,.2f} and ${one.completion * 1e6:,.2f}", "state": shows,
                     "report": seen.report if seen else ""})
    found = {**found, "hosts": rows, "verify": job is None}
    if job is not None:
        return {**found, "state": "Verifying", "kind": "", "host": words.shown(job.view.get("host") or ""), "said": "A call that comes now waits for the result."}
    if state.allowed:
        return {**found, "state": "Not verified", "kind": "", "said": "You let its calls through without a verification."}
    if listing is not None:
        report = Reports(library.home).load(standing.report) if standing.report else None
        try:
            said = words.conclusion(report) if report else ""
        except (KeyError, TypeError, AttributeError):  # a report that somebody changed by hand
            said = ""
        left = max(1, gate.every - standing.since)
        return {**found, "state": "Verified", "kind": "match", "host": words.shown(listing.host), "said": said, "report": standing.report,
                "quiet": f"Verified {ago(at - standing.at)}. Next after {words.plural(left, 'more call')}."}
    if state.held:
        differs = any(one.outcome == DIFFERS and at - (one.at or 0) < DAY for one in state.hosts.values())
        return {**found, "state": "Held", "kind": "differs" if differs else "", "said": words.shown(state.held), "allow": True}
    return {**found, "state": "Not verified", "kind": "", "said": "Its next call starts a verification."}


def add(app: FastAPI, studio: Studio) -> None:
    gate = Gate(lambda: studio.library, studio.jobs)
    app.state.gate = gate
    app.mount(AT, Passage(gate, lambda: studio.library is not None))
    said: dict = {}  # what the last press could not do, for the page that comes after it

    def here(request: Request) -> str:
        """This studio's address as a program on this machine is given it."""
        return f"http://127.0.0.1:{request.url.port or 80}{AT}"

    def receipts(now: Now, found: list[dict]) -> tuple[list[dict], list[tuple[str, str]]]:
        """The newest receipts as rows, and the numbers over the table."""
        sources = [source.name for source in now.workspace.config.sources if source.adapter == opencode.KIND]
        titles = {session.id: words.shown(session.title) for session in now.workspace.sessions if session.title}
        rows = []
        for one in found[:SHOWN]:
            session = next((i for i in (opencode.id_of(source, str(one.get("session") or "")) for source in sources) if i in titles), "")
            name, kind = STATES.get(one["state"], (str(one["state"]), ""))
            tokens = lambda key: words.number(one[key]) if isinstance(one.get(key), int) else ""
            rows.append({"id": str(one.get("id")), "at": words.minute(one["at"]), "session": session, "title": titles.get(session, ""),
                         "host": words.shown(one.get("host") or one.get("answered_by") or ""), "model": words.short_model(one.get("model")), "in": tokens("tokens_in"),
                         "out": tokens("tokens_out"), "paid": words.dollars(one["dollars"]) if isinstance(one.get("dollars"), (int, float)) else "Not told",
                         "state": name, "kind": kind, "why": words.shown(one.get("why") or ""), "report": str(one.get("report") or "")})
        spent = sum(((r.get("asked") or {}).get("dollars") or 0) for r in Reports(now.library.home).all() if r.get("kind") == KIND)
        paid = [one for one in found if one["state"] in (PAID, STOPPED) and one.get("dollars")]
        return rows, [("Calls paid", words.number(len(paid))), ("Router reported for calls", words.dollars(sum(one["dollars"] for one in paid))),
                      ("Held back", words.number(sum(one["state"] == HELD for one in found))), ("Router reported for verifying", words.dollars(spent))]

    def back() -> RedirectResponse:
        return RedirectResponse(ADDRESS, status_code=303)

    @app.get(ADDRESS)
    def show(request: Request) -> HTMLResponse:
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        at, found = gate.clock(), gate.receipts(COUNTED)
        panels = [panel(gate, now, model, at) for model in in_play(now.workspace.sessions, found, at)[:MOST]]
        for p in panels:
            p["cost"] = None if p["build"] else cost_of(gate, now.library, p["name"])
            p["press"] = "Verify now" if p["cost"] is None else f"Verify now for at most ${p['cost']:,.2f}"
        costs = [p["cost"] for p in panels if p["cost"] is not None]
        rows, tiles = receipts(now, found)
        connected, address = opencode_config.state(here(request)), here(request)
        return studio.page(request, "live.html", place="live", title="Guardrails", on=gate.on, panels=panels, pace=PACE,
                           busy=any(p["state"] == "Verifying" for p in panels),
                           every=[{"count": count, "on": count == gate.every} for count in EVERY],
                           caps=[{"value": f"{cap:g}", "text": f"${cap:g}", "on": cap == gate.cap} for cap in CAPS], cap=f"${gate.cap:,.2f}",
                           most=f"${max(costs):,.2f}" if costs else "", rows=rows, tiles=tiles if rows else [], trouble=said.pop("trouble", ""),
                           connected=connected, plugin=words.short_path(opencode_config.plugin()), address=address)

    @app.post(f"{ADDRESS}/switch")
    def switch(request: Request, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        gate.turn_on() if sent.get("on") else gate.turn_off()
        return back()

    @app.post(f"{ADDRESS}/settings")
    def settings(request: Request, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        gate.choose(every=next((count for count in EVERY if str(count) == sent.get("every")), None),
                    cap=next((cap for cap in CAPS if f"{cap:g}" == sent.get("cap")), None))
        return back()

    @app.post(ADDRESS + "/{act}")
    def act(request: Request, act: str, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        model = sent.get("model", "")[:200]
        if act == "allow" and model:
            gate.allow(model)
        elif act == "verify" and model:
            key, limit = now.library.home.key(asking.KEY), gate.limit()  # the saved key alone. The key of a call is for what that call starts
            if key and not limit:
                gate.verify(model, key, by_hand=True)
            else:
                said["trouble"] = limit if key else "Add your OpenRouter key under Keys to verify from this page."
        elif act == "connect":
            try:
                opencode_config.connect(here(request), now.library.home)
            except OSError as error:
                said["trouble"] = f"OpenCode's plugin folder could not be written ({words.short_path(error.strerror or error)})."
        elif act == "disconnect":
            try:
                opencode_config.put_back(now.library.home, here(request))
            except OSError as error:
                said["trouble"] = f"OpenCode could not be disconnected ({words.short_path(error.strerror or error)})."
        else:
            return studio.not_found(request)
        return back()
