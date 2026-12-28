"""Reads the user's config file. Data stays where it is; the config only points at it."""
from __future__ import annotations

import math
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from oiv.guide import COPIED, DECIDES, NOTE
from oiv.home import DEFAULT as DEFAULT_DATA
from oiv.naming import Display
from oiv.platforms import PLATFORMS
from oiv.references.model import KINDS

DEFAULT_PORT = 8740


class ConfigError(ValueError):
    """A config file the program refuses, in words for the person who wrote it."""


def _path(value: str | None) -> Path | None:
    return Path(os.path.expanduser(value)) if value else None


@dataclass(frozen=True)
class Source:
    """Past sessions and where they are kept: a folder with one probe-run file per session, a folder of answers that
    came with a proof, or OpenCode's own database."""
    name: str
    runs: Path | None = None  # the folder, which the adapters "probe-runs" and "proofs" read
    questions: Path | None = None
    routes: Path | None = None
    proxy_db: Path | None = None
    model: str | None = None
    via: str | None = None
    settings: dict = field(default_factory=dict)
    adapter: str = "probe-runs"
    database: Path | None = None  # the database, which the adapter "opencode" reads
    verifier: Path | None = None  # the program that verifies a proof, which the adapter "proofs" calls
    trusted: dict = field(default_factory=dict)  # what its owner trusts, by the names the verifier knows, which a proof has to be about before it counts
    toys: bool = False  # true when the verifier may take a proof of a toy model, which never counts
    platform: str | None = None  # the id of its platform, for a source whose other settings do not tell it


@dataclass(frozen=True)
class ReferenceConfig:
    """Where one reference lives and what it is."""
    id: str
    label: str
    kind: str
    model: str
    adapter: str = "folder"
    path: Path | None = None
    reference_run: Path | None = None
    honest_runs: list[Path] = field(default_factory=list)
    questions: Path | None = None
    same_service: list[str] = field(default_factory=list)
    seed: int = 0
    weights: str | None = None
    seeds: dict = field(default_factory=dict)
    stated: frozenset = frozenset()  # the settings the config file itself gives for this reference


@dataclass(frozen=True)
class Validation:
    """Score files left by an earlier scoring run, to hold this program's numbers against."""
    reference: str
    source: str
    text_audit: Path | None = None
    text_audit_honest: Path | None = None
    first_token: Path | None = None
    answers: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Program:
    """A program on this computer that judges the responses of an authentication, as one more mechanism."""
    id: str
    name: str
    run: tuple[str, ...]  # the program and its arguments
    models: tuple[str, ...]  # the models it can judge
    gives: str  # "decides" or "note"
    looks_for: str
    share: float = 0.0  # its part of the 1 in 100, which places its line. A note has none
    needs: tuple[str, ...] = ("text",)  # what a response has to hold, in the words of the guide
    files: tuple[Path, ...] = ()  # the files it reads
    cost: str = "free"
    minutes: float = 10  # the longest it may take


@dataclass(frozen=True)
class Config:
    sources: list[Source] = field(default_factory=list)
    references: list[ReferenceConfig] = field(default_factory=list)
    validations: list[Validation] = field(default_factory=list)
    programs: list[Program] = field(default_factory=list)
    display: Display = field(default_factory=Display)
    rules: Path | None = None
    cache: Path = field(default_factory=lambda: Path(os.path.expanduser("~/.cache/oiv")))
    data: Path = field(default_factory=lambda: Path(os.path.expanduser(DEFAULT_DATA)))
    port: int = DEFAULT_PORT
    service_name: str | None = None
    service_url: str | None = None
    service_token_file: Path | None = None
    admin: bool = False  # turns on the pages for the owner alone
    models: Path | None = None  # the folder with the daily list of open models, for one of these pages
    guide: Path | None = None  # the file that lists the mechanisms OIV cannot run yet, for two of them
    path: Path | None = None  # the file all of this came from


def default_path() -> Path:
    return Path(os.environ.get("OIV_CONFIG") or os.path.expanduser("~/.config/oiv/config.toml"))


def _held_to_its_kind(reference: ReferenceConfig) -> ReferenceConfig:
    """Refuses what the folder loader refuses, in its words, whichever adapter reads the reference."""
    if reference.kind not in KINDS:
        raise ConfigError(f"reference {reference.id!r}: reference kind must be one of {', '.join(KINDS)}, found {reference.kind!r}")
    if reference.kind == "own-gpu" and not reference.weights:
        raise ConfigError(f"reference {reference.id!r}: an own-gpu reference needs the hash of the weights it ran, as weights")
    return reference


_TEXT, _WHOLE, _TEXTS, _TABLES = "text", "a whole number", "a list of text", "a table with one table for each test"
_WHOLES, _NAMES, _YES_OR_NO, _NUMBER = "a table of whole numbers", "a table of text", "true or false", "a number"
# What can read an entry, by the name the entry gives as its adapter, and the settings each one needs. The first is meant when none is named.
ADAPTERS = {
    "source": {"probe-runs": ["runs"], "opencode": [], "proofs": ["runs", "verifier"]},
    "reference": {"folder": ["path"], "probe-runs": ["reference_run"]},
}
# The sections written once, as [name], and the settings each may hold.
_ONCE = {
    "studio": {"port": _WHOLE, "rules": _TEXT, "cache": _TEXT, "data": _TEXT, "admin": _YES_OR_NO, "models": _TEXT, "guide": _TEXT},
    "service": {"name": _TEXT, "url": _TEXT, "token_file": _TEXT},
    "display": {"routers": _NAMES, "hosts": _NAMES, "providers": _NAMES},
}
# The sections written once for each entry, as [[name]]: their settings, the ones an entry needs, and the one that names it.
_EACH = {
    "source": ({"name": _TEXT, "adapter": _TEXT, "runs": _TEXT, "database": _TEXT, "questions": _TEXT, "routes": _TEXT,
                "proxy_db": _TEXT, "model": _TEXT, "via": _TEXT, "platform": _TEXT, "settings": _TABLES, "verifier": _TEXT, "trusted": _NAMES,
                "toys": _YES_OR_NO}, ("name",), "name"),
    "reference": ({"id": _TEXT, "label": _TEXT, "kind": _TEXT, "model": _TEXT, "adapter": _TEXT, "path": _TEXT,
                   "reference_run": _TEXT, "honest_runs": _TEXTS, "questions": _TEXT, "same_service": _TEXTS,
                   "seed": _WHOLE, "weights": _TEXT, "seeds": _WHOLES}, ("id", "model"), "id"),
    "validation": ({"reference": _TEXT, "source": _TEXT, "text_audit": _TEXT, "text_audit_honest": _TEXT,
                    "first_token": _TEXT, "answers": _WHOLES}, ("reference", "source"), "reference"),
    "program": ({"id": _TEXT, "name": _TEXT, "run": _TEXTS, "files": _TEXTS, "models": _TEXTS, "gives": _TEXT, "share": _NUMBER,
                 "needs": _TEXTS, "looks_for": _TEXT, "cost": _TEXT, "minutes": _NUMBER}, ("id", "name", "run", "models", "gives", "looks_for"), "id"),
}


def _listed(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _nth(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _is(kind: str, value) -> bool:
    whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
    if kind == _TEXT:
        return isinstance(value, str)
    if kind == _WHOLE:
        return whole(value)
    if kind == _YES_OR_NO:
        return isinstance(value, bool)
    if kind == _NUMBER:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == _TEXTS:
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if kind == _WHOLES:
        return isinstance(value, dict) and all(whole(v) for v in value.values())
    if kind == _NAMES:
        return isinstance(value, dict) and all(isinstance(v, str) for v in value.values())
    return isinstance(value, dict) and all(isinstance(v, dict) for v in value.values())


def _held_to_its_settings(where: str, table: dict, settings: dict) -> None:
    """Refuses a name the section does not have and a value of the wrong kind. No value is ever repeated."""
    for name, value in table.items():
        if name not in settings:
            if where == "[service]" and "token" in name.lower():
                raise ConfigError("[service]: the token is never written in the config. Keep it in a file of its own "
                                  "and name that file as token_file")
            raise ConfigError(f"{where}: {name!r} is not a setting. Settings are {_listed(settings)}")
        if not _is(settings[name], value):
            raise ConfigError(f"{where}: {name} must be {settings[name]}")


def _held_to_its_shape(data: dict) -> None:
    """Refuses a config whose sections, settings or values are not what the program reads.

    A slip such as a misspelled section would otherwise be passed over in silence and show
    up later as sessions without a reference or as a traceback.
    """
    sections = [*_ONCE, *_EACH]
    for name, value in data.items():
        if name in sections:
            continue
        kind = "section" if isinstance(value, (dict, list)) else "setting outside any section"
        raise ConfigError(f"the config has a {kind} named {name!r}. Sections are {_listed(sections)}")
    for name, settings in _ONCE.items():
        table = data.get(name, {})
        if not isinstance(table, dict):
            raise ConfigError(f"[{name}] is one table, written [{name}]")
        _held_to_its_settings(f"[{name}]", table, settings)
    port = data.get("studio", {}).get("port", DEFAULT_PORT)
    if not 1 <= port <= 65535:
        raise ConfigError("[studio]: port must be a whole number from 1 to 65535")
    for name, (settings, needed, title) in _EACH.items():
        entries = data.get(name, [])
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            raise ConfigError(f"{name} is a list of tables, each written [[{name}]]")
        for place, entry in enumerate(entries, start=1):
            named = entry.get(title)
            where = f"{name} {named!r}" if isinstance(named, str) and named else f"the {_nth(place)} {name}"
            _held_to_its_settings(where, entry, settings)
            needs = list(needed)
            if name in ADAPTERS:
                known = ADAPTERS[name]
                adapter = entry.get("adapter", next(iter(known)))
                if adapter not in known:
                    raise ConfigError(f"{where}: unknown adapter {adapter!r}. Adapters are {_listed(known)}")
                needs += known[adapter]
            platforms = [platform.id for platform in PLATFORMS]
            if "platform" in entry and entry["platform"] not in platforms:  # only a source can hold one
                raise ConfigError(f"{where}: unknown platform {entry['platform']!r}. Platforms are {_listed(platforms)}")
            for setting in needs:
                if not entry.get(setting):  # left out, or left as empty text
                    raise ConfigError(f"{where} needs {setting}")


def _database(source: dict) -> Path | None:
    """The database a source is read from. OpenCode's is where OpenCode puts it, unless the entry says otherwise."""
    if source.get("adapter") != "opencode":
        return None
    from oiv.sessions.opencode import DATABASE  # imported here, since that module needs this one

    return _path(source.get("database")) or DATABASE.expanduser()


def _program(entry: dict) -> Program:
    """One program of the config. What OIV could not run or count is refused."""
    from oiv.library import STANDARD  # imported here, since that module needs this one
    from oiv.verify import METHODS

    where, decides, share, minutes = f"program {entry['id']!r}", entry["gives"] == DECIDES, entry.get("share"), entry.get("minutes", Program.minutes)
    unknown = next((need for need in entry.get("needs", []) if need not in COPIED), None)
    if decides and share is None:
        raise ConfigError(f"{where} needs share, since it decides")
    for wrong, said in (
        (not re.fullmatch("[a-z0-9-]+", entry["id"]), "id may hold lower-case letters, digits and dashes"),
        (entry["id"] in METHODS or entry["id"].startswith(("own-", "proof-")), "another mechanism of OIV has this id"),
        (entry["name"].strip().lower() in {name.lower() for name, *_ in STANDARD.values()}, "another mechanism of OIV has this name"),
        (not entry["run"][0].strip(), "run must name the program first"),
        (not all(name.split("/")[-1].strip() for name in entry["models"]), "models holds an empty name"),
        (not all(name.strip() for name in entry.get("files", [])), "files holds an empty name"),
        (entry["gives"] not in (DECIDES, NOTE), f"gives must be {DECIDES} or {NOTE}"),
        (share is not None and not decides, "only a program that decides has a share"),
        (decides and not 0 < share < 1, "share must be a number over 0 and under 1"),
        (unknown is not None, f"needs does not take {unknown!r}. It takes {_listed(COPIED)}"),
        (not 0 < minutes <= 1440, "minutes must be a number over 0 and at most 1440"),
    ):
        if wrong:
            raise ConfigError(f"{where}: {said}")
    return Program(
        id=entry["id"], name=entry["name"], run=tuple(map(os.path.expanduser, entry["run"])), models=tuple(entry["models"]), gives=entry["gives"],
        looks_for=entry["looks_for"], share=float(share or 0), needs=tuple(entry.get("needs", Program.needs)), files=tuple(map(_path, entry.get("files", []))),
        cost=entry.get("cost") or Program.cost, minutes=minutes)


def _held_together(programs: list[Program]) -> list[Program]:
    """Refuses two programs that nobody could tell apart, and shares that leave nothing for the text audit."""
    from oiv.pipeline import _model  # imported here, since that module needs this one

    for setting in ("id", "name"):
        names = [getattr(program, setting) for program in programs]
        if twice := next((name for name in names if names.count(name) > 1), None):
            raise ConfigError(f"two programs have the {setting} {twice!r}")
    for model in dict.fromkeys(_model(name) for program in programs for name in program.models):
        whole = math.fsum(program.share for program in programs if model in map(_model, program.models))
        if whole >= 1:
            raise ConfigError(f"the shares of the programs for {model!r} add up to {whole:g}. Keep them under 1, since the text audit takes the rest")
    return programs


def load_config(path: Path | None = None) -> Config:
    path = Path(path) if path else default_path()
    if not path.exists():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"the file is not valid TOML ({error})") from None
    _held_to_its_shape(data)
    studio = data.get("studio", {})
    service = data.get("service", {})
    shown = data.get("display", {})
    sources = [
        Source(
            name=s["name"], runs=_path(s.get("runs")), questions=_path(s.get("questions")), routes=_path(s.get("routes")),
            proxy_db=_path(s.get("proxy_db")), model=s.get("model"), via=s.get("via"), settings=dict(s.get("settings", {})),
            adapter=s.get("adapter", "probe-runs"), database=_database(s), verifier=_path(s.get("verifier")),
            trusted=dict(s.get("trusted", {})), toys=s.get("toys", False), platform=s.get("platform"),
        )
        for s in data.get("source", [])
    ]
    references = [
        _held_to_its_kind(ReferenceConfig(
            id=r["id"], label=r.get("label", r["id"]), kind=r.get("kind", "maker-api"), model=r["model"],
            adapter=r.get("adapter", "folder"), path=_path(r.get("path")), reference_run=_path(r.get("reference_run")),
            honest_runs=[_path(p) for p in r.get("honest_runs", [])], questions=_path(r.get("questions")),
            same_service=list(r.get("same_service", [])), seed=int(r.get("seed", 0)), weights=r.get("weights"), seeds=dict(r.get("seeds", {})),
            stated=frozenset(r),
        ))
        for r in data.get("reference", [])
    ]
    validations = [
        Validation(
            reference=v["reference"], source=v["source"], text_audit=_path(v.get("text_audit")),
            text_audit_honest=_path(v.get("text_audit_honest")), first_token=_path(v.get("first_token")),
            answers=dict(v.get("answers", {})),
        )
        for v in data.get("validation", [])
    ]
    return Config(
        sources=sources, references=references, validations=validations, programs=_held_together([_program(p) for p in data.get("program", [])]),
        display=Display(routers=dict(shown.get("routers", {})), hosts=dict(shown.get("hosts", {})),
                        providers=dict(shown.get("providers", {}))),
        rules=_path(studio.get("rules")), cache=_path(studio.get("cache")) or Path(os.path.expanduser("~/.cache/oiv")),
        data=_path(studio.get("data")) or Path(os.path.expanduser(DEFAULT_DATA)), port=int(studio.get("port", DEFAULT_PORT)),
        service_name=service.get("name") or None, service_url=service.get("url"), service_token_file=_path(service.get("token_file")),
        admin=studio.get("admin", False), models=_path(studio.get("models")), guide=_path(studio.get("guide")), path=path,
    )
