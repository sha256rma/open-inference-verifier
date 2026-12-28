"""Guardrails. One switch, two settings, a panel for each model in play, connecting OpenCode, and the receipts."""
import json
import re
import time
from types import SimpleNamespace

import pytest

from conftest import build_audit_world
from made_up_host import KEY, shown_of
from oiv import hosts
from oiv.gate import CALLS, HOUR
from oiv.studio.pages import live
from studio_kit import page, part, start, words
from test_gate import HEADERS, LADDER, MODEL, body, grown, lists, setting, world  # noqa: F401  a gate with Guardrails on and a router behind it

LIVE = "/live"


@pytest.fixture
def client(tmp_path, monkeypatch, setting):  # noqa: F811
    """A studio over the library of `setting`, with an OpenCode folder of its own. A page view that reads the router's list fails the test."""
    guard, _ = setting
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(hosts, "get_json", lambda *a, **k: pytest.fail("the list was read without being asked for"))
    made = start(build_audit_world(tmp_path / "studio"))
    studio = made.app.state.studio
    studio.library.home, studio.library = guard.home, guard._library()
    lists(guard, *LADDER[:2], age=-time.time() + guard.clock())  # the list was read a moment ago, as the studio's own clock has it
    return made


def send(client, act, status=303, **fields):
    answer = client.post(f"{LIVE}/{act}", data=fields, follow_redirects=False)
    assert answer.status_code == status, answer.text
    return answer.headers.get("location", "")


def call(client, sent=None):
    return client.post(f"/v1{CALLS}", content=sent or body(), headers=HEADERS)


def opencode(tmp_path):
    return tmp_path / "person" / ".config" / "opencode" / "opencode.json"


def plugin(tmp_path):
    return tmp_path / "person" / ".config" / "opencode" / "plugins" / "oiv"


# the switch and the two settings -----------------------------------------------------------
def test_the_page_has_one_switch_and_two_settings_and_no_pickers(client):
    text = page(client, LIVE)
    said = words(text)
    assert "Your calls go to a host that passed a verification." in said and "match the real model" not in said
    assert "Guardrails" in said and re.search(r'name="on" value="yes" checked', text) and "<select" not in text
    assert re.search(r'name="every" value="10" checked', text) and re.search(r'name="cap" value="1" checked', text)
    assert all(f'name="every" value="{n}"' in text for n in (5, 25, 50)) and all(f'name="cap" value="{v}"' in text for v in ("0.25", "5", "25"))
    assert "/live/choose" not in text and "/live/hosts" not in text and "Read them again" not in said and "Hold its calls back" not in said
    assert "No model in play" in said and "Send a message in OpenCode" in said
    assert client.post(f"{LIVE}/choose", data={}, follow_redirects=False).status_code == 404


def test_the_settings_save_when_they_change_and_keep_what_was_verified(client, setting):  # noqa: F811
    guard, behind = setting
    behind()
    assert call(client).status_code == 200
    before = guard.of(MODEL)
    assert send(client, "settings", every="25") == LIVE and guard.every == 25
    assert send(client, "settings", cap="5") == LIVE and guard.cap == 5.0
    send(client, "settings", every="7", cap="a lot")
    assert (guard.every, guard.cap, guard.of(MODEL)) == (25, 5.0, before), "what is no choice changes nothing"
    assert re.search(r'name="every" value="25" checked', page(client, LIVE))


def test_the_switch_turns_guardrails_off_and_on(client, setting):  # noqa: F811
    guard, _ = setting
    assert send(client, "switch") == LIVE and guard.on is False
    assert send(client, "switch", on="yes") == LIVE and guard.on is True


def test_before_guardrails_are_on_the_page_says_what_they_can_cost(client, setting):  # noqa: F811
    guard, behind = setting
    router = behind()
    guard.turn_off()
    assert call(client).status_code == 200 and not router.questions
    said = words(page(client, LIVE))
    assert "To verify a host, OIV sends it a few short prompts with the key of your call. Verifying costs at most $1.00 an hour." in said
    assert re.search(r"One verification costs at most \$0\.\d\d\. OIV spends nothing before you turn Guardrails on\.", said)
    assert not router.questions
    guard.turn_on()
    assert "OIV spends nothing before" not in words(page(client, LIVE))


# the panels ----------------------------------------------------------------------------------
def test_a_verified_model_shows_its_host_its_result_and_its_hosts(client, setting):  # noqa: F811
    guard, behind = setting
    behind()
    assert call(client).status_code == 200
    text = page(client, LIVE)
    said = words(text)
    assert "Verified" in said and "model-x through Alpha" in said and "OIV verifies again after 9 more calls." in said and re.search(r"Verified (just now|1 minute ago)\.", said)
    assert 'data-outcome="match"' in text and re.search(r'href="/reports/[\w-]+"', text)
    hosts_part = words(part(text, "model-x"))
    assert "Alpha $2.00 and $6.00 In use" in hosts_part and "Beta $3.00 and $9.00 Not tried" in hosts_part
    row = words(part(text, "Receipts"))
    assert "Alpha" in row and "$0.0007" in row and "Paid" in row
    assert re.search(r"Calls paid 1 Cost of calls \$0\.\d+ Held back 0 Cost of verifying \$", said), "four plain figures"
    assert re.search(r"When Host Model Session Cost Result", row) and "Router reported" not in said.replace("The cost shows what the router reported.", "")
    assert "The cost shows what the router reported. You pay the router, and the router pays the host." in text
    assert re.search(r'data-live="\d+"', text), "the page asks for itself again while it is on"
    assert re.search(r"Verify now for at most \$0\.\d\d", said), "a press that spends money says how much at most"
    assert "Tokens in" not in row and "Tokens out" not in row and "tokens" not in said, "token counts are for the owner"
    client.app.state.studio.owner = True
    owner = words(part(page(client, LIVE), "Receipts"))
    assert "Tokens in" in owner and "Tokens out" in owner and "Dollars for a million tokens" in words(page(client, LIVE))
    client.app.state.studio.owner = False
    hosts.path(guard.home, MODEL).unlink()
    said = words(page(client, LIVE))
    assert "Verify now" in said and "Verify now for at most" not in said, "without a list nobody knows the price"


def test_the_report_of_a_guarded_host_opens_each_response_it_gave(client, setting):  # noqa: F811
    _, behind = setting
    behind()
    assert call(client).status_code == 200
    address = re.search(r'href="(/reports/[\w-]+)"', page(client, LIVE))[1]
    text = page(client, address)
    first = re.search(r'data-opens="(\d+)"', text)[1]
    said = words(page(client, f"{address}/responses/{first}"))
    assert f"Response {first} of" in said and "This host" in said and "The real model" in said and "no longer" not in said


def test_a_model_whose_hosts_differ_is_held_until_somebody_lets_its_calls_through(client, setting):  # noqa: F811
    guard, behind = setting
    router = behind(taste=2)
    assert call(client).status_code == 422
    text = page(client, LIVE)
    said = words(text)
    assert "Held" in said and "No host of model-x passed." in said and "Let calls through" in said and 'data-outcome="differs"' in text
    assert "Beta $3.00 and $9.00 Differs" in words(part(text, "model-x"))
    assert "Held back 1" in said and "Held back" in words(part(text, "Receipts"))
    assert send(client, "allow", model=MODEL) == LIVE and "You let its calls through" in words(page(client, LIVE))
    assert call(client).status_code == 200 and len(router.calls) == 1 and "Let through" in words(part(page(client, LIVE), "Receipts"))


def test_a_model_without_a_verification_has_a_button_to_build_one(client, setting):  # noqa: F811
    _, behind = setting
    behind()
    assert call(client, body("other/model-y")).status_code == 200
    text = page(client, LIVE)
    said = words(text)
    assert "Not verified" in said and "No verification exists for model-y yet." in said and "Build a verification" in said
    assert 'href="/mechanisms/new?model=other/model-y"' in text and "Not verified" in words(part(text, "Receipts"))


def test_sessions_of_a_model_are_listed_and_live_now_for_30_seconds():
    now = 1_800_000_000.0
    made = lambda name, ago, model=MODEL: SimpleNamespace(id=name, title=name.title(), claimed_model=model, ended=now - ago, updated=None)
    sessions = [made("fresh", 29), made("quiet", 31), made("older", 29 * 60), made("gone", 31 * 60), made("other", 5, "other/model-y")]
    listed = live.sessions_of(sessions, MODEL, now)
    assert [(s["id"], s["live"]) for s in listed] == [("fresh", True), ("quiet", False), ("older", False)]
    assert live.in_play(sessions, [], now) == ["other/model-y", MODEL], "newest first"
    assert live.in_play([], [{"model": MODEL, "at": now - HOUR + 1}, {"model": "x/old", "at": now - HOUR - 1}], now) == [MODEL]


def test_a_session_counts_from_when_its_program_last_changed_it():
    now = 1_800_000_000.0
    session = SimpleNamespace(id="long", title="Long", claimed_model=MODEL, ended=now - 3 * HOUR, updated=now - 5)
    assert live.in_play([session], [], now) == [MODEL], "its last response is hours old, and its program changed it a moment ago"
    assert live.sessions_of([session], MODEL, now) == [{"id": "long", "title": "Long", "live": True}]


def test_a_session_dated_ahead_of_the_clock_is_not_listed():
    now = 1_800_000_000.0
    made = lambda name, ahead: SimpleNamespace(id=name, title=name.title(), claimed_model=MODEL, ended=now + ahead, updated=None)
    listed = live.sessions_of([made("near", 29), made("far", 31)], MODEL, now)
    assert [(s["id"], s["live"]) for s in listed] == [("near", True)], "a clock can run half a minute ahead, and no session comes from next month"


def test_a_session_without_a_title_is_listed_by_a_name_and_never_by_its_id():
    now = 1_800_000_000.0
    session = SimpleNamespace(id="6d637d182e64", title=None, claimed_model=MODEL, ended=now - 5, updated=None)
    assert live.sessions_of([session], MODEL, now) == [{"id": "6d637d182e64", "title": "Untitled session", "live": True}]
    assert live.sessions_of([session], MODEL, now, name=lambda s: "Gamma")[0]["title"] == "Gamma", "whoever asks can name it as its card does"


def test_a_panel_lists_its_newest_sessions_by_the_names_on_their_cards_and_counts_the_rest(client, monkeypatch):
    mine = sorted((s for s in client.app.state.studio.workspace.sessions if s.claimed_model and s.claimed_model.endswith("model-x")), key=lambda s: s.ended)
    newest = mine[-1]
    monkeypatch.setattr(client.app.state.gate, "clock", lambda: newest.ended + 10)
    monkeypatch.setattr(live, "CHANGED", 30 * 24 * HOUR)  # the made-up sessions lie hours apart, so the test looks back far enough to see several
    monkeypatch.setattr(live, "LISTED", 2)
    text = page(client, LIVE)
    listed = re.findall(r'<li data-key="(\w+)"><a href="/sessions/\w+">([^<]+)</a>', text)
    assert [key for key, _ in listed] == [mine[-1].id, mine[-2].id], "the two that changed last, newest first"
    assert all(name and name != key for key, name in listed), "each by a name"
    assert re.search(r"and \d+ more", words(part(text, "model-x"))), "and a count for the others of the past 30 minutes"
    assert listed[0][1] in words(page(client, f"/sessions/{newest.id}")), "the name its card and its page have"


def test_no_lock_shows_while_guardrails_are_off(client, setting):  # noqa: F811
    guard, behind = setting
    behind()
    assert call(client).status_code == 200 and "model-x through Alpha" in words(page(client, LIVE))
    guard.turn_off()
    text = page(client, LIVE)
    said = words(text)
    assert "Off" in said and 'class="box lock"' not in text and "model-x through Alpha" not in said, "while they are off the router picks the host, so no host is said to be in use"
    assert "No model in play" not in said and "Verify again every" in said and "Receipts" in said, "the settings and what the calls came to stay"


def test_a_receipt_keeps_the_name_of_its_model_on_one_line(client, setting):  # noqa: F811
    _, behind = setting
    behind()
    assert call(client).status_code == 200
    assert re.search(r'<td class="unbroken">model-x</td>', part(page(client, LIVE), "Receipts"))


def test_no_page_view_reads_the_list_or_asks_a_host(client, setting):  # noqa: F811
    guard, behind = setting
    router = behind()
    assert call(client).status_code == 200
    asked = len(router.requests)
    lists(guard, *LADDER[:2], age=-time.time() + guard.clock() + 2 * HOUR)  # a list older than an hour is read again only for a verification
    for _ in range(3):
        page(client, LIVE)
    assert len(router.requests) == asked


def test_it_can_be_verified_by_hand_with_the_saved_key_alone(client, setting):  # noqa: F811
    guard, behind = setting
    router = behind()
    assert call(client).status_code == 200 and behind.rounds() == 1
    asked = len(router.requests)
    send(client, "verify", model=MODEL)
    assert "Add your OpenRouter key under Keys to verify from this page." in words(page(client, LIVE))
    assert len(router.requests) == asked, "the key of the call that came before is not there to use"
    guard.home.save_key("openrouter", "a-saved-key-0c4e81b7d2")
    send(client, "verify", model=MODEL)
    while guard.verifying(MODEL) is not None:
        time.sleep(0.02)
    assert behind.rounds() == 2 and {a.header("authorization") for a in router.requests[asked:]} == {"Bearer a-saved-key-0c4e81b7d2"}


def test_neither_the_key_nor_a_word_of_a_session_is_on_the_page(client, setting):  # noqa: F811
    _, behind = setting
    behind()
    call(client)
    text = page(client, LIVE)
    assert not shown_of(KEY, text, least=6) and "goes in a pie" not in text and "A ripe " not in text


# OpenCode ----------------------------------------------------------------------------------
def test_opencode_is_connected_and_disconnected_by_a_press(client, tmp_path):
    said = words(page(client, LIVE))
    assert "Connect OpenCode" in said and not plugin(tmp_path).exists()
    assert "This adds a small plugin to ~/.config/opencode/plugins/oiv. OIV leaves your own settings alone. Disconnect removes the folder." in said
    assert send(client, "connect") == LIVE
    kept = json.loads((plugin(tmp_path) / "oiv.json").read_text())
    assert kept["address"] == "http://127.0.0.1:80/v1" and re.fullmatch(r"[0-9a-f]{64}", kept["secret"])
    assert kept["secret"] == client.app.state.studio.home.key("opencode-plugin"), "the studio keeps its side of the secret"
    assert {one.name for one in plugin(tmp_path).iterdir()} == {"oiv.json", "server.js", "tui.js"} and not opencode(tmp_path).exists()
    said = words(page(client, LIVE))
    assert "OpenCode is connected" in said and "When OIV stops, OpenCode tells you and sends nothing" in said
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
    assert "OIV could not write OpenCode's plugin folder (~/.config/opencode/plugins/oiv already exists" in said and "Connect OpenCode" in said
    assert plugin(tmp_path).read_text() == "something of the person's own"


def test_an_address_of_another_studio_is_named(client, tmp_path):
    opencode(tmp_path).parent.mkdir(parents=True)
    opencode(tmp_path).write_text(json.dumps({"providers": {"openrouter": {"settings": {"baseURL": "http://127.0.0.1:9999/v1"}}}}))
    assert "http://127.0.0.1:9999/v1" in words(page(client, LIVE)) and "Connect OpenCode" in words(page(client, LIVE))
