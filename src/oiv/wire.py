"""The connections this program opens to ask a model, to read a public list and to pass a request on.

This module and fetch.py are the only two that open a connection. A request goes to the address it was given and carries
nothing about the user. No redirect to another host is followed, certificates are held to the system's store, and plain
http is spoken to this machine alone. The key goes into the Authorization header and nowhere else, so no error, no log
line and no repr made here holds it, whatever a service sends back.

Proxy settings of the environment are not followed. The standard library's way with them would hand a proxy the whole of
a request over plain http with the key in it, even of one that is meant for this machine.
"""
from __future__ import annotations

import http.client
import json
import math
import os
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field, replace
from email.utils import parsedate_to_datetime
from functools import lru_cache
from html import unescape
from typing import Iterable, Iterator
from urllib.parse import quote, urljoin, urlsplit

from oiv.redact import redact

ROUTER = "https://openrouter.ai/api/v1"
AGENT = "open-inference-verifier"
LOCAL = ("127.0.0.1", "localhost", "::1")
CONNECT_LIMIT = 20       # seconds one machine address has to take a connection
MAX_ERROR = 65_536       # bytes read of a refusal
MAX_MESSAGE = 8_000      # characters looked through of a service's own message
MAX_DETAIL = 300         # characters kept of it
MAX_KEY = 4096           # characters of a key
MAX_REDIRECTS = 3        # redirects followed within one host
_PIECE = 1 << 16
_VISIBLE = re.compile(r"[\x21-\x7e]+")
_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")       # a header's name, and a method
_VALUE = re.compile(r"[\t\x20-\x7e\x80-\xff]*")
_SECRET_HEADER = re.compile(r"auth|key|token|secret|cookie", re.IGNORECASE)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_PROXIES = ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")
# Headers that hold for one connection and not for what travels over it.
_ONE_CONNECTION = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer",
                   "transfer-encoding", "upgrade"}
# Headers of an app that are written anew here or would tell a service about its user.
_NOT_FORWARDED = {"host", "content-length", "accept-encoding", "expect", "user-agent", "cookie", "referer", "origin", "forwarded", "via",
                  "x-real-ip", "accept-language"}
_NOT_FORWARDED_STARTS = ("x-forwarded-", "x-stainless-", "sec-")
# What a refusal means by its status. Its kind, what the service did, and what to do next.
_REFUSALS = {
    401: ("key", "refused the key", "Put in a key that it takes, then try again."),
    402: ("credit", "wants to be paid first", "Add credit to the account the key belongs to, then try again."),
    403: ("refused", "does not allow this request", "See what the key may be used for."),
    408: ("timeout", "gave up waiting for the request", "Try again."),
    413: ("refused", "finds the request too long", "Send less at once."),
    429: ("limit", "takes no more requests for now", "Wait a while, then try again."),
}
# What to do about a certificate, by the number OpenSSL gives what is wrong with it.
_OTHER_NAME = "It is for another name, so see that the address is right."
_OUT_OF_DATE = "A certificate holds for a set time, so see that this machine's clock is right."
_CERTIFICATE = {9: _OUT_OF_DATE, 10: _OUT_OF_DATE, 62: _OTHER_NAME, 64: _OTHER_NAME,
                18: "It is signed by no authority, so it does not show who answers. See that the address is right."}


class WireError(Exception):
    """A request that did not work. str(error) is one or two plain sentences for a reader. It never holds the key or a prompt."""

    def __init__(self, words: str, status: int = 0, kind: str = "refused", detail: str = "", retry_after: float | None = None,
                 maybe_billed: bool = False):
        super().__init__(words)
        self.status = status                # the HTTP status, 0 when no answer came
        self.kind = kind                    # "key", "credit", "refused", "limit", "down" or "timeout"
        self.detail = detail                # the service's own message, made safe to show
        self.retry_after = retry_after      # the seconds the service asked to wait, where it named them
        self.maybe_billed = maybe_billed    # the request went out and was not turned down, so it can have cost something all the same


# where a request goes and what it carries -------------------------------------------------
@dataclass(frozen=True)
class _Address:
    """An address taken apart. The target is its path and its query as typed."""
    secure: bool
    host: str
    port: int
    target: str

    @property
    def local(self) -> bool:
        return self.host in LOCAL

    @property
    def where(self) -> str:
        """The host as a sentence names it, with its port where that is not the usual one."""
        host = f"[{self.host}]" if ":" in self.host else self.host
        return host if self.port == (443 if self.secure else 80) else f"{host}:{self.port}"

    def moved(self, location: str | None) -> _Address | None:
        """Where a redirect leads, or None where it leads to another host or nowhere."""
        if not location or not _VISIBLE.fullmatch(location):
            return None
        try:
            to = _address(urljoin(f"{'https' if self.secure else 'http'}://{self.where}{self.target}", location))
        except (WireError, ValueError):
            return None
        return to if (to.secure, to.host, to.port) == (self.secure, self.host, self.port) else None


def _address(url) -> _Address:
    """Takes an address apart or refuses it. Nothing is opened here, and the address is not shown, since a key can sit in it by mistake."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
        plain = _VISIBLE.fullmatch(url) and not ("@" in parts.netloc or "#" in url)
    except (ValueError, TypeError, AttributeError):
        plain = False
    if not plain or not host or not (parts.scheme == "https" or (parts.scheme == "http" and host in LOCAL)):
        raise WireError("The address has to start with https:// and name a host, with no user name and no fragment, and all of it in visible "
                        f"ASCII. Plain http:// is taken only for {', '.join(LOCAL[:-1])} and {LOCAL[-1]}.")
    secure = parts.scheme == "https"
    return _Address(secure, host, (443 if secure else 80) if port is None else port, (parts.path or "/") + (f"?{parts.query}" if parts.query else ""))


def is_router(url) -> bool:
    """True for an address of the router, which takes fields in a request that no other service knows."""
    try:
        return urlsplit(url).hostname == urlsplit(ROUTER).hostname
    except (ValueError, TypeError, AttributeError):
        return False


def _kept(key: str | None) -> str | None:
    """A key without the space that a file or a paste leaves around it. One that cannot be a key is refused without being shown."""
    key = (key or "").strip()
    if key and (len(key) > MAX_KEY or not _VISIBLE.fullmatch(key)):
        raise WireError("The key holds something no key has, so it was not sent. A key is one line of visible ASCII with no spaces, so save it "
                        "again with nothing else around it.", kind="key")
    return key or None


def _carried(headers: dict) -> dict[str, str]:
    """Headers as given, refused where HTTP cannot carry one. The header is not shown, since a key can sit in it."""
    for name, value in headers.items():
        if not (isinstance(name, str) and _NAME.fullmatch(name) and isinstance(value, str) and _VALUE.fullmatch(value)):
            raise WireError("A header of this request holds something HTTP does not carry, so nothing was sent. Leave the header out, then try "
                            "again.")
    return headers


def _credentials(headers: dict[str, str]) -> tuple[str, ...]:
    """The keys among the headers of a request, without the word that says what kind of key each is."""
    return tuple(value.split()[-1] for name, value in headers.items() if value.strip() and _SECRET_HEADER.search(name))


def _for_one_connection(headers: Iterable[tuple[str, str]]) -> set[str]:
    """The names of the headers that are not passed on, with those that the Connection header names itself."""
    named = ",".join(value for name, value in headers if name.lower() == "connection")
    return _ONE_CONNECTION | {name.strip().lower() for name in named.split(",")}


def _forwarded(headers: dict[str, str]) -> dict[str, str]:
    """What of an app's headers goes on to a service. Left out is what holds for one connection and what tells about the user."""
    left_out = _for_one_connection(headers.items()) | _NOT_FORWARDED
    return {name: value for name, value in headers.items()
            if name.lower() not in left_out and not name.lower().startswith(_NOT_FORWARDED_STARTS)} | {"User-Agent": AGENT}


def _passed_on(headers: list[tuple[str, str]]) -> dict[str, str]:
    """A service's headers for the app that asked, by lower-case name. A cookie is of no use to an app on this machine, so it stays out."""
    left_out, out = _for_one_connection(headers) | {"set-cookie"}, {}
    for name, value in headers:
        name, value = name.lower(), re.sub(r"\s*[\r\n]+\s*", " ", value)
        if name not in left_out:
            out[name] = f"{out[name]}, {value}" if name in out else value
    return out


# the time a request has -------------------------------------------------------------------
def _shut(sock: socket.socket) -> None:
    """Ends a connection in both directions, which wakes a read that waits on it in another thread."""
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass


class _Limit:
    """The time one request has, held from outside it.

    The wait for each piece of an answer has a limit of its own, and a service can stay under that one for as long as it
    likes by sending a little at a time. So a thread shuts the connection once the time is up, which wakes a read that
    waits inside http.client.
    """

    def __init__(self, seconds: float):
        self._ends, self._cut, self._over = time.monotonic() + seconds, False, threading.Event()
        self.socket: socket.socket | None = None      # the connection, once there is one
        self._timer = threading.Timer(seconds, self._end)
        self._timer.name, self._timer.daemon = "oiv-wire-limit", True

    def _end(self) -> None:
        self._cut = True
        while not self._over.wait(0.05):      # a connection that is still being made is not there to shut yet
            if self.socket is not None:
                _shut(self.socket)

    @property
    def up(self) -> bool:
        return self._cut or time.monotonic() >= self._ends

    def left(self) -> float:
        return max(0.01, self._ends - time.monotonic())

    def __enter__(self) -> _Limit:
        self._timer.start()
        return self

    def __exit__(self, *_) -> None:
        self._over.set()
        self._timer.cancel()
        self._timer.join()


# one request ------------------------------------------------------------------------------
def _context() -> ssl.SSLContext:
    """The certificates this machine trusts, read once for as long as the settings that name them stay the same."""
    return _read_context(os.environ.get("SSL_CERT_FILE"), os.environ.get("SSL_CERT_DIR"))


@lru_cache(maxsize=4)
def _read_context(file: str | None, folder: str | None) -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.set_alpn_protocols(["http/1.1"])
    return context


def _open(address: _Address, limit: _Limit) -> socket.socket:
    """A connection to the first machine address of a host that takes one. The addresses share the time that is left.

    Looking the name up is the system's to do, within a limit of its own that cannot be cut short from here.
    """
    places, trouble = socket.getaddrinfo(address.host, address.port, type=socket.SOCK_STREAM), None
    for number, (family, kind, protocol, _, place) in enumerate(places):
        sock = None
        try:
            sock = socket.socket(family, kind, protocol)
            sock.settimeout(min(CONNECT_LIMIT, limit.left() / (len(places) - number)))
            sock.connect(place)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(limit.left())
            return _context().wrap_socket(sock, server_hostname=address.host) if address.secure else sock
        except OSError as error:
            trouble = error
            if sock is not None:
                sock.close()
            if isinstance(error, ssl.SSLError):      # someone answered, so no other address of the host is tried
                break
    raise trouble or OSError("no address")


def _begin(call: _Call, sock: socket.socket) -> http.client.HTTPResponse:
    """Sends a request over a connection and reads its answer up to the body."""
    at = call.address.host, call.address.port
    connection = http.client.HTTPSConnection(*at, context=_context()) if call.address.secure else http.client.HTTPConnection(*at)
    connection.sock = sock
    connection.set_debuglevel(0)      # a level set elsewhere in the program would print the key
    try:
        connection.request(call.method, call.address.target, call.body, call.headers)
    except (BrokenPipeError, ConnectionResetError):
        pass      # a service can turn a long request down before it has read all of it, and its answer says why
    return connection.getresponse()


def _next(response: http.client.HTTPResponse, most: int = _PIECE) -> bytes:
    """The next piece of an answer as soon as any of it is there, or nothing at its end.

    An end before the length the answer stated is an error. http.client takes it for a good one.
    """
    piece = response.read1(most)
    if not piece and response.length:
        raise http.client.IncompleteRead(b"", response.length)
    return piece


def _read(response: http.client.HTTPResponse, most: int) -> bytes:
    """The body of an answer, read no further than one byte past the most it may have.

    A refusal says what it has to by its status, so one whose message breaks off is read as far as it came.
    """
    good = 200 <= response.status < 300
    body, most = bytearray(), most if good else MAX_ERROR
    try:
        while len(body) <= most and (piece := _next(response, min(_PIECE, most + 1 - len(body)))):
            body += piece
    except (OSError, http.client.HTTPException):
        if good:
            raise
    return bytes(body)


def _exchange(call: _Call, limit: _Limit, most: int | None) -> tuple[http.client.HTTPResponse, bytes]:
    """Sends a request and gives its answer, read to the end or, where `most` is None, up to its body.

    What goes wrong is put into words here and raised outside the handler, so that the error it was made from, which can
    quote the service and through it the key, does not travel with it.
    """
    trouble, response, body, kept = None, None, b"", False
    limit.socket = None
    try:
        try:
            limit.socket = _open(call.address, limit)
            response = _begin(call, limit.socket)
            if most is not None:
                body = _read(response, most)
        except (OSError, http.client.HTTPException, ValueError) as error:
            trouble = call.trouble(error, went_out=limit.socket is not None)
        if limit.up:
            trouble = call.late(went_out=limit.socket is not None)
        kept = most is None and trouble is None
    finally:
        if not kept:
            for held in (response, limit.socket):
                if held is not None:
                    held.close()
    if trouble is not None:
        raise trouble
    return response, body


# what to say about it ---------------------------------------------------------------------
def _why(error: BaseException) -> str:
    """What became of a connection, in a few words. A service's own words are never among them, since it can repeat the key."""
    if isinstance(error, (socket.gaierror, UnicodeError)):
        return "its name cannot be looked up"
    if isinstance(error, TimeoutError):
        return "it did not answer in time"
    if isinstance(error, http.client.RemoteDisconnected):
        return "it hung up without a word"
    if isinstance(error, ssl.SSLError):
        return "no secure connection, " + (error.reason or "unknown reason").replace("_", " ").lower()
    return error.strerror if isinstance(error, OSError) and error.strerror else "it broke off in the middle"


def _parsed(raw: bytes):
    """JSON as Python holds it, or None for what is no JSON or nests deeper than the parser can follow."""
    try:
        return json.loads(raw.decode("utf-8-sig", "replace"))
    except (ValueError, RecursionError):
        return None


def _sentences(parts: Iterable[str]) -> str:
    parts = [part for part in parts if part]
    return " ".join([*(part.rstrip(" .") + "." for part in parts[:-1]), *parts[-1:]])


def _words(data, depth: int = 8) -> str:
    """The words in a refusal, from any of the forms in use, with the field it is about where the words leave that out.

    The router passes a host's own refusal on as JSON written into a text, so a text is looked into as well.
    """
    if depth == 0:
        return ""
    if isinstance(data, str):
        inner = _parsed(data.encode("utf-8", "replace")) if data.lstrip()[:1] in ("{", "[") else None
        return _words(inner, depth - 1) or data
    if isinstance(data, list):
        return _sentences(_words(item, depth - 1) for item in data[:3])
    if not isinstance(data, dict):
        return ""
    words = next(filter(None, (_words(data.get(name), depth - 1) for name in ("error", "errors", "message", "detail", "msg", "title"))), "")
    place = data.get("loc")
    about = data.get("param") or (place[-1] if isinstance(place, list) and place else None)
    if isinstance(about, str) and about not in words:
        words += f" ({about})" if words else about
    metadata = data.get("metadata")
    return _sentences([words, _words(metadata.get("raw"), depth - 1) if isinstance(metadata, dict) else ""])


def _said(raw: bytes) -> str:
    """The message in the body of a refusal. Of a page only the title is a message."""
    data, text = _parsed(raw), raw.decode("utf-8", "replace").strip()
    if data is not None:
        return _words(data)
    title = _TITLE.search(text) if text.startswith("<") else None
    return unescape(title[1]) if title else "" if text.startswith("<") else text


def _fault(data):
    """The error an answer holds in place of a result, or None. The router puts a host that failed half way into the first choice."""
    choices = data.get("choices") if isinstance(data, dict) else None
    for place in (data, choices[0] if isinstance(choices, list) and choices else None):
        if isinstance(place, dict) and place.get("error"):
            return place["error"]
    return None


def _code(fault) -> int:
    """The HTTP status an error inside a good answer states, or 200 where it states none."""
    stated = [str(fault.get(name)) for name in ("code", "status")] if isinstance(fault, dict) else []
    return next((int(text) for text in stated if re.fullmatch("[45][0-9][0-9]", text)), 200)


def _wait(header: str | None) -> float | None:
    """The seconds a Retry-After header asks for, which it gives as a number or as a date."""
    try:
        try:
            seconds = float(header or "")
        except ValueError:
            seconds = parsedate_to_datetime(header or "").timestamp() - time.time()
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def _forms(secret: str) -> list[str]:
    """The ways a text can stand in an answer, longest first. As it is, as JSON and Python write it, and as an address writes a key."""
    forms = {secret, json.dumps(secret)[1:-1], repr(secret)[1:-1]} | ({quote(secret, safe=""), quote(secret)} if secret.isascii() else set())
    return sorted(forms, key=len, reverse=True)


def _without(text: str, secret: str, least: int, mark: str) -> str:
    """Text with every run of at least so many characters that a secret holds as well taken out of it.

    Services like to repeat a key with its middle left out, and a question cut short, so the whole of it is not enough to
    look for. A secret shorter than that is taken out where it stands as a word.
    """
    secret = " ".join(secret.split())
    if len(secret) < least:
        return re.sub(rf"(?<!\w){re.escape(secret)}(?!\w)", lambda _: mark, text) if secret else text
    runs = {secret[i:i + least] for i in range(len(secret) - least + 1)}
    out, i = [], 0
    while i < len(text):
        if text[i:i + least] not in runs:
            out.append(text[i])
            i += 1
            continue
        i += least
        while i < len(text) and text[i - least + 1:i + 1] in runs:
            i += 1
        out.append(mark)
    return "".join(out)


def _texts(asked) -> Iterator[str]:
    """Every text inside what a request puts to a model, without the words that only say whose turn it is or what a part is."""
    if isinstance(asked, str):
        yield asked
    elif isinstance(asked, dict):
        yield from _texts([value for name, value in asked.items() if name not in ("role", "type")])
    elif isinstance(asked, list):
        for value in asked:
            yield from _texts(value)


def _meaning(status: int, asks_a_model: bool) -> tuple[str, str, str]:
    """What a refusal means by its status. Its kind, what the service did, and what to do next."""
    if status in _REFUSALS:
        return _REFUSALS[status]
    if status == 200:
        return "down", "sent an error in place of an answer", "Try again later."
    if status >= 500:
        return "down", "had a fault of its own", "Try again later."
    if not asks_a_model:
        return "refused", "has nothing at this address" if status == 404 else "refused the request", "See that the address is right."
    if status == 404:
        return "refused", "knows no such address or model", "See that the address and the name of the model are right."
    return "refused", "refused the request", "See that the model and the settings are ones it takes."


def _span(seconds: float) -> str:
    """A wait as a reader counts it."""
    count, unit = (math.ceil(seconds), "second") if seconds < 120 else (math.ceil(seconds / 60), "minute")
    return f"{count} {unit}{'' if count == 1 else 's'}"


@dataclass(frozen=True)
class _Call:
    """One request, and what its errors have to know about it. What must stay unseen is left out of its repr."""
    method: str
    address: _Address
    headers: dict[str, str] = field(repr=False)
    body: bytes | None = field(repr=False)
    seconds: float
    secrets: tuple[str, ...] = field(default=(), repr=False)
    questions: tuple[str, ...] = field(default=(), repr=False)

    def error(self, words: str, status: int = 0, kind: str = "refused", **more) -> WireError:
        """The one place an error of a request is made. An address can hold the key by mistake, so the words are searched for it."""
        for secret in self.secrets:
            if len(secret) > 5:
                words = re.sub(re.escape(secret), "[key]", words, flags=re.IGNORECASE)
        return WireError(words, status, kind, **more)

    def shown(self, text: str) -> str:
        """A service's words on one line, without the key, the question and any other secret, and cut to a length a page can show."""
        text = "".join(c if c.isprintable() else "?" for c in " ".join(text[:MAX_MESSAGE].split()))
        for hidden, least, mark in ((self.secrets, 6, "[key]"), (self.questions, 12, "[prompt]")):
            for form in (form for secret in hidden for form in _forms(secret)):
                text = _without(text, form, least, mark)
        text = redact(text)
        return text if len(text) <= MAX_DETAIL else text[:MAX_DETAIL - 3] + "..."

    def late(self, went_out: bool) -> WireError:
        return self.error(f"{self.address.where} took longer than the {self.seconds:g} s this program gives one request. Try again later.",
                          kind="timeout", maybe_billed=went_out)

    def trouble(self, error: BaseException, went_out: bool) -> WireError:
        """What to say about a connection that was not made or did not last."""
        where = self.address.where
        if isinstance(error, ssl.SSLCertVerificationError):
            advice = _CERTIFICATE.get(getattr(error, "verify_code", None), "If the address is right, name a current set of CA certificates with "
                                      "the SSL_CERT_FILE variable, then try again.")
            return self.error(f"{where} did not show a certificate this machine trusts ({getattr(error, 'verify_message', '')}). {advice}")
        if went_out and isinstance(error, http.client.HTTPException) and not isinstance(
                error, (http.client.IncompleteRead, http.client.RemoteDisconnected)):
            return self.error(f"{where} answered in something other than HTTP. See that the address is right, then try again.", kind="down",
                              maybe_billed=True)
        if went_out:
            return self.error(f"{where} ended the connection before its answer was whole ({_why(error)}). Try again.", kind="down",
                              maybe_billed=True)
        if self.address.local and isinstance(error, ConnectionRefusedError):
            return self.error(f"Nothing answers at {where} ({_why(error).lower()}). Start the program that should answer there, or give another "
                              "address.", kind="down")
        advice = "See that the address is right and that this machine is online, then try again."
        if not self.address.local and any(os.environ.get(name) for name in _PROXIES):
            advice = "This machine names a proxy and this program uses none, so see that the address can be reached without one."
        return self.error(f"Could not reach {where} ({_why(error)}). {advice}", kind="down")

    def refusal(self, status: int, said: str, wait: float | None = None, inside: bool = False) -> WireError:
        """A service that said no, in its own words and in what they mean for a reader. `inside` is for an error in a good answer."""
        kind, did, advice = _meaning(status, asks_a_model=self.method == "POST")
        if status == 401 and not self.secrets:
            did = "asks for a key"
        if status == 429 and wait:
            advice = f"Wait {_span(wait)}, then try again."
        detail = self.shown(said)
        quoted = detail[:-1] if detail.endswith(".") and not detail.endswith("..") else detail
        words = f"{self.address.where} {did}" + ("" if status == 200 else f" ({status})") + (f' and said "{quoted}"' if quoted else "")
        return self.error(f"{words}. {advice}", status, kind, detail=detail, retry_after=wait, maybe_billed=inside)

    def redirected(self, status: int, location: str | None) -> WireError:
        """A redirect that is not followed. Its query is not shown, since a service can put the key it was sent there."""
        try:
            to = urlsplit(location or "")._replace(query="", fragment="").geturl() or "no address"
        except ValueError:
            to = "no address"
        return self.error(f"{self.address.where} answered with a redirect ({status}) to {self.shown(to)}. This program follows no redirect to "
                          "another place, so give it the address the service itself answers at.", status)

    def result(self, response: http.client.HTTPResponse, raw: bytes, most: int):
        """What an answer holds, or the error it amounts to."""
        status, where = response.status, self.address.where
        if 300 <= status < 400:
            raise self.redirected(status, response.getheader("Location"))
        if not 200 <= status < 300:
            raise self.refusal(status, _said(raw), _wait(response.getheader("Retry-After")))
        if len(raw) > most:
            raise self.error(f"{where} sent more than the {most:,} bytes this program reads of one answer. See that the address is right.", status,
                             maybe_billed=True)
        if not raw.strip():
            raise self.error(f"{where} answered with nothing. Try again.", status, "down", maybe_billed=True)
        data = _parsed(raw)
        if fault := _fault(data):
            raise self.refusal(_code(fault), _words({"error": fault}), inside=True)
        if not isinstance(data, dict if self.method == "POST" else (dict, list)):
            hint = ", which for a service like this often ends in /v1" if self.method == "POST" else ""
            raise self.error(f"{where} answered with something this program cannot read. See that the address is right{hint}.", status,
                             maybe_billed=True)
        return data


def _json(method: str, url: str, body: dict | None, key: str | None, timeout: float, limit: int, headers: dict | None):
    """One JSON request, its answer and the seconds it took. A redirect is followed where it stays on the host and the request stays what it is."""
    key, address, sent = _kept(key), _address(url), {"Accept": "application/json", "User-Agent": AGENT}
    if body is not None:
        sent["Content-Type"] = "application/json"
    if key:
        sent["Authorization"] = f"Bearer {key}"
    own = {name.lower() for name in sent}
    sent |= {name: value for name, value in _carried(headers or {}).items() if name.lower() not in own}
    questions = tuple(_texts([(body or {}).get(name) for name in ("messages", "prompt", "input")]))
    call = _Call(method, address, sent, None if body is None else json.dumps(body).encode(), timeout, _credentials(sent), questions)
    started = time.monotonic()
    with _Limit(timeout) as clock:
        for _ in range(MAX_REDIRECTS + 1):
            response, raw = _exchange(call, clock, limit)
            may_follow = response.status in ((301, 302, 303, 307, 308) if method == "GET" else (307, 308))
            moved = call.address.moved(response.getheader("Location")) if may_follow else None
            if moved is None:
                break
            call = replace(call, address=moved)
    seconds = time.monotonic() - started
    return call.result(response, raw, limit), seconds


def get_json(url: str, key: str | None = None, timeout: float = 30, limit: int = 20_000_000) -> dict | list:
    """Reads the JSON at an address. `limit` is the most bytes that are read of it."""
    return _json("GET", url, None, key, timeout, limit, None)[0]


def post_json(url: str, body: dict, key: str | None = None, timeout: float = 120, limit: int = 20_000_000,
              headers: dict | None = None) -> tuple[dict, float]:
    """Sends JSON to an address and gives the answer with the seconds it took, from the start of connecting to its last byte.

    An answer that holds an error is raised as one, whatever its status. Nothing is shared between two calls, so any number
    of threads may ask at once.
    """
    return _json("POST", url, body, key, timeout, limit, headers)


# a request that is passed on --------------------------------------------------------------
class Upstream:
    """One forwarded request whose answer is passed on as it arrives. For the live gate.

    The time limit holds for each wait for a next piece, so a stream that keeps coming may last as long as it likes. Close
    it once it is no longer wanted, which ends the connection at once and may be done from any thread, any number of times.
    """

    def __init__(self, call: _Call, sock: socket.socket, response: http.client.HTTPResponse):
        self.status: int = response.status
        self.headers: dict[str, str] = _passed_on(response.getheaders())      # lower-case names, hop-by-hop headers left out
        self._call, self._socket, self._response = call, sock, response
        self._closed, self._reading = False, threading.Lock()
        sock.settimeout(call.seconds)

    def chunks(self) -> Iterator[bytes]:
        """The body in the pieces it arrives in. A body that breaks off gives what came of it and then raises a WireError."""
        trouble = None
        try:
            while not self._closed:
                try:
                    with self._reading:
                        piece = _next(self._response)
                except (OSError, http.client.HTTPException, ValueError) as error:
                    trouble = self._silent() if isinstance(error, TimeoutError) else self._call.trouble(error, went_out=True)
                    break
                if not piece:
                    break
                yield piece
            if self._closed:
                trouble = None      # whoever closed the stream did not want the rest
        finally:
            self.close()
        if trouble is not None:
            raise trouble

    def _silent(self) -> WireError:
        return self._call.error(f"{self._call.address.where} fell silent for {self._call.seconds:g} s in the middle of its answer. Try again later.",
                                kind="timeout", maybe_billed=True)

    def close(self) -> None:
        """Ends the connection. A read that waits for the next piece in another thread comes back at once."""
        self._closed = True
        _shut(self._socket)
        with self._reading:
            self._response.close()
            self._socket.close()

    def __enter__(self) -> Upstream:
        return self

    def __exit__(self, *_) -> None:
        self.close()


def open_upstream(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float = 600) -> Upstream:
    """Forwards a request and gives its answer once the headers are there, whatever its status. A redirect is passed on like any answer.

    The headers go on as given, except for those that hold for one connection only and those that tell a service about the
    user or the machine. A WireError is raised only when no answer comes.
    """
    address = _address(url)
    if not (isinstance(method, str) and _NAME.fullmatch(method)):
        raise WireError("The method of this request is not one HTTP knows, so nothing was sent. Send it as GET or POST.")
    call = _Call(method, address, _forwarded(_carried(headers)), body, timeout, _credentials(headers))
    with _Limit(timeout) as limit:
        response, _ = _exchange(call, limit, None)
    return Upstream(call, limit.socket, response)
