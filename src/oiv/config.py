"""Reads the user's config file. Data stays where it is; the config only points at it."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from oiv.naming import Display
from oiv.references.model import KINDS

DEFAULT_PORT = 8740


class ConfigError(ValueError):
    """A config file the program refuses, in words for the person who wrote it."""


def _path(value: str | None) -> Path | None:
    return Path(os.path.expanduser(value)) if value else None


@dataclass(frozen=True)
class Source:
    """A folder of past sessions, one probe-run file per session."""
    name: str
    runs: Path
    questions: Path | None = None
    routes: Path | None = None
    proxy_db: Path | None = None
    model: str | None = None
    via: str | None = None
    settings: dict = field(default_factory=dict)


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
class Config:
    sources: list[Source] = field(default_factory=list)
    references: list[ReferenceConfig] = field(default_factory=list)
    validations: list[Validation] = field(default_factory=list)
    display: Display = field(default_factory=Display)
    rules: Path | None = None
    cache: Path = field(default_factory=lambda: Path(os.path.expanduser("~/.cache/oiv")))
    port: int = DEFAULT_PORT
    presenting: bool = False
    service_url: str | None = None
    service_token_file: Path | None = None


def default_path() -> Path:
    return Path(os.environ.get("OIV_CONFIG") or os.path.expanduser("~/.config/oiv/config.toml"))


def _held_to_its_kind(reference: ReferenceConfig) -> ReferenceConfig:
    """Refuses what the folder loader refuses, in its words, whichever adapter reads the reference."""
    if reference.kind not in KINDS:
        raise ConfigError(f"reference {reference.id!r}: reference kind must be one of {', '.join(KINDS)}, found {reference.kind!r}")
    if reference.kind == "own-gpu" and not reference.weights:
        raise ConfigError(f"reference {reference.id!r}: an own-gpu reference needs the hash of the weights it ran, as weights")
    return reference


def load_config(path: Path | None = None) -> Config:
    path = Path(path) if path else default_path()
    if not path.exists():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"the file is not valid TOML ({error})") from None
    studio = data.get("studio", {})
    service = data.get("service", {})
    shown = data.get("display", {})
    sources = [
        Source(
            name=s["name"], runs=_path(s["runs"]), questions=_path(s.get("questions")), routes=_path(s.get("routes")),
            proxy_db=_path(s.get("proxy_db")), model=s.get("model"), via=s.get("via"), settings=dict(s.get("settings", {})),
        )
        for s in data.get("source", [])
    ]
    references = [
        _held_to_its_kind(ReferenceConfig(
            id=r["id"], label=r.get("label", r["id"]), kind=r.get("kind", "maker-api"), model=r["model"],
            adapter=r.get("adapter", "folder"), path=_path(r.get("path")), reference_run=_path(r.get("reference_run")),
            honest_runs=[_path(p) for p in r.get("honest_runs", [])], questions=_path(r.get("questions")),
            same_service=list(r.get("same_service", [])), seed=int(r.get("seed", 0)), weights=r.get("weights"), seeds=dict(r.get("seeds", {})),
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
        sources=sources, references=references, validations=validations,
        display=Display(routers=dict(shown.get("routers", {})), hosts=dict(shown.get("hosts", {})),
                        providers=dict(shown.get("providers", {}))),
        rules=_path(studio.get("rules")), cache=_path(studio.get("cache")) or Path(os.path.expanduser("~/.cache/oiv")),
        port=int(studio.get("port", DEFAULT_PORT)), presenting=bool(studio.get("presenting", False)),
        service_url=service.get("url"), service_token_file=_path(service.get("token_file")),
    )
