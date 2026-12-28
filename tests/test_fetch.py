"""Fetching references from a service. The service in these tests runs on this machine, on a port the system picks."""
import dataclasses
import errno
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import socket
import ssl
import sys
import threading
import time
import tomllib
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import repo_rules
from helpers import Maker, make_reference, turns
from oiv import cli
from oiv import fetch as fetching
from oiv import pipeline
from oiv.config import ConfigError, load_config
from oiv.fetch import FetchError, fetch
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.references import folder
from oiv.references.model import KINDS

TOKEN = "made-up-token-5f2c9a"
FILES = ["answers.jsonl", "honest/self1_maker.jsonl", "honest/self2_maker.jsonl", "honest/self3_maker.jsonl", "reference.json"]


def packed(reference, scratch: Path) -> dict[str, bytes]:
    """What a service serves for one reference, which is its folder with the answer files gzipped."""
    folder.save(reference, scratch)
    files = {"reference.json": (scratch / "reference.json").read_bytes()}
    for path in [scratch / "answers.jsonl", *sorted((scratch / "honest").glob("*.jsonl"))]:
        files[path.relative_to(scratch).as_posix() + ".gz"] = gzip.compress(path.read_bytes(), mtime=0)
    return files


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        service = self.server.service
        service.requests.append((self.path, dict(self.headers)))
        status, headers, body = service.answer(self.path, self.headers.get("Authorization"))
        time.sleep(service.wait)
        self.send_response(status)
        for name, value in {"Content-Length": str(len(body)), **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Service:
    """A reference service that answers the way spec/reference.md says. A test can bend what it serves."""

    def __init__(self, token: str | None = TOKEN):
        self.token = token
        self.entries: dict[str, dict] = {}
        self.files: dict[str, dict[str, bytes]] = {}
        self.requests: list[tuple[str, dict]] = []
        self.fixed: dict[str, tuple[int, dict, bytes]] = {}
        self.bend = lambda listing: None
        self.wait = 0.0
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.service = self
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/refs"

    def add(self, reference, scratch: Path) -> None:
        self.entries[reference.id] = {
            "id": reference.id, "label": reference.label, "kind": reference.kind, "model": reference.model,
            "reasoning": reference.reasoning, "same_service": reference.same_service, "weights": reference.weights,
        }
        self.files[reference.id] = packed(reference, scratch)

    def listing(self) -> dict:
        listing = {"format": "oiv-reference-service/1", "references": [
            {**entry, "files": [{"path": path, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
                                for path, body in self.files[name].items()]}
            for name, entry in self.entries.items()]}
        self.bend(listing)
        return listing

    def answer(self, path: str, authorization: str | None) -> tuple[int, dict, bytes]:
        if path in self.fixed:
            return self.fixed[path]
        if self.token is None:
            return 503, {}, b'{"error": "no token is set"}'
        if authorization != f"Bearer {self.token}":
            return 401, {}, b'{"error": "the token is missing or wrong"}'
        if path == "/refs":
            return 200, {"Content-Type": "application/json"}, json.dumps(self.listing()).encode()
        name, _, file = path.removeprefix("/refs/").partition("/")
        body = self.files.get(name, {}).get(file)
        if body is None:
            return 404, {}, b'{"error": "not found"}'
        return 200, {"Content-Type": "application/octet-stream"}, body

    def asked(self) -> list[str]:
        return [path for path, _ in self.requests]

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()
        return self

    def __exit__(self, *_):
        self._server.shutdown()
        self._server.server_close()


class Raw:
    """A listener on this machine that hands each connection to a function, for answers no HTTP library would send.

    It lets go of every connection after `lasts` seconds, so that a client with no limit of its own still comes back.
    """

    def __init__(self, serve, lasts: float = 2.5):
        self._serve, self._ends, self.lasts = serve, threading.Event(), lasts
        self._listener = socket.socket()
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(8)
        self._listener.settimeout(0.02)
        self.url = f"http://127.0.0.1:{self._listener.getsockname()[1]}/refs"
        self.requests: list[bytes] = []

    def _accept(self):
        while not self._ends.is_set():
            try:
                connection, _ = self._listener.accept()
            except OSError:
                continue
            threading.Thread(target=self._one, args=(connection,), daemon=True).start()

    def _one(self, connection):
        try:
            self.requests.append(connection.recv(65536))
            self._serve(connection, self)
        except OSError:
            pass
        finally:
            connection.close()

    def drip(self, connection, first: bytes, piece: bytes, every: float = 0.02) -> None:
        """Sends a start, then the same small piece again and again."""
        connection.sendall(first)
        started = time.monotonic()
        while not self._ends.is_set() and time.monotonic() - started < self.lasts:
            connection.sendall(piece)
            time.sleep(every)

    def __enter__(self):
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *_):
        self._ends.set()
        self._listener.close()


@pytest.fixture
def service(tmp_path):
    with Service() as running:
        running.add(make_reference(), tmp_path / "packed" / "model-x.maker")
        yield running


@pytest.fixture
def elsewhere():
    """A second service, which no request may reach."""
    with Service() as other:
        yield other


@pytest.fixture
def no_connection(monkeypatch):
    """Fails a test that opens a connection."""
    def opened(*args, **kwargs):
        raise AssertionError("a connection was opened")
    monkeypatch.setattr(socket, "create_connection", opened)


@pytest.fixture
def token_file(tmp_path):
    path = tmp_path / "secrets" / "service-token"
    path.parent.mkdir()
    path.write_text(TOKEN + "\n", encoding="utf-8")
    path.chmod(0o600)
    return path


def files_in(path: Path) -> list[str]:
    return sorted(p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file())


def left_in(path: Path) -> list[str]:
    """Everything under a folder, hidden names and half-written files too."""
    return sorted(p.relative_to(path).as_posix() for p in path.rglob("*")) if path.exists() else []


def refused(url, token_file, into, **more) -> str:
    """Runs a fetch that has to fail and gives back its error, which is one line and never shows the token."""
    with pytest.raises(FetchError) as caught:
        try:
            fetch(url, token_file, into, **more)
        except KeyboardInterrupt:      # one that got out would end the whole test run, so it fails this test and no more
            pytest.fail("the fetch let a KeyboardInterrupt out")
    message, error = str(caught.value), caught.value
    assert "\n" not in message and message.endswith(".")
    while error is not None:
        assert TOKEN not in str(error) and TOKEN not in repr(error)
        error = error.__cause__ or error.__context__
    return message


# the good path ----------------------------------------------------------------------------
def test_a_fetched_reference_is_the_folder_the_service_packed(service, token_file, tmp_path):
    original = make_reference()
    (fetched,) = fetch(service.url, token_file, tmp_path / "references")
    assert fetched.path == tmp_path / "references" / "model-x.maker"
    assert (fetched.id, fetched.label, fetched.kind, fetched.model) == ("model-x.maker", "Maker's service", "maker-api", "model-x")
    assert fetched.same_service == ["generic:api.maker.example"] and fetched.weights is None
    assert files_in(fetched.path) == FILES == list(fetched.files)
    assert fetched.bytes == sum((fetched.path / name).stat().st_size for name in FILES)
    loaded = folder.load(fetched.path)
    assert loaded.run.answers == original.run.answers and [run.answers for run in loaded.honest] == [run.answers for run in original.honest]
    assert (loaded.tests, loaded.seed, loaded.source) == (original.tests, original.seed, original.source)


def test_a_fetched_reference_scores_a_session_as_the_original_does(service, token_file, tmp_path):
    (fetched,) = fetch(service.url, token_file, tmp_path / "references")
    session = turns(Maker(tilt=0.2).answers(8, seed=77))
    for mechanism in (TextAudit, FirstToken, TokenCount):
        readings = []
        for reference in (make_reference(), folder.load(fetched.path)):
            state = mechanism(reference).new_state()
            for turn in session:
                state.add(turn)
            readings.append(state.result().as_dict())
        assert readings[0] == readings[1] and readings[0]["value"] is not None, mechanism.name


def test_the_token_travels_in_the_authorization_header_and_nowhere_else(service, token_file, tmp_path):
    fetch(service.url, token_file, tmp_path / "references")
    assert service.asked() == ["/refs", "/refs/model-x.maker/reference.json", "/refs/model-x.maker/answers.jsonl.gz",
                               *(f"/refs/model-x.maker/honest/self{i}_maker.jsonl.gz" for i in (1, 2, 3))]
    for path, headers in service.requests:
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        assert TOKEN not in path and [name for name, value in headers.items() if TOKEN in value] == ["Authorization"]


def test_plain_http_reaches_this_machine_by_name(service, token_file, tmp_path):
    (fetched,) = fetch(service.url.replace("127.0.0.1", "localhost"), token_file, tmp_path / "references")
    assert folder.load(fetched.path).id == "model-x.maker" and service.asked()[0] == "/refs"


def lives_at(service, list_path: str, base: str) -> list[str]:
    """Moves a service's list to one path and its files under another, and gives the paths a fetch then asks for."""
    service.fixed[list_path] = (200, {"Content-Type": "application/json"}, json.dumps(service.listing()).encode())
    for name, files in service.files.items():
        for path, body in files.items():
            service.fixed[f"{base}/{name}/{path}"] = (200, {}, body)
    return [list_path] + [f"{base}/{name}/{path}" for name, files in service.files.items() for path in files]


def test_a_list_that_lives_at_an_address_with_a_closing_slash_is_asked_for_there(service, token_file, tmp_path):
    asked = lives_at(service, "/refs/", "/refs")
    service.fixed["/refs"] = (307, {"Location": "/refs/"}, b"")      # as a framework does that serves the list at /refs/
    message = refused(service.url, token_file, tmp_path / "references")
    assert "redirect" in message and "/refs/" in message and service.asked() == ["/refs"]
    service.requests.clear()
    (fetched,) = fetch(service.url + "/", token_file, tmp_path / "references")
    assert folder.load(fetched.path).id == "model-x.maker" and service.asked() == asked


@pytest.mark.parametrize("typed, list_path, base", [
    ("", "/", ""), ("/", "/", ""), ("/a/b", "/a/b", "/a/b"), ("/a/b/", "/a/b/", "/a/b"), ("/a/b//", "/a/b//", "/a/b"),
])
def test_the_list_is_asked_for_at_the_path_as_typed_and_a_file_one_slash_below_it(service, token_file, tmp_path, typed, list_path, base):
    asked = lives_at(service, list_path, base)
    (fetched,) = fetch(service.url.removesuffix("/refs") + typed, token_file, tmp_path / "references")
    assert folder.load(fetched.path).id == "model-x.maker" and service.asked() == asked


def test_a_refusal_names_the_address_as_it_was_typed(service, token_file, tmp_path):
    service.fixed["/refs/"] = (500, {}, b"")
    assert f"The service at {service.url}/ responded with 500" in refused(service.url + "/", token_file, tmp_path / "references")


# what a file has to be --------------------------------------------------------------------
def listed(listing: dict, path: str, reference: int = 0) -> dict:
    return next(file for file in listing["references"][reference]["files"] if file["path"] == path)


def test_a_file_that_does_not_match_its_hash_is_refused(service, token_file, tmp_path):
    service.bend = lambda listing: listed(listing, "answers.jsonl.gz").update(sha256="0" * 64)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker/answers.jsonl.gz" in message and "hash" in message
    assert left_in(tmp_path / "references") == []


@pytest.mark.parametrize("off, words", [(-1, "more bytes than"), (1, "fewer bytes than")])
def test_a_file_longer_or_shorter_than_the_list_states_is_refused(service, token_file, tmp_path, off, words):
    size = len(service.files["model-x.maker"]["honest/self2_maker.jsonl.gz"])
    service.bend = lambda listing: listed(listing, "honest/self2_maker.jsonl.gz").update(bytes=size + off)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker/honest/self2_maker.jsonl.gz" in message and words in message and f"{size + off:,} bytes" in message
    assert left_in(tmp_path / "references") == []


def test_a_file_stated_larger_than_the_cap_is_refused_before_any_download(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "MAX_FILE", len(service.files["model-x.maker"]["answers.jsonl.gz"]) - 1)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker/answers.jsonl.gz" in message and "larger than" in message and f"{fetching.MAX_FILE:,} bytes" in message
    assert service.asked() == ["/refs"] and left_in(tmp_path / "references") == []


def test_a_file_that_unpacks_past_the_cap_is_refused(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "MAX_UNPACKED", 1_000_000)
    service.files["model-x.maker"]["honest/zeros.jsonl.gz"] = gzip.compress(b"\n" * 3_000_000)
    assert len(service.files["model-x.maker"]["honest/zeros.jsonl.gz"]) < 10_000
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker/honest/zeros.jsonl.gz" in message and "unpacks" in message and "1,000,000 bytes" in message
    assert left_in(tmp_path / "references") == []


def test_a_gz_file_that_is_not_gzip_is_refused(service, token_file, tmp_path):
    service.files["model-x.maker"]["answers.jsonl.gz"] = b'{"q": "t1-fruit", "a": "Pear"}\n'
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker/answers.jsonl.gz" in message and "gzip" in message
    assert left_in(tmp_path / "references") == []


def test_a_list_longer_than_the_cap_is_refused(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "MAX_LIST", 1200)
    service.add(*another(tmp_path))
    assert len(json.dumps(service.listing())) > 1200
    message = refused(service.url, token_file, tmp_path / "references")
    assert "list" in message and "1,200 bytes" in message and service.asked() == ["/refs"]


# how much one fetch may take ---------------------------------------------------------------
def unpacked(service, name: str) -> int:
    return sum(len(gzip.decompress(body)) if path.endswith(".gz") else len(body) for path, body in service.files[name].items())


def test_the_limits_of_one_fetch_are_the_ones_the_spec_states():
    assert (fetching.MAX_HONEST, fetching.MAX_FETCH) == (64, 1_000_000_000)


def test_a_reference_with_more_honest_runs_than_the_program_takes_is_refused_before_any_download(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "MAX_HONEST", 3, raising=False)
    fetch(service.url, token_file, tmp_path / "three-are-fine")
    service.requests.clear()
    service.files["model-x.maker"]["honest/one-more.jsonl.gz"] = service.files["model-x.maker"]["honest/self1_maker.jsonl.gz"]
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker" in message and "4 honest runs" in message and "more than the 3 " in message
    assert service.asked() == ["/refs"] and left_in(tmp_path / "references") == []


def test_a_fetch_that_unpacks_more_in_all_than_the_program_takes_is_refused_and_nothing_lands(service, token_file, tmp_path, monkeypatch):
    service.add(*another(tmp_path))
    room = max(unpacked(service, "model-x.maker"), unpacked(service, "model-y.maker")) + 10      # room for either, and not for both
    monkeypatch.setattr(fetching, "MAX_FETCH", room, raising=False)
    message = refused(service.url, token_file, tmp_path / "references")
    assert f"{room:,} bytes" in message and "in one fetch" in message and "--only" in message
    assert left_in(tmp_path / "references") == []
    for name in ("model-x.maker", "model-y.maker"):
        (fetched,) = fetch(service.url, token_file, tmp_path / "references", only=[name])
        assert fetched.bytes == unpacked(service, name) <= room


def test_a_fetch_whose_files_are_stated_larger_in_all_than_the_program_takes_is_refused_before_any_download(service, token_file, tmp_path,
                                                                                                         monkeypatch):
    stated = sum(len(body) for body in service.files["model-x.maker"].values())
    monkeypatch.setattr(fetching, "MAX_FETCH", stated - 1, raising=False)
    message = refused(service.url, token_file, tmp_path / "references")
    assert f"{stated:,} bytes" in message and f"{stated - 1:,} bytes" in message and "in one fetch" in message
    assert service.asked() == ["/refs"] and left_in(tmp_path / "references") == []


def test_a_fetch_that_needs_more_room_than_is_free_is_refused_before_any_download(service, token_file, tmp_path, monkeypatch):
    stated = sum(len(body) for body in service.files["model-x.maker"].values())
    free, asked_about = [stated - 1], []

    def usage(path):
        asked_about.append(Path(path))
        return shutil._ntuple_diskusage(10 * stated, 10 * stated - free[0], free[0])

    monkeypatch.setattr(fetching.shutil, "disk_usage", usage)
    into = tmp_path / "not" / "there" / "yet"
    message = refused(service.url, token_file, into)
    assert f"{stated:,} bytes" in message and f"{stated - 1:,} bytes are free" in message and str(into) in message and "--into" in message
    assert service.asked() == ["/refs"] and not (tmp_path / "not").exists()
    assert asked_about == [tmp_path]      # the nearest folder that is there, since the one named is not made yet
    free[0] = stated
    (fetched,) = fetch(service.url, token_file, into)
    assert fetched.path == into / "model-x.maker"


# what lands on this machine ---------------------------------------------------------------
def snapshot(path: Path) -> dict[str, bytes]:
    return {name: (path / name).read_bytes() for name in files_in(path)}


def another(tmp_path, name: str = "model-y.maker"):
    return dataclasses.replace(make_reference(seed=12), id=name, model=name.split(".")[0]), tmp_path / "packed" / name


def test_a_second_fetch_replaces_the_first(service, token_file, tmp_path):
    into = tmp_path / "references"
    fetch(service.url, token_file, into)
    service.add(make_reference(honest=2, seed=12), tmp_path / "packed" / "again")
    (fetched,) = fetch(service.url, token_file, into)
    assert files_in(fetched.path) == [name for name in FILES if "self3" not in name]
    assert folder.load(fetched.path).run.answers == make_reference(honest=2, seed=12).run.answers
    assert [p.name for p in into.iterdir()] == ["model-x.maker"]


def test_a_fetch_that_fails_leaves_the_earlier_copy_as_it_was(service, token_file, tmp_path):
    into = tmp_path / "references"
    fetch(service.url, token_file, into)
    before = snapshot(into)
    service.add(make_reference(honest=2, seed=12), tmp_path / "packed" / "again")
    service.bend = lambda listing: listed(listing, "honest/self2_maker.jsonl.gz").update(sha256="0" * 64)
    refused(service.url, token_file, into)
    assert snapshot(into) == before and [p.name for p in into.iterdir()] == ["model-x.maker"]


def test_one_reference_that_fails_keeps_the_others_from_being_written(service, token_file, tmp_path):
    service.add(*another(tmp_path))
    service.bend = lambda listing: listed(listing, "reference.json", reference=1).update(sha256="0" * 64)
    assert "model-y.maker/reference.json" in refused(service.url, token_file, tmp_path / "references")
    assert left_in(tmp_path / "references") == []


def test_every_reference_the_service_lists_is_fetched(service, token_file, tmp_path):
    service.add(*another(tmp_path))
    fetched = fetch(service.url, token_file, tmp_path / "references")
    assert [f.id for f in fetched] == ["model-x.maker", "model-y.maker"] == sorted(p.name for p in (tmp_path / "references").iterdir())
    assert [folder.load(f.path).model for f in fetched] == ["model-x", "model-y"]


@pytest.mark.parametrize("only", [["model-y.maker"], ("model-y.maker", "model-y.maker"), "model-y.maker"])
def test_only_the_references_named_are_fetched(service, token_file, tmp_path, only):
    service.add(*another(tmp_path))
    (fetched,) = fetch(service.url, token_file, tmp_path / "references", only=only)
    assert fetched.id == "model-y.maker" and [p.name for p in (tmp_path / "references").iterdir()] == ["model-y.maker"]
    assert not [path for path in service.asked() if "model-x.maker" in path]


def test_a_reference_the_service_does_not_list_is_named_next_to_what_it_lists(service, token_file, tmp_path):
    message = refused(service.url, token_file, tmp_path / "references", only=["model-x.maker", "model-z.maker"])
    assert "model-z.maker" in message and "model-x.maker" in message
    assert service.asked() == ["/refs"] and left_in(tmp_path / "references") == []


def repack(service, **changes) -> None:
    manifest = json.loads(service.files["model-x.maker"]["reference.json"])
    manifest.update(changes)
    service.files["model-x.maker"]["reference.json"] = json.dumps(manifest).encode()


def test_a_folder_that_does_not_load_as_a_reference_is_refused(service, token_file, tmp_path):
    repack(service, kind="guess")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker" in message and f"reference kind must be one of {', '.join(KINDS)}, found 'guess'" in message
    assert left_in(tmp_path / "references") == []


@pytest.mark.parametrize("changes", [
    {"label": 5}, {"label": "Maker\x1b[31m service"}, {"label": "two\nlines"}, {"label": "\ud800"}, {"model": ["model-x"]},
    {"same_service": ["generic:api.maker.example\x07"]}, {"same_service": [5]}, {"weights": 7},
])
def test_a_folder_whose_names_are_not_text_a_screen_can_show_is_refused(service, token_file, tmp_path, changes):
    repack(service, **changes)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker from the service does not load as a reference" in message and "\x1b" not in message
    assert left_in(tmp_path / "references") == []


def rewrite_answers(service, change) -> None:
    rows = [json.loads(line) for line in gzip.decompress(service.files["model-x.maker"]["answers.jsonl.gz"]).splitlines()]
    service.files["model-x.maker"]["answers.jsonl.gz"] = gzip.compress(
        "".join(json.dumps(change(row)) + "\n" for row in rows).encode(), mtime=0)


# seven references a reviewer bent. Each was fetched with exit 0 and then broke every replay.
@pytest.mark.parametrize("bend, words", [
    (lambda service: repack(service, tests={"t1": 5}), ["reference.json", "tests.t1 has to be a table"]),
    (lambda service: repack(service, tests=["t1"]), ["reference.json", "tests has to be a table"]),
    (lambda service: repack(service, tests={"t1": {"statistics": ["no-such-statistic"]}}), ["tests.t1.statistics", "no-such-statistic"]),
    (lambda service: repack(service, seeds={"text-audit": "x"}), ["reference.json", "seeds.text-audit has to be a whole number"]),
    (lambda service: rewrite_answers(service, lambda row: {**row, "q": 5}), ["answers.jsonl line 1", "q has to be text"]),
    (lambda service: rewrite_answers(service, lambda row: {**row, "pt": "twelve"}), ["answers.jsonl line 1", "pt has to be a whole number"]),
    (lambda service: rewrite_answers(service, lambda row: {**row, "first": "Pe"}), ["answers.jsonl line 1", "first has to be a table"]),
])
def test_a_folder_that_would_break_every_replay_is_refused_by_the_command_and_nothing_is_written(service, token_file, tmp_path, capsys,
                                                                                                bend, words):
    bend(service)
    assert cli.main(["fetch", "--config", str(config_with(tmp_path, service, token_file))]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1 and "model-x.maker from the service does not load as a reference" in err
    for word in words:
        assert word in err, (word, err)
    assert not (tmp_path / "cache").exists()      # not even the folders the references would have gone into


def test_a_folder_that_names_another_reference_than_the_list_does_is_refused(service, token_file, tmp_path):
    repack(service, id="model-q.maker")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker" in message and "model-q.maker" in message
    assert left_in(tmp_path / "references") == []


def test_a_folder_in_the_way_that_is_not_a_reference_is_left_alone(service, token_file, tmp_path):
    home = tmp_path / "references" / "model-x.maker"
    home.mkdir(parents=True)
    (home / "notes.txt").write_text("mine", encoding="utf-8")
    message = refused(service.url, token_file, tmp_path / "references")
    assert str(home) in message and "--into" in message and service.asked() == ["/refs"]
    assert left_in(tmp_path / "references") == ["model-x.maker", "model-x.maker/notes.txt"]


def test_a_link_in_the_way_is_left_alone_even_when_it_points_at_a_reference(service, token_file, tmp_path):
    fetch(service.url, token_file, tmp_path / "kept")
    (tmp_path / "references").mkdir()
    (tmp_path / "references" / "model-x.maker").symlink_to(tmp_path / "kept" / "model-x.maker")
    before = snapshot(tmp_path / "kept")
    refused(service.url, token_file, tmp_path / "references")
    assert (tmp_path / "references" / "model-x.maker").is_symlink() and snapshot(tmp_path / "kept") == before


def test_a_place_that_cannot_be_written_is_explained(service, token_file, tmp_path):
    (tmp_path / "references").write_text("a file, where a folder was named", encoding="utf-8")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "OIV could not write" in message and str(tmp_path / "references") in message and "--into" in message
    assert "already there" in message and "Free some space" not in message
    assert (tmp_path / "references").read_text(encoding="utf-8") == "a file, where a folder was named"


# a fetch that fails changes nothing --------------------------------------------------------
@pytest.fixture
def locked():
    """Folders a test takes the write permission from. It is given back so that the test's files can be cleared away."""
    folders = []

    def lock(path: Path) -> Path:
        folders.append(path)
        path.chmod(0o555)
        return path

    yield lock
    for path in folders:
        path.chmod(0o755)


@pytest.mark.parametrize("first_is_new", [False, True])
def test_a_fetch_that_fails_while_folders_go_into_place_puts_back_the_ones_already_there(service, token_file, tmp_path, locked,
                                                                                         first_is_new):
    into = tmp_path / "references"
    service.add(*another(tmp_path))
    fetch(service.url, token_file, into, only=["model-y.maker"] if first_is_new else None)
    before, names = snapshot(into), left_in(into)
    service.add(make_reference(honest=2, seed=12), tmp_path / "packed" / "again")
    service.add(dataclasses.replace(another(tmp_path)[0], seed=13), tmp_path / "packed" / "again-y")
    locked(into / "model-y.maker")      # a folder that cannot be moved aside, so the second move fails after the first is done
    message = refused(service.url, token_file, into)
    assert snapshot(into) == before and left_in(into) == names
    assert "OIV could not write" in message and "Permission denied" in message and str(into / "model-y.maker") in message
    assert "Free some space" not in message and "may not write" in message and "--into" in message


def test_a_fetch_that_cannot_put_an_earlier_copy_back_keeps_it_and_says_where(service, token_file, tmp_path, locked, monkeypatch):
    into = tmp_path / "references"
    service.add(*another(tmp_path))
    fetch(service.url, token_file, into)
    before = snapshot(into / "model-x.maker")
    service.add(make_reference(honest=2, seed=12), tmp_path / "packed" / "again")
    locked(into / "model-y.maker")
    monkeypatch.setattr(fetching, "_put_back", lambda staging, into, begun: (["model-x.maker"], []))      # the way back is shut too
    message = refused(service.url, token_file, into)
    (left,) = [path for path in into.iterdir() if path.name.startswith(".")]
    assert [path.name for path in left.iterdir()] == ["kept"] and snapshot(left / "kept" / "model-x.maker") == before
    assert "model-x.maker" in message and "put the earlier copy" in message and str(left / "kept") in message
    assert "Permission denied" in message and "stayed" not in message


def test_a_fetch_that_cannot_take_a_new_folder_out_again_says_that_it_stayed(service, token_file, tmp_path, locked, monkeypatch):
    into = tmp_path / "references"
    service.add(*another(tmp_path))
    fetch(service.url, token_file, into, only=["model-y.maker"])
    locked(into / "model-y.maker")      # model-x is new and goes into place, then model-y cannot step aside
    real = Path.rename

    def stays(path, target):
        if path == into / "model-x.maker":
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
        return real(path, target)

    monkeypatch.setattr(Path, "rename", stays)
    message = refused(service.url, token_file, into)
    monkeypatch.undo()
    assert (into / "model-x.maker" / "reference.json").is_file() and "model-x.maker" in message and "stayed" in message
    assert "earlier copy" not in message and not [path for path in into.iterdir() if path.name.startswith(".")]


def test_an_interrupted_fetch_that_cannot_put_an_earlier_copy_back_says_where_it_is(service, token_file, tmp_path, monkeypatch):
    into = tmp_path / "references"
    service.add(*another(tmp_path))
    fetch(service.url, token_file, into)
    before = snapshot(into / "model-x.maker")
    service.add(make_reference(honest=2, seed=12), tmp_path / "packed" / "again")
    real, calls = fetching._swap, []

    def interrupted(*args):
        calls.append(args)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(*args)

    monkeypatch.setattr(fetching, "_swap", interrupted)
    monkeypatch.setattr(fetching, "_put_back", lambda staging, into, begun: (["model-x.maker"], []))
    message = refused(service.url, token_file, into)
    (left,) = [path for path in into.iterdir() if path.name.startswith(".")]
    assert [path.name for path in left.iterdir()] == ["kept"] and snapshot(left / "kept" / "model-x.maker") == before
    assert "interrupted" in message and "model-x.maker" in message and str(left / "kept") in message


REFUSED_AFTER_THE_LIST = {
    "a wrong hash": lambda service: setattr(service, "bend", lambda listing: listed(listing, "answers.jsonl.gz").update(sha256="0" * 64)),
    "a file that is not gzip": lambda service: service.files["model-x.maker"].update({"answers.jsonl.gz": b"not gzip"}),
    "a folder that does not load": lambda service: repack(service, kind="guess"),
    "a file the service fails on": lambda service: service.fixed.update({"/refs/model-x.maker/honest/self3_maker.jsonl.gz": (500, {}, b"")}),
}


@pytest.mark.parametrize("why", list(REFUSED_AFTER_THE_LIST))
def test_a_fetch_that_is_refused_leaves_none_of_the_folders_it_made(service, token_file, tmp_path, why):
    REFUSED_AFTER_THE_LIST[why](service)
    (tmp_path / "there").mkdir()
    refused(service.url, token_file, tmp_path / "there" / "not" / "there" / "yet")
    assert left_in(tmp_path / "there") == [] and len(service.requests) > 1
    refused(service.url, token_file, tmp_path / "there")
    assert left_in(tmp_path / "there") == [] and (tmp_path / "there").is_dir()      # a folder that was there stays


def test_an_interrupted_fetch_leaves_none_of_the_folders_it_made(service, token_file, tmp_path, monkeypatch):
    def interrupted(*args, **more):
        raise KeyboardInterrupt

    monkeypatch.setattr(fetching, "_unpack", interrupted)
    with pytest.raises(KeyboardInterrupt):
        fetch(service.url, token_file, tmp_path / "not" / "there" / "yet")
    assert not (tmp_path / "not").exists()


def test_a_list_that_is_refused_makes_no_folder_at_all(service, token_file, tmp_path):
    service.bend = lambda listing: listing.update(format="oiv-reference-service/2")
    refused(service.url, token_file, tmp_path / "not" / "there" / "yet")
    refused(service.url, tmp_path / "absent-token", tmp_path / "not" / "there" / "yet")
    assert not (tmp_path / "not").exists()


CANNOT_WRITE = {
    errno.ENOSPC: ("Free some space", True), errno.EDQUOT: ("Free some space", True),
    errno.EACCES: ("may not write", False), errno.EPERM: ("may not write", False), errno.EROFS: ("may not write", False),
    errno.EEXIST: ("already there", False), errno.ENOTDIR: ("already there", False), errno.EISDIR: ("already there", False),
    errno.ENOTEMPTY: ("already there", False), errno.EIO: ("run the command again", False), errno.ENAMETOOLONG: ("--into", False),
}


@pytest.mark.parametrize("number", list(CANNOT_WRITE))
def test_the_advice_for_a_place_that_cannot_be_written_follows_from_what_went_wrong(service, token_file, tmp_path, monkeypatch, number):
    def fails(source, target, *more):
        raise OSError(number, os.strerror(number), str(target))

    monkeypatch.setattr(fetching, "_unpack", fails)
    message = refused(service.url, token_file, tmp_path / "references")
    advice, full = CANNOT_WRITE[number]
    assert "OIV could not write under" in message and os.strerror(number) in message and advice in message and "--into" in message
    assert ("Free some space" in message) is full and not (tmp_path / "references").exists()


def test_a_folder_that_may_not_be_made_is_explained_as_a_matter_of_permission(service, token_file, tmp_path, locked):
    (tmp_path / "shut").mkdir()
    locked(tmp_path / "shut")
    message = refused(service.url, token_file, tmp_path / "shut" / "references")
    assert "may not write" in message and "Free some space" not in message and left_in(tmp_path / "shut") == []


def test_a_folder_named_from_where_the_command_runs_comes_back_as_a_full_path(service, token_file, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (fetched,) = fetch(service.url, token_file, Path("references"))
    assert fetched.path == tmp_path / "references" / "model-x.maker" and fetched.path.is_absolute()


# the entry for the config -----------------------------------------------------------------
def test_the_entry_for_a_fetched_reference_is_one_the_config_loads(service, token_file, tmp_path):
    (fetched,) = fetch(service.url, token_file, tmp_path / "references")
    text = fetching.entry(fetched)
    assert tomllib.loads(text) == {"reference": [{
        "id": "model-x.maker", "label": "Maker's service", "kind": "maker-api", "model": "model-x", "adapter": "folder",
        "path": str(tmp_path / "references" / "model-x.maker"), "same_service": ["generic:api.maker.example"]}]}
    assert text.startswith("[[reference]]\nid = ") and text.endswith("\n") and TOKEN not in text
    (tmp_path / "config.toml").write_text(text, encoding="utf-8")
    (reference,) = load_config(tmp_path / "config.toml").references
    assert pipeline.load_reference(reference).run.answers == make_reference().run.answers


def test_the_entry_keeps_quotes_backslashes_and_other_alphabets_as_they_are(token_file, tmp_path):
    label, services = 'the "maker\'s" service \\ caf\u00e9 \U00010348', ['generic:"quoted"', "router:Caf\u00e9", "back\\slash"]
    with Service() as service:
        service.add(dataclasses.replace(make_reference(), label=label, same_service=services), tmp_path / "packed")
        (fetched,) = fetch(service.url, token_file, tmp_path / 'refer"ences')
    (entry,) = tomllib.loads(fetching.entry(fetched))["reference"]
    assert (entry["label"], entry["same_service"], entry["path"]) == (label, services, str(tmp_path / 'refer"ences' / "model-x.maker"))


def test_the_entry_for_a_reference_from_weights_names_their_hash(token_file, tmp_path):
    weights = "sha256:" + "0" * 64
    own = dataclasses.replace(make_reference(), id="model-x.own-gpu", kind="own-gpu", label="the published weights",
                              weights=weights, same_service=["own-machine"])
    with Service() as service:
        service.add(own, tmp_path / "packed")
        (fetched,) = fetch(service.url, token_file, tmp_path / "references")
    (entry,) = tomllib.loads(fetching.entry(fetched))["reference"]
    assert (fetched.kind, fetched.weights, entry["kind"], entry["weights"]) == ("own-gpu", weights, "own-gpu", weights)
    assert list(entry) == ["id", "label", "kind", "model", "adapter", "path", "same_service", "weights"]


# the command ------------------------------------------------------------------------------
def config_with(tmp_path, service, token_file, more: str = "") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(f'[studio]\ncache = "{tmp_path / "cache"}"\n\n[service]\nurl = "{service.url}"\ntoken_file = "{token_file}"\n\n{more}',
                    encoding="utf-8")
    return path


def test_the_command_fetches_from_the_service_the_config_names_and_prints_an_entry_to_paste(service, token_file, tmp_path, capsys):
    config = config_with(tmp_path, service, token_file)
    assert cli.main(["fetch", "--config", str(config)]) == 0
    out, err = capsys.readouterr()
    home = tmp_path / "cache" / "references" / "model-x.maker"
    assert err == "" and TOKEN not in out and f"into {home}" in out and str(config) in out
    pasted = out[out.index("[[reference]]"):]
    assert tomllib.loads(pasted)["reference"][0]["path"] == str(home)
    config.write_text(config.read_text(encoding="utf-8") + pasted, encoding="utf-8")
    (reference,) = load_config(config).references
    assert pipeline.load_reference(reference).run.answers == make_reference().run.answers
    assert cli.main(["fetch", "--config", str(config)]) == 0
    again = capsys.readouterr().out
    assert "[[reference]]" not in again and "already" in again and f"into {home}" in again


def test_flags_take_the_place_of_the_config_and_work_without_one(service, elsewhere, token_file, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("OIV_CONFIG", raising=False)
    service.add(*another(tmp_path))
    assert cli.main(["fetch", "--url", service.url, "--token-file", str(token_file), "--only", "model-y.maker"]) == 0
    assert [p.name for p in (tmp_path / "home" / ".cache" / "oiv" / "references").iterdir()] == ["model-y.maker"]
    assert capsys.readouterr().out.count("[[reference]]") == 1
    config = config_with(tmp_path, elsewhere, tmp_path / "absent-token")
    flags = ["--url", service.url, "--token-file", str(token_file), "--into", str(tmp_path / "chosen")]
    assert cli.main(["fetch", "--config", str(config), *flags]) == 0
    assert sorted(p.name for p in (tmp_path / "chosen").iterdir()) == ["model-x.maker", "model-y.maker"]
    assert capsys.readouterr().out.count("[[reference]]") == 2 and elsewhere.requests == [] and not (tmp_path / "cache").exists()


NO_SUCH_ACCOUNT = "~no-such-account-5f2c/x"


def test_a_path_in_the_home_of_an_account_this_machine_does_not_have_is_refused_in_one_line(service, token_file, tmp_path, capsys,
                                                                                            no_connection):
    message = refused(service.url, token_file, NO_SUCH_ACCOUNT)
    assert NO_SUCH_ACCOUNT in message and "--into" in message and "no account" in message
    message = refused(service.url, NO_SUCH_ACCOUNT, tmp_path / "references")
    assert NO_SUCH_ACCOUNT in message and "--token-file" in message and "no account" in message
    for flags in (["--into", NO_SUCH_ACCOUNT, "--token-file", str(token_file)],
                  ["--into", str(tmp_path / "references"), "--token-file", NO_SUCH_ACCOUNT]):
        assert cli.main(["fetch", "--url", service.url, *flags]) == 1
        out, err = capsys.readouterr()
        assert out == "" and err.count("\n") == 1 and NO_SUCH_ACCOUNT in err
    config = tmp_path / "config.toml"      # and the same from a config
    config.write_text(f'[studio]\ncache = "{tmp_path / "cache"}"\n\n[service]\nurl = "{service.url}"\ntoken_file = "{NO_SUCH_ACCOUNT}"\n',
                      encoding="utf-8")
    assert cli.main(["fetch", "--config", str(config)]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1 and NO_SUCH_ACCOUNT in err
    assert service.requests == [] and not Path(NO_SUCH_ACCOUNT).parent.exists() and not (tmp_path / "cache").exists()


# a label with accents, a curly quote, a character beyond the first 65,536, and the two characters TOML itself escapes
HARD_TO_SHOW = "Fournisseur d\u2019\u00e9t\u00e9 \U0001f600 \"dit\" a\\b"


def on_a_screen(monkeypatch, encoding: str, words: list[str]) -> tuple[int, str]:
    """Runs the command with a screen that takes one encoding and nothing else, and gives the exit code and what was shown."""
    screen = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict")
    monkeypatch.setattr(sys, "stdout", screen)
    try:
        code = cli.main(words)
    finally:
        monkeypatch.undo()
    screen.flush()
    return code, screen.buffer.getvalue().decode(encoding)


@pytest.mark.parametrize("encoding", ["ascii", "latin-1", "cp1252", "utf-8"])
def test_the_entry_is_printed_whole_on_a_screen_that_cannot_show_all_of_it(service, token_file, tmp_path, monkeypatch, encoding):
    repack(service, label=HARD_TO_SHOW, same_service=["generic:api.\u00e9t\u00e9.example"])
    config, into = config_with(tmp_path, service, token_file), tmp_path / "r\u00e9f\u00e9rences \u2603"
    code, out = on_a_screen(monkeypatch, encoding, ["fetch", "--config", str(config), "--into", str(into)])
    assert code == 0 and "Fetched model-x.maker, 5 files and" in out and (encoding == "utf-8") is ("\u2603" in out)
    pasted = out[out.index("[[reference]]"):]
    assert tomllib.loads(pasted)["reference"][0]["label"] == folder.load(into / "model-x.maker").label == HARD_TO_SHOW
    assert tomllib.loads(pasted)["reference"][0]["path"] == str(into / "model-x.maker")
    config.write_text(config.read_text(encoding="utf-8") + pasted, encoding="utf-8")      # the config takes the entry as it was printed
    (reference,) = load_config(config).references
    assert (reference.label, reference.same_service) == (HARD_TO_SHOW, ["generic:api.\u00e9t\u00e9.example"])
    assert pipeline.Workspace.open(config).references[0].label == HARD_TO_SHOW


def test_every_other_line_is_printed_too_on_a_screen_that_cannot_show_all_of_it(service, token_file, tmp_path, monkeypatch, capsys):
    config = pasted_after_a_first_fetch(tmp_path, service, token_file, capsys, BARE + 'kind = "maker-api"\n')
    serve(service, tmp_path, model="mod\u00e8le-z", reasoning=True)
    code, out = on_a_screen(monkeypatch, "ascii", ["fetch", "--config", str(config)])
    assert code == 0 and "reasoning on" in out and 'the folder now gives "mod\\u00e8le-z"' in out
    assert tomllib.loads(out[out.index("[[reference]]"):])["reference"][0]["model"] == "mod\u00e8le-z"


def test_a_fetch_that_fails_prints_its_one_line_and_exits_with_1(service, tmp_path, capsys):
    wrong = tmp_path / "wrong-token"
    wrong.write_text("another-made-up-token\n", encoding="utf-8")
    wrong.chmod(0o600)      # a file others can read gets a line of its own, which has its own tests
    assert cli.main(["fetch", "--config", str(config_with(tmp_path, service, wrong))]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1 and "401" in err and "another-made-up-token" not in err
    assert left_in(tmp_path / "cache" / "references") == []


# what the command says about the config --------------------------------------------------
BARE = '[[reference]]\nid = "model-x.maker"\nmodel = "Vendor/Model-X"\npath = "{path}"\n'
OWN = {"kind": "own-gpu", "weights": "sha256:" + "0" * 64}


def pasted_after_a_first_fetch(tmp_path, service, token_file, capsys, entry: str | None = None) -> Path:
    """A config that names the service and holds an entry for the folder a first fetch wrote, the printed one or one given."""
    config = config_with(tmp_path, service, token_file)
    assert cli.main(["fetch", "--config", str(config)]) == 0
    out = capsys.readouterr().out
    pasted = out[out.index("[[reference]]"):] if entry is None else entry.format(path=tmp_path / "cache" / "references" / "model-x.maker")
    config.write_text(config.read_text(encoding="utf-8") + pasted, encoding="utf-8")
    return config


def serve(service, tmp_path, **changes) -> None:
    """The service hands out the same id from now on, with something about the reference changed."""
    service.add(dataclasses.replace(make_reference(), **changes), tmp_path / "packed" / f"served-{len(service.requests)}")


@pytest.mark.parametrize("first, then, setting", [
    ({}, {"model": "model-z"}, "model"),
    ({}, OWN, "kind"),
    (OWN, {**OWN, "weights": "sha256:" + "1" * 64}, "weights"),
])
def test_a_later_fetch_that_changes_what_the_answers_are_says_the_entry_must_be_replaced(service, token_file, tmp_path, capsys,
                                                                                        first, then, setting):
    serve(service, tmp_path, **first)
    config = pasted_after_a_first_fetch(tmp_path, service, token_file, capsys)
    serve(service, tmp_path, **then)
    assert cli.main(["fetch", "--config", str(config)]) == 0
    out, err = capsys.readouterr()
    assert err == "" and "needs no change" not in out and "would refuse the config" in out and "in place of it" in out
    assert f"gives {setting} as" in out and str(config) in out
    printed = out[out.index("[[reference]]"):]
    assert tomllib.loads(printed)["reference"][0][setting] == then[setting]
    with pytest.raises(ConfigError, match=setting):      # the replay the sentence warns of
        pipeline.Workspace.open(config)
    text = config.read_text(encoding="utf-8")
    config.write_text(text[:text.index("[[reference]]")] + printed, encoding="utf-8")
    (reference,) = pipeline.Workspace.open(config).references
    assert getattr(reference, setting) == then[setting]


@pytest.mark.parametrize("then, setting", [
    ({"label": "The maker, renamed"}, "label"), ({"same_service": ["generic:api.other.example"]}, "same_service"),
])
def test_a_later_fetch_that_changes_what_the_config_may_keep_says_so_and_shows_the_entry_of_the_folder(service, token_file, tmp_path,
                                                                                                     capsys, then, setting):
    config = pasted_after_a_first_fetch(tmp_path, service, token_file, capsys)
    serve(service, tmp_path, **then)
    assert cli.main(["fetch", "--config", str(config)]) == 0
    out, err = capsys.readouterr()
    assert err == "" and "needs no change" not in out and "refuse" not in out
    assert f"another {setting} than" in out and "keeps its own" in out and str(config) in out
    assert tomllib.loads(out[out.index("[[reference]]"):])["reference"][0][setting] == then[setting]
    (reference,) = pipeline.Workspace.open(config).references      # the config's own value is the one in use
    kept = {"label": "Maker's service", "same_service": ("generic:api.maker.example",)}
    assert getattr(reference, setting) == kept[setting]


@pytest.mark.parametrize("entry, then", [
    (None, {}), (None, {"seed": 99, "source": {"answers": 1}}),
    (BARE, {"label": "The maker, renamed", "same_service": ["generic:api.other.example"]}),
    (BARE + 'kind = "maker-api"\n', {"model": "MODEL-X"}),
])
def test_a_later_fetch_needs_no_change_when_nothing_the_entry_states_has_changed(service, token_file, tmp_path, capsys, entry, then):
    config = pasted_after_a_first_fetch(tmp_path, service, token_file, capsys, entry)
    serve(service, tmp_path, **then)
    assert cli.main(["fetch", "--config", str(config)]) == 0
    out, err = capsys.readouterr()
    assert err == "" and "needs no change" in out and "[[reference]]" not in out
    assert len(pipeline.Workspace.open(config).references) == 1


def test_a_later_fetch_says_when_the_reasoning_mode_of_a_reference_changed(service, token_file, tmp_path, capsys):
    config = pasted_after_a_first_fetch(tmp_path, service, token_file, capsys)
    assert cli.main(["fetch", "--config", str(config)]) == 0
    assert "reasoning" not in capsys.readouterr().out
    serve(service, tmp_path, reasoning=True)
    assert cli.main(["fetch", "--config", str(config)]) == 0
    out = capsys.readouterr().out
    (line,) = [line for line in out.splitlines() if "reasoning" in line]
    assert "model-x.maker" in line and "reasoning off" in line and "reasoning on" in line and "paired" in line
    assert "needs no change" in out


def test_a_fetched_reference_names_its_reasoning_mode_and_that_of_the_copy_it_replaced(service, token_file, tmp_path):
    (first,) = fetch(service.url, token_file, tmp_path / "references")
    assert (first.reasoning, first.reasoning_before) == (False, None)
    serve(service, tmp_path, reasoning=True)
    (second,) = fetch(service.url, token_file, tmp_path / "references")
    assert (second.reasoning, second.reasoning_before) == (True, False)
    (third,) = fetch(service.url, token_file, tmp_path / "references")
    assert (third.reasoning, third.reasoning_before) == (True, True)


# what a killed fetch left behind, and who may read what a fetch makes -----------------------
def aged(path: Path, seconds: float) -> Path:
    """Gives a file or folder the look of one that was last written to so many seconds ago."""
    then = time.time() - seconds
    os.utime(path, (then, then))
    return path


def leftover(into: Path, name: str, age: float) -> Path:
    """A staging folder as a fetch that was killed while it downloaded leaves it."""
    staging = into / name
    (staging / "new" / "model-x.maker").mkdir(parents=True)
    (staging / "new" / "model-x.maker" / "answers.jsonl").write_text("half of a file", encoding="utf-8")
    (staging / "served").write_text("half of a download", encoding="utf-8")
    return aged(staging, age)


def test_what_a_killed_fetch_left_behind_is_removed_by_a_later_fetch_once_it_is_older_than_a_fetch_can_be(service, token_file, tmp_path):
    into = tmp_path / "references"
    into.mkdir()
    old, young = leftover(into, ".fetching-old1", fetching.FETCH_LIMIT + 60), leftover(into, ".fetching-yng1", fetching.FETCH_LIMIT - 60)
    elsewhere = leftover(tmp_path, "kept-elsewhere", fetching.FETCH_LIMIT + 60)
    (into / ".fetching-link").symlink_to(elsewhere, target_is_directory=True)
    (into / ".fetching-file").write_text("a file with such a name", encoding="utf-8")
    aged(into / ".fetching-file", fetching.FETCH_LIMIT + 60)
    before = left_in(into)
    refused(service.url, tmp_path / "no-token-here", into)      # a fetch that is refused before it writes removes nothing
    assert left_in(into) == before
    fetch(service.url, token_file, into)
    assert not old.exists() and young.is_dir() and (young / "served").is_file()      # the young one may be a fetch still running
    assert (into / ".fetching-link").is_symlink() and (elsewhere / "served").is_file() and (into / ".fetching-file").is_file()
    assert (into / "model-x.maker" / "reference.json").is_file()


def test_a_fetch_keeps_its_staging_folder_looking_new_while_it_works(service, token_file, tmp_path, monkeypatch):
    into, real, seen = tmp_path / "references", fetching._unpack, []

    def looked_at(source, *more):
        staging = Path(source).parent
        seen.append(time.time() - staging.stat().st_mtime)
        aged(staging, fetching.FETCH_LIMIT + 60)      # as if this one file had taken longer than a whole fetch may
        return real(source, *more)

    monkeypatch.setattr(fetching, "_unpack", looked_at)
    real_swap, at_the_swap = fetching._swap, []

    def swapped(staging, *more):
        at_the_swap.append(time.time() - Path(staging).stat().st_mtime)
        return real_swap(staging, *more)

    monkeypatch.setattr(fetching, "_swap", swapped)
    fetch(service.url, token_file, into)
    assert len(seen) == 4 and max(seen) < 5 and at_the_swap and max(at_the_swap) < 5


@pytest.mark.parametrize("home_is", ["missing", "the new copy"])
def test_an_earlier_copy_that_a_killed_fetch_had_moved_aside_is_not_lost(service, token_file, tmp_path, home_is):
    into = tmp_path / "references"
    service.add(*another(tmp_path))
    fetch(service.url, token_file, into, only=["model-x.maker"])
    earlier = snapshot(into / "model-x.maker")
    staging = into / ".fetching-kld1"
    (staging / "old").mkdir(parents=True)
    (into / "model-x.maker").rename(staging / "old" / "model-x.maker")      # the first of the two moves, and then the fetch is killed
    if home_is == "the new copy":      # or it is killed after the second move, before it has cleared up
        service.add(make_reference(honest=2, seed=12), tmp_path / "packed" / "again")
        fetch(service.url, token_file, into, only=["model-x.maker"])
        newer = snapshot(into / "model-x.maker")
    aged(staging, fetching.FETCH_LIMIT + 60)
    fetch(service.url, token_file, into, only=["model-y.maker"])
    assert not staging.exists() and snapshot(into / "model-x.maker") == (earlier if home_is == "missing" else newer)
    assert sorted(path.name for path in into.iterdir()) == ["model-x.maker", "model-y.maker"]


def test_copies_that_a_fetch_said_it_kept_are_never_removed_by_a_later_fetch(service, token_file, tmp_path):
    into = tmp_path / "references"
    fetch(service.url, token_file, into)
    staging = into / ".fetching-kpt1"
    (staging / "kept").mkdir(parents=True)
    shutil.copytree(into / "model-x.maker", staging / "kept" / "model-x.maker")
    kept = snapshot(staging / "kept" / "model-x.maker")
    aged(staging, fetching.FETCH_LIMIT + 60)
    fetch(service.url, token_file, into)
    assert snapshot(staging / "kept" / "model-x.maker") == kept
    shutil.rmtree(staging / "kept" / "model-x.maker")      # moved back by hand, or thrown away
    aged(staging, fetching.FETCH_LIMIT + 60)
    fetch(service.url, token_file, into)
    assert not staging.exists()


def mode(path: Path) -> str:
    return oct(path.stat().st_mode & 0o777)


@pytest.mark.skipif(os.name != "posix", reason="modes of this kind are kept on POSIX systems")
def test_every_folder_a_fetch_makes_is_for_this_account_alone(service, token_file, tmp_path, capsys):
    into = tmp_path / "a" / "b" / "references"
    (fetched,) = fetch(service.url, token_file, into)
    made = [tmp_path / "a", tmp_path / "a" / "b", into, fetched.path, fetched.path / "honest"]
    assert [mode(path) for path in made] == ["0o700"] * 5
    service.add(make_reference(honest=2, seed=12), tmp_path / "packed" / "again")      # and the folder that replaces an earlier copy
    (fetched,) = fetch(service.url, token_file, into)
    assert [mode(path) for path in (fetched.path, fetched.path / "honest")] == ["0o700"] * 2
    # the default folder, with the cache folder above it where the fetch is the first to need it
    assert cli.main(["fetch", "--config", str(config_with(tmp_path, service, token_file))]) == 0
    cache = tmp_path / "cache"
    assert [mode(path) for path in (cache, cache / "references", cache / "references" / "model-x.maker")] == ["0o700"] * 3


@pytest.mark.skipif(os.name != "posix", reason="modes of this kind are kept on POSIX systems")
@pytest.mark.parametrize("open_to", [0o644, 0o640, 0o604, 0o444, 0o666])
def test_a_token_file_that_others_can_read_gets_one_line_of_warning_and_the_fetch_goes_on(service, token_file, tmp_path, capsys, open_to):
    token_file.chmod(open_to)
    assert cli.main(["fetch", "--url", service.url, "--token-file", str(token_file), "--into", str(tmp_path / "references")]) == 0
    out, err = capsys.readouterr()
    assert "Fetched model-x.maker" in out and err.count("\n") == 1 and TOKEN not in err
    assert str(token_file) in err and f"chmod 600 {token_file}" in err and "other accounts" in err
    assert mode(token_file) == oct(open_to)      # the command says how, and changes nothing itself


@pytest.mark.skipif(os.name != "posix", reason="modes of this kind are kept on POSIX systems")
@pytest.mark.parametrize("kept_to", [0o600, 0o400, 0o620, 0o700])
def test_a_token_file_that_only_this_account_can_read_gets_no_warning(service, token_file, tmp_path, capsys, kept_to):
    token_file.chmod(kept_to)
    assert cli.main(["fetch", "--url", service.url, "--token-file", str(token_file), "--into", str(tmp_path / "references")]) == 0
    assert capsys.readouterr().err == ""


@pytest.mark.skipif(os.name != "posix", reason="modes of this kind are kept on POSIX systems")
def test_the_warning_about_a_token_file_gives_a_command_that_works_for_any_path_and_comes_before_a_refusal(service, tmp_path, capsys):
    path = tmp_path / "my secrets" / "the token"
    path.parent.mkdir()
    path.write_text("another-token-11\n", encoding="utf-8")
    path.chmod(0o644)
    assert cli.main(["fetch", "--url", service.url, "--token-file", str(path), "--into", str(tmp_path / "references")]) == 1
    warning, refusal = capsys.readouterr().err.splitlines()
    assert f"chmod 600 '{path}'" in warning and "401" in refusal and "another-token" not in warning + refusal
    link = tmp_path / "link-to-the-token"      # a link is as open as the file it leads to
    link.symlink_to(path)
    path.chmod(0o600)
    assert cli.main(["fetch", "--url", service.url, "--token-file", str(link), "--into", str(tmp_path / "references")]) == 1
    assert capsys.readouterr().err.count("\n") == 1


@pytest.mark.skipif(os.name != "posix", reason="modes of this kind are kept on POSIX systems")
@pytest.mark.parametrize("named", ["a folder", "nothing typed", "a missing file"])
def test_a_token_file_that_is_no_file_gets_its_refusal_and_no_advice_to_change_a_mode(service, tmp_path, capsys, monkeypatch, named):
    # a folder is open to other accounts as a rule, and chmod 600 on it would lock its owner out of it
    folder = tmp_path / "open folder"
    folder.mkdir(mode=0o755)
    monkeypatch.chdir(folder)
    path = {"a folder": str(folder), "nothing typed": "", "a missing file": str(folder / "absent")}[named]
    assert cli.main(["fetch", "--url", service.url, "--token-file", path, "--into", str(tmp_path / "references")]) in (1, 2)
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "chmod" not in err and "other accounts" not in err and service.requests == []
    assert mode(folder) == "0o755"


# the token stays out of everything the command says ---------------------------------------
def renamed(listing, like: str, path: str) -> None:
    listed(listing, like)["path"] = path


# what a service did with the token it was sent, in a reviewer's run and in a few more places
SENT_BACK = {
    "in a redirect": lambda service: service.fixed.update({"/refs": (302, {"Location": f"/login?bearer={TOKEN}"}, b"")}),
    "in a redirect that is cut short": lambda service: service.fixed.update({"/refs": (302, {"Location": "/" + "x" * 108 + TOKEN}, b"")}),
    "in a redirect that is cut after four characters": lambda service: service.fixed.update(
        {"/refs": (302, {"Location": "/" + "x" * 115 + TOKEN}, b"")}),
    "as the format": lambda service: setattr(service, "bend", lambda listing: listing.update(format=TOKEN)),
    "inside the format": lambda service: setattr(service, "bend", lambda listing: listing.update(format={"is": [TOKEN]})),
    "as an id": lambda service: setattr(service, "bend", lambda listing: listing["references"][0].update(id=TOKEN)),
    "inside an id": lambda service: setattr(service, "bend", lambda listing: listing["references"][0].update(id="x." + TOKEN)),
    "as an id that is no plain name": lambda service: setattr(service, "bend", lambda listing: listing["references"][0].update(id=f"a b {TOKEN}")),
    "as the name of a file": lambda service: setattr(
        service, "bend", lambda listing: renamed(listing, "honest/self1_maker.jsonl.gz", f"honest/{TOKEN}.jsonl.gz")),
    "as the name of a file that is no plain name": lambda service: setattr(
        service, "bend", lambda listing: renamed(listing, "honest/self1_maker.jsonl.gz", f"../{TOKEN}")),
    "as a label": lambda service: repack(service, label=f"Maker {TOKEN}"),
    "as the model": lambda service: repack(service, model=TOKEN),
    "in same_service": lambda service: repack(service, same_service=[f"generic:{TOKEN}"]),
    "in a value of reference.json that does not load": lambda service: repack(service, label=[TOKEN]),
    "in a value of reference.json that is cut short": lambda service: repack(service, label=["x" * 45 + TOKEN]),
    "in a response line that does not load": lambda service: rewrite_answers(service, lambda row: {**row, "q": [TOKEN]}),
}
ASKED_ONLY_FOR_THE_LIST = ("as an id", "inside an id", "as an id that is no plain name", "as the name of a file",
                           "as the name of a file that is no plain name")
# where the token is a whole name that would have been taken, the refusal says so and shows nothing of the name
SAID_IN_WORDS = ("as an id", "inside an id", "as the name of a file", "as a label", "as the model", "in same_service")


@pytest.mark.parametrize("where", list(SENT_BACK))
def test_a_token_the_service_sends_back_is_never_shown(service, token_file, tmp_path, capsys, where):
    SENT_BACK[where](service)
    into = tmp_path / "references"
    message = refused(service.url, token_file, into)
    instead = "has the token OIV sent" if where in SAID_IN_WORDS else "[token]"
    assert TOKEN[:4] + "-" not in message and instead in message and not into.exists()
    if where in ASKED_ONLY_FOR_THE_LIST:      # a name that holds the token is never put into a request either
        assert service.asked() == ["/refs"]
    assert cli.main(["fetch", "--url", service.url, "--token-file", str(token_file), "--into", str(into)]) == 1
    out, err = capsys.readouterr()
    assert out == "" and TOKEN[:4] + "-" not in err and instead in err and err.count("\n") == 1 and not into.exists()


def test_a_token_in_a_first_line_that_is_not_http_is_never_shown(token_file, tmp_path):
    with Raw(lambda connection, raw: connection.sendall(f"ERROR unknown credential {TOKEN}\r\n\r\n".encode())) as raw:
        message = refused(raw.url, token_file, tmp_path / "references")
    assert "unknown credential" in message and "[token]" in message


def test_a_token_with_a_quote_and_a_backslash_in_it_is_never_shown_either(service, tmp_path):
    token = 'made"up\\token-77'
    path = tmp_path / "special-token"
    path.write_text(token, encoding="utf-8")
    path.chmod(0o600)
    service.token = token
    fetch(service.url, path, tmp_path / "first")      # the token is one the service takes
    service.bend = lambda listing: listing.update(format=[token])      # shown as JSON, which writes both characters another way
    with pytest.raises(FetchError) as caught:
        fetch(service.url, path, tmp_path / "references")
    assert "token-77" not in str(caught.value) and "made" not in str(caught.value) and "[token]" in str(caught.value)
    with Raw(lambda connection, raw: connection.sendall(f"ERROR unknown credential {token}\r\n\r\n".encode())) as raw:
        with pytest.raises(FetchError) as caught:      # shown as Python writes a line, which doubles the backslash
            fetch(raw.url, path, tmp_path / "references")
    assert "token-77" not in str(caught.value) and "made" not in str(caught.value) and "[token]" in str(caught.value)


# a token with characters that an address writes another way, as a service can send it back in a redirect
IN_AN_ADDRESS = {
    "with every such character coded": lambda token: urllib.parse.quote(token, safe=""),
    "with the slash kept": lambda token: urllib.parse.quote(token),
    "with small letters in the codes": lambda token: re.sub("%[0-9A-F]{2}", lambda code: code.group().lower(),
                                                            urllib.parse.quote(token, safe="")),
}


@pytest.mark.parametrize("written", IN_AN_ADDRESS.values(), ids=IN_AN_ADDRESS.keys())
@pytest.mark.parametrize("room", [0, 100, 106], ids=["whole", "cut inside it", "cut after five characters"])
def test_a_token_that_comes_back_the_way_an_address_writes_it_is_never_shown(service, tmp_path, written, room):
    token = "made+up/token=77=="
    path = tmp_path / "special-token"
    path.write_text(token, encoding="utf-8")
    path.chmod(0o600)
    service.token = token
    fetch(service.url, path, tmp_path / "first")      # the token is one the service takes
    service.fixed["/refs"] = (302, {"Location": "/" + "x" * room + "?bearer=" + written(token)}, b"")
    with pytest.raises(FetchError) as caught:
        fetch(service.url, path, tmp_path / "references")
    message = str(caught.value)
    assert "redirect (302)" in message and "bearer=[token]" in message
    shown = message.split(" to /", 1)[1].split(" This program", 1)[0]      # the address of the redirect, as the refusal shows it
    assert not any(part in shown.replace("[token]", "") for part in ("made", "up", "token", "77", "%"))


def test_text_is_shown_with_a_token_taken_out_in_each_way_it_can_be_written():
    token = 'made"up\\token-77'
    for written in (token, json.dumps(token)[1:-1], repr(token)[1:-1]):
        assert fetching.without_token(token, f"responded with {written}.") == "responded with [token]."
        assert fetching.without_token(token, f"responded with {written[:9]}...") == "responded with [token]..."
    assert fetching.without_token(token, "a made thing, made...") == "a made thing, [token]..."
    assert fetching.without_token(token, "a mad thing, mad...") == "a mad thing, mad..."      # three characters are let through


STRAY = {
    "a token after a flag that does not exist": ["--token", "typed-secret-77"],
    "a token joined to a flag that does not exist": ["--token=typed-secret-77"],
    "a token after a flag cut short": ["--token-fil", "typed-secret-77"],
    "a word after a flag spelled wrong": ["--ony", "typed-secret-77"],
    "a word joined to a flag spelled wrong": ["--ony=typed-secret-77"],
    "a word on its own": ["typed-secret-77"],
}


@pytest.mark.parametrize("what", list(STRAY))
def test_a_word_the_fetch_command_does_not_know_is_refused_and_never_repeated(service, token_file, tmp_path, capsys, what):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["fetch", "--url", service.url, "--token-file", str(token_file), "--into", str(tmp_path / "references"), *STRAY[what]])
    out, err = capsys.readouterr()
    assert stopped.value.code == 2 and out == "" and "typed-secret" not in err and service.requests == []
    assert not (tmp_path / "references").exists()
    if "token" in what:
        assert "no --token flag" in err and "--token-file" in err and "file" in err.split("error")[1]
    else:
        assert ("--ony" in err) is ("flag" in what) and "does not repeat" in err


# the rest of the program ------------------------------------------------------------------
def test_two_modules_of_the_program_open_a_connection_and_no_other_does():
    source = Path(fetching.__file__).parent
    found = {path.relative_to(source).as_posix() for path in source.rglob("*.py")
             if [line for line in repo_rules.network_imports(path) if not line.endswith("imports urllib.parse")]}
    assert found == {"fetch.py", "wire.py"}


# where the client goes --------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "http://service.example/references", "http://127.0.0.1.service.example/references",
    "http://127.0.0.1@service.example/references", "https://name:word@service.example/references",
    "https://service.example/references?page=2", "https://service.example/references#top",
    "ftp://127.0.0.1/references", "file:///path/to/references", "service.example/references",
    "https:///references", "https://[::1/references", "https://service.example:port/references", "",
])
def test_an_address_the_client_will_not_use_is_refused_before_any_connection(url, token_file, tmp_path, no_connection):
    message = refused(url, token_file, tmp_path / "references")
    assert "https://" in message and "127.0.0.1" in message and "localhost" in message
    assert not url or url not in message


@pytest.mark.parametrize("url", ["https://s\u00e9rvice.example/references", "https://service.example/r\u00e9f\u00e9rences",
                                 "https://service.example/a b", "https://service.example/references\n", "https://service.example/\x7f"])
def test_an_address_with_a_character_that_is_not_visible_ascii_is_refused_and_told_so(url, token_file, tmp_path, no_connection):
    message = refused(url, token_file, tmp_path / "references")
    assert "visible ASCII" in message and url not in message


def test_an_https_address_is_reached_with_the_certificate_verified(token_file, tmp_path, monkeypatch):
    seen = {}

    class Recorder:
        def __init__(self, host, port=None, **settings):
            seen.update(host=host, port=port, **settings)

        def request(self, method, path, headers):
            seen.update(method=method, path=path)
            raise OSError("stopped by the test")

        def close(self):
            pass

    monkeypatch.setattr(fetching.http.client, "HTTPSConnection", Recorder)
    message = refused("https://service.example:8443/references/", token_file, tmp_path / "references")
    assert (seen["host"], seen["port"], seen["method"], seen["path"]) == ("service.example", 8443, "GET", "/references/")
    assert seen["context"].verify_mode is ssl.CERT_REQUIRED and seen["context"].check_hostname is True
    assert "could not reach" in message and "https://service.example:8443/references/ " in message


def test_a_certificate_this_machine_does_not_trust_is_explained(token_file, tmp_path, monkeypatch):
    class Untrusted:
        def __init__(self, host, port=None, **settings):
            pass

        def request(self, method, path, headers):
            raise ssl.SSLCertVerificationError(1, "certificate verify failed: unable to get local issuer certificate")

        def close(self):
            pass

    monkeypatch.setattr(fetching.http.client, "HTTPSConnection", Untrusted)
    message = refused("https://service.example/references", token_file, tmp_path / "references")
    assert "certificate this machine trusts" in message and "unable to get local issuer certificate" in message
    assert "SSL_CERT_FILE" in message and "https://service.example/references" in message


# what OpenSSL finds wrong with a certificate, by its number and in its words, and the advice that fits
CERTIFICATES = {
    20: ("unable to get local issuer certificate", "SSL_CERT_FILE"),
    19: ("self-signed certificate in certificate chain", "SSL_CERT_FILE"),
    62: ("Hostname mismatch, certificate is not valid for 'service.example'.", "another name"),
    64: ("IP address mismatch, certificate is not valid for '192.0.2.7'.", "another name"),
    10: ("certificate has expired", "clock"),
    9: ("certificate is not yet valid", "clock"),
    18: ("self-signed certificate", "no authority"),
}


@pytest.mark.parametrize("code", list(CERTIFICATES))
def test_the_advice_for_a_certificate_follows_from_what_is_wrong_with_it(code, token_file, tmp_path, monkeypatch):
    words, advice = CERTIFICATES[code]

    class Untrusted:
        def __init__(self, host, port=None, **settings):
            pass

        def request(self, method, path, headers):
            error = ssl.SSLCertVerificationError(1, f"[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: {words} (_ssl.c:1028)")
            error.verify_code, error.verify_message = code, words
            raise error

        def close(self):
            pass

    monkeypatch.setattr(fetching.http.client, "HTTPSConnection", Untrusted)
    message = refused("https://service.example/references", token_file, tmp_path / "references")
    assert "certificate this machine trusts" in message and words in message and advice in message
    assert ("SSL_CERT_FILE" in message) is (advice == "SSL_CERT_FILE")      # a set of CA certificates mends only what it can mend


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_from_the_list_is_not_followed(service, elsewhere, token_file, tmp_path, status):
    service.fixed["/refs"] = (status, {"Location": elsewhere.url}, b"")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "redirect" in message and str(status) in message and elsewhere.url in message
    assert elsewhere.requests == [] and service.asked() == ["/refs"]


def test_a_redirect_from_a_file_is_not_followed(service, elsewhere, token_file, tmp_path):
    elsewhere.files = service.files
    service.fixed["/refs/model-x.maker/answers.jsonl.gz"] = (307, {"Location": elsewhere.url + "/model-x.maker/answers.jsonl.gz"}, b"")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "redirect" in message and elsewhere.requests == [] and left_in(tmp_path / "references") == []


def test_a_proxy_named_in_the_environment_is_not_used(service, elsewhere, token_file, tmp_path, monkeypatch):
    for name in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, elsewhere.url)
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    fetch(service.url, token_file, tmp_path / "references")
    assert elsewhere.requests == [] and len(service.requests) == 6


def test_a_service_that_cannot_be_reached_is_explained(token_file, tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    message = refused(f"http://127.0.0.1:{port}/refs", token_file, tmp_path / "references")
    assert "could not reach" in message and f"http://127.0.0.1:{port}/refs" in message
    assert left_in(tmp_path / "references") == []


@pytest.mark.parametrize("host", ["service..example", "x" * 64 + ".example"])
def test_a_host_name_that_cannot_be_looked_up_is_explained(host, token_file, tmp_path):
    message = refused(f"https://{host}/references", token_file, tmp_path / "references")
    assert "could not reach" in message and "the lookup of its host name failed" in message and left_in(tmp_path / "references") == []


def test_a_service_that_goes_silent_is_given_up_on(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "TIMEOUT", 0.05)
    service.wait = 0.4
    assert "could not reach" in refused(service.url, token_file, tmp_path / "references")


def test_the_time_limits_are_the_ones_the_spec_states():
    assert (fetching.TIMEOUT, fetching.REQUEST_LIMIT, fetching.FETCH_LIMIT) == (30, 120, 900)


# four answers a reviewer held a fetch open with for as long as the service liked, each piece arriving inside the wait for one read
HANGS = {
    "interim responses with no end": (b"", b"HTTP/1.1 100 Continue\r\n\r\n"),
    "a body that comes one byte at a time": (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 1000000\r\n\r\n", b" "),
    "header bytes that come one at a time": (b"HTTP/1.1 200 OK\r\n", b"X"),
    "trailer lines with no end": (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n", b"X-T: 1\r\n"),
}


@pytest.mark.parametrize("hang", list(HANGS))
def test_a_service_that_keeps_one_request_open_is_given_up_on_at_the_limit_for_one_request(hang, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "REQUEST_LIMIT", 0.4, raising=False)
    with Raw(lambda connection, raw: raw.drip(connection, *HANGS[hang])) as raw:
        started = time.monotonic()
        message = refused(raw.url, token_file, tmp_path / "references")
        took = time.monotonic() - started
    assert 0.4 <= took < 1.5, took
    assert "0.4 s" in message and "one request" in message and raw.url in message and len(raw.requests) == 1
    assert not (tmp_path / "references").exists()


# the same kinds of answer, each one ending with its connection, which is when http.client lets go of the socket before the body
CLOSING_HANGS = {
    "a body one byte at a time after Connection: close": (b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 1000000\r\n\r\n", b" "),
    "a body one byte at a time over HTTP/1.0": (b"HTTP/1.0 200 OK\r\nContent-Length: 1000000\r\n\r\n", b" "),
    "a body of no stated length one byte at a time": (b"HTTP/1.1 200 OK\r\n\r\n", b" "),
    "trailer lines with no end after Connection: close":
        (b"HTTP/1.1 200 OK\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n", b"X-T: 1\r\n"),
    "trailer lines with no end over HTTP/1.0": (b"HTTP/1.0 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n", b"X-T: 1\r\n"),
    "a chunk size one digit at a time after Connection: close":
        (b"HTTP/1.1 200 OK\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n", b"1"),
}


@pytest.mark.parametrize("hang", list(CLOSING_HANGS))
def test_an_answer_that_ends_with_its_connection_is_given_up_on_at_the_limit_for_one_request_too(hang, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "REQUEST_LIMIT", 0.4, raising=False)
    with Raw(lambda connection, raw: raw.drip(connection, *CLOSING_HANGS[hang])) as raw:
        started = time.monotonic()
        message = refused(raw.url, token_file, tmp_path / "references")
        took = time.monotonic() - started
    assert 0.4 <= took < 1.5, took
    assert "0.4 s" in message and "one request" in message and raw.url in message and len(raw.requests) == 1
    assert not (tmp_path / "references").exists()


@pytest.mark.parametrize("hang", ["a body that comes one byte at a time", "a body one byte at a time after Connection: close"])
def test_a_body_in_small_pieces_is_given_up_on_at_the_limit_even_where_shutting_a_socket_down_ends_no_read(hang, token_file, tmp_path,
                                                                                                         monkeypatch):
    monkeypatch.setattr(fetching, "REQUEST_LIMIT", 0.4, raising=False)
    monkeypatch.setattr(fetching.socket.socket, "shutdown", lambda *_: None)      # as on a system where it wakes no waiting read
    with Raw(lambda connection, raw: raw.drip(connection, *{**HANGS, **CLOSING_HANGS}[hang])) as raw:
        started = time.monotonic()
        message = refused(raw.url, token_file, tmp_path / "references")
        took = time.monotonic() - started
    assert 0.4 <= took < 1.5, took
    assert "0.4 s" in message and "one request" in message


def test_a_service_that_keeps_the_start_of_a_secure_connection_open_is_given_up_on_at_the_limit_for_one_request(token_file, tmp_path,
                                                                                                             monkeypatch):
    monkeypatch.setattr(fetching, "REQUEST_LIMIT", 0.4, raising=False)
    # the start of a TLS record that states 16,384 bytes, which then come one at a time
    with Raw(lambda connection, raw: raw.drip(connection, b"\x16\x03\x03\x40\x00", b"\x00")) as raw:
        url = raw.url.replace("http://", "https://")
        started = time.monotonic()
        message = refused(url, token_file, tmp_path / "references")
        took = time.monotonic() - started
    assert 0.4 <= took < 1.5, took
    assert "0.4 s" in message and "one request" in message and url in message and len(raw.requests) == 1


def test_a_request_that_is_still_connecting_when_its_time_is_up_is_ended_as_soon_as_it_has_a_connection(token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "REQUEST_LIMIT", 0.2, raising=False)
    real = fetching.http.client.HTTPConnection.connect

    def slow(connection):
        time.sleep(0.4)      # as a host with addresses that do not answer would have it
        real(connection)

    monkeypatch.setattr(fetching.http.client.HTTPConnection, "connect", slow)
    with Raw(lambda connection, raw: raw.drip(connection, b"HTTP/1.1 200 OK\r\n", b"X")) as raw:
        started = time.monotonic()
        message = refused(raw.url, token_file, tmp_path / "references")
        took = time.monotonic() - started
    assert 0.4 <= took < 1.5, took
    assert "0.2 s" in message and "one request" in message


def test_a_fetch_that_takes_longer_in_all_than_the_limit_for_one_fetch_is_given_up_on(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "FETCH_LIMIT", 0.5, raising=False)
    service.wait = 0.2      # six answers that each come in time, and are too slow together
    started = time.monotonic()
    message = refused(service.url, token_file, tmp_path / "references")
    took = time.monotonic() - started
    assert 0.5 <= took < 1.5, took
    assert "0.5 s" in message and "one fetch" in message and "--only" in message and 2 <= len(service.requests) <= 3
    assert left_in(tmp_path / "references") == []


def test_a_fetch_with_no_time_left_asks_the_service_for_nothing_more(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "FETCH_LIMIT", 0.15, raising=False)
    real = fetching._listed

    def slow_to_read(*args):
        entries = real(*args)
        time.sleep(0.3)
        return entries

    monkeypatch.setattr(fetching, "_listed", slow_to_read)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "0.15 s" in message and "one fetch" in message and service.asked() == ["/refs"]


def test_a_fetch_leaves_no_timer_running(service, token_file, tmp_path):
    fetch(service.url, token_file, tmp_path / "references")
    service.fixed["/refs/model-x.maker/answers.jsonl.gz"] = (500, {}, b"")
    refused(service.url, token_file, tmp_path / "again")
    assert [thread.name for thread in threading.enumerate() if thread.name == "oiv-fetch-limit"] == []


@pytest.mark.parametrize("at", ["while a file is unpacked", "between the two folders going into place"])
def test_a_fetch_that_is_interrupted_leaves_the_folders_as_they_were(service, token_file, tmp_path, monkeypatch, at):
    into = tmp_path / "references"
    service.add(*another(tmp_path))
    fetch(service.url, token_file, into)
    before, names = snapshot(into), left_in(into)
    service.add(make_reference(honest=2, seed=12), tmp_path / "packed" / "again")
    service.add(dataclasses.replace(another(tmp_path)[0], seed=13), tmp_path / "packed" / "again-y")
    step = {"while a file is unpacked": "_unpack", "between the two folders going into place": "_swap"}[at]
    real, calls = getattr(fetching, step), []

    def interrupted(*args, **more):
        calls.append(args)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(*args, **more)

    monkeypatch.setattr(fetching, step, interrupted)
    with pytest.raises(KeyboardInterrupt):
        fetch(service.url, token_file, into)
    assert len(calls) == 2 and snapshot(into) == before and left_in(into) == names


def test_a_file_that_breaks_off_is_refused(service, token_file, tmp_path):
    body = service.files["model-x.maker"]["answers.jsonl.gz"]
    service.fixed["/refs/model-x.maker/answers.jsonl.gz"] = (200, {"Content-Length": str(len(body))}, body[:100])
    refused(service.url, token_file, tmp_path / "references")
    assert left_in(tmp_path / "references") == []


# the token --------------------------------------------------------------------------------
def test_a_wrong_token_is_explained_and_not_shown(service, tmp_path):
    wrong = tmp_path / "wrong-token"
    wrong.write_text("another-made-up-token\n", encoding="utf-8")
    message = refused(service.url, wrong, tmp_path / "references")
    assert "401" in message and str(wrong) in message and "another-made-up-token" not in message
    assert left_in(tmp_path / "references") == []


def test_a_missing_token_file_is_explained(service, tmp_path, no_connection):
    message = refused(service.url, tmp_path / "absent", tmp_path / "references")
    assert "No token file" in message and str(tmp_path / "absent") in message


@pytest.mark.parametrize("content", ["", "\n", "  \n\n"])
def test_an_empty_token_file_is_explained(service, tmp_path, content, no_connection):
    (tmp_path / "token").write_text(content, encoding="utf-8")
    message = refused(service.url, tmp_path / "token", tmp_path / "references")
    assert "empty" in message and str(tmp_path / "token") in message


@pytest.mark.parametrize("content", [
    b"first-part-9d1\nsecond-part-4e7\n", b"first-part-9d1 second-part-4e7", b"first-part-9d1\tsecond-part-4e7",
    b"first-part-9d1\rsecond-part-4e7", "caf\u00e9-part-9d1".encode(), b"bell-part-9d1\x07", b"\xff\xfebytes-part-9d1",
])
def test_a_token_that_cannot_travel_in_a_header_is_refused_and_not_shown(service, tmp_path, content, no_connection):
    (tmp_path / "token").write_bytes(content)
    message = refused(service.url, tmp_path / "token", tmp_path / "references")
    assert str(tmp_path / "token") in message and "part-9d1" not in message and "part-4e7" not in message


@pytest.mark.parametrize("content", [b"x" * 4097, b"long-part-9d1" * 1000, "caf\u00e9-part-9d1".encode(), b"first-part-9d1 second-part-4e7"])
def test_a_token_file_that_holds_no_token_is_told_what_a_token_is(service, tmp_path, content, no_connection):
    (tmp_path / "token").write_bytes(content)
    message = refused(service.url, tmp_path / "token", tmp_path / "references")
    assert "4,096" in message and "ASCII" in message and "no spaces" in message and "part-9d1" not in message


def test_a_token_as_long_as_a_token_may_be_is_taken(service, tmp_path):
    (tmp_path / "token").write_bytes(b"x" * 4096 + b"\n")
    assert "401" in refused(service.url, tmp_path / "token", tmp_path / "references")


def test_a_folder_given_as_the_token_file_is_explained(service, tmp_path, no_connection):
    assert str(tmp_path) in refused(service.url, tmp_path, tmp_path / "references")


# what the service answers -----------------------------------------------------------------
def test_a_service_with_no_token_of_its_own_is_explained(token_file, tmp_path):
    with Service(token=None) as unset:
        message = refused(unset.url, token_file, tmp_path / "references")
    assert "503" in message and "whoever runs" in message


@pytest.mark.parametrize("status, words", [(404, "address"), (403, "may fetch"), (429, "later"), (500, "later"), (502, "later")])
def test_any_other_answer_in_place_of_the_list_is_explained(service, token_file, tmp_path, status, words):
    service.fixed["/refs"] = (status, {}, b"no")
    message = refused(service.url, token_file, tmp_path / "references")
    assert str(status) in message and words in message and service.url in message
    assert ("later" in message) is (status != 403 and status != 404)      # waiting mends neither a wrong address nor a token


def test_a_token_that_may_not_fetch_is_explained_beside_one_that_is_wrong(service, token_file, tmp_path):
    service.fixed["/refs"] = (403, {}, b"no")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "403" in message and str(token_file) in message and "whoever runs the service" in message


@pytest.mark.parametrize("status, words", [(401, "token"), (403, "may fetch"), (429, "later"), (500, "later"), (503, "whoever runs"),
                                           (307, "redirect")])
def test_a_file_the_service_does_not_hand_out_is_named(service, token_file, tmp_path, status, words):
    service.fixed["/refs/model-x.maker/answers.jsonl.gz"] = (status, {"Location": "/elsewhere"} if status == 307 else {}, b"no")
    message = refused(service.url, token_file, tmp_path / "references")
    assert str(status) in message and words in message and "model-x.maker/answers.jsonl.gz" in message
    # the address of the list is right when the list was read, so nothing sends the user to look at it again
    assert "give it the address" not in message and "address is" not in message
    assert left_in(tmp_path / "references") == []


def test_a_file_that_stops_coming_is_named(service, token_file, tmp_path, monkeypatch):
    body = service.files["model-x.maker"]["answers.jsonl.gz"]
    service.fixed["/refs/model-x.maker/answers.jsonl.gz"] = (200, {"Content-Length": str(len(body))}, body[:100])
    assert "model-x.maker/answers.jsonl.gz" in refused(service.url, token_file, tmp_path / "references")
    monkeypatch.setattr(fetching, "REQUEST_LIMIT", 0.3)
    real = service.answer

    def slow(path, authorization):
        if path.endswith("answers.jsonl.gz"):
            time.sleep(0.6)
        return real(path, authorization)

    service.answer = slow
    del service.fixed["/refs/model-x.maker/answers.jsonl.gz"]
    message = refused(service.url, token_file, tmp_path / "references")
    assert "one request" in message and "model-x.maker/answers.jsonl.gz" in message


def test_a_listed_file_the_service_does_not_have_is_explained(service, token_file, tmp_path):
    del service.files["model-x.maker"]["honest/self3_maker.jsonl.gz"]
    service.bend = lambda listing: listing["references"][0]["files"].append(
        {"path": "honest/self3_maker.jsonl.gz", "bytes": 10, "sha256": "0" * 64})
    message = refused(service.url, token_file, tmp_path / "references")
    assert "404" in message and "model-x.maker/honest/self3_maker.jsonl.gz" in message
    assert left_in(tmp_path / "references") == []


@pytest.mark.parametrize("body", [b"<html>Sign in</html>", b"", b"\xff\xfe", b"[]", b'"text"', b"12", b"null", b"[" * 5000])
def test_a_body_that_is_not_a_list_of_references_is_explained(service, token_file, tmp_path, body):
    service.fixed["/refs"] = (200, {"Content-Type": "text/html"}, body)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "list of references" in message and "address" in message and service.url in message


def test_a_service_that_speaks_another_format_is_explained(service, token_file, tmp_path):
    service.bend = lambda listing: listing.update(format="oiv-reference-service/2")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "oiv-reference-service/2" in message and "oiv-reference-service/1" in message and service.asked() == ["/refs"]


def test_a_service_that_lists_nothing_is_explained(service, token_file, tmp_path):
    service.bend = lambda listing: listing.update(references=[])
    assert "lists no references" in refused(service.url, token_file, tmp_path / "references")


def twice(listing, like, **changes):
    """Lists one more file, a copy of the entry of a file already listed with some of it changed."""
    listing["references"][0]["files"].append({**listed(listing, like), **changes})


@pytest.mark.parametrize("bend", [
    lambda listing: listing.update(references={"model-x.maker": {}}),
    lambda listing: listing.pop("references"),
    lambda listing: listing["references"].append("model-y.maker"),
    lambda listing: listing["references"][0].pop("id"),
    lambda listing: listing["references"][0].pop("files"),
    lambda listing: listing["references"][0].update(files=[]),
    lambda listing: listing["references"][0].update(files={"reference.json": 1}),
    lambda listing: listing["references"][0]["files"].append("reference.json"),
    lambda listing: listed(listing, "reference.json").pop("path"),
    lambda listing: listed(listing, "reference.json").pop("bytes"),
    lambda listing: listed(listing, "reference.json").update(bytes="812"),
    lambda listing: listed(listing, "reference.json").update(bytes=-1),
    lambda listing: listed(listing, "reference.json").update(bytes=True),
    lambda listing: listed(listing, "reference.json").update(bytes=812.5),
    lambda listing: listed(listing, "reference.json").pop("sha256"),
    lambda listing: listed(listing, "reference.json").update(sha256=None),
    lambda listing: listed(listing, "reference.json").update(sha256="0" * 63),
    lambda listing: listed(listing, "reference.json").update(sha256="g" * 64),
    lambda listing: listing["references"].append(listing["references"][0]),
    lambda listing: twice(listing, "reference.json"),
    lambda listing: twice(listing, "answers.jsonl.gz", path="answers.jsonl"),
    lambda listing: twice(listing, "reference.json", path="Reference.json"),
    lambda listing: listing["references"][0]["files"].remove(listed(listing, "reference.json")),
    lambda listing: listing["references"][0]["files"].remove(listed(listing, "answers.jsonl.gz")),
])
def test_a_list_of_the_wrong_shape_is_refused_before_any_download(service, token_file, tmp_path, bend):
    service.bend = bend
    message = refused(service.url, token_file, tmp_path / "references")
    assert "list" in message and service.asked() == ["/refs"] and left_in(tmp_path / "references") == []


@pytest.mark.parametrize("bend", [
    lambda listing: twice(listing, "honest/self1_maker.jsonl.gz", path="honest/SELF1_maker.jsonl.gz"),
    lambda listing: twice(listing, "honest/self1_maker.jsonl.gz", path="honest/Self1_Maker.jsonl"),
    lambda listing: listing["references"].append({**listing["references"][0], "id": "MODEL-X.maker"}),
])
def test_two_names_that_differ_only_in_the_case_of_their_letters_count_as_one(service, token_file, tmp_path, bend):
    service.bend = bend
    message = refused(service.url, token_file, tmp_path / "references")
    assert "twice" in message and service.asked() == ["/refs"] and not (tmp_path / "references").exists()


def test_a_request_names_the_program_and_carries_nothing_else_about_this_machine(service, token_file, tmp_path):
    fetch(service.url, token_file, tmp_path / "references")
    for path, headers in service.requests:
        assert {name.lower() for name in headers} == {"host", "accept-encoding", "authorization", "user-agent"}, path
        assert headers["User-Agent"] == "oiv"


# names ------------------------------------------------------------------------------------
BAD_IDS = ["", ".", "..", "../outside", "inside/outside", "back\\slash", ".hidden", "-dash-first", "has space",
           "line\nbreak", "ends-with-a-break\n", "nul\x00byte", "caf\u00e9", "x" * 101, 7, None, ["model-x.maker"]]
BAD_PATHS = ["", ".gz", "..", "../reference.json", "honest/../reference.json", "honest/deeper/run.jsonl", "other/run.jsonl",
             "honest/", "honest", "honest.gz", "HONEST/run.jsonl", ".hidden", "honest/.hidden", "back\\slash.jsonl",
             "has space.jsonl", "line\nbreak.jsonl", "nul\x00byte.jsonl", "caf\u00e9.jsonl", "x" * 101, 7, None]


@pytest.mark.parametrize("name", [*BAD_IDS, "<a path outside>"])
def test_an_id_that_is_not_a_plain_name_is_refused_before_any_download(service, token_file, tmp_path, name):
    name = str(tmp_path / "outside") if name == "<a path outside>" else name
    service.bend = lambda listing: listing["references"][0].update(id=name)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "plain name" in message and "at most 100" in message and service.asked() == ["/refs"]
    assert left_in(tmp_path / "references") == [] and not (tmp_path / "outside").exists()


@pytest.mark.parametrize("name", [*BAD_PATHS, "<a path outside>"])
def test_a_file_path_that_is_not_a_plain_name_is_refused_before_any_download(service, token_file, tmp_path, name):
    name = str(tmp_path / "outside.jsonl") if name == "<a path outside>" else name
    service.bend = lambda listing: twice(listing, "honest/self1_maker.jsonl.gz", path=name)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "plain name" in message and service.asked() == ["/refs"]
    assert left_in(tmp_path / "references") == []
    assert not (tmp_path / "outside.jsonl").exists() and not (tmp_path / "reference.json").exists()


# files with a plain name that are no part of a reference. The first four landed in a reviewer's run.
NOT_TAKEN = ["setup.py", "run.command", "index.html", "honest/config.toml",
             "notes.txt", "more.jsonl", "more.jsonl.gz", "reference.json.bak", "reference.jsonl", "answers.json", "answers.jsonl.old",
             "answers.jsonl.gz.gz", "honest/run.json", "honest/run.jsonl.txt", "honest/run.txt.gz", "honest/reference.json", "honest/jsonl",
             "honest/.jsonl", "honest/.jsonl.gz",
             "REFERENCE.JSON", "Reference.json", "reference.JSON", "Reference.json.gz", "reference.json.GZ", "ANSWERS.JSONL", "Answers.jsonl.gz",
             "answers.jsonl.Gz", "honest/run.JSONL", "honest/run.Jsonl.gz", "honest/run.jsonl.GZ", "Honest/run.jsonl"]


@pytest.mark.parametrize("name", NOT_TAKEN)
def test_a_file_that_is_no_part_of_a_reference_is_refused_before_any_download(service, token_file, tmp_path, name):
    service.files["model-x.maker"][name] = b"print('not an answer')\n"
    message = refused(service.url, token_file, tmp_path / "references")
    assert name in message and "takes no other file" in message and "plain name" in message
    assert service.asked() == ["/refs"] and not (tmp_path / "references").exists()


def test_the_files_of_a_reference_are_taken_as_they_are_or_gzipped(service, token_file, tmp_path):
    files = service.files["model-x.maker"]
    files["reference.json.gz"] = gzip.compress(files.pop("reference.json"), mtime=0)
    files["answers.jsonl"] = gzip.decompress(files.pop("answers.jsonl.gz"))
    files["honest/Run-2.b_c.jsonl"] = gzip.decompress(files.pop("honest/self2_maker.jsonl.gz"))
    (fetched,) = fetch(service.url, token_file, tmp_path / "references")
    assert files_in(fetched.path) == ["answers.jsonl", "honest/Run-2.b_c.jsonl", "honest/self1_maker.jsonl", "honest/self3_maker.jsonl",
                                      "reference.json"]
    assert len(folder.load(fetched.path).honest) == 3


def test_a_name_from_the_service_is_shown_without_its_control_characters(service, token_file, tmp_path):
    service.bend = lambda listing: listing["references"][0].update(id="model\x1b[31m-x\r\nmore")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "\x1b" not in message and "\r" not in message and "model" in message
