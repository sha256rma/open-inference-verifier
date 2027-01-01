"""An OpenCode session on the Sessions page: what was said in it, which host answered, and asking that host."""
import html
import json
import os
import random
import re
import time
from collections import Counter
from types import SimpleNamespace

import pytest

from conftest import DECOY_SECRETS, build_audit_world, press
from helpers import Maker
from made_up_host import KEY, Host, shown_of, token
from oiv import ask, asking, hosts, wire
from oiv.sessions import opencode
from studio_kit import ALL, page, part, session_id, start, words
from test_asking import NAMED, wide_folder
from test_hosts import entry
from test_opencode import ANSWER, PROMPT, START, Database, text, thought, tool

MODEL = "vendor/model-x"
OWN = "my-model-x"  # a reference built here, over the wider made-up world
TEXTS = {"Name one fruit. One word.": "t1-fruit", "Name one tool. One word.": "t1-tool", "Continue this paragraph about rivers.": "t3-rivers",
         "Continue this paragraph about winter.": "t3-winter", "Write a string of random digits.": "t4-digits", **NAMED}


class Served(Host):
    """A host that runs a made-up model and answers the questions of the made-up reference."""

    def __init__(self, maker: Maker, **more):
        super().__init__(**more)
        self.maker, self.times, self.said = maker, Counter(), {}

    def good(self, number, asked, **more):
        question = TEXTS[asked.body["messages"][0]["content"]]
        with self.lock:
            self.times[question] += 1
            rng = random.Random(f"{question} {self.times[question]}")  # the same answers in every run, whichever request comes first
        said, first = self.maker.answer(question, rng), self.maker.first_token(question, rng)
        self.said.setdefault(question, said)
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
    card = re.search(rf'(?s)<a class="card" href="/sessions/{chosen}[^>]*>(.*?)</a>', page(client, ALL))[1]
    assert "Fruit for a pie" in words(card) and "model-x" in words(card)


def test_an_open_session_shows_every_message_and_how_many_calls_it_took(world):
    client, chosen, _ = world
    said = words(part(page(client, f"/sessions/{chosen}/verify"), "Session"))
    assert "Which fruit goes in a pie?" in said and "2 calls" in said and "And which tool peels them?" in said and "1 call" in said
    assert "2 messages, 3 model calls" in said and "OpenRouter" in said and "$" in said


def test_a_message_opens_with_what_the_model_did(world):
    client, chosen, _ = world
    said = words(page(client, f"/sessions/{chosen}/messages/0"))
    assert "how long each of them has to bake" in said and "Apples do, and pears." in said
    assert "Read fruits.txt" in said and "apple" in said and "They bake." in said
    assert "2 calls, 1,200 tokens in, 62 out" in said
    assert DECOY_SECRETS[1] not in said
    assert client.get(f"/sessions/{chosen}/messages/9").status_code == 404 and client.get(f"/sessions/{chosen}/messages/x").status_code == 404


# its card ----------------------------------------------------------------------------------
def spans(card):
    """The lines of a card in the order they stand, each with the name of its kind."""
    return [(kind, html.unescape(said)) for kind, said in re.findall(r'<span class="(?:tag )?card-([a-z]+)">([^<]*)</span>', card)]


def card_of(client, chosen):
    return re.search(rf'(?s)<a class="card" href="/sessions/{chosen}"[^>]*>(.*?)</a>', page(client, ALL))[1]


def test_its_card_shows_the_name_the_project_how_it_begins_and_one_line_with_the_model_and_the_time(world):
    client, chosen, database = world
    database.project("prj_pie", "/home/cook/kitchen", "Pie shop")
    database.db.execute("UPDATE session_v2 SET project_id = 'prj_pie'")
    database.db.commit()
    changed = re.compile(r"model-x, \d\d:\d\d")
    (name, title), (project, shop), (preview, begins), (line, facts) = spans(card_of(client, chosen))
    assert (name, title, project, shop, preview, line) == ("name", "Fruit for a pie", "project", "Pie shop", "preview", "line")
    assert begins == "Which fruit goes in a pie? I like them sour, and I would like to know how long each of them has to bake in there."
    assert changed.fullmatch(facts)


def test_a_card_without_a_project_and_without_a_message_leaves_both_lines_out(world):
    client, chosen, database = world
    assert [kind for kind, _ in spans(card_of(client, chosen))] == ["name", "preview", "line"], "it lies outside every project"
    database.db.execute("DELETE FROM session_message WHERE type = 'user'")
    database.db.commit()
    assert [kind for kind, _ in spans(card_of(client, chosen))] == ["name", "line"]
    run = card_of(client, session_id(client, "audit1", "fp8_other2"))
    assert [kind for kind, _ in spans(run)] == ["name", "line"], "a run file holds no message of a person"


def test_how_a_session_begins_is_cut_on_its_card_and_shows_no_secret(world):
    client, chosen, database = world
    database.db.execute("UPDATE session_message SET data = ? WHERE type = 'user' AND seq = 10",
                        (json.dumps({"text": f"Use {DECOY_SECRETS[2]} for it. " + "Peel the pears. " * 40}),))
    database.touch("ses_pie", 60)  # OpenCode notes each change in the row of the session
    begins = dict(spans(card_of(client, chosen)))["preview"]
    assert begins.startswith("Use [redacted] for it. Peel the pears.") and begins.endswith("\u2026") and len(begins) == opencode.PREVIEW
    assert DECOY_SECRETS[2] not in page(client, ALL)


def test_a_session_opencode_gave_no_title_is_called_untitled(world):
    client, chosen, database = world
    database.db.execute("UPDATE session_v2 SET title = NULL")
    database.db.commit()
    assert spans(card_of(client, chosen))[0] == ("name", "Untitled session")


@pytest.mark.parametrize("minutes, tagged", [(0, True), (29, True), (31, False), (-1, False)])
def test_a_card_is_tagged_while_its_session_changed_in_the_past_half_hour(world, monkeypatch, minutes, tagged):
    client, chosen, _ = world
    changed = client.app.state.studio.workspace.session(chosen).updated
    monkeypatch.setattr("oiv.studio.pages.sessions.time", SimpleNamespace(time=lambda: changed + minutes * 60))  # the clock of this page alone
    text = page(client, ALL)
    assert ("recent", "Active recently") in spans(card_of(client, chosen)) if tagged else "Active recently" not in text
    assert text.count("Active recently") == (1 if tagged else 0), "the run files of the made-up audit are older"


def test_the_search_finds_its_card_by_the_platform_the_project_and_how_it_begins(world):
    client, chosen, database = world
    database.project("prj_pie", "/home/cook/kitchen")
    database.db.execute("UPDATE session_v2 SET project_id = 'prj_pie'")
    database.db.commit()
    found = html.unescape(re.search(rf'<li data-key="{chosen}" data-words="([^"]*)"', page(client, ALL))[1])
    assert all(word in found for word in ("fruit for a pie", "kitchen", "opencode", "model-x", "which fruit goes in a pie?"))


# the order of the list ----------------------------------------------------------------------
DAY = 24 * 60 * 60


@pytest.fixture
def three(world):
    """Three more sessions. Each was made on a day of its own and last changed on another."""
    client, _, database = world
    for id, title, made, changed in (("ses_a", "Banana bread", 1, 7), ("ses_b", "apple tart", 2, 5), ("ses_c", "cherry cake", 3, 6)):
        database.session(id, title, at=made * DAY)
        database.step(id, made * DAY + 60)
        database.touch(id, changed * DAY)
    return client


def day(days):
    at = time.localtime(START + days * DAY)
    return f"{at.tm_mday} {time.strftime('%B %Y', at)}"


def days_of(text):
    """The list of a page as it stands: each heading, or None where there is none, with the names of the cards under it."""
    found = []
    for group in re.findall(r"(?s)<section data-group.*?</section>", part(text, "Sessions")):
        heading = re.search(r"<h3>([^<]*)</h3>", group)
        found.append((heading[1] if heading else None, re.findall(r'<span class="card-name">([^<]*)</span>', group)))
    return found


def test_the_session_that_changed_last_comes_first_under_the_day_of_that_change(three):
    expected = [(day(7), ["Banana bread"]), (day(6), ["cherry cake"]), (day(5), ["apple tart"]), (day(0), ["Fruit for a pie"])]
    assert days_of(page(three, "/?from=opencode")) == days_of(page(three, "/?from=opencode&sort=updated")) == expected


def test_sorted_by_when_they_were_made_the_sessions_stand_under_that_day(three):
    text = page(three, "/?from=opencode&sort=created")
    assert days_of(text) == [(day(3), ["cherry cake"]), (day(2), ["apple tart"]), (day(1), ["Banana bread"]), (day(0), ["Fruit for a pie"])]
    made = time.strftime("%H:%M", time.localtime(START + 3 * DAY))
    assert dict(spans(re.search(r'(?s)<a class="card"[^>]*>(.*?)</a>', part(text, "Sessions"))[1]))["line"] == f"model-x, {made}"


def test_sorted_by_name_the_sessions_make_one_list_from_a_to_z_whatever_the_case(three):
    text = page(three, "/?from=opencode&sort=name")
    assert days_of(text) == [(None, ["apple tart", "Banana bread", "cherry cake", "Fruit for a pie"])]
    changed = time.localtime(START + 5 * DAY)
    line = dict(spans(re.search(r'(?s)<a class="card"[^>]*>(.*?)</a>', part(text, "Sessions"))[1]))["line"]
    assert line == f"model-x, {changed.tm_mday} {time.strftime('%b, %H:%M', changed)}", "without a heading the card gives the day too"


def test_an_order_nobody_knows_is_the_usual_one(three):
    assert days_of(page(three, "/?from=opencode&sort=size")) == days_of(page(three, "/?from=opencode"))


def cookie_of(answer):
    return answer.headers.get("set-cookie", "").split("; ")


def test_a_choice_in_the_address_is_kept_in_a_cookie(three):
    kept = cookie_of(three.get("/?from=opencode&sort=name"))
    assert kept[0] == "oiv-cards=opencode.name.all" and {"Max-Age=31536000", "Path=/", "SameSite=strict"} <= set(kept)
    assert cookie_of(three.get("/?sort=created"))[0] == "oiv-cards=.created.all" and cookie_of(three.get("/?from=opencode"))[0] == "oiv-cards=opencode.updated.all"
    assert cookie_of(three.get("/")) == [""], "a page that was asked for nothing sets none"
    assert cookie_of(three.get("/?from=%3Cb%3E&sort=%22%3E"))[0] == "oiv-cards=.updated.all", "what nobody knows is never repeated"


def test_the_cookie_is_read_when_the_address_is_silent_and_the_address_comes_first(three):
    asked = lambda path: three.get(path, headers={"cookie": "oiv-cards=opencode.name.all"})
    by_name = [(None, ["apple tart", "Banana bread", "cherry cake", "Fruit for a pie"])]
    assert days_of(asked("/").text) == by_name and cookie_of(asked("/")) == [""]
    assert days_of(asked(f"/sessions/{session_id(three, 'audit1', 'fp8_other2')}/verify").text) == by_name, "an open session changes nothing of it"
    assert cookie_of(asked("/?sort=created"))[0] == "oiv-cards=opencode.created.all"
    every = asked("/?from=")
    assert cookie_of(every)[0] == "oiv-cards=.name.all" and len(days_of(every.text)[0][1]) == len(three.app.state.studio.workspace.sessions)


@pytest.mark.parametrize("cookie", ["oiv-cards=", "oiv-cards=.", "oiv-cards=<b>.\"><i>", "oiv-cards=" + "." * 3000, "oiv-cards=name", "oiv-cards=name.opencode"])
def test_nonsense_in_the_cookie_of_the_list_changes_nothing_and_is_never_repeated(three, cookie):
    answer = three.get("/", headers={"cookie": cookie})
    usual = three.get("/")
    assert answer.status_code == 200 and days_of(answer.text) == days_of(usual.text) and "<b>" not in answer.text and "<i>" not in answer.text


# which host answered ----------------------------------------------------------------------
def test_a_session_without_a_known_host_offers_to_find_it(world):
    client, chosen, _ = world
    text = page(client, f"/sessions/{chosen}/verify")
    assert "Find the host" in words(part(text, "Session")) and "Verify inference" not in words(text)


def test_the_price_it_paid_names_the_host(world, monkeypatch):
    client, chosen, _ = world
    listed(monkeypatch, entry("alpha/us", "Alpha"), entry("beta", "Beta", prompt=3e-7))
    assert find_host(client, chosen).headers["location"] == f"/sessions/{chosen}/verify"
    said = words(part(page(client, f"/sessions/{chosen}/verify"), "Session"))
    assert "Alpha" in said and "Beta" not in said and "Find the host" not in said


def test_hosts_that_took_turns_are_named_with_their_calls(world, monkeypatch):
    client, chosen, database = world
    database.step("ses_pie", 50, text("Bye."), input=100, cost=100 * 3e-7 + 50 * ANSWER)
    listed(monkeypatch, entry("alpha/us", "Alpha"), entry("beta", "Beta", prompt=3e-7))
    find_host(client, chosen)
    assert "Alpha (3 calls), Beta (1 call)" in words(part(page(client, f"/sessions/{chosen}/verify"), "Session"))


def test_hosts_with_one_price_are_both_named_and_none_is_asked(world, monkeypatch):
    client, chosen, _ = world
    listed(monkeypatch, entry("alpha/us", "Alpha"), entry("gamma", "Gamma"))
    find_host(client, chosen)
    text = page(client, f"/sessions/{chosen}/verify")
    assert "Alpha or Gamma" in words(part(text, "Session")) and "Verify inference" not in words(text)


def test_a_list_that_cannot_be_read_is_told_once(world, monkeypatch):
    client, chosen, _ = world

    def down(*a, **k):
        raise wire.WireError("Could not reach openrouter.ai.", kind="down")
    monkeypatch.setattr(hosts, "get_json", down)
    find_host(client, chosen)
    assert "Could not reach openrouter.ai." in words(page(client, f"/sessions/{chosen}/verify"))
    assert "Could not reach openrouter.ai." not in words(page(client, f"/sessions/{chosen}/verify"))


def test_a_database_another_program_holds_is_told_and_stops_no_page(world, monkeypatch):
    client, chosen, database = world
    listed(monkeypatch, entry("alpha/us", "Alpha"))
    find_host(client, chosen)
    monkeypatch.setattr(opencode, "WAIT", 0.05)
    database.db.execute("PRAGMA locking_mode = EXCLUSIVE")
    database.db.execute("BEGIN EXCLUSIVE")
    text = page(client, f"/sessions/{chosen}/verify")
    assert "is in use by another program" in words(part(text, "Session")) and "Verify inference" not in text
    message = client.get(f"/sessions/{chosen}/messages/0")
    assert message.status_code == 503 and "is in use by another program" in message.text
    assert press(client, chosen).headers["location"] == f"/sessions/{chosen}/verify"
    database.db.execute("ROLLBACK")
    database.db.execute("PRAGMA locking_mode = NORMAL")
    database.db.execute("SELECT count(*) FROM session_v2").fetchall()  # SQLite lets the file go with the next read
    assert "Which fruit goes in a pie?" in page(client, f"/sessions/{chosen}/verify")


# asking it --------------------------------------------------------------------------------
@pytest.fixture
def known(world, monkeypatch):
    client, chosen, _ = world
    listed(monkeypatch, entry("alpha/us", "Alpha"))
    find_host(client, chosen)
    return client, chosen


@pytest.fixture
def wide(known, monkeypatch):
    """The same session with a key saved and a mechanism built here over the wider made-up world, and that mechanism's id.
    Five questions are too few for the evidence to reach a line, and these fifty are enough. The admin picks that mechanism alone."""
    client, chosen = known
    monkeypatch.setattr(client.app.state.studio, "owner", True)
    library = client.app.state.studio.now().library
    library.home.save_key("openrouter", KEY)
    wide_folder(library.home.place("references", OWN), id=OWN, model=MODEL, label="Alpha's own service", kind="trusted-host")
    return client, chosen, library.add("My model X", list(asking.METHODS), OWN).id


def serve(monkeypatch, host):
    monkeypatch.setattr(asking, "ROUTER", host.url)
    monkeypatch.setattr(asking, "STEP", 0.005)  # a host on this machine answers at once, so the answers are read as often
    monkeypatch.setattr(ask, "WAITS", (0.01, 0.01, 0.01, 0.01))


def planned(client, reference="model-x.maker"):
    """What a press would ask the session's host for one reference, and the most that can cost."""
    library = client.app.state.studio.now().library
    return asking.plan(library, library.info(reference), hosts.kept(library.home, MODEL).host("alpha/us"), MODEL)


def test_without_a_key_nothing_can_be_asked(known):
    client, chosen = known
    text = page(client, f"/sessions/{chosen}/verify")
    said = words(part(text, "Verification"))
    assert "Add your OpenRouter key" in said and 'href="/settings"' in text and "Verify inference" not in said
    assert press(client, chosen).headers["location"] == f"/sessions/{chosen}/verify", "a press without a key starts nothing"


def test_the_price_is_shown_before_the_press(known):
    client, chosen = known
    client.app.state.studio.home.save_key("openrouter", KEY)
    said = words(part(page(client, f"/sessions/{chosen}/verify"), "Verification"))
    found, most = re.search(r"OIV sends Alpha up to (\d+) short prompts and stops once it knows enough\. This costs at most (\$[\d.]+)\.", said), planned(client)
    assert found and int(found[1]) == len(most.jobs) > 0 and float(found[2][1:]) == pytest.approx(most.most) and most.most > 0 and "Verify inference" in said


@pytest.mark.parametrize("maker, outcome, word", [(Maker(), "match", "Matches"), (Maker(prompt_tokens=13, taste=2), "differs", "Differs")])
def test_a_press_asks_the_host_and_judges_what_it_says(wide, monkeypatch, maker, outcome, word):
    client, chosen, mechanism = wide
    most = planned(client, OWN)
    with Served(maker, price=(PROMPT, ANSWER), wait=0.02) as host:  # an answer takes a moment, as it does at a real host
        serve(monkeypatch, host)
        led = press(client, chosen, mechanism).headers["location"]
    text = page(client, led)
    assert word in words(part(text, "Verification")), words(part(text, "Verification"))
    report = client.app.state.studio.reports.all()[0]
    asked = report["asked"]
    assert report["outcome"] == outcome and report["host"] == "Alpha" and 0 < report["answers"] <= asked["answers"] == len(host.requests)
    assert asked["tag"] == "alpha/us" and asked["dollars"] == pytest.approx(host.billed) and asked["most"] == len(most.jobs)
    # The asking stopped once the evidence was enough, so it cost less than the price that was shown.
    assert asked["answers"] < asked["most"] / (1 if outcome == "match" else 3) and 0 < host.billed < most.most and not asked["trouble"]
    # The host was asked the way the reference was made, pinned, and with the key in its header alone.
    sent = host.requests[0]
    assert sent.header("authorization") == f"Bearer {KEY}" and sent.body["provider"] == {"only": ["alpha/us"], "allow_fallbacks": False}
    assert sent.body["model"] == MODEL and len(sent.body["messages"]) == 1
    # What it was asked can be opened beside the real model's answers.
    first = sent.body["messages"][0]["content"]
    said = words(part(text, "Session"))
    assert "Sent for this verification" in said and first in said
    one = words(page(client, html.unescape(re.search(rf'data-src="([^"]*/questions/{TEXTS[first]}[^"]*)"', text)[1])))
    assert "This host" in one and "Real model" in one and host.said[TEXTS[first]].strip().lower() in one.lower()
    kept = client.app.state.studio.home.path
    assert not any(shown_of(KEY, file.read_text(encoding="utf-8")) for kind in ("runs", "reports") for file in (kept / kind).rglob("*.json*"))


def test_what_a_host_said_when_it_was_asked_stands_behind_its_points(wide, monkeypatch):
    client, chosen, mechanism = wide
    with Served(Maker(prompt_tokens=13, taste=2), price=(PROMPT, ANSWER), wait=0.02) as host:
        serve(monkeypatch, host)
        press(client, chosen, mechanism)
    (report,) = client.app.state.studio.reports.all()
    (trail,) = [found["detail"]["trail"] for found in report["mechanisms"] if found["method"] == "text-audit"]
    said = asking.answers_of(client.app.state.studio.home, report["asked"]["run"])
    listed = page(client, f"/reports/{report['id']}/responses")
    assert listed.count("<tr>") == len(trail) + 1 and all(turn.prompt[:60] in html.unescape(listed) for turn in said[:3])
    first = words(page(client, f"/reports/{report['id']}/responses/1"))
    assert f"Response 1 of {len(trail)}" in first and said[0].prompt in first and " ".join(said[0].answer.split()) in first and "The real model" in first
    # Without the run the report keeps its result and its scale, and says that the responses are gone.
    (file,) = (client.app.state.studio.home.path / "runs").rglob("answers.jsonl")
    file.unlink()
    assert "OIV can no longer show the responses." in words(page(client, f"/reports/{report['id']}/responses/1"))
    assert "Differs" in words(part(page(client, f"/reports/{report['id']}?response=1"), "Result"))


@pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs a file its owner cannot read")
def test_what_was_asked_and_cannot_be_opened_any_more_is_told_beside_the_result(wide, monkeypatch):
    client, chosen, mechanism = wide
    with Served(Maker(), price=(PROMPT, ANSWER), wait=0.02) as host:
        serve(monkeypatch, host)
        led = press(client, chosen, mechanism).headers["location"]
    asked = TEXTS[host.requests[0].body["messages"][0]["content"]]
    address = html.unescape(re.search(rf'data-src="([^"]*/questions/{asked}[^"]*)"', page(client, led))[1])
    (file,) = (client.app.state.studio.home.path / "runs").rglob("answers.jsonl")
    file.chmod(0)
    answer, piece = client.get(led), client.get(address)
    file.chmod(0o600)
    assert answer.status_code == 200 and "OIV could not read what it asked for this verification. Permission denied." in words(answer.text)
    assert "Matches" in words(part(answer.text, "Verification")), "the result stands in its report"
    assert piece.status_code == 503 and "OIV could not read what it asked for this verification. Permission denied." in piece.text and "<html" not in piece.text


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
    most = planned(client)
    with Served(Maker(), price=(100 * PROMPT, 100 * ANSWER)) as host:
        serve(monkeypatch, host)
        press(client, chosen)
    report, = client.app.state.studio.reports.all()
    assert 0 < report["asked"]["answers"] < report["asked"]["most"] == len(most.jobs) and host.billed <= most.most * 1.001
    assert "budget" in report["asked"]["trouble"]
