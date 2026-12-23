import math
from types import SimpleNamespace

import pytest

from oiv.pipeline import Scored
from oiv.studio import views


def fake_session(activity, failures, started=1000.0, ended=1960.0):
    pad = lambda xs: list(xs) + [0] * (96 - len(xs))
    return SimpleNamespace(activity=pad(activity), failures=pad(failures), started=started, ended=ended)


def test_a_strip_lights_holes_in_proportion_to_activity():
    strip = views.strip(fake_session([0, 0, 2, 2, 10, 10, 1, 0], [0] * 8), [], columns=48, rows=5)
    assert [c["lit"] for c in strip["columns"][:4]] == [0, 1, 5, 1]
    assert len(strip["columns"]) == 48 and strip["rows"] == 5


def test_a_strip_marks_failures_and_where_a_rule_fired():
    session = fake_session([4] * 96, [0, 0, 0, 1] + [0] * 92)
    strip = views.strip(session, [1000.0, 1479.9, 1960.0], columns=48, rows=5)
    assert [i for i, c in enumerate(strip["columns"]) if c["failed"]] == [1]
    assert [i for i, c in enumerate(strip["columns"]) if c["fired"]] == [0, 23, 47]
    assert "fired 3 times" in strip["label"] and "1 with failed prompts" in strip["label"]


def test_a_strip_with_one_mark_says_a_rule_fired_once():
    strip = views.strip(fake_session([4] * 96, [0] * 96), [1479.9], columns=48, rows=5)
    assert strip["label"].endswith("A rule fired once.")


def test_money_is_shown_in_the_unit_it_was_paid_in():
    assert views.money(84800.0, "msat") == "84.8 sats"
    assert views.money(0.001234, "usd") == "$0.0012"
    assert views.money(0.0, None) == ""


def test_weights_are_worded_in_decibans():
    assert views.weight(7.4601) == "+7.5 dB" and views.weight(-4.26) == "-4.3 dB"
    assert views.weight(0.0) == "0 dB" and views.weight(None) == ""


def reading(**changes):
    base = dict(rule="r", mechanism="text-audit", turn_first=39, turn_last=39, count_first=40, count_last=40, ts_first=1.0,
                ts=1.0, times=1, final=False, outcome="match", value=0.5, unit="z", mark=2.772, answers=40, detail={},
                bucket=40, db=9.46, same=(9, 10), other=(0, 49), p_same=0.61, p_other=0.061, note="")
    base.update(changes)
    return Scored(**base)


def test_the_counts_behind_a_weight_are_spelled_out():
    assert views.counts(reading()) == (
        "Matched at this point in 9 of 10 sessions on the reference's own service and in 0 of 49 others.")
    assert views.counts(reading(outcome="differs", same=(1, 10), other=(49, 49))).startswith("Differed at this point in 1 of 10")
    assert views.counts(reading(outcome="not-enough", same=(0, 0), other=(0, 0))) == ""


def test_token_probabilities_become_percent_bars():
    lp = [["Pe", math.log(0.9), [["Pe", math.log(0.9)], ["Apple", math.log(0.08)]]], ["ar", math.log(0.5), []]]
    first, second = views.probability_bars(lp)
    assert first["chosen"] == "Pe" and [(o["token"], round(o["percent"], 1), o["chosen"]) for o in first["options"]] == [
        ("Pe", 90.0, True), ("Apple", 8.0, False)]
    assert [(o["token"], round(o["percent"])) for o in second["options"]] == [("ar", 50)]
    assert views.probability_bars(None) == []


def test_every_saved_field_is_listed_with_its_stored_name():
    record = {"ts": 1800000000.0, "t": "t1", "q": "t1-fruit", "status": 200, "a": "Pear", "fin": "stop", "pt": 12,
              "zz_new": {"x": 1}, "prov": "hub:Alpha"}
    rows = views.fields(record)
    assert [r["key"] for r in rows] == list(record)
    named = {r["key"]: r for r in rows}
    assert named["fin"]["label"] == "Finish reason" and named["fin"]["value"] == "stop"
    assert named["zz_new"]["label"] == "zz_new" and named["zz_new"]["value"] == '{"x": 1}'
    assert "2027" in named["ts"]["value"] and named["ts"]["raw"] == "1800000000.0"


def test_secrets_in_saved_fields_are_masked():
    rows = views.fields({"err": "Authorization: Bearer abc.def-123", "a": "see nsec1" + "q" * 30})
    assert [r["value"] for r in rows] == ["Authorization: [redacted]", "see [redacted]"]


def test_excerpts_are_one_line_and_cut_with_an_ellipsis():
    assert views.excerpt("  Rivers\n carry   silt  ", 40) == "Rivers carry silt"
    assert views.excerpt("x" * 50, 10) == "x" * 9 + "\u2026"
    assert views.excerpt(None, 10) == ""


@pytest.mark.parametrize("seconds, text", [(4.2, "4 s"), (243, "4 min 3 s"), (4320, "1 h 12 min"), (None, "")])
def test_durations_read_in_plain_units(seconds, text):
    assert views.duration(seconds) == text


def test_a_field_saved_under_a_secret_name_is_masked_at_any_depth():
    rows = views.fields({"api_key": "plain-one", "request": {"headers": {"Authorization": "Basic plain-two"}, "note": "fine"}})
    shown = " ".join(r["value"] + " " + r["raw"] for r in rows)
    assert "plain-one" not in shown and "plain-two" not in shown and "fine" in shown


def test_a_namer_masks_by_the_name_a_value_was_stored_under():
    namer = views.Namer(None, presenting=False)
    assert namer.text("plain-three", "password") == "[redacted]"
    assert namer.text({"mnemonic": "plain four", "note": "fine"}) == '{"mnemonic": "[redacted]", "note": "fine"}'
    assert namer.text("plain-three") == "plain-three"


def pieces(text, size=5):
    return [[text[i:i + size], -0.1, [[text[i:i + size], -0.1], ["x", -3.0]]] for i in range(0, len(text), size)]


def shown_turn(answer, presenting=False):
    """A turn's view built from made-up parts, with the answer's tokens cut every five characters."""
    from oiv.naming import Masker
    workspace = SimpleNamespace(titles={"s1": ("Alpha via Hub", "")},
                                masker=lambda: Masker(["Alpha via Hub"], {"s1": ["node-a.example"]}))
    session = SimpleNamespace(id="s1", turns=1)
    turn = SimpleNamespace(index=0, settings={}, ok=True, status=200, question="t1-fruit", test="t1", prompt="Name one fruit.",
                           answer=answer, error=None, reasoning=None)
    record = {"q": "t1-fruit", "a": answer, "lp": pieces(answer)}
    return views.turn_view(SimpleNamespace(session=session), turn, record, None, False, views.Namer(workspace, presenting))


def test_token_probabilities_are_shown_when_nothing_in_them_is_masked():
    view = shown_turn("Apples fall")
    assert [b["chosen"] for b in view["bars"]] == ["Apple", "s\u2423fal", "l"] and view["bars_hidden"] is False


def test_token_probabilities_are_hidden_when_the_tokens_spell_a_secret():
    view = shown_turn("see sk-or-v1-" + "decoy" * 4)
    assert view["bars"] == [] and view["more_bars"] == [] and view["bars_hidden"] is True
    assert view["tokens"] == "7" and "[redacted]" in view["answer"]


def test_token_probabilities_are_hidden_while_presenting_when_the_tokens_spell_a_host():
    assert shown_turn("ask node-a.example for it")["bars_hidden"] is False
    view = shown_turn("ask node-a.example for it", presenting=True)
    assert view["bars"] == [] and view["bars_hidden"] is True and "[hidden]" in view["answer"]


def test_a_model_named_in_the_config_stays_whole_while_presenting():
    from oiv.naming import Masker
    sources = [SimpleNamespace(name="past", model="maker-1"), SimpleNamespace(name="direct", model=None)]
    workspace = SimpleNamespace(config=SimpleNamespace(sources=sources), titles={},
                                masker=lambda: Masker(["Maker via Hub"], {"s": ["maker"]}))
    namer = views.Namer(workspace, presenting=True)
    assert views.asked_model(workspace, SimpleNamespace(source="past", claimed_model="maker-1"), namer) == "maker-1"
    reported = SimpleNamespace(source="direct", claimed_model="hosted/maker/model-y")
    assert views.asked_model(workspace, reported, namer) == "hosted/[hidden]/model-y"
