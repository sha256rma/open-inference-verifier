"""What stays hidden while presenting, seen through the workspace, the views and the studio's pages."""
import html
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from conftest import AUDIT_RULES, build_audit_world, line, write_jsonl
from oiv.naming import Masker
from oiv.pipeline import Workspace
from oiv.studio import views
from oiv.studio.app import create_app

# What a failed prompt may keep as its error: a host in quotes, a bare host, a name in capitals and an address that is not http.
ERROR = "HTTPSConnectionPool(host='node.example', port=443): upstream hub.example said OTHER3 is down; wss://relay.node.example"
ERROR_SHOWN = "HTTPSConnectionPool(host='[hidden]', port=443): upstream [hidden] said [hidden] is down; wss://[hidden]"


@pytest.fixture(scope="module")
def shown(tmp_path_factory):
    """The made-up audit with one more failed prompt, in a studio that is presenting."""
    root = build_audit_world(tmp_path_factory.mktemp("madeupdata"))
    failed = root / "runs" / "audit1" / "fp8_other3.jsonl"
    last = json.loads(failed.read_text(encoding="utf-8").splitlines()[-1])
    with failed.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line("t1-fruit", "", status=502, ts=last["ts"] + 2.0, err=ERROR)) + "\n")
    app = create_app(root / "config.toml", presenting=True, background=False, allowed_hosts=["testserver"])
    return TestClient(app), app.state.studio.workspace, root


def page(client, path):
    response = client.get(path)
    assert response.status_code == 200, path
    return html.unescape(response.text)


def the(workspace, tag, route):
    (session,) = [s for s in workspace.sessions if s.tag == tag and s.route == route]
    return session


@contextmanager
def not_presenting(client):
    studio = client.app.state.studio
    studio.presenting = False
    try:
        yield
    finally:
        studio.presenting = True


# the proxy record ----------------------------------------------------------------------
def test_proxy_columns_that_name_a_host_are_hidden_whole_while_presenting(shown):
    client, workspace, _ = shown
    prompt = f"/sessions/{the(workspace, 'audit1', 'wl_node_same0').id}/turns/0"
    named = ("wl:node-a:alpha", "hub:Alpha", "node-a")
    for path in (prompt, prompt + "?part=1"):
        text = page(client, path)
        assert "attempt_started" in text, path  # the proxy record is on the page
        for name in named:
            assert name not in text, (path, name)
    with not_presenting(client):
        text = page(client, prompt)
    for name in named:
        assert name in text, name


ROW = {"attempt_id": "att-1", "base_url": "https://node-b.example", "model_path": "wl:node-b:beta", "provider": "hub:Beta",
       "final_base_url": "node-b.example:8080", "http_status": 502, "error_message": "node-a.example said no",
       "token": "plain-token", "ended_at": None}


def test_a_proxy_row_hides_its_host_columns_and_still_masks_by_name():
    workspace = SimpleNamespace(titles={}, masker=lambda: Masker(["Alpha via Hub"], {"s": ["node-a.example"]}))
    assert views._table(ROW, views.Namer(workspace, presenting=True)) == [
        ("attempt_id", "att-1"), ("base_url", "[hidden]"), ("model_path", "[hidden]"), ("provider", "[hidden]"),
        ("final_base_url", "[hidden]"), ("http_status", "502"), ("error_message", "[hidden] said no"), ("token", "[redacted]")]
    assert views._table(ROW, views.Namer(workspace, presenting=False)) == [
        ("attempt_id", "att-1"), ("base_url", "https://node-b.example"), ("model_path", "wl:node-b:beta"), ("provider", "hub:Beta"),
        ("final_base_url", "node-b.example:8080"), ("http_status", "502"), ("error_message", "node-a.example said no"),
        ("token", "[redacted]")]
    assert views._table(None, views.Namer(workspace, presenting=True)) == []


# a failed prompt's error ---------------------------------------------------------------
def test_the_error_of_a_failed_prompt_names_no_host_while_presenting(shown):
    client, workspace, _ = shown
    session = the(workspace, "audit1", "fp8_other3")
    last = session.turns - 1
    prompt = f"/sessions/{session.id}/turns/{last}"
    for path in (f"/sessions/{session.id}?page={last // views.PER_PAGE + 1}", prompt, prompt + "?part=1"):
        text = page(client, path)
        assert "HTTPSConnectionPool" in text, path  # the error is on the page
        for name in ("node.example", "hub.example", "OTHER3", "relay"):
            assert name not in text, (path, name)
    assert ERROR_SHOWN in page(client, prompt)
    with not_presenting(client):
        assert ERROR in page(client, prompt)


def test_a_route_shows_its_node_and_upstream_without_host_or_path_while_presenting(shown):
    """A path such as /api/v1 belongs to one service as surely as its host name does."""
    client, workspace, _ = shown
    session = the(workspace, "audit1", "fp8_other3")
    text = page(client, f"/sessions/{session.id}")
    assert "<dt>Upstream</dt><dd>https://[hidden]</dd>" in client.get(f"/sessions/{session.id}").text and "/api/v1" not in text
    with not_presenting(client):
        assert "https://hub.example/api/v1" in page(client, f"/sessions/{session.id}")


def test_the_workspace_tells_its_masker_the_bare_hosts_of_a_routes_addresses(shown):
    _, workspace, _ = shown
    assert workspace.masker().scrub("host='node.example', then hub.example:443 and NODE.EXAMPLE") == (
        "host='[hidden]', then [hidden]:443 and [hidden]")


# the file row --------------------------------------------------------------------------
def file_row(workspace, session, presenting):
    view = views.session_view(workspace, workspace.outcomes[session.id], [], 1, views.Namer(workspace, presenting))
    return dict(view["route"])["File"]


def test_the_file_row_shows_only_what_lies_below_the_runs_folder_while_presenting(shown):
    client, workspace, root = shown
    nested, flat = the(workspace, "audit1", "fp8_other3"), the(workspace, None, "gamma")
    assert file_row(workspace, nested, True) == "audit1/[hidden].jsonl"
    assert file_row(workspace, flat, True) == "[hidden].jsonl"
    assert file_row(workspace, nested, False) == str(nested.path) == str(root / "runs" / "audit1" / "fp8_other3.jsonl")
    text = page(client, f"/sessions/{nested.id}")
    assert "audit1/[hidden].jsonl" in text
    for part in (str(root), root.name, root.parent.name):
        assert part not in text, part
    with not_presenting(client):
        assert str(nested.path) in page(client, f"/sessions/{nested.id}")


def test_a_file_that_is_not_below_its_sources_runs_folder_shows_only_its_name_while_presenting():
    sources = [SimpleNamespace(name="past", runs=Path("/made/up/runs"))]
    workspace = SimpleNamespace(titles={}, config=SimpleNamespace(sources=sources), masker=lambda: Masker([], {"s": ["node-a"]}))
    below = SimpleNamespace(source="past", path=Path("/made/up/runs/audit1/wl_node-a_alpha.jsonl"))
    outside = SimpleNamespace(source="past", path=Path("/made/elsewhere/kept/wl_node-a_alpha.jsonl"))
    unlisted = SimpleNamespace(source="gone", path=Path("/made/up/runs/audit1/wl_node-a_alpha.jsonl"))
    namer = views.Namer(workspace, presenting=True)
    assert namer.file(below) == "audit1/wl_[hidden]_alpha.jsonl"
    assert namer.file(outside) == namer.file(unlisted) == "wl_[hidden]_alpha.jsonl"
    assert views.Namer(workspace, presenting=False).file(below) == "/made/up/runs/audit1/wl_node-a_alpha.jsonl"


# letters -------------------------------------------------------------------------------
def test_the_workspace_builds_its_masker_once(shown):
    _, workspace, _ = shown
    assert workspace.masker() is workspace.masker()


def test_a_host_keeps_its_letter_when_everything_is_read_again(shown):
    _, workspace, root = shown
    names = sorted({title for title, _ in workspace.titles.values()})
    before = {name: workspace.masker().label(name) for name in names}
    assert sorted(before.values()) == [f"Host {letter}" for letter in "ABCDEFGHIJ"]
    again = Workspace.open(root / "config.toml")
    assert {name: again.masker().label(name) for name in names} == before
    assert again.store.get("letters", "hosts", "1") == workspace.masker().letters


def test_a_new_host_takes_the_next_free_letter_and_the_others_keep_theirs(tmp_path):
    root = build_audit_world(tmp_path / "w")
    first = Workspace.open(root / "config.toml")
    names = sorted({title for title, _ in first.titles.values()})
    before = {name: first.masker().label(name) for name in names}
    write_jsonl(root / "runs" / "audit3" / "wl_node_aardvark.jsonl", [line("t1-fruit", "Pear", provider="hub:Aardvark")])
    second = Workspace.open(root / "config.toml")
    assert sorted({title for title, _ in second.titles.values()}) == ["Aardvark via Hub", *names]
    assert {name: second.masker().label(name) for name in names} == before
    assert second.masker().label("Aardvark via Hub") == "Host K"


def test_the_letters_on_the_home_page_are_the_ones_the_store_keeps(shown):
    client, workspace, _ = shown
    home = page(client, "/")
    kept = workspace.store.get("letters", "hosts", "1")
    assert sorted(kept.values()) == list(range(10)) and set(kept) == {title for title, _ in workspace.titles.values()}
    for name, number in kept.items():
        assert f"Host {'ABCDEFGHIJ'[number]}" in home and name not in home, name


# text that nests deeply ----------------------------------------------------------------
def test_a_session_that_holds_deeply_nested_text_opens_on_every_page(world, tmp_path):
    lines = [json.dumps(line("t1-fruit", "[" * 100_000 + '"', ts=1000.0, id="deep-1")),
             json.dumps(line("t3-rivers", "", status=502, ts=1001.0, err='{"a":' * 50_000))]
    # A field nested deeper than a writer of JSON will go, so its line is put together by hand.
    held = json.dumps(line("t1-tool", "Rake", ts=1002.0, id="deep-3"))
    lines.append(held[:-1] + ', "req": ' + "[" * 5_000 + '"plain-deep"' + "]" * 5_000 + "}")
    (world / "runs" / "audit1" / "deep.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text(f'[studio]\ncache = "{tmp_path}/cache"\n\n[[source]]\nname = "past"\nruns = "{world}/runs"\n'
                      f'questions = "{world}/questions.json"\nroutes = "{world}/routes.json"\n', encoding="utf-8")
    app = create_app(config, background=False, allowed_hosts=["testserver"])
    client, session = TestClient(app), the(app.state.studio.workspace, "audit1", "deep")
    assert session.turns == 3
    for presenting in (False, True):
        app.state.studio.presenting = presenting
        home, listed, *prompts = [client.get(path) for path in (
            "/", f"/sessions/{session.id}", *(f"/sessions/{session.id}/turns/{index}" for index in range(3)))]
        assert [answer.status_code for answer in (home, listed, *prompts)] == [200] * 5
        # These pages are read as they were sent, since turning 100,000 escaped quotes back takes seconds.
        assert "[" * 1_000 in prompts[0].text and prompts[1].text.count("{") >= 50_000
        assert "plain-deep" not in prompts[2].text and "[redacted]" in prompts[2].text


# the folders of this machine ------------------------------------------------------------
# The folders above a file name the machine and the person who uses it, so a page shown to others names files without them.
def small(world, rules=AUDIT_RULES):
    """A config for the small world, with a rules file and no reference. The world is moved
    into a folder with a space in its name first, since a path is easy to cut short there."""
    world = world.rename(world.parent / "my data")
    (world / "rules.toml").write_text(rules, encoding="utf-8")
    config = world / "config.toml"
    config.write_text(f'[studio]\nrules = "{world}/rules.toml"\ncache = "{world}/cache"\n\n'
                      f'[[source]]\nname = "past"\nruns = "{world}/runs"\n', encoding="utf-8")
    return config


def presenting(config):
    return TestClient(create_app(config, presenting=True, background=False, allowed_hosts=["testserver"]))


REFUSED_RULES = '[[rule]]\nname = "x"\nmechanism = "nope"\n'


def test_the_rules_page_names_its_file_without_the_folders_above_it_while_presenting(shown):
    client, _, root = shown
    text = page(client, "/rules")
    assert "<code>rules.toml</code>" in client.get("/rules").text and str(root) not in text
    with not_presenting(client):
        assert str(root / "rules.toml") in page(client, "/rules")


def test_no_page_names_the_folder_the_data_lies_in_while_presenting(shown):
    client, workspace, root = shown
    some = workspace.sessions[0].id
    for path in ["/", "/rules", f"/sessions/{some}/turns/0", f"/sessions/{some}/turns/0?part=1"] + [f"/sessions/{s.id}" for s in workspace.sessions]:
        assert str(root) not in page(client, path), path


def test_a_list_with_no_sessions_names_the_config_without_its_folders_while_presenting(world):
    config = small(world)
    for kept in (config.parent / "runs").rglob("*.jsonl"):
        kept.unlink()
    client = presenting(config)
    text = page(client, "/")
    assert "<code>config.toml</code>" in client.get("/").text and "my data" not in text
    with not_presenting(client):
        assert str(config) in page(client, "/")


def test_what_kept_the_studio_from_starting_is_named_without_its_folders_while_presenting(world):
    config = small(world, REFUSED_RULES)
    client = presenting(config)
    text = page(client, "/")
    assert "The studio could not start" in text and "the rules file rules.toml was refused" in text and "unknown mechanism" in text
    assert "my data" not in text and "my data" not in client.get("/progress").json()["error"]
    with not_presenting(client):
        assert f"the rules file {config.parent / 'rules.toml'} was refused" in page(client, "/")
        assert str(config.parent / "rules.toml") in client.get("/progress").json()["error"]


def test_what_could_not_be_read_again_is_named_without_its_folders_while_presenting(world):
    config = small(world)
    client = presenting(config)
    assert "could not be read again" not in page(client, "/")
    (config.parent / "rules.toml").write_text(REFUSED_RULES, encoding="utf-8")
    for path in ("/", "/rules"):
        text = page(client, path)
        assert "could not be read again" in text and "The rules file rules.toml was refused" in text and "my data" not in text, path
    with not_presenting(client):
        assert f"The rules file {config.parent / 'rules.toml'} was refused" in page(client, "/")


@pytest.mark.parametrize("written, shown_as", [
    ("In /Users/someone/.config/oiv/config.toml, the setting x is unknown.", "In config.toml, the setting x is unknown."),
    ("the folder ~/kept/model-x.maker does not exist. Fetch it again", "the folder model-x.maker does not exist. Fetch it again"),
    ("reference 'a': /data/runs/ref/maker.jsonl, line 5: the answer has no q", "reference 'a': maker.jsonl, line 5: the answer has no q"),
    ("could not be read (/data/routes.json: cut short)", "could not be read (routes.json: cut short)"),
    ("cache = \"/tmp/x/cache\"", "cache = \"cache\""),
])
def test_a_file_in_a_sentence_is_named_without_the_folders_above_it(written, shown_as):
    from oiv.naming import without_folders
    assert without_folders(written) == shown_as


def test_a_file_the_config_names_is_found_whole_whatever_its_folders_are_called():
    from oiv.naming import without_folders
    named = [Path("/data/my folder"), Path("/data/my folder/rules.toml"), Path("/data/my folder/runs")]
    assert without_folders("the rules file /data/my folder/rules.toml was refused", named) == "the rules file rules.toml was refused"
    assert without_folders("/data/my folder/runs/audit 1/a.jsonl, line 4: odd", named) == "runs/audit 1/a.jsonl, line 4: odd"
    assert without_folders("nothing here names a file", named) == "nothing here names a file"


@pytest.mark.parametrize("kept", [
    "asked at https://node.example/api/v1/chat and/or elsewhere", "3/4 of the answers, read 1 / 2 of them",
    "audit2/wl_node_bent.jsonl, line 4: pt holds text where a number is meant", "wss://relay.example/x", "a rule of 10 dB/prompt",
])
def test_an_address_or_a_ratio_in_a_sentence_is_left_as_it_is(kept):
    from oiv.naming import without_folders
    assert without_folders(kept) == kept
