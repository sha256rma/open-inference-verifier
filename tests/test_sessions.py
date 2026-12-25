import json
import sqlite3

import pytest

from conftest import DECOY_SECRETS, line, write_jsonl
from oiv.config import Source
from oiv.sessions.probe_runs import discover, load_turns, read_page, read_raw
from oiv.sessions.proxy_db import ProxyDb
from oiv.store import Store


def source(world, **changes):
    base = dict(name="past", runs=world / "runs", questions=world / "questions.json", routes=world / "routes.json",
                proxy_db=world / "state" / "proxy.db", model="model-x", via=None, settings={})
    base.update(changes)
    return Source(**base)


def by_route(sessions):
    return {s.route: s for s in sessions}


def test_each_run_file_is_one_session(world):
    sessions = discover(source(world))
    assert sorted((s.tag, s.route) for s in sessions) == [("audit1", "fp8_beta-fp8"), ("audit1", "wl_node-a_alpha")]


def test_a_flat_folder_gives_sessions_without_a_tag(world):
    sessions = discover(source(world, runs=world / "flat", routes=None, proxy_db=None, model=None, via="hub"))
    assert [(s.tag, s.route) for s in sessions] == [(None, "gamma")]


def test_session_ids_are_stable_and_distinct(world):
    first, again = discover(source(world)), discover(source(world))
    assert [s.id for s in first] == [s.id for s in again]
    assert len({s.id for s in first}) == 2


def test_route_details_follow_the_file_name_rule(world):
    sessions = by_route(discover(source(world)))
    assert sessions["wl_node-a_alpha"].route_info["endpoint"] == "alpha"
    assert sessions["fp8_beta-fp8"].route_info["group"] == "declares fp8"


def test_summary_counts_answers_failures_cost_and_hosts(world):
    s = by_route(discover(source(world)))["wl_node-a_alpha"]
    assert (s.turns, s.ok, s.failed) == (4, 3, 1)
    assert s.providers == {"hub:Alpha": 3}
    assert s.models == {"vendor/model-x": 3}
    assert (s.started, s.ended) == (1000.0, 1003.0)
    assert (s.created, s.updated) == (1000.0, 1003.0) and (s.project, s.preview) == (None, "")  # the first answer and the last
    assert s.cost == pytest.approx(120.0) and s.cost_unit == "msat"
    assert s.with_probabilities == 2
    assert s.claimed_model == "model-x"
    assert s.reasoning is False


def test_sessions_that_report_reasoning_tokens_count_as_reasoning(world):
    assert by_route(discover(source(world)))["fp8_beta-fp8"].reasoning is True


def test_a_source_without_a_model_takes_the_reported_one(world):
    s = discover(source(world, runs=world / "flat", routes=None, proxy_db=None, model=None))[0]
    assert s.claimed_model == "vendor/model-y"
    assert s.cost_unit == "usd"


def test_turns_keep_what_the_line_saved(world):
    s = by_route(discover(source(world)))["wl_node-a_alpha"]
    turns = load_turns(s)
    first = turns[0]
    assert (first.index, first.question, first.test, first.ok) == (0, "t1-fruit", "t1", True)
    assert first.answer == "Pear" and first.prompt_tokens == 12 and first.provider == "hub:Alpha"
    assert first.response_id == "resp-1"
    assert first.first_token == {"Pe": -0.1, "Apple": -2.5}
    assert first.logprob_tokens == 2


def test_prompt_text_and_settings_come_from_the_question_file(world):
    s = by_route(discover(source(world)))["wl_node-a_alpha"]
    turn = load_turns(s)[3]
    assert turn.prompt == "Continue this paragraph about rivers."
    assert turn.settings == {"temperature": 1.0, "max_tokens": 20}


def test_source_settings_override_the_question_file(world):
    s = by_route(discover(source(world, settings={"t3": {"temperature": 0.5, "max_tokens": 50}})))["wl_node-a_alpha"]
    assert load_turns(s)[3].settings == {"temperature": 0.5, "max_tokens": 50}


def test_failed_lines_become_failed_turns(world):
    s = by_route(discover(source(world)))["wl_node-a_alpha"]
    failed = load_turns(s)[2]
    assert failed.ok is False and failed.status == 429
    assert failed.answer is None and failed.error == "upstream said no"
    assert failed.first_token is None


def test_raw_lines_can_be_read_by_position(world):
    s = by_route(discover(source(world)))["wl_node-a_alpha"]
    raw = read_raw(s, start=1, count=2)
    assert [r["q"] for r in raw] == ["t1-tool", "t3-rivers"]
    assert raw[0]["lp"][0][0] == "Rake"


def test_a_page_of_turns_comes_with_its_saved_lines(world):
    s = by_route(discover(source(world)))["wl_node-a_alpha"]
    page = read_page(s, start=1, count=2)
    assert [(turn.index, turn.question, raw["q"]) for turn, raw in page] == [(1, "t1-tool", "t1-tool"), (2, "t3-rivers", "t3-rivers")]
    assert page[0][0].prompt == "Name one tool. One word." and page[1][0].ok is False
    assert read_page(s, start=3, count=50)[0][0].answer == " Rivers carry silt to the sea"
    assert read_page(s, start=4, count=50) == [] and read_page(s, start=-3, count=1)[0][0].index == 0


def test_pages_number_turns_the_way_the_whole_file_does(world):
    path = world / "runs" / "audit1" / "wl_node-a_alpha.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([lines[0], "not json", "[1, 2]", "", *lines[1:]]) + "\n", encoding="utf-8")
    s = by_route(discover(source(world)))["wl_node-a_alpha"]
    whole = load_turns(s)
    assert len(whole) == 4 and [turn for turn, _ in read_page(s, 0, 10)] == whole
    assert [turn for turn, _ in read_page(s, 2, 1)] == whole[2:3]


def test_a_page_is_read_fresh_after_the_file_grows(world):
    path = world / "runs" / "audit1" / "wl_node-a_alpha.jsonl"
    s = by_route(discover(source(world)))["wl_node-a_alpha"]
    assert len(read_page(s, 0, 10)) == 4
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line("t1-tool", "Saw", ts=1004.0)) + "\n")
    assert [turn.answer for turn, _ in read_page(s, 4, 10)] == ["Saw"]


def test_lifecycle_rows_join_by_response_id(world):
    db = ProxyDb(world / "state" / "proxy.db")
    rows = db.lifecycle(["resp-1", "resp-missing"])
    assert set(rows) == {"resp-1"}
    found = rows["resp-1"]
    assert found["request"]["outcome"] == "succeeded" and found["request"]["retry_count"] == 1
    assert [a["http_status"] for a in found["attempts"]] == [502, 200]
    assert [e["type"] for e in found["events"]] == ["attempt_started", "attempt_failed"]
    assert found["usage"]["total_msats"] == 40.0


def test_lifecycle_never_returns_other_tables(world):
    db = ProxyDb(world / "state" / "proxy.db")
    text = repr(db.lifecycle(["resp-1"]))
    assert not any(secret in text for secret in DECOY_SECRETS)


def test_proxy_db_cannot_write(world):
    db = ProxyDb(world / "state" / "proxy.db")
    with pytest.raises(sqlite3.OperationalError):
        db._connection.execute("DELETE FROM requests")


def test_missing_proxy_db_gives_no_rows(world):
    assert ProxyDb(world / "state" / "absent.db").lifecycle(["resp-1"]) == {}


def test_a_summary_in_the_cache_holds_no_prompt_and_no_answer(world, tmp_path):
    write_jsonl(world / "runs" / "audit1" / "leaky.jsonl", [line("t1-fruit", f"Pear {DECOY_SECRETS[2]}", ts=5000.0)])
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    sessions = discover(source(world), store)
    kept = " ".join(row[0] for row in sqlite3.connect(tmp_path / "cache" / "oiv.sqlite").execute("SELECT value FROM kept"))
    assert len(store.keys("summary")) == 3 and "leaky" in kept
    for session in sessions:
        for turn in load_turns(session):
            assert turn.prompt not in kept and (not turn.answer or turn.answer not in kept), session.route
    assert DECOY_SECRETS[2] not in kept and "sk-or-" not in kept


def test_a_removed_run_file_takes_its_cached_rows_with_it(world, tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    first = by_route(discover(source(world), store))
    gone, stays = first["fp8_beta-fp8"], first["wl_node-a_alpha"]
    store.put("replay", gone.id, "f", {"firings": []})
    store.put("replay", stays.id, "f", {"firings": []})
    gone.path.unlink()
    assert [s.route for s in discover(source(world), store)] == ["wl_node-a_alpha"]
    assert store.keys("summary") == [str(stays.path)]
    assert store.get("replay", gone.id, "f") is None and store.get("replay", stays.id, "f") == {"firings": []}


def test_cached_rows_stay_while_the_whole_runs_folder_is_away(world, tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    discover(source(world), store)
    (world / "runs").rename(world / "runs-away")
    assert discover(source(world), store) == []
    assert len(store.keys("summary")) == 2
