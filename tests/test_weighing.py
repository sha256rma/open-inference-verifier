"""How readings are weighed as a session goes, and how a session's readings give its result."""
import math
import random
from dataclasses import dataclass, field

import html

import pytest
from fastapi.testclient import TestClient

from conftest import build_audit_world, line, write_jsonl
from helpers import Maker
from oiv.pipeline import Scored, Workspace
from oiv.score.calibrate import Seen, Track, weigh, weigh_rule
from oiv.score.decibans import combine, leading
from oiv.score.result import running
from oiv.score.wording import Verdict
from oiv.studio import views
from oiv.studio.app import create_app


@dataclass
class Fired:
    """A reading held from one count of answers to another, with the fields weighing fills in."""
    outcome: str
    count_first: int
    count_last: int
    rule: str = "Text audit"
    turn_first: int = 0
    turn_last: int = 0
    ts_first: float | None = None
    ts: float | None = None
    db: float = 0.0
    same: tuple = (0, 0)
    other: tuple = (0, 0)
    p_same: float | None = None
    p_other: float | None = None
    note: str = ""
    bucket: int = 0
    steps: list = field(default_factory=list)


# the result from several readings ------------------------------------------------------
def test_a_difference_strong_enough_for_a_label_outranks_a_stronger_match():
    assert leading([5.55, -5.32, -5.32], label_at=3.0) == -5.32
    assert leading([9.19, -3.0], label_at=3.0) == -3.0
    assert leading([-3.2, 9.0, -5.3], label_at=3.0) == -5.3


def test_a_reading_too_weak_for_a_label_outranks_nothing():
    assert leading([5.5, -2.9], label_at=3.0) == 5.5
    assert leading([-2.0, 1.0, 0.0], label_at=3.0) == -2.0
    assert leading([0.0, 0.0], label_at=3.0) == 0.0
    assert leading([], label_at=3.0) is None


def test_the_line_a_difference_has_to_reach_comes_from_the_rules():
    assert leading([9.0, -4.0], label_at=5.0) == 9.0
    assert leading([9.0, -5.0], label_at=5.0) == -5.0


def test_readings_of_equal_strength_both_ways_read_as_the_difference():
    assert leading([2.0, -2.0], label_at=3.0) == -2.0
    assert leading([-2.0, 2.0], label_at=3.0) == -2.0


def test_the_leading_reading_is_picked_among_whatever_carries_a_weight():
    token, audit = ("token count", 5.55), ("text audit", -5.32)
    assert leading([token, audit], label_at=3.0, weight=lambda held: held[1]) is audit


def test_readings_on_the_same_answers_count_once_as_the_leading_one():
    assert combine([("answers", 10.0), ("answers", -4.0)], label_at=3.0) == -4.0
    assert combine([("answers", 10.0), ("answers", -2.0)], label_at=3.0) == 10.0
    assert combine([("answers", 10.0), ("answers", -4.0), ("other answers", 6.0)], label_at=3.0) == 2.0


# weighing one rule's readings -----------------------------------------------------------
def others(same_firings, other_firings):
    """Ten sessions on the reference's own service and forty elsewhere, each on a route of its own."""
    return ([Track(f"s{i}", f"route-s{i}", True, same_firings()) for i in range(10)]
            + [Track(f"o{i}", f"route-o{i}", False, other_firings()) for i in range(40)])


FLAG = 10 * math.log10(0.3 / (1 - 3 / 40))   # a difference seen in 0 of 10 and in 40 of 40


def test_a_session_that_ran_longer_is_weighed_against_where_the_others_ended():
    pool = others(lambda: [Fired("match", 20, 40)], lambda: [Fired("differs", 20, 40)])
    long = Track("long", "route-long", False, [Fired("differs", 20, 60)])
    weigh_rule(pool + [long], every=20)
    (reading,) = long.firings
    assert (reading.same, reading.other, reading.bucket) == ((0, 10), (40, 40), 60)
    assert reading.db == pytest.approx(FLAG)


def test_a_session_that_ended_keeps_its_last_reading_in_the_counts_and_its_own_weight():
    pool = others(lambda: [Fired("match", 20, 60)], lambda: [Fired("differs", 20, 60)])
    short = Track("short", "route-short", False, [Fired("match", 20, 20)])
    weigh_rule(pool + [short], every=20)
    assert pool[10].firings[0].other == (39, 40)                      # the short session still counts at 60
    assert short.firings[0].other == (0, 40) and short.firings[0].bucket == 20   # and was weighed where it ended


def test_a_reading_held_over_a_stretch_is_weighed_again_where_the_others_change():
    pool = others(lambda: [Fired("not-enough", 20, 20), Fired("match", 40, 60)],
                  lambda: [Fired("not-enough", 20, 20), Fired("differs", 40, 60)])
    early = Track("early", "route-early", False, [Fired("differs", 20, 60)])
    weigh_rule(pool + [early], every=20)
    (reading,) = early.firings
    assert [(step["count"], round(step["db"], 2)) for step in reading.steps] == [(20, 0.0), (40, round(FLAG, 2))]
    assert reading.db == pytest.approx(FLAG) and (reading.same, reading.other) == ((0, 10), (40, 40))


def test_a_weight_that_does_not_change_is_one_step():
    pool = others(lambda: [Fired("match", 20, 20), Fired("match", 40, 40)], lambda: [Fired("differs", 20, 40)])
    weigh_rule(pool, every=20)
    held = pool[10].firings[0]
    assert len(held.steps) == 1 and held.steps[0]["count"] == 20 and held.steps[0]["db"] == held.db < 0


def test_a_reading_with_too_little_to_compare_weighs_nothing_and_still_counts_for_the_others():
    pool = others(lambda: [Fired("match", 20, 20)], lambda: [Fired("differs", 20, 20)])
    thin = Track("thin", "route-thin", False, [Fired("not-enough", 20, 20)])
    weigh_rule(pool + [thin], every=20)
    assert (thin.firings[0].db, thin.firings[0].note) == (0.0, "nothing comparable yet")
    assert thin.firings[0].steps == [{"count": 20, "db": 0.0}]
    assert pool[0].firings[0].other == (0, 41)


def test_two_readings_in_one_point_are_both_weighed():
    # a rule that fires every 20 answers, and once more at the session's end, 5 answers later
    pool = others(lambda: [Fired("match", 20, 20)], lambda: [Fired("differs", 20, 20)])
    ended = Track("ended", "route-ended", False, [Fired("match", 20, 20), Fired("differs", 25, 25)])
    weigh_rule(pool + [ended], every=20)
    first, last = ended.firings
    assert first.db > 0 and last.db == pytest.approx(FLAG)
    assert pool[0].firings[0].other == (0, 41)      # the others see its last reading


def brute(tracks, every, track, firing):
    """The weight of a reading at its last point, counted the slow way."""
    point = (firing.count_last // every) * every
    pool = []
    for t in tracks:
        in_force = [f for f in t.firings if (f.count_first // every) * every <= point]
        if in_force:
            pool.append(Seen(t.session, t.route, t.same, in_force[-1].outcome))
    return weigh(firing.outcome, track.route, pool)


@pytest.mark.parametrize("seed", range(6))
def test_every_reading_ends_on_the_weight_counted_at_its_last_point(seed):
    rng = random.Random(seed)
    every = rng.choice([1, 5, 20])
    tracks = []
    for i in range(30):
        firings, count = [], 0
        for _ in range(rng.randint(1, 6)):
            first = count + rng.randint(1, 2 * every)
            count = first + rng.randint(0, 3 * every)
            firings.append(Fired(rng.choice(["match", "differs", "not-enough"]), first, count))
        tracks.append(Track(f"t{i}", f"route-{i // 2}", rng.random() < 0.4, firings))
    weigh_rule(tracks, every=every)
    for track in tracks:
        for firing in track.firings:
            if firing.outcome == "not-enough":
                assert firing.db == 0.0
                continue
            slow = brute(tracks, every, track, firing)
            assert (firing.db, firing.same, firing.other, firing.note) == (slow.db, slow.same, slow.other, slow.note)
            assert firing.steps[-1]["db"] == firing.db and firing.steps[0]["count"] == firing.count_first
            assert all(a["count"] < b["count"] and a["db"] != b["db"] for a, b in zip(firing.steps, firing.steps[1:]))


# the running result ---------------------------------------------------------------------
def test_the_running_result_takes_each_weight_from_the_prompt_it_first_held_at():
    # held from prompt 20 to prompt 60 with an answer to every prompt, and weighing nothing until prompt 40
    held = Fired("differs", 20, 60, turn_first=19, turn_last=59, ts_first=100.0, ts=180.0, db=-4.9,
                 steps=[{"count": 20, "db": 0.0}, {"count": 40, "db": -4.9}])
    trail, lead = running([held], label_at=3.0)
    assert [(step["turn"], step["kind"], step["db"], step["exact"]) for step in trail] == [
        (19, "not-enough", 0.0, True), (39, "differs", -4.9, True)]
    assert trail[1]["ts"] == pytest.approx(140.0) and lead is held


def test_a_prompt_inside_a_stretch_with_failed_prompts_is_the_latest_it_can_be():
    # 40 answers came over 50 prompts, so the 20th answer came at the 30th prompt at the latest
    held = Fired("differs", 1, 40, turn_first=0, turn_last=49, ts_first=0.0, ts=98.0, db=-4.9,
                 steps=[{"count": 1, "db": 0.0}, {"count": 20, "db": -4.9}])
    trail, _ = running([held], label_at=3.0)
    assert (trail[1]["turn"], trail[1]["exact"]) == (29, False)


def test_the_running_result_follows_the_leading_reading_as_rules_fire():
    token = Fired("match", 1, 40, rule="Token count", turn_first=0, turn_last=39, db=5.55, steps=[{"count": 1, "db": 5.55}])
    early = Fired("match", 20, 20, rule="Text audit", turn_first=19, turn_last=19, db=1.0, steps=[{"count": 20, "db": 1.0}])
    late = Fired("differs", 40, 40, rule="Text audit", turn_first=39, turn_last=39, db=-5.32, steps=[{"count": 40, "db": -5.32}])
    trail, lead = running([token, early, late], label_at=3.0)
    assert [(step["turn"], step["kind"], step["rule"]) for step in trail] == [
        (0, "match", "Token count"), (39, "differs", "Text audit")]
    assert lead is late


def test_a_session_with_no_readings_has_no_running_result():
    assert running([], label_at=3.0) == ([], None)


# through the pipeline and onto a page ---------------------------------------------------
def add_run(root, stem, maker, per_question, seed, provider, began):
    write_jsonl(root / "runs" / "audit1" / f"{stem}.jsonl", [
        line(a.question, a.text, ts=began + 2.0 * i, provider=provider, pt=a.prompt_tokens, first=a.first_token, id=f"{stem}-{i}")
        for i, a in enumerate(maker.answers(per_question, seed=seed))])


@pytest.fixture(scope="module")
def odd(tmp_path_factory):
    """The made-up audit plus two sessions elsewhere. One reports the maker's token counts
    while its answers differ, and one ran half as long again as every other session."""
    root = build_audit_world(tmp_path_factory.mktemp("odd"))
    began = 1_800_000_000.0 + 86400 + 30000
    add_run(root, "fp8_twin", Maker(tilt=0.3, prompt_tokens=12), 8, 901, "hub:Twin", began)
    add_run(root, "fp8_long", Maker(tilt=0.3, prompt_tokens=13), 12, 902, "hub:Long", began + 600)
    app = create_app(root / "config.toml", background=False, allowed_hosts=["testserver"])
    return TestClient(app), app.state.studio.workspace


def found(workspace, route):
    (session,) = [s for s in workspace.sessions if s.route == route]
    return workspace.outcomes[session.id]


def shown(client, workspace, route):
    response = client.get(f"/sessions/{found(workspace, route).session.id}")
    assert response.status_code == 200
    return html.unescape(response.text)


def test_a_session_whose_token_count_matches_while_its_answers_differ_is_called_a_difference(odd):
    outcome = found(odd[1], "fp8_twin")
    latest = {f.mechanism: f for f in outcome.firings}
    assert latest["token-count"].db > 3 and latest["first-token"].db < -3 and latest["text-audit"].db < -3
    assert abs(latest["token-count"].db) > abs(latest["text-audit"].db)    # the match is the stronger reading
    assert outcome.verdict.text == "Differs from Maker's service"
    assert outcome.db == min(f.db for f in latest.values()) == outcome.lead.db


def test_the_page_of_such_a_session_names_the_match_it_set_aside(odd):
    text = shown(*odd, "fp8_twin")
    assert "Differs from Maker's service" in text
    assert 'The rule "Token count on every prompt" reads' in text and "toward a match" in text
    assert "outranks" in text


def test_a_page_says_since_when_a_result_has_held_its_label(odd):
    # the token count matched from the first prompt, and the first-token rule first fired at the fifth
    text = shown(*odd, "fp8_twin")
    assert "The session first reached a label at prompt 1. It has read as a difference since prompt 5." in text
    assert "It has read as" not in shown(*odd, "fp8_long")       # one label from its first prompt on


def held(kind, turn, exact=True):
    return {"turn": turn, "ts": None, "exact": exact, "db": {"match": 5.0, "differs": -5.0, "not-enough": 0.0}[kind], "rule": "r", "kind": kind}


def test_a_prompt_that_is_only_the_latest_possible_is_worded_that_way():
    lead = reading(db=5.0, same=(9, 10), other=(0, 40), p_same=0.6, p_other=0.07)
    outcome = type("Held", (), {})()
    outcome.verdict, outcome.db, outcome.lead, outcome.firings = Verdict("match", "Matches Maker's service"), 5.0, lead, [lead]
    outcome.trail = [held("not-enough", 0), held("differs", 9, exact=False), held("not-enough", 19), held("match", 29, exact=False), held("match", 39)]
    why = views.verdict_view(outcome, 3.0)["why"]
    assert why[1:] == ["The session first reached a label by prompt 10.", "It has read as a match since prompt 30 at the latest."]


def test_a_session_longer_than_every_other_is_weighed_to_its_end(odd):
    outcome = found(odd[1], "fp8_long")
    audit = [f for f in outcome.firings if f.mechanism == "text-audit"][-1]
    assert audit.bucket == 60 and audit.outcome == "differs"
    assert audit.same == (0, 13) and audit.other[0] == audit.other[1] >= 14
    assert audit.db < -3 and outcome.verdict.kind == "differs"


def test_the_running_result_never_goes_back_in_time_and_ends_on_the_result(odd):
    for outcome in odd[1].outcomes.values():
        if outcome.role != "scored":
            continue
        turns = [step["turn"] for step in outcome.trail]
        assert turns == sorted(turns) and outcome.trail[-1]["db"] == outcome.db
        assert outcome.trail[-1]["kind"] == outcome.verdict.kind


def reading(**changes):
    base = dict(rule="Text audit", mechanism="text-audit", turn_first=39, turn_last=39, count_first=40, count_last=40,
                ts_first=1.0, ts=1.0, times=1, final=False, outcome="match", value=0.5, unit="z", mark=2.772, answers=40,
                detail={}, bucket=40, db=0.0, same=(0, 0), other=(0, 0), p_same=None, p_other=None, note="")
    base.update(changes)
    return Scored(**base)


@pytest.mark.parametrize("note, reason", [
    ("too few sessions to compare with", "there are too few sessions to compare with"),
    ("too few sessions to hold this reading up", "there are too few sessions to hold this reading up"),
    ("this outcome is as common on both sides", "this outcome is as common on both sides"),
    ("nothing comparable yet", "too little could be compared yet"),
])
def test_a_reading_that_weighs_nothing_says_why(note, reason):
    assert views.caution(reading(note=note)) == f"The reading weighs nothing here, because {reason}."


def test_the_cautious_rates_are_shown_only_where_a_weight_was_worked_out_from_them():
    weighed = reading(db=9.46, same=(9, 10), other=(0, 49), p_same=0.61, p_other=0.061)
    assert views.caution(weighed) == "Taken at the cautious end of their ranges, those rates are 0.61 and 0.06."
    few = reading(same=(3, 3), other=(0, 2), p_same=0.0, p_other=1.0, note="too few sessions to hold this reading up")
    assert views.caution(few).startswith("Taken at the cautious end of their ranges, those rates are 0.00 and 1.00. The reading weighs nothing")
    even = reading(same=(5, 10), other=(20, 40), p_same=0.5, p_other=0.5, note="this outcome is as common on both sides")
    assert "cautious end" not in views.caution(even)


def test_a_page_says_why_a_reading_weighs_nothing(tmp_path):
    root = build_audit_world(tmp_path / "world")
    for path in (root / "runs").glob("audit*/*.jsonl"):
        if (path.parent.name, path.stem) != ("audit1", "fp8_other0"):
            path.unlink()
    app = create_app(root / "config.toml", background=False, allowed_hosts=["testserver"])
    text = shown(TestClient(app), app.state.studio.workspace, "fp8_other0")
    assert "Not enough answers yet" in text and "No reading has a weight yet." in text
    assert "The reading weighs nothing here, because there are too few sessions to compare with." in text
    assert "which measured  over" not in text and "The result comes from" not in text


def test_a_result_with_a_label_says_which_rule_it_comes_from(odd):
    text = shown(*odd, "fp8_long")
    assert 'The result comes from the rule "' in text and "against a mark of" in text
    assert "The session first reached a label at prompt 1." in text


def test_a_result_short_of_a_label_says_so():
    weak = reading(db=-2.0, same=(1, 10), other=(30, 40), p_same=0.39, p_other=0.62, outcome="differs", value=3.1)
    outcome = type("Held", (), {})()
    outcome.verdict, outcome.db, outcome.lead, outcome.firings, outcome.trail = Verdict("not-enough", "Not enough answers yet"), -2.0, weak, [weak], []
    why = views.verdict_view(outcome, 3.0)["why"]
    assert why == ['No reading reaches the 3 dB a label needs.',
                   'The strongest comes from the rule "Text audit", which measured 3.10 against a mark of 2.77 over 40 answers.']


# words that say what the code does --------------------------------------------------------
def test_the_first_token_baseline_is_not_called_honest_when_it_may_come_from_the_halves():
    reading = Scored(rule="r", mechanism="first-token", turn_first=0, turn_last=9, count_first=10, count_last=10,
                     ts_first=1.0, ts=2.0, times=1, final=False, outcome="match", value=0.01, unit="nats", mark=0.03,
                     answers=10, detail={"largest_baseline": 0.01, "honest": [], "baseline": "halves"})
    lines = views._how(reading, None, None)
    assert "The largest distance in the baseline is 0.010 nats, and the mark is 3 times that." in lines
    assert not any("honest distance" in line for line in lines)


@pytest.mark.parametrize("baseline", ["halves", "honest"])
def test_a_text_audit_that_could_draw_no_baseline_names_none(baseline):
    reading = Scored(rule="r", mechanism="text-audit", turn_first=0, turn_last=4, count_first=5, count_last=5, ts_first=1.0, ts=2.0,
                     times=1, final=True, outcome="not-enough", value=None, unit="z", mark=2.772, answers=5,
                     detail={"baseline": baseline, "questions": 0})
    assert views._how(reading, type("Reference", (), {"tests": {}})(), None) == ["Questions with two or more answers: 0."]


@pytest.fixture(scope="module")
def short(tmp_path_factory):
    """The made-up audit with one honest run in place of five, plus a session elsewhere that ended after one answer to each question."""
    root = build_audit_world(tmp_path_factory.mktemp("short"))
    config = root / "config.toml"
    text = config.read_text(encoding="utf-8")
    start = text.index("honest_runs = [")
    one = f'honest_runs = ["{root}/runs/self1/wl_node_maker.jsonl"'
    config.write_text(text[:start] + one + text[text.index("]", start):], encoding="utf-8")
    add_run(root, "fp8_short", Maker(tilt=0.3, prompt_tokens=13), 1, 903, "hub:Short", 1_800_000_000.0 + 86400 + 30000)
    app = create_app(config, background=False, allowed_hosts=["testserver"])
    return shown(TestClient(app), app.state.studio.workspace, "fp8_short")


def test_a_rule_that_fired_one_time_is_said_to_have_fired_once(short):
    assert "The rule fired once." in short and 'Text audit every 20 prompts fired once"' in short
    assert "1 times" not in short


def test_a_reference_with_one_honest_run_is_said_to_have_one_run(short):
    assert "with 1 honest run of 40 answers" in short and "1 honest runs" not in short


def test_the_page_of_a_session_too_short_for_a_baseline_names_no_baseline(short):
    assert "Questions with two or more answers: 0." in short
    assert "The baseline is" not in short and "None" not in short


def test_the_package_describes_itself_the_way_the_readme_does():
    import tomllib
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    description = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["description"]
    assert description == "Weighs the evidence that a session with an open model was served the way a trusted reference is served."
    assert "the model its host claimed" not in description
    assert "served the way a\ntrusted reference" in (root / "README.md").read_text(encoding="utf-8")
