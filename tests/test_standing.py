"""What a program on this machine is told about the guarded host, and how the studio proves that it is the one that answers.
The plugin for OpenCode asks this before each call."""
import hashlib
import hmac
import json
import threading
import time
from dataclasses import asdict

import pytest
from fastapi.testclient import TestClient

from conftest import build_audit_world
from oiv import hosts, opencode_config
from oiv.gate import KIND, SESSION, SPENT, Rule, Standing
from oiv.home import Home
from oiv.reports import FORMAT, Reports
from oiv.studio.app import create_app
from studio_kit import start

MODEL = "vendor/model-x"
RULE = Rule(MODEL, "alpha/us", ("text-audit",), 5, True)
PAGE = "http://testserver/live"
HERE = "http://127.0.0.1:80/v1"  # this studio as a press of its button names it, where the test client gives it no port of its own
NONCE = "5f" * 32
ALPHA = {"tag": "alpha/us", "provider_name": "Alpha", "pricing": {"prompt": "0.000002", "completion": "0.000006"}, "status": 0}


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    """A studio that knows one host of one model by its name. Each test says what is guarded and how the host stands."""
    client = start(build_audit_world(tmp_path_factory.mktemp("standing")))
    home = client.app.state.studio.library.home
    home.write(hosts.path(home, MODEL), json.dumps({"model": MODEL, "read_at": 5000.0, "document": {"data": {"endpoints": [ALPHA]}}}))
    return client


def report(client, outcome: str) -> str:
    """A report as a verification of the guarded host leaves it."""
    return Reports(client.app.state.studio.library.home).save({
        "format": FORMAT, "at": 1000.0, "kind": KIND, "outcome": outcome, "reference": [{"id": "r1", "label": "My model X"}],
        "mechanisms": [{"method": "text-audit", "outcome": outcome, "reference": "r1", "detail": {}}]})


def told(client, rule: Rule | None = RULE, **found) -> dict:
    """What the studio says once this is guarded and the host stands like this."""
    gate = client.app.state.gate
    gate.turn_off()
    if rule is not None:
        gate.turn_on(rule)
        gate.home.set("standing", asdict(Standing(**found)) if found else None)
    answer = client.get("/live/standing")
    assert answer.status_code == 200 and answer.headers["content-type"] == "application/json"
    return answer.json()


def test_a_studio_says_that_it_is_there_and_where_its_page_is(studio):
    said = told(studio, None)
    assert said == {"oiv": 1, "page": PAGE, "state": "off", "kind": "info", "stamp": "off",
                    "said": f"No host is guarded, so every call passes through. Open {PAGE} to choose one."}


def test_a_studio_that_still_reads_its_files_says_so_and_does_not_fail(tmp_path):
    client = TestClient(create_app(build_audit_world(tmp_path / "world") / "config.toml", background=None, allowed_hosts=["testserver"]))
    assert client.get("/live/standing").json() == {"oiv": 1, "page": PAGE, "state": "starting", "kind": "info", "stamp": "starting",
                                                   "said": "The studio is still reading its files."}


def test_before_the_first_verification_it_says_who_is_asked_and_that_the_call_waits(studio):
    said = told(studio)
    assert (said["state"], said["kind"]) == ("none", "info") and said["said"] == "Alpha is asked before it is paid. The first call waits for the result."
    only_told = told(studio, Rule(MODEL, "alpha/us", ("text-audit",), 5, False))
    assert only_told["said"] == "Alpha is asked with the first call. Calls go on in the meantime."


def test_a_host_that_passed_is_told_in_the_words_of_its_report(studio):
    said = told(studio, outcome="match", report=report(studio, "match"), at=2000.0, since=3)
    assert (said["state"], said["kind"]) == ("passed", "success")
    assert said["said"] == "Alpha passes. These answers look like My model X."
    assert told(studio, outcome="match", report="gone", at=2000.0)["said"] == "Alpha passes."


def test_a_host_that_did_not_pass_is_held_back_and_the_page_is_named(studio):
    said = told(studio, outcome="differs", report=report(studio, "differs"), at=2000.0)
    assert (said["state"], said["kind"]) == ("held", "error")
    assert said["said"] == f"Alpha did not pass, so its calls are held back. Open {PAGE} to see why."


def test_a_host_that_could_not_be_asked_is_told_with_the_reason(studio):
    said = told(studio, outcome="unclear", at=2000.0, trouble="The router refused the key.")
    assert (said["state"], said["kind"]) == ("held", "error")
    assert said["said"] == f"Alpha could not be verified, so its calls are held back. The router refused the key. Open {PAGE} to see why."


def test_somebody_who_chose_to_be_told_only_hears_that_calls_go_on(studio):
    said = told(studio, Rule(MODEL, "alpha/us", ("text-audit",), 5, False), outcome="differs", at=2000.0)
    assert (said["state"], said["kind"]) == ("told", "warning")
    assert said["said"] == "Alpha did not pass. Its calls still go through, since you chose to be told only."


def test_a_host_that_was_let_through_is_named_as_such(studio):
    said = told(studio, outcome="differs", at=2000.0, allowed=True)
    assert (said["state"], said["kind"], said["said"]) == ("allowed", "warning", "You let Alpha through until its next verification.")


@pytest.mark.parametrize("found, words", [
    ({}, "Alpha is being asked. A call that comes now waits for the result."),
    ({"outcome": "unclear", "at": 2000.0, "trouble": "The router refused the key."}, "Alpha is being asked. A call that comes now waits for the result."),
    ({"outcome": "match", "at": 2000.0}, "Alpha is being asked again. Calls go on in the meantime."),
    ({"outcome": "differs", "at": 2000.0, "allowed": True}, "Alpha is being asked again. Calls go on in the meantime."),
    ({"outcome": "differs", "at": 2000.0}, "Alpha is being asked again. Its calls stay held back until it passes."),
])
def test_while_the_host_is_asked_it_says_what_a_call_does_meanwhile(studio, found, words):
    jobs, over = studio.app.state.studio.jobs, threading.Event()
    jobs.threaded = True
    try:
        job = jobs.start(KIND, SESSION, lambda job: over.wait(30))
        said = told(studio, **found)
        assert (said["state"], said["kind"], said["said"]) == ("verifying", "info", words)
    finally:
        over.set()
        jobs.threaded = False
    while job.busy:
        time.sleep(0.01)
    assert told(studio, **found)["state"] != "verifying"


def test_the_stamp_changes_with_what_is_new_and_not_with_each_call(studio):
    first = told(studio, outcome="match", report="one", at=2000.0, since=1)
    assert told(studio, outcome="match", report="one", at=2000.0, since=4)["stamp"] == first["stamp"], "a call that went through is no news"
    stamps = {first["stamp"], told(studio)["stamp"], told(studio, None)["stamp"],
              told(studio, outcome="match", report="two", at=3000.0)["stamp"],
              told(studio, outcome="differs", report="one", at=2000.0)["stamp"],
              told(studio, outcome="differs", report="one", at=2000.0, allowed=True)["stamp"],
              told(studio, Rule(MODEL, "beta", ("text-audit",), 5, True), outcome="match", report="one", at=2000.0)["stamp"]}
    assert len(stamps) == 7


def test_a_host_the_list_does_not_name_any_more_goes_by_its_tag(studio):
    assert told(studio, Rule(MODEL, "gone/eu", ("text-audit",), 5, True))["said"].startswith("gone/eu is asked before it is paid.")


def test_it_holds_no_key_and_nothing_of_a_call(studio):
    said = json.dumps(told(studio, outcome="unclear", at=2000.0, trouble="The key sk-or-v1-made-up-0123456789 was refused."))
    assert "made-up-0123456789" not in said


# the waits and the most that verifying may cost -----------------------------------------------
@pytest.fixture
def costly(studio):
    """The verifications of the last hour cost what the rule allows, so the gate starts no other one for now."""
    home = studio.app.state.gate.home
    home.set(SPENT, [{"at": time.time(), "model": MODEL, "tag": "alpha/us", "dollars": RULE.cap}])
    yield lambda **found: studio.app.state.gate.not_before(RULE, Standing(**found))
    home.set(SPENT, None)


def test_a_host_that_could_not_be_asked_is_told_with_the_time_it_is_asked_again(studio):
    found = {"outcome": "unclear", "at": time.time(), "trouble": "The router refused the key.", "troubles": 1}
    said = told(studio, **found)
    wait = studio.app.state.gate.not_before(RULE, Standing(**found))
    assert wait.startswith("The host is asked again with the first call after "), "the gate's own sentence, which a refused call gets too"
    assert (said["state"], said["kind"]) == ("held", "error")
    assert said["said"] == f"Alpha could not be verified, so its calls are held back. The router refused the key. {wait} Open {PAGE} to see why."


def test_a_host_that_passed_is_held_back_once_its_next_verification_may_not_start(studio, costly):
    found = {"outcome": "match", "report": report(studio, "match"), "at": 2000.0, "since": RULE.every}
    said, wait = told(studio, **found), costly(**found)
    assert "reaches the $1.00 you allow" in wait, "the gate's own sentence, which a refused call gets too"
    assert (said["state"], said["kind"]) == ("held", "error")
    assert said["said"] == f"Alpha could not be verified again, so its calls are held back. {wait} Open {PAGE} to see why."
    assert said["stamp"] != told(studio, **{**found, "since": 1})["stamp"], "which is news"
    assert told(studio, **{**found, "since": 1})["said"] == "Alpha passes. These answers look like My model X.", "no verification is due yet"
    through = told(studio, outcome="differs", at=2000.0, allowed=True, since=RULE.every)  # let through until a verification that may not start
    assert (through["state"], through["said"]) == ("held", f"Alpha did not pass, so its calls are held back. {wait} Open {PAGE} to see why.")
    assert told(studio, outcome="differs", at=2000.0, allowed=True, since=1)["state"] == "allowed"


@pytest.mark.parametrize("found, why", [
    ({"outcome": "match", "report": "gone", "at": 2000.0, "since": RULE.every}, "Alpha could not be verified again"),
    ({"outcome": "differs", "at": 2000.0, "allowed": True, "since": RULE.every}, "Alpha did not pass"),
    ({}, "Alpha could not be verified"),
    ({"outcome": "unclear", "at": 2000.0, "trouble": "The router refused the key.", "troubles": 2}, "Alpha could not be verified"),
])
def test_the_notice_and_the_refusal_of_a_call_say_the_same(studio, costly, found, why):
    said, wait = told(studio, **found), costly(**found)
    refused = studio.post("/v1/chat/completions", json={"model": MODEL, "messages": [{"role": "user", "content": "Hello"}]},
                          headers={"authorization": "Bearer sk-or-v1-made-up"})
    assert refused.status_code == 422, "the gate held the call back, so nobody was asked or paid"
    heard = refused.json()["error"]["message"]
    more = "".join(f" {one}" for one in (found.get("trouble"), wait) if one)
    assert wait and heard.startswith(f"{why}: this call was not sent and nothing was paid for it.{more} Open the Live calls page")
    assert said["state"] == "held" and said["said"] == f"{why}, so its calls are held back.{more} Open {PAGE} to see why."


def test_a_host_nobody_asked_yet_is_held_back_while_no_verification_may_start(studio, costly):
    said, wait = told(studio), costly()
    assert (said["state"], said["kind"]) == ("held", "error")
    assert said["said"] == f"Alpha could not be verified, so its calls are held back. {wait} Open {PAGE} to see why."


def test_somebody_who_chose_to_be_told_only_keeps_the_calls_while_no_verification_may_start(studio, costly):
    only_told = Rule(MODEL, "alpha/us", ("text-audit",), 5, False)
    said = told(studio, only_told, outcome="match", report="gone", at=2000.0, since=RULE.every)
    assert (said["state"], said["said"]) == ("passed", "Alpha passes.")
    assert told(studio, only_told)["said"] == "Alpha is asked with the first call. Calls go on in the meantime."


def test_a_host_that_did_not_pass_is_told_the_same_whatever_verifying_cost(studio, costly):
    said = told(studio, outcome="differs", report=report(studio, "differs"), at=2000.0, since=RULE.every)
    assert said["said"] == f"Alpha did not pass, so its calls are held back. Open {PAGE} to see why."



# the studio proves that it is the one that answers ------------------------------------------
@pytest.fixture
def person(tmp_path, monkeypatch):
    """A home of its own for OpenCode's config, so that each of these tests starts with an OpenCode that knows nothing."""
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return tmp_path / "person" / ".config" / "opencode" / "plugins" / "oiv"


def expected(secret: str, nonce: str = NONCE, port: int = 80) -> str:
    return hmac.new(bytes.fromhex(secret), f"{nonce}:{port}".encode(), hashlib.sha256).hexdigest()


def home_of(client) -> Home:
    return client.app.state.studio.library.home


def test_a_studio_that_connected_opencode_answers_a_nonce_with_its_proof(studio, person):
    opencode_config.connect(HERE, home_of(studio))
    secret = json.loads((person / "oiv.json").read_text())["secret"]
    try:
        answer = studio.get(f"/live/standing?nonce={NONCE}")
        assert answer.json()["proof"] == expected(secret) and answer.json()["oiv"] == 1
        assert secret not in answer.text and secret not in str(answer.headers), "the secret itself is never sent"
        assert studio.get(f"/live/standing?nonce={'6a' * 32}").json()["proof"] == expected(secret, "6a" * 32) != expected(secret)
    finally:
        opencode_config.put_back(home_of(studio), HERE)
    assert "proof" not in studio.get(f"/live/standing?nonce={NONCE}").json(), "disconnecting took the secret away"


def test_a_studio_that_never_connected_opencode_answers_without_a_proof(studio, person):
    said = studio.get(f"/live/standing?nonce={NONCE}").json()
    assert said["oiv"] == 1 and "proof" not in said


@pytest.mark.parametrize("nonce", ["", "5f" * 8, "zz" * 32, "5F" * 32, "5f" * 31 + "%3A8", "5f" * 80])
def test_what_is_no_nonce_gets_the_answer_without_a_proof(studio, person, nonce):
    opencode_config.connect(HERE, home_of(studio))
    try:
        answer = studio.get(f"/live/standing?nonce={nonce}" if nonce else "/live/standing")
        assert answer.status_code == 200 and answer.json()["oiv"] == 1 and "proof" not in answer.json()
    finally:
        opencode_config.put_back(home_of(studio), HERE)


def test_the_proof_holds_for_the_port_the_studio_listens_on_whatever_the_request_names(studio, person):
    opencode_config.connect(HERE, home_of(studio))
    secret = json.loads((person / "oiv.json").read_text())["secret"]
    try:
        answer = studio.get(f"/live/standing?nonce={NONCE}", headers={"host": "testserver:9999"}).json()
        assert answer["page"] == "http://testserver:9999/live", "the page is named as the program reached it"
        assert answer["proof"] == expected(secret, port=80) != expected(secret, port=9999), "and the proof is for the port it really listens on"
    finally:
        opencode_config.put_back(home_of(studio), HERE)


def test_a_studio_that_still_reads_its_files_proves_itself_all_the_same(tmp_path, person):
    root = build_audit_world(tmp_path / "world")
    reading = TestClient(create_app(root / "config.toml", background=None, allowed_hosts=["testserver"]))
    kept = Home(root / "data")
    opencode_config.connect(HERE, kept)
    said = reading.get(f"/live/standing?nonce={NONCE}").json()
    assert said["state"] == "starting" and said["proof"] == expected(kept.key("opencode-plugin"))


def test_a_press_of_the_button_makes_the_secret_on_both_sides_and_a_second_one_takes_it_away(studio, person):
    opencode_config.in_studio(lambda: home_of(studio))
    assert studio.post("/live/connect", follow_redirects=False).status_code == 303
    kept = json.loads((person / "oiv.json").read_text())
    assert kept["address"] == HERE and kept["secret"] == home_of(studio).key("opencode-plugin")
    assert studio.get(f"/live/standing?nonce={NONCE}").json()["proof"] == expected(kept["secret"])
    assert kept["secret"] not in studio.get("/live").text + json.dumps(home_of(studio).settings())
    assert studio.post("/live/disconnect", follow_redirects=False).status_code == 303
    assert not person.exists() and home_of(studio).key("opencode-plugin") is None


def test_a_studio_tells_the_code_that_connects_opencode_where_its_data_folder_is(tmp_path, person, monkeypatch):
    monkeypatch.setattr(opencode_config, "_studio", None)
    client = start(build_audit_world(tmp_path / "world"))
    opencode_config.connect(HERE)
    assert home_of(client).key("opencode-plugin") == json.loads((person / "oiv.json").read_text())["secret"]
