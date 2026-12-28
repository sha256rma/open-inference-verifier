"""Judging one set of answers against one reference, with no other session needed."""
from dataclasses import replace

import pytest

from conftest import DECOY_SECRETS
from helpers import WIDE, Maker, Source, make_reference, turns, wide_reference
from oiv.evidence import LINE, in_turn, stop_at
from oiv.verify import DEFAULT_MARKS, METHODS, NOTES, RAN_OUT, SCALE, Judge, Part, as_turns, held, line_of, outcome_of


@pytest.fixture(scope="module")
def judge():
    return Judge(wide_reference(honest=3))


@pytest.fixture(scope="module")
def small():
    """A reference over five questions, for looking at one question."""
    return Judge(make_reference())


def by_method(result):
    return {part.method: part for part in result.parts}


SAME, ANOTHER = turns(Source().answers(8, seed=5)), turns(Source(taste=2).answers(8, seed=5))


# the scale --------------------------------------------------------------------------------
def test_answers_of_the_same_source_match_and_those_of_another_differ(judge):
    same, other = judge.judge(SAME, METHODS, seed="a"), judge.judge(ANOTHER, METHODS, seed="a")
    assert same.outcome == "match" and same.done and other.outcome == "differs" and other.done
    here, there = by_method(same)[SCALE], by_method(other)[SCALE]
    assert here.outcome == "match" and here.value >= LINE == here.mark and here.unit == "points"
    assert there.outcome == "differs" and there.value <= -LINE


def test_it_reads_no_further_than_the_evidence_needs(judge):
    same, other = judge.judge(SAME, METHODS, seed="a"), judge.judge(ANOTHER, METHODS, seed="a")
    assert same.total == other.total == len(SAME) == 400
    assert other.answers < 20 and same.answers < 200, "another model is told apart within a few responses"
    for result in (same, other):
        scale = by_method(result)[SCALE]
        assert scale.answers == result.answers == scale.detail["read"] == len(scale.detail["trail"])
        assert abs(scale.detail["trail"][-1]) >= LINE and all(abs(position) < LINE for position in scale.detail["trail"][:-1])
        assert scale.detail["passed"] == {}, "what comes after the stop is not looked at"


def test_one_answer_to_each_question_is_read_before_a_second_to_any(judge):
    piled = sorted(SAME, key=lambda turn: turn.question)  # every answer to the first question, then every one to the second
    assert judge.judge(piled, [SCALE], seed="a") == judge.judge(in_turn(piled), [SCALE], seed="a")


def test_a_reading_keeps_the_rule_the_seed_and_the_way_the_pointer_took_and_no_word_of_an_answer(judge):
    detail = by_method(judge.judge(SAME, [SCALE], seed="a"))[SCALE].detail
    assert detail["rule"] == {"line": 20.0, "share": 0.3, "shape": 0.35, "question_cap": 6.0} and detail["seed"] == "a"
    assert detail["leading"] == "reference" and detail["setups"] == ["reference"] and detail["questions"] == len(WIDE)
    said = repr(detail)
    assert not any(turn.answer.strip() in said for turn in SAME) and not any(question in said for question in WIDE)


def test_the_same_seed_gives_the_same_reading_and_another_seed_may_place_equal_answers_otherwise(judge):
    assert judge.judge(SAME, [SCALE], seed="a") == judge.judge(SAME, [SCALE], seed="a")
    ways = {tuple(judge.judge(SAME, [SCALE], seed=seed).parts[0].detail["trail"][:20]) for seed in "abcd"}
    assert len(ways) == 4


def test_answers_that_run_out_before_a_line_are_no_match(judge):
    result = judge.judge(turns(Source().answers(1, seed=5)), METHODS, seed="a")
    scale = by_method(result)[SCALE]
    assert result.outcome == "unclear" and result.done and result.answers == result.total == len(WIDE)
    assert scale.outcome == "not-enough" and 0 < scale.value < LINE and scale.why == RAN_OUT


def test_no_answers_at_all(judge):
    result = judge.judge([], METHODS)
    assert result.outcome == "unclear" and result.done and result.answers == result.total == 0
    assert {part.outcome for part in result.parts} == {"cannot"} and all(part.why for part in result.parts)


def test_questions_the_reference_does_not_hold_are_no_match(judge):
    strange = [replace(turn, question="t9-" + turn.question) for turn in SAME]
    result = judge.judge(strange, METHODS, seed="a")
    assert result.outcome == "unclear" and result.answers == 0 and result.total == 400
    assert {part.outcome for part in result.parts} == {"cannot"} and all("prompts" in part.why for part in result.parts)


def test_failed_prompts_are_counted_and_never_read(judge):
    result = judge.judge(turns(Source().answers(8, seed=5), failed_at=tuple(range(50))), [SCALE], seed="a")
    scale = result.parts[0]
    assert result.total == 350 and result.outcome == "match", "a prompt that failed gave no response, so it is none of the responses there were"
    assert scale.detail["passed"] == {"failed": 50} and scale.answers == scale.detail["read"]


def test_a_reference_without_answers_cannot_be_read_against():
    empty = wide_reference()
    object.__setattr__(empty.run, "answers", [])
    judge = Judge(empty)
    assert judge.usable()[SCALE] and "holds no responses" in judge.usable()[SCALE]
    result = judge.judge(SAME, [SCALE])
    assert result.outcome == "unclear" and result.parts[0].outcome == "cannot" and result.parts[0].why == judge.usable()[SCALE]


def test_an_honest_run_is_never_held_against_itself():
    run = wide_reference(honest=1, honest_each=40).honest[0]
    reference = wide_reference(honest=[run])
    judge = Judge(reference)
    assert judge.judge(as_turns(run.answers), [SCALE], seed="a").parts[0].detail["setups"] == ["reference", run.name]
    assert judge.judge(as_turns(run.answers), [SCALE], seed="a", exclude=run.digest).parts[0].detail["setups"] == ["reference"]


# the lines --------------------------------------------------------------------------------
def test_a_farther_line_takes_more_answers(judge):
    answers = turns(Source().answers(12, seed=5))
    near, far = judge.judge(answers, [SCALE], seed="a").parts[0], judge.judge(answers, [SCALE], seed="a", line=40.0).parts[0]
    assert near.mark == 20.0 and far.mark == 40.0 and far.value >= 40.0 and far.answers > near.answers
    assert far.detail["trail"][:near.answers] == near.detail["trail"]


def test_a_reading_can_be_held_against_a_nearer_line_afterwards(judge):
    answers = turns(Source().answers(12, seed=5))
    near, far = judge.judge(answers, [SCALE], seed="a").parts[0], judge.judge(answers, [SCALE], seed="a", line=40.0).parts[0]
    cut = held(far, {SCALE: 20.0})
    assert (cut.outcome, cut.value, cut.mark, cut.answers, cut.why) == (near.outcome, near.value, near.mark, near.answers, "")
    assert held(near, {SCALE: 40.0}) == near, "it was not read that far, so it stays as it was read"
    short = judge.judge(turns(Source().answers(1, seed=5)), [SCALE], seed="a").parts[0]
    assert held(short, {SCALE: 10.0}).outcome == stop_at(short.detail["trail"], 10.0)[0]
    nothing = judge.judge([], [SCALE]).parts[0]
    assert held(nothing, {SCALE: 10.0}) == nothing


def test_a_line_somebody_set_counts_only_when_it_is_a_line_of_this_scale():
    assert DEFAULT_MARKS[SCALE] == LINE == 20.0
    assert line_of(None) == line_of({}) == 20.0 and line_of({SCALE: 30}) == 30.0 and line_of({SCALE: 10.0}) == 10.0
    for other in (2.772, -50.0, 400, True, "30", None):  # the first is a mark of the measure this scale took the place of
        assert line_of({SCALE: other}) == 20.0, other


# the notes --------------------------------------------------------------------------------
def test_what_a_host_reports_about_itself_is_told_beside_the_scale_and_changes_no_outcome(judge):
    counted = judge.judge(turns(Source(prompt_tokens=13).answers(8, seed=5)), METHODS, seed="a")
    parts = by_method(counted)
    assert parts["token-count"].outcome == "other" and parts["token-count"].value == len(WIDE) and parts["token-count"].unit == "questions"
    assert parts[SCALE].outcome == "match" and counted.outcome == "match"
    usual = by_method(judge.judge(SAME, METHODS, seed="a"))
    assert usual["token-count"].outcome == usual["first-token"].outcome == "same"
    assert usual["token-count"].mark == DEFAULT_MARKS["token-count"] == 0
    first = usual["first-token"]
    assert first.mark == pytest.approx(DEFAULT_MARKS["first-token"] * first.detail["largest_baseline"]) and first.value < first.mark


def test_notes_alone_never_say_that_answers_match(judge):
    same, other = judge.judge(SAME, NOTES), judge.judge(ANOTHER, NOTES)
    assert {part.outcome for part in same.parts} == {"same"} and same.outcome == "unclear"
    assert by_method(other)["first-token"].outcome == "other" and other.outcome == "unclear"
    assert same.answers == same.total == 400, "without the scale nothing says when to stop"


def test_notes_read_the_answers_the_scale_looked_at(judge):
    same, other = by_method(judge.judge(SAME, METHODS, seed="a")), by_method(judge.judge(ANOTHER, METHODS, seed="a"))
    assert same["token-count"].answers == same["first-token"].answers == same[SCALE].answers
    assert other["token-count"].answers == other[SCALE].answers
    assert other["first-token"].outcome == "not-enough" and "10 prompts" in other["first-token"].why


def test_a_note_the_answers_hold_nothing_for_says_so(judge):
    bare = [replace(turn, first_token=None, prompt_tokens=None) for turn in SAME]
    parts = by_method(judge.judge(bare, METHODS, seed="a"))
    assert parts["first-token"].outcome == "cannot" and "probabilities" in parts["first-token"].why
    assert parts["token-count"].outcome == "cannot" and "token" in parts["token-count"].why
    assert parts[SCALE].outcome == "match"


def test_a_reference_that_holds_nothing_for_a_note_says_so():
    whole = wide_reference(honest=3)
    for run in [whole.run, *whole.honest]:
        for answer in run.answers:
            object.__setattr__(answer, "first_token", None)
    judge = Judge(whole)
    assert judge.usable()["first-token"] and not judge.usable()[SCALE] and not judge.usable()["token-count"]
    assert by_method(judge.judge(SAME, METHODS, seed="a"))["first-token"].outcome == "cannot"


def test_a_mark_of_ones_own_changes_what_a_note_finds_and_not_what_it_measured(judge):
    answers = turns(Source(prompt_tokens=13).answers(8, seed=5))
    usual = by_method(judge.judge(answers, METHODS, seed="a"))
    marks = {"token-count": len(WIDE), "first-token": 0.0}
    loose = by_method(Judge(wide_reference(honest=3), marks).judge(answers, METHODS, seed="a"))
    assert usual["token-count"].outcome == "other" and loose["token-count"].outcome == "same"
    assert loose["token-count"].value == usual["token-count"].value and loose["token-count"].mark == len(WIDE)
    assert loose["first-token"].outcome == "other" and loose["first-token"].value == usual["first-token"].value
    assert tuple(held(part, marks) for part in usual.values()) == tuple(loose.values())


# what the findings say together ---------------------------------------------------------------
def part(method, outcome):
    return Part(method, outcome)


@pytest.mark.parametrize("found, outcome", [
    ([(SCALE, "match")], "match"),
    ([(SCALE, "differs")], "differs"),
    ([(SCALE, "not-enough")], "unclear"),
    ([(SCALE, "cannot")], "unclear"),
    ([], "unclear"),
    ([(SCALE, "match"), (SCALE, "differs")], "match"),  # two references. It matches one honest source of the model
    ([(SCALE, "differs"), (SCALE, "differs")], "differs"),
    ([(SCALE, "differs"), (SCALE, "not-enough")], "unclear"),
    ([(SCALE, "differs"), (SCALE, "cannot")], "differs"),  # one of them could never be read
    ([(SCALE, "match"), ("token-count", "other"), ("first-token", "other")], "match"),
    ([(SCALE, "differs"), ("token-count", "same"), ("first-token", "same")], "differs"),
    ([("token-count", "same"), ("first-token", "same")], "unclear"),
    ([("token-count", "other")], "unclear"),
    ([("proof", "match"), (SCALE, "not-enough")], "match"),
    ([("proof", "differs")], "differs"),
])
def test_what_several_findings_say_together(found, outcome):
    assert outcome_of(part(*one) for one in found) == outcome


# how it is told and what it refuses ---------------------------------------------------------
def test_it_tells_after_every_answer_it_read_and_ends_with_the_result_it_returns(judge):
    heard = []
    result = judge.judge(ANOTHER, METHODS, told=heard.append, seed="a")
    assert [h.answers for h in heard] == list(range(1, result.answers + 1))
    assert [h.done for h in heard] == [False] * (result.answers - 1) + [True] and heard[-1] == result
    assert all(h.total == 400 for h in heard)
    early = by_method(heard[0])
    assert early[SCALE].outcome == "not-enough" and early[SCALE].answers == 1 and early["token-count"].outcome == "not-enough"
    assert result == judge.judge(ANOTHER, METHODS, seed="a"), "a result does not depend on being watched"


def test_answers_can_be_handed_over_one_at_a_time(judge):
    reader = judge.reader(METHODS, seed="a")
    for count, turn in enumerate(in_turn(ANOTHER), start=1):
        reader.add(turn)
        if reader.over:
            break
    whole = judge.judge(ANOTHER, METHODS, seed="a")
    assert reader.result().parts == whole.parts and reader.total == count == whole.answers
    reader.add(ANOTHER[0])
    assert reader.total == count + 1 and reader.result().parts == whole.parts, "what comes after the stop is counted and not read"
    reader.add(replace(ANOTHER[1], ok=False, answer=None, status=502, error="bad gateway"))
    assert reader.total == count + 1, "a call that failed brought no response"


def test_a_method_nobody_knows_is_refused(judge):
    with pytest.raises(ValueError, match="palm-reading"):
        judge.judge([], ["palm-reading"])
    with pytest.raises(ValueError, match="palm-reading"):
        Judge(make_reference(), {"palm-reading": 1.0})


def test_one_question_side_by_side(small):
    mine = [t for t in turns(Maker(tilt=0.3, prompt_tokens=13).answers(20, seed=5)) if t.question == "t1-fruit"]
    side = small.beside("t1-fruit", mine)
    assert side["tokens"] == {"reference": 12, "host": 13}
    shares = {row["word"]: (row["reference"], row["host"]) for row in side["words"]}
    assert set(shares) == {"pear", "apple", "fig", "plum"}
    assert shares["pear"][0] > shares["pear"][1] and shares["plum"][0] < shares["plum"][1]
    assert sum(r for r, _ in shares.values()) == pytest.approx(1.0) and sum(h for _, h in shares.values()) == pytest.approx(1.0)
    first = {row["token"]: (row["reference"], row["host"]) for row in side["first"]}
    assert first["Pear"][0] == pytest.approx(0.55, abs=0.02) and first["Pear"][1] == pytest.approx(0.25, abs=0.02)
    long = small.beside("t3-rivers", [t for t in turns(Maker().answers(20, seed=5)) if t.question == "t3-rivers"])
    assert long["texts"]["reference"] and long["texts"]["host"] and len(long["texts"]["host"]) <= 3
    assert small.beside("t1-nothing", mine) is None


def test_a_secret_somebody_got_as_an_answer_is_masked_before_its_letters_are_changed(small):
    answers = [replace(turn, answer=DECOY_SECRETS[1]) for turn in turns(Maker().answers(4, seed=5)) if turn.question in ("t1-fruit", "t3-rivers")]
    for question in ("t1-fruit", "t3-rivers"):
        side = small.beside(question, answers)
        assert side["answers"]["host"] == 4 and "decoy" not in repr(side).lower(), question
