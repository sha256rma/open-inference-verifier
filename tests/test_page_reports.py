"""The Reports page. A list whose rows open in place, and each report on a page of its own."""
import html
import json
import re

import pytest

from conftest import DECOY_SECRETS, PLAIN_SECRETS, build_audit_world, press
from oiv.reports import FORMAT, Reports, seal
from studio_kit import page, part, session_id, start, words

TAG = '<script>alert("x")</script>'
WAY = [1.2, 2.9, 2.1, 4.8, 7.7, 11.6, 14.9, 17.5, 20.4]  # where a pointer stood after each of nine answers
SEED = "5f5f5f5f5f5f5f5f/0123456789ab"
# What a host reports about itself is a note, which is found the same or not the same and decides nothing.
COUNT = {"name": "Token count", "method": "token-count", "outcome": "same", "value": 0, "mark": 0, "unit": "questions", "answers": 9,
         "detail": {"compared": 5, "examples": {}}, "why": "", "mechanism": "token-count", "by": "Example Lab", "reference": "model-x.maker"}


def reading(way, **more) -> dict:
    """What a report keeps of one reading of the scale."""
    return {"rule": {"line": 20.0, "share": 0.3, "shape": 0.35, "question_cap": 6.0}, "seed": SEED, "outcome": None, "position": way[-1], "read": len(way),
            "questions": 7, "trail": way, "leading": "reference", "setups": ["reference"], "passed": {"failed": 2, "after the stop": 29}, **more}


SCALE = dict(COUNT, name="Text audit", method="text-audit", outcome="match", value=20.4, mark=20.0, unit="points", detail=reading(WAY), mechanism="text-audit")
AUDIT = dict(SCALE, outcome="differs", value=-21.3, detail=reading([-step for step in WAY[:-1]] + [-21.3]))
SILENT = dict(COUNT, name="First-token probabilities", method="first-token", outcome="cannot", value=None, mark=None, unit="", answers=0, detail={},
              why="The host reported no token probabilities.", mechanism="first-token")
REFERENCE = {"id": "model-x.maker", "label": "Maker's service", "kind": "maker-api", "model": "vendor/model-x", "weights": None,
             "digest": "5f" * 32, "by": "Example Lab", "answers": 1200}
REPORT = {"format": FORMAT, "at": 1_800_000_000.0, "kind": "session", "outcome": "match", "host": "Alpha", "model": "vendor/model-x",
          "session": {"id": "0123456789ab", "source": "past", "kind": "probe-run", "started": 1_799_990_000.0}, "answers": 9, "total": 40,
          "reference": [REFERENCE], "asked": None, "mechanisms": [SCALE, COUNT]}
# A report as the version before this one left it. Every mechanism decided then, and the text audit gave a distance.
OLDER = {**REPORT, "format": "oiv-report/1", "outcome": "differs", "answers": 40, "mechanisms": [
    dict(COUNT, outcome="match", answers=40), dict(COUNT, name="Text audit", method="text-audit", outcome="differs", value=11.304, mark=2.772, unit="z", answers=40,
                                                  detail={}, mechanism="text-audit")]}


@pytest.fixture(scope="module")
def pressed(tmp_path_factory):
    """A studio in which three sessions were verified, one after the other. No test may change its reports."""
    client = start(build_audit_world(tmp_path_factory.mktemp("pressed"), wide=True))
    for route in ("fp8_other2", "wl_node_same1", "fp8_other4"):
        press(client, session_id(client, "audit1", route))
    return client


@pytest.fixture
def bare(tmp_path):
    """A studio that knows no session, for reports that are made up."""
    (tmp_path / "config.toml").write_text(f'[studio]\ncache = "{tmp_path}/cache"\ndata = "{tmp_path}/data"\n', encoding="utf-8")
    return start(tmp_path)


def reports(client) -> Reports:
    return client.app.state.studio.reports


def keep(client, **changes) -> str:
    """Keeps a made-up report and returns its id."""
    return reports(client).save({**REPORT, **changes})


def write(client, report: dict, name: str = "20270115-080000-abc123") -> str:
    """Puts a report on the disk as it is given, the way an older or a later program might have left it."""
    path = reports(client).path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    whole = {**report, "id": name}
    path.write_text(json.dumps({**whole, "seal": seal(whole)}), encoding="utf-8")
    return name


def rows(text: str) -> dict[str, str]:
    """The rows of the list, by the report each one is about."""
    pieces = text[text.index("<main"):text.index("</main>")].split('<li class="report" data-key="')[1:]
    return {piece[:piece.index('"')]: piece for piece in pieces}


def line(row: str) -> str:
    """What a row says before it is opened."""
    return words(row[row.index("<summary"):row.index("</summary>")])


def lines(row: str) -> list[str]:
    """What a row says once it is open, one line for each mechanism."""
    return [words(found) for found in re.findall(r'(?s)<li class="found .*?</li>', row)]


def plain(text: str) -> str:
    """What a piece of a page says without the explanations behind its small marks."""
    return words(re.sub(r'(?s)<span class="info".*?</span></span>', "", text))


def tiles(text: str) -> list[str]:
    return [words(tile) for tile in re.findall(r'(?s)<div class="tile".*?</div>', text)]


# the list -------------------------------------------------------------------------------
def test_an_empty_list_says_how_to_get_a_first_report(bare):
    text = page(bare, "/reports")
    said = words(text)
    assert "No reports yet" in said and "Verify inference" in said and re.search(r'<a class="button main" href="/">', text)
    assert not tiles(text) and not rows(text) and "Forget" not in said, "nothing is counted before there is something to count"


def test_the_list_counts_the_reports_and_shows_the_newest_first(pressed):
    text = page(pressed, "/reports")
    assert tiles(text) == ["Reports 3", "Matches 1", "Differs 2", "Can’t tell 0"]
    assert list(rows(text)) == [r["id"] for r in reports(pressed).all()]
    found = [line(row) for row in rows(text).values()]
    assert [said.split(" via ")[0] for said in found] == ["Other4", "Maker", "Other2"]
    assert [next(word for word in ("Matches", "Differs") if word in said) for said in found] == ["Differs", "Matches", "Differs"]


def test_a_row_says_the_host_the_model_the_result_and_when_and_nothing_else(bare):
    made = keep(bare, outcome="differs", mechanisms=[AUDIT])
    text = page(bare, "/reports")
    assert plain(re.search(r'(?s)<div class="report-line report-head">.*?</div>', text)[0]) == "Host Model Result Answers read When"
    assert re.fullmatch(r"Alpha model-x Differs 9 of 40 1[56] January 2027, \d\d:\d\d", line(rows(text)[made]))


def test_a_row_of_a_report_that_read_no_answer_leaves_the_count_out(bare):
    made = keep(bare, outcome="unclear", answers=0, mechanisms=[SILENT])
    assert re.fullmatch(r"Alpha model-x Can\u2019t tell 1[56] January 2027, \d\d:\d\d", line(rows(page(bare, "/reports"))[made]))


def test_a_row_opens_to_one_line_for_each_mechanism(pressed):
    text = page(pressed, "/reports")
    row = list(rows(text).values())[2]
    found = lines(row)
    assert len(found) == 3 and found[2].startswith("First-token probabilities ")
    assert re.fullmatch(r"Text audit Differs Enough after \d+ answers, at \u2212\d+\.\d points\.", found[0]), "what decides comes first"
    assert re.search(r"Token count Not the same The count differs on (\d+) of \1 questions, for example 13 where the real model counts 12\.", found[1])
    assert "<svg" not in re.sub(r'(?s)<svg class="icon.*?</svg>', "", row), "the way the pointer took is on the report's own page"


def test_a_mechanism_that_could_not_run_has_a_reason(bare):
    made = keep(bare, mechanisms=[COUNT, SILENT])
    row = rows(page(bare, "/reports"))[made]
    assert lines(row) == ["Token count Same The count matches on all 5 questions.", "First-token probabilities Can’t run The host reported no token probabilities."]


def test_a_row_has_a_menu(bare):
    made = keep(bare)
    row = rows(page(bare, "/reports"))[made]
    menu = row[row.index('<details class="menu"'):]
    assert words(menu) == "Open Download Forget"
    assert f'href="/reports/{made}"' in menu and re.search(rf'href="/reports/{made}\.json" download', menu)
    assert re.search(rf'<form method="post" action="/reports/{made}/forget" data-sure="[^"]+\?[^"]*">', menu)


def test_the_list_can_be_held_to_one_outcome(bare):
    alike, other = keep(bare), keep(bare, outcome="differs", mechanisms=[AUDIT])
    text = page(bare, "/reports?show=differs")
    assert list(rows(text)) == [other] and tiles(text) == ["Reports 2", "Matches 1", "Differs 1", "Can’t tell 0"], "the tiles go on counting all of them"
    assert re.search(r'<a href="/reports\?show=differs" aria-current="page">Differs</a>', text)
    assert "<form" not in text[text.index("<nav class=\"tabs\""):text.index("report-head")]
    assert set(rows(page(bare, "/reports?show=nonsense"))) == {alike, other}
    none = page(bare, "/reports?show=unclear")
    assert not rows(none) and "No report says Can’t tell." in words(none) and 'href="/reports"' in none


# one report -----------------------------------------------------------------------------
def test_a_report_has_a_page_of_its_own(pressed, monkeypatch):
    monkeypatch.setattr(pressed.app.state.studio, "owner", True)  # the admin, who can attack a result
    report = reports(pressed).all()[2]
    text = page(pressed, f"/reports/{report['id']}")
    said = words(text)
    assert "Other2 via Hub" in said and "model-x" in said and re.search(r"\d{1,2} \w+ \d{4}, \d\d:\d\d", said)
    assert re.search(r'<section class="verdict" data-outcome="differs"', text) and "OIV found a difference from Maker's service. It cannot say why." in said
    heads = [words(cell) for cell in re.findall(r'(?s)<table class="beside">.*?</thead>', text)]
    assert heads == ["Mechanism What it found Result"] and re.search(r"Enough after \d+ of 440 answers\.", said)
    assert "Attack this result" in said and f'href="/attack?report={report["id"]}"' in text
    assert re.search(rf'<a class="button" href="/reports/{report["id"]}\.json" download>', text)


def table(text: str) -> list[list[str]]:
    """The rows of the table that says what every mechanism found."""
    body = text[text.index("<tbody>", text.index('<table class="beside">')):]
    body = body[:body.index("</tbody>")]
    return [[plain(cell) for cell in re.findall(r"(?s)<t[hd][ >].*?</t[hd]>", row)] for row in re.findall(r"(?s)<tr.*?</tr>", body)]


def test_the_table_says_what_every_mechanism_found_and_what_decides_comes_first(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    off = dict(COUNT, outcome="other", value=2, detail={"compared": 5, "examples": {"t1-fruit": [12, 13]}})
    text = page(bare, f"/reports/{keep(bare, outcome='differs', mechanisms=[off, SILENT, AUDIT])}")
    assert table(text) == [
        ["Text audit", "Enough after 9 answers, at \u221221.3 points.", "Differs"],
        ["Token count", "The count differs on 2 of 5 questions, for example 13 where the real model counts 12.", "Not the same"],
        ["First-token probabilities", "The host reported no token probabilities.", "Can’t run"]]
    assert re.findall(r'class="(outcome|noted)[^"]*" data-(?:outcome|found)="([^"]+)"', text[text.index('<table class="beside">'):text.index('<div class="behind">')]) == [
        ("outcome", "differs"), ("noted", "other"), ("noted", "cannot")], "a note wears no mark of an outcome"
    assert "decides nothing" in words(text), "the page says what the notes are for"


def test_a_distance_is_never_shown_without_its_meaning(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    first = dict(COUNT, name="First-token probabilities", method="first-token", outcome="same", value=1.2, mark=2.5, unit="z", mechanism="first-token")
    text = page(bare, f"/reports/{keep(bare, mechanisms=[SCALE, first])}")
    assert table(text)[1] == ["First-token probabilities", "Distance 1.20. Answers of the real model stay under 2.50.", "Same"]
    assert "A distance measures how far" in words(text) and "A distance measures how far" not in words(page(bare, f"/reports/{keep(bare)}"))


def test_a_mark_that_somebody_moved_is_in_the_words(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    lenient = dict(COUNT, value=1, mark=3, detail={"compared": 5, "examples": {"t1-fruit": [12, 13]}})
    found = table(page(bare, f"/reports/{keep(bare, mechanisms=[lenient])}"))[0]
    assert found[1] == "The count differs on 1 of 5 questions, for example 13 where the real model counts 12. OIV allows up to 3."


# the scale on a report ---------------------------------------------------------------------
def evidence(text: str) -> str:
    return text[text.index('<section class="box evidence"'):text.index("</section>", text.index('<section class="box evidence"'))]


def test_a_report_shows_the_way_the_pointer_took(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    box = evidence(page(bare, f"/reports/{keep(bare)}"))
    drawn = re.search(r'<svg class="scale" [^>]*>', box)[0]
    assert re.search(r'data-trail="([^"]*)"', drawn)[1].split() == [str(step) for step in WAY]
    assert html.unescape(re.search(r'aria-label="([^"]*)"', drawn)[1]) == "The pointer stands at +20.4 points after 9 answers. The lines stand at +20 and \u221220 points."
    said = plain(box)
    assert "Read 9 answers to 7 questions" in said and "Lines +20 and \u221220 points" in said and "Passed over 2 that failed" in said
    assert f"Seed {SEED}" in said and "after the stop" not in said


def test_every_step_of_the_pointer_can_be_read_as_a_table(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    box = evidence(page(bare, f"/reports/{keep(bare)}"))
    folded = re.search(r'(?s)<details class="steps"[^>]*>.*?</details>', box)[0]
    assert " open" not in folded[:folded.index(">")] and words(folded).startswith("Every step Answer Step Pointer")
    found = [[words(cell) for cell in re.findall(r"(?s)<t[hd][ >].*?</t[hd]>", row)] for row in re.findall(r"(?s)<tr.*?</tr>", folded[folded.index("<tbody>"):])]
    assert len(found) == len(WAY) and found[:3] == [["1", "+1.2", "+1.2"], ["2", "+1.7", "+2.9"], ["3", "\u22120.8", "+2.1"]] and found[-1] == ["9", "+2.9", "+20.4"]


def test_a_reading_that_counted_all_it_saw_names_nothing_passed_over(bare):
    made = keep(bare, mechanisms=[dict(SCALE, detail=reading(WAY, passed={"after the stop": 31}))])
    assert "Passed over" not in words(evidence(page(bare, f"/reports/{made}")))


def test_a_report_that_read_no_answer_draws_no_scale(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    none = dict(SCALE, outcome="not-enough", value=None, answers=0, detail=reading([0.0], trail=[], read=0), why="No answer could be read.")
    text = page(bare, f"/reports/{keep(bare, outcome='unclear', answers=0, mechanisms=[none])}")
    assert '<section class="box evidence"' not in text and table(text) == [["Text audit", "No answer could be read.", "Too little yet"]]


def test_each_reference_has_a_scale_of_its_own(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    mine = dict(REFERENCE, id="mine", label="Answers of a past session", by="Yourself", digest="a7" * 32, answers=60)
    text = page(bare, f"/reports/{keep(bare, reference=[REFERENCE, mine], mechanisms=[SCALE, dict(AUDIT, reference='mine', name='My model X, text audit')])}")
    assert text.count('<section class="box evidence"') == 2 and text.count('<svg class="scale"') == 2
    assert [words(head) for head in re.findall(r'(?s)<section class="box evidence".*?</h2>', text)] == [
        "Text audit Compared with Maker's service", "My model X, text audit Compared with Answers of a past session"]


def test_a_report_of_the_format_before_reads_in_its_own_words(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    made = write(bare, OLDER)
    text = page(bare, f"/reports/{made}")
    assert table(text) == [["Text audit", "Distance 11.30. Answers of the real model stay under 2.77.", "Differs"], ["Token count", "The count matches on all 5 questions.", "Matches"]]
    assert "An earlier version of OIV made this report. Back then every part decided" in words(text) and '<svg class="scale"' not in text and "Enough after" not in words(text)
    assert "An earlier version" not in words(page(bare, f"/reports/{keep(bare)}"))
    assert re.fullmatch(r"Alpha model-x Differs 40 of 40 1[56] January 2027, \d\d:\d\d", line(rows(page(bare, "/reports"))[made]))


def test_the_page_says_what_it_was_held_against(pressed, monkeypatch):
    monkeypatch.setattr(pressed.app.state.studio, "owner", True)  # the admin, who can open a reference
    report = reports(pressed).all()[0]
    box = part(page(pressed, f"/reports/{report['id']}"), "What OIV compared with")
    said, digest = words(box), report["reference"][0]["digest"]
    assert "Maker's service" in said and "Reference source Example Lab" in said and re.search(r"Holds [\d,]+ answers", said)
    assert digest[:12] in said and f'data-copy="{digest}"' in box
    assert 'href="/mechanisms/references/model-x.maker"' in box, "a reference that is still there can be opened"


def test_a_reference_that_is_gone_is_named_without_a_link(bare):
    box = part(page(bare, f"/reports/{keep(bare)}"), "What OIV compared with")
    assert "Maker's service" in words(box) and "1,200 answers" in words(box) and "<a " not in box


def test_the_page_says_which_session_and_names_its_platform(pressed, monkeypatch):
    report = reports(pressed).all()[0]
    box = part(page(pressed, f"/reports/{report['id']}"), "Which session")
    assert f'href="/sessions/{report["session"]["id"]}"' in box
    assert re.search(r"Session Other4 via Hub Platform Routstr Asked \d{1,2} \w+ \d{4}, \d\d:\d\d", words(box)), "the platform, and never the name a config gives a source"
    monkeypatch.setattr(pressed.app.state.studio, "owner", True)  # the admin wrote the config, and reads the name it gives the source too
    assert re.search(r"Session Other4 via Hub Platform Routstr Source past Asked \d", words(part(page(pressed, f"/reports/{report['id']}"), "Which session")))


def test_a_session_that_is_gone_is_named_without_a_link(bare):
    box = part(page(bare, f"/reports/{keep(bare)}"), "Which session")
    assert "<a " not in box and "Alpha" in words(box) and "which is gone" in words(box)
    assert "past" not in words(box) and "Platform" not in words(box), "no source of today's config has that name, so the page knows no platform"
    bare.app.state.studio.owner = True  # the admin still reads the name the report kept
    assert "Source past" in words(part(page(bare, f"/reports/{keep(bare)}"), "Which session"))


@pytest.mark.parametrize("asked, said", [
    ({"questions": 45, "dollars": 0.0123}, "45 questions for $0.0123"), ({"done": 1, "dollars": 0}, "1 question for $0"),
    ({"requests": 45, "dollars": None}, "45 questions for an unknown amount"), ({"something": "else"}, "Some questions for an unknown amount"),
    (True, "Some questions for an unknown amount")])
def test_questions_that_were_asked_come_with_their_cost(bare, asked, said):
    box = words(part(page(bare, f"/reports/{keep(bare, asked=asked)}"), "Which session"))
    assert f"Asked {said}" in box and "January 2027" not in box


def test_an_asking_that_broke_off_is_told(bare):
    asked = {"run": "20270115-080000-abc123", "host": "Alpha", "tag": "alpha/fp8", "answers": 12, "failed": 0, "questions": 40, "dollars": 0.0123}
    whole, broken = (words(part(page(bare, f"/reports/{keep(bare, asked=dict(asked, trouble=trouble))}"), "Which session"))
                     for trouble in ("", "The run stopped with 12 of 160 answers."))
    assert "Asked 40 questions for $0.0123" in whole and "stopped" not in whole
    assert "Asked 40 questions for $0.0123 The run stopped with 12 of 160 answers." in broken


def test_a_report_on_a_proof_reads_in_a_proofs_own_words(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    proof = {"name": "Proof", "method": "proof", "outcome": "match", "value": None, "mark": None, "why": "The proof holds.", "mechanism": "proof"}
    made = keep(bare, session=dict(REPORT["session"], kind="proof"), reference=[], mechanisms=[proof])
    text = page(bare, f"/reports/{made}")
    assert table(text) == [["Proof", "The proof holds.", "Holds"]] and '<section class="box evidence"' not in text
    assert "A proof needs the code of a model you trust." in words(part(text, "What OIV compared with"))
    assert "The proof held, but this report does not say what OIV compared it with." in words(text), "an older report holds no more than that"
    assert lines(rows(page(bare, "/reports"))[made]) == ["Proof Holds The proof holds."]
    assert "Alpha model-x Holds" in line(rows(page(bare, "/reports"))[made])


@pytest.mark.parametrize("detail", [
    {"lacks": "host", "weak": 7, "lines": ["a"], "trusted": "x", "pins": []}, {"lacks": [TAG, 7, None], "weak": [TAG, {}], "lines": {TAG: TAG, "model": 7}, "trusted": {TAG: 7}, "pins": TAG},
    {"lacks": [], "weak": ["a limit nobody knows"], "lines": {"model": "47f8dd"}, "trusted": {"weights": "47f8dd"}, "pins": "buyer"}])
def test_an_odd_detail_of_a_proof_breaks_no_page(bare, detail):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    proof = {"name": "Proof", "method": "proof", "outcome": "unclear", "value": None, "mark": None, "why": "The proof holds.", "mechanism": "proof", "detail": detail}
    made = keep(bare, outcome="unclear", session=dict(REPORT["session"], kind="proof"), reference=[], mechanisms=[proof])
    for path in ("/reports", f"/reports/{made}"):
        text = page(bare, path)
        assert "<script>alert" not in text and "Can\u2019t tell" in words(text), path
    if detail["lacks"] == []:
        assert "The proof holds, but its verifier names a limit that keeps it from counting (a limit nobody knows)." in words(page(bare, f"/reports/{made}"))


def test_a_report_on_live_calls(bare):
    made = keep(bare, kind="live", session=None)
    said = words(part(page(bare, f"/reports/{made}"), "Which session"))
    assert "These calls went through Guardrails." in said and "Alpha" not in said
    assert "Alpha model-x Matches" in line(rows(page(bare, "/reports"))[made])


def test_two_references_and_a_mechanism_of_ones_own(bare):
    bare.app.state.studio.owner = True  # the admin sees every mechanism
    mine = dict(REFERENCE, id="mine", label="Answers of a past session", by="Yourself", digest="a7" * 32, answers=60)
    built = [dict(COUNT, name="My model X, token count", mechanism="own-1", by="Yourself", reference="mine"),
             dict(AUDIT, name="My model X, text audit", mechanism="own-1", by="Yourself", reference="mine")]
    text = page(bare, f"/reports/{keep(bare, outcome='differs', reference=[REFERENCE, mine], mechanisms=[COUNT, *built])}")
    assert "OIV found a difference from Answers of a past session." in words(text), "nothing was read against the other reference"
    assert [row[0] for row in table(text)] == [
        "My model X, text audit Compared with Answers of a past session", "Token count Compared with Maker's service",
        "My model X, token count Compared with Answers of a past session"]
    assert [row[0] for row in table(page(bare, f"/reports/{keep(bare)}"))] == ["Text audit", "Token count"], "with one reference there is nothing to tell apart"
    bare.app.state.studio.owner = False
    said = words(part(page(bare, f"/reports/{keep(bare, outcome='differs', reference=[REFERENCE, mine], mechanisms=[COUNT, *built])}"), "What OIV compared with"))
    assert "Maker's service" in said and "60 answers" in said and "Trusted source" not in said and "Yourself" not in said, "only the admin sees the source"


@pytest.mark.parametrize("outcome, found, sentence", [
    ("differs", ("differs", "cannot", "differs"), "OIV found a difference from The first and The third. It cannot say why."),
    ("match", ("match", "match", "differs"), "OIV found no difference from The first and The second.")])
def test_the_sentence_names_the_references_the_outcome_comes_from(bare, outcome, found, sentence):
    held = [dict(REFERENCE, id=name, label=f"The {name}") for name in ("first", "second", "third")]
    parts = [dict(AUDIT if one == "differs" else SCALE, outcome=one, reference=reference["id"]) for one, reference in zip(found, held)]
    assert sentence in words(page(bare, f"/reports/{keep(bare, outcome=outcome, reference=held, mechanisms=parts)}"))


def test_the_page_explains_the_three_results(bare):
    text = page(bare, f"/reports/{keep(bare)}")
    folded = re.search(r'(?s)<details class="box how"[^>]*>.*?</details>', text)[0]
    said = words(folded)
    assert " open" not in folded[:folded.index(">")] and said.startswith("How to read this")
    for word in ("Matches", "Differs", "Can’t tell", "OIV found a difference from what it compared with. It cannot say why.", "does not prove that nothing changed", "1 time in 100"):
        assert word in said, word
    assert 4 <= len(re.findall(r"\.(?: |$)", said)) <= 6


def test_the_chance_behind_a_result_follows_the_line_it_was_read_with(bare):
    far = dict(SCALE, mark=30.0, detail=reading(WAY, rule={"line": 30.0, "share": 0.3, "shape": 0.35, "question_cap": 6.0}))
    said = words(re.search(r'(?s)<details class="box how"[^>]*>.*?</details>', page(bare, f"/reports/{keep(bare, outcome='unclear', mechanisms=[far])}"))[0])
    assert "1 time in 1,000" in said and "1 time in 100 " not in said


def test_the_print_button_waits_for_the_script_that_makes_it_work(bare):
    text = page(bare, f"/reports/{keep(bare)}")
    assert re.search(r'<button class="button" type="button" data-print hidden>', text)
    assert re.search(r'<script src="/static/reports\.js\?v=[0-9a-f]+" defer></script>', text)
    assert "window.print()" in page(bare, "/static/reports.js")


# what a report may hold -----------------------------------------------------------------
def test_text_in_a_report_stays_text(bare):
    odd = {"host": TAG, "model": f"vendor/{TAG}", "kind": TAG, "session": {"id": TAG, "source": TAG, "kind": TAG, "started": TAG},
           "reference": [dict(REFERENCE, id=TAG, label=TAG, by=TAG, digest=TAG, kind=TAG, model=TAG)],
           "mechanisms": [dict(AUDIT, name=TAG, unit=TAG, by=TAG, mechanism=TAG), dict(SILENT, why=TAG, method=TAG),
                          dict(COUNT, outcome=TAG, detail={"compared": TAG, "examples": {TAG: [TAG, TAG]}})]}
    made = write(bare, {**REPORT, **odd})
    for path in ("/reports", f"/reports/{made}"):
        text = page(bare, path)
        assert "<script>alert" not in text and "&lt;script&gt;alert(&#34;x&#34;)" in text, path


def test_a_secret_in_a_report_is_masked(bare):
    held = f"Bearer {PLAIN_SECRETS[0]} {DECOY_SECRETS[2]}"
    made = keep(bare, host=f"Alpha {held}", model=f"vendor/model-x {held}", session={"id": "0", "source": held},
                reference=[dict(REFERENCE, label=held, by=held, digest=held)], mechanisms=[dict(SILENT, name=held, why=held)])
    for path in ("/reports", f"/reports/{made}"):
        text = page(bare, path)
        assert "[redacted]" in text and not [secret for secret in (DECOY_SECRETS[2], PLAIN_SECRETS[0]) if secret in text], path


ODD = [None, "text", "", 7, -1.5, 1e300, 10 ** 400, True, [], [1, "a", None], {}, {"a": {"b": []}}]


@pytest.mark.parametrize("field", ["at", "kind", "outcome", "host", "model", "session", "answers", "total", "reference", "asked", "mechanisms"])
def test_a_missing_or_odd_field_breaks_no_page(bare, field):
    for value in [..., *ODD]:
        report = {**REPORT, field: value}
        made = write(bare, {key: kept for key, kept in report.items() if kept is not ...})
        assert made in rows(page(bare, "/reports")), (field, value)
        assert "How to read this" in words(page(bare, f"/reports/{made}")), (field, value)
        page(bare, "/")


@pytest.mark.parametrize("piece, whole", [("mechanisms", COUNT), ("mechanisms", AUDIT), ("mechanisms", OLDER["mechanisms"][1]), ("reference", REFERENCE),
                                          ("session", REPORT["session"])])
def test_an_odd_field_further_in_breaks_no_page(bare, piece, whole):
    details = [{"compared": "x"}, {"compared": 5, "examples": [1]}, {"compared": 5, "examples": {"q": "ab"}}, {"compared": 5, "examples": {"q": [1]}},
               {"compared": 5, "examples": {"q": [None, {}]}}, {"trail": "x"}, {"trail": [1, "a", None, 2]}, {"trail": [1e300, -1e300]}, {"trail": [[1], {}]},
               reading(WAY, passed=[1]), reading(WAY, passed={"failed": "x", TAG: 3, "": 2}), reading(WAY, rule=7, seed=7, questions="x"),
               reading(WAY, seed=TAG, questions=-4, read=None), reading([0.5] * 30_000)]
    for field in whole:
        for value in [..., *ODD, *(details if field == "detail" else [])]:
            inner = {key: kept for key, kept in {**whole, field: value}.items() if kept is not ...}
            made = write(bare, {**REPORT, "outcome": "differs", piece: inner if piece == "session" else [inner]})
            assert made in rows(page(bare, "/reports")), (field, value)
            assert "How to read this" in words(page(bare, f"/reports/{made}")), (field, value)


def test_an_odd_report_breaks_no_session(tmp_path):
    """The page of a session looks for the last report on it, so it reads all of them, too."""
    client = start(build_audit_world(tmp_path / "world"))
    chosen = session_id(client, "audit1", "fp8_other2")
    for place, session in enumerate(ODD):
        write(client, {**REPORT, "session": session, "at": session}, f"20270115-0800{place:02}-abc123")
    assert "Verify inference" in words(page(client, f"/sessions/{chosen}"))


def test_a_report_with_nothing_in_it_still_reads(bare):
    made = write(bare, {"format": FORMAT})
    assert line(rows(page(bare, "/reports"))[made]) == "Unknown host Not named Can’t tell Undated"
    said = words(page(bare, f"/reports/{made}"))
    assert "Unknown host" in said and "OIV had too little to compare." in said and "This report lists nothing that OIV compared." in said
    assert "This report names nothing to compare with." in said and "This report names no session." in said


def test_an_outcome_nobody_knows_is_no_result(bare):
    made = write(bare, {**REPORT, "outcome": "splendid"})
    text = page(bare, "/reports")
    assert tiles(text) == ["Reports 1", "Matches 0", "Differs 0", "Can’t tell 1"] and "splendid" not in text
    assert "Can’t tell" in words(part(page(bare, f"/reports/{made}"), "Result"))


# the seal ---------------------------------------------------------------------------------
def test_a_changed_file_is_told(bare):
    made = keep(bare, outcome="differs", mechanisms=[AUDIT])
    said = words(page(bare, f"/reports/{made}"))
    assert "The seal on this report fits." in said and "changed this report after" not in said
    assert "Changed" not in line(rows(page(bare, "/reports"))[made])
    path = reports(bare).path(made)
    path.write_text(path.read_text(encoding="utf-8").replace('"outcome": "differs"', '"outcome": "match"'), encoding="utf-8")
    text = page(bare, f"/reports/{made}")
    assert "Somebody changed this report after OIV made it" in words(text) and "seal on this report fits" not in words(text)
    assert re.search(r'class="sealed" data-changed', text)
    assert line(rows(page(bare, "/reports"))[made]).startswith("Alpha model-x Matches Changed"), "the list does not pass it off as a result either"


# what can be done with it -------------------------------------------------------------------
def test_the_download_is_the_file_as_it_is_kept(bare):
    made = keep(bare, host="Álpha")
    answer = bare.get(f"/reports/{made}.json")
    assert answer.status_code == 200 and answer.content == reports(bare).path(made).read_bytes()
    assert answer.headers["content-type"] == "application/json" and answer.headers["content-disposition"] == f'attachment; filename="report-{made}.json"'
    path = reports(bare).path(made)
    path.write_bytes(path.read_bytes().replace(b'"kind": "session"', b'"kind":  "session"'))
    assert bare.get(f"/reports/{made}.json").content == path.read_bytes(), "a changed file comes as it is, too"


@pytest.mark.parametrize("name", ["nothing", "20990101-000000-abcdef", "a%20b", "%2e%2e%2fsettings", ".settings", "x" * 300])
def test_a_made_up_id_is_a_page_that_says_so(bare, name):
    bare.app.state.studio.home.set("trusted", "own")  # so that there is a settings file beside the reports
    for path in (f"/reports/{name}", f"/reports/{name}.json"):
        said = words(page(bare, path, status=404))
        assert said.startswith("No ") and "with that address" in said, path


def test_a_made_up_id_leads_back_to_the_list(bare):
    text = page(bare, "/reports/nothing", status=404)
    assert "No report with that address" in words(text) and re.search(r'<a class="button" href="/reports">', text)


def test_forgetting_a_report_removes_its_file(bare):
    gone, stays = keep(bare), keep(bare, host="Beta")
    answer = bare.post(f"/reports/{gone}/forget", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/reports"
    assert not reports(bare).path(gone).exists() and list(rows(page(bare, "/reports"))) == [stays]
    page(bare, f"/reports/{gone}", status=404)
    again = bare.post(f"/reports/{gone}/forget", follow_redirects=False)
    assert again.status_code == 303 and list(rows(page(bare, "/reports"))) == [stays], "a second press does no harm"


def test_forgetting_leaves_the_list_as_it_was_shown(bare):
    first, second = keep(bare), keep(bare)
    text = page(bare, "/reports?show=match")
    assert rows(text)[first].count('<input type="hidden" name="show" value="match">') == 1
    assert bare.post(f"/reports/{first}/forget", data={"show": "match"}, follow_redirects=False).headers["location"] == "/reports?show=match"
    assert bare.post(f"/reports/{second}/forget", data={"show": "//elsewhere.example"}, follow_redirects=False).headers["location"] == "/reports"


def test_a_report_is_forgotten_by_a_press_and_by_nothing_else(bare):
    made = keep(bare)
    assert bare.get(f"/reports/{made}/forget").status_code in (404, 405)
    for headers in ({"origin": "https://elsewhere.example"}, {"sec-fetch-site": "cross-site"}):
        assert bare.post(f"/reports/{made}/forget", headers=headers, follow_redirects=False).status_code == 403
    assert bare.post("/reports/a%20b/forget", follow_redirects=False).status_code == 404
    assert reports(bare).load(made)


def test_a_file_that_cannot_be_removed_is_said_on_a_page(bare, monkeypatch):
    made = keep(bare)

    def refused(*_):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Reports, "forget", refused)
    answer = bare.post(f"/reports/{made}/forget", follow_redirects=False)
    assert answer.status_code == 503 and "OIV could not remove this report" in words(answer.text) and "Permission denied" in words(answer.text)


# how the pages are made -----------------------------------------------------------------------
def test_the_pages_keep_to_the_rules_of_the_studio(pressed, bare):
    keep(bare, outcome="unclear", mechanisms=[SILENT])
    found = [(client, path) for client in (pressed, bare) for path in ("/reports", "/reports?show=match", *(f"/reports/{r['id']}" for r in reports(client).all()))]
    for client, path in found:
        text = page(client, path)
        assert not re.search(r"<script(?![^>]* src=)|<style|\sstyle=|\son[a-z]+=", text), path
        assert "\u2014" not in text and "\u2013" not in text and "!" not in words(text), path
        assert not re.search(r"\b(demo|sample|cheat|fake|fraud)", words(text).lower()), path
        assert 'aria-current="page" title="Reports"' in text, path


def test_somebody_who_is_no_admin_reads_the_result_the_scale_and_the_session_without_mechanism_names(pressed):
    report = next(r for r in reports(pressed).all() if (r.get("session") or {}).get("id"))
    text = page(pressed, f"/reports/{report['id']}")
    said = words(text)
    for word in ("Text audit", "Token count", "First-token probabilities", "Distance", "Seed", "Fingerprint", "Every step", "Mechanism"):
        assert word not in said, word
    assert re.search(r'<section class="verdict" data-outcome="\w+"', text) and words_of_outcome(report) in said
    assert 'class="scale' in text and "Read " in said and "Compared with Maker's service" in said
    assert "Which session" in said and f'href="/sessions/{report["session"]["id"]}"' in text


def words_of_outcome(report) -> str:
    from oiv.studio import words as studio_words
    return studio_words.OUTCOMES[report["outcome"]]
