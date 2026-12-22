"""The local studio: one process on this machine that renders every page on the server.

Pages are built from the workspace held in memory, and raw lines are read from the data
folder when a page asks for them. Nothing is fetched from another origin and nothing is
sent anywhere.
"""
from __future__ import annotations

import math
import threading
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from oiv.config import load_config
from oiv.pipeline import Workspace
from oiv.redact import redact
from oiv.sessions.probe_runs import read_page
from oiv.sessions.proxy_db import ProxyDb
from oiv.studio import views

HERE = Path(__file__).parent
HOSTS = ["127.0.0.1", "localhost"]
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
          "form-action 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'")


class Studio:
    """What the pages read from: the workspace, how far reading it has come, and the presenting switch."""

    def __init__(self, config_path: Path, presenting: bool = False, threaded: bool = False):
        self.config_path, self.presenting, self.threaded = Path(config_path), presenting, threaded
        self.workspace: Workspace | None = None
        self.state, self.error = "reading", ""
        self._total = 0
        self._watched: list[Path] = [self.config_path]
        self._seen: tuple | None = None
        self._loading = False
        self._lock = threading.Lock()
        self._proxies: dict[str, ProxyDb | None] = {}

    # reading and replaying --------------------------------------------------------------
    def _stamps(self) -> tuple:
        out = []
        for path in self._watched:
            try:
                status = Path(path).stat()
                out.append((str(path), status.st_size, status.st_mtime_ns))
            except OSError:
                out.append((str(path), "absent"))
        return tuple(out)

    def open(self) -> None:
        """Finds the sessions and takes replays from the cache. Replays still owed are left pending."""
        self.state, self.error, self._watched, self._proxies = "reading", "", [self.config_path], {}
        try:
            config = load_config(self.config_path)
            if config.rules:
                self._watched.append(config.rules)
            self._seen = self._stamps()
            workspace = Workspace(config, self.config_path)
        except Exception as error:  # whatever is wrong with the files, a page has to say so
            self._seen = self._stamps()
            self.workspace, self._total = None, 0
            self.state, self.error = "failed", f"{type(error).__name__}: {error}"
            return
        self.workspace, self._total = workspace, len(workspace.pending)
        self.state = "replaying" if workspace.pending else "ready"

    def replay(self, workers: int | None = None) -> None:
        """Replays every session that has no cached replay."""
        workspace = self.workspace
        if workspace is None or self.state == "failed":
            return
        try:
            if workspace.pending:
                workspace.run(workers=workers)
        except Exception as error:  # a replay that breaks must not leave pages saying "replaying" forever
            self.state, self.error = "failed", f"{type(error).__name__}: {error}"
            return
        self.state = "ready"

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
        """Reads everything again when the config or the rules file changed since the last read."""
        if self._loading or self._seen is None or self._stamps() == self._seen:
            return
        if self.threaded:
            self.start()
        else:
            self.load(workers=0)

    def progress(self) -> dict:
        workspace = self.workspace
        left = len(workspace.pending) if workspace else 0
        return {"state": self.state, "sessions": len(workspace.sessions) if workspace else 0,
                "done": self._total - left if workspace else 0, "total": self._total, "error": redact(self.error)}

    # raw records ------------------------------------------------------------------------
    def proxy(self, source_name: str) -> ProxyDb | None:
        """The proxy database a source names, opened read-only the first time it is asked for."""
        if source_name not in self._proxies:
            source = next((s for s in self.workspace.config.sources if s.name == source_name), None)
            path = source.proxy_db if source else None
            self._proxies[source_name] = ProxyDb(path) if path and Path(path).exists() else None
        return self._proxies[source_name]


def create_app(config_path: Path, presenting: bool = False, background: bool | None = True,
               allowed_hosts: list[str] | None = None) -> FastAPI:
    """The studio as an app. `background` True loads on a thread, False loads before returning,
    and None leaves loading to the caller."""
    studio = Studio(Path(config_path), presenting, threaded=background is True)
    app = FastAPI(title="Open Inference Verifier", docs_url=None, redoc_url=None, openapi_url=None)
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
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"  # a kept page could show names after presenting is switched on
        return response

    def render(name: str, status: int = 200, **context) -> HTMLResponse:
        return HTMLResponse(templates.get_template(name).render(**context), status_code=status)

    def shell(request: Request, current: str | None = None, session_id: str | None = None):
        workspace = studio.workspace
        namer = views.Namer(workspace, studio.presenting) if workspace else None
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return {"presenting": studio.presenting, "path": path, "current": current, "state": studio.progress(),
                "nav": views.sidebar(workspace, namer, session_id) if workspace else []}, namer

    def notice(request: Request, title: str, lines: list[str], status: int = 200, detail: str = "",
               poll: bool = False, home: bool = False) -> HTMLResponse:
        frame, _ = shell(request)
        return render("notice.html", status, shell=frame, page_title=title,
                      notice={"title": title, "lines": lines, "detail": detail, "poll": poll, "home": home})

    def not_found(request: Request, what: str = "page") -> HTMLResponse:
        return notice(request, f"No {what} with that address", ["It may have moved since this page was opened."],
                      status=404, home=True)

    def held(request: Request) -> HTMLResponse | None:
        """The page to show in place of any other while there is nothing to show."""
        studio.refresh()
        if studio.state == "failed":
            return notice(request, "The studio could not start",
                          ["The config or the rules file could not be read. Fix it and reload this page."],
                          detail=redact(studio.error))
        if studio.workspace is None:
            return notice(request, "Reading sessions",
                          ["Finding past sessions and counting what each one holds. The first read of a large folder "
                           "takes a little while, and later opens come from the cache."], poll=True)
        return None

    def whole(text: str) -> int | None:
        return int(text) if text.isascii() and text.isdigit() else None

    @app.get("/")
    def sessions(request: Request):
        if (waiting := held(request)) is not None:
            return waiting
        frame, namer = shell(request, current="sessions")
        view = views.sessions_view(studio.workspace, namer)
        view["config"] = str(studio.config_path)
        return render("sessions.html", shell=frame, page_title="Sessions", view=view)

    @app.get("/sessions/{session_id}")
    def session(request: Request, session_id: str, page: str = "1"):
        if (waiting := held(request)) is not None:
            return waiting
        outcome = studio.workspace.outcomes.get(session_id)
        if outcome is None:
            return not_found(request, "session")
        number = whole(page)
        if number is None or not 1 <= number <= max(1, math.ceil(outcome.session.turns / views.PER_PAGE)):
            return not_found(request)
        try:
            turns = read_page(outcome.session, (number - 1) * views.PER_PAGE, views.PER_PAGE)
        except OSError:
            return not_found(request, "session file")
        frame, namer = shell(request, session_id=session_id)
        view = views.session_view(studio.workspace, outcome, turns, number, namer)
        return render("session.html", shell=frame, page_title=view["title"], view=view)

    @app.get("/sessions/{session_id}/turns/{index}")
    def turn(request: Request, session_id: str, index: str, part: str = ""):
        if (waiting := held(request)) is not None:
            return waiting
        outcome = studio.workspace.outcomes.get(session_id)
        position = whole(index)
        if outcome is None or position is None:
            return not_found(request, "session" if outcome is None else "prompt")
        try:
            found = read_page(outcome.session, position, 1)
        except OSError:
            return not_found(request, "session file")
        if not found:
            return not_found(request, "prompt")
        asked, record = found[0]
        proxy = studio.proxy(outcome.session.source)
        lifecycle = proxy.lifecycle([asked.response_id]).get(asked.response_id) if proxy and asked.response_id else None
        frame, namer = shell(request, session_id=session_id)
        view = views.turn_view(outcome, asked, record, lifecycle, proxy is not None, namer)
        if part:
            return render("_turn.html", t=view)
        return render("turn.html", shell=frame, page_title=f"Prompt {view['number']}, {view['title']}", t=view)

    @app.get("/rules")
    def rules(request: Request):
        if (waiting := held(request)) is not None:
            return waiting
        frame, _ = shell(request, current="rules")
        return render("rules.html", shell=frame, page_title="Rules", view=views.rules_view(studio.workspace))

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
            return not_found(request)
        return PlainTextResponse(str(error.detail), status_code=error.status_code)

    if background is True:
        studio.start()
    elif background is False:
        studio.load(workers=0)
    return app
