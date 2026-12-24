"""Reads answers that came with a proof, and has the proof verified.

A provider can attach a proof to an answer, a file that shows that the answer fits what the
proof commits to. The fingerprints of what its owner trusts take the place of a reference
then. Each such answer lies in a folder of its own:

    about.json      what is what, in the form of FORMAT
    the question, the answer and the proof, each in a file about.json names

Every proof system needs a verifier of its own, so the config names one for a source. It
is called with the folder, with --trusted and a file of what the config trusts, with --toys
where the config allows toys, and with --answer or --proof and another file when a changed
answer or a changed proof is tried. It prints one line of JSON with "verified" and
"reason" in it, where "verified" is null when it could not tell. Nothing in a data folder
is ever run.

A host can prove an answer of anything it likes. So a proof counts for a model only when it
holds against what the config trusts, which comes from the model's maker or from somebody
else its owner trusts and never from the host, and when its verifier names nothing weak.
`lacks` names what is missing.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from oiv.config import Source
from oiv.redact import redact
from oiv.sessions.probe_runs import Session

FORMAT = "oiv-proof/1"
KIND = "proof"
PATIENCE = 120.0  # seconds a verifier may take
LONGEST = 1_000_000  # characters of a question or an answer
SAID = 600  # characters of a verifier's own words that are kept
MOST = 12  # weak points and lines of a verifier that are kept

BUYER, HOST = "buyer", "host"  # whose values a verifier held a proof against: the ones the config trusts, or the host's own
HOLDS, FAILED = "holds", "failed"  # what a verifier found when it says yes or no
# What it found when it says neither and has a result all the same: the answer is consistent and too few to judge, the proof is
# about other values than the trusted ones, the proof is accepted and the answer did not pass, or the answer lies far past its bar.
CONSISTENT, OTHER, NOT_PASSED, ALARM = "consistent", "other", "not-passed", "alarm"
UNUSED = "unused"  # what a proof lacks when its verifier did not say that it used what the config trusts


def lacks(verdict: "Verdict", trusted: dict) -> list[str]:
    """What keeps a proof that did not fail from counting for a model, one word for each thing. `trusted` is what the config
    trusts. A proof that lacks nothing counts, unless its verifier calls something about it weak."""
    found = [] if verdict.holds else [verdict.found]
    weights, model = (str(text or "").strip().lower() for text in (trusted.get("weights"), verdict.model))
    if not trusted:
        found.append(HOST)  # whatever the verifier held it against then came from the host
    elif verdict.found != OTHER and verdict.pins != BUYER:
        found.append(UNUSED)
    elif verdict.found != OTHER and weights and model and weights != model:
        found.append(OTHER)
    return found


class NotVerified(Exception):
    """The verifier gave no result, so nothing is known about the proof. The message is one sentence for a reader."""


@dataclass(frozen=True)
class Proven:
    """One answer with its proof."""
    folder: Path
    question: str
    answer: str
    proof: Path
    bytes: int  # the size of the proof
    made_with: str = ""  # the proof system, with its version
    seconds: float | None = None  # how long the proof took to make
    note: str = ""  # what a reader has to know about it


@dataclass(frozen=True)
class Verdict:
    found: str  # HOLDS, FAILED, or one of the results that lie between the two
    reason: str
    seconds: float | None  # what verifying the proof itself took
    model: str = ""  # the fingerprint of the weights the proof is about
    pins: str = ""  # BUYER or HOST, and nothing when the verifier did not say whose values it used
    weak: tuple[str, ...] = ()  # what the verifier names that keeps a proof that holds from counting
    lines: dict = field(default_factory=dict)  # the verifier's own lines on what it held the proof against

    @property
    def holds(self) -> bool:
        return self.found == HOLDS

    @property
    def taken(self) -> bool:
        """True when the verifier took what it was given for good, in full or as far as one answer goes."""
        return self.found in (HOLDS, CONSISTENT)


def _file(folder: Path, about: dict, name: str) -> Path:
    path = (folder / str(about.get(name) or "")).resolve()
    if not path.is_relative_to(folder.resolve()) or path == folder.resolve():
        raise ValueError(f"about.json names a file outside the folder as its {name}")
    if not path.is_file():
        raise ValueError(f"{path.name} is not there")
    return path


def _about(folder: Path) -> dict:
    try:
        about = json.loads((folder / "about.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"about.json could not be read ({type(error).__name__})") from None
    if not isinstance(about, dict) or about.get("format") != FORMAT:
        raise ValueError(f"about.json is not in the form {FORMAT}")
    return about


def _read(folder: Path) -> tuple[dict, Proven]:
    about = _about(folder)
    proof = _file(folder, about, "proof")
    text = {name: _file(folder, about, name).read_text(encoding="utf-8", errors="replace")[:LONGEST] for name in ("question", "answer")}
    seconds = about.get("seconds_to_prove")
    return about, Proven(folder, text["question"], text["answer"], proof, proof.stat().st_size, str(about.get("made_with") or ""),
                         float(seconds) if isinstance(seconds, (int, float)) else None, str(about.get("note") or ""))


def load(session: Session) -> Proven:
    return _read(session.path)[1]


def other_answer(text: str) -> str:
    """The answer with its last letter or digit changed, which is the smallest lie a host could tell."""
    for place in range(len(text) - 1, -1, -1):
        for run in ("0123456789", "abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
            if text[place] in run:
                return text[:place] + run[(run.index(text[place]) + 1) % len(run)] + text[place + 1:]
    return text + "a"


def discover(source: Source, store=None) -> list[Session]:
    """Every answer with a proof under the source's folder. One that cannot be read stays in the list with what is wrong."""
    sessions = []
    if source.runs is None or not source.runs.is_dir():
        return sessions
    for path in sorted(source.runs.glob("*/about.json")):
        folder = path.parent
        session = Session(
            id=hashlib.sha1(f"{source.name}/{folder.name}".encode()).hexdigest()[:12], source=source.name, path=folder, tag=None, route=folder.name,
            route_info=None, claimed_model=source.model, via=source.via, questions=None, settings={}, kind=KIND)
        try:
            about, _ = _read(folder)
            session.title = redact(str(about["title"])) if about.get("title") else None
            session.claimed_model = str(source.model or about.get("model") or "")  # the folder is the host's word, the config its owner's
            session.providers = {redact(str(about["host"])): 1} if about.get("host") else {}
            asked = about.get("asked")
            session.started = session.ended = float(asked) if isinstance(asked, (int, float)) and not isinstance(asked, bool) else None
            session.turns = session.ok = 1
        except (OSError, ValueError) as error:
            session.error = redact(f"{folder.name}: {error}")
        sessions.append(session)
    return sessions


def _said(value) -> str:
    return redact(str(value))[:SAID]


def verify(verifier: Path, proven: Proven, answer: str | None = None, proof: bytes | None = None, trusted: dict | None = None,
           toys: bool = False) -> Verdict:
    """Has the proof verified, or a copy with another answer or other bytes in it. The files themselves are never changed.

    `trusted` is what the config trusts, which the verifier gets in a file of its own that never lies in the host's folder.
    `toys` is true when the verifier may take a toy.
    """
    with tempfile.TemporaryDirectory(prefix="oiv-") as made:
        call = [str(verifier), str(proven.folder)]
        for name, content in (("answer", answer.encode("utf-8") if answer is not None else None), ("proof", proof),
                              ("trusted", json.dumps(trusted).encode("utf-8") if trusted else None)):
            if content is not None:
                path = Path(made) / name
                path.write_bytes(content)
                call += [f"--{name}", str(path)]
        call += ["--toys"] if toys else []
        try:
            ran = subprocess.run(call, capture_output=True, timeout=PATIENCE, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise NotVerified(f"The verifier took longer than {PATIENCE:g} seconds and was stopped.") from None
        except OSError as error:
            why = "is not there" if isinstance(error, FileNotFoundError) else f"could not be started ({error.strerror})"
            raise NotVerified(f"The verifier {verifier} {why}.") from None
    try:
        said = json.loads(ran.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        holds, reason, took = said["verified"], redact(str(said.get("reason") or ""))[:SAID], said.get("proof_ms")
    except (IndexError, KeyError, TypeError, ValueError):
        raise NotVerified(f"The verifier gave no result and ended with status {ran.returncode}.") from None
    if holds is True and ran.returncode != 0:
        # Both have to agree, so that a program that fails after it printed something is never taken for a proof that holds.
        raise NotVerified(f"The verifier said that the proof holds and then ended with status {ran.returncode}, so its word is not taken.")
    if holds is None and said.get("found") not in (CONSISTENT, OTHER, NOT_PASSED, ALARM):
        raise NotVerified(f"The verifier could not tell. {reason}".strip())
    if not any(holds is word for word in (True, False, None)):  # only a plain no is a proof that failed
        raise NotVerified(f"The verifier gave no result and ended with status {ran.returncode}.")
    found = HOLDS if holds is True else FAILED if holds is False else said["found"]
    pins, weak, lines = said.get("pins"), said.get("weak") or [], said.get("lines")
    return Verdict(found, reason, took / 1000 if isinstance(took, (int, float)) else None, _said(said.get("model") or ""),
                   pins if pins in (BUYER, HOST) else "", tuple(_said(one) for one in (weak if isinstance(weak, list) else [weak]) if str(one).strip())[:MOST],
                   {_said(name): _said(line) for name, line in list(lines.items())[:MOST]} if isinstance(lines, dict) else {})
