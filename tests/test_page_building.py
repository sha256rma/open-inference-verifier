"""Adding a mechanism, step by step, up to a session that is verified with it."""
import json
import re

import pytest

from conftest import build_audit_world, line, press, write_jsonl
from helpers import QUESTIONS, Maker
from made_up_host import KEY, Model, shown_of
from oiv import asking, building, hosts, wire
from oiv.mechanisms.samples import POOL
from studio_kit import page, part, session_id, start, words
from test_hosts import entry
from test_page_opencode import listed

NEW = "/mechanisms/new"
MODEL = "vendor/model-x"
ALL = ["token-count", "first-token", "text-audit"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = build_audit_world(tmp_path / "world")
    monkeypatch.setattr(hosts, "get_json", lambda *a, **k: pytest.fail("the list was read without being asked for"))
    monkeypatch.setattr(building, "SIZES", {"small": building.Size(6, 4, 10), "usual": building.Size(9, 6, 10), "large": building.Size(12, 8, 12)})
    return start(root, admin=True)


@pytest.fixture
def wide(tmp_path):
    """The same audit over many more questions, so that a reading can reach a line."""
    return start(build_audit_world(tmp_path / "wide", wide=True), admin=True)


@pytest.fixture
def named(tmp_path):
    """The same world with one session more, made by somebody who wrote the model's name out."""
    root = build_audit_world(tmp_path / "world")
    write_jsonl(root / "named" / "one.jsonl", [line("t1-fruit", "Fig")])
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[source]]\nname = "named"\nadapter = "probe-runs"\nruns = "{root}/named"\nmodel = "{MODEL}"\n')
    return start(root, admin=True)


def send(client, **fields):
    answer = client.post(NEW, data=fields, follow_redirects=False)
    assert answer.status_code == 303, answer.text
    return answer.headers["location"]


def unknown(*asked, **how):
    raise wire.WireError("router.example has nothing at this address (404).", status=404)


def library(client):
    return client.app.state.studio.library


def first(client, **changes):
    return send(client, **{"step": "1", "name": "My model X", "model": MODEL, "method": ["token-count", "text-audit"], "go": "next", **changes})


def second(client, monkeypatch, *entries, **changes):
    listed(monkeypatch, *(entries or (entry("alpha/us", "Alpha"), entry("beta", "Beta", prompt=3e-7))))
    assert client.post(f"{NEW}/hosts", data={"from": "host"}, follow_redirects=False).headers["location"] == f"{NEW}?step=2"
    return send(client, **{"step": "2", "from": "host", "host": "alpha/us", "go": "next", **changes})


# the steps ------------------------------------------------------------------------------
def test_the_first_step_says_what_can_be_compared_and_what_it_needs(world):
    text = page(world, NEW)
    said = words(text)
    assert "Add a mechanism" in said and "Step 1 of 4" in said and "Needs token probabilities, which some hosts report." in said
    assert said.count("It gives a note and decides nothing.") == 2 and said.count("This mechanism decides.") == 1 and "two answers" not in said
    assert "The text audit reads a host's answers. The other two compare what a host reports about itself." in said
    assert '<option value="model-x">' in text and 'name="name"' in text and len(re.findall(r'name="method"', text)) == 3
    assert 'aria-current="step"' in text


def test_models_are_offered_by_the_names_the_router_knows(named):
    offered = re.findall(r'<option value="([^"]*)">', page(named, NEW))
    assert offered[0] == MODEL and "model-x" not in offered and len({name.rpartition("/")[2] for name in offered}) == len(offered)


@pytest.mark.parametrize("typed", ["model-x", "Model-X"])
def test_a_model_typed_without_its_maker_gets_the_name_the_router_knows(named, typed):
    first(named, model=typed)
    assert library(named).home.settings()["draft"]["model"] == MODEL


def test_a_model_nobody_has_seen_here_stays_as_it_was_typed(world):
    for typed in ("somebody/else-9", "else-9"):
        first(world, model=typed)
        assert library(world).home.settings()["draft"]["model"] == typed


def test_a_session_leads_to_its_model_by_the_name_the_router_knows(named):
    page(named, f"{NEW}?session={session_id(named, 'audit1', 'fp8_other2')}")
    assert library(named).home.settings()["draft"]["model"] == MODEL


def test_a_model_the_router_does_not_know_is_told_so_with_how_names_are_written(world, monkeypatch):
    first(world, model="else-9")
    monkeypatch.setattr(hosts, "get_json", unknown)
    world.post(f"{NEW}/hosts", data={"from": "host"}, follow_redirects=False)
    assert "The router knows no model named else-9. Its names have the maker in front, like maker/model." in words(page(world, f"{NEW}?step=2"))


def test_a_step_that_lacks_something_says_so_and_stays(world):
    assert first(world, name=" ") == f"{NEW}?step=1"
    assert "Give it a name" in words(page(world, f"{NEW}?step=1"))
    assert first(world, model="") == f"{NEW}?step=1" and "Name the model" in words(page(world, f"{NEW}?step=1"))
    assert send(world, step="1", name="A", model=MODEL, go="next") == f"{NEW}?step=1"
    assert "Choose at least one" in words(page(world, f"{NEW}?step=1"))
    assert first(world) == f"{NEW}?step=2"
    assert "Give it a name" not in words(page(world, f"{NEW}?step=2"))


def test_what_was_chosen_is_kept_and_shown(world):
    first(world)
    text = page(world, f"{NEW}?step=2")
    box = words(text[text.index("Current choices"):text.index("guide-main")])
    assert "My model X" in box and "model-x" in box and "Methods Token count, Text audit" in box and "First-token" not in box
    again = page(world, f"{NEW}?step=1")
    assert 'value="My model X"' in again and len(re.findall(r'name="method"[^>]* checked', again)) == 2


def test_a_later_step_cannot_be_opened_before_the_ones_it_needs(world):
    assert "Step 1 of 4" in words(page(world, f"{NEW}?step=4"))
    first(world)
    assert "Step 2 of 4" in words(page(world, f"{NEW}?step=4")) and "Step 1 of 4" in words(page(world, f"{NEW}?step=1"))
    assert "Step 2 of 4" in words(page(world, f"{NEW}?step=nonsense"))


def test_the_second_step_offers_hosts_only_after_a_press(world, monkeypatch):
    first(world)
    text = page(world, f"{NEW}?step=2")
    assert "A host on OpenRouter" in words(text) and "Show the hosts" in words(text) and "Alpha" not in words(text)
    listed(monkeypatch, entry("alpha/us", "Alpha"), entry("beta", "Beta", prompt=3e-7))
    world.post(f"{NEW}/hosts", data={"from": "host"}, follow_redirects=False)
    text = page(world, f"{NEW}?step=2")
    assert "Alpha" in words(text) and 'value="alpha/us"' in text and "Beta" in words(text)


def test_the_key_is_asked_for_where_it_is_needed_and_never_shown(world, monkeypatch):
    first(world)
    assert second(world, monkeypatch) == f"{NEW}?step=2"
    text = page(world, f"{NEW}?step=2")
    assert "key" in words(text) and 'type="password"' in text
    assert send(world, step="2", **{"from": "host"}, host="alpha/us", key=KEY, go="next") == f"{NEW}?step=3"
    assert library(world).home.key("openrouter") == KEY
    for step in "1234":
        assert not shown_of(KEY, page(world, f"{NEW}?step={step}"), least=5)
    assert 'type="password"' not in page(world, f"{NEW}?step=2")


def test_the_third_step_shows_the_cost_of_each_size(world, monkeypatch):
    library(world).home.save_key("openrouter", KEY)
    first(world)
    second(world, monkeypatch)
    said = words(page(world, f"{NEW}?step=3"))
    assert "New questions" in said and "10 questions, 100 answers" in said and "20 questions, 240 answers" in said and said.count("At most $0.0") == 3
    assert send(world, step="3", questions="fresh", size="small", go="next") == f"{NEW}?step=4"
    said = words(page(world, f"{NEW}?step=4"))
    assert "Asks Alpha 10 questions many times over and keeps 100 answers." in said and "It costs at most $0.0" in said and "Nothing from your sessions is sent." in said


def test_the_first_token_note_adds_the_honest_answers_it_needs_to_what_is_asked(world, monkeypatch):
    library(world).home.save_key("openrouter", KEY)
    first(world, method=ALL)
    second(world, monkeypatch)
    assert f"10 questions, {10 * (10 + POOL)} answers" in words(page(world, f"{NEW}?step=3"))
    send(world, step="3", questions="fresh", size="small", go="next")
    assert f"Asks Alpha 10 questions many times over and keeps {10 * (10 + POOL)} answers." in words(page(world, f"{NEW}?step=4"))


# building -------------------------------------------------------------------------------
def test_a_mechanism_is_built_and_a_past_session_is_verified_with_it(world, monkeypatch):
    library(world).home.save_key("openrouter", KEY)
    first(world)
    second(world, monkeypatch)
    send(world, step="3", questions="fresh", size="small", go="next")
    with Model() as host:
        monkeypatch.setattr(wire, "ROUTER", host.url)
        monkeypatch.setattr(asking, "ROUTER", host.url)
        monkeypatch.setattr("oiv.studio.pages.building.ROUTER", host.url)
        where = world.post(f"{NEW}/build", follow_redirects=False).headers["location"]
        text = page(world, where)
        assert host.requests and all(a.body["provider"] == {"only": ["alpha/us"], "allow_fallbacks": False} for a in host.requests)
    said = words(text)
    assert "My model X is ready" in said and "It rests on 100 answers to 10 questions from Alpha, and uses token count and text audit." in said
    assert "Verify a session with it" in said
    (made,) = [m for m in library(world).mechanisms() if m.reference]
    assert made.name == "My model X" and library(world).info(made.reference).label == "Alpha"
    assert "My model X" in words(page(world, "/mechanisms"))
    assert '<a class="button" href="/live">' in text and "Open Guardrails" in said and f'href="/mechanisms/references/{made.reference}"' in text
    assert "/live?with=" not in text and "Use it on live calls" not in said, "Guardrails take the model from the call, so no link names a mechanism"
    assert "There is no session of this model that it can verify yet" in said, "the past ones asked other questions, and nobody knows their hosts"
    assert "Step 1 of 4" in words(page(world, NEW)), "the next one starts anew"


def test_only_a_session_with_enough_answers_to_a_question_can_be_the_real_model(world, tmp_path):
    write_jsonl(tmp_path / "world" / "runs" / "audit1" / "fp8_twice.jsonl", [line(a.question, a.text) for a in Maker().answers(2, seed=5)])
    page(world, "/")  # the next page finds the new file
    twice, often = session_id(world, "audit1", "fp8_twice"), session_id(world, "audit1", "fp8_other2")
    first(world)
    send(world, step="2", **{"from": "session"}, go="")
    text = page(world, f"{NEW}?step=2")
    assert f'value="{often}"' in text and f'value="{twice}"' not in text
    assert send(world, step="2", **{"from": "session"}, session=twice, go="next") == f"{NEW}?step=2"


def test_the_questions_of_a_session_with_two_answers_to_each_can_still_be_asked(world, tmp_path, monkeypatch):
    write_jsonl(tmp_path / "world" / "runs" / "audit1" / "fp8_twice.jsonl", [line(a.question, a.text) for a in Maker().answers(2, seed=5)])
    page(world, "/")
    library(world).home.save_key("openrouter", KEY)
    first(world)
    second(world, monkeypatch)
    send(world, step="3", questions="session", size="small", go="")
    assert f'value="{session_id(world, "audit1", "fp8_twice")}"' in page(world, f"{NEW}?step=3")


def test_a_session_that_is_trusted_costs_nothing(wide):
    first(wide, name="From a run", method=ALL)
    trusted = session_id(wide, "ref", "wl_node_maker")
    assert send(wide, step="2", **{"from": "session"}, go="") == f"{NEW}?step=2"
    text = page(wide, f"{NEW}?step=2")
    assert trusted in text and 'type="password"' not in text
    assert send(wide, step="2", **{"from": "session"}, session=trusted, go="next") == f"{NEW}?step=4", "its questions are there already"
    assert "It costs nothing" in words(page(wide, f"{NEW}?step=4"))
    said = words(page(wide, wide.post(f"{NEW}/build", follow_redirects=False).headers["location"]))
    assert "From a run is ready" in said
    (made,) = [m for m in library(wide).mechanisms() if m.reference]
    info = library(wide).info(made.reference)
    assert info.label == "Maker API on 15 January 2027", "a result names it in the middle of a sentence"
    assert set(info.honest_each.values()) == {POOL} and set(info.held_each.values()) == {40 - POOL}, "the last few answers are kept apart for the note"
    outcome = lambda route: words(part(page(wide, press(wide, session_id(wide, "audit1", route), made.id).headers["location"]), "Verification"))
    assert outcome("fp8_other2").startswith("Verification Differs") and outcome("wl_node_same1").startswith("Verification Matches")


def test_a_reference_that_exists_can_be_used_under_another_name(world):
    first(world, method="text-audit")
    known = library(world).references()[0].id
    assert send(world, step="2", **{"from": "reference"}, go="") == f"{NEW}?step=2"
    assert "Uses its answers under your own name, with a line of your own." in words(page(world, f"{NEW}?step=2"))
    assert send(world, step="2", **{"from": "reference"}, reference=known, go="next") == f"{NEW}?step=4"
    world.post(f"{NEW}/build", follow_redirects=False)
    (made,) = [m for m in library(world).mechanisms() if m.reference]
    assert (made.reference, made.methods) == (known, ("text-audit",))


def test_another_server_needs_an_address(world):
    first(world)
    assert send(world, step="2", **{"from": "server"}, address="not an address", there="x", go="next") == f"{NEW}?step=2"
    assert "http" in words(page(world, f"{NEW}?step=2"))
    with Model() as host:
        assert send(world, step="2", **{"from": "server"}, address=host.url, there="local-model", key=KEY, go="next") == f"{NEW}?step=3"
        assert not any(shown_of(KEY, json.dumps(library(world).home.settings())) for _ in "x") and library(world).home.key("openrouter") is None
        send(world, step="3", questions="fresh", size="small", go="next")
        assert "It costs nothing" in words(page(world, f"{NEW}?step=4"))
        said = words(page(world, world.post(f"{NEW}/build", follow_redirects=False).headers["location"]))
        assert "is ready" in said and all(a.body["model"] == "local-model" and a.header("authorization") == f"Bearer {KEY}" for a in host.requests)


def test_a_build_that_fails_says_why_and_can_be_started_again(world, monkeypatch):
    from made_up_host import refusal
    library(world).home.save_key("openrouter", KEY)
    first(world)
    second(world, monkeypatch)
    send(world, step="3", questions="fresh", size="small", go="next")
    with Model() as host:
        host.bend = lambda number, asked: refusal(402, "Insufficient credits")
        monkeypatch.setattr("oiv.studio.pages.building.ROUTER", host.url)
        said = words(page(world, world.post(f"{NEW}/build", follow_redirects=False).headers["location"]))
    assert "Nothing was built" in said and "credit" in said and "Build it" in said


def test_the_questions_of_a_past_session_can_be_asked(world, monkeypatch):
    library(world).home.save_key("openrouter", KEY)
    chosen = session_id(world, "audit1", "fp8_other2")
    text = words(page(world, f"{NEW}?session={chosen}"))
    assert "Step 2 of 4" in text and "Name My model-x Model model-x" in text
    second(world, monkeypatch)
    said = page(world, f"{NEW}?step=3")
    assert "The questions of a past session" in words(said)
    send(world, step="3", questions="session", asks=chosen, size="small", go="next")
    said = words(page(world, f"{NEW}?step=4"))
    assert f"Asks Alpha {len(QUESTIONS)} questions many times over and keeps {(10 + POOL) * len(QUESTIONS)} answers." in said
    assert "The questions of the past session are sent, and none of its answers." in said
    monkeypatch.setattr(building, "from_host", lambda library, order, job: building.from_session(
        library, order.name, order.methods, client_session(world, chosen), order.label, job))
    text = page(world, world.post(f"{NEW}/build", follow_redirects=False).headers["location"])
    assert "Verify a session with it" in words(text) and len(re.findall(r'<a href="/sessions/', text)) == 8 and "more sessions" in words(text)


def client_session(client, session_id):
    return client.app.state.studio.workspace.session(session_id)


def test_starting_again_forgets_the_choices(world):
    first(world)
    assert world.post(f"{NEW}/clear", follow_redirects=False).headers["location"] == NEW
    assert "Step 1 of 4" in words(page(world, NEW)) and "My model X" not in page(world, NEW)


# the simple way, for somebody who is no admin -------------------------------------------------
MAKER = entry("vendor/fp8", "Vendor")
SIMPLE = f"{NEW}?model={MODEL}"
WORDS = ("mechanism", "reference", "token", "text audit", "Step 1", "Trusted source")


@pytest.fixture
def everybody(tmp_path, monkeypatch):
    root = build_audit_world(tmp_path / "world")
    monkeypatch.setattr(hosts, "get_json", lambda *a, **k: pytest.fail("the list was read without being asked for"))
    monkeypatch.setattr(building, "SIZES", {"small": building.Size(6, 4, 10), "usual": building.Size(9, 6, 10), "large": building.Size(12, 8, 12)})
    return start(root)


def plain_words(text: str) -> str:
    said = words(text)
    assert not any(word.lower() in said.lower() for word in WORDS), said
    return said


def read_hosts(client, monkeypatch, *entries):
    page(client, SIMPLE)  # the page keeps the model it is about
    listed(monkeypatch, *entries)
    answer = client.post(f"{NEW}/hosts", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == f"{NEW}?model=vendor/model-x"
    monkeypatch.setattr(hosts, "get_json", lambda *a, **k: pytest.fail("the list was read again"))


def test_somebody_who_is_no_admin_builds_from_one_page_that_first_reads_the_hosts(everybody):
    page(everybody, NEW, status=404)
    text = page(everybody, SIMPLE)
    said = plain_words(text)
    assert "short questions" in said and "OpenRouter key" in said and "this computer" in said
    assert 'formaction="/mechanisms/new/hosts"' in text or 'action="/mechanisms/new/hosts"' in text
    assert "Build it for at most" not in said and 'action="/mechanisms/new/build"' not in text
    assert page(everybody, f"{NEW}?session={session_id(everybody, 'audit1', 'fp8_other2')}").count('action="/mechanisms/new/hosts"') == 1


def test_the_maker_answers_for_the_real_model_when_it_serves_it(everybody, monkeypatch):
    read_hosts(everybody, monkeypatch, entry("alpha/us", "Alpha"), MAKER)
    text = page(everybody, SIMPLE)
    said = plain_words(text)
    assert "Vendor" in said and "A host you trust" not in said and "<select" not in text
    cost = re.search(r"Build it for at most (\$[\d.,]+)", said)
    assert cost and said.index(f"at most {cost[1]}") < said.index("Build it for")
    assert 'type="password" name="key"' in text, "no key is saved yet"


def test_without_the_maker_a_host_you_trust_is_chosen_first(everybody, monkeypatch):
    read_hosts(everybody, monkeypatch, entry("alpha/us", "Alpha"), entry("beta", "Beta", prompt=3e-7))
    text = page(everybody, SIMPLE)
    said = plain_words(text)
    assert "A host you trust" in said and 'value="alpha/us"' in text and 'value="beta"' in text and "Build it for" not in said
    assert send(everybody, step="2", host="beta") == f"{NEW}?model=vendor/model-x"
    library(everybody).home.save_key("openrouter", KEY)
    text = page(everybody, SIMPLE)
    assert re.search(r'value="beta" selected', text) and "Build it for at most $" in words(text) and 'name="key"' not in text


def test_the_build_takes_the_usual_choices_whatever_the_forms_said(everybody, monkeypatch):
    read_hosts(everybody, monkeypatch, MAKER)
    send(everybody, step="1", name="Mine", model=MODEL, method=["token-count"], go="next")
    send(everybody, step="3", questions="session", size="large", go="next")
    seen = []
    monkeypatch.setattr(building, "from_host", lambda library, order, job: seen.append(order) or (_ for _ in ()).throw(building.NotBuilt("Stopped here.")))
    where = everybody.post(f"{NEW}/build", data={"key": KEY}, follow_redirects=False).headers["location"]
    assert where.startswith(f"{NEW}?run=") and library(everybody).home.key(asking.KEY) == KEY
    (order,) = seen
    assert (order.name, order.model, order.methods, order.questions, order.size) == ("My model-x", MODEL, tuple(ALL), None, building.SIZES["usual"])
    assert order.host.tag == "vendor/fp8"
    said = plain_words(page(everybody, where))
    assert "Nothing was built" in said and "Stopped here." in said


def test_what_is_built_leads_to_sessions_and_guardrails_and_to_no_admin_page(everybody, monkeypatch):
    library(everybody).home.save_key("openrouter", KEY)
    read_hosts(everybody, monkeypatch, entry("alpha/us", "Alpha"), MAKER)
    page(everybody, SIMPLE)
    with Model() as host:
        monkeypatch.setattr(wire, "ROUTER", host.url)
        monkeypatch.setattr(asking, "ROUTER", host.url)
        monkeypatch.setattr("oiv.studio.pages.building.ROUTER", host.url)
        text = page(everybody, everybody.post(f"{NEW}/build", follow_redirects=False).headers["location"])
    said = plain_words(text)
    assert "is ready" in said and "Verify a session with it" in said and '<a class="button" href="/live">' in text and "Open Guardrails" in said
    assert "/mechanisms" not in text.split("<main", 1)[1] and "/attack" not in text and "with=" not in text
