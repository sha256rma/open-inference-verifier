"""Builds a mechanism here, out of answers somebody trusts to be the real model's.

Somebody names a host they trust, or a past session. A host is asked every question many
times, and these answers are the reference. The text audit places each answer of another
host among them, so a reference is worth more with many answers to each question.

Where token probabilities are compared as well, the host is asked every question a few times
more. Those answers are kept apart as an honest run, which shows how much the numbers of the
same model vary. The text audit does not read them.

The model can write the questions itself, so that no host has seen them before they are first
asked. All answers are kept while they come. Building that was stopped goes on from there when it is
started again, and nothing is paid for twice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import shutil
from collections import Counter
from dataclasses import astuple, dataclass, replace
from pathlib import Path

from oiv import ask
from oiv.evidence import HOST_PART
from oiv.library import Library, Mechanism
from oiv.mechanisms.samples import POOL
from oiv.questions import ROUNDS, WRITING, QuestionError, QuestionSet, fresh, from_lists, load, of_session, prompts_for_fresh, save
from oiv.references import build
from oiv.references.build import BuildError
from oiv.sessions.probe_runs import Session, each_line
from oiv.verify import METHODS
from oiv.wire import WireError

KEPT = "What came so far is kept, so building goes on from there when you start it again."
NOTE = "first-token"  # the method the honest answers are for
EACH = 20  # answers to each question in the reference's own run, at the usual size


class NotBuilt(RuntimeError):
    """Nothing was built. The message is for a reader."""


@dataclass(frozen=True)
class Size:
    """How much is asked."""
    words: int  # questions that want one word
    texts: int  # openings of texts to go on with
    each: int  # answers to each question in the reference's own run, which is all the text audit reads
    again: int = POOL  # further answers to each question, kept apart as an honest run. Only the first-token note reads them

    @property
    def questions(self) -> int:
        return self.words + self.texts

    @property
    def room(self) -> int:
        """How many answers of one host the text audit can read against a reference of this size."""
        return self.questions * max(1, self.each // HOST_PART)

    def rounds(self, note: bool = True) -> tuple[int, ...]:
        """Answers to each question, round by round. The honest round is asked only where the note is wanted."""
        return (self.each, self.again) if note and self.again else (self.each,)

    def answers(self, questions: int, note: bool = True) -> int:
        """How many answers so many questions need in all."""
        return questions * sum(self.rounds(note))


# The text audit reads a question while the host gave fewer answers to it than a part of what the reference holds
# (evidence.HOST_PART). So what a size holds for each question, times its questions, is the room a reading has. The small
# size has fewer questions than the usual one. The large one has more of both, which is room for the farthest line.
SIZES = {"small": Size(14, 10, EACH), "usual": Size(24, 16, EACH), "large": Size(36, 24, 32)}


@dataclass(frozen=True)
class Order:
    """What is to be built, and who is asked for it."""
    name: str  # of the mechanism
    model: str  # the model the answers stand for, by the name sessions have
    methods: tuple[str, ...]
    label: str  # whose answers they are
    kind: str
    size: Size
    host: ask.Host
    price: ask.Price  # what the host charges for a token. Two zeros for a server that charges nothing
    questions: QuestionSet | None = None  # None has the model write new ones


def _place(library: Library, order: Order) -> Path:
    """Where the answers for an order are kept until the reference is whole. The same order finds its own again."""
    host, size = order.host, order.size
    about = [host.base_url, host.model, host.tag, host.reasoning, order.questions.digest if order.questions else None, astuple(size)]
    return library.home.place("building", hashlib.sha256(json.dumps(about).encode()).hexdigest()[:16])


def _rounds(order: Order, questions: QuestionSet, place: Path) -> list[tuple[Path, list[ask.Job]]]:
    """The file of each round and what is asked for it. The first round is the reference's own run."""
    return [(place / (f"honest-{run}.jsonl" if run else "reference.jsonl"), ask.jobs(questions, each, seed=run))
            for run, each in enumerate(order.size.rounds(NOTE in order.methods))]


def expected(order: Order) -> tuple[int, int]:
    """How many questions an order asks, and how many answers it wants at most."""
    count = order.questions.count if order.questions else order.size.questions
    return count, order.size.answers(count, NOTE in order.methods)


def _told_probabilities(path: Path) -> bool:
    """True when a run holds an answer that came with token probabilities."""
    return path.exists() and any(turn.ok and turn.first_token is not None for _, _, turn, _ in each_line(path))


def _written(order: Order, place: Path) -> QuestionSet | None:
    """The questions of an order, once they are there."""
    if order.questions is not None:
        return order.questions
    try:
        return load(place / "questions.json")
    except QuestionError:
        return None


def most(library: Library, order: Order) -> ask.Estimate:
    """The most that building can still take. The dollars are a whole number of cents, rounded up, and are never passed."""
    place = _place(library, order)
    questions, writing = _written(order, place), []
    if questions is None:
        questions = from_lists(order.size.words, order.size.texts, seed=0)  # as long as new ones are
        messages = prompts_for_fresh(order.size.words, order.size.texts, seed=0)
        writing = [ask.Job("", "", message["content"], WRITING["temperature"], WRITING["max_tokens"]) for message in messages] * ROUNDS
    asked = [job for path, jobs in _rounds(order, questions, place) for job in ask.left(jobs, path)]
    whole = ask.estimate(writing + asked, order.price)
    return replace(whole, dollars=math.ceil((whole.dollars or 0) * 100 - 1e-9) / 100)


def from_host(library: Library, order: Order, job) -> Mechanism:
    """Asks a host and builds a mechanism out of its answers. `job` hears how far it has come and can stop it."""
    place, budget, spent = _place(library, order), most(library, order).dollars, 0.0
    free = not (order.price.prompt or order.price.completion)
    total = expected(order)[1]
    job.tell(None, stage="questions", answers=0, total=total, questions=0, wanted=order.size.questions)
    questions = _written(order, place)
    try:
        if questions is None:
            job.tell("The model is writing new questions")
            questions, spent = fresh(order.host, order.size.words, order.size.texts,
                                     told=lambda count, wanted: job.tell(None, questions=count, wanted=wanted))
            library.home.write(place / "questions.json", "{}")  # makes the folder, for its owner alone
            save(questions, place / "questions.json")
        place.mkdir(mode=0o700, parents=True, exist_ok=True)
        rounds, before = _rounds(order, questions, place), 0
        for number, (path, jobs) in enumerate(rounds):
            if job.stop.is_set():
                raise NotBuilt(f"You stopped it. {KEPT}")
            if number and not _told_probabilities(rounds[0][0]):
                rounds = rounds[:1]  # the host sent no token probabilities, so honest answers would show nothing
                job.tell(None, total=before)
                break
            base = before + len(jobs) - len(ask.left(jobs, path))
            job.tell(f"Asking {order.label}" if number == 0 else f"Asking {order.label} again, to see how much its token probabilities vary",
                     stage="reference" if number == 0 else "honest", answers=base, dollars=spent)
            summary = ask.run(order.host, jobs, path, stop=job.stop, budget=None if free else max(0.0, budget - spent), price=order.price,
                              told=lambda news: job.tell(None, answers=base + news.done, dollars=spent + news.dollars))
            spent += summary.dollars
            before += len(jobs)
            if summary.stopped == "asked":
                raise NotBuilt(f"You stopped it. {KEPT}")
            if summary.stopped:
                raise NotBuilt(f"{summary.trouble} {KEPT}" if summary.done else summary.trouble)
    except WireError as error:
        raise NotBuilt(str(error)) from None
    job.tell("Making the reference", stage="making", answers=before, dollars=spent)
    made = _made(library, order.name, order.methods, order.model, order.label, order.kind, questions, [path for path, _ in rounds],
                 {"asked": order.host.model, **({"tag": order.host.tag} if order.host.tag else {}), "dollars": round(spent, 6)}, order.host.reasoning)
    shutil.rmtree(place, ignore_errors=True)
    job.tell("Done", stage="done", mechanism=made.id, reference=made.reference)
    return made


def from_session(library: Library, name: str, methods: tuple[str, ...], session: Session, label: str, job) -> Mechanism:
    """Builds a mechanism out of a past session, which asks nobody anything and costs nothing.

    The session is the reference's own run, since that is all the text audit reads. Where the first-token note is
    wanted, a session that came with token probabilities and holds enough answers keeps the last few to each
    question apart as an honest run.
    """
    job.tell("Making the reference", stage="making", answers=session.ok, total=session.ok)
    try:
        questions, runs = of_session(session), None
        if NOTE in methods and session.with_probabilities:
            runs = _apart(*build.split(session.path, questions, honest=0))
    except (QuestionError, BuildError, OSError) as error:
        raise NotBuilt(str(error)) from None
    made = _made(library, name, methods, session.claimed_model or "", label, "trusted-host", questions, runs or [session.path], {"session": session.id},
                 session.reasoning)
    job.tell("Done", stage="done", mechanism=made.id, reference=made.reference)
    return made


def _apart(answers: list) -> list[list] | None:
    """The answers of a session as the reference's own run and an honest run, which gets the last few to each question.

    None for a session that holds no more answers to some question than a build of the usual size asks for. The text
    audit is what decides, so the note takes nothing it would be short of.
    """
    counts, seen, own, later = Counter(answer.question for answer in answers), Counter(), [], []
    if not counts or min(counts.values()) < EACH + POOL:
        return None
    for answer in answers:
        seen[answer.question] += 1
        (own if seen[answer.question] <= counts[answer.question] - POOL else later).append(answer)
    return [own, later]


def _made(library: Library, name: str, methods: tuple[str, ...], model: str, label: str, kind: str, questions: QuestionSet, runs: list, source: dict,
          reasoning: bool) -> Mechanism:
    """The reference on the disk and the mechanism that rests on it."""
    short = re.sub(r"[^A-Za-z0-9.]+", "-", model.rpartition("/")[2]).strip("-.") or "model"
    made = f"{short[:60]}-{secrets.token_hex(3)}"
    try:
        build.build(library.home.place("references", made), id=made, label=label, kind=kind, model=model, questions=questions, runs=runs,
                    reasoning=reasoning, source=source)
    except BuildError as error:
        raise NotBuilt(str(error)) from None
    usable = library.info(made).usable
    can = [method for method in METHODS if method in methods and usable.get(method)]
    if not can:
        library.remove_reference(made)
        raise NotBuilt("The answers came without token probabilities, and this mechanism compares nothing else." if methods == ("first-token",) else
                       "The answers hold nothing this mechanism could compare.")
    return library.add(name, can, made)
