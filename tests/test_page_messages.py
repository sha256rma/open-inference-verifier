"""An opened message of an OpenCode session. It stays inside its column whatever a model wrote, and it reads the way a person
would write it down."""
import html
import json
import re
from pathlib import Path

import pytest

from conftest import DECOY_SECRETS, PLAIN_SECRETS
from studio_kit import page, start, words
from test_look import rules
from test_opencode import Database, ms, text, thought, tool

SHEET = (Path(__file__).resolve().parent.parent / "src" / "oiv" / "studio" / "static" / "sessions.css").read_text(encoding="utf-8")
# The part of the stylesheet that draws an opened message, as what each rule selects and what it sets.
DRAWN = rules(SHEET[SHEET.index("/* what was said to a model and what it did */"):SHEET.index("/* The verification.")])
COMMAND = "python3 - <<'EOF'\nimport json\nprint(json.dumps({'pies': 2}))\nEOF"  # as a model sends it to a shell, with its line breaks
MARKUP = "<b>bold</b><script>alert(1)</script>"


@pytest.fixture
def session(tmp_path):
    """A made-up OpenCode session with one message. A test adds what the model did, then reads the message as the page shows it."""
    root = tmp_path / "world"
    root.mkdir()
    (root / "config.toml").write_text(f'[studio]\ncache = "{root}/cache"\ndata = "{root}/data"\n\n[[source]]\nname = "code"\n'
                                      f'adapter = "opencode"\ndatabase = "{root}/code.db"\n', encoding="utf-8")
    database = Database(root / "code.db")
    made = database.session()
    database.user(made, "Bake a pie.", 10)

    def read() -> str:
        client = start(root)
        (found,) = client.app.state.studio.workspace.sessions
        return page(client, f"/sessions/{found.id}/messages/0")

    return database, made, read


def call(name, given, back="", status="completed", noted=None):
    """One call of a tool as OpenCode stores it. `back` is what the tool gave back, or why it failed."""
    made = tool(name, given, back, status)
    if noted is not None:
        made["state"]["metadata"] = noted
    return made


def shown(session, *parts, **step) -> str:
    """The opened message after one call of the model that held these parts."""
    database, made, read = session
    database.step(made, 11, *parts, **step)
    return read()


def read_message(session, place: int) -> str:
    """Another message of the session, as the page shows it."""
    root = session[0].path.parent
    client = start(root)
    (found,) = client.app.state.studio.workspace.sessions
    return page(client, f"/sessions/{found.id}/messages/{place}")


def lines(body: str) -> list[str]:
    """What each thing the model did says on its line, before anybody opens it."""
    return [words(found) for found in re.findall(r'<(?:summary|p class="did")>(.*?)</(?:summary|p)>', body, re.S)]


def blocks(body: str, name: str) -> list[str]:
    """The texts of one kind of block under the lines, as a reader gets them."""
    return [html.unescape(found) for found in re.findall(rf'<pre class="{name}">(.*?)</pre>', body, re.S)]


def changed(body: str) -> list[tuple[str, str]]:
    """The lines of an edit, each with its sign."""
    found = re.findall(r'<span class="diff-sign">(.)</span><span class="diff-text">(.*?)</span>', body, re.S)
    return [(sign, html.unescape(line)) for sign, line in found]


def sets(selects: str) -> str:
    """Everything the stylesheet sets for one thing in an opened message."""
    return " ".join(found for names, found in DRAWN if selects in [name.strip() for name in names.split(",")])


# the column --------------------------------------------------------------------------------
def test_every_grid_in_an_opened_message_has_one_column_that_can_shrink():
    """A grid without this rule grows as wide as its longest line that may not wrap, and the message leaves its pane."""
    grids = [(names.strip(), found) for names, found in DRAWN if "display: grid" in found]
    assert ".message" in [names for names, _ in grids]
    for names, found in grids:
        assert re.search(r"grid-template-columns: (?:fit-content\(\d+%\) )?minmax\(0, 1fr\);", found), names


def test_words_break_anywhere_and_code_scrolls_inside_its_own_block():
    assert "overflow-wrap: anywhere" in sets(".message"), "a word of 5,000 letters has to break"
    kept = [(names.strip(), found) for names, found in DRAWN if "white-space: pre;" in found]
    assert kept, "code keeps its lines"
    for names, _ in kept:
        for one in names.split(","):
            assert "overflow: auto" in sets(one.strip()) and "max-width: 100%" in sets(one.strip()), one


def test_a_line_that_may_not_wrap_is_cut_off_at_the_edge_or_holds_a_few_words_of_the_studio():
    kept = [(names.strip(), found) for names, found in DRAWN if "white-space: nowrap" in found]
    assert kept
    for names, found in kept:
        cut = all(rule in found for rule in ("min-width: 0", "overflow: hidden", "text-overflow: ellipsis"))
        assert cut or "flex: none" in found, names


# a line for each tool ----------------------------------------------------------------------
def test_a_command_shows_its_first_line_and_opens_to_all_of_it_and_what_it_printed(session):
    body = shown(session, call("shell", {"command": COMMAND, "timeout": 120000}, '{"pies": 2}', noted={"exit": 0, "truncated": False}))
    assert lines(body) == ["Ran a command python3 - <<'EOF'"]
    assert blocks(body, "did-code") == [COMMAND] and blocks(body, "did-back") == ['{"pies": 2}']
    assert '{"command"' not in html.unescape(body) and "\\n" not in body, "no input shows the way it was stored"
    assert "<details" in body and "<script" not in body, "a line opens without any script"


@pytest.mark.parametrize("noted, said", [({"exit": 1}, "Ran a command make pie Exit 1"), ({"exit": 0}, "Ran a command make pie"),
                                         ({"exit": None}, "Ran a command make pie"), ({}, "Ran a command make pie")])
def test_a_command_that_ended_badly_says_its_exit_code(session, noted, said):
    assert lines(shown(session, call("shell", {"command": "make pie"}, "no flour", noted=noted))) == [said]


@pytest.mark.parametrize("cut", [True, False])
def test_output_that_opencode_cut_short_says_so(session, cut):
    body = shown(session, call("shell", {"command": "make pie"}, "flour\nsugar", noted={"exit": 0, "truncated": cut}))
    assert ("OpenCode cut this output short." in words(body)) is cut


def test_the_colors_of_a_terminal_never_reach_the_page(session):
    printed = "\x1b[1;31mburnt\x1b[0m crust\x1b]0;oven\x07\r\nwarm \x1b[2Kpie\x1b"
    body = shown(session, call("shell", {"command": "ls"}, printed))
    assert blocks(body, "did-back") == ["burnt crust\nwarm pie"] and "\x1b" not in body and "\x07" not in body


def test_code_that_ran_shows_the_code_and_what_came_back(session):
    code = "const pies = await bake(2)\nreturn pies.length"
    body = shown(session, call("execute", {"code": code}, "2", noted={"toolCalls": [{"name": "bake"}]}))
    assert lines(body) == ["Ran code"] and blocks(body, "did-code") == [code] and blocks(body, "did-back") == ["2"]


@pytest.mark.parametrize("more, said", [({}, "Read ~/notes/pie.txt"), ({"offset": 1}, "Read ~/notes/pie.txt"),
                                        ({"offset": 40, "limit": 20}, "Read ~/notes/pie.txt from line 40")])
def test_a_file_that_was_read_is_named_the_short_way_with_the_line_it_started_at(session, more, said):
    body = shown(session, call("read", {"path": str(Path.home() / "notes" / "pie.txt"), **more}, "flour\nsugar"))
    assert lines(body) == [said] and blocks(body, "did-back") == ["flour\nsugar"] and str(Path.home()) not in body


def test_a_path_keeps_its_end_in_sight_and_shows_whole_once_its_line_is_opened(session):
    path = "/home/cook/" + "deep/" * 80 + "pie.txt"
    body = shown(session, call("read", {"path": path}, "flour"), call("shell", {"command": "ls " + path}, "pie.txt"))
    assert lines(body) == [f"Read {path}", "Ran a command " + f"ls {path}"[:149] + "\u2026"]
    assert '<code class="did-what" data-whole data-tail>' in body and body.count("data-whole") == 1, "the command stands whole under its line"
    assert "direction: rtl" in sets(".did-what[data-tail]"), "a line too short for a path cuts its start and keeps the name of the file"
    assert "white-space: normal" in sets(".did[open] > summary .did-what[data-whole]")


def test_a_path_or_an_address_past_all_reason_is_cut(session):
    path, address = "/home/cook/" + "deep/" * 400 + "pie.txt", "https://example.org/" + "pie/" * 400
    read, fetched = lines(shown(session, call("read", {"path": path}, "flour"), call("webfetch", {"url": address}, "pie")))
    assert read == "Read \u2026" + path[-999:] and fetched == "Fetched " + address[:999] + "\u2026"


def test_a_file_that_was_written_shows_what_went_into_it(session):
    body = shown(session, call("write", {"path": "/home/cook/pie.txt", "content": "flour\n  sugar\n"}, "Wrote file successfully."))
    assert lines(body) == ["Wrote /home/cook/pie.txt"] and blocks(body, "did-code") == ["flour\n  sugar\n"]
    assert "Wrote file successfully." not in words(body), "the line says it already"


def test_an_edit_marks_the_lines_that_went_out_and_the_lines_that_came_in(session):
    given = {"path": "/home/cook/pie.txt", "oldString": "flour\nsugar\nsalt", "newString": "flour\nhoney\nsalt\nbutter"}
    body = shown(session, call("edit", given, "Edit applied."))
    assert lines(body) == ["Edited /home/cook/pie.txt"]
    assert changed(body) == [(" ", "flour"), ("\u2212", "sugar"), ("+", "honey"), (" ", "salt"), ("+", "butter")]
    assert "Edit applied." not in words(body)


def test_a_page_that_was_fetched_is_named_by_its_address_and_no_link_leads_there(session):
    body = shown(session, call("webfetch", {"url": "https://example.org/pie", "format": "markdown"}, "# Pie\n\nBake it."))
    assert lines(body) == ["Fetched https://example.org/pie"] and blocks(body, "did-back") == ["# Pie\n\nBake it."]
    assert "<a " not in body and "href" not in body


def test_a_question_to_the_reader_shows_each_question_with_the_answer_it_got(session):
    asked = {"questions": [{"question": "Which fruit?", "header": "Fruit", "multiple": True,
                            "options": [{"label": "Apple", "description": "Sour"}, {"label": "Pear", "description": "Sweet"}]},
                           {"question": "How many pies?", "header": "Count", "multiple": False, "options": [{"label": "One", "description": ""}]},
                           {"question": "Which oven?", "header": "Oven", "multiple": False, "options": []}]}
    body = shown(session, call("question", asked, "The reader answered.", noted={"answers": [["Apple", "Pear"], ["One"]]}))
    assert lines(body) == ["Asked you 3 questions"]
    assert "Which fruit? Apple, Pear How many pies? One Which oven? No answer" in words(body) and "The reader answered." not in words(body)


def test_one_question_is_called_a_question(session):
    assert lines(shown(session, call("question", {"questions": [{"question": "Which fruit?"}]}, noted={"answers": [["Apple"]]}))) == ["Asked you a question"]


@pytest.mark.parametrize("name, given, noted, said", [
    ("grep", {"pattern": "sug[a]r", "path": "notes"}, {"matches": 12, "truncated": False}, "Searched for sug[a]r 12 matches"),
    ("grep", {"pattern": "sugar"}, {"matches": 1}, "Searched for sugar 1 match"),
    ("glob", {"pattern": "**/*.txt"}, {"count": 3}, "Looked for files **/*.txt 3 files"),
    ("glob", {"pattern": "**/*.txt"}, {}, "Looked for files **/*.txt"),
])
def test_a_search_says_what_it_looked_for_and_how_much_it_found(session, name, given, noted, said):
    body = shown(session, call(name, given, "notes/pie.txt", noted=noted))
    assert lines(body) == [said] and blocks(body, "did-back") == ["notes/pie.txt"]


def test_a_to_do_list_says_how_much_of_it_is_done(session):
    todos = [{"content": "Peel the apples", "status": "completed"}, {"content": "Make the dough", "status": "in_progress"},
             {"content": "Heat the oven", "status": "pending"}, {"content": "Buy pears", "status": "cancelled"}]
    body = shown(session, call("todowrite", {"todos": todos}, "Todos updated: 1/4 completed", noted={"todos": todos}))
    assert lines(body) == ["Updated the to-do list 1 of 4 done"]
    assert "Done Peel the apples In progress Make the dough Open Heat the oven Dropped Buy pears" in words(body)
    assert "Todos updated" not in words(body)


def test_a_to_do_list_without_a_to_do_was_cleared(session):
    assert lines(shown(session, call("todowrite", {"todos": []}, "Todos cleared"))) == ["Cleared the to-do list"]


def test_any_other_tool_shows_its_name_and_each_input_on_a_row_of_its_own(session):
    given = {"query": "sour apples", "limit": 5, "fresh": True, "notes": "one\ntwo", "where": {"shop": "Alder", "aisles": [3, 4]}}
    body = shown(session, call("hub_search", given, "Two shops sell them."))
    said = words(body)
    assert lines(body) == ["Used hub_search sour apples"]
    assert "query sour apples" in said and "limit 5" in said and "fresh yes" in said
    assert blocks(body, "did-code") == ["one\ntwo", json.dumps(given["where"], indent=2)] and blocks(body, "did-back") == ["Two shops sell them."]
    assert '{"query"' not in html.unescape(body), "a flat input never shows as JSON"


def test_a_call_that_failed_says_so_and_opens_to_the_reason(session):
    body = shown(session, call("read", {"path": "/home/cook/gone.txt"}, "No such file.", "error"))
    assert lines(body) == ["Read /home/cook/gone.txt Failed"] and '<p class="trouble">No such file.</p>' in body


def test_a_call_that_still_runs_says_so(session):
    database, made, read = session
    database.running(made, 11, call("shell", {"command": "sleep 60"}, status="running"))
    assert lines(read()) == ["Ran a command sleep 60 Running"]


@pytest.mark.parametrize("name, given, noted, said", [
    ("shell", {}, None, "Ran a command"),
    ("shell", {"command": ["ls", "-l"]}, {"exit": "one", "truncated": "yes"}, "Ran a command"),
    ("shell", {"command": "ls"}, {"exit": 10 ** 40}, "Ran a command ls"),
    ("shell", {"command": "ls"}, {"exit": True}, "Ran a command ls"),
    ("bash", {"command": "ls", "description": "Lists the files"}, None, "Ran a command ls"),
    ("execute", {"code": 7}, None, "Ran code"),
    ("read", {"path": 7, "offset": "40"}, None, "Read a file"),
    ("read", {"filePath": "/home/cook/pie.txt", "offset": True}, None, "Read /home/cook/pie.txt"),
    ("write", {"content": None}, None, "Wrote a file"),
    ("write", {"path": "/home/cook/pie.txt"}, None, "Wrote /home/cook/pie.txt"),
    ("edit", {"path": "/home/cook/pie.txt", "oldString": None, "newString": 7}, None, "Edited /home/cook/pie.txt"),
    ("edit", {"oldString": "a", "newString": "b"}, None, "Edited a file"),
    ("webfetch", {"url": {"to": "nowhere"}}, None, "Fetched a page"),
    ("question", {"questions": "Which fruit?"}, {"answers": "Apple"}, "Asked you a question"),
    ("question", {"questions": [7, {"question": 7}, {"question": "Which fruit?"}]}, {"answers": [7, [7], 7]}, "Asked you a question"),
    ("grep", {"pattern": 7}, {"matches": "many"}, "Searched"),
    ("glob", {}, {"count": [3]}, "Looked for files"),
    ("todowrite", {"todos": 7}, None, "Updated the to-do list"),
    ("todowrite", {"todos": [7, {"content": 7, "status": 7}, {"content": "Peel", "status": ["done"]}]}, None, "Updated the to-do list 0 of 1 done"),
    ("", {"query": 7}, None, "Used a tool"),
    ("hub_search", ["sour", "apples"], None, "Used hub_search"),
    ("hub_search", '{"query": "sour app', None, "Used hub_search"),
    ("hub_search", None, None, "Used hub_search"),
    ("hub_search", {"query": "sour"}, ["found", 3], "Used hub_search sour"),
])
def test_inputs_that_are_missing_or_of_another_kind_stop_no_line(session, name, given, noted, said):
    assert lines(shown(session, call(name, given, "done", noted=noted))) == [said]


def test_an_input_of_another_kind_still_shows_once_its_line_is_opened(session):
    body = shown(session, call("shell", {"command": ["ls", "-l"], "timeout": 5}), call("hub_search", ["sour", "apples"]),
                 call("hub_search", '{"query": "sour app', status="streaming"))
    said = words(body)
    assert "command" in said and "timeout 5" in said and '{"query": "sour app' in html.unescape(body)
    assert blocks(body, "did-code") == [json.dumps(["ls", "-l"], indent=2), json.dumps(["sour", "apples"], indent=2), '{"query": "sour app']


def test_a_long_text_is_cut_and_a_line_says_how_much_of_it_shows(session):
    body = shown(session, call("read", {"path": "/home/cook/pie.txt"}, "ab" * 6000 + "the end"))
    assert blocks(body, "did-back") == [("ab" * 6000)[:4000]] and "the end" not in body
    assert "Shows the first 4,000 of 12,007 letters." in words(body)


# thinking, and the flow as a whole ---------------------------------------------------------
def test_thinking_is_folded_under_its_first_words(session):
    long = "They bake for an hour. " * 20
    body = shown(session, thought("**They bake.**\n\nThen they rest."), thought(long))
    assert lines(body) == ["Thinking They bake.", "Thinking " + long[:149] + "\u2026"]
    assert "<p><strong>They bake.</strong></p>" in body and "<p>Then they rest.</p>" in body and long.strip() in body, "all of it stands under the line"
    assert body.count("<details") == 2


@pytest.mark.parametrize("seconds, said", [(8, "Thought for 8 s"), (7.6, "Thought for 8 s"), (125, "Thought for 2 min 5 s"), (0.2, "Thinking"), (-3, "Thinking")])
def test_thinking_says_how_long_it_took_where_its_start_and_its_end_are_noted(session, seconds, said):
    timed = dict(thought("They bake."), time={"created": ms(3), "completed": ms(3 + seconds)})
    assert lines(shown(session, timed)) == [said + " They bake."]


def test_one_quiet_line_at_the_end_adds_up_the_calls(session):
    database, made, read = session
    database.step(made, 11, text("Apples do."))
    database.step(made, 20, text("And pears."), input=200, output=12, reasoning=30, read=100)
    body = read()
    assert re.findall(r'<p class="message-totals">(.*?)</p>', body) == ["2 calls, 1,300 tokens in, 92 out, $0.000316, 4.0 s"]
    assert body.rindex("<p") == body.index('<p class="message-totals">'), "it comes last"
    assert "tokens in" not in body[:body.index("message-totals")], "no call has a line of its own"


def test_a_message_the_model_did_not_answer_yet_has_no_totals(session):
    database, made, read = session
    database.step(made, 11, text("Apples do."))
    database.user(made, "And pears?", 30)
    assert "1 call, 1,000 tokens in, 50 out" in read()
    assert "message-totals" not in read_message(session, 1)


def test_the_flow_keeps_the_order_in_which_things_happened_and_a_failed_call_says_why_at_its_place(session):
    database, made, read = session
    database.step(made, 11, thought("They bake."), call("read", {"path": "fruits.txt"}, "apple"), finish="tool-calls")
    database.step(made, 20, text("Apples do."))
    database.failed(made, 30)
    database.step(made, 40, call("shell", {"command": "ls"}, "pie"), text("All done."))
    body = read()
    said = words(body)
    order = ["Thinking They bake.", "Read fruits.txt", "Apples do.", "The host is busy.", "Ran a command ls", "All done.", "4 calls"]
    assert [said.index(one) for one in order] == sorted(said.index(one) for one in order), said
    assert '<p class="trouble">The host is busy.</p>' in body and 'class="call"' not in body, "the calls stand in one flow, with no box around each"


# text the model wrote ----------------------------------------------------------------------
ANSWER = """## Two fruits

Pears are **ripe** and *sweet*, see `notes/pie.txt`.

1. Peel them.
2. Core them.
   - with a knife

```sh
bake --hot <pie>
```

| Fruit | Price |
|---|---|
| pear | 2 |

> Eat it warm.

---
"""


def test_text_of_the_model_reads_as_markdown(session):
    body = shown(session, text(ANSWER))
    for piece in ('<h4 class="prose-head" data-big>Two fruits</h4>', "<p>Pears are <strong>ripe</strong> and <em>sweet</em>, see <code>notes/pie.txt</code>.</p>",
                  '<ol start="1"><li>Peel them.</li><li>Core them.<ul><li>with a knife</li></ul></li></ol>', '<pre class="did-code">bake --hot &lt;pie&gt;</pre>',
                  '<div class="prose-table"><table><thead><tr><th>Fruit</th><th>Price</th></tr></thead><tbody><tr><td>pear</td><td>2</td></tr></tbody></table></div>',
                  "<blockquote>", "<p>Eat it warm.</p>", "<hr>"):
        assert piece in body, piece
    assert not re.search(r"<h[123]\b", body), "a heading in a message is never larger than the page's own"
    assert "##" not in body and "**" not in body and "```" not in body and "|" not in body


def test_markup_in_text_of_the_model_comes_out_escaped(session):
    body = shown(session, text(f"# {MARKUP}\n\n{MARKUP} and **{MARKUP}**\n\n- {MARKUP}\n\n> {MARKUP}\n\n| {MARKUP} |\n|---|\n| {MARKUP} |\n\n"
                               f"```\n{MARKUP}\n```\n\n[{MARKUP}](https://example.org/{MARKUP})"))
    assert "<b>" not in body and "<script" not in body and html.unescape(body).count(MARKUP) == 10


def test_a_link_shows_its_words_and_its_address_and_leads_nowhere(session):
    body = shown(session, text("See [the docs](https://docs.example/pears), [this](javascript:alert(1)) and ![a pear](https://docs.example/pear.png)."))
    assert "See the docs (https://docs.example/pears), [this](javascript:alert(1)) and a pear (https://docs.example/pear.png)." in words(body)
    assert "<a" not in body and "href" not in body and "<img" not in body and "src=" not in body


def test_text_that_is_no_markdown_shows_as_it_stands(session):
    said = "2 * 3 * 4 is 24, and snake_case_name stays.\n  x**2 + y**2 on a line of its own\n\n#hashtag and a lone ` tick"
    body = html.unescape(shown(session, text(said)))
    assert "<p>2 * 3 * 4 is 24, and snake_case_name stays.\n  x**2 + y**2 on a line of its own</p>" in body and "<p>#hashtag and a lone ` tick</p>" in body


def test_a_table_scrolls_inside_a_frame_of_its_own_and_its_words_stay_whole():
    assert "overflow-x: auto" in sets(".prose-table") and "max-width: 100%" in sets(".prose-table")
    assert "overflow-wrap: normal" in sets(".prose-table table")


# what never reaches the page ---------------------------------------------------------------
def test_secrets_in_what_a_model_did_never_reach_the_page(session):
    nsec, cashu, key = DECOY_SECRETS
    body = shown(
        session,
        call("shell", {"command": f"curl -H 'Authorization: Bearer {key}' https://example.org\necho {nsec}"}, f"paid with {cashu}", noted={"note": nsec}),
        call("read", {"path": f"/home/cook/{nsec}/wallet.txt"}, f"token {cashu}"),
        call("write", {"path": "/home/cook/keys.env", "content": f"KEY={key}\nPASSWORD={PLAIN_SECRETS[0]}\n"}, "Wrote file successfully."),
        call("edit", {"path": f"/home/cook/{cashu}.env", "oldString": f"KEY={key}", "newString": f"KEY={cashu}"}, "Edit applied."),
        call("webfetch", {"url": f"https://example.org/pay?token={PLAIN_SECRETS[1]}&to={nsec}"}, f"sent {cashu}"),
        call("question", {"questions": [{"question": f"Is {nsec} yours?"}]}, noted={"answers": [[f"No, {key} is"]]}),
        call("hub_pay", {"apiKey": PLAIN_SECRETS[1], "note": f"send {cashu}", "deep": {"password": PLAIN_SECRETS[2], "list": [nsec]}}, f"sent {nsec}"),
        call("hub_pay", {"token": PLAIN_SECRETS[0]}, f"refused {key}", "error"),
        call(f"hub_{nsec}", {cashu: "sour"}, "done"),
        call("hub_pay", f'{{"apiKey": "{PLAIN_SECRETS[1]}", "note": "{nsec}', status="streaming"),
        thought(f"The key is **{key}**, and `{nsec}` signs."), text(f"I paid with {cashu}.\n\n- {key}\n\n| {nsec} |\n|---|\n| {cashu} |\n\n```\n{key}\n```"),
    )
    for secret in (*DECOY_SECRETS, *PLAIN_SECRETS):
        assert secret not in body, secret
    assert len(lines(body)) == 11 and body.count("[redacted]") >= 28


def test_nothing_a_model_wrote_becomes_markup(session):
    body = shown(
        session, text(MARKUP), thought(MARKUP), call("shell", {"command": MARKUP}, MARKUP), call(MARKUP, {MARKUP: MARKUP}, MARKUP, "error"),
        call("write", {"path": MARKUP, "content": MARKUP}), call("edit", {"path": "pie.txt", "oldString": MARKUP, "newString": "plain"}),
        call("question", {"questions": [{"question": MARKUP}]}, noted={"answers": [[MARKUP]]}),
        call("todowrite", {"todos": [{"content": MARKUP, "status": MARKUP}]}), call("grep", {"pattern": MARKUP}, MARKUP),
    )
    assert "<b>" not in body and "<script" not in body and html.unescape(body).count(MARKUP) >= 14
