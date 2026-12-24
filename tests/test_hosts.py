"""Which host answered a session, worked out from what was paid."""
import json

import pytest

from oiv import hosts
from oiv.config import Source
from oiv.home import Home
from oiv.sessions import opencode
from test_opencode import ANSWER, CACHED, PROMPT, Database

MODEL = "vendor/model-x"


def entry(tag, name, prompt=PROMPT, completion=ANSWER, read=CACHED):
    return {"tag": tag, "provider_name": name, "pricing": {"prompt": str(prompt), "completion": str(completion), "input_cache_read": str(read)},
            "supported_parameters": ["logprobs", "top_logprobs"], "status": 0, "quantization": "fp8"}


ALPHA, BETA = entry("alpha/us", "Alpha"), entry("beta", "Beta", prompt=3e-7)


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / "data")


def listed(home, *entries, at=5000.0):
    home.write(hosts.path(home, MODEL), json.dumps({"model": MODEL, "read_at": at, "document": {"data": {"endpoints": list(entries)}}}))


def session(tmp_path, *steps):
    database = Database(tmp_path / "code.db")
    made = database.session()
    database.user(made, "Name a fruit.", 1.0)
    for at, changes in enumerate(steps):
        database.step(made, 2.0 + at, **changes)
    (found,) = opencode.discover(Source("code", adapter="opencode", database=tmp_path / "code.db"))
    return found


def test_without_a_list_nothing_is_known_and_nothing_is_fetched(home, tmp_path, monkeypatch):
    monkeypatch.setattr(hosts, "get_json", lambda *a, **k: pytest.fail("the list was fetched without being asked for"))
    found = hosts.of(session(tmp_path, {}), home)
    assert found.listing is None and found.name == "" and found.read_at is None


def test_the_price_names_the_host(home, tmp_path):
    listed(home, ALPHA, BETA)
    found = hosts.of(session(tmp_path, {"read": 500}, {"input": 70}), home)
    assert (found.name, found.listing.tag, found.read_at) == ("Alpha", "alpha/us", 5000.0)
    assert found.shares == {"Alpha": 2}


def test_hosts_that_took_turns_are_all_named(home, tmp_path):
    listed(home, ALPHA, BETA)
    beta = {"cost": 1000 * 3e-7 + 50 * ANSWER}
    found = hosts.of(session(tmp_path, {}, beta, {}), home)
    assert found.shares == {"Alpha": 2, "Beta": 1} and found.name == "Alpha" and found.listing.tag == "alpha/us"


def test_hosts_with_one_price_are_not_told_apart(home, tmp_path):
    listed(home, ALPHA, entry("gamma", "Gamma"))
    found = hosts.of(session(tmp_path, {}), home)
    assert found.listing is None and found.name == "" and found.alike == ("Alpha", "Gamma")


def test_a_price_no_host_asks_names_nobody(home, tmp_path):
    listed(home, BETA)
    found = hosts.of(session(tmp_path, {}), home)
    assert found.listing is None and found.alike == () and found.read_at == 5000.0


def test_the_list_is_read_once_and_kept(home, monkeypatch):
    asked = []
    monkeypatch.setattr(hosts, "get_json", lambda address, **k: asked.append((address, k)) or {"data": {"endpoints": [ALPHA]}})
    assert [listing.tag for listing in hosts.read(home, MODEL).listings] == ["alpha/us"]
    assert asked == [("https://openrouter.ai/api/v1/models/vendor/model-x/endpoints", {})], "no key goes with it"
    assert hosts.kept(home, MODEL).listings[0].host == "Alpha" and hosts.kept(home, "vendor/other") is None


def test_a_list_that_holds_no_host_is_not_kept(home, monkeypatch):
    listed(home, ALPHA)
    monkeypatch.setattr(hosts, "get_json", lambda *a, **k: {"data": {"endpoints": []}})
    with pytest.raises(hosts.NoHosts):
        hosts.read(home, MODEL)
    assert hosts.kept(home, MODEL).listings[0].host == "Alpha"


def test_two_models_never_share_a_file(home):
    assert hosts.path(home, "vendor/model-x") != hosts.path(home, "vendor-model/x") != hosts.path(home, "Vendor/model-x")
