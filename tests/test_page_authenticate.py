"""The page of whoever finds out what a buyer's responses show. It names no host, and the rule gives the result."""
import json
import re

import pytest

from conftest import DECOY_SECRETS, build_audit_world
from oiv import authentication as au
from oiv import behind
from oiv.sessions.probe_runs import load_turns
from oiv.studio.jobs import Job
from oiv.studio.words import points
from oiv.verify import SCALE
from studio_kit import page, part, session_id, start, words
from test_authentication import MESSAGES, message_session
from test_guide import line, written

NAMES = ("Host of", "Other", "node.example", "hub", "audit1", "wl_node", "fp8")  # what would tell who served the responses


@pytest.fixture
def desk(tmp_path):
    return start(build_audit_world(tmp_path / "world", wide=True), admin=True)


def book(client) -> au.Authentications:
    return au.Authentications(client.app.state.studio.home)


def send(client, count=60, route="wl_node_same1", before=None) -> str:
    """Sends a pick of a session's responses the way its buyer does, and returns the id of the request."""
    studio = client.app.state.studio
    session = studio.workspace.session(session_id(client, "audit1", route))
    turns, there = load_turns(session), [copy["index"] for copy in book(client).load(before).responses] if before else []
    known = au.known(studio.library, session, turns)
    left = [offer for offer in au.offers(session, turns, known) if offer.index not in there]
    sent = au.sending(session, turns, known, au.draw(left, count, session.id), there)
    if before:
        book(client).send(before, *sent)
        return before
    return book(client).open(session, "Host of Maker", *sent)


def messages(client) -> str:
    """The id of a request that holds the messages of a coding session."""
    session, said = message_session(), [MESSAGES[n % 3] for n in range(12)]
    copies = [{**copy, "index": n} for n, copy in enumerate(au.copies(session, said, [0, 1, 2] * 4))]
    return book(client).open(session, "Host of Maker", copies, au.AT_RANDOM, 12)


def post(client, id, act, **sent):
    answer = client.post(f"/authenticate/{id}/{act}", data=sent, follow_redirects=False)
    assert answer.status_code == 303, (answer.status_code, words(answer.text))
    return answer.headers["location"]


def run(client, id, *mechanisms) -> str:
    """Runs mechanisms and returns the page that shows what they found."""
    return page(client, post(client, id, "run", mechanism=list(mechanisms or [SCALE])))


def right(text: str) -> str:
    return part(text, "Authentication")


def boxes(text: str) -> dict[str, tuple[bool, bool]]:
    """The boxes of the mechanisms, and for each if it is ticked and if somebody can tick it."""
    found = re.findall(r'<input type="checkbox" name="mechanism" value="([^"]+)"([^>]*)>', text)
    return {name: ("checked" in rest, "disabled" not in rest) for name, rest in found}


# the list ----------------------------------------------------------------------------------
def test_only_the_admin_finds_the_page(tmp_path):
    client = start(build_audit_world(tmp_path / "world", wide=True))
    id = send(client)
    for path in ("/authenticate", f"/authenticate/{id}", f"/authenticate/{id}/responses/1"):
        assert "/authenticate" not in page(client, "/") and client.get(path).status_code == 404, path
    for act in ("run", "ask", "end", "forget"):
        assert client.post(f"/authenticate/{id}/{act}").status_code == 404
    assert book(client).load(id).state == au.OPEN


def test_the_sidebar_leads_the_admin_there(desk):
    side = page(desk, "/").partition('aria-label="Admin"')[2].partition("</nav>")[0]
    assert 'href="/authenticate"' in side and side.index("/authenticate") < side.index("/mechanisms") < side.index("/attack")


def test_a_page_without_requests_says_where_they_come_from(desk):
    said = words(page(desk, "/authenticate"))
    assert "No requests yet" in said and "Send for authentication" in said


def test_the_list_says_who_waits_for_whom(desk):
    new, asked, done = send(desk, 60), send(desk, 20, "wl_node_same2"), send(desk, 20, "wl_node_same3")
    book(desk).ask(asked, 30)
    book(desk).end(done, "unclear", desk.app.state.studio.reports)
    listed = part(page(desk, "/authenticate"), "Requests")
    said = words(listed)
    assert re.search(r"Waits for you model-x 60 responses.*Waits for the buyer model-x 20 responses.*Done model-x 20 responses.*Can’t tell", said), said
    assert [found for found in re.findall(r'href="/authenticate/([^"]+)"', listed)] == [new, asked, done]


# what is shown of the responses ---------------------------------------------------------------
def test_no_page_of_a_request_names_the_host_or_the_session(desk):
    id = send(desk)
    pages = [page(desk, "/authenticate"), page(desk, f"/authenticate/{id}"), page(desk, f"/authenticate/{id}/responses/1"), run(desk, id, SCALE, "token-count"),
             page(desk, f"/authenticate/{id}/responses/1")]
    session = book(desk).load(id).buyer["session"]
    for text in pages:
        assert not [name for name in NAMES if name in words(text)] and session not in text, words(text)[:400]


def test_the_responses_stand_by_kind_with_what_was_asked_and_said(desk):
    id = send(desk)
    kept, text = book(desk).load(id), part(page(desk, f"/authenticate/{send(desk)}"), "Responses")
    kinds = [copy["kind"] for copy in kept.responses]
    for kind, name in (("one-word", "One-word prompts"), ("first-word", "Texts to continue")):
        assert re.search(rf"{name} {kinds.count(kind)}\b", words(text))
    for place, copy in enumerate(kept.responses, start=1):
        row = re.search(rf'(?s)<li data-key="r{place}".*?</summary>', text)[0]
        assert words(row).startswith(str(place)) and words(copy["response"][:40]) in words(row) and " ".join(copy["prompt"].split())[:40] in words(row)


def test_a_response_opens_in_full_with_how_it_was_asked(desk):
    id = send(desk)
    copy = book(desk).load(id).responses[2]
    said = words(page(desk, f"/authenticate/{id}/responses/3"))
    assert " ".join(copy["prompt"].split()) in said and " ".join(copy["response"].split()) in said
    assert f"temperature {copy['settings']['temperature']}" in said and f"{copy['prompt_tokens']} tokens in the prompt" in said
    for wrong in ("0", "61", "x", "9" * 40):
        assert desk.get(f"/authenticate/{id}/responses/{wrong}").status_code == 404, wrong
    assert desk.get("/authenticate/none/responses/1").status_code == 404


def test_a_message_opens_with_what_the_model_did(desk):
    id = messages(desk)
    text = words(part(page(desk, f"/authenticate/{id}"), "Responses"))
    assert re.search(r"Text 4\b", text) and re.search(r"Code 4\b", text) and re.search(r"Tool calls 4\b", text)
    place = next(n for n, copy in enumerate(book(desk).load(id).responses, start=1) if copy["kind"] == "tools")
    opened = words(page(desk, f"/authenticate/{id}/responses/{place}"))
    assert "Read" in opened and "I fixed it." in opened


def test_an_opened_message_shows_the_whole_prompt(desk):
    long = "Fix the pie recipe. The filling runs and the crust stays wet, so cut the water first and then the time. Keep the apples."
    session = message_session()
    copies = [{**copy, "index": n, "prompt": long} for n, copy in enumerate(au.copies(session, MESSAGES, [0] * 10))]
    id = book(desk).open(session, "Host of Maker", copies, au.AT_RANDOM, 10)
    assert "Keep the apples." not in words(part(page(desk, f"/authenticate/{id}"), "Responses"))
    assert words(long) in words(page(desk, f"/authenticate/{id}/responses/1"))


def test_a_secret_in_a_response_is_masked(desk):
    session, turns = message_session(kind="probe-run"), None
    copies = [{"index": n, "kind": "one-word", "test": "t1", "question": f"q{n}", "prompt": f"Key {DECOY_SECRETS[1]}", "settings": {}, "response": DECOY_SECRETS[1],
               "reasoning": None, "finish": "stop", "prompt_tokens": 1, "completion_tokens": 1, "reasoning_tokens": 0, "first_token": None} for n in range(10)]
    id = book(desk).open(session, "Beta", copies, au.BY_HAND, 10)
    for path in (f"/authenticate/{id}", f"/authenticate/{id}/responses/1"):
        assert DECOY_SECRETS[1] not in page(desk, path)


# the mechanisms ---------------------------------------------------------------------------------
def test_each_mechanism_says_what_it_reads_where_it_runs_and_what_it_costs(desk):
    id = send(desk)
    text = right(page(desk, f"/authenticate/{id}"))
    assert boxes(text) == {"token-count": (True, True), "first-token": (True, True), SCALE: (True, True)}
    said = words(text)
    assert said.count("Reads 60 of 60") == 3 and said.count("This computer, free") == 3
    assert re.search(r"Text audit .{0,200}?Decides", said) and re.search(r"Token count .{0,220}?Note", said)
    assert "Trusted source" in said and "Example Lab" in said


def test_a_mechanism_that_reads_nothing_is_off_and_says_why(desk):
    text = right(page(desk, f"/authenticate/{messages(desk)}"))
    assert set(boxes(text).values()) == {(False, False)} and "Run mechanisms" not in words(text)
    assert "The reference holds none of these prompts." in words(text)


def test_a_run_moves_the_pointer_and_the_page_counts_in_decibans(desk):
    id = send(desk, 20)
    said = words(right(run(desk, id)))
    kept = book(desk).load(id)
    assert kept.outcome == "unclear" and f"{points(kept.position)}" in said
    assert f"The pointer moved from 0.0 to {points(kept.position)} decibans." in said
    assert " points" not in words(page(desk, f"/authenticate/{id}")), "one word for the unit on this page"
    assert "Too little yet" not in said or "decibans" in said


def test_a_mechanism_that_ran_says_how_many_responses_it_read(desk):
    id = send(desk, 60, "fp8_other2")
    said = words(right(run(desk, id, SCALE, "token-count")))
    read = book(desk).load(id).parts[0]["answers"]
    assert read < 60 and said.count(f"Read {read} of 60") == 2 and "Reads 60 of 60" in said, "the third one has read nothing yet"


def test_a_mechanism_can_be_added_after_the_first_one(desk):
    id = send(desk, 20)
    text = right(run(desk, id))
    assert boxes(text) == {"token-count": (False, True), "first-token": (False, True)}, "one that read all of them is done"
    run(desk, id, "token-count")
    assert [step.get("mechanisms") for step in book(desk).load(id).record] == [None, ["Text audit"], ["Token count"]]


def test_after_more_responses_the_same_mechanisms_are_ticked_again(desk):
    id = send(desk, 20)
    run(desk, id, SCALE, "token-count")
    book(desk).ask(id, 40)
    send(desk, 40, before=id)
    text = right(page(desk, f"/authenticate/{id}"))
    assert boxes(text) == {"token-count": (True, True), "first-token": (False, True), SCALE: (True, True)}


def test_a_press_without_a_mechanism_says_what_to_do(desk):
    id = send(desk)
    text = page(desk, post(desk, id, "run"))
    assert "Tick at least one mechanism." in words(right(text)) and len(book(desk).load(id).record) == 1
    assert "Tick at least one mechanism." not in words(page(desk, f"/authenticate/{id}")), "it is said once"


def test_while_a_run_goes_on_the_page_asks_again_and_shows_the_pointer_move(desk):
    id = send(desk)
    found = {SCALE: [{"name": "Text audit", "method": SCALE, "outcome": "not-enough", "value": 2.0, "mark": 20.0, "unit": "points", "answers": 2,
                      "detail": {"trail": [1.0, 2.0]}, "why": "", "mechanism": SCALE}]}
    job = Job("authenticate", id, said="Reading the responses", view={"found": found, "answers": 2, "total": 60, "chosen": {SCALE}})
    desk.app.state.studio.jobs._jobs[job.id] = job
    text = page(desk, f"/authenticate/{id}?run={job.id}")
    assert "data-live" in text and "Reading the responses 2 of up to 60" in words(right(text)) and 'data-trail="1.0 2.0"' in text
    assert "Submit" not in words(right(text)) and "Run mechanisms" not in words(right(text))
    assert "data-live" not in page(desk, f"/authenticate/{send(desk, 30)}?run={job.id}"), "it is the run of another request"


def test_a_run_that_breaks_says_why(desk, monkeypatch):
    id = send(desk)
    monkeypatch.setattr(au, "run", lambda *_, **__: (_ for _ in ()).throw(au.Refused("More responses came in during the run. Run the mechanisms again.")))
    assert "More responses came in during the run." in words(right(run(desk, id)))
    monkeypatch.setattr(au, "run", lambda *_, **__: (_ for _ in ()).throw(RuntimeError("odd")))
    assert "The run stopped." in words(right(run(desk, id)))


# what each response brought ----------------------------------------------------------------------
def test_after_a_run_each_response_says_how_far_it_moved_the_pointer(desk):
    id = send(desk, 40)
    text = part(run(desk, id), "Responses")
    kept = book(desk).load(id)
    way = kept.parts[0]["detail"]["trail"]
    order = {copy["index"]: place for place, copy in enumerate(kept.responses, start=1)}
    read = [turn for turn in kept.turns()][:len(way)]
    for turn, before, after in zip(read, [0.0, *way], way):
        row = re.search(rf'(?s)<li data-key="r{order[turn.index]}".*?</summary>', text)[0]
        assert points(after - before) in words(row)


def test_each_kind_says_how_far_its_responses_moved_the_pointer(desk):
    id = send(desk, 40)
    assert "row-moved" not in page(desk, f"/authenticate/{id}")
    text, kept = part(run(desk, id), "Responses"), book(desk).load(id)
    way = kept.parts[0]["detail"]["trail"]
    kind = {copy["index"]: copy["kind"] for copy in kept.responses}
    sums = {}
    for turn, before, after in zip(kept.turns(), [0.0, *way], way):
        sums[kind[turn.index]] = sums.get(kind[turn.index], 0.0) + after - before
    heads = {name: words(head) for name, head in re.findall(r'(?s)<details class="kind" open data-key="([^"]+)">\s*<summary>(.*?)</summary>', text)}
    assert len(sums) > 1 and set(heads) == set(sums)
    for name, total in sums.items():
        assert heads[name].endswith(points(total)), (name, total, heads[name])


def test_an_opened_response_stands_beside_what_the_real_model_says(desk):
    id = send(desk, 40)
    before = page(desk, f"/authenticate/{id}/responses/1")
    assert "The real model" not in before
    address = re.search(r'data-src="(/authenticate/[^"]+/responses/1\?[^"]*)"', run(desk, id))
    text = page(desk, address[1])
    assert "The real model" in text and 'class="place"' in text and "decibans" in words(text)


def test_no_comparison_is_shown_once_the_reference_changed(desk, monkeypatch):
    id = send(desk, 40)
    run(desk, id)
    monkeypatch.setattr(behind, "steps", lambda *_, **__: [])
    fresh = start(desk.app.state.studio.config_path.parent, admin=True)
    assert "The real model" not in page(fresh, f"/authenticate/{id}/responses/1") and page(fresh, f"/authenticate/{id}")


# the three ways on ---------------------------------------------------------------------------------
def test_the_rule_gives_the_result_and_one_press_sends_it(desk):
    id = send(desk, 60, "fp8_other2")
    text = right(run(desk, id))
    assert "Submit Differs" in words(text) and "Submit Matches" not in words(text) and "Ask for" not in words(text)
    done = page(desk, post(desk, id, "end", outcome="differs"))
    kept = book(desk).load(id)
    assert kept.state == au.DONE and f'href="/reports/{kept.report}"' in right(done) and "The authenticator sent the result Differs." in words(right(done))
    assert boxes(right(done)) == {} and "Submit" not in words(right(done))


def test_a_result_the_evidence_does_not_give_is_refused(desk):
    id = send(desk, 60, "fp8_other2")
    run(desk, id)
    text = page(desk, post(desk, id, "end", outcome="match"))
    assert "The evidence does not say that." in words(right(text)) and book(desk).load(id).state == au.OPEN


def test_a_result_can_be_held_back(desk):
    id = send(desk, 60, "fp8_other2")
    assert "Submit Can’t tell" in words(right(run(desk, id)))
    said = words(right(page(desk, post(desk, id, "end", outcome="unclear"))))
    assert "The evidence said Differs. The authenticator held it back and sent Can’t tell." in said


def test_too_little_evidence_asks_for_as_many_more_as_most_honest_hosts_need(desk):
    id = send(desk, 20)
    text = right(run(desk, id))
    kept = book(desk).load(id)
    more = int(re.search(r'<input[^>]*name="count"[^>]*value="(\d+)"', text)[1])
    assert more == kept.more == au.worth(kept.position) and more % 10 == 0
    asked = words(right(page(desk, post(desk, id, "ask", count=str(more)))))
    assert book(desk).load(id).state == au.ASKED and f"The authenticator asked for {more} more responses." in asked and "Ask for" not in asked
    assert f"Waits for {more} more responses" in asked


def test_nobody_is_asked_for_more_than_the_session_holds(desk):
    id = send(desk, 300)
    kept = book(desk).load(id)
    left = kept.record[0]["of"] - 300
    text = right(page(desk, f"/authenticate/{id}"))
    assert re.search(rf'<input[^>]*name="count"[^>]*max="{left}"', text) and int(re.search(r'name="count"[^>]*value="(\d+)"', text)[1]) <= left
    refused = page(desk, post(desk, id, "ask", count=str(left + 1)))
    assert f"The session holds {left} more" in words(right(refused)) and book(desk).load(id).state == au.OPEN


def test_an_odd_count_is_refused_in_words(desk):
    id = send(desk, 20)
    for count in ("", "x", "-3", "0", "9" * 30):
        assert "Ask for 1 to" in words(right(page(desk, post(desk, id, "ask", count=count)))), count
    assert book(desk).load(id).state == au.OPEN


def test_a_request_that_holds_every_response_asks_for_none(desk):
    assert 'name="count"' not in right(page(desk, f"/authenticate/{messages(desk)}"))


def test_a_request_can_be_deleted_with_its_copies(desk):
    id = send(desk)
    text = right(page(desk, f"/authenticate/{id}"))
    assert re.search(r'<form[^>]*action="/authenticate/[^"]+/forget"[^>]*data-sure="[^"]+"', text)
    assert post(desk, id, "forget") == "/authenticate" and book(desk).all() == []
    assert desk.get(f"/authenticate/{id}").status_code == 404 and desk.post(f"/authenticate/{id}/end", data={"outcome": "unclear"}).status_code == 404


def test_a_request_whose_file_broke_is_not_found(desk):
    id = send(desk)
    book(desk).path(id).write_text("{", encoding="utf-8")
    assert desk.get(f"/authenticate/{id}").status_code == 404 and "No requests yet" in words(page(desk, "/authenticate"))


# the guide ------------------------------------------------------------------------------------
@pytest.fixture
def guided(tmp_path):
    """A desk whose config names a guide with four mechanisms that OIV cannot run."""
    root = build_audit_world(tmp_path / "guided", wide=True)
    config = root / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("[studio]\n", f'[studio]\nguide = "{root}/guide.jsonl"\n', 1), encoding="utf-8")
    written(root / "guide.jsonl", line("seeded", name="Seed test", needs=["text", "seed", "signature"]), line("lamp"),
            line("sums", name="Sums", needs=["text", "maths"], gives="note"), line("counts", name="Recount", needs=["response_count"], gives="note", measured="Nothing <yet>."))
    client = start(root, admin=True)
    client.guide = root / "guide.jsonl"
    return client


def more(text: str) -> str:
    return right(text).partition('data-key="guide"')[2]


def test_the_guide_lists_what_oiv_cannot_run_and_what_these_responses_lack(guided):
    text = page(guided, f"/authenticate/{send(guided)}")
    listed = more(text).partition("Run mechanisms")[0]
    said = words(listed)
    assert "4 more mechanisms" in said and "OIV cannot run these yet." in said
    assert re.search(r"Lamp test Decides Every response holds what it needs\..*Looks for How warm the words are\. Needs The text and the full request Runs on Trusted source, GPU Cost About \$1", said), said
    assert "Seed test Decides These responses lack a seed and a signature." in said and "Recount Note Every response holds what it needs." in said
    assert "Sums Note It reads only responses to maths prompts." in said and "Measured Nothing <yet>." in said and "<yet>" not in listed
    assert [found for found in re.findall(r'data-key="guide-([^"]+)"', listed)] == ["lamp", "counts", "sums", "seeded"]  # what these responses suit comes first
    assert listed.count("<input") == 4 and all("disabled" in one and "name=" not in one for one in re.findall(r"<input[^>]*>", listed))
    assert "<details open" not in listed and " open" not in re.search(r"<details[^>]*$", right(text).partition('data-key="guide"')[0])[0]


def test_the_messages_of_a_coding_session_lack_the_full_request(guided):
    assert "Lamp test Decides These responses lack the full request." in words(more(page(guided, f"/authenticate/{messages(guided)}")))


def test_some_responses_can_hold_what_the_others_lack(guided, monkeypatch):
    id = send(guided)
    path = book(guided).path(id)
    kept = json.loads(path.read_text(encoding="utf-8"))
    for copy in kept["sent"][0][:12]:
        copy["settings"] = {}
    path.write_text(json.dumps(kept), encoding="utf-8")
    assert "48 of 60 responses hold what it needs." in words(more(page(guided, f"/authenticate/{id}")))


def test_a_broken_guide_is_told_and_the_page_goes_on(guided):
    id = send(guided)
    written(guided.guide, line(), "{")
    said = words(right(page(guided, f"/authenticate/{id}")))
    assert "guide.jsonl, line 2. This is no JSON." in said and "Run mechanisms" in said and "Lamp test" not in said


def test_without_a_guide_and_after_the_end_nothing_of_it_shows(desk, guided):
    assert 'data-key="guide"' not in page(desk, f"/authenticate/{send(desk)}")
    id = send(guided)
    book(guided).end(id, "unclear", guided.app.state.studio.reports)
    assert 'data-key="guide"' not in page(guided, f"/authenticate/{id}")
