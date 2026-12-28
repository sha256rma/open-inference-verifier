"""One press of the button. Gets the answers that are missing, reads them and keeps a report.

The answers are the ones a session saved. Where a session holds none that a mechanism can
use, its host is asked the reference's questions first, which costs money and is only done
after somebody saw the price and pressed the button. Either way the reading stops as soon
as the evidence is enough, so a host is asked no more than it takes. An answer that came
with a proof is held against that proof and nothing else.
"""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

from oiv.library import PROOF, Choice, Library
from oiv.pipeline import ReferenceInfo
from oiv.reports import Reports, make, part_of
from oiv.sessions import proofs
from oiv.verify import CANNOT, DIFFERS, MATCH, METHODS, SCALE, UNCLEAR, Judge, Part, Result, came, held, line_of, outcome_of

NAMES = {"token-count": "token count", "first-token": "first-token probabilities", "text-audit": "text audit"}


@dataclass(frozen=True)
class Subject:
    """Whose answers are verified."""
    session: str  # the session's id
    host: str
    model: str
    source: str
    kind: str
    started: float | None


def _about(reference: ReferenceInfo, library: Library) -> dict:
    by = next((held.source.name for held in library.references() if held.id == reference.id), "")
    return {"id": reference.id, "label": reference.label, "kind": reference.kind, "model": reference.model, "weights": reference.weights,
            "digest": reference.run_digest, "by": by, "answers": reference.facts.get("answers")}


def rounds(choices: list[Choice]) -> list[tuple[ReferenceInfo, list[Choice]]]:
    """The choices that can run, by the reference they rest on, since each reference is loaded once."""
    found: dict[str, tuple[ReferenceInfo, list[Choice]]] = {}
    for choice in choices:
        if choice.how != "cannot":
            found.setdefault(choice.reference.fingerprint, (choice.reference, []))[1].append(choice)
    return list(found.values())


def _named(choice: Choice, method: str) -> str:
    """What a reader calls a method of a mechanism. One built here has a name of its own in front."""
    mechanism = choice.mechanism
    return mechanism.name if mechanism.reference is None else f"{mechanism.name}, {NAMES[method]}"


def _parts(choice: Choice, by_method: dict[str, Part], run: str | None = None, own: float | None = None) -> list[dict]:
    """What a mechanism found, held against its own marks. `run` names what a host was asked for it."""
    return [part_of(held(by_method[method], choice.mechanism.marks, own), _named(choice, method), mechanism=choice.mechanism.id,
                    by=choice.mechanism.source.name, reference=choice.reference.id, **({"run": run} if run else {}))
            for method in choice.mechanism.methods if method in by_method]


def _seed(reference: ReferenceInfo, about: str) -> str:
    """What fixes how equal answers are placed among each other. The same session held against the same reference is
    always read the same way."""
    return f"{reference.run_digest[:16]}/{about}"


@dataclass(frozen=True)
class Found:
    """What the chosen mechanisms found, before anything is made of it."""
    outcome: str
    parts: list[dict]  # as a report holds them
    references: list[dict]  # what they were held against
    read: int  # how many answers it took
    total: int
    asked: dict | None = None  # what a host was asked for it


def read(library: Library, choices: list[Choice], turns: list, job, about: str, exclude: str | None = None, ask=None, in_order: bool = False,
         own: float | None = None) -> Found:
    """Reads answers with the mechanisms that were chosen.

    `job` hears how far it has come. `about` names what is read, and the same answers under the
    same name are always read the same way. `ask` gets answers for the choices that need them. It
    is called with a reference, the methods that will read the answers and a function that takes
    the answers so far and says when no more are needed. It returns all of them and what they
    cost. `in_order` keeps the answers in the order they stand in, for one that is fixed already.
    `own` is the line of the text audit where others can decide beside it.
    """
    work = rounds(choices)
    if not work:
        raise ValueError("choose at least one mechanism that can run on this session")
    found: dict[str, list[dict]] = {
        choice.mechanism.id: [part_of(Part(method, CANNOT, why=choice.why), _named(choice, method), mechanism=choice.mechanism.id,
                                      by=choice.mechanism.source.name) for method in choice.mechanism.methods]
        for choice in choices if choice.how == "cannot"}
    # A session's answers are there once, however many references read them, and a verification took as many of them as the
    # reading that needed the most. Answers a host is asked for come on top, since each reference asks for its own.
    there = came(turns) if any(mine[0].how == "saved" for _, mine in work) else 0
    took, asked = {"saved": 0, "asked": 0, "planned": 0}, None

    def counted(result: Result | None = None, how: str = "saved") -> tuple[int, int]:
        """How many answers the verification took and how many there are, with a reading that is still going on."""
        mine, planned = (result.answers, result.total) if result is not None else (0, 0)
        if how == "saved":
            return max(took["saved"], mine) + took["asked"], there + took["planned"]
        return took["saved"] + took["asked"] + mine, there + took["planned"] + planned

    job.tell("Loading the reference", stage="loading", found=dict(found), answers=0, total=there, outcome=None, report=None)
    for reference, mine in work:
        methods = [m for m in METHODS if any(m in choice.mechanism.methods for choice in mine)]
        judge: Judge = library.judge(reference, methods)
        # One reading serves every mechanism on this reference. It goes up to the farthest line any of them has.
        line = own or max(line_of(choice.mechanism.marks) for choice in mine)
        run = None  # each reference gets answers of its own from a host that is asked

        def told(result: Result, said: str = "Reading the responses", stage: str = "judging", **view) -> None:
            by_method = {part.method: part for part in result.parts}
            for choice in mine:
                found[choice.mechanism.id] = _parts(choice, by_method, run, own)
            answers, total = counted(result, mine[0].how)
            job.tell(said, stage=stage, found=dict(found), answers=answers, total=total, **view)

        if mine[0].how == "ask":
            reader, fed = judge.reader(methods, None, line, _seed(reference, f"asked/{secrets.token_hex(8)}")), 0

            def so_far(got: list, /, said: str = "Asking the host", **view) -> bool:
                nonlocal fed
                for turn in got[fed:]:
                    reader.add(turn)
                fed = len(got)
                view.pop("answers", None), view.pop("total", None)
                told(reader.result(done=False), said, "asking", asking=fed, **view)
                return reader.over

            answers, asked = ask(reference, methods, so_far)
            run = asked.get("run")
            so_far(answers)  # the ones that came since the last look
            result = reader.result()
        else:
            result = judge.judge(turns, methods, exclude=exclude, told=told, line=line, seed=_seed(reference, about), in_order=in_order)
        told(result)
        if mine[0].how == "ask":
            took["asked"], took["planned"] = took["asked"] + result.answers, took["planned"] + result.total
        else:
            took["saved"] = max(took["saved"], result.answers)
    answers, total = counted()
    order = {choice.mechanism.id: place for place, choice in enumerate(choices)}
    parts = [part for key in sorted(found, key=order.get) for part in found[key]]
    return Found(said_by(parts), parts, [_about(reference, library) for reference, _ in work], answers, total, asked)


def said_by(parts: list[dict]) -> str:
    """The outcome that the parts of a report give together."""
    return outcome_of(Part(part["method"], part["outcome"]) for part in parts)


def keep(reports: Reports, subject: Subject, found: Found, **more) -> str:
    """Makes a report of what was found and returns its id."""
    session = {"id": subject.session, "source": subject.source, "kind": subject.kind, "started": subject.started}
    live = subject.kind == "live"
    return reports.save(make(Result(found.outcome, (), found.read, found.total), at=time.time(), host=subject.host, model=subject.model,
                             session=None if live else session, kind="live" if live else "session", names={}, reference=found.references,
                             asked=found.asked, mechanisms=found.parts, **more))


def verify(library: Library, reports: Reports, subject: Subject, choices: list[Choice], turns: list, job, exclude: str | None = None,
           ask=None) -> str:
    """Reads a session's answers with the mechanisms that were chosen and returns the id of the report."""
    found = read(library, choices, turns, job, subject.session, exclude, ask)
    made = keep(reports, subject, found)
    job.tell("Done", stage="done", outcome=found.outcome, report=made, answers=found.read, total=found.total)
    return made


def prove(library: Library, reports: Reports, subject: Subject, choices: list[Choice], proven: proofs.Proven, job) -> str:
    """Has the proof that came with an answer verified and returns the id of the report."""
    found = hold(library, choices, proven, job)
    made = keep(reports, subject, found)
    job.tell("Done", stage="done", outcome=found.outcome, report=made)
    return made


def hold(library: Library, choices: list[Choice], proven: proofs.Proven, job) -> Found:
    """Holds an answer against the proof that came with it."""
    parts: list[dict] = []
    for choice in choices:
        job.tell("Verifying the proof", stage="proving")
        terms = library.terms(choice.mechanism)
        verdict = proofs.verify(library.verifier(choice.mechanism), proven, **terms)
        lacks = [] if verdict.found == proofs.FAILED else proofs.lacks(verdict, terms["trusted"])
        # Only a proof that itself failed differs. One that holds counts when nothing is missing and its verifier calls nothing weak.
        outcome = DIFFERS if verdict.found == proofs.FAILED else UNCLEAR if lacks or verdict.weak else MATCH
        detail = {"made_with": proven.made_with, "bytes": proven.bytes, "seconds": verdict.seconds, "model": verdict.model, "note": proven.note,
                  "found": verdict.found, "lacks": lacks, "weak": list(verdict.weak), "pins": verdict.pins, "lines": verdict.lines, "trusted": terms["trusted"]}
        parts.append(part_of(Part(PROOF, outcome, answers=1, detail=detail, why=verdict.reason), choice.mechanism.name,
                             mechanism=choice.mechanism.id, by=choice.mechanism.source.name))
        job.tell(found={part["mechanism"]: [part] for part in parts})
    return Found(said_by(parts), parts, [], 1, 1)
