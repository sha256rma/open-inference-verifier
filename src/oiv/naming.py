"""How a host is named on screen, and how names are hidden while presenting."""
from __future__ import annotations

import itertools
import random
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

HIDDEN = "[hidden]"
LETTERS = ("letters", "hosts", "1")  # Where a store keeps the letters dealt to hosts: the kind, the key and the version.
_DEAL = random.SystemRandom()  # Letters must not follow from the names, so they come from the system and not from a seed.
_DEALING = threading.Lock()
HOST_COLUMNS = frozenset({"base_url", "final_base_url", "model_path", "provider"})  # The columns of a proxy record that name a host.
# An address without its scheme: what follows "://" up to the next space, quote or angle bracket. The path goes with
# the host, since services lay their paths out their own way and a path can name its host. JSON may write "/" as "\/",
# so "\/\/" is read as "//", and a backslash in front of a quote is left to close the text it stands in.
_ADDRESS = re.compile(r"""(:\\?/\\?/)[^/\s"'<>\\](?:[^\s"'<>\\]|\\(?!["']))*""")


# A path by its shape: it starts with / or ~/ at the start of the text or after a space, a quote,
# a bracket or an equals sign, and it ends at the next space, quote, bracket, comma or semicolon.
_PATH = re.compile(r"""(?<![^\s'"(=\[])~?(?:/[^\s/'"()\[\]<>,;]+)+""")


def without_folders(text: str, known: Iterable = ()) -> str:
    """Text with each file named without the folders above it.

    The folders above a file name the machine and the person who uses it. A path given in
    `known` is found whole, whatever its folders are called. Any other path is found by its
    shape, so one with a space in it is cut only up to the space.
    """
    for path in sorted({str(path) for path in known if path}, key=len, reverse=True):
        name = path.rstrip("/").rsplit("/", 1)[-1]
        if name:
            text = text.replace(path, name)
    return _PATH.sub(lambda found: found[0].rsplit("/", 1)[1], text)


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
    """Replaces host names with Host A, Host B and so on, and hides them inside text.

    Letters are dealt at random, so a letter says nothing about the name behind it, and a
    name keeps the letter it was dealt. `given` holds the letters dealt before, as name to
    number, where 0 reads Host A. The names in it keep theirs, and new names take the next
    free numbers in random order. `letters` is every name's number afterwards, to be kept
    for the next time.
    """

    def __init__(self, labels: Iterable[str], identifiers: dict[str, list[str]] | None = None,
                 given: dict[str, int] | None = None):
        names = set(labels)
        self.letters: dict[str, int] = {}
        taken: set[int] = set()
        for name, number in (given or {}).items():
            # A number that cannot be right, or that an earlier name holds, is left out, and its name is dealt again.
            if type(number) is int and number >= 0 and number not in taken:
                self.letters[name] = number
                taken.add(number)
        fresh = [name for name in names if name not in self.letters]
        _DEAL.shuffle(fresh)
        self.letters.update(zip(fresh, (number for number in itertools.count() if number not in taken)))
        self._labels = {name: f"Host {_letters(number)}" for name, number in self.letters.items()}
        strings = {name for name in names if name}
        for values in (identifiers or {}).values():
            strings.update(v for v in values if v)
        # Longest first, so a name inside a longer name never leaves the rest of it showing.
        self._strings = sorted(strings, key=len, reverse=True)
        self._known = re.compile("|".join(re.escape(s) for s in self._strings), re.IGNORECASE) if self._strings else None

    @classmethod
    def kept(cls, store, labels: Iterable[str], identifiers: dict[str, list[str]] | None = None) -> "Masker":
        """A masker whose letters come from the store and go back to it, so a host keeps its letter from one run to the next."""
        with _DEALING:
            given = store.get(*LETTERS)
            masker = cls(labels, identifiers, given if isinstance(given, dict) else None)
            if masker.letters != given:
                store.put(*LETTERS, masker.letters)
        return masker

    @staticmethod
    def host(address) -> str:
        """The host name inside an address, without its scheme, user, port and path. Empty when the value is no address."""
        text = address.strip() if isinstance(address, str) else ""
        if not text or any(c.isspace() for c in text):
            return ""
        rest = re.split(r"[/?#]", text.split("://", 1)[-1].lstrip("/"), maxsplit=1)[0].rsplit("@", 1)[-1]
        if rest.startswith("["):  # an address in numbers and colons, which is written inside brackets
            return rest[1:].partition("]")[0]
        return rest.partition(":")[0]

    def label(self, name: str) -> str:
        return self._labels.get(name, "Host")

    def scrub(self, text: str) -> str:
        """Hides every known host identifier inside free text, in any case, and any address from its host to its end."""
        text = _ADDRESS.sub(r"\1" + HIDDEN, text)
        return self._known.sub(HIDDEN, text) if self._known else text

    def column(self, name: str, text: str) -> str:
        """One column of a proxy record. A column that names a host is hidden whole, since no list of known names covers it."""
        return HIDDEN if name in HOST_COLUMNS and text else self.scrub(text)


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
