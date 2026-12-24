"""How a host and a session are named on screen."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime


ROUTERS = {"openrouter": "OpenRouter"}  # routers this program knows by itself


@dataclass(frozen=True)
class Display:
    """Display names from the user's config."""
    routers: dict[str, str] = field(default_factory=dict)
    hosts: dict[str, str] = field(default_factory=dict)
    providers: dict[str, str] = field(default_factory=dict)

    def router(self, name: str) -> str:
        return self.routers.get(name) or ROUTERS.get(name, name)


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
        return f"{display.providers.get(name, name)} via {display.router(router)}"
    name = display.providers.get(provider, provider)
    return f"{name} via {display.router(via)}" if via else name


def route_numbers(sessions, label: dict[str, str]) -> dict[str, str]:
    """Which of its host's routes each session went over, as "route 2 of 4". Empty for a host that was
    reached over one. `label` gives the host's name for each session."""
    routes: dict[str, set] = {}
    for s in sessions:
        routes.setdefault(label[s.id], set()).add(s.route)
    known = {host: sorted(found) for host, found in routes.items()}
    return {s.id: f"route {known[label[s.id]].index(s.route) + 1} of {len(known[label[s.id]])}" if len(known[label[s.id]]) > 1 else ""
            for s in sessions}


def titles(sessions, display: Display, tz=None) -> dict[str, tuple[str, str]]:
    """A title and a second line for every session.

    The title is the host. The second line gives the day, the number of the route when the
    host was reached over several, and the time of day when those still repeat.
    """
    label = {s.id: host_label(s.provider, s.via, display) for s in sessions}
    routes = route_numbers(sessions, label)

    def second(s, with_time: bool) -> str:
        parts = []
        when = datetime.fromtimestamp(s.started, tz) if s.started is not None else None
        if when is not None:
            parts.append(f"{when.day} {when.strftime('%B %Y')}")
        if routes[s.id]:
            parts.append(routes[s.id])
        if with_time and when is not None:
            parts.append(when.strftime("%H:%M"))
        return ", ".join(parts)

    out = {}
    plain = {s.id: second(s, False) for s in sessions}
    repeats = Counter((label[s.id], plain[s.id]) for s in sessions)
    for s in sessions:
        again = repeats[(label[s.id], plain[s.id])] > 1
        out[s.id] = (label[s.id], second(s, True) if again else plain[s.id])
    return out
