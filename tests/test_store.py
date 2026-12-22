import os
import sqlite3
import stat

import pytest

from oiv.store import Store


def test_a_value_comes_back_only_under_the_fingerprint_it_was_saved_with(tmp_path):
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    store.put("replay", "abc", "v1", {"firings": [1, 2]})
    assert store.get("replay", "abc", "v1") == {"firings": [1, 2]}
    assert store.get("replay", "abc", "v2") is None and store.get("summary", "abc", "v1") is None


def test_saving_again_replaces_the_value(tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    store.put("replay", "abc", "v1", {"n": 1})
    store.put("replay", "abc", "v2", {"n": 2})
    assert store.get("replay", "abc", "v1") is None and store.get("replay", "abc", "v2") == {"n": 2}


def test_values_survive_reopening(tmp_path):
    Store(tmp_path / "oiv.sqlite").put("facts", "ref", "f", {"answers": 4})
    assert Store(tmp_path / "oiv.sqlite").get("facts", "ref", "f") == {"answers": 4}


def test_a_cache_from_an_unreadable_file_starts_over(tmp_path):
    path = tmp_path / "oiv.sqlite"
    path.write_bytes(b"not a database at all")
    store = Store(path)
    store.put("replay", "abc", "v1", {"n": 1})
    assert store.get("replay", "abc", "v1") == {"n": 1}


def test_the_cache_holds_no_table_but_its_own(tmp_path):
    Store(tmp_path / "oiv.sqlite").put("replay", "abc", "v1", {})
    tables = [r[0] for r in sqlite3.connect(tmp_path / "oiv.sqlite").execute("SELECT name FROM sqlite_master WHERE type='table'")]
    assert tables == ["kept"]


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


@pytest.mark.skipif(os.name == "nt", reason="file modes are a POSIX matter")
def test_the_cache_file_and_a_folder_made_for_it_are_private(tmp_path):
    Store(tmp_path / "made" / "cache" / "oiv.sqlite").put("replay", "abc", "v1", {})
    assert mode(tmp_path / "made" / "cache" / "oiv.sqlite") == 0o600
    assert mode(tmp_path / "made" / "cache") == 0o700


@pytest.mark.skipif(os.name == "nt", reason="file modes are a POSIX matter")
def test_an_older_cache_file_is_made_private_and_a_folder_that_was_there_is_left_alone(tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    os.chmod(folder, 0o755)
    (folder / "oiv.sqlite").touch()
    os.chmod(folder / "oiv.sqlite", 0o644)
    Store(folder / "oiv.sqlite").put("replay", "abc", "v1", {})
    assert mode(folder / "oiv.sqlite") == 0o600 and mode(folder) == 0o755


def test_rows_can_be_listed_and_dropped(tmp_path):
    store = Store(tmp_path / "oiv.sqlite")
    for kind, key in (("summary", "b"), ("summary", "a"), ("replay", "a")):
        store.put(kind, key, "f", {"n": 1})
    assert store.keys("summary") == ["a", "b"]
    store.drop("summary", "a")
    assert store.keys("summary") == ["b"] and store.get("replay", "a", "f") == {"n": 1}


def test_a_dropped_or_replaced_row_leaves_nothing_behind_in_the_file(tmp_path):
    path = tmp_path / "oiv.sqlite"
    store = Store(path)
    store.put("summary", "a", "f", {"samples": ["marker-dropped " * 4000]})
    store.put("summary", "b", "f", {"samples": ["marker-replaced " * 4000]})
    store.drop("summary", "a")
    store.put("summary", "b", "g", {"samples": []})
    del store
    kept = path.read_bytes()
    assert b"marker-dropped" not in kept and b"marker-replaced" not in kept
