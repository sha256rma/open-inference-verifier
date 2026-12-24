"""Live calls. A host is asked and judged before a program's calls go to it, and again after every few of them.

The page sets up what is guarded, points OpenCode at this studio and shows a receipt for each
call. The calls themselves take the way of `passage.py`.
"""
from __future__ import annotations

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from oiv import asking, hosts, opencode_config
from oiv.gate import CAP, CAPS, EVERY, FAILED, HELD, KIND, PAID, PASSED, STOPPED, Gate, Rule
from oiv.library import Choice, Library
from oiv.pipeline import _model
from oiv.reports import Reports
from oiv.sessions import opencode
from oiv.studio import words
from oiv.studio.core import Now, Studio, form
from oiv.studio.pages.building import host_rows, models
from oiv.studio.passage import AT, Passage
from oiv.verify import DIFFERS, MATCH, METHODS, NOTES
from oiv.verifying import rounds
from oiv.wire import WireError

ADDRESS = "/live"
SHOWN = 60  # receipts in the table
COUNTED = 5000  # receipts behind the numbers over it
PACE = 1500  # milliseconds between two looks at the calls
STATES = {PAID: ("Paid", "good"), HELD: ("Held back", "bad"), PASSED: ("Not guarded", ""), FAILED: ("Failed", ""), STOPPED: ("Stopped", "")}


class Setup:
    """What was chosen so far for the host to guard, and what is there to choose from."""

    def __init__(self, now: Now, gate: Gate, change: bool = False, bring: str = ""):
        self.now, self.gate, self.library = now, gate, now.library
        known = {_model(held.model) for held in self.library.references()}
        self.models = [name for name in models(now.workspace, self.library) if _model(name) in known]
        kept, rule = self.library.home.settings().get("live-draft"), gate.rule
        own = [m for m in self.library.mechanisms() if m.reference is not None]
        brought = next((m for m in own if m.id == bring), None)
        if brought is not None:
            kept = {"model": self._named(brought.model), "mechanisms": [brought.id]}
        elif not isinstance(kept, dict):
            kept = {"model": rule.model, "host": rule.tag, "mechanisms": list(rule.mechanisms), "every": rule.every, "hold": rule.hold, "cap": rule.cap} if rule and change else {}
        newest = next((self._named(m.model) for m in reversed(own) if _model(m.model) in known), "")
        self.model = kept.get("model") if kept.get("model") in self.models else newest or next(iter(self.models), "")
        self.listed = hosts.kept(self.library.home, self.model) if self.model else None
        self.listing = self.listed.host(kept["host"] or "" if "host" in kept else self._used()) if self.listed else None
        self.every = kept.get("every") if kept.get("every") in EVERY else 10
        self.hold = kept.get("hold", True) is not False
        self.cap = kept.get("cap") if kept.get("cap") in CAPS else CAP
        self.choices: list[Choice] = gate.choices(self.model) if self.model else []
        can = [c.mechanism for c in self.choices if c.how == "ask"]
        self.mechanisms = [m.id for m in can if m.id in kept["mechanisms"]] if "mechanisms" in kept and kept.get("model") == self.model else \
            [m.id for m in can if m.reference is not None][-1:] or [m.id for m in can if m.on]

    def _named(self, model: str | None) -> str:
        """The name the router knows a model by, as far as a session or a reference gives it."""
        return next((name for name in self.models if _model(name) == _model(model)), "")

    def _used(self) -> str:
        """The host that answered the newest session of the model, which is the one somebody most likely wants to guard."""
        mine = sorted((s for s in self.now.workspace.sessions if s.kind == opencode.KIND and _model(s.claimed_model) == _model(self.model)),
                      key=lambda s: s.started or 0, reverse=True)
        found = [listing for listing in (hosts.of(session, self.library.home).listing for session in mine[:3]) if listing]
        return found[0].tag if found else ""

    def plans(self) -> list[asking.Plan]:
        """What one verification asks the chosen host at most. The pick and the order of its questions are drawn anew each time."""
        chosen = [c for c in self.choices if c.how == "ask" and c.mechanism.id in self.mechanisms]
        return [asking.dearest(self.library, reference, self.listing, self.model, [m for m in METHODS if any(m in c.mechanism.methods for c in mine)])
                for reference, mine in rounds(chosen)] if self.listing else []

    def view(self) -> dict:
        plans = self.plans()
        return {
            "models": [{"id": name, "text": words.short_model(name), "on": name == self.model} for name in self.models], "model": words.short_model(self.model),
            "hosts": host_rows(self.listed, self.model, self.listing.tag if self.listing else ""), "read_at": words.when(self.listed.read_at) if self.listed else "",
            "mechanisms": [{"id": c.mechanism.id, "name": c.mechanism.name, "can": c.how == "ask", "on": c.mechanism.id in self.mechanisms,
                            "text": _compares(c) if c.how == "ask" else words.shown(c.why)} for c in self.choices],
            "every": [{"count": count, "on": count == self.every} for count in EVERY], "hold": self.hold,
            "caps": [{"value": f"{cap:g}", "text": f"${cap:g}", "on": cap == self.cap} for cap in CAPS],
            "cost": {"host": words.shown(self.listing.host), "requests": sum(plan.estimate.requests for plan in plans),
                     "dollars": f"${sum(plan.most for plan in plans):,.2f}"} if plans else None,
        }


def _compares(choice: Choice) -> str:
    """What a mechanism's row says. Notes cannot make a rule, so a mechanism of notes alone says that before it is chosen."""
    said = f"Compares with {words.shown(choice.reference.label)}."
    alone = all(method in NOTES for method in choice.mechanism.methods)
    return f"{said} It decides nothing alone, so choose it beside a mechanism that reads the answers." if alone else said


def standing_of(gate: Gate, rule: Rule, library: Library) -> dict:
    """How the guarded host stands, in the words of the page."""
    standing, job, listing = gate.standing, gate.verifying, gate.listing(rule)
    names = [mechanism.name for mechanism in library.mechanisms() if mechanism.id in rule.mechanisms]
    host = words.shown(listing.host if listing else rule.tag)
    left = words.plural(max(1, rule.every - standing.since), "more call")
    passes = standing.allowed or standing.outcome == MATCH
    wait = gate.not_before(rule, standing) if job is None and (not passes or standing.since >= rule.every) else ""  # why no verification starts where one is wanted
    if job is not None:
        said = "Its answers are compared with the real model's. A call that comes now waits for the result." if rule.hold else \
            "Its answers are compared with the real model's. Calls go on in the meantime."
    elif passes and not wait:
        said = f"{'You let it through' if standing.allowed else 'Calls go through'}. The next verification is due after {left}."
    elif not standing.outcome and not wait:
        said = "The first call starts a verification and waits for its result."
    else:
        seen = "" if standing.outcome == DIFFERS else "It could not be verified again. " if passes else "It could not be verified. "
        said = seen + ("Its calls are refused before they are sent, so nothing is paid for them, until it passes or you let it through." if rule.hold else
                       f"Its calls still go through, since you chose to be told only. The next verification is due after {left}.")
    return {
        "host": host, "model": words.short_model(rule.model), "said": said, "outcome": standing.outcome, "report": standing.report,
        "facts": [(name, value) for name, value in (
            ("Verified with", ", ".join(words.shown(name) for name in names) or "Nothing that is there any more"), ("How often", f"Every {rule.every} calls"),
            ("If it does not pass", "The next call is refused before it is sent, so nothing is paid for it. Calls since the last verification were paid, "
                                    f"up to {rule.every} of them and those sent at the same moment or while the host was asked again." if rule.hold else "You are told, and calls go on"),
            ("Verifying stops at", f"${rule.cap:,.2f} in one hour"), ("Last verified", words.when(standing.at))) if value],
        "trouble": " ".join(part for part in (words.shown(standing.trouble), wait) if part),
        "held": bool(rule.hold and job is None and (wait or (standing.outcome and not passes))),
        "progress": {"said": job.said or "Starting", "done": job.view.get("answers", 0), "total": job.view.get("total", 0)} if job is not None else None,
    }


def add(app: FastAPI, studio: Studio) -> None:
    gate = Gate(lambda: studio.library, studio.jobs)
    app.state.gate = gate
    app.mount(AT, Passage(gate, lambda: studio.library is not None))
    said: dict = {}  # what the last press could not do, for the page that comes after it

    def here(request: Request) -> str:
        """This studio's address as a program on this machine is given it."""
        return f"http://127.0.0.1:{request.url.port or 80}{AT}"

    def receipts(now: Now) -> tuple[list[dict], list[tuple[str, str]]]:
        """The newest receipts as rows, and the numbers over the table."""
        found, sources = gate.receipts(COUNTED), [source.name for source in now.workspace.config.sources if source.adapter == opencode.KIND]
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

    def back(change: bool = False) -> RedirectResponse:
        return RedirectResponse(f"{ADDRESS}?change=1" if change else ADDRESS, status_code=303)

    @app.get(ADDRESS)
    def show(request: Request, change: str = "") -> HTMLResponse:
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        rule, bring = gate.rule, request.query_params.get("with", "")
        setup = Setup(now, gate, bool(change), bring) if rule is None or change or bring else None
        rows, tiles = receipts(now)
        connected, address = opencode_config.state(here(request)), here(request)
        return studio.page(request, "live.html", place="live", title="Live calls", rule=rule, setup=setup.view() if setup and setup.models else None,
                           guarded=standing_of(gate, rule, now.library) if rule else None, rows=rows, tiles=tiles if rows or rule else [], pace=PACE, trouble=said.pop("trouble", ""),
                           by_hand=said.pop("by-hand", None), connected=connected, file=words.shown(words.short_path(connected.path or opencode_config.folder() / "opencode.json")), address=address)

    def keep(library, sent) -> dict:
        """The choices of the form as they are kept until they are used."""
        every = sent.get("every", "")
        draft = {"model": sent.get("model", "")[:200], "host": sent.get("host", "")[:200], "mechanisms": sent.getlist("mechanism")[:50],
                 "every": int(every) if every in {str(count) for count in EVERY} else 10, "hold": bool(sent.get("hold")),
                 "cap": next((cap for cap in CAPS if f"{cap:g}" == sent.get("cap")), CAP)}
        library.home.set("live-draft", draft)
        return draft

    @app.post(f"{ADDRESS}/choose")
    def choose(request: Request, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        keep(now.library, sent)
        return back(gate.rule is not None)

    @app.post(f"{ADDRESS}/hosts")
    def read_hosts(request: Request, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        draft = keep(now.library, sent) if len(sent) > 1 else {"model": sent.get("model", "")}
        try:
            hosts.read(now.library.home, draft["model"])
        except (hosts.NoHosts, WireError) as error:
            said["trouble"] = words.shown(str(error))
        return back(gate.rule is not None)

    @app.post(f"{ADDRESS}/on")
    def turn_on(request: Request, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        draft = keep(now.library, sent)
        setup = Setup(now, gate)
        if setup.listing is None or setup.model != draft["model"]:
            said["trouble"] = "Choose a host."
        elif not setup.mechanisms:
            said["trouble"] = "Choose at least one mechanism that can run."
        else:
            try:
                gate.turn_on(Rule(setup.model, setup.listing.tag, tuple(setup.mechanisms), setup.every, setup.hold, setup.cap))
            except ValueError as error:  # a rule that could let no host through
                said["trouble"] = str(error)
            else:
                now.library.home.set("live-draft", None)
                return back()
        return back(gate.rule is not None)

    @app.post(ADDRESS + "/{act}")
    def act(request: Request, act: str):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        if act == "off":
            gate.turn_off()
        elif act == "cancel":
            now.library.home.set("live-draft", None)
        elif act == "allow":
            gate.allow()
        elif act == "verify":
            rule, key = gate.rule, now.library.home.key(asking.KEY)  # the saved one alone. The key of a call is for what that call starts
            wait = gate.not_before(rule, gate.standing, by_hand=True) if rule is not None else ""
            if rule is not None and key and not wait:
                gate.verify(key)
            else:
                said["trouble"] = wait if key else "Add your OpenRouter key under Keys to verify from this page."
        elif act == "connect":
            connect(now, here(request))
        elif act == "disconnect":
            try:
                opencode_config.put_back(now.library.home, here(request))
            except OSError as error:
                said["trouble"] = f"OpenCode's config could not be written ({error.strerror or error})."
        else:
            return studio.not_found(request)
        return back()

    def connect(now: Now, address: str) -> None:
        before = now.library.home.settings().get("opencode")
        try:
            kept = opencode_config.connect(address)
        except opencode_config.ByHand as error:
            said["by-hand"] = {"path": words.shown(words.short_path(error.path)), "lines": error.lines}
        except OSError as error:
            said["trouble"] = f"OpenCode's config could not be written ({error.strerror or error})."
        else:
            if kept is not None:
                if isinstance(before, dict) and (before.get("path"), before.get("address")) == (kept["path"], kept["before"]):
                    kept = {**kept, "before": before.get("before"), "made": before.get("made")}  # an address this studio had before is none to go back to
                now.library.home.set("opencode", kept)
