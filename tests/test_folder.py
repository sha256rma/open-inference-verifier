"""A reference folder is held to the shapes spec/reference.md states. A refusal names the file, the line and the field."""
import json
from pathlib import Path

import pytest

from helpers import make_reference
from oiv.references import folder

ABSENT = object()


@pytest.fixture
def home(tmp_path):
    folder.save(make_reference(per_question=8, honest=1), tmp_path / "reference")
    return tmp_path / "reference"


def manifest(home, **changes) -> None:
    path = home / "reference.json"
    kept = json.loads(path.read_text(encoding="utf-8"))
    for name, value in changes.items():
        kept.pop(name, None)
        if value is not ABSENT:
            kept[name] = value
    path.write_text(json.dumps(kept), encoding="utf-8")


def lines(home, name: str, change, at: int | None = None) -> None:
    """Rewrites an answer file. `change` gets every line, or the one at a place counted from 1, and gives back its text."""
    path = home / name
    rows = path.read_text(encoding="utf-8").splitlines()
    path.write_text("".join((change(row) if at in (None, n) else row) + "\n" for n, row in enumerate(rows, 1)), encoding="utf-8")


def with_field(**fields):
    """A change to an answer line that sets some of its fields, or takes them out."""
    def change(raw: str) -> str:
        row = json.loads(raw)
        for name, value in fields.items():
            row.pop(name, None)
            if value is not ABSENT:
                row[name] = value
        return json.dumps(row)
    return change


def refusal(home) -> str:
    with pytest.raises(ValueError) as refused:
        folder.load(home)
    assert "\n" not in str(refused.value)
    return str(refused.value)


def test_the_folder_the_program_writes_is_one_it_loads(home):
    reference = folder.load(home)
    assert len(reference.run.answers) == 40 and len(reference.honest) == 1 and reference.tests == make_reference().tests


# the seven references a reviewer bent, each of which was taken and then broke every replay
@pytest.mark.parametrize("changes, words", [
    ({"tests": {"t1": 5}}, ["reference.json", "tests.t1 has to be a table"]),
    ({"tests": ["t1"]}, ["reference.json", "tests has to be a table"]),
    ({"tests": {"t1": {"statistics": ["no-such-statistic"]}}}, ["reference.json", "tests.t1.statistics", "no-such-statistic", "hamming-50"]),
    ({"seeds": {"text-audit": "x"}}, ["reference.json", "seeds.text-audit has to be a whole number", '"x"']),
])
def test_a_reference_json_of_a_shape_that_would_break_a_replay_is_refused_by_its_field(home, changes, words):
    manifest(home, **changes)
    message = refusal(home)
    for word in words:
        assert word in message, (word, message)


@pytest.mark.parametrize("fields, words", [
    ({"q": 5}, ["answers.jsonl line 1", "q has to be text", "5"]),
    ({"pt": "twelve"}, ["answers.jsonl line 1", "pt has to be a whole number", '"twelve"']),
    ({"first": "Pe"}, ["answers.jsonl line 1", "first has to be a table", '"Pe"']),
])
def test_answer_lines_of_a_shape_that_would_break_a_replay_are_refused_by_file_line_and_field(home, fields, words):
    lines(home, "answers.jsonl", with_field(**fields))
    message = refusal(home)
    for word in words:
        assert word in message, (word, message)


# every other shape the spec states ---------------------------------------------------------
@pytest.mark.parametrize("changes, field", [
    ({"id": ABSENT}, "id"), ({"id": 7}, "id"), ({"id": ""}, "id"), ({"model": ABSENT}, "model"), ({"model": ["model-x"]}, "model"),
    ({"label": 5}, "label"), ({"label": None}, "label"), ({"weights": 7}, "weights"),
    ({"seed": "one"}, "seed"), ({"seed": 1.5}, "seed"), ({"seed": True}, "seed"), ({"seed": None}, "seed"),
    ({"seeds": [1]}, "seeds"), ({"seeds": {"first-token": 1.5}}, "seeds.first-token"), ({"seeds": {"first-token": False}}, "seeds.first-token"),
    ({"reasoning": "yes"}, "reasoning"), ({"reasoning": 1}, "reasoning"), ({"reasoning": None}, "reasoning"),
    ({"same_service": "generic:api.maker.example"}, "same_service"), ({"same_service": [5]}, "same_service"),
    ({"same_service": None}, "same_service"), ({"source": ["a host"]}, "source"),
    ({"tests": ABSENT}, "tests"), ({"tests": None}, "tests"), ({"tests": {"t1": None}}, "tests.t1"),
    ({"tests": {"t1": {"statistics": "one-word"}}}, "tests.t1.statistics"), ({"tests": {"t1": {"statistics": [5]}}}, "tests.t1.statistics"),
    ({"tests": {"t1": {"temperature": "hot"}}}, "tests.t1.temperature"), ({"tests": {"t1": {"max_tokens": True}}}, "tests.t1.max_tokens"),
    ({"tests": {"t1": {"max_tokens": [16]}}}, "tests.t1.max_tokens"),
])
def test_a_field_of_reference_json_with_another_shape_than_the_spec_states_is_refused(home, changes, field):
    manifest(home, **changes)
    message = refusal(home)
    assert "reference.json" in message and f" {field} " in message + " ", message


@pytest.mark.parametrize("content", ["[]", '"text"', "7", "null", "{not json", ""])
def test_a_reference_json_that_is_not_a_json_object_is_refused(home, content):
    (home / "reference.json").write_text(content, encoding="utf-8")
    assert "reference.json" in refusal(home)


def test_a_number_that_is_not_one_is_refused_in_reference_json(home):
    text = (home / "reference.json").read_text(encoding="utf-8")
    assert '"temperature": 1.0' in text
    (home / "reference.json").write_text(text.replace('"temperature": 1.0', '"temperature": NaN', 1), encoding="utf-8")
    message = refusal(home)
    assert "reference.json" in message and "tests.t1.temperature" in message and "NaN" in message


@pytest.mark.parametrize("fields, field", [
    ({"q": ABSENT}, "q"), ({"q": None}, "q"), ({"q": ["t1-fruit"]}, "q"), ({"a": 5}, "a"), ({"a": ["Pear"]}, "a"),
    ({"pt": 12.5}, "pt"), ({"pt": True}, "pt"), ({"pt": [12]}, "pt"), ({"first": ["Pe"]}, "first"), ({"first": 5}, "first"),
    ({"first": {"Pe": "high"}}, 'first."Pe"'), ({"first": {"Pe": None}}, 'first."Pe"'), ({"first": {"Pe": True}}, 'first."Pe"'),
])
def test_a_field_of_an_answer_line_with_another_shape_than_the_spec_states_is_refused_where_it_stands(home, fields, field):
    lines(home, "answers.jsonl", with_field(**fields), at=3)
    message = refusal(home)
    assert "answers.jsonl line 3" in message and f" {field} " in message, message


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity"])
def test_a_first_token_value_that_is_not_a_finite_number_is_refused(home, number):
    lines(home, "answers.jsonl", lambda raw: '{"q": "t1-fruit", "a": "Pear", "first": {"Pe": %s}}' % number, at=2)
    message = refusal(home)
    assert "answers.jsonl line 2" in message and 'first."Pe"' in message and number in message


@pytest.mark.parametrize("content", ["[]", '"t1-fruit"', "7", "null", "{not json", '{"q": "t1-fruit"', "[" * 5000])
def test_an_answer_line_that_is_not_a_json_object_is_refused_where_it_stands(home, content):
    lines(home, "answers.jsonl", lambda raw: content, at=4)
    assert "answers.jsonl line 4" in refusal(home)


def test_a_line_of_an_honest_run_is_held_to_the_same_shapes_and_named_with_its_folder(home):
    (run,) = sorted((home / "honest").glob("*.jsonl"))
    lines(home, f"honest/{run.name}", with_field(pt="twelve"), at=2)
    message = refusal(home)
    assert f"honest/{run.name} line 2" in message and "pt has to be a whole number" in message


def test_a_file_that_is_not_utf8_text_is_refused_by_name(home):
    (home / "answers.jsonl").write_bytes(b'{"q": "t1-fruit", "a": "\xff\xfe"}\n')
    assert "answers.jsonl" in refusal(home)


def test_the_spec_states_the_shapes_a_folder_is_held_to():
    text = (Path(__file__).resolve().parents[1] / "spec" / "reference.md").read_text(encoding="utf-8")
    start = text.index("## A reference as a folder")
    section = " ".join(text[start:text.index("\n## ", start + 1)].split())
    for words in ("holds a folder to these shapes when it loads it", "names the file and the field", "the line too", "a whole number",
                  "as a list of text", "`true` when", "`false` when not", "each a number", "`null` counts as left out for `weights`",
                  "`null` counts as left out for `a`, `pt` and `first`", "`NaN` and `Infinity`", "one JSON object", "`12.0`",
                  "no other"):
        assert words in section, words


def test_a_long_value_is_cut_short_in_the_refusal(home):
    manifest(home, seed="x" * 5000)
    assert len(refusal(home)) < 200


# what stays allowed ------------------------------------------------------------------------
def test_fields_the_spec_calls_optional_may_be_left_out_or_null_and_blank_lines_are_skipped(home):
    manifest(home, label=ABSENT, weights=None, seed=ABSENT, seeds=ABSENT, reasoning=ABSENT, same_service=ABSENT, source=ABSENT,
             tests={"t1": {"temperature": None, "max_tokens": None}, "t3": {"statistics": []}}, format=ABSENT, more="kept out of the way")
    (home / "answers.jsonl").write_text(
        '{"q": "t1-fruit"}\n\n{"q": "t1-fruit", "a": null, "pt": null, "first": null}\n   \n'
        '{"q": "t3-rivers", "a": " Rivers", "pt": 30, "first": {}, "more": [1]}\n', encoding="utf-8")
    reference = folder.load(home)
    assert (reference.label, reference.weights, reference.seed, reference.seeds) == (reference.id, None, 0, {})
    assert (reference.reasoning, reference.same_service, reference.source, reference.statistics()) == (False, [], {}, [])
    assert [(a.question, a.text, a.prompt_tokens, a.first_token) for a in reference.run.answers] == [
        ("t1-fruit", "", None, None), ("t1-fruit", "", None, None), ("t3-rivers", " Rivers", 30, {})]


def test_a_whole_number_written_with_a_point_is_taken_as_that_number(home):
    manifest(home, seed=3.0, seeds={"first-token": 4.0})
    lines(home, "answers.jsonl", lambda raw: '{"q": "t1-fruit", "a": "Pear", "pt": 12.0, "first": {"Pe": -1, "Apple": -2.5}}', at=1)
    reference = folder.load(home)
    assert (reference.seed, reference.seed_for("first-token")) == (3, 4) and type(reference.seed) is int
    first = reference.run.answers[0]
    assert first.prompt_tokens == 12 and type(first.prompt_tokens) is int and first.first_token == {"Pe": -1, "Apple": -2.5}


def test_a_line_number_counts_blank_lines_too(home):
    text = (home / "answers.jsonl").read_text(encoding="utf-8").splitlines()
    (home / "answers.jsonl").write_text("\n".join([text[0], "", "", '{"q": 5}', *text[1:]]) + "\n", encoding="utf-8")
    assert "answers.jsonl line 4" in refusal(home)
