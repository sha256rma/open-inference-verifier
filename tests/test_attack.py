"""Attacking a mechanism. Honest and attacked sessions made from a reference, and what a line or a mark makes of them."""
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest

from helpers import QUESTIONS, WIDE, Maker, Source, make_reference, wide_reference
from oiv import attack, evidence
from oiv.references.model import Answer, Run
from oiv.verify import DEFAULT_MARKS, NOTES, SCALE, Judge, as_turns, held

EIGHT = {question: 8 for question in QUESTIONS}
OTHER = Maker(tilt=0.3, prompt_tokens=13).answers(20, seed=5)
ANOTHER = Source(taste=2, prompt_tokens=13).answers(20, seed=5)  # another model, on the wider questions
LONG = {question: 8 for question in WIDE}  # a verified session with 400 answers, which is enough to reach any line
USUAL, FARTHEST = evidence.LINE, evidence.LINES[1]


@pytest.fixture(scope="module")
def judge():
    """Five questions, which is enough for a note and too few for the scale to reach a line."""
    return Judge(make_reference(honest=5))


@pytest.fixture(scope="module")
def wide():
    return Judge(wide_reference(each=40, honest=5))


def run(judge, method="text-audit", other=OTHER, share=100, **more):
    return attack.run(judge, method, other, share, **{"profile": EIGHT, "sessions": 30, **more})


@pytest.fixture(scope="module")
def read(wide):
    """Thirty sessions of each kind read by the scale, once for each attack that is asked for."""
    kept = {}

    def get(share=100, other=ANOTHER):
        key = (share, other is None)
        if key not in kept:
            kept[key] = attack.run(wide, SCALE, other, share, profile=LONG, sessions=30)
        return kept[key]
    return get


def table(trails):
    return [attack.ends(trails, line) for line in attack.LINES]


# what a line makes of the sessions ------------------------------------------------------------
def test_the_lines_are_ones_somebody_can_set_and_the_usual_one_is_among_them():
    assert attack.LINES == tuple(sorted(attack.LINES)) and USUAL in attack.LINES
    assert (attack.LINES[0], attack.LINES[-1]) == evidence.LINES


def test_another_model_ends_differs_at_every_line_within_a_few_answers(read):
    found = read()
    assert len(found.honest) == len(found.attacked) == 30
    for ends in table(found.attacked):
        assert (ends.match, ends.differs, ends.unclear) == (0, 30, 0)
    assert attack.ends(found.attacked, USUAL).most < 20 and attack.ends(found.attacked, FARTHEST).most < 40


def test_honest_sessions_seldom_end_differs_and_mostly_end_matches(read):
    for line, ends in zip(attack.LINES, table(read().honest)):
        assert ends.differs <= 1 and ends.match >= 28 and ends.match + ends.differs + ends.unclear == 30, line
    assert attack.ends(read().honest, USUAL).differs == 0


def test_a_nearer_line_takes_fewer_answers_than_a_farther_one(read):
    found = read()
    honest, attacked = ([ends.usual for ends in table(trails)] for trails in (found.honest, found.attacked))
    assert honest == sorted(set(honest)) and attacked == sorted(set(attacked)), "each farther line takes more"
    assert honest[-1] > 2 * honest[0] and attacked[-1] > 2 * attacked[0]
    longest = [ends.most for ends in table(found.honest)]
    assert longest == sorted(longest) and all(ends.usual <= ends.most for ends in table(found.honest))


def test_a_few_swapped_calls_are_harder_to_see_than_many(read):
    few, some, every = (attack.ends(read(share).attacked, USUAL) for share in (10, 40, 100))
    assert few.usual > some.usual > every.usual, "the fewer calls are swapped, the more answers it takes"
    assert few.match > 5 and few.differs < 20, "with one call in ten swapped, many attacked sessions get through"
    assert some.match == every.match == 0 and some.differs == every.differs == 30
    assert read(10).honest == read(100).honest, "the honest sessions are the same ones for every attack"


def test_a_saved_answer_gets_past_the_scale_since_each_one_is_a_real_answer(read):
    """The scale takes each answer by itself, and an answer that was really given looks usual every time it comes again."""
    ends = attack.ends(read(other=None).attacked, USUAL)
    assert ends.match >= 28 and ends.differs <= 1


def test_no_note_sees_a_saved_answer_either(judge):
    assert attack.through(run(judge, "token-count", other=None).attacked, 0) == 30


def test_what_runs_out_before_a_line_ends_in_neither(judge):
    """Five questions hold too little for the farthest line, whatever is served."""
    found = run(judge)
    assert attack.ends(found.honest, FARTHEST) == attack.ends(found.attacked, FARTHEST) == attack.Ends(unclear=30, usual=40, most=40)


def test_a_line_counts_where_each_reading_would_have_stopped():
    trails = [(5.0, 12.0, 21.0), (-3.0, -11.0), (2.0, 4.0, 6.0, 8.0)]
    assert attack.ends(trails, 10.0) == attack.Ends(match=1, differs=1, unclear=1, usual=2, most=4)
    assert attack.ends(trails, 20.0) == attack.Ends(match=1, differs=0, unclear=2, usual=3, most=4)
    assert attack.ends([], 20.0) == attack.Ends()


# the readings are the ones a verification gives ---------------------------------------------
def test_a_session_is_read_once_up_to_the_farthest_line_with_a_seed_of_its_own(wide, monkeypatch):
    calls, real = [], Judge.judge

    def watched(self, turns, methods, **more):
        result = real(self, turns, methods, **more)
        calls.append((methods, more, result.parts[0]))
        return result

    monkeypatch.setattr(Judge, "judge", watched)
    found = attack.run(wide, SCALE, ANOTHER, profile=LONG, sessions=8)
    assert len(calls) == 16 and all(methods == [SCALE] and more["line"] == FARTHEST for methods, more, _ in calls)
    seeds = [more["seed"] for _, more, _ in calls]
    assert len(set(seeds)) == 16 and all(seed.startswith(wide.reference.run.digest[:16]) for seed in seeds)
    assert [tuple(part.detail["trail"]) for _, _, part in calls[0::2]] == list(found.honest)
    assert [tuple(part.detail["trail"]) for _, _, part in calls[1::2]] == list(found.attacked)
    monkeypatch.undo()
    for honest, kept, (_, more, _) in zip(wide.reference.honest, found.honest, calls[0::2]):
        assert more["exclude"] == honest.digest, "no run is held against itself"
        (part,) = wide.judge(as_turns(honest.answers), [SCALE], exclude=honest.digest, line=FARTHEST, seed=more["seed"]).parts
        assert tuple(part.detail["trail"]) == kept, "a whole honest run is read the way a verification of it reads it"
        near = held(part, {SCALE: USUAL})
        assert (near.outcome, near.answers) == evidence.stop_at(kept, USUAL)[:2]


def test_the_same_attack_is_read_the_same_way_twice(wide):
    first, second = (attack.run(wide, SCALE, ANOTHER, 30, profile=LONG, sessions=6) for _ in range(2))
    assert first == second and len(set(first.honest)) == 6
    assert attack.run(wide, SCALE, ANOTHER, 30, profile=LONG, sessions=6, seed=1) != first, "another seed makes other sessions"


@pytest.mark.parametrize("method", NOTES)
def test_a_whole_honest_run_measures_what_a_note_on_it_measures(judge, method):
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


@pytest.mark.parametrize("method", NOTES)
def test_a_note_finds_another_model_other_and_the_real_one_mostly_the_same(judge, method):
    found, mark = run(judge, method), DEFAULT_MARKS[method]
    assert len(found.honest) == len(found.attacked) == 30
    assert attack.through(found.attacked, mark) == 0
    assert attack.flagged(found.honest, mark) <= 6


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


def sizes_of(monkeypatch, judge, method, **more):
    """How many answers to each question every session held that was read."""
    sizes, real = [], Judge.judge
    monkeypatch.setattr(Judge, "judge", lambda self, turns, *a, **k: sizes.append(Counter(t.question for t in turns)) or real(self, turns, *a, **k))
    run(judge, method, **more)
    monkeypatch.undo()
    return sizes


@pytest.mark.parametrize("method", [SCALE, "token-count"])
def test_sessions_are_as_long_as_the_one_that_was_verified(judge, monkeypatch, method):
    sizes = sizes_of(monkeypatch, judge, method, profile={"t1-fruit": 3, "t3-rivers": 2, "elsewhere": 5}, sessions=8)
    drawn = [size for size in sizes if size["t1-fruit"] != 8]
    assert drawn and all(size == {"t1-fruit": 3, "t3-rivers": 2} for size in drawn)


def test_the_scale_gets_whole_sessions_and_a_note_gets_halves_of_the_honest_runs(judge, monkeypatch):
    """The scale reads the answers in another order each time. A note makes nothing of the order, so a pick as long as the run
    would measure what the run measures."""
    for method, each in ((SCALE, 8), ("token-count", 4)):
        honest = sizes_of(monkeypatch, judge, method, sessions=8)[0::2]
        assert all(size == EIGHT for size in honest[:5]), "first each honest run as it is"
        assert all(size == {question: each for question in QUESTIONS} for size in honest[5:]), method
    found = run(judge, sessions=8)
    assert len(set(found.honest)) == 8, "and no two of them are read alike"


def test_honest_runs_on_other_software_count_as_honest_and_never_as_an_attack():
    reference = make_reference(honest=5)
    reference.altered = [Run("honest-elsewhere--other-software", Maker().answers(8, seed=300)),
                         Run("4-bit--small.copy", Maker(tilt=0.3).answers(8, seed=301))]
    assert [name for name, _ in attack.copies(reference)] == ["4-bit--small.copy"]
    assert run(Judge(reference)).runs == 6


def test_a_reference_with_no_honest_run_is_split_and_never_held_against_itself(monkeypatch):
    whole, seen, real = Judge(wide_reference(each=60)), [], Judge.judge
    monkeypatch.setattr(Judge, "judge", lambda self, turns, *a, **k: seen.append((len(self.reference.run.answers), len(turns))) or real(self, turns, *a, **k))
    found = attack.run(whole, SCALE, ANOTHER, profile=LONG, sessions=30)
    half = len(whole.reference.run.answers) // 2
    assert seen[0] == (half, half), "one half of its answers is the first session, and it is held against the other half"
    assert all(held == half for held, _ in seen) and all(size == 8 * len(WIDE) for _, size in seen[1:])
    assert found.runs == 0 and len(found.honest) == 30
    honest, attacked = attack.ends(found.honest, USUAL), attack.ends(found.attacked, USUAL)
    assert honest.differs <= 1 and honest.match >= 28 and attacked.differs == 30


def test_the_honest_sessions_are_the_same_for_every_attack(judge):
    assert run(judge, share=30).honest == run(judge, share=100).honest == run(judge, other=None).honest
    assert run(judge, "first-token", share=30).honest == run(judge, "first-token", share=100).honest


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
def test_what_lies_on_the_mark_is_the_same_as_it_is_in_a_verification():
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
