"""The Sessions page: cards, the coding box, what the model did as samples, and the tray with ten frames."""
import html
import json
import random
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import DECOY_SECRETS, build_audit_world
from oiv import samples
from oiv.samples import Sets
from studio_kit import page, part, start, words
from test_opencode import Database, text, thought, tool

MODEL, OTHER = "vendor/model-x", "vendor/model-y"
PROSE = "The pie needs less water and more time in the oven. " * 20


def ran(command, out, code=0):
    made = tool("shell", {"command": command}, out)
    made["state"]["metadata"] = {"exit": code}
    return made


def bake(book, session="ses_bake", title="Fix the pie", **more):
    """A session that fills every frame, with a step of another model at its end."""
    made = book.session(session, title, at=1, **more)
    book.user(made, "The pie is too wet. Fix it and run the tests.", 2)
    edit = tool("edit", {"path": "/home/cook/pie.py", "oldString": "water = 120", "newString": "water = 60"}, "Done")
    steps = [[thought("I look at the recipe first."), tool("read", {"path": "/home/cook/pie.py"}, f"water = 120\nkey = {DECOY_SECRETS[1]}")], [tool("grep", {"pattern": "water"}, "pie.py:1"), edit],
             [ran("pytest -q", "1 failed", 1)], [tool("read", {"path": "/home/cook/test_pie.py"}, "assert water < 80")], [tool("write", {"path": "/home/cook/oven.py", "content": "def bake():\n    pass\n"}, "Done")],
             [text(PROSE)], [text("# Why\n\n" + PROSE)], [text("It bakes well now.")]]
    for at, parts in enumerate(steps):
        book.step(made, 10 + at * 10, *parts)
    book.step(made, 200, text("I am another model."), model=OTHER)
    return made


@pytest.fixture
def world(tmp_path):
    root = build_audit_world(tmp_path / "world")
    book = Database(root / "code.db")
    bake(book)
    talk = book.session("ses_talk", "Gift ideas", at=5)
    book.user(talk, "What does a baker like?", 6)
    for at in range(12):
        book.step(talk, 7 + at, text(f"A thermometer, number {at}."))
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[source]]\nname = "code"\nadapter = "opencode"\ndatabase = "{root}/code.db"\n')
    client = start(root)
    ids = {one.key: one.id for one in client.app.state.studio.workspace.sessions if one.kind == "opencode"}
    return client, ids, book


def shots(said):
    """The samples of a page, by id: the frames each fits, and what its card says."""
    return {found[1]: (found[2].split(), words(found[0])) for found in re.finditer(r'<li class="shot" data-key="[^"]+" data-id="([^"]+)" data-kind="[^"]+" data-fits="([^"]+)".*?</label></div>', said, re.S)}


def frames(said):
    return re.findall(r'<li class="frame" data-frame="([^"]+)"', said)


# the list ----------------------------------------------------------------------------------------
def test_the_first_page_shows_coding_sessions_and_nothing_else(world):
    client, ids, _ = world
    said = page(client, "/")
    assert "Fix the pie" in words(said) and "Gift ideas" not in words(said) and '<input type="checkbox" name="coding" value="1" form="shows" checked data-sends>' in said
    assert "Open a session" in words(said) and 'class="tray"' not in said


def test_without_the_box_every_session_is_there(world):
    client, *_ = world
    said = page(client, "/?from=&sort=updated")
    assert {"Fix the pie", "Gift ideas"} <= {html.unescape(name) for name in re.findall(r'<span class="card-name">([^<]+)</span>', said)}
    assert 'name="coding" value="1" form="shows" data-sends' in said and len(re.findall(r'class="card"', said)) > 20


def test_the_choice_is_kept_in_a_cookie(world):
    client, *_ = world
    set_by = lambda path: client.get(path).headers.get("set-cookie", "")
    assert set_by("/?from=&sort=name").startswith("oiv-cards=.name.all;") and set_by("/?from=opencode&sort=updated&coding=1").startswith("oiv-cards=opencode.updated.;") and set_by("/") == ""
    assert "Gift ideas" in words(client.get("/", headers={"cookie": "oiv-cards=.updated.all"}).text)
    assert "Gift ideas" not in words(client.get("/", headers={"cookie": "oiv-cards=<b>.x.y.z"}).text)


def test_a_list_without_coding_sessions_says_how_to_see_the_others(tmp_path):
    client = start(build_audit_world(tmp_path / "world"))
    total = len(client.app.state.studio.workspace.sessions)
    assert f"No coding sessions yet. Untick Coding to see all {total}." in words(page(client, "/"))


# one session ---------------------------------------------------------------------------------------
def test_a_session_opens_as_samples_under_their_prompts(world):
    client, ids, _ = world
    said = page(client, f"/sessions/{ids['ses_bake']}")
    held = shots(said)
    assert [fits[0] for fits, _ in held.values()] == ["thinking", "tool", "tool", "code", "after-edit", "after-error", "code", "after-edit", "long", "short"]
    assert "The pie is too wet. Fix it and run the tests." in words(said) and "I am another model." not in said
    assert [name for name in ("Ran a command", "Edited pie.py", "Wrote oven.py", "Searched for water", "Long response", "Short response") if name not in words(said)] == []
    assert DECOY_SECRETS[1] not in said and 'draggable="true"' in said


def test_the_tray_names_ten_frames_and_opens_its_button_later(world):
    client, ids, _ = world
    said = page(client, f"/sessions/{ids['ses_bake']}")
    assert frames(said) == list(samples.FRAMES)
    tray = part(said, "Samples")
    assert '<button class="button main wide large" type="submit" data-go disabled>Authenticate</button>' in tray and 'data-least="10" data-most="40"' in tray
    assert "0 of 10" in words(tray) and "Nothing leaves this computer." in words(tray) and "Why these?" in words(tray)


def test_the_models_of_a_session_are_kept_apart(world):
    client, ids, _ = world
    first, second = (page(client, f"/sessions/{ids['ses_bake']}{query}") for query in ("", "?way=1"))
    assert re.findall(r'<a class="chip" href="([^"]+)"( aria-current="true")?>([^<]+)<span>(\d+)</span>', first) == [
        (f"/sessions/{ids['ses_bake']}", ' aria-current="true"', "model-x ", "10"), (f"/sessions/{ids['ses_bake']}?way=1", "", "model-y ", "1")]
    assert len(shots(second)) == 1 and "I am another model." in second and "This session holds 1 sample. An authentication takes 10." in words(second)
    assert page(client, f"/sessions/{ids['ses_bake']}?way=99") and page(client, f"/sessions/{ids['ses_bake']}?way=x&show=<b>")


def test_a_session_that_is_not_coding_wears_a_warning(world):
    client, ids, _ = world
    talk, code = (words(page(client, f"/sessions/{ids[key]}")) for key in ("ses_talk", "ses_bake"))
    assert "Experimental. OIV knows coding sessions best." in talk and "Experimental" not in code
    assert frames(page(client, f"/sessions/{ids['ses_talk']}")) == ["short" if kind == "short" else "any" for kind in samples.FRAMES] and "No tool calls here" in talk


def test_the_responses_of_a_run_file_stand_under_their_prompt(world):
    client, *_ = world
    made = next(one for one in client.app.state.studio.workspace.sessions if one.kind == "probe-run" and one.ok > 9)
    said = page(client, f"/sessions/{made.id}")
    assert shots(said) and "Experimental" in words(said) and len(re.findall(r'class="turn-number"', said)) > 1


def test_a_long_session_comes_in_pieces(world):
    client, ids, book = world
    for at in range(300):
        book.step("ses_bake", 300 + at, tool("read", {"path": f"/home/cook/{at}.md"}, "x"))
    first = page(client, f"/sessions/{ids['ses_bake']}")
    assert len(shots(first)) == 240 and "70 samples left" in words(first)
    more = re.search(r'href="([^"]+show=\d+)"', first)[1]
    assert len(shots(page(client, html.unescape(more)))) == 310


def test_a_session_without_a_response_says_so(world):
    client, ids, book = world
    made = book.session("ses_dead", "Nothing came", at=3)
    book.user(made, "Hello?", 4)
    book.failed(made, 5)
    found = next(one for one in client.app.state.studio.workspace.sessions if one.key == "ses_dead") if page(client, "/") else None
    said = page(client, f"/sessions/{found.id}")
    assert "Nothing to pick here" in words(said) and "An authentication takes 10." in words(said)


def test_no_such_session(world):
    client, *_ = world
    assert "No session with that address" in words(page(client, "/sessions/none", 404))
    assert client.post("/sessions/none/authenticate").status_code == 404


# one sample -----------------------------------------------------------------------------------------
def test_a_closer_look_shows_the_prompt_the_error_and_what_came_next(world):
    client, ids, _ = world
    held = shots(page(client, f"/sessions/{ids['ses_bake']}"))
    after = next(id for id, (fits, _) in held.items() if fits[0] == "after-error")
    said = words(page(client, f"/sessions/{ids['ses_bake']}/samples/{after}"))
    for one in ("After an error", "Prompt The pie is too wet.", "The error", "pytest -q", "Exit 1", "What came next", "test_pie.py", "Pick this sample"):
        assert one in said, one
    first = next(iter(held))
    assert "I look at the recipe first." in words(page(client, f"/sessions/{ids['ses_bake']}/samples/{first}"))
    assert "This sample is gone." in page(client, f"/sessions/{ids['ses_bake']}/samples/9.9.9-abcdef", 404) and page(client, "/sessions/none/samples/1", 404)


# sending them on ---------------------------------------------------------------------------------------
def test_ten_samples_make_an_authentication_and_open_it(world):
    client, ids, _ = world
    picked = list(shots(page(client, f"/sessions/{ids['ses_bake']}")))
    answer = client.post(f"/sessions/{ids['ses_bake']}/authenticate", data={"sample": picked}, follow_redirects=False)
    (kept,) = Sets(client.app.state.studio.home).all()
    assert answer.status_code == 303 and answer.headers["location"] == f"/authenticate/{kept.id}"
    assert [one["id"] for one in kept.samples] == picked and kept.title == "Fix the pie" and kept.model == MODEL and kept.coding


def test_too_few_samples_come_back_with_a_reason(world):
    client, ids, _ = world
    picked = list(shots(page(client, f"/sessions/{ids['ses_bake']}")))
    answer = client.post(f"/sessions/{ids['ses_bake']}/authenticate", data={"sample": picked[:4]}, follow_redirects=True)
    assert "Pick at least 10 samples." in words(answer.text) and Sets(client.app.state.studio.home).all() == []
    assert "Pick at least 10 samples." not in words(page(client, f"/sessions/{ids['ses_bake']}"))  # it is said once


def test_another_site_cannot_send_samples(world):
    client, ids, _ = world
    picked = list(shots(page(client, f"/sessions/{ids['ses_bake']}")))
    answer = client.post(f"/sessions/{ids['ses_bake']}/authenticate", data={"sample": picked}, headers={"origin": "https://elsewhere.example"})
    assert answer.status_code == 403 and Sets(client.app.state.studio.home).all() == []


# the tray as the script works it -----------------------------------------------------------------------
NODE, HERE = shutil.which("node"), Path(__file__).resolve().parent


def works(*cases):
    """What the tray holds after each step of each case: {frames, samples, most, steps}."""
    if NODE is None:
        pytest.skip("node is not installed")
    done = subprocess.run([NODE, str(HERE / "pick_driver.mjs"), str(HERE.parent / "src/oiv/studio/static/pick.js"), json.dumps(cases)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_script_fills_as_many_frames_as_the_server_would():
    """Samples come one by one in any order, and some go again. The button opens exactly when the server would take them."""
    chance, cases, made = random.Random(7), [], []
    kinds = [("tool",), ("after-edit", "tool"), ("after-error", "tool"), ("code", "tool"), ("after-edit", "code", "tool"), ("long",), ("after-edit", "long"), ("after-error", "short"), ("short",), ("thinking",)]
    for _ in range(60):
        held = {f"s{at}": chance.choice(kinds) for at in range(chance.randint(8, 30))}
        ones = [SimpleNamespace(id=id, fits=fits) for id, fits in held.items()]
        wanted, order = samples.frames(ones), chance.sample(list(held), len(held))
        steps = [["add", id, None] for id in order]
        steps += [["remove", id, None] for id in chance.sample(order, 3)] + [["add", order[0], None]]
        cases.append({"frames": wanted, "samples": held, "most": samples.MOST, "steps": steps})
        made.append((wanted, {one.id: one for one in ones}))
    for case, (wanted, ones), shown in zip(cases, made, works(*cases)):
        for step in shown:
            there = samples.place([ones[id] for id in step["held"]], wanted)
            assert sum(one is not None for one in step["filled"]) == sum(one is not None for one in there), (case, step)
            assert step["ready"] == (None not in there)
            assert sorted([*filter(None, step["filled"]), *step["left"]]) == sorted(step["held"]), "every sample stands in one place"
            assert all(kind == "any" or kind in ones[id].fits for kind, id in zip(wanted, step["filled"]) if id)


def test_a_sample_goes_to_the_frame_it_is_dropped_on():
    held = {"a": ["tool"], "b": ["tool"], "c": ["tool"], "d": ["long"]}
    ((first, second, third, wrong, gone),) = works({"frames": ["tool", "tool", "long"], "samples": held, "most": 3, "steps": [["add", "a", 1], ["add", "b", 1], ["add", "c", 1], ["add", "d", 0], ["remove", "c", None]]})
    assert first["filled"] == [None, "a", None]
    assert second["filled"] == ["b", "a", None], "the frame is taken, and another one fits"
    assert third["filled"] == ["b", "c", None] and third["left"] == ["a"], "no other one fits, so the sample that stood there makes room"
    assert wrong["went"] is False and wrong["held"] == ["a", "b", "c"], "the tray holds the most it can"
    assert gone["filled"] == ["b", "a", None], "one from under the frames takes the free place"
