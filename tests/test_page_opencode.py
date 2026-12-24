"""An OpenCode session on the Sessions page: what was said in it, which host answered, and asking that host."""
import html
import json
import os
import random
import re
from collections import Counter

import pytest

from conftest import DECOY_SECRETS, build_audit_world, press
from helpers import QUESTIONS, Maker
from made_up_host import KEY, Host, shown_of, token
from oiv import ask, asking, hosts, wire
from oiv.sessions import opencode
from studio_kit import page, part, start, words
from test_hosts import entry
from test_opencode import ANSWER, PROMPT, Database, text, thought, tool

MODEL = "vendor/model-x"
TEXTS = {"Name one fruit. One word.": "t1-fruit", "Name one tool. One word.": "t1-tool", "Continue this paragraph about rivers.": "t3-rivers",
         "Continue this paragraph about winter.": "t3-winter", "Write a string of random digits.": "t4-digits"}


class Served(Host):
    """A host that runs a made-up model and answers the questions of the made-up reference."""

    def __init__(self, maker: Maker, **more):
        super().__init__(**more)
        self.maker, self.times = maker, Counter()

    def good(self, number, asked, **more):
        question = TEXTS[asked.body["messages"][0]["content"]]
        with self.lock:
            self.times[question] += 1
            rng = random.Random(f"{question} {self.times[question]}")  # the same answers in every run, whichever request comes first
        said, first = self.maker.answer(question, rng), self.maker.first_token(question, rng)
        answer = super().good(number, asked, text=said, **more)
        answer["usage"]["prompt_tokens"] = self.maker.prompt_tokens
        if asked.body.get("logprobs"):
            answer["choices"][0]["logprobs"] = {"content": [token(next(iter(first)), next(iter(first.values())), *first.items())]}
        return answer


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = build_audit_world(tmp_path / "world")
    database = Database(root / "code.db")
    made = database.session(title="Fruit for a pie")
    database.user(made, "Which fruit goes in a pie?\n\nI like them sour, and I would like to know how long each of them has to bake in there.", 10)
    database.step(made, 11, thought("They bake."), tool("read", {"path": "fruits.txt"}, f"apple\npear {DECOY_SECRETS[1]}"), finish="tool-calls")
    database.step(made, 20, text("Apples do, and pears."), input=200, output=12)
    database.user(made, "And which tool peels them?", 40)
    database.step(made, 41, text("A peeler."), input=100, output=4, reasoning=30)
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[source]]\nname = "code"\nadapter = "opencode"\ndatabase = "{root}/code.db"\n')
    monkeypatch.setattr(hosts, "get_json", lambda *a, **k: pytest.fail("the list was read without being asked for"))
    client = start(root)
    (session,) = [s for s in client.app.state.studio.workspace.sessions if s.kind == "opencode"]
    return client, session.id, database


def listed(monkeypatch, *entries):
    monkeypatch.setattr(hosts, "get_json", lambda address, **k: {"data": {"endpoints": list(entries)}})


def find_host(client, session_id):
    return client.post(f"/sessions/{session_id}/host", follow_redirects=False)


# what was said ---------------------------------------------------------------------------
def test_its_card_has_the_title_it_was_given_and_its_model(world):
    client, chosen, _ = world
    card = re.search(rf'(?s)<a class="card" href="/sessions/{chosen}[^>]*>(.*?)</a>', page(client, "/"))[1]
    assert "Fruit for a pie" in words(card) and "model-x" in words(card)


def test_an_open_session_shows_every_message_and_how_many_calls_it_took(world):
    client, chosen, _ = world
    said = words(part(page(client, f"/sessions/{chosen}"), "Session"))
    assert "Which fruit goes in a pie?" in said and "2 calls" in said and "And which tool peels them?" in said and "1 call" in said
    assert "2 messages, 3 model calls" in said and "OpenRouter" in said and "$" in said


def test_a_message_opens_with_what_the_model_did(world):
    client, chosen, _ = world
    said = words(page(client, f"/sessions/{chosen}/messages/0"))
    assert "how long each of them has to bake" in said and "Apples do, and pears." in said
    assert "read" in said and "fruits.txt" in said and "apple" in said and "They bake." in said
    assert "200 tokens in" in said and "12 out" in said
    assert DECOY_SECRETS[1] not in said
    assert client.get(f"/sessions/{chosen}/messages/9").status_code == 404 and client.get(f"/sessions/{chosen}/messages/x").status_code == 404


# which host answered ----------------------------------------------------------------------
def test_a_session_without_a_known_host_offers_to_find_it(world):
    client, chosen, _ = world
    text = page(client, f"/sessions/{chosen}")
    assert "Find the host" in words(part(text, "Session")) and "Verify inference" not in words(text)


def test_the_price_it_paid_names_the_host(world, monkeypatch):
    client, chosen, _ = world
    listed(monkeypatch, entry("alpha/us", "Alpha"), entry("beta", "Beta", prompt=3e-7))
    assert find_host(client, chosen).headers["location"] == f"/sessions/{chosen}"
    said = words(part(page(client, f"/sessions/{chosen}"), "Session"))
    assert "Alpha" in said and "Beta" not in said and "Find the host" not in said


def test_hosts_that_took_turns_are_named_with_their_calls(world, monkeypatch):
    client, chosen, database = world
    database.step("ses_pie", 50, text("Bye."), input=100, cost=100 * 3e-7 + 50 * ANSWER)
    listed(monkeypatch, entry("alpha/us", "Alpha"), entry("beta", "Beta", prompt=3e-7))
    find_host(client, chosen)
    assert "Alpha (3 calls), Beta (1 call)" in words(part(page(client, f"/sessions/{chosen}"), "Session"))


def test_hosts_with_one_price_are_both_named_and_none_is_asked(world, monkeypatch):
    client, chosen, _ = world
    listed(monkeypatch, entry("alpha/us", "Alpha"), entry("gamma", "Gamma"))
    find_host(client, chosen)
    text = page(client, f"/sessions/{chosen}")
    assert "Alpha or Gamma" in words(part(text, "Session")) and "Verify inference" not in words(text)


def test_a_list_that_cannot_be_read_is_told_once(world, monkeypatch):
    client, chosen, _ = world

    def down(*a, **k):
        raise wire.WireError("Could not reach openrouter.ai.", kind="down")
    monkeypatch.setattr(hosts, "get_json", down)
    find_host(client, chosen)
    assert "Could not reach openrouter.ai." in words(page(client, f"/sessions/{chosen}"))
    assert "Could not reach openrouter.ai." not in words(page(client, f"/sessions/{chosen}"))


def test_a_database_another_program_holds_is_told_and_stops_no_page(world, monkeypatch):
    client, chosen, database = world
    listed(monkeypatch, entry("alpha/us", "Alpha"))
    find_host(client, chosen)
    monkeypatch.setattr(opencode, "WAIT", 0.05)
    database.db.execute("PRAGMA locking_mode = EXCLUSIVE")
    database.db.execute("BEGIN EXCLUSIVE")
    text = page(client, f"/sessions/{chosen}")
    assert "is held by another program" in words(part(text, "Session")) and "Verify inference" not in text
    message = client.get(f"/sessions/{chosen}/messages/0")
    assert message.status_code == 503 and "is held by another program" in message.text
    assert press(client, chosen).headers["location"] == f"/sessions/{chosen}"
    database.db.execute("ROLLBACK")
    database.db.execute("PRAGMA locking_mode = NORMAL")
    database.db.execute("SELECT count(*) FROM session_v2").fetchall()  # SQLite lets the file go with the next read
    assert "Which fruit goes in a pie?" in page(client, f"/sessions/{chosen}")


# asking it --------------------------------------------------------------------------------
@pytest.fixture
def known(world, monkeypatch):
    client, chosen, _ = world
    listed(monkeypatch, entry("alpha/us", "Alpha"))
    find_host(client, chosen)
    return client, chosen


def serve(monkeypatch, host):
    monkeypatch.setattr(asking, "ROUTER", host.url)
    monkeypatch.setattr(ask, "WAITS", (0.01, 0.01, 0.01, 0.01))


def test_without_a_key_nothing_can_be_asked(known):
    client, chosen = known
    text = page(client, f"/sessions/{chosen}")
    said = words(part(text, "Verification"))
    assert "Add your OpenRouter key" in said and 'href="/settings"' in text and "Verify inference" not in said
    assert press(client, chosen).headers["location"] == f"/sessions/{chosen}", "a press without a key starts nothing"


def test_the_price_is_shown_before_the_press(known):
    client, chosen = known
    client.app.state.studio.home.save_key("openrouter", KEY)
    said = words(part(page(client, f"/sessions/{chosen}"), "Verification"))
    found = re.search(r"Asks Alpha (\d+) short questions\. It costs at most (\$[\d.]+)\.", said)
    assert found and int(found[1]) == len(QUESTIONS) * asking.SIZE.times // 2 and float(found[2][1:]) > 0 and "Verify inference" in said


@pytest.mark.parametrize("maker, outcome, word", [(Maker(), "match", "Matches"), (Maker(tilt=0.4, prompt_tokens=13), "differs", "Differs")])
def test_a_press_asks_the_host_and_judges_what_it_says(known, monkeypatch, maker, outcome, word):
    client, chosen = known
    client.app.state.studio.home.save_key("openrouter", KEY)
    monkeypatch.setattr(asking, "SIZE", asking.Size(times=16))
    with Served(maker, price=(PROMPT, ANSWER)) as host:
        serve(monkeypatch, host)
        led = press(client, chosen).headers["location"]
    text = page(client, led)
    assert word in words(part(text, "Verification")), words(part(text, "Verification"))
    report = client.app.state.studio.reports.all()[0]
    assert report["outcome"] == outcome and report["host"] == "Alpha" and report["answers"] == 40
    assert report["asked"]["tag"] == "alpha/us" and report["asked"]["answers"] == 40 and report["asked"]["dollars"] == pytest.approx(host.billed)
    # The host was asked the way the reference was made, pinned, and with the key in its header alone.
    sent = host.requests[0]
    assert sent.header("authorization") == f"Bearer {KEY}" and sent.body["provider"] == {"only": ["alpha/us"], "allow_fallbacks": False}
    assert sent.body["model"] == MODEL and len(sent.body["messages"]) == 1
    # What it was asked can be opened beside the real model's answers.
    said = words(part(text, "Session"))
    assert "Asked for this verification" in said and "Name one fruit. One word." in said
    one = words(page(client, html.unescape(re.search(r'data-src="([^"]*/questions/t1-fruit[^"]*)"', text)[1])))
    assert "This host" in one and "Real model" in one and "pear" in one.lower()
    kept = client.app.state.studio.home.path
    assert not any(shown_of(KEY, file.read_text(encoding="utf-8")) for kind in ("runs", "reports") for file in (kept / kind).rglob("*.json*"))


@pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs a file its owner cannot read")
def test_what_was_asked_and_cannot_be_opened_any_more_is_told_beside_the_result(known, monkeypatch):
    client, chosen = known
    client.app.state.studio.home.save_key("openrouter", KEY)
    with Served(Maker(), price=(PROMPT, ANSWER)) as host:
        serve(monkeypatch, host)
        led = press(client, chosen).headers["location"]
    address = html.unescape(re.search(r'data-src="([^"]*/questions/t1-fruit[^"]*)"', page(client, led))[1])
    (file,) = (client.app.state.studio.home.path / "runs").rglob("answers.jsonl")
    file.chmod(0)
    answer, piece = client.get(led), client.get(address)
    file.chmod(0o600)
    assert answer.status_code == 200 and "What was asked for this verification could not be read. Permission denied." in words(answer.text)
    assert "Matches" in words(part(answer.text, "Verification")), "the result stands in its report"
    assert piece.status_code == 503 and "could not be read. Permission denied." in piece.text and "<html" not in piece.text


def test_a_host_that_refuses_the_key_is_told_in_plain_words(known, monkeypatch):
    client, chosen = known
    client.app.state.studio.home.save_key("openrouter", KEY)
    with Served(Maker(), price=(PROMPT, ANSWER)) as host:
        host.bend = lambda number, asked: (401, {}, json.dumps({"error": {"message": "No such key"}}).encode())
        serve(monkeypatch, host)
        led = press(client, chosen).headers["location"]
    said = words(part(page(client, led), "Verification"))
    assert "refused the key" in said and "Verify inference" in said and not client.app.state.studio.reports.all()


def test_a_host_that_charges_more_than_its_list_says_never_gets_more_than_was_shown(known, monkeypatch):
    client, chosen = known
    client.app.state.studio.home.save_key("openrouter", KEY)
    monkeypatch.setattr(asking, "SIZE", asking.Size(times=16))
    library = client.app.state.studio.now().library
    most = asking.plan(library, library.info("model-x.maker"), hosts.kept(library.home, MODEL).host("alpha/us"), MODEL).most
    with Served(Maker(), price=(100 * PROMPT, 100 * ANSWER)) as host:
        serve(monkeypatch, host)
        press(client, chosen)
    report, = client.app.state.studio.reports.all()
    assert 0 < report["asked"]["answers"] < 40 and host.billed <= most * 1.001
    assert "budget" in report["asked"]["trouble"]
