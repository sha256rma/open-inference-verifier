"""Fetches references from a reference service into folders on this machine.

The service's side is described in spec/reference.md. This is the one module of the program
that opens a connection, and it does so only when the fetch command is run.
"""
from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import re
import shutil
import ssl
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from oiv.references import folder

SERVICE_FORMAT = "oiv-reference-service/1"
MAX_LIST = 1_000_000          # bytes of the list of references
MAX_FILE = 50_000_000         # bytes of one file as served
MAX_UNPACKED = 250_000_000    # bytes of one file once unpacked
MAX_TOKEN = 4096
TIMEOUT = 30
LOCAL = ("127.0.0.1", "localhost")
REQUIRED = ("reference.json", "answers.jsonl")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_VISIBLE = re.compile(r"[\x21-\x7e]+")
_HASH = re.compile(r"[0-9a-f]{64}")
_CHUNK = 1 << 16
_TELL = "Tell whoever runs the service"
_AGAIN = "Run the command again, and tell whoever runs the service if it repeats"
_PLAIN = "A plain name is letters, digits, dots, dashes and underscores, and starts with a letter or a digit"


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


def _plain(name) -> bool:
    return isinstance(name, str) and _NAME.fullmatch(name) is not None


def _kept_as(path) -> str | None:
    """The name a listed file is kept under here, or None for a path this program does not take.

    A path is a plain name, or a plain name inside honest/. A closing .gz is dropped, because the file is kept unpacked.
    """
    if not isinstance(path, str):
        return None
    where, _, name = path.rpartition("/")
    name = name[:-3] if name.endswith(".gz") else name
    if where not in ("", "honest") or not _plain(name) or (not where and name == "honest"):
        return None
    return f"{where}/{name}" if where else name


def _token(path: Path) -> str:
    """The token in a file. Nothing of it ever goes into an error."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_TOKEN + 1)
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
    if token is None or len(raw) > MAX_TOKEN or not _VISIBLE.fullmatch(token):
        raise FetchError(f"The token file {path} holds something other than a token. A token is one line with no spaces, "
                         "so save the token and nothing else in it.")
    return token


def _address(url) -> tuple[bool, str, int | None, str]:
    """A service address as (https or not, host, port, path), or a refusal. No connection is opened here."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
        plain = _VISIBLE.fullmatch(url) and not ("@" in parts.netloc or "?" in url or "#" in url)
    except (ValueError, TypeError, AttributeError):
        plain = False
    if not plain or not host or not (parts.scheme == "https" or (parts.scheme == "http" and host in LOCAL)):
        raise FetchError("The service address has to start with https:// and name a host, with no user name, query or "
                         f"fragment. Plain http:// is taken only for {' and '.join(LOCAL)}.")
    return parts.scheme == "https", host, port, parts.path.rstrip("/")


class _Service:
    """One reference service and its token. The token goes into one request header and nowhere else."""

    def __init__(self, url: str, token_file: Path):
        self._secure, self._host, self._port, self._path = _address(url)
        at = f"[{self._host}]" if ":" in self._host else self._host
        self.where = f"{'https' if self._secure else 'http'}://{at}{'' if self._port is None else f':{self._port}'}{self._path}"
        self.token_file = Path(token_file).expanduser()
        self._token = _token(self.token_file)
        self._context = ssl.create_default_context() if self._secure else None

    def get(self, path: str, write, limit: int) -> int:
        """Feeds the body of a 200 answer to write and gives its length. Reading stops one byte past the limit."""
        if self._secure:
            connection = http.client.HTTPSConnection(self._host, self._port, timeout=TIMEOUT, context=self._context)
        else:
            connection = http.client.HTTPConnection(self._host, self._port, timeout=TIMEOUT)
        try:
            try:
                connection.request("GET", (self._path + path) or "/", headers={"Authorization": f"Bearer {self._token}", "User-Agent": "oiv"})
                response = connection.getresponse()
            except ssl.SSLCertVerificationError as error:
                why = _shown(getattr(error, "verify_message", None) or str(error))
                raise FetchError(f"The service at {self.where} did not show a certificate this machine trusts ({why}). If the "
                                 "address is right, name a current set of CA certificates with the SSL_CERT_FILE variable and "
                                 "run the command again.") from None
            except (OSError, http.client.HTTPException, ValueError) as error:
                # a plain ValueError is a host name that cannot be looked up, and its own words are never shown
                why = _why(error) if isinstance(error, (OSError, http.client.HTTPException)) else "its host name cannot be looked up"
                raise FetchError(f"Could not reach the service at {self.where} ({why}). See that the address is right "
                                 "and that this machine is online, then run the command again.") from None
            if response.status != 200:
                raise self._refusal(response.status, response.getheader("Location"), path)
            size = 0
            while size <= limit:
                try:
                    chunk = response.read(min(_CHUNK, limit + 1 - size))
                except (OSError, http.client.HTTPException) as error:
                    raise FetchError(f"Could not reach the service at {self.where} to the end of an answer ({_why(error)}). "
                                     "Run the command again.") from None
                if not chunk:
                    break
                write(chunk)
                size += len(chunk)
            return size
        finally:
            connection.close()

    def _refusal(self, status: int, location: str | None, path: str) -> FetchError:
        service = f"The service at {self.where}"
        if 300 <= status < 400:
            return FetchError(f"{service} answered with a redirect ({status}) to {_shown(location or 'no address')}. This program "
                              "follows no redirect, so give it the address the service itself answers at.")
        if status == 401:
            return FetchError(f"{service} refused the token (401). Save the token the service gave you in {self.token_file} "
                              "and run the command again.")
        if status == 503:
            return FetchError(f"{service} answered 503. It hands out nothing until whoever runs it sets its token, so ask them, "
                              "or try again later.")
        if status == 404 and path:
            return FetchError(f"{service} lists {path[1:]} and answered 404 for it. {_AGAIN}.")
        if status == 404:
            return FetchError(f"{service} answered 404. See that the address is the service's list of references.")
        return FetchError(f"{service} answered {status}. Try again later, and tell whoever runs the service if it repeats.")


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
            raise wrong(f"names a file {_shown(path)} for {name}, which is not a plain name or a plain name inside honest/. {_PLAIN}")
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
    return _entries(listing)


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


def _unpack(source: Path, target: Path, what: str) -> None:
    size = 0
    try:
        with gzip.open(source, "rb") as packed, target.open("wb") as out:
            while chunk := packed.read(_CHUNK):
                size += len(chunk)
                if size > MAX_UNPACKED:
                    raise FetchError(f"{what} from the service unpacks to more than the {MAX_UNPACKED:,} bytes this program "
                                     f"takes for one file. {_TELL}.")
                out.write(chunk)
    except (gzip.BadGzipFile, EOFError, zlib.error):
        raise FetchError(f"{what} from the service is named as gzip and does not unpack as gzip. {_TELL}.") from None


def _stage(service: _Service, listed: _Entry, staging: Path):
    """Downloads one reference into the staging folder, holds every file to its size and hash, and proves the folder loads."""
    home, served = staging / "new" / listed.id, staging / "served"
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
        target.parent.mkdir(parents=True, exist_ok=True)
        if file.path.endswith(".gz"):
            _unpack(served, target, what)
        else:
            served.replace(target)
    try:
        reference = folder.load(home)
        names = [reference.id, reference.label, reference.kind, reference.model, *reference.same_service, reference.weights or ""]
        if not all(isinstance(name, str) and name.isprintable() for name in names):
            raise ValueError("a name in reference.json is not text a screen can show")
    except Exception as error:
        why = f"it has no {error.args[0]}" if isinstance(error, KeyError) and error.args else str(error) or type(error).__name__
        raise FetchError(f"{listed.id} from the service does not load as a reference ({_shown(why)}). {_TELL}.") from None
    if reference.id != listed.id:
        raise FetchError(f"The service lists {listed.id} and the folder it sent names itself {_shown(reference.id)}. {_TELL}.")
    return reference, tuple(sorted(file.name for file in listed.files))


def _swap(staging: Path, into: Path, name: str) -> Path:
    """Moves a staged folder into place. An earlier copy steps aside first and comes back if the move fails."""
    new, old, home = staging / "new" / name, staging / "old" / name, into / name
    earlier = home.exists()
    if earlier:
        old.parent.mkdir(exist_ok=True)
        home.rename(old)
    try:
        new.rename(home)
    except OSError:
        if earlier:
            old.rename(home)
        raise
    return home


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
    and every folder loads, so a fetch that fails leaves `into` as it was.
    """
    service = _Service(url, token_file)
    chosen = _chosen(_listed(service), only)
    into = Path(into).expanduser().absolute()
    for listed in chosen:
        if _in_the_way(into / listed.id):
            raise FetchError(f"{into / listed.id} is in the way and is not a reference folder, so it was left alone. "
                             "Move it away or name another folder with --into.")
    staging = None
    try:
        into.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".fetching-", dir=into))
        staged = [_stage(service, listed, staging) for listed in chosen]
        out = []
        for reference, names in staged:
            home = _swap(staging, into, reference.id)
            out.append(Fetched(reference.id, home, reference.label, reference.kind, reference.model, list(reference.same_service),
                               reference.weights, names, sum((home / name).stat().st_size for name in names)))
        return out
    except OSError as error:
        raise FetchError(f"Could not write under {into} ({_shown(error.strerror or type(error).__name__)}). "
                         "Free some space or name another folder with --into, then run the command again.") from None
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
