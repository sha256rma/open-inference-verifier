"""Pointing OpenCode at this program and back, without touching anything else in its config."""
import json

import pytest

from oiv import opencode_config as config
from oiv.opencode_config import ByHand, connect, disconnect, state

HERE = "http://127.0.0.1:8740/v1"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return tmp_path / ".config" / "opencode"


def write(folder, text, name="opencode.json"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text if isinstance(text, str) else json.dumps(text, indent=4), encoding="utf-8")
    return folder / name


def read(folder, name="opencode.json"):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def test_with_no_config_a_new_one_is_made_and_taken_away_again(folder):
    assert state(HERE).kind == "straight"
    kept = connect(HERE)
    assert read(folder) == {"$schema": "https://opencode.ai/config.json", "providers": {"openrouter": {"settings": {"baseURL": HERE}}}}
    assert state(HERE).kind == "here" and state("http://127.0.0.1:9000/v1").kind == "elsewhere"
    disconnect(HERE, kept)
    assert not (folder / "opencode.json").exists() and state(HERE).kind == "straight"
    assert list(folder.iterdir()) == []


def test_what_is_there_stays_as_it_is(folder):
    mine = {"theme": "dark", "providers": {"openrouter": {"settings": {"timeout": 9}, "models": {"a/b": {}}}, "local": {"settings": {}}}, "model": "a/b"}
    path = write(folder, mine)
    path.chmod(0o640)
    kept = connect(HERE)
    assert read(folder) == {**mine, "providers": {**mine["providers"], "openrouter": {"settings": {"timeout": 9, "baseURL": HERE}, "models": {"a/b": {}}}}}
    assert list(read(folder)) == ["theme", "providers", "model"] and path.stat().st_mode & 0o777 == 0o640
    disconnect(HERE, kept)
    assert read(folder) == mine


def test_another_address_comes_back(folder):
    write(folder, {"providers": {"openrouter": {"settings": {"baseURL": "https://proxy.example/v1"}}}})
    assert state(HERE) == config.State("elsewhere", "https://proxy.example/v1", folder / "opencode.json")
    kept = connect(HERE)
    assert connect(HERE) is None, "a second press changes nothing and forgets nothing"
    disconnect(HERE, kept)
    assert read(folder)["providers"]["openrouter"]["settings"]["baseURL"] == "https://proxy.example/v1"


def test_the_older_way_of_writing_it_is_kept(folder):
    write(folder, {"provider": {"openrouter": {"options": {"apiKey": "x"}}}})
    kept = connect(HERE)
    assert read(folder) == {"provider": {"openrouter": {"options": {"apiKey": "x", "baseURL": HERE}}}}, "a second block would hide the first"
    disconnect(HERE, kept)
    assert read(folder) == {"provider": {"openrouter": {"options": {"apiKey": "x"}}}}
    assert "x" not in json.dumps(kept), "nothing of the file but the old address is remembered"


def test_the_file_that_wins_is_changed(folder):
    write(folder, {"theme": "dark"})
    write(folder, {"model": "a/b"}, "opencode.jsonc")
    connect(HERE)
    assert read(folder) == {"theme": "dark"} and "providers" in read(folder, "opencode.jsonc")


@pytest.mark.parametrize("text", ['{ // mine\n "model": "a/b" }', '{"model": "a/b",}', "[]", '{"providers": 5}', '{"providers": {"openrouter": []}}'])
def test_a_file_it_cannot_change_safely_is_left_alone(folder, text):
    path = write(folder, text, "opencode.jsonc")
    with pytest.raises(ByHand) as refused:
        connect(HERE)
    assert path.read_text(encoding="utf-8") == text and refused.value.path == path and json.loads(refused.value.lines)
    assert HERE in refused.value.lines and state(HERE).kind in ("unreadable", "straight")


def test_a_file_that_was_changed_by_hand_in_between_keeps_those_changes(folder):
    kept = connect(HERE)
    write(folder, {**read(folder), "theme": "dark"})
    disconnect(HERE, kept)
    assert read(folder) == {"$schema": "https://opencode.ai/config.json", "theme": "dark"}
    write(folder, {"providers": {"openrouter": {"settings": {"baseURL": "https://other.example/v1"}}}})
    disconnect(HERE, kept)
    assert read(folder)["providers"]["openrouter"]["settings"]["baseURL"] == "https://other.example/v1", "an address that is not ours is not ours to change"


def test_a_link_to_a_file_elsewhere_stays_a_link(folder, tmp_path):
    folder.mkdir(parents=True)
    (tmp_path / "dotfiles.json").write_text('{"theme": "dark"}')
    (folder / "opencode.json").symlink_to(tmp_path / "dotfiles.json")
    kept = connect(HERE)
    assert (folder / "opencode.json").is_symlink() and HERE in (tmp_path / "dotfiles.json").read_text()
    disconnect(HERE, kept)
    assert json.loads((tmp_path / "dotfiles.json").read_text()) == {"theme": "dark"}


def test_a_folder_that_cannot_be_written_is_told(folder):
    folder.mkdir(parents=True)
    folder.chmod(0o500)
    try:
        with pytest.raises(OSError):
            connect(HERE)
        assert list(folder.iterdir()) == []
    finally:
        folder.chmod(0o700)


def test_another_config_folder_is_followed(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "elsewhere"))
    connect(HERE)
    assert (tmp_path / "elsewhere" / "opencode" / "opencode.json").is_file()
