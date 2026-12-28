"""Requests for an authentication. A buyer sends chosen responses, and somebody else finds out what they show."""
import dataclasses
import json
import random
import stat

import pytest

from conftest import line, write_jsonl
from helpers import WIDE, Source, wide_reference
from oiv import authentication as au
from oiv.evidence import Rule
from oiv.references import folder
from oiv.reports import Reports, intact
from oiv.sessions.opencode import Exchange, Part, Step
from oiv.sessions.probe_runs import Session, load_turns
from oiv.verify import MATCH, SCALE, UNCLEAR
from test_verifying import Told, opened, world  # noqa: F401  (the fixture is used by name)


def held(library, session):
    return set(library.choices(session, {t.question for t in load_turns(session)})[0].reference.questions)


def sent(library, session, count=au.USUAL, seed="a", how=au.AT_RANDOM):
    """The id of a request that holds a pick of a session's responses."""
    turns = load_turns(session)
    offers = au.offers(session, turns, held(library, session))
    picked = au.draw(offers, count, seed)
    return au.Authentications(library.home).open(session, "Alpha", au.copies(session, turns, picked), how, len(offers))


def more(library, session, id, count, seed="b"):
    book, turns = au.Authentications(library.home), load_turns(session)
    there = {response["index"] for response in book.load(id).responses}
    offers = [offer for offer in au.offers(session, turns, held(library, session)) if offer.index not in there]
    book.send(id, au.copies(session, turns, au.draw(offers, count, seed)), au.AT_RANDOM, len(offers))


def run(library, id, *mechanisms, job=None):
    book = au.Authentications(library.home)
    au.run(library, book, id, set(mechanisms or {SCALE}), job or Told())
    return book.load(id)


# what a pick takes ------------------------------------------------------------------------
def test_a_pick_takes_one_response_to_each_prompt_before_a_second_one(world):
    library, sessions = opened(world)
    turns = load_turns(sessions["same"])
    offers = au.offers(sessions["same"], turns, set(WIDE))
    picked = au.draw(offers, 60, "seed")
    prompts = [turns[index].question for index in picked]
    assert len(set(picked)) == 60 and set(prompts[:50]) == set(WIDE) and len(set(prompts[50:])) == 10
    assert au.draw(offers, 60, "seed") == picked != au.draw(offers, 60, "another")
    assert au.draw(offers, 10_000, "seed") != sorted(au.draw(offers, 10_000, "seed")) and len(au.draw(offers, 10_000, "seed")) == len(offers) == 400


def test_a_pick_starts_with_the_prompts_something_can_read():
    offers = [au.Offer(n, f"q{n}", "one-word", known=n % 5 == 0) for n in range(50)]
    picked = au.draw(offers, 12, "seed")
    assert {index for index in picked[:10]} == set(range(0, 50, 5)) and all(index % 5 for index in picked[10:])


def test_a_pick_of_messages_takes_one_of_each_kind_in_turn():
    offers = [au.Offer(n, kind, kind, known=False) for n, kind in enumerate(["text"] * 20 + ["code"] * 3 + ["tools"] * 3)]
    kinds = [offers[index].kind for index in au.draw(offers, 9, "seed")]
    assert all(set(kinds[at:at + 3]) == {"text", "code", "tools"} for at in (0, 3, 6))


def test_a_failed_prompt_is_not_offered(world):
    write_jsonl(world / "runs" / "flaky.jsonl", [line(WIDE[0], "Lamp"), line(WIDE[1], "", status=502), line(WIDE[2], "Rope")])
    library, sessions = opened(world)
    assert [offer.index for offer in au.offers(sessions["flaky"], load_turns(sessions["flaky"]), set(WIDE))] == [0, 2]


def step(*parts, **more):
    return Step(**{"index": 0, "ts": 5.0, "seconds": 2.0, "model": "vendor/model-x", "router": "openrouter", "finish": "stop", "input": 10, "cache_read": 0,
                   "cache_write": 0, "output": 20, "reasoning": 0, "cost": 0.0123, "parts": list(parts), **more})


MESSAGES = [Exchange(0, 1.0, "How long does dough rest?", [step(Part("text", "One hour."))]),
            Exchange(1, 2.0, "Fix the file.", [step(Part("tool", "", name="read", status="completed", input='{"path": "a"}', output="b"), finish="tool-calls"),
                                              step(Part("text", "I fixed it."))]),
            Exchange(2, 3.0, "Write a loop.", [step(Part("reasoning", "Easy."), Part("text", "Here:\n```python\nfor x in y: pass\n```"))]),
            Exchange(3, 4.0, "Hello?", [step(error="no answer")]),
            Exchange(4, 5.0, "Still there?", [])]


def message_session(**more):
    return Session(**{"id": "s1", "source": "code", "path": None, "tag": None, "route": "ses_1", "route_info": None, "claimed_model": "vendor/model-x",
                      "via": "openrouter", "questions": None, "settings": {}, "kind": "opencode", "started": 1.0, **more})


def test_the_messages_of_a_coding_session_are_offered_by_what_the_model_did():
    offers = au.offers(message_session(), MESSAGES, set())
    assert [(offer.index, offer.kind, offer.known) for offer in offers] == [(0, "text", False), (1, "tools", False), (2, "code", False)], \
        "a message without a response is not offered"


def test_the_copy_of_a_message_holds_what_was_said_and_done_and_nothing_of_who_was_paid():
    text, tools, code = au.copies(message_session(), MESSAGES, [0, 1, 2])
    assert (text["prompt"], text["response"], text["kind"]) == ("How long does dough rest?", "One hour.", "text")
    assert tools["response"] == "I fixed it." and [part["name"] for part in tools["steps"][0]["parts"]] == ["read"]
    assert code["steps"][0]["parts"][0]["text"] == "Easy."
    assert "0.0123" not in json.dumps([text, tools, code]) and "openrouter" not in json.dumps([text, tools, code])
    assert au.steps(tools)[0].parts[0].name == "read" and au.steps(tools)[1].parts[0].text == "I fixed it."


def test_a_message_that_another_model_answered_is_not_offered():
    mixed = [Exchange(0, 1.0, "Hello", [step(Part("text", "Hi."), model="vendor/other")]),
             Exchange(1, 1.0, "Hello", [step(Part("text", "Hi.")), step(Part("text", "Hi."), model="vendor/other")]),
             Exchange(2, 1.0, "Hello", [step(Part("text", "Hi"), finish="")])]
    assert au.offers(message_session(), mixed, set()) == [], "the last one is still being written"


# sending -----------------------------------------------------------------------------------
def test_a_pick_counts_as_made_at_random_only_when_oiv_would_have_made_it(world):
    library, sessions = opened(world)
    session, turns = sessions["same"], load_turns(sessions["same"])
    known = au.known(library, session, turns)
    usual = au.draw(au.offers(session, turns, known), 30, session.id)
    drawn, how, of = au.sending(session, turns, known, sorted(usual))
    assert (how, of) == (au.AT_RANDOM, 400) and [copy["index"] for copy in drawn] == usual, "in the order of the draw"
    other = [*usual[1:], next(n for n in range(400) if n not in usual)]
    by_hand, how, of = au.sending(session, turns, known, other)
    assert (how, of) == (au.BY_HAND, 400) and [copy["index"] for copy in by_hand] == sorted(other)


def test_the_next_pick_leaves_out_what_went_before(world):
    library, sessions = opened(world)
    session, turns = sessions["same"], load_turns(sessions["same"])
    known = au.known(library, session, turns)
    first = [copy["index"] for copy in au.sending(session, turns, known, range(50))[0]]
    left = [offer for offer in au.offers(session, turns, known) if offer.index not in first]
    second, how, of = au.sending(session, turns, known, au.draw(left, 40, session.id), before=first)
    assert how == au.AT_RANDOM and of == 350 and not set(first) & {copy["index"] for copy in second}


def test_a_place_the_session_does_not_hold_is_refused(world):
    write_jsonl(world / "runs" / "flaky.jsonl", [line(q, "Lamp") for q in WIDE[:12]] + [line(WIDE[12], "", status=502)])
    library, sessions = opened(world)
    session, turns = sessions["flaky"], load_turns(sessions["flaky"])
    for chosen in ([*range(10), 12], [*range(10), 99], [*range(10), -1]):
        with pytest.raises(au.Refused, match="does not hold"):
            au.sending(session, turns, set(), chosen)


def test_a_request_keeps_copies_that_only_its_owner_can_read(world):
    library, sessions = opened(world)
    id = sent(library, sessions["same"], 20)
    path = library.home.place("authentications", f"{id}.json")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    kept, turns = au.Authentications(library.home).load(id), load_turns(sessions["same"])
    assert kept.state == au.OPEN and kept.model == "vendor/model-x" and len(kept.responses) == 20
    for response in kept.responses:
        turn = turns[response["index"]]
        assert (response["prompt"], response["response"], response["question"]) == (turn.prompt or "", turn.answer, turn.question)
    assert kept.record == [{"did": "sent", "at": kept.at, "count": 20, "of": 400, "how": au.AT_RANDOM, "digest": kept.record[0]["digest"]}]


def test_what_the_authenticator_gets_names_no_host_and_no_price(world):
    library, sessions = opened(world)
    kept = json.loads(library.home.place("authentications", f"{sent(library, sessions['same'], 20)}.json").read_text())
    buyer = kept.pop("buyer")
    assert buyer["host"] == "Alpha" and buyer["session"] == sessions["same"].id
    left = json.dumps(kept)
    assert "Alpha" not in left and sessions["same"].id not in left and "msat" not in left and "resp-" not in left and "provider" not in left


@pytest.mark.parametrize("count, said", [(9, "at least 10"), (0, "at least 10")])
def test_too_few_responses_are_refused(world, count, said):
    library, sessions = opened(world)
    with pytest.raises(au.Refused, match=said):
        sent(library, sessions["same"], count)
    assert au.Authentications(library.home).all() == []


def test_one_sending_holds_no_more_than_the_most(world):
    library, sessions = opened(world)
    turns = load_turns(sessions["same"])
    with pytest.raises(au.Refused, match=f"at most {au.MOST}"):
        au.Authentications(library.home).open(sessions["same"], "Alpha", au.copies(sessions["same"], turns, range(au.MOST + 1)), au.AT_RANDOM, 400)


def test_a_response_is_sent_once(world):
    library, sessions = opened(world)
    book, turns = au.Authentications(library.home), load_turns(sessions["same"])
    id = book.open(sessions["same"], "Alpha", au.copies(sessions["same"], turns, range(10)), au.BY_HAND, 400)
    book.ask(id, 10)
    with pytest.raises(au.Refused, match="already"):
        book.send(id, au.copies(sessions["same"], turns, range(5, 15)), au.BY_HAND, 390)
    with pytest.raises(au.Refused, match="twice"):
        book.open(sessions["same"], "Alpha", au.copies(sessions["same"], turns, [1] * 10), au.BY_HAND, 400)


def test_a_file_that_somebody_broke_is_passed_over(world):
    library, sessions = opened(world)
    book, id = au.Authentications(library.home), sent(library, sessions["same"], 20)
    for name, text in (("broken", "{"), ("list", "[]"), ("empty", "{}"), ("older", json.dumps({"format": "oiv-authentication/0", "id": "older"}))):
        library.home.write(library.home.place("authentications", f"{name}.json"), text)
    whole = json.loads(book.path(id).read_text())
    for name, change in (("too-late", {"at": 10 ** 400}), ("odd-sent", {"sent": [["x"]]}), ("odd-record", {"record": "x"}), ("odd-buyer", {"buyer": 3}), ("nothing-sent", {"sent": []})):
        library.home.write(book.path(name), json.dumps({**whole, "id": name, **change}))
    ran = {"did": "ran", "mechanisms": ["Text audit"], "read": 20, "of": 20, "before": 0.0, "after": 4.5, "outcome": "unclear"}
    for at, step in enumerate(({"did": "dance"}, {"did": "asked"}, {"did": "asked", "count": "-3"}, {"did": "asked", "count": 0}, {"did": "asked", "count": True},
                               {"did": "ended"}, {"did": "ended", "outcome": "<b>great</b>"}, {"did": "ended", "outcome": ["match"]}, {**ran, "mechanisms": "Text audit"},
                               {**ran, "after": "far"}, {**ran, "read": -1}, {**whole["record"][0], "count": 0, "how": "by a friend"})):
        library.home.write(book.path(f"odd-step{at}"), json.dumps({**whole, "id": f"odd-step{at}", "record": [*whole["record"], {"at": 1.0, **step}]}))
    assert [one.id for one in book.all()] == [id] and book.load("../../etc/passwd") is None and book.load("none") is None
    for name, step in (("sound", ran), ("of-notes", {**ran, "after": None}), ("waits", {"did": "asked", "count": 5})):
        library.home.write(book.path(name), json.dumps({**whole, "id": name, "record": [*whole["record"], {"at": 1.0, **step}]}))
        assert book.load(name).record[-1]["did"] == step["did"], name


# what can be read ---------------------------------------------------------------------------
def test_each_mechanism_says_how_many_of_the_responses_it_can_read(world):
    library, sessions = opened(world)
    kept = run(library, sent(library, sessions["same"], 20))
    offered = {offer.choice.mechanism.id: offer.reads for offer in au.mechanisms(library, kept)}
    assert offered == {"token-count": 20, "first-token": 20, SCALE: 20}
    assert kept.parts[0]["answers"] == 20, "it read as many as it said"


def test_a_prompt_the_reference_does_not_hold_is_read_by_nothing(world):
    write_jsonl(world / "runs" / "own.jsonl", [line(f"t1-own{n}", "Lamp", ts=1000.0 + n) for n in range(6)] + [line(q, "Lamp", ts=2000.0) for q in WIDE[:6]])
    library, sessions = opened(world)
    turns = load_turns(sessions["own"])
    id = au.Authentications(library.home).open(sessions["own"], "Alpha", au.copies(sessions["own"], turns, range(12)), au.BY_HAND, 12)
    assert {offer.reads for offer in au.mechanisms(library, au.Authentications(library.home).load(id)) if offer.choice.mechanism.id == SCALE} == {6}


def test_messages_are_read_by_no_mechanism_that_compares_with_a_reference(world):
    library, _ = opened(world)
    messages = [Exchange(n, 1.0, f"Message {n}", [step(Part("text", "Yes."))]) for n in range(12)]
    book = au.Authentications(library.home)
    id = book.open(message_session(), "Beta", au.copies(message_session(), messages, range(12)), au.AT_RANDOM, 12)
    offered = au.mechanisms(library, book.load(id))
    assert offered and all(offer.reads == 0 for offer in offered)
    with pytest.raises(au.Refused, match="none of these responses"):
        au.run(library, book, id, {SCALE}, Told())


# the runs --------------------------------------------------------------------------------------
def test_more_responses_go_on_where_the_pointer_stood(world):
    library, sessions = opened(world)
    id = sent(library, sessions["same"], 20)
    first = run(library, id)
    assert first.outcome == UNCLEAR and first.fresh == 0
    au.Authentications(library.home).ask(id, 60)
    assert au.Authentications(library.home).load(id).state == au.ASKED
    more(library, sessions["same"], id, 60)
    between = au.Authentications(library.home).load(id)
    assert between.state == au.OPEN and between.fresh == 60 and len(between.responses) == 80
    second = run(library, id)
    way, on = (kept.parts[0]["detail"]["trail"] for kept in (first, second))
    assert len(way) == 20 and on[:20] == way and len(on) > 20 and second.fresh == 0
    assert [entry["did"] for entry in second.record] == ["sent", "ran", "asked", "sent", "ran"]
    assert (second.record[1]["before"], second.record[1]["after"]) == (0.0, way[-1]) and (second.record[4]["before"], second.record[4]["after"]) == (way[-1], on[-1])


def test_a_line_that_was_reached_stays_reached(world):
    library, sessions = opened(world)
    id = sent(library, sessions["other"], 40)
    first = run(library, id)
    assert first.outcome == "differs"
    book = au.Authentications(library.home)
    with pytest.raises(au.Refused, match="enough"):
        book.ask(id, 20)
    assert run(library, id).parts[0]["detail"]["trail"] == first.parts[0]["detail"]["trail"]


def test_the_same_responses_are_read_the_same_way_in_every_request(world):
    library, sessions = opened(world)
    one, two, other = (run(library, sent(library, sessions["same"], 30, seed)) for seed in ("a", "a", "b"))
    assert one.id != two.id and one.parts[0]["detail"] == two.parts[0]["detail"] and one.parts[0]["detail"]["seed"] != other.parts[0]["detail"]["seed"]


def test_mechanisms_can_be_added_one_after_another(world):
    library, sessions = opened(world)
    id = sent(library, sessions["same"], 20)
    assert [part["method"] for part in run(library, id, "token-count").parts] == ["token-count"]
    both = run(library, id, SCALE)
    assert {part["method"] for part in both.parts} == {"token-count", SCALE}
    assert [entry.get("mechanisms") for entry in both.record] == [None, ["Token count"], ["Text audit"]]
    assert both.record[1]["after"] is None and both.record[2]["after"] == both.parts[-1]["value"], "a note moves no pointer"


def test_the_first_run_fixes_the_line(world):
    library, sessions = opened(world)
    id = sent(library, sessions["same"], 40)
    library.set_mark(SCALE, SCALE, 30.0)
    first = run(library, id)
    library.set_mark(SCALE, SCALE, 10.0)
    assert first.leading["mark"] == 30.0 and run(library, id).leading["mark"] == 30.0, "a line that moves with the pointer keeps no promise"
    assert run(library, sent(library, sessions["same"], 40)).leading["mark"] == 10.0


def test_responses_that_come_in_during_a_run_are_not_taken_as_read(world):
    library, sessions = opened(world)
    book, id = au.Authentications(library.home), sent(library, sessions["same"], 20)
    book.ask(id, 20)

    class Slow(Told):
        def tell(self, said=None, **view):
            super().tell(said, **view)
            if view.get("stage") == "loading":
                more(library, sessions["same"], id, 20)

    with pytest.raises(au.Refused, match="during the run"):
        run(library, id, job=Slow())
    assert book.load(id).fresh == 40 and run(library, id).fresh == 0


def test_the_first_run_fixes_what_the_responses_are_compared_with(world):
    library, sessions = opened(world)
    id = sent(library, sessions["same"], 20)
    run(library, id)
    folder.save(wide_reference(honest=3, seed=12), world / "references" / "model-x")
    library, _ = opened(world)
    with pytest.raises(au.Refused, match="compares with other responses now"):
        run(library, id)
    au.Authentications(library.home).end(id, UNCLEAR, Reports(library.home))


# the end ---------------------------------------------------------------------------------------
def test_the_rule_decides_and_a_person_can_only_hold_it_back(world):
    library, sessions = opened(world)
    book, reports = au.Authentications(library.home), Reports(library.home)
    id = sent(library, sessions["other"], 40)
    assert run(library, id).outcome == "differs"
    with pytest.raises(au.Refused, match="evidence"):
        book.end(id, MATCH, reports)
    report = reports.load(book.end(id, "differs", reports))
    kept = book.load(id)
    assert kept.state == au.DONE and kept.report == report["id"] and report["outcome"] == "differs" and intact(report)
    assert report["host"] == "Alpha" and report["session"]["id"] == sessions["other"].id and report["total"] == 40
    for act in (lambda: book.ask(id, 10), lambda: book.end(id, UNCLEAR, reports), lambda: au.run(library, book, id, {SCALE}, Told()),
                lambda: more(library, sessions["other"], id, 10)):
        with pytest.raises(au.Refused, match="ended"):
            act()


def test_a_result_can_be_held_back(world):
    library, sessions = opened(world)
    book, reports = au.Authentications(library.home), Reports(library.home)
    id = sent(library, sessions["other"], 40)
    run(library, id)
    report = reports.load(book.end(id, UNCLEAR, reports))
    assert report["outcome"] == UNCLEAR and report["authentication"]["held_back"] == "differs"
    assert report["mechanisms"][0]["outcome"] == "differs", "the report still says what the mechanism found"


def test_a_request_can_end_without_a_run(world):
    library, sessions = opened(world)
    book, reports = au.Authentications(library.home), Reports(library.home)
    report = reports.load(book.end(sent(library, sessions["same"], 20), UNCLEAR, reports))
    assert report["outcome"] == UNCLEAR and report["mechanisms"] == [] and report["answers"] == 0 and report["authentication"]["held_back"] is None


def test_a_report_tells_how_the_result_came_about_and_holds_no_text(world):
    library, sessions = opened(world)
    book, reports = au.Authentications(library.home), Reports(library.home)
    id = sent(library, sessions["same"], 20)
    run(library, id)
    book.ask(id, 180)
    more(library, sessions["same"], id, 180)
    kept = run(library, id)
    report = reports.load(book.end(id, kept.outcome, reports))
    about = report["authentication"]
    assert about["id"] == id and [entry["did"] for entry in about["record"]] == ["sent", "ran", "asked", "sent", "ran", "ended"]
    assert about["record"][-1] == {"did": "ended", "at": about["record"][-1]["at"], "outcome": kept.outcome}
    text = json.dumps(report)
    assert not any(json.dumps(response["response"]) in text for response in kept.responses if len(response["response"]) > 12) and '"prompt"' not in text


def test_the_newest_request_of_a_session_is_found_and_can_be_forgotten(world):
    library, sessions = opened(world)
    book = au.Authentications(library.home)
    first, second = sent(library, sessions["same"], 20), sent(library, sessions["same"], 30)
    other = sent(library, sessions["other"], 20)
    assert {one.id for one in book.all()} == {first, second, other} and book.of(sessions["same"].id).id == second
    book.forget(second), book.forget(first)
    assert book.of(sessions["same"].id) is None and [one.id for one in book.all()] == [other]


def test_a_run_tells_how_far_it_has_come(world):
    library, sessions = opened(world)
    job = Told()
    run(library, sent(library, sessions["same"], 30), job=job)
    told = [view for _, view in job.heard if view.get("stage") == "judging"]
    assert [len(view["found"][SCALE][0]["detail"]["trail"]) for view in told][:3] == [1, 2, 3] and all(view["total"] == 30 for view in told)


def test_how_many_more_responses_a_match_takes_on_average():
    # A place that spreads evenly adds 0.271 points on average, so the 20 points to the line take about 74 responses.
    assert au.needed(0.0, 20.0) == 74 and au.needed(14.2, 20.0) == 22 and au.needed(19.9, 20.0) == 1
    assert au.fewest(20.0) == 22 and au.fewest(10.0) == 11


def test_as_many_more_as_somebody_should_ask_for_are_enough_for_most_honest_hosts():
    rule, chance = Rule(), random.Random(3)

    def arrives(position: float, count: int) -> bool:
        for _ in range(count):
            position += rule.points(1.0 - chance.random())
            if abs(position) >= 20:
                break
        return position >= 20

    for position in (0.0, 5.0, 15.0):
        more = au.worth(position, 20.0)
        assert more % 10 == 0 and more >= au.needed(position, 20.0) and sum(arrives(position, more) for _ in range(1000)) > 800


def test_a_copy_reads_as_the_turn_it_came_from(world):
    library, sessions = opened(world)
    turns = load_turns(sessions["same"])
    copy = au.copies(sessions["same"], turns, [7])[0]
    again = au.turn(json.loads(json.dumps(copy)))
    for name in ("index", "question", "answer", "settings", "ok", "prompt_tokens", "completion_tokens", "first_token"):
        assert getattr(again, name) == getattr(turns[7], name), name
    assert dataclasses.replace(again, prompt=None).prompt is None
