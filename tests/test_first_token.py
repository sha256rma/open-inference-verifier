import math
import random

import numpy as np
import pytest

from helpers import QUESTIONS, Maker, make_reference, turns
from oiv.mechanisms.first_token import FirstToken
from oiv.references.model import Answer, Reference, Run


# A plain port of the fixed criterion, used to hold the mechanism to it.
def plain_values(requests):
    listed = {}
    for d in requests:
        for token, value in d.items():
            listed.setdefault(token, []).append(value)
    return {t: float(np.median(v)) for t, v in listed.items() if len(v) >= len(requests) / 2 and np.exp(np.median(v)) > 0.01}


def plain_distance(values, requests):
    if not values or not requests:
        return math.nan
    floor = float(np.median([min(d.values()) for d in requests if d]))
    gaps = []
    for token, expected in values.items():
        seen = [d[token] for d in requests if token in d]
        gaps.append(abs((float(np.median(seen)) if len(seen) >= len(requests) / 2 else floor) - expected))
    return float(np.mean(gaps))


def plain_score(ref, cand):
    found = [plain_distance(plain_values(ref[q]), cand[q]) for q in ref if q in cand and len(cand[q]) >= 2]
    found = [d for d in found if not math.isnan(d)]
    return float(np.mean(found)) if found else math.nan


def requests(answers):
    out = {}
    for a in answers:
        if a.first_token is not None:
            out.setdefault(a.question, []).append(a.first_token)
    return out


def tiny_reference(per_question, honest=()):
    answers = [Answer(q, "x", 5, d) for q, ds in per_question.items() for d in ds]
    runs = [Run(f"h{i}", [Answer(q, "x", 5, d) for q, ds in h.items() for d in ds]) for i, h in enumerate(honest)]
    return Reference(id="r", label="Maker's service", kind="maker-api", model="m",
                     tests={"t1": {"statistics": ["one-word"]}}, run=Run("ref", answers), honest=runs, seed=4)


L = math.log


@pytest.fixture(scope="module")
def reference():
    return make_reference()


@pytest.fixture(scope="module")
def mechanism(reference):
    return FirstToken(reference)


def test_reference_keeps_tokens_listed_in_half_the_requests_with_over_one_percent():
    mechanism = FirstToken(tiny_reference({"t1-a": [
        {"A": L(0.60), "B": L(0.30), "C": L(0.05), "E": L(0.004)},
        {"A": L(0.62), "B": L(0.28), "E": L(0.006)},
        {"A": L(0.58), "D": L(0.20), "E": L(0.005)},
    ]}))
    assert mechanism.reference_values("t1-a") == {"A": pytest.approx(L(0.60)), "B": pytest.approx((L(0.30) + L(0.28)) / 2)}


def test_distance_is_the_mean_absolute_gap_in_nats():
    mechanism = FirstToken(tiny_reference({"t1-a": [{"A": L(0.6), "B": L(0.3)}] * 4}))
    result = mechanism.score({"t1-a": [{"A": L(0.5), "B": L(0.3)}, {"A": L(0.5), "B": L(0.3)}]})
    assert result.value == pytest.approx((L(0.6) - L(0.5)) / 2)
    assert result.unit == "nats" and result.answers == 2


def test_a_token_the_host_rarely_lists_takes_its_lowest_listed_value():
    mechanism = FirstToken(tiny_reference({"t1-a": [{"A": L(0.6), "B": L(0.3)}] * 4}))
    cand = {"t1-a": [{"A": L(0.6), "Z": L(0.1)}, {"A": L(0.6), "Z": L(0.2)}, {"A": L(0.6), "B": L(0.3), "Z": L(0.05)}]}
    floor = L(0.1)  # the median of each request's lowest listed value: 0.1, 0.2, 0.05
    assert mechanism.score(cand).value == pytest.approx((0 + abs(floor - L(0.3))) / 2)


def test_score_averages_questions_that_have_two_or_more_requests(reference, mechanism):
    cand = requests(Maker(tilt=0.1).answers(5, seed=31))
    cand["t1-city"] = cand["t1-city"][:1]
    result = mechanism.score(cand)
    assert result.value == pytest.approx(plain_score(requests(reference.run.answers), cand), abs=1e-12)
    assert set(result.detail["tests"]) == {"t1", "t3", "t4"} and result.detail["questions"] == 4


def test_half_split_baseline_follows_the_seeded_procedure(reference, mechanism):
    ref = requests(reference.run.answers)
    rng = np.random.default_rng(reference.seed)
    expected = []
    for _ in range(20):
        a, b = {}, {}
        for q, v in ref.items():
            order = rng.permutation(len(v))
            a[q], b[q] = [v[i] for i in order[:len(v) // 2]], [v[i] for i in order[len(v) // 2:]]
        expected.append(plain_score(a, b))
    assert mechanism.half_baseline == pytest.approx(expected, abs=1e-12)


def test_a_mechanism_seed_replaces_the_reference_seed():
    seeded = make_reference()
    seeded.seeds = {"first-token": 1}
    assert FirstToken(seeded).half_baseline != FirstToken(make_reference()).half_baseline


def test_the_mark_is_three_times_the_largest_honest_score(reference, mechanism):
    cand = requests(Maker().answers(8, seed=32))
    ref = requests(reference.run.answers)
    honest = [plain_score(ref, requests(run.answers)) for run in reference.honest]
    result = mechanism.score(cand)
    assert result.mark == pytest.approx(3 * max(mechanism.half_baseline + honest), abs=1e-12)
    assert result.detail["honest"] == pytest.approx(honest, abs=1e-12)


def test_the_same_source_matches_and_another_source_differs(mechanism):
    same = mechanism.score(requests(Maker().answers(8, seed=33)))
    other = mechanism.score(requests(Maker(tilt=0.3).answers(8, seed=34)))
    assert same.outcome == "match" and same.value <= same.mark
    assert other.outcome == "differs" and other.value > other.mark


def test_honest_runs_are_cut_to_the_sessions_requests_per_question(reference, mechanism):
    cand = {"t1-animal": requests(Maker().answers(8, seed=35))["t1-animal"][:2]}
    ref = requests(reference.run.answers)
    cut = [plain_score(ref, {"t1-animal": requests(run.answers)["t1-animal"][:2]}) for run in reference.honest]
    assert mechanism.score(cand).detail["honest"] == pytest.approx(cut, abs=1e-12)


def test_a_session_that_is_an_honest_run_is_left_out_of_its_own_baseline(reference, mechanism):
    own = reference.honest[1]
    result = mechanism.score(requests(own.answers), exclude=own.path)
    assert len(result.detail["honest"]) == 2
    assert len(mechanism.score(requests(own.answers)).detail["honest"]) == 3


def test_with_no_honest_run_the_baseline_draws_same_sized_samples_from_the_halves():
    reference = make_reference(honest=0)
    mechanism = FirstToken(reference)
    ref = requests(reference.run.answers)
    cand = requests(Maker().answers(3, seed=36))
    rng = np.random.default_rng(reference.seed)
    drawn = []
    for _ in range(20):
        a, b = {}, {}
        for q, v in ref.items():
            order = rng.permutation(len(v))
            a[q], b[q] = [v[i] for i in order[:len(v) // 2]], [v[i] for i in order[len(v) // 2:]][:len(cand[q])]
        drawn.append(plain_score(a, b))
    result = mechanism.score(cand)
    assert result.detail["honest"] == [] and result.detail["drawn"] == pytest.approx(drawn, abs=1e-12)
    assert result.mark == pytest.approx(3 * max(mechanism.half_baseline + drawn), abs=1e-12)


def test_state_matches_a_direct_score_and_skips_turns_without_probabilities(mechanism):
    answers = Maker(tilt=0.1).answers(6, seed=37)
    answers[3] = Answer(answers[3].question, answers[3].text, 12, None)
    state = mechanism.new_state()
    for i, turn in enumerate(turns(answers, failed_at=(5,))):
        state.add(turn)
        if i % 7 == 0:
            state.result()  # readings in between must not disturb later ones
    kept = [a for i, a in enumerate(answers) if i != 5]
    direct = mechanism.score(requests(kept))
    assert state.result().value == pytest.approx(direct.value, abs=1e-12)
    assert state.result().answers == direct.answers == len(answers) - 2


def test_a_window_scores_only_the_latest_requests(mechanism):
    answers = Maker().answers(6, seed=38)
    state = mechanism.new_state(window=12)
    for turn in turns(answers):
        state.add(turn)
    assert state.result().value == pytest.approx(mechanism.score(requests(answers[-12:])).value, abs=1e-12)


def test_no_probabilities_reads_as_not_enough(mechanism):
    result = mechanism.score({})
    assert result.outcome == "not-enough" and result.value is None
    assert mechanism.score({"t1-animal": [{"Ot": -0.1}]}).outcome == "not-enough"


def test_a_reference_without_probabilities_is_not_usable():
    reference = Reference(id="r", label="x", kind="maker-api", model="m", tests={},
                          run=Run("ref", [Answer("t1-a", "x", 5, None)] * 4), seed=1)
    assert FirstToken(reference).usable is False
    assert FirstToken(make_reference()).usable is True
