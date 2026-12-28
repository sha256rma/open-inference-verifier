"""Answers that came with a proof, and the program that verifies it."""
import json
import stat
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from oiv.config import Source
from oiv.sessions import proofs
from oiv.sessions.proofs import NotVerified, discover, load, verify

# Holds a proof to be good when it is the answer written backwards, which is all a test needs. It refuses a proof that is
# about other weights than the trusted ones, says whose values it used, and names toys as weak once they are allowed.
# With a file `lax` in the folder it accepts a proof that is not good all the same, and ends as that file says.
VERIFIER = """#!{python}
import json, sys, time
from pathlib import Path

folder, words = Path(sys.argv[1]), [word for word in sys.argv[2:] if word != "--toys"]
(folder / "called").write_text(json.dumps(sys.argv[2:]))
paths = {{"--answer": folder / "answer.txt", "--proof": folder / "proof.bin"}}
for name, value in zip(words[::2], words[1::2]):
    paths[name] = Path(value)
answer, proof = paths["--answer"].read_bytes(), paths["--proof"].read_bytes()
if (folder / "slow").exists():
    time.sleep(30)
if (folder / "noisy").exists():
    print("this is no answer")
    sys.exit(3)
good = proof == answer[::-1]
weights = folder / "weights"  # a file that says which weights the proof is about, as a real verifier reads it out of the proof
named = weights.read_text().strip() if weights.exists() else ""
trusted = json.loads(paths["--trusted"].read_text()) if "--trusted" in paths else None
about = {{"pins": "host" if trusted is None else "buyer", "weak": ["toys allowed"] if "--toys" in sys.argv else [], "proof_ms": 4.5}}
about.update({{"model": named, "lines": {{"model": named}}}} if named else {{}})
if good and named and trusted and trusted.get("weights", named) != named:
    print(json.dumps({{"verified": None, "found": "other", "reason": "the proof is about other weights", **about}}))
    sys.exit(3)
if good and (folder / "few").exists():
    print(json.dumps({{"verified": None, "found": "consistent", "reason": "consistent, too few to judge", **about}}))
    sys.exit(3)
if not good and (folder / "lax").exists():
    print(json.dumps({{"verified": None, "found": (folder / "lax").read_text().strip(), "reason": "the proof is accepted, the response did not pass", **about}}))
    sys.exit(3)
print(json.dumps({{"verified": good, "reason": "the proof holds" if good else "the proof does not hold", **about}}))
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
    assert (session.created, session.updated) == (1000.0, 1000.0)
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
    assert verdict.pins == proofs.HOST and verdict.weak == () and json.loads((session.path / "called").read_text()) == []


def test_a_changed_answer_and_a_changed_proof_do_not(world):
    (session,) = discover(source(world))
    kept = load(session)
    assert verify(world / "bin" / "verify", kept, answer="A ripe plum").found == proofs.FAILED
    assert verify(world / "bin" / "verify", kept, proof=b"\x00" + kept.proof.read_bytes()[1:]).found == proofs.FAILED
    assert kept.answer == "A ripe pear" and (session.path / "answer.txt").read_text() == "A ripe pear", "the files stay as they were"
    assert verify(world / "bin" / "verify", kept).holds


def test_a_program_that_gives_no_answer_is_told(world, monkeypatch):
    (session,) = discover(source(world))
    with pytest.raises(NotVerified, match="is missing"):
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
    verdict = verify(program, load(session))
    assert verdict.model == "47f8dd" and (verdict.pins, verdict.weak, verdict.lines) == ("", (), {}), "what a verifier does not say is not made up"


def test_what_the_owner_trusts_goes_to_the_verifier_in_a_file_of_its_own(world):
    (session,) = discover(source(world))
    (session.path / "weights").write_text("47f8dd")
    held = verify(world / "bin" / "verify", load(session), trusted={"weights": "47f8dd", "vouched": "Example Lab"})
    assert held.holds and held.pins == proofs.BUYER and held.model == "47f8dd" and held.lines == {"model": "47f8dd"}
    name, path = json.loads((session.path / "called").read_text())
    assert name == "--trusted" and not Path(path).exists() and session.path not in Path(path).parents, "the file is gone again and never lay in the host's folder"
    other = verify(world / "bin" / "verify", load(session), trusted={"weights": "aa00aa"})
    assert (other.found, other.holds, other.reason) == (proofs.OTHER, False, "the proof is about other weights")


def test_toys_are_allowed_only_when_the_owner_says_so(world):
    (session,) = discover(source(world))
    assert verify(world / "bin" / "verify", load(session), trusted={"weights": "47f8dd"}).weak == ()
    assert "--toys" not in json.loads((session.path / "called").read_text())
    allowed = verify(world / "bin" / "verify", load(session), toys=True)
    assert allowed.holds and allowed.weak == ("toys allowed",) and json.loads((session.path / "called").read_text()) == ["--toys"]


def test_an_answer_that_is_consistent_and_no_more_is_a_result_of_its_own(world):
    (session,) = discover(source(world))
    (session.path / "few").touch()
    verdict = verify(world / "bin" / "verify", load(session))
    assert (verdict.found, verdict.holds) == (proofs.CONSISTENT, False) and verdict.reason == "consistent, too few to judge"


@pytest.mark.parametrize("word", [proofs.NOT_PASSED, proofs.ALARM])
def test_a_proof_that_is_accepted_with_an_answer_that_did_not_pass_is_a_result_of_its_own(world, word):
    (session,) = discover(source(world))
    (session.path / "lax").write_text(word)
    verdict = verify(world / "bin" / "verify", load(session), answer="A ripe plum")
    assert (verdict.found, verdict.holds, verdict.reason) == (word, False, "the proof is accepted, the response did not pass")
    assert verify(world / "bin" / "verify", load(session)).holds, "an answer the proof is about passes as before"


@pytest.mark.parametrize("said, why", [
    ('{"verified": true, "reason": "yes"}\nraise SystemExit(5)', "status 5"),  # a program that fails after it printed something
    ('{"verified": "yes", "reason": "yes"}', "gave no result"), ('{"verified": 1, "reason": "yes"}', "gave no result"), ('{"verified": 0.0, "reason": "no"}', "gave no result"),
    ('{"verified": null, "found": "splendid", "reason": "a word nobody knows"}', "could not tell. a word nobody knows")])
def test_a_word_that_is_no_plain_yes_or_no_is_no_result(world, said, why):
    """Only a failed proof may read as one, so what is neither a yes nor a no is never taken for a no."""
    program = world / "bin" / "verify"
    line, _, after = said.partition("\n")
    program.write_text(f"#!{sys.executable}\nprint('{line}')\n{after}\n")
    (session,) = discover(source(world))
    with pytest.raises(NotVerified, match=why):
        verify(program, load(session))


def test_odd_words_of_a_verifier_are_cut_to_size(world):
    program = world / "bin" / "verify"
    said = {"verified": True, "reason": "yes", "pins": 7, "weak": "toys allowed", "lines": ["no", "table"], "model": 5}
    program.write_text(f"#!{sys.executable}\nprint({json.dumps(json.dumps(said))})\n")
    (session,) = discover(source(world))
    verdict = verify(program, load(session))
    assert (verdict.pins, verdict.weak, verdict.lines, verdict.model) == ("", ("toys allowed",), {}, "5")
    said.update(weak=["a" * 900, 7, "", *["more"] * 40], lines={"model": "m" * 900, "spec": 7, **{f"line {n}": "x" for n in range(40)}})
    program.write_text(f"#!{sys.executable}\nprint({json.dumps(json.dumps(said))})\n")
    verdict = verify(program, load(session))
    assert len(verdict.weak) == proofs.MOST and verdict.weak[0] == "a" * proofs.SAID and verdict.weak[1] == "7"
    assert len(verdict.lines) == proofs.MOST and verdict.lines["model"] == "m" * proofs.SAID and verdict.lines["spec"] == "7"


HELD, MINE = proofs.Verdict(proofs.HOLDS, "yes", None, "47f8dd", proofs.BUYER), {"weights": " 47F8DD ", "kit": "e1cc"}


@pytest.mark.parametrize("verdict, trusted, lacking", [
    (HELD, MINE, []), (replace(HELD, model=""), MINE, []), (HELD, {"kit": "e1cc"}, []),
    (replace(HELD, pins=proofs.HOST), {}, ["host"]), (HELD, {}, ["host"]),
    (replace(HELD, pins=proofs.HOST), MINE, ["unused"]), (replace(HELD, pins=""), MINE, ["unused"]),
    (replace(HELD, model="aa00aa"), MINE, ["other"]), (replace(HELD, found=proofs.OTHER), MINE, ["other"]),
    (replace(HELD, found=proofs.CONSISTENT), MINE, ["consistent"]), (replace(HELD, found=proofs.CONSISTENT, pins=proofs.HOST), {}, ["consistent", "host"]),
    (replace(HELD, found=proofs.NOT_PASSED), MINE, ["not-passed"]), (replace(HELD, found=proofs.ALARM), MINE, ["alarm"])])
def test_what_keeps_a_proof_from_counting_is_named(verdict, trusted, lacking):
    """It counts only when it holds against what its owner trusts. A fingerprint is the same in capitals and with spaces around it."""
    assert proofs.lacks(verdict, trusted) == lacking


@pytest.mark.parametrize("answer, other", [("A ripe pear", "A ripe peas"), ("0 0 0 9\n", "0 0 0 0\n"), ("It is z.", "It is a."), ("", "a"), ("...", "...a")])
def test_another_answer_differs_in_one_letter(answer, other):
    assert proofs.other_answer(answer) == other
