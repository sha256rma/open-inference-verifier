"""Building a mechanism here, out of answers somebody trusts."""
import dataclasses

import pytest

from conftest import line, write_jsonl
from helpers import QUESTIONS, TESTS, Maker
from made_up_host import KEY, Model, refusal, shown_of
from oiv import ask, building
from oiv.building import NotBuilt, Order, Size
from oiv.questions import from_lists, load
from oiv.studio.jobs import Job
from oiv.verify import as_turns
from test_library import open_library, world  # noqa: F401  the made-up data folder

PRICE = ask.Price(2e-6, 6e-6)
SMALL = Size(words=6, texts=4, word=(10, 5), text=(10, 5), honest=2)


def order(host, **changes) -> Order:
    return Order(**{"name": "My model X", "model": "vendor/model-x", "methods": ("token-count", "first-token", "text-audit"), "label": "Alpha",
                    "kind": "trusted-host", "size": SMALL, "host": ask.Host(host.url, "vendor/model-x", key=KEY), "price": PRICE, **changes})


def questions_of(library, made):
    """The questions a mechanism built here was built with."""
    return load(library.home.place("references", made.reference) / "questions.json")


def answers(host, questions, times, taste):
    """What a session of another day would hold, from the same model or from another."""
    model = Model(taste=taste)
    try:
        from oiv.references.model import Answer
        found = []
        for _ in range(times):
            for _, name, text, _ in questions.questions():
                words, shares = model.liked(text)
                found.append(Answer(name, " ".join(model.rng.choices(words, shares)[0] for _ in range(1 if text.endswith("one word.") else 6)),
                                    host.template + -(-len(text) // 4), None))
        return as_turns(found)
    finally:
        model._server.server_close()


def test_a_mechanism_is_built_from_a_host_somebody_trusts(world):
    library, _ = open_library(world)
    with Model() as host:
        job, told = Job("build", "one"), []
        tell = job.tell
        job.tell = lambda said=None, **view: (tell(said, **view), told.append((said, job.view)))
        made = building.from_host(library, order(host), job)
        sent = [asked for asked in host.requests if "Write" not in asked.body["messages"][0]["content"][:5]]
    assert (made.name, made.source.id, made.on) == ("My model X", "own", True) and made.methods == ("token-count", "first-token", "text-audit")
    info = library.info(made.reference)
    assert (info.label, info.kind, info.model) == ("Alpha", "trusted-host", "vendor/model-x") and len(info.honest_digests) == 2
    assert len(info.questions) == 10 and info.facts["answers"] == 100 and len(sent) == 200 and all(info.usable.values())
    said = [said for said, _ in told if said]
    assert said[0] == "The model is writing new questions" and any("Asking Alpha" in s for s in said) and said[-1] == "Done"
    views = [view for _, view in told]
    assert views[-1]["answers"] == views[-1]["total"] == 200 and all(a["answers"] <= b["answers"] for a, b in zip(views, views[1:]))


def test_it_tells_the_same_model_from_another(world):
    library, _ = open_library(world)
    with Model() as host:
        made = building.from_host(library, order(host, size=Size(words=12, texts=12, word=(12, 6), text=(12, 12))), Job("build", "one"))
        reference = library.info(made.reference)
        questions = questions_of(library, made)
        judge = library.judge(reference, ("text-audit",))
        honest = judge.judge(answers(host, questions, 6, taste=1), ("text-audit",))
        assert honest.outcome == "match" and honest.parts[0].detail["baseline"] == "samples"
        assert judge.judge(answers(host, questions, 6, taste=2), ("text-audit",)).outcome == "differs"


def test_openings_get_more_honest_answers_than_questions_for_one_word(world):
    library, _ = open_library(world)
    size = Size(words=3, texts=2, word=(8, 2), text=(9, 4))
    with Model() as host:
        wanted = order(host, size=size, questions=from_lists(3, 2, seed=9))
        assert building.expected(wanted) == (5, 3 * (8 + 3 * 2) + 2 * (9 + 3 * 4)) and building.most(library, wanted).requests == 84
        made = building.from_host(library, wanted, Job("build", "one"))
    each = library.info(made.reference).honest_each
    assert sorted(each.values()) == [6, 6, 6, 12, 12]
    assert all(size.honest == 3 and size.text[1] * 3 // 6 >= 2 for size in building.SIZES.values()), "a host can be judged on two answers or more"


def test_the_key_is_in_no_file_and_the_questions_are_kept(world):
    library, _ = open_library(world)
    with Model() as host:
        made = building.from_host(library, order(host), Job("build", "one"))
    kept = library.home.place("references", made.reference)
    assert not any(shown_of(KEY, path.read_text(errors="replace")) for path in library.home.path.rglob("*") if path.is_file())
    assert (kept / "questions.json").is_file() and questions_of(library, made).count == 10
    assert not library.home.place("building").exists() or not list(library.home.place("building").iterdir()), "nothing is left lying around"


def test_questions_that_are_there_are_asked_as_they_are(world):
    library, _ = open_library(world)
    questions = from_lists(5, 5, seed=9)
    with Model() as host:
        made = building.from_host(library, order(host, questions=questions), Job("build", "one"))
        assert not [asked for asked in host.requests if asked.body["messages"][0]["content"].startswith("Write")]
    assert questions_of(library, made).digest == questions.digest


def test_the_most_it_can_cost_is_known_before_and_never_passed(world):
    library, _ = open_library(world)
    with Model() as host:
        wanted = order(host, questions=from_lists(6, 4, seed=9))
        most = building.most(library, wanted)
        assert most.requests == 200 and most.dollars > 0 and round(most.dollars * 100) == pytest.approx(most.dollars * 100)
        building.from_host(library, wanted, Job("build", "one"))
        assert 0 < host.billed <= most.dollars
    fresh = building.most(library, order(host))
    assert fresh.requests > 200, "writing the questions costs a little as well"
    assert building.most(library, order(host, price=ask.Price(0, 0))).dollars == 0


def test_a_host_that_bills_more_than_its_price_is_stopped(world):
    library, _ = open_library(world)
    with Model(price=(2e-5, 6e-5)) as host:
        wanted = order(host, questions=from_lists(6, 4, seed=9))
        most = building.most(library, wanted).dollars
        with pytest.raises(NotBuilt):
            building.from_host(library, wanted, Job("build", "one"))
        assert host.billed <= most
    assert not library.home.settings().get("mechanisms")


def test_it_can_be_stopped_and_goes_on_from_there(world):
    library, _ = open_library(world)
    with Model() as host:
        wanted, job = order(host), Job("build", "one")
        tell = job.tell

        def watch(said=None, **view):
            tell(said, **view)
            if view.get("answers", 0) >= 60:
                job.stop.set()

        job.tell = watch
        with pytest.raises(NotBuilt, match="kept"):
            building.from_host(library, wanted, job)
        asked = len([a for a in host.requests if not a.body["messages"][0]["content"].startswith("Write")])
        assert 60 <= asked < 200 and not library.home.settings().get("mechanisms")
        assert building.most(library, wanted).requests <= 200 - 60, "what is there already is not asked again"
        made = building.from_host(library, wanted, Job("build", "one"))
        assert len([a for a in host.requests if not a.body["messages"][0]["content"].startswith("Write")]) == 200
    assert library.info(made.reference).facts["answers"] == 100


def test_a_key_that_is_refused_is_said_in_plain_words(world):
    library, _ = open_library(world)
    with Model() as host:
        host.bend = lambda number, asked: refusal(401, "No auth credentials found")
        with pytest.raises(NotBuilt, match="key"):
            building.from_host(library, order(host), Job("build", "one"))
    assert not library.home.settings().get("mechanisms")


def test_a_method_the_host_gives_nothing_for_is_left_out(world):
    library, _ = open_library(world)
    with Model(probabilities=False) as host:
        host.bend = lambda number, asked: None
        good = host.good
        host.good = lambda number, asked, **more: {**(answer := good(number, asked, **more)), "choices": [{**answer["choices"][0], "logprobs": None}]}
        made = building.from_host(library, order(host), Job("build", "one"))
        assert made.methods == ("token-count", "text-audit")
        with pytest.raises(NotBuilt, match="token probabilities"):
            building.from_host(library, order(host, methods=("first-token",)), Job("build", "two"))


def test_a_past_session_can_be_the_reference_for_nothing(world):
    write_jsonl(world / "runs" / "trusted.jsonl", [line(a.question, a.text, ts=1000.0 + i, pt=a.prompt_tokens, first=a.first_token)
                                                   for i, a in enumerate(Maker().answers(20, seed=8))])
    (world / "runs" / "questions.json").write_text(__import__("json").dumps({"tests": {
        test: {**spec, "questions": [{"id": q, "text": f"The text of {q}"} for q in QUESTIONS if q.startswith(test)]} for test, spec in TESTS.items()}}))
    config = (world / "config.toml").read_text().replace('model = "vendor/model-x"\n\n[[ref', f'model = "vendor/model-x"\nquestions = "{world}/runs/questions.json"\n\n[[ref')
    (world / "config.toml").write_text(config)
    library, sessions = open_library(world)
    made = building.from_session(library, "From a session", ("token-count", "text-audit"), sessions["trusted"], "A run of last week", Job("build", "one"))
    info = library.info(made.reference)
    assert (info.label, info.kind, info.facts["answers"]) == ("A run of last week", "trusted-host", 40) and len(info.honest_digests) == 3
    assert set(info.honest_each.values()) == {12}, "most of a session goes into its honest runs"
    short = building.from_session(library, "From a short one", ("text-audit",), sessions["honest"], "Another", Job("build", "two"))
    assert library.info(short.reference).facts["answers"] == 40 and not library.info(short.reference).honest_digests


def test_a_session_with_no_question_texts_is_refused(world):
    library, sessions = open_library(world)
    with pytest.raises(NotBuilt, match="text of its questions"):
        building.from_session(library, "No texts", ("text-audit",), sessions["honest"], "Another", Job("build", "one"))
    assert dataclasses.asdict(SMALL)["words"] == 6
