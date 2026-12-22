import os

import pytest

from conftest import build_audit_world
from oiv.pipeline import Workspace


@pytest.fixture(scope="module")
def workspace(audit_world):
    ws = Workspace.open(audit_world / "config.toml")
    ws.run(workers=0)
    return ws


def find(ws, tag, route):
    (session,) = [s for s in ws.sessions if s.tag == tag and s.route == route]
    return ws.outcomes[session.id]


def test_every_run_file_becomes_a_session_newest_first(workspace):
    assert len(workspace.sessions) == 1 + 5 + 8 + 14 + 1 + 1
    started = [s.started for s in workspace.sessions]
    assert started == sorted(started, reverse=True)


def test_the_reference_run_is_not_scored(workspace):
    outcome = find(workspace, "ref", "wl_node_maker")
    assert outcome.verdict.text == "This session is the reference" and outcome.firings == [] and outcome.db is None


def test_a_session_of_another_model_has_no_reference(workspace):
    outcome = find(workspace, None, "gamma")
    assert outcome.verdict.text == "No reference loaded for this model" and outcome.reference is None


def test_a_reference_applies_only_to_sessions_in_its_reasoning_mode(workspace):
    assert find(workspace, "audit_thinking", "wl_node_same0").verdict.kind == "no-reference"


def test_hosts_on_the_makers_service_match_and_the_others_differ(workspace):
    kinds = {}
    for s in workspace.sessions:
        outcome = workspace.outcomes[s.id]
        if outcome.role == "scored":
            kinds.setdefault(s.provider.split(":")[1][:5], set()).add(outcome.verdict.kind)
    assert kinds == {"api.m": {"match"}, "Maker": {"match"}, "Other": {"differs"}}
    assert find(workspace, "audit1", "fp8_other3").verdict.text == "Differs from Maker's service"


def last(outcome, mechanism):
    return [f for f in outcome.firings if f.mechanism == mechanism][-1]


def test_rates_leave_out_every_session_of_the_same_route(workspace):
    through_router = last(find(workspace, "audit2", "wl_node_same1"), "text-audit")
    assert (through_router.same, through_router.other, through_router.bucket) == ((11, 11), (0, 14), 40)
    honest = last(find(workspace, "self2", "wl_node_maker"), "text-audit")
    assert (honest.same, honest.other) == ((8, 8), (0, 14))
    other = last(find(workspace, "audit1", "fp8_other6"), "text-audit")
    assert (other.same, other.other) == ((0, 13), (12, 12)) and other.db < -3


def test_a_session_counts_its_strongest_reading_once(workspace):
    outcome = find(workspace, "audit1", "wl_node_same2")
    latest = {f.rule: f for f in outcome.firings}
    assert len(latest) == 3 and all(f.db > 3 for f in latest.values())
    assert outcome.db == max(f.db for f in latest.values()) == outcome.strongest.db
    assert outcome.db < sum(f.db for f in latest.values())


def test_an_honest_run_is_left_out_of_its_own_baseline(workspace):
    assert last(find(workspace, "self3", "wl_node_maker"), "text-audit").detail["baseline_runs"] == 4
    assert last(find(workspace, "audit1", "wl_node_same3"), "text-audit").detail["baseline_runs"] == 5


def test_the_running_result_is_kept_as_a_trail_that_ends_at_the_verdict(workspace):
    outcome = find(workspace, "audit2", "fp8_other0")
    assert outcome.trail[-1]["kind"] == outcome.verdict.kind == "differs"
    assert outcome.trail[-1]["db"] == outcome.db
    assert [step["turn"] for step in outcome.trail] == sorted(step["turn"] for step in outcome.trail)


def test_failed_prompts_are_kept_in_the_session_but_not_scored(workspace):
    outcome = find(workspace, "audit1", "wl_node_same0")
    assert (outcome.session.turns, outcome.session.failed) == (42, 1)
    assert last(outcome, "text-audit").answers == 41


def test_sessions_get_titles_that_tell_repeated_hosts_apart(workspace):
    title, second = workspace.titles[find(workspace, "audit1", "wl_node_same2").session.id]
    assert title == "Maker via Hub" and "route 3 of 4" in second
    assert workspace.titles[find(workspace, "audit1", "fp8_other2").session.id][0] == "Other2 via Hub"


def test_replays_come_from_the_cache_until_a_file_or_the_rules_change(tmp_path):
    root = build_audit_world(tmp_path / "world")
    first = Workspace.open(root / "config.toml")
    scored = [s.id for s in first.sessions if first.outcomes[s.id].role == "scored"]
    assert sorted(first.pending) == sorted(scored) and len(scored) == 27
    seen = []
    first.run(workers=0, progress=lambda done, total: seen.append((done, total)))
    assert seen[-1] == (27, 27) and first.pending == []

    again = Workspace.open(root / "config.toml")
    assert again.pending == []
    assert {i: (o.verdict.text, o.db) for i, o in again.outcomes.items()} == {i: (o.verdict.text, o.db) for i, o in first.outcomes.items()}

    touched = root / "runs" / "audit1" / "fp8_other4.jsonl"
    os.utime(touched, (touched.stat().st_atime, touched.stat().st_mtime + 5))
    changed = Workspace.open(root / "config.toml")
    assert [changed.outcomes[i].session.path for i in changed.pending] == [touched]
    assert changed.outcomes[changed.pending[0]].verdict.text == "Not replayed yet"

    (root / "rules.toml").write_text((root / "rules.toml").read_text().replace("every = 20", "every = 10"), encoding="utf-8")
    assert sorted(Workspace.open(root / "config.toml").pending) == sorted(scored)


def test_worker_processes_give_the_same_results(tmp_path, workspace):
    root = build_audit_world(tmp_path / "world")
    parallel = Workspace.open(root / "config.toml")
    parallel.run(workers=2)
    key = lambda ws: sorted((s.tag or "", s.route, ws.outcomes[s.id].verdict.text, ws.outcomes[s.id].db) for s in ws.sessions)
    assert key(parallel) == key(workspace)
