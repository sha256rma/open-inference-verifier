"""What a host is asked, by the methods that read its answers, and how the asking ends."""
import dataclasses
import random
import time
from collections import Counter
from itertools import combinations
from types import SimpleNamespace

import pytest

from helpers import TESTS, WIDE, Source, wide_reference
from made_up_host import KEY, Host, refusal
from oiv import ask, asking
from oiv.asking import Size, Stopped, asker, dearest, plan, surprising, wanted
from oiv.prices import Listing
from oiv.questions import QuestionSet, save
from oiv.references import folder
from oiv.studio.jobs import Job
from test_library import open_library

SIZE = Size(answers=24, questions=6, firsts=10, counts=3)
ALL = ("token-count", "first-token", "text-audit")
MODEL = "vendor/model-x"
LISTING = Listing("alpha/us", "Alpha", 3e-5, 9e-5, probabilities=True)
TEXT = {q: f"Name one thing from shelf {q[-2:]}. One word." if q.startswith("t1-") else f"Continue the story of house {q[-2:]}." for q in WIDE}
NAMED = {text: q for q, text in TEXT.items()}


def wide_folder(path, **changes):
    """Keeps a reference over the wider made-up world in a folder, with the texts of its questions, and gives it back."""
    made = dataclasses.replace(wide_reference(honest=3), **changes)
    folder.save(made, path)
    save(QuestionSet(made.label, {test: {name: TESTS[test][name] for name in ("temperature", "max_tokens")} | {
        "questions": [{"id": q, "text": TEXT[q]} for q in WIDE if q.startswith(test)]} for test in ("t1", "t3")}), path / "questions.json")
    return made


class Wide(Host):
    """A host that answers the wider questions as one made-up model does. Another `taste` is another model."""

    def __init__(self, taste: int = 1, **more):
        super().__init__(**more)
        self.taste, self.times = taste, Counter()

    def good(self, number, asked, **more):
        question = NAMED[asked.body["messages"][-1]["content"]]
        with self.lock:
            self.times[question] += 1
            draw = random.Random(f"{self.taste} {question} {self.times[question]}")  # the same answers in every run, whichever request comes first
        options, shares = Source(self.taste).liked(question)
        return super().good(number, asked, text=draw.choices(options, shares)[0], **more)


def reference(held: int = 60, honest: int = 60, lists: bool = True, questions: int = 40):
    """Half of the questions want one word. Those are answered in few ways, and the others in many."""
    known = {f"{'wc'[n % 2]}-{n:02}": ("wc"[n % 2], f"Question {n}", {"temperature": 1.0, "max_tokens": 20}) for n in range(questions)}
    info = SimpleNamespace(id="made-up", label="Made up", usable={"token-count": True, "text-audit": True, "first-token": lists},
                           held_each={q: held for q in known}, honest_each={q: honest for q in known},
                           spread={q: (0.9 if q[0] == "c" else 0.2) + int(q[2:]) / 1000 for q in known})
    return info, known


# how often each question is asked -----------------------------------------------------------
def test_the_scale_gets_its_answers_spread_over_the_questions_that_are_answered_in_many_ways():
    each = wanted(*reference(), ("text-audit",), True, SIZE)
    assert each == {q: 4 for q in ("c-39", "c-37", "c-35", "c-33", "c-31", "c-29")}
    wide = wanted(*reference(), ("text-audit",), True, Size(answers=24, questions=120))
    assert len(wide) == 40 and set(wide.values()) == {1}, "with more questions than answers, each is asked once"


def test_a_question_is_asked_no_more_often_than_the_scale_can_read_it():
    assert set(wanted(*reference(held=8), ("text-audit",), True, SIZE).values()) == {2}, "a quarter of what the reference holds"
    assert set(wanted(*reference(held=2), ("text-audit",), True, SIZE).values()) == {1}


def test_the_first_token_gets_many_questions_once():
    each = wanted(*reference(), ("first-token",), True, SIZE)
    assert len(each) == 10 and set(each.values()) == {1} and {q[0] for q in each} == {"w", "c"}


def test_both_share_their_questions():
    each = wanted(*reference(), ALL, True, SIZE)
    assert len(each) == 10 and sorted(each.values()) == [1] * 4 + [4] * 6


def test_a_host_without_probabilities_is_asked_nothing_for_them():
    assert wanted(*reference(), ALL, False, SIZE) == wanted(*reference(), ("text-audit",), False, SIZE)
    assert wanted(*reference(lists=False), ALL, True, SIZE) == wanted(*reference(), ("text-audit",), True, SIZE)
    assert set(wanted(*reference(), ("first-token",), False, SIZE).values()) == {1}


def test_counting_tokens_needs_a_few_questions():
    each = wanted(*reference(), ("token-count",), True, SIZE)
    assert len(each) == 3 and set(each.values()) == {1}


@pytest.mark.parametrize("honest", [0, 5, 11])
def test_the_first_token_asks_twice_where_the_reference_holds_few_honest_answers(honest):
    assert set(wanted(*reference(honest=honest), ("first-token",), True, SIZE).values()) == ({2} if honest < 6 else {1})


# a host that is asked often -----------------------------------------------------------------
def test_a_host_that_is_asked_often_gets_other_questions_each_time():
    found = {tuple(sorted(wanted(*reference(), ("text-audit",), True, SIZE, surprising))) for _ in range(20)}
    assert len(found) > 5 and all(len(names) == 6 for names in found)


def test_a_host_that_is_asked_often_is_asked_out_of_every_question_the_reference_holds():
    """A pick out of the first few alone would be known in full to a host after a few verifications."""
    held, known = reference()
    asked = [wanted(held, known, ("text-audit",), True, SIZE, surprising) for _ in range(200)]
    assert {q for each in asked for q in each} == set(known), "no question is left out for good"
    assert all(len(each) == 6 and set(each.values()) == {4} for each in asked)
    firsts = [wanted(held, known, ("first-token",), True, SIZE, surprising) for _ in range(100)]
    assert {q for each in firsts for q in each} == set(known) and all(len(each) == 10 for each in firsts)


def test_a_reference_with_no_more_questions_than_are_asked_is_asked_whole():
    held, known = reference(questions=10)
    assert all(set(wanted(held, known, ("text-audit",), True, Size(), surprising)) == set(known) for _ in range(5))


def test_a_host_that_is_asked_often_hears_other_questions_first_each_time():
    """The asking stops once the evidence is enough, so the first questions are the ones a host would want to know beforehand."""
    held, known = reference(questions=10)
    library = SimpleNamespace(questions_of=lambda reference: known)
    first = lambda pick: tuple(job.question for job in plan(library, held, LISTING, MODEL, ("text-audit",), pick).jobs[:3])
    assert len({first(surprising) for _ in range(30)}) > 15, "also where every question the reference holds is asked"
    assert len({first(asking.best) for _ in range(3)}) == 1, "the usual pick asks in one order"


def test_no_pick_out_of_a_real_reference_costs_more_than_what_is_shown(wide):
    library, held = wide
    shown = dearest(library, held, LISTING, MODEL)
    assert shown.estimate.requests == len(WIDE) * 5 and shown.most > 0
    for _ in range(10):
        some = plan(library, held, LISTING, MODEL, pick=surprising)
        assert some.most <= shown.most and some.estimate.requests <= shown.estimate.requests


class Fork(Exception):
    """A pick that was not decided yet, with every way it can go."""


def every_plan(library, held, methods):
    """The plan of every pick there is. Each choice is tried at each step, and a later step sees what an earlier one took."""
    found, open_ = [], [[]]
    while open_:
        decided = open_.pop()
        left = list(decided)

        def pick(names, count, times):
            if left:
                return left.pop(0)
            raise Fork([list(some) for some in combinations(names, min(count, len(names)))])

        try:
            found.append(plan(library, held, LISTING, "vendor/model-x", methods, pick))
        except Fork as fork:
            open_ += [[*decided, some] for some in fork.args[0]]
    return found


def uneven(questions: int):
    """A reference with two long questions that it holds few answers to, among short ones that it holds many answers to."""
    long = lambda n: n in (3, 8)
    known = {f"{'wc'[n % 2]}-{n}": ("wc"[n % 2], "pear " * (400 if long(n) else 1 + n % 3), {"temperature": 1.0, "max_tokens": (8, 20)[n % 2]}) for n in range(questions)}
    held = SimpleNamespace(id="made-up", label="Made up", usable={"token-count": True, "text-audit": True, "first-token": True},
                           held_each={q: 4 if long(int(q[2:])) else 24 - 4 * (int(q[2:]) % 3) for q in known},
                           honest_each={q: 12 for q in known}, spread={q: int(q[2:]) / 10 for q in known})
    return SimpleNamespace(questions_of=lambda reference: known), held


@pytest.mark.parametrize("questions", [8, 11])  # too few for the first token to ask each of them once, and enough
@pytest.mark.parametrize("methods", [ALL, ("text-audit",), ("first-token",), ("token-count",)])
def test_what_is_shown_is_the_most_that_any_pick_can_come_to(methods, questions, monkeypatch):
    """The dearest questions are not the ones that are asked most often, and a question that one step leaves is there for the next."""
    monkeypatch.setattr(asking, "SIZE", Size(answers=12, questions=2, firsts=4, counts=2))
    library, held = uneven(questions)
    shown, plans = dearest(library, held, LISTING, MODEL, methods), every_plan(library, held, methods)
    assert len(plans) > 20
    for some in plans:
        assert some.estimate.requests <= shown.estimate.requests and some.most <= shown.most
        assert some.estimate.dollars <= shown.estimate.dollars * (1 + 1e-9)
    assert shown.estimate.requests == max(some.estimate.requests for some in plans), "and it is no more than a pick can reach"
    if len(methods) == 1:
        assert shown.estimate.dollars == pytest.approx(max(some.estimate.dollars for some in plans))
    assert all(some.estimate.tokens_in <= shown.estimate.tokens_in and some.estimate.tokens_out <= shown.estimate.tokens_out for some in plans)


# asking a host ------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def wide(tmp_path_factory):
    """A library that holds one reference of the wider made-up world. It is made once, since that takes a moment."""
    root = tmp_path_factory.mktemp("wide")
    (root / "config.toml").write_text(f'[studio]\ncache = "{root}/cache"\ndata = "{root}/data"\n')
    library, _ = open_library(root)
    wide_folder(library.home.place("references", "my-model-x"), model=MODEL)
    return library, library.info("my-model-x")


@pytest.fixture
def served(wide, monkeypatch):
    """A host behind the router's address that answers as the reference's source does, and a function that asks it."""
    library, held = wide
    monkeypatch.setattr(asking, "STEP", 0.005)
    monkeypatch.setattr(ask, "WAITS", (0.01, 0.01, 0.01, 0.01))
    with Wide() as host:
        monkeypatch.setattr(asking, "ROUTER", host.url)
        paid = []
        host.paid = paid
        host.ask = lambda so_far=lambda got, **view: False: asker(library, KEY, LISTING, MODEL, {}, Job("live", "one"), paid=paid.append)(held, ("text-audit",), so_far)
        host.planned = plan(library, held, LISTING, MODEL, ("text-audit",))
        yield host


def test_the_asking_stops_once_the_reading_is_over_and_keeps_what_was_on_its_way(served):
    served.bend = lambda number, asked: time.sleep(0.3) if number >= 10 else None  # the first ten answers come at once, and the next ones take a while

    answers, asked = served.ask(lambda got, **view: len(got) >= 10)
    assert asked["most"] == len(served.planned.jobs) == len(WIDE) * 5, "what was planned is told beside what was asked"
    assert 18 <= len(answers) == asked["answers"] == len(served.requests) <= 34, "the eight calls on their way came back and were kept, and no more went out"
    assert asked["dollars"] == pytest.approx(served.billed) and asked["dollars"] < served.planned.most / 4 and asked["trouble"] == ""


def test_what_a_run_cost_is_told_once_at_its_end(served):
    _, asked = served.ask()
    assert served.paid == [pytest.approx(served.billed)] and asked["dollars"] == pytest.approx(served.billed) and asked["answers"] == len(WIDE) * 5


def test_a_call_whose_bill_never_came_counts_as_the_most_it_can_have_cost(served, monkeypatch):
    monkeypatch.setattr(ask, "run", lambda *given, **more: ask.Summary(3, 1, 0.01, 0.1, "", "", unsure=0.02))
    _, asked = served.ask()
    assert served.paid == [pytest.approx(0.03)] and asked["dollars"] == 0.01, "a report keeps what the router reported"
    monkeypatch.setattr(ask, "run", lambda *given, **more: ask.Summary(0, 1, 0.0, 0.1, "failures", "Nothing came back.", unsure=0.02))
    with pytest.raises(Stopped, match="Nothing came back"):
        served.ask()
    assert served.paid == [pytest.approx(0.03), pytest.approx(0.02)], "also where the asking ends without one answer"


def test_a_host_whose_answers_hold_nothing_is_counted_with_what_they_can_have_cost(served):
    served.bend = lambda number, asked: {"id": f"gen-{number}"}  # status 200, and no answer in it
    with pytest.raises(Stopped):
        served.ask()
    assert len(served.paid) == 1 and 0 < served.paid[0] <= served.planned.most and served.requests


def test_a_reading_that_breaks_ends_the_asking_and_what_was_spent_is_told(served):
    served.wait = 0.01

    def breaks(got, **view):
        raise RuntimeError("the reading broke")

    with pytest.raises(RuntimeError, match="the reading broke"):
        served.ask(breaks)
    sent = len(served.requests)
    time.sleep(0.15)
    assert len(served.requests) == sent < len(served.planned.jobs) / 2, "nothing is asked behind the back of a reading that is gone"
    assert served.paid == [pytest.approx(served.billed)] and served.billed > 0


def test_a_run_that_breaks_without_a_figure_counts_as_the_most_it_was_planned_to_cost(served, monkeypatch):
    def broken(*given, **more):
        raise RuntimeError("a fault")

    monkeypatch.setattr(ask, "run", broken)
    with pytest.raises(RuntimeError, match="a fault"):
        served.ask()
    assert served.paid == [served.planned.most] and served.planned.most > 0


def test_an_asking_that_sent_nothing_tells_no_cost(served, monkeypatch):
    served.bend = lambda number, asked: refusal(401, "No such key")
    with pytest.raises(Stopped):
        served.ask()
    assert sum(served.paid) == 0, "a host that refused the key was paid nothing"
    del served.paid[:]
    monkeypatch.setattr(asking, "plan", lambda *given, **more: {}["no plan"])
    with pytest.raises(KeyError):
        served.ask()
    assert served.paid == [], "and where no question went out, there is nothing to tell"
