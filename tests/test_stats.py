import random

import pytest

from oiv.mechanisms.stats import first_word, hamming_mmd, jsd_bits, one_word


@pytest.mark.parametrize("text, word", [
    ("  Otter.", "otter"),
    ("**Paris**\n", "paris"),
    ("OTTER", "otter"),
    ("The answer is 7", "the"),
    ("\u0642\u0637", "\u0642\u0637"),
    ("\"Seven\"", "seven"),
    ("", ""),
    ("   ", ""),
    ("...", "..."),
    ("\u84dd\u8272\u3002", "\u84dd\u8272"),
    ("\u201cBlue\u201d", "blue"),
    ("$5", "5"),
    ("\u200f67", "\u200f67"),
])
def test_one_word_takes_the_first_word_without_case_or_edge_punctuation(text, word):
    assert one_word(text) == word


@pytest.mark.parametrize("text, word", [
    (" Rivers carry silt", "rivers"),
    ("", ""),
    ("Supercalifragilisticexpialidocious!", "supercalifragilisticexpi"),
    ("The. end", "the."),
])
def test_first_word_is_lowercased_and_cut_at_24_characters(text, word):
    assert first_word(text) == word


def test_jsd_is_zero_for_the_same_distribution():
    assert jsd_bits(["a", "b", "a", "b"], ["b", "a"]) == pytest.approx(0.0, abs=1e-12)


def test_jsd_is_one_bit_for_disjoint_answers():
    assert jsd_bits(["a", "a"], ["b", "c"]) == pytest.approx(1.0)


def test_jsd_matches_a_hand_computed_value():
    # P = (1/2, 1/2), Q = (1, 0), M = (3/4, 1/4)
    assert jsd_bits(["x", "x", "y", "y"], ["x", "x", "x", "x"]) == pytest.approx(0.311278, abs=1e-6)


def brute_mmd(ref, cand, length):
    def k(x, y):
        x, y = x[:length].ljust(length, "\0"), y[:length].ljust(length, "\0")
        return sum(a == b for a, b in zip(x, y)) / length
    nr, nc = len(ref), len(cand)
    krr = sum(k(ref[i], ref[j]) for i in range(nr) for j in range(nr) if i != j) / (nr * (nr - 1))
    kcc = sum(k(cand[i], cand[j]) for i in range(nc) for j in range(nc) if i != j) / (nc * (nc - 1))
    krc = sum(k(r, c) for r in ref for c in cand) / (nr * nc)
    return krr - 2 * krc + kcc


def test_mmd_is_zero_when_every_string_is_the_same():
    assert hamming_mmd(["ab"] * 4, ["ab"] * 2, 50) == pytest.approx(0.0, abs=1e-12)


def test_mmd_is_two_when_nothing_matches_over_the_full_length():
    assert hamming_mmd(["aa"] * 3, ["bb"] * 3, 2) == pytest.approx(2.0)


def test_padding_matches_padding_but_not_text():
    # position 0 matches everywhere, position 1 is text against padding, positions 2 and 3 are padding
    assert hamming_mmd(["a"] * 4, ["ab"] * 2, 4) == pytest.approx(0.5)


def test_text_past_the_length_is_ignored():
    assert hamming_mmd(["abX", "abY", "abZ"], ["abQ", "abR"], 2) == pytest.approx(0.0, abs=1e-12)


def test_mmd_agrees_with_a_plain_double_loop_on_random_strings():
    rng = random.Random(5)
    alphabet = "ab\u00e9 01"
    make = lambda n: ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 12))) for _ in range(n)]
    for length in (5, 12, 50):
        ref, cand = make(9), make(4)
        assert hamming_mmd(ref, cand, length) == pytest.approx(brute_mmd(ref, cand, length), abs=1e-12)
