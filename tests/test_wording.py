import pytest

from helpers import make_reference
from oiv.score.wording import distance, verdict


@pytest.fixture
def reference():
    return make_reference()


def test_a_strong_positive_result_reads_as_a_match(reference):
    v = verdict(reference, 10.8, label_at=3.0)
    assert (v.kind, v.text) == ("match", "Matches Maker's service")


def test_a_strong_negative_result_reads_as_a_difference(reference):
    v = verdict(reference, -5.0, label_at=3.0)
    assert (v.kind, v.text) == ("differs", "Differs from Maker's service")


@pytest.mark.parametrize("db", [0.0, 2.9, -2.9, None])
def test_a_weak_or_missing_result_reads_as_not_enough(reference, db):
    assert verdict(reference, db, label_at=3.0).text == "Not enough answers yet"


def test_readings_that_too_few_other_sessions_could_weigh_are_not_called_too_few_answers(reference):
    v = verdict(reference, 0.0, label_at=3.0, alone=True)
    assert (v.kind, v.text) == ("not-enough", "Not enough other sessions yet")
    assert verdict(reference, 10.8, label_at=3.0, alone=True).kind == "match"  # a label is never taken away by it


def test_the_line_comes_from_the_rules(reference):
    assert verdict(reference, 4.0, label_at=5.0).kind == "not-enough"
    assert verdict(reference, 5.0, label_at=5.0).kind == "match"


def test_sessions_without_a_reference_and_the_reference_itself_say_so(reference):
    assert verdict(None, None, 3.0).text == "No reference exists for this model yet"
    assert verdict(reference, None, 3.0, is_reference=True).text == "This session is the reference"


def test_distance_is_worded_per_mechanism():
    assert distance("text-audit", 8.2717, 2.772, {}) == "8.27 against a mark of 2.77"
    assert distance("first-token", 0.3127, 0.1548, {}) == "0.313 nats against a mark of 0.155"
    assert distance("token-count", 170, 0, {"compared": 170}) == "170 of 170 questions"
    assert distance("text-audit", None, 2.772, {}) == ""


def test_a_result_makes_no_claim_about_a_host(reference):
    words = " ".join(verdict(reference, d, 3.0).text for d in (-20, -5, 0, 5, 20)).lower()
    for claim in ("altered", "tampered", "fake", "cheat", "dishonest", "quantized", "genuine"):
        assert claim not in words
