"""Judging one set of answers against one reference, with no other session needed."""
from dataclasses import replace

import pytest

from conftest import DECOY_SECRETS
from helpers import QUESTIONS, Maker, make_reference, turns
from oiv.verify import DEFAULT_MARKS, METHODS, Judge, as_turns, held


@pytest.fixture(scope="module")
def judge():
    return Judge(make_reference())


def by_method(result):
    return {part.method: part for part in result.parts}


def test_answers_of_the_same_maker_match_and_a_tilted_one_differs(judge):
    honest = judge.judge(turns(Maker().answers(20, seed=5)), METHODS)
    assert honest.outcome == "match" and honest.done
    assert {part.method: part.outcome for part in honest.parts} == {m: "match" for m in METHODS}
    tilted = judge.judge(turns(Maker(tilt=0.3).answers(20, seed=5)), METHODS)
    assert tilted.outcome == "differs"
    assert by_method(tilted)["token-count"].outcome == "match", "the tilted maker counts its prompts the same way"
    assert by_method(tilted)["text-audit"].outcome == "differs" and by_method(tilted)["first-token"].outcome == "differs"


def test_one_mechanism_that_differs_is_enough(judge):
    result = judge.judge(turns(Maker(prompt_tokens=13).answers(20, seed=5)), METHODS)
    assert result.outcome == "differs"
    parts = by_method(result)
    assert parts["token-count"].outcome == "differs" and parts["token-count"].value == len(QUESTIONS)
    assert parts["text-audit"].outcome == "match"


def test_only_the_chosen_methods_run(judge):
    result = judge.judge(turns(Maker(prompt_tokens=13).answers(20, seed=5)), ["text-audit"])
    assert [part.method for part in result.parts] == ["text-audit"]
    assert result.outcome == "match"


def test_a_part_says_what_it_measured_and_the_line_it_is_held_against(judge):
    result = judge.judge(turns(Maker().answers(20, seed=5)), METHODS)
    parts = by_method(result)
    assert parts["token-count"].mark == DEFAULT_MARKS["token-count"] == 0 and parts["token-count"].unit == "questions"
    assert parts["text-audit"].mark == DEFAULT_MARKS["text-audit"] == 2.772 and parts["text-audit"].value < 2.772
    first = parts["first-token"]
    assert first.mark == pytest.approx(DEFAULT_MARKS["first-token"] * first.detail["largest_baseline"])
    assert all(part.answers == 100 for part in result.parts) and result.answers == result.total == 100


def test_a_mark_of_ones_own_changes_the_outcome_and_not_the_value():
    reference = make_reference()
    answers = turns(Maker(prompt_tokens=13).answers(20, seed=5))
    usual = by_method(Judge(reference).judge(answers, METHODS))
    loose = by_method(Judge(reference, {"token-count": 5, "text-audit": 50.0}).judge(answers, METHODS))
    assert usual["token-count"].outcome == "differs" and loose["token-count"].outcome == "match"
    assert loose["token-count"].value == usual["token-count"].value and loose["token-count"].mark == 5
    strict = by_method(Judge(reference, {"text-audit": -50.0, "first-token": 0.0}).judge(answers, METHODS))
    assert strict["text-audit"].outcome == "differs" and strict["text-audit"].value == usual["text-audit"].value
    assert strict["first-token"].outcome == "differs"


def test_a_measurement_can_be_held_against_other_marks_afterwards(judge):
    answers = turns(Maker(prompt_tokens=13).answers(20, seed=5))
    marks = {"token-count": 5, "text-audit": -50.0, "first-token": 0.0}
    usual, other = judge.judge(answers, METHODS), Judge(make_reference(), marks).judge(answers, METHODS)
    assert tuple(held(part, marks) for part in usual.parts) == other.parts
    assert [held(part, {}) for part in other.parts] == list(usual.parts)
    nothing = judge.judge([], METHODS).parts[0]
    assert held(nothing, marks) == nothing


def test_it_tells_how_far_it_has_come_and_ends_with_the_same_result_it_returns(judge):
    heard = []
    answers = turns(Maker().answers(20, seed=5))
    result = judge.judge(answers, METHODS, told=heard.append, steps=10)
    assert [h.answers for h in heard] == [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    assert [h.done for h in heard] == [False] * 9 + [True]
    assert heard[-1] == result
    assert result == judge.judge(answers, METHODS), "a result does not depend on being watched"
    few = []
    judge.judge(answers[:3], METHODS, told=few.append, steps=10)
    assert [h.answers for h in few] == [1, 2, 3]


def test_too_few_answers_are_no_match(judge):
    one_each = turns(Maker().answers(1, seed=5))
    result = judge.judge(one_each, ["text-audit", "first-token"])
    assert result.outcome == "unclear"
    assert {part.outcome for part in result.parts} == {"not-enough"}
    assert all(part.why for part in result.parts), "a reader is told what is missing"


def test_an_unclear_method_does_not_undo_a_match(judge):
    one_each = turns(Maker().answers(1, seed=5))
    result = judge.judge(one_each, METHODS)
    assert by_method(result)["token-count"].outcome == "match" and result.outcome == "match"


def test_a_method_the_answers_hold_nothing_for_says_so(judge):
    bare = [replace(t, first_token=None, prompt_tokens=None) for t in turns(Maker().answers(20, seed=5))]
    parts = by_method(judge.judge(bare, METHODS))
    assert parts["first-token"].outcome == "cannot" and "probabilities" in parts["first-token"].why
    assert parts["token-count"].outcome == "cannot" and "token" in parts["token-count"].why
    assert parts["text-audit"].outcome == "match"


def test_questions_the_reference_does_not_hold_are_no_match(judge):
    strange = [replace(t, question="t9-" + t.question) for t in turns(Maker().answers(20, seed=5))]
    result = judge.judge(strange, METHODS)
    assert result.outcome == "unclear"
    assert {part.outcome for part in result.parts} == {"cannot"}
    assert all("question" in part.why for part in result.parts)


def test_a_reference_that_holds_nothing_for_a_method_says_so():
    whole = make_reference()
    for run in [whole.run, *whole.honest]:
        for answer in run.answers:
            object.__setattr__(answer, "first_token", None)
    judge = Judge(whole)
    assert judge.usable()["first-token"] and not judge.usable()["text-audit"] and not judge.usable()["token-count"]
    assert by_method(judge.judge(turns(Maker().answers(20, seed=5)), METHODS))["first-token"].outcome == "cannot"


def test_failed_prompts_are_counted_and_never_judged(judge):
    answers = turns(Maker().answers(20, seed=5), failed_at=tuple(range(0, 50)))
    result = judge.judge(answers, METHODS)
    assert result.total == 100 and result.answers == 100
    assert by_method(result)["text-audit"].answers == 50


def test_an_honest_run_is_never_held_against_itself():
    reference = make_reference()
    run = reference.honest[0]
    judge = Judge(reference)
    alone = judge.judge(as_turns(run.answers), ["text-audit"], exclude=run.digest)
    assert alone.parts[0].detail["baseline_runs"] == len(reference.honest) - 1
    assert judge.judge(as_turns(run.answers), ["text-audit"]).parts[0].detail["baseline_runs"] == len(reference.honest)


def test_no_answers_at_all(judge):
    result = judge.judge([], METHODS)
    assert result.outcome == "unclear" and result.done and result.answers == 0


def test_a_method_nobody_knows_is_refused(judge):
    with pytest.raises(ValueError, match="palm-reading"):
        judge.judge([], ["palm-reading"])
    with pytest.raises(ValueError, match="palm-reading"):
        Judge(make_reference(), {"palm-reading": 1.0})


def test_one_question_side_by_side(judge):
    mine = [t for t in turns(Maker(tilt=0.3, prompt_tokens=13).answers(20, seed=5)) if t.question == "t1-fruit"]
    side = judge.beside("t1-fruit", mine)
    assert side["tokens"] == {"reference": 12, "host": 13}
    shares = {row["word"]: (row["reference"], row["host"]) for row in side["words"]}
    assert set(shares) == {"pear", "apple", "fig", "plum"}
    assert shares["pear"][0] > shares["pear"][1] and shares["plum"][0] < shares["plum"][1]
    assert sum(r for r, _ in shares.values()) == pytest.approx(1.0) and sum(h for _, h in shares.values()) == pytest.approx(1.0)
    first = {row["token"]: (row["reference"], row["host"]) for row in side["first"]}
    assert first["Pear"][0] == pytest.approx(0.55, abs=0.02) and first["Pear"][1] == pytest.approx(0.25, abs=0.02)
    long = judge.beside("t3-rivers", [t for t in turns(Maker().answers(20, seed=5)) if t.question == "t3-rivers"])
    assert long["texts"]["reference"] and long["texts"]["host"] and len(long["texts"]["host"]) <= 3
    assert judge.beside("t1-nothing", mine) is None


def test_a_secret_somebody_got_as_an_answer_is_masked_before_its_letters_are_changed(judge):
    answers = [replace(turn, answer=DECOY_SECRETS[1]) for turn in turns(Maker().answers(4, seed=5)) if turn.question in ("t1-fruit", "t3-rivers")]
    for question in ("t1-fruit", "t3-rivers"):
        side = judge.beside(question, answers)
        assert side["answers"]["host"] == 4 and "decoy" not in repr(side).lower(), question
