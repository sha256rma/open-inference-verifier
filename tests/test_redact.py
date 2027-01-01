import json
import time

import pytest

from oiv.redact import DEPTH, MASK, REREADS, TRIES, redact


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


@pytest.mark.parametrize("held", [{"sk-or-v1-decoydecoydecoydecoy": 1}, {"seen": [{"nsec1decoydecoydecoydecoydecoydecoy": {"note": "kept"}}]}])
def test_a_name_that_is_a_secret_itself_is_masked_in_a_structure_as_it_is_in_text(held):
    assert "decoy" not in json.dumps(redact(held)) and json.dumps(redact(held)) == redact(json.dumps(held))


def test_lists_and_plain_values_pass_through():
    assert redact(["plain text", 3, None, 1.5]) == ["plain text", 3, None, 1.5]


def test_ordinary_words_that_start_like_keys_are_kept():
    assert redact("the task-list and a sk-8 board") == "the task-list and a sk-8 board"


@pytest.mark.parametrize("name", ["Authorization", "X-Api-Key", "apiKey", "access-token", "Set-Cookie", "PASSWORD", "x-cashu"])
def test_a_secret_name_is_known_in_any_case_and_with_any_separator(name):
    assert redact({name: "plain value"}) == {name: MASK}


def test_counts_and_route_keys_are_not_secret_names():
    kept = {"tokens": 12, "prompt_tokens": 5, "max_tokens": 16, "total_tokens": 9, "key": "wl:node:maker"}
    assert redact(kept) == kept


def test_a_secret_name_hides_its_value_inside_text_that_holds_json():
    shown = redact('upstream said {"headers": {"Authorization": "Basic dXNlcjpwYXNz", "accept": "*/*"}, "seed": 4242}')
    assert "dXNlcjpwYXNz" not in shown and "4242" not in shown
    assert shown.startswith("upstream said ") and '"accept": "*/*"' in shown


def test_a_secret_name_hides_a_whole_structure_inside_json_text():
    shown = redact('{"token": {"mint": "plain-mint", "proofs": ["plain-proof"]}, "note": "kept"}')
    assert "plain-mint" not in shown and "plain-proof" not in shown and "kept" in shown


def test_json_text_with_nothing_to_hide_comes_back_untouched():
    text = '{"a":1,  "b": [1,2], "tokens": 3}'
    assert redact(text) == text


# secrets that text carries outside JSON --------------------------------------------------
AFTER_A_HEADER = [
    ("Authorization: Basic dXNlcjpwYXNz", f"Authorization: {MASK}"),
    ("authorization: bearer abc.def", f"authorization: {MASK}"),
    ("AUTHORIZATION: BASIC dXNlcjpwYXNz", f"AUTHORIZATION: {MASK}"),
    ("Proxy-Authorization: Basic dXNlcjpwYXNz\nAccept: */*", f"Proxy-Authorization: {MASK}\nAccept: */*"),
    ("401, sent Authorization: Basic dXNlcjpwYXNz== and gave up", f"401, sent Authorization: {MASK} and gave up"),
    ("Authorization: dXNlcjpwYXNz", f"Authorization: {MASK}"),
    ("sent authorization=Token abc123, then stopped", f"sent authorization={MASK}, then stopped"),
    ("headers {'Authorization': 'Basic dXNlcjpwYXNz', 'Accept': '*/*'}", f"headers {{'Authorization': '{MASK}', 'Accept': '*/*'}}"),
    ('curl -H "authorization: basic dXNlcjpwYXNz" -H "accept: */*"', f'curl -H "authorization: {MASK}" -H "accept: */*"'),
    ("headers: { Authorization: 'Basic dXNlcjpwYXNz', accept: '*/*' }", f"headers: {{ Authorization: '{MASK}', accept: '*/*' }}"),
    ('Authorization: "Basic dXNlcjpwYXNz"', f'Authorization: "{MASK}"'),
    ("(Authorization: Basic dXNlcjpwYXNz)", f"(Authorization: {MASK})"),
]


@pytest.mark.parametrize("text, shown", AFTER_A_HEADER)
def test_credentials_after_an_authorization_header_are_masked_in_any_case(text, shown):
    assert redact(text) == shown


PROSE = ["a basic question", "the bearer of news", "Basic income is a policy", "authorization was refused by the host",
         "the bearer token ran out", "an authorization header is missing"]


@pytest.mark.parametrize("text", PROSE)
def test_prose_about_basic_bearer_and_authorization_is_kept(text):
    assert redact(text) == text


IN_AN_ADDRESS = [
    ("https://user:pass@host.example/x", f"https://{MASK}@host.example/x"),
    ("fetch wss://key-only@relay.example now", f"fetch wss://{MASK}@relay.example now"),
    ("db postgres://user:p@ss@db.example:5432/main", f"db postgres://{MASK}@db.example:5432/main"),
    ("https://user:pa\\ss@host.example/x", f"https://{MASK}@host.example/x"),
]


@pytest.mark.parametrize("text, shown", IN_AN_ADDRESS)
def test_the_user_and_password_in_an_address_are_masked(text, shown):
    assert redact(text) == shown


NO_USER = ["https://host.example/@handle", "write to someone@host.example", "https://host.example/x?to=a@b.example",
           "see https://host.example/v1 and ask @someone"]


@pytest.mark.parametrize("text", NO_USER)
def test_an_address_that_carries_no_user_is_kept(text):
    assert redact(text) == text


SET_BY_NAME = [
    ("?api_key=plain&model=m", f"?api_key={MASK}&model=m"),
    ("token=plain", f"token={MASK}"),
    ("GET /v1/x?model=m&X-Api-Key=plain-value HTTP/1.1", f"GET /v1/x?model=m&X-Api-Key={MASK} HTTP/1.1"),
    ("sid=1; access_token=plain; theme=dark", f"sid=1; access_token={MASK}; theme=dark"),
    ('password = "plain value" # kept', f'password = "{MASK}" # kept'),
    ("secret='plain value', port=8", f"secret='{MASK}', port=8"),
    ("(token=plain)", f"(token={MASK})"),
    ("password=pla\\in next", f"password={MASK} next"),
]


@pytest.mark.parametrize("text, shown", SET_BY_NAME)
def test_a_value_set_under_a_secret_name_is_masked(text, shown):
    assert redact(text) == shown


OTHER_NAMES = ["max_tokens=16", "tokens=3&prompt_tokens=5", "temperature=1.0, top_p=0.9", "if token == expected",
               "token=", "x = 1 and y = 2", '{"a": "token=", "b": "x"}']


@pytest.mark.parametrize("text", OTHER_NAMES)
def test_a_value_set_under_any_other_name_is_kept(text):
    assert redact(text) == text


HOLDS_JSON = [
    'error: {"token": {"mint": "plain-mint"}} after 3 tries',
    'note {"data": "{\\"password\\": \\"plain-word\\"}", "kept": 1} end',
    '{"url": "https://user:pass@host.example/x?api_key=plain", "headers": ["authorization: basic dXNlcjpwYXNz"]}',
    "[" * 200 + '"plain-deep"' + "]" * 200,
]


@pytest.mark.parametrize("text", [text for text, _ in AFTER_A_HEADER + IN_AN_ADDRESS + SET_BY_NAME] + HOLDS_JSON)
def test_text_redacted_once_does_not_change_when_redacted_again(text):
    once = redact(text)
    assert once != text and redact(once) == once


# JSON that sits inside longer text ------------------------------------------------------
def test_a_secret_name_hides_a_whole_structure_in_json_that_sits_inside_longer_text():
    shown = redact('error: {"token": {"mint": "plain-mint"}} after 3 tries')
    assert shown == f'error: {{"token": "{MASK}"}} after 3 tries'


def test_a_secret_is_found_in_json_that_is_kept_as_a_string_inside_json():
    shown = redact('note {"data": "{\\"password\\": \\"plain-word\\"}", "kept": 1} end')
    assert "plain-word" not in shown and shown.startswith("note {") and shown.endswith("} end")
    inner = json.loads(json.loads(shown[len("note "):-len(" end")])["data"])
    assert inner == {"password": MASK}


def test_a_secret_is_found_in_json_kept_as_a_string_three_levels_down():
    text = json.dumps({"a": json.dumps({"b": json.dumps({"mnemonic": ["plain", "words"], "kept": True})})})
    shown = redact(f"said {text}.")
    assert "plain" not in shown and "words" not in shown and "kept" in shown and shown.startswith("said {")


def test_only_the_json_that_held_a_secret_is_written_again():
    shown = redact('first {"a":1,  "b":2} then {"token":   {"mint": "plain-mint"},"n":1} last [1,  2]')
    assert shown == f'first {{"a":1,  "b":2}} then {{"token": "{MASK}", "n": 1}} last [1,  2]'


def test_text_around_json_with_nothing_to_hide_comes_back_untouched():
    text = 'said {"a":1,  "b": [1,2]} then [3,  4], {not json}, [sic] and {"cut": [1, 2'
    assert redact(text) == text


def test_json_is_found_after_brackets_that_are_not_json():
    shown = redact('[sic] {name} {"a": None} [1, 2 {"mnemonic": ["plain", "words"]}')
    assert shown == f'[sic] {{name}} {{"a": None}} [1, 2 {{"mnemonic": "{MASK}"}}'


def test_json_inside_cut_off_json_is_still_read():
    shown = redact('{"rows": [{"id": 1, "token": {"mint": "plain-mint"}}, {"id": 2, "note": "cut he')
    assert "plain-mint" not in shown and shown.endswith('{"id": 2, "note": "cut he')


def test_json_that_is_written_again_can_still_be_sent_when_it_holds_half_of_a_character_pair():
    text = 'see {"note": "half \\ud83d of a pair", "token": {"mint": "plain-mint"}} end'
    shown = redact(text)
    assert shown == 'see {"note": "half \\ud83d of a pair", "token": "[redacted]"} end'
    assert shown.encode("utf-8") and redact(shown) == shown


def test_a_list_of_strings_that_hold_json_is_read():
    shown = redact('got ["{\\"token\\": {\\"mint\\": \\"plain-mint\\"}}", 7] back')
    assert "plain-mint" not in shown and shown.startswith("got [") and shown.endswith(", 7] back")


# text made to stall the reading of JSON, or to break it ---------------------------------
def quickest(run, times=3):
    """The shortest of a few timings, so that a busy machine does not fail a test."""
    took = []
    for _ in range(times):
        started = time.perf_counter()
        run()
        took.append(time.perf_counter() - started)
    return min(took)


def test_text_with_thousands_of_false_starts_of_json_is_given_up_on_quickly():
    text = '{"a" ' * 40_000
    assert redact(text) == text and quickest(lambda: redact(text)) < 1.0


def test_false_starts_that_each_read_to_the_end_are_given_up_on_quickly():
    text = "[" * 2_000 + "1," * 50_000 + '"'
    assert redact(text) == text and quickest(lambda: redact(text)) < 1.0


HELD = '{"token": {"mint": "plain-mint"}}'


def test_json_past_the_false_starts_that_are_tried_is_left_as_text():
    assert "plain-mint" not in redact('{"a" ' * (TRIES - 1) + HELD)
    text = '{"a" ' * (TRIES + 1) + HELD
    assert redact(text) == text


def test_json_past_false_starts_that_read_the_text_too_many_times_is_left_as_text():
    assert "plain-mint" not in redact("[" * (REREADS - 1) + "1," * 1_000 + HELD)
    text = "[" * (REREADS + 12) + "1," * 1_000 + HELD
    assert redact(text) == text


DEEP = ["[" * 100_000, "[" * 100_000 + '"', "[" * 100_000 + '"a"' + "]" * 100_000, '{"a":' * 100_000,
        'said "this" then ' + "[" * 100_000]


@pytest.mark.parametrize("text", DEEP, ids=["brackets", "brackets and a quote", "closed brackets", "objects", "after text"])
def test_text_nested_deeper_than_the_parser_reads_comes_back_as_text(text):
    assert redact(text) == text
    assert redact({"a": [text]}) == {"a": [text]}


def test_text_nested_deeper_than_the_parser_reads_is_given_up_on_at_its_first_bracket(monkeypatch):
    starts = []

    class Counting(json.JSONDecoder):
        def raw_decode(self, text, start=0):
            starts.append(start)
            return super().raw_decode(text, start)

    monkeypatch.setattr("oiv.redact._DECODER", Counting())
    text = 'kept {"token": {"mint": "plain-mint"}} then ' + "[" * 100_000 + '"'
    assert redact(text) == 'kept {"token": "[redacted]"} then ' + "[" * 100_000 + '"'
    assert starts == [5, 44]


def nested(value, levels, wrap):
    for _ in range(levels):
        value = wrap(value)
    return value


def bottom(value):
    """What a structure of single lists and single objects holds at its very end, and how deep that is."""
    depth = 0
    while isinstance(value, (list, dict)):
        (value,) = value.values() if isinstance(value, dict) else value
        depth += 1
    return value, depth


def calm(value):
    """What redact gives, or the word "raised". Left to pytest, a RecursionError over input this deep takes minutes to print."""
    try:
        return redact(value)
    except RecursionError:
        return "raised"


@pytest.mark.parametrize("wrap", [lambda v: [v], lambda v: {"a": v}, lambda v: (v,)], ids=["lists", "objects", "tuples"])
def test_a_structure_nested_thousands_deep_is_masked_below_the_limit(wrap):
    assert bottom(calm(nested("plain-deep", 5_000, wrap))) == (MASK, DEPTH)
    assert bottom(calm(nested("fine", DEPTH, wrap))) == ("fine", DEPTH)


def test_a_structure_that_holds_itself_is_masked_below_the_limit():
    ring = []
    ring.append(ring)
    assert bottom(calm(ring)) == (MASK, DEPTH)


def test_json_text_nested_deeper_than_the_limit_is_masked_below_it():
    shown = redact("was " + "[" * 200 + '"plain-deep"' + "]" * 200 + " then")
    assert shown.startswith("was [[") and shown.endswith("]] then")
    assert bottom(json.loads(shown[len("was "):-len(" then")])) == (MASK, DEPTH - 1)
    text = "[" * (DEPTH - 1) + '"fine"' + "]" * (DEPTH - 1)
    assert redact(text) == text


def test_json_kept_as_a_string_inside_json_counts_as_a_level():
    held = json.dumps({"note": "plain-deep"})
    fits = json.dumps(nested(held, DEPTH - 3, lambda v: [v]))
    assert redact(fits) == fits
    shown = redact(json.dumps(nested(held, DEPTH - 2, lambda v: [v])))
    assert "plain-deep" not in shown and MASK in shown


def test_a_megabyte_of_objects_that_never_close_stays_quick():
    text = '{"a":' * 200_000
    assert len(text) == 1_000_000 and redact(text) == text
    assert quickest(lambda: redact(text)) < 1.0


# a scheme word and its credentials with no header name in front ------------------------------
AFTER_A_BARE_SCHEME = [
    ("sent bearer eyJhbGciOiJIUzI1NiJ9.e30.abc123 and stopped", f"sent {MASK} and stopped"),
    ("BEARER eyJhbGciOiJIUzI1NiJ9.e30.abc123", MASK),
    ("Basic dXNlcjpwYXNzd29yZDEyMw==", MASK),
    ("tried basic dXNlcjpwYXNzd29yZDEyMw== twice", f"tried {MASK} twice"),
    ("bearer\tAbCdEfGhIjKlMnOpQrSt", MASK),
]


@pytest.mark.parametrize("text, shown", AFTER_A_BARE_SCHEME)
def test_credentials_after_a_bare_bearer_or_basic_are_masked_in_any_case(text, shown):
    assert redact(text) == shown
    assert redact(shown) == shown
    assert redact({"headers": [text]}) == {"headers": [shown]}


@pytest.mark.parametrize("text", [
    "basic internationalization efforts", "the bearer instruments market", "Basic Understandability is a goal",
    "a basic 1234 test", "bearer of the 2026 news", "basically abcdefghij0123456789", "rebasic abcdefghij0123456789xyz",
])
def test_a_plain_word_after_basic_or_bearer_is_kept(text):
    assert redact(text) == text


def test_the_module_does_not_claim_to_mask_what_the_mechanisms_read():
    """Mechanisms score the stored text as it is. Masking is for what is shown and what the cache keeps."""
    import oiv.redact
    said = " ".join(oiv.redact.__doc__.split())
    assert "every value read from a data folder" not in said
    assert "shown" in said and "kept in the cache" in said and "Mechanisms score the stored text as it is" in said


@pytest.mark.parametrize("secret", [
    "-----BEGIN PRIVATE KEY-----\nQUJDRA==\nQUJDRA==\n-----END PRIVATE KEY-----", "-----BEGIN OPENSSH PRIVATE KEY-----\nQUJDRA==\nQUJD", "ghp_" + "a1" * 18, "github_pat_" + "a1_" * 20,
    "AKIA" + "A1" * 8, "xoxb-" + "12-ab" * 6, "AIza" + "a1" * 17 + "b", "hf_" + "aB" * 17])
def test_what_a_coding_session_can_print_is_masked(secret):
    assert redact(f"It says {secret}") == "It says [redacted]"


@pytest.mark.parametrize("plain", ["ghp_short", "AKIA is a prefix", "the hf_hub client", "-----BEGIN CERTIFICATE-----\nQUJD\n-----END CERTIFICATE-----"])
def test_names_that_only_look_like_one_stay(plain):
    assert redact(plain) == plain


# a key or a cookie in a header line of plain text -------------------------------------------
@pytest.mark.parametrize("text, shown", [
    ("x-api-key: 1234567890abcdef", f"x-api-key: {MASK}"),
    ("api-key:1234567890abcdef", f"api-key:{MASK}"),
    ("curl -H 'x-api-key: 1234567890abcdef' https://service.example/v1", f"curl -H 'x-api-key: {MASK}' https://service.example/v1"),
    ('curl -H "X-Goog-Api-Key: 1234567890abcdef" https://service.example', f'curl -H "X-Goog-Api-Key: {MASK}" https://service.example'),
    ("headers: { 'x-api-key': '1234567890abcdef', accept: '*/*' }", f"headers: {{ 'x-api-key': '{MASK}', accept: '*/*' }}"),
    ("> Cookie: session=abc123; theme=dark\n> Accept: */*", f"> Cookie: {MASK}\n> Accept: */*"),
    ("< Set-Cookie: id=a3fWa; Path=/; HttpOnly", f"< Set-Cookie: {MASK}"),
    ("curl -H 'Cookie: session=abc123' https://service.example", f"curl -H 'Cookie: {MASK}' https://service.example"),
])
def test_a_key_or_a_cookie_in_a_header_line_is_masked(text, shown):
    assert redact(text) == shown
    assert redact(shown) == shown, "masking twice changes nothing more"


@pytest.mark.parametrize("text", ["api-key: required", "Cookie: a small cake", "cookie: bake for 12 minutes", "send the x-api-key: header", "api-key: <your key here>",
                                  "The cookie: 3 parts flour, 2 parts butter"])
def test_prose_about_keys_and_cookies_stays_whole(text):
    assert redact(text) == text


def test_a_long_line_of_dashes_costs_little():
    began = time.perf_counter()
    redact("a-" * 200_000 + "api-key:" + " " * 200_000 + "cookie:" * 50_000)
    assert time.perf_counter() - began < 2
