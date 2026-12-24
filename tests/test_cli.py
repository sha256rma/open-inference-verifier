import json
import socket
from pathlib import Path

import pytest

from conftest import build_audit_world
from oiv import cli, opencode_config
from oiv.home import Home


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


def test_the_studio_takes_a_port_and_a_word_on_the_browser_and_nothing_else():
    assert set(vars(cli.build_parser().parse_args(["studio"]))) == {"command", "config", "port", "no_browser"}


def test_a_port_that_is_taken_ends_the_studio_in_one_line_and_opens_no_browser(tmp_path, monkeypatch, capsys):
    """Otherwise a browser opens on whatever answers there, which is often an older studio."""
    root, started, opened = build_audit_world(tmp_path / "world"), [], []
    monkeypatch.setattr("uvicorn.run", lambda *_, **named: started.append(named["port"]))
    monkeypatch.setattr("webbrowser.open", opened.append)
    monkeypatch.setattr("threading.Timer.start", lambda timer: timer.function())   # the browser opens at once here
    with socket.socket() as other:
        other.bind((cli.HOST, 0))
        other.listen()
        port = other.getsockname()[1]
        assert cli.main(["studio", "--config", str(root / "config.toml"), "--port", str(port)]) == 1
        printed = capsys.readouterr()
        assert printed.err.startswith(f"Port {port} cannot be used (") and "--port" in printed.err and printed.err.count("\n") == 1
        assert printed.out == "" and started == opened == []
    assert cli.main(["studio", "--config", str(root / "config.toml"), "--port", str(port)]) == 0     # it is free again
    assert started == [port] and opened == [f"http://127.0.0.1:{port}/"]


@pytest.mark.parametrize("port", ["0", "65536", "87four0", "-1", "--1", ""])
def test_a_port_that_is_none_is_refused_in_the_words_of_the_config(port, capsys):
    with pytest.raises(SystemExit) as ended:
        cli.main(["studio", f"--port={port}"])
    assert ended.value.code == 2
    assert capsys.readouterr().err.endswith("error: argument --port: must be a whole number from 1 to 65535\n")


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


# OpenCode ----------------------------------------------------------------------------------
@pytest.fixture
def person(tmp_path, monkeypatch):
    """Somebody with a config of their own and an OpenCode that is connected to the studio on its usual port."""
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    root = tmp_path / "world"
    root.mkdir()
    (root / "config.toml").write_text(f'[studio]\ncache = "{root}/cache"\ndata = "{root}/data"\n')
    Home(root / "data").set("opencode", opencode_config.connect("http://127.0.0.1:8740/v1"))
    return root / "config.toml"


def test_opencode_is_put_back_from_the_command_line(person, capsys):
    assert cli.main(["disconnect", "--config", str(person)]) == 0
    assert "directly again" in capsys.readouterr().out and opencode_config.state("http://127.0.0.1:8740/v1").kind == "straight"
    assert cli.main(["disconnect", "--config", str(person)]) == 0
    assert "not connected" in capsys.readouterr().out


def test_a_studio_that_moved_to_another_port_is_taken_out_too(person, capsys):
    assert cli.main(["disconnect", "--config", str(person)]) == 0
    Home(person.parent / "data").set("opencode", opencode_config.connect("http://127.0.0.1:9100/v1"))
    assert cli.main(["disconnect", "--config", str(person)]) == 0
    assert opencode_config.state("http://127.0.0.1:9100/v1").kind == "straight"


def test_a_studio_that_stops_says_that_opencode_still_needs_it(person, monkeypatch, capsys):
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    person.write_text(person.read_text().replace("[studio]\n", f"[studio]\nport = {port}\n"))
    opencode_config.connect(f"http://127.0.0.1:{port}/v1")
    assert cli.main(["studio", "--no-browser", "--config", str(person)]) == 0
    assert "uv run oiv disconnect" in capsys.readouterr().out
    cli.main(["disconnect", "--config", str(person)])
    capsys.readouterr()
    assert cli.main(["studio", "--no-browser", "--config", str(person)]) == 0
    assert "OpenCode" not in capsys.readouterr().out
