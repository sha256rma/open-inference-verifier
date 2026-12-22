"""How a host is named on screen, and how names are hidden while presenting."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

HIDDEN = "[hidden]"
_ADDRESS = re.compile(r"(https?://)[^/\s\"'<>]+")


@dataclass(frozen=True)
class Display:
    """Display names from the user's config. Nothing here ships with the code."""
    routers: dict[str, str] = field(default_factory=dict)
    hosts: dict[str, str] = field(default_factory=dict)
    providers: dict[str, str] = field(default_factory=dict)


def host_label(provider: str | None, via: str | None, display: Display) -> str:
    """Turns the provider a response reported into the name a person reads.

    "router:Name" reads "Name via Router", "generic:host" reads as that host, and a bare
    name reads as itself, with the source's router added when the whole source used one.
    """
    if not provider:
        return "Unknown host"
    if provider.startswith("generic:"):
        host = provider.split(":", 1)[1]
        return display.hosts.get(host, host)
    if ":" in provider:
        router, name = provider.split(":", 1)
        return f"{display.providers.get(name, name)} via {display.routers.get(router, router)}"
    name = display.providers.get(provider, provider)
    return f"{name} via {display.routers.get(via, via)}" if via else name


def _letters(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        out = chr(ord("A") + rest) + out
    return out


class Masker:
    """Replaces host names with Host A, Host B and so on, in sorted order so letters stay put."""

    def __init__(self, labels: Iterable[str], identifiers: dict[str, list[str]] | None = None):
        ordered = sorted(set(labels))
        self._labels = {name: f"Host {_letters(i)}" for i, name in enumerate(ordered)}
        strings = {name for name in ordered if name}
        for values in (identifiers or {}).values():
            strings.update(v for v in values if v)
        # Longest first, so a name inside a longer name never leaves the rest of it showing.
        self._strings = sorted(strings, key=len, reverse=True)
        self._known = re.compile("|".join(re.escape(s) for s in self._strings), re.IGNORECASE) if self._strings else None

    def label(self, name: str) -> str:
        return self._labels.get(name, "Host")

    def scrub(self, text: str) -> str:
        """Hides every known host identifier inside free text, in any case, and the host of any address."""
        text = _ADDRESS.sub(r"\1" + HIDDEN, text)
        return self._known.sub(HIDDEN, text) if self._known else text


def titles(sessions, display: Display, tz=None) -> dict[str, tuple[str, str]]:
    """A title and a second line for every session.

    The title is the host. Where several sessions share a host, the second line tells them
    apart by day, by route number when the host was reached over several routes, and by
    time of day when those still repeat.
    """
    label = {s.id: host_label(s.provider, s.via, display) for s in sessions}
    shared = Counter(label.values())
    routes: dict[str, list[str]] = {}
    for s in sessions:
        known = routes.setdefault(label[s.id], [])
        if s.route not in known:
            known.append(s.route)
    for known in routes.values():
        known.sort()

    def second(s, with_time: bool) -> str:
        parts = []
        when = datetime.fromtimestamp(s.started, tz) if s.started is not None else None
        if when is not None:
            parts.append(f"{when.day} {when.strftime('%B %Y')}")
        known = routes[label[s.id]]
        if len(known) > 1:
            parts.append(f"route {known.index(s.route) + 1} of {len(known)}")
        if with_time and when is not None:
            parts.append(when.strftime("%H:%M"))
        return ", ".join(parts)

    out = {}
    plain = {s.id: second(s, False) if shared[label[s.id]] > 1 else "" for s in sessions}
    repeats = Counter((label[s.id], plain[s.id]) for s in sessions)
    for s in sessions:
        again = shared[label[s.id]] > 1 and repeats[(label[s.id], plain[s.id])] > 1
        out[s.id] = (label[s.id], second(s, True) if again else plain[s.id])
    return out
