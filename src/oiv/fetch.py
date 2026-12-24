"""Fetches references from a reference service into folders on this machine.

The service's side is described in spec/reference.md. This module and wire.py are the two of the
program that open a connection, and this one does so only when the fetch command is run.
"""
from __future__ import annotations

import errno
import gzip
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import stat
import tempfile
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from oiv.references import folder

SERVICE_FORMAT = "oiv-reference-service/1"
MAX_LIST = 1_000_000          # bytes of the list of references
MAX_FILE = 50_000_000         # bytes of one file as served
MAX_UNPACKED = 250_000_000    # bytes of one file once unpacked
MAX_HONEST = 64               # honest runs of one reference
MAX_FETCH = 1_000_000_000     # bytes of one fetch in all, as the list states them and once unpacked
MAX_TOKEN = 4096              # characters of a token
TIMEOUT = 30            # seconds to wait for a connection, and for each piece of an answer
REQUEST_LIMIT = 120     # seconds for one request, from the start of connecting to its last byte read
FETCH_LIMIT = 900       # seconds for one whole fetch
LOCAL = ("127.0.0.1", "localhost")
REQUIRED = ("reference.json", "answers.jsonl")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_VISIBLE = re.compile(r"[\x21-\x7e]+")
_HASH = re.compile(r"[0-9a-f]{64}")
_CHUNK = 1 << 16
_TELL = "Tell whoever runs the service"
_AGAIN = "Run the command again, and tell whoever runs the service if it repeats"
_PLAIN = "A plain name is at most 100 letters, digits, dots, dashes and underscores, and starts with a letter or a digit"
# What to do about a certificate, by the number OpenSSL gives what is wrong with it. For any other number
# the advice is a current set of CA certificates, which mends a set that is old or missing and nothing else.
_OTHER_NAME = "The certificate is for another name, so see that the address is the one the service gave you."
_OUT_OF_DATE = ("A certificate holds for a set time, so see that this machine's clock is right, and tell whoever runs the "
                "service if it is.")
_CERTIFICATE = {
    9: _OUT_OF_DATE, 10: _OUT_OF_DATE, 62: _OTHER_NAME, 64: _OTHER_NAME,
    18: "The certificate is signed by no authority, so it does not show who answers. See that the address is right, and tell "
        "whoever runs the service.",
}
HIDDEN = "[token]"      # what a message shows where the token would have been


class FetchError(Exception):
    """A fetch that did not happen, in one line that says what to do."""


@dataclass(frozen=True)
class Fetched:
    """One reference as it now sits on this machine."""
    id: str
    path: Path
    label: str
    kind: str
    model: str
    same_service: list[str]
    weights: str | None
    files: tuple[str, ...]
    bytes: int
    reasoning: bool = False
    reasoning_before: bool | None = None    # of the earlier copy this one replaced, None where there was none


@dataclass(frozen=True)
class _File:
    path: str    # as the service names it
    name: str    # as it is kept here, where a gzipped file is unpacked
    size: int
    sha256: str


@dataclass(frozen=True)
class _Entry:
    id: str
    files: tuple[_File, ...]


def _shown(value, limit: int = 120) -> str:
    """Text that came from the service or the system, made safe to print on one line."""
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    text = "".join(c if c.isprintable() else "?" for c in text)
    return text if len(text) <= limit else text[:limit] + "..."


def _why(error: BaseException) -> str:
    return _shown(str(error) or type(error).__name__)


def _written(token: str) -> set[str]:
    """The ways a token can stand in text that is shown.

    As it is, as JSON writes it and as Python writes it, since text from a service is shown in each of those ways.
    And as an address writes it, with or without the slash kept and with either case in the codes, since a service
    can send the token back inside the address of a redirect.
    """
    coded = {quote(token, safe=""), quote(token)}
    coded |= {re.sub("%[0-9A-F]{2}", lambda code: code.group().lower(), text) for text in coded}
    return {token, json.dumps(token)[1:-1], repr(token)[1:-1]} | coded


def without_token(token: str, text: str) -> str:
    """Text with a token taken out of it, however it got there.

    The token is looked for in each way it can be written. Text that was cut short can end in the start of a
    token, so four characters or more of one in front of the dots of a cut go as well.
    """
    for written in sorted(_written(token), key=len, reverse=True):
        text = text.replace(written, HIDDEN)
        for size in range(len(written) - 1, 3, -1):
            text = text.replace(written[:size] + "...", HIDDEN + "...")
    return text


def _plain(name) -> bool:
    return isinstance(name, str) and _NAME.fullmatch(name) is not None


def _kept_as(path) -> str | None:
    """The name a listed file is kept under here, or None for a file this program does not take.

    A reference is reference.json, answers.jsonl and files in honest/ with a plain name that ends in .jsonl,
    spelled in just these letters. Each is listed as it is or with .gz after it, and is kept unpacked without the .gz.
    """
    if not isinstance(path, str):
        return None
    kept = path[:-3] if path.endswith(".gz") else path
    if kept in REQUIRED:
        return kept
    where, _, name = kept.rpartition("/")
    return kept if where == "honest" and name.endswith(".jsonl") and _plain(name) else None


def _token(path: Path) -> str:
    """The token in a file. Nothing of it ever goes into an error."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(2 * MAX_TOKEN + 1)      # room for the line end and other space around a token of full length
    except FileNotFoundError:
        raise FetchError(f"No token file at {path}. Save the service's token in a file and name the file with --token-file, "
                         "or as token_file under [service] in the config.") from None
    except OSError as error:
        raise FetchError(f"Could not read the token file {path} ({_shown(error.strerror or type(error).__name__)}). "
                         "Name a file that holds the service's token.") from None
    try:
        token = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        token = None
    if token == "":
        raise FetchError(f"The token file {path} is empty. Save the service's token in it.")
    if token is None or len(raw) > 2 * MAX_TOKEN or len(token) > MAX_TOKEN or not _VISIBLE.fullmatch(token):
        raise FetchError(f"The token file {path} holds something other than a token. A token is one line of at most "
                         f"{MAX_TOKEN:,} characters, all of them visible ASCII with no spaces, so save the token and nothing "
                         "else in it.")
    return token


def _in_a_home(path, refusal: str) -> Path:
    """A path with a leading ~ made into the home folder it stands for. Refused where this machine has no such account."""
    try:
        return Path(path).expanduser()
    except RuntimeError:
        raise FetchError(refusal.format(path=_shown(str(path), 300))) from None


def open_to_others(token_file: Path) -> bool:
    """True where a token file can be read by its group or by every account. Only POSIX systems keep such modes.

    A folder named in place of a file is not one, whatever its mode. It is refused when it is read, and
    the mode that keeps a file to its account would lock the owner of a folder out of it.
    """
    try:
        mode = Path(token_file).expanduser().stat().st_mode
    except (OSError, RuntimeError, ValueError):
        return False
    return os.name == "posix" and stat.S_ISREG(mode) and bool(mode & 0o044)


def _address(url) -> tuple[bool, str, int | None, str]:
    """A service address as (https or not, host, port, path as typed), or a refusal. No connection is opened here."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
        plain = _VISIBLE.fullmatch(url) and not ("@" in parts.netloc or "?" in url or "#" in url)
    except (ValueError, TypeError, AttributeError):
        plain = False
    if not plain or not host or not (parts.scheme == "https" or (parts.scheme == "http" and host in LOCAL)):
        raise FetchError("The service address has to start with https:// and name a host, with no user name, query or "
                         f"fragment, and all of it in visible ASCII. Plain http:// is taken only for {' and '.join(LOCAL)}.")
    return parts.scheme == "https", host, port, parts.path


def usable(url) -> None:
    """Refuses an address no fetch could be made from. No connection is opened."""
    _address(url)


class _Service:
    """One reference service and its token. The token goes into one request header and nowhere else."""

    def __init__(self, url: str, token_file: Path):
        self._secure, self._host, self._port, self._path = _address(url)
        at = f"[{self._host}]" if ":" in self._host else self._host
        self.where = f"{'https' if self._secure else 'http'}://{at}{'' if self._port is None else f':{self._port}'}{self._path}"
        self.token_file = _in_a_home(token_file, "No token file at {path}, because this machine has no account of that name. Save "
                                     "the service's token in a file and name the file with --token-file, or as token_file under "
                                     "[service] in the config.")
        self._token = _token(self.token_file)
        self._context = ssl.create_default_context() if self._secure else None
        self._ends = time.monotonic() + FETCH_LIMIT

    def has_token(self, text: str) -> bool:
        """True for text that holds the token. A name that does is never put into a request, shown or kept."""
        return self._token in text

    def without_token(self, text: str) -> str:
        return without_token(self._token, text)

    def left(self) -> float:
        """The seconds this fetch has left. A fetch with none left is given up on."""
        left = self._ends - time.monotonic()
        if left <= 0:
            raise self._too_slow(whole=True)
        return left

    def _too_slow(self, whole: bool, path: str = "") -> FetchError:
        if whole:
            return FetchError(f"The fetch took longer than the {FETCH_LIMIT:g} s this program gives one fetch. Fetch fewer "
                              "references at a time with --only, or run the command again.")
        return FetchError(f"The service at {self.where} took longer{f' for {path[1:]}' if path else ''} than the "
                          f"{REQUEST_LIMIT:g} s this program gives one request. {_AGAIN}.")

    def get(self, path: str, write, limit: int) -> int:
        """Feeds the body of a 200 answer to write and gives its length. Reading stops one byte past the limit.

        An empty path asks for the list of references, and any other path for a file.

        The wait for each piece of an answer has its own limit, which a service can stay under for as long as it
        likes by sending a little at a time. So a timer ends the request once it has had its time, or the fetch has,
        and the body is read one piece at a time with the clock looked at after each.
        """
        left = self.left()
        span = min(left, REQUEST_LIMIT)
        late, ends, cut, over = self._too_slow(left < REQUEST_LIMIT, path), time.monotonic() + span, threading.Event(), threading.Event()
        if self._secure:
            connection = http.client.HTTPSConnection(self._host, self._port, timeout=min(TIMEOUT, span), context=self._context)
        else:
            connection = http.client.HTTPConnection(self._host, self._port, timeout=min(TIMEOUT, span))

        # http.client lets go of its socket before the body when an answer ends with its connection (HTTP/1.0, or
        # "Connection: close"), so the socket of this request is also kept here for the timer.
        held: list[socket.socket] = []

        def stop() -> None:
            # Shuts the socket down, which wakes a read that waits inside http.client. A socket that is still
            # connecting is not there to shut, so this goes on until the request has ended.
            cut.set()
            while not over.wait(0.05):
                for sock in (getattr(connection, "sock", None), *held):
                    if sock is not None:
                        try:
                            socket.socket.shutdown(sock, socket.SHUT_RDWR)
                        except OSError:
                            pass

        def timed_out() -> bool:
            return cut.is_set() or time.monotonic() >= ends

        timer = threading.Timer(span, stop)
        timer.name, timer.daemon = "oiv-fetch-limit", True
        timer.start()
        try:
            try:
                # the list is asked for at the path as typed, and a file one slash below it
                target = self._path.rstrip("/") + path if path else self._path or "/"
                connection.request("GET", target, headers={"Authorization": f"Bearer {self._token}", "User-Agent": "oiv"})
                held.append(connection.sock)
                response = connection.getresponse()
            except ssl.SSLCertVerificationError as error:
                if timed_out():
                    raise late from None
                why = _shown(getattr(error, "verify_message", None) or str(error))
                advice = _CERTIFICATE.get(getattr(error, "verify_code", None), "If the address is right, name a current set of CA "
                                          "certificates with the SSL_CERT_FILE variable and run the command again.")
                raise FetchError(f"The service at {self.where} did not show a certificate this machine trusts ({why}). "
                                 f"{advice}") from None
            except (OSError, http.client.HTTPException, ValueError) as error:
                if timed_out():
                    raise late from None
                # a plain ValueError is a host name that cannot be looked up, and its own words are never shown
                why = _why(error) if isinstance(error, (OSError, http.client.HTTPException)) else "its host name cannot be looked up"
                raise FetchError(f"Could not reach the service at {self.where} ({why}). See that the address is right "
                                 "and that this machine is online, then run the command again.") from None
            if timed_out():
                raise late
            if response.status != 200:
                raise self._refusal(response.status, response.getheader("Location"), path)
            size = 0
            while size <= limit and not timed_out():
                try:
                    # read1 comes back with each piece received, where read would wait for a full chunk
                    chunk = response.read1(min(_CHUNK, limit + 1 - size))
                except (OSError, http.client.HTTPException, ValueError) as error:
                    if timed_out():
                        raise late from None
                    raise FetchError(f"Could not reach the service at {self.where} to the end of "
                                     f"{path[1:] or 'its list of references'} ({_why(error)}). Run the command again.") from None
                if not chunk:
                    break
                write(chunk)
                size += len(chunk)
            if timed_out():
                raise late
            return size
        finally:
            over.set()
            timer.cancel()
            timer.join()
            connection.close()

    def _refusal(self, status: int, location: str | None, path: str) -> FetchError:
        """What to say about an answer other than 200. A file is named, since the address of the list was right for the list."""
        service, file = f"The service at {self.where}", path[1:]
        about = f" for {file}" if file else ""
        if 300 <= status < 400:
            return FetchError(f"{service} answered with a redirect ({status}) to {_shown(location or 'no address')}{about}. This "
                              "program follows no redirect, " + (f"and a service hands out its files where its list is. {_TELL}."
                                                                 if file else "so give it the address the service itself answers at."))
        if status == 401:
            return FetchError(f"{service} refused the token (401){about}. Save the token the service gave you in "
                              f"{self.token_file} and run the command again.")
        if status == 403:
            return FetchError(f"{service} answered 403{about}, so the token in {self.token_file} is not one that may fetch "
                              f"{'it' if file else 'the list'}. Ask whoever runs the service what the token may fetch.")
        if status == 503:
            return FetchError(f"{service} answered 503{about}. It hands out nothing until whoever runs it sets its token, so ask "
                              "them, or try again later.")
        if status == 404 and file:
            return FetchError(f"{service} lists {file} and answered 404 for it. {_AGAIN}.")
        if status == 404:
            return FetchError(f"{service} answered 404. See that the address is the service's list of references.")
        return FetchError(f"{service} answered {status}{about}. Try again later, and tell whoever runs the service if it repeats.")


def _files(name: str, rows, wrong) -> tuple[_File, ...]:
    if not isinstance(rows, list) or not rows:
        raise wrong(f"names no files for {name}")
    files, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise wrong(f"holds a file for {name} that is not an object")
        path, size, digest = row.get("path"), row.get("bytes"), row.get("sha256")
        kept = _kept_as(path)
        if kept is None:
            raise wrong(f"names a file {_shown(path)} for {name}. A reference is reference.json, answers.jsonl and files in honest/ "
                        f"with a plain name that ends in .jsonl, each as it is or with .gz after it, and this program takes no "
                        f"other file. {_PLAIN}")
        what = f"{name}/{path}"
        if type(size) is not int or size < 0:
            raise wrong(f"gives no size in bytes for {what}")
        if size > MAX_FILE:
            raise FetchError(f"The service lists {what} as {size:,} bytes, larger than the {MAX_FILE:,} bytes this program "
                             f"takes for one file. {_TELL}.")
        if not isinstance(digest, str) or not _HASH.fullmatch(digest.lower()):
            raise wrong(f"gives no sha256 of 64 hex digits for {what}")
        if kept.lower() in seen:
            raise wrong(f"names {name}/{kept} twice")
        seen.add(kept.lower())
        files.append(_File(path, kept, size, digest.lower()))
    for needed in REQUIRED:
        if needed not in {file.name for file in files}:
            raise wrong(f"names no {needed} for {name}")
    honest = sum(1 for file in files if file.name.startswith("honest/"))
    if honest > MAX_HONEST:
        raise FetchError(f"The service lists {honest:,} honest runs for {name}, more than the {MAX_HONEST} this program takes "
                         f"for one reference. {_TELL}.")
    return tuple(files)


def _entries(listing: dict) -> list[_Entry]:
    """The references in a service's list, refused unless every name, size and hash in it is one this program takes."""
    def wrong(what: str) -> FetchError:
        return FetchError(f"The service's list of references {what}. {_TELL}.")

    if listing.get("format") != SERVICE_FORMAT:
        raise FetchError(f"The service's list of references is in the format {_shown(listing.get('format'))} and this program "
                         f"reads {SERVICE_FORMAT}. Use a version of this program that reads the service's format.")
    rows = listing.get("references")
    if not isinstance(rows, list):
        raise wrong("holds no list under references")
    if not rows:
        raise FetchError("The service lists no references, so there is nothing to fetch. Ask whoever runs it what it hands out.")
    entries, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise wrong("holds an entry that is not an object")
        name = row.get("id")
        if not _plain(name):
            raise wrong(f"names a reference {_shown(name)}, which is not a plain name. {_PLAIN}")
        if name.lower() in seen:
            raise wrong(f"names {name} twice")
        seen.add(name.lower())
        entries.append(_Entry(name, _files(name, row.get("files"), wrong)))
    return entries


def _listed(service: _Service) -> list[_Entry]:
    """Asks the service for its list of references."""
    body = bytearray()
    if service.get("", body.extend, MAX_LIST) > MAX_LIST:
        raise FetchError(f"The service's list of references is longer than the {MAX_LIST:,} bytes this program reads. "
                         "See that the address is the service's list of references.")
    try:
        listing = json.loads(bytes(body).decode("utf-8"))
    except (ValueError, RecursionError):
        listing = None
    if not isinstance(listing, dict) or "format" not in listing:
        raise FetchError(f"The service at {service.where} did not answer with a list of references. "
                         "See that the address is the service's list of references.")
    entries = _entries(listing)
    if any(service.has_token(name) for entry in entries for name in (entry.id, *(file.path for file in entry.files))):
        raise FetchError("The service's list of references has the token this program sent in one of its names. A name is put "
                         f"into requests and shown, so nothing was fetched. {_TELL}.")
    return entries


def _chosen(entries: list[_Entry], only) -> list[_Entry]:
    wanted = {only} if isinstance(only, str) else set(only or ())
    missing = sorted(wanted - {entry.id for entry in entries})
    if missing:
        raise FetchError(f"The service does not list {_shown(', '.join(missing))}. It lists "
                         f"{_shown(', '.join(e.id for e in entries), 400)}, so name one of those.")
    return [entry for entry in entries if not wanted or entry.id in wanted]


def _in_the_way(home: Path) -> bool:
    """True when something sits where a reference goes and it is not an earlier copy of one."""
    if not (home.exists() or home.is_symlink()):
        return False
    return home.is_symlink() or not home.is_dir() or not (home / "reference.json").is_file()


class _Tally:
    """The bytes one fetch has kept so far, held to the limit for one fetch."""

    def __init__(self):
        self.bytes = 0

    def add(self, size: int) -> None:
        self.bytes += size
        if self.bytes > MAX_FETCH:
            raise FetchError(f"The files of this fetch unpack to more than the {MAX_FETCH:,} bytes this program takes in one fetch. "
                             f"Fetch fewer references at a time with --only, or tell whoever runs the service.")


def _free(into: Path) -> int | None:
    """The free bytes where a folder is or will be made, or None where that cannot be told."""
    place = into
    while not place.exists() and place != place.parent:
        place = place.parent
    try:
        return shutil.disk_usage(place).free
    except OSError:
        return None


def _unpack(source: Path, target: Path, what: str, tally: _Tally) -> None:
    size = 0
    try:
        with gzip.open(source, "rb") as packed, target.open("wb") as out:
            while chunk := packed.read(_CHUNK):
                size += len(chunk)
                if size > MAX_UNPACKED:
                    raise FetchError(f"{what} from the service unpacks to more than the {MAX_UNPACKED:,} bytes this program "
                                     f"takes for one file. {_TELL}.")
                tally.add(len(chunk))
                out.write(chunk)
    except (gzip.BadGzipFile, EOFError, zlib.error):
        raise FetchError(f"{what} from the service is named as gzip and does not unpack as gzip. {_TELL}.") from None


def _own(folder: Path) -> None:
    """Makes a folder for this account alone, where it is not there yet."""
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        pass


def _stage(service: _Service, listed: _Entry, staging: Path, tally: _Tally):
    """Downloads one reference into the staging folder, holds every file to its size and hash, and proves the folder loads."""
    home, served = staging / "new" / listed.id, staging / "served"
    _own(home.parent)
    _own(home)
    for file in listed.files:
        what, digest = f"{listed.id}/{file.path}", hashlib.sha256()
        with served.open("wb") as out:
            size = service.get(f"/{listed.id}/{file.path}", lambda chunk: (out.write(chunk), digest.update(chunk)), file.size)
        if size != file.size:
            raise FetchError(f"The service sent {'more' if size > file.size else 'fewer'} bytes than the {file.size:,} bytes "
                             f"its list states for {what}. {_AGAIN}.")
        if digest.hexdigest() != file.sha256:
            raise FetchError(f"The service sent {what} with another hash than its list states. {_AGAIN}.")
        target = home / file.name
        _own(target.parent)
        if file.path.endswith(".gz"):
            _unpack(served, target, what, tally)
        else:
            tally.add(size)
            served.replace(target)
        os.utime(staging)      # a staging folder that was written to lately is one a later fetch leaves alone
    try:
        reference = folder.load(home)
        names = [reference.id, reference.label, reference.kind, reference.model, *reference.same_service, reference.weights or ""]
        if not all(isinstance(name, str) and name.isprintable() for name in names):
            raise ValueError("a name in reference.json is not text a screen can show")
        if any(service.has_token(name) for name in names):
            raise ValueError("a name in reference.json has the token this program sent in it")
    except Exception as error:
        why = f"it has no {error.args[0]}" if isinstance(error, KeyError) and error.args else str(error) or type(error).__name__
        raise FetchError(f"{listed.id} from the service does not load as a reference ({_shown(why, 300)}). {_TELL}.") from None
    if reference.id != listed.id:
        raise FetchError(f"The service lists {listed.id} and the folder it sent names itself {_shown(reference.id)}. {_TELL}.")
    return reference, tuple(sorted(file.name for file in listed.files))


def _make(folder: Path, made: list[Path]) -> None:
    """Makes a folder and the missing folders above it, each for this account alone, and notes the ones it made."""
    missing, place = [], folder
    while not place.exists() and place != place.parent:
        missing.append(place)
        place = place.parent
    for place in reversed(missing):
        try:
            os.mkdir(place, 0o700)
        except FileExistsError:
            if not place.is_dir():
                raise
            continue    # made by someone else in the meantime, so it is not this fetch's to remove
        made.append(place)


def _clear(path: Path) -> None:
    """Removes a file or a folder with all that is in it, and goes on where it cannot."""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _cannot_write(into: Path, error: OSError) -> str:
    """Why a fetch could not write, with the advice that fits what went wrong."""
    where = f" at {_shown(str(error.filename), 300)}" if error.filename else ""
    if error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", None)):
        advice = "Free some space or name another folder with --into, then run the command again."
    elif error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        advice = "This account may not write there, so change who may write there or name another folder with --into."
    elif error.errno in (errno.EEXIST, errno.ENOTDIR, errno.EISDIR, errno.ENOTEMPTY):
        advice = "Something with a name the fetch needs is already there, so move it away or name another folder with --into."
    else:
        advice = "Name another folder with --into, or run the command again."
    return f"Could not write under {into} ({_shown(error.strerror or type(error).__name__)}{where}). {advice}"


def _swap(staging: Path, into: Path, name: str) -> Path:
    """Moves a staged folder into place. An earlier copy steps aside into the staging folder first."""
    new, old, home = staging / "new" / name, staging / "old" / name, into / name
    if home.exists():
        _own(old.parent)
        home.rename(old)
    new.rename(home)
    return home


def _clear_leftovers(into: Path) -> None:
    """Removes the staging folders that fetches which were killed left in a folder.

    One that was written to within the time a whole fetch may take can belong to a fetch that is still running,
    so it is left alone. An earlier copy that a killed fetch had moved aside goes back home first where its place
    is empty. Copies that a fetch could not put back, and said it kept, are never removed.
    """
    for staging in sorted(into.glob(".fetching-*")):
        try:
            if staging.is_symlink() or not staging.is_dir() or time.time() - staging.stat().st_mtime <= FETCH_LIMIT:
                continue
            if (staging / KEPT_ASIDE).is_dir() and any((staging / KEPT_ASIDE).iterdir()):
                continue
            for copy in sorted((staging / "old").iterdir()) if (staging / "old").is_dir() else []:
                home = into / copy.name
                if not (home.exists() or home.is_symlink()):
                    copy.rename(home)
        except OSError:
            continue
        _clear(staging)


def _put_back(staging: Path, into: Path, begun: list[str]) -> tuple[list[str], list[str]]:
    """Undoes the moves of a fetch that did not finish, last one first.

    `begun` names the references whose move into place had begun. Each was staged in full before that.
    Gives the references whose earlier copy could not go back home, and then those that had no
    earlier copy and whose new folder could not be taken out again.
    """
    kept, stayed = [], []
    for name in reversed(begun):
        new, old, home = staging / "new" / name, staging / "old" / name, into / name
        try:
            if not new.exists():    # the new folder went into place
                home.rename(new)
            if old.exists():        # the earlier copy stepped aside for it
                old.rename(home)
        except OSError:
            (kept if old.exists() else stayed).append(name)
    return kept, stayed


KEPT_ASIDE = "kept"     # inside a staging folder, the earlier copies a fetch could not put back
DECIDED = ("kind", "weights", "model")    # the folder decides these, and replay refuses an entry that states another value
KEPT = ("label", "same_service")          # the config may keep its own


def _model_name(name) -> str:
    """A model name as sessions are paired by it, without a maker's prefix and without regard to case."""
    return str(name or "").split("/")[-1].strip().lower()


def differences(fetched: Fetched, stated) -> tuple[list[str], list[str]]:
    """The settings a config entry states and the fetched folder gives otherwise.

    `stated` is the config's entry for the folder. First come the settings the folder
    decides, where the next replay would refuse the config, then the ones the config may keep.
    """
    same = {"kind": stated.kind == fetched.kind, "weights": stated.weights == fetched.weights,
            "model": _model_name(stated.model) == _model_name(fetched.model), "label": stated.label == fetched.label,
            "same_service": list(stated.same_service) == list(fetched.same_service)}
    differ = [setting for setting in (*DECIDED, *KEPT) if setting in stated.stated and not same[setting]]
    return [setting for setting in differ if setting in DECIDED], [setting for setting in differ if setting in KEPT]


def _reasoning_of(home: Path) -> bool | None:
    """The reasoning mode a reference folder states, or None where no folder is there or it cannot be read."""
    try:
        return bool(json.loads((home / "reference.json").read_text(encoding="utf-8")).get("reasoning", False))
    except (OSError, ValueError, AttributeError):
        return None


def entry(fetched: Fetched) -> str:
    """The [[reference]] entry that points a config at a fetched folder, as TOML."""
    def text(value) -> str:
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")

    lines = ["[[reference]]", f"id = {text(fetched.id)}", f"label = {text(fetched.label)}", f"kind = {text(fetched.kind)}",
             f"model = {text(fetched.model)}", 'adapter = "folder"', f"path = {text(str(fetched.path))}",
             f"same_service = {text(fetched.same_service)}"]
    if fetched.weights:
        lines.append(f"weights = {text(fetched.weights)}")
    return "\n".join(lines) + "\n"


def fetch(url: str, token_file: Path, into: Path, only=None) -> list[Fetched]:
    """Fetches every reference the service lists, or only those named, into one folder each under `into`.

    Nothing is moved into place until every file of every reference has its stated size and hash
    and every folder loads. A fetch that fails or is interrupted leaves `into` as it was. Folders
    already moved go back, and the folders the fetch made are removed.

    A refusal is a FetchError of one line. The token is in none of them, whatever the service sent.
    """
    into = _in_a_home(into, "Could not write under {path}, because this machine has no account of that name. Name another "
                      "folder with --into.").absolute()
    service = _Service(url, token_file)
    try:
        return _fetch_from(service, into, only)
    except FetchError as error:
        refusal = service.without_token(str(error))      # the one place every refusal passes through once the token is read
    raise FetchError(refusal)      # raised out here, so that the error it was made from does not travel with it


def _fetch_from(service: _Service, into: Path, only) -> list[Fetched]:
    chosen = _chosen(_listed(service), only)
    for listed in chosen:
        if _in_the_way(into / listed.id):
            raise FetchError(f"{into / listed.id} is in the way and is not a reference folder, so it was left alone. "
                             "Move it away or name another folder with --into.")
    stated, free = sum(file.size for listed in chosen for file in listed.files), _free(into)
    if stated > MAX_FETCH:
        raise FetchError(f"The service lists {stated:,} bytes for this fetch, more than the {MAX_FETCH:,} bytes this program takes "
                         "in one fetch. Fetch fewer references at a time with --only, or tell whoever runs the service.")
    if free is not None and stated > free:
        raise FetchError(f"This fetch needs {stated:,} bytes for the files the service lists, and {free:,} bytes are free where "
                         f"{into} is. Free some space or name another folder with --into.")
    made, staging, begun, kept, done = [], None, [], [], False
    try:
        _make(into, made)
        _clear_leftovers(into)
        staging = Path(tempfile.mkdtemp(prefix=".fetching-", dir=into))
        tally = _Tally()
        staged = [_stage(service, listed, staging, tally) for listed in chosen]
        service.left()
        os.utime(staging)
        out = []
        for reference, names in staged:
            before = _reasoning_of(into / reference.id)
            begun.append(reference.id)
            home = _swap(staging, into, reference.id)
            out.append(Fetched(reference.id, home, reference.label, reference.kind, reference.model, list(reference.same_service),
                               reference.weights, names, sum((home / name).stat().st_size for name in names),
                               reasoning=reference.reasoning, reasoning_before=before))
        done = True
        return out
    except BaseException as error:      # an interrupt too, since whatever stops a fetch, the folders go back to what they were
        kept, stayed = _put_back(staging, into, begun) if begun else ([], [])
        left = ""
        if kept:        # an earlier copy that cannot go back is never thrown away with the staging folder
            aside = staging / "old"
            try:
                aside = aside.rename(staging / KEPT_ASIDE)
            except OSError:
                pass
            left += (f" The earlier copy of {', '.join(sorted(kept))} could not be put back. It is kept in {aside}, so move it "
                     "back by hand.")
        if stayed:
            left += f" The new folder of {', '.join(sorted(stayed))} could not be taken out again, so it stayed in {into}."
        if isinstance(error, OSError):
            raise FetchError(_cannot_write(into, error) + left) from None
        if left and isinstance(error, (FetchError, KeyboardInterrupt)):
            raise FetchError((str(error) if isinstance(error, FetchError) else "The fetch was interrupted.") + left) from None
        raise
    finally:
        if staging is not None:
            for path in ([staging / "served", staging / "new"] if kept else [staging]):
                _clear(path)
        if not done:
            for place in reversed(made):
                try:
                    place.rmdir()
                except OSError:
                    break
