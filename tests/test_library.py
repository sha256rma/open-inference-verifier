"""What a session can be verified with, and who is trusted for it."""
import dataclasses
import json
import shutil

import pytest

from conftest import DECOY_SECRETS, line, write_jsonl
from helpers import QUESTIONS, Maker, make_reference
from oiv.config import ConfigError, load_config
from oiv.evidence import LINES
from oiv.home import Home
from oiv.library import OWN, SERVICE, Library, NotALine
from oiv.references import folder
from oiv.references.probe_runs import Unloadable
from oiv.sessions.probe_runs import discover, load_turns
from oiv.store import Store

CONFIG = """
[studio]
cache = "{root}/cache"
data = "{root}/data"

[service]
name = "Example Lab"

[[source]]
name = "past"
runs = "{root}/runs"
model = "vendor/model-x"

[[reference]]
id = "model-x.maker"
label = "the maker's service"
model = "vendor/model-x"
path = "{root}/references/model-x"
"""


def session_file(path, maker, seed=5, per_question=8, probabilities=True):
    write_jsonl(path, [line(a.question, a.text, ts=1000.0 + i, pt=a.prompt_tokens, first=a.first_token if probabilities else None)
                       for i, a in enumerate(maker.answers(per_question, seed=seed))])


@pytest.fixture
def world(tmp_path):
    folder.save(make_reference(), tmp_path / "references" / "model-x")
    session_file(tmp_path / "runs" / "honest.jsonl", Maker())
    session_file(tmp_path / "runs" / "tilted.jsonl", Maker(tilt=0.3), probabilities=False)
    (tmp_path / "config.toml").write_text(CONFIG.format(root=tmp_path))
    return tmp_path


def open_library(world, **changes):
    config = dataclasses.replace(load_config(world / "config.toml"), **changes)
    store = Store(config.cache / "oiv.sqlite")
    library = Library(config, Home(config.data), store)
    sessions = {s.route: s for source in config.sources for s in discover(source, store)}
    return library, sessions


def asked(session):
    return {turn.question for turn in load_turns(session)}


def by_id(choices):
    return {choice.mechanism.id: choice for choice in choices}


def test_the_source_named_in_the_config_is_trusted_until_somebody_chooses_another(world):
    library, _ = open_library(world)
    assert [(s.id, s.name, s.kind) for s in library.sources()] == [(SERVICE, "Example Lab", "service"), (OWN, "Yourself", "own")]
    assert library.trusted().id == SERVICE
    library.trust(OWN)
    assert open_library(world)[0].trusted().id == OWN, "the choice is kept"
    with pytest.raises(ValueError, match="nobody"):
        library.trust("nobody")


def test_without_a_named_source_a_person_trusts_themselves(world):
    library, _ = open_library(world, service_name=None, references=[])
    assert [s.id for s in library.sources()] == [OWN] and library.trusted().id == OWN


def test_references_in_a_config_that_names_nobody_still_count(world):
    library, sessions = open_library(world, service_name=None)
    assert [s.name for s in library.sources()] == ["Your config file", "Yourself"] and library.trusted().id == SERVICE
    assert {c.how for c in library.choices(sessions["honest"], asked(sessions["honest"]))} == {"saved"}


def test_the_mechanisms_of_the_trusted_source(world):
    library, _ = open_library(world)
    mechanisms = library.mechanisms()
    assert [m.id for m in mechanisms] == ["token-count", "first-token", "text-audit"]
    assert all(m.on and m.source.name == "Example Lab" and m.what and m.needs and m.name for m in mechanisms)


def test_a_mechanism_is_switched_off_and_on_again(world):
    library, _ = open_library(world)
    library.switch("first-token", False)
    assert {m.id: m.on for m in open_library(world)[0].mechanisms()} == {"token-count": True, "first-token": False, "text-audit": True}
    library.switch("first-token", True)
    assert all(m.on for m in library.mechanisms())
    with pytest.raises(ValueError):
        library.switch("palm-reading", False)


def test_the_text_audit_is_what_decides_and_the_other_two_are_notes(world):
    library, _ = open_library(world)
    what = {m.id: m.what for m in library.mechanisms()}
    assert what["text-audit"].endswith("This mechanism decides.") and "decides nothing" not in what["text-audit"]
    assert all(what[note].endswith("It gives a note and decides nothing.") and "the host reports" in what[note] for note in ("token-count", "first-token"))
    needs = {m.id: m.needs for m in library.mechanisms()}
    assert "two responses" not in needs["text-audit"] and needs["text-audit"].startswith("Responses to many prompts of the reference")
    made = build_own(library, methods=["token-count", "text-audit"])
    assert made.what == f"{what['token-count']} {what['text-audit']}" and made.needs == f"{needs['token-count']}. {needs['text-audit']}."
    alone = library.add("Alone", ["text-audit"], made.reference)
    assert alone.needs == needs["text-audit"], "one thing is named the way the table names it elsewhere, without a full stop"


def marks_of(library, mechanism="text-audit"):
    return {m.id: m.marks for m in library.mechanisms()}[mechanism]


def test_a_mark_is_kept_for_each_mechanism(world):
    library, _ = open_library(world)
    library.set_mark("text-audit", "text-audit", 30.0)
    assert marks_of(open_library(world)[0]) == {"text-audit": 30.0}
    library.set_mark("text-audit", "text-audit", None)
    assert marks_of(library) == {}


def test_the_mark_of_the_text_audit_is_a_line_from_the_nearest_to_the_farthest(world):
    library, _ = open_library(world)
    for line in (*LINES, 25):
        library.set_mark("text-audit", "text-audit", line)
        assert marks_of(library) == {"text-audit": line}
    made = build_own(library, methods=["first-token", "text-audit"])
    library.set_mark(made.id, "text-audit", LINES[1])
    assert marks_of(library, made.id) == {"text-audit": LINES[1]}


@pytest.mark.parametrize("line", [9.9, 40.1, 0, -20.0, 2.772, float("nan"), float("inf"), True, "30"])
def test_a_line_the_scale_does_not_have_is_refused_in_a_sentence(world, line):
    library, _ = open_library(world)
    made = build_own(library, methods=["first-token", "text-audit"])
    library.set_mark("text-audit", "text-audit", 30.0)
    for mechanism in ("text-audit", made.id):
        with pytest.raises(NotALine) as refused:
            library.set_mark(mechanism, "text-audit", line)
        assert str(refused.value) == "Set the line between 10 and 40 points."
    assert marks_of(library) == {"text-audit": 30.0} and marks_of(library, made.id) == {}, "what was there stays"


def test_the_mark_of_a_note_stays_as_it_was(world):
    library, _ = open_library(world)
    library.set_mark("token-count", "token-count", 2)
    library.set_mark("first-token", "first-token", 4.5)
    assert (marks_of(library, "token-count"), marks_of(library, "first-token")) == ({"token-count": 2}, {"first-token": 4.5})


def test_what_a_session_can_be_verified_with(world):
    library, sessions = open_library(world)
    choices = library.choices(sessions["honest"], asked(sessions["honest"]))
    assert [(c.mechanism.id, c.how, c.why) for c in choices] == [("token-count", "saved", ""), ("first-token", "saved", ""), ("text-audit", "saved", "")]
    assert {c.reference.id for c in choices} == {"model-x.maker"}


def test_a_session_whose_host_sent_no_probabilities(world):
    library, sessions = open_library(world)
    choices = by_id(library.choices(sessions["tilted"], asked(sessions["tilted"])))
    assert choices["first-token"].how == "cannot" and "probabilities" in choices["first-token"].why
    assert choices["text-audit"].how == "saved"


def test_a_session_whose_host_sent_no_token_counts(world):
    library, sessions = open_library(world)
    choices = by_id(library.choices(dataclasses.replace(sessions["honest"], prompt_tokens=0), asked(sessions["honest"])))
    assert choices["token-count"].how == "cannot" and "no token counts" in choices["token-count"].why
    assert choices["text-audit"].how == choices["first-token"].how == "saved"


def test_a_session_nothing_answered_is_told_so(world):
    library, sessions = open_library(world)
    choices = library.choices(dataclasses.replace(sessions["honest"], ok=0), set())
    assert {(c.how, c.why) for c in choices} == {("cannot", "This session holds no responses.")}


def test_a_session_of_another_model_has_no_reference(world):
    library, sessions = open_library(world)
    other = dataclasses.replace(sessions["honest"], claimed_model="vendor/model-z")
    choices = library.choices(other, asked(sessions["honest"]))
    assert {c.how for c in choices} == {"cannot"} and all(c.reference is None for c in choices)
    assert library.reference_for(other) is None


def test_a_host_that_is_asked_now_is_asked_without_reasoning_no_matter_how_the_session_ran(world):
    with_questions(world)
    library, sessions = open_library(world)
    thinking = dataclasses.replace(sessions["honest"], reasoning=True)
    choices = library.choices(thinking, {"m-hello"}, can_ask=True)
    assert {c.how for c in choices} == {"ask"} and {c.reference.id for c in choices} == {"model-x.maker"}
    assert {c.how for c in library.choices(thinking, {"m-hello"})} == {"cannot"}


def test_a_session_in_the_other_reasoning_mode_is_told_so(world):
    library, sessions = open_library(world)
    thinking = dataclasses.replace(sessions["honest"], reasoning=True)
    choices = library.choices(thinking, asked(sessions["honest"]))
    assert {c.how for c in choices} == {"cannot"} and "reasoning" in choices[0].why


def test_a_session_that_is_the_references_own_run(world):
    whole = make_reference()
    write_jsonl(world / "runs" / "own.jsonl", [line(a.question, a.text, ts=1.0 + i, pt=12) for i, a in enumerate(whole.run.answers)])
    library, sessions = open_library(world)
    choices = library.choices(sessions["own"], asked(sessions["own"]))
    assert {c.how for c in choices} == {"cannot"} and "come from the reference itself" in choices[0].why


def test_a_session_that_asked_other_questions(world):
    library, sessions = open_library(world)
    choices = library.choices(sessions["honest"], {"t7-other"})
    assert {c.how for c in choices} == {"cannot"} and "prompts" in choices[0].why
    can = library.choices(sessions["honest"], set(), can_ask=True)
    assert {c.how for c in can} == {"cannot"}, "this reference does not say what its prompts were"


def with_questions(world):
    tests = {}
    for q in QUESTIONS:
        tests.setdefault(q.split("-")[0], {"temperature": 1.0, "max_tokens": 16, "statistics": ["one-word"], "questions": []})["questions"].append(
            {"id": q, "text": f"What about {q}?"})
    (world / "references" / "model-x" / "questions.json").write_text(json.dumps({"tests": tests}))


def test_a_host_can_be_asked_when_the_reference_knows_its_questions(world):
    with_questions(world)
    library, sessions = open_library(world)
    choices = library.choices(sessions["honest"], set(), can_ask=True)
    assert {c.how for c in choices} == {"ask"}
    assert {c.how for c in library.choices(sessions["honest"], set(), can_ask=False)} == {"cannot"}
    assert {c.how for c in library.choices(sessions["honest"], asked(sessions["honest"]), can_ask=True)} == {"saved"}, "saved responses cost nothing"
    questions = library.questions_of(choices[0].reference)
    assert questions["t1-fruit"][1] == "What about t1-fruit?" and set(questions) == set(QUESTIONS)


def build_own(library, name="mine", model="vendor/model-x", methods=("text-audit",), identifier="mine"):
    reference = make_reference(seed=12)
    reference.id, reference.model, reference.label = identifier, model, "my reference"
    folder.save(reference, library.home.place("references", identifier))
    return library.add(name, list(methods), identifier)


def test_a_mechanism_built_here(world):
    library, sessions = open_library(world)
    made = build_own(library, "My model X", methods=["token-count", "text-audit"])
    mechanisms = {m.id: m for m in library.mechanisms()}
    assert list(mechanisms) == ["token-count", "first-token", "text-audit", made.id]
    mine = mechanisms[made.id]
    assert mine.name == "My model X" and mine.source.id == OWN and mine.methods == ("token-count", "text-audit") and mine.model == "vendor/model-x"
    choices = by_id(library.choices(sessions["honest"], asked(sessions["honest"])))
    assert choices[made.id].how == "saved" and choices[made.id].reference.id == "mine"
    assert made.id not in by_id(library.choices(dataclasses.replace(sessions["honest"], claimed_model="other/model"), set())), \
        "a mechanism for another model is not listed for this session"
    library.trust(OWN)
    assert [m.id for m in library.mechanisms()] == [made.id], "whoever trusts only themselves sees only their own"
    library.remove(made.id)
    assert library.mechanisms() == [] and library.home.place("references", "mine").exists(), "the reference is kept"


def test_a_mechanism_whose_reference_is_gone_says_so(world):
    library, sessions = open_library(world)
    made = build_own(library)
    shutil.rmtree(library.home.place("references", "mine"))
    choice = by_id(library.choices(sessions["honest"], asked(sessions["honest"])))[made.id]
    assert choice.how == "cannot" and "mine" in choice.why


def test_two_mechanisms_with_one_name_are_two(world):
    library, _ = open_library(world)
    first, second = build_own(library, "Same"), build_own(library, "Same")
    assert first.id != second.id


@pytest.mark.parametrize("name, methods, reference", [("", ["text-audit"], "mine"), ("x", [], "mine"), ("x", ["palm-reading"], "mine"), ("x", ["text-audit"], "absent")])
def test_a_mechanism_that_could_not_work_is_refused(world, name, methods, reference):
    library, _ = open_library(world)
    build_own(library)
    with pytest.raises(ValueError):
        library.add(name, methods, reference)


def test_the_list_of_references(world):
    library, _ = open_library(world)
    build_own(library)
    held = library.references()
    assert [(h.id, h.model, h.source.id) for h in held] == [("model-x.maker", "vendor/model-x", SERVICE), ("mine", "vendor/model-x", OWN)]


def test_an_entry_that_leaves_out_what_its_folder_says_shows_what_the_folder_says(world):
    folder.save(dataclasses.replace(make_reference(), kind="own-gpu", weights="sha256:" + "0" * 64, label="the published weights"),
                world / "references" / "model-y")
    entry = CONFIG.format(root=world).replace("references/model-x", "references/model-y").replace("label = \"the maker's service\"\n", "")
    (world / "config.toml").write_text(entry)
    (held,) = open_library(world)[0].references()
    assert (held.kind, held.label) == ("own-gpu", "the published weights")
    (world / "config.toml").write_text(CONFIG.format(root=world).replace("references/model-x", "references/model-y"))
    assert open_library(world)[0].references()[0].label == "the maker's service", "words of the reader's own come first"
    shutil.rmtree(world / "references" / "model-y")
    assert open_library(world)[0].references()[0].kind == "maker-api", "a folder that is gone breaks no list"


def test_another_trusted_source(world):
    library, sessions = open_library(world)
    source = library.add_source("Second Lab", "https://lab.example/references")
    reference = make_reference(seed=13)
    folder.save(reference, library.home.place("sources", source.id) / "model-x")
    library.trust(source.id)
    assert library.trusted().name == "Second Lab" and library.trusted().kind == "other"
    choices = library.choices(sessions["honest"], asked(sessions["honest"]))
    assert {c.how for c in choices} == {"saved"} and choices[0].reference.id == f"{source.id}/model-x"
    library.remove_source(source.id)
    assert library.trusted().id == SERVICE and [s.id for s in library.sources()] == [SERVICE, OWN]
    assert not library.home.place("sources", source.id).exists() and library.home.settings() == {}


def test_a_reference_that_cannot_be_loaded_is_said_and_not_raised(world):
    (world / "references" / "model-x" / "answers.jsonl").write_text("{broken\n")
    library, sessions = open_library(world)
    choices = library.choices(sessions["honest"], asked(sessions["honest"]))
    assert {c.how for c in choices} == {"cannot"} and "model-x.maker" in choices[0].why


def test_a_judge_is_made_once_and_made_again_when_its_reference_changed(world):
    library, sessions = open_library(world)
    info = library.reference_for(sessions["honest"])
    first = library.judge(info)
    assert library.judge(info) is first
    changed = make_reference(seed=99)
    folder.save(changed, world / "references" / "model-x")
    again = library.reference_for(sessions["honest"])
    assert again.fingerprint != info.fingerprint and library.judge(again) is not first
    assert library.judge(again).reference.run.digest == changed.run.digest


def test_a_reference_that_was_deleted_since_is_named_and_is_no_fault_of_the_config(world):
    library, _ = open_library(world)
    build_own(library)
    info = library.info("mine")
    library.remove_reference("mine")
    for again in (lambda: library.judge(info), lambda: library.info("mine")):
        with pytest.raises(Unloadable, match="'mine' no longer exists"):
            again()


def test_choices_somebody_bent_by_hand_are_passed_over(world):
    library, sessions = open_library(world)
    questions = asked(sessions["honest"])
    for odd in ({"sources": [1]}, {"sources": [{"name": "x"}]}, {"sources": 5}, {"trusted": ["x"]}, {"off": 5}, {"off": [["x"]]}, {"mechanisms": "x"},
                {"mechanisms": [{"id": "own-1", "name": "x"}]}, {"marks": [1]}, {"marks": {"text-audit": 5}}, {"marks": {"text-audit": {"text-audit": "high"}}}):
        library.home.write(library.home.path / "settings.json", json.dumps(odd))
        assert library.trusted().id == SERVICE and [s.id for s in library.sources()] == [SERVICE, OWN], odd
        assert [(m.id, m.on, m.marks) for m in library.mechanisms()] == [(method, True, {}) for method in ("token-count", "first-token", "text-audit")], odd
        assert {c.how for c in library.choices(sessions["honest"], questions)} == {"saved"}, odd
        library.switch("text-audit", False)
        library.set_mark("token-count", "token-count", 0.9)
        assert [(m.on, m.marks) for m in library.mechanisms()] == [(True, {"token-count": 0.9}), (True, {}), (False, {})], odd


def test_no_name_and_no_reason_shows_a_secret(world):
    config = world / "config.toml"
    text = config.read_text(encoding="utf-8").replace("Example Lab", f"Example {DECOY_SECRETS[0]}").replace("the maker's service", f"the maker's {DECOY_SECRETS[1]}")
    config.write_text(text, encoding="utf-8")
    library, sessions = open_library(world)
    library.add_source(f"Second {DECOY_SECRETS[2]}", "https://lab.example/references")
    made = build_own(library, f"Mine {DECOY_SECRETS[0]}")
    info = library.reference_for(sessions["honest"])
    said = [info.label, *(s.name for s in library.sources()), *(m.name for m in library.mechanisms()), *(h.label for h in library.references())]
    assert info.label == "the maker's [redacted]" and "Example [redacted]" in said and "Second [redacted]" in said and "Mine [redacted]" in said
    # a reference that is refused in words that repeat what was found in its file
    for answers in (library.home.place("references", "mine"), world / "references" / "model-x"):
        (answers / "answers.jsonl").write_text(json.dumps({"q": [DECOY_SECRETS[2]], "a": "Pear"}) + "\n", encoding="utf-8")
    choices = library.choices(sessions["honest"], asked(sessions["honest"]))
    assert made.id in by_id(choices) and all("[redacted]" in choice.why for choice in choices)
    assert "decoy" not in repr([said, [(choice.why, choice.mechanism) for choice in choices]])


def test_the_name_of_a_source_in_the_config(tmp_path):
    (tmp_path / "config.toml").write_text('[service]\nname = "Example Lab"\n')
    assert load_config(tmp_path / "config.toml").service_name == "Example Lab"
    (tmp_path / "config.toml").write_text('[service]\nname = 5\n')
    with pytest.raises(ConfigError, match="name"):
        load_config(tmp_path / "config.toml")


def test_a_name_that_only_picks_a_host_names_the_same_model():
    from oiv.pipeline import _model
    assert {_model(name) for name in ("vendor/model-x", "Vendor/Model-X:nitro", "model-x:floor ", "vendor/model-x:EXACTO")} == {"model-x"}
    assert _model("vendor/model-x:free") == "model-x:free", "this one can be served in another way"
