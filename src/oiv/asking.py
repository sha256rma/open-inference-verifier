"""Asks the host of a session the questions of a reference.

A session that was never meant as a test holds none of the reference's questions. Its host
can be asked them now, which costs money and is only done after somebody saw the price and
pressed the button. The questions go through the router to that one host, pinned by its tag.
Nothing out of the session is sent.

The answers are kept in the data folder as they come, in the form of spec/probe-runs.md, and
are judged while more of them arrive.
"""
from __future__ import annotations

import json
import math
import random
import secrets
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

from oiv import ask
from oiv.home import Home, HomeError
from oiv.library import Library
from oiv.evidence import HOST_PART
from oiv.mechanisms.first_token import MIN_REQUESTS
from oiv.mechanisms.samples import LEAST_QUESTIONS, POOL
from oiv.pipeline import ReferenceInfo
from oiv.prices import ROUTER, Listing
from oiv.questions import QuestionSet, save
from oiv.sessions.probe_runs import Session, load_turns, turn_of
from oiv.verify import METHODS

KEY = "openrouter"  # the name the router's key is kept under
STEP = 0.4  # seconds between two looks at the answers that came


class Stopped(RuntimeError):
    """The host could not be asked. The message is a sentence for a reader."""


@dataclass(frozen=True)
class Size:
    """How much a host is asked at most. The reading stops as soon as the evidence is enough, which mostly takes far fewer."""
    answers: int = 240  # for the scale, spread over as many questions as the reference holds
    questions: int = 120  # the most questions they are spread over
    firsts: int = 40  # questions for the first token, each asked once
    counts: int = 10  # questions when only tokens are counted


SIZE = Size()


@dataclass(frozen=True)
class Plan:
    """What would be asked of whom, and the most it can cost."""
    listing: Listing
    model: str
    questions: QuestionSet
    jobs: list[ask.Job]
    estimate: ask.Estimate

    @property
    def price(self) -> ask.Price:
        return ask.Price(self.listing.prompt, self.listing.completion)

    @property
    def most(self) -> float:
        """What is shown before the press, and what is never gone over. It is a whole number of cents, rounded up."""
        return math.ceil((self.estimate.dollars or 0) * 100 - 1e-9) / 100


def _in_turns(known: dict[str, tuple], left_out=()) -> list[str]:
    """Questions out of every test, one of each in turn."""
    tests: dict[str, list[str]] = {}
    for name, (test, _, _) in known.items():
        if name not in left_out:
            tests.setdefault(test, []).append(name)
    return [names[place] for place in range(max(map(len, tests.values()), default=0)) for names in tests.values() if place < len(names)]


def best(names: list[str], count: int, times) -> list[str]:
    """The first ones of a list that starts with the questions that tell models apart best."""
    return names[:count]


def surprising(names: list[str], count: int, times) -> list[str]:
    """Other ones each time, drawn from every question the reference can carry for the method.

    The pool is fixed by the reference. A host that is asked often has seen all of it after a while, and can keep an answer
    ready for each question. The pick is not fixed. It is drawn anew each time from the system's own source of chance, and
    the draw sets the order of asking as well. So a host cannot know which of the questions come next, or which of them
    come at all before the evidence is enough and the asking stops. A pool with no more questions than are asked is planned
    whole each time. Then the order alone is open, which hides nothing from a host that keeps an answer ready for each.
    """
    return random.SystemRandom().sample(names, min(count, len(names)))


def wanted(reference: ReferenceInfo, known: dict[str, tuple], methods, probabilities: bool, size: Size, pick=best) -> dict[str, int]:
    """How often each question is asked at most, by its id, for the methods that will read the answers.

    The scale reads one answer to each question in turn, so its answers are spread over many questions, those first that the
    reference itself answers in many ways. A question is asked no more often than the scale can read it, which is a
    part of what the reference holds for it. `pick` takes a number of questions out of a list, and hears how often
    each of them would be asked.
    """
    each: dict[str, int] = {}
    take = lambda names, count, times: {name: times(name) for name in pick(names, count, times)}
    carried = {q: reference.honest_each.get(q, 0) // POOL for q in known}
    if "text-audit" in methods and reference.usable.get("text-audit"):
        room = {q: max(1, reference.held_each.get(q, 0) // HOST_PART) for q in known}
        rich = sorted(known, key=lambda q: -reference.spread.get(q, 0))
        over = min(len(rich), size.questions)
        each = take(rich, over, lambda q: min(room[q], math.ceil(size.answers / max(1, over))))
    if "first-token" in methods and reference.usable.get("first-token") and probabilities:
        once = 1 if sum(count >= 1 for count in carried.values()) >= LEAST_QUESTIONS else MIN_REQUESTS
        each |= take(_in_turns(known, each), max(0, size.firsts - len(each)), lambda q: once)
    return each or take(_in_turns(known), size.counts, lambda q: 1)


def plan(library: Library, reference: ReferenceInfo, listing: Listing, model: str, methods=METHODS, pick=best) -> Plan:
    """What a host is asked, and what it can cost."""
    known, price = library.questions_of(reference), ask.Price(listing.prompt, listing.completion)
    each, tests = wanted(reference, known, methods, listing.probabilities, SIZE, pick), {}
    for name in each:
        test, text, spec = known[name]
        tests.setdefault(test, {**spec, "questions": []})["questions"].append({"id": name, "text": text})
    questions = QuestionSet(reference.label, tests)
    jobs = ask.jobs(questions, each)
    return Plan(listing, model, questions, jobs, ask.estimate(jobs, price))


def dearest(library: Library, reference: ReferenceInfo, listing: Listing, model: str, methods=METHODS) -> Plan:
    """The most that any pick of questions can come to, for a host that gets other ones each time.

    The requests, the tokens and the dollars of its estimate are each the most that a pick can reach, and no one pick has to
    reach all of them, since the dearest questions need not be the ones that are asked most often. Each step of `wanted`
    takes as many questions as it can get, whatever the pick. So a step can come to no more than its dearest questions do,
    out of the ones it is offered and the ones an earlier step took, which another pick would have left to it.
    """
    known, price = library.questions_of(reference), ask.Price(listing.prompt, listing.completion)
    alone = {name: ask.estimate([ask.jobs(QuestionSet("", {test: {**spec, "questions": [{"id": name, "text": text}]}}), 1)[0]], price)
             for name, (test, text, spec) in known.items()}
    steps, taken = [], []

    def pick(names, count, times):
        chosen = sorted(names, key=lambda name: alone[name].dollars * times(name), reverse=True)[:count]
        steps.append(([*names, *taken], len(chosen), times))
        taken.extend(chosen)
        return chosen

    planned = plan(library, reference, listing, model, methods, pick)
    most = lambda worth: sum(sum(sorted((getattr(alone[name], worth) * times(name) for name in names), reverse=True)[:count])
                             for names, count, times in steps)
    return replace(planned, estimate=ask.Estimate(most("requests"), most("tokens_in"), most("tokens_out"), most("dollars")))


def folder(home: Home, run: str) -> Path:
    return home.place("runs", run)


def run_of(home: Home, run: str) -> Session | None:
    """A run made here, as a session whose answers can be read like those of any other."""
    try:
        path = folder(home, run) / "answers.jsonl"
    except HomeError:  # an address can name anything, and this is no name of a run
        return None
    if not path.is_file():
        return None
    return Session(id=run, source="", path=path, tag=None, route=run, route_info=None, claimed_model=None, via=None,
                   questions=path.with_name("questions.json"), settings={})


def answers_of(home: Home, run: str) -> list:
    """The answers a run holds so far, with the text of each question."""
    session = run_of(home, run)
    return load_turns(session) if session else []


def asker(library: Library, key: str, listing: Listing, model: str, about: dict, job, pick=best, paid=None):
    """What `verifying.verify` calls to get answers for a reference. `about` says in the run's own file what it was made for.

    `paid` hears once what a run of questions can have cost, however that run ends. That is what the router reported, and for
    a call whose bill never came the most it can have cost. A run that broke and left no figure counts as the most it was
    planned to cost. An asking that sent nothing tells nothing.
    """
    def get(reference: ReferenceInfo, methods, so_far) -> tuple[list, dict]:
        planned = plan(library, reference, listing, model, methods, pick)
        run = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
        place = folder(library.home, run)
        facts = {"host": listing.host, "tag": listing.tag, "model": model, "reference": reference.id, "at": time.time(), **about}
        library.home.write(place / "run.json", json.dumps(facts, indent=1, ensure_ascii=False) + "\n")
        save(planned.questions, place / "questions.json")
        answers, total, ended, enough = [], len(planned.jobs), {}, threading.Event()

        def told(news: ask.Told) -> None:
            answers.append(turn_of(len(answers), news.last))

        def work() -> None:
            try:
                ended["summary"] = ask.run(ask.Host(ROUTER, model, listing.tag, key, reference.reasoning), planned.jobs, place / "answers.jsonl",
                                           told=told, stop=_Either(job.stop, enough), budget=planned.most, price=planned.price)
            except Exception as error:  # it goes on in the thread that waits for this one
                ended["error"] = error

        job.tell(f"Asking {listing.host}", stage="asking", asked=run, answers=0, total=total)
        worker, judged = threading.Thread(target=work, name="oiv-asking", daemon=True), 0
        worker.start()
        try:
            while worker.is_alive():
                worker.join(STEP)
                if len(answers) > judged:
                    judged = len(answers)
                    if so_far(answers[:judged], said=f"Asking {listing.host}", asked=run, most=total):
                        enough.set()  # the calls on their way are paid for, so they are waited for and kept
        except BaseException:  # the reading broke. No more is asked, and the calls on their way are waited for as well
            enough.set()
            worker.join()
            raise
        finally:
            if paid is not None:
                paid(ended["summary"].dollars + ended["summary"].unsure if "summary" in ended else planned.most)
        if "error" in ended:
            raise ended["error"]
        summary: ask.Summary = ended["summary"]
        if not summary.done:  # what was paid for is judged, even when the asking broke off after it
            raise Stopped(summary.trouble)
        early = enough.is_set() and summary.stopped == "asked" and not (job.stop is not None and job.stop.is_set())
        return answers, {"run": run, "host": listing.host, "tag": listing.tag, "answers": summary.done, "failed": summary.failed,
                         "dollars": summary.dollars, "questions": planned.questions.count, "most": total,
                         "trouble": "" if early else summary.trouble}
    return get


class _Either:
    """Set once one of two signs to stop is. One of them can be missing."""

    def __init__(self, *signs):
        self._signs = [sign for sign in signs if sign is not None]

    def is_set(self) -> bool:
        return any(sign.is_set() for sign in self._signs)
