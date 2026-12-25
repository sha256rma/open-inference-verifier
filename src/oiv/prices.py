"""Works out which hosts behind the router could have charged what a session paid.

The router publishes which hosts serve a model and what each of them charges. Few hosts
charge the same, so the amount paid for a call names the host that answered it, or the few
it can have been. That helps where a program kept what a call cost and not who answered,
as OpenCode does.

No connection is opened here. `address` says where the list for a model is, `listings`
reads one that was fetched, and `who_charged` holds charges against it.

A list holds the prices of the moment it was read. A call that was paid under an older
price fits no host, or fits one that asks now what another asked then. So a list says most
about calls made shortly before it was read.
"""
from __future__ import annotations

import dataclasses
import math
import string
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

ROUTER = "https://openrouter.ai/api/v1"
EXACT = 1e-6  # How far a charge may be from a price, as a share of it. Both are exact, so this covers arithmetic alone.
EDGE = 60  # Seconds by which the time kept with a step may miss the router's clock. It counts only where a price changes.
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_PLAIN = frozenset(string.ascii_letters + string.digits + "-._~:/")  # what an address holds as it is
_PRICES = {"prompt": "prompt", "completion": "completion", "input_cache_read": "cache_read", "input_cache_write": "cache_write"}


@dataclass(frozen=True)
class Charged:
    """One call and what was paid for it, in dollars. `input` leaves out the tokens that were
    read from the host's cache or written to it, and `output` leaves out the reasoning."""
    input: int
    output: int
    reasoning: int
    cache_read: int
    cache_write: int
    cost: float
    ts: float | None = None  # seconds since 1970, for the hosts whose price depends on the hour

    @property
    def prompt_tokens(self) -> int:
        return self.input + self.cache_read + self.cache_write


@dataclass(frozen=True)
class Special:
    """Prices a host asks for some calls only: at some hours, on some days, or above a length of prompt."""
    prices: tuple[tuple[str, float], ...]
    above: float | None = None  # prompt tokens a call must have more than
    start: int = 0  # minutes after midnight UTC. With the same start and end it holds all day
    end: int = 0
    days: frozenset[str] = frozenset(DAYS)

    def holds(self, moment: datetime, prompt_tokens: int) -> bool:
        minute = moment.hour * 60 + moment.minute
        inside = self.start <= minute < self.end if self.start < self.end else minute >= self.start or minute < self.end
        return inside and DAYS[moment.weekday()] in self.days and (self.above is None or prompt_tokens > self.above)


@dataclass(frozen=True)
class Listing:
    """One entry of the list: a host, in one of the regions or tiers it offers, and what it charges in dollars for one token."""
    tag: str
    host: str
    prompt: float
    completion: float
    cache_read: float | None = None
    quantization: str = ""  # as the host declares it
    probabilities: bool = False  # it returns token probabilities, with the other tokens it considered
    context: int | None = None
    up: bool = True
    cache_write: float | None = None
    specials: tuple[Special, ...] = ()
    tools: bool = False  # it takes calls that offer tools

    def at(self, ts: float, prompt_tokens: int = 0) -> Listing:
        """The same entry with the prices it has at one moment, for a prompt of this length."""
        if not self.specials:
            return self
        moment = datetime.fromtimestamp(ts, timezone.utc)
        holding = [special for special in self.specials if special.holds(moment, prompt_tokens)]
        by_length = sorted((special for special in holding if special.above is not None), key=lambda special: special.above)
        prices: dict[str, float] = {}
        for special in [special for special in holding if special.above is None] + by_length[-1:]:  # the router's own order
            prices.update(special.prices)
        return dataclasses.replace(self, specials=(), **prices)

    def cost(self, step: Charged) -> float:
        """What it asks for a call. Cached tokens it lists no price for count like the rest of the prompt."""
        read = self.prompt if self.cache_read is None else self.cache_read
        written = self.prompt if self.cache_write is None else self.cache_write
        return (step.input * self.prompt + step.cache_read * read + step.cache_write * written
                + (step.output + step.reasoning) * self.completion)


@dataclass(frozen=True)
class Charge:
    """Who can have charged a list of steps."""
    tags: tuple[str, ...]  # every entry whose price fits every step
    steps: int  # the steps that say something, since they used tokens and cost money
    fitted: int  # how many of these the best entry fits, which is all of them when there are tags
    hosts: tuple[str, ...] = ()  # the hosts the tags belong to, each once

    @property
    def host(self) -> str | None:
        """The host that charged, when every entry that fits is one of its own."""
        return self.hosts[0] if len(self.hosts) == 1 else None


def address(model: str) -> str:
    """Where the router keeps the list for a model. It answers without a key. Characters that
    could end the name inside the address are written as their codes."""
    name = "".join(c if c in _PLAIN else "".join(f"%{byte:02X}" for byte in c.encode("utf-8", "replace")) for c in model)
    return f"{ROUTER}/models/{name}/endpoints"


# reading a list ---------------------------------------------------------------------------
def _price(value) -> float | None:
    """A price, or None where none is given. The router writes prices as text, and -1 for one that is not fixed."""
    try:
        price = float(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else -1.0
    except (ValueError, OverflowError):
        return None
    return price if math.isfinite(price) and price >= 0 else None


def _prices(entry: dict) -> dict[str, float]:
    """The prices an entry gives, under the names they have in a Listing."""
    read = {name: _price(entry.get(theirs)) for theirs, name in _PRICES.items()}
    return {name: price for name, price in read.items() if price is not None}


def _minutes(clock) -> int:
    """Minutes after midnight for a time the router writes as one number, such as 1430. None is midnight."""
    hours, minutes = divmod(int(clock or 0), 100)
    return hours * 60 + minutes


def _special(entry) -> Special | None:
    """Prices for some calls only, or None where the condition cannot be read, since nobody could say when they hold."""
    try:
        above, days = entry.get("min_prompt_tokens"), entry.get("utc_days")
        return Special(tuple(_prices(entry).items()), None if above is None else float(above), _minutes(entry.get("utc_start")),
                       _minutes(entry.get("utc_end")), frozenset(DAYS if days is None else days))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def _listing(entry) -> Listing | None:
    pricing = entry.get("pricing") if isinstance(entry, dict) else None
    prices = _prices(pricing) if isinstance(pricing, dict) else {}
    tag = entry.get("tag") if prices else None
    if not (isinstance(tag, str) and tag and "prompt" in prices and "completion" in prices):
        return None
    said = lambda name, kind: entry[name] if isinstance(entry.get(name), kind) else None
    offers, overrides = said("supported_parameters", list) or [], pricing.get("overrides")
    specials = [_special(override) for override in overrides] if isinstance(overrides, list) else []
    return Listing(tag=tag, host=said("provider_name", str) or tag, **prices, quantization=said("quantization", str) or "",
                   probabilities="logprobs" in offers and "top_logprobs" in offers, context=said("context_length", int),
                   up=entry.get("status") in (0, None), specials=tuple(special for special in specials if special), tools="tools" in offers)


def listings(document) -> list[Listing]:
    """Every host on a list, in the shape the router answered it.

    The prices are the ones it bills. An entry's `discount` says how far they lie below the
    host's own, and they are listed with it taken off, so nothing is taken off here. An
    entry without a tag or a fixed price is passed over, and a document that holds no list
    gives none.
    """
    data = document.get("data") if isinstance(document, dict) else None
    entries = data.get("endpoints") if isinstance(data, dict) else None
    read = [_listing(entry) for entry in entries] if isinstance(entries, list) else []
    return [listing for listing in read if listing is not None]


# matching charges -------------------------------------------------------------------------
def _moments(listing: Listing, ts: float | None) -> list[float]:
    """The times at which to ask what an entry charged for a step. For a step without a time these are
    the starts of every stretch of a week over which the price stays the same."""
    if not listing.specials:
        return [0.0]
    if ts is not None:
        return [ts - EDGE, ts, ts + EDGE]
    edges = {0, *(edge for special in listing.specials for edge in (special.start, special.end))}
    return [day * 86400.0 + edge * 60 for day in range(7) for edge in edges]


def _fits(listing: Listing, step: Charged) -> bool:
    """True when the entry asks for a step exactly what was paid for it."""
    return any(math.isclose(listing.at(ts, step.prompt_tokens).cost(step), step.cost, rel_tol=EXACT) for ts in _moments(listing, step.ts))


def who_charged(steps: Iterable[Charged], listings: Iterable[Listing]) -> Charge:
    """The entries of a list that ask for every step exactly what was paid for it.

    Some entries have the same price, so there can be several. When there is none, several
    hosts took turns, or the prices have changed since, or the amounts are an estimate and
    not what the router charged. Asked about one step at a time, this names each host that
    took a turn.

    A step that cost nothing or used no tokens says nothing about a host and is left out.
    """
    speaking = [step for step in steps if step.cost > 0 and step.prompt_tokens + step.output + step.reasoning > 0]
    counts = [(listing, sum(_fits(listing, step) for step in speaking)) for listing in listings]
    found = [listing for listing, count in counts if speaking and count == len(speaking)]
    return Charge(tags=tuple(listing.tag for listing in found), steps=len(speaking), fitted=max((count for _, count in counts), default=0),
                  hosts=tuple(dict.fromkeys(listing.host for listing in found)))
