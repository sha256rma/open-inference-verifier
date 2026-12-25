"""The way a program's calls take through the studio. What the router answers reaches the program unchanged and as it comes."""
import http.client
import json
import socket
import threading
import time

import pytest
import uvicorn

from conftest import build_audit_world
from made_up_host import KEY, STREAM, Raw, chunk
from oiv import gate
from oiv.gate import CALLS
from studio_kit import start
from test_gate import HEADERS, MODEL, TAIL, Router, body, said, grown, setting, world  # noqa: F401  a gate with Guardrails on and a router behind it

ADDRESS = f"/v1{CALLS}"


@pytest.fixture
def client(tmp_path, monkeypatch, setting):  # noqa: F811
    """A studio whose calls go through the gate of `setting`."""
    guard, _ = setting
    made = start(build_audit_world(tmp_path / "studio"))
    monkeypatch.setattr(made.app.state.gate, "_library", guard._library)
    monkeypatch.setattr(made.app.state.gate, "jobs", guard.jobs)
    return made


@pytest.fixture
def served(client):
    """The same studio behind a real server, since only one shows what arrives when."""
    server = uvicorn.Server(uvicorn.Config(client.app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    yield server.servers[0].sockets[0].getsockname()[1]
    server.should_exit = True
    thread.join(5)


def words_of(answer) -> str:
    return answer.json()["error"]["message"]


# what passes -------------------------------------------------------------------------------
def test_an_answer_reaches_the_program_byte_for_byte(client, setting):  # noqa: F811
    guard, behind = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    router = behind(taste=1)
    answer = client.post(ADDRESS, content=body(), headers=HEADERS)
    assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/event-stream")
    assert answer.content.startswith(b": OPENROUTER PROCESSING\n\n") and answer.content.endswith(b"data: [DONE]\n\n") and b"A ripe " in answer.content
    assert router.requests[0].raw == body() and router.requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert guard.receipts()[0]["state"] == "passed" and guard.receipts()[0]["dollars"] == 0.0007


def test_a_call_that_is_held_back_is_told_in_words_that_a_program_shows(client, setting):  # noqa: F811
    guard, behind = setting
    router = behind(taste=2)
    answer = client.post(ADDRESS, content=body(), headers=HEADERS)
    assert answer.status_code == 422 and answer.headers["x-should-retry"] == "false"
    assert words_of(answer) == f"No host of model-x passed. {TAIL}"
    assert not router.calls


def test_every_other_request_is_passed_on_with_its_question_and_its_status(client, setting, monkeypatch):  # noqa: F811
    guard, behind = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    router = behind(taste=1)
    answer = client.get("/v1/models/user?output_modalities=all", headers=HEADERS)
    assert answer.status_code == 200 and answer.json() == {"data": ["/v1/models/user?output_modalities=all"]}
    client.get("/v1/models/vendor%2Fmodel-x/endpoints", headers=HEADERS)
    assert router.requests[-1].path == "/v1/models/vendor%2Fmodel-x/endpoints", "an address goes on as it was written"
    monkeypatch.setattr(Router, "answer", lambda self, number, asked: (404, {"Content-Type": "application/json", "X-Odd": "1"}, b'{"error":{"message":"No such model"}}'))
    lost = client.post(ADDRESS, content=body("other/model"), headers=HEADERS)
    assert lost.status_code == 404 and lost.json() == {"error": {"message": "No such model"}} and lost.headers["x-odd"] == "1"


def test_headers_the_server_would_refuse_are_mended(served, setting, monkeypatch):  # noqa: F811
    """A real server refuses a value with a space at its end, which some routers send."""
    guard, behind = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    behind(taste=1)
    monkeypatch.setattr(Router, "answer", lambda self, number, asked: (200, {"Content-Type": "application/json", "Server": "odd ", "X-Trail": "a b  "}, b"{}"))
    line = http.client.HTTPConnection("127.0.0.1", served, timeout=5)
    line.request("GET", "/v1/models", headers=HEADERS)
    answer = line.getresponse()
    assert answer.status == 200 and answer.read() == b"{}" and answer.headers["x-trail"] == "a b" and answer.headers.get_all("server") == ["uvicorn"]
    line.close()


def test_a_call_without_a_key_stays_here(client, setting):  # noqa: F811
    guard, behind = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    router = behind(taste=1)
    answer = client.post(ADDRESS, content=body(), headers={"content-type": "application/json"})
    assert answer.status_code == 401 and "OpenRouter key" in words_of(answer) and not router.requests


def test_a_page_of_another_site_cannot_send_a_call(client, setting):  # noqa: F811
    guard, behind = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    router = behind(taste=1)
    assert client.post(ADDRESS, content=body(), headers={**HEADERS, "origin": "https://elsewhere.example"}).status_code == 403
    assert not router.requests


def test_a_call_longer_than_any_the_router_takes_is_refused(client, setting, monkeypatch):  # noqa: F811
    from oiv.studio import passage
    guard, behind = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    router = behind(taste=1)
    monkeypatch.setattr(passage, "LARGEST", 1000)
    answer = client.post(ADDRESS, content=body(messages=[{"role": "user", "content": "pie " * 500}]), headers=HEADERS)
    assert answer.status_code == 413 and not router.requests


def test_a_router_that_cannot_be_reached_is_told_as_one(client, setting, monkeypatch):  # noqa: F811
    guard, _ = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    with socket.socket() as taken:  # a port nobody listens on
        taken.bind(("127.0.0.1", 0))
        port = taken.getsockname()[1]
    monkeypatch.setattr(gate, "ROUTER", f"http://127.0.0.1:{port}/v1")
    answer = client.post(ADDRESS, content=body(), headers=HEADERS)
    assert answer.status_code == 502 and words_of(answer) and "x-should-retry" not in answer.headers
    assert guard.receipts()[0]["state"] == "failed"


def test_the_key_of_a_call_is_kept_nowhere(client, setting):  # noqa: F811
    guard, behind = setting
    behind(taste=1)
    assert client.post(ADDRESS, content=body(), headers=HEADERS).status_code == 200
    assert not hasattr(client.app.state.gate, "key")
    for path in guard.home.path.rglob("*"):
        assert path.is_dir() or KEY.encode() not in path.read_bytes(), path


# what arrives when --------------------------------------------------------------------------
def test_pieces_arrive_as_they_come(served, setting, monkeypatch):  # noqa: F811
    guard, _ = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    goes_on = threading.Event()

    def slow(connection, raw):
        connection.sendall(STREAM + chunk(said({"id": "gen-1", "choices": [{"delta": {"content": "first"}}]})))
        goes_on.wait(5)
        connection.sendall(chunk(said({"id": "gen-1", "choices": [], "usage": {"cost": 0.002}})) + chunk(b"data: [DONE]\n\n") + b"0\r\n\r\n")

    with Raw(slow, lasts=6) as router:
        monkeypatch.setattr(gate, "ROUTER", router.url)
        line = http.client.HTTPConnection("127.0.0.1", served, timeout=5)
        line.request("POST", ADDRESS, body(), HEADERS)
        answer = line.getresponse()
        assert b"first" in answer.read1() and not goes_on.is_set()
        goes_on.set()
        assert answer.read().endswith(b"data: [DONE]\n\n")
        line.close()
    settled(guard, "passed")
    assert guard.receipts()[0]["dollars"] == 0.002


def settled(guard, state):
    for _ in range(200):
        if guard.receipts() and guard.receipts()[0]["state"] == state:
            return
        time.sleep(0.02)
    raise AssertionError(guard.receipts())


def test_a_program_that_hangs_up_ends_the_call_at_the_router_too(served, setting, monkeypatch):  # noqa: F811
    guard, _ = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    with Raw(lambda connection, raw: (raw.drip(connection, STREAM, chunk(b": wait\n\n")), raw.wait_for_the_client_to_hang_up(connection)), lasts=6) as router:
        monkeypatch.setattr(gate, "ROUTER", router.url)
        line = http.client.HTTPConnection("127.0.0.1", served, timeout=5)
        line.request("POST", ADDRESS, body(), HEADERS)
        assert line.getresponse().read1()
        line.sock.shutdown(socket.SHUT_RDWR)
        line.close()
        assert router.hung_up.wait(3), "the router went on writing, and somebody would have paid for it"
    settled(guard, "passed")


def test_an_answer_that_breaks_off_says_so_at_its_end(client, setting, monkeypatch):  # noqa: F811
    guard, _ = setting
    guard.turn_off()  # nothing is verified, so every call goes on as it came
    with Raw(lambda connection, raw: connection.sendall(STREAM + chunk(b'data: {"id": "gen-1", "choi'))) as router:
        monkeypatch.setattr(gate, "ROUTER", router.url)
        answer = client.post(ADDRESS, content=body(), headers=HEADERS)
    assert answer.status_code == 200 and answer.content.endswith(b"data: [DONE]\n\n")
    last = json.loads(answer.content.split(b"data: ")[-2])
    assert last["error"]["message"] and last["choices"][0]["finish_reason"] == "error"
    assert guard.receipts()[0]["state"] == "failed"


def test_nothing_is_sent_for_a_program_that_left_while_the_host_was_verified(served, setting):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1, wait=0.05)
    line = http.client.HTTPConnection("127.0.0.1", served, timeout=5)
    line.request("POST", ADDRESS, body(), HEADERS)
    while guard.verifying(MODEL) is None:
        time.sleep(0.01)
    line.sock.shutdown(socket.SHUT_RDWR)
    line.close()
    while guard.verifying(MODEL) is not None:
        time.sleep(0.02)
    settled(guard, "stopped")
    assert router.questions and not router.calls and guard.receipts()[0]["dollars"] == 0


def test_a_studio_that_stops_does_not_wait_for_a_call(client, setting):  # noqa: F811
    guard, behind = setting
    behind(taste=1, wait=0.5)  # one verification would take many seconds
    server = uvicorn.Server(uvicorn.Config(client.app, host="127.0.0.1", port=0, log_level="critical", timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    line = http.client.HTTPConnection("127.0.0.1", server.servers[0].sockets[0].getsockname()[1], timeout=20)
    line.request("POST", ADDRESS, body(), HEADERS)
    while guard.verifying(MODEL) is None:
        time.sleep(0.01)
    server.should_exit = True
    thread.join(4)
    line.close()
    assert not thread.is_alive()
