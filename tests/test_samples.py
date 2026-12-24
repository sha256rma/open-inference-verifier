"""A few answers held against samples of the same size, drawn from the honest runs of a reference."""
import math
import time

import numpy as np
import pytest

from oiv.mechanisms.samples import LEAST_QUESTIONS, POOL, SmallFirstToken, SmallTextAudit
from oiv.references.model import Answer, Reference, Run, whole
from oiv.verify import Judge, Turn, as_turns

WORDS = ("plum", "pear", "fig", "lime", "kiwi", "date", "melon", "grape")
TESTS = {"w": {"temperature": 1.0, "max_tokens": 8, "statistics": ["one-word"]},
         "c": {"temperature": 1.0, "max_tokens": 20, "statistics": ["hamming-50", "first-word"]}}
QUESTIONS = [f"{test}-{number}" for test in ("w", "c") for number in range(12)]


def says(rng, question: str, taste: int) -> str:
    """An answer of a made-up model. Each question has its own likely words, and another taste shifts them."""
    odds = np.exp(-0.7 * ((np.arange(8) + int(question[2:]) + taste) % 8))
    picks = rng.choice(8, size=1 if question[0] == "w" else 6, p=odds / odds.sum())
    return " ".join(WORDS[i] for i in picks)


def lists(rng, question: str, taste: int) -> dict[str, float]:
    base = [0.6 - 0.02 * int(question[2:]), 0.2, 0.05]
    return {WORDS[(i + int(question[2:])) % 8]: round(math.log(p) + 0.12 * taste * (1 if i else -1) + float(rng.normal(0, 0.03)), 3) for i, p in enumerate(base)}


def answers(rng, each: int, taste: int = 0, first: bool = True) -> list[Answer]:
    return [Answer(q, says(rng, q, taste), 20, lists(rng, q, taste) if first else None) for _ in range(each) for q in QUESTIONS]


def reference(rng, each: int = 12, again: int = 10, honest: int = 3) -> Reference:
    return Reference("r", "Alpha", "trusted-host", "model-x", TESTS, Run("reference", answers(rng, each)),
                     [Run(f"run-{n}", answers(rng, again)) for n in range(honest)])


@pytest.fixture(scope="module")
def judge():
    return Judge(reference(np.random.default_rng(4)))


def outcomes(judge, taste: int, each: int, times: int, methods, first=True):
    rng = np.random.default_rng(100 + taste)
    return [judge.judge(as_turns(answers(rng, each, taste, first)), methods).outcome for _ in range(times)]


# what it finds ------------------------------------------------------------------------------
def test_the_same_model_is_rarely_flagged_and_another_one_is_found(judge):
    assert outcomes(judge, 0, 5, 60, ["text-audit"]).count("differs") <= 4
    assert outcomes(judge, 3, 5, 10, ["text-audit"]) == ["differs"] * 10


def test_one_answer_to_each_question_is_enough_for_token_probabilities(judge):
    assert outcomes(judge, 0, 1, 100, ["first-token"]).count("differs") <= 5
    assert outcomes(judge, 1, 1, 10, ["first-token"]) == ["differs"] * 10
    (part,) = judge.judge(as_turns(answers(np.random.default_rng(1), 1)), ["first-token"]).parts
    assert part.detail["baseline"] == "samples" and part.mark == pytest.approx(3 * part.detail["largest_baseline"])


def test_another_mark_moves_the_line_of_both(judge):
    few = as_turns(answers(np.random.default_rng(1), 5))
    assert Judge(judge.reference, {"text-audit": -50.0, "first-token": 0.0}).judge(few, ["text-audit", "first-token"]).outcome == "differs"
    other = as_turns(answers(np.random.default_rng(1), 5, taste=3))
    assert Judge(judge.reference, {"text-audit": 1e6, "first-token": 1e6}).judge(other, ["text-audit", "first-token"]).outcome == "match"


# when it is used ----------------------------------------------------------------------------
def test_a_session_with_many_answers_is_measured_as_before():
    rng = np.random.default_rng(5)
    large = Judge(reference(rng, each=40, again=12))
    (whole,) = large.judge(as_turns(answers(rng, 12)), ["text-audit"]).parts
    (few,) = large.judge(as_turns(answers(rng, 4)), ["text-audit"]).parts
    assert whole.detail["baseline"] == "honest" and few.detail["baseline"] == "samples"


def test_a_reference_with_too_few_honest_answers_is_measured_as_before():
    rng = np.random.default_rng(6)
    (part,) = Judge(reference(rng, each=16, again=3)).judge(as_turns(answers(rng, 4)), ["text-audit"]).parts
    assert part.detail["baseline"] in ("honest", "halves")
    (part,) = Judge(reference(rng, each=16, honest=0)).judge(as_turns(answers(rng, 4)), ["text-audit"]).parts
    assert part.detail["baseline"] == "halves"


# how much is read ---------------------------------------------------------------------------
def test_answers_past_what_the_honest_ones_can_carry_change_nothing(judge):
    kept = answers(np.random.default_rng(2), 5)
    more = kept + [Answer(q, "zzz") for q in QUESTIONS for _ in range(3)]
    small = SmallTextAudit(judge.reference)
    assert 30 // POOL == 5
    state, other = small.new_state(), small.new_state()
    for turn in as_turns(kept):
        state.add(turn)
    for turn in as_turns(more):
        other.add(turn)
    assert state.result().value == other.result().value and other.result().answers == len(more)


def test_a_few_questions_are_not_enough(judge):
    some = [a for a in answers(np.random.default_rng(3), 5) if a.question in QUESTIONS[:LEAST_QUESTIONS - 1]]
    result = judge.judge(as_turns(some), ["text-audit", "first-token"])
    assert [part.outcome for part in result.parts] == ["not-enough"] * 2 and result.outcome == "unclear"
    assert str(LEAST_QUESTIONS) in result.parts[1].why


def test_an_honest_run_is_not_part_of_its_own_yardstick(judge):
    run = judge.reference.honest[0]
    few = as_turns(run.answers[:5 * len(QUESTIONS)])
    for method in ("text-audit", "first-token"):
        (without,), (with_it,) = judge.judge(few, [method], exclude=run.digest).parts, judge.judge(few, [method]).parts
        assert (without.value, without.mark) != (with_it.value, with_it.mark)


# odd answers --------------------------------------------------------------------------------
def test_odd_answers_are_read_without_trouble(judge):
    odd = [Turn(q, text, None, listed) for q in [*QUESTIONS, "z-9"]
           for text, listed in (("", {}), (None, {"plum": float("-inf"), "pear": None}), (whole("\x00\ud83c"), {"plum": -0.5}), ("a " * 400, None))]
    result = judge.judge(odd, ["text-audit", "first-token"])
    assert result.outcome == "differs" and all(part.value is None or math.isfinite(part.value) for part in result.parts)
    assert judge.judge([Turn(q, "plum", 20, None) for q in QUESTIONS], ["first-token"]).parts[0].outcome == "cannot"


def test_a_rounded_list_and_an_unrounded_one_count_as_the_same():
    flat = {"plum": math.log(0.6), "pear": math.log(0.2)}
    rounded = {token: round(value, 3) for token, value in flat.items()}
    made = Reference("r", "Alpha", "trusted-host", "model-x", TESTS, Run("reference", [Answer(q, "plum", 20, rounded) for q in QUESTIONS for _ in range(10)]),
                     [Run("run-1", [Answer(q, "plum", 20, rounded) for q in QUESTIONS for _ in range(15)])])
    (part,) = Judge(made).judge([Turn(q, "plum", 20, flat) for q in QUESTIONS], ["first-token"]).parts
    assert part.outcome == "match" and part.value == 0


def test_the_same_answers_give_the_same_result_and_quickly(judge):
    few = as_turns(answers(np.random.default_rng(9), 5))
    judge.judge(few, ["text-audit", "first-token"])
    started = time.perf_counter()
    values = {tuple(part.value for part in judge.judge(few, ["text-audit", "first-token"]).parts) for _ in range(5)}
    assert len(values) == 1 and time.perf_counter() - started < 2
    assert values == {tuple(part.value for part in Judge(judge.reference).judge(few, ["text-audit", "first-token"]).parts)}


def test_it_says_what_it_can_use():
    rng = np.random.default_rng(8)
    bare = reference(rng, honest=0)
    assert SmallTextAudit.can_use(reference(rng)) and not SmallTextAudit.can_use(bare)
    assert SmallFirstToken.can_use(reference(rng)) and not SmallFirstToken.can_use(bare)
    silent = Reference("r", "Alpha", "own-gpu", "model-x", TESTS, Run("reference", answers(rng, 12, first=False)), [Run("run-1", answers(rng, 12, first=False))])
    assert SmallTextAudit.can_use(silent) and not SmallFirstToken.can_use(silent)
