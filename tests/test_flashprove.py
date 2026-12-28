"""The program that has FlashProve 2's client look at a proof. The client here is a stand-in, since the real one is built by hand."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROGRAM = Path(__file__).resolve().parents[1] / "verifiers" / "flashprove-2"
# Stands in for Node with the client in it. It wants a file of commitments, refuses a proof that is about other weights than
# that file names, takes a reply for good when the proof says the same, and tells what it was called with.
NODE = """#!{python}
import json, os, sys
from pathlib import Path
at, words = sys.argv[1], sys.argv[2:]
asked = json.loads(Path(words[words.index("--requests") + 1]).read_text())
given = next(Path(w) for w in words if w.endswith("given"))
named = words[:words.index("--requests")]
pins = json.loads(Path(named[1]).read_text()) if len(named) == 3 else None
Path(os.environ["CALLED"]).write_text(json.dumps({{"words": words, "asked": asked, "pins": pins, "pins_at": named[1] if pins else ""}}))
def end(code, line):
    print(line); sys.exit(code)
if (given / "end").exists():
    code, _, line = (given / "end").read_text().partition(" ")
    end(int(code), line)
if pins is None:
    end(3, "NO VERDICT: give a home folder alone, or a verifier key's folder (it has no file pins) and the file of commitments")
print("verifier key e1cc31 the made-up example; its spec says what is proved\\nspec 702027\\nsafeguards 3d3489\\nmodel " + pins["weights"] + "\\nline 1: yes, exact")
if (given / "broken").exists():
    end(3, "NO VERDICT: the kit is damaged")
if "--toy" not in words and (given / "toy").exists():
    end(3, "NO VERDICT: the verifier key is a toy's or uncertified, which needs --toy")
if pins["weights"] != "47f8dd":
    end(1, "NO: of commit proofs and links the verifier says NO: the proof is about other commitments (src/once_proof.rs:79:5)")
good = (given / "proof").read_text().split() == [str(n) for n in asked["reply"]]
marks = ", toys allowed" if "--toy" in words else ""
end(0 if good else 1, f"PASSED (its programs taken on trust{{marks}})" if good else "NO: of the batch the verifier says NO: a path does not lead to its root")
"""
MINE = {"weights": "47f8dd", "safeguard": "3d3489"}


@pytest.fixture
def run(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    node = tmp_path / "bin" / "node"
    node.write_text(NODE.format(python=sys.executable))
    node.chmod(0o755)
    (tmp_path / "client" / "tests").mkdir(parents=True)
    (tmp_path / "client" / "tests" / "page.mjs").touch()
    folder = tmp_path / "one"
    (folder / "given").mkdir(parents=True)
    (folder / "kit").mkdir()
    (folder / "given" / "proof").write_text("4 2")
    (folder / "question.txt").write_text("5 7 9\n")
    (folder / "answer.txt").write_text("4 2\n")
    (folder / "requests").write_text(json.dumps({"prompt": [1], "reply": [1], "seed": "11", "temperature": 0, "limit": 4}))
    (folder / "about.json").write_text(json.dumps({"question": "question.txt", "answer": "answer.txt", "toy": True}))
    (tmp_path / "mine").write_text(json.dumps(MINE))
    env = {"PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "FLASHPROVE_2": str(tmp_path / "client"), "CALLED": str(tmp_path / "called"), "HOME": str(tmp_path)}

    def call(*more, trusted=tmp_path / "mine", **changed):
        words = [*map(str, more), *(["--trusted", str(trusted)] if trusted else [])]
        ran = subprocess.run([sys.executable, str(PROGRAM), str(folder), *words], env={**env, **changed}, capture_output=True, text=True)
        return ran.returncode, json.loads(ran.stdout.splitlines()[-1])

    call.folder, call.at, call.env = folder, tmp_path, env
    call.called = lambda: json.loads((tmp_path / "called").read_text())
    return call


def test_a_proof_that_holds(run):
    status, said = run()
    assert status == 0 and said["verified"] is True and said["reason"] == "PASSED (its programs taken on trust)" and said["model"] == "47f8dd"
    assert (said["pins"], said["weak"], said["code"]) == ("buyer", [], 0) and "found" not in said
    called = run.called()
    assert called["asked"] == {"prompt": [5, 7, 9], "reply": [4, 2], "seed": "11", "temperature": 0, "limit": 4}, "what the files say counts"
    assert "--alone" in called["words"] and "--toy" not in called["words"]


def test_what_the_buyer_trusts_is_the_clients_file_of_commitments_and_the_folders_own_is_not_read(run):
    (run.folder / "ids").write_text(json.dumps({"weights": "aa00aa"}))
    status, said = run()
    assert status == 0 and said["pins"] == "buyer" and run.called()["pins"] == MINE and str(run.folder) not in run.called()["pins_at"]


def test_the_file_of_trusted_fingerprints_can_be_named_from_where_the_program_is_called(run):
    """The client runs in a folder of its own, so a name that is no whole path has to be made one before it is handed on."""
    ran = subprocess.run([sys.executable, str(PROGRAM), str(run.folder), "--trusted", "mine"], env=run.env, cwd=run.at, capture_output=True, text=True)
    said = json.loads(ran.stdout.splitlines()[-1])
    assert ran.returncode == 0 and said["verified"] is True and said["pins"] == "buyer" and run.called()["pins"] == MINE


def test_without_it_the_folders_own_file_is_used_and_the_result_says_so(run):
    status, said = run(trusted=None)
    assert status == 3 and said["verified"] is None and said["pins"] == "host" and "the file of commitments" in said["reason"]
    (run.folder / "ids").write_text(json.dumps(MINE))
    status, said = run(trusted=None)
    assert status == 0 and said["verified"] is True and said["pins"] == "host" and run.called()["pins_at"] == str(run.folder / "ids")


def test_a_toy_is_taken_only_when_the_buyer_allows_toys(run):
    """The folder is the host's, so its own word that it holds a toy switches nothing on."""
    (run.folder / "given" / "toy").touch()
    status, said = run()
    assert status == 3 and said["verified"] is None and "needs --toy" in said["reason"] and "--toy" not in run.called()["words"]
    status, said = run("--toys")
    assert status == 0 and said["verified"] is True and said["weak"] == ["toys allowed"] and "--toy" in run.called()["words"]


@pytest.mark.parametrize("marks, weak", [
    ("an unlisted verifier key: not shown sound until Lean keeps it, without the proved verifier", ["not shown sound", "without the proved verifier"]),
    ("with the proved verifier on all proofs, the commit proofs alone, without Lean", ["the commit proofs alone"]),
    ("the safeguard on trust, its programs taken on trust, its theorem leaves out toys, one by one", [])])
def test_what_keeps_a_pass_from_counting_is_named(run, marks, weak):
    (run.folder / "given" / "end").write_text(f"0 PASSED ({marks})")
    status, said = run()
    assert status == 0 and said["verified"] is True and said["weak"] == weak and said["reason"] == f"PASSED ({marks})", "the line is handed on whole"


def test_a_sampled_answer_is_weak_since_its_seed_is_the_hosts(run):
    (run.folder / "requests").write_text(json.dumps({"seed": "11", "temperature": 256, "limit": 4}))
    assert run()[1]["weak"] == ["the host chose the seed of a sampled response"]


def test_the_clients_own_lines_on_what_it_verified_against_are_handed_on(run):
    assert run()[1]["lines"] == {"verifier key": "e1cc31 the made-up example; its spec says what is proved", "spec": "702027", "model": "47f8dd"}


def test_another_answer_and_another_proof_do_not_hold(run):
    (run.at / "other").write_text("4 3")
    for name in ("--answer", "--proof"):
        status, said = run(name, run.at / "other")
        assert status == 1 and said["verified"] is False and said["code"] == 1 and "NO: of the batch" in said["reason"]
    assert (run.folder / "given" / "proof").read_text() == "4 2"
    (run.at / "other").write_text("four")
    status, said = run("--answer", run.at / "other")
    assert status == 3 and said["verified"] is None and "no token number" in said["reason"], "the client was not asked, so no proof failed"


def test_a_proof_about_other_weights_than_the_trusted_ones_is_refused_and_is_no_failed_proof(run):
    (run.at / "mine").write_text(json.dumps({"weights": "aa00aa"}))
    status, said = run()
    assert status == 3 and said["verified"] is None and said["found"] == "other" and said["code"] == 1 and "about other commitments" in said["reason"]


@pytest.mark.parametrize("code, line, found, words", [
    (2, "NOT PASSED (one by one)", "not-passed", "accuses nobody"), (4, "ALARM (one by one)", "alarm", "far past its bar"),
    (6, "CONSISTENT, too few to judge (one by one)", "consistent", "a group of 30 responses"), (5, "PENDING", None, "still due"),
    (3, "NO VERDICT: the kit is damaged", None, "NO VERDICT: the kit is damaged")])
def test_each_way_the_client_can_end_has_words_of_its_own(run, code, line, found, words):
    (run.folder / "given" / "end").write_text(f"{code} {line}")
    status, said = run()
    assert status == 3 and said["verified"] is None and said.get("found") == found and said["code"] == code
    assert words in said["reason"] and said["reason"].endswith(line), "the client's own line is handed on whole"


@pytest.mark.parametrize("code, line", [(1, "Error: Cannot find module"), (1, "NOT PASSED"), (1, "NO VERDICT: the kit is damaged"), (1, ""),
                                        (0, "CONSISTENT, too few to judge"), (0, ""), (6, "PASSED"), (9, "PASSED"), (70, "NO: a path does not lead to its root")])
def test_a_status_that_does_not_fit_the_last_line_is_no_verdict(run, code, line):
    """A client that broke ends with 1 as well, and that is no proof that failed."""
    (run.folder / "given" / "end").write_text(f"{code} {line}")
    status, said = run()
    assert status == 3 and said["verified"] is None and "found" not in said and f"status {code}" in said["reason"]


def test_a_client_that_cannot_tell_is_not_taken_for_a_no(run):
    (run.folder / "given" / "broken").touch()
    status, said = run()
    assert status == 3 and said["verified"] is None and "the kit is damaged" in said["reason"]


def test_a_client_that_is_not_there_is_told(run):
    status, said = run(FLASHPROVE_2=str(run.at / "nowhere"))
    assert status == 3 and said["verified"] is None and "is not in" in said["reason"]
