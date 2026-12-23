"""A run is known by its answers, wherever its file sits."""
import json
from pathlib import Path

import pytest

from conftest import build_audit_world
from helpers import Maker, make_reference, texts
from oiv.config import ConfigError
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import TextAudit
from oiv.pipeline import Workspace, load_reference
from oiv.references import folder
from oiv.references.model import Answer, Run, answers_digest


def test_two_runs_with_the_same_answers_in_the_same_order_have_one_digest():
    answers = Maker().answers(4, seed=5)
    here, there = Run("ref/maker", list(answers), Path("/data/ref/maker.jsonl")), Run("reference", list(answers), None)
    assert here.digest == there.digest and len(here.digest) == 64


def test_a_changed_answer_a_changed_question_or_another_order_gives_another_digest():
    base = [Answer("t1-fruit", "Pear"), Answer("t1-tool", "Rake")]
    digest = Run("a", base).digest
    assert Run("a", [Answer("t1-fruit", "Pear "), Answer("t1-tool", "Rake")]).digest != digest
    assert Run("a", [Answer("t1-tool", "Pear"), Answer("t1-tool", "Rake")]).digest != digest
    assert Run("a", list(reversed(base))).digest != digest
    assert Run("a", base[:1]).digest != digest


def test_the_digest_reads_questions_and_answers_and_nothing_else():
    plain = Run("a", [Answer("t1-fruit", "Pear")])
    full = Run("b", [Answer("t1-fruit", "Pear", prompt_tokens=12, first_token={"Pe": -0.1})], Path("/elsewhere/x.jsonl"))
    assert plain.digest == full.digest == answers_digest([("t1-fruit", "Pear")])


def test_answers_that_would_run_together_are_kept_apart():
    assert answers_digest([("q", "ab"), ("q", "c")]) != answers_digest([("q", "a"), ("q", "bc")])
    assert answers_digest([("q1", "a")]) != answers_digest([("q", "1a")])
    assert answers_digest([("q", "half an emoji \ud83d")]) != answers_digest([("q", "half an emoji ")])


def test_a_reference_saved_as_a_folder_and_read_back_keeps_every_digest(tmp_path):
    reference = make_reference()
    folder.save(reference, tmp_path / "ref")
    back = folder.load(tmp_path / "ref")
    assert back.run.digest == reference.run.digest
    assert sorted(run.digest for run in back.honest) == sorted(run.digest for run in reference.honest)
    assert back.run.path != reference.run.path


# mechanisms leave a session out of its own baseline by its answers ----------------------
def test_the_text_audit_leaves_out_the_honest_run_with_the_sessions_own_answers(tmp_path):
    reference = make_reference()
    folder.save(reference, tmp_path / "ref")
    audit, own = TextAudit(folder.load(tmp_path / "ref")), reference.honest[0]
    with_all = audit.score(own.texts(), baseline="honest")
    without = audit.score(own.texts(), baseline="honest", exclude=own.digest)
    assert (with_all.detail["baseline_runs"], without.detail["baseline_runs"]) == (3, 2)
    assert audit.score(texts(Maker().answers(8, seed=77)), baseline="honest", exclude=Run("x", Maker().answers(8, seed=77)).digest
                       ).detail["baseline_runs"] == 3


def test_first_token_leaves_out_the_honest_run_with_the_sessions_own_answers(tmp_path):
    reference = make_reference()
    folder.save(reference, tmp_path / "ref")
    mechanism, own = FirstToken(folder.load(tmp_path / "ref")), reference.honest[1]
    requests: dict = {}
    for answer in own.answers:
        requests.setdefault(answer.question, []).append(answer.first_token)
    assert len(mechanism.score(requests).detail["honest"]) == 3
    assert len(mechanism.score(requests, exclude=own.digest).detail["honest"]) == 2


# a reference handed out as a folder, through the pipeline ---------------------------------
def entry(root, **lines):
    text = (root / "config.toml").read_text(encoding="utf-8")
    head = text[:text.index("[[reference]]")].replace(f'cache = "{root}/cache"', f'cache = "{root}/cache-fetched"')
    stated = {"id": "model-x.maker", "model": "model-x", "adapter": "folder", "path": f"{root}/fetched/model-x.maker", **lines}
    return head + "[[reference]]\n" + "".join(f"{key} = {json.dumps(value)}\n" for key, value in stated.items())


@pytest.fixture(scope="module")
def fetched_world(tmp_path_factory):
    """The made-up audit with its reference also saved as a folder, the way a reference service hands one out."""
    root = build_audit_world(tmp_path_factory.mktemp("identity"))
    in_place = Workspace.open(root / "config.toml")
    in_place.run(workers=0)
    reference = load_reference(in_place.config.references[0])
    reference.honest = [Run(f"honest-{i + 1}", run.answers, None) for i, run in enumerate(reference.honest)]
    reference.source = {"answers": reference.source["answers"]}
    folder.save(reference, root / "fetched" / reference.id)
    return root, in_place


@pytest.fixture(scope="module")
def two(fetched_world):
    root, in_place = fetched_world
    (root / "fetched.toml").write_text(entry(root), encoding="utf-8")
    fetched = Workspace.open(root / "fetched.toml")
    fetched.run(workers=0)
    return in_place, fetched


def find(workspace, tag, route):
    (session,) = [s for s in workspace.sessions if s.tag == tag and s.route == route]
    return workspace.outcomes[session.id]


def test_a_folder_states_its_own_label_kind_and_service_when_the_config_leaves_them_out(two):
    (reference,) = two[1].references
    assert (reference.label, reference.kind, reference.weights) == ("Maker's service", "maker-api", None)
    assert reference.same_service == ("generic:api.maker.example", "hub:Maker")


def test_the_session_with_a_folder_references_own_answers_is_the_reference(two):
    outcome = find(two[1], "ref", "wl_node_maker")
    assert outcome.verdict.text == "This session is the reference" and outcome.firings == []


def test_an_honest_run_is_left_out_of_its_own_baseline_when_the_reference_is_a_folder(two):
    audit = [f for f in find(two[1], "self3", "wl_node_maker").firings if f.mechanism == "text-audit"][-1]
    assert audit.detail["baseline_runs"] == 4
    other = [f for f in find(two[1], "audit1", "wl_node_same3").firings if f.mechanism == "text-audit"][-1]
    assert other.detail["baseline_runs"] == 5


def test_a_folder_reference_gives_every_session_the_readings_the_files_in_place_give(two):
    in_place, fetched = two
    key = lambda s: (s.tag, s.route)
    raw = lambda o: [(f.rule, f.count_first, f.count_last, f.outcome, f.value, f.mark, f.db, f.same, f.other) for f in o.firings]
    theirs = {key(o.session): o for o in fetched.outcomes.values()}
    assert len(theirs) == len(in_place.outcomes) == 30
    for outcome in in_place.outcomes.values():
        other = theirs[key(outcome.session)]
        assert (other.role, other.verdict.text, other.db) == (outcome.role, outcome.verdict.text, outcome.db), key(outcome.session)
        assert raw(other) == raw(outcome), key(outcome.session)


def refused(root, tmp_path, **lines):
    (tmp_path / "config.toml").write_text(entry(root, **lines).replace("cache-fetched", f"cache-{tmp_path.name}"), encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        Workspace.open(tmp_path / "config.toml")
    return str(error.value)


def test_a_config_that_calls_a_makers_answers_a_run_of_named_weights_is_refused(fetched_world, tmp_path):
    words = refused(fetched_world[0], tmp_path, kind="own-gpu", weights="sha256:" + "ab" * 32)
    assert "model-x.maker" in words and "kind" in words and "own-gpu" in words and "maker-api" in words
    assert str(fetched_world[0] / "fetched" / "model-x.maker") in words


def test_a_config_that_names_other_weights_or_another_model_than_the_folder_is_refused(fetched_world, tmp_path):
    assert "weights" in refused(fetched_world[0], tmp_path, weights="sha256:" + "cd" * 32)
    (tmp_path / "again").mkdir()
    assert "model" in refused(fetched_world[0], tmp_path / "again", model="model-y")


def test_a_config_may_give_a_folder_its_own_label_and_its_own_list_of_provider_names(fetched_world, tmp_path):
    root = fetched_world[0]
    (tmp_path / "config.toml").write_text(
        entry(root, label="The maker", kind="maker-api", same_service=["hub:Maker"]).replace("cache-fetched", "cache-own"), encoding="utf-8")
    (reference,) = Workspace.open(tmp_path / "config.toml").references
    assert (reference.label, reference.kind, reference.same_service) == ("The maker", "maker-api", ("hub:Maker",))


def test_a_copy_of_an_honest_run_under_another_name_is_left_out_of_its_own_baseline(tmp_path):
    """The file's place and name play no part, so a copy is known as the run it is."""
    import shutil
    root = build_audit_world(tmp_path)
    (root / "runs" / "copy").mkdir()
    shutil.copy(root / "runs" / "self3" / "wl_node_maker.jsonl", root / "runs" / "copy" / "wl_node_elsewhere.jsonl")
    workspace = Workspace.open(root / "config.toml")
    workspace.run(workers=0)
    audit = [f for f in find(workspace, "copy", "wl_node_elsewhere").firings if f.mechanism == "text-audit"][-1]
    assert audit.detail["baseline_runs"] == 4


def test_a_copy_of_the_references_own_run_is_the_reference_too(tmp_path):
    import shutil
    root = build_audit_world(tmp_path)
    (root / "runs" / "copy").mkdir()
    shutil.copy(root / "runs" / "ref" / "wl_node_maker.jsonl", root / "runs" / "copy" / "wl_node_maker.jsonl")
    workspace = Workspace.open(root / "config.toml")
    assert find(workspace, "copy", "wl_node_maker").verdict.text == "This session is the reference"
    assert find(workspace, "ref", "wl_node_maker").verdict.text == "This session is the reference"


def test_a_session_with_no_answers_is_never_taken_for_a_reference_with_none(tmp_path):
    from conftest import line, write_jsonl
    root = build_audit_world(tmp_path)
    write_jsonl(root / "runs" / "empty" / "wl_node_other1.jsonl", [line("t1-fruit", "", status=502, ts=5.0)])
    write_jsonl(root / "runs" / "ref" / "wl_node_maker.jsonl", [line("t1-fruit", "", status=502, ts=1.0)])
    workspace = Workspace.open(root / "config.toml")
    assert find(workspace, "empty", "wl_node_other1").verdict.text != "This session is the reference"


# half of a two-part character ------------------------------------------------------------
def test_an_answer_holds_whole_text_whoever_read_it():
    assert Answer("t1-fruit", "half \ud83d here").text == "half \ufffd here"
    assert Answer("q\udc00", "x").question == "q\ufffd"
    assert Answer("t1-fruit", "whole \U0001f600 here").text == "whole \U0001f600 here"
    assert Answer(None, "x").question is None


def test_a_folder_whose_answers_hold_half_a_character_has_the_digest_of_the_session_copy(tmp_path):
    from conftest import line, write_jsonl
    from oiv.config import Source
    from oiv.sessions.probe_runs import discover
    (tmp_path / "ref" / "honest").mkdir(parents=True)
    (tmp_path / "ref" / "reference.json").write_text(json.dumps({
        "format": "oiv-reference/1", "id": "r", "kind": "maker-api", "model": "m",
        "tests": {"t1": {"temperature": 1.0, "max_tokens": 16, "statistics": ["one-word"]}}}), encoding="utf-8")
    (tmp_path / "ref" / "answers.jsonl").write_text('{"q": "t1-fruit", "a": "Pear \\ud83d"}\n{"q": "t1-fruit", "a": "Apple"}\n', encoding="utf-8")
    (tmp_path / "runs" / "a").mkdir(parents=True)
    (tmp_path / "runs" / "a" / "x.jsonl").write_text(
        '{"q": "t1-fruit", "a": "Pear \\ud83d", "status": 200, "ts": 1.0, "t": "t1"}\n'
        '{"q": "t1-fruit", "a": "Apple", "status": 200, "ts": 2.0, "t": "t1"}\n', encoding="utf-8")
    (session,) = discover(Source(name="past", runs=tmp_path / "runs"))
    reference = folder.load(tmp_path / "ref")
    assert session.digest == reference.run.digest
    folder.save(reference, tmp_path / "again")
    assert folder.load(tmp_path / "again").run.digest == reference.run.digest


def test_the_command_refuses_a_disagreeing_entry_in_one_sentence(fetched_world, tmp_path, capsys):
    from oiv.cli import main
    text = entry(fetched_world[0], kind="own-gpu", weights="sha256:" + "ab" * 32).replace("cache-fetched", "cache-cli")
    (tmp_path / "config.toml").write_text(text, encoding="utf-8")
    assert main(["replay", "--config", str(tmp_path / "config.toml")]) == 2
    printed = capsys.readouterr().err
    assert printed.count("\n") == 1 and printed.endswith("or make it match.\n") and ".." not in printed.replace(str(tmp_path), "")
    assert "Traceback" not in printed
