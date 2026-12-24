"""What a program on this machine is told about the guarded host. The plugin for OpenCode asks this before each call."""
import json
import threading
import time
from dataclasses import asdict

import pytest
from fastapi.testclient import TestClient

from conftest import build_audit_world
from oiv import hosts
from oiv.gate import KIND, SESSION, Rule, Standing
from oiv.reports import FORMAT, Reports
from oiv.studio.app import create_app
from studio_kit import start

MODEL = "vendor/model-x"
RULE = Rule(MODEL, "alpha/us", ("text-audit",), 5, True)
PAGE = "http://testserver/live"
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
    studio.app.state.gate.key = "sk-or-v1-made-up-0123456789"
    said = json.dumps(told(studio, outcome="unclear", at=2000.0, trouble="The key sk-or-v1-made-up-0123456789 was refused."))
    assert "made-up-0123456789" not in said

