"""What a host is asked, by the methods that read its answers."""
from itertools import combinations
from types import SimpleNamespace

import pytest

from oiv import asking
from oiv.asking import Size, dearest, plan, surprising, wanted
from oiv.prices import Listing
from test_library import open_library, world  # noqa: F401  the made-up data folder

SIZE = Size(texts=6, times=8, firsts=10, counts=3)
ALL = ("token-count", "first-token", "text-audit")
LISTING = Listing("alpha/us", "Alpha", 3e-5, 9e-5, probabilities=True)


def reference(honest: int = 60, lists: bool = True, questions: int = 40):
    """Half of the questions want one word. Those are answered in few ways, and the others in many."""
    known = {f"{'wc'[n % 2]}-{n:02}": ("wc"[n % 2], f"Question {n}", {"temperature": 1.0, "max_tokens": 20}) for n in range(questions)}
    held = SimpleNamespace(usable={"token-count": True, "text-audit": True, "first-token": lists}, honest_each={q: honest for q in known},
                           spread={q: (0.9 if q[0] == "c" else 0.2) + int(q[2:]) / 1000 for q in known})
    return held, known


def test_the_text_audit_gets_the_questions_that_are_answered_in_many_ways_and_several_answers_to_each():
    each = wanted(*reference(), ("text-audit",), True, SIZE)
    assert each == {q: 8 for q in ("c-39", "c-37", "c-35", "c-33", "c-31", "c-29")}
    assert set(wanted(*reference(honest=20), ("text-audit",), True, SIZE).values()) == {3}, "six honest answers carry one"


def test_the_first_token_gets_many_questions_once():
    each = wanted(*reference(), ("first-token",), True, SIZE)
    assert len(each) == 10 and set(each.values()) == {1} and {q[0] for q in each} == {"w", "c"}


def test_both_share_their_questions():
    each = wanted(*reference(), ALL, True, SIZE)
    assert len(each) == 10 and sorted(each.values()) == [1] * 4 + [8] * 6


def test_a_host_without_probabilities_is_asked_nothing_for_them():
    assert wanted(*reference(), ALL, False, SIZE) == wanted(*reference(), ("text-audit",), False, SIZE)
    assert wanted(*reference(lists=False), ALL, True, SIZE) == wanted(*reference(), ("text-audit",), True, SIZE)
    assert set(wanted(*reference(), ("first-token",), False, SIZE).values()) == {1}


def test_counting_tokens_needs_a_few_questions():
    each = wanted(*reference(), ("token-count",), True, SIZE)
    assert len(each) == 3 and set(each.values()) == {1}


@pytest.mark.parametrize("honest", [0, 5, 11])
def test_a_reference_with_few_honest_answers_gets_more_questions(honest):
    each = wanted(*reference(honest=honest), ("text-audit",), True, SIZE)
    assert len(each) == 10 and set(each.values()) == {4}
    assert set(wanted(*reference(honest=honest), ("first-token",), True, SIZE).values()) == ({2} if honest < 6 else {1})


def test_a_host_that_is_asked_often_gets_other_questions_each_time():
    found = {tuple(sorted(wanted(*reference(), ("text-audit",), True, SIZE, surprising))) for _ in range(20)}
    assert len(found) > 5 and all(len(names) == 6 for names in found)


def test_a_host_that_is_asked_often_is_asked_out_of_every_question_the_reference_can_carry():
    """A pick out of the first few alone would be known in full to a host after a few verifications."""
    held, known = reference()
    asked = [wanted(held, known, ("text-audit",), True, SIZE, surprising) for _ in range(200)]
    assert {q for each in asked for q in each} == set(known), "no question is left out for good"
    assert all(len(each) == 6 and set(each.values()) == {8} for each in asked)
    firsts = [wanted(held, known, ("first-token",), True, SIZE, surprising) for _ in range(100)]
    assert {q for each in firsts for q in each} == set(known) and all(len(each) == 10 for each in firsts)


def test_a_question_the_reference_cannot_carry_is_never_drawn():
    held, known = reference()
    thin = sorted(known)[:8]
    held.honest_each.update({q: 11 for q in thin})  # one answer of a host at most, and the text audit wants two
    drawn = {q for _ in range(200) for q in wanted(held, known, ("text-audit",), True, SIZE, surprising)}
    assert drawn == set(known) - set(thin)


def test_a_reference_with_no_more_questions_than_are_asked_is_asked_whole():
    held, known = reference(questions=10)
    assert all(set(wanted(held, known, ("text-audit",), True, Size(texts=25), surprising)) == set(known) for _ in range(5))


def test_no_pick_of_questions_costs_more_than_what_is_shown(world):  # noqa: F811
    library, _ = open_library(world)
    reference = library.info("model-x.maker")
    shown = dearest(library, reference, LISTING, "vendor/model-x")
    for _ in range(10):
        some = plan(library, reference, LISTING, "vendor/model-x", pick=surprising)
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
    """A reference with two long questions that it can carry few answers to, among short ones that it can carry many to."""
    long = lambda n: n in (3, 8)
    known = {f"{'wc'[n % 2]}-{n}": ("wc"[n % 2], "pear " * (400 if long(n) else 1 + n % 3), {"temperature": 1.0, "max_tokens": (8, 20)[n % 2]}) for n in range(questions)}
    held = SimpleNamespace(id="made-up", label="Made up", usable={"token-count": True, "text-audit": True, "first-token": True},
                           honest_each={q: 12 if long(int(q[2:])) else 48 - 6 * (int(q[2:]) % 3) for q in known}, spread={q: int(q[2:]) / 10 for q in known})
    return SimpleNamespace(questions_of=lambda reference: known), held


@pytest.mark.parametrize("questions", [8, 11])  # too few for a yardstick of the reference's own, and enough for one
@pytest.mark.parametrize("methods", [ALL, ("text-audit",), ("first-token",), ("token-count",)])
def test_what_is_shown_is_the_most_that_any_pick_can_come_to(methods, questions, monkeypatch):
    """The dearest questions are not the ones that are asked most often, and a question that one step leaves is there for the next."""
    monkeypatch.setattr(asking, "SIZE", Size(texts=2, times=8, firsts=4, counts=2))
    library, held = uneven(questions)
    shown, plans = dearest(library, held, LISTING, "vendor/model-x", methods), every_plan(library, held, methods)
    assert len(plans) > 20
    for some in plans:
        assert some.estimate.requests <= shown.estimate.requests and some.most <= shown.most
        assert some.estimate.dollars <= shown.estimate.dollars * (1 + 1e-9)
    assert shown.estimate.requests == max(some.estimate.requests for some in plans), "and it is no more than a pick can reach"
    if len(methods) == 1:
        assert shown.estimate.dollars == pytest.approx(max(some.estimate.dollars for some in plans))
    assert all(some.estimate.tokens_in <= shown.estimate.tokens_in and some.estimate.tokens_out <= shown.estimate.tokens_out for some in plans)
