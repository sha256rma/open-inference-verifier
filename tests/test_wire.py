"""The connections wire.py opens. Every service in these tests runs on this machine, on a port the system picks."""
import http.client
import json
import logging
import shutil
import socket
import ssl
import struct
import subprocess
import threading
import time
from email.utils import formatdate

import pytest

from made_up_host import KEY, LAST, STREAM, Raw, Service, chunk, refusal, shown_of
from oiv import wire
from oiv.wire import WireError

QUESTION = "Name a fruit that grows on a tall tree. Answer with one word."
BODY = {"model": "vendor/model-x", "messages": [{"role": "user", "content": QUESTION}], "temperature": 1.0, "max_tokens": 8}
JSON = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"


def refused(call, *args, **more) -> WireError:
    """The error of a request that does not work. Neither the key nor the question may be in anything that travels with it."""
    with pytest.raises(WireError) as caught:
        call(*args, **more)
    held = error = caught.value
    while held is not None:
        for text in (str(held), repr(held), str(vars(held))):
            assert not shown_of(KEY, text) and not shown_of(QUESTION, text, 12), text
        held = held.__cause__ or held.__context__
    assert "\n" not in str(error) and str(error).endswith(".")
    return error


def closed_port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


@pytest.fixture
def nothing_leaves(monkeypatch):
    """No name is looked up and no connection is opened. Gives the list of what was tried."""
    tried = []

    def looked_up(host, port, *args, **more):
        tried.append((host, port))
        raise socket.gaierror(8, "nodename nor servname provided, or not known")

    monkeypatch.setattr(wire.socket, "getaddrinfo", looked_up)
    return tried


# a request that works ---------------------------------------------------------------------
def test_a_question_goes_out_with_the_key_in_one_header_and_nothing_about_the_user():
    with Service() as service:
        answer, seconds = wire.post_json(service.url + "/chat/completions", BODY, KEY)
    asked, = service.requests
    assert answer == {"ok": True} and 0 < seconds < 5
    assert (asked.method, asked.path, asked.body) == ("POST", "/v1/chat/completions", BODY)
    assert {name.lower(): value for name, value in asked.headers.items()} == {
        "host": f"127.0.0.1:{service.port}", "user-agent": "open-inference-verifier", "accept": "application/json",
        "accept-encoding": "identity", "content-type": "application/json", "content-length": str(len(asked.raw)),
        "authorization": f"Bearer {KEY}"}


@pytest.mark.parametrize("held", [{"data": [1, 2]}, [{"id": "vendor/model-x"}]])
def test_a_list_or_an_object_is_read_from_an_address_and_no_key_is_sent_where_none_is_given(held):
    with Service(lambda number, asked: json.dumps(held).encode()) as service:
        assert wire.get_json(service.url + "/models/vendor%2Fmodel-x?blobs=true") == held
    asked, = service.requests
    assert (asked.method, asked.path, asked.raw) == ("GET", "/v1/models/vendor%2Fmodel-x?blobs=true", b"")
    assert asked.header("Authorization") is None and asked.header("Content-Type") is None


def test_the_seconds_are_those_from_the_start_of_the_request_to_the_end_of_its_answer():
    def slowly(connection, raw):
        time.sleep(0.15)
        connection.sendall(JSON + b"Content-Length: 11\r\n\r\n")
        time.sleep(0.15)
        connection.sendall(b'{"ok":true}')

    with Raw(slowly) as raw:
        answer, seconds = wire.post_json(raw.url, BODY, KEY)
    assert answer == {"ok": True} and 0.3 <= seconds < 2


FRAMES = {
    "in chunks": JSON + b"Transfer-Encoding: chunked\r\n\r\n" + chunk(b'{"o') + chunk(b'k": 1}') + LAST,
    "up to the end of the connection": b'HTTP/1.0 200 OK\r\n\r\n{"ok": 1}',
    "after blank lines that kept the connection open": JSON + b'Content-Length: 14\r\n\r\n\n  \n \n{"ok":1}',
    "after a byte order mark": JSON + b'Content-Length: 12\r\n\r\n\xef\xbb\xbf{"ok": 1}',
    "after an interim response": b'HTTP/1.1 100 Continue\r\n\r\n' + JSON + b'Content-Length: 9\r\n\r\n{"ok": 1}',
    "with a status of 201": b'HTTP/1.1 201 Created\r\nContent-Length: 9\r\n\r\n{"ok": 1}',
}


@pytest.mark.parametrize("how", FRAMES)
def test_an_answer_is_read_however_it_is_framed(how):
    with Raw(lambda connection, raw: connection.sendall(FRAMES[how])) as raw:
        assert wire.post_json(raw.url, BODY, KEY)[0] == {"ok": 1}


def test_a_byte_that_is_no_text_costs_one_character_and_not_the_answer():
    with Service(lambda number, asked: b'{"a": "P\xffar"}') as service:
        assert wire.post_json(service.url, BODY, KEY)[0] == {"a": "P\ufffdar"}


def test_eight_threads_ask_at_once_and_each_gets_its_own_answer():
    def answer(number, asked):
        time.sleep(0.05)
        return {"for": asked.body["n"]}

    got = {}
    with Service(answer) as service:
        def ask(n):
            for turn in range(5):
                got[n, turn] = wire.post_json(service.url, {"n": f"{n}/{turn}"}, KEY)[0]["for"]

        threads = [threading.Thread(target=ask, args=(n,)) for n in range(8)]
        [thread.start() for thread in threads]
        [thread.join(10) for thread in threads]
    assert got == {(n, turn): f"{n}/{turn}" for n in range(8) for turn in range(5)}
    assert service.most_at_once > 1


def test_a_name_with_several_addresses_is_reached_at_the_one_that_answers(monkeypatch):
    with Service() as service:
        places = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)) for port in (closed_port(), service.port)]
        monkeypatch.setattr(wire.socket, "getaddrinfo", lambda *args, **more: places)
        assert wire.get_json(f"http://localhost:{service.port}/v1") == {"ok": True}


def test_this_machine_is_reached_by_its_name_and_by_its_address_of_the_newer_kind():
    with Service() as service:
        assert wire.get_json(f"http://localhost:{service.port}/v1") == {"ok": True}
    try:
        newer = Service(address="::1")
    except OSError:
        pytest.skip("this machine has no address of the newer kind")
    with newer as service:
        assert service.url.startswith("http://[::1]:") and wire.get_json(service.url) == {"ok": True}
        assert service.requests[0].header("Host") == f"[::1]:{service.port}"


# extra headers ----------------------------------------------------------------------------
def test_a_caller_can_add_headers_and_not_change_who_is_asking():
    with Service() as service:
        wire.post_json(service.url, BODY, KEY, headers={"X-Title": "Open Inference Verifier", "user-agent": "someone"})
    asked, = service.requests
    assert asked.header("X-Title") == "Open Inference Verifier"
    assert [value for name, value in asked.headers.items() if name.lower() == "user-agent"] == ["open-inference-verifier"]


@pytest.mark.parametrize("headers", [{"X-Note": f"one\r\nX-Other: {KEY}"}, {"X-Note": "\u4f60" + KEY}, {"X Note": KEY}, {"X-Note": 7}])
def test_a_header_http_cannot_carry_is_refused_before_anything_is_sent(headers):
    with Service() as service:
        error = refused(wire.post_json, service.url, BODY, KEY, headers=headers)
    assert (error.kind, error.status) == ("refused", 0) and "header" in str(error) and service.requests == []


# refusals and their words -----------------------------------------------------------------
KINDS = {
    400: ("refused", "refused the request (400)", "settings"), 401: ("key", "refused the key (401)", "Put in a key"),
    402: ("credit", "(402)", "Add credit"), 403: ("refused", "does not allow this request (403)", "what the key allows"),
    404: ("refused", "(404)", "model name"), 408: ("timeout", "(408)", "Try again"),
    413: ("refused", "too long (413)", "Send less"), 418: ("refused", "refused the request (418)", "settings"),
    422: ("refused", "refused the request (422)", "settings"), 429: ("limit", "takes no more requests for now (429)", "Wait"),
    500: ("down", "had a fault of its own (500)", "Try again later"), 502: ("down", "(502)", "Try again later"),
    503: ("down", "(503)", "Try again later"), 529: ("down", "(529)", "Try again later"),
}


@pytest.mark.parametrize("status", KINDS)
def test_every_refusal_has_its_kind_its_words_and_what_to_do_next(status):
    kind, words, advice = KINDS[status]
    with Service(lambda number, asked: refusal(status, "The upstream said no.")) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)
    assert (error.status, error.kind, error.detail) == (status, kind, "The upstream said no.")
    assert str(error).startswith(f"127.0.0.1:{service.port} ") and words in str(error) and advice in str(error)
    assert 'and said "The upstream said no".' in str(error)
    assert len(service.requests) == 1       # asking again is for the caller to decide


def test_a_refusal_reads_as_two_plain_sentences():
    with Service(lambda number, asked: refusal(401, "User not found.")) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)
    assert str(error) == (f'127.0.0.1:{service.port} refused the key (401) and said "User not found". '
                          "Put in a key that it takes. Then try again.")


def test_a_service_that_wants_a_key_where_none_was_sent_is_said_to_ask_for_one():
    with Service(lambda number, asked: refusal(401, "No credentials")) as service:
        error = refused(wire.get_json, service.url)
    assert error.kind == "key" and "asks for a key (401)" in str(error) and "refused the key" not in str(error)


def test_a_refused_address_is_not_blamed_on_a_model():
    with Service(lambda number, asked: refusal(400, "Bad path")) as service:
        error = refused(wire.get_json, service.url)
    assert "Make sure the address is right" in str(error) and "model" not in str(error)


SAID = {
    "the router": ({"error": {"message": "No endpoints found", "code": 404}}, "No endpoints found"),
    "the router for a host": ({"error": {"message": "Provider returned error", "code": 400, "metadata": {
        "raw": '{"error":{"message":"top_k is too large","type":"BadRequestError"}}', "provider_name": "Alpha"}}},
        "Provider returned error. top_k is too large"),
    "the router for a host that sent text": ({"error": {"message": "Provider returned error", "metadata": {"raw": "upstream is full"}}},
                                             "Provider returned error. upstream is full"),
    "a word": ({"error": "model not found"}, "model not found"),
    "a message at the top": ({"object": "error", "message": "The model does not exist", "type": "NotFoundError", "code": 404},
                             "The model does not exist"),
    "a detail": ({"detail": "Not authenticated"}, "Not authenticated"),
    "a list of details": ({"detail": [{"loc": ["body", "max_tokens"], "msg": "Input should be greater than 0", "type": "greater_than"}]},
                          "Input should be greater than 0 (max_tokens)"),
    "a field named beside the message": ({"error": {"message": "Unsupported parameter", "param": "logprobs", "code": "unsupported_parameter"}},
                                         "Unsupported parameter (logprobs)"),
    "a field the message names already": ({"error": {"message": "logprobs is not supported", "param": "logprobs"}}, "logprobs is not supported"),
    "a list": ([{"error": {"code": 400, "message": "The quota is used up", "status": "X"}}], "The quota is used up"),
    "a list of errors": ({"errors": [{"message": "one"}, {"message": "two"}]}, "one. two"),
    "plain text": (b"  upstream\r\n said no\n", "upstream said no"),
    "a page": (b"<html><head><title>502 Bad\nGateway</title></head><body><center>nginx</center></body></html>", "502 Bad Gateway"),
    "a page with no title": (b"<!doctype html><p>nothing to see</p>", ""),
    "nothing": (b"", ""),
    "an object with no words": ({"error": {"code": 400}}, ""),
    "something far too deep to read": (b'{"error":' * 5000, ('{"error":' * 5000)[:297] + "..."),
    "something close to JSON": (b"{'error': 'no such model'}", "{'error': 'no such model'}"),
}


@pytest.mark.parametrize("who", SAID)
def test_the_message_of_a_service_is_found_in_each_form_in_use(who):
    body, words = SAID[who]
    with Service(lambda number, asked: (400, {}, body if isinstance(body, bytes) else json.dumps(body).encode())) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)
    assert error.detail == words and (f'said "{words}"' in str(error)) is bool(words)


def test_a_long_message_is_cut_and_a_screen_can_show_all_of_it():
    with Service(lambda number, asked: refusal(400, "a\tb\nc\x1b[31m\u202e" + "pear " * 200)) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)
    assert error.detail.startswith("a b c?[31m?pear") and error.detail.endswith("...") and len(error.detail) == 300
    assert error.detail.isprintable()


def test_an_endless_refusal_is_read_no_further_than_its_start():
    def serve(connection, raw):
        raw.drip(connection, b'HTTP/1.1 500 Oh\r\n\r\n{"error": "' + b"x" * wire.MAX_ERROR, b"y" * 100_000, every=0)

    with Raw(serve) as raw:
        started = time.monotonic()
        error = refused(wire.post_json, raw.url, BODY, KEY, timeout=2)
    assert error.status == 500 and time.monotonic() - started < 1


INSIDE = {
    "a number": ({"message": "Slow down", "code": 429}, 429, "limit"), "a number as text": ({"message": "Slow down", "code": "429"}, 429, "limit"),
    "a status": ({"message": "No credit", "status": 402}, 402, "credit"), "no number": ({"message": "It broke"}, 200, "down"),
    "a number that is no status": ({"message": "It broke", "code": 7}, 200, "down"), "a word": ("It broke", 200, "down"),
    "a word as its code": ({"message": "It broke", "code": "server_error"}, 200, "down"), "true": (True, 200, "down"),
    "a number no program would write": ({"message": "It broke", "code": "4" * 5000}, 200, "down"),
}


@pytest.mark.parametrize("how", INSIDE)
@pytest.mark.parametrize("where", ["at the top", "in the first choice"])
def test_an_error_inside_a_good_answer_is_an_error_all_the_same(how, where):
    fault, status, kind = INSIDE[how]
    answer = {"error": fault} if where == "at the top" else {"choices": [{"error": fault, "finish_reason": "error", "message": {"content": "Pe"}}]}
    with Service(lambda number, asked: json.dumps(answer).encode()) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)
    words = fault["message"] if isinstance(fault, dict) else fault if isinstance(fault, str) else ""
    assert (error.status, error.kind, error.detail) == (status, kind, words) and error.maybe_billed
    if status == 200:
        assert "sent an error in place of a response" in str(error)


@pytest.mark.parametrize("answer", [{"error": None, "ok": 1}, {"choices": [{"error": None, "text": "Pear"}]}, {"choices": []}, {"choices": None},
                                    {"error": False, "ok": 1}, {"error": "", "ok": 1}, {"error": {}, "ok": 1}])
def test_an_answer_whose_error_holds_nothing_is_a_good_one(answer):
    with Service(lambda number, asked: answer) as service:
        assert wire.post_json(service.url, BODY, KEY)[0] == answer


def test_a_service_can_say_how_long_to_wait():
    waits = {"7": 7, " 2.5 ": 2.5, "-3": 0, "soon": None, "nan": None, "inf": None, None: None, formatdate(time.time() - 60, usegmt=True): 0}
    for header, seconds in waits.items():
        with Service(lambda number, asked: refusal(429, "Slow down", {"Retry-After": header} if header else {})) as service:
            assert refused(wire.post_json, service.url, BODY, KEY).retry_after == seconds, header
    with Service(lambda number, asked: refusal(429, "Slow down", {"Retry-After": formatdate(time.time() + 30, usegmt=True)})) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)
    assert 27 < error.retry_after <= 30 and "Wait 30 seconds. Then try again." in str(error).replace("29", "30").replace("28", "30")


# answers that are no use ------------------------------------------------------------------
@pytest.mark.parametrize("body", [b"<html><title>Welcome</title></html>", b'{"ok": tr', b"[" * 100_000, b'"text"', b"7", b"null", b"[1]"])
def test_an_answer_that_is_not_an_object_is_refused_with_a_word_about_the_address(body):
    with Service(lambda number, asked: body) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)
    assert (error.status, error.kind, error.detail) == (200, "refused", "") and "address is right" in str(error) and "/v1" in str(error)


@pytest.mark.parametrize("body", [b"", b"  \n\n "])
def test_an_answer_with_nothing_in_it_can_be_asked_for_again(body):
    with Service(lambda number, asked: body) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)
    assert error.kind == "down" and "responded with nothing" in str(error) and "ry again" in str(error)


def test_an_answer_larger_than_the_limit_is_not_read_to_its_end():
    with Raw(lambda connection, raw: raw.drip(connection, JSON + b"\r\n[", b"1," * 50_000, every=0)) as raw:
        started = time.monotonic()
        error = refused(wire.get_json, raw.url, limit=1000)
        assert time.monotonic() - started < 1
    assert error.kind == "refused" and "1,000 bytes" in str(error)
    with Service(lambda number, asked: b"[" + b"1," * 498 + b"11]") as service:
        assert len(wire.get_json(service.url, limit=1000)) == 499      # an answer of just the limit is taken


# the key and the question -----------------------------------------------------------------
ECHOES = {
    "in its message": lambda: refusal(401, f"Incorrect key provided: {KEY}. Get one at the desk."),
    "with its middle left out": lambda: refusal(401, f"Incorrect key {KEY[:9]}...{KEY[-7:]}"),
    "with stars in it": lambda: refusal(401, f"Incorrect key {KEY[:8]}{'*' * 9}{KEY[-6:]}"),
    "in a header it repeats": lambda: refusal(401, f'got {{"authorization": "Bearer {KEY}"}}'),
    "in a page": lambda: (500, {}, f"<title>{KEY}</title>".encode()),
    "in plain text": lambda: (403, {}, f"no access for {KEY}".encode()),
    "at the place the message is cut": lambda: refusal(400, "x" * 285 + KEY),
    "in the address of a redirect": lambda: (302, {"Location": f"https://service.example/{KEY}/login?key={KEY}"}, b""),
    "in place of JSON": lambda: (200, {}, KEY.encode()),
    "in an error inside a good response": lambda: {"error": {"message": f"bad key {KEY}", "code": 401}},
    "in the raw words of a host": lambda: refusal(400, "Provider returned error", metadata={"raw": json.dumps({"error": KEY})}),
    "next to the prompt": lambda: refusal(400, f"{KEY} asked {QUESTION}"),
    "beside half the prompt": lambda: refusal(400, f"input was {QUESTION[:30]}... for {KEY}"),
    "with the prompt in a list": lambda: (422, {}, json.dumps({"detail": [{"msg": f"bad input {QUESTION!r}", "input": QUESTION}]}).encode()),
    "with the prompt on two lines": lambda: refusal(400, QUESTION.replace(" ", "\n  ")),
}


@pytest.mark.parametrize("how", ECHOES)
def test_a_service_that_repeats_the_key_or_the_question_does_not_get_them_shown(how, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    with Service(lambda number, asked: ECHOES[how]()) as service:
        error = refused(wire.post_json, service.url, BODY, KEY)      # looks through all that travels with the error
    assert service.requests[0].header("Authorization") == f"Bearer {KEY}"
    assert error.status or error.kind
    out, err = capfd.readouterr()
    assert caplog.text == out == err == ""


RAW_ECHOES = {
    "in its status line": f"HTTP/1.1 401 {KEY}\r\n\r\n", "in place of a status line": f"{KEY}\r\n\r\n", "as its status": f"HTTP/1.1 {KEY} OK\r\n\r\n",
    "as the size of a chunk": f"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n{KEY}\r\n", "in a header with no end": f"HTTP/1.1 200 OK\r\nX: {KEY * 5000}",
}


@pytest.mark.parametrize("how", RAW_ECHOES)
def test_a_key_inside_an_answer_that_is_no_http_is_not_shown_either(how):
    with Raw(lambda connection, raw: connection.sendall(RAW_ECHOES[how].encode())) as raw:
        refused(wire.post_json, raw.url, BODY, KEY)
        refused(lambda: b"".join(wire.open_upstream("POST", raw.url, {"Authorization": f"Bearer {KEY}"}, b"{}").chunks()) or refusing())


def refusing():
    """Stands in for an answer the forwarding passes on as it is, since it judges no body."""
    raise WireError("passed on.")


def test_a_question_that_holds_half_a_character_can_be_refused_like_any_other():
    question = "\ud83c " + QUESTION
    with Service(lambda number, asked: refusal(400, "no such thing as " + question)) as service:
        error = refused(wire.post_json, service.url, {**BODY, "messages": [{"role": "user", "content": question}]}, KEY)
    assert service.requests[0].body["messages"][0]["content"] == question and error.detail == "no such thing as ?[prompt]"


def test_a_short_question_is_taken_out_where_it_stands_as_a_word():
    body = {**BODY, "messages": [{"role": "user", "content": [{"type": "text", "text": "Fig"}]}]}
    with Service(lambda number, asked: refusal(400, "Fig is no prompt, says the figurehead to the user")) as service:
        error = refused(wire.post_json, service.url, body, KEY)
    assert error.detail == "[prompt] is no prompt, says the figurehead to the user"


def test_the_words_of_a_refusal_that_name_the_model_stay_readable():
    with Service(lambda number, asked: refusal(400, "vendor/model-x is not a model, says user 7. Use max_tokens of 16 or more")) as service:
        assert refused(wire.post_json, service.url, BODY, KEY).detail == "vendor/model-x is not a model, says user 7. Use max_tokens of 16 or more"


def test_other_secrets_in_a_message_are_masked_as_they_are_everywhere():
    other = "sk-" + "a1b2" * 8
    with Service(lambda number, asked: refusal(400, f"seen {other} before")) as service:
        assert refused(wire.post_json, service.url, BODY, KEY).detail == "seen [redacted] before"


def test_the_debugging_words_of_the_http_library_stay_off(monkeypatch, capfd):
    monkeypatch.setattr(http.client.HTTPConnection, "debuglevel", 1)
    with Service() as service:
        wire.post_json(service.url, BODY, KEY)
        b"".join(wire.open_upstream("POST", service.url, {"Authorization": f"Bearer {KEY}"}, b"{}").chunks())
    out, err = capfd.readouterr()
    assert out == err == ""


@pytest.mark.parametrize("key", [KEY + "\n", f"  {KEY}\r\n", f"\t{KEY}"])
def test_space_around_a_key_is_left_out(key):
    with Service() as service:
        wire.post_json(service.url, BODY, key)
    assert service.requests[0].header("Authorization") == f"Bearer {KEY}"


@pytest.mark.parametrize("key", ["", "  \n"])
def test_an_empty_key_is_no_key(key):
    with Service() as service:
        wire.post_json(service.url, BODY, key)
    assert service.requests[0].header("Authorization") is None


@pytest.mark.parametrize("key", [f"{KEY} {KEY}", f"{KEY}\r\nX-Other: 1", KEY + "\u00e9", "\u201c" + KEY, KEY * 300, KEY + "\x00"])
def test_a_key_that_cannot_be_one_is_never_sent_and_never_shown(key):
    with Service() as service:
        error = refused(wire.post_json, service.url, BODY, key)
        other = refused(wire.get_json, service.url, key)
    assert service.requests == [] and (error.kind, error.status) == (other.kind, other.status) == ("key", 0)
    assert "did not send" in str(error)


# addresses --------------------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "http://service.example/v1", "http://127.0.0.1.service.example/v1", "http://localhost.service.example/v1", "http://10.0.0.7/v1",
    "http://0.0.0.0/v1", "ftp://service.example/v1", "file:///etc/hosts", "service.example/v1", "https://", "https:///v1", "", "//service.example",
    "https://someone@service.example/v1", f"https://someone:{KEY}@service.example/v1", "https://service.example/v1#here", "https://service.example:port/v1",
    "https://service.example:99999/v1", "https://service.example/v 1", "https://service.example/v1\r\nX-Other: 1", "https://s\u00e9rvice.example/v1", None, 7,
    "https://[::1/v1", "http://localhost@service.example/v1", "http://127.1/v1", KEY,
])
def test_an_address_that_is_neither_https_nor_this_machine_is_refused_before_anything_is_opened(url, nothing_leaves):
    for error in (refused(wire.post_json, url, BODY, KEY), refused(wire.get_json, url), refused(wire.open_upstream, "POST", url, {}, b"")):
        assert (error.kind, error.status) == ("refused", 0) and "https://" in str(error)
    assert nothing_leaves == []


def test_a_name_that_cannot_be_looked_up_is_said_so(nothing_leaves):
    error = refused(wire.post_json, "https://service.example/v1", BODY, KEY)
    assert nothing_leaves == [("service.example", 443)]
    assert (error.kind, error.status, error.maybe_billed) == ("down", 0, False)
    assert str(error) == ("OIV could not reach service.example (the lookup of its name failed). Make sure the address is right and this machine "
                          "is online. Then try again.")


def test_nothing_that_answers_on_this_machine_is_said_so():
    port = closed_port()
    error = refused(wire.post_json, f"http://127.0.0.1:{port}/v1", BODY, KEY)
    assert (error.kind, error.status, error.maybe_billed) == ("down", 0, False)
    assert str(error).startswith(f"Nothing responds at 127.0.0.1:{port} ") and "Start the program" in str(error)


def test_the_address_of_the_router_is_known_and_no_other_is_taken_for_it():
    assert wire.is_router(wire.ROUTER) and wire.is_router("https://OpenRouter.ai/api/v1/")
    for url in ("http://127.0.0.1:11500/v1", "https://openrouter.ai.service.example/api/v1", "https://service.example/openrouter.ai", "", None, "https://[::1"):
        assert not wire.is_router(url)


# proxies ----------------------------------------------------------------------------------
def test_no_proxy_setting_of_the_environment_is_followed(monkeypatch, nothing_leaves):
    """A proxy reads all of a request over plain http, and the key with it."""
    monkeypatch.undo()
    with Service() as proxy, Service() as service:
        for name in ("http_proxy", "https_proxy", "all_proxy"):
            monkeypatch.setenv(name, proxy.url)
            monkeypatch.setenv(name.upper(), proxy.url)
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("NO_PROXY", raising=False)
        wire.post_json(service.url, BODY, KEY)
        wire.open_upstream("GET", service.url, {}, None).close()
        monkeypatch.setattr(wire.socket, "getaddrinfo", lambda *args, **more: (_ for _ in ()).throw(socket.gaierror(8, "unknown")))
        error = refused(wire.get_json, "https://service.example/v1", KEY)
    assert len(service.requests) == 2 and proxy.requests == []
    assert "proxy" in str(error)        # a machine that reaches others through a proxy alone is told why this does not work


# redirects --------------------------------------------------------------------------------
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_to_another_host_is_not_followed_and_the_key_does_not_go_there(status):
    with Service() as other, Service(lambda number, asked: (status, {"Location": f"{other.url}/chat?token=1"}, b"")) as service:
        for error in (refused(wire.post_json, service.url, BODY, KEY), refused(wire.get_json, service.url, KEY)):
            assert (error.status, error.kind) == (status, "refused")
            assert f"127.0.0.1:{other.port}/v1/chat" in str(error) and "token" not in str(error) and "follows no redirect" in str(error)
        assert other.requests == [] and len(service.requests) == 2


@pytest.mark.parametrize("to", ["/v1/models/vendor/model-y?blobs=true", "model-y?blobs=true", "{url}/models/vendor/model-y?blobs=true"])
def test_a_list_that_moved_within_its_own_host_is_followed_there(to):
    def answer(number, asked):
        return (307, {"Location": to.format(url=service.url)}, b"") if number == 0 else {"id": "vendor/model-y"}

    with Service(answer) as service:
        assert wire.get_json(service.url + "/models/vendor/model-x?blobs=true", KEY) == {"id": "vendor/model-y"}
    assert [asked.path for asked in service.requests] == ["/v1/models/vendor/model-x?blobs=true", "/v1/models/vendor/model-y?blobs=true"]
    assert {asked.header("Authorization") for asked in service.requests} == {f"Bearer {KEY}"}


@pytest.mark.parametrize("status, followed", [(307, True), (308, True), (301, False), (302, False), (303, False)])
def test_a_question_is_sent_on_within_its_host_only_where_it_stays_a_question(status, followed):
    with Service(lambda number, asked: {"ok": 1} if number else (status, {"Location": "/v1/other"}, b"")) as service:
        if followed:
            assert wire.post_json(service.url, BODY, KEY)[0] == {"ok": 1}
            assert (service.requests[1].method, service.requests[1].body, service.requests[1].path) == ("POST", BODY, "/v1/other")
        else:
            assert refused(wire.post_json, service.url, BODY, KEY).status == status and len(service.requests) == 1


@pytest.mark.parametrize("location", [None, "", "https://", "http://[::1", "ftp://127.0.0.1/", "\x01"])
def test_a_redirect_to_nowhere_is_refused(location):
    with Service(lambda number, asked: (302, {"Location": location} if location is not None else {}, b"")) as service:
        assert refused(wire.get_json, service.url).status == 302 and len(service.requests) == 1


def test_a_redirect_in_a_circle_ends():
    with Service(lambda number, asked: (302, {"Location": "/v1"}, b"")) as service:
        assert refused(wire.get_json, service.url).status == 302
    assert len(service.requests) == 4


# time -------------------------------------------------------------------------------------
HANGS = {
    "says nothing": lambda connection, raw: raw.ends.wait(raw.lasts),
    "sends its status line a letter at a time": lambda connection, raw: raw.drip(connection, b"HTTP/1.1 200 ", b"O"),
    "sends interim responses without end": lambda connection, raw: raw.drip(connection, b"", b"HTTP/1.1 100 Continue\r\n\r\n"),
    "sends one long header": lambda connection, raw: raw.drip(connection, b"HTTP/1.1 200 OK\r\nX-A: ", b"b"),
    "sends its response a space at a time": lambda connection, raw: raw.drip(connection, JSON + b"Content-Length: 90000\r\n\r\n", b" "),
    "sends a response that ends with the connection a space at a time": lambda connection, raw: raw.drip(connection, b"HTTP/1.0 200 OK\r\n\r\n", b" "),
    "sends the size of a chunk a digit at a time": lambda connection, raw: raw.drip(connection, STREAM, b"0"),
    "sends a refusal a letter at a time": lambda connection, raw: raw.drip(connection, b"HTTP/1.1 500 Oh\r\nContent-Length: 90000\r\n\r\n", b"x"),
    "stops in the middle of its response": lambda connection, raw: (connection.sendall(JSON + b'Content-Length: 90\r\n\r\n{"'), raw.ends.wait(raw.lasts)),
}


@pytest.mark.parametrize("how", HANGS)
def test_a_request_ends_when_its_time_is_up_whatever_the_service_does(how):
    with Raw(HANGS[how]) as raw:
        started = time.monotonic()
        error = refused(wire.post_json, raw.url, BODY, KEY, timeout=0.3)
        took = time.monotonic() - started
    assert 0.25 < took < 1.2, took
    assert (error.kind, error.status, error.maybe_billed) == ("timeout", 0, True) and "0.3 s" in str(error)


def test_a_service_that_never_finishes_the_secure_greeting_is_given_up_on():
    with Raw(lambda connection, raw: raw.ends.wait(raw.lasts)) as raw:
        started = time.monotonic()
        error = refused(wire.post_json, raw.url.replace("http://", "https://"), BODY, KEY, timeout=0.3)
    assert time.monotonic() - started < 1.2 and (error.kind, error.maybe_billed) == ("timeout", False)


def test_the_addresses_of_one_host_share_the_time_there_is(monkeypatch):
    """Four addresses that never answer. Each would wait as long as the system does when nothing held it to a share."""
    places, waited = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", n)) for n in range(1, 5)], []

    class Silent(socket.socket):
        def connect(self, place):
            waited.append(self.gettimeout())
            time.sleep(self.gettimeout())
            raise TimeoutError("timed out")

    monkeypatch.setattr(wire.socket, "getaddrinfo", lambda *args, **more: places)
    monkeypatch.setattr(wire.socket, "socket", Silent)
    started = time.monotonic()
    error = refused(wire.get_json, "https://service.example/v1", timeout=0.4)
    assert len(waited) == 4 and time.monotonic() - started < 1 and error.status == 0 and not error.maybe_billed


def test_no_clock_is_left_running_and_no_connection_is_left_open(recwarn):
    with Service() as service, Raw(HANGS["says nothing"]) as silent:
        wire.get_json(service.url)
        b"".join(wire.open_upstream("GET", service.url, {}, None).chunks())
        refused(wire.get_json, silent.url, timeout=0.1)
        refused(wire.get_json, f"http://127.0.0.1:{closed_port()}")
        assert [thread.name for thread in threading.enumerate() if thread.name.startswith("oiv-wire")] == []
        assert silent.hung_up.wait(0) or not silent.ends.is_set()
    assert [str(warning.message) for warning in recwarn if issubclass(warning.category, ResourceWarning)] == []


# connections that end early ---------------------------------------------------------------
def slam(connection) -> None:
    """Closes a connection the hard way, as a crash does."""
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


CUTS = {
    "before its first word": lambda connection, raw: None,
    "before its first word and hard": lambda connection, raw: slam(connection),
    "in its status line": lambda connection, raw: connection.sendall(b"HTTP/1.1 20"),
    "inside a stated length": lambda connection, raw: connection.sendall(JSON + b'Content-Length: 90\r\n\r\n{"a": 1}'),
    "between two chunks": lambda connection, raw: connection.sendall(STREAM + chunk(b'{"a": 1}')),
    "inside a chunk": lambda connection, raw: connection.sendall(STREAM + b'40\r\n{"a": 1}'),
}


@pytest.mark.parametrize("how", CUTS)
def test_an_answer_that_is_cut_off_is_never_taken_for_a_whole_one(how):
    with Raw(CUTS[how]) as raw:
        error = refused(wire.post_json, raw.url, BODY, KEY)
    assert (error.kind, error.status) == ("down", 0) and error.maybe_billed and "ry again" in str(error)


@pytest.mark.parametrize("ends", ["softly", "hard"])
def test_a_refusal_counts_even_where_its_message_breaks_off(ends):
    def serve(connection, raw):
        connection.sendall(b'HTTP/1.1 401 No\r\nContent-Length: 500\r\n\r\n{"error": "no such')
        time.sleep(0.1)
        if ends == "hard":
            slam(connection)

    with Raw(serve) as raw:
        error = refused(wire.post_json, raw.url, BODY, KEY)
    assert (error.status, error.kind, error.detail) == (401, "key", '{"error": "no such')


# certificates -----------------------------------------------------------------------------
@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    """A certificate for localhost that signs itself, made for these tests and thrown away with them."""
    folder = tmp_path_factory.mktemp("certificate")
    program = shutil.which("openssl")
    made = program and subprocess.run([program, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext",
                                       "subjectAltName=DNS:localhost", "-keyout", "key.pem", "-out", "cert.pem"], cwd=folder, capture_output=True)
    if not made or made.returncode:
        pytest.skip("this machine has no openssl to make a certificate with")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    return folder / "cert.pem", context


def test_a_certificate_this_machine_trusts_opens_a_secure_connection(certificate, monkeypatch):
    path, context = certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    with Service(context=context) as service:
        address = f"https://localhost:{service.port}/v1"
        assert wire.post_json(address, BODY, KEY)[0] == {"ok": True}
        with wire.open_upstream("POST", address, {"Authorization": f"Bearer {KEY}"}, b"{}") as upstream:
            assert b"".join(upstream.chunks()) == b'{"ok": true}'
    assert [asked.header("Host") for asked in service.requests] == [f"localhost:{service.port}"] * 2


def test_a_certificate_nobody_signed_gets_no_request(certificate, monkeypatch):
    _, context = certificate
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    with Service(context=context) as service:
        error = refused(wire.post_json, f"https://localhost:{service.port}/v1", BODY, KEY)
        assert service.requests == []
    assert (error.kind, error.status, error.maybe_billed) == ("refused", 0, False)
    assert "certificate this machine trusts" in str(error) and "no authority" in str(error)


def test_a_certificate_for_another_name_gets_no_request(certificate, monkeypatch):
    path, context = certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    with Service(context=context) as service:
        error = refused(wire.post_json, f"https://127.0.0.1:{service.port}/v1", BODY, KEY)
        assert service.requests == []
    assert error.kind == "refused" and "another name" in str(error)


ADVICE = {20: ("unable to get local issuer certificate", "SSL_CERT_FILE"), 10: ("certificate has expired", "clock"), 9: ("not yet valid", "clock"),
          62: ("Hostname mismatch", "another name"), 64: ("IP address mismatch", "another name"), 18: ("self-signed certificate", "no authority")}


@pytest.mark.parametrize("code", ADVICE)
def test_the_advice_for_a_certificate_follows_from_what_is_wrong_with_it(code, monkeypatch):
    words, advice = ADVICE[code]

    class Context:
        def wrap_socket(self, sock, server_hostname):
            error = ssl.SSLCertVerificationError(1, f"certificate verify failed: {words}")
            error.verify_code, error.verify_message = code, words
            raise error

    monkeypatch.setattr(wire, "_context", lambda: Context())
    with Service() as service:
        error = refused(wire.get_json, service.url.replace("http://", "https://"), KEY)
    assert words in str(error) and advice in str(error) and ("SSL_CERT_FILE" in str(error)) is (advice == "SSL_CERT_FILE")


def test_a_service_that_speaks_plain_http_where_https_was_asked_for_is_explained():
    with Service() as service:
        error = refused(wire.post_json, service.url.replace("http://", "https://"), BODY, KEY)
        assert service.requests == []
    assert (error.kind, error.status) == ("down", 0) and "no secure connection" in str(error)


def test_every_certificate_is_held_to_the_system_s_store():
    context = wire._context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert wire._context() is context       # read once, since reading the store takes longer than a request to this machine


# a request that is passed on --------------------------------------------------------------
def test_a_stream_is_passed_on_piece_by_piece_as_it_arrives():
    went_on = threading.Event()

    def serve(connection, raw):
        connection.sendall(STREAM + chunk(b"data: one\n\n"))
        if went_on.wait(raw.lasts):        # only once the first piece has come out at the other end
            connection.sendall(chunk(b"data: two\n\n") + chunk(b"data: [DONE]\n\n") + LAST)

    with Raw(serve) as raw, wire.open_upstream("POST", raw.url, {}, b"{}", timeout=2) as upstream:
        pieces = upstream.chunks()
        assert upstream.status == 200 and next(pieces) == b"data: one\n\n"
        went_on.set()
        assert b"".join(pieces) == b"data: two\n\ndata: [DONE]\n\n"


@pytest.mark.parametrize("status", [200, 400, 401, 429, 500])
def test_an_answer_of_any_status_is_passed_on_with_its_headers_and_its_body(status):
    body = b'{"error": {"message": "said as it is"}}'
    with Service(lambda number, asked: (status, {"Retry-After": "3", "X-Request-Id": "r-1"}, body)) as service:
        upstream = wire.open_upstream("POST", service.url + "/chat/completions", {}, b"{}")
        assert upstream.status == status and b"".join(upstream.chunks()) == body
    kept = {name: value for name, value in upstream.headers.items() if name not in ("server", "date")}
    assert kept == {"content-type": "application/json", "content-length": str(len(body)), "retry-after": "3", "x-request-id": "r-1"}


ENDS = {
    "with its connection": (b"HTTP/1.0 200 OK\r\n\r\ndata: one\n\n", b"data: one\n\n"),
    "at its stated length": (b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 4\r\n\r\nPear", b"Pear"),
    "before it begins": (b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n", b""),
}


@pytest.mark.parametrize("how", ENDS)
def test_an_answer_is_passed_on_however_it_ends(how):
    sent, body = ENDS[how]
    with Raw(lambda connection, raw: connection.sendall(sent)) as raw, wire.open_upstream("GET", raw.url, {}, None, timeout=2) as upstream:
        assert b"".join(upstream.chunks()) == body and list(upstream.chunks()) == []


def test_headers_meant_for_one_connection_are_not_passed_on():
    head = (b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\nConnection: close, X-Private\r\nX-Private: 1\r\n"
            b"Connection: X-Other\r\nX-Other: 2\r\nX-Folded: one\r\n two\r\n"
            b"Keep-Alive: timeout=5\r\nSet-Cookie: a=b\r\nVary: A\r\nVARY: B\r\nTrailer: X-T\r\nUpgrade: h2c\r\n\r\n")
    with Raw(lambda connection, raw: connection.sendall(head + LAST)) as raw, wire.open_upstream("GET", raw.url, {}, None) as upstream:
        assert upstream.headers == {"content-type": "text/event-stream", "x-folded": "one two", "vary": "A, B"}


def test_a_forwarded_request_carries_what_the_app_asked_for_and_nothing_about_its_user():
    app = {"authorization": f"Bearer {KEY}", "Content-Type": "application/json", "Accept": "text/event-stream", "X-Title": "OpenCode",
           "Host": "127.0.0.1:9", "User-Agent": "app/1.0 (someone's laptop)", "Cookie": "a=b", "Connection": "keep-alive, X-Hop", "X-Hop": "1",
           "Transfer-Encoding": "chunked", "Content-Length": "999", "Accept-Encoding": "gzip, br", "X-Forwarded-For": "10.0.0.7", "Forwarded": "for=10.0.0.7",
           "X-Stainless-OS": "MacOS", "Origin": "http://localhost:3000", "Referer": "http://localhost:3000/", "Expect": "100-continue", "TE": "trailers"}
    with Service() as service:
        b"".join(wire.open_upstream("POST", service.url + "/chat/completions", app, b'{"stream": true}').chunks())
    asked, = service.requests
    assert asked.raw == b'{"stream": true}' and {name.lower(): value for name, value in asked.headers.items()} == {
        "authorization": f"Bearer {KEY}", "content-type": "application/json", "accept": "text/event-stream", "x-title": "OpenCode",
        "host": f"127.0.0.1:{service.port}", "user-agent": "open-inference-verifier", "accept-encoding": "identity", "content-length": "16"}


def test_a_forwarded_redirect_is_passed_on_and_not_followed():
    with Service() as other, Service(lambda number, asked: (307, {"Location": other.url}, b"")) as service:
        with wire.open_upstream("POST", service.url, {"Authorization": f"Bearer {KEY}"}, b"{}") as upstream:
            assert (upstream.status, upstream.headers["location"]) == (307, other.url)
        assert other.requests == []


def test_closing_a_stream_early_closes_the_connection():
    def serve(connection, raw):
        connection.sendall(STREAM + chunk(b"data: one\n\n"))
        raw.wait_for_the_client_to_hang_up(connection)

    for how in ("closed", "left", "never read"):
        with Raw(serve) as raw:
            upstream = wire.open_upstream("POST", raw.url, {}, b"{}")
            if how == "closed":
                assert next(upstream.chunks()) == b"data: one\n\n"
                upstream.close()
            elif how == "left":
                for piece in upstream.chunks():
                    break
            upstream.close()
            upstream.close()        # closing twice is no trouble
            assert raw.hung_up.wait(1), how
            assert list(upstream.chunks()) == []


@pytest.mark.parametrize("secure", [False, True])
def test_a_stream_can_be_closed_from_another_thread_while_it_is_waited_for(secure, certificate, monkeypatch):
    path, context = certificate
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    got, first = [], threading.Event()

    def read():
        try:
            for piece in upstream.chunks():
                got.append(piece)
                first.set()
            got.append("ended")
        except Exception as error:
            got.append(error)

    def serve(connection, raw):
        connection.sendall(STREAM + chunk(b"data: one\n\n"))
        raw.wait_for_the_client_to_hang_up(connection)

    with Raw(serve, context=context if secure else None) as raw:
        upstream = wire.open_upstream("POST", raw.url.replace("127.0.0.1", "localhost"), {}, b"{}")
        reader = threading.Thread(target=read)
        reader.start()
        assert first.wait(2)
        started = time.monotonic()
        upstream.close()
        reader.join(2)
        assert not reader.is_alive() and time.monotonic() - started < 1 and raw.hung_up.wait(1)
    assert got == [b"data: one\n\n", "ended"]


STREAM_CUTS = {
    "between two chunks": STREAM + chunk(b"data: one\n\n"), "inside a chunk": STREAM + b"40\r\ndata: one\n\n",
    "inside a stated length": b"HTTP/1.1 200 OK\r\nContent-Length: 90\r\n\r\ndata: one\n\n",
}


@pytest.mark.parametrize("how", STREAM_CUTS)
def test_a_stream_that_is_cut_gives_what_came_and_then_says_so(how):
    got = []
    with Raw(lambda connection, raw: connection.sendall(STREAM_CUTS[how])) as raw:
        upstream = wire.open_upstream("POST", raw.url, {"Authorization": f"Bearer {KEY}"}, b"{}")
        error = refused(lambda: [got.append(piece) for piece in upstream.chunks()])
    assert b"".join(got) == b"data: one\n\n" and (error.kind, error.status) == ("down", 0) and "before it sent its whole response" in str(error)


def test_a_stream_may_last_longer_than_its_time_limit_and_may_not_fall_silent_for_as_long():
    def serve(connection, raw):
        connection.sendall(STREAM)
        for _ in range(6):
            time.sleep(0.1)
            connection.sendall(chunk(b"data: one\n\n"))
        raw.wait_for_the_client_to_hang_up(connection)

    got = []
    with Raw(serve) as raw:
        started = time.monotonic()
        upstream = wire.open_upstream("POST", raw.url, {}, b"{}", timeout=0.3)
        error = refused(lambda: [got.append(piece) for piece in upstream.chunks()])
        assert 0.6 < time.monotonic() - started < 2 and raw.hung_up.wait(1)
    assert b"".join(got) == b"data: one\n\n" * 6 and (error.kind, error.maybe_billed) == ("timeout", True) and "0.3 s" in str(error)


def test_time_a_reader_takes_between_two_pieces_does_not_count_against_the_service():
    def serve(connection, raw):
        connection.sendall(STREAM + chunk(b"data: one\n\n"))
        connection.sendall(chunk(b"data: two\n\n") + LAST)

    with Raw(serve) as raw, wire.open_upstream("POST", raw.url, {}, b"{}", timeout=0.2) as upstream:
        got = b""
        for piece in upstream.chunks():
            got += piece
            time.sleep(0.4)
    assert got == b"data: one\n\ndata: two\n\n"


@pytest.mark.parametrize("how", ["says nothing", "sends its status line a letter at a time", "sends interim responses without end", "sends one long header"])
def test_a_forwarded_request_that_gets_no_answer_in_time_is_an_error(how):
    with Raw(HANGS[how]) as raw:
        started = time.monotonic()
        error = refused(wire.open_upstream, "POST", raw.url, {"Authorization": f"Bearer {KEY}"}, b"{}", timeout=0.3)
    assert time.monotonic() - started < 1.2 and (error.kind, error.status) == ("timeout", 0)


def test_a_forwarded_request_that_reaches_nobody_is_an_error():
    error = refused(wire.open_upstream, "POST", f"http://127.0.0.1:{closed_port()}/v1", {"Authorization": f"Bearer {KEY}"}, b"{}")
    assert (error.kind, error.status) == ("down", 0)


@pytest.mark.parametrize("headers", [{"Authorization": f"Bearer {KEY}\r\nX-Other: 1"}, {"Authorization": KEY + "\u4f60"}, {"A B": KEY}])
def test_a_forwarded_header_http_cannot_carry_is_refused_without_being_shown(headers):
    with Service() as service:
        error = refused(wire.open_upstream, "POST", service.url, headers, b"{}")
    assert error.kind == "refused" and service.requests == []


def test_a_forwarded_method_is_one_word():
    with Service() as service:
        assert refused(wire.open_upstream, "GET /other HTTP/1.1\r\nX:", service.url, {}, None).kind == "refused" and service.requests == []
        with wire.open_upstream("DELETE", service.url, {}, None) as upstream:
            assert upstream.status == 200


def test_a_repr_shows_no_key():
    with Service() as service, wire.open_upstream("POST", service.url, {"Authorization": f"Bearer {KEY}"}, b"{}") as upstream:
        assert not shown_of(KEY, repr(upstream))
