import json

import pytest

from conftest import build_audit_world
from oiv.config import load_config
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.pipeline import load_reference
from oiv.sessions.probe_runs import discover, load_turns
from oiv.validate import render, validate

PER_TEST = {"t1": 8, "t3": 8, "t4": 8}


@pytest.fixture(scope="module")
def stored_world(tmp_path_factory):
    """The made-up audit plus score files written as an earlier scoring run would have left them."""
    root = build_audit_world(tmp_path_factory.mktemp("stored"))
    config = load_config(root / "config.toml")
    reference = load_reference(config.references[0])
    text, first, count = TextAudit(reference), FirstToken(reference), TokenCount(reference)
    profile = {q: PER_TEST[q.split("-")[0]] for q in reference.run.texts()}
    mean, spread, _ = text.moments("halves", profile)
    honest_full = [first.score(_requests(run.answers)).value for run in reference.honest]
    threshold = 3 * max(first.half_baseline + honest_full)
    audits, honest, rows = [], [], []
    for session in discover(config.sources[0]):
        if session.tag in ("ref", "audit_thinking"):
            continue
        turns = [t for t in load_turns(session) if t.ok]
        answers, lists, counts = {}, {}, {}
        for t in turns:
            answers.setdefault(t.question, []).append(t.answer)
            if t.first_token is not None:
                lists.setdefault(t.question, []).append(t.first_token)
            counts.setdefault(t.question, []).append(t.prompt_tokens)
        as_ran = text.score(answers, baseline="halves", profile=profile)
        audits.append({"path": session.route, "tag": session.tag, "score": as_ran.value, "flag": as_ran.outcome == "differs",
                       "z": as_ran.detail["z"], "prompt_token_mismatch_questions": count.score(counts).value})
        honest.append({"path": session.route, "tag": session.tag, "score": text.score(answers, baseline="honest", profile=profile).value})
        rows.append({"path": session.route, "tag": session.tag, "all": first.score(lists).value, "n": len(turns)})
    scores = root / "scores"
    scores.mkdir()
    (scores / "text.json").write_text(json.dumps({"baseline": {"mean": mean, "sd": spread}, "margin": 2.772, "audits": audits}))
    (scores / "honest.json").write_text(json.dumps(honest))
    (scores / "first.json").write_text(json.dumps({"baseline_halves": first.half_baseline, "threshold": threshold, "rows": rows}))
    with (root / "config.toml").open("a") as handle:
        handle.write(f"""
[[validation]]
reference = "model-x.maker"
source = "past"
text_audit = "{scores}/text.json"
text_audit_honest = "{scores}/honest.json"
first_token = "{scores}/first.json"
answers = {{ t1 = 8, t3 = 8, t4 = 8 }}
""")
    return root


def _requests(answers):
    out = {}
    for a in answers:
        if a.first_token is not None:
            out.setdefault(a.question, []).append(a.first_token)
    return out


def test_scores_that_agree_with_the_stored_files_are_reported_as_agreeing(stored_world):
    report = validate(load_config(stored_world / "config.toml"))
    assert {s.name: (s.compared, s.calls_agree) for s in report.sections} == {
        "Text audit, baseline as it ran": (27, 27), "Text audit, honest-run baseline": (27, 27),
        "First-token probabilities": (27, 27), "Prompt token counts": (27, 27)}
    assert all(s.largest < 1e-9 for s in report.sections) and report.agrees
    assert all(abs(found - stored) < 1e-12 for _, stored, found in report.constants)


def test_a_changed_score_and_a_changed_call_are_listed(stored_world, tmp_path):
    scores = json.loads((stored_world / "scores" / "text.json").read_text())
    scores["audits"][3]["score"] += 0.25
    scores["audits"][5]["flag"] = not scores["audits"][5]["flag"]
    changed = tmp_path / "text.json"
    changed.write_text(json.dumps(scores))
    config_text = (stored_world / "config.toml").read_text().replace(f"{stored_world}/scores/text.json", str(changed))
    (tmp_path / "config.toml").write_text(config_text)
    report = validate(load_config(tmp_path / "config.toml"))
    section = report.sections[0]
    assert (section.compared, section.calls_agree) == (27, 26) and section.largest == pytest.approx(0.25)
    assert not report.agrees
    differing = [r for r in section.rows if abs(r.difference) > 1e-9 or r.stored_call != r.found_call]
    assert sorted((r.tag, r.route) for r in differing) == sorted(
        (scores["audits"][i]["tag"], scores["audits"][i]["path"]) for i in (3, 5))
    text = render(report)
    assert "26 of 27 calls agree" in text and "largest difference 0.25" in text


def test_a_stored_session_with_no_file_is_reported_not_skipped(stored_world, tmp_path):
    scores = json.loads((stored_world / "scores" / "honest.json").read_text())
    scores.append({"path": "wl_node_gone", "tag": "audit9", "score": 1.0})
    changed = tmp_path / "honest.json"
    changed.write_text(json.dumps(scores))
    (tmp_path / "config.toml").write_text(
        (stored_world / "config.toml").read_text().replace(f"{stored_world}/scores/honest.json", str(changed)))
    report = validate(load_config(tmp_path / "config.toml"))
    assert report.missing == [("audit9", "wl_node_gone")] and not report.agrees


def test_no_validation_section_says_so(audit_world):
    report = validate(load_config(audit_world / "config.toml"))
    assert report.sections == [] and "No stored scores" in render(report)
