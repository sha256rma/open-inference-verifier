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


def test_the_config_names_the_folder_of_the_daily_list(tmp_path):
    (tmp_path / "config.toml").write_text(GOOD, encoding="utf-8")
    assert load_config(tmp_path / "config.toml").models is None
    (tmp_path / "config.toml").write_text(GOOD.replace("port = 9001", 'port = 9001\nmodels = "~/market"'), encoding="utf-8")
    assert load_config(tmp_path / "config.toml").models == Path.home() / "market"


def test_the_config_names_the_file_of_the_guide(tmp_path):
    (tmp_path / "config.toml").write_text(GOOD, encoding="utf-8")
    assert load_config(tmp_path / "config.toml").guide is None
    (tmp_path / "config.toml").write_text(GOOD.replace("port = 9001", 'port = 9001\nguide = "~/guide.jsonl"'), encoding="utf-8")
    assert load_config(tmp_path / "config.toml").guide == Path.home() / "guide.jsonl"


def test_the_admin_pages_stay_off_unless_the_config_turns_them_on(tmp_path):
    (tmp_path / "config.toml").write_text(GOOD, encoding="utf-8")
    assert load_config(tmp_path / "config.toml").admin is False
    (tmp_path / "config.toml").write_text(GOOD.replace("port = 9001", "port = 9001\nadmin = true"), encoding="utf-8")
    assert load_config(tmp_path / "config.toml").admin is True
    assert "[studio]: admin must be true or false" in refused(tmp_path, GOOD.replace("port = 9001", 'admin = "yes"'))
    assert "admin = " in (Path(__file__).parents[1] / "config.example.toml").read_text(encoding="utf-8")


def test_home_is_expanded_in_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    config = load_config(write(tmp_path, "[[source]]\nname = \"only\"\nruns = \"~/runs\"\n"))
    assert config.sources[0].runs == tmp_path / "runs"


def test_a_source_of_opencode_needs_no_folder_and_knows_where_the_database_is(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    source, = load_config(write(tmp_path, "[[source]]\nname = \"code\"\nadapter = \"opencode\"\n")).sources
    assert (source.name, source.adapter, source.runs) == ("code", "opencode", None)
    assert source.database == tmp_path / ".local" / "share" / "opencode" / "opencode.db"


def test_a_source_of_opencode_can_name_another_database(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    source, = load_config(write(tmp_path, "[[source]]\nname = \"code\"\nadapter = \"opencode\"\ndatabase = \"~/other.db\"\n")).sources
    assert source.database == tmp_path / "other.db"


def test_a_source_of_proofs_needs_a_folder_and_a_verifier(tmp_path):
    source, = load_config(write(tmp_path, "[[source]]\nname = \"proved\"\nadapter = \"proofs\"\nruns = \"/data/proofs\"\nverifier = \"/bin/verify\"\n")).sources
    assert (source.adapter, source.runs, source.verifier) == ("proofs", Path("/data/proofs"), Path("/bin/verify"))
    with pytest.raises(ConfigError, match="needs verifier"):
        load_config(write(tmp_path, "[[source]]\nname = \"proved\"\nadapter = \"proofs\"\nruns = \"/data/proofs\"\n"))


PROVED = "[[source]]\nname = \"proved\"\nadapter = \"proofs\"\nruns = \"/data/proofs\"\nverifier = \"/bin/verify\"\n"


def test_a_source_of_proofs_can_name_what_its_owner_trusts(tmp_path):
    """The names in the table are the verifier's, so the config takes any, as long as each value is text."""
    assert load_config(write(tmp_path, PROVED)).sources[0].trusted == {}
    source, = load_config(write(tmp_path, PROVED + "[source.trusted]\nweights = \"47F8dd\"\nvouched = \"Example Lab\"\n")).sources
    assert source.trusted == {"weights": "47F8dd", "vouched": "Example Lab"}
    for wrong in ("trusted = \"47f8dd\"\n", "[source.trusted]\nweights = 47\n"):
        with pytest.raises(ConfigError, match="trusted must be a table of text"):
            load_config(write(tmp_path, PROVED + wrong))


def test_toys_are_allowed_only_where_the_config_says_so(tmp_path):
    assert load_config(write(tmp_path, PROVED)).sources[0].toys is False
    assert load_config(write(tmp_path, PROVED + "toys = true\n")).sources[0].toys is True
    assert load_config(write(tmp_path, PROVED + "toys = false\n")).sources[0].toys is False
    for wrong in ("toys = \"yes\"\n", "toys = 1\n"):
        with pytest.raises(ConfigError, match="toys must be true or false"):
            load_config(write(tmp_path, PROVED + wrong))


def test_the_setting_that_named_one_fingerprint_is_gone(tmp_path):
    with pytest.raises(ConfigError, match="'fingerprint' is not a setting"):
        load_config(write(tmp_path, PROVED + "fingerprint = \"47f8dd\"\n"))


def test_a_source_can_name_its_platform(tmp_path):
    past, direct = load_config(write(tmp_path, EXAMPLE.replace('via = "hub"', 'via = "hub"\nplatform = "routstr"'))).sources
    assert (past.platform, direct.platform) == (None, "routstr")


def test_a_source_of_run_files_has_no_database(tmp_path):
    config = load_config(write(tmp_path, EXAMPLE))
    assert [(source.adapter, source.database) for source in config.sources] == [("probe-runs", None)] * 2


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
    assert "reference kind must be one of maker-api, trusted-host, own-gpu, found 'guess'" in str(refused.value)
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


# a config with the wrong shapes is refused in words, never with a traceback ------------------
GOOD = """
[studio]
port = 9001

[service]
url = "https://service.example/references"
token_file = "~/.config/oiv/service-token"

[[source]]
name = "past"
runs = "/data/runs"

[[reference]]
id = "model-x.maker"
model = "model-x"
adapter = "probe-runs"
reference_run = "/data/runs/ref/maker.jsonl"
questions = "/data/questions.json"
same_service = ["generic:api.maker.example"]
seed = 1
"""


def refused(tmp_path, text: str) -> str:
    (tmp_path / "config.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        load_config(tmp_path / "config.toml")
    return str(error.value)


def test_the_good_config_these_tests_bend_loads(tmp_path):
    (tmp_path / "config.toml").write_text(GOOD, encoding="utf-8")
    config = load_config(tmp_path / "config.toml")
    assert config.references[0].same_service == ["generic:api.maker.example"] and config.port == 9001


def test_a_service_list_written_as_one_text_is_refused_and_not_read_letter_by_letter(tmp_path):
    words = refused(tmp_path, GOOD.replace('same_service = ["generic:api.maker.example"]', 'same_service = "generic:api.maker.example"'))
    assert "reference 'model-x.maker'" in words and "same_service" in words and "a list of text" in words


def test_an_adapter_the_program_does_not_have_is_refused_when_the_config_is_read(tmp_path):
    words = refused(tmp_path, GOOD.replace('adapter = "probe-runs"', 'adapter = "foldr"'))
    assert "reference 'model-x.maker'" in words and "'foldr'" in words and "folder and probe-runs" in words
    words = refused(tmp_path, GOOD.replace('runs = "/data/runs"\n', 'runs = "/data/runs"\nadapter = "opencoed"\n'))
    assert words == "source 'past': unknown adapter 'opencoed'. Adapters are probe-runs, opencode and proofs"


@pytest.mark.parametrize("named", ["routster", "Routstr", "direct-runs", ""])
def test_a_platform_the_program_does_not_know_is_refused_with_the_ones_it_knows(tmp_path, named):
    words = refused(tmp_path, GOOD.replace('runs = "/data/runs"\n', f'runs = "/data/runs"\nplatform = "{named}"\n'))
    assert words == f"source 'past': unknown platform {named!r}. Platforms are opencode, routstr and openrouter"


@pytest.mark.parametrize("gone, said", [
    ('id = "model-x.maker"\n', "the 1st reference needs id"),
    ('model = "model-x"\n', "reference 'model-x.maker' needs model"),
    ('name = "past"\n', "the 1st source needs name"),
    ('runs = "/data/runs"\n', "source 'past' needs runs"),
    ('reference_run = "/data/runs/ref/maker.jsonl"\n', "reference 'model-x.maker' needs reference_run"),
])
def test_an_entry_without_a_setting_it_needs_is_refused_by_name(tmp_path, gone, said):
    assert said in refused(tmp_path, GOOD.replace(gone, ""))


def test_a_folder_reference_needs_its_folder(tmp_path):
    text = GOOD.replace('adapter = "probe-runs"', 'adapter = "folder"').replace('reference_run = "/data/runs/ref/maker.jsonl"\n', "")
    assert "reference 'model-x.maker' needs path" in refused(tmp_path, text)


@pytest.mark.parametrize("old, new, said", [
    ("seed = 1", 'seed = "one"', "reference 'model-x.maker': seed must be a whole number"),
    ("seed = 1", "seed = true", "reference 'model-x.maker': seed must be a whole number"),
    ("seed = 1", "path = 5", "reference 'model-x.maker': path must be text"),
    ("seed = 1", "seeds = { first-token = 1.5 }", "reference 'model-x.maker': seeds must be a table of whole numbers"),
    ("seed = 1", "honest_runs = [1, 2]", "reference 'model-x.maker': honest_runs must be a list of text"),
    ("port = 9001", 'port = "x"', "[studio]: port must be a whole number"),
    ("port = 9001", "port = 70000", "[studio]: port must be a whole number from 1 to 65535"),
    ('token_file = "~/.config/oiv/service-token"', "token_file = 5", "[service]: token_file must be text"),
    ('runs = "/data/runs"', "runs = 5", "source 'past': runs must be text"),
    ('runs = "/data/runs"', 'runs = "/data/runs"\nsettings = { t1 = 5 }', "source 'past': settings must be a table with one table for each test"),
    ('runs = "/data/runs"', "adapter = 5", "source 'past': adapter must be text"),
    ('runs = "/data/runs"', 'adapter = "opencode"\ndatabase = 5', "source 'past': database must be text"),
    ('runs = "/data/runs"', 'runs = "/data/runs"\nplatform = 5', "source 'past': platform must be text"),
    ('runs = "/data/runs"', 'runs = "/data/runs"\nplatform = ["routstr"]', "source 'past': platform must be text"),
])
def test_a_setting_of_the_wrong_kind_is_refused_by_name(tmp_path, old, new, said):
    assert said in refused(tmp_path, GOOD.replace(old, new))


def test_a_section_written_with_the_wrong_brackets_is_refused(tmp_path):
    assert "[service] is one table, written [service]" in refused(tmp_path, GOOD.replace("[service]", "[[service]]"))
    assert "reference is a list of tables, each written [[reference]]" in refused(tmp_path, GOOD.replace("[[reference]]", "[reference]"))


def test_a_name_the_program_does_not_know_is_refused_where_it_stands(tmp_path):
    assert "has a section named 'references'" in refused(tmp_path, GOOD.replace("[[reference]]", "[[references]]"))
    words = refused(tmp_path, GOOD.replace("seed = 1", 'lable = "x"'))
    assert "reference 'model-x.maker'" in words and "'lable'" in words and "label" in words
    assert "[studio]" in refused(tmp_path, GOOD.replace("port = 9001", "prot = 9001"))
    # The studio had a switch of this name once, so a config from then says so by name.
    assert "[studio]: 'presenting' is not a setting. Settings are port, rules, cache, data, admin, models and guide" in refused(
        tmp_path, GOOD.replace("port = 9001", "presenting = false"))


def test_a_token_written_into_the_config_is_refused_and_never_repeated(tmp_path):
    words = refused(tmp_path, GOOD.replace('token_file = "~/.config/oiv/service-token"', 'token = "s3cret-value-that-must-not-show"'))
    assert "token_file" in words and "s3cret" not in words


def test_no_refusal_repeats_a_value_from_the_service_section(tmp_path):
    words = refused(tmp_path, GOOD.replace('url = "https://service.example/references"', "url = 5\nsecret = \"hunter2-not-shown\""))
    assert "hunter2" not in words


@pytest.mark.parametrize("old, new, said", [
    ('runs = "/data/runs"', 'runs = ""', "source 'past' needs runs"),
    ('runs = "/data/runs"', 'adapter = "probe-runs"', "source 'past' needs runs"),
    ('model = "model-x"', 'model = ""', "reference 'model-x.maker' needs model"),
    ('reference_run = "/data/runs/ref/maker.jsonl"', 'reference_run = ""', "reference 'model-x.maker' needs reference_run"),
    ('id = "model-x.maker"', 'id = ""', "the 1st reference needs id"),
])
def test_a_needed_setting_left_empty_counts_as_left_out(tmp_path, old, new, said):
    assert said in refused(tmp_path, GOOD.replace(old, new))
