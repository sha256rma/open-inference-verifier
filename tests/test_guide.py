"""The list of mechanisms that OIV cannot run yet. Somebody else keeps it, so a broken line is told by its number."""
import json

import pytest

from oiv import authentication as au
from oiv import guide
from oiv.guide import GuideError, holds, load, reads
from test_authentication import MESSAGES, message_session


def line(id="lamp", **changes) -> dict:
    """One made-up mechanism."""
    return {"id": id, "name": "Lamp test", "looks_for": "How warm the words are.", "gives": "decides", "needs": ["text", "request"],
            "runs_on": "trusted source, GPU", "cost": "about $1", **changes}


def written(path, *lines):
    path.write_text("".join((one if isinstance(one, str) else json.dumps(one)) + "\n" for one in lines), encoding="utf-8")
    return path


def copy(**changes) -> dict:
    return {"index": 0, "kind": "text", "prompt": "p", "response": "r", "settings": {"temperature": 1}, "prompt_tokens": 5, "completion_tokens": 2, **changes}


def test_every_line_becomes_a_mechanism_in_the_order_of_the_file(tmp_path):
    held = load(written(tmp_path / "list.jsonl", line("b", measured="Half of them.", source="a paper", phase1=True), "", line("a", gives="note", needs=[])))
    assert [one.id for one in held] == ["b", "a"] and [one.gives for one in held] == ["decides", "note"]
    assert (held[0].measured, held[0].source, held[1].measured) == ("Half of them.", "a paper", "") and held[0].needs == ("text", "request")


def test_a_line_separator_inside_a_text_does_not_break_the_file(tmp_path):
    path = tmp_path / "list.jsonl"
    path.write_text(json.dumps(line(cost="one\u2028two"), ensure_ascii=False) + "\n", encoding="utf-8")
    assert load(path)[0].cost == "one\u2028two"


@pytest.mark.parametrize("broken, said", [
    ("{", "line 2. This is no JSON"), ("[1]", "line 2. This is no JSON object"), (line("x", name=""), "line 2. 'name' has to be a text"),
    (line("x", cost=3), "line 2. 'cost' has to be a text"), (line("x", gives="maybe"), "line 2. 'gives' has to be 'decides' or 'note'"),
    (line("x", needs="text"), "line 2. 'needs' has to be a list"), (line("x", needs=["txet"]), "line 2. 'needs' does not know 'txet'"),
    (line("x", needs=[["text"]]), "line 2. 'needs' does not know"), (line("x", needs=[None]), "line 2. 'needs' does not know"), (line("x", measured=4), "line 2. 'measured' has to be a text"),
    (line("lamp"), "lists 'lamp' twice")])
def test_a_broken_line_is_named_with_what_is_wrong(tmp_path, broken, said):
    with pytest.raises(GuideError) as raised:
        load(written(tmp_path / "list.jsonl", line(), broken))
    assert said in str(raised.value) and str(raised.value).startswith("list.jsonl")


def test_a_file_that_is_not_there_is_told_by_its_name(tmp_path):
    with pytest.raises(GuideError, match="OIV cannot read list.jsonl"):
        load(tmp_path / "list.jsonl")
    (tmp_path / "list.jsonl").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(GuideError, match="OIV cannot read list.jsonl"):
        load(tmp_path / "list.jsonl")


def test_what_a_response_to_a_tests_prompt_holds():
    assert holds(copy()) == {"text", "prompt", "request", "prompt_count", "response_count"}
    assert holds(copy(settings={"seed": 7})) - holds(copy()) == {"seed"}
    assert holds(copy(settings={}, prompt="", response="", prompt_tokens=None, completion_tokens=None)) == set()


def test_a_message_of_a_coding_session_never_holds_the_full_request():
    session = message_session()
    held = [holds(one) for one in au.copies(session, MESSAGES, [0, 1, 2])]
    assert all({"text", "prompt"} <= there and not {"request", "seed", "times", "probabilities", "signature"} & there for there in held)


def test_only_the_first_words_probabilities_are_kept_so_none_counts_as_held():
    assert "probabilities" not in holds(copy(first_token={"a": 0.5}))


def test_it_says_how_many_responses_hold_what_a_mechanism_needs_and_what_none_holds(tmp_path):
    held = [holds(copy()), holds(copy(settings={})), holds(copy(settings={"seed": 1}))]
    needs = lambda *names: load(written(tmp_path / "one.jsonl", line(needs=list(names))))[0]
    assert reads(needs("text"), held) == (3, []) and reads(needs("text", "request"), held) == (2, [])
    assert reads(needs("seed"), held) == (1, []) and reads(needs("request", "times", "signature"), held) == (0, ["times", "signature"])
    assert reads(needs("text", "maths"), held) == (3, [])  # what a prompt has to be about is told apart from what a response holds


def test_what_a_program_can_need_is_what_a_copy_can_hold():
    assert holds(copy(settings={"seed": 7})) == set(guide.COPIED) < set(guide.HOLDS)


def test_every_word_a_line_can_use_has_a_name_for_the_page():
    assert not set(guide.HOLDS) & set(guide.PROMPTS) and all(guide.HOLDS.values()) and all(guide.PROMPTS.values())
