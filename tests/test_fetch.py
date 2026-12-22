"""Fetching references from a service. The service in these tests runs on this machine, on a port the system picks."""
import dataclasses
import gzip
import hashlib
import json
import socket
import ssl
import threading
import time
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import repo_rules
from helpers import Maker, make_reference, turns
from oiv import cli
from oiv import fetch as fetching
from oiv import pipeline
from oiv.config import load_config
from oiv.fetch import FetchError, fetch
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.references import folder

TOKEN = "made-up-token-5f2c9a"
FILES = ["answers.jsonl", "honest/self1_maker.jsonl", "honest/self2_maker.jsonl", "honest/self3_maker.jsonl", "reference.json"]


def packed(reference, scratch: Path) -> dict[str, bytes]:
    """What a service serves for one reference: its folder, with the answer files gzipped."""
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
    return path


def files_in(path: Path) -> list[str]:
    return sorted(p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file())


def left_in(path: Path) -> list[str]:
    """Everything under a folder, hidden names and half-written files too."""
    return sorted(p.relative_to(path).as_posix() for p in path.rglob("*")) if path.exists() else []


def refused(url, token_file, into, **more) -> str:
    """Runs a fetch that has to fail and gives back its error, which is one line and never shows the token."""
    with pytest.raises(FetchError) as caught:
        fetch(url, token_file, into, **more)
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


@pytest.mark.parametrize("change", [lambda url: url.replace("127.0.0.1", "localhost"), lambda url: url + "/"])
def test_plain_http_reaches_this_machine_by_name_and_a_closing_slash_is_fine(service, token_file, tmp_path, change):
    (fetched,) = fetch(change(service.url), token_file, tmp_path / "references")
    assert folder.load(fetched.path).id == "model-x.maker" and service.asked()[0] == "/refs"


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
    service.files["model-x.maker"]["answers.jsonl.gz"] = b'{"q": "t1-animal", "a": "Otter"}\n'
    message = refused(service.url, token_file, tmp_path / "references")
    assert "model-x.maker/answers.jsonl.gz" in message and "gzip" in message
    assert left_in(tmp_path / "references") == []


def test_a_list_longer_than_the_cap_is_refused(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "MAX_LIST", 1200)
    service.add(*another(tmp_path))
    assert len(json.dumps(service.listing())) > 1200
    message = refused(service.url, token_file, tmp_path / "references")
    assert "list" in message and "1,200 bytes" in message and service.asked() == ["/refs"]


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
    assert "model-x.maker" in message and "reference kind must be one of maker-api, own-gpu" in message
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
    assert "Could not write" in message and str(tmp_path / "references") in message and "--into" in message
    assert (tmp_path / "references").read_text(encoding="utf-8") == "a file, where a folder was named"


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


def test_a_fetch_that_fails_prints_its_one_line_and_exits_with_1(service, tmp_path, capsys):
    wrong = tmp_path / "wrong-token"
    wrong.write_text("another-made-up-token\n", encoding="utf-8")
    assert cli.main(["fetch", "--config", str(config_with(tmp_path, service, wrong))]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1 and "401" in err and "another-made-up-token" not in err
    assert left_in(tmp_path / "cache" / "references") == []


# the rest of the program ------------------------------------------------------------------
def test_no_other_module_of_the_program_opens_a_connection():
    source = Path(fetching.__file__).parent
    found = {path.relative_to(source).as_posix() for path in source.rglob("*.py")
             if [line for line in repo_rules.network_imports(path) if not line.endswith("imports urllib.parse")]}
    assert found == {"fetch.py"}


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
    assert (seen["host"], seen["port"], seen["method"], seen["path"]) == ("service.example", 8443, "GET", "/references")
    assert seen["context"].verify_mode is ssl.CERT_REQUIRED and seen["context"].check_hostname is True
    assert "Could not reach" in message and "https://service.example:8443/references" in message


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
    assert "Could not reach" in message and f"http://127.0.0.1:{port}/refs" in message
    assert left_in(tmp_path / "references") == []


@pytest.mark.parametrize("host", ["service..example", "x" * 64 + ".example"])
def test_a_host_name_that_cannot_be_looked_up_is_explained(host, token_file, tmp_path):
    message = refused(f"https://{host}/references", token_file, tmp_path / "references")
    assert "Could not reach" in message and "host name" in message and left_in(tmp_path / "references") == []


def test_a_service_that_goes_silent_is_given_up_on(service, token_file, tmp_path, monkeypatch):
    monkeypatch.setattr(fetching, "TIMEOUT", 0.05)
    service.wait = 0.4
    assert "Could not reach" in refused(service.url, token_file, tmp_path / "references")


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


def test_a_folder_given_as_the_token_file_is_explained(service, tmp_path, no_connection):
    assert str(tmp_path) in refused(service.url, tmp_path, tmp_path / "references")


# what the service answers -----------------------------------------------------------------
def test_a_service_with_no_token_of_its_own_is_explained(token_file, tmp_path):
    with Service(token=None) as unset:
        message = refused(unset.url, token_file, tmp_path / "references")
    assert "503" in message and "whoever runs" in message


@pytest.mark.parametrize("status, words", [(404, "address"), (403, "later"), (429, "later"), (500, "later"), (502, "later")])
def test_any_other_answer_in_place_of_the_list_is_explained(service, token_file, tmp_path, status, words):
    service.fixed["/refs"] = (status, {}, b"no")
    message = refused(service.url, token_file, tmp_path / "references")
    assert str(status) in message and words in message and service.url in message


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
    assert "plain name" in message and service.asked() == ["/refs"]
    assert left_in(tmp_path / "references") == [] and not (tmp_path / "outside").exists()


@pytest.mark.parametrize("name", [*BAD_PATHS, "<a path outside>"])
def test_a_file_path_that_is_not_a_plain_name_is_refused_before_any_download(service, token_file, tmp_path, name):
    name = str(tmp_path / "outside.jsonl") if name == "<a path outside>" else name
    service.bend = lambda listing: twice(listing, "honest/self1_maker.jsonl.gz", path=name)
    message = refused(service.url, token_file, tmp_path / "references")
    assert "plain name" in message and service.asked() == ["/refs"]
    assert left_in(tmp_path / "references") == []
    assert not (tmp_path / "outside.jsonl").exists() and not (tmp_path / "reference.json").exists()


def test_a_name_from_the_service_is_shown_without_its_control_characters(service, token_file, tmp_path):
    service.bend = lambda listing: listing["references"][0].update(id="model\x1b[31m-x\r\nmore")
    message = refused(service.url, token_file, tmp_path / "references")
    assert "\x1b" not in message and "\r" not in message and "model" in message
