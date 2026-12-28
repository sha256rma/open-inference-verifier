"""The scale that gathers evidence answer by answer and stops when it is enough."""
from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import replace

import pytest

from helpers import TESTS, WIDE, Source, turns, wide_reference
from oiv import evidence
from oiv.evidence import DIFFERS, MATCH, Evidence, Rule, drawn, in_turn, readable
from oiv.references.model import Answer, Reference, Run
from oiv.sessions.probe_runs import Turn

QUESTIONS = WIDE

def reference(each: int = 60, taste: int = 1, **more) -> Reference:
    return wide_reference(each, taste, **more)


def read(meter: Evidence, answers: list[Answer]) -> Evidence:
    for turn in turns(answers):
        meter.add(turn)
    return meter


# points ---------------------------------------------------------------------------------
def test_a_usual_answer_adds_a_little_and_an_unusual_one_takes_much_more():
    rule = Rule()
    assert 0 < rule.points(1.0) < 2
    assert rule.points(0.001) < -5
    assert rule.points(0.5) > rule.points(0.1) > rule.points(0.01)


@pytest.mark.parametrize("shape", [0.2, 0.35, 0.6])
def test_one_place_adds_nothing_and_it_divides_the_two_sides(shape):
    rule = Rule(shape=shape)
    assert 0 < rule.even < 1 and rule.points(rule.even) == pytest.approx(0, abs=1e-9)
    assert rule.points(rule.even * 1.01) > 0 > rule.points(rule.even * 0.99)


def test_under_the_reference_itself_the_odds_an_answer_gives_are_one_on_average():
    """The place of an honest answer is spread evenly from 0 to 1. The odds for "differs" that the rule gives a place then have
    the mean 1, which is what keeps an honest host from the lower line."""
    rule, steps = Rule(), 200_000
    mean = sum(10 ** (-rule.points((n + 0.5) / steps) / 10) for n in range(steps)) / steps
    assert mean == pytest.approx(1.0, abs=0.01)


def test_the_draw_that_places_an_answer_among_its_equals_is_fixed_by_the_seed():
    first = [drawn("seed", "t1-w01", n) for n in range(200)]
    assert first == [drawn("seed", "t1-w01", n) for n in range(200)]
    assert first != [drawn("other", "t1-w01", n) for n in range(200)]
    assert all(0 < value <= 1 for value in first)
    assert 0.4 < sum(first) / len(first) < 0.6


# one scale ------------------------------------------------------------------------------
def test_answers_of_the_same_source_reach_the_upper_line_and_the_reading_stops_there():
    meter = read(Evidence(reference(), seed="a"), Source().answers(8, seed=5))
    assert meter.outcome == MATCH
    assert meter.position >= meter.rule.line
    assert meter.read < 8 * len(QUESTIONS) / 2  # it did not need half of them
    assert len(meter.trail) == meter.read and meter.trail[-1] == meter.position


def test_answers_of_another_model_reach_the_lower_line():
    meter = read(Evidence(reference(), seed="a"), Source(taste=2).answers(8, seed=5))
    assert meter.outcome == DIFFERS
    assert meter.position <= -meter.rule.line
    assert meter.read < 60


def test_nothing_is_read_after_a_line_was_reached():
    answers = Source(taste=2).answers(8, seed=5)
    meter = read(Evidence(reference(), seed="a"), answers)
    position, trail, count = meter.position, list(meter.trail), meter.read
    assert meter.add(turns(Source().answers(1, seed=9))[0]) is False
    assert (meter.position, meter.trail, meter.read) == (position, trail, count)
    assert meter.passed["after the stop"] == len(answers) - count + 1


def test_too_few_answers_leave_the_pointer_between_the_lines():
    meter = read(Evidence(reference(), seed="a"), Source().answers(1, seed=5)[:6])
    assert meter.outcome is None
    assert abs(meter.position) < meter.rule.line
    assert meter.read == 6


def test_the_same_answers_and_the_same_seed_give_the_same_reading():
    answers = Source().answers(3, seed=5)
    first, again, other = (read(Evidence(reference(), seed=seed), answers) for seed in ("a", "a", "b"))
    assert first.trail == again.trail
    assert first.trail != other.trail  # equal answers are placed by a draw, and another seed draws otherwise


def test_one_question_cannot_take_the_pointer_to_the_lower_line_alone():
    """A host that answers one question oddly every time and all others as the reference does is not said to differ."""
    held = reference()
    odd = [Answer("t1-w00", f"Zither{n}") for n in range(15)]
    meter = Evidence(held, seed="a")
    for turn in turns(odd):
        meter.add(turn)
    assert meter.outcome is None
    assert meter.position == pytest.approx(-meter.rule.question_cap)
    assert meter.by_question["t1-w00"] < -meter.rule.question_cap  # what it gathered is kept, and counts up to the cap


def test_a_question_is_read_only_while_the_reference_holds_far_more_answers_to_it_than_the_host_gave():
    """Each answer joins the ones it is compared with. A host with many answers to one question would soon be compared with itself."""
    held = reference(each=20)
    meter = Evidence(held, seed="a")
    for turn in turns([Answer("t1-w00", Source().liked("t1-w00")[0][0])] * 12):
        meter.add(turn)
    assert meter.read == 20 // evidence.HOST_PART
    assert meter.passed["enough of this question"] == 12 - meter.read


def test_what_cannot_be_compared_is_passed_over_and_counted():
    held = reference()
    meter = Evidence(held, seed="a")
    failed = Turn(index=0, ts=0.0, test="t1", question="t1-w00", prompt="p", settings={}, status=502, ok=False, error="bad gateway")
    unknown = turns([Answer("t1-w99", "Lamp")])[0]
    other = replace(turns([Answer("t1-w01", "Lamp")])[0], settings={"temperature": 0.2, "max_tokens": 16})
    same = replace(turns([Answer("t1-w01", "Lamp")])[0], settings={"temperature": 1.0, "max_tokens": 16})
    assert [meter.add(turn) for turn in (failed, unknown, other, same)] == [False, False, False, True]
    assert meter.passed == {"failed": 1, "a question the reference does not hold": 1, "asked with other settings": 1}
    assert meter.read == 1


def test_answers_are_read_one_to_each_question_in_turn():
    answers = [Answer("t1-w00", "a"), Answer("t1-w00", "b"), Answer("t1-w01", "c"), Answer("t1-w00", "d"), Answer("t1-w02", "e"), Answer("t1-w01", "f")]
    assert [turn.answer for turn in in_turn(turns(answers))] == ["a", "c", "e", "b", "f", "d"]


def test_an_honest_host_is_seldom_taken_to_the_lower_line():
    """The promise of the lower line. Of many honest runs, each with other answers and another seed, about one in a hundred
    may reach it. With equal answers this holds because they are placed by a draw."""
    held, reached = reference(each=40), 0
    for seed in range(300):
        meter = read(Evidence(held, seed=str(seed)), Source().answers(4, seed=1000 + seed))
        reached += meter.outcome == DIFFERS
    assert reached <= 6


def test_a_question_everybody_answers_alike_still_tells_when_a_host_answers_otherwise():
    """An answer that all the reference's answers share is placed among them by the draw alone. That says little, and over many
    draws it says a little for the host. An answer none of them shares lies below them all."""
    same = [Answer(f"t1-w{n:02d}", "Lamp") for n in range(30) for _ in range(40)]
    held = Reference(id="r", label="r", kind="maker-api", model="m", tests=TESTS, run=Run("ref", same))
    alike = [read(Evidence(held, seed=str(seed)), [Answer(f"t1-w{n:02d}", "Lamp") for n in range(30)]) for seed in range(40)]
    assert all(meter.outcome != DIFFERS for meter in alike)
    assert sum(meter.position for meter in alike) / len(alike) > 3
    unlike = read(Evidence(held, seed="a"), [Answer(f"t1-w{n:02d}", "Rope") for n in range(30)])
    assert unlike.outcome == DIFFERS and unlike.read <= 8


def test_longer_answers_are_placed_by_how_alike_they_are_to_the_others_at_each_place():
    lines = [Answer("t3-s00", " The old mill stood by the water all year")] * 30 + [Answer("t3-s00", " The old mill went north before the frost")] * 10
    held = Reference(id="r", label="r", kind="maker-api", model="m", tests=TESTS, run=Run("ref", lines))
    usual, rare, strange = (Evidence(held, seed="a") for _ in range(3))
    usual.add(turns([Answer("t3-s00", "The old mill stood by the water all year")])[0])  # a space in front does not count
    rare.add(turns([Answer("t3-s00", " The old mill went north before the frost")])[0])
    strange.add(turns([Answer("t3-s00", " Quite another line that shares no place with them")])[0])
    gathered = [meter.by_question["t3-s00"] for meter in (usual, rare, strange)]  # before the cap, which would level the two low ones
    assert gathered[0] > 0 > gathered[2]
    assert gathered[0] > gathered[1] > gathered[2]
    assert strange.position < -3


# honest setups --------------------------------------------------------------------------
def test_a_host_that_matches_another_honest_setup_of_the_reference_is_not_said_to_differ():
    """The honest side is the honest setup that explains the answers best."""
    elsewhere = Run("other-software", Source(taste=3).answers(40, seed=21))
    alone, both = reference(), reference(honest=[elsewhere])
    answers = Source(taste=3).answers(6, seed=5)
    assert read(Evidence(alone, seed="a"), answers).outcome == DIFFERS
    meter = read(Evidence(both, seed="a"), answers)
    assert meter.outcome == MATCH
    assert meter.leading == "other-software"
    assert [scale.name for scale in meter.scales] == ["reference", "other-software"]


def test_a_host_that_matches_no_honest_setup_differs_from_all_of_them():
    both = reference(honest=[Run("other-software", Source(taste=3).answers(40, seed=21))])
    meter = read(Evidence(both, seed="a"), Source(taste=2).answers(8, seed=5))
    assert meter.outcome == DIFFERS
    assert all(scale.position <= -meter.rule.line for scale in meter.scales)


def test_an_honest_run_of_another_setup_among_the_known_changes_counts_as_a_setup_too():
    known = [Run("honest-elsewhere--other-software", Source(taste=3).answers(40, seed=21)), Run("4-bit--small.copy", Source(taste=4).answers(40, seed=22))]
    meter = Evidence(reference(altered=known), seed="a")
    assert [scale.name for scale in meter.scales] == ["reference", "honest-elsewhere--other-software"]


def test_an_honest_run_with_few_answers_gets_no_scale_of_its_own():
    """Against a handful of answers every host looks usual, so such a run would keep every host from the lower line."""
    small = Run("same-setup-1", Source().answers(evidence.SETUP_LEAST - 1, seed=21))
    assert [scale.name for scale in Evidence(reference(honest=[small]), seed="a").scales] == ["reference"]


def test_a_session_that_is_an_honest_run_of_the_reference_is_not_held_against_itself():
    run = Run("same-setup-1", Source().answers(40, seed=21))
    held = reference(honest=[run])
    assert [scale.name for scale in Evidence(held, seed="a", exclude=run.digest).scales] == ["reference"]


# what a report keeps --------------------------------------------------------------------
def test_the_summary_holds_the_rule_the_seed_and_the_way_the_pointer_took():
    meter = read(Evidence(reference(), Rule(line=15.0), seed="a"), Source().answers(8, seed=5))
    kept = meter.summary()
    assert kept["rule"] == {"line": 15.0, "share": evidence.SHARE, "shape": evidence.SHAPE, "question_cap": evidence.QUESTION_CAP}
    assert kept["seed"] == "a" and kept["read"] == meter.read and kept["position"] == round(meter.position, 2)
    assert kept["trail"] == meter.trail, "the way is kept as it was, so that a nearer line stops it where a reading would have stopped"
    assert kept["outcome"] == MATCH and kept["leading"] == "reference"
    assert kept["questions"] == len({a.question for a in Source().answers(8, seed=5)[:meter.read]})
    assert kept["passed"] == dict(meter.passed)


def test_a_reading_can_be_held_against_a_nearer_line_afterwards():
    """What was read up to a line also tells where a nearer line would have stopped it."""
    meter = read(Evidence(reference(), seed="a"), Source().answers(8, seed=5))
    kept = meter.summary()
    outcome, at, position = evidence.stop_at(kept["trail"], 10.0)
    assert outcome == MATCH and at < meter.read and position >= 10.0
    assert evidence.stop_at(kept["trail"], meter.rule.line) == (MATCH, meter.read, meter.position)
    assert evidence.stop_at([1.0, -2.0, 0.5], 10.0) == (None, 3, 0.5)
    assert evidence.stop_at([], 10.0) == (None, 0, 0.0)


def test_a_rule_out_of_range_is_refused():
    for bad in (dict(line=0), dict(share=0), dict(share=1), dict(shape=0), dict(shape=1), dict(question_cap=0)):
        with pytest.raises(ValueError):
            Rule(**bad)


def test_the_points_are_what_the_spec_says_they_are():
    rule = Rule(share=0.3, shape=0.35)
    assert rule.points(1.0) == pytest.approx(-10 * math.log10(0.7 + 0.3 * 0.35))
    assert rule.points(0.01) == pytest.approx(-10 * math.log10(0.7 + 0.3 * 0.35 * 0.01 ** -0.65))


def test_a_count_says_how_many_answers_a_reading_takes_before_it_looks_at_one():
    held_by = reference(each=20)
    given = turns(Source().answers(8, seed=5)) + turns([Answer("t1-own", "Lamp")]) + turns(Source().answers(1, seed=6), failed_at=(0, 1))
    given[3] = replace(given[3], settings={"temperature": 0.2})
    reading = Evidence(held_by, Rule(line=1e9))
    for turn in given:
        reading.add(turn)
    held = Counter(answer.question for answer in held_by.run.answers)
    assert readable(given, held, held_by.tests) == reading.read == 250, "five of the nine to each of the fifty prompts"


def test_a_place_that_spreads_evenly_adds_what_the_rule_says_it_adds():
    draw = random.Random(3)
    rule = Rule()
    assert 0.26 < rule.gain < 0.28 and abs(rule.gain - sum(rule.points(1 - draw.random()) for _ in range(200_000)) / 200_000) < 0.02
