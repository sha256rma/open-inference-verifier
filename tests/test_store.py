import sqlite3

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
