"""The local studio: one process on this machine that renders every page on the server.

Pages are built from the workspace held in memory, and raw lines are read from the data
folder when a page asks for them. Nothing is fetched from another origin and nothing is
sent anywhere.
"""
from __future__ import annotations

import math
import sqlite3
import threading
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from oiv.config import Config, ConfigError, load_config
from oiv.naming import without_folders
from oiv.pipeline import Workspace, reference_fingerprint
from oiv.redact import redact
from oiv.references.model import whole as whole_text
from oiv.references.probe_runs import Unloadable
from oiv.rules.model import RulesError
from oiv.sessions.probe_runs import SourceError, read_page
from oiv.sessions.proxy_db import ProxyDb
from oiv.store import CacheError
from oiv.studio import views

HERE = Path(__file__).parent
HOSTS = ["127.0.0.1", "localhost"]
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
          "form-action 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'")
# What a page says when the files could not be read, by the step that failed: what happened, then what to do about it.
FAILED = {
    "config": ("The config file could not be read.", "Fix it and reload this page."),
    "rules": ("The rules file could not be read.", "Fix it and reload this page."),
    "source": ("A file that a source in the config names could not be read.", "Fix it, or change the config, and reload this page."),
    "reference": ("A reference could not be loaded.",
                  "Mend it as the line under this one says, or change the config, and reload this page."),
    "cache": ("The cache could not be used.", "The line under this one says why and what to do."),
    "replay": ("The sessions were read, and replaying them stopped with an error.",
               "Replays that were done are kept. Start the studio again to replay the rest."),
    "other": ("Reading the sessions stopped with an error that names no file.", "Start the studio again."),
}


def _failure(error: BaseException) -> tuple[str, str]:
    """The step a failure belongs to, as a key of FAILED, and what it said."""
    if isinstance(error, ConfigError):  # written for a reader, so its own words are enough
        steps = ((RulesError, "rules"), (SourceError, "source"), (Unloadable, "reference"))
        return next((step for kind, step in steps if isinstance(error, kind)), "config"), str(error)
    if isinstance(error, CacheError):  # the store's own line, the one a command prints
        return "cache", str(error)
    return "other", f"{type(error).__name__}: {error}"


def _named(config: Config) -> list[Path]:
    """Every file and folder a config names."""
    paths = [config.rules, config.cache]
    for source in config.sources:
        paths += [source.runs, source.questions, source.routes, source.proxy_db]
    for entry in config.references:
        paths += [entry.path, entry.reference_run, entry.questions, *entry.honest_runs]
    return [Path(path) for path in paths if path]


def _stamp(path) -> tuple:
    try:
        status = Path(path).stat()
        return status.st_size, status.st_mtime_ns
    except OSError:
        return ("absent",)


class Now(NamedTuple):
    """What one request is answered from: a workspace and the state that goes with it, taken together."""
    workspace: Workspace | None
    state: str
    where: str
    error: str
    stale: str
    total: int


class Studio:
    """What the pages read from: the workspace, how far reading it has come, and the presenting switch."""

    def __init__(self, config_path: Path, presenting: bool = False, threaded: bool = False):
        self.config_path, self.presenting, self.threaded = Path(config_path), presenting, threaded
        self.workspace: Workspace | None = None
        self.state, self.error = "reading", ""
        self.where = ""  # the step that failed while the state is "failed", a key of FAILED
        self.stale = ""  # what could not be read again, while the pages still show an earlier read
        self._total = 0
        self._watched: list[Path] = [self.config_path]
        self._named: list[Path] = [self.config_path]  # the files the config names, kept from the last config that could be read
        self._references: list = []
        self._seen: dict | None = None
        self._loading = False
        self._broken = False  # the workspace in hand did not finish its replay
        self._lock = threading.Lock()
        self._proxies: dict[str, ProxyDb | None] = {}

    # one state for one request ------------------------------------------------------------
    def now(self) -> Now:
        """The workspace and its state, read together. A request takes this once and answers from it,
        so files read again in the middle of a request cannot leave it with half of each."""
        with self._lock:
            return Now(self.workspace, self.state, self.where, self.error, self.stale, self._total)

    def _show(self, **changes) -> None:
        """Changes what requests are answered from, in one step."""
        with self._lock:
            for name, value in changes.items():
                setattr(self, name, value)

    # reading and replaying --------------------------------------------------------------
    def _stamps(self) -> dict:
        """How the files a read depends on look now: the config, the rules file, each source's routes
        and question files, each run file that could not be read, and every file a reference reads."""
        stamps = {str(path): _stamp(path) for path in self._watched}
        stamps.update({("reference", entry.id): reference_fingerprint(entry) for entry in self._references})
        return stamps

    def _watch(self, workspace: Workspace) -> None:
        """A run file that could not be read is watched from here on, so mending it shows on the next page."""
        seen = self._seen or {}
        marked = [o.session.path for o in workspace.outcomes.values() if o.role == "unreadable" and str(o.session.path) not in seen]
        if marked:
            # Each is put in place whole, since a request on another thread may be reading them.
            self._watched = [*self._watched, *marked]
            self._seen = {**seen, **{str(path): _stamp(path) for path in marked}}

    def open(self) -> None:
        """Finds the sessions and takes replays from the cache. Replays still owed are left pending.

        When the files cannot be read, an earlier read that was whole stays in use and `stale`
        says what could not be read again. With no such read the state is "failed".
        """
        self._proxies = {}
        self._show(state="reading", error="")
        try:
            config = load_config(self.config_path)
            self._named = [self.config_path, *_named(config)]
            beside = [path for source in config.sources for path in (source.routes, source.questions)]
            self._watched = [self.config_path, *(path for path in (config.rules, *beside) if path)]
            self._references = list(config.references)
            self._seen = self._stamps()
            workspace = Workspace(config, self.config_path)
        except Exception as error:  # whatever is wrong with the files, a page has to say so
            self._seen = self._stamps()
            where, said = _failure(error)
            if self.workspace is not None and not self._broken:
                # the error's words are written to follow "In <file>, ", and here they start a sentence of their own
                self._show(state="ready", stale=f"{FAILED[where][0]} {said[:1].upper()}{said[1:].rstrip('.')}.")
            else:
                self._show(workspace=None, state="failed", where=where, error=said, stale="", _total=0)
            return
        self._watch(workspace)
        self._broken = False
        self._show(workspace=workspace, state="replaying" if workspace.pending else "ready", where="", stale="",
                   _total=len(workspace.pending))

    def replay(self, workers: int | None = None) -> None:
        """Replays every session that has no cached replay."""
        now = self.now()
        workspace = now.workspace
        if workspace is None or now.state == "failed":
            return
        try:
            if workspace.pending:
                workspace.run(workers=workers)
        except Exception as error:  # a replay that breaks must not leave pages saying "replaying" forever
            where, said = _failure(error)
            self._broken = True
            self._show(state="failed", where="replay" if where == "other" else where, error=said)
            return
        self._watch(workspace)
        self._show(state="ready")

    def load(self, workers: int | None = None) -> None:
        self.open()
        self.replay(workers)

    def start(self) -> None:
        """Loads on a thread of its own, so pages answer while sessions are read and replayed."""
        with self._lock:
            if self._loading:
                return
            self._loading, self.state = True, "reading"

        def run() -> None:
            try:
                self.load()
            finally:
                self._loading = False

        threading.Thread(target=run, name="oiv-load", daemon=True).start()

    def refresh(self) -> None:
        """Reads everything again when a file the last read depended on changed since then."""
        if self._loading or self._seen is None or self._stamps() == self._seen:
            return
        if self.threaded:
            self.start()
        else:
            self.load(workers=0)

    def said(self, text: str) -> str:
        """A line about what went wrong, as it may be shown: secrets masked and, while presenting,
        each file named without the folders above it."""
        text = redact(text)
        return without_folders(text, self._named) if self.presenting else text

    def progress(self, now: Now | None = None) -> dict:
        now = now or self.now()
        workspace = now.workspace
        left = len(workspace.pending) if workspace else 0
        return {"state": now.state, "sessions": len(workspace.sessions) if workspace else 0,
                "done": now.total - left if workspace else 0, "total": now.total, "error": self.said(now.error)}

    # raw records ------------------------------------------------------------------------
    def proxy(self, workspace: Workspace, source_name: str) -> ProxyDb | None:
        """The proxy database a source names, opened read-only the first time it is asked for.

        A file that sqlite cannot read raises sqlite3.Error and is not remembered, so the
        next page tries it again.
        """
        if source_name not in self._proxies:
            source = next((s for s in workspace.config.sources if s.name == source_name), None)
            path = source.proxy_db if source else None
            self._proxies[source_name] = ProxyDb(path) if path and Path(path).exists() else None
        return self._proxies[source_name]


def create_app(config_path: Path, presenting: bool = False, background: bool | None = True,
               allowed_hosts: list[str] | None = None) -> FastAPI:
    """The studio as an app. `background` True loads on a thread, False loads before returning,
    and None leaves loading to the caller."""
    studio = Studio(Path(config_path), presenting, threaded=background is True)
    # Nothing is sent anywhere, so the telemetry FastAPI has built in stays off whatever the environment asks for.
    app = FastAPI(title="Open Inference Verifier", docs_url=None, redoc_url=None, openapi_url=None,
                  telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False})
    app.state.studio = studio
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*HOSTS, *(allowed_hosts or [])])
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined,
                            trim_blocks=True, lstrip_blocks=True)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"  # kept, and asked about each time, so a newer copy shows at once
        else:
            response.headers["Cache-Control"] = "no-store"  # a kept page could show names after presenting is switched on
        return response

    def render(name: str, status: int = 200, **context) -> HTMLResponse:
        # Stored text can hold half of a two-part character, and a page with one in it cannot be sent.
        return HTMLResponse(whole_text(templates.get_template(name).render(**context)), status_code=status)

    def shell(request: Request, now: Now, current: str | None = None, session_id: str | None = None):
        workspace = now.workspace
        namer = views.Namer(workspace, studio.presenting) if workspace else None
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        # What could not be read again names files, and a file can be named after a host, so it goes through the namer.
        stale = studio.said(now.stale)
        stale = namer.text(stale) if namer and stale else stale
        return {"presenting": studio.presenting, "path": path, "current": current, "state": studio.progress(now),
                "stale": stale, "nav": views.sidebar(workspace, namer, session_id) if workspace else []}, namer

    def notice(request: Request, now: Now, title: str, lines: list[str], status: int = 200, detail: str = "",
               poll: bool = False, home: bool = False) -> HTMLResponse:
        frame, namer = shell(request, now)
        detail = studio.said(detail)
        return render("notice.html", status, shell=frame, page_title=title,
                      notice={"title": title, "lines": lines, "detail": namer.text(detail) if namer and detail else detail,
                              "poll": poll, "home": home})

    def not_found(request: Request, now: Now, what: str = "page") -> HTMLResponse:
        return notice(request, now, f"No {what} with that address", ["It may have moved since this page was opened."],
                      status=404, home=True)

    def taken(request: Request, part: str = ""):
        """What this request is answered from, taken once, and the page to show in place of
        any other while there is nothing to show."""
        studio.refresh()
        now = studio.now()
        if now.state != "failed" and now.workspace is not None:
            return now, None
        if part:
            # A part goes inside a page that is already open, so the whole notice page is not sent in its place.
            return now, PlainTextResponse("The studio has no sessions to show just now. Reload the page to see why.", status_code=503)
        if now.state == "failed":
            happened, to_do = FAILED.get(now.where, FAILED["other"])
            return now, notice(request, now, "The studio could not start", [f"{happened} {to_do}"], detail=now.error)
        return now, notice(request, now, "Reading sessions",
                           ["Finding past sessions and counting what each one holds. The first read of a large folder "
                            "takes a little while, and later opens come from the cache."], poll=True)

    def whole(text: str) -> int | None:
        """A page number or a prompt's place, from an address. More digits than any file has lines is no number here."""
        return int(text) if text.isascii() and text.isdigit() and len(text) <= 12 else None

    @app.get("/")
    def sessions(request: Request):
        now, waiting = taken(request)
        if waiting is not None:
            return waiting
        frame, namer = shell(request, now, current="sessions")
        view = views.sessions_view(now.workspace, namer)
        view["config"] = namer.path(studio.config_path)
        return render("sessions.html", shell=frame, page_title="Sessions", view=view)

    @app.get("/sessions/{session_id}")
    def session(request: Request, session_id: str, page: str = "1"):
        now, waiting = taken(request)
        if waiting is not None:
            return waiting
        outcome = now.workspace.outcomes.get(session_id)
        if outcome is None:
            return not_found(request, now, "session")
        number = whole(page)
        if number is None or not 1 <= number <= max(1, math.ceil(outcome.session.turns / views.PER_PAGE)):
            return not_found(request, now)
        try:
            turns = read_page(outcome.session, (number - 1) * views.PER_PAGE, views.PER_PAGE)
        except OSError:
            if not outcome.session.error:
                return not_found(request, now, "session file")
            turns = []  # the page says why the file could not be read
        frame, namer = shell(request, now, session_id=session_id)
        view = views.session_view(now.workspace, outcome, turns, number, namer)
        return render("session.html", shell=frame, page_title=view["title"], view=view)

    @app.get("/sessions/{session_id}/turns/{index}")
    def turn(request: Request, session_id: str, index: str, part: str = ""):
        now, waiting = taken(request, part)
        if waiting is not None:
            return waiting
        outcome = now.workspace.outcomes.get(session_id)
        position = whole(index)
        if outcome is None or position is None:
            return not_found(request, now, "session" if outcome is None else "prompt")
        try:
            found = read_page(outcome.session, position, 1)
        except OSError:
            return not_found(request, now, "session file")
        if not found:
            return not_found(request, now, "prompt")
        asked, record = found[0]
        proxy, lifecycle, trouble = None, None, ""
        try:
            proxy = studio.proxy(now.workspace, outcome.session.source)
            if proxy and asked.response_id:
                lifecycle = proxy.lifecycle([asked.response_id]).get(asked.response_id)
        except sqlite3.Error as error:  # not a database, or held just now by the daemon that writes it
            trouble = str(error) or type(error).__name__
        frame, namer = shell(request, now, session_id=session_id)
        view = views.turn_view(outcome, asked, record, lifecycle, proxy is not None, namer)
        view["proxy_trouble"] = namer.text(trouble)
        if part:
            return render("_turn.html", t=view)
        return render("turn.html", shell=frame, page_title=f"Prompt {view['number']}, {view['title']}", t=view)

    @app.get("/rules")
    def rules(request: Request):
        now, waiting = taken(request)
        if waiting is not None:
            return waiting
        frame, namer = shell(request, now, current="rules")
        return render("rules.html", shell=frame, page_title="Rules", view=views.rules_view(now.workspace, namer))

    @app.post("/presenting")
    async def presenting_switch(request: Request):
        """Turns presenting on or off. Only this studio's own pages may use the switch."""
        origin, site = request.headers.get("origin"), request.headers.get("sec-fetch-site")
        own = f"{request.url.scheme}://{request.headers.get('host', '')}"
        if (origin is not None and origin != own) or (site is not None and site not in ("same-origin", "none")):
            return PlainTextResponse("This switch answers only its own pages.", status_code=403)
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        wanted = (form.get("to") or [""])[0]
        studio.presenting = {"on": True, "off": False}.get(wanted, not studio.presenting)
        target = (form.get("next") or ["/"])[0]
        if not target.startswith("/") or target.startswith("//") or "\\" in target:
            target = "/"
        return RedirectResponse(target, status_code=303)

    @app.get("/progress")
    def progress():
        return JSONResponse(studio.progress())

    @app.get("/healthz")
    def healthz():
        return JSONResponse({"ok": True})

    @app.exception_handler(HTTPException)
    def refused(request: Request, error: HTTPException):
        if error.status_code == 404:
            return not_found(request, studio.now())
        return PlainTextResponse(str(error.detail), status_code=error.status_code)

    if background is True:
        studio.start()
    elif background is False:
        studio.load(workers=0)
    return app
