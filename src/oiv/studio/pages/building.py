"""Add a mechanism. Four steps from a name to a reference that sessions can be verified with.

What was chosen so far is kept as a draft in the data folder, so a page can be left and
opened again. Nothing is asked and nothing is spent before the last step's button.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from oiv import ask, asking, building, hosts
from oiv.config import ConfigError
from oiv.home import HomeError
from oiv.library import STANDARD, Library
from oiv.pipeline import Workspace, _model
from oiv.prices import ROUTER, Listing
from oiv.questions import QuestionError, of_session
from oiv.references.build import LEAST
from oiv.sessions import proofs
from oiv.sessions.probe_runs import Session, question_counts
from oiv.studio import words
from oiv.studio.core import Studio, form, whole
from oiv.studio.pages.verification import asked_model, name_of
from oiv.wire import WireError

ADDRESS = "/mechanisms/new"
KIND, ABOUT = "build", "mechanism"
STEPS = (("What to compare", "A name, a model and the methods"), ("The real model", "Whose responses count as the real ones"),
         ("Prompts", "What OIV sends and how often"), ("Build", "What it costs, and the building itself"))
GIVERS = {"host": "A host on OpenRouter that I trust", "maker": "The maker's own service", "server": "Another server",
          "session": "A past session I trust", "reference": "A reference you already have"}
SIZES = {"small": "Small", "usual": "Usual", "large": "Large"}
SHOWN = 8  # sessions named on the last page


def models(workspace: Workspace, library: Library) -> list[str]:
    """The models there are sessions or references for, the ones with most sessions first.

    Each goes by the name the router knows it by, which has the maker in front. A model
    known from a proof alone is left out, since no host could be asked for it.
    """
    asked = [asked_model(session) for session in workspace.sessions if session.claimed_model and session.kind != proofs.KIND]
    sessions, best = Counter(_model(name) for name in asked), {}
    for name in sorted(filter(None, [*asked, *(held.model.lower() for held in library.references())]), key=lambda name: "/" not in name):
        best.setdefault(_model(name), name)
    return [best[model] for model in sorted(best, key=lambda model: -sessions[model])]


def routed(name: str, workspace: Workspace, library: Library) -> str:
    """The name the router knows a model by, for one that was written without its maker. A model nobody has seen here keeps its name."""
    return name if "/" in name else next((full for full in models(workspace, library) if _model(full) == _model(name)), name)


def sessions_of(workspace: Workspace, model: str, use: str = "") -> list[Session]:
    """The sessions of a model, newest first.

    To ask a session's questions again ("asks") their text has to be known. To be the real
    model ("session") some of them need enough answers each as well.
    """
    return [s for s in workspace.sessions if _model(s.claimed_model) == _model(model) and not s.error
            and (not use or s.kind == "probe-run" and s.questions is not None and s.ok >= LEAST) and (use != "session" or _often(s))]


def _often(session: Session) -> bool:
    return any(session.tests.get(test, 0) >= LEAST * count > 0 for test, count in question_counts(session).items())


def _short(workspace: Workspace, session: Session) -> str:
    name, router = name_of(workspace, session)
    return ", ".join(part for part in (f"{name} via {router}" if router else name, words.when(session.started), words.plural(session.ok, "response")) if part)


def _per_million(text) -> float | None:
    """A price somebody typed, in dollars for a million tokens. Nothing typed means the server charges nothing."""
    try:
        value = float(str(text or "0").replace("$", "").replace(",", "").strip() or 0)
    except ValueError:
        return None
    return value if 0 <= value < 1e6 else None


def _maker(listing: Listing, model: str) -> bool:
    """True when a host is the model's maker, going by the name in front of the model's."""
    plain = lambda text: "".join(letter for letter in text.lower() if letter.isalnum())
    return plain(listing.host) == plain(model.partition("/")[0])


def host_rows(listed: hosts.PriceList | None, model: str, chosen: str) -> list[dict]:
    """The hosts of a model to choose from. The maker comes first, then the ones that send token probabilities."""
    rows = [(_maker(one, model), one) for one in (listed.listings if listed else []) if one.up]
    rows.sort(key=lambda row: (not row[0], not row[1].probabilities, row[1].host.lower(), row[1].tag))
    named = lambda one: words.shown(one.host) + (f" ({words.shown(one.tag)})" if one.tag.lower() != one.host.lower() else "")
    return [{"tag": one.tag, "on": one.tag == chosen,
             "text": f"{named(one)}{', the maker' if maker else ''}, ${one.prompt * 1e6:.2f} in and "
                     f"${one.completion * 1e6:.2f} out for a million tokens{'' if one.probabilities else ', no token probabilities'}"} for maker, one in rows]


def key_name(address: str) -> str:
    """The name a key for another server is kept under. It says the server and nothing about the key."""
    at = urlsplit(address)
    return f"server-{hashlib.sha256(f'{at.scheme}://{at.netloc}'.encode()).hexdigest()[:10]}"


class Draft:
    """The choices made so far, and what they come to."""

    def __init__(self, workspace: Workspace, library: Library):
        self.workspace, self.library, self.home = workspace, library, library.home
        kept = self.home.settings().get("draft")
        self.kept: dict = kept if isinstance(kept, dict) else {}

    def keep(self, **changes) -> None:
        self.kept = {name: value for name, value in {**self.kept, **changes}.items() if value not in (None, "", [])}
        self.home.set("draft", self.kept or None)

    def get(self, name: str, other=""):
        return self.kept.get(name, other)

    # each step's own part ---------------------------------------------------------------
    @property
    def giver(self) -> str:
        return self.get("from")

    @property
    def listed(self) -> hosts.PriceList | None:
        return hosts.kept(self.home, self.get("model"))

    @property
    def listing(self) -> Listing | None:
        return self.listed.host(self.get("host")) if self.listed else None

    def session(self, name: str) -> Session | None:
        session = self.workspace.session(self.get(name)) if self.get(name) else None
        return session if session in sessions_of(self.workspace, self.get("model"), name) else None

    @property
    def key(self) -> str | None:
        return self.home.key(asking.KEY if self.giver == "host" else key_name(self.get("address")))

    def lacks(self, step: int) -> str:
        """What a step still needs, in words for a reader, or nothing."""
        if step == 1:
            return ("Give it a name." if not self.get("name") else "Name the model." if not self.get("model") else
                    "Choose at least one thing to compare." if not self.get("methods") else "")
        if step == 2:
            if self.giver not in GIVERS:
                return "Choose whose responses count as the real model's."
            if self.giver == "host":
                return "Choose a host." if self.listing is None else "Add your OpenRouter key. OIV asks the host through it." if not self.key else ""
            if self.giver in ("maker", "server"):
                at = urlsplit(self.get("address"))
                if at.scheme not in ("http", "https") or not at.hostname:
                    return "Give the address the server responds at. It starts with http:// or https:// and mostly ends with /v1."
                if None in (_per_million(self.get("in")), _per_million(self.get("out"))):
                    return "Give the prices as numbers, in dollars for a million tokens."
                return "" if self.get("there") else "Say what the server calls the model."
            if self.giver == "session":
                return "" if self.session("session") else "Choose a session."
            return "" if self.get("reference") in {held.id for held in self.references()} else "Choose a reference."
        if step == 3 and self.asks:
            if self.get("questions") == "session" and not self.session("asks"):
                return "Choose a session."
            return "" if self.get("questions") and self.get("size") in SIZES else "Choose the prompts and a size."
        return ""

    @property
    def asks(self) -> bool:
        """True when somebody has to be asked. A session and a reference hold their answers already."""
        return self.giver in ("host", "maker", "server")

    def next(self, step: int) -> int:
        return 4 if step == 2 and not self.asks else step + 1

    def reached(self) -> int:
        """The furthest step that has all it needs before it."""
        return next((step for step in (1, 2, 3) if self.lacks(step)), 4)

    def references(self) -> list:
        return [held for held in self.library.references() if _model(held.model) == _model(self.get("model"))]

    # what it comes to -------------------------------------------------------------------
    @property
    def label(self) -> str:
        """Whose answers they are, as results will name them."""
        if self.giver == "host":
            return words.shown(self.listing.host)
        if self.giver == "session":
            session = self.session("session")
            name = name_of(self.workspace, session)[0]
            return f"{name} on {words.day(session.started)}" if session.started else name
        return "the maker's own service" if self.giver == "maker" else f"the server at {urlsplit(self.get('address')).netloc.rpartition('@')[2]}"

    def order(self, size: str = "") -> building.Order:
        """What the choices ask for, at the size that was chosen or at another one."""
        if self.giver == "host":
            listing = self.listing
            host, price = ask.Host(ROUTER, self.get("model"), listing.tag, self.key), ask.Price(listing.prompt, listing.completion)
            kind = "maker-api" if _maker(listing, self.get("model")) else "trusted-host"
        else:
            host = ask.Host(self.get("address"), self.get("there"), None, self.key)
            price = ask.Price(*((_per_million(self.get(name)) or 0) / 1e6 for name in ("in", "out")))
            kind = "maker-api" if self.giver == "maker" else "trusted-host"
        chosen, questions = building.SIZES[size or self.get("size")], None
        if self.get("questions") == "session" and self.session("asks"):
            questions = of_session(self.session("asks"), chosen.questions)
        return building.Order(self.get("name"), self.get("model"), tuple(self.get("methods")), self.label, kind, chosen, host, price, questions)

    def choices(self) -> list[tuple[str, str]]:
        """What was chosen so far, for the box beside the steps."""
        found = [("Name", self.get("name")), ("Model", words.short_model(self.get("model")) if self.get("model") else ""),
                 ("Methods", ", ".join(STANDARD[m][0] for m in self.get("methods", [])))]
        if self.giver in GIVERS and not self.lacks(2):
            found.append(("Real responses", next(h.label for h in self.references() if h.id == self.get("reference")) if self.giver == "reference" else self.label))
        if self.asks and self.get("questions") and self.get("size") in SIZES:
            found.append(("Prompts", "New ones" if self.get("questions") == "fresh" else "From a past session"))
            found.append(("Size", SIZES[self.get("size")]))
        return [(name, words.shown(value)) for name, value in found if value]


def _verifiable(draft: Draft, model: str, questions: set[str]) -> list[Session]:
    """The sessions of a model that asked some of these questions, or whose host is known and can be asked them now."""
    files: dict[str, bool] = {}

    def asked(session: Session) -> bool:
        path = str(session.questions or "")
        if path and path not in files:
            try:
                tests = json.loads(session.questions.read_text(encoding="utf-8"))["tests"]
                files[path] = bool(questions & {q["id"] for spec in tests.values() for q in spec["questions"]})
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                files[path] = False
        return files.get(path, False)

    return [s for s in sessions_of(draft.workspace, model) if asked(s) or hosts.of(s, draft.home).listing is not None]


def _money(dollars: float) -> str:
    return f"${dollars:,.2f}"


def plainly(draft: Draft, model: str = "") -> None:
    """Sets the wizard's usual choices, the only ones somebody who is no admin gets. The maker answers when it serves the model."""
    model = model or draft.get("model")
    other = {} if _model(model) == _model(draft.get("model")) else {"host": None, "session": None, "reference": None, "asks": None}
    draft.keep(name=f"My {words.short_model(model)}", model=model, **{"from": "host"}, questions="fresh", size="usual", **other)
    listed = draft.listed
    maker = next((one for one in listed.listings if one.up and _maker(one, model)), None) if listed else None
    if maker is not None:
        draft.keep(host=maker.tag)
    listing = draft.listing
    draft.keep(methods=[m for m in STANDARD if m != "first-token" or listing is None or listing.probabilities])


def add(app: FastAPI, studio: Studio) -> None:
    said: dict[str, str] = {}  # what the last press lacked, for the page that comes after it

    def there(draft: Draft, step: int) -> str:
        """Where a press leads. Somebody who is no admin has one page, by the model it is about."""
        return f"{ADDRESS}?step={step}" if studio.admin() else f"{ADDRESS}?model={quote(draft.get('model'), safe='/')}"

    def simple(draft: Draft) -> dict:
        """The one page for somebody who is no admin."""
        listed, listing, model = draft.listed, draft.listing, draft.get("model")
        maker = listing is not None and _maker(listing, model)
        return {"model": words.short_model(model), "listed": listed is not None, "maker": words.shown(listing.host) if maker else "",
                "hosts": [{"tag": one.tag, "text": words.shown(one.host), "on": one.tag == draft.get("host")} for one in listed.listings if one.up] if listed else [],
                "needs_key": not draft.key, "most": _money(building.most(draft.library, draft.order()).dollars) if listing else ""}

    def first(draft: Draft) -> dict:
        chosen = draft.get("methods", list(STANDARD) if not draft.kept.get("name") else [])
        return {"name": draft.get("name"), "model": draft.get("model"), "models": models(draft.workspace, draft.library),
                "methods": [{"id": m, "name": name, "text": f"{what} Needs {needs[:1].lower()}{needs[1:]}.", "on": m in chosen}
                            for m, (name, what, needs) in STANDARD.items()]}

    def second(draft: Draft) -> dict:
        model, listed = draft.get("model"), draft.listed
        texts = {
            "host": "OIV asks it through your OpenRouter key. That costs a few cents.",
            "maker": "Asked at its own address, with a key you have there.",
            "server": "Such as the official weights on a GPU of yours, or on this computer.",
            "session": "It holds its responses already, so it costs nothing.",
            "reference": "Uses its responses under your own name, with a line of your own.",
        }
        return {
            "givers": [{"id": g, "name": name, "text": texts[g], "on": g == draft.giver} for g, name in GIVERS.items()], "giver": draft.giver,
            "hosts": host_rows(listed, model, draft.get("host")),
            "read_at": words.when(listed.read_at) if listed else "", "needs_key": draft.giver == "host" and not draft.key, "router_model": words.shown(model),
            "address": draft.get("address"), "there": draft.get("there"), "in": draft.get("in"), "out": draft.get("out"),
            "has_key": draft.giver in ("maker", "server") and bool(draft.get("address")) and bool(draft.key),
            "sessions": [{"id": s.id, "text": _short(draft.workspace, s), "on": s.id == draft.get("session")} for s in sessions_of(draft.workspace, model, "session")],
            "references": [{"id": h.id, "text": f"{h.label}, from {h.source.name}", "on": h.id == draft.get("reference")} for h in draft.references()],
        }

    def third(draft: Draft) -> dict:
        chosen, sizes = draft.get("questions", "fresh"), []
        for size, name in SIZES.items():
            if chosen == "session" and not draft.session("asks"):
                sizes.append({"id": size, "name": name, "text": f"Up to {building.SIZES[size].questions} prompts", "cost": "", "on": size == draft.get("size", "usual")})
                continue
            order = draft.order(size)
            (count, answers), cost = building.expected(order), building.most(draft.library, order).dollars
            sizes.append({"id": size, "name": name, "text": f"{count} prompts, {answers:,} responses",
                          "cost": f"At most {_money(cost)}" if cost else "Costs nothing", "on": size == draft.get("size", "usual")})
        return {"questions": chosen, "sizes": sizes,
                "sessions": [{"id": s.id, "text": _short(draft.workspace, s), "on": s.id == draft.get("asks")} for s in sessions_of(draft.workspace, draft.get("model"), "asks")]}

    def fourth(draft: Draft) -> dict:
        if not draft.asks:
            return {"line": "OIV holds the responses already. It costs nothing.", "most": ""}
        order = draft.order()
        (count, answers), cost = building.expected(order), building.most(draft.library, order).dollars
        name = draft.label[:1].upper() + draft.label[1:] if draft.giver == "host" else draft.label
        return {"line": f"Sends {name} {count} prompts many times over and keeps {answers:,} responses.", "most": _money(cost) if cost else "",
                "after": "OIV sends nothing from your sessions." if draft.get("questions") == "fresh" else "OIV sends the prompts of the past session and none of its responses."}

    def built(draft: Draft, mechanism_id: str) -> dict | None:
        """The page after building, with what the new reference is and where it can be used."""
        mechanism = next((m for m in draft.library.mechanisms() if m.id == mechanism_id), None)
        if mechanism is None:
            return None
        try:
            info = draft.library.info(mechanism.reference)
        except ConfigError:
            return None
        found = _verifiable(draft, mechanism.model or "", set(info.questions))
        return {"id": mechanism.id, "name": mechanism.name, "reference": mechanism.reference, "label": info.label,
                "holds": f"{words.plural(info.facts.get('answers') or 0, 'response')} to {words.plural(len(info.questions), 'prompt')}",
                "methods": [STANDARD[m][0] for m in mechanism.methods],
                "sessions": [{"id": s.id, "name": name_of(draft.workspace, s)[0], "at": words.when(s.started)} for s in found[:SHOWN]], "more": max(0, len(found) - SHOWN)}

    def show(request: Request, asked: str = "", run: str = "") -> HTMLResponse:
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        draft, job = Draft(now.workspace, now.library), studio.jobs.get(run) if run else studio.jobs.latest(KIND, ABOUT)
        if job is not None and (job.kind != KIND or not run and not job.busy):
            job = None
        view = {"step": 4, "running": None, "failed": None, "built": None, "trouble": said.pop("trouble", "")}
        if job is not None and job.busy:
            view["running"] = {"said": job.said or "Starting", "id": job.id, "spent": f"{words.dollars(job.view['dollars'])} spent so far" if job.view.get("dollars") else "",
                               "done": job.view.get("answers", 0), "total": job.view.get("total", 0), "stopping": job.stop.is_set()}
        elif job is not None and job.state == "done":
            view["built"] = built(draft, job.result)
        elif job is not None:
            view["failed"] = words.shown(str(job.error)) if isinstance(job.error, (building.NotBuilt, ConfigError, QuestionError, HomeError)) else \
                words.shown(f"The building stopped. {job.error} ({type(job.error).__name__})")
        if not studio.admin():
            return studio.page(request, "building-simple.html", place="sessions", title="Build a verification", v=view, s=simple(draft))
        if not view["running"] and not view["built"]:
            view["step"] = min(whole(asked) or (4 if view["failed"] else draft.reached()), draft.reached())
        fields = {} if view["running"] or view["built"] else {1: first, 2: second, 3: third, 4: fourth}[max(1, view["step"])](draft)
        steps = [{"number": n, "name": name, "text": text, "at": n == view["step"], "done": n < view["step"] and not (n == 3 and draft.giver and not draft.asks),
                  "open": not view["running"] and not view["built"] and n <= draft.reached()} for n, (name, text) in enumerate(STEPS, 1)]
        return studio.page(request, "building.html", place="mechanisms", title="Add a mechanism", steps=steps, choices=draft.choices(), v=view, f=fields)

    @app.get(ADDRESS)
    def step(request: Request, step: str = "", run: str = "", session: str = ""):
        now, model = studio.now(), request.query_params.get("model", "")
        chosen = now.workspace.session(session) if session and now.workspace else None
        if not studio.admin() and now.workspace is not None:
            if chosen is not None and chosen.claimed_model:
                model = routed(asked_model(chosen), now.workspace, now.library)
            elif not run and not model:
                return studio.not_found(request)
            if model:
                plainly(Draft(now.workspace, now.library), routed(" ".join(model.split())[:300], now.workspace, now.library))
        elif chosen is not None and chosen.claimed_model:  # the session's own page led here, since nothing can verify it yet
            draft, known = Draft(now.workspace, now.library), chosen.kind == "probe-run" and chosen.questions is not None
            if _model(draft.get("model")) != _model(chosen.claimed_model):
                draft.keep(name=f"My {words.short_model(chosen.claimed_model)}", model=routed(asked_model(chosen), now.workspace, now.library), methods=list(STANDARD),
                           **{"from": "host", "host": None, "session": None, "reference": None}, questions="session" if known else None, asks=chosen.id if known else None)
        return show(request, step, run)

    @app.post(ADDRESS)
    def choose(request: Request, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        draft, at = Draft(now.workspace, now.library), whole(sent.get("step", "")) or 1
        plain = lambda name, longest=300: " ".join(sent.get(name, "").split())[:longest]
        if at == 1:
            model = routed(plain("model"), now.workspace, now.library)
            other = {} if _model(model) == _model(draft.get("model")) else {"host": None, "session": None, "reference": None, "asks": None}
            draft.keep(name=plain("name", 80), model=model, methods=[m for m in STANDARD if m in sent.getlist("method")], **other)
            if not draft.giver:
                draft.keep(**{"from": "host"})
        elif at == 2:
            draft.keep(**{"from": sent.get("from") if sent.get("from") in GIVERS else None}, **{name: plain(name) for name in ("host", "session", "reference", "address", "there", "in", "out") if name in sent})
            if sent.get("key", "").strip():
                try:
                    draft.home.save_key(asking.KEY if draft.giver == "host" else key_name(draft.get("address")), sent["key"])
                except HomeError as error:
                    said["trouble"] = f"{str(error)[:1].upper()}{str(error)[1:]}."
                    return RedirectResponse(there(draft, 2), status_code=303)
        elif at == 3:
            draft.keep(questions=sent.get("questions") if sent.get("questions") in ("fresh", "session") else None,
                       size=sent.get("size") if sent.get("size") in SIZES else None, **({"asks": plain("asks")} if "asks" in sent else {}))
        if not studio.admin():
            plainly(draft)
            return RedirectResponse(there(draft, at), status_code=303)
        if sent.get("go") != "next":  # a choice that shows other fields
            return RedirectResponse(f"{ADDRESS}?step={at}", status_code=303)
        said["trouble"] = draft.lacks(at)
        return RedirectResponse(f"{ADDRESS}?step={at if said['trouble'] else draft.next(at)}", status_code=303)

    @app.post(f"{ADDRESS}/hosts")
    def list_hosts(request: Request, sent=Depends(form)):
        """Reads the router's public list of hosts for the model. The request names the model and nothing else."""
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        draft = Draft(now.workspace, now.library)
        draft.keep(**{"from": sent.get("from") if sent.get("from") in GIVERS else "host"})
        try:
            hosts.read(draft.home, draft.get("model"))
        except (WireError, hosts.NoHosts) as error:
            said["trouble"] = str(error)
        if not studio.admin():
            plainly(draft)
        return RedirectResponse(there(draft, 2), status_code=303)

    @app.post(f"{ADDRESS}/build")
    def build(request: Request, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        draft, library = Draft(now.workspace, now.library), now.library
        if not studio.admin():  # one page, whose form holds the key alone
            plainly(draft)
            if sent.get("key", "").strip():
                try:
                    draft.home.save_key(asking.KEY, sent["key"])
                except HomeError as error:
                    said["trouble"] = f"{str(error)[:1].upper()}{str(error)[1:]}."
                    return RedirectResponse(there(draft, 2), status_code=303)
            if draft.reached() < 4:
                said["trouble"] = draft.lacks(draft.reached())
                return RedirectResponse(there(draft, draft.reached()), status_code=303)
        if draft.reached() < 4:
            return RedirectResponse(f"{ADDRESS}?step={draft.reached()}", status_code=303)
        name, methods = draft.get("name"), tuple(draft.get("methods"))
        order = draft.order() if draft.asks else None
        trusted, label = draft.session("session") if draft.giver == "session" else None, draft.label if draft.giver != "reference" else ""
        reference = draft.get("reference")

        def work(job) -> str:
            made = (building.from_host(library, order, job) if order else
                    building.from_session(library, name, methods, trusted, label, job) if trusted else library.add(name, list(methods), reference))
            library.home.set("draft", None)
            return made.id

        job = studio.jobs.start(KIND, ABOUT, work)
        return RedirectResponse(f"{ADDRESS}?run={job.id}", status_code=303)

    @app.post(f"{ADDRESS}/stop")
    def stop(request: Request):
        job = studio.jobs.latest(KIND, ABOUT)
        if job is not None and job.busy:
            studio.jobs.stop(job.id)
        return RedirectResponse(f"{ADDRESS}?run={job.id}" if job else ADDRESS, status_code=303)

    @app.post(f"{ADDRESS}/clear")
    def clear(request: Request):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        now.library.home.set("draft", None)
        said.clear()
        return RedirectResponse(ADDRESS, status_code=303)
