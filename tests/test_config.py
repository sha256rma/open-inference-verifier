import json
from pathlib import Path

import pytest

from helpers import make_reference
from oiv.config import ConfigError, load_config
from oiv.references import folder

EXAMPLE = """
[studio]
port = 9001

[display.routers]
hub = "Hub"

[[source]]
name = "past"
runs = "{root}/runs"
questions = "{root}/questions.json"
routes = "{root}/routes.json"
proxy_db = "{root}/state/proxy.db"
model = "model-x"

[[source]]
name = "direct"
runs = "{root}/flat"
via = "hub"
[source.settings]
t1 = {{ temperature = 1.0, max_tokens = 16 }}

[[reference]]
id = "model-x.maker"
label = "Maker's service"
kind = "maker-api"
model = "model-x"
adapter = "probe-runs"
reference_run = "{root}/runs/ref/maker.jsonl"
honest_runs = ["{root}/runs/self1/maker.jsonl"]
questions = "{root}/questions.json"
same_service = ["generic:api.maker.example"]
seed = 7
seeds = {{ first-token = 1 }}
"""


def write(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text.format(root=tmp_path), encoding="utf-8")
    return path


def test_sources_and_references_load_with_paths(tmp_path):
    config = load_config(write(tmp_path, EXAMPLE))
    assert [s.name for s in config.sources] == ["past", "direct"]
    assert config.sources[0].runs == tmp_path / "runs" and config.sources[0].model == "model-x"
    assert config.sources[1].via == "hub" and config.sources[1].settings["t1"]["max_tokens"] == 16
    reference = config.references[0]
    assert reference.label == "Maker's service" and reference.kind == "maker-api" and reference.seed == 7
    assert reference.honest_runs == [tmp_path / "runs" / "self1" / "maker.jsonl"]
    assert reference.seeds == {"first-token": 1}
    assert config.port == 9001 and config.display.routers == {"hub": "Hub"}


def test_defaults_apply_when_sections_are_missing(tmp_path):
    config = load_config(write(tmp_path, "[[source]]\nname = \"only\"\nruns = \"{root}/runs\"\n"))
    assert config.port == 8740 and config.references == [] and config.rules is None
    assert config.sources[0].questions is None and config.sources[0].settings == {}
    assert isinstance(config.cache, Path)


def test_home_is_expanded_in_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    config = load_config(write(tmp_path, "[[source]]\nname = \"only\"\nruns = \"~/runs\"\n"))
    assert config.sources[0].runs == tmp_path / "runs"


def test_missing_config_file_gives_an_empty_config(tmp_path):
    config = load_config(tmp_path / "absent.toml")
    assert config.sources == [] and config.references == []


def test_the_service_section_names_an_address_and_a_token_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    config = load_config(write(tmp_path, '[service]\nurl = "https://service.example/references"\ntoken_file = "~/.config/oiv/service-token"\n'))
    assert config.service_url == "https://service.example/references"
    assert config.service_token_file == tmp_path / ".config" / "oiv" / "service-token"


def test_without_a_service_section_no_service_is_set(tmp_path):
    config = load_config(write(tmp_path, EXAMPLE))
    assert config.service_url is None and config.service_token_file is None
    assert load_config(tmp_path / "absent.toml").service_url is None


def folder_refusal(tmp_path, **changes) -> str:
    """What the folder loader says to a reference.json with these changes."""
    folder.save(make_reference(per_question=2, honest=0), tmp_path / "ref")
    manifest = json.loads((tmp_path / "ref" / "reference.json").read_text(encoding="utf-8"))
    (tmp_path / "ref" / "reference.json").write_text(json.dumps({**manifest, **changes}), encoding="utf-8")
    with pytest.raises(ValueError) as refused:
        folder.load(tmp_path / "ref")
    return str(refused.value)


def test_a_reference_of_an_unknown_kind_is_refused_in_the_folder_loaders_words(tmp_path):
    with pytest.raises(ConfigError) as refused:
        load_config(write(tmp_path, EXAMPLE.replace('kind = "maker-api"', 'kind = "guess"')))
    assert "reference kind must be one of maker-api, own-gpu, found 'guess'" in str(refused.value)
    assert folder_refusal(tmp_path, kind="guess") in str(refused.value) and "model-x.maker" in str(refused.value)
    assert isinstance(refused.value, ValueError)


def test_an_own_gpu_reference_without_the_hash_of_its_weights_is_refused_in_the_folder_loaders_words(tmp_path):
    own = EXAMPLE.replace('kind = "maker-api"', 'kind = "own-gpu"')
    for text in (own, own + 'weights = ""\n'):
        with pytest.raises(ConfigError) as refused:
            load_config(write(tmp_path, text))
        assert "an own-gpu reference needs the hash of the weights it ran, as weights" in str(refused.value)
        assert folder_refusal(tmp_path, kind="own-gpu") in str(refused.value) and "model-x.maker" in str(refused.value)
    reference = load_config(write(tmp_path, own + 'weights = "sha256:abc"\n')).references[0]
    assert (reference.kind, reference.weights) == ("own-gpu", "sha256:abc")


def test_a_reference_with_no_kind_is_a_maker_api_reference(tmp_path):
    config = load_config(write(tmp_path, EXAMPLE.replace('kind = "maker-api"\n', "")))
    assert config.references[0].kind == "maker-api"


def test_a_file_that_is_not_toml_is_refused_with_the_place_of_the_mistake(tmp_path):
    twice = '[service]\nurl = "https://service.example/references"\n\n[service]\nurl = "https://service.example/again"\n'
    with pytest.raises(ConfigError) as refused:
        load_config(write(tmp_path, twice))
    assert "not valid TOML" in str(refused.value) and "line 4" in str(refused.value) and "\n" not in str(refused.value)
