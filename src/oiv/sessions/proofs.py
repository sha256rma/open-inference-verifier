"""Reads answers that came with a proof, and has the proof verified.

A provider can attach a proof to an answer, a file that shows that a model with exactly
these weights gave exactly this answer to exactly this question. No reference is needed
then. Each such answer lies in a folder of its own:

    about.json      what is what, in the form of FORMAT
    the question, the answer and the proof, each in a file about.json names

Every proof system needs a verifier of its own, so the config names one for a source. It
is called with the folder, and with --answer or --proof and another file when a changed
answer or a changed proof is tried. It prints one line of JSON with "verified" and
"reason" in it, where "verified" is null when it could not tell. It may add "model", the
fingerprint of the weights the proof is about. Nothing in a data folder is ever run.

A proof that holds says that some weights gave the answer, and a host can prove an answer
of any weights it likes. So a proof says something about a model only when its fingerprint
is the one the config names for the source, which comes from the model's maker or from
somebody else its owner trusts and never from the host. `weights` tells the four cases apart.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from oiv.config import Source
from oiv.redact import redact
from oiv.sessions.probe_runs import Session

FORMAT = "oiv-proof/1"
KIND = "proof"
PATIENCE = 120.0  # seconds a verifier may take
LONGEST = 1_000_000  # characters of a question or an answer
SAID = 600  # characters of a verifier's own words that are kept


TRUSTED, OTHER, UNNAMED, UNVOUCHED = "trusted", "other", "unnamed", "unvouched"


def weights(verdict: "Verdict", trusted: str) -> str:
    """Whose weights a proof that holds is about: the trusted ones, other ones, ones the verifier
    did not name, or ones nobody vouched for since the config names no fingerprint."""
    if not trusted.strip():
        return UNVOUCHED
    if not verdict.model.strip():
        return UNNAMED
    return TRUSTED if verdict.model.strip().lower() == trusted.strip().lower() else OTHER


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
    holds: bool
    reason: str
    seconds: float | None  # what verifying the proof itself took
    model: str = ""  # the fingerprint of the weights the proof is about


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


def verify(verifier: Path, proven: Proven, answer: str | None = None, proof: bytes | None = None) -> Verdict:
    """Has the proof verified, or a copy with another answer or other bytes in it. The files themselves are never changed."""
    with tempfile.TemporaryDirectory(prefix="oiv-") as made:
        call = [str(verifier), str(proven.folder)]
        for name, content in (("answer", answer.encode("utf-8") if answer is not None else None), ("proof", proof)):
            if content is not None:
                path = Path(made) / name
                path.write_bytes(content)
                call += [f"--{name}", str(path)]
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
    if holds is None:
        raise NotVerified(f"The verifier could not tell. {reason}".strip())
    # Both have to agree, so that a program that fails after it printed something is never taken for a proof that holds.
    return Verdict(holds is True and ran.returncode == 0, reason, took / 1000 if isinstance(took, (int, float)) else None,
                   redact(str(said.get("model") or ""))[:SAID])
