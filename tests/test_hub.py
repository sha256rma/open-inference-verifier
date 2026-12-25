"""The official files of a model, read from a stand-in for the hub in the shape the real one answers in."""
import hashlib
import subprocess
import sys
import types
from pathlib import Path

import pytest

import oiv
import repo_rules
from oiv import hub

COMMIT = "7ae5" * 10
ONE, TWO, THREE = "1f" * 32, "2e" * 32, "3d" * 32


def small(path: str, size: int = 300) -> dict:
    """A file kept in git itself. The hub gives its blob id and no sha256."""
    return {"rfilename": path, "blobId": hashlib.sha1(path.encode()).hexdigest(), "size": size}


def large(path: str, sha256: str, size: int = 988_097_824) -> dict:
    """A file kept in Git LFS, which carries the sha256 of its bytes. Its blob id is the one of the pointer in git."""
    return {**small(path, size), "lfs": {"sha256": sha256, "size": size, "pointerSize": 134}}


def listing(*files: dict, **changes) -> dict:
    return {"_id": "0" * 24, "id": "vendor/model-x", "modelId": "vendor/model-x", "sha": COMMIT, "private": False, "gated": False,
            "hashAlgorithm": "sha1", "siblings": list(files), **changes}


WHOLE = (small(".gitattributes"), small("LICENSE"), small("README.md"), small("config.json"), small("generation_config.json"),
         small("merges.txt", 1_671_839), large("model-00002-of-00002.safetensors", TWO), large("model-00001-of-00002.safetensors", ONE),
         small("model.safetensors.index.json"), small("tokenizer.json", 7_031_645), small("tokenizer_config.json"), small("vocab.json"))


class WireError(Exception):
    def __init__(self, status: int, kind: str = "refused", detail: str = ""):
        super().__init__("The service refused the request.")
        self.status, self.kind, self.detail = status, kind, detail


@pytest.fixture
def wire(monkeypatch):
    """A stand-in for the one module that opens connections. It gives `answer`, or raises it, and notes what was asked."""
    stand_in = types.ModuleType("oiv.wire")
    stand_in.WireError, stand_in.answer, stand_in.asked = WireError, listing(*WHOLE), []

    def get_json(url, key=None, timeout=30, limit=20_000_000):
        stand_in.asked.append((url, key))
        if isinstance(stand_in.answer, Exception):
            raise stand_in.answer
        return stand_in.answer

    stand_in.get_json = get_json
    monkeypatch.setitem(sys.modules, "oiv.wire", stand_in)
    monkeypatch.setattr(oiv, "wire", stand_in, raising=False)
    return stand_in


def paths(official) -> list[str]:
    return [file["path"] for file in official.files]


def test_the_weight_files_and_the_tokenizer_files_of_a_model_are_listed_in_order(wire):
    official = hub.official("vendor/model-x")
    assert wire.asked == [("https://huggingface.co/api/models/vendor/model-x/revision/main?blobs=true", None)]
    assert (official.repo, official.revision) == ("vendor/model-x", COMMIT)
    assert paths(official) == ["merges.txt", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors",
                               "tokenizer.json", "tokenizer_config.json", "vocab.json"]


def test_a_file_says_if_the_hub_gave_the_hash_of_its_bytes_or_only_its_git_blob_id(wire):
    files = {file["path"]: file for file in hub.official("vendor/model-x").files}
    assert files["model-00001-of-00002.safetensors"] == {
        "path": "model-00001-of-00002.safetensors", "size": 988_097_824, "sha256": ONE, "git_blob": None}
    assert files["tokenizer.json"] == {
        "path": "tokenizer.json", "size": 7_031_645, "sha256": None, "git_blob": hashlib.sha1(b"tokenizer.json").hexdigest()}


def test_a_tokenizer_file_kept_in_lfs_carries_a_sha256_too(wire):
    wire.answer = listing(large("model.safetensors", ONE), large("tokenizer.model", TWO, 2_183_982))
    assert [(f["path"], f["sha256"]) for f in hub.official("vendor/model-x").files] == [("model.safetensors", ONE), ("tokenizer.model", TWO)]


def test_every_kind_of_weight_file_is_taken_and_what_training_left_behind_is_not(wire):
    wire.answer = listing(
        large("model.Q4_K_M.gguf", ONE), large("pytorch_model.bin", TWO), large("parts/model.safetensors", THREE),
        large("training_args.bin", THREE), large("optimizer.bin", THREE), large("onnx/decoder_model.onnx", THREE),
        large("tf_model.h5", THREE), small("notes.txt"), small("model.tiktoken"), small("chat_template.jinja"))
    assert paths(hub.official("vendor/model-x")) == [
        "chat_template.jinja", "model.Q4_K_M.gguf", "model.tiktoken", "parts/model.safetensors", "pytorch_model.bin"]


@pytest.mark.parametrize("revision, written", [
    (None, "main"), ("v1.0", "v1.0"), (COMMIT, COMMIT), ("refs/pr/1", "refs%2Fpr%2F1"),
])
def test_a_version_is_asked_for_by_branch_tag_or_commit_and_the_commit_served_is_kept(wire, revision, written):
    official = hub.official("vendor/model-x", revision)
    assert wire.asked[0][0] == f"https://huggingface.co/api/models/vendor/model-x/revision/{written}?blobs=true"
    assert official.revision == COMMIT


@pytest.mark.parametrize("repo", ["model-x", "", "vendor/", "/model-x", "vendor/model-x/tree", "vendor/model x", "vendor/model?x=1",
                                  "../model-x", "vendor/..", "vendor/model#x", "https://hub.example/vendor/model-x", None, 7])
def test_a_name_that_is_not_an_owner_and_a_model_is_refused_before_anything_is_asked(wire, repo):
    with pytest.raises(hub.HubError, match="vendor/model-x"):
        hub.official(repo)
    assert wire.asked == []


@pytest.mark.parametrize("revision", ["", "main?x=1", "a b", "../main", "x" * 300, "main#1", 7])
def test_a_version_that_could_not_be_one_is_refused_before_anything_is_asked(wire, revision):
    with pytest.raises(hub.HubError, match="The hub can hold no version of vendor/model-x with that name. Name a branch, a tag or a commit."):
        hub.official("vendor/model-x", revision)
    assert wire.asked == []


def test_a_model_the_hub_does_not_show_to_everyone_is_told_apart_from_a_wrong_key(wire):
    # The hub answers 401 for a name nobody has, as it does for a private model. No key was sent, so none was wrong.
    wire.answer = WireError(401, "key")
    with pytest.raises(hub.HubError) as refused:
        hub.official("vendor/no-such-model")
    assert "vendor/no-such-model" in str(refused.value) and "key" not in str(refused.value)
    assert refused.value.__cause__ is None


def test_a_version_the_model_does_not_have_is_named(wire):
    wire.answer = WireError(404)
    with pytest.raises(hub.HubError, match="no-such-branch"):
        hub.official("vendor/model-x", "no-such-branch")


def test_trouble_on_the_way_is_passed_on_as_the_wire_words_it(wire):
    wire.answer = WireError(503, "down")
    with pytest.raises(WireError, match="refused the request"):
        hub.official("vendor/model-x")


@pytest.mark.parametrize("answer", [
    [], "text", {}, listing(sha=None), listing(sha="main"), {"sha": COMMIT}, listing(siblings={"a": 1}), listing(siblings=None),
])
def test_an_answer_of_another_shape_is_refused_in_one_line(wire, answer):
    wire.answer = answer
    with pytest.raises(hub.HubError) as refused:
        hub.official("vendor/model-x")
    assert "vendor/model-x" in str(refused.value) and "\n" not in str(refused.value)


def test_entries_of_another_shape_are_passed_over_and_a_hash_that_is_none_is_not_kept(wire):
    wire.answer = listing(5, {"rfilename": 7}, {"size": 3}, {**large("model.safetensors", "not a hash"), "blobId": None, "size": "big"},
                          {**small("tokenizer.json"), "lfs": "pointer"}, large("MODEL-B.SAFETENSORS", ONE.upper()))
    assert hub.official("vendor/model-x").files == [
        {"path": "MODEL-B.SAFETENSORS", "size": 988_097_824, "sha256": ONE, "git_blob": None},
        {"path": "model.safetensors", "size": None, "sha256": None, "git_blob": None},
        {"path": "tokenizer.json", "size": 300, "sha256": None, "git_blob": hashlib.sha1(b"tokenizer.json").hexdigest()}]


# the fingerprint --------------------------------------------------------------------------
def test_the_fingerprint_is_taken_over_the_sorted_hashes_and_paths_of_the_weight_files(wire):
    lines = sorted([f"{TWO}  model-00002-of-00002.safetensors", f"{ONE}  model-00001-of-00002.safetensors"])
    assert hub.fingerprint(hub.official("vendor/model-x")) == hashlib.sha256("".join(line + "\n" for line in lines).encode()).hexdigest()


def test_the_fingerprint_is_what_common_tools_print_for_the_same_files_in_a_folder(wire, tmp_path):
    held = {"model-00001-of-00002.safetensors": b"first half", "model-00002-of-00002.safetensors": b"second half"}
    for name, content in held.items():
        (tmp_path / name).write_bytes(content)
    wire.answer = listing(*(large(name, hashlib.sha256(content).hexdigest(), len(content)) for name, content in held.items()))
    try:
        printed = subprocess.run(["sh", "-c", "shasum -a 256 *.safetensors | LC_ALL=C sort | shasum -a 256"], cwd=tmp_path,
                                 capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("this machine has no shasum")
    assert hub.fingerprint(hub.official("vendor/model-x")) == printed.split()[0]


def test_the_fingerprint_follows_the_weights_and_not_the_order_or_the_tokenizer(wire):
    first = hub.fingerprint(hub.official("vendor/model-x"))
    wire.answer = listing(*reversed(WHOLE[:-1]))
    assert hub.fingerprint(hub.official("vendor/model-x")) == first
    wire.answer = listing(*(large(f["rfilename"], THREE) if f["rfilename"].startswith("model-00002") else f for f in WHOLE))
    assert hub.fingerprint(hub.official("vendor/model-x")) != first
    wire.answer = listing(*(large("model-00003-of-00002.safetensors", TWO) if f["rfilename"].startswith("model-00002") else f for f in WHOLE))
    assert hub.fingerprint(hub.official("vendor/model-x")) != first


def test_a_model_whose_weights_have_no_hash_has_no_fingerprint(wire):
    wire.answer = listing(large("model-1.safetensors", ONE), small("model-2.safetensors"))
    with pytest.raises(hub.HubError, match="model-2.safetensors"):
        hub.fingerprint(hub.official("vendor/model-x"))
    wire.answer = listing(small("tokenizer.json"))
    with pytest.raises(hub.HubError, match="no weight file"):
        hub.fingerprint(hub.official("vendor/model-x"))


def test_the_module_opens_no_connection_of_its_own():
    assert repo_rules.network_imports(Path(hub.__file__)) == []
