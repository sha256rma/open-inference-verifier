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


def test_the_help_promises_no_more_than_a_call_that_is_not_sent(capsys):
    for words in (["--help"], ["connect", "--help"]):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(words)
        said = " ".join(capsys.readouterr().out.split())
        assert "refuses a call to a host that did not pass" in said, words
        assert "paid only" not in said and "pay back" not in said, "the calls before a verification that failed were paid"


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
HERE = "http://127.0.0.1:8740/v1"
EXAMPLE = Path(__file__).resolve().parents[1] / "config.example.toml"


def free_port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


@pytest.fixture(autouse=True)
def opencode_of_the_test(monkeypatch):
    """OpenCode's config folder is looked up under the home of the test, whatever the person who runs the tests has set."""
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)


@pytest.fixture
def nobody(tmp_path, monkeypatch):
    """Somebody who installed the program a moment ago. There is no config and OpenCode knows nothing of the studio."""
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("OIV_CONFIG", raising=False)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    return tmp_path / "person"


@pytest.fixture
def person(tmp_path, monkeypatch):
    """Somebody with a config of their own and an OpenCode that is connected to the studio on its usual port."""
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    root = tmp_path / "world"
    root.mkdir()
    (root / "config.toml").write_text(f'[studio]\ncache = "{root}/cache"\ndata = "{root}/data"\n')
    opencode_config.connect(HERE, Home(root / "data"))
    return root / "config.toml"


def plugin(home: Path) -> Path:
    return home / ".config" / "opencode" / "plugins" / "oiv"


def kept(home: Path) -> dict:
    """What the file beside the plugin holds."""
    return json.loads((plugin(home) / "oiv.json").read_text())


def test_opencode_is_connected_from_the_command_line(nobody, tmp_path, capsys):
    port = free_port()
    config = tmp_path / "config.toml"
    config.write_text(f'[studio]\nport = {port}\ncache = "{tmp_path}/cache"\ndata = "{tmp_path}/data"\n')
    assert cli.main(["connect", "opencode", "--config", str(config)]) == 0
    printed = capsys.readouterr()
    assert kept(nobody)["address"] == f"http://127.0.0.1:{port}/v1"
    assert f"OpenCode is connected. Its calls to OpenRouter go through the studio at http://127.0.0.1:{port} from now on." in printed.out
    assert "oiv studio" in printed.out and printed.err == "", "nothing runs there yet, so it says how to start the studio"
    with socket.socket() as studio:
        studio.bind(("127.0.0.1", port))
        studio.listen()
        assert cli.main(["connect", "opencode", "--config", str(config)]) == 0
        assert "oiv studio" not in capsys.readouterr().out


def test_connecting_keeps_one_secret_on_both_sides_and_prints_it_nowhere(nobody, tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text(f'[studio]\ncache = "{tmp_path}/cache"\ndata = "{tmp_path}/data"\n')
    assert cli.main(["connect", "opencode", "--port", str(free_port()), "--config", str(config)]) == 0
    secret, printed = kept(nobody)["secret"], capsys.readouterr()
    assert Home(tmp_path / "data").key("opencode-plugin") == secret and len(secret) == 64
    assert secret not in printed.out + printed.err
    assert cli.main(["disconnect", "opencode", "--config", str(config)]) == 0
    assert Home(tmp_path / "data").key("opencode-plugin") is None and not plugin(nobody).exists()
    assert secret not in "".join(capsys.readouterr())


def test_connect_takes_the_port_of_a_studio_that_was_started_on_another_one(person, capsys):
    port = free_port()
    assert cli.main(["connect", "opencode", "--port", str(port), "--config", str(person)]) == 0
    assert opencode_config.state(f"http://127.0.0.1:{port}/v1").kind == "here" and f"http://127.0.0.1:{port} " in capsys.readouterr().out


def test_connect_and_disconnect_need_no_config_and_write_none(nobody, capsys):
    port = free_port()
    assert cli.main(["connect", "opencode", "--port", str(port)]) == 0
    assert (plugin(nobody) / "server.js").is_file() and Home(nobody / ".local" / "share" / "oiv").key("opencode-plugin") == kept(nobody)["secret"]
    assert cli.main(["disconnect", "opencode"]) == 0
    assert "directly again" in capsys.readouterr().out and not plugin(nobody).exists()
    assert not (nobody / ".config" / "oiv").exists()


def test_the_word_opencode_can_be_left_out_and_another_program_is_refused(nobody, capsys):
    assert cli.main(["connect", "--port", str(free_port())]) == 0 and plugin(nobody).is_dir()
    assert cli.main(["disconnect"]) == 0 and not plugin(nobody).exists()
    with pytest.raises(SystemExit) as refused:
        cli.main(["connect", "another-program"])
    assert refused.value.code == 2 and "opencode" in capsys.readouterr().err


def test_a_folder_that_cannot_be_written_ends_connect_in_one_line(nobody, capsys):
    folder = nobody / ".config" / "opencode"
    folder.mkdir(parents=True)
    folder.chmod(0o500)
    try:
        assert cli.main(["connect", "opencode", "--port", str(free_port())]) == 1
    finally:
        folder.chmod(0o700)
    printed = capsys.readouterr()
    assert printed.out == "" and printed.err.count("\n") == 1 and printed.err.startswith("OpenCode's plugin folder could not be written (")


def test_a_folder_that_cannot_be_deleted_ends_disconnect_in_one_line_that_names_no_config(nobody, capsys):
    assert cli.main(["connect", "opencode", "--port", str(free_port())]) == 0
    capsys.readouterr()
    plugins = plugin(nobody).parent
    plugins.chmod(0o500)
    try:
        assert cli.main(["disconnect", "opencode"]) == 1
    finally:
        plugins.chmod(0o700)
    printed = capsys.readouterr()
    assert printed.out == "" and printed.err.count("\n") == 1 and printed.err.startswith("OpenCode could not be disconnected (")
    assert sorted(one.name for one in plugin(nobody).iterdir()) == ["oiv.json", "server.js", "tui.js"], "no half of it was taken away"
    assert cli.main(["disconnect", "opencode"]) == 0 and not plugin(nobody).exists(), "and the next try finds it whole"


def test_opencode_is_put_back_from_the_command_line(person, capsys):
    assert cli.main(["disconnect", "opencode", "--config", str(person)]) == 0
    assert "directly again" in capsys.readouterr().out and opencode_config.state(HERE).kind == "straight"
    assert cli.main(["disconnect", "opencode", "--config", str(person)]) == 0
    assert "not connected" in capsys.readouterr().out


def test_a_studio_that_moved_to_another_port_is_taken_out_too(person, capsys):
    opencode_config.connect("http://127.0.0.1:9100/v1", Home(person.parent / "data"))
    assert cli.main(["disconnect", "--config", str(person)]) == 0
    assert opencode_config.state("http://127.0.0.1:9100/v1").kind == "straight"


def test_an_address_an_older_version_wrote_into_the_config_is_taken_out_too(person, capsys):
    cli.main(["disconnect", "--config", str(person)])
    written = person.parent.parent / "person" / ".config" / "opencode" / "opencode.json"
    written.write_text(json.dumps({"$schema": "https://opencode.ai/config.json", "providers": {"openrouter": {"settings": {"baseURL": HERE}}}}))
    Home(person.parent / "data").set("opencode", {"address": HERE, "path": str(written), "made": True, "before": None})
    capsys.readouterr()
    assert cli.main(["disconnect", "opencode", "--config", str(person)]) == 0
    assert "directly again" in capsys.readouterr().out and not written.exists()


def test_a_studio_that_stops_says_what_opencode_does_without_it(person, monkeypatch, capsys):
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    port = free_port()
    person.write_text(person.read_text().replace("[studio]\n", f"[studio]\nport = {port}\n"))
    opencode_config.connect(f"http://127.0.0.1:{port}/v1", Home(person.parent / "data"))
    assert cli.main(["studio", "--no-browser", "--config", str(person)]) == 0
    assert "oiv disconnect opencode" in capsys.readouterr().out
    cli.main(["disconnect", "--config", str(person)])
    capsys.readouterr()
    assert cli.main(["studio", "--no-browser", "--config", str(person)]) == 0
    assert "OpenCode" not in capsys.readouterr().out


def test_a_studio_that_is_stopped_from_the_keyboard_says_it_too(person, monkeypatch, capsys):
    def stopped(*_, **__):
        raise KeyboardInterrupt  # the server hands a stop from the keyboard back once it has closed

    monkeypatch.setattr("uvicorn.run", stopped)
    port = free_port()
    opencode_config.connect(f"http://127.0.0.1:{port}/v1", Home(person.parent / "data"))
    assert cli.main(["studio", "--no-browser", "--port", str(port), "--config", str(person)]) == 130
    printed = capsys.readouterr()
    assert "While the studio is off, OpenCode says so and sends nothing." in printed.out and "oiv disconnect opencode" in printed.out
    assert printed.err == "Stopped.\n"


def test_a_studio_says_where_it_is_and_how_to_stop_it(person, monkeypatch, capsys):
    served = []
    monkeypatch.setattr("uvicorn.run", lambda *_, **named: served.append(capsys.readouterr().out))
    port = free_port()
    assert cli.main(["studio", "--no-browser", "--port", str(port), "--config", str(person)]) == 0
    assert served == [f"The studio is at http://127.0.0.1:{port}. Stop it with Ctrl-C.\n"], "it is said before the first page is served"


def test_a_studio_that_starts_brings_the_plugin_and_its_side_of_the_secret_up_to_date(person, monkeypatch, capsys):
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    port, data, home = free_port(), Home(person.parent / "data"), person.parent.parent / "person"
    opencode_config.connect(f"http://127.0.0.1:{port}/v1", data)
    copy = plugin(home) / "server.js"
    shipped = copy.read_text()
    copy.write_text("// what an older version put here\n")
    data.forget_key("opencode-plugin")
    assert cli.main(["studio", "--no-browser", "--port", str(port), "--config", str(person)]) == 0
    assert copy.read_text() == shipped and data.key("opencode-plugin") == kept(home)["secret"]
    assert kept(home)["secret"] not in "".join(capsys.readouterr())


# the first start ---------------------------------------------------------------------------
def test_the_first_start_of_the_studio_writes_the_example_config_and_says_so(nobody, capsys):
    written = nobody / ".config" / "oiv" / "config.toml"
    assert cli.main(["studio", "--no-browser", "--port", str(free_port())]) == 0
    printed = capsys.readouterr()
    assert written.read_text(encoding="utf-8") == EXAMPLE.read_text(encoding="utf-8") and written.stat().st_mode & 0o777 == 0o600
    assert f"There was no config yet, so the example was written to {written}." in printed.out and "OpenCode" in printed.out
    assert cli.main(["studio", "--no-browser", "--port", str(free_port())]) == 0
    assert "no config" not in capsys.readouterr().out, "the second start finds it and says nothing"


def test_the_config_an_environment_names_is_the_one_that_is_written(nobody, monkeypatch, tmp_path):
    monkeypatch.setenv("OIV_CONFIG", str(tmp_path / "mine" / "oiv.toml"))
    assert cli.main(["studio", "--no-browser", "--port", str(free_port())]) == 0
    assert (tmp_path / "mine" / "oiv.toml").is_file() and not (nobody / ".config" / "oiv").exists()


def test_a_config_that_was_named_and_is_missing_is_never_written(nobody, tmp_path, capsys):
    assert cli.main(["studio", "--no-browser", "--config", str(tmp_path / "nope.toml")]) == 2
    assert "No config file at" in capsys.readouterr().err and not (tmp_path / "nope.toml").exists()


@pytest.mark.parametrize("command", ["replay", "validate"])
def test_a_command_that_needs_a_config_says_how_to_get_one(nobody, command, capsys):
    assert cli.main([command]) == 2
    error = capsys.readouterr().err
    assert error.count("\n") == 1 and "No config file at" in error and "oiv studio" in error
    assert not (nobody / ".config" / "oiv").exists()
