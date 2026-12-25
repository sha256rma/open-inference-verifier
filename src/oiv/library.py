"""What a session can be verified with, and who is trusted for it.

A trusted source gives references, which are answers known to come from the real model. One
source is trusted at a time. It is the service the config names, the person who runs the
program, or another source that was added in the studio.

A mechanism is a way to verify a session. The trusted source's mechanisms use whichever of
its references is for the session's model. A mechanism built here rests on one reference. A
proof rests on none. The fingerprints the config trusts take a reference's place there.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from pathlib import Path

from oiv.config import Config, ConfigError, ReferenceConfig, Source
from oiv.evidence import LINES
from oiv.home import Home
from oiv.pipeline import ReferenceInfo, _info, _model, load_reference
from oiv.redact import redact
from oiv.references.folder import FORMAT
from oiv.references.probe_runs import Unloadable
from oiv.sessions import proofs
from oiv.sessions.probe_runs import Session
from oiv.store import Store
from oiv.verify import METHODS, NO_QUESTION, REFERENCE_LACKS, Judge

SERVICE, OWN = "service", "own"
PROOF = "proof"  # the method of a mechanism that verifies a proof, and the kind of whoever made its verifier
KEPT_JUDGES = 3
# For each method, its name, what it does and what a host has to send for it. The text audit reads the answers themselves and
# is what decides. The other two are notes on what a host reports about itself, and a host can report any number it likes.
STANDARD = {
    "token-count": ("Token count", "Compares the token count the host reports for each question with the real model's. It is a note and decides nothing.",
                    "Token counts, which every host reports"),
    "first-token": ("First-token probabilities",
                    "Compares the token probabilities the host reports for the first word of each answer with the real model's. "
                    "It is a note and decides nothing.", "Token probabilities, which some hosts report"),
    "text-audit": ("Text audit", "Places each answer of the host among the real model's answers to the same question. It is what decides.",
                   "Answers to many of the questions the real model was asked"),
}


def _needs(methods) -> str:
    """What a host has to send for a mechanism of one's own. One thing is named as the table names it, several are sentences."""
    return STANDARD[methods[0]][2] if len(methods) == 1 else " ".join(f"{STANDARD[m][2]}." for m in methods)


class NotALine(ValueError):
    """A line the scale does not have. The message is a sentence for a reader."""


@dataclass(frozen=True)
class Trusted:
    """Somebody who gives references."""
    id: str
    name: str
    kind: str  # "service" from the config, "own" for what was built here, "other" for one added in the studio, "proof" for a proof system
    address: str = ""


@dataclass(frozen=True)
class Held:
    """A reference the program knows of. Its answers are not loaded."""
    id: str
    model: str
    label: str
    kind: str
    source: Trusted
    entry: ReferenceConfig


@dataclass(frozen=True)
class Mechanism:
    id: str
    name: str
    what: str
    needs: str
    methods: tuple[str, ...]
    source: Trusted
    on: bool = True
    marks: dict = field(default_factory=dict)  # by method, where somebody set another mark than the usual one
    reference: str | None = None  # the reference a mechanism built here rests on
    model: str | None = None
    made: float | None = None


@dataclass(frozen=True)
class Choice:
    """One mechanism for one session."""
    mechanism: Mechanism
    reference: ReferenceInfo | None
    how: str  # "saved" when the session's own answers are enough, "ask" when its host has to be asked, "proof" when one came along, else "cannot"
    why: str = ""
    broken: bool = False  # a reference for the model is there and could not be loaded


class _Broken(str):
    """Why there is no reference, where one for the model is there and its load failed."""


_judges: OrderedDict[str, Judge] = OrderedDict()
_making = threading.Lock()


class Library:
    def __init__(self, config: Config, home: Home, store: Store):
        self.config, self.home, self.store = config, home, store

    def _chosen(self) -> dict:
        """What was chosen in the studio. Somebody can change its file by hand, and what has another shape there is passed over."""
        kept = self.home.settings()
        listed = lambda name, fits: [one for one in kept[name] if fits(one)] if isinstance(kept.get(name), list) else []
        text = lambda *values: all(isinstance(value, str) for value in values)
        number = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool)
        marks = kept.get("marks") if isinstance(kept.get("marks"), dict) else {}
        return {
            "trusted": kept.get("trusted") if text(kept.get("trusted")) else None, "off": listed("off", text),
            "sources": listed("sources", lambda s: isinstance(s, dict) and text(s.get("id"), s.get("name"), s.get("url", ""))),
            "mechanisms": listed("mechanisms", lambda m: isinstance(m, dict) and text(m.get("id"), m.get("name"), m.get("reference"))
                                 and isinstance(m.get("methods"), list)),
            "marks": {name: {method: mark for method, mark in mine.items() if number(mark)} for name, mine in marks.items() if isinstance(mine, dict)}}

    # who is trusted ---------------------------------------------------------------------
    def sources(self) -> list[Trusted]:
        found = []
        if self.config.references or self.config.service_name:
            found.append(Trusted(SERVICE, redact(self.config.service_name or "Your config file"), "service", self.config.service_url or ""))
        found.append(Trusted(OWN, "Yourself", "own"))
        return found + [Trusted(s["id"], redact(s["name"]), "other", s.get("url", "")) for s in self._chosen()["sources"]]

    def trusted(self) -> Trusted:
        sources = {source.id: source for source in self.sources()}
        return sources.get(self._chosen()["trusted"]) or sources.get(SERVICE) or sources[OWN]

    def trust(self, source_id: str) -> None:
        if source_id not in {source.id for source in self.sources()}:
            raise ValueError(f"there is no trusted source {source_id!r}")
        self.home.set("trusted", source_id)

    def add_source(self, name: str, url: str) -> Trusted:
        made = {"id": f"src-{secrets.token_hex(3)}", "name": name.strip() or url, "url": url}
        self.home.set("sources", [*self._chosen()["sources"], made])
        return Trusted(made["id"], made["name"], "other", url)

    def remove_source(self, source_id: str) -> None:
        """Takes a source off the list, with its token and the references that were fetched from it."""
        self.home.set("sources", [s for s in self._chosen()["sources"] if s["id"] != source_id] or None)
        if self._chosen()["trusted"] == source_id:
            self.home.set("trusted", None)
        self.home.remove(self.home.place("sources", source_id))
        self.home.forget_key(source_id)

    # references -------------------------------------------------------------------------
    def references(self, source: Trusted | None = None) -> list[Held]:
        """Every reference of one source, or of all of them."""
        found = []
        for one in [source] if source else self.sources():
            if one.kind == "service":
                found += [_entry(r, one) for r in self.config.references]
            else:
                folder = self.home.place("references") if one.kind == "own" else self.home.place("sources", one.id)
                prefix = "" if one.kind == "own" else f"{one.id}/"
                found += [held for path in sorted(folder.glob("*/reference.json")) if (held := _held(path, one, prefix))]
        return found

    def remove_reference(self, reference_id: str) -> None:
        """Deletes a reference that was made here, with its answers."""
        held = next((h for h in self.references() if h.id == reference_id and h.source.kind == OWN), None)
        if held is None:
            raise ValueError(f"there is no reference {reference_id!r} that was made here")
        self.home.remove(held.entry.path)

    def reference_for(self, session: Session, source: Trusted | None = None) -> ReferenceInfo | None:
        """The trusted source's first reference for a session's model in its reasoning mode."""
        return self._pick(session, source or self.trusted())[0]

    def _pick(self, session: Session, source: Trusted, reasoning: bool | None = None) -> tuple[ReferenceInfo | None, str]:
        """A reference for a session, or why there is none. It is one in the session's own reasoning mode where no other is asked for."""
        reasoning = session.reasoning if reasoning is None else reasoning
        name = source.name if source.kind != "own" else "You"
        why = f"{name} {'has' if source.kind != 'own' else 'have'} no reference for this model."
        for held in self.references(source):
            if _model(held.model) != _model(session.claimed_model):
                continue
            try:
                info = _info(held.entry, self.store)
            except ConfigError as error:
                why = _Broken(_sentence(str(error)))
                continue
            if info.reasoning == reasoning:
                return info, ""
            why = (f"The reference for this model was made with reasoning {'on' if info.reasoning else 'off'}, "
                   f"and this session ran with reasoning {'on' if session.reasoning else 'off'}.")
        return None, why

    def _entry(self, reference_id: str) -> ReferenceConfig:
        held = next((h for h in self.references() if h.id == reference_id), None)
        if held is None:
            raise Unloadable(f"the reference {reference_id!r} is not there any more")
        return held.entry

    def info(self, reference_id: str) -> ReferenceInfo:
        """One reference by its id. A reference that is gone or cannot be loaded is refused in words for a reader."""
        return _info(self._entry(reference_id), self.store)

    def questions_of(self, reference: ReferenceInfo) -> dict[str, tuple[str, str, dict]]:
        """The test, the text and the settings of each question a reference holds, where it knows them."""
        try:
            return self.questions_read(reference)
        except ValueError:
            return {}

    def questions_read(self, reference: ReferenceInfo) -> dict[str, tuple[str, str, dict]]:
        """The same, and ValueError for a question file that is there and cannot be read. A reference without one holds none."""
        held = next((h for h in self.references() if h.id == reference.id), None)
        if held is None:
            return {}
        path = Path(held.entry.questions if held.entry.adapter == "probe-runs" else held.entry.path / "questions.json")
        if not path.is_file():  # a run of probes names its question file, while a folder may hold none
            if held.entry.adapter == "probe-runs":
                raise ValueError(f"The questions of {reference.label} cannot be read.")
            return {}
        try:
            tests = json.loads(path.read_text(encoding="utf-8"))["tests"]
            return {q["id"]: (test, q["text"], {k: v for k, v in spec.items() if k != "questions"})
                    for test, spec in tests.items() for q in spec.get("questions", []) if q["id"] in set(reference.questions)}
        except (OSError, TypeError, ValueError, KeyError, AttributeError) as error:
            raise ValueError(f"The questions of {reference.label} cannot be read.") from error

    def judge(self, reference: ReferenceInfo, methods=METHODS) -> Judge:
        """The reference with its methods made ready. The last few stay in memory, since a large one takes seconds."""
        with _making:
            if reference.fingerprint not in _judges:
                _judges[reference.fingerprint] = Judge(load_reference(self._entry(reference.id)))
            _judges.move_to_end(reference.fingerprint)
            while len(_judges) > KEPT_JUDGES:
                _judges.popitem(last=False)
            judge = _judges[reference.fingerprint]
            judge.make_ready(methods)
            return judge

    # mechanisms -------------------------------------------------------------------------
    def mechanisms(self) -> list[Mechanism]:
        """The trusted source's mechanisms and the ones built here."""
        settings, trusted = self._chosen(), self.trusted()
        off, marks = set(settings["off"]), settings["marks"]
        found = [] if trusted.kind == "own" else [
            Mechanism(method, name, what, needs, (method,), trusted, method not in off, marks.get(method, {}))
            for method, (name, what, needs) in STANDARD.items()]
        for source in self._proof_sources():
            name = proof_id(source.name)
            found.append(Mechanism(name, "Proof", "Verifies the proof a host sent with its answer. In place of a reference it needs the fingerprints of what you trust.", "A proof, which few hosts send yet",
                                   (PROOF,), Trusted(name, redact(source.name), PROOF), name not in off))
        own = next(s for s in self.sources() if s.id == OWN)
        models = {held.id: held.model for held in self.references()}
        for made in settings["mechanisms"]:
            methods = tuple(m for m in METHODS if m in made["methods"])
            found.append(Mechanism(
                made["id"], redact(made["name"]), " ".join(STANDARD[m][1] for m in methods), _needs(methods), methods, own,
                made["id"] not in off, marks.get(made["id"], {}), made["reference"], models.get(made["reference"]) or made.get("model"), made.get("made")))
        return found

    def _proof_sources(self) -> list[Source]:
        return [source for source in self.config.sources if source.adapter == "proofs" and source.verifier]

    def verifier(self, mechanism: Mechanism) -> Path:
        """The program that verifies the proofs a mechanism is for."""
        return next(source.verifier for source in self._proof_sources() if proof_id(source.name) == mechanism.id)

    def terms(self, mechanism: Mechanism) -> dict:
        """What the config holds the proofs to that a mechanism is for, as `proofs.verify` takes it: what its owner trusts, and toys
        where they are allowed."""
        source = next(source for source in self._proof_sources() if proof_id(source.name) == mechanism.id)
        return {"trusted": dict(source.trusted), "toys": source.toys}

    def _known(self, mechanism_id: str) -> None:
        if mechanism_id not in {*STANDARD, *(proof_id(source.name) for source in self._proof_sources()), *(m["id"] for m in self._chosen()["mechanisms"])}:
            raise ValueError(f"there is no mechanism {mechanism_id!r}")

    def switch(self, mechanism_id: str, on: bool) -> None:
        self._known(mechanism_id)
        off = set(self._chosen()["off"])
        self.home.set("off", sorted(off - {mechanism_id} if on else off | {mechanism_id}) or None)

    def set_mark(self, mechanism_id: str, method: str, mark: float | None) -> None:
        """Keeps another mark for a mechanism. None brings the usual one back.

        The mark of the text audit is its line, in points to either side. One the scale does not have is refused.
        """
        self._known(mechanism_id)
        if method == "text-audit" and mark is not None and not _a_line(mark):
            raise NotALine(f"The line can be set between {LINES[0]:g} and {LINES[1]:g} points.")
        marks = dict(self._chosen()["marks"])
        mine = {**marks.get(mechanism_id, {}), method: mark}
        marks[mechanism_id] = {name: value for name, value in mine.items() if value is not None}
        self.home.set("marks", {name: kept for name, kept in marks.items() if kept} or None)

    def add(self, name: str, methods: list[str], reference_id: str) -> Mechanism:
        """Keeps a mechanism built here."""
        if not name.strip():
            raise ValueError("give the mechanism a name")
        if not methods or not set(methods) <= set(METHODS):
            raise ValueError("choose at least one thing to compare")
        if reference_id not in {held.id for held in self.references()}:
            raise ValueError(f"there is no reference {reference_id!r}")
        model = next(held.model for held in self.references() if held.id == reference_id)  # kept, so the mechanism keeps its model once the reference is gone
        made = {"id": f"own-{secrets.token_hex(3)}", "name": name.strip(), "methods": list(methods), "reference": reference_id, "made": time.time(), "model": model}
        self.home.set("mechanisms", [*self._chosen()["mechanisms"], made])
        return next(m for m in self.mechanisms() if m.id == made["id"])

    def remove(self, mechanism_id: str) -> None:
        """Takes a mechanism built here off the list. Its reference is kept."""
        self.home.set("mechanisms", [m for m in self._chosen()["mechanisms"] if m["id"] != mechanism_id] or None)

    # one session ------------------------------------------------------------------------
    def choices(self, session: Session, questions: set[str], can_ask: bool = False) -> list[Choice]:
        """Every mechanism that is for a session's model, and how it would get its answers.

        `questions` are the ids of the questions the session holds answers to. `can_ask` is
        true when the session's host is known and can be sent questions.
        """
        if session.kind == proofs.KIND:
            return [Choice(m, None, "proof") for m in self.mechanisms() if m.id == proof_id(session.source)]
        found, trusted = [], self.trusted()
        standard, why = self._pick(session, trusted) if trusted.kind != "own" else (None, "")
        if can_ask and trusted.kind != "own" and not (standard and questions & set(standard.questions)):
            # The host is asked something new, so it can be asked without reasoning, where a short answer is a whole one.
            quiet, _ = self._pick(session, trusted, reasoning=False)
            standard = quiet or standard
        for mechanism in self.mechanisms():
            if mechanism.methods == (PROOF,):
                continue  # no proof came with this session
            reference, trouble = standard, why
            if mechanism.reference is not None:
                if mechanism.model is not None and _model(mechanism.model) != _model(session.claimed_model):
                    continue
                try:
                    reference, trouble = self.info(mechanism.reference), ""
                except ConfigError as error:
                    reference, trouble = None, _sentence(str(error))
            choice = self._choice(mechanism, reference, trouble, session, questions, can_ask)
            found.append(replace(choice, broken=True) if reference is None and isinstance(trouble, _Broken) else choice)
        return found

    def _choice(self, mechanism: Mechanism, reference: ReferenceInfo | None, why: str, session: Session, questions: set[str], can_ask: bool) -> Choice:
        cannot = lambda words: Choice(mechanism, reference, "cannot", words)
        if reference is None:
            return cannot(why)
        if session.ok and session.digest == reference.run_digest:
            return cannot("These are the reference's own answers, so there is nothing to compare them with.")
        if not any(reference.usable.get(method) for method in mechanism.methods):
            return cannot(REFERENCE_LACKS[mechanism.methods[0]] if len(mechanism.methods) == 1 else "The reference holds nothing this can compare.")
        shared = questions & set(reference.questions)
        if shared:
            if session.error:
                return cannot("This session could not be read in full, so its answers are not compared.")
            if mechanism.methods == ("first-token",) and not session.with_probabilities:
                return cannot("The host sent no token probabilities.")
            if mechanism.methods == ("token-count",) and not session.prompt_tokens:
                return cannot("The host sent no token counts.")
            return Choice(mechanism, reference, "saved")
        if can_ask and self.questions_of(reference):
            return Choice(mechanism, reference, "ask")
        return cannot(NO_QUESTION if session.ok else "This session holds no answers.")


def _a_line(mark) -> bool:
    """True for a number from the nearest line of the scale to the farthest."""
    return isinstance(mark, (int, float)) and not isinstance(mark, bool) and LINES[0] <= mark <= LINES[1]


def proof_id(source: str) -> str:
    """The id of the mechanism that verifies a source's proofs. It goes into addresses, which a name may not fit into."""
    return f"{PROOF}-{hashlib.sha1(source.encode()).hexdigest()[:6]}"


def _sentence(words: str) -> str:
    """A refusal as a sentence for a reader. It can repeat what was found in a file, so secrets in it are masked."""
    words = redact(words).strip()
    return words[:1].upper() + words[1:] + ("" if words.endswith(".") else ".")


def _says(path: Path) -> dict:
    """What the file of a reference folder says, or nothing when it cannot be read."""
    try:
        says = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return says if isinstance(says, dict) else {}


def _entry(entry: ReferenceConfig, source: Trusted) -> Held:
    """A reference named in the config. Its folder says what the entry leaves out."""
    says = _says(entry.path / "reference.json") if entry.adapter == "folder" and entry.path else {}
    label, kind = (str(says[name]) if says.get(name) and name not in entry.stated else getattr(entry, name) for name in ("label", "kind"))
    return Held(entry.id, entry.model, redact(label), kind, source, entry)


def _held(path: Path, source: Trusted, prefix: str) -> Held | None:
    """What a reference folder says of itself. A folder that says nothing readable is passed over."""
    says = _says(path)
    if says.get("format") != FORMAT:
        return None
    try:
        entry = ReferenceConfig(id=f"{prefix}{path.parent.name}", label=str(says["label"]), kind=str(says["kind"]), model=str(says["model"]),
                                path=path.parent, stated=frozenset({"id"}))
    except KeyError:
        return None
    return Held(entry.id, entry.model, redact(entry.label), entry.kind, source, entry)
