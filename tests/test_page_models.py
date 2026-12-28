"""The daily list of open models, which only the admin sees. Every number on it comes from the file of the day."""
import json
import re

import pytest

from conftest import build_audit_world
from studio_kit import page, part, start, words
from test_market import model, number, written


@pytest.fixture
def world(tmp_path):
    """A made-up world whose config names a folder for the list. A test writes the days into it."""
    root = build_audit_world(tmp_path / "world")
    config = root / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("[studio]\n", f'[studio]\nmodels = "{root}/market"\n', 1), encoding="utf-8")
    (root / "market").mkdir()
    return root


def row(text: str, id: str) -> str:
    return words(re.search(rf'(?s)<tr data-key="{re.escape(id)}".*?</tr>', text)[0])


def test_only_the_admin_finds_the_list(world):
    written(world / "market")
    client = start(world)
    for path in ("/models", "/models/lamp/oil-7b"):
        assert client.get(path).status_code == 404 and '"/models"' not in page(client, "/")


def test_the_sidebar_names_it_once_the_config_names_a_folder(world, tmp_path):
    assert 'href="/models"' in page(start(world, admin=True), "/")
    client = start(build_audit_world(tmp_path / "other"), admin=True)
    assert 'href="/models"' not in page(client, "/") and "models =" in words(page(client, "/models"))


def test_an_empty_folder_says_what_is_missing(world):
    assert "No day yet" in words(page(start(world, admin=True), "/models"))


def test_the_table_shows_the_models_in_their_order(world):
    written(world / "market", "2027-01-01", [model("moss/tiny-1b", 1), model("lamp/oil-7b", 2)])
    written(world / "market", "2027-01-02", [model("lamp/oil-7b", 1, 62.5), model("moss/tiny-1b", 2, 40.0), model("fern/new-9b", 3, 10.0)])
    text = page(start(world, admin=True), "/models")
    assert re.findall(r'<tr data-key="([^"]+)"', text) == ["lamp/oil-7b", "moss/tiny-1b", "fern/new-9b"]
    first = row(text, "lamp/oil-7b")
    for said in ("1", "up 1", "oil-7b Lamp", "62.5", "2.5", "4", "5", "$1.25", "3 FP8, 1 BF16", "Not yet"):
        assert said in first, (said, first)
    assert "down 1" in row(text, "moss/tiny-1b") and "new" in row(text, "fern/new-9b")
    assert "Read on 2 Jan" in words(text) and "1 source failed" in words(text)


def test_an_earlier_day_can_be_opened(world):
    written(world / "market", "2027-01-01", [model(score=11.0)])
    written(world / "market", "2027-01-02", [model(score=22.0)])
    client = start(world, admin=True)
    text = page(client, "/models?day=2027-01-01")
    assert "11" in row(text, "lamp/oil-7b") and re.search(r'<option value="2027-01-01" selected', text)
    assert "22" in row(page(client, "/models"), "lamp/oil-7b")
    assert "There is no such day." in words(page(client, "/models?day=yesterday"))


def test_a_number_that_is_missing_never_reads_as_zero(world):
    bare = model()
    bare["incentive"]["parts"]["median_output_usd_per_m"] = number(None, why="the page had no price")
    bare["context"]["declared_quantization"] = number(None, why="nobody states one")
    written(world / "market", rows=[bare])
    client = start(world, admin=True)
    said = row(page(client, "/models"), "lamp/oil-7b")
    assert "$0" not in said and said.count("Not read") == 2
    assert "The page had no price." in words(page(client, "/models/lamp/oil-7b"))


def test_a_file_that_cannot_be_used_is_named_and_the_other_days_stay_open(world):
    written(world / "market", "2027-01-01")
    written(world / "market", "2027-01-02", format="another/1")
    client = start(world, admin=True)
    text = page(client, "/models")
    assert "2027-01-02.json does not have the shape" in words(text) and '<option value="2027-01-01"' in text
    assert row(page(client, "/models?day=2027-01-01"), "lamp/oil-7b")


def test_the_models_left_out_stand_apart_with_their_reason(world):
    written(world / "market", cut=[model("moss/tiny-1b", None, 8.0, cut_reason="one provider only"), model("fern/odd", None, None, cut_reason="missing demand")])
    text = page(start(world, admin=True), "/models")
    left = words(part(text, "Left out"))
    assert "2" in left and "tiny-1b one provider only" in left and "missing demand" in left and "None" not in left
    assert 'data-key="moss/tiny-1b"' not in part(text, "Models")
    assert "Left out. One provider only." in words(page(start(world, admin=True), "/models/moss/tiny-1b"))


def test_hosts_that_state_no_precision_are_counted_apart(world):
    odd = model()
    odd["context"]["declared_quantization"] = number({"unknown": 5, "fp8": 2, "bf16": 4}, "ep.json.gz")
    written(world / "market", rows=[odd])
    text = page(start(world, admin=True), "/models")
    assert "4 BF16, 2 FP8, 5 not stated" in row(text, "lamp/oil-7b")
    assert "One host can have more than one offer." in words(text)  # so these counts can add up to more than the hosts beside them


def test_a_model_opens_with_every_number_and_the_file_it_came_from(world):
    written(world / "market")
    text = page(start(world, admin=True), "/models/lamp/oil-7b")
    said = words(text)
    for one in ("Demand 2.5 of 5", "Saving 4 of 5", "Fit 5 of 5", "Hosts that offer it 4", "Downloads in 30 days 120,500", "Requests Nobody read them.", "$1.25", "16", "$0.94", "14.5 GB",
                "No other file.", "Precision stated for each offer 3 FP8, 1 BF16", "Not stated.", "77", "Rank 1 with a score of 50."):
        assert one in said, one
    assert "Left out" not in said and "nobody read them, " not in said
    assert "ep.json.gz" in said and "Demand x Incentive x Feasibility." in said


def test_a_model_that_the_day_does_not_hold_is_not_found(world):
    written(world / "market")
    client = start(world, admin=True)
    for path in ("/models/none", "/models/lamp/oil-7b?day=2026-01-01", "/models/%2e%2e/%2e%2e/etc"):
        assert client.get(path).status_code == 404, path


def test_our_own_tests_stand_beside_the_market(world):
    written(world / "market")
    (world / "market" / "redteam.json").write_text(json.dumps({"lamp/oil-7b": {
        "last_run": "2027-01-01", "report": "runs/one.md", "copies": {"4bit": {"median_responses": 12, "n_auth": 40}, "8bit": None, "smaller": {"median_responses": 3, "n_auth": 40}},
        "honest_called_fake": {"rate": 0.0, "upper95": 0.021}, "plan": "authenticate now"}}), encoding="utf-8")
    client = start(world, admin=True)
    assert "1 Jan" in row(page(client, "/models"), "lamp/oil-7b") and "authenticate now" in row(page(client, "/models"), "lamp/oil-7b")
    said = words(part(page(client, "/models/lamp/oil-7b"), "Our tests"))
    for one in ("4-bit copy 12 responses 40 tries", "8-bit copy Not tested", "Smaller model 3 responses", "Honest hosts that read as fake 0%, at most 2.1%", "runs/one.md"):
        assert one in said, (one, said)
    (world / "market" / "redteam.json").write_text("{", encoding="utf-8")
    text = page(client, "/models")
    assert "OIV cannot read redteam.json" in words(text) and "Not yet" in row(text, "lamp/oil-7b")


def test_odd_words_from_the_file_stay_words(world):
    odd = model("lamp/<b>x</b>", name="<script>alert(1)</script>")
    odd["demand"]["parts"]["new_number"] = number(3.5, "a.json")
    odd["context"]["other_fact"] = number("<i>yes</i>", "a.json")
    written(world / "market", rows=[odd])
    client = start(world, admin=True)
    for path in ("/models", "/models/lamp/%3Cb%3Ex%3C/b%3E"):
        text = page(client, path)
        assert "<script>alert" not in text and "<i>yes" not in text
    assert "New number 3.5" in words(text)
