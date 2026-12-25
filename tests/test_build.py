"""A reference folder made from run files: what goes in and what is refused."""
import errno
import json
import os
import random
import re
from pathlib import Path

import pytest

import repo_rules
from conftest import line, write_jsonl
from helpers import Maker, make_reference, texts
from oiv import fetch
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.questions import QuestionSet, load as load_questions
from oiv.references import build as builder, folder
from oiv.references.build import BuildError, build, split
from oiv.references.model import Answer, Run, change

ROOT = Path(__file__).resolve().parents[1]
STANDS_FOR = {"w": ("t1-fruit", "t1-tool"), "c": ("t3-rivers", "t3-winter")}      # what the made-up maker knows how to answer


def asked(words: int = 24, texts: int = 16) -> QuestionSet:
    """A question set of the two kinds a fresh one has. The texts are made up and never reach a model."""
    def listed(test: str, count: int) -> list[dict]:
        return [{"id": f"{test}-{n:02d}", "text": f"Made-up question {n} of test {test}."} for n in range(count)]
    return QuestionSet("made up", {
        "w": {"temperature": 1.0, "max_tokens": 8, "statistics": ["one-word"], "questions": listed("w", words)},
        "c": {"temperature": 1.0, "max_tokens": 20, "statistics": ["hamming-50", "first-word"], "questions": listed("c", texts)},
    })


def replies(maker: Maker, questions: QuestionSet, per_question: int, seed: int) -> list[Answer]:
    """What a made-up maker answers to a set, each question some number of times in a shuffled order."""
    rng = random.Random(seed)
    order = [(test, name) for test, name, _, _ in questions.questions() for _ in range(per_question)]
    rng.shuffle(order)
    out = []
    for test, name in order:
        known = STANDS_FOR[test][int(name[-2:]) % 2]
        out.append(Answer(name, maker.answer(known, rng), maker.prompt_tokens, maker.first_token(known, rng)))
    return out


def run_file(path: Path, answers: list[Answer], began: float = 1_800_000_000.0, **changes) -> Path:
    """The answers as a run file, in the format answers from a host are kept in."""
    records = [line(a.question, a.text, ts=began + n, provider="Alpha", pt=a.prompt_tokens, first=a.first_token, id=f"resp-{n}")
               for n, a in enumerate(answers)]
    write_jsonl(path, [{**record, **changes} for record in records])
    return path


SET = asked()
SMALL = asked(2, 2)
ABOUT = dict(id="model-x.alpha", label="Alpha's service", kind="maker-api", model="vendor/model-x")


@pytest.fixture
def runs(tmp_path):
    """A reference run of 12 answers to each of four questions, and three honest runs of 5."""
    return [run_file(tmp_path / "runs" / "ref" / "answers.jsonl", replies(Maker(), SMALL, 12, seed=1))] + [
        run_file(tmp_path / "runs" / f"again-{n}" / "answers.jsonl", replies(Maker(), SMALL, 5, seed=10 + n)) for n in range(3)]


def beside(into: Path) -> list[str]:
    """Everything in the folder a reference is built in, so that a leftover shows."""
    return sorted(path.name for path in into.parent.iterdir()) if into.parent.exists() else []


# building -----------------------------------------------------------------------------------
def test_one_run_makes_a_reference_that_draws_its_baseline_from_its_own_halves(runs, tmp_path):
    into = tmp_path / "references" / "model-x.alpha"
    reference = build(into, questions=SMALL, runs=runs[:1], **ABOUT)
    assert (reference.id, reference.label, reference.kind, reference.model) == ("model-x.alpha", "Alpha's service", "maker-api", "vendor/model-x")
    assert reference.run.answers == replies(Maker(), SMALL, 12, seed=1) and reference.honest == [] == reference.altered
    assert reference.run.path == into / "answers.jsonl" and reference.reasoning is False and reference.weights is None
    assert sorted(path.name for path in into.iterdir()) == ["answers.jsonl", "honest", "questions.json", "reference.json"]
    result = TextAudit(reference).score(texts(replies(Maker(), SMALL, 5, seed=2)))
    assert result.detail["baseline"] == "halves" and result.detail["questions"] == 4


def test_four_runs_make_a_reference_with_three_honest_runs_that_reads_back_the_same(runs, tmp_path):
    into = tmp_path / "model-x.alpha"
    reference = build(into, questions=SMALL, runs=runs, same_service=["Alpha"], source={"address": "https://alpha.example/v1"}, **ABOUT)
    assert [(run.name, len(run.answers)) for run in reference.honest] == [("run-1", 20), ("run-2", 20), ("run-3", 20)]
    assert [run.answers for run in reference.honest] == [replies(Maker(), SMALL, 5, seed=10 + n) for n in range(3)]
    back = folder.load(into)
    assert back.run.digest == reference.run.digest and [r.digest for r in back.honest] == [r.digest for r in reference.honest]
    assert back.tests == {"w": {"temperature": 1.0, "max_tokens": 8, "statistics": ["one-word"]},
                          "c": {"temperature": 1.0, "max_tokens": 20, "statistics": ["hamming-50", "first-word"]}}
    assert back.same_service == ["Alpha"]
    assert back.source["answers"] == 48 and back.source["host"] == "Alpha" and back.source["address"] == "https://alpha.example/v1"
    assert (back.source["first"], back.source["last"]) == (1_800_000_000.0, 1_800_000_047.0) and "left_out" not in back.source
    assert TextAudit(back).score(texts(replies(Maker(), SMALL, 5, seed=3))).detail["baseline"] == "honest"


def test_ten_honest_runs_keep_their_order_when_the_folder_is_read_again(tmp_path):
    many = [run_file(tmp_path / f"{n}.jsonl", replies(Maker(), SMALL, 12 if n == 0 else 2, seed=n)) for n in range(12)]
    reference = build(tmp_path / "reference", questions=SMALL, runs=many, **ABOUT)
    assert [run.name for run in reference.honest][:2] == ["run-01", "run-02"] and len(reference.honest) == 11
    assert [run.answers for run in folder.load(tmp_path / "reference").honest] == [replies(Maker(), SMALL, 2, seed=n) for n in range(1, 12)]


def test_the_questions_sit_beside_the_answers_and_can_be_asked_again(runs, tmp_path):
    build(tmp_path / "reference", questions=SMALL, runs=runs, **ABOUT)
    kept = load_questions(tmp_path / "reference" / "questions.json")
    assert kept.tests == SMALL.tests and kept.digest == SMALL.digest and kept.name == "made up"


def test_the_names_of_the_run_files_do_not_go_into_the_folder(runs, tmp_path):
    into = tmp_path / "reference"
    build(into, questions=SMALL, runs=runs, **ABOUT)
    held = " ".join(str(path.relative_to(into)) for path in into.rglob("*")) + (into / "reference.json").read_text(encoding="utf-8")
    assert "again-" not in held and str(tmp_path) not in held


def test_an_own_gpu_reference_keeps_the_hash_of_its_weights_and_is_refused_without_one(runs, tmp_path):
    about = dict(ABOUT, kind="own-gpu", label="the published weights")
    assert build(tmp_path / "reference", questions=SMALL, runs=runs, weights="sha256:" + "0" * 64, **about).weights == "sha256:" + "0" * 64
    with pytest.raises(BuildError, match="needs the hash of the weights"):
        build(tmp_path / "other", questions=SMALL, runs=runs, **about)
    assert "other" not in beside(tmp_path / "other")


def test_answers_that_were_made_with_reasoning_make_a_reasoning_reference(runs, tmp_path):
    # Sessions are paired with a reference by the reasoning tokens their answers report, so a reference goes by them too.
    thinking = run_file(tmp_path / "thinking.jsonl", replies(Maker(), SMALL, 12, seed=1), rt=40)
    assert build(tmp_path / "one", questions=SMALL, runs=[thinking], **ABOUT).reasoning is True
    assert build(tmp_path / "two", questions=SMALL, runs=runs[:1], reasoning=True, **ABOUT).reasoning is True


def test_failed_lines_and_answers_to_other_questions_stay_out(tmp_path):
    path = run_file(tmp_path / "run.jsonl", replies(Maker(), SMALL, 12, seed=1))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line("w-00", "", status=429)) + "\n" + json.dumps(line("w-99", "Pear")) + "\n" + '{"ts": 1800000000.0, "t": "w", "q"')
    reference = build(tmp_path / "reference", questions=SMALL, runs=[path], **ABOUT)
    assert reference.run.answers == replies(Maker(), SMALL, 12, seed=1) and reference.source["answers"] == 48


# runs that stopped early --------------------------------------------------------------------
def test_questions_with_too_few_answers_are_left_out_and_the_source_says_so(runs, tmp_path):
    full = replies(Maker(), SMALL, 12, seed=1)
    seen, short = {}, []
    for answer in full:      # the run stopped before c-01 had its eighth answer
        seen[answer.question] = seen.get(answer.question, 0) + 1
        if answer.question != "c-01" or seen["c-01"] <= 7:
            short.append(answer)
    into = tmp_path / "reference"
    reference = build(into, questions=SMALL, runs=[run_file(tmp_path / "short.jsonl", short), *runs[1:]], **ABOUT)
    assert set(reference.run.texts()) == {"w-00", "w-01", "c-00"}
    assert all("c-01" not in run.texts() for run in reference.honest)
    assert [name for _, name, _, _ in load_questions(into / "questions.json").questions()] == ["w-00", "w-01", "c-00"]
    assert reference.source["left_out"] == "1 of 4 questions has fewer than 8 answers in the reference's run, so it was left out."
    assert reference.source["answers"] == 36


def test_a_test_with_no_question_left_is_not_declared(tmp_path):
    kept = [a for a in replies(Maker(), SMALL, 12, seed=1) if a.question.startswith("w-")]
    reference = build(tmp_path / "reference", questions=SMALL, runs=[run_file(tmp_path / "run.jsonl", kept)], **ABOUT)
    assert list(reference.tests) == ["w"]
    assert reference.source["left_out"] == "2 of 4 questions have fewer than 8 answers in the reference's run, so they were left out."


def test_an_honest_run_that_stopped_at_its_start_is_left_out_and_the_source_says_so(runs, tmp_path):
    # A run with a handful of answers says little about how far honest samples fall apart, and it would widen the yardstick.
    begun = run_file(tmp_path / "begun.jsonl", replies(Maker(), SMALL, 5, seed=20)[:3])
    reference = build(tmp_path / "reference", questions=SMALL, runs=[*runs, begun], **ABOUT)
    assert len(reference.honest) == 3
    assert reference.source["left_out"] == ("1 of 4 honest runs has 2 answers or more for fewer than half of the questions, "
                                            "so it was left out.")


def test_a_run_too_short_for_any_question_makes_no_reference(tmp_path):
    path = run_file(tmp_path / "run.jsonl", replies(Maker(), SMALL, 7, seed=1))
    with pytest.raises(BuildError, match="No question of the 4 has 8 answers or more in the reference's run. OIV has nothing to compare a session with. Collect more"):
        build(tmp_path / "references" / "x", questions=SMALL, runs=[path], **ABOUT)
    assert not (tmp_path / "references").exists()


# what is refused, and what a refusal leaves behind ------------------------------------------
def test_a_folder_that_exists_is_left_alone(runs, tmp_path):
    into = tmp_path / "references" / "model-x.alpha"
    build(into, questions=SMALL, runs=runs, **ABOUT)
    before = {path: path.read_bytes() for path in into.rglob("*") if path.is_file()}
    with pytest.raises(BuildError) as refused:
        build(into, questions=SMALL, runs=runs[:1], **dict(ABOUT, label="Another label"))
    assert str(into) in str(refused.value) and "left it alone" in str(refused.value) and "another name" in str(refused.value)
    assert {path: path.read_bytes() for path in into.rglob("*") if path.is_file()} == before
    assert beside(into) == ["model-x.alpha"]


@pytest.mark.parametrize("what", ["file", "link"])
def test_a_file_or_a_link_in_its_place_is_left_alone_too(runs, tmp_path, what):
    into = tmp_path / "references" / "x"
    into.parent.mkdir()
    into.write_text("a note", encoding="utf-8") if what == "file" else into.symlink_to(tmp_path / "nowhere")
    with pytest.raises(BuildError, match="left it alone"):
        build(into, questions=SMALL, runs=runs, **ABOUT)
    assert beside(into) == ["x"] and (into.is_symlink() or into.read_text(encoding="utf-8") == "a note")


def test_an_empty_folder_in_its_place_is_taken(runs, tmp_path):
    into = tmp_path / "references" / "x"
    into.mkdir(parents=True)
    assert build(into, questions=SMALL, runs=runs, **ABOUT).run.path == into / "answers.jsonl"
    assert beside(into) == ["x"]


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a folder this account may not write to")
def test_a_folder_that_cannot_be_written_is_refused_in_a_sentence(runs, tmp_path):
    home = tmp_path / "references"
    home.mkdir()
    home.chmod(0o555)
    try:
        for into in (home / "x", home / "deeper" / "x"):
            with pytest.raises(BuildError) as refused:
                build(into, questions=SMALL, runs=runs, **ABOUT)
            assert str(refused.value).startswith(f"OIV could not write under {into.parent} (") and "\n" not in str(refused.value)
            assert "Choose another folder" in str(refused.value) and refused.value.__cause__ is None
    finally:
        home.chmod(0o755)
    assert beside(home / "x") == []


def test_a_place_below_a_file_is_refused_in_a_sentence(runs, tmp_path):
    (tmp_path / "note").write_text("a note", encoding="utf-8")
    with pytest.raises(BuildError, match="OIV could not write under"):
        build(tmp_path / "note" / "x", questions=SMALL, runs=runs, **ABOUT)
    assert (tmp_path / "note").read_text(encoding="utf-8") == "a note"


@pytest.mark.parametrize("step", ["save", "load"])
def test_a_build_that_fails_halfway_leaves_nothing_behind(runs, tmp_path, monkeypatch, step):
    def full(*_):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(folder, step, full)
    into = tmp_path / "deep" / "references" / "x"
    with pytest.raises(BuildError, match="No space left on device"):
        build(into, questions=SMALL, runs=runs, **ABOUT)
    assert not (tmp_path / "deep").exists()


def test_a_build_that_is_interrupted_leaves_nothing_behind(runs, tmp_path, monkeypatch):
    def stopped(*_):
        raise KeyboardInterrupt
    monkeypatch.setattr(folder, "load", stopped)
    with pytest.raises(KeyboardInterrupt):
        build(tmp_path / "references" / "x", questions=SMALL, runs=runs, **ABOUT)
    assert not (tmp_path / "references").exists()


def test_a_line_that_breaks_the_format_is_refused_by_file_and_line(runs, tmp_path):
    rows = runs[1].read_text(encoding="utf-8").splitlines()
    rows[2] = json.dumps({**json.loads(rows[2]), "pt": "twelve"})
    runs[1].write_text("\n".join(rows) + "\n", encoding="utf-8")
    with pytest.raises(BuildError) as refused:
        build(tmp_path / "references" / "x", questions=SMALL, runs=runs, **ABOUT)
    assert f"{runs[1]}, line 3: pt holds text" in str(refused.value) and not (tmp_path / "references").exists()


@pytest.mark.parametrize("change_of, words", [
    ({"runs": []}, "at least one run"),
    ({"runs": [Path("/no/such/answers.jsonl")]}, "/no/such/answers.jsonl could not be read"),
    ({"kind": "hearsay"}, "kind must be one of maker-api, trusted-host, own-gpu"),
    ({"id": ""}, "id has to be text"),
    ({"model": None}, "model has to be text"),
])
def test_what_cannot_make_a_reference_is_refused_in_a_sentence(runs, tmp_path, change_of, words):
    given = dict(ABOUT, questions=SMALL, runs=runs)
    with pytest.raises(BuildError) as refused:
        build(tmp_path / "references" / "x", **{**given, **change_of})
    assert words in str(refused.value) and "\n" not in str(refused.value)
    assert not (tmp_path / "references").exists()


def test_a_run_named_twice_is_refused_since_it_is_no_second_sample(runs, tmp_path):
    with pytest.raises(BuildError, match="appears twice"):
        build(tmp_path / "x", questions=SMALL, runs=[runs[0], runs[1], runs[0].parent / ".." / "ref" / "answers.jsonl"], **ABOUT)


# one long run -------------------------------------------------------------------------------
def test_a_long_run_is_cut_into_a_reference_part_and_honest_parts(tmp_path):
    answers = replies(Maker(), SMALL, 24, seed=5)
    parts = split(run_file(tmp_path / "long.jsonl", answers), SMALL)
    assert [len(part) for part in parts] == [48, 24, 24]
    for part, each in zip(parts, (12, 6, 6)):
        assert {len(found) for found in texts(part).values()} == {each}
    for question, found in texts(answers).items():      # the first half of a question's answers, then the rest in turn
        assert [text for part in parts for text in texts(part)[question]] == found
    places = [[next(n for n, a in enumerate(answers) if a is not None and a == wanted) for wanted in part[:5]] for part in parts]
    assert all(place == sorted(place) for place in places)      # each part keeps the order its answers arrived in


@pytest.mark.parametrize("each, honest, sizes", [(13, 2, [7, 3, 3]), (15, 2, [8, 3, 4]), (12, 1, [6, 6]), (12, 3, [6, 2, 2, 2]), (12, 0, [12]),
                                                 (1, 2, [1, 0, 0])])
def test_no_answer_is_lost_or_used_twice_whatever_the_count(tmp_path, each, honest, sizes):
    path = run_file(tmp_path / "run.jsonl", replies(Maker(), asked(1, 0), each, seed=5))
    parts = split(path, asked(1, 0), honest)
    assert sorted(map(len, parts[1:])) == sorted(sizes[1:]) and len(parts[0]) == sizes[0] and sum(map(len, parts)) == each


def test_a_long_run_and_its_parts_build_a_reference(tmp_path):
    long = run_file(tmp_path / "long.jsonl", replies(Maker(), SMALL, 24, seed=5))
    reference = build(tmp_path / "reference", questions=SMALL, runs=split(long, SMALL), source={"host": "Alpha"}, **ABOUT)
    assert len(reference.run.answers) == 48 and [len(run.answers) for run in reference.honest] == [24, 24]
    assert reference.source == {"host": "Alpha", "answers": 48}


def test_a_long_run_cannot_be_cut_into_fewer_than_no_honest_parts(tmp_path):
    with pytest.raises(BuildError):
        split(run_file(tmp_path / "long.jsonl", replies(Maker(), SMALL, 4, seed=5)), SMALL, honest=-1)


# what a built reference is for --------------------------------------------------------------
def test_a_reference_of_24_one_word_and_16_text_questions_tells_the_honest_maker_from_a_tilted_one(tmp_path):
    files = [run_file(tmp_path / "ref.jsonl", replies(Maker(), SET, 12, seed=1))]
    files += [run_file(tmp_path / f"again-{n}.jsonl", replies(Maker(), SET, 5, seed=10 + n)) for n in range(3)]
    audit = TextAudit(build(tmp_path / "reference", questions=SET, runs=files, **ABOUT))
    honest = [audit.score(texts(replies(Maker(), SET, 5, seed=100 + n))) for n in range(10)]
    tilted = [audit.score(texts(replies(Maker(tilt=0.3), SET, 5, seed=200 + n))) for n in range(10)]
    assert all(result.detail["baseline"] == "honest" and result.detail["questions"] == 40 for result in honest + tilted)
    assert sum(result.outcome == "differs" for result in honest) <= 1
    assert all(result.outcome == "differs" for result in tilted)
    assert max(result.value for result in honest) < min(result.value for result in tilted)


# altered runs -------------------------------------------------------------------------------
def altered_reference():
    reference = make_reference(per_question=8, honest=2)
    reference.altered = [Run("smaller-model--model-x-small", Maker(tilt=0.3).answers(4, seed=1)), Run("4-bit--vendor/model-x", Maker(tilt=0.1).answers(4, seed=2))]
    return reference


def test_altered_runs_go_through_save_and_load(tmp_path):
    reference = altered_reference()
    folder.save(reference, tmp_path / "reference")
    assert sorted(p.name for p in (tmp_path / "reference" / "altered").iterdir()) == ["4-bit--vendor_model-x.jsonl", "smaller-model--model-x-small.jsonl"]
    back = folder.load(tmp_path / "reference")
    assert [(run.name, run.path) for run in back.altered] == [
        ("4-bit--vendor_model-x", tmp_path / "reference" / "altered" / "4-bit--vendor_model-x.jsonl"),
        ("smaller-model--model-x-small", tmp_path / "reference" / "altered" / "smaller-model--model-x-small.jsonl")]
    assert [run.answers for run in back.altered] == [reference.altered[1].answers, reference.altered[0].answers]
    assert [change(run) for run in back.altered] == [("4-bit", "vendor_model-x"), ("smaller-model", "model-x-small")]


def test_a_reference_without_altered_runs_saves_and_loads_as_before(tmp_path):
    folder.save(make_reference(per_question=8, honest=1), tmp_path / "reference")
    assert sorted(path.name for path in (tmp_path / "reference").iterdir()) == ["answers.jsonl", "honest", "reference.json"]
    assert folder.load(tmp_path / "reference").altered == [] == make_reference().altered


def test_no_mechanism_reads_the_altered_runs():
    plain, with_altered = make_reference(per_question=8, honest=2), altered_reference()
    answers = Maker(tilt=0.1).answers(4, seed=7)
    assert TextAudit(with_altered).score(texts(answers)).as_dict() == TextAudit(plain).score(texts(answers)).as_dict()
    lists = {q: [a.first_token for a in answers if a.question == q] for q in texts(answers)}
    assert FirstToken(with_altered).score(lists).as_dict() == FirstToken(plain).score(lists).as_dict()
    counts = {q: [a.prompt_tokens for a in answers if a.question == q] for q in texts(answers)}
    assert TokenCount(with_altered).score(counts).as_dict() == TokenCount(plain).score(counts).as_dict()


@pytest.mark.parametrize("name, kind, what", [
    ("smaller-model--name", "smaller-model", "name"), ("4-bit--name", "4-bit", "name"), ("8-bit--name", "8-bit", "name"),
    ("fine-tune--name", "fine-tune", "name"), ("hidden-prompt--be-brief--v2", "hidden-prompt", "be-brief--v2"), ("reasoning-on--name", "reasoning-on", "name"),
])
def test_the_kind_and_the_name_of_a_change_are_read_from_the_name_of_its_run(name, kind, what):
    assert change(Run(name, [])) == (kind, what)


@pytest.mark.parametrize("name", ["name", "4-bit", "4-bit--", "--name", "4-bit-name", ""])
def test_a_run_whose_name_says_no_kind_is_refused_when_it_is_saved_and_when_it_is_loaded(tmp_path, name):
    reference = make_reference(per_question=2, honest=0)
    reference.altered = [Run(name, Maker().answers(2, seed=1))]
    with pytest.raises(ValueError, match="two hyphens"):
        folder.save(reference, tmp_path / "reference")
    assert not (tmp_path / "reference").exists()
    reference.altered = []
    folder.save(reference, tmp_path / "reference")
    (tmp_path / "reference" / "altered").mkdir()
    (tmp_path / "reference" / "altered" / f"{name}.jsonl").write_text('{"q": "t1-fruit", "a": "Pear"}\n', encoding="utf-8")
    with pytest.raises(ValueError) as refused:
        folder.load(tmp_path / "reference")
    assert f"altered/{name}.jsonl" in str(refused.value) and "two hyphens" in str(refused.value) and "\n" not in str(refused.value)


def test_a_line_of_an_altered_run_is_held_to_the_same_shapes(tmp_path):
    folder.save(altered_reference(), tmp_path / "reference")
    path = tmp_path / "reference" / "altered" / "smaller-model--model-x-small.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + '{"q": "t1-fruit", "pt": "twelve"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"altered/smaller-model--model-x-small\.jsonl line 21, pt has to be a whole number"):
        folder.load(tmp_path / "reference")


# the docs -----------------------------------------------------------------------------------
def spec() -> str:
    text = (ROOT / "spec" / "reference.md").read_text(encoding="utf-8")
    start = text.index("## A reference as a folder")
    return text[start:text.index("\n## ", start + 1)]


def shown(name: str) -> str:
    """The example file the spec shows under a heading of its name."""
    return re.search(rf"^### `{re.escape(name)}`\n.*?^```\w+\n(.*?)^```", spec(), re.S | re.M)[1]


def test_the_question_file_the_spec_shows_loads_and_belongs_to_the_answers_it_shows(tmp_path):
    (tmp_path / "questions.json").write_text(shown("questions.json"), encoding="utf-8")
    kept = load_questions(tmp_path / "questions.json")
    answered = {json.loads(row)["q"] for row in shown("answers.jsonl").splitlines()}
    assert {name for _, name, _, _ in kept.questions()} == answered
    tests = json.loads(shown("reference.json"))["tests"]
    assert {test: {k: v for k, v in kept.tests[test].items() if k != "questions"} for test in kept.tests} == tests


def test_the_spec_shows_an_altered_run_and_names_every_kind_of_change_the_program_was_written_for():
    said = " ".join(spec().split())
    (name,) = re.findall(r"^### `(altered/[^`]+)`", spec(), re.M)
    assert change(Run(Path(name).stem, []))[0] == "smaller-model" and all(json.loads(row)["q"] for row in shown(name).splitlines())
    for kind in ("smaller-model", "4-bit", "8-bit", "fine-tune", "hidden-prompt", "reasoning-on"):
        assert f"`{kind}`" in said, kind
    assert "two hyphens" in said and "No mechanism reads the other kinds, so they change no result" in said


def test_the_spec_says_a_service_does_not_hand_out_the_optional_parts_as_the_fetch_command_has_it():
    assert fetch._kept_as("questions.json") is None and fetch._kept_as("altered/4-bit--model-x.jsonl") is None
    text = " ".join((ROOT / "spec" / "reference.md").read_text(encoding="utf-8").split())
    assert "A service hands out neither `questions.json` nor altered runs" in text


def test_the_module_opens_no_connection():
    assert repo_rules.network_imports(Path(builder.__file__)) == []
