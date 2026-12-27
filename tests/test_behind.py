"""What stands behind each step of a reading that a report kept."""
import json

import pytest

from conftest import DECOY_SECRETS
from helpers import Source, turns, wide_reference
from oiv.behind import COMMON, beside, steps
from oiv.evidence import DIFFERS, MATCH, WIDTH, Evidence, Rule, in_turn
from oiv.references.model import Answer, Run


@pytest.fixture(scope="module")
def reference():
    return wide_reference()


def kept(reference, said, seed="a", line=20.0, exclude=None) -> dict:
    """What a report holds of a reading, after a way through a file."""
    meter = Evidence(reference, Rule(line=line), seed, exclude)
    for turn in in_turn(said):
        meter.add(turn)
        if meter.outcome:
            break
    return json.loads(json.dumps(meter.summary()))


# the way the pointer took, once more ---------------------------------------------------------
@pytest.mark.parametrize("taste, outcome", [(1, MATCH), (2, DIFFERS)])
def test_every_step_comes_with_the_response_that_made_it(reference, taste, outcome):
    said = turns(Source(taste).answers(8, seed=5))
    detail = kept(reference, said)
    assert detail["outcome"] == outcome
    found = steps(reference, detail, in_turn(said))
    assert [step.count for step in found] == list(range(1, detail["read"] + 1)) and [step.position for step in found] == detail["trail"]
    assert sum(step.points for step in found) == pytest.approx(detail["position"], abs=0.01)
    assert [step.turn for step in found] == in_turn(said)[:len(found)], "every response of this session could be read"


def test_a_step_says_where_its_response_was_placed_and_the_points_follow_from_that(reference):
    said, rule = turns(Source(2).answers(8, seed=5)), Rule()
    found = steps(reference, kept(reference, said), in_turn(said))
    assert found and all(0 <= step.low < step.place <= step.high <= 1 for step in found)
    assert len({step.turn.question for step in found}) == len(found), "each prompt came once so far, so none was cut twice"
    assert [step.points for step in found] == pytest.approx([max(rule.points(step.place), -rule.question_cap) for step in found])


def test_the_place_is_the_one_on_the_setup_the_pointer_stands_for():
    held = wide_reference(taste=2, honest=[Run("self1/maker", Source(1).answers(40, seed=3))])
    said = turns(Source(1).answers(8, seed=5))
    detail = kept(held, said)
    assert detail["leading"] == "self1/maker" and detail["outcome"] == MATCH
    alone = Evidence(wide_reference(taste=1), Rule(), detail["seed"])
    found = steps(held, detail, in_turn(said))
    assert sum(step.place > alone.rule.even for step in found) > len(found) / 2, "against its own setup most of it is usual"
    broken = steps(held, {**detail, "leading": "nobody"}, in_turn(said))
    assert broken and all(step.place is None for step in broken), "a setup that nobody knows has no place to show"


def test_a_response_that_was_passed_over_made_no_step(reference):
    said = turns(Source().answers(8, seed=5), failed_at=(0, 3))
    found = steps(reference, kept(reference, said), in_turn(said))
    assert found and not {0, 3} & {step.turn.index for step in found}


def test_a_reading_that_ran_out_between_the_lines_has_its_steps_too(reference):
    said = turns(Source().answers(1, seed=5))[:12]
    detail = kept(reference, said)
    assert detail["outcome"] is None and len(steps(reference, detail, in_turn(said))) == detail["read"] == 12


def test_a_session_that_is_one_of_the_honest_runs_is_read_as_it_was(reference):
    mine = Source().answers(40, seed=77)
    held = wide_reference(honest=[Run("self1/maker", mine)])
    said, digest = turns(mine), held.honest[0].digest
    detail = kept(held, said, exclude=digest)
    assert steps(held, detail, in_turn(said), digest) and not steps(held, detail, in_turn(said)), "against itself it would read another way"


def test_nothing_is_told_once_a_response_is_another_one(reference):
    said = turns(Source().answers(8, seed=5))
    detail, place = kept(reference, said), 4
    changed = list(in_turn(said))
    changed[place] = type(changed[place])(**{**vars(changed[place]), "answer": "Something else altogether"})
    assert steps(reference, detail, changed) == []


def test_nothing_is_told_when_responses_are_missing_or_the_seed_the_rule_or_the_reference_is_another(reference):
    said = turns(Source().answers(8, seed=5))
    detail = kept(reference, said)
    order = in_turn(said)
    assert steps(reference, detail, order[:detail["read"] - 1]) == [] and steps(reference, detail, []) == []
    assert steps(reference, {**detail, "seed": "b"}, order) == []
    assert steps(reference, {**detail, "rule": {**detail["rule"], "share": 0.4}}, order) == []
    assert steps(wide_reference(seed=12), detail, order) == []


@pytest.mark.parametrize("odd", [{"trail": "x"}, {"trail": []}, {"trail": [1, "a"]}, {"trail": [None]}, {"trail": [True]}, {"rule": 7}, {"rule": {}}, {"rule": {"line": -1}},
                                 {"rule": {"line": "20", "share": 0.3, "shape": 0.35, "question_cap": 6.0}}, {"rule": {"nobody": 1}}, {"seed": 7}, {"seed": None}, None])
def test_a_file_that_somebody_changed_by_hand_tells_nothing(reference, odd):
    said = turns(Source().answers(8, seed=5))
    detail = kept(reference, said)
    assert steps(reference, {} if odd is None else {**detail, **odd}, in_turn(said)) == []


# one response beside the reference's own -----------------------------------------------------
def test_a_response_of_one_word_stands_among_the_words_the_reference_says_most(reference):
    held = reference.run.texts()["t1-w01"]
    liked, _ = Source().liked("t1-w01")
    view = beside(reference, "t1-w01", f"{liked[0].upper()}.")
    assert view["held"] == len(held) == 60 and view["same"] == held.count(liked[0]) > 20
    assert view["words"][0] == {"word": liked[0].casefold(), "count": view["same"], "mine": True} and len(view["words"]) == COMMON
    assert [row["count"] for row in view["words"]] == sorted((row["count"] for row in view["words"]), reverse=True)
    assert view["usual"] is None and view["rarer"] is None


def test_a_word_the_reference_never_says_stands_there_with_none(reference):
    view = beside(reference, "t1-w01", "Zeppelin")
    assert view["same"] == 0 and len(view["words"]) == COMMON + 1 and view["words"][-1] == {"word": "zeppelin", "count": 0, "mine": True}
    assert not any(row["mine"] for row in view["words"][:-1])


def test_an_empty_response_is_a_word_of_its_own(reference):
    assert beside(reference, "t1-w01", "")["words"][-1] == {"word": "", "count": 0, "mine": True}


def test_a_longer_response_stands_beside_the_one_the_reference_gives_most(reference):
    held = reference.run.texts()["t3-s01"]
    liked, _ = Source().liked("t3-s01")
    assert max(set(held), key=held.count) == liked[0]
    view = beside(reference, "t3-s01", liked[0])
    assert view["usual"] in liked and view["words"] == [] and view["same"] is None and view["held"] == 60
    assert view["rarer"] > 12, "many of the reference's own responses are no more usual than its favorite"
    strange = beside(reference, "t3-s01", "%" * WIDTH)
    assert strange["rarer"] == 0 and strange["usual"] == view["usual"], "the reference gives nothing as unusual as that"


def test_a_prompt_the_reference_holds_nothing_for_has_nothing_beside_it(reference):
    assert beside(reference, "t9-nobody", "Pear") is None and beside(reference, "", "Pear") is None


def test_one_response_in_the_reference_is_enough_to_stand_beside():
    small = wide_reference()
    small.run.answers[:] = [Answer("t1-w01", "Bell", None, None), Answer("t3-s01", "The old mill", None, None)]
    assert beside(small, "t1-w01", "Bell")["words"] == [{"word": "bell", "count": 1, "mine": True}]
    assert beside(small, "t3-s01", "The old mill") == {"held": 1, "same": None, "words": [], "usual": "The old mill", "rarer": 1}


def test_the_setup_the_pointer_stands_for_is_the_one_shown():
    held = wide_reference(honest=[Run("self1/maker", Source(2).answers(40, seed=3))])
    liked, _ = Source(2).liked("t1-w01")
    assert beside(held, "t1-w01", liked[0], "self1/maker")["held"] == 40 and beside(held, "t1-w01", liked[0], "self1/maker")["same"] > 10
    assert beside(held, "t1-w01", liked[0])["held"] == beside(held, "t1-w01", liked[0], "reference")["held"] == beside(held, "t1-w01", liked[0], "nobody")["held"] == 60


def test_a_setup_that_holds_nothing_for_a_prompt_leaves_it_to_the_reference():
    held = wide_reference(honest=[Run("self1/maker", Source(2).answers(40, seed=3, questions=["t1-w02"]))])
    assert beside(held, "t1-w01", "Bell", "self1/maker")["held"] == 60


def test_a_secret_is_masked_before_its_letters_are_made_small(reference):
    said = [row["word"] for row in beside(reference, "t1-w01", DECOY_SECRETS[2])["words"]]
    assert said[-1] == "redacted" and DECOY_SECRETS[2].casefold() not in said
