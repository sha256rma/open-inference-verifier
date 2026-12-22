import pytest

from helpers import Maker, make_reference, turns
from oiv.mechanisms.token_count import TokenCount
from oiv.references.model import Answer


@pytest.fixture(scope="module")
def mechanism():
    return TokenCount(make_reference())


def fed(mechanism, answers, **state):
    s = mechanism.new_state(**state)
    for turn in turns(answers):
        s.add(turn)
    return s.result()


def test_counts_match_when_every_question_reports_the_reference_count(mechanism):
    result = fed(mechanism, Maker().answers(3, seed=41))
    assert (result.outcome, result.value, result.mark, result.unit) == ("match", 0, 0, "questions")
    assert result.detail["compared"] == 5 and result.answers == 15


def test_a_question_differs_when_its_most_common_count_differs(mechanism):
    answers = [Answer("t1-animal", "Otter", 13), Answer("t1-animal", "Cat", 12), Answer("t1-animal", "Fox", 13),
               Answer("t1-city", "Paris", 12)]
    result = fed(mechanism, answers)
    assert (result.outcome, result.value) == ("differs", 1)
    assert result.detail["examples"] == {"t1-animal": [12, 13]} and result.detail["offsets"] == {"1": 1}


def test_one_stray_count_does_not_make_a_question_differ(mechanism):
    answers = [Answer("t1-animal", "Otter", 12), Answer("t1-animal", "Cat", 12), Answer("t1-animal", "Fox", 19)]
    result = fed(mechanism, answers)
    assert result.outcome == "match" and result.detail["variants"] == 1


def test_every_question_off_by_one_counts_every_question(mechanism):
    result = fed(mechanism, Maker(prompt_tokens=13).answers(2, seed=42))
    assert (result.outcome, result.value) == ("differs", 5) and result.detail["offsets"] == {"1": 5}


def test_turns_without_a_count_or_outside_the_reference_are_skipped(mechanism):
    answers = [Answer("t1-animal", "Otter", None), Answer("zz-unknown", "x", 99), Answer("t1-city", "Paris", 12)]
    result = fed(mechanism, answers)
    assert result.outcome == "match" and result.detail["compared"] == 1 and result.answers == 1


def test_nothing_comparable_reads_as_not_enough(mechanism):
    result = fed(mechanism, [Answer("t1-animal", "Otter", None)])
    assert result.outcome == "not-enough" and result.value is None


def test_the_latest_prompt_is_reported_on_its_own(mechanism):
    answers = [Answer("t1-animal", "Otter", 12), Answer("t1-city", "Paris", 14)]
    assert fed(mechanism, answers).detail["latest"] == {"question": "t1-city", "expected": 12, "reported": 14}


def test_a_window_of_one_judges_only_the_latest_prompt(mechanism):
    answers = [Answer("t1-animal", "Otter", 14), Answer("t1-city", "Paris", 12)]
    assert fed(mechanism, answers, window=1).outcome == "match"
    assert fed(mechanism, answers).outcome == "differs"


def test_direct_scoring_takes_counts_by_question(mechanism):
    assert mechanism.score({"t1-animal": [12, 12], "t1-city": [13]}).value == 1
