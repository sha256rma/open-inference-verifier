"""The arithmetic of readings. The first block holds the worked cases the scoring was specified with."""
import math

import pytest

from oiv.score.decibans import CAP, combine, decibans, from_counts


@pytest.mark.parametrize("p_genuine, p_alternative, expected", [
    (0.897, 0.055, 12.1),    # text audit passes, against a 4-bit copy
    (0.897, 0.50, 2.5),      # text audit passes, against a weights-only 8-bit copy
    (0.99, 0.015, 18.2),     # token probabilities pass, against a 4-bit copy
    (0.067, 0.945, -11.5),   # text audit flags on the reference's own engine
    (0.204, 0.945, -6.7),    # text audit flags on a different engine
])
def test_a_reading_is_ten_times_the_log_of_the_likelihood_ratio(p_genuine, p_alternative, expected):
    assert decibans(p_genuine, p_alternative) == pytest.approx(expected, abs=0.05)


def test_exact_replay_passing_is_worth_about_twelve():
    assert decibans(0.94, 0.06) == pytest.approx(12, abs=0.1)


def test_a_check_blind_to_an_alternative_reads_zero():
    assert decibans(0.99, 0.99) == 0.0


def test_the_worked_sequence_adds_independent_readings():
    text_4, text_8 = decibans(0.897, 0.055), decibans(0.897, 0.50)
    token_4, token_8 = decibans(0.99, 0.015), 0.0
    replay = decibans(0.94, 0.06)
    against_4 = [("text 1", text_4), ("text 2", text_4), ("token", token_4), ("replay 1", replay), ("replay 2", replay)]
    against_8 = [("text 1", text_8), ("text 2", text_8), ("token", token_8), ("replay 1", replay), ("replay 2", replay)]
    assert combine(against_4) == pytest.approx(66, abs=0.5)
    assert combine(against_8) == pytest.approx(29, abs=0.5)
    assert combine(against_8[:4]) < 20 < combine(against_8)


def test_readings_drawn_from_the_same_answers_count_once():
    assert combine([("answers", 10.0), ("answers", 4.0), ("answers", -2.0)]) == 10.0
    assert combine([("answers", -8.0), ("answers", 4.0)]) == -8.0
    assert combine([("answers", 10.0), ("other answers", 4.0)]) == 14.0
    assert combine([]) == 0.0


def test_a_reading_is_capped():
    assert CAP == 20.0
    assert decibans(0.999, 0.00001) == 20.0 and decibans(0.00001, 0.999) == -20.0
    assert decibans(0.999, 0.00001, cap=30.0) == 30.0


def test_all_of_n_and_none_of_n_are_bounded_by_the_rule_of_three():
    weighed = from_counts(same=(10, 10), other=(0, 51))
    assert (weighed.p_same, weighed.p_other) == (pytest.approx(0.7), pytest.approx(3 / 51))
    assert weighed.db == pytest.approx(10 * math.log10(0.7 / (3 / 51)))


def test_a_flag_is_bounded_from_the_other_side():
    weighed = from_counts(same=(0, 10), other=(51, 51))
    assert weighed.db == pytest.approx(10 * math.log10(0.3 / (1 - 3 / 51)))
    assert weighed.db < 0


def tail(k, n, p):
    """The chance of k or fewer events in n at rate p."""
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def test_counts_between_none_and_all_take_the_cautious_end_of_an_exact_interval():
    flagged = from_counts(same=(1, 10), other=(51, 51))
    # the largest rate at which one or no flag in ten would still happen one time in twenty
    assert tail(1, 10, flagged.p_same) == pytest.approx(0.05, abs=1e-6) and flagged.p_same == pytest.approx(0.3942, abs=1e-4)
    assert flagged.db == pytest.approx(10 * math.log10(flagged.p_same / (1 - 3 / 51)))
    passed = from_counts(same=(9, 10), other=(5, 50))
    assert passed.p_same == pytest.approx(1 - flagged.p_same)
    assert tail(5, 50, passed.p_other) == pytest.approx(0.05, abs=1e-6)
    assert passed.db == pytest.approx(10 * math.log10(passed.p_same / passed.p_other))


def test_one_more_flag_on_the_reference_side_never_makes_a_flag_count_for_more():
    readings = [from_counts(same=(k, 10), other=(51, 51)).db for k in range(0, 10)]
    assert readings == sorted(readings) and readings[0] < 0 and readings[-1] == 0.0


def test_one_more_pass_on_the_other_side_never_makes_a_pass_count_for_more():
    readings = [from_counts(same=(10, 10), other=(k, 51)).db for k in range(0, 40)]
    assert readings == sorted(readings, reverse=True) and readings[0] > 0 and readings[-1] == 0.0


def test_bounds_never_tighten_as_counts_move_inward_even_for_tiny_pools():
    for n in (1, 2, 3, 5, 9):
        bounds = [from_counts(same=(k, n), other=(40, 40)).p_same for k in range(0, n)]
        assert bounds == sorted(bounds), (n, bounds)


@pytest.mark.parametrize("same, other", [
    ((2, 2), (0, 2)),      # two of two is bounded down to zero
    ((10, 10), (45, 51)),  # bounded 0.7 falls below the other rate
    ((0, 10), (6, 51)),    # bounded 0.3 rises above the other rate
    ((5, 10), (5, 10)),    # the same rate on both sides
    ((0, 0), (5, 10)),     # nobody to compare with
    ((5, 10), (0, 0)),
])
def test_a_reading_that_the_bounds_cannot_hold_up_reads_zero(same, other):
    weighed = from_counts(same=same, other=other)
    assert weighed.db == 0.0 and weighed.note


def test_counts_are_capped_too():
    assert from_counts(same=(1000, 1000), other=(0, 100000)).db == 20.0


def test_a_bound_already_worked_out_is_not_worked_out_again(monkeypatch):
    import oiv.score.decibans as module

    calls = []
    real = module._tail
    monkeypatch.setattr(module, "_tail", lambda k, n, p: calls.append((k, n)) or real(k, n, p))
    first = module.at_most(5, 9973)
    worked = len(calls)
    assert worked > 0 and module.at_most(5, 9973) == first and len(calls) == worked
    assert module.at_least(9968, 9973) == 1 - first and len(calls) == worked
