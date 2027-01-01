"""The report of an authentication. A buyer sent the responses, and somebody else ended it with a result."""
import html
import json
import re
from pathlib import Path

import pytest

from conftest import DECOY_SECRETS, PLAIN_SECRETS, build_audit_world, press
from oiv import authentication as au
from oiv import behind
from oiv.reports import seal
from oiv.sessions.probe_runs import load_turns
from oiv.studio import words as studio_words
from oiv.studio.pages.reports import GONE
from studio_kit import page, part, session_id, start, words
from test_page_reports import AUDIT, COUNT, ODD, OLDER, REPORT, SCALE, TAG, bare, evidence, keep, line, plain, rows, table, write  # noqa: F401  (bare is a fixture)
from test_verifying import Told

STORY = "How this result came about"
DIFFERS, MATCHES, OPEN = "fp8_other2", "wl_node_same0", "wl_node_same1"  # sessions. 100 responses of the last one say too little
BY_HAND = "picked these responses by hand. A pick by hand can make an honest host look different."


@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    """The studio of an admin. A test sends the responses it needs itself, and none may change a session."""
    return start(build_audit_world(tmp_path_factory.mktemp("desk"), wide=True), admin=True)


def book(client) -> au.Authentications:
    return au.Authentications(client.app.state.studio.home)


def send(client, route: str = DIFFERS, count: int = 100, chosen=None, id: str = "") -> str:
    """Sends responses of a session and returns the request's id. OIV draws them, unless `chosen` names their places. With `id`
    the authenticator asked for them."""
    studio, requests = client.app.state.studio, book(client)
    session = studio.workspace.session(session_id(client, "audit1", route))
    turns = load_turns(session)
    known = au.known(studio.library, session, turns)
    before = [copy["index"] for copy in requests.load(id).responses] if id else []
    left = [offer for offer in au.offers(session, turns, known) if offer.index not in before]
    copies, how, of = au.sending(session, turns, known, au.draw(left, count, session.id) if chosen is None else chosen, before)
    if not id:
        return requests.open(session, "Alpha", copies, how, of)
    requests.ask(id, count)
    requests.send(id, copies, how, of)
    return id


def run(client, id: str, *mechanisms: str) -> str:
    au.run(client.app.state.studio.library, book(client), id, set(mechanisms or ["text-audit"]), Told())
    return id


def end(client, id: str, outcome: str = "") -> dict:
    """Ends a request with what the evidence says, or with `outcome`, and returns its report."""
    reports = client.app.state.studio.reports
    return reports.load(book(client).end(id, outcome or book(client).load(id).outcome, reports))


def shown(client, kept: dict, more: str = "") -> str:
    return page(client, f"/reports/{kept['id']}{more}")


def verdict(text: str) -> str:
    return words(part(text, "Result"))


def fold(text: str) -> str:
    return words(re.search(r'(?s)<details class="box how"[^>]*>.*?</details>', text)[0])


def story(text: str) -> list[tuple[str, str]]:
    """The steps a page tells, each with its time."""
    if f'aria-label="{STORY}"' not in text:
        return []
    steps = re.findall(r"(?s)<li[ >].*?</li>", part(text, STORY))
    return [tuple(words(span) for span in re.findall(r"(?s)<span[ >].*?</span>", step)) for step in steps]


def told(text: str) -> list[str]:
    return [sentence for _, sentence in story(text)]


def way(kept: dict) -> list[float]:
    return next(one for one in kept["mechanisms"] if one["method"] == "text-audit")["detail"]["trail"]


def points(kept: dict) -> list[float]:
    """What each response of the reading added."""
    trail = way(kept)
    return [after - before for before, after in zip([0.0, *trail], trail)]


# how it came about ----------------------------------------------------------------------------
def test_the_page_tells_every_step_with_its_time(desk):
    id = run(desk, send(desk, OPEN))
    kept = end(desk, run(desk, send(desk, OPEN, 50, id=id)))
    text = shown(desk, kept)
    assert story(text) == [(step["at"], step["text"]) for step in studio_words.history(kept["authentication"]["record"])]
    assert told(text) == [
        "The buyer sent 100 of 440 responses, picked at random.",
        f"The authenticator ran Text audit on 100 responses. The pointer moved from 0.0 to {studio_words.points(kept['authentication']['record'][1]['after'])} points.",
        "The authenticator asked for 50 more responses.", "The buyer sent 50 more, picked at random.",
        f"The authenticator ran Text audit on 120 of 150 responses. The pointer moved from {studio_words.points(kept['authentication']['record'][1]['after'])} "
        f"to {studio_words.points(way(kept)[-1])} points.",
        "The authenticator sent the result Matches."]
    assert all(re.fullmatch(r"\d{1,2} [A-Z][a-z]{2}, \d\d:\d\d", at) for at, _ in story(text))
    assert not re.search(r"\bdB\b|decibans?", words(text))


def test_the_steps_stand_between_the_result_and_the_mechanisms(desk):
    text = shown(desk, end(desk, run(desk, send(desk))))
    places = [text.index(piece) for piece in ('<section class="verdict"', f'aria-label="{STORY}"', '<section class="box evidence"', '<table class="beside">')]
    assert places == sorted(places) and words(part(text, STORY)).startswith(STORY)
    assert "<ol" in part(text, STORY), "the order counts"


def test_a_report_that_came_about_another_way_tells_no_steps(desk, bare):
    press(desk, session_id(desk, "audit1", "fp8_other4"))
    bare.app.state.studio.owner = True
    for client, kept in ((desk, desk.app.state.studio.reports.all()[0]), (bare, {"id": keep(bare)}), (bare, {"id": write(bare, OLDER)})):
        text = shown(client, kept)
        assert not story(text) and not re.search("[Bb]uyer|uthenticat", words(text))


# each response ----------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def twice(desk):
    """The report of a request whose buyer sent responses twice, with the request."""
    id = run(desk, send(desk, OPEN))
    kept = end(desk, run(desk, send(desk, OPEN, 50, id=id)))
    return kept, book(desk).load(id)


def test_every_response_opens_from_the_copies_with_the_points_it_added(desk, twice):
    kept, request = twice
    steps, copies = points(kept), request.turns()
    assert len(steps) == 120 and sum(steps) == pytest.approx(way(kept)[-1])
    for count, (step, copy) in enumerate(zip(steps, copies), start=1):
        said = words(page(desk, f"/reports/{kept['id']}/responses/{count}"))
        assert f"Response {count} of 120" in said and f"{studio_words.points(step)} points" in said, count
        assert " ".join(copy.prompt.split()) in said and " ".join(copy.answer.split()) in said, count
        assert re.search(r"The real model (said this in \d+ of|never said this in) 40 responses|of the real model's own 40 responses look", said), said


def test_the_table_lists_the_copies_in_the_order_they_were_read(desk, twice):
    kept, request = twice
    text = page(desk, f"/reports/{kept['id']}/responses")
    listed = [[words(cell) for cell in re.findall(r"(?s)<t[hd][ >].*?</t[hd]>", row)] for row in re.findall(r"(?s)<tr.*?</tr>", text)]
    assert listed[0] == ["Response", "Prompt", "This host", "Points", "Pointer"] and len(listed) == 121
    for count, (row, copy) in enumerate(zip(listed[1:], request.turns()), start=1):
        assert row[0] == str(count) and row[3:] == [studio_words.points(points(kept)[count - 1]), studio_words.points(way(kept)[count - 1])]
        assert copy.prompt.startswith(row[1].rstrip("\u2026")) and " ".join(copy.answer.split()).startswith(row[2].rstrip("\u2026"))
        assert f'data-response="{count}" href="/reports/{kept["id"]}?response={count}"' in text


def test_without_a_script_the_page_itself_opens_a_response_and_marks_it(desk, twice):
    kept, request = twice
    text, copy = shown(desk, kept, "?response=110"), request.turns()[109]
    assert "Response 110 of 120" in words(text) and " ".join(copy.answer.split()) in words(text)
    mark, drawn = re.search(r'<circle class="scale-mark" cx="([\d.]+)"', text), re.search(r'data-left="([\d.]+)" data-step="([\d.]+)"', text)
    assert float(mark[1]) == pytest.approx(float(drawn[1]) + 110 * float(drawn[2]), abs=0.6), "the page rounds the width of a step to two digits"


def test_a_reading_of_copies_is_made_again_once_however_many_responses_are_opened(desk, monkeypatch):
    kept, made, real = end(desk, run(desk, send(desk))), [], behind.steps
    monkeypatch.setattr(behind, "steps", lambda *a, **k: made.append(1) or real(*a, **k))
    for count in (1, 2, 3, 2):
        page(desk, f"/reports/{kept['id']}/responses/{count}")
    page(desk, f"/reports/{kept['id']}/responses")
    assert len(made) == 1


def test_a_reading_of_copies_leaves_out_the_honest_run_that_the_first_one_left_out(desk, monkeypatch):
    """The buyer's session can be an honest run of the reference itself, and OIV compares no run with itself."""
    kept, left_out, real = end(desk, run(desk, send(desk))), [], behind.steps
    monkeypatch.setattr(behind, "steps", lambda reference, detail, turns, exclude=None: left_out.append(exclude) or real(reference, detail, turns, exclude))
    page(desk, f"/reports/{kept['id']}/responses/1")
    assert left_out == [desk.app.state.studio.workspace.session(kept["session"]["id"]).digest] != [""]


def test_the_responses_open_although_their_session_is_gone(tmp_path):
    client = start(build_audit_world(tmp_path / "own", wide=True), admin=True)
    kept = end(client, run(client, send(client)))
    (tmp_path / "own" / "runs" / "audit1" / f"{DIFFERS}.jsonl").unlink()
    assert "Response 1 of" in words(page(client, f"/reports/{kept['id']}/responses/1"))


def test_a_request_that_is_gone_leaves_the_scale_and_says_so(desk):
    id = run(desk, send(desk))
    kept = end(desk, id)
    book(desk).forget(id)
    assert words(page(desk, f"/reports/{kept['id']}/responses/1")) == GONE
    text, listed = shown(desk, kept, "?response=1"), page(desk, f"/reports/{kept['id']}/responses")
    assert GONE in words(text) and '<svg class="scale"' in text and story(text)
    assert "Prompt" not in words(listed) and listed.count("<tr>") == len(way(kept)) + 1


def altered(client, id: str, change) -> None:
    """Changes the copies of a request by hand."""
    path = book(client).path(id)
    held = json.loads(path.read_text(encoding="utf-8"))
    for copy in held["sent"][0]:
        change(copy)
    path.write_text(json.dumps(held), encoding="utf-8")


@pytest.mark.parametrize("change", [
    {"response": "Something else altogether"}, {"response": 7}, {"response": ["a"]}, {"response": {}}, {"question": ["a"]}, {"question": 7}, {"question": {}},
    {"question": None}, {"settings": "x"}, {"settings": [1]}, {"response": None}], ids=str)
def test_copies_that_somebody_changed_stand_beside_no_points(desk, change):
    id = run(desk, send(desk))
    kept = end(desk, id)
    altered(desk, id, lambda copy: copy.update(change))
    assert words(page(desk, f"/reports/{kept['id']}/responses/1")) == GONE
    assert GONE in words(shown(desk, kept, "?response=1"))


def test_a_request_with_a_number_that_no_float_holds_breaks_no_page(desk):
    id = run(desk, send(desk))
    kept, path = end(desk, id), book(desk).path(id)
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "at": 10 ** 400}), encoding="utf-8")
    assert words(page(desk, f"/reports/{kept['id']}/responses/1")) == GONE
    assert GONE in words(shown(desk, kept, "?response=1"))


def rewritten(client, kept: dict, **changes) -> dict:
    """The report after somebody changed it and worked out a new seal."""
    whole = {**kept, **changes}
    client.app.state.studio.reports.path(kept["id"]).write_text(json.dumps({**whole, "seal": seal(whole)}), encoding="utf-8")
    return whole


@pytest.mark.parametrize("name", ["", "nothing", "../reports/x", TAG, 7, None, ["a"], {}])
def test_a_request_nobody_can_find_shows_no_response(desk, name):
    kept = end(desk, run(desk, send(desk)))
    rewritten(desk, kept, authentication={**kept["authentication"], "id": name})
    assert words(page(desk, f"/reports/{kept['id']}/responses/1")) == GONE
    rewritten(desk, kept, authentication=None)
    assert words(page(desk, f"/reports/{kept['id']}/responses/1")) == GONE, "nothing says which request it was"


def test_another_request_shows_no_response_beside_points_of_this_one(desk):
    kept, other = end(desk, run(desk, send(desk))), send(desk, OPEN)
    rewritten(desk, kept, authentication={**kept["authentication"], "id": other})
    assert words(page(desk, f"/reports/{kept['id']}/responses/1")) == GONE


# a result that was held back --------------------------------------------------------------------
@pytest.mark.parametrize("route, found", [(MATCHES, "Matches"), (DIFFERS, "Differs")])
def test_a_result_that_was_held_back_says_what_the_evidence_said(desk, route, found):
    kept = end(desk, run(desk, send(desk, route)), "unclear")
    text = shown(desk, kept)
    said = verdict(text)
    assert said.startswith(f"Can\u2019t tell The evidence said {found}. The authenticator held it back. Read {len(way(kept))} of 100 responses.")
    assert told(text)[-1] == f"The evidence said {found}. The authenticator held it back and sent Can\u2019t tell."
    assert table(text)[0] == ["Text audit", f"Enough after {len(way(kept))} responses, at {studio_words.points(way(kept)[-1])} points.", found], "the scale keeps what it found"
    for sentence in ("Enough after", "too little", "not enough", "ran out", "1 time in", "can miss"):
        assert sentence not in said, sentence
    assert "ran out" not in words(text) and "The evidence was not enough for either, or the authenticator held the result back." in fold(text)


def test_the_list_explains_a_result_that_was_held_back_too(desk, bare):
    end(desk, run(desk, send(desk)), "unclear")
    said = words(re.search(r'(?s)<div class="report-line report-head">.*?</div>', page(desk, "/reports"))[0])
    assert "Can\u2019t tell means the evidence was not enough for either, or the authenticator held the result back." in said
    keep(bare)
    said = words(re.search(r'(?s)<div class="report-line report-head">.*?</div>', page(bare, "/reports"))[0])
    assert "Can\u2019t tell means the responses ran out before the evidence was enough." in said and "held" not in said


# sentences that have to agree -----------------------------------------------------------------------
def test_a_note_that_read_more_responses_changes_no_count(desk):
    """The token count reads every response, and the scale stopped long before."""
    kept = end(desk, run(desk, run(desk, send(desk, MATCHES)), "token-count"))
    assert kept["answers"] == 100 and len(way(kept)) == 91
    text = shown(desk, kept)
    assert "Enough after 91 of 100 responses." in verdict(text) and "Read 91 responses" in words(evidence(text))
    assert "Enough after 91 responses" in table(text)[0][1] and "after 100" not in words(text)
    assert " 91 of 100 " in line(rows(page(desk, "/reports"))[kept["id"]])


def test_responses_that_came_after_the_last_run_did_not_run_out(desk):
    id = run(desk, send(desk, OPEN))
    text = shown(desk, end(desk, send(desk, OPEN, 50, id=id)))
    assert verdict(text).startswith("Can\u2019t tell The evidence was not enough for a result. Read 100 of 150 responses.")
    assert table(text)[0][1].startswith("The evidence was not enough for a result. The pointer stood at ") and "ran out" not in words(text)


def test_notes_alone_decide_nothing_and_nobody_says_you_chose_them(desk):
    kept = end(desk, run(desk, send(desk, OPEN, 20), "token-count"))
    text = shown(desk, kept)
    assert verdict(text).startswith("Can\u2019t tell Nothing that ran reads the responses themselves. What a host says about itself decides nothing. The seal"), \
        "a page that says so counts no response as read"
    assert "you chose" not in words(text) and told(text)[1] == "The authenticator ran Token count on 20 responses. It moves no pointer."
    assert re.search(r"Can\u2019t tell \d{1,2} \w+ \d{4}, ", line(rows(page(desk, "/reports"))[kept["id"]])), "the list counts none either"


def test_a_result_without_a_run_reads_well(desk):
    kept = end(desk, send(desk, OPEN, 20))
    text = shown(desk, kept)
    assert verdict(text).startswith("Can\u2019t tell The authenticator sent this result before OIV compared anything. The seal")
    assert told(text) == ["The buyer sent 20 of 440 responses, picked at random.", "The authenticator sent the result Can\u2019t tell."]
    assert "This report lists nothing" not in words(text) and "too little" not in words(text), "one sentence says it"
    assert "/attack?report=" not in text, "it holds nothing to attack"
    assert re.fullmatch(r"Alpha Authentication model-x Can\u2019t tell \d{1,2} \w+ \d{4}, \d\d:\d\d", line(rows(page(desk, "/reports"))[kept["id"]]))


# how the responses were picked ------------------------------------------------------------------------
def test_a_pick_at_random_says_how_seldom_the_result_comes_by_chance(desk):
    differs, match = shown(desk, end(desk, run(desk, send(desk)))), shown(desk, end(desk, run(desk, send(desk, MATCHES))))
    assert "A host that serves the same model gets this result at most 1 time in 100." in verdict(differs)
    assert "still ends at Differs at most 1 time in 100." in fold(match) and "can miss a small change" in verdict(match)
    assert "by hand" not in words(differs) + words(match)


@pytest.mark.parametrize("route, count, outcome", [(DIFFERS, 20, "differs"), (MATCHES, 150, "match"), (MATCHES, 20, "unclear")])
def test_a_pick_by_hand_says_so_and_nothing_about_chance(desk, route, count, outcome):
    kept = end(desk, run(desk, send(desk, route, chosen=range(count))))
    text = shown(desk, kept)
    assert kept["outcome"] == outcome and kept["authentication"]["record"][0]["how"] == "by hand"
    assert f"The buyer {BY_HAND}" in verdict(text) and "1 time in" not in text
    assert ("can miss a small change" in verdict(text)) == (outcome == "match")
    assert fold(text).endswith("Verify another session before you act on one result."), "that holds for every pick"


def test_a_result_that_was_held_back_says_that_the_pick_was_made_by_hand(desk):
    text = shown(desk, end(desk, run(desk, send(desk, chosen=range(20))), "unclear"))
    assert "The evidence said Differs. The authenticator held it back." in verdict(text) and f"The buyer {BY_HAND}" in verdict(text)
    assert "1 time in" not in text


def test_a_second_pick_by_hand_counts_too(desk):
    id = run(desk, send(desk, OPEN))
    there = {copy["index"] for copy in book(desk).load(id).responses}
    kept = end(desk, run(desk, send(desk, OPEN, chosen=[place for place in range(440) if place not in there][:100], id=id)))
    text = shown(desk, kept)
    assert [step["how"] for step in kept["authentication"]["record"] if step["did"] == "sent"] == ["at random", "by hand"]
    assert "The buyer picked some of these responses by hand. A pick by hand can" in verdict(text), "the first ones were drawn"
    assert "1 time in" not in text


@pytest.mark.parametrize("record", [[], None, "x", [{"did": "sent"}], [{"did": "sent", "how": TAG}], [{"did": "sent", "how": ["by hand"]}],
                                    [{"did": "sent", "how": "at random"}, {"did": "sent", "how": 7}]])
def test_a_pick_nobody_knows_of_makes_no_claim(bare, record):
    bare.app.state.studio.owner = True
    text = page(bare, f"/reports/{keep(bare, outcome='differs', mechanisms=[AUDIT], authentication={'id': 'x', 'record': record, 'held_back': None})}")
    assert "1 time in" not in text and "by hand" not in words(text)


def test_one_odd_step_hides_no_pick_by_hand(bare):
    bare.app.state.studio.owner = True
    record = [{"did": "sent", "at": 1.0, "count": 20, "of": 440, "how": "at random"}, {"did": "sent", "count": "x", "how": "by hand"}]
    text = page(bare, f"/reports/{keep(bare, outcome='differs', mechanisms=[AUDIT], authentication={'id': 'x', 'record': record, 'held_back': None})}")
    assert "by hand" in verdict(text) and "1 time in" not in text


# what a record may hold ------------------------------------------------------------------------------
AT = 1_800_000_000.0
SENT = {"did": "sent", "at": AT, "count": 20, "of": 440, "how": "at random", "digest": "5f" * 32}
RAN = {"did": "ran", "at": AT + 60, "mechanisms": ["Text audit"], "read": 9, "of": 20, "before": 0.0, "after": 20.4, "outcome": "match"}
ASKED = {"did": "asked", "at": AT + 30, "count": 20}
ENDED = {"did": "ended", "at": AT + 90, "outcome": "match"}
WHOLE = {"id": "20270115-080000-abc123", "record": [SENT, RAN, ENDED], "held_back": None}
TOLD = ["The buyer sent 20 of 440 responses, picked at random.",
        "The authenticator ran Text audit on 9 of 20 responses. The pointer moved from 0.0 to +20.4 points.", "The authenticator sent the result Matches."]


@pytest.fixture
def owner(bare):
    bare.app.state.studio.owner = True
    return bare


def of_record(client, *record, **changes) -> str:
    """The page of a made-up report with this record."""
    return page(client, f"/reports/{keep(client, **{'authentication': {**WHOLE, 'record': list(record)}, **changes})}")


def test_a_made_up_record_is_told_like_a_real_one(owner):
    assert told(of_record(owner, SENT, RAN, ENDED)) == TOLD


def test_a_step_that_makes_no_sense_is_left_out_and_the_others_stay(owner):
    odd = [None, 7, "sent", [], {}, {"did": "sent"}, {"did": "danced", "at": AT, "outcome": "match"}, {"did": ["sent"]}, {"at": AT},
           {**SENT, "count": 0}, {**SENT, "count": 500}, {**SENT, "count": "20"}, {**SENT, "of": None}, {**SENT, "how": "somehow"}, {**SENT, "how": None},
           {**RAN, "mechanisms": []}, {**RAN, "mechanisms": "Text audit"}, {**RAN, "mechanisms": [7, None]}, {**RAN, "read": 21}, {**RAN, "read": None},
           {**RAN, "of": 0}, {**RAN, "before": "0"}, {**RAN, "after": "20"}, {**RAN, "outcome": "splendid"}, {**RAN, "outcome": ["match"]},
           {key: value for key, value in RAN.items() if key != "after"}, {**ASKED, "count": 0}, {**ASKED, "count": -3}, {**ASKED, "count": None}]
    assert told(of_record(owner, *odd, SENT, *odd, RAN, *odd, ENDED, *odd)) == TOLD


def test_a_step_without_a_time_is_told_without_one(owner):
    for at in (None, "x", 1e30, -1e11, True, [], AT * 1000):
        assert story(of_record(owner, {**SENT, "at": at}, RAN, ENDED))[0] == ("", TOLD[0]), at


@pytest.mark.parametrize("outcome, held_back, steps, kept", [
    ("match", None, [RAN, {**ENDED, "outcome": "differs"}], False), ("match", None, [RAN, {**ENDED, "outcome": "unclear"}], False),
    ("match", None, [ENDED], False), ("unclear", None, [RAN, {**ENDED, "outcome": "unclear"}], False), ("unclear", "differs", [RAN, {**ENDED, "outcome": "unclear"}], False),
    ("unclear", "match", [RAN, {**ENDED, "outcome": "unclear"}], True), ("unclear", None, [{**ENDED, "outcome": "unclear"}], True)])
def test_an_end_that_does_not_fit_the_report_is_left_out(owner, outcome, held_back, steps, kept):
    """Else one sentence would name another result than the one at the top."""
    text = page(owner, f"/reports/{keep(owner, outcome=outcome, authentication={**WHOLE, 'record': [SENT, *steps], 'held_back': held_back})}")
    assert any("sent the result" in sentence or "held it back" in sentence for sentence in told(text)) == kept


def test_a_record_without_a_step_that_makes_sense_has_no_section(owner):
    for record in ([], [7], [{"did": "sent"}]):
        assert STORY not in of_record(owner, *record), record


@pytest.mark.parametrize("step", [SENT, RAN, ASKED, ENDED], ids=lambda step: step["did"])
def test_an_odd_field_of_a_step_breaks_no_page(owner, step):
    for field in step:
        for value in [..., *ODD]:
            odd = {key: kept for key, kept in {**step, field: value}.items() if kept is not ...}
            text = of_record(owner, SENT, odd, ENDED)
            assert "How to read this" in words(text) and told(text)[0] == TOLD[0], (field, value)


@pytest.mark.parametrize("admin", [True, False])
def test_an_odd_authentication_breaks_no_page(bare, admin):
    bare.app.state.studio.owner = admin
    odd = [*ODD, *({**WHOLE, field: value} for field in WHOLE for value in ODD), *({field: value} for field in WHOLE for value in WHOLE.values()),
           {**WHOLE, "record": SENT}]
    for outcome, mechanisms in (("unclear", [AUDIT, COUNT]), ("match", [])):
        for value in odd:
            made = write(bare, {**REPORT, "outcome": outcome, "mechanisms": mechanisms, "authentication": value})
            assert made in rows(page(bare, "/reports")), value
            assert "How to read this" in words(page(bare, f"/reports/{made}")), value


def test_a_report_of_the_first_format_opens_with_a_record_too(owner):
    text = page(owner, f"/reports/{write(owner, {**OLDER, 'authentication': WHOLE})}")
    assert "An earlier version of OIV made this report." in words(text) and told(text)[0] == TOLD[0]


def test_text_in_a_record_stays_text_and_a_secret_is_masked(owner):
    names = [TAG, f"Bearer {PLAIN_SECRETS[0]} {DECOY_SECRETS[2]}"]
    text = of_record(owner, {**SENT, "digest": TAG}, {**RAN, "mechanisms": names}, ENDED)
    assert "<script>alert" not in text and "&lt;script&gt;alert(&#34;x&#34;)" in part(text, STORY) and "[redacted]" in part(text, STORY)
    assert not [secret for secret in (DECOY_SECRETS[2], PLAIN_SECRETS[0]) if secret in text]


# who sees it ------------------------------------------------------------------------------------------
def test_the_list_names_an_authentication_and_shows_it_like_any_other_report(desk):
    kept = end(desk, run(desk, send(desk)))
    press(desk, session_id(desk, "audit1", "fp8_other4"))
    listed, other = rows(page(desk, "/reports")), desk.app.state.studio.reports.all()[0]["id"]
    assert re.fullmatch(rf"Alpha Authentication model-x Differs {len(way(kept))} of 100 \d{{1,2}} \w+ \d{{4}}, \d\d:\d\d", line(listed[kept["id"]]))
    assert "Authentication" not in line(listed[other]) and re.search(rf'<a class="report-line" href="/reports/{kept["id"]}">', listed[kept["id"]])


def test_somebody_who_is_no_admin_reads_the_result_and_hears_of_no_authentication(desk, monkeypatch):
    held = end(desk, run(desk, send(desk, MATCHES)), "unclear")
    found = [held, end(desk, run(desk, send(desk, chosen=range(20)))), end(desk, send(desk, OPEN, 20)), end(desk, run(desk, send(desk, OPEN))),
             end(desk, run(desk, send(desk, OPEN, 20), "token-count"))]
    monkeypatch.setattr(desk.app.state.studio, "owner", False)
    listed = page(desk, "/reports")
    for text in [listed, *(shown(desk, kept) for kept in found), *(shown(desk, kept, "?response=1") for kept in found)]:
        assert not re.search("authentic|buyer", text[text.index("<main"):], re.I), re.search("(?i).{60}(authentic|buyer).{60}", text)
    text = shown(desk, held)
    assert "The evidence said Matches. Somebody held it back." in verdict(text) and "Enough after" not in verdict(text) and "ran out" not in words(text)
    assert "or somebody held the result back." in fold(text) and "or somebody held the result back." in words(listed)
    assert f"Somebody {BY_HAND}" in verdict(shown(desk, found[1])) and "1 time in" not in shown(desk, found[1])
    assert "Somebody sent this result before OIV compared anything." in verdict(shown(desk, found[2]))
    assert f"Response 1 of {len(way(held))}" in words(page(desk, f"/reports/{held['id']}/responses/1")), "the responses still open"


def test_the_pages_keep_to_the_rules_of_the_studio(desk):
    for kept in (end(desk, run(desk, send(desk, MATCHES)), "unclear"), end(desk, run(desk, send(desk, chosen=range(20)))), end(desk, send(desk, OPEN, 20))):
        text = shown(desk, kept)
        assert not re.search(r"<script(?![^>]* src=)|<style|\sstyle=|\son[a-z]+=", text)
        assert "\u2014" not in text and "\u2013" not in text and "!" not in words(text)
        assert not re.search(r"\b(demo|sample|cheat|fake|fraud)|\bwhether\b|\bcheck", html.unescape(words(text)).lower())


# the document --------------------------------------------------------------------------------------------
def test_the_document_names_the_field_and_what_stands_in_it():
    text = (Path(__file__).resolve().parents[1] / "spec" / "results.md").read_text(encoding="utf-8")
    reports = text[text.index("\n## Reports\n"):]
    assert re.search(r"(?m)^\| `authentication` \| .+ \|$", reports)
    assert all(f"`{name}`" in reports for name in WHOLE), "the keys of the field"
