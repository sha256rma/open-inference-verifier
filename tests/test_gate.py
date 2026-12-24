"""The gate between a program and the router. A host is paid only after it passed."""
import json
import shutil
import threading
import time

import pytest

from made_up_host import KEY, Host, Model, refusal, shown_of
from oiv import asking, building, gate, hosts, wire
from oiv.gate import CALLS, Gate, Reading, Refused, Rule
from oiv.questions import from_lists
from oiv.studio.jobs import Job, Jobs
from test_hosts import entry
from test_library import open_library, world  # noqa: F401  the made-up data folder

MODEL = "vendor/model-x"
HEADERS = {"authorization": f"Bearer {KEY}", "x-opencode-session-id": "ses_pie", "content-type": "application/json"}


def said(piece: dict) -> bytes:
    return b"data: " + json.dumps(piece).encode() + b"\n\n"


class Router(Model):
    """The router with one host behind it. A call of a program is streamed, and a question of the verifier is not."""

    def answer(self, number, asked):
        if asked.path != "/v1/chat/completions" or not asked.body.get("stream"):
            return super().answer(number, asked) if asked.path == "/v1/chat/completions" else {"data": [asked.path]}
        words = [said({"id": "gen-9", "provider": "Alpha", "model": MODEL, "choices": [{"delta": {"content": piece}}]}) for piece in ("A ripe ", "pear.")]
        last = said({"id": "gen-9", "choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 5, "cost": 0.0007}})
        return 200, {"Content-Type": "text/event-stream"}, b": OPENROUTER PROCESSING\n\n" + b"".join(words) + last + b"data: [DONE]\n\n"

    @property
    def calls(self):
        return [a.body for a in self.requests if a.path == "/v1/chat/completions" and a.body.get("stream")]

    @property
    def questions(self):
        return [a.body for a in self.requests if a.path == "/v1/chat/completions" and not a.body.get("stream")]


@pytest.fixture(scope="session")
def grown(tmp_path_factory):
    """A data folder with a mechanism built from the answers of a made-up model. It is made once, since that takes hundreds of answers."""
    root = tmp_path_factory.mktemp("grown")
    (root / "config.toml").write_text(f'[studio]\ncache = "{root}/cache"\ndata = "{root}/data"\n')
    library, _ = open_library(root)
    with Model() as trusted:
        order = building.Order("My model X", MODEL, ("text-audit",), "Alpha's own service", "trusted-host", building.Size(12, 12, (10, 4), (12, 12)),
                               building.ask.Host(trusted.url, MODEL, key=KEY), building.ask.Price(0, 0), from_lists(12, 12, seed=3))
        made = building.from_host(library, order, Job("build", "one"))
    library.set_mark(made.id, "text-audit", 6.0)  # far from chance, since these tests are about what follows from a result
    return root / "data", made


@pytest.fixture
def setting(world, grown, monkeypatch):
    """A gate over a library with that mechanism, and a function that puts a host behind the router."""
    library, _ = open_library(world)
    data, made = grown
    shutil.copytree(data, library.home.path, dirs_exist_ok=True)
    library.home.write(hosts.path(library.home, MODEL), json.dumps({"model": MODEL, "read_at": 5.0, "document": {"data": {"endpoints": [
        entry("alpha/us", "Alpha", prompt=2e-6, completion=6e-6), entry("beta", "Beta", prompt=2e-6, completion=6e-6)]}}}))
    monkeypatch.setattr(asking, "SIZE", asking.Size(texts=12, times=4))  # enough to tell these models apart, in few requests
    guard, opened = Gate(lambda: library, Jobs(threaded=True)), []

    def behind(**host):
        router = Router(**{"price": (1e-6, 3e-6), **host})  # it bills less than its list says, so a run never ends for want of money
        router.__enter__()
        opened.append(router)
        monkeypatch.setattr(gate, "ROUTER", router.url)
        monkeypatch.setattr(asking, "ROUTER", router.url)
        return router

    before = len(list(library.home.place("runs").glob("*")))
    behind.rounds = lambda: len(list(library.home.place("runs").glob("*"))) - before  # how many times the host was asked
    yield guard, Rule(MODEL, "alpha/us", (made.id,), every=3), behind
    for router in opened:
        router.__exit__()


def body(model=MODEL, **more) -> bytes:
    return json.dumps({"model": model, "messages": [{"role": "user", "content": "Which fruit goes in a pie?"}], "stream": True, **more}).encode()


def through(guard, sent=None, headers=HEADERS):
    """One call the way the studio sends it through."""
    call = guard.admit(CALLS, sent or body(), headers)
    answer = guard.open(call, "POST", "", headers)
    reading, got = Reading("event-stream" in answer.headers.get("content-type", "")), b""
    for piece in answer.chunks():
        reading.add(piece)
        got += piece
    guard.ended(call, answer.status, reading, True, KEY)
    return got


def settled(guard):
    for _ in range(400):
        if guard.verifying is None:
            return guard.standing
        time.sleep(0.02)
    raise AssertionError("the verification did not end")


# letting through and holding back ----------------------------------------------------------
def test_a_good_host_is_verified_before_the_first_call_and_then_paid(setting):
    guard, rule, behind = setting
    router = behind(taste=1)
    guard.turn_on(rule)
    got = through(guard)
    assert b"A ripe " in got and got.endswith(b"data: [DONE]\n\n") and got.startswith(b": OPENROUTER PROCESSING")
    assert router.questions and behind.rounds() == 1 and len(router.calls) == 1 and guard.standing.outcome == "match"
    assert router.requests[0].body.get("stream") is None, "the questions came before the call"
    (receipt,) = guard.receipts()
    assert (receipt["state"], receipt["dollars"], receipt["tokens_in"], receipt["tokens_out"]) == ("paid", 0.0007, 40, 5)
    assert (receipt["session"], receipt["host"], receipt["answered_by"], receipt["generation"]) == ("ses_pie", "Alpha", "Alpha", "gen-9")
    assert receipt["report"] == guard.standing.report and guard.standing.since == 1


def test_a_host_that_runs_another_model_gets_no_call_and_no_money(setting):
    guard, rule, behind = setting
    router = behind(taste=2)
    guard.turn_on(rule)
    with pytest.raises(Refused, match="Alpha did not pass: this call was not sent and nothing was paid"):
        through(guard)
    assert not router.calls and guard.standing.outcome == "differs"
    with pytest.raises(Refused):
        through(guard)
    assert not router.calls and behind.rounds() == 1, "it is not asked again for every call"
    assert [r["state"] for r in guard.receipts()] == ["held", "held"] and all(r["dollars"] == 0 for r in guard.receipts())


def test_the_call_goes_to_the_one_host_that_was_verified(setting):
    guard, rule, behind = setting
    router = behind(taste=1)
    guard.turn_on(rule)
    through(guard, body(provider={"order": ["beta"], "sort": "price"}, temperature=0.3))
    (sent,) = router.calls
    assert sent["provider"] == {"order": ["beta"], "sort": "price", "only": ["alpha/us"], "allow_fallbacks": False}
    assert sent["temperature"] == 0.3 and sent["messages"][0]["content"] == "Which fruit goes in a pie?" and sent["usage"] == {"include": True}
    assert all(q["provider"] == {"only": ["alpha/us"], "allow_fallbacks": False} for q in router.questions)
    assert all("goes in a pie" not in json.dumps(q) for q in router.questions), "nothing of the session is in the questions"


def test_it_is_verified_again_after_every_few_calls_and_held_once_it_changes(setting):
    guard, rule, behind = setting
    router = behind(taste=1)
    guard.turn_on(rule)
    for _ in range(2):
        through(guard)
    assert guard.standing.since == 2 and behind.rounds() == 1
    router.taste = 2  # the host starts to serve another model
    through(guard)
    assert settled(guard).outcome == "differs" and behind.rounds() == 2
    with pytest.raises(Refused):
        through(guard)
    assert len(router.calls) == 3 and [r["state"] for r in guard.receipts()] == ["held", "paid", "paid", "paid"]


def test_other_models_and_other_requests_are_passed_on_untouched(setting):
    guard, rule, behind = setting
    router = behind(taste=2)
    guard.turn_on(rule)
    sent = body("other/model", tools=[])
    through(guard, sent)
    assert router.requests[0].raw == sent and not router.questions
    assert guard.receipts()[0]["state"] == "passed" and guard.receipts()[0]["model"] == "other/model"
    call = guard.admit("/models/user", b"", HEADERS)
    assert b"/v1/models/user?output_modalities=all" in b"".join(guard.open(call, "GET", "output_modalities=all", HEADERS).chunks())
    assert len(guard.receipts()) == 1, "only calls leave a receipt"


def test_nothing_is_guarded_while_it_is_off(setting):
    guard, rule, behind = setting
    router = behind(taste=2)
    through(guard)
    guard.turn_on(rule)
    guard.turn_off()
    through(guard)
    assert not router.questions and "provider" not in router.calls[0] and guard.rule is None


def test_somebody_can_let_a_host_through_until_the_next_verification(setting):
    guard, rule, behind = setting
    router = behind(taste=2)
    guard.turn_on(rule)
    with pytest.raises(Refused):
        through(guard)
    guard.allow()
    for _ in range(3):
        through(guard)
    assert settled(guard).outcome == "differs" and not guard.standing.allowed
    with pytest.raises(Refused):
        through(guard)
    assert len(router.calls) == 3


def test_only_watching_lets_every_call_through(setting):
    guard, rule, behind = setting
    router = behind(taste=2)
    guard.turn_on(gate.replace(rule, hold=False))
    through(guard)
    assert settled(guard).outcome == "differs"
    through(guard)
    assert len(router.calls) == 2


def test_another_host_starts_without_a_verdict(setting):
    guard, rule, behind = setting
    behind(taste=2)
    guard.turn_on(rule)
    with pytest.raises(Refused):
        through(guard)
    guard.turn_on(gate.replace(rule, every=9))
    assert guard.standing.outcome == "differs", "the same host with another pace is no other host"
    guard.turn_on(gate.replace(rule, tag="beta"))
    assert guard.standing.outcome == ""


# trouble ----------------------------------------------------------------------------------
def test_a_host_that_cannot_be_verified_is_not_paid(setting):
    guard, rule, behind = setting
    router = behind(taste=1)
    router.bend = lambda number, asked: refusal(402, "Insufficient credits")
    guard.turn_on(rule)
    with pytest.raises(Refused, match="could not be verified: this call was not sent.*credit"):
        through(guard)
    assert guard.standing.outcome == "unclear" and guard.standing.trouble and not router.calls


def test_calls_that_come_together_wait_for_one_verification(setting):
    guard, rule, behind = setting
    router = behind(taste=1, wait=0.01)
    guard.turn_on(rule)
    calls = [threading.Thread(target=through, args=(guard,)) for _ in range(3)]
    for call in calls:
        call.start()
    for call in calls:
        call.join(20)
    assert len(router.calls) == 3 and behind.rounds() == 1


def test_an_answer_of_the_router_that_is_a_refusal_is_no_payment(setting):
    guard, rule, behind = setting
    router = behind(taste=1)
    guard.turn_on(rule)
    through(guard)
    real = router.answer
    router.answer = lambda number, asked: refusal(502, "Provider returned error")
    got = through(guard)
    router.answer = real
    assert b"Provider returned error" in got
    assert guard.receipts()[0]["state"] == "failed" and "dollars" not in guard.receipts()[0] and guard.standing.since == 1


def test_a_router_that_is_not_there_is_told(setting, monkeypatch):
    guard, rule, behind = setting
    behind(taste=1)
    guard.turn_on(rule)
    through(guard)
    monkeypatch.setattr(gate, "ROUTER", "http://127.0.0.1:9/v1")
    with pytest.raises(wire.WireError):
        through(guard)
    assert guard.receipts()[0]["state"] == "failed"


def test_an_error_inside_a_stream_is_seen(setting):
    reading = Reading(True)
    for piece in (b'data: {"id": "gen-1", "provi', b'der": "Alpha"}\n\ndata: {"error": {"code": 502, "message": "The host stopped"}}\n', b"\ndata: [DO"):
        reading.add(piece)
    reading.end()
    assert reading.trouble == "The host stopped" and reading.receipt()["answered_by"] == "Alpha"


def test_an_answer_that_is_no_stream_is_read_at_its_end(setting):
    reading = Reading(False)
    whole = json.dumps({"id": "gen-1", "usage": {"prompt_tokens": 3, "completion_tokens": 4, "cost": 0.5}}).encode()
    reading.add(whole[:20])
    reading.add(whole[20:])
    reading.end()
    assert reading.receipt()["dollars"] == 0.5 and reading.receipt()["tokens_in"] == 3
    odd = Reading(False)
    odd.add(b"\xff\x00 no json")
    odd.end()
    assert odd.receipt()["dollars"] is None


def test_neither_the_key_nor_a_word_of_a_session_is_kept(setting):
    guard, rule, behind = setting
    behind(taste=1)
    guard.turn_on(rule)
    through(guard)
    for path in guard.home.path.rglob("*"):
        if path.is_file():
            text = path.read_text(errors="replace")
            assert not shown_of(KEY, text) and "goes in a pie" not in text and "A ripe " not in text
    receipts = next(iter(guard.home.place("receipts").glob("*.jsonl")))
    assert receipts.stat().st_mode & 0o077 == 0


def test_a_call_that_is_no_json_is_passed_on(setting):
    guard, rule, behind = setting
    guard.turn_on(rule)
    call = guard.admit(CALLS, b"not json", HEADERS)
    assert not call.guarded and call.body == b"not json"
    assert isinstance(Host, type)


def test_a_host_that_could_not_be_asked_is_asked_again_with_the_next_call(setting):
    guard, rule, behind = setting
    router = behind(taste=1)
    router.bend = lambda number, asked: refusal(402, "Insufficient credits")
    guard.turn_on(rule)
    with pytest.raises(Refused):
        through(guard)
    router.bend = lambda number, asked: None  # the credits are there again
    through(guard)
    assert guard.standing.outcome == "match" and len(router.calls) == 1


def test_a_program_that_hangs_up_after_the_last_line_had_a_whole_answer(setting):
    """OpenCode closes the line as soon as it reads the end, which is a moment before the router does."""
    guard, rule, behind = setting
    behind(taste=1)
    guard.turn_on(rule)
    for last, state in ((b"data: [DONE]\n\n", "paid"), (b"", "stopped")):
        call, reading = guard.admit(CALLS, body(), HEADERS), Reading(True)
        reading.add(said({"id": "gen-1", "usage": {"cost": 0.5}}) + last)
        guard.ended(call, 200, reading, False, KEY)
        assert guard.receipts()[0]["state"] == state
