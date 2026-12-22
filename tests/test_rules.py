import dataclasses

import pytest

from helpers import Maker, make_reference, turns
from oiv.mechanisms.base import Reading
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.references.model import Answer
from oiv.rules.engine import replay
from oiv.rules.model import load_rules, parse_rules


def test_default_rules_are_token_counts_probabilities_and_the_text_audit():
    rules = load_rules()
    assert [(r.mechanism, r.every, r.window) for r in rules.rules] == [
        ("token-count", 1, None), ("first-token", 10, None), ("text-audit", 200, None)]
    assert rules.rules[1].when.probabilities is True
    assert (rules.label_at, rules.cap) == (3.0, 20.0) and len(rules.digest) == 12 and "[[rule]]" in rules.text


CUSTOM = """
[result]
label_at = 5

[[rule]]
name = "short prompts"
mechanism = "token-count"
window = "this-prompt"
[rule.when]
tests = ["t1"]
prompt_tokens = { max = 40 }

[[rule]]
name = "long tasks"
mechanism = "text-audit"
every = 50
window = 400
[rule.when]
answer_tokens = { min = 20 }
session_turns = { min = 100 }
session_tokens = { min = 5000, max = 90000 }
probabilities = false
"""


def test_a_rules_file_is_read_with_its_conditions():
    rules = parse_rules(CUSTOM)
    short, long = rules.rules
    assert (short.name, short.every, short.window, short.when.tests) == ("short prompts", 1, 1, ("t1",))
    assert (short.when.prompt_tokens.min, short.when.prompt_tokens.max) == (None, 40)
    assert (long.every, long.window, long.when.answer_tokens.min, long.when.session_turns.min) == (50, 400, 20, 100)
    assert (long.when.session_tokens.min, long.when.session_tokens.max, long.when.probabilities) == (5000, 90000, False)
    assert rules.label_at == 5.0 and rules.cap == 20.0


@pytest.mark.parametrize("text, reason", [
    ('[[rule]]\nname = "x"\nmechanism = "magic"\n', "mechanism"),
    ('[[rule]]\nname = "x"\nmechanism = "text-audit"\nevery = 0\n', "every"),
    ('[[rule]]\nname = "x"\nmechanism = "text-audit"\nwindow = "sometimes"\n', "window"),
    ('[[rule]]\nname = "x"\nmechanism = "text-audit"\n[rule.when]\nmoon = "full"\n', "moon"),
    ('[[rule]]\nmechanism = "text-audit"\n', "name"),
    ('[[rule]]\nname = "x"\nmechanism = "text-audit"\n[[rule]]\nname = "x"\nmechanism = "token-count"\n', "twice"),
    ('[[rule]]\nname = "x"\nmechanism = "text-audit"\nevry = 3\n', "evry"),
])
def test_a_bad_rules_file_is_refused_with_the_reason(text, reason):
    with pytest.raises(ValueError, match=reason):
        parse_rules(text)


class Counting:
    """A stand-in mechanism whose reading is the position of the latest answer it was given."""
    name = "text-audit"
    usable = True

    def __init__(self, constant=None):
        self.constant = constant
        self.made = []

    def new_state(self, **options):
        self.made.append(options)
        mechanism = self

        class State:
            def __init__(self):
                self.seen = []

            def add(self, turn):
                self.seen.append(turn.index)

            def result(self):
                kept = self.seen[-options["window"]:] if options.get("window") else self.seen
                value = mechanism.constant if mechanism.constant is not None else float(kept[-1] + 1)
                return Reading("text-audit", "match", value, "z", 2.772, len(kept), {"seen": list(kept)})

        return State()


def rules(**fields):
    when = fields.pop("when", "")
    body = "\n".join(f"{k} = {v!r}".replace("'", '"') for k, v in fields.items())
    return parse_rules(f'[[rule]]\nname = "r"\nmechanism = "text-audit"\n{body}\n[rule.when]\n{when}\n')


def session(n, **options):
    return turns(Maker().answers(n // 5 + 1, seed=7)[:n], **options)


def test_a_rule_fires_on_every_nth_answer():
    result = replay(session(30), rules(every=10), {"text-audit": Counting()})
    assert [(f.count_last, f.turn_last, f.reading.value, f.final) for f in result.firings] == [
        (10, 9, 10.0, False), (20, 19, 20.0, False), (30, 29, 30.0, False)]


def test_failed_turns_are_not_counted():
    result = replay(session(12, failed_at=(0, 3)), rules(every=5), {"text-audit": Counting()})
    assert [(f.count_last, f.turn_last) for f in result.firings] == [(5, 6), (10, 11)]


def test_a_rule_fires_once_more_at_the_end_when_answers_remain():
    result = replay(session(25), rules(every=10), {"text-audit": Counting()})
    assert [(f.count_last, f.final) for f in result.firings] == [(10, False), (20, False), (25, True)]
    assert result.firings[-1].turn_last == 24


def test_conditions_pick_which_answers_a_rule_sees():
    past = session(40)
    seen = lambda when: replay(past, rules(when=when), {"text-audit": Counting()}).firings[-1].reading.detail["seen"]
    assert seen('tests = ["t4"]') == [t.index for t in past if t.test == "t4"]
    assert seen('tests = ["t1", "t3"]') == [t.index for t in past if t.test in ("t1", "t3")]
    longer = [dataclasses.replace(t, prompt_tokens=10 + t.index, completion_tokens=t.index % 7) for t in past]
    seen = lambda when: replay(longer, rules(when=when), {"text-audit": Counting()}).firings[-1].reading.detail["seen"]
    assert seen("prompt_tokens = { max = 20 }") == list(range(11))
    assert seen("prompt_tokens = { min = 45 }") == list(range(35, 40))
    assert seen("answer_tokens = { min = 6 }") == [i for i in range(40) if i % 7 == 6]


def test_session_length_conditions_use_the_running_totals():
    past = [dataclasses.replace(t, prompt_tokens=10, completion_tokens=5) for t in session(20)]
    seen = lambda when: replay(past, rules(when=when), {"text-audit": Counting()}).firings[-1].reading.detail["seen"]
    assert seen("session_turns = { min = 15 }") == [14, 15, 16, 17, 18, 19]
    assert seen("session_turns = { max = 3 }") == [0, 1, 2]
    assert seen("session_tokens = { min = 150 }") == list(range(9, 20))


def test_the_probabilities_condition_follows_what_the_host_returned():
    answers = Maker().answers(2, seed=7)
    answers[1] = Answer(answers[1].question, answers[1].text, 12, None)
    past = turns(answers)
    seen = lambda when: replay(past, rules(when=when), {"text-audit": Counting()}).firings[-1].reading.detail["seen"]
    assert seen("probabilities = true") == [i for i in range(10) if i != 1]
    assert seen("probabilities = false") == [1]


def test_a_window_is_handed_to_the_mechanism():
    mechanism = Counting()
    result = replay(session(9), rules(every=3, window=4), {"text-audit": mechanism}, exclude="/data/self1/maker.jsonl")
    assert mechanism.made == [{"window": 4, "exclude": "/data/self1/maker.jsonl"}]
    assert [f.reading.detail["seen"] for f in result.firings] == [[0, 1, 2], [2, 3, 4, 5], [5, 6, 7, 8]]


def test_identical_readings_in_a_row_are_kept_once():
    result = replay(session(30), rules(every=1), {"text-audit": Counting(constant=0.0)})
    (only,) = result.firings
    assert (only.turn_first, only.turn_last, only.count_first, only.count_last, only.times) == (0, 29, 1, 30, 30)
    assert only.reading.answers == 30 and (only.ts_first, only.ts) == (0.0, 29.0)


def test_rules_for_missing_or_unusable_mechanisms_are_skipped_and_named():
    unusable = Counting()
    unusable.usable = False
    both = parse_rules('[[rule]]\nname = "a"\nmechanism = "text-audit"\n[[rule]]\nname = "b"\nmechanism = "first-token"\n')
    result = replay(session(5), both, {"text-audit": unusable})
    assert result.firings == [] and set(result.skipped) == {"a", "b"}
    assert "first-token" in result.skipped["b"]


def test_the_real_mechanisms_replay_a_session_under_scaled_down_defaults():
    reference = make_reference()
    mechanisms = {m.name: m for m in (TextAudit(reference), FirstToken(reference), TokenCount(reference))}
    scaled = parse_rules(load_rules().text.replace("every = 200", "every = 20").replace("every = 10", "every = 5"))
    result = replay(turns(Maker().answers(8, seed=77)), scaled, mechanisms)
    last = {f.mechanism: f for f in result.firings}
    assert {m: f.reading.outcome for m, f in last.items()} == {"token-count": "match", "first-token": "match", "text-audit": "match"}
    assert [f.count_last for f in result.firings if f.mechanism == "text-audit"] == [20, 40]
    assert last["token-count"].times == 40 and result.skipped == {}
    other = replay(turns(Maker(tilt=0.3, prompt_tokens=13).answers(8, seed=78)), scaled, mechanisms)
    assert {f.mechanism: f.reading.outcome for f in other.firings} == {"token-count": "differs", "first-token": "differs", "text-audit": "differs"}
