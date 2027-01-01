"""The samples of a session: what each thing a model did counts as, which frames it fills, and the copies that are kept."""
import json
from types import SimpleNamespace

import pytest

from oiv import samples
from oiv.home import Home
from oiv.samples import AFTER_EDIT, AFTER_ERROR, ANY, CODE, FRAMES, LEAST, LONG, MOST, SHORT, THINKING, TOOL, Refused, Sets
from oiv.config import Source
from oiv.sessions import opencode
from oiv.sessions.opencode import Exchange, Part, Step
from oiv.sessions.probe_runs import Turn
from test_opencode import Database
from test_opencode import text as made_text
from test_opencode import tool as made_tool

MODEL = "vendor/model-x"
LONG_TEXT = "The pie needs less water and more time in the oven. " * 20


def tool(name, given=None, output="", status="completed", error="", **noted):
    return Part("tool", "", name=name, status=status, input=json.dumps(given or {}), output=output, error=error, metadata=json.dumps(noted))


def step(*parts, model=MODEL, router="openrouter", index=0):
    return Step(index, 1.0, 1.0, model, router, "stop", 100, 0, 0, 20, 0, 0.001, list(parts))


def told(*steps, text="Fix the pie"):
    return [Exchange(0, 1.0, text, [SimpleNamespace(**{**one.__dict__, "index": at}) for at, one in enumerate(steps)])]


def session(kind="opencode", model=MODEL, **more):
    return SimpleNamespace(**{"id": "abc123", "kind": kind, "claimed_model": model, "title": "Pie", "source": "code", "provider": None, "via": "openrouter", "coding": True, **more})


def kinds(held):
    return [(one.kind, one.after) for one in held]


def test_each_thing_the_model_did_is_one_sample():
    held = samples.of(session(), told(step(
        Part("reasoning", "First I look at the recipe."), tool("read", {"path": "pie.md"}), Part("text", "It has too much water."), Part("text", LONG_TEXT))))
    assert kinds(held) == [(THINKING, ""), (TOOL, ""), (SHORT, ""), (LONG, "")]
    assert [one.prompt for one in held] == ["Fix the pie"] * 4 and len({one.id for one in held}) == 4


@pytest.mark.parametrize("part", [
    tool("write", {"path": "pie.md", "content": "60 ml water\n"}), tool("edit", {"path": "pie.md", "oldString": "120", "newString": "60"}),
    tool("shell", {"command": "python3 - <<'EOF'\nimport json\nx = 1\ny = 2\nprint(x + y)\nEOF"}),
    Part("text", "Use this.\n```python\na = 1\nb = 2\nc = 3\nprint(a)\n```")])
def test_a_file_a_script_and_a_block_of_code_are_code(part):
    assert samples.of(session(), told(step(part)))[0].kind == CODE


@pytest.mark.parametrize("part", [tool("shell", {"command": "npm test"}), tool("grep", {"pattern": "water"}), tool("shell", "not a record"), tool("", {"x": "1"})])
def test_a_command_and_a_search_are_tool_calls(part):
    assert samples.of(session(), told(step(part)))[0].kind == TOOL


def test_what_came_right_after_an_edit_or_an_error_says_so():
    edit, failed = tool("edit", {"path": "a", "oldString": "1", "newString": "2"}), tool("shell", {"command": "npm test"}, exit=1)
    held = samples.of(session(), told(step(edit, Part("reasoning", "Now I test it.")), step(failed), step(Part("text", "One test fails.")), step(tool("read", {"path": "a"}))))
    # Thinking in between is passed over, since the next thing the model does is what tells.
    assert kinds(held) == [(CODE, ""), (THINKING, ""), (TOOL, "edit"), (SHORT, "error"), (TOOL, "")]
    assert held[2].before == held[0].part and held[3].before == failed
    broken = samples.of(session(), told(step(tool("read", {"path": "x"}, status="error", error="No such file")), step(tool("glob", {"pattern": "*"}))))
    assert broken[1].after == "error"


def test_a_new_message_starts_over():
    first, second = told(step(tool("edit", {"path": "a", "oldString": "1", "newString": "2"}))), told(step(Part("text", "Yes.")), text="Thanks?")
    assert samples.of(session(), [*first, Exchange(1, 2.0, second[0].text, second[0].steps)])[1].after == ""


def test_what_holds_nothing_is_no_sample():
    waiting = tool("shell", {"command": "sleep 9"}, status="running")
    assert samples.of(session(), told(step(Part("text", "  \n"), waiting, Part("reasoning", "")))) == []


def test_a_sample_names_its_model_and_the_way_it_came():
    held = samples.of(session(), told(step(Part("text", "Yes.")), step(Part("text", "No."), model="vendor/model-y", router="elsewhere")))
    assert [(one.model, one.provider) for one in held] == [(MODEL, "openrouter"), ("vendor/model-y", "elsewhere")]


@pytest.mark.parametrize("parts, coding", [
    ([tool("edit", {"path": "a"})], True), ([tool("bash", {"command": "ls"})], True), ([tool("read"), tool("grep")], True), ([tool("read")], False),
    ([Part("text", "```\na\n```"), Part("text", "```\nb\n```")], True), ([Part("text", "```\na\n```")], False), ([Part("text", "Apples and pears."), tool("webfetch")], False), ([], False)])
def test_a_session_is_coding_when_the_model_worked_on_a_project(parts, coding):
    assert opencode.is_coding(told(step(*parts))) is coding


def test_the_list_of_sessions_knows_which_are_coding(tmp_path):
    book = Database(tmp_path / "opencode.db")
    for id, made in (("ses_code", made_tool("edit", {"path": "a"}, "Done")), ("ses_talk", made_text("Apples do."))):
        book.session(id, at=1)
        book.user(id, "Hello", 2)
        book.step(id, 3, made)
    found = opencode.discover(Source(name="code", adapter="opencode", database=tmp_path / "opencode.db"))
    assert {one.key: one.coding for one in found} == {"ses_code": True, "ses_talk": False}


def test_the_responses_of_a_run_file_are_samples_too():
    turns = [Turn(0, 1.0, "t1", "q1", "Name one fruit.", {}, 200, True, answer="Pear", model=MODEL, provider="Alpha"),
             Turn(1, 2.0, "t1", "q2", "Tell me about pies.", {}, 200, True, answer=LONG_TEXT, model=MODEL, provider="Alpha"),
             Turn(2, 3.0, "t1", "q3", "Hi", {}, 500, False, error="down"), Turn(3, 4.0, "t1", "q4", "Hi", {}, 200, True, answer="")]
    held = samples.of(session(kind="probe-run", provider="Alpha"), turns)
    assert kinds(held) == [(SHORT, ""), (LONG, "")] and held[0].prompt == "Name one fruit." and held[0].provider == "Alpha"


# the frames --------------------------------------------------------------------------------------
def rich():
    """A session that can fill every frame."""
    edit = tool("edit", {"path": "a", "oldString": "1", "newString": "2"})
    return samples.of(session(), told(
        step(Part("reasoning", "I look first."), tool("read", {"path": "a"}), tool("grep", {"pattern": "b"}), edit), step(tool("shell", {"command": "npm test"}, exit=1)),
        step(tool("glob", {"pattern": "*.md"})), step(tool("write", {"path": "b", "content": "x\n"})), step(Part("text", LONG_TEXT)), step(Part("text", LONG_TEXT + "More.")),
        step(Part("text", "Done.")), step(tool("todowrite", {"todos": []}))))


def test_there_are_ten_frames_and_a_rich_session_fills_each():
    assert len(FRAMES) == LEAST == 10 and MOST == 40
    held = rich()
    assert samples.frames(held) == list(FRAMES)
    placed = samples.place(held, samples.frames(held))
    assert None not in placed and len(set(placed)) == 10
    for frame, at in zip(FRAMES, placed):
        assert frame in held[at].fits


def test_a_frame_the_session_cannot_fill_takes_any_sample():
    held = samples.of(session(), told(*[step(tool("read", {"path": str(at)})) for at in range(12)]))
    assert samples.frames(held) == [TOOL if frame == TOOL else ANY for frame in FRAMES]
    assert None not in samples.place(held[:10], samples.frames(held)) and samples.place(held[:9], samples.frames(held)).count(None) == 1


def test_a_sample_moves_over_when_another_one_needs_its_frame():
    held = rich()
    after = next(one for one in held if one.after == "edit")
    plain = [one for one in held if one.fits == (TOOL,)]
    placed = samples.place([after, *plain], list(FRAMES))  # the first could stand as a plain tool call, and then the others would not fit
    assert sum(at is not None for at in placed) == 1 + min(2, len(plain)) and FRAMES[placed.index(0)] in (AFTER_EDIT,)


# the copies --------------------------------------------------------------------------------------
@pytest.fixture
def sets(tmp_path):
    return Sets(Home(tmp_path / "data"))


def test_an_authentication_keeps_exact_copies(sets):
    held = rich()
    made = sets.open(session(), held, [one.id for one in held])
    kept = sets.load(made)
    assert kept.model == MODEL and kept.provider == "openrouter" and kept.session == "abc123" and kept.coding and kept.title == "Pie"
    assert [one["id"] for one in kept.samples] == [one.id for one in held]
    assert samples.part(kept.samples[1]) == held[1].part and kept.samples[1]["prompt"] == "Fix the pie"
    assert samples.part(kept.samples[4], "before") == held[3].part
    assert [one.id for one in sets.all()] == [made]
    assert sets.path(made).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("change, said", [
    (lambda ids: ids[:9], "Pick at least 10 samples."), (lambda ids: ids + ids[:1], "You picked a sample twice."), (lambda ids: ids[:-1] + ["9.9.9-abcdef"], "This session changed. Pick its samples again."),
    (lambda ids: [], "Pick at least 10 samples.")])
def test_a_pick_that_does_not_add_up_is_refused(sets, change, said):
    held = rich()
    with pytest.raises(Refused, match=said):
        sets.open(session(), held, change([one.id for one in held]))
    assert sets.all() == []


def test_more_than_the_most_is_refused(sets):
    held = samples.of(session(), told(*[step(tool("read", {"path": str(at)})) for at in range(MOST + 1)]))
    with pytest.raises(Refused, match="Pick at most 40 samples."):
        sets.open(session(), held, [one.id for one in held])


def test_an_empty_frame_is_named(sets):
    held = rich()
    with pytest.raises(Refused, match="Thinking"):
        extra = samples.of(session(), told(*[step(tool("read", {"path": str(at)})) for at in range(3)]))
        sets.open(session(), held + extra, [one.id for one in held if one.kind != THINKING] + [one.id for one in extra][:1])


def test_samples_of_two_models_are_refused(sets):
    mixed = samples.of(session(), told(*[step(tool("read", {"path": str(at)}), model=MODEL if at else "vendor/model-y") for at in range(10)]))
    with pytest.raises(Refused, match="one model"):
        sets.open(session(), mixed, [one.id for one in mixed])


@pytest.mark.parametrize("damage", ["", "{", "[]", '{"format": "oiv-samples/1"}', '{"format": "other"}'])
def test_a_file_that_is_none_is_passed_over(sets, damage):
    held = rich()
    made = sets.open(session(), held, [one.id for one in held])
    sets.path(made).write_text(damage, encoding="utf-8")
    assert sets.load(made) is None and sets.all() == []


def test_an_authentication_can_be_deleted(sets):
    held = rich()
    made = sets.open(session(), held, [one.id for one in held])
    sets.forget(made)
    assert sets.load(made) is None
