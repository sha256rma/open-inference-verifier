"""Answers that came with a proof, and the program that verifies it."""
import json
import stat
import sys

import pytest

from oiv.config import Source
from oiv.sessions import proofs
from oiv.sessions.proofs import NotVerified, discover, load, verify

# Holds a proof to be good when it is the answer written backwards, which is all a test needs.
VERIFIER = """#!{python}
import json, sys, time
from pathlib import Path

folder = Path(sys.argv[1])
paths = {{"--answer": folder / "answer.txt", "--proof": folder / "proof.bin"}}
for name, value in zip(sys.argv[2::2], sys.argv[3::2]):
    paths[name] = Path(value)
answer, proof = paths["--answer"].read_bytes(), paths["--proof"].read_bytes()
if (folder / "slow").exists():
    time.sleep(30)
if (folder / "noisy").exists():
    print("this is no answer")
    sys.exit(3)
good = proof == answer[::-1]
weights = folder / "weights"  # a file that says which weights the proof is about, as a real verifier reads it out of the proof
about = {{"model": weights.read_text().strip()}} if weights.exists() else {{}}
print(json.dumps({{"verified": good, "reason": "the proof holds" if good else "the proof does not hold", "proof_ms": 4.5, **about}}))
sys.exit(0 if good else 2)
"""


@pytest.fixture
def world(tmp_path):
    program = tmp_path / "bin" / "verify"
    program.parent.mkdir()
    program.write_text(VERIFIER.format(python=sys.executable))
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    folder = tmp_path / "proofs" / "first"
    folder.mkdir(parents=True)
    (folder / "question.txt").write_text("Name one fruit.")
    (folder / "answer.txt").write_text("A ripe pear")
    (folder / "proof.bin").write_bytes("A ripe pear".encode()[::-1])
    (folder / "about.json").write_text(json.dumps({
        "format": "oiv-proof/1", "title": "One answer with a proof", "host": "Alpha", "model": "vendor/model-x", "asked": 1000.0,
        "question": "question.txt", "answer": "answer.txt", "proof": "proof.bin", "made_with": "Example Prover 1.0", "seconds_to_prove": 12.5,
        "note": "It shows how a proof is verified."}))
    return tmp_path


def source(world, **changes):
    return Source(**{"name": "proved", "runs": world / "proofs", "adapter": "proofs", "verifier": world / "bin" / "verify", **changes})


def test_each_folder_is_a_session(world):
    (session,) = discover(source(world))
    assert (session.kind, session.title, session.claimed_model, session.started) == ("proof", "One answer with a proof", "vendor/model-x", 1000.0)
    assert (session.turns, session.ok, session.error) == (1, 1, None) and session.provider == "Alpha"
    kept = load(session)
    assert (kept.question, kept.answer) == ("Name one fruit.", "A ripe pear") and kept.made_with == "Example Prover 1.0"
    assert kept.note == "It shows how a proof is verified." and kept.bytes == 11 and kept.seconds == 12.5


def test_the_model_is_the_one_the_config_names_and_not_the_one_the_folder_claims(world):
    """The folder comes from the host, and the config from whoever verifies."""
    (session,) = discover(source(world, model="mine/model-y"))
    assert session.claimed_model == "mine/model-y"


def test_a_folder_that_cannot_be_read_stays_in_the_list(world):
    (world / "proofs" / "second").mkdir()
    (world / "proofs" / "second" / "about.json").write_text("{")
    (world / "proofs" / "other").mkdir()
    found = {s.path.name: s for s in discover(source(world))}
    assert set(found) == {"first", "second"} and "about.json" in found["second"].error
    (world / "proofs" / "first" / "answer.txt").unlink()
    assert "answer.txt" in {s.path.name: s for s in discover(source(world))}["first"].error


def test_a_path_that_leads_out_of_the_folder_is_refused(world):
    about = json.loads((world / "proofs" / "first" / "about.json").read_text())
    (world / "proofs" / "first" / "about.json").write_text(json.dumps({**about, "answer": "../../bin/verify"}))
    (session,) = discover(source(world))
    assert "outside" in session.error


def test_a_good_proof_holds(world):
    (session,) = discover(source(world))
    verdict = verify(world / "bin" / "verify", load(session))
    assert verdict.holds and verdict.reason == "the proof holds" and verdict.seconds == 0.0045


def test_a_changed_answer_and_a_changed_proof_do_not(world):
    (session,) = discover(source(world))
    kept = load(session)
    assert not verify(world / "bin" / "verify", kept, answer="A ripe plum").holds
    assert not verify(world / "bin" / "verify", kept, proof=b"\x00" + kept.proof.read_bytes()[1:]).holds
    assert kept.answer == "A ripe pear" and (session.path / "answer.txt").read_text() == "A ripe pear", "the files stay as they were"
    assert verify(world / "bin" / "verify", kept).holds


def test_a_program_that_gives_no_answer_is_told(world, monkeypatch):
    (session,) = discover(source(world))
    with pytest.raises(NotVerified, match="is not there"):
        verify(world / "bin" / "nothing", load(session))
    (session.path / "noisy").touch()
    with pytest.raises(NotVerified, match="gave no result"):
        verify(world / "bin" / "verify", load(session))
    (session.path / "noisy").unlink()
    (session.path / "slow").touch()
    monkeypatch.setattr(proofs, "PATIENCE", 0.3)
    with pytest.raises(NotVerified, match="took longer"):
        verify(world / "bin" / "verify", load(session))


def test_a_program_that_could_not_tell_says_why(world):
    """It ran, and its own words say why it has no result."""
    program = world / "bin" / "verify"
    program.write_text(f"#!{sys.executable}\nprint('{{\"verified\": null, \"reason\": \"no kit for this model\"}}')\nraise SystemExit(3)\n")
    (session,) = discover(source(world))
    with pytest.raises(NotVerified, match="no kit for this model"):
        verify(program, load(session))


def test_the_model_a_proof_names_is_handed_on(world):
    program = world / "bin" / "verify"
    program.write_text(f"#!{sys.executable}\nprint('{{\"verified\": true, \"reason\": \"yes\", \"model\": \"47f8dd\"}}')\n")
    (session,) = discover(source(world))
    assert verify(program, load(session)).model == "47f8dd"


@pytest.mark.parametrize("answer, other", [("A ripe pear", "A ripe peas"), ("0 0 0 9\n", "0 0 0 0\n"), ("It is z.", "It is a."), ("", "a"), ("...", "...a")])
def test_another_answer_differs_in_one_letter(answer, other):
    assert proofs.other_answer(answer) == other
