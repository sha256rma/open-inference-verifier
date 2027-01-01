"""The Sessions page. Cards, one open session, and what happens after the button is pressed."""
import dataclasses
import html
import json
import os
import re
import threading
import time
from urllib.parse import urljoin

import pytest

from conftest import DECOY_SECRETS, PLAIN_SECRETS, build_audit_world, line, press, write_jsonl
from helpers import Maker, turns
from oiv.reports import Reports
from oiv.sessions.probe_runs import Turn
from oiv.store import CacheError
from oiv.studio.core import Kept
from oiv.studio.pages.verification import KEPT, RECENT, cards as listed_cards, groups, platforms_of
from oiv.verifying import verify
from studio_kit import ALL, page, part, session_id, start, words

LATE = 1_800_000_000.0 + 9 * 86400  # after every session of the made-up audit


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    """A studio in which nobody pressed anything. No test may press a button in it."""
    return start(build_audit_world(tmp_path_factory.mktemp("studio")), admin=True)


@pytest.fixture(scope="module")
def pressed(tmp_path_factory):
    """A studio in which three sessions were verified. The addresses the button led to are kept beside it."""
    client = start(build_audit_world(tmp_path_factory.mktemp("pressed"), wide=True), admin=True)
    led = {route: press(client, session_id(client, "audit1", route)).headers["location"] for route in ("fp8_other2", "wl_node_same1", "wl_node_same0")}
    return client, led


@pytest.fixture
def own(tmp_path):
    return start(build_audit_world(tmp_path / "world"), admin=True)


@pytest.fixture
def wide(tmp_path):
    """A studio of a test's own in which the evidence can reach a line."""
    return start(build_audit_world(tmp_path / "world", wide=True), admin=True)


def plain_session(root, name, per_question=8, **changes):
    """A late session on another host whose lines carry only what the test leaves in them."""
    records = [line(a.question, a.text, ts=LATE + 2.0 * i, provider="hub:Late", id=f"{name}-{i}", **{"pt": a.prompt_tokens, "first": a.first_token, **changes})
               for i, a in enumerate(Maker().answers(per_question, seed=900))]
    write_jsonl(root / "runs" / "late" / f"fp8_{name}.jsonl", records)


def without_probabilities(run):
    run.write_text(re.sub(r', "lp": .*?\]\]\]\]', "", run.read_text(encoding="utf-8")), encoding="utf-8")


def verification(client, path):
    """What the verification pane says to a reader."""
    return words(part(page(client, path), "Verification"))


def kept(client):
    """How much of what is worked out for the other commands lies in the cache."""
    return {kind: len(client.app.state.studio.workspace.store.keys(kind)) for kind in ("reference", "replay", "verified")}


def until(holds, seconds=60.0):
    end = time.monotonic() + seconds
    while not holds():
        assert time.monotonic() < end, "this did not come about in time"
        time.sleep(0.01)


def cards(text):
    """What follows the address in each card, by the id of its session."""
    return dict(re.findall(r'(?s)<a class="card" href="/sessions/([0-9a-f]+)[^"]*"(.*?)</a>', part(text, "Sessions")))


# the cards ------------------------------------------------------------------------------
def test_the_first_page_shows_every_session_as_a_card(studio):
    text = page(studio, ALL)
    found = cards(text)
    assert set(found) == {s.id for s in studio.app.state.studio.workspace.sessions}
    card = words(found[session_id(studio, "audit1", "fp8_other2")])
    assert "Other2" in card and "model-x" in card and re.search(r"\d\d:\d\d", card)
    assert "Open a session" in words(text)


def test_a_card_says_nothing_about_references_results_or_counts(studio, pressed):
    for client in (studio, pressed[0]):
        said = words(part(page(client, ALL), "Sessions")).lower()
        for word in ("reference", "verified", "match", "differs", "answers", "prompts", "cost", "report"):
            assert word not in said, word


def test_the_first_page_shows_no_question_and_no_answer(studio):
    text = page(studio, ALL)
    assert "Name one" not in text and "Continue this" not in text and "Cherry" not in text and 'aria-label="Verification"' not in text


def test_a_card_gives_the_host_the_model_and_the_time_of_the_last_answer_under_its_day(studio):
    text = part(page(studio, ALL), "Sessions")
    for tag, route, host, model in (("audit1", "fp8_other2", "Other2", "model-x"), ("ref", "wl_node_maker", "Maker API", "model-x"), (None, "gamma", "Gamma", "model-y")):
        some = session_id(studio, tag, route)
        session = studio.app.state.studio.workspace.session(some)
        ended = time.localtime(session.ended)
        assert session.updated == session.ended > session.started == session.created
        assert words(cards(text)[some]).split(" ", 1)[1] == f"{host} {model}, {time.strftime('%H:%M', ended)}", route
        day = re.findall(r'data-group data-key="([^"]+)"', text[:text.index(f"/sessions/{some}")])[-1]
        assert day == f"{ended.tm_mday} {time.strftime('%B %Y', ended)}", route


def test_the_tag_of_a_session_that_changed_lately_goes_by_the_time_that_is_passed_in(studio):
    workspace = studio.app.state.studio.workspace
    some = workspace.session(session_id(studio, "audit1", "fp8_other2"))

    def tagged(now):
        return {card["id"] for group in listed_cards(workspace, platforms_of(workspace), now=now) for card in group["cards"] if card["recent"]}

    assert RECENT == 30 * 60 and some.id in tagged(some.updated + 29 * 60) and some.id in tagged(some.updated)
    assert some.id not in tagged(some.updated + 31 * 60) and some.id not in tagged(some.updated - 60)
    assert tagged(0.0) == set() and "Active recently" not in page(studio, ALL)


def test_cards_that_would_read_the_same_name_their_routes(own, tmp_path):
    for route in ("wl_node_same1", "wl_node_same2"):
        write_jsonl(tmp_path / "world" / "runs" / "late" / f"{route}.jsonl", [line("t1-fruit", "Pear", ts=LATE, provider="hub:Maker")])
    found = {key: words(card) for key, card in cards(page(own, ALL)).items()}
    for route, which in (("wl_node_same1", "route 2 of 4"), ("wl_node_same2", "route 3 of 4")):
        assert found[session_id(own, "late", route)].endswith(f", {which}") and "route" not in found[session_id(own, "audit1", route)]


def test_the_session_that_changed_last_comes_first(studio):
    text = page(studio, ALL)
    days = re.findall(r'data-group data-key="([^"]+)"', text)
    changed = [studio.app.state.studio.workspace.session(some).updated for some in cards(text)]
    assert changed == sorted(changed, reverse=True) and len(days) == len(set(days)) > 3


def options(text, name):
    """What a select of the list offers: the value and the words of each choice, and the value that is chosen."""
    select = re.search(rf'(?s)<select name="{name}".*?</select>', text)[0]
    return re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)</option>', select), re.findall(r'<option value="([^"]*)" selected>', select)


def test_the_list_offers_platforms_and_never_the_name_of_a_source(studio):
    """The made-up audit has a source with a proxy database, which is Routstr's, and one that went through a made-up router."""
    offered, chosen = options(page(studio, ALL), "from")
    assert offered == [("", "All platforms"), ("routstr", "Routstr")] and chosen == []
    assert {source.name for source in studio.app.state.studio.workspace.config.sources} == {"past", "direct"}


def test_only_one_platform_can_be_shown(studio):
    sessions = studio.app.state.studio.workspace.sessions
    text = page(studio, "/?from=routstr")
    assert set(cards(text)) == {s.id for s in sessions if s.source == "past"} and len(cards(text)) == len(sessions) - 1
    assert options(text, "from")[1] == ["routstr"]


def test_a_session_without_a_platform_shows_under_all_platforms_alone(studio):
    alone = session_id(studio, None, "gamma")
    assert alone in cards(page(studio, ALL)) and alone not in cards(page(studio, "/?from=routstr"))


@pytest.mark.parametrize("value", ["an+older+name", "direct", "past", "opencode", "openrouter", "Routstr", ""])
def test_a_platform_that_is_unknown_or_has_no_session_hides_no_session(studio, value):
    text = page(studio, f"/?from={value}")
    assert len(cards(text)) == len(studio.app.state.studio.workspace.sessions) and options(text, "from")[1] == []


def test_the_list_offers_three_orders_and_the_last_change_is_the_usual_one(studio):
    assert options(page(studio, ALL), "sort") == ([("updated", "Last updated"), ("created", "Created"), ("name", "Name")], ["updated"])
    assert options(page(studio, "/?sort=name"), "sort")[1] == ["name"] and options(page(studio, "/?sort=created&from=routstr"), "sort")[1] == ["created"]


def test_the_link_of_a_card_carries_no_choice(studio):
    for path in (ALL, "/?from=routstr&sort=name", f"/sessions/{session_id(studio, 'audit1', 'fp8_other2')}/verify?sort=created"):
        links = re.findall(r'<a class="card" href="([^"]*)"', page(studio, path))
        assert links and all(re.fullmatch(r"/sessions/[0-9a-f]+(/verify)?", link) for link in links), path


def test_the_two_choices_are_sent_to_the_page_that_is_open(studio):
    """An open session stays open, with the verification it shows."""
    some = session_id(studio, "audit1", "fp8_other2")
    for path, address, run in (("/", "/", None), (f"/sessions/{some}/verify", f"/sessions/{some}/verify", None), (f"/sessions/{some}/verify?run=j1&sort=name", f"/sessions/{some}/verify", "j1")):
        form = re.search(r'(?s)<form class="shows"[^>]* method="get" action="([^"]*)">(.*?)</form>', page(studio, path))
        assert form[1] == address and re.findall(r'<input type="hidden" name="run" value="([^"]*)">', form[2]) == ([run] if run else []), path
        assert re.findall(r'<select name="(\w+)"[^>]* data-sends>', form[2]) == ["from", "sort"] and "<noscript><button" in form[2], path


# the width of the list ----------------------------------------------------------------------
STATIC = os.path.join(os.path.dirname(__file__), "..", "src", "oiv", "studio", "static")


def static(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as file:
        return file.read()


def test_the_list_ends_in_a_handle_that_a_pointer_and_the_keys_can_move(studio):
    """The script fills in how wide the list is and how wide it can get. Until then the handle is not shown."""
    for path in ("/", f"/sessions/{session_id(studio, 'audit1', 'fp8_other2')}/verify"):
        (handle,) = re.findall(r'<div class="list-edge"([^>]*)></div>', part(page(studio, path), "Sessions"))
        assert dict(re.findall(r' ([a-z-]+)="([^"]*)"', handle)) == {"role": "separator", "aria-orientation": "vertical", "aria-label": "Width of the list",
                                                                   "aria-valuemin": "200", "tabindex": "0"}, path
        assert handle.endswith(" data-widens"), path
    script = static("studio.js")
    assert all(f'setAttribute("{name}"' in script for name in ("aria-valuenow", "aria-valuemax"))
    assert ".list-edge:not([aria-valuenow])" in static("sessions.css")


def test_the_width_of_the_list_comes_from_a_variable_that_the_script_sets(studio):
    wide, narrow = static("sessions.css").split("@media", 1)
    columns = dict(re.findall(r"(?m)^([^{}\n]+) \{ (?:display: grid; )?grid-template-columns: ([^;]+);", wide))
    assert columns[".panes"] == "var(--list-width) minmax(0, 1fr) 384px" and columns[".panes:not(:has(.check))"] == "var(--list-width) minmax(0, 1fr)"
    assert columns[".check-folded"] == "var(--list-width) minmax(0, 1fr) 44px" and columns[".list-folded"].startswith("44px "), "a folded list keeps its own width"
    assert "--list-width: minmax(228px, 17%);" in static("studio.css"), "the usual width, until somebody drags"
    assert "--list-width" not in narrow and ".list-edge { display: none; }" in narrow, "a narrow window keeps the fixed width"
    script = static("studio.js")
    assert 'style.setProperty("--list-width"' in script and 'style.removeProperty("--list-width")' in script and "localStorage" in script
    assert "style=" not in page(studio, ALL) and "--list-width" not in page(studio, ALL), "the page itself sets no style"


def test_a_long_name_takes_two_lines_on_its_card_before_it_ends_in_dots():
    """The list starts narrow, and a name cut after one line told too little."""
    name = dict(re.findall(r"(?m)^(\.card-[a-z]+) \{ ([^}]*) \}", static("sessions.css")))[".card-name"]
    assert "line-clamp: 2" in name and "overflow: hidden" in name and "nowrap" not in name


def test_the_handle_keeps_what_the_script_wrote_on_it_when_a_page_changes():
    kept = re.search(r"(?s)function kept\(node, name\) \{(.*?)\n  \}", static("studio.js"))[1]
    assert '"aria-valuenow"' in kept and '"aria-valuemax"' in kept


def test_the_search_finds_a_card_by_the_name_of_its_platform(studio):
    found = dict(re.findall(r'<li data-key="([0-9a-f]+)" data-words="([^"]*)"', page(studio, ALL)))
    assert "routstr" in found[session_id(studio, "audit1", "fp8_other2")].split()
    assert "routstr" not in found[session_id(studio, None, "gamma")]


def test_a_platform_the_config_names_is_listed_in_the_order_the_program_has(tmp_path):
    root = build_audit_world(tmp_path / "world")
    config = root / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace('via = "hub"', 'via = "hub"\nplatform = "opencode"'), encoding="utf-8")
    client = start(root)
    assert options(page(client, ALL), "from")[0] == [("", "All platforms"), ("opencode", "OpenCode"), ("routstr", "Routstr")]
    assert set(cards(page(client, "/?from=opencode"))) == {session_id(client, None, "gamma")}


def test_only_the_card_of_the_open_session_is_marked(studio):
    some = session_id(studio, "audit1", "fp8_other2")
    flat = lambda text: {key: " ".join(card.split()) for key, card in cards(text).items()}
    before, after = flat(page(studio, ALL)), flat(page(studio, f"/sessions/{some}/verify"))
    assert not any("aria-current" in card for card in before.values()), "nothing is open until somebody opens it"
    assert after.pop(some) == 'aria-current="page"' + before.pop(some) and after == before


# one open session ------------------------------------------------------------------------
def test_a_session_opens_beside_the_cards(studio):
    chosen = session_id(studio, "audit1", "fp8_other2")
    text = page(studio, f"/sessions/{chosen}/verify")
    assert len(cards(text)) == len(studio.app.state.studio.workspace.sessions)
    assert 'aria-current="page"' in cards(text)[chosen]
    said = words(part(text, "Session"))
    assert "Other2" in said and "model-x" in said and "Hub" in said and "5 prompts, 40 responses" in said
    assert "One-word prompts" in said and "Name one fruit. One word." in said


def test_opening_a_session_tells_no_result(studio, pressed):
    for client, route in ((studio, "fp8_other2"), (pressed[0], "fp8_other2")):
        said = words(part(page(client, f"/sessions/{session_id(client, 'audit1', route)}/verify"), "Verification"))
        assert "Verify inference" in said
        for word in ("Differs", "Matches", "Can’t tell", "Distance", "Verified", "off on"):
            assert word not in said, (route, word)


def test_nothing_is_loaded_for_an_open_session(own, monkeypatch):
    monkeypatch.setattr("oiv.library.load_reference", lambda *a, **k: pytest.fail("the reference was loaded before the button was pressed"))
    page(own, ALL)
    page(own, f"/sessions/{session_id(own, 'audit1', 'fp8_other2')}/verify")


def test_the_list_and_an_answer_look_at_no_reference(own, monkeypatch):
    monkeypatch.setattr("oiv.pipeline.load_reference", lambda *a, **k: pytest.fail("neither needs a reference"))
    page(own, ALL)
    page(own, f"/sessions/{session_id(own, 'audit1', 'fp8_other2')}/turns/0")
    assert kept(own) == {"reference": 0, "replay": 0, "verified": 0}


def test_the_mechanisms_can_be_picked(studio):
    text = part(page(studio, f"/sessions/{session_id(studio, 'audit1', 'fp8_other2')}/verify"), "Verification")
    assert "Compared with Maker's service" in words(text) and "Example Lab" not in words(text)
    for name in ("token-count", "first-token", "text-audit"):
        assert re.search(rf'<input type="checkbox" role="switch" name="mechanism" value="{name}" checked', text), name
    assert "It sends nothing." in words(text)


def test_a_session_of_a_model_without_a_reference(studio):
    text = part(page(studio, f"/sessions/{session_id(studio, None, 'gamma')}/verify"), "Verification")
    assert "Example Lab has no reference for this model." in words(text) and "Build a verification" in words(text)
    assert "Verify inference" not in words(text)


def test_a_session_in_the_other_reasoning_mode_is_told_so(studio):
    said = verification(studio, f"/sessions/{session_id(studio, 'audit_thinking', 'wl_node_same0')}/verify")
    assert "has reasoning off. This session ran with reasoning on" in said and "Verify inference" not in said


def test_a_session_that_names_no_model_opens_and_offers_no_verification(tmp_path):
    write_jsonl(tmp_path / "runs" / "alpha.jsonl", [{key: value for key, value in line("t1-fruit", "Pear").items() if key != "model"}])
    (tmp_path / "config.toml").write_text(f'[studio]\ncache = "{tmp_path}/cache"\ndata = "{tmp_path}/made"\n\n[[source]]\nname = "past"\nruns = "{tmp_path}/runs"\n',
                                          encoding="utf-8")
    client = start(tmp_path, admin=True)
    text = page(client, f"/sessions/{session_id(client, None, 'alpha')}/verify")
    assert "Not named" in words(part(text, "Session")) and "1 prompt, 1 response" in words(part(text, "Session"))
    assert "Verify inference" not in words(part(text, "Verification"))


def test_a_mechanism_that_cannot_run_on_a_session_says_so_before_the_press(own, tmp_path):
    plain_session(tmp_path / "world", "plain", first=None)
    page(own, ALL)  # the next page finds the new file
    text = part(page(own, f"/sessions/{session_id(own, 'late', 'fp8_plain')}/verify"), "Verification")
    assert words(text).count("The host sent no token probabilities.") == 1 and "Verify inference" in words(text)
    assert 'value="first-token" disabled' in text and 'value="text-audit" checked' in text


def test_a_mechanism_the_reference_holds_nothing_for_says_so_before_the_press(tmp_path):
    root = build_audit_world(tmp_path / "world")
    without_probabilities(root / "runs" / "ref" / "wl_node_maker.jsonl")
    client = start(root, admin=True)
    text = part(page(client, f"/sessions/{session_id(client, 'audit1', 'fp8_other2')}/verify"), "Verification")
    assert "The reference holds no token probabilities." in words(text) and 'value="first-token" disabled' in text


def test_a_session_that_asked_other_questions_offers_to_build_a_mechanism_for_it(own, tmp_path):
    write_jsonl(tmp_path / "world" / "runs" / "late" / "fp8_other.jsonl", [line("t9-weather", "Rain", ts=LATE + i, provider="hub:Late") for i in range(4)])
    page(own, ALL)  # the next page finds the new file
    some = session_id(own, "late", "fp8_other")
    said = verification(own, f"/sessions/{some}/verify")
    assert "The reference holds none of these prompts." in said and "Build a verification" in said and "Verify inference" not in said


def test_a_session_that_asked_other_questions_is_told_so_when_one_mechanism_has_a_reason_of_its_own(tmp_path):
    root = build_audit_world(tmp_path / "world")
    without_probabilities(root / "runs" / "ref" / "wl_node_maker.jsonl")
    write_jsonl(root / "runs" / "late" / "fp8_other.jsonl", [line("t9-weather", "Rain", ts=LATE + i, provider="hub:Late") for i in range(4)])
    client = start(root, admin=True)
    said = verification(client, f"/sessions/{session_id(client, 'late', 'fp8_other')}/verify")
    assert "The reference holds none of these prompts." in said and "Build a verification" in said


def test_a_session_without_an_answer_opens_and_offers_nothing(own, tmp_path):
    late = tmp_path / "world" / "runs" / "late"
    write_jsonl(late / "fp8_failed.jsonl", [line("t1-fruit", "", status=502, ts=LATE + i) for i in range(3)])
    (late / "fp8_blank.jsonl").write_text("", encoding="utf-8")
    page(own, ALL)  # the next page finds the new files
    for route, holds in (("fp8_failed", "1 prompt, 0 responses, 3 failed"), ("fp8_blank", "0 prompts, 0 responses")):
        some = session_id(own, "late", route)
        text = page(own, f"/sessions/{some}/verify")
        assert holds in words(part(text, "Session")) and "Verify inference" not in words(part(text, "Verification")), route
        assert press(own, some).headers["location"] == f"/sessions/{some}/verify" and own.app.state.studio.reports.all() == [], route


@pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs a file its owner cannot open")
def test_a_session_file_that_cannot_be_opened_any_more_is_told_and_nothing_is_measured(own):
    some = session_id(own, "audit1", "fp8_other2")
    file = own.app.state.studio.workspace.session(some).path
    file.chmod(0)
    for path in (f"/sessions/{some}/verify", press(own, some).headers["location"]):
        text = page(own, path)
        assert "OIV could not read this session. Permission denied." in words(part(text, "Session")) and 'role="alert"' in text
        assert "Verify inference" not in text and "Build a mechanism" not in text and "while it cannot read the session" in words(part(text, "Verification"))
    question = own.get(f"/sessions/{some}/questions/t1-fruit")
    assert question.status_code == 503 and "Permission denied" in question.text and own.app.state.studio.reports.all() == []
    file.chmod(0o600)
    assert "Verify inference" in verification(own, f"/sessions/{some}/verify")


def test_a_session_file_that_is_a_folder_measures_nothing(tmp_path):
    root = build_audit_world(tmp_path / "world")
    (root / "runs" / "late" / "folder.jsonl").mkdir(parents=True)
    client = start(root, admin=True)
    some = session_id(client, "late", "folder")
    assert press(client, some).headers["location"] == f"/sessions/{some}/verify" and client.get(f"/sessions/{some}/questions/t1-fruit").status_code == 503
    assert words(page(client, f"/sessions/{some}/verify")).count("could not read") == 1, "the page says it once"


def test_a_reference_that_cannot_be_loaded_stops_no_page_and_is_named(own, tmp_path):
    honest = tmp_path / "world" / "runs" / "self3" / "wl_node_maker.jsonl"
    honest.rename(tmp_path / "away.jsonl")
    assert len(cards(page(own, ALL))) == 29
    some = session_id(own, "audit1", "fp8_other2")
    said = verification(own, f"/sessions/{some}/verify")
    assert f"the honest run {honest} does not exist" in said and "Verify inference" not in said
    assert "no reference for this model" in verification(own, f"/sessions/{session_id(own, None, 'gamma')}/verify")
    assert press(own, some).headers["location"] == f"/sessions/{some}/verify" and own.app.state.studio.reports.all() == []
    (tmp_path / "away.jsonl").rename(honest)
    assert "Verify inference" in verification(own, f"/sessions/{some}/verify")


def test_a_question_file_that_names_statistics_nobody_knows_stops_no_page_and_is_named(own, tmp_path):
    file = tmp_path / "world" / "questions.json"
    asked, some = json.loads(file.read_text(encoding="utf-8")), session_id(own, "audit1", "fp8_other2")
    for named in (5, "one-word", ["nonsense"], [5], {"one-word": 1}):
        asked["tests"]["t1"]["statistics"] = named
        file.write_text(json.dumps(asked), encoding="utf-8")
        said = verification(own, f"/sessions/{some}/verify")
        assert f"the prompt file {file} names statistics" in said and "hamming-50" in said and "Verify inference" not in said, named
        assert "Apple" in words(page(own, f"/sessions/{some}/questions/t1-fruit")), named


def test_the_reference_is_not_held_against_itself(studio):
    text = words(part(page(studio, f"/sessions/{session_id(studio, 'ref', 'wl_node_maker')}/verify"), "Verification"))
    assert "These responses come from the reference itself" in text and "Verify inference" not in text and "Build a mechanism" not in text


# after the press ---------------------------------------------------------------------------
def test_a_press_ends_in_one_plain_result(pressed):
    client, led = pressed
    text = part(page(client, led["fp8_other2"]), "Verification")
    said = words(text)
    assert said.count("OIV found a difference from Maker's service.") == 1 and "It cannot say why." in said
    assert re.search(r'class="result" data-outcome="differs"', text)
    assert re.search(r"differs on (\d+) of \1 prompts", said) and "Open the report" in said and "Attack this result" in said
    said = words(part(page(client, led["wl_node_same1"]), "Verification"))
    assert "OIV found no difference from Maker's service." in said and re.search(r"The count matches on all \d+ prompts\.", said)


def test_a_result_says_how_few_answers_it_took(pressed):
    client, led = pressed
    # One session holds 441 answers and a prompt that failed, which is none of the answers there were.
    took = {route: int(re.search(r"Enough after (\d+) of 44[01] responses\.", verification(client, led[route]))[1]) for route in led}
    assert took["fp8_other2"] < 20 and took["wl_node_same1"] < 200 and took["wl_node_same0"] < 200
    report = client.app.state.studio.reports.last_for(session_id(client, "audit1", "fp8_other2"))
    assert report["answers"] == took["fp8_other2"] and report["total"] == 440


def test_the_scale_shows_the_way_the_pointer_took(pressed):
    client, led = pressed
    text = part(page(client, led["fp8_other2"]), "Verification")
    (trail,) = re.findall(r'<svg class="scale" [^>]*data-trail="([^"]*)"', text)
    report = client.app.state.studio.reports.last_for(session_id(client, "audit1", "fp8_other2"))
    assert len(trail.split()) == report["answers"] and float(trail.split()[-1]) <= -20
    said = re.search(r'<svg class="scale" [^>]*aria-label="([^"]*)"', text)[1]
    assert re.fullmatch(r"The pointer stands at \u2212\d+\.\d points after \d+ responses\. The lines stand at \+20 and \u221220 points\.", html.unescape(said))
    assert "Matches +20" in words(text) and "Differs \u221220" in words(text)
    same = part(page(client, led["wl_node_same1"]), "Verification")
    assert float(re.search(r'data-trail="([^"]*)"', same)[1].split()[-1]) >= 20 and 'data-side="up"' in same and 'data-side="down"' in text


def test_what_decides_comes_first_and_a_note_wears_no_mark_of_an_outcome(pressed):
    client, led = pressed
    text = part(page(client, led["fp8_other2"]), "Verification")
    names = re.findall(r'<li class="mechanism[^"]*" data-key="([^"]+)"', text)
    assert names == ["text-audit", "token-count", "first-token"]
    marks = re.findall(r'class="(outcome|noted)[^"]*" data-(?:outcome|found)="([^"]+)"', text)
    assert marks == [("outcome", "differs"), ("outcome", "differs"), ("noted", "other"), ("noted", "not-enough")]
    assert "Not the same" in words(text)


def test_the_result_belongs_to_the_address(pressed):
    client, led = pressed
    address = led["fp8_other2"]
    assert re.fullmatch(r"/sessions/[0-9a-f]+/verify\?run=[0-9a-f]+", address)
    fresh = words(part(page(client, address.split("?")[0]), "Verification"))
    assert "Verify inference" in fresh and "Last report" in fresh and "found a difference" not in fresh
    other = address.split("?")[0] + "?run=" + led["wl_node_same1"].split("=")[1]
    assert "Verify inference" in words(part(page(client, other), "Verification")), "a run of another session shows nothing here"
    assert "Verify inference" in words(part(page(client, address.split("?")[0] + "?run=zzz"), "Verification"))


def test_a_session_with_few_answers_is_told_that_they_ran_out(own, tmp_path):
    plain_session(tmp_path / "world", "short", per_question=1)
    page(own, ALL)  # the next page finds the new file
    text = part(page(own, press(own, session_id(own, "late", "fp8_short")).headers["location"]), "Verification")
    said = words(text)
    assert re.search(r'class="result" data-outcome="unclear"', text) and "Can\u2019t tell" in said
    assert said.count("The responses ran out before the evidence was enough.") == 2 and "Read all 5 responses." in said
    assert re.search(r"The pointer stood at [+\u2212]?\d+\.\d points after 5 responses\.", said) and "The count matches on all 5 prompts." in said


def test_only_the_picked_mechanisms_run(own):
    chosen = session_id(own, "audit1", "fp8_other2")
    said = words(part(page(own, press(own, chosen, "text-audit").headers["location"]), "Verification"))
    assert "Text audit" in said and "Token count" not in said and "First-token" not in said
    nothing = own.post(f"/sessions/{chosen}/verify", data={}, follow_redirects=False)
    assert nothing.status_code == 303 and nothing.headers["location"] == f"/sessions/{chosen}/verify"


def test_a_report_is_kept_for_every_press(wide):
    own = wide
    chosen = session_id(own, "audit1", "fp8_other2")
    press(own, chosen)
    press(own, chosen)
    reports = own.app.state.studio.reports.all()
    assert len(reports) == 2 and {r["outcome"] for r in reports} == {"differs"} and {r["host"] for r in reports} == {"Other2 via Hub"}
    assert {r["session"]["id"] for r in reports} == {chosen}


def test_a_mechanism_that_is_switched_off_starts_unpicked(own):
    own.app.state.studio.library.switch("text-audit", False)
    text = part(page(own, f"/sessions/{session_id(own, 'audit1', 'fp8_other2')}/verify"), "Verification")
    assert 'value="token-count" checked' in text and 'value="text-audit" checked' not in text and 'value="text-audit"' in text


def test_a_press_measures_no_other_session(own):
    press(own, session_id(own, "audit1", "fp8_other2"))
    assert kept(own)["replay"] == kept(own)["verified"] == 0


def test_a_press_where_there_is_nothing_to_verify_starts_nothing(own):
    for tag, route in ((None, "gamma"), ("audit_thinking", "wl_node_same0"), ("ref", "wl_node_maker")):
        some = session_id(own, tag, route)
        answer = press(own, some)
        assert (answer.status_code, answer.headers["location"]) == (303, f"/sessions/{some}/verify"), route
    some = session_id(own, "audit1", "fp8_other2")
    assert press(own, some, "nothing", "own-123456").headers["location"] == f"/sessions/{some}/verify"
    assert own.app.state.studio.reports.all() == []
    assert press(own, "nope").status_code == 404 and own.get("/sessions/nope/verify").status_code == 404


def test_a_press_goes_on_with_the_files_it_began_with(wide, monkeypatch):
    """The thread that reads the files again can swap the sessions right after a press first looks at them."""
    own = wide
    some, shared, reads = session_id(own, "audit1", "fp8_other2"), own.app.state.studio, []
    workspace = shared.workspace

    def swapped(self):
        reads.append(1)
        return workspace if len(reads) == 1 else None

    with monkeypatch.context() as patched:
        patched.setattr(type(shared), "workspace", property(swapped, lambda self, value: None), raising=False)
        led = press(own, some).headers["location"]
    assert "found a difference" in verification(own, led)


def test_no_page_speaks_of_rules_or_of_the_numbers_behind_them(pressed):
    client, led = pressed
    paths = ["/", *led.values(), *(address.split("?")[0] for address in led.values()), f"/sessions/{session_id(client, None, 'gamma')}/verify",
             f"/sessions/{session_id(client, 'ref', 'wl_node_maker')}/verify", "/mechanisms"]
    for path in paths:
        text = page(client, path)
        said = words(text) + " " + " ".join(re.findall(r'(?:aria-label|title)="([^"]*)"', text))
        for word in ("rule", "rules", "fired", "fires", "replayed", "presenting", "decibans", "dB"):
            assert not re.search(rf"\b{word}\b", said, re.IGNORECASE), (path, word)


# while the work goes on ---------------------------------------------------------------------
@pytest.fixture
def held(tmp_path, monkeypatch):
    """A studio that works on threads, as the command starts it, with every verification held until it is let go."""
    let, began = threading.Event(), []

    def waiting(library, reports, subject, choices, turns, job, **more):
        began.append(subject.session)
        assert let.wait(60)
        return verify(library, reports, subject, choices, turns, job, **more)

    monkeypatch.setattr("oiv.studio.pages.verification.verify", waiting)
    client = start(build_audit_world(tmp_path / "world", wide=True), background=True, admin=True)
    until(lambda: client.app.state.studio.state == "ready")
    yield client, let, began
    let.set()
    until(lambda: not client.app.state.studio.jobs.busy())


def test_a_press_answers_at_once_and_its_page_asks_again_until_the_result_is_there(held):
    client, let, began = held
    some = session_id(client, "audit1", "fp8_other2")
    led = press(client, some).headers["location"]
    until(lambda: began == [some])
    text = part(page(client, led), "Verification")
    assert "data-live" in text and 'class="working" role="status"' in text and "Verify inference" not in words(text) and "data-outcome" not in text
    assert "data-live" not in page(client, f"/sessions/{some}/verify") and "data-live" not in page(client, ALL)
    let.set()
    until(lambda: not client.app.state.studio.jobs.busy())
    text = part(page(client, led), "Verification")
    assert "data-live" not in text and "found a difference from Maker's service" in words(text) and len(client.app.state.studio.reports.all()) == 1


def test_a_verification_that_ends_while_its_page_is_made_leaves_no_page_with_half_a_result(held, monkeypatch):
    client, let, began = held
    some = session_id(client, "audit1", "fp8_other2")
    led = press(client, some).headers["location"]
    until(lambda: began == [some])
    last_for = Reports.last_for

    def ends(self, session):
        let.set()
        until(lambda: not client.app.state.studio.jobs.busy())
        return last_for(self, session)

    with monkeypatch.context() as patched:
        patched.setattr(Reports, "last_for", ends)
        text = part(page(client, led), "Verification")
    assert "data-live" in text or "Distance" in words(text), "a page that no longer asks shows all that was found"


def test_a_second_press_joins_the_first_and_another_session_is_verified_beside_it(held):
    client, let, began = held
    some, other = session_id(client, "audit1", "fp8_other2"), session_id(client, "audit2", "wl_node_same1")
    led = press(client, some).headers["location"]
    until(lambda: began == [some])
    assert press(client, some).headers["location"] == led
    beside = press(client, other).headers["location"]
    until(lambda: began == [some, other])
    let.set()
    until(lambda: not client.app.state.studio.jobs.busy())
    assert "OIV found a difference from" in verification(client, led) and "OIV found no difference from" in verification(client, beside)
    assert {r["session"]["id"] for r in client.app.state.studio.reports.all()} == {some, other} and len(client.app.state.studio.reports.all()) == 2


def test_the_work_shows_while_it_goes_on(own):
    """The page asks for itself again while the work goes on, and stops when it is done."""
    studio, chosen = own.app.state.studio, session_id(own, "audit1", "fp8_other2")
    heard = []

    def slow(job):
        way = [0.3 * step for step in range(1, 13)]
        job.tell("Reading the responses", stage="judging", answers=12, total=40, found={"text-audit": [
            {"name": "Text audit", "method": "text-audit", "outcome": "not-enough", "value": way[-1], "mark": 20.0, "answers": 12,
             "detail": {"trail": way}, "why": "The responses ran out before the evidence was enough."}]})
        heard.append(page(own, f"/sessions/{chosen}/verify?run={job.id}"))
        return "nothing"

    studio.jobs.start("verify", chosen, slow, chosen={"text-audit"})
    text = part(heard[0], "Verification")
    assert "data-live" in text and "Reading the responses 12 of up to 40" in words(text)
    assert len(re.search(r'<svg class="scale running" [^>]*data-trail="([^"]*)"', text)[1].split()) == 12 and "+3.6" in words(text)
    assert "Verify inference" not in words(text) and "data-outcome" not in text, "no outcome is told before the end"


def test_a_failure_is_said_and_the_button_comes_back(own, monkeypatch):
    chosen = session_id(own, "audit1", "fp8_other2")
    monkeypatch.setattr("oiv.studio.pages.verification.verify", lambda *a, **k: 1 / 0)
    said = words(part(page(own, press(own, chosen).headers["location"]), "Verification"))
    assert "The verification stopped." in said and "Verify inference" in said


@pytest.mark.parametrize("error, happened, detail", [
    (RuntimeError("boom"), "The verification stopped.", "RuntimeError: boom"),
    (CacheError("The cache /made/up/oiv.sqlite could not be used (database or disk is full)."), "OIV could not use its saved data.", "disk is full"),
    (RuntimeError(f"refused {DECOY_SECRETS[2]}"), "The verification stopped.", "refused [redacted]"),
])
def test_what_stopped_a_verification_is_told_without_secrets_and_a_new_press_works(wide, monkeypatch, error, happened, detail):
    own = wide
    some = session_id(own, "audit1", "fp8_other2")

    def broken(*_, **__):
        raise error

    with monkeypatch.context() as patched:
        patched.setattr("oiv.library.Library.judge", broken)
        led = press(own, some).headers["location"]
    text = page(own, led)
    said = words(part(text, "Verification"))
    assert happened in said and detail in said and "Verify inference" in said and 'role="alert"' in text and DECOY_SECRETS[2] not in text
    assert "config file could not" not in said and own.app.state.studio.reports.all() == []
    assert "found a difference" in verification(own, press(own, some).headers["location"])


def test_a_reference_that_goes_away_after_the_press_is_told_and_the_button_comes_back(own, tmp_path, monkeypatch):
    some, honest = session_id(own, "audit1", "fp8_other2"), tmp_path / "world" / "runs" / "self3" / "wl_node_maker.jsonl"

    def gone(*given, **more):
        honest.rename(tmp_path / "away.jsonl")
        return verify(*given, **more)

    with monkeypatch.context() as patched:
        patched.setattr("oiv.studio.pages.verification.verify", gone)
        led = press(own, some).headers["location"]
    assert "does not exist" in verification(own, led)
    (tmp_path / "away.jsonl").rename(honest)
    said = verification(own, led)
    assert "OIV could not load what it compares with." in said and "Verify inference" in said


# one question ---------------------------------------------------------------------------------
@pytest.mark.parametrize("count, first, rest", [(3, 3, 0), (4, 4, 0), (5, 3, 2)])
def test_one_answer_more_is_shown_and_not_kept_behind_a_line_of_its_own(count, first, rest):
    from oiv.studio.pages.verification import question_view
    turns = [Turn(index=n, ts=None, test="t3", question="t3-a", prompt="Go on.", settings={}, status=200, ok=True, answer=f"One {n}") for n in range(count)]
    view = question_view("abc", {"t3": {"statistics": ["hamming-50"]}}, turns, "t3-a", None)
    assert view["first"] == first and len(view["answers"][view["first"]:]) == rest


def test_a_question_opens_to_its_answers(studio):
    chosen = session_id(studio, "audit1", "fp8_other2")
    text = page(studio, f"/sessions/{chosen}/questions/t1-fruit")
    said = words(text)
    assert "This host" in said and "Real model" not in said and "All 8 responses" in said and "<html" not in text
    assert f"/sessions/{chosen}/turns/" in text
    rivers = words(page(studio, f"/sessions/{chosen}/questions/t3-rivers"))
    assert "The other 5" in rivers and rivers.count("Details") == 8
    assert studio.get(f"/sessions/{chosen}/questions/t9-none").status_code == 404
    assert studio.get("/sessions/nope/questions/t1-fruit").status_code == 404


def test_a_changed_question_file_shows_in_an_open_session_on_its_next_page(own, tmp_path):
    some, file = session_id(own, "audit1", "fp8_other2"), tmp_path / "world" / "questions.json"
    assert "Name one fruit." in page(own, f"/sessions/{some}/verify")
    file.write_text(file.read_text(encoding="utf-8").replace("Name one fruit.", "Name a single fruit."), encoding="utf-8")
    text = page(own, f"/sessions/{some}/verify")
    assert "Name a single fruit." in text and "Name one fruit." not in text


@pytest.mark.parametrize("prompt", ["", "  \n "])
def test_a_question_without_words_still_has_a_line(prompt):
    turn = Turn(index=0, ts=None, question=None, test="t1", prompt=prompt, settings={}, answer="Fig", ok=True, status=200)
    assert groups({}, [turn])[0]["questions"][0]["text"] == "A prompt without a name"


def test_questions_that_open_with_the_same_words_are_told_apart_on_their_lines(own, tmp_path):
    opening, file = "Go on with the paragraph and write nothing else, please. The paragraph is this one:", tmp_path / "world" / "questions.json"
    text = file.read_text(encoding="utf-8")
    for topic in ("winter", "rivers"):
        text = text.replace(f"Continue this paragraph about {topic}.", f"{opening} The {topic} of that country are long.")
    file.write_text(text, encoding="utf-8")
    some = session_id(own, "audit1", "fp8_other2")
    shown = page(own, f"/sessions/{some}/verify")
    lines = re.findall(r'<span class="asked-text">(.*?)</span>', shown)
    assert "\u2026 winter of that country are long." in lines and "\u2026 rivers of that country are long." in lines and "Name one fruit. One word." in lines
    address = html.unescape(re.search(r'data-src="([^"]*)">\s*<summary><span class="asked-text">\u2026 winter', shown).group(1))
    assert f"{opening} The winter of that country are long." in words(page(own, address))


def test_what_a_page_keeps_can_be_asked_for_by_many_requests_at_once():
    kept, wrong = Kept(KEPT * 3), []

    def ask(start):
        for place in range(20_000):
            key = (start * 7 + place) % 40
            try:
                if kept.once((key,), lambda: key) != key:
                    wrong.append(key)
            except KeyError as error:
                wrong.append(error)
    asking = [threading.Thread(target=ask, args=(start,)) for start in range(6)]
    for one in asking:
        one.start()
    for one in asking:
        one.join()
    assert wrong == [] and len(kept) <= KEPT * 3


def test_a_question_opens_whatever_its_id_is_and_no_address_shows_a_secret(tmp_path):
    ids = ["a/b", "a b", 'q"x', "..", ".", "", "t1#x", "t1?x", "100%", "~a1", "\u00e9t\u00e9", "\u05e9\u05dc\u05d5\u05dd", "x" * 300, DECOY_SECRETS[2]]
    root = build_audit_world(tmp_path / "world")
    write_jsonl(root / "runs" / "late" / "ids.jsonl", [{**line("t1-fruit", f"Response {i}.", ts=LATE + i), "q": name} for i, name in enumerate(ids)])
    client = start(root, admin=True)
    text = page(client, f"/sessions/{session_id(client, 'late', 'ids')}/verify")
    assert DECOY_SECRETS[2] not in text and "A prompt without a name" in text
    addresses = [html.unescape(address) for address in re.findall(r'data-src="([^"]+)"', text)]
    assert len(set(addresses)) == len(ids)
    for place, address in enumerate(addresses):  # resolved the way a browser does it
        assert f"Response {place}." in page(client, urljoin("http://testserver/", address)), ids[place]


def test_the_text_of_a_question_is_read_once_and_not_once_for_each_answer(monkeypatch):
    asked, seen = turns(Maker().answers(200, seed=5)), []
    monkeypatch.setattr("oiv.studio.pages.verification.words.shown", lambda value, name=None: seen.append(value) or str(value))
    (group,) = groups({}, [dataclasses.replace(turn, test="t1") for turn in asked])
    assert [q["answers"] for q in group["questions"]] == [200] * 5
    assert len(seen) < 20


def test_after_the_press_a_question_shows_the_real_model_beside_the_host(pressed):
    client, led = pressed
    address = led["fp8_other2"]
    report = re.search(r"/reports/([0-9a-f-]+)", page(client, address)).group(1)
    opened = page(client, address)
    assert f"questions/t1-fruit?report={report}" in opened
    said = words(page(client, f"{address.split('/verify')[0]}/questions/t1-fruit?report={report}"))
    assert "The host counted 13 pieces of text in this prompt. The real model counts 12." in said and "Real model" in said and "pear" in said
    rivers = words(page(client, f"{address.split('/verify')[0]}/questions/t3-rivers?report={report}"))
    assert "The real model" in rivers and "This host" in rivers


def test_a_report_somebody_changed_by_hand_stops_no_question_from_opening(own):
    some = session_id(own, "audit1", "fp8_other2")
    press(own, some)
    reports, made = own.app.state.studio.reports, "20270101-000000-abcdef"
    good = reports.all()[0]
    for damage in ({"reference": 5}, {"reference": ["the maker"]}, {"reference": [{}]}, {"reference": {"id": ["x"]}}, {"reference": None}, {"session": "s1"}):
        reports.path(made).write_text(json.dumps({**good, **damage, "id": made}), encoding="utf-8")
        assert "This host" in page(own, f"/sessions/{some}/questions/t1-fruit?report={made}"), damage
    reports.path(made).write_text("[" * 100_000, encoding="utf-8")
    assert "Verify inference" in verification(own, f"/sessions/{some}/verify") and "This host" in page(own, f"/sessions/{some}/questions/t1-fruit?report={made}")


def test_the_report_of_another_session_puts_nothing_beside_a_question(pressed):
    client, led = pressed
    mine, other = (session_id(client, "audit1", route) for route in ("wl_node_same1", "fp8_other2"))
    report = re.search(r"/reports/([0-9a-f-]+)", page(client, led["wl_node_same1"]))[1]
    assert "Real model" in words(page(client, f"/sessions/{mine}/questions/t1-fruit?report={report}"))
    assert "Real model" not in words(page(client, f"/sessions/{other}/questions/t1-fruit?report={report}"))


@pytest.mark.parametrize("asked", ["../settings", "..", "nothing", "\0", "a b"])
def test_a_name_that_is_no_run_opens_nothing(studio, asked):
    answer = studio.get(f"/sessions/{session_id(studio, 'audit1', 'fp8_other2')}/questions/t1-fruit", params={"asked": asked})
    assert (answer.status_code, answer.text) == (404, "This session holds no such prompt.")


def test_a_reference_that_was_replaced_since_the_report_is_not_put_beside_a_question(own, tmp_path):
    some, run = session_id(own, "audit1", "fp8_other2"), tmp_path / "world" / "runs" / "ref" / "wl_node_maker.jsonl"
    address = f"/sessions/{some}/questions/t1-fruit?report=" + re.search(r"/reports/([0-9a-f-]+)", page(own, press(own, some).headers["location"]))[1]
    assert "Real model" in words(page(own, address))
    before = run.read_text(encoding="utf-8")
    run.write_text(before[:before.rstrip("\n").rindex("\n") + 1], encoding="utf-8")
    said = words(page(own, address))
    assert "This host" in said and "Real model" not in said, "these are not the responses the session was compared with"
    run.write_text(before, encoding="utf-8")
    assert "Real model" in words(page(own, address))


def test_everything_saved_for_an_answer_stays_in_reach(studio):
    chosen = session_id(studio, "audit1", "wl_node_same0")
    said = words(page(studio, f"/sessions/{chosen}/turns/0"))
    for word in ("Prompt", "Response", "Token probabilities", "Every saved field", "Response id", "What the recorder saved", "Attempts", "Finish reason",
                 "stop", "Provider reported", "hub:Maker", "audit1-wl_node_same0-0", "%", "bad gateway", "attempt_failed", "retry", "40.0",
                 # hosts and routes stand as they were saved, though a card gives them shorter names
                 "attempt_started", "wl:node-a:alpha", "hub:Alpha", "node-a"):
        assert word in said, word
    assert "Name one" in said or "Continue this" in said or "Write a string" in said


def test_a_failed_answer_shows_its_error_with_secrets_masked(studio):
    said = words(page(studio, f"/sessions/{session_id(studio, 'audit1', 'wl_node_same0')}/turns/40"))
    assert "Failure The host responded with status 429" in said and "upstream said no" in said and "[redacted]" in said and "Bearer abc" not in said


# secrets ----------------------------------------------------------------------------------------
def test_no_page_and_no_report_shows_a_secret(studio, pressed):
    seen = ""
    for client, led in ((studio, {}), pressed):
        workspace, flaky = client.app.state.studio.workspace, session_id(client, "audit1", "wl_node_same0")
        report = re.search(r"/reports/([0-9a-f-]+)", page(client, led["wl_node_same0"]))[1] if led else ""
        paths = ["/", "/mechanisms", "/mechanisms?tab=references", *led.values(), *(f"/sessions/{s.id}/verify" for s in workspace.sessions)]
        paths += [f"/sessions/{flaky}/turns/{i}" for i in (0, 40, 41)]
        paths += [f"/sessions/{flaky}/questions/{q}?report={report}" for q in ("t1-fruit", "t1-tool", "t3-rivers", "t3-winter", "t4-digits")]
        texts = {path: page(client, path) for path in paths}
        texts |= {file.name: file.read_text(encoding="utf-8") for file in (client.app.state.studio.home.path / "reports").glob("*.json")}
        for path, text in texts.items():
            seen += text
            for secret in (*DECOY_SECRETS, *PLAIN_SECRETS, "cashuA", "nsec1", "sk-or-", "Bearer abc"):
                assert secret not in text, (path, secret)
    for left in ("[redacted]", "attempt_failed", "httpStatus", "x-api-key", "kept"):  # what is no secret is still shown, and so are the names of those that are
        assert left in seen, left


def test_names_from_the_config_are_masked_too(tmp_path):
    root = build_audit_world(tmp_path / "world", wide=True)
    config = root / "config.toml"
    text = config.read_text(encoding="utf-8").replace('hub = "Hub"', f'hub = "Hub {DECOY_SECRETS[0]}"').replace('name = "direct"', f'name = "direct {DECOY_SECRETS[2]}"')
    config.write_text(text.replace('label = "', f'label = "{DECOY_SECRETS[1]} '), encoding="utf-8")
    client = start(root, admin=True)
    some = session_id(client, "audit1", "fp8_other2")
    pages = [page(client, path) for path in ("/", f"/sessions/{some}/verify", press(client, some).headers["location"])]
    assert not any(secret in text for text in pages for secret in DECOY_SECRETS) and "Hub [redacted]" in pages[1]
    assert "found a difference from [redacted]" in words(pages[2])


def test_an_answer_with_a_secret_shows_no_token_list(tmp_path):
    answer = f"Rake {DECOY_SECRETS[2]}"
    cut = [[answer[i:i + 5], -0.1, [[answer[i:i + 5], -0.1]]] for i in range(0, len(answer), 5)]
    write_jsonl(tmp_path / "runs" / "gamma.jsonl", [{**line("t1-tool", answer), "lp": cut}])
    (tmp_path / "config.toml").write_text(f'[studio]\ncache = "{tmp_path}/cache"\ndata = "{tmp_path}/made"\n\n[[source]]\nname = "direct"\nruns = "{tmp_path}/runs"\n',
                                          encoding="utf-8")
    client = start(tmp_path, admin=True)
    text = page(client, f"/sessions/{session_id(client, None, 'gamma')}/turns/0")
    assert "Token probabilities" in text and "OIV hides them" in text and 'class="token"' not in text and "[redacted]" in text and "decoy" not in text


def test_a_session_whose_maker_named_the_host_is_called_by_it_even_when_nothing_answered(tmp_path):
    root = build_audit_world(tmp_path / "world")
    write_jsonl(root / "named" / "alpha_fast.jsonl", [{"ts": 1_800_000_000.0, "t": "m", "q": "m-hello", "status": 200, "a": "ok", "pt": 11, "ct": 2, "prov": "Alpha"}])
    write_jsonl(root / "named" / "gamma.jsonl", [{"ts": 1_800_000_000.0, "t": "m", "q": "m-hello", "status": 404, "err": "no endpoint"}])
    (root / "named.json").write_text(json.dumps({"alpha_fast": {"tag": "alpha/fast", "model": "vendor/model-x", "host": "Alpha"},
                                                 "gamma": {"tag": "gamma", "model": "vendor/model-x", "host": "Gamma"}}), encoding="utf-8")
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[source]]\nname = "named"\nruns = "{root}/named"\nroutes = "{root}/named.json"\nmodel = "model-x"\nvia = "hub"\nplatform = "openrouter"\n')
    text = words(part(page(start(root), "/?from=openrouter"), "Sessions"))
    assert "Alpha, fast" in text and "Gamma" in text and "Unknown host" not in text
