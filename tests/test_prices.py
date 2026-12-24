"""The router's public price list, and which hosts on it could have charged what a session paid."""
from datetime import datetime, timezone

import pytest

from oiv.prices import Charged, address, listings, who_charged


def endpoint(tag="alpha", host="Alpha", prompt="0.0000002", completion="0.0000008", cached="0.00000002", pricing=None, **changes):
    """One entry of the list, in the shape the router gives it. Prices are text, in dollars for one token."""
    entry = {
        "name": f"{host} | vendor/model-x", "model_id": "vendor/model-x", "provider_name": host, "tag": tag, "context_length": 128000,
        "quantization": "unknown", "status": 0, "supported_parameters": ["max_tokens", "temperature"],
        "pricing": {"prompt": prompt, "completion": completion, "input_cache_read": cached, "discount": 0, **(pricing or {})},
    }
    entry.update(changes)
    return entry


def document(*endpoints):
    return {"data": {"id": "vendor/model-x", "name": "Model X", "endpoints": list(endpoints)}}


def step(cost, input=1000, output=50, reasoning=0, cache_read=0, cache_write=0, ts=None):
    return Charged(input, output, reasoning, cache_read, cache_write, cost, ts)


def who(steps, *endpoints):
    return who_charged(steps, listings(document(*endpoints)))


def moment(day, hour, minute=0, second=0):
    """Seconds since 1970 for a time of one week in UTC. Day 0 is a Monday."""
    return datetime(2027, 1, 4 + day, hour, minute, second, tzinfo=timezone.utc).timestamp()


# the list ---------------------------------------------------------------------------------
def test_the_address_names_the_model_and_keeps_its_suffix():
    assert address("vendor/model-x") == "https://openrouter.ai/api/v1/models/vendor/model-x/endpoints"
    assert address("vendor/model-x:free").endswith("/models/vendor/model-x:free/endpoints")
    assert address("~vendor/model-latest").endswith("/models/~vendor/model-latest/endpoints")


def test_a_model_name_cannot_change_the_rest_of_the_address():
    assert address("vendor/model x?key=1#top").endswith("/models/vendor/model%20x%3Fkey%3D1%23top/endpoints")
    assert address("vendor/pêche\n").endswith("/models/vendor/p%C3%AAche%0A/endpoints")
    assert address("vendor/\ud83c").isascii()  # half of a two-part character


def test_a_listing_says_what_a_host_charges_and_offers():
    listed, = listings(document(endpoint(
        "alpha/fp8", "Alpha", quantization="fp8", context_length=64000, supported_parameters=["logprobs", "top_logprobs"],
        pricing={"input_cache_write": "0.00000025"})))
    assert (listed.tag, listed.host, listed.quantization, listed.context) == ("alpha/fp8", "Alpha", "fp8", 64000)
    assert (listed.prompt, listed.completion, listed.cache_read, listed.cache_write) == (2e-7, 8e-7, 2e-8, 2.5e-7)
    assert listed.probabilities is True and listed.up is True


def test_probabilities_need_the_list_of_other_tokens_too():
    assert [listed.probabilities for listed in listings(document(
        endpoint(supported_parameters=["logprobs"]), endpoint(supported_parameters=[]), endpoint(supported_parameters=None)))] == [False] * 3


def test_a_host_the_router_has_marked_down_is_listed_as_down():
    assert [listed.up for listed in listings(document(endpoint(status=0), endpoint(status=-5), endpoint(status=None)))] == [True, False, True]


def test_an_entry_that_cannot_be_read_is_passed_over():
    odd = [endpoint(tag=None), endpoint(tag=""), endpoint(prompt=None), endpoint(prompt="free"), endpoint(completion="-1"),
           endpoint(prompt="nan"), endpoint(completion=True), endpoint(pricing={"prompt": ["0.1"]}), {"tag": "beta"}, "beta", None]
    odd.append({**endpoint(), "pricing": None})
    assert [listed.tag for listed in listings(document(*odd, endpoint("gamma")))] == ["gamma"]


def test_what_is_left_out_of_an_entry_is_not_made_up():
    bare = {"tag": "alpha", "pricing": {"prompt": "0.0000002", "completion": "0.0000008"}}
    listed, = listings(document(bare))
    assert (listed.host, listed.cache_read, listed.cache_write, listed.quantization, listed.context) == ("alpha", None, None, "", None)


@pytest.mark.parametrize("odd", [None, [], "text", {}, {"data": None}, {"data": []}, {"data": {"endpoints": None}}, {"data": {"endpoints": {}}},
                                 {"error": {"message": "Not Found", "code": 404}}])
def test_a_document_that_holds_no_list_gives_no_listings(odd):
    assert listings(odd) == []


# the match --------------------------------------------------------------------------------
def test_the_price_names_the_host_that_charged():
    charge = who([step(1000 * 2e-7 + 50 * 8e-7), step(20 * 2e-7 + 7 * 8e-7, input=20, output=7)],
                 endpoint("alpha", "Alpha"), endpoint("beta", "Beta", prompt="0.0000003"))
    assert (charge.tags, charge.steps, charge.fitted, charge.host) == (("alpha",), 2, 2, "Alpha")


def test_the_listed_price_already_has_the_discount_taken_off():
    """The router lists the price it bills. Its `discount` says how much lower that is than the host's own price."""
    reduced = endpoint(prompt="0.00000018", completion="0.00000072", pricing={"discount": 0.1})
    assert listings(document(reduced))[0].prompt == 1.8e-7
    assert who([step(1000 * 1.8e-7 + 50 * 7.2e-7)], reduced).tags == ("alpha",)
    assert who([step((1000 * 1.8e-7 + 50 * 7.2e-7) * 0.9)], reduced).tags == ()


def test_reasoning_is_charged_like_the_answer():
    assert who([step(1000 * 2e-7 + (50 + 200) * 8e-7, reasoning=200)], endpoint()).host == "Alpha"


def test_cached_tokens_have_a_price_of_their_own():
    paid = step(100 * 2e-7 + 900 * 2e-8 + 50 * 8e-7, input=100, cache_read=900)
    charge = who([paid], endpoint("alpha", "Alpha"), endpoint("beta", "Beta", cached="0.00000004"))
    assert (charge.tags, charge.host) == (("alpha",), "Alpha")


def test_cached_tokens_can_be_free():
    assert who([step(100 * 2e-7 + 50 * 8e-7, input=100, cache_read=900)], endpoint(cached="0")).host == "Alpha"


def test_a_host_that_lists_no_price_for_cached_tokens_charges_them_like_the_others():
    paid = step(1000 * 2e-7 + 50 * 8e-7, input=100, cache_read=700, cache_write=200)
    assert who([paid], endpoint(cached=None)).host == "Alpha"


def test_writing_to_the_cache_has_a_price_of_its_own():
    paid = step(100 * 2e-7 + 900 * 2.5e-7 + 50 * 8e-7, input=100, cache_write=900)
    assert who([paid], endpoint(pricing={"input_cache_write": "0.00000025"})).host == "Alpha"
    assert who([paid], endpoint()).tags == ()


def test_two_hosts_with_the_same_price_are_both_listed_and_neither_is_named():
    charge = who([step(1000 * 2e-7 + 50 * 8e-7)], endpoint("alpha", "Alpha"), endpoint("beta/fp8", "Beta"))
    assert (charge.tags, charge.hosts, charge.host) == (("alpha", "beta/fp8"), ("Alpha", "Beta"), None)


def test_two_entries_of_one_host_with_the_same_price_name_that_host():
    charge = who([step(1000 * 2e-7 + 50 * 8e-7)], endpoint("alpha/east", "Alpha"), endpoint("alpha/west", "Alpha"),
                 endpoint("alpha/fast", "Alpha", prompt="0.0000006"))
    assert (charge.tags, charge.hosts, charge.host) == (("alpha/east", "alpha/west"), ("Alpha",), "Alpha")


def test_a_step_that_read_the_cache_can_tell_two_hosts_apart():
    fresh, again = step(1000 * 2e-7 + 50 * 8e-7), step(100 * 2e-7 + 900 * 2e-8 + 50 * 8e-7, input=100, cache_read=900)
    listed = endpoint("alpha", "Alpha"), endpoint("beta", "Beta", cached="0.00000004")
    assert who([fresh], *listed).tags == ("alpha", "beta")
    assert who([fresh, again], *listed).tags == ("alpha",)


def test_no_host_fits():
    charge = who([step(0.5), step(0.6)], endpoint("alpha", "Alpha"), endpoint("beta", "Beta", prompt="0.0000003"))
    assert (charge.tags, charge.hosts, charge.host, charge.steps, charge.fitted) == ((), (), None, 2, 0)


def test_two_hosts_that_took_turns_are_told_step_by_step():
    """No one price fits all of it. Asked about one step at a time, the same function names the host of each."""
    alpha, beta = step(1000 * 2e-7 + 50 * 8e-7), step(1000 * 3e-7 + 50 * 8e-7)
    listed = endpoint("alpha", "Alpha"), endpoint("beta", "Beta", prompt="0.0000003")
    charge = who([alpha, beta, alpha], *listed)
    assert (charge.tags, charge.steps, charge.fitted) == ((), 3, 2)
    assert [who([one], *listed).host for one in (alpha, beta, alpha)] == ["Alpha", "Beta", "Alpha"]


def test_steps_that_say_nothing_are_not_counted():
    silent = [step(0.0), step(0.004, input=0, output=0), step(0.0, input=0, output=0)]
    paid = step(1000 * 2e-7 + 50 * 8e-7)
    assert (who([*silent, paid], endpoint()).steps, who([*silent, paid], endpoint()).host) == (1, "Alpha")
    nothing = who(silent, endpoint())
    assert (nothing.tags, nothing.host, nothing.steps, nothing.fitted) == ((), None, 0, 0)


def test_a_free_host_is_not_named_for_a_step_that_cost_nothing():
    assert who([step(0.0)], endpoint("alpha:free", prompt="0", completion="0", cached="0")).tags == ()


def test_no_steps_and_no_listings_name_nobody():
    assert who([], endpoint()).tags == ()
    empty = who([step(0.004)])
    assert (empty.tags, empty.steps, empty.fitted) == ((), 1, 0)


@pytest.mark.parametrize("off, fits", [(0.0, True), (5e-7, True), (-5e-7, True), (3e-6, False), (-3e-6, False)])
def test_a_charge_fits_to_one_part_in_a_million(off, fits):
    paid = 1000 * 2e-7 + 50 * 8e-7
    assert bool(who([step(paid * (1 + off))], endpoint()).tags) is fits


def test_a_very_small_charge_is_held_to_the_same_measure():
    assert who([step(2e-7, input=1, output=0)], endpoint()).host == "Alpha"
    assert who([step(2.00001e-7, input=1, output=0)], endpoint()).tags == ()


# prices that hold for some requests only --------------------------------------------------
PEAK = {"utc_start": 800, "utc_end": 1430, "prompt": "0.0000004", "completion": "0.0000016", "input_cache_read": "0.00000004"}
LOW, HIGH = 1000 * 2e-7 + 50 * 8e-7, 1000 * 4e-7 + 50 * 1.6e-6


@pytest.mark.parametrize("hour, minute, cost, other", [(7, 50, LOW, HIGH), (8, 10, HIGH, LOW), (14, 20, HIGH, LOW), (14, 40, LOW, HIGH)])
def test_a_price_can_depend_on_the_hour(hour, minute, cost, other):
    peak = endpoint(pricing={"overrides": [PEAK]})
    assert who([step(cost, ts=moment(0, hour, minute))], peak).host == "Alpha"
    assert who([step(other, ts=moment(0, hour, minute))], peak).tags == ()


@pytest.mark.parametrize("start, end, inside, outside", [(2200, 600, (23, 5), (12, 21)), (1400, 0, (14, 23), (0, 13))])
def test_the_hours_can_run_past_midnight(start, end, inside, outside):
    night = endpoint(pricing={"overrides": [{**PEAK, "utc_start": start, "utc_end": end}]})
    for hour in inside:
        assert who([step(HIGH, ts=moment(0, hour, 30))], night).host == "Alpha"
    for hour in outside:
        assert who([step(LOW, ts=moment(0, hour, 30))], night).host == "Alpha"


def test_a_step_on_the_edge_of_an_hour_fits_either_price():
    """The router's clock decides, and the time saved with a step can be a little off it."""
    peak = endpoint(pricing={"overrides": [PEAK]})
    for cost in (LOW, HIGH):
        assert who([step(cost, ts=moment(0, 7, 59, 30))], peak).host == "Alpha"
        assert who([step(cost, ts=moment(0, 8, 0, 30))], peak).host == "Alpha"


def test_a_step_without_a_time_fits_the_price_of_any_hour():
    peak = endpoint(pricing={"overrides": [PEAK]})
    assert who([step(LOW), step(HIGH)], peak).fitted == 2
    assert who([step(LOW + HIGH)], peak).fitted == 0


def test_a_price_can_depend_on_the_day():
    weekend = endpoint(pricing={"overrides": [{"utc_days": ["saturday", "sunday"], "prompt": "0.0000001", "completion": "0.0000004"}]})
    less = LOW / 2
    assert who([step(less, ts=moment(5, 12)), step(less, ts=moment(6, 12)), step(LOW, ts=moment(4, 12))], weekend).host == "Alpha"
    assert who([step(less, ts=moment(2, 12))], weekend).tags == ()
    assert who([step(less)], weekend).host == "Alpha"


def test_a_price_can_depend_on_the_length_of_the_prompt():
    tiers = endpoint(pricing={"overrides": [
        {"min_prompt_tokens": 256000, "prompt": "0.0000008", "completion": "0.0000032", "input_cache_read": "0.00000008"},
        {"min_prompt_tokens": 32000, "prompt": "0.0000004", "completion": "0.0000016", "input_cache_read": "0.00000004"}]})
    short = step(32000 * 2e-7, input=32000, output=0)
    longer = step(1000 * 4e-7 + 31001 * 4e-8, input=1000, cache_read=31001, output=0)
    longest = step(300000 * 8e-7, input=300000, output=0)
    assert who([short, longer, longest], tiers).host == "Alpha"
    assert who([step(32001 * 2e-7, input=32001, output=0)], tiers).tags == ()


def test_a_price_for_long_prompts_goes_over_the_price_of_the_hour():
    both = endpoint(pricing={"overrides": [{"min_prompt_tokens": 32000, "prompt": "0.0000009"}, PEAK]})
    paid = step(40000 * 9e-7 + 50 * 1.6e-6, input=40000, ts=moment(1, 12))
    assert who([paid], both).host == "Alpha"


@pytest.mark.parametrize("odd", [None, {}, "text", [None, "text", 5], [{"utc_start": "noon", "prompt": "0.1"}], [{"utc_days": 5, "prompt": "0.1"}],
                                 [{"min_prompt_tokens": "many", "prompt": "0.1"}], [{"utc_start": 0, "utc_end": 1400}], [{"prompt": "dear"}]])
def test_a_condition_that_cannot_be_read_leaves_the_price_as_it_is(odd):
    assert who([step(LOW, ts=moment(0, 12))], endpoint(pricing={"overrides": odd})).host == "Alpha"


def test_a_listing_says_what_it_charges_at_a_moment():
    listed, = listings(document(endpoint(pricing={"overrides": [PEAK]})))
    assert (listed.at(moment(0, 12)).prompt, listed.at(moment(0, 20)).prompt, listed.prompt) == (4e-7, 2e-7, 2e-7)
