import json

from conftest import build_audit_world
from oiv import cli


def test_replay_prints_what_it_did_and_uses_the_cache_the_second_time(tmp_path, capsys):
    root = build_audit_world(tmp_path / "world")
    assert cli.main(["replay", "--config", str(root / "config.toml"), "--workers", "0"]) == 0
    first = capsys.readouterr().out
    assert "30 sessions" in first and "Replayed 27 sessions in" in first
    assert "Matches Maker's service  13" in first and "Differs from Maker's service  14" in first
    assert cli.main(["replay", "--config", str(root / "config.toml"), "--workers", "0"]) == 0
    assert "Replayed 0 sessions" in capsys.readouterr().out


def test_replay_can_print_json(tmp_path, capsys):
    root = build_audit_world(tmp_path / "world")
    assert cli.main(["replay", "--config", str(root / "config.toml"), "--workers", "0", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["replayed"] == 27 and len(data["sessions"]) == 30
    assert {s["verdict"] for s in data["sessions"]} >= {"Matches Maker's service", "This session is the reference"}


def test_validate_without_stored_scores_explains_and_fails(tmp_path, capsys):
    root = build_audit_world(tmp_path / "world")
    assert cli.main(["validate", "--config", str(root / "config.toml")]) == 1
    assert "No stored scores" in capsys.readouterr().out


def test_a_missing_config_is_explained(tmp_path, capsys):
    assert cli.main(["replay", "--config", str(tmp_path / "nope.toml")]) == 2
    assert "no config file" in capsys.readouterr().err.lower()


def test_the_studio_only_listens_on_this_machine():
    assert cli.HOST == "127.0.0.1"
    parser = cli.build_parser()
    studio = parser.parse_args(["studio", "--port", "9000"])
    assert studio.port == 9000 and not hasattr(studio, "host")
