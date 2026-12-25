"""What a program on this machine hears about Guardrails, and how the studio proves that it is the one that answers.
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
from oiv.gate import KEPT, KIND, Guarded, Standing
from oiv.home import Home
from oiv.reports import FORMAT, Reports
from oiv.studio.app import create_app
from studio_kit import start

MODEL = "vendor/model-x"
PAGE = "http://testserver/live"
HERE = "http://127.0.0.1:80/v1"  # this studio as a press of its button names it, where the test client gives it no port of its own
NONCE = "5f" * 32
ALPHA = {"tag": "alpha/us", "provider_name": "Alpha", "pricing": {"prompt": "0.000002", "completion": "0.000006"}, "status": 0}


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    """A studio that knows one host of one model by its name. Each test says what is known about the model."""
    client = start(build_audit_world(tmp_path_factory.mktemp("standing")))
    home = client.app.state.studio.library.home
    home.write(hosts.path(home, MODEL), json.dumps({"model": MODEL, "read_at": 5000.0, "document": {"data": {"endpoints": [ALPHA]}}}))
    return client


def report(client, outcome: str) -> str:
    """A report as a verification of a host leaves it."""
    return Reports(client.app.state.studio.library.home).save({
        "format": FORMAT, "at": 1000.0, "kind": KIND, "outcome": outcome, "reference": [{"id": "r1", "label": "My model X"}],
        "mechanisms": [{"method": "text-audit", "outcome": outcome, "reference": "r1", "detail": {}}]})


def told(client, monkeypatch, on=True, last=MODEL, can=True, blocker="", **state) -> dict:
    """What the studio says once Guardrails stand like this, and a model with or without a verification came last."""
    gate = client.app.state.gate
    monkeypatch.setattr(gate, "choices", lambda model: ["a verification"] if can else [])
    monkeypatch.setattr(gate, "blocker", lambda model: blocker)
    gate.home.set("guardrails", {"on": on, "last": last})
    gate.home.set(KEPT, {MODEL: asdict(Guarded(MODEL, **state))} if state else None)
    answer = client.get("/live/standing")
    assert answer.status_code == 200 and answer.headers["content-type"] == "application/json"
    return answer.json()


def matched(client, at=None, **more) -> dict:
    return {"tag": "alpha/us", "hosts": {"alpha/us": Standing("match", report(client, "match"), time.time() if at is None else at, **more)}}


def test_a_studio_says_that_it_is_there_and_where_its_page_is(studio, monkeypatch):
    said = told(studio, monkeypatch, on=False)
    assert said == {"oiv": 1, "page": PAGE, "state": "off", "kind": "info", "stamp": "off",
                    "said": f"Guardrails are off, so every call goes on as it is. Open {PAGE} to turn them on."}


def test_a_studio_that_still_reads_its_files_says_so_and_does_not_fail(tmp_path):
    client = TestClient(create_app(build_audit_world(tmp_path / "world") / "config.toml", background=None, allowed_hosts=["testserver"]))
    assert client.get("/live/standing").json() == {"oiv": 1, "page": PAGE, "state": "starting", "kind": "info", "stamp": "starting",
                                                   "said": "The studio is still reading its files."}


def test_before_any_call_it_says_that_the_first_one_starts_a_verification(studio, monkeypatch):
    said = told(studio, monkeypatch, last="")
    assert (said["state"], said["said"]) == ("on", "Guardrails are on. The first call of a model starts its verification.")
    said = told(studio, monkeypatch)
    assert (said["state"], said["kind"]) == ("none", "info") and said["said"] == "The next call of model-x starts its verification and waits for the result."


def test_a_model_without_a_verification_is_named_and_its_calls_go_on(studio, monkeypatch):
    said = told(studio, monkeypatch, can=False)
    assert (said["state"], said["kind"]) == ("unverified", "warning")
    assert said["said"] == f"No verification exists for model-x yet, so its calls go on as they are. Open {PAGE} to build one."


def test_a_verification_that_exists_and_cannot_run_holds_the_calls(studio, monkeypatch):
    said = told(studio, monkeypatch, can=False, blocker="The reference holds no question to ask.")
    assert (said["state"], said["kind"]) == ("held", "error")
    assert said["said"] == f"The verification of model-x cannot run. The reference holds no question to ask. Its calls are held back. Open {PAGE} to see why."
    assert told(studio, monkeypatch, can=False, blocker="The reference holds no question to ask.", allowed=True)["state"] == "allowed"


def test_a_verified_host_is_told_with_its_model_and_the_words_of_its_report(studio, monkeypatch):
    said = told(studio, monkeypatch, **matched(studio))
    assert (said["state"], said["kind"]) == ("verified", "success")
    assert said["said"] == "model-x through Alpha is verified. These answers look like My model X."


def test_a_result_older_than_a_day_counts_no_more(studio, monkeypatch):
    assert told(studio, monkeypatch, **matched(studio, at=time.time() - 86400))["state"] == "none"


def test_a_model_whose_hosts_did_not_pass_is_held_and_the_page_is_named(studio, monkeypatch):
    said = told(studio, monkeypatch, hosts={"alpha/us": Standing("differs", "", time.time())}, held="No host of model-x passed.")
    assert (said["state"], said["kind"]) == ("held", "error")
    assert said["said"] == f"No host of model-x passed. Its calls are held back. Open {PAGE} to see why."


def test_calls_that_somebody_let_through_are_named_as_such(studio, monkeypatch):
    said = told(studio, monkeypatch, hosts={"alpha/us": Standing("differs", "", time.time())}, allowed=True)
    assert (said["state"], said["kind"], said["said"]) == ("allowed", "warning", "You let the calls of model-x through without a verification.")


def test_while_a_host_is_verified_it_says_which_and_that_a_call_waits(studio, monkeypatch):
    gate, ends, running = studio.app.state.gate, threading.Event(), []

    def work(job):
        job.tell("Verifying Alpha", host="Alpha")
        running.append(job)
        ends.wait(5)

    threading.Thread(target=gate.jobs.start, args=(KIND, MODEL, work), daemon=True).start()  # the studio of a test may run its jobs in the thread that starts them
    try:
        while not running:
            time.sleep(0.01)
        said = told(studio, monkeypatch)
        assert (said["state"], said["said"]) == ("verifying", "Verifying Alpha for model-x. A call that comes now waits for the result.")
    finally:
        ends.set()
        while running and running[0].busy:
            time.sleep(0.01)


def test_the_stamp_changes_with_what_is_new_and_not_with_each_call(studio, monkeypatch):
    found = matched(studio, at=2000.0 + time.time() - 2000.0)
    first = told(studio, monkeypatch, **found)
    later = {**found, "hosts": {"alpha/us": Standing(**{**asdict(found["hosts"]["alpha/us"]), "since": 4})}}
    assert told(studio, monkeypatch, **later)["stamp"] == first["stamp"], "a call that went through is no news"
    stamps = {first["stamp"], told(studio, monkeypatch)["stamp"], told(studio, monkeypatch, on=False)["stamp"], told(studio, monkeypatch, can=False)["stamp"],
              told(studio, monkeypatch, **matched(studio))["stamp"], told(studio, monkeypatch, held="No host of model-x passed.")["stamp"],
              told(studio, monkeypatch, allowed=True)["stamp"]}
    assert len(stamps) == 7


def test_it_holds_no_key_and_nothing_of_a_call(studio, monkeypatch):
    said = json.dumps(told(studio, monkeypatch, held="No host of model-x passed. The key sk-or-v1-made-up-0123456789 was refused."))
    assert "made-up-0123456789" not in said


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
    assert studio.post("/live/connect", follow_redirects=False).status_code == 303
    kept = json.loads((person / "oiv.json").read_text())
    assert kept["address"] == HERE and kept["secret"] == home_of(studio).key("opencode-plugin")
    assert studio.get(f"/live/standing?nonce={NONCE}").json()["proof"] == expected(kept["secret"])
    assert kept["secret"] not in studio.get("/live").text + json.dumps(home_of(studio).settings())
    assert studio.post("/live/disconnect", follow_redirects=False).status_code == 303
    assert not person.exists() and home_of(studio).key("opencode-plugin") is None
