"""What a host is asked, by the methods that read its answers."""
from types import SimpleNamespace

import pytest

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
    assert len(found) > 5 and all(q[0] == "c" for names in found for q in names) and all(len(names) == 6 for names in found)


def test_no_pick_of_questions_costs_more_than_what_is_shown(world):  # noqa: F811
    library, _ = open_library(world)
    reference = library.info("model-x.maker")
    shown = dearest(library, reference, LISTING, "vendor/model-x")
    for _ in range(10):
        some = plan(library, reference, LISTING, "vendor/model-x", pick=surprising)
        assert some.most <= shown.most and some.estimate.requests <= shown.estimate.requests
