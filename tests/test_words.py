"""How numbers, times, findings and one saved answer read on a page, odd values among them."""
import math
from datetime import timezone
from types import SimpleNamespace

import pytest

from conftest import DECOY_SECRETS
from oiv import authentication
from oiv.studio import records, words

UTC = timezone.utc
NEW_YEAR = 1_798_761_600.0  # the first minute of 2027 in UTC
NO_MOMENT = [None, "2027-01-01", 1_800_000_000_000.0, math.nan, math.inf, -1e30, [1]]  # what a file can hold where a time is meant


# numbers and money ------------------------------------------------------------------------
@pytest.mark.parametrize("count, said", [(0, "0 prompts"), (1, "1 prompt"), (2, "2 prompts"), (4800, "4,800 prompts")])
def test_a_count_is_written_with_its_word(count, said):
    assert words.plural(count, "prompt") == said


def test_several_things_are_named_as_in_a_sentence():
    assert words.several(["Token count"]) == "Token count" and words.several(["Token count", "Text audit"]) == "Token count and Text audit"
    assert words.several(["One", "Two", "Three"]) == "One, Two and Three" and words.several([]) == ""


def test_money_is_shown_in_the_unit_it_was_paid_in():
    assert words.money(84800.0, "msat") == "84.8 sats"
    assert words.money(0.001234, "usd") == "$0.0012"
    assert words.money(0.0, None) == words.money(None, "usd") == words.money(3.0, None) == ""


@pytest.mark.parametrize("amount, said", [
    (None, "an unknown amount"), (0, "$0"), (12.5, "$12.50"), (1234.5, "$1,234.50"), (0.25, "$0.2500"), (0.001, "$0.0010"),
    (0.00002, "$0.000020"), (0.0000002, "less than $0.000001"),
])
def test_an_amount_has_as_many_digits_as_it_takes_to_say_something(amount, said):
    assert words.dollars(amount) == said


# times --------------------------------------------------------------------------------------
def test_a_moment_reads_in_plain_words():
    assert words.when(NEW_YEAR, UTC) == "1 January 2027, 00:00"
    assert words.minute(NEW_YEAR, UTC) == "1 Jan, 00:00"
    assert (words.day(NEW_YEAR, UTC), words.clock(NEW_YEAR, UTC)) == ("1 January 2027", "00:00")


@pytest.mark.parametrize("value", NO_MOMENT)
def test_a_time_no_calendar_holds_is_left_out_and_never_stops_a_page(value):
    assert (words.when(value), words.minute(value), words.clock(value), words.day(value)) == ("", "", "", "Undated")


@pytest.mark.parametrize("seconds, said", [(4.2, "4.2 s"), (0, "0.0 s"), (42, "42 s"), (243, "4 min 3 s"), (4320, "1 h 12 min"), (None, "")])
def test_durations_read_in_plain_units(seconds, said):
    assert words.duration(seconds) == said


# text from a data folder ----------------------------------------------------------------------
def test_excerpts_are_one_line_and_cut_with_an_ellipsis():
    assert words.excerpt("  Rivers\n carry   silt  ", 40) == "Rivers carry silt"
    assert words.excerpt("x" * 50, 10) == "x" * 9 + "\u2026"
    assert words.excerpt(None, 10) == ""


def test_a_value_is_masked_by_the_name_it_was_stored_under():
    assert words.shown("plain-three", "password") == "[redacted]"
    assert words.shown({"mnemonic": "plain four", "note": "fine"}) == '{"mnemonic": "[redacted]", "note": "fine"}'
    assert words.shown("plain-three") == "plain-three"


@pytest.mark.parametrize("secret", DECOY_SECRETS)
def test_a_name_that_is_a_secret_itself_is_masked_like_a_value(secret):
    assert words.shown({"seen": {secret: 1}}) == '{"seen": {"[redacted]": 1}}'
    assert words.shown("kept", secret) == "kept"


def test_a_model_is_named_without_its_maker_and_without_a_secret():
    assert words.short_model("vendor/model-x") == words.short_model("model-x") == "model-x"
    assert words.short_model(None) == words.short_model("") == ""
    assert words.short_model(f"vendor/{DECOY_SECRETS[2]}") == "[redacted]"


# findings ---------------------------------------------------------------------------------------
def part(method="text-audit", outcome="match", value=1.0, mark=2.772, why="", **detail):
    return {"method": method, "outcome": outcome, "value": value, "mark": mark, "detail": detail, "why": why}


@pytest.mark.parametrize("value, said", [(0, "0.00"), (0.005, "0.0050"), (2.0, "2.00"), (-1.234, "\u22121.23"), (123.456, "123.46")])
def test_a_distance_has_two_digits_or_more_when_it_is_close_to_nothing(value, said):
    assert words.distance(value) == said


def test_a_finding_says_what_was_measured_and_what_is_allowed():
    assert words.finding(part("first-token", "same", 1.0, 2.772)) == "Distance 1.00. Responses of the real model stay under 2.77."
    count = lambda differing, compared, mark=0, **more: words.finding(part("token-count", "other", differing, mark, compared=compared, **more))
    assert count(0, 5) == "The count matches on all 5 prompts." and count(0, 1) == "The count matches on 1 prompt."
    assert count(2, 5, examples={"t1-fruit": [12, 13]}) == (
        "The count differs on 2 of 5 prompts, for example 13 where the real model counts 12.")
    assert count(1, 5, mark=2) == "The count differs on 1 of 5 prompts. OIV allows up to 2."


def test_a_finding_of_the_scale_says_how_many_answers_it_took_and_where_the_pointer_stood():
    scale = lambda outcome, value, answers, why="": words.finding({**part("text-audit", outcome, value, 20.0), "unit": "points", "answers": answers, "why": why})
    assert scale("match", 20.13, 67) == "Enough after 67 responses, at +20.1 points."
    assert scale("differs", -24.24, 5) == "Enough after 5 responses, at \u221224.2 points."
    assert scale("not-enough", 6.18, 50, "The responses ran out before the evidence was enough.") == (
        "The responses ran out before the evidence was enough. The pointer stood at +6.2 points after 50 responses.")
    assert scale("not-enough", 0.0, 1, "It ran out.") == "It ran out. The pointer stood at 0.0 points after 1 response."


@pytest.mark.parametrize("value, said", [(20.0, "+20.0"), (-20.04, "\u221220.0"), (0.0, "0.0"), (-0.01, "0.0"), (3.25, "+3.2"), (-7.96, "\u22128.0")])
def test_points_carry_their_sign(value, said):
    assert words.points(value) == said


def report(outcome, *parts, labels=("Maker\u2019s service",)):
    return {"outcome": outcome, "reference": [{"id": f"r{place}", "label": label} for place, label in enumerate(labels)],
            "mechanisms": [{**part(method, found), "reference": reference} for method, found, reference in parts]}


def test_a_conclusion_says_what_was_seen_and_accuses_nobody():
    assert words.conclusion(report("match", ("text-audit", "match", "r0"))) == "OIV found no difference from Maker\u2019s service."
    differs = words.conclusion(report("differs", ("text-audit", "differs", "r0")))
    assert differs.startswith("OIV found a difference from Maker\u2019s service. It cannot say why. The host may run another version")
    for word in ("cheat", "fraud", "fake", "lie", "verified", "weights"):
        assert word not in differs.lower(), word


def test_a_conclusion_names_the_reference_the_outcome_comes_from_and_never_one_a_note_was_held_against():
    two = ("Maker\u2019s service", "My own run")
    said = words.conclusion(report("match", ("text-audit", "differs", "r0"), ("token-count", "same", "r0"), ("text-audit", "match", "r1"), labels=two))
    assert said == "OIV found no difference from My own run."


def test_a_conclusion_says_why_nothing_could_be_told():
    ran_out = report("unclear", ("text-audit", "not-enough", "r0"), ("token-count", "same", "r0"))
    assert words.conclusion(ran_out) == "The responses ran out before the evidence was enough."
    notes = report("unclear", ("token-count", "other", "r0"), ("first-token", "same", "r0"))
    assert words.conclusion(notes) == "Nothing you chose reads the responses themselves. What a host says about itself decides nothing."
    assert words.conclusion(report("unclear", ("text-audit", "cannot", "r0"))) == "OIV had too little to compare."


def test_a_report_that_names_no_mechanism_does_not_speak_of_what_was_chosen():
    assert words.conclusion(report("unclear")) == "OIV had too little to compare."
    assert words.conclusion(report("unclear", ("token-count", "same", "r0"))).startswith("Nothing you chose reads the responses themselves.")


def test_a_text_audit_from_before_the_scale_keeps_its_own_words():
    """An older report gives a distance where a newer one gives points, and the two are not to be mixed up."""
    older = {**part("text-audit", "differs", 11.304, 2.772), "unit": "z", "answers": 40}
    assert words.finding(older) == "Distance 11.30. Responses of the real model stay under 2.77."
    assert words.finding({**older, "unit": None}) == words.finding({key: value for key, value in older.items() if key != "unit"}) == words.finding(older)


@pytest.mark.parametrize("passed, said", [
    ({}, ""), ({"after the stop": 380}, ""), ({"failed": 2}, "2 that failed"), ({"failed": 1, "asked with other settings": 1200, "after the stop": 3}, "1 that failed and 1,200 sent with other settings"),
    ({"a question the reference does not hold": 4, "enough of this question": 2, "something new": 5},
     "4 to prompts OIV has nothing to compare with, 2 to prompts that already had their share and 5 for another reason"),
])
def test_what_a_reading_passed_over_is_said_by_its_reason(passed, said):
    assert words.passed_over(passed) == said


@pytest.mark.parametrize("line, said", [(20.0, "1 time in 100"), (10, "1 time in 10"), (30.0, "1 time in 1,000"), (40, "1 time in 10,000"), (25.0, "1 time in 316")])
def test_a_line_says_how_often_an_honest_host_ends_beyond_it(line, said):
    assert words.chance(line) == said


@pytest.mark.parametrize("outcome, read, total, said", [
    ("match", 67, 440, "Enough after 67 of 440 responses."), ("differs", 9, 2400, "Enough after 9 of 2,400 responses."),
    ("differs", 1, 1, "Enough after 1 of 1 response."), ("unclear", 50, 50, "Read all 50 responses."), ("unclear", 1, 1, "Read 1 response."),
    ("unclear", 30, 50, "Read 30 of 50 responses."), ("unclear", 0, 50, ""), ("match", None, 5, ""), ("match", 9, 5, ""),
])
def test_a_report_says_how_many_answers_it_took(outcome, read, total, said):
    assert words.took({**report(outcome, ("text-audit", outcome if outcome != "unclear" else "not-enough", "r0")), "answers": read, "total": total}) == said


def test_a_proof_is_no_count_of_answers():
    assert words.took({**report("match", ("proof", "match", None)), "answers": 1, "total": 1}) == ""


def test_every_finding_has_a_word():
    assert [words.OUTCOMES[found] for found in ("match", "differs", "unclear", "same", "other")] == [
        "Matches", "Differs", "Can\u2019t tell", "Same", "Not the same"]


@pytest.mark.parametrize("outcome", ["cannot", "not-enough"])
def test_a_finding_that_measured_nothing_says_what_is_missing(outcome):
    nothing = part(outcome=outcome, value=None, mark=None, why="It needs at least two responses to the same prompt.")
    assert words.finding(nothing) == "It needs at least two responses to the same prompt."


# one saved answer ---------------------------------------------------------------------------------
def test_token_probabilities_become_percent_bars():
    lp = [["Pe", math.log(0.9), [["Pe", math.log(0.9)], ["Apple", math.log(0.08)]]], ["ar", math.log(0.5), []]]
    first, second = records.probability_bars(lp)
    assert first["chosen"] == "Pe" and [(o["token"], round(o["percent"], 1), o["chosen"]) for o in first["options"]] == [
        ("Pe", 90.0, True), ("Apple", 8.0, False)]
    assert [(o["token"], round(o["percent"])) for o in second["options"]] == [("ar", 50)]
    assert records.probability_bars(None) == records.probability_bars("none") == records.probability_bars([None, [], [3, 4]]) == []


def test_a_probability_above_one_fills_its_bar_and_no_more():
    (bar,) = records.probability_bars([["Pe", 1e300, [["Pe", 1e300], ["Apple", -1e300]]]])
    assert [o["percent"] for o in bar["options"]] == [100.0, 0.0]


def test_every_saved_field_is_listed_under_its_name():
    record = {"ts": 1800000000.0, "t": "t1", "q": "t1-fruit", "status": 200, "a": "Pear", "fin": "stop", "pt": 12,
              "zz_new": {"x": 1}, "prov": "hub:Alpha", "fp": None}
    rows = records.fields(record)
    assert [r["key"] for r in rows] == list(record)
    named = {r["key"]: r for r in rows}
    assert named["fin"]["label"] == "Finish reason" and named["fin"]["value"] == "stop" and named["fp"]["value"] == "Not recorded"
    assert named["zz_new"]["label"] == "zz_new" and named["zz_new"]["value"] == '{"x": 1}'
    assert "2027" in named["ts"]["value"]


@pytest.mark.parametrize("stored, said", [(1_800_000_000_000.0, "1800000000000.0"), (10**400, str(10**400)), (math.nan, "NaN"), (True, "true")],
                         ids=["milliseconds", "a number too large for any clock", "no number", "true"])
def test_a_time_that_is_none_is_shown_as_it_was_stored(stored, said):
    assert [row["value"] for row in records.fields({"ts": stored})] == [said]


def test_secrets_in_saved_fields_are_masked():
    rows = records.fields({"err": "Authorization: Bearer abc.def-123", "a": "see nsec1" + "q" * 30})
    assert [r["value"] for r in rows] == ["Authorization: [redacted]", "see [redacted]"]


def test_a_field_saved_under_a_secret_name_is_masked_at_any_depth():
    rows = records.fields({"api_key": "plain-one", "request": {"headers": {"Authorization": "Basic plain-two"}, "note": "fine"}})
    said = " ".join(r["value"] for r in rows)
    assert "plain-one" not in said and "plain-two" not in said and "fine" in said


@pytest.mark.parametrize("secret", DECOY_SECRETS)
def test_the_name_of_a_field_is_masked_like_its_value(secret):
    (row,) = records.fields({secret: 1})
    assert (row["key"], row["label"]) == ("[redacted]", "[redacted]") and records._table({secret: "kept"}) == [("[redacted]", "kept")]


def test_a_proxy_row_shows_its_columns_and_masks_by_name():
    assert records._table({"attempt_id": "att-1", "base_url": "https://node-b.example", "token": "plain-token", "ended_at": None}) == [
        ("attempt_id", "att-1"), ("base_url", "https://node-b.example"), ("token", "[redacted]")]
    assert records._table(None) == []


def pieces(text, size=5):
    return [[text[i:i + size], -0.1, [[text[i:i + size], -0.1], ["x", -3.0]]] for i in range(0, len(text), size)]


def shown_turn(answer="Pear", settings=None, **changes):
    """What the page of one answer shows, with the answer's tokens cut every five characters."""
    turn = SimpleNamespace(**{**dict(index=0, settings=settings or {}, ok=True, status=200, question="t1-fruit", test="t1",
                                     prompt="Name one fruit.", answer=answer, error=None, reasoning=None), **changes})
    return records.turn_view(turn, {"q": "t1-fruit", "a": answer, "lp": pieces(answer)}, None, False)


def test_token_probabilities_are_shown_when_nothing_in_them_is_masked():
    view = shown_turn("Apples fall")
    assert [b["chosen"] for b in view["bars"]] == ["Apple", "s\u2423fal", "l"] and view["bars_hidden"] is False


def test_token_probabilities_are_hidden_when_the_tokens_spell_a_secret():
    view = shown_turn("see sk-or-v1-" + "decoy" * 4)
    assert view["bars"] == [] and view["more_bars"] == [] and view["bars_hidden"] is True
    assert view["tokens"] == "7" and "[redacted]" in view["answer"]


def test_the_settings_a_question_was_sent_with_are_worded():
    assert shown_turn(settings={"temperature": 1.0, "max_tokens": 16})["settings"] == "temperature 1.0, max tokens 16"


def test_secrets_in_the_settings_of_a_question_are_masked():
    said = shown_turn(settings={"note": DECOY_SECRETS[2], "api_key": "plain-one", DECOY_SECRETS[0]: 1, "stop": ["a", "b"]})["settings"]
    assert said == 'note [redacted], api key [redacted], [redacted] 1, stop ["a", "b"]'


def test_a_file_in_the_readers_own_folder_is_named_the_short_way(monkeypatch):
    monkeypatch.setenv("HOME", "/people/ada")
    assert words.short_path("/people/ada/.config/x.json") == "~/.config/x.json"
    assert words.short_path("/people/adam/x.json") == "/people/adam/x.json" and words.short_path("/etc/x") == "/etc/x"


# an authentication ----------------------------------------------------------------------
def step(did, **more):
    return {"did": did, "at": 1_800_000_000.0, **more}


def test_the_record_of_an_authentication_reads_as_sentences():
    record = [step("sent", count=20, of=1709, how="at random"),
              step("ran", mechanisms=["Token count"], read=20, of=20, before=0.0, after=None, outcome="unclear"),
              step("ran", mechanisms=["Text audit", "First-token probabilities"], read=20, of=20, before=0.0, after=5.04, outcome="unclear"),
              step("asked", count=54), step("sent", count=54, of=1689, how="by hand"),
              step("ran", mechanisms=["Text audit"], read=61, of=74, before=5.04, after=20.3, outcome="match"),
              step("ended", outcome="match")]
    assert [line["text"] for line in words.history(record)] == [
        "The buyer sent 20 of 1,709 responses, picked at random.",
        "The authenticator ran Token count on 20 responses. It moves no pointer.",
        "The authenticator ran Text audit and First-token probabilities on 20 responses. The pointer moved from 0.0 to +5.0 points.",
        "The authenticator asked for 54 more responses.",
        "The buyer sent 54 more, picked by hand.",
        "The authenticator ran Text audit on 61 of 74 responses. The pointer moved from +5.0 to +20.3 points.",
        "The authenticator sent the result Matches."]
    assert [line["did"] for line in words.history(record)][:2] == ["sent", "ran"] and all(line["at"] for line in words.history(record))
    assert words.history(record, "dB")[2]["text"].endswith("The pointer moved from 0.0 to +5.0 dB.")


def test_a_result_that_was_held_back_says_so():
    ran = step("ran", mechanisms=["Text audit"], read=9, of=20, before=0.0, after=-20.4, outcome="differs")
    sent = step("sent", count=20, of=20, how="at random")
    assert words.history([sent, ran, step("ended", outcome="unclear")])[-1]["text"] == "The evidence said Differs. The authenticator held it back and sent Can’t tell."
    assert words.history([sent, step("ended", outcome="unclear")])[-1]["text"] == "The authenticator sent the result Can’t tell."


def sent_in(outcome, *parts, **more):
    """A report that came from an authentication, as its file holds it."""
    return {**report(outcome, *parts), "authentication": {"id": "20270115-080000-abc123", "record": [], "held_back": None, **more}}


@pytest.mark.parametrize("found, said", [("match", "Matches"), ("differs", "Differs")])
def test_a_conclusion_says_who_held_a_result_back(found, said):
    held = sent_in("unclear", ("text-audit", found, "r0"), held_back=found)
    assert words.conclusion(held) == f"The evidence said {said}. The authenticator held it back."
    assert words.conclusion(held, "Somebody") == f"The evidence said {said}. Somebody held it back.", "a page that may not name the authenticator"


def test_only_a_result_can_have_been_held_back():
    ran_out = ("text-audit", "not-enough", "r0")
    for odd in (None, "unclear", "splendid", "", 7, True, [], ["match"], {}, {"match": 1}):
        assert "held it back" not in words.conclusion(sent_in("unclear", ran_out, held_back=odd)), odd
    for outcome in ("match", "differs"):
        found = ("text-audit", outcome, "r0")
        assert words.conclusion(sent_in(outcome, found, held_back="match")) == words.conclusion(report(outcome, found)), "this one went out as it was"


def test_an_authentication_without_a_run_says_who_sent_it():
    assert words.conclusion(sent_in("unclear")) == "The authenticator sent this result before OIV compared anything."
    assert words.conclusion(sent_in("unclear"), "Somebody") == "Somebody sent this result before OIV compared anything."


def test_a_conclusion_of_an_authentication_says_nothing_about_what_you_chose_or_what_ran_out():
    """Somebody else chose the mechanisms, and more responses can have come in after the last run."""
    assert words.conclusion(sent_in("unclear", ("token-count", "same", "r0"))) == (
        "Nothing that ran reads the responses themselves. What a host says about itself decides nothing.")
    assert words.conclusion(sent_in("unclear", ("text-audit", "not-enough", "r0"))) == words.NOT_ENOUGH == "The evidence was not enough for a result."
    assert words.conclusion(sent_in("unclear", ("text-audit", "cannot", "r0"))) == "OIV had too little to compare."


@pytest.mark.parametrize("odd", [None, "", "text", 7, True, [], ["match"], {}])
def test_an_odd_authentication_leaves_a_conclusion_as_it_was(odd):
    ran_out = report("unclear", ("text-audit", "not-enough", "r0"))
    assert words.conclusion({**ran_out, "authentication": odd}) == words.conclusion(ran_out)


def test_a_result_says_how_seldom_it_comes_by_chance_only_where_that_is_known():
    assert words.reach("differs", 20.0, 0.3) == "A host that serves the same model gets this result at most 1 time in 100."
    assert words.reach("differs", None, 0.3) == "" == words.reach("unclear", None, 0.3)
    assert words.reach("match", None, 0.3) == words.reach("match", 20.0, 0.3) != ""


def test_a_pick_by_hand_says_what_it_can_do():
    assert words.by_hand() == "The buyer picked these responses by hand. A pick by hand can make an honest host look different."
    assert words.by_hand(some=True).startswith("The buyer picked some of these responses by hand. A pick by hand can")
    assert words.by_hand(who="Somebody").startswith("Somebody picked these responses by hand.")


def test_every_kind_of_response_has_a_name():
    assert set(words.KINDS) == {*authentication.WAYS, authentication.TEXT, authentication.CODE, authentication.TOOLS, authentication.OTHER}
