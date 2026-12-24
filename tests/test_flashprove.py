"""The program that has FlashProve 2's client look at a proof. The client here is a stand-in, since the real one is built by hand."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROGRAM = Path(__file__).resolve().parents[1] / "verifiers" / "flashprove-2"
# Stands in for Node with the client in it. It takes a reply for good when the proof says the same, and tells what it was called with.
NODE = """#!{python}
import json, os, sys
from pathlib import Path
at, words = sys.argv[1], sys.argv[2:]
asked = json.loads(Path(words[words.index("--requests") + 1]).read_text())
given = next(Path(w) for w in words if w.endswith("given"))
Path(os.environ["CALLED"]).write_text(json.dumps({{"words": words, "asked": asked}}))
print("model 47f8dd\\nline 1: yes, exact")
if (given / "broken").exists():
    print("NO VERDICT: the kit is damaged"); sys.exit(3)
good = (given / "proof").read_text().split() == [str(n) for n in asked["reply"]]
print("PASSED (its programs taken on trust)" if good else "NO: a path does not lead to its root")
sys.exit(0 if good else 1)
"""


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
    env = {"PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "FLASHPROVE_2": str(tmp_path / "client"), "CALLED": str(tmp_path / "called"), "HOME": str(tmp_path)}

    def call(*more, **changed):
        ran = subprocess.run([sys.executable, str(PROGRAM), str(folder), *map(str, more)], env={**env, **changed}, capture_output=True, text=True)
        return ran.returncode, json.loads(ran.stdout.splitlines()[-1])

    call.folder, call.at = folder, tmp_path
    return call


def test_a_proof_that_holds(run):
    status, said = run()
    assert status == 0 and said["verified"] is True and said["reason"] == "PASSED (its programs taken on trust)" and said["model"] == "47f8dd"
    called = json.loads((run.at / "called").read_text())
    assert called["asked"] == {"prompt": [5, 7, 9], "reply": [4, 2], "seed": "11", "temperature": 0, "limit": 4}, "what the files say counts"
    assert "--alone" in called["words"] and "--toy" in called["words"]


def test_a_model_that_is_no_toy_is_not_let_off_as_one(run):
    (run.folder / "about.json").write_text(json.dumps({"question": "question.txt", "answer": "answer.txt"}))
    run()
    assert "--toy" not in json.loads((run.at / "called").read_text())["words"]


def test_another_answer_and_another_proof_do_not_hold(run):
    (run.at / "other").write_text("4 3")
    for name in ("--answer", "--proof"):
        status, said = run(name, run.at / "other")
        assert status == 1 and said["verified"] is False and said["reason"].startswith("NO:")
    assert (run.folder / "given" / "proof").read_text() == "4 2"
    (run.at / "other").write_text("four")
    assert run("--answer", run.at / "other")[0] == 1


def test_a_client_that_cannot_tell_is_not_taken_for_a_no(run):
    (run.folder / "given" / "broken").touch()
    status, said = run()
    assert status == 3 and said["verified"] is None and "the kit is damaged" in said["reason"]


def test_a_client_that_is_not_there_is_told(run):
    status, said = run(FLASHPROVE_2=str(run.at / "nowhere"))
    assert status == 3 and said["verified"] is None and "is not in" in said["reason"]
