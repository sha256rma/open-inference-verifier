"""Sessions read from OpenCode's own database. Every database here is made up, with the tables and the rows the real one has."""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from conftest import DECOY_SECRETS
from oiv.config import Source
from oiv.prices import listings, who_charged
from oiv.sessions import opencode
from oiv.sessions.opencode import charged, discover, exchanges, is_open
from oiv.sessions.probe_runs import SUMMARY, SourceError, pack, unpack
from oiv.store import Store

START = 1_700_000_000.0  # seconds since 1970, in November 2023. Every time below counts from here
PROMPT, ANSWER, CACHED = 2e-7, 8e-7, 2e-8  # what Alpha charges for one token
SESSIONS = """
CREATE TABLE `session_v2` (`id` text PRIMARY KEY, `project_id` text NOT NULL, `workspace_id` text, `parent_id` text, `fork_session_id` text,
    `fork_boundary` text, `slug` text NOT NULL, `directory` text NOT NULL, `path` text, `title` text, `version` text NOT NULL, `share_url` text,
    `summary_additions` integer, `summary_deletions` integer, `summary_files` integer, `summary_diffs` text, `metadata` text,
    `cost` real DEFAULT 0 NOT NULL, `tokens_input` integer DEFAULT 0 NOT NULL, `tokens_output` integer DEFAULT 0 NOT NULL,
    `tokens_reasoning` integer DEFAULT 0 NOT NULL, `tokens_cache_read` integer DEFAULT 0 NOT NULL, `tokens_cache_write` integer DEFAULT 0 NOT NULL,
    `revert` text, `permission` text, `agent` text, `model` text, `time_created` integer NOT NULL, `time_updated` integer NOT NULL,
    `time_busy` integer, `time_idle` integer, `time_viewed` integer, `idle_outcome` text, `time_compacting` integer, `time_archived` integer,
    `time_suspended` integer, `resume_attempts` integer DEFAULT 0 NOT NULL, `doorbell` integer DEFAULT false NOT NULL);
CREATE TABLE `session_message` (`id` text PRIMARY KEY, `session_id` text NOT NULL, `type` text NOT NULL, `seq` integer NOT NULL,
    `time_created` integer NOT NULL, `time_updated` integer NOT NULL, `data` text NOT NULL);
CREATE UNIQUE INDEX `session_message_session_seq_idx` ON `session_message` (`session_id`,`seq`);
CREATE TABLE `credential` (`id` text PRIMARY KEY, `value` text NOT NULL);
CREATE TABLE `project` (`id` text PRIMARY KEY, `worktree` text NOT NULL, `vcs` text, `name` text, `icon_url` text, `icon_color` text,
    `time_created` integer NOT NULL, `time_updated` integer NOT NULL, `time_initialized` integer, `sandboxes` text NOT NULL, `commands` text);
"""
PARTS = """
CREATE TABLE `session_part` (`message_id` text NOT NULL, `session_id` text NOT NULL, `ordinal` integer NOT NULL, `type` text NOT NULL,
    `call_id` text, `time_created` integer NOT NULL, `time_updated` integer NOT NULL, `data` text NOT NULL, PRIMARY KEY(`message_id`, `ordinal`));
"""
FIRST_VERSION = """
CREATE TABLE `session` (`id` text PRIMARY KEY, `title` text NOT NULL, `time_created` integer NOT NULL, `time_updated` integer NOT NULL);
CREATE TABLE `message` (`id` text PRIMARY KEY, `session_id` text NOT NULL, `data` text NOT NULL);
CREATE TABLE `part` (`id` text PRIMARY KEY, `message_id` text NOT NULL, `session_id` text NOT NULL, `data` text NOT NULL);
CREATE TABLE `credential` (`id` text PRIMARY KEY, `value` text NOT NULL);
"""


def ms(at: float) -> int:
    return round((START + at) * 1000)


def text(words):
    return {"type": "text", "text": words}


def thought(words):
    return {"type": "reasoning", "text": words, "time": {"created": ms(0)}, "native": {"signature": "c2lnbmF0dXJl"}}


def tool(name, given, result, status="completed"):
    state = {"status": status, "input": given}
    state.update({"error": {"type": "tool.execution", "message": result}} if status == "error" else {"content": [text(result)]})
    return {"type": "tool", "id": "call_1", "name": name, "executed": False, "state": state, "time": {"created": ms(0), "ran": ms(1)}}


class Database:
    """A made-up database, filled the way OpenCode fills it. Times are seconds after START."""

    def __init__(self, path, schema=SESSIONS + PARTS):
        self.path, self.rows = path, 0
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(schema)
        self.db.execute("INSERT INTO credential VALUES ('cred_1', ?)", (json.dumps({"type": "key", "key": DECOY_SECRETS[2]}),))
        self.db.commit()
        if "`project`" in schema:
            self.project("global", "/")  # where OpenCode puts a session that was started outside every project

    def project(self, id, worktree, name=None):
        self.db.execute("INSERT INTO project (id, worktree, name, time_created, time_updated, sandboxes, commands) VALUES (?, ?, ?, ?, ?, '[]', ?)",
                        (id, worktree, name, ms(0), ms(0), json.dumps({"start": f"serve --key {DECOY_SECRETS[2]}"})))
        self.db.commit()
        return id

    def session(self, id="ses_pie", title="Fruit for a pie", at=0.0, parent=None, fork=None, version="2.6.7", project="global"):
        self.db.execute("INSERT INTO session_v2 (id, project_id, parent_id, fork_session_id, slug, directory, title, version, time_created, "
                        "time_updated) VALUES (?, ?, ?, ?, ?, '/home/cook', ?, ?, ?, ?)",
                        (id, project, parent, fork, id, title, version, ms(at), ms(at)))
        self.db.commit()
        return id

    def message(self, session, type, at, data, parts=(), seq=None):
        self.rows += 1
        id = f"msg_{self.rows}"
        data = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        self.db.execute("INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)", (id, session, type, seq or self.rows * 10, ms(at), ms(at), data))
        for ordinal, part in enumerate(parts):
            self.db.execute("INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (id, session, ordinal, part["type"], part.get("id"), ms(at), ms(at), json.dumps(part, ensure_ascii=False)))
        self.db.commit()
        return id

    def user(self, session, words, at):
        id = self.message(session, "user", at, {"text": words, "time": {"created": ms(at)}})
        self.touch(session, at)
        return id

    def step(self, session, at, *parts, model="vendor/model-x", router="openrouter", input=1000, output=50, reasoning=0, read=0, seq=None, **changes):
        data = {
            "agent": "build", "model": {"id": model, "providerID": router, "variant": "default"}, "credentialID": "cred_1", "content": [],
            "finish": "stop", "cost": input * PROMPT + read * CACHED + (output + reasoning) * ANSWER,
            "tokens": {"input": input, "output": output, "reasoning": reasoning, "cache": {"read": read, "write": 0}},
            "time": {"created": ms(at), "firstToken": ms(at + 0.5), "streamed": ms(at + 2), "completed": ms(at + 7)},
        }
        data = {name: value for name, value in {**data, **changes}.items() if value is not None}
        id = self.message(session, "assistant", at, data, parts, seq)
        self.touch(session, at)
        return id

    def failed(self, session, at, message="The host is busy.", **changes):
        return self.step(session, at, finish="error", error={"type": "provider.rate-limit", "message": message, "status": 429},
                         **{"cost": None, "tokens": None, **changes})

    def running(self, session, at, *parts):
        return self.step(session, at, *parts, finish=None, cost=None, tokens=None, time={"created": ms(at)})

    def touch(self, session, at):
        self.db.execute("UPDATE session_v2 SET time_updated = ? WHERE id = ?", (ms(at), session))
        self.db.commit()


@pytest.fixture
def book(tmp_path):
    return Database(tmp_path / "opencode.db")


@pytest.fixture
def pie(book):
    """One session with two exchanges, the first with two calls."""
    book.session()
    book.user("ses_pie", "Which fruit goes in a pie?", 10)
    book.step("ses_pie", 11, thought("They bake."), tool("read", {"path": "fruits.txt"}, "apple\npear"), finish="tool-calls")
    book.step("ses_pie", 20, text("Apples do, and pears."), input=200, read=900, output=12)
    book.message("ses_pie", "idle", 28, {"outcome": "succeeded", "time": {"created": ms(28)}})
    book.user("ses_pie", "And which tool peels them?", 40)
    book.step("ses_pie", 41, text("A peeler."), input=100, read=1100, output=4, reasoning=30)
    return book


def source(book, **changes):
    return Source(**{"name": "code", "adapter": "opencode", "database": book.path, **changes})


def only(book, **changes):
    session, = discover(source(book, **changes))
    return session


# what is read ------------------------------------------------------------------------------
def test_a_message_and_the_calls_that_followed_it_are_one_exchange(pie):
    first, second = exchanges(only(pie))
    assert (first.index, first.ts, first.text) == (0, START + 10, "Which fruit goes in a pie?")
    assert (second.index, second.ts, second.text) == (1, START + 40, "And which tool peels them?")
    assert [[step.index for step in exchange.steps] for exchange in (first, second)] == [[0, 1], [2]]


def test_a_step_says_what_was_asked_of_whom_what_it_used_and_what_it_cost(pie):
    step = exchanges(only(pie))[1].steps[0]
    assert (step.model, step.router, step.finish, step.error, step.ts) == ("vendor/model-x", "openrouter", "stop", "", START + 41)
    assert (step.input, step.cache_read, step.cache_write, step.output, step.reasoning) == (100, 1100, 0, 4, 30)
    assert step.cost == 100 * PROMPT + 1100 * CACHED + 34 * ANSWER


def test_a_step_takes_as_long_as_the_answer_and_not_as_its_tools(book):
    book.session()
    book.step("ses_pie", 0)
    book.step("ses_pie", 10, time={"created": ms(10), "completed": ms(13)})  # saved by a version that did not note the end of the answer
    book.step("ses_pie", 20, time={"created": ms(20)})
    assert [step.seconds for step in exchanges(only(book))[0].steps] == [2.0, 3.0, None]


def test_text_reasoning_and_tools_are_kept_in_the_order_they_came(pie):
    looked, told = exchanges(only(pie))[0].steps
    assert [part.kind for part in looked.parts] == ["reasoning", "tool"]
    assert looked.parts[0].text == "They bake."
    assert (looked.parts[1].name, looked.parts[1].status, looked.parts[1].output) == ("read", "completed", "apple\npear")
    assert json.loads(looked.parts[1].input) == {"path": "fruits.txt"}
    assert [(part.kind, part.text) for part in told.parts] == [("text", "Apples do, and pears.")]


def test_tool_input_and_output_are_kept_in_every_shape_they_come_in(book):
    file = {"type": "file", "uri": "data:image/png;base64,AAAA", "mime": "image/png", "name": "pear.png"}
    several = tool("look", {"what": "pêche"}, "two pictures")
    several["state"]["content"] += [file, {**file, "name": None}]
    writing = {"type": "tool", "id": "call_2", "name": "write", "state": {"status": "streaming", "input": '{"path": "li'}, "time": {}}
    book.session()
    book.step("ses_pie", 1, several, writing, tool("saw", {"wood": "oak"}, "The saw is blunt.", status="error"))
    look, write, saw = exchanges(only(book))[0].steps[0].parts
    assert look.input == '{"what": "pêche"}' and look.output == "two pictures\n[pear.png]\n[image/png]"
    assert (write.status, write.input, write.output) == ("streaming", '{"path": "li', "")
    assert (saw.status, saw.error, saw.output) == ("error", "The saw is blunt.", "")


def test_a_tool_that_failed_keeps_its_error_apart_from_what_it_gave_back_until_then(book):
    cut = tool("saw", {"wood": "oak"}, "The saw is blunt.", status="error")
    cut["state"]["content"] = [text("Half a plank.")]
    unnamed = tool("saw", {"wood": "elm"}, None, status="error")
    unnamed["state"]["error"] = {"type": "tool.aborted"}
    book.session()
    book.step("ses_pie", 1, cut, unnamed, tool("read", {"path": "a"}, "b"))
    assert [(part.error, part.output) for part in exchanges(only(book))[0].steps[0].parts] == [
        ("The saw is blunt.", "Half a plank."), ("tool.aborted", ""), ("", "b")]


def test_a_tool_keeps_what_opencode_noted_about_its_run(book):
    ran = tool("shell", {"command": "ls"}, "a.txt")
    ran["state"]["metadata"] = {"status": "exited", "exit": 1, "truncated": False, "note": "pêche"}
    odd = tool("shell", {"command": "ls"}, "a.txt")
    odd["state"]["metadata"] = ["exit", 1]
    book.session()
    book.step("ses_pie", 1, ran, odd, tool("read", {"path": "a"}, "b"))
    first, second, third = exchanges(only(book))[0].steps[0].parts
    assert json.loads(first.metadata) == {"status": "exited", "exit": 1, "truncated": False, "note": "pêche"} and "pêche" in first.metadata
    assert (second.metadata, third.metadata) == ("", "")


def test_reasoning_says_how_long_it_took_where_its_start_and_its_end_are_noted(book):
    timed = lambda words, **times: {**thought(words), "time": {name: ms(at) for name, at in times.items()}}
    book.session()
    book.step("ses_pie", 1, timed("They bake.", created=1, completed=9.5), thought("And they cool."), timed("Backwards.", created=5, completed=2),
              {**thought("At noon."), "time": "noon"}, text("Pear"))
    assert [part.seconds for part in exchanges(only(book))[0].steps[0].parts] == [8.5, None, None, None, None]


def test_a_part_that_holds_nothing_is_left_out(book):
    book.session()
    book.step("ses_pie", 1, thought(""), text("Pear"), {"type": "picture", "data": "AAAA"})
    assert [part.kind for part in exchanges(only(book))[0].steps[0].parts] == ["text"]


def test_calls_before_the_first_message_make_an_exchange_without_a_text(book):
    book.session()
    book.step("ses_pie", 5, text("Hello."))
    book.user("ses_pie", "Name a fruit.", 10)
    book.step("ses_pie", 11, text("Pear"))
    assert [(exchange.text, exchange.ts, len(exchange.steps)) for exchange in exchanges(only(book))] == [
        ("", START + 5, 1), ("Name a fruit.", START + 10, 1)]


def test_a_message_nothing_answered_is_an_exchange_without_steps(pie):
    pie.user("ses_pie", "Stop.", 60)
    assert [len(exchange.steps) for exchange in exchanges(only(pie))] == [2, 1, 0]


def test_a_compaction_is_a_call_of_its_own(pie):
    """OpenCode asks the model for a summary when a session grows too long, and pays for it."""
    spent = {"tokens": {"input": 2000, "output": 90, "reasoning": 0, "cache": {"read": 0, "write": 0}}, "cost": 2000 * PROMPT + 90 * ANSWER}
    model = {"id": "vendor/model-x", "providerID": "openrouter"}
    pie.message("ses_pie", "compaction", 50, {"status": "running", "reason": "auto", "summary": ""})
    pie.message("ses_pie", "compaction", 51, {"status": "completed", "reason": "auto", "model": model, "summary": "They bake a pie.", **spent})
    last = exchanges(only(pie))[1].steps
    assert [(step.finish, step.parts[0].text) for step in last] == [("stop", "A peeler."), ("compaction", "They bake a pie.")]
    assert only(pie).ok == 4 and len(charged(only(pie))) == 4


# the summary -------------------------------------------------------------------------------
def test_a_session_is_known_by_its_source_and_its_key(pie):
    session = only(pie)
    assert (session.kind, session.key, session.title, session.path) == ("opencode", "ses_pie", "Fruit for a pie", pie.path)
    assert session.id == hashlib.sha1(b"code/ses_pie").hexdigest()[:12]
    assert (session.source, session.claimed_model, session.route, session.via) == ("code", "vendor/model-x", "openrouter", "openrouter")
    assert session.provider is None and session.error is None  # the database does not say which host answered
    assert only(pie, via="hub").via == "hub"


def test_a_summary_adds_up_every_call(pie):
    pie.failed("ses_pie", 42)
    session = only(pie)
    assert (session.turns, session.ok, session.failed) == (2, 3, 1)
    assert session.models == {"vendor/model-x": 3}
    assert (session.started, session.ended) == (START + 11, START + 42)
    assert session.prompt_tokens == 1000 + 1100 + 1200 and session.completion_tokens == 50 + 12 + 34
    assert session.cost == pytest.approx(1300 * PROMPT + 2000 * CACHED + 96 * ANSWER) and session.cost_unit == "usd"


def test_answers_and_failures_are_spread_over_the_time_as_in_the_other_reader(pie):
    pie.failed("ses_pie", 42)
    session = only(pie)
    assert len(session.activity) == len(session.failures) == 96
    assert (sum(session.activity), session.activity[0], session.activity[-1]) == (3, 1, 0)
    assert (sum(session.failures), session.failures[-1]) == (1, 1)


def test_reasoning_is_on_when_more_than_half_of_the_answers_have_it(pie):
    assert only(pie).reasoning is False
    for at in (50, 60):
        pie.step("ses_pie", at, reasoning=8)
    assert only(pie).reasoning is True


def test_a_step_that_failed_keeps_what_was_said_about_it(book):
    book.session()
    book.user("ses_pie", "Name a fruit.", 0)
    book.failed("ses_pie", 1, "The host is busy.")
    book.failed("ses_pie", 2, None)
    steps = exchanges(only(book))[0].steps
    assert [(step.finish, step.error, step.cost, step.input) for step in steps] == [
        ("error", "The host is busy.", 0.0, 0), ("error", "provider.rate-limit", 0.0, 0)]


def test_a_step_that_still_runs_is_neither_an_answer_nor_a_failure(pie):
    pie.running("ses_pie", 60, text("A pear pie"))
    session = only(pie)
    assert (session.ok, session.failed, session.ended) == (3, 0, START + 41)
    last = exchanges(session)[1].steps[-1]
    assert (last.finish, last.error, last.cost, last.parts[0].text) == ("", "", 0.0, "A pear pie")


def test_a_step_whose_tools_still_run_is_not_an_answer_yet(pie):
    """OpenCode notes when the answer was complete, and says why the step ended and what it cost only after its tools have run."""
    pie.step("ses_pie", 60, tool("read", {"path": "pies.txt"}, "", "running"), finish=None, cost=None, tokens=None,
             time={"created": ms(60), "firstToken": ms(60.5), "streamed": ms(62)})
    session = only(pie)
    assert (session.ok, session.failed, session.models) == (3, 0, {"vendor/model-x": 3})
    last = exchanges(session)[1].steps[-1]
    assert (last.finish, last.error, last.seconds, last.parts[0].status) == ("", "", 2.0, "running")


def test_a_step_that_ended_without_a_reason_is_an_answer(book):
    book.session()
    book.step("ses_pie", 1, text("Pear"), finish=None)
    assert only(book).ok == 1 and exchanges(only(book))[0].steps[0].finish == "unknown"


# which sessions are listed -----------------------------------------------------------------
def test_a_session_that_never_went_through_the_router_is_not_listed(book):
    book.session("ses_local", "A local model")
    book.step("ses_local", 1, router="workshop")
    book.session("ses_empty", "Nothing asked yet")
    assert discover(source(book)) == []


def test_a_session_whose_calls_name_no_model_is_not_listed(book):
    book.session()
    book.step("ses_pie", 1, model=None)
    assert discover(source(book)) == []


def test_calls_to_another_service_are_listed_beside_the_routers_and_not_held_against_its_prices(pie):
    pie.step("ses_pie", 50, model="small-model", router="workshop", cost=0.0)
    session = only(pie)
    assert (session.ok, session.claimed_model, session.models) == (4, "vendor/model-x", {"vendor/model-x": 3, "small-model": 1})
    assert [step.router for step in exchanges(session)[1].steps] == ["openrouter", "workshop"] and len(charged(session)) == 3


@pytest.mark.parametrize("start", opencode.CLOSED)
def test_a_session_of_a_closed_model_is_not_listed(book, start):
    book.session()
    book.step("ses_pie", 1, model=f"{start}9-large")
    book.step("ses_pie", 2, model=f"~{start}9-latest")
    assert discover(source(book)) == [] and not is_open(f"{start}9-large".upper())


@pytest.mark.parametrize("name", [*opencode.OPEN, "vendor/model-x", "vendor/model-x:free", "~vendor/model-latest"])
def test_a_model_the_list_does_not_name_counts_as_open(name):
    assert is_open(name)


def test_the_model_a_session_is_listed_under_is_the_open_one_most_calls_used(book):
    closed = f"{opencode.CLOSED[0]}model"
    book.session()
    for at, model in enumerate(["vendor/model-y", "vendor/model-x", closed, closed, closed, "vendor/model-x"]):
        book.step("ses_pie", at, model=model)
    session = only(book)
    assert session.claimed_model == "vendor/model-x" and len(charged(session)) == 2
    assert session.models == {"vendor/model-y": 1, "vendor/model-x": 2, closed: 3}


def test_a_title_is_masked_before_it_is_kept_and_an_empty_one_is_none(book, tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    book.session("ses_a", f"Try {DECOY_SECRETS[2]} on it", at=1)
    book.step("ses_a", 1)
    book.session("ses_b", None, at=2)
    book.step("ses_b", 2)
    assert [session.title for session in discover(source(book), store)] == ["Try [redacted] on it", None]
    assert DECOY_SECRETS[2].encode() not in (tmp_path / "oiv.sqlite").read_bytes()


# what a card shows of a session ------------------------------------------------------------
def test_a_session_has_the_name_somebody_gave_its_project(book):
    book.session(project=book.project("prj_pie", "/home/cook/kitchen", "  Pie   shop "))
    book.step("ses_pie", 1)
    assert only(book).project == "Pie shop"


@pytest.mark.parametrize("worktree", ["/home/cook/kitchen", "/home/cook/kitchen/", "C:/Users/cook/kitchen"])
def test_a_project_without_a_name_is_called_by_the_last_part_of_its_folder(book, worktree):
    for name in (None, "", "  "):
        book.db.execute("DELETE FROM session_v2")
        book.db.execute("DELETE FROM project WHERE id = 'prj_pie'")
        book.session(project=book.project("prj_pie", worktree, name))
        book.step("ses_pie", 1)
        assert only(book).project == "kitchen", name


@pytest.mark.parametrize("worktree", ["/", "", "C:/", "{home}", "{home}/"])
def test_the_root_and_the_folder_of_the_person_name_no_project(book, tmp_path, monkeypatch, worktree):
    """The last part of that folder is the name of an account."""
    monkeypatch.setenv("HOME", str(tmp_path / "cook"))
    book.session(project=book.project("prj_home", worktree.format(home=tmp_path / "cook")))
    book.step("ses_pie", 1)
    assert only(book).project is None


def test_a_session_outside_every_project_and_one_in_a_scratch_folder_have_no_project(book):
    book.session("ses_a", at=1)
    book.session("ses_b", at=2, project=book.project("scratch-1f3a", "/home/cook/.local/share/opencode/scratch/1f3a", "Scratch"))
    book.session("ses_c", at=3, project="prj_gone")
    for id in ("ses_a", "ses_b", "ses_c"):
        book.step(id, 5)
    assert [session.project for session in discover(source(book))] == [None, None, None]


def test_the_name_of_a_project_is_masked_before_it_is_kept(book, tmp_path):
    book.session(project=book.project("prj_pie", "/home/cook/kitchen", f"Pie {DECOY_SECRETS[2]}"))
    book.step("ses_pie", 1)
    session, = discover(source(book), Store(tmp_path / "oiv.sqlite"))
    assert session.project == "Pie [redacted]" and DECOY_SECRETS[2].encode() not in (tmp_path / "oiv.sqlite").read_bytes()


def test_a_project_that_gets_another_name_shows_it_on_the_next_read(pie, tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    assert discover(source(pie), store)[0].project is None
    pie.project("prj_pie", "/home/cook/kitchen")
    pie.db.execute("UPDATE session_v2 SET project_id = 'prj_pie'")
    pie.db.commit()
    assert discover(source(pie), store)[0].project == "kitchen"
    pie.db.execute("UPDATE project SET name = 'Pie shop' WHERE id = 'prj_pie'")
    pie.db.commit()
    assert discover(source(pie), store)[0].project == "Pie shop"


def test_a_session_begins_with_the_first_message_somebody_wrote(pie):
    assert only(pie).preview == "Which fruit goes in a pie?"


def test_a_session_nobody_wrote_in_has_no_beginning(book):
    book.session()
    book.step("ses_pie", 1, text("Hello."))
    book.message("ses_pie", "user", 2, {"text": ["Name a fruit."]})
    book.message("ses_pie", "user", 3, '{"text": "Cut sh')
    assert only(book).preview == ""
    book.user("ses_pie", "  Name\n\na   fruit. ", 4)
    assert only(book).preview == "Name a fruit."


def test_a_long_beginning_is_cut_one_letter_past_what_a_card_shows_and_its_secrets_are_masked_first(book):
    book.session()
    book.user("ses_pie", f"Use {DECOY_SECRETS[2]} and then " + "peel " * 200, 1)
    book.step("ses_pie", 2)
    preview = only(book).preview
    assert preview.startswith("Use [redacted] and then peel peel") and len(preview) == opencode.PREVIEW + 1


def test_a_fork_begins_with_the_first_message_that_is_its_own(pie):
    pie.session("ses_fork", "Fruit for a pie (fork)", at=100, fork="ses_pie")
    pie.db.execute("INSERT INTO session_message SELECT 'copy_' || id, 'ses_fork', type, seq, time_created, time_updated, data FROM session_message")
    pie.db.commit()
    pie.user("ses_fork", "And a tart?", 110)
    pie.step("ses_fork", 111, text("Plums."))
    assert {session.key: session.preview for session in discover(source(pie))} == {"ses_pie": "Which fruit goes in a pie?", "ses_fork": "And a tart?"}


def test_the_beginning_is_read_each_time_and_the_cache_never_holds_it(pie, tmp_path, reads):
    store = Store(tmp_path / "oiv.sqlite")
    first, again = discover(source(pie), store), discover(source(pie), store)
    assert reads == ["ses_pie"] and first == again and again[0].preview == "Which fruit goes in a pie?"
    assert "preview" not in pack(again[0]) and unpack(pack(again[0])).preview == ""
    assert b"Which fruit" not in (tmp_path / "oiv.sqlite").read_bytes()


def test_a_session_knows_when_opencode_made_it_and_when_it_last_changed(pie):
    session = only(pie)
    assert (session.created, session.updated) == (START, START + 41)
    pie.touch("ses_pie", 500)  # a change that is no call, such as another title
    assert (only(pie).created, only(pie).updated, only(pie).ended) == (START, START + 500, START + 41)


def test_a_session_whose_times_no_calendar_holds_goes_by_its_calls(pie):
    pie.db.execute("UPDATE session_v2 SET time_created = 0, time_updated = ?", (10**16,))
    pie.db.commit()
    assert (only(pie).created, only(pie).updated) == (START + 11, START + 41)


def test_the_mark_of_a_summary_went_up_with_its_new_fields(pie):
    assert SUMMARY == "6" and {"project", "created", "updated"} <= set(pack(only(pie)))


# sessions that came from another one -------------------------------------------------------
def test_a_session_started_by_another_one_is_part_of_it(pie):
    pie.session("ses_child", "Look for tools", at=12, parent="ses_pie")
    pie.user("ses_child", "List the tools in the drawer.", 12)
    pie.step("ses_child", 13, text("A peeler."))
    pie.session("ses_grandchild", "Look closer", at=14, parent="ses_child")
    pie.step("ses_grandchild", 14)
    pie.step("ses_child", 90, text("Found another."))  # it went on after the session it belongs to was done
    session = only(pie)
    first, second = exchanges(session)
    assert [(step.index, step.ts - START, step.helper) for step in first.steps] == [
        (0, 11, ""), (1, 13, "Look for tools"), (2, 14, "Look closer"), (3, 20, "")]
    assert [(step.index, step.ts - START, step.helper) for step in second.steps] == [(4, 41, ""), (5, 90, "Look for tools")]
    assert (session.turns, session.ok, len(charged(session))) == (2, 6, 6)


def test_a_session_is_listed_for_what_the_ones_it_started_did(book):
    book.session()
    book.user("ses_pie", "Ask the other one.", 0)
    book.step("ses_pie", 1, router="workshop")
    assert discover(source(book)) == []
    book.session("ses_child", "The other one", parent="ses_pie")
    book.step("ses_child", 0.5)
    session = only(book)
    assert (session.key, session.claimed_model, session.ok) == ("ses_pie", "vendor/model-x", 2)
    assert [step.helper for step in exchanges(session)[0].steps] == ["The other one", ""]


def test_a_session_whose_parent_is_gone_stands_by_itself(book):
    book.session("ses_child", "Look for tools", parent="ses_gone")
    book.user("ses_child", "List the tools.", 0)
    book.step("ses_child", 1)
    assert (only(book).key, exchanges(only(book))[0].text) == ("ses_child", "List the tools.")


def test_a_helper_without_a_title_is_told_apart_by_its_key(pie):
    pie.session("ses_child", None, parent="ses_pie")
    pie.step("ses_child", 13)
    assert [step.helper for step in exchanges(only(pie))[0].steps] == ["", "ses_child", ""]


def test_sessions_that_name_each_other_as_parent_do_not_hang_the_reader(book):
    book.session("ses_a", parent="ses_b")
    book.session("ses_b", parent="ses_a")
    book.step("ses_a", 1)
    assert discover(source(book))


def test_a_fork_does_not_count_the_calls_it_was_copied_with(pie):
    """OpenCode copies the messages into the new session, with the place, the time and the cost each had."""
    pie.session("ses_fork", "Fruit for a pie (fork)", at=100, fork="ses_pie")
    pie.db.execute("INSERT INTO session_message SELECT 'copy_' || id, 'ses_fork', type, seq, time_created, time_updated, data FROM session_message")
    pie.db.commit()
    assert [session.key for session in discover(source(pie))] == ["ses_pie"]
    pie.user("ses_fork", "And a tart?", 110)
    pie.step("ses_fork", 111, text("Plums."))
    fork = next(session for session in discover(source(pie)) if session.key == "ses_fork")
    assert (fork.turns, fork.ok, [exchange.text for exchange in exchanges(fork)]) == (1, 1, ["And a tart?"])
    pie.db.execute("DELETE FROM session_message WHERE session_id = 'ses_pie'")
    pie.db.execute("DELETE FROM session_v2 WHERE id = 'ses_pie'")
    pie.db.commit()
    assert (only(pie).key, only(pie).turns, only(pie).ok) == ("ses_fork", 3, 4)  # nobody else has these calls now


# what a call cost --------------------------------------------------------------------------
def listed(*hosts):
    return listings({"data": {"endpoints": [
        {"tag": tag, "provider_name": host, "pricing": {"prompt": str(prompt), "completion": str(ANSWER), "input_cache_read": str(CACHED)}}
        for tag, host, prompt in hosts]}})


def test_the_cost_of_the_calls_names_the_host(pie):
    charge = who_charged(charged(only(pie)), listed(("alpha/fast", "Alpha", PROMPT), ("beta", "Beta", 3e-7)))
    assert (charge.host, charge.tags, charge.fitted, charge.steps) == ("Alpha", ("alpha/fast",), 3, 3)


def test_a_call_that_failed_is_not_held_against_a_price(pie):
    """OpenCode works the cost of a broken answer out by itself when the router never told it."""
    pie.failed("ses_pie", 42, cost=0.123, tokens={"input": 10, "output": 1, "reasoning": 0, "cache": {"read": 0, "write": 0}})
    assert who_charged(charged(only(pie)), listed(("alpha", "Alpha", PROMPT))).host == "Alpha"
    assert only(pie).cost > 0.123


@pytest.mark.parametrize("version, calls", [("1.2.10", 0), ("2.1.4", 0), ("2.2.0", 1), ("2.10.0", 1), ("", 0)])
def test_the_costs_an_early_version_saved_are_not_held_against_a_price(book, version, calls):
    """It worked them out from a table of prices, so they would fit the host whose price is in that table."""
    book.session(version=version)
    book.step("ses_pie", 1)
    assert len(charged(only(book))) == calls and only(book).cost == 1000 * PROMPT + 50 * ANSWER


def test_a_charge_keeps_the_time_of_its_call(pie):
    assert [one.ts for one in charged(only(pie))] == [START + 11, START + 20, START + 41]


# the database as it is found ---------------------------------------------------------------
def test_no_table_but_the_three_of_the_sessions_and_the_one_of_the_projects_is_read(pie, tmp_path, monkeypatch):
    touched = set()

    class Watched(sqlite3.Connection):
        def set_authorizer(self, rule):
            def watch(action, first, *rest):
                if action == sqlite3.SQLITE_READ:
                    touched.add(first)
                return rule(action, first, *rest)
            super().set_authorizer(watch)

    plain = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *args, **more: plain(*args, **{"factory": Watched, **more}))
    store = Store(tmp_path / "oiv.sqlite")
    session, = discover(source(pie), store)
    said = repr((session, exchanges(session), charged(session)))
    assert touched == {"session_v2", "session_message", "session_part", "project"}
    assert DECOY_SECRETS[2] not in said and "cred_1" not in said
    assert DECOY_SECRETS[2].encode() not in (tmp_path / "oiv.sqlite").read_bytes()


@pytest.mark.parametrize("query", ["SELECT value FROM credential", "SELECT COUNT(*) FROM credential", "SELECT name FROM sqlite_master",
                                   "SELECT id FROM session_v2 WHERE id IN (SELECT value FROM credential)", "DELETE FROM session_v2",
                                   "UPDATE session_v2 SET title = 'x'", "DROP TABLE session_part", "ATTACH 'other.db' AS other",
                                   "PRAGMA user_version", "SELECT commands FROM project", "SELECT * FROM project", "SELECT COUNT(*) FROM project",
                                   "SELECT id FROM project WHERE sandboxes = '[]'"])
def test_the_connection_refuses_every_other_query(pie, query):
    with opencode._reading("code", pie.path) as db:
        with pytest.raises(sqlite3.DatabaseError):
            db.execute(query)
        assert db.execute("SELECT COUNT(*) FROM session_v2").fetchone()[0] == 1
        assert [tuple(row) for row in db.execute("SELECT id, name, worktree FROM project")] == [("global", None, "/")]


def test_reading_changes_nothing_in_the_file(pie):
    pie.db.close()
    before = pie.path.read_bytes()
    assert len(exchanges(only(pie))) == 2 and pie.path.read_bytes() == before


def test_a_file_that_is_not_there_gives_nothing_and_is_not_made(tmp_path):
    assert discover(Source(name="code", adapter="opencode", database=tmp_path / "opencode.db")) == []
    assert discover(Source(name="code", adapter="opencode")) == []  # nor is there one where OpenCode puts it
    assert list(tmp_path.iterdir()) == []


def test_a_folder_that_may_not_be_entered_gives_nothing(pie):
    session, folder = only(pie), pie.path.parent
    folder.chmod(0)
    try:
        assert discover(source(pie)) == [] and exchanges(session) == []
    finally:
        folder.chmod(0o700)


def test_the_home_folder_is_found_in_the_path(pie, monkeypatch):
    monkeypatch.setenv("HOME", str(pie.path.parent))
    session, = discover(Source(name="code", adapter="opencode", database=Path("~/opencode.db")))
    assert session.path == pie.path


def test_a_path_with_odd_characters_is_opened_as_it_is_written(tmp_path):
    (tmp_path / "50% off? #1").mkdir()
    book = Database(tmp_path / "50% off? #1" / "opencode.db")
    book.session()
    book.step("ses_pie", 1)
    assert only(book).ok == 1


def test_a_session_that_is_gone_has_no_exchanges_and_no_charges(pie):
    session = only(pie)
    pie.db.execute("DELETE FROM session_v2")
    pie.db.commit()
    assert exchanges(session) == [] and charged(session) == []
    session.path = pie.path.with_name("moved.db")
    assert exchanges(session) == [] and charged(session) == []


def test_a_database_another_program_holds_is_refused_in_one_sentence(pie, monkeypatch):
    monkeypatch.setattr(opencode, "WAIT", 0.05)
    session = only(pie)
    pie.db.execute("PRAGMA locking_mode = EXCLUSIVE")
    pie.db.execute("BEGIN EXCLUSIVE")
    for read in (lambda: discover(source(pie)), lambda: exchanges(session), lambda: charged(session)):
        with pytest.raises(SourceError) as refusal:
            read()
        assert str(refusal.value) == (f"source 'code': the OpenCode database {pie.path} is held by another program and could not be read. "
                                      "Try again in a moment")


@pytest.mark.parametrize("schema", [FIRST_VERSION, SESSIONS.replace("`seq`", "`place`"), SESSIONS.replace("`parent_id` text, ", ""),
                                    SESSIONS.replace("TABLE `project`", "TABLE `projects`")])
def test_a_database_of_another_version_is_refused_in_one_sentence(tmp_path, schema):
    book = Database(tmp_path / "opencode.db", schema)
    with pytest.raises(SourceError) as refusal:
        discover(source(book))
    assert str(refusal.value) == (f"source 'code': the OpenCode database {book.path} was written by a version of OpenCode this program "
                                  "cannot read. It reads version 2")


@pytest.mark.parametrize("make, said", [
    (lambda path: path.write_text("Fruits: apple, pear.\n" * 100, encoding="utf-8"), "file is not a database"), (lambda path: path.mkdir(), "")])
def test_a_file_that_is_no_database_is_refused_in_one_sentence(tmp_path, make, said):
    path = tmp_path / "opencode.db"
    make(path)
    with pytest.raises(SourceError) as refusal:
        discover(Source(name="code", adapter="opencode", database=path))
    assert str(refusal.value).startswith(f"source 'code': the OpenCode database {path} could not be read (") and said in str(refusal.value)


def test_an_earlier_version_kept_what_came_back_inside_the_message(tmp_path):
    book = Database(tmp_path / "opencode.db", SESSIONS)
    book.session()
    book.user("ses_pie", "Name a fruit.", 0)
    book.step("ses_pie", 1, content=[thought("Something sweet."), text("Pear")])
    session = only(book)
    assert (session.turns, session.ok) == (1, 1)
    assert [(part.kind, part.text) for part in exchanges(session)[0].steps[0].parts] == [("reasoning", "Something sweet."), ("text", "Pear")]


def test_an_answer_from_before_the_table_of_parts_is_read_beside_the_newer_ones(book):
    """An upgrade of OpenCode adds the table and leaves the answers it finds as they are."""
    book.session()
    book.user("ses_pie", "Name a fruit.", 0)
    book.step("ses_pie", 1, content=[thought("Something sweet."), tool("read", {"path": "fruits.txt"}, "pear")])
    book.step("ses_pie", 2, text("A pear."))
    book.step("ses_pie", 3, text("Or a plum."), content=[text("Or a plum.")])  # an answer kept in both places is told once
    old, new, both = exchanges(only(book))[0].steps
    assert [(part.kind, part.text, part.name, part.output) for part in old.parts] == [
        ("reasoning", "Something sweet.", "", ""), ("tool", "", "read", "pear")]
    assert [part.text for part in new.parts] == ["A pear."] and [part.text for part in both.parts] == ["Or a plum."]
    assert only(book).ok == 3


def test_what_is_being_written_is_read_once_it_is_saved(pie):
    writer = sqlite3.connect(pie.path)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("INSERT INTO session_message VALUES ('msg_new', 'ses_pie', 'user', 900, ?, ?, ?)",
                   (ms(80), ms(80), json.dumps({"text": "One more."})))
    assert only(pie).turns == 2
    writer.commit()
    assert only(pie).turns == 3


def test_a_read_sees_the_database_at_one_moment(pie, monkeypatch):
    families = opencode._families

    def then_somebody_writes(db):
        found = families(db)
        pie.user("ses_pie", "One more.", 80)
        return found

    monkeypatch.setattr(opencode, "_families", then_somebody_writes)
    assert only(pie).turns == 2
    monkeypatch.undo()
    assert only(pie).turns == 3


@pytest.mark.parametrize("broken", ['{"agent": "build", "mod', "[1, 2]", "[" * 100_000])
def test_a_message_that_cannot_be_read_marks_its_session_and_leaves_the_others(pie, tmp_path, broken):
    store = Store(tmp_path / "oiv.sqlite")
    pie.session("ses_tart", "A tart", at=200)
    pie.step("ses_tart", 201)
    pie.message("ses_pie", "assistant", 50, broken)
    marked, fine = sorted(discover(source(pie), store), key=lambda session: session.started)
    assert marked.error == "1 message of this session could not be read" and (marked.ok, fine.ok, fine.error) == (3, 1, None)
    assert [len(exchange.steps) for exchange in exchanges(marked)] == [2, 1]
    pie.message("ses_pie", "user", 51, broken)
    assert "2 messages of this session could not be read" in {session.error for session in discover(source(pie), store)}


def test_a_field_that_holds_another_kind_of_value_reads_as_absent(book):
    book.session()
    book.message("ses_pie", "user", 0, {"text": ["Name a fruit."]})
    book.step("ses_pie", 1, tokens={"input": "many", "output": True, "reasoning": -4, "cache": 5}, cost="0.1", time="noon")
    book.step("ses_pie", 2, {"type": "text", "text": 5}, {"type": "tool", "name": 7, "state": "done"}, tokens=[1], cost=float("inf"), content="Pear")
    book.step("ses_pie", 3, tokens={"input": 10**400, "output": 1e300, "reasoning": float("nan"), "cache": {"read": None}}, cost=10**400,
              time={"created": 10**400})
    book.step("ses_pie", 4, model={"id": "vendor/model-x"}, error=["no words"])
    exchange, = exchanges(only(book))
    first, second, third, fourth = exchange.steps
    assert exchange.text == "" and only(book).cost == fourth.cost and only(book).prompt_tokens == 1000
    assert [(step.input, step.output, step.reasoning, step.cache_read, step.cost, step.seconds) for step in (first, second, third)] == [
        (0, 0, 0, 0, 0.0, None), (0, 0, 0, 0, 0.0, 2.0), (0, 0, 0, 0, 0.0, None)]
    assert [(part.kind, part.name, part.status, part.input, part.output) for part in second.parts] == [("tool", "", "", "", "")]
    assert (fourth.model, fourth.router, fourth.error, only(book).failed) == ("", "openrouter", "error", 1)


def test_half_of_a_two_part_character_does_not_stop_the_reader(book, tmp_path):
    book.session("ses_pie", "A pie")
    book.message("ses_pie", "user", 0, '{"text": "Cut short \\ud83c"}')
    book.step("ses_pie", 1, tool("read", {"path": "a"}, "b"))
    book.db.execute("""UPDATE session_part SET data = replace(data, '"path": "a"', '"path": "\\ud83c"')""")
    book.db.commit()
    session, = discover(source(book), Store(tmp_path / "oiv.sqlite"))
    exchange, = exchanges(session)
    assert repr(exchange).encode("utf-8") and exchange.text.startswith("Cut short ")


def test_text_that_is_not_text_does_not_stop_the_reader(book):
    book.session()
    book.db.execute("UPDATE session_v2 SET title = CAST(x'50696520ff' AS TEXT)")
    book.step("ses_pie", 1)
    assert only(book).title == "Pie \ufffd"


# the cache ---------------------------------------------------------------------------------
@pytest.fixture
def reads(monkeypatch):
    """The sessions that were read from the database and not taken from the cache."""
    seen, real = [], opencode._exchanges

    def read(db, family, parts):
        seen.append(family[0]["id"])
        return real(db, family, parts)

    monkeypatch.setattr(opencode, "_exchanges", read)
    return seen


def test_a_session_is_read_again_only_when_it_changed(pie, tmp_path, reads):
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    pie.session("ses_tart", "A tart", at=200)
    pie.step("ses_tart", 201)
    pie.session("ses_local", "A local model", at=300)
    pie.step("ses_local", 301, router="workshop")
    first = discover(source(pie), store)
    assert sorted(reads) == ["ses_local", "ses_pie", "ses_tart"]
    reads.clear()
    assert discover(source(pie), store) == first and reads == []  # the one that is not listed is remembered too
    pie.user("ses_pie", "And a tart?", 80)
    pie.step("ses_pie", 81)
    again = {session.key: session for session in discover(source(pie), store)}
    assert reads == ["ses_pie"] and (again["ses_pie"].turns, again["ses_pie"].ok) == (3, 4)


def test_every_change_that_matters_is_noticed(pie, tmp_path, reads):
    """The session's own row stays as it is when a call is paid for later or a session it started goes on."""
    store = Store(tmp_path / "oiv.sqlite")
    running = pie.running("ses_pie", 60)
    pie.session("ses_child", "Look for tools", at=61, parent="ses_pie")
    pie.step("ses_child", 62)
    assert discover(source(pie), store)[0].ok == 4
    done = json.dumps({"model": {"id": "vendor/model-x", "providerID": "openrouter"}, "finish": "stop", "cost": 0.5, "tokens": {"input": 9}})
    pie.db.execute("UPDATE session_message SET data = ?, time_updated = ? WHERE id = ?", (done, ms(70), running))
    pie.db.commit()
    paid, = discover(source(pie), store)
    assert paid.ok == 5 and paid.cost > 0.5
    pie.message("ses_child", "compaction", 75, {"status": "completed", "summary": "Tools.", "tokens": {"input": 3, "output": 1}, "cost": 0.25})
    assert discover(source(pie), store)[0].ok == 6
    pie.db.execute("UPDATE session_v2 SET title = 'A better title' WHERE id = 'ses_pie'")
    pie.db.commit()
    assert discover(source(pie), store)[0].title == "A better title"
    assert len(reads) == 4 and discover(source(pie, via="hub"), store)[0].via == "hub"


def test_a_summary_read_in_the_middle_of_a_step_is_not_kept_for_good(book, tmp_path, monkeypatch):
    """OpenCode notes the end of an answer and the end of its step one after the other, and the time of a change in whole
    milliseconds. So both can bear the same time, and a session can be read between the two."""
    monkeypatch.setattr(opencode.time, "time", lambda: START + 12)
    store = Store(tmp_path / "oiv.sqlite")
    book.session()
    message = book.step("ses_pie", 10, finish=None, cost=None, tokens=None, time={"created": ms(10), "streamed": ms(12)})
    assert discover(source(book), store)[0].cost == 0
    book.db.execute("UPDATE session_message SET data = json_set(data, '$.time.completed', ?, '$.finish', 'stop', '$.cost', 0.5, "
                    "'$.tokens', json('{\"input\": 9}')) WHERE id = ?", (ms(12), message))
    book.db.commit()
    session, = discover(source(book), store)
    step, = exchanges(session)[0].steps
    assert (session.ok, session.cost, session.prompt_tokens) == (1, step.cost, step.input) == (1, 0.5, 9)


def test_a_summary_is_kept_once_its_session_was_left_alone(pie, tmp_path, reads, monkeypatch):
    clock = [START + 41 + opencode.SETTLED]
    monkeypatch.setattr(opencode.time, "time", lambda: clock[0])
    store = Store(tmp_path / "oiv.sqlite")
    first = discover(source(pie), store)
    assert discover(source(pie), store) == first and reads == ["ses_pie", "ses_pie"]
    clock[0] += 1
    assert discover(source(pie), store) == discover(source(pie), store) == first and reads == ["ses_pie"] * 3


def test_a_session_from_a_clock_that_was_ahead_is_read_each_time(book, tmp_path, reads):
    """Its next change could bear any time, so nothing would show that its summary is out of date."""
    store = Store(tmp_path / "oiv.sqlite")
    book.session()
    book.step("ses_pie", 4e9)
    assert discover(source(book), store) == discover(source(book), store) and reads == ["ses_pie", "ses_pie"]


def test_a_summary_in_the_cache_holds_nothing_that_was_said(pie, tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    session, = discover(source(pie), store)
    kept = (tmp_path / "oiv.sqlite").read_bytes().decode("utf-8", "replace")
    assert "Fruit for a pie" in kept and session.claimed_model in kept
    assert not any(words in kept for words in ("Which fruit", "They bake", "fruits.txt", "apple", "A peeler"))


def test_a_deleted_session_takes_its_cached_rows_with_it(pie, tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    pie.session("ses_tart", "A tart", at=200)
    pie.step("ses_tart", 201)
    ids = {session.key: session.id for session in discover(source(pie), store)}
    for kind in ("replay", "verified"):
        for id in (*ids.values(), "another"):
            store.put(kind, id, "f", {"kept": True})
    pie.db.execute("DELETE FROM session_message WHERE session_id = 'ses_pie'")
    pie.db.execute("DELETE FROM session_v2 WHERE id = 'ses_pie'")
    pie.db.commit()
    assert [session.key for session in discover(source(pie), store)] == ["ses_tart"]
    assert store.keys("replay") == store.keys("verified") == sorted([ids["ses_tart"], "another"])
    assert len(store.keys(opencode.KIND)) == 1


def test_two_sources_and_a_database_that_is_away_keep_their_cached_rows(pie, tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    here, there = discover(source(pie), store)[0], discover(source(pie, name="copy"), store)[0]
    assert here.id != there.id and len(store.keys(opencode.KIND)) == 2
    assert discover(source(pie, database=tmp_path / "away.db"), store) == []
    discover(source(pie), store)
    assert len(store.keys(opencode.KIND)) == 2
