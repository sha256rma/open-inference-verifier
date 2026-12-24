"""Builds a mechanism here, out of answers somebody trusts to be the real model's.

Somebody names a host they trust, or a past session. A host is asked every question many
times. The first round is the reference. The rounds after it are its honest runs, which show
how far the same model is from itself, and that sets the marks other hosts are held against.

The model can write the questions itself, so that nobody can have prepared for them. All
answers are kept while they come. Building that was stopped goes on from there when it is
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
from oiv.library import Library, Mechanism
from oiv.questions import ROUNDS, WRITING, QuestionError, QuestionSet, fresh, from_lists, load, of_session, prompts_for_fresh, save
from oiv.references import build
from oiv.references.build import LEAST, BuildError
from oiv.sessions.probe_runs import Session, load_turns
from oiv.verify import METHODS
from oiv.wire import WireError

KEPT = "What came so far is kept, so building goes on from there when you start it again."


class NotBuilt(RuntimeError):
    """Nothing was built. The message is for a reader."""


@dataclass(frozen=True)
class Size:
    """How much is asked. The first of a pair is answers for the reference, and the second is answers in each honest run."""
    words: int  # questions that want one word
    texts: int  # openings of texts to go on with
    word: tuple[int, int]  # to each question for one word
    text: tuple[int, int]  # to each opening, whose answers differ more and tell more
    honest: int = 3

    @property
    def questions(self) -> int:
        return self.words + self.texts

    def answers(self, questions: QuestionSet) -> int:
        """How many answers a set of questions needs in all."""
        return sum(sum(self.of(test, spec, run) * len(spec["questions"]) for run in range(self.honest + 1)) for test, spec in questions.tests.items())

    def of(self, test: str, spec: dict, run: int) -> int:
        """Answers to one question of a test, in the reference (run 0) or in an honest run."""
        return (self.word if spec.get("statistics") == ["one-word"] else self.text)[1 if run else 0]


# A host that is asked later can be judged on one answer to a question for every six honest ones.
SIZES = {"small": Size(16, 16, (10, 4), (10, 4)), "usual": Size(24, 25, (10, 5), (10, 10)), "large": Size(40, 25, (10, 5), (20, 16))}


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
    each = lambda run: {test: order.size.of(test, spec, run) for test, spec in questions.tests.items()}
    return [(place / (f"honest-{run}.jsonl" if run else "reference.jsonl"), ask.jobs(questions, each(run), seed=run)) for run in range(order.size.honest + 1)]


def expected(order: Order) -> tuple[int, int]:
    """How many questions an order asks, and how many answers it wants."""
    questions = order.questions or from_lists(order.size.words, order.size.texts, seed=0)
    return questions.count, order.size.answers(questions)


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
            base = before + len(jobs) - len(ask.left(jobs, path))
            job.tell(f"Asking {order.label}" if number == 0 else f"Asking {order.label} again, to see how far the model is from itself",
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

    A long session is cut into a reference and three honest runs, which get most of its answers. A short one is the
    reference as a whole.
    """
    job.tell("Making the reference", stage="making", answers=session.ok, total=session.ok)
    try:
        questions = of_session(session)
        counts = Counter(turn.question for turn in load_turns(session) if turn.ok)
        long = min(counts.get(name, 0) for _, name, _, _ in questions.questions()) >= 2 * LEAST
        runs = build.split(session.path, questions, honest=3, share=1 / 3, least=LEAST) if long else [session.path]
    except (QuestionError, BuildError, OSError) as error:
        raise NotBuilt(str(error)) from None
    made = _made(library, name, methods, session.claimed_model or "", label, "trusted-host", questions, runs, {"session": session.id}, session.reasoning)
    job.tell("Done", stage="done", mechanism=made.id, reference=made.reference)
    return made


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
