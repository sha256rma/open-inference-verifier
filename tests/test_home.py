"""The folder for what a person makes in the studio."""
import json
import os
import stat

import pytest

from oiv.home import Home, HomeError, write_private


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def test_nothing_is_made_until_something_is_saved(tmp_path):
    home = Home(tmp_path / "oiv")
    assert home.settings() == {} and home.key("router") is None and not home.has_key("router")
    assert not (tmp_path / "oiv").exists()


def test_settings_are_kept_and_merged(tmp_path):
    home = Home(tmp_path / "oiv")
    home.set("trusted", "own")
    home.set("marks", {"text-audit": 3.0})
    assert Home(tmp_path / "oiv").settings() == {"trusted": "own", "marks": {"text-audit": 3.0}}
    home.set("trusted", None)
    assert home.settings() == {"marks": {"text-audit": 3.0}}, "None forgets a setting"
    assert mode(home.path / "settings.json") == 0o600 and mode(home.path) == 0o700


def test_settings_that_no_longer_read_are_put_aside_and_not_lost(tmp_path):
    home = Home(tmp_path / "oiv")
    home.set("trusted", "own")
    (home.path / "settings.json").write_text("{broken")
    assert home.settings() == {}
    home.set("trusted", "other")
    assert home.settings() == {"trusted": "other"}
    kept = [p for p in home.path.iterdir() if p.name.startswith("settings") and p.name != "settings.json"]
    assert [p.read_text() for p in kept] == ["{broken"]


def test_a_key_is_a_private_file_and_shows_only_its_end(tmp_path):
    home = Home(tmp_path / "oiv")
    home.save_key("router", "  sk-test-0123456789abcdef\n")
    assert home.key("router") == "sk-test-0123456789abcdef"
    path = home.path / "keys" / "router"
    assert mode(path) == 0o600 and mode(path.parent) == 0o700
    assert home.key_end("router") == "cdef"
    assert "0123456789" not in repr(home) and "0123456789" not in json.dumps(home.settings())
    home.forget_key("router")
    assert not home.has_key("router") and not path.exists() and home.key_end("router") is None
    home.forget_key("router")


@pytest.mark.parametrize("bad", ["", "   ", "two words", "line\nbreak", "ü-key", "x" * 5000])
def test_what_cannot_be_a_key_is_refused_without_repeating_it(tmp_path, bad):
    home = Home(tmp_path / "oiv")
    with pytest.raises(HomeError) as refusal:
        home.save_key("router", bad)
    assert not bad.strip() or bad not in str(refusal.value)
    assert not home.has_key("router")


@pytest.mark.parametrize("name", ["../out", "a/b", "", ".", "..", "a b"])
def test_a_name_never_leaves_the_folder(tmp_path, name):
    home = Home(tmp_path / "oiv")
    with pytest.raises(HomeError):
        home.save_key(name, "sk-test")
    with pytest.raises(HomeError):
        home.place("reports", name)


def test_a_private_file_is_whole_or_not_there(tmp_path, monkeypatch):
    path = tmp_path / "a" / "file.json"
    write_private(path, "first")
    assert path.read_text() == "first" and mode(path) == 0o600

    def broken(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        write_private(path, "second")
    assert path.read_text() == "first"
    assert [p.name for p in path.parent.iterdir()] == ["file.json"], "nothing half written stays behind"


def test_a_folder_that_cannot_be_written_is_said_in_one_line(tmp_path):
    (tmp_path / "oiv").write_text("a file where the folder should be")
    with pytest.raises(HomeError) as refusal:
        Home(tmp_path / "oiv").set("trusted", "own")
    assert str(tmp_path / "oiv") in str(refusal.value) and "\n" not in str(refusal.value)


@pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs a folder its owner cannot write to")
def test_what_cannot_be_deleted_or_put_aside_is_said_in_one_line_too(tmp_path):
    home = Home(tmp_path / "oiv")
    home.save_key("router", "sk-test-0123456789")
    (home.path / "settings.json").write_text("{broken")
    for folder in (home.path / "keys", home.path):
        folder.chmod(0o500)
    try:
        for act in (lambda: home.forget_key("router"), lambda: home.remove(home.place("keys", "router")), lambda: home.set("trusted", "own")):
            with pytest.raises(HomeError) as refusal:
                act()
            assert "Permission denied" in str(refusal.value) and str(home.path) in str(refusal.value) and "\n" not in str(refusal.value)
    finally:
        for folder in (home.path, home.path / "keys"):
            folder.chmod(0o700)
    home.remove(home.place("keys", "router"))
    home.remove(home.place("keys", "router"))
    assert not home.has_key("router")
