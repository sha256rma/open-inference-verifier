"""The Attack page. A verified session, one attack on a mechanism that judged it, and what the mechanism makes of honest and attacked sessions."""
import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

from conftest import build_audit_world, line, press, write_jsonl
from helpers import EVERY, QUESTIONS, Maker, make_reference
from oiv import attack, authentication, evidence
from oiv.references import folder
from oiv.sessions.probe_runs import load_turns
from oiv.studio.pages import attack as page_module
from studio_kit import page, session_id, start, words

TEXT, TOKENS, FIRST = "text-audit:text-audit", "token-count:token-count", "first-token:first-token"
LINES = ["10", "15", "20", "25", "30", "40"]
NOTE = "What a host reports about itself decides nothing, so this mark changes no outcome."
NO_LINE = "Set the line between 10 and 40 points."
PARTS = "OIV found no honest run to use. It took these sessions from the reference itself and compares each with the rest of it."


def answered_by_another(root, name="delta", count=16, questions=None):
    """One more past session, in which another model answered the same questions."""
    write_jsonl(root / "direct" / f"{name}.jsonl", [
        {**line(a.question, a.text, ts=1_800_900_000.0 + i, provider="Delta", pt=a.prompt_tokens, first=a.first_token), "model": "vendor/model-z"}
        for i, a in enumerate(Maker(tilt=0.3, prompt_tokens=15, taste=2).answers(count, seed=900, questions=questions))])


def with_another_model(root, wide=False):
    """Five questions are enough for a note. The scale reaches a line in a wide world only."""
    build_audit_world(root, wide=wide)
    answered_by_another(root, questions=EVERY if wide else None)
    return root


def studio_of(client):
    return client.app.state.studio


def verified(client, route="wl_node_same1"):
    """The address of a report on one session, made by pressing the button on its page."""
    press(client, session_id(client, "audit1", route))
    return studio_of(client).reports.all()[0]["id"]


def other_model(client):
    (session,) = [s for s in studio_of(client).workspace.sessions if s.claimed_model == "vendor/model-z"]
    return f"session:{session.id}"


def send(client, **fields):
    answer = client.post("/attack", data=fields, follow_redirects=False)
    assert answer.status_code == 303, answer.text
    return answer.headers["location"]


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    """A studio with one report, in which no other model answered the questions."""
    client = start(build_audit_world(tmp_path_factory.mktemp("plain")), admin=True)
    return client, verified(client)


@pytest.fixture(scope="module")
def attacked(tmp_path_factory):
    """A studio in which another model's answers took the place of every answer, once for each note."""
    client = start(with_another_model(tmp_path_factory.mktemp("attacked")), admin=True)
    report = verified(client)
    return client, report, {on: send(client, report=report, on=on, how="other", other=other_model(client), do="run") for on in (TOKENS, FIRST)}


@pytest.fixture(scope="module")
def wide(tmp_path_factory):
    """A studio over a wide world, in which another model's answers took the place of every answer and the scale read the sessions."""
    client = start(with_another_model(tmp_path_factory.mktemp("wide"), wide=True), admin=True)
    report = verified(client)
    return client, report, send(client, report=report, on=TEXT, how="other", other=other_model(client), do="run")


@pytest.fixture
def own(tmp_path):
    client = start(with_another_model(tmp_path / "world"), admin=True)
    return client, verified(client)


@pytest.fixture
def few(monkeypatch):
    """Twelve sessions of each kind, where a test reads them more than once and counts none of them."""
    monkeypatch.setattr(attack, "SESSIONS", 12)


def dots(text, lane):
    return re.findall(rf'<circle[^>]*data-lane="{lane}"[^>]*>', text)


def count(text, lane):
    return int(re.search(rf'data-count="{lane}">(\d+)<', text).group(1))


def in_use(text):
    """True when the page says that the mark under the slider is the one a verification uses."""
    return re.search(r'<p class="in-use soft"( hidden)?>You use this mark\.</p>', text).group(1) is None


def verdict(text):
    (shown,) = re.findall(r'(?s)<div class="verdict"[^>]*data-verdict="(\w+)"(?![^>]*hidden)[^>]*>', text)
    return shown


def table(text):
    """What the table says for each line: how the sessions of each kind end, how many answers half of the readings
    needed at most and how many the longest took."""
    found = {}
    for name, row in re.findall(r'(?s)<tr[^>]* data-line="([^"]+)"[^>]*>(.*?)</tr>', text):
        found[name] = {"honest": {}, "attacked": {}}
        for side, kind, most, number in re.findall(r'<td class="number" data-side="(\w+)" data-ends="(\w+)"(?: data-most="(\d+)")?>(\d+)', row):
            found[name][side].update({kind: int(number)} | ({"most": int(most)} if most else {}))
    return found


def line_in_use(text):
    """The line the table marks as the one a verification reads up to. Its button is the one that is pressed in."""
    (marked,) = re.findall(r'<tr[^>]* data-line="([^"]+)" aria-current="true">', text)
    (pressed,) = re.findall(r'name="line" value="([^"]+)" checked', text)
    assert marked == pressed and len(re.findall(r'<span class="tag">In use</span>', text)) == 1
    return marked


def scale_of(report):
    return next(part for part in report["mechanisms"] if part["method"] == "text-audit")


# which session ----------------------------------------------------------------------------
def test_without_a_verified_session_the_page_leads_to_the_sessions(tmp_path):
    text = page(start(build_audit_world(tmp_path / "world"), admin=True), "/attack")
    assert "Verify a session first" in words(text) and re.search(r'<a class="button main" href="/">', text)


def test_verified_sessions_are_there_to_pick_from(plain):
    client, report = plain
    text = page(client, "/attack")
    assert "Find out if a mechanism is too strict or too loose. Pick a verified session to start from." in words(text)
    card = re.search(rf'(?s)<a class="pick" href="/attack\?report={report}".*?</a>', text).group(0)
    assert "Maker" in words(card) and "model-x" in words(card) and re.search(r"\d\d:\d\d", words(card)) and "data-outcome" in card


def test_the_attack_button_of_a_mechanism_leads_to_its_reports_with_it_chosen(attacked):
    client, report, _ = attacked
    text = page(client, "/attack?mechanism=token-count")
    assert re.search(rf'<a class="pick" href="/attack\?report={report}&amp;mechanism=token-count"', text)
    chosen = page(client, f"/attack?report={report}&mechanism=token-count")
    assert re.search(rf'value="{TOKENS}" checked', chosen) and not re.search(rf'value="{TEXT}" checked', chosen)
    assert re.search(rf'value="{FIRST}" checked', page(client, f"/attack?report={report}&mechanism=first-token"))
    assert '<a class="pick"' not in page(client, "/attack?mechanism=nobody")


def test_a_report_that_is_gone_is_not_found(plain):
    assert "No report with that address" in words(page(plain[0], "/attack?report=20260101-000000-abcdef", status=404))


def test_a_report_of_another_kind_is_passed_over(own):
    """A session can be verified in a way that has neither a line nor a mark to move."""
    client, report = own
    reports = studio_of(client).reports
    made = reports.save({**reports.load(report), "mechanisms": [{"name": "Proof", "outcome": "match"}], "reference": None})
    assert f"report={made}" not in page(client, "/attack")
    assert "This report holds nothing to attack" in words(page(client, f"/attack?report={made}"))
    assert client.post("/attack", data={"report": made, "do": "run"}, follow_redirects=False).status_code == 404


def asked_run(studio, session, lines=12):
    """The answers of a host that was asked for a verification, which lie in a run of their own."""
    place = studio.home.place("runs", "made")
    place.mkdir(parents=True)
    kept = session.path.read_text(encoding="utf-8").splitlines(keepends=True)[:lines]
    (place / "answers.jsonl").write_text("".join(kept), encoding="utf-8")
    (place / "questions.json").write_text(session.questions.read_text(encoding="utf-8"), encoding="utf-8")
    return {"run": "made"}


def target_of(studio, stored, key):
    return next(one for one in page_module.targets(stored, studio.library) if one.key == key)


def test_an_attacked_session_is_as_long_as_the_one_that_was_verified(own, monkeypatch):
    client, report = own
    studio, opened, real = studio_of(client), [], page_module.load_turns
    stored = studio.reports.load(report)
    session, note, scale = studio.workspace.session(stored["session"]["id"]), target_of(studio, stored, TOKENS), target_of(studio, stored, TEXT)
    monkeypatch.setattr(page_module, "load_turns", lambda one: opened.append(one.kind) or real(one))
    for target in (note, scale):
        assert sum(page_module.length_of(studio.library, session, stored, target).values()) == session.ok
    assert opened == ["probe-run"] * 2
    # A session of another kind holds no answers to a reference's questions. What a note read lies in the run its host was asked in.
    other, asked = replace(session, kind="opencode"), {**stored, "asked": asked_run(studio, session)}
    assert sum(page_module.length_of(studio.library, other, asked, note).values()) == 12
    assert sum(page_module.length_of(studio.library, None, asked, note).values()) == 12
    for held in (other, replace(session, kind="proof"), None):
        assert page_module.length_of(studio.library, held, stored, note) is None and page_module.length_of(studio.library, held, stored, scale) is None
    assert opened == ["probe-run"] * 2, "the file of another kind of session is never read as if it held responses"


def test_an_attack_on_the_result_of_an_authentication_holds_as_many_responses_as_the_buyer_sent(own, monkeypatch):
    client, report = own
    studio = studio_of(client)
    stored = studio.reports.load(report)
    session, note, scale = studio.workspace.session(stored["session"]["id"]), target_of(studio, stored, TOKENS), target_of(studio, stored, TEXT)
    requests = authentication.Authentications(studio.home)
    kept = requests.open(session, "Alpha", *authentication.sending(session, load_turns(session), set(), range(12)))
    sent = {**stored, "authentication": {"id": kept, "record": [], "held_back": None}}
    monkeypatch.setattr(page_module, "load_turns", lambda one: pytest.fail("the session holds more than the buyer sent"))
    for target in (note, scale):
        assert sum(page_module.length_of(studio.library, session, sent, target).values()) == 12 < session.ok
    requests.forget(kept)
    for odd in (sent, {**stored, "authentication": {}}, {**stored, "authentication": {"id": 7}}):
        assert page_module.length_of(studio.library, session, odd, scale) is None, "nobody knows how many it held"


def test_for_the_scale_a_host_that_was_asked_gives_sessions_as_long_as_it_is_asked_at_most(own):
    """The scale stops the asking as soon as it has enough, so the few answers that came say little about how far it could have read."""
    client, report = own
    studio = studio_of(client)
    stored = studio.reports.load(report)
    asked = {**stored, "session": None, "asked": asked_run(studio, studio.workspace.session(stored["session"]["id"]))}
    length = page_module.length_of(studio.library, None, asked, target_of(studio, stored, TEXT))
    # The reference holds 40 answers to each question, and the scale reads a host for a part of that.
    assert length == {question: 40 // evidence.HOST_PART for question in QUESTIONS} and sum(length.values()) > 12


def test_a_session_of_another_kind_is_never_opened_for_its_answers(own, monkeypatch):
    studio = studio_of(own[0])
    now = SimpleNamespace(library=studio.now().library, workspace=SimpleNamespace(
        sessions=[replace(one, kind="opencode") for one in studio.workspace.sessions]))
    monkeypatch.setattr(page_module, "load_turns", lambda one: pytest.fail(f"{one.route} was opened"))
    info = now.library.info(page_module.targets(studio.reports.load(own[1]), now.library)[0].reference)
    assert page_module.others(now, page_module.Asked(), info.model, set(info.questions)) == []


def test_a_report_on_a_host_that_was_asked_live_can_be_attacked(own):
    client, report = own
    studio = studio_of(client)
    stored = studio.reports.load(report)
    asked = asked_run(studio, studio.workspace.session(stored["session"]["id"]), 80)
    made = studio.reports.save({**stored, "session": None, "kind": "live", "asked": asked})
    text = page(client, send(client, report=made, on=TOKENS, how="other", other=other_model(client), do="run"))
    assert len(dots(text, "honest")) == len(dots(text, "attacked")) == attack.SESSIONS
    rows = table(page(client, send(client, report=made, on=TEXT, how="other", other=other_model(client), do="run")))
    assert list(rows) == LINES and all(sum(rows[name][side][kind] for kind in ("match", "differs", "unclear")) == 100 for name in LINES for side in rows[name])


def test_a_mechanism_is_attacked_with_the_reference_it_was_judged_with(own):
    """A source can have two references for one model, and the report says which one each mechanism used."""
    client, report = own
    studio = studio_of(client)
    stored, library = studio.reports.load(report), studio.now().library
    parts = [{**part, "reference": "the-other-one"} for part in stored["mechanisms"]]
    assert {one.reference for one in page_module.targets({**stored, "mechanisms": parts}, library)} == {"the-other-one"}
    older = [{key: value for key, value in part.items() if key != "reference"} for part in stored["mechanisms"]]
    assert [one.reference for one in page_module.targets({**stored, "mechanisms": older}, library)] \
        == [one.reference for one in page_module.targets(stored, library)]


# the choices ------------------------------------------------------------------------------
def test_the_page_shows_nothing_before_somebody_pressed(plain, monkeypatch):
    client, report = plain
    monkeypatch.setattr(attack, "run", lambda *a, **k: pytest.fail("nobody pressed the button"))
    monkeypatch.setattr("oiv.library.load_reference", lambda *a, **k: pytest.fail("the reference was loaded before the button was pressed"))
    text = page(client, f"/attack?report={report}")
    assert re.findall(r'name="on" value="([^"]+)"', text) == [TOKENS, FIRST, TEXT]
    said = words(text)
    assert "Maker" in said and "Run the attack" in said and "honest sessions" not in said and "In use" not in said
    assert not dots(text, "honest") and "<svg class=\"field\"" not in text and "<table" not in text and 'name="line"' not in text


def test_a_mechanism_that_could_not_run_is_not_offered(own):
    client, _ = own
    press(client, session_id(client, "audit1", "wl_node_same1"), "text-audit")
    text = page(client, f"/attack?report={studio_of(client).reports.all()[0]['id']}")
    assert re.findall(r'name="on" value="([^"]+)"', text) == [TEXT]


def test_with_no_other_model_it_says_what_would_help(plain):
    client, report = plain
    text = page(client, f"/attack?report={report}")
    assert "A past session of another model with the same prompts would bring them." in words(text)
    assert re.search(r'name="how" value="other"[^>]* disabled', text) and re.search(r'name="how" value="saved" checked', text)


def test_other_answers_are_offered_by_a_plain_name(own):
    client, report = own
    text = page(client, f"/attack?report={report}")
    assert "model-z (from a past session)" in words(text) and "model-y" not in words(text), "one shared prompt is too few"
    assert re.search(r'name="how" value="other" checked', text)


def test_a_model_with_many_sessions_is_offered_once_and_one_of_them_is_read(tmp_path, monkeypatch):
    root = with_another_model(tmp_path / "world")
    for name in ("few", "fewer"):
        answered_by_another(root, name, 4)
    client = start(root, admin=True)
    report, read, real = verified(client), [], page_module.load_turns
    monkeypatch.setattr(page_module, "load_turns", lambda session: read.append(session.route) or real(session))
    text = page(client, f"/attack?report={report}")
    ((key, name),) = re.findall(r'<option value="(session:[^"]+)"[^>]*>(.*?)</option>', text)
    assert name == "model-z (from a past session)" and studio_of(client).workspace.session(key.split(":")[1]).ok == 80
    page(client, f"/attack?report={report}")
    assert sorted(read) == ["delta", "gamma"], "for each other model the session with the most responses, and that once"


def test_altered_copies_are_offered_by_kind_and_honest_ones_are_not(own):
    client, _ = own
    library = studio_of(client).library
    place = library.home.place("references", "built")
    folder.save(make_reference(honest=3), place)
    (place / "altered").mkdir(exist_ok=True)
    for name in ("4-bit--small.copy", "8-bit-memory--cache", "odd-change--thing", "honest-elsewhere--other-software"):
        write_jsonl(place / "altered" / f"{name}.jsonl", [{"q": a.question, "a": a.text, "pt": 12} for a in Maker(tilt=0.3).answers(8, seed=7)])
    mechanism = library.add("My mechanism", ["text-audit"], "built")
    press(client, session_id(client, "audit1", "wl_node_same1"), mechanism.id)
    report, on = studio_of(client).reports.all()[0]["id"], f"{mechanism.id}:text-audit"
    said = words(page(client, f"/attack?report={report}"))
    assert "4-bit copy" in said and "8-bit attention cache" in said and "Odd change" in said and "elsewhere" not in said.lower()
    text = page(client, send(client, report=report, on=on, how="copy", copy="4-bit--small.copy", do="run"))
    assert "4-bit copy in place of the real model" in words(text)
    assert "4 honest runs" in words(text), "the honest run among the copies is one more to take sessions from"
    assert all(row["attacked"]["match"] == 0 for row in table(text).values()), "no copy got through at any line"


# the scale and its line -------------------------------------------------------------------
def test_the_table_says_how_the_sessions_of_each_kind_end_at_each_line(wide):
    client, _, led = wide
    text = page(client, led)
    rows, said = table(text), words(text)
    assert list(rows) == LINES and "100 honest sessions" in said and "100 attacked sessions" in said
    assert "Text audit. Every call goes to model-z." in said and "5 honest runs" in said
    for name in LINES:
        for side in ("honest", "attacked"):
            assert sum(rows[name][side][kind] for kind in ("match", "differs", "unclear")) == 100, (name, side)
    assert "Matches" in said and "Differs" in said and "Can\u2019t tell" in said
    assert not dots(text, "honest") and "<svg class=\"field\"" not in text and 'name="at"' not in text and NOTE not in said


def test_another_model_ends_differs_at_every_line_within_a_few_answers(wide):
    client, _, led = wide
    rows = table(page(client, led))
    for name in LINES:
        assert [rows[name]["attacked"][kind] for kind in ("match", "differs", "unclear")] == [0, 100, 0], name
    assert rows["20"]["attacked"]["most"] < 20 and rows["40"]["attacked"]["most"] < 40


def test_honest_sessions_seldom_end_differs(wide):
    client, _, led = wide
    rows = table(page(client, led))
    assert [rows[name]["honest"]["differs"] for name in LINES[1:]] == [0] * 5 and rows["10"]["honest"]["differs"] <= 5
    assert all(rows[name]["honest"]["match"] >= 95 for name in LINES)


def test_a_nearer_line_takes_fewer_answers_than_a_farther_one(wide):
    client, _, led = wide
    rows = table(page(client, led))
    for side in ("honest", "attacked"):
        usual, most = ([rows[name][side][kind] for name in LINES] for kind in ("answers", "most"))
        assert usual == sorted(set(usual)) and most == sorted(most) and usual[-1] > 2 * usual[0], side
        assert all(half <= longest for half, longest in zip(usual, most))


def test_the_line_in_use_is_marked_and_no_other(wide):
    client, _, led = wide
    text = page(client, led)
    assert line_in_use(text) == "20" and re.findall(r'name="line" value="([^"]+)"', text) == LINES
    assert "Use this line" in words(text) and "Back to the usual line" not in words(text)


def test_the_line_in_use_gets_a_verdict_in_one_sentence(wide):
    client, _, led = wide
    text = page(client, led)
    assert verdict(text) == "holds" and "Holds up" in words(text)
    assert "At 20 points, 0 of 100 honest sessions end Differs and 0 of 100 attacked ones end Matches." in words(text)
    assert "No line in the table holds up" not in words(text)


def test_an_attack_that_gets_past_every_line_is_called_that(wide, few):
    client, report, _ = wide
    text = page(client, send(client, report=report, on=TEXT, how="saved", do="run"))
    assert verdict(text) == "loose" and "Too loose" in words(text)
    assert re.search(r"At 20 points, 0 of 12 honest sessions end Differs and 1[12] of 12 attacked ones end Matches\.", words(text))
    assert "No line in the table holds up against this attack. Another mechanism may see it better." in words(text)


def test_a_chart_shows_for_each_line_how_the_sessions_of_each_kind_end(wide):
    client, _, led = wide
    text = page(client, led)
    rows = table(text)
    for side in ("honest", "attacked"):
        (chart,) = re.findall(rf'(?s)<div class="ends-chart" data-side="{side}" role="img" aria-label="([^"]+)">(.*?)</div>\s*</figure>', text)
        assert chart[0] == f"How the 100 {side} sessions end at each line"
        bars = re.findall(r'(?s)<div class="ends-bar" data-line="([^"]+)"[^>]*>(.*?)</div>', chart[1])
        assert [name for name, _ in bars] == LINES
        for name, bar in bars:
            drawn = {kind: int(count) for kind, count in re.findall(r'<rect class="ends-(\w+)" data-count="(\d+)"', bar)}
            assert drawn == {kind: rows[name][side][kind] for kind in ("match", "unclear", "differs") if rows[name][side][kind]}, (side, name)
            tall = [float(height) for height in re.findall(r' height="([\d.]+)"/>', bar)]
            assert 100 - 2 * len(tall) <= sum(tall) <= 100, "the parts of a bar fill it, with a gap between two of them"
    assert len(re.findall(r'<div class="ends-bar" data-line="20" aria-current="true">', text)) == 2, "the line in use is marked under both charts"
    said = words(text)
    assert said.count("Each bar shows one line, in points.") == 1
    heads = re.findall(r'<th scope="col" class="number"><span class="ends-dot" data-ends="(\w+)" title="([^"]+)"></span><span class="hidden-text">([^<]+)</span></th>', text)
    assert heads == [("match", "Matches", "Matches"), ("differs", "Differs", "Differs"), ("unclear", "Can\u2019t tell", "Can\u2019t tell")] * 2, \
        "a column of the table is headed by the dot the chart uses, and by the word for a reader who cannot see it"


def test_a_line_is_saved_and_the_next_verification_reads_up_to_it(wide):
    client, report, led = wide
    studio, run = studio_of(client), re.search(r"run=(\w+)", led).group(1)
    usual = scale_of(studio.reports.load(report))
    try:
        after = page(client, send(client, report=report, run=run, line="30", do="save"))
        assert studio.library.home.settings()["marks"] == {"text-audit": {"text-audit": 30.0}}
        assert line_in_use(after) == "30" and "Back to the usual line" in words(after) and "Usual" in words(after)
        assert table(after) == table(page(client, led)), "a line changes what is in use and nothing that was counted"
        far = scale_of(studio.reports.load(verified(client)))
        assert far["mark"] == 30.0 and far["outcome"] == "match" and far["value"] >= 30.0 and far["answers"] > usual["answers"]
        send(client, report=report, run=run, line="10", do="save")
        near = scale_of(studio.reports.load(verified(client)))
        assert near["mark"] == 10.0 and near["answers"] < usual["answers"]
        back = page(client, send(client, report=report, run=run, do="usual"))
        assert "marks" not in studio.library.home.settings() and line_in_use(back) == "20" and "Back to the usual line" not in words(back)
        send(client, report=report, run=run, line="20", do="save")
        assert "marks" not in studio.library.home.settings(), "the usual line is kept as no line of ones own"
    finally:
        studio.library.set_mark("text-audit", "text-audit", None)
    assert scale_of(studio.reports.load(verified(client)))["detail"] == usual["detail"]


@pytest.mark.parametrize("asked", ["55", "5", "9.99", "-20", "nan", "inf", "twenty", ""])
def test_a_line_outside_the_scale_is_refused_with_a_sentence(wide, asked):
    client, report, led = wide
    answer = client.post("/attack", data={"report": report, "run": re.search(r"run=(\w+)", led).group(1), "line": asked, "do": "save"}, follow_redirects=False)
    assert answer.status_code == 400 and NO_LINE in words(answer.text) and re.search(r'<div class="trouble" role="alert">', answer.text)
    assert line_in_use(answer.text) == "20" and table(answer.text) == table(page(client, led))
    assert "marks" not in studio_of(client).library.home.settings() and NO_LINE not in words(page(client, led))


def test_a_line_between_the_ones_in_the_table_is_shown_among_them_while_it_is_in_use(wide):
    """The table holds a few lines. Somebody can keep any other one the scale can have, in the settings or with a form of their own."""
    client, report, led = wide
    studio = studio_of(client)
    try:
        after = page(client, send(client, report=report, run=re.search(r"run=(\w+)", led).group(1), line="17.5", do="save"))
        assert studio.library.home.settings()["marks"] == {"text-audit": {"text-audit": 17.5}}
        rows = table(after)
        assert list(rows) == ["10", "15", "17.5", "20", "25", "30", "40"] and line_in_use(after) == "17.5"
        assert rows["15"]["honest"]["answers"] <= rows["17.5"]["honest"]["answers"] <= rows["20"]["honest"]["answers"]
    finally:
        studio.library.set_mark("text-audit", "text-audit", None)


def test_the_same_press_shows_the_same_table_twice(wide, few):
    client, report, _ = wide
    first, second = (send(client, report=report, on=TEXT, how="some", other=other_model(client), share="40", do="run") for _ in range(2))
    assert first != second and table(page(client, first)) == table(page(client, second))
    assert "12 honest sessions" in words(page(client, first)) and "40% of the calls go to model-z" in words(page(client, first))


def test_a_few_swapped_calls_get_through_where_many_do_not(wide, few):
    client, report, _ = wide
    some, many = (table(page(client, send(client, report=report, on=TEXT, how="some", other=other_model(client), share=share, do="run")))["20"]["attacked"]
                  for share in ("10", "60"))
    assert (many["match"], many["differs"]) == (0, 12) and some["match"] > 3 and some["answers"] > many["answers"]


def test_a_saved_answer_gets_past_the_scale(wide, few):
    """Each saved answer is one the real model gave, and the scale takes every answer by itself."""
    client, report, _ = wide
    text = page(client, send(client, report=report, on=TEXT, how="saved", do="run"))
    assert "The host repeats a saved response" in words(text) and table(text)["20"]["attacked"]["match"] >= 11


def test_a_share_of_the_calls_can_be_swapped(own):
    client, report = own
    text = page(client, send(client, report=report, on=TEXT, how="some", other=other_model(client), share="12", do="run"))
    assert "12% of the calls go to model-z" in words(text) and re.search(r'name="share"[^>]*value="12"', text)
    # Five questions hold too little to reach the farthest line, so every reading there runs out of answers.
    ran_out = {"match": 0, "differs": 0, "unclear": 100, "answers": 40, "most": 40}
    assert table(text)["40"] == {"honest": ran_out, "attacked": ran_out}


def test_no_line_is_offered_while_the_sessions_are_still_read(own, monkeypatch):
    client, report = own
    seen = []

    def slowly(judge, method, other, share, told, **more):
        told(attack.Found(((1.0, 2.5),), ((-6.0,),), 4))
        seen.append(page(client, f"/attack?report={report}&run={studio_of(client).jobs.busy()[0].id}"))
        return attack.Found(((1.0, 2.5),), ((-6.0,),), 4)

    monkeypatch.setattr(attack, "run", slowly)
    send(client, report=report, on=TEXT, how="other", other=other_model(client), do="run")
    (text,) = seen
    assert "data-live" in text and "2 of 200" in words(text) and "Text audit. Every call goes to model-z." in words(text)
    assert "<table" not in text and 'name="line"' not in text and "Use this line" not in words(text)


@pytest.mark.parametrize("on, found", [(TEXT, attack.Found(((1.0, 21.0),), ((-25.0,),), 0)), (FIRST, attack.Found((0.4,), (90.0,), 0))])
def test_sessions_that_are_parts_of_the_reference_are_called_that(own, monkeypatch, on, found):
    """A reference built in the studio holds one honest run at most, and a note may need that one for its own mark."""
    client, report = own
    monkeypatch.setattr(attack, "run", lambda *given, **more: found)
    said = words(page(client, send(client, report=report, on=on, how="other", other=other_model(client), do="run")))
    assert PARTS + " The model gave all these responses at the same time, so they show nothing that changes over time." in said and "honest runs" not in said


# a note and its mark ------------------------------------------------------------------------
@pytest.mark.parametrize("on", [TOKENS, FIRST])
def test_the_result_of_a_note_shows_both_kinds_the_session_and_the_mark(attacked, on):
    client, report, led = attacked
    text = page(client, led[on])
    assert len(dots(text, "honest")) == len(dots(text, "attacked")) == 100 and "data-live" not in text
    assert len(re.findall(r'class="session-dot"', text)) == 1 and len(re.findall(r'<line class="mark-line"', text)) == 1
    said = words(text)
    assert "of 100 honest sessions would come out not the same" in said and "of 100 attacked sessions would come out the same" in said
    if on == TOKENS:
        assert "How many prompts the host may count differently and still come out the same." in said
    assert count(text, "attacked") == 0 and re.search(r'<svg class="field" role="img" aria-label="[^"]{40,}"', text)
    assert "Every call goes to model-z" in said and "<table" not in text
    assert re.findall(r'<text class="side-word"[^>]*>([^<]+)</text>', text) == ["Same", "Not the same"]


@pytest.mark.parametrize("on", [TOKENS, FIRST])
def test_a_note_says_that_it_decides_nothing(attacked, on):
    client, _, led = attacked
    assert NOTE in words(page(client, led[on]))


def test_the_counts_are_what_the_mark_makes_of_the_values(attacked):
    client, _, led = attacked
    base = page(client, led[FIRST])
    values = {lane: [float(re.search(r'data-value="([^"]+)"', dot).group(1)) for dot in dots(base, lane)] for lane in ("honest", "attacked")}
    stops = json.loads(re.search(r"data-stops='([^']+)'", base).group(1).replace("&#34;", '"'))
    assert 3.0 in [mark for mark, _ in stops] and stops == sorted(stops)
    for at in (0, len(stops) // 3, len(stops) - 1):
        text, mark = page(client, f"{led[FIRST]}&at={at}"), stops[at][0]
        assert count(text, "honest") == attack.flagged(values["honest"], mark) and count(text, "attacked") == attack.through(values["attacked"], mark)
        assert verdict(text) == attack.verdict(values["honest"], values["attacked"], mark)
        assert sum("data-wrong" in dot for dot in dots(text, "honest")) == count(text, "honest")
        too_many = 100 * count(text, "attacked") > attack.ALLOWED * 100
        assert re.search(r'data-tile="attacked" data-outcome="(\w+)"', text).group(1) == ("differs" if too_many else "match")
    assert "No mark brings" not in words(base) and "Move the mark to the left." in words(base)
    assert verdict(page(client, f"{led[FIRST]}&at=0")) == "strict" and verdict(page(client, f"{led[FIRST]}&at={len(stops) - 1}")) == "loose"


def test_the_token_count_moves_in_whole_questions(attacked):
    client, _, led = attacked
    text = page(client, led[TOKENS])
    assert [mark for mark, _ in json.loads(re.search(r"data-stops='([^']+)'", text).group(1).replace("&#34;", '"'))] == [0, 1, 2, 3, 4, 5]
    assert verdict(text) == "holds" and "Holds up" in words(text)


def test_an_attack_the_note_does_not_see_is_said_in_words(own):
    client, report = own
    text = page(client, send(client, report=report, on=TOKENS, how="saved", do="run"))
    assert verdict(text) == "loose" and count(text, "attacked") == 100
    assert "No mark brings both counts down to 5. Another mechanism may see this attack better." in words(text) and "Move the mark" not in words(text)


def test_a_mark_is_saved_and_the_next_verification_uses_it(own):
    client, report = own
    led = send(client, report=report, on=FIRST, how="other", other=other_model(client), do="run")
    text, run = page(client, led), re.search(r"run=(\w+)", led).group(1)
    stops = json.loads(re.search(r"data-stops='([^']+)'", text).group(1).replace("&#34;", '"'))
    at = next(i for i, (mark, _) in enumerate(stops) if mark > 6)
    assert in_use(text) and re.search(r"data-usual=\"\d+\" hidden>", text) and not in_use(page(client, f"{led}&at={at}"))
    after = page(client, send(client, report=report, run=run, at=at, do="save"))
    assert studio_of(client).library.home.settings()["marks"] == {"first-token": {"first-token": stops[at][0]}}
    assert re.search(rf'name="at"[^>]*value="{at}"', after) and in_use(after)
    assert "Usually 3.00" in words(after) and "Back to the usual mark" in words(after)
    again = studio_of(client).reports.load(verified(client))
    found = next(p for p in again["mechanisms"] if p["method"] == "first-token")
    assert found["mark"] == pytest.approx(stops[at][0] * found["detail"]["largest_baseline"]) and found["outcome"] == "same"
    assert scale_of(again)["mark"] == 20.0, "the mark of a note is no line of the scale"
    back = page(client, send(client, report=report, run=run, at=at, do="usual"))
    assert "marks" not in studio_of(client).library.home.settings()
    assert re.search(rf'name="at"[^>]*value="{[mark for mark, _ in stops].index(3.0)}"', back) and in_use(back)
    assert "Back to the usual mark" not in words(back)


def test_without_the_script_the_slider_is_sent_and_counted_again(own):
    client, report = own
    led = send(client, report=report, on=TOKENS, how="other", other=other_model(client), do="run")
    text, run = page(client, led), re.search(r"run=(\w+)", led).group(1)
    assert re.search(r'(?s)<noscript>.*?name="do" value="count".*?</noscript>', text)
    moved = send(client, report=report, run=run, at=5, do="count")
    assert moved.endswith("&at=5") and count(page(client, moved), "attacked") == 100
    assert "marks" not in studio_of(client).library.home.settings(), "looking saves nothing"


# while it runs, and when it cannot ----------------------------------------------------------
def test_the_dots_of_a_note_land_while_it_runs(own, monkeypatch):
    client, report = own
    seen = []

    def slowly(judge, method, other, share, told, **more):
        told(attack.Found((0.1, 0.4), (90.0,), 4))
        seen.append(page(client, f"/attack?report={report}&run={studio_of(client).jobs.busy()[0].id}"))
        return attack.Found((0.1, 0.4), (90.0,), 4)

    monkeypatch.setattr(attack, "run", slowly)
    send(client, report=report, on=FIRST, how="other", other=other_model(client), do="run")
    (text,) = seen
    assert "data-live" in text and len(dots(text, "honest")) == 2 and len(dots(text, "attacked")) == 1
    assert "3 of 200" in words(text) and 'name="at"' not in text and "would end" not in words(text)


def test_an_attack_that_cannot_run_says_why(own):
    client, report = own
    path = studio_of(client).workspace.session(other_model(client).split(":")[1]).path
    path.write_text("".join(re.sub(r', "lp": .*\]\]\]', "", kept) for kept in path.read_text().splitlines(keepends=True)))
    text = page(client, send(client, report=report, on=FIRST, how="other", other=other_model(client), do="run"))
    assert "These responses hold no token probabilities, so this mechanism cannot see them." in words(text)
    assert "Run the attack" in words(text) and not dots(text, "honest")


def test_choices_that_do_not_exist_start_nothing(own):
    client, report = own
    for wrong in ({"on": "nothing"}, {"on": TEXT, "how": "magic"}, {"on": TEXT, "how": "other", "other": "session:gone"},
                  {"on": TEXT, "how": "copy", "copy": "../x"}):
        assert "run=" not in send(client, report=report, do="run", **wrong), wrong
    assert not studio_of(client).jobs._jobs or all(job.kind != "attack" for job in studio_of(client).jobs._jobs.values())
    assert client.post("/attack", data={"report": "gone", "do": "run"}, follow_redirects=False).status_code == 404
    for odd in ("&at=x", "&at=-4", "&at=99999", "&run=gone", "&share=x", "&line=99"):
        assert page(client, f"/attack?report={report}{odd}")
    for odd in ({"do": "save", "line": "30"}, {"do": "save", "line": "30", "run": "gone"}, {"do": "usual", "run": "gone"}):
        assert "run=" not in send(client, report=report, **odd), odd
    assert "marks" not in studio_of(client).library.home.settings(), "a line is kept from the table of an attack that ran, and from nowhere else"


# how it is written ------------------------------------------------------------------------
def test_the_words_are_plain_and_nothing_is_inline(attacked, wide):
    client, report, led = attacked
    pages = [page(client, address) for address in ("/attack", f"/attack?report={report}", *led.values())]
    pages.append(page(wide[0], wide[2]))
    for text in pages:
        assert " style=" not in text and "onclick" not in text and not re.search(r"<script(?![^>]*src=)", text)
        said = words(text).lower()
        for word in ("sample", "z-score", "bootstrap", "false positive", "cheat", "\u2014", "demo", "whether", "!"):
            assert word not in said, word
