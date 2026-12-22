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
    lp = [["Ot", math.log(0.9), [["Ot", math.log(0.9)], ["Cat", math.log(0.08)]]], ["ter", math.log(0.5), []]]
    first, second = views.probability_bars(lp)
    assert first["chosen"] == "Ot" and [(o["token"], round(o["percent"], 1), o["chosen"]) for o in first["options"]] == [
        ("Ot", 90.0, True), ("Cat", 8.0, False)]
    assert [(o["token"], round(o["percent"])) for o in second["options"]] == [("ter", 50)]
    assert views.probability_bars(None) == []


def test_every_saved_field_is_listed_with_its_stored_name():
    record = {"ts": 1800000000.0, "t": "t1", "q": "t1-animal", "status": 200, "a": "Otter", "fin": "stop", "pt": 12,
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
