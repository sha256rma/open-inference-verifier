"""The hosts behind the router: who serves a model at what price, and which of them answered a session.

The router's list for a model is public and answers without a key. It is read when
somebody asks for it and kept in the data folder, since the price a session paid can only
be matched with a list of about the same time.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from oiv.home import Home
from oiv.prices import Listing, address, listings, who_charged
from oiv.sessions import opencode
from oiv.sessions.probe_runs import Session
from oiv.wire import WireError, get_json


class NoHosts(ValueError):
    """The router names no host for a model. The message is a sentence for a reader."""


@dataclass(frozen=True)
class PriceList:
    model: str
    read_at: float
    listings: list[Listing]

    def host(self, tag: str) -> Listing | None:
        return next((listing for listing in self.listings if listing.tag == tag), None)


@dataclass(frozen=True)
class Found:
    """What is known about the host of a session."""
    listing: Listing | None = None  # the host that answered, or the one that answered most calls
    shares: dict[str, int] = field(default_factory=dict)  # calls by host
    alike: tuple[str, ...] = ()  # hosts that ask the same price, when they cannot be told apart
    read_at: float | None = None  # when the list was read, None while there is none

    @property
    def name(self) -> str:
        return self.listing.host if self.listing else ""


def path(home: Home, model: str) -> Path:
    """The file a model's list is kept in."""
    return home.named("prices", model)


def kept(home: Home, model: str) -> PriceList | None:
    """The list as it was last read, or None."""
    try:
        says = json.loads(path(home, model).read_text(encoding="utf-8"))
        found = listings(says["document"])
        return PriceList(model, float(says["read_at"]), found) if found else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read(home: Home, model: str, now: float | None = None) -> PriceList:
    """Reads the list from the router and keeps it. The request names the model and nothing else. `now` is the time it keeps."""
    try:
        document = get_json(address(model))
    except WireError as error:
        if error.status != 404:
            raise
        raise NoHosts(f"The router knows no model named {model}. Its names have the maker in front, like maker/model.") from None
    found = listings(document)
    if not found:
        raise NoHosts(f"The router lists no host for {model}.")
    now = time.time() if now is None else now
    home.write(path(home, model), json.dumps({"model": model, "read_at": now, "document": document}, ensure_ascii=False))
    return PriceList(model, now, found)


def of(session: Session, home: Home) -> Found:
    """Which host answered a session, as far as it can be told. Nothing is fetched for it."""
    route = session.route_info or {}
    prices = kept(home, str(route.get("model") or session.claimed_model or ""))
    if route.get("tag"):  # whoever made the session named the host
        listing = prices.host(route["tag"]) if prices else None
        return Found(listing, {}, (), prices.read_at if prices else None)
    if prices is None or session.kind != opencode.KIND:
        return Found(read_at=prices.read_at if prices else None)
    charges = opencode.charged(session)
    whole = who_charged(charges, prices.listings)
    if whole.host:
        return Found(prices.host(whole.tags[0]), {whole.host: whole.steps}, (), prices.read_at)
    if whole.hosts:
        return Found(None, {}, whole.hosts, prices.read_at)
    # No single host fits every call, so each call is asked about by itself.
    calls = [who_charged([charge], prices.listings) for charge in charges]
    turns = Counter(call.host for call in calls if call.host)
    if not turns:
        return Found(read_at=prices.read_at)
    most = turns.most_common(1)[0][0]
    tag = next(call.tags[0] for call in calls if call.host == most)
    return Found(prices.host(tag), dict(turns), (), prices.read_at)
