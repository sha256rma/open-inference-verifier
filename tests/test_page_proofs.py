"""An answer that came with a proof: opening it, verifying it, its report, and trying to cheat it."""
import dataclasses
import json
import re
import shutil

import pytest

from conftest import build_audit_world
from studio_kit import page, part, start, words
from test_proofs import world as proofs_world  # noqa: F401


WEIGHTS = "47f8dd09c1"  # what the made-up proof says its weights are


def made(tmp_path, trusted: str | None = WEIGHTS, named: str | None = WEIGHTS, toys: bool = False):
    """A studio with one answer that came with a proof. `trusted` is the fingerprint of the weights the config trusts, `named` the one the
    proof is about, and `toys` is true when the config allows toys."""
    root = build_audit_world(tmp_path / "audit")
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[source]]\nname = "Example Prover"\nadapter = "proofs"\nruns = "{tmp_path}/proofs"\nverifier = "{tmp_path}/bin/verify"\n')
        config.write("toys = true\n" if toys else "")
        config.write(f'[source.trusted]\nweights = "{trusted}"\nvouched = "Example Lab"\n' if trusted else "")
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
    assert "Verify inference" in said and "Proof" in said and "Nothing is sent" in said and "None needed" not in said
    assert "In place of a reference The fingerprints of what you trust From the model's maker or from somebody else you trust." in said
    assert "Token count" not in said and "authenticated" not in said and "Matches" not in said and "Holds" not in said


def test_other_sessions_are_not_offered_a_proof(client):
    other = next(s for s in client.app.state.studio.workspace.sessions if s.kind != "proof")
    assert "Example Prover" not in words(part(page(client, f"/sessions/{other.id}"), "Verification"))


ONE_ANSWER = "A proof speaks for this one answer and says nothing about other answers of the same host."


def test_a_proof_that_holds_against_what_is_trusted_reads_holds_and_is_told_with_the_verifiers_own_words(client):
    text = page(client, verified(client))
    said = words(part(text, "Verification"))
    assert "Holds" in said and "Matches" not in said and "the proof holds" in said and "exactly" not in said
    assert f"The proof holds against the fingerprints you trust, so this answer fits what they commit to, within the limits its verifier names. {ONE_ANSWER}" in said
    whole = page(client, re.search(r'href="(/reports/[\w-]+)"', text)[1])
    report = words(whole)
    assert "Holds" in report and "Matches" not in report and "the proof holds" in report and ONE_ANSWER in report and "exactly" not in report
    held = words(part(whole, "What it was held against"))
    assert "Held against weights and vouched from your config" in held and f"Model {WEIGHTS}" in held and "It shows how a proof is verified." in held
    assert "A proof needs the fingerprints of what you trust in place of a reference, from the model's maker or from somebody else you trust." in held
    assert "Does not hold" in report and "Differs" not in report, "how to read it is told in a proof's own words"
    (row,) = re.findall(r'(?s)<li class="report" .*?</details>', page(client, "/reports"))
    assert "Holds" in words(row) and "Matches" not in words(row)


def test_a_proof_held_against_the_hosts_own_fingerprints_does_not_count(tmp_path, proofs_world):  # noqa: F811
    """A host can prove an answer of anything it likes, so a proof says nothing of a model until it holds against what the config trusts."""
    client = made(tmp_path, trusted=None)
    text = page(client, verified(client))
    said = words(part(text, "Verification"))
    assert "Can\u2019t tell" in said and "Holds" not in said and "the proof holds" in said
    assert f"The proof holds, but only against the fingerprints the host sent with it, since your config names none that you trust. {ONE_ANSWER}" in said
    held = words(part(page(client, re.search(r'href="(/reports/[\w-]+)"', text)[1]), "What it was held against"))
    assert "Held against The fingerprints the host sent with it" in held and "your config" not in held


def test_a_proof_about_other_weights_than_the_trusted_ones_accuses_nobody(tmp_path, proofs_world):  # noqa: F811
    """A host that commits the same weights in another way gets another fingerprint, so this is no proof that failed."""
    client = made(tmp_path, trusted="aa00aa00aa")
    said = words(part(page(client, verified(client)), "Verification"))
    assert "Can\u2019t tell" in said and "Holds" not in said and "Does not hold" not in said and "Differs" not in said
    assert "this answer is not proved for the weights you trust" in said and "the proof is about other weights" in said


def test_a_toy_never_counts(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path, toys=True)
    said = words(part(page(client, verified(client)), "Verification"))
    assert "Can\u2019t tell" in said and "Holds" not in said and f"The proof holds with toys allowed, and a toy never counts for a model. {ONE_ANSWER}" in said


def test_one_answer_that_is_consistent_is_too_few_to_judge(client):
    (proof_of(client).path / "few").touch()
    said = words(part(page(client, verified(client)), "Verification"))
    assert "Can\u2019t tell" in said and "Holds" not in said and "consistent, too few to judge" in said
    assert "The answer is consistent with what the proof commits to, but one answer is too few to judge." in said


def test_a_verifier_that_names_no_weights_is_taken_at_its_word_that_it_used_the_trusted_ones(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path, named=None)
    assert "Holds" in words(part(page(client, verified(client)), "Verification"))


def test_the_model_on_the_card_is_the_configs_when_it_names_one(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path)
    assert proof_of(client).claimed_model == "vendor/model-x", "nothing else is known then, so the folder's own word is shown"


def test_a_proof_that_does_not_hold_says_so(client):
    (proof_of(client).path / "answer.txt").write_text("A ripe plum")
    said = words(part(page(client, verified(client)), "Verification"))
    assert "Does not hold" in said and "Differs" not in said and "the proof does not hold" in said
    assert f"The proof does not hold for this answer. This does not say why. {ONE_ANSWER}" in said


def test_a_verifier_that_gives_no_result_leaves_no_report(client):
    (proof_of(client).path / "noisy").touch()
    said = words(part(page(client, verified(client)), "Verification"))
    assert "gave no result" in said and "Holds" not in said and "Does not hold" not in said and "Can\u2019t tell" not in said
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
    assert "Holds" in words(re.search(rf'(?s)<a class="pick" href="/attack\?report={report}".*?</a>', page(client, "/attack"))[0])
    text = page(client, f"/attack?report={report}")
    assert "One letter of the answer is changed" in words(text) and "One byte of the proof is changed" in words(text) and "Holds" in words(text)
    said = words(page(client, finish(client, "/attack", report=report, how=how, do="run")))
    assert "Caught" in said and "the proof does not hold" in said
    assert (proof_of(client).path / "answer.txt").read_text() == "A ripe pear"


def test_a_verifier_that_lets_a_changed_answer_through_is_told_too(client, tmp_path):
    report = re.search(r'href="/reports/([\w-]+)"', page(client, verified(client)))[1]
    program = tmp_path / "bin" / "verify"
    program.write_text(program.read_text().replace("good = proof == answer[::-1]", "good = True"))
    said = words(page(client, finish(client, "/attack", report=report, how="answer", do="run")))
    assert "Got through" in said and "Caught" not in said


def test_a_copy_that_is_consistent_got_through_as_well(client):
    """One answer of a model that is no toy ends as consistent at best, so a changed copy that ends so was not caught."""
    report = re.search(r'href="/reports/([\w-]+)"', page(client, verified(client)))[1]
    (proof_of(client).path / "few").touch()
    program = client.app.state.studio.workspace.config.sources[-1].verifier
    program.write_text(program.read_text().replace("good = proof == answer[::-1]", "good = True"))
    assert "Got through" in words(page(client, finish(client, "/attack", report=report, how="answer", do="run")))


def test_an_attack_is_held_to_what_the_config_trusts_and_allows(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path, toys=True)
    report = re.search(r'href="/reports/([\w-]+)"', page(client, verified(client)))[1]
    assert "Caught" in words(page(client, finish(client, "/attack", report=report, how="answer", do="run")))
    assert json.loads((proof_of(client).path / "called").read_text())[-1] == "--toys"


def test_a_copy_that_is_refused_for_its_fingerprints_shows_nothing_about_the_change(tmp_path, proofs_world):  # noqa: F811
    client = made(tmp_path, trusted="aa00aa00aa")
    report = re.search(r'href="/reports/([\w-]+)"', page(client, verified(client)))[1]
    program = tmp_path / "bin" / "verify"
    program.write_text(program.read_text().replace("good = proof == answer[::-1]", "good = True"))
    said = words(page(client, finish(client, "/attack", report=report, how="answer", do="run")))
    assert "The attack could not run." in said and "Caught" not in said and "Got through" not in said
    assert "before it looked at the change" in said


def test_a_session_that_is_gone_cannot_be_attacked(client):
    report = re.search(r'href="/reports/([\w-]+)"', page(client, verified(client)))[1]
    shutil.rmtree(proof_of(client).path)
    assert "not there any more" in words(page(client, finish(client, "/attack", report=report, how="answer", do="run")))
