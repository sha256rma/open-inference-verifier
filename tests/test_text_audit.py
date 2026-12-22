import math

import numpy as np
import pytest

from helpers import Maker, make_reference, texts, turns
from oiv.mechanisms.stats import first_word, hamming_mmd, jsd_bits, one_word
from oiv.mechanisms.text_audit import TextAudit


@pytest.fixture(scope="module")
def reference():
    return make_reference()


@pytest.fixture(scope="module")
def audit(reference):
    return TextAudit(reference)


def test_halves_follow_the_seeded_permutation_per_question(reference, audit):
    rng = np.random.default_rng(reference.seed)
    by_question = reference.run.texts()
    for rep in range(20):
        for q, answers in by_question.items():
            order = rng.permutation(len(answers))
            assert audit.half(rep, q) == [answers[i] for i in order[:len(answers) // 2]]


def test_a_seed_of_its_own_splits_the_reference_in_place_of_the_reference_seed():
    seeded = make_reference()
    seeded.seeds = {"text-audit": 5}
    audit, rng = TextAudit(seeded), np.random.default_rng(5)
    assert seeded.seed != 5
    for rep in range(20):
        for q, answers in seeded.run.texts().items():
            order = rng.permutation(len(answers))
            assert audit.half(rep, q) == [answers[i] for i in order[:len(answers) // 2]]


def test_the_seed_of_another_mechanism_leaves_the_text_audit_as_it_was(audit):
    other = make_reference()
    other.seeds = {"first-token": 5}
    cand = texts(Maker(tilt=0.1).answers(8, seed=907))
    for baseline in ("halves", "honest"):
        assert TextAudit(other).score(cand, baseline=baseline).as_dict() == audit.score(cand, baseline=baseline).as_dict()


def test_statistics_per_half_equal_the_plain_formulas(reference, audit):
    cand = texts(Maker(tilt=0.2).answers(6, seed=5))
    found = audit.statistics(cand)
    for rep in (0, 7, 19):
        half = {q: audit.half(rep, q) for q in cand}
        t1 = np.mean([jsd_bits([one_word(x) for x in half[q]], [one_word(x) for x in cand[q]]) for q in cand if q.startswith("t1-")])
        fw = np.mean([jsd_bits([first_word(x) for x in half[q]], [first_word(x) for x in cand[q]]) for q in cand if q.startswith("t3-")])
        p50 = np.mean([hamming_mmd([x.lstrip() for x in half[q]], [x.lstrip() for x in cand[q]], 50) for q in cand if q.startswith("t3-")])
        full = np.mean([hamming_mmd(half[q], cand[q], 1000) for q in cand if q.startswith("t4-")])
        assert found["t1"][rep] == pytest.approx(t1, abs=1e-9)
        assert found["t3.fw"][rep] == pytest.approx(fw, abs=1e-9)
        assert found["t3.p50"][rep] == pytest.approx(p50, abs=1e-9)
        assert found["t4"][rep] == pytest.approx(full, abs=1e-9)


def test_statistics_handle_answers_longer_than_any_reference_answer(audit):
    cand = {"t4-digits": ["7" * 60, "7" * 45, "12"]}
    found = audit.statistics(cand)
    plain = hamming_mmd(audit.half(3, "t4-digits"), cand["t4-digits"], 1000)
    assert found["t4"][3] == pytest.approx(plain, abs=1e-9)


def test_questions_with_one_answer_are_left_out(audit):
    cand = {"t1-animal": ["Otter", "Cat", "Otter"], "t1-city": ["Paris"]}
    found = audit.statistics(cand)
    only = jsd_bits([one_word(x) for x in audit.half(0, "t1-animal")], [one_word(x) for x in cand["t1-animal"]])
    assert found["t1"][0] == pytest.approx(only, abs=1e-9)
    assert math.isnan(found["t4"][0])


def test_a_sample_from_the_same_source_matches(audit):
    result = audit.score(texts(Maker().answers(8, seed=901)))
    assert result.outcome == "match" and result.value <= result.mark == 2.772
    assert result.unit == "z" and result.answers == 40


def test_a_sample_from_another_source_differs(audit):
    result = audit.score(texts(Maker(tilt=0.3).answers(8, seed=902)))
    assert result.outcome == "differs" and result.value > 2.772
    assert set(result.detail["z"]) == {"t1", "t3.p50", "t3.fw", "t4"}
    low, high = result.detail["band"]
    assert low <= result.value <= high


def test_both_baselines_agree_on_clear_cases(audit):
    same, other = texts(Maker().answers(8, seed=903)), texts(Maker(tilt=0.3).answers(8, seed=904))
    for baseline in ("honest", "halves"):
        assert audit.score(same, baseline=baseline).outcome == "match"
        assert audit.score(other, baseline=baseline).outcome == "differs"
        assert audit.score(same, baseline=baseline).detail["baseline"] == baseline


def test_the_halves_baseline_repeats_exactly(audit):
    cand = texts(Maker().answers(8, seed=905))
    first, again = audit.score(cand, baseline="halves"), audit.score(dict(cand), baseline="halves")
    assert first.value == again.value and first.detail["z"] == again.detail["z"]


def test_the_honest_baseline_leaves_out_the_session_itself(reference, audit):
    own = reference.honest[0]
    with_all = audit.score(own.texts(), baseline="honest")
    without = audit.score(own.texts(), baseline="honest", exclude=own.path)
    assert (with_all.detail["baseline_runs"], without.detail["baseline_runs"]) == (3, 2)
    assert with_all.value != without.value


def test_auto_falls_back_to_halves_when_fewer_than_two_honest_runs_remain():
    lonely = TextAudit(make_reference(honest=2))
    cand = texts(Maker().answers(8, seed=906))
    assert lonely.score(cand).detail["baseline"] == "honest"
    assert lonely.score(cand, exclude=lonely.reference.honest[0].path).detail["baseline"] == "halves"


def test_the_honest_baseline_is_drawn_at_the_sessions_answers_per_question(reference, audit):
    cand = {"t1-animal": ["Otter", "Cat", "Fox"], "t1-city": ["Paris", "Rome"]}
    rows = []
    for run in reference.honest:
        mine = run.texts()
        rows.append(audit.statistics({q: mine[q][:len(v)] for q, v in cand.items()})["t1"])
    rows = np.concatenate(rows)
    expected = np.median((audit.statistics(cand)["t1"] - rows.mean()) / rows.std(ddof=1))
    result = audit.score(cand, baseline="honest")
    assert result.detail["z"] == {"t1": pytest.approx(expected)}
    assert result.value == pytest.approx(expected)


def test_the_halves_baseline_follows_the_seeded_procedure_step_by_step(reference, audit):
    """Halves, then 60 pseudo-audits drawn from the other half with the same generator."""
    per_test = {"t1": 6, "t3": 6, "t4": 6}
    by_question = reference.run.texts()
    rng = np.random.default_rng(reference.seed)
    halves = []
    for _ in range(20):
        a, b = {}, {}
        for q, v in by_question.items():
            order = rng.permutation(len(v))
            a[q], b[q] = [v[i] for i in order[:len(v) // 2]], [v[i] for i in order[len(v) // 2:]]
        halves.append((a, b))

    def plain(half, cand):
        strip = lambda xs: [x.lstrip() for x in xs]
        mean = lambda prefix, f: float(np.mean([f(half[q], cand[q]) for q in half if q.startswith(prefix)]))
        return {
            "t1": mean("t1-", lambda r, c: jsd_bits([one_word(x) for x in r], [one_word(x) for x in c])),
            "t3.p50": mean("t3-", lambda r, c: hamming_mmd(strip(r), strip(c), 50)),
            "t3.fw": mean("t3-", lambda r, c: jsd_bits([first_word(x) for x in r], [first_word(x) for x in c])),
            "t4": mean("t4-", lambda r, c: hamming_mmd(strip(r), strip(c), 1000)),
        }

    pseudo = []
    for i in range(60):
        a, b = halves[i % 20]
        drawn = {q: [v[j] for j in rng.choice(len(v), min(per_test[q.split("-")[0]], len(v)), replace=False)] for q, v in b.items()}
        pseudo.append(plain(a, drawn))
    keys = ["t1", "t3.p50", "t3.fw", "t4"]
    mu = {k: np.mean([p[k] for p in pseudo]) for k in keys}
    sd = {k: np.std([p[k] for p in pseudo], ddof=1) for k in keys}
    cand = texts(Maker(tilt=0.1).answers(6, seed=909))
    combined = [sum((plain(a, cand)[k] - mu[k]) / sd[k] for k in keys) / math.sqrt(len(keys)) for a, _ in halves]

    result = audit.score(cand, baseline="halves", profile={q: per_test[q.split("-")[0]] for q in by_question})
    assert result.value == pytest.approx(float(np.median(combined)), abs=1e-7)
    assert result.detail["band"] == pytest.approx((min(combined), max(combined)), abs=1e-7)


def test_nothing_comparable_reads_as_not_enough(audit):
    result = audit.score({"t1-animal": ["Otter"]})
    assert result.outcome == "not-enough" and result.value is None


def test_state_adds_answers_and_scores_them_like_a_direct_call(audit):
    answers = Maker(tilt=0.3).answers(8, seed=908)
    state = audit.new_state()
    for turn in turns(answers):
        state.add(turn)
    direct = audit.score(texts(answers), answers=len(answers))
    assert (state.result().value, state.result().outcome) == (direct.value, direct.outcome)
