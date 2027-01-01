"""What every page of the studio reads from.

When it starts it reads the past sessions and nothing else. Nothing is measured, asked or
fetched until somebody presses a button for it.
"""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from pathlib import Path
from typing import NamedTuple

from fastapi import Request
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.datastructures import QueryParams

from oiv.config import ConfigError, load_config
from oiv.home import Home, HomeError
from oiv.library import Library
from oiv.pipeline import Workspace
from oiv.references.model import whole as whole_text
from oiv.references.probe_runs import Unloadable
from oiv.reports import Reports
from oiv.rules.model import RulesError
from oiv.sessions.probe_runs import SourceError
from oiv.sessions.proxy_db import ProxyDb
from oiv.store import CacheError
from oiv.studio import words
from oiv.studio.jobs import Jobs

HERE = Path(__file__).parent
PATIENCE = 2.0  # how many seconds a page waits for files that changed to be read again, before it shows what was read earlier
FORM = 200_000  # characters of a form, which is more than any page here sends
# The pages in the sidebar, by the name a page gives itself: its address, its label, its icon and the step it shows.
PLACES = {
    "sessions": ("/", "Sessions", "sessions", "Audit and prove"),
    "authenticate": ("/authenticate", "Authenticate", "loupe", "Audit"),
}
# The quieter pages at the foot of it, in the same shape.
FOOT = {
    "live": ("/live", "Guardrails", "lock", "Pay"),
    "reports": ("/reports", "Reports", "report", "Report"),
    "settings": ("/settings", "Keys", "key", ""),
}
# The pages for the owner alone, which the config turns on with admin, in the same shape.
ADMIN = {
    "requests": ("/requests", "Requests", "target", "Audit"),
    "models": ("/models", "Hot models", "rise", ""),
    "mechanisms": ("/mechanisms", "Verification mechanisms", "shield", "Attest"),
    "attack": ("/attack", "Attack", "target", "Attack"),
}
# What a page says when the files could not be read, by the step that failed: what happened, then what to do about it.
FAILED = {
    "config": ("OIV could not read the settings file.", "Fix it and reload this page."),
    "rules": ("OIV could not read the rules file.", "Fix it and reload this page."),
    "source": ("OIV could not read a file that the settings file names.", "Fix it, or change the settings file, and reload this page."),
    "cache": ("OIV could not use its saved data.", "The line under this one says why and what to do."),
    "other": ("OIV stopped reading the sessions with an error that names no file.", "Start the studio again."),
}


def failure(error: BaseException) -> tuple[str, str]:
    """The step a failure belongs to, as a key of FAILED or "reference", and what it said."""
    if isinstance(error, ConfigError):  # written for a reader, so its own words are enough
        steps = ((RulesError, "rules"), (SourceError, "source"), (Unloadable, "reference"))
        return next((step for kind, step in steps if isinstance(error, kind)), "config"), str(error)
    if isinstance(error, CacheError):  # the store's own line, the one a command prints
        return "cache", str(error)
    return "other", str(error) if isinstance(error, (HomeError, ValueError)) and str(error) else f"{type(error).__name__}: {error}"


def _stamp(path) -> tuple:
    try:
        status = Path(path).stat()
        return status.st_size, status.st_mtime_ns
    except OSError:
        return ("absent",)


def _folders(runs: Path | None) -> list[Path]:
    """The folders a source's run files lie in. Adding a file to one of them or taking one away changes the folder's own time."""
    try:
        return [runs, *(entry for entry in sorted(runs.iterdir()) if entry.is_dir())] if runs else []
    except OSError:
        return [runs]


class Now(NamedTuple):
    """What one request is answered from: a workspace, its library and the state that goes with them, taken together."""
    workspace: Workspace | None
    library: Library | None
    state: str
    where: str
    error: str
    stale: str


def _version() -> str:
    """Another one for every change to the templates, the styles or the script. An open tab learns from it that a newer
    studio answers than the one its own page came from."""
    files = sorted([*(HERE / "templates").rglob("*.html"), *(HERE / "static").glob("*.css"), *(HERE / "static").glob("*.js")])
    return hashlib.sha256(b"".join(file.read_bytes() for file in files)).hexdigest()[:12]


class Kept:
    """The last few things a page worked out, so that a page that asks again does not work them out again."""

    def __init__(self, most: int):
        self._most, self._held = most, OrderedDict()
        self._lock = threading.Lock()  # requests are answered on several threads

    def __len__(self) -> int:
        return len(self._held)

    def once(self, key: tuple, work):
        """What is kept under a key, or what `work` finds now."""
        with self._lock:
            if key in self._held:
                self._held.move_to_end(key)
                return self._held[key]
        found = work()
        with self._lock:
            self._held[key] = found
            while len(self._held) > self._most:
                self._held.popitem(last=False)
        return found


class Studio:
    """What the pages read from: the sessions, what they can be verified with, the reports and the work that is going on."""

    def __init__(self, config_path: Path, threaded: bool = False):
        path = Path(config_path)
        self.config_path, self.threaded = path.parent.resolve() / path.name, threaded  # in full, since pages name it
        self.workspace: Workspace | None = None
        self.library: Library | None = None
        self.state, self.error = "reading", ""
        self.where = ""  # the step that failed while the state is "failed", a key of FAILED
        self.stale = ""  # what could not be read again, while the pages still show an earlier read
        self.owner: bool | None = None  # the config's admin switch, unknown until a read succeeds
        self.models: Path | None = None  # the folder of the daily list of models, when the config names one
        self.guide: Path | None = None  # the list of mechanisms that OIV cannot run yet, when the config names one
        self.jobs = Jobs(threaded)
        self._watched: list[Path] = [self.config_path]
        self._seen: dict | None = None
        self._loading = False
        self._lock = threading.Lock()
        self._proxies: dict[str, ProxyDb | None] = {}
        self._templates = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined,
                                      trim_blocks=True, lstrip_blocks=True)
        self._templates.globals.update(version=_version(), places=PLACES, foot=FOOT, words=words)

    @property
    def home(self) -> Home:
        return self.library.home

    @property
    def reports(self) -> Reports:
        return Reports(self.home)

    # one state for one request ------------------------------------------------------------
    def now(self) -> Now:
        """The workspace and its state, read together. A request takes this once and answers from it,
        so files read again in the middle of a request cannot leave it with half of each."""
        with self._lock:
            return Now(self.workspace, self.library, self.state, self.where, self.error, self.stale)

    def _show(self, **changes) -> None:
        """Changes what requests are answered from, in one step."""
        with self._lock:
            for name, value in changes.items():
                setattr(self, name, value)

    # reading the sessions ---------------------------------------------------------------
    def _stamps(self) -> dict:
        """How the files a read depends on look now: the config, the rules file, each source's routes
        and question files, the folders its run files lie in, and each run file that could not be read."""
        return {str(path): _stamp(path) for path in self._watched}

    def open(self) -> None:
        """Reads the sessions. No reference is looked at.

        When the files cannot be read, an earlier read stays in use and `stale` says what
        could not be read again. With no earlier read the state is "failed".
        """
        self._proxies = {}
        self._show(state="reading", error="")
        try:
            config = load_config(self.config_path)
            beside = [path for source in config.sources
                      for path in (source.routes, source.questions, *_databases(source), *_folders(source.runs))]
            self._watched = [self.config_path, *(path for path in (config.rules, *beside) if path)]
            self._seen = self._stamps()
            workspace = Workspace(config, self.config_path)
            library = Library(config, Home(config.data), workspace.store)
        except Exception as error:  # whatever is wrong with the files, a page has to say so
            self._seen = self._stamps()
            where, said = failure(error)
            happened, _ = FAILED.get(where, FAILED["other"])
            if self.workspace is not None:
                # the error's words are written to follow "In <file>, ", and here they start a sentence of their own
                self._show(state="ready", stale=f"{happened} {said[:1].upper()}{said[1:].rstrip('.')}.")
            else:
                self._show(state="failed", where=where, error=said, stale="")
            return
        # A run file that could not be read is watched from here on, so mending it shows on the next page.
        marked = [session.path for session in workspace.sessions if session.error]
        self._watched += marked
        self._seen = {**self._seen, **{str(path): _stamp(path) for path in marked}}
        self._show(workspace=workspace, library=library, owner=config.admin, models=config.models, guide=config.guide, state="ready", where="", stale="")

    def start(self) -> threading.Thread | None:
        """Reads on a thread of its own, so pages answer in the meantime. None when one is at it already."""
        with self._lock:
            if self._loading:
                return None
            self._loading, self.state = True, "reading"

        def run() -> None:
            try:
                self.open()
            finally:
                self._loading = False

        reading = threading.Thread(target=run, name="oiv-load", daemon=True)
        reading.start()
        return reading

    def refresh(self) -> None:
        """Reads everything again when a file the last read depended on changed since then.

        Most of it comes from the cache, so the page that meets the change waits for it and
        shows what is there now. One that would wait too long shows what was read before.
        """
        if self._loading or self._seen is None or self._stamps() == self._seen:
            return
        if self.threaded:
            reading = self.start()
            if reading is not None:
                reading.join(PATIENCE)
        else:
            self.open()

    # pages ------------------------------------------------------------------------------
    def admin(self) -> bool:
        """True when the config turns on the pages for the owner alone."""
        return self.owner is True

    def owned(self) -> dict:
        """The owner's pages for the sidebar. The list of models stands there once the config names its folder."""
        return {name: place for name, place in ADMIN.items() if name != "models" or self.models} if self.admin() else {}

    def page(self, request: Request, template: str, *, place: str = "", title: str = "", status: int = 200, **context) -> HTMLResponse:
        """One page inside the frame every page shares. `place` is the page's name in the sidebar."""
        cookies = request.cookies
        # Without a cookie the theme is left out, and the page follows what the system is set to.
        frame = {"place": place, "title": title, "theme": theme if (theme := cookies.get("oiv-theme")) in ("light", "dark") else "",
                 "folded": {part for part in cookies.get("oiv-folded", "side").split(".") if part}, "stale": words.shown(self.now().stale),
                 "address": request.url.path, "admin": self.admin(), "owned": self.owned()}
        # Stored text can hold half of a two-part character, and a page with one in it cannot be sent.
        return HTMLResponse(whole_text(self._templates.get_template(template).render(frame=frame, **context)), status_code=status)

    def part(self, template: str, **context) -> HTMLResponse:
        """A piece of a page, for a page that is open already."""
        return HTMLResponse(whole_text(self._templates.get_template(template).render(**context)))

    def notice(self, request: Request, title: str, lines: list[str], *, status: int = 200, detail: str = "", live: bool = False,
               back: tuple[str, str] | None = None, place: str = "") -> HTMLResponse:
        """A page with a few words and nothing else. `live` makes it ask again until there is more to show."""
        return self.page(request, "notice.html", place=place, title=title, status=status,
                         notice={"title": title, "lines": lines, "detail": words.shown(detail), "live": live, "back": back})

    def not_found(self, request: Request, what: str = "page", back: tuple[str, str] = ("/", "Sessions")) -> HTMLResponse:
        return self.notice(request, f"No {what} with that address", ["It may have moved since you opened this page."], status=404, back=back)

    def taken(self, request: Request) -> tuple[Now, HTMLResponse | None]:
        """What this request is answered from, taken once, and the page to show in place of any other
        while there is nothing to show."""
        self.refresh()
        now = self.now()
        if now.state != "failed" and now.workspace is not None:
            return now, None
        if now.state == "failed":
            return now, self.notice(request, "The studio could not start", [" ".join(FAILED.get(now.where, FAILED["other"]))], detail=now.error)
        return now, self.notice(request, "Reading your sessions", ["The first read takes a little while. Later reads go faster."], live=True)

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


def _databases(source) -> list[Path]:
    """The database a source reads, with the file its newest writes go to first."""
    path = getattr(source, "database", None)
    return [path, path.with_name(path.name + "-wal")] if path else []


async def form(request: Request) -> QueryParams:
    """What a form on one of these pages sent. A page asks for it with Depends, so that only this part waits on the server's
    own loop. The page itself is made on a thread, and calls that pass through the studio at the same time go on."""
    body = b""
    async for piece in request.stream():
        body += piece
        if len(body) > FORM:
            break
    return QueryParams(body[:FORM].decode("utf-8", "replace"))


def whole(text: str) -> int | None:
    """A page number or a prompt's place, from an address. More digits than any file has lines is no number here."""
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 12 else None

