"""Runs a program that somebody else wrote, as one more mechanism of an authentication.

The config names the program. It gets the texts of responses, so it runs without a network, with
none of the variables OIV was started with, and in a folder that goes away with it. It gives back
numbers, and OIV takes nothing else from it. This module opens no connection itself.

For each response a program gives one factor for Differs, and one for Matches where it can. OIV
multiplies each kind up and stops at the program's own line. With the claimed model the first
factor has to average 1 at most, whatever the earlier responses were. OIV cannot see that from
outside. It refuses what it can see, such as a program that looks ahead.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import weakref
from contextlib import contextmanager, suppress
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterator

from oiv import guide
from oiv.config import Program
from oiv.evidence import LINE
from oiv.home import Home, write_private
from oiv.pipeline import _model
from oiv.redact import redact
from oiv.verify import DIFFERS, MATCH, NOT_ENOUGH, OTHER, RAN_OUT, SAME, Part

METHOD = "program"
HIGHEST = 1_000_000  # the largest factor for one response
HAIR = 1e-9  # how far a factor may move between two calls, as a part of itself
MEGABYTES = 4  # the most a program may write
WORDS = 120  # characters of its own words in an error
TICK = 0.02  # seconds between two looks at the clock
FOLDER, STALE = ".program-", 86_400  # how its folder starts, and the seconds after which no run can still use one
LOCALE = "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"
# The rules of macOS, where the last one that fits wins. A program reaches no network and hands no address to a browser. It
# writes to the folder of its run alone. It reads nothing in OIV's data folder, which holds the keys, and nothing beside the config.
_RULES = ('(version 1)(allow default)(deny network*)(deny lsopen)(deny appleevent-send)'
          '(deny file-write*)(allow file-write* (subpath (param "RUN")) (literal "/dev/null"))'
          '(deny file-read-data (subpath (param "OIV")) (subpath (param "CONFIG")))(allow file-read-data (subpath (param "RUN")))')
# What shuts a program off, by system, for the folder of a run, the data folder and the folder of the config, each by its real path.
# On Linux it is a network and a set of processes of its own, and every process of that set ends with the program.
_WAYS = {
    "darwin": lambda run, data, config: ("/usr/bin/sandbox-exec", "-D", f"RUN={run}", "-D", f"OIV={data}", "-D", f"CONFIG={config}", "-p", _RULES),
    "linux": lambda run, data, config: ("unshare", "--user", "--map-root-user", "--net", "--pid", "--fork", "--kill-child"),
}


class NotRun(RuntimeError):
    """A program did not run, or OIV does not take what it said. The message is one sentence for a reader."""


def spelled(program: Program, model: str | None) -> str | None:
    """How the config spells a model that a program judges, or None for another one. Names match the way they do in the library."""
    same = [one for one in program.models if _model(one) == _model(model)]
    return model if model in same else next(iter(same), None)


def reads(program: Program, copies: list[dict]) -> list[int]:
    """The places of the responses that hold what a program needs, counted from 0."""
    return [place for place, copy in enumerate(copies) if {"text", *program.needs} <= guide.holds(copy)]


def judge(home: Home, config: Path, program: Program, model: str, copies: list[dict], line: float | None, stopped: Callable[[], bool],
          before: dict | None = None) -> Part:
    """What a program of this config makes of the copies of responses, given in the order they count. `line` is its own line, which
    a note has not, and `before` is its earlier part."""
    name, end = program.name, time.monotonic() + 60 * program.minutes
    closed = [os.path.realpath(folder) for folder in (home.path, config.parent)]

    def go_on() -> None:
        if stopped():
            raise NotRun(f"Somebody stopped {name}.")
        if time.monotonic() > end:
            raise NotRun(f"{name} took longer than {program.minutes:g} minute{'' if program.minutes == 1 else 's'}, so OIV stopped it.")

    places, old = reads(program, copies), before["detail"] if before else None
    if not places:
        raise NotRun(f"No response here holds what {name} needs.")
    command = _command(program)
    files = [Path(path) for path in (*filter(os.path.isfile, command), *program.files)]
    if inside := next((path for path in files if any(path.resolve().is_relative_to(folder) for folder in closed)), None):
        raise NotRun(f"OIV lets no program read its data folder or the folder of its config, so move {inside.name} out of there to run {name}.")
    hashes = [_hash(path, name, go_on) for path in files]
    if old and (hashes != old["hashes"] or places[:len(old["places"])] != old["places"]):
        raise NotRun(f"{name} changed since its first run on these responses, so OIV cannot go on with it.")
    shut, lines = _shut(name), [_line(n, copies[place], program.needs) for n, place in enumerate(places, start=1)]
    called = spelled(program, model)  # the name in a session comes from a file, so it could read like an option
    call = lambda folder: [*shut(folder, *closed), *command, called]
    said = _said(home, name, call, lines, go_on)
    if at := _moved(said, _said(home, name, call, lines[:(len(lines) + 1) // 2], go_on)):
        raise NotRun(f"{name} gives line {at} another number when later lines are missing, so it looked ahead.")
    if old and (at := _moved(said, list(zip(old["differs"], old["matches"] or [None] * len(old["differs"]))))):
        raise NotRun(f"{name} gives line {at} another number than in its first run.")

    outcome, trail = _reading(said, line or LINE)
    read = len(trail)
    differs, matches = map(list, zip(*said[:read]))
    return Part(METHOD, outcome if line or outcome == NOT_ENOUGH else {DIFFERS: OTHER, MATCH: SAME}[outcome], trail[-1], line or LINE, "points", read,
                {"hashes": hashes, "places": places[:read], "trail": trail, "differs": differs, "matches": None if None in matches else matches},
                RAN_OUT if outcome == NOT_ENOUGH else "")


def _reading(said: list[tuple[float, float | None]], line: float) -> tuple[str, list[float]]:
    """What a program finds up to its line, and where its pointer stood after each response. The pointer stands on the stronger side,
    where a number under 1 does not move it. Differs goes first."""
    trail, differs, matches = [], 0.0, 0.0
    for one, other in said:
        differs, matches = differs + 10 * math.log10(one), -math.inf if other is None else matches + 10 * math.log10(other)
        if differs >= line:
            return DIFFERS, [*trail, -differs]
        trail.append(matches if matches > max(0.0, differs) else 0.0 - max(0.0, differs))
        if matches >= line:
            return MATCH, trail
    return NOT_ENOUGH, trail


# what it gets -------------------------------------------------------------------------------
def _line(n: int, copy: dict, needs: tuple[str, ...]) -> dict:
    """One response as a program reads it, with what it needs and nothing more."""
    line = {"n": n, "prompt_id": copy.get("question"), "prompt": copy["prompt"] if "prompt" in needs else None, "response": copy["response"]}
    if "request" in needs:
        line["settings"] = copy["settings"]
    if "seed" in needs:
        line["seed"] = copy["settings"]["seed"]
    calls = copy.get("steps") or []  # a message of a coding session takes several calls, which count together
    if "prompt_count" in needs:
        line["prompt_tokens"] = sum(call.get(kind) or 0 for call in calls for kind in ("input", "cache_read", "cache_write")) if calls else copy["prompt_tokens"]
    if "response_count" in needs:
        line["completion_tokens"] = sum(call.get("output") or 0 for call in calls) if calls else copy["completion_tokens"]
    return line


def _command(program: Program) -> list[str]:
    """How the config calls it, with the place of its file written out."""
    path = shutil.which(program.run[0])
    if path is None:
        file = Path(program.run[0])
        if file.is_file():
            raise NotRun(f"OIV cannot start {file.name}, the program behind {program.name}, since it is not executable.")
        raise NotRun(f"OIV cannot find {file.name}, the program behind {program.name}.")
    return [os.path.abspath(path), *program.run[1:]]


def _hash(path: Path, name: str, go_on: Callable[[], None]) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as file:
            while piece := file.read(1 << 20):
                digest.update(piece)
                go_on()  # the weights of a model take a while
    except OSError:
        raise NotRun(f"OIV cannot read {path.name}, which {name} needs.") from None
    return digest.hexdigest()


@lru_cache(maxsize=None)
def _shut(name: str) -> Callable[..., tuple[str, ...]]:
    """What stands in front of a call to shut it off, for the three folders. It is tried once with a harmless command."""
    way = _WAYS.get(sys.platform)
    with suppress(OSError, subprocess.TimeoutExpired):
        if way and subprocess.run([*way("/", "/", "/"), "true"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10).returncode == 0:
            return way
    raise NotRun(f"OIV cannot shut {name} off from the network on this system, so it does not run it.")


# the call -----------------------------------------------------------------------------------
def _said(home: Home, name: str, call: Callable[[Path], list[str]], lines: list[dict], go_on: Callable[[], None]) -> list[tuple[float, float | None]]:
    """The factors of one call, for each line one for Differs and one for Matches. `call` gives the command for a folder."""
    with _folder(home, name) as folder:
        path = folder / "responses.jsonl"
        write_private(path, "".join(json.dumps(line) + "\n" for line in lines))
        return _numbers(name, _run(name, [*call(folder), str(path)], folder, go_on), len(lines))


@contextmanager
def _folder(home: Home, name: str) -> Iterator[Path]:
    """A folder its owner alone can read, which goes away again. One that a crash left behind goes with it."""
    try:
        home.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        for old in home.path.glob(f"{FOLDER}*"):
            if time.time() - old.stat().st_mtime > STALE:
                shutil.rmtree(old, ignore_errors=True)
        with tempfile.TemporaryDirectory(prefix=FOLDER, dir=home.path) as made:
            yield Path(os.path.realpath(made))  # the rules of macOS hold for real paths alone
    except OSError as error:
        raise NotRun(f"OIV cannot make or empty a folder for {name} in {home.path} ({error.strerror}).") from None


def _run(name: str, command: list[str], folder: Path, go_on: Callable[[], None]) -> bytes:
    """What a program writes to its output. It ends with everything it started, at the latest when OIV itself ends."""
    variables = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(folder), "TMPDIR": str(folder), "LC_ALL": LOCALE}
    try:
        ran = subprocess.Popen(command, cwd=folder, env=variables, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    except OSError as error:
        raise NotRun(f"OIV cannot start the program behind {name} ({error.strerror}).") from None
    end = weakref.finalize(ran, _end, ran.pid)
    said = {ran.stdout: bytearray(), ran.stderr: bytearray()}
    with ran, selectors.DefaultSelector() as ready:
        try:
            for pipe in said:
                ready.register(pipe, selectors.EVENT_READ)
            over = found = False
            while found or not over:  # a child it left behind can hold the pipes open
                over = ran.poll() is not None
                found = ready.select(0 if over else TICK)
                for key, _ in found:
                    piece = os.read(key.fd, 1 << 16)
                    said[key.fileobj] += piece
                    if not piece:
                        ready.unregister(key.fileobj)
                if sum(map(len, said.values())) > MEGABYTES * 1_000_000:
                    raise NotRun(f"{name} wrote more than {MEGABYTES} MB, so OIV stopped it.")
                go_on()
        finally:
            end()
    if ran.returncode:
        how, words = f"with status {ran.returncode}" if ran.returncode > 0 else f"by signal {-ran.returncode}", _last(said[ran.stderr])
        raise NotRun(f"{name} ended {how}{f' and wrote “{words}”' if words else ''}.")
    return bytes(said[ran.stdout])


def _end(group: int) -> None:
    with suppress(ProcessLookupError, PermissionError):  # PermissionError is what macOS says once all of them ended
        os.killpg(group, signal.SIGKILL)


def _last(said: bytes) -> str:
    """The last line of its error output, shortened and with no secret in it."""
    line = next((line for line in reversed(said.decode("utf-8", "replace").split("\n")) if line.strip()), "")
    line = "".join(letter for letter in redact(line[:10_000].strip()) if letter.isprintable())
    return line if len(line) <= WORDS else line[:WORDS].rstrip() + "…"


# what it says -------------------------------------------------------------------------------
def _numbers(name: str, said: bytes, count: int) -> list[tuple[float, float | None]]:
    """The factors a program wrote, in the order of its lines."""
    given = {}
    for line in filter(bytes.strip, said.split(b"\n")):
        try:
            held = json.loads(line.decode("utf-8"))
            n, factors = held["n"], [held["differs"], *([held["matches"]] if "matches" in held else [])]
        except (ValueError, TypeError, KeyError, RecursionError):
            n = None
        if type(n) is not int:
            raise NotRun(f"{name} wrote a line that is no JSON object with n and differs.")
        if not 1 <= n <= count:
            raise NotRun(f"{name} spoke of line {n}, which it did not get.")
        if n in given:
            raise NotRun(f"{name} spoke of line {n} twice.")
        if any(type(factor) not in (int, float) or not 0 < factor <= HIGHEST for factor in factors):
            raise NotRun(f"{name} gave line {n} a number that is not over 0 and at most {HIGHEST:,}.")
        given[n] = [float(factor) for factor in factors]
    if missing := next((n for n in range(1, count + 1) if n not in given), None):
        raise NotRun(f"{name} said nothing of line {missing}.")
    if len({len(factors) for factors in given.values()}) > 1:
        raise NotRun(f"{name} gave matches for some lines and not for others.")
    return [(given[n][0], given[n][1] if len(given[n]) > 1 else None) for n in range(1, count + 1)]


def _same(one: float | None, other: float | None) -> bool:
    return one is other is None or None not in (one, other) and math.isclose(one, other, rel_tol=HAIR)


def _moved(said: list, again: list) -> int | None:
    """The first line whose factors another call does not repeat."""
    return next((n for n, (one, other) in enumerate(zip(said, again), start=1) if not all(map(_same, one, other))), None)
