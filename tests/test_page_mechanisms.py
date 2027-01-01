"""The Verification mechanisms page. Who is trusted, what there is, and what can be switched on and off."""
import dataclasses
import html
import json
import os
import re

import pytest
from pathlib import Path

from conftest import DECOY_SECRETS, build_audit_world, press
from helpers import make_reference
from oiv.references import folder
from oiv import hub, weights, wire
from studio_kit import page, part, session_id, start, words
from test_fetch import TOKEN, Service
from test_guide import line, written
from test_hub import COMMIT, ONE, TWO, large, listing


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    return start(build_audit_world(tmp_path_factory.mktemp("studio")), admin=True)


@pytest.fixture
def own(tmp_path):
    return start(build_audit_world(tmp_path / "world"), admin=True)


def library(client):
    return client.app.state.studio.library


def rows(text):
    return [words(row) for row in re.findall(r"(?s)<tr data-key.*?</tr>", text)]


def send(client, path, **fields):
    answer = client.post(path, data=fields, follow_redirects=False)
    assert answer.status_code == 303, (path, answer.status_code)
    return answer.headers["location"]


def test_the_table_says_what_each_mechanism_compares_and_needs(studio):
    text = page(studio, "/mechanisms")
    found = rows(text)
    assert len(found) == 3
    assert found[0].startswith("Token count Compares the token count the host reports") and "Example Lab" in found[0]
    assert "Token probabilities, which some hosts report" in found[1] and "model-x" in found[2]
    assert "Add a mechanism" in words(text) and 'href="/mechanisms/new"' in text


def test_the_table_says_that_the_text_audit_decides_and_the_other_two_are_notes(studio):
    count, first, text = rows(page(studio, "/mechanisms"))
    assert "This mechanism decides." in text and "decides nothing" not in text
    assert all("It gives a note and decides nothing." in note and "is what decides" not in note for note in (count, first))
    assert "Responses to many prompts of the reference" in text and "two responses" not in text


def test_the_trusted_source_is_on_top_and_can_be_changed(own):
    text = page(own, "/mechanisms")
    box = part(text, "Reference source")
    assert re.search(r'name="source" value="service" checked', box) and "Example Lab" in words(box) and "Yourself" in words(box)
    assert "1 reference" in words(box)
    assert send(own, "/mechanisms/trust", source="own") == "/mechanisms"
    assert library(own).trusted().id == "own"
    text = page(own, "/mechanisms")
    assert re.search(r'name="source" value="own" checked', text) and not rows(text)
    assert "You have built no mechanism yet" in words(text)
    chosen = words(part(page(own, f"/sessions/{session_id(own, 'audit1', 'fp8_other2')}/verify"), "Verification"))
    assert "Compared with" not in chosen and "Verify inference" not in chosen and "Build a verification" in chosen


def test_a_source_that_does_not_exist_changes_nothing(own):
    assert own.post("/mechanisms/trust", data={"source": "nobody"}, follow_redirects=False).status_code == 303
    assert library(own).trusted().id == "service"


def test_a_mechanism_can_be_switched_off_and_on(own):
    send(own, "/mechanisms/text-audit/switch")
    assert [m.on for m in library(own).mechanisms()] == [True, True, False]
    text = page(own, "/mechanisms")
    assert len(re.findall(r'role="switch"[^>]* checked', text)) == 2
    send(own, "/mechanisms/text-audit/switch", on="yes")
    assert all(m.on for m in library(own).mechanisms())
    assert own.post("/mechanisms/nothing/switch", data={"on": "yes"}, follow_redirects=False).status_code == 404


def test_a_mechanism_built_here_stands_in_the_table_and_can_be_removed(own):
    kept = library(own)
    mine = make_reference(seed=12)
    mine.id, mine.label = "mine", "responses of a past session"
    folder.save(mine, kept.home.place("references", "mine"))
    made = kept.add("My model X", ["token-count", "text-audit"], "mine")
    row = rows(page(own, "/mechanisms"))[3]
    assert row.startswith("My model X") and "Yourself" in row and "model-x" in row
    assert f'action="/mechanisms/{made.id}/remove"' in page(own, "/mechanisms")
    send(own, f"/mechanisms/{made.id}/remove")
    assert len(rows(page(own, "/mechanisms"))) == 3 and [h.id for h in kept.references()] == ["model-x.maker", "mine"]


def test_another_line_is_told_in_points_and_can_be_put_back(own):
    library(own).set_mark("text-audit", "text-audit", 30)
    count, first, text = rows(page(own, "/mechanisms"))
    assert text.startswith("Text audit Line at 30 points") and "The usual line lies at 20 points." in text and "Back to the usual line" in text and "mark" not in text
    assert "Line at" not in count + first and "Back to" not in count + first
    send(own, "/mechanisms/text-audit/usual")
    assert "Line at" not in words(page(own, "/mechanisms")) and "marks" not in library(own).home.settings()
    library(own).set_mark("text-audit", "text-audit", 12.5)
    assert "Line at 12.5 points" in rows(page(own, "/mechanisms"))[2]


def test_another_mark_of_a_note_is_told_and_can_be_put_back(own):
    library(own).set_mark("first-token", "first-token", 4.5)
    count, first, text = rows(page(own, "/mechanisms"))
    assert "First-token probabilities Own mark" in first and "Back to the usual mark" in first and "Line at" not in first
    assert "Own mark" not in count + text
    send(own, "/mechanisms/first-token/usual")
    assert "Own mark" not in words(page(own, "/mechanisms"))


def test_a_mechanism_built_here_tells_its_line_and_the_marks_of_its_notes(own):
    kept = library(own)
    mine = make_reference(seed=12)
    mine.id, mine.label = "mine", "responses of a past session"
    folder.save(mine, kept.home.place("references", "mine"))
    made = kept.add("My model X", ["first-token", "text-audit"], "mine")
    kept.set_mark(made.id, "text-audit", 40.0)
    kept.set_mark(made.id, "first-token", 2)
    row = rows(page(own, "/mechanisms"))[3]
    assert row.startswith("My model X Line at 40 points") and "Own mark" in row and "Back to the usual line and mark" in row
    send(own, f"/mechanisms/{made.id}/usual")
    assert "Line at" not in words(page(own, "/mechanisms")) and "Own mark" not in words(page(own, "/mechanisms"))


def test_a_mark_an_older_version_kept_for_the_text_audit_is_no_line_and_is_not_told(own):
    library(own).home.set("marks", {"text-audit": {"text-audit": 2.772}})
    said = words(page(own, "/mechanisms"))
    assert "Line at" not in said and "Own mark" not in said and "Back to" not in said


def test_the_references_are_a_second_table(studio):
    text = page(studio, "/mechanisms?tab=references")
    found = rows(text)
    assert len(found) == 1 and "model-x" in found[0] and "Maker's service" in found[0] and "Example Lab" in found[0]
    assert re.search(r'href="/mechanisms/references/model-x.maker"', text)
    assert "Mechanisms 3" in words(text) and "References 1" in words(text)


@pytest.fixture
def gpu(tmp_path):
    """A world with a second reference, from published weights that answered with reasoning on and sent no token probabilities."""
    root = build_audit_world(tmp_path / "world")
    quiet = lambda run: dataclasses.replace(run, answers=[dataclasses.replace(a, first_token=None) for a in run.answers])
    made = make_reference()
    folder.save(dataclasses.replace(made, id="model-z", model="vendor/model-z", kind="own-gpu", label="the published weights", reasoning=True,
                                    weights="sha256:" + "0" * 64, run=quiet(made.run), honest=[quiet(run) for run in made.honest]), root / "model-z")
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[reference]]\nid = "model-z"\nmodel = "vendor/model-z"\npath = "{root}/model-z"\n')
    return start(root, admin=True)


def test_a_mechanism_names_only_the_models_it_can_be_used_for(gpu):
    count, first, text = rows(page(gpu, "/mechanisms"))
    assert "model-z" in count and "model-z" in text
    assert "model-x" in first and "model-z" not in first, "its reference holds no probabilities"


def test_the_table_of_references_says_how_each_was_made(gpu):
    one, other = rows(page(gpu, "/mechanisms?tab=references"))
    assert other.startswith("model-z The published weights with reasoning Official weights on a GPU Example Lab")
    assert "with reasoning" not in one


def test_a_reference_that_cannot_be_read_breaks_no_table(gpu):
    (gpu.app.state.studio.library.config.references[1].path / "answers.jsonl").write_text("{", encoding="utf-8")
    assert "model-x" in rows(page(gpu, "/mechanisms"))[0] and len(rows(page(gpu, "/mechanisms?tab=references"))) == 2


def test_a_reference_has_a_card(studio):
    said = words(page(studio, "/mechanisms/references/model-x.maker"))
    assert "model-x" in said and "200 responses" in said and "5 prompts" in said and "5 honest runs with 200 responses" in said
    assert "Also holds" in said and "Marks come from" not in said, "the line of the text audit comes from no honest run"
    assert "What you can use it for" in said and "What it can verify" not in said, "a note verifies nothing"
    assert "Token count" in said and "Text audit" in said
    assert "Fingerprint" in said
    page(studio, "/mechanisms/references/nothing", status=404)


def test_a_reference_opens_whatever_its_id_is(tmp_path):
    root = build_audit_world(tmp_path / "world")
    config = root / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace('id = "model-x.maker"', 'id = "maker/model x?#1"'), encoding="utf-8")
    client = start(root, admin=True)
    addresses = re.findall(r'href="(/mechanisms/references/[^"]*)"', page(client, "/mechanisms?tab=references"))
    assert addresses and all("200 responses to 5 prompts" in words(page(client, html.unescape(address))) for address in addresses)


def test_no_name_on_the_page_shows_a_secret(tmp_path):
    root = build_audit_world(tmp_path / "world")
    config = root / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("Example Lab", f"Lab {DECOY_SECRETS[0]}").replace("Maker's service", f"Maker {DECOY_SECRETS[1]}"),
                      encoding="utf-8")
    client = start(root, admin=True)
    kept = library(client)
    mine = make_reference(seed=12)
    mine.id, mine.model, mine.label = "mine", f"vendor/model-x {DECOY_SECRETS[2]}", f"my {DECOY_SECRETS[1]}"
    folder.save(mine, kept.home.place("references", "mine"))
    kept.add(f"Mine {DECOY_SECRETS[0]}", ["text-audit"], "mine")
    texts = [page(client, path) for path in ("/mechanisms", "/mechanisms?tab=references", "/mechanisms/references/mine", "/mechanisms/references/model-x.maker")]
    says = kept.home.place("references", "mine") / "reference.json"
    says.write_text(json.dumps({**json.loads(says.read_text(encoding="utf-8")), "kind": DECOY_SECRETS[2]}), encoding="utf-8")
    texts += [page(client, "/mechanisms?tab=references"), page(client, "/mechanisms/references/mine", status=503)]
    for place, text in enumerate(texts):
        assert not any(secret in text for secret in DECOY_SECRETS) and "[redacted]" in text, place


@pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs a folder its owner cannot write to")
def test_a_reference_that_cannot_be_deleted_is_told_in_words(own):
    kept = library(own)
    folder.save(make_reference(seed=12), kept.home.place("references", "mine"))
    kept.home.place("references", "mine").chmod(0o500)
    answer = own.post("/mechanisms/references/mine/remove", follow_redirects=False)
    kept.home.place("references", "mine").chmod(0o700)
    assert answer.status_code == 503 and "could not be deleted (Permission denied)" in words(answer.text)


def test_only_a_reference_made_here_can_be_removed(own):
    kept = library(own)
    mine = make_reference(seed=12)
    mine.id, mine.label = "mine", "responses of a past session"
    folder.save(mine, kept.home.place("references", "mine"))
    assert "Remove" in words(page(own, "/mechanisms/references/mine"))
    assert "Remove" not in words(page(own, "/mechanisms/references/model-x.maker"))
    assert own.post("/mechanisms/references/model-x.maker/remove", follow_redirects=False).status_code == 404
    used = kept.add("My model X", ["text-audit"], "mine")
    said = words(page(own, "/mechanisms/references/mine"))
    assert "Used by My model X" in said
    assert own.post("/mechanisms/references/mine/remove", follow_redirects=False).status_code == 409
    kept.remove(used.id)
    assert send(own, "/mechanisms/references/mine/remove") == "/mechanisms?tab=references"
    assert [h.id for h in kept.references()] == ["model-x.maker"] and not kept.home.place("references", "mine").exists()


def test_the_choice_made_here_counts_on_the_sessions_page(own):
    send(own, "/mechanisms/token-count/switch")
    chosen = session_id(own, "audit1", "fp8_other2")
    text = page(own, f"/sessions/{chosen}/verify")
    assert 'value="token-count" checked' not in text and 'value="first-token" checked' in text
    said = words(part(page(own, press(own, chosen, "token-count").headers["location"]), "Verification"))
    assert "Token count" in said, "it can still be picked for one session"


# the official weights ---------------------------------------------------------------------
@pytest.fixture
def net(monkeypatch):
    """The router's list of models and the hub. It notes what was asked."""
    asked, names = [], {"data": [{"id": "vendor/model-x", "hugging_face_id": "Vendor/Model-X"}]}
    monkeypatch.setattr("oiv.wire.get_json", lambda url, key=None, **_: (asked.append((url, key)), names if url == weights.MODELS else listing(
        large("a.safetensors", ONE, 700_000_000), large("b.safetensors", TWO, 300_000_000)))[1])
    return asked


def test_the_official_weights_are_looked_up_with_a_press_and_shown_from_then_on(own, net):
    card = "/mechanisms/references/model-x.maker"
    before = words(page(own, card))
    assert "Official weights" in before and "Look them up" in before and net == []
    assert send(own, f"{card}/weights") == card
    after = words(page(own, card))
    assert f"Vendor/Model-X, 2 files, 1.0 GB" in after and "Look them up" not in after
    assert hub.fingerprint(hub.Official("Vendor/Model-X", COMMIT, [{"path": "a.safetensors", "size": 1, "sha256": ONE, "git_blob": None},
                                                                  {"path": "b.safetensors", "size": 1, "sha256": TWO, "git_blob": None}])) in after
    assert len(net) == 2 and not any(key for _, key in net)
    assert own.post("/mechanisms/references/nothing/weights", follow_redirects=False).status_code == 404


def test_weights_that_cannot_be_looked_up_are_told_on_the_card(own, monkeypatch):
    def refuse(*_, **__):
        raise wire.WireError("Could not reach openrouter.ai. See that this computer is online.", kind="down")
    monkeypatch.setattr("oiv.wire.get_json", refuse)
    answer = own.post("/mechanisms/references/model-x.maker/weights", follow_redirects=False)
    assert answer.status_code == 502 and "Could not reach openrouter.ai." in words(answer.text) and "Look them up" in words(answer.text)


def test_a_reference_made_on_a_gpu_names_the_version_that_ran(own, net):
    kept = library(own)
    mine = make_reference(seed=12)
    mine.id, mine.kind, mine.weights = "mine", "own-gpu", f"Vendor/Model-X@{COMMIT}"
    folder.save(mine, kept.home.place("references", "mine"))
    before = words(page(own, "/mechanisms/references/mine"))
    assert "Weights that ran" in before and f"Vendor/Model-X@{COMMIT}" in before
    send(own, "/mechanisms/references/mine/weights")
    assert "Vendor/Model-X, 2 files, 1.0 GB" in words(page(own, "/mechanisms/references/mine"))
    assert [url for url, _ in net] == [hub.ADDRESS.format(repo="Vendor/Model-X", revision=COMMIT)]


# another trusted source -------------------------------------------------------------------
@pytest.fixture
def lab(tmp_path):
    """Somebody else's reference service, with one reference for the model the made-up sessions name."""
    with Service() as service:
        theirs = make_reference(seed=12)
        theirs.id, theirs.label = "theirs", "the second lab's run"
        service.add(theirs, tmp_path / "theirs")
        yield service


def test_another_source_can_be_added_and_is_trusted_from_then_on(own, lab):
    assert send(own, "/mechanisms/sources", name="Second Lab", address=lab.url, token=TOKEN) == "/mechanisms"
    box = part(page(own, "/mechanisms"), "Reference source")
    source = library(own).trusted()
    assert (source.name, source.kind, source.address) == ("Second Lab", "other", lab.url) and re.search(rf'value="{source.id}" checked', box)
    assert "Second Lab 1 reference" in words(box) and TOKEN not in box
    chosen = words(part(page(own, f"/sessions/{session_id(own, 'audit1', 'fp8_other2')}/verify"), "Verification"))
    assert "Compared with the second lab's run" in chosen and "Second Lab" not in chosen and "Verify inference" in chosen
    other = session_id(own, "audit1", "fp8_other2")
    press(own, other)
    assert [held["label"] for held in own.app.state.studio.reports.last_for(other)["reference"]] == ["the second lab's run"]


def test_a_source_that_gives_nothing_is_told_and_nothing_changes_hands(own, lab):
    send(own, "/mechanisms/sources", name="Second Lab", address=lab.url, token="a-wrong-token")
    box = part(page(own, "/mechanisms"), "Reference source")
    (source,) = [s for s in library(own).sources() if s.kind == "other"]
    assert library(own).trusted().id == "service" and "OIV fetched nothing from Second Lab." in words(box) and "a-wrong-token" not in box
    assert "command" not in words(box), "a page speaks of no command"
    library(own).home.save_key(source.id, TOKEN)
    send(own, f"/mechanisms/sources/{source.id}/fetch")
    assert "Second Lab 1 reference" in words(part(page(own, "/mechanisms"), "Reference source")) and library(own).trusted().id == source.id
    send(own, f"/mechanisms/sources/{source.id}/remove")
    assert [s.kind for s in library(own).sources()] == ["service", "own"] and not library(own).home.has_key(source.id)
    assert library(own).trusted().id == "service" and not library(own).home.place("sources", source.id).exists()


@pytest.mark.parametrize("fields, said", [
    ({"address": "", "token": "t"}, "Type the address of the source."),
    ({"address": "http://lab.example/refs", "token": "t"}, "Start the service address with https://"),
    ({"address": "https://lab.example/refs", "token": ""}, "Type the token the source gave you."),
    ({"address": "https://lab.example/refs", "token": "two words"}, "Type one word with no spaces.")])
def test_a_source_that_was_not_filled_in_is_asked_for_again(own, fields, said):
    answer = own.post("/mechanisms/sources", data={"name": "Lab", **fields}, follow_redirects=False)
    # the form that kept what was typed waits in a comment for the public call for sources
    assert answer.status_code == 400 and said in words(answer.text) and "two words" not in answer.text
    assert [s.kind for s in library(own).sources()] == ["service", "own"] and not (library(own).home.path / "keys").exists()


def test_only_a_source_added_here_can_be_removed_or_fetched_from(own):
    for source in ("service", "own", "nothing"):
        for act in ("fetch", "remove"):
            assert own.post(f"/mechanisms/sources/{source}/{act}", follow_redirects=False).status_code == 404


def test_each_row_has_a_button_that_attacks_its_mechanism(studio):
    text = page(studio, "/mechanisms")
    found = re.findall(r'(?s)<tr data-key="([^"]+)">(.*?)</tr>', text)
    assert len(found) == 3
    for mechanism, row in found:
        assert re.search(rf'<a class="button[^"]*" href="/attack\?mechanism={mechanism}">ATTACK</a>', row), mechanism
        assert "Attack it" not in row and row.count("/attack") == 1, mechanism


def test_the_three_dots_show_only_for_a_row_that_has_more_to_do(own):
    kept = library(own)
    mine = make_reference(seed=12)
    mine.id, mine.label = "mine", "responses of a past session"
    folder.save(mine, kept.home.place("references", "mine"))
    made = kept.add("My model X", ["token-count", "text-audit"], "mine")
    kept.set_mark("text-audit", "text-audit", 30)
    menus = {key: re.search(r'(?s)<details class="menu">.*?</details>', row) for key, row in re.findall(r'(?s)<tr data-key="([^"]+)">(.*?)</tr>', page(own, "/mechanisms"))}
    assert menus["token-count"] is None and menus["first-token"] is None, "a menu with nothing in it opens an empty box"
    assert "Back to the usual line" in menus["text-audit"][0] and "Remove" in menus[made.id][0] and "Open its reference" in menus[made.id][0]


def test_the_page_offers_no_other_source_until_the_public_call_for_sources(studio):
    for path in ("/mechanisms", "/mechanisms?add=source", "/mechanisms?tab=references"):
        text = page(studio, path)
        assert "Another source" not in words(text) and "add=source" not in text and 'action="/mechanisms/sources"' not in text, path
        assert 'name="token"' not in text and "Trusted source" not in words(text), path
    assert "Reference source" in words(page(studio, "/mechanisms"))
    template = (Path(__file__).parents[1] / "src/oiv/studio/templates/mechanisms.html").read_text(encoding="utf-8")
    kept = " ".join(re.findall(r"(?s)\{#(.*?)#\}", template))
    assert "Another source" in kept and 'action="/mechanisms/sources"' in kept and "public call for sources" in kept, "both wait in a comment"


# the guide ------------------------------------------------------------------------------------
def test_the_guide_has_a_table_of_its_own_once_the_config_names_one(own, tmp_path):
    assert "tab=guide" not in page(own, "/mechanisms") and "Mechanism" in words(page(own, "/mechanisms?tab=guide"))
    root = build_audit_world(tmp_path / "guided")
    config = root / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("[studio]\n", f'[studio]\nguide = "{root}/guide.jsonl"\n', 1), encoding="utf-8")
    written(root / "guide.jsonl", line(), line("sums", name="Sums <b>", needs=["text", "maths"], gives="note", runs_on="", cost="free"))
    client = start(root, admin=True)
    assert re.search(r"Not here yet 2\b", words(page(client, "/mechanisms")))
    text = page(client, "/mechanisms?tab=guide")
    found = rows(text)
    assert found[0] == "Lamp test How warm the words are. The text and the full request Decides Trusted source, GPU About $1"
    assert found[1] == "Sums <b> How warm the words are. The text, for maths prompts Note Not said Free" and "<b>" not in text
    assert "OIV cannot run these yet." in words(text)
    written(root / "guide.jsonl", "{")
    text = page(client, "/mechanisms?tab=guide")
    assert "guide.jsonl, line 1. This is no JSON." in words(text) and not rows(text) and len(rows(page(client, "/mechanisms"))) == 3
