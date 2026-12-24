"""Services on this machine for the tests of wire.py and ask.py, each on a port the system picks.

`Service` answers over HTTP with whatever a test tells it to. `Host` is one that answers chat questions, counts
tokens and bills for them. `Raw` hands each connection to a function, for answers no HTTP library would send.
"""
from __future__ import annotations

import json
import math
import random
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from oiv.questions import core, from_lists

KEY = "made-up-key-5f2c9a7d41"      # it has no telling shape, so only the code under test can keep it out of sight


def shown_of(key: str, text: str, least: int = 6) -> list[str]:
    """Every piece of a key, of at least so many characters, that a text shows."""
    return [key[i:i + least] for i in range(len(key) - least + 1) if key[i:i + least] in text]


@dataclass
class Asked:
    """One request as a service received it."""
    method: str
    path: str
    headers: dict[str, str]
    raw: bytes
    at: float = field(default_factory=time.monotonic)

    @property
    def body(self):
        return json.loads(self.raw)

    def header(self, name: str) -> str | None:
        return next((value for key, value in self.headers.items() if key.lower() == name.lower()), None)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _serve(self):
        service = self.server.service
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with service.lock:
            asked = Asked(self.command, self.path, dict(self.headers), raw)
            service.requests.append(asked)
            number = len(service.requests) - 1
            service.now += 1
            service.most_at_once = max(service.most_at_once, service.now)
        try:
            given = service.answer(number, asked)
        finally:
            with service.lock:
                service.now -= 1
        status, headers, body = given if isinstance(given, tuple) else (200, {}, given)
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for name, value in {"Content-Type": "application/json", "Content-Length": str(len(body)), **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = _serve

    def log_message(self, *args):
        pass


class _Server(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 64

    def handle_error(self, request, client_address):
        """A client that hangs up early is part of many tests, so nothing is printed for it."""


class Service:
    """Answers with what `answer(number, asked)` gives: a body, or a status, headers and a body. The first request is number 0."""

    def __init__(self, answer=None, context: ssl.SSLContext | None = None, address: str = "127.0.0.1"):
        if answer is not None:
            self.answer = answer
        self.requests: list[Asked] = []
        self.lock, self.now, self.most_at_once = threading.Lock(), 0, 0
        server = type("_Server6", (_Server,), {"address_family": socket.AF_INET6}) if ":" in address else _Server
        self._server = server((address, 0), _Handler)
        if context is not None:
            self._server.socket = context.wrap_socket(self._server.socket, server_side=True, do_handshake_on_connect=False)
        self._server.service = self
        self.port = self._server.server_address[1]
        at = f"[{address}]" if ":" in address else address
        self.url = f"{'https' if context else 'http'}://{at}:{self.port}/v1"

    def answer(self, number: int, asked: Asked):
        return {"ok": True}

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()
        return self

    def __exit__(self, *_):
        self._server.shutdown()
        self._server.server_close()


class Host(Service):
    """A host that answers chat questions the way the router passes them on.

    It counts a token for every four characters or part of them, puts `template` tokens around a prompt, uses up the tokens
    it is allowed when `long` is set, and bills what it counted at its own price. `bend(number, asked)` can give another
    answer in place of the good one, and returns None where it has none to give.
    """

    def __init__(self, price: tuple[float, float] = (2e-6, 6e-6), template: int = 9, long: bool = False, wait: float = 0.0, **more):
        super().__init__(**more)
        self.price, self.template, self.long, self.wait = price, template, long, wait
        self.bend = lambda number, asked: None
        self.states_cost = True
        self.billed = 0.0

    def answer(self, number: int, asked: Asked):
        if self.wait:
            time.sleep(self.wait)
        bent = self.bend(number, asked)
        return bent if bent is not None else self.good(number, asked)

    def good(self, number: int, asked: Asked, text: str = "Rake", **more) -> dict:
        """A whole answer, billed."""
        body = asked.body
        prompt = "".join(message["content"] for message in body["messages"])
        pt = self.template + math.ceil(len(prompt) / 4)
        ct = body["max_tokens"] if self.long else min(2, body["max_tokens"])
        cost = pt * self.price[0] + ct * self.price[1]
        with self.lock:
            self.billed += cost
        usage = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct, "completion_tokens_details": {"reasoning_tokens": 0}}
        if self.states_cost:
            usage["cost"] = cost
        choice = {"index": 0, "finish_reason": "length" if self.long else "stop", "message": {"role": "assistant", "content": text}}
        if body.get("logprobs"):
            choice["logprobs"] = {"content": [token("R", -0.1, ("R", -0.1), ("S", -2.5)), token("ake", -0.01, ("ake", -0.01)),
                                              token("", -0.2, ("", -0.2)), token("!", -0.3, ("!", -0.3))]}
        return {"id": f"gen-{number}", "object": "chat.completion", "created": 1_800_000_000, "model": "vendor/model-x-1017", "provider": "Alpha",
                "system_fingerprint": "fp-1", "choices": [choice], "usage": usage, **more}


def token(text, logprob, *top) -> dict:
    """One place of an answer as hosts send it."""
    return {"token": text, "logprob": logprob, "bytes": None, "top_logprobs": [{"token": t, "logprob": v, "bytes": None} for t, v in top]}


def refusal(status: int, message: str, headers: dict | None = None, **more) -> tuple[int, dict, bytes]:
    """A refusal in the form most services give it."""
    return status, headers or {}, json.dumps({"error": {"message": message, "code": status, **more}}).encode()


class Model(Host):
    """A host that runs a made-up model of its own. The model answers any question, always with the same taste, and it
    writes new questions when it is asked to. Another `taste` is another model."""

    WORDS = ("Lamp", "Rope", "Bell", "Kettle", "Basket", "Ladder", "Bucket", "Candle", "Blanket", "Hammer", "Whistle", "Saddle")

    def __init__(self, taste: int = 1, probabilities: bool = True, **more):
        super().__init__(**more)
        self.taste, self.probabilities, self.rng = taste, probabilities, random.Random(1000 + taste)

    def liked(self, question: str) -> tuple[list[str], list[float]]:
        """The few words this model says to a question, and how often it says each of them."""
        rng = random.Random(f"{self.taste} {question}")
        return rng.sample(self.WORDS, 4), [0.55, 0.25, 0.15, 0.05]

    def good(self, number: int, asked: Asked, **more) -> dict:
        question = asked.body["messages"][-1]["content"]
        writes = re.match(r"Write (\d+) (short requests|openings)", question)
        if writes:
            made = from_lists(int(writes[1]), int(writes[1]), number)
            texts = [core(q["text"]) for q in made.tests["w" if writes[2] == "short requests" else "c"]["questions"]]
            return super().good(number, asked, text="\n".join(texts))
        words, shares = self.liked(question)
        with self.lock:
            said = " ".join(self.rng.choices(words, shares)[0] for _ in range(1 if question.endswith("one word.") else 6))
        answer = super().good(number, asked, text=said)
        if self.probabilities and asked.body.get("logprobs"):
            with self.lock:
                listed = [(word, math.log(share) + self.rng.uniform(-0.01, 0.01)) for word, share in zip(words, shares)]
            answer["choices"][0]["logprobs"] = {"content": [token(*listed[0], *listed)]}
        return answer


class Raw:
    """A listener on this machine that hands each connection to a function.

    It lets go of every connection after `lasts` seconds, so that a client with no limit of its own still comes back.
    """

    def __init__(self, serve, lasts: float = 2.5, context: ssl.SSLContext | None = None):
        self._serve, self.ends, self.lasts, self._context = serve, threading.Event(), lasts, context
        self._listener = socket.socket()
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(16)
        self._listener.settimeout(0.02)
        self.port = self._listener.getsockname()[1]
        self.url = f"{'https' if context else 'http'}://127.0.0.1:{self.port}/v1"
        self.requests: list[bytes] = []
        self.hung_up = threading.Event()        # set once a client closed its end of a connection

    def _accept(self):
        while not self.ends.is_set():
            try:
                connection, _ = self._listener.accept()
            except OSError:
                continue
            threading.Thread(target=self._one, args=(connection,), daemon=True).start()

    def _one(self, connection):
        try:
            connection.settimeout(self.lasts)
            if self._context is not None:
                connection = self._context.wrap_socket(connection, server_side=True)
            self.requests.append(self._request(connection))
            self._serve(connection, self)
        except OSError:
            self.hung_up.set()
        finally:
            connection.close()

    @staticmethod
    def _request(connection) -> bytes:
        """One request, read to the end of its body."""
        got = b""
        while b"\r\n\r\n" not in got:
            piece = connection.recv(65536)
            if not piece:
                return got
            got += piece
        head, _, body = got.partition(b"\r\n\r\n")
        length = re.search(rb"(?i)content-length: (\d+)", head)
        while length and len(body) < int(length[1]):
            piece = connection.recv(65536)
            if not piece:
                break
            body += piece
        return head + b"\r\n\r\n" + body

    def drip(self, connection, first: bytes, piece: bytes, every: float = 0.02) -> None:
        """Sends a start, then the same small piece again and again."""
        connection.sendall(first)
        started = time.monotonic()
        while not self.ends.is_set() and time.monotonic() - started < self.lasts:
            connection.sendall(piece)
            time.sleep(every)

    def wait_for_the_client_to_hang_up(self, connection) -> bool:
        """True once the client closed its end. False when it has not within `lasts` seconds."""
        try:
            closed = connection.recv(1) == b""
        except TimeoutError:
            return False
        except OSError:
            closed = True
        if closed:
            self.hung_up.set()
        return closed

    def __enter__(self):
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.ends.set()
        self._listener.close()


def chunk(piece: bytes) -> bytes:
    """A piece of a body as HTTP sends it when the length of the whole is not known."""
    return f"{len(piece):x}\r\n".encode() + piece + b"\r\n"


STREAM = b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
LAST = b"0\r\n\r\n"
