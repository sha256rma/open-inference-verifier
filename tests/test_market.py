"""The daily list of open models. Another program writes one file a day, and OIV reads them and never fills a gap."""
import json

import pytest

from oiv import market

WHY = "the page had no price"


def number(value, *files, why="", tier=None):
    """A number the way a day file holds it, with the raw files it came from or the reason it is missing."""
    made = {"value": value} | ({"tier": tier} if tier else {})
    return made | ({"why": why} if value is None else {"from": list(files)} if files else {"computed": True})


def model(id="lamp/oil-7b", rank=1, score=50.0, **change):
    """One model of a made-up day."""
    maker, _, name = id.partition("/")
    made = {
        "id": id, "name": f"{maker.title()}: {name}", "maker": maker, "hf_id": f"{maker}/{name}", "variants": [id], "rank": rank, "score": score,
        "demand": {"value": 2.5, "parts": {"providers": number(4, "ep.json.gz", tier=3), "downloads_30d_maker_repos": number(120_500, "hf.json.gz", tier=2),
                                           "openrouter_requests": number(None, why="nobody read them")}},
        "incentive": {"value": 4, "parts": {"median_output_usd_per_m": number(1.25, "ep.json.gz"), "official_bits_per_param": number(16.0, "hf.json.gz"),
                                            "saving_4bit_usd_per_m": number(0.9375)}},
        "feasibility": {"value": 5, "parts": {"official_size_gb": number(14.5, "hf.json.gz"), "smallest_maker_repo_gb": number(None, why="no other file"),
                                              "h100s_for_official": number(1)}},
        "context": {"declared_quantization": number({"fp8": 3, "bf16": 1}, "ep.json.gz"), "median_input_usd_per_m": number(0.2, "ep.json.gz"),
                    "reasoning_default_on": number(None, why="not stated"), "hf_likes": number(77, "hf.json.gz"), "hf_trending": number(3, "hf.json.gz")},
    }
    return {**made, **change}


def written(folder, day="2027-01-02", rows=None, cut=(), **change):
    """Writes a made-up day into a folder and returns the folder."""
    made = {"format": market.FORMAT, "day": day, "read_at": {"first": f"{day}T03:30:00+00:00", "last": f"{day}T03:36:00+00:00"},
            "method": {"version": "hot-score-2", "rule": "Demand x Incentive x Feasibility.", "terms_and_pace": "One read a second.", "script_sha256": "a" * 64, "built_at": f"{day}T03:37:00+00:00"},
            "raw": [{"key": "ep", "file": "ep.json.gz", "address": "https://api.example/ep", "sha256": "b" * 64, "bytes": 10, "read_at": f"{day}T03:30:00+00:00"},
                    {"key": "hf", "file": None, "address": "https://api.example/hf", "sha256": None, "bytes": 0, "read_at": None, "error": "not read that day"}],
            "rows": [model()] if rows is None else rows, "cut": list(cut)}
    path = folder / "days" / f"{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**made, **change}), encoding="utf-8")
    return folder


def test_the_days_are_listed_from_the_newest(tmp_path):
    for day in ("2026-12-31", "2027-01-02", "2027-01-01"):
        written(tmp_path, day)
    (tmp_path / "days" / "notes.json").write_text("{}")
    (tmp_path / "days" / "2027-13-40.json").write_text("{}")
    assert market.days(tmp_path) == ["2027-01-02", "2027-01-01", "2026-12-31"]
    assert market.days(tmp_path / "none") == []


def test_a_day_holds_its_models_its_method_and_what_failed(tmp_path):
    day = market.load(written(tmp_path, cut=[model("moss/tiny-1b", None, 8.0, cut_reason="one provider only")]), "2027-01-02")
    assert [one["id"] for one in day.rows] == ["lamp/oil-7b"] and [one["cut_reason"] for one in day.cut] == ["one provider only"]
    assert (day.read, day.failed) == (1, 1) and day.method["version"] == "hot-score-2" and day.at == "2027-01-02T03:36:00+00:00"


@pytest.mark.parametrize("change", [{"format": "oiv-hot-models/9"}, {"rows": {}}, {"rows": ["x"]}, {"rows": [{"id": 3}]}, {"method": None}, {"raw": 4}, {"day": "2027-01-01"}])
def test_a_file_of_another_shape_is_refused_with_its_name(tmp_path, change):
    with pytest.raises(market.MarketError, match="2027-01-02.json"):
        market.load(written(tmp_path, **change), "2027-01-02")


def test_a_broken_or_missing_file_is_refused(tmp_path):
    written(tmp_path)
    (tmp_path / "days" / "2027-01-02.json").write_text("{")
    for day in ("2027-01-02", "2027-01-03", "../../etc/passwd", ""):
        with pytest.raises(market.MarketError):
            market.load(tmp_path, day)


def test_a_rank_is_held_against_the_day_before(tmp_path):
    written(tmp_path, "2027-01-01", [model("a/one", 1), model("b/two", 2), model("c/three", 3)])
    written(tmp_path, "2027-01-02", [model("c/three", 1), model("a/one", 2), model("d/four", 3), model("b/two", 4)])
    assert market.moves(tmp_path, "2027-01-02") == {"c/three": 2, "a/one": -1, "b/two": -2, "d/four": None}
    assert market.moves(tmp_path, "2027-01-01") == {}, "the first day has nothing before it"


def test_a_day_before_that_cannot_be_read_gives_no_moves(tmp_path):
    written(tmp_path, "2027-01-01")
    written(tmp_path, "2027-01-02")
    (tmp_path / "days" / "2027-01-01.json").write_text("[]")
    assert market.moves(tmp_path, "2027-01-02") == {}


def test_the_tests_of_a_model_come_from_a_file_somebody_keeps_by_hand(tmp_path):
    assert market.tested(tmp_path) == {}
    kept = {"lamp/oil-7b": {"last_run": "2027-01-01", "report": "runs/one.md", "copies": {"4bit": {"median_responses": 12, "n_auth": 40}, "8bit": None},
                            "honest_called_fake": {"rate": 0.0, "upper95": 0.02}, "plan": "authenticate now"}}
    (tmp_path / "redteam.json").write_text(json.dumps(kept), encoding="utf-8")
    assert market.tested(tmp_path) == kept
    for broken in ("{", "[]", '{"lamp/oil-7b": 3}'):
        (tmp_path / "redteam.json").write_text(broken, encoding="utf-8")
        with pytest.raises(market.MarketError, match="redteam.json"):
            market.tested(tmp_path)
