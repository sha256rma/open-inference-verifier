from pathlib import Path

from oiv.config import load_config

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
