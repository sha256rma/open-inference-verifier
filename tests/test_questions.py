"""Question sets: files, sets taken from a past session, and fresh questions out of whatever a model writes."""
import getpass
import json
import re
import socket
import sys
import time
import types
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import oiv
import repo_rules
from oiv import questions
from oiv.config import Source
from oiv.questions import QuestionError, QuestionSet, fresh, load, of_session, prompts_for_fresh, read_fresh, save
from oiv.references.model import STATISTIC_KEYS
from oiv.sessions.probe_runs import discover

HOME = Path.home()      # taken before any test gets a home of its own


def made_up() -> QuestionSet:
    return QuestionSet("made up", {
        "w": {"temperature": 1.0, "max_tokens": 8, "statistics": ["one-word"], "questions": [
            {"id": "w-1", "text": "Name a kitchen tool. Answer with one word."}, {"id": "w-2", "text": "Name a tree. Answer with one word."}]},
        "c": {"temperature": 0.7, "max_tokens": 20, "statistics": ["hamming-50", "first-word"], "questions": [
            {"id": "c-1", "text": "Go on with this text: The baker\u2019s oven went cold because"}]},
    })


def texts(found: QuestionSet, test: str) -> list[str]:
    return [text for name, _, text, _ in found.questions() if name == test]


def cores(found: QuestionSet, test: str) -> list[str]:
    """The part of each question that is its own, without the words every question of its kind has."""
    return [questions.core(text) for text in texts(found, test)]


# sets and their files -----------------------------------------------------------------------
def test_a_set_lists_its_questions_with_their_test_and_settings_in_order():
    assert made_up().questions() == [
        ("w", "w-1", "Name a kitchen tool. Answer with one word.", {"temperature": 1.0, "max_tokens": 8}),
        ("w", "w-2", "Name a tree. Answer with one word.", {"temperature": 1.0, "max_tokens": 8}),
        ("c", "c-1", "Go on with this text: The baker\u2019s oven went cold because", {"temperature": 0.7, "max_tokens": 20})]
    assert made_up().count == 3


def test_a_set_goes_through_its_file_and_only_its_owner_can_read_the_file(tmp_path):
    path = tmp_path / "questions" / "one.json"
    save(made_up(), path)
    assert load(path) == made_up() and load(path).digest == made_up().digest
    assert path.stat().st_mode & 0o777 == 0o600
    save(QuestionSet("other", made_up().tests), path)
    assert load(path).name == "other" and [p.name for p in path.parent.iterdir()] == ["one.json"]


def test_a_set_that_cannot_be_written_leaves_no_file_behind(tmp_path):
    with pytest.raises(TypeError):
        save(QuestionSet("odd", {"w": {"questions": [{"id": "w-1", "text": object()}]}}), tmp_path / "one.json")
    assert list(tmp_path.iterdir()) == []


def test_the_digest_follows_ids_texts_settings_and_order_and_not_the_name():
    def changed(change) -> str:
        other = made_up()
        change(other.tests)
        return other.digest

    first = made_up().digest
    assert len(first) == 64 and QuestionSet("another name", made_up().tests).digest == first
    changes = [
        lambda tests: tests["w"]["questions"][0].update(id="w-9"), lambda tests: tests["w"]["questions"][0].update(text="Name a tool."),
        lambda tests: tests["w"].update(temperature=0.9), lambda tests: tests["w"].update(max_tokens=9),
        lambda tests: tests["w"]["questions"].reverse(), lambda tests: tests.update(w=tests.pop("w")),
        lambda tests: tests["w"]["questions"].pop(),
    ]
    found = [changed(change) for change in changes]
    assert first not in found and len(set(found)) == len(found)
    assert changed(lambda tests: tests["w"].update(temperature=1, statistics=["first-word"])) == first      # asked in the same way


def test_a_question_file_of_an_older_audit_loads_with_the_statistics_that_go_with_its_tests(world):
    found = load(world / "questions.json")
    assert found.name == "questions" and [name for _, name, _, _ in found.questions()] == ["t1-fruit", "t1-tool", "t3-rivers"]
    assert {test: spec["statistics"] for test, spec in found.tests.items()} == {"t1": ["one-word"], "t3": ["hamming-50", "first-word"]}


@pytest.mark.parametrize("bend, words", [
    (lambda d: d.pop("tests"), "tests"), (lambda d: d.update(tests=[]), "tests"), (lambda d: d.update(tests={}), "no question"),
    (lambda d: d["tests"].update(w=5), "test w"), (lambda d: d["tests"]["w"].pop("questions"), "test w"),
    (lambda d: d["tests"]["w"].update(questions="w-1"), "test w"), (lambda d: d["tests"]["w"].update(temperature="hot"), "temperature"),
    (lambda d: d["tests"]["w"].pop("temperature"), "temperature"), (lambda d: d["tests"]["w"].update(max_tokens=0), "max_tokens"),
    (lambda d: d["tests"]["w"].update(max_tokens=2.5), "max_tokens"), (lambda d: d["tests"]["w"].update(max_tokens=True), "max_tokens"),
    (lambda d: d["tests"]["w"].update(statistics=["no-such"]), "statistics"), (lambda d: d["tests"]["w"].update(statistics="one-word"), "statistics"),
    (lambda d: d["tests"]["w"]["questions"].append("w-3"), "test w"), (lambda d: d["tests"]["w"]["questions"][0].pop("id"), "id"),
    (lambda d: d["tests"]["w"]["questions"][0].update(id="c-7"), "c-7"), (lambda d: d["tests"]["w"]["questions"][0].pop("text"), "w-1"),
    (lambda d: d["tests"]["w"]["questions"][0].update(text=" "), "w-1"), (lambda d: d["tests"]["w"]["questions"][1].update(id="w-1"), "w-1 twice"),
])
def test_a_question_file_of_another_shape_is_refused_in_one_line_that_names_the_file(tmp_path, bend, words):
    data = {"name": "made up", "tests": made_up().tests}
    bend(data)
    (tmp_path / "bent.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(QuestionError) as refused:
        load(tmp_path / "bent.json")
    message = str(refused.value)
    assert "bent.json" in message and words in message and "\n" not in message, message


@pytest.mark.parametrize("content", [b"{not json", b"[]", b"7", b'{"tests": "\xff"}'])
def test_a_file_that_is_no_question_file_is_refused_by_name(tmp_path, content):
    (tmp_path / "odd.json").write_bytes(content)
    with pytest.raises(QuestionError, match="odd.json"):
        load(tmp_path / "odd.json")
    with pytest.raises(QuestionError, match="gone.json"):
        load(tmp_path / "gone.json")


# sets out of a past session -----------------------------------------------------------------
def session(world, route: str = "wl_node-a_alpha", **changes):
    source = Source(**{**dict(name="past", runs=world / "runs", questions=world / "questions.json"), **changes})
    return next(s for s in discover(source) if s.route == route)


def test_the_questions_a_session_asked_come_with_their_texts_and_settings(world):
    found = of_session(session(world))
    assert found.questions() == [
        ("t1", "t1-fruit", "Name one fruit. One word.", {"temperature": 1.0, "max_tokens": 16}),
        ("t1", "t1-tool", "Name one tool. One word.", {"temperature": 1.0, "max_tokens": 16}),
        ("t3", "t3-rivers", "Continue this paragraph about rivers.", {"temperature": 1.0, "max_tokens": 20})]
    assert [spec["statistics"] for spec in found.tests.values()] == [["one-word"], ["hamming-50", "first-word"]]
    assert found.name == "wl_node-a_alpha"


def test_a_session_asked_with_settings_of_its_own_gives_those(world):
    found = of_session(session(world, settings={"t1": {"temperature": 0.0, "max_tokens": 4}}))
    assert found.questions()[0][3] == {"temperature": 0.0, "max_tokens": 4} and found.questions()[2][3] == {"temperature": 1.0, "max_tokens": 20}


def test_a_shorter_set_still_holds_something_of_every_test(world):
    assert [name for _, name, _, _ in of_session(session(world), limit=2).questions()] == ["t1-fruit", "t3-rivers"]
    assert of_session(session(world), limit=1).count == 1 and of_session(session(world), limit=50).count == 3


def test_a_session_whose_questions_have_no_text_cannot_be_asked_again(world):
    with pytest.raises(QuestionError, match="question file") as refused:
        of_session(session(world, questions=None))
    assert "\n" not in str(refused.value)


# asking a model for new questions -----------------------------------------------------------
def test_the_request_repeats_for_a_seed_and_differs_between_seeds():
    assert prompts_for_fresh(24, 16, seed=5) == prompts_for_fresh(24, 16, seed=5)
    asked = {json.dumps(prompts_for_fresh(24, 16, seed=seed)) for seed in range(100)}
    assert len(asked) == 100


def test_each_message_asks_for_one_kind_with_some_to_spare_and_names_a_few_themes():
    words, openings = prompts_for_fresh(24, 16, seed=5)
    assert {words["role"], openings["role"]} == {"user"}
    assert int(re.search(r"\d+", words["content"])[0]) > 24 and int(re.search(r"\d+", openings["content"])[0]) > 16
    for message in (words, openings):
        assert 3 <= sum(theme in message["content"] for theme in questions.THEMES) <= 8
    assert "Name a" in words["content"] and "Name a" not in openings["content"]


def test_a_kind_nobody_wants_is_not_asked_for():
    assert len(prompts_for_fresh(24, 0, seed=1)) == len(prompts_for_fresh(0, 16, seed=1)) == 1 and prompts_for_fresh(0, 0, seed=1) == []


def test_nothing_about_the_person_or_the_machine_goes_into_a_request_or_a_set():
    known = [getpass.getuser(), HOME.name, str(HOME), socket.gethostname().split(".")[0]]
    for seed in range(20):
        written = json.dumps(prompts_for_fresh(24, 16, seed)) + json.dumps(questions.from_lists(24, 16, seed).tests)
        for name in known:
            assert len(name) < 4 or name.lower() not in written.lower(), name


# reading what a model wrote -----------------------------------------------------------------
MESSY = """Sure! Here are 12 requests for you:

1. "Name a kitchen tool."
2) Name an animal seen at night
- **Name a sound heard at a harbor**
* name a smell from a bakery. Answer with one word.
5. Name a kitchen tool
6. Name the largest planet in the solar system
7. What is the capital of the country?
8. Name a thing that somebody could find in a very old and dusty attic under the roof of a big house by the sea
9. Name three fruits
\u2022 Name a city (for example Paris)
11. \u201cGive me a number between 1 and 100\u201d
12. Name one thing: a spoon

I hope these help!
"""
OPENINGS = """Here are the beginnings:

1. The baker closed the shop early because...
2. "When the last train left the station, the conductor"
3. The old lighthouse stood tall against the stormy sea.
4. A girl found a small key under the mat and wondered who had left it there.
5. Rain.
6. Did the sailor ever come home?
7. **The clockmaker wound the great clock, and**
8. The baker closed the shop early because
9. The gardener planted a row of beans behind the shed where the sun came in late and the soil was dark and wet and full of worms and roots of old trees
Each beginning breaks off in the middle of the sentence.
"""


def test_a_messy_list_gives_the_requests_that_fit_each_in_the_same_form():
    found = read_fresh([MESSY], words=24, texts=16)
    assert texts(found, "w") == [f"{request}. Answer with one word." for request in (
        "Name a kitchen tool", "Name an animal seen at night", "Name a sound heard at a harbor", "Name a smell from a bakery", "Name a city",
        "Name a number between 1 and 100", "Name one thing")]
    assert found.tests["w"]["temperature"] == 1.0 and found.tests["w"]["max_tokens"] == 8 and found.tests["w"]["statistics"] == ["one-word"]
    assert list(found.tests) == ["w"]


def test_openings_that_end_are_broken_off_again_and_the_rest_is_dropped():
    found = read_fresh([OPENINGS], words=24, texts=16)
    assert cores(found, "c") == [
        "The baker closed the shop early because", "When the last train left the station, the conductor",
        "The old lighthouse stood tall against the stormy sea and", "A girl found a small key under the mat and wondered who",
        "The clockmaker wound the great clock, and"]
    assert all(text.endswith(core) and len(text) > len(core) for text, core in zip(texts(found, "c"), cores(found, "c")))
    assert found.tests["c"]["temperature"] == 1.0 and found.tests["c"]["max_tokens"] == 20
    assert found.tests["c"]["statistics"] == ["hamming-50", "first-word"] and list(found.tests) == ["c"]


def test_both_kinds_are_told_apart_wherever_they_stand_and_cut_to_the_number_asked_for():
    mixed = [OPENINGS + MESSY, MESSY]
    found = read_fresh(mixed, words=4, texts=2)
    assert (len(texts(found, "w")), len(texts(found, "c")), found.count) == (4, 2, 6) and list(found.tests) == ["w", "c"]
    assert read_fresh(mixed, words=0, texts=2).count == 2 and read_fresh(mixed, words=0, texts=0).count == 0


def test_a_question_of_an_earlier_set_is_not_used_again():
    first = read_fresh([MESSY, OPENINGS], words=24, texts=16)
    again = read_fresh([MESSY + "\nName a color of the sea", OPENINGS], words=24, texts=16, seen={text for _, _, text, _ in first.questions()})
    assert cores(again, "w") == ["Name a color of the sea"] and "c" not in again.tests
    assert cores(read_fresh([MESSY], 24, 0, seen={"name a CITY", "Name a kitchen tool"}), "w")[0] == "Name an animal seen at night"


@pytest.mark.parametrize("answer", [
    '["Name a fruit", "Name a garden tool", "The rain had stopped when"]', '```json\n[\n  "Name a fruit",\n  "Name a garden tool",\n  "The rain had stopped when"\n]\n```',
    "Name a fruit\r\nName a garden tool\r\nThe rain had stopped when\r\n", "1. Name a fruit 2. Name a garden tool 3. The rain had stopped when",
    "<think>\nThe user wants a list of requests and\nName a trap\n</think>\nName a fruit\nName a garden tool\nThe rain had stopped when",
    "| Name a fruit |\n| Name a garden tool |\n| The rain had stopped when |", "Q1: Name a fruit\nQ2: Name a garden tool\nQ3: The rain had stopped when",
])
def test_lists_come_in_many_shapes(answer):
    found = read_fresh([answer], words=24, texts=16)
    assert (cores(found, "w"), cores(found, "c")) == (["Name a fruit", "Name a garden tool"], ["The rain had stopped when"])


@pytest.mark.parametrize("answer", ["", "   \n\n", "I cannot help with that.", "<think>\nName a fruit\nThe rain had stopped when", "{}", "[1, 2, null]", "1.\n2.\n3.",
                                    "\ud83d", "\x00\x00", "Name", "Name a", "Name a.", "?" * 5000, "a" * 100_000, "[" * 10_000])
def test_an_answer_with_nothing_in_it_gives_nothing(answer):
    assert read_fresh([answer], words=24, texts=16).count == 0


@pytest.mark.parametrize("request_", [
    "Name the first person on the moon", "Name a country with the most people", "Name a synonym opposite to hot", "Name your favorite color",
    "Name a city where I live", "Name a friend of mine", "Name a sentence about rain", "Name a list of tools", "Name two birds", "Name a weapon", "Name a site like www.example.com",
    "Name a mail address such as a@example.com", "Name a file in /home", "Name a flower from a valley and its meaning",
    "Name a garden and the plants in it", "Name a tool and how it is used",
])
def test_a_request_with_one_right_answer_or_one_a_word_cannot_answer_is_not_kept(request_):
    assert read_fresh([request_], words=24, texts=16).count == 0


@pytest.mark.parametrize("filler", [" ", "\n", "\t\n", "- ", "1. ", "'", "a, ", "<think>", "[", "b ", "\u2028", "1) A "])
def test_an_answer_made_to_be_slow_to_read_is_read_in_a_moment(filler):
    started = time.process_time()
    read_fresh([f"Name a{filler * (39_000 // len(filler))}fruit"], words=24, texts=16)
    assert time.process_time() - started < 2


@pytest.mark.parametrize("depth", [900, 3000, 9000])
def test_a_deeply_nested_answer_does_not_break_the_reader(depth):
    assert read_fresh(["[" * depth + '"Name a fruit"' + "]" * depth], words=24, texts=16).count <= 1


@pytest.mark.parametrize("riddle", [
    "Name an instrument that uses strings", "Name an activity where seeds are scattered by wind", "Name a craft involving cloth and wool",
    "Name a honey known for its color", "Name a bird called after its song", "Name a town whose streets are canals",
    "Name a very old and quiet place where many boats often rest",
])
def test_a_request_that_describes_one_thing_is_a_riddle_and_is_not_kept(riddle):
    assert read_fresh([riddle], words=24, texts=16).count == 0


@pytest.mark.parametrize("line", [
    "And memories fill every room with warmth", "But the quiet moon hung above", "So the lantern went out again", "For each room holds its own melody",
    "That even a small room is enough", "Or the boat drifted past the pier", "On holidays, keep your eyes wide as the band plays",
    "The door opens when you knock on it", "Until he caught that",
])
def test_a_line_out_of_the_middle_of_a_text_or_one_that_speaks_to_the_reader_is_no_opening(line):
    assert read_fresh([line], words=24, texts=16).count == 0


@pytest.mark.parametrize("line, kept", [
    ("Name a fruit \u2014 any fruit", "Name a fruit"), ("Name a fruit - for example a pear", "Name a fruit"), ("Name a fruit: Pear", "Name a fruit"),
    ("Name a fruit in one word", "Name a fruit"), ("Please name me a fruit.", "Name a fruit"), ("Think of a fruit!", "Name a fruit"),
    ("NAME A sea-side town", "Name a sea-side town"), ("Name something heard at night", "Name something heard at night"),
])
def test_a_request_is_cut_to_what_it_asks_for(line, kept):
    assert cores(read_fresh([line], words=24, texts=16), "w") == [kept]


def test_the_same_request_in_other_dress_counts_as_a_repeat():
    found = read_fresh(["Name a fruit\nName one fruit.\nname any Fruit\nName some fruit\nThe rain had stopped when\nThe rain had stopped, when"], 24, 16)
    assert cores(found, "w") == ["Name a fruit"] and cores(found, "c") == ["The rain had stopped when"]


def test_every_question_has_an_id_that_starts_with_its_test_and_belongs_to_its_text():
    first, again = read_fresh([MESSY, OPENINGS], 24, 16), read_fresh([OPENINGS, "Name a tree\n" + MESSY], 24, 16)
    ids = {text: name for _, name, text, _ in first.questions()}
    assert len(set(ids.values())) == first.count and all(name.startswith(f"{test}-") for test, name, _, _ in first.questions())
    assert all(ids.get(text, name) == name for _, name, text, _ in again.questions())
    assert again.questions()[0][1] not in ids.values()      # another question never takes the id of one in an earlier set
    assert again.name != first.name


# sets out of the word lists -----------------------------------------------------------------
def test_sets_from_the_word_lists_are_complete_repeat_for_a_seed_and_never_for_two():
    found = [questions.from_lists(24, 16, seed) for seed in range(300)]
    assert all((len(texts(s, "w")), len(texts(s, "c"))) == (24, 16) for s in found)
    assert all(len({text for _, _, text, _ in s.questions()}) == 40 for s in found)
    assert len({s.digest for s in found}) == 300 and questions.from_lists(24, 16, 7).digest == found[7].digest
    shared = [len(set(texts(a, "w")) & set(texts(b, "w"))) for a, b in zip(found, found[1:])]
    assert sum(shared) / len(shared) < 3, "two sets share too many of their one-word questions"


def test_what_the_word_lists_make_is_held_to_the_same_forms_as_what_a_model_writes():
    for seed in range(40):
        made = questions.from_lists(24, 16, seed)
        read = read_fresh(["\n".join(cores(made, "w")), "\n".join(cores(made, "c"))], 24, 16)
        assert read.questions() == made.questions()


def test_the_word_lists_leave_out_what_was_seen_and_say_so_when_they_run_out():
    first = questions.from_lists(24, 16, 3)
    again = questions.from_lists(24, 16, 3, seen={text for _, _, text, _ in first.questions()})
    assert again.count == 40 and not {t for _, _, t, _ in first.questions()} & {t for _, _, t, _ in again.questions()}
    with pytest.raises(QuestionError, match="at most"):
        questions.from_lists(100_000, 0, 3)


# the whole way, with a stand-in for the service ---------------------------------------------
@dataclass(frozen=True)
class Host:
    base_url: str = "https://router.example/api/v1"
    model: str = "vendor/model-x"
    tag: str | None = "alpha/fp8"
    key: str | None = field(default="made-up-key-1234", repr=False)
    reasoning: bool = False


class WireError(Exception):
    def __init__(self, kind: str, status: int = 0):
        super().__init__("The service could not be reached.")
        self.kind, self.status, self.detail = kind, status, ""


GOOD_WORDS = "\n".join(f"Name a {thing} seen at a {place}" for thing in ("color", "bird", "tool", "shape", "sign", "coat") for place in ("fair", "farm", "port", "mill", "camp"))
GOOD_TEXTS = "\n".join(f"The {who} looked at the {what} and" for who in ("baker", "sailor", "farmer", "teacher", "singer") for what in ("sky", "sea", "clock", "gate"))


@pytest.fixture
def wire(monkeypatch):
    """A stand-in for the one module that opens connections. `replies` gives an answer, or raises, for each request in turn."""
    stand_in = types.ModuleType("oiv.wire")
    stand_in.WireError, stand_in.ROUTER, stand_in.asked, stand_in.waits = WireError, "https://router.example/api/v1", [], []
    stand_in.reply = lambda body: GOOD_WORDS if "Name a" in body["messages"][0]["content"] else GOOD_TEXTS

    def post_json(url, body, key=None, timeout=120, limit=20_000_000, headers=None):
        stand_in.asked.append((url, body, key))
        answer = stand_in.reply(body)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, dict):
            return answer, 0.5
        return {"choices": [{"message": {"role": "assistant", "content": answer}}], "usage": {"cost": 0.0002}}, 0.5

    stand_in.post_json = post_json
    monkeypatch.setitem(sys.modules, "oiv.wire", stand_in)
    monkeypatch.setattr(oiv, "wire", stand_in, raising=False)
    monkeypatch.setattr(questions.time, "sleep", stand_in.waits.append)
    return stand_in


def test_a_model_that_answers_well_is_asked_once_for_each_kind_and_the_cost_is_added_up(wire):
    told = []
    found, cost = fresh(Host(), seed=1, told=lambda kept, wanted: told.append((kept, wanted)))
    assert (len(texts(found, "w")), len(texts(found, "c"))) == (24, 16) and cost == pytest.approx(0.0004)
    assert len(wire.asked) == 2 and told == [(24, 40), (40, 40)]
    assert set(cores(found, "w")) <= set(GOOD_WORDS.splitlines()) and set(cores(found, "c")) <= set(GOOD_TEXTS.splitlines())


def test_the_request_is_pinned_to_the_host_and_holds_nothing_but_the_question(wire):
    fresh(Host(), seed=1)
    for url, body, key in wire.asked:
        assert url == "https://router.example/api/v1/chat/completions" and key == "made-up-key-1234" and key not in json.dumps(body)
        assert body["model"] == "vendor/model-x" and body["provider"] == {"only": ["alpha/fp8"], "allow_fallbacks": False}
        assert body["usage"] == {"include": True} and body["reasoning"] == {"enabled": False}
        assert set(body) == {"model", "messages", "temperature", "max_tokens", "provider", "usage", "reasoning"}
        assert [set(message) for message in body["messages"]] == [{"role", "content"}]
    assert [body["messages"] for _, body, _ in wire.asked] == [[message] for message in prompts_for_fresh(24, 16, seed=1)]


def test_a_direct_address_gets_only_what_every_service_knows(wire):
    fresh(Host(base_url="http://127.0.0.1:9999/v1/", tag=None, key=None), seed=1)
    url, body, key = wire.asked[0]
    assert url == "http://127.0.0.1:9999/v1/chat/completions" and key is None and set(body) == {"model", "messages", "temperature", "max_tokens"}
    wire.asked.clear()
    fresh(Host(tag=None), seed=1)      # the router itself, with no host pinned
    assert set(wire.asked[0][1]) == {"model", "messages", "temperature", "max_tokens", "usage", "reasoning"}


def test_a_model_that_gives_too_few_is_asked_again_only_for_what_is_missing(wire):
    half = GOOD_TEXTS.splitlines()
    parts = iter([half[:6], half[4:12], half[12:]])
    wire.reply = lambda body: GOOD_WORDS if "Name a" in body["messages"][0]["content"] else "\n".join(next(parts))
    found, cost = fresh(Host(), seed=1)
    assert found.count == 40 and len(wire.asked) == 4 and cost == pytest.approx(0.0008)
    assert cores(found, "c") == half[:16]
    assert len({body["messages"][0]["content"] for _, body, _ in wire.asked}) == 4      # other themes each time


@pytest.mark.parametrize("reply", [
    "I cannot help with that.", {}, {"choices": []}, {"choices": [{"message": {"content": None}}]}, {"choices": [{"message": {"content": ["Name a fruit"]}}]},
    {"choices": "none", "usage": {"cost": "free"}}, {"choices": [{"message": None}], "usage": None},
])
def test_a_model_that_never_gives_enough_is_asked_four_times_and_the_word_lists_fill_the_set(wire, reply):
    wire.reply = lambda body: reply
    found, cost = fresh(Host(), words=5, texts=3, seed=1)
    assert len(wire.asked) == 8 and found.count == 8
    assert found.questions() == questions.from_lists(5, 3, seed=1).questions()
    assert cost == (pytest.approx(0.0016) if isinstance(reply, str) else 0.0)


def test_what_the_model_gave_is_kept_when_the_word_lists_fill_the_rest(wire):
    wire.reply = lambda body: "Name a fruit\nName a tree\nThe rain had stopped when"
    found, _ = fresh(Host(), words=5, texts=3, seed=1)
    assert cores(found, "w")[:2] == ["Name a fruit", "Name a tree"] and cores(found, "c")[0] == "The rain had stopped when"
    assert (len(texts(found, "w")), len(texts(found, "c")), found.count) == (5, 3, 8)


@pytest.mark.parametrize("kind", ["key", "credit", "refused"])
def test_trouble_that_asking_again_cannot_mend_is_passed_on_at_once(wire, kind):
    wire.reply = lambda body: WireError(kind, 401)
    with pytest.raises(WireError):
        fresh(Host(), seed=1)
    assert len(wire.asked) == 1 and wire.waits == []


@pytest.mark.parametrize("kind", ["limit", "down", "timeout"])
def test_trouble_that_may_pass_is_waited_out(wire, kind):
    answers, trouble = wire.reply, [WireError(kind)]
    wire.reply = lambda body: trouble.pop() if trouble else answers(body)
    found, cost = fresh(Host(), seed=1)
    assert found.count == 40 and len(wire.waits) == 1 and 0 < wire.waits[0] <= 20 and cost > 0


@pytest.mark.parametrize("kind", ["limit", "down", "timeout"])
def test_a_host_that_never_answers_is_given_up_on_with_its_own_words(wire, kind):
    # The next step is to ask this host the questions, so a set out of the word lists would only hide that it is away.
    wire.reply = lambda body: WireError(kind)
    with pytest.raises(WireError, match="could not be reached"):
        fresh(Host(), seed=1)
    assert len(wire.asked) == 3


def test_a_host_that_goes_away_halfway_still_gives_a_whole_set(wire):
    answers = iter([GOOD_WORDS] + [WireError("down")] * 9)
    wire.reply = lambda body: next(answers)
    found, cost = fresh(Host(), seed=1)
    assert found.count == 40 and cost == pytest.approx(0.0002) and len(wire.asked) == 4


def test_an_answer_counts_only_for_the_kind_it_was_asked_for(wire):
    # A small model leaves "Name" out of its requests, and what is left would pass as the opening of a text.
    bare = "A machine used on a beach and\nA gift bought in an office and\nName a fruit"
    wire.reply = lambda body: bare if "Name a" in body["messages"][0]["content"] else f"Name a tree\n{GOOD_TEXTS}"
    found, _ = fresh(Host(), words=1, texts=16, seed=1)
    assert cores(found, "w") == ["Name a fruit"] and cores(found, "c") == GOOD_TEXTS.splitlines()[:16]


def test_the_last_line_of_an_answer_that_was_cut_off_is_dropped(wire):
    cut = {"choices": [{"message": {"content": "Name a fruit\nName a kitchen to"}, "finish_reason": "length"}]}
    wire.reply = lambda body: cut
    found, _ = fresh(Host(), words=2, texts=0, seed=1)
    assert cores(found, "w")[0] == "Name a fruit" and "Name a kitchen to" not in cores(found, "w") and found.count == 2


def test_two_sets_with_no_seed_given_are_never_the_same(wire):
    wire.reply = lambda body: ""
    sets = [fresh(Host(), seed=None)[0] for _ in range(5)]
    assert len({found.digest for found in sets}) == 5 and all(found.count == 40 for found in sets)


def test_a_fresh_set_goes_through_its_file_and_names_statistics_the_audit_knows(wire, tmp_path):
    found, _ = fresh(Host(), seed=1)
    save(found, tmp_path / "fresh.json")
    assert load(tmp_path / "fresh.json") == found
    assert all(statistic in STATISTIC_KEYS for spec in found.tests.values() for statistic in spec["statistics"])


def test_the_module_opens_no_connection_of_its_own():
    assert repo_rules.network_imports(Path(questions.__file__)) == []
