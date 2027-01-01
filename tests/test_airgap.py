"""The studio works with the network off. A page that somebody only looks at opens no connection, whatever it shows.

One made-up studio holds every kind of session, a finished verification and a report, requests for an authentication,
a day of the list of models, a list of more mechanisms and a program that judges responses. With every connection to
another machine blocked, the test walks each address a page points to, and then says which pages it never reached.
It walks once as the owner, whose config turns the admin pages on, and once as anybody else."""
import html
import ipaddress
import re
import socket

import pytest

from conftest import DECOY_SECRETS, build_audit_world, press
from oiv import authentication
from oiv.sessions.probe_runs import load_turns
from oiv.studio.app import OPEN, OWNED
from oiv.verify import SCALE, UNCLEAR
from studio_kit import ALL, session_id, start
from test_authentication_programs import add as add_program
from test_authentication_programs import open_air  # noqa: F401  (it is used by itself)
from test_guide import line as mechanism_line
from test_guide import written as guide_file
from test_market import written as day_file
from test_opencode import Database, text, thought, tool
from test_page_proofs import WEIGHTS, finish, proof_of
from test_proofs import world as proofs_world  # noqa: F401
from test_verifying import Told

LOCAL = ("127.0.0.1", "::1", "localhost")
POINTS = re.compile(r'\b(?:href|data-src|data-look)="(/[^"#]*)')
# Addresses no page points to. A program asks for them, so the walk starts there too.
ASKED_BY_PROGRAMS = ("/healthz", "/live/standing", "/live/standing?nonce=0123456789abcdef")
# The pass-through address belongs to the program that calls through it. Its calls go to the router by design.
NO_PAGE = ("/v1", "/static")
MOST = 600  # addresses in one walk. This studio has far fewer, so reaching it means a page makes links without end
EACH = 3  # of the many parts a session's page loads later (its turns, its questions), this many of each kind get opened


@pytest.fixture
def offline(monkeypatch):
    """Blocks every connection to another machine and every lookup of a name. Returns what was tried."""
    tried = []
    connect, connect_ex, lookup = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def far(sock, address):
        return sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in LOCAL

    def no_connect(sock, address):
        if far(sock, address):
            tried.append(address)
            raise OSError("the network is off")
        return connect(sock, address)

    def no_connect_ex(sock, address):
        if far(sock, address):
            tried.append(address)
            return 51  # the number for a network that cannot be reached
        return connect_ex(sock, address)

    def named(host):
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return host not in LOCAL
        return False  # an address in numbers needs no lookup, and the connection to it gets blocked

    def no_lookup(host, *rest, **more):
        if isinstance(host, (str, bytes)) and named(host if isinstance(host, str) else host.decode()):
            tried.append(host)
            raise socket.gaierror("the network is off")
        return lookup(host, *rest, **more)

    monkeypatch.setattr(socket.socket, "connect", no_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", no_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
    return tried


def requests(client):
    """Requests for an authentication. One waits for somebody, one waits for the buyer, and two ended with a report. In the last one a program decides too."""
    studio = client.app.state.studio
    session, book = studio.workspace.session(session_id(client, "audit1", "fp8_other2")), authentication.Authentications(studio.home)
    turns = load_turns(session)
    known = authentication.known(studio.library, session, turns)
    for did in ("nothing", "asked", "ended", "shared"):
        out = authentication.sending(session, turns, known, range(12))
        id = book.open(session, "Example Host", *out, authentication.own_lines(studio.library, session, turns, out[0]) if did == "shared" else None)
        if did != "nothing":
            choices = authentication.mechanisms(studio.library, book.load(id))
            authentication.run(studio.library, book, id, {one.choice.mechanism.id for one in choices}, Told())
            assert {SCALE, "program"} <= {part["method"] for part in book.load(id).parts} and len(book.load(id).lines) == (2 if did == "shared" else 0)
        if did == "asked":
            book.ask(id, 5)
        if did in ("ended", "shared"):
            book.end(id, UNCLEAR, studio.reports)


def made(tmp_path, admin: bool):
    """A studio with run files, a session of OpenCode, an answer with a proof, one verification of each and requests for an authentication."""
    root = build_audit_world(tmp_path / "audit")
    day_file(root / "market")
    guide_file(root / "guide.jsonl", mechanism_line())
    config = (root / "config.toml").read_text(encoding="utf-8")
    (root / "config.toml").write_text(config.replace("[studio]\n", f'[studio]\nmodels = "{root}/market"\nguide = "{root}/guide.jsonl"\n', 1), encoding="utf-8")
    database = Database(root / "code.db")
    made = database.session(title="Fruit for a pie")
    database.user(made, "Which fruit goes in a pie?", 10)
    database.step(made, 11, thought("They bake."), tool("read", {"path": "fruits.txt"}, f"apple\npear {DECOY_SECRETS[1]}"), finish="tool-calls")
    database.step(made, 20, text("Apples do, and pears."), input=200, output=12)
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[source]]\nname = "code"\nadapter = "opencode"\ndatabase = "{root}/code.db"\n')
        config.write(f'\n[[source]]\nname = "Example Prover"\nadapter = "proofs"\nruns = "{tmp_path}/proofs"\nverifier = "{tmp_path}/bin/verify"\n')
        config.write(f'[source.trusted]\nweights = "{WEIGHTS}"\nvouched = "Example Lab"\n')
    (tmp_path / "proofs" / "first" / "weights").write_text(WEIGHTS)
    add_program(root)
    client = start(root, admin=admin)
    assert press(client, session_id(client, "audit1", "wl_node_same1")).status_code == 303
    mechanism = next(m for m in client.app.state.studio.library.mechanisms() if m.methods == ("proof",))
    finish(client, f"/sessions/{proof_of(client).id}/verify", mechanism=mechanism.id)
    requests(client)
    # a pick of samples, which the Authenticate page shows
    one = session_id(client, "audit1", "wl_node_same1")
    picked = re.findall(r'name="sample" value="([^"]+)"', client.get(f"/sessions/{one}").text)[:10]
    assert client.post(f"/sessions/{one}/authenticate", data={"sample": picked}, follow_redirects=False).headers["location"].startswith("/authenticate/")
    return client


def starts(client):
    """Where a walk begins. The older page of a session is one that only the owner's pages and a finished build point to."""
    return ["/", ALL, f"/sessions/{session_id(client, 'audit1', 'wl_node_same1')}/verify", *ASKED_BY_PROGRAMS]


@pytest.fixture
def studio(tmp_path, proofs_world):  # noqa: F811
    """The owner's studio, with the admin pages on."""
    return made(tmp_path, admin=True)


@pytest.fixture
def regular(tmp_path, proofs_world):  # noqa: F811
    """The studio as anybody else has it."""
    return made(tmp_path, admin=False)


def owners(address: str) -> bool:
    """True for an address of the admin pages. The one page where anybody builds a verification is none of them."""
    path = address.split("?")[0]
    return any(path == top or path.startswith(top + "/") for top in OWNED) and not (path == OPEN or path.startswith(OPEN + "/"))


def walk(client, starts):
    """Every address reached from the starts by following what pages point to, with the answer's status."""
    seen, waiting, opened = {}, list(starts), {}
    while waiting and len(seen) < MOST:
        address = waiting.pop(0)
        if address in seen or address.startswith(NO_PAGE):
            continue
        parts = address.split("?")[0].strip("/").split("/")
        if len(parts) >= 4:  # a part of a page, such as /sessions/<id>/turns/7
            kind = "/".join(parts[:-1])
            opened[kind] = opened.get(kind, 0) + 1
            if opened[kind] > EACH:
                continue
        answer = client.get(address, follow_redirects=False)
        seen[address] = answer.status_code
        if answer.status_code in (301, 302, 303, 307, 308):
            waiting.append(answer.headers["location"])
        elif "html" in answer.headers.get("content-type", ""):
            waiting += [html.unescape(found) for found in POINTS.findall(answer.text)]
    return seen


def pages(client):
    """The addresses the studio answers to a look, as it names them itself."""
    return [route for route in client.app.routes if "GET" in (getattr(route, "methods", None) or ()) and not route.path.startswith(NO_PAGE)]


@pytest.mark.parametrize("who", ["studio", "regular"])
def test_no_page_opens_a_connection_when_it_is_only_looked_at(who, request, offline):
    who = request.getfixturevalue(who)
    seen = walk(who, starts(who))
    assert offline == [], f"a page tried to reach {offline}"
    assert len(seen) < MOST
    broken = {address: status for address, status in seen.items() if status >= 500}
    assert not broken, broken


def test_the_walk_reaches_every_page_the_studio_has(studio, offline):
    """A page the walk never opens would pass the test above without being looked at."""
    seen = [address.split("?")[0] for address, status in walk(studio, starts(studio)).items() if status < 400]
    missed = [route.path for route in pages(studio) if not any(route.path_regex.fullmatch(address) for address in seen)]
    assert not missed, f"no page points to {missed}, so add a start for it"


def test_a_regular_person_reaches_every_page_but_the_owners(regular, offline):
    seen = [address.split("?")[0] for address, status in walk(regular, starts(regular)).items() if status < 400]
    missed = [route.path for route in pages(regular) if not owners(route.path) and not any(route.path_regex.fullmatch(address) for address in seen)]
    assert not missed, f"no page points to {missed}, so add a start for it"
    assert not [address for address in seen if owners(address)], "a page led somebody who is no admin to a page of the owner"
    assert OPEN in seen, "the page where anybody builds a verification was never opened"


def test_the_block_itself_works(offline):
    """A guard that blocks nothing would let every test here pass."""
    with pytest.raises(OSError):
        socket.create_connection(("192.0.2.1", 443), timeout=1)
    with pytest.raises(OSError):
        socket.create_connection(("host.example", 443), timeout=1)
    assert offline == [("192.0.2.1", 443), "host.example"]
