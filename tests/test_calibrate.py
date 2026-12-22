import math

import pytest

from oiv.score.calibrate import Seen, weigh


def pool():
    same = [Seen(f"s{i}", f"route-s{i // 2}", True, "match") for i in range(10)]
    other = [Seen(f"o{i}", f"route-o{i // 2}", False, "differs") for i in range(40)]
    return same + other


def test_rates_come_from_the_other_routes_only():
    # route-o0 holds o0 and o1, so 38 other-service sessions remain
    weighed = weigh("differs", "route-o0", pool())
    assert (weighed.same, weighed.other) == ((0, 10), (38, 38))
    assert weighed.db == pytest.approx(10 * math.log10(0.3 / (1 - 3 / 38)))


def test_a_same_service_session_leaves_out_its_own_route():
    weighed = weigh("match", "route-s0", pool())
    assert (weighed.same, weighed.other) == ((8, 8), (0, 40))
    assert weighed.db == pytest.approx(10 * math.log10((1 - 3 / 8) / (3 / 40)))


def test_an_outcome_nobody_else_had_is_counted_as_zero_of_n():
    weighed = weigh("not-enough", "route-x", pool())
    assert (weighed.same, weighed.other) == ((0, 10), (0, 40)) and weighed.db == 0.0


def test_not_enough_readings_stay_in_the_totals():
    readings = pool() + [Seen("late", "route-late", True, "not-enough")]
    assert weigh("match", "route-x", readings).same == (10, 11)


def test_a_small_pool_reads_zero_and_says_so():
    tiny = [Seen("a", "r1", True, "match"), Seen("b", "r2", False, "differs")]
    weighed = weigh("match", "r3", tiny)
    assert weighed.db == 0.0 and "too few" in weighed.note
