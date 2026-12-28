"""The pages of an admin whose config names a program that judges responses."""
import re

import pytest

from conftest import DECOY_SECRETS, build_audit_world
from oiv import authentication as au
from oiv import together
from oiv.sessions.probe_runs import load_turns
from oiv.studio.jobs import Job
from oiv.studio.words import NOT_ENOUGH, points
from oiv.verify import SCALE, UNCLEAR
from studio_kit import page, part, session_id, start, words
from test_authentication import MESSAGES, message_session
from test_authentication_programs import add, open_air  # noqa: F401  (open_air is used by itself)
from test_guide import line, written
from test_page_authenticate import boxes, more, post, right, run
from test_page_report_authentication import table, told, verdict, write

UNEVEN = "'differs': 1 + line['n'] % 3 / 10, 'matches': 1 / (1 + line['n'] % 3 / 10)"  # a program whose responses differ in how far they move it


@pytest.fixture
def world(tmp_path):
    return build_audit_world(tmp_path / "world", wide=True)


def book(client) -> au.Authentications:
    return au.Authentications(client.app.state.studio.home)


def send(client, count=40, route="wl_node_same1") -> str:
    """A pick of a session's responses, sent the way the buyer's page sends it. It returns the id of the request."""
    library = client.app.state.studio.library
    session = client.app.state.studio.workspace.session(session_id(client, "audit1", route))
    turns = load_turns(session)
    known = au.known(library, session, turns)
    out = au.sending(session, turns, known, au.draw(au.offers(session, turns, known), count, session.id), [])
    return book(client).open(session, "Host of Maker", *out, au.own_lines(library, session, turns, out[0]))


def messages(client) -> str:
    """The same for the messages of a coding session, which no reference holds."""
    session, said = message_session(), [MESSAGES[n % 3] for n in range(12)]
    copies = [{**copy, "index": n} for n, copy in enumerate(au.copies(session, said, [0, 1, 2] * 4))]
    return book(client).open(session, "Host of Maker", copies, au.AT_RANDOM, 12, au.own_lines(client.app.state.studio.library, session, said, copies))


def found(kept, id: str) -> dict:
    """What a mechanism found in a request."""
    return next(one for one in kept.parts if one["mechanism"] == id)


def drawn(text: str) -> list[float]:
    """The way of the pointer that a scale shows."""
    return [float(at) for at in re.search(r'data-trail="([^"]*)"', text)[1].split()]


def way(part: dict) -> list[float]:
    """The same as a finding keeps it."""
    return [round(at, 2) for at in part["detail"]["trail"]]


def rows(text: str) -> dict[str, str]:
    """What the row of each mechanism says, by its id."""
    return {id: words(row) for id, row in re.findall(r'(?s)<li class="tick" data-key="([^"]+)"[^>]*>(.*?)</li>', text)}


def moves(text: str) -> dict[int, str]:
    """How far each response moved the pointer, by its place on the page."""
    found = re.findall(r'(?s)<li data-key="r(\d+)".*?</summary>', text)
    return {int(place): words(way[1]) for place in found
            if (way := re.search(r'(?s)<span class="row-moved"[^>]*>(.*?)</span>', re.search(rf'(?s)<li data-key="r{place}".*?</summary>', text)[0]))}


# the sending -------------------------------------------------------------------------------
def test_the_page_that_sends_fixes_the_line_of_each_mechanism(world):
    add(world, share=0.25)
    client = start(world, admin=True)
    library = client.app.state.studio.library
    library.set_mark(SCALE, SCALE, 30.0)
    session = session_id(client, "audit1", "wl_node_same1")
    assert client.post(f"/sessions/{session}/send", data={"picked": "0-19"}, follow_redirects=False).status_code == 303
    kept = book(client).of(session)
    assert kept.lines == together.lines({SCALE: 0.75, "lamp-test": 0.25}, 30.0)
    library.set_mark(SCALE, SCALE, None)
    book(client).ask(kept.id, 10)
    client.post(f"/sessions/{session}/send", data={"picked": "20-29"}, follow_redirects=False)
    again = book(client).of(session)
    assert len(again.sent) == 2 and again.lines == kept.lines, "a later sending moves none"


# a request -----------------------------------------------------------------------------------
def test_a_program_stands_among_the_mechanisms_with_its_line(world):
    add(world, share=0.25)
    add(world, id="glow-test", gives="note", cost="about a minute")
    desk = start(world, admin=True)
    text = right(page(desk, f"/authenticate/{send(desk)}"))
    said = rows(text)
    assert list(said)[:2] == [SCALE, "lamp-test"], "those that decide come first"
    assert said["lamp-test"] == "Lamp test How warm the words are. Decides at 26 decibans Reads 40 of 40. This computer, free."
    assert said[SCALE].endswith("Decides at 21.2 decibans Reads 40 of 40. This computer, free.")
    assert said["glow-test"] == "Glow test How warm the words are. Note Reads 40 of 40. This computer, about a minute."
    assert said["token-count"].endswith("Note Reads 40 of 40. This computer, free.")


def test_a_program_waits_until_somebody_ticks_it(world):
    """It can take long, and the text audit alone often gives the result. Where that one can read nothing, the program stands ready."""
    add(world)
    add(world, id="glow-test", gives="note")
    desk = start(world, admin=True)
    id, own = send(desk), dict.fromkeys(["token-count", "first-token"], (True, True))
    waits = dict.fromkeys(["lamp-test", "glow-test"], (False, True))
    assert boxes(right(page(desk, f"/authenticate/{id}"))) == {SCALE: (True, True), **own, **waits}
    assert boxes(right(run(desk, id, SCALE, *own))) == waits
    ready = boxes(right(page(desk, f"/authenticate/{messages(desk)}")))
    assert {name for name, box in ready.items() if box == (True, True)} == {"lamp-test", "glow-test"}


def test_two_text_audits_have_one_line_together(world):
    """The higher of them counts, so neither gives the result on its own."""
    add(world)
    desk = start(world, admin=True)
    library = desk.app.state.studio.library
    library.add("Pie test", [SCALE], library.references()[0].id)
    id = send(desk)
    said = rows(right(run(desk, id, SCALE)))
    own = next(id for id in said if id.startswith("own-"))
    assert "Decides at 23 decibans Read 40 of 40. This computer, free. Decides together with Pie test." in said[SCALE]
    assert said[own].endswith("Decides at 23 decibans Reads 40 of 40. This computer, free. Decides together with Text audit.")
    assert said["lamp-test"].endswith("Decides at 23 decibans Reads 40 of 40. This computer, free.") and "Decides" not in said["token-count"]


def test_no_line_is_told_where_one_mechanism_decides(world):
    add(world, gives="note")
    desk = start(world, admin=True)
    text = page(desk, f"/authenticate/{send(desk)}")
    assert "Decides at" not in text
    alone = rows(right(page(desk, f"/authenticate/{messages(desk)}")))
    assert alone["lamp-test"].endswith("Note Reads 12 of 12. This computer, free.") and alone[SCALE].endswith("Decides The reference holds none of these prompts.")


def test_a_note_beside_one_mechanism_that_decides_says_where_it_stands(world):
    add(world, gives="note", says="'differs': 9")
    desk = start(world, admin=True)
    id = send(desk, 60, "fp8_other2")
    text = right(run(desk, id, SCALE, "lamp-test"))
    said, kept = rows(text), book(desk).load(id)
    audit, lamp = found(kept, SCALE), found(kept, "lamp-test")
    assert lamp["outcome"] == "other" and said["lamp-test"].endswith(f"It stands at {points(lamp['value'])} decibans after {lamp['answers']} responses.")
    assert said[SCALE].endswith(f"Enough after {audit['answers']} responses, at {points(audit['value'])} decibans.") and "It follows" not in text


def test_the_pointer_follows_the_mechanism_closest_to_its_line(world):
    add(world, says=UNEVEN, share=0.2)
    add(world, id="glow-test", gives="note", says="'differs': 1.2")
    desk = start(world, admin=True)
    id = send(desk)
    first = right(run(desk, id, SCALE))
    assert drawn(first) == way(found(book(desk).load(id), SCALE)) and "It follows Text audit, which stands closest to its line." in words(first)
    text = run(desk, id, "lamp-test", "glow-test")
    kept, side = book(desk).load(id), right(text)
    lamp = found(kept, "lamp-test")
    assert drawn(side) == way(lamp) and "The pointer counts in decibans. It follows Lamp test, which stands closest to its line." in words(side)
    assert f"The pointer stands at {points(lamp['value'])} decibans after 40 responses. The lines stand at +27 and \u221227 decibans." in side
    for one in kept.parts:
        if one["mechanism"] in (SCALE, "lamp-test", "glow-test"):
            assert rows(side)[one["mechanism"]].endswith(f"It stands at {points(one['value'])} decibans after {one['answers']} responses.")
    assert f"The pointer moved from {points(found(kept, SCALE)['value'])} to {points(lamp['value'])} decibans." in words(side) and " points" not in words(text)
    places, turns, trail = {copy["index"]: place for place, copy in enumerate(kept.responses, start=1)}, kept.turns(), lamp["detail"]["trail"]
    steps = [after - before for before, after in zip([0.0, *trail], trail)]
    assert moves(part(text, "Responses")) == {places[turn.index]: points(step) for turn, step in zip(turns, steps)} and len(set(map(points, steps))) == 3
    for name, head in re.findall(r'(?s)<details class="kind" open data-key="([^"]+)">\s*<summary>(.*?)</summary>', text):
        assert words(head).endswith(points(sum(step for copy, step in zip(kept.ordered(), steps) if copy["kind"] == name)))


def test_the_pointer_says_when_the_mechanism_it_follows_reached_its_line(world):
    add(world, says="'differs': 1.3")
    desk = start(world, admin=True)
    id = send(desk)
    said = words(right(run(desk, id, SCALE, "lamp-test")))
    assert "It follows Lamp test, which reached its line." in said and "closest" not in said and "Submit Differs" in said


def test_an_opened_response_tells_the_same_move_as_its_row(world):
    add(world, says=UNEVEN)
    desk = start(world, admin=True)
    id = send(desk)
    run(desk, id, "lamp-test")
    before = page(desk, f"/authenticate/{id}/responses/3")
    move = moves(page(desk, f"/authenticate/{id}"))[3]
    assert f"{move} decibans" in words(before) and "The real model" not in before, "the text audit has not read it yet"
    assert moves(run(desk, id, SCALE))[3] == move and book(desk).load(id).leading["mechanism"] == "lamp-test"
    opened = page(desk, f"/authenticate/{id}/responses/3?run=2")
    assert f"{move} decibans" in words(opened) and "The real model" in opened and opened.count("decibans") == 1


def test_a_run_that_goes_on_shows_the_mechanism_closest_to_its_line(world):
    add(world, says="'differs': 1.08")
    desk = start(world, admin=True)
    id = send(desk)
    run(desk, id, "lamp-test")
    lamp = found(book(desk).load(id), "lamp-test")

    def going(value):
        """The page while the text audit stands there."""
        live = [] if value is None else [{"name": "Text audit", "method": SCALE, "outcome": "not-enough", "value": value, "mark": 23.0103, "unit": "points", "answers": 2,
                                          "detail": {"trail": [4.0, value]}, "why": "", "mechanism": SCALE}]
        job = Job("authenticate", id, said="Reading the responses", view={"found": {SCALE: live} if live else {}, "answers": 2, "total": 40, "chosen": {SCALE}})
        desk.app.state.studio.jobs._jobs[job.id] = job
        return right(page(desk, f"/authenticate/{id}?run={job.id}"))

    assert lamp["value"] == pytest.approx(-13.4, abs=0.1) and drawn(going(None)) == drawn(going(9.0)) == way(lamp)
    text = going(16.0)
    assert drawn(text) == [4.0, 16.0]
    assert re.search(r'<button class="button wide" type="button" disabled>Reading the responses</button>', text) and "Run mechanisms" not in text


def test_a_program_that_decides_alone_moves_the_pointer_itself(world):
    """No reference holds what somebody asks in a coding session, so nothing else decides there."""
    add(world, says="'differs': 1.5")
    desk = start(world, admin=True)
    id = messages(desk)
    text = run(desk, id, "lamp-test")
    kept, said = book(desk).load(id), rows(right(text))
    assert kept.outcome == "differs" and f"The pointer stands at {points(kept.position)} decibans after 12 responses. The lines stand at +20 and" in text
    assert said["lamp-test"].endswith(f"This computer, free. Enough after 12 responses, at {points(kept.position)} decibans.") and "Decides at" not in text and "It follows" not in text
    assert set(moves(part(text, "Responses")).values()) == {points(-17.6 / 10)} and "Submit Differs" in words(right(text))


def test_the_page_proposes_as_many_more_responses_as_the_text_audit_needs(world):
    """The pace of a program is not known. One that stands far toward Differs would else ask for hundreds."""
    add(world, says="'differs': 1.05")
    desk = start(world, admin=True)
    id = send(desk)
    asked = lambda text: int(re.search(r'name="count" min="1" max="\d+" value="(\d+)"', text)[1])
    run(desk, id, "lamp-test")
    text = run(desk, id, SCALE)
    kept = book(desk).load(id)
    audit = found(kept, SCALE)
    assert kept.leading["mechanism"] == "lamp-test" and asked(text) == au.worth(audit["value"], audit["mark"]) == kept.more
    assert book(desk).load(messages(desk)).more == au.USUAL, "no text audit there tells a pace"


def test_a_program_that_goes_wrong_is_told_on_the_page(world):
    add(world, body="raise SystemExit(4)")
    desk = start(world, admin=True)
    id = send(desk)
    text = right(run(desk, id, SCALE, "lamp-test"))
    assert "Lamp test ended with status 4." in words(text) and "It stands at" in rows(text)[SCALE], "what the others found stays"
    assert boxes(text)["lamp-test"][1] and SCALE not in boxes(text)


def listing(world, *ids):
    """A guide with these mechanisms, named in the config."""
    config = world / "config.toml"
    config.write_text(config.read_text().replace("[studio]\n", f'[studio]\nguide = "{world}/guide.jsonl"\n', 1))
    written(world / "guide.jsonl", *(line(id, name=f"The {id}") for id in ids))


def test_a_mechanism_of_the_guide_that_a_program_runs_leaves_the_list(world):
    listing(world, "lamp-test", "glow")
    add(world)
    desk = start(world, admin=True)
    text = page(desk, f"/authenticate/{send(desk)}")
    assert "1 more mechanism" in words(more(text)) and re.findall(r'data-key="guide-([^"]+)"', text) == ["glow"] and "lamp-test" in rows(right(text))
    table = page(desk, "/mechanisms?tab=guide")
    assert "Not here yet 1" in words(table) and "The glow" in words(table) and "The lamp-test" not in words(table)


def test_a_guide_whose_mechanisms_all_run_shows_no_list(world):
    listing(world, "lamp-test")
    add(world)
    desk = start(world, admin=True)
    assert 'data-key="guide"' not in page(desk, f"/authenticate/{send(desk)}")
    text = page(desk, "/mechanisms?tab=guide")
    assert "Not here yet" not in words(text) and 'data-key="lamp-test"' in text, "the address of the empty list leads to the table"


def test_a_secret_in_the_words_of_a_program_is_masked(world):
    secret = DECOY_SECRETS[1]
    add(world, name=f"Lamp {secret}", looks_for=f"Warm {secret}", cost=secret)
    desk = start(world, admin=True)
    id = send(desk)
    for text in (page(desk, f"/authenticate/{id}"), run(desk, id, "lamp-test")):
        assert "lamp-test" in rows(right(text)) and secret not in text
    book(desk).end(id, UNCLEAR, desk.app.state.studio.reports)
    assert secret not in page(desk, f"/authenticate/{id}")


# the table of all mechanisms -----------------------------------------------------------------
def test_a_program_has_a_row_that_only_the_config_changes(world):
    add(world, needs=["text", "request"], models=["vendor/model-x", "other/model-y"], looks_for="how warm the words are")
    add(world, id="glow-test", gives="note", needs=["prompt"], models=[f"vendor/model-{n}" for n in range(5)])
    desk = start(world, admin=True)
    text = page(desk, "/mechanisms")
    row, note = (re.search(rf'(?s)<tr data-key="{id}">.*?</tr>', text)[0] for id in ("lamp-test", "glow-test"))
    assert words(row) == "Lamp test How warm the words are. This mechanism decides. The text and the full request model-x, model-y Named in your config"
    assert words(note) == ("Glow test How warm the words are. It gives a note and decides nothing. The prompt model-0, model-1, model-2 and 2 more model-3, model-4 "
                           "Named in your config")
    assert not re.search("<form|<a |<button|<input|<details", row + note) and "Mechanisms 5" in words(text)
    assert list(re.findall(r'<tr data-key="([^"]+)"', text))[-2:] == ["lamp-test", "glow-test"]
    for act in ("switch", "remove", "usual"):
        assert desk.post(f"/mechanisms/lamp-test/{act}").status_code == 404


def test_the_words_of_a_program_are_masked_and_safe_in_the_table(world):
    add(world, name="Lamp <b>", looks_for=f"Warm {DECOY_SECRETS[1]}", models=[f"vendor/{DECOY_SECRETS[1]}"])
    text = page(start(world, admin=True), "/mechanisms")
    assert "Lamp &lt;b&gt;" in text and "Lamp <b>" not in text and DECOY_SECRETS[1] not in text


def test_only_the_admin_finds_a_program(world):
    add(world)
    client = start(world)
    session = session_id(client, "audit1", "wl_node_same1")
    assert client.get("/mechanisms").status_code == 404 and client.get("/authenticate").status_code == 404
    assert not [path for path in ("/", f"/sessions/{session}", "/reports") if "Lamp test" in page(client, path)]


# the report ----------------------------------------------------------------------------------
FITS = "How well the responses fit the model"
WAYS = "OIV judged these responses in 2 ways. Each way has its own line, fixed before anybody read a response. The first one at its line gives the result."


def ended(client, id, outcome="") -> dict:
    """Ends a request the way its page does, and returns the report."""
    post(client, id, "end", outcome=outcome or book(client).load(id).outcome)
    return client.app.state.studio.reports.load(book(client).load(id).report)


def shown(client, report) -> str:
    return page(client, f"/reports/{report['id']}")


def test_the_report_draws_each_mechanism_up_to_its_own_line(world):
    add(world, says="'differs': 1.3, 'matches': 1 / 1.3", share=0.25)
    desk = start(world, admin=True)
    id = send(desk)
    run(desk, id, SCALE, "lamp-test", "token-count")
    kept, report = book(desk).load(id), ended(desk, id)
    text, audit, lamp = shown(desk, report), found(kept, SCALE), found(kept, "lamp-test")
    assert report["outcome"] == "differs" and (audit["answers"], lamp["answers"]) == (40, 23), "a share of a quarter takes 26 points"
    box, own = part(text, "Lamp test"), part(text, "Text audit")
    assert drawn(box) == way(lamp) and "Matches +26 Differs \u221226" in words(box) and "Read 23 responses Moves 0 up, 23 down Lines" in words(box) and "+26 and \u221226 points" in words(box)
    assert "A response that fits the model moves the pointer up. One that does not fit moves it down." in words(box) and "data-opens" not in box and "Every response" not in box
    assert drawn(own) == way(audit) and "Matches +21.2 Differs \u221221.2" in words(own) and "data-opens" in own and "Every response" in own
    assert text.index('aria-label="Lamp test"') < text.index('aria-label="Text audit"'), "the one that gave the result comes first"
    assert verdict(text).startswith("Differs OIV found a difference from the claimed model. It cannot say why. The host may run another version, another setup or "
                                    "another model. Enough after 23 of 40 responses. A host that serves the same model gets this result at most 1 time in 100.")
    assert table(text)[:2] == [["Lamp test", f"Enough after 23 responses, at {points(lamp['value'])} points.", "Differs"],
                               ["Text audit", f"It stands at {points(audit['value'])} points after 40 responses.", "Too little yet"]]
    assert WAYS in words(text) and "The authenticator ran Token count, Text audit and Lamp test on 40 responses." in told(text)[1] and "23 of 40" in page(desk, "/reports")


def test_a_response_of_the_text_audit_opens_beside_the_box_of_a_program(world):
    """Two boxes stand on the page, and only one of them holds responses."""
    add(world, says="'differs': 1.3")
    desk = start(world, admin=True)
    id = send(desk)
    run(desk, id, SCALE, "lamp-test")
    text = shown(desk, ended(desk, id))
    sources = [source.replace("&amp;", "&") for source in re.findall(r'data-src="(/reports/[^"]+)"', text)]
    assert len(sources) == 2 and all("The real model" in page(desk, source) or "Pointer" in page(desk, source) for source in sources)
    address = re.search(r'href="(/reports/[^"]+\?response=\d+[^"]*)"', page(desk, next(source for source in sources if "responses/" in source)))[1].replace("&amp;", "&")
    again = page(desk, address)
    assert "The real model" in part(again, "Text audit") and "The real model" not in part(again, "Lamp test")


def test_a_set_line_and_a_small_share_make_a_line_far_out(world):
    add(world, share=0.9)
    desk = start(world, admin=True)
    desk.app.state.studio.library.set_mark(SCALE, SCALE, 40.0)
    id = send(desk, 200, "fp8_other2")
    run(desk, id, SCALE)
    text = shown(desk, ended(desk, id))
    assert "Matches +50 Differs \u221250" in words(part(text, "Text audit")) and "OIV found a difference from Maker's service." in verdict(text)
    assert "gets this result at most 1 time in 10,000." in verdict(text), "that is what a line of 40 stands for, however many share it"
    assert "in 2 ways" not in words(text) and "Lamp test" not in words(text), "the program never ran"


def test_mechanisms_that_say_too_little_or_were_held_back(world):
    add(world, says="'differs': 1.01")
    desk = start(world, admin=True)
    id = send(desk)
    run(desk, id, SCALE, "lamp-test")
    said = verdict(shown(desk, ended(desk, id)))
    assert said.startswith(f"Can\u2019t tell {NOT_ENOUGH} Read all 40 responses.") and "at most" not in said
    id = send(desk, 60, "fp8_other2")
    run(desk, id, SCALE, "lamp-test")
    text = shown(desk, ended(desk, id, UNCLEAR))
    assert "The evidence said Differs. The authenticator held it back." in verdict(text) and WAYS in words(text)


def test_a_program_that_finds_a_match_says_how_far_that_goes(world):
    add(world, says="'differs': 0.7, 'matches': 1.4")
    desk = start(world, admin=True)
    id = send(desk)
    run(desk, id, SCALE, "lamp-test")
    said = verdict(shown(desk, ended(desk, id)))
    assert said.startswith("Matches OIV found no difference from the claimed model. Enough after 16 of 40 responses.") and "This result can miss a small change." in said
    assert "unusual responses" not in said, "that is what the text audit alone looks for"


def test_the_report_of_a_program_that_decides_alone(world):
    add(world, says="'differs': 1.5")
    desk = start(world, admin=True)
    id = messages(desk)
    run(desk, id, "lamp-test")
    kept, report = book(desk).load(id), ended(desk, id)
    text = shown(desk, report)
    assert drawn(part(text, "Lamp test")) == way(kept.leading) and "in 2 ways" not in words(text)
    assert "Differs OIV found a difference from the claimed model." in verdict(text) and "Enough after 12 of 12 responses." in verdict(text)
    assert table(text) == [["Lamp test", f"Enough after 12 responses, at {points(kept.position)} points.", "Differs"]]
    assert "This report holds nothing to attack" in page(desk, f"/attack?report={report['id']}")


def test_a_note_of_a_program_decides_nothing_in_the_report(world):
    add(world, gives="note", says="'differs': 9")
    desk = start(world, admin=True)
    id = send(desk)
    run(desk, id, "lamp-test")
    text = shown(desk, ended(desk, id))
    assert verdict(text).startswith("Can\u2019t tell Only notes ran, and a note decides nothing.") and "data-trail" not in text
    lamp = book(desk).load(id).parts[0]
    assert table(text) == [["Lamp test", f"It stands at {points(lamp['value'])} points after {lamp['answers']} responses.", "Not the same"]]
    assert "what a host says about itself" not in words(text) and "distance" not in words(text), "it read the responses themselves"
    id = send(desk, 60, "fp8_other2")
    run(desk, id, SCALE, "lamp-test")
    text = shown(desk, ended(desk, id))
    assert [row[0] for row in table(text)] == ["Text audit", "Lamp test"] and "Enough after" in table(text)[0][1] and text.count("data-trail") == 1
    assert "OIV found a difference from Maker's service." in verdict(text), "one mechanism decided, so all stays as it was"


def test_regular_people_see_each_scale_and_no_name(world):
    add(world, says="'differs': 1.6, 'matches': 1 / 1.6")
    desk = start(world, admin=True)
    first, second = send(desk), messages(desk)
    run(desk, first, SCALE, "lamp-test"), run(desk, second, "lamp-test")
    both, alone = (ended(desk, id) for id in (first, second))
    config = world / "config.toml"
    config.write_text(config.read_text().replace("admin = true\n", ""))
    regular = start(world)
    for report, scales in ((both, 2), (alone, 1)):
        text = shown(regular, report)
        assert not [word for word in ("Lamp test", "Text audit", "mechanism", "authenticat", "share", "deciban") if word in words(text)], words(text)
        assert "Differs OIV found a difference from the claimed model." in verdict(text) and text.count("data-trail") == scales
        assert f"<h2>{FITS}</h2>" in part(text, FITS) and "Matches +" in words(part(text, FITS)) and (WAYS in words(text)) is (scales == 2)
    text = shown(regular, both)
    assert text.index(FITS) < text.index("<h2>Compared with Maker&#39;s service</h2>") and "data-opens" in part(text, "Compared with Maker&#39;s service")


def test_a_report_that_somebody_changed_by_hand_still_opens(world):
    add(world)
    desk = start(world, admin=True)
    id = send(desk)
    run(desk, id, SCALE, "lamp-test")
    whole = ended(desk, id)
    odd = [{"lines": lines} for lines in ("x", [23.0], {"Text audit": "x", "Lamp test": None}, {"Text audit": -5}, {"Text audit": 1e300}, {"Text audit": 1e11}, {"Lamp test": True},
                                          {"<b>": 23.0, "Text audit": 23.0}, {"Lamp test": 0.0})]
    for at, change in enumerate(odd):
        name = write(desk, {**whole, "authentication": {**whole["authentication"], **change}}, f"20270115-08000{at % 10}-abc12{at // 10}")
        text = page(desk, f"/reports/{name}")
        assert "<b>" not in text and "nan" not in words(text), change
    for change in ({"detail": {}}, {"detail": {"trail": "x"}}, {"value": None}, {"mark": None}, {"unit": None}, {"answers": "x"}, {"outcome": "x"}):
        page(desk, f"/reports/{write(desk, {**whole, 'mechanisms': [{**one, **change} for one in whole['mechanisms']]})}")
