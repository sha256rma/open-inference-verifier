"""One press of the button, from the answers to a report."""
import dataclasses

import pytest

from conftest import line, write_jsonl
from helpers import Maker, make_reference
from oiv.config import load_config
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
    folder.save(make_reference(), tmp_path / "references" / "model-x")
    for name, maker in (("honest", Maker()), ("tilted", Maker(tilt=0.3))):
        write_jsonl(tmp_path / "runs" / f"{name}.jsonl", [
            line(a.question, a.text, ts=1000.0 + i, pt=a.prompt_tokens, first=a.first_token) for i, a in enumerate(maker.answers(20, seed=5))])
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


def test_a_press_ends_in_a_report(world):
    library, sessions = opened(world)
    honest, tilted = press(library, sessions["honest"]), press(library, sessions["tilted"])
    assert honest["outcome"] == "match" and tilted["outcome"] == "differs"
    assert honest["host"] == "Alpha" and honest["session"]["id"] == sessions["honest"].id and honest["model"] == "vendor/model-x"
    assert [m["name"] for m in honest["mechanisms"]] == ["Token count", "First-token probabilities", "Text audit"]
    assert {m["by"] for m in honest["mechanisms"]} == {"Example Lab"}
    assert honest["reference"][0]["id"] == "model-x.maker" and honest["reference"][0]["label"] == "the maker's service"
    assert honest["reference"][0]["by"] == "Example Lab" and honest["reference"][0]["digest"]
    assert intact(honest) and honest["answers"] == honest["total"] == 100 and honest["asked"] is None


def test_the_work_is_told_as_it_goes(world):
    library, sessions = opened(world)
    job = Told()
    press(library, sessions["tilted"], job=job)
    stages = [view.get("stage") for _, view in job.heard]
    assert stages[0] == "loading" and "judging" in stages and stages[-1] == "done"
    counts = [view["answers"] for _, view in job.heard if view.get("stage") == "judging"]
    assert counts == sorted(counts) and len(set(counts)) > 20 and counts[-1] == 100
    found = [view["found"] for _, view in job.heard if view.get("stage") == "judging"]
    assert set(found[-1]) == {"token-count", "first-token", "text-audit"}
    assert found[0]["text-audit"][0]["outcome"] == "not-enough" and found[-1]["text-audit"][0]["outcome"] == "differs"
    assert job.view["report"] and job.view["outcome"] == "differs"
    assert "outcome" not in job.heard[-2][1] or job.heard[-2][1]["outcome"] is None, "the outcome comes last"


def test_only_what_was_chosen_runs(world):
    library, sessions = opened(world)
    report = press(library, sessions["tilted"], chosen={"token-count"})
    assert [m["method"] for m in report["mechanisms"]] == ["token-count"] and report["outcome"] == "match"


def test_a_mark_of_ones_own_counts(world):
    library, sessions = opened(world)
    library.set_mark("text-audit", "text-audit", 1000.0)
    report = press(library, sessions["tilted"], chosen={"text-audit"})
    assert report["outcome"] == "match" and report["mechanisms"][0]["mark"] == 1000.0


def test_two_references_in_one_press(world):
    library, sessions = opened(world)
    other = make_reference(seed=12)
    other.id, other.model, other.label = "mine", "vendor/model-x", "my reference"
    folder.save(other, library.home.place("references", "mine"))
    library.add("My model X", ["token-count", "text-audit"], "mine")
    job = Told()
    report = press(library, sessions["tilted"], job=job)
    assert [(m["name"], m["by"]) for m in report["mechanisms"]] == [
        ("Token count", "Example Lab"), ("First-token probabilities", "Example Lab"), ("Text audit", "Example Lab"),
        ("My model X, token count", "Yourself"), ("My model X, text audit", "Yourself")]
    assert [r["id"] for r in report["reference"]] == ["model-x.maker", "mine"]
    assert report["outcome"] == "differs"
    counts = [view["answers"] for _, view in job.heard if view.get("stage") == "judging"]
    assert counts == sorted(counts) and counts[-1] == 200 == job.view["total"], "both rounds count as one stretch of work"


def test_a_mechanism_that_cannot_run_is_in_the_report_with_the_reason(world):
    library, sessions = opened(world)
    bare = dataclasses.replace(sessions["honest"], with_probabilities=0)
    turns = [dataclasses.replace(t, first_token=None) for t in load_turns(bare)]
    choices = library.choices(bare, {t.question for t in turns})
    subject = Subject(bare.id, "Alpha", "vendor/model-x", "past", "probe-run", None)
    report = Reports(library.home).load(verify(library, Reports(library.home), subject, choices, turns, Told(), exclude=bare.digest))
    part = {m["method"]: m for m in report["mechanisms"]}["first-token"]
    assert part["outcome"] == "cannot" and "probabilities" in part["why"] and report["outcome"] == "match"


def test_nothing_that_can_run_is_refused(world):
    library, sessions = opened(world)
    library.trust(OWN)
    with pytest.raises(ValueError, match="mechanism"):
        verify(library, Reports(library.home), Subject("x", "Alpha", "m", "past", "probe-run", None), [], [], Told())
