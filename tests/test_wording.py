import pytest

from helpers import make_reference
from oiv.score.wording import NOT_MEASURED, distance, ledgers, limits, verdict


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


def test_the_line_comes_from_the_rules(reference):
    assert verdict(reference, 4.0, label_at=5.0).kind == "not-enough"
    assert verdict(reference, 5.0, label_at=5.0).kind == "match"


def test_sessions_without_a_reference_and_the_reference_itself_say_so(reference):
    assert verdict(None, None, 3.0).text == "No reference loaded for this model"
    assert verdict(reference, None, 3.0, is_reference=True).text == "This session is the reference"


def test_a_maker_reference_never_speaks_about_weights(reference):
    words = " ".join([verdict(reference, d, 3.0).text for d in (-20, -5, 0, 5, 20)] + limits(reference)).lower()
    for claim in ("altered", "tampered", "fake", "cheat", "dishonest", "quantized", "genuine"):
        assert claim not in words
    assert "cannot" in words


def test_alternatives_a_maker_reference_cannot_test_read_not_measured(reference):
    rows = ledgers(reference, 10.8)
    assert rows[0] == ("Same service as Maker's service", "+10.8 dB")
    assert [value for _, value in rows[1:]] == [NOT_MEASURED] * (len(rows) - 1) and len(rows) >= 3
    assert any("4-bit" in name for name, _ in rows) and any("8-bit" in name for name, _ in rows)


def test_distance_is_worded_per_mechanism():
    assert distance("text-audit", 8.2717, 2.772, {}) == "8.27 against a mark of 2.77"
    assert distance("first-token", 0.3127, 0.1548, {}) == "0.313 nats against a mark of 0.155"
    assert distance("token-count", 170, 0, {"compared": 170}) == "170 of 170 questions"
    assert distance("text-audit", None, 2.772, {}) == ""


def test_a_reference_of_a_kind_the_program_does_not_know_gets_the_weaker_claim(reference):
    known_limits, known_question = limits(reference), ledgers(reference, 10.8)[0][0]
    reference.kind = "maker_api"     # a slip for maker-api
    assert limits(reference) == known_limits
    assert ledgers(reference, 10.8)[0][0] == known_question == "Same service as Maker's service"


def test_only_a_reference_built_on_named_weights_speaks_about_weights(reference):
    reference.kind, reference.weights = "own-gpu", "sha256:" + "ab" * 32
    assert ledgers(reference, 10.8)[0][0] == "Same weights as Maker's service"
    assert "named by their hash" in limits(reference)[0]
