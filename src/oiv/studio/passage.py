"""Carries a program's calls to the router and brings the answers back, piece by piece.

A program such as OpenCode is given this studio's address in place of the router's. The gate
decides about each call before it goes out. What the router answers is handed on as it
arrives, byte for byte, and a program that hangs up ends its call at the router too.
"""
from __future__ import annotations

import json
import time
from typing import Callable

import anyio
from anyio import CapacityLimiter, create_task_group, to_thread

from oiv.gate import CALLS, STOPPED, Gate, Reading, Refused, form_of, key_of, refusal
from oiv.wire import WireError

AT = "/v1"  # where the studio answers in the router's place
LARGEST = 100_000_000  # bytes of one call
AT_ONCE = 100  # calls on their way at the same time
STATUS = {"key": 401, "credit": 402, "limit": 429, "timeout": 504}  # how the ways a router can fail are told to a program
OWN = {"server", "date", "alt-svc", "strict-transport-security"}  # headers that hold for the router's server and not for this one
NO_KEY = "This call came without a key. Add your OpenRouter key in the program that sent it."
NOT_YET = "Open Inference Verifier is still reading its files. Send this again in a moment."
TOO_LONG = "OIV cannot pass on a call this long."


class Passage:
    def __init__(self, gate: Gate, ready: Callable[[], bool]):
        self.gate, self.ready, self._limit = gate, ready, None

    async def _run(self, work, *given):
        """Work that waits, on a thread that no page of the studio needs."""
        self._limit = self._limit or CapacityLimiter(AT_ONCE)
        return await to_thread.run_sync(work, *given, limiter=self._limit)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return
        body = await _body(receive)
        if body is None:
            return await _say(send, *refusal(TOO_LONG, 413))
        address = (scope.get("raw_path") or scope["path"].encode()).decode("latin-1")
        path, query = address[len(AT):], scope["query_string"].decode("latin-1")
        headers = {name.decode("latin-1"): value.decode("latin-1") for name, value in scope["headers"]}
        if not self.ready():
            return await _say(send, *refusal(NOT_YET, 503, again=True))
        if form_of(path) == CALLS and not key_of(headers):
            return await _say(send, *refusal(NO_KEY, 401))
        connection = _Connection(receive)
        async with create_task_group() as group:
            group.start_soon(connection.watch)
            await self._carry(connection, send, scope["method"], path, query, headers, body)
            group.cancel_scope.cancel()

    async def _carry(self, connection: _Connection, send, method: str, path: str, query: str, headers: dict, body: bytes) -> None:
        try:
            call = await self._run(self.gate.admit, path, body, headers)
        except Refused as held:
            return await _say(send, *refusal(str(held), held.status))
        if connection.gone:  # it left while the host was asked, so nobody waits for this answer
            if call.path == CALLS or call.model:
                await self._run(lambda: self.gate.keep(call, STOPPED, dollars=0.0, why="The program hung up before OIV sent this call."))
            return
        try:
            upstream = await self._run(self.gate.open, call, method, query, headers)
        except WireError as error:
            return await _say(send, *refusal(str(error), STATUS.get(error.kind, 502), again=True))
        await connection.holds(upstream)
        reading, trouble = Reading("event-stream" in upstream.headers.get("content-type", "")), ""
        try:
            hand_on = self._stream if reading.stream else self._whole
            trouble = await hand_on(connection, send, upstream, reading)
        finally:
            with anyio.CancelScope(shield=True):
                await self._run(upstream.close)
                await self._run(self.gate.ended, call, upstream.status, reading, not connection.gone, key_of(headers), trouble)

    async def _stream(self, connection: _Connection, send, upstream, reading: Reading) -> str:
        """Hands on each piece when it comes. Returns why the answer broke off, or nothing."""
        await send({"type": "http.response.start", "status": upstream.status, "headers": _headers(upstream.headers)})
        pieces, trouble = iter(upstream.chunks()), ""
        while not connection.gone:
            try:
                piece = await self._run(next, pieces, None)
            except WireError as error:
                trouble = "" if connection.gone else str(error)
                break
            if piece is None:
                break
            reading.add(piece)
            await send({"type": "http.response.body", "body": piece, "more_body": True})
        await send({"type": "http.response.body", "body": _broken(trouble) if trouble else b""})
        return trouble

    async def _whole(self, connection: _Connection, send, upstream, reading: Reading) -> str:
        """An answer that is no stream is handed on once all of it is there."""
        try:
            whole = await self._run(lambda: b"".join(upstream.chunks()))
        except WireError as error:
            if not connection.gone:
                await _say(send, *refusal(str(error), 502, again=True))
            return str(error)
        reading.add(whole)
        await _say(send, upstream.status, {name: value for name, value in upstream.headers.items() if name != "content-length"}, whole)
        return ""


class _Connection:
    """The line to the program. It notices when the program hangs up and ends the call at the router then."""

    def __init__(self, receive):
        self._receive, self.gone, self._upstream = receive, False, None

    async def watch(self) -> None:
        while (await self._receive())["type"] != "http.disconnect":
            pass
        self.gone = True
        if self._upstream is not None:
            await to_thread.run_sync(self._upstream.close)

    async def holds(self, upstream) -> None:
        self._upstream = upstream
        if self.gone:
            await to_thread.run_sync(upstream.close)


async def _body(receive) -> bytes | None:
    """All a program sent, or None when it is more than is passed on."""
    pieces, length = [], 0
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return b"".join(pieces)
        pieces.append(message.get("body", b""))
        length += len(pieces[-1])
        if length > LARGEST:
            return None
        if not message.get("more_body"):
            return b"".join(pieces)


def _headers(headers: dict[str, str]) -> list[tuple[bytes, bytes]]:
    """Headers as the server takes them. One it would refuse is mended, and those that speak of the router's own server are left out."""
    plain = {name: "".join(letter for letter in value if letter == "\t" or " " <= letter != "\x7f").strip() for name, value in headers.items()}
    return [(name.encode("latin-1"), value.encode("latin-1", "replace")) for name, value in plain.items() if name.lower() not in OWN]


async def _say(send, status: int, headers: dict[str, str], body: bytes) -> None:
    await send({"type": "http.response.start", "status": status, "headers": _headers({**headers, "content-length": str(len(body))})})
    await send({"type": "http.response.body", "body": body})


def _broken(words: str) -> bytes:
    """The end of a stream that broke off, in the form the router itself gives it. It starts on a line of its own."""
    piece = {"id": "broken-off", "object": "chat.completion.chunk", "created": int(time.time()), "error": {"code": 502, "message": words},
             "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error", "native_finish_reason": "error"}]}
    return b"\n\ndata: " + json.dumps(piece).encode() + b"\n\ndata: [DONE]\n\n"
