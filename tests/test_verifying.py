"""One press of the button, from the answers to a report."""
import dataclasses

import pytest

from conftest import line, write_jsonl
from helpers import Source, wide_reference
from oiv.config import load_config
from oiv.evidence import in_turn
from oiv.home import Home
from oiv.library import OWN, Library
from oiv.references import folder
from oiv.reports import Reports, intact
from oiv.sessions.probe_runs import discover, load_turns
from oiv.store import Store
from oiv.verifying import Subject, verify

CONFIG = """
[studio]
cache = "{root}/cache"
data = "{root}/data"

[service]
name = "Example Lab"

[[source]]
name = "past"
runs = "{root}/runs"
model = "vendor/model-x"

[[reference]]
id = "model-x.maker"
label = "the maker's service"
model = "vendor/model-x"
path = "{root}/references/model-x"
"""


class Told:
    """Stands in for a job and keeps everything it was told."""

    def __init__(self):
        self.said, self.view, self.heard = "", {}, []

    def tell(self, said=None, **view):
        self.said = said if said is not None else self.said
        self.view = {**self.view, **view}
        self.heard.append((self.said, self.view))


@pytest.fixture
def world(tmp_path):
    folder.save(wide_reference(honest=3), tmp_path / "references" / "model-x")
    for name, source in (("same", Source()), ("other", Source(taste=2))):
        write_jsonl(tmp_path / "runs" / f"{name}.jsonl", [
            line(a.question, a.text, ts=1000.0 + i, pt=a.prompt_tokens, first=a.first_token) for i, a in enumerate(source.answers(8, seed=5))])
    (tmp_path / "config.toml").write_text(CONFIG.format(root=tmp_path))
    return tmp_path


def opened(world):
    config = load_config(world / "config.toml")
    store = Store(config.cache / "oiv.sqlite")
    library = Library(config, Home(config.data), store)
    return library, {s.route: s for source in config.sources for s in discover(source, store)}


def press(library, session, chosen=None, job=None):
    turns = load_turns(session)
    choices = [c for c in library.choices(session, {t.question for t in turns}) if chosen is None or c.mechanism.id in chosen]
    subject = Subject(session.id, "Alpha", session.claimed_model, "past", "probe-run", session.started)
    return Reports(library.home).load(verify(library, Reports(library.home), subject, choices, turns, job or Told(), exclude=session.digest))


def scale(report, place=-1):
    return [m for m in report["mechanisms"] if m["method"] == "text-audit"][place]


def test_a_press_ends_in_a_report(world):
    library, sessions = opened(world)
    same, other = press(library, sessions["same"]), press(library, sessions["other"])
    assert same["outcome"] == "match" and other["outcome"] == "differs"
    assert same["host"] == "Alpha" and same["session"]["id"] == sessions["same"].id and same["model"] == "vendor/model-x"
    assert [m["name"] for m in same["mechanisms"]] == ["Token count", "First-token probabilities", "Text audit"]
    assert {m["by"] for m in same["mechanisms"]} == {"Example Lab"}
    assert same["reference"][0]["id"] == "model-x.maker" and same["reference"][0]["label"] == "the maker's service"
    assert same["reference"][0]["by"] == "Example Lab" and same["reference"][0]["digest"]
    assert intact(same) and same["asked"] is None


def test_a_report_says_how_few_answers_it_took(world):
    library, sessions = opened(world)
    same, other = press(library, sessions["same"]), press(library, sessions["other"])
    assert same["total"] == other["total"] == 400 and other["answers"] < 20 and same["answers"] < 200
    for report in (same, other):
        found = scale(report)
        assert found["answers"] == report["answers"] == len(found["detail"]["trail"]) and found["unit"] == "points" and found["mark"] == 20.0
        assert abs(found["value"]) >= 20.0


def test_the_same_session_is_read_the_same_way_every_time(world):
    library, sessions = opened(world)
    first, second = press(library, sessions["same"]), press(library, sessions["same"])
    assert scale(first)["detail"] == scale(second)["detail"] and sessions["same"].id in scale(first)["detail"]["seed"]


def test_the_work_is_told_as_it_goes(world):
    library, sessions = opened(world)
    job = Told()
    report = press(library, sessions["other"], job=job)
    stages = [view.get("stage") for _, view in job.heard]
    assert stages[0] == "loading" and "judging" in stages and stages[-1] == "done"
    counts = [view["answers"] for _, view in job.heard if view.get("stage") == "judging"]
    assert counts == sorted(counts) and counts[0] == 1 and counts[-1] == report["answers"]
    assert all(view["total"] == 400 for _, view in job.heard)
    found = [view["found"] for _, view in job.heard if view.get("stage") == "judging"]
    assert set(found[-1]) == {"token-count", "first-token", "text-audit"}
    assert found[0]["text-audit"][0]["outcome"] == "not-enough" and found[-1]["text-audit"][0]["outcome"] == "differs"
    assert [len(view["text-audit"][0]["detail"]["trail"]) for view in found][:3] == [1, 2, 3], "the pointer can be followed answer by answer"
    assert job.view["report"] and job.view["outcome"] == "differs"
    assert "outcome" not in job.heard[-2][1] or job.heard[-2][1]["outcome"] is None, "the outcome comes last"


def test_only_what_was_chosen_runs(world):
    library, sessions = opened(world)
    report = press(library, sessions["other"], chosen={"text-audit"})
    assert [m["method"] for m in report["mechanisms"]] == ["text-audit"] and report["outcome"] == "differs"


def test_what_a_host_reports_about_itself_decides_nothing(world):
    library, sessions = opened(world)
    report = press(library, sessions["other"], chosen={"token-count", "first-token"})
    assert [(m["method"], m["outcome"]) for m in report["mechanisms"]] == [("token-count", "same"), ("first-token", "other")]
    assert report["outcome"] == "unclear" and report["answers"] == report["total"] == 400


def test_a_line_of_ones_own_counts(world):
    library, sessions = opened(world)
    usual = press(library, sessions["same"], chosen={"text-audit"})
    library.set_mark("text-audit", "text-audit", 40.0)
    far = press(library, sessions["same"], chosen={"text-audit"})
    assert far["outcome"] == "match" and scale(far)["mark"] == 40.0 and scale(far)["value"] >= 40.0 and far["answers"] > usual["answers"]
    library.set_mark("text-audit", "text-audit", 10.0)
    near = press(library, sessions["same"], chosen={"text-audit"})
    assert scale(near)["mark"] == 10.0 and near["answers"] < usual["answers"]
    assert scale(near)["detail"]["trail"] == scale(usual)["detail"]["trail"][:near["answers"]]


def test_a_mark_that_is_no_line_of_the_scale_is_passed_over(world):
    library, sessions = opened(world)
    usual = press(library, sessions["same"], chosen={"text-audit"})
    library.home.set("marks", {"text-audit": {"text-audit": 2.772}})  # what an older version kept for the measure before this one
    assert scale(press(library, sessions["same"], chosen={"text-audit"}))["detail"] == scale(usual)["detail"]


def added(library, name, taste, seed=12):
    other = wide_reference(taste=taste, seed=seed)
    other.id, other.model, other.label = name, "vendor/model-x", name
    folder.save(other, library.home.place("references", name))
    return library.add(name.title(), ["token-count", "text-audit"], name)


def test_two_references_in_one_press(world):
    library, sessions = opened(world)
    added(library, "mine", taste=1)
    job = Told()
    report = press(library, sessions["other"], job=job)
    assert [(m["name"], m["by"]) for m in report["mechanisms"]] == [
        ("Token count", "Example Lab"), ("First-token probabilities", "Example Lab"), ("Text audit", "Example Lab"),
        ("Mine, token count", "Yourself"), ("Mine, text audit", "Yourself")]
    assert [r["id"] for r in report["reference"]] == ["model-x.maker", "mine"]
    assert report["outcome"] == "differs" and report["total"] == 400, "a session's answers are there once, however many references read them"
    assert report["answers"] == max(scale(report, 0)["answers"], scale(report, 1)["answers"]), "as many as the reading took that needed the most"
    counts = [view["answers"] for _, view in job.heard if view.get("stage") == "judging"]
    assert counts == sorted(counts) and counts[-1] == report["answers"] and all(view["total"] == 400 for _, view in job.heard)


def test_answers_that_match_one_honest_source_of_the_model_match(world):
    library, sessions = opened(world)
    added(library, "elsewhere", taste=2)
    report = press(library, sessions["other"])
    assert [scale(report, 0)["outcome"], scale(report, 1)["outcome"]] == ["differs", "match"] and report["outcome"] == "match"


def test_a_mechanism_that_cannot_run_is_in_the_report_with_the_reason(world):
    library, sessions = opened(world)
    bare = dataclasses.replace(sessions["same"], with_probabilities=0)
    turns = [dataclasses.replace(t, first_token=None) for t in load_turns(bare)]
    choices = library.choices(bare, {t.question for t in turns})
    subject = Subject(bare.id, "Alpha", "vendor/model-x", "past", "probe-run", None)
    report = Reports(library.home).load(verify(library, Reports(library.home), subject, choices, turns, Told(), exclude=bare.digest))
    part = {m["method"]: m for m in report["mechanisms"]}["first-token"]
    assert part["outcome"] == "cannot" and "probabilities" in part["why"] and report["outcome"] == "match"


def test_a_host_that_is_asked_is_read_as_its_answers_come_and_told_when_no_more_are_needed(world):
    library, sessions = opened(world)
    turns = load_turns(sessions["other"])
    choices = [dataclasses.replace(c, how="ask") for c in library.choices(sessions["other"], {t.question for t in turns})]
    said = []

    def ask(reference, methods, so_far):
        got = []
        for turn in in_turn(turns):
            got.append(turn)
            said.append(so_far(got, said="Asking Alpha", asked="run-1", most=len(turns)))
            if said[-1]:
                break
        return got, {"run": "run-1", "answers": len(got), "dollars": 0.01}

    job, reports = Told(), Reports(library.home)
    subject = Subject("s", "Alpha", "vendor/model-x", "past", "opencode", None)
    report = reports.load(verify(library, reports, subject, choices, [], job, ask=ask))
    assert report["outcome"] == "differs" and report["asked"] == {"run": "run-1", "answers": len(said), "dollars": 0.01}
    assert said[-1] is True and said.count(True) == 1 and len(said) < 20 and report["answers"] == len(said)
    assert "/asked/" in scale(report)["detail"]["seed"]
    assert {part["run"] for part in report["mechanisms"]} == {"run-1"}, "each part names the run that holds what it read"
    asking = [view for _, view in job.heard if view.get("stage") == "asking"]
    assert [view["answers"] for view in asking] == [*range(1, len(said) + 1), len(said)], "it looks once more at what came after its last look"
    assert asking[-1]["asked"] == "run-1" and asking[-1]["most"] == 400


def test_nothing_that_can_run_is_refused(world):
    library, sessions = opened(world)
    library.trust(OWN)
    with pytest.raises(ValueError, match="mechanism"):
        verify(library, Reports(library.home), Subject("x", "Alpha", "m", "past", "probe-run", None), [], [], Told())
