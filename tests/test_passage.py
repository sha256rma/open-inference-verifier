"""The way a program's calls take through the studio. What the router answers reaches the program unchanged and as it comes."""
import gzip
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


# Three more forms of a call that the router takes. OIV can verify none of them yet.
ASKS = "Which fruit goes in a pie?"
FORMS = {"/responses": {"input": ASKS}, "/messages": {"max_tokens": 64, "messages": [{"role": "user", "content": ASKS}]}, "/completions": {"prompt": ASKS}}
STOPPING = {"/responses": 400, "/messages": 403}  # what makes the programs that speak these forms stop asking


def sent(client, path: str, model: str = MODEL, **more):
    return client.post(f"/v1{path}", content=json.dumps({"model": model, **FORMS.get(path, {}), **more}).encode(), headers=HEADERS)


@pytest.mark.parametrize("path, form", [*((form, form) for form in FORMS), ("/messages?beta=true", "/messages"), ("//messages/", "/messages"), ("/v1/messages", "/messages"), ("/responses/compact", "/responses"),
                                        ("/a-form-of-tomorrow", "/a-form-of-tomorrow")])
def test_a_call_in_a_form_that_oiv_cannot_verify_is_held_back(client, setting, path, form):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1)
    answer = sent(client, path)
    why = f"This program sends its calls to {form}, and OIV can verify model-x for calls to {CALLS} alone."
    assert answer.status_code == STOPPING.get(form, 422) == answer.json()["error"]["code"] and answer.headers["x-should-retry"] == "false"
    assert words_of(answer) == f"{why} OIV held this call back, so you paid nothing for it. Turn Guardrails off to send such calls without a verification."
    assert not router.requests, "nothing reaches the router, and no host is asked"
    (receipt,) = guard.receipts()
    assert (receipt["state"], receipt["model"], receipt["dollars"], receipt["why"]) == ("held", MODEL, 0.0, why)
    assert guard.of(MODEL).held == "" and guard.last == "", "what the page and the plugin say about the chat calls stays as it was"


@pytest.mark.parametrize("path", FORMS)
def test_such_a_call_goes_on_as_it_came_where_nothing_guards_it_and_leaves_a_receipt(client, setting, path):  # noqa: F811
    guard, behind = setting
    router = behind(taste=2)
    assert sent(client, path, "other/model").status_code == 200, "no verification exists for that model"
    assert client.post(ADDRESS, content=body(), headers=HEADERS).status_code == 422, "no host passes"
    guard.allow(MODEL)  # as the page does once somebody presses Let calls through
    before = len(router.requests)
    assert sent(client, path).status_code == 200
    guard.turn_off()
    assert sent(client, path).status_code == 200
    assert [a.path for a in router.requests[before:]] == [f"/v1{path}"] * 2 and not any("provider" in a.body for a in router.requests[before:]), "and it starts no verification"
    assert [one["state"] for one in reversed(guard.receipts())] == ["passed", "held", "allowed", "passed"]


@pytest.mark.parametrize("path", [CALLS, *FORMS, "/messages/batches"])
@pytest.mark.parametrize("given, why", [({"models": [MODEL]}, gate.NAMELESS), ({"preset": "mine"}, gate.NAMELESS), ({"model": "@preset/mine"}, gate.NAMELESS), ({"requests": [{"params": {"model": MODEL}}]}, gate.NAMELESS), (None, gate.UNREAD)])
def test_a_call_that_hides_its_model_is_held_in_every_form(client, setting, path, given, why):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1)
    content = gzip.compress(body()) if given is None else json.dumps(given).encode()
    answer = client.post(f"/v1{path}", content=content, headers={**HEADERS, **({"content-encoding": "gzip"} if given is None else {})})
    assert answer.status_code in (400, 403, 422) and words_of(answer) == why and not router.requests
    assert [(one["state"], one["why"]) for one in guard.receipts()] == [("held", why)]


def test_a_call_whose_fallback_oiv_can_verify_is_held(client, setting):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1)
    answer = sent(client, CALLS, "other/model", models=["other/model", MODEL], messages=[{"role": "user", "content": ASKS}])
    assert answer.status_code == 422 and words_of(answer).startswith("This call can fall back to model-x.") and not router.requests
    assert sent(client, CALLS, "other/model", models=["other/model", "a/third"], messages=[], stream=True).status_code == 200


def test_a_fallback_is_held_as_well_when_its_verification_cannot_run_or_the_model_itself_was_let_through(client, setting, monkeypatch):  # noqa: F811
    guard, behind = setting
    router, real = behind(taste=2), gate.Gate.choices
    monkeypatch.setattr(gate.Gate, "blocker", lambda self, model: "Its mechanism is off." if model == "a/third" else "")
    assert words_of(sent(client, CALLS, "other/model", models=["a/third"], messages=[], stream=True)).startswith("This call can fall back to third.")
    monkeypatch.setattr(gate.Gate, "choices", lambda self, model: real(self, MODEL if model == "other/guarded" else model))
    assert client.post(ADDRESS, content=body(), headers=HEADERS).status_code == 422, "no host passes"
    guard.allow(MODEL)
    before = len(router.calls)
    for path in (CALLS, "/messages"):
        assert words_of(sent(client, path, models=[MODEL, "other/guarded:nitro"], messages=[], stream=True)).startswith("This call can fall back to guarded.")
    assert len(router.calls) == before and sent(client, CALLS, models=[MODEL], messages=[], stream=True).status_code == 200


@pytest.mark.parametrize("path", [CALLS, *FORMS])
@pytest.mark.parametrize("more", ["@preset/mine", ":online", ":free", ":thinking"])
def test_a_name_that_asks_for_more_than_the_model_is_held(client, setting, path, more):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1)
    answer = sent(client, path, MODEL + more)
    why = f"This call adds {more} to the name of model-x, and OIV can verify model-x alone."
    assert words_of(answer) == f"{why} OIV held this call back, so you paid nothing for it. Turn Guardrails off to send such calls without a verification."
    assert not router.requests and guard.receipts()[0]["why"] == why
    assert sent(client, path, "other/model" + more, stream=True).status_code == 200, "a model without a verification goes on as it came"


@pytest.mark.parametrize("ending", [":nitro", ":floor", ":exacto", ":NITRO", ":nitro "])
def test_an_ending_that_picks_a_host_leads_around_no_verification(client, setting, ending):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1)
    assert client.post(ADDRESS, content=body(MODEL + ending), headers=HEADERS).status_code == 200
    (call,) = router.calls
    assert call["provider"]["only"] == ["alpha/us"] and call["model"] == MODEL and guard.receipts()[0]["state"] == "paid"


@pytest.mark.parametrize("path", ["//chat/completions", "/chat/completions/"])
def test_an_address_with_a_slash_too_many_is_the_chat_form(client, setting, path):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1)
    assert client.post(f"/v1{path}", content=body(), headers=HEADERS).status_code == 200
    assert router.calls[0]["provider"]["only"] == ["alpha/us"] and guard.receipts()[0]["state"] == "paid"


def test_a_request_that_is_no_call_goes_on_and_leaves_no_receipt(client, setting):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1)
    for given in (b"", b"{}", b"[1, 2]", b"not json"):
        assert client.post("/v1/keys", content=given, headers=HEADERS).status_code == 200
    for path in ("/messages/count_tokens?beta=true", "/responses/input_tokens"):  # they count a prompt, and no model responds
        assert sent(client, path).status_code == 200
    assert client.get("/v1/responses/resp_1", headers=HEADERS).status_code == 200
    assert client.post("/v1/responses/resp_1/cancel", content=b"{}", headers=HEADERS).status_code == 200
    assert len(router.requests) == 8 and not guard.receipts()


def test_an_address_that_names_the_version_twice_is_mended(client, setting):  # noqa: F811
    """Claude Code adds /v1 to an address that ends with it already."""
    guard, behind = setting
    guard.turn_off()
    router = behind(taste=1)
    assert sent(client, "/v1/messages?beta=true").status_code == 200 and router.requests[0].path == "/v1/messages?beta=true"


@pytest.mark.parametrize("path, pieces, found", [
    ("/responses", [{"type": "response.created", "response": {"id": "resp_9", "model": "a/b"}}, {"type": "response.completed", "response": {"id": "resp_9", "usage": {"input_tokens": 40, "output_tokens": 5, "cost": 0.0007}}}], ("passed", "resp_9", 40, 5, 0.0007)),
    ("/messages", [{"type": "message_start", "message": {"id": "msg_9", "usage": {"input_tokens": 40, "output_tokens": 1}}}, {"type": "message_delta", "usage": {"output_tokens": 5}}], ("passed", "msg_9", 40, 5, None)),
    ("/messages", [{"type": "message_start", "message": {"id": "msg_9", "usage": {"input_tokens": 3, "cache_read_input_tokens": 50000, "cache_creation_input_tokens": 200}}}, {"type": "message_delta", "usage": {"output_tokens": 5}}],
     ("passed", "msg_9", 50203, 5, None)),
    ("/responses", [{"type": "error", "message": "It broke."}], ("failed", None, None, None, None)),
    ("/responses", [{"type": "response.failed", "response": {"id": "resp_9", "error": {"message": "It broke."}}}], ("failed", "resp_9", None, None, None)),
])
def test_a_receipt_holds_what_each_form_calls_by_another_name(client, setting, monkeypatch, path, pieces, found):  # noqa: F811
    guard, behind = setting
    behind(taste=1)
    monkeypatch.setattr(Router, "answer", lambda self, number, asked: (200, {"Content-Type": "text/event-stream"}, b"".join(said(piece) for piece in pieces)))
    assert sent(client, path, "other/model", stream=True).status_code == 200
    (receipt,) = guard.receipts()
    assert tuple(receipt.get(name) for name in ("state", "generation", "tokens_in", "tokens_out", "dollars")) == found


@pytest.mark.parametrize("header", ["x-opencode-session-id", "X-Claude-Code-Session-Id", "session-id", "agent-session-id", "x-session-id", "session_id", "x-session-affinity"])
def test_a_receipt_names_the_session_by_the_header_that_each_program_sends(client, setting, header):  # noqa: F811
    guard, behind = setting
    guard.turn_off()
    behind(taste=1)
    plain = {name: value for name, value in HEADERS.items() if name != "x-opencode-session-id"}
    client.post(ADDRESS, content=body(), headers={**plain, header: "ses_pear", "x-client-request-id": "another for each call"})
    client.post(ADDRESS, content=body(), headers=plain)
    assert [one["session"] for one in guard.receipts()] == ["", "ses_pear"]


def test_a_request_that_names_no_model_is_no_call(client, setting):  # noqa: F811
    guard, behind = setting
    router = behind(taste=1)
    for given in (b"", b"{}", b"[1, 2]", b"not json"):
        assert client.post("/v1/keys", content=given, headers=HEADERS).status_code == 200
    assert len(router.requests) == 4 and not guard.receipts()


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
