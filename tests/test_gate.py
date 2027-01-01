"""The gate between a program and the router. With Guardrails on, a call goes to the cheapest host that passed a verification."""
import json
import math
import random
import shutil
import threading
import time
from dataclasses import replace

import pytest

from helpers import Source
from made_up_host import KEY, Host, refusal, shown_of
from oiv import ask, asking, gate, hosts, prices, wire
from oiv.gate import CALLS, DAY, HOUR, NAMELESS, TRIES, UNREAD, Gate, Reading, Refused
from oiv.prices import Listing
from oiv.reports import Reports
from oiv.studio.jobs import Jobs
from test_asking import NAMED, Wide, wide_folder
from test_hosts import entry
from test_library import open_library, world  # noqa: F401  the made-up data folder

MODEL = "vendor/model-x"
REFERENCE = "my-model-x"
HEADERS = {"authorization": f"Bearer {KEY}", "x-opencode-session-id": "ses_pie", "content-type": "application/json"}
NAMES = {"alpha/us": "Alpha", "beta": "Beta", "gamma": "Gamma", "delta": "Delta"}
TAIL = "OIV held this call back, so you paid nothing for it. Open Guardrails in Open Inference Verifier, then write continue here."
TOOLS = [{"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}]


def offer(tag: str, name: str, prompt: float, completion: float | None = None, tools: bool = True, up: bool = True) -> dict:
    """One host as the router lists it. The prices are dollars for one token."""
    listed = entry(tag, name, prompt=prompt, completion=3 * prompt if completion is None else completion)
    return {**listed, "supported_parameters": [*listed["supported_parameters"], *(["tools"] if tools else [])], "status": 0 if up else -5}


RAISE = "You can raise the limit in Guardrails."
LADDER = [offer("alpha/us", "Alpha", 2e-6), offer("beta", "Beta", 3e-6), offer("gamma", "Gamma", 4e-6), offer("delta", "Delta", 5e-6)]  # cheapest first


def said(piece: dict) -> bytes:
    return b"data: " + json.dumps(piece).encode() + b"\n\n"


def only(asked) -> str:
    """The tag of the host a request is pinned to, or nothing."""
    pinned = asked.get("provider") if isinstance(asked.get("provider"), dict) else {}
    return (pinned.get("only") or [""])[0]


class Clock:
    """The time of day as a gate reads it. It stands still until a test moves it."""

    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def minute(at: float) -> str:
    """A moment as a refusal names it, which is the first whole minute after it."""
    return time.strftime("%H:%M", time.localtime(math.ceil(at / 60) * 60))


class Router(Wide):
    """The router with a few hosts behind it. Each host runs the model that `tastes` names for its tag, or the one `taste` names.

    A call of a program is streamed, and a question of the verifier is not. `listed` is what the router's public list of
    hosts says, as entries or as a whole answer.
    """

    def __init__(self, tastes=None, listed=None, **more):
        super().__init__(**more)
        self.tastes, self.listed = dict(tastes or {}), listed

    def answer(self, number, asked):
        if asked.path == f"/v1/models/{MODEL}/endpoints":
            return {"data": {"endpoints": self.listed}} if isinstance(self.listed, list) else self.listed
        if asked.path != "/v1/chat/completions" or not asked.body.get("stream"):
            return super().answer(number, asked) if asked.path == "/v1/chat/completions" else {"data": [asked.path]}
        host = NAMES.get(only(asked.body), "Alpha")
        words = [said({"id": "gen-9", "provider": host, "model": MODEL, "choices": [{"delta": {"content": piece}}]}) for piece in ("A ripe ", "pear.")]
        last = said({"id": "gen-9", "choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 5, "cost": 0.0007}})
        return 200, {"Content-Type": "text/event-stream"}, b": OPENROUTER PROCESSING\n\n" + b"".join(words) + last + b"data: [DONE]\n\n"

    def good(self, number, asked, **more):
        tag = only(asked.body)
        taste = self.tastes.get(tag, self.taste)
        question = NAMED[asked.body["messages"][-1]["content"]]
        with self.lock:
            self.times[tag, question] += 1
            draw = random.Random(f"{taste} {question} {self.times[tag, question]}")  # the same answers in every run, whichever request comes first
        options, shares = Source(taste).liked(question)
        return Host.good(self, number, asked, text=draw.choices(options, shares)[0], **more)

    @property
    def calls(self):
        return [a.body for a in self.requests if a.path == "/v1/chat/completions" and a.body.get("stream")]

    @property
    def questions(self):
        return [a.body for a in self.requests if a.path == "/v1/chat/completions" and not a.body.get("stream")]

    @property
    def lists(self):
        """The times the public list of hosts was read."""
        return [a for a in self.requests if a.path.endswith("/endpoints")]

    def asked(self, tag: str) -> list:
        """The questions that went to one host."""
        return [q for q in self.questions if only(q) == tag]


@pytest.fixture(scope="session")
def grown(tmp_path_factory):
    """A data folder with a mechanism of its own over a reference of the wider made-up world. It is made once, since that takes a moment."""
    root = tmp_path_factory.mktemp("grown")
    (root / "config.toml").write_text(f'[studio]\ncache = "{root}/cache"\ndata = "{root}/data"\n')
    library, _ = open_library(root)
    wide_folder(library.home.place("references", REFERENCE), model=MODEL, label="Alpha's own service", kind="trusted-host")
    return root / "data", library.add("My model X", ["text-audit"], REFERENCE)


def lists(guard, *entries, age: float = 0.0) -> None:
    """Keeps the router's list of hosts for the model, as it was read so many seconds ago."""
    guard.home.write(hosts.path(guard.home, MODEL), json.dumps({"model": MODEL, "read_at": guard.clock() - age, "document": {"data": {"endpoints": list(entries)}}}))


@pytest.fixture
def setting(world, grown, monkeypatch):
    """A gate with Guardrails on, over a library with that mechanism and a list of two hosts, and a function that puts hosts behind the router."""
    library, _ = open_library(world)
    data, _ = grown
    shutil.copytree(data, library.home.path, dirs_exist_ok=True)
    monkeypatch.setattr(asking, "SIZE", asking.Size(answers=400))  # more than the usual plan holds, so that a host that runs the model never runs out of answers before the line
    monkeypatch.setattr(asking, "STEP", 0.002)  # a host on this machine answers at once, so the answers are read as often
    monkeypatch.setattr(ask, "WAITS", (0.01, 0.01, 0.01, 0.01))
    guard, opened = Gate(lambda: library, Jobs(threaded=True), clock=Clock()), []
    lists(guard, *LADDER[:2])
    guard.turn_on()

    def behind(**host):
        kept = hosts.path(guard.home, MODEL)
        there = json.loads(kept.read_text())["document"]["data"]["endpoints"] if kept.is_file() else []
        router = Router(**{"price": (1e-6, 3e-6), "listed": there, **host})  # it bills less than its list says, so a run never ends for want of money
        router.__enter__()
        opened.append(router)
        for module in (gate, asking, prices):
            monkeypatch.setattr(module, "ROUTER", router.url)
        return router

    before = len(list(library.home.place("runs").glob("*")))
    behind.rounds = lambda: len(list(library.home.place("runs").glob("*"))) - before  # how many times a host was asked
    yield guard, behind
    for router in opened:
        router.__exit__()


def body(model=MODEL, **more) -> bytes:
    return json.dumps({"model": model, "messages": [{"role": "user", "content": "Which fruit goes in a pie?"}], "stream": True, **more}).encode()


def through(guard, sent=None, headers=HEADERS, key=KEY):
    """One call the way the studio sends it through."""
    call = guard.admit(CALLS, sent or body(), headers)
    answer = guard.open(call, "POST", "", headers)
    reading, got = Reading("event-stream" in answer.headers.get("content-type", "")), b""
    for piece in answer.chunks():
        reading.add(piece)
        got += piece
    guard.ended(call, answer.status, reading, True, key)
    return got


def refused(guard, *given, **more) -> str:
    """The words a program gets for a call that is not sent."""
    with pytest.raises(Refused) as held:
        through(guard, *given, **more)
    return str(held.value)


def settled(guard, model=MODEL):
    """What is kept about a model once no verification of it goes on."""
    for _ in range(1500):
        if guard.verifying(model) is None:
            return guard.of(model)
        time.sleep(0.02)
    raise AssertionError("the verification did not end")


def pins(router) -> list[str]:
    """The host each call of a program went to, by its tag. A call that was not pinned gives nothing."""
    return [only(sent) for sent in router.calls]


def no_credit(number, asked):
    return refusal(402, "Insufficient credits")


def cost(guard) -> float:
    """What the verifications so far were counted as."""
    return sum(one["dollars"] for one in guard.home.settings().get("live-paid", []))


def shown(guard):
    """The most that one verification of the cheapest host asks and costs."""
    library = guard._library()
    return asking.dearest(library, library.info(REFERENCE), guard.ladder(MODEL)[0], MODEL, ("text-audit",))


# the ladder -------------------------------------------------------------------------------
def test_the_ladder_goes_by_the_blended_price_and_then_by_the_tag():
    listed = [Listing("d", "D", 1e-6, 9e-6), Listing("c", "C", 2e-6, 2e-6), Listing("b", "B", 2e-6, 2e-6), Listing("a", "A", 3e-6, 1e-6)]
    assert [gate.blended(one) for one in listed] == pytest.approx([3e-6, 2e-6, 2e-6, 2.5e-6]), "three parts of prompt and one part of response"
    assert [one.tag for one in gate.ladder(listed)] == ["b", "c", "a", "d"]


def test_a_host_that_is_down_stands_on_no_ladder():
    listed = [Listing("a", "A", 1e-6, 1e-6, up=False), Listing("b", "B", 2e-6, 2e-6)]
    assert [one.tag for one in gate.ladder(listed)] == ["b"]


def test_a_call_with_tools_leaves_out_the_hosts_that_take_none():
    listed = [Listing("a", "A", 1e-6, 1e-6), Listing("b", "B", 2e-6, 2e-6, tools=True)]
    assert [one.tag for one in gate.ladder(listed)] == ["a", "b"] and [one.tag for one in gate.ladder(listed, tools=True)] == ["b"]


# the one rule -----------------------------------------------------------------------------
def test_the_cheapest_host_is_verified_before_the_first_call_and_then_gets_it(setting):
    guard, behind = setting
    router = behind()
    got = through(guard)
    assert b"A ripe " in got and got.endswith(b"data: [DONE]\n\n") and got.startswith(b": OPENROUTER PROCESSING")
    assert router.questions and behind.rounds() == 1 and router.requests[0].body.get("stream") is None, "the prompts came before the call"
    assert all(only(question) == "alpha/us" for question in router.questions) and pins(router) == ["alpha/us"]
    (receipt,) = guard.receipts()
    assert (receipt["state"], receipt["dollars"], receipt["tokens_in"], receipt["tokens_out"]) == ("paid", 0.0007, 40, 5)
    assert (receipt["session"], receipt["host"], receipt["tag"], receipt["answered_by"], receipt["generation"]) == ("ses_pie", "Alpha", "alpha/us", "Alpha", "gen-9")
    state = guard.of(MODEL)
    assert state.tag == "alpha/us" and (state.hosts["alpha/us"].outcome, state.hosts["alpha/us"].since) == ("match", 1)
    assert receipt["report"] == state.hosts["alpha/us"].report and list(state.hosts) == ["alpha/us"], "the dearer host was never asked"


def test_a_host_that_differs_gets_no_call_and_the_next_one_up_is_verified(setting):
    guard, behind = setting
    router = behind(tastes={"alpha/us": 2})
    through(guard)
    state = guard.of(MODEL)
    assert (state.hosts["alpha/us"].outcome, state.hosts["beta"].outcome, state.tag) == ("differs", "match", "beta")
    assert pins(router) == ["beta"] and behind.rounds() == 2
    through(guard)
    assert pins(router) == ["beta", "beta"] and behind.rounds() == 2 and guard.receipts()[0]["host"] == "Beta", "the host that passed keeps the calls"


def test_a_host_that_could_not_be_verified_is_passed_by_as_well(setting):
    guard, behind = setting
    router = behind()
    router.bend = lambda number, asked: no_credit(number, asked) if only(asked.body) == "alpha/us" else None
    through(guard)
    state = guard.of(MODEL)
    assert state.hosts["alpha/us"].outcome == "unclear" and "credit" in state.hosts["alpha/us"].trouble and state.tag == "beta" and pins(router) == ["beta"]


def test_one_call_has_three_hosts_tried_at_most_and_the_next_call_goes_on_from_there(setting):
    guard, behind = setting
    lists(guard, *LADDER)
    router = behind(tastes={"alpha/us": 2, "beta": 2, "gamma": 2})
    assert refused(guard) == f"OIV tried 3 hosts of model-x, and none passed. The next call tries the next host. {TAIL}"
    assert behind.rounds() == 3 == TRIES and not router.calls and not router.asked("delta") and guard.of(MODEL).tag == ""
    through(guard)
    assert behind.rounds() == 4 and guard.of(MODEL).tag == "delta" and pins(router) == ["delta"]


def test_a_call_is_refused_before_it_is_sent_when_no_host_passed(setting):
    guard, behind = setting
    router = behind(taste=2)
    assert refused(guard) == f"No host of model-x passed. {TAIL}"
    assert not router.calls and behind.rounds() == 2
    assert refused(guard) == f"No host of model-x passed. {TAIL}" and behind.rounds() == 2, "no host is asked again with every call"
    assert [r["state"] for r in guard.receipts()] == ["held", "held"] and all(r["dollars"] == 0 for r in guard.receipts())
    assert guard.of(MODEL).held == "No host of model-x passed."


def test_a_host_that_differed_is_passed_by_for_a_day(setting):
    guard, behind = setting
    router = behind(taste=2)
    refused(guard)
    router.taste = 1  # both hosts serve the right model from now on
    guard.clock.now += DAY - 1
    refused(guard)
    assert behind.rounds() == 2
    guard.clock.now += 1
    through(guard)
    assert behind.rounds() == 3 and guard.of(MODEL).tag == "alpha/us" and guard.of(MODEL).held == ""


def test_a_host_that_could_not_be_verified_waits_and_the_wait_grows_each_time(setting):
    guard, behind = setting
    lists(guard, LADDER[0])
    router = behind()
    router.bend = no_credit
    for tries, wait in enumerate((60, 120, 240, 480, 480), 1):  # one, two, four and eight minutes, and no longer than that
        assert refused(guard).startswith("No host of model-x passed. ")
        assert behind.rounds() == tries == guard.of(MODEL).hosts["alpha/us"].troubles
        guard.clock.now += wait - 1
        assert f" The next verification starts after {minute(guard.clock.now + 1)}. {TAIL}" in refused(guard)
        assert behind.rounds() == tries, "a call that comes in between asks nobody"
        guard.clock.now += 1
    router.bend = lambda number, asked: None  # the credits are there again
    through(guard)
    standing = guard.of(MODEL).hosts["alpha/us"]
    assert (standing.outcome, standing.troubles) == ("match", 0) and len(router.calls) == 1, "the next trouble starts with the short wait again"


def test_the_refusal_says_why_the_last_host_could_not_be_verified(setting):
    guard, behind = setting
    router = behind()
    router.bend = no_credit
    told = refused(guard)
    trouble = guard.of(MODEL).hosts["beta"].trouble
    assert "credit" in trouble and told == f"No host of model-x passed. {trouble} The next verification starts after {minute(guard.clock.now + 60)}. {TAIL}"
    assert not router.calls and guard.receipts()[0]["why"] == guard.of(MODEL).held


def test_a_host_that_nothing_can_be_told_about_is_passed_by_like_one_that_could_not_be_asked(setting, monkeypatch):
    guard, behind = setting
    lists(guard, LADDER[0])
    router = behind()
    monkeypatch.setattr(asking, "SIZE", asking.Size(answers=2, questions=2))  # two answers can reach neither line
    refused(guard)
    standing = guard.of(MODEL).hosts["alpha/us"]
    assert standing.outcome == "unclear" and standing.report and not standing.trouble and standing.troubles == 1 and len(router.questions) == 2
    refused(guard)
    assert behind.rounds() == 1 and not router.calls, "it is not asked again with every call"
    guard.clock.now += 60
    refused(guard)
    assert behind.rounds() == 2 and guard.of(MODEL).hosts["alpha/us"].troubles == 2


# verifying again ----------------------------------------------------------------------------
def test_a_host_is_verified_again_after_the_chosen_number_of_calls(setting):
    guard, behind = setting
    behind()
    guard.choose(every=3)
    for _ in range(2):
        through(guard)
    assert guard.of(MODEL).hosts["alpha/us"].since == 2 and behind.rounds() == 1
    through(guard)
    assert settled(guard).hosts["alpha/us"].since == 0 and behind.rounds() == 2, "the third call made the next verification due"


def test_a_call_waits_for_the_verification_that_is_due_and_goes_to_the_host_that_passes_it(setting):
    guard, behind = setting
    router = behind()
    guard.choose(every=3)
    for _ in range(3):
        through(guard, key="")  # no key is there at the end of these calls, so the next verification starts with the call that needs it
    assert behind.rounds() == 1
    router.tastes["alpha/us"] = 2  # the host starts to serve another model
    through(guard)
    state = guard.of(MODEL)
    assert behind.rounds() == 3 and (state.hosts["alpha/us"].outcome, state.tag) == ("differs", "beta")
    assert pins(router) == ["alpha/us"] * 3 + ["beta"], "the host that changed got no fourth call"


def test_a_result_older_than_a_day_counts_no_more(setting):
    guard, behind = setting
    behind()
    through(guard)
    guard.clock.now += DAY - 1
    through(guard)
    assert behind.rounds() == 1
    guard.clock.now += 1
    through(guard)
    assert behind.rounds() == 2 and guard.of(MODEL).hosts["alpha/us"].since == 1


def test_a_cheaper_host_that_appears_later_gets_its_turn_at_the_next_verification(setting):
    guard, behind = setting
    lists(guard, LADDER[1], LADDER[2])
    router = behind()
    guard.choose(every=3)
    through(guard)
    assert guard.of(MODEL).tag == "beta"
    router.listed = LADDER  # the router lists a cheaper host from now on
    guard.clock.now += HOUR + 1
    through(guard)
    assert not router.lists and pins(router) == ["beta", "beta"], "a call that needs no verification reads no list"
    through(guard)
    assert settled(guard).tag == "alpha/us" and len(router.lists) == 1 and behind.rounds() == 2
    through(guard)
    assert pins(router)[-1] == "alpha/us" and guard.of(MODEL).hosts["beta"].outcome == "match", "what the dearer host showed is kept"


def test_a_host_that_went_down_loses_the_calls(setting):
    guard, behind = setting
    router = behind()
    through(guard)
    lists(guard, offer("alpha/us", "Alpha", 2e-6, up=False), LADDER[1])
    through(guard)
    assert guard.of(MODEL).tag == "beta" and pins(router) == ["alpha/us", "beta"] and behind.rounds() == 2


# the router's list of hosts -------------------------------------------------------------------
def test_the_list_of_hosts_is_read_again_only_for_a_verification_and_only_after_an_hour(setting):
    guard, behind = setting
    router = behind()
    through(guard)
    guard.clock.now += HOUR
    guard.verify(MODEL, KEY, by_hand=True)
    assert settled(guard).tag == "alpha/us" and not router.lists, "a list that was read an hour ago is new enough"
    guard.clock.now += 1
    through(guard)
    assert guard.ladder(MODEL) and not router.lists, "a call that goes to the host in use starts no verification"
    guard.verify(MODEL, KEY, by_hand=True)
    assert settled(guard).tag == "alpha/us" and len(router.lists) == 1 and hosts.kept(guard.home, MODEL).read_at == guard.clock.now
    assert router.lists[0].header("authorization") is None and router.lists[0].raw == b"", "the request names the model and nothing else"


@pytest.mark.parametrize("answer", [refusal(503, "Busy"), {"data": {"endpoints": []}}, refusal(404, "No such model")])
def test_a_list_that_cannot_be_read_again_leaves_the_kept_one_in_use(setting, answer):
    guard, behind = setting
    router = behind(listed=answer)
    guard.clock.now += HOUR + 1
    through(guard)
    assert len(router.lists) == 1 and guard.of(MODEL).tag == "alpha/us" and pins(router) == ["alpha/us"]


def test_the_first_verification_reads_the_list_when_none_is_kept(setting):
    guard, behind = setting
    router = behind()
    hosts.path(guard.home, MODEL).unlink()
    through(guard)
    assert len(router.lists) == 1 and guard.of(MODEL).tag == "alpha/us" and [one.tag for one in guard.ladder(MODEL)] == ["alpha/us", "beta"]


def test_without_any_list_of_hosts_a_call_is_refused_and_says_why(setting):
    guard, behind = setting
    router = behind(listed=refusal(503, "Busy"))
    hosts.path(guard.home, MODEL).unlink()
    told = refused(guard)
    assert told.startswith("OIV could not get the list of hosts for model-x. ") and told.endswith(f" {TAIL}") and not router.questions and not router.calls


# calls with tools -----------------------------------------------------------------------------
def test_a_call_with_tools_goes_to_a_host_that_takes_them(setting):
    guard, behind = setting
    lists(guard, offer("alpha/us", "Alpha", 2e-6, tools=False), LADDER[1])
    router = behind()
    through(guard, body(tools=TOOLS))
    assert guard.of(MODEL).tag == "beta" and not router.asked("alpha/us") and behind.rounds() == 1
    through(guard)
    assert pins(router) == ["beta", "beta"] and behind.rounds() == 1, "a call without tools stays with the host in use"


def test_a_host_that_takes_no_tools_loses_the_calls_once_a_call_brings_some(setting):
    guard, behind = setting
    lists(guard, offer("alpha/us", "Alpha", 2e-6, tools=False), LADDER[1])
    router = behind()
    through(guard)
    assert guard.of(MODEL).tag == "alpha/us"
    through(guard, body(tools=TOOLS))
    through(guard)
    assert pins(router) == ["alpha/us", "beta", "beta"] and behind.rounds() == 2, "the calls of this model carry tools from now on"


# what verifying may cost ----------------------------------------------------------------------
def test_once_verifying_cost_the_limit_of_the_hour_a_model_without_a_verified_host_gets_no_call(setting):
    guard, behind = setting
    router = behind()
    guard.paid(MODEL, "alpha/us", 1.25)
    limit = f"Verifying cost up to $1.25 in the past hour. That reaches your limit of $1.00. The next verification starts after {minute(guard.clock.now + HOUR)}."
    assert guard.limit() == limit and refused(guard) == f"OIV has no verified host for model-x. {limit} {RAISE} {TAIL}"
    assert not router.requests and guard.receipts()[0]["state"] == "held"
    guard.clock.now += HOUR - 1
    refused(guard)
    guard.clock.now += 1
    through(guard)
    assert behind.rounds() == 1 and pins(router) == ["alpha/us"]


def test_a_host_in_use_keeps_its_calls_until_a_verification_is_due_and_then_the_limit_refuses_the_call(setting):
    guard, behind = setting
    router = behind()
    guard.choose(every=3)
    through(guard)
    guard.paid(MODEL, "alpha/us", 1.25)
    for _ in range(2):
        through(guard)
    assert settled(guard).hosts["alpha/us"].since == 3 and behind.rounds() == 1 and pins(router) == ["alpha/us"] * 3, "no verification was due yet"
    assert refused(guard) == f"Alpha serves model-x, and OIV must verify it again. {guard.limit()} {RAISE} {TAIL}", "trust never stretches by itself"
    assert pins(router) == ["alpha/us"] * 3 and guard.receipts()[0]["state"] == "held"
    guard.allow(MODEL)
    sent = body()
    through(guard, sent)
    assert router.requests[-1].raw == sent and guard.receipts()[0]["state"] == "allowed", "letting calls through stays the person's own choice"
    guard.clock.now += HOUR
    through(guard)  # this call goes on as it came while the host is asked
    assert settled(guard).allowed is False and behind.rounds() == 2
    through(guard)
    assert pins(router)[-1] == "alpha/us" and guard.receipts()[0]["state"] == "paid"


def test_the_limit_counts_what_every_host_and_every_model_cost_together(setting):
    guard, _ = setting
    guard.paid(MODEL, "alpha/us", 0.4)
    guard.paid(MODEL, "beta", 0.4)
    assert guard.limit() == ""
    guard.paid("other/model-y", "gamma", 0.2)
    assert "cost up to $1.00 in the past hour" in guard.limit()


def test_the_oldest_verification_leaves_the_hour_first(setting):
    guard, _ = setting
    start = guard.clock.now
    for _ in range(3):
        guard.paid(MODEL, "alpha/us", 0.4)
        guard.clock.now += 600
    assert minute(start + HOUR) in guard.limit() and "$1.20" in guard.limit()
    guard.clock.now = start + HOUR
    assert guard.limit() == "", "two of them are left, and they stay under the limit"
    guard.paid(MODEL, "alpha/us", 0.3)
    assert minute(start + 600 + HOUR) in guard.limit()
    guard.choose(cap=5.0)
    assert guard.limit() == ""


def test_a_walk_up_the_ladder_stops_once_the_hour_cost_the_limit(setting):
    guard, behind = setting
    router = behind(taste=2, wait=0.02)  # an answer takes a moment, as it does at a real host
    guard.choose(cap=1e-9)  # the first verification alone reaches it
    told = refused(guard)
    assert told.startswith("OIV has no verified host for model-x. Verifying cost up to ") and f" {RAISE} {TAIL}" in told and behind.rounds() == 1 and not router.asked("beta")


def test_what_a_verification_spent_before_it_broke_counts_toward_the_hour(setting):
    guard, behind = setting
    lists(guard, LADDER[0])
    router = behind()
    router.bend = lambda number, asked: {"id": f"gen-{number}"}  # the host answers each question, and its answers hold nothing
    guard.choose(cap=1e-9)
    refused(guard)
    assert router.questions and 0 < cost(guard) <= shown(guard).most, "the asking ended without one response, and its calls may have been billed"
    guard.clock.now += HOUR - 1
    assert "That reaches your limit" in refused(guard) and behind.rounds() == 1
    guard.clock.now += 1
    assert guard.limit() == ""


def test_what_a_verification_spent_before_its_reading_broke_counts_and_no_more_is_asked(setting, monkeypatch):
    guard, behind = setting
    lists(guard, LADDER[0])
    router = behind(wait=0.01)

    def breaks(library, reports, subject, choices, turns, job, ask=None, **more):
        def so_far(got, **view):
            raise RuntimeError("the reading broke")

        return ask(choices[0].reference, ("text-audit",), so_far)

    monkeypatch.setattr(gate, "verify", breaks)
    guard.choose(cap=1e-9)
    refused(guard)
    asked = len(router.questions)
    assert 0 < asked < shown(guard).estimate.requests / 2 and cost(guard) == pytest.approx(router.billed) and router.billed > 0
    assert "RuntimeError" in guard.of(MODEL).hosts["alpha/us"].trouble and "That reaches your limit" in guard.limit()
    time.sleep(0.15)
    assert len(router.questions) == asked, "nobody reads the responses any more, so no more are paid for"


def test_a_verification_that_broke_and_left_no_figure_counts_as_the_most_it_could_cost(setting, monkeypatch):
    guard, behind = setting
    lists(guard, LADDER[0])
    router = behind()

    def broken(*given, **more):
        raise RuntimeError("a fault")

    monkeypatch.setattr(ask, "run", broken)
    guard.choose(cap=1e-9)
    refused(guard)
    most = shown(guard).most
    assert cost(guard) == pytest.approx(most) and most > 0 and "RuntimeError" in guard.of(MODEL).hosts["alpha/us"].trouble and not router.calls


def test_a_verification_that_sent_nothing_counts_nothing(setting):
    guard, behind = setting
    router = behind()
    router.bend = no_credit
    guard.choose(cap=1e-9)
    refused(guard)
    assert router.questions and cost(guard) == 0 and "live-paid" not in guard.home.settings(), "a call that was refused was not billed"
    assert guard.limit() == "" and behind.rounds() == 2, "so the walk went on to the next host"


def test_a_verification_that_breaks_is_not_started_again_with_every_call(setting, monkeypatch):
    guard, behind = setting
    router = behind()
    tries = []
    monkeypatch.setattr(gate, "verify", lambda *given, **more: tries.append(given) or {}["a fault of the program"])
    assert "The verification stopped on a fault in OIV (KeyError)." in refused(guard)
    refused(guard)
    standing = guard.of(MODEL).hosts["alpha/us"]
    assert len(tries) == 1 and standing.troubles == 1 and "KeyError" in standing.trouble and not router.calls, "a fault of the program ends the walk"


def test_a_host_that_differs_is_asked_a_few_questions_and_costs_far_less_than_was_shown(setting):
    guard, behind = setting
    lists(guard, LADDER[0])
    router = behind(taste=2, wait=0.02)
    refused(guard)
    most = shown(guard)
    assert 0 < len(router.questions) < most.estimate.requests / 3 and 0 < cost(guard) < most.most / 3
    assert guard.of(MODEL).hosts["alpha/us"].outcome == "differs" and any(guard.home.place("reports").iterdir())


def test_a_good_host_is_asked_no_more_than_it_takes_either(setting):
    guard, behind = setting
    router = behind(wait=0.005)
    through(guard)
    assert guard.of(MODEL).hosts["alpha/us"].outcome == "match" and len(router.questions) < shown(guard).estimate.requests


# letting calls through ------------------------------------------------------------------------
def test_calls_can_be_let_through_until_a_verification_passes(setting):
    guard, behind = setting
    router = behind(taste=2)
    refused(guard)
    guard.allow(MODEL)
    sent = body(temperature=0.3)
    through(guard, sent)
    assert router.requests[-1].raw == sent and guard.of(MODEL).held == "", "the call goes out as the program sent it"
    assert guard.receipts()[0]["state"] == "allowed" and behind.rounds() == 2, "nobody is asked again while every host differed today"
    router.taste = 1  # the hosts serve the right model from now on
    guard.clock.now += DAY
    through(guard)  # this call goes on while a host is asked
    state = settled(guard)
    assert (state.tag, state.allowed) == ("alpha/us", False) and behind.rounds() == 3 and pins(router) == ["", ""]
    through(guard)
    assert pins(router)[-1] == "alpha/us" and guard.receipts()[0]["state"] == "paid"


# what gets no verification ----------------------------------------------------------------------
def test_a_model_without_a_verification_passes_as_the_program_sent_it(setting):
    guard, behind = setting
    router = behind(taste=2)
    sent = body("other/model-y", tools=[])
    through(guard, sent)
    assert router.requests[0].raw == sent and not router.questions
    (receipt,) = guard.receipts()
    assert (receipt["state"], receipt["model"], receipt["why"]) == ("passed", "other/model-y", "No verification for this model yet")


def test_a_mechanism_that_is_switched_off_verifies_nothing(setting):
    guard, behind = setting
    router = behind(taste=2)
    (made,) = guard.choices(MODEL)
    guard._library().switch(made.mechanism.id, False)
    through(guard)
    assert guard.choices(MODEL) == [] and not router.questions and guard.receipts()[0]["why"] == "No verification for this model yet"


def test_notes_alone_verify_nothing_and_run_beside_a_mechanism_that_reads_the_answers(setting):
    guard, behind = setting
    router = behind()
    library = guard._library()
    (reads,) = guard.choices(MODEL)
    notes = library.add("Counts alone", ["token-count"], REFERENCE)
    assert {choice.mechanism.id for choice in guard.choices(MODEL)} == {reads.mechanism.id, notes.id}
    library.switch(reads.mechanism.id, False)
    through(guard)
    assert guard.choices(MODEL) == [] and not router.questions and guard.receipts()[0]["state"] == "passed"
    library.switch(reads.mechanism.id, True)
    through(guard)
    report = Reports(guard.home).load(guard.of(MODEL).hosts["alpha/us"].report)
    assert {part["method"] for part in report["mechanisms"]} == {"token-count", "text-audit"}, "every mechanism that is on and can ask takes part"


def test_another_set_of_mechanisms_starts_without_a_verdict(setting):
    guard, behind = setting
    router = behind(tastes={"alpha/us": 2})
    through(guard)
    guard._library().add("Another one", ["text-audit"], REFERENCE)
    router.tastes.clear()
    through(guard)
    state = guard.of(MODEL)
    assert state.tag == "alpha/us" and list(state.hosts) == ["alpha/us"] and behind.rounds() == 3, "what the host showed to other mechanisms counts no more"


def test_nothing_is_verified_while_guardrails_are_off(setting):
    guard, behind = setting
    router = behind(taste=2)
    guard.turn_off()
    sent = body()
    through(guard, sent)
    assert router.requests[0].raw == sent and not router.questions and guard.on is False
    assert guard.receipts()[0]["state"] == "passed" and "why" not in guard.receipts()[0]


def test_other_requests_are_passed_on_untouched(setting):
    guard, behind = setting
    behind(taste=2)
    call = guard.admit("/models/user", b"", HEADERS)
    assert b"/v1/models/user?output_modalities=all" in b"".join(guard.open(call, "GET", "output_modalities=all", HEADERS).chunks())
    assert guard.receipts() == [], "only calls leave a receipt"


def test_a_call_that_oiv_cannot_read_is_held_and_goes_on_with_guardrails_off(setting):
    guard, _ = setting
    with pytest.raises(Refused, match=UNREAD):
        guard.admit(CALLS, b"not json", HEADERS)
    guard.turn_off()
    call = guard.admit(CALLS, b"not json", HEADERS)
    assert not call.tag and call.body == b"not json"


def test_a_model_of_another_maker_with_the_same_short_name_counts_as_not_verified(setting):
    guard, behind = setting
    router = behind()
    through(guard)
    other = "maker-b/model-x"
    guard.home.write(hosts.path(guard.home, other), json.dumps({"model": other, "read_at": guard.clock(), "document": {"data": {"endpoints": LADDER[:2]}}}))
    through(guard, body(other))
    assert behind.rounds() == 2, "the call for the other model waited for a verification of its own"
    assert guard.of(other).hosts["alpha/us"].since == 1 and guard.of(MODEL).hosts["alpha/us"].since == 1 and pins(router) == ["alpha/us"] * 2
    guard.home.set("guarded", {MODEL: {**guard.home.settings()["guarded"][MODEL], "model": other}})
    assert guard.of(MODEL).hosts == {}, "a kept state of another name counts for nothing"


def test_a_verification_that_exists_and_cannot_run_holds_the_calls_until_somebody_lets_them_through(setting, monkeypatch):
    guard, behind = setting
    router = behind()
    library = guard._library()
    real = library.choices
    monkeypatch.setattr(library, "choices", lambda *given, **more: [replace(c, how="cannot", why="The reference holds no prompt to send.") for c in real(*given, **more)])
    told = refused(guard)
    assert told == f"OIV cannot verify model-x now. The reference holds no prompt to send. {TAIL}" and not router.requests
    assert guard.receipts()[0]["state"] == "held" and guard.blocker(MODEL) == "The reference holds no prompt to send."
    guard.allow(MODEL)
    sent = body()
    through(guard, sent)
    assert router.requests[-1].raw == sent and guard.receipts()[0]["state"] == "allowed"


def test_a_reference_whose_questions_cannot_be_read_holds_the_calls_and_says_why(setting):
    guard, behind = setting
    router = behind()
    library = guard._library()
    (made,) = guard.choices(MODEL)
    library.switch(made.mechanism.id, False)
    sent = body()
    through(guard, sent)
    assert router.requests[0].raw == sent and guard.receipts()[0]["why"] == "No verification for this model yet", "a reference with no prompt file asks nothing"
    trusted = next(held for held in library.references() if held.id != REFERENCE and held.entry.adapter != "probe-runs")
    (trusted.entry.path / "questions.json").write_text("{ damaged")
    told = refused(guard)
    assert told.startswith("OIV cannot verify model-x now. OIV cannot read the prompts of ") and told.endswith(f". {TAIL}")
    assert len(router.requests) == 1


def test_a_reference_for_the_model_that_cannot_be_loaded_holds_the_calls_and_says_why(setting):
    guard, behind = setting
    router = behind()
    library = guard._library()
    (made,) = guard.choices(MODEL)
    library.switch(made.mechanism.id, False)
    trusted = next(held for held in library.references() if held.id != REFERENCE)
    (trusted.entry.path / "reference.json").write_text("{ damaged")
    told = refused(guard)
    assert told.startswith("OIV cannot verify model-x now. ") and told.endswith(f" {TAIL}") and not router.requests
    assert guard.blocker(MODEL) in told and guard.blocker(MODEL) != "Its verification cannot ask a host now."


def test_a_probe_runs_reference_whose_question_file_is_gone_holds_the_calls_and_says_why(tmp_path):
    from conftest import build_audit_world
    root = build_audit_world(tmp_path / "audit")
    (root / "questions.json").unlink()
    library, _ = open_library(root)
    guard = Gate(lambda: library, Jobs(threaded=True), clock=Clock())
    guard.turn_on()
    assert guard.choices(MODEL) == [] and "questions" in guard.blocker(MODEL)
    with pytest.raises(Refused) as held:
        guard.admit(CALLS, body(), HEADERS)
    assert str(held.value) == f"OIV cannot verify model-x now. {guard.blocker(MODEL)} {TAIL}"


def test_the_standing_speaks_about_the_model_whose_call_came_last(setting, monkeypatch):
    from oiv.studio.pages.standing import told
    guard, behind = setting
    behind()
    library = guard._library()
    through(guard)
    assert told(guard, library, "the page")["state"] == "verified"
    through(guard, body("other/model-y"))
    said = told(guard, library, "the page")
    assert guard.last == "other/model-y" and said["state"] == "unverified" and "model-y" in said["said"]
    real = library.choices
    monkeypatch.setattr(library, "choices", lambda *given, **more: [replace(c, how="cannot", why="The reference holds no prompt to send.") for c in real(*given, **more)])
    refused(guard)
    said = told(guard, library, "the page")
    assert guard.last == MODEL and said["state"] == "held" and "OIV cannot verify model-x now." in said["said"]


def test_a_mechanism_whose_reference_is_gone_holds_its_own_model_and_no_other(setting):
    guard, behind = setting
    router = behind()
    guard._library().remove_reference(REFERENCE)
    sent = body("other/model-y")
    through(guard, sent)
    assert router.requests[0].raw == sent and guard.receipts()[0]["why"] == "No verification for this model yet"
    told = refused(guard)
    assert told.startswith("OIV cannot verify model-x now. ") and "no longer exists" in told and len(router.requests) == 1


def test_a_refresh_tries_two_cheaper_hosts_at_most_and_then_the_host_in_use(setting):
    guard, behind = setting
    lists(guard, *LADDER)
    router = behind()
    router.bend = lambda number, asked: no_credit(number, asked) if only(asked.body) != "delta" else None
    guard.choose(every=1)
    refused(guard)  # the three cheaper hosts could not be verified
    through(guard, key="")
    assert guard.of(MODEL).tag == "delta" and behind.rounds() == 4
    asked = {tag: len(router.asked(tag)) for tag in ("alpha/us", "beta", "gamma")}
    guard.clock.now += 61  # their waits passed, and the host in use is due again
    through(guard, key="")
    assert behind.rounds() == 7 and pins(router) == ["delta", "delta"] and guard.of(MODEL).hosts["delta"].since == 1
    assert len(router.asked("alpha/us")) > asked["alpha/us"] and len(router.asked("beta")) > asked["beta"] and len(router.asked("gamma")) == asked["gamma"]


def test_a_refresh_goes_on_when_its_list_lacks_the_host_in_use(setting, monkeypatch):
    """A refresh reads the list twice, and another reader can keep a newer one in between. The walk then verifies the hosts it was given."""
    guard, behind = setting
    router = behind()
    guard.choose(every=1)
    through(guard, key="")  # Alpha passes, and no key is there at the end, so the next call starts the refresh
    assert guard.of(MODEL).tag == "alpha/us"
    beta = [one for one in hosts.kept(guard.home, MODEL).listings if one.tag == "beta"]
    monkeypatch.setattr(guard, "_listed", lambda model: (beta, ""))  # the walk gets a list without Alpha, and the kept list still names Alpha
    through(guard, key="")
    assert guard.of(MODEL).tag == "beta" and pins(router) == ["alpha/us", "beta"]


def test_a_pinned_call_leaves_without_the_fields_that_could_send_it_elsewhere(setting):
    guard, behind = setting
    router = behind()
    through(guard, body(models=["other/model-z"], route="fallback", preset="@cheap"))
    (sent,) = router.calls
    assert not {"models", "route", "preset"} & set(sent) and sent["model"] == MODEL and only(sent) == "alpha/us"


@pytest.mark.parametrize("given", [{}, {"model": 7}, {"model": ""}])
def test_a_chat_call_that_names_no_model_is_refused_while_guardrails_are_on(setting, given):
    guard, behind = setting
    router = behind()
    sent = json.dumps({"messages": [{"role": "user", "content": "Which fruit goes in a pie?"}], "stream": True, **given}).encode()
    with pytest.raises(Refused) as held:
        guard.admit(CALLS, sent, HEADERS)
    assert str(held.value) == NAMELESS and not router.requests
    guard.turn_off()
    assert guard.admit(CALLS, sent, HEADERS).body == sent


# what is kept -----------------------------------------------------------------------------------
def test_what_was_verified_survives_a_restart(setting, world):  # noqa: F811
    guard, behind = setting
    router = behind()
    through(guard)
    library, _ = open_library(world)
    again = Gate(lambda: library, Jobs(threaded=True), clock=guard.clock)
    assert again.on and again.of(MODEL) == guard.of(MODEL) and again.last == MODEL
    through(again)
    assert behind.rounds() == 1 and pins(router) == ["alpha/us"] * 2 and again.of(MODEL).hosts["alpha/us"].since == 2


def test_a_setting_changes_and_guardrails_go_off_and_on_without_losing_what_was_verified(setting):
    guard, behind = setting
    behind()
    assert (guard.every, guard.cap) == (10, 1.0) == (gate.PACE, gate.CAP) and gate.PACE in gate.EVERY and gate.CAP in gate.CAPS
    through(guard)
    before = guard.of(MODEL)
    guard.choose(every=25)
    guard.choose(cap=5.0)
    guard.turn_off()
    guard.turn_on()
    assert (guard.every, guard.cap, guard.of(MODEL)) == (25, 5.0, before)
    through(guard)
    assert behind.rounds() == 1


def test_what_somebody_wrote_into_the_settings_by_hand_stops_no_call(setting):
    guard, behind = setting
    behind()
    guard.home.set("live-paid", ["a line", {"at": "then"}, {"at": guard.clock.now, "dollars": None}, 7, {"at": guard.clock.now, "dollars": True, "model": MODEL, "tag": "alpha/us"}])
    guard.home.set("guarded", {MODEL: {"model": MODEL, "tag": 7, "hosts": {"alpha/us": {"outcome": "match", "since": "many", "at": "then"}, "beta": "passed"}}, "other": 3})
    guard.home.set("guardrails", {"on": True, "every": "often", "cap": "a lot"})
    assert (guard.every, guard.cap, guard.of(MODEL).hosts) == (10, 1.0, {})
    through(guard)
    assert guard.of(MODEL).hosts["alpha/us"].outcome == "match" and behind.rounds() == 1


def test_neither_the_key_nor_a_word_of_a_session_is_kept(setting):
    guard, behind = setting
    behind()
    through(guard)
    for path in guard.home.path.rglob("*"):
        if path.is_file():
            text = path.read_text(errors="replace")
            assert not shown_of(KEY, text) and "goes in a pie" not in text and "A ripe " not in text
    receipts = next(iter(guard.home.place("receipts").glob("*.jsonl")))
    assert receipts.stat().st_mode & 0o077 == 0


def test_the_gate_keeps_no_key_of_a_call(setting):
    guard, behind = setting
    behind()
    through(guard)
    assert not hasattr(guard, "key") and all(KEY not in repr(value) for value in vars(guard).values())


# one call ---------------------------------------------------------------------------------------
def test_the_call_goes_to_the_one_host_that_was_verified(setting):
    guard, behind = setting
    router = behind()
    through(guard, body(provider={"order": ["beta"], "sort": "price"}, temperature=0.3))
    (sent,) = router.calls
    assert sent["provider"] == {"order": ["beta"], "sort": "price", "only": ["alpha/us"], "allow_fallbacks": False}
    assert sent["temperature"] == 0.3 and sent["messages"][0]["content"] == "Which fruit goes in a pie?" and sent["usage"] == {"include": True}
    assert all(q["provider"] == {"only": ["alpha/us"], "allow_fallbacks": False} for q in router.questions)
    assert all("goes in a pie" not in json.dumps(q) for q in router.questions), "nothing of the session is in the prompts"


def test_calls_that_come_together_wait_for_one_verification(setting):
    guard, behind = setting
    router = behind(wait=0.01)
    calls = [threading.Thread(target=through, args=(guard,)) for _ in range(3)]
    for call in calls:
        call.start()
    for call in calls:
        call.join(20)
    assert len(router.calls) == 3 and behind.rounds() == 1 and guard.of(MODEL).hosts["alpha/us"].since == 3


def test_an_answer_of_the_router_that_is_a_refusal_is_no_payment(setting):
    guard, behind = setting
    router = behind()
    through(guard)
    real = router.answer
    router.answer = lambda number, asked: refusal(502, "Provider returned error")
    got = through(guard)
    router.answer = real
    assert b"Provider returned error" in got
    assert guard.receipts()[0]["state"] == "failed" and "dollars" not in guard.receipts()[0] and guard.of(MODEL).hosts["alpha/us"].since == 1


def test_a_router_that_is_not_there_is_told(setting, monkeypatch):
    guard, behind = setting
    behind()
    through(guard)
    monkeypatch.setattr(gate, "ROUTER", "http://127.0.0.1:9/v1")
    with pytest.raises(wire.WireError):
        through(guard)
    assert guard.receipts()[0]["state"] == "failed"


def test_an_error_inside_a_stream_is_seen():
    reading = Reading(True)
    for piece in (b'data: {"id": "gen-1", "provi', b'der": "Alpha"}\n\ndata: {"error": {"code": 502, "message": "The host stopped"}}\n', b"\ndata: [DO"):
        reading.add(piece)
    reading.end()
    assert reading.trouble == "The host stopped" and reading.receipt()["answered_by"] == "Alpha"


def test_an_answer_that_is_no_stream_is_read_at_its_end():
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


def test_a_program_that_hangs_up_after_the_last_line_had_a_whole_answer(setting):
    """OpenCode closes the line as soon as it reads the end, which is a moment before the router does."""
    guard, behind = setting
    behind()
    for last, state in ((b"data: [DONE]\n\n", "paid"), (b"", "stopped")):
        call, reading = guard.admit(CALLS, body(), HEADERS), Reading(True)
        reading.add(said({"id": "gen-1", "usage": {"cost": 0.5}}) + last)
        guard.ended(call, 200, reading, False, KEY)
        assert guard.receipts()[0]["state"] == state


# a verification that somebody starts by hand ----------------------------------------------------
def test_a_verification_by_hand_does_not_wait(setting):
    guard, behind = setting
    lists(guard, LADDER[0])
    router = behind()
    router.bend = no_credit
    refused(guard)
    router.bend = lambda number, asked: None
    refused(guard)
    assert behind.rounds() == 1
    guard.verify(MODEL, KEY, by_hand=True)
    assert settled(guard).tag == "alpha/us" and behind.rounds() == 2


def test_a_verification_by_hand_passes_by_a_host_that_differed_today_while_another_is_left(setting):
    guard, behind = setting
    router = behind(tastes={"alpha/us": 2})
    through(guard)
    asked = len(router.asked("alpha/us"))
    guard.verify(MODEL, KEY, by_hand=True)
    assert settled(guard).tag == "beta" and behind.rounds() == 3 and len(router.asked("alpha/us")) == asked


def test_a_verification_by_hand_starts_over_when_every_host_differed_today(setting):
    guard, behind = setting
    router = behind(taste=2)
    refused(guard)
    router.taste = 1
    guard.verify(MODEL, KEY, by_hand=True)
    state = settled(guard)
    assert state.tag == "alpha/us" and list(state.hosts) == ["alpha/us"] and behind.rounds() == 3 and state.held == ""


def test_no_call_that_names_a_guarded_model_goes_out_without_its_host(setting):
    """Three thousand calls with odd addresses, names, lists and bodies. Each one is pinned to the host that passed, held, or has nothing to do with the model."""
    guard, behind = setting
    behind(taste=1)
    through(guard)
    chance, seen = random.Random(11), {"pinned": 0, "held": 0, "free": 0}
    ends = ["", "", ":nitro", ":FLOOR", ":exacto ", ":free", ":online", ":thinking", "@preset/a", ":nitro@preset/a", ":online:nitro", ":free:floor", "@", ":", ":nitro:nitro"]
    dress = [str, str.upper, str.title, lambda name: f"  {name}", lambda name: f"{name}\n"]
    guarded = lambda: chance.choice(dress)(MODEL + chance.choice(ends))
    others = ["other/model", "other/model:free", "vendor/model-xy", "vendor/model", "@preset/a", "", " "]
    forms = [*["/chat/completions"] * 6, "/responses", "/messages", "/completions", "/messages/batches", "/responses/compact", "/tomorrow"]
    wraps = [str, lambda path: path + "/", lambda path: "/" + path, lambda path: "/v1" + path, lambda path: path.replace("/", "//")]
    for _ in range(3000):
        says = {"stream": True}
        if chance.random() < 0.9:
            says["model"] = guarded() if chance.random() < 0.5 else chance.choice(others)
        if chance.random() < 0.4:
            says["models"] = chance.choice([[guarded(), "other/model"], ["other/model"], [], None, guarded(), [None, 3, guarded()], {"a": guarded()}])
        if chance.random() < 0.1:
            says["preset"] = "mine"
        path = chance.choice(wraps)(chance.choice(forms))
        named = [says.get("model"), *(says["models"] if isinstance(says.get("models"), list) else [])]
        mine = any(isinstance(name, str) and name.strip().lower().split(":")[0].split("@")[0] == MODEL for name in named)
        try:
            call = guard.admit(path, json.dumps(says).encode(), HEADERS)
        except Refused:
            seen["held"] += 1
            continue
        went = json.loads(call.body)
        if call.tag:
            assert went["provider"]["only"] == [call.tag] and not went["provider"]["allow_fallbacks"] and "models" not in went and "preset" not in went, (path, says)
            seen["pinned"] += 1
        else:
            assert not mine, (path, says)
            seen["free"] += 1
    assert min(seen.values()) > 50, f"the calls tell nothing when one kind is missing, {seen}"
