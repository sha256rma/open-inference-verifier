"""Several mechanisms that decide for one request. An honest host may read Differs in at most 1 of 100, whatever somebody runs, leaves out or stops."""
import math
import random
from dataclasses import asdict
from itertools import permutations, product

import numpy as np
import pytest

from oiv import together
from oiv.evidence import LINES
from oiv.verify import DIFFERS, MATCH, NOT_ENOUGH, SCALE, UNCLEAR, Part, outcome_of

PAIR = {"lamp": 0.5, "glow": 0.5}


# the lines ----------------------------------------------------------------------------------
def test_a_smaller_share_puts_the_line_farther_away():
    assert together.lines({SCALE: 0.5, "lamp": 0.25, "glow": 0.25}, 20.0) == pytest.approx({SCALE: 23.0103, "lamp": 26.0206, "glow": 26.0206}, abs=1e-4)
    assert together.lines({SCALE: 0.9, "lamp": 0.1}, 40.0)["lamp"] == pytest.approx(50)


def test_a_mechanism_alone_keeps_the_line_that_somebody_set():
    assert together.lines({"lamp": 0.3}, 12.34) == {"lamp": 12.34} and together.lines({}, 20.0) == {}


def test_whoever_drops_out_leaves_its_share_to_the_others():
    assert together.lines({SCALE: 0.5, "lamp": 0.3}, 20.0) == pytest.approx(together.lines({SCALE: 0.625, "lamp": 0.375}, 20.0))


def test_all_lines_together_stand_for_the_chance_of_one_line():
    chance = random.Random(4)
    for _ in range(200):
        line, shares = chance.uniform(*LINES), {name: chance.uniform(0.001, 1) for name in range(chance.randint(1, 6))}
        assert together.joint(together.lines(shares, line).values()) == pytest.approx(line)
    assert round(10 ** (together.joint([23.0103, 23.0103]) / 10)) == 100


# the pointer --------------------------------------------------------------------------------
def found(value, mark, outcome=NOT_ENOUGH, method="program", name="lamp") -> dict:
    """A finding as a report holds it."""
    return {"name": name, "method": method, "value": value, "mark": mark, "outcome": outcome}


def test_the_pointer_follows_the_mechanism_closest_to_its_own_line():
    near, far = found(-14.0, 21.0), found(15.0, 27.0, name="glow")
    assert together.leading([near, far]) is near is together.leading([far, near]), "7 are missing here and 12 there"
    assert together.leading([]) is None and together.leading([found(None, 20.0)]) is None


def test_differs_goes_before_matches_wherever_each_stands():
    up, down = found(26.5, 23.0, MATCH), found(-23.1, 23.0, DIFFERS, name="glow")
    assert all(together.leading(list(order)) is down for order in permutations([up, down, found(20.0, 23.0)]))


def test_the_references_of_the_text_audit_count_as_one_that_stands_at_the_highest():
    """A host serves one of them at most, so it differs only when it differs from each. The lowest one alone moves nothing."""
    low, high = found(-23.4, 23.0, DIFFERS, SCALE), found(-3.0, 23.0, method=SCALE)
    assert together.leading([low, high]) is high and together.leading([low]) is low
    assert together.leading([low, high, found(5.0, 23.0)])["value"] == 5.0


def test_text_audits_with_other_lines_say_together_what_they_say_about_a_session():
    """Somebody can set a line for each of them. One that reached Matches speaks for all, and they differ only when each of them does."""
    chance = random.Random(5)
    for _ in range(500):
        parts = []
        for _ in range(chance.randint(1, 3)):
            mark = chance.choice((10.0, 20.0, 40.0))
            value = chance.uniform(-1.3, 1.3) * mark
            parts.append(Part(SCALE, MATCH if value >= mark else DIFFERS if value <= -mark else NOT_ENOUGH, value, mark))
        said = together.leading(map(asdict, parts))["outcome"]
        assert (UNCLEAR if said == NOT_ENOUGH else said) == outcome_of(parts), parts


# the promise --------------------------------------------------------------------------------
def ever_differs(numbers, shares) -> bool:
    """True when a mechanism ever stands at its own line. Nothing else can end a request at Differs, so this covers every order and every moment to stop."""
    return any(max(mine) >= 10 ** (line / 10) for mine, line in zip(numbers, together.lines(shares, 20.0).values()))


# Honest hosts by hand, as chances of a world, each with the numbers of two mechanisms after the first response and after the second one.
KNOWS = [(0.00625, [[80, 160], [40, 40]]), (0.00625, [[80, 0], [120, 120]]), (0.9875, [[0, 0], [0, 0]])]
OLDER = [(0.0075, [[200 / 3, 400 / 3], [200 / 3, 0]]), (0.0075, [[200 / 3, 0], [200 / 3, 400 / 3]]), (0.985, [[0, 0], [0, 0]])]


@pytest.mark.parametrize("worlds, broken", [(KNOWS, 0.0125), (OLDER, 0.015)], ids=["one knows how the other goes on", "an older number beside a later one"])
def test_a_sum_would_break_the_promise_that_the_lines_keep(worlds, broken):
    """Each mechanism is fair on its own, since a coin decides how it goes on or nothing changes. Yet both together tell more than either one."""
    for mechanism, response in product((0, 1), (0, 1)):
        assert sum(chance * numbers[mechanism][response] for chance, numbers in worlds) == pytest.approx(1), "an honest host, on average"
    added = sum(chance for chance, numbers in worlds if max(sum(pair) / 2 for pair in product(*numbers)) > 99.9)
    assert added == pytest.approx(broken) and added > 0.01, "what half of each would give, added up"
    assert sum(chance for chance, numbers in worlds if ever_differs(numbers, PAIR)) <= 0.01


def honest(hosts: int, responses: int, steps: list[float], seed: int) -> np.ndarray:
    """The numbers toward Differs of honest hosts, by host, mechanism and response. A coin for each response multiplies the number of a
    mechanism by 1 + step or by 1 - step, so it averages 1 however long somebody reads. Half of the coins are the same for all of them."""
    draw = np.random.default_rng(seed)
    coins, shared = draw.random((hosts, len(steps), responses)) < 0.5, draw.random((hosts, 1, responses)) < 0.5
    step = np.array(steps)[None, :, None]
    return np.cumprod(np.where(np.where(shared, coins[:, :1], coins), 1 + step, 1 - step), axis=2)


@pytest.mark.parametrize("shares, steps", [(PAIR, (0.5, 0.4)), ({"a": 0.4, "b": 0.3, "c": 0.2, "d": 0.1}, (0.5, 0.4, 0.6, 0.45))], ids=["two", "four"])
def test_honest_hosts_read_differs_in_at_most_one_of_a_hundred(shares, steps):
    numbers = honest(20_000, 80, list(steps), seed=11)
    ended = sum(ever_differs(host, shares) for host in numbers)
    assert 0.004 * len(numbers) < ended <= 0.01 * len(numbers), "it comes close to the promise and keeps it"
    assert (numbers.max(axis=(1, 2)) >= 100).sum() > 0.01 * len(numbers), "with the usual line for each of them the same hosts break it"
