"""Sending responses of a session for an authentication. The way in, the pick that stands ready, the boxes, and what the buyer hears."""
import html
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from conftest import build_audit_world, line, write_jsonl
from helpers import EVERY, Maker
from oiv import authentication as au
from oiv.sessions import opencode
from oiv.sessions.probe_runs import load_turns
from oiv.studio import words as said_by_oiv
from oiv.studio.pages import reports as report_pages
from oiv.studio.pages.verification import places, ranges
from oiv.verify import SCALE, UNCLEAR
from studio_kit import ALL, page, part, session_id, start, words
from test_opencode import Database, text, tool
from test_page_proofs import made as with_a_proof, proof_of
from test_proofs import world as proofs_world  # noqa: F401
from test_verifying import Told

LATE = 1_800_000_000.0 + 9 * 86400  # after every session of the made-up audit
NODE, HERE = shutil.which("node"), Path(__file__).resolve().parent


@pytest.fixture
def client(tmp_path):
    return start(build_audit_world(tmp_path / "world"), admin=True)


@pytest.fixture
def some(client):
    """A session with 40 responses to 5 prompts."""
    return session_id(client, "audit1", "fp8_other2")


@pytest.fixture(scope="module")
def reading(tmp_path_factory):
    """One studio for all tests that keep nothing in it."""
    return start(build_audit_world(tmp_path_factory.mktemp("reading") / "world"), admin=True)


@pytest.fixture(scope="module")
def forty(reading):
    """Its session with 40 responses to 5 prompts."""
    return session_id(reading, "audit1", "fp8_other2")


@pytest.fixture
def coding(tmp_path):
    """A studio and a coding session of 14 messages. One failed, and the model still writes to the last one."""
    root = build_audit_world(tmp_path / "world")
    database = Database(root / "code.db")
    made = database.session()
    for n in range(12):
        database.user(made, f"Fix file {n}.", 100 * n)
        database.step(made, 100 * n + 1, tool("read", {"path": f"{n}.txt"}, "x"), finish="tool-calls")
        database.step(made, 100 * n + 9, text(f"I fixed file {n}."))
    database.user(made, "This one fails.", 5000)
    database.failed(made, 5001)
    database.user(made, "This one still runs.", 6000)
    database.running(made, 6001, text("I start"))
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[source]]\nname = "code"\nadapter = "opencode"\ndatabase = "{root}/code.db"\n')
    client = start(root, admin=True)
    return client, next(s.id for s in client.app.state.studio.workspace.sessions if s.kind == opencode.KIND)


def late(client, name, records):
    """Adds a session to the made-up audit and returns its id."""
    write_jsonl(client.app.state.studio.config_path.parent / "runs" / "late" / f"fp8_{name}.jsonl", records)
    page(client, ALL)  # the next page finds the new file
    return session_id(client, "late", f"fp8_{name}")


def many(per_question, questions=None):
    more = {"questions": questions} if questions else {}
    return [line(a.question, a.text, ts=LATE + i, provider="hub:Late", first=a.first_token, id=f"late-{i}") for i, a in enumerate(Maker().answers(per_question, seed=9, **more))]


def book(client):
    return au.Authentications(client.app.state.studio.home)


def drawn(client, chosen, count, before=()):
    """The pick OIV makes for a session, in its order."""
    studio = client.app.state.studio
    session = studio.workspace.session(chosen)
    turns = load_turns(session)
    offers = au.offers(session, turns, au.known(studio.library, session, turns))
    return au.draw([offer for offer in offers if offer.index not in before], count, session.id)


def numbers(ranged):
    """The places behind ranges, read by another hand than the one of the program."""
    ends = [one.partition("-") for one in ranged.split(",") if one]
    return [n for first, _, last in ends for n in range(int(first), int(last or first) + 1)]


def field(piece, name):
    return html.unescape(re.search(rf'<input [^>]*name="{name}" value="([^"]*)"', piece)[1])


def seen(piece):
    """What a piece of a page says without the parts that are hidden."""
    return words(re.sub(r"(?s)<(\w+)[^>]* hidden[ >].*?</\1>", " ", piece))


def choosing(client, chosen, count=""):
    """The whole page while somebody chooses, and its pane."""
    whole = page(client, f"/sessions/{chosen}/verify?choose={count}")
    return whole, part(whole, "Authentication")


def rows(whole):
    """Each row of a session as what it says and the places behind its box, or None where it has no box."""
    found = re.findall(r'(?s)<li data-key="[^"]*">(<label class="pickbox".*?</label>)?<details class="asked"[^>]*>\s*<summary>(.*?)</summary>', whole)
    return [(words(said), numbers(re.search(r'data-places="([^"]*)"', box)[1]) if box else None) for box, said in found]


def addresses(whole):
    return [html.unescape(address) for address in re.findall(r'<details class="asked"[^>]* data-src="([^"]*)"', whole)]


def send(client, chosen, picked, **more):
    """Presses the button and returns the newest request of the session."""
    answer = client.post(f"/sessions/{chosen}/send", data={"picked": picked, **more}, follow_redirects=False)
    assert (answer.status_code, answer.headers["location"]) == (303, f"/sessions/{chosen}/verify")
    return book(client).of(chosen)


def run(client, kept):
    au.run(client.app.state.studio.library, book(client), kept.id, {SCALE}, Told())
    return book(client).load(kept.id)


def end(client, kept, outcome):
    return book(client).end(kept.id, outcome, client.app.state.studio.reports)


# the way in ------------------------------------------------------------------------------------
def test_a_session_can_be_sent_from_under_the_button_that_verifies_it(reading, forty):
    pane = part(page(reading, f"/sessions/{forty}/verify"), "Verification")
    assert re.findall(r'<a class="button[^"]*" href="([^"]*)">Send for authentication</a>', pane) == [f"/sessions/{forty}/verify?choose=100"]
    said = words(pane)
    assert said.index("Verify inference") < said.index("It sends nothing.") < said.index("Send for authentication")


def test_a_session_that_no_mechanism_fits_can_still_be_sent(reading):
    said = words(part(page(reading, f"/sessions/{session_id(reading, 'audit_thinking', 'wl_node_same0')}/verify"), "Verification"))
    assert "Verify inference" not in said and "Send for authentication" in said, "it holds 10 responses, the fewest a request takes"


def test_a_session_with_too_few_responses_that_came_back_says_how_many_it_takes(client):
    nine = late(client, "nine", [line("t1-fruit", "Pear", ts=LATE + n) for n in range(9)] + [line("t1-fruit", "", status=502, ts=LATE + 9)])
    for chosen, holds in ((session_id(client, None, "gamma"), 3), (nine, 9)):
        plain = page(client, f"/sessions/{chosen}/verify")
        assert "Send for authentication" not in plain and page(client, f"/sessions/{chosen}/verify?choose=10") == plain
        assert words(part(plain, "Verification")).endswith(f"An authentication takes at least 10 responses. This session holds {holds}.")


def test_a_response_with_a_proof_cannot_be_sent(tmp_path, proofs_world):  # noqa: F811
    client = with_a_proof(tmp_path)
    chosen = proof_of(client).id
    plain = page(client, f"/sessions/{chosen}/verify")
    assert "Verify inference" in plain and "uthentication" not in words(plain) and page(client, f"/sessions/{chosen}/verify?choose=10") == plain
    assert send(client, chosen, "0-9") is None


def test_the_way_in_waits_while_a_verification_runs(client, some):
    jobs, done = client.app.state.studio.jobs, threading.Event()
    jobs.threaded = True
    job = jobs.start("verify", some, lambda job: done.wait(30))
    try:
        assert "Send for authentication" not in page(client, f"/sessions/{some}/verify?run={job.id}")
    finally:
        done.set()


# the pick --------------------------------------------------------------------------------------
def test_a_pick_stands_ready_so_that_one_press_sends_it(reading):
    chosen = session_id(reading, "ref", "wl_node_maker")  # it holds 200
    whole, pane = choosing(reading, chosen, 100)
    assert field(pane, "choose") == "100" and numbers(field(pane, "picked")) == sorted(drawn(reading, chosen, 100))
    assert f'method="post" action="/sessions/{chosen}/send"' in pane and " disabled" not in pane
    assert re.fullmatch(r"Authentication Responses (Pick )?Send 100 responses OIV picked these at random\. Nothing leaves this computer\. Cancel", seen(pane))
    assert f'href="/sessions/{chosen}/verify">Cancel</a>' in pane
    assert "Verify inference" not in whole and 'name="mechanism"' not in whole
    assert re.search(r'<input type="number" name="choose"[^>]* autocomplete="off"', pane), "a browser that goes back would put an older number beside this pick"


@pytest.mark.parametrize("asked, count", [("40", 40), ("12", 12), ("0", 0), ("", 40), ("none", 40), ("-5", 40), ("1e9", 40), ("5000", 40), ("9" * 40, 40)])
def test_another_number_makes_another_pick_and_never_more_than_the_session_holds(reading, forty, asked, count):
    _, pane = choosing(reading, forty, asked)
    assert field(pane, "choose") == str(count) and numbers(field(pane, "picked")) == sorted(drawn(reading, forty, count))
    assert f"Send {count} responses" in words(pane)


@pytest.mark.parametrize("count, line_of_it", [(0, "Choose at least 10."), (9, "Choose at least 10."), (10, ""), (300, ""), (301, "Choose at most 300.")])
def test_a_pick_too_small_or_too_large_says_so_and_its_button_rests(reading, count, line_of_it):
    _, pane = choosing(reading, late(reading, "large", many(70)), count)
    button = re.search(r'<button class="button main[^>]*>', pane)[0]
    assert (" disabled" in button) == bool(line_of_it)
    assert f"Send {count} responses {line_of_it or 'OIV picked these at random. Nothing leaves this computer.'} Cancel" in seen(pane)


def test_a_pick_of_everything_is_not_called_a_pick_at_random(client, some):
    assert "Send 40 responses This session holds no others. Nothing leaves this computer. Cancel" in seen(choosing(client, some)[1])
    assert "Send 39 responses OIV picked these at random." in seen(choosing(client, some, 39)[1])
    book(client).ask(send(client, some, "0-29").id, 21)
    assert "Send 10 responses This session holds no others." in seen(choosing(client, some)[1])


def test_a_change_of_the_list_leaves_the_pick_open(reading, forty):
    shows = lambda whole: re.search(r'(?s)<form class="shows".*?</form>', whole)[0]
    assert '<input type="hidden" name="choose" value="12">' in shows(choosing(reading, forty, 12)[0])
    assert 'name="choose"' not in shows(page(reading, f"/sessions/{forty}/verify"))


def test_the_keyboard_starts_beside_the_button_and_not_before_every_prompt(reading, forty):
    """The page puts the keyboard on the element that names itself a heading. A long session has over a hundred stops before its button."""
    headings = lambda whole: re.findall(r"<(h\d)[^>]* data-heading>([^<]*)<", whole)
    assert headings(choosing(reading, forty, 12)[0]) == [("h2", "Authentication")]
    assert headings(page(reading, f"/sessions/{forty}/verify")) == [("h1", "Other2")]


# the boxes -------------------------------------------------------------------------------------
def test_each_prompt_has_a_box_and_says_how_many_of_its_responses_the_pick_holds(reading, forty):
    whole, pane = choosing(reading, forty, 12)
    picked, found = set(numbers(field(pane, "picked"))), rows(whole)
    assert sorted(place for _, behind in found for place in behind) == list(range(40)) and [len(behind) for _, behind in found] == [8] * 5
    for said, behind in found:
        assert said.endswith(f" {len(picked & set(behind))} of 8"), said
    assert len(re.findall(r'<label class="pickbox" hidden><input type="checkbox" data-places="[\d,-]+" aria-label="Responses to [^"]+"></label>', whole)) == 5
    assert " of 8" not in words(page(reading, f"/sessions/{forty}/verify")) and "pickbox" not in page(reading, f"/sessions/{forty}/verify")


def test_what_did_not_come_back_has_no_box(client):
    chosen = late(client, "flaky", [line("t1-fruit", "Pear", ts=LATE + n) for n in range(11)] + [
        line("t1-fruit", "", status=502, ts=LATE + 20), line("t1-tool", "", status=502, ts=LATE + 21), line("t3-rivers", "Rivers", ts=LATE + 22)])
    whole, pane = choosing(client, chosen)
    assert [(said.rsplit(". ", 1)[1], behind) for said, behind in rows(whole)] == [("11 of 11", list(range(11))), ("0 responses", None), ("1 of 1", [13])]
    assert "Send 12 responses" in words(pane)
    opened = page(client, addresses(whole)[0])
    assert re.findall(r'data-places="(\d+)"', opened) == [str(n) for n in range(11)] and opened.count("Failed with status 502") == 1


def test_each_response_of_an_opened_row_has_a_box_of_its_own(reading, forty):
    whole, _ = choosing(reading, forty, 12)
    for address, (_, behind) in zip(addresses(whole), rows(whole)):
        opened = page(reading, address)
        assert [int(place) for place in re.findall(r'<label class="pickbox" hidden><input type="checkbox" data-places="(\d+)" aria-label="[^"]+"></label>', opened)] == behind
        assert "pickbox" not in page(reading, address.partition("?")[0])


def test_a_long_session_takes_no_more_elements_than_a_short_one(client):
    short, long = late(client, "short", many(8)), late(client, "long", many(80))
    elements = [len(re.findall(r"<\w", choosing(client, chosen, 40)[0])) for chosen in (short, long)]
    assert elements[0] == elements[1]


def test_a_session_ten_times_as_long_as_usual_opens_in_no_time(tmp_path):
    client = start(build_audit_world(tmp_path / "world", wide=True), admin=True)
    chosen = late(client, "long", many(80, EVERY))
    page(client, f"/sessions/{chosen}/verify")
    began = time.perf_counter()
    whole, pane = choosing(client, chosen, 100)
    took = time.perf_counter() - began
    assert len(rows(whole)) == 55 and len(numbers(field(pane, "picked"))) == 100 and took < 0.5


def test_a_message_of_a_coding_session_is_one_row_with_one_box(coding):
    client, chosen = coding
    whole, pane = choosing(client, chosen)
    found = rows(whole)
    assert [behind for _, behind in found] == [[n] for n in range(12)] + [None, None], "one failed, and one still runs"
    assert found[3][0] == "Fix file 3. 2 calls" and 'aria-label="Response to Fix file 3."' in whole
    assert "Send 12 responses" in words(pane) and field(pane, "picked") == "0-11"
    assert "pickbox" not in page(client, addresses(whole)[3])


# the script ------------------------------------------------------------------------------------
class Boxes:
    """The page of a session as the script finds it, and what it shows after each thing that happens to it."""

    def __init__(self, client, chosen, count):
        self.client, self.chosen = client, chosen
        whole, self.pane = choosing(client, chosen, count)
        self.drawn, self.said = field(self.pane, "picked"), [said for said, behind in rows(whole) if behind]
        self.rows = [ranges(behind) for _, behind in rows(whole) if behind]
        self.limits = dict(re.findall(r'data-(least|most|all)="(\d+)"', self.pane))

    def after(self, *steps):
        given = {"action": f"/sessions/{self.chosen}/send", "limits": self.limits, "drawn": self.drawn, "rows": self.rows, "steps": steps}
        done = subprocess.run([NODE, str(HERE / "choose_driver.mjs"), str(HERE.parent / "src/oiv/studio/static/choose.js"), json.dumps(given)],
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)


@pytest.fixture
def boxed(reading, forty):
    if NODE is None:
        pytest.skip("node is not installed")
    return Boxes(reading, forty, 12)


def test_the_boxes_start_out_as_the_server_counted_them(boxed):
    (first,) = boxed.after()
    assert [said.rsplit(" ", 3)[1:] for said in boxed.said] == [said.split() for _, _, said in first["boxes"]]
    assert {state for _, state, _ in first["boxes"]} <= {"on", "off", "mixed"} and "mixed" in {state for _, state, _ in first["boxes"]}
    assert first["picked"] == boxed.drawn and first["number"] == "12" and first["button"] == "Send 12 responses"
    assert first["says"] == ["drawn"] and not first["rests"]


def test_a_box_puts_all_of_its_row_in_or_takes_it_out(boxed):
    mixed = next(places for places, state, _ in boxed.after()[0]["boxes"] if state == "mixed")
    before, on, off = boxed.after(["press", mixed], ["press", mixed])
    picked = [set(numbers(shown["picked"])) for shown in (before, on, off)]
    behind = set(numbers(mixed))
    assert picked[1] == picked[0] | behind and picked[2] == picked[0] - behind
    assert [next((state, said) for places, state, said in shown["boxes"] if places == mixed) for shown in (on, off)] == [("on", "8 of 8"), ("off", "0 of 8")]
    assert on["says"] == ["hand"] and on["button"] == f"Send {len(picked[1])} responses" and on["number"] == str(len(picked[1]))
    assert all(ranges(places(shown["picked"])) == shown["picked"] for shown in (before, on, off)), "the server writes the same ranges"


def test_the_button_rests_while_the_choice_is_too_small_or_too_large(boxed):
    everything = [["press", places] for places, state, _ in boxed.after()[0]["boxes"] for _ in range(1 if state == "on" else 2)]
    none = boxed.after(*everything)[-1]
    assert (none["picked"], none["button"], none["rests"], none["says"]) == ("", "Send 0 responses", True, ["few"])
    all_of_it = boxed.after(*everything, *(["press", places] for places in boxed.rows))[-1]
    assert (all_of_it["picked"], all_of_it["rests"], all_of_it["says"]) == ("0-39", False, ["all"])
    boxed.rows.append("1000-1299")
    full, over = boxed.after(*everything, ["press", "1000-1299"], ["press", boxed.rows[0]])[-2:]
    assert (full["button"], full["rests"], full["says"]) == ("Send 300 responses", False, ["hand"])
    assert (over["button"], over["rests"], over["says"]) == ("Send 308 responses", True, ["many"])


def test_boxes_that_come_later_follow_the_choice_and_lead_it_too(boxed):
    row = boxed.rows[0]
    single = [str(place) for place in numbers(row)]
    first, filled, less, again = boxed.after(["fills", single], ["press", single[0]], ["press", single[0]])
    picked = set(numbers(boxed.drawn))
    assert {places: state for places, state, _ in filled["boxes"][5:]} == {one: "on" if int(one) in picked else "off" for one in single}
    assert set(numbers(less["picked"])) == picked ^ {int(single[0])} and less["says"] == ["hand"]
    assert next(said for places, _, said in less["boxes"] if places == row) == f"{len((picked ^ {int(single[0])}) & set(numbers(row)))} of 8"
    assert again == filled, "the same pick again counts as the one at random"


def test_a_page_that_comes_again_keeps_the_choice_and_another_pick_ends_it(boxed):
    row, other = boxed.rows[0], field(choosing(boxed.client, boxed.chosen, 20)[1], "picked")
    first, chosen, same, asked, new, gone, back = boxed.after(["press", row], ["comes", boxed.drawn], ["asks"], ["comes", other], ["comes", None], ["comes", boxed.drawn])
    assert chosen["picked"] != first["picked"] and same == chosen, "the page came again with every box off"
    assert new["picked"] == other and new["says"] == ["drawn"] and gone is None and back == {**first, "focused": 1}
    assert boxed.after(["press", row], ["asks"], ["comes", boxed.drawn])[-1] == {**first, "focused": 1}, "somebody asked for a pick of that size again"


def test_somebody_who_looks_at_the_details_of_a_response_finds_their_choice_again(boxed):
    first, chosen, details, back, given_up, anew = boxed.after(["press", boxed.rows[0]], ["leaves"], ["comes", boxed.drawn], ["comes", None], ["comes", boxed.drawn])
    assert chosen != first and details is None and back == chosen
    assert given_up is None and anew == first, "the page of the session without boxes means that somebody sent the choice or gave it up"


def test_nothing_goes_out_while_another_number_waits_for_its_pick(boxed):
    """Somebody types a number and presses the button at once. The browser sends the number first, and the old pick must stay here."""
    other = field(choosing(boxed.client, boxed.chosen, 20)[1], "picked")
    seen_so_far = boxed.after(["asks"], ["fills", ["3"]], ["comes", other], ["comes", other], ["asks"], ["comes", None], ["comes", other])
    assert [shown and shown["rests"] for shown in seen_so_far] == [False, True, True, False, False, True, None, False], "a row that fills in does not wake the button"
    assert [shown and shown["focused"] for shown in seen_so_far] == [0, 0, 0, 1, 1, 1, None, 1], "the field keeps the keyboard, so the arrow keys can go on"


# sending ---------------------------------------------------------------------------------------
def test_a_press_sends_the_pick_that_stood_ready(client, some):
    kept = send(client, some, field(choosing(client, some, 20)[1], "picked"))
    assert [copy["index"] for copy in kept.responses] == drawn(client, some, 20) and kept.state == au.OPEN
    assert (kept.record[0]["count"], kept.record[0]["of"], kept.record[0]["how"]) == (20, 40, au.AT_RANDOM)
    assert (kept.buyer["host"], kept.buyer["session"], kept.model) == ("Other2 via Hub", some, client.app.state.studio.workspace.session(some).claimed_model)


def test_a_pick_that_somebody_changed_counts_as_made_by_hand(client, some):
    kept = send(client, some, "0-9,15")
    assert [copy["index"] for copy in kept.responses] == [*range(10), 15] and kept.record[0]["how"] == au.BY_HAND


def test_the_messages_of_a_coding_session_can_be_sent(coding):
    client, chosen = coding
    kept = send(client, chosen, field(choosing(client, chosen)[1], "picked"))
    assert {copy["index"] for copy in kept.responses} == set(range(12)) and {copy["kind"] for copy in kept.responses} == {au.TOOLS}
    assert kept.kind == opencode.KIND and kept.record[0]["how"] == au.AT_RANDOM


@pytest.mark.parametrize("picked", ["x", "1-", "-1", "1--3", "1,,2", "1,", ",1", "0-9 ", "1-2-3", "9-0", "1.5", "+1", "\u0661", "0-9\n", "0x10", "1e3", "9" * 5000, "0-" + "9" * 30])
def test_a_choice_that_makes_no_sense_is_refused_in_a_sentence(reading, forty, picked):
    assert send(reading, forty, picked) is None
    assert "OIV could not read your choice. Choose again." in words(page(reading, f"/sessions/{forty}/verify"))


@pytest.mark.parametrize("picked, why", [
    ("", "An authentication needs at least 10 responses."), ("0-8", "An authentication needs at least 10 responses."),
    ("0-300", "At once you can send at most 300 responses."), ("0-999999999", "At once you can send at most 300 responses."),
    ("0-9," * 20_000 + "0", "At once you can send at most 300 responses."), ("0-9,5", "You chose a response twice."),
    ("0-9,40", "This session does not hold every response you chose.")])
def test_a_choice_that_cannot_go_out_is_refused_at_once(reading, forty, picked, why):
    began = time.perf_counter()
    assert send(reading, forty, picked) is None and time.perf_counter() - began < 1
    pane = part(page(reading, f"/sessions/{forty}/verify"), "Session")
    assert re.search(r'<p class="trouble" role="alert">([^<]*)</p>', pane)[1] == why
    assert "trouble" not in part(page(reading, f"/sessions/{forty}/verify"), "Session"), "it is told once"


def test_places_and_ranges_say_the_same():
    for chosen in ([], [3], [3, 4], [0, 1, 2, 7, 9, 10], list(range(300))):
        assert places(ranges(chosen)) == numbers(ranges(chosen)) == chosen
    assert ranges([25, 3, 20, 17, 21, 22, 23, 24]) == "3,17,20-25"


def test_a_session_waits_for_its_result_before_it_can_be_sent_again(client, some):
    first = send(client, some, "0-9")
    assert send(client, some, "10-19") == first and len(book(client).all()) == 1
    assert "You sent responses of this session already. Wait for the result." in words(page(client, f"/sessions/{some}/verify"))
    assert page(client, f"/sessions/{some}/verify?choose=20") == page(client, f"/sessions/{some}/verify")


def test_a_request_that_ended_while_the_buyer_chose_takes_no_more(client, some):
    kept = send(client, some, "0-9")
    book(client).ask(kept.id, 12)
    pane = choosing(client, some)[1]
    end(client, kept, UNCLEAR)
    assert field(pane, "request") == kept.id and send(client, some, field(pane, "picked"), request=kept.id).id == kept.id
    assert "This authentication has ended." in words(page(client, f"/sessions/{some}/verify")) and len(book(client).all()) == 1


def test_a_session_that_grew_while_the_pick_stood_ready_still_sends_a_pick_at_random(client):
    """Nobody chose anything by hand here, so the record must not say so."""
    records = many(12)
    chosen = late(client, "growing", records[:-15])
    pane = choosing(client, chosen, 20)[1]
    before = field(pane, "picked")
    assert late(client, "growing", records) == chosen and ranges(drawn(client, chosen, 20)) != before == field(pane, "drawn")
    kept = send(client, chosen, before, drawn=before)
    assert [copy["index"] for copy in kept.responses] == drawn(client, chosen, 20)
    assert (kept.record[0]["how"], kept.record[0]["of"]) == (au.AT_RANDOM, 60)


def test_two_presses_at_the_same_moment_make_one_request(client, some, monkeypatch):
    copies = au.sending
    monkeypatch.setattr(au, "sending", lambda *a, **k: (time.sleep(0.2), copies(*a, **k))[1])
    presses = [threading.Thread(target=send, args=(client, some, "0-9")) for _ in range(2)]
    for one in presses:
        one.start()
    for one in presses:
        one.join()
    assert len(book(client).all()) == 1


def test_a_session_that_cannot_be_read_just_now_sends_nothing_and_says_why(client, some, monkeypatch):
    monkeypatch.setattr("oiv.studio.pages.verification.load_turns", lambda session: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    assert send(client, some, "0-9") is None
    whole = page(client, f"/sessions/{some}/verify?choose=10")
    assert "OIV could not read this session." in words(whole) and "Send for authentication" not in whole and 'name="picked"' not in whole
    assert client.post("/sessions/none/send", data={"picked": "0-9"}).status_code == 404


# what became of it -----------------------------------------------------------------------------
def test_the_buyer_sees_what_went_out_and_when_and_nothing_of_the_reading(client, some):
    kept = run(client, send(client, some, "0-29"))
    whole = page(client, f"/sessions/{some}/verify")
    assert kept.position is not None and words(part(whole, "Authentication")) == f"You sent 30 responses for authentication. {said_by_oiv.when(kept.at)}"
    assert "Send for authentication" not in whole and "Verify inference" in whole
    assert whole.index('aria-label="Verification"') < whole.index('aria-label="Authentication"') < whole.index("Verify inference")


def test_the_page_asks_again_until_the_result_is_there(client, some):
    lives = lambda: re.search(r'<section [^>]*aria-label="Authentication"[^>]*>', page(client, f"/sessions/{some}/verify"))[0].count("data-live=")
    kept = send(client, some, "0-9")
    assert lives() == 1
    book(client).ask(kept.id, 5)
    assert lives() == 1, "the authenticator can end it while it waits for the buyer"
    end(client, kept, UNCLEAR)
    assert lives() == 0


def test_a_call_for_more_responses_names_the_number_and_leads_to_a_pick_of_that_size(client, some):
    first = send(client, some, field(choosing(client, some, 20)[1], "picked"))
    book(client).ask(first.id, 12)
    whole = page(client, f"/sessions/{some}/verify")
    block = part(whole, "Authentication")
    assert words(block) == "The authenticator needs 12 more responses. Choose 12 more" and f'href="/sessions/{some}/verify?choose=12"' in block
    assert "Send for authentication" not in whole
    gone = [copy["index"] for copy in first.responses]
    for count in (12, ""):  # without a number the pick holds as many as somebody asked for
        choice, pane = choosing(client, some, count)
        assert field(pane, "choose") == "12" and numbers(field(pane, "picked")) == sorted(drawn(client, some, 12, before=gone))
    second = send(client, some, field(pane, "picked"))
    assert second.id == first.id and [len(sent) for sent in second.sent] == [20, 12] and second.state == au.OPEN
    assert (second.record[-1]["how"], second.record[-1]["of"]) == (au.AT_RANDOM, 20)
    assert f"You sent 32 responses for authentication. {said_by_oiv.when(second.record[-1]['at'])}" in words(page(client, f"/sessions/{some}/verify"))


def test_what_went_out_already_has_no_box_and_says_so(client, some):
    fruit = rows(choosing(client, some, 40)[0])[0][1]
    first = send(client, some, ranges([*fruit, *(n for n in range(40) if n not in fruit)][:12]))
    book(client).ask(first.id, 5)
    whole, pane = choosing(client, some, 5)
    found, gone = rows(whole), {copy["index"] for copy in first.responses}
    assert found[0][0].endswith(" 8 sent") and found[0][1] is None
    assert sorted(place for _, behind in found[1:] for place in behind) == [n for n in range(40) if n not in gone]
    opened = [page(client, address) for address in addresses(whole)]
    assert sum(piece.count(">Sent<") for piece in opened) == 12 and sum(piece.count('type="checkbox"') for piece in opened) == 28
    assert "Send 5 responses" in seen(pane) and " disabled" not in pane, "the 10 count for the first sending alone"
    _, none = choosing(client, some, 0)
    assert "Choose at least 1." in seen(none) and " disabled" in none


def test_a_message_that_went_out_already_says_so(coding):
    client, chosen = coding
    book(client).ask(send(client, chosen, "0-10").id, 1)
    whole, pane = choosing(client, chosen)
    assert rows(whole)[3] == ("Fix file 3. Sent", None) and rows(whole)[11] == ("Fix file 11. 2 calls", [11]) and "Send 1 response " in words(pane)
    assert "The authenticator needs 1 more response. Choose 1 more" in words(page(client, f"/sessions/{chosen}/verify"))


def test_a_row_that_was_open_before_a_sending_is_filled_anew_after_it(client, some):
    before = addresses(choosing(client, some, 12)[0])
    book(client).ask(send(client, some, "0-9").id, 12)
    assert not set(before) & set(addresses(choosing(client, some, 12)[0])), "the same address would keep the boxes of what went out"


def test_a_session_that_holds_fewer_than_somebody_needs_offers_what_it_holds(client, some):
    book(client).ask(send(client, some, "0-29").id, 21)
    block = part(page(client, f"/sessions/{some}/verify"), "Authentication")
    assert words(block) == "The authenticator needs 21 more responses. This session holds 10 more. Choose 10 more" and "?choose=10" in block
    assert field(choosing(client, some)[1], "choose") == "10"


def test_a_session_that_holds_none_says_so(client, some):
    book(client).ask(send(client, some, "0-39").id, 21)
    whole = page(client, f"/sessions/{some}/verify")
    assert words(part(whole, "Authentication")) == "The authenticator needs 21 more responses. This session holds no more responses."
    assert "Send for authentication" not in whole and page(client, f"/sessions/{some}/verify?choose=21") == whole


def test_a_session_that_cannot_be_read_just_now_does_not_say_how_much_it_holds(client, some, monkeypatch):
    session = client.app.state.studio.workspace.session(some)
    book(client).ask(book(client).open(session, "Other2 via Hub", *au.sending(session, load_turns(session), set(), range(10))), 21)
    monkeypatch.setattr("oiv.studio.pages.verification.load_turns", lambda session: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    assert words(part(page(client, f"/sessions/{some}/verify"), "Authentication")) == "The authenticator needs 21 more responses."


def test_a_request_that_somebody_broke_by_hand_is_passed_over(client, some):
    kept = send(client, some, "0-9")
    path = book(client).path(kept.id)
    held = json.loads(path.read_text(encoding="utf-8"))
    for step in ({"did": "asked", "count": "-3"}, {"did": "ended", "outcome": "<b>great</b>"}):
        path.write_text(json.dumps({**held, "record": [*held["record"], {"at": kept.at, **step}]}), encoding="utf-8")
        whole = page(client, f"/sessions/{some}/verify")
        assert 'aria-label="Authentication"' not in whole and "Send for authentication" in whole


def test_while_the_authenticator_waits_the_way_on_is_the_one_dark_button(client, some):
    dark = lambda: [words(one) for one in re.findall(r'(?s)<(?:a|button) class="button[^"]* main\b[^>]*>.*?</(?:a|button)>', part(page(client, f"/sessions/{some}/verify"), "Verification"))]
    assert dark() == ["Verify inference"]
    kept = send(client, some, "0-9")
    assert dark() == ["Verify inference"]
    book(client).ask(kept.id, 5)
    assert dark() == ["Choose 5 more"]


def test_the_result_comes_back_with_its_sentence_and_its_report(tmp_path):
    client = start(build_audit_world(tmp_path / "world", wide=True), admin=True)
    chosen = session_id(client, "audit1", "fp8_other2")
    kept = run(client, send(client, chosen, field(choosing(client, chosen, 200)[1], "picked")))
    assert kept.outcome == "differs"
    report = client.app.state.studio.reports.load(end(client, kept, "differs"))
    whole = page(client, f"/sessions/{chosen}/verify")
    block = part(whole, "Authentication")
    assert words(block) == f"Authentication Differs {report_pages.read(report)['said']} Open the report"
    assert 'data-outcome="differs"' in block and f'href="/reports/{report["id"]}"' in block and "Last report" not in whole
    assert "Send for authentication" in whole
    again = send(client, chosen, "0-9")
    assert again.id != kept.id and "You sent 10 responses for authentication." in words(page(client, f"/sessions/{chosen}/verify"))
    assert "Last report" in page(client, f"/sessions/{chosen}/verify")


def test_a_result_that_somebody_held_back_shows_what_they_sent(tmp_path):
    client = start(build_audit_world(tmp_path / "world", wide=True), admin=True)
    chosen = session_id(client, "audit1", "fp8_other2")
    kept = run(client, send(client, chosen, field(choosing(client, chosen, 200)[1], "picked")))
    end(client, kept, UNCLEAR)
    block = part(page(client, f"/sessions/{chosen}/verify"), "Authentication")
    assert kept.outcome == "differs" and 'data-outcome="unclear"' in block and "Can\u2019t tell" in words(block)


def test_a_report_that_is_gone_leaves_the_outcome_alone(client, some):
    kept = send(client, some, "0-9")
    client.app.state.studio.reports.forget(end(client, kept, UNCLEAR))
    assert words(part(page(client, f"/sessions/{some}/verify"), "Authentication")) == "Authentication Can\u2019t tell"


# without admin ---------------------------------------------------------------------------------
def test_without_admin_no_page_names_links_or_answers_any_of_it(client, some):
    book(client).ask(send(client, some, "0-9").id, 5)
    owned, address = page(client, f"/sessions/{some}/verify"), addresses(choosing(client, some, 5)[0])[0]
    client.app.state.studio.owner = False
    plain = page(client, f"/sessions/{some}/verify")
    assert "choose.js" in owned and "choose.js" not in plain and "The authenticator needs" in owned and "The authenticator needs" not in plain
    assert page(client, f"/sessions/{some}/verify?choose=5") == plain and "pickbox" not in page(client, address)
    assert "An authentication takes" not in page(client, f"/sessions/{session_id(client, None, 'gamma')}/verify"), "nor does it say that a session holds too few"
    before, missing = book(client).of(some), client.post("/no/such/page")
    answer = client.post(f"/sessions/{some}/send", data={"picked": "10-14"}, follow_redirects=False)
    assert (answer.status_code, words(answer.text)) == (404, words(missing.text)) and book(client).of(some) == before
