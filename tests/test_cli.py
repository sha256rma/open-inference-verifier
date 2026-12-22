import json
from pathlib import Path

import pytest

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


def test_fetch_takes_a_token_file_and_never_a_token(capsys):
    args = cli.build_parser().parse_args(["fetch", "--url", "https://service.example/references", "--token-file", "/path/to/token",
                                          "--into", "/path/to/references", "--only", "model-a", "model-b"])
    assert (args.url, args.token_file, args.into) == ("https://service.example/references", Path("/path/to/token"), Path("/path/to/references"))
    assert args.only == ["model-a", "model-b"] and not hasattr(args, "token")
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["fetch", "--token", "/path/to/token"])
    assert "--token" in capsys.readouterr().err


def test_fetch_says_which_setting_is_missing(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("OIV_CONFIG", str(tmp_path / "absent.toml"))
    assert cli.main(["fetch", "--into", str(tmp_path / "references")]) == 2
    first = capsys.readouterr().err
    assert "--url" in first and "[service]" in first and str(tmp_path / "absent.toml") in first
    assert cli.main(["fetch", "--url", "https://service.example/references", "--into", str(tmp_path / "references")]) == 2
    second = capsys.readouterr().err
    assert "--token-file" in second and "token_file" in second and "--url" not in second
    assert first.count("\n") == second.count("\n") == 1 and not (tmp_path / "references").exists()


def test_fetch_still_refuses_a_config_that_was_named_and_is_missing(tmp_path, capsys):
    made_up = ["--url", "https://service.example/references", "--token-file", str(tmp_path / "token")]
    assert cli.main(["fetch", "--config", str(tmp_path / "nope.toml"), *made_up]) == 2
    assert "no config file" in capsys.readouterr().err.lower()


def test_a_config_the_program_refuses_is_explained_in_one_line(tmp_path, capsys):
    root = build_audit_world(tmp_path / "world")
    text = (root / "config.toml").read_text(encoding="utf-8")
    assert 'kind = "maker-api"' in text
    (root / "config.toml").write_text(text.replace('kind = "maker-api"', 'kind = "guess"'), encoding="utf-8")
    for command in (["replay", "--workers", "0"], ["validate"], ["studio", "--no-browser"], ["fetch"]):
        assert cli.main([*command, "--config", str(root / "config.toml")]) == 2, command
        error = capsys.readouterr().err
        assert error.count("\n") == 1 and str(root / "config.toml") in error and "reference kind must be one of" in error


def test_a_config_that_is_not_toml_is_explained_in_one_line(tmp_path, capsys):
    path = tmp_path / "config.toml"
    path.write_text("[studio\nport = 1\n", encoding="utf-8")
    assert cli.main(["replay", "--config", str(path)]) == 2
    error = capsys.readouterr().err
    assert error.count("\n") == 1 and str(path) in error and "TOML" in error
