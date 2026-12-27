"""The responses behind a result. Each step of the pointer on a report's page has the response that made it."""
import html
import json
import re

import pytest

from conftest import DECOY_SECRETS, build_audit_world, press
from oiv import behind
from oiv.reports import seal
from oiv.studio import words as studio_words
from studio_kit import page, part, session_id, start, words

GONE = "OIV can no longer show the responses. The session changed or is gone, or what OIV compared it with did."


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A studio in which two sessions were verified. The first differs and the second matches. No test may change it."""
    client = start(build_audit_world(tmp_path_factory.mktemp("responses"), wide=True))
    for route in ("fp8_other2", "wl_node_same1"):
        press(client, session_id(client, "audit1", route))
    return client


@pytest.fixture
def own(tmp_path):
    """A studio with one verified session that a test may change."""
    client = start(build_audit_world(tmp_path / "own", wide=True))
    press(client, session_id(client, "audit1", "fp8_other2"))
    return client, tmp_path / "own" / "runs" / "audit1" / "fp8_other2.jsonl"


def report(client, outcome: str = "differs") -> dict:
    return next(r for r in client.app.state.studio.reports.all() if r["outcome"] == outcome)


def trail(kept: dict) -> list[float]:
    return next(one for one in kept["mechanisms"] if one["method"] == "text-audit")["detail"]["trail"]


def moves(kept: dict) -> list[float]:
    way = trail(kept)
    return [after - before for before, after in zip([0.0, *way], way)]


def said_by(client, kept: dict) -> list[tuple[str, str]]:
    """The prompts of a session and what its host said to them, in the order they were read."""
    from oiv.evidence import in_turn
    from oiv.sessions.probe_runs import load_turns
    return [(turn.prompt, turn.answer) for turn in in_turn(load_turns(client.app.state.studio.workspace.session(kept["session"]["id"])))]


def piece(client, kept: dict, count, more: str = "", status: int = 200) -> str:
    return page(client, f"/reports/{kept['id']}/responses/{count}{more}", status)


# what a page says at once -------------------------------------------------------------------
@pytest.mark.parametrize("outcome", ["differs", "match"])
def test_the_page_counts_the_moves_and_opens_the_response_that_moved_the_pointer_most(world, outcome):
    kept, text = report(world, outcome), page(world, f"/reports/{report(world, outcome)['id']}")
    steps = moves(kept)
    up, down = sum(step > 0 for step in steps), sum(step < 0 for step in steps)
    assert re.search(rf"Moves {up} up, {down} down\b", words(text))
    most = steps.index(max(steps, key=abs)) + 1
    box = re.search(r'<div class="response no-print"[^>]*>', text)[0]
    assert f'data-opens="{most}" data-src="/reports/{kept["id"]}/responses/{most}"' in box
    assert f'href="/reports/{kept["id"]}?response={most}"' in text, "without a script a link opens it"


def test_the_page_says_how_a_response_moves_the_pointer(world):
    said = words(page(world, f"/reports/{report(world)['id']}"))
    assert "A response the real model often gives moves the pointer up. One it seldom gives moves it down." in said


def test_a_match_says_what_it_can_miss_and_a_difference_how_seldom_it_comes_by_chance(world):
    match, differs = (words(part(page(world, f"/reports/{report(world, outcome)['id']}"), "Result")) for outcome in ("match", "differs"))
    assert "This result can miss a small change. OIV looks for hosts that give unusual responses 3 times in 10 or more." in match and "1 time in 100" not in match
    assert "A host that serves the same model gets this result at most 1 time in 100." in differs and "can miss" not in differs


# one response --------------------------------------------------------------------------------
def test_a_response_stands_beside_what_the_real_model_says(world):
    kept = report(world)
    asked, steps = said_by(world, kept), moves(kept)
    for count, step in enumerate(steps, start=1):
        text = piece(world, kept, count)
        prompt, response = asked[count - 1]
        said = words(text)
        assert "<html" not in text and f"Response {count} of {len(steps)}" in said and f"{studio_words.points(step)} points" in said
        assert " ".join(prompt.split()) in said and " ".join(response.split()) in said
        assert re.search(r"The real model (said this in \d+ of|never said this in) 40 responses|of the real model's own 40 responses look", said), said


def test_a_response_of_one_word_comes_with_the_words_the_real_model_says_most(world):
    kept = report(world)
    count = next(place for place, (prompt, _) in enumerate(said_by(world, kept), start=1) if "One word" in prompt)
    text = piece(world, kept, count)
    rows = [[words(cell) for cell in re.findall(r"(?s)<t[hd][ >].*?</t[hd]>", row)] for row in re.findall(r"(?s)<tr.*?</tr>", text)]
    counts = [int(row[-1]) for row in rows]
    assert 1 < len(rows) <= behind.COMMON + 1 and counts[:-1] == sorted(counts[:-1], reverse=True) and sum(counts) <= 40
    assert text.count("data-mine") == 1


def test_a_longer_response_comes_with_the_usual_one_of_the_real_model(world):
    kept = report(world)
    count = next(place for place, (prompt, _) in enumerate(said_by(world, kept), start=1) if "One word" not in prompt)
    said = words(piece(world, kept, count))
    assert "This host" in said and "The real model" in said and "of the real model's own 40 responses look" in said


def test_a_place_among_the_responses_is_drawn_and_said(world):
    kept = report(world)
    for count in range(1, len(trail(kept)) + 1):
        drawn = re.search(r'<svg class="place" [^>]*aria-label="([^"]*)"', piece(world, kept, count))
        assert re.fullmatch(r"It ranks at \d+%, from the least usual at 0% to the most usual at 100%\.", html.unescape(drawn[1]))


def test_equal_responses_can_bring_different_points_and_the_page_says_why(world):
    kept = report(world, "match")
    said = [html.unescape(piece(world, kept, count)) for count in range(1, len(trail(kept)) + 1)]
    assert all("OIV draws lots for the place among equal responses" in text for text in said), "a mark beside the points explains them"
    drawn = [text for text in said if 'class="place-equals"' in text]
    assert drawn, "the strip shows which places its equals share"


def test_a_text_that_runs_from_right_to_left_does(world):
    kept = report(world)
    text = piece(world, kept, 1)
    assert re.search(r'<p class="response-prompt" dir="auto">', text) and re.search(r'<p class="response-text" dir="auto">', text)
    assert "<bdi>" in page(world, f"/reports/{kept['id']}/responses")


def test_the_steps_lead_to_each_other(world):
    kept = report(world)
    last = len(trail(kept))
    links = lambda count: re.findall(r'<a class="icon-button" data-response="(\d+)" data-step="\w+" href="([^"]*)"', piece(world, kept, count))
    address = lambda count: f"/reports/{kept['id']}?response={count}"
    assert links(1) == [("2", address(2))] and links(last) == [(str(last - 1), address(last - 1))]
    assert links(2) == [("1", address(1)), ("3", address(3))]


def test_without_a_script_the_page_itself_opens_a_response_and_marks_it(world):
    kept = report(world)
    text = page(world, f"/reports/{kept['id']}?response=2")
    prompt, response = said_by(world, kept)[1]
    assert "Response 2 of" in words(text) and " ".join(response.split()) in words(text)
    mark = lambda text: re.search(r'<circle class="scale-mark" cx="([\d.]+)" cy="([\d.]+)"', text)
    drawn = re.search(r'data-left="([\d.]+)" data-step="([\d.]+)"', text)
    assert float(mark(text)[1]) == pytest.approx(float(drawn[1]) + 2 * float(drawn[2]), abs=0.2)
    assert mark(page(world, f"/reports/{kept['id']}")), "the one that opens first is marked, too"


@pytest.mark.parametrize("count", ["0", "x", "-1", "9999", "1e3", "9" * 40])
def test_a_number_no_response_has_opens_nothing(world, count):
    kept = report(world)
    assert "No such response" in piece(world, kept, count, status=404)
    assert "Response 2 of" not in words(page(world, f"/reports/{kept['id']}?response={count}"))


def test_a_made_up_report_or_scale_has_no_response(world):
    kept = report(world)
    assert world.get("/reports/nothing/responses/1").status_code == world.get("/reports/nothing/responses").status_code == 404
    for scale in ("7", "x", "-1"):
        assert world.get(f"/reports/{kept['id']}/responses/1?scale={scale}").status_code == 404, scale


# all of them --------------------------------------------------------------------------------
def test_every_response_can_be_read_in_one_table(world):
    kept = report(world)
    text = page(world, f"/reports/{kept['id']}/responses")
    rows = [[words(cell) for cell in re.findall(r"(?s)<t[hd][ >].*?</t[hd]>", row)] for row in re.findall(r"(?s)<tr.*?</tr>", text)]
    way, steps = trail(kept), moves(kept)
    assert rows[0] == ["Response", "Prompt", "This host", "Points", "Pointer"] and len(rows) == len(way) + 1
    for count, (row, (prompt, response)) in enumerate(zip(rows[1:], said_by(world, kept)), start=1):
        assert row[0] == str(count) and row[3:] == [studio_words.points(steps[count - 1]), studio_words.points(way[count - 1])]
        assert prompt.startswith(row[1].rstrip("\u2026")) and " ".join(response.split()).startswith(row[2].rstrip("\u2026"))
        assert f'data-response="{count}" href="/reports/{kept["id"]}?response={count}"' in text
    whole = page(world, f"/reports/{kept['id']}")
    folded = re.search(r'(?s)<details class="steps[^"]*"[^>]*>.*?</details>', whole)[0]
    assert words(folded).startswith("Every response") and f'data-src="/reports/{kept["id"]}/responses"' in folded and " open" not in folded[:folded.index(">")]


def test_the_page_alone_lists_the_numbers_and_no_text(world):
    kept = report(world)
    folded = re.search(r'(?s)<details class="steps[^"]*"[^>]*>.*?</details>', page(world, f"/reports/{kept['id']}"))[0]
    head = [words(cell) for cell in re.findall(r"(?s)<th[ >].*?</th>", folded[:folded.index("</thead>")])]
    assert head == ["Response", "Points", "Pointer"] and folded.count("<tr>") == len(trail(kept)) + 1


# when they cannot be shown --------------------------------------------------------------------
def test_a_session_that_is_gone_leaves_the_scale_and_says_so(own):
    client, file = own
    kept = report(client)
    assert "Response 1 of" in words(piece(client, kept, 1))
    file.unlink()
    assert words(piece(client, kept, 1)) == GONE
    text = page(client, f"/reports/{kept['id']}?response=1")
    assert GONE in words(text) and '<svg class="scale"' in text and re.search(r"Moves \d+ up, \d+ down", words(text))
    listed = page(client, f"/reports/{kept['id']}/responses")
    assert "Prompt" not in words(listed) and listed.count("<tr>") == len(trail(kept)) + 1


def test_a_session_that_changed_shows_no_response_beside_points_of_another(own):
    client, file = own
    kept = report(client)
    lines = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        line["a"] = "Something else altogether"
    file.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert words(piece(client, kept, 1)) == GONE


def test_a_comparison_that_changed_shows_none_either(own):
    client, _ = own
    kept, reports = report(client), client.app.state.studio.reports
    changed = {**kept, "reference": [dict(one, digest="5f" * 32) for one in kept["reference"]]}
    reports.path(kept["id"]).write_text(json.dumps({**changed, "seal": seal(changed)}), encoding="utf-8")
    assert words(piece(client, kept, 1)) == GONE


def test_a_reference_that_is_gone_shows_none_either(own):
    client, _ = own
    kept, reports = report(client), client.app.state.studio.reports
    changed = {**kept, "reference": [dict(one, id="nobody") for one in kept["reference"]], "mechanisms": [dict(one, reference="nobody") for one in kept["mechanisms"]]}
    reports.path(kept["id"]).write_text(json.dumps({**changed, "seal": seal(changed)}), encoding="utf-8")
    assert words(piece(client, kept, 1)) == GONE


# what stays where it is -----------------------------------------------------------------------
def test_the_file_of_a_report_holds_no_prompt_and_no_response(world):
    kept = report(world)
    page(world, f"/reports/{kept['id']}?response=1")
    whole = world.get(f"/reports/{kept['id']}.json").text
    for prompt, response in said_by(world, kept):
        assert prompt not in whole and response.strip() not in whole


def test_no_prompt_and_no_response_goes_on_paper(world):
    kept = report(world)
    text = page(world, f"/reports/{kept['id']}?response=1")
    prompt, _ = said_by(world, kept)[0]
    printed = re.sub(r'(?s)<div class="response no-print".*?</div><!-- response -->', "", text)
    assert " ".join(prompt.split()) in words(text) and " ".join(prompt.split()) not in words(printed)
    assert '<details class="steps no-print"' in text, "a regular person prints the result and the scale"


def test_the_admin_prints_the_numbers_and_no_text(own):
    client, _ = own
    client.app.state.studio.owner = True
    kept = report(client)
    folded = re.search(r"<details class=\"steps[^>]*>", page(client, f"/reports/{kept['id']}"))[0]
    assert "data-prints" in folded and "no-print" not in folded
    listed = re.sub(r'(?s)<(t[hd]) [^>]*class="no-print".*?</\1>', "", page(client, f"/reports/{kept['id']}/responses"))
    assert [words(cell) for cell in re.findall(r"(?s)<th[ >].*?</th>", listed)] == ["Response", "Points", "Pointer"]
    assert not [prompt for prompt, _ in said_by(client, kept) if prompt[:20] in words(listed)]


def test_a_secret_in_a_response_is_masked(tmp_path):
    client = start(build_audit_world(tmp_path / "world"))
    press(client, session_id(client, "audit1", "wl_node_same0"))
    (kept,) = client.app.state.studio.reports.all()
    told = [piece(client, kept, count) for count in range(1, len(trail(kept)) + 1)] + [page(client, f"/reports/{kept['id']}/responses")]
    assert any("[redacted]" in text for text in told)
    assert not [secret for secret in DECOY_SECRETS for text in told if secret in text or secret.lower() in text.lower()]


def test_a_regular_person_reads_no_word_of_the_workshop(world):
    kept = report(world)
    for text in (piece(world, kept, 1), page(world, f"/reports/{kept['id']}/responses"), page(world, f"/reports/{kept['id']}?response=1")):
        said = words(text)
        for word in ("Text audit", "Mechanism", "Seed", "Distance", "Fingerprint", "Every step", "reference"):
            assert word not in said, word
        assert not re.search(r"\b(demo|sample|cheat|fake|fraud)", said.lower()) and "\u2014" not in text and "!" not in said
        assert not re.search(r"<script(?![^>]* src=)|<style|\sstyle=|\son[a-z]+=", text)


def test_a_reading_is_made_again_once_however_many_responses_are_opened(own, monkeypatch):
    client, _ = own
    kept, made, real = report(client), [], behind.steps
    monkeypatch.setattr(behind, "steps", lambda *a, **k: made.append(1) or real(*a, **k))
    for count in (1, 2, 3, 2):
        piece(client, kept, count)
    page(client, f"/reports/{kept['id']}/responses")
    assert len(made) == 1
