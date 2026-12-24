"""Reports. One file for each, sealed, newest first."""
import json
import os
import stat

import pytest

from helpers import WIDE, Maker, turns, wide_reference
from oiv.home import Home
from oiv.reports import FORMAT, FORMATS, Reports, intact, make
from oiv.verify import METHODS, Judge

SESSION = {"id": "0123456789ab", "source": "past", "kind": "probe-run", "started": 1000.0, "ended": 1060.0, "prompts": 100}
NAMES = {"token-count": "Token count", "first-token": "First-token probabilities", "text-audit": "Answer text"}


def judged(taste=1):
    """What the judge finds for a host that serves the reference's source, or another one."""
    return Judge(wide_reference()).judge(turns(Maker(taste=taste).answers(8, seed=5, questions=WIDE)), METHODS, seed="made-up")


def a_report(taste=1, at=1766000000.0, session=SESSION, **extra):
    reference = wide_reference()
    return make(judged(taste), at=at, host="Alpha", model="vendor/model-x", session=session, names=NAMES,
                reference={"id": reference.id, "label": reference.label, "kind": reference.kind, "model": reference.model,
                           "digest": reference.run.digest, "by": "Yourself"}, **extra)


@pytest.fixture
def reports(tmp_path):
    return Reports(Home(tmp_path / "oiv"))


def test_a_report_holds_what_was_found_and_what_it_rests_on():
    report = a_report(taste=2)
    assert report["format"] == FORMAT == "oiv-report/2" and report["kind"] == "session" and report["outcome"] == "differs"
    assert report["host"] == "Alpha" and report["model"] == "vendor/model-x" and report["session"]["id"] == "0123456789ab"
    assert [m["name"] for m in report["mechanisms"]] == ["Token count", "First-token probabilities", "Answer text"]
    audit = report["mechanisms"][2]
    assert audit["method"] == "text-audit" and audit["outcome"] == "differs" and audit["unit"] == "points" and audit["value"] <= -audit["mark"] == -20.0
    assert report["reference"]["digest"] and report["answers"] == audit["answers"] < report["total"] == 400, "it stopped as soon as it was enough"
    json.dumps(report, allow_nan=False)


def test_a_report_keeps_the_way_the_pointer_took_and_what_fixed_it():
    kept = a_report()["mechanisms"][2]["detail"]
    assert len(kept["trail"]) == kept["read"] and kept["trail"][-1] >= 20.0 and kept["seed"] == "made-up" and kept["rule"]["line"] == 20.0
    assert not [name for name in kept if name in ("answers", "texts", "prompts")], "it holds no question and no answer"


def test_reports_come_back_newest_first(reports):
    first, second = reports.save(a_report(at=1000.0)), reports.save(a_report(at=2000.0, taste=2))
    assert first != second
    assert [r["id"] for r in reports.all()] == [second, first]
    assert reports.load(first)["outcome"] == "match" and reports.load(second)["at"] == 2000.0
    path = reports.path(first)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_two_reports_in_the_same_second_are_two(reports):
    ids = {reports.save(a_report(at=1000.0)) for _ in range(5)}
    assert len(ids) == 5 and len(reports.all()) == 5


def test_the_last_report_about_a_session(reports):
    assert reports.last_for("0123456789ab") is None
    reports.save(a_report(at=1000.0))
    last = reports.save(a_report(at=3000.0))
    reports.save(a_report(at=4000.0, session=dict(SESSION, id="ffffffffffff")))
    assert reports.last_for("0123456789ab")["id"] == last


def test_a_changed_report_is_told_from_an_intact_one(reports):
    made = reports.save(a_report(taste=2))
    assert intact(reports.load(made))
    path = reports.path(made)
    changed = json.loads(path.read_text())
    changed["outcome"] = "match"
    path.write_text(json.dumps(changed))
    assert not intact(reports.load(made))


def test_a_file_that_is_no_report_is_passed_over(reports):
    good = reports.save(a_report())
    folder = reports.path(good).parent
    (folder / "20260101-000000-abcdef.json").write_text("{broken")
    (folder / "20260101-000001-abcdef.json").write_text(json.dumps({"format": "something else"}))
    (folder / "20260101-000002-abcdef.json").write_text(json.dumps({"format": "oiv-report/3", "id": "20260101-000002-abcdef"}))
    (folder / "notes.txt").write_text("not mine")
    assert [r["id"] for r in reports.all()] == [good]
    assert reports.load("20260101-000000-abcdef") is None and reports.load("../settings") is None and reports.load("nothing") is None


def test_a_report_of_the_format_before_this_one_is_still_read(reports):
    """Its numbers mean something else, so whoever shows it has to know which format it is in."""
    older = {"format": "oiv-report/1", "id": "20260101-000003-abcdef", "at": 5.0, "outcome": "match"}
    path = reports.path(older["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(older))
    assert FORMATS == ("oiv-report/1", "oiv-report/2") and reports.load(older["id"])["format"] == "oiv-report/1"
    assert [r["id"] for r in reports.all()] == [older["id"]]


def test_a_file_nested_deeper_than_the_parser_reads_is_passed_over(reports):
    good = reports.save(a_report())
    (reports.path(good).parent / "20260101-000000-abcdef.json").write_text("[" * 100_000)
    assert [r["id"] for r in reports.all()] == [good]


def test_half_of_a_two_part_character_in_a_name_keeps_no_report_from_being_saved(reports):
    made = reports.save(a_report(session=dict(SESSION, source="past \ud83d")))
    assert reports.load(made)["session"]["source"] == "past \ufffd" and intact(reports.load(made))


def test_forgetting_a_report(reports):
    made = reports.save(a_report())
    reports.forget(made)
    assert reports.all() == [] and reports.load(made) is None
    reports.forget(made)


def test_numbers_that_json_does_not_know_are_left_out(reports):
    result = judged()
    odd = result.parts[2].detail
    odd["trail"][0] = float("nan")
    report = make(result, at=1.0, host="Alpha", model="m", session=None, names=NAMES, reference={})
    made = reports.save(report)
    assert reports.load(made)["mechanisms"][2]["detail"]["trail"][0] is None
