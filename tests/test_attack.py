"""Attacking a mechanism. Honest and attacked sessions made from a reference, and what a mark makes of them."""
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest

from helpers import QUESTIONS, Maker, make_reference
from oiv import attack
from oiv.references.model import Answer, Run
from oiv.verify import DEFAULT_MARKS, Judge, as_turns

EIGHT = {question: 8 for question in QUESTIONS}
OTHER = Maker(tilt=0.3, prompt_tokens=13).answers(20, seed=5)


@pytest.fixture(scope="module")
def judge():
    return Judge(make_reference(honest=5))


def run(judge, method="text-audit", other=OTHER, share=100, **more):
    return attack.run(judge, method, other, share, **{"profile": EIGHT, "sessions": 30, **more})


# the numbers are the ones a verification gives ----------------------------------------------
@pytest.mark.parametrize("method", list(DEFAULT_MARKS))
def test_a_whole_honest_run_measures_what_a_verification_of_it_measures(judge, method):
    found = run(judge, method)
    for honest, measured in zip(judge.reference.honest, found.honest):
        (part,) = judge.judge(as_turns(honest.answers), [method], exclude=honest.digest).parts
        assert measured == pytest.approx(attack.place(part))


def test_a_value_is_told_in_the_unit_its_mark_is_kept_in():
    part = lambda method, value, **detail: SimpleNamespace(method=method, value=value, detail=detail)
    assert attack.place(part("token-count", 3)) == 3 and attack.place(part("text-audit", 2.5)) == 2.5
    assert attack.place(part("first-token", 0.6, largest_baseline=0.2)) == pytest.approx(3.0)
    assert attack.place(part("first-token", 0.0, largest_baseline=0.0)) == 0.0
    assert attack.place(part("first-token", 0.1, largest_baseline=0.0)) == float("inf")
    assert attack.place(part("text-audit", None)) is None


@pytest.mark.parametrize("method", list(DEFAULT_MARKS))
def test_another_model_lies_past_the_mark_and_the_real_one_mostly_before_it(judge, method):
    found, mark = run(judge, method), DEFAULT_MARKS[method]
    assert len(found.honest) == len(found.attacked) == 30
    assert attack.through(found.attacked, mark) == 0
    assert attack.flagged(found.honest, mark) <= 6


def test_a_few_swapped_calls_are_harder_to_see_than_many(judge):
    middle = [float(np.median(run(judge, share=share).attacked)) for share in (5, 40, 100)]
    assert middle[0] < middle[1] < middle[2]


# how sessions are made --------------------------------------------------------------------
def test_the_share_that_was_asked_for_is_swapped_and_the_questions_stay():
    honest, rng = Maker().answers(8, seed=1), np.random.default_rng(0)
    mixed = attack.swapped(honest, OTHER, 25, rng)
    assert sum(a.prompt_tokens == 13 for a in mixed) == 10 and len(mixed) == len(honest) == 40
    assert [a.question for a in mixed] == [a.question for a in honest]
    assert sum(a.prompt_tokens == 13 for a in attack.swapped(honest, OTHER, 1, rng)) == 1, "one call at least"
    assert all(a.prompt_tokens == 13 for a in attack.swapped(honest, OTHER, 100, rng))


def test_no_answer_of_the_other_model_is_used_twice():
    honest = Maker().answers(8, seed=1)
    few = [Answer(q, f"{q} {i}") for q in QUESTIONS for i in range(3)]
    mixed = attack.swapped(honest, few, 100, np.random.default_rng(0))
    assert len({a.text for a in mixed}) == len(mixed) == 15, "calls the other model has no answer for are left out"


def test_a_saved_answer_is_one_real_answer_given_every_time():
    honest = Maker().answers(8, seed=1)
    same = attack.repeated(honest, np.random.default_rng(0))
    texts = {q: {a.text for a in same if a.question == q} for q in QUESTIONS}
    assert all(len(found) == 1 for found in texts.values()) and Counter(a.question for a in same) == Counter(EIGHT)
    assert all(found <= {a.text for a in honest if a.question == q} for q, found in texts.items())


def test_only_the_text_audit_sees_a_saved_answer(judge):
    assert attack.through(run(judge, "text-audit", other=None).attacked, DEFAULT_MARKS["text-audit"]) == 0
    assert attack.through(run(judge, "token-count", other=None).attacked, 0) == 30


def test_sessions_are_as_long_as_the_one_that_was_verified(judge, monkeypatch):
    sizes = []
    real = Judge.judge
    monkeypatch.setattr(Judge, "judge", lambda self, turns, *a, **k: sizes.append(Counter(t.question for t in turns)) or real(self, turns, *a, **k))
    run(judge, profile={"t1-fruit": 3, "t3-rivers": 2, "elsewhere": 5}, sessions=8)
    drawn = [size for size in sizes if size["t1-fruit"] != 8]
    assert drawn and all(size == {"t1-fruit": 3, "t3-rivers": 2} for size in drawn)


def test_honest_runs_on_other_software_count_as_honest_and_never_as_an_attack():
    reference = make_reference(honest=5)
    reference.altered = [Run("honest-elsewhere--other-software", Maker().answers(8, seed=300)),
                         Run("4-bit--small.copy", Maker(tilt=0.3).answers(8, seed=301))]
    assert [name for name, _ in attack.copies(reference)] == ["4-bit--small.copy"]
    assert run(Judge(reference)).runs == 6


def test_a_reference_with_no_honest_run_is_split_and_never_held_against_itself():
    judge = Judge(make_reference(honest=0))
    found = run(judge)
    assert found.runs == 0 and len(found.honest) == 30
    assert attack.flagged(found.honest, DEFAULT_MARKS["text-audit"]) <= 6 and attack.through(found.attacked, DEFAULT_MARKS["text-audit"]) == 0


def test_the_same_attack_gives_the_same_picture(judge):
    assert run(judge, share=30) == run(judge, share=30)


def test_the_honest_sessions_are_the_same_for_every_attack(judge):
    assert run(judge, share=30).honest == run(judge, share=100).honest == run(judge, other=None).honest


def test_every_session_is_told_as_it_lands(judge):
    heard = []
    found = run(judge, told=heard.append, sessions=10)
    assert [len(h.honest) + len(h.attacked) for h in heard] == list(range(1, 21)) and heard[-1] == found
    assert heard[3].honest == found.honest[:len(heard[3].honest)]


def test_it_ends_when_it_is_stopped(judge):
    heard = []
    run(judge, told=heard.append, stopped=lambda: len(heard) >= 4)
    assert len(heard) == 4


def test_answers_that_cannot_be_used_are_refused(judge):
    with pytest.raises(ValueError, match="other questions"):
        run(judge, other=[Answer("t9-colour", "Blue")])
    with pytest.raises(ValueError, match="token probabilities"):
        run(judge, "first-token", other=[Answer(a.question, a.text, 13) for a in OTHER])
    with pytest.raises(ValueError, match="token counts"):
        run(judge, "token-count", other=[Answer(a.question, a.text) for a in OTHER])


# what a mark makes of it ------------------------------------------------------------------
def test_what_lies_on_the_mark_passes_as_it_does_in_a_verification():
    assert attack.flagged([0, 1, 2, 3], 2) == 1 and attack.through([0, 1, 2, 3], 2) == 3


@pytest.mark.parametrize("honest, attacked, said", [
    ([0] * 100, [9] * 100, "holds"),
    ([0] * 95 + [9] * 5, [9] * 95 + [0] * 5, "holds"),
    ([0] * 94 + [9] * 6, [9] * 100, "strict"),
    ([0] * 100, [9] * 94 + [0] * 6, "loose"),
    ([0] * 50 + [9] * 50, [9] * 50 + [0] * 50, "both"),
])
def test_the_verdict_says_which_side_goes_wrong(honest, attacked, said):
    assert attack.verdict(honest, attacked, 5) == said


def test_an_attack_no_mark_can_tell_apart_is_named():
    assert not attack.separable([0] * 100, [0] * 100)
    assert attack.separable([0] * 100, [9] * 100)
    assert attack.separable([0] * 95 + [9] * 5, [5] * 100)
