"""Building a mechanism here, out of answers somebody trusts."""
import dataclasses
import math
import random

import numpy as np
import pytest

from conftest import line, write_jsonl
from helpers import QUESTIONS, TESTS, Maker
from made_up_host import KEY, Model, refusal, shown_of
from oiv import ask, building
from oiv.building import NotBuilt, Order, Size
from oiv.evidence import HOST_PART, LINE, LINES, Rule
from oiv.mechanisms.samples import LEAST_QUESTIONS, POOL
from oiv.questions import from_lists, load
from oiv.studio.jobs import Job
from oiv.studio.words import OUTCOMES
from oiv.verify import as_turns
from test_library import open_library, world  # noqa: F401  the made-up data folder

PRICE = ask.Price(2e-6, 6e-6)
SMALL = Size(words=6, texts=4, each=14)
ALL = ("token-count", "first-token", "text-audit")


def order(host, **changes) -> Order:
    return Order(**{"name": "My model X", "model": "vendor/model-x", "methods": ("token-count", "first-token", "text-audit"), "label": "Alpha",
                    "kind": "trusted-host", "size": SMALL, "host": ask.Host(host.url, "vendor/model-x", key=KEY), "price": PRICE, **changes})


def questions_of(library, made):
    """The questions a mechanism built here was built with."""
    return load(library.home.place("references", made.reference) / "questions.json")


def answers(host, questions, times, taste):
    """What a session of another day would hold, from the same model or from another."""
    model = Model(taste=taste)
    model.rng = random.Random(f"another day {taste}")
    try:
        from oiv.references.model import Answer
        found = []
        for _ in range(times):
            for _, name, text, _ in questions.questions():
                words, shares = model.liked(text)
                said = " ".join(model.rng.choices(words, shares)[0] for _ in range(1 if text.endswith("one word.") else 6))
                listed = {word: math.log(share) + model.rng.uniform(-0.01, 0.01) for word, share in zip(words, shares)}
                found.append(Answer(name, said, host.template + -(-len(text) // 4), listed))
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
    assert (made.name, made.source.id, made.on) == ("My model X", "own", True) and made.methods == ALL
    info = library.info(made.reference)
    assert (info.label, info.kind, info.model) == ("Alpha", "trusted-host", "vendor/model-x") and len(info.honest_digests) == 1
    assert len(info.questions) == 10 and info.facts["answers"] == 140 and len(sent) == 200 and all(info.usable.values())
    assert set(info.held_each.values()) == {14}, "the reference's own run holds what the text audit reads"
    said = [said for said, _ in told if said]
    assert said[0] == "The model writes new questions" and "Asking Alpha" in said and said[-1] == "Done"
    assert "Asking Alpha again, to see how much its token probabilities vary" in said
    views = [view for _, view in told]
    assert views[-1]["answers"] == views[-1]["total"] == 200 and all(a["answers"] <= b["answers"] for a, b in zip(views, views[1:]))


def test_it_tells_the_same_model_from_another(world, monkeypatch):
    run = ask.run
    # One request at a time, so the model says the same on every run of this test.
    monkeypatch.setattr(ask, "run", lambda *given, **how: run(*given, **{**how, "workers": 1}))
    library, _ = open_library(world)
    usual = building.SIZES["usual"]
    with Model() as host:
        made = building.from_host(library, order(host, size=usual), Job("build", "one"))
        questions = questions_of(library, made)
        judge = library.judge(library.info(made.reference))
        same, other = (judge.judge(answers(host, questions, usual.each // HOST_PART, taste), ALL) for taste in (1, 2))
        noted = [judge.judge(answers(host, questions, 1, taste), ("first-token",)).parts[0] for taste in (1, 2)]
    assert [OUTCOMES[result.outcome] for result in (same, other)] == ["Matches", "Differs"]
    assert [OUTCOMES[part.outcome] for part in same.parts] == ["Same", "Same", "Matches"]
    assert same.parts[2].value >= LINE and other.parts[2].value <= -LINE
    assert other.answers < same.answers < same.total == usual.room, "both stop as soon as the evidence is enough"
    assert [OUTCOMES[part.outcome] for part in noted] == ["Same", "Not the same"], "the honest answers show how much the numbers of the same model vary"
    assert noted[0].detail["baseline"] == "samples" and noted[0].detail["questions"] == usual.questions


# how much is asked ----------------------------------------------------------------------------
def reached(room: int, line: float, readings: int = 4000) -> float:
    """The share of readings of an honest host that reach a line within so many answers. An honest answer is as likely
    to lie high among the reference's answers as low, so each place is drawn evenly here."""
    rule, draw = Rule(line=line), np.random.default_rng(3)
    points = np.array([rule.points((step + 0.5) / 1000) for step in range(1000)])
    trail = points[draw.integers(0, 1000, (readings, room))].cumsum(1)
    first = lambda there: np.where(there.any(1), there.argmax(1), room)
    return float((first(trail >= line) < first(trail <= -line)).mean())


def test_each_size_leaves_an_honest_reading_room_to_reach_its_line():
    small, usual, large = (building.SIZES[name] for name in ("small", "usual", "large"))
    assert (usual.questions, usual.each) == (40, 20) and (small.questions, small.each) == (24, 20) and (large.questions, large.each) == (60, 32)
    assert [size.room for size in (small, usual, large)] == [120, 200, 480] and usual.room == usual.questions * (usual.each // HOST_PART)
    assert reached(small.room, LINE) > 0.85 and reached(usual.room, LINE) > 0.97
    assert reached(usual.room, LINES[1]) < 0.95 < reached(large.room, LINES[1]), "the farthest line is what the large size is for"


def test_the_honest_answers_are_only_what_the_first_token_note_needs():
    sizes = building.SIZES.values()
    assert all(size.again == POOL and size.questions >= LEAST_QUESTIONS for size in sizes)
    assert [size.answers(size.questions) for size in sizes] == [624, 1040, 2280]
    assert [size.answers(size.questions, note=False) for size in sizes] == [480, 800, 1920], "the text audit reads the reference's own run alone"


def test_a_mechanism_without_the_first_token_note_asks_for_no_honest_answers(world):
    library, _ = open_library(world)
    with Model() as host:
        wanted = order(host, methods=("token-count", "text-audit"), questions=from_lists(6, 4, seed=9))
        assert building.expected(wanted) == (10, 140) and building.most(library, wanted).requests == 140
        assert building.expected(order(host, questions=from_lists(6, 4, seed=9))) == (10, 200)
        job = Job("build", "one")
        made = building.from_host(library, wanted, job)
        assert len(host.requests) == 140 and job.view["answers"] == job.view["total"] == 140
    info = library.info(made.reference)
    assert info.facts["answers"] == 140 and not info.honest_digests


def test_the_honest_run_holds_a_few_answers_to_every_question(world):
    library, _ = open_library(world)
    size = Size(words=3, texts=2, each=9, again=4)
    with Model() as host:
        wanted = order(host, size=size, questions=from_lists(3, 2, seed=9))
        assert building.expected(wanted) == (5, 5 * (9 + 4)) and building.most(library, wanted).requests == 65
        made = building.from_host(library, wanted, Job("build", "one"))
    info = library.info(made.reference)
    assert set(info.held_each.values()) == {9} and set(info.honest_each.values()) == {4} and len(info.honest_digests) == 1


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
        with pytest.raises(NotBuilt, match="keeps what came so far"):
            building.from_host(library, wanted, job)
        asked = len([a for a in host.requests if not a.body["messages"][0]["content"].startswith("Write")])
        assert 60 <= asked < 200 and not library.home.settings().get("mechanisms")
        assert building.most(library, wanted).requests <= 200 - 60, "what is there already is not asked again"
        made = building.from_host(library, wanted, Job("build", "one"))
        assert len([a for a in host.requests if not a.body["messages"][0]["content"].startswith("Write")]) == 200
    assert library.info(made.reference).facts["answers"] == 140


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
        job, questions = Job("build", "one"), from_lists(6, 4, seed=9)
        made = building.from_host(library, order(host, questions=questions), job)
        assert made.methods == ("token-count", "text-audit")
        assert len(host.requests) == 140 and job.view["answers"] == job.view["total"] == 140, "the honest answers would show nothing, so nobody is asked for them"
        assert not library.info(made.reference).honest_digests
        with pytest.raises(NotBuilt, match="token probabilities"):
            building.from_host(library, order(host, methods=("first-token",)), Job("build", "two"))


def test_a_past_session_can_be_the_reference_for_nothing(world):
    enough = building.EACH + POOL
    more = [a for a in Maker().answers(4, seed=9) if a.question == "t1-fruit"]  # one question was asked more often than the others
    for name, each in (("trusted", enough), ("nearly", enough - 1)):
        write_jsonl(world / "runs" / f"{name}.jsonl", [line(a.question, a.text, ts=1000.0 + i, pt=a.prompt_tokens, first=a.first_token)
                                                       for i, a in enumerate([*Maker().answers(each, seed=8), *more])])
    (world / "runs" / "questions.json").write_text(__import__("json").dumps({"tests": {
        test: {**spec, "questions": [{"id": q, "text": f"The text of {q}"} for q in QUESTIONS if q.startswith(test)]} for test, spec in TESTS.items()}}))
    config = (world / "config.toml").read_text().replace('model = "vendor/model-x"\n\n[[ref', f'model = "vendor/model-x"\nquestions = "{world}/runs/questions.json"\n\n[[ref')
    (world / "config.toml").write_text(config)
    library, sessions = open_library(world)
    held = lambda made: (set(library.info(made.reference).held_each.values()), set(library.info(made.reference).honest_each.values()))
    made = building.from_session(library, "From a session", ("token-count", "text-audit"), sessions["trusted"], "A run of last week", Job("build", "one"))
    info = library.info(made.reference)
    assert (info.label, info.kind, info.facts["answers"]) == ("A run of last week", "trusted-host", enough * len(QUESTIONS) + 4) and not info.honest_digests
    assert held(made) == ({enough, enough + 4}, {0}), "the text audit reads the reference's own run, so the whole session goes there"
    noted = building.from_session(library, "With the note", ALL, sessions["trusted"], "A run of last week", Job("build", "two"))
    assert held(noted) == ({building.EACH, building.EACH + 4}, {POOL}), "the honest run gets the last few answers to each question and no more"
    assert len(library.info(noted.reference).honest_digests) == 1 and noted.methods == ALL
    last = [a.text for a in more[-2:]]
    assert [a.text for a in library.judge(library.info(noted.reference)).reference.honest[0].answers if a.question == "t1-fruit"][-2:] == last
    whole = building.from_session(library, "Nearly enough", ALL, sessions["nearly"], "Another", Job("build", "three"))
    assert held(whole) == ({enough - 1, enough + 3}, {0}), "the note takes no answers from a session that holds no more than the usual size asks for"
    short = building.from_session(library, "From a short one", ALL, sessions["honest"], "Another", Job("build", "four"))
    assert library.info(short.reference).facts["answers"] == 40 and not library.info(short.reference).honest_digests


def test_a_session_with_no_question_texts_is_refused(world):
    library, sessions = open_library(world)
    with pytest.raises(NotBuilt, match="text of its questions"):
        building.from_session(library, "No texts", ("text-audit",), sessions["honest"], "Another", Job("build", "one"))
    assert dataclasses.asdict(SMALL)["words"] == 6
