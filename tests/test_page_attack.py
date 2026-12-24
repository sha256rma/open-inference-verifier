"""The Attack page. A verified session, one attack on a mechanism that judged it, and the mark between honest and attacked sessions."""
import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

from conftest import build_audit_world, line, press, write_jsonl
from helpers import Maker, make_reference
from oiv import attack
from oiv.references import folder
from oiv.studio.pages import attack as page_module
from studio_kit import page, session_id, start, words

TEXT, TOKENS, FIRST = "text-audit:text-audit", "token-count:token-count", "first-token:first-token"


def answered_by_another(root, name="delta", count=16):
    """One more past session, in which another model answered the same questions."""
    write_jsonl(root / "direct" / f"{name}.jsonl", [
        {**line(a.question, a.text, ts=1_800_900_000.0 + i, provider="Delta", pt=a.prompt_tokens, first=a.first_token), "model": "vendor/model-z"}
        for i, a in enumerate(Maker(tilt=0.3, prompt_tokens=15).answers(count, seed=900))])


def with_another_model(root):
    build_audit_world(root)
    answered_by_another(root)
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
    client = start(build_audit_world(tmp_path_factory.mktemp("plain")))
    return client, verified(client)


@pytest.fixture(scope="module")
def attacked(tmp_path_factory):
    """A studio in which another model's answers took the place of every answer, once for each mechanism."""
    client = start(with_another_model(tmp_path_factory.mktemp("attacked")))
    report = verified(client)
    return client, report, {on: send(client, report=report, on=on, how="other", other=other_model(client), do="run") for on in (TEXT, TOKENS, FIRST)}


@pytest.fixture
def own(tmp_path):
    client = start(with_another_model(tmp_path / "world"))
    return client, verified(client)


def dots(text, lane):
    return re.findall(rf'<circle[^>]*data-lane="{lane}"[^>]*>', text)


def count(text, lane):
    return int(re.search(rf'data-count="{lane}">(\d+)<', text).group(1))


def in_use(text):
    """True when the page says that the mark under the slider is the one a verification uses."""
    return re.search(r'<p class="in-use soft"( hidden)?>This mark is in use\.</p>', text).group(1) is None


def verdict(text):
    (shown,) = re.findall(r'(?s)<div class="verdict"[^>]*data-verdict="(\w+)"(?![^>]*hidden)[^>]*>', text)
    return shown


# which session ----------------------------------------------------------------------------
def test_without_a_verified_session_the_page_leads_to_the_sessions(tmp_path):
    text = page(start(build_audit_world(tmp_path / "world")), "/attack")
    assert "Verify a session first" in words(text) and re.search(r'<a class="button main" href="/">', text)


def test_verified_sessions_are_there_to_pick_from(plain):
    client, report = plain
    text = page(client, "/attack")
    card = re.search(rf'(?s)<a class="pick" href="/attack\?report={report}".*?</a>', text).group(0)
    assert "Maker" in words(card) and "model-x" in words(card) and re.search(r"\d\d:\d\d", words(card)) and "data-outcome" in card


def test_a_report_that_is_gone_is_not_found(plain):
    assert "No report with that address" in words(page(plain[0], "/attack?report=20260101-000000-abcdef", status=404))


def test_a_report_of_another_kind_is_passed_over(own):
    """A session can be verified in a way that has no mark to move."""
    client, report = own
    reports = studio_of(client).reports
    made = reports.save({**reports.load(report), "mechanisms": [{"name": "Proof", "outcome": "match"}], "reference": None})
    assert f"report={made}" not in page(client, "/attack")
    assert "There is nothing to attack in this report" in words(page(client, f"/attack?report={made}"))
    assert client.post("/attack", data={"report": made, "do": "run"}, follow_redirects=False).status_code == 404


def asked_run(studio, session, lines=12):
    """The answers of a host that was asked for a verification, which lie in a run of their own."""
    place = studio.home.place("runs", "made")
    place.mkdir(parents=True)
    kept = session.path.read_text(encoding="utf-8").splitlines(keepends=True)[:lines]
    (place / "answers.jsonl").write_text("".join(kept), encoding="utf-8")
    (place / "questions.json").write_text(session.questions.read_text(encoding="utf-8"), encoding="utf-8")
    return {"run": "made"}


def test_an_attacked_session_is_as_long_as_the_answers_that_were_judged(own, monkeypatch):
    client, report = own
    studio, opened, real = studio_of(client), [], page_module.load_turns
    stored = studio.reports.load(report)
    session = studio.workspace.session(stored["session"]["id"])
    monkeypatch.setattr(page_module, "load_turns", lambda one: opened.append(one.kind) or real(one))
    assert sum(page_module.length_of(studio.home, session, stored).values()) == session.ok and opened == ["probe-run"]
    # A session of another kind holds no answers to a reference's questions. What was judged lies in the run its host was asked in.
    other, asked = replace(session, kind="opencode"), {**stored, "asked": asked_run(studio, session)}
    assert sum(page_module.length_of(studio.home, other, asked).values()) == 12
    assert sum(page_module.length_of(studio.home, None, asked).values()) == 12
    for held in (other, replace(session, kind="proof"), None):
        assert page_module.length_of(studio.home, held, stored) is None
    assert opened == ["probe-run"], "the file of another kind of session is never read as if it held answers"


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
def test_the_page_offers_what_measured_something_and_computes_nothing(plain, monkeypatch):
    client, report = plain
    monkeypatch.setattr(attack, "run", lambda *a, **k: pytest.fail("nobody pressed the button"))
    monkeypatch.setattr("oiv.library.load_reference", lambda *a, **k: pytest.fail("the reference was loaded before the button was pressed"))
    text = page(client, f"/attack?report={report}")
    assert re.findall(r'name="on" value="([^"]+)"', text) == [TOKENS, FIRST, TEXT]
    said = words(text)
    assert "Maker" in said and "Run the attack" in said and "honest sessions would be flagged" not in said
    assert not dots(text, "honest") and "<svg class=\"field\"" not in text


def test_a_mechanism_that_could_not_run_is_not_offered(own):
    client, _ = own
    press(client, session_id(client, "audit1", "wl_node_same1"), "text-audit")
    text = page(client, f"/attack?report={studio_of(client).reports.all()[0]['id']}")
    assert re.findall(r'name="on" value="([^"]+)"', text) == [TEXT]


def test_with_no_other_model_it_says_what_would_help(plain):
    client, report = plain
    text = page(client, f"/attack?report={report}")
    assert "A past session of another model with the same questions would bring them." in words(text)
    assert re.search(r'name="how" value="other"[^>]* disabled', text) and re.search(r'name="how" value="saved" checked', text)


def test_other_answers_are_offered_by_a_plain_name(own):
    client, report = own
    text = page(client, f"/attack?report={report}")
    assert "model-z (from a past session)" in words(text) and "model-y" not in words(text), "one shared question is too few"
    assert re.search(r'name="how" value="other" checked', text)


def test_a_model_with_many_sessions_is_offered_once_and_one_of_them_is_read(tmp_path, monkeypatch):
    root = with_another_model(tmp_path / "world")
    for name in ("few", "fewer"):
        answered_by_another(root, name, 4)
    client = start(root)
    report, read, real = verified(client), [], page_module.load_turns
    monkeypatch.setattr(page_module, "load_turns", lambda session: read.append(session.route) or real(session))
    text = page(client, f"/attack?report={report}")
    ((key, name),) = re.findall(r'<option value="(session:[^"]+)"[^>]*>(.*?)</option>', text)
    assert name == "model-z (from a past session)" and studio_of(client).workspace.session(key.split(":")[1]).ok == 80
    page(client, f"/attack?report={report}")
    assert sorted(read) == ["delta", "gamma"], "for each other model the session with the most answers, and that once"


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
    assert "4-bit copy" in words(text) and count(text, "attacked") == 0


# the result -------------------------------------------------------------------------------
@pytest.mark.parametrize("on", [TEXT, TOKENS, FIRST])
def test_the_result_shows_both_kinds_the_session_and_the_mark(attacked, on):
    client, report, led = attacked
    text = page(client, led[on])
    assert len(dots(text, "honest")) == len(dots(text, "attacked")) == 100 and "data-live" not in text
    assert len(re.findall(r'class="session-dot"', text)) == 1 and len(re.findall(r'<line class="mark-line"', text)) == 1
    said = words(text)
    assert "of 100 honest sessions would be flagged" in said and "of 100 attacked sessions would get through" in said
    assert count(text, "attacked") == 0 and re.search(r'<svg class="field" role="img" aria-label="[^"]{40,}"', text)
    assert "Every call goes to model-z" in said


def test_the_counts_are_what_the_mark_makes_of_the_values(attacked):
    client, _, led = attacked
    base = page(client, led[TEXT])
    values = {lane: [float(re.search(r'data-value="([^"]+)"', dot).group(1)) for dot in dots(base, lane)] for lane in ("honest", "attacked")}
    stops = json.loads(re.search(r"data-stops='([^']+)'", base).group(1).replace("&#34;", '"'))
    assert 2.772 in [mark for mark, _ in stops] and stops == sorted(stops)
    for at in (0, len(stops) // 3, len(stops) - 1):
        text, mark = page(client, f"{led[TEXT]}&at={at}"), stops[at][0]
        assert count(text, "honest") == attack.flagged(values["honest"], mark) and count(text, "attacked") == attack.through(values["attacked"], mark)
        assert verdict(text) == attack.verdict(values["honest"], values["attacked"], mark)
        assert sum("data-wrong" in dot for dot in dots(text, "honest")) == count(text, "honest")
    assert "No mark brings" not in words(base) and "Move the mark to the left." in words(base)
    assert verdict(page(client, f"{led[TEXT]}&at=0")) == "strict" and verdict(page(client, f"{led[TEXT]}&at={len(stops) - 1}")) == "loose"


def test_the_token_count_moves_in_whole_questions(attacked):
    client, _, led = attacked
    text = page(client, led[TOKENS])
    assert [mark for mark, _ in json.loads(re.search(r"data-stops='([^']+)'", text).group(1).replace("&#34;", '"'))] == [0, 1, 2, 3, 4, 5]
    assert verdict(text) == "holds" and "Holds up" in words(text)


def test_an_attack_the_mechanism_does_not_see_is_said_in_words(own):
    client, report = own
    text = page(client, send(client, report=report, on=TOKENS, how="saved", do="run"))
    assert verdict(text) == "loose" and count(text, "attacked") == 100
    assert "No mark brings both counts down to 5. Another mechanism may see this attack better." in words(text) and "Move the mark" not in words(text)


def test_a_share_of_the_calls_can_be_swapped(own):
    client, report = own
    text = page(client, send(client, report=report, on=TEXT, how="some", other=other_model(client), share="12", do="run"))
    assert "12% of the calls go to model-z" in words(text) and re.search(r'name="share"[^>]*value="12"', text)


# the mark ---------------------------------------------------------------------------------
def test_a_mark_is_saved_and_the_next_verification_uses_it(own):
    client, report = own
    led = send(client, report=report, on=TEXT, how="other", other=other_model(client), do="run")
    text, run = page(client, led), re.search(r"run=(\w+)", led).group(1)
    stops = json.loads(re.search(r"data-stops='([^']+)'", text).group(1).replace("&#34;", '"'))
    at = next(i for i, (mark, _) in enumerate(stops) if mark > 6)
    assert in_use(text) and re.search(r"data-usual=\"\d+\" hidden>", text) and not in_use(page(client, f"{led}&at={at}"))
    after = page(client, send(client, report=report, run=run, at=at, do="save"))
    assert studio_of(client).library.home.settings()["marks"] == {"text-audit": {"text-audit": stops[at][0]}}
    assert re.search(rf'name="at"[^>]*value="{at}"', after) and in_use(after)
    assert "Usually 2.77" in words(after) and "Back to the usual mark" in words(after)
    again = studio_of(client).reports.load(verified(client))
    assert next(p for p in again["mechanisms"] if p["method"] == "text-audit")["mark"] == stops[at][0]
    back = page(client, send(client, report=report, run=run, at=at, do="usual"))
    assert "marks" not in studio_of(client).library.home.settings()
    assert re.search(rf'name="at"[^>]*value="{[mark for mark, _ in stops].index(2.772)}"', back) and in_use(back)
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
def test_the_dots_land_while_it_runs(own, monkeypatch):
    client, report = own
    seen = []

    def slowly(judge, method, other, share, told, **more):
        told(attack.Found((0.1, 0.4), (90.0,), 4))
        seen.append(page(client, f"/attack?report={report}&run={studio_of(client).jobs.busy()[0].id}"))
        return attack.Found((0.1, 0.4), (90.0,), 4)

    monkeypatch.setattr(attack, "run", slowly)
    send(client, report=report, on=TEXT, how="other", other=other_model(client), do="run")
    (text,) = seen
    assert "data-live" in text and len(dots(text, "honest")) == 2 and len(dots(text, "attacked")) == 1
    assert "3 of 200" in words(text) and 'name="at"' not in text and "would be flagged" not in words(text)


def test_an_attack_that_cannot_run_says_why(own):
    client, report = own
    path = studio_of(client).workspace.session(other_model(client).split(":")[1]).path
    path.write_text("".join(re.sub(r', "lp": .*\]\]\]', "", kept) for kept in path.read_text().splitlines(keepends=True)))
    text = page(client, send(client, report=report, on=FIRST, how="other", other=other_model(client), do="run"))
    assert "These answers hold no token probabilities, so this mechanism cannot see them." in words(text)
    assert "Run the attack" in words(text) and not dots(text, "honest")


def test_choices_that_do_not_exist_start_nothing(own):
    client, report = own
    for wrong in ({"on": "nothing"}, {"on": TEXT, "how": "magic"}, {"on": TEXT, "how": "other", "other": "session:gone"},
                  {"on": TEXT, "how": "copy", "copy": "../x"}):
        assert "run=" not in send(client, report=report, do="run", **wrong), wrong
    assert not studio_of(client).jobs._jobs or all(job.kind != "attack" for job in studio_of(client).jobs._jobs.values())
    assert client.post("/attack", data={"report": "gone", "do": "run"}, follow_redirects=False).status_code == 404
    for odd in ("&at=x", "&at=-4", "&at=99999", "&run=gone", "&share=x"):
        assert page(client, f"/attack?report={report}{odd}")


# how it is written ------------------------------------------------------------------------
def test_the_words_are_plain_and_nothing_is_inline(attacked):
    client, report, led = attacked
    for address in ("/attack", f"/attack?report={report}", *led.values()):
        text = page(client, address)
        assert " style=" not in text and "onclick" not in text and not re.search(r"<script(?![^>]*src=)", text), address
        said = words(text).lower()
        for word in ("sample", "z-score", "bootstrap", "false positive", "cheat", "\u2014", "demo", "whether", "!"):
            assert word not in said, (address, word)
