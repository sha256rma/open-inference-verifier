"""An answer that came with a proof: opening it, verifying it, its report, and trying to cheat it."""
import dataclasses
import re
import shutil

import pytest

from conftest import build_audit_world
from studio_kit import page, part, start, words
from test_proofs import world as proofs_world  # noqa: F401


WEIGHTS = "47f8dd09c1"  # what the made-up proof says its weights are


def made(tmp_path, trusted: str | None = WEIGHTS, named: str | None = WEIGHTS):
    """A studio with one answer that came with a proof. `trusted` is the fingerprint the config names, `named` the one the proof is about."""
    root = build_audit_world(tmp_path / "audit")
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[source]]\nname = "Example Prover"\nadapter = "proofs"\nruns = "{tmp_path}/proofs"\nverifier = "{tmp_path}/bin/verify"\n')
        config.write(f'fingerprint = "{trusted}"\n' if trusted else "")
    if named:
        (tmp_path / "proofs" / "first" / "weights").write_text(named)
    return start(root)


@pytest.fixture
def client(tmp_path, proofs_world):  # noqa: F811
    return made(tmp_path)


def proof_of(client):
    (session,) = [s for s in client.app.state.studio.workspace.sessions if s.kind == "proof"]
    return session


def finish(client, address, **sent):
    """Presses a button and returns the address of the result. What it starts is done before it answers here."""
    led = client.post(address, data=sent, follow_redirects=False)
    assert led.status_code == 303
    return led.headers["location"]


def verified(client):
    mechanism = next(m for m in client.app.state.studio.library.mechanisms() if m.methods == ("proof",))
    return finish(client, f"/sessions/{proof_of(client).id}/verify", mechanism=mechanism.id)


def test_a_model_known_from_a_proof_alone_is_not_offered_for_a_mechanism(client, monkeypatch):
    """No host answers for it, so there is nobody to ask."""
    workspace = client.app.state.studio.workspace
    workspace.sessions = [dataclasses.replace(s, claimed_model="Toy") if s.kind == "proof" else s for s in workspace.sessions]
    offered = re.findall(r'<option value="([^"]*)">', page(client, "/mechanisms/new"))
    assert offered and "Toy" not in offered


def test_it_shows_the_question_the_answer_and_what_the_proof_is(client):
    said = words(part(page(client, f"/sessions/{proof_of(client).id}"), "Session"))
    assert "Name one fruit." in said and "A ripe pear" in said and "Example Prover 1.0" in said
    assert "It shows how a proof is verified." in said and "0 questions" not in said


def test_it_can_be_verified_with_its_proof_and_with_nothing_else(client):
    said = words(part(page(client, f"/sessions/{proof_of(client).id}"), "Verification"))
    assert "Verify inference" in said and "Proof" in said and "None needed" in said and "Nothing is sent" in said
    assert "Token count" not in said and "authenticated" not in said and "Matches" not in said


def test_other_sessions_are_not_offered_a_proof(client):
    other = next(s for s in client.app.state.studio.workspace.sessions if s.kind != "proof")
    assert "Example Prover" not in words(part(page(client, f"/sessions/{other.id}"), "Verification"))


def test_a_proof_that_holds_is_told_with_the_verifiers_own_words(client):
    text = page(client, verified(client))
    said = words(part(text, "Verification"))
    assert "Matches" in said and "the proof holds" in said and "The proof fits this answer" in said
    assert "It is about the weights your config names" in said and "the proof holds. It is about the weights you trust." in said
    report = words(page(client, re.search(r'href="(/reports/[\w-]+)"', text)[1]))
    assert "the proof holds" in report and "A proof needs no reference" in report and "It shows how a proof is verified." in report


def test_a_proof_for_weights_nobody_vouched_for_cannot_name_the_model(tmp_path, proofs_world):  # noqa: F811
    """A host can prove an answer of any weights it likes, so a proof alone never says which model answered."""
    client = made(tmp_path, trusted=None)
    said = words(part(page(client, verified(client)), "Verification"))
    assert "Can\u2019t tell" in said and "Matches" not in said and "the proof holds" in said
    assert "The proof fits this answer" in said and "Which model they are is not confirmed" in said and "names no fingerprint" in said
    assert "the proof holds. No fingerprint you trust is there to compare its weights with." in said


def test_a_proof_for_other_weights_than_the_trusted_ones_differs(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path, trusted="aa00aa00aa")
    said = words(part(page(client, verified(client)), "Verification"))
    assert "Differs" in said and "Matches" not in said and "other weights than the ones your config names" in said
    assert "the proof holds. It is about other weights than the ones you trust." in said, "the mechanism's own card says why it differs"


def test_a_verifier_that_names_no_weights_cannot_name_the_model(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path, named=None)
    said = words(part(page(client, verified(client)), "Verification"))
    assert "Can\u2019t tell" in said and "Matches" not in said and "did not say which weights" in said
    assert "the proof holds. Its weights are not named." in said


def test_a_fingerprint_is_the_same_in_capitals_and_with_spaces_around_it(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path, trusted=f" {WEIGHTS.upper()} ")
    assert "Matches" in words(part(page(client, verified(client)), "Verification"))


def test_the_model_on_the_card_is_the_configs_when_it_names_one(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path)
    assert proof_of(client).claimed_model == "vendor/model-x", "nothing else is known then, so the folder's own word is shown"


def test_a_proof_that_does_not_hold_says_so(client):
    (proof_of(client).path / "answer.txt").write_text("A ripe plum")
    said = words(part(page(client, verified(client)), "Verification"))
    assert "Differs" in said and "the proof does not hold" in said and "The proof does not fit this answer" in said


def test_a_verifier_that_gives_no_result_leaves_no_report(client):
    (proof_of(client).path / "noisy").touch()
    said = words(part(page(client, verified(client)), "Verification"))
    assert "gave no result" in said and "Matches" not in said and "Differs" not in said
    assert client.app.state.studio.reports.all() == []


def test_the_mechanism_is_in_the_table_and_can_be_switched_off(client):
    text = page(client, "/mechanisms")
    row = re.search(r'(?s)<tr data-key="(proof-\w+)">(.*?)</tr>', text)
    assert "Proof" in words(row[2]) and "Example Prover" in words(row[2]) and "model-x" in words(row[2])
    client.post(f"/mechanisms/{row[1]}/switch", data={})
    panel = part(page(client, f"/sessions/{proof_of(client).id}"), "Verification")
    assert re.search(r'name="mechanism" value="proof-\w+"(?! checked)', panel)


# cheating ----------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["answer", "proof"])
def test_a_changed_answer_and_a_changed_proof_are_caught(client, how):
    report = re.search(r'href="/reports/([\w-]+)"', page(client, verified(client)))[1]
    assert f"/attack?report={report}" in page(client, "/attack")
    text = page(client, f"/attack?report={report}")
    assert "One letter of the answer is changed" in words(text) and "One byte of the proof is changed" in words(text)
    said = words(page(client, finish(client, "/attack", report=report, how=how, do="run")))
    assert "Caught" in said and "the proof does not hold" in said
    assert (proof_of(client).path / "answer.txt").read_text() == "A ripe pear"


def test_a_verifier_that_lets_a_changed_answer_through_is_told_too(client, tmp_path):
    report = re.search(r'href="/reports/([\w-]+)"', page(client, verified(client)))[1]
    program = tmp_path / "bin" / "verify"
    program.write_text(program.read_text().replace("good = proof == answer[::-1]", "good = True"))
    said = words(page(client, finish(client, "/attack", report=report, how="answer", do="run")))
    assert "Got through" in said and "Caught" not in said


def test_a_session_that_is_gone_cannot_be_attacked(client):
    report = re.search(r'href="/reports/([\w-]+)"', page(client, verified(client)))[1]
    shutil.rmtree(proof_of(client).path)
    assert "not there any more" in words(page(client, finish(client, "/attack", report=report, how="answer", do="run")))
