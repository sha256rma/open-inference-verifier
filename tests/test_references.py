import json

import pytest

from conftest import line, write_jsonl
from oiv.config import ReferenceConfig
from oiv.references import folder, probe_runs
from oiv.references.model import Answer, Reference, Run


@pytest.fixture
def reference_config(world):
    write_jsonl(world / "runs" / "ref" / "maker.jsonl", [
        line("t1-fruit", "Pear", ts=1.0, provider="generic:api.maker.example", pt=12, first={"Pe": -0.1, "Apple": -2.5}),
        line("t3-rivers", " Rivers run", ts=2.0, provider="generic:api.maker.example", pt=30),
        line("t1-fruit", "", status=502, ts=3.0),
        line("t1-fruit", "Apple", ts=4.0, provider="generic:api.maker.example", pt=12, first={"Pe": -0.2, "Apple": -2.0}),
        line("t1-fruit", "Pear", ts=5.0, provider="generic:api.maker.example", pt=13),
    ])
    write_jsonl(world / "runs" / "self1" / "maker.jsonl", [
        line("t1-fruit", "Pear", ts=9.0, provider="generic:api.maker.example", pt=12),
    ])
    return ReferenceConfig(
        id="model-x.maker", label="Maker's service", kind="maker-api", model="model-x", adapter="probe-runs",
        reference_run=world / "runs" / "ref" / "maker.jsonl", honest_runs=[world / "runs" / "self1" / "maker.jsonl"],
        questions=world / "questions.json", same_service=["generic:api.maker.example"], seed=7,
    )


def test_adapter_keeps_answers_in_file_order_and_drops_failures(reference_config):
    reference = probe_runs.load(reference_config)
    assert [(a.question, a.text) for a in reference.run.answers] == [
        ("t1-fruit", "Pear"), ("t3-rivers", " Rivers run"), ("t1-fruit", "Apple"), ("t1-fruit", "Pear")]
    assert reference.run.answers[0].first_token == {"Pe": -0.1, "Apple": -2.5}


def test_adapter_reads_honest_runs_and_remembers_their_files(reference_config):
    reference = probe_runs.load(reference_config)
    assert [run.name for run in reference.honest] == ["self1/maker"]
    assert reference.honest[0].path == reference_config.honest_runs[0]


def test_tests_cover_only_what_the_reference_answered(reference_config):
    reference = probe_runs.load(reference_config)
    assert list(reference.tests) == ["t1", "t3"]
    assert reference.tests["t3"] == {"temperature": 1.0, "max_tokens": 20, "statistics": ["hamming-50", "first-word"]}


def test_statistics_list_follows_the_question_file_order(reference_config):
    reference = probe_runs.load(reference_config)
    assert reference.statistics() == [("t1", "t1", "one-word"), ("t3.p50", "t3", "hamming-50"), ("t3.fw", "t3", "first-word")]


def test_prompt_tokens_take_the_most_common_count_per_question(reference_config):
    reference = probe_runs.load(reference_config)
    assert reference.prompt_tokens() == {"t1-fruit": 12, "t3-rivers": 30}


def test_texts_group_answers_by_question_in_first_seen_order(reference_config):
    reference = probe_runs.load(reference_config)
    assert reference.run.texts() == {"t1-fruit": ["Pear", "Apple", "Pear"], "t3-rivers": [" Rivers run"]}
    assert reference.run.texts(limit=2) == {"t1-fruit": ["Pear"], "t3-rivers": [" Rivers run"]}


def test_source_facts_are_counted_from_the_data(reference_config):
    reference = probe_runs.load(reference_config)
    assert reference.source["answers"] == 4 and reference.source["host"] == "generic:api.maker.example"
    assert reference.reasoning is False and reference.seed == 7 and reference.kind == "maker-api"


def small_reference():
    run = Run("reference", [Answer("t1-a", "x", 5, {"x": -0.1}), Answer("t1-a", "y", 5, None)])
    return Reference(
        id="m.own", label="the published weights", kind="own-gpu", model="m", weights="sha256:abc",
        tests={"t1": {"temperature": 1.0, "max_tokens": 16, "statistics": ["one-word"]}},
        run=run, honest=[Run("h1", [Answer("t1-a", "x", 5, None)])], same_service=["own"], seed=3,
        reasoning=False, source={"host": "own machine", "answers": 2},
    )


def test_a_reference_survives_a_round_trip_through_its_folder(tmp_path):
    folder.save(small_reference(), tmp_path / "ref")
    loaded = folder.load(tmp_path / "ref")
    original = small_reference()
    assert loaded.run.answers == original.run.answers
    assert [(h.name, h.answers) for h in loaded.honest] == [("h1", original.honest[0].answers)]
    assert (loaded.id, loaded.kind, loaded.weights, loaded.tests, loaded.seed) == (
        original.id, original.kind, original.weights, original.tests, original.seed)


def test_an_own_gpu_reference_without_a_weights_hash_is_refused(tmp_path):
    folder.save(small_reference(), tmp_path / "ref")
    manifest = json.loads((tmp_path / "ref" / "reference.json").read_text())
    del manifest["weights"]
    (tmp_path / "ref" / "reference.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="weights"):
        folder.load(tmp_path / "ref")


def test_an_unknown_kind_is_refused(tmp_path):
    folder.save(small_reference(), tmp_path / "ref")
    manifest = json.loads((tmp_path / "ref" / "reference.json").read_text())
    manifest["kind"] = "guess"
    (tmp_path / "ref" / "reference.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="kind"):
        folder.load(tmp_path / "ref")


def test_a_mechanism_can_have_its_own_seed(reference_config, tmp_path):
    import dataclasses
    reference = probe_runs.load(dataclasses.replace(reference_config, seeds={"first-token": 1}))
    assert (reference.seed_for("first-token"), reference.seed_for("text-audit")) == (1, 7)
    folder.save(reference, tmp_path / "ref")
    loaded = folder.load(tmp_path / "ref")
    assert loaded.seed_for("first-token") == 1
    assert [(h.name, h.answers) for h in loaded.honest] == [("self1_maker", reference.honest[0].answers)]
