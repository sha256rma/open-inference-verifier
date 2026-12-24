"""The official weight files of a model, looked up when somebody asks and kept from then on."""
import json

import pytest

from oiv import hub, weights
from oiv.home import Home
from test_hub import COMMIT, ONE, TWO, large, listing, small

MODEL = "vendor/model-x"
NAMES = {"data": [{"id": "vendor/model-x:batch", "hugging_face_id": "Vendor/Other"}, {"id": "vendor/model-x", "hugging_face_id": "Vendor/Model-X"},
                  {"id": "vendor/closed", "hugging_face_id": None}, {"id": "vendor/odd", "hugging_face_id": 5}, "x", {"id": 7}]}


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / "data")


@pytest.fixture
def net(monkeypatch):
    """The router's list of models and the hub, in the shapes both answer in. It notes what was asked."""
    asked, answers = [], {weights.MODELS: NAMES, "hub": listing(small("config.json"), large("a.safetensors", ONE, 700), large("b.safetensors", TWO, 300))}

    def get_json(url, key=None, timeout=30, limit=20_000_000):
        asked.append((url, key))
        return answers[url if url in answers else "hub"]
    monkeypatch.setattr("oiv.wire.get_json", get_json)
    answers["asked"] = asked
    return answers


def test_the_files_are_found_by_the_name_the_router_gives_and_kept(home, net):
    assert weights.kept(home, MODEL) is None and net["asked"] == []
    found = weights.read(home, MODEL)
    assert (found.repo, found.revision, found.files, found.size) == ("Vendor/Model-X", COMMIT, 2, 1000)
    assert found.fingerprint == hub.fingerprint(hub.official("Vendor/Model-X"))
    assert [url for url, _ in net["asked"]][:2] == [weights.MODELS, hub.ADDRESS.format(repo="Vendor/Model-X", revision="main")]
    assert not any(key for _, key in net["asked"]), "no key is ever sent"
    asked = len(net["asked"])
    assert weights.kept(home, MODEL) == found and len(net["asked"]) == asked


def test_a_model_named_without_its_maker_is_found_too(home, net):
    assert weights.read(home, "Model-X").repo == "Vendor/Model-X"


@pytest.mark.parametrize("model", ["vendor/closed", "vendor/odd", "vendor/unknown", ""])
def test_a_model_the_router_names_no_files_for_is_told_in_words(home, net, model):
    with pytest.raises(hub.HubError, match="names no public files for"):
        weights.read(home, model)
    assert weights.kept(home, model) is None


def test_two_makers_with_one_model_name_are_not_guessed_between(home, net):
    net[weights.MODELS] = {"data": [{"id": "one/model-x", "hugging_face_id": "One/X"}, {"id": "two/model-x", "hugging_face_id": "Two/X"}]}
    with pytest.raises(hub.HubError, match="more than one model named model-x"):
        weights.read(home, "model-x")
    assert weights.read(home, "two/model-x").repo == "Two/X"


@pytest.mark.parametrize("document", [[], {"data": 5}, None, {}])
def test_a_list_of_another_shape_is_told_in_words(home, net, document):
    net[weights.MODELS] = document
    with pytest.raises(hub.HubError):
        weights.read(home, MODEL)


def test_what_was_kept_and_bent_since_counts_as_nothing(home, net):
    weights.read(home, MODEL)
    (file,) = (home.path / "weights").iterdir()
    good = json.loads(file.read_text(encoding="utf-8"))
    for bad in ("[", "[]", json.dumps({**good, "files": "two"}), json.dumps({**good, "fingerprint": 5}), json.dumps({"repo": "x"})):
        file.write_text(bad, encoding="utf-8")
        assert weights.kept(home, MODEL) is None, bad


def test_a_reference_that_says_which_version_ran_is_looked_up_at_that_version(home, net):
    pinned = f"Vendor/Model-X@{COMMIT}"
    assert weights.read(home, pinned).repo == "Vendor/Model-X"
    assert [url for url, _ in net["asked"]] == [hub.ADDRESS.format(repo="Vendor/Model-X", revision=COMMIT)], "the list of models is not needed"
    assert weights.kept(home, pinned) and weights.kept(home, "vendor/model-x") is None
