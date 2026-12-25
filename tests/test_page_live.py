"""Live calls. Choosing what is guarded, connecting OpenCode, and what the page says while calls go through."""
import json
import re

import pytest

from conftest import build_audit_world
from made_up_host import KEY, shown_of
from oiv import hosts
from oiv.gate import CALLS
from studio_kit import page, part, start, words
from test_gate import HEADERS, MODEL, REFERENCE, Clock, body, grown, minute, no_credit, setting, world  # noqa: F401  a gate, its rule and a router behind it
from test_hosts import entry
from test_page_opencode import listed

LIVE = "/live"


@pytest.fixture
def client(tmp_path, monkeypatch, setting):  # noqa: F811
    """A studio over the library of `setting`, with an OpenCode folder of its own."""
    guard, _, _ = setting
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(hosts, "get_json", lambda *a, **k: pytest.fail("the list was read without being asked for"))
    made = start(build_audit_world(tmp_path / "studio"))
    studio = made.app.state.studio
    studio.library.home, studio.library = guard.home, guard._library()
    return made


def send(client, act="on", status=303, **fields):
    answer = client.post(f"{LIVE}/{act}", data=fields, follow_redirects=False)
    assert answer.status_code == status, answer.text
    return answer.headers.get("location", "")


def turn_on(client, rule, **changes):
    return send(client, **{"model": rule.model, "host": rule.tag, "mechanism": list(rule.mechanisms), "every": "5", "hold": "yes", **changes})


def call(client, sent=None):
    return client.post(f"/v1{CALLS}", content=sent or body(), headers=HEADERS)


def opencode(tmp_path):
    return tmp_path / "person" / ".config" / "opencode" / "opencode.json"


def plugin(tmp_path):
    return tmp_path / "person" / ".config" / "opencode" / "plugins" / "oiv"


# setting it up -----------------------------------------------------------------------------
def test_the_page_starts_with_the_choices_and_asks_nobody(client, setting):  # noqa: F811
    _, rule, behind = setting
    router = behind(taste=1)
    text = page(client, LIVE)
    said = words(text)
    assert "Live calls" in said and "Turn on" in said and "Hold its calls back" in said and "10 calls" in said
    assert f'value="{MODEL}" selected' in text and 'value="alpha/us"' in text and "My model X" in said
    assert re.search(rf'value="{rule.mechanisms[0]}" checked', text), "a mechanism built here is the first choice"
    assert not router.requests and client.app.state.gate.rule is None


def test_the_hosts_are_read_after_a_press(client, setting, monkeypatch):  # noqa: F811
    guard, _, _ = setting
    hosts.path(guard.home, MODEL).unlink()
    text = page(client, LIVE)
    assert "Show the hosts" in words(text) and "alpha/us" not in text
    listed(monkeypatch, entry("alpha/us", "Alpha"), entry("gamma", "Gamma"))
    assert send(client, "hosts", model=MODEL) == LIVE
    assert 'value="gamma"' in page(client, LIVE)


def test_the_cost_of_one_verification_is_shown_before_it_is_turned_on(client, setting):  # noqa: F811
    _, rule, _ = setting
    assert send(client, "choose", model=MODEL, host="alpha/us", mechanism=list(rule.mechanisms), every="25", hold="") == LIVE
    text = page(client, LIVE)
    assert re.search(r"Each verification asks Alpha up to \d+ short questions and costs at most \$0\.\d\d", words(text))
    assert re.search(r'name="every" value="25" checked', text) and re.search(r'name="hold" value="" checked', text)


def test_what_is_missing_is_said_and_nothing_is_turned_on(client, setting):  # noqa: F811
    _, rule, _ = setting
    assert turn_on(client, rule, host="") == LIVE and "Choose a host" in words(page(client, LIVE))
    assert turn_on(client, rule, mechanism=[]) == LIVE and "Choose at least one mechanism" in words(page(client, LIVE))
    assert turn_on(client, rule, every="7") == LIVE and client.app.state.gate.rule.every == 10
    assert turn_on(client, rule, host="nobody") == f"{LIVE}?change=1" and client.app.state.gate.rule.tag == "alpha/us"


def test_a_rule_of_notes_alone_is_not_turned_on_and_the_page_says_why(client, setting):  # noqa: F811
    guard, rule, behind = setting
    router = behind(taste=1)
    notes = guard._library().add("Counts alone", ["token-count", "first-token"], REFERENCE)
    assert turn_on(client, rule, mechanism=[notes.id]) == LIVE
    said = words(page(client, LIVE))
    assert "Choose a mechanism that reads the answers themselves, since what a host reports about itself decides nothing." in said
    assert client.app.state.gate.rule is None and "Turn on" in said and not router.requests
    assert turn_on(client, rule, mechanism=[notes.id, *rule.mechanisms]) == LIVE
    assert set(client.app.state.gate.rule.mechanisms) == {notes.id, *rule.mechanisms}, "beside a mechanism that reads the answers, notes are welcome"


def test_a_mechanism_of_notes_alone_says_in_its_row_that_it_decides_nothing_alone(client, setting):  # noqa: F811
    guard, rule, _ = setting
    guard._library().add("Counts alone", ["token-count", "first-token"], REFERENCE)
    said = words(page(client, f"{LIVE}?model={rule.model}"))
    assert said.count("It decides nothing alone.") == 1, "the other mechanism reads the answers"


def test_a_mechanism_that_was_just_built_can_be_brought_along(client, setting):  # noqa: F811
    guard, rule, _ = setting
    library = guard._library()
    other = library.add("Another one", ["text-audit"], library.mechanisms()[-1].reference)
    text = page(client, f"{LIVE}?with={other.id}")
    assert re.search(rf'value="{other.id}" checked', text) and not re.search(rf'value="{rule.mechanisms[0]}" checked', text)


def test_a_studio_without_any_reference_says_what_to_do_first(tmp_path, monkeypatch):
    root = tmp_path / "bare"
    root.mkdir()
    (root / "config.toml").write_text(f'[studio]\ncache = "{root}/cache"\ndata = "{root}/data"\n')
    text = page(start(root, admin=True), LIVE)
    assert "Build a reference" in words(text) and 'href="/mechanisms/new"' in text


# while it is on ----------------------------------------------------------------------------
def test_a_good_host_is_shown_with_its_receipts(client, setting):  # noqa: F811
    _, rule, behind = setting
    behind(taste=1)
    turn_on(client, rule)
    said = words(page(client, LIVE))
    assert "Alpha" in said and "The first call starts a verification" in said and "No calls yet" in said
    assert call(client).status_code == 200
    text = page(client, LIVE)
    said = words(text)
    assert "Matches" in said and "Calls go through" in said and "after 4 more calls" in said
    row = words(part(text, "Receipts"))
    assert "Alpha" in row and "$0.0007" in row and "40" in row and "Paid" in row
    assert re.search(r"Calls paid 1 ", said) and re.search(r"Router reported for calls \$0\.0007", said) and "Router reported for verifying $" in said
    assert "Router reported" in words(part(text, "Receipts")) and "what the router reported" in text, "a cost is what the router said, and no more"
    assert "The next call is refused before it is sent" in said and "up to 5 of them" in said, "a hold is told with the number of the rule"
    assert re.search(r'href="/reports/[\w-]+"', text)


def test_a_host_that_differs_is_held_until_somebody_lets_it_through(client, setting):  # noqa: F811
    _, rule, behind = setting
    router = behind(taste=2)
    turn_on(client, rule)
    assert call(client).status_code == 422
    text = page(client, LIVE)
    said = words(text)
    assert "Differs" in said and "Its calls are refused before they are sent, so nothing is paid for them" in said and "Let it through" in said and "Held back 1" in said
    assert "Held back" in words(part(text, "Receipts")) and "$0" in words(part(text, "Receipts"))
    assert send(client, "allow") == LIVE and "You let it through" in words(page(client, LIVE))
    assert call(client).status_code == 200 and len(router.calls) == 1


def test_it_can_be_verified_by_hand(client, setting):  # noqa: F811
    guard, rule, behind = setting
    router = behind(taste=1)
    turn_on(client, rule)
    assert send(client, "verify") == LIVE
    assert "Add your OpenRouter key" in words(page(client, LIVE)) and not router.requests
    guard.home.save_key("openrouter", KEY)
    send(client, "verify")
    assert "Matches" in words(page(client, LIVE)) and behind.rounds() == 1


def test_a_verification_by_hand_takes_the_saved_key_and_never_the_one_of_a_call(client, setting):  # noqa: F811
    guard, rule, behind = setting
    router = behind(taste=1)
    turn_on(client, rule)
    assert call(client).status_code == 200 and behind.rounds() == 1
    assert {asked.header("authorization") for asked in router.requests} == {f"Bearer {KEY}"}, "the questions that a call starts go out with its key"
    asked = len(router.requests)
    send(client, "verify")
    assert "Add your OpenRouter key under Keys to verify from this page." in words(page(client, LIVE))
    assert len(router.requests) == asked and behind.rounds() == 1, "the key of the call that came before is not there to use"
    guard.home.save_key("openrouter", "a-saved-key-0c4e81b7d2")
    send(client, "verify")
    assert behind.rounds() == 2 and {a.header("authorization") for a in router.requests[asked:]} == {"Bearer a-saved-key-0c4e81b7d2"}


# what verifying may cost --------------------------------------------------------------------
def test_what_verifying_may_cost_in_an_hour_is_chosen_with_the_rule(client, setting):  # noqa: F811
    _, rule, _ = setting
    text = page(client, LIVE)
    assert re.search(r'name="cap" value="1" checked', text) and all(f'name="cap" value="{value}"' in text for value in ("0.25", "5", "25"))
    assert "$0.25" in words(text) and "no new one starts" in words(text)
    assert send(client, "choose", model=MODEL, host="alpha/us", mechanism=list(rule.mechanisms), every="25", hold="yes", cap="25") == LIVE
    assert re.search(r'name="cap" value="25" checked', page(client, LIVE)), "it is kept with the other choices while somebody chooses"
    turn_on(client, rule, cap="5")
    assert client.app.state.gate.rule.cap == 5.0 and "$5.00 in one hour" in words(page(client, LIVE))
    assert re.search(r'name="cap" value="5" checked', page(client, f"{LIVE}?change=1"))
    turn_on(client, rule, cap="a lot")
    assert client.app.state.gate.rule.cap == 1.0, "what is no choice is the usual amount"


def test_the_page_says_when_a_host_that_could_not_be_verified_is_asked_again(client, setting):  # noqa: F811
    guard, rule, behind = setting
    router = behind(taste=1)
    router.bend = no_credit
    clock = client.app.state.gate.clock = Clock()
    turn_on(client, rule)
    assert call(client).status_code == 422
    asked, said = len(router.requests), words(page(client, LIVE))
    assert "It could not be verified." in said and f"The host is asked again with the first call after {minute(clock.now + 60)}." in said and "Let it through" in said
    answer = call(client)
    assert answer.status_code == 422 and f"is asked again with the first call after {minute(clock.now + 60)}" in answer.json()["error"]["message"]
    assert len(router.requests) == asked
    router.bend = lambda number, asked: None
    guard.home.save_key("openrouter", KEY)
    send(client, "verify")
    assert "Matches" in words(page(client, LIVE)), "somebody who starts one by hand does not wait"


def test_the_page_says_when_the_hour_cost_what_is_allowed(client, setting):  # noqa: F811
    guard, rule, behind = setting
    behind(taste=1)
    gate = client.app.state.gate
    clock = gate.clock = Clock()
    turn_on(client, rule)
    gate.paid(gate.rule, 1.25)
    sentence = f"Verifying this host cost up to $1.25 in the last hour, which reaches the $1.00 you allow, so it is not asked again before {minute(clock.now + 3600)}."
    answer = call(client)
    assert answer.status_code == 422 and sentence in answer.json()["error"]["message"]
    assert sentence in words(page(client, LIVE)) and "Let it through" in words(page(client, LIVE))
    guard.home.save_key("openrouter", KEY)
    send(client, "verify")
    assert sentence in words(page(client, LIVE)) and behind.rounds() == 0, "one that is started by hand costs money as well"
    send(client, "allow")
    assert call(client).status_code == 200
    clock.now += 3600
    send(client, "verify")
    assert "Matches" in words(page(client, LIVE)) and behind.rounds() == 1


def test_only_telling_says_so(client, setting):  # noqa: F811
    _, rule, behind = setting
    behind(taste=2)
    turn_on(client, rule, hold="")
    assert call(client).status_code == 200
    said = words(page(client, LIVE))
    assert "Differs" in said and "Its calls still go through" in said and "Let it through" not in said


def test_it_can_be_changed_and_turned_off(client, setting):  # noqa: F811
    _, rule, _ = setting
    turn_on(client, rule)
    text = page(client, f"{LIVE}?change=1")
    assert "Turn on" not in words(text) and "Save" in words(text) and re.search(r'name="every" value="5" checked', text)
    turn_on(client, rule, every="50")
    assert client.app.state.gate.rule.every == 50
    assert send(client, "off") == LIVE and client.app.state.gate.rule is None and "Turn on" in words(page(client, LIVE))


def test_the_page_follows_the_calls_by_itself(client, setting):  # noqa: F811
    _, rule, _ = setting
    assert "data-live" not in page(client, LIVE), "a form somebody fills in stays as it is"
    turn_on(client, rule)
    assert re.search(r'data-live="\d+"', page(client, LIVE))


def test_neither_the_key_nor_a_word_of_a_session_is_on_the_page(client, setting):  # noqa: F811
    _, rule, behind = setting
    behind(taste=1)
    turn_on(client, rule)
    call(client)
    text = page(client, LIVE)
    assert not shown_of(KEY, text, least=6) and "goes in a pie" not in text and "A ripe " not in text


# OpenCode ----------------------------------------------------------------------------------
def test_opencode_is_connected_and_disconnected_by_a_press(client, tmp_path):
    said = words(page(client, LIVE))
    assert "Connect OpenCode" in said and not plugin(tmp_path).exists()
    assert "This puts a small plugin into ~/.config/opencode/plugins/oiv. Your own config is not touched, and disconnecting deletes that folder." in said
    assert send(client, "connect") == LIVE
    kept = json.loads((plugin(tmp_path) / "oiv.json").read_text())
    assert kept["address"] == "http://127.0.0.1:80/v1" and re.fullmatch(r"[0-9a-f]{64}", kept["secret"])
    assert kept["secret"] == client.app.state.studio.home.key("opencode-plugin"), "the studio keeps its side of the secret"
    assert {one.name for one in plugin(tmp_path).iterdir()} == {"oiv.json", "server.js", "tui.js"} and not opencode(tmp_path).exists()
    said = words(page(client, LIVE))
    assert "OpenCode is connected" in said and "While this studio is off, OpenCode says so and sends nothing" in said
    assert kept["secret"] not in page(client, LIVE), "the secret is never shown"
    assert send(client, "disconnect") == LIVE and not plugin(tmp_path).exists() and not opencode(tmp_path).exists()
    assert client.app.state.studio.home.key("opencode-plugin") is None and "Connect OpenCode" in words(page(client, LIVE))


def test_a_config_with_comments_is_left_as_it_is_and_opencode_is_connected_all_the_same(client, tmp_path):
    opencode(tmp_path).parent.mkdir(parents=True)
    opencode(tmp_path).write_text('{ // mine\n "model": "a/b" }')
    send(client, "connect")
    text = page(client, LIVE)
    assert "OpenCode is connected" in words(text) and "left alone" not in words(text) and "baseURL" not in text
    assert opencode(tmp_path).read_text() == '{ // mine\n "model": "a/b" }' and (plugin(tmp_path) / "server.js").is_file()


def test_a_plugin_folder_that_cannot_be_written_is_said_in_a_sentence(client, tmp_path):
    plugin(tmp_path).parent.mkdir(parents=True)
    plugin(tmp_path).write_text("something of the person's own")
    send(client, "connect")
    said = words(page(client, LIVE))
    assert "OpenCode's plugin folder could not be written (~/.config/opencode/plugins/oiv is there already" in said and "Connect OpenCode" in said
    assert plugin(tmp_path).read_text() == "something of the person's own"


def test_an_address_of_another_studio_is_named(client, tmp_path):
    opencode(tmp_path).parent.mkdir(parents=True)
    opencode(tmp_path).write_text(json.dumps({"providers": {"openrouter": {"settings": {"baseURL": "http://127.0.0.1:9999/v1"}}}}))
    assert "http://127.0.0.1:9999/v1" in words(page(client, LIVE)) and "Connect OpenCode" in words(page(client, LIVE))
