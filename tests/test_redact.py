import pytest

from oiv.redact import MASK, redact


@pytest.mark.parametrize("secret", [
    "cashuAeyJ0b2tlbiI6W3sibWludCI6Imh0dHBzOi8vbWludC5leGFtcGxlIn1dfQ",
    "cashuBo2FteCJodHRwczovL21pbnQuZXhhbXBsZWF1Y3NhdA",
    "nsec1qqqsyqcyq5rqwzqfpg9scrgwpugpzysnzs23v9ccrydpk8qarc0sldruwn",
    "sk-or-v1-0123456789abcdef0123456789abcdef",
    "sk-abcdefghijklmnopqrstuvwx",
])
def test_secret_shapes_are_masked_inside_text(secret):
    assert redact(f"before {secret} after") == f"before {MASK} after"


def test_bearer_value_is_masked_and_the_word_dropped():
    assert redact("Authorization: Bearer abc.def-123") == f"Authorization: {MASK}"


def test_fields_with_secret_names_are_masked_whatever_they_hold():
    shown = redact({"token": "short", "api_key": "x", "nested": {"mnemonic": "word word", "note": "fine"}, "tokens": 12})
    assert shown == {"token": MASK, "api_key": MASK, "nested": {"mnemonic": MASK, "note": "fine"}, "tokens": 12}


def test_lists_and_plain_values_pass_through():
    assert redact(["plain text", 3, None, 1.5]) == ["plain text", 3, None, 1.5]


def test_ordinary_words_that_start_like_keys_are_kept():
    assert redact("the task-list and a sk-8 board") == "the task-list and a sk-8 board"
