"""The local studio. One process on this machine that makes every page itself."""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from oiv.home import HomeError
from oiv.store import CacheError
from oiv.studio.core import FAILED, HERE, Studio
from oiv.studio.pages import attack, authenticate, building, live, mechanisms, models, reports, requests, sessions, settings, standing, verification

HOSTS = ["127.0.0.1", "localhost"]
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
          "form-action 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'")
OWNED = ("/requests", "/models", "/mechanisms", "/attack")  # addresses for the admin alone
OPEN = building.ADDRESS  # except the simple way to build a verification, once it names a model, a session or a build
PAGES = (sessions, verification, authenticate, building, mechanisms, live, standing, requests, models, attack, reports, settings)  # an address under /mechanisms/new is matched before the one of any mechanism


class Guard:
    """Holds every answer to what a browser may do with it, and lets only this studio's own pages change anything.

    It is written against the plain interface of the server, so that an answer which is
    streamed passes through piece by piece.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = POLICY
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "same-origin"
                # Styles are kept and asked about each time, so a newer copy shows at once. Pages hold prompts and answers, so
                # a browser keeps no copy of them on disk.
                headers["Cache-Control"] = "no-cache" if scope["path"].startswith("/static/") else "no-store"
            await send(message)

        if scope["method"] not in ("GET", "HEAD", "OPTIONS") and not _own(scope, Headers(scope=scope)):
            return await PlainTextResponse("Only a page of this studio can do that.", status_code=403)(scope, receive, with_headers)
        # A request for the head of a page is answered like one for the page, and the server leaves the body out.
        await self.app({**scope, "method": "GET"} if scope["method"] == "HEAD" else scope, receive, with_headers)


def _own(scope, asked: Headers) -> bool:
    """False for a request that a page of another site sent. A program that is no browser names neither an origin nor a site."""
    origin, site = asked.get("origin"), asked.get("sec-fetch-site")
    return (origin is None or origin == f"{scope['scheme']}://{asked.get('host', '')}") and (site is None or site in ("same-origin", "none"))


def owned(request: Request) -> bool:
    """True for an address that only the admin may open. It reads the path the router matches, which no Host header bends."""
    path = request.scope["path"]
    if path == OPEN or path.startswith(OPEN + "/"):
        return request.method == "GET" and path == OPEN and not any(request.query_params.get(name) for name in ("model", "session", "run"))
    return any(path == top or path.startswith(top + "/") for top in OWNED)


def create_app(config_path: Path, background: bool | None = True, allowed_hosts: list[str] | None = None) -> FastAPI:
    """The studio as an app. `background` True reads and works on threads of their own, False does
    both before it answers, and None leaves reading to the caller."""
    studio = Studio(Path(config_path), threaded=background is True)
    # Nothing is sent anywhere, so the telemetry FastAPI has built in stays off whatever the environment asks for.

    async def admin_only(request: Request) -> None:
        # Before a read succeeds every page shows a notice alone, so nothing waits for the switch.
        if owned(request) and studio.owner is False:
            raise HTTPException(404)

    app = FastAPI(title="Open Inference Verifier", docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(admin_only)],
                  telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False})
    app.state.studio = studio
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*HOSTS, *(allowed_hosts or [])])
    app.add_middleware(Guard)  # the last one added is the first a request meets, so a refusal of the other passes through it too
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    for page in PAGES:
        page.add(app, studio)

    @app.get("/healthz")
    def healthz():
        return JSONResponse({"ok": True})

    @app.exception_handler(CacheError)
    def without_the_cache(request: Request, error: CacheError):
        """The cache can fail while a page is made, since a disk fills up and another copy can hold it."""
        happened, to_do = FAILED["cache"]
        return studio.notice(request, happened.rstrip("."), [to_do], status=503, detail=str(error))

    @app.exception_handler(HomeError)
    def without_the_folder(request: Request, error: HomeError):
        return studio.notice(request, "OIV could not save this", [f"{str(error)[:1].upper()}{str(error)[1:]}."], status=503, back=("/", "Sessions"))

    @app.exception_handler(HTTPException)
    def refused(request: Request, error: HTTPException):
        if error.status_code == 404:
            return studio.not_found(request)
        return PlainTextResponse(str(error.detail), status_code=error.status_code)

    if background is True:
        studio.start()
    elif background is False:
        studio.open()
    return app
