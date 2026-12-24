"""Putting this program between OpenCode and the router and taking it out again, without touching the person's own config."""
import json
from pathlib import Path

import pytest

from oiv import opencode_config as config
from oiv.home import Home
from oiv.opencode_config import connect, put_back, refresh, state

HERE, OTHER = "http://127.0.0.1:8740/v1", "http://127.0.0.1:9000/v1"
SHIPPED = Path(__file__).resolve().parents[1] / "integrations" / "opencode"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return tmp_path / ".config" / "opencode"


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / "made")


def write(folder, text, name="opencode.json"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text if isinstance(text, str) else json.dumps(text, indent=4), encoding="utf-8")
    return folder / name


def read(folder, name="opencode.json"):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def everything(folder) -> dict:
    """Every file under a folder with what it holds and when it was written."""
    return {str(path.relative_to(folder)): (path.read_bytes(), path.stat().st_mtime_ns) for path in sorted(folder.rglob("*")) if path.is_file()}


# the plugin --------------------------------------------------------------------------------
def test_connecting_puts_a_plugin_into_opencodes_folder_and_writes_no_config(folder):
    assert state(HERE) == config.State("straight", path=folder / "plugins" / "oiv" / "oiv.json")
    assert connect(HERE) is None, "nothing has to be remembered, since nothing of the person's was changed"
    made = folder / "plugins" / "oiv"
    assert sorted(path.name for path in made.iterdir()) == ["oiv.json", "server.js", "tui.js"]
    assert read(made, "oiv.json")["address"] == HERE and sorted(path.name for path in folder.iterdir()) == ["plugins"]
    assert state(HERE) == config.State("here", HERE, made / "oiv.json") and state(OTHER) == config.State("elsewhere", HERE, made / "oiv.json")


def test_the_copy_is_the_plugin_that_ships_with_the_program(folder):
    connect(HERE)
    assert config.source() == SHIPPED
    for name in ("server.js", "tui.js"):
        assert (folder / "plugins" / "oiv" / name).read_bytes() == (SHIPPED / name).read_bytes(), name


def test_the_address_file_says_who_wrote_it_and_how_to_take_it_away(folder):
    connect(HERE)
    kept = read(folder / "plugins" / "oiv", "oiv.json")
    assert set(kept) == {"address", "note"} and "Open Inference Verifier" in kept["note"] and "oiv disconnect opencode" in kept["note"]


@pytest.mark.parametrize("text", ['{ // mine\n "model": "a/b" }', '{"model": "a/b",}', "[]", '{"providers": 5}', '{"theme": "dark"}'])
def test_a_config_with_comments_or_anything_else_stays_as_it_is(folder, home, text):
    path = write(folder, text, "opencode.jsonc")
    connect(HERE)
    assert path.read_text(encoding="utf-8") == text and state(HERE).kind == "here"
    assert put_back(home, HERE) and path.read_text(encoding="utf-8") == text and sorted(p.name for p in folder.iterdir()) == ["opencode.jsonc"]


def test_disconnecting_deletes_the_folder_and_leaves_nothing_behind(folder, home):
    connect(HERE)
    assert put_back(home, HERE) is True
    assert list(folder.iterdir()) == [] and state(HERE).kind == "straight"
    assert put_back(home, HERE) is False, "there was nothing to take out the second time"


def test_other_plugins_of_the_person_stay_where_they_are(folder, home):
    (folder / "plugins" / "mine").mkdir(parents=True)
    (folder / "plugins" / "mine" / "server.js").write_text("export default {}\n")
    connect(HERE)
    put_back(home, HERE)
    assert [str(path.relative_to(folder)) for path in sorted(folder.rglob("*"))] == ["plugins", "plugins/mine", "plugins/mine/server.js"]


def test_a_folder_of_that_name_that_this_program_did_not_make_is_left_alone(folder, home):
    theirs = folder / "plugins" / "oiv"
    theirs.mkdir(parents=True)
    (theirs / "server.js").write_text("export default {}\n")
    with pytest.raises(OSError) as refused:
        connect(HERE)
    assert "not made by this program" in refused.value.strerror
    assert state(HERE).kind == "straight" and put_back(home, HERE) is False
    assert (theirs / "server.js").read_text() == "export default {}\n" and [path.name for path in theirs.iterdir()] == ["server.js"]


def test_a_second_press_writes_nothing_so_opencode_loads_nothing_again(folder):
    connect(HERE)
    before = everything(folder)
    connect(HERE)
    assert everything(folder) == before


def test_a_studio_on_another_port_changes_the_address_and_no_other_file(folder):
    connect(HERE)
    before = everything(folder)
    connect(OTHER)
    after = everything(folder)
    assert state(OTHER).kind == "here" and state(HERE) == config.State("elsewhere", OTHER, folder / "plugins" / "oiv" / "oiv.json")
    assert {name for name in after if after[name] != before[name]} == {"plugins/oiv/oiv.json"}


def test_a_newer_version_of_the_program_brings_its_plugin_along(folder):
    refresh(HERE)
    assert not folder.exists(), "nobody connected OpenCode, so nothing is put there"
    connect(HERE)
    (folder / "plugins" / "oiv" / "server.js").write_text("// what an older version put here\n")
    refresh(OTHER)
    assert "older version" in (folder / "plugins" / "oiv" / "server.js").read_text(), "it is connected to another studio, which looks after it"
    refresh(HERE)
    assert (folder / "plugins" / "oiv" / "server.js").read_bytes() == (SHIPPED / "server.js").read_bytes()


def test_a_folder_that_cannot_be_written_is_told(folder):
    folder.mkdir(parents=True)
    folder.chmod(0o500)
    try:
        with pytest.raises(OSError):
            connect(HERE)
        assert list(folder.iterdir()) == []
    finally:
        folder.chmod(0o700)


def test_a_plugin_that_cannot_be_written_whole_leaves_no_piece_of_a_file(folder, monkeypatch):
    connect(HERE)
    whole = (folder / "plugins" / "oiv" / "oiv.json").read_text()

    def fails(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(config.os, "replace", fails)
    with pytest.raises(OSError):
        connect(OTHER)
    assert (folder / "plugins" / "oiv" / "oiv.json").read_text() == whole
    assert sorted(path.name for path in (folder / "plugins" / "oiv").iterdir()) == ["oiv.json", "server.js", "tui.js"]


def test_another_config_folder_is_followed(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "elsewhere"))
    connect(HERE)
    assert (tmp_path / "elsewhere" / "opencode" / "plugins" / "oiv" / "server.js").is_file()


def test_an_address_of_the_persons_own_is_named_and_stays_in_the_file(folder, home):
    mine = {"providers": {"openrouter": {"settings": {"baseURL": "https://proxy.example/v1"}}}}
    path = write(folder, mine)
    assert state(HERE) == config.State("elsewhere", "https://proxy.example/v1", folder / "plugins" / "oiv" / "oiv.json")
    connect(HERE)
    assert state(HERE).kind == "here" and read(folder) == mine
    put_back(home, HERE)
    assert state(HERE).kind == "elsewhere" and path.read_text(encoding="utf-8") == json.dumps(mine, indent=4)


# what an older version wrote into the config -----------------------------------------------
def older(folder, home, before=None, made=True, more=None, place=("providers", "openrouter", "settings")):
    """OpenCode as an older version of this program connected it, with the address in its config and what stood there kept by the studio."""
    data = {"$schema": "https://opencode.ai/config.json"} if made else {}
    inner = data
    for name in place:
        inner = inner.setdefault(name, {})
    inner.update({**(more or {}), "baseURL": HERE})
    path = write(folder, data)
    home.set("opencode", {"address": HERE, "path": str(path), "made": made, "before": before})
    return path


def test_an_address_an_older_version_wrote_is_still_seen_and_taken_out(folder, home):
    path = older(folder, home)
    assert state(HERE) == config.State("here", HERE, path)
    assert put_back(home, HERE) is True
    assert list(folder.iterdir()) == [] and state(HERE).kind == "straight" and "opencode" not in home.settings()


def test_what_stood_there_before_comes_back(folder, home):
    older(folder, home, before="https://proxy.example/v1", made=False)
    put_back(home, HERE)
    assert read(folder) == {"providers": {"openrouter": {"settings": {"baseURL": "https://proxy.example/v1"}}}}


def test_the_older_way_of_writing_the_setting_is_kept(folder, home):
    older(folder, home, made=False, more={"apiKey": "x"}, place=("provider", "openrouter", "options"))
    assert state(HERE).kind == "here"
    put_back(home, HERE)
    assert read(folder) == {"provider": {"openrouter": {"options": {"apiKey": "x"}}}}


def test_a_file_that_was_changed_by_hand_in_between_keeps_those_changes(folder, home):
    path = older(folder, home)
    write(folder, {**read(folder), "theme": "dark"})
    put_back(home, HERE)
    assert read(folder) == {"$schema": "https://opencode.ai/config.json", "theme": "dark"}
    theirs = {"providers": {"openrouter": {"settings": {"baseURL": "https://other.example/v1"}}}}
    write(folder, theirs)
    home.set("opencode", {"address": HERE, "path": str(path), "made": True, "before": None})
    assert put_back(home, HERE) is False
    assert read(folder) == theirs, "an address that is not ours is not ours to change"


def test_a_link_to_a_file_elsewhere_stays_a_link(folder, home, tmp_path):
    folder.mkdir(parents=True)
    (tmp_path / "dotfiles.json").write_text(json.dumps({"theme": "dark", "providers": {"openrouter": {"settings": {"baseURL": HERE}}}}))
    (folder / "opencode.json").symlink_to(tmp_path / "dotfiles.json")
    home.set("opencode", {"address": HERE, "path": str(folder / "opencode.json"), "made": False, "before": None})
    put_back(home, HERE)
    assert (folder / "opencode.json").is_symlink() and json.loads((tmp_path / "dotfiles.json").read_text()) == {"theme": "dark"}


def test_a_studio_that_moved_to_another_port_still_takes_its_old_address_out(folder, home):
    older(folder, home)
    assert put_back(home, OTHER) is True and not (folder / "opencode.json").exists()


def test_somebody_connected_the_older_way_gets_the_plugin_and_loses_both_on_the_way_out(folder, home):
    older(folder, home, before="https://proxy.example/v1", made=False)
    refresh(HERE)
    assert (folder / "plugins" / "oiv" / "server.js").is_file() and read(folder)["providers"]["openrouter"]["settings"]["baseURL"] == HERE
    assert put_back(home, HERE) is True
    assert sorted(path.name for path in folder.iterdir()) == ["opencode.json"]
    assert read(folder)["providers"]["openrouter"]["settings"]["baseURL"] == "https://proxy.example/v1"


# what the studio says when it stops ---------------------------------------------------------
def test_a_studio_that_stops_says_what_opencode_does_without_it(folder, home):
    assert config.at_the_end(HERE) == ""
    connect(HERE)
    said = config.at_the_end(HERE)
    assert "oiv disconnect opencode" in said and "oiv studio" in said and config.at_the_end(OTHER) == ""
