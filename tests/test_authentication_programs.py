"""Requests in which a program of the config decides beside the text audit, or alone."""
import json
import math
import sys
import threading
from dataclasses import replace

import pytest

from conftest import line, write_jsonl
from helpers import WIDE
from oiv import authentication as au
from oiv import guide, programs, together
from oiv.reports import Reports, intact
from oiv.sessions.opencode import Exchange, Part
from oiv.sessions.probe_runs import load_turns
from oiv.verify import DIFFERS, MATCH, NOT_ENOUGH, SCALE, UNCLEAR
from test_authentication import message_session, more, run, step
from test_verifying import Told, opened, world  # noqa: F401  (the fixture is used by name)

HEAD = "import json, sys\nlines = [json.loads(line) for line in open(sys.argv[-1], encoding='utf-8')]\nfor line in lines:\n    print(json.dumps({'n': line['n'], %s}))\n"
HALVES = together.lines({SCALE: 0.5, "lamp-test": 0.5}, 20.0)


@pytest.fixture(autouse=True)
def open_air(monkeypatch):
    """These tests need the numbers alone, so the programs run without the block that test_programs.py proves."""
    monkeypatch.setattr(programs, "_shut", lambda name: lambda *folders: ())


def file_of(world, id="lamp-test"):
    """Where a program of the made-up world lies. No program can read in the folder of the config."""
    return world.with_name(f"{world.name}-programs") / f"{id}.py"


def add(world, id="lamp-test", says="'differs': 1.1, 'matches': 0.9", body=None, **more):
    """Adds a program to the config of the made-up world. It says the same of every response."""
    path = file_of(world, id)
    path.parent.mkdir(exist_ok=True)
    path.write_text(body or HEAD % says, encoding="utf-8")
    settings = {"id": id, "name": id.capitalize().replace("-", " "), "run": [sys.executable, str(path)], "models": ["vendor/model-x"], "gives": "decides", "looks_for": "How warm the words are.", **more}
    if settings["gives"] == "decides":
        settings.setdefault("share", 0.5)
    with (world / "config.toml").open("a") as file:
        file.write("\n[[program]]\n" + "".join(f"{name} = {json.dumps(value)}\n" for name, value in settings.items()))


def sent(library, session, count=40, places=None, **changes):
    """A request with the first pick of a session, opened the way the Sessions page opens one. `changes` go into every copy."""
    turns = load_turns(session)
    known = au.known(library, session, turns)
    picked = places or au.draw(au.offers(session, turns, known), count, session.id)
    out = [{**copy, **changes} for copy in au.copies(session, turns, picked)]
    return au.Authentications(library.home).open(session, "Alpha", out, au.AT_RANDOM, len(turns), au.own_lines(library, session, turns, out))


def chat(library, **changes):
    """A request with twelve messages of a coding session, which no reference holds."""
    messages, session = [Exchange(n, 1.0, f"Message {n}", [step(Part("text", "Yes."))]) for n in range(12)], message_session(**changes)
    out = au.copies(session, messages, range(12))
    return au.Authentications(library.home).open(session, "Beta", out, au.AT_RANDOM, 12, au.own_lines(library, session, messages, out))


def load(library, id):
    return au.Authentications(library.home).load(id)


def part(kept, id):
    return next(part for part in kept.parts if part["mechanism"] == id)


# who decides, and at which line -------------------------------------------------------------
def test_without_a_program_the_text_audit_decides_alone(world):
    library, sessions = opened(world)
    kept = run(library, sent(library, sessions["same"]))
    assert kept.lines == {} and kept.leading == part(kept, SCALE) and kept.leading["mark"] == 20.0


@pytest.mark.parametrize("settings, shares", [
    ([{}], {SCALE: 0.5, "lamp-test": 0.5}),
    ([{"share": 0.2}], {SCALE: 0.8, "lamp-test": 0.2}),
    ([{"share": 0.3}, {"id": "glow-test", "share": 0.3}], {SCALE: 0.4, "lamp-test": 0.3, "glow-test": 0.3}),
    ([{"models": ["other/model-y"]}], {}), ([{"models": ["elsewhere/Model-X"]}], {SCALE: 0.5, "lamp-test": 0.5}),
    ([{"gives": "note"}], {}), ([{"needs": ["seed"]}], {}), ([{"needs": ["request"]}], {}), ([{"needs": ["prompt", "prompt_count"]}], {SCALE: 0.5, "lamp-test": 0.5}),
    ([{"share": 0.3}, {"id": "glow-test", "share": 0.3, "needs": ["seed"]}], {SCALE: 0.4 / 0.7, "lamp-test": 0.3 / 0.7}),
], ids=str)
def test_the_lines_come_from_the_config_and_from_what_was_sent(world, settings, shares):
    for one in settings:
        add(world, **one)
    library, sessions = opened(world)
    kept = load(library, sent(library, sessions["same"], prompt="Name one thing."))
    assert kept.lines == pytest.approx({name: 20 - 10 * math.log10(share) for name, share in shares.items()})
    assert not shares or sum(10 ** (-line / 10) for line in kept.lines.values()) == pytest.approx(0.01), "the chances of all of them make 1 in 100"


@pytest.mark.parametrize("needs, gone", [
    (["text"], {"response": ""}), (["response_count"], {"completion_tokens": None}), (["prompt_count"], {"prompt_tokens": None}),
    (["text", "prompt_count", "response_count"], {"response": "", "prompt_tokens": None, "completion_tokens": None, "finish": None}),
], ids=str)
def test_nothing_that_a_host_sends_back_moves_a_line(world, needs, gone):
    """Else a host could push a mechanism out and hand its share to the others."""
    add(world, needs=needs)
    library, sessions = opened(world)
    whole, empty = (load(library, sent(library, sessions["same"], **more)) for more in ({}, gone))
    assert whole.lines == empty.lines == HALVES
    assert [one.reads for one in au.mechanisms(library, empty) if one.choice.mechanism.id == "lamp-test"] == [0], "it still reads none of them"


def test_a_host_of_a_coding_session_moves_no_line_either(world):
    add(world, needs=["prompt_count"], share=0.4)
    add(world, id="glow-test", share=0.4)
    library, _ = opened(world)
    messages, session = [Exchange(n, 1.0, f"Message {n}", [step(Part("text", "Yes."))]) for n in range(12)], message_session()
    whole = au.copies(session, messages, range(12))
    empty = [{**copy, "steps": [{**call, "input": 0, "cache_read": 0, "cache_write": 0} for call in copy["steps"]]} for copy in whole]
    assert "prompt_count" in guide.holds(whole[0]) and "prompt_count" not in guide.holds(empty[0])
    assert au.own_lines(library, session, messages, whole) == au.own_lines(library, session, messages, empty) == together.lines({"lamp-test": 0.5, "glow-test": 0.5}, 20.0)


def test_a_host_cannot_push_the_text_audit_out(world):
    """It can fail every prompt that the reference holds, or report tokens of thinking, and then no reference fits. The lines stay all the same."""
    add(world)
    library, sessions = opened(world)
    session = sessions["same"]
    turns = load_turns(session)
    out = au.copies(session, turns, range(12))
    failed = [replace(turn, ok=False) for turn in turns]
    for one, held in ((session, turns), (replace(session, reasoning=True), turns), (session, failed)):
        assert au.own_lines(library, one, held, out) == HALVES


def test_a_program_decides_alone_where_nothing_else_can_read_the_responses(world):
    add(world, share=0.2)
    library, _ = opened(world)
    kept = run(library, chat(library), "lamp-test")
    mine = part(kept, "lamp-test")
    assert kept.lines == {"lamp-test": 20.0} and (mine["mark"], mine["answers"], mine["outcome"]) == (20.0, 12, NOT_ENOUGH)
    assert kept.position == mine["value"] == pytest.approx(-12 * 10 * math.log10(1.1)) and kept.outcome == UNCLEAR and kept.read == 12


def test_the_line_that_somebody_set_is_fixed_when_the_buyer_sends(world):
    add(world)
    library, sessions = opened(world)
    library.set_mark(SCALE, SCALE, 30.0)
    id = sent(library, sessions["same"])
    library.set_mark(SCALE, SCALE, 10.0)
    kept = run(library, id, SCALE, "lamp-test")
    assert kept.lines == together.lines({SCALE: 0.5, "lamp-test": 0.5}, 30.0) and [one["mark"] for one in kept.parts] == list(kept.lines.values())


def test_a_file_that_holds_something_else_is_passed_over(world):
    add(world)
    library, sessions = opened(world)
    book = au.Authentications(library.home)
    id = run(library, sent(library, sessions["same"]), SCALE, "lamp-test").id
    whole = json.loads(book.path(id).read_text())
    broken = [{"lines": lines} for lines in ([], None, "x", {SCALE: 0}, {SCALE: -20}, {SCALE: "20"}, {SCALE: True}, {SCALE: None})]
    lamp = next(at for at, one in enumerate(whole["parts"]) if one["mechanism"] == "lamp-test")
    changes = [{"mark": None}, {"mark": "x"}, {"value": "x"}, {"outcome": None}, {"detail": None}]
    changes += [{"detail": {**whole["parts"][lamp]["detail"], **detail}} for detail in ({"trail": [0]}, {"trail": ["x"] * 40}, {"places": None}, {"places": ["a"] * 40}, {"places": [40] * 40})]
    for change in changes:
        parts = json.loads(json.dumps(whole["parts"]))
        parts[lamp] |= change
        broken.append({"parts": parts})
    broken += [{"parts": [one | {"mark": mark} if one["method"] == method else one for one in whole["parts"]]} for method in (SCALE, "program") for mark in (0, -20, "20")]
    for at, change in enumerate(broken):
        library.home.write(book.path(f"broken{at}"), json.dumps({**whole, "id": f"broken{at}", **change}))
    assert [one.id for one in book.all()] == [id]


def test_a_request_from_before_a_program_could_decide_still_opens(world):
    library, sessions = opened(world)
    book = au.Authentications(library.home)
    kept = run(library, sent(library, sessions["same"]))
    held = json.loads(book.path(kept.id).read_text())
    del held["lines"]
    library.home.write(book.path(kept.id), json.dumps(held))
    assert load(library, kept.id) == kept


# what they say together --------------------------------------------------------------------
def test_the_pointer_follows_the_mechanism_closest_to_its_line(world):
    """The text audit reads the real model here, and the program sees a difference that grows with each response."""
    add(world)
    library, sessions = opened(world)
    id = sent(library, sessions["same"])
    first = run(library, id, SCALE)
    assert first.leading == part(first, SCALE) and first.position == part(first, SCALE)["value"] > 0
    both = run(library, id, "lamp-test")
    lamp = part(both, "lamp-test")
    assert both.leading == lamp and both.position == lamp["value"] == pytest.approx(-40 * 10 * math.log10(1.1)) and lamp["mark"] == HALVES["lamp-test"]
    assert (lamp["name"], lamp["method"], lamp["unit"]) == ("Lamp test", "program", "points") and both.read == lamp["answers"] == 40
    step = both.record[-1]
    assert (step["mechanisms"], step["read"], step["of"], step["before"], step["after"]) == (["Lamp test"], 40, 40, first.position, both.position)


def test_two_that_fall_short_are_too_little_together(world):
    """Each has 21 points and needs 23. They read the same responses, so the second one may tell nothing new."""
    for id in ("lamp-test", "glow-test"):
        add(world, id=id, says="'differs': 1.5", share=0.4)
    library, _ = opened(world)
    kept = run(library, chat(library), "lamp-test", "glow-test")
    assert kept.lines == together.lines({"lamp-test": 0.5, "glow-test": 0.5}, 20.0) and [one["outcome"] for one in kept.parts] == [NOT_ENOUGH] * 2
    assert kept.outcome == UNCLEAR and kept.position == pytest.approx(-12 * 10 * math.log10(1.5)) and kept.record[-1]["outcome"] == UNCLEAR


def test_a_mechanism_that_sees_no_difference_holds_no_other_one_back(world):
    """The text audit reads up to its own line for Matches. The program sees what the text audit cannot, and Differs goes first."""
    add(world, says="'differs': 1.2")
    library, sessions = opened(world)
    id = sent(library, sessions["same"], 200)
    before = run(library, id)
    assert before.outcome == MATCH and before.position >= HALVES[SCALE]
    after = run(library, id, "lamp-test")
    assert part(after, SCALE)["outcome"] == MATCH and part(after, "lamp-test")["outcome"] == DIFFERS and after.outcome == DIFFERS
    assert after.position == part(after, "lamp-test")["value"] <= -HALVES["lamp-test"] and (after.record[-1]["before"], after.record[-1]["after"]) == (before.position, after.position)


def test_a_note_moves_nothing_beside_those_that_decide(world):
    add(world)
    add(world, id="glow-test", gives="note", says="'differs': 900")
    library, sessions = opened(world)
    id = sent(library, sessions["same"])
    before = run(library, id, SCALE, "lamp-test")
    after = run(library, id, "glow-test")
    assert part(after, "glow-test")["outcome"] == "other" and part(after, "glow-test")["mark"] == 20.0
    assert (after.outcome, after.leading, after.record[-1]["after"]) == (before.outcome, before.leading, None)


def test_a_program_reads_what_the_text_audit_passes_over(world):
    write_jsonl(world / "runs" / "own.jsonl", [line(f"t1-own{n}" if n % 3 == 0 else WIDE[n], "Lamp", ts=1000.0 + n) for n in range(10)])
    add(world)
    library, sessions = opened(world)
    kept = run(library, sent(library, sessions["own"], places=range(10)), SCALE, "lamp-test")
    assert part(kept, SCALE)["answers"] == 6 and part(kept, "lamp-test")["detail"]["places"] == list(range(10)), "no reference holds four of the prompts"


def test_a_program_reads_the_responses_in_the_order_in_which_they_count(world):
    """A pick by hand goes out in the order of the session. The first response to each prompt counts first."""
    add(world, needs=["text"], says="'differs': 1 + int(line['prompt_id'][-2:]) / 1000")
    library, sessions = opened(world)
    kept = run(library, sent(library, sessions["same"], places=[*range(10), *range(len(WIDE), len(WIDE) + 15)]), SCALE, "lamp-test")
    asked = [turn.question for turn in kept.turns()]
    assert asked != [copy["question"] for copy in kept.responses], "else this test says nothing"
    assert part(kept, "lamp-test")["detail"]["differs"] == pytest.approx([1 + int(question[-2:]) / 1000 for question in asked])


def test_the_text_audit_reads_past_the_usual_line_to_its_own(world):
    """With a share of a half it needs twice the evidence. A share of a tenth beside a line of 40 takes 50 points."""
    add(world, share=0.9)
    library, sessions = opened(world)
    library.set_mark(SCALE, SCALE, 40.0)
    kept = run(library, sent(library, sessions["other"], 200))
    mine = part(kept, SCALE)
    assert mine["mark"] == pytest.approx(50) and mine["value"] <= -mine["mark"] and mine["outcome"] == DIFFERS and kept.outcome == DIFFERS
    assert kept.read == mine["answers"] < 200 and all(abs(at) < 50 for at in mine["detail"]["trail"][:-1]), "it stops there and not before"


def test_the_order_of_the_mechanisms_changes_nothing(world):
    add(world, says="'differs': 0.9, 'matches': 1.2")
    library, sessions = opened(world)
    ways = [[{SCALE, "lamp-test"}], [{SCALE}, {"lamp-test"}], [{"lamp-test"}, {SCALE}], [{"lamp-test"}, {SCALE}, {"lamp-test"}]]
    found = []
    for way in ways:
        id = sent(library, sessions["same"])
        for chosen in way:
            kept = run(library, id, *chosen)
        found.append((kept.outcome, kept.leading, kept.read))
    assert found.count(found[0]) == 4


def test_a_mechanism_keeps_its_place_until_it_reads_the_later_responses_too(world):
    add(world, says="'differs': 1.01, 'matches': 1 / 1.01")
    library, sessions = opened(world)
    id = sent(library, sessions["same"], 40)
    first = run(library, id, SCALE, "lamp-test")
    au.Authentications(library.home).ask(id, 20)
    more(library, sessions["same"], id, 20)
    half = run(library, id, "lamp-test")
    assert part(half, "lamp-test")["answers"] == 60 and half.leading == first.leading == part(first, SCALE), "the text audit still stands closer to its line"
    whole = run(library, id, SCALE)
    assert whole.read == 60 and part(whole, SCALE)["detail"]["trail"][:40] == part(first, SCALE)["detail"]["trail"] and whole.position != half.position


def test_a_line_that_was_reached_stays_reached(world):
    add(world, says="'differs': 0.5, 'matches': 1.9")
    library, sessions = opened(world)
    id = sent(library, sessions["other"], 60)
    first = run(library, id)
    assert first.outcome == DIFFERS
    both = run(library, id, "lamp-test")
    assert part(both, "lamp-test")["outcome"] == MATCH and both.outcome == DIFFERS and both.record[-1]["outcome"] == DIFFERS and both.leading == first.leading


def test_a_program_that_came_after_the_sending_is_a_note(world):
    library, sessions = opened(world)
    id = sent(library, sessions["same"])
    add(world, says="'differs': 9")
    library, _ = opened(world)
    offered = {one.choice.mechanism.id: one for one in au.mechanisms(library, load(library, id))}
    assert (offered["lamp-test"].line, offered["lamp-test"].reads, offered["lamp-test"].decides, offered[SCALE].decides, offered["token-count"].decides) == (None, 40, False, True, False)
    kept = run(library, id, "lamp-test")
    assert part(kept, "lamp-test")["outcome"] == "other" and (kept.outcome, kept.position) == (UNCLEAR, None) and kept.record[-1]["after"] is None
    assert run(library, id).position == part(run(library, id), SCALE)["value"]


def test_a_text_audit_that_came_after_the_sending_takes_no_part(world):
    """Else somebody could look at what the program found and then add a mechanism with a full share beside it."""
    add(world)
    settled = (world / "config.toml").read_text()
    (world / "config.toml").write_text(settled.replace('[[reference]]\nid = "model-x.maker"\nlabel = "the maker\'s service"\nmodel = "vendor/model-x"', '[[reference]]\nid = "model-y.maker"\nlabel = "the maker\'s service"\nmodel = "vendor/model-y"'))
    library, sessions = opened(world)
    id = sent(library, sessions["other"])
    assert load(library, id).lines == {"lamp-test": 20.0}
    (world / "config.toml").write_text(settled)
    library, _ = opened(world)
    offered = {one.choice.mechanism.id: one for one in au.mechanisms(library, load(library, id))}
    assert (offered[SCALE].reads, offered[SCALE].choice.why, offered["token-count"].reads) == (0, "It came after the buyer sent these responses, so it takes no part.", 40)
    with pytest.raises(au.Refused, match="none of these responses"):
        run(library, id)


def test_a_program_for_another_model_is_not_offered(world):
    add(world, models=["other/model-y"])
    library, sessions = opened(world)
    assert "lamp-test" not in {one.choice.mechanism.id for one in au.mechanisms(library, load(library, sent(library, sessions["same"])))}


# runs that go wrong ------------------------------------------------------------------------
def test_a_program_that_fails_is_told_and_the_others_keep_what_they_found(world):
    add(world, body="raise SystemExit(4)")
    add(world, id="glow-test", says="'differs': 1.1", share=0.2)
    library, sessions = opened(world)
    id = sent(library, sessions["same"])
    with pytest.raises(au.Refused, match="^Lamp test ended with status 4.$"):
        run(library, id, SCALE, "lamp-test", "glow-test")
    kept = load(library, id)
    assert kept.record[-1]["mechanisms"] == ["Text audit", "Glow test"] and {one["mechanism"] for one in kept.parts} == {SCALE, "glow-test"}
    with pytest.raises(au.Refused, match="^Lamp test ended"):
        run(library, id, "lamp-test")
    assert load(library, id).record == kept.record, "a run that found nothing leaves no trace"


def test_a_program_that_changed_between_two_runs_is_refused(world):
    add(world)
    library, sessions = opened(world)
    id = sent(library, sessions["same"])
    run(library, id, "lamp-test")
    file_of(world).write_text(HEAD % "'differs': 5")
    with pytest.raises(au.Refused, match="changed since its first run"):
        run(library, id, "lamp-test")
    assert part(load(library, id), "lamp-test")["detail"]["differs"] == [1.1] * 40


def test_somebody_can_stop_a_program(world):
    add(world, body="import time; time.sleep(60)")
    library, sessions = opened(world)
    job = Told()
    job.stop = threading.Event()
    threading.Timer(0.3, job.stop.set).start()
    with pytest.raises(au.Refused, match="Somebody stopped Lamp test"):
        run(library, sent(library, sessions["same"]), "lamp-test", job=job)


def test_a_run_tells_which_program_works_and_what_the_others_found(world):
    add(world)
    library, sessions = opened(world)
    job = Told()
    run(library, sent(library, sessions["same"]), SCALE, "lamp-test", job=job)
    said, view = next((said, view) for said, view in job.heard if "Lamp test" in said)
    assert said == "Running Lamp test" and view["found"].keys() == {SCALE} and view["total"] == 0, "it says nothing before it ends"
    assert job.view["found"].keys() == {SCALE, "lamp-test"} and job.view["stage"] == "done"


def test_a_program_hears_the_model_as_the_config_spells_it(world):
    """The name in a session comes from a file, so it could read like an option of the program."""
    add(world, models=["maker/model-x", "vendor/model-x"], body="import os, sys\nopen(os.path.join(os.path.dirname(__file__), 'seen'), 'a').write(' '.join(sys.argv[1:-1]) + '|')\n" + HEAD % "'differs': 1")
    library, _ = opened(world)
    for claimed in ("--x=y/model-x", "vendor/model-x"):
        run(library, chat(library, claimed_model=claimed), "lamp-test")
    assert file_of(world).with_name("seen").read_text() == "maker/model-x|" * 2 + "vendor/model-x|" * 2, "each run calls it twice, and the same name goes first"


def test_a_program_never_gets_a_word_about_the_host_or_the_request(world):
    add(world, body="import json, os, sys\nopen(os.path.join(os.path.dirname(__file__), 'seen'), 'a').write(open(sys.argv[-1]).read() + repr(sys.argv))\n" + HEAD % "'differs': 1",
        needs=["text", "prompt", "request", "prompt_count", "response_count"])
    library, sessions = opened(world)
    kept = run(library, sent(library, sessions["same"], prompt="Name one thing.", settings={"temperature": 0.7}), "lamp-test")
    seen = file_of(world).with_name("seen").read_text()
    assert all(word in seen for word in ("vendor/model-x", "Name one thing.", "0.7", kept.responses[0]["response"]))
    assert not any(word in seen for word in ("Alpha", kept.id, sessions["same"].id, "digest", "0.000", "Trusted"))


# the end -----------------------------------------------------------------------------------
def test_the_report_keeps_the_line_of_each_mechanism(world):
    add(world, says="'differs': 1.5")
    add(world, id="glow-test", share=0.2)
    library, sessions = opened(world)
    book, reports = au.Authentications(library.home), Reports(library.home)
    kept = run(library, sent(library, sessions["other"], 60), SCALE, "lamp-test")
    report = reports.load(book.end(kept.id, DIFFERS, reports, {"lamp-test": "Lamp test", "glow-test": "Glow test"}))
    assert report["authentication"]["lines"] == together.lines({"Text audit": 0.3, "Lamp test": 0.5, "Glow test": 0.2}, 20.0), "also of one that never ran"
    assert report["outcome"] == DIFFERS and report["answers"] == kept.leading["answers"] < 60 and intact(report)
    assert {one["mechanism"] for one in report["mechanisms"]} == {SCALE, "lamp-test"}


def test_the_report_of_the_text_audit_alone_holds_what_it_held_before(world):
    library, sessions = opened(world)
    book, reports = au.Authentications(library.home), Reports(library.home)
    kept = run(library, sent(library, sessions["other"]))
    assert reports.load(book.end(kept.id, DIFFERS, reports))["authentication"].keys() == {"id", "record", "held_back"}


def test_a_seed_that_the_buyer_sent_reaches_a_program_that_needs_it(world):
    write_jsonl(world / "runs" / "seeded.jsonl", [{**line(q, "Lamp", ts=1000.0 + n), "settings": {"seed": 100 + n}} for n, q in enumerate(WIDE[:12])])
    add(world, needs=["seed"], says="'differs': line['seed'] / 100")
    library, sessions = opened(world)
    out = load(library, sent(library, sessions["same"]))
    assert out.lines == {}, "no response there was asked for with a seed"
    turns = load_turns(sessions["seeded"])
    held = [{**copy, "settings": {"seed": 100 + at}} for at, copy in enumerate(au.copies(sessions["seeded"], turns, range(12)))]
    id = au.Authentications(library.home).open(sessions["seeded"], "Alpha", held, au.BY_HAND, 12, au.own_lines(library, sessions["seeded"], turns, held))
    assert part(run(library, id, "lamp-test"), "lamp-test")["detail"]["differs"][:3] == [1.0, 1.01, 1.02]
